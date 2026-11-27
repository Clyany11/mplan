"""V2.4 语义、规则边界（R1–R19）、overlays、去包办工具、零泄漏导出及独立复算测试。"""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from build_v24 import build_v24
from export_agent import export_agent, FORBIDDEN_EXPORT_KEYS
from independent_verify import ReferenceSolver, differences, load_rows, verify, observation_snapshot, THREATS
from scenario_tool_l4 import DataSourceUnavailable, ScenarioToolL4
from scenario_tool_observation import ScenarioObservationTool
from src.oracle import L4InterceptionOracle


class DatasetSemanticsV24(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="mplanrag-v24-tests-")
        cls.dest = Path(cls.tmp.name) / "dataset"
        cls.manifest, cls.validation = build_v24(cls.dest)
        cls.questions = load_rows(cls.dest / "questions_visible.json")
        cls.golds = load_rows(cls.dest / "gold_hidden.json")
        cls.solver = ReferenceSolver()

    @classmethod
    def tearDownClass(cls):
        cls.solver.db.close()
        cls.tmp.cleanup()

    def scene_pub(self, q):
        return json.loads((self.dest / "scenarios" / q["scenario_id"] / "scenario_public.json").read_text(encoding="utf-8"))

    def runtime(self, q):
        return json.loads((self.dest / "scenarios" / q["scenario_id"] / "runtime_state.json").read_text(encoding="utf-8"))

    def assert_corruption_rejected(self, gold):
        path = self.dest / "gold_hidden.json"
        original = path.read_bytes()
        modified = [gold if row["question_id"] == gold["question_id"] else row for row in self.golds]
        try:
            path.write_text(json.dumps(modified, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            report = verify(self.dest, self.solver)
            self.assertFalse(report["all_passed"])
            self.assertIn(gold["question_id"], {f["question_id"] for f in report["failures"]})
        finally:
            path.write_bytes(original)

    def test_all_26_checks_and_independent_verify_pass(self):
        self.assertTrue(self.validation["全部通过"], self.validation)
        self.assertEqual(len(self.validation["检查项"]), 26)
        self.assertEqual(self.manifest["dataset_version"], "2.4.0")
        self.assertEqual(self.manifest["split_mode"], "unsplit")
        self.assertEqual(self.manifest["question_count"], 4000)
        self.assertEqual(self.manifest["level_counts"], {"L1": 400, "L2": 800, "L3": 1200, "L4": 1600})
        report = verify(self.dest, self.solver)
        self.assertTrue(report["all_passed"], report["failures"][:3])
        self.assertEqual(report["checked_by_level"], {"L1": 400, "L2": 800, "L3": 1200, "L4": 1600})

    def test_all_23_task_families_and_global_l1_l2_dedup(self):
        expected = {q["task_kind"] for q in self.questions}
        self.assertEqual(len(expected), 23)
        self.assertIn("双地点联合防空覆盖与距离核查", expected)
        self.assertIn("时点前后部署与挂载变更核查", expected)
        for lvl in ("L1", "L2"):
            rows = [q for q in self.questions if q["level"] == lvl]
            self.assertEqual(len({q["question"] for q in rows}), len(rows))
            sigs = {(q["task_kind"], json.dumps(q["task_parameters"], sort_keys=True), q["as_of_s"]) for q in rows}
            self.assertEqual(len(sigs), len(rows))

    def test_implicit_questions_only_and_hidden_reasoning(self):
        for q in self.questions:
            self.assertNotIn("question_explicit", q)
            self.assertNotIn("scenario.observation_lookup", q["question"])
            self.assertNotIn("请先根据截至该时点已经接收且有效的观测报告", q["question"])
        for g in self.golds:
            self.assertTrue(g["reasoning_step"])
            self.assertTrue(g["reference_tool_trace"])

    def test_despoonfed_observation_tool(self):
        rt_path = self.dest / "scenarios/SCN_000001/runtime_state.json"
        tool = ScenarioObservationTool(rt_path)
        res = tool.observation_lookup("TRK-SCN_000001-W01", 3600)
        self.assertIn("arrived_reports", res)
        for forbidden in ("status", "conflict_fields", "unknown_fields", "excluded_reports",
                          "independent_source_count", "confirmed_equipment_id", "confirmed_threat_class", "confirmed_zone_id"):
            self.assertNotIn(forbidden, res)
        for r in res["arrived_reports"]:
            self.assertLessEqual(r["received_at_s"], 3600)

    def test_export_contains_only_whitelisted_clean_files(self):
        with self.assertRaises(ValueError):
            export_agent(self.dest, Path(self.tmp.name) / "public-test-bad", "test")
        out = Path(self.tmp.name) / "public-all"
        info = export_agent(self.dest, out, "all")
        self.assertEqual((info["scenario_count"], info["question_count"]), (400, 4000))
        self.assertFalse(any(
            "hidden" in p.name or p.name in {"l4_events.json", "kb_snapshot.json", "runtime_state.json", "observations.json"}
            for p in out.rglob("*")
        ))
        self.assertEqual(len(list(out.rglob("scenario.json"))), 400)
        self.assertEqual(len(list(out.rglob("questions.json"))), 401)
        for jpath in out.rglob("*.json"):
            txt = json.loads(jpath.read_text(encoding="utf-8"))
            stack = [txt]
            while stack:
                cur = stack.pop()
                if isinstance(cur, dict):
                    self.assertFalse(FORBIDDEN_EXPORT_KEYS & set(cur.keys()), f"leak in {jpath}")
                    stack.extend(cur.values())
                elif isinstance(cur, list):
                    stack.extend(cur)

    def test_l2_dual_site_and_temporal_delta_semantics(self):
        dual_golds = [g for g in self.golds if g["task_kind"] == "双地点联合防空覆盖与距离核查"]
        delta_golds = [g for g in self.golds if g["task_kind"] == "时点前后部署与挂载变更核查"]
        self.assertGreaterEqual(len(dual_golds), 100)
        self.assertGreaterEqual(len(delta_golds), 80)
        self.assertTrue(any(g["answer"]["any_change"] for g in delta_golds))
        self.assertTrue(any(not g["answer"]["any_change"] for g in delta_golds))
        bad_dual = copy.deepcopy(dual_golds[0])
        bad_dual["answer"]["combined_interceptor_total_quantity"] += 1
        self.assert_corruption_rejected(bad_dual)
        bad_delta = copy.deepcopy(next(g for g in delta_golds if g["answer"]["any_change"]))
        bad_delta["answer"]["any_change"] = False
        self.assert_corruption_rejected(bad_delta)

    def test_r17_r18_r19_and_overlays_causal_behavior(self):
        # 1. R17: THREAT_ZONE (主动雷达) 惩罚主动雷达弹 tier+1
        store = self.make_world({
            "RAD": "area_air_defense",
            "IR": "area_air_defense",
        }, reach=150.0)
        store.equipment_catalog["T"]["core_specs"]["speed_mach"] = 4.0
        store.equipment_catalog["RAD"]["core_specs"]["guidance"] = "主动雷达末制导"
        store.equipment_catalog["RAD"]["core_specs"]["speed_mach"] = 5.0
        store.equipment_catalog["IR"]["core_specs"]["guidance"] = "红外成像"
        store.equipment_catalog["IR"]["core_specs"]["speed_mach"] = 3.0
        # 无 THREAT_ZONE 时速度更高的 RAD 胜出
        _, ref_no_jam = self.both(store, 50.0)
        self.assertEqual(ref_no_jam["unique_candidate_id"], "RAD")
        # 注入 THREAT_ZONE 后 IR 胜出且触发 R17
        store.env_edges = [{"rel_type": "THREAT_ZONE", "from_location": "A", "to_location": "B",
                            "props": {"target": "主动雷达", "reason": "电磁压制"}}]
        ora_jam, ref_jam = self.both(store, 50.0)
        self.assertEqual(ref_jam["unique_candidate_id"], "IR")
        self.assertIn("R17", ora_jam["triggered_rules"])

        # 2. R18: LOS_BLOCKED & d > 3.0 禁用 ciws_gun
        store2 = self.make_world({"C": "ciws_gun", "P": "point_defense_missile"}, reach=20.0)
        store2.env_edges = [{"rel_type": "LOS_BLOCKED", "from_location": "A", "to_location": "B",
                             "props": {"terrain": "高山", "max_alt": 3952}}]
        _, ref_close = self.both(store2, 2.5)
        self.assertEqual(ref_close["unique_candidate_id"], "C")
        ora_far, ref_far = self.both(store2, 4.0)
        self.assertEqual(ref_far["unique_candidate_id"], "P")
        self.assertIn("R18", ora_far["triggered_rules"])

        # 3. R19 + loadout overlay 协同重规划
        store3 = self.make_world({"P1": "area_air_defense"}, reach=150.0)
        store3.platforms["DEF2"] = {"platform_id": "DEF2", "name": "友邻防空", "faction": "红方",
                                    "domain": "陆基", "platform_type": "防空连"}
        store3.deployments["DEF2"] = "B"
        store3.equipment_catalog["P2"] = {
            "equip_id": "P2", "name": "P2", "category": "测试", "max_range_km": 150.0,
            "core_specs": {"interceptor_class": "area_air_defense", "preferred_targets": ["cruise_missile"],
                           "speed_mach": 3.0, "min_range_km": 1.0, "guidance": "红外成像"},
        }
        store3.loadouts["DEF2"] = [{"equip_id": "P2", "quantity": 4}]
        overlays = [{"overlay_id": "OV-1", "kind": "loadout", "target_id": "DEF",
                     "changes": {"replace": [{"equip_id": "P1", "quantity": 0}]},
                     "visible_at_s": 80, "change_seq": 1}]
        ora_cov, ref_cov = self.both(store3, 50.0, time_s=100, overlays=overlays)
        self.assertEqual(ref_cov["unique_candidate_id"], "P2")
        self.assertTrue(ora_cov["collaborative_fallback"])
        self.assertEqual(ora_cov["decision_platform_id"], "DEF2")
        self.assertIn("R19", ora_cov["triggered_rules"])

    def test_false_fastest_label_is_detected(self):
        g = copy.deepcopy(next(g for g in self.golds if g["task_kind"] == "装备性能查询"))
        g["answer"]["fastest_equipment_id"] = "NOT_IN_KB"
        self.assert_corruption_rejected(g)

    def test_wrong_ranking_metric_with_same_winner_is_detected(self):
        g = copy.deepcopy(next(g for g in self.golds if g["task_kind"] == "字典序排序与决胜字段分析" and g["answer_detail"]["ranking_detail"]))
        g["answer_detail"]["ranking_detail"][0]["range_fit"] += .001
        self.assert_corruption_rejected(g)

    def test_public_faults_replay_via_runtime_state(self):
        gold = next(g for g in self.golds if g["level"] == "L4" and g["answer_detail"]["unavailable_sources"])
        q = next(q for q in self.questions if q["question_id"] == gold["question_id"])
        rt = self.runtime(q)
        pub = self.scene_pub(q)
        tool = ScenarioToolL4.from_runtime_state(self.solver.store, rt, q["question_id"])
        source = gold["answer_detail"]["unavailable_sources"][0]
        method, args = {
            "mysql": (tool.mysql_platform_lookup, (pub["incident"]["target_platform_id"],)),
            "neo4j": (tool.neo4j_deployment_lookup, (pub["incident"]["target_platform_id"],)),
            "rules": (tool.rules_lookup, ()),
        }[source]
        with self.assertRaises(DataSourceUnavailable):
            method(*args, as_of_s=q["as_of_s"])
        self.assertFalse(differences(self.solver.solve(q, pub, rt), gold["answer_detail"]))

    def test_receipt_boundary_and_independent_source_requirement(self):
        rt = {
            "observation_policy": {"min_independent_sources": 2},
            "observation_source_availability": [],
            "observations": [
                {"observation_id": "A", "track_id": "T", "source_id": "S-A", "independence_group": "G-A",
                 "received_at_s": 100, "source_status_at_receipt": "可用", "report_quality": "有效",
                 "reported_equipment_id": "EQ-1", "reported_threat_class": "cruise_missile",
                 "reported_zone_id": "ZONE-1", "reported_state": "跟踪"},
                {"observation_id": "B", "track_id": "T", "source_id": "S-B", "independence_group": "G-B",
                 "received_at_s": 200, "source_status_at_receipt": "可用", "report_quality": "有效",
                 "reported_equipment_id": "EQ-1", "reported_threat_class": "cruise_missile",
                 "reported_zone_id": "ZONE-1", "reported_state": "跟踪"},
            ],
        }
        self.assertEqual(observation_snapshot(rt, "T", 199)["status"], "INSUFFICIENT")
        self.assertEqual(observation_snapshot(rt, "T", 200)["status"], "CONFIRMED")
        rt["observations"][1]["independence_group"] = "G-A"
        self.assertEqual(observation_snapshot(rt, "T", 200)["status"], "INSUFFICIENT")

    def make_world(self, classes, threat_class="cruise_missile", reach=200., minimum=0.):
        store = copy.deepcopy(self.solver.store)
        store.platforms = {"ATT": {"platform_id": "ATT", "name": "攻方", "faction": "蓝方"},
                           "DEF": {"platform_id": "DEF", "name": "守方", "faction": "红方"}}
        store.locations = {"A": {"location_id": "A", "name": "A", "latitude": 0., "longitude": 0., "type": "测试"},
                           "B": {"location_id": "B", "name": "B", "latitude": 0., "longitude": 10., "type": "测试"}}
        store.deployments = {"ATT": "A", "DEF": "B"}
        store.env_edges = []
        store.equipment_catalog = {"T": {"equip_id": "T", "name": "威胁", "category": "测试", "max_range_km": 1000.,
                                          "core_specs": {"threat_class": threat_class, "speed_mach": 1.}}}
        for eid, cls in classes.items():
            store.equipment_catalog[eid] = {"equip_id": eid, "name": eid, "category": "测试", "max_range_km": reach,
                                            "core_specs": {"interceptor_class": cls, "preferred_targets": [threat_class],
                                                           "speed_mach": 1., "min_range_km": minimum, "guidance": "红外成像"}}
        store.loadouts = {"ATT": [{"equip_id": "T", "quantity": 1}], "DEF": [{"equip_id": eid, "quantity": 1} for eid in classes]}
        return store

    def both(self, store, d, time_s=100, faults=None, overlays=None):
        condition = {"attacker_platform": {"id": "ATT"}, "defender_platform": {"id": "DEF"},
                     "main_threat_equipment": {"name": "威胁", "threat_class": store.equipment_catalog["T"]["core_specs"]["threat_class"]},
                     "engagement_distance_km": d}
        oracle = L4InterceptionOracle(store).evaluate(
            condition, as_of_s=time_s, overlays=overlays or [], faults=faults or [],
            required_sources=("mysql", "rules", "neo4j"),
        )
        solver = ReferenceSolver(store)
        tc = condition["main_threat_equipment"]["threat_class"]
        wave = {"question_id": "Q", "beat_time_s": time_s, "incoming_equipment_name": "威胁", "threat_class_cn": THREATS[tc],
                "launcher_platform_id": "ATT", "defense_platform_id": "DEF"}
        rt = {"source_availability": [dict(f, question_id="Q") for f in (faults or [])], "overlays": overlays or []}
        ref = solver.decision({}, rt, wave, d)
        solver.db.close()
        self.assertEqual(oracle["unique_candidate_id"], ref["unique_candidate_id"])
        self.assertEqual(oracle["ambiguous_candidate_ids"], ref["ambiguous_candidate_ids"])
        return oracle, ref

    def test_hand_calculated_priority_boundaries(self):
        store = self.make_world({"C": "ciws_gun", "P": "point_defense_missile", "A": "area_air_defense"})
        for d, winner in ((4.999999, "C"), (5., "C"), (5.000001, "P"), (15., "P"), (15.000001, "A")):
            with self.subTest(d=d):
                _, ref = self.both(store, d)
                self.assertEqual(ref["unique_candidate_id"], winner)
        store = self.make_world({"M": "midcourse_missile_defense", "T2": "terminal_missile_defense"}, "ballistic_missile")
        for d, winner in ((79.999999, "T2"), (80., "M"), (80.000001, "M")):
            _, ref = self.both(store, d)
            self.assertEqual(ref["unique_candidate_id"], winner)

    def test_changed_rule_source_requires_verifier_review(self):
        store = copy.deepcopy(self.solver.store)
        store.source_hashes["rules_v24.json"] = "different-rule-version"
        with self.assertRaises(ValueError):
            ReferenceSolver(store)


if __name__ == "__main__":
    unittest.main()
