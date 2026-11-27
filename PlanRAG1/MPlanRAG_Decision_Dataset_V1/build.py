# -*- coding: utf-8 -*-
"""build.py — MPlanRAG Decision Dataset V1（v3.2 路线B）唯一构建入口。

流水线（全部自包含，不读取旧版数据集目录）：

   1. L4 生成     src/l4_scenario_gen 生成 320 个演训场景 / 1600 道题，
                  金标准由拦截链 Oracle 独立复算；
   2. L1-L3 基底  src/l1_l3 按 10 个场景家族 × 40 个场景生成 2400 道题；
   3. 组装        把 L4 行追加到对应场景，重建聚合视图与 train/dev/test；
   4. 清理        删除旧 L4（VRES）残留行与全部行的 target_id 首字段；
   5. 冻结        L1-L3 非 L4 行摘要落盘 l1_l3_integrity.json；
   6. 校验        validate_l4_dataset 逐题复算，写 validation_report.json。

产物：dataset/（4000 题 / 400 场景，L1-L3 2400 + L4 1600）。

用法：python build.py [--dest DIR] [--skip-validate]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, Optional

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.common import (append_l4_rows, drop_vres_lines, make_splits,
                        non_l4_line_digest, read_text_exact, routeb_to_scn,
                        strip_target_id_text, write_json, write_jsonl,
                        write_text_exact)
from src.config import (BASE_VERSION, CYPHER, DATASET_DIR, DATASET_VERSION,
                        FAMILY_BY_PREFIX, L4_ORACLE_VERSION, L4_PROVENANCE,
                        L4_RULE_SET_ID, RULES_V2, SCENARIOS_PER_FAMILY, SEED,
                        SQL)
from src.l1_l3.core import build as build_l1_l3
from src.l4_interception_oracle import L4InterceptionOracle
from src.l4_question_writer import L4QuestionWriter
from src.l4_scenario_gen import L4ScenarioGenerator
from src.l4_world_store import L4WorldStore
from src.records import l4_gold_row, l4_question_row, l4_scenario_context
from validate_l4_dataset import audit

# L1-L3 行的冻结视图：聚合题目/答案 + 参与 L4 插入的 320 个场景
AGG_VIEWS = ("questions_visible.jsonl", "agent_visible/questions.jsonl",
             "gold_hidden.jsonl")


def _scenario_ids(dest: Path) -> list:
    rows = read_text_exact(dest / "scenario_index.jsonl").splitlines()
    return [json.loads(x)["scenario_id"] for x in rows if x.strip()]


def _rebuild_aggregate_views(dest: Path) -> None:
    """按 scenario_index 顺序拼接各场景原始行（保留 L1-L3/L4 的既有字节格式）。"""
    for src_name, out_rel in (("questions.jsonl", "questions_visible.jsonl"),
                              ("questions.jsonl", "agent_visible/questions.jsonl"),
                              ("gold_hidden.jsonl", "gold_hidden.jsonl")):
        chunks = [read_text_exact(dest / "scenarios" / sid / src_name)
                  for sid in _scenario_ids(dest)]
        write_text_exact(dest / out_rel,
                         "".join(c if c.endswith("\n") else c + "\n"
                                 for c in chunks))


def _refresh_task_counts(dest: Path, context_by_scn: dict) -> None:
    """scenario_index 的 task_count 补上 L4 题数（L1-L3 基底只统计到 L3）。"""
    path = dest / "scenario_index.jsonl"
    rows = [json.loads(x) for x in read_text_exact(path).splitlines() if x.strip()]
    for row in rows:
        ctx = context_by_scn.get(row["scenario_id"])
        if ctx is not None:
            row["task_count"] += len(ctx["events"])
    write_jsonl(path, rows)


def _count_l4_rows(path: Path) -> int:
    return sum(1 for line in read_text_exact(path).splitlines()
               if line.strip() and json.loads(line).get("level") == "L4")


def build(dest: Optional[Path] = None, *, validate: bool = True) -> dict:
    dest = Path(dest) if dest else DATASET_DIR

    # ---- 1. L4 路线B 生成（确定性，先算后写） -------------------------
    for path in (SQL, CYPHER, RULES_V2):
        if not path.exists():
            raise FileNotFoundError("缺少知识库文件: %s" % path)
    store = L4WorldStore(SQL, CYPHER, RULES_V2)
    oracle = L4InterceptionOracle(store)
    scenarios = L4ScenarioGenerator(store, oracle).generate()
    samples = L4QuestionWriter(store).write_all(scenarios)
    kb_version, kb_hash = store.kb_fingerprint()
    kb_fingerprint = {"kb_version": kb_version, "kb_hash": kb_hash}

    # ---- 2. L1-L3 基底 ------------------------------------------------
    if dest.exists():
        shutil.rmtree(dest)
    manifest = build_l1_l3(dest, SCENARIOS_PER_FAMILY, SEED)
    if not manifest["passed"]:
        raise RuntimeError("L1-L3 结构自检未通过: %s" % manifest["validation_errors"])

    scenario_family = {row["scenario_id"]: row["family"]
                       for row in (json.loads(x) for x in
                                   read_text_exact(dest / "scenario_index.jsonl")
                                   .splitlines() if x.strip())}
    l4_scn_ids = sorted({routeb_to_scn(sc["scenario_id"]) for sc in scenarios})
    freeze_views = list(AGG_VIEWS) + \
        ["scenarios/%s/questions.jsonl" % sid for sid in l4_scn_ids] + \
        ["scenarios/%s/gold_hidden.jsonl" % sid for sid in l4_scn_ids]
    l1_l3_before = {}
    for rel in freeze_views:
        count, digest = non_l4_line_digest(read_text_exact(dest / rel))
        l1_l3_before[rel] = {"l1_l3_line_count": count, "sha256": digest}

    # ---- 3. L4 行构造（S{N}_{slot} -> SCN 场景） ----------------------
    samples_by_rb = {}
    for sample in samples:
        rb_sid, index = sample["task_id"].split("_L4_")
        samples_by_rb[(rb_sid, int(index))] = sample

    question_rows: Dict[str, dict] = {}
    gold_rows: Dict[str, dict] = {}
    context_by_scn: Dict[str, dict] = {}
    status_counts = Counter()
    for rb_scenario in scenarios:
        prefix, _slot = rb_scenario["scenario_id"].split("_")
        sid = routeb_to_scn(rb_scenario["scenario_id"])
        if scenario_family.get(sid) != FAMILY_BY_PREFIX[prefix]:
            raise RuntimeError("家族映射不一致: %s(%s) != %s"
                               % (sid, scenario_family.get(sid),
                                  FAMILY_BY_PREFIX[prefix]))
        task_id_by_index = {}
        for event in rb_scenario["events"]:
            index = event["event_index"]
            sample = samples_by_rb[(rb_scenario["scenario_id"], index)]
            task_id = "%s_L4_%02d" % (sid, index)
            task_id_by_index[index] = task_id
            question_rows[task_id] = l4_question_row(sid, task_id, event, sample)
            gold_rows[task_id] = l4_gold_row(sid, task_id, event, sample)
            status_counts[sample["gold"]["decision_status"]] += 1
        context_by_scn[sid] = l4_scenario_context(rb_scenario, sid,
                                                  task_id_by_index, kb_fingerprint)

    # ---- 4. 写入场景：追加 L4 行 + l4_routeB.json ----------------------
    inserted = {}
    for sid, context in sorted(context_by_scn.items()):
        for name, rows in (("questions.jsonl", question_rows),
                           ("gold_hidden.jsonl", gold_rows)):
            chose = [rows[ev["task_id"]] for ev in context["events"]]
            path = dest / "scenarios" / sid / name
            write_text_exact(path, append_l4_rows(read_text_exact(path), chose))
            inserted["scenarios/%s/%s" % (sid, name)] = len(chose)
        write_json(dest / "scenarios" / sid / "l4_routeB.json", context,
                   sort_keys=False)

    # ---- 5. 重建聚合视图（含 L4 行） ----------------------------------
    _refresh_task_counts(dest, context_by_scn)
    _rebuild_aggregate_views(dest)
    for rel in AGG_VIEWS:
        inserted[rel] = _count_l4_rows(dest / rel)

    # ---- 6. 清理旧 L4（VRES 行政审核）残留 -----------------------------
    residue = Counter()
    for scn_dir in sorted((dest / "scenarios").iterdir()):
        if not scn_dir.is_dir():
            continue
        for name, kind in (("events_hidden.jsonl", "event"),
                           ("reference_tool_trace_hidden.jsonl", "trace")):
            path = scn_dir / name
            if not path.is_file():
                continue
            text, dropped = drop_vres_lines(read_text_exact(path), kind)
            write_text_exact(path, text)
            residue[name] += dropped

    # ---- 7. 删除所有 jsonl 行的 target_id 首字段 -----------------------
    stripped_counts = Counter()
    for path in sorted(dest.rglob("*.jsonl")):
        rel = path.relative_to(dest).as_posix()
        text, n = strip_target_id_text(read_text_exact(path))
        if not n:
            continue
        write_text_exact(path, text)
        key = "scenarios/*/" + path.name if rel.startswith("scenarios/") else rel
        stripped_counts[key] += n

    # ---- 8. L1-L3 冻结后验 --------------------------------------------
    integrity = {"digest_version": "1.0", "l1_l3_line_count": 0,
                 "l1_l3_sha256": None, "files": {},
                 "target_id_removed": True,
                 "target_id_stripped_rows": dict(stripped_counts)}
    digest = hashlib.sha256()
    total_lines = 0
    for rel in sorted(freeze_views):
        count, d = non_l4_line_digest(read_text_exact(dest / rel))
        base = l1_l3_before[rel]
        if count != base["l1_l3_line_count"] or d != base["sha256"]:
            raise RuntimeError("L1-L3 行被改动: %s" % rel)
        digest.update(d.encode("utf-8"))
        digest.update(str(count).encode("utf-8"))
        total_lines += count
        integrity["files"][rel] = {"l1_l3_line_count": count, "sha256": d}
    integrity["l1_l3_line_count"] = total_lines
    integrity["l1_l3_sha256"] = digest.hexdigest()
    write_json(dest / "l1_l3_integrity.json", integrity, sort_keys=False)

    # ---- 9. train/dev/test（同场景不跨组，按家族分层） ------------------
    make_splits(dest, SEED)

    # ---- 10. Agent 可见规则目录 ---------------------------------------
    rules_v2 = json.loads(read_text_exact(RULES_V2))
    rule_catalog_path = dest / "agent_visible" / "rule_catalog.json"
    catalog = json.loads(read_text_exact(rule_catalog_path))
    catalog["l4_rule_set"] = {
        "rule_set_id": L4_RULE_SET_ID,
        "oracle_version": L4_ORACLE_VERSION,
        "kb_fingerprint": kb_fingerprint,
        "precision": rules_v2.get("precision", {}),
        "rules": [{"id": r["id"], "text": r["v2_formal"],
                   "kind": r.get("kind", "")}
                  for r in rules_v2["rules"]],
    }
    write_json(rule_catalog_path, catalog, sort_keys=False)
    write_json(dest / "agent_visible" / "l4_rules.json", {
        "rule_set_id": L4_RULE_SET_ID,
        "oracle_version": L4_ORACLE_VERSION,
        "version": rules_v2.get("version", ""),
        "benchmark": rules_v2.get("benchmark", ""),
        "kb_fingerprint": kb_fingerprint,
        "precision": rules_v2.get("precision", {}),
        "note": "L4 拦截方案决策规则；与 rule_catalog.json 的 l4_rule_set 同源生成。",
        "rules": [{"id": r["id"], "text": r["v2_formal"],
                   "kind": r.get("kind", ""),
                   "enforcement": r.get("enforcement", "")}
                  for r in rules_v2["rules"]],
    }, sort_keys=False)

    # ---- 11. manifest（按最终 4000 题重算统计） ------------------------
    final_questions = [json.loads(x) for x in
                       read_text_exact(dest / "questions_visible.jsonl")
                       .splitlines() if x.strip()]
    level_counts = dict(sorted(Counter(r["level"] for r in final_questions).items()))
    family_counts = dict(Counter(scenario_family[r["scenario_id"]]
                                 for r in final_questions))
    unique_questions = len({r["question"] for r in final_questions})
    manifest.update({
        "version": DATASET_VERSION,
        "base_version": BASE_VERSION,
        "l4_variant": L4_PROVENANCE,
        "l4_oracle_version": L4_ORACLE_VERSION,
        "l4_rule_set_id": L4_RULE_SET_ID,
        "l4_task_count": sum(len(sc["events"]) for sc in scenarios),
        "l4_scenario_count": len(scenarios),
        "l4_kb_fingerprint": kb_fingerprint,
        "l4_decision_status_counts": dict(status_counts),
        "qa_count": len(final_questions),
        "level_counts": level_counts,
        "family_qa_counts": family_counts,
        "question_exact_unique_count": unique_questions,
        "questions_reused_across_scenarios": len(final_questions) - unique_questions,
        "l1_l3_frozen": True,
        "l1_l3_integrity_digest": integrity["l1_l3_sha256"],
        "legacy_vres_cleanup": dict(residue),
        "target_id_removed": True,
        "validation_pending": True,
        "passed": False,
        "notes": "L1-L3 由 src/l1_l3 确定性生成（2400 题），L4 由路线B 真实"
                 "装备拦截链 Oracle 生成（1600 题）；target_id 已从全部题目行"
                 "删除（task_id 为唯一主键）；旧 L4 的 VRES 事件与参考轨迹残留"
                 "行已清除，L1-L3 服务行不受影响。",
    })
    write_json(dest / "manifest.json", manifest)

    # ---- 12. 构建报告 --------------------------------------------------
    report = {
        "dataset_version": DATASET_VERSION,
        "l4_variant": L4_PROVENANCE,
        "source": "SELF_CONTAINED（src/l1_l3 + src/l4_*）",
        "dest_dataset": str(dest),
        "scenarios_total": len(scenario_family),
        "l4_scenarios": len(scenarios),
        "l4_rows_inserted": inserted,
        "l4_decision_status_counts": dict(status_counts),
        "l1_l3_line_count": total_lines,
        "l1_l3_sha256": integrity["l1_l3_sha256"],
        "kb_fingerprint": kb_fingerprint,
        "goal_sanitized_count": sum(1 for s in samples if s["goal_sanitized"]),
        "legacy_vres_cleanup": dict(residue),
        "target_id_removed": True,
        "target_id_stripped_rows": dict(stripped_counts),
        "generator_seed": SEED,
    }
    write_json(dest / "l4_routeb_build_report.json", report, sort_keys=False)

    # ---- 13. 独立校验 --------------------------------------------------
    if validate:
        report["validation"] = audit(dest, update_manifest=True)
        if not report["validation"]["passed"]:
            raise RuntimeError("数据集校验未通过，详见 validation_report.json")
        # 校验会写回 manifest.passed / validation_pending
        write_json(dest / "l4_routeb_build_report.json", report, sort_keys=False)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", default=None, help="目标数据集目录（默认 ./dataset）")
    parser.add_argument("--skip-validate", action="store_true",
                        help="跳过最后的独立校验")
    args = parser.parse_args()
    report = build(Path(args.dest) if args.dest else None,
                   validate=not args.skip_validate)
    print("构建完成 -> %s" % report["dest_dataset"])
    print("  场景 %d / L4 场景 %d"
          % (report["scenarios_total"], report["l4_scenarios"]))
    print("  L1-L3 冻结 %d 行, sha256=%s"
          % (report["l1_l3_line_count"], report["l1_l3_sha256"][:16]))
    print("  L4 决策状态: %s" % report["l4_decision_status_counts"])
    if "validation" in report:
        print("  校验: %d/%d 通过"
              % (report["validation"]["checks_passed"],
                 report["validation"]["checks_total"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
