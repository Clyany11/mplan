#!/usr/bin/env bash
# 一键启动前端（Vite dev server，端口 5173）
set -e
cd "$(dirname "$0")/frontend"

if lsof -ti:5173 >/dev/null 2>&1; then
  echo "前端已在运行（端口 5173）"
  exit 0
fi

echo "启动前端: http://127.0.0.1:5173"
exec node node_modules/vite/bin/vite.js --port 5173 --host 0.0.0.0
