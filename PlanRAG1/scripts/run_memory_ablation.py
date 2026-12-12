#!/usr/bin/env python3
"""配对消融：同一批未见题上比较"注入 / 不注入"深层经验。

- 只用未被反思消费过的题（排除 episodes.jsonl 中已出现的 question_id），
  避免测试集与经验积累集重叠。
- 两臂共用同一份深层记忆快照；测试运行不写 episode（record_episode=False），
  不触发反思，防止实验本身污染记忆库。
- 逐题配对，输出每题的判定结果与检索到的 memory_id。

用法:
  python scripts/run_memory_ablation.py --dry-run
  python scripts/run_memory_ablation.py --limit 8 --seed 42
"""

import argparse
import json
import os
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.chdir(ROOT)

from app_runner import _load_v3_questions_by_level, run_planrag  # noqa: E402
from memory.episode_store import EpisodeStore  # noqa: E402


def build_split(level: str, limit: int, seed: int, exclude_seen: bool):
    questions = _load_v3_questions_by_level(True).get(level.upper()) or []
    if not questions:
        raise SystemExit(f"数据集中没有 level={level} 的题目")
    seen = set()
    if exclude_seen:
        seen = {
            str(item.get("question_id")) for item in EpisodeStore().load()
        }
    pool = [item for item in questions if str(item.get("question_id")) not in seen]
    random.Random(seed).shuffle(pool)
    selected = pool[:limit] if limit > 0 else pool
    return selected, len(pool), len(seen)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--level", default="L2")
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--model", default="deepseek-v4-flash")
    parser.add_argument("--model-method", default="openai")
    parser.add_argument("--config-path", default=str(ROOT / "config.json"))
    parser.add_argument("--include-seen", action="store_true",
                        help="不排除已在 episodes.jsonl 中出现过的题（默认排除）")
    parser.add_argument("--dry-run", action="store_true", help="只打印划分，不调用模型")
    args = parser.parse_args()

    selected, pool_size, seen_count = build_split(
        args.level, args.limit, args.seed, not args.include_seen,
    )
    print(f"level={args.level} 可选 {pool_size} 题（已排除 {seen_count} 题），本次 {len(selected)} 题")
    for index, item in enumerate(selected, start=1):
        print(f"  {index}. {item['question_id']}")
    if args.dry_run:
        return
    if not selected:
        raise SystemExit("没有可用的测试题")

    out_path = ROOT / "run_logs" / f"memory_ablation_{time.strftime('%Y%m%d_%H%M%S')}.jsonl"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"结果写入 {out_path}")

    rows = []
    with out_path.open("w", encoding="utf-8") as sink:
        for index, item in enumerate(selected, start=1):
            qid = str(item["question_id"])
            for arm in ("no_memory", "with_memory"):
                started = time.time()
                print(f"[{index}/{len(selected)}] {qid} arm={arm}", flush=True)
                try:
                    result = run_planrag(
                        technique="PlanRAG_multi_memory",
                        scenario=args.level,
                        question_num=int(item.get("question_num") or index),
                        question=item.get("question"),
                        question_id=qid,
                        model=args.model,
                        model_method=args.model_method,
                        config_path=args.config_path,
                        dynamic_memory=True,
                        judge_with_gold=True,
                        record_episode=False,
                        use_deep_memory=(arm == "with_memory"),
                    )
                    verdict = result.get("verdict") or {}
                    row = {
                        "question_id": qid,
                        "level": args.level,
                        "arm": arm,
                        "verdict": verdict.get("verdict"),
                        "judge_reason": verdict.get("reason"),
                        "deep_memory_ids": result.get("deep_memory_ids") or [],
                        "answer": result.get("answer"),
                        "elapsed_s": round(time.time() - started, 1),
                    }
                except Exception as exc:  # 单题失败不打断整轮
                    row = {
                        "question_id": qid,
                        "level": args.level,
                        "arm": arm,
                        "verdict": "error",
                        "judge_reason": f"{type(exc).__name__}: {exc}",
                        "deep_memory_ids": [],
                        "answer": "",
                        "elapsed_s": round(time.time() - started, 1),
                    }
                    print(f"  !! 失败: {row['judge_reason']}", flush=True)
                sink.write(json.dumps(row, ensure_ascii=False) + "\n")
                sink.flush()
                rows.append(row)
                print(f"  -> verdict={row['verdict']} memories={len(row['deep_memory_ids'])}", flush=True)

    summarize(rows, out_path)


def summarize(rows, out_path: Path) -> None:
    by_arm = {}
    by_question = {}
    for row in rows:
        by_arm.setdefault(row["arm"], []).append(row)
        by_question.setdefault(row["question_id"], {})[row["arm"]] = row["verdict"]

    print("\n===== 汇总 =====")
    for arm, items in by_arm.items():
        correct = sum(1 for item in items if item["verdict"] == "correct")
        wrong = sum(1 for item in items if item["verdict"] == "incorrect")
        other = len(items) - correct - wrong
        total = correct + wrong
        acc = f"{correct / total:.1%}" if total else "n/a"
        print(f"{arm}: correct={correct} incorrect={wrong} other={other} 准确率={acc}")

    pairs = {
        "both_correct": 0, "only_with": 0, "only_without": 0, "both_wrong": 0, "incomplete": 0,
    }
    for qid, arms in by_question.items():
        with_v = arms.get("with_memory")
        without_v = arms.get("no_memory")
        if with_v not in {"correct", "incorrect"} or without_v not in {"correct", "incorrect"}:
            pairs["incomplete"] += 1
        elif with_v == "correct" and without_v == "correct":
            pairs["both_correct"] += 1
        elif with_v == "correct":
            pairs["only_with"] += 1
        elif without_v == "correct":
            pairs["only_without"] += 1
        else:
            pairs["both_wrong"] += 1
    print(f"配对: {pairs}")
    print(f"明细: {out_path}")


if __name__ == "__main__":
    main()
