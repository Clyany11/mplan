#!/usr/bin/env python3
"""按文件白名单导出 V2.4 答题包；严格隔离 runtime_state、隐藏真值、Gold 与 KB 快照。"""
import argparse
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent

FORBIDDEN_EXPORT_KEYS = frozenset({
    "observations",
    "source_availability",
    "observation_source_availability",
    "overlays",
    "tracks",
    "gold",
    "reasoning_step",
    "question_explicit",
})


def _assert_no_forbidden_keys(obj, path: Path) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in FORBIDDEN_EXPORT_KEYS:
                raise ValueError(f"导出文件存在泄漏字段 {path}: {k}")
            _assert_no_forbidden_keys(v, path)
    elif isinstance(obj, list):
        for item in obj:
            _assert_no_forbidden_keys(item, path)


def export_agent(source, dest, split="all"):
    source, dest = Path(source).resolve(), Path(dest).resolve()
    if dest == source or source in dest.parents or dest in source.parents:
        raise ValueError("答题包必须与原始dataset目录分离")
    if split not in {"all", "train", "dev", "test"}:
        raise ValueError("未知切分")
    if dest.exists():
        raise FileExistsError("目的目录已存在，拒绝混入旧文件: " + str(dest))
    qpath = source / ("questions_visible.json" if split == "all" else f"splits/{split}_questions.json")
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    if not qpath.exists():
        if manifest.get("split_mode") == "unsplit":
            raise ValueError("当前数据集为未切分全量模式，请使用 --split all")
        raise FileNotFoundError(f"缺少切分文件: {qpath}")
    questions = json.loads(qpath.read_text(encoding="utf-8"))
    if not manifest.get("validated"):
        raise ValueError("只能导出已通过完整校验的数据集")
    from validate_v2 import validate
    if not validate(source)["全部通过"]:
        raise ValueError("导出前复核失败，源数据已变更或不完整")
    dest.mkdir(parents=True, exist_ok=False)
    by_scene = {}
    for q in questions:
        by_scene.setdefault(q["scenario_id"], []).append(q)
    for sid, rows in by_scene.items():
        scene_dir = dest / "scenarios" / sid
        scene_dir.mkdir(parents=True)
        pub_src = source / "scenarios" / sid / "scenario_public.json"
        if not pub_src.exists():
            raise FileNotFoundError(f"缺少纯净公开场景文件: {pub_src}")
        shutil.copyfile(pub_src, scene_dir / "scenario.json")
        (scene_dir / "questions.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    shutil.copyfile(qpath, dest / "questions.json")
    for filename in ("rule_catalog.json", "l4_rules.json", "observation_rules.json"):
        shutil.copyfile(source / "agent_visible" / filename, dest / filename)
    public_manifest = {
        k: manifest[k]
        for k in (
            "dataset_version", "rule_set_id", "source_hashes", "tools",
            "l3_definition", "l4_definition", "observation_schema_version",
        )
    }
    public_manifest.update(
        split=split,
        scenario_count=len(by_scene),
        question_count=len(questions),
        source_access="通过评测工具受控访问SQL/Cypher/观测/动态状态；静态导出包仅含纯净背景与题面",
    )
    (dest / "manifest.json").write_text(
        json.dumps(public_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    for jpath in sorted(dest.rglob("*.json")):
        _assert_no_forbidden_keys(json.loads(jpath.read_text(encoding="utf-8")), jpath)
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
