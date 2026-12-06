# Apolo Free Claude Code (AFCC)

**Current development release: 0.2.0**

An independent, local-first AI coding gateway and CLI launcher. AFCC provides an Anthropic Messages-compatible proxy, OpenAI-compatible routing, multiple providers, ordered fallbacks, model aliases, and launch profiles for coding CLIs.

> **Important:** AFCC does not unlock paid Anthropic models or create free Claude inference. Real Claude models require credentials and billing/entitlements from Anthropic or an officially supported cloud provider. Free inference comes only from providers that explicitly publish free quotas. AFCC never collects Claude.ai OAuth/session cookies, impersonates users, bypasses provider billing, or shares subscription credentials.

AFCC is an independent community project and is not affiliated with or endorsed by Anthropic. Claude and Claude Code are trademarks of Anthropic. The project name is a user-selected repository name; review trademark guidance before distributing a product under that name.

## Features

- Anthropic Messages API: `POST /v1/messages`, token-count compatibility endpoint, model listing, SSE streaming.
- OpenAI Chat Completions API: `POST /v1/chat/completions`.
- Provider adapters: Anthropic-native and OpenAI-compatible providers (NVIDIA NIM, OpenRouter, Google AI Studio OpenAI-compatible endpoint, DeepSeek, Groq, Cerebras, Together, Fireworks, compatible custom endpoints, LM Studio, Ollama).
- Model aliases: default, Opus/Sonnet/Haiku-style aliases can map to any configured model. Alias names do **not** change the underlying model identity. When Claude Code sends a bare model ID (for example, after `/model`), AFCC first checks exact provider declarations and otherwise routes that ID through the provider namespace in `default_model`.
- Ordered model/provider fallback, bounded retries, timeout handling, and per-provider API keys.
- Local-only admin page and JSON config API.
- CLI launch profiles for Claude Code, Codex, OpenCode, Pi, Aider, Cline (best-effort), and a generic launcher for compatible tools. Each CLI remains its original, unmodified upstream binary.
- Installed version display with `afcc --version` or `afcc -v`.
- Friendly gateway landing page at `/`, with links to the admin panel, health endpoint, model list, and API docs.
- Secret values are read from environment variables or a local config file; never commit real keys.

## Reality about “free Claude”

The proxy pattern used by projects such as Free Claude Code is protocol translation and routing: a client sends Anthropic Messages requests to a compatible local gateway; the gateway translates or forwards them to a provider. The returned answer may come from Gemini, a NVIDIA-hosted model, DeepSeek, an OpenRouter free model, or a local model—not Claude.

Actual Claude model inference is available only when the account/provider credential used for the request is entitled to it. AFCC supports direct Anthropic API credentials and supported cloud providers when configured by the user. It does not provide Anthropic API credits.

## Quick start

Requires Python 3.11+.

### One-line installer (Ubuntu/Debian, including Linux inside Termux)

```bash
curl -fsSL https://raw.githubusercontent.com/renatapetan61-ops/Apolo-Free-Claude-Code/main/install.sh | bash
```

The installer clones the official repository, chooses the Ubuntu/Debian **Linux** Python interpreter, creates `.venv-linux`, and installs AFCC. In Termux, run this command **inside Ubuntu/Debian Proot**, not in the Termux host shell.

Manual installation:

```bash
git clone https://github.com/renatapetan61-ops/Apolo-Free-Claude-Code.git
cd Apolo-Free-Claude-Code
/usr/bin/python3 -m venv .venv-linux
. .venv-linux/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
cp .env.example .env
afcc serve
```

Home: http://127.0.0.1:8082  
Admin UI: http://127.0.0.1:8082/admin  
Health: http://127.0.0.1:8082/health  
Models: http://127.0.0.1:8082/v1/models

## Configure providers

Set provider credentials in the environment (or in your private `~/.config/afcc/config.json`).

### Example: OpenRouter free models

```bash
export OPENROUTER_API_KEY="your-own-key"
export AFCC_CONFIG="$HOME/.config/afcc/config.json"
```

Create the config file:

```json
{
  "default_model": "openrouter/openrouter/free",
  "fallback_models": ["openrouter/nvidia/nemotron-3-ultra-550b-a55b-20260604:free", "openrouter/google/gemma-4-31b-it:free"],
  "providers": {
    "openrouter": {
      "kind": "openai",
      "base_url": "https://openrouter.ai/api/v1",
      "api_key_env": "OPENROUTER_API_KEY",
      "models": ["openrouter/free", "nvidia/nemotron-3-ultra-550b-a55b-20260604:free", "google/gemma-4-31b-it:free"]
    },
    "anthropic": {
      "kind": "anthropic",
      "base_url": "https://api.anthropic.com",
      "api_key_env": "ANTHROPIC_API_KEY",
      "models": ["claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]
    }
  },
  "aliases": {
    "fable": "anthropic/claude-fable-5-2",
    "opus": "anthropic/claude-opus-5-5",
    "sonnet": "anthropic/claude-sonnet-5-5",
    "haiku": "anthropic/claude-haiku-5-5"
  }
}
```

Model IDs and free-tier availability change. Confirm the exact model ID and terms in the provider dashboard. OpenRouter currently advertises 25+ free models and a free-tier allowance of 50 requests/day (20/minute); failed attempts can count toward the cap. Its `openrouter/free` router selects an eligible free model dynamically. NVIDIA currently lists serverless free endpoints for selected NIM models, and Google AI Studio offers a limited Gemini API free tier. These quotas are controlled by the upstream providers and can change.

### Puter (Claude and other models)

Puter exposes an OpenAI-compatible endpoint. Add your personal token from
[puter.com/dashboard](https://puter.com/dashboard) to your private `.env`:

```bash
PUTER_AUTH_TOKEN="your-personal-puter-token"
```

Or run the interactive setup (the token is hidden while typing and stored in the
private AFCC config with file permissions `0600`):

```bash
afcc setup puter
```

The built-in provider uses `https://api.puter.com/puterai/openai/v1` and accepts
provider-qualified or bare custom model IDs. Example model IDs include
`claude-sonnet-5-5`, `claude-opus-5-5`, `claude-haiku-5-5`,
`claude-sonnet-4-6`, `claude-opus-4-5`, `claude-haiku-4-5`, and
`claude-sonnet-4-5`. The Puter model catalog may change; use the exact ID shown
by Puter. AFCC forwards OpenAI-compatible streaming and translates Anthropic
tool calls/results for Claude Code.

**Billing note:** Puter's Claude page describes a User-Pays model. A Puter token
does not itself guarantee unlimited or permanently free inference; usage,
allowances, and charges depend on the Puter account and its current terms.
Check the account dashboard before running long coding-agent sessions.

#### Native Puter.js adapter (recommended for Claude models)

The OpenAI-compatible bridge cannot reproduce Anthropic-only signed thinking blocks and
some beta features. For Claude Code sessions that need native Claude reasoning metadata,
use the Puter.js SDK adapter instead:

```bash
afcc setup puter-native
```

This installs `@heyputer/puter.js` under `~/.local/share/afcc/puter`, configures the
`puter-native` provider, and selects `claude-opus-5-5` as the default model. The adapter
uses Puter's native `puter.ai.chat()` API with normalization, tool calling, thinking
controls, signed reasoning-detail round trips, streaming text/tool events, and upstream
usage/error reporting. It does not execute tools itself; Claude Code remains responsible
for executing its own tools. Puter's model access, quota, and User-Pays billing still apply.

Use `afcc setup puter` for the existing OpenAI-compatible endpoint, or
`afcc setup puter-native` for the native SDK route.

**Claude Code compatibility:** AFCC exposes the Anthropic Messages routes Claude Code expects,
including token counting, non-streaming messages, SSE message events, tool calls/results,
finish-reason translation, usage reporting, and the `anthropic-version` / `anthropic-beta`
headers when forwarding to a native Anthropic-compatible provider. For OpenAI-compatible
providers such as the Puter preset, AFCC translates text, supported image inputs, tool calls,
and tool-argument JSON deltas. Anthropic-only features that have no OpenAI equivalent
(such as signed thinking blocks, Anthropic prompt-cache controls, and server-side Anthropic
tools/citations) cannot be faithfully synthesized by this bridge. Use a provider configured
with `kind: "anthropic"` when those features are required. The upstream provider must also
actually expose the requested model; listing a model ID in AFCC does not grant access.

```json
{
  "default_model": "puter/claude-sonnet-5-5"
}
```

### NVIDIA NIM

```json
{
  "default_model": "nvidia_nim/meta/llama-3.3-70b-instruct",
  "providers": {
    "nvidia_nim": {
      "kind": "openai",
      "base_url": "https://integrate.api.nvidia.com/v1",
      "api_key_env": "NVIDIA_NIM_API_KEY"
    }
  }
}
```

### Google AI Studio

```json
{
  "default_model": "google/gemini-2.5-flash",
  "providers": {
    "google": {
      "kind": "openai",
      "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
      "api_key_env": "GOOGLE_API_KEY"
    }
  }
}
```

### Direct Anthropic (real Claude models)

```bash
export ANTHROPIC_API_KEY="your-own-Anthropic-API-key"
```

Configure provider `anthropic` with kind `anthropic` and base URL `https://api.anthropic.com`. Current example API model IDs are `claude-fable-5-2`, `claude-opus-5-5`, `claude-sonnet-5-5`, and `claude-haiku-5-5`; check Anthropic's model catalog for changes. Requests are billed/limited under that key owner's Anthropic agreement. For Bedrock or Vertex, configure a provider endpoint/credential according to that provider's official instructions; this initial release does not pretend those credentials are interchangeable with an Anthropic API key.

## CLI version

Show the version of the AFCC package installed in the active Python environment:

```bash
afcc --version
afcc -v
```

## Launch coding CLIs

Start the proxy, then in another terminal:

```bash
afcc claude       # launches installed claude binary using AFCC endpoint
afcc claude-native # launches official Claude Code directly with your own Anthropic login
afcc codex        # launches codex with OpenAI-compatible endpoint
afcc opencode     # launches opencode with OpenAI-compatible endpoint
afcc cline        # best-effort launcher for a locally installed Cline CLI
afcc pi           # launches Pi with Anthropic-compatible endpoint
afcc aider        # launches Aider with OpenAI-compatible endpoint\nafcc run --protocol anthropic my-agent-cli # generic Anthropic-compatible CLI
```

AFCC never installs or modifies Claude Code itself. Use your own supported authentication/credential. For actual Claude models under a Claude Free/Pro/Max/etc. entitlement, use `afcc claude-native`. It launches the unmodified official CLI directly and leaves Anthropic's own sign-in flow in control. Access and model choice are limited to what Anthropic grants that account; AFCC does not make paid models free. Do not route consumer subscription OAuth through the AFCC proxy.

## More provider presets

The built-in catalog also includes Groq, Mistral, Cerebras, Fireworks, Together, Ollama, and LM Studio. Set the corresponding API key environment variable for hosted services. Ollama and LM Studio are configured as local, no-key endpoints by default. For Codex, use a provider that explicitly supports the Responses API (the OpenRouter preset is enabled for this route).

## Environment variables

- `AFCC_HOST` (default `127.0.0.1`)
- `AFCC_PORT` (default `8082`)
- `AFCC_CONFIG` (default `~/.config/afcc/config.json`)
- `AFCC_PROXY_TOKEN` (optional local client token; do not expose the proxy publicly without authentication)
- `AFCC_DEFAULT_MODEL`
- Provider key variables such as `ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY`, `NVIDIA_NIM_API_KEY`, `GOOGLE_API_KEY`, `DEEPSEEK_API_KEY`

## API

- `POST /v1/messages` — Anthropic Messages compatible; OpenAI chat providers are translated to Anthropic response/SSE format.
- `POST /v1/messages/count_tokens` — conservative token estimate for clients that call the count endpoint.
- `GET /v1/models` — configured model aliases and model IDs.
- `POST /v1/chat/completions` — OpenAI Chat Completions compatible.
- `POST /v1/responses` — OpenAI Responses API pass-through for providers explicitly configured with `responses_api: true`.
- `POST /admin/api/providers/test` — local provider connectivity check.
- `GET /health` — health and selected default model.
- `GET /admin` — local admin UI.
- `GET/PUT /admin/api/config` — read/update non-secret configuration. Secrets remain in environment variables.

## Security

- Default bind is loopback only. Do not bind to `0.0.0.0` on an untrusted network.
- Never place provider keys in source control, issue comments, screenshots, or logs.
- Set `AFCC_PROXY_TOKEN` if multiple local processes/users can reach the proxy.
- The admin API is loopback-only and does not return secret values.
- Tool execution and autonomous file editing belong to the coding CLI (Claude Code, Codex, OpenCode, etc.); AFCC is the model gateway, not the coding agent or a remote shell service. Any other CLI can use `afcc run` if it accepts one of AFCC's supported API protocols.

## Development

```bash
pip install -e ".[dev]"
pytest -q
```

## License

MIT. See [LICENSE](LICENSE).


## AFCC 0.2.0

### Automatic CLI gateway and authentication behavior

`afcc claude`, `afcc codex`, and `afcc opencode` start the local gateway automatically if it is not already running. They inject an AFCC endpoint and a local gateway token into the child process. Codex and OpenCode receive isolated AFCC client configurations under `~/.config/afcc/clients/`; the user's existing CLI configuration is not overwritten.

- `afcc claude`: uses the local AFCC Anthropic-compatible endpoint and supplies the local gateway credential through `ANTHROPIC_AUTH_TOKEN` (Bearer authentication). It clears inherited Anthropic API/OAuth credentials so they cannot redirect the session to the native login flow. The Claude Code CLI's built-in authentication methods remain available outside this wrapper. The provider selected by AFCC still needs a valid provider credential.
- `afcc codex`: uses the AFCC OpenAI Responses API profile. The selected upstream provider must have `responses_api: true`.
- `afcc opencode`: uses an isolated OpenAI-compatible AFCC profile.
- `afcc claude-native`: intentionally launches the official Claude Code without AFCC. Anthropic's own login/API authentication is required in this mode.

AFCC cannot bypass a provider's login, API key, subscription, billing, quota, or entitlement requirements. A local placeholder token authenticates only to the local AFCC gateway; it is **not** an upstream provider API key and does not grant free inference.

### Update commands

Run these from the installed AFCC virtual environment:

```bash
afcc --list-updates
afcc --update
```

`--list-updates` fetches the official repository's `main` branch and prints the available commits. `--update` performs a fast-forward-only update from the official `main` branch and reinstalls the package using the active Python interpreter. Self-update is available for a Git checkout installed from the official repository; it refuses a different Git remote or a non-`main` branch.

### Provider key rotation

A provider can have one key or several. Use `api_key_env` for a single key, or `api_key_envs` for a list of environment-variable names. AFCC rotates through the non-empty keys round-robin for outgoing provider requests. Example:

```json
{
  "providers": {
    "openrouter": {
      "kind": "openai",
      "base_url": "https://openrouter.ai/api/v1",
      "api_key_envs": ["OPENROUTER_API_KEY_1", "OPENROUTER_API_KEY_2"],
      "models": ["openrouter/free"]
    }
  }
}
```

Set both secrets in your private shell environment or `.env`. Never place real keys in the JSON config or commit them.

### Intelligent fallback

AFCC keeps the requested/default model first, then tries the configured `fallback_models` in order. It now distinguishes upstream availability/authentication/model errors from invalid client requests: transient failures, quota/rate limits, missing upstream credentials, and unavailable models can move to the next route; malformed client requests are returned instead of being retried against every provider. Streaming fallback stops after response bytes have been sent, because changing providers mid-stream would corrupt the response.

### Automatic model discovery

```bash
afcc models
afcc models --discover
```

The discovery command queries configured provider `/models` endpoints for which credentials are available, saves discovered model IDs into the private AFCC config, and lists the result. The local admin API also exposes `GET /admin/api/providers/models?provider=PROVIDER_ID`.

## Troubleshooting: Termux, Ubuntu Proot, Android ARM64

The most important rule is to use the Ubuntu/Debian **glibc Linux Python**, not the Python executable from the Termux host.

### Symptom: pip cannot find pydantic-core or watchfiles

If diagnostics show values like:

```text
sys.platform: android
android-24-arm64_v8a
cp314-cp314-android_24_arm64_v8a
```

then the active interpreter is the Android/Termux Python. PyPI's ordinary `manylinux` wheels are built for glibc Linux and do not match Android wheel tags. A command such as `pip install --only-binary=:all:` therefore cannot find a compatible wheel. It may show an old placeholder version such as `pydantic-core 0.0.1`; do not install that placeholder as a substitute for the real Pydantic Rust extension.

### Symptom: Rust build fails with missing Android libraries

Errors such as:

```text
/usr/bin/ld: cannot find -llog
/usr/bin/ld: cannot find -lunwind
```

mean the build is mixing the Android Rust/Clang toolchain with the Debian/Ubuntu linker. Repeatedly retrying the build does not fix that mismatch.

### Recommended fix: create a Linux virtual environment

Inside Ubuntu/Debian Proot, verify the interpreter:

```bash
/usr/bin/python3 -c "import sys,platform; print(sys.version); print(sys.platform); print(platform.machine())"
```

Expected: Python 3.11 or newer, `linux`, and `aarch64` on an ARM64 phone. Then install using:

```bash
cd ~/Apolo-Free-Claude-Code
/usr/bin/python3 -m venv .venv-linux
source .venv-linux/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
```

If venv creation reports that `ensurepip` or `venv` is unavailable, install the Ubuntu/Debian package:

```bash
apt-get update
apt-get install -y python3-venv
```

Do not activate the Android Python environment `.venv` after creating `.venv-linux`. Check the selected interpreter with:

```bash
which python
python -c "import sys,platform; print(sys.executable); print(sys.platform); print(platform.machine())"
python -m pip debug --verbose | head -45
```

### Verify the installation

```bash
afcc --help
python -c "import pydantic,fastapi,uvicorn,httpx; print('AFCC dependencies OK')"
afcc providers
afcc models
```

The local gateway defaults to `127.0.0.1:8082`. Start it manually with `afcc serve`, or let `afcc claude`, `afcc codex`, or `afcc opencode` start it on demand. Opening `http://127.0.0.1:8082/` displays the AFCC home page; `/admin`, `/health`, `/v1/models`, and `/docs` link to the main interfaces. The root page is not an API endpoint; use `/health` to check the gateway status.
