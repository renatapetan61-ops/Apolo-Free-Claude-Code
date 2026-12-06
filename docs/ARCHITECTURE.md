# AFCC architecture and protocol notes

## Request lifecycle

1. A coding CLI sends a request to AFCC's local endpoint.
2. AFCC checks the optional local proxy token.
3. The router resolves the requested model or alias to a provider and upstream model ID.
4. The provider adapter forwards Anthropic Messages requests natively or translates Messages/tool/image structures to OpenAI Chat Completions.
5. Responses are normalized back to the protocol expected by the client.
6. If a non-streaming request fails, AFCC tries the configured fallback model list in order. For streaming requests, fallback is possible only before the first upstream event is emitted; after streaming begins, the stream cannot safely be replayed.

## Provider configuration

Each provider entry has:
- `kind`: `anthropic` or `openai`.
- `base_url`: upstream API root.
- `api_key_env`: environment variable containing the user's own key.
- `api_key_optional`: only for local endpoints that explicitly do not require a key.
- `models`: optional list used for discovery.
- `responses_api`: opt in only when the provider supports OpenAI Responses API.

Provider keys are never returned by the admin API. Use a dedicated local config file with restrictive permissions or environment variables.

## Compatibility matrix

| Client/API | AFCC endpoint | Status |
|---|---|---|
| Claude Code | Anthropic Messages | Supported for configured routes; keep official CLI unmodified |
| Pi | Anthropic Messages | Supported through launcher |
| Codex | OpenAI Responses | Pass-through only for providers with `responses_api: true` |
| OpenCode | OpenAI Chat Completions | Supported for OpenAI-compatible providers |
| Aider | OpenAI Chat Completions | Supported for OpenAI-compatible providers |
| Cline | Configure custom OpenAI/Anthropic endpoint in its own settings | Manual setup; launcher is best-effort |
| Generic clients | Anthropic Messages or OpenAI Chat Completions | Depends on the client protocol |

“Supported” means protocol compatibility, not that every provider supports every tool, image, reasoning, or context-window feature. Test the exact model/provider combination before long autonomous runs.

## Why a Claude-looking model alias is not a Claude model

An alias such as `opus` or `sonnet` is only a routing label. The actual model is the upstream ID after alias resolution. If `sonnet` points to `google/gemini-2.5-flash`, the response is Gemini, not Claude. AFCC returns the actual resolved model ID in normalized responses where possible.

## Genuine Anthropic inference

There are two separate modes:

- **Native Claude Code mode:** `afcc claude-native` launches the official, unmodified Claude Code binary directly and removes the AFCC base-URL override. The user completes Anthropic's own sign-in. If Anthropic makes Claude Code available to that account's Free plan, the user receives real Claude model output within the Free plan's limits. This is not an AFCC-provided quota.
- **Gateway mode:** `afcc claude` routes Messages API traffic through AFCC. For real Claude model output, use a credential authorized for the Anthropic API or an officially supported cloud inference provider. The request is billed/limited under that credential owner's agreement. AFCC does not grant free Anthropic quota.

Do not import Claude.ai browser cookies, reuse OAuth subscription tokens, impersonate a subscriber, or route a consumer subscription through a shared gateway. Each user should authenticate using the official supported flow and their own provider credentials.

## Free provider strategy

Free tiers are independent offers from upstream providers. As of the current research, OpenRouter advertises a free tier with 25+ free models and 50 free-model requests/day (20/minute; failed attempts may count). NVIDIA lists serverless free endpoints for selected NIM models. Google AI Studio advertises a Gemini API free tier with lower rate limits. These are upstream offers, not AFCC guarantees. They can have daily/monthly quotas, rate limits, model removals, geographic limits, tool-call restrictions, and changing terms. AFCC's fallback is best-effort; it cannot make an unavailable provider free or guarantee uninterrupted free inference.

Suggested providers to evaluate:
- OpenRouter free model catalog and `openrouter/free`.
- NVIDIA NIM model catalog and its current developer-tier terms.
- Google AI Studio Gemini API free-tier eligibility.
- Provider-specific free tiers from Groq, Cerebras, and other vendors.
- Local Ollama or LM Studio, where compute is supplied by the user's device.

Always verify current model IDs, free-tier eligibility, and acceptable-use terms at the provider's official site.

## Security boundaries

AFCC is a model gateway, not a remote command execution service. Coding tools execute commands in the user's working directory under their own permission model. Bind to loopback by default. If a network bind is required, put AFCC behind an authenticated private network and TLS reverse proxy.
