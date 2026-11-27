# -*- coding: utf-8 -*-
"""L4 场景生成器（MPlanRAG Decision Dataset v3.2 路线B）。

八族 × 40 场景，每族按固定 QA 配额生成演训事件（路由到真实装备拦截链 Oracle）：

  S3  F1_CONTEXT_JOIN          2 QA/场景 × 40 =  80  多源上下文关联
  S4  F2_CROSS_SOURCE_AUDIT    2 QA/场景 × 40 =  80  跨库综合审核
  S5  F3_STATE_CHANGE          3 QA/场景 × 40 = 120  动态状态变化（overlay + as_of 门控）
  S6  F4_CONSTRAINT_REVIEW     5 QA/场景 × 40 = 200  约束边界审核
  S7  F5_PRIORITY_UNIQUENESS   6 QA/场景 × 40 = 240  优先级与唯一性
  S8  F6_MULTI_EVENT_ISOLATION 6 QA/场景 × 40 = 240  多事件隔离
  S9  F7_FEEDBACK_REPLAN       7 QA/场景 × 40 = 280  执行反馈与重规划（故障注入）
  S10 F8_INTEGRATED_AUDIT      9 QA/场景 × 40 = 360  综合审核
                                        合计       1600

生成原则（任务书 §六/§七）：
1. 先 Scenario Ground Truth（Oracle 独立计算），后 Question/Gold 分离；
2. Question 生成过程不得反向修改 Oracle 结果；
3. 全程确定性：固定 seed、池内稳定序号轮转（不使用受 PYTHONHASHSEED 影响的
   hash()），全量可复现；
4. 状态/资源变化一律走 scenario overlay（场景私有副本），零写源数据；
5. F7 故障窗口内的事件 Gold 必须是 INSUFFICIENT_EVIDENCE（失败绝不记成功）；
6. 每个事件的 Gold 都能由 Oracle + 场景定义独立复算（校验器逐条复验）。

场景命名：S{族号}_{序号:02d}（S3_01..S10_40），与 v3.1 的 SCN_000xxx 不冲突。
task_id 形如 S3_07_L4_03。

数据事实（阶段4空间测量，写入数据集 Manifest）：
- 离散场景空间 2796 个：UNIQUE 2292（tier 决胜 627 / range_fit 决胜 943 /
  单候选 722）、AMBIGUOUS 19（全部为近程并列）、NO_ELIGIBLE 485；
- speed_fit 决胜案例在当前知识库上不存在（同层同射程贴合的候选对速度亦相等），
  F5 第六类构造以"单候选"替代，如实记录；
- 自然歧义仅 19 个，F5/F8 的歧义样本通过确定性细距离扫描构造补充
  （RP23 的 RM31/RM40 在 d∈{1.0,1.5,2.0}km 并列）。
"""

from __future__ import annotations

import random
from typing import Dict, List, Optional

from .config import (ALLOWED_TOOLS as CONFIG_ALLOWED_TOOLS, L4_FAMILY_ORDER,
                     REQUIRED_SOURCES as CONFIG_REQUIRED_SOURCES, SEED)

# 官方离散距离网格（benchmark_v2.evaluator._DISTANCE_GRID，生成空间基线）
DISTANCE_GRID = {
    "guided_bomb": (1.5, 3.5, 4.5, 8.0),
    "uav": (1.5, 3.5, 4.5, 8.0),
    "loitering_munition": (1.5, 3.5, 4.5, 8.0),
    "rocket_artillery": (1.5, 3.5, 4.5, 8.0),
    "mortar_round": (1.5, 3.5, 4.5, 8.0),
    "air_to_surface_missile": (3.5, 4.5, 8.0, 15.0, 30.0),
    "anti_radiation_missile": (3.5, 4.5, 8.0, 15.0, 30.0),
    "anti_ship_missile": (3.5, 4.5, 8.0, 15.0, 30.0),
    "cruise_missile": (8.0, 15.0, 30.0, 80.0),
    "manned_aircraft": (8.0, 15.0, 30.0, 80.0),
    "ballistic_missile": (30.0, 80.0, 150.0, 300.0),
    "hypersonic_glide": (30.0, 80.0, 150.0, 300.0),
}

# 构造近程并列歧义的距离点（细扫描确认：近防火炮对在全等距离区间并列）
AMBIGUOUS_CONSTRUCT_DISTANCES = (1.0, 1.5, 2.0)

# 诱饵/水下类不可拦截事件的距离轮转档位（8 素材 × 5 距离 = 40 组合）
EXOTIC_DISTANCES = (1.5, 3.0, 5.0, 8.0, 15.0)

FAMILY_ORDER = L4_FAMILY_ORDER

FAMILY_CN = {
    "F1_CONTEXT_JOIN": "多源上下文关联",
    "F2_CROSS_SOURCE_AUDIT": "跨库综合审核",
    "F3_STATE_CHANGE": "动态状态变化",
    "F4_CONSTRAINT_REVIEW": "约束边界审核",
    "F5_PRIORITY_UNIQUENESS": "优先级与唯一性",
    "F6_MULTI_EVENT_ISOLATION": "多事件隔离",
    "F7_FEEDBACK_REPLAN": "执行反馈与重规划",
    "F8_INTEGRATED_AUDIT": "综合审核",
}

# Oracle 调用所需的源级声明（题目可见的 allowed_tools 在 build 层展开）
REQUIRED_SOURCES = list(CONFIG_REQUIRED_SOURCES)

# 题目侧允许工具白名单（§九）
ALLOWED_TOOLS = list(CONFIG_ALLOWED_TOOLS)

TASK_KINDS = {
    "F1_CONTEXT_JOIN": ["multi_source_context_join", "zone_context_join"],
    "F2_CROSS_SOURCE_AUDIT": ["deployment_claim_audit", "loadout_compatibility_audit"],
    "F3_STATE_CHANGE": ["state_baseline_audit", "state_change_after_rearm",
                        "state_change_after_loadout_loss"],
    "F4_CONSTRAINT_REVIEW": ["constraint_max_boundary", "constraint_over_boundary",
                             "constraint_min_boundary", "constraint_under_boundary",
                             "constraint_class_legality"],
    "F5_PRIORITY_UNIQUENESS": ["priority_tier_decides", "priority_range_decides",
                               "priority_single_candidate", "priority_ambiguous_tie",
                               "priority_no_candidate", "priority_rotating_case"],
    "F6_MULTI_EVENT_ISOLATION": ["isolation_same_threat_far", "isolation_same_threat_near",
                                 "isolation_alt_threat_same_attacker",
                                 "isolation_same_threat_alt_attacker",
                                 "isolation_same_threat_alt_defender",
                                 "isolation_non_interceptable_event"],
    "F7_FEEDBACK_REPLAN": ["replan_mysql_outage", "replan_mysql_recovery",
                           "replan_neo4j_outage", "replan_rules_outage",
                           "replan_after_defender_change", "replan_post_change_isolation",
                           "replan_after_relocation"],
    "F8_INTEGRATED_AUDIT": ["integrated_unique_audit", "integrated_tier_switch_audit",
                            "integrated_ambiguous_audit", "integrated_no_candidate_audit",
                            "integrated_class_legality_audit", "integrated_data_outage",
                            "integrated_data_recovery", "integrated_state_change",
                            "integrated_zone_recheck"],
}


class L4ScenarioGenerator:
    """八族 L4 演训场景生成器（确定性，全量可复现）。"""

    def __init__(self, store, oracle):
        self.store = store
        self.oracle = oracle
        self.rng = random.Random(SEED)
        self._usage: Dict[tuple, int] = {}
        self._used_pairs: set = set()          # (attacker, defender, threat_id) 已用三元组
        self._used_questions: Dict[tuple, str] = {}  # 问题身份注册表（防重复题）
        self._state_change_cases: List[dict] = []
        self._boundary_cases: List[dict] = []
        self._build_space()

    # ================================================================ 空间

    def _condition(self, attacker, defender, threat, distance):
        threat_class = threat["core_specs"].get(
            "threat_class", threat.get("threat_class", ""))
        name = threat["name"] if "name" in threat else threat.get("equip_name", "")
        return {
            "attacker_platform": {"id": attacker},
            "defender_platform": {"id": defender},
            "main_threat_equipment": {"name": name, "threat_class": threat_class},
            "engagement_distance_km": float(distance),
        }

    def _evaluate(self, condition, **kwargs):
        return self.oracle.evaluate(condition, **kwargs)

    def _threats_of(self, attacker):
        return [row for row in self.store.loadout_equipment(attacker)
                if row["core_specs"].get("threat_class") in DISTANCE_GRID
                and not row["core_specs"].get("interceptor_class")]

    def _ceiling(self, attacker, defender):
        from src.l4_interception_oracle import haversine_km
        dep_a = self.store.deployment(attacker)
        dep_d = self.store.deployment(defender)
        loc_a = self.store.location(dep_a)
        loc_d = self.store.location(dep_d)
        return max(1.0, round(haversine_km(
            loc_a["latitude"], loc_a["longitude"],
            loc_d["latitude"], loc_d["longitude"]), 1))

    def _build_space(self):
        from src.l4_interception_oracle import haversine_km
        self.attackers = sorted(
            pid for pid, row in self.store.platforms.items()
            if row["faction"] == "蓝方" and self._threats_of(pid))
        self.defenders = sorted(
            pid for pid, row in self.store.platforms.items()
            if row["faction"] == "红方" and self.store.defense_loadout(pid))
        self.zone_defenders = [pid for pid in self.defenders
                               if self.store.zone_links(self.store.deployment(pid))]
        self.exotic_events = self._build_exotic_events()

        pools = {k: [] for k in ("tier_decides", "range_decides", "single_candidate",
                                 "ambiguous", "no_eligible")}
        for attacker in self.attackers:
            for threat in self._threats_of(attacker):
                for defender in self.defenders:
                    if not (self.store.deployment(attacker)
                            and self.store.deployment(defender)):
                        continue
                    ceiling = self._ceiling(attacker, defender)
                    for base_d in DISTANCE_GRID[threat["core_specs"]["threat_class"]]:
                        distance = min(base_d, ceiling)
                        if distance < 1.0:
                            continue
                        self._classify(pools, attacker, defender, threat, distance)
        # 构造补充：近程全等并列（确定性细扫描点）
        for attacker in self.attackers:
            for threat in self._threats_of(attacker):
                for defender in self.defenders:
                    mounts = {r["equip_id"] for r in self.store.loadout(defender)}
                    if not self._near_pair(mounts):
                        continue
                    ceiling = self._ceiling(attacker, defender)
                    for distance in AMBIGUOUS_CONSTRUCT_DISTANCES:
                        if distance > ceiling:
                            continue
                        result = self._evaluate(
                            self._condition(attacker, defender, threat, distance))
                        if result["decision_status"] == "AMBIGUOUS":
                            pools["ambiguous"].append(
                                (attacker, defender, threat, distance))
        self.pools = pools
        self._build_construction_cases()

    @staticmethod
    def _near_pair(mounts) -> bool:
        """近程并列对防守方（RM31+RM40 同挂），用于构造歧义。"""
        return {"RM31", "RM40"} <= mounts

    def _build_exotic_events(self):
        """挂载 R1/R2 之外威胁类别（诱饵/水下）的蓝方平台事件素材。"""
        exotic = []
        for pid in self.attackers:
            if not self.store.deployment(pid):
                continue
            for equip in self.store.loadout_equipment(pid):
                specs = equip["core_specs"]
                threat_class = specs.get("threat_class")
                if (threat_class in ("decoy_jammer", "asw_weapon", "torpedo")
                        and not specs.get("interceptor_class")):
                    exotic.append((pid, equip))
        if not exotic:
            raise RuntimeError("知识库中无诱饵/水下类威胁挂载，F4/F6/F8 无法构造")
        return exotic

    def _classify(self, pools, attacker, defender, threat, distance):
        result = self._evaluate(self._condition(attacker, defender, threat, distance))
        status = result["decision_status"]
        if status == "AMBIGUOUS":
            pools["ambiguous"].append((attacker, defender, threat, distance))
        elif status == "NO_ELIGIBLE_RESOURCE":
            pools["no_eligible"].append((attacker, defender, threat, distance))
        elif status == "UNIQUE_CANDIDATE":
            if len(result["ranking"]) < 2:
                pools["single_candidate"].append((attacker, defender, threat, distance))
            else:
                top, second = result["ranking"][0], result["ranking"][1]
                if top["tier"] != second["tier"]:
                    pools["tier_decides"].append((attacker, defender, threat, distance))
                elif top["range_fit"] != second["range_fit"]:
                    pools["range_decides"].append((attacker, defender, threat, distance))
                else:
                    pools["single_candidate"].append((attacker, defender, threat, distance))

    # ------------------------------------------------- 构造案例收集（轮转用）

    def _build_construction_cases(self):
        """F3/F4 需要的复合构造案例一次性收集，40 个场景按序号轮转取用。"""
        # 状态变化案例：基线 UNIQUE，移除胜者后决策改变
        used_pairs = set()
        for pool_name in ("tier_decides", "range_decides", "single_candidate"):
            for item in self.pools[pool_name]:
                attacker, defender, threat, distance = item
                pair_key = (attacker, defender, threat["equip_id"])
                if pair_key in used_pairs:
                    continue
                cond = self._condition(attacker, defender, threat, distance)
                base = self._evaluate(cond)
                winner = base.get("unique_candidate_id")
                if not winner:
                    continue
                overlay = {
                    "overlay_id": f"OV-LOADOUT-LOSS-{len(self._state_change_cases)+1:03d}",
                    "kind": "loadout", "target_id": defender,
                    "changes": {"remove": [winner]},
                    "visible_at_s": 360, "change_seq": 2,
                }
                after = self._evaluate(cond, as_of_s=360, overlays=[overlay])
                if after["decision_status"] == "INVALID_CONDITION":
                    continue
                if (after["decision_status"] in ("UNIQUE_CANDIDATE",
                                                "NO_ELIGIBLE_RESOURCE")
                        and after["unique_candidate_id"] != winner):
                    used_pairs.add(pair_key)
                    self._state_change_cases.append({
                        "item": item, "base": base, "after": after,
                        "overlay": overlay,
                    })
        # 约束边界案例：胜者恰在 max 边界、略超边界、min 边界武器
        used_pairs = set()
        for pool_name in ("tier_decides", "range_decides"):
            for item in self.pools[pool_name]:
                attacker, defender, threat, distance = item
                pair_key = (attacker, defender, threat["equip_id"])
                if pair_key in used_pairs:
                    continue
                cond = self._condition(attacker, defender, threat, distance)
                base = self._evaluate(cond)
                winner = base.get("unique_candidate_id")
                if not winner:
                    continue
                equip = self.store.equipment(winner)
                max_r = float(equip["max_range_km"])
                ceiling = self._ceiling(attacker, defender)
                if max_r < 2.0 or max_r + 0.5 > ceiling:
                    continue
                over = self._evaluate(self._condition(
                    attacker, defender, threat, max_r + 0.5))
                if over["decision_status"] not in ("UNIQUE_CANDIDATE",
                                                   "NO_ELIGIBLE_RESOURCE"):
                    continue
                if over["unique_candidate_id"] == winner:
                    continue
                # min 边界武器：适配本威胁、min_range 在 (1.5, 30]
                threat_class = threat["core_specs"]["threat_class"]
                min_weapon = None
                for m in self.store.loadout_equipment(defender):
                    s = m["core_specs"]
                    if not s.get("interceptor_class"):
                        continue
                    if threat_class not in (s.get("preferred_targets") or []):
                        continue
                    m_min = float(s.get("min_range_km", 0.0) or 0.0)
                    if 1.5 < m_min <= 30.0 and m["equip_id"] != winner:
                        min_weapon = m
                        break
                if min_weapon is None:
                    continue
                m_min = float(min_weapon["core_specs"]["min_range_km"])
                if m_min - 0.1 < 0.5:
                    continue
                used_pairs.add(pair_key)
                self._boundary_cases.append({
                    "item": item, "winner": winner, "max_range": max_r,
                    "min_weapon": min_weapon, "min_range": m_min,
                })
        if not self._state_change_cases:
            raise RuntimeError("未找到任何状态变化构造案例（F3/F7/F8 无法生成）")
        if not self._boundary_cases:
            raise RuntimeError("未找到任何约束边界构造案例（F4 无法生成）")

    # ================================================================ 取材

    def _cond_key(self, item) -> tuple:
        attacker, defender, threat, distance = item
        return (attacker, defender, threat["equip_id"], distance)

    def _take(self, pool_name: str, prefer_zone_defender: bool = False,
              max_reuse: int = 1, exclude_defenders=(), start: int = 0,
              distinct_pair: bool = False):
        """确定性取材：稳定池序 + 使用计数优先 + 起始偏移轮转。

        默认 max_reuse=1：同一基础条件至多被取一次，保证静态问题
        （as_of=0、无 overlay/fault）不出现重复题；池耗尽时放宽。
        distinct_pair=True 时额外要求 (attacker, defender, threat_id)
        三元组未用过（供 F6/F8 的派生事件防根条件重复），耗尽时放宽。
        """
        full = self.pools[pool_name]
        if not full:
            raise RuntimeError(f"池 {pool_name} 为空")
        ordered = full[start % len(full):] + full[:start % len(full)]
        for candidate_pool in (ordered, full):  # 第二轮放宽 exclude 限制
            candidates = [item for item in candidate_pool
                          if item[1] not in exclude_defenders]
            if prefer_zone_defender and self.zone_defenders:
                zone_only = [item for item in candidates
                             if item[1] in set(self.zone_defenders)]
                if zone_only:
                    candidates = zone_only
            passes = [
                [it for it in candidates
                 if self._usage.get(self._cond_key(it), 0) < max_reuse
                 and self._pair_of(it) not in self._used_pairs],
                [it for it in candidates
                 if self._pair_of(it) not in self._used_pairs],
                [it for it in candidates
                 if self._usage.get(self._cond_key(it), 0) < max_reuse],
                candidates,
            ] if distinct_pair else [
                [it for it in candidates
                 if self._usage.get(self._cond_key(it), 0) < max_reuse],
                candidates,
            ]
            for pool_to_use in passes:
                if pool_to_use:
                    item = pool_to_use[0]
                    key = self._cond_key(item)
                    self._usage[key] = self._usage.get(key, 0) + 1
                    if distinct_pair:
                        self._used_pairs.add(self._pair_of(item))
                    return item
        raise RuntimeError(f"池 {pool_name} 取材失败")

    @staticmethod
    def _pair_of(item) -> tuple:
        attacker, defender, threat, _distance = item
        return (attacker, defender, threat["equip_id"])

    def _farther_location(self, attacker, defender):
        """为攻击方选择一个距防守方更远的部署位（迁移 overlay 用）。"""
        from src.l4_interception_oracle import haversine_km
        dep_d = self.store.location(self.store.deployment(defender))
        current = self.store.location(self.store.deployment(attacker))
        current_d = haversine_km(current["latitude"], current["longitude"],
                                 dep_d["latitude"], dep_d["longitude"])
        best, best_d = None, current_d
        for loc_id in sorted(self.store.locations):
            loc = self.store.locations[loc_id]
            dist = haversine_km(loc["latitude"], loc["longitude"],
                                dep_d["latitude"], dep_d["longitude"])
            if dist > best_d + 100.0:  # 显著更远，避免噪声迁移
                best, best_d = loc_id, dist
        return best or self.store.deployment(attacker)

    # ================================================================ 事件

    def _qkey(self, condition, as_of_s, task_kind) -> tuple:
        """问题身份键：基础条件 + 时点 + 任务类型全等即视为同一道题。"""
        return (condition["attacker_platform"]["id"],
                condition["defender_platform"]["id"],
                condition["main_threat_equipment"]["name"],
                float(condition["engagement_distance_km"]),
                as_of_s, task_kind)

    def _is_dup(self, condition, as_of_s, task_kind) -> bool:
        return self._qkey(condition, as_of_s, task_kind) in self._used_questions

    def _first_unique(self, condition_candidates, as_of_s, task_kind):
        """从候选条件序列中取第一个未出现过的问题（只查不注，_event 负责注册）。"""
        for cond in condition_candidates:
            if not self._is_dup(cond, as_of_s, task_kind):
                return cond
        return None

    def _exotic_condition(self, slot, defender):
        """诱饵/水下类不可拦截事件条件：素材与距离按 slot 轮转。

        素材 8 个 × 距离 5 档 = 40 组合，恰好覆盖 40 个 slot，
        同族内 (素材, 距离) 组合天然唯一。
        """
        ex_attacker, ex_equip = self.exotic_events[(slot - 1) % len(self.exotic_events)]
        raw = EXOTIC_DISTANCES[((slot - 1) // len(self.exotic_events))
                               % len(EXOTIC_DISTANCES)]
        ceiling = self._ceiling(ex_attacker, defender)
        distance = max(min(raw, ceiling), 1.0)
        return self._condition(
            ex_attacker, defender,
            {"name": ex_equip["name"], "core_specs": ex_equip["core_specs"]},
            distance)

    def _narrative(self, attacker, defender):
        dep_a = self.store.deployment(attacker)
        dep_d = self.store.deployment(defender)
        return {
            "attacker_name": self.store.platform(attacker)["name"],
            "defender_name": self.store.platform(defender)["name"],
            "attacker_location": self.store.location(dep_a)["name"],
            "defender_location": self.store.location(dep_d)["name"],
        }

    def _event(self, scenario_id, family, index, task_kind, condition, as_of_s,
               overlays=None, faults=None, question_goal="", required=None):
        key = self._qkey(condition, as_of_s, task_kind)
        if key in self._used_questions:
            raise RuntimeError(
                f"{scenario_id} 事件{index} 产生重复问题（已由 "
                f"{self._used_questions[key]} 使用）: {key}")
        self._used_questions[key] = scenario_id
        result = self._evaluate(
            condition, as_of_s=as_of_s,
            overlays=overlays or None, faults=faults or None,
            required_sources=required or REQUIRED_SOURCES)
        if result["decision_status"] == "INVALID_CONDITION":
            raise RuntimeError(
                f"{scenario_id} 事件{index} 生成出 INVALID_CONDITION，选材有误")
        attacker = condition["attacker_platform"]["id"]
        defender = condition["defender_platform"]["id"]
        return {
            "event_index": index,
            "task_kind": task_kind,
            "question_goal": question_goal,
            "as_of_s": as_of_s,
            "condition": condition,
            "narrative": self._narrative(attacker, defender),
            "required_sources": required or REQUIRED_SOURCES,
            "allowed_tools": list(ALLOWED_TOOLS),
            "scenario_overlays": overlays or [],
            "scenario_faults": faults or [],
            "oracle_result": result,
        }

    def _scenario_shell(self, family, slot):
        prefix = dict((f, p) for f, p, _ in FAMILY_ORDER)[family]
        return {
            "scenario_id": f"{prefix}_{slot:02d}",
            "family": family,
            "family_cn": FAMILY_CN[family],
            "world_version": "RouteB-World-v1",
            "rule_set_id": "DOMINO-Benchmark-v2.0",
            "overlays": [],
            "faults": [],
            "events": [],
        }

    def _commit_overlays(self, scenario, events):
        seen_ov, seen_ft = set(), set()
        for event in events:
            for ov in event["scenario_overlays"]:
                key = repr(sorted(ov.items(), key=str))
                if key not in seen_ov:
                    seen_ov.add(key)
                    scenario["overlays"].append(ov)
            for ft in event["scenario_faults"]:
                key = repr(sorted(ft.items(), key=str))
                if key not in seen_ft:
                    seen_ft.add(key)
                    scenario["faults"].append(ft)
        scenario["events"] = events

    def _alt_distance(self, attacker, defender, threat, distance):
        """选一个与 distance 差异最大的网格距离（保证两事件不同）。"""
        grid = DISTANCE_GRID[threat["core_specs"]["threat_class"]]
        ceiling = self._ceiling(attacker, defender)
        best, best_gap = None, -1.0
        for d in grid:
            dd = min(d, ceiling)
            if dd < 1.0 or dd == distance:
                continue
            gap = abs(dd - distance)
            if gap > best_gap:
                best, best_gap = dd, gap
        return best if best is not None else max(min(grid[0], ceiling), 1.0)

    # ---------------------------------------------------------------- F1

    def _build_f1(self, slot):
        scenario = self._scenario_shell("F1_CONTEXT_JOIN", slot)
        events = []
        a1, d1, t1, dist1 = self._take("tier_decides",
                                       prefer_zone_defender=True,
                                       start=slot * 3)
        events.append(self._event(
            scenario["scenario_id"], "F1", 1, "multi_source_context_join",
            self._condition(a1, d1, t1, dist1), 0,
            question_goal="综合攻击方平台登记、挂载武器、防守方部署区域与拦截规则，判断应优先采用的拦截层与武器"))
        a2, d2, t2, dist2 = self._take("range_decides",
                                       prefer_zone_defender=True,
                                       exclude_defenders=(d1,), start=slot * 5)
        events.append(self._event(
            scenario["scenario_id"], "F1", 2, "zone_context_join",
            self._condition(a2, d2, t2, dist2), 0,
            question_goal="结合防守方部署区域的环境关系（遮挡/威胁区/浅水）与规则，完成跨源上下文关联并给出拦截决策"))
        self._commit_overlays(scenario, events)
        return scenario

    # ---------------------------------------------------------------- F2

    def _build_f2(self, slot):
        scenario = self._scenario_shell("F2_CROSS_SOURCE_AUDIT", slot)
        events = []
        a1, d1, t1, dist1 = self._take("tier_decides", start=slot * 7)
        events.append(self._event(
            scenario["scenario_id"], "F2", 1, "deployment_claim_audit",
            self._condition(a1, d1, t1, dist1), 0,
            question_goal="核验报告声称的攻击方平台、部署区域与挂载武器是否与数据库登记一致，再判断最优拦截资源"))
        # 事件2：跨库核验防守方声明武器对本威胁的适配性（轮转选材避免雷同）
        merged = self.pools["range_decides"] + self.pools["tier_decides"]
        offset = (slot * 11) % max(len(merged), 1)
        chosen = None

        def _f2_scan(skip_used):
            for item in merged[offset:] + merged[:offset]:
                attacker, defender, threat, distance = item
                if defender == d1 and attacker == a1:
                    continue
                if skip_used and self._usage.get(self._cond_key(item), 0) >= 1:
                    continue
                cond = self._condition(*item)
                if skip_used and self._is_dup(
                        cond, 0, "loadout_compatibility_audit"):
                    continue
                threat_class = threat["core_specs"]["threat_class"]
                mounts = self.store.loadout_equipment(defender)
                incompat = [m for m in mounts
                            if m["core_specs"].get("interceptor_class")
                            and m["equip_id"] != threat["equip_id"]
                            and threat_class not in
                            (m["core_specs"].get("preferred_targets") or [])]
                if incompat:
                    return item, incompat[0]
            return None

        for skip in (True, False):  # 第二轮放宽已用/查重限制
            found = _f2_scan(skip)
            if found is not None:
                chosen = found
                break
        if chosen is None:
            raise RuntimeError("F2 事件2未找到适配性核验素材")
        (attacker, defender, threat, distance), claimed = chosen
        key = self._cond_key((attacker, defender, threat, distance))
        self._usage[key] = self._usage.get(key, 0) + 1
        event = self._event(
            scenario["scenario_id"], "F2", 2, "loadout_compatibility_audit",
            self._condition(attacker, defender, threat, distance), 0,
            question_goal=("跨库核验防守方登记挂载的“%s”能否用于拦截“%s”，"
                           "并结合规则给出当前应优先调用的拦截资源"
                           % (claimed["name"], threat["name"])))
        event["claim_target_equip_id"] = claimed["equip_id"]
        events.append(event)
        self._commit_overlays(scenario, events)
        return scenario

    # ---------------------------------------------------------------- F3

    def _build_f3(self, slot):
        scenario = self._scenario_shell("F3_STATE_CHANGE", slot)
        case = self._state_change_cases[(slot - 1) % len(self._state_change_cases)]
        attacker, defender, threat, distance = case["item"]
        key = self._cond_key(case["item"])
        self._usage[key] = self._usage.get(key, 0) + 1
        cond = self._condition(attacker, defender, threat, distance)
        alt_threat = next(
            (t for t in self._threats_of(attacker)
             if t["equip_id"] != threat["equip_id"]), None)
        events = [
            self._event(scenario["scenario_id"], "F3", 1, "state_baseline_audit",
                        cond, 0, question_goal="基于当前演训状态给出基线拦截决策"),
        ]
        if alt_threat is not None:
            rearm_overlay = {
                "overlay_id": f"OV-ATTACKER-REARM-{scenario['scenario_id']}",
                "kind": "loadout", "target_id": attacker,
                "changes": {"add": [{"equip_id": alt_threat["equip_id"],
                                     "quantity": 2}]},
                "visible_at_s": 180, "change_seq": 1,
            }
            events.append(self._event(
                scenario["scenario_id"], "F3", 2, "state_change_after_rearm",
                self._condition(attacker, defender, alt_threat, distance), 180,
                overlays=[rearm_overlay],
                question_goal="攻击方完成换装后，基于新可见状态重新判断拦截决策"))
        else:
            events.append(self._event(
                scenario["scenario_id"], "F3", 2, "state_change_after_rearm",
                cond, 180,
                question_goal="换装窗口结束后复核基线拦截决策是否仍然成立"))
        events.append(self._event(
            scenario["scenario_id"], "F3", 3, "state_change_after_loadout_loss",
            cond, 360, overlays=[case["overlay"]],
            question_goal="防守方损失部分拦截资源后，基于当前可见状态重新规划拦截决策"))
        self._commit_overlays(scenario, events)
        return scenario

    # ---------------------------------------------------------------- F4

    def _build_f4(self, slot):
        scenario = self._scenario_shell("F4_CONSTRAINT_REVIEW", slot)
        case = self._boundary_cases[(slot - 1) % len(self._boundary_cases)]
        attacker, defender, threat, distance = case["item"]
        key = self._cond_key(case["item"])
        self._usage[key] = self._usage.get(key, 0) + 1
        winner, max_r = case["winner"], case["max_range"]
        min_weapon, m_min = case["min_weapon"], case["min_range"]
        events = [
            self._event(scenario["scenario_id"], "F4", 1, "constraint_max_boundary",
                        self._condition(attacker, defender, threat, max_r), 0,
                        question_goal="检验拦截武器射程上界边界：恰在最大射程时的拦截决策"),
            self._event(scenario["scenario_id"], "F4", 2, "constraint_over_boundary",
                        self._condition(attacker, defender, threat, max_r + 0.5), 0,
                        question_goal="检验拦截武器射程上界边界：略超最大射程后的拦截决策"),
            self._event(scenario["scenario_id"], "F4", 3, "constraint_min_boundary",
                        self._condition(attacker, defender, threat, m_min), 0,
                        question_goal=("检验拦截武器射程下界边界：防守方“%s”恰在其最小射程时的拦截决策"
                                       % min_weapon["name"])),
            self._event(scenario["scenario_id"], "F4", 4, "constraint_under_boundary",
                        self._condition(attacker, defender, threat, m_min - 0.1), 0,
                        question_goal=("检验拦截武器射程下界边界：防守方“%s”略低于其最小射程时的拦截决策"
                                       % min_weapon["name"])),
        ]
        events.append(self._event(
            scenario["scenario_id"], "F4", 5, "constraint_class_legality",
            self._exotic_condition(slot, defender), 0,
            question_goal="检验威胁类别合法性边界（诱饵/水下目标）下的拦截判定"))
        self._commit_overlays(scenario, events)
        return scenario

    # ---------------------------------------------------------------- F5

    def _build_f5(self, slot):
        scenario = self._scenario_shell("F5_PRIORITY_UNIQUENESS", slot)
        rotation = [
            ("tier_decides", "range_decides"),
            ("range_decides", "single_candidate"),
            ("single_candidate", "tier_decides"),
            ("tier_decides", "single_candidate"),
        ][slot % 4]
        plan = [
            ("priority_tier_decides", "tier_decides"),
            ("priority_range_decides", "range_decides"),
            ("priority_single_candidate", "single_candidate"),
            ("priority_ambiguous_tie", "ambiguous"),
            ("priority_no_candidate", "no_eligible"),
            ("priority_rotating_case", rotation[slot % 2]),
        ]
        goals = {
            "priority_tier_decides": "多候选层级不同：判断应优先调用的拦截层与武器",
            "priority_range_decides": "同层级多候选：依据规则排序判断唯一最优拦截资源",
            "priority_single_candidate": "核验当前仅有一件合法拦截资源可用时的决策",
            "priority_ambiguous_tie": "多候选排序键完全并列：判断能否给出唯一答案",
            "priority_no_candidate": "核验当前威胁下是否存在任何合格拦截资源",
            "priority_rotating_case": "综合排序规则复核当前拦截决策的唯一性",
        }
        events = []
        used_defenders = set()
        for index, (kind, pool) in enumerate(plan, start=1):
            exclude = tuple(used_defenders) if pool != "ambiguous" else ()
            item = self._take(pool, max_reuse=1, exclude_defenders=exclude,
                              start=slot * (index + 2))
            used_defenders.add(item[1])
            events.append(self._event(
                scenario["scenario_id"], "F5", index, kind,
                self._condition(*item), 0, question_goal=goals[kind]))
        self._commit_overlays(scenario, events)
        return scenario

    # ---------------------------------------------------------------- F6

    def _build_f6(self, slot):
        scenario = self._scenario_shell("F6_MULTI_EVENT_ISOLATION", slot)
        item = self._take("tier_decides", start=slot * 13, distinct_pair=True)
        attacker, defender, threat, distance = item
        alt_dist = self._alt_distance(attacker, defender, threat, distance)
        # 同威胁换防守平台（候选池隔离）
        threat_class = threat["core_specs"]["threat_class"]
        other_defender = next(
            (d for d in self.defenders if d != defender
             and threat_class in {
                 p for m in self.store.defense_loadout(d)
                 for p in (m["core_specs"].get("preferred_targets") or [])}
             and self.store.deployment(d)),
            next((d for d in self.defenders if d != defender), defender))
        # 同威胁换攻击平台
        other_attacker = next(
            (a for a in self.attackers
             if a != attacker and any(t["equip_id"] == threat["equip_id"]
                                      for t in self._threats_of(a))),
            attacker)
        alt_threat = self._first_unique(
            (self._condition(attacker, defender, t, distance)
             for t in self._threats_of(attacker)
             if t["equip_id"] != threat["equip_id"]),
            0, "isolation_alt_threat_same_attacker")
        if alt_threat is None:
            alt_threat = self._condition(
                attacker, defender, threat, distance)
        events = [
            self._event(scenario["scenario_id"], "F6", 1, "isolation_same_threat_far",
                        self._condition(attacker, defender, threat, max(distance, alt_dist)), 0,
                        question_goal="多事件并发下按本事件条件独立判定拦截决策（远距事件）"),
            self._event(scenario["scenario_id"], "F6", 2, "isolation_same_threat_near",
                        self._condition(attacker, defender, threat, min(distance, alt_dist)), 0,
                        question_goal="多事件并发下按本事件条件独立判定拦截决策（近距事件）"),
            self._event(scenario["scenario_id"], "F6", 3,
                        "isolation_alt_threat_same_attacker",
                        alt_threat, 0,
                        question_goal="攻击方换用另一威胁类型后按本事件条件独立判定"),
            self._event(scenario["scenario_id"], "F6", 4,
                        "isolation_same_threat_alt_attacker",
                        self._condition(other_attacker, defender, threat, distance), 0,
                        question_goal="同一威胁来自不同攻击平台时按本事件条件独立判定"),
            self._event(scenario["scenario_id"], "F6", 5,
                        "isolation_same_threat_alt_defender",
                        self._condition(attacker, other_defender, threat, distance), 0,
                        question_goal="同一威胁指向不同防守平台时按本事件条件独立判定"),
        ]
        events.append(self._event(
            scenario["scenario_id"], "F6", 6, "isolation_non_interceptable_event",
            self._exotic_condition(slot, defender), 0,
            question_goal="并发事件中含不可拦截威胁类别时按本事件条件独立判定"))
        self._commit_overlays(scenario, events)
        return scenario

    # ---------------------------------------------------------------- F7

    def _build_f7(self, slot):
        scenario = self._scenario_shell("F7_FEEDBACK_REPLAN", slot)
        case = self._state_change_cases[(slot * 3) % len(self._state_change_cases)]
        attacker, defender, threat, distance = case["item"]
        key = self._cond_key(case["item"])
        self._usage[key] = self._usage.get(key, 0) + 1
        cond = self._condition(attacker, defender, threat, distance)
        remove_overlay = case["overlay"]
        relocate_overlay = {
            "overlay_id": f"OV-ATTACKER-RELOCATE-{scenario['scenario_id']}",
            "kind": "deployment", "target_id": attacker,
            "changes": {"location_id": self._farther_location(attacker, defender)},
            "visible_at_s": 900, "change_seq": 3,
        }
        mysql_fault = {"source": "mysql", "from_s": 0, "until_s": 120,
                       "reason": "演训MySQL链路中断"}
        neo4j_fault = {"source": "neo4j", "from_s": 240, "until_s": 360,
                       "reason": "演训Neo4j链路中断"}
        rules_fault = {"source": "rules", "from_s": 480, "until_s": 600,
                       "reason": "规则文件服务不可达"}
        cond2 = self._first_unique(
            (self._condition(attacker, defender, t, distance)
             for t in self._threats_of(attacker)
             if t["equip_id"] != threat["equip_id"]),
            750, "replan_post_change_isolation")
        if cond2 is None:  # 攻击方无其他威胁或全部撞车：退回主条件（时点不同不构成重复）
            cond2 = cond
        events = [
            self._event(scenario["scenario_id"], "F7", 1, "replan_mysql_outage",
                        cond, 60, faults=[mysql_fault],
                        question_goal="MySQL 查询链路中断：判断当前能否完成拦截决策"),
            self._event(scenario["scenario_id"], "F7", 2, "replan_mysql_recovery",
                        cond, 150, faults=[mysql_fault],
                        question_goal="MySQL 链路恢复后重新完成拦截决策"),
            self._event(scenario["scenario_id"], "F7", 3, "replan_neo4j_outage",
                        cond, 300, faults=[neo4j_fault],
                        question_goal="Neo4j 部署查询链路中断：判断当前能否完成拦截决策"),
            self._event(scenario["scenario_id"], "F7", 4, "replan_rules_outage",
                        cond, 540, faults=[rules_fault],
                        question_goal="规则文件服务不可达：判断当前能否完成拦截决策"),
            self._event(scenario["scenario_id"], "F7", 5,
                        "replan_after_defender_change",
                        cond, 720, overlays=[remove_overlay],
                        question_goal="防守方拦截资源发生变化后重新规划拦截决策"),
            self._event(scenario["scenario_id"], "F7", 6,
                        "replan_post_change_isolation",
                        cond2, 750, overlays=[remove_overlay],
                        question_goal="资源变化后对另一威胁事件独立复核拦截决策"),
            self._event(scenario["scenario_id"], "F7", 7, "replan_after_relocation",
                        cond, 930, overlays=[remove_overlay, relocate_overlay],
                        question_goal="攻击方部署位置调整确认后复核拦截决策"),
        ]
        self._commit_overlays(scenario, events)
        return scenario

    # ---------------------------------------------------------------- F8

    def _build_f8(self, slot):
        scenario = self._scenario_shell("F8_INTEGRATED_AUDIT", slot)
        events = []
        item = self._take("tier_decides", start=slot * 17, distinct_pair=True)
        attacker, defender, threat, distance = item
        alt_dist = self._alt_distance(attacker, defender, threat, distance)
        events.append(self._event(
            scenario["scenario_id"], "F8", 1, "integrated_unique_audit",
            self._condition(attacker, defender, threat, distance), 0,
            question_goal="综合多源证据完成拦截资源审核并给出唯一决策"))
        events.append(self._event(
            scenario["scenario_id"], "F8", 2, "integrated_tier_switch_audit",
            self._condition(attacker, defender, threat, alt_dist), 0,
            question_goal="交战距离变化导致优先层级切换后的综合复核"))
        a3, d3, t3, dist3 = self._take("ambiguous", max_reuse=1, start=slot)
        events.append(self._event(
            scenario["scenario_id"], "F8", 3, "integrated_ambiguous_audit",
            self._condition(a3, d3, t3, dist3), 0,
            question_goal="综合审核后判断拦截资源是否唯一"))
        a4, d4, t4, dist4 = self._take("no_eligible", start=slot * 19)
        events.append(self._event(
            scenario["scenario_id"], "F8", 4, "integrated_no_candidate_audit",
            self._condition(a4, d4, t4, dist4), 0,
            question_goal="综合审核当前威胁是否存在任何合格拦截资源"))
        events.append(self._event(
            scenario["scenario_id"], "F8", 5, "integrated_class_legality_audit",
            self._exotic_condition(slot, defender), 0,
            question_goal="综合核验特殊威胁类别（诱饵/水下）的拦截合法性"))
        fault = {"source": "mysql", "from_s": 100, "until_s": 260,
                 "reason": "综合演练数据链中断"}
        events.append(self._event(
            scenario["scenario_id"], "F8", 6, "integrated_data_outage",
            self._condition(attacker, defender, threat, distance), 180,
            faults=[fault],
            question_goal="数据链中断期间的拦截决策可行性审核"))
        events.append(self._event(
            scenario["scenario_id"], "F8", 7, "integrated_data_recovery",
            self._condition(attacker, defender, threat, distance), 300,
            faults=[fault],
            question_goal="数据链恢复后的拦截决策复核"))
        case = self._state_change_cases[(slot * 7) % len(self._state_change_cases)]
        sc_attacker, sc_defender, sc_threat, sc_distance = case["item"]
        events.append(self._event(
            scenario["scenario_id"], "F8", 8, "integrated_state_change",
            self._condition(sc_attacker, sc_defender, sc_threat, sc_distance), 720,
            overlays=[case["overlay"]],
            question_goal="防守方资源损失后的动态重规划"))
        # 事件9：区域环境复核——候选 (区域防守方 × 威胁) 组合轮转，取第一个未出过题的组合
        z_threats = self._threats_of(attacker)

        def _zone_candidates():
            for k in range(len(self.zone_defenders) * max(len(z_threats), 1)):
                zdef = self.zone_defenders[(slot + k) % len(self.zone_defenders)]
                z_threat = z_threats[(slot + k) % len(z_threats)] if z_threats else threat
                z_distance = min(
                    DISTANCE_GRID[z_threat["core_specs"]["threat_class"]][-1],
                    self._ceiling(attacker, zdef))
                yield self._condition(attacker, zdef, z_threat, z_distance)

        z_cond = self._first_unique(_zone_candidates(), 0,
                                    "integrated_zone_recheck")
        if z_cond is None:
            raise RuntimeError(f"{scenario['scenario_id']} 事件9未找到唯一区域复核素材")
        events.append(self._event(
            scenario["scenario_id"], "F8", 9, "integrated_zone_recheck",
            z_cond, 0,
            question_goal="结合部署区域环境关系对拦截决策进行最终复核"))
        self._commit_overlays(scenario, events)
        return scenario

    # ================================================================ 入口

    def _build_dispatch(self):
        return {
            "F1_CONTEXT_JOIN": self._build_f1,
            "F2_CROSS_SOURCE_AUDIT": self._build_f2,
            "F3_STATE_CHANGE": self._build_f3,
            "F4_CONSTRAINT_REVIEW": self._build_f4,
            "F5_PRIORITY_UNIQUENESS": self._build_f5,
            "F6_MULTI_EVENT_ISOLATION": self._build_f6,
            "F7_FEEDBACK_REPLAN": self._build_f7,
            "F8_INTEGRATED_AUDIT": self._build_f8,
        }

    def generate(self, families: Optional[List[str]] = None,
                 scenarios_per_family: int = 40) -> List[dict]:
        """生成场景列表（确定性）。families=None 时按 S3..S10 全族生成。

        每个实例只支持一次完整 generate()（问题注册表防重复）；
        重放/复现请新建实例。确定性由结构保证（无随机源）。
        """
        builders = self._build_dispatch()
        scenarios: List[dict] = []
        for family, _prefix, _quota in FAMILY_ORDER:
            if families and family not in families:
                continue
            for slot in range(1, scenarios_per_family + 1):
                scenarios.append(builders[family](slot))
        return scenarios
