# -*- coding: utf-8 -*-
"""DOMINO-Benchmark-v2.0 规则单元测试（独立于生成器/评测器调用链）。

运行方式：
    cd DOMINO_1/PlanRAG1/mdqa_v6/scripts
    python -m benchmark_v2.tests_rules -v
或：
    python benchmark_v2/tests_rules.py -v
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
REPO_DIR = SCRIPTS_DIR.parents[2]

from generate_planrag_mdqa import (  # noqa: E402
    Equipment,
    World,
    can_intercept_target,
    is_interceptable_threat,
)
from generate_four_level_qa import parse_cypher_mounts  # noqa: E402

from benchmark_v2 import (  # noqa: E402
    get_candidate_rank,
    is_legal_interceptor_v2,
    layer_tier,
    priority_chain,
    rank_sort_key,
    ranks_equal,
    dual_salvo_annotation,
    evaluate_l4,
    evaluate_l1,
    evaluate_l3,
    evaluate_scenario,
    iter_l4_scenarios,
    rule_hash,
    RULES_V2,
)

SQL_PATH = REPO_DIR / "PlanRAG1/mdqa_v6/output/mysql_data_v1.sql"
CYPHER_PATH = REPO_DIR / "PlanRAG1/mdqa_v6/output/1.cypher"


def make_threat(equip_id="T1", threat_class="anti_ship_missile", speed=1.0,
                trajectory="掠海突防", rcs=0.1, speed_band="supersonic",
                flight_profile="sea_skimming", target_domain="水面") -> Equipment:
    return Equipment(equip_id=equip_id, name=f"威胁{equip_id}", faction="蓝方",
                     category="导弹", max_range_km=200.0,
                     core_specs={"threat_class": threat_class, "speed_mach": speed,
                                 "trajectory": trajectory, "rcs": rcs,
                                 "speed_band": speed_band, "flight_profile": flight_profile,
                                 "target_domain": target_domain})


def make_interceptor(equip_id="I1", iclass="point_defense_missile", max_range=10.0,
                     min_range=0.5, speed=2.0, preferred=("anti_ship_missile",)) -> Equipment:
    return Equipment(equip_id=equip_id, name=f"拦截{equip_id}", faction="红方",
                     category="防空导弹", max_range_km=max_range,
                     core_specs={"interceptor_class": iclass, "speed_mach": speed,
                                 "min_range_km": min_range,
                                 "preferred_targets": list(preferred)})


class TestHardConstraints(unittest.TestCase):
    """Rule 1~4：硬性合法性约束。"""

    def test_R1_threat_scope(self):
        for tc in ("manned_aircraft", "cruise_missile", "ballistic_missile", "hypersonic_glide",
                   "air_to_surface_missile", "guided_bomb", "uav", "loitering_munition",
                   "rocket_artillery", "mortar_round", "anti_radiation_missile", "anti_ship_missile"):
            self.assertTrue(is_interceptable_threat(make_threat(threat_class=tc)), tc)
        self.assertFalse(is_interceptable_threat(make_threat(threat_class="asw_weapon")))
        self.assertFalse(is_interceptable_threat(make_threat(threat_class="torpedo")))

    def test_R2_subsurface_excluded(self):
        self.assertFalse(is_interceptable_threat(make_threat(flight_profile="subsurface_run")))
        self.assertFalse(is_interceptable_threat(make_threat(target_domain="水下目标")))

    def test_R3_preferred_targets_strict(self):
        threat = make_threat(threat_class="anti_ship_missile")
        matched = make_interceptor(preferred=("anti_ship_missile",))
        mismatched = make_interceptor(preferred=("cruise_missile",))
        empty = make_interceptor(preferred=())
        self.assertTrue(is_legal_interceptor_v2(matched, threat, 5.0))
        self.assertFalse(is_legal_interceptor_v2(mismatched, threat, 5.0))
        # v2 严格语义：空 preferred_targets 不合法（v1 代码为「无限制」）
        self.assertFalse(is_legal_interceptor_v2(empty, threat, 5.0))
        self.assertTrue(can_intercept_target(empty, threat, 5.0))  # v1 保留对照

    def test_R3_kb_no_empty_preferred_mounts(self):
        """当前知识库红方挂载防空装备 preferred_targets 全部非空 → v1/v2 合法性等价。"""
        world = World(SQL_PATH, CYPHER_PATH)
        mounts = parse_cypher_mounts(CYPHER_PATH)
        red_ad = {}
        for pid, lst in mounts.items():
            p = world.platforms.get(pid)
            if p is None or p.faction != "红方":
                continue
            for eid, _q in lst:
                eq = world.equipment.get(eid)
                if eq is not None and eq.core_specs.get("interceptor_class"):
                    red_ad[eid] = eq
        self.assertTrue(red_ad)
        for eq in red_ad.values():
            self.assertTrue(eq.core_specs.get("preferred_targets"), eq.equip_id)

    def test_R4_range_window(self):
        threat = make_threat(threat_class="anti_ship_missile")
        eq = make_interceptor(min_range=2.0, max_range=15.0)
        self.assertFalse(is_legal_interceptor_v2(eq, threat, 1.9))   # 低于 min_range
        self.assertFalse(is_legal_interceptor_v2(eq, threat, 15.1))  # 超过 max_range
        self.assertTrue(is_legal_interceptor_v2(eq, threat, 2.0))
        self.assertTrue(is_legal_interceptor_v2(eq, threat, 15.0))


class TestPriorityChains(unittest.TestCase):
    """Rule 5~14：优先拦截层链。"""

    def test_R5_R9_ballistic(self):
        # d >= 80km：中段 > 末段
        self.assertEqual(layer_tier("ballistic_missile", 100, "midcourse_missile_defense"), 0)
        self.assertEqual(layer_tier("ballistic_missile", 100, "terminal_missile_defense"), 1)
        # d < 80km：末段 > 中段
        self.assertEqual(layer_tier("ballistic_missile", 30, "terminal_missile_defense"), 0)
        self.assertEqual(layer_tier("ballistic_missile", 30, "midcourse_missile_defense"), 1)
        # 常规防空不同层比较（Rule 5）→ 全部落入兜底层（len(tiers)=2）
        self.assertEqual(layer_tier("ballistic_missile", 100, "area_air_defense"), 2)
        self.assertEqual(layer_tier("ballistic_missile", 100, "point_defense_missile"), 2)

    def test_R10_hypersonic(self):
        self.assertEqual(layer_tier("hypersonic_glide", 50, "counter_hypersonic"), 0)
        self.assertEqual(layer_tier("hypersonic_glide", 50, "terminal_missile_defense"), 1)
        self.assertEqual(layer_tier("hypersonic_glide", 50, "area_air_defense"), 2)

    def test_R11_cruise_anti_radiation_manned(self):
        for tc in ("cruise_missile", "anti_radiation_missile", "manned_aircraft"):
            self.assertEqual(layer_tier(tc, 30, "area_air_defense"), 0, tc)
            self.assertEqual(layer_tier(tc, 30, "point_defense_missile"), 1, tc)
            self.assertEqual(layer_tier(tc, 8, "point_defense_missile"), 0, tc)
            self.assertEqual(layer_tier(tc, 8, "area_air_defense"), 1, tc)  # 兜底（tiers=[[point]] → len=1）
            self.assertEqual(layer_tier(tc, 3, "ciws_gun"), 0, tc)
            self.assertEqual(layer_tier(tc, 3, "point_defense_missile"), 1, tc)

    def test_R12_anti_ship_ats(self):
        for tc in ("anti_ship_missile", "air_to_surface_missile"):
            self.assertEqual(layer_tier(tc, 20, "area_air_defense"), 0, tc)
            self.assertEqual(layer_tier(tc, 20, "point_defense_missile"), 1, tc)
            self.assertEqual(layer_tier(tc, 8, "point_defense_missile"), 0, tc)
            self.assertEqual(layer_tier(tc, 3, "ciws_gun"), 0, tc)
            self.assertEqual(layer_tier(tc, 3, "point_defense_missile"), 1, tc)

    def test_R13_uav_loitering(self):
        for tc in ("uav", "loitering_munition"):
            # 软/硬杀伤同层（文字规则未排序，v2 不引入代码发明的排序）
            self.assertEqual(layer_tier(tc, 5, "counter_uas_soft_kill"), 0, tc)
            self.assertEqual(layer_tier(tc, 5, "counter_uas_hard_kill"), 0, tc)
            self.assertEqual(layer_tier(tc, 5, "point_defense_missile"), 1, tc)
            self.assertEqual(layer_tier(tc, 5, "ciws_gun"), 1, tc)

    def test_R14_guided_bomb(self):
        # 三种优先资源同层
        self.assertEqual(layer_tier("guided_bomb", 4, "ciws_gun"), 0)
        self.assertEqual(layer_tier("guided_bomb", 4, "counter_uas_hard_kill"), 0)
        self.assertEqual(layer_tier("guided_bomb", 4, "point_defense_missile"), 0)
        # 「不应优先消耗远程区域防空导弹」→ area 落入兜底层
        self.assertEqual(layer_tier("guided_bomb", 4, "area_air_defense"), 1)

    def test_R8_rocket_mortar(self):
        for tc in ("rocket_artillery", "mortar_round"):
            self.assertEqual(layer_tier(tc, 3, "counter_rocket_artillery_mortar"), 0, tc)
            self.assertEqual(layer_tier(tc, 3, "ciws_gun"), 0, tc)
            self.assertEqual(layer_tier(tc, 3, "point_defense_missile"), 1, tc)

    def test_chain_tier_structure(self):
        self.assertEqual(priority_chain("anti_ship_missile", 3), [["ciws_gun"], ["point_defense_missile"]])
        self.assertEqual(priority_chain("uav", 5),
                         [["counter_uas_soft_kill", "counter_uas_hard_kill"],
                          ["point_defense_missile", "ciws_gun"]])


class TestRule15Lexicographic(unittest.TestCase):
    """Rule 15：严格字典序排序与并列拒绝。"""

    def _threat(self):
        return make_threat(threat_class="anti_ship_missile", speed=1.0)

    def test_tier_dominates_all_other_fields(self):
        """后一字段不得覆盖前一字段：tier 高者无论 range/speed 多少都获胜。"""
        threat = self._threat()
        d = 3.0
        ciws = make_interceptor("C1", iclass="ciws_gun", max_range=3.0, speed=0.1,
                                preferred=("anti_ship_missile",))
        point = make_interceptor("P1", iclass="point_defense_missile", max_range=15.0, speed=5.0,
                                 preferred=("anti_ship_missile",))
        r_ciws = get_candidate_rank(ciws, threat, d)
        r_point = get_candidate_rank(point, threat, d)
        self.assertLess(rank_sort_key(r_ciws), rank_sort_key(r_point))  # 排序键越小越优
        # v1 加权求和会让 point 反超（0.8+1.5+~0.87+5 > 4.8+1.5+1+0.1），v2 不允许

    def test_near_fit_before_range_fit(self):
        threat = make_threat(threat_class="cruise_missile")
        a = make_interceptor("A", iclass="point_defense_missile", max_range=8.0, speed=1.0,
                             preferred=("cruise_missile",))
        b = make_interceptor("B", iclass="point_defense_missile", max_range=10.0, speed=9.0,
                             preferred=("cruise_missile",))
        # near_fit 在严格 Rule 3 下对合法候选恒为 1，无法区分 —— 如实断言
        ra, rb = get_candidate_rank(a, threat, 8.0), get_candidate_rank(b, threat, 8.0)
        self.assertEqual(ra["near_fit"], 1.0)
        self.assertEqual(rb["near_fit"], 1.0)
        # range_fit 优先于 speed_fit：a 射程贴合 1.0、速度仅 1.0 马赫，
        # b 射程贴合 0.8、速度 9.0 马赫，a 仍应获胜（v1 总分制下 b 会反超）
        self.assertEqual(ra["range_fit"], 1.0)
        self.assertEqual(rb["range_fit"], 0.8)
        self.assertGreater(rb["speed_fit"], ra["speed_fit"])
        self.assertLess(rank_sort_key(ra), rank_sort_key(rb))

    def test_speed_fit_breaks_range_tie(self):
        threat = make_threat(threat_class="anti_ship_missile", speed=1.5)
        a = make_interceptor("A", iclass="point_defense_missile", max_range=10.0, speed=3.0)
        b = make_interceptor("B", iclass="point_defense_missile", max_range=10.0, speed=2.0)
        ra, rb = get_candidate_rank(a, threat, 5.0), get_candidate_rank(b, threat, 5.0)
        self.assertEqual(ra["range_fit"], rb["range_fit"])
        self.assertLess(rank_sort_key(ra), rank_sort_key(rb))

    def test_precision_rounding_creates_tie(self):
        """差异小于 1e-6 的指标舍入后视为并列。"""
        threat = self._threat()
        a = make_interceptor("A", iclass="point_defense_missile", max_range=10.0, speed=2.0)
        b = make_interceptor("B", iclass="point_defense_missile", max_range=10.0 + 1e-9, speed=2.0)
        ra, rb = get_candidate_rank(a, threat, 5.0), get_candidate_rank(b, threat, 5.0)
        self.assertTrue(ranks_equal(ra, rb))

    def test_rank_fields_rounded(self):
        threat = self._threat()
        rank = get_candidate_rank(make_interceptor(max_range=7.0, speed=3.0), threat, 4.0)
        for key in ("near_fit", "range_fit", "speed_fit"):
            self.assertEqual(round(rank[key], 6), rank[key])


class TestRule16Advisory(unittest.TestCase):
    def test_R16_annotation_only(self):
        low_rcs_fast = make_threat(rcs=0.1, speed_band="supersonic")
        big_rcs = make_threat(rcs=0.5, speed_band="subsonic")
        self.assertTrue(dual_salvo_annotation(low_rcs_fast))
        self.assertFalse(dual_salvo_annotation(big_rcs))
        # R16 不参与排序：threat 特征变化不改变候选名次
        threat_a = make_threat(rcs=0.1, speed_band="supersonic")
        threat_b = make_threat(rcs=0.9, speed_band="subsonic")
        cand = make_interceptor(max_range=8.0, speed=3.0)
        self.assertEqual(get_candidate_rank(cand, threat_a, 5.0), get_candidate_rank(cand, threat_b, 5.0))


class TestL4EvaluationOnKB(unittest.TestCase):
    """基于固定知识库快照的 L4 评估器测试。"""

    @classmethod
    def setUpClass(cls):
        cls.world = World(SQL_PATH, CYPHER_PATH)
        cls.mounts = parse_cypher_mounts(CYPHER_PATH)
        cls.scenarios = list(iter_l4_scenarios(cls.world, cls.mounts, legality="v2"))
        cls.by_key = {(s["attacker_id"], s["defender_id"], s["threat_id"],
                        s["engagement_distance_km"]): s for s in cls.scenarios}

    def _first_scenario(self):
        return self.scenarios[0]

    def test_kb_scenarios_nonempty(self):
        self.assertGreater(len(self.scenarios), 0)

    def test_l4_determinism_repeat(self):
        """相同输入重复计算完全一致。"""
        s = self._first_scenario()
        cond = self._condition_of(s)
        r1 = evaluate_l4(cond, self.world, self.mounts)
        r2 = evaluate_l4(cond, self.world, self.mounts)
        self.assertEqual(json.dumps(r1, sort_keys=True, ensure_ascii=False),
                         json.dumps(r2, sort_keys=True, ensure_ascii=False))
        self.assertTrue(r1["valid"] and r1["unique"])

    def test_l4_order_independence(self):
        """候选枚举顺序（挂载表顺序）不影响结果。"""
        s = self._first_scenario()
        cond = self._condition_of(s)
        base = evaluate_l4(cond, self.world, self.mounts)
        reversed_mounts = {pid: list(reversed(lst)) for pid, lst in self.mounts.items()}
        flipped = evaluate_l4(cond, self.world, reversed_mounts)
        self.assertEqual(base["answer"], flipped["answer"])
        self.assertEqual([c["equip_id"] for c in base["eligible_candidates"]],
                         [c["equip_id"] for c in flipped["eligible_candidates"]])

    def test_l4_invalid_conditions(self):
        s = self._first_scenario()
        cond = self._condition_of(s)
        bad = dict(cond)
        bad["attacker_platform"] = {"id": "NO_SUCH", "name": "x"}
        r = evaluate_l4(bad, self.world, self.mounts)
        self.assertFalse(r["valid"])
        self.assertEqual(r["rejection_reason"], "unknown_platform")

        bad2 = dict(cond)
        bad2["attacker_platform"], bad2["defender_platform"] = cond["defender_platform"], cond["attacker_platform"]
        r2 = evaluate_l4(bad2, self.world, self.mounts)
        self.assertFalse(r2["valid"])
        self.assertEqual(r2["rejection_reason"], "faction_mismatch")

        bad3 = dict(cond)
        bad3["engagement_distance_km"] = 1e6
        r3 = evaluate_l4(bad3, self.world, self.mounts)
        self.assertFalse(r3["valid"])
        self.assertEqual(r3["rejection_reason"], "distance_exceeds_platform_distance")

    def test_l4_all_scenarios_valid_or_flagged(self):
        """全场景重算：每个合法场景要么唯一答案，要么记录 ambiguous（绝不随机取第一）。"""
        n_unique, n_ambiguous, n_other = 0, 0, 0
        for s in self.scenarios[:400]:
            r = evaluate_l4(self._condition_of(s), self.world, self.mounts)
            if r["valid"] and r["unique"]:
                n_unique += 1
                self.assertIsNotNone(r["answer"]["interceptor_id"])
            elif r["rejection_reason"] == "ambiguous_best_candidate":
                n_ambiguous += 1
                self.assertGreaterEqual(len(r["tied_candidate_ids"]), 2)
            else:
                n_other += 1
                self.fail(f"v2 合法场景出现意外拒绝: {r['rejection_reason']} {r['rejection_detail']}")
        self.assertGreater(n_unique, 0)

    def _condition_of(self, s):
        threat = self.world.equipment[s["threat_id"]]
        return {
            "level": "L4",
            "attacker_platform": {"id": s["attacker_id"]},
            "defender_platform": {"id": s["defender_id"]},
            "main_threat_equipment": {"name": threat.name,
                                      "threat_class": threat.core_specs.get("threat_class", "")},
            "engagement_distance_km": s["engagement_distance_km"],
        }


class TestEvaluateScenarioDispatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.world = World(SQL_PATH, CYPHER_PATH)
        cls.mounts = parse_cypher_mounts(CYPHER_PATH)

    def test_dispatch_and_rule_metadata(self):
        cond = {"level": "L4", "engagement_distance_km": 5.0}
        r = evaluate_scenario(cond, self.world, self.mounts)
        self.assertEqual(r["rule_version"], "v2.0")
        self.assertEqual(r["rule_hash"], rule_hash())
        self.assertFalse(r["valid"])
        self.assertEqual(r["rejection_reason"], "invalid_condition")

    def test_rule_hash_stable(self):
        self.assertEqual(rule_hash(), rule_hash())
        self.assertRegex(rule_hash(), r"^[0-9a-f]{64}$")


class TestL1L3OnKB(unittest.TestCase):
    """L1/L3 唯一性验证测试（固定知识库）。"""

    @classmethod
    def setUpClass(cls):
        cls.world = World(SQL_PATH, CYPHER_PATH)
        cls.mounts = parse_cypher_mounts(CYPHER_PATH)

    def test_l1_longest_range_air_defense(self):
        cond = {"level": "L1", "query_type": "longest_range_air_defense", "speed_ge": 3.0}
        r = evaluate_l1(cond, self.world)
        self.assertTrue(r["valid"])
        self.assertTrue(r["unique"])
        self.assertTrue(r["answer"]["answer_entity"]["max_range_km"] > 0)

    def test_l1_ambiguous_speed_tie_detected(self):
        """构造 speed 并列：compare_top2 若第2/3名速度并列必须拒绝。"""
        cond = {"level": "L1", "query_type": "compare_top2", "category": "蓝方反舰/巡航来袭导弹"}
        r = evaluate_l1(cond, self.world)
        # 无论唯一或拒绝，均不允许出现未检测的并列
        if r["valid"]:
            speeds = [e["speed_mach"] for e in r["ranking_evidence"]]
            if len(speeds) >= 3:
                self.assertNotEqual(speeds[1], speeds[2])
        else:
            self.assertEqual(r["rejection_reason"], "ambiguous_best_candidate")

    def test_l3_multi_solution_rejected(self):
        """BP22 上 (0.0, 远程滑翔) 组合对应 2 个候选 → 多解拒绝。"""
        cond = {
            "level": "L3",
            "launch_platform": {"id": "BP22"},
            "observed_speed_mach": 0.0,
            "flight_feature": "远程滑翔",
        }
        r = evaluate_l3(cond, self.world, self.mounts)
        self.assertFalse(r["valid"])
        self.assertEqual(r["rejection_reason"], "ambiguous_observation")
        self.assertEqual(len(r["tied_candidate_ids"]), 2)

    def test_l3_unique_observation(self):
        """取一个唯一观测样例验证重算。"""
        found_unique = False
        for pid, lst in sorted(self.mounts.items()):
            p = self.world.platforms.get(pid)
            if p is None or p.faction != "蓝方":
                continue
            seen = set()
            for eid, _q in lst:
                eq = self.world.equipment.get(eid)
                if eq is None or not is_interceptable_threat(eq) or eq.core_specs.get("interceptor_class"):
                    continue
                speed = round(eq.core_specs.get("speed_mach", 0.0), 1)
                feature = eq.core_specs.get("trajectory") or eq.core_specs.get("penetration") or "高速突防"
                if (speed, feature) in seen:
                    continue
                seen.add((speed, feature))
                cond = {"level": "L3", "launch_platform": {"id": pid},
                        "observed_speed_mach": speed, "flight_feature": feature}
                r = evaluate_l3(cond, self.world, self.mounts)
                if r["valid"] and r["unique"]:
                    found_unique = True
                    self.assertIsNotNone(r["answer"]["target_weapon_id"])
                    break
                else:
                    self.assertEqual(r["rejection_reason"], "ambiguous_observation")
        self.assertTrue(found_unique)


class TestRulesV2Metadata(unittest.TestCase):
    def test_all_16_rules_declared_with_kind(self):
        ids = [r["id"] for r in RULES_V2["rules"]]
        self.assertEqual(ids, [f"R{i}" for i in range(1, 17)])
        for rule in RULES_V2["rules"]:
            self.assertIn(rule["kind"], {"hard_constraint", "ranking", "advisory"}, rule["id"])
            self.assertTrue(rule["v2_formal"], rule["id"])
            self.assertTrue(rule["enforcement"], rule["id"])

    def test_v1_vs_v2_legality_equivalence_on_kb(self):
        """当前知识库上 v1/v2 合法性判定等价（Rule 3 严格化不改变结果）。"""
        world = World(SQL_PATH, CYPHER_PATH)
        mounts = parse_cypher_mounts(CYPHER_PATH)
        from benchmark_v2.evaluator import _mounted_equipment
        checked = 0
        for s in iter_l4_scenarios(world, mounts, legality="any"):
            threat = world.equipment[s["threat_id"]]
            for eq in _mounted_equipment(world, mounts, s["defender_id"]):
                self.assertEqual(
                    can_intercept_target(eq, threat, s["engagement_distance_km"]),
                    is_legal_interceptor_v2(eq, threat, s["engagement_distance_km"]),
                    f"{eq.equip_id} vs {threat.equip_id}@{s['engagement_distance_km']}km",
                )
                checked += 1
        self.assertGreater(checked, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
