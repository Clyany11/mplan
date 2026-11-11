# -*- coding: utf-8 -*-
"""DOMINO-Benchmark-v2.0 统一标准答案计算模块。

生成器与评测器共用本模块重算参考答案；规则正确性另由 tests_rules.py 独立验证，
不因「两端调用同一函数」而豁免。

核心语义：
- 硬性合法性约束（Rule 1~4）先过滤；
- Rule 15 为严格字典序排序：tier > near_fit > range_fit > speed_fit，逐级比较；
- 完全并列（四字段按 6 位小数舍入后全等）→ unique=False，拒绝为 ambiguous；
- 全部计算确定性：不依赖候选枚举顺序，不依赖随机数，不依赖历史计数。

与 Legacy-v1 的关系：v1 的 can_intercept_target/_score_interceptor_candidate
保留不动；本模块的 is_legal_interceptor_v2 与 v1 在当前知识库上的唯一语义差异
是空 preferred_targets（当前库无此类挂载装备，结果等价）。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from generate_planrag_mdqa import (  # noqa: E402
    World,
    Equipment,
    haversine_km,
    interceptor_class,
    is_air_defense,
    is_anti_ship,
    is_interceptable_threat,
    is_missile,
    preferred_targets,
    weapon_min_range,
    weapon_penetration,
    weapon_rcs,
    weapon_speed,
    weapon_speed_band,
    weapon_threat_class,
    weapon_trajectory,
    weapon_guidance,
)

from benchmark_v2.rules_def import (  # noqa: E402
    DECIMAL_PLACES,
    RULE_VERSION,
    layer_tier,
    rule_hash,
)


def _round6(value: float) -> float:
    return round(float(value), DECIMAL_PLACES)


# ---------------------------------------------------------------------------
# Rule 1~4：硬性合法性约束
# ---------------------------------------------------------------------------

def is_legal_interceptor_v2(eq: Equipment, threat: Equipment, distance_km: float) -> bool:
    """v2 合法性检查（Rule 1~4）。

    与 v1 can_intercept_target 的差异仅在 Rule 3：v2 要求 preferred_targets
    非空且包含 threat_class（严格文字语义）；当前知识库无空 preferred_targets
    的挂载防空装备，两实现判定结果一致。
    """
    if not interceptor_class(eq):  # 非拦截资源
        return False
    if not is_interceptable_threat(threat):  # Rule 1/2
        return False
    targets = set(preferred_targets(eq))
    if not targets:  # Rule 3（v2 严格语义：空视为未声明适用目标）
        return False
    if weapon_threat_class(threat) not in targets:  # Rule 3
        return False
    if distance_km < weapon_min_range(eq) or distance_km > eq.max_range_km:  # Rule 4
        return False
    return True


# ---------------------------------------------------------------------------
# Rule 15：严格字典序排序
# ---------------------------------------------------------------------------

def get_candidate_rank(
    candidate: Equipment,
    threat: Equipment,
    distance_km: float,
    rules: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """计算候选的 Rule 15 排序字段（严格字典序，无加权求和）。

    返回 {"tier", "near_fit", "range_fit", "speed_fit"}，各 float 字段已按
    DECIMAL_PLACES 舍入。前提：candidate 已通过 is_legal_interceptor_v2。
    """
    threat_class = weapon_threat_class(threat)
    tier = layer_tier(threat_class, distance_km, interceptor_class(candidate))
    near_fit = 1.0 if threat_class in preferred_targets(candidate) else 0.0
    range_fit = 1.0 - abs(candidate.max_range_km - distance_km) / max(candidate.max_range_km, 1.0)
    speed_fit = min(weapon_speed(candidate) / max(weapon_speed(threat), 0.1), 2.0)
    return {
        "tier": int(tier),
        "near_fit": _round6(near_fit),
        "range_fit": _round6(range_fit),
        "speed_fit": _round6(speed_fit),
    }


def rank_sort_key(rank: Dict[str, Any]) -> Tuple[int, float, float, float]:
    """字典序排序键：tier 越小越优；其余三个舍入后的指标越大越优（取负）。"""
    return (rank["tier"], -rank["near_fit"], -rank["range_fit"], -rank["speed_fit"])


def ranks_equal(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """并列判定：四个排序字段舍入后完全相等。"""
    return (
        a["tier"] == b["tier"]
        and a["near_fit"] == b["near_fit"]
        and a["range_fit"] == b["range_fit"]
        and a["speed_fit"] == b["speed_fit"]
    )


def dual_salvo_annotation(threat: Equipment) -> bool:
    """Rule 16（advisory）：RCS <= 0.2 且 speed_band 为 supersonic/hypersonic。仅作答案标注。"""
    return weapon_rcs(threat) <= 0.2 and weapon_speed_band(threat) in {"supersonic", "hypersonic"}


# ---------------------------------------------------------------------------
# L4：决策回答
# ---------------------------------------------------------------------------

def _result_base() -> Dict[str, Any]:
    return {
        "valid": False,
        "unique": False,
        "rule_version": RULE_VERSION,
        "answer": None,
        "eligible_candidates": [],
        "ranking_evidence": [],
        "rejection_reason": None,
        "rejection_detail": "",
        "tied_candidate_ids": [],
    }


def _resolve_equipment_by_name(world: World, name: str) -> Optional[Equipment]:
    matches = [eq for eq in world.equipment.values() if eq.name == name]
    if len(matches) == 1:
        return matches[0]
    return None


def _mounted_equipment(world: World, graph_mounts: Dict[str, List], platform_id: str) -> List[Equipment]:
    mounted = []
    for equip_id, _qty in graph_mounts.get(platform_id, []):
        eq = world.equipment.get(equip_id)
        if eq is not None:
            mounted.append(eq)
    return mounted


def evaluate_l4(condition: Dict[str, Any], world: World, graph_mounts: Dict[str, List]) -> Dict[str, Any]:
    """对单个 L4 条件执行 v2 标准答案计算。

    condition 必含：attacker_platform{id,name}、defender_platform{id,name}、
    main_threat_equipment{name,threat_class}、engagement_distance_km；
    可含 attacker_location / defender_location（名称，用于与部署一致性校验）。
    """
    result = _result_base()

    def reject(reason: str, detail: str) -> Dict[str, Any]:
        result["rejection_reason"] = reason
        result["rejection_detail"] = detail
        return result

    # ---- 条件完整性与实体可追溯性 ----
    try:
        attacker_id = str(condition["attacker_platform"]["id"])
        defender_id = str(condition["defender_platform"]["id"])
        threat_name = str(condition["main_threat_equipment"]["name"])
        threat_class_cond = str(condition["main_threat_equipment"]["threat_class"])
        distance_km = float(condition["engagement_distance_km"])
    except (KeyError, TypeError, ValueError) as error:
        return reject("invalid_condition", f"缺少或非法字段: {error}")

    attacker = world.platforms.get(attacker_id)
    defender = world.platforms.get(defender_id)
    if attacker is None or defender is None:
        return reject("unknown_platform", f"attacker={attacker_id}, defender={defender_id}")
    if attacker.faction != "蓝方":
        return reject("faction_mismatch", f"attacker {attacker_id} 不是蓝方平台")
    if defender.faction != "红方":
        return reject("faction_mismatch", f"defender {defender_id} 不是红方平台")

    threat = _resolve_equipment_by_name(world, threat_name)
    if threat is None:
        return reject("ambiguous_or_unknown_threat", f"按名称无法唯一定位装备: {threat_name}")
    if weapon_threat_class(threat) != threat_class_cond:
        return reject("threat_class_mismatch", f"{threat_name}: condition={threat_class_cond}, kb={weapon_threat_class(threat)}")
    if threat.equip_id not in {eq.equip_id for eq in _mounted_equipment(world, graph_mounts, attacker_id)}:
        return reject("threat_not_mounted_on_attacker", f"{threat.equip_id} 未挂载于 {attacker_id}")
    if not is_interceptable_threat(threat):
        return reject("threat_not_interceptable", f"{threat.equip_id} 不可拦截（Rule 1/2）")

    platform_distance = world.get_distance_between_platforms(attacker_id, defender_id)
    if platform_distance is None:
        return reject("missing_deployment", f"{attacker_id} 或 {defender_id} 无部署位置")
    # 场景空间定义（继承 v1 网格）：交战距离不超过 max(1.0, round(平台距离,1))。
    if distance_km <= 0 or distance_km > max(1.0, round(platform_distance, 1)) + 1e-9:
        return reject("distance_exceeds_platform_distance",
                      f"engagement={distance_km}, platform_distance={platform_distance:.1f}")

    for key, platform_id in (("attacker_location", attacker_id), ("defender_location", defender_id)):
        if key in condition:
            loc = world.get_location_of_platform(platform_id)
            if loc is None or loc.name != condition[key]:
                return reject("location_mismatch", f"{key}: condition={condition[key]}, kb={loc.name if loc else None}")

    # ---- Rule 1~4 合法性过滤 ----
    mounted_defense = _mounted_equipment(world, graph_mounts, defender_id)
    legal = [eq for eq in mounted_defense if is_legal_interceptor_v2(eq, threat, distance_km)]
    if not legal:
        return reject("no_legal_candidate", f"{defender_id} 对 {threat.equip_id}@{distance_km}km 无合法拦截资源")

    # ---- Rule 15 严格字典序排序 ----
    ranked: List[Tuple[Tuple[Any, ...], str, Equipment, Dict[str, Any]]] = []
    for eq in legal:
        rank = get_candidate_rank(eq, threat, distance_km)
        ranked.append((rank_sort_key(rank), eq.equip_id, eq, rank))
    ranked.sort(key=lambda item: (item[0], item[1]))  # 排序键 + equip_id 仅用于输出稳定，不用于取第一名
    best_key = ranked[0][0]
    tied = [item for item in ranked if item[0] == best_key]

    result["eligible_candidates"] = [
        {"equip_id": eq.equip_id, "name": eq.name, "interceptor_class": interceptor_class(eq)}
        for _k, _eid, eq, _r in ranked
    ]
    result["ranking_evidence"] = [
        {
            "equip_id": eq.equip_id,
            "name": eq.name,
            "interceptor_class": interceptor_class(eq),
            **rank,
        }
        for _k, _eid, eq, rank in ranked
    ]

    if len(tied) > 1:
        result["tied_candidate_ids"] = sorted(eq.equip_id for _k, _eid, eq, _r in tied)
        return reject("ambiguous_best_candidate",
                      "Rule 15 四字段舍入后完全并列: " + ", ".join(result["tied_candidate_ids"]))

    _k, _eid, winner, winner_rank = ranked[0]
    dual_salvo = dual_salvo_annotation(threat)
    answer_text = (
        f"应优先采取“{interceptor_class(winner)}”对应的拦截层，调用“{winner.name}”"
        + ("（建议双发齐射）" if dual_salvo else "")
        + "。"
    )
    result["valid"] = True
    result["unique"] = True
    result["answer"] = {
        "interceptor_id": winner.equip_id,
        "interceptor_name": winner.name,
        "interceptor_class": interceptor_class(winner),
        "answer_text": answer_text,
        "rank": winner_rank,
        "dual_salvo": dual_salvo,
        "engagement_distance_km": _round6(distance_km),
        "platform_distance_km": _round6(platform_distance),
        "threat_id": threat.equip_id,
        "threat_name": threat.name,
        "threat_class": weapon_threat_class(threat),
    }
    return result


# ---------------------------------------------------------------------------
# L1：静态属性查询（按题目/推理步骤中明示的排序准则重算 + 并列检测）
# ---------------------------------------------------------------------------

def _is_blue_threat(world_eq: Equipment) -> bool:
    return world_eq.faction == "蓝方" and is_interceptable_threat(world_eq) and not interceptor_class(world_eq)


def _is_red_interceptor(world_eq: Equipment) -> bool:
    return world_eq.faction == "红方" and is_air_defense(world_eq)


def evaluate_l1(condition: Dict[str, Any], world: World) -> Dict[str, Any]:
    """L1 标准答案重算。condition 必含 query_type 及该查询的参数。

    正式排序准则 = 题目与 reasoning_steps 中明示的准则（v1 生成器代码中存在
    但未写入题面的次级排序键不视为问题语义）；在明示准则上并列即拒绝样本。
    """
    result = _result_base()

    def reject(reason: str, detail: str) -> Dict[str, Any]:
        result["rejection_reason"] = reason
        result["rejection_detail"] = detail
        return result

    try:
        query_type = str(condition["query_type"])
    except (KeyError, TypeError):
        return reject("invalid_condition", "缺少 query_type")

    pool = list(world.equipment.values())

    if query_type == "fastest_anti_ship_under_rcs":
        rcs_lt = float(condition["rcs_lt"])
        candidates = [
            eq for eq in pool
            if eq.faction == "蓝方" and is_anti_ship(eq) and is_missile(eq)
            and not is_air_defense(eq) and weapon_rcs(eq) < rcs_lt and weapon_speed(eq) > 0
        ]
        criterion = "speed_mach desc（题面明示准则）"
        if not candidates:
            return reject("no_legal_candidate", "过滤后无候选")
        ordered = sorted(candidates, key=lambda eq: (-weapon_speed(eq), eq.equip_id))
        top_speed = weapon_speed(ordered[0])
        tied = [eq for eq in ordered if weapon_speed(eq) == top_speed]
        evidence = [{"equip_id": eq.equip_id, "name": eq.name, "speed_mach": weapon_speed(eq),
                     "rcs": weapon_rcs(eq), "max_range_km": eq.max_range_km} for eq in ordered[:3]]
        if len(tied) > 1:
            result["tied_candidate_ids"] = sorted(eq.equip_id for eq in tied)
            return reject("ambiguous_best_candidate", f"speed_mach 并列 {top_speed}")
        result.update(_l1_unique_result(ordered[0], evidence, criterion))

    elif query_type == "longest_range_air_defense":
        speed_ge = float(condition["speed_ge"])
        candidates = [eq for eq in pool if _is_red_interceptor(eq) and weapon_speed(eq) >= speed_ge]
        criterion = "max_range_km desc, speed_mach desc（题面明示准则）"
        if not candidates:
            return reject("no_legal_candidate", "过滤后无候选")
        ordered = sorted(candidates, key=lambda eq: (-eq.max_range_km, -weapon_speed(eq), eq.equip_id))
        top_key = (ordered[0].max_range_km, weapon_speed(ordered[0]))
        tied = [eq for eq in ordered if (eq.max_range_km, weapon_speed(eq)) == top_key]
        evidence = [{"equip_id": eq.equip_id, "name": eq.name, "max_range_km": eq.max_range_km,
                     "speed_mach": weapon_speed(eq), "guidance": weapon_guidance(eq)} for eq in ordered[:3]]
        if len(tied) > 1:
            result["tied_candidate_ids"] = sorted(eq.equip_id for eq in tied)
            return reject("ambiguous_best_candidate", f"(max_range, speed) 并列 {top_key}")
        result.update(_l1_unique_result(ordered[0], evidence, criterion))

    elif query_type == "lowest_rcs_family":
        threat_class = str(condition["threat_class"])
        candidates = [eq for eq in pool if _is_blue_threat(eq) and weapon_threat_class(eq) == threat_class
                      and weapon_rcs(eq) > 0]
        criterion = "rcs asc, max_range_km desc, speed_mach desc（题面明示准则）"
        if not candidates:
            return reject("no_legal_candidate", "过滤后无候选")
        ordered = sorted(candidates, key=lambda eq: (weapon_rcs(eq), -eq.max_range_km, -weapon_speed(eq), eq.equip_id))
        top_key = (weapon_rcs(ordered[0]), ordered[0].max_range_km, weapon_speed(ordered[0]))
        tied = [eq for eq in ordered if (weapon_rcs(eq), eq.max_range_km, weapon_speed(eq)) == top_key]
        evidence = [{"equip_id": eq.equip_id, "name": eq.name, "rcs": weapon_rcs(eq),
                     "max_range_km": eq.max_range_km, "speed_mach": weapon_speed(eq)} for eq in ordered[:3]]
        if len(tied) > 1:
            result["tied_candidate_ids"] = sorted(eq.equip_id for eq in tied)
            return reject("ambiguous_best_candidate", f"(rcs, range, speed) 并列 {top_key}")
        result.update(_l1_unique_result(ordered[0], evidence, criterion))

    elif query_type == "lowest_rcs_missile":
        range_ge = float(condition["range_ge"])
        speed_ge = float(condition["speed_ge"])
        candidates = [eq for eq in pool if _is_blue_threat(eq) and eq.max_range_km >= range_ge
                      and weapon_speed(eq) >= speed_ge and weapon_rcs(eq) > 0]
        criterion = "rcs asc, max_range_km desc, speed_mach desc（题面明示准则）"
        if not candidates:
            return reject("no_legal_candidate", "过滤后无候选")
        ordered = sorted(candidates, key=lambda eq: (weapon_rcs(eq), -eq.max_range_km, -weapon_speed(eq), eq.equip_id))
        top_key = (weapon_rcs(ordered[0]), ordered[0].max_range_km, weapon_speed(ordered[0]))
        tied = [eq for eq in ordered if (weapon_rcs(eq), eq.max_range_km, weapon_speed(eq)) == top_key]
        evidence = [{"equip_id": eq.equip_id, "name": eq.name, "rcs": weapon_rcs(eq),
                     "max_range_km": eq.max_range_km, "speed_mach": weapon_speed(eq)} for eq in ordered[:3]]
        if len(tied) > 1:
            result["tied_candidate_ids"] = sorted(eq.equip_id for eq in tied)
            return reject("ambiguous_best_candidate", f"(rcs, range, speed) 并列 {top_key}")
        result.update(_l1_unique_result(ordered[0], evidence, criterion))

    elif query_type == "compare_top2":
        category = str(condition["category"])
        if category == "蓝方反舰/巡航来袭导弹":
            predicate = lambda eq: _is_blue_threat(eq) and weapon_threat_class(eq) in {"anti_ship_missile", "cruise_missile"}
        elif category == "红方防空/反导武器":
            predicate = _is_red_interceptor
        else:
            return reject("invalid_condition", f"未知 category: {category}")
        candidates = [eq for eq in pool if predicate(eq)]
        criterion = "speed_mach desc（题面明示准则，前两名）"
        if len(candidates) < 2:
            return reject("no_legal_candidate", "候选不足 2 个")
        ordered = sorted(candidates, key=lambda eq: (-weapon_speed(eq), eq.equip_id))
        speeds = [weapon_speed(eq) for eq in ordered]
        ambiguous = len(speeds) > 2 and speeds[1] == speeds[2]
        evidence = [{"equip_id": eq.equip_id, "name": eq.name, "speed_mach": weapon_speed(eq),
                     "guidance": weapon_guidance(eq)} for eq in ordered[:4]]
        if ambiguous:
            result["tied_candidate_ids"] = sorted([ordered[1].equip_id, ordered[2].equip_id])
            return reject("ambiguous_best_candidate", f"第2/3名 speed_mach 并列 {speeds[1]}")
        first, second = ordered[0], ordered[1]
        result["valid"] = True
        result["unique"] = True
        result["answer"] = {
            "first_id": first.equip_id, "first_name": first.name, "first_speed": weapon_speed(first),
            "second_id": second.equip_id, "second_name": second.name, "second_speed": weapon_speed(second),
            "first_guidance": weapon_guidance(first) or "未标注",
            "second_guidance": weapon_guidance(second) or "未标注",
        }
        result["ranking_evidence"] = evidence
        result["rejection_reason"] = None
        result["criterion"] = criterion

    elif query_type == "guidance_family":
        keyword = str(condition["guidance_contains"])
        candidates = [eq for eq in pool
                      if (_is_blue_threat(eq) or _is_red_interceptor(eq)) and keyword in (weapon_guidance(eq) or "")]
        criterion = "max_range_km desc, speed_mach desc（题面明示准则）"
        if not candidates:
            return reject("no_legal_candidate", "过滤后无候选")
        ordered = sorted(candidates, key=lambda eq: (-eq.max_range_km, -weapon_speed(eq), eq.equip_id))
        top_key = (ordered[0].max_range_km, weapon_speed(ordered[0]))
        tied = [eq for eq in ordered if (eq.max_range_km, weapon_speed(eq)) == top_key]
        evidence = [{"equip_id": eq.equip_id, "name": eq.name, "max_range_km": eq.max_range_km,
                     "speed_mach": weapon_speed(eq), "category": eq.category} for eq in ordered[:3]]
        if len(tied) > 1:
            result["tied_candidate_ids"] = sorted(eq.equip_id for eq in tied)
            return reject("ambiguous_best_candidate", f"(max_range, speed) 并列 {top_key}")
        result.update(_l1_unique_result(ordered[0], evidence, criterion))

    elif query_type == "ballistic_or_cruise_extreme":
        family = str(condition["family"])
        if family == "弹道":
            candidates = [eq for eq in pool if _is_blue_threat(eq)
                          and weapon_threat_class(eq) in {"ballistic_missile", "hypersonic_glide"}]
            criterion = "max_range_km desc（题面明示准则）"
            if not candidates:
                return reject("no_legal_candidate", "过滤后无候选")
            ordered = sorted(candidates, key=lambda eq: (-eq.max_range_km, eq.equip_id))
            top_value = ordered[0].max_range_km
            tied = [eq for eq in ordered if eq.max_range_km == top_value]
            evidence = [{"equip_id": eq.equip_id, "name": eq.name, "max_range_km": eq.max_range_km,
                         "speed_mach": weapon_speed(eq)} for eq in ordered[:3]]
        elif family == "巡航":
            candidates = [eq for eq in pool if _is_blue_threat(eq)
                          and weapon_threat_class(eq) in {"cruise_missile", "anti_ship_missile"}]
            criterion = "speed_mach desc（题面明示准则）"
            if not candidates:
                return reject("no_legal_candidate", "过滤后无候选")
            ordered = sorted(candidates, key=lambda eq: (-weapon_speed(eq), eq.equip_id))
            top_value = weapon_speed(ordered[0])
            tied = [eq for eq in ordered if weapon_speed(eq) == top_value]
            evidence = [{"equip_id": eq.equip_id, "name": eq.name, "speed_mach": weapon_speed(eq),
                         "max_range_km": eq.max_range_km} for eq in ordered[:3]]
        else:
            return reject("invalid_condition", f"未知 family: {family}")
        if len(tied) > 1:
            result["tied_candidate_ids"] = sorted(eq.equip_id for eq in tied)
            return reject("ambiguous_best_candidate", f"极值并列 {top_value}")
        result.update(_l1_unique_result(ordered[0], evidence, criterion))

    else:
        return reject("invalid_condition", f"未知 query_type: {query_type}")

    return result


def _l1_unique_result(eq: Equipment, evidence: List[Dict[str, Any]], criterion: str) -> Dict[str, Any]:
    return {
        "valid": True,
        "unique": True,
        "answer": {
            "answer_id": eq.equip_id,
            "answer_name": eq.name,
            "answer_entity": {
                "equip_id": eq.equip_id, "name": eq.name, "category": eq.category,
                "max_range_km": eq.max_range_km, "speed_mach": weapon_speed(eq),
                "rcs": weapon_rcs(eq), "guidance": weapon_guidance(eq) or "未标注",
            },
        },
        "ranking_evidence": evidence,
        "criterion": criterion,
    }


# ---------------------------------------------------------------------------
# L2：空间关系查询
# ---------------------------------------------------------------------------

def evaluate_l2(condition: Dict[str, Any], world: World, graph_mounts: Dict[str, List]) -> Dict[str, Any]:
    """L2 标准答案重算：位置/坐标/距离/挂载威胁全部从固定知识库重新计算。"""
    result = _result_base()

    def reject(reason: str, detail: str) -> Dict[str, Any]:
        result["rejection_reason"] = reason
        result["rejection_detail"] = detail
        return result

    try:
        blue_id = str(condition["blue_platform"]["id"])
        red_id = str(condition["red_platform"]["id"])
    except (KeyError, TypeError):
        return reject("invalid_condition", "缺少 blue_platform/red_platform")

    blue = world.platforms.get(blue_id)
    red = world.platforms.get(red_id)
    if blue is None or red is None:
        return reject("unknown_platform", f"blue={blue_id}, red={red_id}")
    if blue.faction != "蓝方":
        return reject("faction_mismatch", f"{blue_id} 不是蓝方平台")
    if red.faction != "红方":
        return reject("faction_mismatch", f"{red_id} 不是红方平台")

    # 部署唯一性检查（当前知识库无重复部署；如出现重复则拒绝）
    blue_deps = [d for d in world.deployments if d.platform_id == blue_id]
    red_deps = [d for d in world.deployments if d.platform_id == red_id]
    if len(blue_deps) == 0 or len(red_deps) == 0:
        return reject("missing_deployment", f"{blue_id}:{len(blue_deps)}处部署, {red_id}:{len(red_deps)}处部署")
    if len(blue_deps) > 1 or len(red_deps) > 1:
        return reject("ambiguous_deployment", f"{blue_id}:{len(blue_deps)}处部署, {red_id}:{len(red_deps)}处部署")

    blue_loc = world.get_location_of_platform(blue_id)
    red_loc = world.get_location_of_platform(red_id)
    if blue_loc is None or red_loc is None:
        return reject("missing_deployment", "部署位置缺失")

    distance_km = haversine_km(blue_loc.latitude, blue_loc.longitude, red_loc.latitude, red_loc.longitude)
    blue_threats = sorted(
        [eq for eq in _mounted_equipment(world, graph_mounts, blue_id)
         if is_interceptable_threat(eq) and not interceptor_class(eq)],
        key=lambda eq: eq.equip_id,
    )
    if not blue_threats:
        return reject("no_legal_candidate", f"{blue_id} 无可拦截来袭目标")

    result["valid"] = True
    result["unique"] = True
    result["answer"] = {
        "blue_location": {"id": blue_loc.id, "name": blue_loc.name,
                          "lat": blue_loc.latitude, "lon": blue_loc.longitude},
        "red_location": {"id": red_loc.id, "name": red_loc.name,
                         "lat": red_loc.latitude, "lon": red_loc.longitude},
        "distance_km": round(distance_km, 1),
        "blue_mounted_threats": [{"id": eq.equip_id, "name": eq.name,
                                  "threat_class": weapon_threat_class(eq)} for eq in blue_threats],
    }
    result["ranking_evidence"] = []
    return result


# ---------------------------------------------------------------------------
# L3：目标识别
# ---------------------------------------------------------------------------

def _l3_feature(eq: Equipment) -> str:
    return weapon_trajectory(eq) or weapon_penetration(eq) or "高速突防"


def evaluate_l3(condition: Dict[str, Any], world: World, graph_mounts: Dict[str, List]) -> Dict[str, Any]:
    """L3 标准答案重算。

    观测精度规定：观测速度按 1 位小数给出（与题面「约 X.X 马赫」一致），匹配判定为
    round(候选速度, 1) == 观测值；飞行特征按字符串精确匹配（trajectory 优先，
    其次 penetration，均缺省时为「高速突防」）。
    在平台全部挂载候选中比较所有满足观测条件的候选：恰有 1 个匹配 → 唯一答案；
    0 个 → 无效；多于 1 个 → 多解拒绝。
    """
    result = _result_base()

    def reject(reason: str, detail: str) -> Dict[str, Any]:
        result["rejection_reason"] = reason
        result["rejection_detail"] = detail
        return result

    try:
        platform_id = str(condition["launch_platform"]["id"])
        observed_speed = float(condition["observed_speed_mach"])
        flight_feature = str(condition["flight_feature"])
    except (KeyError, TypeError, ValueError) as error:
        return reject("invalid_condition", f"缺少或非法字段: {error}")

    platform = world.platforms.get(platform_id)
    if platform is None:
        return reject("unknown_platform", platform_id)
    if platform.faction != "蓝方":
        return reject("faction_mismatch", f"{platform_id} 不是蓝方平台")

    candidates = sorted(
        [eq for eq in _mounted_equipment(world, graph_mounts, platform_id)
         if is_interceptable_threat(eq) and not interceptor_class(eq)],
        key=lambda eq: eq.equip_id,
    )
    if not candidates:
        return reject("no_legal_candidate", f"{platform_id} 无进攻性挂载")

    matches = [eq for eq in candidates
               if round(weapon_speed(eq), 1) == round(observed_speed, 1) and _l3_feature(eq) == flight_feature]
    result["eligible_candidates"] = [
        {"equip_id": eq.equip_id, "name": eq.name,
         "speed_mach_rounded": round(weapon_speed(eq), 1), "flight_feature": _l3_feature(eq)}
        for eq in candidates
    ]
    result["ranking_evidence"] = [
        {"equip_id": eq.equip_id, "name": eq.name, "matched": True} for eq in matches
    ]
    if not matches:
        return reject("no_matching_target", f"{platform_id} 无满足观测 ({observed_speed:.1f}, {flight_feature}) 的候选")
    if len(matches) > 1:
        result["tied_candidate_ids"] = sorted(eq.equip_id for eq in matches)
        return reject("ambiguous_observation",
                      f"观测 ({observed_speed:.1f}, {flight_feature}) 对应多解: " + ", ".join(result["tied_candidate_ids"]))
    target = matches[0]
    result["valid"] = True
    result["unique"] = True
    result["answer"] = {
        "target_weapon_id": target.equip_id,
        "target_weapon_name": target.name,
        "target_category": target.category,
        "target_guidance": weapon_guidance(target) or "未标注",
        "observed_speed_mach": round(observed_speed, 1),
        "flight_feature": flight_feature,
    }
    return result


# ---------------------------------------------------------------------------
# 统一入口
# ---------------------------------------------------------------------------

def evaluate_scenario(
    condition: Dict[str, Any],
    world: World,
    graph_mounts: Dict[str, List],
    rules: Optional[Dict[str, Any]] = None,
    level: Optional[str] = None,
) -> Dict[str, Any]:
    """统一标准答案计算接口：按 condition 中的 level 分发到 L1~L4 评估器。

    rules 参数保留用于未来注入自定义规则版本；当前固定为 RULES_V2（v2.0）。
    """
    level = level or str(condition.get("level", "")).upper()
    if level == "L1":
        result = evaluate_l1(condition, world)
    elif level == "L2":
        result = evaluate_l2(condition, world, graph_mounts)
    elif level == "L3":
        result = evaluate_l3(condition, world, graph_mounts)
    elif level == "L4":
        result = evaluate_l4(condition, world, graph_mounts)
    else:
        result = _result_base()
        result["rejection_reason"] = "invalid_condition"
        result["rejection_detail"] = f"未知 level: {level}"
    result["rule_version"] = RULE_VERSION
    result["rule_hash"] = rule_hash()
    return result


# ---------------------------------------------------------------------------
# L4 场景枚举（生成与分析共用，保证口径一致）
# ---------------------------------------------------------------------------

_DISTANCE_GRID: Dict[str, Sequence[float]] = {
    "guided_bomb": (1.5, 3.5, 4.5, 8.0),
    "uav": (1.5, 3.5, 4.5, 8.0),
    "loitering_munition": (1.5, 3.5, 4.5, 8.0),
    "rocket_artillery": (1.5, 3.5, 4.5, 8.0),
    "mortar_round": (1.5, 3.5, 4.5, 8.0),
    "air_to_surface_missile": (3.5, 4.5, 8.0, 15.0, 30.0),
    "anti_radiation_missile": (3.5, 4.5, 8.0, 15.0, 30.0),
    "anti_ship_missile": (3.5, 4.5, 8.0, 15.0, 30.0),
    "cruise_missile": (8.0, 15.0, 30.0, 80.0),
    "manned_aircraft": (8.0, 15.0, 30.0, 80.0),
    "ballistic_missile": (30.0, 80.0, 150.0, 300.0),
    "hypersonic_glide": (30.0, 80.0, 150.0, 300.0),
}


def engagement_distance_options(threat: Equipment, platform_distance_km: float) -> List[float]:
    """离散交战距离网格（继承 v1 生成器的场景空间定义，与规则无关）。"""
    threat_class = weapon_threat_class(threat)
    options = _DISTANCE_GRID.get(threat_class, (4.5, 8.0, 15.0, 30.0))
    ceiling = max(1.0, round(platform_distance_km, 1))
    clipped = [min(option, ceiling) for option in options]
    return sorted({round(d, 1) for d in clipped if d >= 1.0})


def iter_l4_scenarios(
    world: World,
    graph_mounts: Dict[str, List],
    legality: str = "v2",
) -> Iterator[Dict[str, Any]]:
    """枚举全部合法 L4 离散场景（attacker, defender, threat, distance 全组合）。

    legality:
      - "v2": 至少存在一个 v2 合法拦截资源（与 evaluate_l4 一致）
      - "v1": 至少存在一个 v1 合法拦截资源（can_intercept_target）
      - "any": 两者任一
    """
    from generate_planrag_mdqa import can_intercept_target

    attackers = sorted(
        [p for p in world.platforms.values()
         if p.faction == "蓝方" and any(
             is_interceptable_threat(eq) and not interceptor_class(eq)
             for eq in _mounted_equipment(world, graph_mounts, p.platform_id))],
        key=lambda p: p.platform_id,
    )
    defenders = sorted(
        [p for p in world.platforms.values()
         if p.faction == "红方" and any(is_air_defense(eq)
                                       for eq in _mounted_equipment(world, graph_mounts, p.platform_id))],
        key=lambda p: p.platform_id,
    )
    for attacker in attackers:
        threats = sorted(
            [eq for eq in _mounted_equipment(world, graph_mounts, attacker.platform_id)
             if is_interceptable_threat(eq) and not interceptor_class(eq)],
            key=lambda eq: eq.equip_id,
        )
        for defender in defenders:
            platform_distance = world.get_distance_between_platforms(attacker.platform_id, defender.platform_id)
            if platform_distance is None:
                continue
            for threat in threats:
                for distance in engagement_distance_options(threat, platform_distance):
                    mounted_defense = _mounted_equipment(world, graph_mounts, defender.platform_id)
                    v2_legal = any(is_legal_interceptor_v2(eq, threat, distance) for eq in mounted_defense)
                    v1_legal = any(can_intercept_target(eq, threat, distance) for eq in mounted_defense)
                    keep = {"v2": v2_legal, "v1": v1_legal, "any": v2_legal or v1_legal}[legality]
                    if not keep:
                        continue
                    yield {
                        "attacker_id": attacker.platform_id,
                        "defender_id": defender.platform_id,
                        "threat_id": threat.equip_id,
                        "platform_distance_km": round(platform_distance, 1),
                        "engagement_distance_km": distance,
                    }
