"""review.py의 순수 로직 테스트. herdr는 띄우지 않고 가짜 함수로 대신한다."""

import re
import subprocess

import pytest

import review

NONCE = "a1b2c3d4"


def 브리핑_답(nonce=NONCE, worktree="/home/u/proj", prefix=""):
    """작성 agent가 채워서 답한 브리핑 블록을 pane 화면처럼 만든다."""
    lines = [
        review.BRIEF_START,
        f"brief-id: {nonce}",
        "요청 원문: add와 subtract 함수를 만들어줘",
        "목표/완료 기준: 두 함수가 동작한다",
        f"{review.WORKTREE_LABEL} {worktree}",
        "수정한 파일: calc.py",
        "하지 않은 것/남은 것: 없음",
        review.BRIEF_END,
    ]
    return "\n".join(prefix + line for line in lines)


class 가짜herdr:
    """review.herdr 대신 불린다. 호출을 기록하고, 정해 둔 응답이나 예외를 돌려준다."""

    def __init__(self, responses=None):
        self.calls = []
        self.responses = responses or {}

    def __call__(self, *args, check=True):
        self.calls.append(args)
        key = args[:2]
        response = self.responses.get(key, {})
        if isinstance(response, list):
            response = response.pop(0)
        if isinstance(response, Exception):
            if not check:
                return None
            raise response
        return response

    def called(self, *prefix):
        return [c for c in self.calls if c[: len(prefix)] == prefix]


@pytest.fixture(autouse=True)
def 알림_끄기(monkeypatch):
    monkeypatch.setattr(review, "notify", lambda *a, **k: None)


# ── 브리핑 블록 추출 ────────────────────────────────────────────


def test_이번_nonce가_있는_채운_블록을_꺼낸다():
    brief = review.extract_brief(브리핑_답(), NONCE)
    assert brief.splitlines()[0] == f"brief-id: {NONCE}"
    assert "요청 원문: add와 subtract 함수를 만들어줘" in brief
    assert review.BRIEF_START not in brief and review.BRIEF_END not in brief


def test_화면에_되풀이된_요청_템플릿은_브리핑으로_치지_않는다():
    # 템플릿에도 이번 nonce가 들어 있지만 자리표시자가 남아 있다.
    echoed = review.BRIEF_PROMPT.format(nonce=NONCE)
    assert review.extract_brief(echoed, NONCE) is None


def test_템플릿과_답이_같이_있으면_답을_고른다():
    text = review.BRIEF_PROMPT.format(nonce=NONCE) + "\n" + 브리핑_답()
    brief = review.extract_brief(text, NONCE)
    assert brief is not None
    assert review.BRIEF_PLACEHOLDER not in brief


def test_이전_실행의_브리핑은_고르지_않는다():
    assert review.extract_brief(브리핑_답(nonce="oldnonce"), NONCE) is None


def test_이전_브리핑과_이번_브리핑이_있으면_이번_것을_고른다():
    text = 브리핑_답(nonce="oldnonce", worktree="/old") + "\n" + 브리핑_답(worktree="/new")
    brief = review.extract_brief(text, NONCE)
    assert NONCE in brief and "/new" in brief and "/old" not in brief


def test_끝_표시가_없으면_브리핑이_없다():
    text = 브리핑_답().replace(review.BRIEF_END, "")
    assert review.extract_brief(text, NONCE) is None


@pytest.mark.parametrize("prefix", ["┃ ", "│ ", "▌ ", "> ", "• ", "● ", "⏺ ", "  ┃  "])
def test_TUI가_줄_앞에_붙인_테두리와_글머리를_떼어낸다(prefix):
    brief = review.extract_brief(브리핑_답(prefix=prefix), NONCE)
    assert brief is not None
    assert brief.splitlines()[0] == f"brief-id: {NONCE}"


def test_옆_패널_글자는_공백_세_칸_뒤부터_잘라낸다():
    # opencode는 오른쪽 안내 패널을 대화와 같은 줄에 그린다 (2026-10-11).
    text = 브리핑_답().replace(
        f"{review.WORKTREE_LABEL} /home/u/proj",
        f"{review.WORKTREE_LABEL} /home/u/proj      Context 12,345 tokens",
    )
    brief = review.extract_brief(text, NONCE)
    assert f"{review.WORKTREE_LABEL} /home/u/proj" in brief.splitlines()
    assert "Context" not in brief


def test_블록_안의_빈_줄은_버린다():
    text = 브리핑_답().replace("수정한 파일:", "\n\n수정한 파일:")
    assert "" not in review.extract_brief(text, NONCE).splitlines()


# ── 브리핑의 worktree 판별 ──────────────────────────────────────

MAIN = "/home/u/proj"
WT = "/home/u/proj-worktrees/feature-long-name"


@pytest.fixture
def 알려진_worktree(monkeypatch):
    monkeypatch.setattr(review, "worktrees", lambda root: [MAIN, WT])


def worktree_필드(*lines):
    return "\n".join(
        [f"brief-id: {NONCE}", *lines, "수정한 파일: calc.py", "하지 않은 것/남은 것: 없음"]
    )


def test_브리핑의_worktree가_알려진_경로면_그곳을_쓴다(알려진_worktree):
    brief = worktree_필드(f"{review.WORKTREE_LABEL} {WT}")
    assert review.brief_worktree(brief, MAIN) == WT


def test_줄바꿈된_worktree_경로도_찾는다(알려진_worktree):
    # TUI가 긴 경로를 강제 줄바꿈한다 (2026-10-11, opencode).
    brief = worktree_필드(
        f"{review.WORKTREE_LABEL} /home/u/proj-work", "trees/feature-lo", "ng-name"
    )
    assert review.brief_worktree(brief, MAIN) == WT


def test_백틱으로_감싼_경로도_찾는다(알려진_worktree):
    brief = worktree_필드(f"{review.WORKTREE_LABEL} `{WT}`")
    assert review.brief_worktree(brief, MAIN) == WT


def test_여러_worktree가_맞으면_가장_긴_경로를_고른다(알려진_worktree):
    # MAIN은 WT의 앞부분이라 WT를 적어도 MAIN이 같이 맞는다.
    brief = worktree_필드(f"{review.WORKTREE_LABEL} {WT}")
    assert review.brief_worktree(brief, "/somewhere") == WT


def test_다음_항목에_적힌_경로는_worktree로_보지_않는다(알려진_worktree):
    brief = "\n".join(
        [
            f"{review.WORKTREE_LABEL} 모름",
            f"수정한 파일: {WT}/calc.py",
            "하지 않은 것/남은 것: 없음",
        ]
    )
    assert review.brief_worktree(brief, MAIN) == MAIN


def test_모르는_경로면_프로세스_폴더의_git_루트를_쓴다(알려진_worktree):
    brief = worktree_필드(f"{review.WORKTREE_LABEL} /tmp/elsewhere")
    assert review.brief_worktree(brief, MAIN) == MAIN


@pytest.mark.parametrize("brief", [None, "", "brief-id: x\n요청 원문: 무언가"])
def test_worktree_항목이_없으면_프로세스_폴더의_git_루트를_쓴다(알려진_worktree, brief):
    assert review.brief_worktree(brief, MAIN) == MAIN


def test_opencode_화면에서_줄바꿈과_옆_패널이_섞여도_worktree를_찾는다(알려진_worktree):
    # 회귀 6: 경로가 줄바꿈되고 옆 패널 글자가 같은 줄에 섞여 worktree 판별에 실패했다 (2026-10-11).
    text = "\n".join(
        [
            f"┃ {review.BRIEF_START}",
            f"┃ brief-id: {NONCE}         Session",
            "┃ 요청 원문: add와 subtract 함수를 만들어줘",
            "┃ 목표/완료 기준: 두 함수가 동작한다     Context",
            f"┃ {review.WORKTREE_LABEL} /home/u/proj-worktrees/feat     12,345 tokens",
            "┃ ure-long-name                                     $0.00 spent",
            "┃ 수정한 파일: calc.py",
            "┃ 하지 않은 것/남은 것: 없음",
            f"┃ {review.BRIEF_END}",
        ]
    )
    brief = review.extract_brief(text, NONCE)
    assert review.brief_worktree(brief, MAIN) == WT


def test_git_worktree_목록을_읽는다(tmp_path):
    main = tmp_path / "main"
    wt = tmp_path / "wt"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q", str(main)], check=True)
    subprocess.run(
        [*git, "-C", str(main), "commit", "-q", "--allow-empty", "-m", "init"], check=True
    )
    subprocess.run([*git, "-C", str(main), "worktree", "add", "-q", str(wt)], check=True)

    assert review.worktrees(str(main)) == [str(main), str(wt)]
    assert review.git_root(str(wt)) == str(wt)


# ── VERDICT 판정 ────────────────────────────────────────────────


def test_LGTM이면_작성_agent에_보내지_않는다():
    assert review.parse_review("VERDICT: LGTM\n\n## 목표 달성\n달성") == (False, "")


def test_LGTM_뒤_공백은_무시한다():
    assert review.parse_review("VERDICT: LGTM  \n## 목표 달성") == (False, "")


def test_CHANGES면_판정_줄을_빼고_본문을_보낸다():
    send, body = review.parse_review("VERDICT: CHANGES\n\n## 발견 사항\n- calc.py:3 eval")
    assert send
    assert body == "## 발견 사항\n- calc.py:3 eval"


def test_판정_줄이_없으면_전체를_보낸다():
    text = "## 발견 사항\n- calc.py:3 eval"
    assert review.parse_review(text) == (True, text)


def test_확인_불가에_지적이_없으면_LGTM으로_쓰라고_지시한다():
    # 회귀 7: 요청을 못 찾았을 뿐 코드 문제가 없는데 CHANGES로 보냈다 (2026-10-11).
    prompt = " ".join(review.REVIEW_PROMPT.split())
    assert "otherwise exactly `VERDICT: LGTM` (this includes 확인 불가 with no findings" in prompt


# ── 리뷰어 이름 ─────────────────────────────────────────────────


@pytest.mark.parametrize("pane_id", ["w6:p2", "wB:p1", "W" * 100, ""])
def test_리뷰어_이름은_herdr_이름_규칙을_따른다(pane_id):
    assert re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", review.reviewer_name(pane_id))


def test_같은_pane이면_같은_리뷰어_이름이다():
    assert review.reviewer_name("w6:p2") == review.reviewer_name("w6:p2")


def test_대소문자만_다른_pane은_다른_리뷰어를_쓴다():
    assert review.reviewer_name("wB:p1") != review.reviewer_name("wb:p1")


# ── 테스트 중 발견해서 고친 문제 (docs/DEVELOPMENT.md) ───────────


def test_프롬프트가_멈추면_한_번_다시_보낸다(monkeypatch):
    # 회귀 1: 신뢰 확인 직후 입력창이 받기 전에 idle로 보고돼 프롬프트가 사라졌다.
    fake = 가짜herdr({("agent", "prompt"): [review.HerdrError("agent_prompt_stalled"), {"ok": 1}]})
    monkeypatch.setattr(review, "herdr", fake)
    monkeypatch.setattr(review.time, "sleep", lambda s: None)

    assert review.prompt_and_wait("review-x", "hi", 1000) == {"ok": 1}
    assert len(fake.called("agent", "prompt")) == 2


def test_두_번_멈추면_포기한다(monkeypatch):
    stalled = [review.HerdrError("agent_prompt_stalled"), review.HerdrError("agent_prompt_stalled")]
    fake = 가짜herdr({("agent", "prompt"): stalled})
    monkeypatch.setattr(review, "herdr", fake)
    monkeypatch.setattr(review.time, "sleep", lambda s: None)

    with pytest.raises(review.HerdrError):
        review.prompt_and_wait("review-x", "hi", 1000)
    assert len(fake.called("agent", "prompt")) == 2


def test_멈춤이_아닌_오류는_다시_보내지_않는다(monkeypatch):
    fake = 가짜herdr({("agent", "prompt"): [review.HerdrError("agent_not_found")]})
    monkeypatch.setattr(review, "herdr", fake)

    with pytest.raises(review.HerdrError):
        review.prompt_and_wait("review-x", "hi", 1000)
    assert len(fake.called("agent", "prompt")) == 1


def test_리뷰_파일은_실행마다_새_이름이고_이전_결과는_지운다(tmp_path):
    # 회귀 2: 재사용한 리뷰어가 같은 경로를 이미 썼다고 보고 파일을 쓰지 않았다.
    (tmp_path / "review-20260101-000000.md").write_text("old")
    (tmp_path / "conversation.txt").write_text("keep")
    (tmp_path / "lock").write_text("")

    path = review.fresh_review_file(str(tmp_path))

    assert re.fullmatch(r"review-\d{8}-\d{6}\.md", path.rsplit("/", 1)[1])
    assert sorted(p.name for p in tmp_path.iterdir()) == ["conversation.txt", "lock"]
    assert "new review request" in review.REVIEW_PROMPT


def test_리뷰어에게_git_명령을_하나씩_실행하라고_한다():
    # 회귀 3: `git status && git diff`처럼 묶은 명령은 Bash(git diff:*) 허용에 맞지 않았다.
    prompt = " ".join(review.REVIEW_PROMPT.split())
    assert "as a separate, plain command (no pipes, loops, or `&&`" in prompt
    for cmd in ("`git status`", "`git diff HEAD`", "`git ls-files --others --exclude-standard`"):
        assert cmd in prompt


def test_리뷰어는_결과_폴더_쓰기와_git_읽기만_허용받는다(monkeypatch):
    monkeypatch.setattr(review, "CONFIG_DIR", "")
    args = review.reviewer_args("/state/review-x")

    assert args[:2] == ["--add-dir", "/state/review-x"]
    allowed = args[args.index("--allowedTools") + 1 :]
    assert "Edit(//state/review-x/**)" in allowed
    assert "Bash(git ls-files:*)" in allowed
    assert all(a.startswith(("Edit(", "Bash(git ")) for a in allowed)


def test_claude_args_파일의_주석과_빈_줄은_건너뛴다(monkeypatch, tmp_path):
    (tmp_path / "claude-args").write_text("# 모델 지정\n--model\n\n  opus  \n")
    monkeypatch.setattr(review, "CONFIG_DIR", str(tmp_path))

    assert review.reviewer_args("/w")[-2:] == ["--model", "opus"]


def test_claude_args_파일이_없으면_기본_인자만_쓴다(monkeypatch, tmp_path):
    monkeypatch.setattr(review, "CONFIG_DIR", str(tmp_path))
    assert review.reviewer_args("/w")[-1] == "Bash(git ls-files:*)"


def test_준비된_리뷰어는_기다리지_않는다(monkeypatch):
    fake = 가짜herdr()
    monkeypatch.setattr(review, "herdr", fake)
    review.wait_until_ready("review-x", {"agent_status": "idle"})
    assert fake.calls == []


def test_신뢰_확인_중이면_사용자가_답할_때까지_기다린다(monkeypatch):
    # 회귀 4: 처음엔 알림만 하고 끝내서 사용자가 키를 다시 눌러야 했다.
    fake = 가짜herdr()
    monkeypatch.setattr(review, "herdr", fake)
    review.wait_until_ready("review-x", {"agent_status": "blocked"})

    (call,) = fake.called("agent", "wait")
    assert call[2] == "review-x"
    assert "idle" in call and "done" in call
    assert str(review.USER_ANSWER_TIMEOUT_MS) in call


def test_기다려도_준비되지_않으면_중단한다(monkeypatch):
    fake = 가짜herdr({("agent", "wait"): review.HerdrError("timeout")})
    monkeypatch.setattr(review, "herdr", fake)
    with pytest.raises(review.HerdrError, match="준비되지 않았어"):
        review.wait_until_ready("review-x", {})


@pytest.fixture
def 리뷰어_환경(monkeypatch):
    """ensure_reviewer가 부르는 herdr·git을 가짜로 바꾼다. 기존 리뷰어는 /old 에서 돌고 있다."""
    existing = {"agent": "claude", "pane_id": "w1:p9", "cwd": "/old", "agent_status": "idle"}
    agents = {"review-x": existing}
    fake = 가짜herdr({("pane", "split"): {"pane": {"pane_id": "w1:p10"}}})
    monkeypatch.setattr(review, "herdr", fake)
    monkeypatch.setattr(review, "get_agent", agents.get)
    monkeypatch.setattr(review, "git_root", lambda cwd: cwd)
    monkeypatch.setattr(review, "CONFIG_DIR", "")
    return fake, existing


TARGET = {"agent": "cursor", "pane_id": "w1:p1"}


def test_같은_worktree의_리뷰어는_재사용한다(리뷰어_환경):
    fake, existing = 리뷰어_환경
    assert review.ensure_reviewer("review-x", TARGET, "/old", "/state") is existing
    assert fake.calls == []


def test_다른_worktree의_리뷰어는_닫고_새로_띄운다(리뷰어_환경):
    # 회귀 5: 작성 agent가 다른 worktree로 옮겨도 이전 worktree의 리뷰어를 재사용했다.
    fake, _ = 리뷰어_환경
    review.ensure_reviewer("review-x", TARGET, "/new", "/state")

    assert fake.called("pane", "close", "w1:p9")
    (split,) = fake.called("pane", "split")
    assert split[2] == "w1:p1"
    assert split[split.index("--cwd") + 1] == "/new"
    (start,) = fake.called("agent", "start")
    assert start[start.index("--pane") + 1] == "w1:p10"


def test_다른_worktree의_리뷰어가_작업_중이면_닫지_않고_중단한다(리뷰어_환경):
    fake, existing = 리뷰어_환경
    existing["agent_status"] = "working"
    with pytest.raises(review.HerdrError, match="아직 작업 중"):
        review.ensure_reviewer("review-x", TARGET, "/new", "/state")
    assert not fake.called("pane", "close")


def test_claude_시작이_실패해도_대기_단계로_넘긴다(리뷰어_환경):
    # 폴더 신뢰 확인에서 agent start가 시간 초과로 실패한다. 사용자가 답하는 건 wait_until_ready가 기다린다.
    fake, _ = 리뷰어_환경
    fake.responses[("agent", "start")] = review.HerdrError("timeout")
    assert review.ensure_reviewer("review-x", TARGET, "/new", "/state") is not None
