from __future__ import annotations

import asyncio
import json
import os
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from .providers import (
    ProviderError,
    _anthropic_stop_reason,
    _api_key,
    _openai_payload,
    _sse,
)
from .router import Route


def _worker_environment() -> dict[str, str]:
    env = os.environ.copy()
    install_root = Path(
        os.getenv("AFCC_PUTER_SDK_HOME", "~/.local/share/afcc/puter")
    ).expanduser()
    node_modules = str(install_root / "node_modules")
    current = env.get("NODE_PATH", "")
    env["NODE_PATH"] = os.pathsep.join(
        item for item in (node_modules, current) if item
    )
    return env


def _worker_command() -> list[str]:
    node = shutil.which(os.getenv("AFCC_NODE", "node"))
    if not node:
        raise ProviderError(
            "Puter native adapter requires Node.js. Install Node.js and run "
            "'afcc setup puter-native' to install @heyputer/puter.js.",
            503,
        )
    worker = Path(__file__).with_name("puter_native_worker.cjs")
    return [node, str(worker)]


def _input(route: Route, body: dict[str, Any], stream: bool) -> dict[str, Any]:
    payload = _openai_payload(body, route.model, stream)
    # Puter documents reasoning_details as opaque, signed artifacts that must be
    # replayed verbatim on the next assistant turn for Claude extended thinking.
    assistant_details = []
    for message in body.get("messages", []):
        if message.get("role") != "assistant":
            continue
        blocks = message.get("content")
        assistant_details.append([
            block for block in blocks
            if isinstance(block, dict)
            and block.get("type") in ("thinking", "redacted_thinking")
        ] if isinstance(blocks, list) else [])
    detail_index = 0
    for message in payload.get("messages", []):
        if message.get("role") != "assistant":
            continue
        details = assistant_details[detail_index] if detail_index < len(assistant_details) else []
        detail_index += 1
        if details:
            message["reasoning_details"] = details

    return {
        "token": _api_key(route),
        "provider": route.provider.get("puter_provider", "claude"),
        "payload": payload,
        "source": {
            "thinking": body.get("thinking"),
            "reasoning_effort": body.get("reasoning_effort"),
            "verbosity": body.get("verbosity"),
        },
        "stream": stream,
    }


def _worker_error(stderr: bytes, returncode: int) -> ProviderError:
    raw = stderr.decode("utf-8", "replace").strip()
    try:
        error = json.loads(raw.splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        error = {"message": raw or f"Node worker exited with code {returncode}"}
    message = str(error.get("message") or "Puter SDK request failed")
    lowered = message.lower()
    if "cannot find module" in lowered and "@heyputer/puter.js" in lowered:
        return ProviderError(
            "Puter.js SDK is not installed. Run 'afcc setup puter-native' to install it.",
            503,
        )
    if any(word in lowered for word in ("quota", "credit", "balance", "usage limit")):
        message = (
            "Puter native SDK reported an account quota/credit limit. Check the "
            "Puter dashboard and User-Pays usage allowance: " + message[:400]
        )
        status = 402
    elif any(word in lowered for word in ("token", "auth", "unauthorized")):
        message = "Puter SDK authentication failed. Check PUTER_AUTH_TOKEN: " + message[:400]
        status = 401
    else:
        status = int(error.get("status") or 502)
        message = "Puter native SDK: " + message[:500]
    return ProviderError(message, status)


def _anthropic_response(route: Route, response: dict[str, Any]) -> dict[str, Any]:
    message = response.get("message") or {}
    blocks: list[dict[str, Any]] = []
    for detail in message.get("reasoning_details") or []:
        if isinstance(detail, dict) and detail.get("type") in ("thinking", "redacted_thinking"):
            blocks.append(detail)
    content = message.get("content")
    if isinstance(content, str) and content:
        blocks.append({"type": "text", "text": content})
    elif isinstance(content, list):
        blocks.extend(
            item for item in content
            if isinstance(item, dict) and item.get("type") in ("text", "image", "document")
        )
    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        try:
            arguments = json.loads(function.get("arguments") or "{}")
        except json.JSONDecodeError:
            arguments = {}
        blocks.append({
            "type": "tool_use",
            "id": call.get("id") or "toolu_afcc",
            "name": function.get("name") or "tool",
            "input": arguments,
        })

    usage = response.get("usage") or {}
    details = response.get("usageDetails") or {}
    input_tokens = usage.get("input_tokens", usage.get("prompt_tokens", details.get("inputTokens", 0)))
    output_tokens = usage.get("output_tokens", usage.get("completion_tokens", details.get("outputTokens", 0)))
    stop_reason = response.get("stopReason") or _anthropic_stop_reason(
        response.get("finish_reason"), bool(message.get("tool_calls"))
    )
    return {
        "id": response.get("id") or "msg_puter_native",
        "type": "message",
        "role": "assistant",
        "model": route.model,
        "content": blocks,
        "stop_reason": stop_reason,
        "stop_sequence": response.get("stopSequence"),
        "usage": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cache_read_input_tokens": details.get("cacheReadTokens", 0),
            "cache_creation_input_tokens": (
                details.get("cacheWrite5mTokens", 0)
                + details.get("cacheWrite1hTokens", 0)
                + details.get("cacheWrite30mTokens", 0)
                + details.get("cacheWrite12hTokens", 0)
            ),
        },
    }


async def request_puter_native(
    route: Route, body: dict[str, Any], timeout: float
) -> dict[str, Any]:
    payload = _input(route, body, False)
    process = None
    try:
        process = await asyncio.create_subprocess_exec(
            *_worker_command(),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=_worker_environment(),
        )
        stdout, stderr = await asyncio.wait_for(
            process.communicate(json.dumps(payload).encode("utf-8")),
            timeout=timeout,
        )
    except TimeoutError as exc:
        if process is not None and process.returncode is None:
            process.kill()
            await process.wait()
        raise ProviderError("Puter SDK request timed out", 504) from exc
    except OSError as exc:
        raise ProviderError(f"Could not start Puter SDK worker: {exc}", 503) from exc
    if process.returncode:
        raise _worker_error(stderr, process.returncode)
    try:
        response = json.loads(stdout.decode("utf-8").strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError) as exc:
        raise ProviderError("Puter SDK returned an invalid response", 502) from exc
    return _anthropic_response(route, response)


async def stream_puter_native(
    route: Route, body: dict[str, Any], timeout: float
) -> AsyncIterator[str]:
    payload = _input(route, body, True)
    try:
        process = await asyncio.create_subprocess_exec(
            *_worker_command(),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=_worker_environment(),
        )
    except OSError as exc:
        raise ProviderError(f"Could not start Puter SDK worker: {exc}", 503) from exc

    assert process.stdin and process.stdout and process.stderr
    process.stdin.write(json.dumps(payload).encode("utf-8"))
    await process.stdin.drain()
    process.stdin.close()

    index = 0
    text_index: int | None = None
    thinking_index: int | None = None
    open_tool: dict[str, Any] | None = None
    output_tokens = 0
    stop_reason = "end_turn"
    started = False

    try:
        first_line = await asyncio.wait_for(process.stdout.readline(), timeout=timeout)
        if not first_line:
            returncode = await process.wait()
            stderr = await process.stderr.read()
            if returncode:
                raise _worker_error(stderr, returncode)
            yield _sse("message_start", {"type": "message_start", "message": {
                "id": "msg_puter_native_stream", "type": "message", "role": "assistant",
                "model": route.model, "content": [], "stop_reason": None,
                "stop_sequence": None, "usage": {"input_tokens": 0, "output_tokens": 0},
            }})
            yield _sse("message_delta", {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {"output_tokens": 0},
            })
            yield _sse("message_stop", {"type": "message_stop"})
            return
        try:
            first_part = json.loads(first_line)
        except json.JSONDecodeError:
            first_part = {}
        if first_part.get("type") == "error":
            raise ProviderError(
                str(first_part.get("message") or "Puter SDK stream failed"),
                int(first_part.get("status") or 502),
            )
        yield _sse("message_start", {"type": "message_start", "message": {
            "id": "msg_puter_native_stream", "type": "message", "role": "assistant",
            "model": route.model, "content": [], "stop_reason": None,
            "stop_sequence": None, "usage": {"input_tokens": 0, "output_tokens": 0},
        }})

        async def pending_parts():
            yield first_part
            while True:
                next_line = await asyncio.wait_for(
                    process.stdout.readline(), timeout=timeout
                )
                if not next_line:
                    break
                try:
                    yield json.loads(next_line)
                except json.JSONDecodeError:
                    continue

        async for part in pending_parts():
            kind = part.get("type")

            if kind == "text":
                if text_index is None:
                    text_index = index
                    index += 1
                    yield _sse("content_block_start", {
                        "type": "content_block_start", "index": text_index,
                        "content_block": {"type": "text", "text": ""},
                    })
                yield _sse("content_block_delta", {
                    "type": "content_block_delta", "index": text_index,
                    "delta": {"type": "text_delta", "text": part.get("text", "")},
                })
                started = True

            elif kind == "reasoning_start":
                if text_index is not None:
                    yield _sse("content_block_stop", {
                        "type": "content_block_stop", "index": text_index,
                    })
                    text_index = None
                thinking_index = index
                index += 1
                started = True
                yield _sse("content_block_start", {
                    "type": "content_block_start", "index": thinking_index,
                    "content_block": {"type": "thinking", "thinking": ""},
                })
                started = True

            elif kind == "reasoning" and thinking_index is not None:
                yield _sse("content_block_delta", {
                    "type": "content_block_delta", "index": thinking_index,
                    "delta": {"type": "thinking_delta", "thinking": part.get("reasoning", "")},
                })

            elif kind == "reasoning_detail":
                detail = part.get("detail") or {}
                if detail.get("type") == "thinking":
                    if thinking_index is None:
                        thinking_index = index
                        index += 1
                        yield _sse("content_block_start", {
                            "type": "content_block_start", "index": thinking_index,
                            "content_block": {"type": "thinking", "thinking": ""},
                        })
                    if detail.get("signature"):
                        yield _sse("content_block_delta", {
                            "type": "content_block_delta", "index": thinking_index,
                            "delta": {"type": "signature_delta", "signature": detail["signature"]},
                        })
                    yield _sse("content_block_stop", {
                        "type": "content_block_stop", "index": thinking_index,
                    })
                    thinking_index = None
                elif detail.get("type") == "redacted_thinking":
                    yield _sse("content_block_start", {
                        "type": "content_block_start", "index": index,
                        "content_block": detail,
                    })
                    yield _sse("content_block_stop", {
                        "type": "content_block_stop", "index": index,
                    })
                    index += 1

            elif kind == "tool_use_start":
                if text_index is not None:
                    yield _sse("content_block_stop", {
                        "type": "content_block_stop", "index": text_index,
                    })
                    text_index = None
                open_tool = {
                    "index": index, "id": part.get("id", ""),
                    "name": part.get("name", ""),
                }
                index += 1
                yield _sse("content_block_start", {
                    "type": "content_block_start", "index": open_tool["index"],
                    "content_block": {
                        "type": "tool_use", "id": open_tool["id"],
                        "name": open_tool["name"], "input": {},
                    },
                })
                started = True

            elif kind == "tool_input_delta" and open_tool is not None:
                yield _sse("content_block_delta", {
                    "type": "content_block_delta", "index": open_tool["index"],
                    "delta": {"type": "input_json_delta", "partial_json": part.get("partialJson", "")},
                })

            elif kind == "tool_use":
                if open_tool is None:
                    open_tool = {
                        "index": index, "id": part.get("id", ""),
                        "name": part.get("name", ""),
                    }
                    index += 1
                    yield _sse("content_block_start", {
                        "type": "content_block_start", "index": open_tool["index"],
                        "content_block": {
                            "type": "tool_use", "id": open_tool["id"],
                            "name": open_tool["name"], "input": {},
                        },
                    })
                    yield _sse("content_block_delta", {
                        "type": "content_block_delta", "index": open_tool["index"],
                        "delta": {
                            "type": "input_json_delta",
                            "partial_json": json.dumps(part.get("input") or {}),
                        },
                    })
                yield _sse("content_block_stop", {
                    "type": "content_block_stop", "index": open_tool["index"],
                })
                open_tool = None
                stop_reason = "tool_use"
                started = True

            elif kind == "usage":
                usage = part.get("usageDetails") or {}
                output_tokens = usage.get(
                    "outputTokens", (part.get("usage") or {}).get("output_tokens", 0)
                )
                stop_reason = part.get("stopReason") or _anthropic_stop_reason(
                    part.get("finish_reason"), stop_reason == "tool_use"
                )

            elif kind == "server_tool":
                block = part.get("block")
                if isinstance(block, dict):
                    yield _sse("content_block_start", {
                        "type": "content_block_start", "index": index,
                        "content_block": block,
                    })
                    yield _sse("content_block_stop", {
                        "type": "content_block_stop", "index": index,
                    })
                    index += 1

            elif kind == "error":
                raise ProviderError(
                    str(part.get("message") or "Puter SDK stream failed"),
                    int(part.get("status") or 502),
                )

        if text_index is not None:
            yield _sse("content_block_stop", {
                "type": "content_block_stop", "index": text_index,
            })
        if thinking_index is not None:
            yield _sse("content_block_stop", {
                "type": "content_block_stop", "index": thinking_index,
            })
        if open_tool is not None:
            yield _sse("content_block_stop", {
                "type": "content_block_stop", "index": open_tool["index"],
            })

        returncode = await process.wait()
        stderr = await process.stderr.read()
        if returncode:
            raise _worker_error(stderr, returncode)
        yield _sse("message_delta", {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {"output_tokens": output_tokens},
        })
        yield _sse("message_stop", {"type": "message_stop"})
    except asyncio.TimeoutError as exc:
        process.kill()
        await process.wait()
        error = ProviderError("Puter SDK stream timed out", 504)
        if not started:
            raise error from exc
        yield _sse("error", {
            "type": "error",
            "error": {"type": "upstream_error", "message": str(error)},
        })
    except ProviderError as exc:
        if not started:
            raise
        yield _sse("error", {
            "type": "error",
            "error": {"type": "upstream_error", "message": str(exc)},
        })
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
