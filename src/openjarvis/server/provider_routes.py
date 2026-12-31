"""REST API routes for encrypted provider keys, testing, and cloud/local chat.

All endpoints bind to 127.0.0.1 with the OpenJarvis server.
Raw API keys are NEVER logged or returned in responses.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Optional

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from openjarvis.core.provider_keys import (
    PROVIDER_MAP,
    get_active_provider_config,
    get_provider_key,
    list_provider_status,
    remove_provider_key,
    set_active_provider,
    set_provider_key,
)

logger = logging.getLogger(__name__)

provider_router = APIRouter(prefix="/v1/providers", tags=["providers"])


class SaveKeyBody(BaseModel):
    api_key: str = ""
    model: Optional[str] = None


class UseProviderBody(BaseModel):
    model: Optional[str] = None


@provider_router.get("")
async def get_providers():
    """List all supported AI/voice providers with masked key status."""
    return {
        "active": get_active_provider_config(),
        "providers": list(list_provider_status().values()),
    }


@provider_router.post("/{provider_id}/key")
async def save_key(provider_id: str, body: SaveKeyBody):
    """Save an encrypted API key and/or model selection for a provider."""
    try:
        updated = set_provider_key(
            provider_id,
            body.api_key,
            model=body.model,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "saved", "provider": updated}


@provider_router.delete("/{provider_id}/key")
async def delete_key(provider_id: str):
    """Remove a saved API key for a provider."""
    try:
        updated = remove_provider_key(provider_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "removed", "provider": updated, "active": get_active_provider_config()}


@provider_router.post("/{provider_id}/use")
async def use_provider(provider_id: str, body: UseProviderBody | None = None):
    """Select the active LLM brain provider (cloud or local Ollama)."""
    try:
        active = set_active_provider(
            provider_id,
            model=body.model if body else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "active", "active": get_active_provider_config(), **active}


async def _probe_provider(provider_id: str, api_key: str, model: str) -> dict[str, Any]:
    """Run a minimal read-only authentication probe against the provider API."""
    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            if provider_id == "ollama":
                r = await client.get("http://127.0.0.1:11434/api/tags")
                ok = r.status_code == 200
                models = [m.get("name") for m in r.json().get("models", [])] if ok else []
                return {
                    "ok": ok,
                    "latency_ms": round((time.perf_counter() - t0) * 1000),
                    "message": (
                        f"Ollama reachable ({len(models)} local model(s))."
                        if ok
                        else f"Ollama returned HTTP {r.status_code}."
                    ),
                }
            if provider_id == "gemini":
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}"
                r = await client.get(url, params={"key": api_key})
            elif provider_id == "claude":
                r = await client.get(
                    "https://api.anthropic.com/v1/models",
                    headers={
                        "x-api-key": api_key,
                        "anthropic-version": "2023-06-01",
                    },
                )
            elif provider_id == "openai":
                r = await client.get(
                    "https://api.openai.com/v1/models",
                    headers={"Authorization": f"Bearer {api_key}"},
                )
            elif provider_id == "nvidia":
                r = await client.get(
                    "https://integrate.api.nvidia.com/v1/models",
                    headers={"Authorization": f"Bearer {api_key}"},
                )
            elif provider_id == "elevenlabs":
                r = await client.get(
                    "https://api.elevenlabs.io/v1/voices",
                    headers={"xi-api-key": api_key},
                )
            elif provider_id == "sarvam":
                r = await client.get(
                    "https://api.sarvam.ai/models",
                    headers={"api-subscription-key": api_key},
                )
            else:
                return {"ok": False, "message": f"No probe implemented for {provider_id}."}

        ms = round((time.perf_counter() - t0) * 1000)
        if r.status_code == 200:
            return {"ok": True, "latency_ms": ms, "message": f"Key valid ({ms} ms)."}
        if r.status_code == 429:
            return {
                "ok": False,
                "latency_ms": ms,
                "rate_limited": True,
                "message": "Free/rate limit reached (HTTP 429). Will fall back to local Ollama.",
            }
        return {
            "ok": False,
            "latency_ms": ms,
            "message": f"Provider rejected request (HTTP {r.status_code}).",
        }
    except Exception as exc:
        return {
            "ok": False,
            "latency_ms": round((time.perf_counter() - t0) * 1000),
            "message": f"Connection failed: {type(exc).__name__}",
        }


@provider_router.post("/{provider_id}/test")
async def test_provider(provider_id: str):
    """Test connectivity and API key validity for a provider."""
    if provider_id not in PROVIDER_MAP:
        raise HTTPException(status_code=400, detail=f"Unknown provider: {provider_id}")
    spec = PROVIDER_MAP[provider_id]
    api_key = "" if not spec.requires_key else get_provider_key(provider_id)
    if spec.requires_key and not api_key:
        raise HTTPException(status_code=400, detail=f"No API key saved for {spec.label}.")
    status = list_provider_status()[provider_id]
    return await _probe_provider(provider_id, api_key, status["selected_model"])


# ---------------------------------------------------------------------------
# Cloud-first chat with automatic fallback to local Ollama
# ---------------------------------------------------------------------------


def _build_system_prompt(request: Request) -> str:
    config = getattr(request.app.state, "config", None)
    if config is not None:
        return getattr(config.agent, "default_system_prompt", "") or ""
    return "You are Krishna, a helpful personal AI assistant."


async def _call_gemini(
    api_key: str,
    model: str,
    system_prompt: str,
    messages: list[dict[str, str]],
) -> str:
    contents = []
    for m in messages:
        role = "model" if m.get("role") == "assistant" else "user"
        text = m.get("content", "")
        if text:
            contents.append({"role": role, "parts": [{"text": text}]})
    payload: dict[str, Any] = {"contents": contents}
    if system_prompt:
        payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.post(url, params={"key": api_key}, json=payload)
    if r.status_code == 429:
        raise RuntimeError("rate_limit_429")
    if r.status_code == 503:
        raise RuntimeError("high_demand_503")
    if r.status_code != 200:
        raise RuntimeError(f"gemini_http_{r.status_code}")
    data = r.json()
    candidates = data.get("candidates") or []
    parts = (candidates[0].get("content", {}).get("parts") or []) if candidates else []
    text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
    if not text:
        raise RuntimeError("gemini_empty_reply")
    return text


async def _call_openai_compat(
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    messages: list[dict[str, str]],
) -> str:
    payload_msgs = []
    if system_prompt:
        payload_msgs.append({"role": "system", "content": system_prompt})
    payload_msgs.extend(messages)
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(
            f"{base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"model": model, "messages": payload_msgs},
        )
    if r.status_code == 429:
        raise RuntimeError("rate_limit_429")
    if r.status_code != 200:
        raise RuntimeError(f"http_{r.status_code}")
    data = r.json()
    return (data["choices"][0]["message"]["content"] or "").strip()


async def _call_claude(
    api_key: str,
    model: str,
    system_prompt: str,
    messages: list[dict[str, str]],
) -> str:
    clean_msgs = [
        {"role": "assistant" if m.get("role") == "assistant" else "user", "content": m.get("content", "")}
        for m in messages
        if m.get("content")
    ]
    payload: dict[str, Any] = {
        "model": model,
        "max_tokens": 1024,
        "messages": clean_msgs,
    }
    if system_prompt:
        payload["system"] = system_prompt
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
            },
            json=payload,
        )
    if r.status_code == 429:
        raise RuntimeError("rate_limit_429")
    if r.status_code != 200:
        raise RuntimeError(f"claude_http_{r.status_code}")
    data = r.json()
    return "".join(
        b.get("text", "") for b in (data.get("content") or []) if b.get("type") == "text"
    ).strip()


@provider_router.post("/chat")
async def routed_chat(request: Request):
    """Stream-compatible chat endpoint: uses active cloud provider or falls back to Ollama.

    Returns SSE events:
      data: {"type":"meta","source":"cloud"|"local","provider":"gemini"|"ollama","model":"...","fallback_reason":"..."}
      data: {"type":"delta","content":"..."}
      data: [DONE]
    """
    body = await request.json()
    messages = body.get("messages") or []
    system_prompt = _build_system_prompt(request)
    active = get_active_provider_config()

    async def _stream():
        source = "local"
        used_provider = active["provider"]
        used_model = active["model"]
        fallback_reason = ""
        reply_text: Optional[str] = None

        if active["is_cloud"]:
            api_key = get_provider_key(active["provider"])
            if api_key:
                pid = active["provider"]
                # For Gemini, try primary Flash model first, then Flash-Lite fallback
                candidates = (
                    list(dict.fromkeys([used_model, "gemini-3.5-flash-lite"]))
                    if pid == "gemini"
                    else [used_model]
                )
                last_err = ""
                for cand_model in candidates:
                    try:
                        if pid == "gemini":
                            reply_text = await _call_gemini(
                                api_key, cand_model, system_prompt, messages
                            )
                        elif pid == "claude":
                            reply_text = await _call_claude(
                                api_key, cand_model, system_prompt, messages
                            )
                        elif pid == "openai":
                            reply_text = await _call_openai_compat(
                                "https://api.openai.com/v1",
                                api_key,
                                cand_model,
                                system_prompt,
                                messages,
                            )
                        elif pid == "nvidia":
                            reply_text = await _call_openai_compat(
                                "https://integrate.api.nvidia.com/v1",
                                api_key,
                                cand_model,
                                system_prompt,
                                messages,
                            )
                        used_model = cand_model
                        source = "cloud"
                        if cand_model != active["model"]:
                            fallback_reason = (
                                f"Primary model {active['model']} unavailable "
                                f"({last_err}); used {cand_model}."
                            )
                        break
                    except Exception as exc:
                        last_err = str(exc).strip() or type(exc).__name__
                        logger.warning(
                            "Cloud chat failed on %s/%s (%s)", pid, cand_model, last_err
                        )
                if source != "cloud":
                    fallback_reason = (
                        "Cloud free/rate limit reached — fell back to local Ollama."
                        if "rate_limit_429" in last_err
                        else f"Cloud provider unavailable ({last_err}) — fell back to local Ollama."
                    )
            else:
                fallback_reason = "No API key saved for cloud provider — using local Ollama."

        if source == "cloud" and reply_text is not None:
            meta = {
                "type": "meta",
                "source": "cloud",
                "provider": used_provider,
                "model": used_model,
                **({"fallback_reason": fallback_reason} if fallback_reason else {}),
            }
            yield f"data: {json.dumps(meta)}\n\n"
            yield f"data: {json.dumps({'type': 'delta', 'content': reply_text})}\n\n"
            yield "data: [DONE]\n\n"
            return

        # Local Ollama fallback (uses existing app.state.engine so it loads only when needed)
        local_model = getattr(request.app.state, "model", "") or "qwen2.5:1.5b"
        meta = {
            "type": "meta",
            "source": "local",
            "provider": "ollama",
            "model": local_model,
            **({"fallback_reason": fallback_reason} if fallback_reason else {}),
        }
        yield f"data: {json.dumps(meta)}\n\n"

        engine = getattr(request.app.state, "engine", None)
        if engine is None:
            yield f"data: {json.dumps({'type': 'error', 'message': 'Local Ollama engine unavailable.'})}\n\n"
            yield "data: [DONE]\n\n"
            return

        from openjarvis.core.types import Message, Role

        oj_msgs = []
        if system_prompt:
            oj_msgs.append(Message(role=Role.SYSTEM, content=system_prompt))
        for m in messages:
            role = Role.ASSISTANT if m.get("role") == "assistant" else Role.USER
            oj_msgs.append(Message(role=role, content=m.get("content", "")))

        try:
            async for chunk in engine.stream(oj_msgs, model=local_model):
                if chunk:
                    yield f"data: {json.dumps({'type': 'delta', 'content': chunk})}\n\n"
        except Exception as exc:
            logger.exception("Local Ollama fallback failed")
            yield f"data: {json.dumps({'type': 'error', 'message': f'Local Ollama error: {exc}'})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(_stream(), media_type="text/event-stream")
