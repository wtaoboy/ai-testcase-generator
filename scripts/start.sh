#!/usr/bin/env bash
set -euo pipefail

if ! command -v uv >/dev/null 2>&1; then
  echo "未检测到 uv，请先安装: curl -LsSf https://astral.sh/uv/install.sh | sh"
  exit 1
fi

if [ ! -f ".env" ] && [ -f ".env.example" ]; then
  cp .env.example .env
  echo "已从 .env.example 生成本地 .env 配置文件"
fi

uv sync --locked
exec uv run ai-testcase-generator serve
