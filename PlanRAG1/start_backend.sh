#!/usr/bin/env bash
# 一键启动后端（FastAPI + uvicorn，端口 8001；支持 --bg / --restart）
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT_DIR"

PY="/home/chen/miniconda3/envs/planRAG/bin/python"
PORT=8001
HOST="0.0.0.0"
LOG_DIR="$ROOT_DIR/logs"
LOG_FILE="$LOG_DIR/backend.log"
BACKGROUND=0
RESTART=0

for arg in "$@"; do
  case "$arg" in
    --bg|-d) BACKGROUND=1 ;;
    --restart|-r) RESTART=1 ;;
    *)
      echo "未知参数: $arg（可用参数: --bg, --restart）"
      exit 1
      ;;
  esac
done

if [ ! -x "$PY" ]; then
  echo "未找到 Python 环境: $PY"
  exit 1
fi

V24_MANIFEST="$ROOT_DIR/MPlanRAG_Decision_Dataset_V2.4/dataset/manifest.json"
if [ ! -f "$V24_MANIFEST" ]; then
  echo "警告: 未找到 V2.4 数据集清单 $V24_MANIFEST"
fi

export PYTHONPATH="$ROOT_DIR:$ROOT_DIR/src:${PYTHONPATH:-}"

PIDS="$(lsof -ti:"$PORT" 2>/dev/null || true)"
if [ -n "$PIDS" ]; then
  if [ "$RESTART" -eq 1 ]; then
    echo "正在停止旧后端进程 (port $PORT): $PIDS"
    kill $PIDS 2>/dev/null || true
    sleep 1
  else
    echo "后端已在运行: http://127.0.0.1:$PORT (接口文档: http://localhost:$PORT/docs)"
    echo "如需重启生效最新代码，请运行: ./start_backend.sh --restart"
    exit 0
  fi
fi

echo "启动 PlanRAG V2.4 后端 (PlanRAG_eval + MPlanRAG_Decision_Dataset_V2.4): http://localhost:$PORT"
echo "接口文档: http://localhost:$PORT/docs"

if [ "$BACKGROUND" -eq 1 ]; then
  mkdir -p "$LOG_DIR"
  nohup "$PY" -m uvicorn backend.main:app --host "$HOST" --port "$PORT" >"$LOG_FILE" 2>&1 < /dev/null &
  NEW_PID=$!
  for _ in $(seq 1 20); do
    if "$PY" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$PORT/health', timeout=1)" >/dev/null 2>&1; then
      echo "后端后台启动成功 (PID=$NEW_PID)，日志: $LOG_FILE"
      exit 0
    fi
    sleep 0.5
  done
  echo "后端启动超时，请查看日志: $LOG_FILE"
  tail -n 30 "$LOG_FILE" 2>/dev/null || true
  exit 1
fi

exec "$PY" -m uvicorn backend.main:app --host "$HOST" --port "$PORT"
