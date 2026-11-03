"""Callback handler that captures AgentExecutor intermediate reasoning steps."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from langchain.callbacks.base import BaseCallbackHandler
from langchain.schema import AgentAction


class ReasoningCaptureCallback(BaseCallbackHandler):
    """Records every agent action → observation pair during inference.

    Attach to an AgentExecutor.run() call via `callbacks=[capture]` and read
    `capture.steps` and `capture.final_answer` afterwards.
    """

    def __init__(self) -> None:
        super().__init__()
        self.steps: List[Dict[str, Any]] = []
        self._current: Optional[Dict[str, Any]] = None
        self.final_answer: str = ""
        self.plan_text: str = ""
        self._first_thought: str = ""

    def on_agent_action(self, action: AgentAction, **kwargs: Any) -> None:
        log_text = str(action.log or "")
        # Extract Thought / Plan from the log text
        thought = _extract_section(log_text, "Thought")
        if not self.plan_text:
            self.plan_text = _extract_section(log_text, "Plan")
        if not self._first_thought and thought:
            self._first_thought = thought

        self._current = {
            "thought": thought[:500],
            "tool": str(action.tool),
            "tool_input": str(action.tool_input)[:500],
        }

    def on_tool_end(self, output: str, **kwargs: Any) -> None:
        if self._current is not None:
            obs = str(output or "")
            self._current["observation_summary"] = _summarize_observation(obs)
            self._current["observation_raw"] = obs[:2000]
            self.steps.append(self._current)
            self._current = None

    def on_agent_finish(self, finish: Any, **kwargs: Any) -> None:
        self.final_answer = str(
            finish.return_values.get("output", "")
            if hasattr(finish, "return_values")
            else finish
        )

    def to_reasoning_summary(self) -> str:
        """Compact text representation of the reasoning chain."""
        lines: List[str] = []
        if self.plan_text:
            lines.append(f"计划: {self.plan_text[:300]}")
        for i, step in enumerate(self.steps, 1):
            tool = step.get("tool", "?")
            obs_sum = step.get("observation_summary", "")[:200]
            thought = step.get("thought", "")[:100]
            lines.append(
                f"Step{i}: {tool} → {obs_sum}"
                + (f" ｜ {thought}" if thought else "")
            )
        if not lines:
            return ""
        return "\n".join(lines)

    def extract_key_facts(self) -> Dict[str, Any]:
        """Extract a flat dict of key facts from all observations."""
        facts: Dict[str, Any] = {}
        for step in self.steps:
            raw = step.get("observation_raw", "")
            try:
                data = json.loads(raw)
                if isinstance(data, dict):
                    rows = data.get("rows", [])
                    if isinstance(rows, list):
                        for row in rows:
                            if isinstance(row, dict):
                                for key, value in row.items():
                                    if value is not None and key not in (
                                        "query", "row_count", "columns",
                                    ):
                                        facts[_norm_key(key)] = _truncate(str(value), 80)
            except (json.JSONDecodeError, TypeError):
                pass
        return facts


def _extract_section(text: str, section: str) -> str:
    """Extract content after a section label until the next label or end."""
    import re
    # Look for "Label:" or "Label :" with possible numbering
    pattern = rf"{section}\s*\d*\s*:\s*(.*?)(?=\n\s*(?:Plan|Current step|Thought|Action|Observation|Re-plan|Final answer)\s*\d*\s*:|\Z)"
    match = re.search(pattern, text, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return ""


def _summarize_observation(obs: str) -> str:
    """Short summary of a tool observation for storage."""
    try:
        data = json.loads(obs)
        if isinstance(data, dict):
            n = data.get("row_count", 0)
            cols = data.get("columns", [])
            return f"{n} rows, cols={cols[:6]}" if cols else f"{n} rows"
    except (json.JSONDecodeError, TypeError):
        pass
    # Plain string observation
    return obs[:200]


def _norm_key(key: str) -> str:
    import re
    return re.sub(r"[^a-z0-9_一-鿿]", "_", key.strip().lower())


def _truncate(value: str, max_len: int) -> str:
    return value if len(value) <= max_len else value[:max_len] + "…"
