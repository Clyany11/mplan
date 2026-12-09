"""Offline end-to-end pytest suite for src/agents multi-agent Orchestrator."""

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
    LangChainLLMAdapter,
    MockLLMClient,
    MultiAgentOrchestrator,
    MultiAgentTaskManager,
    OrchestratorConfig,
    ToolSpec,
    chat_json,
    extract_json_object,
)
from memory import EvidenceStatus, GapType, ReasoningStatus, SubtaskStatus  # noqa: E402


# ---------------------------------------------------------------------------
# 1. Happy Path Multi-Step Plan -> Execute -> Evaluate -> Finish + Snapshot
# ---------------------------------------------------------------------------


def test_happy_path_multi_step_and_snapshot_export(tmp_path: Path) -> None:
    def rdb_tool(query: str) -> str:
        return json.dumps(
            {
                "query": query,
                "row_count": 1,
                "rows": [
                    {
                        "platform_id": "BP01",
                        "equip_id": "BM17",
                        "max_range_km": 150.0,
                        "quantity": 16,
                    }
                ],
            }
        )

    def gdb_tool(query: str) -> str:
        return json.dumps(
            {
                "query": query,
                "row_count": 1,
                "rows": [{"src_loc": "LOC-R2", "dst_loc": "LOC-B3", "dist_km": 110.0}],
            }
        )

    def handler(messages: List[Dict[str, str]], call_idx: int) -> Any:
        sys_p = messages[0]["content"]
        usr_p = messages[-1]["content"]
        if "Planner" in sys_p:
            return {
                "goal": "Check BP01 range vs distance",
                "constraints": ["R4"],
                "subtasks": [
                    {"subtask_id": "ST-1", "description": "Query BP01 loadout", "dependencies": [], "target_entities": ["BP01"]},
                    {"subtask_id": "ST-2", "description": "Query distance to RP15", "dependencies": ["ST-1"], "target_entities": ["LOC-R2", "LOC-B3"]},
                ],
            }
        if "Executor" in sys_p:
            if "Active Subtask:\n- subtask_id: ST-1" in usr_p:
                return {"thought": "Query MySQL", "action_type": "tool_call", "tool_name": "Relational DB", "action_input": "SELECT * FROM platform_loadout WHERE platform_id='BP01'"}
            return {"thought": "Query Neo4j", "action_type": "tool_call", "tool_name": "Graph DB", "action_input": "MATCH (l1)-[]-(l2) RETURN dist_km"}
        if "Evaluator" in sys_p:
            if "Active Subtask ID: ST-1" in usr_p:
                return {
                    "decision": "continue",
                    "ready_to_decide": False,
                    "summary": "BP01 mounts BM17 (150 km)",
                    "new_reasonings": [{"conclusion": "BP01 mounts BM17 with 150km range", "supporting_evidence_ids": ["ev-0001", "ev-0003"], "related_task_id": "ST-1"}],
                    "subtask_updates": [{"subtask_id": "ST-1", "status": "done", "notes": "Loadout verified"}],
                }
            return {
                "decision": "finish",
                "ready_to_decide": True,
                "summary": "110 km <= 150 km, BP01 can intercept",
                "new_reasonings": [{"conclusion": "Distance 110km is within 150km range", "supporting_evidence_ids": ["ev-0003", "ev-0004"], "related_task_id": "ST-2"}],
                "subtask_updates": [{"subtask_id": "ST-2", "status": "done"}],
                "final_answer": "Yes, BP01 (BM17, 150km) can intercept at 110km.",
            }
        raise AssertionError(f"Unexpected prompt: {sys_p}")

    snap_file = tmp_path / "snaps" / "happy.json"
    orch = MultiAgentOrchestrator(
        llm_client=MockLLMClient(handler=handler),
        tools=[
            ToolSpec("Relational DB", "MySQL query", rdb_tool),
            ToolSpec("Graph DB", "Neo4j query", gdb_tool),
        ],
        config=OrchestratorConfig(snapshot_path=str(snap_file)),
    )
    events: List[Dict[str, Any]] = []
    res = orch.run("Can BP01 intercept RP15?", on_event=events.append)

    assert res.status == "completed"
    assert res.steps_executed == 2
    assert res.replan_count == 0
    assert "150km" in res.answer
    assert res.evaluation["ready_to_decide"] is True
    assert res.evaluation["coverage_score"] == 1.0
    assert snap_file.is_file()
    assert len(orch.memory.execution_log.observations) == 2
    assert len(orch.memory.execution_log.context_traces) == 4  # 2 exec + 2 eval
    assert {e["type"] for e in events} >= {"plan", "tool", "evaluation"}


# ---------------------------------------------------------------------------
# 2. Tool Failure Retry + Replan Preserving Done Subtasks
# ---------------------------------------------------------------------------


def test_tool_failure_triggers_replan_and_preserves_done_subtasks() -> None:
    calls = {"rdb": 0, "replan": 0}

    def flaky_rdb(query: str) -> str:
        calls["rdb"] += 1
        if calls["rdb"] == 1:
            return json.dumps({"row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": 150.0}]})
        raise RuntimeError("Transient MySQL failure")

    def gdb_tool(query: str) -> str:
        return json.dumps({"row_count": 1, "rows": [{"src_loc": "LOC-R1", "dst_loc": "LOC-B1", "dist_km": 85.0}]})

    def handler(messages: List[Dict[str, str]], _idx: int) -> Any:
        sys_p = messages[0]["content"]
        usr_p = messages[-1]["content"]
        if "Planner" in sys_p:
            if "Replan Trigger" not in usr_p:
                return {
                    "goal": "Check specs and location",
                    "subtasks": [
                        {"subtask_id": "ST-1", "description": "Get BM17 specs", "dependencies": []},
                        {"subtask_id": "ST-2", "description": "Get extra SQL specs", "dependencies": ["ST-1"]},
                    ],
                }
            calls["replan"] += 1
            return {
                "goal": "Fallback to Graph DB",
                "subtasks": [
                    {"subtask_id": "ST-1", "description": "Attempted reset", "dependencies": []},
                    {"subtask_id": "ST-3", "description": "Query Graph DB instead", "dependencies": ["ST-1"]},
                ],
                "replan_reason": "Switch failed SQL subtask to Graph DB",
            }
        if "Executor" in sys_p:
            if "Active Subtask:\n- subtask_id: ST-1" in usr_p:
                return {"action_type": "tool_call", "tool_name": "Relational DB", "action_input": "SELECT 1"}
            if "Active Subtask:\n- subtask_id: ST-2" in usr_p:
                return {"action_type": "tool_call", "tool_name": "Relational DB", "action_input": "SELECT bad"}
            return {"action_type": "tool_call", "tool_name": "Graph DB", "action_input": "MATCH (n) RETURN dist"}
        if "Evaluator" in sys_p:
            if "Active Subtask ID: ST-1" in usr_p:
                return {
                    "decision": "continue",
                    "subtask_updates": [{"subtask_id": "ST-1", "status": "done", "notes": "BM17 ok"}],
                }
            if "Active Subtask ID: ST-2" in usr_p:
                return {
                    "decision": "replan",
                    "replan_reason": "Relational DB failed on ST-2",
                    "subtask_updates": [{"subtask_id": "ST-2", "status": "failed"}],
                }
            return {
                "decision": "finish",
                "ready_to_decide": True,
                "subtask_updates": [{"subtask_id": "ST-3", "status": "done"}],
                "final_answer": "Completed after replan via Graph DB (85km).",
            }
        raise AssertionError("Unexpected prompt")

    orch = MultiAgentOrchestrator(
        llm_client=MockLLMClient(handler=handler),
        tools=[ToolSpec("Relational DB", "SQL", flaky_rdb), ToolSpec("Graph DB", "Neo4j", gdb_tool)],
    )
    res = orch.run("Check BM17 and distance")

    assert res.status == "completed"
    assert res.replan_count == 1
    assert calls["replan"] == 1
    wm = orch.memory.working_memory
    assert wm.task_memory.plan_version == 2
    assert len(orch.memory.execution_log.plan_history) == 2
    st1 = next(st for st in wm.task_memory.current_plan if st.subtask_id == "ST-1")
    assert st1.status == SubtaskStatus.DONE
    assert st1.notes == "BM17 ok"
    assert len(orch.memory.execution_log.exceptions) == 1


# ---------------------------------------------------------------------------
# 3. Conflict Detection + Cascade + Finish Guardrail Blocking Premature End
# ---------------------------------------------------------------------------


def test_conflict_cascade_blocks_premature_finish_until_resolved() -> None:
    step_counter = {"eval_st2": 0}

    def rdb_tool(query: str) -> str:
        if "source=backup" in query:
            return json.dumps({"row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": 100.0}]})
        return json.dumps({"row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": 150.0}]})

    def handler(messages: List[Dict[str, str]], _idx: int) -> Any:
        sys_p = messages[0]["content"]
        usr_p = messages[-1]["content"]
        if "Planner" in sys_p:
            if "Replan Trigger" not in usr_p:
                return {
                    "goal": "Verify BM17 range",
                    "subtasks": [
                        {"subtask_id": "ST-1", "description": "Primary query", "dependencies": []},
                        {"subtask_id": "ST-2", "description": "Backup check", "dependencies": ["ST-1"]},
                    ],
                }
            return {
                "goal": "Resolve conflict on BM17 range",
                "subtasks": [
                    {"subtask_id": "ST-3", "description": "Invalidate backup evidence and reverify", "dependencies": ["ST-1"]},
                ],
                "replan_reason": "Resolve conflict",
            }
        if "Executor" in sys_p:
            if "Active Subtask:\n- subtask_id: ST-1" in usr_p:
                return {"action_type": "tool_call", "tool_name": "Relational DB", "action_input": "SELECT primary"}
            if "Active Subtask:\n- subtask_id: ST-2" in usr_p:
                return {"action_type": "tool_call", "tool_name": "Relational DB", "action_input": "SELECT source=backup"}
            return {"action_type": "subtask_done", "reason": "Ready for conflict resolution"}
        if "Evaluator" in sys_p:
            if "Active Subtask ID: ST-1" in usr_p:
                return {
                    "decision": "continue",
                    "new_reasonings": [{"conclusion": "BM17 range is 150km", "supporting_evidence_ids": ["ev-0001"], "related_task_id": "ST-1"}],
                    "subtask_updates": [{"subtask_id": "ST-1", "status": "done"}],
                }
            if "Active Subtask ID: ST-2" in usr_p:
                step_counter["eval_st2"] += 1
                # Attempt premature finish despite conflict + cascaded needs_reverify!
                return {
                    "decision": "finish",
                    "ready_to_decide": True,
                    "subtask_updates": [{"subtask_id": "ST-2", "status": "done"}],
                    "final_answer": "Premature answer ignoring conflict",
                }
            # ST-3 resolves conflict gap and invalidates conflicting backup evidence
            return {
                "decision": "finish",
                "ready_to_decide": True,
                "invalidated_evidence": ["ev-0002"],
                "resolved_gap_ids": ["gap-0001"],
                "new_reasonings": [{"conclusion": "Conflict resolved", "supporting_evidence_ids": [], "related_task_id": "ST-3"}],
                "subtask_updates": [{"subtask_id": "ST-3", "status": "done"}],
                "final_answer": "Resolved conflict; ev-0002 invalidated.",
            }
        if "Synthesizer" in sys_p:
            return "Synthesized conflict resolution report."
        raise AssertionError("Unexpected prompt")

    events: List[Dict[str, Any]] = []
    orch = MultiAgentOrchestrator(
        llm_client=MockLLMClient(handler=handler),
        tools=[ToolSpec("Relational DB", "SQL", rdb_tool)],
        config=OrchestratorConfig(max_finish_blocks=2),
    )
    res = orch.run("Check BM17 range", on_event=events.append)

    assert any(e.get("type") == "guardrail" and e.get("reason") == "finish_blocked" for e in events)
    assert res.replan_count == 1
    assert res.steps_executed == 3
    # Note: rs-0001 cascaded to needs_reverify on conflict, and ST-3's empty reasoning was rejected ->
    # finish guardrail also noticed rs-0001 still needs_reverify so ST-3 hit max_finish_blocks=2 or resolved.
    assert orch.memory.working_memory.evidence_memory["ev-0002"].status == EvidenceStatus.INVALID
    assert orch.memory.working_memory.reasoning_memory["rs-0001"].status == ReasoningStatus.NEEDS_REVERIFY


# ---------------------------------------------------------------------------
# 4. Anti-Hallucination Interception + Finish Guardrail
# ---------------------------------------------------------------------------


def test_apply_feedback_rejects_hallucinated_reasoning_and_blocks_finish() -> None:
    def rdb_tool(_q: str) -> str:
        return json.dumps({"row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": 150.0}]})

    eval_turn = {"n": 0}

    def handler(messages: List[Dict[str, str]], _idx: int) -> Any:
        sys_p = messages[0]["content"]
        if "Planner" in sys_p:
            return {"goal": "Verify BM17", "subtasks": [{"subtask_id": "ST-1", "description": "Query BM17"}]}
        if "Executor" in sys_p:
            return {"action_type": "tool_call", "tool_name": "Relational DB", "action_input": f"SELECT {eval_turn['n']}"}
        if "Evaluator" in sys_p:
            eval_turn["n"] += 1
            if eval_turn["n"] == 1:
                # Hallucinated non-existent evidence_id + premature finish
                return {
                    "decision": "finish",
                    "new_reasonings": [{"conclusion": "Hallucinated", "supporting_evidence_ids": ["ev-9999"]}],
                    "final_answer": "Should be blocked",
                }
            return {
                "decision": "finish",
                "ready_to_decide": True,
                "new_reasonings": [{"conclusion": "Grounded BM17 range 150km", "supporting_evidence_ids": ["ev-0001"]}],
                "subtask_updates": [{"subtask_id": "ST-1", "status": "done"}],
                "final_answer": "Grounded answer: 150km.",
            }
        raise AssertionError("Unexpected prompt")

    events: List[Dict[str, Any]] = []
    orch = MultiAgentOrchestrator(
        llm_client=MockLLMClient(handler=handler),
        tools=[ToolSpec("Relational DB", "SQL", rdb_tool)],
    )
    res = orch.run("What is BM17 max_range_km?", on_event=events.append)

    assert res.steps_executed == 2
    assert res.answer == "Grounded answer: 150km."
    assert any(
        e.get("type") == "guardrail" and e.get("reason") == "finish_blocked"
        for e in events
    )
    assert len(orch.memory.working_memory.reasoning_memory) == 1


# ---------------------------------------------------------------------------
# 5. Duplicate Query Interception
# ---------------------------------------------------------------------------


def test_duplicate_query_interception_reprompts_executor() -> None:
    queries_executed: List[str] = []

    def rdb_tool(q: str) -> str:
        queries_executed.append(q)
        return json.dumps({"row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": 150.0}]})

    exec_calls = {"n": 0}

    def handler(messages: List[Dict[str, str]], _idx: int) -> Any:
        sys_p = messages[0]["content"]
        usr_p = messages[-1]["content"]
        if "Planner" in sys_p:
            return {
                "goal": "Two step check",
                "subtasks": [
                    {"subtask_id": "ST-1", "description": "Step 1"},
                    {"subtask_id": "ST-2", "description": "Step 2"},
                ],
            }
        if "Executor" in sys_p:
            exec_calls["n"] += 1
            if exec_calls["n"] == 2 and "WARNING:" not in usr_p:
                # Duplicate of Step 1!
                return {"action_type": "tool_call", "tool_name": "Relational DB", "action_input": "SELECT * FROM eq"}
            if "WARNING:" in usr_p:
                return {"action_type": "tool_call", "tool_name": "Relational DB", "action_input": "SELECT speed FROM eq"}
            return {"action_type": "tool_call", "tool_name": "Relational DB", "action_input": "SELECT * FROM eq"}
        if "Evaluator" in sys_p:
            if "Active Subtask ID: ST-1" in usr_p:
                return {"decision": "continue", "subtask_updates": [{"subtask_id": "ST-1", "status": "done"}]}
            return {"decision": "finish", "ready_to_decide": True, "subtask_updates": [{"subtask_id": "ST-2", "status": "done"}], "final_answer": "Done without duplicate."}
        raise AssertionError("Unexpected prompt")

    events: List[Dict[str, Any]] = []
    orch = MultiAgentOrchestrator(
        llm_client=MockLLMClient(handler=handler),
        tools=[ToolSpec("Relational DB", "SQL", rdb_tool)],
    )
    res = orch.run("Check BM17", on_event=events.append)

    assert res.status == "completed"
    assert queries_executed == ["SELECT * FROM eq", "SELECT speed FROM eq"]
    assert any(e.get("type") == "guardrail" and e.get("reason") == "duplicate_query_blocked" for e in events)


# ---------------------------------------------------------------------------
# 6. Real V3.0 Scenario Tools End-to-End & max_steps Fallback Synthesis
# ---------------------------------------------------------------------------


def test_real_v3_tools_and_max_steps_fallback_synthesis() -> None:
    from tools import (
        reset_scenario_context,
        rules_lookup,
        scenario_observation_lookup,
        set_scenario_context,
    )

    dataset_root = PROJECT_ROOT / "MPlanRAG_Decision_Dataset_V3.0" / "dataset"

    def handler(messages: List[Dict[str, str]], _idx: int) -> Any:
        sys_p = messages[0]["content"]
        usr_p = messages[-1]["content"]
        if "Planner" in sys_p:
            return {
                "goal": "Verify SCN_000005 track and rules",
                "subtasks": [
                    {"subtask_id": "ST-1", "description": "Lookup observations"},
                    {"subtask_id": "ST-2", "description": "Lookup rules"},
                ],
            }
        if "Executor" in sys_p:
            if "ST-1" in usr_p:
                return {"action_type": "tool_call", "tool_name": "scenario.observation_lookup", "action_input": ""}
            return {"action_type": "tool_call", "tool_name": "rules.lookup", "action_input": "D_SOURCE,R3"}
        if "Evaluator" in sys_p:
            return {"decision": "continue", "summary": "Collected observation"}
        if "Synthesizer" in sys_p:
            return "Synthesized at max_steps=1 with real SCN_000005 observations."
        raise AssertionError("Unexpected prompt")

    orch = MultiAgentOrchestrator(
        llm_client=MockLLMClient(handler=handler),
        tools=[
            ToolSpec("scenario.observation_lookup", "Obs lookup", scenario_observation_lookup),
            ToolSpec("rules.lookup", "Rules lookup", rules_lookup),
        ],
        config=OrchestratorConfig(max_steps=1),
    )

    tok = set_scenario_context("SCN_000005", 4000, "L3", dataset_root=dataset_root, track_id="TRK-SCN_000005-W01")
    try:
        res = orch.run("Check TRK-SCN_000005-W01")
    finally:
        reset_scenario_context(tok)

    assert res.status == "max_steps"
    assert res.steps_executed == 1
    assert "SCN_000005" in res.answer
    assert res.summary_metrics["valid_evidences"] > 0


# ---------------------------------------------------------------------------
# 7. MultiAgentTaskManager, app_runner Registration & JSON Repair Helpers
# ---------------------------------------------------------------------------


def test_runner_adapter_app_runner_registration_and_json_repair(monkeypatch: pytest.MonkeyPatch) -> None:
    import types

    # Verify JSON repair & code-fence extraction
    parsed = extract_json_object("Here is JSON:\n```json\n{\"a\": 1, \"b\": \"text } brace\"}\n```")
    assert parsed == {"a": 1, "b": "text } brace"}

    repair_mock = MockLLMClient(responses=["NOT JSON AT ALL", '{"fixed": true}'])
    repaired, _ = chat_json(repair_mock, [{"role": "user", "content": "hi"}], max_retries=1)
    assert repaired == {"fixed": True}
    assert len(repair_mock.calls) == 2

    # Verify LangChainLLMAdapter duck-typing with .invoke()
    class FakeLC:
        def invoke(self, msgs):
            class Msg:
                content = '{"ok": 1}'
            return Msg()

    assert LangChainLLMAdapter(FakeLC()).chat([{"role": "user", "content": "hi"}]) == '{"ok": 1}'

    # Stub langchain if not installed in this Python env so app_runner imports cleanly
    if "langchain" not in sys.modules:
        lc_mod = types.ModuleType("langchain")
        lc_utils = types.ModuleType("langchain.utils")
        lc_input = types.ModuleType("langchain.utils.input")
        lc_input.print_text = lambda *a, **kw: None
        monkeypatch.setitem(sys.modules, "langchain", lc_mod)
        monkeypatch.setitem(sys.modules, "langchain.utils", lc_utils)
        monkeypatch.setitem(sys.modules, "langchain.utils.input", lc_input)

    # Verify app_runner.build_task_manager registers PlanRAG_multi_memory
    from app_runner import build_task_manager

    tm_cls = build_task_manager("PlanRAG_multi_memory")
    assert tm_cls is MultiAgentTaskManager

    mock_client = MockLLMClient(
        responses=[
            {"goal": "Answer Q", "subtasks": [{"subtask_id": "ST-1", "description": "Query RDB"}]},
            {"action_type": "tool_call", "tool_name": "Relational DB", "action_input": "SELECT 1"},
            {"decision": "finish", "ready_to_decide": True, "subtask_updates": [{"subtask_id": "ST-1", "status": "done"}], "final_answer": "Final from MultiAgentTaskManager"},
        ]
    )
    tm = tm_cls.from_llm_and_tools(
        mock_client,
        [
            ToolSpec("Relational DB", "SQL", lambda _q: json.dumps({"row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": 150}]})),
            ToolSpec("Graph DB", "Neo4j", lambda _q: "{}"),
        ],
        level="L1",
    )
    events: List[Dict[str, Any]] = []
    tm._on_event = events.append
    ans = tm.run("本题业务规则如下，请先严格依据这些规则决策：\nR3\n\nquestion: Check BM17")

    assert ans == "Final from MultiAgentTaskManager"
    assert tm.last_evaluation["ready_to_decide"] is True
    assert tm.memory_manager.working_memory.task_memory.constraints == ["R3"]
    # L1 tool filter keeps only Relational DB
    assert tm.orchestrator.tool_executor.available_tool_names() == ["Relational DB"]
    assert len(events) >= 3


def test_runner_adapter_emits_frontend_compatible_sse_events() -> None:
    def handler(messages: List[Dict[str, str]], _idx: int) -> Any:
        sys_p = messages[0]["content"]
        usr_p = messages[-1]["content"]
        if "Planner" in sys_p:
            if "Replan Trigger" not in usr_p:
                return {
                    "goal": "Check BM17",
                    "subtasks": [{"subtask_id": "ST-1", "description": "Query RDB"}],
                }
            return {
                "goal": "Check BM17 revised",
                "subtasks": [{"subtask_id": "ST-2", "description": "Retry query"}],
                "replan_reason": "Switch query",
            }
        if "Executor" in sys_p:
            if "Active Subtask:\n- subtask_id: ST-1" in usr_p:
                return {"thought": "Query SQL first", "action_type": "tool_call", "tool_name": "Relational DB", "action_input": "SELECT 1"}
            return {"thought": "Retry SQL", "action_type": "tool_call", "tool_name": "Relational DB", "action_input": "SELECT 2"}
        if "Evaluator" in sys_p:
            if "Active Subtask ID: ST-1" in usr_p:
                return {"decision": "replan", "summary": "Need retry", "replan_reason": "Switch query"}
            return {"decision": "finish", "ready_to_decide": True, "summary": "Done", "subtask_updates": [{"subtask_id": "ST-2", "status": "done"}], "final_answer": "OK"}
        raise AssertionError("Unexpected prompt")

    tm = MultiAgentTaskManager.from_llm_and_tools(
        MockLLMClient(handler=handler),
        [ToolSpec("Relational DB", "SQL", lambda _q: json.dumps({"row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": 150}]}))],
        level="L1",
    )
    events: List[Dict[str, Any]] = []
    tm._on_event = events.append
    ans = tm.run("question: Check BM17")

    assert ans == "OK"
    by_type = {}
    for ev in events:
        by_type.setdefault(ev["type"], []).append(ev)

    assert "plan" in by_type and isinstance(by_type["plan"][0]["plan"], str)
    assert "ST-1: Query RDB" in by_type["plan"][0]["plan"]
    assert "replan" in by_type and by_type["replan"][0]["reason"] == "Switch query"
    assert isinstance(by_type["replan"][0]["new_plan"], str)
    assert "action" in by_type
    act0 = by_type["action"][0]
    assert act0["step"] == 1
    assert act0["tool"] == "Relational DB"
    assert act0["tool_input"] == "SELECT 1"
    assert act0["thought"] == "Query SQL first"
    assert "Step 1:" in act0["current_step"]
    assert "observation" in by_type and "status=success" in by_type["observation"][0]["summary"]
    assert "evaluation" in by_type and by_type["evaluation"][-1]["ready_to_decide"] is True


# ---------------------------------------------------------------------------
# 8. Regression Tests: Full Schema Preservation, Brace Unescaping,
#    subtask_done Events, Plan Step Numbering, and Early-Finish Closure
# ---------------------------------------------------------------------------


def test_tool_executor_preserves_full_schema_and_unescapes_braces() -> None:
    from agents import ToolExecutor
    from data_loaders.db_schema import GDB_INFO, RDB_INFO

    te = ToolExecutor(
        [
            ToolSpec("Relational DB", RDB_INFO, lambda _q: "{}"),
            ToolSpec("Graph DB", GDB_INFO, lambda _q: "{}"),
        ]
    )
    prompt_text = te.format_tools_for_prompt()

    assert "equipment_catalog" in prompt_text
    assert "platform_loadout" in prompt_text
    assert "SHALLOW_WATER" in prompt_text
    assert "{{" not in prompt_text
    assert "}}" not in prompt_text
    assert "{id: 'LOC-R2'}" in prompt_text

    truncated = te.format_tools_for_prompt(max_desc_chars=120)
    assert "..." in truncated
    assert "equipment_catalog" not in truncated


def test_subtask_done_event_plan_step_numbering_and_early_finish_closure() -> None:
    rdb_calls = {"n": 0}

    def rdb_tool(_q: str) -> str:
        rdb_calls["n"] += 1
        if rdb_calls["n"] == 1:
            return json.dumps(
                {
                    "row_count": 2,
                    "rows": [{"TABLE_NAME": "equipment_catalog"}, {"TABLE_NAME": "platform_loadout"}],
                }
            )
        return json.dumps(
            {
                "row_count": 2,
                "rows": [
                    {"equip_id": "BM129", "max_range_km": 195.0, "speed_mach": 3.7},
                    {"equip_id": "RM110", "max_range_km": 95.0, "speed_mach": 6.8},
                ],
            }
        )

    def handler(messages: List[Dict[str, str]], _idx: int) -> Any:
        sys_p = messages[0]["content"]
        usr_p = messages[-1]["content"]
        if "Planner" in sys_p:
            if "Replan Trigger" not in usr_p:
                return {
                    "goal": "Compare missiles",
                    "subtasks": [
                        {"subtask_id": "ST-1", "description": "Query missile specs", "dependencies": []},
                        {"subtask_id": "ST-2", "description": "Filter >= 40km", "dependencies": ["ST-1"]},
                        {"subtask_id": "ST-3", "description": "Pick fastest", "dependencies": ["ST-2"]},
                    ],
                }
            return {
                "goal": "Compare missiles",
                "subtasks": [
                    {"subtask_id": "ST-1", "description": "Query equipment_catalog directly", "dependencies": []},
                    {"subtask_id": "ST-2", "description": "Filter >= 40km", "dependencies": ["ST-1"]},
                    {"subtask_id": "ST-3", "description": "Pick fastest", "dependencies": ["ST-2"]},
                ],
                "replan_reason": "Retry ST-1 directly on equipment_catalog",
            }
        if "Executor" in sys_p:
            if "Active Subtask:\n- subtask_id: ST-1" in usr_p:
                if rdb_calls["n"] == 0:
                    return {
                        "thought": "Check schema",
                        "action_type": "tool_call",
                        "tool_name": "Relational DB",
                        "action_input": "SELECT table_name FROM information_schema.columns",
                    }
                return {
                    "thought": "Query missiles",
                    "action_type": "tool_call",
                    "tool_name": "Relational DB",
                    "action_input": "SELECT equip_id, max_range_km FROM equipment_catalog",
                }
            return {
                "thought": "Evidence already in WorkingMemory",
                "action_type": "subtask_done",
                "reason": "Metrics for BM129 and RM110 are already in WorkingMemory",
            }
        if "Evaluator" in sys_p:
            if "Active Subtask ID: ST-1" in usr_p:
                if rdb_calls["n"] == 1:
                    return {"decision": "replan", "replan_reason": "obs-0001 had no entity evidence"}
                return {
                    "decision": "continue",
                    "summary": "ST-1 finished",
                    "subtask_updates": [{"subtask_id": "ST-1", "status": "done"}],
                }
            # Early finish during ST-2 without manually closing ST-3
            return {
                "decision": "finish",
                "ready_to_decide": True,
                "summary": "RM110 is fastest at Mach 6.8",
                "final_answer": "RM110 (95 km, Mach 6.8)",
            }
        raise AssertionError("Unexpected prompt")

    tm = MultiAgentTaskManager.from_llm_and_tools(
        MockLLMClient(handler=handler),
        [ToolSpec("Relational DB", "SQL", rdb_tool)],
        level="L1",
    )
    events: List[Dict[str, Any]] = []
    tm._on_event = events.append
    ans = tm.run("question: Compare missiles")

    assert "RM110" in ans
    actions = [ev for ev in events if ev["type"] == "action"]
    observations = [ev for ev in events if ev["type"] == "observation"]
    assert len(actions) == 3
    assert len(observations) == 3

    # Step 2 reran ST-1 -> should display "Step 1: [ST-1]..." not "Step 2:"
    assert actions[1]["step"] == 2
    assert actions[1]["current_step"].startswith("Step 1: [ST-1]")

    # Step 3 used subtask_done -> emits WorkingMemory action + paired observation
    assert actions[2]["step"] == 3
    assert actions[2]["tool"] == "WorkingMemory"
    assert actions[2]["current_step"].startswith("Step 2: [ST-2]")
    assert "subtask_done" in observations[2]["summary"]

    # Early finish closed ST-2 as DONE and subsumed ST-3 as SKIPPED -> coverage_score == 1.0
    plan_statuses = {
        st.subtask_id: st.status
        for st in tm.memory_manager.working_memory.task_memory.current_plan
    }
    assert plan_statuses == {
        "ST-1": SubtaskStatus.DONE,
        "ST-2": SubtaskStatus.DONE,
        "ST-3": SubtaskStatus.SKIPPED,
    }
    assert tm.last_evaluation["coverage_score"] == 1.0
