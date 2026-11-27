#!/usr/bin/env python3
"""Run one RAG technique over a four-level QA dataset.

The script keeps the original sample next to each model result and adds a
conservative text comparison against the dataset answer. It is intentionally
append/resume friendly because running 1000 samples can take hours and may hit
transient model or database errors.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


ROOT_DIR = Path(__file__).resolve().parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from app_runner import (  # noqa: E402
    build_llm,
    build_task_manager,
    build_tools,
    read_config,
    run_task_manager,
    setup_runtime,
    should_use_scenario_tools,
    _inject_historical_cases,
    _save_episode,
)
from scenario_tools import (  # noqa: E402
    build_scenario_tools,
    reset_scenario_context,
    set_scenario_context,
)
from data_loaders.airdefense import GDB_INFO, RDB_INFO  # noqa: E402


DEFAULT_TECHNIQUES = ["PlanRAG", "SingleRAG", "IterRAG", "PlanRAG_woReplan", "PlanRAG_eval"]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Batch-run one RAG technique over a four-level QA dataset."
    )
    parser.add_argument(
        "--dataset",
        default="mdqa_v6/output",
        help=(
            "Input QA JSON file, or a directory containing mplanrag_L*.json "
            "(default: mdqa_v6/output)."
        ),
    )
    parser.add_argument(
        "--out",
        default=None,
        help=(
            "Output result JSON file. If omitted, a filename with the selected "
            "technique is created under mdqa_v6/output."
        ),
    )
    parser.add_argument(
        "--technique",
        default="PlanRAG",
        choices=DEFAULT_TECHNIQUES,
        help="Technique to run in this batch.",
    )
    parser.add_argument("--model", default="deepseek-v4-pro", help="Model name.")
    parser.add_argument(
        "--model-method",
        default="openai",
        choices=["openai", "vllm", "huggingface"],
        help="Model backend.",
    )
    parser.add_argument(
        "--config-path",
        default="config.json",
        help="Path to config.json with OpenAI/MySQL/Neo4j settings.",
    )
    parser.add_argument(
        "--levels",
        nargs="*",
        default=None,
        help="Optional level filter, e.g. --levels L4 or --levels L1 L4.",
    )
    parser.add_argument(
        "--start",
        type=int,
        default=1,
        help="1-based start position after filtering.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of samples to run after filtering.",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Reuse existing output and skip completed technique/sample pairs.",
    )
    parser.add_argument(
        "--no-rules",
        action="store_true",
        help="Do not prepend tactical_rules to the model input.",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=2,
        help="Retries per technique/sample after an exception.",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=0.0,
        help="Seconds to sleep between runs.",
    )
    parser.add_argument(
        "--fail-fast",
        action="store_true",
        help="Stop immediately on the first failed run.",
    )
    return parser.parse_args()


def normalize_text(value: Any) -> str:
    text = str(value or "").lower()
    text = re.sub(r"\s+", "", text)
    text = re.sub(r"[，。！？、；：,.!?;:（）()【】\[\]「」『』“”\"'`]", "", text)
    return text


def extract_quoted_terms(text: str) -> List[str]:
    terms: List[str] = []
    for pattern in [r"“([^”]+)”", r"\"([^\"]+)\"", r"《([^》]+)》"]:
        terms.extend(match.strip() for match in re.findall(pattern, text or ""))
    seen = set()
    unique_terms = []
    for term in terms:
        if term and term not in seen:
            seen.add(term)
            unique_terms.append(term)
    return unique_terms


def compare_answer(golden_answer: str, model_answer: str) -> Dict[str, Any]:
    gold_norm = normalize_text(golden_answer)
    pred_norm = normalize_text(model_answer)
    exact = bool(gold_norm) and gold_norm == pred_norm
    gold_in_prediction = bool(gold_norm) and gold_norm in pred_norm
    prediction_in_gold = bool(pred_norm) and pred_norm in gold_norm

    quoted_terms = extract_quoted_terms(golden_answer)
    quoted_hits = [
        term for term in quoted_terms if normalize_text(term) in pred_norm
    ]

    return {
        "exact_normalized": exact,
        "gold_in_prediction": gold_in_prediction,
        "prediction_in_gold": prediction_in_gold,
        "quoted_terms": quoted_terms,
        "quoted_term_hits": quoted_hits,
        "all_quoted_terms_hit": bool(quoted_terms)
        and len(quoted_hits) == len(quoted_terms),
        "likely_match": exact
        or gold_in_prediction
        or prediction_in_gold
        or (bool(quoted_terms) and len(quoted_hits) == len(quoted_terms)),
    }


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def load_dataset(dataset_path: Path) -> List[Dict[str, Any]]:
    """支持单个 JSON 文件，或包含 mplanrag_L*.json 的目录。"""
    if not dataset_path.is_dir():
        payload = load_json(dataset_path)
        if not isinstance(payload, list):
            raise ValueError(f"Dataset must be a JSON list: {dataset_path}")
        return payload

    files = sorted(dataset_path.glob("mplanrag_L*.json"))
    if not files:
        raise ValueError(f"No mplanrag_L*.json found in directory: {dataset_path}")
    dataset: List[Dict[str, Any]] = []
    for path in files:
        payload = load_json(path)
        if not isinstance(payload, list):
            raise ValueError(f"Dataset must be a JSON list: {path}")
        dataset.extend(payload)
    return dataset


def item_key(item: Dict[str, Any]) -> str:
    task_id = str(item.get("task_id", "") or "")
    if task_id:
        return task_id
    level = str(item.get("level", "") or "")
    return f"{level}:{item.get('question_num', '')}" if level else str(item.get("question_num", ""))


def _record_key(record: Dict[str, Any]) -> str:
    task_id = str(record.get("task_id", "") or "")
    if task_id:
        return task_id
    level = str(record.get("level", "") or "")
    return f"{level}:{record.get('question_num', '')}" if level else str(record.get("question_num", ""))


def write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


def selected_items(
    dataset: List[Dict[str, Any]],
    levels: Optional[Iterable[str]],
    start: int,
    limit: Optional[int],
) -> List[Dict[str, Any]]:
    wanted_levels = {level.upper() for level in levels} if levels else None
    items = [
        item
        for item in dataset
        if wanted_levels is None or str(item.get("level", "")).upper() in wanted_levels
    ]
    start_index = max(start - 1, 0)
    items = items[start_index:]
    if limit is not None:
        items = items[: max(limit, 0)]
    return items


def initial_records(
    items: List[Dict[str, Any]],
    existing_records: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    existing_by_key = {
        _record_key(record): record
        for record in existing_records or []
    }
    records = []
    for item in items:
        key = item_key(item)
        existing = existing_by_key.get(key, {})
        final_answer = str(existing.get("final_answer", "") or "")
        if not final_answer and isinstance(existing.get("runs"), dict):
            run_payload = existing["runs"].get(existing.get("technique", "")) or next(
                iter(existing["runs"].values()),
                {},
            )
            if isinstance(run_payload, dict):
                final_answer = str(run_payload.get("answer", "") or "")
        records.append(
            {
                "question_num": item.get("question_num"),
                "level": item.get("level", ""),
                "task_id": item.get("task_id", ""),
                "scenario_id": item.get("scenario_id", ""),
                "final_answer": final_answer,
                "original_answer": item.get("answer", ""),
            }
        )
    return records


def build_model_input(item: Dict[str, Any], include_rules: bool) -> str:
    question = str(item.get("question", ""))
    rules = str(item.get("tactical_rules", "") or "")
    question_num = item.get("question_num", "")
    level = item.get("level", "")
    header = (
        "输出格式补充：在 Plan 之前必须先输出一行 "
        f"Question: question_num={question_num}, level={level}, question={question}\n\n"
        f"question_num: {question_num}\n"
        f"level: {level}\n"
        f"question: {question}"
    )
    output_fields = item.get("output_fields") or []
    if str(level).upper() in {"L3", "L4"} and output_fields:
        fields = [str(f) for f in output_fields]
        template = "；".join(f"{f}=<值>" for f in fields)
        header += (
            f"\n输出字段：{'、'.join(fields)}"
            f"\n最终答案最后一行必须严格为：关键字段：{template}"
            "（布尔值统一写 是/否）"
        )
    if include_rules and rules:
        return (
            "本题业务规则如下，请先严格依据这些规则决策：\n"
            f"{rules}\n\n"
            f"{header}"
        )
    return header


def make_task_manager(
    technique: str, llm: Any, tools: List[Any], level: Optional[str] = None
) -> Any:
    task_manager_factory = build_task_manager(technique)
    return task_manager_factory.from_llm_and_tools(
        llm=llm, tools=tools, verbose=True, level=level
    )


def run_one(
    *,
    technique: str,
    task_manager: Any,
    model_input: str,
    golden_answer: str,
    max_retries: int,
) -> Dict[str, Any]:
    started = time.time()
    last_error = ""
    reasoning_steps = None
    plan_summary = ""
    extracted_facts = None

    for attempt in range(max_retries + 1):
        try:
            from memory.reasoning_callback import ReasoningCaptureCallback
            capture = ReasoningCaptureCallback()
            answer = run_task_manager(task_manager, model_input, [capture])
            reasoning_steps = capture.steps
            plan_summary = capture.plan_text
            extracted_facts = capture.extract_key_facts()
            elapsed = round(time.time() - started, 3)
            return {
                "status": "ok",
                "answer": str(answer),
                "_elapsed_seconds": elapsed,
                "_attempts": attempt + 1,
                "_reasoning_steps": reasoning_steps,
                "_plan_summary": plan_summary,
                "_extracted_facts": extracted_facts,
            }
        except Exception as error:
            last_error = repr(error)
            if attempt >= max_retries:
                break
    elapsed = round(time.time() - started, 3)
    return {
        "status": "error",
        "answer": "",
        "error": last_error,
        "_elapsed_seconds": elapsed,
        "_attempts": max_retries + 1,
    }


def summarize(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    completed = [record for record in records if record.get("final_answer")]
    errors = [
        record
        for record in completed
        if str(record.get("final_answer", "")).startswith("[ERROR]")
    ]
    return {
        "sample_count": len(records),
        "completed": len(completed),
        "ok": len(completed) - len(errors),
        "errors": len(errors),
    }


def resolve_out_path(args: argparse.Namespace, dataset_path: Path) -> Path:
    if args.out:
        return Path(args.out)
    level_part = "all"
    if args.levels:
        level_part = "-".join(level.upper() for level in args.levels)
    dataset_part = "mplanrag_all" if dataset_path.is_dir() else dataset_path.stem
    filename = f"{dataset_part}_{args.technique}_{level_part}_results.json"
    return Path("mdqa_v6/output") / filename


def main() -> None:
    args = parse_args()
    setup_runtime()

    dataset_path = Path(args.dataset)
    out_path = resolve_out_path(args, dataset_path)
    dataset = load_dataset(dataset_path)

    items = selected_items(dataset, args.levels, args.start, args.limit)
    existing_records = None
    if args.resume and out_path.exists():
        existing_payload = load_json(out_path)
        if isinstance(existing_payload, list):
            existing_records = existing_payload
        else:
            existing_records = existing_payload.get("records", [])

    records = initial_records(items, existing_records)

    if not records:
        write_json_atomic(out_path, records)
        print(f"No samples selected. Wrote empty results to {out_path}")
        return

    config = read_config(str(Path(args.config_path).resolve()))
    os.environ["OPENAI_API_KEY"] = config["OPENAI_API_KEY"]
    os.environ["HUGGINGFACEHUB_API_TOKEN"] = config.get("HUGGINGFACEHUB_API_TOKEN", "")

    tools = build_tools(config, GDB_INFO, RDB_INFO)
    scenario_tools = build_scenario_tools()

    technique = args.technique
    print(f"\n=== Technique: {technique} ===")
    llm = build_llm(
        args.model,
        args.model_method,
        technique,
        device=None,
        openai_api_key=config["OPENAI_API_KEY"],
    )
    task_managers: Dict[str, Any] = {}
    level_tools: Dict[str, List[Any]] = {}

    for index, record in enumerate(records, start=1):
        if args.resume and record.get("final_answer"):
            continue

        item = items[index - 1]
        level = str(item.get("level", "") or "").strip().upper() or "DEFAULT"
        if level not in level_tools:
            level_tools[level] = (
                tools + scenario_tools
                if should_use_scenario_tools(item, level)
                else tools
            )
        if level not in task_managers:
            task_managers[level] = make_task_manager(
                technique, llm, level_tools[level], level=level
            )
        task_manager = task_managers[level]
        print(f"[{technique}] {index}/{len(records)} question_num={item.get('question_num')}")
        print(f"question: {item.get('question', '')}")

        model_input = build_model_input(item, include_rules=not args.no_rules)

        # ── Episodic Memory: inject historical cases ──────────────
        question_text = str(item.get("question", ""))
        model_input = _inject_historical_cases(
            model_input, question_text, technique
        )

        golden_answer = str(item.get("answer", ""))
        scenario_token = None
        if should_use_scenario_tools(item, level):
            scenario_token = set_scenario_context(
                scenario_id=str(item.get("scenario_id", "")),
                as_of_s=int(item.get("as_of_s", 0) or 0),
                level=level,
            )
        try:
            run_result = run_one(
                technique=technique,
                task_manager=task_manager,
                model_input=model_input,
                golden_answer=golden_answer,
                max_retries=args.max_retries,
            )
        finally:
            if scenario_token is not None:
                reset_scenario_context(scenario_token)
        if run_result["status"] == "error":
            record["final_answer"] = f"[ERROR] {run_result.get('error', '')}"
        else:
            record["final_answer"] = run_result.get("answer", "")

        # ── Episodic Memory: store this episode ───────────────────
        if run_result["status"] == "ok":
            _save_episode(
                question=question_text,
                question_num=int(item.get("question_num", 0)),
                level=str(item.get("level", "")),
                technique=technique,
                final_answer=str(run_result.get("answer", "")),
                ground_truth=golden_answer,
                reasoning_steps=run_result.get("_reasoning_steps"),
                plan_summary=run_result.get("_plan_summary", ""),
                extracted_facts=run_result.get("_extracted_facts"),
            )

        record["original_answer"] = golden_answer

        write_json_atomic(out_path, records)

        if run_result["status"] == "error":
            print(f"ERROR question_num={item.get('question_num')}: {run_result.get('error')}")
            if args.fail_fast:
                raise RuntimeError(run_result.get("error", "unknown error"))

        if args.sleep > 0:
            time.sleep(args.sleep)

    write_json_atomic(out_path, records)
    print(f"\nWrote results to {out_path}")
    print(json.dumps(summarize(records), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
