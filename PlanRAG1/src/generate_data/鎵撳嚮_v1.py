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
【反舰打击规则】：
1. 若目标为大型水面舰艇，优先选择反舰导弹而非对地巡航导弹。
2. 若敌方具备强区域防空能力，应优先选择低RCS、具隐身或掠海突防特征的武器。
3. 若攻击距离超过常规反舰导弹射程，则应改用远程弹道反舰或巡航打击平台。
【电子战规则】：
1. 若路径存在THREAT_ZONE，则主动雷达制导武器和平台探测能力均可能受到压制。
2. 被动制导、红外成像或惯导武器在强电磁压制区受影响相对较小。
3. 在敌方防空网存在时，应优先使用电子战平台实施压制后再发起攻击。
【反潜战术规则】：
1. 浅水区不利于核潜艇隐蔽机动，潜艇暴露风险上升。
2. 若目标位于浅水区附近，优先调用航空反潜鱼雷或火箭助飞鱼雷。
3. 深海环境更有利于攻击核潜艇伏击与规避。
【侦察预警规则】：
1. 若地形存在LOS_BLOCKED，应优先依赖空基预警平台或高性能远程雷达补足探测链路。
2. 若目标处于低空突防状态，地面/舰载雷达探测可能受限制。
3. 预警平台优先承担远程发现任务，火控雷达优先承担交战支援任务。"""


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
        sql = """
        SELECT equip_id, name, faction, category, max_range_km, core_specs
        FROM equipment_catalog
        """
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
        sql = """
        SELECT platform_id, name, faction, domain, platform_type, max_speed_kmh
        FROM military_platforms
        """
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
        self.driver = GraphDatabase.driver(
            cfg["uri"],
            auth=(cfg["user"], cfg["password"])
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

        self.platform_to_deployment: Dict[str, Deployment] = {
            d.platform_id: d for d in self.deployments
        }

        self.env_map: Dict[Tuple[str, str], List[EnvRelation]] = {}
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
        return sorted(set([r.relation_type for r in rels + revs]))


def classify_target_type(platform: Platform) -> str:
    t = platform.platform_type
    if "潜艇" in t:
        return "underwater"
    if any(k in t for k in ["驱逐舰", "巡洋舰", "护卫舰", "航空母舰"]):
        return "sea"
    if platform.domain == "空基" or any(
        k in t for k in ["战斗机", "电子战机", "预警机", "轰炸机", "反潜机"]
    ):
        return "air"
    return "land"


def weapon_targets(eq: Equipment) -> List[str]:
    cat = eq.category
    specs = eq.core_specs
    target_domain = str(specs.get("target_domain", ""))
    targets: List[str] = []

    if any(k in cat for k in ["反舰", "重型鱼雷"]) or "水面" in target_domain:
        targets.append("sea")

    if (
        any(k in cat for k in ["陆攻", "对地", "巡航导弹", "战术弹道导弹", "弹道导弹"])
        and "反舰弹道导弹" not in cat
    ) or "陆上" in target_domain:
        targets.append("land")

    if any(k in cat for k in ["空对空", "防空", "地对空", "舰对空"]) or any(
        k in target_domain for k in ["空中", "飞机"]
    ):
        targets.append("air")

    if any(k in cat for k in ["鱼雷", "反潜导弹"]) or "水下" in target_domain:
        targets.append("underwater")

    if "反辐射" in cat and "land" not in targets:
        targets.append("land")

    return sorted(set(targets))


def weapon_is_compatible_with_target(eq: Equipment, target: Platform) -> bool:
    target_type = classify_target_type(target)
    allowed = weapon_targets(eq)

    if target_type not in allowed:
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


def is_attack_weapon(eq: Equipment) -> bool:
    return any(
        k in eq.category
        for k in [
            "反舰", "巡航导弹", "弹道导弹", "陆攻", "反辐射",
            "鱼雷", "反潜导弹", "空对空导弹", "防空/反舰"
        ]
    )


def is_good_attack_pair(attacker: Platform, defender: Platform) -> bool:
    """
    只保留更适合“主动攻击武器选择题”的组合。
    这样能显著减少无解 pair。
    """
    target_type = classify_target_type(defender)

    if target_type == "sea":
        return attacker.domain in ["海基", "空基", "陆基"]

    if target_type == "land":
        return attacker.domain in ["空基", "陆基", "海基"]

    if target_type == "underwater":
        return attacker.domain in ["海基", "空基"]

    # 空中目标更适合作为拦截题，不放进主动攻击武器选择题
    if target_type == "air":
        return False

    return False


def has_compatible_attack_weapon(world: WorldState, attacker_id: str, defender: Platform) -> bool:
    weapons = [w for w in world.get_platform_weapons(attacker_id) if is_attack_weapon(w)]
    return any(weapon_is_compatible_with_target(w, defender) for w in weapons)


def platform_has_strong_air_defense(platform_id: str, world: WorldState) -> bool:
    weapons = world.get_platform_weapons(platform_id)
    categories = [w.category for w in weapons]
    return any(any(k in c for k in ["防空", "反导", "舰对空", "地对空", "近防炮"]) for c in categories)


def score_attack_weapon(
    eq: Equipment,
    attacker: Platform,
    defender: Platform,
    distance_km: float,
    envs: List[str],
    defender_id: str,
    world: WorldState
) -> float:
    if eq.max_range_km <= 0 or eq.max_range_km < distance_km:
        return -999.0

    if not weapon_is_compatible_with_target(eq, defender):
        return -999.0

    score = 0.0
    specs = eq.core_specs
    target_type = classify_target_type(defender)
    guidance = str(specs.get("guidance", ""))
    penetration = str(specs.get("penetration", ""))
    trajectory = str(specs.get("trajectory", ""))
    rcs = float(specs.get("rcs", 0.5))

    if target_type == "sea":
        if "反舰" in eq.category:
            score += 8
        if "巡航导弹" in eq.category and "反舰" not in eq.category:
            score -= 2
        if platform_has_strong_air_defense(defender_id, world):
            if rcs <= 0.2:
                score += 2
            if any(k in penetration or k in trajectory for k in ["隐身", "掠海"]):
                score += 2
        if distance_km > 400 and any(k in eq.category for k in ["反舰弹道导弹", "巡航导弹"]):
            score += 2

    elif target_type == "land":
        if any(k in eq.category for k in ["陆攻", "巡航导弹", "弹道导弹"]) and "反舰" not in eq.category:
            score += 8
        if "反辐射" in eq.category:
            score += 4

    elif target_type == "underwater":
        if any(k in eq.category for k in ["鱼雷", "反潜导弹"]):
            score += 8
        if "SHALLOW_WATER" in envs and any(k in eq.category for k in ["鱼雷", "反潜导弹"]):
            score += 2

    elif target_type == "air":
        if any(k in eq.category for k in ["空对空导弹", "防空导弹", "舰对空", "地对空"]):
            score += 8

    score += min(3.0, max(0.0, (eq.max_range_km - distance_km) / 200.0))

    if "THREAT_ZONE" in envs and "主动雷达" in guidance:
        score -= 2.5
    if "THREAT_ZONE" in envs and any(k in guidance for k in ["被动", "红外", "惯导"]):
        score += 1.0
    if "LOS_BLOCKED" in envs and any(k in trajectory for k in ["低空", "地形匹配"]):
        score += 1.0

    return score


def build_question_record(
    qid: int,
    attacker: Platform,
    defender: Platform,
    attacker_dep: Deployment,
    defender_dep: Deployment,
    weapon: Equipment,
    distance_km: float,
    envs: List[str],
    reasoning_steps: List[str]
) -> Dict[str, Any]:
    question = (
        f"部署在‘{attacker_dep.location_name}’的红方‘{attacker.name}’计划攻击部署在‘{defender_dep.location_name}’的蓝方‘{defender.name}’。"
        f"请查询该平台当前挂载武器，给出其优先使用的攻击武器型号、关键参数，并测算两者当前直线距离。"
        f"同时结合战术规则判断该武器是否处于有效射程内，以及为什么不优先选择其他候选武器。"
    )

    return {
        "scenario": "MissileStrike",
        "question_num": qid,
        "target_gdb": "military-hybrid-2hop",
        "tactics_rules": TACTICS_RULES,
        "question": question,
        "answer": weapon.name,
        "reasoning_steps": reasoning_steps,
    }


def generate_attack_weapon_choice_qa(
    world: WorldState,
    limit: int = 50,
    seed: int = 42
) -> List[Dict[str, Any]]:
    random.seed(seed)
    qas: List[Dict[str, Any]] = []

    platform_ids = list(world.platforms.keys())
    pairs: List[Tuple[str, str]] = []

    # 先筛出高概率有解的 pair
    for a in platform_ids:
        for b in platform_ids:
            if a == b:
                continue

            attacker = world.platforms[a]
            defender = world.platforms[b]

            if attacker.faction != "红方" or defender.faction != "蓝方":
                continue

            if not is_good_attack_pair(attacker, defender):
                continue

            if not has_compatible_attack_weapon(world, a, defender):
                continue

            pairs.append((a, b))

    random.shuffle(pairs)

    qid = 1
    for attacker_id, defender_id in pairs:
        if len(qas) >= limit:
            break

        attacker = world.platforms[attacker_id]
        defender = world.platforms[defender_id]

        dep_a = world.get_deployment(attacker_id)
        dep_b = world.get_deployment(defender_id)
        if dep_a is None or dep_b is None:
            continue

        distance_km = world.get_distance_km(attacker_id, defender_id)
        if distance_km is None:
            continue

        envs = world.get_env_between_platforms(attacker_id, defender_id)

        attack_weapons = [w for w in world.get_platform_weapons(attacker_id) if is_attack_weapon(w)]
        if not attack_weapons:
            continue

        scored: List[Tuple[Equipment, float]] = []
        for w in attack_weapons:
            score = score_attack_weapon(
                w, attacker, defender, distance_km, envs, defender_id, world
            )
            if score > 0:
                scored.append((w, score))

        # 无有效武器时，直接跳过，不写入 JSON
        if not scored:
            continue

        scored.sort(key=lambda x: x[1], reverse=True)
        selected_weapon = scored[0][0]
        specs = selected_weapon.core_specs

        reasoning_steps = [
            "Step 1: 制定计划。首先查询图谱数据库，确认红方攻击平台与蓝方目标的部署地点、两者直线距离以及路径上是否存在环境约束；然后查询关系数据库，确认攻击平台的挂载武器。",
            f"Step 2: 查询图谱数据库 (Neo4j)。红方“{attacker.name}”部署在“{dep_a.location_name}”，蓝方“{defender.name}”部署在“{dep_b.location_name}”，两者当前直线距离约为 {distance_km:.1f} km，路径环境关系为“{'、'.join(envs) if envs else '无明显特殊环境'}”。",
            f"Step 3: 查询关系数据库 (MySQL)。发现“{attacker.name}”当前挂载的优先候选武器为“{selected_weapon.name}”，其类别为“{selected_weapon.category}”，最大射程为 {selected_weapon.max_range_km:.1f} km，关键参数为 {json.dumps(specs, ensure_ascii=False)}。",
            "Step 4: 战术规则匹配。根据目标类型、武器类别、制导方式、突防方式以及环境关系，比较候选武器适配性；若目标为大型水面舰艇，则优先反舰武器；若敌方具备较强区域防空能力，则优先低RCS、具隐身或掠海突防特征的方案；若路径存在THREAT_ZONE，则较不依赖主动雷达制导的方案更有优势。",
            f"Step 5: 最终决策。应优先使用“{selected_weapon.name}”。其最大射程为 {selected_weapon.max_range_km:.1f} km，当前距离为 {distance_km:.1f} km，因此处于有效射程内。",
        ]

        qas.append(
            build_question_record(
                qid=qid,
                attacker=attacker,
                defender=defender,
                attacker_dep=dep_a,
                defender_dep=dep_b,
                weapon=selected_weapon,
                distance_km=distance_km,
                envs=envs,
                reasoning_steps=reasoning_steps,
            )
        )
        qid += 1

    return qas


def main() -> None:
    with open("config.json", "r", encoding="utf-8") as f:
        cfg = json.load(f)

    world = WorldState(cfg["mysql"], cfg["neo4j"])

    qa_limit = cfg.get("qa_limit", 50)
    qa_seed = cfg.get("qa_seed", 42)
    output_path = cfg.get("output_path", "attack_weapon_choice_qa.json")

    qa_records = generate_attack_weapon_choice_qa(
        world,
        limit=qa_limit,
        seed=qa_seed
    )

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(qa_records, f, ensure_ascii=False, indent=2)

    print(f"Generated {len(qa_records)} QA records -> {output_path}")


if __name__ == "__main__":
    main()