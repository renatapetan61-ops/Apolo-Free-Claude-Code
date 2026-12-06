from afcc.router import candidate_models, resolve_route


def test_resolve_provider_model():
    cfg = {"providers": {"nim": {"kind": "openai", "models": []}}, "aliases": {}}
    route = resolve_route("nim/meta/llama", cfg)
    assert route.provider_name == "nim"
    assert route.model == "meta/llama"


def test_alias_and_fallback_order():
    cfg = {
        "default_model": "nim/a",
        "fallback_models": ["or/free", "nim/a"],
        "providers": {"nim": {"kind": "openai"}, "or": {"kind": "openai"}},
        "aliases": {"sonnet": "nim/a"},
    }
    assert resolve_route("sonnet", cfg).model == "a"
    assert candidate_models(None, cfg) == ["nim/a", "or/free"]


def test_openrouter_free_router_keeps_upstream_namespace():
    cfg = {
        "providers": {"openrouter": {"kind": "openai"}},
        "aliases": {},
    }
    route = resolve_route("openrouter/openrouter/free", cfg)
    assert route.provider_name == "openrouter"
    assert route.model == "openrouter/free"



def test_bare_claude_model_uses_provider_from_default_model():
    cfg = {
        "default_model": "openrouter/openrouter/free",
        "providers": {
            "openrouter": {"kind": "openai", "models": ["openrouter/free"]},
            "anthropic": {"kind": "anthropic", "models": []},
        },
        "aliases": {},
    }
    route = resolve_route("claude-fable-5-2", cfg)
    assert route.provider_name == "openrouter"
    assert route.model == "claude-fable-5-2"


def test_bare_model_exact_provider_declaration_takes_precedence():
    cfg = {
        "default_model": "openrouter/openrouter/free",
        "providers": {
            "openrouter": {"kind": "openai", "models": ["openrouter/free"]},
            "coarena": {"kind": "openai", "models": ["claude-fable-5-2"]},
        },
        "aliases": {},
    }
    route = resolve_route("claude-fable-5-2", cfg)
    assert route.provider_name == "coarena"
    assert route.model == "claude-fable-5-2"
