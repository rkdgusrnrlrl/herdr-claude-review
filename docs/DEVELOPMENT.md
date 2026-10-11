# 개발 기록

작성일: 2026-10-11 / herdr 0.9.3, Claude Code 2.1.293 기준

## 목표

herdr에서 코딩 agent(처음엔 Cursor, 이후 Codex·opencode로 확장)가 코드 작업을 끝내면,
Claude Code를 별도 pane으로 띄워 리뷰를 받고 그 결과를 다시 작성 agent pane으로 전달한다.

## 구조

```
prefix+a
  └─ herdr: plugin action rkdgusrnrlrl.claude-review.review 실행 (review.py)
       ├─ find_target_agent()   포커스 pane 또는 같은 탭의 대상 agent (TARGET_KINDS)
       ├─ request_brief()       작성 agent에게 브리핑 요청 → pane에서 블록 추출, 대화는 파일로 저장
       ├─ brief_worktree()      브리핑의 worktree 경로 검증, 실패 시 프로세스 폴더의 git 루트
       ├─ ensure_reviewer()     리뷰 pane 생성/재사용/교체 + claude 실행
       ├─ wait_until_ready()    신뢰 확인 등 사용자 응답 대기
       ├─ agent prompt --wait   리뷰 요청, 완료까지 대기
       └─ agent prompt          리뷰 결과를 작성 agent에 전달
```

## 사용한 herdr 기능

herdr 플러그인은 별도 SDK가 없고 **herdr CLI 전체가 API**다. 스크립트는 `HERDR_BIN_PATH`로 CLI를 호출한다.

| 용도 | 명령 |
|---|---|
| 대상 찾기 | `agent get <pane>`, `agent list` |
| 리뷰 pane 생성 | `pane split <target-pane> --direction right --cwd <root> --no-focus` |
| Claude Code 실행 | `agent start <name> --kind claude --pane <id> -- <claude args>` |
| 리뷰 요청/대기 | `agent prompt <name> <text> --wait --timeout <ms>` |
| 준비 대기 | `agent wait <name> --until idle --until done` |
| 결과 전달 | `agent prompt <target-pane> <text>` |
| 브리핑 요청 / 대화 읽기 | `agent prompt <target-pane> <brief> --wait`, `agent read <target-pane> --source recent-unwrapped --lines 2000` |
| 알림 | `notification show <title> --body ... --sound ...` |
| 교체 시 정리 | `pane close <id>` |

플러그인이 받는 컨텍스트(실측):

```json
{"workspace_id":"w6","tab_id":"w6:t2","focused_pane_id":"w6:p2",
 "focused_pane_agent":"claude","focused_pane_status":"idle",
 "focused_pane_cwd":"...","invocation_source":"cli", ...}
```

`HERDR_PANE_ID`, `HERDR_TAB_ID`에도 포커스된 pane/탭이 들어온다.

## 설계 결정

| 결정 | 이유 |
|---|---|
| **키바인딩 수동 실행** (자동 이벤트 훅 아님) | 자동이면 작성 agent가 리뷰를 반영하고 다시 `done`이 될 때마다 리뷰가 반복되는 루프 위험. 사소한 작업은 건너뛸 수 있음 |
| `prefix+a` | `prefix+r`은 herdr 기본 resize_mode |
| 대화형 Claude Code pane (헤드리스 `claude -p` 아님) | 리뷰 과정을 보고 추가 질문 가능 |
| 결과를 **파일로** 받음 | pane 화면 읽기는 스크롤/줄바꿈으로 잘리기 쉬움 |
| 첫 줄 `VERDICT: LGTM/CHANGES` | 문제 없을 때 작성 agent에 불필요한 프롬프트를 보내지 않기 위해 |
| 리뷰 pane을 대상 pane마다 하나씩 재사용 | 빠르고, 이전 리뷰 맥락으로 반영 여부 확인 가능. 대화가 길어지면 pane을 닫으면 다음에 새로 뜸 |
| agent 이름 `review-<sha1(pane id)[:10]>` | 이름 규칙 `[a-z][a-z0-9_-]{0,31}`인데 pane id는 대소문자 섞임(`wB:p1`). 사용자의 다른 Claude 세션과 충돌 방지 |
| 리뷰 범위 = 대상 agent의 **worktree 루트** | 작업을 worktree로 나눠서 하므로 다른 agent의 변경과 섞이지 않음 |
| 권한은 CLI 인자로만 | 사용자 Claude Code 설정 파일을 수정하지 않기 위해 |
| `fcntl.flock` 잠금 | 키를 두 번 눌러도 한 번만 실행 |
| Python 표준 라이브러리만 | 이 환경에 `jq` 없음 |
| 대상 = `cursor`, `codex`, `opencode` | 대상 판별만 agent 종류에 의존하고, 나머지(`agent prompt/wait`, 상태값, `foreground_cwd`)는 herdr 공통 API라 그대로 동작 |
| **Claude Code는 대상에서 제외** | 리뷰어가 Claude Code pane이라 포함하면 리뷰 pane에서 키를 눌렀을 때 자기 자신을 대상으로 잡음. 같은 모델끼리 리뷰하는 한계도 있음. 넣으려면 `review-` 이름의 리뷰어 제외 처리 필요 |
| 플러그인 ID `rkdgusrnrlrl.claude-review` | GitHub 사용자명 기반. 처음엔 로컬 폴더명을 딴 `helper.claude-review`였음 |
| **목표 달성 확인 = 짧은 브리핑 + 원본 대화는 필요할 때만** | 대화 전체를 리뷰어에게 주면(Cursor 374줄 ≈ 8~10k 토큰) 리뷰 pane 재사용으로 매번 누적된다. 작성 agent에게 물어보기만 하면 agent의 해석이라 원래 요청과 어긋날 수 있다. 절충: 요청 원문을 인용한 20줄 브리핑만 넘기고(≈200~500 토큰), 대화는 파일로 두고 리뷰어가 필요할 때만 검색 |
| 브리핑은 채팅 응답으로 받아 pane에서 추출 | 파일로 쓰게 하면 Cursor/Codex/opencode 샌드박스에서 작업 폴더 밖 쓰기 권한 문제가 생김 |
| `brief-id` nonce + 템플릿 자리표시자 검사 | pane에는 프롬프트 템플릿(같은 표시 포함)과 이전 실행의 브리핑도 남아 있음. 이번 nonce가 있고 자리표시자가 없는 블록만 채택 |
| worktree는 경로 파싱 대신 `git worktree list`와 대조 | TUI가 긴 경로를 강제 줄바꿈함. 필드의 공백을 모두 지운 문자열에 알려진 worktree 경로가 들어 있는지로 판단, 가장 긴 것 채택 |
| 확인 불가 + 지적 없음 = LGTM | 작성 agent에게 보내도 반영할 것이 없음 |
| **herdr 마켓플레이스 비노출** | 마켓플레이스는 GitHub 토픽 `herdr-plugin`이 달린 공개 저장소를 30분마다 자동 수집한다. 당분간 노출하지 않기 위해 이 토픽을 달지 않는다. `herdr plugin install rkdgusrnrlrl/herdr-claude-review`로 직접 설치는 가능 |

## 테스트

scratch 저장소에 Cursor / Codex / opencode / Claude Code를 실제로 띄워서 확인했다.
(CLI의 `plugin action invoke`는 UI 포커스 pane을 대상으로 하므로, 스크립트를 직접 실행하면서
`HERDR_PANE_ID`로 대상 pane을 지정했다.)

| 시나리오 | 결과 |
|---|---|
| 버그 3개(`eval`, bare `except`, 파일 핸들 누수) 리뷰 | 3건 모두 지적 → Cursor가 3건 반영, 반영 안 한 제안은 이유 설명 |
| 수정 후 재리뷰 | `VERDICT: LGTM` → Cursor에 전송 안 함 |
| 처음 보는 폴더 (신뢰 확인) | 알림 후 대기 → 답하자 이어서 진행 |
| worktree A → 같은 pane에서 B로 Cursor 이동 | 리뷰어가 A에서 실행돼 A 파일만 리뷰 → B로 옮기자 이전 pane 닫고 B에서 새로 실행, B 파일만 리뷰 |
| 키바인딩 설정 반영 | `reload-config` 진단 없음 (applied) |
| Codex 대상 | 리뷰 전달 성공, Codex가 리뷰 내용 수신 확인 (이후 응답은 Codex 자체 모델 설정 오류로 실패, 플러그인과 무관) |
| opencode 대상 | 리뷰 전달 → opencode가 `eval`을 `ast.literal_eval` + `with open`으로 수정 |
| Claude pane에서 실행 | "리뷰 대상 agent(cursor, codex, opencode)를 찾지 못했어"로 중단 |
| 목표 확인: agent 프로세스는 main, 작업은 별도 worktree, 요청한 두 함수 중 하나를 일부러 삭제 (Cursor) | 브리핑으로 worktree를 찾아 그곳에서 리뷰. "부분 달성, subtract 누락, 브리핑의 '남은 것: 없음'은 실제와 다름" 지적 |
| 같은 시나리오 (opencode) | 1차: 경로가 줄바꿈되고 옆 패널 글자가 섞여 worktree 판별 실패 → 수정 후 동일하게 부분 달성 판정, 요청하지 않은 `__pycache__`까지 지적 |
| 브리핑 실패 (Codex, 모델 설정 오류로 응답 못함) | 대화 기록으로 대체 → 요청을 못 찾아 "확인 불가" + 지적 없음 → LGTM, 전송 안 함 |

**아직 검증하지 못한 것**: 실제로 `prefix+a`를 눌러 herdr가 액션을 실행하는 경로.
문제가 생기면 `herdr plugin log list --plugin rkdgusrnrlrl.claude-review`부터 확인.

## 테스트 중 발견해서 고친 문제

아래 1~7번은 모두 `tests/test_review.py`에 회귀 테스트가 있다 (테스트 안의 `회귀 N` 주석).

1. **신뢰 확인 직후 프롬프트 유실**
   Claude Code는 입력창이 텍스트를 받기 조금 전에 `idle`로 보고된다. 그 사이 보낸 프롬프트가 사라지고
   `agent_prompt_stalled`가 난다. → 3초 후 한 번 재시도.
2. **재사용한 리뷰어가 결과 파일을 안 씀**
   같은 경로의 파일을 이전에 썼다고 판단해서 쓰지 않고 `done`만 답했다.
   → 실행마다 파일 이름에 타임스탬프를 넣고, 프롬프트에 "새 리뷰 요청"이라고 명시.
3. **복합 명령이 권한 확인에 걸림**
   `git status && git diff ... ; for f in ...` 같은 명령은 `Bash(git diff:*)` 허용 규칙에 매칭되지 않는다.
   → 프롬프트에서 명령을 하나씩 실행하고 새 파일은 Read 도구로 읽게 함, `git ls-files` 허용 추가.
4. **첫 실행 시 신뢰 확인에서 바로 실패**
   처음엔 알림 후 종료했는데, 다시 눌러야 해서 불편했다. → 사용자가 답할 때까지 최대 5분 대기.
5. **reviewer 재사용 시 worktree 불일치**
   같은 pane에서 Cursor를 다른 worktree로 옮기면 이전 worktree의 리뷰어를 재사용했다.
   → 재사용 전 git 루트 비교, 다르면 이전 pane을 닫고 새로 띄움.
6. **opencode 브리핑의 worktree 경로가 깨짐**
   opencode는 긴 줄을 강제 줄바꿈하고 오른쪽 안내 패널 글자가 같은 줄에 섞인다.
   → 공백 3칸 이상 뒤는 잘라내고, 경로는 `git worktree list`와 대조해 판별.
7. **확인 불가인데 CHANGES로 전송**
   요청을 못 찾았을 뿐 코드 문제가 없는데도 작성 agent에 리뷰를 보냈다. → 판정 규칙 수정.

## 알려진 제약

- **시작 화면도 `idle`로 보고됨**: Cursor의 폴더 신뢰 확인, Codex의 업데이트 안내·훅 검토 화면에 있을 때도
  herdr가 `idle`로 보고해서, 리뷰 결과가 그 화면에 입력될 수 있다(테스트에서 Cursor, Codex 모두 재현).
  작업을 마친 agent에서 누르는 실제 사용에서는 발생하지 않는다.
- **브리핑 턴**: 리뷰할 때마다 작성 agent 대화에 브리핑 요청 한 턴이 남고 10~30초가 더 걸린다.
- **브리핑 추출은 화면 텍스트 기반**: agent TUI가 크게 바뀌면 추출이 실패할 수 있다. 실패하면 대화 기록으로 대체하므로 리뷰는 계속된다.
- **리뷰어 권한 모드**: 평소 Claude Code 설정이 auto mode면 리뷰어도 auto mode로 뜬다.
  "다른 파일 수정 금지"는 프롬프트 지시일 뿐 권한으로 막혀 있지 않다.
- **재시도 중복 가능성**: `agent_prompt_stalled`인데 실제로는 입력창에 텍스트가 남아 있었다면
  재시도로 두 번 입력될 수 있다(테스트에서는 입력창이 비어 있었음).
- 리뷰 세션은 herdr agent 목록과 `claude --resume` 목록에 남고, 토큰은 평소 Claude Code 사용량에 포함된다.

## 다음에 해볼 만한 것

- 리뷰어를 읽기 전용 권한 모드로 실행 (`--permission-mode`)
- 리뷰 프롬프트에 "CLAUDE.md 규칙 위반도 지적" 추가
- Claude Code를 대상에 포함 (리뷰어 제외 처리 필요), 대상 목록을 설정 파일로 지정
- 리뷰어를 Claude Code 외 agent로 바꾸기 (`--allowedTools` 등 Claude 전용 인자를 agent별로 분리해야 함)
- 언어 옵션 (현재 한국어 고정)
- 리뷰 결과를 보고 나서 전달하도록 키 분리 (`prefix+a` 리뷰만 / 다른 키로 전달)
- 자동 모드: `[[startup]]`에서 `pane.agent_status_changed` 이벤트 구독, 반복 횟수 제한 필요
- 마켓플레이스 공개: GitHub 저장소에 `herdr-plugin` 토픽 추가
