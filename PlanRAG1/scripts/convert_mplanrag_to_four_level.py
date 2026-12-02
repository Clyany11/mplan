#!/usr/bin/env python3
"""把 MPlanRAG_Decision_Dataset_V2.4 转成 PlanRAG 可读的 four_level 数据集。

输出：
  mdqa_v6/output/mplanrag_L1.json  ... mplanrag_L4.json
  mdqa_v6/output/mplanrag_gold.jsonl
  mdqa_v6/output/mplanrag_zones.json

只读取 questions_visible.json 与每题对应的 gold_hidden.json（以及 agent_visible 规则），
不会把 evidence_refs / ground_truth 写进题干。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from zh_terms import translate_obj, translate_text  # noqa: E402

LEVELS = ("L1", "L2", "L3", "L4")

ANSWER_KEY_ORDER = {
    "L1": [
        "equipment_ranking", "fastest_equipment_id", "fastest_equipment_name",
        "fastest_speed_mach", "fastest_eligible_ids", "longest_range_equipment_id",
        "longest_range_equipment_name", "longest_range_km", "matching_count",
        "matching_equipment_ids", "maximum_range_ids", "minimum_range_ids",
        "range_spread_km",
    ],
    "L2": [
        "platform_id", "platform_name", "distance_km", "location_a_id",
        "location_a_name", "location_b_id", "location_b_name",
        "attacker_location_id", "attacker_location_name", "defender_location_id",
        "defender_location_name", "defense_location_id", "defense_location_name",
        "deployment_location_id", "deployment_location_name", "loadout",
        "total_quantity", "equipment_totals", "interceptor_count",
        "combined_interceptor_total_quantity", "class_statistics",
        "deployment_changed", "same_deployment", "any_change",
    ],
    "L3": [
        "assessment_time_s", "track_id", "evidence_status",
        "confirmed_equipment_id", "confirmed_threat_class", "confirmed_zone_id",
        "confirmed_zone_name", "independent_source_count", "required_source_count",
        "eligible_observation_ids", "excluded_reports", "conflict_fields",
        "unknown_fields", "report_count", "confidence_bands",
        "conflicting_track_count", "insufficient_track_count", "track_summaries",
    ],
    "L4": [],
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset-root",
        default="MPlanRAG_Decision_Dataset_V2.4/dataset",
        help="MPlanRAG 数据集根目录（含 agent_visible/ 与 scenarios/）",
    )
    parser.add_argument(
        "--out-dir",
        default="mdqa_v6/output",
        help="PlanRAG 数据输出目录",
    )
    parser.add_argument(
        "--levels",
        nargs="*",
        default=list(LEVELS),
        help="只转换指定 level，默认全部",
    )
    return parser.parse_args()


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def load_questions(dataset_root: Path) -> List[Dict[str, Any]]:
    return read_json(dataset_root / "questions_visible.json")


def normalize_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "、".join(normalize_value(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def format_answer(level: str, answer: Any) -> str:
    """把结构化 gold 答案压成一行可做文本比对的答案。"""
    if not isinstance(answer, dict):
        return normalize_value(answer)

    if level == "L4" and answer.get("answer_text"):
        head = str(answer["answer_text"]).strip()
        tail_keys = ["decision_status", "interceptor_name", "interceptor_class"]
        tail = [
            f"{key}={normalize_value(answer[key])}"
            for key in tail_keys
            if key in answer and normalize_value(answer[key])
        ]
        return "；".join([head] + tail) if tail else head

    ordered: "OrderedDict[str, Any]" = OrderedDict()
    for key in ANSWER_KEY_ORDER.get(level, []):
        if key in answer:
            ordered[key] = answer[key]
    for key, value in answer.items():
        if key not in ordered:
            ordered[key] = value

    return "；".join(
        f"{key}={normalize_value(value)}"
        for key, value in ordered.items()
        if normalize_value(value) != ""
    )


def answer_field_names(answer_text: str) -> List[str]:
    """从格式化后的答案中提取字段名，与评测脚本的拆分口径保持一致。"""
    fields: List[str] = []
    for chunk in str(answer_text).split("；"):
        if "=" in chunk:
            field = chunk.split("=", 1)[0].strip()
            if field and field not in fields:
                fields.append(field)
    return fields


class RuleRepository:
    """规则文本仓库：L1-L3 用 agent_visible 规则目录，L4 用 l4_rules.json。"""

    def __init__(self, dataset_root: Path) -> None:
        self.dataset_root = dataset_root
        self._l4_rules: Optional[Dict[str, Any]] = None
        self._layer_rules: Optional[List[Tuple[str, str, str]]] = None
        self._layer_set_id: str = ""
        self._observation_rules: Optional[List[Tuple[str, str]]] = None
        self._observation_set_id: str = ""

    def _load_l4(self) -> Dict[str, Any]:
        if self._l4_rules is None:
            self._l4_rules = read_json(self.dataset_root / "agent_visible" / "l4_rules.json")
        return self._l4_rules

    def _load_layer(self) -> List[Tuple[str, str, str]]:
        if self._layer_rules is None:
            doc = read_json(self.dataset_root / "agent_visible" / "rule_catalog.json")
            self._layer_set_id = str(doc.get("rule_set_id", ""))
            self._layer_rules = [
                (
                    str(item.get("rule_id", "")),
                    str(item.get("title", "")),
                    str(item.get("content", "")),
                )
                for item in doc.get("runtime_rules", [])
            ]
        return self._layer_rules

    def _load_observation(self) -> List[Tuple[str, str]]:
        if self._observation_rules is None:
            doc = read_json(
                self.dataset_root / "agent_visible" / "observation_rules.json"
            )
            self._observation_set_id = str(doc.get("version", ""))
            self._observation_rules = [
                (str(item.get("id", "")), str(item.get("content", "")))
                for item in doc.get("rules", [])
            ]
        return self._observation_rules

    def build(self, scenario_id: str, level: str, rule_refs: Iterable[str]) -> str:
        rule_refs = [str(ref) for ref in rule_refs or []]
        if level == "L4":
            doc = self._load_l4()
            # 规则全文注入：只注入 rule_refs 会漏掉硬性合法性约束（如 R4 射程包线），
            # 导致模型把非法候选选成最优，因此 L4 一律给出完整规则集。
            rules = list(doc.get("rules", []))
            lines = [f"拦截判定规则集：{doc.get('rule_set_id', '')}"]
            for rule in rules:
                lines.append(
                    f"- {rule.get('rule_id')}：{translate_text(rule.get('rule_text', ''))}"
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

        layer_rules = self._load_layer()
        lines = [f"规则集：{self._layer_set_id}"]
        for rule_id, title, content in layer_rules:
            head = f"- {rule_id}（{title}）" if title else f"- {rule_id}"
            lines.append(f"{head}：{translate_text(content)}")
        # L3 判定依赖观测证据规则（OBS_*），与分层规则共同决定是否可确认。
        if level == "L3":
            lines.append(f"观测判定规则集：{self._observation_set_id}")
            for rule_id, content in self._load_observation():
                lines.append(f"- {rule_id}：{translate_text(content)}")
        return "\n".join(lines)


def load_gold_index(dataset_root: Path) -> Dict[str, Dict[str, Any]]:
    """question_id -> gold 记录。"""
    index: Dict[str, Dict[str, Any]] = {}
    for path in sorted((dataset_root / "scenarios").glob("*/gold_hidden.json")):
        for row in read_json(path):
            question_id = str(row.get("question_id", ""))
            if question_id:
                index[question_id] = row
    return index


def load_scenario_index(dataset_root: Path) -> List[Dict[str, Any]]:
    return read_json(dataset_root / "scenario_index.json")


def build_zone_mapping(index: List[Dict[str, Any]]) -> Dict[str, str]:
    """从场景索引中抽取每场景的受保护区域编码，供评估与前端展示使用。"""
    zones: Dict[str, str] = {}
    for row in index:
        scenario_id = str(row.get("scenario_id", ""))
        zone = row.get("defense_location_id")
        if scenario_id and zone:
            zones[scenario_id] = str(zone)
    return zones


def convert(
    dataset_root: Path,
    levels: Iterable[str],
) -> Tuple[Dict[str, List[Dict[str, Any]]], List[Dict[str, Any]], Dict[str, str]]:
    wanted_levels = {level.strip().upper() for level in levels}
    questions = load_questions(dataset_root)
    gold_index = load_gold_index(dataset_root)
    scenario_index = load_scenario_index(dataset_root)
    rules = RuleRepository(dataset_root)

    by_level: Dict[str, List[Dict[str, Any]]] = {level: [] for level in LEVELS}
    gold_rows: List[Dict[str, Any]] = []
    missing_gold: List[str] = []
    scenario_cache: Dict[str, Dict[str, Any]] = {}

    for item in questions:
        level = str(item.get("level", "")).strip().upper()
        if level not in wanted_levels:
            continue
        task_id = str(item.get("question_id", ""))
        scenario_id = str(item.get("scenario_id", ""))
        gold = gold_index.get(task_id)
        if gold is None:
            missing_gold.append(task_id)
            continue

        if scenario_id not in scenario_cache:
            scenario_path = (
                dataset_root / "scenarios" / scenario_id / "scenario_public.json"
            )
            scenario_cache[scenario_id] = read_json(scenario_path)
        scenario = scenario_cache[scenario_id]
        incident = scenario.get("incident") or {}
        incident_id = incident.get("event_id", incident.get("incident_id", ""))
        task_parameters = item.get("task_parameters") or {}

        rule_refs = gold.get("rule_refs") or []
        tactical_rules = rules.build(scenario_id, level, rule_refs)
        answer_text = translate_text(format_answer(level, gold.get("answer")))

        by_level[level].append(
            {
                "question_num": len(by_level[level]) + 1,
                "level": level,
                "question": item.get("question", ""),
                "tactical_rules": tactical_rules,
                "answer": answer_text,
                "task_id": task_id,
                "scenario_id": scenario_id,
                "task_kind": item.get("task_kind", ""),
                "as_of_s": item.get("as_of_s", 0),
                "track_id": task_parameters.get("track_id", ""),
                "task_parameters": task_parameters,
                "allowed_tools": item.get("allowed_tools", []),
                "incident_id": incident_id,
                "output_fields": answer_field_names(answer_text),
            }
        )
        gold_rows.append(
            {
                "task_id": task_id,
                "question_num": by_level[level][-1]["question_num"],
                "level": level,
                "scenario_id": scenario_id,
                "task_kind": item.get("task_kind", ""),
                "as_of_s": item.get("as_of_s", 0),
                "task_parameters": task_parameters,
                "answer": translate_obj(gold.get("answer")),
                "rule_refs": rule_refs,
                "required_sources": gold.get("required_sources", []),
                "evidence_refs": gold.get("evidence_refs", []),
            }
        )

    if missing_gold:
        raise ValueError(
            f"{len(missing_gold)} 道题在 gold_hidden.json 中找不到，例如 {missing_gold[:5]}"
        )
    return by_level, gold_rows, build_zone_mapping(scenario_index)


def validate(by_level: Dict[str, List[Dict[str, Any]]], expected: Dict[str, int]) -> None:
    problems: List[str] = []
    for level in LEVELS:
        rows = by_level[level]
        if expected and level in expected and len(rows) != expected[level]:
            problems.append(f"{level} 数量 {len(rows)} != 期望 {expected[level]}")
        task_ids = [row["task_id"] for row in rows]
        if len(set(task_ids)) != len(task_ids):
            problems.append(f"{level} task_id 存在重复")
        nums = [row["question_num"] for row in rows]
        if nums != list(range(1, len(rows) + 1)):
            problems.append(f"{level} question_num 不连续")
        for row in rows:
            if "_hidden" in row["question"] or "evidence_refs" in row["question"]:
                problems.append(f"{row['task_id']} 题干疑似泄漏隐藏字段")
                break
    if problems:
        raise ValueError("转换校验失败：\n" + "\n".join(problems))


def main() -> None:
    args = parse_args()
    dataset_root = Path(args.dataset_root)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    by_level, gold_rows, zone_mapping = convert(dataset_root, args.levels)
    manifest = read_json(dataset_root / "manifest.json")
    validate(by_level, manifest.get("level_counts") or {})

    for level in LEVELS:
        rows = by_level[level]
        if not rows:
            continue
        path = out_dir / f"mplanrag_{level}.json"
        with path.open("w", encoding="utf-8") as file:
            json.dump(rows, file, ensure_ascii=False, indent=2)
        print(f"wrote {path} ({len(rows)} questions)")

    gold_path = out_dir / "mplanrag_gold.jsonl"
    with gold_path.open("w", encoding="utf-8") as file:
        for row in gold_rows:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"wrote {gold_path} ({len(gold_rows)} rows)")

    zone_path = out_dir / "mplanrag_zones.json"
    with zone_path.open("w", encoding="utf-8") as file:
        json.dump(zone_mapping, file, ensure_ascii=False, indent=2)
    print(f"wrote {zone_path} ({len(zone_mapping)} scenarios)")


if __name__ == "__main__":
    main()
