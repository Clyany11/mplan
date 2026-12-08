"""Callback handler capturing structured ReAct steps, plan_text, and entity-scoped facts."""

from __future__ import annotations

import ast
import json
import re
from typing import Any, Dict, List

from langchain.callbacks.base import BaseCallbackHandler

from .episode_types import _extract_entities_from_text, _is_error_observation

TRACKED_FACT_KEYS = (
    "max_range_km",
    "detection_range_km",
    "speed_mach",
    "max_speed_kmh",
    "max_altitude_m",
    "quantity",
    "faction",
    "domain",
    "category",
    "engagement_layer",
    "distance_km",
    "dist_km",
    "protected_zone",
    "location_id",
    "status",
)


def _extract_section(text: str, section_name: str) -> str:
    if not text:
        return ""
    pattern = rf"{re.escape(section_name)}\s*[:：]\s*(.*?)(?=\n\s*(?:Plan|Current step|Thought|Action|Action Input|Observation|Final Answer)\s*[:：]|$)"
    m = re.search(pattern, text, re.DOTALL | re.IGNORECASE)
    return m.group(1).strip() if m else ""


def _truncate(text: str, max_len: int = 240) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "").strip())
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 3] + "..."


def _summarize_observation(obs: Any) -> str:
    return _truncate(str(obs or ""), 240)


def _norm_key(key: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", key.strip())


class ReasoningCaptureCallback(BaseCallbackHandler):
    """Captures PlanRAG / PlanRAG_eval agent actions and observations into Episode-ready traces."""

    def __init__(self) -> None:
        super().__init__()
        self.steps: List[Dict[str, Any]] = []
        self._pending_action: Dict[str, Any] = {}
        self.plan_text: str = ""
        self.final_answer: str = ""

    def on_agent_action(self, action: Any, **kwargs: Any) -> None:
        log = str(getattr(action, "log", "") or "")
        extracted_plan = _extract_section(log, "Plan")
        if extracted_plan:
            self.plan_text = _truncate(extracted_plan, 500)
        thought = _extract_section(log, "Thought") or log.strip()
        self._pending_action = {
            "tool": str(getattr(action, "tool", "Unknown")),
            "action_input": str(getattr(action, "tool_input", "")),
            "thought": _truncate(thought, 260),
            "raw_log": log,
        }

    def on_tool_end(self, output: str, **kwargs: Any) -> None:
        obs_str = str(output or "")
        step = (
            dict(self._pending_action)
            if self._pending_action
            else {"tool": "Tool", "action_input": "", "thought": ""}
        )
        step["observation"] = _summarize_observation(obs_str)
        step["raw_observation"] = obs_str
        step["is_error"] = _is_error_observation(obs_str)
        self.steps.append(step)
        self._pending_action = {}

    def on_agent_finish(self, finish: Any, **kwargs: Any) -> None:
        ret = getattr(finish, "return_values", {}) or {}
        if isinstance(ret, dict) and "output" in ret:
            self.final_answer = str(ret["output"])

    def to_reasoning_summary(self, max_steps: int = 6) -> str:
        from .episode_types import _build_reasoning_summary

        return _build_reasoning_summary(
            steps=self.steps,
            plan_summary=self.plan_text,
            max_steps=max_steps,
        )

    def extract_key_facts(self, max_facts: int = 20) -> Dict[str, str]:
        """Extract entity-prefixed key facts from successful tool observations."""
        facts: Dict[str, str] = {}
        for step in self.steps:
            if step.get("is_error"):
                continue
            raw_obs = step.get("raw_observation") or step.get("observation") or ""
            stripped = str(raw_obs).strip()

            parsed: Any = None
            if stripped.startswith(("{", "[")):
                try:
                    parsed = json.loads(stripped)
                except Exception:
                    try:
                        parsed = ast.literal_eval(stripped)
                    except Exception:
                        parsed = None

            if isinstance(parsed, dict):
                parsed = [parsed]
            if isinstance(parsed, list):
                for row in parsed:
                    if not isinstance(row, dict):
                        continue
                    anchor = ""
                    for id_k in ("equip_id", "platform_id", "location_id", "id", "protected_zone"):
                        if row.get(id_k):
                            anchor = str(row[id_k]).strip()
                            break
                    for k, v in row.items():
                        if v is None or isinstance(v, dict):
                            continue
                        skey = f"{anchor}.{_norm_key(str(k))}" if anchor else _norm_key(str(k))
                        facts.setdefault(skey, _truncate(str(v), 80))
                        if len(facts) >= max_facts:
                            return facts
                continue

            for line in stripped.splitlines():
                ents = _extract_entities_from_text(line)
                prefix = ents[0] if ents else ""
                for key in TRACKED_FACT_KEYS:
                    m = re.search(
                        rf"(?:\"{key}\"|'{key}'|\b{key})\s*[:=]\s*(?:'([^']+)'|\"([^\"]+)\"|([^,\s}}\]]+))",
                        line,
                    )
                    if m:
                        val = (m.group(1) or m.group(2) or m.group(3) or "").strip()
                        skey = f"{prefix}.{key}" if prefix else key
                        facts.setdefault(skey, _truncate(val, 80))
                        if len(facts) >= max_facts:
                            return facts
        return facts
