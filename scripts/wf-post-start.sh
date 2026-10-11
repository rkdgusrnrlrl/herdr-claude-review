#!/usr/bin/env bash
# `wf issue start` 가 새 worktree 를 만든 뒤 부른다 (.workflow.toml [hooks].post_start).
#
# venv 는 editable 이라 main 폴더의 venv 를 같이 쓰면 main 의 코드를 import 한다.
# 그래서 worktree 마다 따로 만든다.
set -euo pipefail

wt="${WF_WORKTREE:?WF_WORKTREE 가 없다}"

echo "▸ $wt 에 venv 를 만든다"
(cd "$wt" && uv venv -q && uv pip install -q -e ".[dev]")
