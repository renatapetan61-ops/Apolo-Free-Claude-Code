from afcc.providers import ProviderError, _api_key
from afcc.router import Route
from afcc.server import _should_fallback


def test_provider_keys_rotate_round_robin(monkeypatch):
    monkeypatch.setattr("afcc.providers._key_counters", {})
    monkeypatch.setenv("AFCC_ROTATE_TEST_KEY_1", "key-one")
    monkeypatch.setenv("AFCC_ROTATE_TEST_KEY_2", "key-two")
    route = Route(
        "rotating",
        {
            "kind": "openai",
            "api_key_envs": ["AFCC_ROTATE_TEST_KEY_1", "AFCC_ROTATE_TEST_KEY_2"],
        },
        "model",
    )
    values = [_api_key(route) for _ in range(4)]
    assert values == ["key-one", "key-two", "key-one", "key-two"]


def test_provider_key_rotation_skips_empty_keys(monkeypatch):
    monkeypatch.delenv("AFCC_ROTATE_EMPTY_KEY", raising=False)
    monkeypatch.setenv("AFCC_ROTATE_PRESENT_KEY", "present")
    route = Route(
        "rotating",
        {"api_key_envs": ["AFCC_ROTATE_EMPTY_KEY", "AFCC_ROTATE_PRESENT_KEY"]},
        "model",
    )
    assert _api_key(route) == "present"


def test_fallback_only_for_upstream_or_transport_failures():
    assert _should_fallback(ProviderError("rate limited", 429))
    assert _should_fallback(ProviderError("upstream unavailable", 503))
    assert not _should_fallback(ProviderError("malformed request", 400))
    assert not _should_fallback(ValueError("unknown local model route"))
