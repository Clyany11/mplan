#!/usr/bin/env bash
# 一键启动后端（FastAPI + uvicorn，端口 8001）
set -e
cd "$(dirname "$0")"

PY=/home/chen/miniconda3/envs/planRAG/bin/python

if lsof -ti:8001 >/dev/null 2>&1; then
  echo "后端已在运行（端口 8001）"
  exit 0
fi

echo "启动后端: http://127.0.0.1:8001"
exec "$PY" -m uvicorn backend.main:app --host 127.0.0.1 --port 8001
