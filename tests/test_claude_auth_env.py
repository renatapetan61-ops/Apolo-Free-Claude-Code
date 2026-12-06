from __future__ import annotations

import pytest
import typer

from afcc import cli


def test_claude_launcher_uses_gateway_bearer_token(monkeypatch):
    captured = {}

    monkeypatch.setenv("ANTHROPIC_API_KEY", "inherited-anthropic-key")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "inherited-oauth-token")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_REFRESH_TOKEN", "inherited-refresh-token")
    monkeypatch.setenv("AFCC_PROXY_TOKEN", "local-gateway-secret")
    monkeypatch.setattr(cli.shutil, "which", lambda binary: "/usr/bin/claude")
    monkeypatch.setattr(cli, "_ensure_gateway", lambda: None)
    monkeypatch.setattr(cli, "load_config", lambda: {"default_model": "openrouter/openrouter/free"})
    monkeypatch.setattr(
        cli.subprocess,
        "call",
        lambda command, env: captured.update(command=command, env=env) or 0,
    )

    with pytest.raises(typer.Exit) as exc:
        cli._launch("claude", "claude", [])

    assert exc.value.exit_code == 0
    env = captured["env"]
    assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:8082"
    assert env["ANTHROPIC_AUTH_TOKEN"] == "local-gateway-secret"
    assert "ANTHROPIC_API_KEY" not in env
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env
    assert "CLAUDE_CODE_OAUTH_REFRESH_TOKEN" not in env



def test_claude_launcher_enables_gateway_model_discovery(monkeypatch):
    captured = {}
    monkeypatch.setattr(cli.shutil, "which", lambda binary: "/usr/bin/claude")
    monkeypatch.setattr(cli, "_ensure_gateway", lambda: None)
    monkeypatch.setattr(cli, "load_config", lambda: {"default_model": "openrouter/openrouter/free"})
    monkeypatch.setattr(
        cli.subprocess,
        "call",
        lambda command, env: captured.update(env=env) or 0,
    )
    with pytest.raises(typer.Exit):
        cli._launch("claude", "claude", [])
    assert captured["env"]["CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY"] == "1"
