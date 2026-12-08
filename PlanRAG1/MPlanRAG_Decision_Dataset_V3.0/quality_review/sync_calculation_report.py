#!/usr/bin/env python3
"""Synchronize question texts in docs/CALCULATION_REPORT_V3.md with dataset/questions_visible.json."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORT_PATH = ROOT / "docs" / "CALCULATION_REPORT_V3.md"
QUESTIONS_PATH = ROOT / "dataset" / "questions_visible.json"

HEADER_RE = re.compile(r"(?m)^#### (SCN_\d+_L\d_\d+) [^\n]+\n")
QUESTION_LINE_RE = re.compile(r"(?m)^(\*\*题目\*\*[：:]\s*)([^\n]+)$")


def sync_report() -> tuple[int, int]:
    questions = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))
    q_by_id = {q["question_id"]: q["question"].strip() for q in questions}
    if len(q_by_id) != 1000:
        raise ValueError(f"Expected 1000 questions, got {len(q_by_id)}")

    text = REPORT_PATH.read_text(encoding="utf-8")
    matches = list(HEADER_RE.finditer(text))
    if len(matches) != 1000:
        raise ValueError(f"Expected 1000 sections in report, got {len(matches)}")

    out_parts = []
    header = text[:matches[0].start()]
    sync_note = "- 题面同步状态：已同步至 `questions_visible.json` 最新改写版（1,000 / 1,000）\n"
    if "题面同步状态：" not in header:
        header = header.replace(
            "- 本报告由脚本从",
            sync_note + "- 本报告由脚本从",
            1,
        )
    out_parts.append(header)

    updated = 0
    matched = 0
    for idx, m in enumerate(matches):
        qid = m.group(1)
        if qid not in q_by_id:
            raise KeyError(f"Unknown question_id in report: {qid}")
        sec_start = m.start()
        sec_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        section = text[sec_start:sec_end]
        target_q = q_by_id[qid]

        qm = QUESTION_LINE_RE.search(section)
        if not qm:
            raise ValueError(f"Question line missing in section {qid}")
        matched += 1
        if qm.group(2).strip() != target_q:
            updated += 1
        new_section = (
            section[:qm.start()]
            + qm.group(1)
            + target_q
            + section[qm.end():]
        )
        out_parts.append(new_section)

    REPORT_PATH.write_text("".join(out_parts), encoding="utf-8")
    return matched, updated


if __name__ == "__main__":
    matched, updated = sync_report()
    print(f"Synced CALCULATION_REPORT_V3.md: matched={matched}, updated={updated}")
