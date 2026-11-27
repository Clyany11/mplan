# -*- coding: utf-8 -*-
"""第二层：部署位置与装备（10 种任务族、动态 overlay 时点核查、双地点联合覆盖与全局严格去重）。"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Set, Tuple

from .. import config as C
from .. import records as R
from ..facts import Facts


def _apply_scene_overlays_to_loadouts(facts: Facts, pid: str, overlays: List[dict], as_of_s: int) -> List[dict]:
    from scenario_tool_l4 import ScenarioToolL4
    tool = ScenarioToolL4(facts.store, overlays=overlays)
    return tool.mysql_loadout_lookup(pid, as_of_s=as_of_s)


def _apply_scene_overlays_to_deployment(facts: Facts, pid: str, overlays: List[dict], as_of_s: int) -> str:
    from scenario_tool_l4 import ScenarioToolL4
    tool = ScenarioToolL4(facts.store, overlays=overlays)
    return tool.neo4j_deployment_lookup(pid, as_of_s=as_of_s)["location_id"]


def _platform_brief(facts: Facts, pid: str) -> dict:
    row = facts.platform(pid)
    return {
        "平台编号": row["platform_id"],
        "平台名称": row["name"],
        "阵营": C.FACTION_CN.get(row["faction"], row["faction"]),
        "域": C.DOMAIN_CN.get(row["domain"], row["domain"]),
        "平台类型": row["platform_type"],
    }


def _trace_item(tool: str, args: dict, as_of_s: int = 0) -> dict:
    return {"tool": tool, "args": args, "as_of_s": as_of_s, "status": "OK", "failure_reason": None}


def _site_platforms(facts: Facts, lid: str, overlays: List[dict], as_of_s: int) -> List[str]:
    from scenario_tool_l4 import ScenarioToolL4
    tool = ScenarioToolL4(facts.store, overlays=overlays)
    return [row["platform_id"] for row in tool.neo4j_location_platforms_lookup(lid, as_of_s=as_of_s)]


def _gen_deployment_distance(facts: Facts, cast, tid: str, attacker: str, defender: str, as_of_s: int, overlays: List[dict]):
    a_loc = _apply_scene_overlays_to_deployment(facts, attacker, overlays, as_of_s)
    d_loc = _apply_scene_overlays_to_deployment(facts, defender, overlays, as_of_s)
    dist = facts.distance_rounded(a_loc, d_loc)
    a_row, d_row = facts.platform(attacker), facts.platform(defender)
    ph = (cast.serial + 1) % 8
    t_prefix = f"截至T0+{as_of_s}秒，" if as_of_s > 0 else ""
    templates = [
        f"{t_prefix}请核对攻方平台{a_row['name']}（{attacker}）与守方平台{d_row['name']}（{defender}）的部署地点，并计算两地之间的直线距离（大圆距离，保留 1 位小数，公里）。",
        f"{t_prefix}确认{a_row['name']}（{attacker}）和{d_row['name']}（{defender}）当前分别部署在何处，并给出两部署地点间的大圆直线距离（公里，保留 1 位小数）。",
        f"{t_prefix}核查平台 {attacker}（{a_row['name']}）与 {defender}（{d_row['name']}）所在部署位置，求两地大圆距离（保留 1 位小数，单位公里）。",
        f"{t_prefix}面向本场景态势，请提供{a_row['name']}（{attacker}）与{d_row['name']}（{defender}）的部署地点信息及两地直线距离（保留 1 位小数，公里）。",
        f"{t_prefix}查明{a_row['name']}（{attacker}）同{d_row['name']}（{defender}）各自驻泊或部署的地点编号和名称，并测算两点间大圆距离（保留 1 位小数，公里）。",
        f"{t_prefix}就当前部署关系而言，平台 {attacker}（{a_row['name']}）与 {defender}（{d_row['name']}）分别位于哪两个地点？两地直线距离为多少公里（保留 1 位小数）？",
        f"{t_prefix}请梳理攻方{a_row['name']}（{attacker}）与守方{d_row['name']}（{defender}）的部署点位及二者之间的大圆直线距离（公里，保留 1 位小数）。",
        f"{t_prefix}比对{a_row['name']}（{attacker}）及{d_row['name']}（{defender}）的现行位置登记，列出所属地点并计算两地距离（保留 1 位小数，公里）。",
    ]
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
    steps = [
        {"step": 1, "stage": "deployment_lookup", "status": "COMPLETE",
         "action": "查询攻守双方的登记部署地点",
         "detail": {"attacker": {"platform_id": attacker, "location_id": a_loc},
                    "defender": {"platform_id": defender, "location_id": d_loc}}},
        {"step": 2, "stage": "great_circle_distance", "status": "COMPLETE",
         "action": "按两地点经纬度计算大圆距离并保留 1 位小数",
         "detail": {"from_location_id": a_loc, "to_location_id": d_loc, "distance_km": dist}},
    ]
    trace = [
        _trace_item("mysql.platform_lookup", {"platform_id": attacker}, as_of_s),
        _trace_item("mysql.platform_lookup", {"platform_id": defender}, as_of_s),
        _trace_item("neo4j.deployment_lookup", {"platform_id": attacker}, as_of_s),
        _trace_item("neo4j.deployment_lookup", {"platform_id": defender}, as_of_s),
    ]
    params = {"attacker_id": attacker, "defender_id": defender}
    q = R.question_row(cast.scenario_id, tid, 2, "部署位置与距离核查", as_of_s, templates[ph], R.TOOLS_L2, params)
    g = R.gold_row(
        cast.scenario_id, tid, 2, "部署位置与距离核查", answer,
        [f"neo4j.DEPLOYED_AT:{attacker}", f"neo4j.DEPLOYED_AT:{defender}",
         f"neo4j.Location:{a_loc}", f"neo4j.Location:{d_loc}"],
        [], ["mysql.platform_lookup", "neo4j.deployment_lookup"], as_of_s,
        reasoning_steps=steps, reference_tool_trace=trace,
    )
    return q, g


def _gen_shared_loadout(facts: Facts, cast, tid: str, pa: str, pb: str, as_of_s: int, overlays: List[dict]):
    la_rows = _apply_scene_overlays_to_loadouts(facts, pa, overlays, as_of_s)
    lb_rows = _apply_scene_overlays_to_loadouts(facts, pb, overlays, as_of_s)
    shared = sorted({m["equip_id"] for m in la_rows} & {m["equip_id"] for m in lb_rows})
    loc_a = _apply_scene_overlays_to_deployment(facts, pa, overlays, as_of_s)
    loc_b = _apply_scene_overlays_to_deployment(facts, pb, overlays, as_of_s)
    pa_name, pb_name = facts.platform(pa)["name"], facts.platform(pb)["name"]
    ph = (cast.serial + 2) % 8
    t_prefix = f"在T0+{as_of_s}秒时，" if as_of_s > 0 else ""
    templates = [
        f"{t_prefix}对比平台{pa_name}（{pa}）与{pb_name}（{pb}）的当前挂载，找出两者共有装备编号（去重升序）、共有型号数，并核查二者部署地点是否相同。",
        f"{t_prefix}请统计平台 {pa}（{pa_name}）与 {pb}（{pb_name}）挂载装备的交集清单（按编号升序去重）及交集数量，同时说明它们是否共址部署。",
        f"{t_prefix}核对{pa_name}（{pa}）和{pb_name}（{pb}）两平台：列出共同挂载的装备编号（升序）、共有型号数量，并判断是否在同一地点部署。",
        f"{t_prefix}面向平台 {pa} 与 {pb}，给出两者的挂载装备编号交集（去重、升序）、共有型号总数以及部署位置是否一致。",
        f"{t_prefix}查验{pa_name}（{pa}）同{pb_name}（{pb}）的武器挂载重合度：输出共同装备编号（升序去重）、交集型号计数及是否同地部署。",
        f"{t_prefix}针对 {pa}（{pa_name}）与 {pb}（{pb_name}）两个作战平台，比对各自当前挂载以提取交集编号（升序）和数量，并确认位置是否重合。",
        f"{t_prefix}请核对平台{pa_name}（{pa}）和{pb_name}（{pb}）之间共享挂载了哪些装备型号（按编号升序去重与计数），并判别二者是否同点驻守。",
        f"{t_prefix}对比 {pa} 与 {pb} 的现行在挂清单与部署坐标，整理共有装备编号升序列表、交集型号数以及是否处于同一地点。",
    ]
    answer = {
        "shared_equipment_ids": shared,
        "shared_type_count": len(shared),
        "same_deployment": loc_a == loc_b,
    }
    steps = [
        {"step": 1, "stage": "loadout_intersection", "status": "COMPLETE",
         "action": "分别查询两平台挂载并求装备编号交集",
         "detail": {"platform_a_id": pa, "platform_b_id": pb, "shared_equipment_ids": shared}},
        {"step": 2, "stage": "colocation_check", "status": "COMPLETE",
         "action": "核查两平台部署地点是否相同",
         "detail": {"location_a": loc_a, "location_b": loc_b, "same_deployment": loc_a == loc_b}},
    ]
    trace = [
        _trace_item("mysql.loadout_lookup", {"platform_id": pa}, as_of_s),
        _trace_item("mysql.loadout_lookup", {"platform_id": pb}, as_of_s),
        _trace_item("neo4j.deployment_lookup", {"platform_id": pa}, as_of_s),
        _trace_item("neo4j.deployment_lookup", {"platform_id": pb}, as_of_s),
    ]
    params = {"platform_a_id": pa, "platform_b_id": pb}
    q = R.question_row(cast.scenario_id, tid, 2, "双平台挂载交集与共址核查", as_of_s, templates[ph], R.TOOLS_L2, params)
    g = R.gold_row(
        cast.scenario_id, tid, 2, "双平台挂载交集与共址核查", answer,
        [f"mysql.platform_loadout:{pa}", f"mysql.platform_loadout:{pb}",
         f"neo4j.DEPLOYED_AT:{pa}", f"neo4j.DEPLOYED_AT:{pb}"],
        [], ["mysql.loadout_lookup", "neo4j.deployment_lookup"], as_of_s,
        reasoning_steps=steps, reference_tool_trace=trace,
    )
    return q, g


def _gen_site_summary(facts: Facts, cast, tid: str, lid: str, as_of_s: int, overlays: List[dict]):
    site = _site_platforms(facts, lid, overlays, as_of_s)
    totals = Counter()
    trace = [_trace_item("neo4j.location_platforms_lookup", {"location_id": lid}, as_of_s)]
    refs = []
    for pid in site:
        refs.append(f"neo4j.DEPLOYED_AT:{pid}")
        refs.append(f"mysql.platform_loadout:{pid}")
        trace.append(_trace_item("mysql.loadout_lookup", {"platform_id": pid}, as_of_s))
        for m in _apply_scene_overlays_to_loadouts(facts, pid, overlays, as_of_s):
            totals[m["equip_id"]] += m["quantity"]
            refs.append(f"mysql.equipment_catalog:{m['equip_id']}")
    loc_name = facts.location(lid)["name"]
    ph = (cast.serial + 3) % 8
    t_prefix = f"截至T0+{as_of_s}秒，" if as_of_s > 0 else ""
    templates = [
        f"{t_prefix}请汇总地点{loc_name}（{lid}）全部部署平台的挂载装备：同名装备数量跨平台合并累加，输出平台列表（升序）、各装备汇总数量（按编号升序）、去重型号数及总件数。",
        f"{t_prefix}核查地点 {lid}（{loc_name}）所有部署平台及其挂载总数，按装备编号合并统计各型号数量（平台与装备编号均升序），并给出型号数与总数量。",
        f"{t_prefix}统计{loc_name}（{lid}）防区的平台集合与全部武器装备总量，合并跨平台同型号装备数量（平台和装备均升序，型号数去重）。",
        f"{t_prefix}针对{loc_name}（{lid}），枚举全部部署平台并聚合其当前挂载装备数量，给出平台编号清单、去重型号统计（编号升序）及总数量。",
        f"{t_prefix}清点驻扎在{loc_name}（{lid}）的所有平台及当前装备储备，同一装备跨平台累加计数，按平台和装备编号升序输出汇总表、型号数及总量。",
        f"{t_prefix}请盘点地点 {lid}（{loc_name}）在位平台的武器挂载全景：列出升序平台编号、合并统计各装备数量（编号升序），并汇报独立型号数与备弹件数合计。",
        f"{t_prefix}核对{loc_name}（{lid}）节点上的全部驻防平台，合并汇总这些平台当前携带的各类装备件数（均按编号升序），给出型号去重数与总件数。",
        f"{t_prefix}就地点{loc_name}（{lid}）而言，当前部署了哪些平台（升序）？跨平台合并统计后各装备数量（编号升序）、型号种类数及总数量分别是多少？",
    ]
    answer = {
        "platform_ids": site,
        "equipment_totals": [{"equipment_id": eid, "quantity": qty} for eid, qty in sorted(totals.items())],
        "equipment_type_count": len(totals),
        "total_quantity": sum(totals.values()),
    }
    steps = [
        {"step": 1, "stage": "location_platforms", "status": "COMPLETE",
         "action": "枚举该地点当前部署的全部平台", "detail": {"location_id": lid, "platform_ids": site}},
        {"step": 2, "stage": "loadout_aggregation", "status": "COMPLETE",
         "action": "汇总跨平台各型号装备数量", "detail": {"equipment_type_count": len(totals), "total_quantity": sum(totals.values())}},
    ]
    params = {"location_id": lid}
    q = R.question_row(cast.scenario_id, tid, 2, "地点平台挂载汇总", as_of_s, templates[ph], R.TOOLS_L2, params)
    g = R.gold_row(
        cast.scenario_id, tid, 2, "地点平台挂载汇总", answer, refs, [],
        ["neo4j.location_platforms_lookup", "mysql.loadout_lookup"], as_of_s,
        reasoning_steps=steps, reference_tool_trace=trace,
    )
    return q, g


def _gen_site_env(facts: Facts, cast, tid: str, lid: str, as_of_s: int, overlays: List[dict]):
    site = _site_platforms(facts, lid, overlays, as_of_s)
    links = sorted(
        facts.store.zone_links(lid),
        key=lambda e: (e["rel_type"], e["from_location"], e["to_location"]),
    )
    env_rows = [
        {
            "关系类型": e["rel_type"],
            "起点地点编号": e["from_location"],
            "终点地点编号": e["to_location"],
            "说明": e.get("props", {}).get("reason", ""),
        }
        for e in links
    ]
    loc_name = facts.location(lid)["name"]
    ph = cast.serial % 8
    t_prefix = f"截至T0+{as_of_s}秒，" if as_of_s > 0 else ""
    templates = [
        f"{t_prefix}请核查地点{loc_name}（{lid}）的兵力部署及周边环境关系：列出该地点全部部署平台编号（升序）与涉及该地点的全部图环境约束边（关系类型、起止地点及说明）。",
        f"{t_prefix}针对{loc_name}（{lid}），查询当前驻守/部署平台清单（编号升序），并汇总与该地点相连的所有环境制约关系（如地形遮蔽、电磁压制、浅水区等）。",
        f"{t_prefix}核对地点 {lid}（{loc_name}）的部署平台集合及全部关联环境关系，输出平台编号升序列表、环境关系明细及环境关系总数。",
        f"{t_prefix}请整理{loc_name}（{lid}）的空间部署与环境约束情况，给出部署平台编号清单（升序）以及涉及 {lid} 的全部环境关系记录。",
        f"{t_prefix}查明{loc_name}（{lid}）节点目前的部署平台列表（编号升序），并排查关联该节点的全部环境约束关系（含关系类别、起终点编号与原因说明）及条目数。",
        f"{t_prefix}面向地点 {lid}（{loc_name}），请检视其驻守平台构成（编号升序）和全部直连环境限制记录（按关系类型与起止地点排序）及总记录数。",
        f"{t_prefix}请汇集{loc_name}（{lid}）区域的驻防平台编号（升序）以及涉及 {lid} 的所有空间环境关系详情和关系计数。",
        f"{t_prefix}评估地点{loc_name}（{lid}）的部署与环境限制：列出全部部署平台编号（升序），并逐条说明与该地相连的环境约束关系及数量。",
    ]
    answer = {
        "defense_location_id": lid,
        "defense_location_name": loc_name,
        "platform_ids": site,
        "environment_links": env_rows,
        "environment_link_count": len(env_rows),
    }
    steps = [
        {"step": 1, "stage": "location_platforms", "status": "COMPLETE",
         "action": "查询该地点部署的全部平台", "detail": {"location_id": lid, "platform_ids": site}},
        {"step": 2, "stage": "zone_link_lookup", "status": "COMPLETE",
         "action": "查询涉及该地点的所有 Neo4j 环境关系", "detail": {"environment_link_count": len(env_rows)}},
    ]
    trace = [
        _trace_item("neo4j.location_platforms_lookup", {"location_id": lid}, as_of_s),
        _trace_item("neo4j.zone_link_lookup", {"location_id": lid}, as_of_s),
    ]
    refs = [f"neo4j.DEPLOYED_AT:{pid}" for pid in site] + [f"neo4j.zone_links:{lid}"]
    params = {"location_id": lid}
    q = R.question_row(cast.scenario_id, tid, 2, "区域环境约束与部署核查", as_of_s, templates[ph], R.TOOLS_L2, params)
    g = R.gold_row(
        cast.scenario_id, tid, 2, "区域环境约束与部署核查", answer, refs, [],
        ["neo4j.location_platforms_lookup", "neo4j.zone_link_lookup"], as_of_s,
        reasoning_steps=steps, reference_tool_trace=trace,
    )
    return q, g


def _gen_site_interceptors(facts: Facts, cast, tid: str, lid: str, as_of_s: int, overlays: List[dict]):
    site = _site_platforms(facts, lid, overlays, as_of_s)
    rows, capable = [], []
    trace = [_trace_item("neo4j.location_platforms_lookup", {"location_id": lid}, as_of_s)]
    refs = []
    for pid in site:
        brief = _platform_brief(facts, pid)
        trace.append(_trace_item("mysql.platform_lookup", {"platform_id": pid}, as_of_s))
        trace.append(_trace_item("mysql.loadout_lookup", {"platform_id": pid}, as_of_s))
        refs.append(f"neo4j.DEPLOYED_AT:{pid}")
        refs.append(f"mysql.platform_loadout:{pid}")
        mounts = []
        for m in sorted(_apply_scene_overlays_to_loadouts(facts, pid, overlays, as_of_s), key=lambda x: x["equip_id"]):
            eq = facts.equipment(m["equip_id"])
            ic = eq["core_specs"].get("interceptor_class")
            if ic:
                trace.append(_trace_item("mysql.equipment_lookup", {"equip_id": eq["equip_id"]}, as_of_s))
                mounts.append({
                    "装备编号": eq["equip_id"],
                    "装备名称": eq["name"],
                    "拦截武器类别": C.INTERCEPTOR_CLASS_CN.get(str(ic), "未分类"),
                })
        if mounts:
            capable.append(pid)
        brief["拦截装备"] = mounts
        rows.append(brief)
    loc_name = facts.location(lid)["name"]
    ph = (cast.serial + 1) % 8
    t_prefix = f"截至T0+{as_of_s}秒，" if as_of_s > 0 else ""
    templates = [
        f"{t_prefix}请核对地点{loc_name}（{lid}）的部署情况：列出全部部署平台（编号、名称、阵营、域），并指出具备拦截能力的平台所携带的拦截装备（平台与装备均按编号升序）。",
        f"{t_prefix}查明{loc_name}（{lid}）驻防的全部平台信息，以及其中各防空反导平台当前携带的拦截装备编号与名称；平台和装备均按编号升序排列。",
        f"{t_prefix}面向地点 {lid}（{loc_name}），汇总部署平台清单（含编号、名称、阵营、域）和各平台拥有的拦截装备明细，全部按编号升序。",
        f"{t_prefix}核查{loc_name}（{lid}）防区的防空拦截配置：枚举该地所有平台并标注各具备拦截能力平台携带的拦截武器编号、名称与类别（均按编号升序）。",
        f"{t_prefix}清点{loc_name}（{lid}）防空节点的在位平台基本信息及拦截武器配备情况，列出具备拦截能力平台编号列表（平台与装备均升序）。",
        f"{t_prefix}针对地点 {lid}（{loc_name}），梳理全部部署平台属性（编号、名称、阵营、域、平台类型）及各自当前可动用的拦截装备清单（均按编号升序）。",
        f"{t_prefix}请统计驻守{loc_name}（{lid}）的所有平台详情，区分哪些平台载有拦截武器，并按平台和装备编号升序展示拦截配置与平台总数。",
        f"{t_prefix}核验{loc_name}（{lid}）当前防空部署态势：给出全量平台清单与对应拦截挂载细节，并列出有拦截能力平台的升序编号。",
    ]
    answer = {
        "防御地点编号": lid,
        "防御地点名称": loc_name,
        "部署平台清单": rows,
        "具备拦截能力的平台编号": capable,
        "部署平台数量": len(rows),
    }
    steps = [
        {"step": 1, "stage": "deployment_lookup", "status": "COMPLETE",
         "action": "列出该地点全部部署平台", "detail": {"location_id": lid, "platform_ids": site}},
        {"step": 2, "stage": "loadout_lookup", "status": "COMPLETE",
         "action": "逐平台查询挂载并识别拦截装备", "detail": {"capable_platform_ids": capable}},
    ]
    params = {"location_id": lid}
    q = R.question_row(cast.scenario_id, tid, 2, "地点平台与拦截装备清单", as_of_s, templates[ph], R.TOOLS_L2, params)
    g = R.gold_row(
        cast.scenario_id, tid, 2, "地点平台与拦截装备清单", answer, refs, [],
        ["mysql.platform_lookup", "mysql.loadout_lookup", "neo4j.location_platforms_lookup"], as_of_s,
        reasoning_steps=steps, reference_tool_trace=trace,
    )
    return q, g


def _gen_platform_loadout(facts: Facts, cast, tid: str, pid: str, as_of_s: int, overlays: List[dict]):
    row = facts.platform(pid)
    loc = _apply_scene_overlays_to_deployment(facts, pid, overlays, as_of_s)
    loadouts = sorted(_apply_scene_overlays_to_loadouts(facts, pid, overlays, as_of_s), key=lambda m: m["equip_id"])
    rows = []
    trace = [
        _trace_item("mysql.platform_lookup", {"platform_id": pid}, as_of_s),
        _trace_item("neo4j.deployment_lookup", {"platform_id": pid}, as_of_s),
        _trace_item("mysql.loadout_lookup", {"platform_id": pid}, as_of_s),
    ]
    for m in loadouts:
        eq = facts.equipment(m["equip_id"])
        trace.append(_trace_item("mysql.equipment_lookup", {"equip_id": eq["equip_id"]}, as_of_s))
        rows.append({
            "装备编号": eq["equip_id"],
            "装备名称": eq["name"],
            "数量": m["quantity"],
            "装备类别": eq["category"],
            "是否拦截资源": bool(eq["core_specs"].get("interceptor_class")),
        })
    ph = (cast.serial + 2) % 8
    t_prefix = f"截至T0+{as_of_s}秒，" if as_of_s > 0 else ""
    templates = [
        f"{t_prefix}请核对平台{row['name']}（{pid}）的当前挂载清单：列出全部挂载装备编号、名称、数量与类别，并标注是否为拦截资源（按编号升序）。",
        f"{t_prefix}查明{row['name']}（{pid}）的部署地点及其当前携带的所有装备（编号、名称、数量、类别及是否属拦截资源），清单按装备编号升序。",
        f"{t_prefix}针对平台 {pid}（{row['name']}），整理全部在挂武器装备详情并区分是否具备拦截能力，给出挂载种类数与拦截资源种类数（编号升序）。",
        f"{t_prefix}核查平台{row['name']}（{pid}）的武器挂载状态，逐项列出装备编号、名称、数量、类别与拦截属性标识，按装备编号升序输出。",
        f"{t_prefix}清点{row['name']}（{pid}）所在防区及其现行挂载明细（含装备编号、名称、数量、类别和拦截资源标识，编号升序），统计总挂载种类与拦截型号数。",
        f"{t_prefix}面向平台 {pid}（{row['name']}），汇报其当前驻扎地点和完整武器挂载列表（按装备编号升序），标明各型是否属于拦截资源。",
        f"{t_prefix}请调取{row['name']}（{pid}）的实时挂载编成：列出所属部署地点、按编号升序的各装备信息与数量，以及其中拦截装备的种数。",
        f"{t_prefix}盘点平台{row['name']}（{pid}）当前的部署节点和武器携带清单，按装备编号升序展示名称、数量、类别与拦截属性。",
    ]
    answer = {
        "平台编号": pid,
        "平台名称": row["name"],
        "部署地点编号": loc,
        "部署地点名称": facts.location(loc)["name"],
        "挂载清单": rows,
        "挂载装备总数": len(rows),
        "拦截资源数量": sum(1 for r in rows if r["是否拦截资源"]),
    }
    steps = [
        {"step": 1, "stage": "platform_lookup", "status": "COMPLETE",
         "action": "确认平台部署地点与当前挂载", "detail": {"platform_id": pid, "location_id": loc}},
        {"step": 2, "stage": "loadout_summary", "status": "COMPLETE",
         "action": "统计全部挂载并识别拦截资源数量",
         "detail": {"loadout_total": len(rows), "interceptor_total": answer["拦截资源数量"]}},
    ]
    refs = [f"mysql.platform_loadout:{pid}", f"neo4j.DEPLOYED_AT:{pid}"] + [
        f"mysql.equipment_catalog:{r['装备编号']}" for r in rows
    ]
    params = {"platform_id": pid}
    q = R.question_row(cast.scenario_id, tid, 2, "平台挂载清单核查", as_of_s, templates[ph], R.TOOLS_L2, params)
    g = R.gold_row(
        cast.scenario_id, tid, 2, "平台挂载清单核查", answer, refs, [],
        ["mysql.platform_lookup", "mysql.loadout_lookup", "mysql.equipment_lookup", "neo4j.deployment_lookup"],
        as_of_s, reasoning_steps=steps, reference_tool_trace=trace,
    )
    return q, g


def _gen_site_range_extremum(facts: Facts, cast, tid: str, lid: str, as_of_s: int, overlays: List[dict]):
    site = _site_platforms(facts, lid, overlays, as_of_s)
    eligible = []
    trace = [_trace_item("neo4j.location_platforms_lookup", {"location_id": lid}, as_of_s)]
    refs = []
    for pid in site:
        refs.append(f"neo4j.DEPLOYED_AT:{pid}")
        refs.append(f"mysql.platform_loadout:{pid}")
        trace.append(_trace_item("mysql.loadout_lookup", {"platform_id": pid}, as_of_s))
        for m in _apply_scene_overlays_to_loadouts(facts, pid, overlays, as_of_s):
            eq = facts.equipment(m["equip_id"])
            refs.append(f"mysql.equipment_catalog:{eq['equip_id']}")
            if eq["core_specs"].get("interceptor_class"):
                trace.append(_trace_item("mysql.equipment_lookup", {"equip_id": eq["equip_id"]}, as_of_s))
                eligible.append((pid, eq))
    high = max((eq["max_range_km"] for _, eq in eligible), default=None)
    winners = sorted((pid, eq["equip_id"]) for pid, eq in eligible if eq["max_range_km"] == high)
    loc_name = facts.location(lid)["name"]
    ph = (cast.serial + 3) % 8
    t_prefix = f"截至T0+{as_of_s}秒，" if as_of_s > 0 else ""
    templates = [
        f"{t_prefix}在地点{loc_name}（{lid}）全部部署平台挂载的拦截资源中，最大射程最远可达多少公里？请按平台编号、装备编号升序列出全部并列极值对（无结果射程记null）。",
        f"{t_prefix}核查{loc_name}（{lid}）所有平台当前搭载的拦截装备，找出最大射程最高值及对应的（平台编号，装备编号）组合（升序排列，无可用拦截资源则射程为null）。",
        f"{t_prefix}针对地点 {lid}（{loc_name}），统计跨平台全部拦截装备的最大射程极值，并按平台与装备编号升序列出所有达到该极值的平台—装备对。",
        f"{t_prefix}请查询{loc_name}（{lid}）部署的全部平台所挂拦截资源，确定其中最大射程的最大值与所有并列胜出的平台—装备编号对（升序）。",
        f"{t_prefix}评估地点{loc_name}（{lid}）的远界防空潜力：所有在场平台当前携带的拦截武器最大射程上限是多少？列出达到该极值的平台和装备组合（升序，空置记null）。",
        f"{t_prefix}盘点{loc_name}（{lid}）节点各在位平台的拦截装备射程极值，给出最高射程公里数与所有命中该数值的平台—装备编号对（按编号升序）。",
        f"{t_prefix}在{loc_name}（{lid}）防区的当前拦截兵器中，最远有效拦截射程可达多少公里？请按平台及装备编号升序反馈对应组合（无可用拦截武器记null）。",
        f"{t_prefix}面向 {lid}（{loc_name}），跨平台比选全部在挂拦截资源的最大射程，汇报极值公里数以及全部达标平台—装备编号对（升序）。",
    ]
    answer = {
        "maximum_range_km": high,
        "platform_equipment_pairs": [{"platform_id": pid, "equipment_id": eid} for pid, eid in winners],
    }
    steps = [
        {"step": 1, "stage": "location_platforms", "status": "COMPLETE",
         "action": "收集该地点所有平台及拦截挂载", "detail": {"location_id": lid, "platform_ids": site}},
        {"step": 2, "stage": "range_extremum", "status": "COMPLETE",
         "action": "计算拦截资源最大射程极值与并列平台装备对", "detail": answer},
    ]
    params = {"location_id": lid}
    q = R.question_row(cast.scenario_id, tid, 2, "地点拦截资源跨平台极值", as_of_s, templates[ph], R.TOOLS_L2, params)
    g = R.gold_row(
        cast.scenario_id, tid, 2, "地点拦截资源跨平台极值", answer, refs, [],
        ["neo4j.location_platforms_lookup", "mysql.loadout_lookup", "mysql.equipment_lookup"],
        as_of_s, reasoning_steps=steps, reference_tool_trace=trace,
    )
    return q, g


def _gen_site_class_stats(facts: Facts, cast, tid: str, lid: str, as_of_s: int, overlays: List[dict]):
    site = _site_platforms(facts, lid, overlays, as_of_s)
    groups = defaultdict(lambda: [set(), 0])
    trace = [_trace_item("neo4j.location_platforms_lookup", {"location_id": lid}, as_of_s)]
    refs = []
    for pid in site:
        refs.append(f"neo4j.DEPLOYED_AT:{pid}")
        refs.append(f"mysql.platform_loadout:{pid}")
        trace.append(_trace_item("mysql.loadout_lookup", {"platform_id": pid}, as_of_s))
        for m in _apply_scene_overlays_to_loadouts(facts, pid, overlays, as_of_s):
            eq = facts.equipment(m["equip_id"])
            refs.append(f"mysql.equipment_catalog:{eq['equip_id']}")
            cls = eq["core_specs"].get("interceptor_class")
            if cls:
                trace.append(_trace_item("mysql.equipment_lookup", {"equip_id": eq["equip_id"]}, as_of_s))
                groups[C.INTERCEPTOR_CLASS_CN[cls]][0].add(eq["equip_id"])
                groups[C.INTERCEPTOR_CLASS_CN[cls]][1] += m["quantity"]
    loc_name = facts.location(lid)["name"]
    ph = cast.serial % 8
    t_prefix = f"截至T0+{as_of_s}秒，" if as_of_s > 0 else ""
    templates = [
        f"{t_prefix}统计地点{loc_name}（{lid}）全部平台当前挂载的拦截资源，按拦截武器中文类别汇总去重型号数与跨平台总数量（排除非拦截资源，按类别名称升序）。",
        f"{t_prefix}请核查{loc_name}（{lid}）部署平台的拦截兵器分类构成：按拦截类别中文名升序给出各类别的去重型号数和总备弹数（忽略雷达等非拦截装备）。",
        f"{t_prefix}面向地点 {lid}（{loc_name}），汇总所有在场平台的拦截装备，按拦截资源中文类别（升序）统计独立型号数量及跨平台数量合计。",
        f"{t_prefix}帮我按拦截类别整理{loc_name}（{lid}）防区的当前拦截资源储备：排除非拦截挂载，输出各中文类别下的型号数与总数量（类别名升序）。",
        f"{t_prefix}查验{loc_name}（{lid}）各驻防平台的拦截武器结构：剔除非拦截装备后，按拦截中文类别升序统计每类去重型号数和总件数。",
        f"{t_prefix}请汇总地点 {lid}（{loc_name}）的防空反导类别储备，针对全部拦截装备按中文类别名称升序汇报型号种类及跨平台总量。",
        f"{t_prefix}统计{loc_name}（{lid}）区域目前可动用拦截装备的类别分布（忽略进攻弹药及预警雷达），按拦截类别中文名升序给出型号数与总数。",
        f"{t_prefix}就地点{loc_name}（{lid}）而言，请分类汇总现役部署平台所载拦截兵器：仅计入拦截类别，按类别名称升序列出型号计数与件数总和。",
    ]
    answer = {
        "class_statistics": [
            {"interceptor_class": cls, "equipment_type_count": len(ids), "total_quantity": qty}
            for cls, (ids, qty) in sorted(groups.items())
        ]
    }
    steps = [
        {"step": 1, "stage": "location_platforms", "status": "COMPLETE",
         "action": "枚举该地点全部部署平台并提取拦截装备", "detail": {"location_id": lid, "platform_ids": site}},
        {"step": 2, "stage": "class_aggregation", "status": "COMPLETE",
         "action": "按拦截类别统计去重型号数与总数量", "detail": answer},
    ]
    params = {"location_id": lid}
    q = R.question_row(cast.scenario_id, tid, 2, "地点拦截资源分类统计", as_of_s, templates[ph], R.TOOLS_L2, params)
    g = R.gold_row(
        cast.scenario_id, tid, 2, "地点拦截资源分类统计", answer, refs, [],
        ["neo4j.location_platforms_lookup", "mysql.loadout_lookup", "mysql.equipment_lookup"],
        as_of_s, reasoning_steps=steps, reference_tool_trace=trace,
    )
    return q, g


def _gen_dual_site_coverage(facts: Facts, cast, tid: str, loc_a: str, loc_b: str, as_of_s: int, overlays: List[dict]):
    plats_a = _site_platforms(facts, loc_a, overlays, as_of_s)
    plats_b = _site_platforms(facts, loc_b, overlays, as_of_s)
    dist = facts.distance_rounded(loc_a, loc_b)
    name_a, name_b = facts.location(loc_a)["name"], facts.location(loc_b)["name"]

    trace = [
        _trace_item("neo4j.location_platforms_lookup", {"location_id": loc_a}, as_of_s),
        _trace_item("neo4j.location_platforms_lookup", {"location_id": loc_b}, as_of_s),
    ]
    refs = []
    combined_inter_ids: Set[str] = set()
    total_qty = 0
    max_range: Optional[float] = None
    seen_eq: Set[str] = set()
    for pid in sorted(set(plats_a) | set(plats_b)):
        refs.append(f"neo4j.DEPLOYED_AT:{pid}")
        refs.append(f"mysql.platform_loadout:{pid}")
        trace.append(_trace_item("mysql.loadout_lookup", {"platform_id": pid}, as_of_s))
        for m in sorted(_apply_scene_overlays_to_loadouts(facts, pid, overlays, as_of_s), key=lambda x: x["equip_id"]):
            eq = facts.equipment(m["equip_id"])
            refs.append(f"mysql.equipment_catalog:{eq['equip_id']}")
            if eq["core_specs"].get("interceptor_class"):
                if eq["equip_id"] not in seen_eq:
                    seen_eq.add(eq["equip_id"])
                    trace.append(_trace_item("mysql.equipment_lookup", {"equip_id": eq["equip_id"]}, as_of_s))
                combined_inter_ids.add(eq["equip_id"])
                total_qty += m["quantity"]
                max_range = eq["max_range_km"] if max_range is None else max(max_range, eq["max_range_km"])

    sorted_inters = sorted(combined_inter_ids)
    ph = (cast.serial + 4) % 8
    t_prefix = f"截至T0+{as_of_s}秒，" if as_of_s > 0 else ""
    templates = [
        f"{t_prefix}请联合核查地点{name_a}（{loc_a}）与{name_b}（{loc_b}）的防空协同基础：计算两地大圆直线距离（保留 1 位小数，公里），分别列出两地部署平台编号（升序），并汇总两地合计具备的拦截装备编号并集（去重升序）、拦截型号数、拦截备弹总数量及最大拦截射程极值（无拦截资源记null）。",
        f"{t_prefix}针对{name_a}（{loc_a}）和{name_b}（{loc_b}）两个地点，测算两地间大圆距离（公里，保留 1 位小数），盘点各自驻守平台列表（升序），并合并统计两地所有平台当前拥有的拦截资源编号集合（去重升序）、型号种数、备弹总量与最高射程。",
        f"{t_prefix}核对地点 {loc_a}（{name_a}）与 {loc_b}（{name_b}）的双点联合防空能力：求两地大圆距离（保留 1 位小数，公里）、各地平台编号清单（升序），以及合集拦截装备编号（去重升序）、型号计数、拦截总件数和最大射程上限。",
        f"{t_prefix}面向{name_a}（{loc_a}）及{name_b}（{loc_b}）两处防区，请给出两地点直线距离（保留 1 位小数，公里）、各防区在位平台编号（升序），并联合聚合两地全部拦截装备的去重编号列表（升序）、型号总数、总备弹数和最远射程。",
        f"{t_prefix}请汇总{name_a}（{loc_a}）与{name_b}（{loc_b}）的联合防空覆盖参数：计算两地间公里级大圆距离（1 位小数），列明双方部署平台（升序），并统计两地联合可用拦截装备的并集编号（升序）、型号数、总备弹量与射程极值。",
        f"{t_prefix}评估地点 {loc_a}（{name_a}）同 {loc_b}（{name_b}）的联防资源底数：产出两地直线距离（保留 1 位小数，公里）、两地平台清单（升序）、去重拦截武器编号并集（升序）、类别外去重型号数、总数量以及最大射程极值。",
        f"{t_prefix}在{name_a}（{loc_a}）与{name_b}（{loc_b}）协同防御场景中，两地相距多少公里（大圆距离，保留 1 位小数）？两地分别驻防哪些平台（升序）？联合涵盖哪些拦截装备（去重升序）、共多少型号和总备弹数、最大拦截射程可达多少公里？",
        f"{t_prefix}请核验{name_a}（{loc_a}）及{name_b}（{loc_b}）两节点之间的空间间隔与防空资源并集，输出大圆距离（1 位小数，公里）、各自平台编号升序列表、联合拦截装备编号清单（去重升序）、型号数、总备弹量和最大射程极值。",
    ]
    answer = {
        "location_a_id": loc_a,
        "location_a_name": name_a,
        "location_b_id": loc_b,
        "location_b_name": name_b,
        "distance_km": dist,
        "location_a_platform_ids": plats_a,
        "location_b_platform_ids": plats_b,
        "combined_interceptor_ids": sorted_inters,
        "combined_interceptor_type_count": len(sorted_inters),
        "combined_interceptor_total_quantity": total_qty,
        "maximum_range_km": max_range,
    }
    steps = [
        {"step": 1, "stage": "dual_location_platforms", "status": "COMPLETE",
         "action": "分别查询两地点在判定时点的部署平台并计算两地大圆距离",
         "detail": {"location_a_id": loc_a, "location_b_id": loc_b, "distance_km": dist,
                    "location_a_platform_ids": plats_a, "location_b_platform_ids": plats_b}},
        {"step": 2, "stage": "combined_interceptor_coverage", "status": "COMPLETE",
         "action": "汇总两地全部部署平台上的拦截装备并集、备弹总量与最大射程极值",
         "detail": {"combined_interceptor_ids": sorted_inters,
                    "combined_interceptor_total_quantity": total_qty,
                    "maximum_range_km": max_range}},
    ]
    params = {"location_a_id": loc_a, "location_b_id": loc_b}
    q = R.question_row(cast.scenario_id, tid, 2, "双地点联合防空覆盖与距离核查", as_of_s, templates[ph], R.TOOLS_L2, params)
    g = R.gold_row(
        cast.scenario_id, tid, 2, "双地点联合防空覆盖与距离核查", answer, refs, [],
        ["neo4j.location_platforms_lookup", "mysql.loadout_lookup", "mysql.equipment_lookup"],
        as_of_s, reasoning_steps=steps, reference_tool_trace=trace,
    )
    return q, g


def _gen_temporal_delta(facts: Facts, cast, tid: str, pid: str, as_of_s: int, overlays: List[dict]):
    row = facts.platform(pid)
    loc_t0 = _apply_scene_overlays_to_deployment(facts, pid, overlays, 0)
    loc_cur = _apply_scene_overlays_to_deployment(facts, pid, overlays, as_of_s)
    m0 = {m["equip_id"]: m["quantity"] for m in _apply_scene_overlays_to_loadouts(facts, pid, overlays, 0)}
    mc = {m["equip_id"]: m["quantity"] for m in _apply_scene_overlays_to_loadouts(facts, pid, overlays, as_of_s)}

    removed = sorted(e for e in m0 if e not in mc)
    added = sorted(e for e in mc if e not in m0)
    qty_changes = [
        {"equipment_id": e, "before_quantity": m0.get(e, 0), "after_quantity": mc.get(e, 0)}
        for e in sorted(set(m0) | set(mc))
        if m0.get(e, 0) != mc.get(e, 0)
    ]
    dep_changed = (loc_t0 != loc_cur)
    any_change = bool(dep_changed or qty_changes)

    ph = (cast.serial + 5) % 8
    templates = [
        f"对比T0初始时刻与T0+{as_of_s}秒时点，核查平台{row['name']}（{pid}）的部署地点或武器挂载数量是否发生变化：分别给出基线和当前部署地点编号、被清空移出及新增加的装备编号（升序）、各装备数量变更明细及总体是否变更。",
        f"请追踪平台 {pid}（{row['name']}）从T0到T0+{as_of_s}秒的动态状态演变：判断部署地点与各型装备数量是否出现变化，列出变更前后部署地点、移出与新增装备编号（升序）和全部数量变化项（按装备编号升序）。",
        f"在T0+{as_of_s}秒时点回溯对比T0基线，确认{row['name']}（{pid}）是否发生移防或消耗/补给变更：汇报前后部署位置编号、减载与加挂装备编号、数量变动详情以及是否存在任意变动。",
        f"请核对{row['name']}（{pid}）在T0与T0+{as_of_s}秒两个时点的部署与挂载差异，明确部署是否变化、清零移除与新增的装备编号（升序），并逐型列出数量增减记录（编号升序）。",
        f"针对平台 {pid}（{row['name']}），对比演训起始时刻T0与截至T0+{as_of_s}秒的态势：是否发生位置迁移或备弹数调整？请输出两时点位置编号、增删装备列表（升序）、数量变更明细及变化标识。",
        f"查验{row['name']}（{pid}）在T0+{as_of_s}秒相对于T0时刻的部署与在挂状态差分：报告驻地是否变更及位置编号、移出装备和新增装备编号（升序）、数量前后对比和整体变更结论。",
        f"围绕{row['name']}（{pid}），开展T0至T0+{as_of_s}秒时序状态核查：对比两时点部署地点与武器挂载清单，列出移除/新增装备编号、数量变动列表（按编号升序）及是否发生变化。",
        f"请对比平台 {pid}（{row['name']}）于T0和T0+{as_of_s}秒的编制位置与带弹数：分别列明基线与当前部署地点编号、移除与补增装备编号（升序）、数量变动条目及是否出现变更。",
    ]
    answer = {
        "platform_id": pid,
        "platform_name": row["name"],
        "baseline_time_s": 0,
        "compare_time_s": as_of_s,
        "deployment_changed": dep_changed,
        "baseline_location_id": loc_t0,
        "current_location_id": loc_cur,
        "removed_equipment_ids": removed,
        "added_equipment_ids": added,
        "quantity_changes": qty_changes,
        "any_change": any_change,
    }
    steps = [
        {"step": 1, "stage": "baseline_snapshot", "status": "COMPLETE",
         "action": "查询平台在 T0 基准时刻的部署地点与挂载数量",
         "detail": {"platform_id": pid, "baseline_location_id": loc_t0, "baseline_loadout": m0}},
        {"step": 2, "stage": "current_snapshot", "status": "COMPLETE",
         "action": f"查询平台在 T0+{as_of_s} 秒的部署地点与挂载数量",
         "detail": {"platform_id": pid, "current_location_id": loc_cur, "current_loadout": mc}},
        {"step": 3, "stage": "delta_comparison", "status": "COMPLETE",
         "action": "比较两时点的部署地点差异与装备数量变化明细",
         "detail": {"deployment_changed": dep_changed, "removed_equipment_ids": removed,
                    "added_equipment_ids": added, "quantity_changes": qty_changes, "any_change": any_change}},
    ]
    trace = [
        _trace_item("mysql.platform_lookup", {"platform_id": pid}, as_of_s),
        _trace_item("neo4j.deployment_lookup", {"platform_id": pid}, 0),
        _trace_item("neo4j.deployment_lookup", {"platform_id": pid}, as_of_s),
        _trace_item("mysql.loadout_lookup", {"platform_id": pid}, 0),
        _trace_item("mysql.loadout_lookup", {"platform_id": pid}, as_of_s),
    ]
    refs = [
        f"neo4j.DEPLOYED_AT:{pid}",
        f"mysql.platform_loadout:{pid}",
    ] + [f"mysql.equipment_catalog:{e}" for e in sorted(set(m0) | set(mc))]
    params = {"platform_id": pid, "baseline_time_s": 0}
    q = R.question_row(cast.scenario_id, tid, 2, "时点前后部署与挂载变更核查", as_of_s, templates[ph], R.TOOLS_L2, params)
    g = R.gold_row(
        cast.scenario_id, tid, 2, "时点前后部署与挂载变更核查", answer, refs, [],
        ["mysql.platform_lookup", "neo4j.deployment_lookup", "mysql.loadout_lookup"],
        as_of_s, reasoning_steps=steps, reference_tool_trace=trace,
    )
    return q, g


def generate_with_dedup(facts: Facts, cast, overlays: List[dict],
                        used_sigs: Optional[Set[Tuple]] = None,
                        used_texts: Optional[Set[str]] = None,
                        used_params_no_t: Optional[Set[Tuple]] = None):
    """生成 2 道 L2 题，覆盖 10 种任务族，确保全局（签名与正文）严格零重复。"""
    seen_sigs = used_sigs if used_sigs is not None else set()
    seen_texts = used_texts if used_texts is not None else set()
    seen_no_t = used_params_no_t if used_params_no_t is not None else set()

    dyn_times = [ov["visible_at_s"] + 240 for ov in overlays] if overlays else []
    time_candidates = list(dict.fromkeys(dyn_times + [0, 3600, 4800, 6600, 8400]))
    nonzero_times = [t for t in time_candidates if t > 0]

    # 同阵营其余防御地点（支撑双地点联合防空覆盖与距离核查）
    same_faction_defs = [
        l for l in facts.defense_locations_of(cast.defense_faction)
        if l != cast.defense_location and (cast.split_subset == "test_ood" or l not in C.OOD_DEFENSE_LOCATIONS)
    ]
    loc_candidates = list(dict.fromkeys(
        [cast.defense_location]
        + [facts.location_of(p) for p in cast.attack_platforms]
        + [l for l in sorted(facts.defense_locations) if l not in C.OOD_DEFENSE_LOCATIONS]
    ))
    all_scene_plats = list(dict.fromkeys(cast.defender_platforms + cast.attack_platforms))
    overlay_plats = [ov["target_id"] for ov in overlays if ov.get("target_id") in facts.store.deployments]
    temporal_plats = list(dict.fromkeys(overlay_plats + all_scene_plats))

    def try_pick(slot_idx: int, tid: str):
        # Slot 1: 8 周期轮转 (dep_dist:100, shared:100, dual_site:100, site_summary:50, site_env:50)
        # Slot 2: 8 周期轮转 (plat_loadout:100, temporal_delta:100, dual_site:50, site_int:50, site_max:50, site_cls:50)
        if slot_idx == 1:
            slot_cycle = ["dep_dist", "shared", "dual_site", "dep_dist", "shared", "dual_site", "site_summary", "site_env"]
        else:
            slot_cycle = ["plat_loadout", "temporal_delta", "plat_loadout", "temporal_delta", "dual_site", "site_int", "site_max", "site_cls"]
        pos = (cast.serial - 1) % len(slot_cycle)
        primary = slot_cycle[pos]
        ordered_modes = [primary] + [m for m in dict.fromkeys(slot_cycle) if m != primary]

        def iter_candidates_for_mode(m: str):
            if m == "dep_dist":
                pairs = [(a, d) for a in cast.attack_platforms for d in cast.defender_platforms]
                start = cast.serial % len(pairs)
                ordered_pairs = [pairs[(start + off) % len(pairs)] for off in range(len(pairs))]
                for t in time_candidates:
                    for a, d in ordered_pairs:
                        yield _gen_deployment_distance(facts, cast, tid, a, d, t, overlays)
            elif m == "shared":
                pairs = [(all_scene_plats[i], all_scene_plats[j])
                         for i in range(len(all_scene_plats)) for j in range(i + 1, len(all_scene_plats))]
                start = cast.serial % max(len(pairs), 1)
                ordered_pairs = [pairs[(start + off) % len(pairs)] for off in range(len(pairs))]
                for t in time_candidates:
                    for pa, pb in ordered_pairs:
                        yield _gen_shared_loadout(facts, cast, tid, pa, pb, t, overlays)
            elif m == "dual_site":
                start = (cast.serial + slot_idx) % len(same_faction_defs)
                ordered_partners = [same_faction_defs[(start + off) % len(same_faction_defs)] for off in range(len(same_faction_defs))]
                for t in time_candidates:
                    for loc_b in ordered_partners:
                        yield _gen_dual_site_coverage(facts, cast, tid, cast.defense_location, loc_b, t, overlays)
            elif m == "temporal_delta":
                for pid in temporal_plats:
                    ov_times = [ov["visible_at_s"] + 240 for ov in overlays if ov.get("target_id") == pid]
                    t_order = list(dict.fromkeys(ov_times + nonzero_times))
                    for t in t_order:
                        yield _gen_temporal_delta(facts, cast, tid, pid, t, overlays)
            elif m == "plat_loadout":
                start = cast.serial % len(all_scene_plats)
                ordered_plats = [all_scene_plats[(start + off) % len(all_scene_plats)] for off in range(len(all_scene_plats))]
                for t in time_candidates:
                    for pid in ordered_plats:
                        yield _gen_platform_loadout(facts, cast, tid, pid, t, overlays)
            else:
                fn = {
                    "site_summary": _gen_site_summary,
                    "site_env": _gen_site_env,
                    "site_int": _gen_site_interceptors,
                    "site_max": _gen_site_range_extremum,
                    "site_cls": _gen_site_class_stats,
                }[m]
                for t in time_candidates:
                    for lid in loc_candidates:
                        if cast.split_subset != "test_ood" and lid in C.OOD_DEFENSE_LOCATIONS:
                            continue
                        if m == "site_env" and not facts.store.zone_links(lid):
                            continue
                        yield fn(facts, cast, tid, lid, t, overlays)

        # 当场景有真实 overlay 且本题型为 temporal_delta 时，优先确保命中有变更的平台
        if primary == "temporal_delta" and overlay_plats:
            for q, g in iter_candidates_for_mode("temporal_delta"):
                if q["task_parameters"]["platform_id"] not in overlay_plats:
                    continue
                sig_no_t = (q["题型"], json.dumps(q["task_parameters"], sort_keys=True))
                sig = (q["题型"], json.dumps(q["task_parameters"], sort_keys=True), q["时点秒"])
                if sig not in seen_sigs and q["题目"] not in seen_texts and g["答案"]["any_change"]:
                    return q, g, sig, sig_no_t
        # 第一轮优先：尽量保证忽略时间点后的 (题型, task_parameters) 也全局不重复
        for m in ordered_modes:
            for q, g in iter_candidates_for_mode(m):
                sig_no_t = (q["题型"], json.dumps(q["task_parameters"], sort_keys=True))
                sig = (q["题型"], json.dumps(q["task_parameters"], sort_keys=True), q["时点秒"])
                if sig_no_t not in seen_no_t and sig not in seen_sigs and q["题目"] not in seen_texts:
                    return q, g, sig, sig_no_t
        # 第二轮兜底：仅要求包含时点秒的完整签名与题面文本不重复
        for m in ordered_modes:
            for q, g in iter_candidates_for_mode(m):
                sig_no_t = (q["题型"], json.dumps(q["task_parameters"], sort_keys=True))
                sig = (q["题型"], json.dumps(q["task_parameters"], sort_keys=True), q["时点秒"])
                if sig not in seen_sigs and q["题目"] not in seen_texts:
                    return q, g, sig, sig_no_t
        raise RuntimeError(f"{cast.scenario_id} L2_{slot_idx:02d} 无法生成不重复题目")

    out = []
    for slot_idx in (1, 2):
        tid = R.task_id(cast.scenario_id, 2, slot_idx)
        q, g, sig, sig_no_t = try_pick(slot_idx, tid)
        seen_sigs.add(sig)
        seen_texts.add(q["题目"])
        seen_no_t.add(sig_no_t)
        out.append((q, g))
    return out


def generate(facts: Facts, cast):
    return generate_with_dedup(facts, cast, overlays=[])
