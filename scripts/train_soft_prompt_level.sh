#!/bin/bash
# ============================================================
# soft_prompt baseline 四级分层训练脚本（与 DOMINO 一一对照）
#
# 用法:
#   bash scripts/train_soft_prompt_level.sh L4              # 单个层级
#   bash scripts/train_soft_prompt_level.sh L1 L2 L3 L4     # 指定多个层级
#   bash scripts/train_soft_prompt_level.sh all             # 全部四个层级
#
# 可用环境变量覆盖（不设则用默认值）:
#   LLM_MODEL      基座模型：HF 名称或本地路径（默认 <repo>/../models/Qwen2.5-3B-Instruct）
#   GPU            使用的 GPU 编号（默认 0）
#   CONDA_ENV      conda 环境名（默认 domino）
#   DATA_DIR       数据目录（默认 <repo>/data/data_raw）
#   OUTPUT_ROOT    输出根目录（默认 <repo>/outputs/soft_prompt_levels）
#   SOFT_TOKENS / EPOCHS / MAX_SEQ_LEN / BATCH_SIZE
#
# 产出:
#   outputs/soft_prompt_levels/L1/soft_token_embeddings.pth
#   outputs/soft_prompt_levels/L2/soft_token_embeddings.pth
#   ...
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
DATA_DIR="${DATA_DIR:-${REPO_ROOT}/data/data_raw}"
OUTPUT_ROOT="${OUTPUT_ROOT:-${REPO_ROOT}/outputs/soft_prompt_levels}"

SOFT_TOKEN_COUNT="${SOFT_TOKENS:-256}"
EPOCH="${EPOCHS:-10}"
MAX_SEQ_LEN="${MAX_SEQ_LEN:-512}"
BATCH_SIZE="${BATCH_SIZE:-2}"
GPU="${GPU:-0}"

# ---- 本地模型路径校验（HF 名称含 "/" 但不是路径，故只对以 / 或 . 开头的做检查）----
case "${LLM_MODEL}" in
    /*|./*|../*)
        [ -d "${LLM_MODEL}" ] || { echo "❌ 本地模型路径不存在: ${LLM_MODEL}"; exit 1; }
        ;;
esac

# ---- GPU 检查 ----
if command -v nvidia-smi >/dev/null 2>&1; then
    echo "✅ 可见 GPU: $(nvidia-smi --query-gpu=index,name --format=csv,noheader | tr '\n' ' ')"
else
    echo "⚠️  未检测到 nvidia-smi：本流程需要 GPU，CPU 上跑 7B 训练不可行。"
fi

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
    echo "  soft_prompt baseline 训练 — ${LEVEL}"
    echo "  模型: ${LLM_MODEL}"
    echo "  训练数据: ${TRAIN_FILE} (200 条)"
    echo "  验证数据: ${VALID_FILE} (50 条)"
    echo "  输出目录: ${OUTPUT_DIR}"
    echo "  soft tokens: ${SOFT_TOKEN_COUNT}"
    echo "  epochs: ${EPOCH}  batch: ${BATCH_SIZE}  max_seq_len: ${MAX_SEQ_LEN}"
    echo "  GPU: ${GPU}"
    echo "============================================================"
    echo ""

    mkdir -p "${OUTPUT_DIR}"

    CUDA_VISIBLE_DEVICES=${GPU} "${PYTHON_BIN}" scripts/train_soft_prompt.py \
        --model_name_or_path "${LLM_MODEL}" \
        --use_fast_tokenizer True \
        --use_flash_attn True \
        --train_data_path "${TRAIN_FILE}" \
        --valid_data_path "${VALID_FILE}" \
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
        --eval_accumulation_steps 10 2>&1 | tee "${OUTPUT_DIR}/train_${LEVEL}.log"

    echo ""
    echo "✅ ${LEVEL} 训练完成"
    echo "   soft tokens: ${OUTPUT_DIR}/soft_token_embeddings.pth"
    echo "   训练日志:    ${OUTPUT_DIR}/train_${LEVEL}.log"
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
    PTH="${OUTPUT_ROOT}/${LEVEL}/soft_token_embeddings.pth"
    if [ -f "$PTH" ]; then
        echo "  ✅ ${LEVEL}: ${PTH}"
    else
        echo "  ⬜ ${LEVEL}: (未训练)"
    fi
done
echo "============================================================"
