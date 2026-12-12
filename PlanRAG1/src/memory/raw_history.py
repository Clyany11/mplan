"""Working-memory-free ablation baseline.

``RawHistoryMemory`` keeps the audit trail (observations, evidence index, context
traces) but bypasses selective WorkingMemory retrieval: every prompt receives the
full raw observation history instead of role-scoped structured memory.
"""
from __future__ import annotations

import json
from typing import Any, Optional, Sequence

from .manager import MemoryManager
from .schemas import ContextTraceRecord


class RawHistoryMemory(MemoryManager):
    """Disable dynamic partial reflection while preserving audit records."""

    _retain_derived_feedback = False

    def build_context(
        self,
        role: str = "general",
        mode: str = "full",
        subtask_id: Optional[str] = None,
        focus_entities: Optional[Sequence[str]] = None,
        evidence_ids: Optional[Sequence[str]] = None,
        **_: Any,
    ) -> str:
        wm, log = self._require_initialized()
        task = wm.task_memory
        context = json.dumps({
            "original_question": task.original_question,
            "goal": task.goal,
            "constraints": task.constraints,
            "output_requirements": task.output_requirements,
            "derived_constraints": task.derived_constraints,
            "plan": [
                {
                    "subtask_id": s.subtask_id,
                    "description": s.description,
                    "status": s.status.value,
                    "dependencies": s.dependencies,
                }
                for s in task.current_plan
            ],
            "raw_observations": [
                {
                    "observation_id": r.observation_id,
                    "tool_name": r.tool_name,
                    "observation": r.observation,
                }
                for r in log.observations
            ],
            "citation_index": [
                {
                    "evidence_id": e.evidence_id,
                    "observation_id": e.observation_id,
                    "field": e.predicate,
                    "status": e.status.value,
                }
                for e in wm.evidence_memory.values()
            ],
        }, ensure_ascii=False)
        log.context_traces.append(ContextTraceRecord(
            step_index=self._step, step=self._step, role=role, stage=role,
            mode="raw_history", subtask_id=subtask_id, char_length=len(context),
            token_estimate=(len(context) + 3) // 4,
            included_counts={"observations": len(log.observations)},
        ))
        return context
