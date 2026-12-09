"""Unit tests for Memory-Constrained Control, Grounded Answer Verification, Truncation Recovery, and Token Telemetry."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from agents import (  # noqa: E402
    MockLLMClient,
    MultiAgentOrchestrator,
    OrchestratorConfig,
    ToolSpec,
    chat_json,
)
from memory import (  # noqa: E402
    MemoryManager,
    SubtaskStatus,
)
from tools import (  # noqa: E402
    reset_scenario_context,
    rules_lookup,
    scenario_observation_lookup,
    scenario_source_status_lookup,
    set_scenario_context,
)


# ---------------------------------------------------------------------------
# 1. Early-Stop Memory Gate on Insufficient Independent Evidence (L3_01 pattern)
# ---------------------------------------------------------------------------


def test_memory_gate_early_stops_when_independent_sources_insufficient() -> None:
    dataset_root = PROJECT_ROOT / "MPlanRAG_Decision_Dataset_V3.0" / "dataset"
    downstream_calls = {"gdb": 0, "rdb": 0}

    def gdb_tool(_q: str) -> str:
        downstream_calls["gdb"] += 1
        return json.dumps({"row_count": 0, "rows": []})

    def rdb_tool(_q: str) -> str:
        downstream_calls["rdb"] += 1
        return json.dumps({"row_count": 0, "rows": []})

    def handler(messages: List[Dict[str, str]], _idx: int) -> Any:
        sys_p = messages[0]["content"]
        usr_p = messages[-1]["content"]
        if "Planner" in sys_p:
            return {
                "goal": "Verify track identity and decide disposition",
                "constraints": [],
                "subtasks": [
                    {"subtask_id": "ST-1", "description": "Query scenario observations"},
                    {"subtask_id": "ST-2", "description": "Query rules"},
                    {"subtask_id": "ST-3", "description": "Query Graph DB deployments"},
                    {"subtask_id": "ST-4", "description": "Query Relational DB loadouts"},
                ],
            }
        if "Executor" in sys_p:
            if "Active Subtask:\n- subtask_id: ST-1" in usr_p:
                return {"action_type": "tool_call", "tool_name": "scenario.observation_lookup", "action_input": "track_id=TRK-SCN_000001-W01 as_of_s=3375"}
            if "Active Subtask:\n- subtask_id: ST-2" in usr_p:
                return {"action_type": "tool_call", "tool_name": "rules.lookup", "action_input": ""}
            raise AssertionError("Downstream Graph/Relational DB subtasks should have been skipped by memory gate!")
        if "Evaluator" in sys_p:
            if "Active Subtask ID: ST-1" in usr_p:
                return {"decision": "continue", "summary": "ST-1 done", "subtask_updates": [{"subtask_id": "ST-1", "status": "done"}]}
            return {"decision": "continue", "summary": "ST-2 done", "subtask_updates": [{"subtask_id": "ST-2", "status": "done"}]}
        if "Synthesizer" in sys_p:
            return "跟踪目标 TRK-SCN_000001-W01 仅有一个独立来源（GROUP-B），不满足 OBS_CONSENSUS 双独立来源要求，身份判定为证据不足，暂不能给出拦截决策。"
        raise AssertionError("Unexpected prompt")

    events: List[Dict[str, Any]] = []
    orch = MultiAgentOrchestrator(
        llm_client=MockLLMClient(handler=handler),
        tools=[
            ToolSpec("scenario.observation_lookup", "Obs", scenario_observation_lookup),
            ToolSpec("rules.lookup", "Rules", rules_lookup),
            ToolSpec("Graph DB", "Neo4j", gdb_tool),
            ToolSpec("Relational DB", "SQL", rdb_tool),
        ],
    )

    tok = set_scenario_context("SCN_000001", 3375, "L3", dataset_root=dataset_root, track_id="TRK-SCN_000001-W01")
    try:
        res = orch.run("锁定目标TRK-SCN_000001-W01，于T0+3375秒先验明身份并给出处置。", on_event=events.append)
    finally:
        reset_scenario_context(tok)

    assert res.status == "completed"
    assert res.steps_executed == 2  # Only ST-1 and ST-2 ran; ST-3/ST-4 were halted cleanly!
    assert downstream_calls == {"gdb": 0, "rdb": 0}
    assert res.evaluation["early_stopped_by_gate"] is True
    assert any(
        g["gate_type"] == "insufficient_independent_evidence"
        for g in res.evaluation["active_gates"]
    )
    assert any(
        e.get("type") == "guardrail" and e.get("reason") == "memory_gate_early_stop"
        for e in events
    )
    st3_st4 = {
        st.subtask_id: st.status
        for st in orch.memory.working_memory.task_memory.current_plan
        if st.subtask_id in ("ST-3", "ST-4")
    }
    assert st3_st4 == {"ST-3": SubtaskStatus.SKIPPED, "ST-4": SubtaskStatus.SKIPPED}
    assert res.evaluation["answer_verification"]["passed"] is True
    assert res.summary_metrics["active_gates"] >= 1


# ---------------------------------------------------------------------------
# 2. Gate Does NOT Trigger When >=2 Consistent Independent Groups Exist (L3_02 pattern)
# ---------------------------------------------------------------------------


def test_memory_gate_does_not_trigger_with_two_independent_consistent_sources() -> None:
    dataset_root = PROJECT_ROOT / "MPlanRAG_Decision_Dataset_V3.0" / "dataset"
    gdb_calls = {"n": 0}

    def gdb_tool(_q: str) -> str:
        gdb_calls["n"] += 1
        return json.dumps({"row_count": 1, "rows": [{"platform_id": "RP77", "location_id": "LOC-R26"}]})

    def handler(messages: List[Dict[str, str]], _idx: int) -> Any:
        sys_p = messages[0]["content"]
        usr_p = messages[-1]["content"]
        if "Planner" in sys_p:
            return {
                "goal": "Assess confirmed track and query defense deployment",
                "constraints": ["OBS_CONSENSUS"],
                "subtasks": [
                    {"subtask_id": "ST-1", "description": "Query observations"},
                    {"subtask_id": "ST-2", "description": "Query rules"},
                    {"subtask_id": "ST-3", "description": "Query Graph DB deployment"},
                ],
            }
        if "Executor" in sys_p:
            if "Active Subtask:\n- subtask_id: ST-1" in usr_p:
                return {"action_type": "tool_call", "tool_name": "scenario.observation_lookup", "action_input": "track_id=TRK-SCN_000001-W01 as_of_s=3600"}
            if "Active Subtask:\n- subtask_id: ST-2" in usr_p:
                return {"action_type": "tool_call", "tool_name": "rules.lookup", "action_input": "OBS_CONSENSUS,R19"}
            return {"action_type": "tool_call", "tool_name": "Graph DB", "action_input": "MATCH (p:Platform {id:'RP77'})-[:DEPLOYED_AT]->(l:Location) RETURN p.id AS platform_id, l.id AS location_id"}
        if "Evaluator" in sys_p:
            if "Active Subtask ID: ST-1" in usr_p:
                return {"decision": "continue", "summary": "ST-1 done", "subtask_updates": [{"subtask_id": "ST-1", "status": "done"}]}
            if "Active Subtask ID: ST-2" in usr_p:
                return {"decision": "continue", "summary": "ST-2 done", "subtask_updates": [{"subtask_id": "ST-2", "status": "done"}]}
            if "Active Subtask ID: ST-3" in usr_p:
                return {
                    "decision": "finish",
                    "ready_to_decide": True,
                    "subtask_updates": [{"subtask_id": "ST-3", "status": "done"}],
                    "final_answer": "目标已由两个独立来源确认，调用 RP77 拦截弹。",
                }
            raise AssertionError("Unexpected evaluator subtask")
        raise AssertionError("Unexpected prompt")

    orch = MultiAgentOrchestrator(
        llm_client=MockLLMClient(handler=handler),
        tools=[
            ToolSpec("scenario.observation_lookup", "Obs", scenario_observation_lookup),
            ToolSpec("rules.lookup", "Rules", rules_lookup),
            ToolSpec("Graph DB", "Neo4j", gdb_tool),
        ],
    )
    tok = set_scenario_context("SCN_000001", 3600, "L3", dataset_root=dataset_root, track_id="TRK-SCN_000001-W01")
    try:
        res = orch.run("Assess TRK-SCN_000001-W01 at T0+3600s")
    finally:
        reset_scenario_context(tok)

    assert res.status == "completed"
    assert res.steps_executed == 3
    assert gdb_calls["n"] == 1
    assert res.evaluation["early_stopped_by_gate"] is False
    assert res.evaluation["active_gates"] == []


# ---------------------------------------------------------------------------
# 3. Early-Stop Gate on Required Infrastructure Source Unavailable (D_SOURCE)
# ---------------------------------------------------------------------------


def test_memory_gate_early_stops_on_unavailable_required_source() -> None:
    src_payload = json.dumps(
        {
            "as_of_s": 5000,
            "infrastructure_sources": [
                {"source": "mysql", "status": "不可用", "active_intervals": [{"from_s": 4000, "until_s": 6000}]},
            ],
        },
        ensure_ascii=False,
    )
    rdb_calls = {"n": 0}

    def handler(messages: List[Dict[str, str]], _idx: int) -> Any:
        sys_p = messages[0]["content"]
        usr_p = messages[-1]["content"]
        if "Planner" in sys_p:
            return {
                "goal": "Check source availability",
                "constraints": ["D_SOURCE"],
                "subtasks": [
                    {"subtask_id": "ST-1", "description": "Check source status"},
                    {"subtask_id": "ST-2", "description": "Query Relational DB"},
                ],
            }
        if "Executor" in sys_p:
            if "Active Subtask:\n- subtask_id: ST-1" in usr_p:
                return {"action_type": "tool_call", "tool_name": "scenario.source_status_lookup", "action_input": "source_id=mysql"}
            raise AssertionError("Relational DB should not run when mysql is unavailable!")
        if "Evaluator" in sys_p:
            return {"decision": "continue", "summary": "mysql unavailable"}
        if "Synthesizer" in sys_p:
            return "mysql 数据源在判定时点处于故障窗口（不可用），依 D_SOURCE 规则判定为证据不足，暂不能给出拦截方案。"
        raise AssertionError("Unexpected prompt")

    orch = MultiAgentOrchestrator(
        llm_client=MockLLMClient(handler=handler),
        tools=[
            ToolSpec("scenario.source_status_lookup", "Status", lambda _q: src_payload),
            ToolSpec("Relational DB", "SQL", lambda _q: rdb_calls.__setitem__("n", rdb_calls["n"] + 1) or "{}"),
        ],
    )
    res = orch.run("Check weapon defense")
    assert res.steps_executed == 1
    assert rdb_calls["n"] == 0
    assert res.evaluation["early_stopped_by_gate"] is True
    assert res.evaluation["active_gates"][0]["gate_type"] == "required_source_unavailable"


# ---------------------------------------------------------------------------
# 4. Final-Answer Consistency & Unsupported-Claim Verification Guardrail
# ---------------------------------------------------------------------------


def test_verify_final_answer_blocks_unsupported_source_claims_r16_flip_and_gate_breach() -> None:
    mgr = MemoryManager()
    mgr.initialize(
        "Check answer verification",
        constraints=["OBS_CONSENSUS", "D_SOURCE"],
        initial_plan=[{"subtask_id": "ST-1", "description": "Check"}],
    )
    # Only observation_lookup (1 source GROUP-B) + rules_lookup ingested; NO mysql/neo4j/rules status ingested!
    mgr.ingest_observation(
        "ST-1",
        "scenario.observation_lookup",
        "",
        json.dumps(
            {
                "track_id": "TRK-1",
                "as_of_s": 3375,
                "arrived_reports": [
                    {
                        "observation_id": "OBS-1",
                        "track_id": "TRK-1",
                        "source_id": "S-B",
                        "independence_group": "GROUP-B",
                        "report_quality": "有效",
                        "source_status_at_receipt": "可用",
                        "reported_equipment_id": "BM127",
                    }
                ],
            },
            ensure_ascii=False,
        ),
    )
    mgr.ingest_observation("ST-1", "rules.lookup", "", "- OBS_CONSENSUS：需两个独立来源")
    ev1 = list(mgr.working_memory.evidence_memory.keys())[0]
    mgr.apply_feedback(
        {
            "subtask_id": "ST-1",
            "new_reasonings": [
                {
                    "conclusion": "R16 建议性条款不成立（未触发），不追加建议双发齐射。",
                    "supporting_evidence_ids": [ev1],
                    "related_task_id": "ST-1",
                }
            ],
        }
    )
    gates = mgr.evaluate_memory_gates()
    assert len(gates) == 1

    # Bad answer violating all 4 checks simultaneously:
    bad_answer = (
        "mysql/neo4j/rules 均无故障窗口且可用。"
        "推荐拦截弹=RM79 红方高速红外区域防空弹。"
        "建议双发齐射。"
    )
    bad_claims = [{"claim": "invalid ref", "supporting_evidence_ids": ["ev-9999"]}]
    verif = mgr.verify_final_answer(bad_answer, bad_claims)
    assert verif["passed"] is False
    vtext = "\n".join(verif["violations"])
    assert "ev-9999" in vtext
    assert "unsupported_source_status_claim" in vtext
    assert "gate_violation" in vtext
    assert "reasoning_answer_contradiction" in vtext

    # Properly grounded & gate-compliant answer passes cleanly:
    good_answer = (
        "目标 TRK-1 仅有一份来自 GROUP-B 的有效报告，不满足 OBS_CONSENSUS 双独立来源要求，"
        "身份判定为证据不足，暂不能给出拦截决策，不得推荐拦截弹。"
        "基础设施数据源 mysql/neo4j/rules 尚未核查。"
        "R16 建议双发齐射不成立。"
    )
    ok_verif = mgr.verify_final_answer(
        good_answer, [{"claim": "insufficient sources", "supporting_evidence_ids": [ev1]}]
    )
    assert ok_verif["passed"] is True, ok_verif["violations"]


def test_orchestrator_blocks_unsupported_finish_until_rewritten_consistently() -> None:
    eval_calls = {"n": 0}

    def handler(messages: List[Dict[str, str]], _idx: int) -> Any:
        sys_p = messages[0]["content"]
        if "Planner" in sys_p:
            return {"goal": "Verify RM79", "subtasks": [{"subtask_id": "ST-1", "description": "Query RDB"}]}
        if "Executor" in sys_p:
            return {"action_type": "tool_call", "tool_name": "Relational DB", "action_input": f"SELECT {eval_calls['n']}"}
        if "Evaluator" in sys_p:
            eval_calls["n"] += 1
            if eval_calls["n"] == 1:
                # Claims mysql/neo4j are available without querying source_status_lookup, AND flips R16!
                return {
                    "decision": "finish",
                    "ready_to_decide": True,
                    "new_reasonings": [
                        {
                            "conclusion": "R16 条件不满足，不触发双发齐射。",
                            "supporting_evidence_ids": ["ev-0001"],
                            "related_task_id": "ST-1",
                        }
                    ],
                    "final_answer": "mysql 与 neo4j 均无故障窗口且可用。推荐 RM79，建议双发齐射。",
                }
            assert "MEMORY CONSTRAINT VIOLATION WARNING" in messages[-1]["content"]
            return {
                "decision": "finish",
                "ready_to_decide": True,
                "subtask_updates": [{"subtask_id": "ST-1", "status": "done"}],
                "final_answer": "推荐 RM79；R16 不成立，不追加建议双发齐射。基础设施数据源状态未核查。",
                "final_claims": [{"claim": "RM79 selected", "supporting_evidence_ids": ["ev-0001"]}],
            }
        raise AssertionError("Unexpected prompt")

    events: List[Dict[str, Any]] = []
    orch = MultiAgentOrchestrator(
        llm_client=MockLLMClient(handler=handler),
        tools=[ToolSpec("Relational DB", "SQL", lambda _q: json.dumps({"row_count": 1, "rows": [{"equip_id": "RM79", "max_range_km": 120}]}))],
    )
    res = orch.run("Check RM79", on_event=events.append)

    assert eval_calls["n"] == 2
    assert any(e.get("type") == "guardrail" and e.get("reason") == "finish_blocked" for e in events)
    assert res.evaluation["answer_verification"]["passed"] is True
    assert "不追加建议双发齐射" in res.answer


# ---------------------------------------------------------------------------
# 5. Truncation Recovery (finish_reason="length") & Token Telemetry (P1)
# ---------------------------------------------------------------------------


def test_chat_json_truncation_recovery_and_orchestrator_token_telemetry() -> None:
    # Direct chat_json test with finish_reason="length"
    trunc_client = MockLLMClient(
        responses=[
            (
                '{"decision": "continue", "summary": "very long truncated text...',
                {"finish_reason": "length", "prompt_tokens": 300, "completion_tokens": 2048, "total_tokens": 2348},
            ),
            (
                {"decision": "continue", "summary": "Concise summary."},
                {"finish_reason": "stop", "prompt_tokens": 450, "completion_tokens": 40, "total_tokens": 490},
            ),
        ]
    )
    parsed, _ = chat_json(trunc_client, [{"role": "user", "content": "eval"}], max_retries=1)
    assert parsed["decision"] == "continue"
    assert len(trunc_client.calls) == 2
    assert "truncated" in trunc_client.calls[1]["messages"][-1]["content"].lower()
    assert "80 words" in trunc_client.calls[1]["messages"][-1]["content"]

    # End-to-end Orchestrator token telemetry test across planner/executor/evaluator
    eval_attempt = {"n": 0}

    def handler(messages: List[Dict[str, str]], _idx: int) -> Any:
        sys_p = messages[0]["content"]
        if "Planner" in sys_p:
            return (
                {"goal": "Check BM17", "subtasks": [{"subtask_id": "ST-1", "description": "Query BM17"}]},
                {"finish_reason": "stop", "prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
            )
        if "Executor" in sys_p:
            return (
                {"action_type": "tool_call", "tool_name": "Relational DB", "action_input": "SELECT 1"},
                {"finish_reason": "stop", "prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150},
            )
        if "Evaluator" in sys_p:
            eval_attempt["n"] += 1
            if eval_attempt["n"] == 1:
                return (
                    '{"decision": "finish", "summary": "truncated...',
                    {"finish_reason": "length", "prompt_tokens": 200, "completion_tokens": 2048, "total_tokens": 2248},
                )
            return (
                {
                    "decision": "finish",
                    "ready_to_decide": True,
                    "summary": "Compact",
                    "subtask_updates": [{"subtask_id": "ST-1", "status": "done"}],
                    "final_answer": "BM17 range 150km.",
                },
                {"finish_reason": "stop", "prompt_tokens": 250, "completion_tokens": 45, "total_tokens": 295},
            )
        raise AssertionError("Unexpected prompt")

    orch = MultiAgentOrchestrator(
        llm_client=MockLLMClient(handler=handler),
        tools=[ToolSpec("Relational DB", "SQL", lambda _q: json.dumps({"row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": 150}]}))],
    )
    res = orch.run("Check BM17")

    assert res.status == "completed"
    assert res.answer == "BM17 range 150km."
    usage = res.summary_metrics["llm_usage"]
    assert usage["total_calls"] == 4
    assert usage["length_truncations"] == 1
    assert usage["prompt_tokens"] == 100 + 120 + 200 + 250
    assert usage["completion_tokens"] == 50 + 30 + 2048 + 45
    assert usage["total_tokens"] == 150 + 150 + 2248 + 295
    assert usage["by_role"]["planner"]["calls"] == 1
    assert usage["by_role"]["executor"]["calls"] == 1
    assert usage["by_role"]["evaluator"]["calls"] == 2
    assert usage["by_role"]["evaluator"]["length_truncations"] == 1


# ---------------------------------------------------------------------------
# 6. Multi-source_id Support in scenario_source_status_lookup
# ---------------------------------------------------------------------------


def test_scenario_source_status_lookup_supports_multiple_source_ids() -> None:
    dataset_root = PROJECT_ROOT / "MPlanRAG_Decision_Dataset_V3.0" / "dataset"
    tok = set_scenario_context("SCN_000001", 3375, "L3", dataset_root=dataset_root)
    try:
        multi_comma = json.loads(scenario_source_status_lookup("source_id=S-A,S-B,S-C"))
        assert len(multi_comma["数据源列表"]) == 3
        assert [s["来源编号"] for s in multi_comma["数据源列表"]] == ["S-A", "S-B", "S-C"]

        multi_mixed = json.loads(scenario_source_status_lookup("S-A mysql rules"))
        assert len(multi_mixed["数据源列表"]) == 3

        all_sources = json.loads(scenario_source_status_lookup(""))
        assert len(all_sources["观测来源"]) == 3
        assert len(all_sources["基础设施数据源"]) == 3
    finally:
        reset_scenario_context(tok)


# ---------------------------------------------------------------------------
# 7. Simplified Chinese Language Consistency & Fallback Texts
# ---------------------------------------------------------------------------


def test_all_agent_prompts_enforce_simplified_chinese_and_chinese_fallbacks() -> None:
    from agents.evaluator import (
        EvaluatorAgent,
        _EVALUATOR_SYSTEM_PROMPT,
        _SYNTHESIZER_SYSTEM_PROMPT,
    )
    from agents.executor import ExecutorAgent, _EXECUTOR_SYSTEM_PROMPT
    from agents.planner import PlannerAgent, _PLANNER_SYSTEM_PROMPT
    from memory import SubtaskItem

    required_lines = (
        "All human-readable natural-language content must be written in Simplified Chinese.",
        "Preserve the original wording of retrieved evidence.",
        "Do not translate entity names, identifiers, tool names, database schemas, field names, JSON keys, enum values, SQL or Cypher queries.",
        "This language requirement must not alter the original task semantics, evidence requirements, or execution logic.",
    )
    for prompt_text in (
        _PLANNER_SYSTEM_PROMPT,
        _EXECUTOR_SYSTEM_PROMPT,
        _EVALUATOR_SYSTEM_PROMPT,
        _SYNTHESIZER_SYSTEM_PROMPT,
    ):
        for req in required_lines:
            assert req in prompt_text

    bad_llm = MockLLMClient(responses=["NOT_JSON", "NOT_JSON", "NOT_JSON", "NOT_JSON", "NOT_JSON", "NOT_JSON"])
    planner = PlannerAgent(bad_llm, max_json_retries=0)
    plan_fallback = planner.create_initial_plan("核对目标信息")
    assert "围绕问题检索并核验相关证据" in plan_fallback.subtasks[0]["description"]

    replan_fallback = planner.replan("ctx", replan_reason="补充核查")
    assert "重规划输出解析失败" in replan_fallback.replan_reason

    executor = ExecutorAgent(bad_llm, max_json_retries=0)
    exec_fallback = executor.decide_action(
        SubtaskItem(subtask_id="ST-1", description="测试子任务"), "ctx", "tools"
    )
    assert "执行器输出解析失败" in exec_fallback.reason

    evaluator = EvaluatorAgent(bad_llm, max_json_retries=0)
    eval_fallback = evaluator.evaluate_step("ctx", subtask_id="ST-1")
    assert eval_fallback.summary.startswith("evaluator_parse_fallback")
    assert "评估器输出解析失败" in eval_fallback.summary

    class ErrorLLM:
        def chat(self, *_a: Any, **_kw: Any) -> str:
            raise RuntimeError("timeout")

    synth_fallback = EvaluatorAgent(ErrorLLM()).synthesize_final_answer("ctx")
    assert "未能生成最终答案" in synth_fallback
