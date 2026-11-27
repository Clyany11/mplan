# -*- coding: utf-8 -*-
"""L4 题干渲染器 + 泄漏检查器（MPlanRAG Decision Dataset v3.2 路线B，阶段5）。

职责（任务书 §六/§八）：
1. 把每个演训事件确定性渲染为中文题干（Question），与 Gold（Oracle 标准答案
   及其元数据）严格分离；
2. 题干必须携带：攻击方平台名、防守方平台名、威胁装备名、交战距离、时点、
   事件目标、叙事背景四要素（攻/防平台名 + 攻/防部署位置）；
3. 题干严禁泄漏：答案拦截器名/编号、并列候选名/编号、决策状态词、规则编号
   （R1..R16）、优先级层级数值、排序/advisory 阈值（RCS、“双发齐射”等）、
   answer_text 任何片段；
4. 题面中的状态变化/链路中断一律以脱敏散文描述（不含被移除装备编号），
   原始 overlay/fault 定义只进 Gold 侧（供 Oracle 独立复算）。

确定性：无随机源，同一事件输入永远渲染出同一题干。LLM 改写层（可选，
见 prompts/l4_question_writer_system.txt）只做风格化改写，不参与 Gold。
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence

# ------------------------------------------------------------------ 常量

THREAT_CLASS_CN = {
    "manned_aircraft": "有人驾驶飞机类目标",
    "cruise_missile": "巡航导弹类目标",
    "ballistic_missile": "弹道导弹类目标",
    "hypersonic_glide": "高超音速滑翔武器类目标",
    "air_to_surface_missile": "空对地导弹类目标",
    "guided_bomb": "制导炸弹类目标",
    "uav": "无人机类目标",
    "loitering_munition": "巡飞弹类目标",
    "rocket_artillery": "火箭炮弹药类目标",
    "mortar_round": "迫击炮弹类目标",
    "anti_radiation_missile": "反辐射导弹类目标",
    "anti_ship_missile": "反舰导弹类目标",
    "decoy_jammer": "诱饵/电子干扰装置",
    "asw_weapon": "反潜武器",
    "torpedo": "鱼雷",
}

DECISION_STATUS_CN = {
    "UNIQUE_CANDIDATE": "存在唯一最优拦截候选",
    "AMBIGUOUS": "多个候选排序完全并列，无法给出唯一答案",
    "NO_ELIGIBLE_RESOURCE": "当前不存在任何合格的拦截资源",
    "THREAT_NOT_INTERCEPTABLE": "该威胁不属于可拦截类别，不应给出拦截方案",
    "INSUFFICIENT_EVIDENCE": "必需数据源不可用，证据不足，无法完成拦截决策",
    "INVALID_CONDITION": "事件条件无效（数据集缺陷，不应出现）",
}

FAULT_SOURCE_CN = {
    "mysql": "MySQL 关系数据库",
    "neo4j": "Neo4j 图数据库",
    "rules": "拦截规则文件服务",
}

# 题干泄漏时的确定性兜底任务目标（task_kind -> 脱敏目标）。
# 现仅 F4 下界审核的目标里嵌有具体武器名，若该武器恰为本题 Gold（或并列
# 候选）则换用脱敏版本；其余 task_kind 一旦泄漏直接报错（数据集缺陷）。
FALLBACK_GOALS = {
    "constraint_min_boundary":
        "检验拦截武器射程下界边界：交战距离恰为防守方某型拦截武器最小射程时的拦截决策",
    "constraint_under_boundary":
        "检验拦截武器射程下界边界：交战距离略低于防守方某型拦截武器最小射程时的拦截决策",
}

# ------------------------------------------------------------------ 泄漏检查

# 规则编号 R1..R16（前后不能是字母数字，避免误伤 RM31、S-400 之类编号）
_RULE_ID_RE = re.compile(r"(?<![A-Za-z0-9])R(1[0-6]|[1-9])(?![0-9A-Za-z])")
# 优先级层级数值（"第2层"/"层级2"/"tier 2"）
_TIER_NUM_RE = re.compile(
    r"(第\s*[1-9]\s*[层级])|(层级\s*[:：]?\s*[1-9])|([Tt]ier\s*[:：]?\s*[1-9])")
# 排序/advisory 阈值关键词（RCS、雷达截面积、双发齐射）
_THRESHOLD_TOKENS = ("RCS", "雷达截面积", "双发齐射")
# answer_text 特征片段（结论性措辞不得出现在题面）
_ANSWER_PHRASE_TOKENS = ("应优先采取", "对应的拦截层，调用")

FORBIDDEN_STATUS_TOKENS = (
    "UNIQUE_CANDIDATE", "AMBIGUOUS", "NO_ELIGIBLE_RESOURCE",
    "THREAT_NOT_INTERCEPTABLE", "INSUFFICIENT_EVIDENCE", "INVALID_CONDITION",
)


def check_leakage(question: str, oracle_result: dict,
                  extra_forbidden_names: Sequence[str] = ()) -> List[str]:
    """检查题干是否泄漏 Gold 内容，返回违例描述列表（空列表 = 通过）。

    检查项（任务书 §八题面禁含物）：
      1. 答案拦截器名/编号（interceptor_name / interceptor_id /
         unique_candidate_id）与并列候选编号（ambiguous_candidate_ids，
         候选名经 extra_forbidden_names 传入）；
      2. 决策状态词（英文原词，中文题面不应出现）；
      3. 规则编号 R1..R16；
      4. 优先级层级数值（第N层 / 层级N / tier N）；
      5. 排序/advisory 阈值（RCS、雷达截面积、双发齐射）；
      6. answer_text 任何片段（含“应优先采取…对应的拦截层”结论性表述）。
    """
    violations: List[str] = []

    # 1. Gold 拦截器名/编号 + 并列候选
    forbidden: List[str] = []
    for key in ("interceptor_name", "interceptor_id", "unique_candidate_id"):
        value = oracle_result.get(key)
        if value:
            forbidden.append(str(value))
    forbidden.extend(str(cid) for cid in
                     (oracle_result.get("ambiguous_candidate_ids") or []))
    forbidden.extend(str(name) for name in extra_forbidden_names)
    for token in forbidden:
        if token and token in question:
            violations.append(f"泄漏Gold武器名/编号: {token}")

    # 2. 决策状态词
    for token in FORBIDDEN_STATUS_TOKENS:
        if token in question:
            violations.append(f"泄漏决策状态词: {token}")

    # 3. 规则编号
    match = _RULE_ID_RE.search(question)
    if match:
        violations.append(f"泄漏规则编号: {match.group(0)}")

    # 4. 层级数值
    match = _TIER_NUM_RE.search(question)
    if match:
        violations.append(f"泄漏优先级层级数值: {match.group(0)}")

    # 5. 排序/advisory 阈值关键词
    for token in _THRESHOLD_TOKENS:
        if token.lower() in question.lower():
            violations.append(f"泄漏排序/advisory阈值词: {token}")

    # 6. answer_text 特征片段 / 完整答案
    for token in _ANSWER_PHRASE_TOKENS:
        if token in question:
            violations.append("泄漏answer_text特征片段: %s" % token)
    answer_text = oracle_result.get("answer_text")
    if answer_text and answer_text in question:
        violations.append("泄漏answer_text全文")

    return violations


# ------------------------------------------------------------------ 渲染辅助

def _fmt_km(distance) -> str:
    """距离确定性格式化：%g 去多余小数（1.0 -> '1'，4.9 -> '4.9'）。"""
    return "%g" % float(distance)


def _fmt_clock(as_of_s: int) -> str:
    if int(as_of_s) == 0:
        return "当前为演训初始时点（开局后 0 秒）"
    return "当前演训时点为开局后 %d 秒" % int(as_of_s)


def _overlay_prose(overlay: dict, condition: dict) -> str:
    """overlay 的脱敏散文描述：只讲变更事实，绝不点名被移除/新增装备。"""
    visible_at = int(overlay.get("visible_at_s", 0))
    side = ("防守方" if overlay.get("target_id") ==
            condition["defender_platform"]["id"] else "攻击方")
    kind = overlay.get("kind")
    if kind == "loadout":
        changes = overlay.get("changes") or {}
        if changes.get("remove") and side == "防守方":
            return ("T+%d 秒起，防守方挂载清单发生变更，部分拦截资源不再可用"
                    % visible_at)
        return "T+%d 秒起，%s挂载清单发生变更（完成弹药补充或换装）" % (
            visible_at, side)
    if kind == "deployment":
        return "T+%d 秒起，%s部署位置发生调整" % (visible_at, side)
    return "T+%d 秒起，战场状态发生变更" % visible_at


def _fault_prose(fault: dict) -> str:
    """链路故障散文描述（窗口时间可见，属战场公开事实而非答案）。"""
    source_cn = FAULT_SOURCE_CN.get(fault["source"], str(fault["source"]))
    return "%s自 T+%d 秒至 T+%d 秒中断（%s）" % (
        source_cn, int(fault["from_s"]), int(fault["until_s"]),
        fault.get("reason", "数据链路中断"))


def _visible_overlays(event: dict) -> List[dict]:
    as_of = int(event["as_of_s"])
    overlays = [ov for ov in event.get("scenario_overlays") or []
                if int(ov.get("visible_at_s", 0)) <= as_of]
    return sorted(overlays,
                  key=lambda ov: (int(ov.get("visible_at_s", 0)),
                                  str(ov.get("overlay_id", ""))))


def _visible_faults(event: dict) -> List[dict]:
    faults = list(event.get("scenario_faults") or [])
    return sorted(faults, key=lambda ft: (int(ft["from_s"]),
                                          int(ft["until_s"]),
                                          str(ft["source"])))


def build_question_text(event: dict, question_goal: str) -> str:
    """确定性渲染中文题干（纯函数：同一事件 + 同一目标 -> 同一题干）。"""
    cond = event["condition"]
    narrative = event["narrative"]
    threat = cond["main_threat_equipment"]
    threat_cn = THREAT_CLASS_CN.get(threat["threat_class"], "来袭目标")
    distance = _fmt_km(cond["engagement_distance_km"])
    attacker = narrative["attacker_name"]
    defender = narrative["defender_name"]

    lines = [
        ("演训背景：红蓝对抗演训中，蓝方平台“%s”自“%s”方向发起行动，"
         "红方平台“%s”部署于“%s”。"
         % (attacker, narrative["attacker_location"],
            defender, narrative["defender_location"])),
        "时点：%s。" % _fmt_clock(event["as_of_s"]),
    ]

    overlays = _visible_overlays(event)
    if overlays:
        lines.append("状态变化：%s。" % "。".join(
            _overlay_prose(ov, cond) for ov in overlays))
    faults = _visible_faults(event)
    if faults:
        lines.append("链路状态：%s。" % "。".join(
            _fault_prose(ft) for ft in faults))

    lines.append(
        ("事件：蓝方平台“%s”现以“%s”（%s）对红方平台“%s”构成主要威胁，"
         "双方交战距离约 %s 公里。"
         % (attacker, threat["name"], threat_cn, defender, distance)))
    lines.append(
        ("任务：%s。请综合 MySQL 装备与挂载登记、Neo4j 部署关系和"
         "拦截规则文件完成本事件判定。" % question_goal))
    return "\n".join(lines)


# ------------------------------------------------------------------ 渲染器

# Gold 侧字段（从 oracle_result 复制；candidate_audit/decision_trace 可由
# Oracle + 场景定义随时复算，不入数据集）
_GOLD_FIELDS = (
    "decision_status", "answer_text", "interceptor_id", "interceptor_name",
    "interceptor_class", "unique_candidate_id", "ambiguous_candidate_ids",
    "dual_salvo", "rule_refs", "rank", "ranking", "evidence_refs",
    "threat_id", "threat_class", "engagement_distance_km",
    "platform_distance_km", "data_completeness", "oracle_version",
)

# Question 侧样本字段（题面可见，绝不包含 Gold 专有内容）
_SAMPLE_KEYS = ("task_id", "level", "scenario_id", "family", "family_cn",
                "task_kind", "event_index", "as_of_s", "question",
                "question_goal", "goal_sanitized", "condition", "narrative",
                "required_sources", "allowed_tools", "gold")


class L4QuestionWriter:
    """把 L4 场景事件渲染为 Question/Gold 分离的 QA 样本（确定性）。"""

    def __init__(self, store):
        self.store = store

    # -------------------------------------------------------------- 单条

    def _ambiguous_names(self, oracle_result: dict) -> List[str]:
        names = []
        for cid in oracle_result.get("ambiguous_candidate_ids") or []:
            try:
                names.append(self.store.equipment(cid)["name"])
            except KeyError:
                continue
        return names

    def _leaks(self, question: str, oracle_result: dict) -> List[str]:
        return check_leakage(question, oracle_result,
                             extra_forbidden_names=self._ambiguous_names(
                                 oracle_result))

    def write_qa_pair(self, scenario: dict, event: dict) -> dict:
        oracle = event["oracle_result"]
        goal = event.get("question_goal", "")
        goal_sanitized = False

        question = build_question_text(event, goal)
        violations = self._leaks(question, oracle)
        if violations:
            # 仅允许 F4 下界审核的武器名兜底脱敏；其余泄漏一律视为数据集缺陷
            fallback = FALLBACK_GOALS.get(event["task_kind"])
            if fallback is None:
                raise RuntimeError(
                    "题干泄漏且无兜底模板 task=%s: %s"
                    % (event.get("event_index"), violations))
            goal, goal_sanitized = fallback, True
            question = build_question_text(event, goal)
            violations = self._leaks(question, oracle)
            if violations:
                raise RuntimeError(
                    "兜底脱敏后题干仍泄漏 task=%s: %s"
                    % (event.get("event_index"), violations))

        gold = {key: oracle.get(key) for key in _GOLD_FIELDS}
        gold["decision_status_cn"] = DECISION_STATUS_CN.get(
            oracle["decision_status"], oracle["decision_status"])
        gold["as_of_s"] = int(event["as_of_s"])
        # 场景状态定义只进 Gold 侧（changes.remove 等含 Gold 装备编号，
        # 属复算用标准答案的一部分，严禁出现在题面）
        gold["scenario_overlays"] = list(event.get("scenario_overlays") or [])
        gold["scenario_faults"] = list(event.get("scenario_faults") or [])
        gold["answer_format"] = self._answer_format(oracle["decision_status"])

        return {
            "task_id": "%s_L4_%02d" % (scenario["scenario_id"],
                                       event["event_index"]),
            "level": "L4",
            "scenario_id": scenario["scenario_id"],
            "family": scenario["family"],
            "family_cn": scenario["family_cn"],
            "task_kind": event["task_kind"],
            "event_index": event["event_index"],
            "as_of_s": int(event["as_of_s"]),
            "question": question,
            "question_goal": goal,
            "goal_sanitized": goal_sanitized,
            "condition": event["condition"],
            "narrative": event["narrative"],
            "required_sources": list(event["required_sources"]),
            "allowed_tools": list(event["allowed_tools"]),
            "gold": gold,
        }

    @staticmethod
    def _answer_format(status: str) -> str:
        """评分口径说明：不同决策状态对应的标准答案形态。"""
        return {
            "UNIQUE_CANDIDATE":
                "给出唯一最优拦截层与拦截武器名称（answer_text）",
            "AMBIGUOUS":
                "指出存在排序完全并列的多个候选，不能给出唯一答案",
            "NO_ELIGIBLE_RESOURCE":
                "指出当前不存在任何合格拦截资源",
            "THREAT_NOT_INTERCEPTABLE":
                "指出该威胁类别不可拦截，不应给出拦截方案",
            "INSUFFICIENT_EVIDENCE":
                "指出必需数据源不可用、证据不足，不能完成拦截决策",
            "INVALID_CONDITION": "（无效事件，不应出现）",
        }.get(status, status)

    # -------------------------------------------------------------- 批量

    def write_scenario(self, scenario: dict) -> List[dict]:
        return [self.write_qa_pair(scenario, event)
                for event in scenario["events"]]

    def write_all(self, scenarios: List[dict]) -> List[dict]:
        samples: List[dict] = []
        for scenario in scenarios:
            samples.extend(self.write_scenario(scenario))
        return samples
