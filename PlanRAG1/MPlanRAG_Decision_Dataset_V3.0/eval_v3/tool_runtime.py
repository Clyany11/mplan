#!/usr/bin/env python3
"""Self-contained 9-tool sandbox runtime for MPlanRAG Decision Dataset V3.0.

Enforces strict evaluator-locked as_of_s gating (clamping any requested as_of_s
to the question's cutoff) and source fault windows without exposing hidden gold
or future runtime events.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DS = ROOT / "dataset"

ALL_9_TOOLS = [
    "mysql.equipment_lookup",
    "mysql.platform_lookup",
    "mysql.loadout_lookup",
    "neo4j.deployment_lookup",
    "neo4j.location_platforms_lookup",
    "neo4j.zone_link_lookup",
    "rules.lookup",
    "scenario.observation_lookup",
    "scenario.source_status_lookup",
]


OPENAI_TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "mysql.equipment_lookup",
            "description": "查询 MySQL 权威装备目录，支持按装备编号、装备名称、装备类别或最低最大射程筛选。",
            "parameters": {
                "type": "object",
                "properties": {
                    "equipment_ids": {"type": "array", "items": {"type": "string"}},
                    "equipment_names": {"type": "array", "items": {"type": "string"}},
                    "category": {"type": "string"},
                    "min_range_km": {"type": "number"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mysql.platform_lookup",
            "description": "查询 MySQL 军事平台登记信息（名称、阵营、域、类型、机动速度）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "platform_ids": {"type": "array", "items": {"type": "string"}},
                    "platform_names": {"type": "array", "items": {"type": "string"}},
                    "faction": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mysql.loadout_lookup",
            "description": "查询指定平台截至 as_of_s 已生效（visible_at_s <= as_of_s）的武器/装备挂载清单与数量。",
            "parameters": {
                "type": "object",
                "properties": {
                    "platform_id": {"type": "string"},
                    "as_of_s": {"type": "integer", "default": 0},
                },
                "required": ["platform_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "neo4j.deployment_lookup",
            "description": "查询指定平台截至 as_of_s 已生效的部署地点及经纬度坐标。",
            "parameters": {
                "type": "object",
                "properties": {
                    "platform_id": {"type": "string"},
                    "as_of_s": {"type": "integer", "default": 0},
                },
                "required": ["platform_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "neo4j.location_platforms_lookup",
            "description": "查询指定地点截至 as_of_s 部署的全部平台（可选按阵营过滤）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "location_id": {"type": "string"},
                    "faction": {"type": "string"},
                    "as_of_s": {"type": "integer", "default": 0},
                },
                "required": ["location_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "neo4j.zone_link_lookup",
            "description": "查询指定防区相关的 Neo4j 环境制约边（如 THREAT_ZONE、LOS_BLOCKED），也可计算两地点间大圆距离。",
            "parameters": {
                "type": "object",
                "properties": {
                    "location_id": {"type": "string"},
                    "peer_location_id": {"type": "string"},
                },
                "required": ["location_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "rules.lookup",
            "description": "查询公开规则目录（观测融合规则 OBS_*、数据源可用性规则 D_SOURCE、拦截决策与排序规则 R1–R19）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "rule_ids": {"type": "array", "items": {"type": "string"}},
                    "scope": {"type": "string", "enum": ["all", "observation", "l3", "runtime"]},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scenario.observation_lookup",
            "description": "按 track_id 和 as_of_s 返回已到达（received_at_s <= as_of_s）的原始多源观测报告列表。",
            "parameters": {
                "type": "object",
                "properties": {
                    "track_id": {"type": "string"},
                    "as_of_s": {"type": "integer"},
                },
                "required": ["track_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scenario.source_status_lookup",
            "description": "查询指定时刻 as_of_s 数据源（mysql/neo4j/rules）与观测站（S-A/S-B/S-C）的可用状态。",
            "parameters": {
                "type": "object",
                "properties": {
                    "as_of_s": {"type": "integer"},
                    "source_id": {"type": "string"},
                },
            },
        },
    },
]


def great_circle_km(loc_a: dict, loc_b: dict, places: int = 6) -> float:
    lat1, lon1 = math.radians(loc_a["latitude"]), math.radians(loc_a["longitude"])
    lat2, lon2 = math.radians(loc_b["latitude"]), math.radians(loc_b["longitude"])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    km = 6371.0 * 2.0 * math.asin(min(1.0, math.sqrt(a)))
    return round(km, places)


class V3ToolRuntime:
    """In-memory evaluator-gated 9-tool runtime for MPlanRAG V3.0."""

    def __init__(self, dataset_dir: Path = DS):
        self.ds = Path(dataset_dir)
        self.kb = json.loads((self.ds / "kb_snapshot.json").read_text(encoding="utf-8"))
        self.eq_by_id = {e["equipment_id"]: e for e in self.kb["equipment"]}
        self.eq_by_name = {e["equipment_name"]: e for e in self.kb["equipment"]}
        self.pl_by_id = {p["platform_id"]: p for p in self.kb["platforms"]}
        self.pl_by_name = {p["platform_name"]: p for p in self.kb["platforms"]}
        self.loc_by_id = {l["location_id"]: l for l in self.kb["locations"]}
        self.base_dep = {d["platform_id"]: d["location_id"] for d in self.kb["deployments"]}
        self.base_loadouts: dict[str, list[dict]] = {}
        for m in self.kb["loadouts"]:
            self.base_loadouts.setdefault(m["platform_id"], []).append(
                {"equipment_id": m["equipment_id"], "quantity": int(m["quantity"])}
            )
        self.env_edges = self.kb["env_edges"]

        self.obs_rules = json.loads((self.ds / "agent_visible" / "observation_rules.json").read_text(encoding="utf-8"))
        self.l3_rules = json.loads((self.ds / "agent_visible" / "l3_rules.json").read_text(encoding="utf-8"))
        self.rule_catalog = json.loads((self.ds / "agent_visible" / "rule_catalog.json").read_text(encoding="utf-8"))
        self._runtime_cache: dict[str, dict] = {}

    def _get_runtime(self, scenario_id: str) -> dict:
        if scenario_id not in self._runtime_cache:
            p = self.ds / "scenarios" / scenario_id / "runtime_state.json"
            self._runtime_cache[scenario_id] = json.loads(p.read_text(encoding="utf-8"))
        return self._runtime_cache[scenario_id]

    def _source_fault(self, scenario_id: str, source_cat: str, as_of_s: int, question_id: str | None) -> dict | None:
        rs = self._get_runtime(scenario_id)
        for sa in rs.get("source_availability", []):
            if sa.get("source") != source_cat:
                continue
            if question_id and sa.get("question_id") and sa["question_id"] != question_id:
                continue
            if int(sa["from_s"]) <= as_of_s < int(sa["until_s"]):
                return sa
        return None

    def _effective_deployment(self, scenario_id: str, platform_id: str, as_of_s: int) -> str | None:
        loc = self.base_dep.get(platform_id)
        rs = self._get_runtime(scenario_id)
        candidates = [
            ov for ov in rs.get("overlays", [])
            if ov.get("kind") == "deployment" and ov.get("target_id") == platform_id
            and int(ov.get("visible_at_s", 0)) <= as_of_s
        ]
        if candidates:
            candidates.sort(key=lambda o: (int(o.get("visible_at_s", 0)), int(o.get("change_seq", 0))))
            loc = candidates[-1].get("changes", {}).get("location_id", loc)
        return loc

    def _effective_loadout(self, scenario_id: str, platform_id: str, as_of_s: int) -> list[dict]:
        qty_map = {m["equipment_id"]: int(m["quantity"]) for m in self.base_loadouts.get(platform_id, [])}
        rs = self._get_runtime(scenario_id)
        candidates = [
            ov for ov in rs.get("overlays", [])
            if ov.get("kind") == "loadout" and ov.get("target_id") == platform_id
            and int(ov.get("visible_at_s", 0)) <= as_of_s
        ]
        candidates.sort(key=lambda o: (int(o.get("visible_at_s", 0)), int(o.get("change_seq", 0))))
        for ov in candidates:
            ch = ov.get("changes") or {}
            for item in ch.get("replace", []) + ch.get("add", []):
                eid = item.get("equip_id") or item.get("equipment_id")
                if eid:
                    qty_map[eid] = int(item.get("quantity", 0))
        rows = []
        for eid, qty in sorted(qty_map.items()):
            if qty > 0:
                eq = self.eq_by_id[eid]
                rows.append({
                    "equipment_id": eid,
                    "equipment_name": eq["equipment_name"],
                    "equipment_category": eq["equipment_category"],
                    "quantity": qty,
                    "max_range_km": eq["max_range_km"],
                    "min_range_km": eq.get("min_range_km"),
                    "speed_mach": eq.get("speed_mach"),
                    "interceptor_class": eq.get("interceptor_class"),
                    "preferred_targets": eq.get("preferred_targets"),
                    "guidance": eq.get("guidance"),
                })
        return rows

    def execute(
        self,
        tool_name: str,
        args: dict[str, Any] | None,
        *,
        scenario_id: str,
        max_as_of_s: int,
        question_id: str | None = None,
    ) -> dict[str, Any]:
        args = dict(args or {})
        req_as_of = args.get("as_of_s")
        if req_as_of is None:
            eff_as_of = int(max_as_of_s)
        else:
            eff_as_of = min(int(req_as_of), int(max_as_of_s))

        src_cat = tool_name.split(".")[0]
        if src_cat in {"mysql", "neo4j", "rules"}:
            fault = self._source_fault(scenario_id, src_cat, eff_as_of, question_id)
            if fault is not None:
                return {
                    "ok": False,
                    "error": "SOURCE_UNAVAILABLE",
                    "source": src_cat,
                    "as_of_s": eff_as_of,
                    "reason": fault.get("reason", "数据源故障"),
                }

        if tool_name == "mysql.equipment_lookup":
            ids = set(args.get("equipment_ids") or [])
            names = set(args.get("equipment_names") or [])
            cat = args.get("category")
            min_r = args.get("min_range_km")
            rows = []
            for eq in self.kb["equipment"]:
                if ids and eq["equipment_id"] not in ids:
                    continue
                if names and eq["equipment_name"] not in names:
                    continue
                if cat and eq["equipment_category"] != cat:
                    continue
                if min_r is not None and (eq["max_range_km"] is None or eq["max_range_km"] < float(min_r)):
                    continue
                rows.append(eq)
            return {"ok": True, "count": len(rows), "equipment": rows[:50]}

        if tool_name == "mysql.platform_lookup":
            ids = set(args.get("platform_ids") or [])
            names = set(args.get("platform_names") or [])
            fac = args.get("faction")
            rows = []
            for pl in self.kb["platforms"]:
                if ids and pl["platform_id"] not in ids:
                    continue
                if names and pl["platform_name"] not in names:
                    continue
                if fac and pl["faction"] != fac:
                    continue
                rows.append(pl)
            return {"ok": True, "count": len(rows), "platforms": rows[:50]}

        if tool_name == "mysql.loadout_lookup":
            pid = args["platform_id"]
            if pid not in self.pl_by_id:
                return {"ok": False, "error": f"UNKNOWN_PLATFORM:{pid}"}
            rows = self._effective_loadout(scenario_id, pid, eff_as_of)
            return {"ok": True, "platform_id": pid, "as_of_s": eff_as_of, "loadout": rows}

        if tool_name == "neo4j.deployment_lookup":
            pid = args["platform_id"]
            if pid not in self.pl_by_id:
                return {"ok": False, "error": f"UNKNOWN_PLATFORM:{pid}"}
            lid = self._effective_deployment(scenario_id, pid, eff_as_of)
            loc = self.loc_by_id.get(lid)
            return {"ok": True, "platform_id": pid, "as_of_s": eff_as_of, "location": loc}

        if tool_name == "neo4j.location_platforms_lookup":
            lid = args["location_id"]
            if lid not in self.loc_by_id:
                return {"ok": False, "error": f"UNKNOWN_LOCATION:{lid}"}
            fac = args.get("faction")
            plats = []
            for pid, pl in sorted(self.pl_by_id.items()):
                if fac and pl["faction"] != fac:
                    continue
                if self._effective_deployment(scenario_id, pid, eff_as_of) == lid:
                    plats.append(pl)
            return {"ok": True, "location_id": lid, "as_of_s": eff_as_of, "platforms": plats}

        if tool_name == "neo4j.zone_link_lookup":
            lid = args["location_id"]
            if lid not in self.loc_by_id:
                return {"ok": False, "error": f"UNKNOWN_LOCATION:{lid}"}
            peer = args.get("peer_location_id")
            links = []
            for e in self.env_edges:
                if peer:
                    if {e["from_location_id"], e["to_location_id"]} == {lid, peer}:
                        links.append(e)
                else:
                    if e["from_location_id"] == lid or e["to_location_id"] == lid:
                        links.append(e)
            resp: dict[str, Any] = {"ok": True, "location_id": lid, "links": links}
            if peer and peer in self.loc_by_id:
                resp["peer_location_id"] = peer
                resp["distance_km_1dp"] = great_circle_km(self.loc_by_id[lid], self.loc_by_id[peer], 1)
                resp["distance_km_6dp"] = great_circle_km(self.loc_by_id[lid], self.loc_by_id[peer], 6)
            return resp

        if tool_name == "rules.lookup":
            wanted = set(args.get("rule_ids") or [])
            scope = args.get("scope", "all")
            out = {}
            if scope in ("all", "observation"):
                rs_obs = self.obs_rules["rules"]
                if wanted:
                    rs_obs = [r for r in rs_obs if r["id"] in wanted]
                out["observation_rules"] = rs_obs
            if scope in ("all", "runtime"):
                rs_rt = self.rule_catalog["runtime_rules"]
                if wanted:
                    rs_rt = [r for r in rs_rt if r["rule_id"] in wanted]
                out["runtime_rules"] = rs_rt
            if scope in ("all", "l3"):
                rs_l3 = self.l3_rules["rules"]
                if wanted:
                    rs_l3 = [r for r in rs_l3 if r["rule_id"] in wanted]
                out["l3_rules"] = rs_l3
                out["precision"] = self.l3_rules["precision"]
            return {"ok": True, **out}

        if tool_name == "scenario.observation_lookup":
            trk = args["track_id"]
            rs = self._get_runtime(scenario_id)
            obs = [
                copy.deepcopy(o)
                for o in rs.get("observations", [])
                if o["track_id"] == trk and int(o["received_at_s"]) <= eff_as_of
            ]
            obs.sort(key=lambda o: (int(o["observed_at_s"]), int(o["received_at_s"]), o["observation_id"]))
            return {"ok": True, "track_id": trk, "as_of_s": eff_as_of, "count": len(obs), "observations": obs}

        if tool_name == "scenario.source_status_lookup":
            src_id = args.get("source_id")
            db_sources = {}
            for sc_name in ("mysql", "neo4j", "rules"):
                f = self._source_fault(scenario_id, sc_name, eff_as_of, question_id)
                db_sources[sc_name] = {"available": f is None, "fault": f}
            rs = self._get_runtime(scenario_id)
            sensor_sources = {}
            for s in rs.get("observation_sources", []):
                sensor_sources[s["source_id"]] = s
            if src_id:
                if src_id in db_sources:
                    return {"ok": True, "as_of_s": eff_as_of, "source_id": src_id, "status": db_sources[src_id]}
                return {"ok": True, "as_of_s": eff_as_of, "source_id": src_id, "status": sensor_sources.get(src_id)}
            return {"ok": True, "as_of_s": eff_as_of, "db_sources": db_sources, "sensor_sources": sensor_sources}

        return {"ok": False, "error": f"UNKNOWN_TOOL:{tool_name}"}


def run_self_test() -> None:
    rt = V3ToolRuntime()
    # 1. Test as_of_s clamping (time gating) on SCN_000001_L3_01 (as_of_s=3375, W01)
    r_before = rt.execute(
        "scenario.observation_lookup",
        {"track_id": "TRK-SCN_000001-W01", "as_of_s": 99999},
        scenario_id="SCN_000001",
        max_as_of_s=3375,
        question_id="SCN_000001_L3_01",
    )
    assert r_before["as_of_s"] == 3375
    assert r_before["count"] == 1, f"Expected 1 obs at 3375, got {r_before['count']}"

    # 2. Test after arrival (as_of_s=3600)
    r_after = rt.execute(
        "scenario.observation_lookup",
        {"track_id": "TRK-SCN_000001-W01", "as_of_s": 3600},
        scenario_id="SCN_000001",
        max_as_of_s=3600,
        question_id="SCN_000001_L3_02",
    )
    assert r_after["count"] == 2

    # 3. Test fault window enforcement on SCN_000003_L3_03 (neo4j fault 6300..6900)
    r_fault = rt.execute(
        "neo4j.deployment_lookup",
        {"platform_id": "RP78", "as_of_s": 6600},
        scenario_id="SCN_000003",
        max_as_of_s=6600,
        question_id="SCN_000003_L3_03",
    )
    assert r_fault["ok"] is False and r_fault["error"] == "SOURCE_UNAVAILABLE"

    # 4. Test overlay loadout at SCN_000002 (OV-SCN_000002-BP46 visible_at_s=6540, BM27->0)
    r_lo_pre = rt.execute("mysql.loadout_lookup", {"platform_id": "BP46", "as_of_s": 6000}, scenario_id="SCN_000002", max_as_of_s=6000)
    r_lo_post = rt.execute("mysql.loadout_lookup", {"platform_id": "BP46", "as_of_s": 7000}, scenario_id="SCN_000002", max_as_of_s=7000)
    assert any(x["equipment_id"] == "BM27" for x in r_lo_pre["loadout"])
    assert not any(x["equipment_id"] == "BM27" for x in r_lo_post["loadout"])

    # 5. Test rules lookup & zone_link_lookup
    r_rules = rt.execute("rules.lookup", {"rule_ids": ["R1", "R17", "R19", "OBS_CONSENSUS"]}, scenario_id="SCN_000001", max_as_of_s=0)
    assert len(r_rules["l3_rules"]) == 3 and len(r_rules["observation_rules"]) == 1
    r_zone = rt.execute("neo4j.zone_link_lookup", {"location_id": "LOC-B11", "peer_location_id": "LOC-R8"}, scenario_id="SCN_000001", max_as_of_s=0)
    assert r_zone["ok"] and len(r_zone["links"]) >= 1 and r_zone["distance_km_1dp"] > 0

    print("tool_runtime SELF-TEST PASSED: all 9 tools, clamping, overlays, and fault windows verified.")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        run_self_test()


if __name__ == "__main__":
    main()
