from __future__ import annotations

import json

import pytest

from afcc.providers import (
    _anthropic_headers,
    _anthropic_payload,
    _anthropic_stop_reason,
    _openai_payload,
    stream_openai_as_anthropic,
)
from afcc.router import Route


def test_anthropic_protocol_headers_are_forwarded_without_credentials(monkeypatch):
    monkeypatch.setenv("AFCC_TEST_ANTHROPIC_KEY", "server-secret")
    route = Route(
        "anthropic",
        {"kind": "anthropic", "api_key_env": "AFCC_TEST_ANTHROPIC_KEY"},
        "claude-opus-5-5",
    )
    headers = _anthropic_headers(route, {
        "anthropic-version": "2023-06-01",
        "anthropic-beta": "fine-grained-tool-streaming-2025-05-14",
        "authorization": "Bearer caller-secret",
        "x-api-key": "caller-secret",
    })
    assert headers["anthropic-beta"] == "fine-grained-tool-streaming-2025-05-14"
    assert headers["anthropic-version"] == "2023-06-01"
    assert headers["x-api-key"] == "server-secret"
    assert "authorization" not in headers


def test_internal_forwarding_metadata_is_not_sent_in_anthropic_json():
    payload = _anthropic_payload(
        {
            "model": "wrong",
            "max_tokens": 100,
            "messages": [{"role": "user", "content": "hello"}],
            "_afcc_forward_headers": {"anthropic-beta": "example"},
        },
        "claude-opus-5-5",
    )
    assert payload["model"] == "claude-opus-5-5"
    assert "_afcc_forward_headers" not in payload


def test_openai_payload_preserves_supported_generation_options_and_tool_choice():
    payload = _openai_payload(
        {
            "max_tokens": 1000,
            "messages": [{"role": "user", "content": "use the tool"}],
            "temperature": 0.2,
            "top_p": 0.9,
            "stop_sequences": ["END"],
            "presence_penalty": 0.1,
            "frequency_penalty": 0.2,
            "seed": 42,
            "tool_choice": {"type": "none"},
        },
        "model-x",
        False,
    )
    assert payload["temperature"] == 0.2
    assert payload["top_p"] == 0.9
    assert payload["stop"] == ["END"]
    assert payload["presence_penalty"] == 0.1
    assert payload["frequency_penalty"] == 0.2
    assert payload["seed"] == 42
    assert payload["tool_choice"] == "none"


@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        ("stop", "end_turn"),
        ("length", "max_tokens"),
        ("tool_calls", "tool_use"),
        ("function_call", "tool_use"),
        ("content_filter", "refusal"),
    ],
)
def test_openai_finish_reasons_map_to_anthropic_stop_reasons(reason, expected):
    assert _anthropic_stop_reason(reason) == expected


class _FakeStreamResponse:
    is_error = False

    def __init__(self, lines):
        self.lines = lines

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def aiter_lines(self):
        for line in self.lines:
            yield line


class _FakeAsyncClient:
    def __init__(self, **kwargs):
        self.response = _FakeStreamResponse([
            'data: {"id":"chatcmpl-test","model":"model-x","choices":[{"delta":{"content":"hello "}}]}',
            'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","function":{"name":"read_file","arguments":"{\\"path\\":"}}]}}]}',
            'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\\"main.py\\"}"}}]},"finish_reason":"tool_calls"}]}',
            'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":8}}',
            "data: [DONE]",
        ])

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    def stream(self, *args, **kwargs):
        return self.response


@pytest.mark.asyncio
async def test_openai_stream_emits_anthropic_text_tool_usage_and_terminal_events(monkeypatch):
    monkeypatch.setattr("afcc.providers.httpx.AsyncClient", _FakeAsyncClient)
    route = Route("test-openai", {"kind": "openai", "api_key": "test"}, "model-x")
    events = [
        chunk async for chunk in stream_openai_as_anthropic(
            route,
            {
                "max_tokens": 128,
                "messages": [{"role": "user", "content": "inspect"}],
                "tools": [{
                    "name": "read_file",
                    "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}},
                }],
            },
            5,
        )
    ]
    stream = "".join(events)
    assert "event: message_start" in stream
    assert '"type":"text_delta","text":"hello "' in stream
    assert '"type":"tool_use"' in stream
    assert '"type":"input_json_delta"' in stream
    assert '"stop_reason":"tool_use"' in stream
    assert '"output_tokens":8' in stream
    assert "event: message_stop" in stream
