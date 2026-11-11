#!/bin/bash
# ============================================================
# DOMINO 四级分层训练脚本（可移植版）
#
# 用法:
#   bash scripts/train_level.sh L4              # 训练单个层级
#   bash scripts/train_level.sh L1 L2 L3 L4     # 训练指定多个层级
#   bash scripts/train_level.sh all             # 训练全部四个层级
#
# 可用环境变量覆盖（不设则用默认值）:
#   LLM_MODEL      基座模型：HF 名称或本地路径（默认 <repo>/../models/Qwen2.5-3B-Instruct）
#   GPU            使用的 GPU 编号，如 0 或 0,1（默认 0）
#   CONDA_ENV      conda 环境名（默认 domino）
#   DATA_DIR       数据目录（默认 <repo>/data/conditioned_v2）
#   OUTPUT_ROOT    输出根目录（默认 <repo>/outputs/contrastive_levels_3b）
#   EPOCHS / PUBLIC_TOKENS / PRIVATE_TOKENS / MAX_SEQ_LEN / BATCH_SIZE
#   CONTRASTIVE_LAMBDA 对比项权重 λ（默认 1.0，对应原文 L = L1 + λL2）
#   USE_CONTRASTIVE 是否启用对比学习（默认 True；设 False 即公有-only 消融组）
#   CUDA_HOME      如自动探测失败可手动指定
# ============================================================
set -e
set -o pipefail

# ---- 定位仓库根目录：允许从任意目录调用本脚本 ----
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

# ---- conda 环境：自动探测；未激活目标环境则激活；失败则用当前 python ----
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

# ---- CUDA_HOME：DeepSpeed 编译 ops 需要，优先 nvcc，其次 nvidia pip 包 ----
if [ -z "${CUDA_HOME:-}" ]; then
    if command -v nvcc >/dev/null 2>&1; then
        export CUDA_HOME="$(dirname "$(dirname "$(readlink -f "$(command -v nvcc)")")")"
    else
        for cand in "${CONDA_PREFIX:-}"/lib/python*/site-packages/nvidia/cu*/ /usr/local/cuda; do
            if [ -x "${cand}/bin/nvcc" ]; then
                export CUDA_HOME="${cand%/}"
                break
            fi
        done
    fi
fi
if [ -n "${CUDA_HOME:-}" ]; then
    echo "CUDA_HOME=${CUDA_HOME}"
else
    echo "⚠️  未探测到 CUDA_HOME（若报 DeepSpeed 编译错误，请手动 export CUDA_HOME=...）"
fi

# ---- 配置 ----
LLM_MODEL="${LLM_MODEL:-${REPO_ROOT}/models/Qwen2.5-3B-Instruct}"
DATA_DIR="${DATA_DIR:-${REPO_ROOT}/data/conditioned_v2}"
OUTPUT_ROOT="${OUTPUT_ROOT:-${REPO_ROOT}/outputs/contrastive_levels_3b}"

PUBLIC_TOKENS="${PUBLIC_TOKENS:-256}"
PRIVATE_TOKENS="${PRIVATE_TOKENS:-256}"
EPOCHS="${EPOCHS:-5}"
# 注意：batch 内每个样本的对比负样本数 = batch-1，batch=2 时仅 1 个负样本，对比信号几乎为零。
# 对齐原文 InfoNCE 建议 batch>=8；seq 相应降到 256 控制显存（对比损失每 step 额外做 batch 次 forward）。
MAX_SEQ_LEN="${MAX_SEQ_LEN:-256}"
BATCH_SIZE="${BATCH_SIZE:-4}"
CONTRASTIVE_LAMBDA="${CONTRASTIVE_LAMBDA:-1.0}"
USE_CONTRASTIVE="${USE_CONTRASTIVE:-True}"

GPU="${GPU:-0}"
MASTER_PORT="${MASTER_PORT:-1115}"

# ---- 本地模型路径校验（HF 名称含 "/" 但不是路径，故只对以 / 或 . 开头的做检查）----
case "${LLM_MODEL}" in
    /*|./*|../*)
        if [ ! -d "${LLM_MODEL}" ]; then
            echo "❌ 本地模型路径不存在: ${LLM_MODEL}"
            exit 1
        fi
        ;;
esac

# ---- GPU 检查 ----
if command -v nvidia-smi >/dev/null 2>&1; then
    echo "✅ 可见 GPU: $(nvidia-smi --query-gpu=index,name --format=csv,noheader | tr '\n' ' ')"
else
    echo "⚠️  未检测到 nvidia-smi：本流程需要 GPU，CPU 上跑 7B 对比训练不可行。"
fi

# NCCL 配置（WSL2 / 单卡必须关闭 P2P）
export NCCL_P2P_DISABLE="${NCCL_P2P_DISABLE:-1}"
export NCCL_IB_DISABLE="${NCCL_IB_DISABLE:-1}"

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
    echo "  训练数据: ${TRAIN_FILE} ($( [ -f "${TRAIN_FILE}" ] && wc -l < "${TRAIN_FILE}" || echo '?') 条)"
    echo "  验证数据: ${VALID_FILE} ($( [ -f "${VALID_FILE}" ] && wc -l < "${VALID_FILE}" || echo '?') 条)"
    echo "  输出目录: ${OUTPUT_DIR}"
    echo "  public tokens: ${PUBLIC_TOKENS}  private tokens: ${PRIVATE_TOKENS}"
    echo "  epochs: ${EPOCHS}  batch: ${BATCH_SIZE}  max_seq_len: ${MAX_SEQ_LEN}  lambda: ${CONTRASTIVE_LAMBDA}"
    echo "  use_contrastive: ${USE_CONTRASTIVE}"
    echo "  GPU: ${GPU}"
    echo "============================================================"
    echo ""

    mkdir -p "${OUTPUT_DIR}"

    CUDA_VISIBLE_DEVICES=${GPU} "${PYTHON_BIN}" scripts/train_contrastive.py \
        --model_name_or_path "${LLM_MODEL}" \
        --use_fast_tokenizer True \
        --train_data_path "${TRAIN_FILE}" \
        --valid_data_path "${VALID_FILE}" \
        --save_strategy "no" \
        --max_seq_len ${MAX_SEQ_LEN} \
        --public_soft_token_count ${PUBLIC_TOKENS} \
        --private_soft_token_count ${PRIVATE_TOKENS} \
        --use_contrastive ${USE_CONTRASTIVE} \
        --contrastive_lambda ${CONTRASTIVE_LAMBDA} \
        --output_dir "${OUTPUT_DIR}" \
        --gradient_checkpointing True \
        --num_train_epochs ${EPOCHS} \
        --per_device_train_batch_size ${BATCH_SIZE} \
        --gradient_accumulation_steps 1 \
        --learning_rate 1e-3 \
        --lr_scheduler_type "linear" \
        --warmup_steps 20 \
        --bf16 True \
        --logging_strategy "steps" \
        --logging_steps 10 \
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
