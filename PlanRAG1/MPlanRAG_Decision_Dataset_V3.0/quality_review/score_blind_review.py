#!/usr/bin/env python3
"""Score single- or dual-reviewer blind review CSVs (compatible with blind_review_template.csv).

Computes:
- Level-stratified (L1/L2/L3/ALL) pass rates for independent_meaning, independent_evidence,
  independent_conclusion, and overall assessment.
- Exact Cohen's kappa (no third-party packages required) when two reviewer CSVs are provided.
- Optional human cognitive-effort timing/step statistics (elapsed_seconds, lookup_steps) for RQ3.
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

PASS_TOKENS = {"PASS", "YES", "TRUE", "1", "OK", "通过", "一致", "合格"}
FAIL_TOKENS = {"FAIL", "NO", "FALSE", "0", "不通过", "不一致", "不合格", "CHECK"}


def normalize_label(val: str) -> str:
    s = (val or "").strip()
    if not s:
        return "MISSING"
    up = s.upper()
    if up in PASS_TOKENS or s in PASS_TOKENS:
        return "PASS"
    if up in FAIL_TOKENS or s in FAIL_TOKENS:
        return "FAIL"
    return s


def cohen_kappa(labels_a: list[str], labels_b: list[str]) -> float | None:
    if len(labels_a) != len(labels_b) or not labels_a:
        return None
    n = len(labels_a)
    cats = sorted(set(labels_a) | set(labels_b))
    p_o = sum(1 for a, b in zip(labels_a, labels_b) if a == b) / n
    ca = Counter(labels_a)
    cb = Counter(labels_b)
    p_e = sum((ca[c] / n) * (cb[c] / n) for c in cats)
    if abs(1.0 - p_e) < 1e-12:
        return 1.0 if abs(p_o - 1.0) < 1e-12 else 0.0
    return round((p_o - p_e) / (1.0 - p_e), 4)


def load_review_csv(path: Path) -> dict[str, dict]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    by_qid = {}
    for r in rows:
        qid = (r.get("question_id") or "").strip()
        if qid:
            by_qid[qid] = r
    return by_qid


def summarize_single(rows_by_qid: dict[str, dict]) -> dict:
    levels = ("L1", "L2", "L3", "ALL")
    out = {}
    check_cols = (
        "independent_meaning",
        "independent_evidence",
        "independent_conclusion",
        "assessment",
    )
    for lv in levels:
        sub = [
            r for r in rows_by_qid.values()
            if lv == "ALL" or (r.get("level") or "").strip() == lv
        ]
        n = len(sub)
        lv_stats = {"n": n}
        for col in check_cols:
            normed = [normalize_label(r.get(col, "")) for r in sub]
            c = Counter(normed)
            valid = c["PASS"] + c["FAIL"]
            lv_stats[col] = {
                "counts": dict(c),
                "pass_rate": round(c["PASS"] / valid, 4) if valid else None,
            }
        # Optional human timing & lookup_steps (for RQ3)
        times = []
        steps = []
        for r in sub:
            t_raw = (r.get("elapsed_seconds") or "").strip()
            s_raw = (r.get("lookup_steps") or "").strip()
            if t_raw:
                try:
                    times.append(float(t_raw))
                except ValueError:
                    pass
            if s_raw:
                try:
                    steps.append(float(s_raw))
                except ValueError:
                    pass
        if times:
            lv_stats["elapsed_seconds"] = {
                "n": len(times),
                "mean": round(statistics.mean(times), 2),
                "median": round(statistics.median(times), 2),
            }
        if steps:
            lv_stats["lookup_steps"] = {
                "n": len(steps),
                "mean": round(statistics.mean(steps), 2),
                "median": round(statistics.median(steps), 2),
            }
        out[lv] = lv_stats
    return out


def score_reviews(path_a: Path, path_b: Path | None = None) -> dict:
    ra = load_review_csv(path_a)
    report = {"reviewer_a": summarize_single(ra)}
    if path_b is not None:
        rb = load_review_csv(path_b)
        report["reviewer_b"] = summarize_single(rb)
        shared_qids = sorted(set(ra) & set(rb))
        agreement = {}
        for lv in ("L1", "L2", "L3", "ALL"):
            sub_qids = [
                q for q in shared_qids
                if lv == "ALL" or (ra[q].get("level") or "").strip() == lv
            ]
            lv_ag = {"n": len(sub_qids)}
            for col in ("independent_meaning", "independent_evidence", "independent_conclusion", "assessment"):
                la = [normalize_label(ra[q].get(col, "")) for q in sub_qids]
                lb = [normalize_label(rb[q].get(col, "")) for q in sub_qids]
                raw_agree = sum(1 for a, b in zip(la, lb) if a == b) / len(sub_qids) if sub_qids else None
                lv_ag[col] = {
                    "raw_agreement": round(raw_agree, 4) if raw_agree is not None else None,
                    "cohen_kappa": cohen_kappa(la, lb),
                }
            agreement[lv] = lv_ag
        report["inter_reviewer_agreement"] = agreement
    return report


def run_self_test() -> None:
    import tempfile

    # Create synthetic dual-reviewer CSVs with known agreement & timing
    template_path = Path(__file__).resolve().parent / "blind_review_template.csv"
    with template_path.open("r", encoding="utf-8-sig", newline="") as f:
        base_rows = list(csv.DictReader(f))
    assert len(base_rows) == 200, f"Expected 200 template rows, got {len(base_rows)}"

    with tempfile.TemporaryDirectory() as tmp:
        pa = Path(tmp) / "rev_a.csv"
        pb = Path(tmp) / "rev_b.csv"
        fields = list(base_rows[0].keys()) + ["elapsed_seconds", "lookup_steps"]
        rows_a, rows_b = [], []
        for idx, r in enumerate(base_rows):
            lv = r["level"]
            t_base = {"L1": 25.0, "L2": 65.0, "L3": 145.0}[lv]
            s_base = {"L1": 1, "L2": 3, "L3": 6}[lv]
            ra = dict(r)
            rb = dict(r)
            # 190 both PASS, 6 both FAIL, 4 disagree -> expected kappa > 0.70
            if idx < 6:
                status_a = status_b = "FAIL"
            elif idx < 10:
                status_a, status_b = "PASS", "FAIL"
            else:
                status_a = status_b = "PASS"
            for col in ("independent_meaning", "independent_evidence", "independent_conclusion", "assessment"):
                ra[col] = status_a
                rb[col] = status_b
            ra["reviewer"], rb["reviewer"] = "R1", "R2"
            ra["elapsed_seconds"], rb["elapsed_seconds"] = str(t_base + (idx % 5)), str(t_base + 3 + (idx % 5))
            ra["lookup_steps"], rb["lookup_steps"] = str(s_base), str(s_base)
            rows_a.append(ra)
            rows_b.append(rb)
        for p, rows in ((pa, rows_a), (pb, rows_b)):
            with p.open("w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=fields)
                w.writeheader()
                w.writerows(rows)

        res = score_reviews(pa, pb)
        k_all = res["inter_reviewer_agreement"]["ALL"]["assessment"]["cohen_kappa"]
        assert res["reviewer_a"]["ALL"]["assessment"]["pass_rate"] == 0.97
        assert res["reviewer_b"]["ALL"]["assessment"]["pass_rate"] == 0.95
        assert k_all is not None and 0.70 <= k_all <= 0.80, f"Unexpected kappa: {k_all}"
        assert res["reviewer_a"]["L1"]["elapsed_seconds"]["mean"] < res["reviewer_a"]["L2"]["elapsed_seconds"]["mean"] < res["reviewer_a"]["L3"]["elapsed_seconds"]["mean"]
        print(f"SELF-TEST PASSED: n=200, revA_pass=0.97, revB_pass=0.95, kappa={k_all}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--reviewer-a", type=Path, help="Path to reviewer A CSV")
    ap.add_argument("--reviewer-b", type=Path, default=None, help="Optional path to reviewer B CSV")
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    ap.add_argument("--self-test", action="store_true", help="Run synthetic unit test")
    args = ap.parse_args()

    if args.self_test:
        run_self_test()
        return
    if not args.reviewer_a:
        ap.error("--reviewer-a is required unless --self-test is set")
    res = score_reviews(args.reviewer_a, args.reviewer_b)
    txt = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        args.out.write_text(txt + "\n", encoding="utf-8")
    print(txt)


if __name__ == "__main__":
    main()
