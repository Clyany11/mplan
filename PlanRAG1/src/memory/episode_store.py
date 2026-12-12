"""Lightweight episode memory: one JSONL record per finished task.

The record is a faithful log of what happened, not a lesson. It links the files
already produced by a run (execution trace, working memory, result) with the
outcome evaluation, and is the input for batch reflection in a later phase.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_EPISODE_PATH = Path(__file__).resolve().parents[1] / "memory_data" / "episodes.jsonl"

# All instances share one lock so appends and reflection rewrites cannot interleave.
_EPISODE_LOCK = threading.RLock()


def new_episode_id() -> str:
    return f"EP_{time.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _clip_input(value: Any, limit: int = 260) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False)
    else:
        text = str(value)
    text = text.strip()
    return text if len(text) <= limit else text[:limit] + "…"


def _extract_row_count(raw_output: Any) -> Optional[int]:
    if isinstance(raw_output, dict) and "row_count" in raw_output:
        try:
            return int(raw_output["row_count"])
        except (TypeError, ValueError):
            return None
    if isinstance(raw_output, str):
        stripped = raw_output.strip()
        if stripped.startswith("{") and '"row_count"' in stripped:
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict) and "row_count" in parsed:
                    return int(parsed["row_count"])
            except (ValueError, TypeError):
                return None
    return None


def build_episode_from_run(
    *,
    run_log_dir: str,
    question: str = "",
    question_id: str = "",
    task_type: str = "",
    difficulty: str = "",
    task_kind: str = "",
    deep_memory_ids: Optional[List[str]] = None,
    final_answer: str = "",
    verdict: Optional[Dict[str, Any]] = None,
    model: str = "",
) -> Dict[str, Any]:
    """Link one finished run's log files with its outcome evaluation.

    Only reads what the run already persisted; it never calls an LLM and never
    inspects the gold answer. That keeps the episode a faithful record of the
    task experience rather than a summary of it.
    """
    directory = Path(run_log_dir).resolve() if run_log_dir else Path()
    trace = _read_json(directory / "execution_trace.json")
    working_memory = _read_json(directory / "working_memory.json")

    task_memory = working_memory.get("task_memory") or {}
    plan = task_memory.get("current_plan") or []
    if not plan:
        planner_output = (trace.get("initial_plan") or {}).get("planner_output") or {}
        plan = planner_output.get("subtasks") or []
    initial_plan = [
        {
            "subtask_id": item.get("subtask_id"),
            "description": item.get("description"),
        }
        for item in plan
        if isinstance(item, dict)
    ]

    execution_summary = []
    for step in trace.get("steps") or []:
        if not isinstance(step, dict):
            continue
        action = step.get("action") or {}
        tool_call = step.get("tool_call") or {}
        ingest = step.get("ingest") or {}
        attempts = step.get("evaluator_attempts") or []
        last_attempt = attempts[-1] if attempts and isinstance(attempts[-1], dict) else {}
        last_dec = last_attempt.get("decision") if isinstance(last_attempt.get("decision"), dict) else {}
        raw_input = tool_call.get("action_input")
        if raw_input is None:
            raw_input = action.get("action_input")
        execution_summary.append({
            "step": step.get("step"),
            "subtask_id": step.get("subtask_id"),
            "action_type": action.get("action_type"),
            "tool": tool_call.get("tool_name") or action.get("tool_name"),
            "tool_input": _clip_input(raw_input, 260),
            "parse_status": ingest.get("parse_status"),
            "extraction_status": ingest.get("extraction_status"),
            "row_count": _extract_row_count(tool_call.get("raw_output")),
            "eval_decision": last_dec.get("decision"),
            "error": tool_call.get("error"),
        })

    verdict = verdict or {}
    status = str(verdict.get("verdict") or "unknown")
    evaluation = {
        "status": status,
        "score": 1.0 if status == "correct" else 0.0 if status == "incorrect" else None,
        "feedback": str(verdict.get("reason") or "") if verdict else "未进行结果评估",
    }

    return {
        "question_id": question_id,
        "question": question or trace.get("question") or task_memory.get("original_question", ""),
        "task_type": task_type,
        "difficulty": difficulty,
        "task_kind": str(task_kind or ""),
        "deep_memory_ids": list(deep_memory_ids or []),
        "initial_plan": initial_plan,
        "execution_summary": execution_summary,
        "working_memory_ref": str(directory / "working_memory.json"),
        "execution_trace_ref": str(directory / "execution_trace.json"),
        "run_log_dir": str(directory),
        "run_id": trace.get("run_id", ""),
        "final_answer": str(final_answer or ""),
        "evaluation": evaluation,
        "reflected": False,
        "model": model,
    }


class EpisodeStore:
    """Append-only JSONL store shared by all task runs in one process."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = Path(path) if path else DEFAULT_EPISODE_PATH
        self._lock = _EPISODE_LOCK

    def append(self, episode: Dict[str, Any]) -> str:
        record = dict(episode)
        record.setdefault("episode_id", new_episode_id())
        record.setdefault("created_at", utc_now())
        record.setdefault("reflected", False)
        line = json.dumps(record, ensure_ascii=False)
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as file:
                file.write(line + "\n")
        return str(record["episode_id"])

    def load(self) -> List[Dict[str, Any]]:
        with self._lock:
            return self._load_unlocked()

    def _load_unlocked(self) -> List[Dict[str, Any]]:
        if not self.path.is_file():
            return []
        episodes: List[Dict[str, Any]] = []
        with self.path.open("r", encoding="utf-8") as file:
            for line in file:
                line = line.strip()
                if not line:
                    continue
                try:
                    episodes.append(json.loads(line))
                except ValueError:
                    continue
        return episodes

    def count_unreflected(self) -> int:
        """Number of episodes still waiting for batch reflection."""
        return sum(1 for episode in self.load() if not episode.get("reflected"))

    def mark_reflected(self, episode_ids: List[str]) -> int:
        """Flag a batch as reflected. Rewrites the JSONL atomically."""
        targets = {str(item) for item in episode_ids if item}
        if not targets:
            return 0
        with self._lock:
            episodes = self._load_unlocked()
            updated = 0
            for episode in episodes:
                if str(episode.get("episode_id")) in targets:
                    episode["reflected"] = True
                    episode["reflected_at"] = utc_now()
                    updated += 1
            if updated:
                tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with tmp.open("w", encoding="utf-8") as file:
                    for episode in episodes:
                        file.write(json.dumps(episode, ensure_ascii=False) + "\n")
                os.replace(tmp, self.path)
            return updated
