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
from dataclasses import dataclass, field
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


_EMPTY_STR_VALUES = {"", "none", "null", "nan", "()", "结果为空", "无结果"}
_NOT_FOUND_STR_PREFIXES = ("未找到规则：", "未找到规则:", "未找到数据源：", "未找到数据源:")


def _is_error_text(text: str) -> bool:
    stripped = text.strip().lower()
    return stripped.startswith(("error:", "tool error", "traceback", "exception:"))


def _parse_json_payload_diagnostic(
    raw: Any,
) -> Tuple[Optional[Any], bool, Optional[str], Optional[str]]:
    """Parse JSON payload with explicit empty vs malformed format diagnostics.

    Returns ``(payload, is_empty, error_type, error_message)``.
    """
    if raw is None:
        return None, True, None, None
    if isinstance(raw, (dict, list)):
        if len(raw) == 0:
            return raw, True, None, None
        return raw, False, None, None
    if not isinstance(raw, str):
        return None, False, "TypeError", f"Unsupported raw output type: {type(raw).__name__}"

    stripped = raw.strip()
    if stripped.lower() in _EMPTY_STR_VALUES or stripped.startswith(_NOT_FOUND_STR_PREFIXES):
        return None, True, None, None
    if _is_error_text(stripped):
        return None, False, "ToolOutputError", stripped[:300]
    is_quoted_json = stripped.startswith('"') and stripped.endswith('"')
    if not (stripped.startswith(("{", "[")) or is_quoted_json):
        return (
            None,
            False,
            "InvalidFormatError",
            f"Expected JSON payload, got text starting with {stripped[:80]!r}",
        )
    try:
        parsed = json.loads(stripped)
    except Exception as exc:
        return None, False, type(exc).__name__, str(exc)

    # Defensive unwrap for accidental double-serialized JSON object/array strings
    if isinstance(parsed, str):
        inner = parsed.strip()
        if inner.lower() in _EMPTY_STR_VALUES or inner.startswith(_NOT_FOUND_STR_PREFIXES):
            return None, True, None, None
        if inner.startswith(("{", "[")):
            try:
                parsed = json.loads(inner)
            except Exception as exc:
                return None, False, type(exc).__name__, str(exc)
        else:
            return (
                None,
                False,
                "InvalidFormatError",
                f"Expected JSON object or array, got str starting with {inner[:80]!r}",
            )

    if not isinstance(parsed, (dict, list)):
        return (
            None,
            False,
            "InvalidFormatError",
            f"Expected JSON object or array, got {type(parsed).__name__}",
        )
    if len(parsed) == 0:
        return parsed, True, None, None
    return parsed, False, None, None


def _parse_json_payload(raw: Any) -> Optional[Any]:
    """Safely parse dict/list or JSON string; return None on non-JSON or error text."""
    payload, is_empty, err_type, _ = _parse_json_payload_diagnostic(raw)
    if is_empty or err_type is not None:
        return None
    return payload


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


@dataclass
class AdapterParseOutcome:
    """Diagnostic result from attempting to parse an ObservationRecord."""

    adapter_name: str
    candidates: List[Dict[str, Any]] = field(default_factory=list)
    parsed: bool = True
    is_empty: bool = False
    row_count: int = 0
    error_type: Optional[str] = None
    error_message: Optional[str] = None


def _extract_tabular_rows_diagnostic(
    raw: Any, adapter_name: str
) -> Tuple[Optional[List[Any]], Optional[str], Optional[AdapterParseOutcome]]:
    """Validate tabular envelope (dict with 'rows' list, or list of row dicts)."""
    payload, is_empty, err_type, err_msg = _parse_json_payload_diagnostic(raw)
    if is_empty:
        return None, None, AdapterParseOutcome(
            adapter_name=adapter_name, parsed=True, is_empty=True, row_count=0
        )
    if err_type is not None or payload is None:
        return None, None, AdapterParseOutcome(
            adapter_name=adapter_name,
            parsed=False,
            is_empty=False,
            error_type=err_type or "InvalidFormatError",
            error_message=err_msg or "Failed to parse JSON payload",
        )

    rows: Optional[List[Any]] = None
    payload_ts: Optional[str] = None
    if isinstance(payload, dict):
        raw_rows = payload.get("rows")
        if not isinstance(raw_rows, list):
            return None, None, AdapterParseOutcome(
                adapter_name=adapter_name,
                parsed=False,
                is_empty=False,
                error_type="InvalidEnvelopeError",
                error_message="Expected 'rows' list in query result JSON object",
            )
        rows = raw_rows
        payload_ts = extract_data_timestamp(payload)
    elif isinstance(payload, list):
        rows = payload
    else:
        return None, None, AdapterParseOutcome(
            adapter_name=adapter_name,
            parsed=False,
            is_empty=False,
            error_type="InvalidEnvelopeError",
            error_message=f"Unsupported payload type {type(payload).__name__}",
        )

    if len(rows) == 0:
        return None, None, AdapterParseOutcome(
            adapter_name=adapter_name, parsed=True, is_empty=True, row_count=0
        )

    return rows, payload_ts, None


class ObservationAdapter(ABC):
    """Abstract base class for converting ObservationRecord into candidate facts."""

    @abstractmethod
    def can_handle(self, record: ObservationRecord) -> bool:
        """Return True when this adapter handles the given ObservationRecord."""

    @abstractmethod
    def parse(self, record: ObservationRecord) -> List[Dict[str, Any]]:
        """Parse ObservationRecord into standardized candidate evidence dicts."""

    def parse_with_diagnostics(self, record: ObservationRecord) -> AdapterParseOutcome:
        """Parse ObservationRecord and return structured parse/empty/error diagnostics."""
        candidates = self.parse(record)
        return AdapterParseOutcome(
            adapter_name=type(self).__name__,
            candidates=candidates,
            parsed=True,
            is_empty=False,
        )


class RelationalTableAdapter(ObservationAdapter):
    """Deterministic adapter for Relational DB (MySQL) query outputs."""

    # Small-scale experiment switch: when True, single-entity anchored rows are
    # extracted as one record-level EvidenceItem (value = the whole row dict)
    # instead of one field-level EvidenceItem per column. Joined platform+equipment
    # rows keep the field-level shape for now.
    record_level: bool = False

    def can_handle(self, record: ObservationRecord) -> bool:
        name = (record.tool_name or "").strip().lower()
        return "relational db" in name or any(
            tok in name for tok in ("sql", "mysql", "rdb")
        )

    def parse(self, record: ObservationRecord) -> List[Dict[str, Any]]:
        return self.parse_with_diagnostics(record).candidates

    def parse_with_diagnostics(self, record: ObservationRecord) -> AdapterParseOutcome:
        adapter_name = type(self).__name__
        rows, payload_ts, early_outcome = _extract_tabular_rows_diagnostic(
            record.observation, adapter_name
        )
        if early_outcome is not None:
            return early_outcome
        assert rows is not None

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

            if self.record_level:
                record_fields = {
                    col: val
                    for col, val in row.items()
                    if not _is_blank(val)
                    and col not in _TIME_FIELD_SET
                    and not (row.get(col) == subject and col in _ENTITY_ID_KEYS)
                }
                if record_fields:
                    candidates.append(
                        make_candidate(
                            subject=subject,
                            predicate="record",
                            value=record_fields,
                            source=source,
                            observation_id=record.observation_id,
                            timestamp=eff_ts,
                        )
                    )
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

        return AdapterParseOutcome(
            adapter_name=adapter_name,
            candidates=candidates,
            parsed=True,
            is_empty=False,
            row_count=len(rows),
        )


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

    _ID_EXACT_COLUMNS = {
        "id",
        "entity_id",
        "node_id",
        "platform_id",
        "location_id",
        "loc_id",
        "equip_id",
        "src_id",
        "dst_id",
    }
    _NAME_EXACT_COLUMNS = {"name", "label", "title"}

    @classmethod
    def _is_id_column(cls, col: str) -> bool:
        if col in _TIME_FIELD_SET:
            return False
        lower = col.strip().lower()
        return (
            lower in cls._ID_EXACT_COLUMNS
            or lower.endswith("_id")
            or lower.endswith(".id")
        )

    @classmethod
    def _detect_id_anchors(cls, row: Dict[str, Any]) -> List[Tuple[str, str]]:
        anchors: List[Tuple[str, str]] = []
        for col, val in row.items():
            col_str = str(col).strip()
            if not cls._is_id_column(col_str):
                continue
            if _is_blank(val) or isinstance(val, (dict, list, bool)):
                continue
            anchors.append((col_str, str(val).strip()))
        return anchors

    @staticmethod
    def _anchor_prefix(col: str) -> str:
        lower = col.lower()
        if lower.endswith("_id") and len(col) > 3:
            return col[:-3] + "_"
        if lower.endswith(".id") and len(col) > 3:
            return col[:-3] + "."
        return ""

    @staticmethod
    def _is_structural_graph_val(val: Any) -> bool:
        return isinstance(val, dict) and val.get("type") in (
            "node",
            "relationship",
            "path",
        )

    @classmethod
    def _unique_name_subject(
        cls, non_blank_cols: List[Tuple[str, Any]]
    ) -> Optional[Tuple[str, str]]:
        if len(non_blank_cols) <= 1:
            return None
        name_candidates: List[Tuple[str, str]] = []
        for col, val in non_blank_cols:
            lower = col.lower()
            if (
                lower in cls._NAME_EXACT_COLUMNS
                or lower.endswith("_name")
                or lower.endswith(".name")
            ) and not isinstance(val, (dict, list, bool)):
                name_candidates.append((col, str(val).strip()))
        if len(name_candidates) == 1:
            return name_candidates[0]
        return None

    def parse(self, record: ObservationRecord) -> List[Dict[str, Any]]:
        return self.parse_with_diagnostics(record).candidates

    def parse_with_diagnostics(self, record: ObservationRecord) -> AdapterParseOutcome:
        adapter_name = type(self).__name__
        rows, payload_ts, early_outcome = _extract_tabular_rows_diagnostic(
            record.observation, adapter_name
        )
        if early_outcome is not None:
            return early_outcome
        assert rows is not None

        candidates: List[Dict[str, Any]] = []
        source = record.tool_name or "Graph DB"
        obs_tag = record.observation_id or "obs"

        # Precompute single/composite anchor occurrence counts across rows so
        # multi-row results for the same subject do not collide within one observation.
        anchor_row_counts: Dict[str, int] = {}
        for r in rows:
            if not isinstance(r, dict) or not r:
                continue
            r_anchors = self._detect_id_anchors(r)
            seen_vals: List[str] = []
            for _, aval in r_anchors:
                if aval not in seen_vals:
                    seen_vals.append(aval)
            for aval in seen_vals:
                anchor_row_counts[aval] = anchor_row_counts.get(aval, 0) + 1
            if len(seen_vals) >= 2:
                comp = "<->".join(seen_vals)
                anchor_row_counts[comp] = anchor_row_counts.get(comp, 0) + 1

        for row_idx, row in enumerate(rows):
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

            # 2. Tabular Cypher projection rows (pair anchor candidates)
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
                    if self._is_structural_graph_val(val):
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

            # 3. General domain-agnostic tabular row extraction (single/multi/zero ID anchors)
            id_anchors = self._detect_id_anchors(row)

            # 3a. Single ID anchor in row
            if len(id_anchors) == 1:
                anchor_col, anchor_val = id_anchors[0]
                row_scope = (
                    f"{obs_tag}:row_{row_idx + 1}"
                    if anchor_row_counts.get(anchor_val, 0) > 1
                    else "global"
                )
                before_cnt = len(candidates)
                for col, val in row.items():
                    col_str = str(col).strip()
                    if _is_blank(val) or col_str in _TIME_FIELD_SET:
                        continue
                    if self._is_structural_graph_val(val):
                        continue
                    if col_str == anchor_col:
                        continue
                    _emit_flattened(
                        candidates,
                        subject=anchor_val,
                        predicate=col_str,
                        raw_value=val,
                        source=source,
                        observation_id=record.observation_id,
                        timestamp=eff_ts,
                        scope=row_scope,
                    )
                # Anchor-only / single-column fallback (e.g. {"l.id": "LOC-B32"} or all others null)
                if len(candidates) == before_cnt:
                    candidates.append(
                        make_candidate(
                            subject=anchor_val,
                            predicate=anchor_col,
                            value=anchor_val,
                            source=source,
                            observation_id=record.observation_id,
                            timestamp=eff_ts,
                            scope=row_scope,
                        )
                    )
                continue

            # 3b. Multiple ID anchors in row (aliased multi-entity / multi-hop projections)
            if len(id_anchors) >= 2:
                anchor_cols_set = {acol for acol, _ in id_anchors}
                anchor_prefixes = [
                    (acol, aval, self._anchor_prefix(acol))
                    for acol, aval in id_anchors
                ]
                matched_counts = {acol: 0 for acol, _ in id_anchors}

                unique_vals: List[str] = []
                for _, aval in id_anchors:
                    if aval not in unique_vals:
                        unique_vals.append(aval)
                composite_subj = "<->".join(unique_vals)
                comp_scope = (
                    f"{obs_tag}:row_{row_idx + 1}"
                    if anchor_row_counts.get(composite_subj, 0) > 1
                    else "global"
                )

                unmatched_cols: List[Tuple[str, Any]] = []
                for col, val in row.items():
                    col_str = str(col).strip()
                    if (
                        _is_blank(val)
                        or col_str in _TIME_FIELD_SET
                        or col_str in anchor_cols_set
                        or self._is_structural_graph_val(val)
                    ):
                        continue

                    col_lower = col_str.lower()
                    best_len = 0
                    matches: List[Tuple[str, str, str]] = []
                    for acol, aval, pref in anchor_prefixes:
                        if not pref:
                            continue
                        if col_lower.startswith(pref.lower()):
                            if len(pref) > best_len:
                                best_len = len(pref)
                                matches = [(acol, aval, pref)]
                            elif len(pref) == best_len:
                                matches.append((acol, aval, pref))

                    if len(matches) == 1:
                        m_col, m_val, m_pref = matches[0]
                        matched_counts[m_col] += 1
                        sub_pred = col_str[len(m_pref):].strip() or col_str
                        target_scope = (
                            f"{obs_tag}:row_{row_idx + 1}"
                            if anchor_row_counts.get(m_val, 0) > 1
                            else "global"
                        )
                        _emit_flattened(
                            candidates,
                            subject=m_val,
                            predicate=sub_pred,
                            raw_value=val,
                            source=source,
                            observation_id=record.observation_id,
                            timestamp=eff_ts,
                            scope=target_scope,
                        )
                    else:
                        unmatched_cols.append((col_str, val))

                if len(id_anchors) > 2 or any(cnt == 0 for cnt in matched_counts.values()):
                    for acol, aval in id_anchors:
                        candidates.append(
                            make_candidate(
                                subject=composite_subj,
                                predicate=acol,
                                value=aval,
                                source=source,
                                observation_id=record.observation_id,
                                timestamp=eff_ts,
                                scope=comp_scope,
                            )
                        )

                for col_str, val in unmatched_cols:
                    _emit_flattened(
                        candidates,
                        subject=composite_subj,
                        predicate=col_str,
                        raw_value=val,
                        source=source,
                        observation_id=record.observation_id,
                        timestamp=eff_ts,
                        scope=comp_scope,
                    )
                continue

            # 3c. No ID anchor in row (name-anchored or aggregate/scalar projections)
            non_blank_cols: List[Tuple[str, Any]] = [
                (str(col).strip(), val)
                for col, val in row.items()
                if not _is_blank(val)
                and str(col).strip() not in _TIME_FIELD_SET
                and not self._is_structural_graph_val(val)
                and not (isinstance(val, list) and len(val) == 0)
            ]
            if not non_blank_cols:
                continue

            name_subj = self._unique_name_subject(non_blank_cols)
            if name_subj is not None:
                name_col, subject_val = name_subj
                emit_cols = [(c, v) for c, v in non_blank_cols if c != name_col]
            else:
                subject_val = f"{obs_tag}:row_{row_idx + 1}"
                emit_cols = non_blank_cols

            for col_str, val in emit_cols:
                _emit_flattened(
                    candidates,
                    subject=subject_val,
                    predicate=col_str,
                    raw_value=val,
                    source=source,
                    observation_id=record.observation_id,
                    timestamp=eff_ts,
                )

        return AdapterParseOutcome(
            adapter_name=adapter_name,
            candidates=candidates,
            parsed=True,
            is_empty=False,
            row_count=len(rows),
        )


class ScenarioObservationAdapter(ObservationAdapter):
    """Deterministic adapter for scenario.observation_lookup outputs."""

    def can_handle(self, record: ObservationRecord) -> bool:
        return (record.tool_name or "").strip().lower() == "scenario.observation_lookup"

    def parse(self, record: ObservationRecord) -> List[Dict[str, Any]]:
        return self.parse_with_diagnostics(record).candidates

    def parse_with_diagnostics(self, record: ObservationRecord) -> AdapterParseOutcome:
        adapter_name = type(self).__name__
        payload, is_empty, err_type, err_msg = _parse_json_payload_diagnostic(
            record.observation
        )
        if is_empty:
            return AdapterParseOutcome(
                adapter_name=adapter_name, parsed=True, is_empty=True, row_count=0
            )
        if err_type is not None or not isinstance(payload, dict):
            return AdapterParseOutcome(
                adapter_name=adapter_name,
                parsed=False,
                is_empty=False,
                error_type=err_type or "InvalidEnvelopeError",
                error_message=err_msg or "Expected JSON object for scenario observation",
            )

        reports = payload.get("arrived_reports")
        if reports is None:
            reports = payload.get("已到达报告")
        if not isinstance(reports, list):
            return AdapterParseOutcome(
                adapter_name=adapter_name,
                parsed=False,
                is_empty=False,
                error_type="InvalidEnvelopeError",
                error_message="Missing 'arrived_reports' list in scenario observation",
            )
        if not reports:
            return AdapterParseOutcome(
                adapter_name=adapter_name, parsed=True, is_empty=True, row_count=0
            )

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

        return AdapterParseOutcome(
            adapter_name=adapter_name,
            candidates=candidates,
            parsed=True,
            is_empty=False,
            row_count=len(reports),
        )


class ScenarioSourceStatusAdapter(ObservationAdapter):
    """Deterministic adapter for scenario.source_status_lookup outputs."""

    def can_handle(self, record: ObservationRecord) -> bool:
        return (record.tool_name or "").strip().lower() == "scenario.source_status_lookup"

    def parse(self, record: ObservationRecord) -> List[Dict[str, Any]]:
        return self.parse_with_diagnostics(record).candidates

    def parse_with_diagnostics(self, record: ObservationRecord) -> AdapterParseOutcome:
        adapter_name = type(self).__name__
        payload, is_empty, err_type, err_msg = _parse_json_payload_diagnostic(
            record.observation
        )
        if is_empty:
            return AdapterParseOutcome(
                adapter_name=adapter_name, parsed=True, is_empty=True, row_count=0
            )
        if err_type is not None or not isinstance(payload, dict):
            return AdapterParseOutcome(
                adapter_name=adapter_name,
                parsed=False,
                is_empty=False,
                error_type=err_type or "InvalidEnvelopeError",
                error_message=err_msg or "Expected JSON object for source status",
            )

        as_of = payload.get("as_of_s")
        if as_of is None:
            as_of = payload.get("判定时点秒")
        eff_ts = str(as_of).strip() if not _is_blank(as_of) else None
        scope = f"scenario:as_of_{eff_ts}" if eff_ts is not None else "global"

        items: List[Dict[str, Any]] = []
        found_list_key = False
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
                found_list_key = True
                items.extend(x for x in val if isinstance(x, dict))

        if not found_list_key:
            return AdapterParseOutcome(
                adapter_name=adapter_name,
                parsed=False,
                is_empty=False,
                error_type="InvalidEnvelopeError",
                error_message="Missing source list keys in source_status payload",
            )
        if not items:
            return AdapterParseOutcome(
                adapter_name=adapter_name, parsed=True, is_empty=True, row_count=0
            )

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

        return AdapterParseOutcome(
            adapter_name=adapter_name,
            candidates=candidates,
            parsed=True,
            is_empty=False,
            row_count=len(items),
        )


class RulesLookupAdapter(ObservationAdapter):
    """Deterministic parser for rules.lookup bulleted rule text outputs."""

    def can_handle(self, record: ObservationRecord) -> bool:
        return (record.tool_name or "").strip().lower() == "rules.lookup"

    def parse(self, record: ObservationRecord) -> List[Dict[str, Any]]:
        return self.parse_with_diagnostics(record).candidates

    def parse_with_diagnostics(self, record: ObservationRecord) -> AdapterParseOutcome:
        adapter_name = type(self).__name__
        if record.observation is None:
            return AdapterParseOutcome(
                adapter_name=adapter_name, parsed=True, is_empty=True, row_count=0
            )
        if not isinstance(record.observation, str):
            return AdapterParseOutcome(
                adapter_name=adapter_name,
                parsed=False,
                is_empty=False,
                error_type="TypeError",
                error_message=f"Expected str for rules.lookup, got {type(record.observation).__name__}",
            )
        text = record.observation.strip()
        if text.lower() in _EMPTY_STR_VALUES or text.startswith(("未找到规则：", "未找到规则:")):
            return AdapterParseOutcome(
                adapter_name=adapter_name, parsed=True, is_empty=True, row_count=0
            )
        if _is_error_text(text):
            return AdapterParseOutcome(
                adapter_name=adapter_name,
                parsed=False,
                is_empty=False,
                error_type="ToolOutputError",
                error_message=text[:300],
            )

        candidates: List[Dict[str, Any]] = []
        source = record.tool_name or "rules.lookup"
        lines = [line for line in text.splitlines() if line.strip()]
        for line in lines:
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

        return AdapterParseOutcome(
            adapter_name=adapter_name,
            candidates=candidates,
            parsed=True,
            is_empty=False,
            row_count=len(lines),
        )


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
        return self.parse_with_diagnostics(record).candidates

    def parse_with_diagnostics(self, record: ObservationRecord) -> AdapterParseOutcome:
        adapter_name = type(self).__name__
        raw = record.observation
        if raw is None:
            return AdapterParseOutcome(
                adapter_name=adapter_name, parsed=True, is_empty=True, row_count=0
            )
        if isinstance(raw, str):
            stripped = raw.strip()
            if stripped.lower() in _EMPTY_STR_VALUES:
                return AdapterParseOutcome(
                    adapter_name=adapter_name, parsed=True, is_empty=True, row_count=0
                )
            if _is_error_text(stripped):
                return AdapterParseOutcome(
                    adapter_name=adapter_name,
                    parsed=False,
                    is_empty=False,
                    error_type="ToolOutputError",
                    error_message=stripped[:300],
                )
        elif isinstance(raw, (list, dict)) and len(raw) == 0:
            return AdapterParseOutcome(
                adapter_name=adapter_name, parsed=True, is_empty=True, row_count=0
            )

        if self.extractor is None:
            return AdapterParseOutcome(
                adapter_name=adapter_name,
                parsed=False,
                is_empty=False,
                error_type="NoExtractorError",
                error_message="No deterministic adapter matched and no unstructured extractor is configured",
            )
        try:
            raw_items = self.extractor(record)
        except Exception as exc:
            return AdapterParseOutcome(
                adapter_name=adapter_name,
                parsed=False,
                is_empty=False,
                error_type=type(exc).__name__,
                error_message=str(exc),
            )
        if not isinstance(raw_items, list):
            return AdapterParseOutcome(
                adapter_name=adapter_name,
                parsed=False,
                is_empty=False,
                error_type="InvalidExtractorOutputError",
                error_message=f"Expected list from extractor, got {type(raw_items).__name__}",
            )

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
        return AdapterParseOutcome(
            adapter_name=adapter_name,
            candidates=candidates,
            parsed=True,
            is_empty=False,
            row_count=len(raw_items),
        )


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

    def select_adapter(self, record: ObservationRecord) -> ObservationAdapter:
        """Select the first matching adapter for the given ObservationRecord."""
        for adapter in self.adapters:
            if adapter.can_handle(record):
                return adapter
        return self.unstructured_adapter

    def parse_with_diagnostics(self, record: ObservationRecord) -> AdapterParseOutcome:
        """Route ObservationRecord to selected adapter and return structured diagnostics."""
        adapter = self.select_adapter(record)
        outcome = adapter.parse_with_diagnostics(record)
        if not outcome.adapter_name:
            outcome.adapter_name = type(adapter).__name__
        return outcome

    def parse(self, record: ObservationRecord) -> List[Dict[str, Any]]:
        return self.parse_with_diagnostics(record).candidates
