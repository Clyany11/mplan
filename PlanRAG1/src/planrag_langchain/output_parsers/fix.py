from __future__ import annotations

from typing import TypeVar

from langchain.chains.llm import LLMChain

from langchain.schema import BaseOutputParser, BasePromptTemplate, OutputParserException
from langchain.schema.language_model import BaseLanguageModel
from langchain.prompts import PromptTemplate

STRICT_FIX_PROMPT = PromptTemplate(
    input_variables=["instructions", "completion", "error"],
    template=(
        "You are a strict output reformatter.\n"
        "Your job is ONLY to rewrite the given completion so that it EXACTLY follows the format instructions.\n\n"
        "Rules:\n"
        "- Do NOT change the task/question/topic.\n"
        "- Do NOT introduce new tools, databases, examples, or new questions.\n"
        "- Do NOT add any markdown (no **, no code fences).\n"
        "- Output ONLY the corrected completion. No preface, no explanation.\n"
        "- If the completion already follows the instructions, output it unchanged.\n\n"
        "FORMAT INSTRUCTIONS:\n"
        "{instructions}\n\n"
        "PARSING ERROR:\n"
        "{error}\n\n"
        "COMPLETION TO FIX:\n"
        "{completion}\n"
    ),
)

T = TypeVar("T")


class OutputFixingParser(BaseOutputParser[T]):
    """Wraps a parser and tries to fix parsing errors."""

    @property
    def lc_serializable(self) -> bool:
        return True

    parser: BaseOutputParser[T]
    retry_chain: LLMChain

    @classmethod
    def from_llm(
        cls,
        llm: BaseLanguageModel,
        parser: BaseOutputParser[T],
        prompt: BasePromptTemplate = STRICT_FIX_PROMPT,
    ) -> OutputFixingParser[T]:
        """Create an OutputFixingParser from a language model and a parser.

        Args:
            llm: llm to use for fixing
            parser: parser to use for parsing
            prompt: prompt to use for fixing

        Returns:
            OutputFixingParser
        """
        chain = LLMChain(llm=llm, prompt=prompt)
        return cls(parser=parser, retry_chain=chain)

    def parse(self, completion: str) -> T:
        ompletion = completion or ""
        if completion.strip() == "":
            # Don't call the fixing LLM when there is nothing to fix.
            raise OutputParserException("Empty LLM output; cannot fix formatting.")
        try:
            parsed_completion = self.parser.parse(completion)
        except OutputParserException as e:
            new_completion = self.retry_chain.run(
                instructions=self.parser.get_format_instructions(),
                completion=completion,
                error=repr(e),
            )
            parsed_completion = self.parser.parse(new_completion)

        return parsed_completion

    async def aparse(self, completion: str) -> T:
        try:
            parsed_completion = self.parser.parse(completion)
        except OutputParserException as e:
            new_completion = await self.retry_chain.arun(
                instructions=self.parser.get_format_instructions(),
                completion=completion,
                error=repr(e),
            )
            parsed_completion = self.parser.parse(new_completion)

        return parsed_completion

    def get_format_instructions(self) -> str:
        return self.parser.get_format_instructions()

    @property
    def _type(self) -> str:
        return "output_fixing"
