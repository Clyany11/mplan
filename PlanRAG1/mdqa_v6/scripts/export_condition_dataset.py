# -*- coding: utf-8 -*-
"""将 four_level_qa 生成器的结构化 condition 导出为 DOMINO 条件式数据集。

背景：10/21 版 four_level_qa.json（1000 条）生成时旧版脚本尚无 condition 概念，
条件字段无法找回；11/9 起新版生成器原生携带 condition，且每层单独跑
（--levels L{X}、seed=42、当前 mysql_data_v1.sql/1.cypher）可逐字复现
output/four_level_qa_L1.json 与 four_level_qa_L4.json（已验证 250/250）。

本脚本按同一约定重新生成 L1-L4 各 250 条，校验 L1/L4 与现有文件一致后，
切分为 每层 测试集 200 + 验证集 50，写入 mdqa_v6/data/：

    test_L1.jsonl ... test_L4.jsonl   (各 200 条)
    valid_L1.jsonl ... valid_L4.jsonl (各 50 条)

记录格式与 data/conditioned_v2 字段兼容：
    {"sample_id", "level", "scenario", "condition", "target", "gold_answer", "source_ids"}

防泄漏规则：condition 完全相同的样本（同组）必须整体落入同一个集合。
metadata 含实际查询结果（可能携带答案信息），一律不导出。
"""
from __future__ import annotations

import json
import random
import sys
from collections import defaultdict
from pathlib import Path

MDQA_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = MDQA_ROOT / "scripts"
OUTPUT_DIR = MDQA_ROOT / "output"
DATA_DIR = MDQA_ROOT / "data"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from generate_four_level_qa import (  # noqa: E402
    FourLevelQAGenerator,
    World,
    load_rules,
    parse_cypher_mounts,
)

PER_LEVEL = 250
TEST_PER_LEVEL = 200
VALID_PER_LEVEL = 50
SEED = 42
LEVELS = ["L1", "L2", "L3", "L4"]


def generate_level(level: str, world: World, rules: dict, mounts: dict) -> list[dict]:
    """每层独立生成：rng 从零开始，与 11/9 官方单层文件约定一致。"""
    rng = random.Random(SEED)
    generator = FourLevelQAGenerator(world, rules, rng, mounts)
    return generator.build_dataset(PER_LEVEL, levels=[level], item_postprocessor=None)


def verify_reproducible(level: str, items: list[dict]) -> None:
    """L1/L4 存在 11/9 官方文件，必须逐字复现，否则中止。"""
    ref_path = OUTPUT_DIR / f"four_level_qa_{level}.json"
    if not ref_path.exists():
        print(f"{level}: 无参考文件（{ref_path.name}），跳过复现校验")
        return
    ref = json.loads(ref_path.read_text(encoding="utf-8"))
    q_ok = sum(a["question"] == b["question"] for a, b in zip(items, ref))
    c_ok = sum(a.get("condition") == b.get("condition") for a, b in zip(items, ref))
    if len(items) != len(ref) or q_ok != len(ref) or c_ok != len(ref):
        raise RuntimeError(
            f"{level} 复现失败: question {q_ok}/{len(ref)}, condition {c_ok}/{len(ref)}。请勿使用本次导出。"
        )
    print(f"{level}: 复现校验通过 ({q_ok}/{len(ref)} question, {c_ok}/{len(ref)} condition)")


def build_records(items: list[dict]) -> list[dict]:
    records = []
    for item in items:
        # 与 conditioned_v2 对齐：condition 首键必须含 "level"（模型输入分布一致）
        condition = {"level": item["level"]}
        condition.update(item.get("condition") or {})
        records.append(
            {
                "level": item["level"],
                "condition": condition,
                "target": item["question"],
                "gold_answer": item["answer"],
                "sample_id": f"MDQA_{item['level']}_{item['question_num']:04d}",
                "scenario": item["scenario"],
                "source_ids": item.get("source_ids") or {},
            }
        )
    return records


def split_no_leak(records: list[dict]) -> tuple[list[dict], list[dict]]:
    """同 condition 组整体进同一集合；用子集和划分使 test 恰 200 / valid 恰 50。

    组大小总和分析：从组大小里找和恰为 VALID_PER_LEVEL(50) 的组子集作验证集，
    其余组（和恰为 200）作测试集。无解时回退为按序贪心整组填充并告警。
    """
    group_of: dict[str, int] = {}
    groups: list[list[dict]] = []
    for rec in records:
        key = json.dumps(rec["condition"], ensure_ascii=False, sort_keys=True)
        gid = group_of.setdefault(key, len(groups))
        if gid == len(groups):
            groups.append([])
        groups[gid].append(rec)

    sizes = [len(g) for g in groups]
    total = sum(sizes)
    if total != len(records):
        raise RuntimeError("组划分不一致，内部错误")

    # 子集和 DP：找和恰为 50 的组子集
    target = VALID_PER_LEVEL
    reachable: dict[int, list[int]] = {0: []}
    for idx, s in enumerate(sizes):
        for cur in list(reachable):
            nxt = cur + s
            if nxt <= target and nxt not in reachable:
                reachable[nxt] = reachable[cur] + [idx]
    valid_ids = set(reachable.get(target, [-1]))

    test: list[dict] = []
    valid: list[dict] = []
    if valid_ids != {-1}:
        for idx, g in enumerate(groups):
            (valid if idx in valid_ids else test).extend(g)
    else:  # 回退：按序贪心整组填充
        print(f"警告: 本层组大小无法子集和出恰 {target} 条验证集，回退贪心整组填充（数量可能偏离 200/50）")
        for g in groups:
            if len(test) < TEST_PER_LEVEL:
                test.extend(g)
            else:
                valid.extend(g)

    test.sort(key=lambda r: r["sample_id"])
    valid.sort(key=lambda r: r["sample_id"])
    if len(test) != TEST_PER_LEVEL or len(valid) != VALID_PER_LEVEL:
        print(f"警告: 切分数量偏离 test={len(test)} valid={len(valid)}（目标 {TEST_PER_LEVEL}/{VALID_PER_LEVEL}）")
    return test, valid


def main() -> None:
    world = World(OUTPUT_DIR / "mysql_data_v1.sql", OUTPUT_DIR / "1.cypher")
    rules = load_rules(OUTPUT_DIR / "rules_v1.json")  # 不存在则回退内置默认规则
    mounts = parse_cypher_mounts(OUTPUT_DIR / "1.cypher")
    if not mounts:
        raise RuntimeError("1.cypher 中未找到 :MOUNTS 关系，请先运行 sync_loadout_to_neo4j.py")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    dup_report = []
    for level in LEVELS:
        items = generate_level(level, world, rules, mounts)
        verify_reproducible(level, items)
        records = build_records(items)

        cond_keys = [json.dumps(r["condition"], ensure_ascii=False, sort_keys=True) for r in records]
        n_dup = len(cond_keys) - len(set(cond_keys))
        dup_report.append(f"{level}: 重复 condition 组样本 {n_dup}")

        test, valid = split_no_leak(records)
        for split_name, split_records in (("test", test), ("valid", valid)):
            out = DATA_DIR / f"{split_name}_{level}.jsonl"
            with out.open("w", encoding="utf-8") as f:
                for rec in split_records:
                    # 不用 sort_keys：保持与 conditioned_v2 相同的自然键序
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(f"写出 {out} ({len(split_records)} 条)")
    print("condition 重复统计 ->", "; ".join(dup_report))


if __name__ == "__main__":
    main()
