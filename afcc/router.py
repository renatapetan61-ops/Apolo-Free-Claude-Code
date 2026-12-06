from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class Route:
    provider_name: str
    provider: dict[str, Any]
    model: str


def resolve_route(model: str | None, cfg: dict[str, Any]) -> Route:
    requested = model or cfg.get("default_model", "")
    aliases = cfg.get("aliases", {})
    requested = aliases.get(requested, requested)
    if "/" not in requested:
        # Prefer an exact declaration so ambiguous model IDs are never guessed.
        matches = [
            (name, p) for name, p in cfg.get("providers", {}).items()
            if requested in p.get("models", [])
        ]
        if len(matches) == 1:
            provider_name, provider = matches[0]
            return Route(provider_name, provider, requested)

        # Claude Code's /model command can send a bare model ID even when
        # AFCC was launched with a provider-qualified default model. In that
        # case, keep the selected model ID and inherit only the provider
        # namespace from default_model (e.g. "openrouter/free" -> provider
        # "openrouter", requested "claude-fable-5-2" -> upstream model ID
        # "claude-fable-5-2"). The upstream provider remains responsible for
        # validating whether that model actually exists and is accessible.
        default_model = aliases.get(cfg.get("default_model", ""), cfg.get("default_model", ""))
        if isinstance(default_model, str) and "/" in default_model:
            default_provider = default_model.split("/", 1)[0]
            provider = cfg.get("providers", {}).get(default_provider)
            if provider:
                return Route(default_provider, provider, requested)

        raise ValueError(
            f"Model '{requested}' must use provider/model syntax, be declared by one provider, "
            "or have a provider-qualified default_model configured"
        )
    provider_name, model_id = requested.split("/", 1)
    provider = cfg.get("providers", {}).get(provider_name)
    if not provider:
        raise ValueError(f"Unknown provider '{provider_name}' in model '{requested}'")
    return Route(provider_name, provider, model_id)


def candidate_models(requested: str | None, cfg: dict[str, Any]) -> list[str]:
    first = requested or cfg.get("default_model")
    candidates = [first] if first else []
    candidates.extend(cfg.get("fallback_models", []))
    # Keep order while removing duplicates.
    return list(dict.fromkeys(x for x in candidates if x))
