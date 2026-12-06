from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

DEFAULT_CONFIG: dict[str, Any] = {
    "default_model": "openrouter/openrouter/free",
    "fallback_models": [
        "openrouter/google/gemma-4-31b-it:free",
        "openrouter/nvidia/nemotron-3-ultra-550b-a55b-20260604:free",
    ],
    "request_timeout": 120,
    "max_retries": 1,
    "providers": {
        "openrouter": {
            "kind": "openai",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key_env": "OPENROUTER_API_KEY",
            "responses_api": True,
            "models": ["openrouter/free"],
        },
        "puter": {
            "kind": "openai",
            "base_url": "https://api.puter.com/puterai/openai/v1",
            "api_key_env": "PUTER_AUTH_TOKEN",
            "models": [
                "claude-sonnet-5-5",
                "claude-opus-5-5",
                "claude-haiku-5-5",
                "claude-sonnet-4-6",
                "claude-opus-4-5",
                "claude-haiku-4-5",
                "claude-sonnet-4-5",
            ],
        },
        "puter-native": {
            "kind": "puter_native",
            "api_key_env": "PUTER_AUTH_TOKEN",
            "models": [
                "claude-opus-5-5",
                "claude-sonnet-5-5",
                "claude-haiku-5-5",
                "claude-sonnet-4-6",
                "claude-opus-4-5",
                "claude-haiku-4-5",
            ],
        },
        "anthropic": {
            "kind": "anthropic",
            "base_url": "https://api.anthropic.com",
            "api_key_env": "ANTHROPIC_API_KEY",
            "models": [],
        },
        "nvidia_nim": {
            "kind": "openai",
            "base_url": "https://integrate.api.nvidia.com/v1",
            "api_key_env": "NVIDIA_NIM_API_KEY",
            "models": [],
        },
        "google": {
            "kind": "openai",
            "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
            "api_key_env": "GOOGLE_API_KEY",
            "models": [],
        },
        "deepseek": {
            "kind": "openai",
            "base_url": "https://api.deepseek.com/v1",
            "api_key_env": "DEEPSEEK_API_KEY",
            "models": [],
        },
        "groq": {
            "kind": "openai",
            "base_url": "https://api.groq.com/openai/v1",
            "api_key_env": "GROQ_API_KEY",
            "models": [],
        },
        "mistral": {
            "kind": "openai",
            "base_url": "https://api.mistral.ai/v1",
            "api_key_env": "MISTRAL_API_KEY",
            "models": [],
        },
        "cerebras": {
            "kind": "openai",
            "base_url": "https://api.cerebras.ai/v1",
            "api_key_env": "CEREBRAS_API_KEY",
            "models": [],
        },
        "fireworks": {
            "kind": "openai",
            "base_url": "https://api.fireworks.ai/inference/v1",
            "api_key_env": "FIREWORKS_API_KEY",
            "models": [],
        },
        "together": {
            "kind": "openai",
            "base_url": "https://api.together.xyz/v1",
            "api_key_env": "TOGETHER_API_KEY",
            "models": [],
        },
        "ollama": {
            "kind": "openai",
            "base_url": "http://127.0.0.1:11434/v1",
            "api_key_optional": True,
            "models": [],
        },
        "lm_studio": {
            "kind": "openai",
            "base_url": "http://127.0.0.1:1234/v1",
            "api_key_optional": True,
            "models": [],
        },
    },
    "aliases": {},
}


def config_path() -> Path:
    raw = os.getenv("AFCC_CONFIG", "~/.config/afcc/config.json")
    return Path(raw).expanduser()


def load_config() -> dict[str, Any]:
    load_dotenv(override=False)
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    path = config_path()
    if path.exists():
        user_cfg = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(user_cfg, dict):
            raise ValueError("AFCC config must be a JSON object")
        _deep_merge(cfg, user_cfg)
    if os.getenv("AFCC_DEFAULT_MODEL"):
        cfg["default_model"] = os.environ["AFCC_DEFAULT_MODEL"]
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def _deep_merge(base: dict[str, Any], update: dict[str, Any]) -> None:
    for key, value in update.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value


def public_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """Return safe config metadata; never expose secret values."""
    result = json.loads(json.dumps(cfg))
    for provider in result.get("providers", {}).values():
        env_names = provider.get("api_key_envs") or provider.get("api_key_env")
        if isinstance(env_names, str):
            env_names = [env_names]
        provider["key_configured"] = bool(provider.get("api_key_optional") or provider.get("api_key") or any(os.getenv(name) for name in (env_names or [])))
        provider.pop("api_key", None)
    return result
