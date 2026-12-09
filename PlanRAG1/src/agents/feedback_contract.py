"""Validate the evaluator's wire format before applying any mutations."""
from typing import Any, Dict

from memory import GapStatus, GapType, SubtaskStatus


# Used by the isolated protocol experiments. Keep suggestions in existing fields.
RESEARCH_FEEDBACK_SCOPE = """Assess the active subtask locally and the whole plan globally.
subtask_updates contains proposed state changes. For ordinary step feedback, update only the active
subtask. An update to a different task cannot start it, complete it, or edit its notes.
Use summary for global observations. If the plan needs changing, use decision="replan" with
replan_reason; the Planner proposes the revision and the Orchestrator owns state transitions.
For finish, propose done for the active task (or omit its update). The only change to another task
allowed at finish is pending to skipped. Already finished tasks do not need to be repeated."""


def _text(value: Any, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} requires non-empty text")


def _ids(value: Any, field: str) -> None:
    if not isinstance(value, list):
        raise ValueError(f"{field} requires an ID list")
    for item in value:
        _text(item, field)


def validate_feedback(data: Dict[str, Any]) -> None:
    decision = data.get("decision")
    if decision not in ("continue", "finish", "abort", "replan"):
        raise ValueError("Missing or invalid evaluator decision")
    ready = data.get("ready_to_decide", False)
    if type(ready) is not bool or ready != (decision == "finish"):
        raise ValueError("ready_to_decide must agree with the decision")
    for key in ("summary", "final_answer", "replan_reason"):
        if key in data and not isinstance(data[key], str):
            raise ValueError(f"{key} requires text")
    if decision == "finish":
        _text(data.get("final_answer"), "final_answer")

    for key in ("verified_evidence_ids", "resolved_gap_ids"):
        _ids(data.get(key, []), key)
    for key in ("invalidated_evidence", "new_reasonings", "subtask_updates", "new_gaps", "final_claims"):
        if not isinstance(data.get(key, []), list):
            raise ValueError(f"{key} requires a list")
    for entry in data.get("invalidated_evidence", []):
        eid = entry.get("evidence_id") if isinstance(entry, dict) else entry
        _text(eid, "evidence_id")
        if eid in data.get("verified_evidence_ids", []):
            raise ValueError("An evidence item cannot be verified and invalidated together")
        if isinstance(entry, dict) and "reason" in entry and not isinstance(entry["reason"], str):
            raise ValueError("Invalidation reason requires text")

    for key, label in (("new_reasonings", "conclusion"), ("final_claims", "claim")):
        for entry in data.get(key, []):
            if not isinstance(entry, dict):
                raise ValueError(f"{key} requires objects")
            _text(entry.get(label), label)
            if "related_task_id" in entry:
                _text(entry["related_task_id"], "related_task_id")
            ev = entry.get("supporting_evidence_ids", [])
            rs = entry.get("supporting_reasoning_ids", [])
            _ids(ev, "supporting_evidence_ids")
            _ids(rs, "supporting_reasoning_ids")
            if not ev and (key == "new_reasonings" or not rs):
                raise ValueError(f"{key} requires a supporting reference")

    seen = set()
    for index, update in enumerate(data.get("subtask_updates", [])):
        field = f"subtask_updates[{index}]"
        if not isinstance(update, dict) or set(update) - {"subtask_id", "status", "notes"}:
            raise ValueError(f"{field} must be an object with subtask_id, status and optional notes")
        sid = update.get("subtask_id")
        _text(sid, f"{field}.subtask_id")
        if sid in seen:
            raise ValueError(f"{field}.subtask_id is duplicated: {sid}")
        seen.add(sid)
        try:
            SubtaskStatus(update.get("status"))
        except ValueError as exc:
            raise ValueError(f"{field}.status is missing or invalid") from exc
        if "notes" in update and not isinstance(update["notes"], str):
            raise ValueError(f"{field}.notes requires text")
    for gap in data.get("new_gaps", []):
        if isinstance(gap, str):
            _text(gap, "gap")
            continue
        if not isinstance(gap, dict):
            raise ValueError("Invalid gap entry")
        _text(gap.get("description"), "gap description")
        if "related_task_id" in gap:
            _text(gap["related_task_id"], "related_task_id")
        GapType(gap.get("gap_type", GapType.UNQUERIED))
        GapStatus(gap.get("status", GapStatus.OPEN))
        _ids(gap.get("supporting_evidence_ids", []), "supporting_evidence_ids")
