# -*- coding: utf-8 -*-
"""第一层：装备查询（性能查证、射程筛选、极值差值、多属性筛选，带全局去重与完整工具轨迹）。"""
from __future__ import annotations

from itertools import combinations
from typing import List, Optional, Set, Tuple

from .. import config as C
from .. import records as R
from ..facts import Facts


def _pool(facts: Facts, cast) -> List[str]:
    ids: List[str] = []
    for pid in cast.attack_platforms:
        ids.extend(m["equip_id"] for m in facts.threats_of(pid))
    for pid in cast.defender_platforms:
        ids.extend(m["equip_id"] for m in facts.store.loadout(pid))
    return sorted(set(ids))


def pick_unique_triplet(facts: Facts, cast, mode: int,
                        used_sigs: Optional[Set[Tuple]] = None) -> List[dict]:
    """从场景装备池（不足时扩至全局目录）挑选不与已有题面重复的 3 型装备。"""
    pool_ids = _pool(facts, cast)
    rows = [facts.equipment(eid) for eid in pool_ids]
    rows.sort(key=lambda r: (r["max_range_km"], r["equip_id"]))

    candidates = list(combinations(rows, 3))
    start = (cast.serial * 7 + mode * 13) % max(len(candidates), 1)
    # 优先选射程各不相同的三元组
    ordered_cands = []
    for off in range(len(candidates)):
        trip = candidates[(start + off) % len(candidates)]
        if len({r["max_range_km"] for r in trip}) == 3:
            ordered_cands.append(trip)
    for off in range(len(candidates)):
        trip = candidates[(start + off) % len(candidates)]
        if len({r["max_range_km"] for r in trip}) < 3:
            ordered_cands.append(trip)

    for trip in ordered_cands:
        ids_sorted = tuple(sorted(r["equip_id"] for r in trip))
        sig = (mode, ids_sorted)
        if used_sigs is None or sig not in used_sigs:
            if used_sigs is not None:
                used_sigs.add(sig)
            return list(trip)

    # 兜底：使用全局装备目录保证绝对无重复
    all_rows = sorted(facts.store.equipment_catalog.values(), key=lambda r: r["equip_id"])
    n = len(all_rows)
    for step in range(n * 5):
        i = (cast.serial * 11 + step) % n
        j = (i + 17 + step // n) % n
        k = (i + 53 + (step // n) * 3) % n
        if len({i, j, k}) < 3:
            continue
        trip = (all_rows[i], all_rows[j], all_rows[k])
        sig = (mode, tuple(sorted(r["equip_id"] for r in trip)))
        if used_sigs is None or sig not in used_sigs:
            if used_sigs is not None:
                used_sigs.add(sig)
            return list(trip)
    raise RuntimeError(f"{cast.scenario_id}: 无法生成唯一的 L1 装备三元组")


def build_l1_question_and_gold(facts: Facts, cast, mode: int, picked: List[dict]):
    names = "、".join(r["name"] for r in picked)
    ids = [r["equip_id"] for r in picked]
    tid = R.task_id(cast.scenario_id, 1, 1)
    refs = ["mysql.equipment_catalog:" + eid for eid in ids]
    trace = [
        {
            "tool": "mysql.equipment_lookup",
            "args": {"equip_id": eid},
            "as_of_s": 0,
            "status": "OK",
            "failure_reason": None,
        }
        for eid in ids
    ]
    ph_idx = (cast.serial + mode) % 8

    if mode == 0:
        kind = "装备性能查询"
        ranked = sorted(picked, key=lambda r: (-r["max_range_km"], r["equip_id"]))
        detail = []
        for rank, row in enumerate(ranked, start=1):
            speed = row["core_specs"].get("speed_mach")
            detail.append({
                "排名": rank,
                "装备编号": row["equip_id"],
                "装备名称": row["name"],
                "最大射程公里": row["max_range_km"],
                "速度马赫": speed if speed is not None else "未登记",
            })
        fastest = sorted(
            (r for r in picked if r["core_specs"].get("speed_mach") is not None),
            key=lambda r: (-float(r["core_specs"]["speed_mach"]), r["equip_id"]),
        )
        top = ranked[0]
        templates = [
            f"请核对“{names}”三型装备的登记性能：按最大射程从高到低排序（射程相同按编号升序），列出各自最大射程（公里）与速度（马赫），并指出射程最远和速度最快者（速度缺失不参与比较，并列取编号升序首项）。",
            f"针对装备“{names}”，请整理它们的最大射程与登记速度对比清单（按射程降序、编号升序排列），并明确射程最大和速度最快的型号；若速度未登记则不参与速度比较，并列按编号升序取首项。",
            f"请汇总“{names}”的射程与速度参数：按最大射程降序（同值按编号升序）排序，给出各装备射程与马赫数，并指明射程极值与速度极值装备（缺失速度忽略，极值并列取编号最小者）。",
            f"帮我比对“{names}”三型装备的性能登记数据，输出按最大射程从大到小（同射程按编号升序）的排序结果，以及射程最远、登记速度最快的装备（速度空缺不计入速度极值，并列取编号升序首项）。",
            f"面对“{names}”三型待查装备，请按最大射程降序（同射程按编号升序）编排性能表，并标出射程最远型号与速度最快型号（未登记速度不参与极值比较，并列取编号最小者）。",
            f"请调取“{names}”的射程及马赫数登记参数，完成从远到近排序（同射程按编号升序），同时确定最大射程和最高速度对应的装备（缺失速度剔除，并列取编号升序首位）。",
            f"关于装备“{names}”，需要一份按最大射程由高至低（相同射程按编号升序）排列的性能核对结果，并点明射程居首与速度居首的装备（速度为空不计，并列选编号升序首个）。",
            f"查验“{names}”三型装备的基础性能：依最大射程降序（射程一致则按编号升序）给出各自射程（公里）和速度（马赫），再指出射程极值与速度极值（缺速度者跳过，同值按编号升序取首）。",
        ]
        text = templates[ph_idx]
        answer = {
            "装备排序": detail,
            "射程最大装备编号": top["equip_id"],
            "射程最大装备名称": top["name"],
            "射程最大公里": top["max_range_km"],
            "速度最快装备编号": fastest[0]["equip_id"] if fastest else None,
            "速度最快装备名称": fastest[0]["name"] if fastest else None,
            "速度最快马赫": float(fastest[0]["core_specs"]["speed_mach"]) if fastest else None,
        }
        params = {"equipment_ids": ids}
        steps = [
            {"step": 1, "stage": "equipment_lookup", "status": "COMPLETE",
             "action": "查询三型候选装备的最大射程与速度参数",
             "detail": {"equipment_ids": ids}},
            {"step": 2, "stage": "performance_ranking", "status": "COMPLETE",
             "action": "按最大射程降序、装备编号升序排序",
             "detail": {"ranking": detail}},
            {"step": 3, "stage": "extremum_selection", "status": "COMPLETE",
             "action": "取射程最大与登记速度最快的装备，速度缺失不参与比较",
             "detail": {"max_range_equipment_id": top["equip_id"],
                        "fastest_equipment_id": fastest[0]["equip_id"] if fastest else None,
                        "excluded_missing_speed": [r["equip_id"] for r in picked
                                                   if r["core_specs"].get("speed_mach") is None]}},
        ]
    elif mode == 1:
        kind = "装备射程条件筛选"
        threshold = sorted(r["max_range_km"] for r in picked)[1]
        filtered = sorted(r["equip_id"] for r in picked if r["max_range_km"] >= threshold)
        templates = [
            f"在“{names}”中，有哪些装备的最大射程达到或超过 {threshold:g} 公里？请按装备编号升序列出并给出总数。",
            f"请筛选“{names}”里最大射程大于等于 {threshold:g} 公里的装备，返回符合条件的装备编号（升序）及数量。",
            f"核查“{names}”的射程指标，统计最大射程不低于 {threshold:g} 公里的装备数量，并按编号升序列出清单。",
            f"从“{names}”里找出最大射程 >= {threshold:g} 公里的型号，按编号升序给出装备编号列表和匹配计数。",
            f"面对“{names}”三型装备，若以最大射程 {threshold:g} 公里为下限，请列举达标装备编号（升序）并统计件数。",
            f"请核验“{names}”中最大射程满足不小于 {threshold:g} 公里要求的型号，按编号升序整理列表及总数。",
            f"评估“{names}”的射程覆盖能力，筛出最大射程至少为 {threshold:g} 公里的装备编号（升序排列）并计数。",
            f"针对“{names}”，查明其中登记最大射程在 {threshold:g} 公里及以上的型号，返回升序编号清单与匹配总数。",
        ]
        text = templates[ph_idx]
        answer = {"matching_equipment_ids": filtered, "matching_count": len(filtered)}
        params = {"equipment_ids": ids, "range_threshold_km": threshold}
        steps = [
            {"step": 1, "stage": "equipment_lookup", "status": "COMPLETE",
             "action": "读取目标装备的登记最大射程",
             "detail": {"equipment_ids": ids, "ranges": {r["equip_id"]: r["max_range_km"] for r in picked}}},
            {"step": 2, "stage": "range_threshold_filter", "status": "COMPLETE",
             "action": f"筛选最大射程 >= {threshold:g} 公里的装备并按编号升序排列",
             "detail": {"range_threshold_km": threshold, "matching_equipment_ids": filtered}},
            {"step": 3, "stage": "count_and_sort", "status": "COMPLETE",
             "action": "统计满足射程条件的装备数量",
             "detail": {"matching_count": len(filtered)}},
        ]
    elif mode == 2:
        kind = "装备极值与差值比较"
        low = min(r["max_range_km"] for r in picked)
        high = max(r["max_range_km"] for r in picked)
        max_ids = sorted(r["equip_id"] for r in picked if r["max_range_km"] == high)
        min_ids = sorted(r["equip_id"] for r in picked if r["max_range_km"] == low)
        spread = round(high - low, 6)
        templates = [
            f"对比“{names}”的登记最大射程，计算最长与最短射程之间的差值（公里，保留6位小数），并列出两端的全部装备编号。",
            f"请评估“{names}”三型装备的最大射程极差（最大值减最小值，单位公里，保留6位小数），同时给出射程最大和最小对应的装备编号列表。",
            f"针对“{names}”，求出它们最大射程的极值差（公里，保留6位小数），并分别列出达到最高射程与最低射程的装备编号。",
            f"核对“{names}”的最大射程分布，给出最大射程与最小射程之差（保留6位小数，公里）以及两端对应的全部装备编号。",
            f"就“{names}”的登记射程范围而言，最远与最近射程相差多少公里（保留6位小数）？请一并列出最大和最小射程端的所有装备编号。",
            f"请对比“{names}”的最大射程上下界，计算极差值（公里，保留6位小数）并给出极高值和极低值各自对应的装备编号集合。",
            f"围绕“{names}”三型装备的最大射程数据，测算极差（保留6位小数，公里），并列明射程居首与居末的全部装备编号。",
            f"查验“{names}”的射程跨度：算出最大射程与最小射程差值（公里，保留6位小数），同时返回取得最大值和最小值的装备编号清单。",
        ]
        text = templates[ph_idx]
        answer = {
            "range_spread_km": spread,
            "maximum_range_ids": max_ids,
            "minimum_range_ids": min_ids,
        }
        params = {"equipment_ids": ids}
        steps = [
            {"step": 1, "stage": "equipment_lookup", "status": "COMPLETE",
             "action": "获取各装备登记最大射程",
             "detail": {"equipment_ids": ids, "ranges": {r["equip_id"]: r["max_range_km"] for r in picked}}},
            {"step": 2, "stage": "range_extremum_scan", "status": "COMPLETE",
             "action": "确定射程最大值与最小值对应的全部装备编号",
             "detail": {"high_km": high, "low_km": low, "maximum_range_ids": max_ids, "minimum_range_ids": min_ids}},
            {"step": 3, "stage": "spread_calculation", "status": "COMPLETE",
             "action": "计算最大射程极差并保留6位小数",
             "detail": {"range_spread_km": spread}},
        ]
    else:
        kind = "装备多属性条件比较"
        threshold = sorted(r["max_range_km"] for r in picked)[1]
        eligible = [
            r for r in picked
            if r["max_range_km"] >= threshold and r["core_specs"].get("speed_mach") is not None
        ]
        speed = max((float(r["core_specs"]["speed_mach"]) for r in eligible), default=None)
        fastest_ids = sorted(
            r["equip_id"] for r in eligible
            if float(r["core_specs"]["speed_mach"]) == speed
        ) if speed is not None else []
        templates = [
            f"在“{names}”中，先限定最大射程不低于 {threshold:g} 公里，再从达标装备里找出登记速度最快的全部型号（速度缺失者排除；无达标者则列表为空、速度为null）。",
            f"请对“{names}”做两级筛选：首先保留最大射程 >= {threshold:g} 公里的装备，然后从中找出速度最快的所有装备编号及马赫数；缺速度记录的装备不参与，无结果时编号列表为空且速度记null。",
            f"针对“{names}”，筛选出最大射程大于等于 {threshold:g} 公里且速度最快的全部装备（排除无速度登记的型号；若无合格项返回空列表与null速度）。",
            f"核对“{names}”，在满足最大射程 >= {threshold:g} 公里的前提下，确定登记飞行速度最快的全部装备编号与速度值（马赫）；未登记速度者跳过，无满足项返回空列表和null。",
            f"围绕“{names}”进行双条件比选：要求最大射程至少 {threshold:g} 公里且具备有效速度记录，找出其中马赫数最高的所有装备编号与对应速度（无符合者列表留空、速度为null）。",
            f"请从“{names}”中先过滤出最大射程达到 {threshold:g} 公里及以上的装备，再挑出登记速度居首的全部型号（缺失速度不参选，空集时列表为空且速度记为null）。",
            f"面向“{names}”，先按最大射程 >= {threshold:g} 公里设限，再在合格且有速度登记的型号里取速度最快者（列全部并列编号与马赫数；若无合格项返回空列表和null）。",
            f"综合评估“{names}”的射程与速度：限定最大射程不小于 {threshold:g} 公里且有明确速度记录，给出其中飞行速度最快的装备编号（升序）与速度数值（无合格者返回空列表与null）。",
        ]
        text = templates[ph_idx]
        answer = {"fastest_eligible_ids": fastest_ids, "fastest_speed_mach": speed}
        params = {"equipment_ids": ids, "range_threshold_km": threshold}
        steps = [
            {"step": 1, "stage": "equipment_lookup", "status": "COMPLETE",
             "action": "获取候选装备的射程与速度属性",
             "detail": {"equipment_ids": ids}},
            {"step": 2, "stage": "range_threshold_filter", "status": "COMPLETE",
             "action": f"保留最大射程 >= {threshold:g} 公里且速度已登记的装备",
             "detail": {"range_threshold_km": threshold, "eligible_ids": sorted(r["equip_id"] for r in eligible)}},
            {"step": 3, "stage": "speed_extremum_selection", "status": "COMPLETE",
             "action": "选出达标装备中速度最快的全部编号",
             "detail": {"fastest_eligible_ids": fastest_ids, "fastest_speed_mach": speed}},
        ]

    q = R.question_row(cast.scenario_id, tid, 1, kind, 0, text, R.TOOLS_L1, params)
    g = R.gold_row(
        cast.scenario_id, tid, 1, kind, answer,
        refs, [], ["mysql.equipment_lookup"], 0,
        reasoning_steps=steps, reference_tool_trace=trace,
    )
    return q, g


def generate(facts: Facts, cast, used_sigs: Optional[Set[Tuple]] = None):
    mode = (cast.story_index * 3 + (cast.serial - 1)) % 4
    picked = pick_unique_triplet(facts, cast, mode, used_sigs=used_sigs)
    return [build_l1_question_and_gold(facts, cast, mode, picked)]
