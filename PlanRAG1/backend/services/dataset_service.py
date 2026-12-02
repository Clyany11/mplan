"""数据集题目服务 —— 基于 MPlanRAG_Decision_Dataset_V2.4/dataset/questions_visible.json。

题目相关接口只读取 agent_visible / visible 文件与 manifest.json；隐藏答案（gold_hidden.json）
仅通过独立的 gold 接口按需返回，供“推理验证”界面人工核对，不混入题目响应。
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional


class DatasetService:
    DATASET_ROOT = (
        Path(__file__).resolve().parents[2]
        / "MPlanRAG_Decision_Dataset_V2.4"
        / "dataset"
    )
    DATASET_DIR = DATASET_ROOT  # 保留兼容属性名

    LEVEL_LABELS = {
        "L1": "装备性能查询",
        "L2": "部署阵位评估",
        "L3": "来袭目标辨别",
        "L4": "拦截方案决策",
    }

    def __init__(self, dataset_root: Optional[str] = None) -> None:
        self.dataset_root = Path(dataset_root) if dataset_root else self.DATASET_ROOT
        self.dataset_dir = self.dataset_root
        self._lock = threading.Lock()
        self._cached_by_level: Optional[Dict[str, List[Dict[str, Any]]]] = None
        self._cached_by_id: Optional[Dict[str, Dict[str, Any]]] = None
        self._cached_manifest: Optional[Dict[str, Any]] = None
        self._cached_gold_by_id: Optional[Dict[str, Dict[str, Any]]] = None

    def _ensure_loaded(self) -> None:
        if self._cached_by_level is not None:
            return
        with self._lock:
            if self._cached_by_level is not None:
                return
            manifest_path = self.dataset_root / "manifest.json"
            questions_path = self.dataset_root / "questions_visible.json"
            if not questions_path.is_file():
                raise FileNotFoundError(
                    f"未找到 V2.4 题目文件：{questions_path}"
                )

            self._cached_manifest = (
                json.loads(manifest_path.read_text(encoding="utf-8"))
                if manifest_path.is_file()
                else {}
            )
            raw_questions = json.loads(questions_path.read_text(encoding="utf-8"))

            by_level: Dict[str, List[Dict[str, Any]]] = {lv: [] for lv in self.LEVEL_LABELS}
            by_id: Dict[str, Dict[str, Any]] = {}

            for raw in raw_questions:
                lv = str(raw.get("level", "")).strip().upper()
                if lv not in by_level:
                    continue
                q_num = len(by_level[lv]) + 1
                params = raw.get("task_parameters") or {}
                item = dict(raw)
                item["question_num"] = q_num
                item["task_id"] = raw.get("question_id", "")
                if "track_id" not in item and params.get("track_id"):
                    item["track_id"] = params["track_id"]
                by_level[lv].append(item)
                if item.get("question_id"):
                    by_id[str(item["question_id"])] = item

            self._cached_by_level = by_level
            self._cached_by_id = by_id

    def get_question(self, scenario: str, question_num: int) -> Dict[str, Any]:
        self._ensure_loaded()
        level = self._normalize_level(scenario)
        items = (self._cached_by_level or {}).get(level, [])
        if 1 <= question_num <= len(items):
            return items[question_num - 1]
        raise ValueError(
            f"Question not found for level={level}, question_num={question_num} (valid 1..{len(items)})"
        )

    def get_by_question_id(self, question_id: str) -> Dict[str, Any]:
        self._ensure_loaded()
        item = (self._cached_by_id or {}).get(str(question_id).strip())
        if item is None:
            raise ValueError(f"Question not found for question_id={question_id}")
        return item

    def _ensure_gold_loaded(self) -> None:
        if self._cached_gold_by_id is not None:
            return
        with self._lock:
            if self._cached_gold_by_id is not None:
                return
            gold_path = self.dataset_root / "gold_hidden.json"
            if not gold_path.is_file():
                raise FileNotFoundError(
                    f"未找到 V2.4 隐藏答案文件：{gold_path}"
                )
            raw_golds = json.loads(gold_path.read_text(encoding="utf-8"))
            self._cached_gold_by_id = {
                str(g.get("question_id")): g
                for g in raw_golds
                if g.get("question_id")
            }

    def get_gold_by_question_id(self, question_id: str) -> Dict[str, Any]:
        self._ensure_gold_loaded()
        gold = (self._cached_gold_by_id or {}).get(str(question_id).strip())
        if gold is None:
            raise ValueError(f"Gold not found for question_id={question_id}")
        return gold

    def get_gold(self, scenario: str, question_num: int) -> Dict[str, Any]:
        question = self.get_question(scenario, question_num)
        return self.get_gold_by_question_id(str(question.get("question_id", "")))

    def get_summary(self) -> Dict[str, Any]:
        self._ensure_loaded()
        m = self._cached_manifest or {}
        by_level = self._cached_by_level or {}
        level_counts = {lv: len(by_level.get(lv, [])) for lv in self.LEVEL_LABELS}
        level_ranges = {
            lv: {
                "start": 1,
                "end": len(by_level.get(lv, [])),
                "count": len(by_level.get(lv, [])),
                "label": label,
            }
            for lv, label in self.LEVEL_LABELS.items()
        }
        return {
            "dataset_name": "MPlanRAG_Decision_Dataset_V2.4",
            "dataset_version": m.get("dataset_version", "2.4.0"),
            "world_version": m.get("world_version", ""),
            "rule_set_id": m.get("rule_set_id", ""),
            "scenario_count": m.get("scenario_count", 400),
            "question_count": m.get("question_count", sum(level_counts.values())),
            "level_counts": m.get("level_counts") or level_counts,
            "level_ranges": level_ranges,
        }

    def _normalize_level(self, level: str) -> str:
        normalized = str(level).strip().upper()
        if normalized not in self.LEVEL_LABELS:
            supported = ", ".join(self.LEVEL_LABELS)
            raise ValueError(
                f"Unsupported level: {level}. Supported levels: {supported}"
            )
        return normalized
