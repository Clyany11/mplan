# -*- coding: utf-8 -*-
"""第二层：部署位置与装备（部署地点、地点间距离、地点平台清单、平台挂载）。

两题共用同一批参演平台与同一防御地点，与第一层、第三层、第四层同源。
"""
from __future__ import annotations

from typing import List

from .. import config as C
from .. import records as R
from ..facts import Facts


def _platform_brief(facts: Facts, pid: str) -> dict:
    row = facts.platform(pid)
    return {
        "平台编号": row["platform_id"],
        "平台名称": row["name"],
        "阵营": C.FACTION_CN.get(row["faction"], row["faction"]),
        "域": C.DOMAIN_CN.get(row["domain"], row["domain"]),
        "平台类型": row["platform_type"],
    }


def _deployment_task(facts: Facts, cast):
    attacker, defender = cast.main_attacker, cast.defender_main
    a_loc, d_loc = facts.location_of(attacker), facts.location_of(defender)
    dist = facts.distance_rounded(a_loc, d_loc)
    a_row, d_row = facts.platform(attacker), facts.platform(defender)
    text = ("请核对攻方平台%s（%s）与守方平台%s（%s）的登记部署地点，"
            "并给出两地之间的直线距离（大圆距离，保留 1 位小数，单位：公里）。"
            % (a_row["name"], attacker, d_row["name"], defender))
    answer = {
        "攻方平台编号": attacker,
        "攻方平台名称": a_row["name"],
        "攻方部署地点编号": a_loc,
        "攻方部署地点名称": facts.location(a_loc)["name"],
        "守方平台编号": defender,
        "守方平台名称": d_row["name"],
        "守方部署地点编号": d_loc,
        "守方部署地点名称": facts.location(d_loc)["name"],
        "两地直线距离公里": dist,
    }
    tid = R.task_id(cast.scenario_id, 2, 1)
    steps = [
        {"step": 1, "stage": "deployment_lookup", "status": "COMPLETE",
         "action": "查询攻守双方的登记部署地点",
         "detail": {"attacker": {"platform_id": attacker, "location_id": a_loc,
                                 "location_name": facts.location(a_loc)["name"]},
                    "defender": {"platform_id": defender, "location_id": d_loc,
                                 "location_name": facts.location(d_loc)["name"]}}},
        {"step": 2, "stage": "great_circle_distance", "status": "COMPLETE",
         "action": "按两地点经纬度计算大圆距离并保留 1 位小数",
         "detail": {"from_location_id": a_loc, "to_location_id": d_loc,
                    "distance_km": dist}},
    ]
    q = R.question_row(cast.scenario_id, tid, 2, "部署位置与距离核查", 0, text, R.TOOLS_L2,
                       {"attacker_id": attacker, "defender_id": defender})
    g = R.gold_row(cast.scenario_id, tid, 2, "部署位置与距离核查", answer,
                   ["neo4j.DEPLOYED_AT:%s" % attacker,
                    "neo4j.DEPLOYED_AT:%s" % defender,
                    "neo4j.Location:%s" % a_loc,
                    "neo4j.Location:%s" % d_loc],
                   [], ["mysql.platform_lookup", "neo4j.deployment_lookup"], 0,
                   reasoning_steps=steps)
    return q, g


def _defense_site_task(facts: Facts, cast):
    lid = cast.defense_location
    rows: List[dict] = []
    capable: List[str] = []
    site_platforms = sorted(pid for pid, loc in facts.store.deployments.items() if loc == lid)
    for pid in site_platforms:
        brief = _platform_brief(facts, pid)
        mounts = []
        for equip in sorted(facts.store.defense_loadout(pid), key=lambda e: e["equip_id"]):
            mounts.append({
                "装备编号": equip["equip_id"],
                "装备名称": equip["name"],
                "拦截武器类别": C.INTERCEPTOR_CLASS_CN.get(
                    str(equip["core_specs"].get("interceptor_class")), "未分类"),
            })
        if mounts:
            capable.append(pid)
        brief["拦截装备"] = mounts
        rows.append(brief)
    text = ("请核对主防御地点%s（%s）的部署情况：列出该地点全部部署平台"
            "（编号、名称、阵营、域），并指出其中具备拦截能力的平台各自携带的拦截装备编号与名称；平台与装备均按编号升序。"
            % (cast.defense_location_name, lid))
    answer = {
        "防御地点编号": lid,
        "防御地点名称": cast.defense_location_name,
        "部署平台清单": rows,
        "具备拦截能力的平台编号": capable,
        "部署平台数量": len(rows),
    }
    tid = R.task_id(cast.scenario_id, 2, 2)
    steps = [
        {"step": 1, "stage": "deployment_lookup", "status": "COMPLETE",
         "action": "列出该地点全部部署平台",
         "detail": {"location_id": lid, "platform_ids": site_platforms}},
        {"step": 2, "stage": "loadout_lookup", "status": "COMPLETE",
         "action": "逐平台查询挂载并识别拦截装备",
         "detail": {"loadout": [{"platform_id": r["平台编号"],
                                 "interceptor_equipment_ids": [m["装备编号"] for m in r["拦截装备"]]}
                                for r in rows]}},
        {"step": 3, "stage": "capability_summary", "status": "COMPLETE",
         "action": "汇总部署平台数量与具备拦截能力的平台",
         "detail": {"platform_count": len(rows), "capable_platform_ids": capable}},
    ]
    q = R.question_row(cast.scenario_id, tid, 2, "地点平台与拦截装备清单", 0, text, R.TOOLS_L2,
                       {"location_id": lid})
    refs = ["neo4j.DEPLOYED_AT:%s" % pid for pid in site_platforms]
    refs += ["mysql.platform_loadout:%s" % pid for pid in site_platforms]
    g = R.gold_row(cast.scenario_id, tid, 2, "地点平台与拦截装备清单", answer,
                   refs, [], ["mysql.platform_lookup", "mysql.loadout_lookup",
                              "neo4j.deployment_lookup"], 0,
                   reasoning_steps=steps)
    return q, g


def _loadout_task(facts: Facts, cast):
    pid = cast.defender_main
    row = facts.platform(pid)
    loc = facts.location_of(pid)
    rows: List[dict] = []
    for equip in sorted(facts.store.loadout_equipment(pid), key=lambda e: e["equip_id"]):
        rows.append({
            "装备编号": equip["equip_id"],
            "装备名称": equip["name"],
            "数量": equip["quantity"],
            "装备类别": equip["category"],
            "是否拦截资源": bool(equip["core_specs"].get("interceptor_class")),
        })
    text = ("请核对守方主平台%s（%s）的挂载清单：列出全部挂载装备的编号、名称、数量与装备类别，"
            "并标注每一件装备是否为拦截资源；挂载清单按装备编号升序。"
            % (row["name"], pid))
    answer = {
        "平台编号": pid,
        "平台名称": row["name"],
        "部署地点编号": loc,
        "部署地点名称": facts.location(loc)["name"],
        "挂载清单": rows,
        "挂载装备总数": len(rows),
        "拦截资源数量": sum(1 for r in rows if r["是否拦截资源"]),
    }
    tid = R.task_id(cast.scenario_id, 2, 2)
    steps = [
        {"step": 1, "stage": "platform_lookup", "status": "COMPLETE",
         "action": "确认平台登记部署地点",
         "detail": {"platform_id": pid, "location_id": loc}},
        {"step": 2, "stage": "loadout_lookup", "status": "COMPLETE",
         "action": "列出全部挂载并判定是否为拦截资源",
         "detail": {"loadout": [{"equipment_id": r["装备编号"],
                                 "quantity": r["数量"],
                                 "is_interceptor": r["是否拦截资源"]} for r in rows]}},
        {"step": 3, "stage": "loadout_summary", "status": "COMPLETE",
         "action": "汇总挂载装备总数与拦截资源数量",
         "detail": {"loadout_total": len(rows),
                    "interceptor_total": sum(1 for r in rows if r["是否拦截资源"])}},
    ]
    q = R.question_row(cast.scenario_id, tid, 2, "平台挂载清单核查", 0, text, R.TOOLS_L2,
                       {"platform_id": pid})
    g = R.gold_row(cast.scenario_id, tid, 2, "平台挂载清单核查", answer,
                   ["mysql.platform_loadout:%s" % pid,
                    "neo4j.DEPLOYED_AT:%s" % pid]
                   + ["mysql.equipment_catalog:%s" % r["装备编号"] for r in rows],
                   [], ["mysql.platform_lookup", "mysql.loadout_lookup",
                        "mysql.equipment_lookup"], 0,
                   reasoning_steps=steps)
    return q, g


def generate(facts: Facts, cast):
    first = _deployment_task(facts, cast)
    second = (_defense_site_task if cast.serial % 2 == 1 else _loadout_task)(
        facts, cast)
    return [first, second]
