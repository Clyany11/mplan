"""手算边界、故障重放、Gold篡改和发布隔离；不依赖外部服务。"""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from build_v23 import build_v23
from export_agent import export_agent
from independent_verify import ReferenceSolver, differences, load_rows, verify, observation_snapshot
from scenario_tool_l4 import DataSourceUnavailable, ScenarioToolL4
from src.oracle import L4InterceptionOracle


class DatasetSemantics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="mplanrag-v21-tests-")
        cls.dest = Path(cls.tmp.name) / "dataset"
        cls.manifest, cls.validation = build_v23(cls.dest)
        cls.questions = load_rows(cls.dest / "questions_visible.json")
        cls.golds = load_rows(cls.dest / "gold_hidden.json")
        cls.solver = ReferenceSolver()

    @classmethod
    def tearDownClass(cls):
        cls.solver.db.close()
        cls.tmp.cleanup()

    def scene(self, q):
        return json.loads((self.dest / "scenarios" / q["scenario_id"] / "scenario.json").read_text())

    def assert_corruption_rejected(self, gold):
        path = self.dest / "gold_hidden.json"
        original = path.read_bytes()
        modified = [gold if row["question_id"] == gold["question_id"] else row for row in self.golds]
        try:
            path.write_text(json.dumps(modified, ensure_ascii=False, indent=2) + "\n")
            report = verify(self.dest, self.solver)
            self.assertFalse(report["all_passed"])
            self.assertIn(gold["question_id"], {f["question_id"] for f in report["failures"]})
        finally:
            path.write_bytes(original)

    def test_all_answers_and_integrity_pass(self):
        self.assertTrue(self.validation["全部通过"], self.validation)
        self.assertEqual(len(self.validation["检查项"]), 20)
        self.assertEqual(self.manifest["dataset_version"], "2.3.0")
        report = verify(self.dest, self.solver)
        self.assertTrue(report["all_passed"], report["failures"][:3])
        self.assertEqual(report["checked_by_level"], {"L1": 200, "L2": 400, "L3": 600, "L4": 800})

    def test_every_split_has_all_twenty_task_families(self):
        expected = {q["task_kind"] for q in self.questions}
        self.assertEqual(len(expected), 20)
        scene_sets = []
        for split in ("train", "dev", "test"):
            rows = load_rows(self.dest / f"splits/{split}_questions.json")
            self.assertEqual({q["task_kind"] for q in rows}, expected)
            scene_sets.append({q["scenario_id"] for q in rows})
        for i in range(3):
            for j in range(i):
                self.assertFalse(scene_sets[i] & scene_sets[j])

    def test_l4_has_plain_question_conclusion_and_hidden_reasoning(self):
        q = next(q for q in self.questions if q["question_id"] == "SCN_000001_L4_01")
        g = next(g for g in self.golds if g["question_id"] == q["question_id"])
        self.assertIn("TRK-SCN_000001-W01", q["question"])
        self.assertIn("虚拟判定距离为1.500公里", q["question"])
        self.assertIn("观测报告识别目标装备身份及类别", q["question"])
        self.assertIn("装备属性、平台挂载、部署关系和规则知识", q["question"])
        self.assertNotIn("BM92", q["question"])
        self.assertIn("scenario.observation_lookup", q["allowed_tools"])
        self.assertEqual(g["sensor_evidence"]["status"], "CONFIRMED")
        self.assertTrue(g["sensor_evidence"]["observation_ids"])
        self.assertIn("scenario.observation_lookup", [x["tool"] for x in g["reference_tool_trace"]])
        self.assertNotIn("answer_contracts.json", q["question"])
        self.assertNotIn("candidate_audit", q["question"])
        self.assertIsInstance(g["answer"], str)
        self.assertEqual(g["answer_detail"]["decision_status"], "无合格资源")
        self.assertTrue(g["reasoning_step"])
        self.assertTrue(g["reference_tool_trace"])
        stages = [step["stage"] for step in g["reasoning_step"]]
        self.assertLess(stages.index("observation_identity"), stages.index("candidate_screening"))
        self.assertLess(stages.index("candidate_screening"), stages.index("stage4_ranking"))

    def test_counterfactual_and_round_change_have_both_outcomes(self):
        cf = {g["answer_detail"]["decision_changed"] for g in self.golds if g["task_kind"] == "距离反事实与规则重算"}
        status_changes = {item["status_changed"] for g in self.golds if g["task_kind"] == "多目标动态态势汇总" for item in g["answer"]["track_summaries"]}
        self.assertEqual(cf, {True, False})
        self.assertEqual(status_changes, {True, False})

    def test_false_fastest_label_is_detected(self):
        g = copy.deepcopy(next(g for g in self.golds if g["task_kind"] == "装备性能查询"))
        g["answer"]["fastest_equipment_id"] = "NOT_IN_KB"
        self.assert_corruption_rejected(g)

    def test_missing_noninterceptor_platform_is_detected(self):
        g = copy.deepcopy(next(g for g in self.golds if g["task_kind"] == "地点平台与拦截装备清单"
                               and any(not row["interceptor_loadout"] for row in g["answer"]["deployed_platforms"])))
        # 重现旧版 bug：删去无拦截能力平台，同时改计数，内部仍然自洽。
        g["answer"]["deployed_platforms"] = [row for row in g["answer"]["deployed_platforms"] if row["interceptor_loadout"]]
        g["answer"]["deployed_platform_count"] = len(g["answer"]["deployed_platforms"])
        self.assert_corruption_rejected(g)

    def test_wrong_ranking_metric_with_same_winner_is_detected(self):
        g = copy.deepcopy(next(g for g in self.golds if g["task_kind"] == "字典序排序与决胜字段分析" and g["answer_detail"]["ranking_detail"]))
        g["answer_detail"]["ranking_detail"][0]["range_fit"] += .001
        self.assert_corruption_rejected(g)

    def test_counterfactual_label_corruption_is_detected(self):
        g = copy.deepcopy(next(g for g in self.golds if g["task_kind"] == "距离反事实与规则重算"))
        g["answer"] += " （判断相反）"
        self.assert_corruption_rejected(g)

    def test_public_parameters_cannot_silently_disagree_with_text(self):
        q = copy.deepcopy(next(q for q in self.questions if "range_threshold_km" in q["task_parameters"]))
        q["task_parameters"]["range_threshold_km"] = 123456789
        with self.assertRaises(ValueError):
            self.solver.solve(q, self.scene(q))

    def test_public_faults_can_replay_without_hidden_events(self):
        gold = next(g for g in self.golds if g["level"] == "L4" and g["answer_detail"]["unavailable_sources"])
        q = next(q for q in self.questions if q["question_id"] == gold["question_id"])
        scene = self.scene(q)
        tool = ScenarioToolL4.from_public_scenario(self.solver.store, scene, q["question_id"])
        source = gold["answer_detail"]["unavailable_sources"][0]
        method, args = {"mysql": (tool.mysql_platform_lookup, (scene["incident"]["target_platform_id"],)),
                        "neo4j": (tool.neo4j_deployment_lookup, (scene["incident"]["target_platform_id"],)),
                        "rules": (tool.rules_lookup, ())}[source]
        with self.assertRaises(DataSourceUnavailable):
            method(*args, as_of_s=q["as_of_s"])
        self.assertFalse(differences(self.solver.solve(q, scene), gold["answer_detail"]))

    def test_export_contains_only_public_whitelisted_files(self):
        out = Path(self.tmp.name) / "public-test"
        info = export_agent(self.dest, out, "test")
        self.assertEqual((info["scenario_count"], info["question_count"]), (30, 300))
        self.assertFalse(any("hidden" in p.name or p.name in {"l4_events.json", "kb_snapshot.json"} for p in out.rglob("*")))
        self.assertEqual(len(list(out.rglob("scenario.json"))), 30)
        self.assertEqual(len(list(out.rglob("questions.json"))), 31)
        with self.assertRaises(FileExistsError):
            export_agent(self.dest, out)
        with self.assertRaises(ValueError):
            export_agent(self.dest, self.dest / "public")

    def test_receipt_boundary_and_independent_source_requirement(self):
        scene = {
            "observation_policy":{"min_independent_sources":2},
            "observation_source_availability":[],
            "observations":[
                {"observation_id":"A","track_id":"T","source_id":"S-A","independence_group":"G-A",
                 "received_at_s":100,"source_status_at_receipt":"可用","report_quality":"有效",
                 "reported_equipment_id":"EQ-1","reported_threat_class":"cruise_missile",
                 "reported_zone_id":"ZONE-1","reported_state":"跟踪"},
                {"observation_id":"B","track_id":"T","source_id":"S-B","independence_group":"G-B",
                 "received_at_s":200,"source_status_at_receipt":"可用","report_quality":"有效",
                 "reported_equipment_id":"EQ-1","reported_threat_class":"cruise_missile",
                 "reported_zone_id":"ZONE-1","reported_state":"跟踪"}
            ]
        }
        self.assertEqual(observation_snapshot(scene,"T",199)["status"],"INSUFFICIENT")
        self.assertEqual(observation_snapshot(scene,"T",200)["status"],"CONFIRMED")
        scene["observations"][1]["independence_group"]="G-A"
        self.assertEqual(observation_snapshot(scene,"T",200)["status"],"INSUFFICIENT")

    def make_world(self, classes, threat_class="cruise_missile", reach=200., minimum=0.):
        store = copy.deepcopy(self.solver.store)
        store.platforms = {"ATT": {"platform_id": "ATT", "name": "攻方", "faction": "蓝方"},
                           "DEF": {"platform_id": "DEF", "name": "守方", "faction": "红方"}}
        store.locations = {"A": {"location_id": "A", "name": "A", "latitude": 0., "longitude": 0., "type": "测试"},
                           "B": {"location_id": "B", "name": "B", "latitude": 0., "longitude": 10., "type": "测试"}}
        store.deployments = {"ATT": "A", "DEF": "B"}
        store.equipment_catalog = {"T": {"equip_id": "T", "name": "威胁", "category": "测试", "max_range_km": 1000.,
                                          "core_specs": {"threat_class": threat_class, "speed_mach": 1.}}}
        for eid, cls in classes.items():
            store.equipment_catalog[eid] = {"equip_id": eid, "name": eid, "category": "测试", "max_range_km": reach,
                "core_specs": {"interceptor_class": cls, "preferred_targets": [threat_class], "speed_mach": 1., "min_range_km": minimum}}
        store.loadouts = {"ATT": [{"equip_id": "T", "quantity": 1}], "DEF": [{"equip_id": eid, "quantity": 1} for eid in classes]}
        return store

    def both(self, store, d, time_s=100, faults=None):
        condition = {"attacker_platform": {"id": "ATT"}, "defender_platform": {"id": "DEF"},
                     "main_threat_equipment": {"name": "威胁", "threat_class": store.equipment_catalog["T"]["core_specs"]["threat_class"]},
                     "engagement_distance_km": d}
        oracle = L4InterceptionOracle(store).evaluate(condition, as_of_s=time_s, faults=faults or [], required_sources=("mysql", "rules", "neo4j"))
        solver = ReferenceSolver(store)
        tc = condition["main_threat_equipment"]["threat_class"]
        from independent_verify import THREATS
        wave = {"question_id": "Q", "beat_time_s": time_s, "incoming_equipment_name": "威胁", "threat_class_cn": THREATS[tc],
                "launcher_platform_id": "ATT", "defense_platform_id": "DEF"}
        ref = solver.decision({"source_availability": [dict(f, question_id="Q") for f in (faults or [])]}, wave, d)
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

    def test_range_endpoints_are_inclusive(self):
        store = self.make_world({"P": "point_defense_missile"}, reach=10., minimum=1.)
        for d, state in ((.999999, "无合格资源"), (1., "唯一最优候选"), (10., "唯一最优候选"), (10.000001, "无合格资源")):
            _, ref = self.both(store, d)
            self.assertEqual(ref["decision_status"], state)

    def test_ties_are_not_broken_by_id_or_database_order(self):
        store = self.make_world({"Z": "point_defense_missile", "A": "point_defense_missile"})
        store.equipment_catalog["A"]["core_specs"]["speed_mach"] = 1.0000001
        store.equipment_catalog["Z"]["core_specs"]["speed_mach"] = 1.0000002
        _, ref = self.both(store, 10.)
        self.assertEqual(ref["decision_status"], "并列无法唯一")
        self.assertEqual(ref["ambiguous_candidate_ids"], ["A", "Z"])
        store.loadouts["DEF"].reverse()
        _, reordered = self.both(store, 10.)
        self.assertEqual(ref["full_ranking"], reordered["full_ranking"])

    def test_fault_window_is_closed_at_start_open_at_end(self):
        store = self.make_world({"P": "point_defense_missile"})
        faults = [{"source": "rules", "from_s": 100, "until_s": 200, "reason": "测试"}]
        for t, state in ((99, "唯一最优候选"), (100, "证据不足"), (199, "证据不足"), (200, "唯一最优候选")):
            _, ref = self.both(store, 10., t, faults)
            self.assertEqual(ref["decision_status"], state)

    def test_noninterceptable_and_empty_preferred_targets(self):
        store = self.make_world({"P": "point_defense_missile"}, "torpedo")
        _, ref = self.both(store, 10.)
        self.assertEqual(ref["decision_status"], "威胁不可拦截")
        store = self.make_world({"P": "point_defense_missile"})
        store.equipment_catalog["P"]["core_specs"]["preferred_targets"] = []
        _, ref = self.both(store, 10.)
        self.assertEqual(ref["decision_status"], "无合格资源")
        self.assertEqual(ref["candidate_audit"][0]["rejected_stage"], "第二阶段 适配性")

    def test_advisory_threshold_does_not_change_selected_candidate(self):
        store = self.make_world({"P": "point_defense_missile"})
        store.equipment_catalog["T"]["core_specs"].update(rcs=.2, speed_band="supersonic")
        oracle, ref = self.both(store, 10.)
        self.assertTrue(oracle["dual_salvo"])
        self.assertTrue(ref["recommend_dual_salvo"])
        store.equipment_catalog["T"]["core_specs"]["rcs"] = .200001
        oracle, ref = self.both(store, 10.)
        self.assertFalse(oracle["dual_salvo"])
        self.assertFalse(ref["recommend_dual_salvo"])
        self.assertEqual(ref["unique_candidate_id"], "P")

    def test_same_tier_rules_and_hypersonic_priority(self):
        for tc, resources, winner in (
            ("hypersonic_glide", {"H": "counter_hypersonic", "T2": "terminal_missile_defense"}, "H"),
            ("guided_bomb", {"C": "ciws_gun", "P": "point_defense_missile"}, None),
            ("uav", {"S": "counter_uas_soft_kill", "H": "counter_uas_hard_kill", "P": "point_defense_missile"}, None),
            ("rocket_artillery", {"R": "counter_rocket_artillery_mortar", "C": "ciws_gun"}, None),
        ):
            with self.subTest(tc=tc):
                _, ref = self.both(self.make_world(resources, tc), 10.)
                self.assertEqual(ref["unique_candidate_id"], winner)
                self.assertEqual(ref["decision_status"], "唯一最优候选" if winner else "并列无法唯一")

    def test_changed_rule_source_requires_verifier_review(self):
        store = copy.deepcopy(self.solver.store)
        store.source_hashes["rules_v2.json"] = "different-rule-version"
        with self.assertRaises(ValueError):
            ReferenceSolver(store)


if __name__ == "__main__":
    unittest.main()
