# herdr-claude-review

[herdr](https://herdr.dev) 플러그인. 코딩 agent(Cursor, Codex, opencode)가 작업을 마친 pane에서
키 하나를 누르면 **Claude Code**가 옆 pane에서 변경사항을 리뷰하고, 지적할 점이 있으면 그 결과를
작성 agent에 다시 전달한다. 코드 품질뿐 아니라 **원래 요청한 작업 목표를 달성했는지**도 확인한다.

```
┌─────────────────────┐   prefix+a   ┌─────────────────────┬─────────────────────┐
│ Cursor/Codex/       │ ───────────▶ │ 작성 agent          │ Claude Code (리뷰)  │
│ opencode (작업 완료) │              │ ◀── 리뷰 결과 전달 ──│ git diff HEAD 리뷰   │
└─────────────────────┘              └─────────────────────┴─────────────────────┘
```

리뷰는 작성 agent 안의 모델 선택이 아니라, 별도 프로세스로 띄운 Claude Code CLI(`claude`)가 한다.

## 리뷰 대상 agent

| agent | 지원 |
|---|---|
| Cursor (`cursor-agent`) | ✅ |
| Codex | ✅ |
| opencode | ✅ |
| Claude Code | ❌ 리뷰어가 Claude Code pane이라 제외 |

대상 목록은 `review.py`의 `TARGET_KINDS`에 있다. herdr가 인식하는 agent 종류 이름(`herdr agent start --help`의 `--kind` 값)을 쓴다.

## 요구사항

- herdr 0.9.3 이상
- `claude` (Claude Code CLI)와 리뷰받을 agent CLI가 PATH에 있을 것
- 해당 agent의 herdr 연동이 설치되어 있을 것 (`herdr integration status`로 확인, 없으면 `herdr integration install <agent>`)
- `python3` (표준 라이브러리만 사용), `git`
- Linux에서 테스트됨 (macOS는 미검증)

## 설치

```bash
herdr plugin install rkdgusrnrlrl/herdr-claude-review
```

`~/.config/herdr/config.toml`에 키바인딩 추가:

```toml
[[keys.command]]
key = "prefix+a"
type = "plugin_action"
command = "rkdgusrnrlrl.claude-review.review"
description = "claude code review"
```

```bash
herdr server reload-config
```

> `prefix+r`은 herdr 기본 resize_mode 키라서 `prefix+a`를 쓴다.

플러그인과 키바인딩은 사용자 전역이라 모든 workspace / session에서 동작한다.

### 로컬 개발용 설치

저장소를 clone해서 링크하면 코드를 고칠 때 재설치 없이 바로 반영된다.

```bash
git clone https://github.com/rkdgusrnrlrl/herdr-claude-review.git
herdr plugin link "$PWD/herdr-claude-review"
```

코드를 고칠 때의 규칙과 검사(`./check.sh`)는 [AGENTS.md](AGENTS.md).

## 사용법

1. 작성 agent가 작업을 마치면(사이드바 Done/idle) 그 pane에 포커스를 둔다
2. `prefix+a` (기본 `ctrl+b` → `a`)
3. 알림을 기다린다
   - **Claude 리뷰 결과 전달**: 리뷰 내용이 작성 agent에 프롬프트로 들어가고 반영을 시작한다
   - **Claude 리뷰: 문제 없음**: 작성 agent에는 아무것도 보내지 않는다
   - **Claude 리뷰 중단**: 알림 본문에 이유가 나온다

키를 누른 pane이 리뷰 대상이 아니면 같은 탭의 대상 agent를 찾는다(하나일 때만).

## 동작 상세

1. 대상 agent pane을 찾고 상태가 `idle`/`done`인지 확인한다
2. **작업 브리핑 요청**: 작성 agent에게 아래 형식의 짧은 브리핑(20줄 이내)을 채팅으로 답하게 한다

   ```
   <<<REVIEW-BRIEF
   brief-id: <이번 요청 고유값>
   요청 원문: <사용자가 처음 요청한 문장 그대로>
   목표/완료 기준: ...
   작업한 worktree 경로: ...
   수정한 파일: ...
   하지 않은 것/남은 것: ...
   REVIEW-BRIEF>>>
   ```

   플러그인이 pane 화면에서 이 블록만 잘라낸다(LLM 토큰 없음). pane 대화 전체는 `conversation.txt`로 저장만 한다
3. **리뷰할 worktree 결정**: 브리핑의 worktree 경로가 같은 저장소의 `git worktree list`에 있으면 그곳을,
   아니면 agent 프로세스 작업 폴더의 git 루트를 쓴다. 커밋 안 된 변경이 없으면 중단한다
   (agent가 프로세스 폴더는 메인 저장소에 둔 채 다른 worktree 파일을 고치는 경우가 있어서다)
4. 대상 오른쪽에 `claude review` pane을 만들고 그 worktree에서 Claude Code를 띄운다
   - 같은 대상 pane의 리뷰 pane이 이미 있고 같은 worktree면 **재사용**한다(이전 리뷰를 기억하므로 "지적이 반영됐는지"도 판단한다)
   - 대상 agent가 다른 worktree로 옮겨졌으면 이전 리뷰 pane을 닫고 새로 띄운다
5. Claude Code에게 브리핑과 변경사항(`git status` / `git diff HEAD` / 새 파일)을 주고 리뷰 결과를 Markdown 파일로 쓰게 한다
   - 리뷰어에게는 **브리핑만** 넘기고, `conversation.txt`는 브리핑이 부족하거나 변경과 맞지 않을 때만 검색하게 한다
   - 브리핑을 못 받으면 `conversation.txt`에서 요청을 찾게 한다
   - 결과 형식: 첫 줄 `VERDICT: LGTM|CHANGES`, `## 목표 달성`(달성 / 부분 달성 / 미달성 / 확인 불가), `## 발견 사항`(`file:line`, 문제, 수정안), 한국어
   - 목표를 부분 달성·미달성했거나 지적 사항이 있으면 `CHANGES`. 확인 불가인데 지적 사항이 없으면 보낼 게 없으므로 `LGTM`
6. `CHANGES`면 리뷰 본문을 "타당한 지적은 반영하고, 동의하지 않으면 이유를 설명해줘"라는 안내와 함께 작성 agent에 보낸다

### 리뷰용 Claude Code

- 일반 Claude Code 세션이라 worktree의 `CLAUDE.md`, `~/.claude/CLAUDE.md`를 평소처럼 읽는다
  (gitignore된 `CLAUDE.local.md`는 새 worktree에 없으면 못 읽는다)
- 실행 시 인자로만 권한을 준다. 설정 파일(`~/.claude/settings.json`)은 건드리지 않는다
  - `--add-dir <결과 폴더>`, 결과 폴더 쓰기 허용
  - `git status|diff|log|show|ls-files` 허용
- agent 이름은 `review-<대상 pane id 해시>`라서 사용자가 띄운 다른 Claude 세션과 섞이지 않는다
- 처음 여는 폴더면 폴더 신뢰 확인이 뜬다. 리뷰 pane에서 답하면 최대 5분 기다렸다가 이어서 진행한다

## 설정

| 항목 | 방법 | 기본값 |
|---|---|---|
| Claude Code 추가 인자 | `$(herdr plugin config-dir rkdgusrnrlrl.claude-review)/claude-args`에 한 줄에 하나씩 (`#` 주석 가능). 리뷰 pane을 **새로 띄울 때만** 적용 | 없음 |
| 리뷰 제한 시간 | `CLAUDE_REVIEW_TIMEOUT_MS` 환경변수 | 15분 |

`claude-args` 예시 (모델 지정):

```
--model
opus
```

## 파일 위치

| 경로 | 내용 |
|---|---|
| `herdr-plugin.toml` | 플러그인 매니페스트 (`review` 액션) |
| `review.py` | 실제 동작 스크립트 |
| `~/.local/state/herdr/plugins/rkdgusrnrlrl.claude-review/review-<hash>/review-*.md` | 마지막 리뷰 결과 (실행할 때마다 교체) |
| `~/.local/state/herdr/plugins/rkdgusrnrlrl.claude-review/review-<hash>/conversation.txt` | 마지막으로 저장한 작성 agent pane 대화 (최대 2000줄) |
| `~/.config/herdr/plugins/config/rkdgusrnrlrl.claude-review/` | 사용자 설정 (`claude-args`) |

## 중단되는 경우

| 알림 내용 | 원인 / 대처 |
|---|---|
| 리뷰 대상 agent를 찾지 못했어 | 탭에 Cursor/Codex/opencode pane이 없음 |
| 리뷰 대상 agent가 여러 개야 | 리뷰할 pane에 포커스를 두고 다시 누름 |
| 아직 작업 중이야 | 작성 agent가 끝난 뒤 다시 누름 |
| 리뷰할 변경사항이 없어 | `git status`가 깨끗함 |
| 리뷰가 이미 진행 중이야 | 같은 pane에 대한 리뷰가 실행 중 (중복 실행 방지) |
| 권한 확인을 요청했어 | 리뷰 pane에서 답한 뒤, 끝나면 다시 눌러 결과를 보냄 |
| 바쁜 상태라 보내지 않았어 | 리뷰 결과 파일 경로가 알림에 나옴 |

## 주의사항

- **리뷰 결과는 확인 없이 작성 agent에 입력된다.** 리뷰어는 저장소 내용을 읽으므로, 신뢰할 수 없는
  저장소에 심어진 지시문이 리뷰 결과를 거쳐 작성 agent에 전달될 수 있다. 작성 agent가 명령을 자동
  실행하는 모드라면 특히 주의하고, 신뢰하는 저장소에서만 쓰자.
- **리뷰어 권한 모드**: 평소 Claude Code 설정이 auto mode면 리뷰어도 auto mode로 뜬다.
  "다른 파일을 수정하지 말라"는 지시는 프롬프트일 뿐 권한으로 막혀 있지 않다.
- **시작 화면에 있는 agent**: agent가 막 시작해서 신뢰 확인이나 업데이트/훅 안내 화면에 있으면
  herdr가 `idle`로 보고해서 리뷰 결과가 그 화면에 입력될 수 있다. 작업을 마친 agent에서 누르면 문제없다.
- **작성 agent 대화에 브리핑 턴이 남는다.** 리뷰할 때마다 작성 agent에게 브리핑 요청 한 턴을 보낸다(짧은 응답, 10~30초).
- **브리핑은 작성 agent의 해석이다.** 리뷰어에게 요청 원문을 가장 믿을 만한 근거로 쓰라고 지시하지만,
  원문 인용 자체가 틀릴 수 있다. 의심스러우면 리뷰어가 `conversation.txt`와 대조한다.
- 리뷰 세션은 herdr agent 목록과 `claude --resume` 목록에 남고, 토큰은 평소 Claude Code 사용량에 포함된다.

## 로그와 디버깅

```bash
herdr plugin log list --plugin rkdgusrnrlrl.claude-review
```

스크립트를 직접 실행해 볼 수도 있다(대상 pane 지정):

```bash
HERDR_PANE_ID=<target-pane-id> \
HERDR_PLUGIN_STATE_DIR=$HOME/.local/state/herdr/plugins/rkdgusrnrlrl.claude-review \
HERDR_PLUGIN_CONFIG_DIR=$HOME/.config/herdr/plugins/config/rkdgusrnrlrl.claude-review \
python3 review.py
```

## 제거

```bash
herdr plugin uninstall rkdgusrnrlrl.claude-review   # 로컬 링크였다면: herdr plugin unlink rkdgusrnrlrl.claude-review
```

그리고 `config.toml`에서 `[[keys.command]]` 블록을 지우고 `herdr server reload-config`.

## 개발 기록

설계 결정, 사용한 herdr API, 테스트 중 발견한 문제는 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) 참고.

## License

[MIT](LICENSE)
