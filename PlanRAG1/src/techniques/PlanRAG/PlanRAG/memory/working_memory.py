from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from langchain.schema import AgentAction


@dataclass
class MemoryStep:
    step: int
    action: str
    action_input: str
    observation: str
    extracted_facts: Dict[str, Any] = field(default_factory=dict)
    entities_mentioned: Set[str] = field(default_factory=set)
    query_signature: str = ""

    @classmethod
    def from_agent_action(
        cls, step: int, action: AgentAction, observation: str
    ) -> MemoryStep:
        action_name = getattr(action, "tool", str(action))
        action_input = str(getattr(action, "tool_input", ""))
        entities = _extract_entities_from_text(action_input)
        query_sig = _normalize_query(action_name, action_input)
        return cls(
            step=step,
            action=action_name,
            action_input=action_input,
            observation=observation,
            entities_mentioned=entities,
            query_signature=query_sig,
        )


@dataclass
class WorkingMemory:
    question: str = ""
    rules: str = ""
    task_type: str = ""
    steps: List[MemoryStep] = field(default_factory=list)
    confirmed_facts: Dict[str, Any] = field(default_factory=dict)
    pending_questions: List[str] = field(default_factory=list)
    executed_queries: Set[str] = field(default_factory=set)
    conflicts: List[Dict[str, Any]] = field(default_factory=list)
    _question_entities: Set[str] = field(default_factory=set)

    def __post_init__(self):
        if self.question and not self._question_entities:
            self._question_entities = _extract_entities_from_text(self.question)

    def add_step(self, action: AgentAction, observation: str) -> MemoryStep:
        step_num = len(self.steps) + 1
        step = MemoryStep.from_agent_action(step_num, action, observation)
        self.steps.append(step)
        self._record_facts(step)
        self._check_conflicts(step)
        self._update_pending()
        return step

    def is_duplicate_query(self, action: AgentAction) -> bool:
        action_name = getattr(action, "tool", str(action))
        action_input = str(getattr(action, "tool_input", ""))
        sig = _normalize_query(action_name, action_input)
        return sig in self.executed_queries

    def entity_coverage(self) -> float:
        if not self._question_entities:
            return 1.0
        matched = 0
        for entity in self._question_entities:
            entity_lower = entity.lower()
            if self._entity_is_covered(entity_lower):
                matched += 1
        return matched / len(self._question_entities)

    def _entity_is_covered(self, entity_lower: str) -> bool:
        for step in self.steps:
            if entity_lower in step.observation.lower():
                return True
            if entity_lower in step.action_input.lower():
                return True
        for key, value in self.confirmed_facts.items():
            combined = f"{key} {value}".lower()
            if entity_lower in combined:
                return True
        return False

    def to_context_string(self) -> str:
        lines = ["\n【工作记忆】"]

        if self.confirmed_facts:
            lines.append("已确认事实:")
            for key, value in self.confirmed_facts.items():
                if isinstance(value, (list, dict)):
                    value = json.dumps(value, ensure_ascii=False)
                lines.append(f"  - {key}: {value}")

        if self.pending_questions:
            lines.append(f"待查信息: {'; '.join(self.pending_questions[:5])}")

        if self.executed_queries:
            lines.append(f"已执行查询 ({len(self.executed_queries)} 条) - 禁止重复查询")

        if self.conflicts:
            lines.append("检测到矛盾:")
            for c in self.conflicts:
                lines.append(
                    f"  - {c['item']}: {c['value_a']} vs {c['value_b']}"
                )

        return "\n".join(lines)

    def _record_facts(self, step: MemoryStep):
        step_facts = _extract_facts_from_observation(step.observation)
        for key, value in step_facts.items():
            key_normalized = _normalize_fact_key(key)
            existing = self.confirmed_facts.get(key_normalized)
            if existing is not None and existing != value:
                self.conflicts.append({
                    "item": key_normalized,
                    "value_a": str(existing),
                    "value_b": str(value),
                    "step_a": "previous",
                    "step_b": str(step.step),
                })
            self.confirmed_facts[key_normalized] = value

        self.executed_queries.add(step.query_signature)

    def _check_conflicts(self, step: MemoryStep):
        step_facts = _extract_facts_from_observation(step.observation)
        for key, value in step_facts.items():
            key_normalized = _normalize_fact_key(key)
            existing = self.confirmed_facts.get(key_normalized)
            if existing is not None and str(existing) != str(value):
                self.conflicts.append({
                    "item": key_normalized,
                    "value_a": str(existing),
                    "value_b": str(value),
                    "step_a": "existing",
                    "step_b": str(step.step),
                })

    def _update_pending(self):
        self.pending_questions = []
        for entity in self._question_entities:
            found = False
            for step in self.steps:
                if entity.lower() in step.observation.lower():
                    found = True
                    break
            for key in self.confirmed_facts:
                if entity.lower() in str(key).lower():
                    found = True
                    break
            if not found:
                self.pending_questions.append(f"查询实体: {entity}")


def _extract_entities_from_text(text: str) -> Set[str]:
    entities = set()
    for pattern in [
        re.compile(r'\u201c([^\u201d]+)\u201d'),
        re.compile(r'\u300c([^\u300d]+)\u300d'),
        re.compile(r'"([^"]+)"'),
        re.compile(r"'([^']+)'"),
    ]:
        for match in pattern.findall(text):
            if match.strip() and len(match.strip()) > 1:
                entities.add(match.strip())
    for match in re.findall(r'\b(?:BP|RP|BM|RM|BE|RE|LOC)[\-]?\d+', text):
        entities.add(match)
    return entities


def _normalize_query(action_name: str, action_input: str) -> str:
    normalized = re.sub(r'\s+', ' ', str(action_input).strip().lower())
    return f"{action_name}:{normalized}"


def _extract_facts_from_observation(observation: str) -> Dict[str, Any]:
    facts = {}
    try:
        data = json.loads(observation)
        if isinstance(data, dict):
            rows = data.get("rows", [])
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict):
                        for key, value in row.items():
                            if value is not None and key not in (
                                "query", "row_count", "columns"
                            ):
                                clean_key = _normalize_fact_key(key)
                                facts[clean_key] = value
    except (json.JSONDecodeError, TypeError):
        pass
    return facts


def _normalize_fact_key(key: str) -> str:
    key = key.strip().lower()
    key = re.sub(r'[^a-z0-9\u4e00-\u9fff_]', '_', key)
    return key