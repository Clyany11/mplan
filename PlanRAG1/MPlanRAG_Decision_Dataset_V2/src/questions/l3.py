# -*- coding: utf-8 -*-
"""第三层：多源证据综合判断（完整轮 / 时序门控 / 轮次复核与态势变化）。

三题都基于同一事件的同一批观测（两轮各三条），只是查询时点不同；
答案全部由 evidence.l3_snapshot 确定性复算，不引入任何主观判断。
"""
from __future__ import annotations

from typing import List

from .. import evidence as E
from .. import records as R
from ..fields import en_key


def _hint(text: str, answer: dict) -> str:
    fields = "、".join(en_key(k) for k in answer)
    return text + "请在答案中给出以下字段：" + fields + "。"


def generate(cast, incident: dict, observations: List[dict]):
    rows = []

    # ---- 第一轮完整判断（4800 秒，该轮三条报告均已接收）----------------
    s1 = E.l3_snapshot(cast, incident, observations, 1, 4800)
    body = ("请查询本场景第一轮观测报告与事件记录，综合多个独立来源判断来袭区域"
            "是否与受保护区域一致，并给出截至 T0+4800 秒的防御响应需求。")
    text = _hint(body, s1)
    tid = R.task_id(cast.scenario_id, 3, 1)
    q = R.question_row(cast.scenario_id, tid, 3, "多源证据综合判断", 4800, text, R.TOOLS_L3)
    g = R.gold_row(cast.scenario_id, tid, 3, "多源证据综合判断", s1,
                   s1["证据编号"], ["D_EVENT", "D_EVIDENCE", "D_RESPONSE"],
                   ["scenario.observations", "rules.lookup"], 4800)
    rows.append((q, g))

    # ---- 时序门控判断（4500 秒，只允许使用已接收且来源可用的报告）------
    s_gate = E.l3_snapshot(cast, incident, observations, 1, 4500)
    body = ("截至 T0+4500 秒，第一轮观测报告仅部分送达。请仅依据该时点之前"
            "已接收且来源可用的报告，判断第一轮证据状态（报告数量是否达到确认门槛、"
            "各来源给出的区域是否一致），并给出防御响应需求。")
    text = _hint(body, s_gate)
    tid = R.task_id(cast.scenario_id, 3, 2)
    q = R.question_row(cast.scenario_id, tid, 3, "时序门控证据判断", 4500, text, R.TOOLS_L3)
    g = R.gold_row(cast.scenario_id, tid, 3, "时序门控证据判断", s_gate,
                   s_gate["证据编号"], ["D_EVENT", "D_EVIDENCE", "D_TIME", "D_RESPONSE"],
                   ["scenario.observations", "rules.lookup"], 4500)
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
    text = _hint(body, answer)
    tid = R.task_id(cast.scenario_id, 3, 3)
    q = R.question_row(cast.scenario_id, tid, 3, "轮次复核与态势变化", 8700, text, R.TOOLS_L3)
    g = R.gold_row(cast.scenario_id, tid, 3, "轮次复核与态势变化", answer,
                   list(s_r1["证据编号"]) + list(s_r2["证据编号"]),
                   ["D_ROUND", "D_EVIDENCE", "D_TIME", "D_RESPONSE"],
                   ["scenario.observations", "rules.lookup"], 8700)
    rows.append((q, g))
    return rows
