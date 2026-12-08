#!/usr/bin/env python3
"""RQ1 Audit for MPlanRAG Decision Dataset V3.0.

Produces:
1. quality_review/full_source_evidence_index.json  (1,000 items, full multi-source provenance & resolution check)
2. quality_review/l3_structured_gold.json          (500 items, structured L3 decision truth cross-checked vs gold_hidden.json)
3. quality_review/rq1_audit_report.json            (public-text fidelity, provenance closure, 4-type causal perturbations)
"""
from __future__ import annotations

import copy
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DS = ROOT / "dataset"
V24_ROOT = ROOT.parent / "MPlanRAG_Decision_Dataset_V2.4"
sys.path.insert(0, str(V24_ROOT))

import independent_verify as iv24  # noqa: E402


def resolve_check(ev: dict, kb_sets: dict, rs_sets: dict, rule_ids: set[str]) -> list[str]:
    errs = []
    for eid in ev["mysql"]["equipment_ids"]:
        if eid not in kb_sets["equipment"]:
            errs.append(f"unresolved_equip:{eid}")
    for pid in ev["mysql"]["platform_ids"]:
        if pid not in kb_sets["platforms"]:
            errs.append(f"unresolved_plat:{pid}")
    for mr in ev["mysql"]["mount_refs"]:
        if mr not in kb_sets["mounts"] and mr not in rs_sets["overlay_mounts"]:
            errs.append(f"unresolved_mount:{mr}")
    for lid in ev["neo4j"]["location_ids"]:
        if lid not in kb_sets["locations"]:
            errs.append(f"unresolved_loc:{lid}")
    for pid in ev["neo4j"]["deployment_platform_ids"]:
        if pid not in kb_sets["platforms"]:
            errs.append(f"unresolved_dep_plat:{pid}")
    for edge in ev["neo4j"]["env_edges"]:
        if edge not in kb_sets["env_edges"]:
            errs.append(f"unresolved_env_edge:{edge}")
    for oid in ev["overlays"]:
        if oid not in rs_sets["visible_overlays"]:
            errs.append(f"unresolved_or_future_overlay:{oid}")
    for obs_id in ev["observations"]:
        if obs_id not in rs_sets["visible_observations"]:
            errs.append(f"unresolved_or_future_obs:{obs_id}")
    for rid in ev["rules"]:
        if rid not in rule_ids:
            errs.append(f"unresolved_rule:{rid}")
    return errs


def main():
    solver = iv24.ReferenceSolver()
    qs = json.loads((DS / "questions_visible.json").read_text(encoding="utf-8"))
    pub_qs = json.loads((DS / "agent_visible" / "questions.json").read_text(encoding="utf-8"))
    golds = json.loads((DS / "gold_hidden.json").read_text(encoding="utf-8"))
    kb = json.loads((DS / "kb_snapshot.json").read_text(encoding="utf-8"))

    g_by_id = {g["question_id"]: g for g in golds}
    pub_by_id = {q["question_id"]: q for q in pub_qs}
    eq_by_id = {e["equipment_id"]: e for e in kb["equipment"]}
    pl_by_id = {p["platform_id"]: p for p in kb["platforms"]}
    loc_by_id = {l["location_id"]: l for l in kb["locations"]}

    rule_ids = {r["id"] for r in json.loads((DS / "agent_visible" / "observation_rules.json").read_text(encoding="utf-8"))["rules"]}
    rule_ids.update(r["rule_id"] for r in json.loads((DS / "agent_visible" / "l3_rules.json").read_text(encoding="utf-8"))["rules"])
    rule_ids.update(r["rule_id"] for r in json.loads((DS / "agent_visible" / "rule_catalog.json").read_text(encoding="utf-8"))["runtime_rules"])

    kb_sets = {
        "equipment": set(eq_by_id),
        "platforms": set(pl_by_id),
        "locations": set(loc_by_id),
        "mounts": {f"{m['platform_id']}->{m['equipment_id']}" for m in kb["loadouts"]},
        "env_edges": {f"{e['rel_type']}:{e['from_location_id']}->{e['to_location_id']}" for e in kb["env_edges"]},
    }

    scenes, runtimes = {}, {}
    for item in json.loads((DS / "scenario_index.json").read_text(encoding="utf-8")):
        sid = item["scenario_id"]
        scenes[sid] = json.loads((DS / "scenarios" / sid / "scenario_public.json").read_text(encoding="utf-8"))
        runtimes[sid] = json.loads((DS / "scenarios" / sid / "runtime_state.json").read_text(encoding="utf-8"))

    full_evidence_index = []
    l3_structured_gold = []
    fidelity_failures = []
    resolution_failures = []
    l3_crosscheck_failures = []

    for q in qs:
        qid = q["question_id"]
        sid = q["scenario_id"]
        lv = q["level"]
        as_of = int(q.get("as_of_s", 0))
        tp = q["task_parameters"]
        g = g_by_id[qid]
        pub_txt = pub_by_id[qid]["question"]
        sc = scenes[sid]
        rs = runtimes[sid]
        overlays = rs.get("overlays", [])

        # 1. Public-text parameter fidelity check (strictly on agent_visible text)
        if lv == "L1":
            for eid in tp["equipment_ids"]:
                if eq_by_id[eid]["equipment_name"] not in pub_txt and eid not in pub_txt:
                    fidelity_failures.append({"question_id": qid, "field": "equipment", "value": eid})
            if "range_threshold_km" in tp:
                v = tp["range_threshold_km"]
                if f"{v:g}" not in pub_txt and str(int(v)) not in pub_txt:
                    fidelity_failures.append({"question_id": qid, "field": "range_threshold_km", "value": v})
        elif lv == "L2":
            for k in ("platform_id", "platform_a_id", "platform_b_id", "attacker_id", "defender_id"):
                if k in tp:
                    pid = tp[k]
                    if pid not in pub_txt and pl_by_id[pid]["platform_name"] not in pub_txt:
                        fidelity_failures.append({"question_id": qid, "field": k, "value": pid})
            for k in ("location_id", "location_a_id", "location_b_id"):
                if k in tp:
                    lid = tp[k]
                    if lid not in pub_txt and loc_by_id[lid]["location_name"] not in pub_txt:
                        fidelity_failures.append({"question_id": qid, "field": k, "value": lid})
            if q["source_task_kind"] == "时点前后部署与挂载变更核查" and f"T0+{as_of}" not in pub_txt:
                fidelity_failures.append({"question_id": qid, "field": "as_of_s", "value": as_of})
        else:
            wave = next(w for w in sc["strike_waves"] if w["question_id"] == qid)
            if tp["track_id"] not in pub_txt:
                fidelity_failures.append({"question_id": qid, "field": "track_id", "value": tp["track_id"]})
            if f"T0+{as_of}" not in pub_txt:
                fidelity_failures.append({"question_id": qid, "field": "as_of_s", "value": as_of})
            if wave["launcher_platform_name"] not in pub_txt and wave["launcher_platform_id"] not in pub_txt:
                fidelity_failures.append({"question_id": qid, "field": "launcher", "value": wave["launcher_platform_id"]})
            if wave["defense_platform_name"] not in pub_txt and wave["defense_platform_id"] not in pub_txt:
                fidelity_failures.append({"question_id": qid, "field": "defender", "value": wave["defense_platform_id"]})
            d = wave["engagement_range_km"]
            if f"{d:g}" not in pub_txt and str(int(d)) not in pub_txt and f"{d:.6f}" not in pub_txt:
                fidelity_failures.append({"question_id": qid, "field": "engagement_range_km", "value": d})
            if "counterfactual_range_km" in tp:
                cd = tp["counterfactual_range_km"]
                if f"{cd:.6f}" not in pub_txt and f"{cd:g}" not in pub_txt:
                    fidelity_failures.append({"question_id": qid, "field": "counterfactual_range_km", "value": cd})

        # 2. Solve read-only & extract full multi-source provenance
        sq = copy.deepcopy(q)
        sq["task_kind"] = q["source_task_kind"]
        if lv == "L3":
            sq["level"] = "L4"
        solved = solver.solve(sq, sc, rs)

        ev = {
            "mysql": {"equipment_ids": [], "platform_ids": [], "mount_refs": []},
            "neo4j": {"location_ids": [], "deployment_platform_ids": [], "env_edges": []},
            "overlays": [],
            "observations": [],
            "rules": list(g.get("rule_refs", [])),
        }

        overlay_mounts = set()
        for ov in overlays:
            if int(ov.get("visible_at_s", 0)) <= as_of and ov.get("kind") == "loadout":
                pid_ov = ov.get("target_id")
                for ch in (ov.get("changes") or {}).get("replace", []) + (ov.get("changes") or {}).get("add", []):
                    if ch.get("equip_id"):
                        overlay_mounts.add(f"{pid_ov}->{ch['equip_id']}")

        rs_sets = {
            "visible_overlays": {ov["overlay_id"] for ov in overlays if int(ov.get("visible_at_s", 0)) <= as_of},
            "visible_observations": {o["observation_id"] for o in rs.get("observations", []) if int(o["received_at_s"]) <= as_of},
            "overlay_mounts": overlay_mounts,
        }

        if lv == "L1":
            ev["mysql"]["equipment_ids"] = sorted(tp["equipment_ids"])
        elif lv == "L2":
            stk = q["source_task_kind"]
            if stk == "部署位置与距离核查":
                a, b = tp["attacker_id"], tp["defender_id"]
                ev["mysql"]["platform_ids"] = sorted([a, b])
                ev["neo4j"]["deployment_platform_ids"] = sorted([a, b])
                ev["neo4j"]["location_ids"] = sorted({solved["attacker_location_id"], solved["defender_location_id"]})
                ev["overlays"] = sorted({
                    ov["overlay_id"] for ov in overlays
                    if int(ov.get("visible_at_s", 0)) <= as_of and ov.get("target_id") in {a, b}
                })
            elif stk == "双平台挂载交集与共址核查":
                a, b = tp["platform_a_id"], tp["platform_b_id"]
                ev["mysql"]["platform_ids"] = sorted([a, b])
                ev["neo4j"]["deployment_platform_ids"] = sorted([a, b])
                locs, eqs, mrefs = set(), set(), set()
                for pid in (a, b):
                    locs.add(solver._effective_deployment(pid, overlays, as_of))
                    for m in solver._effective_loadout(pid, overlays, as_of):
                        eqs.add(m["equip_id"])
                        mrefs.add(f"{pid}->{m['equip_id']}")
                ev["neo4j"]["location_ids"] = sorted(locs)
                ev["mysql"]["equipment_ids"] = sorted(eqs)
                ev["mysql"]["mount_refs"] = sorted(mrefs)
                ev["overlays"] = sorted({
                    ov["overlay_id"] for ov in overlays
                    if int(ov.get("visible_at_s", 0)) <= as_of and ov.get("target_id") in {a, b}
                })
            elif stk == "双地点联合防空覆盖与距离核查":
                la, lb = tp["location_a_id"], tp["location_b_id"]
                plats = sorted(set(solved["location_a_platform_ids"]) | set(solved["location_b_platform_ids"]))
                eqs, mrefs = set(), set()
                for pid in plats:
                    for m in solver._effective_loadout(pid, overlays, as_of):
                        eqs.add(m["equip_id"])
                        mrefs.add(f"{pid}->{m['equip_id']}")
                ev["neo4j"]["location_ids"] = sorted([la, lb])
                ev["neo4j"]["deployment_platform_ids"] = plats
                ev["mysql"]["platform_ids"] = plats
                ev["mysql"]["equipment_ids"] = sorted(eqs)
                ev["mysql"]["mount_refs"] = sorted(mrefs)
                ev["overlays"] = sorted({
                    ov["overlay_id"] for ov in overlays
                    if int(ov.get("visible_at_s", 0)) <= as_of and (ov.get("target_id") in set(plats) or ov.get("target_id") in {la, lb})
                })
            elif stk == "时点前后部署与挂载变更核查":
                pid = tp["platform_id"]
                eqs, mrefs = set(), set()
                for t_chk in (int(tp.get("baseline_time_s", 0)), as_of):
                    for m in solver._effective_loadout(pid, overlays, t_chk):
                        eqs.add(m["equip_id"])
                        mrefs.add(f"{pid}->{m['equip_id']}")
                ev["mysql"]["platform_ids"] = [pid]
                ev["mysql"]["equipment_ids"] = sorted(eqs)
                ev["mysql"]["mount_refs"] = sorted(mrefs)
                ev["neo4j"]["deployment_platform_ids"] = [pid]
                ev["neo4j"]["location_ids"] = sorted({solved["baseline_location_id"], solved["current_location_id"]})
                ev["overlays"] = sorted({
                    ov["overlay_id"] for ov in overlays
                    if int(ov.get("visible_at_s", 0)) <= as_of and ov.get("target_id") == pid
                })
            elif stk == "区域环境约束与部署核查":
                lid = tp["location_id"]
                plats = sorted(solved["platform_ids"])
                ev["neo4j"]["location_ids"] = [lid]
                ev["neo4j"]["deployment_platform_ids"] = plats
                ev["neo4j"]["env_edges"] = sorted({
                    f"{e['rel_type']}:{e['from_location_id']}->{e['to_location_id']}" for e in solved["environment_links"]
                })
                ev["mysql"]["platform_ids"] = plats
                ev["overlays"] = sorted({
                    ov["overlay_id"] for ov in overlays
                    if int(ov.get("visible_at_s", 0)) <= as_of and (ov.get("target_id") in set(plats) or ov.get("target_id") == lid)
                })
        else:
            wave = next(w for w in sc["strike_waves"] if w["question_id"] == qid)
            obs_snap = iv24.observation_snapshot(rs, tp["track_id"], as_of)
            ev["observations"] = sorted(obs_snap["observation_ids"])
            attacker, defender = wave["launcher_platform_id"], wave["defense_platform_id"]
            plats_used = {attacker, defender}
            eqs_used = set()
            mrefs_used = set()
            dep_plats = set()
            locs_used = set()
            env_used = set()

            if obs_snap["status"] == "CONFIRMED" and solved.get("insufficient_reason") != "数据源故障":
                tid_eq = obs_snap["equipment_id"]
                eqs_used.add(tid_eq)
                mrefs_used.add(f"{attacker}->{tid_eq}")
                dep_plats.update([attacker, defender])
                for aud in solved.get("candidate_audit", []):
                    plats_used.add(aud["platform_id"])
                    dep_plats.add(aud["platform_id"])
                    eqs_used.add(aud["equipment_id"])
                    mrefs_used.add(f"{aud['platform_id']}->{aud['equipment_id']}")
                if solved.get("decision_status") != "威胁不可拦截":
                    dep_a = solver._effective_deployment(attacker, overlays, as_of)
                    dep_d = solver._effective_deployment(defender, overlays, as_of)
                    locs_used.update([dep_a, dep_d])
                    pair = {dep_a, dep_d}
                    for edge in solver.store.env_edges:
                        if {edge["from_location"], edge["to_location"]} == pair:
                            env_used.add(f"{edge['rel_type']}:{edge['from_location']}->{edge['to_location']}")

            ev["mysql"]["platform_ids"] = sorted(plats_used)
            ev["mysql"]["equipment_ids"] = sorted(eqs_used)
            ev["mysql"]["mount_refs"] = sorted(mrefs_used)
            ev["neo4j"]["deployment_platform_ids"] = sorted(dep_plats)
            ev["neo4j"]["location_ids"] = sorted(locs_used)
            ev["neo4j"]["env_edges"] = sorted(env_used)
            ev["overlays"] = sorted({
                ov["overlay_id"] for ov in overlays
                if int(ov.get("visible_at_s", 0)) <= as_of
                and (ov.get("target_id") in plats_used or ov.get("kind") == "deployment")
            })

            # Structured L3 gold
            is_cf = (q["source_task_kind"] == "距离反事实与规则重算")
            cf_dec = solved.get("counterfactual_decision") or {}
            if obs_snap["status"] != "CONFIRMED" or solved.get("insufficient_reason") == "数据源故障":
                cf_status = solved["decision_status"] if is_cf else None
                cf_winner = None
                dec_chg = False if is_cf else None
            else:
                cf_status = cf_dec.get("decision_status") if is_cf else None
                cf_winner = cf_dec.get("unique_candidate_id") if is_cf else None
                dec_chg = bool(solved.get("decision_changed")) if is_cf else None

            if g.get("sensor_evidence", {}).get("status") != obs_snap["status"]:
                l3_crosscheck_failures.append({"question_id": qid, "err": "sensor_status_mismatch"})

            l3_structured_gold.append({
                "question_id": qid,
                "scenario_id": sid,
                "task_kind": q["task_kind"],
                "source_task_kind": q["source_task_kind"],
                "as_of_s": as_of,
                "track_id": tp["track_id"],
                "observation_status": obs_snap["status"],
                "decision_status": solved["decision_status"],
                "unique_candidate_id": solved.get("unique_candidate_id"),
                "ambiguous_candidate_ids": solved.get("ambiguous_candidate_ids", []),
                "insufficient_reason": solved.get("insufficient_reason"),
                "decision_platform_id": solved.get("decision_platform_id"),
                "recommend_dual_salvo": bool(solved.get("recommend_dual_salvo", False)),
                "triggered_rules": list(dict.fromkeys(g.get("rule_refs", []))),
                "used_neighbor_assist": bool(solved.get("collaborative_fallback", False)),
                "is_counterfactual": is_cf,
                "counterfactual_range_km": tp.get("counterfactual_range_km"),
                "counterfactual_status": cf_status,
                "counterfactual_winner_id": cf_winner,
                "decision_changed": dec_chg,
                "temporal_pair_id": g.get("temporal_pair_id"),
                "temporal_role": g.get("temporal_role"),
            })

        res_errs = resolve_check(ev, kb_sets, rs_sets, rule_ids)
        if res_errs:
            resolution_failures.append({"question_id": qid, "errors": res_errs})

        # Count distinct source types actually used
        src_cats = []
        if any(ev["mysql"].values()):
            src_cats.append("mysql")
        if any(ev["neo4j"].values()):
            src_cats.append("neo4j")
        if ev["overlays"]:
            src_cats.append("overlays")
        if ev["observations"]:
            src_cats.append("observations")
        if ev["rules"]:
            src_cats.append("rules")

        total_ev_items = (
            len(ev["mysql"]["equipment_ids"])
            + len(ev["mysql"]["mount_refs"])
            + len(ev["neo4j"]["deployment_platform_ids"])
            + len(ev["neo4j"]["location_ids"])
            + len(ev["neo4j"]["env_edges"])
            + len(ev["overlays"])
            + len(ev["observations"])
        )

        full_evidence_index.append({
            "question_id": qid,
            "scenario_id": sid,
            "level": lv,
            "task_kind": q["task_kind"],
            "as_of_s": as_of,
            "active_source_categories": src_cats,
            "total_evidence_items": total_ev_items,
            "evidence_by_source": ev,
        })

    # 3. Counterfactual Causal Perturbation Audit on L3 (Pure Deterministic Rules, No LLM)
    p1_total = p1_pass = 0
    p2_total = p2_pass = 0
    p3_total = p3_pass = 0
    p4_total = p4_pass = 0
    perturbation_failures = []

    for q in qs:
        if q["level"] != "L3":
            continue
        qid = q["question_id"]
        sid = q["scenario_id"]
        as_of = int(q["as_of_s"])
        trk = q["task_parameters"]["track_id"]
        sc = scenes[sid]
        rs = runtimes[sid]
        sq = copy.deepcopy(q)
        sq["task_kind"] = q["source_task_kind"]
        sq["level"] = "L4"

        orig = solver.solve(sq, sc, rs)
        obs_snap = iv24.observation_snapshot(rs, trk, as_of)

        # Only run P1/P2/P3 when original obs is CONFIRMED and no pre-existing source fault
        if obs_snap["status"] == "CONFIRMED" and orig.get("insufficient_reason") != "数据源故障":
            elig = [
                o for o in rs.get("observations", [])
                if o["track_id"] == trk and int(o["received_at_s"]) <= as_of
                and o["report_quality"] == "有效" and o["source_status_at_receipt"] == "可用"
            ]
            elig.sort(key=lambda o: (int(o["observed_at_s"]), int(o["received_at_s"]), o["observation_id"]))

            # P1: delay all observations except the first independence group -> 1 independent source
            p1_total += 1
            rs1 = copy.deepcopy(rs)
            keep_group = elig[0]["independence_group"]
            for o in rs1["observations"]:
                if o["track_id"] == trk and int(o["received_at_s"]) <= as_of and o["independence_group"] != keep_group:
                    o["received_at_s"] = as_of + 100
            r1 = solver.solve(sq, sc, rs1)
            if r1.get("decision_status") == "证据不足" and r1.get("insufficient_reason") == "观测独立来源不足":
                p1_pass += 1
            else:
                perturbation_failures.append({"type": "P1_delay_obs", "question_id": qid, "got": r1.get("decision_status"), "reason": r1.get("insufficient_reason")})

            # P2: inject zone conflict in the second independence group
            other_groups = [o for o in elig if o["independence_group"] != keep_group]
            if other_groups:
                p2_total += 1
                rs2 = copy.deepcopy(rs)
                target_obs_id = other_groups[0]["observation_id"]
                for o in rs2["observations"]:
                    if o["observation_id"] == target_obs_id:
                        o["reported_zone_id"] = "LOC-PERTURB-CONFLICT"
                r2 = solver.solve(sq, sc, rs2)
                if r2.get("decision_status") == "证据不足" and r2.get("insufficient_reason") == "观测报告冲突":
                    p2_pass += 1
                else:
                    perturbation_failures.append({"type": "P2_inject_conflict", "question_id": qid, "got": r2.get("decision_status"), "reason": r2.get("insufficient_reason")})

            # P3: inject neo4j source fault at as_of_s
            p3_total += 1
            rs3 = copy.deepcopy(rs)
            rs3.setdefault("source_availability", []).append({
                "source": "neo4j",
                "from_s": max(0, as_of - 60),
                "until_s": as_of + 60,
                "reason": "RQ1反事实扰动注入",
                "question_id": qid,
            })
            r3 = solver.solve(sq, sc, rs3)
            if r3.get("decision_status") == "证据不足" and r3.get("insufficient_reason") == "数据源故障":
                p3_pass += 1
            else:
                perturbation_failures.append({"type": "P3_source_fault", "question_id": qid, "got": r3.get("decision_status"), "reason": r3.get("insufficient_reason")})

        # P4: deplete unique winner on decision_platform_id
        if orig.get("decision_status") == "唯一最优候选":
            p4_total += 1
            win_pid = orig["decision_platform_id"]
            win_eid = orig["unique_candidate_id"]
            rs4 = copy.deepcopy(rs)
            max_seq = max((int(o.get("change_seq", 0)) for o in rs4.get("overlays", [])), default=0)
            rs4.setdefault("overlays", []).append({
                "overlay_id": f"PERTURB-DEPLETE-{qid}",
                "kind": "loadout",
                "target_id": win_pid,
                "changes": {"replace": [{"equip_id": win_eid, "quantity": 0}]},
                "visible_at_s": max(0, as_of - 10),
                "change_seq": max_seq + 1,
            })
            r4 = solver.solve(sq, sc, rs4)
            if not (r4.get("decision_status") == "唯一最优候选" and r4.get("unique_candidate_id") == win_eid):
                p4_pass += 1
            else:
                perturbation_failures.append({"type": "P4_deplete_winner", "question_id": qid, "got": r4.get("unique_candidate_id")})

    (HERE / "full_source_evidence_index.json").write_text(
        json.dumps(full_evidence_index, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (HERE / "l3_structured_gold.json").write_text(
        json.dumps(l3_structured_gold, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    report = {
        "dataset_version": "3.0.0",
        "total_questions": len(qs),
        "public_text_fidelity": {
            "passed": len(fidelity_failures) == 0,
            "checked": len(qs),
            "failure_count": len(fidelity_failures),
            "failures": fidelity_failures[:20],
        },
        "full_source_provenance_resolution": {
            "passed": len(resolution_failures) == 0,
            "checked": len(full_evidence_index),
            "failure_count": len(resolution_failures),
            "failures": resolution_failures[:20],
            "level_avg_evidence_items": {
                lv: round(
                    sum(x["total_evidence_items"] for x in full_evidence_index if x["level"] == lv)
                    / sum(1 for x in full_evidence_index if x["level"] == lv),
                    2,
                )
                for lv in ("L1", "L2", "L3")
            },
        },
        "l3_structured_gold_crosscheck": {
            "passed": len(l3_crosscheck_failures) == 0,
            "checked": len(l3_structured_gold),
            "decision_status_counts": dict(Counter(x["decision_status"] for x in l3_structured_gold)),
            "failures": l3_crosscheck_failures[:20],
        },
        "counterfactual_causal_perturbations": {
            "P1_delay_obs": {"tested": p1_total, "flipped_as_expected": p1_pass, "rate": round(p1_pass / p1_total, 4) if p1_total else 0.0},
            "P2_inject_conflict": {"tested": p2_total, "flipped_as_expected": p2_pass, "rate": round(p2_pass / p2_total, 4) if p2_total else 0.0},
            "P3_source_fault": {"tested": p3_total, "flipped_as_expected": p3_pass, "rate": round(p3_pass / p3_total, 4) if p3_total else 0.0},
            "P4_deplete_winner": {"tested": p4_total, "flipped_as_expected": p4_pass, "rate": round(p4_pass / p4_total, 4) if p4_total else 0.0},
            "all_passed": len(perturbation_failures) == 0,
            "failure_count": len(perturbation_failures),
            "failures": perturbation_failures[:20],
        },
    }
    (HERE / "rq1_audit_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({
        "fidelity_failures": len(fidelity_failures),
        "resolution_failures": len(resolution_failures),
        "l3_crosscheck_failures": len(l3_crosscheck_failures),
        "perturbations": report["counterfactual_causal_perturbations"],
        "level_avg_evidence_items": report["full_source_provenance_resolution"]["level_avg_evidence_items"],
    }, ensure_ascii=False, indent=2))
    if fidelity_failures or resolution_failures or l3_crosscheck_failures or perturbation_failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
