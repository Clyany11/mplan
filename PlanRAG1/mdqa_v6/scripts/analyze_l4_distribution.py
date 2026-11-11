#!/usr/bin/env python3
"""统计 L4 决策规则下全部合法场景的最优拦截武器分布。

只读分析，不改生成器、不改数据、不改规则、不做答案均衡。

复现口径与 generate_four_level_qa.py 保持一致：
  - 攻击/防御平台筛选条件 == _candidate_l4_options()
  - 候选交战距离 == _engagement_distance_options()
  - 评分 == _score_interceptor_candidate()（原样调用）
  - 选最优 == sorted(..., reverse=True)[0]
  - 并列同分显式记录，不静默忽略

输出：
  mdqa_v6/output/l4_distribution_analysis/
    ├── report.md
    ├── stat_A_all_scenarios.csv
    ├── stat_B_first_legal_distance.csv
    ├── stat_C_generator_sim.csv
    └── stat_D_existing_dataset.csv

用法：
    python PlanRAG1/mdqa_v6/scripts/analyze_l4_distribution.py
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

OUTPUT_DIR = SCRIPT_DIR.parent / "output" / "l4_distribution_analysis"


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _score(generator: FourLevelQAGenerator, eq, threat, distance_km) -> Tuple[float, ...]:
    return generator._score_interceptor_candidate(eq, threat, distance_km)


def best_interceptor(
    generator: FourLevelQAGenerator,
    defender,
    threat,
    distance_km,
) -> Tuple[Optional[Any], List[Any]]:
    """返回 (最优武器, 同分并列武器列表)。无合法武器时返回 (None, [])。"""
    interceptors = [
        eq for eq in generator.get_graph_mounted_equipment(defender.platform_id)
        if is_air_defense(eq)
    ]
    legal = [eq for eq in interceptors if can_intercept_target(eq, threat, distance_km)]
    if not legal:
        return None, []
    ranked = sorted(legal, key=lambda eq: _score(generator, eq, threat, distance_km), reverse=True)
    best = ranked[0]
    best_score = _score(generator, best, threat, distance_km)
    tied = [eq for eq in ranked if _score(generator, eq, threat, distance_km) == best_score]
    return best, tied


def build_generator(args) -> FourLevelQAGenerator:
    sql = Path(args.sql)
    cypher = Path(args.cypher)
    rules_path = Path(args.rules)
    world = World(sql, cypher)
    rules = load_rules(rules_path)
    graph_mounts = parse_cypher_mounts(cypher)
    rng = random.Random(args.seed)
    return FourLevelQAGenerator(world, rules, rng, graph_mounts)


def _attackers(generator: FourLevelQAGenerator) -> List[Any]:
    return [
        p for p in generator.world.platforms.values()
        if p.faction == "蓝方"
        and any(generator._candidate_threats_for_platform(p.platform_id))
    ]


def _defenders(generator: FourLevelQAGenerator) -> List[Any]:
    return [
        p for p in generator.world.platforms.values()
        if p.faction == "红方"
        and any(is_air_defense(eq) for eq in generator.get_graph_mounted_equipment(p.platform_id))
    ]


def scenario_row(
    attacker, defender, threat, platform_distance, engagement_distance,
    best, tied,
) -> Dict[str, Any]:
    return {
        "attacker_id": attacker.platform_id,
        "attacker_name": attacker.name,
        "defender_id": defender.platform_id,
        "defender_name": defender.name,
        "threat_id": threat.equip_id,
        "threat_name": threat.name,
        "threat_class": weapon_threat_class(threat),
        "platform_distance_km": round(platform_distance, 1),
        "engagement_distance_km": engagement_distance,
        "best_equip_id": best.equip_id if best is not None else "",
        "best_name": best.name if best is not None else "",
        "best_class": interceptor_class(best) if best is not None else "",
        "best_score": round(_score_fallback(best), 4) if best is not None else "",
        "tied_count": len(tied),
        "tied_ids": "|".join(e.equip_id for e in tied),
    }


def _score_fallback(eq) -> float:
    return 0.0


def _best_total_score(generator, eq, threat, distance_km) -> float:
    return _score(generator, eq, threat, distance_km)[0]


# ---------------------------------------------------------------------------
# 统计 A：全部合法离散场景（不 break，遍历每个候选距离）
# ---------------------------------------------------------------------------

def stat_A(generator: FourLevelQAGenerator) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    no_legal: List[Dict[str, Any]] = []
    for attacker in _attackers(generator):
        threats = generator._candidate_threats_for_platform(attacker.platform_id)
        for defender in _defenders(generator):
            pd = generator.world.get_distance_between_platforms(attacker.platform_id, defender.platform_id)
            if pd is None:
                continue
            for threat in threats:
                distances = generator._engagement_distance_options(threat, pd)
                for dist in distances:
                    best, tied = best_interceptor(generator, defender, threat, dist)
                    if best is None:
                        no_legal.append({
                            "attacker_id": attacker.platform_id,
                            "defender_id": defender.platform_id,
                            "threat_id": threat.equip_id,
                            "threat_class": weapon_threat_class(threat),
                            "distance_km": dist,
                        })
                        continue
                    rows.append(scenario_row(
                        attacker, defender, threat, pd, dist, best, tied,
                    ))
    return rows


# ---------------------------------------------------------------------------
# 统计 B：复现 break（每个 attacker/defender/threat 只保留第一个合法距离）
# ---------------------------------------------------------------------------

def stat_B(generator: FourLevelQAGenerator) -> List[Dict[str, Any]]:
    """直接复现 _candidate_l4_options() 的 break：每个组合只取第一个有合法拦截器的距离。"""
    rows: List[Dict[str, Any]] = []
    for attacker in _attackers(generator):
        threats = generator._candidate_threats_for_platform(attacker.platform_id)
        for defender in _defenders(generator):
            pd = generator.world.get_distance_between_platforms(attacker.platform_id, defender.platform_id)
            if pd is None:
                continue
            for threat in threats:
                for dist in generator._engagement_distance_options(threat, pd):
                    best, tied = best_interceptor(generator, defender, threat, dist)
                    if best is None:
                        continue
                    rows.append(scenario_row(
                        attacker, defender, threat, pd, dist, best, tied,
                    ))
                    break  # 关键：第一个合法距离即停
    return rows


# ---------------------------------------------------------------------------
# 统计 C：模拟当前生成器（固定 seed + 缓存 options + l4_threat_counts）
# ---------------------------------------------------------------------------

def stat_C(generator: FourLevelQAGenerator, n: int) -> List[Dict[str, Any]]:
    cached_options = generator._candidate_l4_options()
    # monkey-patch：让 generate_l4_wta 内部复用缓存（_candidate_l4_options 本身确定性，
    # 缓存只是避免重复枚举；不改原文件，不改评分）
    generator._candidate_l4_options = lambda: cached_options
    rows: List[Dict[str, Any]] = []
    produced = 0
    guard = 0
    while produced < n and guard < n * 100:
        guard += 1
        item = generator.generate_l4_wta(produced + 1)
        if item is None:
            continue
        md = item.get("metadata", {})
        cond = item.get("condition", {})
        threat_eq = cond.get("main_threat_equipment", {})
        rows.append({
            "threat_class": threat_eq.get("threat_class", ""),
            "best_equip_id": item.get("source_ids", {}).get("interceptor_equipment_id", ""),
            "best_name": md.get("best_interceptor", ""),
            "best_class": md.get("interceptor_class", ""),
            "engagement_distance_km": cond.get("engagement_distance_km", ""),
        })
        produced += 1
    return rows


# ---------------------------------------------------------------------------
# 统计 D：已有数据集
# ---------------------------------------------------------------------------

def stat_D(dataset_path: Optional[Path]) -> Optional[List[Dict[str, Any]]]:
    if dataset_path is None or not dataset_path.exists():
        return None
    data = json.loads(dataset_path.read_text(encoding="utf-8"))
    rows = []
    for item in data:
        if item.get("level") != "L4":
            continue
        md = item.get("metadata", {})
        cond = item.get("condition", {})
        threat_eq = cond.get("main_threat_equipment", {})
        rows.append({
            "threat_class": threat_eq.get("threat_class", ""),
            "best_equip_id": item.get("source_ids", {}).get("interceptor_equipment_id", ""),
            "best_name": md.get("best_interceptor", ""),
            "best_class": md.get("interceptor_class", ""),
            "engagement_distance_km": cond.get("engagement_distance_km", ""),
        })
    return rows


# ---------------------------------------------------------------------------
# 统计输出辅助
# ---------------------------------------------------------------------------

def _counter_pct(counter: Counter) -> List[str]:
    total = sum(counter.values())
    lines = []
    for k, v in counter.most_common():
        lines.append(f"- `{k}`: {v} ({v / total * 100:.1f}%)" if total else f"- `{k}`: {v}")
    return lines


def _write_csv(path: Path, rows: List[Dict[str, Any]], fieldnames: List[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _distribution_summary(rows: List[Dict[str, Any]], key: str) -> Counter:
    return Counter(r.get(key, "") for r in rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="统计 L4 最优拦截武器分布")
    parser.add_argument("--sql", default=str(SCRIPT_DIR.parent / "output" / "mysql_data_v1.sql"))
    parser.add_argument("--cypher", default=str(SCRIPT_DIR.parent / "output" / "1.cypher"))
    parser.add_argument("--rules", default=str(SCRIPT_DIR.parent / "output" / "rules_v1.json"))
    parser.add_argument("--dataset", default=None,
                        help="已有数据集路径（默认自动探测 four_level_qa_v1.json / four_level_qa_L4.json）")
    parser.add_argument("--sim-n", type=int, default=5000, help="统计 C 的模拟条数")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    generator = build_generator(args)

    print("枚举统计 A（全部合法离散场景）...")
    rows_A = stat_A(generator)

    print("枚举统计 B（复现 break 采样）...")
    rows_B = stat_B(generator)

    print("模拟统计 C（生成器 5000 条）...")
    rows_C = stat_C(generator, args.sim_n)

    # 统计 D：自动探测数据集
    dataset_path = Path(args.dataset) if args.dataset else None
    if dataset_path is None:
        out = SCRIPT_DIR.parent / "output"
        for cand in ["four_level_qa_v1.json", "four_level_qa_L4.json"]:
            p = out / cand
            if p.exists():
                dataset_path = p
                break
    rows_D = stat_D(dataset_path)

    # ---- 写 CSV ----
    fieldnames = ["attacker_id", "attacker_name", "defender_id", "defender_name",
                  "threat_id", "threat_name", "threat_class",
                  "platform_distance_km", "engagement_distance_km",
                  "best_equip_id", "best_name", "best_class", "best_score",
                  "tied_count", "tied_ids"]
    _write_csv(OUTPUT_DIR / "stat_A_all_scenarios.csv", rows_A, fieldnames)
    _write_csv(OUTPUT_DIR / "stat_B_first_legal_distance.csv", rows_B, fieldnames)

    c_fields = ["threat_class", "best_equip_id", "best_name", "best_class", "engagement_distance_km"]
    _write_csv(OUTPUT_DIR / "stat_C_generator_sim.csv", rows_C, c_fields)
    if rows_D is not None:
        _write_csv(OUTPUT_DIR / "stat_D_existing_dataset.csv", rows_D, c_fields)

    # ---- 生成报告 ----
    report_lines: List[str] = []
    report_lines.append("# L4 最优拦截武器分布分析\n")
    report_lines.append("> 只读分析，未修改生成器 / 数据 / 规则 / 评分 / 可拦截判定。\n")

    def dist_block(title, counter):
        report_lines.append(f"## {title}\n")
        if not counter:
            report_lines.append("（无数据）\n")
            return
        total = sum(counter.values())
        report_lines.append(f"合计 {total} 条。\n")
        for k, v in counter.most_common():
            report_lines.append(f"- `{k}`: {v} ({v / total * 100:.1f}%)")
        report_lines.append("")

    # --- 统计 A ---
    report_lines.append("## 统计 A：全部合法离散场景\n")
    report_lines.append(f"- 合法场景总数：{len(rows_A)}\n")
    dist_block("A.1 按 threat_class", _distribution_summary(rows_A, "threat_class"))
    dist_block("A.2 按 interceptor_class", _distribution_summary(rows_A, "best_class"))
    dist_block("A.3 按 best_equip_id", _distribution_summary(rows_A, "best_equip_id"))
    dist_block("A.4 按 best_name", _distribution_summary(rows_A, "best_name"))

    # 交叉表 threat_class × interceptor_class
    cross = Counter((r["threat_class"], r["best_class"]) for r in rows_A)
    report_lines.append("### A.5 threat_class × interceptor_class 交叉表\n")
    tc_list = sorted({r["threat_class"] for r in rows_A})
    ic_list = sorted({r["best_class"] for r in rows_A})
    header = "| threat_class \\ interceptor_class | " + " | ".join(ic_list) + " |"
    report_lines.append(header)
    report_lines.append("|---" * (len(ic_list) + 1) + "|")
    for tc in tc_list:
        cells = [str(cross.get((tc, ic), 0)) for ic in ic_list]
        report_lines.append(f"| {tc} | " + " | ".join(cells) + " |")
    report_lines.append("")

    # 距离分桶
    def bucket(d):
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
    dist_bucket = Counter(bucket(r["engagement_distance_km"]) for r in rows_A)
    dist_block("A.6 交战距离分桶", dist_bucket)

    # 每个 attacker/defender/threat 组合的合法距离数量
    combo_dist = Counter((r["attacker_id"], r["defender_id"], r["threat_id"]) for r in rows_A)
    combo_count_dist = Counter(combo_dist.values())
    report_lines.append("### A.7 每个 attacker/defender/threat 组合的合法距离数量分布\n")
    for k in sorted(combo_count_dist):
        report_lines.append(f"- {k} 个合法距离: {combo_count_dist[k]} 个组合")
    report_lines.append("")

    # 同分候选
    tied_dist = Counter(r["tied_count"] for r in rows_A)
    report_lines.append("### A.8 同分最优候选数量分布\n")
    for k in sorted(tied_dist):
        report_lines.append(f"- 同分候选数 = {k}: {tied_dist[k]} 个场景")
    report_lines.append("")

    # --- 统计 B ---
    report_lines.append("## 统计 B：复现 break 采样（每个组合只取第一个合法距离）\n")
    report_lines.append(f"- 场景总数：{len(rows_B)}\n")
    dist_block("B.1 按 interceptor_class", _distribution_summary(rows_B, "best_class"))
    dist_block("B.2 按 best_equip_id", _distribution_summary(rows_B, "best_equip_id"))

    # --- 统计 C ---
    report_lines.append(f"## 统计 C：模拟当前生成器（{len(rows_C)} 条，seed={args.seed}）\n")
    dist_block("C.1 按 threat_class", _distribution_summary(rows_C, "threat_class"))
    dist_block("C.2 按 interceptor_class", _distribution_summary(rows_C, "best_class"))
    dist_block("C.3 按 best_equip_id", _distribution_summary(rows_C, "best_equip_id"))

    # --- 统计 D ---
    if rows_D is not None:
        report_lines.append(f"## 统计 D：已有数据集（{dataset_path.name}，{len(rows_D)} 条 L4）\n")
        dist_block("D.1 按 threat_class", _distribution_summary(rows_D, "threat_class"))
        dist_block("D.2 按 interceptor_class", _distribution_summary(rows_D, "best_class"))
        dist_block("D.3 按 best_equip_id", _distribution_summary(rows_D, "best_equip_id"))
    else:
        report_lines.append("## 统计 D：已有数据集\n")
        report_lines.append("（未找到 four_level_qa_v1.json 或 four_level_qa_L4.json，跳过）\n")

    # 写报告
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "report.md").write_text("\n".join(report_lines), encoding="utf-8")

    print("\n=== 快速汇总 ===")
    print(f"A 合法场景: {len(rows_A)}")
    print(f"B break场景: {len(rows_B)}")
    print(f"C 模拟: {len(rows_C)}")
    print(f"D 数据集: {len(rows_D) if rows_D is not None else 0}")
    print(f"\n输出目录: {OUTPUT_DIR}")
    for f in sorted(OUTPUT_DIR.glob("*")):
        print(f"  - {f.name}")


if __name__ == "__main__":
    main()
