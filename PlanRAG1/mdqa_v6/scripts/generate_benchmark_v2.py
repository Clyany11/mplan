# -*- coding: utf-8 -*-
"""DOMINO-Benchmark-v2.0 四级问答数据生成器。

与 Legacy-v1（generate_four_level_qa.py）的关系：
- 完全独立的新脚本，不修改、不覆盖任何 v1 代码与数据；
- 全部标准答案由 benchmark_v2 统一计算接口（evaluate_scenario）得到；
- 生成即验证：每条样本落盘前用同一接口重算并核对；
- 全流程确定性（固定 seed + 字典序排序），不使用 LLM、不使用随机选答案、
  不依赖历史生成计数器；
- 完全并列（ambiguous）的条件在枚举阶段即被拒绝并计入拒绝统计。

输出目录：PlanRAG1/mdqa_v6/output/benchmark_v2/
用法（在 scripts 目录下）：
    python generate_benchmark_v2.py --per-level 200 --seed 42
    python generate_benchmark_v2.py --per-level 200 --splits all   # train/valid/test 按条件组隔离切分
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Tuple

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))
REPO_DIR = SCRIPTS_DIR.parents[2]

from generate_planrag_mdqa import (  # noqa: E402
    World,
    haversine_km,
    interceptor_class,
    is_air_defense,
    is_interceptable_threat,
    weapon_guidance,
    weapon_threat_class,
)
from generate_four_level_qa import parse_cypher_mounts  # noqa: E402

from benchmark_v2 import (  # noqa: E402
    BENCHMARK_VERSION,
    RULE_VERSION,
    evaluate_l1,
    evaluate_l2,
    evaluate_l3,
    evaluate_l4,
    iter_l4_scenarios,
    priority_chain,
    rule_hash,
)
from benchmark_v2.evaluator import _l3_feature, _mounted_equipment  # noqa: E402

SQL_PATH = REPO_DIR / "PlanRAG1/mdqa_v6/output/mysql_data_v1.sql"
CYPHER_PATH = REPO_DIR / "PlanRAG1/mdqa_v6/output/1.cypher"
OUT_DIR = SCRIPTS_DIR.parents[0] / "output" / "benchmark_v2"

L1_FAMILIES = [
    "air_to_surface_missile", "anti_radiation_missile", "anti_ship_missile",
    "ballistic_missile", "hypersonic_glide", "cruise_missile",
    "guided_bomb", "loitering_munition", "uav",
]
L1_RCS_THRESHOLDS = [round(0.05 + 0.02 * i, 2) for i in range(23)]  # 0.05~0.49
L1_SPEED_FLOORS = [round(1.0 + 0.25 * i, 2) for i in range(21)]         # 1.0~6.0 步长 0.25
L1_RANGE_FLOORS = [20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120, 130, 140,
                   150, 160, 180, 200, 220, 250, 280, 300, 350, 400, 450,
                   500, 600, 700, 800, 1000]
L1_MISSILE_SPEED_FLOORS = [round(0.25 + 0.25 * i, 2) for i in range(16)]  # 0.25~4.0 步长 0.25
L1_GUIDANCE_KEYWORDS = ["惯性", "GPS", "激光", "电视", "红外", "雷达", "地形匹配", "数据链"]


def _fmt(value: float) -> str:
    return f"{value:g}"


def kb_fingerprint(sql_path: Path, cypher_path: Path) -> Tuple[str, str]:
    sql_sha = hashlib.sha256(sql_path.read_bytes()).hexdigest()
    cy_sha = hashlib.sha256(cypher_path.read_bytes()).hexdigest()
    kb_hash = hashlib.sha256(f"{sql_sha}:{cy_sha}".encode("utf-8")).hexdigest()
    kb_version = f"mysql_data_v1.sql@{sql_sha[:12]}+1.cypher@{cy_sha[:12]}"
    return kb_version, kb_hash


def condition_key(condition: Dict[str, Any]) -> str:
    payload = json.dumps(condition, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.md5(payload.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# L1 样本枚举（条件 → 唯一答案）
# ---------------------------------------------------------------------------

def _l1_conditions() -> List[Dict[str, Any]]:
    conds: List[Dict[str, Any]] = []
    for rcs in L1_RCS_THRESHOLDS:
        conds.append({"level": "L1", "query_type": "fastest_anti_ship_under_rcs", "rcs_lt": rcs})
    for speed in L1_SPEED_FLOORS:
        conds.append({"level": "L1", "query_type": "longest_range_air_defense", "speed_ge": speed})
    for tc in L1_FAMILIES:
        conds.append({"level": "L1", "query_type": "lowest_rcs_family", "threat_class": tc})
    for rng in L1_RANGE_FLOORS:
        for spd in L1_MISSILE_SPEED_FLOORS:
            conds.append({"level": "L1", "query_type": "lowest_rcs_missile",
                         "range_ge": rng, "speed_ge": spd})
    for cat in ("蓝方反舰/巡航来袭导弹", "红方防空/反导武器"):
        conds.append({"level": "L1", "query_type": "compare_top2", "category": cat})
    for kw in L1_GUIDANCE_KEYWORDS:
        conds.append({"level": "L1", "query_type": "guidance_family", "guidance_contains": kw})
    for fam in ("弹道", "巡航"):
        conds.append({"level": "L1", "query_type": "ballistic_or_cruise_extreme", "family": fam})
    return conds


def build_l1_sample(world: World, cond: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    qt = cond["query_type"]
    if qt == "compare_top2":
        a = result["answer"]
        question = f"在{cond['category']}中，速度排名前两位的分别是什么？并比较两者的制导方式。"
        answer = (f"速度前两名为：「{a['first_name']}」（{_fmt(a['first_speed'])} 马赫，"
                  f"制导「{a['first_guidance']}」）与「{a['second_name']}」"
                  f"（{_fmt(a['second_speed'])} 马赫，制导「{a['second_guidance']}」）。")
        answer_ids = [a["first_id"], a["second_id"]]
        source_ids = {"equipment": answer_ids, "rules": []}
        reasoning = [
            f"查询类型：compare_top2，范围：{cond['category']}",
            f"排序准则：{result['criterion']}",
            "唯一性校验：第 1/2 名与第 2/3 名速度均严格有序，通过（并列场景已被拒绝）。",
        ]
        return {
            "level": "L1",
            "question": question,
            "condition": cond,
            "answer": answer,
            "answer_entity_ids": answer_ids,
            "source_ids": source_ids,
            "reasoning_steps": reasoning,
            "scenario": "静态属性查询（DOMINO-Benchmark-v2.0）",
            "tactical_rules": [],
            "metadata": {
                "gold": {"first_id": a["first_id"], "first_name": a["first_name"],
                         "second_id": a["second_id"], "second_name": a["second_name"]},
                "ranking_evidence": result["ranking_evidence"],
                "criterion": result["criterion"],
            },
        }

    name = result["answer"]["answer_name"]
    entity = result["answer"]["answer_entity"]

    if qt == "fastest_anti_ship_under_rcs":
        question = (f"在蓝方可来袭的反舰导弹中，找出雷达截面小于 {_fmt(cond['rcs_lt'])} ㎡ "
                    "且速度最快的具体型号。")
        answer = (f"速度最快的型号为「{name}」，速度 {_fmt(entity['speed_mach'])} 马赫，"
                  f"雷达截面 {_fmt(entity['rcs'])} ㎡。")
        answer_ids = [entity["equip_id"]]
    elif qt == "longest_range_air_defense":
        question = (f"在红方现役防空反导装备中，找出速度不低于 {_fmt(cond['speed_ge'])} 马赫"
                    "且射程最远的装备型号。")
        answer = (f"射程最远的型号为「{name}」，射程 {_fmt(entity['max_range_km'])} 公里，"
                  f"速度 {_fmt(entity['speed_mach'])} 马赫，制导方式为「{entity['guidance']}」。")
        answer_ids = [entity["equip_id"]]
    elif qt == "lowest_rcs_family":
        question = (f"在蓝方可来袭的「{cond['threat_class']}」目标中，找出雷达截面最小"
                    "的具体型号（并列时依次比较射程、速度）。")
        answer = (f"雷达截面最小的型号为「{name}」，RCS {_fmt(entity['rcs'])} ㎡，"
                  f"射程 {_fmt(entity['max_range_km'])} 公里，速度 {_fmt(entity['speed_mach'])} 马赫。")
        answer_ids = [entity["equip_id"]]
    elif qt == "lowest_rcs_missile":
        question = (f"在蓝方可来袭的导弹类目标中，找出射程不低于 {_fmt(cond['range_ge'])} 公里、"
                    f"速度不低于 {_fmt(cond['speed_ge'])} 马赫且雷达截面最小的型号"
                    "（并列时依次比较射程、速度）。")
        answer = (f"雷达截面最小的型号为「{name}」，RCS {_fmt(entity['rcs'])} ㎡，"
                  f"射程 {_fmt(entity['max_range_km'])} 公里，速度 {_fmt(entity['speed_mach'])} 马赫。")
        answer_ids = [entity["equip_id"]]
    elif qt == "guidance_family":
        question = (f"在双方现役武器中，找出制导方式包含「{cond['guidance_contains']}」"
                    "且射程最远的型号（并列时比较速度）。")
        answer = (f"符合条件的射程冠军为「{name}」，射程 {_fmt(entity['max_range_km'])} 公里，"
                  f"速度 {_fmt(entity['speed_mach'])} 马赫。")
        answer_ids = [entity["equip_id"]]
    elif qt == "ballistic_or_cruise_extreme":
        if cond["family"] == "弹道":
            question = "在蓝方可来袭的弹道导弹与高超音速目标中，找出射程最远的型号。"
            answer = f"射程最远的型号为「{name}」，射程 {_fmt(entity['max_range_km'])} 公里。"
        else:
            question = "在蓝方可来袭的巡航导弹与反舰导弹中，找出速度最快的型号。"
            answer = f"速度最快的型号为「{name}」，速度 {_fmt(entity['speed_mach'])} 马赫。"
        answer_ids = [entity["equip_id"]]
    else:  # pragma: no cover
        raise ValueError(qt)

    source_ids = {"equipment": sorted({eid for eid in answer_ids if eid}), "rules": []}
    reasoning = [
        f"查询类型：{cond['query_type']}，过滤参数：{json.dumps({k: v for k, v in cond.items() if k != 'level'}, ensure_ascii=False)}",
        f"排序准则：{result['criterion']}",
        "唯一性校验：第一名排序键严格优于第二名，通过（并列场景已被拒绝）。",
    ]
    return {
        "level": "L1",
        "question": question,
        "condition": cond,
        "answer": answer,
        "answer_entity_ids": answer_ids,
        "source_ids": source_ids,
        "reasoning_steps": reasoning,
        "scenario": "静态属性查询（DOMINO-Benchmark-v2.0）",
        "tactical_rules": [],
        "metadata": {
            "gold": result["answer"],
            "ranking_evidence": result["ranking_evidence"],
            "criterion": result["criterion"],
        },
    }


# ---------------------------------------------------------------------------
# L2 样本
# ---------------------------------------------------------------------------

def build_l2_sample(world: World, graph_mounts: Dict[str, List], cond: Dict[str, Any],
                    result: Dict[str, Any]) -> Dict[str, Any]:
    blue = world.platforms[cond["blue_platform"]["id"]]
    red = world.platforms[cond["red_platform"]["id"]]
    a = result["answer"]
    threat_names = "、".join(t["name"] for t in a["blue_mounted_threats"])
    question = (f"红方平台「{red.name}」与蓝方平台「{blue.name}」当前分别部署在什么位置？"
                "两地相距多远？并指出该蓝方平台可发起的主要来袭目标。")
    answer = (f"「{blue.name}」位于「{a['blue_location']['name']}」"
              f"（{_fmt(a['blue_location']['lat'])}°, {_fmt(a['blue_location']['lon'])}°），"
              f"「{red.name}」位于「{a['red_location']['name']}」"
              f"（{_fmt(a['red_location']['lat'])}°, {_fmt(a['red_location']['lon'])}°），"
              f"两地直线距离约 {_fmt(a['distance_km'])} 公里。"
              f"「{blue.name}」可发起的主要来袭目标包括：{threat_names}。")
    source_ids = {
        "platforms": [blue.platform_id, red.platform_id],
        "equipment": [t["id"] for t in a["blue_mounted_threats"]],
        "rules": [],
    }
    reasoning = [
        "查询红蓝平台部署位置（Deployment 关系）。",
        f"Haversine 计算两地球面距离：{_fmt(a['distance_km'])} 公里（保留 1 位小数）。",
        f"经 MOUNTS 挂载关系枚举「{blue.name}」的全部可拦截来袭目标（按 equip_id 排序）。",
        "唯一性校验：部署唯一、位置唯一、距离计算确定，通过。",
    ]
    return {
        "level": "L2",
        "question": question,
        "condition": cond,
        "answer": answer,
        "answer_entity_ids": [],
        "source_ids": source_ids,
        "reasoning_steps": reasoning,
        "scenario": "空间关系查询（DOMINO-Benchmark-v2.0）",
        "tactical_rules": [],
        "metadata": {"gold": a},
    }


# ---------------------------------------------------------------------------
# L3 样本
# ---------------------------------------------------------------------------
# 说明：知识库仅有 ~50 个「平台×挂载武器」可区分组合，L3 唯一观测空间存在硬上限。
# 为达到目标样本量，每个唯一观测组合用全部问法模板各生成 1 条（条件与答案完全一致，
# 仅问题表述不同）。同一 condition 的多条样本在切分时整组进入同一集合，不会跨集泄漏。

_L3_QUESTION_TEMPLATES = [
    "我方观测到一个自「{platform}」方向来袭的空中目标：速度约 {speed} 马赫，具备「{feature}」飞行特征。请从该平台挂载的武器中识别该目标最可能是什么。",
    "雷达跟踪显示，一空中目标正自「{platform}」方向逼近，测得速度约 {speed} 马赫，飞行特征为「{feature}」。请判断该目标最可能的武器型号。",
    "「{platform}」方向出现来袭目标，观测速度约 {speed} 马赫、飞行特征「{feature}」。请结合该平台挂载情况识别目标型号。",
    "预警系统探测到自「{platform}」方向袭来的空中目标（速度约 {speed} 马赫，飞行特征「{feature}」），该目标最可能的型号是什么？",
    "一空中目标自「{platform}」方向向我逼近，速度约 {speed} 马赫，呈现出「{feature}」的飞行特征，请识别其最可能的武器型号。",
    "观测哨报：目标自「{platform}」方向来袭，速度约 {speed} 马赫，飞行特征为「{feature}」。请从该平台挂载武器中判定目标型号。",
]


def build_l3_sample(world: World, cond: Dict[str, Any], result: Dict[str, Any],
                    template_index: int) -> Dict[str, Any]:
    platform = world.platforms[cond["launch_platform"]["id"]]
    a = result["answer"]
    question = _L3_QUESTION_TEMPLATES[template_index].format(
        platform=platform.name, speed=_fmt(a["observed_speed_mach"]), feature=a["flight_feature"])
    answer = (f"该目标最可能是「{a['target_weapon_name']}」（{a['target_category']}），"
              f"制导方式为「{a['target_guidance']}」。")
    source_ids = {"platforms": [platform.platform_id], "equipment": [a["target_weapon_id"]], "rules": []}
    reasoning = [
        f"枚举「{platform.name}」挂载的全部可拦截来袭目标（MOUNTS 关系）。",
        f"观测匹配：速度按 1 位小数匹配（观测 {_fmt(a['observed_speed_mach'])} 马赫）、"
        f"飞行特征精确匹配「{a['flight_feature']}」。",
        f"唯一性校验：观测条件唯一对应「{a['target_weapon_name']}」，多解场景已被拒绝。",
    ]
    return {
        "level": "L3",
        "question": question,
        "condition": cond,
        "answer": answer,
        "answer_entity_ids": [a["target_weapon_id"]],
        "source_ids": source_ids,
        "reasoning_steps": reasoning,
        "scenario": "目标识别（DOMINO-Benchmark-v2.0）",
        "tactical_rules": [],
        "metadata": {"gold": a, "eligible_candidates": result["eligible_candidates"],
                     "template_index": template_index},
    }


# ---------------------------------------------------------------------------
# L4 样本
# ---------------------------------------------------------------------------

_L4_QUESTION_TEMPLATES = [
    "红方平台「{defender}」遭蓝方平台「{attacker}」发射的「{threat}」来袭，交战距离约 {d} 公里。"
    "红方应优先采取哪一层拦截，并调用什么拦截武器？",
    "「{threat}」已自「{attacker}」向「{defender}」逼近，当前交战距离约 {d} 公里。"
    "请判断最优先的拦截层与应调用的拦截武器。",
    "判断：「{defender}」拦截「{attacker}」发射的「{threat}」（距离约 {d} 公里）时，"
    "最优先的拦截层与拦截资源分别是什么？",
    "「{defender}」需对「{attacker}」的「{threat}」实施拦截（交战距离约 {d} 公里），"
    "请给出优先拦截层与具体拦截武器。",
]


def build_l4_sample(world: World, graph_mounts: Dict[str, List], scenario: Dict[str, Any],
                    result: Dict[str, Any], template_index: int) -> Dict[str, Any]:
    attacker = world.platforms[scenario["attacker_id"]]
    defender = world.platforms[scenario["defender_id"]]
    threat = world.equipment[scenario["threat_id"]]
    distance = scenario["engagement_distance_km"]
    a = result["answer"]
    loc_a = world.get_location_of_platform(attacker.platform_id)
    loc_d = world.get_location_of_platform(defender.platform_id)
    threat_class = weapon_threat_class(threat)
    chains = priority_chain(threat_class, distance)
    chain_rule = {
        "ballistic_missile": "R5/R9", "hypersonic_glide": "R5/R10",
        "cruise_missile": "R11", "anti_radiation_missile": "R11", "manned_aircraft": "R11",
        "anti_ship_missile": "R12", "air_to_surface_missile": "R12",
        "guided_bomb": "R14", "uav": "R13", "loitering_munition": "R13",
        "rocket_artillery": "R8/R14", "mortar_round": "R8/R14",
    }.get(threat_class, "R6")

    question = _L4_QUESTION_TEMPLATES[template_index].format(
        defender=defender.name, attacker=attacker.name, threat=threat.name,
        d=_fmt(distance),
    )
    cond = {
        "level": "L4",
        "attacker_platform": {"id": attacker.platform_id, "name": attacker.name},
        "defender_platform": {"id": defender.platform_id, "name": defender.name},
        "attacker_location": loc_a.name if loc_a else "",
        "defender_location": loc_d.name if loc_d else "",
        "main_threat_equipment": {"name": threat.name, "threat_class": threat_class},
        "engagement_distance_km": distance,
    }
    answer = a["answer_text"]
    source_ids = {
        "platforms": [attacker.platform_id, defender.platform_id],
        "equipment": [threat.equip_id, a["interceptor_id"]],
        "rules": [chain_rule, "R15"] + (["R16"] if a["dual_salvo"] else []),
    }
    chain_text = " > ".join("[".join(tier) + "]" for tier in chains) if chains else "（无优先链，全部兜底）"
    reasoning = [
        f"威胁判定：「{threat.name}」threat_class={threat_class}，交战距离 {distance} km（Rule 1/2）。",
        f"合法性过滤：「{defender.name}」挂载、preferred_targets 含 {threat_class}、射程覆盖 {distance} km"
        "（Rule 3/4），合法候选 " + str(len(result["eligible_candidates"])) + " 个。",
        f"优先层级链（{chain_rule}）：{chain_text}。",
        "Rule 15 严格字典序排序：类别匹配层级 → 目标适配 → 射程贴合度 → 速度优势。",
        f"唯一第一名：「{a['interceptor_name']}」（{a['interceptor_class']}），"
        f"rank={json.dumps(a['rank'], ensure_ascii=False)}。",
    ]
    if a["dual_salvo"]:
        reasoning.append("Rule 16（建议）：目标 RCS 低且高速，建议双发齐射。")
    scenario_text = (f"「{attacker.name}」自「{loc_a.name if loc_a else '未知'}」向「{defender.name}」"
                     f"（「{loc_d.name if loc_d else '未知'}」）发射「{threat.name}」，"
                     f"平台间距约 {_fmt(a['platform_distance_km'])} 公里，交战距离约 {_fmt(distance)} 公里。")
    return {
        "level": "L4",
        "question": question,
        "condition": cond,
        "answer": answer,
        "answer_entity_ids": [a["interceptor_id"]],
        "source_ids": source_ids,
        "reasoning_steps": reasoning,
        "scenario": scenario_text,
        "tactical_rules": source_ids["rules"],
        "metadata": {
            "gold": a,
            "eligible_candidates": result["eligible_candidates"],
            "ranking_evidence": result["ranking_evidence"],
        },
    }


# ---------------------------------------------------------------------------
# 枚举各层级唯一样本池
# ---------------------------------------------------------------------------

def enumerate_unique_pools(world: World, graph_mounts: Dict[str, List]) -> Tuple[Dict[str, List[Dict]], Counter]:
    rejections: Counter = Counter()

    # L1
    l1_pool: List[Dict[str, Any]] = []
    for cond in _l1_conditions():
        r = evaluate_l1(cond, world)
        if r["valid"] and r["unique"]:
            l1_pool.append(build_l1_sample(world, cond, r))
        else:
            rejections[f"L1:{r['rejection_reason']}"] += 1

    # L2
    l2_pool: List[Dict[str, Any]] = []
    blue_ids = sorted(p.platform_id for p in world.platforms.values() if p.faction == "蓝方")
    red_ids = sorted(p.platform_id for p in world.platforms.values() if p.faction == "红方")
    for bid in blue_ids:
        for rid in red_ids:
            cond = {"level": "L2", "blue_platform": {"id": bid, "name": world.platforms[bid].name},
                    "red_platform": {"id": rid, "name": world.platforms[rid].name}}
            r = evaluate_l2(cond, world, graph_mounts)
            if r["valid"] and r["unique"]:
                l2_pool.append(build_l2_sample(world, graph_mounts, cond, r))
            else:
                rejections[f"L2:{r['rejection_reason']}"] += 1

    # L3：每个蓝方平台的每个「唯一观测组合」× 全部问法模板
    l3_pool: List[Dict[str, Any]] = []
    for pid in blue_ids:
        platform = world.platforms[pid]
        combos: Dict[Tuple[float, str], Dict[str, Any]] = {}
        for eq in _mounted_equipment(world, graph_mounts, pid):
            if not is_interceptable_threat(eq) or interceptor_class(eq):
                continue
            speed = round(eq.core_specs.get("speed_mach", 0.0), 1)
            feature = _l3_feature(eq)
            combos.setdefault((speed, feature), {"count": 0, "eq": eq})
            combos[(speed, feature)]["count"] += 1
        for (speed, feature), info in sorted(combos.items()):
            cond = {"level": "L3", "launch_platform": {"id": pid, "name": platform.name},
                    "observed_speed_mach": speed, "flight_feature": feature}
            r = evaluate_l3(cond, world, graph_mounts)
            if r["valid"] and r["unique"]:
                for t_idx in range(len(_L3_QUESTION_TEMPLATES)):
                    l3_pool.append(build_l3_sample(world, cond, r, t_idx))
            else:
                rejections[f"L3:{r['rejection_reason']}"] += 1

    # L4：全部合法离散场景中 v2 唯一答案的场景
    l4_pool: List[Dict[str, Any]] = []
    for index, s in enumerate(iter_l4_scenarios(world, graph_mounts, legality="v2")):
        threat = world.equipment[s["threat_id"]]
        cond = {
            "level": "L4",
            "attacker_platform": {"id": s["attacker_id"]},
            "defender_platform": {"id": s["defender_id"]},
            "main_threat_equipment": {"name": threat.name,
                                      "threat_class": weapon_threat_class(threat)},
            "engagement_distance_km": s["engagement_distance_km"],
        }
        r = evaluate_l4(cond, world, graph_mounts)
        if r["valid"] and r["unique"]:
            l4_pool.append(build_l4_sample(world, graph_mounts, s, r, index % len(_L4_QUESTION_TEMPLATES)))
        else:
            rejections[f"L4:{r['rejection_reason']}"] += 1

    pools = {"L1": l1_pool, "L2": l2_pool, "L3": l3_pool, "L4": l4_pool}
    return pools, rejections


# ---------------------------------------------------------------------------
# 切分与落盘
# ---------------------------------------------------------------------------

def assign_split(sample: Dict[str, Any], mode: str) -> str:
    if mode == "test":
        return "test"
    # all：按条件组哈希隔离切分（同条件整组进入同一集合，避免跨集泄漏）
    digest = int(condition_key(sample["condition"])[:8], 16) % 100
    if digest < 70:
        return "train"
    if digest < 80:
        return "valid"
    return "test"


def finalize_samples(samples: List[Dict[str, Any]], kb_version: str, kb_hash: str,
                     mode: str) -> List[Dict[str, Any]]:
    items = []
    for qnum, sample in enumerate(samples, start=1):
        item = {
            "benchmark_version": BENCHMARK_VERSION,
            "kb_version": kb_version,
            "kb_hash": kb_hash,
            "rule_version": RULE_VERSION,
            "rule_hash": rule_hash(),
            "question_num": qnum,
            "split": assign_split(sample, mode),
            **sample,
        }
        item["validation"] = {"valid": True, "unique": True, "rule_consistent": True}
        items.append(item)
    return items


def main() -> None:
    parser = argparse.ArgumentParser(description="DOMINO-Benchmark-v2.0 数据生成")
    parser.add_argument("--per-level", type=int, default=200)
    parser.add_argument("--levels", default="L1,L2,L3,L4")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out-dir", default=str(OUT_DIR))
    parser.add_argument("--splits", choices=["test", "all"], default="test",
                        help="test=冻结测试集；all=train/valid/test 按条件组隔离切分")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    world = World(SQL_PATH, CYPHER_PATH)
    graph_mounts = parse_cypher_mounts(CYPHER_PATH)
    kb_version, kb_hash = kb_fingerprint(SQL_PATH, CYPHER_PATH)

    pools, rejections = enumerate_unique_pools(world, graph_mounts)
    levels = [lv.strip() for lv in args.levels.split(",") if lv.strip()]
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = {"benchmark_version": BENCHMARK_VERSION, "kb_version": kb_version, "kb_hash": kb_hash,
               "rule_version": RULE_VERSION, "rule_hash": rule_hash(), "seed": args.seed,
               "splits_mode": args.splits, "levels": {}, "rejections": dict(sorted(rejections.items()))}
    combined: List[Dict[str, Any]] = []

    for level in levels:
        pool = pools[level]
        pool_sorted = sorted(pool, key=lambda s: condition_key(s["condition"]))
        target = min(args.per_level, len(pool_sorted))
        if target < len(pool_sorted):
            selected = sorted(rng.sample(range(len(pool_sorted)), target),
                              key=lambda i: (condition_key(pool_sorted[i]["condition"])))
            samples = [pool_sorted[i] for i in selected]
        else:
            samples = pool_sorted
        items = finalize_samples(samples, kb_version, kb_hash, args.splits)
        # 生成即验证：用统一接口重算核对
        mismatch = 0
        for item in items:
            check = _recheck(item, world, graph_mounts)
            if not check:
                mismatch += 1
                item["validation"]["rule_consistent"] = False
        level_file = out_dir / f"benchmark_v2_{level}.json"
        level_file.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        combined.extend(items)
        summary["levels"][level] = {
            "unique_pool_size": len(pool_sorted),
            "distinct_conditions": len({condition_key(s["condition"]) for s in samples}),
            "generated": len(items),
            "shortfall_vs_target": max(0, args.per_level - len(items)),
            "rule_recheck_mismatch": mismatch,
            "split_counts": dict(Counter(i["split"] for i in items)),
        }
        print(f"[{level}] 唯一样本池 {len(pool_sorted)}，生成 {len(items)} 条"
              f"（目标 {args.per_level}），重算不一致 {mismatch} 条 → {level_file.name}")

    combined_file = out_dir / "benchmark_v2_all.json"
    combined_file.write_text(json.dumps(combined, ensure_ascii=False, indent=2), encoding="utf-8")
    summary["files"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in sorted(out_dir.glob("benchmark_v2_*.json"))}
    (out_dir / "manifest.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n合计 {len(combined)} 条 → {combined_file.name}")
    print(f"拒绝统计: {dict(sorted(rejections.items()))}")


def _recheck(item: Dict[str, Any], world: World, graph_mounts: Dict[str, List]) -> bool:
    """生成侧重算：同一条目用统一接口再算一次并核对答案。"""
    from benchmark_v2 import evaluate_scenario
    r = evaluate_scenario(item["condition"], world, graph_mounts)
    if not (r["valid"] and r["unique"]):
        return False
    level = item["level"]
    if level == "L4":
        return item["answer_entity_ids"] == [r["answer"]["interceptor_id"]]
    if level == "L3":
        return item["answer_entity_ids"] == [r["answer"]["target_weapon_id"]]
    if level == "L1":
        if item["condition"]["query_type"] == "compare_top2":
            a = r["answer"]
            return item["answer_entity_ids"] == [a["first_id"], a["second_id"]]
        return item["answer_entity_ids"] == [r["answer"]["answer_id"]]
    if level == "L2":
        gold = item["metadata"]["gold"]
        return (gold["distance_km"] == r["answer"]["distance_km"]
                and [t["id"] for t in gold["blue_mounted_threats"]]
                == [t["id"] for t in r["answer"]["blue_mounted_threats"]])
    return False


if __name__ == "__main__":
    main()
