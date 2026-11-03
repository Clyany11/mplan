#!/bin/bash
# ============================================================
# DOMINO 军事防空问答 对比学习软 Token 训练（单份数据）
# 用法: bash scripts/train_military.sh
#
# 可用环境变量覆盖（不设则用默认值）:
#   LLM_MODEL       基座模型：HF 名称或本地路径（默认 <repo>/../models/Qwen2.5-3B-Instruct）
#   TRAIN_DATA      训练数据（默认 <repo>/data/train_military.jsonl）
#   VALID_DATA      验证数据（默认 <repo>/data/valid_military.jsonl）
#   OUTPUT_DIR      输出目录（默认 <repo>/outputs/contrastive_military）
#   GPU             使用的 GPU 编号（默认 0）
#   CONDA_ENV       conda 环境名（默认 domino）
#   PUBLIC_TOKENS / PRIVATE_TOKENS / EPOCHS / MAX_SEQ_LEN / BATCH_SIZE
#   USE_DEEPSPEED   设为 1 走 DeepSpeed（默认 0，单卡普通 python）
# ============================================================
set -e
set -o pipefail

# ---- 定位仓库根目录：允许从任意目录调用 ----
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

# ---- conda 环境 ----
CONDA_ENV="${CONDA_ENV:-domino}"
if [ "${CONDA_DEFAULT_ENV:-}" != "${CONDA_ENV}" ]; then
    CONDA_BASE="$(conda info --base 2>/dev/null || true)"
    if [ -n "${CONDA_BASE}" ] && [ -f "${CONDA_BASE}/etc/profile.d/conda.sh" ]; then
        # shellcheck disable=SC1091
        source "${CONDA_BASE}/etc/profile.d/conda.sh"
        conda activate "${CONDA_ENV}" 2>/dev/null \
            || echo "⚠️  无法激活 conda 环境 '${CONDA_ENV}'，将使用当前 Python"
    else
        echo "⚠️  未找到 conda，将使用当前 Python"
    fi
fi
PYTHON_BIN="${PYTHON_BIN:-python}"

# ---- CUDA_HOME：DeepSpeed 编译 ops 需要 ----
if [ "${USE_DEEPSPEED:-0}" == "1" ] && [ -z "${CUDA_HOME:-}" ]; then
    if command -v nvcc >/dev/null 2>&1; then
        export CUDA_HOME="$(dirname "$(dirname "$(readlink -f "$(command -v nvcc)")")")"
    fi
    if [ -n "${CUDA_HOME:-}" ]; then
        echo "CUDA_HOME=${CUDA_HOME}"
    else
        echo "⚠️  未探测到 CUDA_HOME（若报 DeepSpeed 编译错误，请手动 export CUDA_HOME=...）"
    fi
fi

LLM_MODEL="${LLM_MODEL:-${REPO_ROOT}/../models/Qwen2.5-3B-Instruct}"
TRAIN_DATA="${TRAIN_DATA:-${REPO_ROOT}/data/train_military.jsonl}"
VALID_DATA="${VALID_DATA:-${REPO_ROOT}/data/valid_military.jsonl}"
OUTPUT_DIR="${OUTPUT_DIR:-${REPO_ROOT}/outputs/contrastive_military}"

PUBLIC_TOKENS="${PUBLIC_TOKENS:-256}"
PRIVATE_TOKENS="${PRIVATE_TOKENS:-256}"
EPOCHS="${EPOCHS:-3}"
MAX_SEQ_LEN="${MAX_SEQ_LEN:-512}"
BATCH_SIZE="${BATCH_SIZE:-1}"
GPU="${GPU:-0}"
USE_DEEPSPEED="${USE_DEEPSPEED:-0}"
MASTER_PORT="${MASTER_PORT:-1115}"

# ---- 本地模型路径校验 ----
case "${LLM_MODEL}" in
    /*|./*|../*)
        [ -d "${LLM_MODEL}" ] || { echo "❌ 本地模型路径不存在: ${LLM_MODEL}"; exit 1; }
        ;;
esac

[ -f "${TRAIN_DATA}" ] || { echo "❌ 训练数据不存在: ${TRAIN_DATA}"; exit 1; }
[ -f "${VALID_DATA}" ] || { echo "❌ 验证数据不存在: ${VALID_DATA}"; exit 1; }

mkdir -p "${OUTPUT_DIR}"

if [ "${USE_DEEPSPEED}" == "1" ]; then
    CUDA_VISIBLE_DEVICES=${GPU} deepspeed --master_port ${MASTER_PORT} --include "localhost:0" \
        scripts/train_contrastive.py \
        --deepspeed "${REPO_ROOT}/configs/ds_z2.json" \
        --model_name_or_path "${LLM_MODEL}" \
        --use_fast_tokenizer True \
        --train_data_path "${TRAIN_DATA}" \
        --valid_data_path "${VALID_DATA}" \
        --save_strategy "no" \
        --max_seq_len ${MAX_SEQ_LEN} \
        --public_soft_token_count ${PUBLIC_TOKENS} \
        --private_soft_token_count ${PRIVATE_TOKENS} \
        --output_dir "${OUTPUT_DIR}" \
        --gradient_checkpointing True \
        --num_train_epochs ${EPOCHS} \
        --per_device_train_batch_size ${BATCH_SIZE} \
        --gradient_accumulation_steps 2 \
        --learning_rate 1e-3 \
        --lr_scheduler_type "linear" \
        --warmup_steps 50 \
        --bf16 True \
        --logging_strategy "steps" \
        --logging_steps 10 \
        --report_to "none" \
        --eval_strategy "no" \
        --per_device_eval_batch_size 1 2>&1 | tee "${OUTPUT_DIR}/train_military.log"
else
    CUDA_VISIBLE_DEVICES=${GPU} "${PYTHON_BIN}" scripts/train_contrastive.py \
        --model_name_or_path "${LLM_MODEL}" \
        --use_fast_tokenizer True \
        --train_data_path "${TRAIN_DATA}" \
        --valid_data_path "${VALID_DATA}" \
        --save_strategy "no" \
        --max_seq_len ${MAX_SEQ_LEN} \
        --public_soft_token_count ${PUBLIC_TOKENS} \
        --private_soft_token_count ${PRIVATE_TOKENS} \
        --output_dir "${OUTPUT_DIR}" \
        --gradient_checkpointing True \
        --num_train_epochs ${EPOCHS} \
        --per_device_train_batch_size ${BATCH_SIZE} \
        --gradient_accumulation_steps 2 \
        --learning_rate 1e-3 \
        --lr_scheduler_type "linear" \
        --warmup_steps 50 \
        --bf16 True \
        --logging_strategy "steps" \
        --logging_steps 10 \
        --report_to "none" \
        --eval_strategy "no" \
        --per_device_eval_batch_size 1 2>&1 | tee "${OUTPUT_DIR}/train_military.log"
fi

echo ""
echo "✅ 训练完成"
echo "   soft tokens: ${OUTPUT_DIR}/public_soft_token_embeddings.pth"
echo "   训练日志:    ${OUTPUT_DIR}/train_military.log"
