# -*- coding: utf-8 -*-
"""第三层证据链：事件 + 每轮多源观测 + 确定性证据评估。

语义（须与 rules.json 的 D_ROUND 规则一致）：
  * 证据结论只依据"该轮"已接收且来源可用的观测，不跨轮混算；
  * 新一轮报告形成新结论并覆盖旧结论，但旧结论必须保留在记录中；
  * 同一轮内两个及以上独立来源报告同一区域才可确认，区域不一致即冲突。
"""
from __future__ import annotations

from typing import List
import hashlib
import random

from . import config as C
from .facts import Facts

PROFILES = ("匹配已确认", "不匹配已确认", "证据冲突", "证据不足")
ROUND_BASE = {1: 4800, 2: 8700}
SOURCES = ("S-A", "S-B", "S-C")

RESPONSE_NEED = {
    "暂缓": "暂缓结论（证据不足或存在冲突）",
    "需要审核": "需要防御响应审核",
    "无需响应": "无需防御响应（来袭区域与受保护区域不一致）",
}


def profile_for(serial: int, round_no: int) -> str:
    # 轮次独立取样，避免场景编号取模即可预测状态、第二轮必然改变。
    key = f"{C.SEED}:{serial}:{round_no}:evidence".encode()
    return PROFILES[int(hashlib.sha256(key).hexdigest(), 16) % len(PROFILES)]


def protected_zone(cast, facts: Facts) -> dict:
    loc = facts.location(cast.defense_location)
    return {"编号": loc["location_id"], "名称": loc["name"]}


def build_incident(cast, facts: Facts) -> dict:
    threat = facts.equipment(cast.main_threat_id)
    return {
        "事件编号": "INC-%s" % cast.scenario_id,
        "发射平台编号": cast.main_attacker,
        "发射平台名称": facts.platform(cast.main_attacker)["name"],
        "来袭装备编号": threat["equip_id"],
        "来袭装备名称": threat["name"],
        "目标平台编号": cast.incident_target,
        "目标平台名称": facts.platform(cast.incident_target)["name"],
        "时间秒": 0,
    }


def _rows_for(profile: str, protected: str, other: str) -> List[tuple]:
    """返回该轮三条观测的 (报告方, 报告区域, 接收时刻偏移, 来源状态)。"""
    if profile == "匹配已确认":
        return [("S-A", protected, -600, "可用"),
                ("S-B", protected, -400, "可用"),
                ("S-C", protected, -200, "可用")]
    if profile == "不匹配已确认":
        return [("S-A", other, -600, "可用"),
                ("S-B", other, -400, "可用"),
                ("S-C", protected, -200, "不可用")]
    if profile == "证据冲突":
        return [("S-A", protected, -600, "可用"),
                ("S-B", other, -400, "可用"),
                ("S-C", other, -200, "不可用")]
    if profile == "证据不足":
        return [("S-A", protected, -600, "可用"),
                ("S-B", protected, -300, "不可用"),
                ("S-C", protected, 600, "可用")]
    raise ValueError("未知证据画像: %s" % profile)


def build_observations(cast, facts: Facts) -> List[dict]:
    protected = cast.defense_location
    other = cast.observation_location
    rows: List[dict] = []
    for round_no in (1, 2):
        profile = profile_for(cast.serial, round_no)
        base = ROUND_BASE[round_no]
        rng = random.Random(f"{C.SEED}:{cast.scenario_id}:{round_no}:arrivals")
        sources = list(SOURCES)
        rng.shuffle(sources)
        for idx, (_, region, offset, state) in enumerate(
                _rows_for(profile, protected, other), start=1):
            source = sources[idx - 1]
            offset += rng.choice((-120, -60, 0, 60, 120))
            received = base + offset
            rows.append({
                "观测编号": "OBS-%s-R%d-%d" % (cast.scenario_id, round_no, idx),
                "批次": round_no,
                "航迹编号": "TRK-01",
                "报告方": source,
                "报告区域编号": region,
                "报告区域名称": facts.location(region)["name"],
                "报告时间秒": received - 120,
                "接收时间秒": received,
                "来源状态": state,
            })
    return rows


def gate(observations: List[dict], round_no: int, as_of_s: int) -> dict:
    """返回某轮在 as_of 时点的门控结果（可用 / 晚到 / 来源不可用）。"""
    rows = [o for o in observations if o["批次"] == round_no]
    late = [o["观测编号"] for o in rows if o["接收时间秒"] > as_of_s]
    unavailable = [o["观测编号"] for o in rows
                   if o["接收时间秒"] <= as_of_s and o["来源状态"] != "可用"]
    eligible = [o for o in rows
                if o["接收时间秒"] <= as_of_s and o["来源状态"] == "可用"]
    return {"eligible": eligible, "late": late, "unavailable": unavailable}


def assess(observations: List[dict], round_no: int, as_of_s: int) -> dict:
    rows = [o for o in observations
            if o["批次"] == round_no and o["接收时间秒"] <= as_of_s and o["来源状态"] == "可用"]
    ids = [o["观测编号"] for o in rows]
    if len({o["报告方"] for o in rows}) < 2:
        return {"状态": "证据不足", "区域编号": None, "区域名称": None, "证据编号": ids}
    regions = {o["报告区域编号"] for o in rows}
    if len(regions) > 1:
        return {"状态": "证据冲突", "区域编号": None, "区域名称": None, "证据编号": ids}
    region = regions.pop()
    return {"状态": "已确认", "区域编号": region,
            "区域名称": next(o["报告区域名称"] for o in rows if o["报告区域编号"] == region),
            "证据编号": ids}


def response_need(evidence: dict, protected_location: str) -> str:
    if evidence["状态"] != "已确认":
        return RESPONSE_NEED["暂缓"]
    if evidence["区域编号"] == protected_location:
        return RESPONSE_NEED["需要审核"]
    return RESPONSE_NEED["无需响应"]


def l3_snapshot(cast, incident: dict, observations: List[dict],
                round_no: int, as_of_s: int) -> dict:
    evidence = assess(observations, round_no, as_of_s)
    return {
        "时点秒": as_of_s,
        "批次": round_no,
        "受保护区域编号": cast.defense_location,
        "受保护区域名称": cast.defense_location_name,
        "证据状态": evidence["状态"],
        "证据区域编号": evidence["区域编号"],
        "证据区域名称": evidence["区域名称"],
        "证据编号": evidence["证据编号"],
        "防御响应需求": response_need(evidence, cast.defense_location),
    }
