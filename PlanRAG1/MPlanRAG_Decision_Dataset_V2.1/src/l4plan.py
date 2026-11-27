# -*- coding: utf-8 -*-
"""第四层编排：为一场景的 4 个判定时点分配状态，并解出可实现该状态的交战条件。

设计要点：
1. 状态可行性由知识库事实决定（同一地点是否存在并列/唯一/无合格资源），
   因此先按场景计算"可承载状态集合"，再做全局配额匹配，保证总量
   唯一 580 / 其余四状态各 55 —— 而不是把状态硬塞给不可行的场景。
2. 交战距离必须 <= 两平台部署地大圆距离，且落入/越出拦截资源射程，
   由本模块的解析式判定筛选候选，构建时再由 Oracle 权威复算并断言相等。
3. 全部过程确定性：候选顺序按 (平台, 装备编号, 距离) 排序，偏移量只由场景序号
   决定，不使用随机数。
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from . import config as C
from .facts import Facts
from . import oracle as O

STATUS_NAME = {
    "U": "UNIQUE_CANDIDATE",
    "A": "AMBIGUOUS",
    "N": "NO_ELIGIBLE_RESOURCE",
    "T": "THREAT_NOT_INTERCEPTABLE",
    "I": "INSUFFICIENT_EVIDENCE",
}


class L4PlanError(RuntimeError):
    pass


def _status_at(threat: dict, defender: str, distance: float, facts: Facts) -> str:
    """与 Oracle 阶段 1-5 等价的解析式判定（仅用于可行性筛选）。"""
    threat_class = O.weapon_threat_class(threat)
    if not O.is_interceptable_threat(threat):
        return "T"
    legal = []
    for mount in facts.store.loadout(defender):
        row = facts.equipment(mount["equip_id"])
        if not O.interceptor_class(row):
            continue
        targets = O.preferred_targets(row)
        if not targets or threat_class not in targets:
            continue
        if not (O.weapon_min_range(row) <= distance <= O.weapon_max_range(row)):
            continue
        legal.append(O.rank_sort_key(O.candidate_rank(row, threat, distance)))
    if not legal:
        return "N"
    legal.sort()
    return "A" if sum(1 for k in legal if k == legal[0]) > 1 else "U"


def _distance_grid(defender: str, ceiling: float, facts: Facts) -> List[float]:
    ceiling = round(max(ceiling, 1.0), 1)
    pts = {1.0, ceiling}
    for mount in facts.store.loadout(defender):
        row = facts.equipment(mount["equip_id"])
        if not O.interceptor_class(row):
            continue
        pts.add(min(max(O.weapon_min_range(row), 0.5), ceiling))
        pts.add(min(O.weapon_max_range(row), ceiling))
    base = sorted(p for p in pts if 0 < p <= ceiling)
    out = set()
    for p in base:
        for delta in (-0.5, 0.0, 0.5):
            v = round(p + delta, 1)
            if 1.0 <= v <= ceiling:
                out.add(v)
    for a, b in zip(base, base[1:]):
        v = round((a + b) / 2.0, 1)
        if 1.0 <= v <= ceiling:
            out.add(v)
    return sorted(out)


class L4Planner:
    def __init__(self, facts: Facts, casts):
        self.facts = facts
        self.casts = casts
        self.by_id = {c.scenario_id: c for c in casts}
        self.capabilities: Dict[str, set] = {}
        self.matches: Dict[Tuple[str, str], List[dict]] = {}
        self.beats: Dict[str, List[dict]] = {}

    # ------------------------------------------------------------ 候选收集
    def _combos(self, cast) -> List[Tuple[str, dict, str]]:
        rows: List[Tuple[str, dict, str]] = []
        for pid in cast.attack_platforms:
            threats = [t for t in facts_sorted(self.facts.threats_of(pid))
                       if O.weapon_threat_class(t) != "air_to_air_missile"]
            for threat in threats:
                for defender in cast.defender_platforms:
                    rows.append((pid, threat, defender))
        return rows

    def _matches_for(self, cast, status: str) -> List[dict]:
        key = (cast.scenario_id, status)
        if key in self.matches:
            return self.matches[key]
        rows: List[dict] = []
        for attacker, threat, defender in self._combos(cast):
            if status == "I":
                ceiling = self.facts.distance_ceiling(attacker, defender)
                rows.append({"attacker": attacker, "threat": threat["equip_id"],
                             "defender": defender,
                             "distance_km": round(min(ceiling, 240.0), 1)})
                continue
            ceiling = self.facts.distance_ceiling(attacker, defender)
            for distance in _distance_grid(defender, ceiling, self.facts):
                if _status_at(threat, defender, distance, self.facts) == status:
                    rows.append({"attacker": attacker, "threat": threat["equip_id"],
                                 "defender": defender, "distance_km": distance})
        self.matches[key] = rows
        return rows

    def compute_capabilities(self) -> None:
        for cast in self.casts:
            found = {"I"}
            for status in ("U", "A", "N", "T"):
                if self._matches_for(cast, status):
                    found.add(status)
            self.capabilities[cast.scenario_id] = found

    # ------------------------------------------------------------ 配额匹配
    def assign_statuses(self) -> Dict[str, List[str]]:
        quotas = {k: C.NONUNIQUE_PER_STATUS for k in "ANIT"}
        slots: Dict[str, List[str]] = {c.scenario_id: [] for c in self.casts}

        def pick(cast) -> Optional[str]:
            sid = cast.scenario_id
            caps = self.capabilities[sid]
            cands = [k for k in "ANIT"
                     if quotas[k] > 0 and k in caps and slots[sid].count(k) < 2]
            if not cands:
                cands = [k for k in "ANIT" if quotas[k] > 0 and k in caps]
            if not cands:
                return None
            cands.sort(key=lambda k: (-quotas[k], "ANIT".index(k)))
            return cands[0]

        no_unique = [c for c in self.casts if "U" not in self.capabilities[c.scenario_id]]
        for cast in no_unique:
            for _ in range(4):
                k = pick(cast)
                if k is None:
                    raise L4PlanError("%s 无法填满 4 个非唯一题" % cast.scenario_id)
                slots[cast.scenario_id].append(k)
                quotas[k] -= 1

        for cast in self.casts:
            if sum(quotas.values()) == 0:
                break
            if "U" not in self.capabilities[cast.scenario_id]:
                continue
            k = pick(cast)
            if k is not None:
                slots[cast.scenario_id].append(k)
                quotas[k] -= 1

        if any(v != 0 for v in quotas.values()):
            raise L4PlanError("第四层状态配额无法满足: %s" % quotas)
        return slots

    # ------------------------------------------------------------ 生成题面条件
    def _choose_unique(self, cast, need: int) -> List[dict]:
        if need == 0:
            return []
        rows = self._matches_for(cast, "U")
        if not rows:
            raise L4PlanError("%s 无唯一最优候选" % cast.scenario_id)
        groups: Dict[Tuple[str, str], List[dict]] = {}
        for row in rows:
            groups.setdefault((row["attacker"], row["threat"]), []).append(row)
        keys = sorted(groups)
        chosen: List[dict] = []
        offset = cast.serial % 3
        round_idx = 0
        while len(chosen) < need:
            progressed = False
            for key in keys:
                pool = groups[key]
                if round_idx >= len(pool):
                    continue
                row = dict(pool[(round_idx + offset) % len(pool)])
                if any(c["attacker"] == row["attacker"] and c["threat"] == row["threat"]
                       and c["distance_km"] == row["distance_km"] for c in chosen):
                    continue
                chosen.append(row)
                progressed = True
                if len(chosen) == need:
                    break
            round_idx += 1
            if not progressed:
                break
        if len(chosen) < need:
            raise L4PlanError("%s 唯一候选条件不足（%d/%d）" % (cast.scenario_id, len(chosen), need))
        return chosen

    def _choose_nonunique(self, cast, status: str, ordinal: int) -> dict:
        rows = self._matches_for(cast, status)
        if not rows:
            raise L4PlanError("%s 不支持状态 %s" % (cast.scenario_id, status))
        row = dict(rows[(cast.serial + ordinal * 3) % len(rows)])
        if status == "I":
            row["fault_source"] = ("neo4j", "mysql", "rules")[(cast.serial + ordinal) % 3]
        return row

    def build(self) -> Dict[str, List[dict]]:
        self.compute_capabilities()
        slots = self.assign_statuses()
        for cast in self.casts:
            nonunique = slots[cast.scenario_id]
            unique_count = 4 - len(nonunique)
            uniques = self._choose_unique(cast, unique_count)
            beats: List[dict] = []
            for idx, row in enumerate(uniques):
                row = dict(row)
                row["status"] = "U"
                row["as_of_s"] = C.L4_TIMES[idx]
                beats.append(row)
            for j, status in enumerate(nonunique):
                row = self._choose_nonunique(cast, status, j)
                row["status"] = status
                row["as_of_s"] = C.L4_TIMES[unique_count + j]
                beats.append(row)
            # 状态与时点解耦：原排列把非唯一状态集中在最后一个时点。
            import random
            random.Random(f"{C.SEED}:{cast.scenario_id}:beats").shuffle(beats)
            for time_s, row in zip(C.L4_TIMES, beats):
                row["as_of_s"] = time_s
            self.beats[cast.scenario_id] = beats
        return self.beats


def facts_sorted(rows: List[dict]) -> List[dict]:
    return sorted(rows, key=lambda r: r["equip_id"])


def condition_of(facts: Facts, beat: dict) -> dict:
    attacker = facts.platform(beat["attacker"])
    defender = facts.platform(beat["defender"])
    threat = facts.equipment(beat["threat"])
    return {
        "attacker_platform": {"id": attacker["platform_id"], "name": attacker["name"]},
        "defender_platform": {"id": defender["platform_id"], "name": defender["name"]},
        "main_threat_equipment": {"name": threat["name"],
                                  "threat_class": O.weapon_threat_class(threat)},
        "engagement_distance_km": float(beat["distance_km"]),
        "attacker_location": facts.location(facts.location_of(attacker["platform_id"]))["name"],
        "defender_location": facts.location(facts.location_of(defender["platform_id"]))["name"],
    }
