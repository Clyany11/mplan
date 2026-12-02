"""Shared DecisionEvaluator integration for all technique implementations.

Every technique follows the same evaluation contract:
  * intermediate steps are synced into WorkingMemory;
  * DecisionEvaluator runs on every planning turn and injects structured feedback
    into ``agent_scratchpad``;
  * premature ``Final answer`` and duplicated queries are blocked a bounded
    number of times so the agent keeps collecting evidence.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from pydantic import PrivateAttr

from langchain.agents.agent import Agent, AgentExecutor
from langchain.schema import AgentAction, AgentFinish
from langchain.tools import BaseTool

from techniques.PlanRAG.PlanRAG.memory import WorkingMemory

VALID_LEVELS = {"L1", "L2", "L3", "L4"}


def normalize_eval_level(level: Optional[str]) -> str:
    """Map unknown/absent levels to the evaluator default (L3)."""
    normalized = str(level or "").strip().upper()
    return normalized if normalized in VALID_LEVELS else "L3"


def extract_question_and_rules(model_input: str) -> Tuple[str, str]:
    """Split the composed model input back into (question, tactical rules)."""
    question = ""
    rules = ""

    rules_match = re.search(
        r'本题业务规则如下，请先严格依据这些规则决策：\n(.*?)\n\n',
        model_input, re.DOTALL
    )
    if rules_match:
        rules = rules_match.group(1).strip()

    question_match = re.search(
        r'question:\s*(.+?)$',
        model_input, re.MULTILINE
    )
    if question_match:
        question = question_match.group(1).strip()

    if not question:
        question = model_input

    return question, rules


class EvaluationState:
    """Owns the per-episode WorkingMemory and DecisionEvaluator."""

    def __init__(
        self,
        level: Optional[str],
        question: str,
        rules: str = "",
        available_tools: Optional[Sequence[str]] = None,
        evaluator: Any = None,
    ):
        self.level = normalize_eval_level(level)
        self.question = question or ""
        self.rules = rules or ""
        self.available_tools = list(available_tools or [])
        self.evaluator = evaluator
        self.last_step_count = 0
        self.last_evaluation: Dict[str, Any] = {}

        memory_question = self.question
        if self.rules:
            memory_question = f"{self.rules}\n{self.question}"
        self.working_memory = WorkingMemory(
            question=memory_question,
            level=self.level,
            available_tools=self.available_tools,
        )

    def sync(self, intermediate_steps: List[Tuple[Any, str]]) -> None:
        """Append only the newly observed steps into WorkingMemory."""
        new_steps = intermediate_steps[self.last_step_count:]
        for action, observation in new_steps:
            self.working_memory.add_step(
                tool=getattr(action, "tool", ""),
                action_input=getattr(action, "tool_input", ""),
                observation=str(observation or ""),
                thought=getattr(action, "log", "") or "",
            )
        self.last_step_count = len(intermediate_steps)

    def evaluate(self, intermediate_steps: List[Tuple[Any, str]]) -> Dict[str, Any]:
        if self.evaluator is None:
            return {}
        self.last_evaluation = self.evaluator.evaluate(
            question=self.question,
            intermediate_steps=intermediate_steps,
            working_memory=self.working_memory,
            available_tools=self.available_tools,
            level=self.level,
        )
        return self.last_evaluation

    def feedback_text(self, evaluation: Dict[str, Any]) -> str:
        if self.evaluator is None or not evaluation:
            return ""
        parts = [self.evaluator.format_evaluation_for_scratchpad(evaluation)]
        memory_context = self.working_memory.to_context_string()
        if memory_context:
            parts.append(memory_context)
        return "\n".join(parts)


class EvaluatedAgent(Agent):
    """Agent with DecisionEvaluator feedback injected into the scratchpad."""

    evaluator: Any = None
    _eval_state: Any = PrivateAttr(default=None)
    _last_evaluation: Dict[str, Any] = PrivateAttr(default_factory=dict)
    _on_event: Any = PrivateAttr(default=None)

    class Config:
        arbitrary_types_allowed = True

    @property
    def observation_prefix(self) -> str:
        return "Observation:"

    @property
    def llm_prefix(self) -> str:
        return ""

    @property
    def _stop(self) -> List[str]:
        return ["Observation:"]

    @classmethod
    def _validate_tools(cls, tools: Sequence[BaseTool]) -> None:
        pass

    def _construct_scratchpad(
        self, intermediate_steps: List[Tuple[AgentAction, str]]
    ) -> str:
        agent_scratchpad = super()._construct_scratchpad(intermediate_steps)
        if not isinstance(agent_scratchpad, str):
            raise ValueError("agent_scratchpad should be of type string.")
        if not agent_scratchpad:
            return agent_scratchpad

        wrapped = (
            f"This was your previous work "
            f"(but I haven't seen any of it! I only see what "
            f"you return as final answer):\n{agent_scratchpad}"
        )

        state = self._eval_state
        if self.evaluator is None or state is None or not intermediate_steps:
            return wrapped

        state.sync(intermediate_steps)
        evaluation = state.evaluate(intermediate_steps)
        self._last_evaluation = evaluation

        if self._on_event is not None:
            try:
                self._on_event(
                    make_evaluation_event(len(intermediate_steps), evaluation)
                )
            except Exception:
                pass

        print(
            f"\n{'='*60}\n"
            f"[评估器] 第 {len(intermediate_steps)} 步评估"
            f"  |  覆盖度: {evaluation.get('coverage_score', 0):.2f}"
            f"  |  方式: {evaluation.get('method', '?')}"
            f"  |  可决策: {'是' if evaluation.get('ready_to_decide') else '否'}"
            f"\n{'='*60}\n",
            flush=True,
        )

        feedback = state.feedback_text(evaluation)
        return f"{wrapped}\n{feedback}" if feedback else wrapped


class EvaluatedAgentExecutor(AgentExecutor):
    """AgentExecutor with premature-finish and duplicate-query guardrails."""

    MIN_STEPS = 1
    MAX_FORCE_CONTINUE = 2

    _eval_level: str = PrivateAttr(default="L3")
    _force_continue_count: int = PrivateAttr(default=0)

    @property
    def last_evaluation(self) -> Dict[str, Any]:
        return getattr(self.agent, "_last_evaluation", {}) or {}

    def run(self, *args: Any, **kwargs: Any) -> Any:
        model_input = str(args[0]) if args else str(kwargs.get("input", ""))
        self._init_eval_state(model_input)
        return super().run(*args, **kwargs)

    def _init_eval_state(self, model_input: str) -> None:
        question, rules = extract_question_and_rules(model_input)
        self.agent._eval_state = EvaluationState(
            level=self._eval_level,
            question=question,
            rules=rules,
            available_tools=[tool.name for tool in self.tools],
            evaluator=getattr(self.agent, "evaluator", None),
        )
        self.agent._last_evaluation = {}
        self._force_continue_count = 0

    def _take_next_step(
        self,
        name_to_tool_map: dict,
        color_mapping: dict,
        inputs: dict,
        intermediate_steps: List[Tuple[AgentAction, str]],
        run_manager: Any = None,
    ) -> Any:
        output = self.agent.plan(
            intermediate_steps,
            callbacks=run_manager.get_child() if run_manager else None,
            **inputs,
        )

        if isinstance(output, AgentFinish):
            if self._should_block_finish(intermediate_steps):
                self._force_continue_count += 1
                print(
                    "\n[评估器] 阻止提前终止：数据覆盖不足，强制继续推理\n",
                    flush=True,
                )
                return self._build_forced_action(intermediate_steps)
            return output

        if isinstance(output, AgentAction):
            wm = getattr(self.agent._eval_state, "working_memory", None)
            is_duplicate = (
                wm is not None
                and wm.has_similar_query(output.tool, output.tool_input)
            )
            if is_duplicate and self._force_continue_count < self.MAX_FORCE_CONTINUE:
                self._force_continue_count += 1
                print(
                    f"\n[评估器] 检测到重复查询，已阻止: {output.tool}\n",
                    flush=True,
                )
                return self._build_forced_action(intermediate_steps)

            agent_step = self._perform_agent_action(
                name_to_tool_map, color_mapping, output, run_manager
            )
            return [(agent_step.action, agent_step.observation)]

        return output

    def _should_block_finish(
        self, intermediate_steps: List[Tuple[AgentAction, str]]
    ) -> bool:
        if self._force_continue_count >= self.MAX_FORCE_CONTINUE:
            return False

        real_steps = [
            step for step in intermediate_steps
            if getattr(step[0], "tool", "") != "Self thinking"
        ]
        if len(real_steps) < self.MIN_STEPS:
            return True

        used_tools = {getattr(action, "tool", str(action)) for action, _ in real_steps}
        available_tools = {tool.name for tool in self.tools}
        required = available_tools & {"Graph DB", "Relational DB"}
        if not required.issubset(used_tools):
            return True

        evaluation = self.last_evaluation
        if evaluation and not evaluation.get("ready_to_decide", False):
            return True

        return False

    def _build_forced_action(
        self, intermediate_steps: List[Tuple[AgentAction, str]]
    ) -> Any:
        evaluation = self.last_evaluation
        coverage = float(evaluation.get("coverage_score", 0.0) or 0.0)

        if evaluation.get("ready_to_decide", False):
            message = (
                f"评估器已判定数据充分（覆盖度 {coverage:.2f}），"
                f"请基于已获取的数据直接输出 Final answer，勿再重复查询。"
            )
        else:
            missing = evaluation.get("missing_info") or []
            real_steps = [
                step for step in intermediate_steps
                if getattr(step[0], "tool", "") != "Self thinking"
            ]
            if missing:
                message = (
                    f"评估器判定当前证据不足，缺失: {'；'.join(str(m) for m in missing[:3])}。"
                    f"请继续按 Plan 检索，不要输出 Final answer。"
                )
            else:
                message = (
                    f"当前仅完成 {len(real_steps)} 步有效检索，尚未完成数据收集。"
                    f"请严格按照 Plan 继续执行下一步，不要输出 Final answer。"
                )

        print(f"\n[评估器] 强制继续: {message}\n", flush=True)
        # "Self thinking" is a pseudo tool: when a level does not expose it,
        # AgentExecutor turns this into a harmless invalid-tool observation.
        return [
            (
                AgentAction(
                    tool="Self thinking",
                    tool_input=message,
                    log=f"强制继续: {message}",
                ),
                f"系统提示：{message}",
            )
        ]


def make_evaluation_event(
    step: int, evaluation: Dict[str, Any]
) -> Dict[str, Any]:
    """Build the streaming payload consumed by the console trace."""
    return {
        "type": "evaluation",
        "step": step,
        "coverage_score": float(evaluation.get("coverage_score", 0.0) or 0.0),
        "ready_to_decide": bool(evaluation.get("ready_to_decide", False)),
        "method": evaluation.get("method", ""),
        "dimensions": evaluation.get("dimensions", {}),
        "missing_info": evaluation.get("missing_info", []),
        "replan_triggers": evaluation.get("replan_triggers", []),
        "evaluation": evaluation,
    }


def get_last_evaluation(task_manager: Any) -> Dict[str, Any]:
    """Read the evaluator result from any technique instance after ``run``."""
    agent = getattr(task_manager, "agent", None)
    if agent is not None:
        evaluation = getattr(agent, "_last_evaluation", None)
        if evaluation:
            return evaluation
    evaluation = getattr(task_manager, "last_evaluation", None)
    return evaluation or {}
