# -*- coding: utf-8 -*-
"""题目 / 答案行的唯一中文 schema（构建器与校验器共用）。"""
from __future__ import annotations

from typing import Dict, List

from . import config as C

QUESTION_KEYS = (
    "题目编号", "场景编号", "层级", "题型", "时点秒",
    "题目", "允许工具", "规则集编号", "来源说明", "task_parameters",
)
GOLD_KEYS = (
    "题目编号", "场景编号", "层级", "题型", "答案", "完整答案", "推理步骤", "参考工具轨迹",
    "证据引用", "规则引用", "计算版本", "数据来源要求", "时点秒", "需要复核",
)

PROVENANCE = "统一故事场景事实 + 知识库权威登记（MySQL 挂载 / Neo4j 部署 / 规则集）"

TOOLS_L1 = ["mysql.equipment_lookup", "mysql.platform_lookup", "mysql.loadout_lookup"]
TOOLS_L2 = ["mysql.platform_lookup", "mysql.loadout_lookup", "mysql.equipment_lookup",
            "neo4j.deployment_lookup", "neo4j.location_platforms_lookup", "neo4j.zone_link_lookup"]
TOOLS_L3 = ["scenario.observation_lookup", "scenario.source_status_lookup", "rules.lookup"]
TOOLS_L4 = ["mysql.platform_lookup", "mysql.loadout_lookup", "mysql.equipment_lookup",
            "neo4j.deployment_lookup", "neo4j.location_platforms_lookup", "neo4j.zone_link_lookup",
            "rules.lookup", "scenario.observation_lookup", "scenario.source_status_lookup"]


def task_id(scenario_id: str, level: int, rank: int) -> str:
    return "%s_L%d_%02d" % (scenario_id, level, rank)


def question_row(scenario_id: str, tid: str, level: int, kind: str,
                 as_of_s: int, text: str, tools: List[str], parameters=None) -> Dict:
    return {
        "题目编号": tid,
        "场景编号": scenario_id,
        "层级": C.LEVEL_NAMES[level],
        "题型": kind,
        "时点秒": int(as_of_s),
        "题目": text,
        "允许工具": list(tools),
        "规则集编号": C.RULE_SET_ID,
        "来源说明": PROVENANCE,
        "task_parameters": dict(parameters or {}),
    }


def gold_row(scenario_id: str, tid: str, level: int, kind: str, answer: Dict,
             evidence_refs: List[str], rule_refs: List[str],
             required_sources: List[str], as_of_s: int, *, answer_detail=None,
             reasoning_steps=None, reference_tool_trace=None) -> Dict:
    return {
        "题目编号": tid,
        "场景编号": scenario_id,
        "层级": C.LEVEL_NAMES[level],
        "题型": kind,
        "答案": answer,
        "完整答案": answer_detail,
        "推理步骤": list(reasoning_steps or []),
        "参考工具轨迹": list(reference_tool_trace or []),
        "证据引用": sorted(set(evidence_refs)),
        "规则引用": list(rule_refs),
        "计算版本": C.DATASET_VERSION,
        "数据来源要求": list(required_sources),
        "时点秒": int(as_of_s),
        "需要复核": True,
    }


def assert_keys(row: Dict, keys, what: str) -> None:
    if tuple(row.keys()) != tuple(keys):
        raise AssertionError("%s 字段或顺序不符: %s" % (what, list(row.keys())))
