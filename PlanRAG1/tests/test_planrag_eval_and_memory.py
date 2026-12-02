"""Offline verification suite for Schema, WorkingMemory, DecisionEvaluator, PlanRAG_eval, and Episodic Memory."""

from __future__ import annotations

import hashlib
import math
import sys
import tempfile
import unittest
from pathlib import Path
from typing import List

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class DummyEmbedder:
    """Deterministic lightweight bag-of-ngrams embedder for completely offline ChromaDB tests."""

    dim = 64

    def encode(self, texts: List[str], normalize_embeddings: bool = True) -> List[List[float]]:
        out: List[List[float]] = []
        for txt in texts:
            vec = [0.0] * self.dim
            s = str(txt or "").lower()
            # Unigrams and character bigrams give stable cosine similarity for overlapping terms/entities
            tokens = [s[i : i + 2] for i in range(max(1, len(s) - 1))]
            for tok in tokens:
                idx = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16) % self.dim
                vec[idx] += 1.0
            if normalize_embeddings:
                norm = math.sqrt(sum(x * x for x in vec)) or 1.0
                vec = [x / norm for x in vec]
            out.append(vec)
        return out


class TestSchemaAlignment(unittest.TestCase):
    def test_db_schema_prompt_brace_safety_and_ssot(self):
        from langchain.prompts import SystemMessagePromptTemplate
        from data_loaders.db_schema import GDB_INFO, RDB_INFO

        # Must format cleanly without KeyError on JSON/Cypher braces
        msg = SystemMessagePromptTemplate.from_template(RDB_INFO + "\n" + GDB_INFO).format()
        self.assertIn("military_platforms", msg.content)
        self.assertIn("180", msg.content)
        self.assertIn("248", msg.content)
        self.assertIn("938", msg.content)
        self.assertIn("68", msg.content)
        self.assertIn("176", msg.content)
        self.assertIn("DEPLOYED_AT", msg.content)
        self.assertIn("THREAT_ZONE", msg.content)
        self.assertIn("LOS_BLOCKED", msg.content)
        self.assertIn("SHALLOW_WATER", msg.content)
        self.assertIn("不包含 `:Equipment`", msg.content)
        self.assertIn("没有** `:Equipment`", msg.content)

    def test_cypher_schema_file_cleaned(self):
        schema_cypher = (PROJECT_ROOT / "MPlanRAG_Decision_Dataset_V2.4/data/schema.cypher").read_text(encoding="utf-8")
        self.assertNotIn("MDQA v3.1", schema_cypher)
        self.assertNotIn("(:Equipment)", schema_cypher)
        self.assertNotIn(":MOUNTS", schema_cypher)
        self.assertIn("CREATE CONSTRAINT IF NOT EXISTS FOR (p:Platform)", schema_cypher)
        self.assertIn("CREATE CONSTRAINT IF NOT EXISTS FOR (loc:Location)", schema_cypher)

    def test_offline_schema_generators_round_trip(self):
        from data_loaders.generate_gdb_info import generate_gdb_info
        from data_loaders.generate_rdb_info import generate_rdb_info

        with tempfile.TemporaryDirectory() as tmp:
            rdb_out = Path(tmp) / "rdb_info.txt"
            gdb_out = Path(tmp) / "gdb_info.txt"
            rdb_text = generate_rdb_info(from_v24=True, output_path=rdb_out)
            gdb_text = generate_gdb_info(from_v24=True, output_path=gdb_out)
            self.assertIn("military_platforms: 180", rdb_text)
            self.assertIn("equipment_catalog: 248", rdb_text)
            self.assertIn("platform_loadout: 938", rdb_text)
            self.assertIn(":Location (68", gdb_text)
            self.assertIn(":Platform (180", gdb_text)
            self.assertIn("DEPLOYED_AT: 176", gdb_text)
            self.assertNotIn("CREATE (:Equipment", gdb_text)


class TestWorkingMemoryAndEvaluator(unittest.TestCase):
    def test_working_memory_subtasks_coverage_and_conflicts(self):
        from techniques.PlanRAG.PlanRAG.memory import WorkingMemory

        q = "请问蓝方 BP01 在 LOC-B3 部署时，是否配备足够射程的防空导弹拦截红方 RP15？依据规则 R3 判定。"
        wm = WorkingMemory(question=q, level="L3", available_tools=["Graph DB", "Relational DB", "rules.lookup"])
        self.assertIn("BP01", wm.question_entities)
        self.assertIn("LOC-B3", wm.question_entities)
        self.assertIn("RP15", wm.question_entities)
        self.assertEqual(wm.question_rules, ["R3"])

        # Step 1: Error querying MOUNTS in Neo4j MUST NOT mark BP01/LOC-B3 as covered!
        thought1 = (
            "Plan:\n"
            "1. 查询 Graph DB 获取 BP01 部署地点及到 RP15 距离\n"
            "2. 查询 Relational DB 获取 BP01 挂载与射程\n"
            "3. 查询 rules.lookup 核对 R3\n"
            "Current step: 1. 查询 Graph DB\n"
            "Thought: 查询 BP01 部署位置"
        )
        step1 = wm.add_step(
            tool="Graph DB",
            action_input="MATCH (p:Platform {id:'BP01'})-[:MOUNTS]->(e:Equipment) RETURN e",
            observation="Tool error: Neo4j.ClientError.Statement: Unknown relationship type MOUNTS",
            thought=thought1,
        )
        self.assertEqual(step1.obs_status, "tool_error")
        self.assertEqual(wm.entity_coverage(), 0.0)
        self.assertTrue(wm.get_current_subtask_status()["needs_retry_or_replan"])

        # Step 2: Replan & succeed in Graph DB for BP01, LOC-B3, RP15
        thought2 = (
            "Plan:\n"
            "1. 查询 Graph DB 获取部署与距离\n"
            "2. 查询 Relational DB 获取 BP01 挂载与装备射程\n"
            "3. 查询 rules.lookup 核对 R3\n"
            "Current step: 1. 查询 Graph DB\n"
            "Thought: 修正 Cypher 只查 DEPLOYED_AT 与距离"
        )
        step2 = wm.add_step(
            tool="Graph DB",
            action_input="MATCH (p1:Platform {id:'RP15'})-[:DEPLOYED_AT]->(l1), (p2:Platform {id:'BP01'})-[:DEPLOYED_AT]->(l2:Location {id:'LOC-B3'}) RETURN l2.id, point.distance(l1.loc, l2.loc)/1000.0 AS dist_km",
            observation="[{'platform_id': 'RP15', 'target': 'BP01', 'location_id': 'LOC-B3', 'dist_km': 185.4}]",
            thought=thought2,
        )
        self.assertEqual(step2.obs_status, "ok_with_data")
        self.assertEqual(wm.entity_coverage(), 1.0)
        self.assertIn("DEPLOYED_AT", wm.observed_relations)

        # Step 3: Multi-row Relational DB output (BM17 vs BM23) MUST NOT raise false conflicts
        thought3 = "Current step: 2. 查询 Relational DB 获取 BP01 挂载\nThought: 查询挂载装备"
        wm.add_step(
            tool="Relational DB",
            action_input="SELECT ec.equip_id, ec.max_range_km FROM platform_loadout pl JOIN equipment_catalog ec ON pl.equip_id=ec.equip_id WHERE pl.platform_id='BP01'",
            observation="[{'platform_id': 'BP01', 'equip_id': 'BM17', 'max_range_km': 200.0}, {'platform_id': 'BP01', 'equip_id': 'BM23', 'max_range_km': 50.0}]",
            thought=thought3,
        )
        self.assertEqual(wm.conflicts, [])
        self.assertEqual(wm.confirmed_facts.get("BM17.max_range_km"), "200.0")
        self.assertEqual(wm.confirmed_facts.get("BM23.max_range_km"), "50.0")
        # Moving to step 2 finalized step 1 as done!
        self.assertEqual(wm.subtasks[0].status, "done")

        # Same-entity contradicting attribute MUST trigger a real conflict
        wm.add_step(
            tool="Relational DB",
            action_input="SELECT equip_id, max_range_km FROM equipment_catalog WHERE equip_id='BM17'",
            observation="[{'equip_id': 'BM17', 'max_range_km': 150.0}]",
            thought="Current step: 2. 复核 BM17",
        )
        self.assertEqual(len(wm.conflicts), 1)
        self.assertIn("BM17.max_range_km", wm.conflicts[0])

    def test_decision_evaluator_4d_replan_and_ready(self):
        from langchain.schema import AgentAction
        from techniques.PlanRAG.PlanRAG.evaluator import DecisionEvaluator
        from techniques.PlanRAG.PlanRAG.memory import WorkingMemory

        q = "依据规则 R3，评估 BP01 在 LOC-B3 对 RP15 的拦截可行性及威胁区规避情况。"
        tools = ["Graph DB", "Relational DB", "rules.lookup", "Self thinking"]
        ev = DecisionEvaluator(use_llm=False, level="L3")
        wm = WorkingMemory(question=q, level="L3", available_tools=tools)

        # Case 1: Agent wrongly queried MOUNTS in Neo4j -> must flag replan_needed with SSoT hint
        steps = [
            (
                AgentAction(
                    tool="Graph DB",
                    tool_input="MATCH (p:Platform {id:'BP01'})-[:MOUNTS]->(e:Equipment) RETURN e",
                    log="Plan:\n1. 查挂载\n2. 查部署\n3. 查规则\nCurrent step: 1. 查挂载\nThought: test",
                ),
                "Tool error: Unknown relationship type MOUNTS",
            )
        ]
        wm.add_step(steps[0][0].tool, steps[0][0].tool_input, steps[0][1], steps[0][0].log)
        res1 = ev.evaluate(q, steps, working_memory=wm, available_tools=tools, level="L3")
        self.assertFalse(res1["ready_to_decide"])
        self.assertTrue(res1["replan_needed"])
        self.assertIn("platform_loadout", res1["replan_suggestion"])
        self.assertGreater(len(res1["missing_info"]), 0)
        scratch = ev.format_evaluation_for_scratchpad(res1)
        self.assertIn("决策评估器反馈", scratch)
        self.assertIn("四维覆盖检查", scratch)

        # Case 2: All 4 dimensions covered -> ready_to_decide=True
        wm2 = WorkingMemory(question=q, level="L3", available_tools=tools)
        full_steps = [
            (
                AgentAction(
                    tool="Graph DB",
                    tool_input="MATCH (p1:Platform {id:'RP15'})-[:DEPLOYED_AT]->(l1), (p2:Platform {id:'BP01'})-[:DEPLOYED_AT]->(l2:Location {id:'LOC-B3'}) OPTIONAL MATCH (l1)-[r:THREAT_ZONE]-(l2) RETURN l2.id, type(r), point.distance(l1.loc,l2.loc)/1000.0 AS dist_km",
                    log="Plan:\n1. 查部署与威胁区\n2. 查挂载射程\n3. 查规则\nCurrent step: 1. 查部署与威胁区\nThought: check graph",
                ),
                "[{'id': 'BP01', 'location_id': 'LOC-B3', 'target': 'RP15', 'dist_km': 160.0, 'type(r)': 'THREAT_ZONE'}]",
            ),
            (
                AgentAction(
                    tool="Relational DB",
                    tool_input="SELECT mp.platform_id, ec.equip_id, ec.max_range_km, pl.quantity FROM military_platforms mp JOIN platform_loadout pl ON mp.platform_id=pl.platform_id JOIN equipment_catalog ec ON pl.equip_id=ec.equip_id WHERE mp.platform_id='BP01'",
                    log="Current step: 2. 查挂载射程\nThought: check sql",
                ),
                "[{'platform_id': 'BP01', 'equip_id': 'BM17', 'max_range_km': 200.0, 'quantity': 24, 'speed_mach': 8.2}]",
            ),
            (
                AgentAction(
                    tool="rules.lookup",
                    tool_input="R3",
                    log="Current step: 3. 查规则\nThought: check R3",
                ),
                "{'rule_id': 'R3', 'desc': '拦截需满足射程>=距离且规避强威胁区'}",
            ),
        ]
        for act, obs in full_steps:
            wm2.add_step(act.tool, act.tool_input, obs, act.log)
        res2 = ev.evaluate(q, full_steps, working_memory=wm2, available_tools=tools, level="L3")
        self.assertTrue(res2["ready_to_decide"], res2)
        self.assertFalse(res2["replan_needed"])
        self.assertGreaterEqual(res2["coverage_score"], 0.75)
        self.assertTrue(res2["dimensions"]["entity"]["covered"])
        self.assertTrue(res2["dimensions"]["attribute"]["covered"])
        self.assertTrue(res2["dimensions"]["relation"]["covered"])
        self.assertTrue(res2["dimensions"]["rule"]["covered"])


class TestPlanRAGEvalLoop(unittest.TestCase):
    def test_level_tool_selection_v24(self):
        from langchain.tools import Tool
        from techniques.PlanRAG.PlanRAG_eval.base import _select_tools_for_level

        all_tools = [
            Tool(name="Graph DB", func=lambda x: x, description="g"),
            Tool(name="Relational DB", func=lambda x: x, description="r"),
            Tool(name="Self thinking", func=lambda x: x, description="s"),
            Tool(name="rules.lookup", func=lambda x: x, description="rules"),
            Tool(name="scenario.observation_lookup", func=lambda x: x, description="obs"),
            Tool(name="scenario.source_status_lookup", func=lambda x: x, description="src"),
        ]
        l2_names = {t.name for t in _select_tools_for_level(all_tools, "L2")}
        self.assertEqual(l2_names, {"Graph DB", "Relational DB"})
        l3_names = {t.name for t in _select_tools_for_level(all_tools, "L3")}
        self.assertIn("rules.lookup", l3_names)
        self.assertIn("scenario.observation_lookup", l3_names)
        self.assertIn("scenario.source_status_lookup", l3_names)
        self.assertNotIn("Graph DB", l3_names)

    def test_end_to_end_eval_blocks_premature_finish_and_avoids_system_finish(self):
        from langchain_community.chat_models.fake import FakeListChatModel
        from langchain.tools import Tool
        from techniques.PlanRAG.PlanRAG.evaluator import DecisionEvaluator
        from techniques.PlanRAG.PlanRAG_eval.base import TaskManagerChainEval

        # Turn 1: Premature Final Answer (0 steps -> MUST be blocked!)
        # Turn 2: Query Relational DB for BP01 (succeeds)
        # Turn 3: Duplicate identical query -> evaluator prompts synthesis (NOT system-text AgentFinish!)
        # Turn 4: Real Final Answer!
        responses = [
            "Thought: 直接猜测答案\nFinal answer: BM99",
            (
                "Plan:\n"
                "1. 使用 Relational DB 查询 BP01 挂载与最大射程\n"
                "Current step: 1. 查询 BP01\n"
                "Thought: 先查 MySQL 获取 BP01 挂载的装备参数\n"
                "Action: Relational DB\n"
                "Action input: SELECT mp.platform_id, ec.equip_id, ec.max_range_km, pl.quantity FROM military_platforms mp JOIN platform_loadout pl ON mp.platform_id=pl.platform_id JOIN equipment_catalog ec ON pl.equip_id=ec.equip_id WHERE mp.platform_id='BP01'"
            ),
            (
                "Current step: 1. 查询 BP01\n"
                "Thought: 再查一次确认\n"
                "Action: Relational DB\n"
                "Action input: SELECT mp.platform_id, ec.equip_id, ec.max_range_km, pl.quantity FROM military_platforms mp JOIN platform_loadout pl ON mp.platform_id=pl.platform_id JOIN equipment_catalog ec ON pl.equip_id=ec.equip_id WHERE mp.platform_id='BP01'"
            ),
            "Thought: 根据评估器反馈与已获事实，BP01 挂载 BM17，最大射程 200.0 km。\nFinal answer: BM17 (max_range_km=200.0)",
        ]
        llm = FakeListChatModel(responses=responses)
        tools = [
            Tool(
                name="Relational DB",
                func=lambda q: "[{'platform_id': 'BP01', 'equip_id': 'BM17', 'max_range_km': 200.0, 'quantity': 24, 'category': '反导拦截弹'}]",
                description="MySQL query tool",
            ),
            Tool(name="Self thinking", func=lambda x: x, description="Think"),
        ]
        chain = TaskManagerChainEval.from_llm_and_tools(
            llm=llm,
            tools=tools,
            level="L1",
            evaluator=DecisionEvaluator(use_llm=False, level="L1"),
            verbose=False,
        )
        ans = chain.run("查询蓝方平台 BP01 挂载的最大射程装备及其射程。")
        self.assertIn("BM17", str(ans))
        self.assertNotIn("请基于已获取的数据直接输出最终答案", str(ans))
        self.assertGreaterEqual(chain.agent._last_evaluation.get("coverage_score", 0.0), 0.75)


class TestEpisodicMemory(unittest.TestCase):
    def test_entity_extraction_and_simple_match(self):
        from memory.episode_types import _extract_entities_from_text, _simple_match

        ents = _extract_entities_from_text("SCN_000010 阵地 LRAD-R04 在 LOC-B8 对抗 TRK-SCN_000010-W01 与 WAVE-02 保护 AREA-03，参考 R12。")
        for target in ("SCN_000010", "LRAD-R04", "LOC-B8", "TRK-SCN_000010-W01", "WAVE-02", "AREA-03", "R12"):
            self.assertIn(target, ents)

        self.assertTrue(_simple_match("protected_zone=AREA-03；location_id=LOC-B8", "在 LOC-B8 关联区域 protected_zone=AREA-03"))
        self.assertTrue(_simple_match("range_fit=0.833333", "range_fit = 0.8333"))
        self.assertFalse(_simple_match("RP10", "目标为 RP1 驱逐舰"))

    def test_store_retrieve_rerank_and_injector(self):
        from memory.episode_injector import inject_episodes_into_prompt
        from memory.episode_store import EpisodeStore
        from memory.episode_types import Episode
        from memory.reasoning_callback import ReasoningCaptureCallback
        from langchain.schema import AgentAction

        # Callback plan_text and entity-scoped facts
        cb = ReasoningCaptureCallback()
        cb.on_agent_action(
            AgentAction(
                tool="Relational DB",
                tool_input="SELECT * FROM equipment_catalog WHERE equip_id IN ('BM17','BM23')",
                log="Plan:\n1. 查 MySQL\nCurrent step: 1\nThought: 查询装备",
            )
        )
        cb.on_tool_end("[{'equip_id': 'BM17', 'max_range_km': 200.0}, {'equip_id': 'BM23', 'max_range_km': 50.0}]")
        self.assertIn("查 MySQL", cb.plan_text)
        facts = cb.extract_key_facts()
        self.assertEqual(facts.get("BM17.max_range_km"), "200.0")
        self.assertEqual(facts.get("BM23.max_range_km"), "50.0")

        with tempfile.TemporaryDirectory() as tmp:
            store = EpisodeStore(persist_dir=tmp, embedder=DummyEmbedder())

            # Store good L3 episode
            ep_good = Episode.from_result(
                question="评估 BP01 在 LOC-B3 是否具备拦截 RP15 的能力（R3）",
                final_answer="DECIDE",
                ground_truth="DECIDE",
                technique="PlanRAG_eval",
                level="L3",
                question_num=1,
                reasoning_steps=cb.steps,
                plan_summary=cb.plan_text,
                extracted_facts=facts,
                coverage_score=0.92,
            )
            self.assertTrue(ep_good.is_correct)
            eid = store.store(ep_good)

            # Re-storing failed run for exact same question MUST NOT overwrite verified good episode
            ep_bad = Episode.from_result(
                question="评估 BP01 在 LOC-B3 是否具备拦截 RP15 的能力（R3）",
                final_answer="WRONG",
                ground_truth="DECIDE",
                technique="PlanRAG_eval",
                level="L3",
                question_num=1,
                coverage_score=0.2,
            )
            self.assertFalse(ep_bad.is_correct)
            self.assertEqual(store.store(ep_bad), eid)
            self.assertEqual(store.count(correct_only=True), 1)

            # Store an L1 episode with same entities to verify level filtering
            ep_l1 = Episode.from_result(
                question="查询 BP01 在 LOC-B3 挂载的装备数量",
                final_answer="24",
                ground_truth="24",
                technique="PlanRAG",
                level="L1",
                question_num=2,
                coverage_score=0.9,
            )
            store.store(ep_l1)

            # Retrieve for L3 should find ep_good when querying a different similar L3 question
            hits = store.retrieve(
                "评估 BP02 在 LOC-B3 是否具备拦截 RP15 的能力（R3）",
                n=3,
                techniques=["PlanRAG_eval", "PlanRAG"],
                level="L3",
                correct_only=True,
                min_similarity=0.1,
            )
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].level, "L3")
            self.assertGreater(hits[0]._similarity, 0.1)

            # Self-exclusion: exact same question must NOT be returned
            self_hits = store.retrieve(
                "评估 BP01 在 LOC-B3 是否具备拦截 RP15 的能力（R3）",
                n=3,
                level="L3",
                correct_only=True,
                min_similarity=0.1,
            )
            self.assertEqual(self_hits, [])

            # Both 1-arg and 2-arg injector signatures work without answer leakage
            hdr = inject_episodes_into_prompt(hits)
            self.assertIn("相似案例 1", hdr)
            full_prompt = inject_episodes_into_prompt("新问题：评估 BP03 拦截能力", hits)
            self.assertIn("当前待解决决策问题", full_prompt)

            st = store.stats()
            self.assertEqual(st["total_episodes"], 2)
            self.assertEqual(st["correct_count"], 2)


if __name__ == "__main__":
    unittest.main()
