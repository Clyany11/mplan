"""Generic unit tests for LLM response diagnostics, chat_json retries, and local evaluation retries."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from typing import Any, Dict, List

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from agents import (  # noqa: E402
    AgentOutputParseError,
    LLMUsageTracker,
    LangChainLLMAdapter,
    MockLLMClient,
    MultiAgentOrchestrator,
    OrchestratorConfig,
    ToolSpec,
    TrackedLLMClient,
    chat_json,
)
from memory import GapType, SubtaskStatus  # noqa: E402


# ---------------------------------------------------------------------------
# 1. LangChainLLMAdapter .generate()/.invoke() & Exception Metadata Safety
# ---------------------------------------------------------------------------


def test_langchain_adapter_extracts_generate_metadata_reasoning_and_error_meta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if "langchain.schema" not in sys.modules:
        lc_mod = sys.modules.setdefault("langchain", types.ModuleType("langchain"))
        lc_schema = types.ModuleType("langchain.schema")

        class _Msg:
            def __init__(self, content: str = "") -> None:
                self.content = content

        lc_schema.AIMessage = _Msg
        lc_schema.HumanMessage = _Msg
        lc_schema.SystemMessage = _Msg
        monkeypatch.setitem(sys.modules, "langchain", lc_mod)
        monkeypatch.setitem(sys.modules, "langchain.schema", lc_schema)

    class FakeAIMessage:
        def __init__(self, content: Any, additional_kwargs: Dict[str, Any]) -> None:
            self.content = content
            self.additional_kwargs = additional_kwargs

    class FakeGeneration:
        def __init__(self, message: FakeAIMessage, generation_info: Dict[str, Any]) -> None:
            self.message = message
            self.generation_info = generation_info

    class FakeLLMResult:
        def __init__(self, generations: Any, llm_output: Dict[str, Any]) -> None:
            self.generations = generations
            self.llm_output = llm_output

    class FakeChatOpenAI:
        def generate(self, _msgs_batch: List[Any]) -> FakeLLMResult:
            msg = FakeAIMessage(
                content="",
                additional_kwargs={"reasoning_content": "Internal reasoning filled max_tokens"},
            )
            gen = FakeGeneration(msg, {"finish_reason": "length"})
            return FakeLLMResult(
                generations=[[gen]],
                llm_output={
                    "token_usage": {
                        "prompt_tokens": 120,
                        "completion_tokens": 4096,
                        "total_tokens": 4216,
                    }
                },
            )

    adapter = LangChainLLMAdapter(FakeChatOpenAI())
    tracker = LLMUsageTracker()
    tracked = TrackedLLMClient(adapter, "evaluator", tracker)

    out = tracked.chat([{"role": "user", "content": "Evaluate step"}])
    assert out == ""
    assert adapter.last_call_meta["finish_reason"] == "length"
    assert adapter.last_call_meta["prompt_tokens"] == 120
    assert adapter.last_call_meta["completion_tokens"] == 4096
    assert adapter.last_call_meta["total_tokens"] == 4216
    assert adapter.last_call_meta["content_len"] == 0
    assert adapter.last_call_meta["has_content"] is False
    assert adapter.last_call_meta["reasoning_content_len"] > 0
    assert adapter.last_call_meta["has_reasoning_content"] is True
    assert adapter.last_call_meta["error_type"] is None

    # Subsequent exception MUST overwrite last_call_meta (never leave stale success meta)
    class FailingChatModel:
        def invoke(self, _msgs: Any) -> Any:
            raise TimeoutError("upstream gateway timeout")

    adapter_fail = LangChainLLMAdapter(FailingChatModel())
    adapter_fail.last_call_meta = {"finish_reason": "stop", "total_tokens": 999}
    tracked_fail = TrackedLLMClient(adapter_fail, "evaluator", tracker)

    with pytest.raises(TimeoutError):
        tracked_fail.chat([{"role": "user", "content": "hello"}])

    assert adapter_fail.last_call_meta["error_type"] == "TimeoutError"
    assert "gateway timeout" in adapter_fail.last_call_meta["error_message"]
    assert adapter_fail.last_call_meta["total_tokens"] == 0

    summary = tracker.summary()
    assert summary["by_role"]["evaluator"]["calls"] == 2
    assert summary["by_role"]["evaluator"]["empty_responses"] == 1
    assert summary["by_role"]["evaluator"]["errors"] == 1
    assert summary["by_role"]["evaluator"]["length_truncations"] == 1


# ---------------------------------------------------------------------------
# 2-3. Empty Content, Reasoning Exhaustion, Truncation & Retry History
# ---------------------------------------------------------------------------


def test_chat_json_handles_empty_output_reasoning_exhaustion_and_truncation_history() -> None:
    # A. Empty content (with reasoning_content + length) followed by valid JSON
    empty_then_ok = MockLLMClient(
        responses=[
            (
                "",
                {
                    "finish_reason": "length",
                    "reasoning_content": "Long internal chain of thought...",
                    "prompt_tokens": 200,
                    "completion_tokens": 2048,
                    "total_tokens": 2248,
                },
            ),
            (
                {"decision": "continue", "summary": "评估完成。"},
                {"finish_reason": "stop", "prompt_tokens": 260, "completion_tokens": 30, "total_tokens": 290},
            ),
        ]
    )
    attempts: List[Dict[str, Any]] = []
    parsed, _ = chat_json(
        empty_then_ok,
        [{"role": "user", "content": "return eval json"}],
        max_retries=1,
        out_attempts=attempts,
    )
    assert parsed["decision"] == "continue"
    assert len(attempts) == 2
    assert attempts[0]["status"] == "parse_error"
    assert attempts[0]["finish_reason"] == "length"
    assert attempts[0]["content_len"] == 0
    assert attempts[0]["reasoning_content_len"] > 0
    assert attempts[1]["status"] == "success"

    # Must NOT have appended an empty {"role": "assistant", "content": ""} message
    second_msgs = empty_then_ok.calls[1]["messages"]
    assert not any(m.get("role") == "assistant" and m.get("content") == "" for m in second_msgs)
    assert "empty content" in second_msgs[-1]["content"].lower()

    # B. All retries fail -> AgentOutputParseError carries full attempt_records
    always_bad = MockLLMClient(
        responses=[
            ('{"decision": "continue", "summary": "cut...', {"finish_reason": "length"}),
            ("", {"finish_reason": "stop"}),
        ]
    )
    with pytest.raises(AgentOutputParseError) as exc_info:
        chat_json(always_bad, [{"role": "user", "content": "hi"}], max_retries=1)
    assert len(exc_info.value.attempt_records) == 2
    assert exc_info.value.attempt_records[0]["finish_reason"] == "length"
    assert exc_info.value.attempt_records[1]["content_len"] == 0


# ---------------------------------------------------------------------------
# 4. Orchestrator Preserves Pending Result & Retries Evaluator Locally
# ---------------------------------------------------------------------------


def test_orchestrator_local_eval_retry_succeeds_without_reexecuting_executor() -> None:
    counters = {"exec_st1": 0, "exec_st2": 0, "eval_st2": 0}

    def handler(messages: List[Dict[str, str]], _idx: int) -> Any:
        sys_p = messages[0]["content"]
        usr_p = messages[-1]["content"]
        if "Planner" in sys_p:
            return {
                "goal": "Analyze entities",
                "subtasks": [
                    {"subtask_id": "ST-1", "description": "查询实体数据"},
                    {"subtask_id": "ST-2", "description": "综合记忆得出结论"},
                ],
            }
        if "Executor" in sys_p:
            if "Active Subtask:\n- subtask_id: ST-1" in usr_p:
                counters["exec_st1"] += 1
                return {"thought": "查询SQL", "action_type": "tool_call", "tool_name": "Relational DB", "action_input": "SELECT id FROM entities"}
            counters["exec_st2"] += 1
            return {
                "thought": "复用工作记忆完成ST-2",
                "action_type": "subtask_done",
                "reason": "ST-2待验证结论：实体E-01满足全部指标要求。",
            }
        if "Evaluator" in sys_p:
            if "Active Subtask ID: ST-1" in usr_p:
                return {
                    "decision": "continue",
                    "summary": "ST-1 查询完成",
                    "subtask_updates": [{"subtask_id": "ST-1", "status": "done"}],
                }
            # ST-2: first 2 LLM calls (attempt 1 + its chat_json retry) return empty,
            # then local eval retry #2 succeeds cleanly WITHOUT re-running Executor!
            counters["eval_st2"] += 1
            if counters["eval_st2"] <= 2:
                return ("", {"finish_reason": "length", "reasoning_content": "thinking..."})
            assert "ST-2待验证结论" in usr_p
            return {
                "decision": "finish",
                "ready_to_decide": True,
                "summary": "ST-2 评估通过",
                "subtask_updates": [{"subtask_id": "ST-2", "status": "done"}],
                "final_answer": "结论：E-01 满足要求。",
            }
        raise AssertionError("Unexpected prompt")

    events: List[Dict[str, Any]] = []
    orch = MultiAgentOrchestrator(
        llm_client=MockLLMClient(handler=handler),
        tools=[ToolSpec("Relational DB", "SQL", lambda _q: json.dumps({"row_count": 1, "rows": [{"id": "E-01", "val": 10}]}))],
        config=OrchestratorConfig(llm_json_retries=1, max_eval_retries=2),
    )
    res = orch.run("分析 E-01", on_event=events.append)

    assert res.status == "completed"
    assert res.answer == "结论：E-01 满足要求。"
    # Executor MUST have run ST-2 only ONCE despite Evaluator failing on local attempt 1!
    assert counters["exec_st1"] == 1
    assert counters["exec_st2"] == 1
    assert res.steps_executed == 2

    st2 = next(st for st in orch.memory.working_memory.task_memory.current_plan if st.subtask_id == "ST-2")
    assert st2.status == SubtaskStatus.DONE
    assert st2.evaluation_status == "passed"
    assert any(
        e.get("type") == "guardrail" and e.get("reason") == "evaluator_local_retry"
        for e in events
    )


# ---------------------------------------------------------------------------
# 5. Consecutive Evaluation Failures Exhaust Retries Safely (Never Fake DONE)
# ---------------------------------------------------------------------------


def test_orchestrator_consecutive_eval_failures_exhaust_retries_without_bypass() -> None:
    counters = {"exec_st1": 0}

    def handler(messages: List[Dict[str, str]], _idx: int) -> Any:
        sys_p = messages[0]["content"]
        if "Planner" in sys_p:
            return {
                "goal": "Analyze ST-1",
                "subtasks": [{"subtask_id": "ST-1", "description": "综合分析"}],
            }
        if "Executor" in sys_p:
            counters["exec_st1"] += 1
            return {
                "thought": "复用记忆",
                "action_type": "subtask_done",
                "reason": "待验证推理结果",
            }
        if "Evaluator" in sys_p:
            return ("", {"finish_reason": "length", "reasoning_content": "exhausted thinking"})
        if "Synthesizer" in sys_p:
            return "由于子任务 ST-1 评估连续失败，未能完成有效性校验，结论暂不可定案。"
        raise AssertionError("Unexpected prompt")

    events: List[Dict[str, Any]] = []
    orch = MultiAgentOrchestrator(
        llm_client=MockLLMClient(handler=handler),
        tools=[ToolSpec("Relational DB", "SQL", lambda _q: "{}")],
        config=OrchestratorConfig(llm_json_retries=1, max_eval_retries=2, max_replans=0),
    )
    res = orch.run("分析 ST-1", on_event=events.append)

    # Executor ran ST-1 strictly ONCE; never re-executed on Evaluator failure!
    assert counters["exec_st1"] == 1
    assert res.steps_executed == 1
    assert res.status == "blocked"
    assert res.evaluation["ready_to_decide"] is False

    st1 = orch.memory.working_memory.task_memory.current_plan[0]
    assert st1.status == SubtaskStatus.BLOCKED
    assert st1.evaluation_status == "failed"

    # Needs-reverify gap + structured exception logs with retry_attempts recorded
    assert any(
        g.gap_type == GapType.NEEDS_REVERIFY and g.related_task_id == "ST-1"
        for g in orch.memory.working_memory.gap_memory.values()
    )
    eval_excs = [
        ex for ex in orch.memory.execution_log.exceptions if ex.stage == "evaluator_json_parse"
    ]
    assert len(eval_excs) == 3  # 1 initial + 2 local eval retries
    assert all(len(ex.details.get("retry_attempts") or []) == 2 for ex in eval_excs)
    assert any(
        e.get("type") == "guardrail" and e.get("reason") == "evaluator_retries_exhausted"
        for e in events
    )
