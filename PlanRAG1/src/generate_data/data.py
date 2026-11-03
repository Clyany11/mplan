import argparse
import json
import math
import random
import unittest
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
import pymysql
from neo4j import GraphDatabase
try:
    import pymysql
except ModuleNotFoundError:
    pymysql = None

try:
    from neo4j import GraphDatabase
except ModuleNotFoundError:
    GraphDatabase = None


# =========================
# 基础工具
# =========================

ATTACK_SCENARIO = "MissileStrike"
INTERCEPT_SCENARIO = "AirDefense"
ENV_SCENARIO = "EnvironmentAssessment"
TARGET_GDB = "military-hybrid-2hop"

ATTACK_METADATA = {
    "scenario": ATTACK_SCENARIO,
    "target_gdb": TARGET_GDB,
    "requires_graph": True,
    "requires_sql": True,
    "requires_rules": True,
}

INTERCEPT_METADATA = {
    "scenario": INTERCEPT_SCENARIO,
    "target_gdb": TARGET_GDB,
    "requires_graph": True,
    "requires_sql": True,
    "requires_rules": True,
}

ENV_METADATA = {
    "scenario": ENV_SCENARIO,
    "target_gdb": TARGET_GDB,
    "requires_graph": True,
    "requires_sql": True,
    "requires_rules": True,
}


def safe_json_loads(value: Any) -> Dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return {}
    return {}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)

    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def text_contains_any(value: str, keywords: List[str]) -> bool:
    return any(k in value for k in keywords)


def json_text(data: Dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


# =========================
# 数据结构
# =========================

@dataclass
class Equipment:
    equip_id: str
    name: str
    faction: str
    category: str
    max_range_km: float
    core_specs: Dict[str, Any]


@dataclass
class Platform:
    platform_id: str
    name: str
    faction: str
    domain: str
    platform_type: str
    max_speed_kmh: float


@dataclass
class Loadout:
    platform_id: str
    equip_id: str
    quantity: int


@dataclass
class Deployment:
    platform_id: str
    platform_name: str
    location_id: str
    location_name: str
    location_type: str
    latitude: float
    longitude: float


@dataclass
class EnvRelation:
    from_location_id: str
    to_location_id: str
    relation_type: str
    props: Dict[str, Any]


@dataclass
class CandidateWeapon:
    weapon: Equipment
    score: float
    reasons: List[str] = field(default_factory=list)


@dataclass
class AttackPairCandidate:
    attacker_id: str
    defender_id: str
    distance_km: float
    envs: List[str]
    attack_weapons: List[Equipment]
    compatible_weapons: List[Equipment]
    in_range_weapons: List[Equipment]


@dataclass
class InterceptPairCandidate:
    attacker_id: str
    defender_id: str
    distance_km: float
    envs: List[str]
    incoming_weapon: Equipment
    intercept_weapons: List[Equipment]
    scored_interceptors: List[Tuple[Equipment, float]]


# =========================
# 数据库访问
# =========================

class MysqlWorld:
    def __init__(self, cfg: Dict[str, Any]) -> None:
        if pymysql is None:
            raise RuntimeError("pymysql is required to load MySQL data.")
        self.conn = pymysql.connect(
            host=cfg["host"],
            port=cfg["port"],
            user=cfg["user"],
            password=cfg["password"],
            database=cfg["database"],
            charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor,
        )

    def load_equipment(self) -> Dict[str, Equipment]:
        sql = """
        SELECT equip_id, name, faction, category, max_range_km, core_specs
        FROM equipment_catalog
        """
        with self.conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()

        out: Dict[str, Equipment] = {}
        for r in rows:
            out[r["equip_id"]] = Equipment(
                equip_id=r["equip_id"],
                name=r["name"],
                faction=r["faction"],
                category=r["category"],
                max_range_km=float(r["max_range_km"]),
                core_specs=safe_json_loads(r["core_specs"]),
            )
        return out

    def load_platforms(self) -> Dict[str, Platform]:
        sql = """
        SELECT platform_id, name, faction, domain, platform_type, max_speed_kmh
        FROM military_platforms
        """
        with self.conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()

        out: Dict[str, Platform] = {}
        for r in rows:
            out[r["platform_id"]] = Platform(
                platform_id=r["platform_id"],
                name=r["name"],
                faction=r["faction"],
                domain=r["domain"],
                platform_type=r["platform_type"],
                max_speed_kmh=float(r["max_speed_kmh"]),
            )
        return out

    def load_loadouts(self) -> List[Loadout]:
        sql = """
        SELECT platform_id, equip_id, quantity
        FROM platform_loadout
        """
        with self.conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()

        return [
            Loadout(
                platform_id=r["platform_id"],
                equip_id=r["equip_id"],
                quantity=int(r["quantity"]),
            )
            for r in rows
        ]


class Neo4jWorld:
    def __init__(self, cfg: Dict[str, Any]) -> None:
        if GraphDatabase is None:
            raise RuntimeError("neo4j is required to load graph data.")
        self.driver = GraphDatabase.driver(
            cfg["uri"],
            auth=(cfg["user"], cfg["password"]),
        )

    def load_deployments(self) -> List[Deployment]:
        cypher = """
        MATCH (p:Platform)-[:DEPLOYED_AT]->(l:Location)
        RETURN
          p.id AS platform_id,
          p.name AS platform_name,
          l.id AS location_id,
          l.name AS location_name,
          l.type AS location_type,
          l.loc.latitude AS latitude,
          l.loc.longitude AS longitude
        """
        with self.driver.session() as session:
            rows = list(session.run(cypher))

        return [
            Deployment(
                platform_id=r["platform_id"],
                platform_name=r["platform_name"],
                location_id=r["location_id"],
                location_name=r["location_name"],
                location_type=r["location_type"],
                latitude=float(r["latitude"]),
                longitude=float(r["longitude"]),
            )
            for r in rows
        ]

    def load_env_relations(self) -> List[EnvRelation]:
        cypher = """
        MATCH (a:Location)-[r]->(b:Location)
        WHERE type(r) IN ['LOS_BLOCKED', 'THREAT_ZONE', 'SHALLOW_WATER']
        RETURN
          a.id AS from_location_id,
          b.id AS to_location_id,
          type(r) AS relation_type,
          properties(r) AS props
        """
        with self.driver.session() as session:
            rows = list(session.run(cypher))

        return [
            EnvRelation(
                from_location_id=r["from_location_id"],
                to_location_id=r["to_location_id"],
                relation_type=r["relation_type"],
                props=dict(r["props"]),
            )
            for r in rows
        ]


# =========================
# 世界状态
# =========================

class WorldState:
    def __init__(self, mysql_cfg: Dict[str, Any], neo4j_cfg: Dict[str, Any]) -> None:
        mysql = MysqlWorld(mysql_cfg)
        neo4j = Neo4jWorld(neo4j_cfg)

        self.equipment = mysql.load_equipment()
        self.platforms = mysql.load_platforms()
        self.loadouts = mysql.load_loadouts()
        self.deployments = neo4j.load_deployments()
        self.env_relations = neo4j.load_env_relations()

        self.platform_to_loadouts: Dict[str, List[Loadout]] = {}
        for item in self.loadouts:
            self.platform_to_loadouts.setdefault(item.platform_id, []).append(item)

        self.platform_to_deployment: Dict[str, Deployment] = {}
        for d in self.deployments:
            self.platform_to_deployment[d.platform_id] = d

        self.env_map: Dict[Tuple[str, str], List[EnvRelation]] = {}
        self.location_names: Dict[str, str] = {}
        for d in self.deployments:
            self.location_names[d.location_id] = d.location_name
        for r in self.env_relations:
            self.env_map.setdefault((r.from_location_id, r.to_location_id), []).append(r)

    def get_platform_weapons(self, platform_id: str) -> List[Equipment]:
        results: List[Equipment] = []
        for lo in self.platform_to_loadouts.get(platform_id, []):
            eq = self.equipment.get(lo.equip_id)
            if eq is not None:
                results.append(eq)
        return results

    def get_deployment(self, platform_id: str) -> Optional[Deployment]:
        return self.platform_to_deployment.get(platform_id)

    def get_distance_km(self, platform_a: str, platform_b: str) -> Optional[float]:
        da = self.get_deployment(platform_a)
        db = self.get_deployment(platform_b)
        if da is None or db is None:
            return None
        return haversine_km(da.latitude, da.longitude, db.latitude, db.longitude)

    def get_env_between_platforms(self, platform_a: str, platform_b: str) -> List[str]:
        da = self.get_deployment(platform_a)
        db = self.get_deployment(platform_b)
        if da is None or db is None:
            return []
        rels = self.env_map.get((da.location_id, db.location_id), [])
        revs = self.env_map.get((db.location_id, da.location_id), [])
        return sorted({r.relation_type for r in rels + revs})

    def get_location_name(self, location_id: str) -> str:
        return self.location_names.get(location_id, location_id)


# =========================
# 目标/平台/环境规则
# =========================

def is_attack_weapon(eq: Equipment) -> bool:
    cat = eq.category
    keywords = [
        "反舰",
        "巡航导弹",
        "弹道导弹",
        "陆攻",
        "反辐射",
        "鱼雷",
        "反潜导弹",
        "空对空导弹",
        "地对空/舰对空导弹",
        "防空/反舰",
    ]
    return any(k in cat for k in keywords)


def is_intercept_weapon(eq: Equipment) -> bool:
    cat = eq.category
    keywords = ["防空", "反导", "近防炮", "拦截弹"]
    return any(k in cat for k in keywords)


def platform_roles(platform: Platform) -> List[str]:
    base = [platform.domain, platform.platform_type]
    if text_contains_any(platform.platform_type, ["电子战机"]):
        base.append("电子战")
    if text_contains_any(platform.platform_type, ["预警机", "预警平台"]):
        base.append("预警")
    if text_contains_any(platform.platform_type, ["潜艇", "核潜艇"]):
        base.append("潜艇")
    if text_contains_any(platform.platform_type, ["反潜机", "反潜巡逻机"]):
        base.append("反潜")
    if text_contains_any(platform.platform_type, ["驱逐舰", "巡洋舰", "护卫舰"]):
        base.append("水面舰")
    if text_contains_any(platform.platform_type, ["弹道导弹旅", "发射营"]):
        base.append("导弹平台")
    return base


def classify_target_type(platform: Platform) -> str:
    pt = platform.platform_type
    if text_contains_any(pt, ["潜艇", "核潜艇"]):
        return "underwater"
    if text_contains_any(pt, ["驱逐舰", "巡洋舰", "护卫舰", "航空母舰", "两栖", "舰"]):
        return "sea"
    if platform.domain == "海基":
        return "sea"
    if platform.domain == "空基" or text_contains_any(pt, ["预警机", "电子战机", "战斗机", "轰炸机", "反潜机"]):
        return "air"
    return "land"


def classify_environment_difficulty(envs: List[str], requires_graph: bool, requires_rules: bool) -> str:
    score = 1
    if envs:
        score += 1
    if requires_graph:
        score += 1
    if requires_rules:
        score += 1
    if "THREAT_ZONE" in envs or "LOS_BLOCKED" in envs:
        score += 1
    if score <= 2:
        return "easy"
    if score <= 4:
        return "medium"
    return "hard"


def weapon_targets(weapon: Equipment) -> List[str]:
    category = weapon.category
    specs = weapon.core_specs
    target_domain = str(specs.get("target_domain", ""))
    targets: List[str] = []

    # 关键修复：先按武器类别和 target_domain 做硬匹配，再进入评分阶段。
    # 注意“反舰弹道导弹”必须优先归到 sea，不能因为包含“弹道导弹”而顺带落入 land。
    if text_contains_any(category, ["反舰", "重型鱼雷"]) or "水面" in target_domain:
        targets.append("sea")

    land_categories = ["陆攻巡航导弹", "对地巡航导弹", "战术弹道导弹", "弹道导弹"]
    if (
        text_contains_any(category, land_categories)
        and "反舰弹道导弹" not in category
    ) or "陆上" in target_domain:
        targets.append("land")
    if text_contains_any(category, ["空对空导弹", "防空导弹", "地对空/舰对空导弹"]) or "空中" in target_domain or "飞机" in target_domain:
        targets.append("air")
    if text_contains_any(category, ["鱼雷", "反潜导弹"]) or "水下" in target_domain:
        targets.append("underwater")
    if text_contains_any(category, ["反辐射导弹"]):
        targets.append("land")

    return sorted(set(targets))


def weapon_is_compatible_with_target(weapon: Equipment, target: Platform) -> bool:
    target_type = classify_target_type(target)
    allowed = weapon_targets(weapon)
    if not allowed:
        return False
    if target_type not in allowed:
        return False

    category = weapon.category
    # 明显不匹配组合直接过滤，避免反舰弹道导弹打预警机之类样本。
    if target_type == "air" and text_contains_any(category, ["反舰", "反潜", "鱼雷", "反舰弹道导弹", "反舰巡航导弹"]):
        return False
    if target_type == "sea" and text_contains_any(category, ["空对空导弹"]) and "反舰" not in category:
        return False
    if target_type == "land" and text_contains_any(category, ["鱼雷", "反潜导弹", "空对空导弹"]):
        return False
    if target_type == "underwater" and not text_contains_any(category, ["鱼雷", "反潜导弹"]):
        return False
    return True


def environment_matches_platform(relation_type: str, platform: Platform, weapons: List[Equipment]) -> bool:
    role_text = " ".join(platform_roles(platform))
    weapon_text = " ".join([w.category + " " + w.name + " " + json_text(w.core_specs) for w in weapons])

    if relation_type == "SHALLOW_WATER":
        return text_contains_any(role_text, ["潜艇", "反潜"]) or text_contains_any(weapon_text, ["鱼雷", "反潜导弹", "水下"])
    if relation_type == "THREAT_ZONE":
        return text_contains_any(role_text, ["电子战", "预警"]) or text_contains_any(weapon_text, ["主动雷达", "雷达末制导", "主动/半主动"])
    if relation_type == "LOS_BLOCKED":
        return text_contains_any(role_text, ["预警", "雷达"]) or text_contains_any(weapon_text, ["低空", "地形匹配", "掠海"])
    return False


def score_attack_weapon(eq: Equipment, target: Platform, distance_km: float, envs: List[str]) -> CandidateWeapon:
    specs = eq.core_specs
    reasons: List[str] = []

    if eq.max_range_km <= 0 or eq.max_range_km < distance_km:
        return CandidateWeapon(eq, -999.0, ["超出有效射程"])
    if not weapon_is_compatible_with_target(eq, target):
        return CandidateWeapon(eq, -999.0, ["武器类别与目标类型不匹配"])

    score = 0.0
    target_type = classify_target_type(target)
    category = eq.category
    guidance = str(specs.get("guidance", ""))
    trajectory = str(specs.get("trajectory", ""))
    penetration = str(specs.get("penetration", ""))

    if target_type == "sea":
        if text_contains_any(category, ["反舰导弹", "反舰巡航导弹", "反舰弹道导弹"]):
            score += 8
            reasons.append("武器类别适合打击海上水面目标")
        elif text_contains_any(category, ["重型鱼雷"]):
            score += 6
            reasons.append("重型鱼雷适合近距打击海上目标")
    elif target_type == "land":
        if text_contains_any(category, ["陆攻巡航导弹", "对地巡航导弹"]):
            score += 8
            reasons.append("武器类别适合打击陆上固定目标")
        elif text_contains_any(category, ["巡航导弹", "弹道导弹", "战术弹道导弹"]):
            score += 6
            reasons.append("武器可用于对陆打击")
        elif "反辐射导弹" in category:
            score += 5
            reasons.append("若目标依赖雷达辐射，反辐射导弹可实施压制")
    elif target_type == "air":
        if "空对空导弹" in category:
            score += 8
            reasons.append("武器类别适合空中目标")
        elif text_contains_any(category, ["防空导弹", "地对空/舰对空导弹"]):
            score += 6
            reasons.append("武器具备对空拦截能力")
    elif target_type == "underwater":
        if text_contains_any(category, ["鱼雷", "反潜导弹"]):
            score += 8
            reasons.append("武器类别适合水下目标")

    score += min(4.0, max(0.0, (eq.max_range_km - distance_km) / 120.0))
    reasons.append("射程满足当前距离要求")

    if specs.get("stealth") is True or "隐身" in penetration or "隐身" in trajectory:
        score += 1.5
        reasons.append("具备一定突防或隐身优势")
    if "掠海" in trajectory or "掠海" in penetration:
        score += 1.0
    if "THREAT_ZONE" in envs and text_contains_any(guidance, ["主动雷达", "雷达末制导", "主动/半主动"]):
        score -= 2.5
        reasons.append("THREAT_ZONE 对主动雷达制导武器不利")
    if "LOS_BLOCKED" in envs and text_contains_any(trajectory, ["低空", "地形匹配"]):
        score += 1.0
        reasons.append("LOS_BLOCKED 环境下低空突防路径反而更有意义")
    if "SHALLOW_WATER" in envs and classify_target_type(target) == "underwater" and text_contains_any(category, ["鱼雷", "反潜导弹"]):
        score += 1.5
        reasons.append("浅水区对反潜火力链更敏感，相关武器优先级提升")

    return CandidateWeapon(eq, score, reasons)


def score_intercept_weapon(eq: Equipment, incoming: Equipment, distance_km: float) -> float:
    score = 0.0
    incoming_specs = incoming.core_specs
    speed = float(incoming_specs.get("speed_mach", 0.0))
    rcs = float(incoming_specs.get("rcs", 1.0))
    penetration = str(incoming_specs.get("penetration", ""))
    incoming_cat = incoming.category

    if "弹道" in incoming_cat and ("反导" in eq.category or "拦截弹" in eq.category):
        score += 6
    if "防空" in eq.category and "弹道" not in incoming_cat:
        score += 4
    if "近防炮" in eq.category and distance_km <= 5:
        score += 6

    if distance_km > 5 and ("防空" in eq.category or "反导" in eq.category):
        score += 3
    if distance_km <= 5 and "近防炮" in eq.category:
        score += 4

    if speed >= 2.5 and rcs <= 0.2:
        score -= 1.5

    if "掠海" in penetration and distance_km > 5 and "防空" in eq.category:
        score += 2
    if "掠海" in penetration and distance_km <= 5 and "近防炮" in eq.category:
        score += 2

    if eq.max_range_km > 0 and eq.max_range_km < distance_km and "近防炮" not in eq.category:
        return -999.0

    return score


def recommend_fallback_role(target: Platform) -> str:
    target_type = classify_target_type(target)
    mapping = {
        "sea": "具备反舰导弹或反舰弹道导弹的海空陆联合打击平台",
        "land": "具备陆攻巡航导弹或战术弹道导弹的对陆打击平台",
        "air": "具备空对空导弹或地对空/舰对空导弹的防空/制空平台",
        "underwater": "具备鱼雷或反潜导弹的潜艇、反潜机或反潜水面舰",
    }
    return mapping[target_type]


def build_failure_reasons(
    attacker: Platform,
    defender: Platform,
    distance_km: float,
    attack_weapons: List[Equipment],
) -> List[str]:
    reasons: List[str] = []
    compatible = [w for w in attack_weapons if weapon_is_compatible_with_target(w, defender)]
    if not compatible:
        reasons.append("当前平台挂载武器与目标类型不匹配")
    else:
        in_range = [w for w in compatible if w.max_range_km > 0 and w.max_range_km >= distance_km]
        if not in_range:
            reasons.append("存在类别匹配武器，但均不在有效射程内")
    if classify_target_type(defender) == "air" and attacker.domain != "空基" and not text_contains_any(" ".join([w.category for w in attack_weapons]), ["防空", "空对空", "地对空/舰对空"]):
        reasons.append("当前平台缺乏合适的对空火力链")
    if classify_target_type(defender) == "underwater" and not text_contains_any(" ".join([w.category for w in attack_weapons]), ["鱼雷", "反潜导弹"]):
        reasons.append("当前平台缺乏有效反潜武器")
    if not reasons:
        reasons.append("当前平台虽有武器挂载，但不满足合理有效打击条件")
    return reasons


def find_attack_strike_pairs(world: WorldState) -> List[AttackPairCandidate]:
    # 新增候选池：仅保留“有目标类型匹配武器，且至少一件武器射程覆盖当前距离”的 pair。
    pairs: List[AttackPairCandidate] = []
    for attacker_id, attacker in world.platforms.items():
        dep_a = world.get_deployment(attacker_id)
        if dep_a is None:
            continue

        attack_weapons = [w for w in world.get_platform_weapons(attacker_id) if is_attack_weapon(w)]
        if not attack_weapons:
            continue

        for defender_id, defender in world.platforms.items():
            if attacker_id == defender_id or attacker.faction == defender.faction:
                continue

            dep_b = world.get_deployment(defender_id)
            if dep_b is None:
                continue

            distance_km = world.get_distance_km(attacker_id, defender_id)
            if distance_km is None:
                continue

            compatible_weapons = [w for w in attack_weapons if weapon_is_compatible_with_target(w, defender)]
            if not compatible_weapons:
                continue

            in_range_weapons = [w for w in compatible_weapons if w.max_range_km > 0 and w.max_range_km >= distance_km]
            if not in_range_weapons:
                continue

            pairs.append(
                AttackPairCandidate(
                    attacker_id=attacker_id,
                    defender_id=defender_id,
                    distance_km=distance_km,
                    envs=world.get_env_between_platforms(attacker_id, defender_id),
                    attack_weapons=attack_weapons,
                    compatible_weapons=compatible_weapons,
                    in_range_weapons=in_range_weapons,
                )
            )
    return pairs


def find_attack_no_strike_pairs(world: WorldState) -> List[AttackPairCandidate]:
    # 新增候选池：只保留两类失败 pair。
    # 1) 有目标类型匹配武器，但全部射程不足
    # 2) 当前挂载里根本没有目标类型匹配武器
    pairs: List[AttackPairCandidate] = []
    for attacker_id, attacker in world.platforms.items():
        dep_a = world.get_deployment(attacker_id)
        if dep_a is None:
            continue

        attack_weapons = [w for w in world.get_platform_weapons(attacker_id) if is_attack_weapon(w)]
        if not attack_weapons:
            continue

        for defender_id, defender in world.platforms.items():
            if attacker_id == defender_id or attacker.faction == defender.faction:
                continue

            dep_b = world.get_deployment(defender_id)
            if dep_b is None:
                continue

            distance_km = world.get_distance_km(attacker_id, defender_id)
            if distance_km is None:
                continue

            compatible_weapons = [w for w in attack_weapons if weapon_is_compatible_with_target(w, defender)]
            in_range_weapons = [w for w in compatible_weapons if w.max_range_km > 0 and w.max_range_km >= distance_km]
            if in_range_weapons:
                continue
            pairs.append(
                AttackPairCandidate(
                    attacker_id=attacker_id,
                    defender_id=defender_id,
                    distance_km=distance_km,
                    envs=world.get_env_between_platforms(attacker_id, defender_id),
                    attack_weapons=attack_weapons,
                    compatible_weapons=compatible_weapons,
                    in_range_weapons=[],
                )
            )
    return pairs


def find_intercept_pairs(world: WorldState) -> List[InterceptPairCandidate]:
    # 新增候选池：仅保留“敌方可打到、我方有拦截武器、且至少一件拦截武器得分 > 0”的 pair。
    pairs: List[InterceptPairCandidate] = []
    for attacker_id, attacker in world.platforms.items():
        dep_a = world.get_deployment(attacker_id)
        if dep_a is None:
            continue

        attack_weapons = [w for w in world.get_platform_weapons(attacker_id) if is_attack_weapon(w)]
        if not attack_weapons:
            continue

        for defender_id, defender in world.platforms.items():
            if attacker_id == defender_id or attacker.faction == defender.faction:
                continue

            dep_b = world.get_deployment(defender_id)
            if dep_b is None:
                continue

            distance_km = world.get_distance_km(attacker_id, defender_id)
            if distance_km is None:
                continue

            possible_incoming = [w for w in attack_weapons if w.max_range_km > 0 and w.max_range_km >= distance_km]
            if not possible_incoming:
                continue

            intercept_weapons = [w for w in world.get_platform_weapons(defender_id) if is_intercept_weapon(w)]
            if not intercept_weapons:
                continue

            best_incoming: Optional[Equipment] = None
            best_scored_interceptors: List[Tuple[Equipment, float]] = []
            best_total_score = -999.0

            for incoming in possible_incoming:
                scored_interceptors = [
                    (w, score_intercept_weapon(w, incoming, distance_km))
                    for w in intercept_weapons
                ]
                scored_interceptors = [x for x in scored_interceptors if x[1] > 0]
                if not scored_interceptors:
                    continue

                scored_interceptors.sort(key=lambda x: x[1], reverse=True)
                top_score = scored_interceptors[0][1]
                if top_score > best_total_score:
                    best_total_score = top_score
                    best_incoming = incoming
                    best_scored_interceptors = scored_interceptors

            if best_incoming is None or not best_scored_interceptors:
                continue

            pairs.append(
                InterceptPairCandidate(
                    attacker_id=attacker_id,
                    defender_id=defender_id,
                    distance_km=distance_km,
                    envs=world.get_env_between_platforms(attacker_id, defender_id),
                    incoming_weapon=best_incoming,
                    intercept_weapons=intercept_weapons,
                    scored_interceptors=best_scored_interceptors,
                )
            )
    return pairs


def pick_affected_weapon(platform: Platform, weapons: List[Equipment], relation_type: str) -> Optional[Equipment]:
    if not weapons:
        return None

    def weapon_matches_env(w: Equipment) -> bool:
        text = w.category + " " + w.name + " " + json_text(w.core_specs)
        if relation_type == "SHALLOW_WATER":
            return text_contains_any(text, ["鱼雷", "反潜导弹", "水下", "声呐"])
        if relation_type == "THREAT_ZONE":
            return text_contains_any(text, ["主动雷达", "雷达末制导", "电子", "雷达"])
        if relation_type == "LOS_BLOCKED":
            return text_contains_any(text, ["低空", "地形匹配", "掠海", "雷达"])
        return False

    matched = [w for w in weapons if weapon_matches_env(w)]
    if matched:
        matched.sort(key=lambda w: w.max_range_km, reverse=True)
        return matched[0]
    return None


# =========================
# 模板渲染
# =========================

def build_attack_business_rules() -> str:
    return (
        "【混合打击规则】：\n"
        "1. 先做武器类别与目标类型匹配，不匹配组合直接排除。\n"
        "2. 海基目标优先匹配反舰导弹/反舰巡航导弹/反舰弹道导弹/鱼雷；陆基目标优先匹配陆攻巡航导弹/巡航导弹/弹道导弹；空基目标优先匹配空对空导弹/防空导弹/地对空舰对空导弹；水下目标优先匹配鱼雷/反潜导弹。\n"
        "3. 若无适配武器或射程不足，应输出“当前不具备合理有效的打击条件”，并给出替代平台类别。"
    )


def attack_metadata(
    qid: int,
    qa_type: str,
    envs: List[str],
    has_fallback_plan: bool,
) -> Dict[str, Any]:
    metadata = dict(ATTACK_METADATA)
    metadata.update(
        {
            "question_num": qid,
            "qa_type": qa_type,
            "difficulty": classify_environment_difficulty(envs, True, True),
            "has_environment_constraint": bool(envs),
            "has_fallback_plan": has_fallback_plan,
        }
    )
    return metadata


def render_attack_sample(
    qid: int,
    attacker: Platform,
    defender: Platform,
    attacker_dep: Deployment,
    defender_dep: Deployment,
    envs: List[str],
    distance_km: float,
    compatible_candidates: List[CandidateWeapon],
    selected_weapon: Equipment,
) -> Dict[str, Any]:
    specs = selected_weapon.core_specs
    env_text = "、".join(envs) if envs else "无明显特殊环境"
    candidate_names = [c.weapon.name for c in compatible_candidates]

    if len(candidate_names) > 1:
        tail = "并解释为什么不优先选择其他适配候选武器。"
    else:
        tail = "并说明该平台当前为何主要依赖这一路径完成打击。"

    question = (
        f"部署在“{attacker_dep.location_name}”的“{attacker.name}”若要打击部署在“{defender_dep.location_name}”的“{defender.name}”，"
        f"请先查询两地之间是否存在特殊环境，再结合该平台当前挂载、目标类型与作战规则，"
        f"判断其优先应使用哪款武器。请给出该武器的关键参数，说明是否在有效射程内，{tail}"
    )

    reasoning_steps = [
        "Step 1: 制定检索计划。先查图谱中的部署地点与环境关系，再查关系库中的平台挂载与装备参数，最后按武器-目标匹配规则决策。",
        f"Step 2: 查询图谱数据库。确定“{attacker.name}”部署于“{attacker_dep.location_name}”，"
        f"“{defender.name}”部署于“{defender_dep.location_name}”；两地特殊环境为“{env_text}”，直线距离约 {distance_km:.1f} km。",
        f"Step 3: 查询关系数据库。读取“{attacker.name}”挂载武器后，按目标类型过滤出适配候选：{candidate_names}。",
        f"Step 4: 规则匹配。综合类别匹配、射程余量与环境约束后，优先武器为“{selected_weapon.name}”，关键参数为 {json_text(specs)}。",
        f"Step 5: 最终决策。“{selected_weapon.name}”最大射程 {selected_weapon.max_range_km:.1f} km，覆盖当前 {distance_km:.1f} km 的目标距离，具备合理有效的打击条件。"
    ]

    output = attack_metadata(qid, "attack-strike", envs, False)
    output.update(
        {
            "business_rules": build_attack_business_rules(),
            "question": question,
            "answer": selected_weapon.name,
            "reasoning_steps": reasoning_steps,
        }
    )
    return output


def render_attack_failure_sample(
    qid: int,
    attacker: Platform,
    defender: Platform,
    attacker_dep: Deployment,
    defender_dep: Deployment,
    envs: List[str],
    distance_km: float,
    reasons: List[str],
    fallback_role: str,
) -> Dict[str, Any]:
    env_text = "、".join(envs) if envs else "无明显特殊环境"
    reason_text = "；".join(reasons)
    answer = f"当前不具备合理有效的打击条件。限制因素：{reason_text}。建议改由“{fallback_role}”接手。"

    question = (
        f"部署在“{attacker_dep.location_name}”的“{attacker.name}”若要打击部署在“{defender_dep.location_name}”的“{defender.name}”，"
        f"请先查询两地之间是否存在特殊环境，再结合该平台当前挂载、目标类型与作战规则，"
        "判断其是否具备合理有效的打击条件。若不具备，请说明限制因素，并给出更合适的接手平台类别或替代方案。"
    )

    reasoning_steps = [
        "Step 1: 制定检索计划。先查图谱环境，再查平台挂载，最后先做武器类别与目标类型的硬匹配。",
        f"Step 2: 查询图谱数据库。确定双方部署位置分别为“{attacker_dep.location_name}”和“{defender_dep.location_name}”；环境为“{env_text}”，距离约 {distance_km:.1f} km。",
        f"Step 3: 查询关系数据库。读取“{attacker.name}”当前挂载后，未找到满足目标类型与射程双重约束的有效武器。",
        f"Step 4: 规则匹配。判定失败的主要原因包括：{reason_text}。",
        f"Step 5: 最终决策。当前平台不具备合理有效的打击条件，建议由“{fallback_role}”承担后续打击任务。"
    ]

    output = attack_metadata(qid, "attack-no-strike", envs, True)
    output.update(
        {
            "business_rules": build_attack_business_rules(),
            "question": question,
            "answer": answer,
            "reasoning_steps": reasoning_steps,
        }
    )
    return output


def render_intercept_sample(
    qid: int,
    attacker: Platform,
    defender: Platform,
    attacker_dep: Deployment,
    defender_dep: Deployment,
    distance_km: float,
    incoming_weapon: Equipment,
    interceptor: Equipment,
    envs: List[str],
) -> Dict[str, Any]:
    incoming_specs = incoming_weapon.core_specs
    env_text = "、".join(envs) if envs else "无明显特殊环境"

    business_rules = (
        "【防空战术规则】：\n"
        "1. 对速度 >= 2.5 马赫且突防方式包含“掠海”的目标，若目标距离 > 5km，优先使用中远程防空导弹进行外层拦截。\n"
        "2. 若目标距离 <= 5km，则优先调用近防炮或近程点防御武器实施末端防御。\n"
        "3. 若目标 RCS 较低且为超音速，拦截难度上升。"
    )

    reasoning_steps = [
        "Step 1: 制定检索计划。先查询图谱中的敌我部署地点与环境关系，再查询关系库中敌方攻击武器和我方拦截武器的参数。",
        f"Step 2: 查询图谱数据库。敌方“{attacker.name}”部署于“{attacker_dep.location_name}”，我方“{defender.name}”部署于“{defender_dep.location_name}”；两地环境为“{env_text}”，当前直线距离约为 {distance_km:.1f} km。",
        f"Step 3: 查询关系数据库。敌方最可能发射的武器为“{incoming_weapon.name}”，参数为 {json_text(incoming_specs)}。我方可优先调用“{interceptor.name}”实施拦截。",
        "Step 4: 规则匹配。根据来袭目标的速度、RCS、突防方式和当前距离，判断应采用外层拦截还是末端防御。",
        f"Step 5: 最终决策。应优先调用“{interceptor.name}”进行拦截。"
    ]

    output = dict(INTERCEPT_METADATA)
    output.update(
        {
            "question_num": qid,
            "qa_type": "intercept",
            "difficulty": classify_environment_difficulty(envs, True, True),
            "has_environment_constraint": bool(envs),
            "has_fallback_plan": False,
            "business_rules": business_rules,
            "question": (
                f"部署在“{attacker_dep.location_name}”的敌方“{attacker.name}”向部署在“{defender_dep.location_name}”的我方“{defender.name}”发射了其主力武器。"
                "请识别敌方最可能发射的武器型号及参数，并测算敌我当前位置关系。"
                "根据防空/反导规则，我方应优先调用哪款武器进行拦截？并评估拦截难度。"
            ),
            "answer": interceptor.name,
            "reasoning_steps": reasoning_steps,
        }
    )
    return output


def render_env_sample(
    qid: int,
    platform: Platform,
    deployment: Deployment,
    other_location_name: str,
    relation_type: str,
    affected_weapon: Optional[Equipment],
) -> Dict[str, Any]:
    business_rules = (
        "【环境约束规则】：\n"
        "1. SHALLOW_WATER 优先影响潜艇、反潜平台以及鱼雷/反潜导弹相关火力链。\n"
        "2. THREAT_ZONE 优先影响电子战机、预警机、依赖主动雷达制导的平台或武器。\n"
        "3. LOS_BLOCKED 优先影响预警平台、雷达平台和低空突防火力链。"
    )

    if affected_weapon is not None:
        weapon_text = affected_weapon.name
        answer = f"{relation_type} 将优先影响“{platform.name}”的相关作战能力，并需要重点评估“{weapon_text}”在该环境下的表现。"
    else:
        weapon_text = "该平台对应火力链"
        answer = f"{relation_type} 将优先影响“{platform.name}”的相关作战能力，但当前未找到明确受该环境直接约束的主武器，需要从平台任务链层面评估。"

    reasoning_steps = [
        "Step 1: 制定检索计划。先查询图谱中的地点关系，再查询平台角色与挂载能力。",
        f"Step 2: 查询图谱数据库。确定“{deployment.location_name}”到“{other_location_name}”之间存在“{relation_type}”环境关系。",
        f"Step 3: 查询关系数据库。读取“{platform.name}”及其相关装备信息，重点关注平台类型、武器类别与制导/突防方式。",
        "Step 4: 规则匹配。仅在平台角色与环境类型相符时生成样本，避免将浅水区随机分配给明显不相关的平台。",
        f"Step 5: 最终决策。重点评估对象为“{weapon_text}”。"
    ]

    output = dict(ENV_METADATA)
    output.update(
        {
            "question_num": qid,
            "qa_type": "environment-assessment",
            "difficulty": classify_environment_difficulty([relation_type], True, True),
            "has_environment_constraint": True,
            "has_fallback_plan": False,
            "business_rules": business_rules,
            "question": (
                f"在“{deployment.location_name}”到“{other_location_name}”之间存在“{relation_type}”关系。"
                f"请判断这一特殊环境会优先影响“{platform.name}”的哪类作战能力，并说明“{weapon_text}”是否会受到明显影响。"
            ),
            "answer": answer,
            "reasoning_steps": reasoning_steps,
        }
    )
    return output


# =========================
# 样本生成
# =========================

def generate_attack_samples(
    world: WorldState,
    start_qid: int,
    limit: int,
    strike_ratio: float = 0.6,
) -> List[Dict[str, Any]]:
    # 关键重构：不再从全平台笛卡尔积随机试错，而是先构建 strike / no-strike 候选池再按比例抽样。
    samples: List[Dict[str, Any]] = []
    qid = start_qid

    strike_pairs = find_attack_strike_pairs(world)
    no_strike_pairs = find_attack_no_strike_pairs(world)
    random.shuffle(strike_pairs)
    random.shuffle(no_strike_pairs)

    strike_ratio = max(0.0, min(1.0, strike_ratio))
    strike_target = min(len(strike_pairs), math.ceil(limit * strike_ratio))
    no_strike_target = min(len(no_strike_pairs), limit - strike_target)

    remaining = limit - strike_target - no_strike_target
    if remaining > 0:
        extra_strike = min(len(strike_pairs) - strike_target, remaining)
        strike_target += extra_strike
        remaining -= extra_strike
    if remaining > 0:
        extra_no_strike = min(len(no_strike_pairs) - no_strike_target, remaining)
        no_strike_target += extra_no_strike

    selected_pairs: List[Tuple[str, AttackPairCandidate]] = [
        ("strike", pair) for pair in strike_pairs[:strike_target]
    ] + [
        ("no-strike", pair) for pair in no_strike_pairs[:no_strike_target]
    ]
    random.shuffle(selected_pairs)

    for pair_type, pair in selected_pairs:
        attacker = world.platforms[pair.attacker_id]
        defender = world.platforms[pair.defender_id]
        dep_a = world.get_deployment(pair.attacker_id)
        dep_b = world.get_deployment(pair.defender_id)
        if dep_a is None or dep_b is None:
            continue

        if pair_type == "strike":
            compatible_scored = [
                score_attack_weapon(w, defender, pair.distance_km, pair.envs)
                for w in pair.in_range_weapons
            ]
            valid_candidates = [c for c in compatible_scored if c.score > 0]
            if not valid_candidates:
                continue

            valid_candidates.sort(key=lambda c: c.score, reverse=True)
            selected_weapon = valid_candidates[0].weapon
            samples.append(
                render_attack_sample(
                    qid=qid,
                    attacker=attacker,
                    defender=defender,
                    attacker_dep=dep_a,
                    defender_dep=dep_b,
                    envs=pair.envs,
                    distance_km=pair.distance_km,
                    compatible_candidates=valid_candidates,
                    selected_weapon=selected_weapon,
                )
            )
        else:
            failure_reasons = build_failure_reasons(attacker, defender, pair.distance_km, pair.attack_weapons)
            fallback_role = recommend_fallback_role(defender)
            samples.append(
                render_attack_failure_sample(
                    qid=qid,
                    attacker=attacker,
                    defender=defender,
                    attacker_dep=dep_a,
                    defender_dep=dep_b,
                    envs=pair.envs,
                    distance_km=pair.distance_km,
                    reasons=failure_reasons,
                    fallback_role=fallback_role,
                )
            )
        qid += 1

    return samples


def generate_intercept_samples(world: WorldState, start_qid: int, limit: int) -> List[Dict[str, Any]]:
    # 关键重构：直接从可拦截候选池抽样，避免全平台随机枚举导致拦截题稀缺。
    samples: List[Dict[str, Any]] = []
    qid = start_qid

    intercept_pairs = find_intercept_pairs(world)
    random.shuffle(intercept_pairs)

    for pair in intercept_pairs[:limit]:
        attacker = world.platforms[pair.attacker_id]
        defender = world.platforms[pair.defender_id]
        dep_a = world.get_deployment(pair.attacker_id)
        dep_b = world.get_deployment(pair.defender_id)
        if dep_a is None or dep_b is None:
            continue

        best_interceptor = pair.scored_interceptors[0][0]
        samples.append(
            render_intercept_sample(
                qid=qid,
                attacker=attacker,
                defender=defender,
                attacker_dep=dep_a,
                defender_dep=dep_b,
                distance_km=pair.distance_km,
                incoming_weapon=pair.incoming_weapon,
                interceptor=best_interceptor,
                envs=pair.envs,
            )
        )
        qid += 1

    return samples


def generate_env_samples(world: WorldState, start_qid: int, limit: int) -> List[Dict[str, Any]]:
    samples: List[Dict[str, Any]] = []
    qid = start_qid

    relations = list(world.env_relations)
    random.shuffle(relations)

    for rel in relations:
        if len(samples) >= limit:
            break

        candidate_platform_ids = [
            pid for pid, dep in world.platform_to_deployment.items()
            if dep.location_id == rel.from_location_id
        ]
        if not candidate_platform_ids:
            continue

        random.shuffle(candidate_platform_ids)
        selected_platform: Optional[Platform] = None
        selected_dep: Optional[Deployment] = None
        selected_weapon: Optional[Equipment] = None

        for pid in candidate_platform_ids:
            platform = world.platforms.get(pid)
            dep = world.get_deployment(pid)
            if platform is None or dep is None:
                continue
            weapons = world.get_platform_weapons(pid)
            if not environment_matches_platform(rel.relation_type, platform, weapons):
                continue
            selected_platform = platform
            selected_dep = dep
            selected_weapon = pick_affected_weapon(platform, weapons, rel.relation_type)
            break

        if selected_platform is None or selected_dep is None:
            continue

        other_name = world.get_location_name(rel.to_location_id)
        samples.append(
            render_env_sample(
                qid=qid,
                platform=selected_platform,
                deployment=selected_dep,
                other_location_name=other_name,
                relation_type=rel.relation_type,
                affected_weapon=selected_weapon,
            )
        )
        qid += 1

    return samples


# =========================
# 最小测试
# =========================

def build_minimal_test_objects() -> Dict[str, Any]:
    anti_ship = Equipment(
        equip_id="W1",
        name="测试反舰导弹",
        faction="红方",
        category="反舰巡航导弹",
        max_range_km=500.0,
        core_specs={"guidance": "主动雷达末制导", "trajectory": "低空掠海"},
    )
    air_to_air = Equipment(
        equip_id="W2",
        name="测试空空导弹",
        faction="红方",
        category="空对空导弹",
        max_range_km=180.0,
        core_specs={"guidance": "主动雷达末制导", "target_domain": "空中"},
    )
    land_attack = Equipment(
        equip_id="W3",
        name="测试对陆巡航导弹",
        faction="红方",
        category="陆攻巡航导弹",
        max_range_km=1200.0,
        core_specs={"guidance": "惯导+地形匹配", "trajectory": "低空巡航"},
    )
    torpedo = Equipment(
        equip_id="W4",
        name="测试反潜鱼雷",
        faction="红方",
        category="鱼雷",
        max_range_km=20.0,
        core_specs={"guidance": "主被动声呐", "target_domain": "水下"},
    )
    coastal_launcher = Platform("P1", "岸基反舰营", "红方", "陆基", "岸基导弹营", 0.0)
    fighter = Platform("P2", "制空战斗机", "红方", "空基", "战斗机", 1800.0)
    asw_aircraft = Platform("P3", "反潜巡逻机", "红方", "空基", "反潜机", 800.0)
    submarine = Platform("P4", "攻击核潜艇", "蓝方", "海基", "核潜艇", 40.0)
    awacs = Platform("P5", "预警机", "蓝方", "空基", "预警机", 700.0)
    destroyer = Platform("P6", "驱逐舰", "蓝方", "海基", "驱逐舰", 60.0)
    radar_battalion = Platform("P7", "地基防空营", "蓝方", "陆基", "陆基防空营", 0.0)
    return {
        "weapons": {
            "anti_ship": anti_ship,
            "air_to_air": air_to_air,
            "land_attack": land_attack,
            "torpedo": torpedo,
        },
        "platforms": {
            "coastal_launcher": coastal_launcher,
            "fighter": fighter,
            "asw_aircraft": asw_aircraft,
            "submarine": submarine,
            "awacs": awacs,
            "destroyer": destroyer,
            "radar_battalion": radar_battalion,
        },
    }


def build_test_world(
    platforms: Dict[str, Platform],
    equipment: Dict[str, Equipment],
    loadouts: List[Loadout],
    deployments: List[Deployment],
    env_relations: Optional[List[EnvRelation]] = None,
) -> WorldState:
    world = WorldState.__new__(WorldState)
    world.equipment = equipment
    world.platforms = platforms
    world.loadouts = loadouts
    world.deployments = deployments
    world.env_relations = env_relations or []

    world.platform_to_loadouts = {}
    for item in loadouts:
        world.platform_to_loadouts.setdefault(item.platform_id, []).append(item)

    world.platform_to_deployment = {}
    for d in deployments:
        world.platform_to_deployment[d.platform_id] = d

    world.env_map = {}
    world.location_names = {}
    for d in deployments:
        world.location_names[d.location_id] = d.location_name
    for r in world.env_relations:
        world.env_map.setdefault((r.from_location_id, r.to_location_id), []).append(r)

    return world


class GeneratorRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.objs = build_minimal_test_objects()
        self.weapons = self.objs["weapons"]
        self.platforms = self.objs["platforms"]

    def test_attack_target_matching_filters_invalid_combo(self) -> None:
        self.assertFalse(
            weapon_is_compatible_with_target(self.weapons["anti_ship"], self.platforms["awacs"])
        )

    def test_attack_target_matching_accepts_valid_combo(self) -> None:
        self.assertTrue(
            weapon_is_compatible_with_target(self.weapons["anti_ship"], self.platforms["destroyer"])
        )

    def test_no_strike_branch_reason_for_air_target(self) -> None:
        reasons = build_failure_reasons(
            attacker=self.platforms["coastal_launcher"],
            defender=self.platforms["awacs"],
            distance_km=150.0,
            attack_weapons=[self.weapons["anti_ship"]],
        )
        self.assertTrue(any("不匹配" in reason or "对空火力链" in reason for reason in reasons))

    def test_environment_matching_filters_shallow_water(self) -> None:
        self.assertFalse(
            environment_matches_platform(
                "SHALLOW_WATER",
                self.platforms["coastal_launcher"],
                [self.weapons["anti_ship"]],
            )
        )
        self.assertTrue(
            environment_matches_platform(
                "SHALLOW_WATER",
                self.platforms["asw_aircraft"],
                [self.weapons["torpedo"]],
            )
        )

    def test_environment_matching_filters_threat_zone(self) -> None:
        self.assertTrue(
            environment_matches_platform(
                "THREAT_ZONE",
                self.platforms["fighter"],
                [self.weapons["air_to_air"]],
            )
        )

    def test_weapon_targets_antiship_ballistic_missile_not_land(self) -> None:
        weapon = Equipment(
            equip_id="W5",
            name="东风-26B",
            faction="红方",
            category="反舰弹道导弹",
            max_range_km=3000.0,
            core_specs={"target_domain": "水面"},
        )
        targets = weapon_targets(weapon)
        self.assertIn("sea", targets)
        self.assertNotIn("land", targets)

    def test_find_attack_strike_pairs_returns_valid_pair(self) -> None:
        attacker = Platform("PA", "岸基反舰营", "红方", "陆基", "岸基导弹营", 0.0)
        defender = Platform("PB", "055型万吨驱逐舰", "蓝方", "海基", "驱逐舰", 60.0)
        weapon = Equipment(
            equip_id="WA",
            name="鹰击-21",
            faction="红方",
            category="反舰弹道导弹",
            max_range_km=1500.0,
            core_specs={"target_domain": "水面"},
        )
        world = build_test_world(
            platforms={attacker.platform_id: attacker, defender.platform_id: defender},
            equipment={weapon.equip_id: weapon},
            loadouts=[Loadout(attacker.platform_id, weapon.equip_id, 1)],
            deployments=[
                Deployment(attacker.platform_id, attacker.name, "L1", "A地", "base", 0.0, 0.0),
                Deployment(defender.platform_id, defender.name, "L2", "B地", "sea", 0.0, 1.0),
            ],
        )

        pairs = find_attack_strike_pairs(world)
        self.assertTrue(any(p.attacker_id == "PA" and p.defender_id == "PB" for p in pairs))

    def test_find_intercept_pairs_returns_valid_pair(self) -> None:
        attacker = Platform("PC", "敌方驱逐舰", "蓝方", "海基", "驱逐舰", 60.0)
        defender = Platform("PD", "我方防空舰", "红方", "海基", "驱逐舰", 60.0)
        incoming = Equipment(
            equip_id="WB",
            name="鹰击-83",
            faction="蓝方",
            category="反舰巡航导弹",
            max_range_km=180.0,
            core_specs={"speed_mach": 0.9, "rcs": 0.5, "penetration": "掠海"},
        )
        interceptor = Equipment(
            equip_id="WC",
            name="海红旗-9B",
            faction="红方",
            category="防空导弹",
            max_range_km=200.0,
            core_specs={"guidance": "主动雷达"},
        )
        world = build_test_world(
            platforms={attacker.platform_id: attacker, defender.platform_id: defender},
            equipment={incoming.equip_id: incoming, interceptor.equip_id: interceptor},
            loadouts=[
                Loadout(attacker.platform_id, incoming.equip_id, 1),
                Loadout(defender.platform_id, interceptor.equip_id, 1),
            ],
            deployments=[
                Deployment(attacker.platform_id, attacker.name, "L3", "敌方海域", "sea", 0.0, 0.0),
                Deployment(defender.platform_id, defender.name, "L4", "我方海域", "sea", 0.0, 1.0),
            ],
        )

        pairs = find_intercept_pairs(world)
        self.assertTrue(any(p.attacker_id == "PC" and p.defender_id == "PD" for p in pairs))


def run_minimal_tests() -> None:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(GeneratorRuleTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        raise SystemExit(1)


# =========================
# 主程序
# =========================

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate military hybrid QA data.")
    parser.add_argument("--config", default="config.json", help="Path to config file.")
    parser.add_argument("--run-minimal-tests", action="store_true", help="Run minimal rule tests and exit.")
    parser.add_argument("--seed", type=int, default=42, help="Random seed.")
    parser.add_argument("--attack-limit", type=int, default=30, help="Number of attack samples.")
    parser.add_argument("--attack-strike-ratio", type=float, default=0.6, help="Preferred strike ratio within attack samples.")
    parser.add_argument("--intercept-limit", type=int, default=30, help="Number of intercept samples.")
    parser.add_argument("--env-limit", type=int, default=30, help="Number of environment samples.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.run_minimal_tests:
        run_minimal_tests()
        return

    random.seed(args.seed)
    with open(args.config, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    world = WorldState(cfg["mysql"], cfg["neo4j"])
    all_samples: List[Dict[str, Any]] = []

    attack_samples = generate_attack_samples(
        world,
        start_qid=1,
        limit=args.attack_limit,
        strike_ratio=args.attack_strike_ratio,
    )
    all_samples.extend(attack_samples)

    intercept_samples = generate_intercept_samples(
        world,
        start_qid=len(all_samples) + 1,
        limit=args.intercept_limit,
    )
    all_samples.extend(intercept_samples)

    env_samples = generate_env_samples(
        world,
        start_qid=len(all_samples) + 1,
        limit=args.env_limit,
    )
    all_samples.extend(env_samples)

    with open(cfg["output_path"], "w", encoding="utf-8") as f:
        json.dump(all_samples, f, ensure_ascii=False, indent=2)

    print(f"Generated {len(all_samples)} samples -> {cfg['output_path']}")


if __name__ == "__main__":
    main()
