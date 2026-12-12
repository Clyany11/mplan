"""Unified agent tools package for PlanRAG."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List

from .common import (
    GRAPH_DB_TOOL,
    MAX_TOOL_OUTPUT_CHARS,
    RELATIONAL_DB_TOOL,
    RULES_LOOKUP_TOOL,
    SCENARIO_DEPLOYMENT_STATE_TOOL,
    SCENARIO_LOADOUT_STATE_TOOL,
    SCENARIO_OBSERVATION_TOOL,
    SCENARIO_SOURCE_STATUS_TOOL,
    SELF_THINKING_TOOL,
    TRUNCATION_SUFFIX,
    cap_tool_output,
    fake_tool,
)
from .db_tools import build_db_tools, build_tools
from .scenario_tools import (
    DEFAULT_DATASET_ROOT,
    INFRA_SOURCES,
    RAW_REPORT_FIELDS,
    ScenarioContext,
    VISIBLE_SCENARIO_FILES,
    build_scenario_tools,
    build_state_tools,
    deployment_state_lookup,
    loadout_state_lookup,
    reset_scenario_context,
    rules_lookup,
    scenario_observation_lookup,
    scenario_source_status_lookup,
    set_scenario_context,
    should_use_scenario_tools,
)

if TYPE_CHECKING:  # pragma: no cover
    from langchain.agents import Tool


def build_all_tools(
    config: Dict[str, Any],
    gdb_info: str,
    rdb_info: str,
    *,
    include_scenario_tools: bool = False,
) -> List["Tool"]:
    """Assemble core DB/reasoning tools and optionally L3/L4 scenario tools."""
    tools = build_db_tools(config, gdb_info, rdb_info)
    if include_scenario_tools:
        tools.extend(build_scenario_tools())
    return tools


__all__ = [
    "DEFAULT_DATASET_ROOT",
    "GRAPH_DB_TOOL",
    "INFRA_SOURCES",
    "MAX_TOOL_OUTPUT_CHARS",
    "RAW_REPORT_FIELDS",
    "RELATIONAL_DB_TOOL",
    "RULES_LOOKUP_TOOL",
    "SCENARIO_DEPLOYMENT_STATE_TOOL",
    "SCENARIO_LOADOUT_STATE_TOOL",
    "SCENARIO_OBSERVATION_TOOL",
    "SCENARIO_SOURCE_STATUS_TOOL",
    "SELF_THINKING_TOOL",
    "ScenarioContext",
    "TRUNCATION_SUFFIX",
    "VISIBLE_SCENARIO_FILES",
    "build_all_tools",
    "build_db_tools",
    "build_scenario_tools",
    "build_state_tools",
    "build_tools",
    "cap_tool_output",
    "deployment_state_lookup",
    "fake_tool",
    "loadout_state_lookup",
    "reset_scenario_context",
    "rules_lookup",
    "scenario_observation_lookup",
    "scenario_source_status_lookup",
    "set_scenario_context",
    "should_use_scenario_tools",
]
