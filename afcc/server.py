from __future__ import annotations

import asyncio
import hmac
import json
import os

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from starlette.responses import Response

from .config import load_config, public_config, save_config
from .providers import (
    ProviderError,
    _api_key,
    request_anthropic,
    request_openai,
    stream_anthropic,
    stream_openai_as_anthropic,
)
from .puter_native import request_puter_native, stream_puter_native
from .router import Route, candidate_models, resolve_route

app = FastAPI(title="Apolo Free Claude Code", version="0.2.0")


def _authorized(authorization: str | None, x_api_key: str | None) -> bool:
    expected = os.getenv("AFCC_PROXY_TOKEN")
    if not expected:
        return True
    supplied = (x_api_key or "").strip()
    if authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:].strip()
    return bool(supplied) and hmac.compare_digest(supplied, expected)


def _auth_or_401(authorization: str | None, x_api_key: str | None) -> None:
    if not _authorized(authorization, x_api_key):
        raise HTTPException(401, "Invalid AFCC proxy token")


def _should_fallback(exc: Exception) -> bool:
    """Retry another configured route only for provider/transport failures."""
    if isinstance(exc, ProviderError):
        return exc.status_code in (401, 403, 404, 408, 409, 413, 422, 429) or exc.status_code >= 500
    return isinstance(exc, (httpx.HTTPError, OSError))


def _estimate_tokens(value: object) -> int:
    # Intentionally conservative approximation; this is not Anthropic's tokenizer.
    text = json.dumps(value, ensure_ascii=False)
    return max(1, (len(text) + 3) // 4)


async def _call_with_retry(handler, route, body, cfg):
    retries = max(0, min(int(cfg.get("max_retries", 1)), 5))
    timeout = float(cfg.get("request_timeout", 120))
    for attempt in range(retries + 1):
        try:
            return await handler(route, body, timeout)
        except ProviderError as exc:
            retryable = exc.status_code in (408, 429, 500, 502, 503, 504)
            if not retryable or attempt >= retries:
                raise
            await asyncio.sleep(min(0.5 * (2 ** attempt), 3))
        except httpx.HTTPError:
            if attempt >= retries:
                raise
            await asyncio.sleep(min(0.5 * (2 ** attempt), 3))
    raise RuntimeError("Provider retry loop ended unexpectedly")


@app.get("/", response_class=HTMLResponse)
async def home():
    """Friendly landing page for the local AFCC gateway."""
    return HTMLResponse(
        """<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Apolo Free Claude Code</title>
  <style>
    :root { color-scheme: dark; font-family: system-ui, sans-serif; }
    body { margin: 0; min-height: 100vh; display: grid; place-items: center; background: #10131b; color: #edf0f7; }
    main { width: min(680px, calc(100% - 40px)); padding: 32px; box-sizing: border-box; border: 1px solid #303849; border-radius: 20px; background: #191f2b; }
    h1 { margin-top: 0; font-size: 1.7rem; }
    p { color: #b7c0d0; line-height: 1.6; }
    .status { display: inline-flex; align-items: center; gap: 8px; color: #8ee0ae; font-weight: 650; }
    .dot { width: 9px; height: 9px; border-radius: 50%; background: #45c879; }
    nav { display: grid; gap: 10px; margin-top: 24px; }
    a { display: block; padding: 13px 16px; border: 1px solid #3a465b; border-radius: 10px; color: #dce7ff; text-decoration: none; }
    a:hover { background: #252f40; }
    small { display: block; margin-top: 22px; color: #8995a8; }
  </style>
</head>
<body>
  <main>
    <div class="status"><span class="dot"></span> Gateway ativo</div>
    <h1>Apolo Free Claude Code</h1>
    <p>O gateway local está em execução. Escolha um recurso:</p>
    <nav>
      <a href="/admin">Painel administrativo</a>
      <a href="/health">Status e saúde do gateway (JSON)</a>
      <a href="/v1/models">Modelos disponíveis (JSON)</a>
      <a href="/docs">Documentação interativa da API</a>
    </nav>
    <small>AFCC 0.2.0 · Acesso local em 127.0.0.1</small>
  </main>
</body>
</html>"""
    )


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    """Return an empty favicon response instead of logging a noisy 404."""
    return Response(status_code=204)


@app.get("/health")
async def health():
    cfg = load_config()
    return {"status": "ok", "name": "Apolo Free Claude Code", "default_model": cfg.get("default_model")}


@app.get("/v1/models")
async def models(authorization: str | None = Header(default=None), x_api_key: str | None = Header(default=None)):
    _auth_or_401(authorization, x_api_key)
    cfg = load_config()
    ids: set[str] = set()
    for provider_name, provider in cfg.get("providers", {}).items():
        for model_id in provider.get("models", []):
            ids.add(f"{provider_name}/{model_id}")
    ids.update(cfg.get("aliases", {}).keys())
    ids.update(cfg.get("fallback_models", []))
    if cfg.get("default_model"):
        ids.add(cfg["default_model"])
    return {"data": [{"id": item, "type": "model", "display_name": item} for item in sorted(ids)], "has_more": False}


@app.post("/v1/messages/count_tokens")
async def count_tokens(request: Request, authorization: str | None = Header(default=None), x_api_key: str | None = Header(default=None)):
    _auth_or_401(authorization, x_api_key)
    body = await request.json()
    return {"input_tokens": _estimate_tokens(body)}


@app.post("/v1/messages")
async def messages(request: Request, authorization: str | None = Header(default=None), x_api_key: str | None = Header(default=None)):
    _auth_or_401(authorization, x_api_key)
    body = await request.json()
    # Preserve protocol negotiation headers for direct Anthropic-compatible routes.
    # Credentials and hop-by-hop headers are deliberately excluded.
    body["_afcc_forward_headers"] = {
        name.lower(): value
        for name, value in request.headers.items()
        if name.lower() in {"anthropic-version", "anthropic-beta"}
    }
    cfg = load_config()
    errors: list[str] = []
    timeout = float(cfg.get("request_timeout", 120))
    candidates = candidate_models(body.get("model"), cfg)
    if body.get("stream"):
        async def stream_with_fallback():
            for candidate in candidates:
                started = False
                try:
                    route = resolve_route(candidate, cfg)
                    kind = route.provider.get("kind")
                    if kind == "anthropic":
                        stream = stream_anthropic(route, body, timeout)
                    elif kind == "puter_native":
                        stream = stream_puter_native(route, body, timeout)
                    else:
                        stream = stream_openai_as_anthropic(route, body, timeout)
                    async for chunk in stream:
                        started = True
                        yield chunk
                    return
                except (ProviderError, ValueError, OSError, httpx.HTTPError) as exc:
                    errors.append(f"{candidate}: {exc}")
                    if not _should_fallback(exc):
                        yield "event: error\ndata: " + json.dumps({"type":"error","error":{"type":"invalid_request_error","message":str(exc)}}) + "\n\n"
                        return
                    if started:
                        yield "event: error\ndata: " + json.dumps({"type":"error","error":{"type":"upstream_error","message":str(exc)}}) + "\n\n"
                        return
            yield "event: error\ndata: " + json.dumps({"type":"error","error":{"type":"upstream_error","message":"All routes failed: " + " | ".join(errors)}}) + "\n\n"
        return StreamingResponse(stream_with_fallback(), media_type="text/event-stream")
    for candidate in candidates:
        try:
            route = resolve_route(candidate, cfg)
            kind = route.provider.get("kind")
            if kind == "anthropic":
                return await _call_with_retry(request_anthropic, route, body, cfg)
            if kind == "puter_native":
                return await _call_with_retry(request_puter_native, route, body, cfg)
            return await _call_with_retry(request_openai, route, body, cfg)
        except (ProviderError, ValueError, httpx.HTTPError) as exc:
            errors.append(f"{candidate}: {exc}")
            if not _should_fallback(exc):
                raise HTTPException(400, str(exc)) from exc
    raise HTTPException(502, "All AFCC model routes failed: " + " | ".join(errors))


@app.post("/v1/chat/completions")
async def chat_completions(request: Request, authorization: str | None = Header(default=None), x_api_key: str | None = Header(default=None)):
    _auth_or_401(authorization, x_api_key)
    body = await request.json()
    cfg = load_config()
    errors: list[str] = []
    for candidate in candidate_models(body.get("model"), cfg):
        try:
            route = resolve_route(candidate, cfg)
            if route.provider.get("kind") != "openai":
                raise ProviderError("OpenAI Chat Completions currently requires an OpenAI-compatible provider", 400)
            # Use the provider-native chat endpoint; this route is primarily for Codex/OpenAI-compatible clients.
            key = _api_key(route)
            base = route.provider.get("base_url", "").rstrip("/")
            payload = dict(body)
            payload["model"] = route.model
            headers = {"Authorization": f"Bearer {key}", "content-type": "application/json"}
            if body.get("stream"):
                async def relay(base=base, headers=headers, payload=payload):
                    async with httpx.AsyncClient(timeout=float(cfg.get("request_timeout", 120))) as client, client.stream(
                        "POST", f"{base}/chat/completions", headers=headers, json=payload
                    ) as upstream:
                        if upstream.is_error:
                            detail = (await upstream.aread()).decode("utf-8", "replace")
                            yield "data: " + json.dumps({"error": {"message": detail[:500], "type": "upstream_error"}}) + "\n\n"
                            return
                        async for chunk in upstream.aiter_bytes():
                            yield chunk
                return StreamingResponse(relay(), media_type="text/event-stream")
            async with httpx.AsyncClient(timeout=float(cfg.get("request_timeout", 120))) as client:
                response = await client.post(f"{base}/chat/completions", headers=headers, json=payload)
            if response.is_error:
                raise ProviderError(f"{route.provider_name}: {response.status_code} {response.text[:500]}", response.status_code)
            return JSONResponse(response.json())
        except (ProviderError, ValueError, httpx.HTTPError) as exc:
            errors.append(f"{candidate}: {exc}")
            if not _should_fallback(exc):
                raise HTTPException(400, str(exc)) from exc
    raise HTTPException(502, "All AFCC model routes failed: " + " | ".join(errors))


@app.get("/admin", response_class=HTMLResponse)
async def admin():
    return HTMLResponse("""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AFCC Admin</title>
<style>body{font:16px system-ui;max-width:900px;margin:40px auto;padding:0 18px;background:#10131a;color:#e8edf5}pre,textarea{background:#1b2230;color:#dce7f7;padding:14px;border-radius:8px;width:100%;box-sizing:border-box}button{padding:10px 16px;border:0;border-radius:8px;background:#8b9cff;color:#111;font-weight:700}small{color:#9aa8bd}</style>
<h1>Apolo Free Claude Code</h1><p>Local provider gateway · <small>Secrets are never displayed by this page.</small></p>
<p id="status">Loading configuration…</p><textarea id="cfg" rows="26" spellcheck="false"></textarea><p><button onclick="save()">Save configuration</button> <button onclick="load()">Reload</button></p>
<h2>Test and discover a provider</h2><p><input id="provider" placeholder="provider id (e.g. openrouter)"><input id="model" placeholder="model ID (optional)"><button onclick="testProvider()">Test provider</button> <button onclick="discoverModels()">Discover models</button></p><pre id="result"></pre>
<script>
async function load(){let r=await fetch('/admin/api/config');let j=await r.json();document.querySelector('#cfg').value=JSON.stringify(j,null,2);document.querySelector('#status').textContent='Configuration loaded. API keys must be set in environment variables.'}
async function save(){try{let body=JSON.parse(document.querySelector('#cfg').value);let r=await fetch('/admin/api/config',{method:'PUT',headers:{'content-type':'application/json'},body:JSON.stringify(body)});document.querySelector('#result').textContent=JSON.stringify(await r.json(),null,2)}catch(e){document.querySelector('#result').textContent=String(e)}}
async function testProvider(){try{let r=await fetch('/admin/api/providers/test',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({provider:document.querySelector('#provider').value,model:document.querySelector('#model').value||undefined})});document.querySelector('#result').textContent=JSON.stringify(await r.json(),null,2)}catch(e){document.querySelector('#result').textContent=String(e)}}
async function discoverModels(){try{let p=encodeURIComponent(document.querySelector('#provider').value);let r=await fetch('/admin/api/providers/models?provider='+p);document.querySelector('#result').textContent=JSON.stringify(await r.json(),null,2)}catch(e){document.querySelector('#result').textContent=String(e)}}
load();
</script></html>""")


@app.get("/admin/api/config")
async def get_admin_config(request: Request):
    if request.client and request.client.host not in ("127.0.0.1", "::1", "testclient"):
        raise HTTPException(403, "Admin API is loopback-only")
    return public_config(load_config())


@app.put("/admin/api/config")
async def put_admin_config(request: Request):
    if request.client and request.client.host not in ("127.0.0.1", "::1", "testclient"):
        raise HTTPException(403, "Admin API is loopback-only")
    cfg = await request.json()
    if not isinstance(cfg, dict) or not isinstance(cfg.get("providers", {}), dict):
        raise HTTPException(400, "Invalid configuration object")
    save_config(cfg)
    return {"saved": True, "config": public_config(load_config())}


@app.post("/v1/responses")
async def responses(request: Request, authorization: str | None = Header(default=None), x_api_key: str | None = Header(default=None)):
    """OpenAI Responses API pass-through for providers that explicitly support it (e.g. OpenRouter)."""
    _auth_or_401(authorization, x_api_key)
    body = await request.json()
    cfg = load_config()
    errors: list[str] = []
    candidates = candidate_models(body.get("model"), cfg)
    if body.get("stream"):
        async def relay_responses():
            failures: list[str] = []
            for candidate in candidates:
                started = False
                try:
                    route = resolve_route(candidate, cfg)
                    if route.provider.get("kind") != "openai" or not route.provider.get("responses_api"):
                        raise ProviderError(
                            f"{route.provider_name} is not configured for the OpenAI Responses API", 400
                        )
                    key = _api_key(route)
                    base = route.provider.get("base_url", "").rstrip("/")
                    payload = dict(body)
                    payload["model"] = route.model
                    headers = {"Authorization": f"Bearer {key}", "content-type": "application/json"}
                    async with httpx.AsyncClient(timeout=float(cfg.get("request_timeout", 120))) as client, client.stream(
                        "POST", f"{base}/responses", headers=headers, json=payload
                    ) as upstream:
                        if upstream.is_error:
                            detail = (await upstream.aread()).decode("utf-8", "replace")
                            raise ProviderError(
                                f"{route.provider_name}: {upstream.status_code} {detail[:600]}",
                                upstream.status_code,
                            )
                        async for chunk in upstream.aiter_bytes():
                            started = True
                            yield chunk
                    return
                except (ProviderError, ValueError, httpx.HTTPError) as exc:
                    failures.append(f"{candidate}: {exc}")
                    if started or not _should_fallback(exc):
                        yield "event: error\ndata: " + json.dumps(
                            {"error": {"type": "upstream_error", "message": str(exc)}}
                        ) + "\n\n"
                        return
            yield "event: error\ndata: " + json.dumps(
                {"error": {"type": "upstream_error", "message": "All routes failed: " + " | ".join(failures)}}
            ) + "\n\n"
        return StreamingResponse(relay_responses(), media_type="text/event-stream")

    for candidate in candidates:
        try:
            route = resolve_route(candidate, cfg)
            if route.provider.get("kind") != "openai" or not route.provider.get("responses_api"):
                raise ProviderError(f"{route.provider_name} is not configured for the OpenAI Responses API", 400)
            key = _api_key(route)
            base = route.provider.get("base_url", "").rstrip("/")
            payload = dict(body)
            payload["model"] = route.model
            headers = {"Authorization": f"Bearer {key}", "content-type": "application/json"}
            async with httpx.AsyncClient(timeout=float(cfg.get("request_timeout", 120))) as client:
                upstream = await client.post(f"{base}/responses", headers=headers, json=payload)
            if upstream.is_error:
                raise ProviderError(f"{route.provider_name}: {upstream.status_code} {upstream.text[:600]}", upstream.status_code)
            return JSONResponse(upstream.json())
        except (ProviderError, ValueError, httpx.HTTPError) as exc:
            errors.append(f"{candidate}: {exc}")
            if not _should_fallback(exc):
                raise HTTPException(400, str(exc)) from exc
    raise HTTPException(502, "Responses API routes failed: " + " | ".join(errors))


@app.post("/admin/api/providers/test")
async def test_provider(request: Request):
    if request.client and request.client.host not in ("127.0.0.1", "::1", "testclient"):
        raise HTTPException(403, "Admin API is loopback-only")
    body = await request.json()
    provider_name = body.get("provider")
    cfg = load_config()
    provider = cfg.get("providers", {}).get(provider_name)
    if not provider:
        raise HTTPException(404, f"Unknown provider: {provider_name}")
    model_id = body.get("model") or (provider.get("models") or [None])[0]
    if not model_id:
        raise HTTPException(400, "Supply a model ID or declare one in provider.models")
    route = Route(provider_name, provider, model_id)
    try:
        payload = {"model": model_id, "max_tokens": 24, "messages": [{"role": "user", "content": "Reply with the single word OK."}]}
        if provider.get("kind") == "anthropic":
            result = await request_anthropic(route, payload, float(cfg.get("request_timeout", 30)))
            answer = result.get("content", [])
        elif provider.get("kind") == "puter_native":
            result = await request_puter_native(route, payload, float(cfg.get("request_timeout", 30)))
            answer = result.get("content", [])
        else:
            result = await request_openai(route, payload, float(cfg.get("request_timeout", 30)))
            answer = result.get("content", [])
        return {"ok": True, "provider": provider_name, "model": model_id, "sample": answer}
    except ProviderError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.get("/admin/api/providers/models")
async def discover_provider_models(request: Request):
    if request.client and request.client.host not in ("127.0.0.1", "::1", "testclient"):
        raise HTTPException(403, "Admin API is loopback-only")
    provider_name = request.query_params.get("provider", "")
    cfg = load_config()
    provider = cfg.get("providers", {}).get(provider_name)
    if not provider:
        raise HTTPException(404, f"Unknown provider: {provider_name}")
    route = Route(provider_name, provider, "")
    if provider.get("kind") == "puter_native":
        models = provider.get("models", [])
        return {"provider": provider_name, "models": models, "count": len(models)}
    key = _api_key(route)
    base = provider.get("base_url", "").rstrip("/")
    if provider.get("kind") == "anthropic":
        url = f"{base}/v1/models"
        headers = {"x-api-key": key, "anthropic-version": provider.get("anthropic_version", "2023-06-01")}
    else:
        url = f"{base}/models"
        headers = {"Authorization": f"Bearer {key}"}
    try:
        async with httpx.AsyncClient(timeout=float(cfg.get("request_timeout", 30))) as client:
            response = await client.get(url, headers=headers)
        if response.is_error:
            raise HTTPException(response.status_code, f"Provider model discovery failed: {response.text[:500]}")
        data = response.json()
        models = [item.get("id") for item in data.get("data", []) if item.get("id")]
        return {"provider": provider_name, "models": models, "count": len(models)}
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Provider model discovery failed: {exc}") from exc
