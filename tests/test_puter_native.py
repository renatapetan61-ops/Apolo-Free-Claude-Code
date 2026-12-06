from __future__ import annotations

import json

import pytest

from afcc.providers import ProviderError
from afcc.puter_native import (
    _anthropic_response,
    _input,
    _worker_error,
    stream_puter_native,
)
from afcc.router import Route


def _route():
    return Route(
        "puter-native",
        {"kind": "puter_native", "api_key_env": "PUTER_AUTH_TOKEN"},
        "claude-opus-5-5",
    )


def test_native_response_preserves_signed_thinking_tool_calls_and_usage():
    response = _anthropic_response(_route(), {
        "id": "puter-msg-1",
        "stopReason": "tool_use",
        "message": {
            "content": "I will inspect the file.",
            "reasoning_details": [{
                "type": "thinking",
                "thinking": "Need inspect source.",
                "signature": "signed-thinking-block",
            }],
            "tool_calls": [{
                "id": "call_1",
                "function": {"name": "read_file", "arguments": "{\"path\":\"main.py\"}"},
            }],
        },
        "usage": {"input_tokens": 100, "output_tokens": 20},
        "usageDetails": {"cacheReadTokens": 12},
    })
    assert response["id"] == "puter-msg-1"
    assert response["stop_reason"] == "tool_use"
    assert response["content"][0]["signature"] == "signed-thinking-block"
    assert response["content"][1]["type"] == "text"
    assert response["content"][2]["input"] == {"path": "main.py"}
    assert response["usage"]["input_tokens"] == 100
    assert response["usage"]["cache_read_input_tokens"] == 12


def test_native_input_passes_thinking_and_tool_schema(monkeypatch):
    monkeypatch.setenv("PUTER_AUTH_TOKEN", "test-token")
    payload = _input(_route(), {
        "max_tokens": 2048,
        "thinking": {"type": "enabled", "budget_tokens": 4096},
        "reasoning_effort": "high",
        "messages": [
            {"role": "assistant", "content": [
                {"type": "thinking", "thinking": "reasoning", "signature": "signed"},
                {"type": "text", "text": "previous answer"},
            ]},
            {"role": "user", "content": "inspect"},
        ],
        "tools": [{
            "name": "read_file",
            "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}},
        }],
        "tool_choice": {"type": "auto"},
    }, True)
    assert payload["token"] == "test-token"
    assert payload["provider"] == "claude"
    assert payload["stream"] is True
    assert payload["source"]["thinking"]["budget_tokens"] == 4096
    assert payload["source"]["reasoning_effort"] == "high"
    assert payload["payload"]["tools"][0]["function"]["name"] == "read_file"
    assert payload["payload"]["messages"][0]["reasoning_details"][0]["signature"] == "signed"


def test_native_provider_reports_its_own_setup_command_when_token_is_missing(monkeypatch):
    monkeypatch.delenv("PUTER_AUTH_TOKEN", raising=False)
    with pytest.raises(ProviderError) as exc:
        _input(_route(), {
            "max_tokens": 32,
            "messages": [{"role": "user", "content": "hello"}],
        }, False)
    assert "afcc setup puter-native" in str(exc.value)


def test_missing_puter_sdk_package_has_install_instructions():
    error = _worker_error(
        b"Error: Cannot find module '@heyputer/puter.js/src/init.cjs'", 1
    )
    assert error.status_code == 503
    assert "afcc setup puter-native" in str(error)


def test_native_quota_errors_are_actionable():
    error = _worker_error(
        b'{"message":"insufficient credits: quota exceeded","status":402}', 1
    )
    assert error.status_code == 402
    assert "User-Pays" in str(error)


class _FakeWriter:
    def write(self, data):
        self.data = data

    async def drain(self):
        return None

    def close(self):
        return None


class _FakeReader:
    def __init__(self, lines):
        self.lines = list(lines)

    async def readline(self):
        return self.lines.pop(0) if self.lines else b""

    async def read(self):
        return b""


class _FakeProcess:
    def __init__(self, lines):
        self.stdin = _FakeWriter()
        self.stdout = _FakeReader([json.dumps(item).encode() + b"\n" for item in lines])
        self.stderr = _FakeReader([])
        self.returncode = None

    async def wait(self):
        self.returncode = 0
        return 0

    def kill(self):
        self.returncode = -9


@pytest.mark.asyncio
async def test_native_stream_translates_reasoning_text_tools_and_usage(monkeypatch):
    parts = [
        {"type": "reasoning_start", "format": "anthropic"},
        {"type": "reasoning", "reasoning": "Inspecting code."},
        {"type": "reasoning_detail", "detail": {
            "type": "thinking", "thinking": "Inspecting code.", "signature": "sig-1",
        }},
        {"type": "text", "text": "Done."},
        {"type": "tool_use_start", "id": "call_1", "name": "read_file"},
        {"type": "tool_input_delta", "partialJson": "{\"path\":\"main.py\"}"},
        {"type": "tool_use", "id": "call_1", "name": "read_file", "input": {"path": "main.py"}},
        {"type": "usage", "stopReason": "tool_use", "usageDetails": {"outputTokens": 15}},
    ]
    process = _FakeProcess(parts)

    async def fake_create_subprocess_exec(*args, **kwargs):
        return process

    monkeypatch.setenv("PUTER_AUTH_TOKEN", "test-token")
    monkeypatch.setattr("afcc.puter_native._worker_command", lambda: ["node", "worker.cjs"])
    monkeypatch.setattr("afcc.puter_native._worker_environment", dict)
    monkeypatch.setattr(
        "afcc.puter_native.asyncio.create_subprocess_exec", fake_create_subprocess_exec
    )
    events = [
        item async for item in stream_puter_native(
            _route(),
            {"max_tokens": 128, "messages": [{"role": "user", "content": "inspect"}]},
            5,
        )
    ]
    stream = "".join(events)
    assert '"type":"thinking_delta"' in stream
    assert '"type":"signature_delta","signature":"sig-1"' in stream
    assert '"type":"text_delta","text":"Done."' in stream
    assert '"type":"input_json_delta"' in stream
    assert '"stop_reason":"tool_use"' in stream
    assert '"output_tokens":15' in stream
    assert "event: message_stop" in stream
