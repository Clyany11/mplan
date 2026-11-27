# -*- coding: utf-8 -*-
"""第一层：装备查询（性能查证与多装备性能排序）。"""
from __future__ import annotations

from typing import List

from .. import records as R
from ..facts import Facts


def _pool(facts: Facts, cast) -> List[str]:
    ids: List[str] = []
    for pid in cast.attack_platforms:
        ids.extend(m["equip_id"] for m in facts.threats_of(pid))
    for pid in cast.defender_platforms:
        ids.extend(m["equip_id"] for m in facts.store.loadout(pid))
    return sorted(set(ids))


def _pick(rows: List[dict], serial: int, count: int = 3) -> List[dict]:
    ordered = sorted(rows, key=lambda r: (r["max_range_km"], r["equip_id"]))
    picked: List[dict] = []
    idx = (serial * 3) % max(len(ordered), 1)
    for step in range(len(ordered)):
        row = ordered[(idx + step) % len(ordered)]
        if any(abs(row["max_range_km"] - p["max_range_km"]) < 1e-9 for p in picked):
            continue
        picked.append(row)
        if len(picked) == count:
            break
    if len(picked) < count:
        for row in ordered:
            if row["equip_id"] not in {p["equip_id"] for p in picked}:
                picked.append(row)
            if len(picked) == count:
                break
    return picked


def generate(facts: Facts, cast):
    rows = [facts.equipment(eid) for eid in _pool(facts, cast)]
    picked = _pick(rows, cast.serial)
    names = [r["name"] for r in picked]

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
    fastest = [r for r in picked if r["core_specs"].get("speed_mach") is not None]
    fastest = sorted(fastest, key=lambda r: (-float(r["core_specs"]["speed_mach"]), r["equip_id"]))
    top = ranked[0]

    text = ("请核对本场景涉及的三型装备登记性能："
            + "、".join(names)
            + "。按最大射程从大到小排序（最大射程相同则按装备编号升序），"
              "并分别给出它们的最大射程（公里）与登记速度（马赫）。"
              "同时指出射程最大与登记速度最快的装备；速度缺失不参与比较，极值并列按装备编号升序取首项。")
    answer = {
        "装备排序": detail,
        "射程最大装备编号": top["equip_id"],
        "射程最大装备名称": top["name"],
        "射程最大公里": top["max_range_km"],
        "速度最快装备编号": fastest[0]["equip_id"] if fastest else None,
        "速度最快装备名称": fastest[0]["name"] if fastest else None,
        "速度最快马赫": float(fastest[0]["core_specs"]["speed_mach"]) if fastest else None,
    }
    tid = R.task_id(cast.scenario_id, 1, 1)
    steps = [
        {"step": 1, "stage": "equipment_pool", "status": "COMPLETE",
         "action": "汇集本场景参演平台的挂载装备作为候选",
         "detail": {"equipment_ids": [r["equip_id"] for r in picked],
                    "pool_source": "performing_platforms + platform_loadout"}},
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
    q = R.question_row(cast.scenario_id, tid, 1, "装备性能查询", 0, text, R.TOOLS_L1,
                       {"equipment_ids": [r["equip_id"] for r in picked]})
    g = R.gold_row(cast.scenario_id, tid, 1, "装备性能查询", answer,
                   ["mysql.equipment_catalog:%s" % r["equip_id"] for r in picked],
                   [], ["mysql.equipment_lookup", "mysql.platform_lookup"], 0,
                   reasoning_steps=steps)
    return [(q, g)]
