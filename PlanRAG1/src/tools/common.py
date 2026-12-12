"""Shared constants and wrappers for PlanRAG agent tools."""

from __future__ import annotations

from typing import Any, Callable

MAX_TOOL_OUTPUT_CHARS = 20000
TRUNCATION_SUFFIX = (
    "\n...（返回结果过长已截断，请使用 WHERE / LIMIT 缩小范围后重新查询）"
)

GRAPH_DB_TOOL = "Graph DB"
RELATIONAL_DB_TOOL = "Relational DB"
SELF_THINKING_TOOL = "Self thinking"
SCENARIO_OBSERVATION_TOOL = "scenario.observation_lookup"
SCENARIO_SOURCE_STATUS_TOOL = "scenario.source_status_lookup"
SCENARIO_DEPLOYMENT_STATE_TOOL = "scenario.deployment_state"
SCENARIO_LOADOUT_STATE_TOOL = "scenario.loadout_state"
RULES_LOOKUP_TOOL = "rules.lookup"


def fake_tool(query: str) -> str:
    """Placeholder executor for the Self thinking pseudo-tool."""
    return ""


def cap_tool_output(
    query_func: Callable[[str], Any],
    max_chars: int = MAX_TOOL_OUTPUT_CHARS,
) -> Callable[[str], Any]:
    """限制单次查询返回的文本长度，避免整表 dump 撑爆后续 prompt 上下文。"""

    def runner(query: str) -> Any:
        output = query_func(query)
        if isinstance(output, str) and len(output) > max_chars:
            clipped = output[:max_chars]
            clipped = clipped[: clipped.rfind("\n")] if "\n" in clipped else clipped
            output = clipped + TRUNCATION_SUFFIX
        return output

    return runner
