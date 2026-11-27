# -*- coding: utf-8 -*-
"""L4 场景工具层（MPlanRAG Decision Dataset v2.3.0 路线B，Oracle RB-L4-1.0）。

- mysql.platform_lookup(platform_id)
- mysql.loadout_lookup(platform_id)
- mysql.equipment_lookup(equip_id)
- neo4j.deployment_lookup(platform_id)
- neo4j.zone_link_lookup(location_id)
- rules.lookup([rule_id])

核心机制：
1. as_of 时间门控：overlay（场景内状态变化）只有 visible_at_s <= as_of_s
   才对查询可见，防止未来信息泄漏；同一目标的多次变化按 change_seq 取
   as_of 时可见的最新一条。
2. 故障注入（F7 反馈重规划）：inject_data_source_fault(source, from_s, until_s)
   之后，故障窗口内的该数据源查询抛出 DataSourceUnavailable，绝不返回数据，
   也绝不把失败查询记成成功。
3. 每次调用记录 query_trace（工具名、参数、as_of、结果状态），供 Gold 的
   evidence_refs 生成与独立审计。
4. 严格只读：不提供任何写入工具；overlay 是场景私有副本，不修改源文件数据。
"""

from __future__ import annotations

from typing import List, Optional

from src.config import ALLOWED_TOOLS as _CONFIG_ALLOWED_TOOLS

ALLOWED_TOOLS = tuple(_CONFIG_ALLOWED_TOOLS)

# 工具名 -> 数据源（故障注入的 source 取值）
_TOOL_SOURCE = {
    "mysql.platform_lookup": "mysql",
    "mysql.loadout_lookup": "mysql",
    "mysql.equipment_lookup": "mysql",
    "neo4j.deployment_lookup": "neo4j",
    "neo4j.location_platforms_lookup": "neo4j",
    "neo4j.zone_link_lookup": "neo4j",
    "rules.lookup": "rules",
}

# overlay 允许修改的目标类型
OVERLAY_KINDS = ("deployment", "loadout", "equipment_attr", "platform_attr")


class DataSourceUnavailable(RuntimeError):
    """数据源查询失败（F7 故障注入）。

    调用方必须把该次查询记录为失败，不得将部分/缓存数据冒充成功结果。
    """

    def __init__(self, source: str, reason: str):
        super().__init__(f"数据源 {source} 当前不可用: {reason}")
        self.source = source
        self.reason = reason


class ScenarioToolL4:
    """绑定一个 L4 场景的只读工具层。

    :param store: 已加载的 L4WorldStore。
    :param overlays: 场景状态变化列表（F3/F7 用），元素结构::

        {
          "overlay_id": "OV-0001",
          "kind": "deployment" | "loadout" | "equipment_attr" | "platform_attr",
          "target_id": "RP03" / "BM26" ...,
          "changes": {...},          # kind 对应的目标字段覆盖
          "visible_at_s": 300,       # 该变化可见的时刻
          "change_seq": 1            # 同目标多次变化的顺序（大者新）
        }

    :param faults: 故障注入列表，元素结构::

        {"source": "mysql" | "neo4j" | "rules",
         "from_s": 0, "until_s": 300, "reason": "..."}
    """

    def __init__(self, store, overlays: Optional[List[dict]] = None,
                 faults: Optional[List[dict]] = None):
        self.store = store
        self.overlays: List[dict] = list(overlays or [])
        self.faults: List[dict] = list(faults or [])
        self.query_trace: List[dict] = []

    @classmethod
    def from_runtime_state(cls, store, runtime_state: dict, question_id: str):
        """从评测运行时状态绑定单道题的故障与动态 overlays。"""
        faults = [
            f for f in runtime_state.get("source_availability", [])
            if f.get("question_id") == question_id
        ]
        overlays = list(runtime_state.get("overlays", []))
        return cls(store, overlays=overlays, faults=faults)

    @classmethod
    def from_public_scenario(cls, store, scenario: dict, question_id: str):
        """兼容旧接口：若传入 runtime_state 风格字典则读取其故障与 overlays。"""
        return cls.from_runtime_state(store, scenario, question_id)

    # -------------------------------------------------------------- 故障注入

    def inject_data_source_fault(self, source: str, from_s: int, until_s: int,
                                 reason: str = "injected") -> None:
        if source not in ("mysql", "neo4j", "rules"):
            raise ValueError(f"未知数据源: {source}")
        if until_s <= from_s:
            raise ValueError("故障窗口必须 from_s < until_s")
        self.faults.append(
            {"source": source, "from_s": from_s, "until_s": until_s, "reason": reason}
        )

    def clear_faults(self) -> None:
        self.faults.clear()

    # -------------------------------------------------------------- 门控

    def _active_fault(self, source: str, as_of_s: int) -> Optional[dict]:
        for fault in self.faults:
            if fault["source"] == source and fault["from_s"] <= as_of_s < fault["until_s"]:
                return fault
        return None

    def _visible_overlay(self, kind: str, target_id: str, as_of_s: int) -> Optional[dict]:
        """返回 as_of 时刻可见的最新 overlay（无则返回 None）。"""
        best: Optional[dict] = None
        for ov in self.overlays:
            if ov["kind"] != kind or ov["target_id"] != target_id:
                continue
            if ov["visible_at_s"] > as_of_s:
                continue  # 未来信息，不可见
            if best is None or ov["change_seq"] > best["change_seq"]:
                best = ov
        return best

    def _gate(self, tool: str, as_of_s: int, args: dict) -> dict:
        """故障检查 + trace 记录的前置步骤；故障窗口内记录失败并抛出异常。"""
        source = _TOOL_SOURCE[tool]
        fault = self._active_fault(source, as_of_s)
        entry = {
            "tool": tool,
            "args": args,
            "as_of_s": as_of_s,
            "status": "FAILED" if fault else "OK",
            "failure_reason": fault["reason"] if fault else None,
        }
        self.query_trace.append(entry)
        if fault is not None:
            raise DataSourceUnavailable(source, fault["reason"])
        return entry

    # -------------------------------------------------------------- 白名单工具

    def mysql_platform_lookup(self, platform_id: str, as_of_s: int = 0) -> dict:
        """MySQL 平台登记属性。"""
        self._gate("mysql.platform_lookup", as_of_s, {"platform_id": platform_id})
        base = self.store.platform(platform_id)
        if base is None:
            raise KeyError(f"未知平台: {platform_id}")
        result = dict(base)
        ov = self._visible_overlay("platform_attr", platform_id, as_of_s)
        if ov:
            result.update(ov["changes"])
        return result

    def mysql_loadout_lookup(self, platform_id: str, as_of_s: int = 0) -> List[dict]:
        """MySQL 平台挂载（equip_id + quantity）。"""
        self._gate("mysql.loadout_lookup", as_of_s, {"platform_id": platform_id})
        rows = self.store.loadout(platform_id)
        ov = self._visible_overlay("loadout", platform_id, as_of_s)
        if ov:
            rows = self._apply_loadout_overlay(rows, ov["changes"])
        return [dict(r) for r in rows]

    @staticmethod
    def _apply_loadout_overlay(rows: List[dict], changes: dict) -> List[dict]:
        """场景内挂载变化：changes 支持 add/replace/remove 三种键。

        {'add': [{'equip_id','quantity'}...],
         'replace': [{'equip_id','quantity'}...],
         'remove': ['equip_id'...]}
        """
        merged = {r["equip_id"]: r["quantity"] for r in rows}
        for row in changes.get("remove", []):
            merged.pop(row, None)
        for row in changes.get("replace", []):
            if row["equip_id"] not in merged:
                raise ValueError(f"replace 引用未挂载装备: {row['equip_id']}")
            if row["quantity"] <= 0:
                merged.pop(row["equip_id"], None)
            else:
                merged[row["equip_id"]] = row["quantity"]
        for row in changes.get("add", []):
            merged[row["equip_id"]] = merged.get(row["equip_id"], 0) + row["quantity"]
        return [{"equip_id": k, "quantity": v} for k, v in merged.items() if v > 0]

    def mysql_equipment_lookup(self, equip_id: str, as_of_s: int = 0) -> dict:
        """MySQL equipment_catalog 装备属性。"""
        self._gate("mysql.equipment_lookup", as_of_s, {"equip_id": equip_id})
        base = self.store.equipment(equip_id)
        if base is None:
            raise KeyError(f"未知装备: {equip_id}")
        result = dict(base)
        ov = self._visible_overlay("equipment_attr", equip_id, as_of_s)
        if ov:
            specs = dict(result["core_specs"])
            specs.update(ov["changes"])
            result["core_specs"] = specs
        return result

    def neo4j_deployment_lookup(self, platform_id: str, as_of_s: int = 0) -> dict:
        """Neo4j 平台部署区域（含区域属性）。"""
        self._gate("neo4j.deployment_lookup", as_of_s, {"platform_id": platform_id})
        ov = self._visible_overlay("deployment", platform_id, as_of_s)
        if ov is not None:
            loc_id = ov["changes"]["location_id"]
        else:
            loc_id = self.store.deployment(platform_id)
            if loc_id is None:
                raise KeyError(f"平台无部署记录: {platform_id}")
        location = self.store.location(loc_id)
        if location is None:
            raise KeyError(f"未知区域: {loc_id}")
        return {
            "platform_id": platform_id,
            "location_id": loc_id,
            "location_name": location["name"],
            "location_type": location["type"],
        }

    def neo4j_location_platforms_lookup(self, location_id: str, as_of_s: int = 0) -> List[dict]:
        """Neo4j 查询某地点当前部署的全部平台（含时间门控 deployment overlay）。"""
        self._gate("neo4j.location_platforms_lookup", as_of_s, {"location_id": location_id})
        if self.store.location(location_id) is None:
            raise KeyError(f"未知区域: {location_id}")
        rows = []
        for pid in sorted(self.store.platforms):
            ov = self._visible_overlay("deployment", pid, as_of_s)
            cur_loc = ov["changes"]["location_id"] if ov is not None else self.store.deployment(pid)
            if cur_loc == location_id:
                p = self.store.platform(pid)
                rows.append({
                    "platform_id": pid,
                    "platform_name": p["name"],
                    "faction": p["faction"],
                    "domain": p.get("domain", ""),
                    "platform_type": p.get("platform_type", ""),
                    "location_id": location_id,
                })
        return rows

    def neo4j_zone_link_lookup(self, location_id: str, as_of_s: int = 0) -> List[dict]:
        """Neo4j 区域环境关系（LOS_BLOCKED / THREAT_ZONE / SHALLOW_WATER）。"""
        self._gate("neo4j.zone_link_lookup", as_of_s, {"location_id": location_id})
        if self.store.location(location_id) is None:
            raise KeyError(f"未知区域: {location_id}")
        return self.store.zone_links(location_id)

    def rules_lookup(self, rule_id: Optional[str] = None, as_of_s: int = 0):
        """规则文件查询：指定 rule_id 返回单条，否则返回全部规则。"""
        self._gate("rules.lookup", as_of_s, {"rule_id": rule_id})
        if rule_id is None:
            return self.store.rules()
        rule = self.store.rule_by_id(rule_id)
        if rule is None:
            raise KeyError(f"未知规则: {rule_id}")
        return rule

    # -------------------------------------------------------------- 证据

    def evidence_refs(self) -> List[str]:
        """从 query_trace 提取去重后的 evidence_refs（成功查询）。"""
        refs = []
        for entry in self.query_trace:
            if entry["status"] != "OK":
                continue
            args = entry["args"]
            if entry["tool"] == "mysql.platform_lookup":
                ref = f"mysql.military_platforms:{args['platform_id']}"
            elif entry["tool"] == "mysql.loadout_lookup":
                ref = f"mysql.platform_loadout:{args['platform_id']}"
            elif entry["tool"] == "mysql.equipment_lookup":
                ref = f"mysql.equipment_catalog:{args['equip_id']}"
            elif entry["tool"] == "neo4j.deployment_lookup":
                ref = f"neo4j.DEPLOYED_AT:{args['platform_id']}"
            elif entry["tool"] == "neo4j.location_platforms_lookup":
                ref = f"neo4j.location_platforms:{args['location_id']}"
            elif entry["tool"] == "neo4j.zone_link_lookup":
                ref = f"neo4j.zone_links:{args['location_id']}"
            else:  # rules.lookup
                ref = "rules_v2.json"
            if ref not in refs:
                refs.append(ref)
        return refs
