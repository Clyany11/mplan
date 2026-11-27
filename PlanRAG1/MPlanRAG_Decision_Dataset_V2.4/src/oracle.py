# -*- coding: utf-8 -*-
"""L4 拦截 Oracle（MPlanRAG Decision Dataset V2.4，RB-L4-2.0）。

确定性规则引擎：由独立 Python 规则计算 Gold，LLM 不参与标准答案计算。

五阶段审核（对应 rules_v24.json R1–R19）：
  第一阶段 合法性筛选：R1/R2 威胁可拦截性 + 候选资源真实性（MySQL 挂载）
  第二阶段 适配性筛选：R3 preferred_targets 非空且包含 threat_class
  第三阶段 约束检查：  R4 射程约束 + R18 Neo4j 高山地形遮蔽（LOS_BLOCKED & d>3.0 禁用近防炮）
  第三阶段b 协同重规划：R19 当主防御平台无合格资源（含动态挂载耗尽 overlays）时，
                        经 Neo4j 查询同防御地点其他同阵营平台接替拦截
  第四阶段 优先级排序：R5-R14 层级链 + R17 Neo4j 电磁压制区（THREAT_ZONE 主动雷达/软杀伤 tier+1）
                        + R15 严格字典序（tier, near_fit, range_fit, speed_fit，6 位小数舍入）
  第五阶段 唯一性判断：UNIQUE_CANDIDATE / AMBIGUOUS / NO_ELIGIBLE_RESOURCE /
                        THREAT_NOT_INTERCEPTABLE / INSUFFICIENT_EVIDENCE
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence

from .rules_def_local import priority_chain, layer_tier, DECIMAL_PLACES

ORACLE_VERSION = "RB-L4-2.0"

INTERCEPTABLE_THREAT_CLASSES = frozenset({
    "manned_aircraft", "cruise_missile", "ballistic_missile", "hypersonic_glide",
    "air_to_surface_missile", "guided_bomb", "uav", "loitering_munition",
    "rocket_artillery", "mortar_round", "anti_radiation_missile", "anti_ship_missile",
})
SUBSURFACE_THREAT_CLASSES = frozenset({"asw_weapon", "torpedo"})

CHAIN_RULE_BY_THREAT_CLASS = {
    "ballistic_missile": "R5/R9", "hypersonic_glide": "R5/R10",
    "cruise_missile": "R11", "anti_radiation_missile": "R11", "manned_aircraft": "R11",
    "anti_ship_missile": "R12", "air_to_surface_missile": "R12",
    "guided_bomb": "R14", "uav": "R13", "loitering_munition": "R13",
    "rocket_artillery": "R8/R14", "mortar_round": "R8/R14",
}

_BASE_REQUIRED_SOURCES = frozenset({"mysql", "rules", "neo4j"})


def spec_float(row: dict, key: str, default: float) -> float:
    value = row["core_specs"].get(key)
    return float(default if value is None else value)


def weapon_min_range(row: dict) -> float:
    return spec_float(row, "min_range_km", 0.0)


def weapon_max_range(row: dict) -> float:
    return float(row["max_range_km"])


def weapon_speed(row: dict) -> float:
    return spec_float(row, "speed_mach", 0.0)


def weapon_rcs(row: dict) -> float:
    return spec_float(row, "rcs", 0.5)


def weapon_threat_class(row: dict) -> str:
    value = row["core_specs"].get("threat_class")
    return "" if value is None else str(value)


def interceptor_class(row: dict) -> str:
    value = row["core_specs"].get("interceptor_class")
    return "" if value is None else str(value)


def preferred_targets(row: dict) -> List[str]:
    value = row["core_specs"].get("preferred_targets")
    return list(value) if value else []


def weapon_flight_profile(row: dict) -> str:
    value = row["core_specs"].get("flight_profile")
    return "" if value is None else str(value)


def weapon_target_domain(row: dict) -> str:
    value = row["core_specs"].get("target_domain")
    return "" if value is None else str(value)


def weapon_speed_band(row: dict) -> str:
    value = row["core_specs"].get("speed_band")
    return "" if value is None else str(value)


def is_radar_jam_sensitive(row: dict) -> bool:
    guidance = str(row["core_specs"].get("guidance") or "")
    return ("主动雷达" in guidance) or (interceptor_class(row) == "counter_uas_soft_kill")


def is_interceptable_threat(row: dict) -> bool:
    threat_class = weapon_threat_class(row)
    if threat_class in SUBSURFACE_THREAT_CLASSES:
        return False
    if weapon_flight_profile(row) == "subsurface_run":
        return False
    if "水下" in weapon_target_domain(row):
        return False
    return threat_class in INTERCEPTABLE_THREAT_CLASSES


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = (math.sin(dp / 2.0) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2)
    return radius * 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def candidate_rank(row: dict, threat_row: dict, distance_km: float,
                   has_radar_jamming: bool = False) -> Dict[str, float]:
    threat_class = weapon_threat_class(threat_row)
    tier = layer_tier(threat_class, distance_km, interceptor_class(row))
    if has_radar_jamming and is_radar_jam_sensitive(row):
        tier += 1
    near_fit = 1.0 if threat_class in preferred_targets(row) else 0.0
    max_range = max(weapon_max_range(row), 1.0)
    range_fit = 1.0 - abs(weapon_max_range(row) - distance_km) / max_range
    speed_ratio = weapon_speed(row) / max(weapon_speed(threat_row), 0.1)
    speed_fit = min(speed_ratio, 2.0)
    return {
        "tier": tier,
        "near_fit": round(near_fit, DECIMAL_PLACES),
        "range_fit": round(range_fit, DECIMAL_PLACES),
        "speed_fit": round(speed_fit, DECIMAL_PLACES),
    }


def rank_sort_key(rank: Dict[str, float]):
    return (rank["tier"], -rank["near_fit"], -rank["range_fit"], -rank["speed_fit"])


def dual_salvo_advisory(threat_row: dict) -> bool:
    return weapon_rcs(threat_row) <= 0.2 and weapon_speed_band(threat_row) in (
        "supersonic", "hypersonic")


def format_answer_text(row: dict, dual_salvo: bool) -> str:
    text = ("应优先采取“%s”对应的拦截层，调用“%s”"
            % (interceptor_class(row), row["name"]))
    if dual_salvo:
        text += "（建议双发齐射）"
    return text + "。"


class L4InterceptionOracle:
    """五阶段确定性拦截决策 Oracle（支持 R17/R18/R19 与动态 overlays）。"""

    ORACLE_VERSION = ORACLE_VERSION

    def __init__(self, store):
        self.store = store

    def evaluate(self, condition: dict, as_of_s: int = 0,
                 overlays: Optional[List[dict]] = None,
                 faults: Optional[List[dict]] = None,
                 required_sources: Sequence[str] = ("mysql", "rules", "neo4j")
                 ) -> dict:
        from scenario_tool_l4 import ScenarioToolL4, DataSourceUnavailable

        required = _BASE_REQUIRED_SOURCES | set(required_sources)
        tool = ScenarioToolL4(self.store, overlays=overlays, faults=faults)
        trace: List[dict] = []

        def record(stage: str, status: str, **detail) -> None:
            trace.append(dict(stage=stage, status=status, **detail))

        answer = {
            "decision_status": None,
            "unique_candidate_id": None,
            "ambiguous_candidate_ids": [],
            "answer_text": None,
            "interceptor_id": None,
            "interceptor_name": None,
            "interceptor_class": None,
            "decision_platform_id": None,
            "collaborative_fallback": False,
            "replan_required": False,
            "triggered_rules": [],
            "insufficient_reason": None,
            "rank": None,
            "dual_salvo": False,
            "threat_id": None,
            "threat_class": weapon_threat_class({"core_specs": {
                "threat_class": condition.get("main_threat_equipment", {}).get("threat_class", "")
            }}),
            "engagement_distance_km": float(condition.get("engagement_distance_km", 0.0)),
            "platform_distance_km": None,
            "candidate_audit": [],
            "ranking": [],
            "decision_trace": None,
            "data_completeness": "COMPLETE",
            "evidence_refs": [],
            "rule_refs": [],
            "oracle_version": ORACLE_VERSION,
            "as_of_s": as_of_s,
        }

        failed = sorted(set(f["source"] for f in (faults or [])
                            if f["from_s"] <= as_of_s < f["until_s"]
                            and f["source"] in required))
        if failed:
            record("stage0_source_availability", "FAILED",
                   unavailable_sources=failed,
                   required_sources=sorted(required))
            answer["decision_status"] = "INSUFFICIENT_EVIDENCE"
            answer["data_completeness"] = "INSUFFICIENT"
            answer["insufficient_reason"] = "数据源故障"
            answer["decision_trace"] = trace
            answer["evidence_refs"] = []
            answer["tool_trace"] = list(tool.query_trace)
            return answer

        try:
            return self._evaluate_inner(condition, as_of_s, tool, answer, trace, overlays or [])
        except DataSourceUnavailable as exc:
            record("stage0_source_availability", "FAILED",
                   unavailable_sources=[exc.source], reason=exc.reason)
            answer["decision_status"] = "INSUFFICIENT_EVIDENCE"
            answer["data_completeness"] = "INSUFFICIENT"
            answer["insufficient_reason"] = "数据源故障"
            answer["decision_trace"] = trace
            answer["evidence_refs"] = []
            return answer
        finally:
            if answer["decision_status"] not in ("INSUFFICIENT_EVIDENCE", "INVALID_CONDITION"):
                answer["evidence_refs"] = tool.evidence_refs()
            answer["tool_trace"] = list(tool.query_trace)

    @staticmethod
    def _record(trace: List[dict], stage: str, status: str, **detail) -> None:
        trace.append(dict(stage=stage, status=status, **detail))

    def _evaluate_inner(self, condition, as_of_s, tool, answer, trace, overlays):
        def record(stage, status, **detail):
            self._record(trace, stage, status, **detail)

        attacker_id = condition["attacker_platform"]["id"]
        defender_id = condition["defender_platform"]["id"]

        try:
            attacker = tool.mysql_platform_lookup(attacker_id, as_of_s)
            defender = tool.mysql_platform_lookup(defender_id, as_of_s)
        except KeyError:
            return self._invalid(answer, trace, "unknown_platform")

        if attacker["faction"] == defender["faction"]:
            return self._invalid(answer, trace, "faction_mismatch")

        threat_name = condition["main_threat_equipment"]["name"]
        threat = self._resolve_equipment_by_name(threat_name)
        if threat is None:
            return self._invalid(answer, trace, "ambiguous_or_unknown_threat")
        if weapon_threat_class(threat) != condition["main_threat_equipment"]["threat_class"]:
            return self._invalid(answer, trace, "threat_class_mismatch")
        answer["threat_id"] = threat["equip_id"]

        attacker_loadout = tool.mysql_loadout_lookup(attacker_id, as_of_s)
        if threat["equip_id"] not in {r["equip_id"] for r in attacker_loadout}:
            return self._invalid(answer, trace, "threat_not_mounted_on_attacker")

        threat_interceptable = is_interceptable_threat(threat)
        record("stage1_legality", "PASS" if threat_interceptable else "FAIL",
               threat_id=threat["equip_id"],
               threat_class=weapon_threat_class(threat))
        if not threat_interceptable:
            subsurface = (weapon_threat_class(threat) in SUBSURFACE_THREAT_CLASSES
                          or weapon_flight_profile(threat) == "subsurface_run"
                          or "水下" in weapon_target_domain(threat))
            rules = ["R2", "R1"] if (
                weapon_threat_class(threat) in SUBSURFACE_THREAT_CLASSES
                and weapon_threat_class(threat) not in INTERCEPTABLE_THREAT_CLASSES
            ) else (["R2"] if subsurface else ["R1"])
            answer["rule_refs"] = rules
            answer["triggered_rules"] = list(rules)
            answer["decision_status"] = "THREAT_NOT_INTERCEPTABLE"
            answer["candidate_audit"] = self._audit_candidates(
                tool, as_of_s, defender_id, threat,
                answer["engagement_distance_km"], threat_interceptable=False)
            answer["decision_trace"] = trace
            return answer

        dep_a = self._deployment(tool, as_of_s, attacker_id)
        dep_d = self._deployment(tool, as_of_s, defender_id)
        if dep_a is None or dep_d is None:
            return self._invalid(answer, trace, "missing_deployment")
        loc_a = self.store.location(dep_a)
        loc_d = self.store.location(dep_d)
        platform_distance = haversine_km(
            loc_a["latitude"], loc_a["longitude"], loc_d["latitude"], loc_d["longitude"])
        answer["platform_distance_km"] = round(platform_distance, 6)

        distance_km = answer["engagement_distance_km"]
        if distance_km <= 0 or distance_km > max(1.0, round(platform_distance, 1)) + 1e-9:
            return self._invalid(answer, trace, "distance_exceeds_platform_distance")

        for _, dep, expected in (
            ("attacker", dep_a, condition.get("attacker_location")),
            ("defender", dep_d, condition.get("defender_location")),
        ):
            if expected is not None and self.store.location(dep)["name"] != expected:
                return self._invalid(answer, trace, "location_mismatch")

        tool.rules_lookup(as_of_s=as_of_s)

        # Neo4j 环境关系查询（R17 / R18）
        zone_links = tool.neo4j_zone_link_lookup(dep_d, as_of_s)
        pair = {dep_a, dep_d}
        has_radar_jamming = any(
            e["rel_type"] == "THREAT_ZONE"
            and e.get("props", {}).get("target") == "主动雷达"
            and {e["from_location"], e["to_location"]} == pair
            for e in zone_links
        )
        has_los_blocked = any(
            e["rel_type"] == "LOS_BLOCKED"
            and {e["from_location"], e["to_location"]} == pair
            for e in zone_links
        )
        record("stage1c_env_constraints", "CHECKED",
               attacker_location_id=dep_a,
               defender_location_id=dep_d,
               has_radar_jamming=has_radar_jamming,
               has_los_blocked=has_los_blocked)

        triggered_rules: List[str] = []
        audit = self._audit_candidates(
            tool, as_of_s, defender_id, threat, distance_km,
            threat_interceptable=True,
            has_radar_jamming=has_radar_jamming,
            has_los_blocked=has_los_blocked,
            triggered_out=triggered_rules,
        )
        legal = [entry for entry in audit if entry["eligible"]]

        # 检查是否存在可见动态 overlay 作用于防守平台或防御地点
        active_overlays = [
            ov for ov in overlays
            if ov.get("visible_at_s", 0) <= as_of_s
            and (ov.get("target_id") == defender_id or ov.get("kind") == "deployment")
        ]
        overlay_active = bool(active_overlays)

        # R19：主防御平台无合格资源时，查询同防御地点同阵营友邻平台协同接替
        collaborative_fallback = False
        if not legal:
            site_platforms = tool.neo4j_location_platforms_lookup(dep_d, as_of_s)
            co_defenders = [
                p["platform_id"] for p in site_platforms
                if p["faction"] == defender["faction"] and p["platform_id"] != defender_id
            ]
            co_legal: List[dict] = []
            for opid in co_defenders:
                co_audit = self._audit_candidates(
                    tool, as_of_s, opid, threat, distance_km,
                    threat_interceptable=True,
                    has_radar_jamming=has_radar_jamming,
                    has_los_blocked=has_los_blocked,
                    triggered_out=triggered_rules,
                )
                audit.extend(co_audit)
                co_legal.extend(entry for entry in co_audit if entry["eligible"])
            if co_legal:
                legal = co_legal
                collaborative_fallback = True
                if "R19" not in triggered_rules:
                    triggered_rules.append("R19")
                record("stage3b_collaborative_replan", "PASS",
                       primary_defender=defender_id,
                       location_id=dep_d,
                       collaborative_platforms=sorted({e["platform_id"] for e in co_legal}))
            else:
                if co_defenders and "R19" not in triggered_rules:
                    triggered_rules.append("R19")
                record("stage3b_collaborative_replan", "FAIL",
                       primary_defender=defender_id,
                       location_id=dep_d,
                       checked_platforms=co_defenders)

        answer["candidate_audit"] = audit
        answer["collaborative_fallback"] = collaborative_fallback
        answer["replan_required"] = bool(collaborative_fallback or overlay_active)

        chain_rule = CHAIN_RULE_BY_THREAT_CLASS.get(weapon_threat_class(threat), "R6")
        if not legal:
            record("stage4_ranking", "SKIPPED", reason="no_legal_candidate")
            record("stage5_uniqueness", "FAIL", reason="NO_ELIGIBLE_RESOURCE")
            answer["decision_status"] = "NO_ELIGIBLE_RESOURCE"
            rules = ["R1", chain_rule, "R3", "R4"] + [r for r in triggered_rules if r not in ("R1", chain_rule, "R3", "R4")]
            answer["rule_refs"] = rules
            answer["triggered_rules"] = list(dict.fromkeys(triggered_rules))
            answer["decision_trace"] = trace
            return answer

        ranking = sorted(
            ((entry["stage4_rank"], entry["equip_id"], entry["platform_id"]) for entry in legal),
            key=lambda item: (rank_sort_key(item[0]), item[1], item[2]))
        ranked_ids = [eid for _, eid, _ in ranking]
        answer["ranking"] = [
            dict(rank, equip_id=eid, platform_id=pid) for rank, eid, pid in ranking]
        record("stage4_ranking", "PASS",
               chain_rule=chain_rule, ranked_ids=ranked_ids)

        best_key = rank_sort_key(ranking[0][0])
        tied = [(eid, pid) for rank, eid, pid in ranking if rank_sort_key(rank) == best_key]
        if len(tied) > 1:
            tied_eids = [eid for eid, _ in tied]
            record("stage5_uniqueness", "AMBIGUOUS", tied_candidate_ids=tied_eids)
            answer["decision_status"] = "AMBIGUOUS"
            answer["ambiguous_candidate_ids"] = tied_eids
            rules = [chain_rule, "R15"] + [r for r in triggered_rules if r not in (chain_rule, "R15")]
            answer["rule_refs"] = rules
            answer["triggered_rules"] = list(dict.fromkeys(triggered_rules))
            answer["decision_trace"] = trace
            return answer

        winner_eid, winner_pid = tied[0]
        record("stage5_uniqueness", "PASS", unique_candidate_id=winner_eid,
               decision_platform_id=winner_pid)
        winner = self.store.equipment(winner_eid)
        answer["decision_status"] = "UNIQUE_CANDIDATE"
        answer["unique_candidate_id"] = winner_eid
        answer["interceptor_id"] = winner_eid
        answer["interceptor_name"] = winner["name"]
        answer["interceptor_class"] = interceptor_class(winner)
        answer["decision_platform_id"] = winner_pid
        answer["rank"] = ranking[0][0]
        answer["dual_salvo"] = dual_salvo_advisory(threat)
        answer["answer_text"] = format_answer_text(winner, answer["dual_salvo"])
        base_rules = [chain_rule, "R15", "R16"] if answer["dual_salvo"] else [chain_rule, "R15"]
        answer["rule_refs"] = base_rules + [r for r in triggered_rules if r not in base_rules]
        answer["triggered_rules"] = list(dict.fromkeys(triggered_rules + (["R16"] if answer["dual_salvo"] else [])))
        answer["decision_trace"] = trace
        return answer

    def _resolve_equipment_by_name(self, name: str) -> Optional[dict]:
        matches = [row for row in self.store.equipment_catalog.values()
                   if row["name"] == name]
        return matches[0] if len(matches) == 1 else None

    def _deployment(self, tool, as_of_s, platform_id) -> Optional[str]:
        try:
            return tool.neo4j_deployment_lookup(platform_id, as_of_s)["location_id"]
        except KeyError:
            return None

    def _audit_candidates(self, tool, as_of_s, defender_id, threat, distance_km,
                          threat_interceptable: bool,
                          has_radar_jamming: bool = False,
                          has_los_blocked: bool = False,
                          triggered_out: Optional[List[str]] = None) -> List[dict]:
        audit: List[dict] = []
        for mount in sorted(tool.mysql_loadout_lookup(defender_id, as_of_s), key=lambda m: m["equip_id"]):
            equip_id = mount["equip_id"]
            row = tool.mysql_equipment_lookup(equip_id, as_of_s)
            entry = {
                "platform_id": defender_id,
                "equip_id": equip_id,
                "name": row["name"],
                "quantity": mount["quantity"],
                "stage1_legality": {"status": "PASS", "reason": None},
                "stage2_compatibility": {"status": "PASS", "reason": None},
                "stage3_constraint": {"status": "PASS", "reason": None},
                "stage4_rank": None,
                "eligible": False,
            }
            if not interceptor_class(row):
                entry["stage1_legality"] = {"status": "FAIL", "reason": "NOT_INTERCEPTOR"}
            elif not threat_interceptable:
                entry["stage1_legality"] = {"status": "FAIL", "reason": "THREAT_NOT_INTERCEPTABLE"}
            if entry["stage1_legality"]["status"] != "PASS":
                audit.append(entry)
                continue

            targets = preferred_targets(row)
            if not targets or weapon_threat_class(threat) not in targets:
                entry["stage2_compatibility"] = {"status": "FAIL", "reason": "TARGET_NOT_PREFERRED"}
                audit.append(entry)
                continue

            if not (weapon_min_range(row) <= distance_km <= weapon_max_range(row)):
                entry["stage3_constraint"] = {"status": "FAIL", "reason": "RANGE_NOT_SATISFIED"}
                audit.append(entry)
                continue

            if has_los_blocked and distance_km > 3.0 and interceptor_class(row) == "ciws_gun":
                entry["stage3_constraint"] = {"status": "FAIL", "reason": "TERRAIN_LOS_BLOCKED"}
                if triggered_out is not None and "R18" not in triggered_out:
                    triggered_out.append("R18")
                audit.append(entry)
                continue

            rank = candidate_rank(row, threat, distance_km, has_radar_jamming=has_radar_jamming)
            if has_radar_jamming and is_radar_jam_sensitive(row):
                if triggered_out is not None and "R17" not in triggered_out:
                    triggered_out.append("R17")
            entry["stage4_rank"] = rank
            entry["eligible"] = True
            audit.append(entry)
        return audit

    @staticmethod
    def _invalid(answer, trace, reason: str) -> dict:
        trace.append(dict(stage="condition_check", status="INVALID", reason=reason))
        answer["decision_status"] = "INVALID_CONDITION"
        answer["data_completeness"] = "INVALID"
        answer["decision_trace"] = trace
        answer["evidence_refs"] = []
        return answer
