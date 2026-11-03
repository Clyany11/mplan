#!/bin/bash
# ============================================================
# soft_prompt baseline 训练（单份数据，非分级）—— 任务级共享软提示
# 用法: bash scripts/train_soft_prompt.sh
#
# 可用环境变量覆盖（不设则用默认值）:
#   LLM_MODEL       基座模型：HF 名称或本地路径（默认 <repo>/../models/Qwen2.5-3B-Instruct）
#   TRAIN_DATA      训练数据（默认 <repo>/data/train_military.jsonl）
#   VALID_DATA      验证数据（默认 <repo>/data/valid_military.jsonl）
#   OUTPUT_DIR      输出目录（默认 <repo>/outputs/soft_prompt）
#   GPU             使用的 GPU 编号（默认 0）
#   CONDA_ENV       conda 环境名（默认 domino）
#   SOFT_TOKENS / EPOCHS / MAX_SEQ_LEN / BATCH_SIZE
#
# 说明: 本脚本用普通 python 单卡训练（不走 DeepSpeed），单卡 24GB 可跑 7B。
#       如需四级对照实验，请用 scripts/train_soft_prompt_level.sh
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

LLM_MODEL="${LLM_MODEL:-${REPO_ROOT}/../models/Qwen2.5-3B-Instruct}"
TRAIN_DATA="${TRAIN_DATA:-${REPO_ROOT}/data/train_military.jsonl}"
VALID_DATA="${VALID_DATA:-${REPO_ROOT}/data/valid_military.jsonl}"
OUTPUT_DIR="${OUTPUT_DIR:-${REPO_ROOT}/outputs/soft_prompt}"

SOFT_TOKEN_COUNT="${SOFT_TOKENS:-256}"
EPOCH="${EPOCHS:-10}"
MAX_SEQ_LEN="${MAX_SEQ_LEN:-512}"
BATCH_SIZE="${BATCH_SIZE:-2}"
GPU="${GPU:-0}"

# ---- 本地模型路径校验 ----
case "${LLM_MODEL}" in
    /*|./*|../*)
        [ -d "${LLM_MODEL}" ] || { echo "❌ 本地模型路径不存在: ${LLM_MODEL}"; exit 1; }
        ;;
esac

[ -f "${TRAIN_DATA}" ] || { echo "❌ 训练数据不存在: ${TRAIN_DATA}"; exit 1; }
[ -f "${VALID_DATA}" ] || { echo "❌ 验证数据不存在: ${VALID_DATA}"; exit 1; }

mkdir -p "${OUTPUT_DIR}"

CUDA_VISIBLE_DEVICES=${GPU} "${PYTHON_BIN}" scripts/train_soft_prompt.py \
    --model_name_or_path "${LLM_MODEL}" \
    --use_fast_tokenizer True \
    --use_flash_attn True \
    --train_data_path "${TRAIN_DATA}" \
    --valid_data_path "${VALID_DATA}" \
    --max_seq_len ${MAX_SEQ_LEN} \
    --soft_token_count ${SOFT_TOKEN_COUNT} \
    --output_dir "${OUTPUT_DIR}" \
    --gradient_checkpointing True \
    --num_train_epochs ${EPOCH} \
    --per_device_train_batch_size ${BATCH_SIZE} \
    --gradient_accumulation_steps 1 \
    --learning_rate 1e-3 \
    --lr_scheduler_type "linear" \
    --warmup_steps 0 \
    --bf16 True \
    --logging_strategy "steps" \
    --logging_steps 1 \
    --report_to "none" \
    --eval_strategy "no" \
    --per_device_eval_batch_size 1 \
    --eval_accumulation_steps 10 2>&1 | tee "${OUTPUT_DIR}/train_soft_prompt.log"

echo ""
echo "✅ 训练完成"
echo "   soft tokens: ${OUTPUT_DIR}/soft_token_embeddings.pth"
echo "   训练日志:    ${OUTPUT_DIR}/train_soft_prompt.log"
