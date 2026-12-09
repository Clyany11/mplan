"""Lightweight LLM client protocol, JSON parser, adapters, and offline mock."""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence, Tuple, Union

logger = logging.getLogger(__name__)


class AgentOutputParseError(ValueError):
    """Raised when an LLM output cannot be parsed into a JSON object."""

    def __init__(
        self,
        reason: str,
        raw_text: str = "",
        finish_reason: Optional[str] = None,
        attempt_records: Optional[List[Dict[str, Any]]] = None,
        last_meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.raw_text = raw_text
        self.finish_reason = finish_reason
        self.attempt_records: List[Dict[str, Any]] = list(attempt_records or [])
        self.last_meta: Dict[str, Any] = dict(last_meta or {})


def _flatten_text_blocks(raw_value: Any) -> str:
    """Normalize string or block-list message content into plain text."""
    if raw_value is None:
        return ""
    if isinstance(raw_value, str):
        return raw_value
    if isinstance(raw_value, list):
        parts: List[str] = []
        for item in raw_value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                txt = item.get("text") or item.get("content") or ""
                if txt:
                    parts.append(str(txt))
            else:
                parts.append(str(item))
        return "\n".join(parts)
    return str(raw_value)


def _build_call_meta(
    *,
    finish_reason: Optional[str] = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    latency_ms: float = 0.0,
    content: str = "",
    reasoning_content: str = "",
    raw_response_type: str = "",
    error_type: Optional[str] = None,
    error_message: Optional[str] = None,
) -> Dict[str, Any]:
    """Build uniform diagnostic metadata for any LLM call (success or failure)."""
    c_len = len(content or "")
    r_len = len(reasoning_content or "")
    ptok = int(prompt_tokens or 0)
    ctok = int(completion_tokens or 0)
    ttok = int(total_tokens or (ptok + ctok))
    return {
        "finish_reason": finish_reason,
        "prompt_tokens": ptok,
        "completion_tokens": ctok,
        "total_tokens": ttok,
        "latency_ms": round(float(latency_ms or 0.0), 2),
        "content_len": c_len,
        "reasoning_content_len": r_len,
        "has_content": bool(str(content or "").strip()),
        "has_reasoning_content": bool(str(reasoning_content or "").strip()),
        "raw_response_type": raw_response_type,
        "error_type": error_type,
        "error_message": error_message,
    }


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
        self.last_call_meta: Dict[str, Any] = {}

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
            t0 = time.perf_counter()
            req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                choices = body.get("choices") or []
                if not choices:
                    raise RuntimeError("Empty choices in chat completion response")
                choice0 = choices[0] or {}
                msg = choice0.get("message") or {}
                content = _flatten_text_blocks(msg.get("content"))
                reasoning_content = _flatten_text_blocks(
                    msg.get("reasoning_content") or msg.get("reasoning")
                )
                usage = body.get("usage") or {}
                self.last_call_meta = _build_call_meta(
                    finish_reason=choice0.get("finish_reason"),
                    prompt_tokens=int(usage.get("prompt_tokens") or 0),
                    completion_tokens=int(usage.get("completion_tokens") or 0),
                    total_tokens=int(usage.get("total_tokens") or 0),
                    latency_ms=latency_ms,
                    content=content,
                    reasoning_content=reasoning_content,
                    raw_response_type=type(body).__name__,
                )
                return content
            except (urllib.error.URLError, TimeoutError, RuntimeError, Exception) as exc:
                last_err = exc
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                self.last_call_meta = _build_call_meta(
                    latency_ms=latency_ms,
                    raw_response_type="error",
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                )
                if attempt + 1 < self.max_retries:
                    time.sleep(min(2.0**attempt, 4.0))
        raise RuntimeError(f"OpenAICompatibleLLMClient failed: {last_err}")


class LangChainLLMAdapter:
    """Adapts a LangChain chat/LLM object to the lightweight LLMClient protocol."""

    def __init__(self, llm: Any) -> None:
        self.llm = llm
        self.last_call_meta: Dict[str, Any] = {}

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
            return _flatten_text_blocks(getattr(response, "content"))
        return _flatten_text_blocks(response)

    @staticmethod
    def _extract_reasoning_content(
        response: Any, gen_info: Optional[Dict[str, Any]] = None
    ) -> str:
        if response is None:
            return ""
        for container in (
            getattr(response, "additional_kwargs", None),
            getattr(response, "response_metadata", None),
            gen_info,
        ):
            if isinstance(container, dict):
                rc = container.get("reasoning_content") or container.get("reasoning")
                if rc:
                    return _flatten_text_blocks(rc)
        for attr in ("reasoning_content", "reasoning"):
            rc = getattr(response, attr, None)
            if rc:
                return _flatten_text_blocks(rc)
        return ""

    @staticmethod
    def _extract_meta(
        response: Any,
        latency_ms: float,
        *,
        gen_info: Optional[Dict[str, Any]] = None,
        llm_output: Optional[Dict[str, Any]] = None,
        content: str = "",
        reasoning_content: str = "",
        error: Optional[Exception] = None,
    ) -> Dict[str, Any]:
        finish_reason: Optional[str] = None
        ptok = 0
        ctok = 0
        ttok = 0

        if isinstance(gen_info, dict) and gen_info.get("finish_reason") is not None:
            finish_reason = gen_info.get("finish_reason")

        usage_meta = getattr(response, "usage_metadata", None)
        if isinstance(usage_meta, dict):
            ptok = int(usage_meta.get("input_tokens") or usage_meta.get("prompt_tokens") or 0)
            ctok = int(usage_meta.get("output_tokens") or usage_meta.get("completion_tokens") or 0)
            ttok = int(usage_meta.get("total_tokens") or (ptok + ctok))

        resp_meta = getattr(response, "response_metadata", None)
        if isinstance(resp_meta, dict):
            if finish_reason is None:
                finish_reason = resp_meta.get("finish_reason")
            token_usage = resp_meta.get("token_usage") or resp_meta.get("usage")
            if isinstance(token_usage, dict) and ttok == 0:
                ptok = int(token_usage.get("prompt_tokens") or token_usage.get("input_tokens") or 0)
                ctok = int(token_usage.get("completion_tokens") or token_usage.get("output_tokens") or 0)
                ttok = int(token_usage.get("total_tokens") or (ptok + ctok))

        if isinstance(llm_output, dict):
            if finish_reason is None and llm_output.get("finish_reason") is not None:
                finish_reason = llm_output.get("finish_reason")
            token_usage = llm_output.get("token_usage") or llm_output.get("usage")
            if isinstance(token_usage, dict) and ttok == 0:
                ptok = int(token_usage.get("prompt_tokens") or token_usage.get("input_tokens") or 0)
                ctok = int(token_usage.get("completion_tokens") or token_usage.get("output_tokens") or 0)
                ttok = int(token_usage.get("total_tokens") or (ptok + ctok))

        add_kwargs = getattr(response, "additional_kwargs", None)
        if isinstance(add_kwargs, dict):
            if finish_reason is None:
                finish_reason = add_kwargs.get("finish_reason")
            if ttok == 0:
                token_usage = add_kwargs.get("token_usage") or add_kwargs.get("usage")
                if isinstance(token_usage, dict):
                    ptok = int(token_usage.get("prompt_tokens") or token_usage.get("input_tokens") or 0)
                    ctok = int(token_usage.get("completion_tokens") or token_usage.get("output_tokens") or 0)
                    ttok = int(token_usage.get("total_tokens") or (ptok + ctok))

        return _build_call_meta(
            finish_reason=finish_reason,
            prompt_tokens=ptok,
            completion_tokens=ctok,
            total_tokens=ttok,
            latency_ms=latency_ms,
            content=content,
            reasoning_content=reasoning_content,
            raw_response_type=type(response).__name__ if response is not None else "NoneType",
            error_type=type(error).__name__ if error is not None else None,
            error_message=str(error) if error is not None else None,
        )

    def chat(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 2048,
    ) -> str:
        t0 = time.perf_counter()
        try:
            # Prefer .generate([lc_msgs]) on ChatOpenAI/BaseChatModel (langchain 0.1.x)
            # because LLMResult exposes generation_info['finish_reason'] & llm_output['token_usage'].
            if hasattr(self.llm, "generate"):
                try:
                    lc_msgs = self._to_langchain_messages(messages)
                    llm_res = self.llm.generate([lc_msgs])
                    gens = getattr(llm_res, "generations", None) or []
                    if gens and gens[0]:
                        gen0 = gens[0][0]
                        msg_obj = getattr(gen0, "message", None)
                        gen_info = getattr(gen0, "generation_info", None)
                        llm_output = getattr(llm_res, "llm_output", None)
                        content = (
                            self._extract_content(msg_obj)
                            if msg_obj is not None
                            else self._extract_content(getattr(gen0, "text", ""))
                        )
                        reasoning_content = self._extract_reasoning_content(msg_obj, gen_info)
                        self.last_call_meta = self._extract_meta(
                            msg_obj if msg_obj is not None else gen0,
                            round((time.perf_counter() - t0) * 1000.0, 2),
                            gen_info=gen_info,
                            llm_output=llm_output,
                            content=content,
                            reasoning_content=reasoning_content,
                        )
                        return content
                except (TypeError, NotImplementedError, AttributeError):
                    pass

            if hasattr(self.llm, "invoke"):
                try:
                    lc_msgs = self._to_langchain_messages(messages)
                    resp = self.llm.invoke(lc_msgs)
                except Exception:
                    prompt = self._messages_to_prompt(messages)
                    resp = self.llm.invoke(prompt)
            elif hasattr(self.llm, "predict_messages"):
                lc_msgs = self._to_langchain_messages(messages)
                resp = self.llm.predict_messages(lc_msgs)
            else:
                prompt = self._messages_to_prompt(messages)
                if hasattr(self.llm, "predict"):
                    resp = self.llm.predict(prompt)
                elif callable(self.llm):
                    resp = self.llm(prompt)
                else:
                    raise TypeError(
                        f"Unsupported LLM object for LangChainLLMAdapter: {type(self.llm)!r}"
                    )

            content = self._extract_content(resp)
            reasoning_content = self._extract_reasoning_content(resp)
            self.last_call_meta = self._extract_meta(
                resp,
                round((time.perf_counter() - t0) * 1000.0, 2),
                content=content,
                reasoning_content=reasoning_content,
            )
            return content
        except Exception as exc:
            self.last_call_meta = self._extract_meta(
                None,
                round((time.perf_counter() - t0) * 1000.0, 2),
                error=exc,
            )
            raise


class MockLLMClient:
    """Deterministic offline LLM client for pytest and dry-run verification."""

    def __init__(
        self,
        responses: Optional[Sequence[Union[str, Dict[str, Any], Tuple[Any, Dict[str, Any]]]]] = None,
        *,
        handler: Optional[Callable[[List[Dict[str, str]], int], Any]] = None,
    ) -> None:
        self._queue: List[Any] = list(responses or [])
        self._handler = handler
        self.calls: List[Dict[str, Any]] = []
        self.last_call_meta: Dict[str, Any] = {}

    def chat(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 2048,
    ) -> str:
        t0 = time.perf_counter()
        call_idx = len(self.calls)
        self.calls.append(
            {
                "call_idx": call_idx,
                "messages": list(messages),
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        )
        try:
            if self._handler is not None:
                reply = self._handler(messages, call_idx)
            elif self._queue:
                reply = self._queue.pop(0)
            else:
                raise RuntimeError("MockLLMClient response queue exhausted")

            explicit_meta: Dict[str, Any] = {}
            if isinstance(reply, tuple) and len(reply) == 2 and isinstance(reply[1], dict):
                reply, explicit_meta = reply[0], dict(reply[1])
            elif isinstance(reply, dict) and "__mock_meta__" in reply:
                reply_copy = dict(reply)
                explicit_meta = dict(reply_copy.pop("__mock_meta__") or {})
                reply = reply_copy

            out_str = (
                json.dumps(reply, ensure_ascii=False)
                if isinstance(reply, dict)
                else str(reply)
            )
            reasoning_str = str(explicit_meta.get("reasoning_content") or "")
            prompt_chars = sum(len(str(m.get("content") or "")) for m in messages)
            est_prompt = max(1, (prompt_chars + 3) // 4) if prompt_chars else 0
            est_comp = max(1, (len(out_str) + 3) // 4) if out_str else 0
            ptok = int(explicit_meta.get("prompt_tokens", est_prompt))
            ctok = int(explicit_meta.get("completion_tokens", est_comp))
            ttok = int(explicit_meta.get("total_tokens", ptok + ctok))
            self.last_call_meta = _build_call_meta(
                finish_reason=explicit_meta.get("finish_reason", "stop"),
                prompt_tokens=ptok,
                completion_tokens=ctok,
                total_tokens=ttok,
                latency_ms=float(
                    explicit_meta.get(
                        "latency_ms", round((time.perf_counter() - t0) * 1000.0, 2)
                    )
                ),
                content=out_str,
                reasoning_content=reasoning_str,
                raw_response_type="MockResponse",
            )
            return out_str
        except Exception as exc:
            self.last_call_meta = _build_call_meta(
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                raw_response_type="MockError",
                error_type=type(exc).__name__,
                error_message=str(exc),
            )
            raise


class LLMUsageTracker:
    """Aggregates per-role LLM calls, token usage, latency, truncations, and errors."""

    def __init__(self) -> None:
        self.by_role: Dict[str, Dict[str, Any]] = {}

    def record(self, role: str, meta: Optional[Dict[str, Any]]) -> None:
        m = meta or {}
        role_key = str(role or "general").strip().lower()
        bucket = self.by_role.setdefault(
            role_key,
            {
                "calls": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "latency_ms": 0.0,
                "length_truncations": 0,
                "empty_responses": 0,
                "errors": 0,
                "last_finish_reason": None,
                "last_error": None,
            },
        )
        bucket["calls"] += 1
        ptok = int(m.get("prompt_tokens") or 0)
        ctok = int(m.get("completion_tokens") or 0)
        ttok = int(m.get("total_tokens") or (ptok + ctok))
        bucket["prompt_tokens"] += ptok
        bucket["completion_tokens"] += ctok
        bucket["total_tokens"] += ttok
        bucket["latency_ms"] = round(
            bucket["latency_ms"] + float(m.get("latency_ms") or 0.0), 2
        )
        fin = m.get("finish_reason")
        bucket["last_finish_reason"] = fin
        if fin == "length":
            bucket["length_truncations"] += 1
        if m.get("error_type"):
            bucket["errors"] += 1
            bucket["last_error"] = f"{m.get('error_type')}: {m.get('error_message')}"
        elif "content_len" in m and int(m.get("content_len") or 0) == 0:
            bucket["empty_responses"] += 1

    def summary(self) -> Dict[str, Any]:
        total_calls = sum(b["calls"] for b in self.by_role.values())
        prompt_tokens = sum(b["prompt_tokens"] for b in self.by_role.values())
        completion_tokens = sum(b["completion_tokens"] for b in self.by_role.values())
        total_tokens = sum(b["total_tokens"] for b in self.by_role.values())
        total_latency = round(sum(b["latency_ms"] for b in self.by_role.values()), 2)
        truncations = sum(b["length_truncations"] for b in self.by_role.values())
        empties = sum(b["empty_responses"] for b in self.by_role.values())
        errors = sum(b["errors"] for b in self.by_role.values())
        return {
            "total_calls": total_calls,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "total_latency_ms": total_latency,
            "length_truncations": truncations,
            "empty_responses": empties,
            "errors": errors,
            "by_role": {k: dict(v) for k, v in self.by_role.items()},
        }


class TrackedLLMClient:
    """Thin proxy recording per-role call metadata into an LLMUsageTracker."""

    def __init__(self, client: LLMClient, role: str, tracker: LLMUsageTracker) -> None:
        self._client = client
        self._role = role
        self._tracker = tracker
        self.last_call_meta: Dict[str, Any] = {}

    def chat(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 2048,
    ) -> str:
        t0 = time.perf_counter()
        try:
            raw = self._client.chat(messages, temperature=temperature, max_tokens=max_tokens)
        except Exception as exc:
            meta = dict(getattr(self._client, "last_call_meta", None) or {})
            if not meta.get("error_type"):
                meta = _build_call_meta(
                    finish_reason=meta.get("finish_reason"),
                    prompt_tokens=int(meta.get("prompt_tokens") or 0),
                    completion_tokens=int(meta.get("completion_tokens") or 0),
                    total_tokens=int(meta.get("total_tokens") or 0),
                    latency_ms=float(
                        meta.get("latency_ms", round((time.perf_counter() - t0) * 1000.0, 2))
                    ),
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                )
            self.last_call_meta = meta
            self._tracker.record(self._role, meta)
            raise

        meta = dict(getattr(self._client, "last_call_meta", None) or {})
        if "latency_ms" not in meta:
            meta["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
        if "content_len" not in meta:
            meta["content_len"] = len(raw or "")
            meta["has_content"] = bool((raw or "").strip())
        self.last_call_meta = meta
        self._tracker.record(self._role, meta)
        return raw


def chat_json(
    client: LLMClient,
    messages: List[Dict[str, str]],
    *,
    max_retries: int = 1,
    temperature: float = 0.0,
    max_tokens: int = 2048,
    out_attempts: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[Dict[str, Any], str]:
    """Call LLMClient and parse a JSON object with bounded format-repair retries."""
    convo = list(messages)
    last_err: Optional[AgentOutputParseError] = None
    attempt_records: List[Dict[str, Any]] = []

    def _record_attempt(entry: Dict[str, Any]) -> None:
        attempt_records.append(entry)
        if out_attempts is not None:
            out_attempts.append(entry)

    total_tries = max(0, int(max_retries)) + 1
    for attempt in range(total_tries):
        try:
            raw = client.chat(convo, temperature=temperature, max_tokens=max_tokens)
            meta = dict(getattr(client, "last_call_meta", None) or {})
        except Exception as exc:
            meta = dict(getattr(client, "last_call_meta", None) or {})
            finish_reason = meta.get("finish_reason")
            err = AgentOutputParseError(
                f"LLM call failed: {type(exc).__name__}: {exc}",
                raw_text="",
                finish_reason=finish_reason,
                last_meta=meta,
            )
            _record_attempt(
                {
                    "attempt": attempt + 1,
                    "status": "llm_error",
                    "error_reason": err.reason,
                    "finish_reason": finish_reason,
                    "content_len": int(meta.get("content_len") or 0),
                    "reasoning_content_len": int(meta.get("reasoning_content_len") or 0),
                    "raw_preview": "",
                }
            )
            last_err = err
            logger.warning(
                "chat_json attempt %d/%d LLM error: %s",
                attempt + 1,
                total_tries,
                err.reason,
            )
            if attempt >= max_retries:
                break
            convo = convo + [
                {
                    "role": "user",
                    "content": (
                        "The previous request encountered a transient error. "
                        "Reply ONLY with a complete, valid JSON object matching the schema."
                    ),
                }
            ]
            continue

        finish_reason = meta.get("finish_reason")
        c_len = int(meta.get("content_len") if "content_len" in meta else len(raw or ""))
        r_len = int(meta.get("reasoning_content_len") or 0)
        try:
            parsed = extract_json_object(raw)
            _record_attempt(
                {
                    "attempt": attempt + 1,
                    "status": "success",
                    "error_reason": None,
                    "finish_reason": finish_reason,
                    "content_len": c_len,
                    "reasoning_content_len": r_len,
                    "raw_preview": (raw or "")[:200],
                }
            )
            return parsed, raw
        except AgentOutputParseError as exc:
            exc.finish_reason = finish_reason
            exc.last_meta = meta
            last_err = exc
            _record_attempt(
                {
                    "attempt": attempt + 1,
                    "status": "parse_error",
                    "error_reason": exc.reason,
                    "finish_reason": finish_reason,
                    "content_len": c_len,
                    "reasoning_content_len": r_len,
                    "raw_preview": (raw or "")[:200],
                }
            )
            logger.warning(
                "chat_json attempt %d/%d parse failed: %s (finish_reason=%s, content_len=%d, reasoning_len=%d)",
                attempt + 1,
                total_tries,
                exc.reason,
                finish_reason,
                c_len,
                r_len,
            )
            if attempt >= max_retries:
                break

            is_empty = not (raw or "").strip()
            is_truncated = (
                finish_reason == "length"
                or "unclosed json" in exc.reason.lower()
            )
            if is_empty:
                reason_hint = (
                    f"finish_reason={finish_reason or 'unknown'}, "
                    f"reasoning_content_len={r_len}"
                )
                repair_msg = (
                    f"Your previous response had empty content ({reason_hint}). "
                    "Keep internal reasoning minimal and immediately output ONLY a compact, valid JSON object matching the schema."
                )
                # Do NOT append empty assistant content (avoids empty echoes & API 400 errors)
                convo = convo + [{"role": "user", "content": repair_msg}]
            elif is_truncated:
                repair_msg = (
                    f"Your previous JSON output was truncated before closing ({exc.reason}; "
                    f"finish_reason={finish_reason or 'unknown'}). "
                    "Reply ONLY with a complete, compact valid JSON object matching the schema. "
                    "Significantly shorten 'summary' and 'notes' (<= 80 words) so the JSON closes completely."
                )
                convo = convo + [
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content": repair_msg},
                ]
            else:
                repair_msg = (
                    f"Your previous response was not a valid JSON object ({exc.reason}). "
                    "Reply ONLY with a valid JSON object matching the schema."
                )
                convo = convo + [
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content": repair_msg},
                ]

    assert last_err is not None
    last_err.attempt_records = list(attempt_records)
    raise last_err
