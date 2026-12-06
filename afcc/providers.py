from __future__ import annotations

import itertools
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


_key_counter = itertools.count()
_key_lock = threading.Lock()


def _api_key(route: Route) -> str:
    """Select a configured key; multiple environment variables rotate round-robin."""
    env_names = route.provider.get("api_key_envs") or route.provider.get("api_key_env")
    if isinstance(env_names, str):
        env_names = [env_names]
    available = [(name, os.getenv(name, "")) for name in (env_names or []) if os.getenv(name)]
    if available:
        with _key_lock:
            index = next(_key_counter) % len(available)
        return available[index][1]
    key = route.provider.get("api_key", "")
    if key:
        return key
    if route.provider.get("api_key_optional"):
        return "afcc-local"
    label = ", ".join(env_names or []) or "provider api_key"
    raise ProviderError(
        f"Missing credential: set one of [{label}] for {route.provider_name}",
        401,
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
    for src, dst in (("temperature", "temperature"), ("top_p", "top_p"),
                     ("stop_sequences", "stop")):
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
        else:
            payload["tool_choice"] = choice
    return payload


def _anthropic_payload(body: dict[str, Any], model: str) -> dict[str, Any]:
    payload = dict(body)
    payload["model"] = model
    payload.pop("stream", None)
    return payload


def _anthropic_headers(route: Route) -> dict[str, str]:
    return {
        "x-api-key": _api_key(route),
        "anthropic-version": route.provider.get("anthropic_version", "2023-06-01"),
        "content-type": "application/json",
    }


async def request_anthropic(route: Route, body: dict[str, Any], timeout: float) -> dict[str, Any]:
    base = route.provider.get("base_url", "https://api.anthropic.com").rstrip("/")
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            f"{base}/v1/messages", headers=_anthropic_headers(route),
            json=_anthropic_payload(body, route.model),
        )
    if response.is_error:
        raise ProviderError(f"{route.provider_name}: {response.status_code} {response.text[:800]}", response.status_code)
    return response.json()


async def stream_anthropic(route: Route, body: dict[str, Any], timeout: float) -> AsyncIterator[str]:
    base = route.provider.get("base_url", "https://api.anthropic.com").rstrip("/")
    payload = _anthropic_payload(body, route.model)
    payload["stream"] = True
    async with httpx.AsyncClient(timeout=timeout) as client, client.stream(
        "POST", f"{base}/v1/messages", headers=_anthropic_headers(route), json=payload
    ) as response:
            if response.is_error:
                detail = (await response.aread()).decode("utf-8", "replace")
                raise ProviderError(f"{route.provider_name}: {response.status_code} {detail[:800]}", response.status_code)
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
        raise ProviderError(f"{route.provider_name}: {response.status_code} {response.text[:800]}", response.status_code)
    data = response.json()
    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message", {})
    content = message.get("content") or ""
    blocks = [{"type": "text", "text": content}] if content else []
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
    stop_reason = "tool_use" if finish == "tool_calls" else (
        "max_tokens" if finish == "length" else "end_turn"
    )
    return {
        "id": data.get("id", "msg_afcc"), "type": "message", "role": "assistant",
        "model": route.model, "content": blocks, "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": usage.get("prompt_tokens", 0),
                  "output_tokens": usage.get("completion_tokens", 0)},
    }


async def stream_openai_as_anthropic(
    route: Route, body: dict[str, Any], timeout: float
) -> AsyncIterator[str]:
    """Translate OpenAI SSE into Anthropic SSE. Tool arguments are emitted as a final JSON delta."""
    key = _api_key(route)
    base = route.provider.get("base_url", "").rstrip("/")
    headers = {"Authorization": f"Bearer {key}", "content-type": "application/json"}
    payload = _openai_payload(body, route.model, True)
    async with httpx.AsyncClient(timeout=timeout) as client, client.stream(
        "POST", f"{base}/chat/completions", headers=headers, json=payload
    ) as response:
            if response.is_error:
                detail = (await response.aread()).decode("utf-8", "replace")
                raise ProviderError(f"{route.provider_name}: {response.status_code} {detail[:800]}", response.status_code)
            yield _sse("message_start", {"type": "message_start", "message": {
                "id": "msg_afcc_stream", "type": "message", "role": "assistant",
                "model": route.model, "content": [], "stop_reason": None,
                "stop_sequence": None, "usage": {"input_tokens": 0, "output_tokens": 0}
            }})
            yield _sse("content_block_start", {"type": "content_block_start", "index": 0,
                "content_block": {"type": "text", "text": ""}})
            tool_calls: dict[int, dict[str, Any]] = {}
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
                for choice in chunk.get("choices", []):
                    delta = choice.get("delta", {})
                    if delta.get("content"):
                        yield _sse("content_block_delta", {"type": "content_block_delta", "index": 0,
                            "delta": {"type": "text_delta", "text": delta["content"]}})
                    for tc in delta.get("tool_calls", []):
                        idx = tc.get("index", 0)
                        slot = tool_calls.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                        slot["id"] += tc.get("id", "")
                        fn = tc.get("function", {})
                        slot["name"] += fn.get("name", "")
                        slot["arguments"] += fn.get("arguments", "")
            yield _sse("content_block_stop", {"type": "content_block_stop", "index": 0})
            for offset, tool in enumerate(tool_calls.values(), start=1):
                try:
                    args = json.loads(tool["arguments"] or "{}")
                except json.JSONDecodeError:
                    args = {}
                yield _sse("content_block_start", {"type": "content_block_start", "index": offset,
                    "content_block": {"type": "tool_use", "id": tool["id"] or f"toolu_{offset}",
                    "name": tool["name"] or "tool", "input": {}}})
                yield _sse("content_block_delta", {"type": "content_block_delta", "index": offset,
                    "delta": {"type": "input_json_delta", "partial_json": json.dumps(args)}})
                yield _sse("content_block_stop", {"type": "content_block_stop", "index": offset})
            yield _sse("message_delta", {"type": "message_delta",
                "delta": {"stop_reason": "tool_use" if tool_calls else "end_turn", "stop_sequence": None},
                "usage": {"output_tokens": 0}})
            yield _sse("message_stop", {"type": "message_stop"})


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


async def discover_provider_models(
    cfg: dict[str, Any], timeout: float = 5.0
) -> dict[str, list[str]]:
    """Discover model IDs from every configured provider that has usable credentials."""
    async def fetch_one(name: str, provider: dict[str, Any]) -> tuple[str, list[str]]:
        base = provider.get("base_url", "").rstrip("/")
        if not base:
            return name, []
        route = Route(name, provider, "")
        try:
            key = _api_key(route)
        except ProviderError:
            return name, []
        if provider.get("kind") == "anthropic":
            url = f"{base}/v1/models"
            headers = {
                "x-api-key": key,
                "anthropic-version": provider.get("anthropic_version", "2023-06-01"),
            }
        else:
            url = f"{base}/models"
            headers = {"Authorization": f"Bearer {key}"}
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.get(url, headers=headers)
            response.raise_for_status()
            payload = response.json()
            entries = payload.get("data", payload.get("models", []))
            found = []
            for item in entries if isinstance(entries, list) else []:
                if isinstance(item, dict):
                    model_id = item.get("id") or item.get("name")
                    if model_id and model_id not in found:
                        found.append(str(model_id))
            return name, found
        except (httpx.HTTPError, ValueError, TypeError):
            # A provider that is offline or does not implement model discovery
            # must not prevent Claude Code from seeing other configured models.
            return name, []

    results = await asyncio.gather(*(
        fetch_one(name, provider)
        for name, provider in cfg.get("providers", {}).items()
    ))
    return dict(results)
