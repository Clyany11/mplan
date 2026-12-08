#!/usr/bin/env python3
"""Prepare debiased, non-circular Chapter-3 evaluation inputs for MPlanRAG V3.0.

Generates:
1. eval_v3/questions_debiased.json    (1,000 questions, level stripped, unified 9-tool pool)
2. eval_v3/stratified_subset_200.json (20 scenarios x 10 = 200 questions, exact Red/Blue & archetype balance + 12 flip pairs)
3. eval_v3/oracle_context_pack.json   (1,000 questions, full as_of_s-gated evidence & rules, zero answer/future leaks)
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from tool_runtime import ALL_9_TOOLS, V3ToolRuntime

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DS = ROOT / "dataset"


def main():
    rt = V3ToolRuntime(DS)
    qs_vis = json.loads((DS / "questions_visible.json").read_text(encoding="utf-8"))
    scn_idx = json.loads((DS / "scenario_index.json").read_text(encoding="utf-8"))
    ev_idx = json.loads((ROOT / "quality_review" / "full_source_evidence_index.json").read_text(encoding="utf-8"))
    flips = json.loads((DS / "temporal_flip_pairs.json").read_text(encoding="utf-8"))

    ev_by_id = {x["question_id"]: x for x in ev_idx}
    flip_by_scn = {f["scenario_id"]: f for f in flips}

    # 1. Debiased 1,000 questions (no level, unified 9 tools)
    debiased = []
    for q in qs_vis:
        debiased.append({
            "question_id": q["question_id"],
            "scenario_id": q["scenario_id"],
            "question": q["question"],
            "allowed_tools": list(ALL_9_TOOLS),
        })
    (HERE / "questions_debiased.json").write_text(
        json.dumps(debiased, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 2. Stratified 20-scenario (200-question) subset: deterministic hash pick per (archetype, faction)
    quotas = {
        ("obs_flip", "红方"): 2, ("obs_flip", "蓝方"): 2,
        ("overlay_flip", "红方"): 2, ("overlay_flip", "蓝方"): 2,
        ("fault_flip", "红方"): 2, ("fault_flip", "蓝方"): 2,
        ("five_wave", "红方"): 4, ("five_wave", "蓝方"): 4,
    }
    selected_sids = []
    for (arch, fac), k in sorted(quotas.items()):
        pool = [x["scenario_id"] for x in scn_idx if x["archetype"] == arch and x["defense_faction"] == fac]
        pool.sort(key=lambda s: hashlib.sha256(f"v3-strat-200:{s}".encode()).hexdigest())
        selected_sids.extend(pool[:k])
    selected_sid_set = set(selected_sids)
    assert len(selected_sid_set) == 20

    subset_200 = [q for q in debiased if q["scenario_id"] in selected_sid_set]
    subset_levels = Counter(q["level"] for q in qs_vis if q["scenario_id"] in selected_sid_set)
    subset_flips = [f for f in flips if f["scenario_id"] in selected_sid_set]
    assert len(subset_200) == 200 and dict(subset_levels) == {"L1": 40, "L2": 60, "L3": 100}
    assert len(subset_flips) == 12
    (HERE / "stratified_subset_200.json").write_text(
        json.dumps(subset_200, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 3. Oracle-Context Pack (zero retrieval error probe, strictly gated at as_of_s)
    oracle_pack = {}
    leak_errors = []
    for q in qs_vis:
        qid = q["question_id"]
        sid = q["scenario_id"]
        lv = q["level"]
        as_of = int(q.get("as_of_s", 0))
        ev = ev_by_id[qid]["evidence_by_source"]
        rs = rt._get_runtime(sid)

        # Check db source availability at as_of_s
        src_status = rt.execute(
            "scenario.source_status_lookup", {"as_of_s": as_of},
            scenario_id=sid, max_as_of_s=as_of, question_id=qid,
        )
        db_avail = {k: v["available"] for k, v in src_status["db_sources"].items()}

        ctx: dict = {
            "question_id": qid,
            "scenario_id": sid,
            "as_of_s": as_of,
            "source_availability": src_status["db_sources"],
            "sensor_sources": src_status["sensor_sources"],
            "mysql": {},
            "neo4j": {},
            "overlays": [],
            "observations": [],
            "rules": {},
        }

        if db_avail["mysql"]:
            eq_ids = sorted(set(ev["mysql"]["equipment_ids"]))
            pl_ids = sorted(set(ev["mysql"]["platform_ids"]))
            if eq_ids:
                ctx["mysql"]["equipment"] = [rt.eq_by_id[eid] for eid in eq_ids]
            if pl_ids:
                ctx["mysql"]["platforms"] = [rt.pl_by_id[pid] for pid in pl_ids]
            # Provide effective loadouts for relevant platforms (exclude pure L1)
            if lv in ("L2", "L3") and pl_ids:
                if lv == "L2" and q["source_task_kind"] == "时点前后部署与挂载变更核查":
                    ctx["mysql"]["baseline_loadouts_t0"] = {
                        pid: rt._effective_loadout(sid, pid, 0) for pid in pl_ids
                    }
                ctx["mysql"]["loadouts_at_as_of"] = {
                    pid: rt._effective_loadout(sid, pid, as_of) for pid in pl_ids
                }
        else:
            ctx["mysql"] = {"error": "SOURCE_UNAVAILABLE"}

        if db_avail["neo4j"]:
            pl_ids = sorted(set(ev["neo4j"]["deployment_platform_ids"] or ev["mysql"]["platform_ids"]))
            loc_ids = sorted(set(ev["neo4j"]["location_ids"]))
            if pl_ids:
                if lv == "L2" and q["source_task_kind"] == "时点前后部署与挂载变更核查":
                    ctx["neo4j"]["baseline_deployments_t0"] = {
                        pid: rt._effective_deployment(sid, pid, 0) for pid in pl_ids
                    }
                ctx["neo4j"]["deployments_at_as_of"] = {
                    pid: rt._effective_deployment(sid, pid, as_of) for pid in pl_ids
                }
            if loc_ids:
                ctx["neo4j"]["locations"] = [rt.loc_by_id[lid] for lid in loc_ids]
                # Include distance if 2 locations (L2/L3)
                if len(loc_ids) == 2:
                    from tool_runtime import great_circle_km
                    ctx["neo4j"]["pairwise_distance_km_1dp"] = great_circle_km(
                        rt.loc_by_id[loc_ids[0]], rt.loc_by_id[loc_ids[1]], 1
                    )
                edges = [
                    e for e in rt.env_edges
                    if e["from_location_id"] in loc_ids or e["to_location_id"] in loc_ids
                ]
                if lv == "L3" and len(loc_ids) == 2:
                    edges = [
                        e for e in rt.env_edges
                        if {e["from_location_id"], e["to_location_id"]} == set(loc_ids)
                    ]
                ctx["neo4j"]["env_edges"] = edges
                # For L3, include same-site platforms for R19 collaborative check
                if lv == "L3":
                    site_plats = {}
                    for lid in loc_ids:
                        res_lp = rt.execute(
                            "neo4j.location_platforms_lookup", {"location_id": lid, "as_of_s": as_of},
                            scenario_id=sid, max_as_of_s=as_of, question_id=qid,
                        )
                        site_plats[lid] = [p["platform_id"] for p in res_lp.get("platforms", [])]
                        if db_avail["mysql"]:
                            for pid_co in site_plats[lid]:
                                ctx["mysql"].setdefault("loadouts_at_as_of", {})
                                if pid_co not in ctx["mysql"]["loadouts_at_as_of"]:
                                    ctx["mysql"]["loadouts_at_as_of"][pid_co] = rt._effective_loadout(sid, pid_co, as_of)
                    ctx["neo4j"]["location_platforms_at_as_of"] = site_plats
        else:
            ctx["neo4j"] = {"error": "SOURCE_UNAVAILABLE"}

        # Visible overlays only
        ctx["overlays"] = [
            ov for ov in rs.get("overlays", [])
            if ov["overlay_id"] in set(ev["overlays"]) and int(ov.get("visible_at_s", 0)) <= as_of
        ]

        # Visible observations for L3 track_id
        if lv == "L3":
            trk = q["task_parameters"]["track_id"]
            obs_res = rt.execute(
                "scenario.observation_lookup", {"track_id": trk, "as_of_s": as_of},
                scenario_id=sid, max_as_of_s=as_of, question_id=qid,
            )
            ctx["observations"] = obs_res["observations"]

        if db_avail["rules"]:
            if lv == "L3":
                ctx["rules"] = {
                    "observation_rules": rt.obs_rules["rules"],
                    "runtime_rules": rt.rule_catalog["runtime_rules"],
                    "l3_rules": rt.l3_rules["rules"],
                    "precision": rt.l3_rules["precision"],
                }
        else:
            ctx["rules"] = {"error": "SOURCE_UNAVAILABLE"}

        # Anti-leakage verification on packed context
        blob = json.dumps(ctx, ensure_ascii=False)
        for o in rs.get("observations", []):
            if int(o["received_at_s"]) > as_of and o["observation_id"] in blob:
                leak_errors.append(f"{qid}:future_obs:{o['observation_id']}")
        for ov in rs.get("overlays", []):
            if int(ov.get("visible_at_s", 0)) > as_of and ov["overlay_id"] in blob:
                leak_errors.append(f"{qid}:future_overlay:{ov['overlay_id']}")

        oracle_pack[qid] = ctx

    assert not leak_errors, f"Anti-leakage check failed: {leak_errors[:5]}"
    (HERE / "oracle_context_pack.json").write_text(
        json.dumps(oracle_pack, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    summary = {
        "questions_debiased": len(debiased),
        "level_field_present": any("level" in q for q in debiased),
        "stratified_subset_200": {
            "count": len(subset_200),
            "scenarios": len(selected_sid_set),
            "levels": dict(subset_levels),
            "flip_pairs": len(subset_flips),
        },
        "oracle_context_pack": len(oracle_pack),
        "future_leak_errors": len(leak_errors),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
