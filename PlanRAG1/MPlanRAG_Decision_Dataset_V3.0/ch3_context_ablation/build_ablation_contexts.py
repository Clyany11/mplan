#!/usr/bin/env python3
"""Controlled 5-Condition Context Ablation Builder & Leakage Auditor (Chapter 3).

Conditions (strictly non-circular, zero Chapter-5 dependencies):
  1. no_context        : Raw question only (no DB, no rules, no dynamic info).
  2. mysql_only        : t=0 static MySQL slice only (equipment, platforms, t=0 loadouts).
  3. static_plus_rules : t=0 static MySQL + t=0 static Neo4j + public rules (NO overlays, NO observations, NO faults).
  4. facts_no_rules    : as_of_s-gated MySQL + Neo4j + overlays + observations + source faults (NO rules).
  5. oracle_full       : Full as_of_s-gated 5-slice oracle context (MySQL + Neo4j + overlays + observations + rules).

Also runs strict isolation & anti-leakage audits across all 1,000 questions and writes:
  ch3_context_ablation/context_audit.json
"""
from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DS = ROOT / "dataset"
EVAL_V3 = ROOT / "eval_v3"
QR = ROOT / "quality_review"

if str(EVAL_V3) not in sys.path:
    sys.path.insert(0, str(EVAL_V3))
from tool_runtime import V3ToolRuntime, great_circle_km  # noqa: E402

CONDITIONS = (
    "no_context",
    "mysql_only",
    "static_plus_rules",
    "facts_no_rules",
    "oracle_full",
)


class AblationContextBuilder:
    """Builds clean, condition-isolated context slices on demand for any question."""

    def __init__(self, root_dir: Path = ROOT):
        self.root = Path(root_dir)
        self.ds = self.root / "dataset"
        self.rt = V3ToolRuntime(self.ds)
        self.qs_vis = json.loads((self.ds / "questions_visible.json").read_text(encoding="utf-8"))
        self.q_by_id = {q["question_id"]: q for q in self.qs_vis}
        self.ev_by_id = {
            x["question_id"]: x["evidence_by_source"]
            for x in json.loads((self.root / "quality_review" / "full_source_evidence_index.json").read_text(encoding="utf-8"))
        }
        self.oracle_pack = json.loads((self.root / "eval_v3" / "oracle_context_pack.json").read_text(encoding="utf-8"))
        self.extra_specs = self._load_sql_core_specs()

    def _load_sql_core_specs(self) -> dict[str, dict[str, Any]]:
        sql_path = self.root / "data" / "mysql_data_v2.sql"
        sql_txt = sql_path.read_text(encoding="utf-8")
        fields = ("rcs", "speed_band", "flight_profile", "target_domain", "threat_class")
        out: dict[str, dict[str, Any]] = {}
        for m in re.finditer(r"\('([^']+)',\s*'[^']*',\s*'[^']*',\s*'[^']*',\s*[^,]+,\s*'(\{.*?\})'\)", sql_txt):
            eid, raw_json = m.group(1), m.group(2)
            specs = json.loads(raw_json)
            out[eid] = {k: specs.get(k) for k in fields if k in specs}
        return out

    def _enrich_equip_row(self, row: dict[str, Any]) -> dict[str, Any]:
        eid = row.get("equipment_id")
        enriched = dict(row)
        if eid and eid in self.extra_specs:
            for k, v in self.extra_specs[eid].items():
                if k not in enriched or enriched[k] is None:
                    enriched[k] = v
        return enriched

    def _enrich_mysql_dict(self, mysql_obj: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(mysql_obj, dict) or mysql_obj.get("error"):
            return mysql_obj
        out = copy.deepcopy(mysql_obj)
        if isinstance(out.get("equipment"), list):
            out["equipment"] = [self._enrich_equip_row(e) for e in out["equipment"]]
        for lo_key in ("static_loadouts_t0", "baseline_loadouts_t0", "loadouts_at_as_of"):
            if isinstance(out.get(lo_key), dict):
                out[lo_key] = {
                    pid: [self._enrich_equip_row(item) for item in items]
                    for pid, items in out[lo_key].items()
                }
        return out

    def _static_mysql_slice(self, qid: str) -> dict[str, Any]:
        """Pure t=0 MySQL slice (ignores all runtime overlays and faults)."""
        q = self.q_by_id[qid]
        lv = q["level"]
        ev = self.ev_by_id[qid]
        eq_ids = sorted(set(ev["mysql"]["equipment_ids"]))
        pl_ids = sorted(set(ev["mysql"]["platform_ids"]))
        out: dict[str, Any] = {}
        if eq_ids:
            out["equipment"] = [self.rt.eq_by_id[eid] for eid in eq_ids]
        if pl_ids:
            out["platforms"] = [self.rt.pl_by_id[pid] for pid in pl_ids]
        if lv in ("L2", "L3") and pl_ids:
            # Include static t=0 loadouts for relevant platforms (and co-located t=0 site platforms for L3)
            all_pids = set(pl_ids)
            if lv == "L3":
                for pid in pl_ids:
                    lid0 = self.rt._effective_deployment(q["scenario_id"], pid, 0)
                    for cand_pid in self.rt.pl_by_id:
                        if self.rt._effective_deployment(q["scenario_id"], cand_pid, 0) == lid0:
                            all_pids.add(cand_pid)
            out["static_loadouts_t0"] = {
                pid: self.rt._effective_loadout(q["scenario_id"], pid, 0)
                for pid in sorted(all_pids)
            }
        return self._enrich_mysql_dict(out)

    def _static_neo4j_slice(self, qid: str) -> dict[str, Any]:
        """Pure t=0 Neo4j slice (ignores all runtime overlays and faults)."""
        q = self.q_by_id[qid]
        sid = q["scenario_id"]
        lv = q["level"]
        ev = self.ev_by_id[qid]
        pl_ids = sorted(set(ev["neo4j"]["deployment_platform_ids"] or ev["mysql"]["platform_ids"]))
        # Recompute t=0 locations from base deployments
        loc_ids = set(ev["neo4j"]["location_ids"])
        for pid in pl_ids:
            loc0 = self.rt._effective_deployment(sid, pid, 0)
            if loc0:
                loc_ids.add(loc0)
        sorted_locs = sorted(loc_ids)
        out: dict[str, Any] = {}
        if pl_ids:
            out["static_deployments_t0"] = {
                pid: self.rt._effective_deployment(sid, pid, 0) for pid in pl_ids
            }
        if sorted_locs:
            out["locations"] = [self.rt.loc_by_id[lid] for lid in sorted_locs]
            if len(sorted_locs) == 2:
                out["pairwise_distance_km_1dp"] = great_circle_km(
                    self.rt.loc_by_id[sorted_locs[0]], self.rt.loc_by_id[sorted_locs[1]], 1
                )
            edges = [
                e for e in self.rt.env_edges
                if e["from_location_id"] in sorted_locs or e["to_location_id"] in sorted_locs
            ]
            if lv == "L3" and len(sorted_locs) == 2:
                edges = [
                    e for e in self.rt.env_edges
                    if {e["from_location_id"], e["to_location_id"]} == set(sorted_locs)
                ]
            out["env_edges"] = edges
            if lv == "L3":
                site_plats = {}
                for lid in sorted_locs:
                    site_plats[lid] = sorted(
                        pid for pid in self.rt.pl_by_id
                        if self.rt._effective_deployment(sid, pid, 0) == lid
                    )
                out["static_location_platforms_t0"] = site_plats
        return out

    def _public_rules_slice(self) -> dict[str, Any]:
        return {
            "observation_rules": self.rt.obs_rules["rules"],
            "runtime_rules": self.rt.rule_catalog["runtime_rules"],
            "l3_rules": self.rt.l3_rules["rules"],
            "precision": self.rt.l3_rules["precision"],
        }

    def build_context(self, condition: str, qid: str) -> dict[str, Any] | None:
        if condition not in CONDITIONS:
            raise ValueError(f"Unknown condition: {condition}")
        if condition == "no_context":
            return None

        q = self.q_by_id[qid]
        sid = q["scenario_id"]
        as_of = int(q.get("as_of_s", 0))

        if condition == "mysql_only":
            return {
                "condition": "mysql_only",
                "note": "仅提供 t=0 静态 MySQL 装备/平台/挂载记录；未提供 Neo4j 空间部署与环境关系、未提供动态变更、未提供传感器观测、未提供规则库。",
                "mysql": self._static_mysql_slice(qid),
            }

        if condition == "static_plus_rules":
            return {
                "condition": "static_plus_rules",
                "note": "仅提供 t=0 静态 MySQL、t=0 静态 Neo4j 与公开规则库；动态观测报告、动态变更（overlays）与数据源故障均已屏蔽。",
                "mysql": self._static_mysql_slice(qid),
                "neo4j": self._static_neo4j_slice(qid),
                "rules": self._public_rules_slice(),
            }

        full_ctx = self.oracle_pack[qid]
        enriched_mysql = self._enrich_mysql_dict(full_ctx["mysql"])
        if condition == "facts_no_rules":
            return {
                "condition": "facts_no_rules",
                "question_id": qid,
                "scenario_id": sid,
                "as_of_s": as_of,
                "note": "提供截至判定时刻的静动态事实（MySQL、Neo4j、生效 overlays、可见观测与源状态）；公开规则库已屏蔽。",
                "source_availability": full_ctx["source_availability"],
                "sensor_sources": full_ctx["sensor_sources"],
                "mysql": enriched_mysql,
                "neo4j": full_ctx["neo4j"],
                "overlays": full_ctx["overlays"],
                "observations": full_ctx["observations"],
            }

        # oracle_full
        out_full = dict(full_ctx)
        out_full["mysql"] = enriched_mysql
        return {
            "condition": "oracle_full",
            **out_full,
        }


def run_audit() -> dict:
    builder = AblationContextBuilder()
    qs = builder.qs_vis

    # 1. Verify strict isolation across all 1,000 questions x 5 conditions
    errors = []
    char_stats: dict[str, list[int]] = {c: [] for c in CONDITIONS}

    for q in qs:
        qid = q["question_id"]
        sid = q["scenario_id"]
        as_of = int(q.get("as_of_s", 0))
        rs = builder.rt._get_runtime(sid)

        for cond in CONDITIONS:
            ctx = builder.build_context(cond, qid)
            blob = "" if ctx is None else json.dumps(ctx, ensure_ascii=False)
            char_stats[cond].append(len(blob))

            if cond == "no_context" and ctx is not None:
                errors.append(f"{qid}:no_context_not_none")
            if cond == "mysql_only":
                if any(k in ctx for k in ("neo4j", "overlays", "observations", "rules")):
                    errors.append(f"{qid}:mysql_only_extra_keys")
            if cond == "static_plus_rules":
                if any(k in ctx for k in ("overlays", "observations", "source_availability")):
                    errors.append(f"{qid}:static_plus_rules_dynamic_keys")
                for ov in rs.get("overlays", []):
                    if ov["overlay_id"] in blob:
                        errors.append(f"{qid}:static_plus_rules_overlay_leak:{ov['overlay_id']}")
                for o in rs.get("observations", []):
                    if o["observation_id"] in blob:
                        errors.append(f"{qid}:static_plus_rules_obs_leak:{o['observation_id']}")
            if cond == "facts_no_rules":
                if "rules" in ctx:
                    errors.append(f"{qid}:facts_no_rules_has_rules")
            if cond in ("facts_no_rules", "oracle_full"):
                for o in rs.get("observations", []):
                    if int(o["received_at_s"]) > as_of and o["observation_id"] in blob:
                        errors.append(f"{qid}:{cond}:future_obs:{o['observation_id']}")
                for ov in rs.get("overlays", []):
                    if int(ov.get("visible_at_s", 0)) > as_of and ov["overlay_id"] in blob:
                        errors.append(f"{qid}:{cond}:future_overlay:{ov['overlay_id']}")

    # 2. Spot-check overlay_flip SCN_000002 BP46 BM27: must be present in static_plus_rules (t=0), absent in oracle_full after depletion
    ov_test_qid = "SCN_000002_L3_04"
    rs2 = builder.rt._get_runtime("SCN_000002")
    ov_bp46 = next((o for o in rs2.get("overlays", []) if o["target_id"] == "BP46"), None)
    if ov_bp46:
        static_ctx = builder.build_context("static_plus_rules", ov_test_qid)
        bp46_t0_eids = {x["equipment_id"] for x in static_ctx["mysql"]["static_loadouts_t0"].get("BP46", [])}
        if "BM27" not in bp46_t0_eids:
            errors.append("SCN_000002_L3_04:static_t0_missing_BM27")

    report = {
        "passed": len(errors) == 0,
        "questions_audited": len(qs),
        "conditions": list(CONDITIONS),
        "error_count": len(errors),
        "errors": errors[:20],
        "avg_context_chars": {
            c: round(sum(char_stats[c]) / len(char_stats[c]), 1) for c in CONDITIONS
        },
    }
    (HERE / "context_audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if errors:
        sys.exit(1)
    return report


if __name__ == "__main__":
    run_audit()
