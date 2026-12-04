"""场景数据集 —— 数据集版本、场景类型分组、场景与知识库快照绑定。

定位：与「知识管理」模块（文档素材/知识库快照/平铺场景列表）互补，
本服务聚焦「场景类型（story_type / archetype）维度」的组织视图 + 数据集版本元信息。
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional


def _row_family(row: Dict[str, Any]) -> Optional[str]:
    """V3.0 用 archetype 作为场景类型；兼容 V2.4 的 story_type。"""
    return row.get("story_type") or row.get("archetype")


class ScenarioDatasetService:
    def __init__(self, dataset_root: Optional[str] = None) -> None:
        if dataset_root is None:
            project_root = Path(__file__).resolve().parents[2]
            dataset_root = (
                project_root / "MPlanRAG_Decision_Dataset_V3.0" / "dataset"
            )
        self.root = Path(dataset_root)

    def _read_json(self, rel: str) -> Any:
        return json.loads((self.root / rel).read_text(encoding="utf-8"))

    def _manifest(self) -> Dict[str, Any]:
        return self._read_json("manifest.json")

    def _scenario_index(self) -> List[Dict[str, Any]]:
        return self._read_json("scenario_index.json")

    def _questions(self) -> List[Dict[str, Any]]:
        return self._read_json("questions_visible.json")

    # ── 版本信息 ─────────────────────────────────────────────────

    def get_version_info(self) -> Dict[str, Any]:
        m = self._manifest()
        from backend.services.knowledge_service import KnowledgeService
        kb_counts = KnowledgeService(self.root).get_kb_repo_counts()
        return {
            "version": m.get("dataset_version"),
            "base_version": m.get("world_version"),
            "snapshot_mode": "frozen",
            "source_snapshot_sha256": m.get("kb_fingerprint"),
            "rule_set_id": m.get("rule_set_id"),
            "kb_fingerprint": m.get("kb_fingerprint"),
            "knowledge_base_summary": {
                "platforms": kb_counts["platforms"],
                "equipment": kb_counts["equipment"],
                "locations": kb_counts["locations"],
                "deployments": kb_counts["deployments"],
                "env_edges": kb_counts["env_edges"],
                "mounts": kb_counts["mounts"],
            },
            "qa_count": m.get("question_count"),
            "scenario_instances": m.get("scenario_count"),
            "seed": m.get("seed"),
        }

    # ── 场景类型分组 ─────────────────────────────────────────────

    def list_families(self) -> List[Dict[str, Any]]:
        """按场景类型（story_type / archetype）分组统计：场景数、题目数、层级分布。"""
        index = self._scenario_index()
        questions = self._questions()

        sid_to_family = {r["scenario_id"]: _row_family(r) for r in index}

        fam_level = defaultdict(Counter)
        fam_qcount = Counter()
        for q in questions:
            fam = sid_to_family.get(q.get("scenario_id"))
            if fam:
                fam_level[fam][q.get("level")] += 1
                fam_qcount[fam] += 1

        fam_scene_count = Counter(_row_family(r) for r in index)

        families = []
        for fam in sorted(fam_level.keys()):
            levels = fam_level[fam]
            families.append({
                "family": fam,
                "scenario_count": fam_scene_count.get(fam, 0),
                "question_count": fam_qcount.get(fam, 0),
                "levels": {lv: levels.get(lv, 0) for lv in ("L1", "L2", "L3")},
            })
        return families

    def list_family_scenarios(self, family: str) -> List[Dict[str, Any]]:
        """某场景类型下的场景列表。"""
        rows = [r for r in self._scenario_index() if _row_family(r) == family]
        return [
            {
                "scenario_id": r["scenario_id"],
                "family": _row_family(r),
                "task_count": r.get("question_count"),
                "split": r.get("split"),
                "defense_location_name": r.get("defense_location_name"),
            }
            for r in rows
        ]

    def get_scenario(self, scenario_id: str) -> Dict[str, Any]:
        """场景详情（复用知识服务的可见文件白名单）。"""
        from backend.services.knowledge_service import KnowledgeService
        return KnowledgeService(self.root).get_scenario(scenario_id)
