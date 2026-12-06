from __future__ import annotations

from fastapi.testclient import TestClient

from afcc import server


def test_v1_models_includes_live_provider_catalog(monkeypatch):
    monkeypatch.delenv("AFCC_PROXY_TOKEN", raising=False)
    monkeypatch.setattr(server, "load_config", lambda: {
        "default_model": "openrouter/openrouter/free",
        "fallback_models": ["nvidia_nim/nvidia/model-free"],
        "providers": {
            "openrouter": {"models": ["openrouter/free"]},
            "nvidia_nim": {"models": []},
        },
        "aliases": {"fast": "openrouter/openrouter/free"},
    })

    async def fake_discovery(cfg):
        return {
            "openrouter": ["google/gemma-free", "openrouter/free"],
            "nvidia_nim": ["nvidia/nemotron-free"],
        }

    monkeypatch.setattr(server, "discover_provider_models", fake_discovery)
    response = TestClient(server.app).get("/v1/models")

    assert response.status_code == 200
    ids = {item["id"] for item in response.json()["data"]}
    assert "openrouter/google/gemma-free" in ids
    assert "nvidia_nim/nvidia/nemotron-free" in ids
    assert "openrouter/openrouter/free" in ids
    assert "fast" in ids
    assert "nvidia_nim/nvidia/model-free" in ids
