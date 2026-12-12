"""ExecutorAgent: chooses a single tool call or signals replan for one subtask."""

from __future__ import annotations

from typing import Optional

from memory.schemas import SubtaskItem

from .llm_client import AgentOutputParseError, LLMClient, chat_json
from .schemas import ExecutorAction

_EXECUTOR_SYSTEM_PROMPT = """You are the Executor in a structured multi-agent decision system.
Focus strictly on the assigned active subtask using the structured WorkingMemory context.
Rules:
1. Reply ONLY with a single JSON object.
2. Output schema:
{
  "thought": "<short reasoning for this step>",
  "action_type": "tool_call | need_replan | subtask_done",
  "tool_name": "<exact tool name from Available Tools when action_type=tool_call>",
  "action_input": "<query string or argument for the tool>",
  "reason": "<optional reason when action_type is need_replan or subtask_done>"
}
3. Do NOT repeat an already executed query unless prior attempt failed and you changed query parameters.
4. Never fabricate tool observations or evidence.
5. When the database schema is provided, prefer selecting only the columns and JSON fields needed for the active subtask (e.g., MySQL JSON extraction such as core_specs->>'$.speed_mach') instead of broad SELECT *, to avoid flooding WorkingMemory with unrelated fields.
6. For "compared with T0" subtasks, call the state tools (scenario.deployment_state / scenario.loadout_state) for the platform at the current time point: one call already returns both the T0 baseline (base_*) and the as_of state (current_*) plus deployment_changed_since_t0 / any_change_since_t0 and the exact deltas. If both time points are identical and applied_overlay_ids is empty, the correct conclusion is "no change occurred" — never "data gap" or "undecidable" just because the database has no history/snapshot tables.
7. Language Requirement:
- All human-readable natural-language content must be written in Simplified Chinese. (Applies to "thought" and "reason".)
- Preserve the original wording of retrieved evidence.
- Do not translate entity names, identifiers, tool names, database schemas, field names, JSON keys, enum values, SQL or Cypher queries.
- This language requirement must not alter the original task semantics, evidence requirements, or execution logic."""


def _experience_block(historical_experiences: str) -> str:
    text = str(historical_experiences or "").strip()
    if not text:
        return ""
    return (
        "Execution Experience (reference only; apply only if relevant to this subtask and "
        "never fabricate facts from it):\n"
        f"{text}\n\n"
    )


class ExecutorAgent:
    """Stateless Executor role generating single-step tool invocations."""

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

    def decide_action(
        self,
        subtask: SubtaskItem,
        memory_context: str,
        tool_descriptions: str,
        *,
        duplicate_warning: str = "",
        historical_experiences: str = "",
    ) -> ExecutorAction:
        warn_block = f"\nWARNING: {duplicate_warning}\n" if duplicate_warning else ""
        user_content = (
            f"Active Subtask:\n"
            f"- subtask_id: {subtask.subtask_id}\n"
            f"- description: {subtask.description}\n"
            f"- target_entities: {subtask.target_entities}\n"
            f"- retry_count: {subtask.retry_count}\n"
            f"- notes: {subtask.notes}\n"
            f"{warn_block}\n"
            f"Available Tools:\n{tool_descriptions}\n\n"
            f"{_experience_block(historical_experiences)}"
            f"Structured WorkingMemory Context:\n{memory_context}\n\n"
            "Return the next single action JSON."
        )
        messages = [
            {"role": "system", "content": _EXECUTOR_SYSTEM_PROMPT},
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
            action_type = str(data.get("action_type") or "tool_call").strip().lower()
            if action_type not in ("tool_call", "need_replan", "subtask_done"):
                action_type = "tool_call"
            return ExecutorAction(
                thought=str(data.get("thought") or "").strip(),
                action_type=action_type,
                tool_name=str(data.get("tool_name") or "").strip(),
                action_input=data.get("action_input", ""),
                reason=str(data.get("reason") or "").strip(),
            )
        except (AgentOutputParseError, Exception) as exc:
            return ExecutorAction(
                thought="",
                action_type="need_replan",
                reason=f"执行器输出解析失败（executor_parse_failed）：{exc}",
            )
