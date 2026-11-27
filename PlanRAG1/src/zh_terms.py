"""答案字段与枚举值的中英文映射。

只翻译数据集答案、工具输出中的字段名与状态值；任务编号、平台/装备编号、
地点编号、规则编号等标识符保持原样。
"""

from __future__ import annotations

import re
from typing import Any, Dict

FIELD_ZH: Dict[str, str] = {
    # L1 / L2
    "equip_id": "装备编号",
    "equipment_name": "装备名称",
    "equipment_category": "装备类别",
    "max_range_km": "最大射程公里",
    "core_specs": "核心参数",
    "field": "字段",
    "value": "取值",
    "platform_id": "平台编号",
    "platform_type": "平台类型",
    "location_id": "地点编号",
    "location_name": "地点名称",
    "distance_km": "距离公里",
    "unit": "单位",
    "locations": "地点列表",
    "first_location_id": "第一地点编号",
    "second_location_id": "第二地点编号",
    "co_deployed": "是否共址部署",
    "first": "第一地点",
    "second": "第二地点",
    "quantity": "数量",
    "location_type": "地点类型",
    # L3
    "response_need": "响应需求",
    "evidence_status": "证据状态",
    "incident_state": "事件状态",
    "protected_zone": "保护区",
    "evidence_ids": "证据编号",
    "previous": "前轮结论",
    "current": "当前结论",
    "changed": "是否变化",
    "preserve_old": "是否保留旧结论",
    "origin_type": "发起平台类型",
    "target_type": "目标类型",
    "target_location": "目标地点",
    "weapon_equip_id": "武器装备编号",
    "weapon_name": "武器名称",
    "weapon_category": "武器类别",
    "weapon_core_specs": "武器核心参数",
    "registered_mount_quantity": "登记挂载数量",
    # L4
    "decision_status": "决策状态",
    "decision_status_cn": "决策状态说明",
    "interceptor_id": "拦截弹编号",
    "interceptor_name": "拦截弹名称",
    "interceptor_class": "拦截弹类别",
    "unique_candidate_id": "唯一候选编号",
    "ambiguous_candidate_ids": "并列候选编号",
    "dual_salvo": "是否双发齐射",
    "rank": "排序",
    "threat_id": "威胁编号",
    "threat_class": "威胁类别",
    "engagement_distance_km": "交战距离公里",
    "platform_distance_km": "平台距离公里",
    "answer_text": "答案说明",
    "answer_format": "答案格式",
    # 场景 / 事件 / 观测结构
    "scenario_id": "场景编号",
    "incident": "事件",
    "audit_claim": "审计声明",
    "observation_epochs": "观测轮次",
    "virtual_resources": "虚拟资源",
    "counterfactual_choices": "反事实选项",
    "event_class": "事件类别",
    "event_id": "事件编号",
    "provenance": "数据来源",
    "registered_at_s": "登记时刻秒",
    "reported_origin_platform_id": "上报发起平台编号",
    "simulated_object_name": "模拟目标名称",
    "state": "状态",
    "target_platform_id": "目标平台编号",
    "track_id": "航迹编号",
    "record_origin": "记录来源",
    "reported_location_id": "上报地点编号",
    "incident_id": "事件编号",
    "case_name": "场景名称",
    # 观测结构
    "observation_id": "观测编号",
    "source_id": "来源编号",
    "epoch_id": "轮次编号",
    "observed_at_s": "观测时刻秒",
    "received_at_s": "接收时刻秒",
    "reported_region": "上报区域",
    "region": "区域",
    "report_status": "报告完整性",
    "field_quality": "字段质量",
    # 事件轮次 / 虚拟资源 / 反事实
    "from_s": "起始秒",
    "to_s": "结束秒",
    "capacity": "容量",
    "status": "状态",
    "supports": "支持事件",
    # L4 排序明细
    "ranking": "排序明细",
    "tier": "层级",
    "near_fit": "近距适配分",
    "range_fit": "射程适配分",
    "speed_fit": "速度适配分",
    # 规则参数
    "audit_deadline_s": "审计截止时刻秒",
    "max_observation_span_seconds": "最大观测时间跨度秒",
    "min_independent_complete_sources": "最少独立完整来源数",
    "round1_cutoff_s": "第一轮截止时刻秒",
    "round2_cutoff_s": "第二轮截止时刻秒",
    # 装备核心参数键
    "engagement_domain": "交战域",
    "engagement_layer": "拦截层",
    "kill_mechanism": "杀伤方式",
    "max_altitude_m": "最大高度米",
    "min_altitude_m": "最小高度米",
    "min_range_km": "最小射程公里",
    "preferred_targets": "优先目标",
    "reaction_time_sec": "反应时间秒",
    "location": "地点",
    # L4 规则术语
    "midcourse": "中段",
    "counter_hypersonic": "反高超音速层",
    "terminal_missile_defense": "末段反导",
    "counter_rocket_artillery_mortar": "反火箭迫击炮层",
    "torpedo": "鱼雷",
    "subsurface_run": "水下航行",
    "speed_mach_interceptor": "拦截弹速度马赫",
    "speed_mach_threat": "威胁速度马赫",
    "priority_chain": "优先层链",
    "ambiguous": "并列",
    "advisory": "建议性",
    "area": "区域防空",
    "point": "点防御",
    "ciws": "近防炮",
    "Rule": "规则",
    "counter_uas": "反无人机",
    "rocket": "火箭炮",
    "mortar": "迫击炮",
    "cruise": "巡航",
    "manned": "有人驾驶",
    "anti_radiation": "反辐射",
    "anti_ship": "反舰",
    "air_to_surface": "空对地",
    # 装备参数 JSON
    "band": "频段",
    "features": "特征",
    "mobility": "机动方式",
    "flight_profile": "飞行剖面",
    "guidance": "制导方式",
    "launch_domain": "发射域",
    "penetration": "突防方式",
    "rcs": "雷达截面积",
    "speed_band": "速度区间",
    "speed_mach": "速度马赫",
    "threat_band": "威胁高度区间",
    "trajectory": "弹道",
    "target_domain": "目标域",
}

VALUE_ZH: Dict[str, str] = {
    # 响应需求
    "NO_ACTIVE_EVENT": "无活跃事件",
    "NO_RESPONSE_INDICATED": "无需响应",
    "DEFER_PENDING_EVIDENCE": "待补充证据",
    "RESPONSE_REVIEW_REQUIRED": "需要响应审核",
    # 证据状态
    "CONFIRMED": "已确认",
    "CONFLICT_UNRESOLVED": "冲突未解决",
    "INSUFFICIENT": "证据不足",
    # 事件状态
    "ACTIVE": "进行中",
    "CANCELLED": "已取消",
    # 决策状态
    "UNIQUE_CANDIDATE": "唯一候选",
    "AMBIGUOUS": "候选并列",
    "THREAT_NOT_INTERCEPTABLE": "威胁不可拦截",
    "NO_ELIGIBLE_RESOURCE": "无合格资源",
    "INSUFFICIENT_EVIDENCE": "证据不足",
    # 拦截弹类别
    "ciws_gun": "近防炮",
    "point_defense_missile": "点防御导弹",
    "area_air_defense": "区域防空",
    "counter_uas_soft_kill": "反无人机软杀伤",
    "counter_uas_hard_kill": "反无人机硬杀伤",
    # 威胁类别
    "air_to_surface_missile": "空对地导弹",
    "anti_ship_missile": "反舰导弹",
    "anti_radiation_missile": "反辐射导弹",
    "guided_bomb": "制导炸弹",
    "cruise_missile": "巡航导弹",
    "ballistic_missile": "弹道导弹",
    "hypersonic_glide": "高超音速滑翔弹",
    "loitering_munition": "巡飞弹",
    "decoy_jammer": "诱饵干扰机",
    "asw_weapon": "反潜武器",
    "uav": "无人机",
    "rocket_artillery": "火箭炮",
    "mortar_round": "迫击炮弹",
    # 观测完整性 / 字段质量
    "COMPLETE": "完整",
    "INCOMPLETE": "不完整",
    "PARTIAL": "部分完整",
    "VALID": "有效",
    "INVALID": "无效",
    "MISSING": "缺失",
    "CONFLICT": "冲突",
    # L1 字段名取值
    "domain": "作战域",
    "platform_type": "平台类型",
    "name": "名称",
    "faction": "阵营",
    # 单位与参数取值
    "km": "公里",
    "glide": "滑翔",
    "land": "陆基",
    "sea": "海基",
    "air": "空基",
    "hypersonic": "高超音速",
    "supersonic": "超音速",
    "subsonic": "亚音速",
    "high_altitude": "高空",
    "medium_altitude": "中空",
    "low_altitude": "低空",
    "ballistic": "弹道",
    # 装备核心参数取值
    "air_breathing": "吸气式",
    "terminal": "末段",
    "fragmentation": "破片杀伤",
    "direct_attack": "直接攻击",
    "air_to_air_missile": "空对空导弹",
    "manned_aircraft": "有人驾驶飞机",
    "mm": "毫米",
    # 事件类别 / 虚拟资源状态 / 数据来源
    "EXERCISE_ALPHA": "演练甲型",
    "EXERCISE_BETA": "演练乙型",
    "READY": "就绪",
    "STANDBY": "待命",
    "SYNTHETIC_AUDIT_FORM": "合成审计表单",
    "ABSTRACT_SYNTHETIC_OBSERVATION": "抽象合成观测",
    "EXERCISE_ONLY_NOT_VERIFIED_REAL_LAUNCH": "仅演练、未核实为真实发射",
}


def _token_pattern(token: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![A-Za-z0-9_]){re.escape(token)}(?![A-Za-z0-9_])")


_KEYS = sorted(FIELD_ZH.items(), key=lambda item: len(item[0]), reverse=True)
_VALUES = sorted(VALUE_ZH.items(), key=lambda item: len(item[0]), reverse=True)


def translate_text(text: Any) -> Any:
    """把答案文本中的字段名、枚举值替换为中文，保持编号不变。"""
    if not isinstance(text, str) or not text:
        return text
    for english, chinese in _KEYS:
        text = _token_pattern(english).sub(chinese, text)
    for english, chinese in _VALUES:
        text = _token_pattern(english).sub(chinese, text)
    text = _token_pattern("True").sub("是", text)
    text = _token_pattern("False").sub("否", text)
    text = _token_pattern("true").sub("是", text)
    text = _token_pattern("false").sub("否", text)
    return text


def translate_obj(value: Any) -> Any:
    """递归翻译 JSON 对象中的键和字符串值。"""
    if isinstance(value, dict):
        return {translate_text(str(key)): translate_obj(item) for key, item in value.items()}
    if isinstance(value, list):
        return [translate_obj(item) for item in value]
    if isinstance(value, bool):
        return "是" if value else "否"
    return translate_text(value)
