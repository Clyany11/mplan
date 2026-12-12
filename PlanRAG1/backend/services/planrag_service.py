import io
import json
import logging
import queue
import re
import threading
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, Iterator

from backend.core.bootstrap import bootstrap_src_path

bootstrap_src_path()

from app_runner import run_planrag

logger = logging.getLogger(__name__)

REFLECTION_THRESHOLD = 10
_reflection_lock = threading.Lock()


def _maybe_reflect_async(model: str, model_method: str) -> None:
    """Trigger batch reflection without blocking the answer stream."""
    def task() -> None:
        if not _reflection_lock.acquire(blocking=False):
            return
        try:
            from memory.episode_store import EpisodeStore
            from memory.reflection import build_reflection_client, reflect_and_store

            pending = [
                item for item in EpisodeStore().load()
                if not item.get("reflected")
                and (item.get("evaluation") or {}).get("status") in {"correct", "incorrect"}
            ]
            if len(pending) < REFLECTION_THRESHOLD:
                return
            config_path = str(Path(__file__).resolve().parents[2] / "config.json")
            client = build_reflection_client(config_path, model, model_method)
            reflect_and_store(client, threshold=REFLECTION_THRESHOLD)
        except Exception:
            logger.warning("Background reflection failed", exc_info=True)
        finally:
            _reflection_lock.release()

    threading.Thread(target=task, daemon=True).start()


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
        # 在线演示默认复用深层经验；评测脚本走 run_planrag 默认值（关闭）。
        kwargs.setdefault("use_deep_memory", True)
        events: "queue.Queue[Dict[str, Any]]" = queue.Queue()

        def on_event(event: Dict[str, Any]) -> None:
            events.put(event)

        def worker() -> None:
            try:
                result = run_planrag(
                    **kwargs, on_event=on_event, judge_with_gold=True, record_episode=True,
                )
                events.put({
                    "type": "answer",
                    "answer": str(result.get("answer") or ""),
                    "question_id": result.get("question_id", ""),
                    "scenario_id": result.get("scenario_id", ""),
                    "coverage_score": result.get("coverage_score", 0.0),
                    "verdict": result.get("verdict"),
                    "evaluation": result.get("evaluation") or {},
                })
                if result.get("episode_id"):
                    _maybe_reflect_async(
                        str(kwargs.get("model") or "deepseek-v4-flash"),
                        str(kwargs.get("model_method") or "openai"),
                    )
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
