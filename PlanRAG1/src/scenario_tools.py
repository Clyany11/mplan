"""Backward-compatibility shim for legacy ``from scenario_tools import ...``."""

from __future__ import annotations

from tools.scenario_tools import (
    DEFAULT_DATASET_ROOT,
    INFRA_SOURCES,
    RAW_REPORT_FIELDS,
    ScenarioContext,
    VISIBLE_SCENARIO_FILES,
    _active_intervals,
    _as_of,
    _context,
    _parse_query,
    _read_json,
    _visible_file,
    build_scenario_tools,
    reset_scenario_context,
    rules_lookup,
    scenario_observation_lookup,
    scenario_source_status_lookup,
    set_scenario_context,
    should_use_scenario_tools,
)

__all__ = [
    "DEFAULT_DATASET_ROOT",
    "INFRA_SOURCES",
    "RAW_REPORT_FIELDS",
    "ScenarioContext",
    "VISIBLE_SCENARIO_FILES",
    "_active_intervals",
    "_as_of",
    "_context",
    "_parse_query",
    "_read_json",
    "_visible_file",
    "build_scenario_tools",
    "reset_scenario_context",
    "rules_lookup",
    "scenario_observation_lookup",
    "scenario_source_status_lookup",
    "set_scenario_context",
    "should_use_scenario_tools",
]
