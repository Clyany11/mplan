# -*- coding: utf-8 -*-
"""第三层：多源证据综合判断（完整轮 / 时序门控 / 轮次复核与态势变化）。

三题都基于同一事件的同一批观测（两轮各三条），只是查询时点不同；
答案全部由 evidence.l3_snapshot 确定性复算，不引入任何主观判断。
"""
from __future__ import annotations

from typing import List

from .. import evidence as E
from .. import records as R


def _round_steps(observations: List[dict], round_no: int, as_of_s: int,
                 snapshot: dict, start: int) -> List[dict]:
    """把一轮证据判定拆成门控、判定、响应三步。"""
    gate = E.gate(observations, round_no, as_of_s)
    eligible = gate["eligible"]
    sources = sorted({o["报告方"] for o in eligible})
    regions = sorted({o["报告区域编号"] for o in eligible})
    return [
        {"step": start, "stage": "temporal_gating", "status": "COMPLETE",
         "action": "按接收时间与来源状态门控该轮报告",
         "detail": {"batch": round_no, "as_of_s": as_of_s,
                    "eligible_ids": [o["观测编号"] for o in eligible],
                    "dropped_late_ids": gate["late"],
                    "dropped_unavailable_ids": gate["unavailable"]}},
        {"step": start + 1, "stage": "evidence_verdict", "status": "COMPLETE",
         "action": "核验独立来源数量是否达到门槛、各来源区域是否一致",
         "detail": {"distinct_source_count": len(sources),
                    "required_source_count": 2,
                    "reported_regions": regions,
                    "evidence_status": snapshot["证据状态"]}},
        {"step": start + 2, "stage": "response_need", "status": "COMPLETE",
         "action": "由证据状态与受保护区域推导防御响应需求",
         "detail": {"evidence_region_id": snapshot["证据区域编号"],
                    "protected_location_id": snapshot["受保护区域编号"],
                    "response_need": snapshot["防御响应需求"]}},
    ]


def generate(cast, incident: dict, observations: List[dict]):
    rows = []

    # ---- 第一轮完整判断（4800 秒，该轮三条报告均已接收）----------------
    s1 = E.l3_snapshot(cast, incident, observations, 1, 4800)
    body = ("请查询本场景第一轮观测报告与事件记录，综合多个独立来源判断来袭区域"
            "是否与受保护区域一致，并给出截至 T0+4800 秒的防御响应需求。")
    text = body
    tid = R.task_id(cast.scenario_id, 3, 1)
    q = R.question_row(cast.scenario_id, tid, 3, "多源证据综合判断", 4800, text, R.TOOLS_L3)
    g = R.gold_row(cast.scenario_id, tid, 3, "多源证据综合判断", s1,
                   s1["证据编号"], ["D_EVENT", "D_EVIDENCE", "D_RESPONSE"],
                   ["scenario.observations", "rules.lookup"], 4800,
                   reasoning_steps=_round_steps(observations, 1, 4800, s1, 1))
    rows.append((q, g))

    # ---- 时序门控判断（4500 秒，只允许使用已接收且来源可用的报告）------
    s_gate = E.l3_snapshot(cast, incident, observations, 1, 4500)
    body = ("截至 T0+4500 秒，第一轮观测报告仅部分送达。请仅依据该时点之前"
            "已接收且来源可用的报告，判断第一轮证据状态（报告数量是否达到确认门槛、"
            "各来源给出的区域是否一致），并给出防御响应需求。")
    text = body
    tid = R.task_id(cast.scenario_id, 3, 2)
    q = R.question_row(cast.scenario_id, tid, 3, "时序门控证据判断", 4500, text, R.TOOLS_L3)
    g = R.gold_row(cast.scenario_id, tid, 3, "时序门控证据判断", s_gate,
                   s_gate["证据编号"], ["D_EVENT", "D_EVIDENCE", "D_TIME", "D_RESPONSE"],
                   ["scenario.observations", "rules.lookup"], 4500,
                   reasoning_steps=_round_steps(observations, 1, 4500, s_gate, 1))
    rows.append((q, g))

    # ---- 第二轮复核与两轮态势变化（8700 秒）----------------------------
    s_r1 = E.l3_snapshot(cast, incident, observations, 1, 8700)
    s_r2 = E.l3_snapshot(cast, incident, observations, 2, 8700)
    changed = (s_r1["证据状态"], s_r1["证据区域编号"]) != (
        s_r2["证据状态"], s_r2["证据区域编号"])
    answer = {
        "第一轮证据状态": s_r1["证据状态"],
        "第一轮证据区域编号": s_r1["证据区域编号"],
        "第一轮防御响应需求": s_r1["防御响应需求"],
        "第二轮证据状态": s_r2["证据状态"],
        "第二轮证据区域编号": s_r2["证据区域编号"],
        "第二轮证据区域名称": s_r2["证据区域名称"],
        "第二轮证据编号": s_r2["证据编号"],
        "第二轮防御响应需求": s_r2["防御响应需求"],
        "结论是否变化": "是" if changed else "否",
        "当前有效结论": s_r2["证据状态"],
        "历史结论是否保留": "保留",
    }
    body = ("请查询本场景第二轮观测报告，给出截至 T0+8700 秒的第二轮证据判断与"
            "防御响应需求，并与第一轮结论对比：说明结论是否发生变化、当前有效结论"
            "是什么、第一轮结论是否需要保留在记录中。")
    text = body
    tid = R.task_id(cast.scenario_id, 3, 3)
    q = R.question_row(cast.scenario_id, tid, 3, "轮次复核与态势变化", 8700, text, R.TOOLS_L3)
    steps = _round_steps(observations, 1, 8700, s_r1, 1)
    steps += _round_steps(observations, 2, 8700, s_r2, 4)
    steps.append({"step": 7, "stage": "round_override", "status": "COMPLETE",
                  "action": "比较两轮结论，旧结论保留在记录中",
                  "detail": {"first_round_status": s_r1["证据状态"],
                             "second_round_status": s_r2["证据状态"],
                             "conclusion_changed": "是" if changed else "否",
                             "history_kept": True}})
    g = R.gold_row(cast.scenario_id, tid, 3, "轮次复核与态势变化", answer,
                   list(s_r1["证据编号"]) + list(s_r2["证据编号"]),
                   ["D_ROUND", "D_EVIDENCE", "D_TIME", "D_RESPONSE"],
                   ["scenario.observations", "rules.lookup"], 8700,
                   reasoning_steps=steps)
    rows.append((q, g))
    return rows
