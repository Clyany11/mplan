"""Replay recorded responses and tool observations with independent research controls."""
from __future__ import annotations

import json
from typing import Mapping, Optional, Sequence

from memory import ContextTraceRecord, MemoryManager
from .evaluator import _EVALUATION_CONTRACT
from .feedback_contract import RESEARCH_FEEDBACK_SCOPE
from .llm_client import LLMClient, MockLLMClient
from .orchestrator import MultiAgentOrchestrator
from .schemas import OrchestratorConfig, ToolSpec


class _ExperimentMemory(MemoryManager):
    def __init__(self, dynamic_memory: bool, domain_policy: bool):
        super().__init__()
        self._retain_derived_feedback = dynamic_memory
        self.domain_policy = domain_policy

    def build_context(self, role="general", **kwargs):
        if self._retain_derived_feedback:
            return super().build_context(role=role, **kwargs)
        wm, log = self._require_initialized()
        task = wm.task_memory
        context = json.dumps({
            "original_question": task.original_question, "goal": task.goal,
            "constraints": task.constraints, "output_requirements": task.output_requirements,
            "derived_constraints": task.derived_constraints,
            "plan": [{"subtask_id": s.subtask_id, "description": s.description,
                      "status": s.status.value, "dependencies": s.dependencies}
                     for s in task.current_plan],
            "raw_observations": [{"observation_id": r.observation_id, "tool_name": r.tool_name,
                                  "observation": r.observation} for r in log.observations],
            "citation_index": [{"evidence_id": e.evidence_id, "observation_id": e.observation_id,
                                "field": e.predicate, "status": e.status.value}
                               for e in wm.evidence_memory.values()],
        }, ensure_ascii=False)
        log.context_traces.append(ContextTraceRecord(
            step_index=self._step, step=self._step, role=role, stage=role, mode="raw_history",
            subtask_id=kwargs.get("subtask_id"), char_length=len(context),
            token_estimate=(len(context) + 3) // 4,
            included_counts={"observations": len(log.observations)},
        ))
        return context

    def verify_final_answer(self, final_answer, final_claims=None):
        if self.domain_policy:
            return super().verify_final_answer(final_answer, final_claims)
        return self._answer_diagnostics(final_answer, final_claims, [], False)


def replay_task(question: str, responses: Sequence, *,
                recordings: Optional[Mapping[str, Mapping[str, str]]] = None,
                constraints: Sequence[str] = (), output_requirements: Sequence[str] = (),
                dynamic_memory: bool = True, domain_policy: bool = False,
                rewrite_final_answer: bool = False):
    """Run the state machine from a fixed transcript. The replay performs no external I/O."""
    client = MockLLMClient(responses=responses)
    tools = [ToolSpec(name, "Recorded observations", dict(table).__getitem__)
             for name, table in (recordings or {}).items()]
    return _run_trial(question, client, tools, constraints, output_requirements, dynamic_memory,
                      domain_policy, rewrite_final_answer, "recorded")


def run_inventory_trial(llm_client: LLMClient, opening_stock: int, arrivals: int, *,
                        dynamic_memory: bool = True, domain_policy: bool = False,
                        rewrite_final_answer: bool = False):
    """Exercise autonomous inference on an isolated synthetic library inventory.

    Both tools expose only the supplied observations. No reference answer is calculated.
    Supply an in-process local LLM client to perform offline model experiments.
    """
    if any(type(v) is not int or v < 0 for v in (opening_stock, arrivals)):
        raise ValueError("Inventory observations must be nonnegative integers")
    tools = [
        ToolSpec("Relational DB", "以 opening 为输入，读取图书馆期初库存记录。",
                 {"opening": json.dumps({"rows": [{"id": "library", "opening_stock": opening_stock}]})}.__getitem__),
        ToolSpec("Graph DB", "以 arrivals 为输入，读取图书馆本期入库记录。",
                 {"arrivals": json.dumps({"rows": [{"id": "shipment", "arrivals": arrivals}]})}.__getitem__),
    ]
    return _run_trial("图书馆只有期初库存和本期入库两项记录。期末共有多少册书？",
                      llm_client, tools, (), (), dynamic_memory, domain_policy,
                      rewrite_final_answer, "synthetic_inventory")


def _run_trial(question, client, tools, constraints, output_requirements, dynamic_memory,
               domain_policy, rewrite_final_answer, input_source):
    runner = MultiAgentOrchestrator(
        llm_client=client, tools=tools,
        memory_manager=_ExperimentMemory(dynamic_memory, domain_policy),
        config=OrchestratorConfig(enable_memory_gates=domain_policy,
                                  rewrite_final_answer=rewrite_final_answer),
    )
    # Identical generic prompts in every experiment cell keep policy and prompt effects separate.
    runner.evaluator.evaluation_prompt = (
        _EVALUATION_CONTRACT + RESEARCH_FEEDBACK_SCOPE + "\nAnswer in Simplified Chinese."
    )
    runner.evaluator.synthesis_prompt = "用提供的记录回答原始问题，遵守输出要求，并注明证据不足。"
    runner.evaluator.include_ingest_summary = dynamic_memory
    result = runner.run(question, constraints=constraints, output_requirements=output_requirements)
    result.snapshot["experiment_condition"] = {
        "input_source": input_source,
        "dynamic_memory": dynamic_memory, "domain_policy": domain_policy,
        "rewrite_final_answer": rewrite_final_answer,
    }
    return result
