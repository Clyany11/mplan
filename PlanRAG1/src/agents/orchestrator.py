"""MultiAgentOrchestrator: single-task state machine coordinating Planner/Executor/Evaluator."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple, Union

from memory import (
    ExceptionRecord,
    GapStatus,
    GapType,
    MemoryManager,
    ReasoningStatus,
    SubtaskItem,
    SubtaskStatus,
)

from .evaluator import EvaluatorAgent
from .executor import ExecutorAgent
from .llm_client import LLMClient, LLMUsageTracker, TrackedLLMClient
from .planner import PlannerAgent
from .schemas import (
    EvaluatorDecision,
    ExecutorAction,
    OrchestratorConfig,
    OrchestratorResult,
    PendingSubtaskExecution,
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
        historical_experiences: Union[str, Dict[str, str]] = "",
    ) -> None:
        base_llm = llm_client or planner_llm or executor_llm or evaluator_llm
        if base_llm is None:
            raise ValueError("At least one LLMClient must be provided to MultiAgentOrchestrator")

        self.config = config or OrchestratorConfig()
        self.memory = memory_manager or MemoryManager()
        self.tool_executor = ToolExecutor(tools)
        # Retrieved deep memory, routed per agent role (string input routes to Planner for compat).
        if isinstance(historical_experiences, dict):
            self.role_experiences: Dict[str, str] = {
                "planner": str(historical_experiences.get("planner") or ""),
                "executor": str(historical_experiences.get("executor") or ""),
                "evaluator": str(historical_experiences.get("evaluator") or ""),
            }
        else:
            text = str(historical_experiences or "")
            self.role_experiences = {"planner": text, "executor": "", "evaluator": ""}
        self.historical_experiences = self.role_experiences["planner"]

        self._planner_base_llm = planner_llm or base_llm
        self._executor_base_llm = executor_llm or base_llm
        self._evaluator_base_llm = evaluator_llm or base_llm

        self.planner = PlannerAgent(
            self._planner_base_llm,
            max_json_retries=self.config.llm_json_retries,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
        )
        self.executor = ExecutorAgent(
            self._executor_base_llm,
            max_json_retries=self.config.llm_json_retries,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
        )
        self.evaluator = EvaluatorAgent(
            self._evaluator_base_llm,
            max_json_retries=self.config.llm_json_retries,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
        )

    def _verify_final_answer(
        self, final_answer: str, final_claims: Optional[List[Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        """Answer verification, gated by ``enable_answer_verification``.

        When disabled (default), return a pass-through result so the model's own
        judgment is authoritative and a non-passing check can never blank the answer.
        """
        if not self.config.enable_answer_verification:
            claims = final_claims or []
            return {
                "passed": True,
                "violations": [],
                "structural_violations": [],
                "semantic_diagnostics": [],
                "domain_policy_checked": False,
                "claim_count": len(claims),
                "claims_not_found_verbatim": [],
                "entailment_status": "not_assessed",
            }
        return self.memory.verify_final_answer(final_answer, final_claims)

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

    def _subtask_plan_index(self, subtask_id: str) -> int:
        wm = self.memory.working_memory
        assert wm is not None
        for idx, st in enumerate(wm.task_memory.current_plan, start=1):
            if st.subtask_id == subtask_id:
                return idx
        return 1

    def _find_blocking_issues(
        self, fb_result: Optional[Dict[str, Any]] = None
    ) -> List[str]:
        wm = self.memory.working_memory
        assert wm is not None
        issues: List[str] = []

        for st in wm.task_memory.current_plan:
            if st.status in (SubtaskStatus.BLOCKED, SubtaskStatus.FAILED) or st.evaluation_status == "failed":
                issues.append(f"blocked_subtask={st.subtask_id}")
        for gap in wm.gap_memory.values():
            if gap.gap_type == GapType.NEEDS_REVERIFY and gap.status != GapStatus.RESOLVED:
                issues.append(f"needs_reverify_gap={gap.gap_id}")

        conflict_gaps = [
            g.gap_id
            for g in wm.gap_memory.values()
            if g.gap_type == GapType.CONFLICT and g.status != GapStatus.RESOLVED
        ]
        if conflict_gaps:
            issues.append(f"unresolved_conflicts={conflict_gaps}")

        # needs_reverify reasonings are treated as a soft warning, not a hard
        # blocking issue: they indicate "should double-check", not "cannot answer".
        # The model remains free to re-verify or proceed at its own discretion.

        if fb_result and fb_result.get("rejected_reasonings"):
            issues.append(
                f"rejected_reasonings={len(fb_result['rejected_reasonings'])}"
            )
        return issues

    def _validate_feedback_targets(self, decision: EvaluatorDecision, active: SubtaskItem) -> None:
        wm = self.memory.working_memory
        tasks = {item.subtask_id: item for item in wm.task_memory.current_plan}
        for eid in decision.verified_evidence_ids:
            if eid not in wm.evidence_memory:
                raise ValueError(f"Unknown evidence: {eid}")
        for entry in decision.invalidated_evidence:
            eid = entry["evidence_id"] if isinstance(entry, dict) else entry
            if eid not in wm.evidence_memory:
                raise ValueError(f"Unknown evidence: {eid}")
        for gid in decision.resolved_gap_ids:
            if gid not in wm.gap_memory:
                raise ValueError(f"Unknown gap: {gid}")
        for gap in decision.new_gaps:
            if isinstance(gap, dict):
                if any(eid not in wm.evidence_memory for eid in gap.get("supporting_evidence_ids", [])):
                    raise ValueError("Unknown supporting evidence for gap")
                if gap.get("related_task_id") and gap["related_task_id"] not in tasks:
                    raise ValueError("Unknown task for gap")
        for reasoning in decision.new_reasonings:
            tid = reasoning.get("related_task_id")
            if tid and tid not in tasks:
                raise ValueError("Unknown task for reasoning")
        for index, update in enumerate(decision.subtask_updates):
            sid = update["subtask_id"]
            st = tasks.get(sid)
            if st is None:
                raise ValueError(f"Unknown subtask: {sid}")
            status = SubtaskStatus(update["status"])
            if st.status == status and ("notes" not in update or st.notes == update["notes"]):
                continue
            if sid != active.subtask_id and not (
                decision.decision == "finish" and st.status == SubtaskStatus.PENDING
                and status == SubtaskStatus.SKIPPED
            ):
                field = "status" if status != st.status else "notes"
                raise ValueError(
                    f"Invalid update to inactive subtask: {sid} "
                    f"(subtask_updates[{index}].{field}, active={active.subtask_id}, "
                    f"current={st.status.value}, requested={status.value}, decision={decision.decision})"
                )
            if st.status == status:
                continue
            if status == SubtaskStatus.PENDING or st.status not in (SubtaskStatus.PENDING, SubtaskStatus.IN_PROGRESS):
                raise ValueError(f"Invalid subtask transition: {sid}")
            if status == SubtaskStatus.DONE and any(
                dep not in tasks or tasks[dep].status != SubtaskStatus.DONE for dep in st.dependencies
            ):
                raise ValueError(f"Incomplete dependencies: {sid}")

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
            historical_experiences=self.historical_experiences,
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
        output_requirements: Optional[Sequence[str]] = None,
        constraints: Optional[Sequence[str]] = None,
        task_id: Optional[str] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
        snapshot_path: Optional[Union[str, Path]] = None,
        run_logger: Optional[Any] = None,
    ) -> OrchestratorResult:
        """Execute a complete single-task Plan -> Execute -> Evaluate loop."""
        usage_tracker = LLMUsageTracker()
        run_log = run_logger if getattr(run_logger, "enabled", False) else None
        if run_log is not None:
            try:
                run_log.start_run(question=question, config=self.config)
            except Exception:
                run_log = None
        if run_log is not None:
            _user_on_event = on_event

            def _logged_on_event(event: Dict[str, Any]) -> None:
                try:
                    run_log.record_event(event)
                except Exception:
                    pass
                _emit(_user_on_event, event)

            on_event = _logged_on_event
        self.planner.llm_client = TrackedLLMClient(
            self._planner_base_llm, "planner", usage_tracker, run_logger=run_log
        )
        self.executor.llm_client = TrackedLLMClient(
            self._executor_base_llm, "executor", usage_tracker, run_logger=run_log
        )
        self.evaluator.llm_client = TrackedLLMClient(
            self._evaluator_base_llm, "evaluator", usage_tracker, run_logger=run_log
        )

        tool_desc = self.tool_executor.format_tools_for_prompt()

        # 1. Initial Plan & WorkingMemory initialization
        init_plan = self.planner.create_initial_plan(
            question,
            goal=goal,
            constraints=list(constraints or []) + list(output_requirements or []),
            tool_descriptions=tool_desc,
            historical_experiences=self.historical_experiences,
        )
        wm = self.memory.initialize(
            original_question=question,
            goal=goal or init_plan.goal,
            constraints=list(constraints or []),
            output_requirements=output_requirements,
            derived_constraints=[
                item for item in init_plan.constraints
                if item not in (constraints or ()) and item not in (output_requirements or ())
            ],
            initial_plan=init_plan.subtasks,
            task_id=task_id,
        )
        if run_log is not None:
            try:
                run_log.bind_memory(self.memory)
                run_log.record_initial_plan(self.memory, init_plan)
            except Exception:
                pass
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
        early_stopped_by_gate = False
        term_status = "max_steps"
        accepted_final_answer = ""
        final_claims = []
        drafts = []
        delivery_issues = []
        synthesis_error = None
        rewrite_error = None
        pending_finish_updates = []
        proposal_verification = None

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
                term_status = "incomplete" if all_finished else "blocked"
                break

            steps_executed += 1
            subtask_idx = self._subtask_plan_index(subtask.subtask_id)
            status_before = subtask.status.value
            if subtask.status == SubtaskStatus.PENDING:
                self.memory.update_memory(
                    "update",
                    {
                        "subtask_id": subtask.subtask_id,
                        "status": SubtaskStatus.IN_PROGRESS.value,
                        "reason": "start_subtask",
                    },
                )
            step_rec = None
            if run_log is not None:
                try:
                    run_log.sync_memory(None)
                    step_rec = run_log.begin_step(
                        step=steps_executed,
                        subtask=subtask,
                        plan_index=subtask_idx,
                        status_before=status_before,
                    )
                except Exception:
                    step_rec = None

            # 3. Executor step
            exec_ctx = self.memory.build_context(
                role="executor",
                mode=self.config.memory_mode,
                subtask_id=subtask.subtask_id,
                focus_entities=subtask.target_entities,
            )
            action = self.executor.decide_action(
                subtask, exec_ctx, tool_desc,
                historical_experiences=self.role_experiences["executor"],
            )
            if run_log is not None and step_rec is not None:
                try:
                    run_log.note_action(step_rec, action)
                except Exception:
                    pass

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
                        historical_experiences=self.role_experiences["executor"],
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
                    if run_log is not None and step_rec is not None:
                        try:
                            run_log.note_tool(step_rec, tool_res)
                        except Exception:
                            pass
                    _emit(
                        on_event,
                        {
                            "type": "tool",
                            "step": steps_executed,
                            "subtask_id": subtask.subtask_id,
                            "subtask_index": subtask_idx,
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
                    if run_log is not None and step_rec is not None:
                        try:
                            run_log.note_ingest(step_rec, self.memory, latest_ingest)
                        except Exception:
                            pass
                    obs_preview = str(tool_res.raw_output or "")[:1500]
                    ev_cnt = len(latest_ingest.get("evidence_ids") or [])
                    gap_cnt = len(latest_ingest.get("gap_ids") or [])
                    tool_exec_status = latest_ingest.get("tool_execution_status")
                    extract_status = latest_ingest.get("extraction_status")
                    err_type = latest_ingest.get("error_type")
                    err_msg = latest_ingest.get("error_message")
                    header_parts = [
                        f"obs={latest_ingest.get('observation_id')}",
                        f"status={latest_ingest.get('parse_status')}",
                    ]
                    if tool_exec_status:
                        header_parts.append(f"tool_status={tool_exec_status}")
                    if extract_status:
                        header_parts.append(f"extract={extract_status}")
                    header_parts.extend([f"evidence={ev_cnt}", f"gaps={gap_cnt}"])
                    if err_type or err_msg:
                        err_text = ": ".join(p for p in (err_type, err_msg) if p)
                        header_parts.append(f"error={err_text[:180]}")
                    obs_header = f"[{' | '.join(header_parts)}]"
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
                            "tool_execution_status": tool_exec_status,
                            "extraction_status": extract_status,
                            "adapter_name": latest_ingest.get("adapter_name"),
                            "error_type": err_type,
                            "error_message": err_msg,
                            "evidence_count": ev_cnt,
                            "gap_count": gap_cnt,
                            "summary": obs_summary,
                        },
                    )
                    if (
                        tool_res.error is None
                        and tool_exec_status == "success"
                        and latest_ingest.get("parse_status") in ("success", "skipped")
                        and extract_status not in ("tool_failed", "parse_failed", "write_failed")
                    ):
                        executed_success_queries.add(
                            _norm_query(tool_res.tool_name, tool_res.action_input)
                        )
                    elif (
                        tool_exec_status == "failed"
                        or latest_ingest.get("parse_status") == "failed"
                        or extract_status in ("tool_failed", "parse_failed", "write_failed")
                    ):
                        fail_detail = f"{extract_status or 'failed'}"
                        if err_msg:
                            fail_detail += f": {str(err_msg)[:120]}"
                        self.memory.update_memory(
                            "update",
                            {
                                "subtask_id": subtask.subtask_id,
                                "increment_retry": True,
                                "notes": f"obs={latest_ingest.get('observation_id')} {fail_detail}",
                            },
                        )
                elif skipped_duplicate:
                    latest_ingest = {
                        "skipped_duplicate": True,
                        "tool_name": action.tool_name,
                    }
                    if run_log is not None and step_rec is not None:
                        try:
                            run_log.note_ingest(step_rec, self.memory, latest_ingest)
                        except Exception:
                            pass
            elif action.action_type == "subtask_done":
                done_text = (
                    action.reason
                    or action.thought
                    or "所需证据已在工作记忆中，无需额外工具调用。"
                ).strip()
                latest_ingest = {
                    "subtask_done": True,
                    "subtask_id": subtask.subtask_id,
                    "reason": done_text[:1200],
                }
                obs_preview = done_text[:1500]
                if run_log is not None and step_rec is not None:
                    try:
                        run_log.note_ingest(step_rec, self.memory, latest_ingest)
                    except Exception:
                        pass
                _emit(
                    on_event,
                    {
                        "type": "subtask_done",
                        "step": steps_executed,
                        "subtask_id": subtask.subtask_id,
                        "subtask_index": subtask_idx,
                        "subtask_description": subtask.description,
                        "thought": action.thought or done_text,
                        "reason": action.reason,
                    },
                )

            # 4. Evaluator step with preserved pending execution & bounded local retries
            pending_exec = PendingSubtaskExecution(
                subtask_id=subtask.subtask_id,
                step=steps_executed,
                action=action,
                latest_ingest=latest_ingest,
                obs_preview=obs_preview,
            )
            self.memory.update_memory(
                "update",
                {
                    "subtask_id": subtask.subtask_id,
                    "evaluation_status": "pending",
                    "reason": "execution_pending_evaluation",
                },
            )

            eval_warning = ""
            eval_dec = EvaluatorDecision(
                decision="eval_failed",
                evaluation_status="failed",
                summary="evaluator_parse_fallback：尚未执行评估",
            )
            max_eval_attempts = max(0, int(self.config.max_eval_retries)) + 1

            is_last_subtask = all(
                st.subtask_id == subtask.subtask_id
                or st.status in (SubtaskStatus.DONE, SubtaskStatus.SKIPPED)
                for st in wm.task_memory.current_plan
            )
            eval_mode = "full" if is_last_subtask else self.config.memory_mode

            for eval_attempt in range(max_eval_attempts):
                eval_ctx = self.memory.build_context(
                    role="evaluator",
                    mode=eval_mode,
                    subtask_id=pending_exec.subtask_id,
                    focus_entities=None if is_last_subtask else subtask.target_entities,
                    evidence_ids=(
                        None
                        if is_last_subtask
                        else list(pending_exec.latest_ingest.get("evidence_ids") or [])
                    ),
                )
                eval_dec = self.evaluator.evaluate_step(
                    eval_ctx,
                    subtask_id=pending_exec.subtask_id,
                    latest_ingest=pending_exec.latest_ingest,
                    latest_observation_preview=pending_exec.obs_preview,
                    constraint_warning=eval_warning,
                    historical_experiences=self.role_experiences["evaluator"],
                )
                if eval_dec.evaluation_status == "success":
                    try:
                        self._validate_feedback_targets(eval_dec, subtask)
                    except ValueError as exc:
                        eval_dec = EvaluatorDecision(
                            decision="eval_failed", evaluation_status="failed",
                            summary=str(exc), error_type="FeedbackContractError", error_message=str(exc),
                            error_stage="evaluator_feedback_targets", raw_feedback=eval_dec.raw_feedback,
                            retry_attempts=eval_dec.retry_attempts, finish_reason=eval_dec.finish_reason,
                        )
                pending_exec.eval_attempts = eval_attempt + 1
                if run_log is not None and step_rec is not None:
                    try:
                        run_log.note_evaluator_attempt(
                            step_rec, eval_attempt + 1, eval_dec
                        )
                    except Exception:
                        pass

                if (
                    eval_dec.evaluation_status == "success"
                    and eval_dec.decision != "eval_failed"
                ):
                    self.memory.update_memory(
                        "update",
                        {
                            "subtask_id": subtask.subtask_id,
                            "evaluation_status": "passed",
                            "reason": "evaluation_passed",
                        },
                    )
                    break

                pending_exec.last_eval_error = eval_dec.summary
                self.memory.execution_log.exceptions.append(
                    ExceptionRecord(
                        stage=eval_dec.error_stage or "evaluator_internal",
                        error_type=eval_dec.error_type or "EvaluatorError",
                        message=eval_dec.summary,
                        subtask_id=subtask.subtask_id,
                        details={
                            "eval_attempt": eval_attempt + 1,
                            "raw_feedback": eval_dec.raw_feedback,
                            "max_eval_retries": self.config.max_eval_retries,
                            "finish_reason": eval_dec.finish_reason,
                            "retry_attempts": eval_dec.retry_attempts,
                        },
                    )
                )
                _emit(
                    on_event,
                    {
                        "type": "evaluation",
                        "step": steps_executed,
                        "subtask_id": subtask.subtask_id,
                        "decision": "eval_failed",
                        "evaluation_status": "failed",
                        "eval_attempt": eval_attempt + 1,
                        "ready_to_decide": False,
                        "summary": eval_dec.summary,
                        "error_type": eval_dec.error_type,
                        "error_stage": eval_dec.error_stage,
                        "finish_reason": eval_dec.finish_reason,
                        "retry_attempts": eval_dec.retry_attempts,
                        "rejected_reasonings": [],
                    },
                )

                if eval_attempt < self.config.max_eval_retries:
                    self.memory.update_memory(
                        "update",
                        {
                            "subtask_id": subtask.subtask_id,
                            "evaluation_status": "needs_retry",
                            "reason": "evaluator_local_retry",
                        },
                    )
                    _emit(
                        on_event,
                        {
                            "type": "guardrail",
                            "step": steps_executed,
                            "reason": "evaluator_local_retry",
                            "blocking_issues": [eval_dec.summary],
                        },
                    )
                    eval_warning = (
                        f"上一次评估失败（{eval_dec.summary}）。"
                        "本步执行结果已保留，仅重试评估。"
                    )
                    if eval_dec.error_stage == "evaluator_json_parse":
                        eval_warning += "请精简 summary 与 notes，输出完整闭合的 JSON 对象。"
                    continue

                # Retries exhausted: preserve result & block subtask without faking completion
                self.memory.update_memory(
                    "update",
                    {
                        "subtask_id": subtask.subtask_id,
                        "status": SubtaskStatus.BLOCKED.value,
                        "evaluation_status": "failed",
                        "notes": (
                            f"待验证结果在 {pending_exec.eval_attempts} 次评估重试后仍失败："
                            f"{eval_dec.error_message or eval_dec.summary}"
                        ),
                        "reason": "evaluator_retries_exhausted",
                    },
                )
                self.memory.apply_feedback(
                    {
                        "subtask_id": subtask.subtask_id,
                        "summary": eval_dec.summary,
                        "new_gaps": [
                            {
                                "description": (
                                    f"Subtask {subtask.subtask_id} execution result preserved "
                                    f"but evaluation failed after {pending_exec.eval_attempts} attempts: "
                                    f"{eval_dec.error_message or eval_dec.summary}"
                                ),
                                "gap_type": GapType.NEEDS_REVERIFY.value,
                                "status": GapStatus.RETRYABLE.value,
                                "related_task_id": subtask.subtask_id,
                            }
                        ],
                    }
                )
                _emit(
                    on_event,
                    {
                        "type": "guardrail",
                        "step": steps_executed,
                        "reason": "evaluator_retries_exhausted",
                        "blocking_issues": [eval_dec.summary],
                    },
                )

            if (
                eval_dec.evaluation_status == "failed"
                or eval_dec.decision == "eval_failed"
            ):
                # A transient LLM output failure (malformed/empty JSON) is NOT a
                # task failure. Fall back to a deterministic accept: the tool already
                # succeeded and evidence was extracted deterministically, so mark the
                # subtask done with a reverify gap and keep going instead of aborting.
                if eval_dec.error_stage in ("evaluator_json_parse", "evaluator_llm_call"):
                    self.memory.update_memory(
                        "update",
                        {
                            "subtask_id": subtask.subtask_id,
                            "status": SubtaskStatus.DONE.value,
                            "evaluation_status": "passed_with_warning",
                            "notes": (
                                f"评估器瞬时故障({eval_dec.error_stage})，按确定性兜底接受执行结果："
                                f"{eval_dec.error_message or eval_dec.summary}"
                            ),
                            "reason": "evaluator_transient_fallback",
                        },
                    )
                    self.memory.apply_feedback(
                        {
                            "subtask_id": subtask.subtask_id,
                            "summary": eval_dec.summary,
                            "new_gaps": [
                                {
                                    "description": (
                                        f"Subtask {subtask.subtask_id} 结果已按确定性兜底接受，"
                                        f"但评估器输出异常需后续复核："
                                        f"{eval_dec.error_message or eval_dec.summary}"
                                    ),
                                    "gap_type": GapType.NEEDS_REVERIFY.value,
                                    "status": GapStatus.RETRYABLE.value,
                                    "related_task_id": subtask.subtask_id,
                                }
                            ],
                        }
                    )
                    _emit(
                        on_event,
                        {
                            "type": "guardrail",
                            "step": steps_executed,
                            "reason": "evaluator_transient_fallback",
                            "blocking_issues": [eval_dec.summary],
                        },
                    )
                    continue

                term_status = "blocked"
                break

            feedback = eval_dec.to_feedback_dict(subtask_id=subtask.subtask_id)
            if eval_dec.decision == "finish":
                feedback["subtask_updates"] = []
            fb_res = self.memory.apply_feedback(feedback)
            if run_log is not None and step_rec is not None:
                try:
                    run_log.note_feedback(
                        step_rec,
                        feedback=feedback,
                        result=fb_res,
                        memory=self.memory,
                    )
                except Exception:
                    pass
            _emit(
                on_event,
                {
                    "type": "evaluation",
                    "step": steps_executed,
                    "subtask_id": subtask.subtask_id,
                    "decision": eval_dec.decision,
                    "evaluation_status": "success",
                    "ready_to_decide": eval_dec.ready_to_decide,
                    "summary": eval_dec.summary,
                    "finish_reason": eval_dec.finish_reason,
                    "rejected_reasonings": fb_res.get("rejected_reasonings", []),
                },
            )

            # Evaluate deterministic memory gates to halt invalid/hopeless branches early
            active_gates = (
                self.memory.evaluate_memory_gates()
                if self.config.enable_memory_gates
                else []
            )
            terminal_gates = [
                g
                for g in active_gates
                if g.action in ("terminal_abstain", "terminal_conflict")
            ]
            if terminal_gates and eval_dec.decision != "abort":
                gate_issues = [f"{g.gate_type}: {g.reason}" for g in terminal_gates]
                _emit(
                    on_event,
                    {
                        "type": "guardrail",
                        "step": steps_executed,
                        "reason": "memory_gate_early_stop",
                        "blocking_issues": gate_issues,
                    },
                )
                gate_note = (
                    f"Stopped early by memory gate: {[g.gate_type for g in terminal_gates]}"
                )
                for st in wm.task_memory.current_plan:
                    if st.status in (SubtaskStatus.PENDING, SubtaskStatus.IN_PROGRESS):
                        self.memory.update_memory(
                            "update",
                            {
                                "subtask_id": st.subtask_id,
                                "status": SubtaskStatus.SKIPPED.value,
                                "notes": st.notes or gate_note,
                                "reason": "memory_gate_early_stop",
                            },
                        )
                term_status = "abstained"
                if eval_dec.final_answer:
                    drafts.append({"source": "evaluator", "answer": eval_dec.final_answer,
                                   "claims": eval_dec.final_claims, "verification": self._verify_final_answer(
                                       eval_dec.final_answer, eval_dec.final_claims)})
                early_stopped_by_gate = True
                accepted_final_answer = ""
                break

            if eval_dec.decision == "abort":
                term_status = "aborted"
                accepted_final_answer = eval_dec.final_answer
                final_claims = eval_dec.final_claims
                break

            if eval_dec.decision == "replan":
                if replan_count < self.config.max_replans and self._trigger_replan(
                    reason=eval_dec.replan_reason or eval_dec.summary or "evaluator_replan",
                    tool_desc=tool_desc,
                    on_event=on_event,
                ):
                    replan_count += 1
                    continue
                term_status = "blocked"
                delivery_issues.append("replan_unavailable")
                break

            if eval_dec.decision == "finish":
                blocking = self._find_blocking_issues(fb_res)
                proposal_verification = self._verify_final_answer(
                    eval_dec.final_answer,
                    eval_dec.final_claims,
                )
                accepted_final_answer = eval_dec.final_answer
                final_claims = eval_dec.final_claims
                proposed = {u["subtask_id"]: u["status"] for u in eval_dec.subtask_updates}
                for st in wm.task_memory.current_plan:
                    default = "done" if st.subtask_id == subtask.subtask_id else st.status.value
                    if proposed.get(st.subtask_id, default) not in ("done", "skipped"):
                        blocking.append(f"unfinished_subtask={st.subtask_id}")
                if proposed.get(subtask.subtask_id) == "skipped":
                    blocking.append(f"active_subtask_skipped={subtask.subtask_id}")
                delivery_issues = blocking
                updates = list(eval_dec.subtask_updates)
                if subtask.subtask_id not in proposed:
                    updates.append({"subtask_id": subtask.subtask_id, "status": "done"})
                if not blocking:
                    pending_finish_updates = updates
                if blocking or not proposal_verification["passed"]:
                    term_status = "blocked"
                    _emit(on_event, {"type": "guardrail", "step": steps_executed,
                                     "reason": "finish_blocked",
                                     "blocking_issues": blocking + proposal_verification["violations"]})
                    break
                self.memory.update_memory("update", {"subtask_updates": updates})
                term_status = "completed"
                break

        # 5. Final answer synthesis (when not cleanly provided by an unblocked finish)
        final_blocking = self._find_blocking_issues()
        active_gate_msgs = [
            f"{g.gate_type} ({g.action}): {g.reason}" for g in wm.decision_gates
        ]
        eval_decision_answer = bool(accepted_final_answer)
        if not accepted_final_answer:
            self.evaluator.llm_client = TrackedLLMClient(
                self._evaluator_base_llm, "synthesizer", usage_tracker,
                run_logger=run_log,
            )
            final_ctx = self.memory.build_context(
                role="evaluator",
                mode="full",
            )
            warn_parts: List[str] = []
            if active_gate_msgs:
                warn_parts.append(
                    "Active Memory Gates triggered: "
                    + "; ".join(active_gate_msgs)
                    + ". You MUST abstain/report conflict and MUST NOT recommend concrete intercept weapons."
                )
            if final_blocking:
                warn_parts.append(
                    f"Unresolved issues remain ({'; '.join(final_blocking)}). "
                    "Do NOT fabricate a resolution; report conflicts or insufficient evidence."
                )
            conflict_warning = " ".join(warn_parts)
            try:
                accepted_final_answer = self.evaluator.synthesize_final_answer(
                    final_ctx,
                    reason=term_status,
                    conflict_warning=conflict_warning,
                    historical_experiences=self.role_experiences["evaluator"],
                )
            except RuntimeError as exc:
                synthesis_error = str(exc.__cause__ or exc)
            if not accepted_final_answer.strip():
                synthesis_error = synthesis_error or "Empty synthesizer output"

        final_answer_verif = proposal_verification or self._verify_final_answer(accepted_final_answer, final_claims)
        drafts.append({"source": "evaluator" if eval_decision_answer else "synthesizer",
                       "answer": accepted_final_answer, "claims": final_claims,
                       "verification": final_answer_verif})
        selected_revision = len(drafts) - 1
        rewrite_hints = list(final_answer_verif["semantic_diagnostics"])
        if final_answer_verif["claims_not_found_verbatim"]:
            rewrite_hints.append("Declared claims could not be located verbatim in the answer.")
        if (self.config.rewrite_final_answer and self.config.max_finish_blocks > 0
                and rewrite_hints
                and not final_answer_verif["structural_violations"] and not delivery_issues):
            self.evaluator.llm_client = TrackedLLMClient(
                self._evaluator_base_llm, "answer_rewrite", usage_tracker,
                run_logger=run_log,
            )
            draft = self.evaluator.rewrite_answer(
                self.memory.build_context(role="evaluator", mode="full"),
                accepted_final_answer, final_claims, rewrite_hints,
            )
            if draft.evaluation_status == "failed":
                rewrite_error = draft.error_message
                drafts.append({"source": "answer_rewrite", "answer": draft.final_answer, "claims": [],
                               "verification": {"passed": False, "violations": [rewrite_error],
                                                "structural_violations": [rewrite_error],
                                                "semantic_diagnostics": [], "entailment_status": "not_assessed"}})
            else:
                checked = self._verify_final_answer(draft.final_answer, draft.final_claims)
                drafts.append({"source": "answer_rewrite", "answer": draft.final_answer,
                               "claims": draft.final_claims, "verification": checked})
                selected_revision = len(drafts) - 1
                accepted_final_answer, final_answer_verif = draft.final_answer, checked
                if pending_finish_updates and checked["passed"]:
                    self.memory.update_memory("update", {"subtask_updates": pending_finish_updates})
                    term_status = "completed"

        if term_status == "blocked":
            for st in wm.task_memory.current_plan:
                if st.status == SubtaskStatus.IN_PROGRESS:
                    self.memory.update_memory("update", {"subtask_id": st.subtask_id, "status": "blocked",
                                                        "reason": "termination_blocked"})
        snapshot = self.memory.export_snapshot(save_path=None)
        metrics = snapshot["summary_metrics"]
        metrics["llm_usage"] = usage_tracker.summary()
        total_st = len(wm.task_memory.current_plan) or 1
        done_st = sum(
            1
            for st in wm.task_memory.current_plan
            if st.status == SubtaskStatus.DONE
        )
        coverage_score = round(done_st / total_st, 3)

        failed_eval = any(st.evaluation_status == "failed" for st in wm.task_memory.current_plan)
        issues = list(dict.fromkeys(final_blocking + delivery_issues + final_answer_verif["violations"]))
        evaluation = {
            "coverage_score": coverage_score,
            "run_status": "error" if synthesis_error or failed_eval else "finished",
            "inference_status": term_status,
            "ready_to_decide": term_status == "completed" and not issues,
            "blocking_issues": issues,
            "early_stopped_by_gate": early_stopped_by_gate,
            "active_gates": [g.to_dict() for g in wm.decision_gates],
            "answer_verification": final_answer_verif,
            "consistency_status": "failed" if final_answer_verif["violations"] else "passed_checks",
            "external_score": {"status": "not_evaluated"},
            "synthesis_error": synthesis_error,
            "rewrite_error": rewrite_error,
            "selected_answer_revision": selected_revision,
            "summary_metrics": metrics,
        }
        snapshot["evaluation"] = evaluation
        snapshot["answer_history"] = drafts
        target_path = snapshot_path or self.config.snapshot_path
        if target_path:
            target = Path(target_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")

        result = OrchestratorResult(
            task_id=wm.task_memory.task_id,
            question=question,
            answer=accepted_final_answer if (final_answer_verif["passed"] and
                                             not (term_status == "blocked" and eval_decision_answer)) else "",
            status=term_status,
            steps_executed=steps_executed,
            replan_count=replan_count,
            summary_metrics=metrics,
            evaluation=evaluation,
            snapshot=snapshot,
        )
        if run_log is not None:
            try:
                run_log.bind_memory(self.memory)
                run_log.sync_memory(
                    locals().get("step_rec") if steps_executed > 0 else None
                )
                run_log.finalize_success(
                    result=result,
                    memory=self.memory,
                    evaluation=evaluation,
                )
            except Exception:
                pass
        return result
