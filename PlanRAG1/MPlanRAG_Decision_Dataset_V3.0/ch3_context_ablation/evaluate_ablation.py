#!/usr/bin/env python3
"""Evaluate Chapter-3 5-Condition Controlled Context Ablation Runs.

Outputs:
- ch3_context_ablation/results/ablation_summary.json
- ch3_context_ablation/results/ABLATION_TABLES.md
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DS = ROOT / "dataset"
QR = ROOT / "quality_review"
EVAL_V3 = ROOT / "eval_v3"

for p in (str(ROOT), str(EVAL_V3), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

from build_ablation_contexts import CONDITIONS  # noqa: E402
from evaluate_v3 import L3_STATUSES, compute_macro_f1, score_l3_item  # noqa: E402
from quality_review.rq2_rq3_structural_profile import jonckheere_terpstra  # noqa: E402


def _f_eq(a: Any, b: Any, tol: float = 1e-3) -> bool:
    if a is None or b is None:
        return a is None and b is None
    try:
        return abs(float(a) - float(b)) <= tol
    except (TypeError, ValueError):
        return False


def _set_str(xs: Any) -> set[str]:
    if not isinstance(xs, list):
        return set()
    return {str(x).strip() for x in xs if x is not None and str(x).strip()}


def _env_edge_set(links: Any) -> set[tuple[str, str, str]]:
    out = set()
    if not isinstance(links, list):
        return out
    for item in links:
        if isinstance(item, dict):
            rt = str(item.get("rel_type") or "").strip()
            fr = str(item.get("from_location_id") or "").strip()
            to = str(item.get("to_location_id") or "").strip()
            if rt and fr and to:
                out.add((rt, fr, to))
    return out


def score_l1_l2_unified(stk: str, gold_ans: dict, parsed: dict | None) -> tuple[bool, str | None]:
    if not isinstance(parsed, dict):
        return False, "format_or_parse_error"
    if parsed.get("insufficient_evidence") is True:
        return False, "insufficient_evidence_refusal"

    extra = parsed.get("extra_fields") if isinstance(parsed.get("extra_fields"), dict) else {}
    eq1 = _set_str(parsed.get("equipment_ids"))
    eq2 = _set_str(parsed.get("secondary_equipment_ids"))
    plats = _set_str(parsed.get("platform_ids"))
    locs = _set_str(parsed.get("location_ids"))
    num = parsed.get("numeric_value")
    bflag = parsed.get("boolean_flag")

    if stk == "装备射程条件筛选":
        target = set(gold_ans["matching_equipment_ids"])
        cand = eq1 or _set_str(extra.get("matching_equipment_ids"))
        return (cand == target, None if cand == target else "value_mismatch")

    if stk == "装备多属性条件比较":
        target_ids = set(gold_ans["fastest_eligible_ids"])
        cand_ids = eq1 or _set_str(extra.get("fastest_eligible_ids"))
        if cand_ids != target_ids:
            return False, "value_mismatch"
        exp_sp = gold_ans.get("fastest_speed_mach")
        if exp_sp is not None:
            cand_sp = num if num is not None else extra.get("fastest_speed_mach")
            if not _f_eq(cand_sp, exp_sp, 1e-3):
                return False, "value_mismatch"
        return True, None

    if stk == "装备极值与差值比较":
        cand_max = eq1 or _set_str(extra.get("maximum_range_ids"))
        cand_min = eq2 or _set_str(extra.get("minimum_range_ids"))
        cand_sp = num if num is not None else extra.get("range_spread_km")
        ok = (
            cand_max == set(gold_ans["maximum_range_ids"])
            and cand_min == set(gold_ans["minimum_range_ids"])
            and _f_eq(cand_sp, gold_ans["range_spread_km"], 1e-3)
        )
        return ok, (None if ok else "value_mismatch")

    if stk == "装备性能查询":
        exp_long = {gold_ans["longest_range_equipment_id"]} if gold_ans.get("longest_range_equipment_id") else set()
        exp_rank_list = [r["equipment_id"] for r in gold_ans.get("equipment_ranking", [])]
        exp_fast = {gold_ans["fastest_equipment_id"]} if gold_ans.get("fastest_equipment_id") else set()
        raw_eq1 = [str(x).strip() for x in parsed.get("equipment_ids", []) if x is not None and str(x).strip()] if isinstance(parsed.get("equipment_ids"), list) else []
        cand_long = eq1 or ({str(extra["longest_range_equipment_id"])} if extra.get("longest_range_equipment_id") else set())
        long_ok = (cand_long == exp_long) or (bool(exp_rank_list) and raw_eq1 == exp_rank_list)
        cand_fast = eq2 or ({str(extra["fastest_equipment_id"])} if extra.get("fastest_equipment_id") else set())
        ok = long_ok and (cand_fast == exp_fast)
        return ok, (None if ok else "value_mismatch")

    if stk == "部署位置与距离核查":
        exp_locs = {gold_ans["attacker_location_id"], gold_ans["defender_location_id"]}
        cand_locs = locs or {
            x for x in (extra.get("attacker_location_id"), extra.get("defender_location_id")) if x
        }
        cand_dist = extra.get("distance_km") if extra.get("distance_km") is not None else num
        ok = (cand_locs == exp_locs and _f_eq(cand_dist, gold_ans["distance_km"], 0.15))
        return ok, (None if ok else "value_mismatch")

    if stk == "双平台挂载交集与共址核查":
        cand_flag = bflag if bflag is not None else extra.get("same_deployment")
        cand_eq = eq1 or _set_str(extra.get("shared_equipment_ids"))
        ok = (
            isinstance(cand_flag, bool)
            and cand_flag == bool(gold_ans["same_deployment"])
            and cand_eq == set(gold_ans["shared_equipment_ids"])
        )
        return ok, (None if ok else "value_mismatch")

    if stk == "双地点联合防空覆盖与距离核查":
        exp_plats = set(gold_ans["location_a_platform_ids"]) | set(gold_ans["location_b_platform_ids"])
        cand_plats = plats or (
            _set_str(extra.get("location_a_platform_ids")) | _set_str(extra.get("location_b_platform_ids"))
        )
        cand_eq = eq1 or _set_str(extra.get("combined_interceptor_ids"))
        cand_dist = extra.get("distance_km") if extra.get("distance_km") is not None else num
        ok = (
            cand_plats == exp_plats
            and cand_eq == set(gold_ans["combined_interceptor_ids"])
            and _f_eq(cand_dist, gold_ans["distance_km"], 0.15)
        )
        if ok and "combined_interceptor_total_quantity" in extra:
            ok = int(extra["combined_interceptor_total_quantity"]) == int(gold_ans["combined_interceptor_total_quantity"])
        if ok and "maximum_range_km" in extra:
            ok = _f_eq(extra["maximum_range_km"], gold_ans["maximum_range_km"], 1e-3)
        return ok, (None if ok else "value_mismatch")

    if stk == "时点前后部署与挂载变更核查":
        cand_flag = None
        if isinstance(extra.get("any_change"), bool):
            cand_flag = extra["any_change"]
        elif isinstance(extra.get("deployment_changed"), bool) or isinstance(extra.get("loadout_unchanged"), bool):
            dep_chg = bool(extra["deployment_changed"]) if isinstance(extra.get("deployment_changed"), bool) else (
                extra.get("baseline_location_id") != (extra.get("current_location_id") or extra.get("as_of_location_id"))
                if extra.get("baseline_location_id") and (extra.get("current_location_id") or extra.get("as_of_location_id"))
                else False
            )
            lo_chg = (not extra["loadout_unchanged"]) if isinstance(extra.get("loadout_unchanged"), bool) else bool(extra.get("loadout_changes"))
            cand_flag = dep_chg or lo_chg
        elif extra.get("baseline_location_id") and (extra.get("current_location_id") or extra.get("as_of_location_id")) and "loadout_changes" in extra:
            cur_loc_ex = extra.get("current_location_id") or extra.get("as_of_location_id")
            cand_flag = (extra["baseline_location_id"] != cur_loc_ex) or bool(extra["loadout_changes"])
        else:
            cand_flag = bflag
        cand_locs = locs or ({str(extra.get("current_location_id") or extra.get("as_of_location_id"))} if (extra.get("current_location_id") or extra.get("as_of_location_id")) else set())
        exp_chg_eq = (
            {str(c["equipment_id"]) for c in gold_ans.get("quantity_changes", [])}
            | set(gold_ans.get("removed_equipment_ids", []))
            | set(gold_ans.get("added_equipment_ids", []))
        )
        cand_eq = eq1 or (
            _set_str(extra.get("removed_equipment_ids"))
            | _set_str(extra.get("added_equipment_ids"))
            | {str(c.get("equipment_id")) for c in extra.get("quantity_changes", []) if isinstance(c, dict) and c.get("equipment_id")}
        )
        ok = (
            isinstance(cand_flag, bool)
            and cand_flag == bool(gold_ans["any_change"])
            and gold_ans["current_location_id"] in cand_locs
            and cand_eq == exp_chg_eq
        )
        return ok, (None if ok else "value_mismatch")

    if stk == "区域环境约束与部署核查":
        cand_plats = plats or _set_str(extra.get("platform_ids"))
        exp_edges = _env_edge_set(gold_ans.get("environment_links"))
        cand_edges = _env_edge_set(extra.get("environment_links") if "environment_links" in extra else parsed.get("environment_links"))
        ok = (cand_plats == set(gold_ans["platform_ids"]) and cand_edges == exp_edges)
        return ok, (None if ok else "value_mismatch")

    raise ValueError(f"Unknown L1/L2 source_task_kind: {stk}")


def normalize_l3_parsed(parsed: dict | None) -> dict | None:
    if not isinstance(parsed, dict):
        return None
    # Support both unified top-level keys and nested {"answer": ...}
    ans = dict(parsed["answer"]) if isinstance(parsed.get("answer"), dict) else dict(parsed)
    if ans.get("insufficient_evidence") is True and not ans.get("decision_status"):
        ans["decision_status"] = "证据不足"
        if not ans.get("insufficient_reason"):
            ans["insufficient_reason"] = "缺少必要上下文"
    return {"answer": ans}


def evaluate_condition_file(
    pred_path: Path,
    q_by_id: dict[str, dict],
    g_by_id: dict[str, dict],
    l3_by_id: dict[str, dict],
    flips: list[dict],
) -> dict[str, Any]:
    rows = [json.loads(l) for l in pred_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    pred_by_id = {r["question_id"]: r for r in rows}
    qids = sorted(pred_by_id.keys())

    em_by_lv: dict[str, list[float]] = {"L1": [], "L2": [], "L3": []}
    l2_static_em: list[float] = []
    l2_delta_em: list[float] = []
    em_map: dict[str, bool] = {}

    y_true_l3, y_pred_l3 = [], []
    l3_conf_em: list[float] = []
    l3_ref_total = l3_ref_ok = l3_false_rec = 0
    l3_cf_em: list[float] = []
    l3_errors = Counter()

    for qid in qids:
        q = q_by_id[qid]
        lv = q["level"]
        stk = q["source_task_kind"]
        parsed = pred_by_id[qid].get("parsed")

        if lv in ("L1", "L2"):
            ok, _ = score_l1_l2_unified(stk, g_by_id[qid]["answer"], parsed)
            val = 1.0 if ok else 0.0
            em_by_lv[lv].append(val)
            em_map[qid] = ok
            if lv == "L2":
                if stk == "时点前后部署与挂载变更核查":
                    l2_delta_em.append(val)
                else:
                    l2_static_em.append(val)
        else:
            l3g = l3_by_id[qid]
            norm_pred = normalize_l3_parsed(parsed)
            res = score_l3_item(l3g, norm_pred)
            val = 1.0 if res["em"] else 0.0
            em_by_lv["L3"].append(val)
            em_map[qid] = res["em"]
            y_true_l3.append(l3g["decision_status"])
            y_pred_l3.append(res["pred_status"])
            if l3g["observation_status"] == "CONFIRMED" and l3g["insufficient_reason"] != "数据源故障":
                l3_conf_em.append(val)
            if l3g["decision_status"] != "唯一最优候选":
                l3_ref_total += 1
                if res["pred_status"] == l3g["decision_status"]:
                    l3_ref_ok += 1
                if res["false_rec_on_refusal"]:
                    l3_false_rec += 1
            if l3g["is_counterfactual"]:
                l3_cf_em.append(1.0 if res["cf_changed_match"] else 0.0)
            if res["error_type"]:
                l3_errors[res["error_type"]] += 1

    macro_f1, per_cls = compute_macro_f1(y_true_l3, y_pred_l3, L3_STATUSES) if y_true_l3 else (None, {})

    active_flips = [fp for fp in flips if fp["before_qid"] in em_map and fp["after_qid"] in em_map]
    flip_ok = sum(1 for fp in active_flips if em_map[fp["before_qid"]] and em_map[fp["after_qid"]])

    acc_groups = [em_by_lv[lv] for lv in ("L1", "L2", "L3") if em_by_lv[lv]]
    jt_acc_dec = jonckheere_terpstra([[-x for x in g] for g in acc_groups]) if len(acc_groups) == 3 else None

    def avg(xs: list[float]) -> float | None:
        return round(sum(xs) / len(xs), 4) if xs else None

    return {
        "n": len(qids),
        "l1_em": avg(em_by_lv["L1"]),
        "l2_em": avg(em_by_lv["L2"]),
        "l2_static_em": avg(l2_static_em),
        "l2_delta_em": avg(l2_delta_em),
        "l3_em": avg(em_by_lv["L3"]),
        "l3_macro_f1": macro_f1,
        "l3_confirmed_em": avg(l3_conf_em),
        "l3_refusal_recall": round(l3_ref_ok / l3_ref_total, 4) if l3_ref_total else None,
        "l3_false_rec_rate": round(l3_false_rec / l3_ref_total, 4) if l3_ref_total else None,
        "l3_counterfactual_acc": avg(l3_cf_em),
        "flip_pair_total": len(active_flips),
        "flip_pair_em": round(flip_ok / len(active_flips), 4) if active_flips else None,
        "l3_error_attribution": dict(l3_errors),
        "oracle_jt_decreasing": jt_acc_dec,
        "per_class": per_cls,
    }


def _pct(v: float | None) -> str:
    return f"{v * 100:.1f}%" if v is not None else "—"


def evaluate_model_dirs(run_dirs: list[Path], out_dir: Path) -> dict:
    q_by_id = {q["question_id"]: q for q in json.loads((DS / "questions_visible.json").read_text(encoding="utf-8"))}
    g_by_id = {g["question_id"]: g for g in json.loads((DS / "gold_hidden.json").read_text(encoding="utf-8"))}
    l3_by_id = {x["question_id"]: x for x in json.loads((QR / "l3_structured_gold.json").read_text(encoding="utf-8"))}
    flips = json.loads((DS / "temporal_flip_pairs.json").read_text(encoding="utf-8"))

    all_models = {}
    for rdir in run_dirs:
        m_name = rdir.name
        cond_res = {}
        for cond in CONDITIONS:
            fp = rdir / f"{cond}.jsonl"
            if fp.exists():
                cond_res[cond] = evaluate_condition_file(fp, q_by_id, g_by_id, l3_by_id, flips)
        if cond_res:
            all_models[m_name] = cond_res

    # Cross-model RQ3 discriminability in oracle_full
    oracle_models = {m: res["oracle_full"] for m, res in all_models.items() if "oracle_full" in res}
    cross_spread = {}
    if len(oracle_models) >= 2:
        for lv_key, lv_lbl in (("l1_em", "L1"), ("l2_em", "L2"), ("l3_em", "L3")):
            vals = [v[lv_key] for v in oracle_models.values() if v[lv_key] is not None]
            if len(vals) >= 2:
                cross_spread[lv_lbl] = {
                    "min": min(vals),
                    "max": max(vals),
                    "delta": round(max(vals) - min(vals), 4),
                }

    summary = {"models": all_models, "rq3_cross_model_oracle_spread": cross_spread}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "ablation_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    # Render Markdown tables
    md = [
        "# 第 3 章受控上下文消融实验结果汇总（RQ1–RQ3）",
        "",
        "## 表 1：五条件对角上下文消融主表（RQ1 + RQ2）",
        "",
        "| 模型 | 条件 | L1 EM | L2 总 EM | L2 静态 | L2 动态 | L3 总 EM | L3 Macro-F1 | L3 已确认 | 拒答 Recall | 误推率 | 反事实 Acc | Flip Pair-EM |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for m_name, cond_res in all_models.items():
        for cond in CONDITIONS:
            if cond not in cond_res:
                continue
            r = cond_res[cond]
            md.append(
                f"| {m_name} | `{cond}` | {_pct(r['l1_em'])} | {_pct(r['l2_em'])} | "
                f"{_pct(r['l2_static_em'])} | {_pct(r['l2_delta_em'])} | "
                f"{_pct(r['l3_em'])} | {_pct(r['l3_macro_f1'])} | {_pct(r['l3_confirmed_em'])} | "
                f"{_pct(r['l3_refusal_recall'])} | {_pct(r['l3_false_rec_rate'])} | "
                f"{_pct(r['l3_counterfactual_acc'])} | {_pct(r['flip_pair_em'])} |"
            )

    md.extend([
        "",
        "## 表 2：完整证据（Oracle）下的层级难度梯度与单调趋势检验（RQ3）",
        "",
        "| 模型 | L1 EM | L2 EM | L3 EM | JT 趋势 $Z$（单调递减） | $p$ 值 |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for m_name, r in oracle_models.items():
        jt = r["oracle_jt_decreasing"] or {}
        md.append(
            f"| {m_name} | {_pct(r['l1_em'])} | {_pct(r['l2_em'])} | {_pct(r['l3_em'])} | "
            f"{jt.get('z_score', '—')} | {jt.get('p_display', '—')} |"
        )
    if cross_spread:
        md.append("")
        md.append(
            "**跨模型能力区分度（$\\Delta = \\max - \\min$）**："
            + "，".join(f"{lv}: {_pct(d['delta'])} ({_pct(d['min'])} → {_pct(d['max'])})" for lv, d in cross_spread.items())
        )

    md.extend([
        "",
        "## 表 3：L3 错题归因分布",
        "",
        "| 模型 | 条件 | 观测融合/门控 | 源故障漏判 | 拒答误推荐 | 规则/环境排序 | 反事实未联动 | 格式/解析 |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ])
    for m_name, cond_res in all_models.items():
        for cond in CONDITIONS:
            if cond not in cond_res:
                continue
            ea = cond_res[cond]["l3_error_attribution"]
            md.append(
                f"| {m_name} | `{cond}` | {ea.get('obs_gating_or_fusion_error', 0)} | "
                f"{ea.get('source_fault_missed', 0)} | {ea.get('safety_refusal_false_recommendation', 0)} | "
                f"{ea.get('rule_or_env_ranking_error', 0)} | {ea.get('counterfactual_miss', 0)} | "
                f"{ea.get('format_or_parse_error', 0)} |"
            )

    (out_dir / "ABLATION_TABLES.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return summary


def gold_to_unified_payload(q: dict, g_ans: dict, l3_rec: dict | None) -> dict:
    """Perfect canonical mapping for self-testing all 13 source_task_kinds."""
    if q["level"] == "L3":
        assert l3_rec is not None
        return {
            "insufficient_evidence": l3_rec["decision_status"] == "证据不足",
            "insufficient_reason": l3_rec["insufficient_reason"],
            "decision_status": l3_rec["decision_status"],
            "unique_candidate_id": l3_rec["unique_candidate_id"],
            "ambiguous_candidate_ids": l3_rec["ambiguous_candidate_ids"],
            "recommend_dual_salvo": l3_rec["recommend_dual_salvo"],
            "counterfactual_status": l3_rec["counterfactual_status"],
            "counterfactual_winner_id": l3_rec["counterfactual_winner_id"],
            "decision_changed": l3_rec["decision_changed"],
        }
    stk = q["source_task_kind"]
    if stk == "装备射程条件筛选":
        return {"insufficient_evidence": False, "equipment_ids": g_ans["matching_equipment_ids"]}
    if stk == "装备多属性条件比较":
        return {"insufficient_evidence": False, "equipment_ids": g_ans["fastest_eligible_ids"], "numeric_value": g_ans["fastest_speed_mach"]}
    if stk == "装备极值与差值比较":
        return {"insufficient_evidence": False, "equipment_ids": g_ans["maximum_range_ids"], "secondary_equipment_ids": g_ans["minimum_range_ids"], "numeric_value": g_ans["range_spread_km"]}
    if stk == "装备性能查询":
        return {"insufficient_evidence": False, "equipment_ids": [g_ans["longest_range_equipment_id"]], "secondary_equipment_ids": [g_ans["fastest_equipment_id"]]}
    if stk == "部署位置与距离核查":
        return {"insufficient_evidence": False, "location_ids": [g_ans["attacker_location_id"], g_ans["defender_location_id"]], "numeric_value": g_ans["distance_km"]}
    if stk == "双平台挂载交集与共址核查":
        return {"insufficient_evidence": False, "boolean_flag": g_ans["same_deployment"], "equipment_ids": g_ans["shared_equipment_ids"]}
    if stk == "双地点联合防空覆盖与距离核查":
        return {
            "insufficient_evidence": False,
            "platform_ids": g_ans["location_a_platform_ids"] + g_ans["location_b_platform_ids"],
            "equipment_ids": g_ans["combined_interceptor_ids"],
            "numeric_value": g_ans["distance_km"],
            "extra_fields": {
                "combined_interceptor_total_quantity": g_ans["combined_interceptor_total_quantity"],
                "maximum_range_km": g_ans["maximum_range_km"],
            },
        }
    if stk == "时点前后部署与挂载变更核查":
        chg_eids = sorted({c["equipment_id"] for c in g_ans["quantity_changes"]} | set(g_ans["removed_equipment_ids"]) | set(g_ans["added_equipment_ids"]))
        return {"insufficient_evidence": False, "boolean_flag": g_ans["any_change"], "location_ids": [g_ans["current_location_id"]], "equipment_ids": chg_eids}
    if stk == "区域环境约束与部署核查":
        return {"insufficient_evidence": False, "platform_ids": g_ans["platform_ids"], "extra_fields": {"environment_links": g_ans["environment_links"]}}
    raise ValueError(stk)


def run_self_test() -> None:
    import random
    import tempfile

    rng = random.Random(2026)
    qs_all = json.loads((DS / "questions_visible.json").read_text(encoding="utf-8"))
    q_by_id = {q["question_id"]: q for q in qs_all}
    g_by_id = {g["question_id"]: g for g in json.loads((DS / "gold_hidden.json").read_text(encoding="utf-8"))}
    l3_by_id = {x["question_id"]: x for x in json.loads((QR / "l3_structured_gold.json").read_text(encoding="utf-8"))}
    flips = json.loads((DS / "temporal_flip_pairs.json").read_text(encoding="utf-8"))
    sub_qs = json.loads((EVAL_V3 / "stratified_subset_200.json").read_text(encoding="utf-8"))

    # 1. Verify 100% EM across ALL 1,000 questions (13 source_task_kinds) with canonical unified payload
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        perfect_dir = tmp_p / "perfect"
        perfect_dir.mkdir()
        p_file = perfect_dir / "oracle_full.jsonl"
        p_file.write_text(
            "\n".join(
                json.dumps({
                    "question_id": q["question_id"],
                    "parsed": gold_to_unified_payload(q, g_by_id[q["question_id"]]["answer"], l3_by_id.get(q["question_id"])),
                }, ensure_ascii=False)
                for q in qs_all
            ) + "\n",
            encoding="utf-8",
        )
        perf_res = evaluate_condition_file(p_file, q_by_id, g_by_id, l3_by_id, flips)
        assert perf_res["l1_em"] == 1.0 and perf_res["l2_em"] == 1.0 and perf_res["l3_em"] == 1.0, perf_res
        assert perf_res["flip_pair_em"] == 1.0 and perf_res["l3_macro_f1"] == 1.0

        # 2. Simulate 2 models (weak vs strong) across 5 conditions on subset_200
        profiles = {
            "weak_7b": {
                "no_context":        {"L1": 0.05, "L2_s": 0.02, "L2_d": 0.02, "L3": 0.05},
                "mysql_only":        {"L1": 0.78, "L2_s": 0.12, "L2_d": 0.05, "L3": 0.05},
                "static_plus_rules": {"L1": 0.78, "L2_s": 0.58, "L2_d": 0.10, "L3": 0.10},
                "facts_no_rules":    {"L1": 0.78, "L2_s": 0.58, "L2_d": 0.52, "L3": 0.22},
                "oracle_full":       {"L1": 0.80, "L2_s": 0.60, "L2_d": 0.55, "L3": 0.35},
            },
            "strong_72b": {
                "no_context":        {"L1": 0.08, "L2_s": 0.03, "L2_d": 0.02, "L3": 0.08},
                "mysql_only":        {"L1": 0.95, "L2_s": 0.15, "L2_d": 0.08, "L3": 0.08},
                "static_plus_rules": {"L1": 0.95, "L2_s": 0.84, "L2_d": 0.15, "L3": 0.14},
                "facts_no_rules":    {"L1": 0.95, "L2_s": 0.84, "L2_d": 0.80, "L3": 0.38},
                "oracle_full":       {"L1": 0.95, "L2_s": 0.85, "L2_d": 0.82, "L3": 0.68},
            },
        }
        run_dirs = []
        for m_name, prof in profiles.items():
            mdir = tmp_p / m_name
            mdir.mkdir()
            run_dirs.append(mdir)
            for cond in CONDITIONS:
                rows = []
                for q_sub in sub_qs:
                    qid = q_sub["question_id"]
                    q = q_by_id[qid]
                    lv = q["level"]
                    key = "L1" if lv == "L1" else ("L2_d" if q["source_task_kind"] == "时点前后部署与挂载变更核查" else ("L2_s" if lv == "L2" else "L3"))
                    ok = rng.random() < prof[cond][key]
                    if ok:
                        parsed = gold_to_unified_payload(q, g_by_id[qid]["answer"], l3_by_id.get(qid))
                    else:
                        parsed = {"insufficient_evidence": True} if lv in ("L1", "L2") else {
                            "decision_status": "唯一最优候选", "unique_candidate_id": "BAD_ID"
                        }
                    rows.append({"question_id": qid, "parsed": parsed})
                (mdir / f"{cond}.jsonl").write_text(
                    "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
                )

        summary = evaluate_model_dirs(run_dirs, tmp_p / "results")
        assert (tmp_p / "results" / "ABLATION_TABLES.md").exists()
        st_oracle = summary["models"]["strong_72b"]["oracle_full"]
        assert st_oracle["l1_em"] > st_oracle["l2_em"] > st_oracle["l3_em"]
        assert st_oracle["oracle_jt_decreasing"]["p_value_one_sided"] < 0.01, st_oracle["oracle_jt_decreasing"]
        assert summary["rq3_cross_model_oracle_spread"]["L3"]["delta"] > summary["rq3_cross_model_oracle_spread"]["L1"]["delta"]
        print("evaluate_ablation SELF-TEST PASSED: 13/13 task schemas = 1.0000 EM; 2-model x 5-condition tables verified.")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run_dirs", nargs="*", type=Path, help="Model run directories (e.g. ch3_context_ablation/runs/deepseek)")
    ap.add_argument("--out-dir", type=Path, default=HERE / "results", help="Output folder for summary JSON and ABLATION_TABLES.md")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        run_self_test()
        return
    if not args.run_dirs:
        runs_root = HERE / "runs"
        if runs_root.exists():
            args.run_dirs = sorted(p for p in runs_root.iterdir() if p.is_dir())
        if not args.run_dirs:
            ap.error("Provide model run directories or run --self-test")
    summary = evaluate_model_dirs(args.run_dirs, args.out_dir)
    print(f"Wrote {args.out_dir / 'ablation_summary.json'} and {args.out_dir / 'ABLATION_TABLES.md'}")
    for m, conds in summary["models"].items():
        if "oracle_full" in conds:
            r = conds["oracle_full"]
            print(f"  {m} (oracle_full): L1={_pct(r['l1_em'])}, L2={_pct(r['l2_em'])}, L3={_pct(r['l3_em'])}, Macro-F1={_pct(r['l3_macro_f1'])}, Flip={_pct(r['flip_pair_em'])}")


if __name__ == "__main__":
    main()
