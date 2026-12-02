import io
import json
import queue
import re
import threading
from contextlib import redirect_stdout
from typing import Any, Dict, Iterator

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

    def run_stream(self, **kwargs) -> Iterator[str]:
        """SSE 生成器：后台线程跑推理，主线程把事件逐条推给前端。"""
        events: "queue.Queue[Dict[str, Any]]" = queue.Queue()

        def on_event(event: Dict[str, Any]) -> None:
            events.put(event)

        def worker() -> None:
            try:
                result = run_planrag(**kwargs, on_event=on_event)
                events.put({
                    "type": "answer",
                    "answer": str(result.get("answer") or ""),
                    "question_id": result.get("question_id", ""),
                    "scenario_id": result.get("scenario_id", ""),
                    "coverage_score": result.get("coverage_score", 0.0),
                    "evaluation": result.get("evaluation") or {},
                })
            except Exception as exc:
                events.put({"type": "error", "message": str(exc)})
            finally:
                events.put({"type": "done"})

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()

        while True:
            event = events.get()
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            if event.get("type") in {"done", "error"}:
                break

    @staticmethod
    def _strip_ansi(text: str) -> str:
        ansi_pattern = re.compile(r"\x1b\[[0-9;]*m")
        return ansi_pattern.sub("", text)
