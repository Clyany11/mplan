# -*- coding: utf-8 -*-
"""阶段5单元测试：L4QuestionWriter 题干渲染 + 泄漏检查（全量 320 场景 / 1600 题）。

核心保障（任务书 §六/§八）：
1. 数量与身份：1600 条 QA 样本，task_id 全局唯一且与场景/事件一一对应；
2. 题干要素完备：攻击方平台名、防守方平台名、威胁装备名、交战距离、
   时点、任务目标、叙事背景四要素全部出现在题面；
3. 零泄漏：check_leakage 对全部 1600 题零违例（Gold 武器名/编号、状态词、
   规则编号、层级数值、阈值词、answer_text 片段均不得出现在题面）；
4. Question/Gold 分离：overlay/fault 原始定义（含被移除的 Gold 装备编号）
   只存在于 Gold 侧；Gold 关键字段与事件 oracle_result 逐项一致；
5. 五种决策状态全覆盖且带中文口径说明；
6. 确定性：同一事件二次渲染输出完全一致（场景生成确定性已由阶段4覆盖）。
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
from src.l4_scenario_gen import L4ScenarioGenerator  # noqa: E402
from src.l4_question_writer import (  # noqa: E402
    DECISION_STATUS_CN,
    L4QuestionWriter,
    check_leakage,
)

SQL = ROOT.parent / "mdqa_v6" / "output" / "mysql_data_v1.sql"
CYPHER = ROOT.parent / "mdqa_v6" / "output" / "neo4j_data_v1.cypher"
RULES = ROOT.parent / "mdqa_v6" / "output" / "rules_v2.json"

SAMPLE_KEYS = {
    "task_id", "level", "scenario_id", "family", "family_cn", "task_kind",
    "event_index", "as_of_s", "question", "question_goal", "goal_sanitized",
    "condition", "narrative", "required_sources", "allowed_tools", "gold",
}
GOLD_KEYS = {
    "decision_status", "decision_status_cn", "answer_text", "interceptor_id",
    "interceptor_name", "interceptor_class", "unique_candidate_id",
    "ambiguous_candidate_ids", "dual_salvo", "rule_refs", "rank", "ranking",
    "evidence_refs", "threat_id", "threat_class", "engagement_distance_km",
    "platform_distance_km", "data_completeness", "oracle_version",
    "as_of_s", "scenario_overlays", "scenario_faults", "answer_format",
}
EXPECTED_STATUSES = {
    "UNIQUE_CANDIDATE", "AMBIGUOUS", "NO_ELIGIBLE_RESOURCE",
    "THREAT_NOT_INTERCEPTABLE", "INSUFFICIENT_EVIDENCE",
}


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


class TestL4QuestionWriter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        store = L4WorldStore(SQL, CYPHER, RULES)
        oracle = L4InterceptionOracle(store)
        gen = L4ScenarioGenerator(store, oracle)
        cls.store = store
        cls.scenarios = gen.generate()
        cls.events = {(sc["scenario_id"], ev["event_index"]): ev
                      for sc in cls.scenarios for ev in sc["events"]}
        writer = L4QuestionWriter(store)
        cls.samples = writer.write_all(cls.scenarios)
        cls.family_cn_by_scenario = {sc["scenario_id"]: sc["family_cn"]
                                     for sc in cls.scenarios}

    # ---------------------------------------------------------------- 数量身份

    def test_1600_samples_unique_task_ids(self):
        self.assertEqual(len(self.samples), 1600)
        task_ids = [s["task_id"] for s in self.samples]
        self.assertEqual(len(set(task_ids)), 1600)
        for sample in self.samples:
            self.assertEqual(sample["level"], "L4")
            event = self.events[(sample["scenario_id"],
                                 sample["event_index"])]
            self.assertEqual(
                sample["task_id"],
                "%s_L4_%02d" % (sample["scenario_id"],
                                sample["event_index"]))
            self.assertEqual(sample["task_kind"], event["task_kind"])
            self.assertEqual(
                sample["family_cn"],
                self.family_cn_by_scenario[sample["scenario_id"]])

    def test_sample_and_gold_schema(self):
        for sample in self.samples:
            self.assertEqual(set(sample.keys()), SAMPLE_KEYS)
            self.assertEqual(set(sample["gold"].keys()), GOLD_KEYS)
            self.assertEqual(sample["condition"],
                             self.events[(sample["scenario_id"],
                                          sample["event_index"])]["condition"])
            self.assertEqual(sample["narrative"],
                             self.events[(sample["scenario_id"],
                                          sample["event_index"])]["narrative"])
            self.assertEqual(sample["as_of_s"],
                             self.events[(sample["scenario_id"],
                                          sample["event_index"])]["as_of_s"])

    # ---------------------------------------------------------------- 题干要素

    def test_question_contains_required_facts(self):
        for sample in self.samples:
            question = sample["question"]
            cond = sample["condition"]
            narrative = sample["narrative"]
            for token in (
                narrative["attacker_name"],
                narrative["defender_name"],
                narrative["attacker_location"],
                narrative["defender_location"],
                cond["main_threat_equipment"]["name"],
                "%g" % float(cond["engagement_distance_km"]),
                "开局后 %d 秒" % sample["as_of_s"],
                sample["question_goal"],
            ):
                self.assertIn(token, question,
                               "%s 题干缺少要素: %s" % (sample["task_id"],
                                                        token))

    def test_goal_not_in_question_side_keys(self):
        """原始 goal 若触发脱敏，样本只保留脱敏后版本（防 Gold 名随元数据泄漏）。"""
        for sample in self.samples:
            if sample["goal_sanitized"]:
                event = self.events[(sample["scenario_id"],
                                     sample["event_index"])]
                self.assertNotIn(event["question_goal"],
                                 json.dumps(sample, ensure_ascii=False))

    def test_fallback_sanitization_path(self):
        """构造泄漏 goal：F4 下界审核应兜底脱敏，其他 task_kind 应直接报错。"""
        writer = L4QuestionWriter(self.store)
        injected = []
        for (scenario_id, index), event in sorted(self.events.items()):
            oracle = event["oracle_result"]
            gold_name = oracle.get("interceptor_name")
            if not gold_name:
                continue
            scenario = next(sc for sc in self.scenarios
                            if sc["scenario_id"] == scenario_id)
            poisoned = dict(event)
            poisoned["question_goal"] = (
                event["question_goal"] + "请特别关注“%s”" % gold_name)
            if event["task_kind"] in ("constraint_min_boundary",
                                      "constraint_under_boundary"):
                sample = writer.write_qa_pair(scenario, poisoned)
                self.assertTrue(sample["goal_sanitized"])
                self.assertNotIn(gold_name, sample["question"])
                self.assertNotIn(gold_name, sample["question_goal"])
                injected.append(sample["task_id"])
            else:
                with self.assertRaises(RuntimeError):
                    writer.write_qa_pair(scenario, poisoned)
            if len(injected) >= 5:
                break
        self.assertGreaterEqual(len(injected), 1,
                                "知识库上未找到可注入的 F4 下界 UNIQUE 事件")

    # ---------------------------------------------------------------- 零泄漏

    def test_no_leakage_all_1600(self):
        writer = L4QuestionWriter(self.store)
        for sample in self.samples:
            event = self.events[(sample["scenario_id"],
                                 sample["event_index"])]
            oracle = event["oracle_result"]
            extra = [self.store.equipment(cid)["name"]
                     for cid in oracle.get("ambiguous_candidate_ids") or []]
            violations = check_leakage(sample["question"], oracle, extra)
            self.assertEqual(
                violations, [],
                "%s 题干泄漏: %s" % (sample["task_id"], violations))
            # 样本 Question 侧（题面 + 结构化条件 + 元数据）不得含 overlay/fault
            # 原始定义（changes.remove 内有 Gold 装备编号）
            question_side = {k: v for k, v in sample.items() if k != "gold"}
            self.assertNotIn("scenario_overlays", question_side)
            self.assertNotIn("scenario_faults", question_side)

    def test_check_leakage_unit(self):
        oracle_unique = {
            "interceptor_name": "红旗-17A近程防空导弹", "interceptor_id": "RM31",
            "unique_candidate_id": "RM31", "ambiguous_candidate_ids": [],
            "answer_text": "应优先采取“近程防空”对应的拦截层，调用“红旗-17A近程防空导弹”。",
        }
        oracle_ambiguous = {
            "interceptor_name": None, "interceptor_id": None,
            "unique_candidate_id": None,
            "ambiguous_candidate_ids": ["RM31", "RM40"],
            "answer_text": None,
        }
        clean = ("蓝方平台对红方平台构成主要威胁，交战距离约 1.5 公里，"
                 "请给出拦截决策。")
        self.assertEqual(check_leakage(clean, oracle_unique), [])
        self.assertEqual(check_leakage(clean, oracle_ambiguous,
                                        ["某型近防火炮甲", "某型近防火炮乙"]),
                         [])
        # 1. Gold 武器名/编号
        self.assertTrue(check_leakage("可调用红旗-17A近程防空导弹",
                                      oracle_unique))
        self.assertTrue(check_leakage("编号 RM31 可用", oracle_unique))
        self.assertTrue(check_leakage("可用某型近防火炮甲",
                                      oracle_ambiguous,
                                      ["某型近防火炮甲"]))
        # 2. 状态词
        self.assertTrue(check_leakage("当前为 AMBIGUOUS 状态", oracle_unique))
        # 3. 规则编号（RM31/PL-15/S-400 不得误伤）
        self.assertTrue(check_leakage("依据 R15 排序", oracle_unique))
        self.assertTrue(check_leakage("按 R4 约束", oracle_unique))
        self.assertEqual(check_leakage("编号 RM55 与 PL-15、S-400 无关",
                                       oracle_ambiguous), [])
        # 4. 层级数值
        self.assertTrue(check_leakage("应选第2层拦截", oracle_unique))
        self.assertTrue(check_leakage("tier 2 层级", oracle_unique))
        # 5. 阈值词
        self.assertTrue(check_leakage("该武器 RCS 约 0.1", oracle_unique))
        self.assertTrue(check_leakage("建议双发齐射", oracle_unique))
        # 6. answer_text 片段
        self.assertTrue(check_leakage(
            "应优先采取“近程防空”对应的拦截层", oracle_unique))

    # ---------------------------------------------------------------- Gold 一致

    def test_gold_matches_oracle_result(self):
        copy_fields = ("decision_status", "answer_text", "interceptor_id",
                       "interceptor_name", "interceptor_class",
                       "unique_candidate_id", "ambiguous_candidate_ids",
                       "dual_salvo", "rule_refs", "ranking",
                       "engagement_distance_km", "platform_distance_km",
                       "evidence_refs")
        for sample in self.samples:
            event = self.events[(sample["scenario_id"],
                                 sample["event_index"])]
            oracle = event["oracle_result"]
            gold = sample["gold"]
            for field in copy_fields:
                self.assertEqual(gold[field], oracle[field],
                                 "%s gold.%s 与 Oracle 不一致"
                                 % (sample["task_id"], field))
            self.assertEqual(gold["as_of_s"], event["as_of_s"])
            self.assertEqual(gold["scenario_overlays"],
                            event["scenario_overlays"])
            self.assertEqual(gold["scenario_faults"],
                            event["scenario_faults"])
            self.assertEqual(gold["decision_status_cn"],
                            DECISION_STATUS_CN[gold["decision_status"]])

    def test_gold_status_semantics(self):
        counter = Counter(s["gold"]["decision_status"] for s in self.samples)
        self.assertEqual(set(counter), EXPECTED_STATUSES)
        self.assertEqual(counter["UNIQUE_CANDIDATE"], 1145)
        self.assertEqual(counter["AMBIGUOUS"], 80)
        self.assertEqual(counter["NO_ELIGIBLE_RESOURCE"], 95)
        self.assertEqual(counter["THREAT_NOT_INTERCEPTABLE"], 120)
        self.assertEqual(counter["INSUFFICIENT_EVIDENCE"], 160)
        for sample in self.samples:
            gold = sample["gold"]
            if gold["decision_status"] == "UNIQUE_CANDIDATE":
                self.assertIsNotNone(gold["answer_text"])
                self.assertIn(gold["interceptor_name"], gold["answer_text"])
                self.assertIn(gold["interceptor_class"], gold["answer_text"])
                if gold["dual_salvo"]:
                    self.assertIn("双发齐射", gold["answer_text"])
                self.assertTrue(gold["rule_refs"])
                self.assertIsNotNone(gold["rank"])
                self.assertTrue(gold["ranking"])
            else:
                self.assertIsNone(gold["answer_text"])
                self.assertIsNone(gold["interceptor_id"])
                self.assertIsNone(gold["interceptor_name"])
            if gold["decision_status"] == "INSUFFICIENT_EVIDENCE":
                self.assertEqual(gold["data_completeness"], "INSUFFICIENT")

    # ---------------------------------------------------------------- 确定性

    def test_deterministic_rerender(self):
        writer = L4QuestionWriter(self.store)
        for scenario in self.scenarios[:40]:  # 5 族抽检 + 全量 JSON 比对
            for event in scenario["events"]:
                first = writer.write_qa_pair(scenario, event)
                second = writer.write_qa_pair(scenario, event)
                self.assertEqual(canonical(first), canonical(second))
        # 全量二次渲染
        rerendered = writer.write_all(self.scenarios)
        self.assertEqual(canonical(rerendered), canonical(self.samples))


if __name__ == "__main__":
    unittest.main()
