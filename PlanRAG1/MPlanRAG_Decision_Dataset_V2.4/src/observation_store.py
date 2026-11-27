# -*- coding: utf-8 -*-
"""V2.4 场景观测查询与确定性证据评估。

- lookup_raw_observations / lookup_source_status: 面向 Agent 的工具接口，只执行时间门控，
  不代为计算证据状态、冲突字段、独立来源数或排除结论（去包办）。
- evaluate_observations: 仅限数据构建、Oracle 与独立校验器在评测侧调用。
"""
from __future__ import annotations

from collections import Counter

TOOL_NAMES = ("scenario.observation_lookup", "scenario.source_status_lookup")

RAW_REPORT_FIELDS = (
    "observation_id",
    "wave_id",
    "event_id",
    "track_id",
    "source_id",
    "source_name",
    "independence_group",
    "observed_at_s",
    "received_at_s",
    "reported_equipment_id",
    "reported_threat_class",
    "reported_zone_id",
    "reported_zone_name",
    "reported_state",
    "confidence_band",
    "report_quality",
    "source_status_at_receipt",
    "report_text",
)


def lookup_raw_observations(runtime_scenario: dict, track_id: str, as_of_s: int) -> dict:
    """Agent 工具接口：仅按 received_at_s <= as_of_s 返回已到达的原始观测列表。"""
    as_of = int(as_of_s)
    rows = [
        r for r in runtime_scenario.get("observations", [])
        if r.get("track_id") == track_id and r.get("received_at_s", 0) <= as_of
    ]
    rows.sort(key=lambda x: (x.get("received_at_s", 0), x.get("observation_id", "")))
    arrived = [
        {k: row.get(k) for k in RAW_REPORT_FIELDS if k in row}
        for row in rows
    ]
    return {
        "track_id": track_id,
        "as_of_s": as_of,
        "arrived_reports": arrived,
    }


def evaluate_observations(runtime_scenario: dict, track_id: str, as_of_s: int) -> dict:
    """评测端专用：对合成观测执行时间、来源可用性、质量、独立性与一致性判定。"""
    policy = runtime_scenario.get("observation_policy", {})
    min_sources = int(policy.get("min_independent_sources", 2))
    rows = [r for r in runtime_scenario.get("observations", []) if r.get("track_id") == track_id]
    eligible, excluded = [], []
    for row in sorted(rows, key=lambda x: (x.get("received_at_s", 0), x.get("observation_id", ""))):
        reason = None
        if row.get("received_at_s", 0) > as_of_s:
            reason = "尚未接收"
        elif row.get("source_status_at_receipt") != "可用":
            reason = "来源不可用"
        elif any(
            x.get("source_id") == row.get("source_id")
            and x.get("from_s", 0) <= row.get("received_at_s", 0) < x.get("until_s", 10**18)
            for x in runtime_scenario.get("observation_source_availability", [])
        ):
            reason = "来源不可用"
        elif row.get("report_quality") != "有效":
            reason = "报告质量无效"
        if reason:
            excluded.append({"observation_id": row["observation_id"], "reason": reason})
        else:
            eligible.append(row)

    signatures = Counter(
        (r.get("reported_equipment_id"), r.get("reported_threat_class"), r.get("reported_zone_id"))
        for r in eligible
    )
    source_count = len({r.get("independence_group", r.get("source_id")) for r in eligible})
    conflict_fields = []
    for field in ("reported_equipment_id", "reported_threat_class", "reported_zone_id"):
        values = {r.get(field) for r in eligible if r.get(field) is not None}
        if len(values) > 1:
            conflict_fields.append(field)

    if source_count < min_sources:
        status = "INSUFFICIENT"
    elif conflict_fields:
        status = "CONFLICTING"
    else:
        status = "CONFIRMED"

    signature = None
    if status == "CONFIRMED" and eligible:
        signature = next(iter(signatures))
    unknown_fields = [
        field for field in ("reported_equipment_id", "reported_threat_class", "reported_zone_id", "reported_state")
        if not any(r.get(field) is not None for r in eligible)
    ]
    return {
        "track_id": track_id,
        "as_of_s": as_of_s,
        "status": status,
        "eligible_reports": eligible,
        "excluded_reports": excluded,
        "independent_source_count": source_count,
        "required_source_count": min_sources,
        "conflict_fields": conflict_fields,
        "unknown_fields": unknown_fields,
        "confirmed_equipment_id": signature[0] if signature else None,
        "confirmed_threat_class": signature[1] if signature else None,
        "confirmed_zone_id": signature[2] if signature else None,
        "observation_ids": [r["observation_id"] for r in eligible],
    }


def lookup(runtime_scenario: dict, track_id: str, as_of_s: int) -> dict:
    """模型工具接口：仅返回已到达的原始观测报告列表，不预先替模型下结论。"""
    return lookup_raw_observations(runtime_scenario, track_id, as_of_s)


def lookup_source_status(runtime_scenario: dict, source_id: str, as_of_s: int) -> dict:
    intervals = runtime_scenario.get("observation_source_availability", [])
    active = [
        x for x in intervals
        if x.get("source_id") == source_id
        and x.get("from_s", 0) <= as_of_s < x.get("until_s", 10**18)
    ]
    return {
        "source_id": source_id,
        "as_of_s": as_of_s,
        "status": "不可用" if active else "可用",
        "active_intervals": active,
    }
