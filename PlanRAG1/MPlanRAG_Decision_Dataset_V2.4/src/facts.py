# -*- coding: utf-8 -*-
"""事实索引：从只读知识库派生"谁在哪里、谁带什么、谁打得到谁"。

本模块只做确定性索引，不引入任何策略或随机性；所有数据来自 kb_store
解析出的三个权威源文件（MySQL 挂载 / Neo4j 部署 / rules_v2）。
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from .common import haversine_km, location_distance_km
from .oracle import INTERCEPTABLE_THREAT_CLASSES


class FactError(RuntimeError):
    """事实索引断言失败（说明知识库或本模块假设被破坏）。"""


def _threat_class(row: dict) -> str:
    return str((row.get("core_specs") or {}).get("threat_class") or "")


def _interceptor_class(row: dict) -> str:
    return str((row.get("core_specs") or {}).get("interceptor_class") or "")


class Facts:
    """知识库的只读事实视图（构造时一次性建索引并自检）。"""

    def __init__(self, store):
        self.store = store
        self.defense_locations: Dict[str, dict] = {}
        self.attack_platforms: Dict[str, List[str]] = {"蓝方": [], "红方": []}
        self.threat_mounts: Dict[str, List[dict]] = {}
        self.interceptor_mounts: Dict[str, List[dict]] = {}
        self._names: Dict[str, List[str]] = {}
        self._build()

    # ------------------------------------------------------------ 建索引
    def _build(self) -> None:
        s = self.store
        for equip in s.equipment_catalog.values():
            self._names.setdefault(equip["name"], []).append(equip["equip_id"])
        dup = {n: ids for n, ids in self._names.items() if len(ids) > 1}
        if dup:
            raise FactError("装备名称在目录中不唯一，Oracle 无法按名解析: %s" % dup)

        for pid in sorted(s.platforms):
            threats = [e for e in (s.threat_equipment(pid) or []) if _threat_class(e)]
            inters = [e for e in (s.defense_loadout(pid) or []) if _interceptor_class(e)]
            if threats:
                self.threat_mounts[pid] = threats
            if inters:
                self.interceptor_mounts[pid] = inters
            loc = s.deployments.get(pid)
            if loc and inters:
                entry = self.defense_locations.setdefault(
                    loc, {"faction": s.platforms[pid]["faction"], "platforms": []})
                if entry["faction"] != s.platforms[pid]["faction"]:
                    raise FactError("同一地点出现双方防御平台: %s" % loc)
                entry["platforms"].append(pid)

        for faction in ("蓝方", "红方"):
            for pid in sorted(self.threat_mounts):
                if s.platforms[pid]["faction"] == faction:
                    self.attack_platforms[faction].append(pid)

        if len(self.defense_locations) != 48:
            raise FactError("防御地点数应为 48，实际 %d" % len(self.defense_locations))
        blue = [l for l, v in self.defense_locations.items() if v["faction"] == "蓝方"]
        red = [l for l, v in self.defense_locations.items() if v["faction"] == "红方"]
        if (len(blue), len(red)) != (24, 24):
            raise FactError("防御地点阵营分布应为 24蓝/24红，实际 %d/%d" % (len(blue), len(red)))

    # ------------------------------------------------------------ 基础访问
    def platform(self, pid: str) -> dict:
        return self.store.platform(pid)

    def equipment(self, eid: str) -> dict:
        return self.store.equipment(eid)

    def location(self, lid: str) -> dict:
        return self.store.location(lid)

    def location_of(self, pid: str) -> str:
        dep = self.store.deployments.get(pid)
        if not dep:
            raise FactError("平台未部署: %s" % pid)
        return dep

    def defense_locations_of(self, faction: str) -> List[str]:
        return sorted(l for l, v in self.defense_locations.items() if v["faction"] == faction)

    def defender_platforms(self, lid: str) -> List[str]:
        return list(self.defense_locations[lid]["platforms"])

    def attackers_of(self, faction: str) -> List[str]:
        return list(self.attack_platforms[faction])

    def threats_of(self, pid: str) -> List[dict]:
        return list(self.threat_mounts.get(pid, []))

    def interceptors_of(self, pid: str) -> List[dict]:
        return list(self.interceptor_mounts.get(pid, []))

    def interceptable_threats(self, pid: str) -> List[dict]:
        return [e for e in self.threats_of(pid) if _threat_class(e) in INTERCEPTABLE_THREAT_CLASSES]

    def non_interceptable_threats(self, pid: str) -> List[dict]:
        return [e for e in self.threats_of(pid) if _threat_class(e) not in INTERCEPTABLE_THREAT_CLASSES]

    # ------------------------------------------------------------ 距离
    def distance(self, lid_a: str, lid_b: str) -> float:
        a, b = self.location(lid_a), self.location(lid_b)
        return haversine_km(a["latitude"], a["longitude"], b["latitude"], b["longitude"])

    def distance_rounded(self, lid_a: str, lid_b: str) -> float:
        return location_distance_km(self.location(lid_a), self.location(lid_b))

    def platform_distance(self, pid_a: str, pid_b: str) -> float:
        return self.distance(self.location_of(pid_a), self.location_of(pid_b))

    def nearest(self, lid: str, limit: int = 3) -> List[Tuple[str, float]]:
        rows = [(other, self.distance(lid, other))
                for other in sorted(self.store.locations) if other != lid]
        rows.sort(key=lambda x: (x[1], x[0]))
        return rows[:limit]

    def distance_ceiling(self, attacker_pid: str, defender_pid: str) -> float:
        """交战距离上限：攻击方部署地与防守方部署地的大圆距离（Oracle 校验）。"""
        return round(self.platform_distance(attacker_pid, defender_pid), 1)

    def env_edges_between(self, loc_a: str, loc_b: str) -> List[dict]:
        """返回两地点之间的 Neo4j 环境关系边。"""
        pair = {loc_a, loc_b}
        return [
            dict(edge) for edge in self.store.env_edges
            if {edge["from_location"], edge["to_location"]} == pair
        ]
