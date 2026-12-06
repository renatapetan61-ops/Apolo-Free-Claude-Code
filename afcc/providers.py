from __future__ import annotations

import json
import os
from typing import Any, AsyncIterator

import httpx

from .router import Route


class ProviderError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def _api_key(route: Route) -> str:
    env_name = route.provider.get("api_key_env")
    key = os.getenv(env_name, "") if env_name else ""
    key = key or route.provider.get("api_key", "")
    if not key:
        raise ProviderError(
            f"Missing credential: set {env_name or 'provider api_key'} for {route.provider_name}",
            401,
        )
    return key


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
            chunks = []
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text":
                    chunks.append(block.get("text", ""))
                elif block.get("type") == "image":
                    source = block.get("source", {})
                    if source.get("type") == "base64":
                        chunks.append({
                            "type": "image_url",
                            "image_url": {"url": f"data:{source.get('media_type','image/png')};base64,{source.get('data','')}"},
                        })
                    elif source.get("type") == "url":
                        chunks.append({"type": "image_url", "image_url": {"url": source.get("url")}})
            content = chunks if chunks else ""
        messages.append({"role": role, "content": content})
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": stream,
        "max_tokens": body.get("max_tokens", 4096),
    }
    for src, dst in (
        ("temperature", "temperature"), ("top_p", "top_p"),
        ("stop_sequences", "stop"), ("tools", "tools"),
    ):
        if src in body:
            payload[dst] = body[src]
    if body.get("tool_choice") is not None:
        payload["tool_choice"] = body["tool_choice"]
    return payload


def _anthropic_payload(body: dict[str, Any], model: str) -> dict[str, Any]:
    payload = dict(body)
    payload["model"] = model
    payload.pop("stream", None)
    return payload


async def request_anthropic(
    route: Route, body: dict[str, Any], timeout: float
) -> dict[str, Any]:
    key = _api_key(route)
    base = route.provider.get("base_url", "https://api.anthropic.com").rstrip("/")
    headers = {
        "x-api-key": key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            f"{base}/v1/messages",
            headers=headers,
            json=_anthropic_payload(body, route.model),
        )
    if response.is_error:
        raise ProviderError(f"{route.provider_name}: {response.status_code} {response.text[:800]}", response.status_code)
    return response.json()


async def request_openai(
    route: Route, body: dict[str, Any], timeout: float
) -> dict[str, Any]:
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
        blocks.append({
            "type": "tool_use",
            "id": call.get("id", "toolu_afcc"),
            "name": fn.get("name", "tool"),
            "input": args,
        })
    usage = data.get("usage", {})
    finish = choice.get("finish_reason")
    stop_reason = "tool_use" if finish == "tool_calls" else ("max_tokens" if finish == "length" else "end_turn")
    return {
        "id": data.get("id", "msg_afcc"),
        "type": "message",
        "role": "assistant",
        "model": route.model,
        "content": blocks,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {
            "input_tokens": usage.get("prompt_tokens", 0),
            "output_tokens": usage.get("completion_tokens", 0),
        },
    }


async def stream_openai_as_anthropic(
    route: Route, body: dict[str, Any], timeout: float
) -> AsyncIterator[str]:
    """Translate OpenAI SSE into Anthropic SSE; tool deltas are accumulated and emitted at completion."""
    key = _api_key(route)
    base = route.provider.get("base_url", "").rstrip("/")
    headers = {"Authorization": f"Bearer {key}", "content-type": "application/json"}
    payload = _openai_payload(body, route.model, True)
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("POST", f"{base}/chat/completions", headers=headers, json=payload) as response:
            if response.is_error:
                detail = (await response.aread()).decode("utf-8", "replace")
                raise ProviderError(f"{route.provider_name}: {response.status_code} {detail[:800]}", response.status_code)
            yield _sse("message_start", {"type": "message_start", "message": {
                "id": "msg_afcc_stream", "type": "message", "role": "assistant",
                "model": route.model, "content": [], "stop_reason": None,
                "stop_sequence": None, "usage": {"input_tokens": 0, "output_tokens": 0}
            }})
            yield _sse("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}})
            text_index = 0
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
                    text_delta = delta.get("content")
                    if text_delta:
                        yield _sse("content_block_delta", {"type": "content_block_delta", "index": 0,
                            "delta": {"type": "text_delta", "text": text_delta}})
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
