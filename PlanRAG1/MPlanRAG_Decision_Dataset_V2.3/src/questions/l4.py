# -*- coding: utf-8 -*-
"""第四层：拦截决策（每场景四个判定时点，条件与答案全部由 Oracle 复算）。

题面只提供七要素（攻方平台、守方平台、攻方出发地点、防守地点、威胁装备
与类别、交战距离、判定时点）与输出字段提示；拦截结论必须由 Agent 自行
通过挂载关系、射程与优先级规则推导，不得在题面中出现。
"""
from __future__ import annotations

from typing import List
import random
from collections import Counter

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
}
STAGE_CN = ("", "第一阶段 合法性", "第二阶段 适配性", "第三阶段 约束")

ANSWER_KEYS = (
    "决策状态", "决策状态说明", "标准答案文本",
    "唯一候选编号", "拦截装备编号", "拦截装备名称", "拦截武器类别",
    "并列候选编号", "建议双发齐射", "优先级名次",
    "完整排序", "排序明细", "威胁装备编号", "威胁装备名称", "威胁类别",
    "交战距离公里", "平台距离公里", "候选审核", "不可用数据源",
)


def _audit_rows(audit: List[dict]) -> List[dict]:
    rows: List[dict] = []
    for entry in sorted(audit, key=lambda e: e["equip_id"]):
        stage, reason = None, None
        for idx, key in enumerate(("stage1_legality", "stage2_compatibility",
                                   "stage3_constraint"), start=1):
            if entry[key]["status"] != "PASS":
                stage, reason = STAGE_CN[idx], REASON_CN.get(entry[key]["reason"],
                                                             entry[key]["reason"])
                break
        rows.append({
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
            "装备编号": entry["equip_id"],
            "装备名称": facts.equipment(entry["equip_id"])["name"],
            "层级名次": entry["tier"],
            "目标适配": entry["near_fit"],
            "射程适配": entry["range_fit"],
            "速度适配": entry["speed_fit"],
        })
    return rows


def _unavailable(faults: List[dict], as_of_s: int) -> List[str]:
    return sorted({f["source"] for f in faults
                   if f["from_s"] <= as_of_s < f["until_s"]})


def _answer(facts: Facts, condition: dict, result: dict,
            faults: List[dict], threat_id: str) -> dict:
    status = result["decision_status"]
    threat = facts.equipment(threat_id)
    threat_class = O.weapon_threat_class(threat)
    text = None
    unique_id = None
    interceptor = None
    interceptor_name = None
    interceptor_class = None
    tied: List[str] = []
    dual = False
    place = None

    if status == "UNIQUE_CANDIDATE":
        unique_id = result["unique_candidate_id"]
        interceptor = facts.equipment(unique_id)
        interceptor_name = interceptor["name"]
        interceptor_class = C.INTERCEPTOR_CLASS_CN.get(
            O.interceptor_class(interceptor), "未分类")
        dual = bool(result["dual_salvo"])
        place = 1
        text = ("应优先采取“%s”对应的拦截层，调用“%s”"
                % (interceptor_class, interceptor_name))
        text += "（建议双发齐射）。" if dual else "。"
    elif status == "AMBIGUOUS":
        tied = list(result["ambiguous_candidate_ids"])
        text = ("候选%s的排序完全并列，无法唯一确定，应提交指挥员复核后决定。"
                % "、".join(tied))
    elif status == "NO_ELIGIBLE_RESOURCE":
        text = "当前防守平台挂载中没有任何满足适配性与射程约束的合格拦截资源。"
    elif status == "THREAT_NOT_INTERCEPTABLE":
        text = ("威胁类别为“%s”，不属于可拦截类别，不应给出拦截方案。"
                % C.THREAT_CLASS_CN.get(threat_class, threat_class))
    elif status == "INSUFFICIENT_EVIDENCE":
        sources = _unavailable(faults, result["as_of_s"])
        text = ("必需数据源（%s）在判定时点不可用，证据不足，无法完成拦截决策。"
                % "、".join(sources))
    else:
        raise AssertionError("Oracle 返回了不可入题的决策状态: %s" % status)

    return {
        "决策状态": C.DECISION_STATUS_SHORT[status],
        "决策状态说明": C.DECISION_STATUS_CN[status],
        "标准答案文本": text,
        "唯一候选编号": unique_id,
        "拦截装备编号": unique_id,
        "拦截装备名称": interceptor_name,
        "拦截武器类别": interceptor_class,
        "并列候选编号": tied,
        "建议双发齐射": dual,
        "优先级名次": place,
        "完整排序": [entry["equip_id"] for entry in result["ranking"]],
        "排序明细": _ranking_rows(facts, result["ranking"]),
        "威胁装备编号": None if status == "INSUFFICIENT_EVIDENCE" else threat_id,
        "威胁装备名称": threat["name"],
        "威胁类别": C.THREAT_CLASS_CN.get(threat_class, threat_class),
        "交战距离公里": condition["engagement_distance_km"],
        "平台距离公里": result["platform_distance_km"],
        "候选审核": _audit_rows(result["candidate_audit"]),
        "不可用数据源": _unavailable(faults, result["as_of_s"]),
    }


def _question_text(condition: dict, beat: dict, kind: str, params: dict) -> str:
    attacker = condition["attacker_platform"]["name"]
    defender = condition["defender_platform"]["name"]
    threat = condition["main_threat_equipment"]["name"]
    distance = condition["engagement_distance_km"]
    prefix = ("T0+%d 秒，%s要打击%s，来袭装备为%s，交战距离为 %.6f 公里。"
              % (beat["as_of_s"], attacker, defender, threat, distance))
    if kind == "拦截决策与优先级判定":
        return prefix + ("请查询守方挂载和相关拦截规则，判断有没有合适的拦截武器；"
                         "如果有，说明建议如何拦截；如果没有，请简要说明原因。")
    if kind == "候选淘汰链与数量审计":
        return prefix + "请检查守方挂载，判断有多少件武器符合拦截条件，并简要说明主要筛选结果。"
    if kind == "字典序排序与决胜字段分析":
        return prefix + "请按拦截规则判断应优先使用哪件武器；如果无法唯一确定或没有合格武器，请说明结论。"
    counterfactual = params["counterfactual_range_km"]
    return (prefix + "请先判断原条件下有没有合适的拦截武器，再将交战距离改为 %.6f 公里重新判断。"
            "说明结论是否变化以及变化后的建议。" % counterfactual)


COMMON_KEYS = ("决策状态", "唯一候选编号", "并列候选编号", "建议双发齐射", "完整排序", "不可用数据源")


def compact_answer(answer):
    return {key: answer[key] for key in COMMON_KEYS}


def _concise_conclusion(answer: dict) -> str:
    if answer["决策状态"] != "无合格资源":
        return answer["标准答案文本"]
    audit = answer["候选审核"]
    non_interceptors = sum(1 for row in audit if row["淘汰原因"] == "该挂载不是拦截资源")
    incompatible = sum(1 for row in audit if row["淘汰原因"] == "目标偏好不包含该威胁类别")
    out_of_range = sum(1 for row in audit if row["淘汰原因"] == "交战距离不在射程范围内")
    reasons = []
    if non_interceptors:
        reasons.append("%d 项挂载不是拦截武器" % non_interceptors)
    if incompatible:
        reasons.append("%d 件拦截武器的目标适配范围不包含本次威胁" % incompatible)
    if out_of_range:
        reasons.append("%d 件拦截武器不满足交战射程" % out_of_range)
    suffix = "原因是%s。" % "，".join(reasons) if reasons else ""
    return "没有合适的拦截武器。" + suffix


def _model_answer(kind: str, detailed: dict, task_answer: dict) -> str:
    if kind == "拦截决策与优先级判定":
        return _concise_conclusion(detailed)
    if kind == "候选淘汰链与数量审计":
        return "%s 合格拦截资源数量为 %d 件。" % (
            task_answer["结论"], len(task_answer["eligible_candidate_ids"]))
    if kind == "字典序排序与决胜字段分析":
        return "%s 决定性依据为%s。" % (
            task_answer["结论"], task_answer["decisive_field"] or "无")
    cf = task_answer["counterfactual_decision"]
    changed = "是" if task_answer["decision_changed"] else "否"
    return ("原条件下%s交战距离改为 %.6f 公里后，%s决策是否变化：%s。"
            % (_concise_conclusion(detailed), cf["engagement_range_km"],
               cf["决策状态"], changed))


def varied_answer(facts, cast, beat, condition, result, faults, oracle, full, mode):
    """每场景四种不同的规则任务；反事实结果不计入基础状态配额。"""
    answer = compact_answer(full)
    params = {}
    prefix = f"查询本场景 T0+{beat['as_of_s']} 秒的打击波次与公开数据源可用窗口。"
    if mode == 0:
        return full, "拦截决策与优先级判定", prefix + "依据挂载、适配性、射程和优先级规则完成该波次判定及候选审核。", params
    if mode == 1:
        answer["结论"] = _concise_conclusion(full)
        answer["候选审核"] = full["候选审核"]
        answer["eligible_candidate_ids"] = sorted(r["装备编号"] for r in full["候选审核"] if r["是否合格"])
        counts = Counter(r["淘汰阶段"] for r in full["候选审核"] if not r["是否合格"])
        answer["rejection_counts"] = [{"rejected_stage": stage, "count": count} for stage, count in sorted(counts.items())]
        body = prefix + "请判断筛选后有多少件合格拦截资源，并简要说明主要原因。"
        return answer, "候选淘汰链与数量审计", body, params
    if mode == 2:
        answer["结论"] = _concise_conclusion(full)
        answer["排序明细"] = full["排序明细"]
        answer["comparison_candidate_ids"] = full["完整排序"][:2]
        decisive = None
        if len(full["排序明细"]) >= 2:
            first, second = full["排序明细"][:2]
            decisive = next((en_key(k) for k in ("层级名次", "目标适配", "射程适配", "速度适配") if first[k] != second[k]), "完全并列")
        answer["decisive_field"] = decisive
        body = prefix + "按规则对合格候选排序，比较展示顺序中的前两项，指出四级字典序中首个不相等的字段；四字段全相等时返回“完全并列”，装备编号只决定展示顺序。少于两项则比较字段为null。返回候选编号（至多两项）、排序明细和最终判定。"
        return answer, "字典序排序与决胜字段分析", body, params
    original = condition["engagement_distance_km"]
    ceiling = max(1.0, facts.distance_ceiling(beat["attacker"], beat["defender"]))
    alternatives = [d for d in (4.999999, 5.0, 5.000001, 14.999999, 15.0, 15.000001, 79.999999, 80.0, 80.000001)
                    if d <= ceiling and abs(d - original) > 1e-9]
    distance = alternatives[cast.serial % len(alternatives)]
    hypothetical = dict(condition, engagement_distance_km=distance)
    cf = oracle.evaluate(hypothetical, as_of_s=beat["as_of_s"], faults=faults,
                         required_sources=("mysql", "rules", "neo4j"))
    cf_full = _answer(facts, hypothetical, cf, faults, beat["threat"])
    answer["交战距离公里"] = original
    answer["结论"] = _concise_conclusion(full)
    answer["counterfactual_decision"] = dict(compact_answer(cf_full), engagement_range_km=distance)
    answer["decision_changed"] = any(full[k] != cf_full[k] for k in ("决策状态", "唯一候选编号", "并列候选编号"))
    params["counterfactual_range_km"] = distance
    body = prefix + f"先计算原条件结论，再仅将交战距离改为 {distance:.6f} 公里，其余条件及数据源状态保持该时点不变，重新执行规则。比较状态、唯一候选或并列最优集合是否变化；任一变化则decision_changed为true。"
    return answer, "距离反事实与规则重算", body, params


def generate(facts: Facts, cast, beats: List[dict], oracle):
    rows = []
    events = []
    modes = list(range(4))
    random.Random(f"{C.SEED}:{cast.scenario_id}:l4-families").shuffle(modes)
    for idx, beat in enumerate(beats, start=1):
        condition = L.condition_of(facts, beat)
        faults = []
        if beat["status"] == "I":
            faults = [{"source": beat["fault_source"],
                       "from_s": beat["as_of_s"] - 300,
                       "until_s": beat["as_of_s"] + 300,
                       "reason": "演训数据源故障注入"}]
        result = oracle.evaluate(condition, as_of_s=beat["as_of_s"], faults=faults,
                                 required_sources=("mysql", "rules", "neo4j"))
        expected = L.STATUS_NAME[beat["status"]]
        if result["decision_status"] != expected:
            raise AssertionError("%s 第%d个判定时点 Oracle 状态不一致: 期望 %s，实际 %s"
                                 % (cast.scenario_id, idx, expected,
                                    result["decision_status"]))
        detailed_answer = _answer(facts, condition, result, faults, beat["threat"])
        task_answer, kind, body, params = varied_answer(
            facts, cast, beat, condition, result, faults, oracle,
            detailed_answer, modes[idx - 1])
        text = _question_text(condition, beat, kind, params)
        tid = R.task_id(cast.scenario_id, 4, idx)
        q = R.question_row(cast.scenario_id, tid, 4, kind, beat["as_of_s"], text,
                           R.TOOLS_L4, params)
        refs = list(result["evidence_refs"])
        if beat["status"] == "I":
            refs.append("数据源故障:%s" % beat["fault_source"])
        rule_refs = list(result["rule_refs"])
        if beat["status"] == "I":
            rule_refs.append("D_SOURCE")
        reasoning_steps = []
        stage_labels = {
            "stage0_source_availability": "检查必需数据源",
            "stage1_legality": "检查威胁是否属于可拦截类别",
            "stage4_ranking": "对合格拦截资源排序",
            "stage5_uniqueness": "判断最优候选是否唯一",
        }
        for trace_step in result["decision_trace"] or []:
            reasoning_steps.append({
                "step": len(reasoning_steps) + 1,
                "stage": trace_step["stage"],
                "action": stage_labels.get(trace_step["stage"], trace_step["stage"]),
                "status": trace_step["status"],
                "detail": {key: value for key, value in trace_step.items()
                           if key not in ("stage", "status")},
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
            reference_tool_trace=result.get("tool_trace", []))
        rows.append((q, g))
        events.append({
            "题目编号": tid,
            "时点秒": beat["as_of_s"],
            "状态": expected,
            "交战条件": condition,
            "故障注入": faults,
            "决策结论": detailed_answer["决策状态"],
        })
    return rows, events
