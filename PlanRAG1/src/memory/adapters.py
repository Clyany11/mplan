"""Deterministic-first observation adapters for Memory Construction.

Adapters convert raw ``ObservationRecord`` payloads into standardized
candidate evidence dictionaries. Every adapter enforces the time iron rule:
``timestamp`` is populated ONLY when the upstream payload itself contains a
non-empty data/version time field; otherwise it remains ``None``.
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .schemas import EvidenceStatus, ObservationRecord

TIME_FIELD_PRIORITY: Tuple[str, ...] = (
    "timestamp",
    "data_timestamp",
    "version_time",
    "updated_at",
    "observed_at_s",
    "观测时刻秒",
    "observed_at",
    "reported_at_s",
    "上报时刻秒",
    "reported_at",
    "received_at_s",
    "接收时刻秒",
    "received_at",
    "registered_at_s",
    "登记时刻秒",
    "as_of_s",
    "判定时点秒",
    "assessment_time_s",
    "判定时刻秒",
    "compare_time_s",
    "对比时刻秒",
    "baseline_time_s",
    "基线时刻秒",
    "effective_at",
    "valid_from",
    "event_time",
    "version",
    "时间戳",
    "更新时间",
    "版本时间",
)
_TIME_FIELD_SET = set(TIME_FIELD_PRIORITY)

_ENTITY_ID_KEYS: Tuple[str, ...] = (
    "platform_id",
    "equip_id",
    "equipment_id",
    "weapon_equip_id",
    "interceptor_id",
    "location_id",
    "track_id",
    "source_id",
    "rule_id",
    "entity_id",
    "target_id",
    "threat_id",
    "event_id",
    "wave_id",
    "id",
    "平台编号",
    "装备编号",
    "武器装备编号",
    "拦截弹编号",
    "地点编号",
    "航迹编号",
    "来源编号",
    "事件编号",
    "波次编号",
)

_PLATFORM_ROW_KEYS = {
    "platform_id",
    "platform_name",
    "platform_type",
    "domain",
    "faction",
    "max_speed_kmh",
}

_PAIR_ANCHOR_CANDIDATES: Tuple[Tuple[str, str], ...] = (
    ("src_loc", "dst_loc"),
    ("l1.id", "l2.id"),
    ("source", "target"),
    ("from_id", "to_id"),
    ("platform_id", "location_id"),
    ("p.id", "l.id"),
    ("p1.id", "p2.id"),
    ("l.id", "other.id"),
    ("l.id", "other_loc"),
    ("p.id", "other_loc"),
    ("platform_id", "other_loc"),
    ("loc_id", "other_loc"),
    ("location_a_id", "location_b_id"),
    ("attacker_location_id", "defender_location_id"),
    ("a.id", "b.id"),
)

ZH_TO_EN_PREDICATE: Dict[str, str] = {
    "观测编号": "observation_id",
    "波次编号": "wave_id",
    "事件编号": "event_id",
    "轮次": "round_no",
    "航迹编号": "track_id",
    "来源编号": "source_id",
    "来源名称": "source_name",
    "来源类型": "source_type",
    "独立性分组": "independence_group",
    "上报装备编号": "reported_equipment_id",
    "上报威胁类别": "reported_threat_class",
    "上报区域编号": "reported_zone_id",
    "上报区域名称": "reported_zone_name",
    "上报状态": "reported_state",
    "置信等级": "confidence_band",
    "报告质量": "report_quality",
    "来源状态": "source_status",
    "接收时来源状态": "source_status_at_receipt",
    "报告原文": "report_text",
    "状态": "status",
    "故障窗口": "active_intervals",
    "数据源": "source",
}

_TRACK_CLAIM_PREDICATES = {
    "reported_equipment_id",
    "reported_threat_class",
    "reported_zone_id",
    "reported_zone_name",
    "reported_state",
}

_INVALID_QUALITY_VALUES = {"无效", "invalid"}
_UNAVAILABLE_SOURCE_VALUES = {"不可用", "unavailable"}

_RULE_LINE_RE = re.compile(
    r"^\s*-\s*([A-Za-z0-9_.-]+)(?:（([^）]+)）)?\s*[：:]\s*(.+?)\s*$"
)
_PRECISION_LINE_RE = re.compile(r"^\s*排序字段定义\s*[：:]\s*(.+?)\s*$")


def _is_blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and value.strip() == "":
        return True
    return False


def _is_error_text(text: str) -> bool:
    stripped = text.strip().lower()
    return stripped.startswith(("error:", "tool error", "traceback", "exception:"))


def _parse_json_payload(raw: Any) -> Optional[Any]:
    """Safely parse dict/list or JSON string; return None on non-JSON or error text."""
    if isinstance(raw, (dict, list)):
        return raw
    if not isinstance(raw, str):
        return None
    stripped = raw.strip()
    if not stripped or _is_error_text(stripped):
        return None
    if not stripped.startswith(("{", "[")):
        return None
    try:
        return json.loads(stripped)
    except Exception:
        return None


def extract_data_timestamp(
    mapping: Optional[Dict[str, Any]],
    fallback_mapping: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Extract upstream data/version timestamp ONLY if explicitly present and non-empty."""
    for source_map in (mapping, fallback_mapping):
        if not isinstance(source_map, dict):
            continue
        for key in TIME_FIELD_PRIORITY:
            if key in source_map:
                val = source_map.get(key)
                if not _is_blank(val):
                    return str(val).strip()
    return None


def flatten_value(
    prefix: str, value: Any, max_depth: int = 5
) -> List[Tuple[str, Any]]:
    """Expand nested dicts and JSON-object strings into dotted predicate/value pairs."""
    if _is_blank(value):
        return []
    if max_depth <= 0:
        return [(prefix, value)]

    resolved = value
    if isinstance(resolved, str):
        stripped = resolved.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict):
                    resolved = parsed
            except Exception:
                pass

    if isinstance(resolved, dict):
        items: List[Tuple[str, Any]] = []
        for k, v in resolved.items():
            key_str = str(k).strip()
            if not key_str:
                continue
            sub_prefix = f"{prefix}.{key_str}" if prefix else key_str
            items.extend(flatten_value(sub_prefix, v, max_depth=max_depth - 1))
        return items

    if isinstance(resolved, list) and not resolved:
        return []

    return [(prefix, resolved)]


def make_candidate(
    *,
    subject: str,
    predicate: str,
    value: Any,
    source: str,
    observation_id: Optional[str],
    timestamp: Optional[str] = None,
    scope: str = "global",
    status: EvidenceStatus = EvidenceStatus.VALID,
) -> Dict[str, Any]:
    """Build a standardized candidate evidence dictionary."""
    clean_ts = str(timestamp).strip() if not _is_blank(timestamp) else None
    return {
        "subject": str(subject).strip(),
        "predicate": str(predicate).strip(),
        "value": value,
        "source": str(source).strip(),
        "scope": str(scope or "global").strip() or "global",
        "observation_id": observation_id,
        "timestamp": clean_ts,
        "status": status.value if isinstance(status, EvidenceStatus) else str(status),
    }


def _emit_flattened(
    out: List[Dict[str, Any]],
    *,
    subject: str,
    predicate: str,
    raw_value: Any,
    source: str,
    observation_id: Optional[str],
    timestamp: Optional[str],
    scope: str = "global",
    status: EvidenceStatus = EvidenceStatus.VALID,
) -> None:
    for flat_pred, flat_val in flatten_value(predicate, raw_value):
        out.append(
            make_candidate(
                subject=subject,
                predicate=flat_pred,
                value=flat_val,
                source=source,
                observation_id=observation_id,
                timestamp=timestamp,
                scope=scope,
                status=status,
            )
        )


def _first_non_blank(row: Dict[str, Any], keys: Iterable[str]) -> Optional[str]:
    for key in keys:
        if key in row and not _is_blank(row.get(key)):
            return str(row[key]).strip()
    return None


class ObservationAdapter(ABC):
    """Abstract base class for converting ObservationRecord into candidate facts."""

    @abstractmethod
    def can_handle(self, record: ObservationRecord) -> bool:
        """Return True when this adapter handles the given ObservationRecord."""

    @abstractmethod
    def parse(self, record: ObservationRecord) -> List[Dict[str, Any]]:
        """Parse ObservationRecord into standardized candidate evidence dicts."""


class RelationalTableAdapter(ObservationAdapter):
    """Deterministic adapter for Relational DB (MySQL) query outputs."""

    def can_handle(self, record: ObservationRecord) -> bool:
        name = (record.tool_name or "").strip().lower()
        return "relational db" in name or any(
            tok in name for tok in ("sql", "mysql", "rdb")
        )

    def parse(self, record: ObservationRecord) -> List[Dict[str, Any]]:
        payload = _parse_json_payload(record.observation)
        if payload is None:
            return []

        rows: Optional[List[Any]] = None
        payload_ts: Optional[str] = None
        if isinstance(payload, dict):
            raw_rows = payload.get("rows")
            if isinstance(raw_rows, list):
                rows = raw_rows
                payload_ts = extract_data_timestamp(payload)
        elif isinstance(payload, list):
            rows = payload

        if not rows:
            return []

        candidates: List[Dict[str, Any]] = []
        source = record.tool_name or "Relational DB"

        for row in rows:
            if not isinstance(row, dict) or not row:
                continue
            row_ts = extract_data_timestamp(row)
            eff_ts = row_ts if row_ts is not None else payload_ts

            platform_id = _first_non_blank(row, ("platform_id", "平台编号"))
            equip_id = _first_non_blank(
                row, ("equip_id", "equipment_id", "weapon_equip_id", "装备编号")
            )

            # Joined platform + equipment loadout row
            if platform_id and equip_id:
                candidates.append(
                    make_candidate(
                        subject=platform_id,
                        predicate="mounts_equipment",
                        value=equip_id,
                        source=source,
                        observation_id=record.observation_id,
                        timestamp=eff_ts,
                        scope=f"loadout:{equip_id}",
                    )
                )
                has_equip_name = any(
                    k in row and not _is_blank(row.get(k))
                    for k in ("equip_name", "equipment_name", "装备名称")
                )
                for col, val in row.items():
                    if _is_blank(val) or col in _TIME_FIELD_SET:
                        continue
                    if col in ("platform_id", "equip_id", "equipment_id", "平台编号", "装备编号"):
                        continue
                    if col in ("quantity", "数量"):
                        candidates.append(
                            make_candidate(
                                subject=f"{platform_id}:{equip_id}",
                                predicate="loadout_quantity",
                                value=val,
                                source=source,
                                observation_id=record.observation_id,
                                timestamp=eff_ts,
                            )
                        )
                        continue
                    if col in _PLATFORM_ROW_KEYS or (col == "name" and has_equip_name):
                        target_subject = platform_id
                    else:
                        target_subject = equip_id
                    _emit_flattened(
                        candidates,
                        subject=target_subject,
                        predicate=str(col),
                        raw_value=val,
                        source=source,
                        observation_id=record.observation_id,
                        timestamp=eff_ts,
                    )
                continue

            # Single-entity anchored row
            subject = _first_non_blank(row, _ENTITY_ID_KEYS)
            if not subject:
                continue

            for col, val in row.items():
                if _is_blank(val) or col in _TIME_FIELD_SET:
                    continue
                if row.get(col) == subject and col in _ENTITY_ID_KEYS:
                    continue
                _emit_flattened(
                    candidates,
                    subject=subject,
                    predicate=str(col),
                    raw_value=val,
                    source=source,
                    observation_id=record.observation_id,
                    timestamp=eff_ts,
                )

        return candidates


class GraphQueryAdapter(ObservationAdapter):
    """Deterministic adapter for Graph DB (Neo4j) node/relationship/path/projection rows."""

    def can_handle(self, record: ObservationRecord) -> bool:
        name = (record.tool_name or "").strip().lower()
        return name == "graph db" or any(
            tok in name for tok in ("neo4j", "graph", "cypher")
        )

    @staticmethod
    def _node_id(node_obj: Dict[str, Any]) -> Optional[str]:
        props = node_obj.get("properties")
        if not isinstance(props, dict):
            return None
        return _first_non_blank(props, ("id", "platform_id", "location_id", "name"))

    def _emit_node(
        self,
        out: List[Dict[str, Any]],
        node_obj: Dict[str, Any],
        source: str,
        observation_id: Optional[str],
        timestamp: Optional[str],
    ) -> Optional[str]:
        node_id = self._node_id(node_obj)
        if not node_id:
            return None
        labels = node_obj.get("labels")
        if isinstance(labels, list) and labels:
            out.append(
                make_candidate(
                    subject=node_id,
                    predicate="labels",
                    value=list(labels),
                    source=source,
                    observation_id=observation_id,
                    timestamp=timestamp,
                )
            )
        props = node_obj.get("properties")
        if isinstance(props, dict):
            node_ts = extract_data_timestamp(props, {"timestamp": timestamp} if timestamp else None)
            for k, v in props.items():
                if _is_blank(v) or k in _TIME_FIELD_SET or (k == "id" and str(v).strip() == node_id):
                    continue
                _emit_flattened(
                    out,
                    subject=node_id,
                    predicate=str(k),
                    raw_value=v,
                    source=source,
                    observation_id=observation_id,
                    timestamp=node_ts,
                )
        return node_id

    def parse(self, record: ObservationRecord) -> List[Dict[str, Any]]:
        payload = _parse_json_payload(record.observation)
        if payload is None:
            return []

        rows: Optional[List[Any]] = None
        payload_ts: Optional[str] = None
        if isinstance(payload, dict):
            raw_rows = payload.get("rows")
            if isinstance(raw_rows, list):
                rows = raw_rows
                payload_ts = extract_data_timestamp(payload)
        elif isinstance(payload, list):
            rows = payload

        if not rows:
            return []

        candidates: List[Dict[str, Any]] = []
        source = record.tool_name or "Graph DB"

        for row in rows:
            if not isinstance(row, dict) or not row:
                continue
            row_ts = extract_data_timestamp(row)
            eff_ts = row_ts if row_ts is not None else payload_ts

            handled_structural = False
            row_nodes: List[str] = []

            # 1. Handle Neo4j serialized path / node / relationship objects
            for col, val in row.items():
                if not isinstance(val, dict):
                    continue
                obj_type = val.get("type")
                if obj_type == "path":
                    handled_structural = True
                    nodes = val.get("nodes") or []
                    rels = val.get("relationships") or []
                    path_node_ids: List[Optional[str]] = []
                    for node_obj in nodes:
                        if isinstance(node_obj, dict):
                            nid = self._emit_node(
                                candidates, node_obj, source, record.observation_id, eff_ts
                            )
                            path_node_ids.append(nid)
                        else:
                            path_node_ids.append(None)
                    for idx, rel_obj in enumerate(rels):
                        if not isinstance(rel_obj, dict):
                            continue
                        rel_label = str(rel_obj.get("label") or "").strip()
                        if not rel_label:
                            continue
                        src_id = path_node_ids[idx] if idx < len(path_node_ids) else None
                        dst_id = path_node_ids[idx + 1] if idx + 1 < len(path_node_ids) else None
                        if src_id and dst_id:
                            edge_scope = (
                                "global"
                                if rel_label == "DEPLOYED_AT"
                                else f"edge:{src_id}->{dst_id}"
                            )
                            candidates.append(
                                make_candidate(
                                    subject=src_id,
                                    predicate=rel_label,
                                    value=dst_id,
                                    source=source,
                                    observation_id=record.observation_id,
                                    timestamp=eff_ts,
                                    scope=edge_scope,
                                )
                            )
                            rel_props = rel_obj.get("properties")
                            if isinstance(rel_props, dict):
                                edge_subject = f"{src_id}-[{rel_label}]->{dst_id}"
                                for pk, pv in rel_props.items():
                                    if _is_blank(pv) or pk in _TIME_FIELD_SET:
                                        continue
                                    _emit_flattened(
                                        candidates,
                                        subject=edge_subject,
                                        predicate=str(pk),
                                        raw_value=pv,
                                        source=source,
                                        observation_id=record.observation_id,
                                        timestamp=eff_ts,
                                    )
                elif obj_type == "node":
                    handled_structural = True
                    nid = self._emit_node(
                        candidates, val, source, record.observation_id, eff_ts
                    )
                    if nid:
                        row_nodes.append(nid)

            # Serialized standalone relationship when row also has 2 node/entity anchors
            for col, val in row.items():
                if not isinstance(val, dict) or val.get("type") != "relationship":
                    continue
                handled_structural = True
                rel_label = str(val.get("label") or "").strip()
                if not rel_label:
                    continue
                src_id = row_nodes[0] if len(row_nodes) >= 2 else None
                dst_id = row_nodes[1] if len(row_nodes) >= 2 else None
                if not (src_id and dst_id):
                    for left_k, right_k in _PAIR_ANCHOR_CANDIDATES:
                        lv = row.get(left_k)
                        rv = row.get(right_k)
                        if not _is_blank(lv) and not _is_blank(rv):
                            src_id, dst_id = str(lv).strip(), str(rv).strip()
                            break
                if src_id and dst_id:
                    edge_scope = (
                        "global"
                        if rel_label == "DEPLOYED_AT"
                        else f"edge:{src_id}->{dst_id}"
                    )
                    candidates.append(
                        make_candidate(
                            subject=src_id,
                            predicate=rel_label,
                            value=dst_id,
                            source=source,
                            observation_id=record.observation_id,
                            timestamp=eff_ts,
                            scope=edge_scope,
                        )
                    )
                    rel_props = val.get("properties")
                    if isinstance(rel_props, dict):
                        edge_subject = f"{src_id}-[{rel_label}]->{dst_id}"
                        for pk, pv in rel_props.items():
                            if _is_blank(pv) or pk in _TIME_FIELD_SET:
                                continue
                            _emit_flattened(
                                candidates,
                                subject=edge_subject,
                                predicate=str(pk),
                                raw_value=pv,
                                source=source,
                                observation_id=record.observation_id,
                                timestamp=eff_ts,
                            )

            # 2. Tabular Cypher projection rows (pair or single-entity)
            pair_src: Optional[str] = None
            pair_dst: Optional[str] = None
            pair_keys_used: Tuple[str, str] = ("", "")
            for left_k, right_k in _PAIR_ANCHOR_CANDIDATES:
                lv = row.get(left_k)
                rv = row.get(right_k)
                if not _is_blank(lv) and not _is_blank(rv):
                    pair_src = str(lv).strip()
                    pair_dst = str(rv).strip()
                    pair_keys_used = (left_k, right_k)
                    break

            if pair_src and pair_dst:
                rel_name = _first_non_blank(
                    row, ("hazard_type", "env_type", "rel_type", "type(r)")
                )
                if rel_name:
                    edge_scope = (
                        "global"
                        if rel_name == "DEPLOYED_AT"
                        else f"edge:{pair_src}->{pair_dst}"
                    )
                    candidates.append(
                        make_candidate(
                            subject=pair_src,
                            predicate=rel_name,
                            value=pair_dst,
                            source=source,
                            observation_id=record.observation_id,
                            timestamp=eff_ts,
                            scope=edge_scope,
                        )
                    )
                elif pair_keys_used in (("platform_id", "location_id"), ("p.id", "l.id")):
                    candidates.append(
                        make_candidate(
                            subject=pair_src,
                            predicate="DEPLOYED_AT",
                            value=pair_dst,
                            source=source,
                            observation_id=record.observation_id,
                            timestamp=eff_ts,
                            scope="global",
                        )
                    )

                pair_subject = (
                    f"{pair_src}-[{rel_name}]->{pair_dst}"
                    if rel_name
                    else f"{pair_src}<->{pair_dst}"
                )
                for col, val in row.items():
                    if _is_blank(val) or col in _TIME_FIELD_SET:
                        continue
                    if isinstance(val, dict) and val.get("type") in (
                        "node",
                        "relationship",
                        "path",
                    ):
                        continue
                    if col in pair_keys_used or col in (
                        "hazard_type",
                        "env_type",
                        "rel_type",
                        "type(r)",
                    ):
                        continue
                    _emit_flattened(
                        candidates,
                        subject=pair_subject,
                        predicate=str(col),
                        raw_value=val,
                        source=source,
                        observation_id=record.observation_id,
                        timestamp=eff_ts,
                    )
                continue

            if handled_structural:
                continue

            single_anchor = _first_non_blank(
                row,
                ("platform_id", "location_id", "l.id", "p.id", "id", "entity_id"),
            )
            if not single_anchor:
                continue

            for col, val in row.items():
                if _is_blank(val) or col in _TIME_FIELD_SET:
                    continue
                if isinstance(val, dict) and val.get("type") in (
                    "node",
                    "relationship",
                    "path",
                ):
                    continue
                if str(val).strip() == single_anchor and col in (
                    "platform_id",
                    "location_id",
                    "l.id",
                    "p.id",
                    "id",
                    "entity_id",
                ):
                    continue
                _emit_flattened(
                    candidates,
                    subject=single_anchor,
                    predicate=str(col),
                    raw_value=val,
                    source=source,
                    observation_id=record.observation_id,
                    timestamp=eff_ts,
                )

        return candidates


class ScenarioObservationAdapter(ObservationAdapter):
    """Deterministic adapter for scenario.observation_lookup outputs."""

    def can_handle(self, record: ObservationRecord) -> bool:
        return (record.tool_name or "").strip().lower() == "scenario.observation_lookup"

    def parse(self, record: ObservationRecord) -> List[Dict[str, Any]]:
        payload = _parse_json_payload(record.observation)
        if not isinstance(payload, dict):
            return []

        reports = payload.get("arrived_reports")
        if reports is None:
            reports = payload.get("已到达报告")
        if not isinstance(reports, list) or not reports:
            return []

        as_of = payload.get("as_of_s")
        if as_of is None:
            as_of = payload.get("判定时点秒")
        scope = f"scenario:as_of_{as_of}" if not _is_blank(as_of) else "global"
        default_track = payload.get("track_id") or payload.get("航迹编号")

        candidates: List[Dict[str, Any]] = []
        for report in reports:
            if not isinstance(report, dict) or not report:
                continue
            subject = _first_non_blank(report, ("track_id", "航迹编号")) or (
                str(default_track).strip() if not _is_blank(default_track) else ""
            )
            if not subject:
                continue

            report_ts = extract_data_timestamp(report, payload)
            report_source = (
                _first_non_blank(report, ("source_id", "来源编号"))
                or record.tool_name
                or "scenario.observation_lookup"
            )
            report_obs_id = _first_non_blank(report, ("observation_id", "观测编号"))

            quality_val = _first_non_blank(report, ("report_quality", "报告质量"))
            receipt_status_val = _first_non_blank(
                report,
                ("source_status_at_receipt", "接收时来源状态", "source_status", "来源状态"),
            )
            is_low_quality = (
                (quality_val is not None and quality_val.lower() in _INVALID_QUALITY_VALUES)
                or (
                    receipt_status_val is not None
                    and receipt_status_val.lower() in _UNAVAILABLE_SOURCE_VALUES
                )
            )
            claim_status = (
                EvidenceStatus.PENDING_VERIFY
                if is_low_quality
                else EvidenceStatus.VALID
            )

            if report_obs_id:
                candidates.append(
                    make_candidate(
                        subject=report_obs_id,
                        predicate="observes_track",
                        value=subject,
                        source=report_source,
                        observation_id=record.observation_id,
                        timestamp=report_ts,
                        scope=f"track:{subject}",
                        status=EvidenceStatus.VALID,
                    )
                )

            for col, val in report.items():
                if _is_blank(val) or col in _TIME_FIELD_SET:
                    continue
                norm_pred = ZH_TO_EN_PREDICATE.get(str(col).strip(), str(col).strip())
                if norm_pred in ("track_id", "observation_id"):
                    continue
                if norm_pred in _TRACK_CLAIM_PREDICATES:
                    _emit_flattened(
                        candidates,
                        subject=subject,
                        predicate=norm_pred,
                        raw_value=val,
                        source=report_source,
                        observation_id=record.observation_id,
                        timestamp=report_ts,
                        scope=scope,
                        status=claim_status,
                    )
                else:
                    meta_subject = report_obs_id or subject
                    meta_scope = (
                        scope if report_obs_id else f"{scope}:src:{report_source}"
                    )
                    _emit_flattened(
                        candidates,
                        subject=meta_subject,
                        predicate=norm_pred,
                        raw_value=val,
                        source=report_source,
                        observation_id=record.observation_id,
                        timestamp=report_ts,
                        scope=meta_scope,
                        status=EvidenceStatus.VALID,
                    )

        return candidates


class ScenarioSourceStatusAdapter(ObservationAdapter):
    """Deterministic adapter for scenario.source_status_lookup outputs."""

    def can_handle(self, record: ObservationRecord) -> bool:
        return (record.tool_name or "").strip().lower() == "scenario.source_status_lookup"

    def parse(self, record: ObservationRecord) -> List[Dict[str, Any]]:
        payload = _parse_json_payload(record.observation)
        if not isinstance(payload, dict):
            return []

        as_of = payload.get("as_of_s")
        if as_of is None:
            as_of = payload.get("判定时点秒")
        eff_ts = str(as_of).strip() if not _is_blank(as_of) else None
        scope = f"scenario:as_of_{eff_ts}" if eff_ts is not None else "global"

        items: List[Dict[str, Any]] = []
        for list_key in (
            "observation_sources",
            "观测来源",
            "infrastructure_sources",
            "基础设施数据源",
            "sources",
            "数据源列表",
        ):
            val = payload.get(list_key)
            if isinstance(val, list):
                items.extend(x for x in val if isinstance(x, dict))

        if not items:
            return []

        candidates: List[Dict[str, Any]] = []
        source = record.tool_name or "scenario.source_status_lookup"
        for item in items:
            subject = _first_non_blank(
                item, ("source_id", "来源编号", "source", "数据源")
            )
            if not subject:
                continue
            for col, val in item.items():
                if _is_blank(val) or col in _TIME_FIELD_SET:
                    continue
                norm_pred = ZH_TO_EN_PREDICATE.get(str(col).strip(), str(col).strip())
                if norm_pred in ("source_id", "source"):
                    continue
                _emit_flattened(
                    candidates,
                    subject=subject,
                    predicate=norm_pred,
                    raw_value=val,
                    source=source,
                    observation_id=record.observation_id,
                    timestamp=eff_ts,
                    scope=scope,
                )

        return candidates


class RulesLookupAdapter(ObservationAdapter):
    """Deterministic parser for rules.lookup bulleted rule text outputs."""

    def can_handle(self, record: ObservationRecord) -> bool:
        return (record.tool_name or "").strip().lower() == "rules.lookup"

    def parse(self, record: ObservationRecord) -> List[Dict[str, Any]]:
        if not isinstance(record.observation, str):
            return []
        text = record.observation.strip()
        if not text:
            return []

        candidates: List[Dict[str, Any]] = []
        source = record.tool_name or "rules.lookup"
        for line in text.splitlines():
            match = _RULE_LINE_RE.match(line)
            if match:
                rule_id = match.group(1).strip()
                rule_title = (match.group(2) or "").strip()
                rule_body = match.group(3).strip()
                if rule_title:
                    candidates.append(
                        make_candidate(
                            subject=rule_id,
                            predicate="rule_kind",
                            value=rule_title,
                            source=source,
                            observation_id=record.observation_id,
                            timestamp=None,
                        )
                    )
                candidates.append(
                    make_candidate(
                        subject=rule_id,
                        predicate="rule_text",
                        value=rule_body,
                        source=source,
                        observation_id=record.observation_id,
                        timestamp=None,
                    )
                )
                continue

            precision_match = _PRECISION_LINE_RE.match(line)
            if precision_match:
                candidates.append(
                    make_candidate(
                        subject="precision_policy",
                        predicate="ranking_formula",
                        value=precision_match.group(1).strip(),
                        source=source,
                        observation_id=record.observation_id,
                        timestamp=None,
                    )
                )

        return candidates


class UnstructuredAdapter(ObservationAdapter):
    """Fallback adapter that triggers ONLY when an LLM extractor is explicitly injected.

    Facts extracted by an injected extractor are marked ``pending_verify`` by
    default and still obey the strict data-timestamp iron rule.
    """

    def __init__(
        self,
        extractor: Optional[Callable[[ObservationRecord], List[Dict[str, Any]]]] = None,
    ) -> None:
        self.extractor = extractor

    def can_handle(self, record: ObservationRecord) -> bool:
        return True

    def parse(self, record: ObservationRecord) -> List[Dict[str, Any]]:
        if self.extractor is None:
            return []
        try:
            raw_items = self.extractor(record)
        except Exception:
            return []
        if not isinstance(raw_items, list):
            return []

        candidates: List[Dict[str, Any]] = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            subject = str(item.get("subject") or "").strip()
            predicate = str(item.get("predicate") or "").strip()
            value = item.get("value")
            if not subject or not predicate or _is_blank(value):
                continue

            raw_ts = item.get("timestamp")
            clean_ts = str(raw_ts).strip() if not _is_blank(raw_ts) else None
            candidates.append(
                make_candidate(
                    subject=subject,
                    predicate=predicate,
                    value=value,
                    source=str(item.get("source") or record.tool_name or "unstructured"),
                    observation_id=record.observation_id,
                    timestamp=clean_ts,
                    scope=str(item.get("scope") or "global"),
                    status=EvidenceStatus.PENDING_VERIFY,
                )
            )
        return candidates


def default_deterministic_adapters() -> List[ObservationAdapter]:
    """Return the default ordered list of deterministic adapters."""
    return [
        RelationalTableAdapter(),
        GraphQueryAdapter(),
        ScenarioObservationAdapter(),
        ScenarioSourceStatusAdapter(),
        RulesLookupAdapter(),
    ]


class AdapterRegistry:
    """Routes ObservationRecord through deterministic adapters first, then optional fallback."""

    def __init__(
        self,
        adapters: Optional[Sequence[ObservationAdapter]] = None,
        unstructured_extractor: Optional[
            Callable[[ObservationRecord], List[Dict[str, Any]]]
        ] = None,
    ) -> None:
        self.adapters: List[ObservationAdapter] = (
            list(adapters) if adapters is not None else default_deterministic_adapters()
        )
        self.unstructured_adapter = UnstructuredAdapter(extractor=unstructured_extractor)

    def parse(self, record: ObservationRecord) -> List[Dict[str, Any]]:
        for adapter in self.adapters:
            if adapter.can_handle(record):
                return adapter.parse(record)
        return self.unstructured_adapter.parse(record)
