"""实验结果分析 —— 读取真实评测产物。

数据来源：
1. DOMINO 数据扩增评测报告：check_scripts/output/*/eval_report.json
2. DOMINO 当前生成产物覆盖：复用 DominoDatasetService 扫描 conditioned_*.jsonl
3. MPlanRAG 推理结果：mdqa_v6/output/mplanrag_all_PlanRAG_L{1..4}_results.json

只读，不重新运行实验，也不生成任何模拟数据。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.services.domino_dataset_service import DominoDatasetService

LEVELS = ("L1", "L2", "L3", "L4")


def _normalize(value: Any) -> str:
    text = str(value or "").lower()
    text = re.sub(r"\s+", "", text)
    text = re.sub(r"[，。！？、；：,.!?;:（）()【】\[\]「」『』“”\"'`]", "", text)
    return text


def _quoted_terms(text: str) -> List[str]:
    terms: List[str] = []
    for pattern in [r"“([^”]+)”", r"\"([^\"]+)\"", r"《([^》]+)》"]:
        terms.extend(item.strip() for item in re.findall(pattern, text or ""))
    unique: List[str] = []
    for term in terms:
        if term and term not in unique:
            unique.append(term)
    return unique


def _strict_match(gold: str, answer: str) -> bool:
    """与 run_four_techniques_batch.compare_answer 的 likely_match 口径一致。"""
    gold_norm = _normalize(gold)
    pred_norm = _normalize(answer)
    if not gold_norm or not pred_norm:
        return False
    if gold_norm == pred_norm or gold_norm in pred_norm or pred_norm in gold_norm:
        return True
    quoted = _quoted_terms(gold)
    return bool(quoted) and all(_normalize(t) in pred_norm for t in quoted)


def _parse_fields(gold: str) -> List[tuple]:
    fields: List[tuple] = []
    for part in re.split(r"[；;]\s*", str(gold or "").strip()):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        fields.append((key.strip(), value.strip()))
    return fields


def _field_hit(value: str, answer_norm: str) -> bool:
    value_norm = _normalize(value)
    if not value_norm:
        return False
    if value_norm in answer_norm:
        return True
    # 450.0 这类浮点金标在自然语言中常写作 450
    if re.fullmatch(r"\d+\.0", value_norm) and value_norm[:-2] in answer_norm:
        return True
    parts = [_normalize(p) for p in re.split(r"[、,，/]", value) if _normalize(p)]
    return bool(parts) and all(p in answer_norm for p in parts)


class ExperimentService:
    def __init__(self, repo_root: Optional[str] = None) -> None:
        if repo_root is None:
            repo_root = Path(__file__).resolve().parents[3]
        self.repo_root = Path(repo_root)
        self.reports_root = self.repo_root / "check_scripts" / "output"
        self.planrag_root = self.repo_root / "PlanRAG1" / "mdqa_v6" / "output"

    # ── DOMINO 评测报告 ──────────────────────────────────────────
    def list_domino_reports(self) -> List[Dict[str, Any]]:
        reports = []
        if not self.reports_root.is_dir():
            return reports
        for path in sorted(self.reports_root.iterdir()):
            report = path / "eval_report.json"
            if not report.is_file():
                continue
            try:
                data = json.loads(report.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            methods = list((data.get("pass_rate") or {}).keys())
            reports.append({
                "name": path.name,
                "methods": methods,
                "levels": (data.get("config") or {}).get("levels", list(LEVELS)),
                "path": str(report),
            })
        return reports

    def get_domino_report(self, name: str) -> Dict[str, Any]:
        allowed = {r["name"] for r in self.list_domino_reports()}
        if name not in allowed:
            raise FileNotFoundError(f"未找到评测报告：{name}")
        path = self.reports_root / name / "eval_report.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        return {
            "name": name,
            "path": str(path),
            "pass_rate": data.get("pass_rate") or {},
            "compliance_rate": data.get("compliance_rate") or {},
            "diversity": data.get("diversity") or {},
            "config": data.get("config") or {},
        }

    def get_domino_coverage(self) -> Dict[str, Any]:
        methods = DominoDatasetService(str(self.repo_root)).list_methods()
        total = sum(m["total"] for m in methods)
        return {"methods": methods, "total_samples": total, "levels": list(LEVELS)}

    # ── MPlanRAG 推理结果 ───────────────────────────────────────
    def get_planrag_results(self) -> Dict[str, Any]:
        items: List[Dict[str, Any]] = []
        level_stats = {
            level: {
                "level": level,
                "samples": 0,
                "strict_matched": 0,
                "fields_total": 0,
                "fields_hit": 0,
            }
            for level in LEVELS
        }

        for level in LEVELS:
            path = self.planrag_root / f"mplanrag_all_PlanRAG_{level}_results.json"
            if not path.is_file():
                continue
            try:
                rows = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(rows, list):
                continue

            for row in rows:
                gold = row.get("original_answer", "")
                answer = row.get("final_answer", "")
                fields = _parse_fields(gold)
                answer_norm = _normalize(answer)
                hit = sum(1 for _, value in fields if _field_hit(value, answer_norm))
                matched = _strict_match(gold, answer)
                stats = level_stats[level]
                stats["samples"] += 1
                stats["strict_matched"] += 1 if matched else 0
                stats["fields_total"] += len(fields)
                stats["fields_hit"] += hit
                items.append({
                    "level": level,
                    "task_id": row.get("task_id"),
                    "scenario_id": row.get("scenario_id"),
                    "question_num": row.get("question_num"),
                    "strict_matched": matched,
                    "fields_total": len(fields),
                    "fields_hit": hit,
                    "final_answer": answer,
                    "original_answer": gold,
                })

        sample_total = sum(s["samples"] for s in level_stats.values())
        strict_total = sum(s["strict_matched"] for s in level_stats.values())
        fields_total = sum(s["fields_total"] for s in level_stats.values())
        fields_hit = sum(s["fields_hit"] for s in level_stats.values())
        levels = []
        for level in LEVELS:
            stats = level_stats[level]
            stats["strict_rate"] = (
                round(stats["strict_matched"] / stats["samples"] * 100, 1)
                if stats["samples"]
                else None
            )
            stats["field_rate"] = (
                round(stats["fields_hit"] / stats["fields_total"] * 100, 1)
                if stats["fields_total"]
                else None
            )
            levels.append(stats)

        return {
            "samples": sample_total,
            "strict_matched": strict_total,
            "strict_rate": round(strict_total / sample_total * 100, 1) if sample_total else None,
            "fields_total": fields_total,
            "fields_hit": fields_hit,
            "field_rate": round(fields_hit / fields_total * 100, 1) if fields_total else None,
            "levels": levels,
            "items": items,
            "source_dir": str(self.planrag_root),
        }
