#!/usr/bin/env python3
"""第三轮 L4 装备竞争机制分析。

目标：解释 RM28/RM39 在同场竞争下的胜负差异，诊断 RM43 零获胜原因，并审查 Rule 11~15。

只读分析，不改生成器/数据库/规则/评分参数，不做答案均衡，不训练。

评分 tuple 语义（来自 _score_interceptor_candidate）：
    score[0] = total   = layer_bonus + near_fit + range_fit + speed_fit
    score[1] = layer_bonus（拦截层加成）
    score[2] = range_fit  （距离贴合度）
    score[3] = speed_fit  （速度优势）
    near_fit 未单列，由 total - layer_bonus - range_fit - speed_fit 反推（恒为 0 或 1.5）。

输出目录：mdqa_v6/output/l4_distribution_round3/
"""

from __future__ import annotations

import argparse
import csv
import json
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
    DEFAULT_BUSINESS_RULES,
    FourLevelQAGenerator,
    load_rules,
    parse_cypher_mounts,
)

OUTPUT_DIR = SCRIPT_DIR.parent / "output" / "l4_distribution_round3"

TARGET_WEAPONS = ["RM28", "RM39", "RM30", "RM36", "RM38", "RM25", "RM43"]


def _score(generator, eq, threat, distance_km) -> Tuple[float, ...]:
    return generator._score_interceptor_candidate(eq, threat, distance_km)


def build_generator(args) -> FourLevelQAGenerator:
    world = World(Path(args.sql), Path(args.cypher))
    rules = load_rules(Path(args.rules))
    graph_mounts = parse_cypher_mounts(Path(args.cypher))
    return FourLevelQAGenerator(world, rules, random.Random(args.seed), graph_mounts)


def _attackers(generator) -> List[Any]:
    return [
        p for p in generator.world.platforms.values()
        if p.faction == "蓝方"
        and any(generator._candidate_threats_for_platform(p.platform_id))
    ]


def _defenders(generator) -> List[Any]:
    return [
        p for p in generator.world.platforms.values()
        if p.faction == "红方"
        and any(is_air_defense(eq) for eq in generator.get_graph_mounted_equipment(p.platform_id))
    ]


def enumerate_scenarios(generator) -> List[Dict[str, Any]]:
    """枚举统计 A 的全部合法离散场景，保留每个场景全部合法武器的完整评分。"""
    scenarios: List[Dict[str, Any]] = []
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
                    scored = [(eq, _score(generator, eq, threat, dist)) for eq in legal]
                    ranked = sorted(scored, key=lambda x: x[1], reverse=True)
                    winner_eq, winner_score = ranked[0]
                    runner_eq, runner_score = ranked[1] if len(ranked) >= 2 else (None, None)
                    legal_ids = {eq.equip_id for eq in legal}
                    scenarios.append({
                        "attacker_id": attacker.platform_id,
                        "defender_id": defender.platform_id,
                        "threat_id": threat.equip_id,
                        "threat_class": weapon_threat_class(threat),
                        "distance_km": dist,
                        "legal_equip_ids": legal_ids,
                        "ranked": ranked,  # list[(eq, score_tuple)]
                        "winner_equip_id": winner_eq.equip_id,
                        "winner_score": winner_score,
                        "runner_up_equip_id": runner_eq.equip_id if runner_eq else "",
                        "runner_up_score": runner_score if runner_eq else None,
                    })
    return scenarios


def _decompose(score: Tuple[float, ...]) -> Dict[str, float]:
    total, layer, range_fit, speed_fit = score
    near = total - layer - range_fit - speed_fit
    return {
        "layer_bonus": round(layer, 4),
        "near_fit": round(near, 4),
        "range_fit": round(range_fit, 4),
        "speed_fit": round(speed_fit, 4),
        "total_score": round(total, 4),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="第三轮 L4 装备竞争机制分析")
    parser.add_argument("--sql", default=str(SCRIPT_DIR.parent / "output" / "mysql_data_v1.sql"))
    parser.add_argument("--cypher", default=str(SCRIPT_DIR.parent / "output" / "1.cypher"))
    parser.add_argument("--rules", default=str(SCRIPT_DIR.parent / "output" / "rules_v1.json"))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    generator = build_generator(args)
    scenarios = enumerate_scenarios(generator)
    print(f"合法场景总数: {len(scenarios)}")

    # ---- 一、RM28 vs RM39 同场竞争 ----
    both = only28 = only39 = neither = 0
    both_28win = both_39win = both_tie = both_otherwin = 0
    both_rows = []
    for s in scenarios:
        has28 = "RM28" in s["legal_equip_ids"]
        has39 = "RM39" in s["legal_equip_ids"]
        if has28 and has39:
            both += 1
            w = s["winner_equip_id"]
            r = s["runner_up_equip_id"]
            if w == "RM28":
                both_28win += 1
            elif w == "RM39":
                both_39win += 1
            elif s["winner_score"] == s["runner_up_score"]:
                both_tie += 1
            else:
                both_otherwin += 1
            both_rows.append({
                "defender_id": s["defender_id"],
                "threat_id": s["threat_id"],
                "threat_class": s["threat_class"],
                "distance_km": s["distance_km"],
                "winner_equip_id": w,
                "runner_up_equip_id": r,
                "rm28_rank": _rank_of(s, "RM28"),
                "rm39_rank": _rank_of(s, "RM39"),
            })
        elif has28:
            only28 += 1
        elif has39:
            only39 += 1
        else:
            neither += 1

    _write_csv(OUTPUT_DIR / "rm28_rm39_pairwise.csv", both_rows,
               ["defender_id", "threat_id", "threat_class", "distance_km",
                "winner_equip_id", "runner_up_equip_id", "rm28_rank", "rm39_rank"])

    # ---- 二、评分项逐项拆解 ----
    # 对每个场景，每个 TARGET 武器若合法则输出一行
    comp_rows = []
    for s in scenarios:
        rank_map = {}
        for idx, (eq, sc) in enumerate(s["ranked"]):
            rank_map[eq.equip_id] = idx + 1
        for eq, sc in s["ranked"]:
            if eq.equip_id not in TARGET_WEAPONS:
                continue
            d = _decompose(sc)
            comp_rows.append({
                "equip_id": eq.equip_id,
                "equip_name": eq.name,
                "threat_id": s["threat_id"],
                "threat_class": s["threat_class"],
                "defender_platform_id": s["defender_id"],
                "engagement_distance": s["distance_km"],
                "layer_bonus": d["layer_bonus"],
                "near_fit": d["near_fit"],
                "range_fit": d["range_fit"],
                "speed_fit": d["speed_fit"],
                "total_score": d["total_score"],
                "final_rank": rank_map[eq.equip_id],
                "winner_equip_id": s["winner_equip_id"],
                "runner_up_equip_id": s["runner_up_equip_id"],
            })
    _write_csv(OUTPUT_DIR / "weapon_score_components.csv", comp_rows,
               ["equip_id", "equip_name", "threat_id", "threat_class",
                "defender_platform_id", "engagement_distance",
                "layer_bonus", "near_fit", "range_fit", "speed_fit", "total_score",
                "final_rank", "winner_equip_id", "runner_up_equip_id"])

    # 平均分量统计
    avg_stats = {}
    for eqid in TARGET_WEAPONS:
        rows = [r for r in comp_rows if r["equip_id"] == eqid]
        if not rows:
            continue
        n = len(rows)
        avg_stats[eqid] = {
            "count": n,
            "avg_layer": round(sum(r["layer_bonus"] for r in rows) / n, 4),
            "avg_near": round(sum(r["near_fit"] for r in rows) / n, 4),
            "avg_range": round(sum(r["range_fit"] for r in rows) / n, 4),
            "avg_speed": round(sum(r["speed_fit"] for r in rows) / n, 4),
            "avg_total": round(sum(r["total_score"] for r in rows) / n, 4),
        }

    # ---- 三、RM43 零获胜诊断 ----
    rm43_rows = []
    rm43_beaters = Counter()
    for s in scenarios:
        if "RM43" not in s["legal_equip_ids"]:
            continue
        w = s["winner_equip_id"]
        rm43_beaters[w] += 1
        # RM43 的评分
        rm43_score = None
        for eq, sc in s["ranked"]:
            if eq.equip_id == "RM43":
                rm43_score = sc
                break
        d = _decompose(rm43_score) if rm43_score else {}
        wd = _decompose(s["winner_score"]) if s["winner_score"] else {}
        gap = None
        if rm43_score and s["winner_score"]:
            gap = round(rm43_score[0] - s["winner_score"][0], 4)
        rm43_rows.append({
            "defender_id": s["defender_id"],
            "threat_id": s["threat_id"],
            "threat_class": s["threat_class"],
            "distance_km": s["distance_km"],
            "winner_equip_id": w,
            "winner_class": _class_of(s["ranked"], w),
            "rm43_layer": d.get("layer_bonus", ""),
            "rm43_near": d.get("near_fit", ""),
            "rm43_range": d.get("range_fit", ""),
            "rm43_speed": d.get("speed_fit", ""),
            "rm43_total": d.get("total_score", ""),
            "winner_total": wd.get("total_score", ""),
            "gap_total": gap,
        })
    _write_csv(OUTPUT_DIR / "rm43_loss_analysis.csv", rm43_rows,
               ["defender_id", "threat_id", "threat_class", "distance_km",
                "winner_equip_id", "winner_class",
                "rm43_layer", "rm43_near", "rm43_range", "rm43_speed", "rm43_total",
                "winner_total", "gap_total"])

    # ---- 生成 report.md ----
    L: List[str] = []
    L.append("# L4 装备竞争机制第三轮诊断\n")
    L.append("> 只读分析，未改生成器/数据库/规则/评分。\n")
    L.append("## 评分 tuple 语义\n")
    L.append("`score = (total, layer_bonus, range_fit, speed_fit)`；`total = layer_bonus + near_fit + range_fit + speed_fit`；`near_fit` 由 total 反推（0 或 1.5）。\n")

    L.append("## 一、RM28 vs RM39 同场竞争\n")
    L.append(f"- 两者同时合法: {both}")
    L.append(f"- 仅 RM28 合法: {only28}")
    L.append(f"- 仅 RM39 合法: {only39}")
    L.append(f"- 两者都不合法: {neither}")
    L.append("\n两者同时合法时：")
    L.append(f"- RM28 获胜: {both_28win}")
    L.append(f"- RM39 获胜: {both_39win}")
    L.append(f"- 同分并列: {both_tie}")
    L.append(f"- 被其他装备击败: {both_otherwin}")
    L.append("")

    L.append("## 二、评分项平均分（仅统计进入合法候选的场景）\n")
    L.append("| equip_id | 场景数 | avg_layer | avg_near | avg_range | avg_speed | avg_total |")
    L.append("|---|---|---|---|---|---|---|")
    for eqid in TARGET_WEAPONS:
        if eqid in avg_stats:
            a = avg_stats[eqid]
            L.append(f"| {eqid} | {a['count']} | {a['avg_layer']} | {a['avg_near']} | {a['avg_range']} | {a['avg_speed']} | {a['avg_total']} |")
    L.append("")

    L.append("## 三、RM43 零获胜诊断\n")
    L.append(f"- RM43 合法场景数: {len(rm43_rows)}")
    L.append("\n击败 RM43 的装备分布：")
    for k, v in rm43_beaters.most_common():
        L.append(f"- `{k}`: {v}")
    L.append("")

    (OUTPUT_DIR / "report.md").write_text("\n".join(L), encoding="utf-8")

    # ---- 生成 rule_consistency.md ----
    write_rule_consistency(OUTPUT_DIR / "rule_consistency.md")

    # 打印关键结果
    print(f"\n=== RM28 vs RM39 ===")
    print(f"both={both} only28={only28} only39={only39} neither={neither}")
    print(f"both 时: RM28赢={both_28win} RM39赢={both_39win} 同分={both_tie} 其他赢={both_otherwin}")
    print(f"\n=== 平均分量 ===")
    for eqid in TARGET_WEAPONS:
        if eqid in avg_stats:
            a = avg_stats[eqid]
            print(f"{eqid}: layer={a['avg_layer']} near={a['avg_near']} range={a['avg_range']} speed={a['avg_speed']} total={a['avg_total']} (n={a['count']})")
    print(f"\n=== RM43 击败者 ===")
    for k, v in rm43_beaters.most_common():
        print(f"  {k}: {v}")
    print(f"\n输出目录: {OUTPUT_DIR}")


def _rank_of(scenario, equip_id):
    for idx, (eq, sc) in enumerate(scenario["ranked"]):
        if eq.equip_id == equip_id:
            return idx + 1
    return ""


def _class_of(ranked, equip_id):
    for eq, sc in ranked:
        if eq.equip_id == equip_id:
            return interceptor_class(eq)
    return ""


def _write_csv(path, rows, fieldnames):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def write_rule_consistency(path: Path) -> None:
    """静态对照 DEFAULT_BUSINESS_RULES 的 Rule 11~15 与 _score_interceptor_candidate 实现。"""
    lines = [
        "# Rule 11~15 一致性审查\n",
        "> 对照 DEFAULT_BUSINESS_RULES 文字规则与 `_score_interceptor_candidate()` 的 `layer_bonus` 实现。\n",
        "## Rule 11：巡航/反辐射/有人机\n",
        "文字：cruise_missile / anti_radiation_missile / manned_aircraft，距离 > 15km 优先 area_air_defense；<= 15km 退回 point_defense_missile；<= 5km 可优先 ciws_gun。\n",
        "代码：area_air_defense 对 {cruise, manned, anti_radiation} 且 >15km 给 3.6；point_defense 对这三类 <=15km 落到 0.8；ciws 对这三类 <=5km 给 0.2（无专属加分）。\n",
        "结论：**基本一致**（area > point 在 >15km 成立；point > area 在 <=15km 成立；但 ciws 在 <=5km 未按文字获得优先，仍低于 point 的 0.8）。\n",
        "## Rule 12：反舰/空对地\n",
        "文字：anti_ship / air_to_surface，>15km 优先 area；5~15km 优先 point_defense；<=5km 优先 ciws，再 point_defense。\n",
        "代码：air_to_surface >15km 给 area 2.8；**anti_ship >15km 未加分**（落 0.4）；5~15km 时 point_defense 4.2 高于 area 1.2；<=5km 时 ciws 4.8 高于 point 4.2。\n",
        "结论：**部分不一致**——anti_ship_missile > 15km 的文字优先级（area）在代码中缺失，但实际被 can_intercept_target 的射程过滤部分掩盖。\n",
        "## Rule 13：无人机/巡飞弹\n",
        "文字：uav / loitering_munition 优先 counter_uas_soft_kill 或 counter_uas_hard_kill；软硬杀伤不可用才退回 point_defense 或 ciws。\n",
        "代码：counter_uas_soft_kill 对 uav 5.0 / loitering 4.5；counter_uas_hard_kill 对 uav<=8km 4.8 / loitering 4.7；point_defense 3.0；ciws 4.4（<=5km）。\n",
        "结论：**一致**（软硬杀伤的 layer_bonus 均高于 point_defense）。\n",
        "## Rule 14：制导炸弹\n",
        "文字：guided_bomb 优先 ciws_gun / counter_uas_hard_kill / 近程 point_defense，不优先消耗远程区域防空。\n",
        "代码：guided_bomb 的 ciws 4.8（<=5km）、counter_uas_hard_kill 4.6（<=8km）、point_defense 4.0（<=15km），area 0.4。\n",
        "结论：**一致**（近程三类均高于 area）。\n",
        "## Rule 15：排序优先级\n",
        "文字：先比较拦截层与目标匹配层级，再比较 preferred_targets 是否直接包含，再比较距离贴合度，再比较速度优势——**字典序（逐级比较）**。\n",
        "代码：`total = layer_bonus + near_fit + range_fit + speed_fit`——**加权求和**，四个分量直接相加。\n",
        "结论：**不一致**。文字是逐级比较，代码是加权求和，后者允许 range_fit/speed_fit/near_fit 之和抵消 layer_bonus 的层级差距。\n",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
