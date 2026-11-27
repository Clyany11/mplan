# -*- coding: utf-8 -*-
"""L4 World Store：只读解析 MySQL dump / Neo4j cypher / rules_v2.json。

MPlanRAG Decision Dataset v2.3.0（路线B，Oracle RB-L4-1.0）的数据访问层。

设计约束（来自任务书 §四 与路线B裁决）：
1. 严格只读：不连接任何数据库，仅离线解析三个源文件；对源文件零写操作。
2. 挂载关系以 MySQL platform_loadout 为唯一权威数据源；Neo4j cypher 文件
   中由 sync_loadout_to_neo4j.py 自动生成的 Equipment 节点与 MOUNTS 关系块
   被显式忽略（_GENERATED_BLOCK_MARK 之后的内容全部丢弃）。
3. Neo4j 仅提供：Location 节点、Platform 节点、DEPLOYED_AT 部署关系，
   以及 LOS_BLOCKED / THREAT_ZONE / SHALLOW_WATER 环境关系（zone links）。
4. 合成坐标仅作为世界内标识符保留，禁止解释为现实地理坐标或据此计算
   现实距离（交战距离由场景条件显式给出）。
5. 加载时执行固定计数断言与引用完整性检查，防止源文件静默漂移；
   任何断言失败都应中止构建，而不是产生劣化数据。
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Dict, List, Optional

# 源文件的固定计数（route B 知识库 v1 的事实，由任务分析阶段确认）
EXPECTED_EQUIPMENT = 108
EXPECTED_PLATFORMS = 52
EXPECTED_LOADOUTS = 250
EXPECTED_LOCATIONS = 23
EXPECTED_DEPLOYMENTS = 48
EXPECTED_ENV_EDGES = 12

# cypher 文件中自动生成的装备/MOUNTS 块标记：此后内容全部忽略
_GENERATED_BLOCK_MARK = "BEGIN GENERATED PLATFORM_LOADOUT_TO_NEO4J"

# Neo4j 环境关系白名单（除此以外的关系类型不进入本知识库视图）
_KNOWN_ENV_RELS = ("LOS_BLOCKED", "THREAT_ZONE", "SHALLOW_WATER")


class L4WorldError(RuntimeError):
    """知识库解析 / 断言失败。"""


# ----------------------------------------------------------------------------
# SQL 解析
# ----------------------------------------------------------------------------

def _split_sql_tuples(values_text: str) -> List[List[str]]:
    """将 VALUES 段按顶层逗号切分为元组（字段列表）。

    正确处理单引号字符串内部的逗号与 ``''`` 转义；数值字段保持原字符串。
    """
    tuples: List[List[str]] = []
    fields: List[str] = []
    buf: List[str] = []
    depth = 0
    in_str = False
    i = 0
    n = len(values_text)
    while i < n:
        ch = values_text[i]
        if in_str:
            if ch == "'":
                if i + 1 < n and values_text[i + 1] == "'":  # '' 转义
                    buf.append("'")
                    i += 2
                    continue
                in_str = False
            else:
                buf.append(ch)
        else:
            if ch == "'":
                in_str = True
                i += 1
                continue
            elif ch == "(":
                depth += 1
                if depth == 1:
                    buf = []
                    fields = []
                    i += 1
                    continue
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    fields.append("".join(buf).strip())
                    tuples.append(fields)
                    i += 1
                    continue
            elif ch == "," and depth == 1:
                fields.append("".join(buf).strip())
                buf = []
                i += 1
                continue
            elif ch == ";":
                break
            if depth >= 1:
                buf.append(ch)
        i += 1
    return tuples


def _num(text: str) -> float:
    return float(text)


def parse_mysql_dump(sql_path: Path) -> Dict[str, Dict[str, dict]]:
    """解析 mysql_data_v1.sql 的三张表，返回结构化数据。

    返回 {'equipment': {id: row}, 'platforms': {id: row},
          'loadouts': {platform_id: [{'equip_id','quantity'}...]}}
    """
    text = sql_path.read_text(encoding="utf-8")

    def values_of(begin: str, end: Optional[str] = None) -> str:
        """截取 INSERT 语句 VALUES 之后的部分（跳过列名括号头）。"""
        if end is None:
            head = text.split(begin, 1)[1]
        else:
            head = text.split(begin, 1)[1].split(end, 1)[0]
        return head.split("VALUES", 1)[1]

    eq_sec = values_of("INSERT INTO equipment_catalog", "INSERT INTO military_platforms")
    pl_sec = values_of("INSERT INTO military_platforms", "INSERT INTO platform_loadout")
    lo_sec = values_of("INSERT INTO platform_loadout")

    equipment: Dict[str, dict] = {}
    for f in _split_sql_tuples(eq_sec):
        if len(f) != 6:
            raise L4WorldError(f"equipment_catalog 字段数异常: {f}")
        equip_id, name, faction, category, max_range_km, core_json = f
        try:
            core_specs = json.loads(core_json)
        except json.JSONDecodeError as exc:
            raise L4WorldError(f"core_specs JSON 解析失败 equip_id={equip_id}: {exc}") from exc
        equipment[equip_id] = {
            "equip_id": equip_id,
            "name": name,
            "faction": faction,
            "category": category,
            "max_range_km": _num(max_range_km),
            "core_specs": core_specs,
        }

    platforms: Dict[str, dict] = {}
    for f in _split_sql_tuples(pl_sec):
        if len(f) != 6:
            raise L4WorldError(f"military_platforms 字段数异常: {f}")
        platform_id, name, faction, domain, platform_type, max_speed_kmh = f
        platforms[platform_id] = {
            "platform_id": platform_id,
            "name": name,
            "faction": faction,
            "domain": domain,
            "platform_type": platform_type,
            "max_speed_kmh": _num(max_speed_kmh),
        }

    loadouts: Dict[str, List[dict]] = {}
    for f in _split_sql_tuples(lo_sec):
        if len(f) != 3:
            raise L4WorldError(f"platform_loadout 字段数异常: {f}")
        platform_id, equip_id, quantity = f
        loadouts.setdefault(platform_id, []).append(
            {"equip_id": equip_id, "quantity": int(quantity)}
        )
    return {"equipment": equipment, "platforms": platforms, "loadouts": loadouts}


# ----------------------------------------------------------------------------
# Cypher 解析
# ----------------------------------------------------------------------------

_LOCATION_RE = re.compile(
    r"CREATE \(:Location \{id: '([^']+)', name: '([^']+)', "
    r"loc: point\(\{latitude: (-?[\d.]+), longitude: (-?[\d.]+)\}\), "
    r"type: '([^']+)'\}\);"
)
_DEPLOY_MATCH_RE = re.compile(r"MATCH \(l:Location \{id: '([^']+)'\}\)")
_DEPLOY_EDGE_RE = re.compile(
    r"\(p\d+:Platform:(Red|Blue) \{id: '([^']+)', name: '([^']+)', "
    r"type: '([^']+)'\}\)-\[:DEPLOYED_AT\]->\(l\)"
)
_MERGE_PLATFORM_RE = re.compile(
    r"MERGE \(p:Platform:(Red|Blue) \{id: '([^']+)'\}\) SET "
    r"p\.name = '([^']+)', p\.faction = '([^']+)', "
    r"p\.domain = '([^']+)', p\.platform_type = '([^']+)';"
)
_BINDING_RE = re.compile(r"\((\w+):Location \{id: '([^']+)'\}\)")
_ENV_EDGE_RE = re.compile(
    r"\((\w+)\)-\[:(LOS_BLOCKED|THREAT_ZONE|SHALLOW_WATER) \{(.*?)\}\]->\((\w+)\)",
    re.S,
)
_ENV_PROP_RE = re.compile(r"(\w+): ('[^']*'|[-?\d.]+)")


def parse_cypher(cypher_path: Path) -> Dict[str, object]:
    """解析 neo4j_data_v1.cypher 的可见知识（忽略生成块）。

    返回 {'locations', 'platform_nodes', 'deployments',
          'env_edges', 'ignored_generated_block': bool}
    """
    text = cypher_path.read_text(encoding="utf-8")
    ignored_generated_block = _GENERATED_BLOCK_MARK in text
    visible = text.split(_GENERATED_BLOCK_MARK, 1)[0]

    locations: Dict[str, dict] = {}
    for m in _LOCATION_RE.finditer(visible):
        loc_id, name, lat, lon, loc_type = m.groups()
        locations[loc_id] = {
            "location_id": loc_id,
            "name": name,
            "latitude": float(lat),
            "longitude": float(lon),
            "type": loc_type,
        }

    # 平台节点（随 DEPLOYED_AT 创建）与部署关系
    platform_nodes: Dict[str, dict] = {}
    deployments: Dict[str, str] = {}  # platform_id -> location_id
    for stmt_match in _DEPLOY_MATCH_RE.finditer(visible):
        loc_id = stmt_match.group(1)
        # 该 MATCH 语句对应的 CREATE 段（到语句结尾分号为止）
        start = stmt_match.end()
        end = visible.find(";", start)
        create_sec = visible[start:end if end != -1 else len(visible)]
        for fac, pid, pname, ptype in _DEPLOY_EDGE_RE.findall(create_sec):
            platform_nodes[pid] = {
                "platform_id": pid,
                "name": pname,
                "faction": fac,
                "type": ptype,
            }
            deployments[pid] = loc_id

    # MERGE 声明但无部署关系的平台（RP28-RP31）
    for fac, pid, pname, _f, domain, ptype in _MERGE_PLATFORM_RE.findall(visible):
        if pid not in platform_nodes:
            platform_nodes[pid] = {
                "platform_id": pid,
                "name": pname,
                "faction": fac,
                "type": domain,
            }

    # 环境关系（zone links）
    env_edges: List[dict] = []
    for stmt in visible.split(";"):
        bindings = dict(_BINDING_RE.findall(stmt))
        if not bindings:
            continue
        for src_var, rel_type, props_text, dst_var in _ENV_EDGE_RE.findall(stmt):
            if src_var not in bindings or dst_var not in bindings:
                raise L4WorldError(f"环境关系变量未绑定: {src_var}->{dst_var}")
            props = {}
            for key, val in _ENV_PROP_RE.findall(props_text):
                if val.startswith("'"):
                    props[key] = val[1:-1]
                else:
                    props[key] = float(val) if "." in val else int(val)
            if rel_type not in _KNOWN_ENV_RELS:
                raise L4WorldError(f"未知环境关系类型: {rel_type}")
            env_edges.append(
                {
                    "rel_type": rel_type,
                    "from_location": bindings[src_var],
                    "to_location": bindings[dst_var],
                    "props": props,
                }
            )

    return {
        "locations": locations,
        "platform_nodes": platform_nodes,
        "deployments": deployments,
        "env_edges": env_edges,
        "ignored_generated_block": ignored_generated_block,
    }


# ----------------------------------------------------------------------------
# World Store
# ----------------------------------------------------------------------------

class L4WorldStore:
    """只读世界知识库：MySQL 权威平台/装备/挂载 + Neo4j 部署/区域 + 规则文件。

    用法::

        store = L4WorldStore(sql_path, cypher_path, rules_path)
        store.equipment('BM17')
        store.loadout('RP08')
        store.deployment('RP08')      # -> 'LOC-R4'
    """

    def __init__(self, sql_path, cypher_path, rules_path):
        self.sql_path = Path(sql_path)
        self.cypher_path = Path(cypher_path)
        self.rules_path = Path(rules_path)

        # 源文件 SHA-256（内容指纹，构建时写入 manifest 供审计）
        self.source_hashes = {
            "mysql_data_v1.sql": hashlib.sha256(self.sql_path.read_bytes()).hexdigest(),
            "neo4j_data_v1.cypher": hashlib.sha256(self.cypher_path.read_bytes()).hexdigest(),
            "rules_v2.json": hashlib.sha256(self.rules_path.read_bytes()).hexdigest(),
        }

        mysql = parse_mysql_dump(self.sql_path)
        self.equipment_catalog: Dict[str, dict] = mysql["equipment"]
        self.platforms: Dict[str, dict] = mysql["platforms"]
        self.loadouts: Dict[str, List[dict]] = mysql["loadouts"]

        cy = parse_cypher(self.cypher_path)
        self.locations: Dict[str, dict] = cy["locations"]
        self.platform_nodes: Dict[str, dict] = cy["platform_nodes"]
        self.deployments: Dict[str, str] = cy["deployments"]
        self.env_edges: List[dict] = cy["env_edges"]
        self.ignored_generated_block: bool = cy["ignored_generated_block"]

        self.rules_doc: dict = json.loads(self.rules_path.read_text(encoding="utf-8"))

        self._assert_counts()
        self._assert_referential_integrity()

    # ------------------------------------------------------------------ 断言

    def _assert_counts(self) -> None:
        checks = (
            ("equipment_catalog", len(self.equipment_catalog), EXPECTED_EQUIPMENT),
            ("military_platforms", len(self.platforms), EXPECTED_PLATFORMS),
            ("platform_loadout", sum(len(v) for v in self.loadouts.values()), EXPECTED_LOADOUTS),
            ("Location", len(self.locations), EXPECTED_LOCATIONS),
            ("DEPLOYED_AT", len(self.deployments), EXPECTED_DEPLOYMENTS),
            ("env_edges", len(self.env_edges), EXPECTED_ENV_EDGES),
        )
        for name, actual, expected in checks:
            if actual != expected:
                raise L4WorldError(
                    f"知识库计数漂移: {name} 期望 {expected}，实际 {actual}。"
                    f"源文件与 route B 基线不一致，中止构建。"
                )
        if not self.ignored_generated_block:
            raise L4WorldError("cypher 文件缺少自动生成块标记，无法确认 MOUNTS 忽略边界")
        if self.rules_doc.get("version") != "v2.0":
            raise L4WorldError(f"规则文件版本异常: {self.rules_doc.get('version')}")
        if len(self.rules_doc.get("rules", [])) != 16:
            raise L4WorldError("rules_v2.json 应包含 16 条规则")

    def _assert_referential_integrity(self) -> None:
        for platform_id, rows in self.loadouts.items():
            if platform_id not in self.platforms:
                raise L4WorldError(f"platform_loadout 引用未知平台: {platform_id}")
            for row in rows:
                if row["equip_id"] not in self.equipment_catalog:
                    raise L4WorldError(
                        f"platform_loadout 引用未知装备: {platform_id}/{row['equip_id']}"
                    )
        for platform_id, loc_id in self.deployments.items():
            if loc_id not in self.locations:
                raise L4WorldError(f"DEPLOYED_AT 引用未知区域: {platform_id}->{loc_id}")
        for edge in self.env_edges:
            for key in ("from_location", "to_location"):
                if edge[key] not in self.locations:
                    raise L4WorldError(f"环境关系引用未知区域: {edge[key]}")
        # MySQL 平台与 Neo4j 平台 ID 必须一致（同一世界的两种视图）
        if set(self.platform_nodes) - set(self.platforms):
            raise L4WorldError("Neo4j 平台节点存在 MySQL 未登记的 ID")
        if set(self.deployments) - set(self.platform_nodes):
            raise L4WorldError("部署关系引用未创建的平台节点")

    # -------------------------------------------------------------- 指纹

    def kb_fingerprint(self):
        """复现 generate_benchmark_v2.kb_fingerprint 的 (kb_version, kb_hash)。"""
        sql_sha = self.source_hashes["mysql_data_v1.sql"]
        cy_sha = self.source_hashes["neo4j_data_v1.cypher"]
        kb_hash = hashlib.sha256(f"{sql_sha}:{cy_sha}".encode("utf-8")).hexdigest()
        kb_version = f"mysql_data_v1.sql@{sql_sha[:12]}+1.cypher@{cy_sha[:12]}"
        return kb_version, kb_hash

    # -------------------------------------------------------------- 查询

    def platform(self, platform_id: str) -> Optional[dict]:
        return self.platforms.get(platform_id)

    def equipment(self, equip_id: str) -> Optional[dict]:
        return self.equipment_catalog.get(equip_id)

    def loadout(self, platform_id: str) -> List[dict]:
        """平台的 MySQL 权威挂载（不含装备属性，只有 equip_id+quantity）。"""
        return [dict(row) for row in self.loadouts.get(platform_id, [])]

    def loadout_equipment(self, platform_id: str) -> List[dict]:
        """挂载装备并附带完整装备属性（quantity 字段合入装备行）。"""
        rows = []
        for entry in self.loadout(platform_id):
            equip = self.equipment(entry["equip_id"])
            merged = dict(equip)
            merged["quantity"] = entry["quantity"]
            rows.append(merged)
        return rows

    def deployment(self, platform_id: str) -> Optional[str]:
        return self.deployments.get(platform_id)

    def location(self, location_id: str) -> Optional[dict]:
        return self.locations.get(location_id)

    def zone_links(self, location_id: str) -> List[dict]:
        """涉及某区域的环境关系边（LOS_BLOCKED/THREAT_ZONE/SHALLOW_WATER）。"""
        return [
            dict(edge)
            for edge in self.env_edges
            if location_id in (edge["from_location"], edge["to_location"])
        ]

    def rules(self) -> List[dict]:
        return self.rules_doc["rules"]

    def rule_by_id(self, rule_id: str) -> Optional[dict]:
        for rule in self.rules_doc["rules"]:
            if rule["id"] == rule_id:
                return rule
        return None

    def precision(self) -> dict:
        return self.rules_doc["precision"]

    def defense_loadout(self, platform_id: str) -> List[dict]:
        """平台挂载中具备拦截能力的装备行（interceptor_class 非空）。

        供 Oracle 枚举候选使用；此处只做结构过滤，合法性判断属于 Oracle 职责。
        """
        return [
            row
            for row in self.loadout_equipment(platform_id)
            if row["core_specs"].get("interceptor_class")
        ]

    def threat_equipment(self, platform_id: str) -> List[dict]:
        """平台挂载中的威胁类装备行（threat_class 非空）。"""
        return [
            row
            for row in self.loadout_equipment(platform_id)
            if row["core_specs"].get("threat_class")
        ]
