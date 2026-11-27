# -*- coding: utf-8 -*-
"""第四层：拦截决策（每场景四个判定时点，条件与答案全部由 Oracle 复算）。

题面只提供七要素（攻方平台、守方平台、攻方出发地点、防守地点、威胁装备
与类别、交战距离、判定时点）与输出字段提示；拦截结论必须由 Agent 自行
通过挂载关系、射程与优先级规则推导，不得在题面中出现。
"""
from __future__ import annotations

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
    for entry in audit:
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
        "威胁装备编号": threat_id,
        "威胁装备名称": threat["name"],
        "威胁类别": C.THREAT_CLASS_CN.get(threat_class, threat_class),
        "交战距离公里": condition["engagement_distance_km"],
        "平台距离公里": result["platform_distance_km"],
        "候选审核": _audit_rows(result["candidate_audit"]),
        "不可用数据源": _unavailable(faults, result["as_of_s"]),
    }


def _question_text(beat: dict, hint: str) -> str:
    return (
        "请查询本场景 T0+%d 秒时的打击波次与交战条件，依据平台挂载关系、"
        "拦截资源射程与拦截优先级规则，给出该时点的拦截决策。" % beat["as_of_s"]
        + hint
    )


def generate(facts: Facts, cast, beats: List[dict], oracle):
    rows = []
    events = []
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
        answer = _answer(facts, condition, result, faults, beat["threat"])
        hint = "请在答案中给出以下字段：" + "、".join(en_key(k) for k in answer) + "。"
        text = _question_text(beat, hint)
        answer["答题格式"] = hint
        kind = "拦截决策与优先级判定"
        tid = R.task_id(cast.scenario_id, 4, idx)
        q = R.question_row(cast.scenario_id, tid, 4, kind, beat["as_of_s"], text,
                           R.TOOLS_L4)
        refs = list(result["evidence_refs"])
        if beat["status"] == "I":
            refs.append("数据源故障:%s" % beat["fault_source"])
        rule_refs = list(result["rule_refs"])
        if beat["status"] == "I":
            rule_refs.append("D_SOURCE")
        g = R.gold_row(cast.scenario_id, tid, 4, kind, answer, refs, rule_refs,
                       ["mysql", "neo4j", "rules"], beat["as_of_s"])
        rows.append((q, g))
        events.append({
            "题目编号": tid,
            "时点秒": beat["as_of_s"],
            "状态": expected,
            "交战条件": condition,
            "故障注入": faults,
            "决策结论": answer["决策状态"],
        })
    return rows, events
