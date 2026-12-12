#!/usr/bin/env python3
"""Run PlanRAG_multi_memory without dynamic working memory (raw-history baseline).

Each prompt receives the full raw observation history instead of selectively
retrieved WorkingMemory. Audit records (observations/evidence/context traces)
are still kept. Use ``--with-dynamic-memory`` to run the same questions with
dynamic memory as a paired control.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.chdir(ROOT)

from app_runner import _load_v3_questions_by_level, run_planrag


def _select_questions(level: str, question_ids: list[str], limit: int) -> list[dict]:
    by_level = _load_v3_questions_by_level(False)
    if question_ids:
        wanted = set(question_ids)
        selected = [
            item for bucket in by_level.values() for item in bucket
            if item.get("question_id") in wanted
        ]
        missing = sorted(wanted - {item["question_id"] for item in selected})
        if missing:
            raise SystemExit(f"未找到 question_id: {', '.join(missing)}")
        return selected
    bucket = by_level.get(level.strip().upper())
    if not bucket:
        raise SystemExit(f"V3 数据集中没有 level={level} 的题目")
    return bucket[:limit] if limit > 0 else bucket


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--level", default="L2", help="题目层级：L1/L2/L3/L4")
    parser.add_argument("--question-id", action="append", default=[],
                        help="按 question_id 选题，可重复指定")
    parser.add_argument("--limit", type=int, default=0,
                        help="最多运行多少题（0 表示全部）")
    parser.add_argument("--model", default="deepseek-v4-flash")
    parser.add_argument("--model-method", default="openai")
    parser.add_argument("--technique", default="PlanRAG_multi_memory")
    parser.add_argument("--config-path", default=str(ROOT / "config.json"))
    parser.add_argument("--with-dynamic-memory", action="store_true",
                        help="打开动态工作记忆作为配对对照组")
    parser.add_argument("--out", default="", help="结果 JSONL 路径")
    args = parser.parse_args()

    questions = _select_questions(args.level, args.question_id, args.limit)
    out_path = Path(args.out) if args.out else (
        ROOT / "run_logs" / f"no_dynamic_memory_{time.strftime('%Y%m%d_%H%M%S')}.jsonl"
    )
    if not out_path.is_absolute():
        out_path = ROOT / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)

    print(f"dynamic_memory={args.with_dynamic_memory} 共 {len(questions)} 题 -> {out_path}")
    written = 0
    with out_path.open("w", encoding="utf-8") as sink:
        for index, item in enumerate(questions, 1):
            qid = str(item["question_id"])
            print(f"[{index}/{len(questions)}] {qid}", flush=True)
            result = run_planrag(
                technique=args.technique,
                scenario=str(item.get("level") or args.level).upper(),
                question_num=int(item.get("question_num") or index),
                question=item.get("question"),
                question_id=qid,
                model=args.model,
                model_method=args.model_method,
                config_path=args.config_path,
                dynamic_memory=args.with_dynamic_memory,
            )
            evaluation = result.get("evaluation") or {}
            metrics = evaluation.get("summary_metrics") or {}
            row = {
                "question_id": qid,
                "scenario_id": item.get("scenario_id"),
                "level": item.get("level"),
                "question": result.get("question"),
                "answer": result.get("answer"),
                "dynamic_memory": args.with_dynamic_memory,
                "model": args.model,
                "model_method": args.model_method,
                "coverage_score": result.get("coverage_score"),
                "consistency_status": evaluation.get("consistency_status"),
                "summary_metrics": metrics,
            }
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")
            sink.flush()
            written += 1
            print(
                "  -> observations={} evidences={} gaps={} context_chars={}".format(
                    metrics.get("total_observations", 0),
                    metrics.get("total_evidences", 0),
                    metrics.get("open_gaps", 0),
                    metrics.get("total_context_chars", 0),
                ),
                flush=True,
            )

    print(f"完成：{written} 条结果写入 {out_path}")


if __name__ == "__main__":
    main()
