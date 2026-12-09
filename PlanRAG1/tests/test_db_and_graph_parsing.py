"""Generic unit tests for SQL '%' escaping, Graph DB adapter parsing, and MemoryManager diagnostics."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from agents import (  # noqa: E402
    MockLLMClient,
    MultiAgentOrchestrator,
    ToolSpec,
)
from memory import (  # noqa: E402
    EvidenceStatus,
    ExtractionStatus,
    GapStatus,
    GapType,
    MemoryManager,
    ObservationAdapter,
    ObservationRecord,
    ParseStatus,
    ToolExecutionStatus,
)
from utils.sql_database import SQLDatabase  # noqa: E402


# ---------------------------------------------------------------------------
# 1. SQL '%' Wildcard & String Formatting Tests
# ---------------------------------------------------------------------------


def test_sql_database_query_handles_percent_wildcards_colons_and_params() -> None:
    # A. Real SQLite in-memory database checks
    sqlite_engine = create_engine("sqlite:///:memory:")
    with sqlite_engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE entities (entity_id TEXT PRIMARY KEY, name TEXT, notes TEXT)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO entities VALUES "
                "('E-01', 'Alpha-突防-01', 'tag:alpha'), "
                "('E-02', 'Beta-02', 'time:12:30:00')"
            )
        )

    db = SQLDatabase(sqlite_engine, sample_rows_in_table_info=0)

    like_out = json.loads(
        db.query("SELECT entity_id, name FROM entities WHERE name LIKE '%突防%'")
    )
    assert like_out["row_count"] == 1
    assert like_out["rows"] == [{"entity_id": "E-01", "name": "Alpha-突防-01"}]

    colon_out = json.loads(
        db.query(
            "SELECT entity_id, notes FROM entities WHERE notes = 'time:12:30:00' AND name LIKE '%Beta%'"
        )
    )
    assert colon_out["row_count"] == 1
    assert colon_out["rows"] == [{"entity_id": "E-02", "notes": "time:12:30:00"}]

    mod_out = json.loads(db.query("SELECT 10 % 3 AS remainder"))
    assert mod_out["rows"] == [{"remainder": 1}]

    param_out = json.loads(
        db.query(
            "SELECT entity_id, name FROM entities WHERE entity_id = :eid",
            params={"eid": "E-02"},
        )
    )
    assert param_out["rows"] == [{"entity_id": "E-02", "name": "Beta-02"}]

    # B. Mocked mysql+pymysql (paramstyle='pyformat') reproducing Cursor.mogrify behavior
    cursor_calls: List[Any] = []

    class FakePyMySQLCursor:
        description = [
            ("entity_id", 253, None, None, None, None, True),
            ("name", 253, None, None, None, None, True),
        ]
        rowcount = 1

        def execute(self, query: str, args: Any = None) -> int:
            cursor_calls.append((query, args))
            # PyMySQL executes `query % args` whenever `args is not None`
            # (SQLAlchemy passes `{}` for pyformat statements with no params).
            if args is not None:
                query = query % args
            return 1

        def fetchone(self):
            return ("REPEATABLE-READ",)

        def fetchall(self):
            return [("E-01", "Alpha-突防-01")]

        def close(self) -> None:
            pass

    class FakePyMySQLConn:
        def cursor(self) -> FakePyMySQLCursor:
            return FakePyMySQLCursor()

        def character_set_name(self) -> str:
            return "utf8mb4"

        def autocommit(self, _val: bool) -> None:
            pass

        def commit(self) -> None:
            pass

        def rollback(self) -> None:
            pass

        def close(self) -> None:
            pass

    class FakePyMySQLDBAPI:
        paramstyle = "pyformat"
        Error = Exception
        DatabaseError = Exception
        InterfaceError = Exception
        OperationalError = Exception
        ProgrammingError = Exception
        IntegrityError = Exception
        InternalError = Exception
        DataError = Exception
        NotSupportedError = Exception
        Binary = bytes

        def connect(self, *_a: Any, **_kw: Any) -> FakePyMySQLConn:
            return FakePyMySQLConn()

    mysql_mock_engine = create_engine(
        "mysql+pymysql://",
        creator=FakePyMySQLConn,
        module=FakePyMySQLDBAPI(),
        poolclass=StaticPool,
    )
    mysql_mock_engine.dialect.server_version_info = (8, 0, 32)
    mysql_mock_engine.dialect._get_server_version_info = lambda _c: (8, 0, 32)
    mysql_mock_engine.dialect._get_default_schema_name = lambda _c: "testdb"
    mysql_mock_engine.dialect._detect_charset = lambda _c: "utf8mb4"
    mysql_mock_engine.dialect._detect_casing = lambda _c: 0
    mysql_mock_engine.dialect._detect_ansiquotes = lambda _c: None
    mysql_mock_engine.dialect._detect_sql_mode = lambda _c: None

    sql_with_percent = "SELECT entity_id, name FROM entities WHERE name LIKE '%突防%'"

    # Direct raw string through exec_driver_sql reproduces exact PyMySQL error
    with mysql_mock_engine.begin() as conn:
        with pytest.raises(Exception, match="unsupported format character"):
            conn.exec_driver_sql(sql_with_percent)

    # SQLDatabase.query() uses TextClause so dialect escapes '%' -> '%%' cleanly
    mysql_db = SQLDatabase(
        mysql_mock_engine,
        custom_table_info={},
        sample_rows_in_table_info=0,
    )
    cursor_calls.clear()
    raw_res = mysql_db.query(sql_with_percent)
    parsed_res = json.loads(raw_res)
    assert parsed_res["row_count"] == 1
    assert parsed_res["rows"] == [{"entity_id": "E-01", "name": "Alpha-突防-01"}]
    assert any("LIKE '%%突防%%'" in call_sql for call_sql, _ in cursor_calls)


# ---------------------------------------------------------------------------
# 2-5. Graph DB Parsing: Single-Field, Multi-Field, Multi-Row, Aliases/Null/List/Nested
# ---------------------------------------------------------------------------


def _graph_envelope(query: str, rows: List[Dict[str, Any]]) -> str:
    cols = list(rows[0].keys()) if rows else []
    return json.dumps(
        {
            "query": query,
            "row_count": len(rows),
            "columns": cols,
            "rows": rows,
            "table_markdown": "| mock |\n| --- |",
        },
        ensure_ascii=False,
    )


def test_graph_db_single_row_single_field_returns() -> None:
    mgr = MemoryManager()
    mgr.initialize("Single-row single-field graph test")

    # 2a. Single ID anchor column
    payload_id = _graph_envelope(
        "MATCH (n) RETURN n.id LIMIT 1",
        [{"n.id": "NODE-01"}],
    )
    res1 = mgr.ingest_observation("ST-1", "Graph DB", "MATCH ...", payload_id)
    assert res1["tool_execution_status"] == "success"
    assert res1["parse_status"] == "success"
    assert res1["extraction_status"] == "extracted"
    assert res1["gap_ids"] == []
    assert len(res1["evidence_ids"]) == 1
    ev1 = mgr.working_memory.evidence_memory[res1["evidence_ids"][0]]
    assert ev1.subject == "NODE-01"
    assert ev1.predicate == "n.id"
    assert ev1.value == "NODE-01"

    # 2b. Single scalar/aggregate column without ID
    payload_count = _graph_envelope(
        "MATCH (n) RETURN count(n) AS total_count",
        [{"total_count": 7}],
    )
    res2 = mgr.ingest_observation("ST-1", "Graph DB", "MATCH count", payload_count)
    assert res2["extraction_status"] == "extracted"
    assert len(res2["evidence_ids"]) == 1
    ev2 = mgr.working_memory.evidence_memory[res2["evidence_ids"][0]]
    assert ev2.predicate == "total_count"
    assert ev2.value == 7

    # Metadata keys from envelope MUST NOT become EvidenceItems
    preds = {ev.predicate for ev in mgr.working_memory.evidence_memory.values()}
    assert preds.isdisjoint({"query", "row_count", "columns", "table_markdown"})


def test_graph_db_single_row_multi_field_and_multi_row_returns() -> None:
    mgr = MemoryManager()
    mgr.initialize("Single-row multi-field & multi-row graph test")

    # 3. Single-row multi-field with aliased anchor (loc_id)
    single_row_payload = _graph_envelope(
        "MATCH (l:Node {id:'LOC-01'}) RETURN l.id AS loc_id, l.name AS loc_name, l.type AS loc_type, l.lat AS lat, l.lon AS lon",
        [
            {
                "loc_id": "LOC-01",
                "loc_name": "Site-Alpha",
                "loc_type": "island",
                "lat": 20.5,
                "lon": 122.1,
            }
        ],
    )
    r_single = mgr.ingest_observation("ST-1", "Graph DB", "q1", single_row_payload)
    assert r_single["extraction_status"] == "extracted"
    assert r_single["gap_ids"] == []
    assert len(r_single["evidence_ids"]) == 4
    single_evs = [mgr.working_memory.evidence_memory[eid] for eid in r_single["evidence_ids"]]
    assert all(ev.subject == "LOC-01" for ev in single_evs)
    assert {ev.predicate for ev in single_evs} == {"loc_name", "loc_type", "lat", "lon"}

    # 4. Multi-row return (both distinct entities and multiple rows sharing same entity)
    multi_row_payload = _graph_envelope(
        "MATCH (n:Node)-[:HAS_TAG]->(t) RETURN n.id, t.code",
        [
            {"n.id": "NODE-A", "tag": "T-1"},
            {"n.id": "NODE-A", "tag": "T-2"},
            {"n.id": "NODE-B", "tag": "T-3"},
        ],
    )
    r_multi = mgr.ingest_observation("ST-2", "Graph DB", "q2", multi_row_payload)
    assert r_multi["extraction_status"] == "extracted"
    assert r_multi["gap_ids"] == []
    assert len(r_multi["evidence_ids"]) == 3
    assert not any(
        g.gap_type == GapType.CONFLICT for g in mgr.working_memory.gap_memory.values()
    )


def test_graph_db_aliases_nulls_lists_and_nested_properties() -> None:
    mgr = MemoryManager()
    mgr.initialize("Aliased, null, list, and nested graph results test")

    payload = _graph_envelope(
        "MATCH ... RETURN ...",
        [
            {
                "src_node_id": "N-01",
                "src_node_name": "Origin-Node",
                "src_loc_id": "L-01",
                "src_loc_name": "Zone-North",
                "dst_node_id": "N-02",
                "dst_node_name": "Target-Node",
                "dst_loc_id": "L-02",
                "dst_loc_name": "Zone-South",
                "distance_km": 124.5,
                "optional_note": None,
                "empty_tags": [],
                "active_tags": ["fast", "relay"],
                "coord": {"type": "point", "srid": 4326, "x": 120.2, "y": 21.4},
                "extra": {"layer": {"tier": 2}},
            }
        ],
    )
    res = mgr.ingest_observation("ST-1", "Graph DB", "MATCH ...", payload)
    assert res["parse_status"] == "success"
    assert res["extraction_status"] == "extracted"
    assert res["gap_ids"] == []

    evs = [mgr.working_memory.evidence_memory[eid] for eid in res["evidence_ids"]]
    by_subj_pred = {(ev.subject, ev.predicate): ev.value for ev in evs}

    assert by_subj_pred[("N-01", "name")] == "Origin-Node"
    assert by_subj_pred[("L-01", "name")] == "Zone-North"
    assert by_subj_pred[("N-02", "name")] == "Target-Node"
    assert by_subj_pred[("L-02", "name")] == "Zone-South"
    comp = "N-01<->L-01<->N-02<->L-02"
    assert by_subj_pred[(comp, "distance_km")] == 124.5
    assert by_subj_pred[(comp, "active_tags")] == ["fast", "relay"]
    assert by_subj_pred[(comp, "coord.x")] == 120.2
    assert by_subj_pred[(comp, "extra.layer.tier")] == 2
    assert all(pred not in ("optional_note", "empty_tags", "query", "row_count") for _, pred in by_subj_pred)


# ---------------------------------------------------------------------------
# 6, 7, 9. Empty, Invalid JSON, No-Evidence, Tool-Error & Write-Failed States
# ---------------------------------------------------------------------------


def test_execution_parse_and_extraction_status_distinction_and_diagnostics() -> None:
    mgr = MemoryManager()
    mgr.initialize("Status classification & 9-field diagnostics test")

    # State 1: tool_failed
    r_tool_err = mgr.ingest_observation(
        "ST-1", "Graph DB", "MATCH bad", "", error="Neo4jServiceUnavailable"
    )
    assert r_tool_err["tool_execution_status"] == ToolExecutionStatus.FAILED.value
    assert r_tool_err["parse_status"] == ParseStatus.FAILED.value
    assert r_tool_err["extraction_status"] == ExtractionStatus.TOOL_FAILED.value
    assert r_tool_err["adapter_name"] == "GraphQueryAdapter"
    assert r_tool_err["error_type"] == "ToolExecutionError"
    assert "Neo4jServiceUnavailable" in r_tool_err["error_message"]

    # State 2: empty (both Graph DB empty envelope and raw empty strings/None)
    empty_gdb = _graph_envelope("MATCH (x) RETURN x", [])
    for raw_empty in (empty_gdb, [], "", None):
        r_empty = mgr.ingest_observation("ST-1", "Graph DB", "MATCH empty", raw_empty)
        assert r_empty["tool_execution_status"] == ToolExecutionStatus.SUCCESS.value
        assert r_empty["parse_status"] == ParseStatus.EMPTY.value
        assert r_empty["extraction_status"] == ExtractionStatus.EMPTY.value
        assert r_empty["error_type"] is None
        gap = mgr.working_memory.gap_memory[r_empty["gap_ids"][0]]
        assert gap.gap_type == GapType.NOT_FOUND
        assert gap.status == GapStatus.UNRESOLVABLE

    # State 3: parse_failed (invalid JSON, non-JSON string, missing 'rows' envelope)
    for bad_raw, expected_err_type in (
        ("{bad json", "JSONDecodeError"),
        ("unexpected plain text", "InvalidFormatError"),
        (json.dumps({"query": "MATCH (n)", "foo": "bar"}), "InvalidEnvelopeError"),
    ):
        r_bad = mgr.ingest_observation("ST-1", "Graph DB", "MATCH bad", bad_raw)
        assert r_bad["tool_execution_status"] == ToolExecutionStatus.SUCCESS.value
        assert r_bad["parse_status"] == ParseStatus.FAILED.value
        assert r_bad["extraction_status"] == ExtractionStatus.PARSE_FAILED.value
        assert r_bad["adapter_name"] == "GraphQueryAdapter"
        assert r_bad["raw_output_type"] == "str"
        assert r_bad["error_type"] == expected_err_type
        assert r_bad["error_message"]
        stored_rec = mgr.get_raw_observation(r_bad["observation_id"])
        assert stored_rec is not None
        assert stored_rec.observation == bad_raw
        assert stored_rec.extraction_status == ExtractionStatus.PARSE_FAILED.value
        assert stored_rec.error_type == expected_err_type

    # Defensive unwrap for accidental double-serialized JSON envelope
    double_encoded = json.dumps(_graph_envelope("MATCH (n) RETURN n.id", [{"n.id": "N-99"}]))
    r_double = mgr.ingest_observation("ST-1", "Graph DB", "MATCH double", double_encoded)
    assert r_double["extraction_status"] == ExtractionStatus.EXTRACTED.value
    assert len(r_double["evidence_ids"]) == 1

    # State 4: parsed cleanly, but 0 extractable evidence items (all-null row)
    all_null_payload = _graph_envelope("MATCH (n) RETURN n.a, n.b", [{"a": None, "b": None}])
    r_no_ev = mgr.ingest_observation("ST-1", "Graph DB", "MATCH nulls", all_null_payload)
    assert r_no_ev["tool_execution_status"] == ToolExecutionStatus.SUCCESS.value
    assert r_no_ev["parse_status"] == ParseStatus.SUCCESS.value
    assert r_no_ev["extraction_status"] == ExtractionStatus.NO_EVIDENCE.value
    assert r_no_ev["error_type"] == "NoExtractableEvidence"
    assert mgr.execution_log.exceptions[-1].stage == "evidence_extraction"
    assert mgr.execution_log.exceptions[-1].details["extraction_status"] == "no_evidence"

    # State 5 (error branch): write_failed (adapter yields malformed candidate)
    class BrokenCandidateAdapter(ObservationAdapter):
        def can_handle(self, record: ObservationRecord) -> bool:
            return record.tool_name == "BrokenTool"

        def parse(self, record: ObservationRecord) -> List[Dict[str, Any]]:
            # Missing required 'subject' triggers KeyError in _ingest_fact
            return [{"predicate": "metric", "value": 42, "source": "BrokenTool"}]

    mgr_write = MemoryManager(adapters=[BrokenCandidateAdapter()])
    mgr_write.initialize("Write failure diagnostic test")
    r_wf = mgr_write.ingest_observation("ST-1", "BrokenTool", "read", '{"ok": 1}')
    assert r_wf["tool_execution_status"] == ToolExecutionStatus.SUCCESS.value
    assert r_wf["parse_status"] == ParseStatus.SUCCESS.value
    assert r_wf["extraction_status"] == ExtractionStatus.WRITE_FAILED.value
    assert r_wf["adapter_name"] == "BrokenCandidateAdapter"
    assert r_wf["error_type"] == "KeyError"
    assert mgr_write.execution_log.exceptions[-1].stage == "memory_write"
    assert mgr_write.working_memory.gap_memory[r_wf["gap_ids"][0]].status == GapStatus.OPEN


# ---------------------------------------------------------------------------
# 8. Full Raw Observation vs Truncated Display Preview
# ---------------------------------------------------------------------------


def test_orchestrator_parses_full_observation_while_preview_is_truncated() -> None:
    padding = "X" * 1700
    full_payload = _graph_envelope(
        "MATCH (n:Node) RETURN n.id, n.desc",
        [
            {"n.id": "NODE-FIRST", "n.desc": padding},
            {"n.id": "NODE-TAIL", "n.desc": "tail-fact-past-preview-limit"},
        ],
    )
    assert len(full_payload) > 1800

    def handler(messages: List[Dict[str, str]], _idx: int) -> Any:
        sys_p = messages[0]["content"]
        if "Planner" in sys_p:
            return {
                "goal": "Read large graph payload",
                "subtasks": [{"subtask_id": "ST-1", "description": "Query Graph DB"}],
            }
        if "Executor" in sys_p:
            return {
                "thought": "Run Graph DB query",
                "action_type": "tool_call",
                "tool_name": "Graph DB",
                "action_input": "MATCH (n:Node) RETURN n.id, n.desc",
            }
        if "Evaluator" in sys_p:
            return {
                "decision": "finish",
                "ready_to_decide": True,
                "summary": "Extracted both NODE-FIRST and NODE-TAIL",
                "subtask_updates": [{"subtask_id": "ST-1", "status": "done"}],
                "final_answer": "Verified NODE-TAIL after preview boundary.",
            }
        raise AssertionError("Unexpected prompt")

    events: List[Dict[str, Any]] = []
    orch = MultiAgentOrchestrator(
        llm_client=MockLLMClient(handler=handler),
        tools=[ToolSpec("Graph DB", "Neo4j query", lambda _q: full_payload)],
    )
    res = orch.run("Check NODE-TAIL", on_event=events.append)

    assert res.status == "completed"
    # MemoryManager must have parsed the FULL payload including NODE-TAIL past char 1500
    evs = orch.memory.working_memory.evidence_memory.values()
    assert any(
        ev.subject == "NODE-TAIL" and ev.value == "tail-fact-past-preview-limit"
        for ev in evs
    )
    raw_rec = orch.memory.get_raw_observation("obs-0001")
    assert raw_rec is not None
    assert raw_rec.observation == full_payload
    assert len(raw_rec.observation) > 1800

    # UI observation event preview stays bounded while carrying diagnostic statuses
    obs_events = [e for e in events if e.get("type") == "observation"]
    assert len(obs_events) == 1
    obs_ev = obs_events[0]
    assert obs_ev["tool_execution_status"] == "success"
    assert obs_ev["extraction_status"] == "extracted"
    assert "tail-fact-past-preview-limit" not in obs_ev["summary"]
    assert len(obs_ev["summary"]) <= 1700
