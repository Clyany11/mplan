"""MultiAgentOrchestrator: single-task state machine coordinating Planner/Executor/Evaluator."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple, Union

from memory import (
    GapStatus,
    GapType,
    MemoryManager,
    ReasoningStatus,
    SubtaskItem,
    SubtaskStatus,
)

from .evaluator import EvaluatorAgent
from .executor import ExecutorAgent
from .llm_client import LLMClient
from .planner import PlannerAgent
from .schemas import (
    EvaluatorDecision,
    ExecutorAction,
    OrchestratorConfig,
    OrchestratorResult,
)
from .tool_executor import ToolExecutor


def _norm_query(tool_name: str, action_input: Any) -> Tuple[str, str]:
    tool = str(tool_name or "").strip().lower()
    raw_in = ToolExecutor._normalize_input(action_input)
    norm_in = re.sub(r"\s+", " ", raw_in.strip().lower())
    return (tool, norm_in)


def _emit(
    on_event: Optional[Callable[[Dict[str, Any]], None]],
    event: Dict[str, Any],
) -> None:
    if on_event is not None:
        try:
            on_event(event)
        except Exception:
            pass


class MultiAgentOrchestrator:
    """Coordinates Planner, Executor, Evaluator, and ToolExecutor around MemoryManager."""

    def __init__(
        self,
        *,
        llm_client: Optional[LLMClient] = None,
        planner_llm: Optional[LLMClient] = None,
        executor_llm: Optional[LLMClient] = None,
        evaluator_llm: Optional[LLMClient] = None,
        tools: Sequence[Any] = (),
        memory_manager: Optional[MemoryManager] = None,
        config: Optional[OrchestratorConfig] = None,
    ) -> None:
        base_llm = llm_client or planner_llm or executor_llm or evaluator_llm
        if base_llm is None:
            raise ValueError("At least one LLMClient must be provided to MultiAgentOrchestrator")

        self.config = config or OrchestratorConfig()
        self.memory = memory_manager or MemoryManager()
        self.tool_executor = ToolExecutor(tools)

        self.planner = PlannerAgent(
            planner_llm or base_llm,
            max_json_retries=self.config.llm_json_retries,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
        )
        self.executor = ExecutorAgent(
            executor_llm or base_llm,
            max_json_retries=self.config.llm_json_retries,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
        )
        self.evaluator = EvaluatorAgent(
            evaluator_llm or base_llm,
            max_json_retries=self.config.llm_json_retries,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
        )

    def _select_next_subtask(self) -> Optional[SubtaskItem]:
        wm = self.memory.working_memory
        assert wm is not None
        plan = wm.task_memory.current_plan
        done_ids = {
            st.subtask_id for st in plan if st.status == SubtaskStatus.DONE
        }

        # Block any active subtask that exceeded retry budget
        for st in plan:
            if (
                st.status in (SubtaskStatus.PENDING, SubtaskStatus.IN_PROGRESS)
                and st.retry_count > self.config.max_subtask_retries
            ):
                self.memory.update_memory(
                    "update",
                    {
                        "subtask_id": st.subtask_id,
                        "status": SubtaskStatus.BLOCKED.value,
                        "notes": f"Exceeded max_subtask_retries={self.config.max_subtask_retries}",
                        "reason": "max_subtask_retries_exceeded",
                    },
                )

        # Resume in-progress ready subtask first, then pick next pending ready subtask
        for target_status in (SubtaskStatus.IN_PROGRESS, SubtaskStatus.PENDING):
            for st in plan:
                if st.status != target_status:
                    continue
                if all(dep in done_ids for dep in st.dependencies):
                    return st
        return None

    def _find_blocking_issues(
        self, fb_result: Optional[Dict[str, Any]] = None
    ) -> List[str]:
        wm = self.memory.working_memory
        assert wm is not None
        issues: List[str] = []

        conflict_gaps = [
            g.gap_id
            for g in wm.gap_memory.values()
            if g.gap_type == GapType.CONFLICT and g.status != GapStatus.RESOLVED
        ]
        if conflict_gaps:
            issues.append(f"unresolved_conflicts={conflict_gaps}")

        reverify_rs = [
            r.reasoning_id
            for r in wm.reasoning_memory.values()
            if r.status == ReasoningStatus.NEEDS_REVERIFY
        ]
        if reverify_rs:
            issues.append(f"needs_reverify_reasonings={reverify_rs}")

        if fb_result and fb_result.get("rejected_reasonings"):
            issues.append(
                f"rejected_reasonings={len(fb_result['rejected_reasonings'])}"
            )
        return issues

    def _trigger_replan(
        self,
        *,
        reason: str,
        tool_desc: str,
        on_event: Optional[Callable[[Dict[str, Any]], None]],
    ) -> bool:
        ctx = self.memory.build_context(
            role="planner",
            mode=self.config.memory_mode,
        )
        revised = self.planner.replan(
            ctx,
            replan_reason=reason,
            tool_descriptions=tool_desc,
        )
        if not revised.subtasks:
            return False
        res = self.memory.update_memory(
            "update",
            {
                "new_plan": revised.subtasks,
                "reason": revised.replan_reason or reason,
            },
        )
        wm = self.memory.working_memory
        assert wm is not None
        _emit(
            on_event,
            {
                "type": "replan",
                "plan_version": res.get("plan_version"),
                "reason": revised.replan_reason or reason,
                "subtasks": [st.to_dict() for st in wm.task_memory.current_plan],
            },
        )
        return True

    def run(
        self,
        question: str,
        *,
        goal: str = "",
        constraints: Optional[Sequence[str]] = None,
        task_id: Optional[str] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
        snapshot_path: Optional[Union[str, Path]] = None,
    ) -> OrchestratorResult:
        """Execute a complete single-task Plan -> Execute -> Evaluate loop."""
        tool_desc = self.tool_executor.format_tools_for_prompt()

        # 1. Initial Plan & WorkingMemory initialization
        init_plan = self.planner.create_initial_plan(
            question,
            goal=goal,
            constraints=constraints,
            tool_descriptions=tool_desc,
        )
        wm = self.memory.initialize(
            original_question=question,
            goal=init_plan.goal or goal,
            constraints=init_plan.constraints,
            initial_plan=init_plan.subtasks,
            task_id=task_id,
        )
        _emit(
            on_event,
            {
                "type": "plan",
                "task_id": wm.task_memory.task_id,
                "plan_version": wm.task_memory.plan_version,
                "subtasks": [st.to_dict() for st in wm.task_memory.current_plan],
            },
        )

        executed_success_queries: Set[Tuple[str, str]] = set()
        steps_executed = 0
        replan_count = 0
        finish_blocks = 0
        term_status = "max_steps"
        accepted_final_answer = ""

        # 2. Orchestrator execution loop
        while steps_executed < self.config.max_steps:
            subtask = self._select_next_subtask()
            if subtask is None:
                all_finished = all(
                    st.status in (SubtaskStatus.DONE, SubtaskStatus.SKIPPED)
                    for st in wm.task_memory.current_plan
                )
                if not all_finished and replan_count < self.config.max_replans:
                    if self._trigger_replan(
                        reason="no_ready_subtasks",
                        tool_desc=tool_desc,
                        on_event=on_event,
                    ):
                        replan_count += 1
                        continue
                term_status = "completed" if all_finished else "blocked"
                break

            steps_executed += 1
            if subtask.status == SubtaskStatus.PENDING:
                self.memory.update_memory(
                    "update",
                    {
                        "subtask_id": subtask.subtask_id,
                        "status": SubtaskStatus.IN_PROGRESS.value,
                        "reason": "start_subtask",
                    },
                )

            # 3. Executor step
            exec_ctx = self.memory.build_context(
                role="executor",
                mode=self.config.memory_mode,
                subtask_id=subtask.subtask_id,
                focus_entities=subtask.target_entities,
            )
            action = self.executor.decide_action(
                subtask, exec_ctx, tool_desc
            )

            if action.action_type == "need_replan":
                if replan_count < self.config.max_replans and self._trigger_replan(
                    reason=action.reason or "executor_requested_replan",
                    tool_desc=tool_desc,
                    on_event=on_event,
                ):
                    replan_count += 1
                    continue
                self.memory.update_memory(
                    "update",
                    {
                        "subtask_id": subtask.subtask_id,
                        "status": SubtaskStatus.BLOCKED.value,
                        "notes": action.reason or "replan_budget_exhausted",
                    },
                )
                continue

            latest_ingest: Optional[Dict[str, Any]] = None
            obs_preview = ""

            if action.action_type == "tool_call":
                dup_tries = 0
                skipped_duplicate = False
                while (
                    _norm_query(action.tool_name, action.action_input)
                    in executed_success_queries
                ):
                    if dup_tries >= self.config.max_duplicate_queries:
                        skipped_duplicate = True
                        break
                    dup_tries += 1
                    _emit(
                        on_event,
                        {
                            "type": "guardrail",
                            "step": steps_executed,
                            "reason": "duplicate_query_blocked",
                            "tool_name": action.tool_name,
                        },
                    )
                    action = self.executor.decide_action(
                        subtask,
                        exec_ctx,
                        tool_desc,
                        duplicate_warning=(
                            f"Query ({action.tool_name}, {action.action_input}) was already "
                            "executed successfully. Use a different query or mark subtask_done."
                        ),
                    )
                    if action.action_type != "tool_call":
                        break

                if action.action_type == "need_replan":
                    if replan_count < self.config.max_replans and self._trigger_replan(
                        reason=action.reason or "executor_requested_replan",
                        tool_desc=tool_desc,
                        on_event=on_event,
                    ):
                        replan_count += 1
                        continue
                    self.memory.update_memory(
                        "update",
                        {
                            "subtask_id": subtask.subtask_id,
                            "status": SubtaskStatus.BLOCKED.value,
                            "notes": action.reason or "replan_budget_exhausted",
                        },
                    )
                    continue

                if action.action_type == "tool_call" and not skipped_duplicate:
                    tool_res = self.tool_executor.execute(
                        action.tool_name, action.action_input
                    )
                    _emit(
                        on_event,
                        {
                            "type": "tool",
                            "step": steps_executed,
                            "subtask_id": subtask.subtask_id,
                            "subtask_description": subtask.description,
                            "thought": action.thought,
                            "tool_name": tool_res.tool_name,
                            "action_input": tool_res.action_input,
                            "error": tool_res.error,
                            "duration_ms": tool_res.duration_ms,
                        },
                    )
                    latest_ingest = self.memory.ingest_observation(
                        subtask_id=subtask.subtask_id,
                        tool_name=tool_res.tool_name,
                        action_input=tool_res.action_input,
                        raw_output=tool_res.raw_output,
                        error=tool_res.error,
                    )
                    obs_preview = str(tool_res.raw_output or "")[:1500]
                    ev_cnt = len(latest_ingest.get("evidence_ids") or [])
                    gap_cnt = len(latest_ingest.get("gap_ids") or [])
                    obs_header = (
                        f"[obs={latest_ingest.get('observation_id')} | "
                        f"status={latest_ingest.get('parse_status')} | "
                        f"evidence={ev_cnt} | gaps={gap_cnt}]"
                    )
                    obs_body = f"Error: {tool_res.error}" if tool_res.error else obs_preview
                    obs_summary = f"{obs_header}\n{obs_body}".strip()
                    _emit(
                        on_event,
                        {
                            "type": "observation",
                            "step": steps_executed,
                            "subtask_id": subtask.subtask_id,
                            "observation_id": latest_ingest.get("observation_id"),
                            "parse_status": latest_ingest.get("parse_status"),
                            "evidence_count": ev_cnt,
                            "gap_count": gap_cnt,
                            "summary": obs_summary,
                        },
                    )
                    if (
                        tool_res.error is None
                        and latest_ingest.get("parse_status") in ("success", "skipped")
                    ):
                        executed_success_queries.add(
                            _norm_query(tool_res.tool_name, tool_res.action_input)
                        )
                    elif latest_ingest.get("parse_status") == "failed":
                        self.memory.update_memory(
                            "update",
                            {
                                "subtask_id": subtask.subtask_id,
                                "increment_retry": True,
                                "notes": f"obs={latest_ingest.get('observation_id')} failed",
                            },
                        )
                elif skipped_duplicate:
                    latest_ingest = {
                        "skipped_duplicate": True,
                        "tool_name": action.tool_name,
                    }

            # 4. Evaluator step & strong feedback validation
            eval_ctx = self.memory.build_context(
                role="evaluator",
                mode=self.config.memory_mode,
                subtask_id=subtask.subtask_id,
                focus_entities=subtask.target_entities,
            )
            eval_dec = self.evaluator.evaluate_step(
                eval_ctx,
                subtask_id=subtask.subtask_id,
                latest_ingest=latest_ingest,
                latest_observation_preview=obs_preview,
            )
            fb_res = self.memory.apply_feedback(
                eval_dec.to_feedback_dict(subtask_id=subtask.subtask_id)
            )
            _emit(
                on_event,
                {
                    "type": "evaluation",
                    "step": steps_executed,
                    "subtask_id": subtask.subtask_id,
                    "decision": eval_dec.decision,
                    "ready_to_decide": eval_dec.ready_to_decide,
                    "summary": eval_dec.summary,
                    "rejected_reasonings": fb_res.get("rejected_reasonings", []),
                },
            )

            if eval_dec.decision == "abort":
                term_status = "aborted"
                accepted_final_answer = eval_dec.final_answer
                break

            if eval_dec.decision == "replan":
                if replan_count < self.config.max_replans and self._trigger_replan(
                    reason=eval_dec.replan_reason or eval_dec.summary or "evaluator_replan",
                    tool_desc=tool_desc,
                    on_event=on_event,
                ):
                    replan_count += 1
                continue

            if eval_dec.decision == "finish":
                blocking = self._find_blocking_issues(fb_res)
                if (
                    blocking
                    and steps_executed < self.config.max_steps
                    and finish_blocks < self.config.max_finish_blocks
                ):
                    finish_blocks += 1
                    _emit(
                        on_event,
                        {
                            "type": "guardrail",
                            "step": steps_executed,
                            "reason": "finish_blocked",
                            "blocking_issues": blocking,
                        },
                    )
                    has_conflict = any("unresolved_conflicts" in b for b in blocking)
                    if has_conflict and replan_count < self.config.max_replans:
                        if self._trigger_replan(
                            reason=f"Resolve blocking issues: {blocking}",
                            tool_desc=tool_desc,
                            on_event=on_event,
                        ):
                            replan_count += 1
                    continue

                term_status = "completed"
                accepted_final_answer = eval_dec.final_answer
                break

        # 5. Final answer synthesis (when not cleanly provided by an unblocked finish)
        final_blocking = self._find_blocking_issues()
        if not accepted_final_answer:
            final_ctx = self.memory.build_context(
                role="evaluator",
                mode=self.config.memory_mode,
            )
            conflict_warning = (
                f"Unresolved issues remain ({'; '.join(final_blocking)}). "
                "Do NOT fabricate a resolution; report conflicts or insufficient evidence."
                if final_blocking
                else ""
            )
            accepted_final_answer = self.evaluator.synthesize_final_answer(
                final_ctx,
                reason=term_status,
                conflict_warning=conflict_warning,
            )

        target_snapshot_path = snapshot_path or self.config.snapshot_path
        snapshot = self.memory.export_snapshot(save_path=target_snapshot_path)
        metrics = snapshot.get("summary_metrics", {})

        total_st = len(wm.task_memory.current_plan) or 1
        done_st = sum(
            1 for st in wm.task_memory.current_plan if st.status == SubtaskStatus.DONE
        )
        coverage_score = round(done_st / total_st, 3)

        return OrchestratorResult(
            task_id=wm.task_memory.task_id,
            question=question,
            answer=accepted_final_answer,
            status=term_status,
            steps_executed=steps_executed,
            replan_count=replan_count,
            summary_metrics=metrics,
            evaluation={
                "coverage_score": coverage_score,
                "ready_to_decide": len(final_blocking) == 0 and term_status == "completed",
                "blocking_issues": final_blocking,
                "summary_metrics": metrics,
            },
            snapshot=snapshot,
        )
