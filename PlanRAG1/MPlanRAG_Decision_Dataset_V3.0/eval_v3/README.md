# eval_v3：第 3 章通用模型探针与去偏评测套件

> **设计原则**：严格与第 5 章动态记忆推理框架解耦。所有探针仅使用通用现成大模型与标准检索/工具调用，用于独立回答论文 **RQ2（是否具有真实复杂推理结构）** 与 **RQ3（多等级体系难度区分能力）**。

## 生成文件说明

- `questions_debiased.json`：全量 1,000 题，**剥离 `level` 标签**并统一赋予全部 9 个工具（消除路由偏差）。
- `stratified_subset_200.json`：按场景分层抽样的 20 场景 × 10 题 = 200 题子集（红 10 : 蓝 10，`obs_flip:overlay_flip:fault_flip:five_wave = 4:4:4:8`，含 12 对完整时态翻转对）。
- `oracle_context_pack.json`：全量 1,000 题的 `as_of_s` 截断神谕支撑证据包（含 MySQL/Neo4j/可见观测/生效 overlays/规则正文，0 答案与未来信息泄漏）。

## 常用评测命令（以分层 200 题为例，全量将 `--questions` 改为 `eval_v3/questions_debiased.json`）

```bash
export OPENAI_BASE_URL="https://api.openai.com/v1"
export OPENAI_API_KEY="your-key"

# 1. 无检索直答（Direct LLM，排除参数记忆捷径）
python3 eval_v3/run_generic_probes.py --mode direct --model gpt-4o-mini \
  --questions eval_v3/stratified_subset_200.json --out eval_v3/runs/gpt4omini_direct.jsonl

# 2. 单轮检索直答（Standard Single-RAG，检验简单知识查询上限）
python3 eval_v3/run_generic_probes.py --mode single_rag --model gpt-4o-mini \
  --questions eval_v3/stratified_subset_200.json --out eval_v3/runs/gpt4omini_single_rag.jsonl

# 3. 神谕上下文探针（Oracle-Context，剥离检索误差只测复杂推理）
python3 eval_v3/run_generic_probes.py --mode oracle_context --model gpt-4o-mini \
  --questions eval_v3/stratified_subset_200.json --out eval_v3/runs/gpt4omini_oracle_ctx.jsonl

# 4. 统一 9 工具池标准多轮工具调用（RQ3 横向对比多档位通用模型）
python3 eval_v3/run_generic_probes.py --mode react_tools --model qwen2.5-7b-instruct \
  --questions eval_v3/stratified_subset_200.json --out eval_v3/runs/qwen7b_react.jsonl

# 5. 统一评测与 RQ3 单调性 / 模型区分度统计
python3 eval_v3/evaluate_v3.py \
  eval_v3/runs/gpt4omini_direct.jsonl \
  eval_v3/runs/gpt4omini_single_rag.jsonl \
  eval_v3/runs/gpt4omini_oracle_ctx.jsonl \
  eval_v3/runs/qwen7b_react.jsonl \
  --out eval_v3/eval_summary.json
```
