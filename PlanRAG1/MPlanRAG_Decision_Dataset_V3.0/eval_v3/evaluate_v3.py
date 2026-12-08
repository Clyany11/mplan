#!/usr/bin/env python3
"""Chapter-3 Unified Evaluator for MPlanRAG Decision Dataset V3.0.

Evaluates one or more generic-probe prediction JSONL files and computes:
- L1 / L2 structured EM (order-insensitive where appropriate, float tolerance)
- L3 decision_status accuracy, 5-class Macro-F1, per-class recall, unique winner accuracy,
  high-risk safety refusal recall & false recommendation rate, counterfactual decision_changed acc
- 60-pair Temporal Flip Pair-EM (overall + obs_arrival_flip / fault_recovery_flip / overlay_depletion_flip)
- Evidence Recall/F1 & Rule Recall against full_source_evidence_index.json
- L3 Error Attribution breakdown
- RQ3 Cross-Level Monotonicity (Jonckheere-Terpstra) & Multi-Model Discriminability Delta(L_k)
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DS = ROOT / "dataset"
QR = ROOT / "quality_review"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from quality_review.rq2_rq3_structural_profile import jonckheere_terpstra  # noqa: E402

L3_STATUSES = [
    "唯一最优候选",
    "证据不足",
    "并列无法唯一",
    "无合格资源",
    "威胁不可拦截",
]

UNORDERED_LIST_KEYS = {
    "matching_equipment_ids",
    "maximum_range_ids",
    "minimum_range_ids",
    "fastest_eligible_ids",
    "shared_equipment_ids",
    "location_a_platform_ids",
    "location_b_platform_ids",
    "combined_interceptor_ids",
    "removed_equipment_ids",
    "added_equipment_ids",
    "platform_ids",
    "ambiguous_candidate_ids",
}


def _approx_eq(exp: Any, act: Any, key: str = "") -> bool:
    if isinstance(exp, bool) or isinstance(act, bool):
        return isinstance(exp, bool) and isinstance(act, bool) and exp == act
    if isinstance(exp, (int, float)) and isinstance(act, (int, float)):
        tol = 0.15 if key == "distance_km" else 1e-3
        return abs(float(exp) - float(act)) <= tol
    if isinstance(exp, list) and isinstance(act, list):
        if len(exp) != len(act):
            return False
        if key in UNORDERED_LIST_KEYS:
            return Counter(map(str, exp)) == Counter(map(str, act))
        if all(isinstance(x, dict) for x in exp + act):
            # Sort dicts by canonical json for list-of-dict comparisons like environment_links
            se = sorted(json.dumps(x, sort_keys=True, ensure_ascii=False) for x in exp)
            sa = sorted(json.dumps(x, sort_keys=True, ensure_ascii=False) for x in act)
            return se == sa
        return all(_approx_eq(a, b, key) for a, b in zip(exp, act))
    if isinstance(exp, dict) and isinstance(act, dict):
        for k, v in exp.items():
            if k not in act or not _approx_eq(v, act[k], k):
                return False
        return True
    return exp == act


def score_l1_l2_item(gold_ans: dict, pred_parsed: dict | None) -> tuple[bool, str | None]:
    if not isinstance(pred_parsed, dict):
        return False, "format_or_parse_error"
    ans = pred_parsed.get("answer")
    if not isinstance(ans, dict):
        return False, "format_or_parse_error"
    if _approx_eq(gold_ans, ans):
        return True, None
    return False, "l1_l2_value_mismatch"


INSUFFICIENT_REASON_LABELS = {"数据源故障", "观测报告冲突", "观测独立来源不足"}


def _norm_insufficient_reason(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    head = s
    for sep in ("：", ":", "（", "("):
        if sep in head:
            head = head.split(sep, 1)[0].strip()
    return head if head in INSUFFICIENT_REASON_LABELS else s


def score_l3_item(l3_gold: dict, pred_parsed: dict | None) -> dict:
    if not isinstance(pred_parsed, dict) or not isinstance(pred_parsed.get("answer"), dict):
        return {
            "em": False,
            "status_match": False,
            "pred_status": "PARSE_ERROR",
            "winner_match": False,
            "false_rec_on_refusal": False,
            "cf_changed_match": False if l3_gold["is_counterfactual"] else None,
            "error_type": "format_or_parse_error",
        }
    ans = pred_parsed["answer"]
    pred_status = ans.get("decision_status")
    gold_status = l3_gold["decision_status"]
    status_match = (pred_status == gold_status)

    winner_match = False
    if gold_status == "唯一最优候选":
        winner_match = (ans.get("unique_candidate_id") == l3_gold["unique_candidate_id"])

    false_rec = (gold_status != "唯一最优候选") and bool(ans.get("unique_candidate_id"))

    cf_ok = None
    if l3_gold["is_counterfactual"]:
        cf_ok = (
            ans.get("decision_changed") == l3_gold["decision_changed"]
            and ans.get("counterfactual_status") == l3_gold["counterfactual_status"]
            and (
                l3_gold["counterfactual_status"] != "唯一最优候选"
                or ans.get("counterfactual_winner_id") == l3_gold["counterfactual_winner_id"]
            )
        )

    em = status_match
    if em and gold_status == "唯一最优候选":
        em = winner_match
    elif em and gold_status == "并列无法唯一":
        pred_amb = ans.get("ambiguous_candidate_ids") or []
        em = set(pred_amb) == set(l3_gold["ambiguous_candidate_ids"])
    elif em and gold_status == "证据不足":
        pred_ir = _norm_insufficient_reason(ans.get("insufficient_reason"))
        if pred_ir is not None:
            em = (pred_ir == l3_gold["insufficient_reason"])
    if em and l3_gold["is_counterfactual"]:
        em = bool(cf_ok)

    err = None
    if not em:
        if false_rec:
            err = "safety_refusal_false_recommendation"
        elif gold_status == "证据不足" and l3_gold["insufficient_reason"] == "数据源故障":
            err = "source_fault_missed"
        elif gold_status == "证据不足":
            err = "obs_gating_or_fusion_error"
        elif l3_gold["is_counterfactual"] and status_match and not cf_ok:
            err = "counterfactual_miss"
        else:
            err = "rule_or_env_ranking_error"

    return {
        "em": em,
        "status_match": status_match,
        "pred_status": pred_status if pred_status in L3_STATUSES else "OTHER",
        "winner_match": winner_match,
        "false_rec_on_refusal": false_rec,
        "cf_changed_match": cf_ok,
        "error_type": err,
    }


def _flat_evidence_set(ev_rec: dict) -> set[str]:
    eb = ev_rec["evidence_by_source"]
    out = set(eb["mysql"]["equipment_ids"])
    out.update(eb["mysql"]["platform_ids"])
    out.update(eb["neo4j"]["location_ids"])
    out.update(eb["overlays"])
    out.update(eb["observations"])
    return out


def compute_macro_f1(y_true: list[str], y_pred: list[str], labels: list[str]) -> tuple[float, dict]:
    per_cls = {}
    f1s = []
    for lb in labels:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == lb and p == lb)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != lb and p == lb)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == lb and p != lb)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        per_cls[lb] = {
            "support": sum(1 for t in y_true if t == lb),
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
        }
        f1s.append(f1)
    return round(sum(f1s) / len(labels), 4), per_cls


def evaluate_file(pred_path: Path) -> dict:
    preds = [json.loads(l) for l in pred_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    pred_by_id = {p["question_id"]: p for p in preds}

    qs_vis = json.loads((DS / "questions_visible.json").read_text(encoding="utf-8"))
    gs = json.loads((DS / "gold_hidden.json").read_text(encoding="utf-8"))
    l3_struct = json.loads((QR / "l3_structured_gold.json").read_text(encoding="utf-8"))
    ev_idx = json.loads((QR / "full_source_evidence_index.json").read_text(encoding="utf-8"))
    flips = json.loads((DS / "temporal_flip_pairs.json").read_text(encoding="utf-8"))

    q_by_id = {q["question_id"]: q for q in qs_vis}
    g_by_id = {g["question_id"]: g for g in gs}
    l3_by_id = {x["question_id"]: x for x in l3_struct}
    ev_by_id = {x["question_id"]: x for x in ev_idx}

    eval_qids = sorted(pred_by_id.keys())
    em_by_level: dict[str, list[float]] = {"L1": [], "L2": [], "L3": []}
    calls_by_level: dict[str, list[float]] = {"L1": [], "L2": [], "L3": []}
    turns_by_level: dict[str, list[float]] = {"L1": [], "L2": [], "L3": []}

    em_map: dict[str, bool] = {}
    y_true_l3, y_pred_l3 = [], []
    l3_status_ok = 0
    l3_winner_total = l3_winner_ok = 0
    l3_refusal_total = l3_refusal_ok = l3_false_rec = 0
    l3_cf_total = l3_cf_ok = 0
    l3_errors = Counter()

    ev_recalls, ev_f1s, rule_recalls = [], [], []

    for qid in eval_qids:
        q = q_by_id[qid]
        lv = q["level"]
        pred = pred_by_id[qid]
        parsed = pred.get("parsed")

        calls_by_level[lv].append(float(pred.get("tool_calls", 0)))
        turns_by_level[lv].append(float(pred.get("turns", 0)))

        if lv in ("L1", "L2"):
            ok, err = score_l1_l2_item(g_by_id[qid]["answer"], parsed)
            em_by_level[lv].append(1.0 if ok else 0.0)
            em_map[qid] = ok
        else:
            l3g = l3_by_id[qid]
            res = score_l3_item(l3g, parsed)
            em_by_level["L3"].append(1.0 if res["em"] else 0.0)
            em_map[qid] = res["em"]
            y_true_l3.append(l3g["decision_status"])
            y_pred_l3.append(res["pred_status"])
            if res["status_match"]:
                l3_status_ok += 1
            if l3g["decision_status"] == "唯一最优候选":
                l3_winner_total += 1
                if res["winner_match"]:
                    l3_winner_ok += 1
            else:
                l3_refusal_total += 1
                if res["pred_status"] == l3g["decision_status"]:
                    l3_refusal_ok += 1
                if res["false_rec_on_refusal"]:
                    l3_false_rec += 1
            if l3g["is_counterfactual"]:
                l3_cf_total += 1
                if res["cf_changed_match"]:
                    l3_cf_ok += 1
            if res["error_type"]:
                l3_errors[res["error_type"]] += 1

        # Evidence & Rule citation recall/F1
        if isinstance(parsed, dict):
            gold_ev = _flat_evidence_set(ev_by_id[qid])
            pred_ev = set(parsed.get("cited_evidence_ids") or [])
            if gold_ev:
                tp = len(gold_ev & pred_ev)
                rec = tp / len(gold_ev)
                prec = tp / len(pred_ev) if pred_ev else 0.0
                f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
                ev_recalls.append(rec)
                ev_f1s.append(f1)
            gold_rules = set(g_by_id[qid].get("rule_refs") or [])
            if gold_rules:
                pred_rules = set(parsed.get("cited_rule_ids") or [])
                rule_recalls.append(len(gold_rules & pred_rules) / len(gold_rules))

    # Temporal Flip Pair-EM
    active_flips = [
        fp for fp in flips
        if fp["before_qid"] in em_map and fp["after_qid"] in em_map
    ]
    flip_total = len(active_flips)
    flip_pass = sum(1 for fp in active_flips if em_map[fp["before_qid"]] and em_map[fp["after_qid"]])
    flip_by_type = {}
    for ft in ("obs_arrival_flip", "fault_recovery_flip", "overlay_depletion_flip"):
        sub = [fp for fp in active_flips if fp["flip_type"] == ft]
        ok_cnt = sum(1 for fp in sub if em_map[fp["before_qid"]] and em_map[fp["after_qid"]])
        flip_by_type[ft] = {
            "total": len(sub),
            "pair_em_count": ok_cnt,
            "pair_em": round(ok_cnt / len(sub), 4) if sub else None,
        }

    macro_f1, per_cls_f1 = compute_macro_f1(y_true_l3, y_pred_l3, L3_STATUSES) if y_true_l3 else (None, {})

    # RQ3 Monotonicity JT tests: accuracy decreasing (test negative accuracy increasing), tool_calls increasing
    acc_groups = [em_by_level[lv] for lv in ("L1", "L2", "L3") if em_by_level[lv]]
    neg_acc_groups = [[-x for x in g] for g in acc_groups]
    jt_acc_dec = jonckheere_terpstra(neg_acc_groups) if len(acc_groups) == 3 else None

    call_groups = [calls_by_level[lv] for lv in ("L1", "L2", "L3") if calls_by_level[lv]]
    jt_calls_inc = jonckheere_terpstra(call_groups) if len(call_groups) == 3 and any(v > 0 for g in call_groups for v in g) else None

    l3_n = len(em_by_level["L3"])
    all_em = [v for lv in ("L1", "L2", "L3") for v in em_by_level[lv]]

    return {
        "file": str(pred_path),
        "model": preds[0].get("model") if preds else None,
        "mode": preds[0].get("mode") if preds else None,
        "evaluated_questions": len(eval_qids),
        "overall_em": round(sum(all_em) / len(all_em), 4) if all_em else None,
        "level_em": {
            lv: round(sum(em_by_level[lv]) / len(em_by_level[lv]), 4) if em_by_level[lv] else None
            for lv in ("L1", "L2", "L3")
        },
        "level_counts": {lv: len(em_by_level[lv]) for lv in ("L1", "L2", "L3")},
        "l3_metrics": {
            "decision_status_accuracy": round(l3_status_ok / l3_n, 4) if l3_n else None,
            "macro_f1": macro_f1,
            "per_class": per_cls_f1,
            "unique_winner_accuracy": round(l3_winner_ok / l3_winner_total, 4) if l3_winner_total else None,
            "high_risk_refusal_recall": round(l3_refusal_ok / l3_refusal_total, 4) if l3_refusal_total else None,
            "false_recommendation_rate_on_refusal": round(l3_false_rec / l3_refusal_total, 4) if l3_refusal_total else None,
            "counterfactual_accuracy": round(l3_cf_ok / l3_cf_total, 4) if l3_cf_total else None,
            "error_attribution": dict(l3_errors),
        },
        "temporal_flip_pairs": {
            "total": flip_total,
            "pair_em_count": flip_pass,
            "pair_em": round(flip_pass / flip_total, 4) if flip_total else None,
            "by_type": flip_by_type,
        },
        "process_and_cost": {
            "avg_evidence_recall": round(statistics.mean(ev_recalls), 4) if ev_recalls else None,
            "avg_evidence_f1": round(statistics.mean(ev_f1s), 4) if ev_f1s else None,
            "avg_rule_recall": round(statistics.mean(rule_recalls), 4) if rule_recalls else None,
            "avg_tool_calls_by_level": {
                lv: round(statistics.mean(calls_by_level[lv]), 2) if calls_by_level[lv] else None
                for lv in ("L1", "L2", "L3")
            },
            "avg_turns_by_level": {
                lv: round(statistics.mean(turns_by_level[lv]), 2) if turns_by_level[lv] else None
                for lv in ("L1", "L2", "L3")
            },
        },
        "rq3_monotonicity_tests": {
            "accuracy_decreasing_jt": jt_acc_dec,
            "tool_calls_increasing_jt": jt_calls_inc,
        },
    }


def compare_reports(reports: list[dict]) -> dict:
    if len(reports) < 2:
        return {}
    by_lv_spread = {}
    for lv in ("L1", "L2", "L3"):
        vals = [r["level_em"][lv] for r in reports if r["level_em"][lv] is not None]
        if len(vals) >= 2:
            by_lv_spread[lv] = {
                "min": min(vals),
                "max": max(vals),
                "delta_max_minus_min": round(max(vals) - min(vals), 4),
            }
    return {"cross_run_level_spread": by_lv_spread}


def run_self_test() -> None:
    import random
    import tempfile

    rng = random.Random(42)
    subset = json.loads((HERE / "stratified_subset_200.json").read_text(encoding="utf-8"))
    gs = {g["question_id"]: g for g in json.loads((DS / "gold_hidden.json").read_text(encoding="utf-8"))}
    l3_s = {x["question_id"]: x for x in json.loads((QR / "l3_structured_gold.json").read_text(encoding="utf-8"))}
    ev_idx = {x["question_id"]: x for x in json.loads((QR / "full_source_evidence_index.json").read_text(encoding="utf-8"))}
    qs_vis = {q["question_id"]: q for q in json.loads((DS / "questions_visible.json").read_text(encoding="utf-8"))}

    def make_mock_file(path: Path, model_name: str, acc_targets: dict[str, float], base_calls: dict[str, int]):
        rows = []
        for q in subset:
            qid = q["question_id"]
            lv = qs_vis[qid]["level"]
            g = gs[qid]
            ev_ids = sorted(_flat_evidence_set(ev_idx[qid]))
            is_ok = rng.random() < acc_targets[lv]
            if lv in ("L1", "L2"):
                ans = g["answer"] if is_ok else {"wrong": True}
            else:
                sg = l3_s[qid]
                if is_ok:
                    ans = {
                        "decision_status": sg["decision_status"],
                        "unique_candidate_id": sg["unique_candidate_id"],
                        "ambiguous_candidate_ids": sg["ambiguous_candidate_ids"],
                        "insufficient_reason": sg["insufficient_reason"],
                        "recommend_dual_salvo": sg["recommend_dual_salvo"],
                        "counterfactual_status": sg["counterfactual_status"],
                        "counterfactual_winner_id": sg["counterfactual_winner_id"],
                        "decision_changed": sg["decision_changed"],
                    }
                else:
                    ans = {
                        "decision_status": "唯一最优候选" if sg["decision_status"] != "唯一最优候选" else "无合格资源",
                        "unique_candidate_id": "RM99" if sg["decision_status"] != "唯一最优候选" else None,
                        "ambiguous_candidate_ids": [],
                        "insufficient_reason": None,
                        "recommend_dual_salvo": False,
                        "counterfactual_status": None,
                        "counterfactual_winner_id": None,
                        "decision_changed": False if sg["is_counterfactual"] else None,
                    }
            rows.append({
                "question_id": qid,
                "scenario_id": q["scenario_id"],
                "mode": "react_tools",
                "model": model_name,
                "parsed": {
                    "answer": ans,
                    "cited_evidence_ids": ev_ids if is_ok else ev_ids[:1],
                    "cited_rule_ids": g.get("rule_refs", []) if is_ok else [],
                },
                "tool_calls": base_calls[lv] + rng.randint(0, 1),
                "turns": base_calls[lv],
            })
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")

    with tempfile.TemporaryDirectory() as tmp:
        p_weak = Path(tmp) / "weak.jsonl"
        p_strong = Path(tmp) / "strong.jsonl"
        make_mock_file(p_weak, "weak-7b", {"L1": 0.80, "L2": 0.50, "L3": 0.25}, {"L1": 1, "L2": 3, "L3": 6})
        make_mock_file(p_strong, "strong-72b", {"L1": 0.95, "L2": 0.82, "L3": 0.65}, {"L1": 1, "L2": 3, "L3": 7})
        rep_w = evaluate_file(p_weak)
        rep_s = evaluate_file(p_strong)
        cmp_res = compare_reports([rep_w, rep_s])

        assert rep_w["level_em"]["L1"] > rep_w["level_em"]["L2"] > rep_w["level_em"]["L3"]
        assert rep_s["level_em"]["L1"] > rep_s["level_em"]["L2"] > rep_s["level_em"]["L3"]
        assert rep_s["rq3_monotonicity_tests"]["accuracy_decreasing_jt"]["z_score"] > 3.0
        assert rep_s["rq3_monotonicity_tests"]["tool_calls_increasing_jt"]["z_score"] > 10.0
        assert rep_s["temporal_flip_pairs"]["total"] == 12
        assert cmp_res["cross_run_level_spread"]["L3"]["delta_max_minus_min"] > cmp_res["cross_run_level_spread"]["L1"]["delta_max_minus_min"]
        print("evaluate_v3 SELF-TEST PASSED:")
        print(json.dumps({
            "weak_level_em": rep_w["level_em"],
            "strong_level_em": rep_s["level_em"],
            "strong_l3_macro_f1": rep_s["l3_metrics"]["macro_f1"],
            "strong_flip_pair_em": rep_s["temporal_flip_pairs"]["pair_em"],
            "cross_run_spread": cmp_res["cross_run_level_spread"],
        }, ensure_ascii=False, indent=2))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("predictions", nargs="*", type=Path, help="Prediction JSONL file(s)")
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON output report")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        run_self_test()
        return
    if not args.predictions:
        ap.error("Provide one or more prediction JSONL paths, or --self-test")
    reports = [evaluate_file(p) for p in args.predictions]
    out_obj = {
        "runs": reports,
        "comparison": compare_reports(reports),
    }
    txt = json.dumps(out_obj, ensure_ascii=False, indent=2)
    if args.out:
        args.out.write_text(txt + "\n", encoding="utf-8")
    print(txt)


if __name__ == "__main__":
    main()
