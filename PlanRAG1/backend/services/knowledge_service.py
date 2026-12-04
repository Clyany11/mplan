"""知识管理模块 —— MPlanRAG_Decision_Dataset_V3.0 只读展示服务。

安全约定（与项目硬约束一致）：
- 只读取「可见」文件白名单：manifest / scenario_index / questions_visible / kb_snapshot，
  以及每个场景目录下的 scenario_public.json / runtime_state.json / questions.json。
- 任何文件名包含 `_hidden` 的一律拒绝，绝不把 gold / ground_truth / events / 参考轨迹泄漏给前端。
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

_VISIBLE_SCENARIO_FILES = {
    "scenario_public.json",
    "runtime_state.json",
    "questions.json",
}

_VISIBLE_TOP_FILES = {
    "manifest.json",
    "scenario_index.json",
    "questions_visible.json",
    "kb_snapshot.json",
    "agent_visible/l3_rules.json",
    "agent_visible/observation_rules.json",
    "agent_visible/rule_catalog.json",
}


def _row_family(row: Dict[str, Any]) -> Optional[str]:
    """V3.0 用 archetype 作为场景类型；兼容 V2.4 的 story_type。"""
    return row.get("story_type") or row.get("archetype")


class KnowledgeService:
    """读取并结构化 MPlanRAG_Decision_Dataset_V3.0 数据集，供前端展示。"""

    def __init__(self, dataset_root: Optional[str] = None) -> None:
        if dataset_root is None:
            project_root = Path(__file__).resolve().parents[2]
            dataset_root = (
                project_root / "MPlanRAG_Decision_Dataset_V3.0" / "dataset"
            )
        self.root = Path(dataset_root)
        if not self.root.is_dir():
            raise FileNotFoundError(f"数据集根目录不存在：{self.root}")

    def _read_json(self, rel_path: str) -> Any:
        self._assert_visible(rel_path)
        return json.loads(self._path(rel_path).read_text(encoding="utf-8"))

    def _path(self, rel_path: str) -> Path:
        return self.root / rel_path

    def _assert_visible(self, rel_path: str) -> None:
        if "_hidden" in rel_path.lower():
            raise PermissionError(f"禁止读取隐藏文件：{rel_path}")
        if rel_path.startswith("scenarios/"):
            parts = rel_path.split("/")
            if len(parts) == 3 and parts[0] == "scenarios":
                if parts[2] not in _VISIBLE_SCENARIO_FILES:
                    raise PermissionError(f"非白名单文件：{rel_path}")
                return
            raise PermissionError(f"非白名单路径：{rel_path}")
        if rel_path not in _VISIBLE_TOP_FILES:
            raise PermissionError(f"非白名单文件：{rel_path}")

    def _index(self) -> List[Dict[str, Any]]:
        return self._read_json("scenario_index.json")

    def _questions(self) -> List[Dict[str, Any]]:
        return self._read_json("questions_visible.json")

    def overview(self) -> Dict[str, Any]:
        manifest = self._read_json("manifest.json")
        index = self._index()
        questions = self._questions()

        family_qa = Counter()
        sid_to_type = {r["scenario_id"]: _row_family(r) for r in index}
        for q in questions:
            family_qa[sid_to_type.get(q.get("scenario_id"))] += 1

        return {
            "version": manifest.get("dataset_version"),
            "base_version": manifest.get("world_version"),
            "qa_count": manifest.get("question_count"),
            "scenario_instances": manifest.get("scenario_count"),
            "family_count": len({_row_family(r) for r in index}),
            "level_counts": manifest.get("level_counts"),
            "family_qa_counts": dict(family_qa),
            "knowledge_base_summary": self.get_kb_repo_counts(),
            "snapshot_mode": "frozen",
            "passed": manifest.get("validated"),
            "seed": manifest.get("seed"),
        }

    def list_scenarios(self) -> List[Dict[str, Any]]:
        return [
            {
                "scenario_id": r["scenario_id"],
                "family": _row_family(r),
                "task_count": r.get("question_count"),
                "split": r.get("split"),
                "defense_faction": r.get("defense_faction"),
                "attack_faction": r.get("attack_faction"),
                "defense_location_name": r.get("defense_location_name"),
            }
            for r in self._index()
        ]

    def get_kb_snapshot(self) -> Dict[str, Any]:
        snapshot = self._read_json("kb_snapshot.json")
        loadouts = snapshot.get("loadouts", [])
        return {
            "snapshot_mode": "frozen",
            "kb_note": "构建期知识库快照（%s）" % snapshot.get("world_version", ""),
            "sources": list((snapshot.get("source_hashes") or {}).keys()),
            "counts": self.get_kb_repo_counts(),
            "platforms": snapshot.get("platforms", []),
            "equipment": snapshot.get("equipment", []),
            "locations": snapshot.get("locations", []),
            "deployments": snapshot.get("deployments", []),
            "env_edges": snapshot.get("env_edges", []),
            "loadouts": loadouts,
            "mounts": loadouts,
        }

    def get_rules(self) -> Dict[str, Any]:
        """读取 V3.0 可见规则集（l3_rules / observation_rules / rule_catalog）。"""
        l3_rules = self._read_json("agent_visible/l3_rules.json")
        obs_rules = self._read_json("agent_visible/observation_rules.json")
        catalog = self._read_json("agent_visible/rule_catalog.json")
        return {
            "rule_set_id": catalog.get("rule_set_id") or l3_rules.get("rule_set_id", ""),
            "dataset_version": catalog.get("dataset_version", "3.0.0"),
            "l3_rules": l3_rules,
            "observation_rules": obs_rules,
            "rule_catalog": catalog,
        }

    def get_kb_repo_counts(self) -> Dict[str, int]:
        """统计本数据集自带知识仓库规模（data/ 下的源 SQL/cypher）。"""
        import re
        data_root = self.root.parent / "data"
        sql_path = data_root / "mysql_data_v2.sql"
        cypher_path = data_root / "neo4j_data_v2.cypher"

        counts = {
            "platforms": 0,
            "equipment": 0,
            "locations": 0,
            "deployments": 0,
            "env_edges": 0,
            "mounts": 0,
        }

        if sql_path.exists():
            sql = sql_path.read_text(encoding="utf-8")
            eq = re.search(r"INSERT INTO equipment_catalog.*?VALUES\s*(.*?);", sql, re.S)
            if eq:
                counts["equipment"] = len(re.findall(r"\('([^']+)'\s*,\s*'[^']*'\s*,\s*'(?:红方|蓝方)'", eq.group(1)))
            pm = re.search(r"INSERT INTO military_platforms.*?VALUES\s*(.*?);", sql, re.S)
            if pm:
                counts["platforms"] = len(re.findall(r"\('([^']+)'\s*,\s*'[^']*'\s*,\s*'(?:红方|蓝方)'", pm.group(1)))
            lm = re.search(r"INSERT INTO platform_loadout.*?VALUES\s*(.*?);", sql, re.S)
            if lm:
                counts["mounts"] = len(re.findall(r"\('([^']+)'\s*,\s*'([^']+)'\s*,\s*(\d+)\)", lm.group(1)))

        if cypher_path.exists():
            cypher = cypher_path.read_text(encoding="utf-8")
            counts["locations"] = len(re.findall(r"CREATE\s+\(:Location", cypher))
            counts["deployments"] = len(re.findall(r"DEPLOYED_AT", cypher))
            counts["env_edges"] = len(re.findall(r"\[:(?:THREAT_ZONE|LOS_BLOCKED|SHALLOW_WATER)\b", cypher))
        snap_path = self.root / "kb_snapshot.json"
        if snap_path.is_file():
            snap = json.loads(snap_path.read_text(encoding="utf-8"))
            snapshot_counts = {
                "platforms": len(snap.get("platforms") or []),
                "equipment": len(snap.get("equipment") or []),
                "locations": len(snap.get("locations") or []),
                "deployments": len(snap.get("deployments") or []),
                "env_edges": len(snap.get("env_edges") or []),
                "mounts": len(snap.get("loadouts") or []),
            }
            for key, value in snapshot_counts.items():
                if not counts[key]:
                    counts[key] = value

        return counts

    def get_scenario(self, scenario_id: str) -> Dict[str, Any]:
        base = f"scenarios/{scenario_id}"
        scenario = self._read_json(f"{base}/scenario_public.json")
        runtime_state = self._read_json(f"{base}/runtime_state.json")
        questions = self._read_json(f"{base}/questions.json")
        observations = runtime_state.get("observations", [])

        tasks = [
            {
                "task_id": q.get("question_id"),
                "level": q.get("level"),
                "task_kind": q.get("task_kind"),
                "question": q.get("question"),
                "as_of_s": q.get("as_of_s"),
            }
            for q in questions
        ]

        story = scenario.get("story") or {}
        return {
            "scenario_id": scenario.get("scenario_id", scenario_id),
            "case_name": story.get("title", ""),
            "story": story,
            "sides": scenario.get("sides", {}),
            "incident": scenario.get("incident", {}),
            "strike_waves": scenario.get("strike_waves", []),
            "observation_policy": runtime_state.get("observation_policy", {}),
            "source_names": runtime_state.get("observation_sources", []),
            "source_availability": runtime_state.get("source_availability", []),
            "observation_source_availability": runtime_state.get(
                "observation_source_availability", []
            ),
            "rules_ref": self._read_json("manifest.json").get("rule_set_id", ""),
            "rules": self._read_json("agent_visible/l3_rules.json"),
            "question_count": len(questions),
            "questions": tasks,
            "observation_count": len(observations),
            "observations": observations,
        }
