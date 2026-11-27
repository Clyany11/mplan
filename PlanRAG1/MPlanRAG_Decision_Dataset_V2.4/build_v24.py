#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一键构建完整的 MPlanRAG Decision Dataset V2.4.0。"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from build import build_dataset
from upgrade_semantics_v24 import upgrade
from validate_v2 import validate


def build_v24(dest: Path):
    dest = Path(dest).resolve()
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    build_dataset(dest, validate=False)
    upgrade(dest)
    report = validate(dest)
    (dest / "validation_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
    manifest["validated"] = bool(report["全部通过"])
    manifest["validation_status"] = "passed" if report["全部通过"] else "failed"
    manifest["validation_checks"] = len(report["检查项"])
    (dest / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if not report["全部通过"]:
        raise RuntimeError("V2.4 校验失败，详见 validation_report.json")
    return manifest, report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", type=Path, default=ROOT / "dataset")
    args = ap.parse_args()
    manifest, report = build_v24(args.dest)
    print(json.dumps({
        "dataset_version": manifest["dataset_version"],
        "scenario_count": manifest["scenario_count"],
        "question_count": manifest["question_count"],
        "level_counts": manifest["level_counts"],
        "track_count": manifest["track_count"],
        "observation_count": manifest["observation_count"],
        "validation_status": manifest["validation_status"],
        "validation_checks": manifest["validation_checks"],
        "failed_count": report["失败项数"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
