# -*- coding: utf-8 -*-
"""阶段4单元测试：L4ScenarioGenerator 八族×40 场景（320 场景 / 1600 事件）。

核心保障（任务书 §六/§七）：
1. 结构与配额：8 族各 40 场景，每族事件数=QA 配额（2/2/3/5/6/6/7/9），
   scenario_id / task_id 全局唯一，总事件数 1600；
2. 每个事件的 Gold 可独立复算：用 Oracle + (condition, as_of, overlays,
   faults) 重新 evaluate，关键决策字段逐项核对零偏差；
3. 五种决策状态全真实覆盖，且不存在 INVALID_CONDITION 事件；
4. 无重复题：全局 (基础条件, 时点, task_kind) 身份唯一；
   静态事件（as_of=0、无 overlay/fault）基础条件复用 ≤ 3（跨族）；
5. F7/F8 故障语义：故障窗口内事件 Gold 必为 INSUFFICIENT_EVIDENCE，
   恢复时点事件不得为 INSUFFICIENT_EVIDENCE；
6. 确定性：两个全新实例全量生成，序列化 JSON 完全一致。
"""

import json
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from src.l4_world_store import L4WorldStore  # noqa: E402
from src.l4_interception_oracle import L4InterceptionOracle  # noqa: E402
from src.l4_scenario_gen import (  # noqa: E402
    ALLOWED_TOOLS,
    FAMILY_CN,
    FAMILY_ORDER,
    L4ScenarioGenerator,
    REQUIRED_SOURCES,
    TASK_KINDS,
)

SQL = ROOT.parent / "mdqa_v6" / "output" / "mysql_data_v1.sql"
CYPHER = ROOT.parent / "mdqa_v6" / "output" / "neo4j_data_v1.cypher"
RULES = ROOT.parent / "mdqa_v6" / "output" / "rules_v2.json"

EXPECTED_STATUSES = {
    "UNIQUE_CANDIDATE", "AMBIGUOUS", "NO_ELIGIBLE_RESOURCE",
    "THREAT_NOT_INTERCEPTABLE", "INSUFFICIENT_EVIDENCE",
}

# 逐字段复算比对的关键决策字段
RECOMPUTE_FIELDS = (
    "decision_status", "unique_candidate_id", "interceptor_id",
    "interceptor_name", "interceptor_class", "answer_text", "dual_salvo",
    "rule_refs", "platform_distance_km",
)


def make_generator():
    store = L4WorldStore(SQL, CYPHER, RULES)
    oracle = L4InterceptionOracle(store)
    return store, oracle, L4ScenarioGenerator(store, oracle)


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def base_cond_key(condition):
    return (condition["attacker_platform"]["id"],
            condition["defender_platform"]["id"],
            condition["main_threat_equipment"]["name"],
            float(condition["engagement_distance_km"]))


class TestL4ScenarioGenerator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store, cls.oracle, cls.gen = make_generator()
        cls.scenarios = cls.gen.generate()
        cls.events = [ev for sc in cls.scenarios for ev in sc["events"]]

    # ---------------------------------------------------------------- 结构

    def test_320_scenarios_8_families(self):
        self.assertEqual(len(self.scenarios), 320)
        counter = Counter(sc["family"] for sc in self.scenarios)
        for family, _prefix, _quota in FAMILY_ORDER:
            self.assertEqual(counter[family], 40, family)
        sids = [sc["scenario_id"] for sc in self.scenarios]
        self.assertEqual(len(set(sids)), 320)
        prefix_of = {f: p for f, p, _ in FAMILY_ORDER}
        for sc in self.scenarios:
            self.assertTrue(sc["scenario_id"].startswith(prefix_of[sc["family"]] + "_"))
            self.assertEqual(sc["family_cn"], FAMILY_CN[sc["family"]])
            self.assertEqual(sc["world_version"], "RouteB-World-v1")
            self.assertEqual(sc["rule_set_id"], "DOMINO-Benchmark-v2.0")

    def test_quota_and_task_id_uniqueness(self):
        quota = {f: q for f, _p, q in FAMILY_ORDER}
        task_ids = []
        for sc in self.scenarios:
            events = sc["events"]
            self.assertEqual(len(events), quota[sc["family"]], sc["scenario_id"])
            self.assertEqual([e["task_kind"] for e in events],
                             TASK_KINDS[sc["family"]], sc["scenario_id"])
            for i, ev in enumerate(events, start=1):
                task_ids.append(f"{sc['scenario_id']}_L4_{i:02d}")
                self.assertEqual(ev["event_index"], i)
                self.assertEqual(ev["allowed_tools"], ALLOWED_TOOLS)
                self.assertIn(ev["required_sources"][0], REQUIRED_SOURCES)
        self.assertEqual(len(task_ids), 1600)
        self.assertEqual(len(set(task_ids)), 1600)

    # ---------------------------------------------------------------- Gold 复算

    def test_every_event_gold_recomputable(self):
        for sc in self.scenarios:
            for ev in sc["events"]:
                fresh = self.oracle.evaluate(
                    ev["condition"], as_of_s=ev["as_of_s"],
                    overlays=ev["scenario_overlays"] or None,
                    faults=ev["scenario_faults"] or None,
                    required_sources=ev["required_sources"])
                gold = ev["oracle_result"]
                self.assertEqual(fresh["decision_status"],
                                 gold["decision_status"],
                                 f"{sc['scenario_id']}#{ev['event_index']}")
                for field in RECOMPUTE_FIELDS:
                    self.assertEqual(fresh[field], gold[field],
                                     f"{sc['scenario_id']}#{ev['event_index']} {field}")
                self.assertEqual(fresh["ranking"], gold["ranking"])
                if gold["decision_status"] not in ("INSUFFICIENT_EVIDENCE",
                                                    "INVALID_CONDITION"):
                    self.assertEqual(fresh["evidence_refs"],
                                     gold["evidence_refs"])

    def test_status_coverage_and_no_invalid(self):
        statuses = Counter(ev["oracle_result"]["decision_status"]
                           for ev in self.events)
        self.assertEqual(set(statuses), EXPECTED_STATUSES)
        self.assertNotIn("INVALID_CONDITION", statuses)
        # 歧义 ≥ 40（F5/F8 各 40）；不可拦截 ≥ 40（F4/F6/F8 各 40）
        self.assertGreaterEqual(statuses["AMBIGUOUS"], 40)
        self.assertGreaterEqual(statuses["THREAT_NOT_INTERCEPTABLE"], 120)

    # ---------------------------------------------------------------- 唯一性

    def test_no_identical_questions(self):
        keys = Counter()
        for ev in self.events:
            keys[(base_cond_key(ev["condition"]), ev["as_of_s"],
                  ev["task_kind"])] += 1
        dups = [k for k, n in keys.items() if n > 1]
        self.assertEqual(dups, [], f"存在 {len(dups)} 组完全相同问题")

    def test_static_condition_reuse_bound(self):
        static = Counter()
        for ev in self.events:
            if (ev["as_of_s"] == 0 and not ev["scenario_overlays"]
                    and not ev["scenario_faults"]):
                static[base_cond_key(ev["condition"])] += 1
        worst = max(static.values())
        self.assertLessEqual(worst, 3,
                             f"静态事件基础条件最大复用 {worst} 超过 3")

    # ---------------------------------------------------------------- 故障语义

    def test_f7_fault_window_semantics(self):
        f7 = [sc for sc in self.scenarios
              if sc["family"] == "F7_FEEDBACK_REPLAN"]
        self.assertEqual(len(f7), 40)
        for sc in f7:
            by_kind = {ev["task_kind"]: ev for ev in sc["events"]}
            for kind in ("replan_mysql_outage", "replan_neo4j_outage",
                         "replan_rules_outage"):
                self.assertEqual(
                    by_kind[kind]["oracle_result"]["decision_status"],
                    "INSUFFICIENT_EVIDENCE", f"{sc['scenario_id']} {kind}")
            for kind in ("replan_mysql_recovery", "replan_after_defender_change",
                         "replan_post_change_isolation",
                         "replan_after_relocation"):
                self.assertNotEqual(
                    by_kind[kind]["oracle_result"]["decision_status"],
                    "INSUFFICIENT_EVIDENCE", f"{sc['scenario_id']} {kind}")

    def test_f8_outage_and_recovery_semantics(self):
        f8 = [sc for sc in self.scenarios if sc["family"] == "F8_INTEGRATED_AUDIT"]
        for sc in f8:
            by_kind = {ev["task_kind"]: ev for ev in sc["events"]}
            self.assertEqual(
                by_kind["integrated_data_outage"]["oracle_result"]["decision_status"],
                "INSUFFICIENT_EVIDENCE", sc["scenario_id"])
            self.assertNotEqual(
                by_kind["integrated_data_recovery"]["oracle_result"]["decision_status"],
                "INSUFFICIENT_EVIDENCE", sc["scenario_id"])

    def test_scenario_fault_declared_in_shell(self):
        """带故障事件所属场景的 faults 声明必须覆盖故障窗口。"""
        for sc in self.scenarios:
            shell_faults = sc["faults"]
            for ev in sc["events"]:
                for ft in ev["scenario_faults"]:
                    self.assertIn(ft, shell_faults, sc["scenario_id"])
            for ov in [ov for ev in sc["events"]
                       for ov in ev["scenario_overlays"]]:
                self.assertIn(ov, sc["overlays"], sc["scenario_id"])

    # ---------------------------------------------------------------- 确定性

    def test_determinism_two_fresh_instances(self):
        _store, _oracle, gen2 = make_generator()
        scenarios2 = gen2.generate()
        self.assertEqual(canonical(self.scenarios), canonical(scenarios2))


if __name__ == "__main__":
    unittest.main()
