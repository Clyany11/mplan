#!/bin/bash
# ============================================================
# DOMINO 训练状态监控脚本
# 用法: bash scripts/watch_train.sh
# ============================================================

set -e

print_divider() {
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
}

# ---- GPU 状态 ----
print_divider
echo "🖥️  GPU 状态"
print_divider
nvidia-smi --query-gpu=index,name,temperature.gpu,utilization.gpu,memory.used,memory.total,power.draw --format=csv,noheader 2>/dev/null | \
    awk -F', ' '{printf "  GPU %s: %s | %s°C | %s%% | %s / %s | %sW\n", $1,$2,$3,$4,$5,$6,$7}'

# ---- 训练进程 ----
print_divider
echo "📦 训练进程"
print_divider
ps aux | grep "train_contrastive\|train_level" | grep -v grep | while read line; do
    pid=$(echo $line | awk '{print $2}')
    cpu=$(echo $line | awk '{print $3}')
    mem=$(echo $line | awk '{print $4}')
    cmd=$(echo $line | awk '{for(i=11;i<=NF;i++) printf "%s ", $i; print ""}')
    elapsed=$(ps -o etime= -p $pid 2>/dev/null | xargs)
    echo "  PID: $pid | CPU: ${cpu}% | MEM: ${mem}% | 运行: ${elapsed}"
    # 提取层级
    level=$(echo "$cmd" | grep -oP 'train_level\.sh\s+\K\S+' || echo "?")
    echo "  层级: $level"
done

if ! pgrep -f "train_contrastive" > /dev/null 2>&1; then
    echo "  ⚠️  没有训练进程在运行"
fi

# ---- 各层级完成情况 ----
print_divider
echo "📊 各层级状态"
print_divider
for level in L1 L2 L3 L4; do
    dir="./outputs/contrastive_levels/${level}"
    pth="${dir}/public_soft_token_embeddings.pth"
    log="${dir}/train_${level}.log"

    if [ -f "$pth" ]; then
        size=$(stat -c%s "$pth" 2>/dev/null)
        echo "  ✅ ${level}: 已完成 ($(echo "scale=1; $size/1024" | bc) KB)"
    elif [ -f "$log" ]; then
        # 从日志读进度
        progress=$(grep -oP '\d+%' "$log" 2>/dev/null | tail -1 || echo "?")
        step=$(grep -oP '\d+/\d+' "$log" 2>/dev/null | tail -1 || echo "?")
        loss=$(grep -oP "'loss': \K[0-9.]+" "$log" 2>/dev/null | tail -3 | paste -sd " / " - || echo "?")
        echo "  🔄 ${level}: 运行中 | 进度: ${progress} | step: ${step} | loss: ${loss}"
    else
        echo "  ⬜ ${level}: 等待中"
    fi
done

# ---- 预估完成时间 ----
print_divider
echo "⏱️  预估时间"
print_divider

# 找当前在跑的层级
CURRENT_LOG=$(ls -t ./outputs/contrastive_levels/*/train_*.log 2>/dev/null | head -1)

if [ -n "$CURRENT_LOG" ]; then
    CURRENT_STEP=$(grep -oP '\d+(?=/\d+)' "$CURRENT_LOG" 2>/dev/null | tail -1 || echo "0")
    TOTAL_STEP=$(grep -oP '\d+/\K\d+' "$CURRENT_LOG" 2>/dev/null | tail -1 || echo "500")

    # 计算当前步速度（最近10步）
    RECENT_TIME=$(grep -oP '\[\K[0-9]+:[0-9]+(?=<)' "$CURRENT_LOG" 2>/dev/null | tail -1)

    # 简单估算：从10%间隔时间推算
    if [ "$CURRENT_STEP" != "0" ] && [ "$TOTAL_STEP" != "0" ]; then
        EPOCHS=5
        TOTAL=$((TOTAL_STEP * EPOCHS))
        REMAIN=$((TOTAL - CURRENT_STEP))

        # 用最近的速度(~1.94s/it)估算
        SPEED=1.94
        REMAIN_SEC=$(echo "$REMAIN * $SPEED" | bc | cut -d. -f1)
        REMAIN_MIN=$((REMAIN_SEC / 60))
        echo "  当前层级剩余: ~${REMAIN_MIN} 分钟 (${CURRENT_STEP}/${TOTAL} steps)"

        # 待运行的层级
        PENDING=0
        for lv in L2 L3 L4; do
            if [ ! -f "./outputs/contrastive_levels/${lv}/public_soft_token_embeddings.pth" ]; then
                PENDING=$((PENDING + 1))
            fi
        done
        if [ "$PENDING" -gt 0 ]; then
            PENDING_MIN=$((REMAIN_MIN * PENDING))
            echo "  剩余层级: ${PENDING} 个, 预计还需 ~${PENDING_MIN} 分钟"
        fi
    fi
fi

print_divider
echo "🔄 实时刷新: watch -n 5 bash scripts/watch_train.sh"
print_divider
