# -*- coding: utf-8 -*-
"""L4 拦截 Oracle（MPlanRAG Decision Dataset V2，RB-L4-1.0）。

确定性规则引擎：由独立 Python 规则计算 Gold，LLM 不参与标准答案计算。

五阶段审核（对应任务书 §五，映射到 rules_v2.json 真实拦截链规则）：
  第一阶段 合法性筛选：R1/R2 威胁可拦截性 + 候选资源真实性（来自 MySQL 权威挂载）
            → THREAT_NOT_INTERCEPTABLE / NOT_INTERCEPTOR
  第二阶段 适配性筛选：R3 preferred_targets 非空且包含 threat_class
            → TARGET_NOT_PREFERRED
  第三阶段 约束检查：  R4 min_range_km <= d <= max_range_km
            → RANGE_NOT_SATISFIED
  第四阶段 优先级排序：R5-R14 层级链（benchmark_v2.rules_def.priority_chain 唯一权威）
            + R15 严格字典序（tier, near_fit, range_fit, speed_fit，6 位小数舍入）
  第五阶段 唯一性判断：UNIQUE_CANDIDATE / AMBIGUOUS（返回全部并列候选，
            禁止按 ID 或加载顺序破平）/ NO_ELIGIBLE_RESOURCE / INSUFFICIENT_EVIDENCE
            （F7 故障注入：数据源不可用时不得计算答案）

生成端层级链导入 mdqa_v6/scripts/benchmark_v2/rules_def.py。
V2.1 通过 independent_verify.py 的独立规则实现逐题校验全部答案字段；
tests/test_dataset_semantics.py 另包含手算边界和错误答案注入测试。

R16（双发齐射标注）为 advisory：仅生成答案文本标注，不参与任何判定。
"""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path
from typing import Dict, List, Optional, Sequence

# 导入官方层级链实现（唯一权威，禁止在本文件出现第二套链定义）
_PLANRAG1 = Path(__file__).resolve().parents[2]
_RULES_DEF_PATH = _PLANRAG1 / "mdqa_v6" / "scripts" / "benchmark_v2" / "rules_def.py"


def _load_rules_def():
    spec = importlib.util.spec_from_file_location("routeb_benchmark_v2_rules_def", _RULES_DEF_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rules_def = _load_rules_def()
priority_chain = rules_def.priority_chain
layer_tier = rules_def.layer_tier
DECIMAL_PLACES = rules_def.DECIMAL_PLACES

ORACLE_VERSION = "RB-L4-1.0"

# R1：可拦截的 12 个 threat_class
INTERCEPTABLE_THREAT_CLASSES = frozenset({
    "manned_aircraft", "cruise_missile", "ballistic_missile", "hypersonic_glide",
    "air_to_surface_missile", "guided_bomb", "uav", "loitering_munition",
    "rocket_artillery", "mortar_round", "anti_radiation_missile", "anti_ship_missile",
})
# R2：水下目标
SUBSURFACE_THREAT_CLASSES = frozenset({"asw_weapon", "torpedo"})

# R5-R14：threat_class -> 层级链规则 ID（与 generate_benchmark_v2 官方映射一致）
CHAIN_RULE_BY_THREAT_CLASS = {
    "ballistic_missile": "R5/R9", "hypersonic_glide": "R5/R10",
    "cruise_missile": "R11", "anti_radiation_missile": "R11", "manned_aircraft": "R11",
    "anti_ship_missile": "R12", "air_to_surface_missile": "R12",
    "guided_bomb": "R14", "uav": "R13", "loitering_munition": "R13",
    "rocket_artillery": "R8/R14", "mortar_round": "R8/R14",
}

# Oracle 必需数据源（场景 required_sources 之外的硬性下限）
_BASE_REQUIRED_SOURCES = frozenset({"mysql", "rules"})


# ----------------------------------------------------------------------------
# 属性访问（缺省语义与 generate_planrag_mdqa 保持一致）
# ----------------------------------------------------------------------------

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
    if not value:
        return []
    return list(value)


def weapon_flight_profile(row: dict) -> str:
    value = row["core_specs"].get("flight_profile")
    return "" if value is None else str(value)


def weapon_target_domain(row: dict) -> str:
    value = row["core_specs"].get("target_domain")
    return "" if value is None else str(value)


def weapon_speed_band(row: dict) -> str:
    value = row["core_specs"].get("speed_band")
    return "" if value is None else str(value)


def is_interceptable_threat(row: dict) -> bool:
    """R1 + R2：合法可拦截威胁（与 generate_planrag_mdqa 官方实现一致）。"""
    threat_class = weapon_threat_class(row)
    if threat_class in SUBSURFACE_THREAT_CLASSES:
        return False
    if weapon_flight_profile(row) == "subsurface_run":
        return False
    if "水下" in weapon_target_domain(row):
        return False
    return threat_class in INTERCEPTABLE_THREAT_CLASSES


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """合成世界坐标距离（仅世界内演训几何，禁止解释为现实地理距离）。"""
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = (math.sin(dp / 2.0) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2)
    return radius * 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def candidate_rank(row: dict, threat_row: dict, distance_km: float) -> Dict[str, float]:
    """R15 四排序字段（与 benchmark_v2.evaluator.get_candidate_rank 一致）。"""
    threat_class = weapon_threat_class(threat_row)
    tier = layer_tier(threat_class, distance_km, interceptor_class(row))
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
    """升序排序键：tier 越小越优；fit 字段越大越优（取负）。"""
    return (rank["tier"], -rank["near_fit"], -rank["range_fit"], -rank["speed_fit"])


def dual_salvo_advisory(threat_row: dict) -> bool:
    """R16 advisory：RCS<=0.2 且 supersonic/hypersonic。"""
    return weapon_rcs(threat_row) <= 0.2 and weapon_speed_band(threat_row) in (
        "supersonic", "hypersonic")


def format_answer_text(row: dict, dual_salvo: bool) -> str:
    text = ("应优先采取“%s”对应的拦截层，调用“%s”"
            % (interceptor_class(row), row["name"]))
    if dual_salvo:
        text += "（建议双发齐射）"
    return text + "。"


# ----------------------------------------------------------------------------
# Oracle
# ----------------------------------------------------------------------------

class L4InterceptionOracle:
    """五阶段确定性拦截决策 Oracle。不调用 LLM，不写任何数据源。"""

    ORACLE_VERSION = ORACLE_VERSION

    def __init__(self, store):
        self.store = store

    # -------------------------------------------------------------- 入口

    def evaluate(self, condition: dict, as_of_s: int = 0,
                 overlays: Optional[List[dict]] = None,
                 faults: Optional[List[dict]] = None,
                 required_sources: Sequence[str] = ("mysql", "rules", "neo4j")
                 ) -> dict:
        """执行五阶段审核，返回 Gold answer 结构。

        :param condition: {
            attacker_platform: {"id", "name"?}, defender_platform: {"id", "name"?},
            main_threat_equipment: {"name", "threat_class"},
            engagement_distance_km: float,
            attacker_location?: str, defender_location?: str  # 部署区域名核验
        }
        :param faults: F7 故障注入窗口（结构同 ScenarioToolL4.inject）。
        :param required_sources: 本题声明的必需数据源。
        """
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

        # ---- 阶段0前置：必需数据源可用性（F7）--------------------------
        failed = sorted(set(f["source"] for f in (faults or [])
                            if f["from_s"] <= as_of_s < f["until_s"]
                            and f["source"] in required))
        if failed:
            record("stage0_source_availability", "FAILED",
                   unavailable_sources=failed,
                   required_sources=sorted(required))
            answer["decision_status"] = "INSUFFICIENT_EVIDENCE"
            answer["data_completeness"] = "INSUFFICIENT"
            answer["decision_trace"] = trace
            answer["evidence_refs"] = []
            answer["tool_trace"] = list(tool.query_trace)
            return answer

        try:
            return self._evaluate_inner(condition, as_of_s, tool, answer, trace, required)
        except DataSourceUnavailable as exc:
            record("stage0_source_availability", "FAILED",
                   unavailable_sources=[exc.source], reason=exc.reason)
            answer["decision_status"] = "INSUFFICIENT_EVIDENCE"
            answer["data_completeness"] = "INSUFFICIENT"
            answer["decision_trace"] = trace
            answer["evidence_refs"] = []
            return answer
        finally:
            if answer["decision_status"] not in ("INSUFFICIENT_EVIDENCE", "INVALID_CONDITION"):
                answer["evidence_refs"] = tool.evidence_refs()
            answer["tool_trace"] = list(tool.query_trace)

    # -------------------------------------------------------------- 主流程

    @staticmethod
    def _record(trace: List[dict], stage: str, status: str, **detail) -> None:
        trace.append(dict(stage=stage, status=status, **detail))

    def _evaluate_inner(self, condition, as_of_s, tool, answer, trace, required):
        def record(stage, status, **detail):
            self._record(trace, stage, status, **detail)

        # 阶段1a：条件核验（平台 / 阵营 / 威胁 / 挂载 / 部署 / 距离上限 / 区域名）
        attacker_id = condition["attacker_platform"]["id"]
        defender_id = condition["defender_platform"]["id"]

        try:
            attacker = tool.mysql_platform_lookup(attacker_id, as_of_s)
            defender = tool.mysql_platform_lookup(defender_id, as_of_s)
        except KeyError:
            return self._invalid(answer, trace, "unknown_platform")

        # V2 统一故事允许两个方向的攻防（蓝攻红守 / 红攻蓝守），
        # 因此只要求攻守双方阵营不同，不再固定"蓝攻红守"。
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

        # 阶段1b：R1/R2 威胁可拦截性
        threat_interceptable = is_interceptable_threat(threat)
        record("stage1_legality", "PASS" if threat_interceptable else "FAIL",
               threat_id=threat["equip_id"],
               threat_class=weapon_threat_class(threat))
        if not threat_interceptable:
            subsurface = (weapon_threat_class(threat) in SUBSURFACE_THREAT_CLASSES
                          or weapon_flight_profile(threat) == "subsurface_run"
                          or "水下" in weapon_target_domain(threat))
            answer["rule_refs"] = ["R2", "R1"] if (
                weapon_threat_class(threat) in SUBSURFACE_THREAT_CLASSES
                and weapon_threat_class(threat) not in INTERCEPTABLE_THREAT_CLASSES
            ) else (["R2"] if subsurface else ["R1"])
            answer["decision_status"] = "THREAT_NOT_INTERCEPTABLE"
            answer["candidate_audit"] = self._audit_candidates(
                tool, as_of_s, defender_id, threat,
                answer["engagement_distance_km"], threat_interceptable=False)
            answer["decision_trace"] = trace
            return answer

        # 部署核验（Neo4j）+ 距离上限 + 区域名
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

        for side, dep, expected in (
            ("attacker", dep_a, condition.get("attacker_location")),
            ("defender", dep_d, condition.get("defender_location")),
        ):
            if expected is not None and self.store.location(dep)["name"] != expected:
                return self._invalid(answer, trace, "location_mismatch")

        # 规则文件可用性（F7）：经工具层读取
        tool.rules_lookup(as_of_s=as_of_s)

        # 阶段2/3/4：候选审核
        audit = self._audit_candidates(
            tool, as_of_s, defender_id, threat, distance_km, threat_interceptable=True)
        answer["candidate_audit"] = audit
        legal = [entry for entry in audit if entry["eligible"]]

        chain_rule = CHAIN_RULE_BY_THREAT_CLASS.get(weapon_threat_class(threat), "R6")
        if not legal:
            record("stage4_ranking", "SKIPPED", reason="no_legal_candidate")
            record("stage5_uniqueness", "FAIL", reason="NO_ELIGIBLE_RESOURCE")
            answer["decision_status"] = "NO_ELIGIBLE_RESOURCE"
            answer["rule_refs"] = ["R1", chain_rule, "R3", "R4"]
            answer["decision_trace"] = trace
            return answer

        # 阶段4：R15 严格字典序（排序键 + equip_id 保证确定性，禁用数据库顺序）
        ranking = sorted(
            ((entry["stage4_rank"], entry["equip_id"]) for entry in legal),
            key=lambda pair: (rank_sort_key(pair[0]), pair[1]))
        ranked_ids = [equip_id for _, equip_id in ranking]
        answer["ranking"] = [
            dict(rank, equip_id=equip_id) for rank, equip_id in ranking]
        record("stage4_ranking", "PASS",
               chain_rule=chain_rule, ranked_ids=ranked_ids)

        # 阶段5：唯一性
        best_key = rank_sort_key(ranking[0][0])
        tied = [equip_id for rank, equip_id in ranking
                if rank_sort_key(rank) == best_key]
        if len(tied) > 1:
            record("stage5_uniqueness", "AMBIGUOUS", tied_candidate_ids=tied)
            answer["decision_status"] = "AMBIGUOUS"
            answer["ambiguous_candidate_ids"] = tied
            answer["rule_refs"] = [chain_rule, "R15"]
            answer["decision_trace"] = trace
            return answer

        record("stage5_uniqueness", "PASS", unique_candidate_id=tied[0])
        winner = self.store.equipment(tied[0])
        answer["decision_status"] = "UNIQUE_CANDIDATE"
        answer["unique_candidate_id"] = tied[0]
        answer["interceptor_id"] = tied[0]
        answer["interceptor_name"] = winner["name"]
        answer["interceptor_class"] = interceptor_class(winner)
        answer["rank"] = ranking[0][0]
        answer["dual_salvo"] = dual_salvo_advisory(threat)
        answer["answer_text"] = format_answer_text(winner, answer["dual_salvo"])
        answer["rule_refs"] = (
            [chain_rule, "R15", "R16"] if answer["dual_salvo"] else [chain_rule, "R15"])
        answer["decision_trace"] = trace
        return answer

    # -------------------------------------------------------------- 辅助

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
                          threat_interceptable: bool) -> List[dict]:
        """对防守方全挂载执行阶段1-4逐候选审核。"""
        audit: List[dict] = []
        for mount in tool.mysql_loadout_lookup(defender_id, as_of_s):
            equip_id = mount["equip_id"]
            row = tool.mysql_equipment_lookup(equip_id, as_of_s)
            entry = {
                "equip_id": equip_id,
                "name": row["name"],
                "quantity": mount["quantity"],
                "stage1_legality": {"status": "PASS", "reason": None},
                "stage2_compatibility": {"status": "PASS", "reason": None},
                "stage3_constraint": {"status": "PASS", "reason": None},
                "stage4_rank": None,
                "eligible": False,
            }
            # 阶段1：候选必须是拦截资源，且威胁可拦截
            if not interceptor_class(row):
                entry["stage1_legality"] = {"status": "FAIL",
                                            "reason": "NOT_INTERCEPTOR"}
            elif not threat_interceptable:
                entry["stage1_legality"] = {"status": "FAIL",
                                            "reason": "THREAT_NOT_INTERCEPTABLE"}
            if entry["stage1_legality"]["status"] != "PASS":
                audit.append(entry)
                continue
            # 阶段2：R3
            targets = preferred_targets(row)
            if not targets or weapon_threat_class(threat) not in targets:
                entry["stage2_compatibility"] = {"status": "FAIL",
                                                 "reason": "TARGET_NOT_PREFERRED"}
                audit.append(entry)
                continue
            # 阶段3：R4
            if not (weapon_min_range(row) <= distance_km <= weapon_max_range(row)):
                entry["stage3_constraint"] = {"status": "FAIL",
                                              "reason": "RANGE_NOT_SATISFIED"}
                audit.append(entry)
                continue
            # 阶段4：R15
            entry["stage4_rank"] = candidate_rank(row, threat, distance_km)
            entry["eligible"] = True
            audit.append(entry)
        return audit

    @staticmethod
    def _invalid(answer, trace, reason: str) -> dict:
        """条件级错误：不进入五阶段（场景生成器必须避免；校验器统计归零）。"""
        trace.append(dict(stage="condition_check", status="INVALID", reason=reason))
        answer["decision_status"] = "INVALID_CONDITION"
        answer["data_completeness"] = "INVALID"
        answer["decision_trace"] = trace
        answer["evidence_refs"] = []
        return answer
