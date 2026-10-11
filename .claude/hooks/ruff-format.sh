#!/usr/bin/env bash
# Claude Code PostToolUse 훅. 방금 고친 파이썬 파일에 ruff format 을 적용해
# check.sh 의 `ruff format --check` 에서 깨지지 않게 한다.
#
# 포맷만 한다. `ruff check --fix` 는 넣지 않았다 — 방금 추가한 import 를
# 아직 안 썼다는 이유로 지워버리는 식의 개입이 편집 중에는 해롭다.
set -uo pipefail

root="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
ruff=""
for candidate in "$root/.venv/bin/ruff" "$root/backend/.venv/bin/ruff"; do
  if [ -x "$candidate" ]; then ruff="$candidate"; break; fi
done
[ -n "$ruff" ] || exit 0

file=$(python3 -c 'import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(0)
response = d.get("tool_response") or {}
tool_input = d.get("tool_input") or {}
path = (response.get("filePath") if isinstance(response, dict) else None) or tool_input.get("file_path") or ""
print(path)') || exit 0

case "$file" in
*.py) "$ruff" format "$file" >/dev/null 2>&1 ;;
esac

exit 0
