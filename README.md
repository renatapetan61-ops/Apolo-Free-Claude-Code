# Apolo Free Claude Code (AFCC)

An independent, local-first AI coding gateway and CLI launcher. AFCC provides an Anthropic Messages-compatible proxy, OpenAI-compatible routing, multiple providers, ordered fallbacks, model aliases, and launch profiles for coding CLIs.

> **Important:** AFCC does not unlock paid Anthropic models or create free Claude inference. Real Claude models require credentials and billing/entitlements from Anthropic or an officially supported cloud provider. Free inference comes only from providers that explicitly publish free quotas. AFCC never collects Claude.ai OAuth/session cookies, impersonates users, bypasses provider billing, or shares subscription credentials.

AFCC is an independent community project and is not affiliated with or endorsed by Anthropic. Claude and Claude Code are trademarks of Anthropic. The project name is a user-selected repository name; review trademark guidance before distributing a product under that name.

## Features

- Anthropic Messages API: `POST /v1/messages`, token-count compatibility endpoint, model listing, SSE streaming.
- OpenAI Chat Completions API: `POST /v1/chat/completions`.
- Provider adapters: Anthropic-native and OpenAI-compatible providers (NVIDIA NIM, OpenRouter, Google AI Studio OpenAI-compatible endpoint, DeepSeek, Groq, Cerebras, Together, Fireworks, compatible custom endpoints, LM Studio, Ollama).
- Model aliases: default, Opus/Sonnet/Haiku-style aliases can map to any configured model. Alias names do **not** change the underlying model identity.
- Ordered model/provider fallback, bounded retries, timeout handling, and per-provider API keys.
- Local-only admin page and JSON config API.
- CLI launch profiles for Claude Code, Codex, OpenCode, Pi, Aider, Cline (best-effort), and a generic launcher for compatible tools. Each CLI remains its original, unmodified upstream binary.
- Secret values are read from environment variables or a local config file; never commit real keys.

## Reality about “free Claude”

The proxy pattern used by projects such as Free Claude Code is protocol translation and routing: a client sends Anthropic Messages requests to a compatible local gateway; the gateway translates or forwards them to a provider. The returned answer may come from Gemini, a NVIDIA-hosted model, DeepSeek, an OpenRouter free model, or a local model—not Claude.

Actual Claude model inference is available only when the account/provider credential used for the request is entitled to it. AFCC supports direct Anthropic API credentials and supported cloud providers when configured by the user. It does not provide Anthropic API credits.

## Quick start

Requires Python 3.11+.

```bash
git clone https://github.com/renatapetan61-ops/Apolo-Free-Claude-Code.git
cd Apolo-Free-Claude-Code
python -m venv .venv
. .venv/bin/activate
pip install -e .
cp .env.example .env
afcc serve
```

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
