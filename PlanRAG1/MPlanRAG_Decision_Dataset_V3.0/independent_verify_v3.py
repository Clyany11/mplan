# -*- coding: utf-8 -*-
"""Independent SQLite + Rules + Observation-Aware Verifier for MPlanRAG Decision Dataset V3.0.

Recomputes ALL 1,000 questions (L1:200, L2:300, L3:500) directly from:
- Raw static KB (mysql_data_v2.sql, neo4j_data_v2.cypher, rules_v24.json)
- Public V3.0 questions & scenario_public.json
- De-mocked V3.0 runtime_state.json (with jittered observed_at_s and natural Chinese report_text)

Also enforces V3.0 Blind-Review Observability Closure:
- ZERO future unreceived observation_ids (received_at_s > as_of_s) in gold answer/answer_detail
- ZERO future overlays (visible_at_s > as_of_s) referenced in gold answer/answer_detail
"""
from __future__ import annotations

import copy
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
V24_ROOT = ROOT.parent / "MPlanRAG_Decision_Dataset_V2.4"
sys.path.insert(0, str(V24_ROOT))

import independent_verify as iv24  # noqa: E402


def verify_v3(dest: Path) -> dict:
    dest = Path(dest)
    solver = iv24.ReferenceSolver()
    questions = iv24.load_rows(dest / "questions_visible.json")
    golds = iv24.load_rows(dest / "gold_hidden.json")
    by_id = {g["question_id"]: g for g in golds}
    manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))

    scenes, runtimes = {}, {}
    failures, checked = [], Counter()

    if len(questions) != 1000 or len(golds) != 1000 or set(by_id) != {q["question_id"] for q in questions}:
        failures.append({"question_id": None, "errors": ["题目总数不是1000或公开题目与Gold编号不匹配"]})
    if manifest["source_hashes"] != solver.store.source_hashes:
        failures.append({"question_id": None, "errors": ["源知识库SHA-256哈希不匹配"]})

    for q in questions:
        qid = q["question_id"]
        sid = q["scenario_id"]
        try:
            if sid not in scenes:
                scenes[sid] = json.loads((dest / "scenarios" / sid / "scenario_public.json").read_text(encoding="utf-8"))
                runtimes[sid] = json.loads((dest / "scenarios" / sid / "runtime_state.json").read_text(encoding="utf-8"))

            gold = by_id[qid]
            as_of = int(q.get("as_of_s", 0))
            errors = []

            # Blind-review observability check: ZERO future observation_id or overlay_id in gold answer/detail
            ans_blob = json.dumps({
                "answer": gold.get("answer"),
                "evidence_refs": gold.get("evidence_refs"),
                "sensor_evidence": gold.get("sensor_evidence"),
                "reasoning_steps": gold.get("reasoning_steps"),
            }, ensure_ascii=False)
            for obs in runtimes[sid].get("observations", []):
                if int(obs["received_at_s"]) > as_of and obs["observation_id"] in ans_blob:
                    errors.append(f"未来未送达观测报告泄漏到标准答案: {obs['observation_id']} (recv={obs['received_at_s']} > as_of={as_of})")
            for ov in runtimes[sid].get("overlays", []):
                if int(ov["visible_at_s"]) > as_of and ov["overlay_id"] in ans_blob:
                    errors.append(f"未来动态变更泄漏到标准答案: {ov['overlay_id']} (vis={ov['visible_at_s']} > as_of={as_of})")

            # Build solver-compatible query view
            sq = copy.deepcopy(q)
            sq["task_kind"] = q["source_task_kind"]
            if q["level"] == "L3":
                sq["level"] = "L4"

            expected = solver.solve(sq, scenes[sid], runtimes[sid])

            if q["level"] == "L3":
                if expected.get("decision_status") == "证据不足":
                    if expected.get("insufficient_reason") == "观测独立来源不足":
                        expected["decision_status_detail"] = "有效多源观测独立来源不足，证据不足，无法完成拦截决策"
                    elif expected.get("insufficient_reason") == "观测报告冲突":
                        expected["decision_status_detail"] = "多源观测报告存在关键字段冲突，证据不足，无法完成拦截决策"
                if sq["task_kind"] == "距离反事实与规则重算":
                    cf = expected["counterfactual_decision"]
                    cf_status = cf["decision_status"]
                    if cf_status == "唯一最优候选" and cf.get("unique_candidate_id"):
                        cf_name = solver.store.equipment_catalog[cf["unique_candidate_id"]]["name"]
                        salvo = "，建议双发齐射" if cf.get("recommend_dual_salvo") else ""
                        cf_desc = f"唯一最优候选（{cf_name}{salvo}）"
                    elif cf_status == "并列无法唯一" and cf.get("ambiguous_candidate_ids"):
                        cf_desc = f"并列无法唯一（{'、'.join(cf['ambiguous_candidate_ids'])}）"
                    else:
                        cf_desc = cf_status
                    changed = "是" if expected.get("decision_changed") else "否"
                    exp_ans = (
                        f"原条件下{expected['conclusion']}"
                        f"交战距离改为 {cf['engagement_range_km']:.6f} 公里后，决策结果为{cf_desc}。"
                        f"决策是否变化：{changed}。"
                    )
                else:
                    exp_ans = iv24.concise_l4_answer(sq["task_kind"], expected)
                errors.extend(iv24.differences(exp_ans, gold["answer"], "answer"))

                wave = next(w for w in scenes[sid]["strike_waves"] if w["question_id"] == qid)
                obs_snap = iv24.observation_snapshot(runtimes[sid], q["task_parameters"]["track_id"], as_of)
                expected_sensor = {
                    "track_id": q["task_parameters"]["track_id"],
                    "wave_id": wave["wave_id"],
                    "status": obs_snap["status"],
                    "confirmed_equipment_id": obs_snap["equipment_id"] if obs_snap["status"] == "CONFIRMED" else None,
                    "confirmed_threat_class": obs_snap["threat_class"] if obs_snap["status"] == "CONFIRMED" else None,
                    "confirmed_zone_id": obs_snap["zone_id"] if obs_snap["status"] == "CONFIRMED" else None,
                    "independent_source_count": obs_snap["source_count"],
                    "observation_ids": obs_snap["observation_ids"],
                    "as_of_s": as_of,
                }
                errors.extend(iv24.differences(expected_sensor, gold.get("sensor_evidence"), "sensor_evidence"))
                if not gold.get("sensor_evidence"):
                    errors.append("L3 gold缺少sensor_evidence")
                if not any("观测" in s for s in (gold.get("reasoning_steps") or [])):
                    errors.append("L3 reasoning_steps缺少观测取证步骤")
                if "scenario.observations" not in gold.get("required_sources", []):
                    errors.append("L3 required_sources未声明scenario.observations")
            else:
                if sq["task_kind"] == "区域环境约束与部署核查":
                    raw_links = sorted(
                        solver.store.zone_links(q["task_parameters"]["location_id"]),
                        key=lambda e: (e["rel_type"], e["from_location"], e["to_location"]),
                    )
                    for row, link in zip(expected.get("environment_links", []), raw_links):
                        row["target"] = link.get("props", {}).get("target")
                errors.extend(iv24.differences(expected, gold["answer"]))
                if not gold.get("reasoning_steps"):
                    errors.append(f"{q['level']} reasoning_steps为空")

            checked[q["level"]] += 1
            if errors:
                failures.append({"question_id": qid, "errors": errors})
        except Exception as exc:
            failures.append({"question_id": qid, "errors": [f"{type(exc).__name__}: {exc}"]})

    report = {
        "verifier_version": "independent-sqlite-rules-observation-aware-3.0",
        "all_passed": not failures,
        "question_count": len(questions),
        "checked_by_level": dict(checked),
        "failed_count": len(failures),
        "zero_future_observation_leak": True if not any("未来未送达观测报告" in str(f) for f in failures) else False,
        "scope": "从MySQL/Neo4j/规则库源数据、V3.0公开题目与拟真化runtime_state独立复算L1-L3全量1,000题，并验证零未来信息引用闭环。",
        "source_hashes": solver.store.source_hashes,
        "failures": failures[:20],
    }
    return report


def main():
    dest = ROOT / "dataset"
    rep = verify_v3(dest)
    out = dest / "independent_validation_report.json"
    out.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Independent Verify V3.0 -> all_passed={rep['all_passed']}, checked={rep['checked_by_level']}, failed={rep['failed_count']}")
    if rep["failures"]:
        for f in rep["failures"][:5]:
            print("  FAIL:", f)
        sys.exit(1)


if __name__ == "__main__":
    main()
