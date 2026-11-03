#!/bin/bash
# ============================================================
# DOMINO 四级分层训练脚本
# 用法: bash train_level.sh L1 [L2] [L3] [L4]
#       bash train_level.sh all     # 训练全部四个层级
# ============================================================
set -e
set -o pipefail

# ---- 配置 ----
source ~/miniconda3/bin/activate domino 2>/dev/null || conda activate domino 2>/dev/null || true

# CUDA_HOME（DeepSpeed 编译 ops 需要）
export CUDA_HOME="${CUDA_HOME:-$HOME/miniconda3/envs/domino/lib/python3.10/site-packages/nvidia/cu13}"

# 基座 LLM 路径（HuggingFace 模型名或本地路径）
LLM_MODEL="${LLM_MODEL:-Qwen/Qwen2.5-Coder-7B-Instruct}"

# 数据根目录
DATA_DIR="./data/data_raw"

# 输出根目录
OUTPUT_ROOT="./outputs/contrastive_levels"

# soft token 数量
PUBLIC_TOKENS=256
PRIVATE_TOKENS=256
EPOCHS=5

# GPU 配置
GPU="${GPU:-0}"
MASTER_PORT="${MASTER_PORT:-1115}"

# NCCL 配置（WSL2 必须关闭 P2P）
export NCCL_P2P_DISABLE=1
export NCCL_IB_DISABLE=1

# ============================================================
train_one_level() {
    local LEVEL=$1
    local TRAIN_FILE="${DATA_DIR}/train_${LEVEL}.jsonl"
    local VALID_FILE="${DATA_DIR}/valid_${LEVEL}.jsonl"
    local OUTPUT_DIR="${OUTPUT_ROOT}/${LEVEL}"

    if [ ! -f "$TRAIN_FILE" ]; then
        echo "❌ 训练数据不存在: $TRAIN_FILE"
        echo "   请先运行: python scripts/prepare_level_data.py"
        exit 1
    fi

    echo ""
    echo "============================================================"
    echo "  DOMINO 训练 — ${LEVEL}"
    echo "  模型: ${LLM_MODEL}"
    echo "  训练数据: ${TRAIN_FILE} (200 条)"
    echo "  验证数据: ${VALID_FILE} (50 条)"
    echo "  输出目录: ${OUTPUT_DIR}"
    echo "  public tokens: ${PUBLIC_TOKENS}  private tokens: ${PRIVATE_TOKENS}"
    echo "  epochs: ${EPOCHS}"
    echo "============================================================"
    echo ""

    mkdir -p "${OUTPUT_DIR}"

    CUDA_VISIBLE_DEVICES=${GPU} python scripts/train_contrastive.py \
        --model_name_or_path "${LLM_MODEL}" \
        --use_fast_tokenizer True \
        --train_data_path "${TRAIN_FILE}" \
        --valid_data_path "${VALID_FILE}" \
        --save_strategy "no" \
        --max_seq_len 512 \
        --public_soft_token_count ${PUBLIC_TOKENS} \
        --private_soft_token_count ${PRIVATE_TOKENS} \
        --output_dir "${OUTPUT_DIR}" \
        --gradient_checkpointing True \
        --num_train_epochs ${EPOCHS} \
        --per_device_train_batch_size 2 \
        --gradient_accumulation_steps 1 \
        --learning_rate 1e-3 \
        --lr_scheduler_type "linear" \
        --warmup_steps 50 \
        --bf16 True \
        --logging_strategy "steps" \
        --logging_steps 10 \
        --logging_dir "${OUTPUT_DIR}/logs" \
        --report_to "none" \
        --eval_strategy "no" \
        --per_device_eval_batch_size 1 \
        --dataloader_num_workers 0 \
        --seed 42 2>&1 | tee "${OUTPUT_DIR}/train_${LEVEL}.log"

    echo ""
    echo "✅ ${LEVEL} 训练完成"
    echo "   soft tokens: ${OUTPUT_DIR}/public_soft_token_embeddings.pth"
    echo "   训练日志:   ${OUTPUT_DIR}/train_${LEVEL}.log"
}

# ============================================================
# 主入口
# ============================================================
LEVELS="$@"

if [ -z "$LEVELS" ] || [ "$LEVELS" == "all" ]; then
    LEVELS="L1 L2 L3 L4"
fi

for LEVEL in $LEVELS; do
    case $LEVEL in
        L1|L2|L3|L4)
            train_one_level "$LEVEL"
            # 端口自增，避免冲突（如果同一脚本跑多个层级）
            MASTER_PORT=$((MASTER_PORT + 1))
            ;;
        *)
            echo "❌ 未知层级: $LEVEL (只支持 L1 L2 L3 L4)"
            exit 1
            ;;
    esac
done

echo ""
echo "============================================================"
echo "  全部训练完成！产出文件："
for LEVEL in L1 L2 L3 L4; do
    PTH="${OUTPUT_ROOT}/${LEVEL}/public_soft_token_embeddings.pth"
    if [ -f "$PTH" ]; then
        echo "  ✅ ${LEVEL}: ${PTH}"
    else
        echo "  ⬜ ${LEVEL}: (未训练)"
    fi
done
echo "============================================================"
