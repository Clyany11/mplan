"""Typed dataclass contracts for Planner, Executor, Evaluator, and Orchestrator."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional


@dataclass
class OrchestratorConfig:
    """Guardrail budgets and execution settings for MultiAgentOrchestrator."""

    max_steps: int = 16
    max_replans: int = 3
    max_subtask_retries: int = 2
    max_duplicate_queries: int = 2
    max_finish_blocks: int = 2
    max_eval_retries: int = 2
    memory_mode: str = "selective"
    llm_json_retries: int = 1
    temperature: float = 0.0
    max_tokens: int = 4096
    enable_memory_gates: bool = False
    enable_answer_verification: bool = False
    snapshot_path: Optional[str] = None
    rewrite_final_answer: bool = False


@dataclass
class ToolSpec:
    """Normalized tool entry consumed by ToolExecutor."""

    name: str
    description: str
    func: Callable[[str], Any]


@dataclass
class ToolExecutionResult:
    """Outcome of executing a single tool call."""

    tool_name: str
    action_input: Any
    raw_output: Any
    error: Optional[str] = None
    duration_ms: float = 0.0


@dataclass
class PlanOutput:
    """Structured plan returned by PlannerAgent."""

    goal: str = ""
    constraints: List[str] = field(default_factory=list)
    subtasks: List[Dict[str, Any]] = field(default_factory=list)
    replan_reason: str = ""


@dataclass
class ExecutorAction:
    """Single-step decision returned by ExecutorAgent."""

    thought: str = ""
    action_type: str = "tool_call"  # tool_call | need_replan | subtask_done
    tool_name: str = ""
    action_input: Any = ""
    reason: str = ""


@dataclass
class EvaluatorDecision:
    """Structured step evaluation returned by EvaluatorAgent."""

    decision: str = "continue"  # continue | replan | finish | abort | eval_failed
    evaluation_status: str = "success"  # success | failed
    ready_to_decide: bool = False
    summary: str = ""
    invalidated_evidence: List[Any] = field(default_factory=list)
    verified_evidence_ids: List[str] = field(default_factory=list)
    new_reasonings: List[Dict[str, Any]] = field(default_factory=list)
    subtask_updates: List[Dict[str, Any]] = field(default_factory=list)
    resolved_gap_ids: List[str] = field(default_factory=list)
    new_gaps: List[Any] = field(default_factory=list)
    replan_reason: str = ""
    final_answer: str = ""
    final_claims: List[Dict[str, Any]] = field(default_factory=list)
    error_type: Optional[str] = None
    error_message: Optional[str] = None
    finish_reason: Optional[str] = None
    retry_attempts: List[Dict[str, Any]] = field(default_factory=list)

    # Local diagnostics only; excluded from the feedback applied to working memory.
    raw_feedback: Optional[str] = field(default=None, repr=False, compare=False)
    error_stage: Optional[str] = None

    def to_feedback_dict(self, *, subtask_id: Optional[str] = None) -> Dict[str, Any]:
        """Convert to payload accepted by ``MemoryManager.apply_feedback``."""
        return {
            "subtask_id": subtask_id,
            "summary": self.summary,
            "invalidated_evidence": list(self.invalidated_evidence),
            "verified_evidence_ids": list(self.verified_evidence_ids),
            "new_reasonings": list(self.new_reasonings),
            "subtask_updates": list(self.subtask_updates),
            "resolved_gap_ids": list(self.resolved_gap_ids),
            "new_gaps": list(self.new_gaps),
        }


@dataclass
class PendingSubtaskExecution:
    """Preserved subtask execution outcome awaiting valid Evaluator verification."""

    subtask_id: str
    step: int
    action: ExecutorAction
    latest_ingest: Optional[Dict[str, Any]] = None
    obs_preview: str = ""
    eval_attempts: int = 0
    last_eval_error: str = ""


@dataclass
class OrchestratorResult:
    """Final task result returned by MultiAgentOrchestrator.run."""

    task_id: str
    question: str
    answer: str
    status: str
    steps_executed: int
    replan_count: int
    summary_metrics: Dict[str, Any] = field(default_factory=dict)
    evaluation: Dict[str, Any] = field(default_factory=dict)
    snapshot: Dict[str, Any] = field(default_factory=dict)
