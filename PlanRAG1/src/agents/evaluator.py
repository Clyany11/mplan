"""EvaluatorAgent: validates progress, emits MemoryManager feedback, and synthesizes answers."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from .feedback_contract import validate_feedback
from .llm_client import AgentOutputParseError, LLMClient, chat_json
from .schemas import EvaluatorDecision

_EVALUATION_CONTRACT = """You are the Evaluator in a structured multi-agent decision system.
Evaluate the structured WorkingMemory context and latest tool outcome, then emit validated feedback.
The summary may assess local progress and the whole plan. Such assessments are read-only.
The Orchestrator owns task state. Entries in subtask_updates are proposed writes, including edits to notes.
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
  "final_answer": "",
  "final_claims": [
    {"claim": "<key claim>", "supporting_evidence_ids": ["ev-0001"], "supporting_reasoning_ids": ["rs-0001"]}
  ]
}
4. Only set decision="finish" and ready_to_decide=true when all required evidence is verified and no unresolved conflicts or blocking gaps remain.
5. Keep summary and notes concise (<= 120 words) so the JSON output never truncates.
6. INCREMENTAL ONLY: Do NOT re-list or re-confirm evidence that is already valid in [Evidence Memory]. Leave verified_evidence_ids and invalidated_evidence empty unless you are actively changing a status. Report deltas (new reasonings, new gaps, resolved gaps, the active subtask's status change) only.
7. NO REDUNDANT RESTATEMENT: "summary" must be a single-line overall assessment, NOT a paraphrase of the new_reasonings[*].conclusion or subtask_updates[*].notes. Omit "notes" entirely unless a subtask status change needs clarification. Only add new_reasonings for conclusions that are NOT already in [Reasoning Memory]; prefer reusing existing reasoning_ids via a concise summary instead.
"""

_EVALUATOR_SYSTEM_PROMPT = _EVALUATION_CONTRACT + """6. Strictly honor [Active Memory Gates] and [Reasoning Memory]: do NOT recommend intercept weapons/actions when a terminal abstain/conflict gate is active; do NOT assert infrastructure source status (mysql/neo4j/rules) unless evidenced in [Evidence Memory]; do NOT contradict valid reasonings in final_answer.
7. A finish request does not authorize marking other subtasks done. When returning decision="finish" and ready_to_decide=true, write final_answer with exact entity IDs (e.g., equip_id, platform_id, track_id whenever present in Evidence Memory) alongside entity names and key metrics, preserving any required output format (such as "关键字段：..." if requested by the question or rules). Write out every concrete verified number and ID directly in final_answer; never substitute placeholders such as "取 ST-1 已核验的结果".
8. Language Requirement:
- All human-readable natural-language content must be written in Simplified Chinese. (Applies to "summary", "new_reasonings[*].conclusion", "subtask_updates[*].notes", "new_gaps", "replan_reason", "final_answer", and "final_claims[*].claim".)
- Preserve the original wording of retrieved evidence.
- Do not translate entity names, identifiers, tool names, database schemas, field names, JSON keys, enum values, SQL or Cypher queries.
- This language requirement must not alter the original task semantics, evidence requirements, or execution logic.
9. Time-point comparison questions: when the T0 baseline (as_of_s=0) and the current time point return identical deployment/loadout state with no applied change overlays, the intended answer is explicitly "no relocation / no ammunition change". Do NOT invent a data gap, and do NOT answer "undecidable", merely because no history or version snapshot table exists. Only report a genuine gap when evidence is actually missing or contradictory."""

_SYNTHESIZER_SYSTEM_PROMPT = """You are the Final Answer Synthesizer.
Answer the original question strictly from the provided structured WorkingMemory context.
- Cite concrete facts and rules from Evidence Memory and Reasoning Memory.
- Strictly obey [Active Memory Gates]: if a terminal abstain/conflict gate is active (e.g., insufficient_independent_evidence, required_source_unavailable, or observation_field_conflict), clearly report insufficient evidence or conflict and do NOT output concrete intercept weapon recommendations.
- Never claim availability/no-fault status for infrastructure sources (mysql/neo4j/rules) unless explicitly evidenced in [Evidence Memory], and remain strictly consistent with [Reasoning Memory] (never endorse rules/actions that Reasoning Memory concluded do not apply).
- Include exact entity IDs (e.g., equip_id, platform_id, track_id) alongside entity names and key metrics whenever present in Evidence Memory, and follow any requested output format (such as "关键字段：..." when requested).
- If unresolved conflicts or missing critical data/unavailable required sources remain, explicitly state the conflict or insufficient evidence rather than guessing.
- For time-point comparison questions, if the T0 baseline (as_of_s=0) and the current time point show identical deployment/loadout and no applied change overlays, answer explicitly that no relocation and no ammunition change occurred; never label that situation as a data gap or "undecidable".
- Language Requirement:
  - All human-readable natural-language content must be written in Simplified Chinese.
  - Preserve the original wording of retrieved evidence.
  - Do not translate entity names, identifiers, tool names, database schemas, field names, JSON keys, enum values, SQL or Cypher queries.
  - This language requirement must not alter the original task semantics, evidence requirements, or execution logic."""


def _experience_block(historical_experiences: str) -> str:
    text = str(historical_experiences or "").strip()
    if not text:
        return ""
    return (
        "Verification Checklist (distilled from prior tasks; reference only — "
        "verify against WorkingMemory and never fabricate facts):\n"
        f"{text}\n\n"
    )


class EvaluatorAgent:
    """Stateless Evaluator role producing MemoryManager.apply_feedback payloads."""

    evaluation_prompt = _EVALUATOR_SYSTEM_PROMPT
    synthesis_prompt = _SYNTHESIZER_SYSTEM_PROMPT
    include_ingest_summary = True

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
        constraint_warning: str = "",
        historical_experiences: str = "",
    ) -> EvaluatorDecision:
        ingest_str = (
            json.dumps(latest_ingest, ensure_ascii=False)
            if latest_ingest is not None and self.include_ingest_summary
            else "{}"
        )
        obs_block = (
            f"\nLatest Raw Observation Preview (truncated):\n{latest_observation_preview[:1000]}\n"
            if latest_observation_preview
            else ""
        )
        warn_block = (
            f"\nPrevious evaluation failure:\n{constraint_warning}\n"
            if constraint_warning
            else ""
        )
        user_content = (
            f"Active Subtask ID: {subtask_id or '(none)'}\n"
            f"Latest Ingest Summary: {ingest_str}\n"
            f"{obs_block}"
            f"{warn_block}\n"
            f"{_experience_block(historical_experiences)}"
            f"Structured WorkingMemory Context:\n{memory_context}\n\n"
            "Return the evaluation JSON."
        )
        messages = [
            {"role": "system", "content": self.evaluation_prompt},
            {"role": "user", "content": user_content},
        ]
        attempt_records: List[Dict[str, Any]] = []
        raw = None
        try:
            data, raw = chat_json(
                self.llm_client,
                messages,
                max_retries=self.max_json_retries,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
                out_attempts=attempt_records,
            )
            meta = dict(getattr(self.llm_client, "last_call_meta", None) or {})
            try:
                validate_feedback(data)
            except ValueError as exc:
                return EvaluatorDecision(
                    decision="eval_failed", evaluation_status="failed", summary=str(exc),
                    error_stage="evaluator_feedback_schema", error_type="FeedbackContractError",
                    error_message=str(exc), raw_feedback=raw, finish_reason=meta.get("finish_reason"),
                    retry_attempts=attempt_records,
                )
            decision = data["decision"]
            return EvaluatorDecision(
                decision=decision,
                evaluation_status="success",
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
                final_answer=data.get("final_answer", ""),
                final_claims=[
                    c for c in (data.get("final_claims") or []) if isinstance(c, dict)
                ],
                finish_reason=meta.get("finish_reason"),
                retry_attempts=attempt_records, raw_feedback=raw,
            )
        except AgentOutputParseError as exc:
            attempts = list(exc.attempt_records or attempt_records)
            last_meta = dict(
                exc.last_meta
                or getattr(self.llm_client, "last_call_meta", None)
                or {}
            )
            c_len = int(last_meta.get("content_len") or 0)
            r_len = int(last_meta.get("reasoning_content_len") or 0)
            call_failed = bool(attempts and attempts[-1].get("status") == "llm_error")
            return EvaluatorDecision(
                decision="eval_failed",
                evaluation_status="failed",
                error_stage="evaluator_llm_call" if call_failed else "evaluator_json_parse",
                raw_feedback=None if call_failed else exc.raw_text,
                ready_to_decide=False,
                summary=(
                    f"evaluator_parse_fallback：评估器输出解析失败"
                    f"（{exc.reason}；finish_reason={exc.finish_reason}；"
                    f"content_len={c_len}；reasoning_len={r_len}；"
                    f"attempts={len(attempts)}）"
                ),
                error_type=type(exc).__name__,
                error_message=exc.reason,
                finish_reason=exc.finish_reason,
                retry_attempts=attempts,
            )
        except Exception as exc:
            last_meta = dict(getattr(self.llm_client, "last_call_meta", None) or {})
            return EvaluatorDecision(
                decision="eval_failed",
                evaluation_status="failed",
                ready_to_decide=False,
                summary=(
                    f"evaluator_parse_fallback：评估器输出解析异常"
                    f"（{exc}；attempts={len(attempt_records)}）"
                ),
                error_stage="evaluator_internal", raw_feedback=raw,
                error_type=type(exc).__name__,
                error_message=str(exc),
                finish_reason=last_meta.get("finish_reason"),
                retry_attempts=attempt_records,
            )

    def rewrite_answer(self, context, answer, claims, violations) -> EvaluatorDecision:
        feedback = json.dumps({"original_answer": answer, "original_claims": claims,
                               "diagnostics": violations}, ensure_ascii=False)
        messages = [
            {"role": "system", "content": self.synthesis_prompt},
            {"role": "user", "content": context + "\n" + feedback +
             '\nReturn a JSON object with final_answer and final_claims for the revised text.'},
        ]
        candidate = ""
        try:
            data, raw = chat_json(self.llm_client, messages, max_retries=self.max_json_retries,
                                temperature=self.temperature, max_tokens=self.max_tokens)
            candidate = data.get("final_answer") if isinstance(data.get("final_answer"), str) else raw
            revised = {"decision": "finish", "ready_to_decide": True,
                       "final_answer": data.get("final_answer"), "final_claims": data.get("final_claims")}
            validate_feedback(revised)
            if claims and not revised["final_claims"]:
                raise ValueError("Revision removed all declared references")
            return EvaluatorDecision(**revised)
        except (ValueError, TypeError) as exc:
            return EvaluatorDecision(decision="eval_failed", evaluation_status="failed", error_message=str(exc),
                                     final_answer=getattr(exc, "raw_text", candidate))

    def synthesize_final_answer(
        self,
        memory_context: str,
        *,
        reason: str = "finish",
        conflict_warning: str = "",
        historical_experiences: str = "",
    ) -> str:
        warn_block = f"\nNotice: {conflict_warning}\n" if conflict_warning else ""
        user_content = (
            f"Termination Reason: {reason}\n"
            f"{warn_block}\n"
            f"{_experience_block(historical_experiences)}"
            f"Structured WorkingMemory Context:\n{memory_context}\n\n"
            "Provide the final answer clearly and concisely."
        )
        messages: List[Dict[str, str]] = [
            {"role": "system", "content": self.synthesis_prompt},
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
            )
        except Exception as exc:
            raise RuntimeError("Final answer synthesis failed") from exc
