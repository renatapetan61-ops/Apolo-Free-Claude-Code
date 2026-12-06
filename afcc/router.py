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
        # A bare model is accepted only when exactly one provider declares it.
        matches = [
            (name, p) for name, p in cfg.get("providers", {}).items()
            if requested in p.get("models", [])
        ]
        if len(matches) == 1:
            provider_name, provider = matches[0]
            return Route(provider_name, provider, requested)
        raise ValueError(
            f"Model '{requested}' must use provider/model syntax or be declared by one provider"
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
