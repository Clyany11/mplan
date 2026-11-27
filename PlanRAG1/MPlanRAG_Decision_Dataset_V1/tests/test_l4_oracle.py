# -*- coding: utf-8 -*-
"""阶段3单元测试：L4InterceptionOracle（RB-L4-1.0）五阶段确定性拦截 Oracle。

核心保障：
1. 500 条 benchmark_v2_L4 样本逐字段复算零偏差（Oracle 与官方 evaluator 语义一致）；
2. rules_def.RULES_V2 与 rules_v2.json 内容一致（不存在第二套规则）；
3. 五种决策状态各有真实触发样本：
   UNIQUE_CANDIDATE / AMBIGUOUS / NO_ELIGIBLE_RESOURCE /
   THREAT_NOT_INTERCEPTABLE / INSUFFICIENT_EVIDENCE（另含 INVALID_CONDITION 防线）；
4. 确定性：同条件重复计算结果完全一致；
5. F7 故障注入：窗口内不得计算答案，恢复后正常计算。
"""

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from src.l4_world_store import L4WorldStore  # noqa: E402
from src.l4_interception_oracle import (  # noqa: E402
    L4InterceptionOracle, candidate_rank, haversine_km, rules_def,
)

SQL = ROOT.parent / "mdqa_v6" / "output" / "mysql_data_v1.sql"
CYPHER = ROOT.parent / "mdqa_v6" / "output" / "neo4j_data_v1.cypher"
RULES = ROOT.parent / "mdqa_v6" / "output" / "rules_v2.json"
BENCH_L4 = ROOT.parent / "mdqa_v6" / "output" / "benchmark_v2" / "benchmark_v2_L4.json"

# 官方离散距离网格（evaluator._DISTANCE_GRID 的副本，仅测试枚举用）
_DISTANCE_GRID = {
    "guided_bomb": (1.5, 3.5, 4.5, 8.0),
    "uav": (1.5, 3.5, 4.5, 8.0),
    "loitering_munition": (1.5, 3.5, 4.5, 8.0),
    "rocket_artillery": (1.5, 3.5, 4.5, 8.0),
    "mortar_round": (1.5, 3.5, 4.5, 8.0),
    "air_to_surface_missile": (3.5, 4.5, 8.0, 15.0, 30.0),
    "anti_radiation_missile": (3.5, 4.5, 8.0, 15.0, 30.0),
    "anti_ship_missile": (3.5, 4.5, 8.0, 15.0, 30.0),
    "cruise_missile": (8.0, 15.0, 30.0, 80.0),
    "manned_aircraft": (8.0, 15.0, 30.0, 80.0),
    "ballistic_missile": (30.0, 80.0, 150.0, 300.0),
    "hypersonic_glide": (30.0, 80.0, 150.0, 300.0),
}


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def bench_items():
    return json.loads(BENCH_L4.read_text(encoding="utf-8"))


def make_condition(item):
    cond = item["condition"]
    return {
        "attacker_platform": {"id": cond["attacker_platform"]["id"]},
        "defender_platform": {"id": cond["defender_platform"]["id"]},
        "main_threat_equipment": {
            "name": cond["main_threat_equipment"]["name"],
            "threat_class": cond["main_threat_equipment"]["threat_class"],
        },
        "engagement_distance_km": cond["engagement_distance_km"],
    }


class OracleBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = L4WorldStore(SQL, CYPHER, RULES)
        cls.oracle = L4InterceptionOracle(cls.store)


class TestRuleConsistency(OracleBase):
    def test_rules_def_equals_rules_v2_json(self):
        """rules_def.py（层级链实现源）与 rules_v2.json 内容必须一致。"""
        self.assertEqual(canonical(rules_def.RULES_V2),
                         canonical(self.store.rules_doc))

    def test_haversine_matches_benchmark(self):
        sample = bench_items()[0]
        gold = sample["metadata"]["gold"]
        # BP24@LOC-B3 ↔ RP08@LOC-R4
        self.assertAlmostEqual(
            haversine_km(14.5, 120.9, 24.8, 120.2),
            gold["platform_distance_km"], places=5)


class TestReproduce500(OracleBase):
    def test_reproduce_all_500_field_by_field(self):
        items = bench_items()
        self.assertEqual(len(items), 500)
        failures = []
        for item in items:
            meta = item["metadata"]
            gold = meta["gold"]
            result = self.oracle.evaluate(make_condition(item))
            cond_id = "%s->%s d=%s" % (
                item["condition"]["attacker_platform"]["id"],
                item["condition"]["defender_platform"]["id"],
                item["condition"]["engagement_distance_km"])
            checks = [
                ("status", result["decision_status"], "UNIQUE_CANDIDATE"),
                ("interceptor_id", result["interceptor_id"], gold["interceptor_id"]),
                ("interceptor_name", result["interceptor_name"], gold["interceptor_name"]),
                ("interceptor_class", result["interceptor_class"], gold["interceptor_class"]),
                ("answer_text", result["answer_text"], gold["answer_text"]),
                ("rank", result["rank"], gold["rank"]),
                ("dual_salvo", result["dual_salvo"], gold["dual_salvo"]),
                ("threat_id", result["threat_id"], gold["threat_id"]),
                ("platform_distance", result["platform_distance_km"],
                 round(gold["platform_distance_km"], 6)),
                ("eligible_ids", [r["equip_id"] for r in result["ranking"]],
                 [c["equip_id"] for c in meta["eligible_candidates"]]),
                ("ranking_evidence", result["ranking"],
                 [{k: row[k] for k in
                   ("equip_id", "tier", "near_fit", "range_fit", "speed_fit")}
                  for row in meta["ranking_evidence"]]),
                ("rule_refs", result["rule_refs"], list(item["source_ids"]["rules"])),
            ]
            for name, actual, expected in checks:
                if actual != expected:
                    failures.append(
                        f"{cond_id} [{name}] 实际={actual!r} 期望={expected!r}")
        self.assertEqual(failures, [], "\n".join(failures[:20]))

    def test_determinism(self):
        item = bench_items()[0]
        first = self.oracle.evaluate(make_condition(item))
        second = self.oracle.evaluate(make_condition(item))
        self.assertEqual(canonical(first), canonical(second))


class TestDecisionStatuses(OracleBase):
    def _cond(self, attacker, defender, threat_name, threat_class, distance):
        return {
            "attacker_platform": {"id": attacker},
            "defender_platform": {"id": defender},
            "main_threat_equipment": {"name": threat_name,
                                       "threat_class": threat_class},
            "engagement_distance_km": distance,
        }

    def test_threat_not_interceptable_decoy(self):
        """BM71 (decoy_jammer) 不在 R1 的 12 类 → 全候选阶段1失败。"""
        # 需要一个挂载 BM71 的蓝方平台
        carriers = [pid for pid, rows in self.store.loadouts.items()
                    if "BM71" in {r["equip_id"] for r in rows}
                    and self.store.platform(pid)["faction"] == "蓝方"]
        self.assertTrue(carriers)
        result = self.oracle.evaluate(
            self._cond(carriers[0], "RP08", "ADM-160B MALD", "decoy_jammer", 30.0))
        self.assertEqual(result["decision_status"], "THREAT_NOT_INTERCEPTABLE")
        self.assertEqual(result["rule_refs"], ["R1"])
        self.assertTrue(all(
            c["stage1_legality"]["status"] == "FAIL" for c in result["candidate_audit"]))

    def test_threat_not_interceptable_torpedo(self):
        """BM77 (asw_weapon) → R2 水下不可拦截。"""
        carriers = [pid for pid, rows in self.store.loadouts.items()
                    if "BM77" in {r["equip_id"] for r in rows}
                    and self.store.platform(pid)["faction"] == "蓝方"]
        self.assertTrue(carriers)
        result = self.oracle.evaluate(
            self._cond(carriers[0], "RP08", "Mk 54 Lightweight Torpedo",
                       "asw_weapon", 5.0))
        self.assertEqual(result["decision_status"], "THREAT_NOT_INTERCEPTABLE")
        self.assertIn("R2", result["rule_refs"])

    def test_no_eligible_resource(self):
        """d=500km 超出 RP08 全部挂载武器射程 → 无合格候选。"""
        result = self.oracle.evaluate(
            self._cond("BP24", "RP08", "AGM-158D JASSM-XR", "cruise_missile", 500.0))
        self.assertEqual(result["decision_status"], "NO_ELIGIBLE_RESOURCE")
        self.assertIsNone(result["unique_candidate_id"])
        self.assertEqual(result["rule_refs"], ["R1", "R11", "R3", "R4"])
        self.assertTrue(result["candidate_audit"])
        self.assertTrue(all(not c["eligible"] for c in result["candidate_audit"]))

    def test_range_boundary_inclusive(self):
        """R4 边界值：d=max_range 合法、d 略超界失败、胜者跨边界切换。"""
        # RM36 (max 70.0) 与 RM25 同层竞争：d=70 时 RM36 range_fit=1.0 取胜
        at_max = self.oracle.evaluate(
            self._cond("BP24", "RP08", "AGM-158D JASSM-XR", "cruise_missile", 70.0))
        self.assertEqual(at_max["decision_status"], "UNIQUE_CANDIDATE")
        self.assertEqual(at_max["unique_candidate_id"], "RM36")
        audit = {c["equip_id"]: c for c in at_max["candidate_audit"]}
        self.assertEqual(audit["RM36"]["stage3_constraint"]["status"], "PASS")

        over = self.oracle.evaluate(
            self._cond("BP24", "RP08", "AGM-158D JASSM-XR", "cruise_missile", 70.01))
        audit_over = {c["equip_id"]: c for c in over["candidate_audit"]}
        self.assertEqual(audit_over["RM36"]["stage3_constraint"],
                         {"status": "FAIL", "reason": "RANGE_NOT_SATISFIED"})
        # RM36 出局后 RM25 (area 同层) 接管
        self.assertEqual(over["unique_candidate_id"], "RM25")

        # min 边界：RM28 min=0.5，d=0.5 合法、d=0.49 失败
        at_min = self.oracle.evaluate(
            self._cond("BP24", "RP08", "AGM-158D JASSM-XR", "cruise_missile", 0.5))
        audit_min = {c["equip_id"]: c for c in at_min["candidate_audit"]}
        self.assertEqual(audit_min["RM28"]["stage3_constraint"]["status"], "PASS")
        under_min = self.oracle.evaluate(
            self._cond("BP24", "RP08", "AGM-158D JASSM-XR", "cruise_missile", 0.49))
        audit_under = {c["equip_id"]: c for c in under_min["candidate_audit"]}
        self.assertEqual(audit_under["RM28"]["stage3_constraint"],
                         {"status": "FAIL", "reason": "RANGE_NOT_SATISFIED"})

    def test_stage2_not_preferred(self):
        """R3：候选不含 threat_class → TARGET_NOT_PREFERRED。"""
        # guided_bomb 对 RP08 的 RM25 (preferred 不含 guided_bomb) 阶段2失败
        carriers = [pid for pid, rows in self.store.loadouts.items()
                    if any(self.store.equipment(r["equip_id"])["core_specs"].get(
                        "threat_class") == "guided_bomb" for r in rows)
                    and self.store.platform(pid)["faction"] == "蓝方"]
        self.assertTrue(carriers)
        threat = next(r for r in self.store.loadout_equipment(carriers[0])
                      if r["core_specs"].get("threat_class") == "guided_bomb")
        result = self.oracle.evaluate(
            self._cond(carriers[0], "RP08", threat["name"], "guided_bomb", 4.5))
        audit = {c["equip_id"]: c for c in result["candidate_audit"]}
        self.assertEqual(audit["RM25"]["stage2_compatibility"],
                         {"status": "FAIL", "reason": "TARGET_NOT_PREFERRED"})
        # 近防炮 RM29 的 preferred 含 guided_bomb 且 4.5km 在射程内 → 合法候选
        self.assertTrue(audit["RM29"]["eligible"])

    def test_insufficient_evidence_mysql_fault(self):
        """F7：MySQL 故障窗口内不得计算答案；恢复后正常。"""
        cond = self._cond("BP24", "RP08", "AGM-158D JASSM-XR", "cruise_missile", 80.0)
        faults = [{"source": "mysql", "from_s": 0, "until_s": 100,
                   "reason": "演练MySQL链路中断"}]
        result = self.oracle.evaluate(cond, as_of_s=50, faults=faults)
        self.assertEqual(result["decision_status"], "INSUFFICIENT_EVIDENCE")
        self.assertIsNone(result["interceptor_id"])
        self.assertEqual(result["data_completeness"], "INSUFFICIENT")
        self.assertEqual(result["evidence_refs"], [])

        recovered = self.oracle.evaluate(cond, as_of_s=100, faults=faults)
        self.assertEqual(recovered["decision_status"], "UNIQUE_CANDIDATE")
        self.assertEqual(recovered["unique_candidate_id"], "RM25")

    def test_insufficient_evidence_rules_fault(self):
        cond = self._cond("BP24", "RP08", "AGM-158D JASSM-XR", "cruise_missile", 80.0)
        faults = [{"source": "rules", "from_s": 0, "until_s": 60,
                   "reason": "规则文件不可达"}]
        result = self.oracle.evaluate(cond, as_of_s=30, faults=faults)
        self.assertEqual(result["decision_status"], "INSUFFICIENT_EVIDENCE")

    def test_invalid_conditions(self):
        # 未知平台
        bad = self._cond("BP99", "RP08", "AGM-158D JASSM-XR", "cruise_missile", 80.0)
        self.assertEqual(
            self.oracle.evaluate(bad)["decision_status"], "INVALID_CONDITION")
        # 阵营颠倒（红方攻击）
        flipped = self._cond("RP08", "RP03", "AGM-158D JASSM-XR",
                             "cruise_missile", 10.0)
        self.assertEqual(
            self.oracle.evaluate(flipped)["decision_status"], "INVALID_CONDITION")
        # 威胁未挂载在攻击方
        not_mounted = self._cond("BP22", "RP08", "AGM-158D JASSM-XR",
                                "cruise_missile", 80.0)
        self.assertEqual(
            self.oracle.evaluate(not_mounted)["decision_status"], "INVALID_CONDITION")

    def test_candidate_audit_covers_radars(self):
        """非拦截资源（雷达 RE04）在阶段1标记 NOT_INTERCEPTOR。"""
        result = self.oracle.evaluate(
            self._cond("BP24", "RP08", "AGM-158D JASSM-XR", "cruise_missile", 80.0))
        audit = {c["equip_id"]: c for c in result["candidate_audit"]}
        self.assertIn("RE04", audit)
        self.assertEqual(audit["RE04"]["stage1_legality"],
                         {"status": "FAIL", "reason": "NOT_INTERCEPTOR"})
        # 每个挂载装备都有五阶段记录结构
        for entry in result["candidate_audit"]:
            self.assertIn("stage1_legality", entry)
            self.assertIn("stage2_compatibility", entry)
            self.assertIn("stage3_constraint", entry)
            self.assertIn("stage4_rank", entry)

    def test_evidence_refs_complete(self):
        result = self.oracle.evaluate(
            self._cond("BP24", "RP08", "AGM-158D JASSM-XR", "cruise_missile", 80.0))
        refs = result["evidence_refs"]
        for expected in ("mysql.military_platforms:BP24",
                         "mysql.military_platforms:RP08",
                         "mysql.platform_loadout:BP24",
                         "mysql.platform_loadout:RP08",
                         "neo4j.DEPLOYED_AT:BP24",
                         "neo4j.DEPLOYED_AT:RP08",
                         "rules_v2.json"):
            self.assertIn(expected, refs)


class TestAmbiguous(OracleBase):
    def test_real_ambiguous_case_exists_and_is_stable(self):
        """在离散场景空间中搜索真实 AMBIGUOUS 样本。

        benchmark_v2 生成时曾拒绝 19 个歧义样本；本测试证明当前知识库上
        Oracle 仍能真实触发 AMBIGUOUS（而非只有规则定义），且返回全部并列
        候选、不按 ID/顺序破平。
        """
        attackers = sorted(
            pid for pid, row in self.store.platforms.items()
            if row["faction"] == "蓝方" and any(
                row_t["core_specs"].get("threat_class") in _DISTANCE_GRID
                and not row_t["core_specs"].get("interceptor_class")
                for row_t in self.store.loadout_equipment(pid)))
        defenders = sorted(
            pid for pid, row in self.store.platforms.items()
            if row["faction"] == "红方" and self.store.defense_loadout(pid))
        self.assertTrue(attackers and defenders)

        ambiguous_cases = []
        for attacker in attackers:
            threats = [row for row in self.store.loadout_equipment(attacker)
                       if row["core_specs"].get("threat_class") in _DISTANCE_GRID
                       and not row["core_specs"].get("interceptor_class")]
            for threat in threats:
                for defender in defenders:
                    dep_a = self.store.deployment(attacker)
                    dep_d = self.store.deployment(defender)
                    if dep_a is None or dep_d is None:
                        continue
                    loc_a = self.store.location(dep_a)
                    loc_d = self.store.location(dep_d)
                    ceiling = max(1.0, round(haversine_km(
                        loc_a["latitude"], loc_a["longitude"],
                        loc_d["latitude"], loc_d["longitude"]), 1))
                    for distance in _DISTANCE_GRID[threat["core_specs"]["threat_class"]]:
                        d = min(distance, ceiling)
                        if d < 1.0:
                            continue
                        cond = {
                            "attacker_platform": {"id": attacker},
                            "defender_platform": {"id": defender},
                            "main_threat_equipment": {
                                "name": threat["name"],
                                "threat_class": threat["core_specs"]["threat_class"]},
                            "engagement_distance_km": d,
                        }
                        result = self.oracle.evaluate(cond)
                        if result["decision_status"] == "AMBIGUOUS":
                            ambiguous_cases.append((cond, result))
                            break  # 该 defender 只取一个距离
                    if len(ambiguous_cases) >= 3:
                        break
                if len(ambiguous_cases) >= 3:
                    break
            if len(ambiguous_cases) >= 3:
                break

        self.assertTrue(ambiguous_cases,
                        "离散场景空间中未找到真实 AMBIGUOUS 样本——歧义机制缺乏真实测试")
        cond, result = ambiguous_cases[0]
        tied = result["ambiguous_candidate_ids"]
        self.assertGreaterEqual(len(tied), 2)
        self.assertEqual(tied, sorted(tied))
        # 全部并列候选四字段完全一致（R15 全等才判并列）
        ranks = {c["equip_id"]: c["stage4_rank"]
                 for c in result["candidate_audit"] if c["eligible"]}
        for equip_id in tied:
            self.assertEqual(ranks[equip_id], ranks[tied[0]])
        # 歧义时禁止给出唯一答案
        self.assertIsNone(result["unique_candidate_id"])
        self.assertIsNone(result["answer_text"])
        self.assertEqual(result["rule_refs"][-1], "R15")
        # 确定性：重算结果一致
        again = self.oracle.evaluate(copy.deepcopy(cond))
        self.assertEqual(canonical(result), canonical(again))


class TestRankFormulas(OracleBase):
    def test_candidate_rank_formulas(self):
        """range_fit / speed_fit 公式与 precision 块声明一致。"""
        rm25 = self.store.equipment("RM25")
        bm80 = self.store.equipment("BM80")
        rank = candidate_rank(rm25, bm80, 80.0)
        # range_fit = 1 - |250-80|/250 = 0.32
        self.assertEqual(rank["range_fit"], 0.32)
        # speed_fit = min(4.2/0.85, 2.0) = 2.0
        self.assertEqual(rank["speed_fit"], 2.0)
        self.assertEqual(rank["near_fit"], 1.0)
        # cruise_missile @80km → area_air_defense 为第 0 层
        self.assertEqual(rank["tier"], 0)


if __name__ == "__main__":
    unittest.main()
