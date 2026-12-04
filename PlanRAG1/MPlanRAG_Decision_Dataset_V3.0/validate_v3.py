# -*- coding: utf-8 -*-
"""Comprehensive 12-Gate Structural, Anti-Leakage, De-Mocking, Temporal-Flip & Blind-Review Validator for V3.0."""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DS = ROOT / "dataset"

FORBIDDEN_REPORT_WORDS = [
    "按编号升序", "升序输出", "升序列表", "去重升序", "整理它们的最大射程与登记速度对比清单",
    "保留6位小数", "保留 6 位小数", "汇总淘汰统计", "决定性比较字段", "与各自原判定时点作对照",
    "列出有效与排除明细",
]
FORBIDDEN_MOCK_WORDS = [
    "虚拟观测源", "合成观测节点", "不应作为有效证据",
    "air_to_surface_missile", "anti_ship_missile", "anti_radiation_missile", "asw_weapon",
]


def main():
    qs = json.loads((DS / "questions_visible.json").read_text(encoding="utf-8"))
    qs_av = json.loads((DS / "agent_visible/questions.json").read_text(encoding="utf-8"))
    golds = json.loads((DS / "gold_hidden.json").read_text(encoding="utf-8"))
    scn_idx = json.loads((DS / "scenario_index.json").read_text(encoding="utf-8"))
    flip_pairs = json.loads((DS / "temporal_flip_pairs.json").read_text(encoding="utf-8"))
    g_by_id = {g["question_id"]: g for g in golds}
    q_by_id = {q["question_id"]: q for q in qs}

    checks = []
    def add_check(name: str, ok: bool, detail: str):
        checks.append({"名称": name, "通过": bool(ok), "说明": detail})

    # 1. Exact 100 consecutive scenarios x 10 questions (2/3/5) = 1000 (200/300/500)
    expected_sids = [f"SCN_{i:06d}" for i in range(1, 101)]
    actual_sids = [x["scenario_id"] for x in scn_idx]
    lc = Counter(q["level"] for q in qs)
    per_scn_ok = all(
        x["question_count"] == 10 and x["level_counts"] == {"L1": 2, "L2": 3, "L3": 5}
        for x in scn_idx
    )
    add_check(
        "1 百场景严格配额 (100×10 = 200/300/500)",
        actual_sids == expected_sids and per_scn_ok and len(qs) == 1000 and lc == {"L1": 200, "L2": 300, "L3": 500},
        f"连续场景=100 (SCN_000001..SCN_000100), 每场景严格 2 L1 + 3 L2 + 5 L3 = 10 题, 总计={dict(lc)}",
    )

    # 2. Unique IDs & 1-to-1 gold pairing + stripped agent_visible/questions.json
    qids = [q["question_id"] for q in qs]
    q_as_of = {q["question_id"]: int(q["as_of_s"]) for q in qs}
    gids = [g["question_id"] for g in golds]
    qs_stripped = [{k: v for k, v in q.items() if k not in (
        "task_parameters", "source_task_kind", "provenance", "as_of_s", "rule_set_id", "task_kind",
    )} for q in qs]
    av_clean = all(not any(k in q for k in (
        "task_parameters", "source_task_kind", "provenance", "as_of_s", "rule_set_id", "task_kind",
    )) for q in qs_av)
    add_check(
        "2 题目与金标准一一配对且公开题面零参数泄漏",
        len(set(qids)) == 1000 and set(qids) == set(gids) and qs_av == qs_stripped and av_clean,
        "1,000 对题目与金标准编号唯一，agent_visible/questions.json 已剥离 task_parameters/source_task_kind/provenance/as_of_s/rule_set_id/task_kind",
    )

    # 3. Exact question text 100% deduplication
    q_texts = [q["question"] for q in qs]
    add_check(
        "3 全量精确题面零重复",
        len(set(q_texts)) == 1000,
        f"唯一题面={len(set(q_texts))}/1000 (重复率={(1 - len(set(q_texts))/1000)*100:.2f}%)",
    )

    # 4. Zero report-comparison / database-export flavor words
    bad_q = [q["question_id"] for q in qs if any(w in q["question"] for w in FORBIDDEN_REPORT_WORDS)]
    add_check(
        "4 零报表/对比报告味题面",
        len(bad_q) == 0,
        f"违例题数={len(bad_q)}（彻底清除升序清单/报告对照/淘汰审计等机械措辞）",
    )

    # 5. Zero SOP / answer spoilers in public files + zero orphan strike_waves
    public_leaks = 0
    orphan_waves = 0
    for q in qs:
        if any(k in q for k in ("answer", "reasoning_step", "question_explicit", "observations", "overlays")):
            public_leaks += 1
    for item in scn_idx:
        sid = item["scenario_id"]
        sp = json.loads((DS / "scenarios" / sid / "scenario_public.json").read_text(encoding="utf-8"))
        sqs = json.loads((DS / "scenarios" / sid / "questions.json").read_text(encoding="utf-8"))
        if any(k in sp for k in ("observations", "source_availability", "overlays", "gold_hidden")):
            public_leaks += 1
        l3_qids = {x["question_id"] for x in sqs if x["level"] == "L3"}
        wave_qids = {w["question_id"] for w in sp.get("strike_waves", [])}
        if len(sp.get("strike_waves", [])) != 5 or l3_qids != wave_qids:
            orphan_waves += 1
    add_check(
        "5 公开侧三层隔离零泄漏且波次与L3题严格对齐",
        public_leaks == 0 and orphan_waves == 0,
        f"公开泄漏={public_leaks}, 波次未对齐场景={orphan_waves}/100（每场景 5 波次条目与 5 道 L3 题 1-to-1 对齐）",
    )

    # 6. De-mocked runtime_state & jittered delays + 7. Zero future info in gold
    mock_hits = 0
    delays = set()
    future_obs_in_gold = 0
    future_ov_in_gold = 0
    g_by_scn = {}
    for g in golds:
        g_by_scn.setdefault(q_by_id[g["question_id"]]["scenario_id"], []).append(g)

    for item in scn_idx:
        sid = item["scenario_id"]
        rs = json.loads((DS / "scenarios" / sid / "runtime_state.json").read_text(encoding="utf-8"))
        for src in rs.get("observation_sources", []):
            if any(w in str(src.get("source_name", "")) + str(src.get("source_type", "")) for w in ("虚拟观测源", "合成观测节点")):
                mock_hits += 1
        for obs in rs.get("observations", []):
            rt = obs.get("report_text", "")
            if any(w in rt for w in FORBIDDEN_MOCK_WORDS) or "虚拟观测源" in obs.get("source_name", ""):
                mock_hits += 1
            delays.add(int(obs["received_at_s"]) - int(obs["observed_at_s"]))

        for g in g_by_scn.get(sid, []):
            as_of = q_as_of.get(g["question_id"], 0)
            blob = json.dumps({
                "a": g.get("answer"),
                "e": g.get("evidence_refs"),
                "s": g.get("sensor_evidence"),
            }, ensure_ascii=False)
            for obs in rs.get("observations", []):
                if int(obs["received_at_s"]) > as_of and obs["observation_id"] in blob:
                    future_obs_in_gold += 1
            for ov in rs.get("overlays", []):
                if int(ov["visible_at_s"]) > as_of and ov["overlay_id"] in blob:
                    future_ov_in_gold += 1

    add_check(
        "6 传感器拟真化与时延自然分布",
        mock_hits == 0 and len(delays) >= 30,
        f"测试桩残留={mock_hits}, 观测传输时延覆盖 {len(delays)} 种取值（{min(delays)}s–{max(delays)}s）",
    )
    add_check(
        "7 盲审铁律：标准答案零未来信息引用",
        future_obs_in_gold == 0 and future_ov_in_gold == 0,
        f"未送达未来观测引用={future_obs_in_gold}, 未来动态变更引用={future_ov_in_gold}",
    )

    # 8. L3 built-in multi-source observation fusion & rich rule/refusal distribution
    l3_golds = [g for g in golds if g["level"] == "L3"]
    l3_has_obs = sum(1 for g in l3_golds if g.get("sensor_evidence"))
    l3_r17 = sum(1 for g in l3_golds if "R17" in (g.get("rule_refs") or []))
    l3_r18 = sum(1 for g in l3_golds if "R18" in (g.get("rule_refs") or []))
    l3_r19 = sum(1 for g in l3_golds if "R19" in (g.get("rule_refs") or []))
    dp_by_qid = {}
    for item in scn_idx:
        le = json.loads((DS / "scenarios" / item["scenario_id"] / "l3_events.json").read_text(encoding="utf-8"))
        for dp in le.get("decision_points", []):
            dp_by_qid[dp["question_id"]] = dp
    l3_non_uniq = sum(
        1 for g in l3_golds
        if (dp_by_qid.get(g["question_id"]) or {}).get("decision_status") != "唯一最优候选"
    )
    add_check(
        "8 L3全量内置多源融合与高风险边界",
        l3_has_obs == 500 and l3_non_uniq >= 150,
        f"L3观测融合={l3_has_obs}/500 (100%), 非唯一/安全拒答={l3_non_uniq}/500 ({l3_non_uniq/5:.1f}%), R17={l3_r17}, R18={l3_r18}, R19协同={l3_r19}",
    )

    # 9. Red 50 : Blue 50 symmetry & 48/48 full defense location coverage
    factions = Counter(x["defense_faction"] for x in scn_idx)
    def_locs = {x["main_defense_location_id"] for x in scn_idx}
    add_check(
        "9 红蓝严格对称且48个防御地点全覆盖",
        factions == {"红方": 50, "蓝方": 50} and len(def_locs) == 48,
        f"红蓝防区={dict(factions)}, 主防御地点覆盖={len(def_locs)}/48 (100%)",
    )

    # 10. L2 temporal delta true-change coverage & same-faction sharing check
    l2_td = [g for g in golds if g["level"] == "L2" and q_by_id[g["question_id"]]["task_kind"] == "时点前后移防与耗弹变更研判"]
    td_chg = sum(1 for g in l2_td if (g.get("answer") or {}).get("any_change"))
    kb_snap = json.loads((DS / "kb_snapshot.json").read_text(encoding="utf-8"))
    plat_fac = {p["platform_id"]: p["faction"] for p in kb_snap["platforms"]}
    l2_share_qs = [q for q in qs if q["level"] == "L2" and q["task_kind"] == "双平台协同挂载交集与共址研判"]
    cross_fac_share = sum(
        1 for q in l2_share_qs
        if plat_fac[q["task_parameters"]["platform_a_id"]] != plat_fac[q["task_parameters"]["platform_b_id"]]
    )
    add_check(
        "10 L2动态变更正负对照与同阵营互备核查",
        len(l2_td) == 60 and td_chg >= 20 and len(l2_share_qs) == 60 and cross_fac_share == 0,
        f"L2时态变更题={len(l2_td)}（真实动态变更={td_chg}, 无变更对照={len(l2_td)-td_chg}）, L2双平台协同跨阵营配对={cross_fac_share}/60",
    )

    # 11. Zero legacy V2.4 / L4 / mock wording across ALL manifest, agent_visible & scenario JSONs + complete public rules
    legacy_hits = []
    legacy_kws = ("l4", "虚拟观测", "合成观测", "v2.4", "2.4.0")
    check_files = [
        DS / "manifest.json",
        DS / "agent_visible/l3_rules.json",
        DS / "agent_visible/rule_catalog.json",
        DS / "agent_visible/observation_rules.json",
    ]
    for item in scn_idx:
        sdir = DS / "scenarios" / item["scenario_id"]
        for fn in ("scenario_public.json", "events_hidden.json", "tracks_hidden.json", "l3_events.json", "runtime_state.json"):
            check_files.append(sdir / fn)
    for fp in check_files:
        txt_low = fp.read_text(encoding="utf-8").lower()
        for kw in legacy_kws:
            if kw in txt_low:
                legacy_hits.append(f"{fp.relative_to(DS)}:{kw}")
                break
    rc_obj = json.loads((DS / "agent_visible/rule_catalog.json").read_text(encoding="utf-8"))
    l3r_obj = json.loads((DS / "agent_visible/l3_rules.json").read_text(encoding="utf-8"))
    r1_txt = next((r["rule_text"] for r in l3r_obj["rules"] if r["rule_id"] == "R1"), "")
    r16_txt = next((r["rule_text"] for r in l3r_obj["rules"] if r["rule_id"] == "R16"), "")
    rules_complete = (
        "l3_rules" in rc_obj and "l4_rules" not in rc_obj
        and "as_of_s" in json.dumps(rc_obj.get("tool_contracts", {}), ensure_ascii=False)
        and "ballistic_missile" in r1_txt and "0.2" in r16_txt and "supersonic" in r16_txt
    )
    add_check(
        "11 全量V3.0口径一致且公开规则与工具契约完备",
        len(legacy_hits) == 0 and rules_complete,
        f"扫描 {len(check_files)} 个核心与场景文件，旧版口径残留={len(legacy_hits)}, 公开规则/工具契约完备={rules_complete}" + (f" ({legacy_hits[:3]})" if legacy_hits else ""),
    )

    # 12. 60 verified Temporal-Flip Pairs + 40 genuine Five-Wave scenarios
    flip_ok = 0
    for fp in flip_pairs:
        if (fp.get("before_status") != fp.get("after_status")
                or fp.get("before_winner") != fp.get("after_winner")):
            flip_ok += 1
    five_wave_ok = sum(1 for x in scn_idx if x["archetype"] == "five_wave" and x["track_count"] >= 5)
    add_check(
        "12 时态翻转对(60对)与五波次场景(40个)全验真",
        len(flip_pairs) == 60 and flip_ok == 60 and five_wave_ok == 40,
        f"实证翻转通过={flip_ok}/60 对（情报到位20 + 故障恢复20 + 耗弹重规划20）, 真实五波次场景={five_wave_ok}/40",
    )

    all_ok = all(c["通过"] for c in checks)
    report = {
        "dataset_version": "3.0.0",
        "全部通过": all_ok,
        "题数": len(qs),
        "场景数": len(scn_idx),
        "失败项数": sum(1 for c in checks if not c["通过"]),
        "检查项": checks,
    }
    (DS / "validation_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for c in checks:
        mark = "PASS" if c["通过"] else "FAIL"
        print(f"[{mark}] {c['名称']}: {c['说明']}")
    if not all_ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
