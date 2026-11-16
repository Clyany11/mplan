#!/bin/bash
# ============================================================
# DOMINO 全层级合并训练脚本（L1-L4 混合 → 单一通用 public soft token）
#
# 与 train_level.sh 的区别：四层 train/valid 数据合并为一份
# train_ALL.jsonl / valid_ALL.jsonl 一起训练，产出一份
# 通用 public_soft_token_embeddings.pth，推理时所有层级共用。
# 层级区分完全依赖 condition JSON 中的 level 字段（数据集已自带）。
#
# 用法:
#   bash scripts/train_all.sh
#
# 可用环境变量覆盖（与 train_level.sh 一致）:
#   LLM_MODEL / GPU / CONDA_ENV / DATA_DIR / OUTPUT_ROOT
#   EPOCHS / PUBLIC_TOKENS / PRIVATE_TOKENS / MAX_SEQ_LEN / BATCH_SIZE
#   CONTRASTIVE_LAMBDA / USE_CONTRASTIVE
#   BALANCE 层级对齐策略：downsample=下采样到最小层样本数（默认）|
#           oversample=整组复制过采样到最大层样本数 | none=不对齐
#           （均以整条件组为操作粒度，防泄漏）
#   FORCE_MERGE=1 强制重新合并数据（默认合并文件已存在则跳过）
# ============================================================
set -e
set -o pipefail

# ---- 定位仓库根目录 ----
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

# ---- CUDA_HOME ----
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
# 注意：合并训练沿用当前实验基准配置（λ=0.1, EPOCHS=8），
# 与分层训练最优配置对齐，保证组间可比。
LLM_MODEL="${LLM_MODEL:-${REPO_ROOT}/models/Qwen2.5-3B-Instruct}"
DATA_DIR="${DATA_DIR:-${REPO_ROOT}/data/conditioned_v2}"
OUTPUT_ROOT="${OUTPUT_ROOT:-${REPO_ROOT}/outputs/contrastive_all_3b}"

PUBLIC_TOKENS="${PUBLIC_TOKENS:-256}"
PRIVATE_TOKENS="${PRIVATE_TOKENS:-256}"
EPOCHS="${EPOCHS:-8}"
MAX_SEQ_LEN="${MAX_SEQ_LEN:-256}"
BATCH_SIZE="${BATCH_SIZE:-4}"
CONTRASTIVE_LAMBDA="${CONTRASTIVE_LAMBDA:-0.1}"
USE_CONTRASTIVE="${USE_CONTRASTIVE:-True}"
BALANCE="${BALANCE:-downsample}"

GPU="${GPU:-0}"
MASTER_PORT="${MASTER_PORT:-1125}"

# ---- 本地模型路径校验 ----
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
    echo "⚠️  未检测到 nvidia-smi：本流程需要 GPU。"
fi

export NCCL_P2P_DISABLE="${NCCL_P2P_DISABLE:-1}"
export NCCL_IB_DISABLE="${NCCL_IB_DISABLE:-1}"

# ============================================================
# 1. 合并四层数据 → train_ALL.jsonl / valid_ALL.jsonl
# ============================================================
# 合并产物默认写到输出目录，避免污染数据源目录（如 PlanRAG1/mdqa_v6/data）
MERGED_DIR="${MERGED_DIR:-${OUTPUT_ROOT}/merged}"
mkdir -p "${MERGED_DIR}"
TRAIN_FILE="${MERGED_DIR}/train_ALL.jsonl"
VALID_FILE="${MERGED_DIR}/valid_ALL.jsonl"

if [ ! -f "${TRAIN_FILE}" ] || [ "${FORCE_MERGE:-0}" == "1" ]; then
    echo "合并 L1-L4 数据（BALANCE=${BALANCE}）→ ${TRAIN_FILE}"
    "${PYTHON_BIN}" - "${DATA_DIR}" "${BALANCE}" "${MERGED_DIR}" <<'PYEOF'
import json, os, random, sys
from collections import defaultdict

data_dir, balance, merged_dir = sys.argv[1], sys.argv[2], sys.argv[3]
levels = ["L1", "L2", "L3", "L4"]
assert balance in ("downsample", "oversample", "none"), f"未知 BALANCE 策略: {balance}"

train, valid = [], []
for lv in levels:
    for split, store in [("train", train), ("valid", valid)]:
        path = f"{data_dir}/{split}_{lv}.jsonl"
        # 兼容只有 test/valid 的数据源（如 PlanRAG1/mdqa_v6/data）：train 缺失时回退到 test
        if split == "train" and not os.path.exists(path):
            alt = f"{data_dir}/test_{lv}.jsonl"
            if os.path.exists(alt):
                print(f"  ⚠️ 未找到 train_{lv}.jsonl，改用 test_{lv}.jsonl 作为训练集")
                path = alt
        if not os.path.exists(path):
            sys.exit(f"❌ 数据文件不存在: {path}")
        with open(path, encoding="utf-8") as f:
            n = 0
            for line in f:
                line = line.strip()
                if not line:
                    continue
                json.loads(line)  # 校验 JSON 合法性
                store.append(line)
                n += 1
        print(f"  {split}_{lv}: {n} 条")

random.seed(42)

# 按 (level, condition JSON) 划分条件组：同组样本必须整组进/整组不出，
# 防止同一 condition 的样本跨训练子集造成信息泄漏
groups = defaultdict(lambda: defaultdict(list))  # level -> condition key -> [样本行]
for line in train:
    obj = json.loads(line)
    lv = obj["level"]
    key = json.dumps(obj["condition"], sort_keys=True, ensure_ascii=False)
    groups[lv][key].append(line)

for lv in levels:
    n_groups = len(groups[lv])
    n_samples = sum(len(v) for v in groups[lv].values())
    print(f"  train_{lv}: {n_groups} 个条件组 / {n_samples} 条")

picked = {}  # level -> [样本行, ...]
if balance == "none":
    for lv in levels:
        picked[lv] = [line for key_lines in groups[lv].values() for line in key_lines]
else:
    # 以「样本数」为对齐目标、「整组」为操作粒度：
    # 各层条件组粒度差异大（L1/L2/L4 几乎一组一样本，L3 一组约 5 条），
    # 按组数对齐会严重破坏数据量，故先定样本数目标，再按整组取舍。
    counts = {lv: sum(len(v) for v in groups[lv].values()) for lv in levels}
    target = min(counts.values()) if balance == "downsample" else max(counts.values())
    print(f"对齐目标: 每层 ≈{target} 条样本 ({balance})")
    for lv in levels:
        pool = list(groups[lv].values())
        random.shuffle(pool)
        if balance == "downsample":
            chosen, total = [], 0
            for g in pool:
                if total >= target:
                    break
                chosen.append(g)
                total += len(g)
        else:  # oversample：整组复制补齐，不打散组
            chosen = list(pool)
            total = sum(len(g) for g in chosen)
            while total < target:
                for g in pool:
                    if total >= target:
                        break
                    chosen.append(g)
                    total += len(g)
        picked[lv] = [line for g in chosen for line in g]
        print(f"  train_{lv} 对齐后: {len(chosen)} 组 / {len(picked[lv])} 条")

# 合并打乱，让 batch 内混入跨层负样本
merged_train = [line for lv in levels for line in picked[lv]]
random.shuffle(merged_train)

with open(f"{merged_dir}/train_ALL.jsonl", "w", encoding="utf-8") as f:
    f.write("\n".join(merged_train) + "\n")
with open(f"{merged_dir}/valid_ALL.jsonl", "w", encoding="utf-8") as f:
    f.write("\n".join(valid) + "\n")
print(f"合并完成: train_ALL={len(merged_train)} 条 (BALANCE={balance}), valid_ALL={len(valid)} 条")
PYEOF
else
    echo "合并数据已存在，跳过合并（FORCE_MERGE=1 可强制重合并）"
fi

if [ ! -f "${TRAIN_FILE}" ]; then
    echo "❌ 训练数据不存在: ${TRAIN_FILE}"
    echo "   请确认 ${DATA_DIR} 下有 train_L1..L4.jsonl（或可回退的 test_L1..L4.jsonl）"
    exit 1
fi

OUTPUT_DIR="${OUTPUT_ROOT}/ALL"
mkdir -p "${OUTPUT_DIR}"

echo ""
echo "============================================================"
echo "  DOMINO 合并训练 — ALL (L1+L2+L3+L4 → 单一通用 public token)"
echo "  模型: ${LLM_MODEL}"
echo "  训练数据: ${TRAIN_FILE} ($(wc -l < "${TRAIN_FILE}") 条)"
echo "  验证数据: ${VALID_FILE} ($(wc -l < "${VALID_FILE}") 条)"
echo "  输出目录: ${OUTPUT_DIR}"
echo "  public tokens: ${PUBLIC_TOKENS}  private tokens: ${PRIVATE_TOKENS}"
echo "  epochs: ${EPOCHS}  batch: ${BATCH_SIZE}  max_seq_len: ${MAX_SEQ_LEN}  lambda: ${CONTRASTIVE_LAMBDA}"
echo "  use_contrastive: ${USE_CONTRASTIVE}"
echo "  GPU: ${GPU}"
echo "============================================================"
echo ""

# ============================================================
# 2. 训练
# ============================================================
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
    --seed 42 2>&1 | tee "${OUTPUT_DIR}/train_ALL.log"

echo ""
echo "✅ 合并训练完成"
echo "   通用 soft tokens: ${OUTPUT_DIR}/public_soft_token_embeddings.pth"
echo "   训练日志:         ${OUTPUT_DIR}/train_ALL.log"
echo ""
echo "   生成示例（统一 token，所有层级共用）:"
echo "   python scripts/generate_levels.py --mode condition_only \\"
echo "       --soft_prompt_root ${OUTPUT_DIR} \\"
echo "       --cond_root ${DATA_DIR} --levels L4 --target 20"
