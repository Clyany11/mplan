"""Adapter exposing MultiAgentOrchestrator with app_runner's TaskManager contract."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

from memory import MemoryManager

from .llm_client import LangChainLLMAdapter
from .orchestrator import MultiAgentOrchestrator
from .run_logger import RunLogger
from .schemas import OrchestratorConfig, OrchestratorResult

STATE_TOOL_NAMES = {
    "scenario.deployment_state",
    "scenario.loadout_state",
}

SCENARIO_TOOL_NAMES = {
    "scenario.observation_lookup",
    "scenario.source_status_lookup",
    "rules.lookup",
}

LEVEL_TOOL_NAMES = {
    "L1": {"Relational DB"},
    "L2": {"Graph DB", "Relational DB"} | STATE_TOOL_NAMES,
    "L3": {"Graph DB", "Relational DB"} | STATE_TOOL_NAMES | SCENARIO_TOOL_NAMES,
}


def _unpack_model_input(model_input: str) -> Tuple[str, List[str], List[str]]:
    """Read the legacy batch envelope. Preserve unrecognized input verbatim."""
    text = str(model_input or "")
    header = "输出格式补充：在 Plan 之前必须先输出一行 Question: "
    rules = []
    marker = "本题业务规则如下，请先严格依据这些规则决策：\n"
    if text.startswith(marker):
        body, separator, suffix = text[len(marker):].partition("\n\n" + header)
        if separator:
            rules, text = [body], header + suffix
    if text.startswith(header):
        for match in re.finditer(r"\n\nquestion_num: ([^\n]*)\nlevel: ([^\n]*)\nquestion: ", text):
            number, level = match.groups()
            prefix = f"{header}question_num={number}, level={level}, question="
            if not text.startswith(prefix):
                continue
            question = text[len(prefix):match.start()]
            remainder = text[match.end():]
            if remainder.startswith(question):
                requirements = [text[:match.start()]]
                fields = remainder[len(question):].strip()
                if fields:
                    requirements.append(fields)
                return question, rules, requirements
    return text, rules, []


def _select_tools_for_level(tools: Sequence[Any], level: Optional[str]) -> List[Any]:
    norm_level = str(level or "").strip().upper()
    allowed = LEVEL_TOOL_NAMES.get(norm_level)
    if not allowed:
        return list(tools)
    selected = [
        t for t in tools if str(getattr(t, "name", "") or "") in allowed
    ]
    return selected or list(tools)


def _format_plan_text(subtasks: Sequence[Any]) -> str:
    lines: List[str] = []
    for idx, item in enumerate(subtasks or [], start=1):
        if isinstance(item, dict):
            sid = str(item.get("subtask_id") or f"ST-{idx}")
            desc = str(item.get("description") or "").strip()
            status = item.get("status")
            status_val = status.value if hasattr(status, "value") else str(status or "")
            prefix = f"{idx}. [{status_val}] " if status_val else f"{idx}. "
            lines.append(f"{prefix}{sid}: {desc}".strip())
        else:
            lines.append(f"{idx}. {item}")
    return "\n".join(lines)


def _extract_subtask_num(subtask_id: str) -> Optional[int]:
    m = re.search(r"(\d+)$", str(subtask_id or "").strip())
    return int(m.group(1)) if m else None


def _build_step_label(event: Dict[str, Any]) -> Tuple[int, str, str]:
    step = int(event.get("step", 0) or 0)
    sid = str(event.get("subtask_id") or "")
    desc = str(event.get("subtask_description") or "")
    plan_step = event.get("subtask_index") or _extract_subtask_num(sid) or step
    step_label = (
        f"Step {plan_step}: [{sid}] {desc}".strip()
        if sid
        else f"Step {plan_step}: {desc}".strip()
    )
    return step, sid, step_label


def _wrap_console_event_handler(
    on_event: Optional[Callable[[Dict[str, Any]], None]]
) -> Optional[Callable[[Dict[str, Any]], None]]:
    """Translate MultiAgentOrchestrator events into PlanRagConsole SSE schema."""
    if on_event is None:
        return None

    def handler(event: Dict[str, Any]) -> None:
        etype = event.get("type")
        if etype == "plan":
            plan_text = _format_plan_text(event.get("subtasks") or [])
            on_event(
                {
                    "type": "plan",
                    "plan": plan_text,
                    "updated": False,
                    "plan_version": event.get("plan_version", 1),
                    "subtasks": event.get("subtasks") or [],
                }
            )
            return

        if etype == "replan":
            plan_text = _format_plan_text(event.get("subtasks") or [])
            on_event(
                {
                    "type": "replan",
                    "reason": event.get("reason", ""),
                    "new_plan": plan_text,
                    "plan_version": event.get("plan_version"),
                }
            )
            on_event(
                {
                    "type": "plan",
                    "plan": plan_text,
                    "updated": True,
                    "plan_version": event.get("plan_version"),
                    "subtasks": event.get("subtasks") or [],
                }
            )
            return

        if etype == "tool":
            step, _sid, step_label = _build_step_label(event)
            on_event(
                {
                    "type": "action",
                    "step": step,
                    "current_step": step_label,
                    "thought": event.get("thought") or "",
                    "tool": str(event.get("tool_name") or ""),
                    "tool_input": str(event.get("action_input") or ""),
                }
            )
            return

        if etype == "subtask_done":
            step, sid, step_label = _build_step_label(event)
            on_event(
                {
                    "type": "action",
                    "step": step,
                    "current_step": step_label,
                    "thought": event.get("thought") or "",
                    "tool": "WorkingMemory",
                    "tool_input": "",
                }
            )
            reason = str(
                event.get("reason") or "所需证据已在工作记忆中，交由 Evaluator 核验。"
            ).strip()
            on_event(
                {
                    "type": "observation",
                    "step": step,
                    "subtask_id": sid,
                    "summary": f"[subtask_done | 复用记忆] {reason}",
                }
            )
            return

        on_event(event)

    return handler


class MultiAgentTaskManager:
    """Drop-in TaskManager wrapper for ``app_runner.run_planrag``."""

    def __init__(
        self,
        orchestrator: MultiAgentOrchestrator,
        *,
        level: str = "L3",
        verbose: bool = False,
    ) -> None:
        self.orchestrator = orchestrator
        self.level = level
        self.verbose = verbose
        self._on_event: Optional[Callable[[Dict[str, Any]], None]] = None
        self.last_evaluation: Dict[str, Any] = {}
        self.last_result: Optional[OrchestratorResult] = None
        self.last_run_log_dir: Optional[str] = None

    @property
    def memory_manager(self) -> MemoryManager:
        return self.orchestrator.memory

    @classmethod
    def from_llm_and_tools(
        cls,
        llm: Any,
        tools: Sequence[Any],
        *,
        level: str = "L3",
        verbose: bool = False,
        config: Optional[OrchestratorConfig] = None,
        memory_manager: Optional[MemoryManager] = None,
        historical_experiences: Union[str, Dict[str, str]] = "",
        **kwargs: Any,
    ) -> "MultiAgentTaskManager":
        selected_tools = _select_tools_for_level(tools, level)
        client = llm if hasattr(llm, "chat") else LangChainLLMAdapter(llm)
        orchestrator = MultiAgentOrchestrator(
            llm_client=client,
            tools=selected_tools,
            memory_manager=memory_manager,
            config=config,
            historical_experiences=historical_experiences,
        )
        return cls(orchestrator, level=level, verbose=verbose)

    def run(
        self,
        model_input: str,
        callbacks: Optional[List[Any]] = None,
        **kwargs: Any,
    ) -> str:
        if "original_question" in kwargs:
            question, constraints, requirements = kwargs["original_question"], [], []
        else:
            question, constraints, requirements = _unpack_model_input(model_input)
        constraints.extend(kwargs.get("constraints") or [])
        requirements.extend(kwargs.get("output_requirements") or [])
        run_log = None
        if kwargs.get("enable_run_log", True):
            try:
                run_log = RunLogger(metadata=kwargs.get("run_metadata"))
                self.last_run_log_dir = str(run_log.run_dir)
            except Exception:
                run_log = None
        try:
            result = self.orchestrator.run(
                question,
                constraints=constraints,
                output_requirements=requirements,
                on_event=_wrap_console_event_handler(self._on_event),
                snapshot_path=kwargs.get("snapshot_path"),
                run_logger=run_log,
            )
        except BaseException as exc:
            if run_log is not None:
                try:
                    run_log.finalize_error(exc, memory=self.orchestrator.memory)
                except Exception:
                    pass
            raise
        self.last_result = result
        self.last_evaluation = dict(result.evaluation)
        return result.answer
