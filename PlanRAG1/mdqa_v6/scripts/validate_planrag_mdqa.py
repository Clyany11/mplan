#!/usr/bin/env python3
"""Validate generated PlanRAG-style MDQA dataset for common consistency issues."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

CURRENT_DIR = Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

from generate_planrag_mdqa import (
    ANSWER_SHARE_LIMITS,
    World,
    choose_recon_platform,
    choose_best_strike_weapon,
    classify_ballistic_phase,
    find_best_threat_assessment_weapon,
    detect_answer_share_violations,
    find_best_air_defense_weapon,
    find_best_missile_defense_weapon,
    has_strong_air_defense,
    is_direct_threat_weapon,
    is_awacs_platform,
    is_ew_platform,
    is_radar,
    is_submarine_platform,
    is_asw_weapon,
    pick_first,
    weapon_guidance,
    weapon_penetration,
    weapon_rcs,
    weapon_speed,
)


def load_items(path: Path) -> List[Dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))


def extract_primary_table_fact(item: Dict[str, Any]) -> str:
    facts = item.get("evidence", {}).get("table_facts", [])
    return facts[0] if facts else ""


def extract_rule2(item: Dict[str, Any]) -> str:
    hits = item.get("evidence", {}).get("rule_hits", [])
    return hits[1] if len(hits) > 1 else ""


def validate_missile_defense(item: Dict[str, Any]) -> List[str]:
    issues: List[str] = []
    table_fact = extract_primary_table_fact(item)
    rule2 = extract_rule2(item)
    answer = item.get("answer", "")
    question = item.get("question", "")
    reasoning = " ".join(item.get("reasoning_steps", []))

    if any(token in table_fact for token in ["鱼雷", "反潜", "水下", "火箭助飞鱼雷"]):
        issues.append("MissileDefense 使用了非反导威胁武器")

    if "末段低空" in rule2 and not any(token in answer for token in ["PAC-3", "爱国者"]):
        issues.append("末段低空规则命中但答案不是 PAC-3/爱国者")
    if "末段高空" in rule2 and not any(token in answer for token in ["THAAD", "萨德"]):
        issues.append("末段高空规则命中但答案不是 THAAD/萨德")
    if "外大气层" in rule2 and "SM-3" not in answer:
        issues.append("外大气层规则命中但答案不是 SM-3")

    if "判定反导层次" in question and not any(token in reasoning for token in ["外大气层", "末段高空", "末段低空"]):
        issues.append("题目要求判定反导层次，但 reasoning 未明确层次")

    return issues


def validate_air_defense(item: Dict[str, Any]) -> List[str]:
    issues: List[str] = []
    table_fact = extract_primary_table_fact(item)
    if any(token in table_fact for token in ["鱼雷", "反潜", "水下"]):
        issues.append("AirDefense 使用了明显水下武器作为来袭主威胁")
    return issues


def validate_anti_ship_strike(item: Dict[str, Any]) -> List[str]:
    issues: List[str] = []
    answer = item.get("answer", "")
    table_facts = item.get("evidence", {}).get("table_facts", [])
    rule_hits = item.get("evidence", {}).get("rule_hits", [])
    second_fact = table_facts[1] if len(table_facts) > 1 else ""

    if any(token in answer for token in ["鱼雷", "反潜", "空空导弹", "反辐射", "防空导弹"]):
        issues.append("AntiShipStrike 选择了明显不适合反舰任务的武器")

    range_match = re.search(r"range_km=([0-9.]+)", second_fact)
    selected_range = float(range_match.group(1)) if range_match else None
    graph_facts = item.get("evidence", {}).get("graph_facts", [])
    distance = None
    for fact in graph_facts:
        m = re.search(r"双方直线距离约为\s*([0-9.]+)\s*km", fact)
        if m:
            distance = float(m.group(1))
            break

    if selected_range is not None and distance is not None and selected_range < distance:
        issues.append("AntiShipStrike 所选武器射程不足以覆盖目标距离")

    if rule_hits and any("Rule 1" in hit for hit in rule_hits):
        if not any(token in answer for token in ["反舰", "鹰击", "DF-26", "东风-26", "LRASM", "Harpoon", "鱼叉", "Tomahawk", "长剑", "CJ-10", "YJ-"]):
            issues.append("AntiShipStrike 命中反舰规则但答案不像有效反舰/远程打击武器")

    return issues


def validate_general(item: Dict[str, Any]) -> List[str]:
    issues: List[str] = []
    answer = item.get("answer", "")
    if not answer:
        issues.append("缺少 answer")
    if "Final answer" in answer:
        issues.append("answer 中混入格式标签")
    if not item.get("reasoning_steps"):
        issues.append("缺少 reasoning_steps")
    if not item.get("evidence", {}).get("graph_facts"):
        issues.append("缺少 graph_facts")
    if not item.get("evidence", {}).get("table_facts"):
        issues.append("缺少 table_facts")
    return issues


def normalize_answer(answer: str) -> str:
    return answer.replace("（建议双发齐射）", "").strip()


def recompute_air_defense(item: Dict[str, Any], world: World) -> List[str]:
    issues: List[str] = []
    meta = item.get("metadata", {})
    attacker_id = meta.get("attacker_platform_id")
    defender_id = meta.get("defender_platform_id")
    threat_id = meta.get("attacker_weapon_id")
    if not attacker_id or not defender_id or not threat_id:
        return issues
    threat = world.equipment.get(threat_id)
    if threat is None:
        return ["AirDefense metadata 中的威胁武器不存在"]
    distance = world.get_distance_between_platforms(attacker_id, defender_id)
    if distance is None:
        return ["AirDefense 无法重算双方距离"]
    expected = find_best_air_defense_weapon(world, defender_id, threat, distance)
    if expected is None:
        return ["AirDefense 无法重算期望拦截武器"]
    if normalize_answer(item.get("answer", "")) != expected.name:
        issues.append("AirDefense answer 与重算结果不一致")
    return issues


def recompute_missile_defense(item: Dict[str, Any], world: World) -> List[str]:
    issues: List[str] = []
    meta = item.get("metadata", {})
    defender_id = meta.get("defender_platform_id")
    threat_id = meta.get("attacker_weapon_id")
    if not defender_id or not threat_id:
        return issues
    threat = world.equipment.get(threat_id)
    if threat is None:
        return ["MissileDefense metadata 中的威胁武器不存在"]
    expected = find_best_missile_defense_weapon(world, defender_id, threat)
    if expected is None:
        return ["MissileDefense 无法重算期望拦截武器"]
    if normalize_answer(item.get("answer", "")) != expected.name:
        issues.append("MissileDefense answer 与重算结果不一致")
    phase = classify_ballistic_phase(threat)
    if meta.get("ballistic_phase") != phase:
        issues.append("MissileDefense ballistic_phase 与重算结果不一致")
    return issues


def recompute_anti_ship(item: Dict[str, Any], world: World) -> List[str]:
    issues: List[str] = []
    meta = item.get("metadata", {})
    attacker_id = meta.get("attacker_platform_id")
    defender_id = meta.get("defender_platform_id")
    if not attacker_id or not defender_id:
        return issues
    distance = world.get_distance_between_platforms(attacker_id, defender_id)
    if distance is None:
        return ["AntiShipStrike 无法重算双方距离"]
    expected = choose_best_strike_weapon(world, attacker_id, defender_id, distance)
    if expected is None:
        return ["AntiShipStrike 无法重算期望打击武器"]
    if normalize_answer(item.get("answer", "")) != expected.name:
        issues.append("AntiShipStrike answer 与重算结果不一致")
    return issues


def recompute_electronic_warfare(item: Dict[str, Any], world: World) -> List[str]:
    issues: List[str] = []
    meta = item.get("metadata", {})
    attacker_id = meta.get("attacker_platform_id")
    weapon_id = meta.get("selected_weapon_id")
    if not attacker_id or not weapon_id:
        return issues
    chosen_weapon = world.equipment.get(weapon_id)
    if chosen_weapon is None:
        return ["ElectronicWarfare metadata 中的武器不存在"]
    ew_support = pick_first(
        sorted(
            [p for p in world.platforms_by_faction[world.platforms[attacker_id].faction] if is_ew_platform(p)],
            key=lambda p: p.name,
        )
    )
    passive_alt = pick_first(
        [eq for eq in world.get_loadout_equipment(attacker_id) if any(token in weapon_guidance(eq) for token in ["被动", "红外", "惯导"])]
    )
    if "主动雷达" in weapon_guidance(chosen_weapon) and ew_support is not None:
        expected = ew_support.name
    elif passive_alt is not None:
        expected = passive_alt.name
    else:
        expected = "优先实施电子压制"
    if item.get("answer", "").strip() != expected:
        issues.append("ElectronicWarfare answer 与重算结果不一致")
    return issues


def recompute_asw(item: Dict[str, Any], world: World) -> List[str]:
    issues: List[str] = []
    meta = item.get("metadata", {})
    attacker_id = meta.get("attacker_platform_id")
    defender_id = meta.get("defender_platform_id")
    if not attacker_id or not defender_id:
        return issues
    env_rels = [rel for rel in world.get_platform_env(attacker_id, defender_id) if rel.relation_type == "SHALLOW_WATER"]
    chosen = None
    if env_rels:
        shallow_pref = [eq for eq in world.get_loadout_equipment(attacker_id) if is_asw_weapon(eq)]
        if shallow_pref:
            chosen = max(shallow_pref, key=lambda eq: (1 if "航空" in eq.category else 0, eq.max_range_km))
    if chosen is None:
        chosen = pick_first([eq for eq in world.get_loadout_equipment(attacker_id) if is_asw_weapon(eq)])
    if chosen is None:
        return ["ASW 无法重算期望武器"]
    if normalize_answer(item.get("answer", "")) != chosen.name:
        issues.append("ASW answer 与重算结果不一致")
    return issues


def recompute_recon(item: Dict[str, Any], world: World) -> List[str]:
    issues: List[str] = []
    meta = item.get("metadata", {})
    attacker_id = meta.get("our_platform_id")
    defender_id = meta.get("enemy_platform_id")
    if not attacker_id:
        return issues
    attacker = world.platforms.get(attacker_id)
    if attacker is None:
        return ["ReconWarning metadata 中的平台不存在"]
    attacker_loc = world.get_location_of_platform(attacker_id)
    defender_loc = world.get_location_of_platform(defender_id) if defender_id else None
    if attacker_loc is None or defender_loc is None:
        return ["ReconWarning metadata 中的平台部署不存在"]
    recon_platform = choose_recon_platform(world, attacker, attacker_loc, defender_loc)
    expected = recon_platform.name if recon_platform else "同阵营无合适远程发现平台"
    if item.get("answer", "").strip() != expected:
        issues.append("ReconWarning answer 与重算结果不一致")
    return issues


def recompute_threat(item: Dict[str, Any], world: World) -> List[str]:
    issues: List[str] = []
    meta = item.get("metadata", {})
    target_id = meta.get("target_platform_id")
    candidate_ids = meta.get("candidate_platform_ids") or []
    candidate_threats = meta.get("candidate_threats") or []
    threat_ranking = meta.get("threat_ranking") or []
    if not target_id or not candidate_ids:
        return issues
    if len(candidate_ids) != 3:
        issues.append("ThreatAssessment 缺少完整的三路候选平台")
    if len(candidate_threats) != 3:
        issues.append("ThreatAssessment 缺少结构化 candidate_threats")
    if len(threat_ranking) != 3:
        issues.append("ThreatAssessment 缺少完整 threat_ranking")
    if not meta.get("risk_level"):
        issues.append("ThreatAssessment 缺少 risk_level")
    scored = []
    for platform_id in candidate_ids:
        distance = world.get_distance_between_platforms(platform_id, target_id)
        if distance is None:
            continue
        target = world.platforms.get(target_id)
        if target is None:
            return ["ThreatAssessment metadata 中的目标平台不存在"]
        best_weapon = find_best_threat_assessment_weapon(world, platform_id, target, distance)
        if best_weapon is None:
            continue
        env_rels = world.get_platform_env(platform_id, target_id)
        score = best_weapon.max_range_km / max(distance, 1.0)
        score += 1.5 if weapon_rcs(best_weapon) <= 0.2 else 0.0
        score += 1.0 if "掠海" in weapon_penetration(best_weapon) else 0.0
        score += 1.0 if weapon_speed(best_weapon) >= 2.5 else 0.0
        score += 0.5 if not env_rels else 0.0
        scored.append((score, platform_id, best_weapon.name))
    if not scored:
        return ["ThreatAssessment 无法重算威胁排序"]
    scored.sort(reverse=True)
    top_platform_id = scored[0][1]
    top_weapon_name = scored[0][2]
    top_score = scored[0][0]
    expected_risk_level = "极高" if top_score >= 3.5 else "高" if top_score >= 2.0 else "中" if top_score >= 1.0 else "低"
    expected = f"{world.platforms[top_platform_id].name}（主力武器：{top_weapon_name}，风险等级：{expected_risk_level}）"
    if item.get("answer", "").strip() != expected:
        issues.append("ThreatAssessment answer 与重算结果不一致")
    if meta.get("risk_level") != expected_risk_level:
        issues.append("ThreatAssessment risk_level 与重算结果不一致")
    if candidate_threats:
        threat_platform_ids = [entry.get("platform_id") for entry in candidate_threats]
        if threat_platform_ids != candidate_ids[: len(threat_platform_ids)]:
            issues.append("ThreatAssessment candidate_threats 与 candidate_platform_ids 不一致")
    if threat_ranking:
        ranking_platform_ids = [entry.get("platform_id") for entry in threat_ranking]
        if ranking_platform_ids != [platform_id for _, platform_id, _ in scored[: len(ranking_platform_ids)]]:
            issues.append("ThreatAssessment threat_ranking 与重算排序不一致")
    return issues


def validate_item(item: Dict[str, Any], world: World) -> List[str]:
    issues = validate_general(item)
    scenario = item.get("scenario")
    if scenario == "MissileDefense":
        issues.extend(validate_missile_defense(item))
        issues.extend(recompute_missile_defense(item, world))
    elif scenario == "AirDefense":
        issues.extend(validate_air_defense(item))
        issues.extend(recompute_air_defense(item, world))
    elif scenario == "AntiShipStrike":
        issues.extend(validate_anti_ship_strike(item))
        issues.extend(recompute_anti_ship(item, world))
    elif scenario == "ElectronicWarfare":
        issues.extend(recompute_electronic_warfare(item, world))
    elif scenario == "ASW":
        issues.extend(recompute_asw(item, world))
    elif scenario == "ReconWarning":
        issues.extend(recompute_recon(item, world))
    elif scenario == "ThreatAssessment":
        issues.extend(recompute_threat(item, world))
    return issues


def build_report(items: List[Dict[str, Any]], world: World) -> Dict[str, Any]:
    findings: List[Dict[str, Any]] = []
    issue_counter: Counter[str] = Counter()
    distribution_violations = detect_answer_share_violations(items)

    for item in items:
        issues = validate_item(item, world)
        if not issues:
            continue
        for issue in issues:
            issue_counter[issue] += 1
        findings.append(
            {
                "id": item.get("id"),
                "scenario": item.get("scenario"),
                "issues": issues,
                "question": item.get("question"),
                "answer": item.get("answer"),
            }
        )

    for violation in distribution_violations:
        issue = (
            f"{violation['scenario']} 单一答案占比 {violation['top_answer_share']:.1%} "
            f"超过阈值 {violation['threshold']:.1%}"
        )
        issue_counter[issue] += 1
        findings.append(
            {
                "id": f"{violation['scenario']}_distribution",
                "scenario": violation["scenario"],
                "issues": [issue],
                "question": None,
                "answer": violation["top_answer"],
            }
        )

    return {
        "total_items": len(items),
        "items_with_issues": len(findings),
        "issue_counts": dict(issue_counter),
        "answer_share_limits": ANSWER_SHARE_LIMITS,
        "distribution_violations": distribution_violations,
        "findings": findings,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate generated MDQA dataset consistency.")
    parser.add_argument("--in", dest="input_path", default="mdqa_v6/output/planrag_mdqa_dataset.json")
    parser.add_argument("--out", dest="output_path", default="mdqa_v6/output/planrag_mdqa_validation.json")
    parser.add_argument("--sql", dest="sql_path", default="mdqa_v6/output/mysql_data_v1.sql")
    parser.add_argument("--cypher", dest="cypher_path", default="mdqa_v6/output/1.cypher")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    items = load_items(Path(args.input_path))
    world = World(Path(args.sql_path), Path(args.cypher_path))
    report = build_report(items, world)
    out_path = Path(args.output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Validated {report['total_items']} items -> {out_path}")
    print(f"Items with issues: {report['items_with_issues']}")


if __name__ == "__main__":
    main()
