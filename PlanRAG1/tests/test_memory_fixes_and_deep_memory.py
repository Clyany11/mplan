"""Regression & unit tests for the 3 bug fixes and upgraded shallow/deep memory pipeline."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from agents import MockLLMClient, MultiAgentOrchestrator, OrchestratorConfig, ToolSpec  # noqa: E402
from agents.runner_adapter import LEVEL_TOOL_NAMES, _select_tools_for_level  # noqa: E402
from data_loaders.interceptor_rules import (  # noqa: E402
    INTERCEPTOR_CATEGORY_KEYWORDS,
    INTERCEPTOR_RULE_TEXT,
    sql_category_condition,
)
from memory import MemoryManager, SubtaskItem  # noqa: E402
from memory.consolidation import consolidate  # noqa: E402
from memory.deep_store import (  # noqa: E402
    DeepMemoryStore,
    format_experiences_by_role,
    has_concrete_details,
    infer_target_roles,
)
from memory.episode_store import build_episode_from_run  # noqa: E402
from memory.reflection import ReflectionAgent, _sanitize_feedback, select_samples  # noqa: E402


# ---------------------------------------------------------------------------
# 1. L1/L2/L3 state tool whitelist (no L4)
# ---------------------------------------------------------------------------


def test_level_tool_names_l1_l2_l3_only_with_state_tools() -> None:
    assert set(LEVEL_TOOL_NAMES.keys()) == {"L1", "L2", "L3"}
    assert "L4" not in LEVEL_TOOL_NAMES
    assert "scenario.deployment_state" in LEVEL_TOOL_NAMES["L2"]
    assert "scenario.loadout_state" in LEVEL_TOOL_NAMES["L2"]
    assert "scenario.deployment_state" in LEVEL_TOOL_NAMES["L3"]
    assert "scenario.loadout_state" in LEVEL_TOOL_NAMES["L3"]

    tools = [
        ToolSpec("Graph DB", "g", lambda x: x),
        ToolSpec("Relational DB", "r", lambda x: x),
        ToolSpec("scenario.deployment_state", "d", lambda x: x),
        ToolSpec("scenario.loadout_state", "l", lambda x: x),
        ToolSpec("rules.lookup", "rl", lambda x: x),
    ]
    l2_names = {t.name for t in _select_tools_for_level(tools, "L2")}
    assert l2_names == {"Graph DB", "Relational DB", "scenario.deployment_state", "scenario.loadout_state"}


# ---------------------------------------------------------------------------
# 2. Interceptor SQL LIKE rule excludes 空对空导弹
# ---------------------------------------------------------------------------


def test_interceptor_keywords_exclude_air_to_air_and_match_all_real_categories() -> None:
    assert "对空导弹" not in INTERCEPTOR_CATEGORY_KEYWORDS
    assert "地对空/舰对空导弹" in INTERCEPTOR_CATEGORY_KEYWORDS
    assert "空对空导弹" in INTERCEPTOR_RULE_TEXT
    cond = sql_category_condition("ec.category")
    assert "LIKE '%地对空/舰对空导弹%'" in cond
    assert "LIKE '%对空导弹%'" not in cond.replace("地对空/舰对空导弹", "")

    sql_path = PROJECT_ROOT / "MPlanRAG_Decision_Dataset_V3.0" / "data" / "mysql_data_v2.sql"
    sql_txt = sql_path.read_text(encoding="utf-8")
    categories = set()
    for m in re.finditer(r"INSERT INTO\s+`?equipment_catalog`?.*?VALUES\s*(.+?);", sql_txt, re.S | re.I):
        for row in re.finditer(r"\(\s*'[^']+'\s*,\s*'[^']+'\s*,\s*'[^']+'\s*,\s*'([^']+)'", m.group(1)):
            categories.add(row.group(1))

    assert "空对空导弹" in categories
    assert "地对空/舰对空导弹" in categories
    matched = {c for c in categories if any(kw in c for kw in INTERCEPTOR_CATEGORY_KEYWORDS)}
    assert "空对空导弹" not in matched
    assert "地对空/舰对空导弹" in matched
    assert {"防空导弹", "反导拦截弹", "近防炮", "电子反制系统", "定向能/反无人机"} <= matched


# ---------------------------------------------------------------------------
# 3. Shallow WorkingMemory keeps all valid reasonings & full ctx on final step
# ---------------------------------------------------------------------------


def test_selective_memory_retains_all_reasonings_for_evaluator() -> None:
    mgr = MemoryManager()
    mgr.initialize(
        original_question="计算间距并汇总防空弹药",
        initial_plan=[
            SubtaskItem(subtask_id="ST-1", description="查距离", target_entities=["LOC-B11"]),
            SubtaskItem(subtask_id="ST-2", description="查弹药", target_entities=["BP05"]),
        ],
    )
    r1 = mgr.ingest_observation(
        "ST-1",
        "Graph DB",
        "MATCH ...",
        json.dumps({"row_count": 1, "rows": [{"loc": "LOC-B11", "distance_km": 2635.8}]}),
    )
    mgr.apply_feedback(
        {
            "subtask_id": "ST-1",
            "summary": "ST-1 done",
            "new_reasonings": [
                {
                    "conclusion": "LOC-B11 与 LOC-B9 直线距离为 2635.8 km。",
                    "supporting_evidence_ids": r1["evidence_ids"],
                    "related_task_id": "ST-1",
                }
            ],
            "subtask_updates": [{"subtask_id": "ST-1", "status": "done"}],
        }
    )
    r2 = mgr.ingest_observation(
        "ST-2",
        "Relational DB",
        "SELECT ...",
        json.dumps({"row_count": 1, "rows": [{"platform_id": "BP05", "equip_id": "BM24", "quantity": 8}]}),
    )

    eval_view = mgr.retrieve_memory(
        role="evaluator",
        mode="selective",
        subtask_id="ST-2",
        focus_entities=["BP05"],
        evidence_ids=r2["evidence_ids"],
    )
    assert len(eval_view["reasoning_memory"]) == 1
    assert "2635.8" in eval_view["reasoning_memory"][0]["conclusion"]


def test_orchestrator_final_subtask_uses_full_context_and_routes_role_experiences() -> None:
    seen_prompts: Dict[str, List[str]] = {"planner": [], "executor": [], "evaluator": []}

    def gdb_tool(_q: str) -> str:
        return json.dumps({"row_count": 1, "rows": [{"src": "LOC-B11", "dst": "LOC-B9", "distance_km": 2635.8}]})

    def rdb_tool(_q: str) -> str:
        return json.dumps({"row_count": 1, "rows": [{"platform_id": "BP05", "equip_id": "BM24", "quantity": 8}]})

    def handler(messages: List[Dict[str, str]], _idx: int) -> Any:
        sys_p = messages[0]["content"]
        usr_p = messages[-1]["content"]
        if "Planner" in sys_p:
            seen_prompts["planner"].append(usr_p)
            return {
                "goal": "查距离和弹药",
                "subtasks": [
                    {"subtask_id": "ST-1", "description": "查距离", "target_entities": ["LOC-B11"]},
                    {"subtask_id": "ST-2", "description": "查弹药", "dependencies": ["ST-1"], "target_entities": ["BP05"]},
                ],
            }
        if "Executor" in sys_p:
            seen_prompts["executor"].append(usr_p)
            if "ST-1" in usr_p and "subtask_id: ST-1" in usr_p:
                return {"thought": "查图库", "action_type": "tool_call", "tool_name": "Graph DB", "action_input": "MATCH"}
            return {"thought": "查SQL", "action_type": "tool_call", "tool_name": "Relational DB", "action_input": "SELECT"}
        if "Evaluator" in sys_p:
            seen_prompts["evaluator"].append(usr_p)
            if "Active Subtask ID: ST-1" in usr_p:
                return {
                    "decision": "continue",
                    "ready_to_decide": False,
                    "summary": "ST-1 ok",
                    "new_reasonings": [{"conclusion": "distance=2635.8", "supporting_evidence_ids": ["ev-0001"], "related_task_id": "ST-1"}],
                    "subtask_updates": [{"subtask_id": "ST-1", "status": "done"}],
                }
            # On final ST-2, Evaluator MUST see full mode and Step 1's 2635.8 evidence!
            assert "mode=full" in usr_p
            assert "2635.8" in usr_p
            return {
                "decision": "finish",
                "ready_to_decide": True,
                "summary": "all done",
                "subtask_updates": [{"subtask_id": "ST-2", "status": "done"}],
                "final_answer": "间距 2635.8 km，BP05 挂载 BM24 共 8 枚。",
            }
        raise AssertionError(f"Unexpected prompt: {sys_p}")

    orch = MultiAgentOrchestrator(
        llm_client=MockLLMClient(handler=handler),
        tools=[ToolSpec("Graph DB", "g", gdb_tool), ToolSpec("Relational DB", "r", rdb_tool)],
        config=OrchestratorConfig(memory_mode="selective"),
        historical_experiences={
            "planner": "PLAN_EXP_SENTINEL",
            "executor": "EXEC_EXP_SENTINEL",
            "evaluator": "EVAL_EXP_SENTINEL",
        },
    )
    res = orch.run("查 LOC-B11 与 LOC-B9 距离及 BP05 弹药")
    assert "2635.8" in res.answer

    # Strict per-role isolation
    assert any("PLAN_EXP_SENTINEL" in p for p in seen_prompts["planner"])
    assert all("EXEC_EXP_SENTINEL" not in p and "EVAL_EXP_SENTINEL" not in p for p in seen_prompts["planner"])

    assert any("EXEC_EXP_SENTINEL" in p for p in seen_prompts["executor"])
    assert all("PLAN_EXP_SENTINEL" not in p and "EVAL_EXP_SENTINEL" not in p for p in seen_prompts["executor"])

    assert any("EVAL_EXP_SENTINEL" in p for p in seen_prompts["evaluator"])
    assert all("PLAN_EXP_SENTINEL" not in p and "EXEC_EXP_SENTINEL" not in p for p in seen_prompts["evaluator"])


def test_orchestrator_string_experience_backward_compat() -> None:
    orch = MultiAgentOrchestrator(
        llm_client=MockLLMClient(handler=lambda _m, _i: {}),
        historical_experiences="LEGACY_PLANNER_STR",
    )
    assert orch.historical_experiences == "LEGACY_PLANNER_STR"
    assert orch.role_experiences == {"planner": "LEGACY_PLANNER_STR", "executor": "", "evaluator": ""}


# ---------------------------------------------------------------------------
# 4. DeepMemoryStore: thresholded search, role routing, and record_outcome
# ---------------------------------------------------------------------------


def test_deep_store_search_threshold_filtering_and_outcome(tmp_path: Path) -> None:
    store = DeepMemoryStore(
        path=str(tmp_path / "deep.jsonl"),
        index_dir=str(tmp_path / "chroma"),
    )
    mid_air = store.add(
        {
            "task_type": "PlanRAG_multi_memory",
            "difficulty": "L2",
            "task_kind": "双防区联合防空覆盖与距离研判",
            "applicable_context": "跨多平台汇总可用拦截武器种类、总弹药基数或最大射程等指标时",
            "lesson": "先锁定过滤口径再执行 SQL 聚合，并用明细回核汇总结果。",
            "self_check": "聚合数值来自同一过滤结果且与明细一致。",
            "limitations": "单平台简单查询不适用。",
            "target_roles": ["executor", "evaluator"],
            "source_episodes": ["EP_1", "EP_2"],
            "validation": {"passed": True, "reason": "ok"},
        }
    )
    mid_time = store.add(
        {
            "task_type": "PlanRAG_multi_memory",
            "difficulty": "L2",
            "task_kind": "时点前后移防与耗弹变更研判",
            "applicable_context": "问题要求比较同一平台在基线时刻与后续时刻是否发生移防或备弹增减时",
            "lesson": "优先调用时点状态工具并对比基线与当前快照，输出明确变化结论。",
            "self_check": "已对比 T0 与目标时点，给出明确变化结论。",
            "limitations": "静态题不适用。",
            "target_roles": ["planner", "executor"],
            "source_episodes": ["EP_3", "EP_4"],
            "validation": {"passed": True, "reason": "ok"},
        }
    )

    # Irrelevant query without matching task_kind -> gated out ([] instead of dumping top-k)
    none_hits = store.search(
        "今天天气怎么样，适合出门散步吗？",
        k=3,
        difficulty="L2",
    )
    assert none_hits == []

    # Matching task_kind returns the right lesson and formats per role
    hits = store.search(
        "将两处防区联合防空，统计拦截武器种类、总弹药基数与最大射程",
        k=2,
        difficulty="L2",
        task_kind="双防区联合防空覆盖与距离研判",
    )
    assert [h["memory_id"] for h in hits] == [mid_air]

    routed = format_experiences_by_role(hits)
    assert routed["planner"] == ""
    assert "SQL" in routed["executor"]
    assert "核验点：" in routed["evaluator"]

    # Utility tracking: promote candidate after 2 correct hits
    res_promote = store.record_outcome([mid_air], "correct")
    assert res_promote["promoted"] == []
    res_promote2 = store.record_outcome([mid_air], "correct")
    assert res_promote2["promoted"] == [mid_air]

    # Utility tracking: auto-suspend failing memory (4 hits, 0 correct -> acc=0 <= 0.25)
    for _ in range(3):
        r = store.record_outcome([mid_time], "incorrect")
        assert r["suspended"] == []
    r4 = store.record_outcome([mid_time], "incorrect")
    assert r4["suspended"] == [mid_time]

    # Suspended memory is excluded from search
    after_suspend = store.search(
        "比较平台在T0+6615秒是否移防或备弹增减",
        k=2,
        difficulty="L2",
        task_kind="时点前后移防与耗弹变更研判",
    )
    assert after_suspend == []


def test_infer_target_roles_legacy_compat() -> None:
    roles = infer_target_roles(
        {
            "applicable_context": "查询SQL汇总指标",
            "lesson": "先过滤再核对输出",
            "self_check": "明细与汇总一致",
        }
    )
    assert "executor" in roles
    assert "evaluator" in roles


# ---------------------------------------------------------------------------
# 5. Episode enrichment, feedback sanitization, reflection & consolidation
# ---------------------------------------------------------------------------


def test_build_episode_enriches_execution_and_sanitize_feedback(tmp_path: Path) -> None:
    run_dir = tmp_path / "run_1"
    run_dir.mkdir()
    (run_dir / "working_memory.json").write_text(
        json.dumps({"task_memory": {"original_question": "q", "current_plan": [{"subtask_id": "ST-1", "description": "step1"}]}}),
        encoding="utf-8",
    )
    (run_dir / "execution_trace.json").write_text(
        json.dumps(
            {
                "run_id": "run_1",
                "steps": [
                    {
                        "step": 1,
                        "subtask_id": "ST-1",
                        "action": {"action_type": "tool_call", "tool_name": "Relational DB"},
                        "tool_call": {
                            "tool_name": "Relational DB",
                            "action_input": "SELECT * FROM equipment_catalog",
                            "raw_output": json.dumps({"row_count": 5, "rows": []}),
                            "error": None,
                        },
                        "ingest": {"parse_status": "success", "extraction_status": "extracted"},
                        "evaluator_attempts": [{"attempt": 1, "decision": {"decision": "continue"}}],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    ep = build_episode_from_run(
        run_log_dir=str(run_dir),
        question="测试题",
        question_id="SCN_000009_L2_01",
        task_type="PlanRAG_multi_memory",
        difficulty="L2",
        task_kind="时点前后移防与耗弹变更研判",
        deep_memory_ids=["RM_1"],
        verdict={"verdict": "incorrect", "reason": "RM29由16减至0，LOC-R14与RP42均出错，总数240不对"},
    )
    assert ep["task_kind"] == "时点前后移防与耗弹变更研判"
    assert ep["deep_memory_ids"] == ["RM_1"]
    step0 = ep["execution_summary"][0]
    assert step0["tool_input"] == "SELECT * FROM equipment_catalog"
    assert step0["parse_status"] == "success"
    assert step0["row_count"] == 5
    assert step0["eval_decision"] == "continue"

    sanitized = _sanitize_feedback(ep["evaluation"]["feedback"])
    assert "RM29" not in sanitized
    assert "LOC-R14" not in sanitized
    assert "RP42" not in sanitized
    assert "240" not in sanitized
    assert "<ENTITY>" in sanitized
    assert "<NUM>" in sanitized


def test_reflection_grouping_normalize_and_consolidation(tmp_path: Path) -> None:
    episodes = [
        {
            "episode_id": "EP_A1",
            "task_type": "PlanRAG_multi_memory",
            "difficulty": "L2",
            "task_kind": "题型A",
            "question": "q1",
            "evaluation": {"status": "correct"},
        },
        {
            "episode_id": "EP_A2",
            "task_type": "PlanRAG_multi_memory",
            "difficulty": "L2",
            "task_kind": "题型A",
            "question": "q2",
            "evaluation": {"status": "incorrect", "feedback": "BP05 漏查"},
        },
        {
            "episode_id": "EP_B1",
            "task_type": "PlanRAG_multi_memory",
            "difficulty": "L3",
            "task_kind": "题型B",
            "question": "q3",
            "evaluation": {"status": "correct"},
        },
        {
            "episode_id": "EP_B2",
            "task_type": "PlanRAG_multi_memory",
            "difficulty": "L3",
            "task_kind": "题型B",
            "question": "q4",
            "evaluation": {"status": "incorrect", "feedback": "RP12 漏查"},
        },
    ]
    selected = select_samples(episodes)
    assert len(selected) == 4

    # _normalize assigns each memory's difficulty/task_kind from its own source_episodes & blocks leaks
    normalized = ReflectionAgent._normalize(
        [
            {
                "applicable_context": "比较题型B状态时",
                "lesson": "先核对工具返回后再输出结论。",
                "self_check": "已核对状态变更。",
                "limitations": "仅限状态比较。",
                "target_roles": ["executor", "evaluator"],
                "source_episodes": ["EP_B1", "EP_B2"],
            },
            {
                "applicable_context": "比较题型A时",
                "lesson": "不能漏掉 RP42 或 2452.87。",
                "self_check": "check",
                "limitations": "none",
                "target_roles": ["executor"],
                "source_episodes": ["EP_A1", "EP_A2"],
            },
        ],
        selected,
    )
    assert len(normalized) == 1
    assert normalized[0]["difficulty"] == "L3"
    assert normalized[0]["task_kind"] == "题型B"
    assert normalized[0]["target_roles"] == ["executor", "evaluator"]

    assert has_concrete_details("漏掉了 RP42")
    assert has_concrete_details("距离 2452.87 公里")
    assert not has_concrete_details("先核对时点再对比基线状态")

    # Consolidation groups by (task_type, difficulty, task_kind) so 题型A and 题型B never merge
    store = DeepMemoryStore(path=str(tmp_path / "c_deep.jsonl"), index_dir=str(tmp_path / "c_chroma"))
    for idx in range(2):
        store.add(
            {
                "task_type": "PlanRAG_multi_memory",
                "difficulty": "L2",
                "task_kind": "题型A",
                "applicable_context": f"A{idx}",
                "lesson": f"经验A{idx}",
                "self_check": "检查A",
                "limitations": "边界A",
                "validation": {"passed": True},
            }
        )
    for idx in range(2):
        store.add(
            {
                "task_type": "PlanRAG_multi_memory",
                "difficulty": "L2",
                "task_kind": "题型B",
                "applicable_context": f"B{idx}",
                "lesson": f"经验B{idx}",
                "self_check": "检查B",
                "limitations": "边界B",
                "validation": {"passed": True},
            }
        )
    res = consolidate(MockLLMClient(handler=lambda _m, _i: {"merges": []}), deep_store=store, min_group_size=3)
    assert res["groups"] == 0
