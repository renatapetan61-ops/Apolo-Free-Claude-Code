from __future__ import annotations

import pytest

from afcc.providers import ProviderError, _api_key, _openai_payload, _upstream_error
from afcc.router import Route, resolve_route


def test_puter_provider_uses_personal_token_environment_variable(monkeypatch):
    monkeypatch.setenv("PUTER_AUTH_TOKEN", "puter-test-token")
    route = Route(
        "puter",
        {"kind": "openai", "api_key_env": "PUTER_AUTH_TOKEN"},
        "claude-sonnet-5-5",
    )
    assert _api_key(route) == "puter-test-token"


def test_puter_missing_token_has_dashboard_instructions(monkeypatch):
    monkeypatch.delenv("PUTER_AUTH_TOKEN", raising=False)
    route = Route("puter", {"kind": "openai", "api_key_env": "PUTER_AUTH_TOKEN"}, "claude")
    with pytest.raises(ProviderError) as exc:
        _api_key(route)
    assert exc.value.status_code == 401
    assert "afcc setup puter" in str(exc.value)
    assert "puter.com/dashboard" in str(exc.value)


def test_puter_auth_error_is_actionable():
    route = Route("puter", {}, "claude-sonnet-5-5")
    error = _upstream_error(route, 401, '{"error":"invalid token"}')
    assert error.status_code == 401
    assert "PUTER_AUTH_TOKEN" in str(error)
    assert "puter.com/dashboard" in str(error)


def test_puter_quota_error_explains_user_pays_account():
    route = Route("puter", {}, "claude-opus-5-5")
    error = _upstream_error(route, 402, '{"error":"insufficient balance"}')
    assert error.status_code == 402
    assert "quota" in str(error).lower()
    assert "User-Pays" in str(error)


def test_anthropic_tools_are_translated_for_puter_openai_api():
    payload = _openai_payload(
        {
            "max_tokens": 1024,
            "system": "You are a coding agent.",
            "messages": [
                {"role": "user", "content": "Read main.py"},
                {
                    "role": "assistant",
                    "content": [
                        {"type": "text", "text": "I will inspect it."},
                        {"type": "tool_use", "id": "toolu_1", "name": "read_file",
                         "input": {"path": "main.py"}},
                    ],
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "tool_result", "tool_use_id": "toolu_1",
                         "content": "print('hello')"}
                    ],
                },
            ],
            "tools": [
                {"name": "read_file", "description": "Read a file",
                 "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}}}
            ],
            "tool_choice": {"type": "auto"},
        },
        "claude-sonnet-5-5",
        True,
    )
    assert payload["model"] == "claude-sonnet-5-5"
    assert payload["stream"] is True
    assert payload["tools"][0]["function"]["name"] == "read_file"
    assistant = payload["messages"][2]
    assert assistant["tool_calls"][0]["function"]["name"] == "read_file"
    assert payload["messages"][3]["role"] == "tool"
    assert payload["messages"][3]["tool_call_id"] == "toolu_1"



def test_puter_default_provider_accepts_custom_bare_model_ids():
    cfg = {
        "default_model": "puter/claude-sonnet-5-5",
        "providers": {
            "puter": {
                "kind": "openai",
                "base_url": "https://api.puter.com/puterai/openai/v1",
                "api_key_env": "PUTER_AUTH_TOKEN",
                "models": ["claude-sonnet-5-5"],
            }
        },
    }
    route = resolve_route("claude-model-added-next-month", cfg)
    assert route.provider_name == "puter"
    assert route.model == "claude-model-added-next-month"


def test_puter_rate_limit_error_is_actionable():
    route = Route("puter", {}, "claude-sonnet-5-5")
    error = _upstream_error(route, 429, '{"error":"rate limit exceeded"}')
    assert error.status_code == 429
    assert "rate limit" in str(error).lower()
    assert "puter.com/dashboard" in str(error)
