"""State ownership, rejection diagnostics and local retries on a synthetic library task."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from agents import MockLLMClient
from agents.offline_replay import run_inventory_trial


PLAN = {"subtasks": [{"subtask_id": "A", "description": "检查期初记录"},
                     {"subtask_id": "B", "description": "核验期末记录", "dependencies": ["A"]}]}
OBSERVE_A = {"action_type": "tool_call", "tool_name": "Relational DB", "action_input": "opening"}
REUSE = {"action_type": "subtask_done", "reason": "检查已有记录"}
FINISH = {"decision": "finish", "ready_to_decide": True, "final_answer": "核验结束"}
DONE_A = {"subtask_id": "A", "status": "done"}


def test_rejected_cross_task_change_is_audited_and_retried_atomically():
    marker = "audit-only-marker"
    rejected = {"decision": "continue", "summary": "x" * 240 + marker,
                "subtask_updates": [DONE_A, {"subtask_id": "B", "status": "in_progress"}],
                "new_gaps": ["不得生效的记录"]}
    raw = "\n" + json.dumps(rejected, indent=2, ensure_ascii=False) + "\n"
    legal = {"decision": "continue", "summary": "建议下一步核验 B",
             "subtask_updates": [DONE_A]}
    client = MockLLMClient([PLAN, OBSERVE_A, raw, legal, REUSE, FINISH])
    result = run_inventory_trial(client, 2, 3)
    assert result.status == "completed" and result.summary_metrics["total_observations"] == 1
    assert result.steps_executed == 2 and result.replan_count == 0
    log = result.snapshot["execution_log"]
    failure, = log["exceptions"]
    assert failure["stage"] == "evaluator_feedback_targets"
    assert failure["details"]["raw_feedback"] == raw
    assert log["eval_feedbacks"][0]["feedback"]["subtask_updates"] == [DONE_A]
    assert len(log["eval_feedbacks"]) == 2
    assert not result.snapshot["working_memory"]["gap_memory"]
    retry = client.calls[3]["messages"][-1]["content"]
    for detail in ("subtask_updates[1]", "active=A", "current=pending", "requested=in_progress", "inactive subtask: B"):
        assert detail in retry
    assert "请精简" not in retry
    assert all(marker not in m["content"] for call in client.calls[3:] for m in call["messages"])


def test_global_revision_is_routed_to_planner():
    reason = "建议将余下工作改为独立的记录核对"
    proposal = {"decision": "replan", "subtask_updates": [DONE_A], "replan_reason": reason}
    revised = {"subtasks": [{"subtask_id": "C", "description": "核对记录", "dependencies": ["A"]}]}
    client = MockLLMClient([PLAN, REUSE, proposal, revised, REUSE, FINISH])
    result = run_inventory_trial(client, 2, 3)
    assert result.status == "completed" and result.replan_count == 1
    assert reason in client.calls[3]["messages"][-1]["content"]
    assert "Replan Trigger" in client.calls[3]["messages"][-1]["content"]
    tasks = result.snapshot["working_memory"]["task_memory"]
    assert tasks["plan_version"] == 2
    assert [(s["subtask_id"], s["status"]) for s in tasks["current_plan"]] == [("A", "done"), ("C", "done")]


def test_same_status_cannot_change_notes_of_inactive_task():
    illegal = {"decision": "continue", "subtask_updates": [
        DONE_A, {"subtask_id": "B", "status": "pending", "notes": "越权写入"}]}
    client = MockLLMClient([PLAN, OBSERVE_A, illegal, illegal, illegal, "评估失败"])
    result = run_inventory_trial(client, 2, 3)
    assert result.status == "blocked" and result.steps_executed == 1
    assert result.summary_metrics["llm_usage"]["by_role"]["executor"]["calls"] == 1
    assert result.summary_metrics["total_observations"] == 1
    log = result.snapshot["execution_log"]
    assert len(log["exceptions"]) == 3
    current = result.snapshot["working_memory"]["task_memory"]["current_plan"]
    assert [s["status"] for s in current] == ["blocked", "pending"]
    assert current[1]["notes"] != "越权写入"


@pytest.mark.parametrize("bad_replies,stage,error_detail", [
    (['{"decision":', '{"decision":"continu'], "evaluator_json_parse", "Unclosed JSON"),
    ([{'decision': 'continue', 'subtask_updates': [{'subtask_id': 'A', 'status': 'unknown'}]}],
     "evaluator_feedback_schema", "subtask_updates[0].status"),
])
def test_schema_and_parse_rejections_have_distinct_diagnostics(bad_replies, stage, error_detail):
    client = MockLLMClient([{"subtasks": PLAN["subtasks"][:1]}, REUSE, *bad_replies, FINISH])
    result = run_inventory_trial(client, 2, 3)
    assert result.status == "completed" and result.steps_executed == 1
    failure, = result.snapshot["execution_log"]["exceptions"]
    assert failure["stage"] == stage
    raw = failure["details"]["raw_feedback"]
    if stage == "evaluator_json_parse":
        assert raw == bad_replies[-1]
    else:
        assert json.loads(raw) == bad_replies[-1]
    warning = client.calls[-1]["messages"][-1]["content"]
    assert error_detail in warning
    assert ("请精简" in warning) == (stage == "evaluator_json_parse")


def test_transport_failure_does_not_report_fabricated_feedback():
    def respond(_messages, index):
        if index in (2, 3):
            raise TimeoutError("unavailable")
        return {0: {"subtasks": PLAN["subtasks"][:1]}, 1: REUSE, 4: FINISH}[index]

    client = MockLLMClient(handler=respond)
    result = run_inventory_trial(client, 2, 3)
    failure, = result.snapshot["execution_log"]["exceptions"]
    assert result.status == "completed" and failure["stage"] == "evaluator_llm_call"
    assert failure["details"]["raw_feedback"] is None
    assert "请精简" not in client.calls[-1]["messages"][-1]["content"]


def test_rejected_raw_feedback_is_local_to_snapshot(tmp_path):
    from agents import MultiAgentOrchestrator
    raw = json.dumps({"decision": "continue", "summary": "x" * 250 + "_RAW_ONLY_",
                      "subtask_updates": [{"subtask_id": "B", "status": "done"}]})
    valid = dict(FINISH, subtask_updates=[{"subtask_id": "B", "status": "skipped"}])
    runner = MultiAgentOrchestrator(llm_client=MockLLMClient([PLAN, REUSE, raw, valid]))
    events = []
    path = tmp_path / "audit.json"
    result = runner.run("检查通用记录", snapshot_path=path, on_event=events.append)
    assert result.status == "completed"
    saved = json.loads(path.read_text())
    failure, = saved["execution_log"]["exceptions"]
    assert failure["details"]["raw_feedback"] == raw
    assert any(event.get("error_stage") == failure["stage"] for event in events)
    assert "_RAW_ONLY_" not in json.dumps(events)
    assert "_RAW_ONLY_" not in json.dumps(saved["working_memory"])
