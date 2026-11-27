#!/usr/bin/env python3
"""按文件白名单导出答题包；不复制源代码、隐藏答案、审计报告或KB快照。"""
import argparse
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent


def export_agent(source, dest, split="all"):
    source, dest = Path(source).resolve(), Path(dest).resolve()
    if dest == source or source in dest.parents or dest in source.parents:
        raise ValueError("答题包必须与原始dataset目录分离")
    if split not in {"all", "train", "dev", "test"}:
        raise ValueError("未知切分")
    if dest.exists():
        raise FileExistsError("目的目录已存在，拒绝混入旧文件: " + str(dest))
    qpath = source / ("questions_visible.json" if split == "all" else f"splits/{split}_questions.json")
    questions = json.loads(qpath.read_text(encoding="utf-8"))
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    if not manifest.get("validated"):
        raise ValueError("只能导出已通过完整校验的数据集")
    from validate_v2 import validate
    if not validate(source)["全部通过"]:
        raise ValueError("导出前复核失败，源数据已变更或不完整")
    # 目的目录必须全新，避免残留旧版答案或误删用户文件。
    dest.mkdir(parents=True, exist_ok=False)
    by_scene = {}
    for q in questions:
        by_scene.setdefault(q["scenario_id"], []).append(q)
    for sid, rows in by_scene.items():
        scene_dir = dest / "scenarios" / sid
        scene_dir.mkdir(parents=True)
        shutil.copyfile(source / "scenarios" / sid / "scenario.json", scene_dir / "scenario.json")
        shutil.copyfile(source / "scenarios" / sid / "observations.json", scene_dir / "observations.json")
        (scene_dir / "questions.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    shutil.copyfile(qpath, dest / "questions.json")
    for filename in ("rule_catalog.json", "l4_rules.json", "observation_rules.json"):
        shutil.copyfile(source / "agent_visible" / filename, dest / filename)
    public_manifest = {k: manifest[k] for k in ("dataset_version", "rule_set_id", "source_hashes", "tools",
                                                  "l3_definition", "l4_definition",
                                                  "observation_schema_version")}
    public_manifest.update(split=split, scenario_count=len(by_scene), question_count=len(questions),
                           source_access="通过评测工具访问SQL/Cypher知识库；场景与规则为公开输入")
    (dest / "manifest.json").write_text(json.dumps(public_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return public_manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "dataset")
    parser.add_argument("--dest", type=Path, required=True)
    parser.add_argument("--split", choices=("all", "train", "dev", "test"), default="all")
    args = parser.parse_args()
    print(json.dumps(export_agent(args.source, args.dest, args.split), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
