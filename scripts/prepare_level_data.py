#!/usr/bin/env python3
"""
从 four_level_qa_v1.json 拆出 L1-L4 四级「条件式」训练/验证数据（JSONL）。

每条 JSONL 记录：
    {
        "level": "L4",
        "condition": {...},      # 结构化实体条件（作为 Soft Token 的模型输入）
        "target": "问题文本",      # 要生成的目标问题
        "gold_answer": "答案文本", # 仅用于评测，不进入 Dataset 的模型输入
        "sample_id": "L4_00001",
    }

切分策略：按「实体条件」分组（同一 condition 不会同时出现在 train 和 valid），
避免条件泄漏。分组顺序随机，由 --seed 控制，保证可复现。

与旧版 prepare_level_data.py 的区别：
  - 新增 --qa-path / --out-dir / --seed 参数
  - 输出到 data/conditioned_v1/，不覆盖 data/data_raw/ 的原始实验文件
  - 默认读取 four_level_qa_v1.json（与生成器 --out 默认值一致），修正旧版
    读 four_level_qa.json 的路径不一致问题
"""
import argparse
import json
import random
from pathlib import Path
from typing import Any, Dict, List


REPO_ROOT = Path(__file__).resolve().parent.parent


def condition_key(item: Dict[str, Any]) -> str:
    """把 condition 序列化为稳定字符串，作为分组键（同条件归入同组）。"""
    cond = item.get("condition") or {}
    return json.dumps(cond, ensure_ascii=False, sort_keys=True)


def load_items(qa_path: Path) -> Dict[str, List[Dict[str, Any]]]:
    with open(qa_path, encoding="utf-8") as f:
        data = json.load(f)
    levels: Dict[str, List[Dict[str, Any]]] = {"L1": [], "L2": [], "L3": [], "L4": []}
    for item in data:
        level = item.get("level")
        if level in levels:
            levels[level].append(item)
    return levels


def split_groups(items: List[Dict[str, Any]], rng: random.Random,
                 train_size: int, valid_size: int):
    """按条件分组后切分 train/valid，避免同一条件跨集泄漏。

    同一 condition 的样本整组进入 train 或 valid（不拆分），返回 (train_items, valid_items)。
    分组内样本量通常很小（L4 条件含距离/威胁，多为 1），故 train 规模接近 train_size。
    """
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for item in items:
        groups.setdefault(condition_key(item), []).append(item)

    group_ids = list(groups.keys())
    rng.shuffle(group_ids)

    train_items: List[Dict[str, Any]] = []
    valid_items: List[Dict[str, Any]] = []
    for gid in group_ids:
        batch = groups[gid]
        if len(train_items) < train_size:
            train_items.extend(batch)
        else:
            valid_items.extend(batch)

    return train_items, valid_items


def write_jsonl(path: Path, items: List[Dict[str, Any]], level: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for i, item in enumerate(items, 1):
            record = {
                "level": level,
                "condition": item.get("condition") or {},
                "target": item.get("question", ""),
                "gold_answer": item.get("answer", ""),
                "sample_id": f"{level}_{item.get('question_num', i):05d}",
            }
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="拆分四级条件式训练/验证数据")
    parser.add_argument(
        "--qa-path",
        type=str,
        default=str(REPO_ROOT / "PlanRAG1/mdqa_v6/output/four_level_qa_v1.json"),
        help="四层 QA 的 JSON 文件路径（含 condition/metadata/source_ids）",
    )
    parser.add_argument(
        "--out-dir",
        type=str,
        default=str(REPO_ROOT / "data/conditioned_v1"),
        help="输出目录（默认 data/conditioned_v1，不覆盖 data/data_raw）",
    )
    parser.add_argument("--seed", type=int, default=42, help="随机种子")
    parser.add_argument("--train-size", type=int, default=200, help="每层训练样本数")
    parser.add_argument("--valid-size", type=int, default=50, help="每层验证样本数")
    parser.add_argument("--levels", type=str, default="L1,L2,L3,L4",
                        help="逗号分隔的层级")
    args = parser.parse_args()

    qa_path = Path(args.qa_path)
    if not qa_path.exists():
        raise FileNotFoundError(
            f"QA 文件不存在: {qa_path}\n"
            "请先运行 PlanRAG1/mdqa_v6/scripts/generate_four_level_qa.py 生成 four_level_qa_v1.json。"
        )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)

    all_levels = load_items(qa_path)
    requested = [l.strip().upper() for l in args.levels.split(",") if l.strip()]

    stats = {}
    for level in requested:
        items = all_levels.get(level, [])
        if not items:
            print(f"{level}: 无数据，跳过")
            continue

        train_items, valid_items = split_groups(
            items, rng, args.train_size, args.valid_size
        )

        train_path = out_dir / f"train_{level}.jsonl"
        valid_path = out_dir / f"valid_{level}.jsonl"
        write_jsonl(train_path, train_items, level)
        write_jsonl(valid_path, valid_items, level)

        stats[level] = {"train": len(train_items), "valid": len(valid_items)}
        print(f"{level}: train={len(train_items)} valid={len(valid_items)}")
        print(f"    → {train_path}")
        print(f"    → {valid_path}")

    print("\n=== 统计 ===")
    for level, s in sorted(stats.items()):
        print(f"  {level}: train={s['train']}, valid={s['valid']}")
    if stats:
        total = sum(s["train"] + s["valid"] for s in stats.values())
        print(f"  总计: {total}")


if __name__ == "__main__":
    main()
