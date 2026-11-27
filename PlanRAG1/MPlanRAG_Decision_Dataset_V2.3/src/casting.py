# -*- coding: utf-8 -*-
"""选角：为 200 个场景确定"谁防哪里、谁从哪里打、打什么"。

原则（方案 §5）：先有场景，再有问题。一个场景 = 一个地点上的一次完整
攻防事件，L1-L4 全部题目共享同一批平台、地点与装备。

选边规则：主防御地点上有拦截资源的阵营为防守方，另一方为攻击方。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

from . import config as C
from .facts import Facts


@dataclass
class Cast:
    serial: int
    scenario_id: str
    split: str
    story_index: int
    story_name: str
    story_short: str
    defense_location: str
    defense_location_name: str
    defense_faction: str
    attack_faction: str
    defender_platforms: List[str]
    defender_main: str
    defender_secondary: str
    attack_platforms: List[str]
    main_attacker: str
    secondary_attacker: str
    main_threat_id: str
    secondary_threat_id: str
    incident_target: str
    nonunique_statuses: List[str]
    observation_location: str
    reference_locations: List[str] = field(default_factory=list)


def _nonunique_plan() -> List[str]:
    seq: List[str] = []
    for _ in range(C.NONUNIQUE_PER_STATUS):
        seq.extend(C.NONUNIQUE_STATUSES)
    if len(seq) != 220:
        raise AssertionError("非唯一题编排长度应为 220")
    return seq


def _pick_attacker(facts: Facts, faction: str, pool: List[str], serial: int,
                   need_non_interceptable: bool) -> str:
    if need_non_interceptable:
        for pid in pool:
            if facts.non_interceptable_threats(pid):
                return pid
        raise AssertionError("阵营 %s 没有任何非可拦截威胁的携带平台" % faction)
    return pool[(serial * 3) % len(pool)]


def _pick_threat(facts: Facts, pid: str, serial: int) -> dict:
    rows = facts.interceptable_threats(pid) or facts.threats_of(pid)
    if not rows:
        raise AssertionError("平台 %s 没有威胁挂载" % pid)
    return rows[serial % len(rows)]


def build_casts(facts: Facts) -> List[Cast]:
    plan = _nonunique_plan()
    casts: List[Cast] = []
    blue_locs = facts.defense_locations_of("蓝方")
    red_locs = facts.defense_locations_of("红方")

    for serial in range(1, C.SCENARIO_COUNT + 1):
        story_index = (serial - 1) // 20
        story_name, story_short = C.STORY_TYPES[story_index]

        # 训练/验证/测试：每个故事类型 14/3/3
        pos = (serial - 1) % 20
        split = "训练" if pos < 14 else ("验证" if pos < 17 else "测试")

        blue_defense = serial % 2 == 0
        if blue_defense:
            loc = blue_locs[(serial // 2) % len(blue_locs)]
            defense_faction, attack_faction = "蓝方", "红方"
        else:
            loc = red_locs[(serial // 2) % len(red_locs)]
            defense_faction, attack_faction = "红方", "蓝方"

        statuses = [plan[serial - 1]]
        if serial <= C.DOUBLE_NONUNIQUE_SCENARIOS:
            statuses.append(plan[200 + serial - 1])
        need_nonint = "THREAT_NOT_INTERCEPTABLE" in statuses

        defenders = facts.defender_platforms(loc)
        defender_main = defenders[serial % len(defenders)]
        defender_secondary = defenders[(serial + 1) % len(defenders)]

        pool = facts.attackers_of(attack_faction)
        main_attacker = _pick_attacker(facts, attack_faction, pool, serial, need_nonint)
        secondary_attacker = pool[(serial * 7 + 1) % len(pool)]
        if secondary_attacker == main_attacker:
            secondary_attacker = pool[(pool.index(main_attacker) + 1) % len(pool)]

        main_threat = _pick_threat(facts, main_attacker, serial)
        secondary_threat = _pick_threat(facts, secondary_attacker, serial + 2)

        nearest = [lid for lid, _ in facts.nearest(loc, limit=4)
                   if lid not in facts.defense_locations]
        if not nearest:
            nearest = [lid for lid, _ in facts.nearest(loc, limit=4)]
        observation_location = nearest[0]

        casts.append(Cast(
            serial=serial,
            scenario_id="SCN_%06d" % serial,
            split=split,
            story_index=story_index,
            story_name=story_name,
            story_short=story_short,
            defense_location=loc,
            defense_location_name=facts.location(loc)["name"],
            defense_faction=defense_faction,
            attack_faction=attack_faction,
            defender_platforms=list(defenders),
            defender_main=defender_main,
            defender_secondary=defender_secondary,
            attack_platforms=[main_attacker, secondary_attacker],
            main_attacker=main_attacker,
            secondary_attacker=secondary_attacker,
            main_threat_id=main_threat["equip_id"],
            secondary_threat_id=secondary_threat["equip_id"],
            incident_target=defender_main,
            nonunique_statuses=statuses,
            observation_location=observation_location,
            reference_locations=nearest[1:3],
        ))
    _assert_casts(casts)
    return casts


def _assert_casts(casts: List[Cast]) -> None:
    if len(casts) != C.SCENARIO_COUNT:
        raise AssertionError("场景数应为 %d" % C.SCENARIO_COUNT)
    splits = {k: sum(c.split == k for c in casts) for k in C.SPLIT_QUOTA}
    if splits != C.SPLIT_QUOTA:
        raise AssertionError("切分配额不符: %s" % splits)
    blue = sum(c.defense_faction == "蓝方" for c in casts)
    if blue != 100:
        raise AssertionError("蓝方防守场景数应为 100，实际 %d" % blue)
    for c in casts:
        if c.main_attacker == c.secondary_attacker:
            raise AssertionError("%s 攻方平台重复" % c.scenario_id)
