#!/usr/bin/env python3
"""第二轮 L4 决策机制诊断：解释 RM28/RM39 占比高的具体原因 + 评分规则一致性审查。

只读分析，不改生成器/数据/规则/评分。复用 generate_four_level_qa.py 的 World 与评分函数。

评分 tuple 语义（来自 _score_interceptor_candidate）：
    score[0] = 总分 = layer_bonus + near_fit + range_fit + speed_fit
    score[1] = layer_bonus（拦截层与 threat_class 匹配加成）
    score[2] = range_fit（距离贴合度）
    score[3] = speed_fit（拦截器相对目标的速度优势）
    near_fit 未单列，可由 score[0]-score[1]-score[2]-score[3] 反推。

输出目录：mdqa_v6/output/l4_distribution_round2/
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
    FourLevelQAGenerator,
    load_rules,
    parse_cypher_mounts,
)

OUTPUT_DIR = SCRIPT_DIR.parent / "output" / "l4_distribution_round2"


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


def _distance_bucket(d):
    d = float(d)
    if d <= 2:
        return "0-2km"
    if d <= 5:
        return "2-5km"
    if d <= 10:
        return "5-10km"
    if d <= 30:
        return "10-30km"
    if d <= 80:
        return "30-80km"
    return "80km+"


def enumerate_scenarios(generator) -> List[Dict[str, Any]]:
    """枚举统计 A 的全部合法离散场景，保留每个场景的 top1/top2 及完整评分。"""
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
                    top1_eq, top1_score = ranked[0]
                    top2_eq, top2_score = ranked[1] if len(ranked) >= 2 else (None, None)
                    scenarios.append({
                        "attacker_id": attacker.platform_id,
                        "defender_id": defender.platform_id,
                        "defender_name": defender.name,
                        "threat_id": threat.equip_id,
                        "threat_class": weapon_threat_class(threat),
                        "distance_km": dist,
                        "distance_bucket": _distance_bucket(dist),
                        "top1_equip_id": top1_eq.equip_id,
                        "top1_name": top1_eq.name,
                        "top1_class": interceptor_class(top1_eq),
                        "top1_score_total": round(top1_score[0], 4),
                        "top1_layer_bonus": round(top1_score[1], 4),
                        "top1_range_fit": round(top1_score[2], 4),
                        "top1_speed_fit": round(top1_score[3], 4),
                        "top1_near_fit": round(top1_score[0] - top1_score[1] - top1_score[2] - top1_score[3], 4),
                        "top2_equip_id": top2_eq.equip_id if top2_eq else "",
                        "top2_name": top2_eq.name if top2_eq else "",
                        "top2_class": interceptor_class(top2_eq) if top2_eq else "",
                        "top2_score_total": round(top2_score[0], 4) if top2_score else "",
                        "gap_total": round(top1_score[0] - top2_score[0], 4) if top2_score else "",
                        "legal_count": len(legal),
                        # 该场景所有合法武器（用于 eligible 统计）
                        "legal_equip_ids": "|".join(sorted(eq.equip_id for eq in legal)),
                    })
    return scenarios


def main() -> None:
    parser = argparse.ArgumentParser(description="第二轮 L4 决策机制诊断")
    parser.add_argument("--sql", default=str(SCRIPT_DIR.parent / "output" / "mysql_data_v1.sql"))
    parser.add_argument("--cypher", default=str(SCRIPT_DIR.parent / "output" / "1.cypher"))
    parser.add_argument("--rules", default=str(SCRIPT_DIR.parent / "output" / "rules_v1.json"))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    generator = build_generator(args)
    scenarios = enumerate_scenarios(generator)
    print(f"合法场景总数: {len(scenarios)}")

    # ---- 一、合法候选频率 + 武器统计 ----
    # eligible_count：每款武器进入合法候选集的次数（跨场景计数）
    # win_count：作为 top1 的次数
    eligible = Counter()
    win = Counter()
    for s in scenarios:
        for eqid in s["legal_equip_ids"].split("|"):
            eligible[eqid] += 1
        win[s["top1_equip_id"]] += 1

    # 武器元信息（equip_id -> name/class）
    eq_meta: Dict[str, Tuple[str, str]] = {}
    for p in generator.world.platforms.values():
        for eq in generator.get_graph_mounted_equipment(p.platform_id):
            if is_air_defense(eq):
                eq_meta.setdefault(eq.equip_id, (eq.name, interceptor_class(eq)))

    # 挂载平台数
    mount_count = Counter()
    platform_weapons: Dict[str, List[str]] = defaultdict(list)
    for p in _defenders(generator):
        ids = sorted(eq.equip_id for eq in generator.get_graph_mounted_equipment(p.platform_id) if is_air_defense(eq))
        for eqid in ids:
            mount_count[eqid] += 1
        platform_weapons[p.platform_id] = ids

    weapon_rows = []
    for eqid in sorted(eq_meta):
        name, iclass = eq_meta[eqid]
        ec = eligible.get(eqid, 0)
        wc = win.get(eqid, 0)
        weapon_rows.append({
            "equip_id": eqid,
            "equip_name": name,
            "interceptor_class": iclass,
            "mounted_platform_count": mount_count.get(eqid, 0),
            "eligible_count": ec,
            "win_count": wc,
            "win_rate": round(wc / ec, 4) if ec else 0.0,
        })
    weapon_rows.sort(key=lambda r: -r["win_count"])

    _write_csv(OUTPUT_DIR / "round2_weapon_stats.csv", weapon_rows,
               ["equip_id", "equip_name", "interceptor_class", "mounted_platform_count",
                "eligible_count", "win_count", "win_rate"])

    # ---- 二、最优/次优评分差距 ----
    first_cnt = Counter(s["top1_equip_id"] for s in scenarios)
    second_cnt = Counter(s["top2_equip_id"] for s in scenarios if s["top2_equip_id"])
    gap_rows = sorted(scenarios, key=lambda s: -(s["gap_total"] if s["gap_total"] != "" else -999))
    _write_csv(OUTPUT_DIR / "round2_score_gap.csv", scenarios,
               ["attacker_id", "defender_id", "defender_name", "threat_id", "threat_class",
                "distance_km", "distance_bucket",
                "top1_equip_id", "top1_name", "top1_class",
                "top1_score_total", "top1_layer_bonus", "top1_range_fit", "top1_speed_fit", "top1_near_fit",
                "top2_equip_id", "top2_name", "top2_class", "top2_score_total", "gap_total",
                "legal_count", "legal_equip_ids"])

    # ---- 三、交叉表 ----
    cross_threat_equip = Counter((s["threat_class"], s["top1_equip_id"]) for s in scenarios)
    cross_threat_class = Counter((s["threat_class"], s["top1_class"]) for s in scenarios)
    cross_dist_equip = Counter((s["distance_bucket"], s["top1_equip_id"]) for s in scenarios)
    cross_defender_equip = Counter((s["defender_id"], s["top1_equip_id"]) for s in scenarios)

    def _cross_csv(path, cross, col2_name):
        rows = []
        for (c1, c2), v in cross.items():
            rows.append({"dim1": c1, col2_name: c2, "count": v})
        _write_csv(path, rows, ["dim1", col2_name, "count"])

    _cross_csv(OUTPUT_DIR / "round2_cross_threat_equip.csv", cross_threat_equip, "best_equip_id")
    _cross_csv(OUTPUT_DIR / "round2_cross_threat_class.csv", cross_threat_class, "interceptor_class")
    _cross_csv(OUTPUT_DIR / "round2_cross_dist_equip.csv", cross_dist_equip, "best_equip_id")
    _cross_csv(OUTPUT_DIR / "round2_cross_defender_equip.csv", cross_defender_equip, "best_equip_id")

    # ---- 四、平台挂载组合 ----
    combo_rows = []
    for pid in sorted(platform_weapons):
        ids = platform_weapons[pid]
        combo_rows.append({
            "defender_platform_id": pid,
            "defender_platform_name": next((p.name for p in _defenders(generator) if p.platform_id == pid), ""),
            "air_defense_equip_ids": "|".join(ids),
            "air_defense_count": len(ids),
        })
    _write_csv(OUTPUT_DIR / "round2_platform_weapon_combo.csv", combo_rows,
               ["defender_platform_id", "defender_platform_name", "air_defense_equip_ids", "air_defense_count"])

    # ---- 生成报告 ----
    L: List[str] = []
    L.append("# L4 决策机制第二轮诊断\n")
    L.append("> 只读分析，未改生成器/数据/规则/评分。\n")
    L.append("## 评分 tuple 语义\n")
    L.append("`score = (总分, layer_bonus, range_fit, speed_fit)`；")
    L.append("`总分 = layer_bonus + near_fit + range_fit + speed_fit`；")
    L.append("`near_fit` = preferred_targets 直接命中则 1.5，否则 0（未单列，可反推）。\n")

    # 一
    L.append("## 一、武器 eligible / win / win_rate\n")
    L.append("| equip_id | equip_name | class | 挂载平台数 | eligible | win | win_rate |")
    L.append("|---|---|---|---|---|---|---|")
    for r in weapon_rows:
        L.append(f"| {r['equip_id']} | {r['equip_name']} | {r['interceptor_class']} | {r['mounted_platform_count']} | {r['eligible_count']} | {r['win_count']} | {r['win_rate']:.3f} |")
    L.append("")

    # 二
    L.append("## 二、最优/次优评分差距\n")
    L.append("### 作为第一名（win）次数 Top\n")
    for k, v in first_cnt.most_common():
        L.append(f"- `{k}`: {v}")
    L.append("\n### 作为第二名次数 Top\n")
    for k, v in second_cnt.most_common():
        L.append(f"- `{k}`: {v}")
    L.append("\n### 评分差距分布\n")
    gaps = [s["gap_total"] for s in scenarios if s["gap_total"] != ""]
    if gaps:
        import statistics
        L.append(f"- 平均 gap: {statistics.mean(gaps):.4f}")
        L.append(f"- 中位 gap: {statistics.median(gaps):.4f}")
        L.append(f"- 最小 gap: {min(gaps):.4f}，最大 gap: {max(gaps):.4f}")
        L.append(f"- gap == 0（并列）的场景数: {sum(1 for g in gaps if abs(g) < 1e-9)}")
    L.append("")

    # 三
    L.append("## 三、RM28 / RM39 获胜场景分布\n")
    L.append("### RM28 获胜的 threat_class 分布\n")
    for k, v in sorted(cross_threat_equip.items()):
        if k[1] == "RM28":
            L.append(f"- {k[0]}: {v}")
    L.append("\n### RM28 获胜的距离分桶\n")
    for k, v in sorted(cross_dist_equip.items()):
        if k[1] == "RM28":
            L.append(f"- {k[0]}: {v}")
    L.append("\n### RM39 获胜的 threat_class 分布\n")
    for k, v in sorted(cross_threat_equip.items()):
        if k[1] == "RM39":
            L.append(f"- {k[0]}: {v}")
    L.append("\n### RM39 获胜的距离分桶\n")
    for k, v in sorted(cross_dist_equip.items()):
        if k[1] == "RM39":
            L.append(f"- {k[0]}: {v}")
    L.append("")

    # 三 完整交叉表
    L.append("## 三、threat_class × interceptor_class 交叉表\n")
    tcs = sorted({s["threat_class"] for s in scenarios})
    ics = sorted({s["top1_class"] for s in scenarios})
    L.append("| threat_class \\\\ class | " + " | ".join(ics) + " |")
    L.append("|---" * (len(ics) + 1) + "|")
    for tc in tcs:
        cells = [str(cross_threat_class.get((tc, ic), 0)) for ic in ics]
        L.append(f"| {tc} | " + " | ".join(cells) + " |")
    L.append("")

    # 四
    L.append("## 四、平台挂载关系\n")
    L.append("| defender | 防空武器组合 | 数量 |")
    L.append("|---|---|---|")
    for r in combo_rows:
        L.append(f"| {r['defender_platform_id']} | {r['air_defense_equip_ids']} | {r['air_defense_count']} |")
    L.append("")

    (OUTPUT_DIR / "report.md").write_text("\n".join(L), encoding="utf-8")

    # 打印关键武器统计供我回答
    print("\n=== 武器统计（按 win 降序） ===")
    for r in weapon_rows:
        print(f"{r['equip_id']} {r['equip_name']} | 挂载{r['mounted_platform_count']} | eligible={r['eligible_count']} win={r['win_count']} win_rate={r['win_rate']:.3f}")
    print(f"\n输出目录: {OUTPUT_DIR}")


def _write_csv(path, rows, fieldnames):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
