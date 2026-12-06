from __future__ import annotations

import json
import os
import threading
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .router import Route


class ProviderError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


_key_counters: dict[tuple[str, tuple[str, ...]], int] = {}
_key_lock = threading.Lock()


def _api_key(route: Route) -> str:
    """Select a configured key; multiple environment variables rotate round-robin."""
    env_names = route.provider.get("api_key_envs") or route.provider.get("api_key_env")
    if isinstance(env_names, str):
        env_names = [env_names]
    available = [(name, os.getenv(name, "")) for name in (env_names or []) if os.getenv(name)]
    if available:
        key = (route.provider_name, tuple(name for name, _ in available))
        with _key_lock:
            index = _key_counters.get(key, 0) % len(available)
            _key_counters[key] = index + 1
        return available[index][1]
    key = route.provider.get("api_key", "")
    if key:
        return key
    if route.provider.get("api_key_optional"):
        return "afcc-local"
    if route.provider_name == "puter":
        raise ProviderError(
            "Puter auth token is missing. Set PUTER_AUTH_TOKEN in your .env file "
            "or run 'afcc setup puter'. Create a token at https://puter.com/dashboard.",
            401,
        )
    label = ", ".join(env_names or []) or "provider api_key"
    raise ProviderError(
        f"Missing credential: set one of [{label}] for {route.provider_name}",
        401,
    )


def _upstream_error(route: Route, status_code: int, detail: str) -> ProviderError:
    """Normalize provider errors while preserving useful upstream diagnostics."""
    excerpt = detail.strip().replace("\n", " ")[:600]
    if route.provider_name == "puter":
        lowered = detail.lower()
        if status_code in (401, 403):
            message = (
                "Puter rejected PUTER_AUTH_TOKEN (invalid, expired, or not authorized). "
                "Create a new token at https://puter.com/dashboard and update PUTER_AUTH_TOKEN."
            )
        elif status_code == 402 or any(
            marker in lowered for marker in ("quota", "credit", "insufficient balance", "usage limit")
        ):
            message = (
                "Puter account quota or usage allowance is exhausted. Check your Puter account "
                "and billing/usage settings at https://puter.com/dashboard. The User-Pays model "
                "may charge usage to your Puter account."
            )
        elif status_code == 429:
            message = (
                "Puter rate limit or account quota reached. Wait and retry, or check usage "
                "limits at https://puter.com/dashboard."
            )
        else:
            message = f"Puter API returned HTTP {status_code}: {excerpt or 'no error details'}"
        return ProviderError(message, status_code)
    return ProviderError(
        f"{route.provider_name}: {status_code} {excerpt}",
        status_code,
    )


def _content_to_openai(content: Any) -> Any:
    if not isinstance(content, list):
        return content
    parts: list[dict[str, Any]] = []
    text_parts: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind == "text":
            text_parts.append(block.get("text", ""))
        elif kind == "image":
            source = block.get("source", {})
            if source.get("type") == "base64":
                parts.append({"type": "image_url", "image_url": {
                    "url": f"data:{source.get('media_type', 'image/png')};base64,{source.get('data', '')}"
                }})
            elif source.get("type") == "url":
                parts.append({"type": "image_url", "image_url": {"url": source.get("url")}})
    if parts:
        if text_parts:
            parts.insert(0, {"type": "text", "text": "\n".join(text_parts)})
        return parts
    return "\n".join(text_parts)


def _openai_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    for tool in tools:
        if tool.get("type") == "custom":
            continue
        result.append({"type": "function", "function": {
            "name": tool.get("name", "tool"),
            "description": tool.get("description", ""),
            "parameters": tool.get("input_schema", {"type": "object", "properties": {}}),
        }})
    return result


def _openai_payload(body: dict[str, Any], model: str, stream: bool) -> dict[str, Any]:
    messages: list[dict[str, Any]] = []
    system = body.get("system")
    if isinstance(system, str) and system:
        messages.append({"role": "system", "content": system})
    elif isinstance(system, list):
        text = " ".join(
            block.get("text", "") for block in system
            if isinstance(block, dict) and block.get("type") == "text"
        )
        if text:
            messages.append({"role": "system", "content": text})

    for item in body.get("messages", []):
        role = item.get("role", "user")
        content = item.get("content", "")
        if isinstance(content, list):
            tool_results = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"]
            tool_uses = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_use"]
            if role == "user" and tool_results:
                for result in tool_results:
                    messages.append({
                        "role": "tool",
                        "tool_call_id": result.get("tool_use_id", ""),
                        "content": _content_to_openai(result.get("content", "")),
                    })
                other = [b for b in content if b not in tool_results]
                if other:
                    messages.append({"role": role, "content": _content_to_openai(other)})
                continue
            if role == "assistant" and tool_uses:
                text_content = _content_to_openai([b for b in content if b.get("type") != "tool_use"])
                message: dict[str, Any] = {"role": "assistant", "content": text_content or None}
                message["tool_calls"] = [{
                    "id": b.get("id", ""),
                    "type": "function",
                    "function": {"name": b.get("name", ""), "arguments": json.dumps(b.get("input", {}))},
                } for b in tool_uses]
                messages.append(message)
                continue
        messages.append({"role": role, "content": _content_to_openai(content)})

    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": stream,
        "max_tokens": body.get("max_tokens", 4096),
    }
    for src, dst in (
        ("temperature", "temperature"), ("top_p", "top_p"),
        ("stop_sequences", "stop"), ("presence_penalty", "presence_penalty"),
        ("frequency_penalty", "frequency_penalty"), ("seed", "seed"),
        ("reasoning_effort", "reasoning_effort"),
    ):
        if src in body:
            payload[dst] = body[src]
    if body.get("tools"):
        payload["tools"] = _openai_tools(body["tools"])
    if body.get("tool_choice") is not None:
        choice = body["tool_choice"]
        if isinstance(choice, dict) and choice.get("type") == "tool":
            payload["tool_choice"] = {"type": "function", "function": {"name": choice.get("name")}}
        elif isinstance(choice, dict) and choice.get("type") == "any":
            payload["tool_choice"] = "required"
        elif isinstance(choice, dict) and choice.get("type") == "auto":
            payload["tool_choice"] = "auto"
        elif isinstance(choice, dict) and choice.get("type") == "none":
            payload["tool_choice"] = "none"
        else:
            payload["tool_choice"] = choice
    return payload


def _anthropic_payload(body: dict[str, Any], model: str) -> dict[str, Any]:
    payload = dict(body)
    payload.pop("_afcc_forward_headers", None)
    payload["model"] = model
    payload.pop("stream", None)
    return payload


def _anthropic_headers(route: Route, forwarded: dict[str, str] | None = None) -> dict[str, str]:
    headers = {
        "x-api-key": _api_key(route),
        "anthropic-version": route.provider.get("anthropic_version", "2023-06-01"),
        "content-type": "application/json",
    }
    for name, value in (forwarded or {}).items():
        lowered = name.lower()
        if lowered in {"anthropic-version", "anthropic-beta"}:
            headers[lowered] = value
    return headers


async def request_anthropic(route: Route, body: dict[str, Any], timeout: float) -> dict[str, Any]:
    base = route.provider.get("base_url", "https://api.anthropic.com").rstrip("/")
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            f"{base}/v1/messages", headers=_anthropic_headers(route, body.get("_afcc_forward_headers")),
            json=_anthropic_payload(body, route.model),
        )
    if response.is_error:
        raise _upstream_error(route, response.status_code, response.text)
    return response.json()


async def stream_anthropic(route: Route, body: dict[str, Any], timeout: float) -> AsyncIterator[str]:
    base = route.provider.get("base_url", "https://api.anthropic.com").rstrip("/")
    payload = _anthropic_payload(body, route.model)
    payload["stream"] = True
    async with httpx.AsyncClient(timeout=timeout) as client, client.stream(
        "POST", f"{base}/v1/messages", headers=_anthropic_headers(route, body.get("_afcc_forward_headers")), json=payload
    ) as response:
            if response.is_error:
                detail = (await response.aread()).decode("utf-8", "replace")
                raise _upstream_error(route, response.status_code, detail)
            async for line in response.aiter_lines():
                if line.startswith(("event:", "data:")):
                    yield line + "\n"
                elif not line:
                    yield "\n"


async def request_openai(route: Route, body: dict[str, Any], timeout: float) -> dict[str, Any]:
    key = _api_key(route)
    base = route.provider.get("base_url", "").rstrip("/")
    headers = {"Authorization": f"Bearer {key}", "content-type": "application/json"}
    payload = _openai_payload(body, route.model, False)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(f"{base}/chat/completions", headers=headers, json=payload)
    if response.is_error:
        raise _upstream_error(route, response.status_code, response.text)
    data = response.json()
    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message", {})
    content = message.get("content") or ""
    if isinstance(content, str):
        blocks = [{"type": "text", "text": content}] if content else []
    elif isinstance(content, list):
        blocks = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                blocks.append({"type": "text", "text": part.get("text", "")})
            elif isinstance(part, dict) and part.get("type") == "image":
                url = (part.get("image_url") or {}).get("url", "")
                if url.startswith("data:") and "," in url:
                    import base64
                    header, encoded = url.split(",", 1)
                    blocks.append({"type": "image", "source": {
                        "type": "base64", "media_type": header[5:].split(";", 1)[0],
                        "data": encoded,
                    }})
    else:
        blocks = []
    for call in message.get("tool_calls", []):
        fn = call.get("function", {})
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        blocks.append({"type": "tool_use", "id": call.get("id", "toolu_afcc"),
                       "name": fn.get("name", "tool"), "input": args})
    usage = data.get("usage", {})
    finish = choice.get("finish_reason")
    stop_reason = _anthropic_stop_reason(finish, bool(message.get("tool_calls")))
    details = usage.get("prompt_tokens_details") or {}
    return {
        "id": data.get("id", "msg_afcc"), "type": "message", "role": "assistant",
        "model": route.model, "content": blocks, "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {
            "input_tokens": usage.get("prompt_tokens", 0),
            "output_tokens": usage.get("completion_tokens", 0),
            "cache_read_input_tokens": details.get("cached_tokens", 0),
        },
    }


def _anthropic_stop_reason(reason: str | None, has_tools: bool = False) -> str:
    if has_tools or reason in ("tool_calls", "function_call"):
        return "tool_use"
    if reason == "length":
        return "max_tokens"
    if reason in ("content_filter", "refusal"):
        return "refusal"
    return "end_turn"


async def stream_openai_as_anthropic(
    route: Route, body: dict[str, Any], timeout: float
) -> AsyncIterator[str]:
    """Translate OpenAI-compatible SSE into the Anthropic Messages event protocol."""
    key = _api_key(route)
    base = route.provider.get("base_url", "").rstrip("/")
    headers = {"Authorization": f"Bearer {key}", "content-type": "application/json"}
    payload = _openai_payload(body, route.model, True)
    payload["stream_options"] = {"include_usage": True}
    async with httpx.AsyncClient(timeout=timeout) as client, client.stream(
        "POST", f"{base}/chat/completions", headers=headers, json=payload
    ) as response:
        if response.is_error:
            detail = (await response.aread()).decode("utf-8", "replace")
            raise _upstream_error(route, response.status_code, detail)

        message_id = "msg_afcc_stream"
        input_tokens = 0
        output_tokens = 0
        stop_reason = "end_turn"
        text_open = False
        text_index = 0
        next_index = 0
        tools: dict[int, dict[str, Any]] = {}
        yield _sse("message_start", {"type": "message_start", "message": {
            "id": message_id, "type": "message", "role": "assistant",
            "model": route.model, "content": [], "stop_reason": None,
            "stop_sequence": None, "usage": {"input_tokens": 0, "output_tokens": 0}
        }})

        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if raw == "[DONE]":
                break
            try:
                chunk = json.loads(raw)
            except json.JSONDecodeError:
                continue
            message_id = chunk.get("id") or message_id
            usage = chunk.get("usage") or {}
            input_tokens = usage.get("prompt_tokens", input_tokens)
            output_tokens = usage.get("completion_tokens", output_tokens)

            for choice in chunk.get("choices", []):
                delta = choice.get("delta") or {}
                if delta.get("content"):
                    if not text_open:
                        text_index = next_index
                        next_index += 1
                        text_open = True
                        yield _sse("content_block_start", {
                            "type": "content_block_start", "index": text_index,
                            "content_block": {"type": "text", "text": ""},
                        })
                    yield _sse("content_block_delta", {
                        "type": "content_block_delta", "index": text_index,
                        "delta": {"type": "text_delta", "text": delta["content"]},
                    })

                for call in delta.get("tool_calls", []):
                    slot_index = call.get("index", 0)
                    tool = tools.get(slot_index)
                    if tool is None:
                        tool = {"index": next_index, "id": "", "name": "", "arguments": "", "started": False}
                        next_index += 1
                        tools[slot_index] = tool
                    if call.get("id"):
                        tool["id"] += call["id"]
                    function = call.get("function") or {}
                    if function.get("name"):
                        tool["name"] += function["name"]
                    arguments_delta = function.get("arguments", "")
                    if arguments_delta:
                        tool["arguments"] += arguments_delta
                    if not tool["started"] and tool["name"] and tool["arguments"]:
                        tool["started"] = True
                        yield _sse("content_block_start", {
                            "type": "content_block_start", "index": tool["index"],
                            "content_block": {
                                "type": "tool_use", "id": tool["id"] or f"toolu_{slot_index}",
                                "name": tool["name"], "input": {},
                            },
                        })
                        yield _sse("content_block_delta", {
                            "type": "content_block_delta", "index": tool["index"],
                            "delta": {"type": "input_json_delta",
                                      "partial_json": tool["arguments"]},
                        })
                        tool["arguments"] = ""
                    elif tool["started"] and arguments_delta:
                        yield _sse("content_block_delta", {
                            "type": "content_block_delta", "index": tool["index"],
                            "delta": {"type": "input_json_delta",
                                      "partial_json": arguments_delta},
                        })

                finish = choice.get("finish_reason")
                if finish:
                    stop_reason = _anthropic_stop_reason(
                        finish, finish in ("tool_calls", "function_call")
                    )

        if text_open:
            yield _sse("content_block_stop", {
                "type": "content_block_stop", "index": text_index,
            })
        for tool in tools.values():
            if not tool["started"]:
                tool["started"] = True
                yield _sse("content_block_start", {
                    "type": "content_block_start", "index": tool["index"],
                    "content_block": {
                        "type": "tool_use", "id": tool["id"] or "toolu_afcc",
                        "name": tool["name"] or "tool", "input": {},
                    },
                })
                if tool["arguments"]:
                    yield _sse("content_block_delta", {
                        "type": "content_block_delta", "index": tool["index"],
                        "delta": {"type": "input_json_delta",
                                  "partial_json": tool["arguments"]},
                    })
            if tool["started"]:
                yield _sse("content_block_stop", {
                    "type": "content_block_stop", "index": tool["index"],
                })
        if tools:
            stop_reason = "tool_use"
        yield _sse("message_delta", {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {"output_tokens": output_tokens},
        })
        yield _sse("message_stop", {"type": "message_stop"})

def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"
