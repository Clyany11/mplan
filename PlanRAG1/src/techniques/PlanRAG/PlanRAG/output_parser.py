from __future__ import annotations

import re
from typing import Optional, Union

from pydantic import Field

from langchain.agents.agent import AgentOutputParser
from langchain.base_language import BaseLanguageModel
from langchain.output_parsers import OutputFixingParser
from langchain.schema import AgentAction, AgentFinish, OutputParserException

from techniques.PlanRAG.PlanRAG.prompt import FORMAT_INSTRUCTIONS

import sys
FINAL_ANSWER_ACTION = "Final answer:"
DEFAULT_TOOL_NAMES = "Graph DB, Relational DB, Self thinking"

class TaskManagerOutputParser(AgentOutputParser):
    def get_format_instructions(self) -> str:
        return FORMAT_INSTRUCTIONS.format(tool_names=DEFAULT_TOOL_NAMES)

    def parse(self, text: str) -> Union[AgentAction, AgentFinish]:

                # Normalize
        text = text or ""
        text = text.strip()

        # Hard stop: empty output should NOT go to fixing prompt (it will hallucinate)
        if text == "":
            raise OutputParserException(
                "Empty LLM output",
                observation="Empty output",
                llm_output=text,
                send_to_llm=False,
            )

        # Remove common markdown fences / chatter prefixes that break parsing
        # (Keep it conservative: don't delete meaningful content.)
        text = re.sub(r"^```(?:\w+)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        text = re.sub(r"^(I'll|I will|Sure,|Okay,).*\n+", "", text, flags=re.IGNORECASE)

        # Human: delete
        text = text.replace("Human: ", "")

        includes_answer = FINAL_ANSWER_ACTION in text
        regex = (
            r"Action\s*\d*\s*:[\s]*(.*?)[\s]*"
            r"Action\s*\d*\s*input\s*\d*\s*:[\s]*(.*?)"
            r"(?=\n(?:Observation|Re-plan|Thought|Final answer)\s*:|\Z)"
        )
        action_match = re.search(regex, text, re.DOTALL)
        final_answer_pos = text.rfind(FINAL_ANSWER_ACTION)
        last_action_pos = max(
            text.rfind("\nAction:"),
            text.rfind("\nAction "),
            text.rfind("Action:"),
            text.rfind("Action "),
        )

        # If the model has already produced a terminal final answer after the last
        # action block, stop the agent instead of forcing another tool step.
        if includes_answer and final_answer_pos > last_action_pos:
            return AgentFinish(
                {"output": text.split(FINAL_ANSWER_ACTION)[-1].strip()}, text
            )

        if action_match:
            action = action_match.group(1).strip()
            action_input = action_match.group(2).strip()
            tool_input = action_input.strip(" ")
            if not (tool_input.startswith("SELECT ") or tool_input.startswith("MATCH ") or tool_input.startswith("WITH ")):
                tool_input = tool_input.strip('"')
            return AgentAction(action, tool_input, text)

        elif includes_answer:
            return AgentFinish(
                {"output": text.split(FINAL_ANSWER_ACTION)[-1].strip()}, text
            )

        if not re.search(r"Action\s*\d*\s*:[\s]*(.*?)", text, re.DOTALL):
            raise OutputParserException(
                f"Could not parse LLM output: `{text}`",
                observation="Invalid Format: Missing 'Action:'",
                llm_output=text,
                send_to_llm=True,
            )
        elif not re.search(
            r"[\s]*Action\s*\d*\s*input\s*\d*\s*:[\s]*(.*)", text, re.DOTALL
        ):
            raise OutputParserException(
                f"Could not parse LLM output: `{text}`",
                observation="Invalid Format:"
                " Missing 'Action input:' after 'Action:'",
                llm_output=text,
                send_to_llm=True,
            )
        else:
            raise OutputParserException(f"Could not parse LLM output: `{text}`")

    @property
    def _type(self) -> str:
        return "TASK MANAGER"

class TaskManagerOutputParserWithRetries(AgentOutputParser):
    base_parser: AgentOutputParser = Field(default_factory=TaskManagerOutputParser)
    output_fixing_parser: Optional[OutputFixingParser] = None

    def get_format_instructions(self) -> str:
        return FORMAT_INSTRUCTIONS.format(tool_names=DEFAULT_TOOL_NAMES)

    def parse(self, text: str) -> Union[AgentAction, AgentFinish]:
        try:
            text = text or ""
            if text.strip() == "":
                # Don't call OutputFixingParser on empty output; it will hallucinate a new task.
                return self.base_parser.parse(text)

            if self.output_fixing_parser is not None:
                return self.output_fixing_parser.parse(text)
            return self.base_parser.parse(text)
        except Exception as e:
            raise OutputParserException(f"Could not parse LLM output: {text}") from e


    @classmethod
    def from_llm(
        cls,
        llm: Optional[BaseLanguageModel] = None,
        base_parser: Optional[TaskManagerOutputParser] = None,
    ) -> TaskManagerOutputParserWithRetries:
        if llm is not None:
            base_parser = base_parser or TaskManagerOutputParser()
            output_fixing_parser = OutputFixingParser.from_llm(
                llm=llm, parser=base_parser
            )
            return cls(output_fixing_parser=output_fixing_parser)
        elif base_parser is not None:
            return cls(base_parser=base_parser)
        else:
            return cls()

    @property
    def _type(self) -> str:
        return "TASK MANAGER WITH RETRIES"
