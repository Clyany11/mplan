"""Audit release identity, record alignment, reference integrity and observation provenance.

Run with Python 3. Uses the public question text to recover the track and cutoff.
This checks evidence fields. It does not reconstruct the complete decision answer.
"""

import csv
import hashlib
import json
import re
from collections import Counter
from pathlib import Path


OUT = Path(__file__).resolve().parent
ROOT = OUT.parent
DS = ROOT / "dataset"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def index(rows, key):
    by_id = {row[key]: row for row in rows}
    if len(by_id) != len(rows):
        raise ValueError(f"Duplicate {key}")
    return by_id


def observation_check(question, records, gold):
    times = set(re.findall(r"T\s*0\s*[+＋]\s*(\d+)", question, re.I))
    tracks = set(re.findall(r"TRK-SCN_\d+-W\d+", question, re.I))
    if len(times) != 1 or len(tracks) != 1:
        return "CHECK", "CHECK", "CHECK"
    cutoff = int(times.pop())
    track = tracks.pop().upper()
    eligible = [
        item for item in records
        if item["track_id"] == track and item["received_at_s"] <= cutoff
        and item["report_quality"] == "有效" and item["source_status_at_receipt"] == "可用"
    ]
    evidence = gold.get("sensor_evidence", {})
    ids = sorted(item["observation_id"] for item in eligible)
    groups = {item["independence_group"] for item in eligible}
    return (
        mark((cutoff, track) == (evidence.get("as_of_s"), evidence.get("track_id"))),
        mark(ids == sorted(evidence.get("observation_ids", [])) == sorted(gold["evidence_refs"])),
        mark(len(groups) == evidence.get("independent_source_count")),
    )


def mark(condition):
    return "PASS" if condition else "CHECK"


def main():
    manifest = read(DS / "manifest.json")
    public = index(read(DS / "agent_visible/questions.json"), "question_id")
    questions = index(read(DS / "questions_visible.json"), "question_id")
    labels = index(read(DS / "gold_hidden.json"), "question_id")
    if public.keys() != questions.keys() or public.keys() != labels.keys():
        raise ValueError("Public IDs, internal question IDs and gold IDs differ")
    kb = read(DS / "kb_snapshot.json")
    entity_ids = {row[field] for table, field in (
        ("equipment", "equipment_id"), ("platforms", "platform_id"), ("locations", "location_id")
    ) for row in kb[table]}
    rules = {r["id"] for r in read(DS / "agent_visible/observation_rules.json")["rules"]}
    rules.update(r["rule_id"] for r in read(DS / "agent_visible/l3_rules.json")["rules"])
    rules.update(r["rule_id"] for r in read(DS / "agent_visible/rule_catalog.json")["runtime_rules"])
    paths = {DS / name for name in (
        "manifest.json", "kb_snapshot.json", "questions_visible.json", "gold_hidden.json",
        "agent_visible/questions.json", "agent_visible/rule_catalog.json",
        "agent_visible/observation_rules.json", "agent_visible/l3_rules.json",
        "independent_validation_report.json",
    )}
    hashes = {}
    for name, expected in manifest["source_hashes"].items():
        path = ROOT / "data" / name
        hashes[name] = {"manifest": expected, "actual": sha(path)}
        paths.add(path)
    old_report = ROOT / "docs/CALCULATION_REPORT_V3.md"
    paths.add(old_report)
    parts = re.split(r"(?m)^#### (SCN_\d+_L\d_\d+) [^\n]+\n", old_report.read_text(encoding="utf-8"))
    report_questions = {}
    for qid, body in zip(parts[1::2], parts[2::2]):
        match = re.search(r"\*\*题目\*\*[：:]\s*([^\n]+)", body)
        if match:
            report_questions[qid] = match[1].strip()

    evidence_rows = []
    for sid in sorted({q["scenario_id"] for q in public.values()}):
        folder = DS / "scenarios" / sid
        paths.update(folder / name for name in ("questions.json", "gold_hidden.json", "runtime_state.json"))
        local_q = index(read(folder / "questions.json"), "question_id")
        local_g = index(read(folder / "gold_hidden.json"), "question_id")
        scenario_ids = {qid for qid, q in public.items() if q["scenario_id"] == sid}
        if scenario_ids != local_q.keys() or scenario_ids != local_g.keys():
            raise ValueError(f"{sid}: scenario and global IDs differ")
        observations = read(folder / "runtime_state.json")["observations"]
        obs_ids = set(index(observations, "observation_id"))
        for qid in sorted(scenario_ids):
            q, g = public[qid], labels[qid]
            refs = g["evidence_refs"]
            l3 = q["level"] == "L3"
            scope, observations_match, groups = (
                observation_check(q["question"], observations, g) if l3 else ("NA",) * 3
            )
            evidence_rows.append({
                "question_id": qid, "level": q["level"],
                "record_alignment": mark(q["question"] == g["question"] == questions[qid]["question"]
                    and q["level"] == g["level"] == questions[qid]["level"]
                    and questions[qid] == local_q[qid] and g == local_g[qid] and bool(g["answer"])),
                "evidence_ids_resolve": mark(set(refs) <= (obs_ids if l3 else entity_ids)
                    and (l3 or bool(refs))),
                "cited_rule_ids_resolve": mark(set(g["rule_refs"]) <= rules) if g["rule_refs"] else "NA",
                "public_text_track_and_cutoff": scope, "eligible_observation_ids": observations_match,
                "independent_group_count": groups,
                "calculation_report_question": "MATCH" if report_questions.get(qid) == q["question"]
                    else ("DIFFERENT" if qid in report_questions else "MISSING"),
            })

    counts = {key: dict(Counter(row[key] for row in evidence_rows))
              for key in evidence_rows[0] if key not in {"level", "question_id"}}
    file_hashes = {str(p.relative_to(ROOT)): sha(p) for p in sorted(paths)}
    digest = hashlib.sha256(json.dumps(file_hashes, sort_keys=True).encode()).hexdigest()
    summary = {
        "release": manifest["dataset_version"], "audit_input_digest": digest,
        "audit_script_sha256": sha(Path(__file__)), "source_sha256": hashes,
        "source_hash_matches": sum(h["actual"] == h["manifest"] for h in hashes.values()),
        "row_count": len(evidence_rows), "levels": dict(Counter(r["level"] for r in evidence_rows)),
        "checks": counts,
        "scope": "题答对应、引用有效性；L3 观测字段由公开题面与原始记录复算；核对计算报告题面版本。",
        "input_files_sha256": file_hashes,
    }
    with (OUT / "evidence_by_question.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(evidence_rows[0]))
        writer.writeheader()
        writer.writerows(evidence_rows)
    (OUT / "evidence_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(counts, ensure_ascii=False))
    if summary["source_hash_matches"] != len(hashes) or any("CHECK" in tally for tally in counts.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
