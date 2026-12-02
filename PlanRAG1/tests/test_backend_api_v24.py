"""Backend API V2.4 & TaskManagerAgentEval SSE event tests (pure ASGI + route invocation)."""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))


class ASGIClient:
    """Minimal ASGI test client independent of starlette/httpx version mismatch."""

    def __init__(self, app: Any) -> None:
        self.app = app

    def get(self, url: str) -> Dict[str, Any]:
        parts = urlsplit(url)
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": parts.path,
            "raw_path": parts.path.encode("utf-8"),
            "query_string": parts.query.encode("utf-8"),
            "headers": [],
            "client": ("127.0.0.1", 12345),
            "server": ("127.0.0.1", 8001),
        }
        status_code = 500
        body_chunks = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            elif message["type"] == "http.response.body":
                body_chunks.append(message.get("body", b""))

        asyncio.run(self.app(scope, receive, send))
        raw_body = b"".join(body_chunks).decode("utf-8")
        try:
            parsed = json.loads(raw_body)
        except Exception:
            parsed = raw_body
        return {"status_code": status_code, "json": parsed}


class TestBackendApiV24(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from backend.main import app

        cls.client = ASGIClient(app)

    def test_health_and_schema_defaults(self):
        from backend.schemas.qa import AskRequest

        resp = self.client.get("/health")
        self.assertEqual(resp["status_code"], 200)
        self.assertEqual(resp["json"].get("status"), "ok")

        req = AskRequest()
        self.assertEqual(req.technique, "PlanRAG_eval")

    def test_questions_v24_and_no_gold_leakage(self):
        summary = self.client.get("/api/v1/questions/summary")
        self.assertEqual(summary["status_code"], 200)
        sdata = summary["json"]
        self.assertEqual(sdata["dataset_name"], "MPlanRAG_Decision_Dataset_V2.4")
        self.assertEqual(sdata["scenario_count"], 400)
        self.assertEqual(sdata["question_count"], 4000)
        self.assertEqual(sdata["level_ranges"]["L1"]["end"], 400)
        self.assertEqual(sdata["level_ranges"]["L2"]["end"], 800)
        self.assertEqual(sdata["level_ranges"]["L3"]["end"], 1200)
        self.assertEqual(sdata["level_ranges"]["L4"]["end"], 1600)

        for level in ("L1", "L4"):
            q_resp = self.client.get(f"/api/v1/questions/{level}/1")
            self.assertEqual(q_resp["status_code"], 200)
            q_data = q_resp["json"]
            self.assertEqual(q_data["level"], level)
            self.assertEqual(q_data["question_num"], 1)
            self.assertNotIn("answer", q_data)
            self.assertNotIn("answer_detail", q_data)

        by_id = self.client.get("/api/v1/questions/by-id/SCN_000001_L4_01")
        self.assertEqual(by_id["status_code"], 200)
        bdata = by_id["json"]
        self.assertEqual(bdata["question_id"], "SCN_000001_L4_01")
        self.assertEqual(bdata["level"], "L4")
        self.assertNotIn("answer", bdata)

    def test_knowledge_and_scenarios_v24(self):
        ov = self.client.get("/api/v1/knowledge/overview")
        self.assertEqual(ov["status_code"], 200)
        ov_data = ov["json"]
        self.assertEqual(ov_data["qa_count"], 4000)
        self.assertEqual(ov_data["scenario_instances"], 400)

        kb = self.client.get("/api/v1/knowledge/kb")
        self.assertEqual(kb["status_code"], 200)
        kb_data = kb["json"]
        counts = kb_data["counts"]
        self.assertEqual(counts["platforms"], 180)
        self.assertEqual(counts["equipment"], 248)
        self.assertEqual(counts["mounts"], 938)
        self.assertEqual(counts["locations"], 68)
        self.assertEqual(counts["deployments"], 176)
        self.assertEqual(counts["env_edges"], 100)
        self.assertIn("env_edges", kb_data)
        self.assertIn("loadouts", kb_data)

        rules = self.client.get("/api/v1/knowledge/rules")
        self.assertEqual(rules["status_code"], 200)
        rdata = rules["json"]
        self.assertEqual(rdata["rule_set_id"], "DOMINO-Benchmark-v2.4")
        self.assertIn("l4_rules", rdata)
        self.assertIn("observation_rules", rdata)

        sc = self.client.get("/api/v1/knowledge/scenarios/SCN_000001")
        self.assertEqual(sc["status_code"], 200)
        self.assertEqual(sc["json"]["scenario_id"], "SCN_000001")

        ver = self.client.get("/api/v1/scenarios/version")
        self.assertEqual(ver["status_code"], 200)
        self.assertEqual(ver["json"]["knowledge_base_summary"]["env_edges"], 100)

        fams = self.client.get("/api/v1/scenarios/families")
        self.assertEqual(fams["status_code"], 200)
        self.assertGreater(len(fams["json"]), 0)

    def test_memory_settings_and_experiments_routes(self):
        m_stats = self.client.get("/api/v1/memory/stats")
        self.assertEqual(m_stats["status_code"], 200)
        self.assertIn("total_episodes", m_stats["json"])

        m_eps = self.client.get("/api/v1/memory/episodes?limit=5")
        self.assertEqual(m_eps["status_code"], 200)
        self.assertIn("episodes", m_eps["json"])

        cfg = self.client.get("/api/v1/settings/config")
        self.assertEqual(cfg["status_code"], 200)
        self.assertEqual(cfg["json"]["dataset"]["name"], "MPlanRAG_Decision_Dataset_V2.4")
        self.assertEqual(cfg["json"]["dataset"]["questions"], 4000)

        exp = self.client.get("/api/v1/experiments/mplanrag")
        self.assertEqual(exp["status_code"], 200)
        self.assertIn("available_techniques", exp["json"])

    def test_app_runner_v24_resolve_question(self):
        from app_runner import resolve_dataset_path, resolve_question

        path = resolve_dataset_path("L4")
        self.assertIn("MPlanRAG_Decision_Dataset_V2.4", path)
        q, rules_txt, gold, rec = resolve_question("L4", 1, None, path)
        self.assertTrue(len(q) > 10)
        self.assertTrue(len(rules_txt) > 20)
        self.assertTrue(len(gold) > 0)
        self.assertEqual(rec["question_id"], "SCN_000001_L4_01")

        q2, _, _, rec2 = resolve_question("L1", 1, None, resolve_dataset_path("L1"), question_id="SCN_000001_L4_01")
        self.assertEqual(q2, q)
        self.assertEqual(rec2["question_id"], "SCN_000001_L4_01")

    def test_agent_emits_evaluation_events_via_on_event(self):
        from langchain_community.chat_models.fake import FakeListChatModel
        from langchain.tools import Tool
        from techniques.PlanRAG.PlanRAG.evaluator import DecisionEvaluator
        from techniques.PlanRAG.PlanRAG_eval.base import TaskManagerChainEval

        responses = [
            (
                "Plan:\n"
                "1. 使用 Relational DB 查询 BP01\n"
                "Current step: 1. 查询 BP01\n"
                "Thought: 查询 BP01 挂载\n"
                "Action: Relational DB\n"
                "Action input: SELECT platform_id, equip_id, max_range_km FROM equipment_catalog WHERE equip_id='BM17'"
            ),
            "Thought: 数据充分\nFinal answer: BM17 (max_range_km=200.0)",
        ]
        llm = FakeListChatModel(responses=responses)
        tools = [
            Tool(
                name="Relational DB",
                func=lambda q: "[{'platform_id': 'BP01', 'equip_id': 'BM17', 'max_range_km': 200.0, 'quantity': 24}]",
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
        emitted = []
        chain.agent._on_event = emitted.append
        ans = chain.run("查询 BP01 挂载的 BM17 最大射程。")
        self.assertIn("BM17", str(ans))
        eval_events = [e for e in emitted if e.get("type") == "evaluation"]
        self.assertGreaterEqual(len(eval_events), 1)
        self.assertIn("coverage_score", eval_events[0]["evaluation"])
        self.assertIn("dimensions", eval_events[0]["evaluation"])


if __name__ == "__main__":
    unittest.main()
