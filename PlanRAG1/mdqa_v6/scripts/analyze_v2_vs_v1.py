# -*- coding: utf-8 -*-
"""Legacy-v1 vs DOMINO-Benchmark-v2.0 全场景对照验证。

对当前知识库全部合法 L4 离散场景：
1. 用 v1 实现（_score_interceptor_candidate 加权总分 + can_intercept_target）
   重算标准答案；
2. 用 v2 实现（严格字典序 Rule 15）重算标准答案并做唯一性判定；
3. 统计新旧答案不同的场景数量与比例、唯一/并列/多解/规则冲突数量。

只读分析：不修改任何 Legacy-v1 代码、数据、规则。
输出：PlanRAG1/mdqa_v6/output/benchmark_v2/v1_vs_v2/
"""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))
REPO_DIR = SCRIPTS_DIR.parents[2]

import random  # noqa: E402

from generate_planrag_mdqa import World, can_intercept_target, interceptor_class, weapon_threat_class  # noqa: E402
from generate_four_level_qa import FourLevelQAGenerator, load_rules, parse_cypher_mounts  # noqa: E402

from benchmark_v2 import evaluate_l4, iter_l4_scenarios, rule_hash  # noqa: E402

OUT_DIR = SCRIPTS_DIR.parents[0] / "output" / "benchmark_v2" / "v1_vs_v2"


def main() -> None:
    sql = REPO_DIR / "PlanRAG1/mdqa_v6/output/mysql_data_v1.sql"
    cy = REPO_DIR / "PlanRAG1/mdqa_v6/output/1.cypher"
    world = World(sql, cy)
    mounts = parse_cypher_mounts(cy)
    rules_v1 = load_rules(SCRIPTS_DIR.parents[0] / "output" / "rules_v1.json")
    gen_v1 = FourLevelQAGenerator(world, rules_v1, random.Random(0), mounts)

    scenarios = list(iter_l4_scenarios(world, mounts, legality="any"))
    rows = []
    n_changed = 0
    n_v2_unique = 0
    n_ambiguous = 0
    changed_by_class = Counter()
    ambiguous_by_class = Counter()
    v1_dist = Counter()
    v2_dist = Counter()
    class_change_pairs = Counter()

    for s in scenarios:
        threat = world.equipment[s["threat_id"]]
        distance = s["engagement_distance_km"]
        defender = world.platforms[s["defender_id"]]

        # ---- v1：加权总分（完全复刻 _candidate_l4_options 内的排序语义）----
        mounted = []
        for equip_id, _qty in mounts.get(defender.platform_id, []):
            eq = world.equipment.get(equip_id)
            if eq is not None:
                mounted.append(eq)
        v1_legal = [eq for eq in mounted if can_intercept_target(eq, threat, distance)]
        v1_ranked = [(eq, gen_v1._score_interceptor_candidate(eq, threat, distance)) for eq in v1_legal]
        # v1 取 sorted()[0]：稳定排序下并列时取决于挂载表顺序（v2 明确不允许）
        v1_ranked.sort(key=lambda item: item[1], reverse=True)
        v1_winner = v1_ranked[0][0] if v1_ranked else None
        v1_score = v1_ranked[0][1] if v1_ranked else None

        # ---- v2：严格字典序 + 唯一性判定 ----
        cond = {
            "level": "L4",
            "attacker_platform": {"id": s["attacker_id"]},
            "defender_platform": {"id": s["defender_id"]},
            "main_threat_equipment": {"name": threat.name,
                                      "threat_class": weapon_threat_class(threat)},
            "engagement_distance_km": distance,
        }
        v2 = evaluate_l4(cond, world, mounts)
        v2_winner_id = v2["answer"]["interceptor_id"] if v2["unique"] else None

        threat_class = weapon_threat_class(threat)
        if v2["unique"]:
            n_v2_unique += 1
            v2_dist[v2_winner_id] += 1
        else:
            if v2["rejection_reason"] == "ambiguous_best_candidate":
                n_ambiguous += 1
                ambiguous_by_class[threat_class] += 1
        if v1_winner is not None:
            v1_dist[v1_winner.equip_id] += 1
        changed = (v2["unique"] and v1_winner is not None and v2_winner_id != v1_winner.equip_id)
        if changed:
            n_changed += 1
            changed_by_class[threat_class] += 1
            class_change_pairs[(v1_winner.equip_id, v2_winner_id)] += 1

        rows.append({
            "attacker": s["attacker_id"],
            "defender": s["defender_id"],
            "threat_id": s["threat_id"],
            "threat_class": threat_class,
            "engagement_distance_km": distance,
            "v1_winner_id": v1_winner.equip_id if v1_winner else "",
            "v1_winner_class": interceptor_class(v1_winner) if v1_winner else "",
            "v1_score_total": round(v1_score[0], 6) if v1_score else "",
            "v2_valid": v2["valid"],
            "v2_unique": v2["unique"],
            "v2_winner_id": v2_winner_id or "",
            "v2_winner_class": v2["answer"]["interceptor_class"] if v2["unique"] else "",
            "v2_rejection_reason": v2["rejection_reason"] or "",
            "v2_tied_ids": "|".join(v2["tied_candidate_ids"]),
            "answer_changed": changed,
        })

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = OUT_DIR / "v1_vs_v2_scenarios.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    total = len(scenarios)
    lines = []
    lines.append("# Legacy-v1 vs Benchmark-v2.0 全场景对照（L4）\n")
    lines.append(f"- 知识库: mysql_data_v1.sql + 1.cypher")
    lines.append(f"- 规则: Legacy-v1（加权总分） vs {rule_hash()[:16]}...（v2.0 严格字典序）")
    lines.append(f"- 合法离散场景总数: {total}")
    lines.append(f"- v2 唯一答案: {n_v2_unique} ({n_v2_unique/total:.1%})")
    lines.append(f"- v2 完全并列（拒绝为 ambiguous）: {n_ambiguous} ({n_ambiguous/total:.1%})")
    lines.append(f"- 新旧标准答案不同: {n_changed} ({n_changed/total:.1%})\n")
    lines.append("## 答案变化按威胁类别\n")
    for tc, cnt in changed_by_class.most_common():
        lines.append(f"- `{tc}`: {cnt}")
    lines.append("")
    lines.append("## 并列拒绝按威胁类别\n")
    for tc, cnt in ambiguous_by_class.most_common():
        lines.append(f"- `{tc}`: {cnt}")
    lines.append("")
    lines.append("## v1 → v2 答案变化 Top 组合\n")
    for (v1_id, v2_id), cnt in class_change_pairs.most_common(20):
        lines.append(f"- {v1_id} → {v2_id}: {cnt}")
    lines.append("")
    lines.append("## v1 最优分布 Top10\n")
    for eid, cnt in v1_dist.most_common(10):
        lines.append(f"- {eid}: {cnt} ({cnt/total:.1%})")
    lines.append("")
    lines.append("## v2 最优分布 Top10\n")
    for eid, cnt in v2_dist.most_common(10):
        lines.append(f"- {eid}: {cnt} ({cnt/total:.1%})")
    lines.append("")
    (OUT_DIR / "v1_vs_v2_report.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"\nCSV 明细: {csv_path}")


if __name__ == "__main__":
    main()
