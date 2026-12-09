"""Unified tool executor normalizing LangChain Tools and plain Python callables."""

from __future__ import annotations

import json
import time
from typing import Any, Callable, Dict, List, Optional, Sequence

from .schemas import ToolExecutionResult, ToolSpec


def _coerce_tool_spec(tool: Any) -> ToolSpec:
    if isinstance(tool, ToolSpec):
        return tool
    if isinstance(tool, tuple) and len(tool) >= 2:
        name = str(tool[0])
        func = tool[1]
        desc = str(tool[2]) if len(tool) > 2 else ""
        return ToolSpec(name=name, description=desc, func=func)
    if hasattr(tool, "name"):
        name = str(getattr(tool, "name"))
        desc = str(getattr(tool, "description", "") or "")
        func: Optional[Callable[[str], Any]] = getattr(tool, "func", None)
        if func is None and hasattr(tool, "run"):
            func = getattr(tool, "run")
        if func is not None:
            return ToolSpec(name=name, description=desc, func=func)
    raise TypeError(f"Unsupported tool object: {tool!r}")


class ToolExecutor:
    """Executes registered tools safely and captures errors and latency."""

    def __init__(self, tools: Sequence[Any]) -> None:
        self._specs: Dict[str, ToolSpec] = {}
        self._order: List[str] = []
        for raw in tools:
            spec = _coerce_tool_spec(raw)
            if spec.name not in self._specs:
                self._order.append(spec.name)
            self._specs[spec.name] = spec

    def available_tool_names(self) -> List[str]:
        return list(self._order)

    def format_tools_for_prompt(
        self, *, max_desc_chars: int = 0, unescape_braces: bool = True
    ) -> str:
        lines: List[str] = []
        for name in self._order:
            desc = self._specs[name].description.strip()
            if unescape_braces and desc:
                desc = desc.replace("{{", "{").replace("}}", "}")
            if max_desc_chars > 0 and len(desc) > max_desc_chars:
                desc = desc[: max_desc_chars - 3] + "..."
            lines.append(f"- {name}: {desc}" if desc else f"- {name}")
        return "\n".join(lines)

    @staticmethod
    def _normalize_input(action_input: Any) -> str:
        if action_input is None:
            return ""
        if isinstance(action_input, str):
            return action_input
        if isinstance(action_input, (dict, list)):
            return json.dumps(action_input, ensure_ascii=False)
        return str(action_input)

    def execute(self, tool_name: str, action_input: Any) -> ToolExecutionResult:
        name = str(tool_name or "").strip()
        spec = self._specs.get(name)
        if spec is None:
            # Case-insensitive fallback lookup
            lower = name.lower()
            for k, candidate in self._specs.items():
                if k.lower() == lower:
                    spec = candidate
                    name = k
                    break

        if spec is None:
            return ToolExecutionResult(
                tool_name=name,
                action_input=action_input,
                raw_output="",
                error=f"Unknown tool: {tool_name!r}. Available: {self._order}",
                duration_ms=0.0,
            )

        norm_input = self._normalize_input(action_input)
        t0 = time.perf_counter()
        try:
            raw_output = spec.func(norm_input)
            elapsed = (time.perf_counter() - t0) * 1000.0
            return ToolExecutionResult(
                tool_name=name,
                action_input=norm_input,
                raw_output=raw_output,
                error=None,
                duration_ms=round(elapsed, 2),
            )
        except Exception as exc:
            elapsed = (time.perf_counter() - t0) * 1000.0
            return ToolExecutionResult(
                tool_name=name,
                action_input=norm_input,
                raw_output="",
                error=f"{type(exc).__name__}: {exc}",
                duration_ms=round(elapsed, 2),
            )
