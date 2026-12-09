"""Single-task isolated MemoryManager with maintenance, cascade & feedback validation."""

from __future__ import annotations

import copy
import json
import logging
import math
import re
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union
from uuid import uuid4

from .adapters import AdapterParseOutcome, AdapterRegistry, ObservationAdapter
from .schemas import (
    ContextTraceRecord,
    DecisionGate,
    EvalFeedbackRecord,
    EvidenceItem,
    EvidenceStatus,
    ExceptionRecord,
    ExecutionLog,
    ExtractionStatus,
    GapItem,
    GapStatus,
    GapType,
    MemoryMutationRecord,
    ObservationRecord,
    ParseStatus,
    PlanHistoryRecord,
    ReasoningItem,
    ReasoningStatus,
    SubtaskItem,
    SubtaskStatus,
    TaskMemory,
    ToolExecutionStatus,
    WorkingMemory,
    _utc_now_iso,
)

logger = logging.getLogger(__name__)

_EMPTY_TEXT_MARKERS = {"", "[]", "{}", "()", "none", "null", "nan", "结果为空", "无结果"}
_SOFT_ERROR_PREFIXES = ("error:", "tool error", "traceback", "exception:")
_NOT_FOUND_PREFIXES = ("未找到规则：", "未找到规则:", "未找到数据源：", "未找到数据源:")
_TRUNCATION_MARKER = "...（返回结果过长已截断"


def _detect_soft_tool_error(raw_output: Any) -> Optional[str]:
    """Detect error or truncation payloads returned inside raw tool output strings."""
    if not isinstance(raw_output, str):
        return None
    stripped = raw_output.strip()
    if not stripped:
        return None
    lower = stripped.lower()
    if lower.startswith(_SOFT_ERROR_PREFIXES):
        return stripped
    if stripped.startswith("当前题目未绑定演训场景"):
        return stripped
    if _TRUNCATION_MARKER in stripped:
        return "Tool output truncated by cap_tool_output; narrow query scope."
    return None


def _is_not_found_text(raw_output: Any) -> bool:
    if not isinstance(raw_output, str):
        return False
    return raw_output.strip().startswith(_NOT_FOUND_PREFIXES)


def _is_empty_output(raw_output: Any) -> bool:
    """Detect whether a raw tool output represents an empty result."""
    if raw_output is None:
        return True
    if isinstance(raw_output, (list, tuple, set, dict)):
        if len(raw_output) == 0:
            return True
        if isinstance(raw_output, dict):
            return _is_empty_structured_dict(raw_output)
        return False
    if isinstance(raw_output, str):
        stripped = raw_output.strip()
        if stripped.lower() in _EMPTY_TEXT_MARKERS:
            return True
        if stripped.startswith(("{", "[")):
            try:
                parsed = json.loads(stripped)
            except Exception:
                return False
            return _is_empty_output(parsed)
    return False


def _is_empty_structured_dict(payload: Dict[str, Any]) -> bool:
    """Check structured tool payloads that explicitly report zero rows/reports."""
    if "rows" in payload and isinstance(payload.get("rows"), list):
        if len(payload["rows"]) == 0 and int(payload.get("row_count") or 0) == 0:
            return True
    for count_key, list_key in (
        ("arrived_report_count", "arrived_reports"),
        ("已到达报告数", "已到达报告"),
    ):
        if list_key in payload and isinstance(payload.get(list_key), list):
            if len(payload[list_key]) == 0 and int(payload.get(count_key) or 0) == 0:
                return True
    return False


def _normalize_subtask(item: Any, index: int) -> SubtaskItem:
    if isinstance(item, SubtaskItem):
        return copy.deepcopy(item)
    if isinstance(item, dict):
        payload = dict(item)
        payload.setdefault("subtask_id", f"ST-{index}")
        return SubtaskItem.from_dict(payload)
    return SubtaskItem(subtask_id=f"ST-{index}", description=str(item))


def _norm_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip()).lower()


def _norm_timestamp(ts: Optional[str]) -> str:
    if ts is None:
        return "NONE"
    stripped = str(ts).strip()
    return _norm_text(stripped) if stripped else "NONE"


def _canonical_key(
    subject: str,
    predicate: str,
    scope: Optional[str],
    timestamp: Optional[str],
) -> Tuple[str, str, str, str]:
    return (
        _norm_text(subject),
        _norm_text(predicate),
        _norm_text(scope or "global"),
        _norm_timestamp(timestamp),
    )


def _to_number(val: Any) -> Optional[float]:
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        num = float(val)
        return num if math.isfinite(num) else None
    if isinstance(val, str):
        stripped = val.strip()
        if not stripped:
            return None
        try:
            num = float(stripped)
            return num if math.isfinite(num) else None
        except ValueError:
            return None
    return None


def _values_equivalent(
    v1: Any,
    v2: Any,
    *,
    rel_tol: float = 1e-4,
    abs_tol: float = 1e-6,
) -> bool:
    """Compare two evidence values with numeric tolerance and text normalization."""
    if isinstance(v1, bool) or isinstance(v2, bool):
        if isinstance(v1, bool) and isinstance(v2, bool):
            return v1 is v2
        b1 = _norm_text(v1)
        b2 = _norm_text(v2)
        return b1 == b2 and b1 in ("true", "false")

    n1 = _to_number(v1)
    n2 = _to_number(v2)
    if n1 is not None and n2 is not None:
        return math.isclose(n1, n2, rel_tol=rel_tol, abs_tol=abs_tol)

    if isinstance(v1, list) and isinstance(v2, list):
        if len(v1) != len(v2):
            return False
        return all(_values_equivalent(a, b, rel_tol=rel_tol, abs_tol=abs_tol) for a, b in zip(v1, v2))

    if isinstance(v1, dict) and isinstance(v2, dict):
        if set(v1.keys()) != set(v2.keys()):
            return False
        return all(
            _values_equivalent(v1[k], v2[k], rel_tol=rel_tol, abs_tol=abs_tol)
            for k in v1
        )

    return _norm_text(v1) == _norm_text(v2)


def _try_entity_ref_token(value: Any) -> Optional[str]:
    """Return normalized string token for cross-entity head-to-tail matching."""
    if not isinstance(value, str):
        return None
    norm = _norm_text(value)
    if len(norm) < 2:
        return None
    return norm


def _clean_timestamp(raw_ts: Any) -> Optional[str]:
    if raw_ts is None:
        return None
    stripped = str(raw_ts).strip()
    return stripped if stripped else None


def _coerce_evidence_status(raw_status: Any, default: EvidenceStatus = EvidenceStatus.VALID) -> EvidenceStatus:
    if isinstance(raw_status, EvidenceStatus):
        return raw_status
    if raw_status is None or str(raw_status).strip() == "":
        return default
    return EvidenceStatus(str(raw_status).strip())


def _append_unique(target: List[str], value: Optional[str]) -> bool:
    if value is None:
        return False
    clean = str(value).strip()
    if not clean or clean in target:
        return False
    target.append(clean)
    return True


def _enum_str(value: Any) -> str:
    return value.value if isinstance(value, Enum) else str(value)


class MemoryManager:
    """Manages per-task WorkingMemory construction, maintenance, cascade, and audit logs."""

    def __init__(
        self,
        adapters: Optional[Sequence[ObservationAdapter]] = None,
        unstructured_extractor: Optional[
            Callable[[ObservationRecord], List[Dict[str, Any]]]
        ] = None,
        selective_selector: Optional[Callable[..., Optional[Dict[str, Any]]]] = None,
    ) -> None:
        self.working_memory: Optional[WorkingMemory] = None
        self.execution_log: Optional[ExecutionLog] = None
        self._observation_index: Dict[str, ObservationRecord] = {}
        self._step = 0
        self._obs_seq = 0
        self._ev_seq = 0
        self._rs_seq = 0
        self._gap_seq = 0
        self._mut_seq = 0
        self._gate_seq = 0
        self._active_gap_collector: Optional[List[str]] = None
        self._selective_selector = selective_selector
        self._adapter_registry = AdapterRegistry(
            adapters=adapters,
            unstructured_extractor=unstructured_extractor,
        )

    def register_selective_selector(
        self, selector: Optional[Callable[..., Optional[Dict[str, Any]]]]
    ) -> None:
        """Register or clear a custom Phase-2 selective retrieval hook."""
        self._selective_selector = selector

    def _require_initialized(self) -> tuple[WorkingMemory, ExecutionLog]:
        if self.working_memory is None or self.execution_log is None:
            raise RuntimeError(
                "MemoryManager is not initialized; call initialize() first."
            )
        return self.working_memory, self.execution_log

    def _next_id(self, prefix: str, counter_attr: str) -> str:
        val = getattr(self, counter_attr) + 1
        setattr(self, counter_attr, val)
        return f"{prefix}-{val:04d}"

    def _record_mutation(
        self,
        *,
        target_type: str,
        target_id: str,
        operation: str,
        before: Optional[Dict[str, Any]],
        after: Optional[Dict[str, Any]],
        reason: str,
        observation_id: Optional[str] = None,
        op: Optional[str] = None,
        detail: Optional[Dict[str, Any]] = None,
    ) -> MemoryMutationRecord:
        _, log = self._require_initialized()
        effective_op = op or operation
        mutation = MemoryMutationRecord(
            mutation_id=self._next_id("mut", "_mut_seq"),
            target_type=target_type,
            target_id=target_id,
            operation=operation,
            before=before,
            after=after,
            reason=reason,
            observation_id=observation_id,
            step=self._step,
            op=effective_op,
            detail=dict(detail or {}),
        )
        log.memory_mutations.append(mutation)
        return mutation

    def _record_gap(
        self,
        *,
        description: str,
        related_task_id: Optional[str],
        gap_type: GapType,
        status: GapStatus,
        reason: str,
        observation_id: Optional[str] = None,
        supporting_evidence_ids: Optional[List[str]] = None,
    ) -> GapItem:
        wm, _ = self._require_initialized()
        gap_id = self._next_id("gap", "_gap_seq")
        gap = GapItem(
            gap_id=gap_id,
            description=description,
            related_task_id=related_task_id,
            gap_type=gap_type,
            status=status,
            supporting_evidence_ids=list(supporting_evidence_ids or []),
        )
        wm.gap_memory[gap_id] = gap
        if self._active_gap_collector is not None:
            self._active_gap_collector.append(gap_id)
        self._record_mutation(
            target_type="gap",
            target_id=gap_id,
            operation="create",
            op="insert",
            before=None,
            after=gap.to_dict(),
            reason=reason,
            observation_id=observation_id,
            detail={
                "gap_type": gap.gap_type.value,
                "status": gap.status.value,
                "supporting_evidence_ids": list(gap.supporting_evidence_ids),
            },
        )
        return gap

    # ------------------------------------------------------------------
    # Stage 2 Public APIs
    # ------------------------------------------------------------------

    def initialize(
        self,
        original_question: str,
        goal: str = "",
        constraints: Optional[List[str]] = None,
        initial_plan: Optional[Sequence[Any]] = None,
        task_id: Optional[str] = None,
    ) -> WorkingMemory:
        """Initialize isolated WorkingMemory and ExecutionLog for a single task."""
        resolved_task_id = str(task_id or f"task-{uuid4().hex[:12]}")
        self._observation_index = {}
        self._step = 0
        self._obs_seq = 0
        self._ev_seq = 0
        self._rs_seq = 0
        self._gap_seq = 0
        self._mut_seq = 0
        self._gate_seq = 0
        self._active_gap_collector = None

        plan_items = [
            _normalize_subtask(item, idx)
            for idx, item in enumerate(initial_plan or [], start=1)
        ]

        task_memory = TaskMemory(
            task_id=resolved_task_id,
            original_question=original_question,
            goal=goal,
            constraints=list(constraints or []),
            initial_plan=copy.deepcopy(plan_items),
            current_plan=copy.deepcopy(plan_items),
            plan_version=1,
        )
        self.working_memory = WorkingMemory(task_memory=task_memory)
        self.execution_log = ExecutionLog(task_id=resolved_task_id)

        if initial_plan is not None:
            self.execution_log.plan_history.append(
                PlanHistoryRecord(
                    plan_version=1,
                    plan=copy.deepcopy(plan_items),
                    reason="initial_plan",
                )
            )
            self._record_mutation(
                target_type="task",
                target_id=resolved_task_id,
                operation="initialize_plan",
                op="initialize_plan",
                before=None,
                after=task_memory.to_dict(),
                reason="initialize",
                detail={"plan_version": 1, "subtask_count": len(plan_items)},
            )

        return self.working_memory

    @staticmethod
    def _diagnostic_payload(record: ObservationRecord) -> Dict[str, Any]:
        """Build the 9-field diagnostic summary for an ObservationRecord."""
        return {
            "observation_id": record.observation_id,
            "tool_name": record.tool_name,
            "adapter_name": record.adapter_name,
            "raw_output_type": record.raw_output_type,
            "tool_execution_status": _enum_str(record.tool_execution_status),
            "parse_status": _enum_str(record.parse_status),
            "extraction_status": _enum_str(record.extraction_status),
            "error_type": record.error_type,
            "error_message": record.error_message,
        }

    def ingest_observation(
        self,
        subtask_id: Optional[str],
        tool_name: str,
        action_input: Any,
        raw_output: Any,
        error: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Store raw observation immediately, parse deterministically, and maintain memory."""
        _, log = self._require_initialized()
        self._step += 1
        observation_id = self._next_id("obs", "_obs_seq")

        selected_adapter = self._adapter_registry.select_adapter(
            ObservationRecord(
                observation_id=observation_id,
                action=action_input,
                observation=raw_output,
                tool_name=str(tool_name or ""),
                subtask_id=subtask_id,
            )
        )
        adapter_name = type(selected_adapter).__name__

        # (a) Persist raw observation first for complete auditability.
        record = ObservationRecord(
            observation_id=observation_id,
            action=action_input,
            observation=raw_output,
            tool_name=str(tool_name or ""),
            subtask_id=subtask_id,
            error=str(error) if error is not None and str(error).strip() != "" else None,
            parse_status=ParseStatus.SKIPPED,
            adapter_name=adapter_name,
            raw_output_type=type(raw_output).__name__,
            tool_execution_status=ToolExecutionStatus.SUCCESS.value,
            extraction_status=ExtractionStatus.SKIPPED.value,
        )
        log.observations.append(record)
        self._observation_index[observation_id] = record

        # (b) State 1: Tool execution failed (explicit error or soft tool error string).
        if record.error is not None:
            record.tool_execution_status = ToolExecutionStatus.FAILED.value
            record.parse_status = ParseStatus.FAILED
            record.extraction_status = ExtractionStatus.TOOL_FAILED.value
            record.error_type = "ToolExecutionError"
            record.error_message = record.error
            diag = self._diagnostic_payload(record)
            log.exceptions.append(
                ExceptionRecord(
                    stage="tool_execution",
                    error_type=record.error_type,
                    message=record.error,
                    subtask_id=subtask_id,
                    observation_id=observation_id,
                    details=diag,
                )
            )
            logger.warning("Observation ingestion failed (tool_execution): %s", diag)
            gap = self._record_gap(
                description=(
                    f"Tool '{record.tool_name}' failed for observation_id="
                    f"{observation_id}: {record.error}"
                ),
                related_task_id=subtask_id,
                gap_type=GapType.TOOL_FAILED,
                status=GapStatus.RETRYABLE,
                reason="tool_error",
                observation_id=observation_id,
            )
            return {
                **diag,
                "evidence_ids": [],
                "gap_ids": [gap.gap_id],
                "candidate_count": 0,
            }

        if record.tool_name.strip().lower() == "self thinking":
            record.tool_execution_status = ToolExecutionStatus.SKIPPED.value
            record.parse_status = ParseStatus.SKIPPED
            record.extraction_status = ExtractionStatus.SKIPPED.value
            return {
                **self._diagnostic_payload(record),
                "evidence_ids": [],
                "gap_ids": [],
                "candidate_count": 0,
            }

        soft_error = _detect_soft_tool_error(raw_output)
        if soft_error is not None:
            record.tool_execution_status = ToolExecutionStatus.FAILED.value
            record.parse_status = ParseStatus.FAILED
            record.extraction_status = ExtractionStatus.TOOL_FAILED.value
            record.error_type = "ToolOutputError"
            record.error_message = soft_error
            diag = self._diagnostic_payload(record)
            log.exceptions.append(
                ExceptionRecord(
                    stage="tool_output_error",
                    error_type=record.error_type,
                    message=soft_error,
                    subtask_id=subtask_id,
                    observation_id=observation_id,
                    details=diag,
                )
            )
            logger.warning("Observation ingestion failed (tool_output_error): %s", diag)
            gap = self._record_gap(
                description=(
                    f"Tool '{record.tool_name}' returned error/truncated output "
                    f"at observation_id={observation_id}: {soft_error}"
                ),
                related_task_id=subtask_id,
                gap_type=GapType.TOOL_FAILED,
                status=GapStatus.RETRYABLE,
                reason="tool_output_error",
                observation_id=observation_id,
            )
            return {
                **diag,
                "evidence_ids": [],
                "gap_ids": [gap.gap_id],
                "candidate_count": 0,
            }

        # (c) Run adapters deterministically with structured diagnostics.
        outcome: AdapterParseOutcome
        try:
            outcome = self._adapter_registry.parse_with_diagnostics(record)
        except Exception as exc:
            outcome = AdapterParseOutcome(
                adapter_name=adapter_name,
                candidates=[],
                parsed=False,
                is_empty=False,
                row_count=0,
                error_type=type(exc).__name__,
                error_message=str(exc),
            )
        record.adapter_name = outcome.adapter_name or adapter_name

        # State 2: Tool execution succeeded, result is empty / not found.
        if outcome.is_empty or (
            outcome.parsed
            and not outcome.candidates
            and (_is_empty_output(raw_output) or _is_not_found_text(raw_output))
        ):
            record.tool_execution_status = ToolExecutionStatus.SUCCESS.value
            record.parse_status = ParseStatus.EMPTY
            record.extraction_status = ExtractionStatus.EMPTY.value
            gap = self._record_gap(
                description=(
                    f"Tool '{record.tool_name}' returned empty output "
                    f"(observation_id={observation_id})."
                ),
                related_task_id=subtask_id,
                gap_type=GapType.NOT_FOUND,
                status=GapStatus.UNRESOLVABLE,
                reason="empty_observation",
                observation_id=observation_id,
            )
            return {
                **self._diagnostic_payload(record),
                "evidence_ids": [],
                "gap_ids": [gap.gap_id],
                "candidate_count": 0,
            }

        # State 3: Tool execution succeeded, result failed to parse.
        if not outcome.parsed:
            record.tool_execution_status = ToolExecutionStatus.SUCCESS.value
            record.parse_status = ParseStatus.FAILED
            record.extraction_status = ExtractionStatus.PARSE_FAILED.value
            record.error_type = outcome.error_type or "ParseError"
            record.error_message = (
                outcome.error_message
                or f"Adapter {record.adapter_name} failed to parse payload."
            )
            diag = self._diagnostic_payload(record)
            log.exceptions.append(
                ExceptionRecord(
                    stage="adapter_parse",
                    error_type=record.error_type,
                    message=record.error_message,
                    subtask_id=subtask_id,
                    observation_id=observation_id,
                    details=diag,
                )
            )
            logger.warning("Observation ingestion failed (adapter_parse): %s", diag)
            gap = self._record_gap(
                description=(
                    f"Failed to parse output from '{record.tool_name}' via "
                    f"{record.adapter_name} (observation_id={observation_id}, "
                    f"{record.error_type}: {record.error_message}); raw output preserved."
                ),
                related_task_id=subtask_id,
                gap_type=GapType.UNQUERIED,
                status=GapStatus.OPEN,
                reason="unparseable_observation",
                observation_id=observation_id,
            )
            return {
                **diag,
                "evidence_ids": [],
                "gap_ids": [gap.gap_id],
                "candidate_count": 0,
            }

        # State 4: Tool execution & parsing succeeded, but 0 valid evidence items extracted.
        if not outcome.candidates:
            record.tool_execution_status = ToolExecutionStatus.SUCCESS.value
            record.parse_status = ParseStatus.SUCCESS
            record.extraction_status = ExtractionStatus.NO_EVIDENCE.value
            record.error_type = "NoExtractableEvidence"
            record.error_message = (
                f"Parsed {outcome.row_count} row(s) via {record.adapter_name}, "
                "but no extractable entity/fact evidence items were found."
            )
            diag = self._diagnostic_payload(record)
            log.exceptions.append(
                ExceptionRecord(
                    stage="evidence_extraction",
                    error_type=record.error_type,
                    message=record.error_message,
                    subtask_id=subtask_id,
                    observation_id=observation_id,
                    details=diag,
                )
            )
            logger.warning("Observation yielded no extractable evidence: %s", diag)
            gap = self._record_gap(
                description=(
                    f"Tool '{record.tool_name}' parsed cleanly via {record.adapter_name} "
                    f"(observation_id={observation_id}, rows={outcome.row_count}) "
                    "but yielded 0 extractable evidence items."
                ),
                related_task_id=subtask_id,
                gap_type=GapType.UNQUERIED,
                status=GapStatus.OPEN,
                reason="no_extractable_evidence",
                observation_id=observation_id,
            )
            return {
                **diag,
                "evidence_ids": [],
                "gap_ids": [gap.gap_id],
                "candidate_count": 0,
            }

        # (d) State 5: Route parsed candidates through Merge / Conflict / Insert + Associate.
        record.tool_execution_status = ToolExecutionStatus.SUCCESS.value
        record.parse_status = ParseStatus.SUCCESS
        evidence_ids: List[str] = []
        created_gap_ids: List[str] = []
        prev_collector = self._active_gap_collector
        self._active_gap_collector = created_gap_ids
        try:
            for candidate in outcome.candidates:
                item = self._ingest_fact(
                    candidate,
                    observation_id=observation_id,
                    subtask_id=subtask_id,
                )
                if item.evidence_id not in evidence_ids:
                    evidence_ids.append(item.evidence_id)
        except Exception as exc:
            record.extraction_status = ExtractionStatus.WRITE_FAILED.value
            record.error_type = type(exc).__name__
            record.error_message = str(exc)
            diag = self._diagnostic_payload(record)
            log.exceptions.append(
                ExceptionRecord(
                    stage="memory_write",
                    error_type=record.error_type,
                    message=record.error_message,
                    subtask_id=subtask_id,
                    observation_id=observation_id,
                    details=diag,
                )
            )
            logger.warning("Observation evidence write failed: %s", diag)
            self._active_gap_collector = prev_collector
            gap = self._record_gap(
                description=(
                    f"Failed writing extracted evidence from '{record.tool_name}' "
                    f"(observation_id={observation_id}, {record.error_type}: {record.error_message})."
                ),
                related_task_id=subtask_id,
                gap_type=GapType.UNQUERIED,
                status=GapStatus.OPEN,
                reason="evidence_write_failed",
                observation_id=observation_id,
            )
            if gap.gap_id not in created_gap_ids:
                created_gap_ids.append(gap.gap_id)
            return {
                **diag,
                "evidence_ids": evidence_ids,
                "gap_ids": created_gap_ids,
                "candidate_count": len(outcome.candidates),
            }
        finally:
            self._active_gap_collector = prev_collector

        record.extraction_status = ExtractionStatus.EXTRACTED.value
        return {
            **self._diagnostic_payload(record),
            "evidence_ids": evidence_ids,
            "gap_ids": created_gap_ids,
            "candidate_count": len(outcome.candidates),
        }

    def get_raw_observation(self, observation_id: str) -> Optional[ObservationRecord]:
        """Return the exact ObservationRecord stored in ExecutionLog by observation_id."""
        if self.execution_log is None:
            return None
        cached = self._observation_index.get(observation_id)
        if cached is not None:
            return cached
        for record in self.execution_log.observations:
            if record.observation_id == observation_id:
                return record
        return None

    # ------------------------------------------------------------------
    # Stage 3 Memory Maintenance & Cascade Invalidation
    # ------------------------------------------------------------------

    def _build_evidence_item(
        self,
        candidate: Dict[str, Any],
        *,
        observation_id: Optional[str] = None,
        status_override: Optional[EvidenceStatus] = None,
    ) -> EvidenceItem:
        evidence_id = self._next_id("ev", "_ev_seq")
        source = str(candidate.get("source") or "").strip()
        obs_id = observation_id if observation_id is not None else candidate.get("observation_id")
        clean_obs = str(obs_id).strip() if obs_id is not None and str(obs_id).strip() else None
        status = (
            status_override
            if status_override is not None
            else _coerce_evidence_status(candidate.get("status"), EvidenceStatus.VALID)
        )
        merged_sources = list(candidate.get("merged_sources") or [])
        if source:
            _append_unique(merged_sources, source)
        merged_obs = list(candidate.get("merged_observation_ids") or [])
        if clean_obs:
            _append_unique(merged_obs, clean_obs)
        return EvidenceItem(
            evidence_id=evidence_id,
            subject=str(candidate["subject"]).strip(),
            predicate=str(candidate["predicate"]).strip(),
            value=candidate["value"],
            source=source,
            scope=str(candidate.get("scope") or "global").strip() or "global",
            observation_id=clean_obs,
            timestamp=_clean_timestamp(candidate.get("timestamp")),
            status=status,
            merged_sources=merged_sources,
            merged_observation_ids=merged_obs,
            conflicts_with=list(candidate.get("conflicts_with") or []),
            associated_ids=list(candidate.get("associated_ids") or []),
        )

    def _op_insert(
        self,
        candidate: Dict[str, Any],
        *,
        observation_id: Optional[str] = None,
        auto_associate: bool = True,
        reason: str = "insert_evidence",
    ) -> EvidenceItem:
        wm, _ = self._require_initialized()
        item = self._build_evidence_item(candidate, observation_id=observation_id)
        wm.evidence_memory[item.evidence_id] = item
        self._record_mutation(
            target_type="evidence",
            target_id=item.evidence_id,
            operation="insert",
            op="insert",
            before=None,
            after=item.to_dict(),
            reason=reason,
            observation_id=item.observation_id,
            detail={
                "subject": item.subject,
                "predicate": item.predicate,
                "scope": item.scope,
                "timestamp": item.timestamp,
                "status": item.status.value,
            },
        )
        if auto_associate:
            self._auto_associate(item, observation_id=item.observation_id)
        return item

    def _op_merge(
        self,
        existing: EvidenceItem,
        candidate: Dict[str, Any],
        *,
        observation_id: Optional[str] = None,
        reason: str = "canonical_key_equivalent_merge",
    ) -> EvidenceItem:
        self._require_initialized()
        before = existing.to_dict()
        source = str(candidate.get("source") or "").strip()
        obs_id = observation_id if observation_id is not None else candidate.get("observation_id")
        incoming_status = _coerce_evidence_status(candidate.get("status"), EvidenceStatus.VALID)

        added_source = _append_unique(existing.merged_sources, source)
        added_obs = _append_unique(existing.merged_observation_ids, obs_id)
        upgraded = False
        if (
            existing.status == EvidenceStatus.PENDING_VERIFY
            and incoming_status == EvidenceStatus.VALID
        ):
            existing.status = EvidenceStatus.VALID
            upgraded = True

        self._record_mutation(
            target_type="evidence",
            target_id=existing.evidence_id,
            operation="merge",
            op="merge",
            before=before,
            after=existing.to_dict(),
            reason=reason,
            observation_id=obs_id,
            detail={
                "merged_source": source if added_source else None,
                "merged_observation_id": obs_id if added_obs else None,
                "upgraded_to_valid": upgraded,
            },
        )
        return existing

    def _op_associate(
        self,
        ev_a: EvidenceItem,
        ev_b: EvidenceItem,
        *,
        reason: str,
        observation_id: Optional[str] = None,
    ) -> bool:
        if ev_a.evidence_id == ev_b.evidence_id:
            return False
        if (
            ev_b.evidence_id in ev_a.associated_ids
            and ev_a.evidence_id in ev_b.associated_ids
        ):
            return False

        before_a = ev_a.to_dict()
        before_b = ev_b.to_dict()
        added_ab = _append_unique(ev_a.associated_ids, ev_b.evidence_id)
        added_ba = _append_unique(ev_b.associated_ids, ev_a.evidence_id)
        if not (added_ab or added_ba):
            return False

        detail = {
            "pair": [ev_a.evidence_id, ev_b.evidence_id],
            "reason": reason,
        }
        if added_ab:
            self._record_mutation(
                target_type="evidence",
                target_id=ev_a.evidence_id,
                operation="associate",
                op="associate",
                before=before_a,
                after=ev_a.to_dict(),
                reason=reason,
                observation_id=observation_id,
                detail=detail,
            )
        if added_ba:
            self._record_mutation(
                target_type="evidence",
                target_id=ev_b.evidence_id,
                operation="associate",
                op="associate",
                before=before_b,
                after=ev_b.to_dict(),
                reason=reason,
                observation_id=observation_id,
                detail=detail,
            )
        return True

    def _auto_associate(
        self,
        new_ev: EvidenceItem,
        *,
        observation_id: Optional[str] = None,
    ) -> List[str]:
        wm, _ = self._require_initialized()
        linked_ids: List[str] = []
        new_subj = _norm_text(new_ev.subject)
        new_pred = _norm_text(new_ev.predicate)
        new_scope = _norm_text(new_ev.scope or "global")
        new_ts = _norm_timestamp(new_ev.timestamp)
        new_val_token = _try_entity_ref_token(new_ev.value)

        for other in list(wm.evidence_memory.values()):
            if other.evidence_id == new_ev.evidence_id:
                continue
            if other.status == EvidenceStatus.INVALID:
                continue

            other_subj = _norm_text(other.subject)
            other_pred = _norm_text(other.predicate)
            other_scope = _norm_text(other.scope or "global")
            other_ts = _norm_timestamp(other.timestamp)

            # 1. Same (subject, predicate) with different scope OR different timestamp
            if new_subj == other_subj and new_pred == other_pred:
                if new_scope != other_scope or new_ts != other_ts:
                    if self._op_associate(
                        new_ev,
                        other,
                        reason="same_subject_predicate_diff_scope_or_time",
                        observation_id=observation_id,
                    ):
                        linked_ids.append(other.evidence_id)
                continue

            # 2. Cross-entity head-to-tail match: A.value == B.subject or B.value == A.subject
            other_val_token = _try_entity_ref_token(other.value)
            if (new_val_token is not None and new_val_token == other_subj) or (
                other_val_token is not None and other_val_token == new_subj
            ):
                if self._op_associate(
                    new_ev,
                    other,
                    reason="cross_entity_chain",
                    observation_id=observation_id,
                ):
                    linked_ids.append(other.evidence_id)

        return linked_ids

    def _op_conflict(
        self,
        conflicting_items: Sequence[EvidenceItem],
        candidate: Dict[str, Any],
        *,
        observation_id: Optional[str] = None,
        subtask_id: Optional[str] = None,
    ) -> EvidenceItem:
        wm, _ = self._require_initialized()
        new_ev = self._build_evidence_item(
            candidate,
            observation_id=observation_id,
            status_override=EvidenceStatus.CONFLICTED,
        )
        wm.evidence_memory[new_ev.evidence_id] = new_ev

        existing_ids = [item.evidence_id for item in conflicting_items]
        for existing in conflicting_items:
            _append_unique(new_ev.conflicts_with, existing.evidence_id)

        self._record_mutation(
            target_type="evidence",
            target_id=new_ev.evidence_id,
            operation="conflict",
            op="conflict",
            before=None,
            after=new_ev.to_dict(),
            reason="value_conflict_detected",
            observation_id=new_ev.observation_id,
            detail={
                "conflicts_with": list(new_ev.conflicts_with),
                "subject": new_ev.subject,
                "predicate": new_ev.predicate,
                "value": new_ev.value,
            },
        )

        for existing in conflicting_items:
            before = existing.to_dict()
            existing.status = EvidenceStatus.CONFLICTED
            _append_unique(existing.conflicts_with, new_ev.evidence_id)
            for sibling_id in existing_ids:
                if sibling_id != existing.evidence_id:
                    _append_unique(existing.conflicts_with, sibling_id)
            self._record_mutation(
                target_type="evidence",
                target_id=existing.evidence_id,
                operation="conflict",
                op="conflict",
                before=before,
                after=existing.to_dict(),
                reason="value_conflict_detected",
                observation_id=new_ev.observation_id,
                detail={
                    "conflicts_with": list(existing.conflicts_with),
                    "new_evidence_id": new_ev.evidence_id,
                },
            )

        all_ids = existing_ids + [new_ev.evidence_id]
        self._record_gap(
            description=(
                f"Evidence conflict on ({new_ev.subject}, {new_ev.predicate}, "
                f"scope={new_ev.scope}, timestamp={new_ev.timestamp}): "
                f"conflicting evidence IDs {all_ids}."
            ),
            related_task_id=subtask_id,
            gap_type=GapType.CONFLICT,
            status=GapStatus.OPEN,
            reason="evidence_conflict",
            observation_id=new_ev.observation_id,
            supporting_evidence_ids=all_ids,
        )

        for existing in conflicting_items:
            self._cascade_evidence_impact(
                existing.evidence_id,
                reason="evidence_conflicted",
                related_task_id=subtask_id,
                observation_id=new_ev.observation_id,
            )

        self._auto_associate(new_ev, observation_id=new_ev.observation_id)
        return new_ev

    def _ingest_fact(
        self,
        candidate: Dict[str, Any],
        *,
        observation_id: str,
        subtask_id: Optional[str] = None,
    ) -> EvidenceItem:
        """Route candidate fact through canonical-key Merge, Conflict, or Insert+Associate."""
        wm, _ = self._require_initialized()
        new_key = _canonical_key(
            candidate["subject"],
            candidate["predicate"],
            candidate.get("scope", "global"),
            _clean_timestamp(candidate.get("timestamp")),
        )

        same_key_items: List[EvidenceItem] = [
            ev
            for ev in wm.evidence_memory.values()
            if ev.status != EvidenceStatus.INVALID
            and _canonical_key(ev.subject, ev.predicate, ev.scope, ev.timestamp) == new_key
        ]

        if same_key_items:
            for existing in same_key_items:
                if _values_equivalent(existing.value, candidate["value"]):
                    return self._op_merge(
                        existing,
                        candidate,
                        observation_id=observation_id,
                    )
            return self._op_conflict(
                same_key_items,
                candidate,
                observation_id=observation_id,
                subtask_id=subtask_id,
            )

        return self._op_insert(
            candidate,
            observation_id=observation_id,
            auto_associate=True,
        )

    def _cascade_evidence_impact(
        self,
        evidence_id: str,
        *,
        reason: str,
        related_task_id: Optional[str] = None,
        observation_id: Optional[str] = None,
    ) -> List[str]:
        """Invalidate/reverify dependent valid reasonings via evidence_to_reasoning."""
        wm, _ = self._require_initialized()
        dependent_ids = list(wm.evidence_to_reasoning.get(evidence_id, []))
        affected: List[str] = []
        for reasoning_id in dependent_ids:
            rs = wm.reasoning_memory.get(reasoning_id)
            if rs is None or rs.status != ReasoningStatus.VALID:
                continue
            before = rs.to_dict()
            rs.status = ReasoningStatus.NEEDS_REVERIFY
            rs.updated_at = _utc_now_iso()
            self._record_mutation(
                target_type="reasoning",
                target_id=reasoning_id,
                operation="cascade_reverify",
                op="cascade_reverify",
                before=before,
                after=rs.to_dict(),
                reason=reason,
                observation_id=observation_id,
                detail={"trigger_evidence_id": evidence_id},
            )
            self._record_gap(
                description=(
                    f"Reasoning '{reasoning_id}' needs reverification because "
                    f"supporting evidence '{evidence_id}' became {reason}."
                ),
                related_task_id=rs.related_task_id or related_task_id,
                gap_type=GapType.NEEDS_REVERIFY,
                status=GapStatus.OPEN,
                reason=reason,
                observation_id=observation_id,
                supporting_evidence_ids=[evidence_id],
            )
            affected.append(reasoning_id)
        return affected

    def _add_reasoning(
        self,
        *,
        conclusion: str,
        supporting_evidence_ids: Sequence[str],
        related_task_id: Optional[str] = None,
        status: ReasoningStatus = ReasoningStatus.VALID,
        reason: str = "reasoning_insert",
        detail: Optional[Dict[str, Any]] = None,
    ) -> ReasoningItem:
        wm, _ = self._require_initialized()
        reasoning_id = self._next_id("rs", "_rs_seq")
        ev_ids: List[str] = []
        for eid in supporting_evidence_ids:
            _append_unique(ev_ids, eid)

        item = ReasoningItem(
            reasoning_id=reasoning_id,
            conclusion=str(conclusion).strip(),
            supporting_evidence_ids=ev_ids,
            related_task_id=related_task_id,
            status=status,
        )
        wm.reasoning_memory[reasoning_id] = item
        for eid in ev_ids:
            linked = wm.evidence_to_reasoning.setdefault(eid, [])
            _append_unique(linked, reasoning_id)

        mut_detail = {
            "supporting_evidence_ids": ev_ids,
            "status": item.status.value,
        }
        if detail:
            mut_detail.update(detail)
        self._record_mutation(
            target_type="reasoning",
            target_id=reasoning_id,
            operation="insert",
            op="insert",
            before=None,
            after=item.to_dict(),
            reason=reason,
            detail=mut_detail,
        )
        return item

    def _op_invalidate(
        self,
        evidence_id: str,
        *,
        reason: str = "invalidated",
        observation_id: Optional[str] = None,
        related_task_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        wm, _ = self._require_initialized()
        ev = wm.evidence_memory.get(evidence_id)
        if ev is None:
            return {"evidence_id": evidence_id, "invalidated": False, "cascaded_reasonings": []}

        if ev.status == EvidenceStatus.INVALID:
            return {"evidence_id": evidence_id, "invalidated": True, "cascaded_reasonings": []}

        before = ev.to_dict()
        ev.status = EvidenceStatus.INVALID
        self._record_mutation(
            target_type="evidence",
            target_id=evidence_id,
            operation="invalidate",
            op="invalidate",
            before=before,
            after=ev.to_dict(),
            reason=reason,
            observation_id=observation_id,
            detail={"previous_status": before.get("status")},
        )
        cascaded = self._cascade_evidence_impact(
            evidence_id,
            reason="evidence_invalidated",
            related_task_id=related_task_id,
            observation_id=observation_id,
        )
        return {
            "evidence_id": evidence_id,
            "invalidated": True,
            "cascaded_reasonings": cascaded,
        }

    def _apply_subtask_update(self, update: Dict[str, Any]) -> Optional[str]:
        wm, _ = self._require_initialized()
        subtask_id = str(update.get("subtask_id") or "").strip()
        if not subtask_id:
            return None

        target: Optional[SubtaskItem] = None
        for st in wm.task_memory.current_plan:
            if st.subtask_id == subtask_id:
                target = st
                break
        if target is None:
            return None

        before = target.to_dict()
        if "status" in update and update["status"] is not None:
            target.status = SubtaskStatus(str(update["status"]).strip())
        if update.get("increment_retry"):
            target.retry_count += 1
        elif "retry_count" in update and update["retry_count"] is not None:
            target.retry_count = int(update["retry_count"])
        if "notes" in update and update["notes"] is not None:
            target.notes = str(update["notes"])
        if "evaluation_status" in update and update["evaluation_status"] is not None:
            target.evaluation_status = str(update["evaluation_status"]).strip()
        if "description" in update and update["description"] is not None:
            target.description = str(update["description"])
        if "dependencies" in update and isinstance(update["dependencies"], list):
            target.dependencies = list(update["dependencies"])
        if "target_entities" in update and isinstance(update["target_entities"], list):
            target.target_entities = list(update["target_entities"])

        self._record_mutation(
            target_type="subtask",
            target_id=subtask_id,
            operation="update",
            op="update",
            before=before,
            after=target.to_dict(),
            reason=str(update.get("reason") or "subtask_update"),
            detail={"updated_fields": sorted(k for k in update.keys() if k != "subtask_id")},
        )
        return subtask_id

    def _apply_replan(
        self,
        new_plan_raw: Sequence[Any],
        *,
        reason: str = "replan",
    ) -> int:
        wm, log = self._require_initialized()
        before_task = wm.task_memory.to_dict()
        done_by_id: Dict[str, SubtaskItem] = {
            st.subtask_id: copy.deepcopy(st)
            for st in wm.task_memory.current_plan
            if st.status == SubtaskStatus.DONE
        }

        merged_plan: List[SubtaskItem] = []
        seen_ids: set[str] = set()
        for idx, raw in enumerate(new_plan_raw, start=1):
            candidate = _normalize_subtask(raw, idx)
            seen_ids.add(candidate.subtask_id)
            if candidate.subtask_id in done_by_id:
                # Preserve completed subtasks without resetting status/retry_count/notes.
                merged_plan.append(done_by_id[candidate.subtask_id])
            else:
                merged_plan.append(candidate)

        # Retain any previously completed subtasks omitted by the revised plan.
        retained_done = [
            st for st_id, st in done_by_id.items() if st_id not in seen_ids
        ]
        final_plan = retained_done + merged_plan

        wm.task_memory.current_plan = final_plan
        wm.task_memory.plan_version += 1
        new_version = wm.task_memory.plan_version

        log.plan_history.append(
            PlanHistoryRecord(
                plan_version=new_version,
                plan=copy.deepcopy(final_plan),
                reason=reason,
            )
        )
        self._record_mutation(
            target_type="task",
            target_id=wm.task_memory.task_id,
            operation="update",
            op="update",
            before=before_task,
            after=wm.task_memory.to_dict(),
            reason=reason,
            detail={
                "action": "replan",
                "plan_version": new_version,
                "preserved_done_ids": sorted(done_by_id.keys()),
            },
        )
        return new_version

    def _verify_pending_evidence(
        self,
        evidence_id: str,
        *,
        reason: str = "evidence_verified",
    ) -> bool:
        wm, _ = self._require_initialized()
        ev = wm.evidence_memory.get(evidence_id)
        if ev is None or ev.status != EvidenceStatus.PENDING_VERIFY:
            return False
        before = ev.to_dict()
        ev.status = EvidenceStatus.VALID
        self._record_mutation(
            target_type="evidence",
            target_id=evidence_id,
            operation="update",
            op="update",
            before=before,
            after=ev.to_dict(),
            reason=reason,
            detail={"action": "verify_pending_evidence", "new_status": EvidenceStatus.VALID.value},
        )
        return True

    def _op_update(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        updated_subtasks: List[str] = []
        verified_evidences: List[str] = []
        new_plan_version: Optional[int] = None

        if "subtask_id" in payload:
            sid = self._apply_subtask_update(payload)
            if sid:
                updated_subtasks.append(sid)

        for st_update in payload.get("subtask_updates") or []:
            if isinstance(st_update, dict):
                sid = self._apply_subtask_update(st_update)
                if sid:
                    updated_subtasks.append(sid)

        verify_ids: List[str] = []
        if payload.get("verify_evidence_id"):
            verify_ids.append(str(payload["verify_evidence_id"]).strip())
        for raw_vid in payload.get("verified_evidence_ids") or []:
            vid = raw_vid.get("evidence_id") if isinstance(raw_vid, dict) else raw_vid
            if vid:
                verify_ids.append(str(vid).strip())
        for vid in verify_ids:
            if self._verify_pending_evidence(vid, reason=str(payload.get("reason") or "evidence_verified")):
                verified_evidences.append(vid)

        new_plan = payload.get("new_plan")
        if new_plan is None:
            new_plan = payload.get("replan")
        if isinstance(new_plan, list):
            new_plan_version = self._apply_replan(
                new_plan,
                reason=str(payload.get("reason") or "replan"),
            )

        return {
            "updated_subtasks": updated_subtasks,
            "verified_evidences": verified_evidences,
            "plan_version": new_plan_version,
        }

    def update_memory(self, operation: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Execute one of the 6 core maintenance operations with full audit logging."""
        wm, _ = self._require_initialized()
        self._step += 1
        op_norm = str(operation or "").strip().lower()
        data = dict(payload or {})

        if op_norm == "insert":
            item = self._op_insert(
                data,
                observation_id=data.get("observation_id"),
                auto_associate=bool(data.get("auto_associate", True)),
                reason=str(data.get("reason") or "manual_insert"),
            )
            return {"operation": "insert", "evidence_id": item.evidence_id}

        if op_norm == "merge":
            target_id = str(data.get("target_evidence_id") or "").strip()
            existing = wm.evidence_memory.get(target_id) if target_id else None
            if existing is None:
                cand_key = _canonical_key(
                    data["subject"],
                    data["predicate"],
                    data.get("scope", "global"),
                    _clean_timestamp(data.get("timestamp")),
                )
                for ev in wm.evidence_memory.values():
                    if ev.status != EvidenceStatus.INVALID and _canonical_key(
                        ev.subject, ev.predicate, ev.scope, ev.timestamp
                    ) == cand_key:
                        existing = ev
                        break
            if existing is None:
                raise KeyError(f"Merge target evidence not found: {target_id or data.get('subject')}")
            merged = self._op_merge(
                existing,
                data,
                observation_id=data.get("observation_id"),
                reason=str(data.get("reason") or "manual_merge"),
            )
            return {"operation": "merge", "evidence_id": merged.evidence_id}

        if op_norm == "associate":
            id_a = str(data.get("evidence_id_a") or "").strip()
            id_b = str(data.get("evidence_id_b") or "").strip()
            ev_a = wm.evidence_memory.get(id_a)
            ev_b = wm.evidence_memory.get(id_b)
            if ev_a is None or ev_b is None:
                raise KeyError(f"Associate evidence IDs not found: {id_a}, {id_b}")
            linked = self._op_associate(
                ev_a,
                ev_b,
                reason=str(data.get("reason") or "manual_associate"),
                observation_id=data.get("observation_id"),
            )
            return {"operation": "associate", "linked": linked, "pair": [id_a, id_b]}

        if op_norm == "conflict":
            conf_ids = [str(eid).strip() for eid in data.get("conflicting_evidence_ids") or [] if str(eid).strip()]
            existing_items = [wm.evidence_memory[eid] for eid in conf_ids if eid in wm.evidence_memory]
            if not existing_items:
                raise KeyError(f"Conflict target evidence IDs not found: {conf_ids}")
            candidate = data.get("candidate") if isinstance(data.get("candidate"), dict) else data
            new_ev = self._op_conflict(
                existing_items,
                candidate,
                observation_id=data.get("observation_id"),
                subtask_id=data.get("subtask_id"),
            )
            return {
                "operation": "conflict",
                "evidence_id": new_ev.evidence_id,
                "conflicts_with": list(new_ev.conflicts_with),
            }

        if op_norm in ("update", "replan"):
            if op_norm == "replan" and "new_plan" not in data and "plan" in data:
                data["new_plan"] = data["plan"]
            res = self._op_update(data)
            return {"operation": "update", **res}

        if op_norm == "invalidate":
            evidence_id = str(data.get("evidence_id") or "").strip()
            res = self._op_invalidate(
                evidence_id,
                reason=str(data.get("reason") or "manual_invalidate"),
                observation_id=data.get("observation_id"),
                related_task_id=data.get("related_task_id"),
            )
            return {"operation": "invalidate", **res}

        raise ValueError(f"Unsupported update_memory operation: {operation!r}")

    # ------------------------------------------------------------------
    # Stage 3 Feedback Validation & Application
    # ------------------------------------------------------------------

    def apply_feedback(self, feedback: Dict[str, Any]) -> Dict[str, Any]:
        """Persist raw feedback and apply validated updates in strict A -> B -> C order."""
        wm, log = self._require_initialized()
        self._step += 1
        fb = dict(feedback or {})

        # Persist complete raw feedback first.
        log.eval_feedbacks.append(
            EvalFeedbackRecord(
                step_index=self._step,
                feedback=copy.deepcopy(fb),
                subtask_id=fb.get("subtask_id"),
                summary=str(fb.get("summary") or ""),
            )
        )

        rejected_evidences: List[Dict[str, Any]] = []
        for forbidden_key in ("new_evidences", "speculated_evidences", "evidence_inserts"):
            if fb.get(forbidden_key):
                rejected_evidences.append(
                    {
                        "field": forbidden_key,
                        "reason": "Direct LLM/feedback writes to EvidenceMemory are prohibited.",
                    }
                )
                self._record_mutation(
                    target_type="evidence",
                    target_id="BLOCKED",
                    operation="reject_speculative_evidence",
                    op="reject_speculative_evidence",
                    before=None,
                    after=None,
                    reason="anti_hallucination_guard",
                    detail={"field": forbidden_key},
                )

        # Step A: Process evidence invalidations and pending_verify promotions.
        invalidated_results: List[Dict[str, Any]] = []
        for entry in fb.get("invalidated_evidence") or []:
            if isinstance(entry, dict):
                eid = str(entry.get("evidence_id") or "").strip()
                reason = str(entry.get("reason") or "feedback_invalidated")
            else:
                eid = str(entry).strip()
                reason = "feedback_invalidated"
            if eid:
                invalidated_results.append(
                    self._op_invalidate(
                        eid,
                        reason=reason,
                        related_task_id=fb.get("subtask_id"),
                    )
                )

        verified_evidence_ids: List[str] = []
        for entry in fb.get("verified_evidence_ids") or []:
            eid = str(entry.get("evidence_id") if isinstance(entry, dict) else entry).strip()
            if eid and self._verify_pending_evidence(eid, reason="feedback_verified"):
                verified_evidence_ids.append(eid)

        # Step B: Validate and apply new_reasonings (anti-hallucination guard).
        accepted_reasonings: List[Dict[str, Any]] = []
        rejected_reasonings: List[Dict[str, Any]] = []
        for raw_rs in fb.get("new_reasonings") or []:
            if not isinstance(raw_rs, dict):
                rejected_reasonings.append(
                    {"raw": raw_rs, "reason": "Reasoning payload must be a dict."}
                )
                continue
            conclusion = str(raw_rs.get("conclusion") or "").strip()
            ref_ids = [
                str(eid).strip()
                for eid in (raw_rs.get("supporting_evidence_ids") or [])
                if str(eid).strip()
            ]
            related_tid = raw_rs.get("related_task_id") or fb.get("subtask_id")

            rejection_reason = ""
            if not conclusion:
                rejection_reason = "Empty conclusion is not allowed."
            elif not ref_ids:
                rejection_reason = "supporting_evidence_ids cannot be empty."
            else:
                missing = [eid for eid in ref_ids if eid not in wm.evidence_memory]
                if missing:
                    rejection_reason = f"Referenced evidence_id(s) do not exist: {missing}."
                else:
                    bad = [
                        f"{eid}({wm.evidence_memory[eid].status.value})"
                        for eid in ref_ids
                        if wm.evidence_memory[eid].status
                        in (EvidenceStatus.CONFLICTED, EvidenceStatus.INVALID)
                    ]
                    if bad:
                        rejection_reason = (
                            f"Referenced evidence has conflicted/invalid status: {bad}."
                        )

            if rejection_reason:
                rejected_reasonings.append(
                    {
                        "conclusion": conclusion,
                        "supporting_evidence_ids": ref_ids,
                        "reason": rejection_reason,
                    }
                )
                self._record_mutation(
                    target_type="reasoning",
                    target_id="REJECTED",
                    operation="reject_reasoning",
                    op="reject_reasoning",
                    before=None,
                    after=None,
                    reason=rejection_reason,
                    detail={
                        "conclusion": conclusion,
                        "supporting_evidence_ids": ref_ids,
                    },
                )
                continue

            pending_refs = [
                eid
                for eid in ref_ids
                if wm.evidence_memory[eid].status == EvidenceStatus.PENDING_VERIFY
            ]
            if pending_refs:
                rs_status = ReasoningStatus.NEEDS_REVERIFY
                note = (
                    f"Downgraded to needs_reverify due to pending_verify "
                    f"supporting evidence: {pending_refs}"
                )
            else:
                rs_status = ReasoningStatus.VALID
                note = "All supporting evidences are valid."

            rs_item = self._add_reasoning(
                conclusion=conclusion,
                supporting_evidence_ids=ref_ids,
                related_task_id=related_tid,
                status=rs_status,
                reason="apply_feedback_reasoning",
                detail={"note": note, "pending_evidence_ids": pending_refs},
            )
            accepted_reasonings.append(
                {
                    "reasoning_id": rs_item.reasoning_id,
                    "status": rs_item.status.value,
                    "note": note,
                }
            )

        # Step C: Subtask updates, replan (if any), gap resolution, and new gaps.
        updated_subtasks: List[str] = []
        for st_update in fb.get("subtask_updates") or []:
            if isinstance(st_update, dict):
                sid = self._apply_subtask_update(st_update)
                if sid:
                    updated_subtasks.append(sid)

        plan_version: Optional[int] = None
        new_plan = fb.get("new_plan") or fb.get("replan")
        if isinstance(new_plan, list):
            plan_version = self._apply_replan(
                new_plan,
                reason=str(fb.get("replan_reason") or "feedback_replan"),
            )

        resolved_gap_ids: List[str] = []
        for raw_gid in fb.get("resolved_gap_ids") or []:
            gid = str(raw_gid).strip()
            gap = wm.gap_memory.get(gid)
            if gap is None or gap.status == GapStatus.RESOLVED:
                continue
            before = gap.to_dict()
            gap.status = GapStatus.RESOLVED
            gap.updated_at = _utc_now_iso()
            self._record_mutation(
                target_type="gap",
                target_id=gid,
                operation="resolve",
                op="resolve",
                before=before,
                after=gap.to_dict(),
                reason="feedback_resolved_gap",
                detail={"previous_status": before.get("status")},
            )
            resolved_gap_ids.append(gid)

        created_gap_ids: List[str] = []
        for raw_gap in fb.get("new_gaps") or []:
            if isinstance(raw_gap, dict):
                desc = str(raw_gap.get("description") or "").strip()
                if not desc:
                    continue
                gtype = GapType(str(raw_gap.get("gap_type") or GapType.UNQUERIED.value))
                gstatus = GapStatus(str(raw_gap.get("status") or GapStatus.OPEN.value))
                rel_tid = raw_gap.get("related_task_id") or fb.get("subtask_id")
                sup_ids = list(raw_gap.get("supporting_evidence_ids") or [])
            else:
                desc = str(raw_gap).strip()
                if not desc:
                    continue
                gtype = GapType.UNQUERIED
                gstatus = GapStatus.OPEN
                rel_tid = fb.get("subtask_id")
                sup_ids = []
            gap_obj = self._record_gap(
                description=desc,
                related_task_id=rel_tid,
                gap_type=gtype,
                status=gstatus,
                reason="feedback_new_gap",
                supporting_evidence_ids=sup_ids,
            )
            created_gap_ids.append(gap_obj.gap_id)

        return {
            "step": self._step,
            "invalidated_evidence": invalidated_results,
            "verified_evidence_ids": verified_evidence_ids,
            "accepted_reasonings": accepted_reasonings,
            "rejected_reasonings": rejected_reasonings,
            "rejected_evidences": rejected_evidences,
            "updated_subtasks": updated_subtasks,
            "plan_version": plan_version,
            "resolved_gap_ids": resolved_gap_ids,
            "created_gap_ids": created_gap_ids,
        }

    # ------------------------------------------------------------------
    # Stage 4 Memory Retrieval, Context Building & Snapshot Export
    # ------------------------------------------------------------------

    def _build_invariants(self) -> Dict[str, Any]:
        """Collect mandatory invariants preserved across every role and mode."""
        wm, _ = self._require_initialized()
        unresolved_conflict_gaps: List[Dict[str, Any]] = []
        conflict_ev_ids: List[str] = []

        for gap in wm.gap_memory.values():
            if gap.gap_type == GapType.CONFLICT and gap.status != GapStatus.RESOLVED:
                unresolved_conflict_gaps.append(gap.to_dict())
                for eid in gap.supporting_evidence_ids:
                    _append_unique(conflict_ev_ids, eid)

        for ev in wm.evidence_memory.values():
            if ev.status == EvidenceStatus.CONFLICTED:
                _append_unique(conflict_ev_ids, ev.evidence_id)

        conflict_evidences = [
            wm.evidence_memory[eid].to_dict()
            for eid in conflict_ev_ids
            if eid in wm.evidence_memory
        ]

        return {
            "task_id": wm.task_memory.task_id,
            "original_question": wm.task_memory.original_question,
            "goal": wm.task_memory.goal,
            "constraints": list(wm.task_memory.constraints),
            "plan_version": wm.task_memory.plan_version,
            "unresolved_conflict_gaps": unresolved_conflict_gaps,
            "conflict_evidences": conflict_evidences,
            "decision_gates": [g.to_dict() for g in wm.decision_gates],
        }

    # ------------------------------------------------------------------
    # Memory-Constrained Control: Deterministic Gates & Answer Grounding
    # ------------------------------------------------------------------

    def _add_decision_gate(
        self,
        *,
        gate_type: str,
        action: str,
        reason: str,
        prohibited_actions: List[str],
        supporting_evidence_ids: List[str],
    ) -> Optional[DecisionGate]:
        wm, _ = self._require_initialized()
        for existing in wm.decision_gates:
            if existing.gate_type == gate_type and existing.action == action:
                return None

        gate_id = self._next_id("gate", "_gate_seq")
        gate = DecisionGate(
            gate_id=gate_id,
            gate_type=gate_type,
            action=action,
            reason=reason,
            prohibited_actions=list(prohibited_actions),
            supporting_evidence_ids=list(supporting_evidence_ids),
        )
        wm.decision_gates.append(gate)
        self._record_mutation(
            target_type="gate",
            target_id=gate_id,
            operation="create",
            op="insert",
            before=None,
            after=gate.to_dict(),
            reason=gate_type,
            detail={"action": action, "prohibited_actions": list(prohibited_actions)},
        )
        return gate

    def evaluate_memory_gates(self) -> List[DecisionGate]:
        """Deterministically derive terminal/constraining control gates from WorkingMemory."""
        wm, log = self._require_initialized()
        ev_values = [
            ev for ev in wm.evidence_memory.values() if ev.status != EvidenceStatus.INVALID
        ]
        ev_subjects_lower = {ev.subject.strip().lower() for ev in ev_values}
        constraints_lower = {c.strip().lower() for c in wm.task_memory.constraints}

        has_source_lookup = any(
            obs.tool_name.strip().lower() == "scenario.source_status_lookup"
            for obs in log.observations
        )
        has_d_source = (
            "d_source" in ev_subjects_lower
            or "d_source" in constraints_lower
            or has_source_lookup
        )

        # Gate 1: Required infrastructure source unavailable (D_SOURCE)
        if has_d_source:
            unavail_evs = [
                ev
                for ev in ev_values
                if ev.subject.strip().lower() in ("mysql", "neo4j", "rules")
                and ev.predicate == "status"
                and str(ev.value).strip().lower() in ("不可用", "unavailable")
            ]
            if unavail_evs:
                bad_srcs = sorted({ev.subject for ev in unavail_evs})
                self._add_decision_gate(
                    gate_type="required_source_unavailable",
                    action="terminal_abstain",
                    reason=(
                        f"D_SOURCE triggered: required data source(s) {bad_srcs} "
                        "are unavailable at decision time; must abstain and cannot recommend interception."
                    ),
                    prohibited_actions=["intercept_recommendation"],
                    supporting_evidence_ids=[ev.evidence_id for ev in unavail_evs],
                )

        obs_lookups = [
            obs
            for obs in log.observations
            if obs.tool_name.strip().lower() == "scenario.observation_lookup"
        ]
        clean_obs_lookup = any(
            _enum_str(obs.tool_execution_status) == "success"
            and obs.parse_status in (ParseStatus.SUCCESS, ParseStatus.EMPTY)
            for obs in obs_lookups
        )
        failed_obs_lookup = any(
            _enum_str(obs.tool_execution_status) == "failed"
            or obs.parse_status == ParseStatus.FAILED
            for obs in obs_lookups
        )
        has_obs_consensus = (
            "obs_consensus" in ev_subjects_lower or "obs_consensus" in constraints_lower
        )

        if clean_obs_lookup and not failed_obs_lookup and has_obs_consensus:
            # Map each arrived observation report ID -> its metadata evidences
            report_ids = {
                ev.subject
                for ev in ev_values
                if ev.predicate == "observes_track"
            }
            valid_groups: set[str] = set()
            group_ev_ids: List[str] = []
            for rep_id in sorted(report_ids):
                rep_evs = [ev for ev in ev_values if ev.subject == rep_id]
                low_quality = any(
                    ev.predicate == "report_quality"
                    and str(ev.value).strip().lower() in ("无效", "invalid")
                    for ev in rep_evs
                )
                unavail_receipt = any(
                    ev.predicate in ("source_status_at_receipt", "source_status")
                    and str(ev.value).strip().lower() in ("不可用", "unavailable")
                    for ev in rep_evs
                )
                if low_quality or unavail_receipt:
                    continue
                grp_ev = next(
                    (ev for ev in rep_evs if ev.predicate == "independence_group"),
                    None,
                )
                if grp_ev is None:
                    grp_ev = next(
                        (ev for ev in rep_evs if ev.predicate == "source_id"),
                        None,
                    )
                if grp_ev is not None:
                    valid_groups.add(str(grp_ev.value).strip().upper())
                    group_ev_ids.append(grp_ev.evidence_id)
                elif rep_evs:
                    valid_groups.add(str(rep_evs[0].source or rep_id).strip().upper())
                    group_ev_ids.append(rep_evs[0].evidence_id)

            # Gate 2: Insufficient independent observation sources (< 2 per OBS_CONSENSUS)
            if len(valid_groups) < 2:
                self._add_decision_gate(
                    gate_type="insufficient_independent_evidence",
                    action="terminal_abstain",
                    reason=(
                        f"OBS_CONSENSUS requires >=2 valid independent observation groups, "
                        f"but only {len(valid_groups)} ({sorted(valid_groups)}) arrived by decision time; "
                        "target identity cannot be confirmed and no intercept decision can be issued."
                    ),
                    prohibited_actions=["intercept_recommendation"],
                    supporting_evidence_ids=group_ev_ids,
                )

            # Gate 3: Conflicting observation claims across reports
            conflicted_obs = [
                ev
                for ev in ev_values
                if ev.status == EvidenceStatus.CONFLICTED
                and ev.predicate
                in ("reported_equipment_id", "reported_threat_class", "reported_zone_id")
            ]
            if conflicted_obs:
                self._add_decision_gate(
                    gate_type="observation_field_conflict",
                    action="terminal_conflict",
                    reason=(
                        "Conflicting observation claims detected on core track identity fields "
                        f"({sorted({ev.predicate for ev in conflicted_obs})}); cannot confirm target or recommend interception."
                    ),
                    prohibited_actions=["intercept_recommendation"],
                    supporting_evidence_ids=[ev.evidence_id for ev in conflicted_obs],
                )

        return list(wm.decision_gates)

    def verify_final_answer(
        self,
        final_answer: str,
        final_claims: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Deterministically verify final answer & claims against WorkingMemory and active gates."""
        wm, _ = self._require_initialized()
        violations: List[str] = []
        ans_text = str(final_answer or "").strip()

        # 1. Grounded final_claims verification
        for idx, claim in enumerate(final_claims or []):
            if not isinstance(claim, dict):
                violations.append(f"final_claims[{idx}] must be an object.")
                continue
            for eid in claim.get("supporting_evidence_ids") or []:
                eid_str = str(eid).strip()
                if not eid_str:
                    continue
                ev = wm.evidence_memory.get(eid_str)
                if ev is None:
                    violations.append(
                        f"final_claims[{idx}] cites non-existent evidence_id={eid_str}"
                    )
                elif ev.status != EvidenceStatus.VALID:
                    violations.append(
                        f"final_claims[{idx}] cites non-valid evidence_id={eid_str} (status={ev.status.value})"
                    )
            for rid in claim.get("supporting_reasoning_ids") or []:
                rid_str = str(rid).strip()
                if not rid_str:
                    continue
                rs = wm.reasoning_memory.get(rid_str)
                if rs is None:
                    violations.append(
                        f"final_claims[{idx}] cites non-existent reasoning_id={rid_str}"
                    )
                elif rs.status != ReasoningStatus.VALID:
                    violations.append(
                        f"final_claims[{idx}] cites non-valid reasoning_id={rid_str} (status={rs.status.value})"
                    )

        clauses = [c.strip() for c in re.split(r"[。；;\n]+", ans_text) if c.strip()]

        # 2. Unsupported infrastructure source availability claim check
        evidenced_infra = {
            ev.subject.strip().lower()
            for ev in wm.evidence_memory.values()
            if ev.status == EvidenceStatus.VALID
            and ev.subject.strip().lower() in ("mysql", "neo4j", "rules")
            and ev.predicate == "status"
        }
        rule_or_unverified_markers = (
            "若",
            "如果",
            "处于故障窗口时",
            "触发条件",
            "d_source（",
            "d_source(",
            "未核查",
            "未查询",
            "尚未核查",
            "尚未查询",
            "未能查询",
            "未获取",
            "禁止",
            "只能回答证据不足",
        )
        avail_re = re.compile(
            r"(?:(?<!不)(?<!均不)(?<!暂不)可用|均?无故障(?:窗口)?|不处于故障|未处于故障|均正常|(?<!un)available\b|no fault window|operational)",
            re.IGNORECASE,
        )
        missing_claimed: List[str] = []
        for clause in clauses:
            clow = clause.lower()
            if any(m in clow for m in rule_or_unverified_markers) or re.search(
                r"当.*不可用", clause
            ):
                continue
            mentioned = [
                src
                for src in ("mysql", "neo4j", "rules")
                if re.search(rf"(?<![a-z0-9_]){src}(?![a-z0-9_])", clow)
            ]
            if not mentioned:
                continue
            if avail_re.search(clause):
                for src in mentioned:
                    if src not in evidenced_infra and src not in missing_claimed:
                        missing_claimed.append(src)
        if missing_claimed:
            violations.append(
                "unsupported_source_status_claim: final_answer asserts availability/no-fault status for "
                f"{missing_claimed} without status evidence in EvidenceMemory"
            )

        # 3a. Terminal gate prohibition consistency
        prohibit_intercept = any(
            "intercept_recommendation" in g.prohibited_actions
            for g in wm.decision_gates
        )
        if prohibit_intercept and ans_text:
            negated_clause_markers = (
                "不得",
                "不能",
                "暂不能",
                "禁止",
                "不可给出",
                "不推荐",
                "不执行拦截",
                "不予拦截",
                "无法给出拦截",
                "不得给出拦截",
                "不构成",
                "无需",
                "不成立",
                "不触发",
                "未触发",
                "不适用",
                "不满足",
                "不追加",
                "不建议双发齐射",
                "do not recommend",
                "cannot intercept",
                "no intercept",
            )
            intercept_rec_re = re.compile(
                r"(?:推荐拦截弹\s*[=：:]|首选拦截|推荐武器\s*[=：:]|建议双发齐射|"
                r"调用[「“\"『]?(?:RM|BM)\d+|采用[^\n。；;]{0,20}拦截弹[^\n。；;]{0,10}拦截|"
                r"应优先采取[^\n。；;]{0,25}拦截)"
            )
            for clause in clauses:
                clow = clause.lower()
                if any(neg in clow for neg in negated_clause_markers):
                    continue
                if intercept_rec_re.search(clause):
                    violations.append(
                        "gate_violation: active terminal memory gate(s) prohibit intercept recommendation, "
                        f"but final_answer affirmatively recommends interception ({clause[:80]})"
                    )
                    break

        # 3b. Reasoning-to-answer polarity consistency (R16 / 建议双发齐射)
        r16_negated_ids = [
            rs.reasoning_id
            for rs in wm.reasoning_memory.values()
            if rs.status == ReasoningStatus.VALID
            and ("r16" in rs.conclusion.lower() or "双发齐射" in rs.conclusion)
            and any(
                neg in rs.conclusion.lower()
                for neg in (
                    "不成立",
                    "不触发",
                    "未触发",
                    "不适用",
                    "不满足",
                    "不追加",
                    "not triggered",
                    "not apply",
                    "does not apply",
                    "no 建议双发齐射",
                )
            )
        ]
        if r16_negated_ids and "建议双发齐射" in ans_text:
            salvo_neg_markers = (
                "不建议双发齐射",
                "不成立",
                "不触发",
                "未触发",
                "不适用",
                "不追加",
                "无需",
            )
            for clause in clauses:
                if "建议双发齐射" not in clause:
                    continue
                if any(m in clause for m in salvo_neg_markers) or re.search(
                    r"(?:若|如果|如)[^。；;]*建议双发齐射", clause
                ):
                    continue
                violations.append(
                    f"reasoning_answer_contradiction: ReasoningMemory ({r16_negated_ids}) concluded "
                    "R16/建议双发齐射 does not apply, but final_answer affirmatively recommends 建议双发齐射"
                )
                break

        return {"passed": len(violations) == 0, "violations": violations}

    def _select_memory_for_role(
        self,
        *,
        role: str,
        full_view: Dict[str, Any],
        subtask_id: Optional[str] = None,
        focus_entities: Optional[Sequence[str]] = None,
        evidence_ids: Optional[Sequence[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Phase-2 extension slot for role/task/entity/evidence-scoped selection.

        TODO (Phase-2 selective retrieval):
        - Filter ``task_plan`` by ``subtask_id`` and its dependency chain.
        - Filter ``evidence_memory`` by ``focus_entities``, ``evidence_ids``,
          and 1-hop ``associated_ids`` / ``conflicts_with`` neighbors.
        - Filter ``reasoning_memory`` via ``evidence_to_reasoning`` and role focus.
        - Customize ``gap_memory`` priority by ``role`` (planner vs executor vs evaluator).
        """
        if self._selective_selector is None:
            return None
        wm, _ = self._require_initialized()
        return self._selective_selector(
            working_memory=wm,
            role=role,
            full_view=full_view,
            subtask_id=subtask_id,
            focus_entities=list(focus_entities or []),
            evidence_ids=list(evidence_ids or []),
        )

    def retrieve_memory(
        self,
        role: str = "general",
        mode: str = "full",
        subtask_id: Optional[str] = None,
        focus_entities: Optional[Sequence[str]] = None,
        evidence_ids: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Retrieve structured WorkingMemory for a given role and mode."""
        wm, _ = self._require_initialized()
        mode_norm = str(mode or "full").strip().lower()
        if mode_norm not in ("full", "selective"):
            raise ValueError(f"Unsupported retrieve_memory mode: {mode!r}")

        invariants = self._build_invariants()
        full_view: Dict[str, Any] = {
            "invariants": invariants,
            "task_plan": [st.to_dict() for st in wm.task_memory.current_plan],
            "evidence_memory": [
                ev.to_dict()
                for ev in wm.evidence_memory.values()
                if ev.status != EvidenceStatus.INVALID
            ],
            "reasoning_memory": [
                rs.to_dict()
                for rs in wm.reasoning_memory.values()
                if rs.status != ReasoningStatus.INVALID
            ],
            "gap_memory": [
                g.to_dict()
                for g in wm.gap_memory.values()
                if g.status != GapStatus.RESOLVED
            ],
            "meta": {
                "role": str(role or "general"),
                "mode": mode_norm,
                "subtask_id": subtask_id,
                "focus_entities": list(focus_entities or []),
                "evidence_ids": list(evidence_ids or []),
                "selective_fallback": False,
            },
        }

        if mode_norm == "full":
            return full_view

        selected = self._select_memory_for_role(
            role=str(role or "general"),
            full_view=full_view,
            subtask_id=subtask_id,
            focus_entities=focus_entities,
            evidence_ids=evidence_ids,
        )
        if selected is None:
            full_view["meta"]["selective_fallback"] = True
            return full_view

        # Always enforce invariants and ensure conflict gaps/evidences are never dropped.
        result = copy.deepcopy(selected)
        result["invariants"] = invariants
        result.setdefault("task_plan", full_view["task_plan"])

        ev_list = list(result.get("evidence_memory") or [])
        present_ev_ids = {item.get("evidence_id") for item in ev_list if isinstance(item, dict)}
        for conf_ev in invariants["conflict_evidences"]:
            if conf_ev.get("evidence_id") not in present_ev_ids:
                ev_list.append(conf_ev)
                present_ev_ids.add(conf_ev.get("evidence_id"))
        result["evidence_memory"] = ev_list

        result.setdefault("reasoning_memory", [])

        gap_list = list(result.get("gap_memory") or [])
        present_gap_ids = {item.get("gap_id") for item in gap_list if isinstance(item, dict)}
        for conf_gap in invariants["unresolved_conflict_gaps"]:
            if conf_gap.get("gap_id") not in present_gap_ids:
                gap_list.append(conf_gap)
                present_gap_ids.add(conf_gap.get("gap_id"))
        result["gap_memory"] = gap_list

        result["meta"] = {
            "role": str(role or "general"),
            "mode": mode_norm,
            "subtask_id": subtask_id,
            "focus_entities": list(focus_entities or []),
            "evidence_ids": list(evidence_ids or []),
            "selective_fallback": False,
        }
        return result

    def build_context(
        self,
        role: str = "general",
        mode: str = "full",
        subtask_id: Optional[str] = None,
        focus_entities: Optional[Sequence[str]] = None,
        evidence_ids: Optional[Sequence[str]] = None,
    ) -> str:
        """Render retrieved structured WorkingMemory into compact LLM-ready text."""
        _, log = self._require_initialized()
        view = self.retrieve_memory(
            role=role,
            mode=mode,
            subtask_id=subtask_id,
            focus_entities=focus_entities,
            evidence_ids=evidence_ids,
        )
        inv = view["invariants"]
        meta = view["meta"]

        mode_label = meta["mode"] + ("(fallback->full)" if meta.get("selective_fallback") else "")
        lines: List[str] = [
            f"=== WorkingMemory Context [role={meta['role']} | mode={mode_label} | plan_v{inv['plan_version']}] ===",
            "[Task]",
            f"- task_id: {inv['task_id']}",
            f"- original_question: {inv['original_question']}",
        ]
        if inv.get("goal"):
            lines.append(f"- goal: {inv['goal']}")
        if inv.get("constraints"):
            lines.append(f"- constraints: {', '.join(str(c) for c in inv['constraints'])}")

        task_plan = view.get("task_plan") or []
        lines.append(f"\n[Plan] ({len(task_plan)} subtasks)")
        if not task_plan:
            lines.append("- (none)")
        else:
            for st in task_plan:
                sid = st.get("subtask_id", "")
                status = _enum_str(st.get("status", "pending"))
                desc = st.get("description", "")
                marker = " <-- CURRENT" if subtask_id and sid == subtask_id else ""
                extras: List[str] = []
                if st.get("dependencies"):
                    extras.append(f"deps={st['dependencies']}")
                if st.get("target_entities"):
                    extras.append(f"entities={st['target_entities']}")
                if st.get("retry_count"):
                    extras.append(f"retries={st['retry_count']}")
                if st.get("notes"):
                    extras.append(f"notes={st['notes']}")
                extra_str = f" ({'; '.join(extras)})" if extras else ""
                lines.append(f"- [{status}] {sid}: {desc}{extra_str}{marker}")

        active_gates = inv.get("decision_gates") or []
        if active_gates:
            lines.append(f"\n[Active Memory Gates] ({len(active_gates)} gates)")
            for gt in active_gates:
                prohib = gt.get("prohibited_actions") or []
                ev_refs = gt.get("supporting_evidence_ids") or []
                lines.append(
                    f"- [{gt.get('gate_id')} | {gt.get('action')} | {gt.get('gate_type')}] "
                    f"{gt.get('reason')} (prohibited={prohib}, evidence={ev_refs})"
                )

        conflict_gaps = inv.get("unresolved_conflict_gaps") or []
        conflict_evs = inv.get("conflict_evidences") or []
        if conflict_gaps or conflict_evs:
            lines.append(
                f"\n[Unresolved Conflicts] ({len(conflict_gaps)} gaps, {len(conflict_evs)} evidences)"
            )
            for cg in conflict_gaps:
                lines.append(
                    f"- [{cg.get('gap_id')} | {_enum_str(cg.get('status', 'open'))}] {cg.get('description')} "
                    f"(evidence={cg.get('supporting_evidence_ids', [])})"
                )
            for ce in conflict_evs:
                ts_part = f" | ts={ce['timestamp']}" if ce.get("timestamp") is not None else ""
                lines.append(
                    f"- [{ce.get('evidence_id')} | {_enum_str(ce.get('status', 'conflicted'))}] "
                    f"({ce.get('subject')}, {ce.get('predicate')}) = {ce.get('value')!r} "
                    f"| src={ce.get('merged_sources') or ce.get('source')}"
                    f"{ts_part} | conflicts_with={ce.get('conflicts_with', [])}"
                )

        evidences = view.get("evidence_memory") or []
        lines.append(f"\n[Evidence Memory] ({len(evidences)} items)")
        if not evidences:
            lines.append("- (none)")
        else:
            for ev in evidences:
                src_info = ev.get("merged_sources") or ([ev["source"]] if ev.get("source") else [])
                parts = [
                    f"- [{ev.get('evidence_id')} | {_enum_str(ev.get('status', 'valid'))}] "
                    f"({ev.get('subject')}, {ev.get('predicate')}) = {ev.get('value')!r}",
                    f"src={src_info}",
                    f"scope={ev.get('scope', 'global')}",
                ]
                if ev.get("timestamp") is not None:
                    parts.append(f"ts={ev['timestamp']}")
                if ev.get("conflicts_with"):
                    parts.append(f"conflicts={ev['conflicts_with']}")
                if ev.get("associated_ids"):
                    parts.append(f"assoc={ev['associated_ids']}")
                lines.append(" | ".join(parts))

        reasonings = view.get("reasoning_memory") or []
        lines.append(f"\n[Reasoning Memory] ({len(reasonings)} items)")
        if not reasonings:
            lines.append("- (none)")
        else:
            for rs in reasonings:
                task_part = f", task={rs['related_task_id']}" if rs.get("related_task_id") else ""
                lines.append(
                    f"- [{rs.get('reasoning_id')} | {_enum_str(rs.get('status', 'valid'))}] "
                    f"{rs.get('conclusion')} (evidence={rs.get('supporting_evidence_ids', [])}{task_part})"
                )

        gaps = view.get("gap_memory") or []
        lines.append(f"\n[Open Gaps] ({len(gaps)} items)")
        if not gaps:
            lines.append("- (none)")
        else:
            for g in gaps:
                extras = []
                if g.get("related_task_id"):
                    extras.append(f"task={g['related_task_id']}")
                if g.get("supporting_evidence_ids"):
                    extras.append(f"evidence={g['supporting_evidence_ids']}")
                extra_str = f" ({', '.join(extras)})" if extras else ""
                lines.append(
                    f"- [{g.get('gap_id')} | {_enum_str(g.get('gap_type'))} | {_enum_str(g.get('status'))}] "
                    f"{g.get('description')}{extra_str}"
                )

        context_text = "\n".join(lines)
        char_len = len(context_text)
        trace = ContextTraceRecord(
            step_index=self._step,
            step=self._step,
            stage=meta["role"],
            role=meta["role"],
            mode=meta["mode"],
            subtask_id=subtask_id,
            char_length=char_len,
            token_estimate=max(1, (char_len + 3) // 4) if char_len else 0,
            included_counts={
                "plan": len(task_plan),
                "evidence": len(evidences),
                "reasoning": len(reasonings),
                "gaps": len(gaps),
            },
            truncated=False,
        )
        log.context_traces.append(trace)
        return context_text

    def export_snapshot(
        self, save_path: Optional[Union[str, Path]] = None
    ) -> Dict[str, Any]:
        """Export summary metrics, WorkingMemory, and ExecutionLog; optionally save JSON."""
        wm, log = self._require_initialized()

        ev_values = list(wm.evidence_memory.values())
        rs_values = list(wm.reasoning_memory.values())
        open_gaps = sum(
            1 for g in wm.gap_memory.values() if g.status != GapStatus.RESOLVED
        )
        total_context_chars = sum(t.char_length for t in log.context_traces)

        snapshot: Dict[str, Any] = {
            "exported_at": _utc_now_iso(),
            "summary_metrics": {
                "total_observations": len(log.observations),
                "plan_version": wm.task_memory.plan_version,
                "total_evidences": len(ev_values),
                "valid_evidences": sum(
                    1 for e in ev_values if e.status == EvidenceStatus.VALID
                ),
                "conflicted_evidences": sum(
                    1 for e in ev_values if e.status == EvidenceStatus.CONFLICTED
                ),
                "pending_verify_evidences": sum(
                    1 for e in ev_values if e.status == EvidenceStatus.PENDING_VERIFY
                ),
                "invalid_evidences": sum(
                    1 for e in ev_values if e.status == EvidenceStatus.INVALID
                ),
                "total_reasonings": len(rs_values),
                "valid_reasonings": sum(
                    1 for r in rs_values if r.status == ReasoningStatus.VALID
                ),
                "needs_reverify_reasonings": sum(
                    1 for r in rs_values if r.status == ReasoningStatus.NEEDS_REVERIFY
                ),
                "invalid_reasonings": sum(
                    1 for r in rs_values if r.status == ReasoningStatus.INVALID
                ),
                "open_gaps": open_gaps,
                "active_gates": len(wm.decision_gates),
                "total_context_chars": total_context_chars,
                "context_trace_count": len(log.context_traces),
                "total_mutations": len(log.memory_mutations),
            },
            "working_memory": wm.to_dict(),
            "execution_log": log.to_dict(),
        }

        if save_path is not None:
            target = Path(save_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(snapshot, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

        return snapshot
