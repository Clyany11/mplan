"""Adapter exposing MultiAgentOrchestrator with app_runner's TaskManager contract."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from memory import MemoryManager

from .llm_client import LangChainLLMAdapter
from .orchestrator import MultiAgentOrchestrator
from .schemas import OrchestratorConfig, OrchestratorResult

SCENARIO_TOOL_NAMES = {
    "scenario.observation_lookup",
    "scenario.source_status_lookup",
    "rules.lookup",
}

LEVEL_TOOL_NAMES = {
    "L1": {"Relational DB"},
    "L2": {"Graph DB", "Relational DB"},
    "L3": {"Graph DB", "Relational DB"} | SCENARIO_TOOL_NAMES,
    "L4": {"Graph DB", "Relational DB"} | SCENARIO_TOOL_NAMES,
}


def _extract_question_and_rules(model_input: str) -> Tuple[str, List[str]]:
    text = str(model_input or "")
    rules: List[str] = []
    rules_match = re.search(
        r"本题业务规则如下，请先严格依据这些规则决策：\n(.*?)\n\n",
        text,
        re.DOTALL,
    )
    if rules_match:
        raw_rules = rules_match.group(1).strip()
        if raw_rules:
            rules = [line.strip() for line in raw_rules.splitlines() if line.strip()]

    question = ""
    question_match = re.search(r"question:\s*(.+?)$", text, re.MULTILINE)
    if question_match:
        question = question_match.group(1).strip()

    if not question:
        question = text.strip()
    return question, rules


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
            step = event.get("step", 0)
            sid = event.get("subtask_id") or ""
            desc = event.get("subtask_description") or ""
            step_label = f"Step {step}: [{sid}] {desc}".strip() if sid else f"Step {step}: {desc}".strip()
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
        **kwargs: Any,
    ) -> "MultiAgentTaskManager":
        selected_tools = _select_tools_for_level(tools, level)
        client = llm if hasattr(llm, "chat") else LangChainLLMAdapter(llm)
        orchestrator = MultiAgentOrchestrator(
            llm_client=client,
            tools=selected_tools,
            memory_manager=memory_manager,
            config=config,
        )
        return cls(orchestrator, level=level, verbose=verbose)

    def run(
        self,
        model_input: str,
        callbacks: Optional[List[Any]] = None,
        **kwargs: Any,
    ) -> str:
        question, constraints = _extract_question_and_rules(model_input)
        result = self.orchestrator.run(
            question,
            constraints=constraints,
            on_event=_wrap_console_event_handler(self._on_event),
            snapshot_path=kwargs.get("snapshot_path"),
        )
        self.last_result = result
        self.last_evaluation = dict(result.evaluation)
        return result.answer
