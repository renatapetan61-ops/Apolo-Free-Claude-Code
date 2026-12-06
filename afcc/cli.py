from __future__ import annotations

import os
import shutil
import subprocess

import typer

from .config import load_config

app = typer.Typer(help="Apolo Free Claude Code gateway and CLI launcher.")


@app.command()
def serve(
    host: str = typer.Option(None, help="Bind address (default 127.0.0.1)"),
    port: int = typer.Option(None, help="Port (default 8082)"),
):
    """Start the local AFCC API gateway."""
    import uvicorn
    load_config()
    uvicorn.run("afcc.server:app", host=host or os.getenv("AFCC_HOST", "127.0.0.1"),
                port=port or int(os.getenv("AFCC_PORT", "8082")), reload=False)


def _launch(binary: str, profile: str, args: list[str]):
    executable = shutil.which(binary)
    if not executable:
        typer.echo(f"'{binary}' was not found on PATH. Install it from its official source first.", err=True)
        raise typer.Exit(127)
    host = os.getenv("AFCC_HOST", "127.0.0.1")
    port = os.getenv("AFCC_PORT", "8082")
    base = f"http://{host}:{port}"
    cfg = load_config()
    token = os.getenv("AFCC_PROXY_TOKEN", "")
    model = cfg.get("default_model", "openrouter/openrouter/free")
    env = os.environ.copy()
    if profile == "claude":
        env["ANTHROPIC_BASE_URL"] = base
        env["ANTHROPIC_API_KEY"] = token or env.get("ANTHROPIC_API_KEY", "afcc-local")
        env["ANTHROPIC_MODEL"] = model
        env["ANTHROPIC_DEFAULT_SONNET_MODEL"] = model
        env["ANTHROPIC_DEFAULT_OPUS_MODEL"] = model
        env["ANTHROPIC_DEFAULT_HAIKU_MODEL"] = model
        env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
    else:
        env["OPENAI_BASE_URL"] = f"{base}/v1"
        env["OPENAI_API_BASE"] = f"{base}/v1"
        env["OPENAI_API_KEY"] = token or "afcc-local"
    if profile == "anthropic":
        env["ANTHROPIC_BASE_URL"] = base
        env["ANTHROPIC_API_KEY"] = token or env.get("ANTHROPIC_API_KEY", "afcc-local")
    typer.echo(f"Launching {binary} via AFCC at {base} (model={model})")
    raise typer.Exit(subprocess.call([executable, *args], env=env))


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def claude(ctx: typer.Context):
    """Launch the unmodified Claude Code CLI using the AFCC Anthropic-compatible endpoint."""
    _launch("claude", "claude", list(ctx.args))




@app.command("claude-native", context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def claude_native(ctx: typer.Context):
    """Launch official Claude Code directly, without routing through the AFCC proxy."""
    executable = shutil.which("claude")
    if not executable:
        typer.echo("'claude' was not found on PATH. Install Claude Code from Anthropic first.", err=True)
        raise typer.Exit(127)
    env = os.environ.copy()
    env.pop("ANTHROPIC_BASE_URL", None)
    typer.echo("Launching official Claude Code directly. Sign in with your own Anthropic account.")
    raise typer.Exit(subprocess.call([executable, *ctx.args], env=env))

@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def codex(ctx: typer.Context):
    """Launch Codex with the AFCC OpenAI-compatible endpoint."""
    _launch("codex", "openai", list(ctx.args))


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def opencode(ctx: typer.Context):
    """Launch OpenCode with the AFCC OpenAI-compatible endpoint."""
    _launch("opencode", "openai", list(ctx.args))


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def pi(ctx: typer.Context):
    """Launch Pi using the AFCC Anthropic-compatible endpoint."""
    _launch("pi", "anthropic", list(ctx.args))


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def aider(ctx: typer.Context):
    """Launch Aider using the AFCC OpenAI-compatible endpoint."""
    _launch("aider", "openai", list(ctx.args))


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def cline(ctx: typer.Context):
    """Launch a Cline CLI executable if installed; otherwise print configuration guidance."""
    executable = shutil.which("cline")
    if not executable:
        typer.echo("Cline CLI not found. Configure its provider base URL as http://127.0.0.1:8082/v1", err=True)
        raise typer.Exit(127)
    _launch("cline", "openai", list(ctx.args))


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def run(
    ctx: typer.Context,
    binary: str = typer.Argument(..., help="Installed CLI executable to launch"),
    protocol: str = typer.Option("openai", help="API protocol: openai or anthropic"),
):
    """Launch any installed coding CLI that accepts an OpenAI- or Anthropic-compatible endpoint."""
    if protocol not in ("openai", "anthropic"):
        raise typer.BadParameter("protocol must be 'openai' or 'anthropic'")
    _launch(binary, protocol, list(ctx.args))


@app.command()
def providers():
    """List configured providers without revealing API keys."""
    cfg = load_config()
    for name, provider in cfg.get("providers", {}).items():
        env_name = provider.get("api_key_env")
        ready = bool(env_name and os.getenv(env_name))
        typer.echo(f"{name:16} kind={provider.get('kind','?'):10} key={'set' if ready else 'missing'}")
