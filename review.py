#!/usr/bin/env python3
"""Review a coding agent's uncommitted work with Claude Code, then send the findings back.

Supported authoring agents: see TARGET_KINDS. Claude Code itself is not a target: the reviewer
is a Claude Code pane, so including it would make the reviewer pick itself.

Flow: ask the authoring agent for a short briefing (original request, goal, worktree), cut it out
of the pane text, then have Claude Code review the changes against that goal. The full pane
conversation is saved to a file the reviewer only searches when the briefing falls short.

Invoked by herdr as the `review` plugin action (default key: prefix+a).
"""

import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time

HERDR = os.environ.get("HERDR_BIN_PATH", "herdr")
STATE_DIR = os.environ.get("HERDR_PLUGIN_STATE_DIR", "/tmp/herdr-claude-review")
CONFIG_DIR = os.environ.get("HERDR_PLUGIN_CONFIG_DIR", "")

REVIEW_TIMEOUT_MS = int(os.environ.get("CLAUDE_REVIEW_TIMEOUT_MS", str(15 * 60 * 1000)))
BRIEF_TIMEOUT_MS = 3 * 60 * 1000
START_TIMEOUT_MS = 60 * 1000
USER_ANSWER_TIMEOUT_MS = 5 * 60 * 1000
CONVERSATION_LINES = 2000
READY_STATES = ("idle", "done")
# herdr agent kinds whose work can be reviewed.
TARGET_KINDS = ("cursor", "codex", "opencode")

BRIEF_START = "<<<REVIEW-BRIEF"
BRIEF_END = "REVIEW-BRIEF>>>"
BRIEF_PLACEHOLDER = "<사용자가 처음 요청한 문장 그대로>"
WORKTREE_LABEL = "작업한 worktree 경로:"
BRIEF_LABELS = (
    "brief-id:",
    "요청 원문:",
    "목표/완료 기준:",
    WORKTREE_LABEL,
    "수정한 파일:",
    "하지 않은 것/남은 것:",
)

BRIEF_PROMPT = f"""\
코드 리뷰어에게 넘길 브리핑이 필요해. 파일 수정이나 명령 실행은 하지 말고,
아래 형식의 <...> 부분만 채워서 채팅으로 답해줘. 20줄 이내, 블록 밖에는 아무것도 쓰지 마.

{BRIEF_START}
brief-id: {{nonce}}
요청 원문: {BRIEF_PLACEHOLDER}
목표/완료 기준: <이번 작업이 끝났다고 볼 기준>
{WORKTREE_LABEL} <수정한 파일이 있는 git worktree의 절대 경로>
수정한 파일: <파일 목록>
하지 않은 것/남은 것: <없으면 없음>
{BRIEF_END}
"""

REVIEW_PROMPT = """\
You are reviewing work that another coding agent ({kind}) just did in this repository.
This is a new review request: re-read the current changes even if you reviewed this repo before.

Review only this git worktree: {root}

## Task context
{context}

## Steps
1. Inspect the uncommitted changes. Run each of these as a separate, plain command (no pipes, loops,
   or `&&`, so they match the pre-approved permissions): `git status`, `git diff HEAD`,
   `git ls-files --others --exclude-standard`. Read new untracked files with the Read tool.
2. Goal check: from the task context, work out what the user asked for. Decide whether the changes
   fully achieve it. Look for missing requirements, partial implementations, and changes the user
   did not ask for.
3. Code check: correctness bugs, security problems, missing edge cases, and clear quality issues.
   Report only actionable findings. Skip style nitpicks.
4. Write the result as Markdown to this exact file (overwrite it): {review_file}
   - The first line must be exactly `VERDICT: CHANGES` if the goal is partly or not achieved, or
     there is any actionable finding; otherwise exactly `VERDICT: LGTM` (this includes 확인 불가
     with no findings, since the authoring agent would have nothing to act on).
   - `## 목표 달성`: one of 달성 / 부분 달성 / 미달성 / 확인 불가, with the reasoning and any gaps.
   - `## 발견 사항`: each finding with file:line, the problem, and a concrete fix.
   - Write everything in Korean.
5. Do not modify any other file. After writing the file, reply with just `done`.
"""

CONTEXT_WITH_BRIEF = """\
Briefing written by the authoring agent. It may reflect the agent's own interpretation; the quoted
original request is the most reliable part.

{brief}

The agent's terminal conversation is saved at {conversation}. Do not read it whole. Search it
(Grep, or Read with a line range) only if the briefing is unclear or seems inconsistent with the
changes."""

CONTEXT_WITHOUT_BRIEF = """\
The authoring agent did not provide a briefing. Its terminal conversation is saved at
{conversation}. Search it (Grep, or Read with a line range) for the user's request instead of
reading it whole. If you cannot find the request, mark 목표 달성 as 확인 불가 and review the code only."""

SEND_PREFIX = """\
아래는 Claude Code가 방금 작업한 변경사항을 리뷰한 결과야.
타당한 지적은 반영하고, 동의하지 않는 항목은 반영하지 말고 이유를 짧게 설명해줘.

"""


class HerdrError(Exception):
    pass


def herdr(*args, check=True):
    proc = subprocess.run([HERDR, *args], capture_output=True, text=True, check=False)
    out = proc.stdout.strip()
    if proc.returncode != 0:
        if not check:
            return None
        raise HerdrError((proc.stderr or out).strip())
    try:
        return json.loads(out).get("result", {}) if out else {}
    except json.JSONDecodeError:
        return {"raw": out}


def notify(title, body="", sound="none"):
    args = ["notification", "show", title, "--sound", sound]
    if body:
        args += ["--body", body]
    herdr(*args, check=False)
    print(f"{title}: {body}", file=sys.stderr)


def get_agent(target):
    result = herdr("agent", "get", target, check=False)
    return result.get("agent") if result else None


def prompt_and_wait(target, text, timeout_ms):
    for attempt in range(2):
        try:
            return herdr("agent", "prompt", target, text, "--wait", "--timeout", str(timeout_ms))
        except HerdrError as e:
            # Agents can report idle a moment before their input box accepts text
            # (e.g. right after a startup dialog); the prompt is then dropped.
            if "agent_prompt_stalled" not in str(e) or attempt:
                raise
            time.sleep(3)


def find_target_agent():
    """The focused pane if it hosts a target agent, otherwise the only target agent in the same tab."""
    ctx = json.loads(os.environ.get("HERDR_PLUGIN_CONTEXT_JSON") or "{}")
    focused = os.environ.get("HERDR_PANE_ID") or ctx.get("focused_pane_id")
    tab = os.environ.get("HERDR_TAB_ID") or ctx.get("tab_id")

    if focused:
        agent = get_agent(focused)
        if agent and agent.get("agent") in TARGET_KINDS:
            return agent

    agents = herdr("agent", "list").get("agents", [])
    in_tab = [a for a in agents if a.get("agent") in TARGET_KINDS and a.get("tab_id") == tab]
    if len(in_tab) == 1:
        return in_tab[0]
    if len(in_tab) > 1:
        raise HerdrError(
            "이 탭에 리뷰 대상 agent가 여러 개야. 리뷰할 pane에 포커스를 두고 다시 눌러줘."
        )
    raise HerdrError(f"이 탭에서 리뷰 대상 agent({', '.join(TARGET_KINDS)})를 찾지 못했어.")


def git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, check=False)


def git_root(cwd):
    proc = git(cwd, "rev-parse", "--show-toplevel")
    return proc.stdout.strip() if proc.returncode == 0 else None


def worktrees(root):
    out = git(root, "worktree", "list", "--porcelain").stdout
    return [line[len("worktree ") :] for line in out.splitlines() if line.startswith("worktree ")]


def read_pane(pane_id):
    proc = subprocess.run(
        [
            HERDR,
            "agent",
            "read",
            pane_id,
            "--source",
            "recent-unwrapped",
            "--lines",
            str(CONVERSATION_LINES),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout if proc.returncode == 0 else ""


def extract_brief(text, nonce):
    """The agent's filled-in briefing block; the echoed prompt template is skipped."""
    # TUIs decorate lines with borders and bullets (┃, •, ⏺ ...), so match markers anywhere in a line.
    # Side panels (e.g. opencode's) share rows with the transcript after a wide gap; drop that part.
    lines = [
        re.split(r"\s{3,}", line.strip().lstrip("┃│▌>•●⏺ ").strip())[0]
        for line in text.splitlines()
    ]
    found, block = None, None
    for line in lines:
        if BRIEF_START in line:
            block = []
        elif BRIEF_END in line and block is not None:
            body = "\n".join(b for b in block if b)
            if nonce in body and BRIEF_PLACEHOLDER not in body:
                found = body
            block = None
        elif block is not None:
            block.append(line)
    return found


def request_brief(target, work_dir):
    """Ask the authoring agent for a briefing. Returns (brief or None, conversation file path)."""
    nonce = secrets.token_hex(4)
    brief = None
    try:
        prompt_and_wait(target["pane_id"], BRIEF_PROMPT.format(nonce=nonce), BRIEF_TIMEOUT_MS)
    except HerdrError as e:
        print(f"brief request failed: {e}", file=sys.stderr)

    text = read_pane(target["pane_id"])
    if text:
        brief = extract_brief(text, nonce)
    conversation = os.path.join(work_dir, "conversation.txt")
    with open(conversation, "w") as f:
        f.write(text)
    return brief, conversation


def brief_worktree(brief, fallback_root):
    """The worktree of this repository that the briefing names, else fallback_root.

    TUIs hard-wrap long paths across lines, so instead of parsing the path, strip all whitespace
    from the worktree field (and its continuation lines) and look for known worktree paths in it.
    """
    lines = (brief or "").splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith(WORKTREE_LABEL)), None)
    if start is None:
        return fallback_root
    field = [lines[start][len(WORKTREE_LABEL) :]]
    for line in lines[start + 1 :]:
        if line.startswith(BRIEF_LABELS):
            break
        field.append(line)
    squashed = re.sub(r"[\s`]", "", "".join(field))
    matches = [p for p in worktrees(fallback_root) if re.sub(r"\s", "", p) in squashed]
    return max(matches, key=len) if matches else fallback_root


def reviewer_name(target_pane_id):
    # Agent names must match [a-z][a-z0-9_-]{0,31}; pane ids are mixed case, so hash them.
    return "review-" + hashlib.sha1(target_pane_id.encode()).hexdigest()[:10]


def ensure_reviewer(name, target, root, work_dir):
    """A Claude Code reviewer running in the git worktree under review."""
    existing = get_agent(name)
    if existing and existing.get("agent") == "claude":
        reviewer_cwd = existing.get("foreground_cwd") or existing.get("cwd")
        if reviewer_cwd and git_root(reviewer_cwd) == root:
            return existing
        # The work moved to another worktree since this reviewer started; replace our pane.
        if existing.get("agent_status") == "working":
            raise HerdrError("다른 worktree의 리뷰 pane이 아직 작업 중이야. 끝난 뒤 다시 눌러줘.")
        herdr("pane", "close", existing["pane_id"], check=False)

    pane = herdr(
        "pane", "split", target["pane_id"], "--direction", "right", "--cwd", root, "--no-focus"
    )["pane"]["pane_id"]
    herdr("pane", "rename", pane, "claude review", check=False)

    # Usually the folder-trust dialog; wait_until_ready lets the user answer it.
    with contextlib.suppress(HerdrError):
        herdr(
            "agent",
            "start",
            name,
            "--kind",
            "claude",
            "--pane",
            pane,
            "--timeout",
            str(START_TIMEOUT_MS),
            "--",
            *reviewer_args(work_dir),
        )
    return get_agent(name)


def reviewer_args(work_dir):
    """Claude Code CLI arguments for the reviewer: permissions plus the user's claude-args file."""
    claude_args = [
        "--add-dir",
        work_dir,
        "--allowedTools",
        f"Edit(/{work_dir}/**)",
        "Bash(git status:*)",
        "Bash(git diff:*)",
        "Bash(git log:*)",
        "Bash(git show:*)",
        "Bash(git ls-files:*)",
    ]
    extra = os.path.join(CONFIG_DIR, "claude-args") if CONFIG_DIR else ""
    if extra and os.path.isfile(extra):
        with open(extra) as f:
            claude_args += [line.strip() for line in f if line.strip() and not line.startswith("#")]
    return claude_args


def wait_until_ready(name, reviewer):
    if reviewer.get("agent_status") in READY_STATES:
        return
    notify(
        "Claude Code 확인 필요",
        "리뷰 pane에서 질문에 답하면 리뷰를 이어서 진행해.",
        sound="request",
    )
    try:
        herdr(
            "agent",
            "wait",
            name,
            "--until",
            "idle",
            "--until",
            "done",
            "--timeout",
            str(USER_ANSWER_TIMEOUT_MS),
        )
    except HerdrError as e:
        raise HerdrError("Claude Code가 준비되지 않았어. 리뷰 pane을 확인하고 다시 눌러줘.") from e


def fresh_review_file(work_dir):
    """Remove old review files and return a new, timestamped path.

    A fresh file name per run: a reused reviewer otherwise assumes it already wrote the file.
    """
    for old in os.listdir(work_dir):
        if old.startswith("review-") and old.endswith(".md"):
            os.remove(os.path.join(work_dir, old))
    return os.path.join(work_dir, f"review-{time.strftime('%Y%m%d-%H%M%S')}.md")


def parse_review(review):
    """(whether to send it to the authoring agent, the text to send) for a review file's content."""
    first_line = review.splitlines()[0].strip() if review else ""
    if first_line == "VERDICT: LGTM":
        return False, ""
    body = review.split("\n", 1)[1].strip() if first_line.startswith("VERDICT:") else review
    return True, body


def run():
    target = find_target_agent()
    kind = target["agent"]
    if target.get("agent_status") not in READY_STATES:
        raise HerdrError(f"{kind}가 아직 작업 중이야 (상태: {target.get('agent_status')}).")

    # foreground_cwd is the agent process's own directory; the briefing may point at another worktree.
    cwd = target.get("foreground_cwd") or target.get("cwd")
    process_root = git_root(cwd)
    if not process_root:
        raise HerdrError(f"git 저장소가 아니야: {cwd}")

    name = reviewer_name(target["pane_id"])
    work_dir = os.path.join(STATE_DIR, name)
    os.makedirs(work_dir, exist_ok=True)

    # One review at a time per target pane, so a double key press is a no-op.
    with open(os.path.join(work_dir, "lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise HerdrError("이 pane의 리뷰가 이미 진행 중이야.") from None
        review_locked(target, name, work_dir, process_root)


def review_locked(target, name, work_dir, process_root):
    kind = target["agent"]
    notify("Claude 리뷰 준비", f"{kind}에게 작업 브리핑을 요청하는 중")
    started = time.time()
    brief, conversation = request_brief(target, work_dir)
    root = brief_worktree(brief, process_root)
    if not git(root, "status", "--porcelain").stdout.strip():
        raise HerdrError(f"리뷰할 변경사항이 없어 (git status가 깨끗함): {root}")

    reviewer = ensure_reviewer(name, target, root, work_dir)
    wait_until_ready(name, reviewer or {})

    review_file = fresh_review_file(work_dir)
    if brief:
        context = CONTEXT_WITH_BRIEF.format(brief=brief, conversation=conversation)
    else:
        context = CONTEXT_WITHOUT_BRIEF.format(conversation=conversation)
    notify("Claude 리뷰 시작", root + ("" if brief else " (브리핑 없음, 대화 기록으로 대신함)"))
    result = prompt_and_wait(
        name,
        REVIEW_PROMPT.format(kind=kind, root=root, context=context, review_file=review_file),
        REVIEW_TIMEOUT_MS,
    )
    status = (result.get("agent") or {}).get("agent_status") or (get_agent(name) or {}).get(
        "agent_status"
    )
    if status == "blocked":
        raise HerdrError(
            "리뷰 중 Claude Code가 권한 확인을 요청했어. 리뷰 pane에서 답해줘. 끝나면 다시 눌러서 결과를 보낼 수 있어."
        )

    if not os.path.exists(review_file):
        raise HerdrError("리뷰 파일이 만들어지지 않았어. 리뷰 pane을 확인해줘.")
    with open(review_file) as f:
        review = f.read().strip()

    elapsed = int(time.time() - started)
    send, body = parse_review(review)
    if not send:
        notify(
            "Claude 리뷰: 문제 없음", f"{elapsed}초 소요. {kind}에는 보내지 않았어.", sound="done"
        )
        return

    target_now = get_agent(target["pane_id"]) or {}
    if target_now.get("agent_status") not in READY_STATES:
        raise HerdrError(
            f"리뷰는 끝났지만 {kind}가 바쁜 상태라 보내지 않았어. 결과 파일: {review_file}"
        )
    herdr("agent", "prompt", target["pane_id"], SEND_PREFIX + body)
    notify("Claude 리뷰 결과 전달", f"{elapsed}초 소요. {kind}가 반영을 시작했어.", sound="done")


def main():
    try:
        run()
    except HerdrError as e:
        notify("Claude 리뷰 중단", str(e), sound="request")
        sys.exit(1)


if __name__ == "__main__":
    main()
