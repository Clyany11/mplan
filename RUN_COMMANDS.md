# DOMINO 三组对照实验 — 运行命令

所有命令均在**仓库根目录**执行（服务器为 `/mnt/workspace/DOMINO`，本地为仓库根）。

> 脚本会自动激活 conda 环境 `domino`（若当前不是该环境）。

---

## 0. 数据准备（只需一次）

```bash
python scripts/prepare_level_data.py
```

产出：`data/data_raw/train_L1.jsonl ... train_L4.jsonl`（每级 200 条）
及 `valid_L1.jsonl ... valid_L4.jsonl`（每级 50 条）。

---

## 1. 本文方法（软 Token + 对比学习）

### 训练

```bash
bash scripts/train_level.sh all
```

默认配置：
- 模型：`<repo>/models/Qwen2.5-3B-Instruct`
- 输出：`<repo>/outputs/contrastive_levels_3b/L1..L4/public_soft_token_embeddings.pth`
- `EPOCHS=5`、`BATCH_SIZE=8`、`MAX_SEQ_LEN=256`、`PUBLIC_TOKENS=256`、`PRIVATE_TOKENS=256`、`CONTRASTIVE_LAMBDA=1.0`、`GPU=0`

> 相比上一轮实验的变化（2026-10）：`BATCH_SIZE` 2→8（batch 内负样本数 = batch−1，batch=2 时对比信号趋近零，对齐原文 InfoNCE 建议 batch≥8）、`MAX_SEQ_LEN` 512→256（控制显存）、新增 `CONTRASTIVE_LAMBDA`（对比损失改为按行 log-sum-exp 的严格 InfoNCE，权重 λ 显式可调，对应原文 L = L1 + λL2）、warmup 50→20。可用环境变量 `CONTRASTIVE_LAMBDA` 覆盖。

### 生成（四级各 500 条）

```bash
python scripts/generate_levels.py --levels L4 --target 500 --inference_engine transformers
```

输出：`outputs/contrastive_levels_3b/L1/constrained_generated_500_samples_temp0.9.jsonl`

> 当前主路径用 `transformers`（软 Token 以 embedding 向量直接拼接，稳定）；vLLM 软 Token 路径尚未跑通，暂不使用。

---

## 2. 公有-only 消融组（关闭对比学习）

### 训练

```bash
OUTPUT_ROOT=./outputs/contrastive_public_only_3b \
USE_CONTRASTIVE=False \
bash scripts/train_level.sh all
```

### 生成

```bash
python scripts/generate_levels.py \
    --soft_prompt_root ./outputs/contrastive_public_only_3b \
    --target 500 --inference_engine transformers
```

```bash
python scripts/generate_levels.py --levels L1 --target 20 --inference_engine transformers
```
输出：`outputs/contrastive_public_only_3b/L1/...`

### 检查
```bash
python check_scripts/check_correctness.py \
  --levels L1,L2,L3,L4 \
  --input_root ./outputs/contrastive_levels_3b
```
---

## 3. 纯 LLM 对照组（无需训练）

```bash
python scripts/generate_llm_levels.py --target 500 --inference_engine transformers
```

输出：`outputs/llm_levels_3b/L1/constrained_generated_500_samples_temp0.9.jsonl`

---

## 4. 统一评测

```bash
python check_scripts/eval_all.py
```

默认评测三组（[eval_all.py#L265-267](check_scripts/eval_all.py)）：

| 组别 | 目录 |
|---|---|
| 本文方法 | `outputs/contrastive_levels_3b` |
| 公有only | `outputs/contrastive_public_only_3b` |
| 纯LLM | `outputs/llm_levels_3b` |

---

## 5. 常用变体

```bash
# ---- 冒烟测试 ----
# 单级训练 1 epoch
EPOCHS=1 bash scripts/train_level.sh L4

# 单级生成 20 条
python scripts/generate_levels.py --levels L1 --target 20 --inference_engine transformers
python scripts/generate_llm_levels.py --levels L1 --target 20 --inference_engine transformers

# ---- 只跑某几级 ----
bash scripts/train_level.sh L1 L2
python scripts/generate_levels.py --levels L1,L2 --target 500 --inference_engine transformers

# ---- 换卡 / 换输出目录 ----
GPU=1 OUTPUT_ROOT=./outputs/xxx bash scripts/train_level.sh all

# ---- 显存吃紧 ----
# 注意 batch 不要低于 4：负样本数 = batch-1，太小则对比损失失效
BATCH_SIZE=4 PUBLIC_TOKENS=128 PRIVATE_TOKENS=128 bash scripts/train_level.sh all

# ---- 评测单级、前 100 条 ----
python check_scripts/eval_all.py --levels L4 --limit 100
```

---

## 6. 注意事项

- `--model_path` 默认已是**绝对路径** `<repo>/models/Qwen2.5-3B-Instruct`；不要传相对路径 `./models/...`，否则会被 modelscope 当成在线仓库 id 去联网拉取并报 404。
- 生成目标不是 500 时，评测要同步改 `--pattern`（默认是 `constrained_generated_500_samples_temp0.9.jsonl`）：
  ```bash
  python check_scripts/eval_all.py --pattern "constrained_generated_*.jsonl"
  ```
- 训练日志：`OUTPUT_ROOT/L1/train_L1.log`。
- 当前主路径为 `--inference_engine transformers`：软 Token 以 embedding 向量直接拼接，稳定，但逐条生成、速度较慢。
- vLLM 软 Token 路径尚未跑通（`<soft_i>` 可能未被识别为特殊 token），暂不作为默认。
- 纯 LLM 组没有软 Token，若需要加速可以尝试 `--inference_engine vllm`。
- transformers 路径生成侧（2026-10 起）：`max_new_tokens` 350，自动清洗回声/截断输出；**校验 5 次失败的样本不再写入结果文件**（旧版会写入空/残缺问题污染“解析”计数），连续失败只记日志，跑完看 `generate_levels` 日志中的 `consecutive_failures`。
- 评测口径同步修复：引号实体白名单加入装备属性值（飞行特征/制导方式等描述性短语放行），库外武器别名（“战斧”“鱼叉”等）仍判罚。
