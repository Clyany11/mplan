"""MPlanRAG 场景工具。

只暴露四类场景内数据：观测、事件、受保护区域、规则。所有读取都受白名单与 as_of_s 截断约束，
不会读取 gold_hidden / ground_truth_hidden / events_hidden 等隐藏文件。
"""

from __future__ import annotations

import contextvars
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from langchain.agents import Tool

try:
    from zh_terms import translate_obj, translate_text
except ImportError:  # pragma: no cover
    from .zh_terms import translate_obj, translate_text

DEFAULT_DATASET_ROOT = (
    Path(__file__).resolve().parents[1] / "MPlanRAG_Decision_Dataset_V2.3" / "dataset"
)
VISIBLE_SCENARIO_FILES = {"scenario.json", "observations.json"}
ZONES_FILE = Path(__file__).resolve().parents[1] / "mdqa_v6" / "output" / "mplanrag_zones.json"
_ZONES_CACHE: Optional[Dict[str, str]] = None


@dataclass(frozen=True)
class ScenarioContext:
    scenario_id: str
    as_of_s: int
    level: str
    dataset_root: Path


_CURRENT: contextvars.ContextVar[Optional[ScenarioContext]] = contextvars.ContextVar(
    "mplanrag_scenario_context", default=None
)


def set_scenario_context(
    scenario_id: str,
    as_of_s: int,
    level: str,
    dataset_root: Optional[Path] = None,
) -> contextvars.Token:
    context = ScenarioContext(
        scenario_id=str(scenario_id),
        as_of_s=int(as_of_s or 0),
        level=str(level or "").upper(),
        dataset_root=Path(dataset_root) if dataset_root else DEFAULT_DATASET_ROOT,
    )
    return _CURRENT.set(context)


def reset_scenario_context(token: Optional[contextvars.Token]) -> None:
    if token is not None:
        _CURRENT.reset(token)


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


def _parse_as_of(query: str, default: int) -> int:
    match = re.search(r"(\d+)", query or "")
    if not match:
        return default
    return min(int(match.group(1)), default)


def _format_observation(row: Dict[str, Any]) -> str:
    return (
        f"{row.get('observation_id', '')} | 来源 {row.get('source_id', '')}"
        f"（{row.get('independence_group', '')}）"
        f" | 跟踪 {row.get('track_id', '')}"
        f" | 观测时刻 {row.get('observed_at_s', '')}s"
        f" | 接收时刻 {row.get('received_at_s', '')}s"
        f" | 上报区域 {row.get('reported_zone_id', '')}"
        f"（{row.get('reported_zone_name', '')}）"
        f" | 报告装备标识 {row.get('reported_equipment_id', '')}"
        f" | 报告威胁类别 {translate_text(row.get('reported_threat_class', ''))}"
        f" | 接收时来源状态 {translate_text(row.get('source_status_at_receipt', ''))}"
        f" | 报告质量 {translate_text(row.get('report_quality', ''))}"
        f" | 置信等级 {row.get('confidence_band', '')}"
    )


def scenario_observations(query: str = "") -> str:
    """查询截至当前题目 as_of 时点已接收的演训观测，可按更早时点过滤。"""
    context = _context()
    if context is None:
        return "当前题目未绑定演训场景，无法查询观测。"
    cutoff = _parse_as_of(query, context.as_of_s)
    doc = _read_json(context, "observations.json")
    rows = [
        row for row in doc.get("observations", [])
        if int(row.get("received_at_s", 0)) <= cutoff
    ]
    rows.sort(key=lambda row: (int(row.get("received_at_s", 0)), row.get("observation_id", "")))
    if not rows:
        return f"截至 {cutoff}s 没有任何已接收观测。"
    lines = [f"截至 {cutoff}s 共 {len(rows)} 条已接收观测："]
    lines.extend(_format_observation(row) for row in rows)
    return "\n".join(lines)


def scenario_incident(query: str = "") -> str:
    """查询当前演训事件本体、想定背景、来袭波次与虚拟观测来源。"""
    context = _context()
    if context is None:
        return "当前题目未绑定演训场景，无法查询事件。"
    scenario = _read_json(context, "scenario.json")
    story = scenario.get("story") or {}
    payload = {
        "scenario_id": scenario.get("scenario_id", context.scenario_id),
        "incident": scenario.get("incident", {}),
        "story": {
            "title": story.get("title", ""),
            "background": story.get("background", ""),
            "force_roles": story.get("force_roles", {}),
            "timeline": story.get("timeline", []),
        },
        "strike_waves": scenario.get("strike_waves", []),
        "observation_sources": scenario.get("observation_sources", []),
        "source_availability": scenario.get("source_availability", []),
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
    layer_rules = [
        (str(item.get("rule_id", "")), str(item.get("content", "")))
        for item in catalog.get("layer_rules", [])
    ]
    observation_rules: List = []
    if context.level == "L3":
        obs_path = context.dataset_root / "agent_visible" / "observation_rules.json"
        with obs_path.open("r", encoding="utf-8") as file:
            obs_doc = json.load(file)
        observation_rules = [
            (str(item.get("id", "")), str(item.get("content", "")))
            for item in obs_doc.get("rules", [])
        ]

    selected = [
        (rule_id, desc)
        for rule_id, desc in layer_rules + observation_rules
        if not wanted or rule_id in wanted
    ]
    if not selected:
        return f"未找到规则：{query}"
    lines = [f"规则集：{catalog.get('rule_set_id', '')}"]
    lines.extend(f"- {rule_id}：{translate_text(desc)}" for rule_id, desc in selected)
    return "\n".join(lines)


def _load_zones() -> Dict[str, str]:
    global _ZONES_CACHE
    if _ZONES_CACHE is None:
        if ZONES_FILE.is_file():
            _ZONES_CACHE = json.loads(ZONES_FILE.read_text(encoding="utf-8"))
        else:
            _ZONES_CACHE = {}
    return _ZONES_CACHE


def scenario_protected_zone(query: str = "") -> str:
    """查询当前演训场景的离散受保护区域编码，用于与观测报告区域比较。"""
    context = _context()
    if context is None:
        return "当前题目未绑定演训场景，无法查询受保护区域。"
    zone = _load_zones().get(context.scenario_id)
    if not zone:
        return f"场景 {context.scenario_id} 未登记受保护区域。"
    return (
        f"场景 {context.scenario_id} 的受保护区域为 {zone}。"
        "观测报告的“上报区域”字段同为 LOC-xx 编码，可直接比较是否落入受保护区域。"
    )


def build_scenario_tools() -> List[Tool]:
    """构造场景工具，供 L3/L4 使用。"""
    return [
        Tool(
            name="scenario.observations",
            func=scenario_observations,
            description=(
                "查询当前演训场景截至指定时点已接收的观测报告。"
                "输入可为空字符串，或形如 'as_of_s=4800' 的更早时点。"
                "返回观测编号、来源、观测/接收时刻、报告区域、完整性与区域字段有效性。"
            ),
        ),
        Tool(
            name="scenario.incident",
            func=scenario_incident,
            description=(
                "查询当前演训事件本体，包括事件状态、发射/目标平台、想定背景、"
                "来袭波次与虚拟观测来源。输入为空字符串即可。"
            ),
        ),
        Tool(
            name="scenario.protected_zone",
            func=scenario_protected_zone,
            description=(
                "查询当前演训场景的离散受保护区域编码（如 LOC-R1）。"
                "输入为空字符串即可。用于判断已确认观测是否落在受保护区域内。"
            ),
        ),
        Tool(
            name="rules.lookup",
            func=rules_lookup,
            description=(
                "查询判定规则文本。输入规则编号（可逗号分隔，如 'D_NEED,D_ZONE' 或 'R12'）；"
                "输入空字符串返回当前 level 的全部规则与参数。"
            ),
        ),
    ]
