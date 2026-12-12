"""PlannerAgent: produces initial subtask plan and revised replan JSON."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from .llm_client import AgentOutputParseError, LLMClient, chat_json
from .schemas import PlanOutput

_PLANNER_SYSTEM_PROMPT = """You are the Planner in a structured multi-agent decision system.
Your job is to decompose the user question into an ordered list of concise, verifiable subtasks.
Rules:
1. Reply ONLY with a single JSON object.
2. Output schema:
{
  "goal": "<concise task goal>",
  "constraints": ["<rule or constraint id>"],
  "subtasks": [
    {
      "subtask_id": "ST-1",
      "description": "<concrete investigation step>",
      "dependencies": [],
      "target_entities": ["<entity id if any>"]
    }
  ],
  "replan_reason": ""
}
3. When replanning, keep already completed (done) subtasks unchanged and revise/add only remaining work.
4. Do NOT fabricate facts or tool results.
5. For time-point comparison questions (e.g. "compared with T0, has the platform relocated or changed its ammunition by T0+Δ?"), plan explicit paired lookups for the same entity: first the T0 baseline at as_of_s=0, then the current time point from the question, then a delta comparison. The static deployment/loadout records ARE the T0 baseline; never require historical/versioned snapshot tables, and never plan a "record a data gap and answer undecidable" subtask merely because no history table exists. When available, use scenario.deployment_state and scenario.loadout_state with explicit as_of_s.
6. Language Requirement:
- All human-readable natural-language content must be written in Simplified Chinese. (Applies to "goal", "subtasks[*].description", and "replan_reason".)
- Preserve the original wording of retrieved evidence.
- Do not translate entity names, identifiers, tool names, database schemas, field names, JSON keys, enum values, SQL or Cypher queries.
- This language requirement must not alter the original task semantics, evidence requirements, or execution logic."""


def _experience_block(historical_experiences: str) -> str:
    """Render retrieved deep memory as an optional, non-binding reference block."""
    text = str(historical_experiences or "").strip()
    if not text:
        return ""
    return (
        "Historical Experience (validated lessons distilled from earlier tasks; "
        "reference only — judge applicability for the current task yourself and "
        "never fabricate facts from it):\n"
        f"{text}\n\n"
    )


def _normalize_subtasks(raw_subtasks: Any, fallback_question: str) -> List[Dict[str, Any]]:
    normalized: List[Dict[str, Any]] = []
    if isinstance(raw_subtasks, list):
        for idx, item in enumerate(raw_subtasks, start=1):
            if isinstance(item, dict):
                sid = str(item.get("subtask_id") or f"ST-{idx}").strip()
                desc = str(item.get("description") or "").strip()
                if not desc:
                    continue
                deps = [str(d).strip() for d in (item.get("dependencies") or []) if str(d).strip()]
                ents = [str(e).strip() for e in (item.get("target_entities") or []) if str(e).strip()]
                normalized.append(
                    {
                        "subtask_id": sid,
                        "description": desc,
                        "dependencies": deps,
                        "target_entities": ents,
                    }
                )
            elif isinstance(item, str) and item.strip():
                normalized.append(
                    {
                        "subtask_id": f"ST-{idx}",
                        "description": item.strip(),
                        "dependencies": [],
                        "target_entities": [],
                    }
                )

    if not normalized:
        normalized.append(
            {
                "subtask_id": "ST-1",
                "description": f"围绕问题检索并核验相关证据：{fallback_question}",
                "dependencies": [],
                "target_entities": [],
            }
        )
    return normalized


class PlannerAgent:
    """Stateless Planner role reading only structured WorkingMemory context."""

    def __init__(
        self,
        llm_client: LLMClient,
        *,
        max_json_retries: int = 1,
        temperature: float = 0.0,
        max_tokens: int = 2048,
    ) -> None:
        self.llm_client = llm_client
        self.max_json_retries = max_json_retries
        self.temperature = temperature
        self.max_tokens = max_tokens

    def create_initial_plan(
        self,
        question: str,
        *,
        goal: str = "",
        constraints: Optional[Sequence[str]] = None,
        tool_descriptions: str = "",
        historical_experiences: str = "",
    ) -> PlanOutput:
        constraint_list = [str(c).strip() for c in (constraints or []) if str(c).strip()]
        user_content = (
            f"Question: {question}\n"
            f"Initial Goal Hint: {goal or '(derive concisely from question)'}\n"
            f"Known Constraints: {constraint_list or '[]'}\n"
            f"Available Tools:\n{tool_descriptions or '(none)'}\n\n"
            f"{_experience_block(historical_experiences)}"
            "Produce the initial plan JSON."
        )
        messages = [
            {"role": "system", "content": _PLANNER_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]
        try:
            data, _ = chat_json(
                self.llm_client,
                messages,
                max_retries=self.max_json_retries,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )
            parsed_constraints = [
                str(c).strip()
                for c in (data.get("constraints") if isinstance(data.get("constraints"), list) else constraint_list)
                if str(c).strip()
            ]
            return PlanOutput(
                goal=str(data.get("goal") or goal or question).strip(),
                constraints=parsed_constraints or constraint_list,
                subtasks=_normalize_subtasks(data.get("subtasks"), question),
                replan_reason="",
            )
        except (AgentOutputParseError, Exception):
            return PlanOutput(
                goal=goal or question,
                constraints=constraint_list,
                subtasks=_normalize_subtasks([], question),
                replan_reason="",
            )

    def replan(
        self,
        memory_context: str,
        *,
        replan_reason: str = "",
        tool_descriptions: str = "",
        historical_experiences: str = "",
    ) -> PlanOutput:
        user_content = (
            f"Replan Trigger: {replan_reason or 'Resolve open gaps / conflicts'}\n\n"
            f"Available Tools:\n{tool_descriptions or '(none)'}\n\n"
            f"Structured WorkingMemory Context:\n{memory_context}\n\n"
            f"{_experience_block(historical_experiences)}"
            "Produce a revised plan JSON. Already completed (done) subtasks will be preserved automatically."
        )
        messages = [
            {"role": "system", "content": _PLANNER_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]
        try:
            data, _ = chat_json(
                self.llm_client,
                messages,
                max_retries=self.max_json_retries,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )
            return PlanOutput(
                goal=str(data.get("goal") or "").strip(),
                constraints=[
                    str(c).strip()
                    for c in (data.get("constraints") or [])
                    if str(c).strip()
                ],
                subtasks=_normalize_subtasks(data.get("subtasks"), replan_reason or "replan"),
                replan_reason=str(data.get("replan_reason") or replan_reason or "replan").strip(),
            )
        except (AgentOutputParseError, Exception) as exc:
            return PlanOutput(
                subtasks=[],
                replan_reason=f"重规划输出解析失败（replan_parse_failed）：{exc}",
            )
