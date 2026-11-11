#!/usr/bin/env python3
"""第四轮：对全部 2311 个合法场景做独立规则一致性验证，列出实际违反文字规则的场景。

判定口径：
  1. 对每个场景，根据 threat_class + distance 用文字规则（Rule 5~15）推导「优先拦截层链」。
  2. 优先层链按优先级从高到低，找到第一个在「该场景合法拦截层集合」中出现的层 → 预期层。
  3. 实际获胜武器的 interceptor_class 若 != 预期层，则记为「规则违规」。
  4. 若优先层链里的所有层在该场景都无合法资源（全被 can_intercept_target 过滤），
     则视为合理退回，不判违规。

只读分析，不改生成器/数据库/规则/评分。
输出：mdqa_v6/output/l4_distribution_round4/
"""

from __future__ import annotations

import argparse
import csv
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from generate_planrag_mdqa import (  # noqa: E402
    World,
    can_intercept_target,
    interceptor_class,
    is_air_defense,
    weapon_threat_class,
)
from generate_four_level_qa import (  # noqa: E402
    FourLevelQAGenerator,
    load_rules,
    parse_cypher_mounts,
)

OUTPUT_DIR = SCRIPT_DIR.parent / "output" / "l4_distribution_round4"


def _score(generator, eq, threat, distance_km):
    return generator._score_interceptor_candidate(eq, threat, distance_km)


def priority_chain(threat_class: str, distance: float) -> Optional[List[str]]:
    """把 DEFAULT_BUSINESS_RULES 的 Rule 5~15 翻译成「优先拦截层链」（从最优先到退回）。

    返回 None 表示该 threat_class 不在规则覆盖范围内。
    """
    if threat_class == "ballistic_missile":
        # Rule 5, 9
        if distance >= 80:
            return ["midcourse_missile_defense", "terminal_missile_defense"]
        return ["terminal_missile_defense", "midcourse_missile_defense"]
    if threat_class == "hypersonic_glide":
        # Rule 5, 10
        return ["counter_hypersonic", "terminal_missile_defense"]
    if threat_class in ("cruise_missile", "anti_radiation_missile", "manned_aircraft"):
        # Rule 11
        if distance > 15:
            return ["area_air_defense"]
        if distance > 5:
            return ["point_defense_missile"]
        return ["ciws_gun", "point_defense_missile"]
    if threat_class in ("anti_ship_missile", "air_to_surface_missile"):
        # Rule 12
        if distance > 15:
            return ["area_air_defense"]
        if distance > 5:
            return ["point_defense_missile"]
        return ["ciws_gun", "point_defense_missile"]
    if threat_class in ("uav", "loitering_munition"):
        # Rule 13
        return ["counter_uas_soft_kill", "counter_uas_hard_kill",
                "point_defense_missile", "ciws_gun"]
    if threat_class == "guided_bomb":
        # Rule 14
        return ["ciws_gun", "counter_uas_hard_kill", "point_defense_missile"]
    if threat_class in ("rocket_artillery", "mortar_round"):
        # Rule 14
        return ["counter_rocket_artillery_mortar", "ciws_gun"]
    return None


def build_generator(args) -> FourLevelQAGenerator:
    world = World(Path(args.sql), Path(args.cypher))
    rules = load_rules(Path(args.rules))
    graph_mounts = parse_cypher_mounts(Path(args.cypher))
    return FourLevelQAGenerator(world, rules, random.Random(args.seed), graph_mounts)


def _attackers(generator):
    return [
        p for p in generator.world.platforms.values()
        if p.faction == "蓝方"
        and any(generator._candidate_threats_for_platform(p.platform_id))
    ]


def _defenders(generator):
    return [
        p for p in generator.world.platforms.values()
        if p.faction == "红方"
        and any(is_air_defense(eq) for eq in generator.get_graph_mounted_equipment(p.platform_id))
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="第四轮：规则一致性验证")
    parser.add_argument("--sql", default=str(SCRIPT_DIR.parent / "output" / "mysql_data_v1.sql"))
    parser.add_argument("--cypher", default=str(SCRIPT_DIR.parent / "output" / "1.cypher"))
    parser.add_argument("--rules", default=str(SCRIPT_DIR.parent / "output" / "rules_v1.json"))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    generator = build_generator(args)

    violations: List[Dict[str, Any]] = []
    all_scenarios = 0
    viol_by_threat = Counter()
    viol_by_rule = Counter()

    for attacker in _attackers(generator):
        threats = generator._candidate_threats_for_platform(attacker.platform_id)
        for defender in _defenders(generator):
            pd = generator.world.get_distance_between_platforms(attacker.platform_id, defender.platform_id)
            if pd is None:
                continue
            for threat in threats:
                for dist in generator._engagement_distance_options(threat, pd):
                    interceptors = [
                        eq for eq in generator.get_graph_mounted_equipment(defender.platform_id)
                        if is_air_defense(eq)
                    ]
                    legal = [eq for eq in interceptors if can_intercept_target(eq, threat, dist)]
                    if not legal:
                        continue
                    all_scenarios += 1
                    tc = weapon_threat_class(threat)
                    chain = priority_chain(tc, dist)
                    if chain is None:
                        continue

                    legal_classes = {interceptor_class(eq) for eq in legal}
                    ranked = sorted(legal, key=lambda eq: _score(generator, eq, threat, dist), reverse=True)
                    winner = ranked[0]
                    winner_class = interceptor_class(winner)

                    # 预期层 = chain 中第一个在 legal_classes 出现的层
                    expected = None
                    for c in chain:
                        if c in legal_classes:
                            expected = c
                            break
                    if expected is None:
                        # 所有优先层都无合法资源 → 合理退回，不判违规
                        continue

                    if winner_class != expected:
                        violations.append({
                            "attacker_id": attacker.platform_id,
                            "defender_id": defender.platform_id,
                            "threat_id": threat.equip_id,
                            "threat_class": tc,
                            "distance_km": dist,
                            "expected_class": expected,
                            "actual_winner_class": winner_class,
                            "winner_equip_id": winner.equip_id,
                            "winner_name": winner.name,
                            "legal_classes": "|".join(sorted(legal_classes)),
                        })
                        viol_by_threat[tc] += 1
                        # 归类到具体 Rule
                        if tc in ("ballistic_missile", "hypersonic_glide"):
                            viol_by_rule["Rule5/9/10"] += 1
                        elif tc in ("cruise_missile", "anti_radiation_missile", "manned_aircraft"):
                            viol_by_rule["Rule11"] += 1
                        elif tc in ("anti_ship_missile", "air_to_surface_missile"):
                            viol_by_rule["Rule12"] += 1
                        elif tc in ("uav", "loitering_munition"):
                            viol_by_rule["Rule13"] += 1
                        elif tc == "guided_bomb":
                            viol_by_rule["Rule14"] += 1
                        elif tc in ("rocket_artillery", "mortar_round"):
                            viol_by_rule["Rule14(ram)"] += 1

    _write_csv(OUTPUT_DIR / "rule_violations.csv", violations,
               ["attacker_id", "defender_id", "threat_id", "threat_class", "distance_km",
                "expected_class", "actual_winner_class", "winner_equip_id", "winner_name",
                "legal_classes"])

    # 报告
    L = [
        "# L4 规则一致性验证（第四轮）\n",
        f"> 共 {all_scenarios} 个合法场景，其中违反文字规则（Rule 5~15）的 {len(violations)} 个。\n",
        "## 违规按威胁类别\n",
    ]
    for k, v in viol_by_threat.most_common():
        L.append(f"- `{k}`: {v}")
    L.append("\n## 违规按规则条款\n")
    for k, v in viol_by_rule.most_common():
        L.append(f"- `{k}`: {v}")
    L.append("\n## 违规场景明细（前 200 条）\n")
    L.append("| defender | threat_class | dist | expected | actual | winner |")
    L.append("|---|---|---|---|---|---|")
    for v in violations[:200]:
        L.append(f"| {v['defender_id']} | {v['threat_class']} | {v['distance_km']} | {v['expected_class']} | {v['actual_winner_class']} | {v['winner_name']} |")
    (OUTPUT_DIR / "rule_validation_report.md").write_text("\n".join(L), encoding="utf-8")

    print(f"合法场景: {all_scenarios}")
    print(f"违规场景: {len(violations)}")
    print("\n=== 违规按 threat_class ===")
    for k, v in viol_by_threat.most_common():
        print(f"  {k}: {v}")
    print("\n=== 违规按 Rule ===")
    for k, v in viol_by_rule.most_common():
        print(f"  {k}: {v}")
    print(f"\n输出目录: {OUTPUT_DIR}")


def _write_csv(path, rows, fieldnames):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
