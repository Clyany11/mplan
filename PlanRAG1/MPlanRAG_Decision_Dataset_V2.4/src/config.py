# -*- coding: utf-8 -*-
"""V2.3 统一场景数据集的全局常量：路径、规模、选边表、中英文枚举映射。

约定（方案 §3 A1）：
  * 数据集内的字段名（JSON 键）统一英文，枚举值与题目/答案/故事正文保持中文；
  * 源代码标识符、文件名、路径、主键编码（SCN_/LOC-/平台与装备编号）保持 ASCII；
  * 内部计算一律使用知识库原生英文枚举，字段名落盘时经 src/fields.py 翻译。
"""
from __future__ import annotations

from pathlib import Path

# ---------------------------------------------------------------- 路径
ROOT = Path(__file__).resolve().parents[1]
DATASET_DIR = ROOT / "dataset"
DATA_DIR = ROOT / "data"
SQL = DATA_DIR / "mysql_data_v2.sql"
CYPHER = DATA_DIR / "neo4j_data_v2.cypher"
RULES_V2 = DATA_DIR / "rules_v24.json"

SEED = 20261125
DATASET_VERSION = "2.4.0"
ORACLE_VERSION = "RB-L4-2.0"
RULE_SET_ID = "DOMINO-Benchmark-v2.4"
WORLD_VERSION = "统一故事世界-v2.4"

# ---------------------------------------------------------------- 规模（400 场景 / 4,000 题，未切分全量模式）
SCENARIO_COUNT = 400
LEVEL_QUOTA = {1: 1, 2: 2, 3: 3, 4: 4}          # 每场景固定题量
LEVEL_TOTAL = {1: 400, 2: 800, 3: 1200, 4: 1600}
SPLIT_MODE = "unsplit"
SPLIT_QUOTA = {"全量": 400}

# ---------------------------------------------------------------- 层级
# 落盘值与主键编码一致，统一用 L1..L4。
LEVEL_NAMES = {1: "L1", 2: "L2", 3: "L3", 4: "L4"}

# ---------------------------------------------------------------- 工具（ASCII 标识符）
ALLOWED_TOOLS = [
    "mysql.platform_lookup",
    "mysql.loadout_lookup",
    "mysql.equipment_lookup",
    "neo4j.deployment_lookup",
    "neo4j.location_platforms_lookup",
    "neo4j.zone_link_lookup",
    "rules.lookup",
    "scenario.observation_lookup",
    "scenario.source_status_lookup",
]
REQUIRED_SOURCES = ["mysql", "neo4j", "rules"]
BASE_REQUIRED_TOOLS = (
    "mysql.platform_lookup", "mysql.loadout_lookup",
    "mysql.equipment_lookup", "neo4j.deployment_lookup", "rules.lookup",
)

# ---------------------------------------------------------------- 阵营 / 域
FACTION_CN = {"蓝方": "蓝方", "红方": "红方"}
DOMAIN_CN = {"海基": "海上平台", "空基": "空中平台", "陆基": "陆上阵地"}
INTERCEPTOR_CLASS_CN = {
    "area_air_defense": "区域防空拦截",
    "point_defense_missile": "点防御拦截",
    "ciws_gun": "近防炮拦截",
    "terminal_missile_defense": "末段反导拦截",
    "midcourse_missile_defense": "中段反导拦截",
    "counter_hypersonic": "反高超拦截",
    "counter_rocket_artillery_mortar": "反火箭炮/迫击炮拦截",
    "counter_uas_soft_kill": "反无人机软杀伤",
    "counter_uas_hard_kill": "反无人机硬杀伤",
}
THREAT_CLASS_CN = {
    "manned_aircraft": "有人驾驶飞机",
    "cruise_missile": "巡航导弹",
    "ballistic_missile": "弹道导弹",
    "hypersonic_glide": "高超音速滑翔武器",
    "air_to_surface_missile": "空对地导弹",
    "guided_bomb": "制导炸弹",
    "uav": "无人机",
    "loitering_munition": "巡飞弹",
    "rocket_artillery": "火箭炮弹药",
    "mortar_round": "迫击炮弹",
    "anti_radiation_missile": "反辐射导弹",
    "anti_ship_missile": "反舰导弹",
    "decoy_jammer": "诱饵/电子干扰装置",
    "asw_weapon": "反潜武器",
    "torpedo": "鱼雷",
    "air_to_air_missile": "空对空导弹",
}
DECISION_STATUS_CN = {
    "UNIQUE_CANDIDATE": "存在唯一最优拦截候选",
    "AMBIGUOUS": "多个候选排序完全并列，无法给出唯一答案",
    "NO_ELIGIBLE_RESOURCE": "当前不存在任何合格的拦截资源",
    "THREAT_NOT_INTERCEPTABLE": "该威胁不属于可拦截类别，不应给出拦截方案",
    "INSUFFICIENT_EVIDENCE": "必需数据源不可用，证据不足，无法完成拦截决策",
}
# 答案里使用的短枚举值（与上面的解释性长文本区分）
DECISION_STATUS_SHORT = {
    "UNIQUE_CANDIDATE": "唯一最优候选",
    "AMBIGUOUS": "并列无法唯一",
    "NO_ELIGIBLE_RESOURCE": "无合格资源",
    "THREAT_NOT_INTERCEPTABLE": "威胁不可拦截",
    "INSUFFICIENT_EVIDENCE": "证据不足",
}

# ---------------------------------------------------------------- 第三层证据画像
EVIDENCE_PROFILES = {
    "匹配已确认": "多源独立报告一致，确认来袭区域与受保护区域相同",
    "不匹配已确认": "多源独立报告一致，确认来袭区域与受保护区域不同",
    "证据冲突": "不同信息源对来袭区域给出互相矛盾的报告",
    "证据不足": "观测尚未达到确认门槛，无法作出来袭区域结论",
}
EVIDENCE_PROFILE_WEIGHTS = {
    "匹配已确认": 3, "不匹配已确认": 3, "证据冲突": 3, "证据不足": 3,
}

# ---------------------------------------------------------------- 十六类故事（400 / 16 = 25 场景/类）
STORY_TYPES = [
    ("远程精确打击与要地防空", "远程精确打击"),
    ("海上编队对抗与反舰拦截", "海上编队对抗"),
    ("空中突防与要地制空", "空中突防"),
    ("弹道导弹与高超音速防御", "导弹防御"),
    ("无人机蜂群与近程防御", "无人机蜂群"),
    ("反辐射打击与雷达攻防", "反辐射打击"),
    ("两栖登陆与岸滩火力", "两栖登陆"),
    ("岛礁争夺与海上封锁", "岛礁争夺"),
    ("巡航导弹饱和攻击", "巡航导弹饱和"),
    ("联合作战体系对抗", "体系对抗"),
    ("近岸要点反导与防空掩护", "近岸要点防空"),
    ("高空隐身突防与防空反制", "高空隐身反制"),
    ("远海护航编队区域防空", "远海护航防空"),
    ("山地防空枢纽要地保卫", "山地枢纽防空"),
    ("多域协同电磁对抗与防空", "电磁对抗防空"),
    ("防区外滑翔精确打击拦截", "滑翔打击拦截"),
]

# ---------------------------------------------------------------- 第四层编排
NONUNIQUE_STATUSES = (
    "AMBIGUOUS", "NO_ELIGIBLE_RESOURCE",
    "THREAT_NOT_INTERCEPTABLE", "INSUFFICIENT_EVIDENCE",
)
# 目标分布：唯一最优 960；其余四状态各 160（合计 640 个非唯一题）
NONUNIQUE_PER_STATUS = 160
UNIQUE_TOTAL = 960
UNIQUE_PER_SCENARIO = 3
DOUBLE_NONUNIQUE_SCENARIOS = 40

# 未切分模式下不锁定 OOD 保留地点，48 个防御地点全部均衡参与
OOD_DEFENSE_LOCATIONS = ()

# 第四层四个判定时点（秒）：早/中/晚/最晚
L4_TIMES = (3600, 4800, 6600, 8400)
