# -*- coding: utf-8 -*-
"""V2.4 选角：支持 OOD 保留地点与分层切分（140 train / 30 dev / 18 test_id + 12 test_ood）。

原则：先有场景，再有问题。一个场景 = 一个地点上的一次完整攻防事件，
L1-L4 全部题目共享同一批平台、地点与装备。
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
    split_subset: str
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


def _split_schedule():
    """200 场景切分表：140 训练 / 30 验证 / 18 test_id / 12 test_ood，且每份红蓝防守 1:1 均衡。

    每个 story_index（每类 20 场景，serial 1..20）：
    - 前 14 个（7 蓝 7 红）-> train
    - 第 15..17 个（3 场景）-> dev（10 个故事共 15 蓝 15 红）
    - 第 18..20 个（3 场景）-> test（10 个故事共 15 蓝 15 红；其中指定 12 个为 test_ood，18 个为 test_id）
    """
    ood_serials = {
        # 6 个蓝方防守（偶数）+ 6 个红方防守（奇数）test_ood 场景
        18, 19, 38, 39, 58, 59, 78, 79, 98, 99, 118, 119
    }
    return ood_serials


def _pick_attacker(facts: Facts, faction: str, pool: List[str], serial: int,
                   need_non_interceptable: bool) -> str:
    if need_non_interceptable:
        cands = [pid for pid in pool if facts.non_interceptable_threats(pid)]
        if not cands:
            raise AssertionError("阵营 %s 没有任何非可拦截威胁的携带平台" % faction)
        return cands[serial % len(cands)]
    return pool[(serial * 3) % len(pool)]


def _pick_threat(facts: Facts, pid: str, serial: int) -> dict:
    rows = facts.interceptable_threats(pid) or facts.threats_of(pid)
    if not rows:
        raise AssertionError("平台 %s 没有威胁挂载" % pid)
    return rows[serial % len(rows)]


def build_casts(facts: Facts) -> List[Cast]:
    casts: List[Cast] = []
    ood_locs = set(C.OOD_DEFENSE_LOCATIONS)
    blue_id_locs = [l for l in facts.defense_locations_of("蓝方") if l not in ood_locs]
    red_id_locs = [l for l in facts.defense_locations_of("红方") if l not in ood_locs]
    blue_ood_locs = sorted(l for l in facts.defense_locations_of("蓝方") if l in ood_locs)
    red_ood_locs = sorted(l for l in facts.defense_locations_of("红方") if l in ood_locs)

    ood_serials = _split_schedule() if ood_locs else set()
    blue_id_idx = 0
    red_id_idx = 0
    blue_ood_idx = 0
    red_ood_idx = 0
    per_story = C.SCENARIO_COUNT // len(C.STORY_TYPES)

    for serial in range(1, C.SCENARIO_COUNT + 1):
        story_index = min((serial - 1) // per_story, len(C.STORY_TYPES) - 1)
        story_name, story_short = C.STORY_TYPES[story_index]

        if C.SPLIT_MODE == "unsplit":
            split, split_subset = "全量", "all"
        else:
            pos = (serial - 1) % 20
            if pos < 14:
                split, split_subset = "训练", "train"
            elif pos < 17:
                split, split_subset = "验证", "dev"
            else:
                split = "测试"
                split_subset = "test_ood" if serial in ood_serials else "test_id"

        blue_defense = (serial % 2 == 0)
        if blue_defense:
            defense_faction, attack_faction = "蓝方", "红方"
            if split_subset == "test_ood":
                loc = blue_ood_locs[blue_ood_idx % len(blue_ood_locs)]
                blue_ood_idx += 1
            else:
                loc = blue_id_locs[blue_id_idx % len(blue_id_locs)]
                blue_id_idx += 1
        else:
            defense_faction, attack_faction = "红方", "蓝方"
            if split_subset == "test_ood":
                loc = red_ood_locs[red_ood_idx % len(red_ood_locs)]
                red_ood_idx += 1
            else:
                loc = red_id_locs[red_id_idx % len(red_id_locs)]
                red_id_idx += 1

        defenders = facts.defender_platforms(loc)
        defender_main = defenders[serial % len(defenders)]
        defender_secondary = defenders[(serial + 1) % len(defenders)]

        pool = facts.attackers_of(attack_faction)
        # 优先纳入：1) 与防御地点存在 Neo4j 环境边且携带有可拦截威胁的攻方平台；
        # 2) 携带可拦截威胁的常规平台；3) 携带不可拦截威胁的平台。
        int_pool = [pid for pid in pool if facts.interceptable_threats(pid)]
        env_attackers = [
            pid for pid in int_pool
            if facts.env_edges_between(facts.location_of(pid), loc)
        ] or [
            pid for pid in pool
            if facts.env_edges_between(facts.location_of(pid), loc)
        ]
        nonint_attackers = [
            pid for pid in pool
            if facts.non_interceptable_threats(pid)
        ]
        main_attacker = (
            env_attackers[serial % len(env_attackers)]
            if env_attackers else int_pool[(serial * 3) % len(int_pool)]
        )
        chosen_attackers = [main_attacker]
        # 确保至少有一个携带可拦截威胁的平台
        if not facts.interceptable_threats(main_attacker):
            chosen_attackers.append(int_pool[(serial * 3) % len(int_pool)])
        if nonint_attackers:
            cand = nonint_attackers[(serial * 5) % len(nonint_attackers)]
            if cand not in chosen_attackers:
                chosen_attackers.append(cand)
        for step in range(len(int_pool)):
            if len(chosen_attackers) >= 3:
                break
            cand = int_pool[(serial * 7 + 1 + step) % len(int_pool)]
            if cand not in chosen_attackers:
                chosen_attackers.append(cand)
        for step in range(len(pool)):
            if len(chosen_attackers) >= 3:
                break
            cand = pool[(serial * 7 + 1 + step) % len(pool)]
            if cand not in chosen_attackers:
                chosen_attackers.append(cand)
        secondary_attacker = chosen_attackers[1]

        main_threat = _pick_threat(facts, main_attacker, serial)
        secondary_threat = _pick_threat(facts, secondary_attacker, serial + 2)

        nearest = [lid for lid, _ in facts.nearest(loc, limit=6)
                   if lid not in facts.defense_locations]
        if not nearest:
            nearest = [lid for lid, _ in facts.nearest(loc, limit=6)]
        observation_location = nearest[0]

        casts.append(Cast(
            serial=serial,
            scenario_id="SCN_%06d" % serial,
            split=split,
            split_subset=split_subset,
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
            attack_platforms=chosen_attackers,
            main_attacker=main_attacker,
            secondary_attacker=secondary_attacker,
            main_threat_id=main_threat["equip_id"],
            secondary_threat_id=secondary_threat["equip_id"],
            incident_target=defender_main,
            nonunique_statuses=[],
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
    expected_blue = C.SCENARIO_COUNT // 2
    if blue != expected_blue:
        raise AssertionError("蓝方防守场景数应为 %d，实际 %d" % (expected_blue, blue))
    ood_locs = set(C.OOD_DEFENSE_LOCATIONS)
    for c in casts:
        if c.main_attacker == c.secondary_attacker:
            raise AssertionError("%s 攻方平台重复" % c.scenario_id)
        if ood_locs:
            if c.split_subset == "test_ood" and c.defense_location not in ood_locs:
                raise AssertionError("%s test_ood 未使用保留 OOD 地点" % c.scenario_id)
            if c.split_subset != "test_ood" and c.defense_location in ood_locs:
                raise AssertionError("%s 非 test_ood 泄漏了保留 OOD 地点" % c.scenario_id)
