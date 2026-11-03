import io
import re
from contextlib import redirect_stdout

from backend.core.bootstrap import bootstrap_src_path

bootstrap_src_path()

from app_runner import run_planrag


class PlanRAGService:
    def run(self, **kwargs):
        return run_planrag(**kwargs)

    def run_text(self, **kwargs) -> str:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            result = run_planrag(**kwargs)

        trace = self._strip_ansi(buffer.getvalue()).strip()
        sections = [f"Question: {result['question']}"]
        if trace:
            sections.append(trace)
        sections.append(f"Final answer: {result['answer']}")
        return "\n\n".join(sections)

    @staticmethod
    def _strip_ansi(text: str) -> str:
        ansi_pattern = re.compile(r"\x1b\[[0-9;]*m")
        return ansi_pattern.sub("", text)
