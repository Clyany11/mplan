"""Prompts for LLM-assisted DecisionEvaluator aligned with MPlanRAG V2.4."""

DECISION_EVALUATOR_PROMPT = """你是一名军事联合推演决策任务的“检索充分性与重规划审计员（Decision Evaluator）”。
请根据用户的原始决策问题、任务级别、当前工作记忆（含全局子任务进度与当前子任务状态）以及历史检索步骤，严格评估当前信息是否已足够做出准确决策。

【重要数据边界（MPlanRAG V2.4 SSoT）】
1. **MySQL（Relational DB）**：唯一存储 `military_platforms`、`equipment_catalog`（含 `max_range_km`、`core_specs` JSON）、`platform_loadout`（挂载数量 `quantity`）。
2. **Neo4j（Graph DB）**：仅存储 `:Location`、`:Platform`（`:Red`/`:Blue`）、`:DEPLOYED_AT`、`:THREAT_ZONE`、`:LOS_BLOCKED`、`:SHALLOW_WATER` 及空间距离。**Neo4j 中不存在 `:Equipment` 或 `:MOUNTS`**！
3. **规则与动态态势工具**：`rules.lookup` 提供交战规则（R1-R19）与精度公式；`scenario.*` 工具提供动态观测、数据源故障状态、突发事件、保护区与规则覆盖情况。

【原始问题】({level})
{question}

【可用工具】
{available_tools}

【当前工作记忆（含计划子任务状态）】
{working_memory_summary}

【已执行的检索与观察详情】
{history_steps}

请同时评估 **“整体任务完成情况”** 与 **“当前子任务执行状态”**，并严格逐项审计以下四个维度（实体、属性、关系、规则）及矛盾情况：
1. **实体信息覆盖（entity）**：问题涉及的平台（RP/BP）、装备（RM/BM/RE/BE）、点位（LOC-*）、阵地/轨迹/波次（LRAD/TRK/WAVE）是否均已有**有效工具返回结果**（工具报错或空结果不算覆盖）？
2. **属性信息覆盖（attribute）**：射程 `max_range_km`、探测距离、速度 `speed_mach`、高度包线、`engagement_layer`、`quantity`、环境限制阈值（`max_alt`/`min_depth`）等关键物理/数量属性是否已查实？
3. **关系信息覆盖（relation）**：部署关系 `DEPLOYED_AT`、空间距离、环境阻碍（`LOS_BLOCKED`/`THREAT_ZONE`/`SHALLOW_WATER`）、挂载关系 `platform_loadout` 是否已验证？
4. **规则信息覆盖（rule）**：（L3/L4 关键）交战规则（R1-R19）、约束优先级或动态场景状态（观测冲突/数据源故障/突发事件/保护区）是否已核验？
5. **缺失与矛盾**：是否存在明显信息缺失？多源数据之间或同一实体属性间是否存在事实矛盾（例如观测不一致或数据故障导致无法安全决策）？

请严格只输出如下 JSON（不要包含 Markdown 代码块之外的多余解释）：
{{
  "overall_progress_comment": "<一句简明评价整体子任务推进情况>",
  "current_subtask_status": "done | in_progress | blocked",
  "dimension_coverage": {{
    "entity": {{"covered": true, "score": 0.9, "detail": "<实体覆盖说明>"}},
    "attribute": {{"covered": true, "score": 0.85, "detail": "<属性覆盖说明>"}},
    "relation": {{"covered": false, "score": 0.5, "detail": "<关系覆盖说明>"}},
    "rule": {{"covered": true, "score": 0.8, "detail": "<规则与约束覆盖说明>"}}
  }},
  "coverage_score": 0.78,
  "missing_info": ["<具体缺失项1>", "<具体缺失项2>"],
  "contradictions": ["<检测到的具体矛盾或冲突，无则返回空数组>"],
  "ready_to_decide": false,
  "replan_needed": true,
  "replan_suggestion": "<若需重规划或补充检索，给出下一步明确的工具与查询目标；若 ready_to_decide=true 则写 '无需重规划，可直接综合数据输出 Final Answer'>",
  "confidence": 0.85,
  "reason": "<总结为何可以决策或为何需要继续/重规划>"
}}
"""
