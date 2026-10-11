# Claude Code 진입점

규칙은 `AGENTS.md`가 정본이다. 이 파일은 불러오기와 코드 지도만 둔다.

@AGENTS.md

## 코드 지도

| 파일 | 역할 |
|---|---|
| `herdr-plugin.toml` | 플러그인 매니페스트. `review` 액션이 `python3 review.py`를 부른다 |
| `review.py` | 전부. 아래 함수 순서대로 흐른다 |
| `tests/test_review.py` | herdr 없이 도는 테스트. 가짜 `herdr`로 호출을 기록한다 |
| `docs/DEVELOPMENT.md` | 설계 결정, 사용한 herdr 명령, 고친 문제, 알려진 제약 |

`review.py`의 흐름 (`main` → `run` → `review_locked`):

| 함수 | 하는 일 |
|---|---|
| `herdr` | herdr CLI 호출. JSON `result`를 돌려주고 실패하면 `HerdrError` |
| `find_target_agent` | 포커스 pane, 아니면 같은 탭의 유일한 대상 agent |
| `request_brief` · `extract_brief` | 브리핑 요청 → pane 화면에서 이번 nonce 블록만 잘라냄. 대화는 `conversation.txt` |
| `brief_worktree` · `worktrees` | 브리핑의 경로를 `git worktree list`와 대조해 리뷰할 worktree 결정 |
| `reviewer_name` | 대상 pane id → 리뷰어 agent 이름 |
| `ensure_reviewer` · `reviewer_args` | 리뷰 pane 재사용·교체·생성, `claude` 실행 인자 |
| `wait_until_ready` · `prompt_and_wait` | 신뢰 확인 대기, `agent_prompt_stalled` 한 번 재시도 |
| `fresh_review_file` · `parse_review` | 실행마다 새 결과 파일, `VERDICT:` 첫 줄로 전달 여부 판정 |
