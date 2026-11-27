# -*- coding: utf-8 -*-
"""V2.4 第四层：拦截决策（含 R17/R18/R19、动态 overlays、统一 answer_detail Schema 与隐式自然题面）。"""
from __future__ import annotations

import random
from collections import Counter
from typing import List

from .. import config as C
from .. import l4plan as L
from .. import oracle as O
from .. import records as R
from ..facts import Facts
from ..fields import en_key

REASON_CN = {
    "THREAT_NOT_INTERCEPTABLE": "威胁类别不可拦截",
    "NOT_INTERCEPTOR": "该挂载不是拦截资源",
    "TARGET_NOT_PREFERRED": "目标偏好不包含该威胁类别",
    "RANGE_NOT_SATISFIED": "交战距离不在射程范围内",
    "TERRAIN_LOS_BLOCKED": "受高山地形通视遮蔽限制",
}
STAGE_CN = ("", "第一阶段 合法性", "第二阶段 适配性", "第三阶段 约束")


def _audit_rows(audit: List[dict]) -> List[dict]:
    rows: List[dict] = []
    for entry in sorted(audit, key=lambda e: (e.get("platform_id", ""), e["equip_id"])):
        stage, reason = None, None
        for idx, key in enumerate(("stage1_legality", "stage2_compatibility", "stage3_constraint"), start=1):
            if entry[key]["status"] != "PASS":
                stage = STAGE_CN[idx]
                reason = REASON_CN.get(entry[key]["reason"], entry[key]["reason"])
                break
        rows.append({
            "平台编号": entry.get("platform_id"),
            "装备编号": entry["equip_id"],
            "装备名称": entry["name"],
            "数量": entry["quantity"],
            "是否合格": bool(entry["eligible"]),
            "淘汰阶段": stage,
            "淘汰原因": reason,
        })
    return rows


def _ranking_rows(facts: Facts, ranking: List[dict]) -> List[dict]:
    rows: List[dict] = []
    for rank, entry in enumerate(ranking, start=1):
        rows.append({
            "名次": rank,
            "平台编号": entry.get("platform_id"),
            "装备编号": entry["equip_id"],
            "装备名称": facts.equipment(entry["equip_id"])["name"],
            "层级名次": entry["tier"],
            "目标适配": entry["near_fit"],
            "射程适配": entry["range_fit"],
            "速度适配": entry["speed_fit"],
        })
    return rows


def _unavailable(faults: List[dict], as_of_s: int) -> List[str]:
    return sorted({f["source"] for f in faults if f["from_s"] <= as_of_s < f["until_s"]})


def _answer(facts: Facts, condition: dict, result: dict, faults: List[dict], threat_id: str) -> dict:
    status = result["decision_status"]
    threat = facts.equipment(threat_id)
    threat_class = O.weapon_threat_class(threat)
    text = None
    unique_id = None
    interceptor_name = None
    interceptor_class = None
    tied: List[str] = []
    dual = False
    place = None

    if status == "UNIQUE_CANDIDATE":
        unique_id = result["unique_candidate_id"]
        interceptor = facts.equipment(unique_id)
        interceptor_name = interceptor["name"]
        interceptor_class = C.INTERCEPTOR_CLASS_CN.get(O.interceptor_class(interceptor), "未分类")
        dual = bool(result["dual_salvo"])
        place = 1
        text = f"应优先采取“{interceptor_class}”对应的拦截层，调用“{interceptor_name}”"
        text += "（建议双发齐射）。" if dual else "。"
    elif status == "AMBIGUOUS":
        tied = list(result["ambiguous_candidate_ids"])
        text = f"候选{'、'.join(tied)}的排序完全并列，无法唯一确定，应提交指挥员复核后决定。"
    elif status == "NO_ELIGIBLE_RESOURCE":
        text = "当前防守平台及其同地点协同平台挂载中均没有任何满足适配性、射程与环境约束的合格拦截资源。"
    elif status == "THREAT_NOT_INTERCEPTABLE":
        text = f"威胁类别为“{C.THREAT_CLASS_CN.get(threat_class, threat_class)}”，不属于可拦截类别，不应给出拦截方案。"
    elif status == "INSUFFICIENT_EVIDENCE":
        sources = _unavailable(faults, result["as_of_s"])
        text = f"必需数据源（{'、'.join(sources)}）在判定时点不可用，证据不足，无法完成拦截决策。"
    else:
        raise AssertionError(f"Oracle 返回了不可入题的决策状态: {status}")

    return {
        "决策状态": C.DECISION_STATUS_SHORT[status],
        "决策状态说明": C.DECISION_STATUS_CN[status],
        "标准答案文本": text,
        "不充分原因": result.get("insufficient_reason"),
        "唯一候选编号": unique_id,
        "拦截装备编号": unique_id,
        "拦截装备名称": interceptor_name,
        "拦截武器类别": interceptor_class,
        "执行防御平台编号": result.get("decision_platform_id"),
        "协同接替": bool(result.get("collaborative_fallback", False)),
        "需要重规划": bool(result.get("replan_required", False)),
        "触发规则": list(result.get("triggered_rules", [])),
        "并列候选编号": tied,
        "建议双发齐射": dual,
        "优先级名次": place,
        "完整排序": [entry["equip_id"] for entry in result["ranking"]],
        "排序明细": _ranking_rows(facts, result["ranking"]),
        "威胁装备编号": None if status == "INSUFFICIENT_EVIDENCE" else threat_id,
        "威胁装备名称": None if status == "INSUFFICIENT_EVIDENCE" else threat["name"],
        "威胁类别": None if status == "INSUFFICIENT_EVIDENCE" else C.THREAT_CLASS_CN.get(threat_class, threat_class),
        "交战距离公里": condition["engagement_distance_km"],
        "平台距离公里": result["platform_distance_km"],
        "候选审核": _audit_rows(result["candidate_audit"]),
        "不可用数据源": _unavailable(faults, result["as_of_s"]),
    }


def _concise_conclusion(answer: dict) -> str:
    if answer["决策状态"] != "无合格资源":
        return answer["标准答案文本"]
    audit = answer["候选审核"]
    non_interceptors = sum(1 for row in audit if row["淘汰原因"] == "该挂载不是拦截资源")
    incompatible = sum(1 for row in audit if row["淘汰原因"] == "目标偏好不包含该威胁类别")
    out_of_range = sum(1 for row in audit if row["淘汰原因"] == "交战距离不在射程范围内")
    los_blocked = sum(1 for row in audit if row["淘汰原因"] == "受高山地形通视遮蔽限制")
    reasons = []
    if non_interceptors:
        reasons.append(f"{non_interceptors} 项挂载不是拦截武器")
    if incompatible:
        reasons.append(f"{incompatible} 件拦截武器的目标适配范围不包含本次威胁")
    if out_of_range:
        reasons.append(f"{out_of_range} 件拦截武器不满足交战射程")
    if los_blocked:
        reasons.append(f"{los_blocked} 件近防武器受地形通视遮蔽限制")
    suffix = ("原因是" + "，".join(reasons) + "。") if reasons else ""
    return "没有合适的拦截武器。" + suffix


def _model_answer(kind: str, detailed: dict, task_answer: dict) -> str:
    if kind == "拦截决策与优先级判定":
        return _concise_conclusion(detailed)
    if kind == "候选淘汰链与数量审计":
        return f"{task_answer['结论']} 合格拦截资源数量为 {len(task_answer['eligible_candidate_ids'])} 件。"
    if kind == "字典序排序与决胜字段分析":
        return f"{task_answer['结论']} 决定性依据为{task_answer['decisive_field'] or '无'}。"
    cf = task_answer["counterfactual_decision"]
    changed = "是" if task_answer["decision_changed"] else "否"
    return (
        f"原条件下{task_answer['结论']}交战距离改为 {cf['engagement_range_km']:.6f} 公里后，"
        f"{cf['决策状态']}决策是否变化：{changed}。"
    )


UNIFIED_BASE_KEYS = (
    "决策状态", "决策状态说明", "标准答案文本", "不充分原因",
    "唯一候选编号", "拦截装备编号", "拦截装备名称", "拦截武器类别",
    "执行防御平台编号", "协同接替", "需要重规划", "触发规则",
    "并列候选编号", "建议双发齐射", "完整排序",
    "威胁装备编号", "威胁类别", "交战距离公里", "不可用数据源",
)


def varied_answer(facts, cast, beat, condition, faults, oracle, overlays, full, mode):
    """生成统一主干 Schema 的 L4 题型答案（不泄露 SOP 提示）。"""
    answer = {k: full[k] for k in UNIFIED_BASE_KEYS}
    params = {}
    if mode == 0:
        return full, "拦截决策与优先级判定", params
    if mode == 1:
        answer["结论"] = _concise_conclusion(full)
        answer["候选审核"] = full["候选审核"]
        answer["eligible_candidate_ids"] = sorted(r["装备编号"] for r in full["候选审核"] if r["是否合格"])
        counts = Counter(r["淘汰阶段"] for r in full["候选审核"] if not r["是否合格"])
        answer["rejection_counts"] = [{"rejected_stage": stage, "count": count} for stage, count in sorted(counts.items())]
        return answer, "候选淘汰链与数量审计", params
    if mode == 2:
        answer["结论"] = _concise_conclusion(full)
        answer["排序明细"] = full["排序明细"]
        answer["comparison_candidate_ids"] = full["完整排序"][:2]
        decisive = None
        if len(full["排序明细"]) >= 2:
            first, second = full["排序明细"][:2]
            decisive = next(
                (en_key(k) for k in ("层级名次", "目标适配", "射程适配", "速度适配") if first[k] != second[k]),
                "完全并列",
            )
        answer["decisive_field"] = decisive
        return answer, "字典序排序与决胜字段分析", params

    original = condition["engagement_distance_km"]
    ceiling = max(1.0, facts.distance_ceiling(beat["attacker"], beat["defender"]))
    alternatives = [
        d for d in (2.5, 4.999999, 5.0, 5.000001, 14.999999, 15.0, 15.000001, 79.999999, 80.0, 80.000001)
        if d <= ceiling and abs(d - original) > 1e-9
    ]
    distance = alternatives[cast.serial % len(alternatives)]
    hypothetical = dict(condition, engagement_distance_km=distance)
    cf = oracle.evaluate(
        hypothetical, as_of_s=beat["as_of_s"], overlays=overlays, faults=faults,
        required_sources=("mysql", "rules", "neo4j"),
    )
    cf_full = _answer(facts, hypothetical, cf, faults, beat["threat"])
    answer["结论"] = _concise_conclusion(full)
    answer["counterfactual_decision"] = dict({k: cf_full[k] for k in (
        "决策状态", "唯一候选编号", "并列候选编号", "建议双发齐射", "完整排序", "不可用数据源"
    )}, engagement_range_km=distance)
    answer["decision_changed"] = any(full[k] != cf_full[k] for k in ("决策状态", "唯一候选编号", "并列候选编号"))
    params["counterfactual_range_km"] = distance
    return answer, "距离反事实与规则重算", params


def build_implicit_l4_question(as_of: int, track_id: str, attacker: str, defender: str,
                               distance: float, kind: str, params: dict, serial: int, idx: int) -> str:
    """自然指挥口吻的隐式规划题面：不出现任何工具名或查询步骤剧透。"""
    ph_h = (serial + idx) % 8
    ph_t = (serial * 3 + idx) % 8
    heads = [
        f"T0+{as_of}秒，我方{defender}防区发现跟踪目标 {track_id}（关联攻方平台：{attacker}，交战距离 {distance:.3f} 公里）。",
        f"截至T0+{as_of}秒，针对来自{attacker}方向、编号为 {track_id} 的来袭目标（对{defender}的判定距离 {distance:.3f} 公里），",
        f"T0+{as_of}秒演训态势：{defender}面对来自{attacker}方向的跟踪目标 {track_id}（虚拟交战距离 {distance:.3f} 公里）。",
        f"在T0+{as_of}秒时点，跟踪目标 {track_id} 逼近{defender}至 {distance:.3f} 公里（关联来袭平台为{attacker}）。",
        f"于T0+{as_of}秒核查{defender}当面空情：观测到关联{attacker}方向的跟踪目标 {track_id}，当前测算交战距离 {distance:.3f} 公里。",
        f"截至T0+{as_of}秒，跟踪编号 {track_id}（来自攻方平台{attacker}）已进入距{defender} {distance:.3f} 公里态势窗口。",
        f"面向T0+{as_of}秒联动防御判定：{defender}需应对关联{attacker}方向的来袭轨迹 {track_id}（交战距离 {distance:.3f} 公里）。",
        f"T0+{as_of}秒战情通报：{attacker}关联目标 {track_id} 正指向{defender}防区，双方当前判定距离为 {distance:.3f} 公里。",
    ]
    head = heads[ph_h]
    if kind == "拦截决策与优先级判定":
        tails = [
            "请结合当前可用态势与交战约束给出拦截处置结论及依据。",
            "请评估当前可否实施有效拦截，给出最终处置方案与关键依据。",
            "请判断当前防空反导体系的最优拦截方案或无法拦截原因，并附证据依据。",
            "请给出该时点下的综合拦截决策结论及可追溯依据。",
            "请立足现有兵力部署、观测结果与交战规则，研判应当采取的拦截方案或无法拦截的症结。",
            "请综合该时点真实情报与拦截规则体系，给出唯一推荐方案、无法唯一理由或搁置说明。",
            "请核定此时刻对应该目标的可行拦截处置意见，并说明支持该结论的关键事实。",
            "请围绕该来袭轨迹给出最终防空反导处置建议，若无法给出确定方案请阐明限制缘由。",
        ]
        return head + tails[ph_t]
    if kind == "候选淘汰链与数量审计":
        tails = [
            "请核定当前可用的合格拦截资源数量，并说明主要筛选与淘汰依据。",
            "请统计当前防区符合条件的拦截资源总数，并说明主要淘汰环节与处置结论。",
            "请给出最终处置结论，同时统计合格拦截候选数量并说明各候选被筛选或淘汰的原因。",
            "请评估当前防区内满足交战与环境要求的合格拦截资源数量及主要约束依据。",
            "请逐项审查相关挂载装备的参选资格，统计最终合格件数、各阶段淘汰分布及整体处置结论。",
            "请围绕合法性、目标适配性与环境射程约束统计可用拦截资源数，并归类说明被排除项与最终结论。",
            "请核查目前通过全部交战检验的候选资源数量，说明未通过候选的淘汰环节并给出总体处置意见。",
            "请清点在当前态势下依然合规且适用的拦截武器数量，汇总淘汰统计并说明最终应对结论。",
        ]
        return head + tails[ph_t]
    if kind == "字典序排序与决胜字段分析":
        tails = [
            "请比较当前合格拦截资源的优先序，说明前两名候选的决定性比较字段与最终结论；若无法唯一确定或无合格资源请明确指出。",
            "请给出合格拦截候选的优先级排序明细，指出决定名次先后的关键字段（若完全并列或无唯一答案需明确说明）。",
            "请评定各合格拦截资源的排序先后并指明决胜字段（仅有单一候选或无解时决胜字段记为null，完全并列记为“完全并列”）。",
            "请完成拦截优先级评定，给出合格候选排序及决定前两项优劣的字段与最终处置结论。",
            "请依据规则优先序列对所有合格候选排定名次，说明拉开前两名差距的决胜字段（并列或不足两项请按规范标明）。",
            "请对比当前防区全部合格拦截武器的综合适配优劣，列出排序顺序与关键区分字段，并给出最终判定结论。",
            "请整理合格候选拦截装备的从优到劣清单，辨明前两位候选的分胜负依据（若无结果、单候选或并列请明确说明）。",
            "请对现有合格拦截选项做优先序评估，给出排序结果、决胜字段及最终是否具备唯一优选方案的结论。",
        ]
        return head + tails[ph_t]
    cf = params["counterfactual_range_km"]
    tails = [
        f"请先给出当前条件下的拦截结论；若将交战距离调整为 {cf:.6f} 公里（其余时点与状态不变），重新评估处置结论是否发生变化。",
        f"请先完成原距离条件下的拦截决策，随后将交战距离改为 {cf:.6f} 公里并保持其他态势不变，判断最终决策状态或最优候选是否改变。",
        f"在保持当前情报与体系状态不变的前提下，先评估原距离的拦截处置，再对比交战距离变为 {cf:.6f} 公里后的结论变化情况。",
        f"请分别评估原交战距离与将交战距离改为 {cf:.6f} 公里（其余条件不变）两种情况下的拦截结果，并说明结论是否变化。",
        f"假设此时所有传感器证据与平台部署不变，仅将交战距离设为 {cf:.6f} 公里，请对比新旧距离下的拦截处置及结果变动情况。",
        f"请首先判别原距离对应的拦截方案，再推演距离变为 {cf:.6f} 公里时的方案结果，并明确结论或首选型号是否改变。",
        f"在现有观测证据与兵力状态保持一致的条件下，请对照分析当前距离与 {cf:.6f} 公里两种工况的拦截结论及变化与否。",
        f"请评估原工况的拦截决策，并检视在仅将交战距离修正为 {cf:.6f} 公里后，最终决策状态或优胜拦截装备是否出现变化。",
    ]
    return head + tails[ph_t]


def generate(facts: Facts, cast, beats: List[dict], oracle, overlays: List[dict] | None = None):
    rows = []
    events = []
    overlays = list(overlays or [])
    modes = list(range(4))
    random.Random(f"{C.SEED}:{cast.scenario_id}:l4-families").shuffle(modes)
    for idx, beat in enumerate(beats, start=1):
        condition = L.condition_of(facts, beat)
        faults = []
        if beat["status"] == "I" and beat.get("insufficient_kind") == "SOURCE_FAULT":
            faults = [{
                "source": beat["fault_source"],
                "from_s": beat["as_of_s"] - 300,
                "until_s": beat["as_of_s"] + 300,
                "reason": "演训数据源故障注入",
            }]
        result = oracle.evaluate(
            condition, as_of_s=beat["as_of_s"], overlays=overlays, faults=faults,
            required_sources=("mysql", "rules", "neo4j"),
        )
        # OBS_INSUFFICIENT / OBS_CONFLICT 会在 upgrade_semantics_v24 中替换为观测阶段止步的 证据不足；
        # SOURCE_FAULT 及 U/A/N/T 在此阶段已严格对齐。
        if beat.get("insufficient_kind") not in ("OBS_INSUFFICIENT", "OBS_CONFLICT"):
            expected = L.STATUS_NAME[beat["status"]]
            if result["decision_status"] != expected:
                raise AssertionError(
                    f"{cast.scenario_id} 第{idx}个判定时点 Oracle 状态不一致: 期望 {expected}，实际 {result['decision_status']}"
                )
        detailed_answer = _answer(facts, condition, result, faults, beat["threat"])
        task_answer, kind, params = varied_answer(
            facts, cast, beat, condition, faults, oracle, overlays, detailed_answer, modes[idx - 1]
        )
        tid = R.task_id(cast.scenario_id, 4, idx)
        track_id = f"TRK-{cast.scenario_id}-W{idx:02d}"
        wave_id = f"WAVE-{idx:02d}"
        params = dict(params, track_id=track_id, wave_id=wave_id, engagement_range_km=condition["engagement_distance_km"])
        text = build_implicit_l4_question(
            beat["as_of_s"], track_id,
            condition["attacker_platform"]["name"],
            condition["defender_platform"]["name"],
            condition["engagement_distance_km"],
            kind, params, cast.serial, idx,
        )
        q = R.question_row(cast.scenario_id, tid, 4, kind, beat["as_of_s"], text, R.TOOLS_L4, params)
        refs = list(result["evidence_refs"])
        if beat["status"] == "I" and beat.get("insufficient_kind") == "SOURCE_FAULT":
            refs.append(f"数据源故障:{beat['fault_source']}")
        rule_refs = list(result["rule_refs"])
        if beat["status"] == "I" and beat.get("insufficient_kind") == "SOURCE_FAULT":
            rule_refs.append("D_SOURCE")
        reasoning_steps = []
        stage_labels = {
            "stage0_source_availability": "检查必需数据源",
            "stage1_legality": "检查威胁是否属于可拦截类别",
            "stage1c_env_constraints": "核查 Neo4j 空间环境约束（R17/R18）",
            "stage3b_collaborative_replan": "检查同地点友邻平台协同接替（R19）",
            "stage4_ranking": "对合格拦截资源排序",
            "stage5_uniqueness": "判断最优候选是否唯一",
        }
        for trace_step in result["decision_trace"] or []:
            reasoning_steps.append({
                "step": len(reasoning_steps) + 1,
                "stage": trace_step["stage"],
                "action": stage_labels.get(trace_step["stage"], trace_step["stage"]),
                "status": trace_step["status"],
                "detail": {key: value for key, value in trace_step.items() if key not in ("stage", "status")},
            })
            if trace_step["stage"] == "stage1_legality" and result["candidate_audit"]:
                reasoning_steps.append({
                    "step": len(reasoning_steps) + 1,
                    "stage": "candidate_screening",
                    "action": "逐项检查守方挂载并记录首个淘汰原因",
                    "status": "COMPLETE",
                    "detail": {"candidate_audit": _audit_rows(result["candidate_audit"])},
                })
        model_answer = _model_answer(kind, detailed_answer, task_answer)
        g = R.gold_row(
            cast.scenario_id, tid, 4, kind, model_answer, refs, rule_refs,
            ["mysql", "neo4j", "rules"], beat["as_of_s"],
            answer_detail=task_answer, reasoning_steps=reasoning_steps,
            reference_tool_trace=result.get("tool_trace", []),
        )
        rows.append((q, g))
        events.append({
            "题目编号": tid,
            "时点秒": beat["as_of_s"],
            "状态": L.STATUS_NAME[beat["status"]],
            "不充分原因": beat.get("insufficient_kind"),
            "交战条件": condition,
            "故障注入": faults,
            "决策结论": detailed_answer["决策状态"],
        })
    return rows, events
