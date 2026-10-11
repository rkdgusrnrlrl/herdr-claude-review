#!/usr/bin/env python3
"""Review a coding agent's uncommitted work with Claude Code, then send the findings back.

Supported authoring agents: see TARGET_KINDS. Claude Code itself is not a target: the reviewer
is a Claude Code pane, so including it would make the reviewer pick itself.

Invoked by herdr as the `review` plugin action (default key: prefix+a).
"""
import fcntl
import hashlib
import json
import os
import subprocess
import sys
import time

HERDR = os.environ.get("HERDR_BIN_PATH", "herdr")
STATE_DIR = os.environ.get("HERDR_PLUGIN_STATE_DIR", "/tmp/herdr-claude-review")
CONFIG_DIR = os.environ.get("HERDR_PLUGIN_CONFIG_DIR", "")

REVIEW_TIMEOUT_MS = int(os.environ.get("CLAUDE_REVIEW_TIMEOUT_MS", 15 * 60 * 1000))
START_TIMEOUT_MS = 60 * 1000
USER_ANSWER_TIMEOUT_MS = 5 * 60 * 1000
READY_STATES = ("idle", "done")
# herdr agent kinds whose work can be reviewed.
TARGET_KINDS = ("cursor", "codex", "opencode")

REVIEW_PROMPT = """\
You are reviewing code that another coding agent ({kind}) just wrote in this repository.
This is a new review request: re-read the current changes even if you reviewed this repo before.

Review only this git worktree: {root}

1. Inspect its uncommitted changes. Run each of these as a separate, plain command (no pipes, loops,
   or `&&`, so they match the pre-approved permissions): `git status`, `git diff HEAD`,
   `git ls-files --others --exclude-standard`. Read new untracked files with the Read tool.
2. Review them for correctness bugs, security problems, missing edge cases, and clear quality issues.
   Report only actionable findings. Skip style nitpicks.
3. Write the result as Markdown to this exact file (overwrite it): {review_file}
   - The first line must be exactly `VERDICT: LGTM` if there is nothing worth changing,
     otherwise exactly `VERDICT: CHANGES`.
   - Then list each finding with file:line, the problem, and a concrete fix.
   - Write the findings in Korean.
4. Do not modify any other file. After writing the file, reply with just `done`.
"""

SEND_PREFIX = """\
아래는 Claude Code가 방금 작업한 변경사항을 리뷰한 결과야.
타당한 지적은 반영하고, 동의하지 않는 항목은 반영하지 말고 이유를 짧게 설명해줘.

"""


class HerdrError(Exception):
    pass


def herdr(*args, check=True):
    proc = subprocess.run([HERDR, *args], capture_output=True, text=True)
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
        raise HerdrError("이 탭에 리뷰 대상 agent가 여러 개야. 리뷰할 pane에 포커스를 두고 다시 눌러줘.")
    raise HerdrError(f"이 탭에서 리뷰 대상 agent({', '.join(TARGET_KINDS)})를 찾지 못했어.")


def git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)


def reviewer_name(target_pane_id):
    # Agent names must match [a-z][a-z0-9_-]{0,31}; pane ids are mixed case, so hash them.
    return "review-" + hashlib.sha1(target_pane_id.encode()).hexdigest()[:10]


def git_root(cwd):
    proc = git(cwd, "rev-parse", "--show-toplevel")
    return proc.stdout.strip() if proc.returncode == 0 else None


def ensure_reviewer(name, target, root, work_dir):
    """A Claude Code reviewer running in the same git worktree as the target agent."""
    existing = get_agent(name)
    if existing and existing.get("agent") == "claude":
        reviewer_cwd = existing.get("foreground_cwd") or existing.get("cwd")
        if reviewer_cwd and git_root(reviewer_cwd) == root:
            return existing
        # The target moved to another worktree since this reviewer started; replace our pane.
        if existing.get("agent_status") == "working":
            raise HerdrError("다른 worktree의 리뷰 pane이 아직 작업 중이야. 끝난 뒤 다시 눌러줘.")
        herdr("pane", "close", existing["pane_id"], check=False)

    pane = herdr(
        "pane", "split", target["pane_id"],
        "--direction", "right", "--cwd", root, "--no-focus",
    )["pane"]["pane_id"]
    herdr("pane", "rename", pane, "claude review", check=False)

    claude_args = [
        "--add-dir", work_dir,
        "--allowedTools",
        f"Edit(/{work_dir}/**)",
        "Bash(git status:*)", "Bash(git diff:*)", "Bash(git log:*)", "Bash(git show:*)",
        "Bash(git ls-files:*)",
    ]
    extra = os.path.join(CONFIG_DIR, "claude-args") if CONFIG_DIR else ""
    if extra and os.path.isfile(extra):
        with open(extra) as f:
            claude_args += [line.strip() for line in f if line.strip() and not line.startswith("#")]

    try:
        herdr(
            "agent", "start", name, "--kind", "claude", "--pane", pane,
            "--timeout", str(START_TIMEOUT_MS), "--", *claude_args,
        )
    except HerdrError:
        pass  # Usually the folder-trust dialog; wait_until_ready lets the user answer it.
    return get_agent(name)


def wait_until_ready(name, reviewer):
    if reviewer.get("agent_status") in READY_STATES:
        return
    notify("Claude Code 확인 필요", "리뷰 pane에서 질문에 답하면 리뷰를 이어서 진행해.", sound="request")
    try:
        herdr("agent", "wait", name, "--until", "idle", "--until", "done",
              "--timeout", str(USER_ANSWER_TIMEOUT_MS))
    except HerdrError:
        raise HerdrError("Claude Code가 준비되지 않았어. 리뷰 pane을 확인하고 다시 눌러줘.")


def run():
    target = find_target_agent()
    kind = target["agent"]
    if target.get("agent_status") not in READY_STATES:
        raise HerdrError(f"{kind}가 아직 작업 중이야 (상태: {target.get('agent_status')}).")

    # foreground_cwd is the agent process's own directory, i.e. the worktree it is editing.
    cwd = target.get("foreground_cwd") or target.get("cwd")
    root = git_root(cwd)
    if not root:
        raise HerdrError(f"git 저장소가 아니야: {cwd}")
    if not git(root, "status", "--porcelain").stdout.strip():
        raise HerdrError("리뷰할 변경사항이 없어 (git status가 깨끗함).")

    name = reviewer_name(target["pane_id"])
    work_dir = os.path.join(STATE_DIR, name)
    os.makedirs(work_dir, exist_ok=True)

    # One review at a time per target pane, so a double key press is a no-op.
    lock = open(os.path.join(work_dir, "lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise HerdrError("이 pane의 리뷰가 이미 진행 중이야.")

    reviewer = ensure_reviewer(name, target, root, work_dir)
    wait_until_ready(name, reviewer or {})

    # A fresh file name per run: a reused reviewer otherwise assumes it already wrote the file.
    for old in os.listdir(work_dir):
        if old.startswith("review-") and old.endswith(".md"):
            os.remove(os.path.join(work_dir, old))
    review_file = os.path.join(work_dir, f"review-{time.strftime('%Y%m%d-%H%M%S')}.md")

    notify("Claude 리뷰 시작", root)
    started = time.time()
    prompt = REVIEW_PROMPT.format(review_file=review_file, root=root, kind=kind)
    for attempt in range(2):
        try:
            result = herdr("agent", "prompt", name, prompt, "--wait", "--timeout", str(REVIEW_TIMEOUT_MS))
            break
        except HerdrError as e:
            # Claude Code reports idle a moment before its input box accepts text
            # (e.g. right after the trust dialog); the prompt is then dropped.
            if "agent_prompt_stalled" not in str(e) or attempt:
                raise
            time.sleep(3)
    status = (result.get("agent") or {}).get("agent_status") or (get_agent(name) or {}).get("agent_status")
    if status == "blocked":
        raise HerdrError("리뷰 중 Claude Code가 권한 확인을 요청했어. 리뷰 pane에서 답해줘. 끝나면 다시 눌러서 결과를 보낼 수 있어.")

    if not os.path.exists(review_file):
        raise HerdrError("리뷰 파일이 만들어지지 않았어. 리뷰 pane을 확인해줘.")
    with open(review_file) as f:
        review = f.read().strip()

    first_line = review.splitlines()[0].strip() if review else ""
    elapsed = int(time.time() - started)
    if first_line == "VERDICT: LGTM":
        notify("Claude 리뷰: 문제 없음", f"{elapsed}초 소요. {kind}에는 보내지 않았어.", sound="done")
        return

    body = review.split("\n", 1)[1].strip() if first_line.startswith("VERDICT:") else review
    target_now = get_agent(target["pane_id"]) or {}
    if target_now.get("agent_status") not in READY_STATES:
        raise HerdrError(f"리뷰는 끝났지만 {kind}가 바쁜 상태라 보내지 않았어. 결과 파일: {review_file}")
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
