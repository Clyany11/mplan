# -*- coding: utf-8 -*-
"""题目 / 答案行的唯一 schema 与 L4 行构造（构建器与校验器共用）。"""
from __future__ import annotations

from typing import Dict, List

from .config import (BASE_REQUIRED_TOOLS, L4_ORACLE_VERSION, L4_PROVENANCE,
                     L4_RULE_SET_ID, ZONE_TASK_KINDS)

# 行级 schema（构建时写入，校验时逐字段比对）
QUESTION_ROW_KEYS = frozenset({
    "task_id", "scenario_id", "rule_set_id", "level", "task_kind",
    "as_of_s", "question", "allowed_tools", "provenance",
})
GOLD_ROW_KEYS = frozenset({
    "task_id", "scenario_id", "level", "task_kind", "answer",
    "evidence_refs", "rule_refs", "oracle_version", "required_sources",
    "as_of_s", "verification_required",
})
# gold.answer 的字段顺序即写盘顺序，不要改
ANSWER_KEYS = (
    "decision_status", "decision_status_cn", "answer_text",
    "interceptor_id", "interceptor_name", "interceptor_class",
    "unique_candidate_id", "ambiguous_candidate_ids", "dual_salvo",
    "rank", "ranking", "threat_id", "threat_class",
    "engagement_distance_km", "platform_distance_km", "answer_format",
)
# 校验时逐题复算比对的关键决策字段
RECOMPUTE_FIELDS = ("decision_status", "answer_text", "interceptor_id",
                    "interceptor_name", "interceptor_class", "dual_salvo",
                    "rule_refs", "platform_distance_km")


def required_tools_for(task_kind: str) -> List[str]:
    """L4 题的 required_sources：区域类题目额外需要 zone_link 佐证。"""
    tools = list(BASE_REQUIRED_TOOLS)
    if task_kind in ZONE_TASK_KINDS:
        tools.append("neo4j.zone_link_lookup")
    return tools


def l4_question_row(sid: str, task_id: str, event: dict, sample: dict) -> dict:
    return {
        "task_id": task_id,
        "scenario_id": sid,
        "rule_set_id": L4_RULE_SET_ID,
        "level": "L4",
        "task_kind": event["task_kind"],
        "as_of_s": int(event["as_of_s"]),
        "question": sample["question"],
        "allowed_tools": list(event["allowed_tools"]),
        "provenance": L4_PROVENANCE,
    }


def l4_gold_row(sid: str, task_id: str, event: dict, sample: dict) -> dict:
    gold = sample["gold"]
    answer = {key: gold[key] for key in ANSWER_KEYS}
    return {
        "task_id": task_id,
        "scenario_id": sid,
        "level": "L4",
        "task_kind": event["task_kind"],
        "answer": answer,
        "evidence_refs": list(gold["evidence_refs"]),
        "rule_refs": list(gold["rule_refs"]),
        "oracle_version": gold["oracle_version"],
        "required_sources": required_tools_for(event["task_kind"]),
        "as_of_s": int(event["as_of_s"]),
        "verification_required": True,
    }


def l4_scenario_context(scenario: dict, sid: str,
                        task_id_by_index: Dict[int, str],
                        kb_fingerprint: dict) -> dict:
    """l4_routeB.json 内容：Oracle 独立复算所需的全部场景事实。"""
    events = []
    for event in scenario["events"]:
        events.append({
            "event_index": event["event_index"],
            "task_id": task_id_by_index[event["event_index"]],
            "task_kind": event["task_kind"],
            "question_goal": event["question_goal"],
            "as_of_s": int(event["as_of_s"]),
            "condition": event["condition"],
            "narrative": event["narrative"],
            "required_sources": list(event["required_sources"]),
            "allowed_tools": list(event["allowed_tools"]),
            "scenario_overlays": list(event.get("scenario_overlays") or []),
            "scenario_faults": list(event.get("scenario_faults") or []),
        })
    return {
        "scenario_id": sid,
        "routeB_scenario_id": scenario["scenario_id"],
        "family": scenario["family"],
        "family_cn": scenario["family_cn"],
        "world_version": scenario["world_version"],
        "rule_set_id": L4_RULE_SET_ID,
        "oracle_version": L4_ORACLE_VERSION,
        "kb_fingerprint": kb_fingerprint,
        "events": events,
    }
