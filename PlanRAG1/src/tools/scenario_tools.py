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
