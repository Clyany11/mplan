"""DecisionEvaluator: 4D coverage, contradiction, and subtask-aware replanning evaluator."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from .prompt import DECISION_EVALUATOR_PROMPT

try:
    from ..memory.working_memory import WorkingMemory
except ImportError:  # pragma: no cover
    WorkingMemory = None  # type: ignore

# Level-specific importance weights across (entity, attribute, relation, rule)
LEVEL_WEIGHTS: Dict[str, Dict[str, float]] = {
    "L1": {"entity": 0.30, "attribute": 0.40, "relation": 0.20, "rule": 0.10},
    "L2": {"entity": 0.25, "attribute": 0.25, "relation": 0.40, "rule": 0.10},
    "L3": {"entity": 0.20, "attribute": 0.25, "relation": 0.30, "rule": 0.25},
    "L4": {"entity": 0.20, "attribute": 0.20, "relation": 0.30, "rule": 0.30},
}


class DecisionEvaluator:
    """Evaluates overall task completion, current subtask execution, 4D coverage, and replanning needs."""

    def __init__(
        self,
        llm: Any = None,
        use_llm: bool = True,
        min_coverage_threshold: float = 0.75,
        level: str = "L3",
    ):
        self.llm = llm
        self.use_llm = use_llm and (llm is not None)
        self.min_coverage_threshold = min_coverage_threshold
        self.default_level = (level or "L3").upper()

    # ------------------------------------------------------------------
    # Public Entrypoint
    # ------------------------------------------------------------------

    def evaluate(
        self,
        question: str,
        intermediate_steps: List[Tuple[Any, str]],
        working_memory: Any = None,
        available_tools: Optional[List[str]] = None,
        level: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Evaluate overall progress, subtask state, 4D coverage, contradictions, and replanning."""
        eff_level = (level or getattr(working_memory, "level", None) or self.default_level).upper()
        if eff_level not in LEVEL_WEIGHTS:
            eff_level = "L3"

        rule_eval = self._deterministic_evaluate(
            question=question,
            intermediate_steps=intermediate_steps,
            working_memory=working_memory,
            available_tools=available_tools,
            level=eff_level,
        )

        if self.use_llm and len(intermediate_steps) >= 1:
            llm_eval = self._llm_evaluate(
                question=question,
                intermediate_steps=intermediate_steps,
                working_memory=working_memory,
                available_tools=available_tools,
                level=eff_level,
            )
            if llm_eval is not None:
                return self._fuse_evaluations(rule_eval, llm_eval, eff_level)

        return rule_eval

    # ------------------------------------------------------------------
    # Deterministic Structural & 4D Coverage Audit
    # ------------------------------------------------------------------

    def _deterministic_evaluate(
        self,
        question: str,
        intermediate_steps: List[Tuple[Any, str]],
        working_memory: Any,
        available_tools: Optional[List[str]],
        level: str,
    ) -> Dict[str, Any]:
        wm = working_memory
        avail = set(available_tools or [])

        # Gather tool step breakdown directly from WorkingMemory if available, else raw steps
        if wm is not None and hasattr(wm, "steps") and wm.steps:
            steps = wm.steps
            ok_steps = [s for s in steps if s.obs_status == "ok_with_data"]
            err_steps = [s for s in steps if s.obs_status == "tool_error"]
            empty_steps = [s for s in steps if s.obs_status == "empty_result"]
            think_steps = [s for s in steps if s.obs_status == "self_thinking"]
            used_tools = {s.tool for s in ok_steps}
            last_obs_status = steps[-1].obs_status
            subtask_status = wm.get_current_subtask_status() if hasattr(wm, "get_current_subtask_status") else {}
            overall_progress = wm.get_overall_progress() if hasattr(wm, "get_overall_progress") else {}
        else:
            ok_steps = [s for s in intermediate_steps if s and getattr(s[0], "tool", "") != "Self thinking" and str(s[1] or "").strip()]
            err_steps = []
            empty_steps = []
            think_steps = [s for s in intermediate_steps if s and getattr(s[0], "tool", "") == "Self thinking"]
            used_tools = {getattr(s[0], "tool", "") for s in ok_steps}
            last_obs_status = "ok_with_data" if ok_steps else "pending"
            subtask_status = {
                "has_plan": False,
                "current_index": len(intermediate_steps),
                "total_subtasks": 0,
                "description": "当前推理步骤",
                "status": "in_progress" if intermediate_steps else "pending",
                "last_obs_status": last_obs_status,
                "needs_retry_or_replan": False,
            }
            overall_progress = {
                "total_subtasks": 0,
                "done_subtasks": 0,
                "progress_ratio": min(1.0, len(ok_steps) / 2.0) if ok_steps else 0.0,
                "total_steps": len(intermediate_steps),
                "ok_steps": len(ok_steps),
                "error_steps": 0,
                "empty_steps": 0,
                "replan_count": 0,
            }

        missing: List[str] = []
        contradictions: List[str] = []
        replan_triggers: List[str] = []

        # --------------------------------------------------------------
        # Dimension 1: Entity coverage
        # --------------------------------------------------------------
        if wm is not None and hasattr(wm, "entity_coverage"):
            entity_score = float(wm.entity_coverage())
            q_ents = getattr(wm, "question_entities", []) or []
            pending_ents = [e for e in q_ents if not wm._entity_is_covered(e)]
        else:
            entity_score = 1.0 if ok_steps else 0.0
            q_ents = []
            pending_ents = []

        if pending_ents:
            missing.append(f"实体信息未查实: {', '.join(pending_ents[:5])}")
        entity_dim = {
            "score": round(entity_score, 3),
            "covered": entity_score >= 0.8 or (not q_ents and len(ok_steps) > 0),
            "detail": (
                f"核心实体 {len(q_ents) - len(pending_ents)}/{len(q_ents)} 已获有效工具结果"
                if q_ents
                else f"无显式实体编号，有效查询步数={len(ok_steps)}"
            ),
        }

        # --------------------------------------------------------------
        # Dimension 2: Attribute coverage
        # --------------------------------------------------------------
        fact_count = len(getattr(wm, "confirmed_facts", {})) if wm is not None else 0
        obs_attrs = getattr(wm, "observed_attributes", set()) if wm is not None else set()
        needs_rdb = any(
            kw in question
            for kw in ("射程", "速度", "马赫", "高度", "挂载", "数量", "拦截", "探测", "精度", "range", "mach", "loadout", "equip", "雷达")
        ) or level in ("L1", "L3", "L4")

        has_rdb_ok = "Relational DB" in used_tools
        if needs_rdb and not has_rdb_ok and ("Relational DB" in avail or not avail):
            attr_score = 0.25 if fact_count > 0 else 0.0
            missing.append("属性信息缺失：尚未从 Relational DB (MySQL) 查实平台/装备属性与挂载数量")
        elif fact_count >= 4 or (has_rdb_ok and len(obs_attrs) >= 2):
            attr_score = 1.0
        elif fact_count >= 1 or len(ok_steps) >= 1:
            attr_score = 0.65
        else:
            attr_score = 0.0
            missing.append("属性信息缺失：尚未获取任何物理参数或数值事实")

        attribute_dim = {
            "score": round(attr_score, 3),
            "covered": attr_score >= 0.75,
            "detail": f"已提取结构化事实 {fact_count} 条，属性字段 {len(obs_attrs)} 种",
        }

        # --------------------------------------------------------------
        # Dimension 3: Relation coverage
        # --------------------------------------------------------------
        obs_rels = getattr(wm, "observed_relations", set()) if wm is not None else set()
        needs_graph = any(
            kw in question
            for kw in ("部署", "位置", "点位", "距离", "公里", "防区", "遮挡", "视线", "浅水", "威胁区", "航道", "海域", "海区", "LOC-", "覆盖", "掩护")
        ) or level in ("L2", "L3", "L4")

        has_gdb_ok = "Graph DB" in used_tools
        if needs_graph and not has_gdb_ok and ("Graph DB" in avail or not avail):
            rel_score = 0.3 if obs_rels else 0.0
            missing.append("空间/拓扑关系缺失：尚未从 Graph DB (Neo4j) 验证 DEPLOYED_AT、距离或环境阻碍边")
        elif needs_rdb and needs_graph:
            rel_hits = (1 if has_gdb_ok else 0) + (1 if has_rdb_ok else 0)
            rel_score = rel_hits / 2.0
            if has_gdb_ok and has_rdb_ok and not obs_rels:
                rel_score = 0.75
        elif len(obs_rels) >= 1 or len(ok_steps) >= 1:
            rel_score = 1.0
        else:
            rel_score = 0.0
            missing.append("关系信息缺失：尚未探明挂载或部署关联关系")

        relation_dim = {
            "score": round(rel_score, 3),
            "covered": rel_score >= 0.75,
            "detail": f"已验证关系集合: {sorted(obs_rels) if obs_rels else '暂无'}",
        }

        # --------------------------------------------------------------
        # Dimension 4: Rule & scenario coverage
        # --------------------------------------------------------------
        obs_rules = getattr(wm, "observed_rules", set()) if wm is not None else set()
        q_rules = getattr(wm, "question_rules", []) if wm is not None else []
        rule_tool_used = any(t.startswith("rules.") for t in used_tools)
        scenario_tools_avail = [t for t in avail if t.startswith("scenario.")]
        scenario_tools_used = [t for t in used_tools if t.startswith("scenario.")]

        needs_rule_check = level in ("L3", "L4") or bool(q_rules) or any(
            kw in question for kw in ("规则", "能否", "是否允许", "合法", "违反", "可行", "判定", "优先级", "拦截", "突防")
        )
        needs_scenario_check = level == "L4" or any(
            t in avail for t in ("scenario.observation_lookup", "scenario.source_status_lookup")
        ) and any(
            kw in question for kw in ("观测", "故障", "中断", "突发", "动态", "告警", "冲突", "SCN_", "TRK-", "WAVE-", "LRAD-")
        )

        rule_parts: List[float] = []
        if needs_rule_check:
            if rule_tool_used or (q_rules and all(r in obs_rules for r in q_rules)):
                rule_parts.append(1.0)
            elif "rules.lookup" in avail:
                rule_parts.append(0.35 if think_steps else 0.1)
                missing.append("规则信息缺失：L3/L4 判定问题建议先调用 rules.lookup 核对交战规则与精度条件")
            else:
                # L1/L2 or when rules tool is intentionally absent
                rule_parts.append(1.0 if len(ok_steps) >= 1 else 0.0)
        else:
            rule_parts.append(1.0 if len(ok_steps) >= 1 else 0.0)

        if needs_scenario_check and scenario_tools_avail:
            if scenario_tools_used:
                rule_parts.append(1.0)
            else:
                rule_parts.append(0.0)
                missing.append(
                    f"动态态势信息缺失：尚未调用场景工具（可用: {', '.join(sorted(scenario_tools_avail))}）"
                )

        rule_score = sum(rule_parts) / len(rule_parts) if rule_parts else 1.0
        rule_dim = {
            "score": round(rule_score, 3),
            "covered": rule_score >= 0.75,
            "detail": (
                f"规则工具={'已调用' if rule_tool_used else '未调用'}, "
                f"已查规则={sorted(obs_rules)}, 场景工具={sorted(scenario_tools_used)}"
            ),
        }

        # --------------------------------------------------------------
        # Contradictions & Data Anomalies
        # --------------------------------------------------------------
        if wm is not None and getattr(wm, "conflicts", None):
            contradictions.extend(wm.conflicts)

        # Check for scenario-level contradictions or outages reported in tool observations
        has_source_outage = False
        has_obs_conflict = False
        for s in ok_steps:
            obs_txt = getattr(s, "observation", "") if hasattr(s, "observation") else str(s[1])
            low_obs = obs_txt.lower()
            if "outage" in low_obs or "数据源故障" in obs_txt or "中断" in obs_txt or "offline" in low_obs:
                has_source_outage = True
            if "conflict" in low_obs and ("observation" in low_obs or "矛盾" in obs_txt or "不一致" in obs_txt):
                has_obs_conflict = True
                contradictions.append("动态场景观测记录之间存在多源报告不一致（需按规则判定置信度/上报异常）")

        # Deduplicate preserving order
        contradictions = list(dict.fromkeys(contradictions))

        # --------------------------------------------------------------
        # Tool errors / Empty results / Wrong-DB queries -> Replan triggers
        # --------------------------------------------------------------
        if err_steps:
            last_err = err_steps[-1]
            if "Graph DB" in last_err.tool and ("MOUNTS" in last_err.action_input or "Equipment" in last_err.action_input):
                replan_triggers.append(
                    "Neo4j 中不存在 :Equipment 或 :MOUNTS，请改用 Relational DB 查询 platform_loadout / equipment_catalog"
                )
            else:
                replan_triggers.append(
                    f"Step {last_err.step_idx} ({last_err.tool}) 执行出错，需修正查询语句或切换数据源"
                )
        if empty_steps:
            last_emp = empty_steps[-1]
            replan_triggers.append(
                f"Step {last_emp.step_idx} ({last_emp.tool}) 返回空结果，需检查 ID/名称过滤条件或换用其他查询途径"
            )

        if len(getattr(wm, "executed_queries", [])) != len(set(getattr(wm, "executed_queries", []))):
            replan_triggers.append("检测到重复查询，请勿重复相同检索，改查缺失维度或切换工具")

        if subtask_status.get("needs_retry_or_replan") and not replan_triggers:
            replan_triggers.append("当前子任务最近一次观察无效，需要调整检索策略")

        # --------------------------------------------------------------
        # Aggregate Weighted Score & Decision Readiness
        # --------------------------------------------------------------
        weights = LEVEL_WEIGHTS[level]
        coverage_score = (
            weights["entity"] * entity_dim["score"]
            + weights["attribute"] * attribute_dim["score"]
            + weights["relation"] * relation_dim["score"]
            + weights["rule"] * rule_dim["score"]
        )
        # Penalize unresolved factual contradictions (unless scenario source outage / observation conflict already audited)
        if contradictions and not (has_source_outage or has_obs_conflict):
            coverage_score = max(0.0, coverage_score - 0.15)
        coverage_score = round(min(1.0, max(0.0, coverage_score)), 3)

        # Subtask completeness check: if plan exists and unfinished pending subtasks remain
        plan_incomplete = (
            subtask_status.get("has_plan")
            and overall_progress.get("total_subtasks", 0) > 1
            and (overall_progress.get("done_subtasks", 0) + (1 if subtask_status.get("evidence_count", 0) > 0 else 0))
            < overall_progress.get("total_subtasks", 0)
        )
        if plan_incomplete and missing:
            replan_triggers.append(
                f"计划共 {overall_progress['total_subtasks']} 步，仅完成 {overall_progress['done_subtasks']} 步，仍有前置子任务未完成"
            )

        ready_to_decide = (
            len(ok_steps) >= 1
            and coverage_score >= self.min_coverage_threshold
            and entity_dim["covered"]
            and attribute_dim["covered"]
            and relation_dim["covered"]
            and rule_dim["covered"]
            and last_obs_status not in ("tool_error",)
            and (not contradictions or has_source_outage or has_obs_conflict)
        )

        # Lawful terminal state: source outage detected after scenario lookup + basic context
        if has_source_outage and scenario_tools_used and entity_dim["score"] >= 0.5:
            ready_to_decide = True

        replan_needed = (not ready_to_decide) and (
            bool(replan_triggers)
            or len(missing) > 0
            or (len(steps) if wm is not None and hasattr(wm, "steps") else len(intermediate_steps)) >= 2
        )

        if ready_to_decide:
            replan_needed = False
            replan_suggestion = "四维关键信息与子任务均已满足决策要求，无需重规划，请综合事实直接输出 Final Answer。"
        else:
            suggestions = replan_triggers + [f"补充检索：{m}" for m in missing]
            replan_suggestion = "；".join(suggestions[:3]) if suggestions else "请按计划继续推进下一个检索子任务。"

        confidence = round(min(0.95, 0.55 + 0.35 * coverage_score), 2)
        if contradictions and not (has_source_outage or has_obs_conflict):
            confidence = round(max(0.3, confidence - 0.2), 2)

        return {
            "level": level,
            "overall_progress": overall_progress,
            "subtask_status": subtask_status,
            "coverage_score": coverage_score,
            "dimensions": {
                "entity": entity_dim,
                "attribute": attribute_dim,
                "relation": relation_dim,
                "rule": rule_dim,
            },
            # Legacy compatibility key
            "dimension_scores": {
                "entity_coverage": entity_dim["score"],
                "attribute_coverage": attribute_dim["score"],
                "relation_coverage": relation_dim["score"],
                "rule_coverage": rule_dim["score"],
            },
            "missing_info": list(dict.fromkeys(missing)),
            "contradictions": contradictions,
            "ready_to_decide": ready_to_decide,
            "replan_needed": replan_needed,
            "replan_suggestion": replan_suggestion,
            "confidence": confidence,
            "reason": (
                f"[{level}] 综合覆盖度 {coverage_score:.2f} "
                f"(实体={entity_dim['score']:.2f}, 属性={attribute_dim['score']:.2f}, "
                f"关系={relation_dim['score']:.2f}, 规则={rule_dim['score']:.2f})，"
                + ("已满足决策条件" if ready_to_decide else f"缺失 {len(missing)} 项，建议继续/重规划")
            ),
            "evaluator_mode": "rule",
        }

    # ------------------------------------------------------------------
    # LLM-Assisted Evaluation & Conservative Fusion
    # ------------------------------------------------------------------

    def _llm_evaluate(
        self,
        question: str,
        intermediate_steps: List[Tuple[Any, str]],
        working_memory: Any,
        available_tools: Optional[List[str]],
        level: str,
    ) -> Optional[Dict[str, Any]]:
        try:
            history_lines: List[str] = []
            for idx, (action, obs) in enumerate(intermediate_steps, start=1):
                tool_name = getattr(action, "tool", "Unknown")
                tool_input = str(getattr(action, "tool_input", ""))[:260]
                obs_preview = str(obs or "")[:360]
                history_lines.append(
                    f"[Step {idx}] Tool={tool_name}\n  Input={tool_input}\n  Obs={obs_preview}"
                )

            wm_summary = (
                working_memory.to_context_string()
                if working_memory is not None and hasattr(working_memory, "to_context_string")
                else "无工作记忆"
            )
            prompt = DECISION_EVALUATOR_PROMPT.format(
                level=level,
                question=question,
                available_tools=", ".join(available_tools) if available_tools else "Graph DB, Relational DB, Self thinking",
                working_memory_summary=wm_summary,
                history_steps="\n\n".join(history_lines),
            )
            response = self.llm.invoke(prompt)
            content = response.content if hasattr(response, "content") else str(response)
            return self._parse_llm_response(content)
        except Exception:
            return None

    @staticmethod
    def _parse_llm_response(text: str) -> Optional[Dict[str, Any]]:
        json_match = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.DOTALL)
        raw = json_match.group(1) if json_match else text
        brace_match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not brace_match:
            return None
        try:
            data = json.loads(brace_match.group(0))
        except Exception:
            return None

        if not isinstance(data, dict) or "coverage_score" not in data:
            return None

        dim_cov = data.get("dimension_coverage") or {}
        norm_dims: Dict[str, Dict[str, Any]] = {}
        for dkey in ("entity", "attribute", "relation", "rule"):
            dval = dim_cov.get(dkey, {})
            if not isinstance(dval, dict):
                dval = {}
            norm_dims[dkey] = {
                "score": float(dval.get("score", data.get("coverage_score", 0.5))),
                "covered": bool(dval.get("covered", float(dval.get("score", 0.5)) >= 0.75)),
                "detail": str(dval.get("detail", "")),
            }

        return {
            "overall_progress_comment": str(data.get("overall_progress_comment", "")),
            "current_subtask_status": str(data.get("current_subtask_status", "in_progress")),
            "dimensions": norm_dims,
            "coverage_score": float(data.get("coverage_score", 0.5)),
            "missing_info": [str(x) for x in (data.get("missing_info") or []) if str(x).strip()],
            "contradictions": [str(x) for x in (data.get("contradictions") or []) if str(x).strip()],
            "ready_to_decide": bool(data.get("ready_to_decide", False)),
            "replan_needed": bool(data.get("replan_needed", not data.get("ready_to_decide", False))),
            "replan_suggestion": str(data.get("replan_suggestion", "")),
            "confidence": float(data.get("confidence", 0.75)),
            "reason": str(data.get("reason", "")),
            "evaluator_mode": "llm",
        }

    def _fuse_evaluations(
        self,
        rule_eval: Dict[str, Any],
        llm_eval: Dict[str, Any],
        level: str,
    ) -> Dict[str, Any]:
        """Fuse deterministic audit with LLM semantic judgment conservatively."""
        fused = dict(rule_eval)

        # Merge 4D scores conservatively (prevent LLM hallucinated 1.0 when deterministic audit caught gaps)
        fused_dims: Dict[str, Dict[str, Any]] = {}
        for dkey in ("entity", "attribute", "relation", "rule"):
            r_d = rule_eval["dimensions"][dkey]
            l_d = llm_eval["dimensions"][dkey]
            # Weighted blend, capped so hard missing DB evidence isn't masked
            blended_score = round(0.55 * r_d["score"] + 0.45 * l_d["score"], 3)
            if r_d["score"] == 0.0:
                blended_score = min(blended_score, 0.35)
            fused_dims[dkey] = {
                "score": blended_score,
                "covered": bool(r_d["covered"] and l_d["covered"]),
                "detail": l_d["detail"] or r_d["detail"],
            }

        weights = LEVEL_WEIGHTS[level]
        fused_score = round(
            sum(weights[k] * fused_dims[k]["score"] for k in ("entity", "attribute", "relation", "rule")),
            3,
        )

        # Merge missing items and contradictions
        merged_missing = list(
            dict.fromkeys(rule_eval.get("missing_info", []) + llm_eval.get("missing_info", []))
        )
        merged_contradictions = list(
            dict.fromkeys(rule_eval.get("contradictions", []) + llm_eval.get("contradictions", []))
        )

        # Ready ONLY when both structural checks and semantic LLM checks agree and score crosses threshold
        ready = bool(
            rule_eval["ready_to_decide"]
            and llm_eval["ready_to_decide"]
            and fused_score >= self.min_coverage_threshold
        )

        replan_needed = (not ready) and bool(
            rule_eval["replan_needed"] or llm_eval["replan_needed"] or merged_missing
        )

        replan_suggestion = (
            llm_eval.get("replan_suggestion")
            if llm_eval.get("replan_suggestion") and not ready
            else rule_eval.get("replan_suggestion", "")
        )
        if not ready and rule_eval.get("missing_info") and rule_eval["missing_info"][0] not in replan_suggestion:
            replan_suggestion = f"{rule_eval['replan_suggestion']}；{replan_suggestion}".strip("；")

        subtask_status = dict(rule_eval["subtask_status"])
        if llm_eval.get("current_subtask_status") in ("done", "in_progress", "blocked"):
            # If deterministic layer saw tool error / empty result, keep blocked warning
            if subtask_status.get("last_obs_status") in ("tool_error", "empty_result"):
                subtask_status["status"] = "blocked"
            elif subtask_status.get("status") != "done":
                subtask_status["llm_status"] = llm_eval["current_subtask_status"]

        fused.update(
            {
                "subtask_status": subtask_status,
                "coverage_score": fused_score,
                "dimensions": fused_dims,
                "dimension_scores": {
                    "entity_coverage": fused_dims["entity"]["score"],
                    "attribute_coverage": fused_dims["attribute"]["score"],
                    "relation_coverage": fused_dims["relation"]["score"],
                    "rule_coverage": fused_dims["rule"]["score"],
                },
                "missing_info": merged_missing[:8],
                "contradictions": merged_contradictions[:6],
                "ready_to_decide": ready,
                "replan_needed": replan_needed,
                "replan_suggestion": replan_suggestion,
                "confidence": round((rule_eval["confidence"] + llm_eval["confidence"]) / 2.0, 2),
                "reason": llm_eval.get("reason") or rule_eval["reason"],
                "overall_progress_comment": llm_eval.get("overall_progress_comment", ""),
                "evaluator_mode": "hybrid",
            }
        )
        return fused

    # ------------------------------------------------------------------
    # Scratchpad Feedback Formatter (fed directly back to Agent LLM)
    # ------------------------------------------------------------------

    def format_evaluation_for_scratchpad(self, evaluation: Dict[str, Any]) -> str:
        """Render structured evaluation feedback for injection into agent_scratchpad."""
        score = float(evaluation.get("coverage_score", 0.0))
        ready = bool(evaluation.get("ready_to_decide", False))
        replan_needed = bool(evaluation.get("replan_needed", False))
        dims = evaluation.get("dimensions", {})
        prog = evaluation.get("overall_progress", {})
        sub = evaluation.get("subtask_status", {})
        missing = evaluation.get("missing_info", [])
        contradictions = evaluation.get("contradictions", [])
        suggestion = evaluation.get("replan_suggestion", "")
        reason = evaluation.get("reason", "")

        status_icon = "✅ 可以决策" if ready else ("⚠️ 需要重规划/修正" if replan_needed else "🔍 需继续按计划检索")
        lines = [
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            f"【决策评估器反馈 (DecisionEvaluator)】状态: {status_icon} | 综合覆盖度: {score:.2f} | 是否可决策: {'是' if ready else '否'}",
            (
                f"  • 整体任务完成情况: 子任务完成 {prog.get('done_subtasks', 0)}/{prog.get('total_subtasks', 0)}"
                f" (总步数={prog.get('total_steps', 0)}, 有效={prog.get('ok_steps', 0)}, "
                f"报错={prog.get('error_steps', 0)}, 空结果={prog.get('empty_steps', 0)})"
            ),
            (
                f"  • 当前子任务状态: #{sub.get('current_index', 0)} [{sub.get('status', 'in_progress')}, "
                f"最近观察={sub.get('last_obs_status', 'none')}] {sub.get('description', '')}"
            ),
            (
                "  • 四维覆盖检查: "
                f"实体={'✓' if dims.get('entity', {}).get('covered') else '✗'}({dims.get('entity', {}).get('score', 0):.2f}) | "
                f"属性={'✓' if dims.get('attribute', {}).get('covered') else '✗'}({dims.get('attribute', {}).get('score', 0):.2f}) | "
                f"关系={'✓' if dims.get('relation', {}).get('covered') else '✗'}({dims.get('relation', {}).get('score', 0):.2f}) | "
                f"规则={'✓' if dims.get('rule', {}).get('covered') else '✗'}({dims.get('rule', {}).get('score', 0):.2f})"
            ),
        ]

        if missing:
            lines.append("  • 缺失信息:")
            for item in missing[:5]:
                lines.append(f"      - {item}")
        else:
            lines.append("  • 缺失信息: 无")

        if contradictions:
            lines.append("  • 矛盾/冲突告警:")
            for c in contradictions[:4]:
                lines.append(f"      ! {c}")
        else:
            lines.append("  • 矛盾/冲突检查: 未发现事实矛盾")

        if reason:
            lines.append(f"  • 评估说明: {reason}")
        if suggestion:
            lines.append(f"  • 行动建议: {suggestion}")
        if ready:
            lines.append("  >>> 数据与规则均已充分，请立即综合已获事实输出 Final Answer（勿再重复查询）。")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
        return "\n".join(lines)
