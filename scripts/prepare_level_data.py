#!/usr/bin/env python3
"""
从 four_level_qa.json 拆出 L1-L4 四级训练/验证数据（JSONL 格式）。
每层随机切分 train/valid = 200/50。
"""
import json
import random
import os
from pathlib import Path

random.seed(42)

QA_PATH = Path(__file__).resolve().parent.parent / "PlanRAG1/mdqa_v6/output/four_level_qa.json"
OUT_DIR = Path(__file__).resolve().parent.parent / "data/data_raw"
OUT_DIR.mkdir(parents=True, exist_ok=True)

TRAIN_SIZE = 200
VALID_SIZE = 50

with open(QA_PATH) as f:
    all_data = json.load(f)

# 按层级分组
levels = {"L1": [], "L2": [], "L3": [], "L4": []}
for item in all_data:
    level = item["level"]
    if level in levels:
        levels[level].append(item)

stats = {}
for level, items in sorted(levels.items()):
    random.shuffle(items)
    train = items[:TRAIN_SIZE]
    valid = items[TRAIN_SIZE:TRAIN_SIZE + VALID_SIZE]

    # 写 train
    train_path = OUT_DIR / f"train_{level}.jsonl"
    with open(train_path, "w", encoding="utf-8") as f:
        for item in train:
            f.write(json.dumps({"question_content": item["question"]}, ensure_ascii=False) + "\n")

    # 写 valid
    valid_path = OUT_DIR / f"valid_{level}.jsonl"
    with open(valid_path, "w", encoding="utf-8") as f:
        for item in valid:
            f.write(json.dumps({"question_content": item["question"]}, ensure_ascii=False) + "\n")

    stats[level] = {"train": len(train), "valid": len(valid)}
    print(f"{level}: train={len(train)} valid={len(valid)} → {train_path}\n                  → {valid_path}")

print("\n=== 统计 ===")
for level, s in sorted(stats.items()):
    print(f"  {level}: train={s['train']}, valid={s['valid']}")
print(f"  总计: {sum(s['train']+s['valid'] for s in stats.values())}")
