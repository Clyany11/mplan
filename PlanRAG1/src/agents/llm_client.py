"""Lightweight LLM client protocol, JSON parser, adapters, and offline mock."""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence, Tuple, Union


class AgentOutputParseError(ValueError):
    """Raised when an LLM output cannot be parsed into a JSON object."""

    def __init__(self, reason: str, raw_text: str = "") -> None:
        super().__init__(reason)
        self.reason = reason
        self.raw_text = raw_text


def _strip_code_fences(text: str) -> str:
    stripped = (text or "").strip()
    fence_match = re.match(
        r"^```(?:json|JSON)?\s*\n(.*?)\n```\s*$",
        stripped,
        re.DOTALL,
    )
    if fence_match:
        return fence_match.group(1).strip()
    return stripped


def extract_json_object(text: str) -> Dict[str, Any]:
    """Extract and parse the first balanced JSON object from LLM text."""
    raw = str(text or "")
    cleaned = _strip_code_fences(raw)
    if not cleaned:
        raise AgentOutputParseError("Empty LLM output", raw_text=raw)

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass

    start = cleaned.find("{")
    if start == -1:
        raise AgentOutputParseError("No JSON object found in output", raw_text=raw)

    depth = 0
    in_string = False
    escape = False
    for idx in range(start, len(cleaned)):
        ch = cleaned[idx]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                candidate = cleaned[start : idx + 1]
                try:
                    parsed = json.loads(candidate)
                except Exception as exc:
                    raise AgentOutputParseError(
                        f"Invalid JSON object syntax: {exc}", raw_text=raw
                    ) from exc
                if not isinstance(parsed, dict):
                    raise AgentOutputParseError(
                        "Parsed JSON is not an object", raw_text=raw
                    )
                return parsed

    raise AgentOutputParseError("Unclosed JSON object in output", raw_text=raw)


class LLMClient(Protocol):
    """Minimal chat completion interface shared by all agents."""

    def chat(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 2048,
    ) -> str:
        """Send OpenAI-format messages and return raw assistant text."""


class OpenAICompatibleLLMClient:
    """Stdlib HTTP client for OpenAI / DeepSeek / vLLM chat-completions endpoints."""

    def __init__(
        self,
        *,
        model: str,
        api_key: str = "",
        base_url: str = "https://api.openai.com/v1",
        timeout: float = 60.0,
        max_retries: int = 3,
    ) -> None:
        self.model = model
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = float(timeout)
        self.max_retries = max(1, int(max_retries))

    def chat(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 2048,
    ) -> str:
        url = f"{self.base_url}/chat/completions"
        payload = json.dumps(
            {
                "model": self.model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        last_err: Optional[Exception] = None
        for attempt in range(self.max_retries):
            req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                choices = body.get("choices") or []
                if not choices:
                    raise RuntimeError("Empty choices in chat completion response")
                msg = choices[0].get("message") or {}
                return str(msg.get("content") or "")
            except (urllib.error.URLError, TimeoutError, RuntimeError) as exc:
                last_err = exc
                if attempt + 1 < self.max_retries:
                    time.sleep(min(2.0**attempt, 4.0))
        raise RuntimeError(f"OpenAICompatibleLLMClient failed: {last_err}")


class LangChainLLMAdapter:
    """Adapts a LangChain chat/LLM object to the lightweight LLMClient protocol."""

    def __init__(self, llm: Any) -> None:
        self.llm = llm

    @staticmethod
    def _to_langchain_messages(messages: List[Dict[str, str]]) -> Any:
        from langchain.schema import AIMessage, HumanMessage, SystemMessage

        converted = []
        for msg in messages:
            role = str(msg.get("role") or "user").strip().lower()
            content = str(msg.get("content") or "")
            if role == "system":
                converted.append(SystemMessage(content=content))
            elif role == "assistant":
                converted.append(AIMessage(content=content))
            else:
                converted.append(HumanMessage(content=content))
        return converted

    @staticmethod
    def _messages_to_prompt(messages: List[Dict[str, str]]) -> str:
        return "\n\n".join(
            f"[{m.get('role', 'user').upper()}]\n{m.get('content', '')}"
            for m in messages
        )

    @staticmethod
    def _extract_content(response: Any) -> str:
        if response is None:
            return ""
        if hasattr(response, "content"):
            return str(response.content or "")
        return str(response)

    def chat(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 2048,
    ) -> str:
        if hasattr(self.llm, "invoke"):
            try:
                lc_msgs = self._to_langchain_messages(messages)
                return self._extract_content(self.llm.invoke(lc_msgs))
            except Exception:
                prompt = self._messages_to_prompt(messages)
                return self._extract_content(self.llm.invoke(prompt))

        if hasattr(self.llm, "predict_messages"):
            lc_msgs = self._to_langchain_messages(messages)
            return self._extract_content(self.llm.predict_messages(lc_msgs))

        prompt = self._messages_to_prompt(messages)
        if hasattr(self.llm, "predict"):
            return self._extract_content(self.llm.predict(prompt))
        if callable(self.llm):
            return self._extract_content(self.llm(prompt))
        raise TypeError(f"Unsupported LLM object for LangChainLLMAdapter: {type(self.llm)!r}")


class MockLLMClient:
    """Deterministic offline LLM client for pytest and dry-run verification."""

    def __init__(
        self,
        responses: Optional[Sequence[Union[str, Dict[str, Any]]]] = None,
        *,
        handler: Optional[Callable[[List[Dict[str, str]], int], Union[str, Dict[str, Any]]]] = None,
    ) -> None:
        self._queue: List[Union[str, Dict[str, Any]]] = list(responses or [])
        self._handler = handler
        self.calls: List[Dict[str, Any]] = []

    def chat(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 2048,
    ) -> str:
        call_idx = len(self.calls)
        self.calls.append(
            {
                "call_idx": call_idx,
                "messages": list(messages),
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        )
        if self._handler is not None:
            reply = self._handler(messages, call_idx)
        elif self._queue:
            reply = self._queue.pop(0)
        else:
            raise RuntimeError("MockLLMClient response queue exhausted")

        if isinstance(reply, dict):
            return json.dumps(reply, ensure_ascii=False)
        return str(reply)


def chat_json(
    client: LLMClient,
    messages: List[Dict[str, str]],
    *,
    max_retries: int = 1,
    temperature: float = 0.0,
    max_tokens: int = 2048,
) -> Tuple[Dict[str, Any], str]:
    """Call LLMClient and parse a JSON object with bounded format-repair retries."""
    convo = list(messages)
    last_raw = ""
    last_err: Optional[AgentOutputParseError] = None

    for attempt in range(max(0, int(max_retries)) + 1):
        raw = client.chat(convo, temperature=temperature, max_tokens=max_tokens)
        last_raw = raw
        try:
            return extract_json_object(raw), raw
        except AgentOutputParseError as exc:
            last_err = exc
            if attempt >= max_retries:
                break
            convo = convo + [
                {"role": "assistant", "content": raw},
                {
                    "role": "user",
                    "content": (
                        f"Your previous response was not a valid JSON object ({exc.reason}). "
                        "Reply ONLY with a valid JSON object matching the schema."
                    ),
                },
            ]

    assert last_err is not None
    raise last_err
