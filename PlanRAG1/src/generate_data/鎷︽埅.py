import json
import math
import random
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import pymysql
from neo4j import GraphDatabase


TACTICS_RULES = """【防空战术规则】：
1. 对速度 >= 2.5马赫且突防方式含“掠海”的目标，若距离 > 5km，优先调用中远程防空导弹实施外层拦截。
2. 若目标距离 <= 5km，则视为进入末端防御区，优先调用近防炮或近程点防御武器。
3. 对RCS <= 0.2且为超音速目标，单发拦截成功率下降，建议双发齐射。
【反导作战规则】：
1. 对弹道导弹目标优先使用THAAD、SM-3、PAC-3等反导武器。
2. 外大气层威胁优先由SM-3承担；末段高空优先由THAAD承担；末段低空优先由PAC-3承担。
3. 若目标为高超滑翔或机动再入目标，应提高拦截难度评估。
【电子战规则】：
1. 若路径存在THREAT_ZONE，则主动雷达制导武器和平台探测能力均可能受到压制。
2. 被动制导、红外成像或惯导武器在强电磁压制区受影响相对较小。
3. 在敌方防空网存在时，应优先使用电子战平台实施压制后再发起攻击。
【侦察预警规则】：
1. 若地形存在LOS_BLOCKED，应优先依赖空基预警平台或高性能远程雷达补足探测链路。
2. 若目标处于低空突防状态，地面/舰载雷达探测可能受限制。
3. 预警平台优先承担远程发现任务，火控雷达优先承担交战支援任务。"""


# =========================
# 基础工具
# =========================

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


# =========================
# 数据库访问
# =========================

class MysqlWorld:
    def __init__(self, cfg: Dict[str, Any]) -> None:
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
        sql = "SELECT equip_id, name, faction, category, max_range_km, core_specs FROM equipment_catalog"
        with self.conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
        return {
            r["equip_id"]: Equipment(
                equip_id=r["equip_id"],
                name=r["name"],
                faction=r["faction"],
                category=r["category"],
                max_range_km=float(r["max_range_km"]),
                core_specs=safe_json_loads(r["core_specs"]),
            )
            for r in rows
        }

    def load_platforms(self) -> Dict[str, Platform]:
        sql = "SELECT platform_id, name, faction, domain, platform_type, max_speed_kmh FROM military_platforms"
        with self.conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
        return {
            r["platform_id"]: Platform(
                platform_id=r["platform_id"],
                name=r["name"],
                faction=r["faction"],
                domain=r["domain"],
                platform_type=r["platform_type"],
                max_speed_kmh=float(r["max_speed_kmh"]),
            )
            for r in rows
        }

    def load_loadouts(self) -> List[Loadout]:
        sql = "SELECT platform_id, equip_id, quantity FROM platform_loadout"
        with self.conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
        return [
            Loadout(platform_id=r["platform_id"], equip_id=r["equip_id"], quantity=int(r["quantity"]))
            for r in rows
        ]


class Neo4jWorld:
    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.driver = GraphDatabase.driver(cfg["uri"], auth=(cfg["user"], cfg["password"]))

    def load_deployments(self) -> List[Deployment]:
        cypher = """
        MATCH (p:Platform)-[:DEPLOYED_AT]->(l:Location)
        RETURN p.id AS platform_id,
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
        RETURN a.id AS from_location_id,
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

        self.platform_to_deployment: Dict[str, Deployment] = {d.platform_id: d for d in self.deployments}
        self.env_map: Dict[Tuple[str, str], List[EnvRelation]] = {}
        for rel in self.env_relations:
            self.env_map.setdefault((rel.from_location_id, rel.to_location_id), []).append(rel)

    def get_platform_weapons(self, platform_id: str) -> List[Equipment]:
        result: List[Equipment] = []
        for lo in self.platform_to_loadouts.get(platform_id, []):
            eq = self.equipment.get(lo.equip_id)
            if eq is not None:
                result.append(eq)
        return result

    def get_deployment(self, platform_id: str) -> Optional[Deployment]:
        return self.platform_to_deployment.get(platform_id)

    def get_distance_km(self, a_id: str, b_id: str) -> Optional[float]:
        a = self.get_deployment(a_id)
        b = self.get_deployment(b_id)
        if a is None or b is None:
            return None
        return haversine_km(a.latitude, a.longitude, b.latitude, b.longitude)

    def get_env_between_platforms(self, a_id: str, b_id: str) -> List[str]:
        a = self.get_deployment(a_id)
        b = self.get_deployment(b_id)
        if a is None or b is None:
            return []
        rels = self.env_map.get((a.location_id, b.location_id), [])
        revs = self.env_map.get((b.location_id, a.location_id), [])
        return sorted(set([r.relation_type for r in rels + revs]))


# =========================
# 识别与筛选
# =========================

def classify_platform_type(platform: Platform) -> str:
    t = platform.platform_type
    if "潜艇" in t:
        return "underwater"
    if any(k in t for k in ["驱逐舰", "巡洋舰", "护卫舰", "航空母舰"]):
        return "sea"
    if platform.domain == "空基" or any(k in t for k in ["战斗机", "电子战机", "预警机", "轰炸机", "反潜机"]):
        return "air"
    return "land"


def is_attack_weapon(eq: Equipment) -> bool:
    return any(k in eq.category for k in [
        "反舰", "巡航导弹", "弹道导弹", "陆攻", "反辐射", "鱼雷", "反潜导弹", "空对空导弹", "防空/反舰"
    ])


def is_intercept_weapon(eq: Equipment) -> bool:
    return any(k in eq.category for k in ["防空", "反导", "近防炮", "拦截弹", "舰对空", "地对空"])


def attack_target_domains(eq: Equipment) -> List[str]:
    cat = eq.category
    specs = eq.core_specs
    target_domain = str(specs.get("target_domain", ""))
    out: List[str] = []

    if any(k in cat for k in ["反舰", "重型鱼雷"]) or "水面" in target_domain:
        out.append("sea")
    if (
        any(k in cat for k in ["陆攻", "对地", "巡航导弹", "战术弹道导弹", "弹道导弹"])
        and "反舰弹道导弹" not in cat
    ) or "陆上" in target_domain:
        out.append("land")
    if any(k in cat for k in ["空对空", "防空", "地对空", "舰对空"]) or any(k in target_domain for k in ["空中", "飞机"]):
        out.append("air")
    if any(k in cat for k in ["鱼雷", "反潜导弹"]) or "水下" in target_domain:
        out.append("underwater")
    if "反辐射" in cat and "land" not in out:
        out.append("land")
    return sorted(set(out))


def attack_weapon_hits_platform(eq: Equipment, target: Platform) -> bool:
    target_type = classify_platform_type(target)
    if target_type not in attack_target_domains(eq):
        return False
    cat = eq.category
    if target_type == "air" and any(k in cat for k in ["反舰", "鱼雷", "反潜", "反舰弹道导弹"]):
        return False
    if target_type == "sea" and "空对空导弹" in cat:
        return False
    if target_type == "land" and any(k in cat for k in ["鱼雷", "反潜导弹", "空对空导弹"]):
        return False
    if target_type == "underwater" and not any(k in cat for k in ["鱼雷", "反潜导弹"]):
        return False
    return True


def platform_has_air_defense(world: WorldState, platform_id: str) -> bool:
    return any(is_intercept_weapon(w) for w in world.get_platform_weapons(platform_id))


def platform_has_strong_air_defense(world: WorldState, platform_id: str) -> bool:
    categories = [w.category for w in world.get_platform_weapons(platform_id)]
    return any(any(k in c for k in ["防空", "反导", "舰对空", "地对空", "近防炮"]) for c in categories)


# =========================
# 来袭武器与拦截层级
# =========================

def choose_incoming_weapon(
    attacker: Platform,
    defender: Platform,
    weapons: List[Equipment],
    distance_km: float,
    defender_has_strong_air_defense: bool,
    envs: List[str],
) -> Optional[Equipment]:
    candidates: List[Tuple[Equipment, float]] = []
    defender_type = classify_platform_type(defender)

    for w in weapons:
        if not is_attack_weapon(w):
            continue
        if not attack_weapon_hits_platform(w, defender):
            continue
        # 这里只用平台距离判断来袭是否成立
        if w.max_range_km <= 0 or w.max_range_km < distance_km:
            continue

        score = 0.0
        specs = w.core_specs
        guidance = str(specs.get("guidance", ""))
        penetration = str(specs.get("penetration", ""))
        trajectory = str(specs.get("trajectory", ""))
        rcs = float(specs.get("rcs", 0.5))

        if defender_type == "sea":
            if "反舰" in w.category:
                score += 8
            if defender_has_strong_air_defense:
                if rcs <= 0.2:
                    score += 2
                if any(k in penetration or k in trajectory for k in ["隐身", "掠海"]):
                    score += 2
            if distance_km > 400 and any(k in w.category for k in ["反舰弹道导弹", "巡航导弹"]):
                score += 2

        elif defender_type == "land":
            if any(k in w.category for k in ["陆攻", "巡航导弹", "弹道导弹"]) and "反舰" not in w.category:
                score += 8
            if "反辐射" in w.category:
                score += 3

        elif defender_type == "air":
            if any(k in w.category for k in ["空对空导弹", "防空导弹", "地对空", "舰对空"]):
                score += 8

        elif defender_type == "underwater":
            if any(k in w.category for k in ["鱼雷", "反潜导弹"]):
                score += 8

        score += min(3.0, max(0.0, (w.max_range_km - distance_km) / 200.0))

        if "THREAT_ZONE" in envs and "主动雷达" in guidance:
            score -= 1.5
        if "THREAT_ZONE" in envs and any(k in guidance for k in ["被动", "红外", "惯导"]):
            score += 0.5

        candidates.append((w, score))

    if not candidates:
        return None
    candidates.sort(key=lambda x: x[1], reverse=True)
    return candidates[0][0]


def classify_incoming_threat(incoming: Equipment) -> str:
    cat = incoming.category
    specs = incoming.core_specs
    speed = float(specs.get("speed_mach", 0.0))
    penetration = str(specs.get("penetration", ""))
    trajectory = str(specs.get("trajectory", ""))

    if any(k in cat for k in ["反舰弹道导弹", "弹道导弹", "高超音速导弹", "反导目标"]):
        if any(k in trajectory for k in ["高超滑翔", "滑翔"]) or "高超" in cat:
            return "hypersonic"
        return "ballistic"

    if speed >= 2.5 and any(k in penetration or k in trajectory for k in ["掠海", "低空掠海"]):
        return "sea_skimming_supersonic"

    if any(k in cat for k in ["反舰", "巡航导弹"]) and speed < 2.5:
        return "cruise"

    return "generic"


def choose_intercept_stage(incoming: Equipment, defender: Platform) -> str:
    threat = classify_incoming_threat(incoming)
    defender_type = classify_platform_type(defender)

    if threat == "ballistic":
        return "bmd"
    if threat == "hypersonic":
        return "bmd_hard"
    if threat == "sea_skimming_supersonic":
        return "outer_air_defense"
    if threat == "cruise":
        return "outer_air_defense" if defender_type in ["sea", "land"] else "point_defense"
    return "outer_air_defense"


def score_interceptor(eq: Equipment, incoming: Equipment, stage: str, terminal_distance_km: float) -> float:
    cat = eq.category
    name = eq.name
    specs = incoming.core_specs
    speed = float(specs.get("speed_mach", 0.0))
    rcs = float(specs.get("rcs", 0.5))

    score = 0.0

    # 不再拿攻击平台到防守平台的全程距离硬卡拦截武器，
    # 这里改成“进入防御圈后的交战阶段”模型。
    # terminal_distance_km 只是一个阶段阈值，不是平台间距离。

    if stage in ["bmd", "bmd_hard"]:
        if any(k in cat for k in ["反导", "拦截弹"]):
            score += 8
        if any(k in name for k in ["SM-3", "RIM-161"]):
            score += 4
        if "THAAD" in name:
            score += 3
        if "PAC-3" in name:
            score += 2
        if stage == "bmd_hard":
            score -= 1.0

    elif stage == "outer_air_defense":
        if any(k in cat for k in ["防空", "舰对空", "地对空"]):
            score += 7
        if "近防炮" in cat:
            score -= 5
        if terminal_distance_km > 5:
            score += 2

    elif stage == "point_defense":
        if "近防炮" in cat:
            score += 8
        elif any(k in cat for k in ["防空", "舰对空", "地对空"]):
            score += 3
        if terminal_distance_km <= 5 and "近防炮" in cat:
            score += 2

    # 高速低RCS目标拦截难度更高
    if speed >= 2.5 and rcs <= 0.2:
        score -= 1.0

    # 对末端/中段武器做一个很宽松的阶段适配，而不是平台距离适配
    if stage == "outer_air_defense" and eq.max_range_km > 0:
        if eq.max_range_km >= max(terminal_distance_km, 15.0):
            score += 1.0
    if stage == "point_defense" and eq.max_range_km > 0:
        if eq.max_range_km >= 1.0:
            score += 1.0

    return score


def pick_best_interceptor(defender_weapons: List[Equipment], incoming: Equipment, stage: str) -> Tuple[Optional[Equipment], float, float]:
    # 交战阶段阈值：用于规则表达，不是平台间直线距离
    if stage in ["bmd", "bmd_hard"]:
        terminal_distance_km = 80.0
    elif stage == "outer_air_defense":
        terminal_distance_km = 30.0
    else:
        terminal_distance_km = 5.0

    candidates: List[Tuple[Equipment, float]] = []
    for eq in defender_weapons:
        if not is_intercept_weapon(eq):
            continue
        s = score_interceptor(eq, incoming, stage, terminal_distance_km)
        if s > 0:
            candidates.append((eq, s))

    if not candidates:
        return None, 0.0, terminal_distance_km

    candidates.sort(key=lambda x: x[1], reverse=True)
    best_eq, best_score = candidates[0]
    return best_eq, best_score, terminal_distance_km


# =========================
# 构造样本
# =========================

def find_intercept_pairs(world: WorldState) -> List[Tuple[str, str, Equipment, Equipment, float, List[str], str, float]]:
    pairs: List[Tuple[str, str, Equipment, Equipment, float, List[str], str, float]] = []
    ids = list(world.platforms.keys())

    for attacker_id in ids:
        for defender_id in ids:
            if attacker_id == defender_id:
                continue

            attacker = world.platforms[attacker_id]
            defender = world.platforms[defender_id]
            if attacker.faction == defender.faction:
                continue

            dep_a = world.get_deployment(attacker_id)
            dep_b = world.get_deployment(defender_id)
            if dep_a is None or dep_b is None:
                continue

            if not platform_has_air_defense(world, defender_id):
                continue

            # 平台间距离只用于判断来袭是否成立
            distance_km = world.get_distance_km(attacker_id, defender_id)
            if distance_km is None:
                continue

            envs = world.get_env_between_platforms(attacker_id, defender_id)
            incoming = choose_incoming_weapon(
                attacker=attacker,
                defender=defender,
                weapons=world.get_platform_weapons(attacker_id),
                distance_km=distance_km,
                defender_has_strong_air_defense=platform_has_strong_air_defense(world, defender_id),
                envs=envs,
            )
            if incoming is None:
                continue

            stage = choose_intercept_stage(incoming, defender)
            best_interceptor, best_score, terminal_distance_km = pick_best_interceptor(
                world.get_platform_weapons(defender_id), incoming, stage
            )
            if best_interceptor is None or best_score <= 0:
                continue

            pairs.append((
                attacker_id,
                defender_id,
                incoming,
                best_interceptor,
                distance_km,
                envs,
                stage,
                terminal_distance_km,
            ))

    return pairs


def describe_difficulty(incoming: Equipment) -> str:
    specs = incoming.core_specs
    speed = float(specs.get("speed_mach", 0.0))
    rcs = float(specs.get("rcs", 0.5))
    threat = classify_incoming_threat(incoming)

    if threat in ["ballistic", "hypersonic"]:
        return "拦截难度高"
    if speed >= 2.5 and rcs <= 0.2:
        return "拦截难度高，建议双发齐射"
    if speed >= 2.5:
        return "拦截难度较高"
    return "拦截难度中等"


def stage_text(stage: str, terminal_distance_km: float) -> str:
    if stage in ["bmd", "bmd_hard"]:
        return "反导拦截层"
    if stage == "outer_air_defense":
        return f"外层拦截阶段（目标进入约 {terminal_distance_km:.0f} km 防御圈时）"
    return f"末端防御阶段（目标进入约 {terminal_distance_km:.0f} km 内）"


def build_intercept_record(
    qid: int,
    attacker: Platform,
    defender: Platform,
    dep_a: Deployment,
    dep_b: Deployment,
    incoming: Equipment,
    interceptor: Equipment,
    distance_km: float,
    envs: List[str],
    stage: str,
    terminal_distance_km: float,
) -> Dict[str, Any]:
    incoming_specs = incoming.core_specs
    env_text = '、'.join(envs) if envs else '无明显特殊环境'
    difficulty_text = describe_difficulty(incoming)
    stage_desc = stage_text(stage, terminal_distance_km)

    reasoning_steps = [
        "Step 1: 制定计划。首先查询图谱数据库，确认攻击方与防守方的部署地点、平台间直线距离以及路径上的环境关系；然后查询关系数据库，识别攻击方最可能使用的来袭武器与防守方已有拦截武器。",
        f"Step 2: 查询图谱数据库 (Neo4j)。攻击方“{attacker.name}”部署在“{dep_a.location_name}”，防守方“{defender.name}”部署在“{dep_b.location_name}”，平台间直线距离约为 {distance_km:.1f} km，路径环境关系为“{env_text}”。该距离用于判断来袭是否成立。",
        f"Step 3: 查询关系数据库 (MySQL)。最可能的来袭武器为“{incoming.name}”，其类别为“{incoming.category}”，最大射程为 {incoming.max_range_km:.1f} km，关键参数为 {json.dumps(incoming_specs, ensure_ascii=False)}。",
        f"Step 4: 战术规则匹配。由于该来袭目标对应“{stage_desc}”，应在目标进入防守方防御圈后，由匹配层级的拦截武器实施拦截，而不是按攻击平台与防守平台的全程距离直接比较拦截弹射程。",
        f"Step 5: 最终决策。应优先使用“{interceptor.name}”实施拦截。{difficulty_text}。",
    ]

    return {
        "scenario": "AirDefense",
        "question_num": qid,
        "target_gdb": "military-hybrid-2hop",
        "tactics_rules": TACTICS_RULES,
        "question": f"部署在‘{dep_a.location_name}’的{attacker.faction}‘{attacker.name}’正向部署在‘{dep_b.location_name}’的{defender.faction}‘{defender.name}’发起攻击。请查明攻击方最可能使用的来袭武器型号及参数，并测算双方当前的直线距离。根据战术规则，防守方应优先调用哪款武器进行拦截？并评估拦截难度。",
        "answer": interceptor.name,
        "reasoning_steps": reasoning_steps,
    }


def generate_intercept_qa(world: WorldState, limit: int = 50, seed: int = 42) -> List[Dict[str, Any]]:
    random.seed(seed)
    candidate_pairs = find_intercept_pairs(world)
    random.shuffle(candidate_pairs)

    qas: List[Dict[str, Any]] = []
    seen = set()
    qid = 1

    for attacker_id, defender_id, incoming, interceptor, distance_km, envs, stage, terminal_distance_km in candidate_pairs:
        if len(qas) >= limit:
            break

        key = (attacker_id, defender_id, incoming.equip_id, interceptor.equip_id)
        if key in seen:
            continue
        seen.add(key)

        attacker = world.platforms[attacker_id]
        defender = world.platforms[defender_id]
        dep_a = world.get_deployment(attacker_id)
        dep_b = world.get_deployment(defender_id)
        if dep_a is None or dep_b is None:
            continue

        qas.append(build_intercept_record(
            qid=qid,
            attacker=attacker,
            defender=defender,
            dep_a=dep_a,
            dep_b=dep_b,
            incoming=incoming,
            interceptor=interceptor,
            distance_km=distance_km,
            envs=envs,
            stage=stage,
            terminal_distance_km=terminal_distance_km,
        ))
        qid += 1

    return qas


# =========================
# 主程序
# =========================

def main() -> None:
    with open("config.json", "r", encoding="utf-8") as f:
        cfg = json.load(f)

    world = WorldState(cfg["mysql"], cfg["neo4j"])
    qa_limit = cfg.get("qa_limit", 50)
    qa_seed = cfg.get("qa_seed", 42)
    output_path = cfg.get("output_path", "intercept_qa.json")

    qa_records = generate_intercept_qa(world, limit=qa_limit, seed=qa_seed)

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(qa_records, f, ensure_ascii=False, indent=2)

    print(f"Generated {len(qa_records)} interception QA records -> {output_path}")


if __name__ == "__main__":
    main()
