"""The planner's model seam over an OpenAI-compatible chat-completions endpoint (OpenRouter and others).

The planner speaks Anthropic-format blocks (``system`` text blocks, tools with ``input_schema``,
``image``/``tool_use``/``tool_result`` content). This module translates them to the chat-completions
format on the way out and back on the way in, so :class:`~openskydive.planner.planner.Planner` and
:class:`~openskydive.planner.plan.PlanPlanner` run unchanged on top of it. ``Reply.content`` stays
in Anthropic block form, so the planners' retry (assistant content plus ``tool_result``) works as is.

The key is read from the named environment variable at call time only and goes into one request
header; it is never printed, logged or stored. Plain ``urllib``: no extra dependency.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

from .model import Reply

# Statuses worth one more try after a short pause (rate limit, overload, gateway trouble).
_RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}
_FINISH = {"tool_calls": "tool_use", "stop": "end_turn", "length": "max_tokens", "content_filter": "refusal"}
_BAD_JSON = "_invalid_json"


class ModelError(RuntimeError):
    """The endpoint answered with an error (the message never contains the key)."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _text_part(block: dict, cache: bool) -> dict:
    part = {"type": "text", "text": block.get("text", "")}
    if cache and block.get("cache_control"):
        part["cache_control"] = block["cache_control"]
    return part


def _image_part(block: dict) -> dict:
    src = block.get("source", {})
    if src.get("type") == "base64":
        url = f"data:{src.get('media_type', 'image/png')};base64,{src.get('data', '')}"
    else:
        url = src.get("url", "")
    return {"type": "image_url", "image_url": {"url": url}}


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")


def to_openai_tools(tools: list[dict], strict: bool = True) -> list[dict]:
    out = []
    for t in tools:
        fn = {"name": t["name"], "description": t.get("description", ""), "parameters": t["input_schema"]}
        if strict and t.get("strict"):
            fn["strict"] = True
        out.append({"type": "function", "function": fn})
    return out


def to_openai_messages(system: list[dict] | str, messages: list[dict], cache: bool = False) -> list[dict]:
    """Anthropic-format system and messages to chat-completions messages."""
    out: list[dict] = []
    if isinstance(system, str):
        out.append({"role": "system", "content": system})
    elif system:
        out.append({"role": "system", "content": [_text_part(b, cache) for b in system if b.get("type") == "text"]})
    for m in messages:
        role, content = m["role"], m["content"]
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue
        if role == "assistant":
            text = "\n".join(b.get("text", "") for b in content if b.get("type") == "text")
            calls = []
            for b in content:
                if b.get("type") != "tool_use":
                    continue
                inp = b.get("input")
                args = inp[_BAD_JSON] if isinstance(inp, dict) and set(inp) == {_BAD_JSON} else json.dumps(inp)
                calls.append({"id": b["id"], "type": "function", "function": {"name": b["name"], "arguments": args}})
            msg: dict[str, Any] = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
            continue
        # user: tool results become "tool" messages, which must directly follow the assistant turn.
        parts = []
        for b in content:
            kind = b.get("type")
            if kind == "tool_result":
                text = _result_text(b.get("content"))
                if b.get("is_error") and not text.startswith("Error"):
                    text = "Error: " + text
                out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": text})
            elif kind == "text":
                parts.append(_text_part(b, cache))
            elif kind == "image":
                parts.append(_image_part(b))
        if parts:
            out.append({"role": "user", "content": parts})
    return out


def from_openai_message(msg: dict) -> tuple[list[dict], list[tuple[str, str, dict]], str]:
    """A chat-completions assistant message to (Anthropic-format content, tool calls, text)."""
    content: list[dict] = []
    text = msg.get("content") or ""
    if isinstance(text, list):  # some endpoints return parts
        text = "\n".join(p.get("text", "") for p in text if isinstance(p, dict))
    if text:
        content.append({"type": "text", "text": text})
    calls = []
    for i, c in enumerate(msg.get("tool_calls") or []):
        fn = c.get("function") or {}
        raw = fn.get("arguments")
        if isinstance(raw, dict):
            inp = raw
        else:
            try:
                inp = json.loads(raw or "{}")
                if not isinstance(inp, dict):
                    raise ValueError
            except ValueError:
                inp = {_BAD_JSON: raw or ""}
        cid = c.get("id") or f"call_{i}"
        content.append({"type": "tool_use", "id": cid, "name": fn.get("name", ""), "input": inp})
        calls.append((cid, fn.get("name", ""), inp))
    return content, calls, text


def _usage(u: dict | None) -> dict[str, int]:
    u = u or {}
    details = u.get("prompt_tokens_details") or {}
    cached = int(details.get("cached_tokens") or 0)
    written = int(details.get("cache_write_tokens") or 0)
    prompt = int(u.get("prompt_tokens") or 0)
    return {"input_tokens": max(prompt - cached - written, 0), "output_tokens": int(u.get("completion_tokens") or 0),
            "cache_read_input_tokens": cached, "cache_creation_input_tokens": written}


class OpenAICompatModel:
    """Any OpenAI-compatible ``/chat/completions`` endpoint with tool calling and image input.

    ``api_key_env`` names the variable holding the key (``None`` for local servers that need none).
    ``strict=False`` drops the tools' ``strict`` flag: through OpenRouter (Claude Sonnet 5.5, served
    by Claude Platform on AWS) a strict ``plan`` tool made every recorded Calculator first plan stop
    after one step plus a filler step (element 'fake', reason 'placeholder'); without it the plan
    was whole in one call. The planners validate every reply themselves either way.
    ``cache`` keeps the system prompt's ``cache_control`` marks (OpenRouter passes them to Anthropic
    models; plain OpenAI endpoints may reject the field). ``tool_choice`` stays ``auto``, as on the
    Anthropic path: current Claude models reject a forced choice, and the planners steer to their
    one tool by prompt and retry.
    """

    def __init__(self, model: str, api_base: str, api_key_env: str | None, *, effort: str | None = "low",
                 max_tokens: int = 2048, timeout: float = 60.0, cache: bool = False, retries: int = 2,
                 backoff: float = 1.0, strict: bool = True):
        self.model = model
        self.api_base = api_base.rstrip("/")
        self.api_key_env = api_key_env
        self.effort = effort
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.cache = cache
        self.retries = retries
        self.backoff = backoff
        self.strict = strict

    def request_body(self, system: list[dict], tools: list[dict], messages: list[dict]) -> dict:
        body: dict[str, Any] = {
            "model": self.model, "max_tokens": self.max_tokens,
            "messages": to_openai_messages(system, messages, self.cache),
            "tools": to_openai_tools(tools, self.strict), "tool_choice": "auto", "parallel_tool_calls": False,
        }
        if self.effort:
            body["reasoning_effort"] = self.effort
        return body

    def _post(self, body: dict) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key_env:
            key = os.environ.get(self.api_key_env, "").strip()
            if not key:
                raise ModelError(f"{self.api_key_env} is not set in this shell.")
            headers["Authorization"] = "Bearer " + key
        data = json.dumps(body).encode()
        attempt = 0
        while True:
            req = urllib.request.Request(self.api_base + "/chat/completions", data=data, headers=headers,
                                         method="POST")
            status, wait = None, self.backoff * (2 ** attempt)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = json.loads(resp.read().decode() or "{}")
                err = payload.get("error") if isinstance(payload, dict) else None
                if not err:
                    return payload
                status = int(err.get("code") or 0) if str(err.get("code") or "").isdigit() else None
                message = f"model endpoint error: {err.get('message', err)}"
            except urllib.error.HTTPError as e:
                status = e.code
                detail = e.read().decode(errors="replace")[:500]
                try:
                    detail = json.loads(detail).get("error", {}).get("message", detail)
                except (ValueError, AttributeError):
                    pass
                message = f"model endpoint HTTP {e.code}: {detail}"
                ra = e.headers.get("retry-after") if e.headers else None
                if ra and ra.replace(".", "", 1).isdigit():
                    wait = min(float(ra), 20.0)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                message = f"model endpoint unreachable: {getattr(e, 'reason', e)}"
                status = 0
            if attempt >= self.retries or status not in _RETRY_STATUS | {0}:
                raise ModelError(message, status)
            attempt += 1
            time.sleep(wait)

    def __call__(self, system: list[dict], tools: list[dict], messages: list[dict]) -> Reply:
        body = self.request_body(system, tools, messages)
        t0 = time.perf_counter()
        payload = self._post(body)
        latency = (time.perf_counter() - t0) * 1000
        choices = payload.get("choices") or []
        if not choices:
            raise ModelError("model endpoint returned no choices")
        choice = choices[0]
        content, calls, text = from_openai_message(choice.get("message") or {})
        finish = choice.get("finish_reason") or choice.get("native_finish_reason") or ""
        stop = "refusal" if choice.get("native_finish_reason") == "refusal" else _FINISH.get(finish, finish)
        return Reply(content=content, tool_calls=calls, text=text, stop_reason=stop, latency_ms=latency,
                     usage=_usage(payload.get("usage")))
