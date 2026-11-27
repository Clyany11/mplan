# -*- coding: utf-8 -*-
"""数据集字段名的中英映射（落盘边界翻译）。

约定（用户确认）：
  * JSON 的 **键** 一律英文（scenario_id / level / task_kind / as_of_s ...）；
  * 枚举 **值**、题目/答案正文、故事正文保持中文；
  * 源代码内部继续使用中文键，只在写盘时 `to_en`、读取时 `to_cn`，
    避免把翻译散落到每个业务模块。

例外：以枚举值当键的聚合表（层级题量、切分题量、第四层决策状态分布）
在两侧都保持中文，见 `ENUM_KEYS`——它们不是字段名，而是枚举值的字典形式。
"""
from __future__ import annotations

from typing import Iterator

from . import config as C

CN2EN = {
    # ---------------------------------------------------------- 题目 / 金标准
    "题目编号": "question_id",
    "场景编号": "scenario_id",
    "层级": "level",
    "题型": "task_kind",
    "时点秒": "as_of_s",
    "题目": "question",
    "允许工具": "allowed_tools",
    "规则集编号": "rule_set_id",
    "来源说明": "provenance",
    "答案": "answer",
    "完整答案": "answer_detail",
    "推理步骤": "reasoning_step",
    "参考工具轨迹": "reference_tool_trace",
    "证据引用": "evidence_refs",
    "规则引用": "rule_refs",
    "计算版本": "calc_version",
    "数据来源要求": "required_sources",
    "需要复核": "needs_review",
    # ---------------------------------------------------------- 第一层
    "装备排序": "equipment_ranking",
    "排名": "rank",
    "装备编号": "equipment_id",
    "装备名称": "equipment_name",
    "最大射程公里": "max_range_km",
    "速度马赫": "speed_mach",
    "射程最大装备编号": "longest_range_equipment_id",
    "射程最大装备名称": "longest_range_equipment_name",
    "射程最大公里": "longest_range_km",
    "速度最快装备编号": "fastest_equipment_id",
    "速度最快装备名称": "fastest_equipment_name",
    "速度最快马赫": "fastest_speed_mach",
    # ---------------------------------------------------------- 第二层
    "平台编号": "platform_id",
    "平台名称": "platform_name",
    "阵营": "faction",
    "域": "domain",
    "平台类型": "platform_type",
    "攻方平台编号": "attacker_platform_id",
    "攻方平台名称": "attacker_platform_name",
    "攻方部署地点编号": "attacker_location_id",
    "攻方部署地点名称": "attacker_location_name",
    "守方平台编号": "defender_platform_id",
    "守方平台名称": "defender_platform_name",
    "守方部署地点编号": "defender_location_id",
    "守方部署地点名称": "defender_location_name",
    "两地直线距离公里": "distance_km",
    "防御地点编号": "defense_location_id",
    "防御地点名称": "defense_location_name",
    "部署平台清单": "deployed_platforms",
    "具备拦截能力的平台编号": "interceptor_capable_platform_ids",
    "部署平台数量": "deployed_platform_count",
    "拦截装备": "interceptor_loadout",
    "拦截武器类别": "interceptor_class",
    "数量": "quantity",
    "装备类别": "equipment_category",
    "是否拦截资源": "is_interceptor",
    "部署地点编号": "deployment_location_id",
    "部署地点名称": "deployment_location_name",
    "挂载清单": "loadout",
    "挂载装备总数": "loadout_count",
    "拦截资源数量": "interceptor_count",
    # ---------------------------------------------------------- 第三层
    "批次": "round_no",
    "受保护区域编号": "protected_zone_id",
    "受保护区域名称": "protected_zone_name",
    "证据状态": "evidence_status",
    "证据区域编号": "evidence_zone_id",
    "证据区域名称": "evidence_zone_name",
    "证据编号": "evidence_ids",
    "防御响应需求": "response_need",
    "第一轮证据状态": "round1_evidence_status",
    "第一轮证据区域编号": "round1_evidence_zone_id",
    "第一轮防御响应需求": "round1_response_need",
    "第二轮证据状态": "round2_evidence_status",
    "第二轮证据区域编号": "round2_evidence_zone_id",
    "第二轮证据区域名称": "round2_evidence_zone_name",
    "第二轮证据编号": "round2_evidence_ids",
    "第二轮防御响应需求": "round2_response_need",
    "结论是否变化": "conclusion_changed",
    "当前有效结论": "current_conclusion",
    "历史结论是否保留": "history_retained",
    # ---------------------------------------------------------- 第四层
    "决策状态": "decision_status",
    "建议拦截装备编号": "selected_interceptor_id",
    "结论": "conclusion",
    "合格资源数量": "eligible_candidate_count",
    "决定性依据": "decisive_factor",
    "原条件决策状态": "original_decision_status",
    "反事实决策状态": "counterfactual_decision_status",
    "决策是否变化": "decision_changed",
    "反事实拦截装备编号": "counterfactual_interceptor_id",
    "决策状态说明": "decision_status_detail",
    "标准答案文本": "answer_text",
    "唯一候选编号": "unique_candidate_id",
    "拦截装备编号": "interceptor_id",
    "拦截装备名称": "interceptor_name",
    "并列候选编号": "ambiguous_candidate_ids",
    "建议双发齐射": "recommend_dual_salvo",
    "优先级名次": "priority_rank",
    "完整排序": "full_ranking",
    "排序明细": "ranking_detail",
    "威胁装备编号": "threat_equipment_id",
    "威胁装备名称": "threat_equipment_name",
    "威胁类别": "threat_class_cn",
    "交战距离公里": "engagement_range_km",
    "平台距离公里": "platform_distance_km",
    "候选审核": "candidate_audit",
    "不可用数据源": "unavailable_sources",
    "不充分原因": "insufficient_reason",
    "执行防御平台编号": "decision_platform_id",
    "协同接替": "collaborative_fallback",
    "需要重规划": "replan_required",
    "触发规则": "triggered_rules",
    "环境关系列表": "environment_links",
    "环境关系数量": "environment_link_count",
    "动态状态变更": "overlays",
    "是否合格": "eligible",
    "淘汰阶段": "rejected_stage",
    "淘汰原因": "rejected_reason",
    "名次": "place",
    "层级名次": "tier",
    "目标适配": "near_fit",
    "射程适配": "range_fit",
    "速度适配": "speed_fit",
    "答题格式": "answer_format",
    # ---------------------------------------------------------- 场景文档
    "数据集版本": "dataset_version",
    "世界版本": "world_version",
    "切分": "split",
    "切分子集": "split_subset",
    "故事类型": "story_type",
    "选边": "sides",
    "防守方阵营": "defense_faction",
    "攻击方阵营": "attack_faction",
    "选边依据": "side_rule",
    "故事": "story",
    "参演平台": "performing_platforms",
    "涉及地点": "involved_locations",
    "事件": "incident",
    "打击波次": "strike_waves",
    "观测公开访问": "observations",
    "分层规则": "layer_rules",
    "第四层规则": "l4_rules",
    "工具清单": "tools",
    "知识库指纹": "kb_fingerprint",
    # 事件
    "事件编号": "event_id",
    "发射平台编号": "launcher_platform_id",
    "发射平台名称": "launcher_platform_name",
    "来袭装备编号": "incoming_equipment_id",
    "来袭装备名称": "incoming_equipment_name",
    "目标平台编号": "target_platform_id",
    "目标平台名称": "target_platform_name",
    "时间秒": "time_s",
    # 故事
    "标题": "title",
    "背景": "background",
    "兵力构成": "force_composition",
    "兵力分工": "force_roles",
    "事件经过": "event_narrative",
    "情报保障": "intelligence_support",
    "时间线": "timeline",
    "时点": "timepoint",
    "秒": "offset_s",
    "说明": "note",
    # 观测
    "观测编号": "observation_id",
    "航迹编号": "track_id",
    "报告方": "source_id",
    "报告区域编号": "reported_zone_id",
    "报告区域名称": "reported_zone_name",
    "报告时间秒": "reported_at_s",
    "接收时间秒": "received_at_s",
    "来源状态": "source_status",
    # 地点
    "地点编号": "location_id",
    "地点名称": "location_name",
    "纬度": "latitude",
    "经度": "longitude",
    "地点类型": "location_type",
    # 打击波次
    "判定时点秒": "beat_time_s",
    "防御平台编号": "defense_platform_id",
    "防御平台名称": "defense_platform_name",
    # 第四层事件（隐藏）
    "判定时点": "decision_points",
    "状态": "status",
    "交战条件": "engagement_condition",
    "故障注入": "fault_injection",
    "决策结论": "decision_conclusion",
    # 事件时间线（隐藏）
    "事件类型": "event_type",
    "关联编号": "related_id",
    # 场景索引
    "参演平台数": "platform_count",
    "涉及装备数": "equipment_count",
    "涉及地点数": "location_count",
    "题数": "question_count",
    # 知识库快照
    "指纹": "fingerprint",
    "摘要": "digest",
    "源文件哈希": "source_hashes",
    "地点": "locations",
    "平台": "platforms",
    "装备": "equipment",
    "挂载关系": "loadouts",
    "部署关系": "deployments",
    "环境关系": "env_edges",
    "关系类型": "rel_type",
    "起点地点编号": "from_location_id",
    "终点地点编号": "to_location_id",
    "属性": "props",
    "最大速度公里每小时": "max_speed_kmh",
    "最小射程公里": "min_range_km",
    "制导方式": "guidance",
    "目标偏好": "preferred_targets",
    # 规则目录
    "规则编号": "rule_id",
    "内容": "content",
    "规则版本": "rule_version",
    "适用基准": "benchmark",
    "计算精度": "precision",
    "小数位": "decimal_places",
    "并列判定": "tie_policy",
    "射程适配公式": "range_fit_formula",
    "速度适配公式": "speed_fit_formula",
    "规则清单": "rules",
    "规则类型": "rule_kind",
    "规则表述": "rule_text",
    # manifest
    "生成器版本": "generator_version",
    "随机种子": "seed",
    "场景数": "scenario_count",
    "层级题量": "level_counts",
    "切分题量": "split_counts",
    "第四层决策状态分布": "l4_status_distribution",
    "校验通过": "validated",
    # 构建报告
    "构建说明": "build_notes",
    "覆盖统计": "coverage",
    "场景摘要": "scenario_summary",
    "第四层状态": "l4_statuses",
    "第四层时点": "l4_times",
    # 校验报告
    "全部通过": "all_passed",
    "失败项数": "failed_count",
    "检查项": "checks",
    "名称": "check",
    "通过": "passed",
}

EN2CN = {v: k for k, v in CN2EN.items()}
if len(EN2CN) != len(CN2EN):
    raise AssertionError("字段英译名存在重复，反向映射会丢键")

# 以枚举值当键的聚合表：这些键不是字段名，两侧都保持中文。
ENUM_KEYS = frozenset(
    set(C.LEVEL_NAMES.values())      # L1..L4
    | set(C.SPLIT_QUOTA)             # 训练/验证/测试
    | set(C.DECISION_STATUS_SHORT.values())  # 五类决策状态短名
)


def en_key(key: str) -> str:
    return CN2EN.get(key, key)


def to_en(obj):
    if isinstance(obj, dict):
        return {CN2EN.get(k, k): to_en(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [to_en(x) for x in obj]
    return obj


def to_cn(obj):
    if isinstance(obj, dict):
        return {EN2CN.get(k, k): to_cn(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [to_cn(x) for x in obj]
    return obj


def walk_keys(obj) -> Iterator[str]:
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield key
            yield from walk_keys(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from walk_keys(value)


def has_cn(text) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in str(text))
