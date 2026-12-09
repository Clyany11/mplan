"""Generic, isolated research contracts for the multi-memory method."""
import json
import sys
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from agents import LangChainLLMAdapter, LLMUsageTracker, MockLLMClient, MultiAgentOrchestrator
from agents import OrchestratorConfig, TrackedLLMClient
from agents.feedback_contract import validate_feedback
from agents.offline_replay import replay_task
from answer_scoring import FixedAnswer, score_fixed_answer
from memory import MemoryManager

PLAN = {"constraints": ["派生条件"], "subtasks": [{"subtask_id": "A", "description": "查库存"}]}
DONE = {"action_type": "subtask_done", "reason": "已获得执行结果"}
FINISH = {"decision": "finish", "ready_to_decide": True, "final_answer": " 99 "}


def test_completed_but_wrong_and_score_is_external():
    result = replay_task("库存？", [PLAN, DONE, FINISH])
    fixed = FixedAnswer.from_snapshot(result.snapshot)
    assert result.status == "completed" and result.evaluation["ready_to_decide"]
    assert fixed.text == " 99 " and fixed.run_status == "finished"
    assert fixed.consistency_status == "passed_checks"
    assert score_fixed_answer(fixed)["status"] == "not_evaluated"
    assert score_fixed_answer(fixed, "2")["status"] == "incorrect"
    assert score_fixed_answer(fixed, " 99 ")["status"] == "correct"
    assert result.evaluation["external_score"] == {"status": "not_evaluated"}
    with pytest.raises(FrozenInstanceError):
        fixed.text = "2"


@pytest.mark.parametrize("bad", [
    {"decision": "finish", "final_answer": "x"},
    {"decision": "continue", "ready_to_decide": "false"},
    {"decision": "continue", "new_gaps": [{"description": "gap", "gap_type": "oops"}]},
    {"decision": "continue", "new_gaps": [{"description": "gap", "related_task_id": []}]},
    {"decision": "continue", "subtask_updates": [{"subtask_id": "A", "status": "unknown"}]},
    {"decision": "finish", "ready_to_decide": True, "final_answer": "x",
     "final_claims": [{"claim": "x", "supporting_evidence_ids": "e1"}]},
])
def test_malformed_feedback_is_rejected(bad):
    with pytest.raises(ValueError):
        validate_feedback(bad)


def test_invalid_target_retries_only_evaluator():
    bad = {"decision": "continue", "resolved_gap_ids": ["missing"],
           "subtask_updates": [{"subtask_id": "A", "status": "done"}]}
    result = replay_task("库存？", [PLAN, DONE, bad, FINISH])
    roles = result.summary_metrics["llm_usage"]["by_role"]
    assert result.status == "completed"
    assert roles["executor"]["calls"] == 1 and roles["evaluator"]["calls"] == 2
    assert len(result.snapshot["execution_log"]["eval_feedbacks"]) == 1


def test_nonexistent_claim_stays_failed_after_delivery(tmp_path):
    bad = dict(FINISH, final_claims=[{"claim": "99", "supporting_evidence_ids": ["ev-9999"]}])
    path = tmp_path / "snapshot.json"
    runner = MultiAgentOrchestrator(llm_client=MockLLMClient([PLAN, DONE, bad]))
    result = runner.run("记录库存", snapshot_path=path)
    persisted = json.loads(path.read_text())
    assert result.status == "blocked" and result.answer == ""
    assert not persisted["evaluation"]["answer_verification"]["passed"]
    assert persisted["answer_history"][0]["answer"] == FINISH["final_answer"]
    assert persisted["answer_history"][0]["claims"] == bad["final_claims"]
    assert FixedAnswer.from_snapshot(persisted).consistency_status == "failed"


def test_skipped_is_explicit_and_does_not_count_toward_coverage():
    plan = {"subtasks": PLAN["subtasks"] + [{"subtask_id": "B", "description": "可选检查"}]}
    blocked = replay_task("库存？", [plan, DONE, FINISH])
    assert blocked.status == "blocked" and not blocked.evaluation["ready_to_decide"]
    skipped = dict(FINISH, subtask_updates=[{"subtask_id": "B", "status": "skipped"}])
    complete = replay_task("库存？", [plan, DONE, skipped])
    states = [s["status"] for s in complete.snapshot["working_memory"]["task_memory"]["current_plan"]]
    assert states == ["done", "skipped"] and complete.evaluation["coverage_score"] == 0.5


@pytest.mark.parametrize("structured", [False, True])
@pytest.mark.parametrize("policy", [False, True])
def test_context_and_policy_are_independent(structured, policy):
    from memory import legacy_policy
    with patch.object(legacy_policy, "evaluate_gates", wraps=legacy_policy.evaluate_gates) as gate, \
         patch.object(legacy_policy, "diagnose_answer", wraps=legacy_policy.diagnose_answer) as diag:
        result = replay_task("第一行\n第二行", [PLAN, DONE, FINISH],
                             constraints=["调用方\n约束"], output_requirements=["保留格式"],
                             dynamic_memory=structured, domain_policy=policy)
    assert gate.called == diag.called == policy
    traces = result.snapshot["execution_log"]["context_traces"]
    assert traces and all(t["mode"] == ("full" if structured else "raw_history") for t in traces)
    task = result.snapshot["working_memory"]["task_memory"]
    assert task["original_question"] == "第一行\n第二行"
    assert task["constraints"] == ["调用方\n约束"]
    assert task["derived_constraints"] == ["派生条件"]
    assert task["output_requirements"] == ["保留格式"]


def test_exhausted_eval_does_not_replan_or_repeat_executor():
    runner = MultiAgentOrchestrator(
        llm_client=MockLLMClient([PLAN, DONE, {}, "诊断文本"]),
        config=OrchestratorConfig(llm_json_retries=0, max_eval_retries=0),
    )
    result = runner.run("库存")
    assert result.status == "blocked" and result.replan_count == 0
    assert result.evaluation["run_status"] == "error" and not result.evaluation["ready_to_decide"]
    roles = result.summary_metrics["llm_usage"]["by_role"]
    assert {k: v["calls"] for k, v in roles.items()} == dict(planner=1, executor=1, evaluator=1, synthesizer=1)
    assert score_fixed_answer(FixedAnswer.from_snapshot(result.snapshot), "诊断文本")["status"] == "not_evaluated"


def test_optional_rewrite_has_own_diagnostics_and_cost():
    def diagnostic(wm, answer):
        return ["模拟一致性诊断"] if answer == "99" else []
    with patch("memory.legacy_policy.diagnose_answer", side_effect=diagnostic):
        original = replay_task("库存", [PLAN, DONE, FINISH], domain_policy=True)
        revised = replay_task("库存", [PLAN, DONE, FINISH, {"final_answer": "98", "final_claims": []}],
                              domain_policy=True, rewrite_final_answer=True)
    assert not original.evaluation["answer_verification"]["passed"]
    assert "answer_rewrite" not in original.summary_metrics["llm_usage"]["by_role"]
    first, second = revised.snapshot["answer_history"]
    assert first["answer"] == " 99 " and not first["verification"]["passed"]
    assert second["answer"] == "98" and second["verification"]["passed"]
    assert revised.summary_metrics["llm_usage"]["by_role"]["answer_rewrite"]["calls"] == 1
    assert revised.evaluation["ready_to_decide"]
    assert score_fixed_answer(FixedAnswer.from_snapshot(revised.snapshot, 1), "2")["status"] == "incorrect"


def test_adapter_forwards_parameters_and_does_not_resend_provider_errors():
    class Provider:
        def __init__(self):
            self.options = []

        def invoke(self, payload, **kwargs):
            self.options.append(kwargs)
            if len(self.options) > 1:
                raise TimeoutError("mock timeout")
            return "ok"
    provider = Provider()
    client = LangChainLLMAdapter(provider)
    with patch.object(client, "_to_langchain_messages", side_effect=lambda items: items):
        assert client.chat([], temperature=0.25, max_tokens=17) == "ok"
        assert not client.last_call_meta["usage_reported"]
        with pytest.raises(TimeoutError):
            client.chat([])
    assert provider.options == [{"temperature": 0.25, "max_tokens": 17},
                                {"temperature": 0.0, "max_tokens": 2048}]


def test_tracker_cannot_charge_previous_call_on_error():
    tracker = LLMUsageTracker()
    base = Mock()
    base.chat.side_effect = ["ok", TimeoutError("mock timeout")]
    base.last_call_meta = {"total_tokens": 17}
    client = TrackedLLMClient(base, "role", tracker)
    client.chat([])
    with pytest.raises(TimeoutError):
        client.chat([])
    stats = tracker.summary()
    assert stats["errors"] == 1 and stats["total_tokens"] == 17
    assert stats["calls_without_usage"] == 1


def test_formal_entry_keeps_payload_without_episode_access(monkeypatch, tmp_path):
    import app_runner
    from agents.runner_adapter import MultiAgentTaskManager
    monkeypatch.setattr(app_runner, "setup_runtime", lambda: None)
    monkeypatch.setattr(app_runner, "read_config", lambda _: {"OPENAI_API_KEY": "", "HUGGINGFACEHUB_API_TOKEN": ""})
    monkeypatch.setattr(app_runner, "build_tools", lambda *_: [])
    monkeypatch.setattr(app_runner, "build_task_manager", lambda _: MultiAgentTaskManager)
    monkeypatch.setattr(app_runner, "resolve_dataset_path", lambda _: str(tmp_path / "unused"))
    dataset = tmp_path / "data"
    dataset.mkdir()
    record = {"question_id": "sample", "level": "L3", "question": "第一行\n第二行",
              "tactical_rules": "调用方第一段\n\n调用方第二段", "output_fields": ["数量"]}
    (dataset / "questions_visible.json").write_text(json.dumps([record]))
    (dataset / "gold_hidden.json").write_text("invalid JSON; inference must never open this")
    monkeypatch.setattr(app_runner, "V3_DATASET_DIR", dataset)
    app_runner._load_v3_questions.cache_clear()
    app_runner._load_v3_questions_by_level.cache_clear()
    monkeypatch.setattr(app_runner, "get_episode_store", Mock(side_effect=AssertionError("episode access")))
    mock = MockLLMClient([PLAN, DONE, FINISH])
    monkeypatch.setattr(app_runner, "build_llm", lambda *_: mock)
    try:
        result = app_runner.run_planrag(technique="PlanRAG_multi_memory", scenario="L3", question_id="sample")
    finally:
        app_runner._load_v3_questions.cache_clear()
        app_runner._load_v3_questions_by_level.cache_clear()
    assert result["answer"] == FINISH["final_answer"]
    for call in mock.calls:
        prompt = call["messages"][-1]["content"]
        assert all(t in prompt for t in ("第二行", "调用方第二段", "关键字段", "Question: question_num="))
    app_runner.get_episode_store.assert_not_called()


def test_run_isolation_and_budget_termination():
    runner = MultiAgentOrchestrator(llm_client=MockLLMClient([PLAN, DONE, FINISH, PLAN, "未执行"]))
    first = runner.run("first", task_id="one")
    runner.config.max_steps = 0
    second = runner.run("second", task_id="two")
    assert second.steps_executed == 0 and second.status == "max_steps"
    assert not second.evaluation["ready_to_decide"]
    assert first.summary_metrics["llm_usage"]["total_calls"] == 3
    assert second.summary_metrics["llm_usage"]["total_calls"] == 2
    assert "executor" not in second.summary_metrics["llm_usage"]["by_role"]


def test_failed_rewrite_retains_invalid_original():
    with patch("memory.legacy_policy.diagnose_answer", return_value=["模拟诊断"]):
        result = replay_task("库存", [PLAN, DONE, FINISH, {"final_answer": ""}],
                             domain_policy=True, rewrite_final_answer=True)
    assert result.answer == "" and result.evaluation["rewrite_error"]
    assert not result.evaluation["answer_verification"]["passed"]
    assert FixedAnswer.from_snapshot(result.snapshot).text == FINISH["final_answer"]
    assert result.summary_metrics["llm_usage"]["by_role"]["answer_rewrite"]["calls"] == 1


def test_transport_attempts_are_counted_without_imputing_failed_tokens():
    from io import BytesIO
    from agents.llm_client import OpenAICompatibleLLMClient
    tracker = LLMUsageTracker()
    provider = OpenAICompatibleLLMClient(model="fixture", max_retries=2)
    client = TrackedLLMClient(provider, "test", tracker)
    body = {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 1}}
    with patch("urllib.request.urlopen", side_effect=[TimeoutError(), BytesIO(json.dumps(body).encode())]), \
         patch("agents.llm_client.time.sleep"):
        assert client.chat([]) == "ok"
    usage = tracker.summary()
    assert usage["observed_transport_attempts"] == 2 and usage["failed_transport_attempts"] == 1
    assert usage["total_calls"] == 1 and usage["total_tokens"] == 8


@pytest.mark.parametrize("structured", [True, False])
def test_synthetic_trial_exposes_same_observations_and_preserves_wrong_answer(structured):
    from agents.offline_replay import run_inventory_trial
    plan = {"subtasks": [{"subtask_id": "A", "description": "读取期初数量"},
                         {"subtask_id": "B", "description": "读取入库数量", "dependencies": ["A"]}]}
    calls = [plan, {"action_type": "tool_call", "tool_name": "Relational DB", "action_input": "opening"},
             {"decision": "continue", "subtask_updates": [{"subtask_id": "A", "status": "done"}]},
             {"action_type": "tool_call", "tool_name": "Graph DB", "action_input": "arrivals"}, FINISH]
    model = MockLLMClient(calls)
    result = run_inventory_trial(model, 10, 3, dynamic_memory=structured)
    assert result.status == "completed" and result.summary_metrics["total_observations"] == 2
    assert result.summary_metrics["total_evidences"] >= 2
    assert score_fixed_answer(FixedAnswer.from_snapshot(result.snapshot), "13")["status"] == "incorrect"
    assert ("[Evidence Memory]" in model.calls[3]["messages"][-1]["content"]) == structured
    assert "opening_stock" in model.calls[3]["messages"][-1]["content"]
    assert "do NOT recommend intercept" not in model.calls[2]["messages"][0]["content"]


def test_valid_citation_does_not_imply_a_correct_answer():
    call = {"action_type": "tool_call", "tool_name": "Relational DB", "action_input": "count"}
    judgment = dict(FINISH, final_claims=[{"claim": "99", "supporting_evidence_ids": ["ev-0001"]}])
    result = replay_task("数量？", [PLAN, call, judgment],
                         recordings={"Relational DB": {"count": '{"rows":[{"id":"item","quantity":2}]}'}})
    verification = result.evaluation["answer_verification"]
    assert result.status == "completed" and verification["passed"]
    assert verification["claim_count"] == 1 and verification["entailment_status"] == "not_assessed"
    assert score_fixed_answer(FixedAnswer.from_snapshot(result.snapshot), "2")["status"] == "incorrect"


def test_multiline_legacy_wrapper_preserves_fields_and_explicit_constraints():
    from agents.runner_adapter import MultiAgentTaskManager
    model = MockLLMClient([PLAN, DONE, FINISH])
    manager = MultiAgentTaskManager.from_llm_and_tools(model, [])
    header = "输出格式补充：在 Plan 之前必须先输出一行 Question: question_num=2, level=L3, question="
    question = "第一行\nquestion: 这是原题的一部分"
    envelope = ("本题业务规则如下，请先严格依据这些规则决策：\n甲\n\n乙\n\n" + header + question +
                "\n\nquestion_num: 2\nlevel: L3\nquestion: " + question + "\n输出字段：数量")
    manager.run(envelope, constraints=["额外要求"])
    task = manager.memory_manager.working_memory.task_memory
    assert task.original_question == question and task.constraints == ["甲\n\n乙", "额外要求"]
    assert task.output_requirements == [header + question, "输出字段：数量"]


def test_local_text_pipeline_receives_per_call_output_budget():
    class Local:
        __module__ = "langchain_community.llms.huggingface_pipeline"
        pipeline = Mock(task="text-generation", return_value=[{"generated_text": "结果"}])

        def generate(self, prompts, **kwargs):
            raise AssertionError("This wrapper ignores per-call kwargs")

    local = Local()
    adapter = LangChainLLMAdapter(local)
    assert adapter.chat([{"role": "user", "content": "库存"}], max_tokens=19, temperature=0) == "结果"
    assert local.pipeline.call_args.kwargs == {"max_new_tokens": 19, "do_sample": False, "return_full_text": False}
    assert not adapter.last_call_meta["usage_reported"]


@pytest.mark.parametrize("enabled", [True, False])
def test_memory_ablation_applies_to_writes_and_preserves_audit(enabled):
    call = {"action_type": "tool_call", "tool_name": "Relational DB", "action_input": "count"}
    finish = dict(FINISH, new_reasonings=[{"conclusion": "有库存", "supporting_evidence_ids": ["ev-0001"]}],
                  new_gaps=["可选补充信息"])
    result = replay_task("库存", [PLAN, call, finish], dynamic_memory=enabled,
                         recordings={"Relational DB": {"count": '{"rows":[{"id":"item","quantity":2}]}'}})
    wm = result.snapshot["working_memory"]
    assert result.status == "completed" and wm["evidence_memory"] and wm["task_memory"]["current_plan"]
    assert bool(wm["reasoning_memory"]) == enabled
    assert any(g["description"] == "可选补充信息" for g in wm["gap_memory"].values()) == enabled
    feedback = result.snapshot["execution_log"]["eval_feedbacks"][0]["feedback"]
    assert feedback["new_reasonings"] == finish["new_reasonings"] and feedback["new_gaps"] == finish["new_gaps"]
