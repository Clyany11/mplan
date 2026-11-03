#!/usr/bin/env python3
"""Offline PlanRAG-style MDQA generator based on local SQL/Cypher files."""

from __future__ import annotations

import argparse
import copy
import json
import math
import random
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


RULE_TEXT_BLOCKS = {
    "AirDefense": "【防空反导可拦截规则】：\n1. 只有以下 threat_class 进入拦截决策：manned_aircraft、cruise_missile、ballistic_missile、hypersonic_glide、air_to_surface_missile、guided_bomb、uav、loitering_munition、rocket_artillery、mortar_round、anti_radiation_missile、anti_ship_missile。\n2. 若目标属于 asw_weapon、鱼雷、水下航行或其他 subsurface 目标，则当前防空反导系统视为不可拦截。\n3. 若某拦截资源的 preferred_targets 不包含当前目标的 threat_class，则该资源不可用于本次交战。\n4. 若当前距离不满足 min_range_km <= distance <= max_range_km，则该拦截资源不可用于本次交战。\n5. ballistic_missile 与 hypersonic_glide 优先匹配 terminal_missile_defense、midcourse_missile_defense、counter_hypersonic。\n6. cruise_missile、anti_ship_missile、manned_aircraft、air_to_surface_missile、anti_radiation_missile 优先匹配 area_air_defense、point_defense_missile、ciws_gun。\n7. guided_bomb、uav、loitering_munition 优先匹配 point_defense_missile、ciws_gun、counter_uas_soft_kill、counter_uas_hard_kill。\n8. rocket_artillery 与 mortar_round 优先匹配 counter_rocket_artillery_mortar、ciws_gun。\n9. 对 RCS <= 0.2 且 speed_band 属于 supersonic 或 hypersonic 的目标，若存在可用拦截资源，则建议双发齐射或多通道拦截。",
    "MissileDefense": "【反导作战规则】：\n1. 对弹道导弹目标优先使用THAAD、SM-3、PAC-3等反导武器。\n2. 外大气层威胁优先由SM-3承担；末段高空优先由THAAD承担；末段低空优先由PAC-3承担。\n3. 若目标为高超滑翔或机动再入目标，应提高拦截难度评估。",
    "AntiShipStrike": "【反舰打击规则】：\n1. 若目标为大型水面舰艇，优先选择反舰导弹而非对地巡航导弹。\n2. 若敌方具备强区域防空能力，应优先选择低RCS、具隐身或掠海突防特征的武器。\n3. 若攻击距离超过常规反舰导弹射程，则应改用远程弹道反舰或巡航打击平台。",
    "ElectronicWarfare": "【电子战规则】：\n1. 若路径存在THREAT_ZONE，则主动雷达制导武器和平台探测能力均可能受到压制。\n2. 被动制导、红外成像或惯导武器在强电磁压制区受影响相对较小。\n3. 在敌方防空网存在时，应优先使用电子战平台实施压制后再发起攻击。",
    "ASW": "【反潜战术规则】：\n1. 浅水区不利于核潜艇隐蔽机动，潜艇暴露风险上升。\n2. 若目标位于浅水区附近，优先调用航空反潜鱼雷或火箭助飞鱼雷。\n3. 深海环境更有利于攻击核潜艇伏击与规避。",
    "ReconWarning": "【侦察预警规则】：\n1. 若地形存在LOS_BLOCKED，应优先依赖空基预警平台或高性能远程雷达补足探测链路。\n2. 若目标处于低空突防状态，地面/舰载雷达探测可能受限制。\n3. 预警平台优先承担远程发现任务，火控雷达优先承担交战支援任务。",
    "ThreatAssessment": "【威胁评估规则】：\n1. 射程更远且能直接覆盖我方高价值目标的平台，威胁等级更高。\n2. 具备低RCS、隐身、掠海突防或高超声速特征的来袭武器，威胁等级上调。\n3. 若目标路径受THREAT_ZONE、LOS_BLOCKED或浅水环境影响较小，则其实际威胁更高。",
}

SCENARIO_TARGETS = {
    "AirDefense": 200,
    "MissileDefense": 100,
    "AntiShipStrike": 350,
    "ElectronicWarfare": 250,
    "ASW": 250,
    "ReconWarning": 250,
    "ThreatAssessment": 250,
}


@dataclass(frozen=True)
class Location:
    id: str
    name: str
    latitude: float
    longitude: float
    type: str


@dataclass(frozen=True)
class Platform:
    platform_id: str
    name: str
    faction: str
    domain: str
    platform_type: str
    max_speed_kmh: float


@dataclass(frozen=True)
class Equipment:
    equip_id: str
    name: str
    faction: str
    category: str
    max_range_km: float
    core_specs: Dict[str, Any]


@dataclass(frozen=True)
class Loadout:
    platform_id: str
    equip_id: str
    quantity: int


@dataclass(frozen=True)
class Deployment:
    platform_id: str
    location_id: str
    platform_name: str
    side: str
    platform_kind: str


@dataclass(frozen=True)
class EnvRelation:
    from_location_id: str
    to_location_id: str
    relation_type: str
    props: Dict[str, Any]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def split_top_level(text: str, delimiter: str = ",") -> List[str]:
    parts: List[str] = []
    current: List[str] = []
    depth = 0
    in_quote = False
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "'" and (i + 1 >= len(text) or text[i + 1] != "'"):
            in_quote = not in_quote
            current.append(ch)
        elif ch == "'" and i + 1 < len(text) and text[i + 1] == "'":
            current.append("''")
            i += 1
        elif not in_quote and ch in "([{":
            depth += 1
            current.append(ch)
        elif not in_quote and ch in ")]}":
            depth -= 1
            current.append(ch)
        elif not in_quote and depth == 0 and ch == delimiter:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
        i += 1
    if current:
        parts.append("".join(current).strip())
    return parts


def split_sql_tuples(values_blob: str) -> List[str]:
    tuples: List[str] = []
    current: List[str] = []
    depth = 0
    in_quote = False
    i = 0
    while i < len(values_blob):
        ch = values_blob[i]
        if ch == "'" and (i + 1 >= len(values_blob) or values_blob[i + 1] != "'"):
            in_quote = not in_quote
            current.append(ch)
        elif ch == "'" and i + 1 < len(values_blob) and values_blob[i + 1] == "'":
            current.append("''")
            i += 1
        elif not in_quote and ch == "(":
            depth += 1
            current.append(ch)
        elif not in_quote and ch == ")":
            depth -= 1
            current.append(ch)
            if depth == 0:
                tuples.append("".join(current).strip())
                current = []
        else:
            if depth > 0:
                current.append(ch)
        i += 1
    return tuples


def sql_literal_to_value(token: str) -> Any:
    value = token.strip()
    if not value:
        return None
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1].replace("''", "'")
    if value.lower() == "null":
        return None
    if value.lower() == "true":
        return True
    if value.lower() == "false":
        return False
    try:
        if "." in value:
            return float(value)
        return int(value)
    except ValueError:
        return value


def parse_insert_rows(sql_text: str, table: str) -> List[Dict[str, Any]]:
    pattern = re.compile(
        rf"INSERT INTO\s+{re.escape(table)}\s*\((.*?)\)\s*VALUES\s*(.*?);",
        re.DOTALL,
    )
    match = pattern.search(sql_text)
    if not match:
        return []
    columns = [col.strip() for col in match.group(1).split(",")]
    blob = re.sub(r"--.*?$", "", match.group(2), flags=re.MULTILINE)
    rows: List[Dict[str, Any]] = []
    for raw_tuple in split_sql_tuples(blob):
        fields = split_top_level(raw_tuple[1:-1])
        rows.append({col: sql_literal_to_value(val) for col, val in zip(columns, fields)})
    return rows


def parse_props_blob(blob: str) -> Dict[str, Any]:
    props: Dict[str, Any] = {}
    for token in split_top_level(blob):
        if not token or ":" not in token:
            continue
        key, raw_value = token.split(":", 1)
        props[key.strip()] = sql_literal_to_value(raw_value.strip())
    return props


def parse_locations(cypher_text: str) -> Dict[str, Location]:
    pattern = re.compile(
        r"CREATE\s+\(:Location\s+\{id:\s*'([^']+)',\s*name:\s*'([^']+)',\s*loc:\s*point\(\{latitude:\s*([-\d.]+),\s*longitude:\s*([-\d.]+)\}\),\s*type:\s*'([^']+)'\}\);"
    )
    locations: Dict[str, Location] = {}
    for match in pattern.finditer(cypher_text):
        loc = Location(
            id=match.group(1),
            name=match.group(2),
            latitude=float(match.group(3)),
            longitude=float(match.group(4)),
            type=match.group(5),
        )
        locations[loc.id] = loc
    return locations


ENEMY_WORD_RE = re.compile(r"敌方")


def sanitize_visible_value(value: Any) -> Any:
    if isinstance(value, str):
        return ENEMY_WORD_RE.sub("", value)
    if isinstance(value, list):
        return [sanitize_visible_value(item) for item in value]
    if isinstance(value, dict):
        return {key: sanitize_visible_value(item) for key, item in value.items()}
    return value


def parse_env_relations(cypher_text: str) -> List[EnvRelation]:
    blocks = re.findall(r"(MATCH\s+.*?CREATE\s+.*?;)", cypher_text, flags=re.DOTALL)
    relations: List[EnvRelation] = []
    for block in blocks:
        if "LOS_BLOCKED" not in block and "THREAT_ZONE" not in block and "SHALLOW_WATER" not in block:
            continue
        alias_map = dict(re.findall(r"\((\w+):Location\s+\{id:\s*'([^']+)'\}\)", block))
        for src_alias, rel_type, props_blob, dst_alias in re.findall(
            r"\((\w+)\)-\[:([A-Z_]+)\s*\{(.*?)\}\]->\((\w+)\)",
            block,
            flags=re.DOTALL,
        ):
            if src_alias not in alias_map or dst_alias not in alias_map:
                continue
            relations.append(
                EnvRelation(
                    from_location_id=alias_map[src_alias],
                    to_location_id=alias_map[dst_alias],
                    relation_type=rel_type,
                    props=parse_props_blob(props_blob),
                )
            )
    return relations


def parse_deployments(cypher_text: str) -> List[Deployment]:
    blocks = re.findall(r"(MATCH\s+.*?CREATE\s+.*?;)", cypher_text, flags=re.DOTALL)
    deployments: List[Deployment] = []
    for block in blocks:
        if "DEPLOYED_AT" not in block:
            continue
        loc_match = re.search(r"MATCH\s+\(l:Location\s+\{id:\s*'([^']+)'\}\)", block)
        if not loc_match:
            continue
        location_id = loc_match.group(1)
        for side, platform_id, name, platform_kind in re.findall(
            r"\(\w+:Platform:(Red|Blue)\s+\{id:\s*'([^']+)',\s*name:\s*'([^']+)',\s*type:\s*'([^']+)'\}\)-\[:DEPLOYED_AT]->\(l\)",
            block,
        ):
            deployments.append(
                Deployment(
                    platform_id=platform_id,
                    location_id=location_id,
                    platform_name=name,
                    side="红方" if side == "Red" else "蓝方",
                    platform_kind=platform_kind,
                )
            )
    return deployments


class World:
    def __init__(self, sql_path: Path, cypher_path: Path) -> None:
        sql_text = sql_path.read_text(encoding="utf-8")
        cypher_text = cypher_path.read_text(encoding="utf-8")

        self.locations = parse_locations(cypher_text)
        self.env_relations = parse_env_relations(cypher_text)
        self.deployments = parse_deployments(cypher_text)

        equipment_rows = parse_insert_rows(sql_text, "equipment_catalog")
        platform_rows = parse_insert_rows(sql_text, "military_platforms")
        loadout_rows = parse_insert_rows(sql_text, "platform_loadout")

        self.equipment: Dict[str, Equipment] = {}
        for row in equipment_rows:
            core_specs = row["core_specs"]
            if isinstance(core_specs, str):
                try:
                    parsed_specs = json.loads(core_specs)
                except json.JSONDecodeError:
                    parsed_specs = {}
            else:
                parsed_specs = {}
            eq = Equipment(
                equip_id=str(row["equip_id"]),
                name=str(row["name"]),
                faction=str(row["faction"]),
                category=str(row["category"]),
                max_range_km=float(row["max_range_km"] or 0.0),
                core_specs=parsed_specs,
            )
            self.equipment[eq.equip_id] = eq

        self.platforms: Dict[str, Platform] = {}
        for row in platform_rows:
            platform = Platform(
                platform_id=str(row["platform_id"]),
                name=str(row["name"]),
                faction=str(row["faction"]),
                domain=str(row["domain"]),
                platform_type=str(row["platform_type"]),
                max_speed_kmh=float(row["max_speed_kmh"] or 0.0),
            )
            self.platforms[platform.platform_id] = platform

        self.loadouts = [
            Loadout(
                platform_id=str(row["platform_id"]),
                equip_id=str(row["equip_id"]),
                quantity=int(row["quantity"] or 0),
            )
            for row in loadout_rows
        ]

        self.platform_to_loadouts: Dict[str, List[Loadout]] = defaultdict(list)
        for item in self.loadouts:
            self.platform_to_loadouts[item.platform_id].append(item)

        self.deployment_by_platform = {item.platform_id: item for item in self.deployments}
        self.env_map: Dict[Tuple[str, str], List[EnvRelation]] = defaultdict(list)
        for rel in self.env_relations:
            self.env_map[(rel.from_location_id, rel.to_location_id)].append(rel)

        self.platforms_by_faction: Dict[str, List[Platform]] = defaultdict(list)
        for platform in self.platforms.values():
            self.platforms_by_faction[platform.faction].append(platform)
        self.platforms_by_location: Dict[str, List[Platform]] = defaultdict(list)
        for dep in self.deployments:
            platform = self.platforms.get(dep.platform_id)
            if platform is not None:
                self.platforms_by_location[dep.location_id].append(platform)

    def get_location(self, location_id: str) -> Location:
        return self.locations[location_id]

    def get_deployment(self, platform_id: str) -> Optional[Deployment]:
        return self.deployment_by_platform.get(platform_id)

    def get_location_of_platform(self, platform_id: str) -> Optional[Location]:
        dep = self.get_deployment(platform_id)
        if dep is None:
            return None
        return self.locations.get(dep.location_id)

    def get_distance_between_platforms(self, a_id: str, b_id: str) -> Optional[float]:
        a = self.get_location_of_platform(a_id)
        b = self.get_location_of_platform(b_id)
        if a is None or b is None:
            return None
        return haversine_km(a.latitude, a.longitude, b.latitude, b.longitude)

    def get_distance_between_location_and_platform(self, location_id: str, platform_id: str) -> Optional[float]:
        loc = self.locations.get(location_id)
        target = self.get_location_of_platform(platform_id)
        if loc is None or target is None:
            return None
        return haversine_km(loc.latitude, loc.longitude, target.latitude, target.longitude)

    def get_env_between(self, a_location_id: str, b_location_id: str) -> List[EnvRelation]:
        return list(self.env_map.get((a_location_id, b_location_id), [])) + list(
            self.env_map.get((b_location_id, a_location_id), [])
        )

    def get_platform_env(self, a_id: str, b_id: str) -> List[EnvRelation]:
        a_dep = self.get_deployment(a_id)
        b_dep = self.get_deployment(b_id)
        if a_dep is None or b_dep is None:
            return []
        return self.get_env_between(a_dep.location_id, b_dep.location_id)

    def get_loadout_equipment(self, platform_id: str) -> List[Equipment]:
        results: List[Equipment] = []
        for item in self.platform_to_loadouts.get(platform_id, []):
            eq = self.equipment.get(item.equip_id)
            if eq is not None:
                results.append(eq)
        return results


def spec_float(eq: Equipment, key: str, default: float = 0.0) -> float:
    raw = eq.core_specs.get(key, default)
    if isinstance(raw, (int, float)):
        return float(raw)
    try:
        return float(raw)
    except (ValueError, TypeError):
        return default


def spec_text(eq: Equipment, key: str) -> str:
    raw = eq.core_specs.get(key, "")
    return "" if raw is None else str(raw)


def spec_list(eq: Equipment, key: str) -> List[str]:
    raw = eq.core_specs.get(key, [])
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(item) for item in raw]
    if isinstance(raw, tuple):
        return [str(item) for item in raw]
    text = str(raw).strip()
    if not text:
        return []
    return [text]


def weapon_speed(eq: Equipment) -> float:
    return spec_float(eq, "speed_mach", 0.0)


def weapon_rcs(eq: Equipment) -> float:
    return spec_float(eq, "rcs", 0.5)


def weapon_guidance(eq: Equipment) -> str:
    return spec_text(eq, "guidance")


def weapon_penetration(eq: Equipment) -> str:
    return spec_text(eq, "penetration") or spec_text(eq, "trajectory")


def weapon_trajectory(eq: Equipment) -> str:
    return spec_text(eq, "trajectory")


def weapon_target_domain(eq: Equipment) -> str:
    return spec_text(eq, "target_domain")


def weapon_min_range(eq: Equipment) -> float:
    return spec_float(eq, "min_range_km", 0.0)


def weapon_threat_class(eq: Equipment) -> str:
    return spec_text(eq, "threat_class")


def weapon_launch_domain(eq: Equipment) -> str:
    return spec_text(eq, "launch_domain")


def weapon_flight_profile(eq: Equipment) -> str:
    return spec_text(eq, "flight_profile")


def weapon_threat_band(eq: Equipment) -> str:
    return spec_text(eq, "threat_band")


def weapon_speed_band(eq: Equipment) -> str:
    return spec_text(eq, "speed_band")


def interceptor_class(eq: Equipment) -> str:
    return spec_text(eq, "interceptor_class")


def interceptor_layer(eq: Equipment) -> str:
    return spec_text(eq, "engagement_layer")


def interceptor_domain(eq: Equipment) -> str:
    return spec_text(eq, "engagement_domain")


def kill_mechanism(eq: Equipment) -> str:
    return spec_text(eq, "kill_mechanism")


def preferred_targets(eq: Equipment) -> List[str]:
    return spec_list(eq, "preferred_targets")


def is_missile(eq: Equipment) -> bool:
    text = eq.category + eq.name
    return any(token in text for token in ["导弹", "鱼雷", "火箭", "近防炮", "诱饵"])


def is_ballistic(eq: Equipment) -> bool:
    text = eq.category + eq.name + weapon_trajectory(eq) + weapon_penetration(eq)
    return any(token in text for token in ["弹道", "高超", "滑翔"])


def is_true_ballistic_threat(eq: Equipment) -> bool:
    text = eq.category + eq.name + weapon_trajectory(eq) + weapon_penetration(eq)
    if "雷达" in text:
        return False
    if not is_missile(eq):
        return False
    if any(token in text for token in ["鱼雷", "反潜", "水下", "火箭助飞鱼雷", "反舰巡航", "巡航导弹", "空对空", "反辐射", "防空", "拦截"]):
        return False
    if any(token in text for token in ["弹道导弹", "反舰弹道导弹", "高超", "滑翔", "机动再入", "机动飞行"]):
        return True
    return False


def is_air_defense(eq: Equipment) -> bool:
    if interceptor_class(eq):
        return True
    text = eq.category + eq.name
    return any(token in text for token in ["防空", "反导", "近防炮", "拦截"])


def is_missile_defense(eq: Equipment) -> bool:
    if interceptor_class(eq) in {"terminal_missile_defense", "midcourse_missile_defense", "counter_hypersonic"}:
        return True
    text = eq.category + eq.name
    return any(token in text for token in ["反导", "THAAD", "SM-3", "PAC-3", "爱国者", "萨德"])


def is_close_in(eq: Equipment) -> bool:
    if interceptor_class(eq) in {"point_defense_missile", "ciws_gun", "counter_rocket_artillery_mortar", "counter_uas_hard_kill", "counter_uas_soft_kill"}:
        return True
    text = eq.category + eq.name
    return "近防炮" in text or "RAM" in eq.name or "海拉姆" in eq.name or eq.max_range_km <= 15.0


def is_anti_ship(eq: Equipment) -> bool:
    text = eq.category + eq.name + weapon_target_domain(eq)
    return any(token in text for token in ["反舰", "舰", "水面"])


def is_land_attack(eq: Equipment) -> bool:
    text = eq.category + eq.name + weapon_target_domain(eq)
    return any(token in text for token in ["对地", "陆上"]) and not is_anti_ship(eq)


def is_ew_equipment(eq: Equipment) -> bool:
    text = eq.category + eq.name + weapon_guidance(eq)
    return any(token in text for token in ["电子战", "干扰", "诱饵"])


def is_radar(eq: Equipment) -> bool:
    return "雷达" in eq.category or "雷达" in eq.name


def is_asw_weapon(eq: Equipment) -> bool:
    text = eq.category + eq.name + weapon_target_domain(eq)
    return any(token in text for token in ["反潜", "鱼雷", "水下"])


def is_tagged_air_threat(eq: Equipment) -> bool:
    return weapon_threat_class(eq) in {
        "manned_aircraft",
        "cruise_missile",
        "ballistic_missile",
        "hypersonic_glide",
        "air_to_surface_missile",
        "guided_bomb",
        "uav",
        "loitering_munition",
        "rocket_artillery",
        "mortar_round",
        "anti_radiation_missile",
        "anti_ship_missile",
    }


def is_interceptable_threat(eq: Equipment) -> bool:
    if weapon_threat_class(eq) in {"asw_weapon", "torpedo"}:
        return False
    if weapon_flight_profile(eq) == "subsurface_run":
        return False
    if "水下" in weapon_target_domain(eq):
        return False
    return is_tagged_air_threat(eq)


def can_intercept_target(eq: Equipment, threat: Equipment, distance_km: float) -> bool:
    if not interceptor_class(eq):
        return False
    threat_class = weapon_threat_class(threat)
    if not threat_class or not is_interceptable_threat(threat):
        return False
    targets = set(preferred_targets(eq))
    if targets and threat_class not in targets:
        return False
    if distance_km < weapon_min_range(eq) or distance_km > eq.max_range_km:
        return False
    return True


def is_surface_strike_weapon(eq: Equipment) -> bool:
    if is_asw_weapon(eq):
        return False
    text = eq.category + eq.name + weapon_target_domain(eq) + weapon_penetration(eq)
    if any(token in text for token in ["空对空", "防空", "反导", "反坦克"]):
        return False
    return any(token in text for token in ["反舰", "巡航导弹", "对地", "掠海", "舰"])


def is_valid_anti_ship_strike_weapon(eq: Equipment) -> bool:
    text = eq.category + eq.name + weapon_target_domain(eq) + weapon_penetration(eq) + weapon_trajectory(eq)
    if any(token in text for token in ["鱼雷", "反潜", "水下", "空对空", "反辐射", "防空", "反导", "拦截"]):
        return False
    if is_anti_ship(eq):
        return True
    if any(token in text for token in ["反舰弹道导弹", "高超", "弹道导弹"]) and ("舰" in text or "反舰" in text):
        return True
    if is_land_attack(eq) and eq.max_range_km >= 800:
        return True
    return False


def is_awacs_platform(platform: Platform) -> bool:
    return "预警" in platform.platform_type or "预警" in platform.name


def is_ew_platform(platform: Platform) -> bool:
    return "电子战" in platform.platform_type or "电子战" in platform.name


def is_submarine_platform(platform: Platform) -> bool:
    return "潜艇" in platform.platform_type or "潜艇" in platform.name


def is_large_surface(platform: Platform) -> bool:
    text = platform.platform_type + platform.name
    return any(token in text for token in ["驱逐舰", "巡洋舰", "航空母舰", "护卫舰"])


def has_strong_air_defense(world: World, platform_id: str) -> bool:
    score = 0
    platform = world.platforms.get(platform_id)
    if platform and any(token in platform.platform_type for token in ["驱逐舰", "巡洋舰", "防空营", "反导阵地"]):
        score += 2
    for eq in world.get_loadout_equipment(platform_id):
        if is_air_defense(eq):
            score += 2
        if is_missile_defense(eq):
            score += 2
        if is_radar(eq):
            score += 1
    return score >= 5


def choose_terminal_engagement_distance(rng: random.Random, threat: Equipment, platform_distance_km: float) -> float:
    text = threat.name + threat.category + weapon_penetration(threat) + weapon_trajectory(threat)
    if any(token in text for token in ["掠海", "低空", "末段"]) and platform_distance_km > 30:
        options = [(3.4, (2.0, 5.0)), (3.0, (5.0, 10.0)), (2.2, (10.0, 25.0)), (1.6, (25.0, 50.0)), (1.2, (50.0, 80.0))]
    elif weapon_speed(threat) >= 2.5:
        options = [(3.0, (2.0, 6.0)), (2.6, (6.0, 15.0)), (2.0, (15.0, 35.0)), (1.4, (35.0, 80.0))]
    else:
        options = [(2.4, (5.0, 20.0)), (2.2, (20.0, 40.0)), (1.8, (40.0, 70.0)), (1.2, (70.0, 100.0))]
    total = sum(weight for weight, _ in options)
    pivot = rng.random() * total
    acc = 0.0
    for weight, (lower, upper) in options:
        acc += weight
        if acc >= pivot:
            clipped_upper = min(platform_distance_km, upper)
            clipped_lower = min(lower, clipped_upper)
            return round(rng.uniform(clipped_lower, clipped_upper), 1)
    lower, upper = options[-1][1]
    clipped_upper = min(platform_distance_km, upper)
    clipped_lower = min(lower, clipped_upper)
    return round(rng.uniform(clipped_lower, clipped_upper), 1)


def air_defense_distance_bucket_target(total_count: int) -> Dict[str, int]:
    close_count = min(50, total_count)
    remaining = max(total_count - close_count, 0)
    mid_count = remaining // 2
    long_count = remaining - mid_count
    return {
        "0_5": close_count,
        "5_100": mid_count,
        "100_plus": long_count,
    }


def find_best_air_defense_weapon(world: World, platform_id: str, threat: Equipment, distance_km: float) -> Optional[Equipment]:
    candidates = [
        eq
        for eq in world.get_loadout_equipment(platform_id)
        if is_air_defense(eq) and weapon_min_range(eq) <= distance_km <= eq.max_range_km
    ]
    if not candidates:
        return None
    if distance_km <= 5:
        close = [eq for eq in candidates if is_close_in(eq)]
        if close:
            return sorted(close, key=lambda eq: (eq.max_range_km, weapon_speed(eq)), reverse=True)[0]
    scored: List[Tuple[Tuple[float, float, float], Equipment]] = []
    for eq in candidates:
        usable = 1.0 if eq.max_range_km >= min(distance_km, max(eq.max_range_km, 1.0)) else 0.0
        scored.append(
            (
                (
                    usable,
                    2.0 if is_missile_defense(eq) and is_ballistic(threat) else 0.0,
                    eq.max_range_km,
                ),
                eq,
            )
        )
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1] if scored else None


def score_air_defense_weapon(world: World, platform_id: str, eq: Equipment, threat: Equipment, distance_km: float) -> float:
    # Air-defense engagement distance is the current distance from the incoming missile
    # to the defended platform/target, not the launch platform-to-platform separation.
    if distance_km > eq.max_range_km or distance_km < weapon_min_range(eq):
        return -999.0

    score = 0.0
    if distance_km <= 5:
        score += 4.2 if is_close_in(eq) else 0.2
    else:
        score += 3.0 if not is_close_in(eq) else 1.0
    if eq.max_range_km >= distance_km:
        score += 2.0
    score += min(eq.max_range_km / 200.0, 2.0)
    if is_missile_defense(eq) and is_ballistic(threat):
        score += 1.5
    if weapon_speed(threat) >= 2.5 and not is_close_in(eq):
        score += 0.8
    if distance_km <= 5 and not is_close_in(eq):
        score -= 1.0
    return score


def find_best_missile_defense_weapon(world: World, platform_id: str, threat: Equipment) -> Optional[Equipment]:
    candidates = [eq for eq in world.get_loadout_equipment(platform_id) if is_missile_defense(eq)]
    if not candidates:
        return None
    phase = classify_ballistic_phase(threat)
    preferred_tokens = {
        "exo": ["SM-3"],
        "high_terminal": ["THAAD", "萨德"],
        "low_terminal": ["PAC-3", "爱国者"],
    }[phase]
    preferred = [eq for eq in candidates if any(token in eq.name for token in preferred_tokens)]
    if preferred:
        return sorted(preferred, key=lambda eq: eq.max_range_km, reverse=True)[0]
    return sorted(candidates, key=lambda eq: eq.max_range_km, reverse=True)[0]


def score_missile_defense_weapon(eq: Equipment, phase: str) -> float:
    preferred_tokens = {
        "exo": ["SM-3"],
        "high_terminal": ["THAAD", "萨德"],
        "low_terminal": ["PAC-3", "爱国者"],
    }[phase]
    score = 2.0 if any(token in eq.name for token in preferred_tokens) else 0.5
    score += min(eq.max_range_km / 500.0, 2.5)
    return score


def missile_defense_platform_score(world: World, platform_id: str, phase: str) -> Tuple[int, float]:
    tokens_by_phase = {
        "exo": ["SM-3"],
        "high_terminal": ["THAAD", "萨德"],
        "low_terminal": ["PAC-3", "爱国者"],
    }
    best_match = 0
    best_range = 0.0
    for eq in world.get_loadout_equipment(platform_id):
        if not is_missile_defense(eq):
            continue
        match = 1 if any(token in eq.name for token in tokens_by_phase[phase]) else 0
        if match > best_match or (match == best_match and eq.max_range_km > best_range):
            best_match = match
            best_range = eq.max_range_km
    return best_match, best_range


def score_strike_weapon(
    world: World,
    attacker_id: str,
    target_id: str,
    eq: Equipment,
    distance_km: float,
) -> float:
    target_has_ad = has_strong_air_defense(world, target_id)
    if eq.max_range_km < distance_km:
        return -999.0
    range_ratio = eq.max_range_km / max(distance_km, 1.0)
    if range_ratio < 1.0:
        reach_fit = -2.0
    elif range_ratio <= 1.35:
        reach_fit = 3.2
    elif range_ratio <= 2.0:
        reach_fit = 2.5
    elif range_ratio <= 4.0:
        reach_fit = 1.6
    else:
        reach_fit = 0.8
    stealth_bonus = 1.0 if (weapon_rcs(eq) <= 0.2 or "隐身" in weapon_penetration(eq)) else 0.0
    sea_skimming_bonus = 1.0 if "掠海" in weapon_penetration(eq) else 0.0
    anti_ship_bonus = 2.0 if is_anti_ship(eq) and is_large_surface(world.platforms[target_id]) else 0.0
    long_range_substitute_bonus = 0.0
    if eq.max_range_km >= distance_km and not is_anti_ship(eq) and is_land_attack(eq):
        long_range_substitute_bonus = 0.5
    anti_ship_ballistic_bonus = 1.5 if ("反舰弹道导弹" in (eq.category + eq.name) and eq.max_range_km >= distance_km) else 0.0
    ad_bonus = stealth_bonus + sea_skimming_bonus if target_has_ad else 0.0
    speed_bonus = min(weapon_speed(eq), 4.0) / 4.0
    base = reach_fit + anti_ship_ballistic_bonus + long_range_substitute_bonus
    detail = anti_ship_bonus + ad_bonus + speed_bonus
    return base + detail


def choose_best_strike_weapon(
    world: World,
    attacker_id: str,
    target_id: str,
    distance_km: float,
) -> Optional[Equipment]:
    target_has_ad = has_strong_air_defense(world, target_id)
    candidates = [eq for eq in world.get_loadout_equipment(attacker_id) if is_missile(eq)]
    offensive = [eq for eq in candidates if is_valid_anti_ship_strike_weapon(eq)]
    if not offensive:
        return None
    scored: List[Tuple[Tuple[float, float, float, float, float], Equipment]] = []
    for eq in offensive:
        if eq.max_range_km < distance_km:
            continue
        range_ratio = eq.max_range_km / max(distance_km, 1.0)
        if range_ratio <= 1.35:
            reach_fit = 3.0
        elif range_ratio <= 2.0:
            reach_fit = 2.2
        elif range_ratio <= 4.0:
            reach_fit = 1.3
        else:
            reach_fit = 0.7
        stealth_bonus = 1.0 if (weapon_rcs(eq) <= 0.2 or "隐身" in weapon_penetration(eq)) else 0.0
        sea_skimming_bonus = 1.0 if "掠海" in weapon_penetration(eq) else 0.0
        anti_ship_bonus = 2.0 if is_anti_ship(eq) and is_large_surface(world.platforms[target_id]) else 0.0
        long_range_substitute_bonus = 0.0
        if eq.max_range_km >= distance_km and not is_anti_ship(eq) and is_land_attack(eq):
            long_range_substitute_bonus = 0.5
        anti_ship_ballistic_bonus = 1.5 if ("反舰弹道导弹" in (eq.category + eq.name) and eq.max_range_km >= distance_km) else 0.0
        ad_bonus = stealth_bonus + sea_skimming_bonus if target_has_ad else 0.0
        scored.append(
            (
                (
                    reach_fit + anti_ship_ballistic_bonus + long_range_substitute_bonus,
                    anti_ship_bonus + ad_bonus,
                    -abs(eq.max_range_km - distance_km),
                    -weapon_rcs(eq),
                    1.0 if is_anti_ship(eq) else 0.0,
                ),
                eq,
            )
        )
    scored.sort(key=lambda item: item[0], reverse=True)
    if not scored:
        return None
    best = scored[0][1]
    if best.max_range_km < distance_km:
        return None
    return best


def classify_ballistic_phase(eq: Equipment) -> str:
    text = eq.name + eq.category + weapon_trajectory(eq) + weapon_penetration(eq)
    if "外大气层" in text or eq.max_range_km >= 1500:
        return "exo"
    if any(token in text for token in ["高超", "滑翔", "高空", "机动再入"]) or eq.max_range_km >= 500:
        return "high_terminal"
    return "low_terminal"


def pick_first(seq: Iterable[Any]) -> Optional[Any]:
    for item in seq:
        return item
    return None


class PlanRAGGenerator:
    def __init__(self, world: World, rng: random.Random) -> None:
        self.world = world
        self.rng = rng
        self.answer_counts_by_scenario: Dict[str, Counter[str]] = defaultdict(Counter)
        self.air_defense_distance_counts: Counter[str] = Counter()
        self.air_defense_distance_targets = air_defense_distance_bucket_target(
            SCENARIO_TARGETS["AirDefense"]
        )
        self.templates = {
            "AirDefense": [
                "敌方“{attacker_platform}”从“{attacker_area}”方向发起非弹道低空突防，目标指向我方位于“{defender_area}”的“{defender_platform}”。",
                "敌方“{attacker_platform}”从“{attacker_area}”方向对我方位于“{defender_area}”的“{defender_platform}”发起非弹道来袭。",
                "敌方依托“{attacker_area}”方向平台“{attacker_platform}”对我方“{defender_area}”内“{defender_platform}”实施巡航/反舰导弹突防。",
                "从“{attacker_area}”方向来袭的敌方“{attacker_platform}”正以非弹道方式逼近我方位于“{defender_area}”的“{defender_platform}”。",
            ],
            "MissileDefense": [
                "敌方“{attacker_platform}”从“{attacker_area}”方向对我方“{target_area}”发起弹道打击。请判断我方应优先使用哪型反导武器。",
                "针对从“{attacker_area}”射向“{target_area}”的来袭弹道威胁，请判断首选反导武器。",
                "我方监测到“{attacker_area}”的“{attacker_platform}”对“{target_area}”发起弹道打击。请给出首选反导武器。",
            ],
            "AntiShipStrike": [
                "我方“{attacker_platform}”位于“{attacker_area}”，敌方“{defender_platform}”位于“{defender_area}”。请判断首选反舰打击武器。",
                "针对位于“{defender_area}”的敌方“{defender_platform}”，请判断“{attacker_area}”内“{attacker_platform}”的首选打击武器。",
                "请判断“{attacker_platform}”对“{defender_platform}”实施反舰打击时的首选武器。",
            ],
            "ElectronicWarfare": [
                "我方准备从“{attacker_area}”方向对“{defender_area}”内敌方“{defender_platform}”实施侦察或打击。请判断首选电子战措施。",
                "“{attacker_platform}”从“{attacker_area}”对“{defender_area}”发起行动时，请判断首选电子战措施。",
                "若我方从“{attacker_area}”攻击部署在“{defender_area}”的敌方“{defender_platform}”，请给出首选电子战措施。",
            ],
            "ASW": [
                "敌方“{defender_platform}”当前在“{defender_area}”附近活动。请判断我方“{attacker_platform}”的首选反潜武器。",
                "我方准备对“{defender_area}”方向的敌方潜艇目标实施反潜搜索与攻击。请给出首选反潜武器。",
                "针对在“{defender_area}”附近活动的“{defender_platform}”，请判断最合适的反潜打击手段。",
            ],
            "ReconWarning": [
                "我方需要持续监视位于“{defender_area}”的敌方“{defender_platform}”。请判断首选远程探测手段。",
                "若从“{attacker_area}”监视“{defender_area}”的敌方目标，请判断首选预警/雷达平台。",
                "请判断我方监视“{defender_platform}”方向时的首选探测手段。",
            ],
            "ThreatAssessment": [
                "当前敌方在多个方向部署了打击平台。请判断对我方“{target_area}”威胁最大的敌方目标。",
                "请判断对我方“{target_area}”最危险的敌方打击来源。",
                "我方需要快速识别最危险的敌方来袭目标。请给出首要威胁对象。",
            ],
        }
        self.question_tails = {
            "AirDefense": [
                "回答时请明确指出命中的防空规则条款。",
                "请同时说明是否需要双发齐射。",
                "请给出拦截难度的高低判断。",
                "请用一句话概括最终拦截建议。",
                "请特别关注目标RCS与突防方式。",
                "请同步说明我方拦截窗口是否充足。",
            ],
            "MissileDefense": [
                "回答时请明确来袭威胁属于哪一拦截阶段。",
                "请说明为什么不是另外两类反导武器优先。",
                "请同步给出拦截难度评估。",
                "请特别注意是否存在高超/机动再入特征。",
                "请用规则条款解释你的选择。",
                "请说明该目标更适合哪一层反导体系处理。",
            ],
            "AntiShipStrike": [
                "回答时请说明敌方防空能力是否影响选弹。",
                "请同步判断是否超出常规反舰导弹射程。",
                "请说明为何不优先选用对地巡航导弹。",
                "请突出低RCS或掠海突防因素。",
                "请给出你选择该武器的核心依据。",
                "请同步说明该方案的主要风险。",
            ],
            "ElectronicWarfare": [
                "回答时请明确是先压制还是先攻击。",
                "请说明主动雷达制导为何受THREAT_ZONE影响。",
                "请同步比较被动/红外/惯导方案的适用性。",
                "请给出你的电子战优先顺序建议。",
                "请说明若不做压制会出现什么问题。",
                "请用一句话概括最稳妥的作战流程。",
            ],
            "ASW": [
                "回答时请明确浅水环境的影响。",
                "请说明为何优先采用当前反潜武器。",
                "请同步评估目标潜艇的暴露风险。",
                "请比较浅水与深海环境下的处置差异。",
                "请给出你对搜索与攻击顺序的建议。",
                "请说明该海域环境对潜艇隐蔽性的影响。",
            ],
            "ReconWarning": [
                "回答时请明确最适合承担远程发现任务的平台。",
                "请说明为什么不是火控雷达优先。",
                "请同步说明LOS_BLOCKED对探测链的影响。",
                "请给出补盲的最优侦察资源。",
                "请用规则条款支撑你的选择。",
                "请说明低空突防目标为何更难发现。",
            ],
            "ThreatAssessment": [
                "回答时请明确威胁排序第一名的理由。",
                "请说明射程与突防特征如何共同影响威胁等级。",
                "请同步说明另外两路威胁为何次之。",
                "请重点比较低RCS与环境约束因素。",
                "请用一句话总结最危险来袭目标。",
                "请给出威胁判断的核心依据。",
            ],
        }
        self.focus_a = [
            "请优先围绕规则匹配来回答。",
            "请优先围绕空间部署关系来回答。",
            "请优先围绕武器参数差异来回答。",
            "请优先围绕距离与射程约束来回答。",
            "请优先围绕平台角色分工来回答。",
            "请优先围绕交战层次来回答。",
            "请优先围绕突防方式与制导方式来回答。",
            "请优先围绕风险评估来回答。",
            "请优先围绕推荐动作的先后顺序来回答。",
            "请优先围绕敌我关键能力对比来回答。",
        ]
        self.focus_b = [
            "请给出最核心的判断依据。",
            "请避免只回答装备名称。",
            "请同时体现图谱与关系库的协同查询过程。",
            "请突出本题的战术含义。",
            "请说明替代方案为何不优先。",
            "请尽量压缩成明确的决策结论。",
            "请标明哪一步最关键。",
            "请注意不要忽略环境约束。",
            "请同步说明最终风险等级。",
            "请在结论中体现优先级。",
        ]

    def finalize_question(self, scenario: str, base_question: str, qnum: int) -> str:
        return base_question

    def finalize_air_defense_question(self, base_question: str, qnum: int, engagement_distance: float) -> str:
        return base_question

    def force_unique_question(self, question: str, qnum: int) -> str:
        return question

    def choose_air_defense_engagement_distance(
        self, threat: Equipment, platform_distance_km: float
    ) -> float:
        feasible_buckets: List[str] = []
        if platform_distance_km > 0:
            feasible_buckets.append("0_5")
        if platform_distance_km > 5:
            feasible_buckets.append("5_100")
        if platform_distance_km > 100:
            feasible_buckets.append("100_plus")

        if not feasible_buckets:
            return max(round(platform_distance_km, 1), 0.1)

        preferred_bucket = min(
            feasible_buckets,
            key=lambda bucket: self.air_defense_distance_counts[bucket] / max(self.air_defense_distance_targets[bucket], 1),
        )

        if preferred_bucket == "0_5":
            upper = min(platform_distance_km, 5.0)
            lower = min(0.1, upper)
        elif preferred_bucket == "5_100":
            lower = 5.1
            upper = min(platform_distance_km, 100.0)
        else:
            lower = 100.1
            upper = platform_distance_km

        if upper < lower:
            fallback = max(min(platform_distance_km, 5.0), 0.1)
            preferred_bucket = "0_5"
            lower, upper = 0.1, fallback

        distance = round(self.rng.uniform(lower, upper), 1)
        self.air_defense_distance_counts[preferred_bucket] += 1
        return max(min(distance, platform_distance_km), 0.1)

    def build_dataset(self, total_count: int) -> List[Dict[str, Any]]:
        targets = self.allocate_counts(total_count)
        self.air_defense_distance_targets = air_defense_distance_bucket_target(
            targets.get("AirDefense", SCENARIO_TARGETS["AirDefense"])
        )
        self.air_defense_distance_counts = Counter()
        methods = {
            "AirDefense": self.generate_air_defense,
            "MissileDefense": self.generate_missile_defense,
            "AntiShipStrike": self.generate_anti_ship_strike,
            "ElectronicWarfare": self.generate_electronic_warfare,
            "ASW": self.generate_asw,
            "ReconWarning": self.generate_recon_warning,
            "ThreatAssessment": self.generate_threat_assessment,
        }
        items: List[Dict[str, Any]] = []
        seen_questions: set[str] = set()
        qnum = 1
        for scenario, count in targets.items():
            attempts = 0
            while count > 0 and attempts < count * 100:
                attempts += 1
                sample = methods[scenario](qnum)
                if sample is None:
                    continue
                items.append(sample)
                self.answer_counts_by_scenario[sample["scenario"]][sample["_answer_key"]] += 1
                qnum += 1
                count -= 1
        items, qnum = self.backfill_shortfalls(items, targets, qnum)
        items.sort(key=lambda item: item["question_num"])
        return items

    def allocate_counts(self, total_count: int) -> Dict[str, int]:
        ratio_total = sum(SCENARIO_TARGETS.values())
        result: Dict[str, int] = {}
        remaining = total_count
        scenarios = list(SCENARIO_TARGETS)
        for index, scenario in enumerate(scenarios):
            if index == len(scenarios) - 1:
                result[scenario] = remaining
            else:
                allocated = round(total_count * SCENARIO_TARGETS[scenario] / ratio_total)
                result[scenario] = allocated
                remaining -= allocated
        return result

    def backfill_shortfalls(
        self,
        items: List[Dict[str, Any]],
        targets: Dict[str, int],
        next_qnum: int,
    ) -> Tuple[List[Dict[str, Any]], int]:
        by_scenario = Counter(item["scenario"] for item in items)
        for scenario, target_count in targets.items():
            shortage = target_count - by_scenario.get(scenario, 0)
            if shortage <= 0:
                continue
            source_pool = [item for item in items if item["scenario"] == scenario]
            if not source_pool:
                continue
            for _ in range(shortage):
                base = copy.deepcopy(self.rng.choice(source_pool))
                source_id = base["id"]
                base["id"] = f"Q{next_qnum:05d}"
                base["question_num"] = next_qnum
                base["question"] = self.force_unique_question(base["question"], next_qnum)
                metadata = dict(base.get("metadata", {}))
                metadata["variant_of"] = metadata.get("variant_of") or source_id
                base["metadata"] = metadata
                items.append(base)
                self.answer_counts_by_scenario[scenario][base["_answer_key"]] += 1
                next_qnum += 1
        return items, next_qnum

    def make_structured_answer(
        self,
        recommended_primary: str,
        recommended_alternative: str,
        decision_rationale: str,
    ) -> str:
        return recommended_primary

    def choose_scored_option(
        self,
        scenario: str,
        scored_options: Sequence[Tuple[float, Any]],
        answer_getter,
        *,
        top_k: int = 3,
        score_gap_ratio: float = 0.2,
    ) -> Optional[Any]:
        if not scored_options:
            return None
        ordered = sorted(scored_options, key=lambda item: item[0], reverse=True)
        best_score = ordered[0][0]
        if best_score < 0:
            return None
        threshold = best_score * (1.0 - score_gap_ratio)
        feasible = [item for item in ordered[: max(1, top_k)] if item[0] >= threshold]
        if not feasible:
            feasible = ordered[:1]

        weighted: List[Tuple[float, Any]] = []
        for score, option in feasible:
            answer = answer_getter(option)
            used = self.answer_counts_by_scenario[scenario][answer]
            weight = max(score, 0.01) / (1.0 + used)
            weighted.append((weight, option))

        total = sum(weight for weight, _ in weighted)
        if total <= 0:
            return weighted[0][1]

        pivot = self.rng.random() * total
        acc = 0.0
        for weight, option in weighted:
            acc += weight
            if acc >= pivot:
                return option
        return weighted[-1][1]

    def generate_air_defense(self, qnum: int) -> Optional[Dict[str, Any]]:
        attackers = [
            platform
            for platform in self.world.platforms.values()
            if any(is_surface_strike_weapon(eq) and not is_true_ballistic_threat(eq) for eq in self.world.get_loadout_equipment(platform.platform_id))
        ]
        defenders = [
            platform
            for platform in self.world.platforms.values()
            if any(is_air_defense(eq) for eq in self.world.get_loadout_equipment(platform.platform_id))
        ]
        if not attackers or not defenders:
            return None
        pair_candidates: List[Tuple[float, Tuple[Platform, Platform, float]]] = []
        for attacker in attackers:
            for defender in defenders:
                if defender.faction == attacker.faction:
                    continue
                distance = self.world.get_distance_between_platforms(attacker.platform_id, defender.platform_id)
                if distance is None:
                    continue
                if distance <= 5:
                    pair_score = 2.5
                elif distance <= 25:
                    pair_score = 2.2
                elif distance <= 200:
                    pair_score = 2.0
                else:
                    pair_score = 1.0
                pair_candidates.append((pair_score, (attacker, defender, distance)))
        chosen_pair = self.choose_scored_option(
            "AirDefense",
            pair_candidates,
            lambda item: f"{item[0].platform_id}->{item[1].platform_id}",
            top_k=12,
            score_gap_ratio=0.8,
        )
        if chosen_pair is None:
            return None
        attacker, defender, distance = chosen_pair
        threat_options = [
            eq
            for eq in self.world.get_loadout_equipment(attacker.platform_id)
            if is_surface_strike_weapon(eq) and not is_true_ballistic_threat(eq)
        ]
        if not threat_options:
            return None
        threat_options_sorted = sorted(
            threat_options,
            key=lambda eq: (
                2.0 if (distance <= 5 and ("掠海" in weapon_penetration(eq) or eq.max_range_km <= 50)) else 0.0,
                weapon_speed(eq),
                -abs(eq.max_range_km - max(distance, 1.0)),
            ),
            reverse=True,
        )
        threat = self.choose_scored_option(
            "AirDefense",
            [
                (
                    (2.0 if (distance <= 5 and ("掠海" in weapon_penetration(eq) or eq.max_range_km <= 50)) else 0.8)
                    + min(weapon_speed(eq), 4.0) / 2.5
                    + (1.2 if weapon_rcs(eq) <= 0.2 else 0.0),
                    eq,
                )
                for eq in threat_options_sorted
            ],
            lambda eq: eq.name,
            top_k=4,
            score_gap_ratio=0.35,
        )
        if threat is None:
            return None
        engagement_distance = self.choose_air_defense_engagement_distance(threat, distance)
        dual_salvo = weapon_rcs(threat) <= 0.2 and weapon_speed(threat) >= 1.0
        air_defense_candidates = [
            eq
            for eq in self.world.get_loadout_equipment(defender.platform_id)
            if is_air_defense(eq)
        ]
        defender_weapon = self.choose_scored_option(
            "AirDefense",
            [
                (score_air_defense_weapon(self.world, defender.platform_id, eq, threat, engagement_distance), eq)
                for eq in air_defense_candidates
            ],
            lambda eq: eq.name,
            top_k=4,
            score_gap_ratio=0.3,
        )
        if defender_weapon is None:
            return None
        env_rels = self.world.get_platform_env(attacker.platform_id, defender.platform_id)
        attacker_loc = self.world.get_location_of_platform(attacker.platform_id)
        defender_loc = self.world.get_location_of_platform(defender.platform_id)
        if attacker_loc is None or defender_loc is None:
            return None
        high_speed_sea_skimming = weapon_speed(threat) >= 2.5 and "掠海" in weapon_penetration(threat) and engagement_distance > 5
        if engagement_distance <= 5:
            rule_hit = "命中 AirDefense Rule 2：目标已进入末端防御区，应优先使用近防炮或近程点防御武器。"
            difficulty_text = "极高"
        elif high_speed_sea_skimming:
            rule_hit = "命中 AirDefense Rule 1：高速掠海目标应优先由中远程防空导弹实施外层拦截。"
            difficulty_text = "高" if dual_salvo else "中高"
        else:
            rule_hit = "部分命中 AirDefense Rule 1：当前目标未完全满足高速掠海条件，但仍应优先由中远程防空武器拦截。"
            difficulty_text = "中"
        if dual_salvo:
            difficulty_text = "极高"
        question_base = self.rng.choice(self.templates["AirDefense"]).format(
            attacker_area=attacker_loc.name,
            attacker_platform=attacker.name,
            defender_area=defender_loc.name,
            defender_platform=defender.name,
        )
        ask_sentence = "请根据防空规则判断优先调用的防空武器。"
        question = self.finalize_air_defense_question(
            f"{question_base} 当前稳定火控解算时，来袭目标距防御目标约 {engagement_distance:.1f} km。{ask_sentence}",
            qnum,
            engagement_distance,
        )
        reasoning = [
            "Step 1: 制定计划。先查询图谱中的敌我部署位置、路径环境与直线距离，再从关系库核验敌方主力来袭武器与我方防空武器配置。",
            f"Step 2: 查询图谱数据库。发现敌方“{attacker.name}”部署于“{attacker_loc.name}”，我方“{defender.name}”部署于“{defender_loc.name}”，双方直线距离约为 {distance:.1f} km。",
            f"Step 3: 查询关系数据库。敌方主要来袭武器可判定为“{threat.name}”，其速度约 {weapon_speed(threat):.2f} 马赫、RCS 约 {weapon_rcs(threat):.2f}、突防特征为“{weapon_penetration(threat) or '未标注'}”，属于非弹道空袭/反舰突防威胁；当目标进入我方稳定火控解算窗口时，末端发现距离约为 {engagement_distance:.1f} km。",
            f"Step 4: 规则匹配。{rule_hit}",
            f"Step 5: 最终决策。优先调用“{defender_weapon.name}”实施拦截，拦截难度评估为{difficulty_text}" + ("，建议双发齐射。" if dual_salvo else "。"),
        ]
        primary = defender_weapon.name + ("（建议双发齐射）" if dual_salvo else "")
        alternative = "改用近防炮/近程点防御武器" if engagement_distance <= 5 else "改由同平台其他中远程防空武器补射"
        rationale = f"{rule_hit} 来袭武器为“{threat.name}”，其进入稳定火控解算窗口时距离约 {engagement_distance:.1f} km，因此优先选用“{primary}”。"
        return self.wrap_item(
            qnum=qnum,
            scenario="AirDefense",
            task_type="interception_decision",
            question=question,
            answer=self.make_structured_answer(primary, alternative, rationale),
            answer_key=defender_weapon.name,
            reasoning_steps=reasoning,
            graph_facts=[
                f"{attacker.name} 部署于 {attacker_loc.name}",
                f"{defender.name} 部署于 {defender_loc.name}",
                f"双方直线距离约为 {distance:.1f} km",
                f"末端发现距离约为 {engagement_distance:.1f} km",
                *self.describe_env_rels(env_rels),
            ],
            table_facts=[
                f"{attacker.name} 挂载 {threat.name}",
                f"{threat.name}：speed_mach={weapon_speed(threat):.2f}, rcs={weapon_rcs(threat):.2f}, guidance={weapon_guidance(threat) or '未标注'}",
                f"{defender.name} 具备 {defender_weapon.name} 拦截能力",
            ],
            rule_hits=[
                rule_hit,
                "命中 AirDefense Rule 3：低RCS超音速目标建议双发齐射。" if dual_salvo else "未触发 AirDefense Rule 3。",
            ],
            metadata={
                "attacker_platform_id": attacker.platform_id,
                "defender_platform_id": defender.platform_id,
                "attacker_weapon_id": threat.equip_id,
                "defender_weapon_id": defender_weapon.equip_id,
            },
        )

    def generate_missile_defense(self, qnum: int) -> Optional[Dict[str, Any]]:
        attacker_candidates: List[Tuple[Platform, Equipment, str]] = []
        for platform in self.world.platforms.values():
            threats = [eq for eq in self.world.get_loadout_equipment(platform.platform_id) if is_true_ballistic_threat(eq)]
            for eq in threats:
                attacker_candidates.append((platform, eq, classify_ballistic_phase(eq)))
        defenders = [
            platform
            for platform in self.world.platforms.values()
            if any(is_missile_defense(eq) for eq in self.world.get_loadout_equipment(platform.platform_id))
        ]
        if not attacker_candidates or not defenders:
            return None
        valid_pairs: List[Tuple[Platform, Equipment, str, Platform]] = []
        for attacker, threat, phase in attacker_candidates:
            opposing_defenders = [p for p in defenders if p.faction != attacker.faction]
            if not opposing_defenders:
                continue
            scored = sorted(
                opposing_defenders,
                key=lambda p: missile_defense_platform_score(self.world, p.platform_id, phase),
                reverse=True,
            )
            best_defender = scored[0]
            match_score, _ = missile_defense_platform_score(self.world, best_defender.platform_id, phase)
            if match_score <= 0:
                continue
            valid_pairs.append((attacker, threat, phase, best_defender))
        if not valid_pairs:
            return None
        pair_options: List[Tuple[float, Tuple[Platform, Equipment, str, Platform]]] = []
        for attacker, threat, phase, defender in valid_pairs:
            phase_weight = {"exo": 2.4, "high_terminal": 2.2, "low_terminal": 2.0}[phase]
            pair_score = phase_weight + min(threat.max_range_km / 2000.0, 1.5) + min(weapon_speed(threat), 3.0) / 3.0
            pair_options.append((pair_score, (attacker, threat, phase, defender)))
        chosen_pair = self.choose_scored_option(
            "MissileDefense",
            pair_options,
            lambda item: f"{item[2]}::{item[3].platform_id}",
            top_k=8,
            score_gap_ratio=0.4,
        )
        if chosen_pair is None:
            return None
        attacker, threat, phase, defender = chosen_pair
        interceptor_candidates = [
            eq for eq in self.world.get_loadout_equipment(defender.platform_id) if is_missile_defense(eq)
        ]
        interceptor = self.choose_scored_option(
            "MissileDefense",
            [(score_missile_defense_weapon(eq, phase), eq) for eq in interceptor_candidates],
            lambda eq: eq.name,
            top_k=3,
            score_gap_ratio=0.35,
        )
        if interceptor is None:
            return None
        attacker_loc = self.world.get_location_of_platform(attacker.platform_id)
        defender_loc = self.world.get_location_of_platform(defender.platform_id)
        if attacker_loc is None or defender_loc is None:
            return None
        distance = self.world.get_distance_between_platforms(attacker.platform_id, defender.platform_id)
        if distance is None:
            return None
        env_rels = self.world.get_platform_env(attacker.platform_id, defender.platform_id)
        phase_text = {"exo": "外大气层", "high_terminal": "末段高空", "low_terminal": "末段低空"}[phase]
        difficulty_text = "极高" if "高超" in (threat.name + weapon_penetration(threat)) or "机动" in weapon_penetration(threat) else "高"
        phase_rule_text = {
            "exo": f"命中 MissileDefense Rule 2：外大气层威胁优先由 {interceptor.name} 承担。",
            "high_terminal": f"命中 MissileDefense Rule 2：末段高空威胁优先由 {interceptor.name} 承担。",
            "low_terminal": f"命中 MissileDefense Rule 2：末段低空威胁优先由 {interceptor.name} 承担。",
        }[phase]
        question = self.finalize_question(
            "MissileDefense",
            self.rng.choice(self.templates["MissileDefense"]).format(
                attacker_area=attacker_loc.name,
                attacker_platform=attacker.name,
                target_area=defender_loc.name,
            ),
            qnum,
        )
        reasoning = [
            "Step 1: 制定计划。先通过图谱确认弹道打击方向与敌我部署距离，再结合导弹特征判定其所属拦截阶段。",
            f"Step 2: 查询图谱数据库。敌方“{attacker.name}”位于“{attacker_loc.name}”，我方关键防御节点“{defender.name}”位于“{defender_loc.name}”，两者距离约为 {distance:.1f} km。",
            f"Step 3: 查询关系数据库。敌方可发射的弹道威胁中，“{threat.name}”射程约 {threat.max_range_km:.1f} km，轨迹/突防特征为“{weapon_trajectory(threat) or weapon_penetration(threat) or '未标注'}”，可归入{phase_text}拦截阶段。",
            f"Step 4: 规则匹配。根据反导作战规则，{phase_text}威胁应优先由“{interceptor.name}”承担拦截。",
            f"Step 5: 最终决策。首选反导武器为“{interceptor.name}”，整体拦截难度评估为{difficulty_text}。",
        ]
        return self.wrap_item(
            qnum=qnum,
            scenario="MissileDefense",
            task_type="anti_ballistic_decision",
            question=question,
            answer=self.make_structured_answer(
                interceptor.name,
                "由同层级其他反导节点接力拦截" if phase != "low_terminal" else "转入末段末层拦截体系补防",
                f"来袭威胁“{threat.name}”被判定为{phase_text}阶段，按反导规则应优先由“{interceptor.name}”承担。",
            ),
            answer_key=interceptor.name,
            reasoning_steps=reasoning,
            graph_facts=[
                f"{attacker.name} 部署于 {attacker_loc.name}",
                f"{defender.name} 部署于 {defender_loc.name}",
                f"双方直线距离约为 {distance:.1f} km",
            ],
            table_facts=[
                f"{attacker.name} 挂载 {threat.name}",
                f"{threat.name}：range_km={threat.max_range_km:.1f}, trajectory={weapon_trajectory(threat) or '未标注'}, penetration={weapon_penetration(threat) or '未标注'}",
                f"{defender.name} 具备 {interceptor.name} 反导能力",
            ],
            rule_hits=[
                "命中 MissileDefense Rule 1：弹道导弹目标优先调用反导武器。",
                phase_rule_text,
                "命中 MissileDefense Rule 3：若为高超滑翔或机动再入目标，应提高难度评估。"
                if ("高超" in threat.name or "机动" in weapon_penetration(threat))
                else "未触发 MissileDefense Rule 3。",
            ],
            metadata={
                "attacker_platform_id": attacker.platform_id,
                "defender_platform_id": defender.platform_id,
                "attacker_weapon_id": threat.equip_id,
                "defender_weapon_id": interceptor.equip_id,
                "ballistic_phase": phase,
            },
        )

    def generate_anti_ship_strike(self, qnum: int) -> Optional[Dict[str, Any]]:
        attackers = [
            platform
            for platform in self.world.platforms.values()
            if any(is_anti_ship(eq) or is_ballistic(eq) or is_land_attack(eq) for eq in self.world.get_loadout_equipment(platform.platform_id))
        ]
        defender_candidates = [platform for platform in self.world.platforms.values() if is_large_surface(platform)]
        if not attackers or not defender_candidates:
            return None
        attacker = self.rng.choice(attackers)
        defenders = [p for p in defender_candidates if p.faction != attacker.faction]
        if not defenders:
            return None
        defender = self.rng.choice(defenders)
        distance = self.world.get_distance_between_platforms(attacker.platform_id, defender.platform_id)
        if distance is None:
            return None
        strike_candidates = [
            eq
            for eq in self.world.get_loadout_equipment(attacker.platform_id)
            if is_missile(eq) and is_valid_anti_ship_strike_weapon(eq) and eq.max_range_km >= distance
        ]
        weapon = self.choose_scored_option(
            "AntiShipStrike",
            [
                (score_strike_weapon(self.world, attacker.platform_id, defender.platform_id, eq, distance), eq)
                for eq in strike_candidates
            ],
            lambda eq: eq.name,
            top_k=4,
            score_gap_ratio=0.35,
        )
        if weapon is None:
            return None
        attacker_loc = self.world.get_location_of_platform(attacker.platform_id)
        defender_loc = self.world.get_location_of_platform(defender.platform_id)
        if attacker_loc is None or defender_loc is None:
            return None
        env_rels = self.world.get_platform_env(attacker.platform_id, defender.platform_id)
        strong_ad = has_strong_air_defense(self.world, defender.platform_id)
        rule_hits = ["命中 AntiShipStrike Rule 1：大型水面舰艇优先使用反舰导弹。"]
        if strong_ad:
            rule_hits.append("命中 AntiShipStrike Rule 2：敌方具强区域防空能力，应优先选择低RCS或掠海突防武器。")
        else:
            rule_hits.append("未触发 AntiShipStrike Rule 2。")
        if weapon.max_range_km < distance:
            rule_hits.append("命中 AntiShipStrike Rule 3：攻击距离超出常规反舰导弹射程，需要改用远程弹道或巡航平台。")
        else:
            rule_hits.append("未触发 AntiShipStrike Rule 3。")
        reasoning = [
            "Step 1: 制定计划。先确认敌我部署位置与距离，再在关系库中筛选攻击方可用的反舰/远程打击武器，最后结合敌方防空能力匹配规则。",
            f"Step 2: 查询图谱数据库。发现我方“{attacker.name}”部署于“{attacker_loc.name}”，敌方“{defender.name}”位于“{defender_loc.name}”，双方距离约为 {distance:.1f} km。",
            f"Step 3: 查询关系数据库。我方“{attacker.name}”可用打击武器中，“{weapon.name}”最匹配当前任务，其射程约 {weapon.max_range_km:.1f} km，RCS 约 {weapon_rcs(weapon):.2f}，突防特征为“{weapon_penetration(weapon) or '未标注'}”。",
            f"Step 4: 规则匹配。敌方目标属于大型水面舰艇，且其区域防空能力判定为{'强' if strong_ad else '一般'}，因此优先方案为“{weapon.name}”。",
            f"Step 5: 最终决策。建议以“{weapon.name}”作为首选反舰打击武器。",
        ]
        question = self.finalize_question(
            "AntiShipStrike",
            self.rng.choice(self.templates["AntiShipStrike"]).format(
                attacker_area=attacker_loc.name,
                attacker_platform=attacker.name,
                defender_area=defender_loc.name,
                defender_platform=defender.name,
            ),
            qnum,
        )
        return self.wrap_item(
            qnum=qnum,
            scenario="AntiShipStrike",
            task_type="strike_weapon_selection",
            question=question,
            answer=self.make_structured_answer(
                weapon.name,
                "改用更远程的巡航/弹道打击平台" if distance > weapon.max_range_km * 0.85 else "保留次优反舰导弹作为补射方案",
                f"敌方“{defender.name}”属于大型水面舰艇，距离约 {distance:.1f} km，且区域防空能力为{'强' if strong_ad else '一般'}，因此“{weapon.name}”最合适。",
            ),
            answer_key=weapon.name,
            reasoning_steps=reasoning,
            graph_facts=[
                f"{attacker.name} 部署于 {attacker_loc.name}",
                f"{defender.name} 部署于 {defender_loc.name}",
                f"双方直线距离约为 {distance:.1f} km",
                *self.describe_env_rels(env_rels),
            ],
            table_facts=[
                f"{attacker.name} 可挂载 {weapon.name}",
                f"{weapon.name}：range_km={weapon.max_range_km:.1f}, rcs={weapon_rcs(weapon):.2f}, penetration={weapon_penetration(weapon) or '未标注'}",
                f"{defender.name} 强区域防空能力判定为 {strong_ad}",
            ],
            rule_hits=rule_hits,
            metadata={
                "attacker_platform_id": attacker.platform_id,
                "defender_platform_id": defender.platform_id,
                "selected_weapon_id": weapon.equip_id,
            },
        )

    def generate_electronic_warfare(self, qnum: int) -> Optional[Dict[str, Any]]:
        threat_pairs = [
            rel
            for rel in self.world.env_relations
            if rel.relation_type == "THREAT_ZONE"
            and self.world.platforms_by_location.get(rel.from_location_id)
        ]
        if not threat_pairs:
            return None
        env_rel = self.rng.choice(threat_pairs)
        attacker = self.rng.choice(self.world.platforms_by_location[env_rel.from_location_id])
        attacker_loc = self.world.locations[env_rel.from_location_id]
        target_loc = self.world.locations[env_rel.to_location_id]
        target_platform = pick_first(self.world.platforms_by_location.get(target_loc.id, []))
        attacker_weapons = [eq for eq in self.world.get_loadout_equipment(attacker.platform_id) if is_missile(eq)]
        if not attacker_weapons:
            return None
        chosen_weapon = max(attacker_weapons, key=lambda eq: (1 if "主动雷达" in weapon_guidance(eq) else 0, eq.max_range_km))
        ew_support = pick_first(
            sorted(
                [
                    platform
                    for platform in self.world.platforms_by_faction[attacker.faction]
                    if is_ew_platform(platform)
                ],
                key=lambda platform: platform.name,
            )
        )
        passive_candidates = [
            eq
            for eq in self.world.get_loadout_equipment(attacker.platform_id)
            if is_missile(eq)
            and (is_surface_strike_weapon(eq) or is_valid_anti_ship_strike_weapon(eq))
            and any(token in weapon_guidance(eq) for token in ["被动", "红外", "惯导"])
        ]
        passive_alternative = pick_first(
            sorted(passive_candidates, key=lambda eq: (eq.max_range_km, weapon_speed(eq)), reverse=True)
        )
        distance = self.world.get_distance_between_location_and_platform(target_loc.id, attacker.platform_id)
        if distance is None:
            return None
        prefer_ew = "主动雷达" in weapon_guidance(chosen_weapon)
        ew_options: List[Tuple[float, Tuple[str, str]]] = []
        if ew_support is not None:
            support_platform_score = 3.0 if prefer_ew else 2.5
            support_payload_score = 2.8 if prefer_ew else 2.4
            ew_options.append((support_platform_score, (ew_support.name, f"应先使用“{ew_support.name}”实施电子压制，再组织后续攻击。")))
            for eq in self.world.get_loadout_equipment(ew_support.platform_id):
                if is_ew_equipment(eq):
                    ew_options.append((support_payload_score, (eq.name, f"可优先调用“{eq.name}”实施电子压制与电磁遮断。")))
        for eq in self.world.get_loadout_equipment(attacker.platform_id):
            if is_ew_equipment(eq):
                ew_options.append((2.6, (eq.name, f"“{attacker.name}”可直接使用“{eq.name}”进行伴随干扰。")))
        answer_pair = self.choose_scored_option(
            "ElectronicWarfare",
            ew_options,
            lambda item: item[0],
            top_k=3,
            score_gap_ratio=0.45,
        )
        if answer_pair is None:
            return None
        answer, action_text = answer_pair
        defender_label = target_platform.name if target_platform else "敌方前沿节点"
        question = self.finalize_question(
            "ElectronicWarfare",
            self.rng.choice(self.templates["ElectronicWarfare"]).format(
                attacker_area=attacker_loc.name,
                attacker_platform=attacker.name,
                defender_area=target_loc.name,
                defender_platform=defender_label,
            ),
            qnum,
        )
        reasoning = [
            "Step 1: 制定计划。先查图确认路径上是否存在THREAT_ZONE，再查询攻击方武器的制导方式，最后匹配电子战规则。",
            f"Step 2: 查询图谱数据库。发现从“{attacker_loc.name}”到“{target_loc.name}”方向存在 THREAT_ZONE，距离约 {distance:.1f} km。",
            f"Step 3: 查询关系数据库。攻击方候选武器“{chosen_weapon.name}”的制导方式为“{weapon_guidance(chosen_weapon) or '未标注'}”。",
            f"Step 4: 规则匹配。由于路径穿越强电磁压制区，{'主动雷达制导受影响明显' if prefer_ew else '当前武器受影响相对可控'}。",
            f"Step 5: 最终决策。{action_text}",
        ]
        return self.wrap_item(
            qnum=qnum,
            scenario="ElectronicWarfare",
            task_type="ew_impact_assessment",
            question=question,
            answer=self.make_structured_answer(
                answer,
                passive_alternative.name if passive_alternative is not None else "延后攻击窗口并调整路径规避压制区",
                f"路径穿越 THREAT_ZONE，攻击主武器“{chosen_weapon.name}”的制导方式为“{weapon_guidance(chosen_weapon) or '未标注'}”，因此当前更适合选择“{answer}”。",
            ),
            answer_key=answer,
            reasoning_steps=reasoning,
            graph_facts=[
                f"{attacker.name} 位于 {attacker_loc.name}",
                f"目标方向为 {target_loc.name}",
                f"路径存在 THREAT_ZONE，原因：{env_rel.props.get('reason', '未标注')}",
            ],
            table_facts=[
                f"{attacker.name} 可用武器 {chosen_weapon.name}",
                f"{chosen_weapon.name} guidance={weapon_guidance(chosen_weapon) or '未标注'}",
                f"同阵营电子战平台：{ew_support.name}" if ew_support else "同阵营未发现专用电子战平台",
            ],
            rule_hits=[
                "命中 ElectronicWarfare Rule 1：路径存在 THREAT_ZONE，主动雷达制导与探测能力受压制。",
                "命中 ElectronicWarfare Rule 2：被动/红外/惯导武器受影响相对较小。"
                if passive_alternative
                else "未触发 ElectronicWarfare Rule 2。",
                "命中 ElectronicWarfare Rule 3：应优先使用电子战平台实施压制后再攻击。"
                if ew_support
                else "未触发 ElectronicWarfare Rule 3。",
            ],
            metadata={
                "attacker_platform_id": attacker.platform_id,
                "defender_platform_id": target_platform.platform_id if target_platform else None,
                "target_location_id": target_loc.id,
                "selected_weapon_id": chosen_weapon.equip_id,
                "ew_support_platform_id": ew_support.platform_id if ew_support else None,
            },
        )

    def generate_asw(self, qnum: int) -> Optional[Dict[str, Any]]:
        submarines = [platform for platform in self.world.platforms.values() if is_submarine_platform(platform)]
        if not submarines:
            return None
        defender = self.rng.choice(submarines)
        attackers = [
            platform
            for platform in self.world.platforms.values()
            if platform.faction != defender.faction
            and any(is_asw_weapon(eq) for eq in self.world.get_loadout_equipment(platform.platform_id))
        ]
        if not attackers:
            return None
        attacker = self.rng.choice(attackers)
        attacker_loc = self.world.get_location_of_platform(attacker.platform_id)
        defender_loc = self.world.get_location_of_platform(defender.platform_id)
        if attacker_loc is None or defender_loc is None:
            return None
        env_rels = [rel for rel in self.world.get_platform_env(attacker.platform_id, defender.platform_id) if rel.relation_type == "SHALLOW_WATER"]
        asw_candidates = [eq for eq in self.world.get_loadout_equipment(attacker.platform_id) if is_asw_weapon(eq)]
        chosen_weapon = self.choose_scored_option(
            "ASW",
            [
                (
                    (3.0 if env_rels and ("航空" in eq.category or "火箭助飞" in eq.name + eq.category) else 1.8)
                    + min(eq.max_range_km / 50.0, 1.5),
                    eq,
                )
                for eq in asw_candidates
            ],
            lambda eq: eq.name,
            top_k=4,
            score_gap_ratio=0.4,
        )
        if chosen_weapon is None:
            return None
        distance = self.world.get_distance_between_platforms(attacker.platform_id, defender.platform_id)
        if distance is None:
            return None
        env_text = "浅水环境" if env_rels else "深海/常规海域环境"
        question = self.finalize_question(
            "ASW",
            self.rng.choice(self.templates["ASW"]).format(
                attacker_platform=attacker.name,
                defender_platform=defender.name,
                defender_area=defender_loc.name,
            ),
            qnum,
        )
        reasoning = [
            "Step 1: 制定计划。先查询目标潜艇所在海域的环境约束，再确认我方反潜平台及武器配置。",
            f"Step 2: 查询图谱数据库。敌方潜艇“{defender.name}”位于“{defender_loc.name}”，与我方“{attacker.name}”之间的方向环境判定为“{env_text}”。",
            f"Step 3: 查询关系数据库。我方“{attacker.name}”可用反潜武器包括“{chosen_weapon.name}”，其射程约 {chosen_weapon.max_range_km:.1f} km。",
            f"Step 4: 规则匹配。{'浅水区提高潜艇暴露风险，应优先使用航空反潜鱼雷或火箭助飞鱼雷。' if env_rels else '深海更利于潜艇规避，需要保持持续搜潜与机动追踪。'}",
            f"Step 5: 最终决策。首选反潜手段为“{chosen_weapon.name}”。",
        ]
        return self.wrap_item(
            qnum=qnum,
            scenario="ASW",
            task_type="anti_submarine_decision",
            question=question,
            answer=self.make_structured_answer(
                chosen_weapon.name,
                "先持续搜潜再组织第二波攻击" if not env_rels else "改用同类航空反潜武器进行补攻",
                f"目标位于“{defender_loc.name}”，环境判定为“{env_text}”，当前由“{chosen_weapon.name}”承担首轮反潜打击更合适。",
            ),
            answer_key=chosen_weapon.name,
            reasoning_steps=reasoning,
            graph_facts=[
                f"{defender.name} 位于 {defender_loc.name}",
                f"{attacker.name} 位于 {attacker_loc.name}",
                *(self.describe_env_rels(env_rels) if env_rels else [f"{defender_loc.name} 未检出专门 SHALLOW_WATER 关系"]),
            ],
            table_facts=[
                f"{attacker.name} 配备 {chosen_weapon.name}",
                f"{chosen_weapon.name} category={chosen_weapon.category}, range_km={chosen_weapon.max_range_km:.1f}",
            ],
            rule_hits=[
                "命中 ASW Rule 1：浅水区不利于核潜艇隐蔽机动。" if env_rels else "未触发 ASW Rule 1。",
                "命中 ASW Rule 2：目标位于浅水区附近，优先调用航空反潜鱼雷或火箭助飞鱼雷。" if env_rels else "未触发 ASW Rule 2。",
                "命中 ASW Rule 3：深海环境更利于攻击核潜艇伏击与规避。" if not env_rels else "未触发 ASW Rule 3。",
            ],
            metadata={
                "attacker_platform_id": attacker.platform_id,
                "defender_platform_id": defender.platform_id,
                "selected_weapon_id": chosen_weapon.equip_id,
            },
        )

    def generate_recon_warning(self, qnum: int) -> Optional[Dict[str, Any]]:
        pairs: List[Tuple[Platform, Platform]] = []
        for ours in self.world.platforms.values():
            for target in self.world.platforms.values():
                if ours.faction == target.faction:
                    continue
                env = self.world.get_platform_env(ours.platform_id, target.platform_id)
                if any(rel.relation_type == "LOS_BLOCKED" for rel in env):
                    pairs.append((ours, target))
        if not pairs:
            return None
        attacker, defender = self.rng.choice(pairs)
        attacker_loc = self.world.get_location_of_platform(attacker.platform_id)
        defender_loc = self.world.get_location_of_platform(defender.platform_id)
        if attacker_loc is None or defender_loc is None:
            return None
        env_rels = [rel for rel in self.world.get_platform_env(attacker.platform_id, defender.platform_id) if rel.relation_type == "LOS_BLOCKED"]
        distance = self.world.get_distance_between_platforms(attacker.platform_id, defender.platform_id)
        if distance is None:
            return None
        awacs_platforms = [
            platform
            for platform in self.world.platforms_by_faction[attacker.faction]
            if is_awacs_platform(platform)
        ]
        awacs = pick_first(awacs_platforms)
        radar_options = sorted(
            [eq for eq in self.world.get_loadout_equipment(attacker.platform_id) if is_radar(eq)],
            key=lambda eq: eq.max_range_km,
            reverse=True,
        )
        radar_eq = pick_first(radar_options)
        faction_radar_options: List[Tuple[float, str]] = []
        seen_radar_names = set()
        for platform in self.world.platforms_by_faction[attacker.faction]:
            for eq in self.world.get_loadout_equipment(platform.platform_id):
                if not is_radar(eq) or eq.name in seen_radar_names:
                    continue
                seen_radar_names.add(eq.name)
                bonus = 0.6 if "预警" in platform.name + platform.platform_type else 0.0
                bonus += 0.4 if platform.domain == "陆基" else 0.0
                faction_radar_options.append((1.8 + min(eq.max_range_km / 300.0, 0.8) + bonus, eq.name))
        recon_candidates: List[Tuple[float, str]] = []
        for platform in awacs_platforms:
            recon_candidates.append((3.0 + min(platform.max_speed_kmh / 1000.0, 0.5), platform.name))
        for eq in radar_options[:2]:
            recon_candidates.append((2.2 + min(eq.max_range_km / 300.0, 0.6), eq.name))
        recon_candidates.extend(faction_radar_options)
        if not recon_candidates:
            recon_candidates.append((1.0, "空基预警平台"))
        answer = self.choose_scored_option(
            "ReconWarning",
            recon_candidates,
            lambda name: name,
            top_k=3,
            score_gap_ratio=0.4,
        ) or "空基预警平台"
        question = self.finalize_question(
            "ReconWarning",
            self.rng.choice(self.templates["ReconWarning"]).format(
                attacker_area=attacker_loc.name,
                attacker_platform=attacker.name,
                defender_area=defender_loc.name,
                defender_platform=defender.name,
            ),
            qnum,
        )
        reasoning = [
            "Step 1: 制定计划。先根据图谱判断侦察链路是否存在 LOS_BLOCKED，再从装备库确认我方可用预警/雷达资源。",
            f"Step 2: 查询图谱数据库。发现从“{attacker_loc.name}”指向“{defender_loc.name}”存在 LOS_BLOCKED，双方距离约 {distance:.1f} km。",
            f"Step 3: 查询关系数据库。我方可用的远程探测资源为“{answer}”" + (f"，此外“{attacker.name}”自身还搭载“{radar_eq.name}”。" if radar_eq else "。"),
            "Step 4: 规则匹配。地形遮蔽会削弱直视探测链路，因此应优先依赖空基预警平台或高性能远程雷达补盲。",
            f"Step 5: 最终决策。最合适的远程探测手段是“{answer}”。",
        ]
        return self.wrap_item(
            qnum=qnum,
            scenario="ReconWarning",
            task_type="detection_chain_assessment",
            question=question,
            answer=self.make_structured_answer(
                answer,
                radar_eq.name if radar_eq is not None and radar_eq.name != answer else "使用其他远程雷达资源补盲",
                f"从“{attacker_loc.name}”到“{defender_loc.name}”存在 LOS_BLOCKED，因此优先以“{answer}”补足远程探测链路。",
            ),
            answer_key=answer,
            reasoning_steps=reasoning,
            graph_facts=[
                f"{attacker.name} 位于 {attacker_loc.name}",
                f"{defender.name} 位于 {defender_loc.name}",
                f"两点之间存在 LOS_BLOCKED，原因：{env_rels[0].props.get('reason', '未标注')}",
            ],
            table_facts=[
                f"空基预警平台：{awacs.name}" if awacs else "同阵营未部署专门预警机",
                f"{attacker.name} 雷达资源：{radar_eq.name}" if radar_eq else f"{attacker.name} 未检出专门雷达装备",
            ],
            rule_hits=[
                "命中 ReconWarning Rule 1：存在 LOS_BLOCKED，应优先依赖空基预警平台或高性能远程雷达。",
                "命中 ReconWarning Rule 3：预警平台优先承担远程发现任务，火控雷达优先承担交战支援任务。",
            ],
            metadata={
                "our_platform_id": attacker.platform_id,
                "enemy_platform_id": defender.platform_id,
                "recommended_asset": answer,
            },
        )

    def generate_threat_assessment(self, qnum: int) -> Optional[Dict[str, Any]]:
        target = self.rng.choice(list(self.world.platforms.values()))
        enemy_candidates = [platform for platform in self.world.platforms.values() if platform.faction != target.faction]
        if len(enemy_candidates) < 3:
            return None
        sampled = self.rng.sample(enemy_candidates, 3)
        target_loc = self.world.get_location_of_platform(target.platform_id)
        if target_loc is None:
            return None
        scored: List[Tuple[float, Platform, Equipment, float, List[EnvRelation]]] = []
        for platform in sampled:
            distance = self.world.get_distance_between_platforms(platform.platform_id, target.platform_id)
            if distance is None:
                continue
            weapons = [eq for eq in self.world.get_loadout_equipment(platform.platform_id) if is_missile(eq)]
            if not weapons:
                continue
            best_weapon = max(weapons, key=lambda eq: (eq.max_range_km, weapon_speed(eq), -weapon_rcs(eq)))
            env_rels = self.world.get_platform_env(platform.platform_id, target.platform_id)
            score = best_weapon.max_range_km / max(distance, 1.0)
            score += 1.5 if weapon_rcs(best_weapon) <= 0.2 else 0.0
            score += 1.0 if "掠海" in weapon_penetration(best_weapon) else 0.0
            score += 1.0 if weapon_speed(best_weapon) >= 2.5 else 0.0
            score += 0.5 if not env_rels else 0.0
            scored.append((score, platform, best_weapon, distance, env_rels))
        if len(scored) < 3:
            return None
        scored.sort(key=lambda item: item[0], reverse=True)
        top_score, top_platform, top_weapon, top_distance, top_env = scored[0]
        locs = [self.world.get_location_of_platform(item[1].platform_id) for item in scored[:3]]
        if any(loc is None for loc in locs):
            return None
        question = self.finalize_question(
            "ThreatAssessment",
            self.rng.choice(self.templates["ThreatAssessment"]).format(
                candidate_area_1=locs[0].name,
                candidate_area_2=locs[1].name,
                candidate_area_3=locs[2].name,
                target_area=target_loc.name,
            ),
            qnum,
        )
        reasoning = [
            "Step 1: 制定计划。先从图谱读取三个敌方平台的部署方向和到我方目标区域的距离，再从关系库比较其武器射程与突防能力。",
            f"Step 2: 查询图谱数据库。我方目标位于“{target_loc.name}”，三路候选威胁分别来自“{locs[0].name}”“{locs[1].name}”“{locs[2].name}”。",
            f"Step 3: 查询关系数据库。综合比较后，“{top_platform.name}”所搭载的“{top_weapon.name}”在射程、速度和突防特征上最具优势。",
            "Step 4: 规则匹配。射程更远、低RCS/掠海/高速特征更强，且路径环境约束较小的来袭目标威胁等级更高。",
            f"Step 5: 最终决策。对我方“{target_loc.name}”最具现实威胁的目标是“{top_platform.name}”，其代表性武器为“{top_weapon.name}”。",
        ]
        graph_facts = [f"我方目标平台 {target.name} 位于 {target_loc.name}"]
        table_facts: List[str] = []
        for score, platform, weapon, distance, env_rels in scored[:3]:
            platform_loc = self.world.get_location_of_platform(platform.platform_id)
            graph_facts.append(
                f"{platform.name} 位于 {platform_loc.name}，距目标约 {distance:.1f} km，环境约束数 {len(env_rels)}"
            )
            table_facts.append(
                f"{platform.name} 主力武器 {weapon.name}：range_km={weapon.max_range_km:.1f}, rcs={weapon_rcs(weapon):.2f}, penetration={weapon_penetration(weapon) or '未标注'}"
            )
        return self.wrap_item(
            qnum=qnum,
            scenario="ThreatAssessment",
            task_type="priority_target_identification",
            question=question,
            answer=self.make_structured_answer(
                f"{top_platform.name}（主力武器：{top_weapon.name}）",
                f"{scored[1][1].name}（主力武器：{scored[1][2].name}）",
                f"“{top_platform.name}”具备更优的射程、速度或突防特征，且通向“{target_loc.name}”的环境约束更小，因此威胁排序第一。",
            ),
            answer_key=f"{top_platform.name}（主力武器：{top_weapon.name}）",
            reasoning_steps=reasoning,
            graph_facts=graph_facts,
            table_facts=table_facts,
            rule_hits=[
                "命中 ThreatAssessment Rule 1：射程更远且可直接覆盖高价值目标的平台威胁更高。",
                "命中 ThreatAssessment Rule 2：低RCS、掠海或高速突防特征将上调威胁等级。",
                "命中 ThreatAssessment Rule 3：环境约束较小的一路来袭更具现实威胁。",
            ],
            metadata={
                "target_platform_id": target.platform_id,
                "top_threat_platform_id": top_platform.platform_id,
                "top_threat_weapon_id": top_weapon.equip_id,
                "candidate_platform_ids": [platform.platform_id for _, platform, _, _, _ in scored[:3]],
                "top_threat_score": round(top_score, 3),
            },
        )

    def wrap_item(
        self,
        qnum: int,
        scenario: str,
        task_type: str,
        question: str,
        answer: str,
        answer_key: str,
        reasoning_steps: List[str],
        graph_facts: List[str],
        table_facts: List[str],
        rule_hits: List[str],
        metadata: Dict[str, Any],
    ) -> Dict[str, Any]:
        item = {
            "id": f"Q{qnum:05d}",
            "scenario": scenario,
            "question_num": qnum,
            "target_gdb": "military-hybrid-2hop",
            "target_rdb": "mdqa_mysql_v1",
            "task_type": task_type,
            "Tactical_Rules": RULE_TEXT_BLOCKS[scenario],
            "question": question,
            "answer": answer,
            "_answer_key": answer_key,
            "reasoning_steps": reasoning_steps,
            "evidence": {
                "graph_facts": graph_facts,
                "table_facts": table_facts,
                "rule_hits": rule_hits,
            },
            "answer_type": self.answer_type_for(task_type),
            "metadata": metadata,
        }
        for key in ["Tactical_Rules", "question", "answer", "_answer_key", "reasoning_steps", "evidence"]:
            item[key] = sanitize_visible_value(item[key])
        return item

    def answer_type_for(self, task_type: str) -> str:
        mapping = {
            "interception_decision": "weapon_decision",
            "anti_ballistic_decision": "weapon_decision",
            "strike_weapon_selection": "weapon_decision",
            "ew_impact_assessment": "engagement_recommendation",
            "anti_submarine_decision": "weapon_decision",
            "detection_chain_assessment": "detection_method",
            "priority_target_identification": "target_identification",
        }
        return mapping[task_type]

    def describe_env_rels(self, env_rels: Sequence[EnvRelation]) -> List[str]:
        if not env_rels:
            return ["双方路径未命中特殊环境关系"]
        return [
            f"路径存在 {rel.relation_type}，原因：{rel.props.get('reason', '未标注')}"
            for rel in env_rels
        ]


def build_stats(items: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    by_scenario = Counter(item["scenario"] for item in items)
    unique_primary_by_scenario: Dict[str, int] = {}
    for scenario in by_scenario:
        primary_answers = {
            item["answer"]
            for item in items
            if item["scenario"] == scenario
        }
        unique_primary_by_scenario[scenario] = len(primary_answers)
    return {
        "total": len(items),
        "by_scenario": dict(by_scenario),
        "unique_primary_by_scenario": unique_primary_by_scenario,
    }


def build_rules_payload() -> Dict[str, Any]:
    return {
        "version": "v1",
        "rule_text_blocks": sanitize_visible_value(RULE_TEXT_BLOCKS),
        "rule_definitions_note": "当前生成器以内置启发式规则工作，question 样本中输出命中的规则说明；如需单独规则引擎，可在此文件基础上继续结构化扩展。",
    }


REMOVED_FIELDS = {
    "target_rdb",
    "task_type",
    "evidence",
    "answer_type",
    "metadata",
    "_answer_key",
}


def sanitize_item(item: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in item.items() if key not in REMOVED_FIELDS}


def split_items_by_scenario(items: Sequence[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for item in items:
        grouped[item["scenario"]].append(item)

    result: Dict[str, List[Dict[str, Any]]] = {}
    for scenario, scenario_items in grouped.items():
        ordered = sorted(scenario_items, key=lambda item: item["question_num"])
        sanitized_items: List[Dict[str, Any]] = []
        for index, item in enumerate(ordered, start=1):
            sanitized = sanitize_item(item)
            sanitized["question_num"] = index
            sanitized_items.append(sanitized)
        result[scenario] = sanitized_items
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate PlanRAG-style military MDQA dataset from local SQL/Cypher files.")
    parser.add_argument("--sql", default="mdqa_v6/output/mysql_data_v1.sql", help="Path to MySQL insert SQL file.")
    parser.add_argument("--cypher", default="mdqa_v6/output/1.cypher", help="Path to Neo4j cypher file.")
    parser.add_argument("--count", type=int, default=2000, help="Total number of QA items to generate.")
    parser.add_argument("--seed", type=int, default=42, help="Random seed.")
    parser.add_argument("--out-dir", default="mdqa_v6/output", help="Output directory for scenario-split dataset JSON files.")
    parser.add_argument("--stats-out", default="mdqa_v6/output/planrag_mdqa_stats.json", help="Output stats JSON path.")
    parser.add_argument("--rules-out", default="mdqa_v6/output/rules_v1.json", help="Output rules JSON path.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    rng = random.Random(args.seed)
    world = World(Path(args.sql), Path(args.cypher))
    generator = PlanRAGGenerator(world, rng)
    items = generator.build_dataset(args.count)
    split_items = split_items_by_scenario(items)

    out_dir = Path(args.out_dir)
    stats_path = Path(args.stats_out)
    rules_path = Path(args.rules_out)
    out_dir.mkdir(parents=True, exist_ok=True)

    for scenario, scenario_items in split_items.items():
        scenario_path = out_dir / f"{scenario}.json"
        scenario_path.write_text(json.dumps(scenario_items, ensure_ascii=False, indent=2), encoding="utf-8")
    stats_path.write_text(json.dumps(build_stats(items), ensure_ascii=False, indent=2), encoding="utf-8")
    rules_path.write_text(json.dumps(build_rules_payload(), ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Generated {len(items)} items into {len(split_items)} scenario files under {out_dir}")
    print(f"Stats -> {stats_path}")
    print(f"Rules -> {rules_path}")


if __name__ == "__main__":
    main()
