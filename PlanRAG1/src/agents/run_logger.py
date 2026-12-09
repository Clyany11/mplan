"""Crash-safe per-run log persistence for the multi-agent orchestrator.

Writes one folder per run under ``run_logs/`` containing:
    execution_trace.json  full plan / step / tool / observation / evidence /
                          memory-mutation / evaluator / replan flow
    working_memory.json   final complete WorkingMemory
    llm_calls.json        every agent LLM input/output, tokens, finish_reason,
                          errors and per-retry attempts
    result.json           question, config, answer, status, duration, evaluation

All writes are incremental and atomic so an aborted run keeps everything
recorded up to the failure point. Logging failures never interrupt the run.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_BEARER_RE = re.compile(r"(?i)(bearer\s+)([A-Za-z0-9._\-]{8,})")
_OPENAI_KEY_RE = re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b")
_SECRET_PAIR_RE = re.compile(
    r"(?i)((?:api[_-]?key|secret|password|passwd|token|authorization|access[_-]?key)"
    r"\s*[:=]\s*)([\"']?)([^\s\"',;]{4,})"
)


def _redact_text(text: str) -> str:
    """Best-effort redaction of common credentials in free-form text."""
    text = _OPENAI_KEY_RE.sub("***REDACTED***", text)
    text = _BEARER_RE.sub(lambda m: m.group(1) + "***REDACTED***", text)
    text = _SECRET_PAIR_RE.sub(
        lambda m: m.group(1) + m.group(2) + "***REDACTED***", text
    )
    return text


def _jsonable(value: Any) -> Any:
    """Convert arbitrary records (dataclasses/enums/lists) into JSON-safe data."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _redact_text(value)
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return _jsonable(dataclasses.asdict(value))
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        try:
            return _jsonable(to_dict())
        except Exception:
            pass
    enum_value = getattr(value, "value", None)
    if enum_value is not None and not callable(enum_value):
        return _jsonable(enum_value)
    return _redact_text(str(value))


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_slug(value: Any, limit: int = 24) -> str:
    """Make a filesystem-safe short label (no traversal / spaces)."""
    text = re.sub(r"[^0-9A-Za-z_-]+", "-", str(value or "")).strip("-_")
    return text[:limit]


def _question_label(metadata: Optional[Dict[str, Any]]) -> str:
    """Build the per-question part of a run folder name.

    One round == one question, so the folder name carries the question
    identity (level + question number / question id) for easy lookup.
    """
    metadata = metadata or {}
    parts: List[str] = []
    level = _safe_slug(metadata.get("scenario") or metadata.get("level"), 12)
    if level:
        parts.append(level)
    qnum = metadata.get("question_num")
    qid = _safe_slug(metadata.get("question_id"), 24)
    if qnum not in (None, ""):
        parts.append(f"Q{qnum}")
        if qid and len(qid) <= 16:
            parts.append(qid)
    elif qid:
        parts.append(qid)
    return "_".join(parts)


def _atomic_write(path: Path, payload: Any) -> None:
    """Write JSON atomically so a crash never leaves a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            pass
    os.replace(tmp, path)


class RunLogger:
    """Incremental, atomic run recorder. Every public method is failure-safe."""

    def __init__(
        self,
        *,
        metadata: Optional[Dict[str, Any]] = None,
        base_dir: Optional[Path] = None,
    ) -> None:
        self.enabled = True
        self.started_at = datetime.now(timezone.utc)
        self._t0 = datetime.now(timezone.utc).timestamp()
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        label = _question_label(metadata)
        suffix = uuid.uuid4().hex[:8]
        self.run_id = f"{timestamp}_{label}_{suffix}" if label else f"{timestamp}_{suffix}"
        if base_dir is None:
            base_dir = Path(
                os.environ.get("PLANRAG_RUN_LOG_DIR")
                or (Path(__file__).resolve().parents[2] / "run_logs")
            )
        self.run_dir = Path(base_dir) / self.run_id
        try:
            self.run_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            self.enabled = False

        self._metadata = _jsonable(metadata or {})
        self._memory: Any = None
        self._finalized = False
        self._seen_mutations = set()
        self._seen_exceptions = set()
        self._seen_plan_versions = set()

        self._trace: Dict[str, Any] = {
            "run_id": self.run_id,
            "task_id": None,
            "status": "running",
            "started_at": self.started_at.isoformat(),
            "ended_at": None,
            "duration_ms": None,
            "question": "",
            "run_metadata": self._metadata,
            "orchestrator_config": {},
            "initial_plan": None,
            "plan_history": [],
            "steps": [],
            "replans": [],
            "exceptions": [],
            "events": [],
            "final": None,
        }
        self._llm_calls: Dict[str, Any] = {
            "run_id": self.run_id,
            "calls": [],
        }
        self._result: Dict[str, Any] = {
            "run_id": self.run_id,
            "task_id": None,
            "question": "",
            "run_metadata": self._metadata,
            "config": {},
            "status": "running",
            "answer": "",
            "started_at": self.started_at.isoformat(),
            "ended_at": None,
            "duration_ms": None,
            "evaluation": {},
        }
        self._flush_trace()
        self._flush_llm()
        self._flush_result()

    # ------------------------------------------------------------------
    # Internal persistence helpers
    # ------------------------------------------------------------------
    def _flush_trace(self) -> None:
        if not self.enabled:
            return
        try:
            _atomic_write(self.run_dir / "execution_trace.json", self._trace)
        except Exception:
            pass

    def _flush_llm(self) -> None:
        if not self.enabled:
            return
        try:
            _atomic_write(self.run_dir / "llm_calls.json", self._llm_calls)
        except Exception:
            pass

    def _flush_result(self) -> None:
        if not self.enabled:
            return
        try:
            _atomic_write(self.run_dir / "result.json", self._result)
        except Exception:
            pass

    def _flush_all(self) -> None:
        self._flush_trace()
        self._flush_llm()
        self._flush_result()

    def _elapsed_ms(self) -> float:
        return round((datetime.now(timezone.utc).timestamp() - self._t0) * 1000.0, 2)

    def _ensure_step(self, step: Any) -> Dict[str, Any]:
        try:
            step_no = int(step)
        except (TypeError, ValueError):
            step_no = 0
        for rec in self._trace["steps"]:
            if rec.get("step") == step_no:
                return rec
        rec = {
            "step": step_no,
            "subtask_id": None,
            "subtask_description": None,
            "plan_index": None,
            "subtask_status_before": None,
            "action": None,
            "tool_call": None,
            "observation": None,
            "ingest": None,
            "extracted_evidence": [],
            "extracted_gaps": [],
            "memory_mutations": [],
            "guardrails": [],
            "events": [],
            "evaluator_attempts": [],
            "feedback_applied": None,
        }
        self._trace["steps"].append(rec)
        return rec

    def _capture_mutations(self, target: List[Dict[str, Any]]) -> None:
        memory = self._memory
        if memory is None:
            return
        log = getattr(memory, "execution_log", None)
        if log is None:
            return
        for mutation in getattr(log, "memory_mutations", []) or []:
            mid = getattr(mutation, "mutation_id", None)
            if mid in self._seen_mutations:
                continue
            self._seen_mutations.add(mid)
            target.append(_jsonable(mutation))

    def _capture_exceptions(self) -> None:
        memory = self._memory
        if memory is None:
            return
        log = getattr(memory, "execution_log", None)
        if log is None:
            return
        for record in getattr(log, "exceptions", []) or []:
            rid = getattr(record, "record_id", None) or id(record)
            if rid in self._seen_exceptions:
                continue
            self._seen_exceptions.add(rid)
            self._trace["exceptions"].append(_jsonable(record))

    def _sync_plan_history(self) -> None:
        memory = self._memory
        if memory is None:
            return
        log = getattr(memory, "execution_log", None)
        if log is None:
            return
        for record in getattr(log, "plan_history", []) or []:
            version = getattr(record, "plan_version", None)
            if version in self._seen_plan_versions:
                continue
            self._seen_plan_versions.add(version)
            self._trace["plan_history"].append(_jsonable(record))

    # ------------------------------------------------------------------
    # Run lifecycle
    # ------------------------------------------------------------------
    def bind_memory(self, memory: Any) -> None:
        self._memory = memory
        try:
            self.sync_memory()
        except Exception:
            pass

    def start_run(
        self,
        *,
        question: str,
        config: Any = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self._trace["question"] = _redact_text(str(question or ""))
        self._trace["orchestrator_config"] = _jsonable(config)
        self._result["question"] = _redact_text(str(question or ""))
        self._result["config"] = _jsonable(config)
        if metadata:
            self._trace["run_metadata"] = _jsonable(metadata)
            self._result["run_metadata"] = self._trace["run_metadata"]
        self._flush_trace()
        self._flush_result()

    def record_initial_plan(self, memory: Any, plan: Any = None) -> None:
        self._memory = memory
        wm = getattr(memory, "working_memory", None)
        task_memory = getattr(wm, "task_memory", None)
        if task_memory is not None:
            self._trace["task_id"] = getattr(task_memory, "task_id", None)
            self._result["task_id"] = self._trace["task_id"]
        self._trace["initial_plan"] = {
            "task_id": self._trace.get("task_id"),
            "planner_output": _jsonable(plan),
        }
        self._sync_plan_history()
        self._capture_mutations(self._trace.setdefault("initial_memory_mutations", []))
        self._capture_exceptions()
        self._flush_trace()
        self._flush_result()

    # ------------------------------------------------------------------
    # Per-step recording
    # ------------------------------------------------------------------
    def begin_step(
        self,
        *,
        step: int,
        subtask: Any,
        plan_index: Optional[int] = None,
        status_before: Optional[str] = None,
    ) -> Dict[str, Any]:
        rec = self._ensure_step(step)
        if rec.get("subtask_id") is None:
            rec["subtask_id"] = getattr(subtask, "subtask_id", None)
            rec["subtask_description"] = getattr(subtask, "description", None)
            rec["plan_index"] = plan_index
            rec["subtask_status_before"] = status_before
            rec["subtask"] = _jsonable(subtask)
        self._flush_trace()
        return rec

    def note_action(self, step_rec: Optional[Dict[str, Any]], action: Any) -> None:
        if step_rec is None:
            return
        step_rec["action"] = _jsonable(action)
        self._flush_trace()

    def note_tool(self, step_rec: Optional[Dict[str, Any]], tool_result: Any) -> None:
        if step_rec is None:
            return
        step_rec["tool_call"] = _jsonable(tool_result)
        self._flush_trace()

    def note_ingest(
        self,
        step_rec: Optional[Dict[str, Any]],
        memory: Any,
        latest_ingest: Optional[Dict[str, Any]],
    ) -> None:
        if step_rec is None:
            return
        self._memory = memory
        ingest = _jsonable(latest_ingest or {})
        step_rec["ingest"] = ingest
        obs_id = (latest_ingest or {}).get("observation_id")
        if obs_id:
            try:
                raw = memory.get_raw_observation(str(obs_id))
            except Exception:
                raw = None
            step_rec["observation"] = _jsonable(raw) if raw is not None else None
        evidence_items: List[Dict[str, Any]] = []
        gap_items: List[Dict[str, Any]] = []
        wm = getattr(memory, "working_memory", None)
        if wm is not None:
            evidence_memory = getattr(wm, "evidence_memory", {}) or {}
            gap_memory = getattr(wm, "gap_memory", {}) or {}
            for eid in (latest_ingest or {}).get("evidence_ids") or []:
                item = evidence_memory.get(eid)
                if item is not None:
                    evidence_items.append(_jsonable(item))
            for gid in (latest_ingest or {}).get("gap_ids") or []:
                item = gap_memory.get(gid)
                if item is not None:
                    gap_items.append(_jsonable(item))
        step_rec["extracted_evidence"] = evidence_items
        step_rec["extracted_gaps"] = gap_items
        self._capture_mutations(step_rec["memory_mutations"])
        self._capture_exceptions()
        self._flush_trace()

    def note_evaluator_attempt(
        self,
        step_rec: Optional[Dict[str, Any]],
        attempt: int,
        decision: Any,
    ) -> None:
        if step_rec is None:
            return
        step_rec["evaluator_attempts"].append(
            {"attempt": attempt, "decision": _jsonable(decision)}
        )
        self._capture_mutations(step_rec["memory_mutations"])
        self._capture_exceptions()
        self._flush_trace()

    def note_feedback(
        self,
        step_rec: Optional[Dict[str, Any]],
        *,
        feedback: Any,
        result: Any,
        memory: Any,
    ) -> None:
        if step_rec is None:
            return
        self._memory = memory
        step_rec["feedback_applied"] = {
            "input": _jsonable(feedback),
            "result": _jsonable(result),
        }
        self._capture_mutations(step_rec["memory_mutations"])
        self._capture_exceptions()
        self._flush_trace()

    def sync_memory(
        self, step_rec: Optional[Dict[str, Any]] = None
    ) -> None:
        if self._memory is None:
            return
        if step_rec is not None:
            self._capture_mutations(step_rec["memory_mutations"])
        else:
            self._capture_mutations(self._trace.setdefault("late_memory_mutations", []))
        self._capture_exceptions()
        self._sync_plan_history()
        self._flush_trace()

    # ------------------------------------------------------------------
    # Event mirroring (called for every orchestrator on_event payload)
    # ------------------------------------------------------------------
    def record_event(self, event: Dict[str, Any]) -> None:
        if not isinstance(event, dict):
            return
        etype = event.get("type")
        if etype == "replan":
            self._sync_plan_history()
            entry = {
                "event": _jsonable(event),
                "memory_mutations": [],
                "captured_at": _utc_now_iso(),
            }
            self._capture_mutations(entry["memory_mutations"])
            self._capture_exceptions()
            self._trace["replans"].append(entry)
        elif event.get("step") is not None:
            rec = self._ensure_step(event.get("step"))
            if etype == "guardrail":
                rec["guardrails"].append(_jsonable(event))
            elif etype in {"tool", "observation", "evaluation", "subtask_done"}:
                # These are recorded in full by note_tool / note_ingest /
                # note_evaluator_attempt; skip the truncated event preview.
                pass
            else:
                rec["events"].append(_jsonable(event))
        else:
            self._trace["events"].append(_jsonable(event))
        self._flush_trace()

    # ------------------------------------------------------------------
    # LLM call recording (fed by TrackedLLMClient)
    # ------------------------------------------------------------------
    def record_llm_call(
        self,
        *,
        role: str,
        messages: Any,
        temperature: Any = None,
        max_tokens: Any = None,
        raw_output: Any = None,
        meta: Optional[Dict[str, Any]] = None,
        error: Optional[BaseException] = None,
        attempt: Optional[int] = None,
    ) -> None:
        meta = meta or {}
        entry = {
            "call_index": len(self._llm_calls["calls"]) + 1,
            "timestamp": _utc_now_iso(),
            "agent": role,
            "attempt": attempt,
            "input_messages": _jsonable(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "raw_output": _jsonable(raw_output) if raw_output is not None else None,
            "prompt_tokens": meta.get("prompt_tokens"),
            "completion_tokens": meta.get("completion_tokens"),
            "total_tokens": meta.get("total_tokens"),
            "usage_reported": meta.get("usage_reported"),
            "usage_estimated": meta.get("usage_estimated"),
            "finish_reason": meta.get("finish_reason"),
            "content_len": meta.get("content_len"),
            "reasoning_content_len": meta.get("reasoning_content_len"),
            "latency_ms": meta.get("latency_ms"),
            "transport_attempts": meta.get("transport_attempts"),
            "unapplied_parameters": _jsonable(meta.get("unapplied_parameters")),
            "error_type": meta.get("error_type") or (type(error).__name__ if error else None),
            "error_message": _redact_text(str(meta.get("error_message") or error or "")) or None,
            "meta": _jsonable(meta),
        }
        self._llm_calls["calls"].append(entry)
        self._flush_llm()

    def record_llm_exception(self, *, role: str, error: BaseException) -> None:
        self._llm_calls["calls"].append(
            {
                "call_index": len(self._llm_calls["calls"]) + 1,
                "timestamp": _utc_now_iso(),
                "agent": role,
                "error_type": type(error).__name__,
                "error_message": _redact_text(str(error)),
            }
        )
        self._flush_llm()

    # ------------------------------------------------------------------
    # Finalization
    # ------------------------------------------------------------------
    def _mark_finished(self, status: str) -> None:
        ended = datetime.now(timezone.utc)
        self._trace["status"] = status
        self._trace["ended_at"] = ended.isoformat()
        self._trace["duration_ms"] = self._elapsed_ms()
        self._result["status"] = status
        self._result["ended_at"] = self._trace["ended_at"]
        self._result["duration_ms"] = self._trace["duration_ms"]

    def _write_working_memory(self, memory: Any) -> None:
        wm = getattr(memory, "working_memory", None)
        if wm is None:
            return
        try:
            payload = _jsonable(wm)
            _atomic_write(self.run_dir / "working_memory.json", payload)
        except Exception:
            pass

    def finalize_success(
        self,
        *,
        result: Any,
        memory: Any,
        evaluation: Optional[Dict[str, Any]] = None,
    ) -> None:
        if self._finalized:
            return
        self._finalized = True
        self._memory = memory
        self.sync_memory()
        self._write_working_memory(memory)
        evaluation = dict(evaluation or {})
        self._trace["final"] = {
            "task_id": getattr(result, "task_id", None),
            "status": getattr(result, "status", None),
            "steps_executed": getattr(result, "steps_executed", None),
            "replan_count": getattr(result, "replan_count", None),
            "result_file": "result.json",
        }
        self._mark_finished("finished")
        self._result.update(
            {
                "task_id": getattr(result, "task_id", None),
                "answer": _redact_text(str(getattr(result, "answer", "") or "")),
                "status": getattr(result, "status", ""),
                "steps_executed": getattr(result, "steps_executed", None),
                "replan_count": getattr(result, "replan_count", None),
                "evaluation": _jsonable(evaluation),
                "steps_executed": getattr(result, "steps_executed", None),
                "replan_count": getattr(result, "replan_count", None),
            }
        )
        self._flush_all()

    def finalize_error(self, error: BaseException, memory: Any = None) -> None:
        if self._finalized:
            return
        self._finalized = True
        if memory is not None:
            self._memory = memory
        try:
            self.sync_memory()
        except Exception:
            pass
        if memory is not None:
            self._write_working_memory(memory)
        error_info = {
            "type": type(error).__name__,
            "message": _redact_text(str(error)),
            "traceback": _redact_text(
                "".join(
                    traceback.format_exception(type(error), error, error.__traceback__)
                )
            ),
            "captured_at": _utc_now_iso(),
        }
        self._trace["exceptions"].append(error_info)
        self._trace["final"] = {"status": "error", "error": error_info}
        self._mark_finished("error")
        self._result.update(
            {
                "status": "error",
                "error": {
                    "type": error_info["type"],
                    "message": error_info["message"],
                },
            }
        )
        self._flush_all()
