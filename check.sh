#!/usr/bin/env bash
# 커밋 전 한 번에 돌린다.
set -euo pipefail
cd "$(dirname "$0")"
V=.venv/bin

echo "▸ ruff check";       $V/ruff check .
echo "▸ ruff format";      $V/ruff format --check .
echo "▸ pytest";           $V/python -m pytest -q
echo "✓ 전부 통과"
