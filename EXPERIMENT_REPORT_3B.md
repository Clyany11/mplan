# 实验报告：军事四级问题生成 —— 软 Token / 对比学习消融（Qwen2.5-3B）

日期：2026-10-22
评测脚本：`check_scripts/eval_all.py`（报告：`check_scripts/output/eval_3b_all/eval_report.json`）
生成输出：`outputs/contrastive_levels_3b`、`outputs/contrastive_public_only_3b`、`outputs/llm_levels_3b`

---

## 1. 实验目的

验证两件事：

1. **软 Token 前缀**（256 个 public soft tokens）相对纯 LLM 是否带来下游生成质量收益；
2. **对比学习**（sample-level private token + 对比损失）相对仅公有权重是否带来额外收益。

## 2. 实验设置

### 2.1 三组配置

| | 本文方法（contrastive） | 公有only（public_only） | 纯LLM |
|---|---|---|---|
| 输出目录 | `outputs/contrastive_levels_3b` | `outputs/contrastive_public_only_3b` | `outputs/llm_levels_3b` |
| 软 Token | public 256 个（524,288 参数）+ private 200×256 个（104,857,600 参数） | 仅 public 256 个（524,288 参数） | 无 |
| 训练损失 | `L = CE_pub + CE_pub_priv + log(负样本损失)` | 仅 `CE_pub` | 不训练 |
| 可训练参数 | 105,381,888（3.30%） | 524,288（0.02%） | 0 |
| 推理时注入 | 256 public soft tokens 前置拼接 | 同左 | 不注入（`use_soft_prompt=False`） |

### 2.2 共同设置（保证可比性）

- 基座：Qwen2.5-3B-Instruct（冻结主干，仅训练软 Token）
- 训练：每层 200 条参考问题（`data/data_raw/train_L{1..4}.jsonl`，仅 `question_content` 字段，无 prompt、无层级标识）、5 epochs、batch 2、lr 1e-3、seed 42，共 500 步/层
- 生成：transformers 引擎、temperature 0.9、每层 500 条、同一套四级 prompt 模板 + 2-shot few-shot（few-shot 亦取自训练集）、同一套实体约束与校验重试（最多 5 次）
- 答案由规则引擎基于 World 知识库（`mysql_data_v1.sql` + `1.cypher`）计算，不依赖 LLM

### 2.3 评测口径（`eval_all.py`）

- **表1 正确率**：复用 `check_correctness` 分层检查器（L1 4 分制 ≥3、L2 6 分制 ≥4、L3 4 分制 ≥3、L4 拦截解存在性）
- **表2 实体合规率**：派系一致 + 实体可匹配 + 引号内无知识库外实体
- **表3 多样性**：exact 去重率 / ngram 近重复率 / distinct-2

---

## 3. 实验结果

### 3.1 表1 正确率（pass rate, %）

| 组别 | L1 db_query | L2 spatial | L3 sensor | L4 tactical | 平均 |
|---|---|---|---|---|---|
| 本文方法 | 99.4 | 88.0 | **99.0** | 99.2 | 96.4 |
| 公有only | 99.4 | **88.6** | 96.4 | **100.0** | 96.1 |
| 纯LLM | **99.8** | 87.8 | 99.2 | **100.0** | **96.7** |

三组差异均在 1–13 条（/500）量级。显著性检验（双比例）：

- L3 本文方法 vs 公有only：495 vs 482，**p ≈ 0.006（显著）**
- L4 本文方法 vs 公有only：488 vs 500，**p ≈ 0.0005（显著，本文方法劣）**
- L2：p ≈ 0.77（不显著）；L1：完全一致

### 3.2 表2 实体合规率（%）

| 组别 | L1 | L2 | L3 | L4 | 平均 |
|---|---|---|---|---|---|
| 本文方法 | 65.1 | 97.0 | 7.0 | 99.6 | 67.2 |
| 公有only | 68.5 | 97.6 | 5.8 | 100.0 | 68.0 |
| 纯LLM | 73.0 | 99.4 | 3.2 | 99.0 | 68.7 |

> **注意**：L1/L3 列因检查器口径过严而失效——引号内的特征短语（如"高亚音速突防/末段俯冲"）和带职能后缀的平台名（如"EA-18G电子战压制机"）被误判为知识库外实体。三组同等受影响，该列**不可作为组间判据**；仅 L2/L4 列可信。

### 3.3 表3 多样性

| 组别 | 层级 | exact 去重 | ngram 近重复 | distinct-2 |
|---|---|---|---|---|
| 本文方法 | L1 | 0.0% | **0.0%** | 0.0949 |
| 本文方法 | L2 | 0.4% | 6.4% | 0.0357 |
| 本文方法 | L3 | 0.0% | **5.6%** | 0.0676 |
| 本文方法 | L4 | 2.8% | 26.4% | 0.0310 |
| 公有only | L1 | 2.8% | 16.2% | 0.0965 |
| 公有only | L2 | 0.6% | **4.0%** | 0.0445 |
| 公有only | L3 | 0.0% | 7.4% | 0.0761 |
| 公有only | L4 | 0.4% | 13.8% | 0.0424 |
| 纯LLM | L1 | 0.2% | 2.4% | 0.0969 |
| 纯LLM | L2 | 2.6% | 14.0% | 0.0388 |
| 纯LLM | L3 | 1.0% | 21.0% | 0.0452 |
| 纯LLM | L4 | 0.6% | **13.4%** | 0.0411 |

三组互有胜负，无全面赢家：

- L1：本文方法最好（0%），公有only最差（16.2%）
- L3：本文方法最好（5.6%），纯LLM最差（21.0%）
- L4：本文方法**最差**（26.4%，另有 2.8% exact 重复、8 条空输出），纯LLM/公有only 在 13.4–13.8%
- L2：公有only最好，纯LLM最差

### 3.4 软 Token 表示分析（辅助证据）

对各组 `public_soft_token_embeddings.pth` 直接计算相似度：

| 对比 | 平均 cosine | 相对 L2 距离 |
|---|---|---|
| contrastive vs public_only（组间，各层） | 0.9996–0.9998 | 1.9–2.9% |
| 同组内 L1–L4 层间 | 0.9994–0.9997 | 2.4–3.4% |

**软 Token 几乎不携带层级信息，两种训练方式得到的权重几乎相同**——层级区分完全由推理时的 prompt 模板 + few-shot + 实体约束承担（训练时数据只有裸问题文本，无层级信号）。

### 3.5 训练 loss（辅助证据，不可替代下游指标）

| 层级 L4 | 初始 loss | epoch 3 附近 |
|---|---|---|
| 本文方法 | ~5.67 | ~3.81 |
| 公有only | ~5.29 | ~4.28–4.36 |

本文方法 loss 降得更低，但下游 L4 反而更差（正确率 −0.8pt、近重复 +12.6pt）——训练损失与生成质量在此脱钩。

### 3.6 输出格式污染（"解析：…"混入问题文本）

| 组别 | L1 | L2 | L3 | L4 | 合计/2000 |
|---|---|---|---|---|---|
| 本文方法 | 26 | 15 | 82 | 1 | 124（6.2%） |
| 公有only | 4 | 16 | 55 | 32 | 107（5.4%） |
| 纯LLM | 87 | 6 | 10 | 62 | 165（8.3%） |

三组均存在（校验重试机制的通病），纯LLM 略多但同量级，不影响横向对比结论；属于生成管线需要单独修复的问题。

---

## 4. 结论

1. **正确率维度：软 Token 无可测收益。** 纯 LLM（无任何软 Token）平均正确率最高（96.7%）。三组均被共用的护栏（实体约束 + 白名单 + 校验重试）托到 96%+ 天花板。
2. **多样性维度：若有收益，来自"软 Token 前缀"而非对比学习。** 公有only 与纯LLM 表现同档；对比学习组在 L4 是三组中最差，且出现 exact 重复与空输出。
3. **对比学习唯一站得住的正面证据在 L1/L3**：L1 近重复 0%（对照组 2.4%/16.2%），L3 正确率显著优于公有only（p≈0.006）且多样性远好于纯LLM（5.6% vs 21.0%）。
4. **表示层面：软 Token 未按设计工作。** 组间/层间权重几乎相同（cos ≈ 0.9995），根因是训练目标对"层级"和"对比"均不敏感（batch=2 → 对比损失仅 1 个负样本；训练数据无层级/prompt 信号）。

**综合判断：在当前实现与评测口径下，不能证明对比学习有效；其作用面窄（仅 L1/L3 多样性）且在 L4 出现退化。**

## 5. 与原文（DOMINO paper）的关系

- 原文评测的是"合成数据 SFT 后下游模型在真未来测试集上的 Pass@k"（LiveCodeBench/LiveBench），不是生成文本本身的规则正确率；其消融 `DOMINO-Direct Domain`（对应本文公有only）稳定劣于完整方法，但建立在 40K–80K 合成数据之上。
- 本实验每层仅 200 参考样本 / 500 合成样本，量级差两个数量级；且原文损失为 `L = L1 + λL2`（λ 可调），当前实现为写死的 `CE_pub + CE_pub_priv + log(denom)`，无显式 λ。
- 因此本实验**不构成对原文结论的反驳**，只表明：在少量样本、直接评生成文本的口径下，对比学习无可测收益。

## 6. 已知问题与局限

1. `eval_all.py` 曾存在 `_ALLOWED |= _ARMY` 的 `UnboundLocalError`（已修复为 `update`）；L1/L3 合规率口径待修。
2. 对比损失负样本仅来自 micro-batch（batch=2 → 1 个负样本），对比信号极弱；梯度累积无效（负样本在单次 forward 内取样）。
3. 单 seed、单次运行，p 值仅反映组内样本抽样差异。
4. L4（contrastive）训练日志中出现一次 OOM 警告（`allocate 744488960 bytes`），该层结果可信度存疑。
5. pass rate 天花板效应（96–100%）掩盖组间差异；"解析："污染未清洗。

## 7. 后续工作（按优先级）

1. **训练侧**：batch 提至 8–16（seq 256），显式引入 λ 并扫描 {0.1, 1, 10}，分项日志三个损失分支；监控 public token 相对初始化位移（当前仅 2–3%）。
2. **数据侧**：训练时拼入对应层级 prompt（让软 Token 携带层级信号），或将参考样本扩充至 1000+。
3. **评测侧**：增加语义重复率（`--embed_model BAAI/bge-small-zh-v1.5`）、实体组合覆盖数（对应原文"有效支撑集"）、LLM judge 评分；修复 L1/L3 合规率口径。
4. **工程侧**：生成后清洗"解析："尾缀；L4 重跑排除 OOM 影响；多 seed 重复。
5. 若修完后仍无差异，结论改写为："在该数据规模与领域下，对比学习带来的表示位移不足 5%，下游无可测差异"，并以位移曲线 + loss 分项 + 语义重复率作为支撑。

---

## 附录：复现命令

```bash
# 训练（服务器 Linux 环境）
bash scripts/train_level.sh all                                                    # 本文方法
OUTPUT_ROOT=./outputs/contrastive_public_only_3b USE_CONTRASTIVE=False \
  bash scripts/train_level.sh all                                                  # 公有only

# 生成
python scripts/generate_levels.py --levels L1,L2,L3,L4 --target 500 \
  --inference_engine transformers                                                  # 两组软 Token
python scripts/generate_llm_levels.py --target 500 --inference_engine transformers # 纯LLM

# 统一评测（三组）
python check_scripts/eval_all.py --levels L1,L2,L3,L4 \
  --output_dir check_scripts/output/eval_3b_all
```
