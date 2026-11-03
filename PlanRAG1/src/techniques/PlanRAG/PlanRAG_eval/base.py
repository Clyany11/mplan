import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from pydantic import Field, PrivateAttr

from langchain.agents.agent import Agent, AgentExecutor, AgentOutputParser
from langchain.base_language import BaseLanguageModel
from langchain.callbacks.base import BaseCallbackManager
from langchain.chains.llm import LLMChain
from langchain.prompts.base import BasePromptTemplate
from langchain.prompts.chat import (
    ChatPromptTemplate,
    HumanMessagePromptTemplate,
    SystemMessagePromptTemplate,
)
from langchain.schema import AgentAction, AgentFinish
from langchain.tools import BaseTool

from techniques.PlanRAG.PlanRAG.prompt import (
    PREFIX, PREFIX_BY_LEVEL, HUMAN_MESSAGE_TEMPLATE,
)
from techniques.PlanRAG.PlanRAG.output_parser import TaskManagerOutputParserWithRetries
from techniques.PlanRAG.PlanRAG.evaluator import DecisionEvaluator
from techniques.PlanRAG.PlanRAG.memory import WorkingMemory

from .prompt import (
    FORMAT_INSTRUCTIONS_EVAL,
    SUFFIX as EVAL_SUFFIX,
)

LEVEL_TOOL_NAMES = {
    "L1": {"Relational DB"},
    "L2": {"Graph DB"},
    "L3": {"Graph DB", "Relational DB", "Self thinking"},
    "L4": {"Graph DB", "Relational DB", "Self thinking"},
}


def _normalize_level(level: Optional[str]) -> str:
    normalized = str(level or "").strip().upper()
    return normalized if normalized in LEVEL_TOOL_NAMES else "DEFAULT"


def _select_tools_for_level(
    tools: Sequence[BaseTool], level: Optional[str]
) -> List[BaseTool]:
    normalized = _normalize_level(level)
    allowed_names = LEVEL_TOOL_NAMES.get(normalized)
    if allowed_names is None:
        return list(tools)
    selected = [tool for tool in tools if tool.name in allowed_names]
    return selected or list(tools)


def _extract_question_and_rules(model_input: str) -> Tuple[str, str]:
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


class TaskManagerAgentEval(Agent):
    output_parser: AgentOutputParser = Field(
        default_factory=TaskManagerOutputParserWithRetries
    )
    evaluator: Any = None
    _question_cache: str = PrivateAttr(default="")
    _rules_cache: str = PrivateAttr(default="")
    _working_memory: Any = PrivateAttr(default=None)
    _last_step_count: int = PrivateAttr(default=0)
    _last_evaluation: dict = PrivateAttr(default_factory=dict)

    class Config:
        arbitrary_types_allowed = True

    @property
    def observation_prefix(self) -> str:
        return "Observation:"

    @property
    def llm_prefix(self) -> str:
        return ""

    def _construct_scratchpad(
        self, intermediate_steps: List[Tuple[AgentAction, str]]
    ) -> str:
        agent_scratchpad = super()._construct_scratchpad(intermediate_steps)
        if not isinstance(agent_scratchpad, str):
            raise ValueError("agent_scratchpad should be of type string.")

        if not agent_scratchpad:
            return agent_scratchpad

        if self.evaluator is None or not intermediate_steps:
            return (
                f"This was your previous work "
                f"(but I haven't seen any of it! I only see what "
                f"you return as final answer):\n{agent_scratchpad}"
            )

        wm = self._working_memory
        if wm is not None:
            new_steps = intermediate_steps[self._last_step_count:]
            for action, observation in new_steps:
                wm.add_step(action, observation)
            self._last_step_count = len(intermediate_steps)

        question = self._question_cache or ""
        rules = self._rules_cache or ""

        evaluation = self.evaluator.evaluate(
            question=question,
            rules=rules,
            intermediate_steps=intermediate_steps,
            current_step=len(intermediate_steps),
            working_memory=wm,
        )

        self._last_evaluation = evaluation

        eval_text = self.evaluator.format_evaluation_for_scratchpad(evaluation)

        memory_context = wm.to_context_string() if wm is not None else ""

        print(
            f"\n{'='*60}\n"
            f"[评估器] 第 {len(intermediate_steps)} 步评估"
            f"  |  覆盖度: {evaluation.get('coverage_score', 0):.2f}"
            f"  |  方式: {evaluation.get('method', '?')}"
            f"  |  可决策: {'是' if evaluation.get('ready_to_decide') else '否'}"
            f"\n{'='*60}\n",
            flush=True,
        )

        return (
            f"This was your previous work "
            f"(but I haven't seen any of it! I only see what "
            f"you return as final answer):\n{agent_scratchpad}"
            f"\n{eval_text}"
            f"\n{memory_context}"
        )

    @classmethod
    def _validate_tools(cls, tools: Sequence[BaseTool]) -> None:
        pass

    @classmethod
    def _get_default_output_parser(
        cls, llm: Optional[BaseLanguageModel] = None, **kwargs: Any
    ) -> AgentOutputParser:
        return TaskManagerOutputParserWithRetries.from_llm(llm=llm)

    @property
    def _stop(self) -> List[str]:
        return ["Observation:"]

    @classmethod
    def create_prompt(
        cls,
        tools: Sequence[BaseTool],
        prefix: str = PREFIX,
        suffix: str = EVAL_SUFFIX,
        human_message_template: str = HUMAN_MESSAGE_TEMPLATE,
        format_instructions: str = FORMAT_INSTRUCTIONS_EVAL,
        input_variables: Optional[List[str]] = None,
        memory_prompts: Optional[List[BasePromptTemplate]] = None,
    ) -> BasePromptTemplate:
        tool_strings = []
        for tool in tools:
            args_schema = re.sub("}", "}}}}", re.sub("{", "{{{{", str(tool.args)))
            tool_strings.append(f"{tool.name}: {tool.description}, args: {args_schema}")
        formatted_tools = "\n".join(tool_strings)
        tool_names = ", ".join([tool.name for tool in tools])
        format_instructions = format_instructions.format(tool_names=tool_names)

        template = "\n\n".join([prefix, formatted_tools, format_instructions, suffix])
        if input_variables is None:
            input_variables = ["input", "agent_scratchpad"]

        _memory_prompts = memory_prompts or []
        messages = [
            SystemMessagePromptTemplate.from_template(template),
            *_memory_prompts,
            HumanMessagePromptTemplate.from_template(human_message_template),
        ]
        return ChatPromptTemplate(input_variables=input_variables, messages=messages)

    @classmethod
    def from_llm_and_tools(
        cls,
        llm: BaseLanguageModel,
        tools: Sequence[BaseTool],
        callback_manager: Optional[BaseCallbackManager] = None,
        output_parser: Optional[AgentOutputParser] = None,
        prefix: str = PREFIX,
        suffix: str = EVAL_SUFFIX,
        human_message_template: str = HUMAN_MESSAGE_TEMPLATE,
        format_instructions: str = FORMAT_INSTRUCTIONS_EVAL,
        input_variables: Optional[List[str]] = None,
        memory_prompts: Optional[List[BasePromptTemplate]] = None,
        **kwargs: Any,
    ) -> Agent:
        level = _normalize_level(kwargs.pop("level", None))
        selected_tools = _select_tools_for_level(tools, level)
        prefix = PREFIX_BY_LEVEL.get(level, prefix)
        cls._validate_tools(selected_tools)
        prompt = cls.create_prompt(
            selected_tools,
            prefix=prefix,
            suffix=suffix,
            human_message_template=human_message_template,
            format_instructions=format_instructions,
            input_variables=input_variables,
            memory_prompts=memory_prompts,
        )
        llm_chain = LLMChain(
            llm=llm,
            prompt=prompt,
            callback_manager=callback_manager,
        )
        tool_names = [tool.name for tool in selected_tools]
        _output_parser = output_parser or cls._get_default_output_parser(llm=llm)
        return cls(
            llm_chain=llm_chain,
            allowed_tools=tool_names,
            output_parser=_output_parser,
            evaluator=DecisionEvaluator(llm=llm),
            **kwargs,
        )

    @property
    def _agent_type(self) -> str:
        raise ValueError


class TaskManagerChainEval(AgentExecutor):
    @classmethod
    def from_llm_and_tools(
        cls, llm: BaseLanguageModel, tools: Sequence[BaseTool], **kwargs: Any
    ) -> AgentExecutor:
        level = _normalize_level(kwargs.pop("level", None))
        selected_tools = _select_tools_for_level(tools, level)
        agent = TaskManagerAgentEval.from_llm_and_tools(
            llm, selected_tools, level=level
        )
        return cls(
            agent=agent,
            tools=selected_tools,
            max_iterations=kwargs.pop("max_iterations", 12),
            **kwargs,
        )

    def run(self, *args: Any, **kwargs: Any) -> Any:
        if args:
            model_input = str(args[0])
        else:
            model_input = str(kwargs.get("input", ""))

        question, rules = _extract_question_and_rules(model_input)

        if hasattr(self.agent, '_question_cache'):
            self.agent._question_cache = question
            self.agent._rules_cache = rules

        self.agent._working_memory = WorkingMemory(
            question=question,
            rules=rules,
        )
        self.agent._last_step_count = 0

        return super().run(*args, **kwargs)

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
                print(
                    "\n[评估器] 阻止提前终止：未满足最低步数或双数据库要求，强制继续推理\n",
                    flush=True,
                )
                return self._force_continue(intermediate_steps)
            return output

        if isinstance(output, AgentAction):
            wm = self.agent._working_memory
            if wm is not None and wm.is_duplicate_query(output):
                last_eval = getattr(self.agent, "_last_evaluation", {})
                if last_eval.get("ready_to_decide", False):
                    print(
                        f"\n[评估器] 覆盖度已达标，阻止重复查询，引导输出 Final answer\n",
                        flush=True,
                    )
                    return self._force_continue(intermediate_steps)
                else:
                    print(
                        f"\n[评估器] 检测到重复查询，已阻止: {output.tool}\n",
                        flush=True,
                    )
                    return self._force_continue(intermediate_steps)

            agent_step = self._perform_agent_action(
                name_to_tool_map, color_mapping, output, run_manager
            )
            return [(agent_step.action, agent_step.observation)]

        return output

    def _should_block_finish(
        self, intermediate_steps: List[Tuple[AgentAction, str]]
    ) -> bool:
        if len(intermediate_steps) < 3:
            return True

        used_tools = set()
        for action, _ in intermediate_steps:
            used_tools.add(getattr(action, "tool", str(action)))

        available_tools = {tool.name for tool in self.tools}
        required = available_tools & {"Graph DB", "Relational DB"}
        if not required.issubset(used_tools):
            return True

        last_eval = getattr(self.agent, "_last_evaluation", {})
        if last_eval and not last_eval.get("ready_to_decide", False):
            return True

        return False

    def _force_continue(
        self,
        intermediate_steps: List[Tuple[AgentAction, str]],
    ) -> Any:
        last_eval = getattr(self.agent, "_last_evaluation", {})
        if last_eval.get("ready_to_decide", False):
            print(
                f"\n[评估器] 数据已充分，强制输出 Final answer\n",
                flush=True,
            )
            return AgentFinish(
                return_values={
                    "output": (
                        f"评估器已判定数据充分（覆盖度 {last_eval.get('coverage_score', 0):.2f}），"
                        f"请基于已获取的数据直接输出最终答案。"
                    )
                },
                log="评估器强制终止",
            )

        used_tools = set()
        for action, _ in intermediate_steps:
            used_tools.add(getattr(action, "tool", str(action)))
        available_tools = {tool.name for tool in self.tools}
        missing = []
        if "Relational DB" not in used_tools and "Relational DB" in available_tools:
            missing.append("Relational DB")
        if "Graph DB" not in used_tools and "Graph DB" in available_tools:
            missing.append("Graph DB")
        if len(intermediate_steps) < 3:
            missing.append(f"至少再执行 {3 - len(intermediate_steps)} 步")

        if missing:
            tool_input = (
                f"当前仅执行了 {len(intermediate_steps)} 步，远未完成 Plan 中的所有步骤。"
                f"缺失: {', '.join(missing)}。"
                f"请严格按照 Plan 继续执行下一步，不要输出 Final answer。"
            )
        else:
            tool_input = (
                f"当前已执行 {len(intermediate_steps)} 步，评估器判定数据不足。"
                f"请基于已有数据继续推理，或执行新的查询。"
            )

        fallback_tool = "Self thinking"
        if available_tools and "Self thinking" not in available_tools:
            fallback_tool = next(iter(available_tools))

        return [
            (
                AgentAction(
                    tool=fallback_tool,
                    tool_input=tool_input,
                    log=f"强制继续: {tool_input}",
                ),
                f"系统提示：{tool_input}",
            )
        ]