"""Comprehensive pytest contract suite for src/memory (Stages 1-4)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from memory import (  # noqa: E402
    EvidenceStatus,
    ExecutionLog,
    GapStatus,
    GapType,
    MemoryManager,
    ObservationRecord,
    ParseStatus,
    ReasoningStatus,
    SubtaskItem,
    SubtaskStatus,
    UnstructuredAdapter,
    WorkingMemory,
)


# ---------------------------------------------------------------------------
# 1. Single-Task Isolation
# ---------------------------------------------------------------------------


class TestSingleTaskIsolation:
    def test_uninitialized_manager_raises_runtime_error(self) -> None:
        mgr = MemoryManager()
        with pytest.raises(RuntimeError):
            mgr.ingest_observation("ST-1", "Relational DB", "SELECT 1", "{}")
        with pytest.raises(RuntimeError):
            mgr.update_memory("insert", {"subject": "A", "predicate": "p", "value": 1, "source": "s"})
        with pytest.raises(RuntimeError):
            mgr.apply_feedback({"summary": "noop"})
        with pytest.raises(RuntimeError):
            mgr.retrieve_memory()
        with pytest.raises(RuntimeError):
            mgr.build_context()
        with pytest.raises(RuntimeError):
            mgr.export_snapshot()

    def test_sequential_tasks_are_completely_isolated(self) -> None:
        mgr = MemoryManager()
        wm1 = mgr.initialize(
            original_question="Task 1 question",
            goal="Goal 1",
            constraints=["R1"],
            initial_plan=["Step 1"],
            task_id="task-iso-1",
        )
        obs1 = mgr.ingest_observation(
            "ST-1",
            "Relational DB",
            "SELECT *",
            json.dumps({"row_count": 1, "rows": [{"equip_id": "BM01", "max_range_km": 80}]}),
        )
        ev1_id = obs1["evidence_ids"][0]
        mgr.ingest_observation("ST-1", "Relational DB", "SELECT bad", "", error="timeout")
        mgr.apply_feedback(
            {
                "subtask_id": "ST-1",
                "new_reasonings": [
                    {"conclusion": "BM01 range is 80km", "supporting_evidence_ids": [ev1_id]}
                ],
            }
        )
        mgr.build_context(role="executor")
        assert len(wm1.evidence_memory) == 1
        assert len(wm1.reasoning_memory) == 1
        assert len(wm1.gap_memory) == 1
        assert len(mgr.execution_log.observations) == 2
        assert len(mgr.execution_log.exceptions) == 1
        assert len(mgr.execution_log.eval_feedbacks) == 1
        assert len(mgr.execution_log.context_traces) == 1

        # Re-initialize for Task 2 on the same MemoryManager instance
        wm2 = mgr.initialize(
            original_question="Task 2 question",
            goal="Goal 2",
            constraints=["R2"],
            initial_plan=["Step A"],
            task_id="task-iso-2",
        )
        assert wm2 is not wm1
        assert wm2.task_memory.task_id == "task-iso-2"
        assert wm2.task_memory.original_question == "Task 2 question"
        assert wm2.evidence_memory == {}
        assert wm2.reasoning_memory == {}
        assert wm2.gap_memory == {}
        assert wm2.evidence_to_reasoning == {}
        assert mgr.execution_log.task_id == "task-iso-2"
        assert mgr.execution_log.observations == []
        assert mgr.execution_log.eval_feedbacks == []
        assert mgr.execution_log.exceptions == []
        assert mgr.execution_log.context_traces == []
        assert mgr.get_raw_observation(obs1["observation_id"]) is None

    def test_two_manager_instances_do_not_share_state(self) -> None:
        m1 = MemoryManager()
        m2 = MemoryManager()
        m1.initialize("Q1", task_id="t1")
        m2.initialize("Q2", task_id="t2")
        m1.update_memory("insert", {"subject": "BP01", "predicate": "domain", "value": "sea", "source": "Relational DB"})
        assert len(m1.working_memory.evidence_memory) == 1
        assert len(m2.working_memory.evidence_memory) == 0


# ---------------------------------------------------------------------------
# 2. Construction & Fault Tolerance
# ---------------------------------------------------------------------------


class TestConstructionAndFaultTolerance:
    def test_relational_nested_json_expansion_and_no_timestamp_iron_rule(self) -> None:
        mgr = MemoryManager()
        mgr.initialize("Check BP01 BM17 specs")
        payload = json.dumps(
            {
                "query": "SELECT ...",
                "row_count": 1,
                "rows": [
                    {
                        "platform_id": "BP01",
                        "equip_id": "BM17",
                        "equip_name": "Interceptor-A",
                        "max_range_km": 150.0,
                        "quantity": 16,
                        "core_specs": '{"speed_mach": 6.5, "nested": {"layer": "terminal"}}',
                    }
                ],
            }
        )
        res = mgr.ingest_observation("ST-1", "Relational DB", "SELECT ...", payload)
        assert res["parse_status"] == "success"
        evs = [mgr.working_memory.evidence_memory[eid] for eid in res["evidence_ids"]]
        assert all(ev.timestamp is None for ev in evs)
        assert all(ev.status == EvidenceStatus.VALID for ev in evs)
        pred_vals = {(ev.subject, ev.predicate): ev.value for ev in evs}
        assert pred_vals[("BP01", "mounts_equipment")] == "BM17"
        assert pred_vals[("BP01:BM17", "loadout_quantity")] == 16
        assert pred_vals[("BM17", "core_specs.speed_mach")] == 6.5
        assert pred_vals[("BM17", "core_specs.nested.layer")] == "terminal"

    def test_explicit_data_timestamps_are_preserved(self) -> None:
        mgr = MemoryManager()
        mgr.initialize("Check timestamps")
        rdb_ts = json.dumps({"row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": 150, "updated_at": "2026-05-01T00:00:00Z"}]})
        r_rdb = mgr.ingest_observation("ST-1", "Relational DB", "SELECT", rdb_ts)
        assert mgr.working_memory.evidence_memory[r_rdb["evidence_ids"][0]].timestamp == "2026-05-01T00:00:00Z"

        obs_zh = json.dumps(
            {
                "航迹编号": "TRK-01",
                "判定时点秒": 3600,
                "已到达报告数": 1,
                "已到达报告": [{"来源编号": "S-A", "观测时刻秒": 3550, "上报区域编号": "AREA-01"}],
            },
            ensure_ascii=False,
        )
        r_scn = mgr.ingest_observation("ST-1", "scenario.observation_lookup", "track_id=TRK-01", obs_zh)
        assert all(
            mgr.working_memory.evidence_memory[eid].timestamp == "3550"
            for eid in r_scn["evidence_ids"]
        )

    def test_graph_rules_and_source_status_adapters(self) -> None:
        mgr = MemoryManager()
        mgr.initialize("Check graph and rules")
        gdb_payload = json.dumps(
            {
                "row_count": 1,
                "rows": [
                    {
                        "src_loc": "LOC-R1",
                        "dst_loc": "LOC-B1",
                        "dist_km": 95.5,
                        "hazard_type": "LOS_BLOCKED",
                        "p": {
                            "type": "path",
                            "nodes": [
                                {"type": "node", "labels": ["Platform"], "properties": {"id": "BP01"}},
                                {"type": "node", "labels": ["Location"], "properties": {"id": "LOC-B1"}},
                            ],
                            "relationships": [{"type": "relationship", "label": "DEPLOYED_AT", "properties": {}}],
                        },
                    }
                ],
            }
        )
        r_gdb = mgr.ingest_observation("ST-1", "Graph DB", "MATCH ...", gdb_payload)
        assert r_gdb["parse_status"] == "success"
        gdb_evs = [mgr.working_memory.evidence_memory[eid] for eid in r_gdb["evidence_ids"]]
        assert all(ev.timestamp is None for ev in gdb_evs)
        assert any(ev.subject == "BP01" and ev.predicate == "DEPLOYED_AT" and ev.value == "LOC-B1" for ev in gdb_evs)
        assert any(ev.subject == "LOC-R1" and ev.predicate == "LOS_BLOCKED" and ev.value == "LOC-B1" for ev in gdb_evs)

        r_rules = mgr.ingest_observation("ST-1", "rules.lookup", "R3", "规则集：V3\n- R3（硬性）：需要足够射程")
        assert r_rules["parse_status"] == "success"
        rule_evs = [mgr.working_memory.evidence_memory[eid] for eid in r_rules["evidence_ids"]]
        assert all(ev.timestamp is None for ev in rule_evs)
        assert any(ev.subject == "R3" and ev.predicate == "rule_text" for ev in rule_evs)

        r_src = mgr.ingest_observation(
            "ST-1",
            "scenario.source_status_lookup",
            "",
            json.dumps({"as_of_s": 4200, "infrastructure_sources": [{"source": "mysql", "status": "可用"}]}),
        )
        assert r_src["parse_status"] == "success"
        assert mgr.working_memory.evidence_memory[r_src["evidence_ids"][0]].timestamp == "4200"

    def test_unstructured_adapter_requires_explicit_extractor_and_handles_exceptions(self) -> None:
        rec = ObservationRecord(observation_id="obs-1", action="read", observation="free text", tool_name="custom")
        assert UnstructuredAdapter().parse(rec) == []

        def broken_extractor(_record: ObservationRecord):
            raise ValueError("LLM failed")

        assert UnstructuredAdapter(extractor=broken_extractor).parse(rec) == []

        valid_adapter = UnstructuredAdapter(
            extractor=lambda _r: [{"subject": "BP01", "predicate": "note", "value": "alert"}]
        )
        items = valid_adapter.parse(rec)
        assert len(items) == 1
        assert items[0]["status"] == EvidenceStatus.PENDING_VERIFY.value
        assert items[0]["timestamp"] is None

    def test_tool_error_empty_and_unparseable_backtrace(self) -> None:
        mgr = MemoryManager()
        mgr.initialize("Fault tolerance check")

        # Tool error -> tool_failed + retryable + exception log
        err_res = mgr.ingest_observation("ST-1", "Relational DB", "SELECT *", "Error: lost conn", error="MySQL lost connection")
        assert err_res["parse_status"] == "failed"
        err_gap = mgr.working_memory.gap_memory[err_res["gap_ids"][0]]
        assert err_gap.gap_type == GapType.TOOL_FAILED
        assert err_gap.status == GapStatus.RETRYABLE
        assert len(mgr.execution_log.exceptions) == 1
        assert mgr.get_raw_observation(err_res["observation_id"]).error == "MySQL lost connection"

        # Empty outputs -> not_found + unresolvable
        for raw_empty in (None, "", [], {}, json.dumps({"row_count": 0, "rows": []})):
            empty_res = mgr.ingest_observation("ST-1", "Relational DB", "SELECT *", raw_empty)
            assert empty_res["parse_status"] == "empty"
            gap = mgr.working_memory.gap_memory[empty_res["gap_ids"][0]]
            assert gap.gap_type == GapType.NOT_FOUND
            assert gap.status == GapStatus.UNRESOLVABLE
        assert len(mgr.working_memory.evidence_memory) == 0

        # Non-empty unparseable output -> preserved verbatim, no guessed facts, gap cites observation_id
        raw_corrupt = "GARBLED_OUTPUT {not valid json"
        bad_res = mgr.ingest_observation("ST-1", "Relational DB", "SELECT *", raw_corrupt)
        assert bad_res["parse_status"] == "failed"
        assert len(mgr.working_memory.evidence_memory) == 0
        bad_gap = mgr.working_memory.gap_memory[bad_res["gap_ids"][0]]
        assert bad_gap.gap_type == GapType.UNQUERIED
        assert bad_gap.status == GapStatus.OPEN
        assert bad_res["observation_id"] in bad_gap.description
        recalled = mgr.get_raw_observation(bad_res["observation_id"])
        assert recalled is not None
        assert recalled.observation == raw_corrupt
        assert recalled.parse_status == ParseStatus.FAILED


# ---------------------------------------------------------------------------
# 3. Merge & Associate Boundaries
# ---------------------------------------------------------------------------


class TestMergeAndAssociate:
    def test_static_fact_equivalent_values_merge_without_duplicates(self) -> None:
        mgr = MemoryManager()
        mgr.initialize("Merge test")

        r1 = mgr.ingest_observation(
            "ST-1",
            "Relational DB",
            "SELECT #1",
            json.dumps({"row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": 150.0}]}),
        )
        r2 = mgr.ingest_observation(
            "ST-1",
            "Relational DB_Replica",
            "SELECT #2",
            json.dumps({"row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": "150.000"}]}),
        )
        assert r1["evidence_ids"] == r2["evidence_ids"]
        assert len(mgr.working_memory.evidence_memory) == 1
        ev = mgr.working_memory.evidence_memory[r1["evidence_ids"][0]]
        assert ev.timestamp is None
        assert ev.merged_sources == ["Relational DB", "Relational DB_Replica"]
        assert ev.merged_observation_ids == [r1["observation_id"], r2["observation_id"]]

    def test_different_scope_or_timestamp_associates_without_conflict(self) -> None:
        mgr = MemoryManager()
        mgr.initialize("Scope & timestamp association test")

        # Different scopes, same subject+predicate+timestamp(None)
        s1 = mgr.update_memory(
            "insert",
            {"subject": "BP01", "predicate": "effective_range_km", "value": 150, "source": "Relational DB", "scope": "high_alt"},
        )
        s2 = mgr.update_memory(
            "insert",
            {"subject": "BP01", "predicate": "effective_range_km", "value": 90, "source": "Relational DB", "scope": "low_alt"},
        )
        ev_s1 = mgr.working_memory.evidence_memory[s1["evidence_id"]]
        ev_s2 = mgr.working_memory.evidence_memory[s2["evidence_id"]]
        assert ev_s1.status == EvidenceStatus.VALID
        assert ev_s2.status == EvidenceStatus.VALID
        assert ev_s2.evidence_id in ev_s1.associated_ids
        assert ev_s1.evidence_id in ev_s2.associated_ids

        # Different timestamps, same subject+predicate+scope
        t1 = mgr.update_memory(
            "insert",
            {"subject": "TRK-01", "predicate": "zone", "value": "AREA-01", "source": "S-A", "timestamp": "3500"},
        )
        t2 = mgr.update_memory(
            "insert",
            {"subject": "TRK-01", "predicate": "zone", "value": "AREA-02", "source": "S-A", "timestamp": "3600"},
        )
        ev_t1 = mgr.working_memory.evidence_memory[t1["evidence_id"]]
        ev_t2 = mgr.working_memory.evidence_memory[t2["evidence_id"]]
        assert ev_t1.status == EvidenceStatus.VALID
        assert ev_t2.status == EvidenceStatus.VALID
        assert ev_t2.evidence_id in ev_t1.associated_ids
        assert ev_t1.evidence_id in ev_t2.associated_ids
        assert not any(g.gap_type == GapType.CONFLICT for g in mgr.working_memory.gap_memory.values())

        # Cross-entity head-to-tail: BP01 mounts_equipment BM17 <-> BM17 max_range_km 150
        c1 = mgr.update_memory(
            "insert",
            {"subject": "BP01", "predicate": "mounts_equipment", "value": "BM17", "source": "Relational DB"},
        )
        c2 = mgr.update_memory(
            "insert",
            {"subject": "BM17", "predicate": "max_range_km", "value": 150, "source": "Relational DB"},
        )
        ev_c1 = mgr.working_memory.evidence_memory[c1["evidence_id"]]
        ev_c2 = mgr.working_memory.evidence_memory[c2["evidence_id"]]
        assert ev_c2.evidence_id in ev_c1.associated_ids
        assert ev_c1.evidence_id in ev_c2.associated_ids


# ---------------------------------------------------------------------------
# 4. Conflict & Soft Invalidate Cascade
# ---------------------------------------------------------------------------


class TestConflictAndCascade:
    def test_conflict_preserves_both_and_cascades_dependent_reasoning(self) -> None:
        mgr = MemoryManager()
        mgr.initialize("Conflict cascade test")

        r1 = mgr.ingest_observation(
            "ST-1",
            "Relational DB",
            "SELECT #1",
            json.dumps({"row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": 150.0}]}),
        )
        ev1_id = r1["evidence_ids"][0]
        fb = mgr.apply_feedback(
            {
                "subtask_id": "ST-1",
                "new_reasonings": [
                    {"conclusion": "BM17 can reach 150km", "supporting_evidence_ids": [ev1_id]}
                ],
            }
        )
        rs_id = fb["accepted_reasonings"][0]["reasoning_id"]
        assert mgr.working_memory.reasoning_memory[rs_id].status == ReasoningStatus.VALID

        # Contradictory value under same canonical key
        r2 = mgr.ingest_observation(
            "ST-1",
            "Relational DB_Backup",
            "SELECT #2",
            json.dumps({"row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": 100.0}]}),
        )
        ev2_id = r2["evidence_ids"][0]
        assert ev1_id != ev2_id

        ev1 = mgr.working_memory.evidence_memory[ev1_id]
        ev2 = mgr.working_memory.evidence_memory[ev2_id]
        assert ev1.status == EvidenceStatus.CONFLICTED
        assert ev2.status == EvidenceStatus.CONFLICTED
        assert ev2_id in ev1.conflicts_with
        assert ev1_id in ev2.conflicts_with
        assert ev1.source == "Relational DB" and ev2.source == "Relational DB_Backup"

        conflict_gaps = [g for g in mgr.working_memory.gap_memory.values() if g.gap_type == GapType.CONFLICT]
        assert len(conflict_gaps) == 1
        assert conflict_gaps[0].status == GapStatus.OPEN
        assert set(conflict_gaps[0].supporting_evidence_ids) == {ev1_id, ev2_id}

        assert mgr.working_memory.reasoning_memory[rs_id].status == ReasoningStatus.NEEDS_REVERIFY
        reverify_gaps = [g for g in mgr.working_memory.gap_memory.values() if g.gap_type == GapType.NEEDS_REVERIFY]
        assert len(reverify_gaps) == 1
        assert reverify_gaps[0].status == GapStatus.OPEN

    def test_soft_invalidate_keeps_record_and_cascades_reasoning(self) -> None:
        mgr = MemoryManager()
        mgr.initialize("Invalidate cascade test")

        ins = mgr.update_memory(
            "insert",
            {"subject": "RP15", "predicate": "location", "value": "LOC-R2", "source": "Graph DB"},
        )
        ev_id = ins["evidence_id"]
        fb = mgr.apply_feedback(
            {
                "new_reasonings": [
                    {"conclusion": "RP15 is at LOC-R2", "supporting_evidence_ids": [ev_id]}
                ]
            }
        )
        rs_id = fb["accepted_reasonings"][0]["reasoning_id"]

        inv_res = mgr.update_memory("invalidate", {"evidence_id": ev_id, "reason": "relocated"})
        assert inv_res["invalidated"] is True
        assert inv_res["cascaded_reasonings"] == [rs_id]
        assert ev_id in mgr.working_memory.evidence_memory
        assert mgr.working_memory.evidence_memory[ev_id].status == EvidenceStatus.INVALID
        assert mgr.working_memory.reasoning_memory[rs_id].status == ReasoningStatus.NEEDS_REVERIFY
        assert any(g.gap_type == GapType.NEEDS_REVERIFY for g in mgr.working_memory.gap_memory.values())

        for mut in mgr.execution_log.memory_mutations:
            assert mut.op != ""
            assert mut.timestamp != ""
            assert isinstance(mut.detail, dict)
            assert isinstance(mut.step, int)


# ---------------------------------------------------------------------------
# 5. apply_feedback Strong Validation
# ---------------------------------------------------------------------------


class TestApplyFeedbackValidation:
    def test_feedback_validation_rules_and_ordering(self) -> None:
        def extractor(record: ObservationRecord):
            if "pending_items" in str(record.observation):
                return [
                    {"subject": "RP15", "predicate": "stealth", "value": "high", "source": "Note"},
                    {"subject": "RP15", "predicate": "speed_mach", "value": 3.5, "source": "Note"},
                ]
            return []

        mgr = MemoryManager(unstructured_extractor=extractor)
        mgr.initialize("Feedback validation test")

        valid_ins = mgr.update_memory(
            "insert",
            {"subject": "BP01", "predicate": "mounts", "value": "BM17", "source": "Relational DB"},
        )
        ev_valid_id = valid_ins["evidence_id"]

        pending_res = mgr.ingest_observation("ST-1", "text", "read", "pending_items")
        ev_to_promote_id, ev_stay_pending_id = pending_res["evidence_ids"]

        # Create conflicted & invalid evidences
        c1 = mgr.update_memory("insert", {"subject": "X", "predicate": "p", "value": 1, "source": "S1"})["evidence_id"]
        mgr.update_memory("conflict", {"conflicting_evidence_ids": [c1], "subject": "X", "predicate": "p", "value": 2, "source": "S2"})
        ev_to_invalidate_id = mgr.update_memory("insert", {"subject": "Y", "predicate": "q", "value": 9, "source": "S1"})["evidence_id"]

        fb = mgr.apply_feedback(
            {
                "subtask_id": "ST-1",
                "new_evidences": [{"subject": "FAKE", "predicate": "p", "value": 1}],
                "invalidated_evidence": [ev_to_invalidate_id],
                "verified_evidence_ids": [ev_to_promote_id],
                "new_reasonings": [
                    # Valid all-valid reference -> VALID
                    {"conclusion": "BP01 mounts BM17", "supporting_evidence_ids": [ev_valid_id]},
                    # Promoted in Step A before Step B -> VALID
                    {"conclusion": "RP15 is stealthy", "supporting_evidence_ids": [ev_to_promote_id]},
                    # Still pending_verify -> accepted as NEEDS_REVERIFY
                    {"conclusion": "RP15 speed may be 3.5", "supporting_evidence_ids": [ev_valid_id, ev_stay_pending_id]},
                    # Rejected: empty refs
                    {"conclusion": "Empty ref", "supporting_evidence_ids": []},
                    # Rejected: missing ref
                    {"conclusion": "Missing ref", "supporting_evidence_ids": ["ev-9999"]},
                    # Rejected: conflicted ref
                    {"conclusion": "Conflicted ref", "supporting_evidence_ids": [c1]},
                    # Rejected: invalidated in Step A
                    {"conclusion": "Invalidated ref", "supporting_evidence_ids": [ev_to_invalidate_id]},
                ],
            }
        )

        assert len(mgr.execution_log.eval_feedbacks) == 1
        assert len(fb["rejected_evidences"]) == 1
        assert fb["verified_evidence_ids"] == [ev_to_promote_id]
        assert len(fb["accepted_reasonings"]) == 3
        assert len(fb["rejected_reasonings"]) == 4

        acc_statuses = {item["reasoning_id"]: item["status"] for item in fb["accepted_reasonings"]}
        r_ids = [item["reasoning_id"] for item in fb["accepted_reasonings"]]
        assert acc_statuses[r_ids[0]] == "valid"
        assert acc_statuses[r_ids[1]] == "valid"
        assert acc_statuses[r_ids[2]] == "needs_reverify"
        assert r_ids[0] in mgr.working_memory.evidence_to_reasoning[ev_valid_id]
        assert r_ids[1] in mgr.working_memory.evidence_to_reasoning[ev_to_promote_id]


# ---------------------------------------------------------------------------
# 6. Plan Version Evolution
# ---------------------------------------------------------------------------


class TestPlanVersionEvolution:
    def test_replan_increments_version_preserves_history_and_done_subtasks(self) -> None:
        mgr = MemoryManager()
        wm = mgr.initialize(
            original_question="Plan evolution test",
            initial_plan=[
                SubtaskItem(subtask_id="ST-1", description="Fetch MySQL", status=SubtaskStatus.PENDING),
                SubtaskItem(subtask_id="ST-2", description="Fetch Neo4j", status=SubtaskStatus.PENDING),
            ],
        )
        assert wm.task_memory.plan_version == 1
        assert len(mgr.execution_log.plan_history) == 1

        mgr.update_memory(
            "update",
            {
                "subtask_id": "ST-1",
                "status": "done",
                "notes": "Completed in step 1",
                "new_plan": [
                    {"subtask_id": "ST-1", "description": "Attempted reset", "status": "pending", "notes": "wiped"},
                    {"subtask_id": "ST-2", "description": "Fetch Neo4j revised", "status": "in_progress"},
                    {"subtask_id": "ST-3", "description": "Check rules", "status": "pending"},
                ],
            },
        )
        assert wm.task_memory.plan_version == 2
        assert len(mgr.execution_log.plan_history) == 2
        st1 = next(st for st in wm.task_memory.current_plan if st.subtask_id == "ST-1")
        assert st1.status == SubtaskStatus.DONE
        assert st1.notes == "Completed in step 1"

        # Second replan that omits ST-1 must still retain done ST-1
        mgr.apply_feedback(
            {
                "new_plan": [
                    {"subtask_id": "ST-2", "description": "Fetch Neo4j v3", "status": "done"},
                    {"subtask_id": "ST-4", "description": "Final verdict", "status": "pending"},
                ]
            }
        )
        assert wm.task_memory.plan_version == 3
        assert len(mgr.execution_log.plan_history) == 3
        assert [h.plan_version for h in mgr.execution_log.plan_history] == [1, 2, 3]
        assert any(st.subtask_id == "ST-1" and st.status == SubtaskStatus.DONE for st in wm.task_memory.current_plan)


# ---------------------------------------------------------------------------
# 7. Retrieval Invariants & Context Building
# ---------------------------------------------------------------------------


class TestRetrievalAndContextBuilder:
    def test_retrieve_invariants_context_traces_and_selective_hook(self) -> None:
        mgr = MemoryManager()
        mgr.initialize(
            original_question="Can BP01 intercept RP15?",
            goal="Evaluate interception",
            constraints=["R3", "D_SOURCE"],
            initial_plan=[SubtaskItem(subtask_id="ST-1", description="Check BM17")],
        )

        # Ingest with a sentinel raw SQL query that must NOT appear in build_context()
        r1 = mgr.ingest_observation(
            "ST-1",
            "Relational DB",
            "RAW_ACTION_SENTINEL_XYZ",
            json.dumps({"query": "RAW_SQL_SENTINEL_XYZ", "row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": 150}]}),
        )
        r2 = mgr.ingest_observation(
            "ST-1",
            "Relational DB_Mirror",
            "SELECT #2",
            json.dumps({"row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": 120}]}),
        )
        inv_ev = mgr.update_memory("insert", {"subject": "TMP", "predicate": "k", "value": "v", "source": "Relational DB"})["evidence_id"]
        mgr.update_memory("invalidate", {"evidence_id": inv_ev})
        fb = mgr.apply_feedback({"new_gaps": [{"description": "Done gap"}]})
        resolved_gid = fb["created_gap_ids"][0]
        mgr.apply_feedback({"resolved_gap_ids": [resolved_gid]})

        full_view = mgr.retrieve_memory(role="planner", mode="full", subtask_id="ST-1")
        assert full_view["meta"]["selective_fallback"] is False
        assert full_view["invariants"]["original_question"] == "Can BP01 intercept RP15?"
        assert full_view["invariants"]["goal"] == "Evaluate interception"
        assert full_view["invariants"]["constraints"] == ["R3", "D_SOURCE"]
        assert len(full_view["invariants"]["unresolved_conflict_gaps"]) == 1
        assert len(full_view["invariants"]["conflict_evidences"]) == 2
        assert all(e["evidence_id"] != inv_ev for e in full_view["evidence_memory"])
        assert all(g["gap_id"] != resolved_gid for g in full_view["gap_memory"])

        ctx = mgr.build_context(role="executor", mode="full", subtask_id="ST-1")
        assert "RAW_SQL_SENTINEL_XYZ" not in ctx
        assert "RAW_ACTION_SENTINEL_XYZ" not in ctx
        assert "[Unresolved Conflicts]" in ctx
        assert len(mgr.execution_log.context_traces) == 1
        trace = mgr.execution_log.context_traces[0]
        assert trace.role == "executor" and trace.mode == "full" and trace.char_length == len(ctx)

        # Selective fallback when no hook registered
        sel_default = mgr.retrieve_memory(
            role="executor",
            mode="selective",
            subtask_id="ST-1",
            focus_entities=["BM17"],
            evidence_ids=[r1["evidence_ids"][0]],
        )
        assert sel_default["meta"]["selective_fallback"] is True

        # Custom selective hook keeps invariants & unresolved conflicts even if hook returns empty lists
        hook_calls = []

        def custom_selector(**kwargs):
            hook_calls.append(kwargs["role"])
            return {"task_plan": [], "evidence_memory": [], "reasoning_memory": [], "gap_memory": []}

        mgr.register_selective_selector(custom_selector)
        sel_hooked = mgr.retrieve_memory(role="verifier", mode="selective", subtask_id="ST-1")
        assert hook_calls == ["verifier"]
        assert sel_hooked["meta"]["selective_fallback"] is False
        assert {e["evidence_id"] for e in sel_hooked["evidence_memory"]} == {
            r1["evidence_ids"][0],
            r2["evidence_ids"][0],
        }
        assert len(sel_hooked["gap_memory"]) == 1


# ---------------------------------------------------------------------------
# 8. Snapshot Export
# ---------------------------------------------------------------------------


class TestSnapshotExport:
    def test_export_snapshot_disk_round_trip_and_metrics_consistency(self, tmp_path: Path) -> None:
        mgr = MemoryManager(
            unstructured_extractor=lambda _r: [{"subject": "RP15", "predicate": "rcs", "value": "low", "source": "Note"}]
        )
        mgr.initialize("Snapshot export test", initial_plan=["Step 1"])

        r1 = mgr.ingest_observation(
            "ST-1",
            "Relational DB",
            "SELECT",
            json.dumps({"row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": 150}]}),
        )
        ev_valid = r1["evidence_ids"][0]
        mgr.ingest_observation(
            "ST-1",
            "Relational DB_Mirror",
            "SELECT",
            json.dumps({"row_count": 1, "rows": [{"equip_id": "BM17", "max_range_km": 130}]}),
        )  # triggers conflict (2 conflicted evidences, 1 conflict gap)
        mgr.ingest_observation("ST-1", "text_note", "read", "unstructured")  # 1 pending_verify evidence
        ev_inv = mgr.update_memory("insert", {"subject": "Z", "predicate": "p", "value": 1, "source": "S"})["evidence_id"]
        mgr.update_memory("invalidate", {"evidence_id": ev_inv})  # 1 invalid evidence

        ev_ok = mgr.update_memory("insert", {"subject": "BP01", "predicate": "domain", "value": "sea", "source": "Relational DB"})["evidence_id"]
        mgr.apply_feedback(
            {
                "new_reasonings": [{"conclusion": "BP01 is sea-based", "supporting_evidence_ids": [ev_ok]}],
            }
        )
        # Reasoning on ev_valid was created AFTER conflict? No, create on ev_ok (valid), then invalidate ev_ok? Keep 1 valid + 1 needs_reverify via pending
        ev_pend = [
            eid
            for eid, ev in mgr.working_memory.evidence_memory.items()
            if ev.status == EvidenceStatus.PENDING_VERIFY
        ][0]
        mgr.apply_feedback(
            {
                "new_reasonings": [{"conclusion": "RP15 low RCS", "supporting_evidence_ids": [ev_pend]}],
            }
        )

        c1 = mgr.build_context(role="general")
        c2 = mgr.build_context(role="executor")

        out_path = tmp_path / "nested_dir" / "task_snapshot.json"
        snap = mgr.export_snapshot(save_path=out_path)
        assert out_path.is_file()

        loaded = json.loads(out_path.read_text(encoding="utf-8"))
        assert loaded == snap
        assert "exported_at" in loaded and loaded["exported_at"]

        m = loaded["summary_metrics"]
        assert m["total_observations"] == 3
        assert m["plan_version"] == 1
        assert m["total_evidences"] == 5
        assert m["valid_evidences"] == 1
        assert m["conflicted_evidences"] == 2
        assert m["pending_verify_evidences"] == 1
        assert m["invalid_evidences"] == 1
        assert m["total_reasonings"] == 2
        assert m["valid_reasonings"] == 1
        assert m["needs_reverify_reasonings"] == 1
        assert m["invalid_reasonings"] == 0
        assert m["open_gaps"] == 1
        assert m["total_context_chars"] == len(c1) + len(c2)
        assert m["context_trace_count"] == 2

        assert WorkingMemory.from_dict(loaded["working_memory"]) == mgr.working_memory
        assert ExecutionLog.from_dict(loaded["execution_log"]) == mgr.execution_log


# ---------------------------------------------------------------------------
# 9. Tool-Layer & Adapter Alignment (Real PlanRAG1 Formats & V3.0 Data)
# ---------------------------------------------------------------------------


class TestToolLayerAlignment:
    def test_multi_weapon_loadout_has_no_false_conflict(self) -> None:
        mgr = MemoryManager()
        mgr.initialize("Check multiple weapons on BP01")
        payload = json.dumps(
            {
                "query": "SELECT ...",
                "row_count": 2,
                "columns": ["platform_id", "equip_id", "equip_name", "max_range_km", "quantity"],
                "rows": [
                    {"platform_id": "BP01", "equip_id": "BM17", "equip_name": "Missile-A", "max_range_km": 150.0, "quantity": 16},
                    {"platform_id": "BP01", "equip_id": "BM04", "equip_name": "CIWS-B", "max_range_km": 5.0, "quantity": 2},
                ],
            }
        )
        res = mgr.ingest_observation("ST-1", "Relational DB", "SELECT ...", payload)
        assert res["parse_status"] == "success"
        assert res["gap_ids"] == []
        mounts = [
            ev for ev in mgr.working_memory.evidence_memory.values()
            if ev.subject == "BP01" and ev.predicate == "mounts_equipment"
        ]
        assert {ev.value for ev in mounts} == {"BM17", "BM04"}
        assert all(ev.status == EvidenceStatus.VALID for ev in mounts)

    def test_multi_edge_graph_and_cypher_aliases_have_no_false_conflict(self) -> None:
        mgr = MemoryManager()
        mgr.initialize("Check multi-edge topology and p.id/l.id deployment")
        payload = json.dumps(
            {
                "row_count": 3,
                "rows": [
                    {"p.id": "BP01", "l.id": "LOC-B3"},
                    {"l.id": "LOC-B3", "other_loc": "LOC-R1", "env_type": "THREAT_ZONE", "env_props": {"target": "主动雷达"}},
                    {"l.id": "LOC-B3", "other_loc": "LOC-R2", "env_type": "LOS_BLOCKED", "env_props": {"max_alt": 2400}},
                ],
            },
            ensure_ascii=False,
        )
        res = mgr.ingest_observation("ST-1", "Graph DB", "MATCH ...", payload)
        assert res["parse_status"] == "success"
        assert res["gap_ids"] == []
        assert any(
            ev.subject == "BP01" and ev.predicate == "DEPLOYED_AT" and ev.value == "LOC-B3" and ev.scope == "global"
            for ev in mgr.working_memory.evidence_memory.values()
        )
        edges = [
            ev for ev in mgr.working_memory.evidence_memory.values()
            if ev.subject == "LOC-B3" and ev.predicate in ("THREAT_ZONE", "LOS_BLOCKED")
        ]
        assert len(edges) == 2
        assert all(ev.status == EvidenceStatus.VALID for ev in edges)

    def test_real_v3_scenario_observation_lookup_multi_source_and_quality(self) -> None:
        from zh_terms import translate_obj

        runtime_path = (
            PROJECT_ROOT
            / "MPlanRAG_Decision_Dataset_V3.0"
            / "dataset"
            / "scenarios"
            / "SCN_000005"
            / "runtime_state.json"
        )
        assert runtime_path.is_file()
        runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
        # Pick two arrived reports for TRK-SCN_000005-W01 and simulate zh_terms translation
        reports = [
            row for row in runtime["observations"]
            if row.get("track_id") == "TRK-SCN_000005-W01"
        ][:2]
        assert len(reports) == 2
        # Make second report low quality to verify PENDING_VERIFY status handling
        reports[1] = dict(reports[1], report_quality="无效")

        payload = translate_obj(
            {
                "track_id": "TRK-SCN_000005-W01",
                "as_of_s": 4000,
                "arrived_report_count": len(reports),
                "arrived_reports": reports,
                "note": "raw",
            }
        )
        mgr = MemoryManager()
        mgr.initialize("Verify SCN_000005 W01 reports")
        res = mgr.ingest_observation(
            "ST-1",
            "scenario.observation_lookup",
            "track_id=TRK-SCN_000005-W01 as_of_s=4000",
            json.dumps(payload, ensure_ascii=False),
        )
        assert res["parse_status"] == "success"
        # Different sensor timestamps (3152 vs 3485) + separated report_obs_id metadata => NO false conflicts!
        assert not any(g.gap_type == GapType.CONFLICT for g in mgr.working_memory.gap_memory.values())

        claims_t1 = [
            ev for ev in mgr.working_memory.evidence_memory.values()
            if ev.subject == "TRK-SCN_000005-W01" and ev.timestamp == str(reports[0]["observed_at_s"])
        ]
        claims_t2 = [
            ev for ev in mgr.working_memory.evidence_memory.values()
            if ev.subject == "TRK-SCN_000005-W01" and ev.timestamp == str(reports[1]["observed_at_s"])
        ]
        assert claims_t1 and all(ev.status == EvidenceStatus.VALID for ev in claims_t1)
        assert claims_t2 and all(ev.status == EvidenceStatus.PENDING_VERIFY for ev in claims_t2)
        obs_meta = [
            ev for ev in mgr.working_memory.evidence_memory.values()
            if ev.subject == reports[0]["observation_id"] and ev.predicate == "observes_track"
        ]
        assert len(obs_meta) == 1 and obs_meta[0].value == "TRK-SCN_000005-W01"

    def test_rules_lookup_precision_line_and_source_status_zh_normalization(self) -> None:
        mgr = MemoryManager()
        mgr.initialize("Check rules precision & source status")

        rules_text = (
            "规则集：DOMINO-Benchmark-v3.0\n"
            "- R3（硬性约束）：拦截资源必须声明非空 preferred_targets。\n"
            "排序字段定义：射程适配分（range_fit）=1 - abs(max_range_km - distance_km) / max(max_range_km, 1.0)；四舍五入 6 位。"
        )
        r_rules = mgr.ingest_observation("ST-1", "rules.lookup", "R3", rules_text)
        assert r_rules["parse_status"] == "success"
        assert any(
            ev.subject == "precision_policy" and ev.predicate == "ranking_formula"
            for ev in mgr.working_memory.evidence_memory.values()
        )

        from zh_terms import translate_obj

        status_payload = translate_obj(
            {
                "as_of_s": 8700,
                "infrastructure_sources": [{"source": "mysql", "status": "可用", "active_intervals": []}],
            }
        )
        r_src = mgr.ingest_observation(
            "ST-1",
            "scenario.source_status_lookup",
            "source_id=mysql",
            json.dumps(status_payload, ensure_ascii=False),
        )
        assert r_src["parse_status"] == "success"
        mysql_status = [
            ev for ev in mgr.working_memory.evidence_memory.values()
            if ev.subject == "mysql" and ev.predicate == "status"
        ]
        assert len(mysql_status) == 1 and mysql_status[0].value == "可用"

    def test_soft_tool_errors_truncation_not_found_and_self_thinking(self) -> None:
        mgr = MemoryManager()
        mgr.initialize("Check soft errors, truncation, not-found, and Self thinking")

        # 1. Self thinking returns "" -> SKIPPED, no evidence, no gap
        st_res = mgr.ingest_observation("ST-1", "Self thinking", "Compare ranges", "")
        assert st_res["parse_status"] == "skipped"
        assert st_res["evidence_ids"] == []
        assert st_res["gap_ids"] == []

        # 2. Soft error strings returned by SQL/Neo4j/scenario_tools
        for tool, msg in (
            ("Relational DB", "Error: (1146, \"Table 'mdqa.bad' doesn't exist\")"),
            ("Graph DB", "Error: CypherSyntaxError at line 1"),
            ("scenario.observation_lookup", "当前题目未绑定演训场景，无法查询观测。"),
            ("Relational DB", "{\"rows\": []}\n...（返回结果过长已截断，请使用 WHERE / LIMIT 缩小范围后重新查询）"),
        ):
            r = mgr.ingest_observation("ST-1", tool, "query", msg)
            assert r["parse_status"] == "failed"
            gap = mgr.working_memory.gap_memory[r["gap_ids"][0]]
            assert gap.gap_type == GapType.TOOL_FAILED
            assert gap.status == GapStatus.RETRYABLE

        assert len(mgr.execution_log.exceptions) == 4

        # 3. Soft not-found strings from scenario_tools -> NOT_FOUND / UNRESOLVABLE
        for tool, msg in (
            ("rules.lookup", "未找到规则：R99"),
            ("scenario.source_status_lookup", "未找到数据源：S-Z（可选 S-A/B/C 或 mysql/neo4j/rules）"),
        ):
            r = mgr.ingest_observation("ST-1", tool, "q", msg)
            assert r["parse_status"] == "empty"
            gap = mgr.working_memory.gap_memory[r["gap_ids"][0]]
            assert gap.gap_type == GapType.NOT_FOUND
            assert gap.status == GapStatus.UNRESOLVABLE


# ---------------------------------------------------------------------------
# 10. Unified src/tools Package & End-to-End Real Tool -> MemoryManager Tests
# ---------------------------------------------------------------------------


class TestToolsPackage:
    def test_tools_package_and_legacy_shim_compatibility(self) -> None:
        import scenario_tools as legacy_st
        import tools as tools_pkg
        from tools import (
            DEFAULT_DATASET_ROOT,
            cap_tool_output,
            fake_tool,
            rules_lookup,
            scenario_observation_lookup,
            scenario_source_status_lookup,
            should_use_scenario_tools,
        )

        assert DEFAULT_DATASET_ROOT == PROJECT_ROOT / "MPlanRAG_Decision_Dataset_V2.4" / "dataset"
        assert legacy_st.scenario_observation_lookup is scenario_observation_lookup
        assert legacy_st.scenario_source_status_lookup is scenario_source_status_lookup
        assert legacy_st.rules_lookup is rules_lookup
        assert legacy_st.DEFAULT_DATASET_ROOT == DEFAULT_DATASET_ROOT
        assert fake_tool("any") == ""
        assert should_use_scenario_tools({"scenario_id": "SCN_000005", "level": "L3"}, "L3") is True
        assert should_use_scenario_tools({"scenario_id": "", "level": "L3"}, "L3") is False
        assert hasattr(tools_pkg, "build_all_tools")
        assert hasattr(tools_pkg, "build_db_tools")

        capped = cap_tool_output(lambda _q: "line1\n" + ("x" * 60), max_chars=25)
        truncated = capped("SELECT *")
        assert "返回结果过长已截断" in truncated

        mgr = MemoryManager()
        mgr.initialize("Truncation check")
        res = mgr.ingest_observation("ST-1", "Relational DB", "SELECT *", truncated)
        assert res["parse_status"] == "failed"
        assert mgr.working_memory.gap_memory[res["gap_ids"][0]].gap_type == GapType.TOOL_FAILED

    def test_end_to_end_real_scenario_tools_into_memory_manager(self) -> None:
        from tools import (
            reset_scenario_context,
            rules_lookup,
            scenario_observation_lookup,
            scenario_source_status_lookup,
            set_scenario_context,
        )

        dataset_root = PROJECT_ROOT / "MPlanRAG_Decision_Dataset_V3.0" / "dataset"
        assert dataset_root.is_dir()

        mgr = MemoryManager()
        mgr.initialize("Assess SCN_000005 track TRK-SCN_000005-W01 under L3 rules")

        token = set_scenario_context(
            scenario_id="SCN_000005",
            as_of_s=4000,
            level="L3",
            dataset_root=dataset_root,
            track_id="TRK-SCN_000005-W01",
        )
        try:
            obs_raw = scenario_observation_lookup("")
            src_raw = scenario_source_status_lookup("")
            rules_raw = rules_lookup("D_SOURCE,R3")
        finally:
            reset_scenario_context(token)

        r1 = mgr.ingest_observation("ST-1", "scenario.observation_lookup", "", obs_raw)
        r2 = mgr.ingest_observation("ST-1", "scenario.source_status_lookup", "", src_raw)
        r3 = mgr.ingest_observation("ST-1", "rules.lookup", "D_SOURCE,R3", rules_raw)

        assert r1["parse_status"] == "success" and len(r1["evidence_ids"]) > 0
        assert r2["parse_status"] == "success" and len(r2["evidence_ids"]) > 0
        assert r3["parse_status"] == "success" and len(r3["evidence_ids"]) > 0
        assert not any(
            g.gap_type == GapType.CONFLICT for g in mgr.working_memory.gap_memory.values()
        )
        assert any(
            ev.subject == "R3" and ev.predicate == "rule_text" and ev.timestamp is None
            for ev in mgr.working_memory.evidence_memory.values()
        )
        assert any(
            ev.subject == "mysql" and ev.predicate == "status" and ev.timestamp == "4000"
            for ev in mgr.working_memory.evidence_memory.values()
        )
