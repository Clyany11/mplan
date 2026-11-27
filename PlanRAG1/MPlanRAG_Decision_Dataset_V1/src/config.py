# -*- coding: utf-8 -*-
"""数据集构建的全部常量（唯一配置来源）。

L1-L3 与 L4 共用这里的场景家族表、版本号与路径；各生成器只保留自己的
算法逻辑，不再各自维护一份配额表 / 工具白名单。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# ---------------------------------------------------------------- 路径
DATASET_DIR = ROOT / "dataset"
MDQA_OUTPUT = ROOT.parent / "mdqa_v6" / "output"
SQL = MDQA_OUTPUT / "mysql_data_v1.sql"
CYPHER = MDQA_OUTPUT / "neo4j_data_v1.cypher"
RULES_V2 = MDQA_OUTPUT / "rules_v2.json"

# ---------------------------------------------------------------- 版本
SEED = 20261121
SCENARIOS_PER_FAMILY = 40
BASE_VERSION = "3.1.0"
DATASET_VERSION = "3.2.0"
L4_ORACLE_VERSION = "RB-L4-1.0"
L4_RULE_SET_ID = "DOMINO-Benchmark-v2.0"
L4_PROVENANCE = "ROUTE_B_REAL_EQUIPMENT_INTERCEPTION"

# ---------------------------------------------------------------- 场景家族
# 每个家族 40 个场景，固定 10 题/场景。四元组 = (L1, L2, L3, L4) 题数。
FAMILIES = {
    "S1_PLATFORM_EQUIPMENT": (5, 4, 1, 0),
    "S2_DEPLOYMENT": (3, 5, 2, 0),
    "S3_SIMULATED_LAUNCH": (1, 3, 4, 2),
    "S4_DETECTION_FUSION": (1, 2, 5, 2),
    "S5_DYNAMIC_STATUS": (0, 2, 5, 3),
    "S6_RESPONSE_NEED": (0, 1, 4, 5),
    "S7_VIRTUAL_RESOURCES": (0, 1, 3, 6),
    "S8_CONCURRENT_INCIDENTS": (0, 1, 3, 6),
    "S9_FEEDBACK_REPLAN": (0, 1, 2, 7),
    "S10_INTEGRATED_DECISION": (0, 0, 1, 9),
}
FAMILY_CN = {
    "S1_PLATFORM_EQUIPMENT": "平台装备登记",
    "S2_DEPLOYMENT": "部署关系与平台关联",
    "S3_SIMULATED_LAUNCH": "模拟来袭事件",
    "S4_DETECTION_FUSION": "来袭关联的多源观测",
    "S5_DYNAMIC_STATUS": "目标与证据动态变化",
    "S6_RESPONSE_NEED": "防御响应需求判断",
    "S7_VIRTUAL_RESOURCES": "虚拟响应资源审核",
    "S8_CONCURRENT_INCIDENTS": "多事件并发与证据隔离",
    "S9_FEEDBACK_REPLAN": "执行反馈引起的重新规划",
    "S10_INTEGRATED_DECISION": "连续演训综合决策",
}

# ---------------------------------------------------------------- L4 路线B
# S3..S10 的 L4 配额决定每个场景的 L4 题数，与 FAMILIES 的四元组一致。
# (路线B 家族名, 场景号前缀, 每题数)
L4_FAMILY_ORDER = [
    ("F1_CONTEXT_JOIN", "S3", 2),
    ("F2_CROSS_SOURCE_AUDIT", "S4", 2),
    ("F3_STATE_CHANGE", "S5", 3),
    ("F4_CONSTRAINT_REVIEW", "S6", 5),
    ("F5_PRIORITY_UNIQUENESS", "S7", 6),
    ("F6_MULTI_EVENT_ISOLATION", "S8", 6),
    ("F7_FEEDBACK_REPLAN", "S9", 7),
    ("F8_INTEGRATED_AUDIT", "S10", 9),
]

# 路线B 场景号前缀 -> L1-L3 家族名（前缀号即家族号）
FAMILY_BY_PREFIX = {
    "S3": "S3_SIMULATED_LAUNCH",
    "S4": "S4_DETECTION_FUSION",
    "S5": "S5_DYNAMIC_STATUS",
    "S6": "S6_RESPONSE_NEED",
    "S7": "S7_VIRTUAL_RESOURCES",
    "S8": "S8_CONCURRENT_INCIDENTS",
    "S9": "S9_FEEDBACK_REPLAN",
    "S10": "S10_INTEGRATED_DECISION",
}

# ---------------------------------------------------------------- 工具面
# 题目可见的工具白名单（Oracle 与数据校验共用）
ALLOWED_TOOLS = [
    "mysql.platform_lookup",
    "mysql.loadout_lookup",
    "mysql.equipment_lookup",
    "neo4j.deployment_lookup",
    "neo4j.zone_link_lookup",
    "rules.lookup",
]
REQUIRED_SOURCES = ["mysql", "neo4j", "rules"]

# 需要 Neo4j 部署区域环境佐证的 task_kind（required_sources 追加 zone_link）
ZONE_TASK_KINDS = frozenset({
    "multi_source_context_join", "zone_context_join",
    "deployment_claim_audit", "integrated_zone_recheck",
})
BASE_REQUIRED_TOOLS = (
    "mysql.platform_lookup", "mysql.loadout_lookup",
    "mysql.equipment_lookup", "neo4j.deployment_lookup", "rules.lookup",
)

# ---------------------------------------------------------------- 聚合视图
# 需要写入 L4 行 / 校验一致性的题目与答案视图
QUESTION_VIEWS = (
    "questions_visible.jsonl", "agent_visible/questions.jsonl",
    "splits/train_questions.jsonl", "splits/dev_questions.jsonl",
    "splits/test_questions.jsonl",
)
GOLD_VIEWS = ("gold_hidden.jsonl",)
