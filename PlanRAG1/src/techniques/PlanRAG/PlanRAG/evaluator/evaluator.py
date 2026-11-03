from __future__ import annotations

import json
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

from langchain.base_language import BaseLanguageModel
from langchain.chains.llm import LLMChain
from langchain.prompts.chat import (
    ChatPromptTemplate,
    HumanMessagePromptTemplate,
    SystemMessagePromptTemplate,
)

from .prompt import EVALUATOR_SYSTEM_PROMPT, EVALUATOR_HUMAN_TEMPLATE

try:
    from ..memory import WorkingMemory
except ImportError:
    WorkingMemory = None

_ENTITY_PATTERNS = [
    re.compile(r'\u201c([^\u201d]+)\u201d'),
    re.compile(r'\u300c([^\u300d]+)\u300d'),
    re.compile(r'"([^"]+)"'),
    re.compile(r"'([^']+)'"),
]

_MILITARY_CODE_PATTERN = re.compile(
    r'\b(?:BP|RP|BM|RM|BE|RE|LOC)[\-]?\d+'
)

_MILITARY_NAME_PATTERN = re.compile(
    r'(?:'
    r'鹰击[-\u4e00-\u9fff\d]*|'
    r'红旗[-\u4e00-\u9fff\d]*|'
    r'海红旗[-\u4e00-\u9fff\d]*|'
    r'萨德[-\u4e00-\u9fff]*|'
    r'爱国者[-\u4e00-\u9fff]*|'
    r'标准[-\u4e00-\u9fff\d]*|'
    r'战斧[-\u4e00-\u9fff]*|'
    r'鱼叉[-\u4e00-\u9fff]*|'
    r'HIMARS[-\u4e00-\u9fff]*|'
    r'LRASM|JASSM|JSM|NSM|GMLRS|SLAM-ER|AARGM|'
    r'Maverick|Hellfire|Brimstone|Storm[\s]Shadow|'
    r'KEPD|APKWS|JDAM|Tomahawk|PrSM|ATACMS|'
    r'AIM[-\w]*|AGM[-\w]*|RIM[-\w]*|SM-\d|'
    r'THAAD|PAC-\d|NASAMS|C-RAM|Stinger|AMRAAM|'
    r'S-400|S-300|S-500|'
    r'N\w*[\s]*Shield|Avenger|Sentinel|'
    r'\d{3}[型型]|'
    r'\d{2}[型型][\u4e00-\u9fff]*|'
    r'B-\d\w*|F-\d{1,2}\w*|P-\d\w*|E-\d\w*|MQ-\d\w*'
    r')'
)

_LEVEL_ENTITY_CATEGORIES = {
    "L1": {"equipment", "weapon", "attribute"},
    "L2": {"platform", "location", "deployment", "topology"},
    "L3": {"platform", "equipment", "weapon", "attribute", "target"},
    "L4": {"platform", "equipment", "weapon", "attribute", "rule", "decision"},
}


def _extract_entities_from_text(text: str) -> set:
    entities = set()
    for pattern in _ENTITY_PATTERNS:
        for match in pattern.findall(text):
            if match.strip():
                entities.add(match.strip())
    for match in _MILITARY_CODE_PATTERN.findall(text):
        entities.add(match)
    for match in _MILITARY_NAME_PATTERN.findall(text):
        entities.add(match)
    return entities


def _extract_key_attributes_from_question(question: str) -> set:
    attributes = set()
    attr_keywords = [
        "射程", "速度", "RCS", "制导", "guidance", "threat_class",
        "max_range", "min_range", "speed_mach", "speed_band",
        "engagement_layer", "interceptor_class", "preferred_targets",
        "trajectory", "flight_profile", "penetration",
        "launch_domain", "reaction_time", "kill_mechanism",
    ]
    for keyword in attr_keywords:
        if keyword.lower() in question.lower():
            attributes.add(keyword)
    return attributes


def _check_entity_in_text(entity: str, text: str) -> bool:
    entity_lower = entity.lower()
    text_lower = text.lower()
    if entity_lower in text_lower:
        return True
    if len(entity) > 4 and entity_lower[:4] in text_lower:
        return True
    return False


class DecisionEvaluator:

    def __init__(self, llm: Optional[BaseLanguageModel] = None):
        self.llm = llm
        self._eval_chain = None
        if llm is not None:
            self._init_llm_chain()

    def _init_llm_chain(self):
        messages = [
            SystemMessagePromptTemplate.from_template(EVALUATOR_SYSTEM_PROMPT),
            HumanMessagePromptTemplate.from_template(EVALUATOR_HUMAN_TEMPLATE),
        ]
        prompt = ChatPromptTemplate(
            input_variables=[
                "question", "rules", "current_step",
                "collected_data", "step_history",
            ],
            messages=messages,
            output_key="evaluation",
        )
        self._eval_chain = LLMChain(llm=self.llm, prompt=prompt)

    def evaluate(
        self,
        question: str,
        rules: str,
        intermediate_steps: List[Tuple[Any, str]],
        current_step: int = 0,
        working_memory: Any = None,
        available_tools: Optional[set] = None,
    ) -> Dict[str, Any]:
        rule_result = self._rule_based_evaluate(
            question, intermediate_steps, working_memory, available_tools
        )

        if rule_result["coverage_score"] >= 0.75:
            rule_result["method"] = "rule_based"
            return rule_result

        if self._eval_chain is not None:
            llm_result = self._llm_evaluate(
                question, rules, intermediate_steps, current_step
            )
            final_score = (
                0.4 * rule_result["coverage_score"]
                + 0.6 * llm_result["coverage_score"]
            )
            return {
                "method": "hybrid",
                "rule_score": rule_result["coverage_score"],
                "llm_score": llm_result["coverage_score"],
                "coverage_score": round(final_score, 4),
                "ready_to_decide": final_score >= 0.75,
                "dimension_scores": llm_result.get("dimension_scores", {}),
                "missing_aspects": llm_result.get("missing_aspects", []),
                "contradictions": llm_result.get("contradictions", []),
                "evaluation_reasoning": llm_result.get(
                    "evaluation_reasoning", ""
                ),
            }

        rule_result["method"] = "rule_based"
        return rule_result

    def _rule_based_evaluate(
        self,
        question: str,
        intermediate_steps: List[Tuple[Any, str]],
        working_memory: Any = None,
        available_tools: Optional[set] = None,
    ) -> Dict[str, Any]:
        question_entities = _extract_entities_from_text(question)
        key_attributes = _extract_key_attributes_from_question(question)

        collected_text = ""
        for _, observation in intermediate_steps:
            collected_text += str(observation) + "\n"

        if working_memory is not None and hasattr(working_memory, "entity_coverage"):
            entity_coverage = working_memory.entity_coverage()
        else:
            covered_entities = 0
            for entity in question_entities:
                if _check_entity_in_text(entity, collected_text):
                    covered_entities += 1
            entity_coverage = (
                covered_entities / len(question_entities)
                if question_entities
                else 1.0
            )

        if working_memory is not None and hasattr(working_memory, "executed_queries"):
            duplicate_count = 0
            executed = working_memory.executed_queries
            seen_sigs = set()
            for step in working_memory.steps:
                if step.query_signature in seen_sigs:
                    duplicate_count += 1
                seen_sigs.add(step.query_signature)
        else:
            duplicate_count = 0

        attribute_coverage = 0.0
        if key_attributes:
            covered_attrs = 0
            for attr in key_attributes:
                if attr.lower() in collected_text.lower():
                    covered_attrs += 1
            attribute_coverage = covered_attrs / len(key_attributes)
        else:
            attribute_coverage = 0.5

        if working_memory is not None and hasattr(working_memory, "confirmed_facts"):
            fact_count = len(working_memory.confirmed_facts)
            if fact_count >= 4:
                attribute_coverage = max(attribute_coverage, 0.9)
            elif fact_count >= 2:
                attribute_coverage = max(attribute_coverage, 0.7)
            elif fact_count >= 1:
                attribute_coverage = max(attribute_coverage, 0.6)

        has_self_thinking = False
        for action, _ in intermediate_steps:
            if getattr(action, "tool", str(action)) == "Self thinking":
                has_self_thinking = True
                break

        steps_count = len(intermediate_steps)
        relation_coverage = min(steps_count / 3.0, 1.0) if steps_count > 0 else 0.0

        rule_coverage = 0.5
        if steps_count >= 2:
            rule_coverage = min(steps_count / 4.0, 1.0)

        coverage_score = (
            0.25 * entity_coverage
            + 0.25 * attribute_coverage
            + 0.25 * relation_coverage
            + 0.25 * rule_coverage
        )

        if has_self_thinking and steps_count >= 4:
            coverage_score = max(coverage_score, 0.80)

        if steps_count >= 8:
            coverage_score = max(coverage_score, 0.90)

        if duplicate_count > 0:
            coverage_score = max(coverage_score - 0.05 * duplicate_count, 0.0)

        used_tools = set()
        for action, _ in intermediate_steps:
            tool_name = getattr(action, "tool", str(action))
            used_tools.add(tool_name)

        min_steps_for_decision = 3
        if steps_count < min_steps_for_decision:
            coverage_score = min(coverage_score, 0.74)

        missing = []
        if working_memory is not None and hasattr(working_memory, "pending_questions"):
            missing = working_memory.pending_questions[:5]
        else:
            for entity in question_entities:
                if not _check_entity_in_text(entity, collected_text):
                    missing.append(f"实体: {entity}")

        eval_reasoning = (
            f"实体覆盖={entity_coverage:.2f}, "
            f"属性覆盖={attribute_coverage:.2f}, "
            f"关系覆盖={relation_coverage:.2f}, "
            f"规则覆盖={rule_coverage:.2f}, "
            f"综合={coverage_score:.2f}"
        )
        if duplicate_count > 0:
            eval_reasoning += f", 重复查询{duplicate_count}次(已扣分)"

        return {
            "coverage_score": round(coverage_score, 4),
            "ready_to_decide": coverage_score >= 0.75,
            "dimension_scores": {
                "entity_coverage": round(entity_coverage, 4),
                "attribute_coverage": round(attribute_coverage, 4),
                "relation_coverage": round(relation_coverage, 4),
                "rule_coverage": round(rule_coverage, 4),
            },
            "missing_aspects": missing,
            "contradictions": (
                working_memory.conflicts
                if working_memory is not None and hasattr(working_memory, "conflicts")
                else []
            ),
            "evaluation_reasoning": eval_reasoning,
        }

    def _llm_evaluate(
        self,
        question: str,
        rules: str,
        intermediate_steps: List[Tuple[Any, str]],
        current_step: int,
    ) -> Dict[str, Any]:
        collected_parts = []
        for i, (action, observation) in enumerate(intermediate_steps):
            action_name = getattr(action, "tool", str(action))
            collected_parts.append(
                f"[Step {i + 1}] Action: {action_name}\n"
                f"Observation: {str(observation)[:2000]}"
            )
        collected_data = "\n\n".join(collected_parts) or "（尚未执行任何检索）"

        step_history = f"已执行 {len(intermediate_steps)} 步，当前处于第 {current_step} 步"

        try:
            result = self._eval_chain.invoke({
                "question": question,
                "rules": rules or "（无特殊规则）",
                "current_step": str(current_step),
                "collected_data": collected_data,
                "step_history": step_history,
            })
            output = result.get("evaluation", "")
            if isinstance(output, str):
                return self._parse_eval_json(output)
            return output
        except Exception:
            return {
                "coverage_score": 0.5,
                "dimension_scores": {},
                "missing_aspects": [],
                "contradictions": [],
                "evaluation_reasoning": "LLM 评估失败，回退到默认值",
            }

    @staticmethod
    def _parse_eval_json(text: str) -> Dict[str, Any]:
        text = text.strip()
        json_match = re.search(r'\{[\s\S]*\}', text)
        if json_match:
            try:
                return json.loads(json_match.group(0))
            except json.JSONDecodeError:
                pass
        return {
            "coverage_score": 0.5,
            "dimension_scores": {},
            "missing_aspects": [],
            "contradictions": [],
            "evaluation_reasoning": f"JSON 解析失败，原始输出: {text[:200]}",
        }

    def format_evaluation_for_scratchpad(
        self, evaluation: Dict[str, Any]
    ) -> str:
        lines = [
            "\n【评估器判定】",
            f"  信息覆盖度: {evaluation.get('coverage_score', 0):.2f}",
            f"  评估方式: {evaluation.get('method', 'unknown')}",
            f"  是否可决策: {'是' if evaluation.get('ready_to_decide') else '否'}",
        ]

        dim_scores = evaluation.get("dimension_scores", {})
        if dim_scores:
            lines.append("  维度得分:")
            for dim, score in dim_scores.items():
                lines.append(f"    - {dim}: {score:.2f}")

        missing = evaluation.get("missing_aspects", [])
        if missing:
            lines.append(f"  缺失信息: {'; '.join(missing[:5])}")

        contradictions = evaluation.get("contradictions", [])
        if contradictions:
            lines.append(f"  数据矛盾: {len(contradictions)} 处")

        reasoning = evaluation.get("evaluation_reasoning", "")
        if reasoning:
            lines.append(f"  评估依据: {reasoning[:300]}")

        return "\n".join(lines)