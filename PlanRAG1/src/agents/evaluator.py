"""EvaluatorAgent: validates progress, emits MemoryManager feedback, and synthesizes answers."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from .llm_client import AgentOutputParseError, LLMClient, chat_json
from .schemas import EvaluatorDecision

_EVALUATOR_SYSTEM_PROMPT = """You are the Evaluator in a structured multi-agent decision system.
Evaluate the structured WorkingMemory context and latest tool outcome, then emit validated feedback.
Rules:
1. Reply ONLY with a single JSON object.
2. NEVER invent or write EvidenceItems directly. Every item in new_reasonings MUST cite existing evidence_ids from [Evidence Memory] (supporting_evidence_ids cannot be empty, and cannot reference conflicted or invalid evidence).
3. Output schema:
{
  "decision": "continue | replan | finish | abort",
  "ready_to_decide": false,
  "summary": "<concise step assessment>",
  "invalidated_evidence": [],
  "verified_evidence_ids": [],
  "new_reasonings": [
    {"conclusion": "<verified inference>", "supporting_evidence_ids": ["ev-0001"], "related_task_id": "ST-1"}
  ],
  "subtask_updates": [
    {"subtask_id": "ST-1", "status": "done | in_progress | blocked | failed", "notes": "<note>"}
  ],
  "resolved_gap_ids": [],
  "new_gaps": [],
  "replan_reason": "",
  "final_answer": ""
}
4. Only set decision="finish" and ready_to_decide=true when all required evidence is verified and no unresolved conflicts or blocking gaps remain."""

_SYNTHESIZER_SYSTEM_PROMPT = """You are the Final Answer Synthesizer.
Answer the original question strictly from the provided structured WorkingMemory context.
- Cite concrete facts and rules from Evidence Memory and Reasoning Memory.
- If unresolved conflicts or missing critical data/unavailable required sources remain, explicitly state the conflict or insufficient evidence rather than guessing."""


class EvaluatorAgent:
    """Stateless Evaluator role producing MemoryManager.apply_feedback payloads."""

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

    def evaluate_step(
        self,
        memory_context: str,
        *,
        subtask_id: Optional[str] = None,
        latest_ingest: Optional[Dict[str, Any]] = None,
        latest_observation_preview: str = "",
    ) -> EvaluatorDecision:
        ingest_str = (
            json.dumps(latest_ingest, ensure_ascii=False)
            if latest_ingest is not None
            else "{}"
        )
        obs_block = (
            f"\nLatest Raw Observation Preview (truncated):\n{latest_observation_preview[:1000]}\n"
            if latest_observation_preview
            else ""
        )
        user_content = (
            f"Active Subtask ID: {subtask_id or '(none)'}\n"
            f"Latest Ingest Summary: {ingest_str}\n"
            f"{obs_block}\n"
            f"Structured WorkingMemory Context:\n{memory_context}\n\n"
            "Return the evaluation JSON."
        )
        messages = [
            {"role": "system", "content": _EVALUATOR_SYSTEM_PROMPT},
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
            decision = str(data.get("decision") or "continue").strip().lower()
            if decision not in ("continue", "replan", "finish", "abort"):
                decision = "continue"
            return EvaluatorDecision(
                decision=decision,
                ready_to_decide=bool(data.get("ready_to_decide", decision == "finish")),
                summary=str(data.get("summary") or "").strip(),
                invalidated_evidence=list(data.get("invalidated_evidence") or []),
                verified_evidence_ids=[
                    str(eid).strip()
                    for eid in (data.get("verified_evidence_ids") or [])
                    if str(eid).strip()
                ],
                new_reasonings=[
                    r for r in (data.get("new_reasonings") or []) if isinstance(r, dict)
                ],
                subtask_updates=[
                    u for u in (data.get("subtask_updates") or []) if isinstance(u, dict)
                ],
                resolved_gap_ids=[
                    str(gid).strip()
                    for gid in (data.get("resolved_gap_ids") or [])
                    if str(gid).strip()
                ],
                new_gaps=list(data.get("new_gaps") or []),
                replan_reason=str(data.get("replan_reason") or "").strip(),
                final_answer=str(data.get("final_answer") or "").strip(),
            )
        except (AgentOutputParseError, Exception) as exc:
            return EvaluatorDecision(
                decision="continue",
                ready_to_decide=False,
                summary=f"evaluator_parse_fallback: {exc}",
            )

    def synthesize_final_answer(
        self,
        memory_context: str,
        *,
        reason: str = "finish",
        conflict_warning: str = "",
    ) -> str:
        warn_block = f"\nNotice: {conflict_warning}\n" if conflict_warning else ""
        user_content = (
            f"Termination Reason: {reason}\n"
            f"{warn_block}\n"
            f"Structured WorkingMemory Context:\n{memory_context}\n\n"
            "Provide the final answer clearly and concisely."
        )
        messages: List[Dict[str, str]] = [
            {"role": "system", "content": _SYNTHESIZER_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]
        try:
            return str(
                self.llm_client.chat(
                    messages,
                    temperature=self.temperature,
                    max_tokens=self.max_tokens,
                )
                or ""
            ).strip()
        except Exception as exc:
            return f"Unable to synthesize final answer due to LLM error: {exc}"
