"""MPlanRAG 场景工具（V2.4 / V3.0）。

只暴露公开场景数据：原始观测、数据源可用状态、规则文本。所有读取都受
可见文件白名单与 as_of_s 截断约束，不会读取 gold_hidden / ground_truth_hidden 等隐藏文件。
"""

from __future__ import annotations

import contextvars
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from .common import (
    RULES_LOOKUP_TOOL,
    SCENARIO_DEPLOYMENT_STATE_TOOL,
    SCENARIO_LOADOUT_STATE_TOOL,
    SCENARIO_OBSERVATION_TOOL,
    SCENARIO_SOURCE_STATUS_TOOL,
)

try:
    from zh_terms import translate_obj, translate_text
except ImportError:  # pragma: no cover
    from ..zh_terms import translate_obj, translate_text

if TYPE_CHECKING:  # pragma: no cover
    from langchain.agents import Tool

DEFAULT_DATASET_ROOT = (
    Path(__file__).resolve().parents[2] / "MPlanRAG_Decision_Dataset_V2.4" / "dataset"
)
VISIBLE_SCENARIO_FILES = {"scenario_public.json", "runtime_state.json"}
RAW_REPORT_FIELDS = (
    "observation_id",
    "wave_id",
    "event_id",
    "round_no",
    "reported_at_s",
    "reported_zone_name",
    "source_status",
    "track_id",
    "source_id",
    "source_name",
    "independence_group",
    "observed_at_s",
    "received_at_s",
    "reported_equipment_id",
    "reported_threat_class",
    "reported_zone_id",
    "reported_state",
    "confidence_band",
    "report_quality",
    "source_status_at_receipt",
    "report_text",
)
INFRA_SOURCES = ("mysql", "neo4j", "rules")


@dataclass(frozen=True)
class ScenarioContext:
    scenario_id: str
    as_of_s: int
    level: str
    dataset_root: Path
    track_id: str = ""


_CURRENT: contextvars.ContextVar[Optional[ScenarioContext]] = contextvars.ContextVar(
    "mplanrag_scenario_context", default=None
)


def set_scenario_context(
    scenario_id: str,
    as_of_s: int,
    level: str,
    dataset_root: Optional[Path] = None,
    track_id: str = "",
) -> contextvars.Token:
    context = ScenarioContext(
        scenario_id=str(scenario_id),
        as_of_s=int(as_of_s or 0),
        level=str(level or "").upper(),
        dataset_root=Path(dataset_root) if dataset_root else DEFAULT_DATASET_ROOT,
        track_id=str(track_id or ""),
    )
    return _CURRENT.set(context)


def reset_scenario_context(token: Optional[contextvars.Token]) -> None:
    if token is not None:
        _CURRENT.reset(token)


def should_use_scenario_tools(dataset_record: Dict[str, Any], scenario: str) -> bool:
    """L3/L4 才需要场景观测/事件/规则工具。"""
    if not dataset_record.get("scenario_id"):
        return False
    level = str(dataset_record.get("level") or scenario).strip().upper()
    return level in {"L3", "L4"}


def _context() -> Optional[ScenarioContext]:
    return _CURRENT.get()


def _visible_file(context: ScenarioContext, filename: str) -> Path:
    if filename not in VISIBLE_SCENARIO_FILES:
        raise PermissionError(f"{filename} 不是可公开读取的场景文件")
    path = context.dataset_root / "scenarios" / context.scenario_id / filename
    if not path.is_file():
        raise FileNotFoundError(f"场景文件不存在：{path}")
    return path


def _read_json(context: ScenarioContext, filename: str) -> Dict[str, Any]:
    with _visible_file(context, filename).open("r", encoding="utf-8") as file:
        return json.load(file)


def _parse_query(query: str) -> Dict[str, Any]:
    """解析 'track_id=...; as_of_s=3550' 形式的工具输入。"""
    params: Dict[str, Any] = {}
    bare: List[str] = []
    for token in re.split(r"[,，、;\s]+", (query or "").strip()):
        if not token:
            continue
        if "=" in token:
            key, value = token.split("=", 1)
            params[key.strip().lower()] = value.strip()
        elif token.isdigit():
            params.setdefault("as_of_s", token)
        else:
            bare.append(token)
    params["_bare"] = bare
    return params


def _as_of(context: ScenarioContext, params: Dict[str, Any]) -> int:
    raw = params.get("as_of_s")
    if raw is None:
        return context.as_of_s
    try:
        return min(int(raw), context.as_of_s)
    except (TypeError, ValueError):
        return context.as_of_s


def scenario_observation_lookup(query: str = "") -> str:
    """查询指定航迹截至 as_of_s 已接收的原始观测报告（不做证据状态判定）。"""
    context = _context()
    if context is None:
        return "当前题目未绑定演训场景，无法查询观测。"
    params = _parse_query(query)
    cutoff = _as_of(context, params)
    track_id = str(
        params.get("track_id")
        or (params["_bare"][0] if params["_bare"] else "")
        or context.track_id
        or ""
    )
    runtime = _read_json(context, "runtime_state.json")
    rows = [
        row for row in runtime.get("observations", [])
        if int(row.get("received_at_s", 0)) <= cutoff
        and (not track_id or row.get("track_id") == track_id)
    ]
    rows.sort(key=lambda row: (int(row.get("received_at_s", 0)), row.get("observation_id", "")))
    arrived = [
        {field: row.get(field) for field in RAW_REPORT_FIELDS if field in row}
        for row in rows
    ]
    payload = {
        "track_id": track_id,
        "as_of_s": cutoff,
        "arrived_report_count": len(arrived),
        "arrived_reports": arrived,
        "note": "仅返回 received_at_s <= as_of_s 的原始观测，不代为判定证据状态或冲突。",
    }
    return json.dumps(translate_obj(payload), ensure_ascii=False, indent=2)


def _active_intervals(
    intervals: List[Dict[str, Any]], key: str, value: str, as_of: int
) -> List[Dict[str, Any]]:
    return [
        item for item in intervals
        if item.get(key) == value
        and int(item.get("from_s", 0)) <= as_of < int(item.get("until_s", 10**18))
    ]


def scenario_source_status_lookup(query: str = "") -> str:
    """查询虚拟观测来源或知识库数据源在 as_of_s 的可用状态。"""
    context = _context()
    if context is None:
        return "当前题目未绑定演训场景，无法查询数据源状态。"
    params = _parse_query(query)
    cutoff = _as_of(context, params)
    wanted_parts: List[str] = []
    if params.get("source_id"):
        wanted_parts.append(str(params["source_id"]))
    if params.get("_bare"):
        wanted_parts.extend(str(tok) for tok in params["_bare"])
    wanted_raw = " ".join(wanted_parts).strip()
    wanted_tokens = [
        tok.strip()
        for tok in re.split(r"[,，\s]+", wanted_raw)
        if tok.strip()
    ]

    runtime = _read_json(context, "runtime_state.json")
    registry = {
        str(item.get("source_id")): item
        for item in runtime.get("observation_sources", [])
    }
    obs_intervals = runtime.get("observation_source_availability", [])
    infra_intervals = runtime.get("source_availability", [])

    observation_sources = []
    for source_id, meta in registry.items():
        active = _active_intervals(obs_intervals, "source_id", source_id, cutoff)
        observation_sources.append(
            {
                "source_id": source_id,
                "source_name": meta.get("source_name", ""),
                "independence_group": meta.get("independence_group", ""),
                "source_type": meta.get("source_type", ""),
                "status": "不可用" if active else "可用",
                "active_intervals": active,
            }
        )

    infrastructure = []
    for source in INFRA_SOURCES:
        active = _active_intervals(infra_intervals, "source", source, cutoff)
        infrastructure.append(
            {
                "source": source,
                "status": "不可用" if active else "可用",
                "active_intervals": active,
            }
        )

    if wanted_tokens:
        by_id = {item["source_id"].lower(): item for item in observation_sources}
        by_id.update({item["source"].lower(): item for item in infrastructure})
        matched: List[Dict[str, Any]] = []
        seen_keys: set[str] = set()
        for tok in wanted_tokens:
            key = tok.lower()
            if key in by_id and key not in seen_keys:
                matched.append(by_id[key])
                seen_keys.add(key)
        if not matched:
            return f"未找到数据源：{wanted_raw}（可选 S-A/B/C 或 mysql/neo4j/rules）"
        payload: Dict[str, Any] = {"as_of_s": cutoff, "sources": matched}
    else:
        payload = {
            "as_of_s": cutoff,
            "observation_sources": observation_sources,
            "infrastructure_sources": infrastructure,
            "note": "数据源在故障窗口内不可用；D_SOURCE 要求不可用时只能回答证据不足。",
        }
    return json.dumps(translate_obj(payload), ensure_ascii=False, indent=2)


def rules_lookup(query: str = "") -> str:
    """按规则编号查询规则文本；不传编号时返回当前 level 的全部规则。"""
    context = _context()
    if context is None:
        return "当前题目未绑定演训场景，无法查询规则。"
    wanted = {
        token for token in re.split(r"[,，、\s]+", (query or "").strip())
        if token
    }

    if context.level == "L4":
        path = context.dataset_root / "agent_visible" / "l4_rules.json"
        with path.open("r", encoding="utf-8") as file:
            doc = json.load(file)
        rules = [
            rule for rule in doc.get("rules", [])
            if not wanted
            or str(rule.get("rule_id")) in wanted
            or str(rule.get("rule_kind", "")).startswith("硬性")
        ]
        lines = [f"拦截判定规则集：{doc.get('rule_set_id', '')}"]
        lines.extend(
            f"- {rule.get('rule_id')}：{translate_text(rule.get('rule_text', ''))}"
            for rule in rules
        )
        precision = doc.get("precision") or {}
        if precision:
            lines.append(
                "排序字段定义："
                f"射程适配分（range_fit）={translate_text(precision.get('range_fit_formula', ''))}；"
                f"速度适配分（speed_fit）={translate_text(precision.get('speed_fit_formula', ''))}；"
                f"四舍五入 {precision.get('decimal_places', 6)} 位。"
                "射程适配分越接近 1 越优（武器射程越贴合交战距离），不是射程越大越优。"
            )
        return "\n".join(lines)

    catalog_path = context.dataset_root / "agent_visible" / "rule_catalog.json"
    with catalog_path.open("r", encoding="utf-8") as file:
        catalog = json.load(file)
    runtime_rules = [
        (
            str(item.get("rule_id", "")),
            str(item.get("title", "")),
            str(item.get("content", "")),
        )
        for item in catalog.get("runtime_rules", [])
    ]
    observation_rules: List = []
    l3_rules: List = []
    l3_precision: Dict[str, Any] = {}
    if context.level == "L3":
        obs_path = context.dataset_root / "agent_visible" / "observation_rules.json"
        with obs_path.open("r", encoding="utf-8") as file:
            obs_doc = json.load(file)
        observation_rules = [
            (str(item.get("id", "")), "", str(item.get("content", "")))
            for item in obs_doc.get("rules", [])
        ]
        l3_path = context.dataset_root / "agent_visible" / "l3_rules.json"
        if l3_path.is_file():
            with l3_path.open("r", encoding="utf-8") as file:
                l3_doc = json.load(file)
            l3_rules = [
                (
                    str(item.get("rule_id", "")),
                    str(item.get("rule_kind", "")),
                    str(item.get("rule_text", "")),
                )
                for item in l3_doc.get("rules", [])
                if not wanted
                or str(item.get("rule_id")) in wanted
                or str(item.get("rule_kind", "")).startswith("硬性")
            ]
            l3_precision = l3_doc.get("precision") or {}

    selected = [
        (rule_id, title, desc)
        for rule_id, title, desc in runtime_rules + observation_rules + l3_rules
        if not wanted or rule_id in wanted or title.startswith("硬性")
    ]
    if not selected:
        return f"未找到规则：{query}"
    lines = [f"规则集：{catalog.get('rule_set_id', '')}"]
    for rule_id, title, desc in selected:
        head = f"- {rule_id}（{title}）" if title else f"- {rule_id}"
        lines.append(f"{head}：{translate_text(desc)}")
    if l3_precision.get("range_fit_formula"):
        lines.append(
            "排序字段定义："
            f"射程适配分（range_fit）={translate_text(l3_precision.get('range_fit_formula', ''))}；"
            f"速度适配分（speed_fit）={translate_text(l3_precision.get('speed_fit_formula', ''))}；"
            f"四舍五入 {l3_precision.get('decimal_places', 6)} 位。"
        )
    return "\n".join(lines)


STATE_BASELINE_NOTE = (
    "静态台账中的部署/挂载记录即 T0 基线；仅 visible_at_s <= as_of_s 的动态变更会叠加到基线上。"
    "applied_overlay_ids 为空表示该时点相较 T0 未发生变更，这是“无变更”的正向证据，不是数据缺口。"
)


def _load_kb(context: ScenarioContext) -> Optional[Dict[str, Any]]:
    path = context.dataset_root / "kb_snapshot.json"
    if not path.is_file():
        return None
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def _platform_id_param(params: Dict[str, Any]) -> str:
    pid = str(params.get("platform_id") or params.get("platform") or "").strip()
    if not pid and params["_bare"]:
        pid = str(params["_bare"][0]).strip()
    return pid


def _sorted_overlays(runtime: Dict[str, Any]) -> List[Dict[str, Any]]:
    return sorted(
        runtime.get("overlays", []),
        key=lambda item: (int(item.get("visible_at_s", 0)), int(item.get("change_seq", 0))),
    )


def _location_payload(kb: Dict[str, Any], location_id: Optional[str]) -> Dict[str, Any]:
    for loc in kb.get("locations", []):
        if loc.get("location_id") == location_id:
            return {
                "location_id": location_id,
                "location_name": loc.get("location_name"),
                "location_type": loc.get("location_type"),
                "latitude": loc.get("latitude"),
                "longitude": loc.get("longitude"),
            }
    return {"location_id": location_id}


def _base_loadout_map(kb: Dict[str, Any], platform_id: str) -> Dict[str, int]:
    return {
        str(item.get("equipment_id")): int(item.get("quantity", 0))
        for item in kb.get("loadouts", [])
        if item.get("platform_id") == platform_id
    }


def _loadout_rows(kb: Dict[str, Any], qty_map: Dict[str, int]) -> List[Dict[str, Any]]:
    equipment = {e["equipment_id"]: e for e in kb.get("equipment", [])}
    rows: List[Dict[str, Any]] = []
    for equip_id, qty in sorted(qty_map.items()):
        if qty <= 0:
            continue
        equip = equipment.get(equip_id) or {}
        rows.append(
            {
                "equip_id": equip_id,
                "equip_name": equip.get("equipment_name"),
                "category": equip.get("equipment_category"),
                "quantity": qty,
                "max_range_km": equip.get("max_range_km"),
                "speed_mach": equip.get("speed_mach"),
                "interceptor_class": equip.get("interceptor_class"),
            }
        )
    return rows


def deployment_state_lookup(query: str = "") -> str:
    """查询平台在指定时点的部署点位（T0 静态基线叠加已生效的移防变更）。"""
    context = _context()
    if context is None:
        return "当前题目未绑定演训场景，无法查询部署状态。"
    params = _parse_query(query)
    platform_id = _platform_id_param(params)
    if not platform_id:
        return "请提供 platform_id，例如 'platform_id=RP76; as_of_s=3600'。"
    kb = _load_kb(context)
    if kb is None:
        return "未找到知识库快照 kb_snapshot.json，无法查询部署状态。"

    cutoff = _as_of(context, params)
    platform = next(
        (item for item in kb.get("platforms", []) if item.get("platform_id") == platform_id),
        None,
    )
    if platform is None:
        return f"未找到平台：{platform_id}"

    base_location_id = next(
        (
            item.get("location_id")
            for item in kb.get("deployments", [])
            if item.get("platform_id") == platform_id
        ),
        None,
    )
    current_location_id = base_location_id
    applied: List[str] = []
    for overlay in _sorted_overlays(_read_json(context, "runtime_state.json")):
        if overlay.get("kind") != "deployment" or overlay.get("target_id") != platform_id:
            continue
        if int(overlay.get("visible_at_s", 0)) > cutoff:
            continue
        current_location_id = (overlay.get("changes") or {}).get(
            "location_id", current_location_id
        )
        applied.append(str(overlay.get("overlay_id")))

    payload = {
        "platform_id": platform_id,
        "platform_name": platform.get("platform_name"),
        "faction": platform.get("faction"),
        "platform_type": platform.get("platform_type"),
        "as_of_s": cutoff,
        "base_location": _location_payload(kb, base_location_id),
        "current_location": _location_payload(kb, current_location_id),
        "applied_overlay_ids": applied,
        "deployment_changed_since_t0": current_location_id != base_location_id,
        "note": STATE_BASELINE_NOTE,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def loadout_state_lookup(query: str = "") -> str:
    """查询平台在指定时点的挂载清单（T0 静态基线叠加已生效的耗弹/增补变更）。"""
    context = _context()
    if context is None:
        return "当前题目未绑定演训场景，无法查询挂载状态。"
    params = _parse_query(query)
    platform_id = _platform_id_param(params)
    if not platform_id:
        return "请提供 platform_id，例如 'platform_id=RP76; as_of_s=3600'。"
    kb = _load_kb(context)
    if kb is None:
        return "未找到知识库快照 kb_snapshot.json，无法查询挂载状态。"

    cutoff = _as_of(context, params)
    base_map = _base_loadout_map(kb, platform_id)
    if not base_map:
        return f"平台 {platform_id} 无挂载记录。"
    current_map = dict(base_map)
    applied: List[str] = []
    for overlay in _sorted_overlays(_read_json(context, "runtime_state.json")):
        if overlay.get("kind") != "loadout" or overlay.get("target_id") != platform_id:
            continue
        if int(overlay.get("visible_at_s", 0)) > cutoff:
            continue
        changes = overlay.get("changes") or {}
        for item in (changes.get("replace") or []) + (changes.get("add") or []):
            equip_id = item.get("equip_id") or item.get("equipment_id")
            if equip_id:
                current_map[str(equip_id)] = int(item.get("quantity", 0))
        applied.append(str(overlay.get("overlay_id")))

    removed = sorted(
        equip_id for equip_id, qty in base_map.items()
        if qty > 0 and current_map.get(equip_id, 0) <= 0
    )
    added = sorted(
        equip_id for equip_id, qty in current_map.items()
        if qty > 0 and base_map.get(equip_id, 0) <= 0
    )
    quantity_changes = [
        {
            "equip_id": equip_id,
            "base_quantity": base_map[equip_id],
            "current_quantity": current_map[equip_id],
        }
        for equip_id in sorted(base_map)
        if base_map[equip_id] > 0
        and current_map.get(equip_id, 0) > 0
        and current_map[equip_id] != base_map[equip_id]
    ]

    platform = next(
        (item for item in kb.get("platforms", []) if item.get("platform_id") == platform_id),
        None,
    )
    payload = {
        "platform_id": platform_id,
        "platform_name": (platform or {}).get("platform_name"),
        "as_of_s": cutoff,
        "base_loadout": _loadout_rows(kb, base_map),
        "current_loadout": _loadout_rows(kb, current_map),
        "applied_overlay_ids": applied,
        "removed_equipment_ids": removed,
        "added_equipment_ids": added,
        "quantity_changes": quantity_changes,
        "any_change_since_t0": bool(removed or added or quantity_changes),
        "note": STATE_BASELINE_NOTE,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def build_state_tools() -> List["Tool"]:
    """构造时点状态工具：读取 T0 静态台账并叠加 as_of_s 之前生效的场景变更。"""
    from langchain.agents import Tool

    return [
        Tool(
            name=SCENARIO_DEPLOYMENT_STATE_TOOL,
            func=deployment_state_lookup,
            description=(
                "查询作战平台在指定时点的部署点位：T0 静态台账基线叠加 visible_at_s <= as_of_s 的移防变更。"
                "输入形如 'platform_id=RP76; as_of_s=3600'，省略 as_of_s 时取题目当前时点，as_of_s=0 为 T0。"
                "单次调用即返回 base_location（T0 基线）与 current_location（as_of 时点）、生效变更编号及 deployment_changed_since_t0。"
                "applied_overlay_ids 为空即表示未发生移防。"
            ),
        ),
        Tool(
            name=SCENARIO_LOADOUT_STATE_TOOL,
            func=loadout_state_lookup,
            description=(
                "查询作战平台在指定时点的挂载清单：T0 静态台账基线叠加 visible_at_s <= as_of_s 的耗弹/增补变更。"
                "输入形如 'platform_id=RP76; as_of_s=3600'，省略 as_of_s 时取题目当前时点，as_of_s=0 为 T0。"
                "单次调用即返回 base_loadout（T0 基线）与 current_loadout（as_of 时点）、移除/新增装备、数量变化与 any_change_since_t0。"
                "applied_overlay_ids 为空即表示挂载未发生变化。"
            ),
        ),
    ]


def build_scenario_tools() -> List["Tool"]:
    """构造场景工具，供 L3/L4 使用。"""
    from langchain.agents import Tool

    return [
        Tool(
            name=SCENARIO_OBSERVATION_TOOL,
            func=scenario_observation_lookup,
            description=(
                "查询指定航迹截至指定时点已接收的原始观测报告（不做状态判定）。"
                "输入可为空字符串（使用当前题目航迹与判定时点），"
                "或形如 'track_id=TRK-SCN_000001-W01 as_of_s=3550'。"
                "返回观测编号、来源、独立性分组、观测/接收时刻、上报装备/类别/区域、"
                "报告质量、接收时来源状态与报告原文。"
            ),
        ),
        Tool(
            name=SCENARIO_SOURCE_STATUS_TOOL,
            func=scenario_source_status_lookup,
            description=(
                "查询虚拟观测来源（S-A/S-B/S-C）或知识库数据源（mysql/neo4j/rules）"
                "在指定时点的可用状态。输入可为来源编号，或形如 'source_id=S-C as_of_s=8700'；"
                "输入空字符串返回全部来源状态与故障窗口原因。"
            ),
        ),
        Tool(
            name=RULES_LOOKUP_TOOL,
            func=rules_lookup,
            description=(
                "查询判定规则文本。输入规则编号（可逗号分隔，如 'D_SOURCE' 或 'R4,R17'）；"
                "输入空字符串返回当前 level 的全部规则与参数。"
            ),
        ),
    ]
