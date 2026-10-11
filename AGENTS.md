# herdr-claude-review — 에이전트 작업 규칙

herdr 플러그인. 코딩 agent(Cursor, Codex, opencode)가 끝낸 작업을 Claude Code가 리뷰하고 결과를 돌려보낸다.

이 파일이 에이전트 작업 규칙의 정본이다. 왜 이렇게 만들었는지(설계 결정, 테스트 중 고친 문제,
알려진 제약)는 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

## 먼저 읽을 것

1. `README.md` — 무엇인지, 설치, 동작 순서
2. 이 파일
3. 동작을 바꾸는 일이면 `docs/DEVELOPMENT.md`의 설계 결정과 알려진 제약

저장소 전체를 다시 훑지 않는다. 코드는 `review.py` 하나다.

## 어기면 깨지는 것

- **main 체크아웃은 실사용 중인 플러그인이다.** `herdr plugin link`로 이 폴더가 연결돼 있어서 main에서
  파일을 고치면 저장하는 순간 실제 `prefix+a`가 바뀐다. 개발은 반드시 worktree에서 한다.
- **`review.py`는 python3 표준 라이브러리만 쓴다.** herdr가 venv 없이 `python3 review.py`로 실행한다.
  런타임 의존성을 추가하지 않는다. `pyproject.toml`의 `dev`(ruff, pytest)는 개발 도구일 뿐이다.
- **public 저장소다.** 개인 홈 경로, 사용자 이름, 토큰, 실제 pane 대화 기록이나 리뷰 결과를 커밋하지 않는다.
  테스트 데이터는 `/home/u/proj` 같은 가짜 경로를 쓴다.
- **브리핑 형식과 추출 코드는 짝이다.** `BRIEF_PROMPT`의 표시·라벨·자리표시자를 바꾸면 `extract_brief`,
  `brief_worktree`와 테스트를 같이 맞춘다. 화면 텍스트에서 잘라내는 방식이라 작은 변경에도 추출이 깨진다.
- **`VERDICT:` 첫 줄 규칙은 `REVIEW_PROMPT`와 `parse_review`가 짝이다.** 한쪽만 바꾸면 LGTM인데 보내거나
  지적이 있는데 안 보낸다.
- **리뷰어 권한은 `claude` 실행 인자(`reviewer_args`)로만 준다.** 사용자의 `~/.claude/settings.json`을
  건드리지 않는다.
- **Claude Code를 `TARGET_KINDS`에 넣지 않는다.** 리뷰어 pane이 자기 자신을 대상으로 잡는다.
- **`herdr-plugin.toml`의 `id`를 바꾸지 않는다.** 사용자의 키바인딩과 상태·설정 폴더 경로가 이 id 기준이다.

## 검사

```bash
./check.sh      # ruff check → ruff format --check → pytest
```

커밋 전에 반드시 통과시킨다. 건너뛰거나 실패한 검사를 통과했다고 쓰지 않는다.

- 테스트는 herdr를 띄우지 않는다. `review.herdr`·`get_agent` 같은 호출은 가짜 함수로 바꾼다.
  `git`만 임시 폴더에서 실제로 부른다.
- herdr를 거치는 실제 경로(`prefix+a` → 브리핑 → 리뷰 pane → 결과 전달)는 테스트가 덮지 않는다.
  동작이 바뀌는 변경이면 README의 "로그와 디버깅"대로 직접 돌려 보고, 못 했으면 PR에 못 했다고 쓴다.

## 작업 방식

- 새 worktree에서는 venv를 따로 만든다: `uv venv && uv pip install -e ".[dev]"`.
  WSL에서 `which uv`가 `/mnt/c/`로 시작하면 Windows 것이라 잘못 부른 것이다.
- 여러 군데를 건드리거나 구조가 바뀌는 일은 손대기 전에 접근법을 먼저 설명한다. 단순 수정은 바로 한다.
- `review.py`의 주석·독스트링은 영어로 쓴다 (공개 플러그인이고 기존 코드가 영어다).
  사용자에게 보이는 알림 문구와 리뷰 결과는 한국어다.
- 테스트 이름, 커밋 메시지는 한국어로 쓴다. 테스트 함수명은 한국어 문장이다.
- 주석은 무엇이 아니라 **왜**를 적는다. 겪은 일이 이유면 날짜를 붙인다 (`(2026-10-11)`).
- 커밋 메시지는 `<종류>: <요약>`, 본문에 왜 했는지와 의도를 쓴다.
- 테스트 중 문제를 찾아 고치면 `docs/DEVELOPMENT.md`의 "테스트 중 발견해서 고친 문제"에 적고 회귀 테스트를 더한다.

## 하지 말 것

- 요청과 관계없는 리팩터, 문서 정리를 함께 하지 않는다. 발견한 문제는 이슈로 남긴다.
- 마켓플레이스 노출(GitHub 토픽 `herdr-plugin`)을 정하지 않는다. 사용자가 정한다.

<!-- wf:begin agent v0.2.0 sha=602b05ee285b -->
## 이슈·PR 관리 (issue-harness)

자세한 규칙은 [`docs/WORKFLOW.md`](docs/WORKFLOW.md). 요점:

- 세션 시작과 끝에 `wf status --brief`로 현황을 보고 경고부터 처리한다.
- 착수·전환은 `wf issue start|pause|block|unblock|replace`로만 한다. 이 명령이 다루는 상태
  라벨을 손으로 맞추지 않는다. 손으로 바꾸는 것은 PR 라벨(`PR:리뷰 중`·`PR:수정 중`·`PR:리뷰 완료`)과 merge 뒤 `상태:QA 대기`,
  결정을 기다리던 막힘 이슈를 결정이 나온 뒤 되돌릴 때뿐이다.
- 한 이슈 = 한 브랜치·worktree = 한 PR. 작업 중 발견한 다른 일은 새 이슈로 남긴다.
- PR 본문은 모든 AC를 채웠을 때만 `Closes #N`, 아니면 `Refs #N`.
- merge 뒤 AC를 다시 확인한다. 수동 확인이 남으면 `상태:QA 대기`, 아니면 닫는다.
- 오래 머문 일은 `wf review`로 유지·닫기·올리기 중 하나를 결정한다.
- merge와 이슈 종료는 사용자가 정한다. 명시적 요청 없이 merge하지 않는다.
<!-- wf:end agent -->
