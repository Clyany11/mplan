"""流式推理回调：把 Planner / Action / Observation / Re-plan 实时推送给 SSE。

与 ReasoningCaptureCallback 的区别：本回调不积累结果，而是每触发一个节点就
立即通过 on_event 把结构化事件发射出去，供 SSE 生成器逐条推给前端。
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict

from langchain.callbacks.base import BaseCallbackHandler
from langchain.schema import AgentAction


def _extract_section(text: str, section: str) -> str:
    """提取 Prompt 中某个英文标签后的内容，直到下一个标签或结尾。"""
    pattern = (
        rf"{section}\s*\d*\s*:\s*(.*?)"
        rf"(?=\n\s*(?:Plan|Current step|Thought|Action|Observation|Re-plan|Final answer)\s*\d*\s*:|\Z)"
    )
    match = re.search(pattern, text, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return ""


class StreamingCallback(BaseCallbackHandler):
    """把 AgentExecutor 的每一步推理实时发射为事件。"""

    def __init__(self, on_event: Callable[[Dict[str, Any]], None]) -> None:
        super().__init__()
        self._on_event = on_event
        self._step = 0
        self._last_plan = ""

    def on_agent_action(self, action: AgentAction, **kwargs: Any) -> None:
        log_text = str(action.log or "")
        thought = _extract_section(log_text, "Thought")
        current_step = _extract_section(log_text, "Current step")
        plan = _extract_section(log_text, "Plan")
        replan = _extract_section(log_text, "Re-plan")

        # 计划首次出现或发生变化时单独推送一次
        if plan and plan != self._last_plan:
            self._last_plan = plan
            self._on_event({
                "type": "plan",
                "plan": plan,
                "updated": self._step > 0,
            })

        # 重规划：模型在 Re-plan 标签回复 Y
        if replan.strip().upper().startswith("Y"):
            self._on_event({
                "type": "replan",
                "reason": thought[:300],
                "new_plan": plan,
            })

        self._step += 1
        self._on_event({
            "type": "action",
            "step": self._step,
            "current_step": current_step,
            "thought": thought,
            "tool": str(action.tool),
            "tool_input": str(action.tool_input),
        })

    def on_tool_end(self, output: str, **kwargs: Any) -> None:
        self._on_event({
            "type": "observation",
            "step": self._step,
            "summary": str(output or "")[:2000],
        })

    def on_llm_error(self, error: Any, **kwargs: Any) -> None:
        self._on_event({"type": "error", "message": str(error)})

    def on_tool_error(self, error: Any, **kwargs: Any) -> None:
        self._on_event({"type": "error", "message": str(error)})
