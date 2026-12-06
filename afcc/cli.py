from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx
import typer

from . import __version__
from .config import load_config, save_config
from .updater import list_updates as show_updates
from .updater import update as self_update

app = typer.Typer(help="Apolo Free Claude Code gateway and CLI launcher.")
setup_app = typer.Typer(help="Interactive provider setup.")
app.add_typer(setup_app, name="setup")


@app.callback(invoke_without_command=True)
def root(
    ctx: typer.Context,
    update: bool = typer.Option(False, "--update", help="Fetch and install the latest official AFCC release."),
    list_updates: bool = typer.Option(False, "--list-updates", help="List commits available from the official repository."),
    version: bool = typer.Option(False, "--version", "-v", help="Show the installed AFCC version.", is_eager=True),
):
    if version:
        typer.echo(f"Apolo Free Claude Code (AFCC) {__version__}")
        raise typer.Exit()
    if update and list_updates:
        raise typer.BadParameter("Use --update or --list-updates, not both.")
    if update:
        try:
            self_update()
        except (RuntimeError, subprocess.CalledProcessError) as exc:
            typer.echo(f"AFCC update failed: {exc}", err=True)
            raise typer.Exit(1) from exc
        raise typer.Exit()
    if list_updates:
        try:
            show_updates()
        except (RuntimeError, subprocess.CalledProcessError) as exc:
            typer.echo(f"Could not check updates: {exc}", err=True)
            raise typer.Exit(1) from exc
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


def _gateway_url() -> str:
    host = os.getenv("AFCC_HOST", "127.0.0.1")
    port = int(os.getenv("AFCC_PORT", "8082"))
    # Keep clients loopback-only unless the user explicitly configured another host.
    return f"http://{host}:{port}"


def _ensure_gateway() -> subprocess.Popen | None:
    base = _gateway_url()
    try:
        if httpx.get(f"{base}/health", timeout=0.7).is_success:
            return None
    except httpx.HTTPError:
        pass

    host = os.getenv("AFCC_HOST", "127.0.0.1")
    port = int(os.getenv("AFCC_PORT", "8082"))
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "afcc.server:app", "--host", host, "--port", str(port)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    for _ in range(24):
        if process.poll() is not None:
            raise RuntimeError("AFCC gateway failed to start. Run 'afcc serve' to inspect startup errors.")
        try:
            if httpx.get(f"{base}/health", timeout=0.5).is_success:
                typer.echo(f"AFCC gateway started automatically at {base}")
                return process
        except httpx.HTTPError:
            time.sleep(0.25)
    process.terminate()
    raise RuntimeError(f"AFCC gateway did not become ready at {base}")


def _write_codex_config(base: str, model: str, token: str) -> Path:
    home = Path.home() / ".config" / "afcc" / "clients" / "codex"
    home.mkdir(parents=True, exist_ok=True)
    config = (
        'model_provider = "afcc"\n'
        f'model = "{model}"\n'
        'approval_policy = "on-request"\n'
        'sandbox_mode = "workspace-write"\n\n'
        '[model_providers.afcc]\n'
        'name = "AFCC local gateway"\n'
        f'base_url = "{base}/v1"\n'
        'env_key = "OPENAI_API_KEY"\n'
        'wire_api = "responses"\n'
    )
    (home / "config.toml").write_text(config, encoding="utf-8")
    return home


def _write_opencode_config(base: str, model: str, token: str) -> Path:
    home = Path.home() / ".config" / "afcc" / "clients" / "opencode"
    home.mkdir(parents=True, exist_ok=True)
    # XDG_CONFIG_HOME isolates this profile without editing the user's normal OpenCode config.
    model_id = "default"
    config = {
        "$schema": "https://opencode.ai/config.json",
        "model": f"afcc/{model_id}",
        "providers": {
            "afcc": {
                "name": "AFCC local gateway",
                "env": ["AFCC_LOCAL_API_KEY"],
                "package": "@opencode/ai/providers/openai-compatible",
                "settings": {"baseURL": f"{base}/v1"},
                "models": {model_id: {"name": "AFCC default model", "modelID": model}},
            }
        },
    }
    path = home / "opencode.json"
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return path


def _launch(binary: str, profile: str, args: list[str]):
    executable = shutil.which(binary)
    if not executable:
        typer.echo(f"'{binary}' was not found on PATH. Install it from its official source first.", err=True)
        raise typer.Exit(127)

    base = _gateway_url()
    cfg = load_config()
    token = os.getenv("AFCC_PROXY_TOKEN", "") or "afcc-local"
    model = cfg.get("default_model", "openrouter/openrouter/free")
    gateway_process = _ensure_gateway()
    env = os.environ.copy()

    if profile == "claude":
        env["ANTHROPIC_BASE_URL"] = base
        # Claude Code treats ANTHROPIC_API_KEY as a key that may need interactive
        # approval on first launch. AFCC authenticates its local gateway with a
        # bearer token, so use the matching ANTHROPIC_AUTH_TOKEN variable instead.
        # Remove inherited Anthropic credentials so they cannot override AFCC.
        env.pop("ANTHROPIC_API_KEY", None)
        env["ANTHROPIC_AUTH_TOKEN"] = token
        env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
        env.pop("CLAUDE_CODE_OAUTH_REFRESH_TOKEN", None)
        env["ANTHROPIC_MODEL"] = model
        env["ANTHROPIC_DEFAULT_SONNET_MODEL"] = model
        env["ANTHROPIC_DEFAULT_OPUS_MODEL"] = model
        env["ANTHROPIC_DEFAULT_HAIKU_MODEL"] = model
        env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
        env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    elif profile == "codex":
        codex_home = _write_codex_config(base, model, token)
        env["CODEX_HOME"] = str(codex_home)
        env["OPENAI_API_KEY"] = token
    elif profile == "opencode":
        opencode_config = _write_opencode_config(base, model, token)
        env["XDG_CONFIG_HOME"] = str(opencode_config.parent.parent)
        env["AFCC_LOCAL_API_KEY"] = token
        env["OPENAI_API_KEY"] = token
    else:
        env["OPENAI_BASE_URL"] = f"{base}/v1"
        env["OPENAI_API_BASE"] = f"{base}/v1"
        env["OPENAI_API_KEY"] = token
        if profile == "anthropic":
            env["ANTHROPIC_BASE_URL"] = base
            env["ANTHROPIC_API_KEY"] = token

    typer.echo(f"Launching {binary} through AFCC at {base} (model={model})")
    try:
        raise typer.Exit(subprocess.call([executable, *args], env=env))
    finally:
        if gateway_process is not None and gateway_process.poll() is None:
            gateway_process.terminate()
            try:
                gateway_process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                gateway_process.kill()


@setup_app.command("puter")
def setup_puter():
    """Configure the Puter OpenAI-compatible provider and store its token securely."""
    cfg = load_config()
    providers_cfg = cfg.setdefault("providers", {})
    provider = providers_cfg.setdefault("puter", {})
    provider.update({
        "kind": "openai",
        "base_url": "https://api.puter.com/puterai/openai/v1",
        "api_key_env": "PUTER_AUTH_TOKEN",
    })

    token = os.getenv("PUTER_AUTH_TOKEN", "").strip()
    token_from_env = bool(token)
    if not token:
        token = typer.prompt(
            "Cole o token pessoal do Puter (https://puter.com/dashboard)",
            hide_input=True,
        ).strip()
        if not token:
            typer.echo("Nenhum token foi informado; configuração cancelada.", err=True)
            raise typer.Exit(1)
        # The config writer enforces mode 0600; environment variables remain preferred.
        provider["api_key"] = token
    else:
        provider.pop("api_key", None)

    model = typer.prompt(
        "Modelo padrão do Puter",
        default="claude-sonnet-5-5",
    ).strip()
    if not model:
        typer.echo("O identificador do modelo não pode ficar vazio.", err=True)
        raise typer.Exit(1)
    provider.setdefault("models", [
        "claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5",
        "claude-sonnet-4-6", "claude-opus-4-5", "claude-haiku-4-5",
        "claude-sonnet-4-5",
    ])
    cfg["default_model"] = f"puter/{model}"
    save_config(cfg)
    typer.echo("Provedor Puter configurado.")
    typer.echo(f"Modelo padrão: {cfg['default_model']}")
    if token_from_env:
        typer.echo("Token será lido de PUTER_AUTH_TOKEN no ambiente/.env.")
    else:
        typer.echo("Token armazenado no arquivo privado de configuração (permissão 0600).")
    typer.echo("A disponibilidade e a cobrança dos modelos dependem da conta Puter.")


@setup_app.command("puter-native")
def setup_puter_native():
    """Install Puter.js and configure its native SDK adapter for Claude Code."""
    npm = shutil.which("npm")
    if not npm:
        typer.echo("npm não foi encontrado. Instale Node.js/npm antes de configurar o Puter nativo.", err=True)
        raise typer.Exit(127)

    cfg = load_config()
    providers_cfg = cfg.setdefault("providers", {})
    provider = providers_cfg.setdefault("puter-native", {})
    existing_puter = providers_cfg.get("puter", {})
    token = (
        os.getenv("PUTER_AUTH_TOKEN", "").strip()
        or provider.get("api_key", "")
        or existing_puter.get("api_key", "")
    )
    token_from_env = bool(os.getenv("PUTER_AUTH_TOKEN", "").strip())
    if not token:
        token = typer.prompt(
            "Cole o token pessoal do Puter (https://puter.com/dashboard)",
            hide_input=True,
        ).strip()
        if not token:
            typer.echo("Nenhum token foi informado; configuração cancelada.", err=True)
            raise typer.Exit(1)

    sdk_home = Path("~/.local/share/afcc/puter").expanduser()
    typer.echo("Instalando @heyputer/puter.js para o adaptador nativo...")
    result = subprocess.run(
        [npm, "install", "--prefix", str(sdk_home), "@heyputer/puter.js"],
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        typer.echo((result.stderr or result.stdout or "Falha ao instalar Puter.js")[-2000:], err=True)
        raise typer.Exit(result.returncode)

    provider.update({
        "kind": "puter_native",
        "api_key_env": "PUTER_AUTH_TOKEN",
        "models": [
            "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5",
            "claude-sonnet-4-6", "claude-opus-4-5", "claude-haiku-4-5",
        ],
    })
    provider.pop("base_url", None)
    if token_from_env:
        provider.pop("api_key", None)
    else:
        provider["api_key"] = token
    cfg["default_model"] = "puter-native/claude-opus-5-5"
    save_config(cfg)
    typer.echo("Puter.js instalado e adaptador nativo configurado.")
    typer.echo(f"Modelo padrão: {cfg['default_model']}")
    typer.echo("O token será lido de PUTER_AUTH_TOKEN ou do arquivo privado AFCC (0600).")
    typer.echo("A disponibilidade e a cobrança continuam sujeitas à conta Puter/User-Pays.")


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


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def claude(ctx: typer.Context):
    """Launch Claude Code using AFCC; it uses provider credentials configured in AFCC."""
    _launch("claude", "claude", list(ctx.args))


@app.command("claude-native", context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def claude_native(ctx: typer.Context):
    """Launch Claude Code with Anthropic's native sign-in/API authentication."""
    executable = shutil.which("claude")
    if not executable:
        typer.echo("'claude' was not found on PATH. Install Claude Code from Anthropic first.", err=True)
        raise typer.Exit(127)
    env = os.environ.copy()
    env.pop("ANTHROPIC_BASE_URL", None)
    env.pop("ANTHROPIC_API_KEY", None)
    typer.echo("Launching official Claude Code. Anthropic authentication is required for this native mode.")
    raise typer.Exit(subprocess.call([executable, *ctx.args], env=env))


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def codex(ctx: typer.Context):
    """Launch Codex with an isolated AFCC Responses API profile."""
    _launch("codex", "codex", list(ctx.args))


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def opencode(ctx: typer.Context):
    """Launch OpenCode with an isolated AFCC OpenAI-compatible profile."""
    _launch("opencode", "opencode", list(ctx.args))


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
    """Launch a Cline CLI executable if installed."""
    _launch("cline", "openai", list(ctx.args))


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def run(
    ctx: typer.Context,
    binary: str = typer.Argument(..., help="Installed CLI executable to launch"),
    protocol: str = typer.Option("openai", help="API protocol: openai or anthropic"),
):
    """Launch any installed coding CLI that accepts a compatible endpoint."""
    if protocol not in ("openai", "anthropic"):
        raise typer.BadParameter("protocol must be 'openai' or 'anthropic'")
    _launch(binary, protocol, list(ctx.args))


@app.command()
def providers():
    """List configured providers without revealing API keys."""
    cfg = load_config()
    for name, provider in cfg.get("providers", {}).items():
        env_names = provider.get("api_key_envs") or provider.get("api_key_env")
        if isinstance(env_names, str):
            env_names = [env_names]
        ready = bool(provider.get("api_key_optional") or provider.get("api_key")) or any(os.getenv(key) for key in (env_names or []))
        typer.echo(f"{name:16} kind={provider.get('kind','?'):10} key={'set' if ready else 'missing'}")


@app.command("models")
def models(discover: bool = typer.Option(False, "--discover", help="Discover model IDs from configured provider endpoints and save them.")):
    """List configured models, optionally discovering them from provider APIs."""
    cfg = load_config()
    changed = False
    if discover:
        for name, provider in cfg.get("providers", {}).items():
            env_names = provider.get("api_key_envs") or provider.get("api_key_env")
            if isinstance(env_names, str):
                env_names = [env_names]
            key = next((os.getenv(item) for item in (env_names or []) if os.getenv(item)), "") or provider.get("api_key", "")
            if not key and not provider.get("api_key_optional"):
                continue
            base = provider.get("base_url", "").rstrip("/")
            if not base:
                continue
            headers = (
                {"x-api-key": key, "anthropic-version": provider.get("anthropic_version", "2023-06-01")}
                if provider.get("kind") == "anthropic"
                else {"Authorization": f"Bearer {key or 'afcc-local'}"}
            )
            endpoint = f"{base}/v1/models" if provider.get("kind") == "anthropic" else f"{base}/models"
            try:
                response = httpx.get(endpoint, headers=headers, timeout=12)
                response.raise_for_status()
                found = [item.get("id") for item in response.json().get("data", []) if item.get("id")]
                if found:
                    provider["models"] = found
                    changed = True
                    typer.echo(f"{name}: discovered {len(found)} model(s)")
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                typer.echo(f"{name}: discovery skipped ({exc})", err=True)
    if changed:
        save_config(cfg)
        typer.echo("Discovered model IDs saved to AFCC config.")
    for name, provider in cfg.get("providers", {}).items():
        for model in provider.get("models", []):
            typer.echo(f"{name}/{model}")
