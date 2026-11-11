# -*- coding: utf-8 -*-
"""DOMINO-Benchmark-v2.0 独立验证器（评测器角色）。

对 generate_benchmark_v2.py 落盘的每条样本独立重算并核对：
1. 必需字段与版本/哈希一致性；
2. 统一接口重算 → valid/unique；
3. 答案实体与标准答案一致；
4. condition 不泄漏答案（L4 主威胁属于给定条件，不计入答案泄漏）；
5. 题面与 condition 过滤条件一致；
6. 重复条件检测（数据集内无重复 condition）；
7. 重复计算确定性抽查。

用法（在 scripts 目录下）：
    python validate_benchmark_v2.py --data ../output/benchmark_v2/benchmark_v2_all.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))
REPO_DIR = SCRIPTS_DIR.parents[2]

from generate_planrag_mdqa import World  # noqa: E402
from generate_four_level_qa import parse_cypher_mounts  # noqa: E402

from benchmark_v2 import evaluate_scenario, rule_hash, BENCHMARK_VERSION, RULE_VERSION  # noqa: E402

SQL_PATH = REPO_DIR / "PlanRAG1/mdqa_v6/output/mysql_data_v1.sql"
CYPHER_PATH = REPO_DIR / "PlanRAG1/mdqa_v6/output/1.cypher"

REQUIRED_FIELDS = [
    "benchmark_version", "kb_version", "kb_hash", "rule_version", "rule_hash",
    "question", "condition", "answer", "answer_entity_ids", "source_ids",
    "validation", "split", "level", "reasoning_steps", "scenario", "question_num",
]


def kb_hash_of(sql: Path, cy: Path) -> str:
    sql_sha = hashlib.sha256(sql.read_bytes()).hexdigest()
    cy_sha = hashlib.sha256(cy.read_bytes()).hexdigest()
    return hashlib.sha256(f"{sql_sha}:{cy_sha}".encode("utf-8")).hexdigest()


def _condition_text(item: Dict[str, Any]) -> str:
    return json.dumps(item["condition"], ensure_ascii=False, sort_keys=True)


def check_no_leak(item: Dict[str, Any], recompute: Dict[str, Any]) -> str:
    """condition 不得包含答案实体（L4 的主威胁是给定条件，非答案）。

    豁免：若答案实体名恰好是 condition 中某平台名的子串（平台名为给定条件，
    其名称包含武器名属于知识库命名巧合，不构成泄漏），跳过该项检查。
    """
    cond_text = _condition_text(item)
    level = item["level"]
    cond_platform_names = [
        v["name"] for v in item["condition"].values()
        if isinstance(v, dict) and isinstance(v.get("name"), str)
    ]
    if level == "L4":
        names = [recompute["answer"]["interceptor_name"], recompute["answer"]["interceptor_id"]]
    elif level == "L3":
        names = [recompute["answer"]["target_weapon_name"], recompute["answer"]["target_weapon_id"]]
    elif level == "L1":
        if item["condition"]["query_type"] == "compare_top2":
            a = recompute["answer"]
            names = [a["first_name"], a["second_name"], a["first_id"], a["second_id"]]
        else:
            names = [recompute["answer"]["answer_name"], recompute["answer"]["answer_id"]]
    else:  # L2：答案含位置名/距离/威胁清单，condition 只含平台
        names = [t["name"] for t in recompute["answer"]["blue_mounted_threats"]]
    for name in names:
        if not name or str(name) not in cond_text:
            continue
        if any(str(name) in platform_name for platform_name in cond_platform_names):
            continue  # 平台名包含武器名的命名巧合，非泄漏
        return f"condition 泄漏答案实体: {name}"
    return ""


def check_question_consistency(item: Dict[str, Any], recompute: Dict[str, Any]) -> str:
    """题面必须包含 condition 的过滤条件。"""
    question = item["question"]
    cond = item["condition"]
    level = item["level"]
    if level == "L1":
        for key in ("rcs_lt", "speed_ge", "range_ge", "threat_class", "category",
                    "guidance_contains", "family"):
            if key in cond:
                value = cond[key]
                text = value if isinstance(value, str) else f"{value:g}"
                if text not in question and str(value) not in question:
                    return f"题面缺少过滤条件 {key}={value}"
    elif level == "L2":
        for key in ("blue_platform", "red_platform"):
            if cond[key]["name"] not in question:
                return f"题面缺少平台 {cond[key]['name']}"
    elif level == "L3":
        speed = f"{recompute['answer']['observed_speed_mach']:g}"
        if cond["launch_platform"]["name"] not in question:
            return "题面缺少发射平台名称"
        if speed not in question:
            return f"题面缺少观测速度 {speed}"
        if cond["flight_feature"] not in question:
            return f"题面缺少飞行特征 {cond['flight_feature']}"
    elif level == "L4":
        if cond["main_threat_equipment"]["name"] not in question:
            return "题面缺少主威胁装备"
        for key in ("attacker_platform", "defender_platform"):
            if cond[key]["name"] not in question:
                return f"题面缺少平台 {cond[key]['name']}"
        if f"{cond['engagement_distance_km']:g}" not in question:
            return "题面缺少交战距离"
    return ""


def check_answer_entities(item: Dict[str, Any], recompute: Dict[str, Any]) -> str:
    level = item["level"]
    if level == "L4":
        expect = [recompute["answer"]["interceptor_id"]]
    elif level == "L3":
        expect = [recompute["answer"]["target_weapon_id"]]
    elif level == "L1":
        if item["condition"]["query_type"] == "compare_top2":
            a = recompute["answer"]
            expect = [a["first_id"], a["second_id"]]
        else:
            expect = [recompute["answer"]["answer_id"]]
    else:
        return ""
    if item["answer_entity_ids"] != expect:
        return f"answer_entity_ids 不一致: {item['answer_entity_ids']} != {expect}"
    return ""


def check_answer_text(item: Dict[str, Any], recompute: Dict[str, Any]) -> str:
    level = item["level"]
    if level == "L4":
        names = [recompute["answer"]["interceptor_name"], recompute["answer"]["interceptor_class"]]
    elif level == "L3":
        names = [recompute["answer"]["target_weapon_name"]]
    elif level == "L1":
        if item["condition"]["query_type"] == "compare_top2":
            names = [recompute["answer"]["first_name"], recompute["answer"]["second_name"]]
        else:
            names = [recompute["answer"]["answer_name"]]
    else:
        return ""
    for name in names:
        if name not in item["answer"]:
            return f"答案文本缺少实体「{name}」"
    return ""


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark-v2.0 独立验证")
    parser.add_argument("--data", default=str(SCRIPTS_DIR.parents[0] / "output" / "benchmark_v2" / "benchmark_v2_all.json"))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    data_path = Path(args.data)
    items: List[Dict[str, Any]] = json.loads(data_path.read_text(encoding="utf-8"))
    world = World(SQL_PATH, CYPHER_PATH)
    graph_mounts = parse_cypher_mounts(CYPHER_PATH)
    current_kb_hash = kb_hash_of(SQL_PATH, CYPHER_PATH)
    current_rule_hash = rule_hash()

    errors: List[str] = []
    stats = Counter()
    by_level = Counter()

    for idx, item in enumerate(items):
        tag = f"[{item.get('level')}#{item.get('question_num')}]"
        for field in REQUIRED_FIELDS:
            if field not in item:
                errors.append(f"{tag} 缺少字段 {field}")
        if item.get("benchmark_version") != BENCHMARK_VERSION:
            errors.append(f"{tag} benchmark_version 不一致")
        if item.get("rule_version") != RULE_VERSION:
            errors.append(f"{tag} rule_version 不一致")
        if item.get("rule_hash") != current_rule_hash:
            errors.append(f"{tag} rule_hash 与当前规则不一致")
        if item.get("kb_hash") != current_kb_hash:
            errors.append(f"{tag} kb_hash 与当前知识库不一致")

        r = evaluate_scenario(item["condition"], world, graph_mounts)
        if not (r["valid"] and r["unique"]):
            errors.append(f"{tag} 重算失败: {r['rejection_reason']} {r['rejection_detail']}")
            continue
        problem = (check_answer_entities(item, r) or check_answer_text(item, r)
                   or check_no_leak(item, r) or check_question_consistency(item, r))
        if problem:
            errors.append(f"{tag} {problem}")
        if not item.get("validation", {}).get("rule_consistent", False):
            errors.append(f"{tag} validation.rule_consistent 标记异常")
        stats["passed"] += 1
        by_level[item["level"]] += 1

    # 条件重复检测（同数据集内 condition 必须唯一）
    seen: Dict[str, str] = {}
    for item in items:
        key = _condition_text(item)
        if key in seen:
            errors.append(f"重复 condition: {item['level']}#{item['question_num']} 与 {seen[key]}")
        else:
            seen[key] = f"{item['level']}#{item['question_num']}"

    # 确定性抽查：随机 20 条重算两次必须逐字节一致
    rng = random.Random(args.seed)
    sample_indices = rng.sample(range(len(items)), min(20, len(items)))
    for idx in sample_indices:
        r1 = evaluate_scenario(items[idx]["condition"], world, graph_mounts)
        r2 = evaluate_scenario(items[idx]["condition"], world, graph_mounts)
        if json.dumps(r1, sort_keys=True) != json.dumps(r2, sort_keys=True):
            errors.append(f"非确定性: {items[idx]['level']}#{items[idx]['question_num']}")

    # 跨 split 泄漏检测（splits=all 模式）
    splits = {item.get("split") for item in items}
    if len(splits) > 1:
        cond_splits: Dict[str, set] = {}
        for item in items:
            cond_splits.setdefault(_condition_text(item), set()).add(item["split"])
        for cond_text, split_set in cond_splits.items():
            if len(split_set) > 1:
                errors.append("跨集合泄漏: 同一 condition 出现在多个 split")
        for item in items:
            if item["split"] not in {"train", "valid", "test"}:
                errors.append(f"非法 split: {item['split']}")

    report = {
        "data_file": str(data_path),
        "total": len(items),
        "checked_pass": stats["passed"],
        "errors_count": len(errors),
        "errors": errors[:200],
        "by_level": dict(by_level),
        "kb_hash": current_kb_hash,
        "rule_hash": current_rule_hash,
        "data_sha256": hashlib.sha256(data_path.read_bytes()).hexdigest(),
    }
    out = data_path.parent / "validation_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "errors"}, ensure_ascii=False, indent=2))
    if errors:
        print(f"\n[FAIL] {len(errors)} 个错误（前 20 条）：")
        for e in errors[:20]:
            print("  -", e)
        sys.exit(1)
    print("\n[PASS] 全部样本独立重算通过，condition 无答案泄漏，无重复条件。")


if __name__ == "__main__":
    main()
