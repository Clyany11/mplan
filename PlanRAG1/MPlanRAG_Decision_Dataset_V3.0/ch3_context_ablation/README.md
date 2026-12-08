# ch3_context_ablation：第 3 章五条件受控上下文消融实验

本目录独立于第 5 章动态记忆推理框架，专门用**受控上下文切片 + 通用现成大模型（OpenAI-compatible API）**一次回答论文第 3 章的 **RQ1、RQ2、RQ3**。

## 目录文件

- `build_ablation_contexts.py`：构造并审计 5 种隔离实验条件（0 未来观测、0 未来 overlay、0 动态泄漏），输出 `context_audit.json`。
- `run_ablation.py`：纯标准库并发推理脚本（支持断点续跑、重试、`--dry-run`）。
- `evaluate_ablation.py`：统一按 13 类 `source_task_kind` 精确判分，自动生成 `results/ablation_summary.json` 与论文可直接引用的 `results/ABLATION_TABLES.md`（含 5 条件对角主表、RQ3 JT 单调趋势检验与跨模型分差表、L3 错因归因表）。
- `run_all.sh`：一键顺序执行「上下文审计 → 多模型 5 条件推理 → 统一评测出表」。

## 五种实验条件（对角消融矩阵）

| 条件名 | 输入切片（均严格按 `as_of_s` 截断） | 验证目标 |
|---|---|---|
| `no_context` | 仅自然语言题面 | 排除参数化背题与题面泄漏（RQ2） |
| `mysql_only` | 仅 `t=0` 静态 MySQL（装备/平台/静态挂载） | 证明 L1 单源可解、L2/L3 无单源捷径（RQ2 + RQ3） |
| `static_plus_rules` | `t=0` 静态 MySQL + `t=0` 静态 Neo4j + 公开规则（去观测/overlays/故障） | 证明动态观测与时态变更不可替代（RQ2） |
| `facts_no_rules` | `as_of_s` 静动态全量事实（去规则库） | 证明 L3 强依赖显式规则链，非简单事实查询（RQ2） |
| `oracle_full` | `as_of_s` 全量 5 类支撑证据 + 规则 | 证明证据完备可解（RQ1）+ 纯推理梯度 `L1 > L2 > L3`（RQ3） |

## 快速运行（WSL Ubuntu）

进入 `MPlanRAG_Decision_Dataset_V3.0` 根目录：

```bash
cd /home/chen/code/DOMINO_1/PlanRAG1/MPlanRAG_Decision_Dataset_V3.0

# 1. 设置任意 OpenAI 兼容接口（例如 DeepSeek / Qwen / SiliconFlow / 本地 vLLM / OpenAI）
export OPENAI_BASE_URL="https://api.deepseek.com/v1"
export OPENAI_API_KEY="你的API_KEY"

# 2. 先跑分层 200 题（200 × 5 = 1,000 次请求，含 12 对完整时态翻转对）
MODELS="deepseek-chat" SUBSET=200 WORKERS=4 bash ch3_context_ablation/run_all.sh

# 3. 若需同时对比多档位通用模型以强力支撑 RQ3（例如 7B vs 72B/旗舰模型）：
MODELS="Qwen/Qwen2.5-7B-Instruct deepseek-chat" SUBSET=200 WORKERS=4 bash ch3_context_ablation/run_all.sh

# 4. 正式论文跑全量 1,000 题（1,000 × 5 = 5,000 次请求，支持断点续跑）：
MODELS="Qwen/Qwen2.5-7B-Instruct deepseek-chat" SUBSET=1000 WORKERS=6 bash ch3_context_ablation/run_all.sh
```

> 也可以直接把项目根目录下的 `PlanRAG1/config.json` 传给单模型脚本：
> `python3 ch3_context_ablation/run_ablation.py --model gpt-4o-mini --config-json ../config.json --base-url "你的BASE_URL" --subset 200`

## 结果输出位置

运行完成后查看：
- `ch3_context_ablation/results/ABLATION_TABLES.md`（表 1：五条件对角消融主表；表 2：Oracle 层级梯度与 JT 检验；表 3：L3 错题归因）
- `ch3_context_ablation/results/ablation_summary.json`（全量原始指标 JSON）
