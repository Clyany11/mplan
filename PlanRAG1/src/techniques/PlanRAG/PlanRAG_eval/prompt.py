# flake8: noqa
from techniques.PlanRAG.PlanRAG.prompt import (
    FORMAT_INSTRUCTIONS,
    PREFIX,
    PREFIX_BY_LEVEL,
    SUFFIX,
    HUMAN_MESSAGE_TEMPLATE,
)

EVALUATOR_AWARE_SUFFIX = """开始！请记住，回复必须严格遵循上述格式。
执行 Relational DB 查询时，必须使用 INSTR() 代替 LIKE。
不要把平台挂载和武器参数误查到 Graph DB。
不要在证据不足时直接下结论；如果还缺关键事实，继续查询。
如果 Observation 已经回答当前 step，必须推进到下一步，禁止重复同一查询。

【评估器反馈说明】
在推理过程中，你会收到来自独立评估器的结构化反馈，包含：
- 信息覆盖度评分（0~1）
- 各维度得分（实体、属性、关系、规则）
- 缺失的关键信息
- 是否建议进入最终决策
请仔细阅读评估器反馈。如果评估器指出 information_coverage < 0.85 且列出了缺失信息，你必须在下一轮优先补齐这些缺失信息，而不是直接输出 Final answer。如果评估器判定 ready_to_decide=true，你可以放心输出 Final answer。"""

FORMAT_INSTRUCTIONS_EVAL = FORMAT_INSTRUCTIONS + """

【评估器反馈阅读指南】
你会在 agent_scratchpad 中看到【评估器判定】段落。请务必：
1. 如果评估器判定 ready_to_decide=false，说明情报不足，必须继续检索，禁止输出 Final answer。
2. 仔细阅读"缺失信息"列表，下一轮 Action 应优先解决这些缺失。
3. 如果评估器判定 ready_to_decide=true，你可以基于已有情报输出 Final answer。"""