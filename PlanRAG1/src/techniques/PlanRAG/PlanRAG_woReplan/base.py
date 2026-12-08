import re
from typing import Any, List, Optional, Sequence

from pydantic import Field

from langchain.agents.agent import Agent, AgentOutputParser
from langchain.base_language import BaseLanguageModel
from langchain.callbacks.base import BaseCallbackManager
from langchain.chains.llm import LLMChain
from langchain.prompts.base import BasePromptTemplate
from langchain.prompts.chat import (
    ChatPromptTemplate,
    HumanMessagePromptTemplate,
    SystemMessagePromptTemplate,
)
from langchain.tools import BaseTool

from techniques.eval_support import (
    EvaluatedAgent,
    EvaluatedAgentExecutor,
    normalize_eval_level,
)
from techniques.PlanRAG.PlanRAG_woReplan.prompt import (
    FORMAT_INSTRUCTIONS, PREFIX, PREFIX_BY_LEVEL, SUFFIX, HUMAN_MESSAGE_TEMPLATE,
)
from techniques.PlanRAG.PlanRAG_woReplan.output_parser import TaskManagerOutputParserWithRetries
from techniques.PlanRAG.PlanRAG.evaluator import DecisionEvaluator

SCENARIO_TOOL_NAMES = {
    "scenario.observation_lookup",
    "scenario.source_status_lookup",
    "rules.lookup",
}

LEVEL_TOOL_NAMES = {
    "L1": {"Relational DB"},
    "L2": {"Graph DB", "Relational DB"},
    "L3": {"Graph DB", "Relational DB"} | SCENARIO_TOOL_NAMES,
    "L4": {"Graph DB", "Relational DB"} | SCENARIO_TOOL_NAMES,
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


class TaskManagerAgent(EvaluatedAgent):
    output_parser: AgentOutputParser = Field(
        default_factory=TaskManagerOutputParserWithRetries
    )

    @classmethod
    def _get_default_output_parser(
        cls, llm: Optional[BaseLanguageModel] = None, **kwargs: Any
    ) -> AgentOutputParser:
        return TaskManagerOutputParserWithRetries.from_llm(llm=llm)

    @classmethod
    def create_prompt(
        cls,
        tools: Sequence[BaseTool],
        prefix: str = PREFIX,
        suffix: str = SUFFIX,
        human_message_template: str = HUMAN_MESSAGE_TEMPLATE,
        format_instructions: str = FORMAT_INSTRUCTIONS,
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
        suffix: str = SUFFIX,
        human_message_template: str = HUMAN_MESSAGE_TEMPLATE,
        format_instructions: str = FORMAT_INSTRUCTIONS,
        input_variables: Optional[List[str]] = None,
        memory_prompts: Optional[List[BasePromptTemplate]] = None,
        **kwargs: Any,
    ) -> Agent:
        """Construct an agent from an LLM and tools."""
        level = _normalize_level(kwargs.pop("level", None))
        evaluator = kwargs.pop("evaluator", None) or DecisionEvaluator(
            llm=llm, level=normalize_eval_level(level)
        )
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
            evaluator=evaluator,
            **kwargs,
        )

    @property
    def _agent_type(self) -> str:
        raise ValueError


class TaskManagerChain(EvaluatedAgentExecutor):
    """Agent executor for the TaskManagerAgent."""

    @classmethod
    def from_llm_and_tools(
        cls, llm: BaseLanguageModel, tools: Sequence[BaseTool], **kwargs: Any
    ) -> "TaskManagerChain":
        level = _normalize_level(kwargs.pop("level", None))
        evaluator = kwargs.pop("evaluator", None)
        selected_tools = _select_tools_for_level(tools, level)
        agent = TaskManagerAgent.from_llm_and_tools(
            llm, selected_tools, level=level, evaluator=evaluator
        )
        chain = cls(
            agent=agent,
            tools=selected_tools,
            max_iterations=kwargs.pop("max_iterations", 16),
            **kwargs,
        )
        chain._eval_level = normalize_eval_level(level)
        return chain
