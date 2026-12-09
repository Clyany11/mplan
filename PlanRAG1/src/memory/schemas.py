"""Single-task dynamic WorkingMemory and ExecutionLog schemas.

All models use stdlib ``dataclasses`` + ``(str, Enum)`` so they serialize
directly with ``json.dumps(dataclasses.asdict(obj), ensure_ascii=False)`` as
well as via ``to_dict()`` / ``to_json()``, without Python/Pydantic v1-v2
version conflicts.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Type, TypeVar

T = TypeVar("T", bound="_JsonModelMixin")
E = TypeVar("E", bound=Enum)


def _utc_now_iso() -> str:
    """Return current UTC system timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _coerce_enum(value: Any, enum_cls: Type[E]) -> E:
    """Convert raw string/enum values into the target Enum type."""
    if isinstance(value, enum_cls):
        return value
    return enum_cls(str(value))


class SubtaskStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    BLOCKED = "blocked"
    FAILED = "failed"
    SKIPPED = "skipped"


class EvidenceStatus(str, Enum):
    VALID = "valid"
    CONFLICTED = "conflicted"
    PENDING_VERIFY = "pending_verify"
    INVALID = "invalid"


class ReasoningStatus(str, Enum):
    VALID = "valid"
    NEEDS_REVERIFY = "needs_reverify"
    INVALID = "invalid"


class GapType(str, Enum):
    UNQUERIED = "unqueried"
    TOOL_FAILED = "tool_failed"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"
    NEEDS_REVERIFY = "needs_reverify"


class GapStatus(str, Enum):
    OPEN = "open"
    RETRYABLE = "retryable"
    UNRESOLVABLE = "unresolvable"
    RESOLVED = "resolved"


class ParseStatus(str, Enum):
    SUCCESS = "success"
    PARTIAL = "partial"
    EMPTY = "empty"
    FAILED = "failed"
    SKIPPED = "skipped"


class ToolExecutionStatus(str, Enum):
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


class ExtractionStatus(str, Enum):
    EXTRACTED = "extracted"
    NO_EVIDENCE = "no_evidence"
    EMPTY = "empty"
    PARSE_FAILED = "parse_failed"
    TOOL_FAILED = "tool_failed"
    WRITE_FAILED = "write_failed"
    SKIPPED = "skipped"


class _JsonModelMixin:
    """Shared JSON dictionary and string serialization helpers for dataclasses."""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)  # type: ignore[arg-type]

    def to_json(self, indent: Optional[int] = None) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    @classmethod
    def from_dict(cls: Type[T], data: Dict[str, Any]) -> T:
        return cls(**data)

    @classmethod
    def from_json(cls: Type[T], raw: str) -> T:
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError(f"Expected JSON object for {cls.__name__}")
        return cls.from_dict(payload)


# ---------------------------------------------------------------------------
# Core Working Memory Models
# ---------------------------------------------------------------------------


@dataclass
class SubtaskItem(_JsonModelMixin):
    """Single subtask entry inside TaskMemory plans."""

    subtask_id: str
    description: str
    dependencies: List[str] = field(default_factory=list)
    status: SubtaskStatus = SubtaskStatus.PENDING
    target_entities: List[str] = field(default_factory=list)
    retry_count: int = 0
    notes: str = ""
    evaluation_status: str = "pending"  # pending | passed | failed | needs_retry

    def __post_init__(self) -> None:
        self.status = _coerce_enum(self.status, SubtaskStatus)
        self.evaluation_status = str(self.evaluation_status or "pending").strip() or "pending"
        self.dependencies = list(self.dependencies)
        self.target_entities = list(self.target_entities)


@dataclass
class TaskMemory(_JsonModelMixin):
    """Task-level goal, constraints, and evolving plan structure."""

    task_id: str
    original_question: str
    goal: str = ""
    constraints: List[str] = field(default_factory=list)
    initial_plan: List[SubtaskItem] = field(default_factory=list)
    current_plan: List[SubtaskItem] = field(default_factory=list)
    plan_version: int = 1
    derived_constraints: List[str] = field(default_factory=list)
    output_requirements: List[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.constraints = list(self.constraints)
        self.initial_plan = [
            item if isinstance(item, SubtaskItem) else SubtaskItem.from_dict(item)
            for item in self.initial_plan
        ]
        self.current_plan = [
            item if isinstance(item, SubtaskItem) else SubtaskItem.from_dict(item)
            for item in self.current_plan
        ]

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TaskMemory":
        payload = dict(data)
        payload["initial_plan"] = [
            item if isinstance(item, SubtaskItem) else SubtaskItem.from_dict(item)
            for item in payload.get("initial_plan", [])
        ]
        payload["current_plan"] = [
            item if isinstance(item, SubtaskItem) else SubtaskItem.from_dict(item)
            for item in payload.get("current_plan", [])
        ]
        return cls(**payload)


@dataclass
class EvidenceItem(_JsonModelMixin):
    """Structured fact/evidence item extracted from a tool or source.

    Semantic invariant: ``timestamp`` records ONLY the data/version timestamp
    provided by the upstream data source itself. If the source does not provide
    one, ``timestamp`` MUST remain ``None`` and never be filled with system time.
    """

    evidence_id: str
    subject: str
    predicate: str
    value: Any
    source: str
    scope: str = "global"
    observation_id: Optional[str] = None
    timestamp: Optional[str] = None
    status: EvidenceStatus = EvidenceStatus.VALID
    merged_sources: List[str] = field(default_factory=list)
    merged_observation_ids: List[str] = field(default_factory=list)
    conflicts_with: List[str] = field(default_factory=list)
    associated_ids: List[str] = field(default_factory=list)
    created_at: str = field(default_factory=_utc_now_iso)

    def __post_init__(self) -> None:
        self.status = _coerce_enum(self.status, EvidenceStatus)
        self.merged_sources = list(self.merged_sources)
        self.merged_observation_ids = list(self.merged_observation_ids)
        self.conflicts_with = list(self.conflicts_with)
        self.associated_ids = list(self.associated_ids)
        if not self.created_at:
            self.created_at = _utc_now_iso()
        # Preserve self.timestamp exactly as provided (None when source lacks one).


@dataclass
class ReasoningItem(_JsonModelMixin):
    """Derived intermediate or final reasoning item backed by evidence IDs."""

    reasoning_id: str
    conclusion: str
    supporting_evidence_ids: List[str] = field(default_factory=list)
    related_task_id: Optional[str] = None
    status: ReasoningStatus = ReasoningStatus.VALID
    created_at: str = field(default_factory=_utc_now_iso)
    updated_at: str = field(default_factory=_utc_now_iso)

    def __post_init__(self) -> None:
        self.status = _coerce_enum(self.status, ReasoningStatus)
        self.supporting_evidence_ids = list(self.supporting_evidence_ids)
        if not self.created_at:
            self.created_at = _utc_now_iso()
        if not self.updated_at:
            self.updated_at = self.created_at


@dataclass
class GapItem(_JsonModelMixin):
    """Tracks unresolved information gaps, tool failures, or reverification needs."""

    gap_id: str
    description: str
    related_task_id: Optional[str] = None
    gap_type: GapType = GapType.UNQUERIED
    status: GapStatus = GapStatus.OPEN
    supporting_evidence_ids: List[str] = field(default_factory=list)
    created_at: str = field(default_factory=_utc_now_iso)
    updated_at: str = field(default_factory=_utc_now_iso)

    def __post_init__(self) -> None:
        self.gap_type = _coerce_enum(self.gap_type, GapType)
        self.status = _coerce_enum(self.status, GapStatus)
        self.supporting_evidence_ids = list(self.supporting_evidence_ids)
        if not self.created_at:
            self.created_at = _utc_now_iso()
        if not self.updated_at:
            self.updated_at = self.created_at


@dataclass
class DecisionGate(_JsonModelMixin):
    """Deterministic control gate derived from WorkingMemory constraining termination & answers."""

    gate_id: str
    gate_type: str
    action: str  # "terminal_abstain" | "terminal_conflict"
    reason: str
    prohibited_actions: List[str] = field(default_factory=list)
    supporting_evidence_ids: List[str] = field(default_factory=list)
    created_at: str = field(default_factory=_utc_now_iso)

    def __post_init__(self) -> None:
        self.prohibited_actions = list(self.prohibited_actions)
        self.supporting_evidence_ids = list(self.supporting_evidence_ids)
        if not self.created_at:
            self.created_at = _utc_now_iso()


@dataclass
class WorkingMemory(_JsonModelMixin):
    """Per-task isolated working memory container with reverse dependency index."""

    task_memory: TaskMemory
    evidence_memory: Dict[str, EvidenceItem] = field(default_factory=dict)
    reasoning_memory: Dict[str, ReasoningItem] = field(default_factory=dict)
    gap_memory: Dict[str, GapItem] = field(default_factory=dict)
    evidence_to_reasoning: Dict[str, List[str]] = field(default_factory=dict)
    decision_gates: List[DecisionGate] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not isinstance(self.task_memory, TaskMemory):
            self.task_memory = TaskMemory.from_dict(self.task_memory)
        self.evidence_memory = {
            k: v if isinstance(v, EvidenceItem) else EvidenceItem.from_dict(v)
            for k, v in self.evidence_memory.items()
        }
        self.reasoning_memory = {
            k: v if isinstance(v, ReasoningItem) else ReasoningItem.from_dict(v)
            for k, v in self.reasoning_memory.items()
        }
        self.gap_memory = {
            k: v if isinstance(v, GapItem) else GapItem.from_dict(v)
            for k, v in self.gap_memory.items()
        }
        self.evidence_to_reasoning = {
            k: list(v) for k, v in self.evidence_to_reasoning.items()
        }
        self.decision_gates = [
            g if isinstance(g, DecisionGate) else DecisionGate.from_dict(g)
            for g in self.decision_gates
        ]
        # Keep reverse index consistent with any pre-populated reasoning items.
        for reasoning_id, item in self.reasoning_memory.items():
            for evidence_id in item.supporting_evidence_ids:
                linked = self.evidence_to_reasoning.setdefault(evidence_id, [])
                if reasoning_id not in linked:
                    linked.append(reasoning_id)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorkingMemory":
        payload = dict(data)
        payload["task_memory"] = TaskMemory.from_dict(payload["task_memory"])
        payload["evidence_memory"] = {
            k: EvidenceItem.from_dict(v)
            for k, v in payload.get("evidence_memory", {}).items()
        }
        payload["reasoning_memory"] = {
            k: ReasoningItem.from_dict(v)
            for k, v in payload.get("reasoning_memory", {}).items()
        }
        payload["gap_memory"] = {
            k: GapItem.from_dict(v)
            for k, v in payload.get("gap_memory", {}).items()
        }
        payload["evidence_to_reasoning"] = {
            k: list(v) for k, v in payload.get("evidence_to_reasoning", {}).items()
        }
        payload["decision_gates"] = [
            g if isinstance(g, DecisionGate) else DecisionGate.from_dict(g)
            for g in payload.get("decision_gates", [])
        ]
        return cls(**payload)


# ---------------------------------------------------------------------------
# Independent Execution Log Models
# ---------------------------------------------------------------------------


@dataclass
class ObservationRecord(_JsonModelMixin):
    """Raw action/observation trace captured from tool invocations."""

    observation_id: str
    action: Any
    observation: Any
    tool_name: str
    subtask_id: Optional[str] = None
    error: Optional[str] = None
    parse_status: ParseStatus = ParseStatus.SUCCESS
    adapter_name: Optional[str] = None
    raw_output_type: str = ""
    tool_execution_status: str = ToolExecutionStatus.SUCCESS.value
    extraction_status: str = ExtractionStatus.EXTRACTED.value
    error_type: Optional[str] = None
    error_message: Optional[str] = None
    created_at: str = field(default_factory=_utc_now_iso)

    def __post_init__(self) -> None:
        self.parse_status = _coerce_enum(self.parse_status, ParseStatus)
        if isinstance(self.tool_execution_status, Enum):
            self.tool_execution_status = self.tool_execution_status.value
        if isinstance(self.extraction_status, Enum):
            self.extraction_status = self.extraction_status.value
        if not self.created_at:
            self.created_at = _utc_now_iso()


@dataclass
class EvalFeedbackRecord(_JsonModelMixin):
    """Structured evaluator feedback recorded at a given step."""

    step_index: int
    feedback: Dict[str, Any] = field(default_factory=dict)
    subtask_id: Optional[str] = None
    summary: str = ""
    created_at: str = field(default_factory=_utc_now_iso)

    def __post_init__(self) -> None:
        self.feedback = dict(self.feedback)
        if not self.created_at:
            self.created_at = _utc_now_iso()


@dataclass
class PlanHistoryRecord(_JsonModelMixin):
    """Snapshot of a plan revision inside ExecutionLog."""

    plan_version: int
    plan: List[SubtaskItem] = field(default_factory=list)
    reason: str = ""
    created_at: str = field(default_factory=_utc_now_iso)

    def __post_init__(self) -> None:
        self.plan = [
            item if isinstance(item, SubtaskItem) else SubtaskItem.from_dict(item)
            for item in self.plan
        ]
        if not self.created_at:
            self.created_at = _utc_now_iso()


@dataclass
class MemoryMutationRecord(_JsonModelMixin):
    """Audit entry for every mutation applied to WorkingMemory."""

    mutation_id: str
    target_type: str
    target_id: str
    operation: str
    before: Optional[Dict[str, Any]] = None
    after: Optional[Dict[str, Any]] = None
    reason: str = ""
    observation_id: Optional[str] = None
    step: int = 0
    op: str = ""
    detail: Dict[str, Any] = field(default_factory=dict)
    timestamp: str = ""
    created_at: str = field(default_factory=_utc_now_iso)

    def __post_init__(self) -> None:
        if not self.created_at:
            self.created_at = _utc_now_iso()
        if not self.timestamp:
            self.timestamp = self.created_at
        if not self.op:
            self.op = self.operation
        self.detail = dict(self.detail)


@dataclass
class ContextTraceRecord(_JsonModelMixin):
    """Context assembly length and inclusion metrics per step/stage."""

    step_index: int
    stage: str = ""
    char_length: int = 0
    token_estimate: Optional[int] = None
    included_counts: Dict[str, int] = field(default_factory=dict)
    truncated: bool = False
    step: int = 0
    role: str = "general"
    mode: str = "full"
    subtask_id: Optional[str] = None
    timestamp: str = ""
    created_at: str = field(default_factory=_utc_now_iso)

    def __post_init__(self) -> None:
        self.included_counts = dict(self.included_counts)
        if not self.created_at:
            self.created_at = _utc_now_iso()
        if not self.timestamp:
            self.timestamp = self.created_at
        if self.step == 0 and self.step_index != 0:
            self.step = self.step_index
        elif self.step_index == 0 and self.step != 0:
            self.step_index = self.step


@dataclass
class ExceptionRecord(_JsonModelMixin):
    """Structured runtime/parsing exception record."""

    stage: str
    error_type: str
    message: str
    subtask_id: Optional[str] = None
    observation_id: Optional[str] = None
    traceback_summary: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_utc_now_iso)

    def __post_init__(self) -> None:
        self.details = dict(self.details)
        if not self.created_at:
            self.created_at = _utc_now_iso()


@dataclass
class ExecutionLog(_JsonModelMixin):
    """Independent per-task audit and raw execution log."""

    task_id: str
    observations: List[ObservationRecord] = field(default_factory=list)
    eval_feedbacks: List[EvalFeedbackRecord] = field(default_factory=list)
    plan_history: List[PlanHistoryRecord] = field(default_factory=list)
    memory_mutations: List[MemoryMutationRecord] = field(default_factory=list)
    context_traces: List[ContextTraceRecord] = field(default_factory=list)
    exceptions: List[ExceptionRecord] = field(default_factory=list)

    @staticmethod
    def _coerce_records(items: List[Any], record_cls: Type[T]) -> List[T]:
        return [
            item if isinstance(item, record_cls) else record_cls.from_dict(item)
            for item in items
        ]

    def __post_init__(self) -> None:
        self.observations = self._coerce_records(self.observations, ObservationRecord)
        self.eval_feedbacks = self._coerce_records(self.eval_feedbacks, EvalFeedbackRecord)
        self.plan_history = self._coerce_records(self.plan_history, PlanHistoryRecord)
        self.memory_mutations = self._coerce_records(self.memory_mutations, MemoryMutationRecord)
        self.context_traces = self._coerce_records(self.context_traces, ContextTraceRecord)
        self.exceptions = self._coerce_records(self.exceptions, ExceptionRecord)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ExecutionLog":
        payload = dict(data)
        payload["observations"] = [
            ObservationRecord.from_dict(item)
            for item in payload.get("observations", [])
        ]
        payload["eval_feedbacks"] = [
            EvalFeedbackRecord.from_dict(item)
            for item in payload.get("eval_feedbacks", [])
        ]
        payload["plan_history"] = [
            PlanHistoryRecord.from_dict(item)
            for item in payload.get("plan_history", [])
        ]
        payload["memory_mutations"] = [
            MemoryMutationRecord.from_dict(item)
            for item in payload.get("memory_mutations", [])
        ]
        payload["context_traces"] = [
            ContextTraceRecord.from_dict(item)
            for item in payload.get("context_traces", [])
        ]
        payload["exceptions"] = [
            ExceptionRecord.from_dict(item)
            for item in payload.get("exceptions", [])
        ]
        return cls(**payload)
