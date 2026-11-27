# -*- coding: utf-8 -*-
"""validate_l4_dataset.py — v3.2 路线B 数据集 20 项校验器（阶段6）。

只读已落盘的数据集目录（不重新生成），逐项核验并写 validation_report.json：

 01 文件齐全
 02 全局 question/gold 行数一致、task_id 一一对应
 03 层级计数 = manifest level_counts（L1 400 / L2 800 / L3 1200 / L4 1600）
 04 400 场景；每场景 10 题 + 10 gold；320 场景含 L4
 05 路线B 场景映射：l4_routeB.json 存在、家族配额一致、task 槽位对齐
 06 L1-L3 冻结：非 L4 行级哈希 == l1_l3_integrity.json 记录值
 07 旧 L4（VRES）零残留：events/trace 无残留行，320 个场景含 l4_routeB.json
 08 L4 question 行 schema（键、level、rule_set_id、provenance）
 09 L4 gold 行 schema（oracle_version、verification_required、answer 字段）
 10 每场景 question/gold 行 task_id 集合一致（行序配对）
 11 全局视图一致：per-scenario == global == agent_visible == splits
 12 切分：400 场景全覆盖、无跨切分场景、行数 600/600/2800
 13 L4 题面七要素在场（平台/位置/威胁/距离/时点/目标/背景）
 14 L4 题面零泄漏（check_leakage 对全部 1600 题）
 15 required_sources ⊆ allowed_tools，且 zone 类任务含 zone_link_lookup
 16 gold rule_refs ⊆ rules_v2.json 规则 ID
 17 Gold 独立复算：Oracle.evaluate 逐题复现关键决策字段（1600/1600）
 18 五种决策状态全覆盖且计数 == 构建报告（1145/80/95/120/160）
 19 F7/F8 故障语义：INSUFFICIENT 仅出现在故障窗口内；恢复时点不得 INSUFFICIENT
 20 manifest 与构建报告一致（status 计数、指纹、冻结摘要、l1_l3_frozen）

用法：python validate_l4_dataset.py [--dataset DIR]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, Optional

ROOT = Path(__file__).resolve().parent
for _p in (ROOT, ROOT / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from src.common import (non_l4_line_digest, read_jsonl, read_text_exact,
                        routeb_to_scn)
from src.config import (FAMILY_BY_PREFIX, L4_ORACLE_VERSION, L4_PROVENANCE,
                        L4_RULE_SET_ID, RULES_V2, SQL, CYPHER,
                        ZONE_TASK_KINDS)
from src.records import (ANSWER_KEYS, GOLD_ROW_KEYS, QUESTION_ROW_KEYS,
                         RECOMPUTE_FIELDS)
from src.l4_world_store import L4WorldStore  # noqa: E402
from src.l4_interception_oracle import L4InterceptionOracle  # noqa: E402
from src.l4_question_writer import check_leakage  # noqa: E402

EXPECTED_STATUS_COUNTS = {
    "UNIQUE_CANDIDATE": 1145, "AMBIGUOUS": 80, "NO_ELIGIBLE_RESOURCE": 95,
    "THREAT_NOT_INTERCEPTABLE": 120, "INSUFFICIENT_EVIDENCE": 160,
}

REQUIRED_GLOBAL_FILES = (
    "manifest.json", "kb_snapshot.json", "common_rules.json",
    "questions_visible.jsonl", "gold_hidden.jsonl", "scenario_index.jsonl",
    "l1_l3_integrity.json", "l4_routeb_build_report.json",
    "agent_visible/questions.jsonl", "agent_visible/rule_catalog.json",
    "agent_visible/l4_rules.json",
    "splits/train_questions.jsonl", "splits/dev_questions.jsonl",
    "splits/test_questions.jsonl", "splits/split_manifest.json",
)


def cleaned_vres_digest(path: Path, kind: str):
    """旧 L4 VRES 残留行剔除后的行级摘要。

    :param kind: 'event'（events_hidden.jsonl，剔除 VIRTUAL_RESOURCE_* 事件行）
                 / 'trace'（reference_tool_trace_hidden.jsonl，
                 剔除 scenario.virtual_resources 调用行）
    :return: (剔除后摘要, 原文是否仍含 VRES 残留行)
    """
    digest = hashlib.sha256()
    has_residue = False
    for line in read_text_exact(path).splitlines(keepends=True):
        if line.strip():
            row = json.loads(line)
            if kind == "event":
                hit = str(row.get("kind", "")).startswith("VIRTUAL_RESOURCE")
            else:
                hit = row.get("action") == "scenario.virtual_resources"
            if hit:
                has_residue = True
                continue
        digest.update(line.encode("utf-8"))
    return digest.hexdigest(), has_residue


class _Check:
    """单条校验：check 函数返回 None(通过) 或错误说明列表。"""

    def __init__(self, dataset: Path):
        self.dataset = dataset
        self.manifest = json.loads(
            (dataset / "manifest.json").read_text(encoding="utf-8"))
        self.report_meta = json.loads(
            (dataset / "l4_routeb_build_report.json").read_text(
                encoding="utf-8"))
        self.integrity = json.loads(
            (dataset / "l1_l3_integrity.json").read_text(encoding="utf-8"))
        self.global_q = read_jsonl(dataset / "questions_visible.jsonl")
        self.global_g = read_jsonl(dataset / "gold_hidden.jsonl")
        self.agent_q = read_jsonl(dataset / "agent_visible/questions.jsonl")
        self.split_q = {name: read_jsonl(dataset / "splits" /
                                          f"{name}_questions.jsonl")
                        for name in ("train", "dev", "test")}
        self.scn_index = read_jsonl(dataset / "scenario_index.jsonl")
        self.rules_v2_ids = {r["id"] for r in
                             json.loads(RULES_V2.read_text(
                                 encoding="utf-8"))["rules"]}
        self.q_by_task = {r["task_id"]: r for r in self.global_q}
        self.g_by_task = {r["task_id"]: r for r in self.global_g}
        self._ctx_cache: Dict[str, Dict[str, dict]] = {}

    # ------------------------------------------------------------ checks

    def check_01_files(self):
        errors = []
        for rel in REQUIRED_GLOBAL_FILES:
            if not (self.dataset / rel).is_file():
                errors.append("缺少文件: %s" % rel)
        l4_scns = {r["scenario_id"] for r in self.global_q
                   if r["level"] == "L4"}
        for row in self.scn_index:
            sid = row["scenario_id"]
            required = ["scenario.json", "questions.jsonl",
                        "gold_hidden.jsonl", "observations.jsonl"]
            if sid in l4_scns:
                required.append("l4_routeB.json")
            for name in required:
                if not (self.dataset / "scenarios" / sid / name).is_file():
                    errors.append("场景 %s 缺少 %s" % (sid, name))
        return errors or None

    def check_02_row_counts(self):
        errors = []
        if len(self.global_q) != 4000:
            errors.append("全局 question 行数 %d != 4000" % len(self.global_q))
        if len(self.global_g) != 4000:
            errors.append("全局 gold 行数 %d != 4000" % len(self.global_g))
        if set(self.q_by_task) != set(self.g_by_task):
            errors.append("question/gold task_id 集合不一致: 差集 %s"
                          % sorted(set(self.q_by_task) ^ set(self.g_by_task))[:5])
        if len(set(self.q_by_task)) != len(self.global_q):
            errors.append("全局 task_id 有重复")
        return errors or None

    def check_03_level_counts(self):
        counts = Counter(r["level"] for r in self.global_q)
        expected = self.manifest["level_counts"]
        errors = []
        if dict(counts) != expected:
            errors.append("层级计数 %s != manifest %s" % (dict(counts), expected))
        return errors or None

    def check_04_scenarios(self):
        errors = []
        by_scn = defaultdict(list)
        for r in self.global_q:
            by_scn[r["scenario_id"]].append(r)
        if len(by_scn) != 400:
            errors.append("场景数 %d != 400" % len(by_scn))
        l4_scns = 0
        for sid, rows in by_scn.items():
            if len(rows) != 10:
                errors.append("%s question 行数 %d != 10" % (sid, len(rows)))
            gold_rows = read_jsonl(self.dataset / "scenarios" / sid /
                                   "gold_hidden.jsonl")
            if len(gold_rows) != 10:
                errors.append("%s gold 行数 %d != 10" % (sid, len(gold_rows)))
            if sum(1 for r in rows if r["level"] == "L4") > 0:
                l4_scns += 1
        if l4_scns != 320:
            errors.append("含 L4 场景数 %d != 320" % l4_scns)
        return errors or None

    def check_05_routeb_mapping(self):
        errors = []
        l4_scns = sorted({r["scenario_id"] for r in self.global_q
                          if r["level"] == "L4"})
        if len(l4_scns) != 320:
            errors.append("L4 场景数 %d != 320" % len(l4_scns))
        family_by_sid = {r["scenario_id"]: r["family"]
                         for r in self.scn_index}
        for sid in l4_scns:
            ctx_path = self.dataset / "scenarios" / sid / "l4_routeB.json"
            if not ctx_path.is_file():
                errors.append("%s 缺 l4_routeB.json" % sid)
                continue
            ctx = json.loads(ctx_path.read_text(encoding="utf-8"))
            prefix, slot = ctx["routeB_scenario_id"].split("_")
            if routeb_to_scn(ctx["routeB_scenario_id"]) != sid:
                errors.append("%s routeB 映射错误: %s"
                              % (sid, ctx["routeB_scenario_id"]))
            if family_by_sid.get(sid) != FAMILY_BY_PREFIX.get(prefix):
                errors.append("%s 家族不一致: %s" % (sid, prefix))
            n_rows = sum(1 for r in self.global_q
                         if r["scenario_id"] == sid and r["level"] == "L4")
            if n_rows != len(ctx["events"]):
                errors.append("%s L4 行数 %d != 事件数 %d"
                              % (sid, n_rows, len(ctx["events"])))
            for ev in ctx["events"]:
                if not ev["task_id"].startswith(sid + "_L4_"):
                    errors.append("%s 事件 task_id 槽位错误: %s"
                                  % (sid, ev["task_id"]))
        return errors or None

    def check_06_l1_l3_freeze(self):
        errors = []
        recorded = self.integrity["files"]
        for rel, base in sorted(recorded.items()):
            path = self.dataset / rel
            if not path.is_file():
                errors.append("冻结视图缺失: %s" % rel)
                continue
            count, digest = non_l4_line_digest(read_text_exact(path))
            if count != base["l1_l3_line_count"] or digest != base["sha256"]:
                errors.append("L1-L3 行被改动: %s" % rel)
        return errors or None

    def check_07_no_legacy_residue(self):
        """旧 L4（VRES 行政审核）残留必须为零，且 320 个场景各有一份 L4 定义。

        L1-L3 在组装中是否被改动由 check_06 的行级摘要负责；这里只关心
        旧 L4 事件（VIRTUAL_RESOURCE_*）与参考轨迹（scenario.virtual_resources）
        是否清理干净。
        """
        errors = []
        for scn_dir in sorted((self.dataset / "scenarios").iterdir()):
            if not scn_dir.is_dir():
                continue
            for name, kind in (("events_hidden.jsonl", "event"),
                               ("reference_tool_trace_hidden.jsonl", "trace")):
                path = scn_dir / name
                if not path.is_file():
                    continue
                _, has_residue = cleaned_vres_digest(path, kind)
                if has_residue:
                    errors.append("旧 L4 VRES 残留未清理: %s"
                                  % path.relative_to(self.dataset).as_posix())
        n_ctx = sum(1 for _ in (self.dataset / "scenarios").rglob(
            "l4_routeB.json"))
        if n_ctx != 320:
            errors.append("l4_routeB.json 数量 %d != 320" % n_ctx)
        return errors or None

    def check_08_question_schema(self):
        errors = []
        for r in self.global_q:
            if r["level"] != "L4":
                continue
            if set(r.keys()) != QUESTION_ROW_KEYS:
                errors.append("%s question 键错误: %s"
                              % (r["task_id"], sorted(set(r.keys()) ^
                                                      QUESTION_ROW_KEYS)))
                continue
            if r["rule_set_id"] != L4_RULE_SET_ID:
                errors.append("%s rule_set_id 错误" % r["task_id"])
            if r["provenance"] != L4_PROVENANCE:
                errors.append("%s provenance 错误" % r["task_id"])
        return errors or None

    def check_09_gold_schema(self):
        errors = []
        for r in self.global_g:
            if r["level"] != "L4":
                continue
            if set(r.keys()) != GOLD_ROW_KEYS:
                errors.append("%s gold 键错误" % r["task_id"])
                continue
            if set(r["answer"].keys()) != set(ANSWER_KEYS):
                errors.append("%s answer 键错误" % r["task_id"])
            if r["oracle_version"] != L4_ORACLE_VERSION:
                errors.append("%s oracle_version 错误" % r["task_id"])
            if r["verification_required"] is not True:
                errors.append("%s verification_required 非 true" % r["task_id"])
            if r["scenario_id"] != self.q_by_task[r["task_id"]]["scenario_id"]:
                errors.append("%s scenario_id 与 question 不一致" % r["task_id"])
        return errors or None

    def check_10_scenario_row_pairing(self):
        errors = []
        for row in self.scn_index:
            sid = row["scenario_id"]
            qs = read_jsonl(self.dataset / "scenarios" / sid / "questions.jsonl")
            gs = read_jsonl(self.dataset / "scenarios" / sid /
                            "gold_hidden.jsonl")
            if [q["task_id"] for q in qs] != [g["task_id"] for g in gs]:
                errors.append("%s question/gold 行序 task_id 不一致" % sid)
        return errors or None

    def check_11_views_consistent(self):
        errors = []
        per_scn_q, per_scn_g = {}, {}
        for row in self.scn_index:
            sid = row["scenario_id"]
            for r in read_jsonl(self.dataset / "scenarios" / sid /
                                 "questions.jsonl"):
                per_scn_q[r["task_id"]] = r
            for r in read_jsonl(self.dataset / "scenarios" / sid /
                                "gold_hidden.jsonl"):
                per_scn_g[r["task_id"]] = r
        if per_scn_q != self.q_by_task:
            errors.append("per-scenario question 与全局视图不一致")
        if per_scn_g != self.g_by_task:
            errors.append("per-scenario gold 与全局视图不一致")
        if {r["task_id"]: r for r in self.agent_q} != self.q_by_task:
            errors.append("agent_visible question 与全局视图不一致")
        for name, rows in self.split_q.items():
            for r in rows:
                if self.q_by_task.get(r["task_id"]) != r:
                    errors.append("%s 切分与全局视图内容不一致: %s"
                                  % (name, r["task_id"]))
                    break
        return errors or None

    def check_12_splits(self):
        errors = []
        seen_scn = set()
        for name, rows in self.split_q.items():
            seen_scn.update(r["scenario_id"] for r in rows)
        if len(seen_scn) != 400:
            errors.append("切分覆盖场景数 %d != 400" % len(seen_scn))
        counts = {name: len(rows) for name, rows in self.split_q.items()}
        if counts != {"train": 2800, "dev": 600, "test": 600}:
            errors.append("切分行数 %s != 600/600/2800" % counts)
        for name, rows in self.split_q.items():
            for other, other_rows in self.split_q.items():
                if name >= other:
                    continue
                both = ({r["task_id"] for r in rows} &
                        {r["task_id"] for r in other_rows})
                if both:
                    errors.append("%s/%s 跨切分 task_id: %s"
                                  % (name, other, sorted(both)[:3]))
        return errors or None

    def check_13_question_facts(self):
        errors = []
        for r in self.global_q:
            if r["level"] != "L4":
                continue
            ev = self._ctx_event(r["task_id"])
            narrative, cond = ev["narrative"], ev["condition"]
            for token in (
                narrative["attacker_name"], narrative["defender_name"],
                narrative["attacker_location"], narrative["defender_location"],
                cond["main_threat_equipment"]["name"],
                "%g" % float(cond["engagement_distance_km"]),
                "开局后 %d 秒" % int(ev["as_of_s"]),
            ):
                if token not in r["question"]:
                    errors.append("%s 题面缺少要素 %s" % (r["task_id"], token))
        return errors or None

    def check_14_no_leakage(self):
        errors = []
        for r in self.global_q:
            if r["level"] != "L4":
                continue
            answer = self.g_by_task[r["task_id"]]["answer"]
            oracle_like = dict(answer)
            oracle_like.update({"interceptor_name": answer["interceptor_name"],
                                "interceptor_id": answer["interceptor_id"],
                                "unique_candidate_id":
                                    answer["unique_candidate_id"],
                                "ambiguous_candidate_ids":
                                    answer["ambiguous_candidate_ids"],
                                "answer_text": answer["answer_text"]})
            violations = check_leakage(r["question"], oracle_like)
            if violations:
                errors.append("%s 泄漏: %s" % (r["task_id"], violations[:2]))
        return errors or None

    def check_15_required_sources(self):
        errors = []
        for r in self.global_g:
            if r["level"] != "L4":
                continue
            q = self.q_by_task[r["task_id"]]
            if not set(r["required_sources"]) <= set(q["allowed_tools"]):
                errors.append("%s required_sources 超出 allowed_tools"
                              % r["task_id"])
            if r["task_kind"] in ZONE_TASK_KINDS and \
                    "neo4j.zone_link_lookup" not in r["required_sources"]:
                errors.append("%s zone 任务缺 zone_link_lookup" % r["task_id"])
        return errors or None

    def check_16_rule_refs(self):
        errors = []
        # L4 规则全文必须随数据集交付：独立文件 + rule_catalog 索引块
        rules_doc = json.loads((self.dataset / "agent_visible" /
                                "l4_rules.json").read_text(encoding="utf-8"))
        doc_ids = [x["id"] for x in rules_doc.get("rules", [])]
        if rules_doc.get("rule_set_id") != L4_RULE_SET_ID:
            errors.append("l4_rules.json rule_set_id 错误")
        if set(doc_ids) != self.rules_v2_ids or len(doc_ids) != len(set(doc_ids)):
            errors.append("l4_rules.json 规则集与 rules_v2 不一致")
        if any(not x.get("text") for x in rules_doc.get("rules", [])):
            errors.append("l4_rules.json 存在空规则文本")
        catalog = json.loads((self.dataset / "agent_visible" /
                              "rule_catalog.json").read_text(encoding="utf-8"))
        if "l4_rule_set" not in catalog:
            errors.append("rule_catalog.json 缺少 l4_rule_set")
        for r in self.global_g:
            if r["level"] != "L4":
                continue
            # 层级链引用可能为复合形式（如 "R5/R9"），逐段展开后核验
            refs = [part for ref in r["rule_refs"] for part in ref.split("/")]
            bad = [x for x in refs if x not in self.rules_v2_ids]
            if bad:
                errors.append("%s rule_refs 越界: %s" % (r["task_id"], bad[:3]))
        return errors or None

    def check_17_gold_recompute(self):
        errors = []
        store = L4WorldStore(SQL, CYPHER, RULES_V2)
        oracle = L4InterceptionOracle(store)
        for r in self.global_g:
            if r["level"] != "L4":
                continue
            ev = self._ctx_event(r["task_id"])
            result = oracle.evaluate(
                ev["condition"], as_of_s=ev["as_of_s"],
                overlays=ev.get("scenario_overlays"),
                faults=ev.get("scenario_faults"),
                required_sources=ev["required_sources"])
            answer = r["answer"]
            for field in RECOMPUTE_FIELDS:
                gold_value = r["rule_refs"] if field == "rule_refs" \
                    else answer.get(field)
                if gold_value != result.get(field):
                    errors.append("%s 复算偏差 %s: gold=%r oracle=%r"
                                  % (r["task_id"], field, gold_value,
                                     result.get(field)))
                    break
        return errors or None

    def check_18_status_coverage(self):
        errors = []
        counts = Counter(self.g_by_task[t]["answer"]["decision_status"]
                         for t in self.q_by_task
                         if self.q_by_task[t]["level"] == "L4")
        if dict(counts) != EXPECTED_STATUS_COUNTS:
            errors.append("决策状态计数 %s != %s"
                          % (dict(counts), EXPECTED_STATUS_COUNTS))
        return errors or None

    def check_19_fault_semantics(self):
        errors = []
        for r in self.global_g:
            if r["level"] != "L4":
                continue
            ev = self._ctx_event(r["task_id"])
            status = r["answer"]["decision_status"]
            faults = ev.get("scenario_faults") or []
            windowed = any(int(f["from_s"]) <= ev["as_of_s"] <=
                           int(f["until_s"]) for f in faults)
            if status == "INSUFFICIENT_EVIDENCE" and not windowed:
                errors.append("%s 非故障窗口却 INSUFFICIENT" % r["task_id"])
            if windowed and status != "INSUFFICIENT_EVIDENCE":
                errors.append("%s 故障窗口内非 INSUFFICIENT: %s"
                              % (r["task_id"], status))
        return errors or None

    def check_20_manifest_consistency(self):
        errors = []
        m = self.manifest
        if m["l4_task_count"] != 1600 or m["l4_scenario_count"] != 320:
            errors.append("manifest L4 计数错误")
        if m["l1_l3_frozen"] is not True:
            errors.append("manifest 未标记 L1-L3 冻结")
        if m["l1_l3_integrity_digest"] != self.integrity["l1_l3_sha256"]:
            errors.append("manifest 冻结摘要与 integrity 文件不一致")
        if m["l4_oracle_version"] != L4_ORACLE_VERSION:
            errors.append("manifest oracle_version 错误")
        if m["l4_decision_status_counts"] != self.report_meta[
                "l4_decision_status_counts"]:
            errors.append("manifest 状态计数与构建报告不一致")
        if m["l4_kb_fingerprint"] != self.report_meta["kb_fingerprint"]:
            errors.append("manifest kb 指纹与构建报告不一致")
        return errors or None

    # ------------------------------------------------------------ 辅助

    def _ctx_event(self, task_id: str) -> dict:
        sid = task_id.rsplit("_L4_", 1)[0]
        if sid not in self._ctx_cache:
            ctx = json.loads((self.dataset / "scenarios" / sid /
                              "l4_routeB.json").read_text(encoding="utf-8"))
            self._ctx_cache[sid] = {ev["task_id"]: ev for ev in ctx["events"]}
        try:
            return self._ctx_cache[sid][task_id]
        except KeyError:
            raise KeyError("l4_routeB.json(%s) 缺少事件 %s" % (sid, task_id))


CHECK_ORDER = [
    ("01_files_present", "check_01_files"),
    ("02_row_counts_and_pairing", "check_02_row_counts"),
    ("03_level_counts", "check_03_level_counts"),
    ("04_scenario_structure", "check_04_scenarios"),
    ("05_routeB_scenario_mapping", "check_05_routeb_mapping"),
    ("06_l1_l3_frozen_lines", "check_06_l1_l3_freeze"),
    ("07_no_legacy_residue", "check_07_no_legacy_residue"),
    ("08_l4_question_schema", "check_08_question_schema"),
    ("09_l4_gold_schema", "check_09_gold_schema"),
    ("10_scenario_row_pairing", "check_10_scenario_row_pairing"),
    ("11_views_consistent", "check_11_views_consistent"),
    ("12_split_integrity", "check_12_splits"),
    ("13_question_required_facts", "check_13_question_facts"),
    ("14_question_zero_leakage", "check_14_no_leakage"),
    ("15_required_sources_subset", "check_15_required_sources"),
    ("16_rule_refs_in_rules_v2", "check_16_rule_refs"),
    ("17_gold_independent_recompute", "check_17_gold_recompute"),
    ("18_status_coverage", "check_18_status_coverage"),
    ("19_fault_semantics", "check_19_fault_semantics"),
    ("20_manifest_consistency", "check_20_manifest_consistency"),
]


def audit(dataset: Optional[Path] = None,
          update_manifest: bool = True) -> dict:
    dataset = Path(dataset) if dataset else ROOT / "dataset"
    checker = _Check(dataset)
    results = []
    for name, method in CHECK_ORDER:
        errors = getattr(checker, method)()
        results.append({
            "check": name,
            "passed": errors is None,
            "error_count": 0 if errors is None else len(errors),
            "errors": (errors or [])[:20],
        })
    passed = all(r["passed"] for r in results)
    report = {
        "dataset": str(dataset),
        "validator": "validate_l4_dataset.py (v3.2 routeB)",
        "checks_total": len(results),
        "checks_passed": sum(1 for r in results if r["passed"]),
        "passed": passed,
        "results": results,
    }
    (dataset / "validation_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    if update_manifest:
        manifest_path = dataset / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["passed"] = passed
        manifest["validation_pending"] = False
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=None, help="数据集目录")
    args = parser.parse_args()
    report = audit(Path(args.dataset) if args.dataset else None)
    for r in report["results"]:
        print("%s  %-38s %s"
              % ("PASS" if r["passed"] else "FAIL", r["check"],
                 "" if r["passed"] else
                 "%d 项错误，如 %s" % (r["error_count"], r["errors"][:2])))
    print("总计: %d/%d 通过 -> %s"
          % (report["checks_passed"], report["checks_total"],
             "PASSED" if report["passed"] else "FAILED"))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
