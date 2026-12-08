"""Create a blank review sheet. Question locators are JSON Pointers relative to the V3 root.

Randomly ordered blocks of five scenarios each contribute two L1 and three L2
questions, plus one L3 per scenario. Within each selected level, choose one
question by a separate hash ranking. With a randomly chosen seed, the marginal
inclusion rates in this 2/3/5 design are (2/5)/2, (3/5)/3 and 1/5.
The default seed fixes one reproducible sample.
"""

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LEVEL_SIZES = {"L1": 2, "L2": 3, "L3": 5}
REVIEW_FIELDS = (
    "independent_meaning", "independent_evidence", "independent_conclusion",
    "review_scope", "assessment", "reviewer", "review_date", "version",
)
FIELDS = ("scenario_id", "question_id", "level", "public_question_locator", *REVIEW_FIELDS)


def rank(seed, purpose, item_id):
    key = json.dumps([seed, purpose, item_id], ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(key).digest(), item_id


def sample_questions(questions, seed, source_locator):
    scenarios = {}
    question_ids = set()
    for index, item in enumerate(questions):
        scenario, qid, level = item["scenario_id"], item["question_id"], item["level"]
        if qid in question_ids:
            raise ValueError(f"Duplicate question ID: {qid}")
        if level not in LEVEL_SIZES:
            raise ValueError(f"Unknown level for {qid}: {level}")
        question_ids.add(qid)
        levels = scenarios.setdefault(scenario, {})
        levels.setdefault(level, []).append((qid, index))

    if not scenarios or len(scenarios) % 5:
        raise ValueError("The balanced design requires a positive multiple of five scenarios.")
    selected = []
    ordered = sorted(scenarios, key=lambda s: rank(seed, "scenario-order", s))
    for position, scenario in enumerate(ordered):
        levels = scenarios[scenario]
        if {level: len(pool) for level, pool in levels.items()} != LEVEL_SIZES:
            raise ValueError(f"{scenario} must have 2 L1, 3 L2 and 5 L3 questions.")
        other_level = "L1" if position % 5 < 2 else "L2"
        for level in (other_level, "L3"):
            qid, index = min(levels[level], key=lambda q: rank(seed, "selection", q[0]))
            selected.append({
                "scenario_id": scenario,
                "question_id": qid,
                "level": level,
                "public_question_locator": f"{source_locator}#/{index}/question",
            })
    return sorted(selected, key=lambda row: rank(seed, "sheet-order", row["question_id"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=Path, default=ROOT / "dataset/agent_visible/questions.json")
    parser.add_argument("--output", type=Path, default=HERE / "blind_review_template.csv")
    parser.add_argument("--seed", default="v3-blind-review-1")
    args = parser.parse_args()

    with args.questions.open(encoding="utf-8") as source:
        rows = sample_questions(json.load(source), args.seed, os.path.relpath(args.questions.resolve(), ROOT))
    try:
        with args.output.open("x", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
    except FileExistsError:
        parser.exit(1, f"Review sheet already exists at {args.output}. Choose an unused --output path.\n")
    print(f"Wrote {len(rows)} blank review rows to {args.output}")


if __name__ == "__main__":
    main()
