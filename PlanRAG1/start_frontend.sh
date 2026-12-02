#!/usr/bin/env bash
# 一键启动前端（Vite dev server，端口 5173；支持 --bg / --restart）
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
FRONTEND_DIR="$ROOT_DIR/frontend"
PORT=5173
HOST="0.0.0.0"
LOG_DIR="$ROOT_DIR/logs"
LOG_FILE="$LOG_DIR/frontend.log"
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

cd "$FRONTEND_DIR"

if [ ! -f "$FRONTEND_DIR/node_modules/vite/bin/vite.js" ]; then
  echo "未检测到前端依赖，请先在 $FRONTEND_DIR 执行: npm install"
  exit 1
fi

PIDS="$(lsof -ti:"$PORT" 2>/dev/null || true)"
if [ -n "$PIDS" ]; then
  if [ "$RESTART" -eq 1 ]; then
    echo "正在停止旧前端进程 (port $PORT): $PIDS"
    kill $PIDS 2>/dev/null || true
    sleep 1
  else
    echo "前端已在运行: http://localhost:$PORT"
    echo "如需重启，请运行: ./start_frontend.sh --restart"
    exit 0
  fi
fi

echo "启动 PlanRAG V2.4 前端: http://localhost:$PORT (代理后端 -> http://127.0.0.1:8001)"

if [ "$BACKGROUND" -eq 1 ]; then
  mkdir -p "$LOG_DIR"
  nohup node "$FRONTEND_DIR/node_modules/vite/bin/vite.js" --port "$PORT" --host "$HOST" >"$LOG_FILE" 2>&1 < /dev/null &
  NEW_PID=$!
  for _ in $(seq 1 20); do
    if lsof -ti:"$PORT" >/dev/null 2>&1; then
      echo "前端后台启动成功 (PID=$NEW_PID)，访问: http://localhost:$PORT，日志: $LOG_FILE"
      exit 0
    fi
    sleep 0.5
  done
  echo "前端启动超时，请查看日志: $LOG_FILE"
  tail -n 30 "$LOG_FILE" 2>/dev/null || true
  exit 1
fi

exec node "$FRONTEND_DIR/node_modules/vite/bin/vite.js" --port "$PORT" --host "$HOST"
