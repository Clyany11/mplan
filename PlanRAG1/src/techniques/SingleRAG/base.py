import json
import re
from typing import Any, Dict, Sequence

from langchain.base_language import BaseLanguageModel
from langchain.chains.llm import LLMChain
from langchain.utils.input import print_text
from langchain.prompts.chat import (
    ChatPromptTemplate,
    HumanMessagePromptTemplate,
    SystemMessagePromptTemplate,
)

from langchain.schema import AgentAction
from langchain.tools import BaseTool

from techniques.eval_support import (
    EvaluationState,
    extract_question_and_rules,
    make_evaluation_event,
    normalize_eval_level,
)
from techniques.PlanRAG.PlanRAG.evaluator import DecisionEvaluator
from techniques.SingleRAG.prompt import (
    FORMAT_INSTRUCTIONS,
    FORMAT_INSTRUCTIONS_AFTER_RETRIEVE,
    HUMAN_MESSAGE_TEMPLATE,
    PREFIX,
    PREFIX_AFTER_RETRIEVE,
    PREFIX_AFTER_RETRIEVE_BY_LEVEL,
    PREFIX_BY_LEVEL,
    SUFFIX,
    SUFFIX_AFTER_RETRIEVE,
)
from techniques.SingleRAG.output_parser import TaskManagerOutputParser


class TaskManagerSingleRAG:
    _MAX_OBSERVATION_ROWS = 200
    _MAX_STRING_LENGTH = 10000
    _CORE_SPEC_KEYS = {
        "speed_mach",
        "trajectory",
        "guidance",
        "rcs",
        "max_range_km",
        "min_range_km",
        "reaction_time_sec",
        "preferred_targets",
        "threat_class",
        "launch_domain",
        "flight_profile",
        "penetration",
        "threat_band",
        "speed_band",
        "interceptor_class",
        "engagement_layer",
        "engagement_domain",
        "kill_mechanism",
    }

    def __init__(self, db_engine=None):
        self.db_engine = db_engine
        self.llm = None
        self.last_evaluation: Dict[str, Any] = {}
        self.coverage_score = 0.0
        self._on_event = None

    def from_llm_and_tools(self, llm: BaseLanguageModel, tools: Sequence[BaseTool], **kwargs: Any):
        self.llm = llm
        human_message_template = HUMAN_MESSAGE_TEMPLATE
        supported_tools = [tool for tool in tools if tool.name in {"Graph DB", "Relational DB"}]

        answering_format_instructions = FORMAT_INSTRUCTIONS_AFTER_RETRIEVE
        answering_suffix = SUFFIX_AFTER_RETRIEVE

        retrieving_suffix = SUFFIX

        self.tools_by_name = {}
        for tool in supported_tools:
            self.tools_by_name[tool.name] = tool
        self.tools_by_level: Dict[str, Dict[str, BaseTool]] = {}
        self.retrieving_chains: Dict[str, LLMChain] = {}
        self.answering_chains: Dict[str, LLMChain] = {}

        level_tool_names = {
            "L1": ["Relational DB"],
            "L2": ["Graph DB"],
            "L3": ["Graph DB", "Relational DB"],
            "L4": ["Graph DB", "Relational DB"],
            "DEFAULT": ["Graph DB", "Relational DB"],
        }

        def select_tools(names):
            selected = [self.tools_by_name[name] for name in names if name in self.tools_by_name]
            return selected or supported_tools

        def build_retrieving_chain(prefix: str, selected_tools: Sequence[BaseTool]) -> LLMChain:
            tool_names = ", ".join([tool.name for tool in selected_tools])
            retrieving_format_instructions = FORMAT_INSTRUCTIONS.format(tool_names=tool_names)
            tool_strings = []
            for tool in selected_tools:
                args_schema = re.sub("}", "}}}}", re.sub("{", "{{{{", str(tool.args)))
                tool_strings.append(f"{tool.name}: {tool.description}, args: {args_schema}")
            formatted_tools = "\n".join(tool_strings)
            retrieving_template = "\n\n".join(
                [prefix, formatted_tools, retrieving_format_instructions, retrieving_suffix]
            )
            retrieving_messages = [
                SystemMessagePromptTemplate.from_template(retrieving_template),
                HumanMessagePromptTemplate.from_template(human_message_template),
            ]
            retrieving_prompt = ChatPromptTemplate(
                input_variables=["input"], messages=retrieving_messages, output_key="query"
            )
            return LLMChain(llm=llm, prompt=retrieving_prompt, verbose=True)

        def build_answering_chain(prefix: str) -> LLMChain:
            answering_template = "\n\n".join([prefix, answering_format_instructions, answering_suffix])
            answering_messages = [
                SystemMessagePromptTemplate.from_template(answering_template),
                HumanMessagePromptTemplate.from_template(human_message_template),
            ]
            answering_prompt = ChatPromptTemplate(
                input_variables=["input"], messages=answering_messages, output_key="output"
            )
            return LLMChain(llm=llm, prompt=answering_prompt, verbose=True)

        for level, names in level_tool_names.items():
            selected = select_tools(names)
            self.tools_by_level[level] = {tool.name: tool for tool in selected}
            retrieving_prefix = PREFIX_BY_LEVEL.get(level, PREFIX)
            answering_prefix = PREFIX_AFTER_RETRIEVE_BY_LEVEL.get(level, PREFIX_AFTER_RETRIEVE)
            self.retrieving_chains[level] = build_retrieving_chain(retrieving_prefix, selected)
            self.answering_chains[level] = build_answering_chain(answering_prefix)

        self.retrieving_chain = self.retrieving_chains["DEFAULT"]
        self.answering_chain = self.answering_chains["DEFAULT"]

        return self

    @staticmethod
    def _detect_level(question: Any) -> str:
        text = str(question or "")
        patterns = [
            r"\blevel\s*=\s*(L[1-4])\b",
            r"['\"]level['\"]\s*:\s*['\"](L[1-4])['\"]",
            r"\blevel\s*:\s*(L[1-4])\b",
            r"\b(L[1-4])\b",
        ]
        for pattern in patterns:
            match = re.search(pattern, text, flags=re.IGNORECASE)
            if match:
                return match.group(1).upper()
        return "DEFAULT"

    @staticmethod
    def _extract_chain_output(result, output_key):
        if isinstance(result, dict):
            if output_key in result:
                return result[output_key]
            if "text" in result:
                return result["text"]
        return result

    @classmethod
    def _compact_tool_result(cls, result: Any) -> str:
        """Keep SingleRAG observations concise without changing tool behavior."""
        try:
            payload = json.loads(result) if isinstance(result, str) else result
        except Exception:
            payload = result

        compacted = cls._compact_value(payload)
        if isinstance(compacted, str):
            return compacted
        return json.dumps(compacted, ensure_ascii=False, separators=(",", ":"))

    @classmethod
    def _compact_value(cls, value: Any) -> Any:
        if isinstance(value, dict):
            compacted = {}
            for key, val in value.items():
                if key in {"query", "table_markdown"}:
                    continue
                if key == "columns" and "rows" in value:
                    continue
                if key in {"core_specs", "core_specs_json"}:
                    parsed = cls._try_parse_json(val)
                    if isinstance(parsed, dict):
                        compacted[key] = {
                            spec_key: cls._compact_value(parsed[spec_key])
                            for spec_key in cls._CORE_SPEC_KEYS
                            if spec_key in parsed
                        }
                    else:
                        compacted[key] = cls._compact_value(parsed)
                    continue
                compacted[key] = cls._compact_value(val)
            return compacted
        if isinstance(value, list):
            compacted = [cls._compact_value(item) for item in value[:cls._MAX_OBSERVATION_ROWS]]
            if len(value) > cls._MAX_OBSERVATION_ROWS:
                compacted.append({"truncated_items": len(value) - cls._MAX_OBSERVATION_ROWS})
            return compacted
        if isinstance(value, str):
            parsed = cls._try_parse_json(value)
            if parsed is not value:
                return cls._compact_value(parsed)
            if len(value) > cls._MAX_STRING_LENGTH:
                return value[:cls._MAX_STRING_LENGTH] + "...<truncated>"
        return value

    @staticmethod
    def _try_parse_json(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        stripped = value.strip()
        if not stripped or stripped[0] not in "[{":
            return value
        try:
            return json.loads(stripped)
        except Exception:
            return value

    def run(self, question):
        print("\n\n\033[1m> Entering new TaskManagerChain chain...\033[0m")
        level = self._detect_level(question)
        retrieving_chain = self.retrieving_chains.get(level, self.retrieving_chain)
        answering_chain = self.answering_chains.get(level, self.answering_chain)
        tools_by_name = self.tools_by_level.get(level, self.tools_by_name)
        print_text(f"SingleRAG level route: {level}", color="yellow", end="\n")

        query_result = retrieving_chain.invoke({"input": question})
        query_raw = self._extract_chain_output(query_result, "query")
        print_text(query_raw, color="green", end="\n")

        parsed_output = TaskManagerOutputParser().parse(query_raw)
        if hasattr(parsed_output, "return_values"):
            return parsed_output.return_values["output"]

        query = parsed_output.tool_input
        selected_tool = tools_by_name.get(parsed_output.tool)
        if selected_tool is None:
            allowed = ", ".join(sorted(tools_by_name))
            raise ValueError(
                f"Unsupported SingleRAG tool selected for {level}: {parsed_output.tool}. "
                f"Allowed tools: {allowed}"
            )

        retrieved_data = selected_tool.run(query)
        compact_retrieved_data = self._compact_tool_result(retrieved_data)
        print_text("\nObservation:", end="\n")
        print_text(compact_retrieved_data, color="blue", end="\n")

        # 评估器：审计本次检索对决策问题的四维覆盖情况，并把反馈交给作答链。
        question_text, rules = extract_question_and_rules(str(question))
        eval_state = EvaluationState(
            level=level,
            question=question_text,
            rules=rules,
            available_tools=list(tools_by_name),
            evaluator=DecisionEvaluator(
                llm=self.llm, level=normalize_eval_level(level)
            ),
        )
        eval_state.working_memory.add_step(
            tool=parsed_output.tool,
            action_input=query,
            observation=compact_retrieved_data,
            thought="",
        )
        evaluation = eval_state.evaluate([
            (
                AgentAction(
                    tool=parsed_output.tool,
                    tool_input=query,
                    log="",
                ),
                compact_retrieved_data,
            )
        ])
        self.last_evaluation = evaluation
        self.coverage_score = float(evaluation.get("coverage_score", 0.0) or 0.0)
        eval_feedback = eval_state.feedback_text(evaluation)
        if self._on_event is not None:
            try:
                self._on_event(make_evaluation_event(1, evaluation))
            except Exception:
                pass
        print(
            f"\n{'='*60}\n"
            f"[评估器] SingleRAG 检索评估"
            f"  |  覆盖度: {self.coverage_score:.2f}"
            f"  |  方式: {evaluation.get('method', '?')}"
            f"  |  可决策: {'是' if evaluation.get('ready_to_decide') else '否'}"
            f"\n{'='*60}\n",
            flush=True,
        )

        chain_input = f"""
{question}
Selected tool: {parsed_output.tool}
Retrieving query:{query}
Retrieved data: {compact_retrieved_data}
"""
        if eval_feedback:
            chain_input += f"\n{eval_feedback}\n"
        answer_result = answering_chain.invoke({"input": chain_input})
        answer_raw = self._extract_chain_output(answer_result, "output")
        print_text(answer_raw, color="green", end="\n")

        final_result = TaskManagerOutputParser().parse(answer_raw)
        if hasattr(final_result, "return_values"):
            return final_result.return_values["output"]
        return answer_raw
