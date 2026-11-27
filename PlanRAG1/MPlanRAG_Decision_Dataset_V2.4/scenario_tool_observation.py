# -*- coding: utf-8 -*-
"""面向 MPlanRAG V2.4 的只读场景观测工具适配器（去包办，仅从 runtime_state 读取）。"""
from __future__ import annotations

import json
from pathlib import Path

from src.observation_store import lookup_raw_observations, lookup_source_status


class ScenarioObservationTool:
    def __init__(self, runtime_path):
        if isinstance(runtime_path, dict):
            self.runtime_path = None
            self.runtime_state = runtime_path
        else:
            self.runtime_path = Path(runtime_path)
            self.runtime_state = json.loads(self.runtime_path.read_text(encoding="utf-8"))
        self.query_trace = []

    def observation_lookup(self, track_id: str, as_of_s: int) -> dict:
        result = lookup_raw_observations(self.runtime_state, track_id, int(as_of_s))
        self.query_trace.append({
            "tool": "scenario.observation_lookup",
            "args": {"track_id": track_id},
            "as_of_s": int(as_of_s),
            "status": "OK",
            "result_count": len(result["arrived_reports"]),
        })
        return result

    def source_status_lookup(self, source_id: str, as_of_s: int) -> dict:
        result = lookup_source_status(self.runtime_state, source_id, int(as_of_s))
        self.query_trace.append({
            "tool": "scenario.source_status_lookup",
            "args": {"source_id": source_id},
            "as_of_s": int(as_of_s),
            "status": "OK",
        })
        return result

    def get_trace(self):
        return list(self.query_trace)
