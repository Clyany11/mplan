# -*- coding: utf-8 -*-
"""面向MPlanRAG的只读场景观测工具适配器。"""
from __future__ import annotations
import json
from pathlib import Path
from src.observation_store import lookup, lookup_source_status

class ScenarioObservationTool:
    def __init__(self, scenario_path):
        self.scenario_path=Path(scenario_path)
        self.scenario=json.loads(self.scenario_path.read_text(encoding="utf-8"))
        self.query_trace=[]

    def observation_lookup(self, track_id: str, as_of_s: int):
        result=lookup(self.scenario,track_id,int(as_of_s))
        self.query_trace.append({
            "tool":"scenario.observation_lookup",
            "args":{"track_id":track_id},
            "as_of_s":int(as_of_s),
            "status":"OK",
            "result_count":len(result["eligible_reports"])
        })
        return result

    def source_status_lookup(self, source_id: str, as_of_s: int):
        result=lookup_source_status(self.scenario,source_id,int(as_of_s))
        self.query_trace.append({
            "tool":"scenario.source_status_lookup",
            "args":{"source_id":source_id},
            "as_of_s":int(as_of_s),
            "status":"OK"
        })
        return result

    def get_trace(self):
        return list(self.query_trace)
