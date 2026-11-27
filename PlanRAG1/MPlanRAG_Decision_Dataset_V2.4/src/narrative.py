# -*- coding: utf-8 -*-
"""故事渲染：把选角结果写成同一段中文背景，写入 scenario.json 供该场景全部题目共用。

硬性要求（用户原则）：先有场景，再有问题。所有层级题面必须引用同一
批平台、同一地点、同一时间轴，不允许各层各讲一个故事。背景只放在
scenario.json，不重复写进题面。
"""
from __future__ import annotations

from typing import List

from . import config as C
from .facts import Facts


def timeline() -> List[dict]:
    return [
        {"时点": "T0", "秒": 0, "说明": "演训想定开始，双方进入既定部署位置"},
        {"时点": "第一判定时点", "秒": C.L4_TIMES[0], "说明": "首次拦截决策审核"},
        {"时点": "第二判定时点", "秒": C.L4_TIMES[1], "说明": "多源情报汇总后复核"},
        {"时点": "第三判定时点", "秒": C.L4_TIMES[2], "说明": "威胁逼近后再次复核"},
        {"时点": "第四判定时点", "秒": C.L4_TIMES[3], "说明": "末段决策审核"},
    ]


def story_context(facts: Facts, cast) -> dict:
    attack_base = facts.location_of(cast.main_attacker)
    bases: List[str] = []
    for pid in cast.attack_platforms:
        name = facts.location(facts.location_of(pid))["name"]
        if name not in bases:
            bases.append(name)
    main_threat = facts.equipment(cast.main_threat_id)
    return {
        "场景编号": cast.scenario_id,
        "故事类型": cast.story_name,
        "故事简称": cast.story_short,
        "攻方阵营": cast.attack_faction,
        "守方阵营": cast.defense_faction,
        "防御地点编号": cast.defense_location,
        "防御地点名称": cast.defense_location_name,
        "攻方出发地点编号": attack_base,
        "攻方出发地点名称": facts.location(attack_base)["name"],
        "攻方出发基地": bases,
        "攻方平台": list(cast.attack_platforms),
        "攻方平台名称": [facts.platform(p)["name"] for p in cast.attack_platforms],
        "守方平台": list(cast.defender_platforms),
        "守方平台名称": [facts.platform(p)["name"] for p in cast.defender_platforms],
        "主攻威胁装备编号": main_threat["equip_id"],
        "主攻威胁装备名称": main_threat["name"],
        "主攻威胁类别": C.THREAT_CLASS_CN.get(
            str(main_threat["core_specs"].get("threat_class")), "未分类"),
        "观测哨位地点编号": cast.observation_location,
        "观测哨位地点名称": facts.location(cast.observation_location)["name"],
        "时间线": timeline(),
    }


def extra_platforms(facts: Facts, cast):
    """未直接参与本场景打击/拦截判定的配属平台。

    - 同出发基地的其他进攻平台：基地待命兵力；
    - 同防御地点的其他守方平台：阵地配属兵力。
    """
    base = facts.location_of(cast.main_attacker)
    standby_attackers = [p for p in facts.attackers_of(cast.attack_faction)
                         if facts.location_of(p) == base
                         and p not in cast.attack_platforms]
    attached_defenders = [p for p in sorted(facts.store.deployments)
                          if facts.store.deployments[p] == cast.defense_location
                          and p not in cast.defender_platforms]
    return standby_attackers, attached_defenders


def entities(facts: Facts, cast):
    """场景实体闭包：参演平台、全部挂载装备、全部涉及地点。

    除主攻/助攻平台与防守平台外，还纳入同一出发基地的全部进攻平台、
    同一防御地点的全部守方平台，使单个场景覆盖尽可能多的装备与地点。
    """
    standby_attackers, attached_defenders = extra_platforms(facts, cast)
    platforms = (list(cast.attack_platforms) + standby_attackers
                 + list(cast.defender_platforms) + attached_defenders)
    equip_ids = set()
    for pid in platforms:
        equip_ids.update(m["equip_id"] for m in facts.store.loadout(pid))
    locations = {cast.defense_location, cast.observation_location}
    locations.update(facts.location_of(pid) for pid in platforms)
    locations.update(cast.reference_locations)
    return platforms, sorted(equip_ids), sorted(locations)


def scenario_story(facts: Facts, cast) -> dict:
    """完整故事文本（写入 scenario.json，供人工审阅与 L1-L4 共享背景）。"""
    ctx = story_context(facts, cast)
    threat = facts.equipment(cast.main_threat_id)
    attackers = "、".join(facts.platform(p)["name"] for p in cast.attack_platforms)
    defenders = "、".join(facts.platform(p)["name"] for p in cast.defender_platforms)
    interceptors = sorted({m["equip_id"] for p in cast.defender_platforms
                           for m in facts.interceptors_of(p)})
    standby_attackers, attached_defenders = extra_platforms(facts, cast)
    roles = ["打击波次由%s执行" % attackers,
             "拦截方案判定由%s承担" % defenders]
    if standby_attackers:
        roles.append("%s等平台为同基地待命兵力，不承担本场景打击任务" %
                     "、".join(facts.platform(p)["name"] for p in standby_attackers))
    if attached_defenders:
        roles.append("%s等平台为同阵地配属兵力，不参与本场景拦截方案的选择" %
                     "、".join(facts.platform(p)["name"] for p in attached_defenders))
    return {
        "标题": "%s对%s的%s想定" % (ctx["攻方阵营"], ctx["防御地点名称"],
                                   cast.story_short),
        "背景": ("%s以%s为出发基地，组织%s实施%s，作战目标指向%s控制的%s；"
                 "守方在该地部署%s组织防御。"
                 "该地点是双方在该方向上的关键支撑点，得失直接影响后续行动。" %
                 (ctx["攻方阵营"], "与".join(ctx["攻方出发基地"]), attackers,
                  cast.story_short, ctx["守方阵营"], ctx["防御地点名称"], defenders)),
        "兵力分工": "；".join(roles) + "。",
        "兵力构成": ("攻方投入%s，主攻装备为%s（%s）；守方在%s部署%s，"
                     "共登记 %d 型拦截资源，由观测哨位%s提供目标指示。" %
                     (attackers, threat["name"], ctx["主攻威胁类别"],
                      ctx["防御地点名称"], defenders, len(interceptors),
                      ctx["观测哨位地点名称"])),
        "事件经过": ("T0 主攻平台发射%s，事件编号 %s，目标为守方主平台；"
                     "此后攻方按计划组织后续打击波次，各波次的发射平台、来袭装备"
                     "与交战距离在第四层各判定时点的题面条件中逐条给出。双方在四个"
                     "判定时点依次完成装备查证、部署核对、证据判断与拦截决策。" %
                     (threat["name"], "INC-%s" % cast.scenario_id)),
        "情报保障": ("观测哨位%s在两个批次内提交多条观测报告，报告方为 S-A、S-B、"
                     "S-C 三个独立来源；报告接收时间、来源可用状态与所属批次均记录"
                     "在观测公开数据中。" % ctx["观测哨位地点名称"]),
        "时间线": ctx["时间线"],
    }

