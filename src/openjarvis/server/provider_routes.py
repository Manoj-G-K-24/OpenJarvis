"""REST API routes for encrypted provider keys, testing, and cloud/local chat.

All endpoints bind to 127.0.0.1 with the OpenJarvis server.
Raw API keys are NEVER logged or returned in responses.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import time
import wave
from typing import Any, Optional

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from openjarvis.core.provider_keys import (
    PROVIDER_MAP,
    get_active_provider_config,
    get_provider_key,
    get_voice_settings,
    list_provider_status,
    remove_provider_key,
    set_active_provider,
    set_provider_key,
    set_voice_settings,
)

logger = logging.getLogger(__name__)

provider_router = APIRouter(prefix="/v1/providers", tags=["providers"])


class SaveKeyBody(BaseModel):
    api_key: str = ""
    model: Optional[str] = None


class UseProviderBody(BaseModel):
    model: Optional[str] = None


class VoiceSettingsBody(BaseModel):
    reply_language: Optional[str] = None
    tts_mode: Optional[str] = None
    stt_mode: Optional[str] = None
    gemini_voice: Optional[str] = None
    elevenlabs_voice_id: Optional[str] = None
    elevenlabs_voice_name: Optional[str] = None


class GeminiTtsBody(BaseModel):
    text: str
    voice: Optional[str] = None
    language: Optional[str] = None


KANNADA_SYSTEM_INSTRUCTION = (
    "You understand English, Kannada, and mixed English-Kannada speech. "
    "Reply like a warm, helpful friend in simple, everyday spoken Kannada script ONLY "
    "(do NOT include Latin transliteration or Devanagari). "
    "You may keep technical terms in English when that feels natural."
)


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
        if provider_id == "elevenlabs" and r.status_code == 400 and "API key ID" in r.text:
            return {
                "ok": False,
                "latency_ms": ms,
                "message": "You pasted the ElevenLabs API key ID instead of the API key. Paste the key starting with 'sk_'.",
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


def _build_system_prompt(request: Request, reply_language: Optional[str] = None) -> str:
    config = getattr(request.app.state, "config", None)
    base = (
        getattr(config.agent, "default_system_prompt", "") or ""
        if config is not None
        else "You are Krishna, a helpful personal AI assistant."
    )
    from openjarvis.core.daily_store import format_persona_prompt

    persona = format_persona_prompt()
    combined = f"{base}\n{persona}".strip()
    lang = reply_language or get_voice_settings().get("reply_language", "en")
    if lang == "kn":
        return f"{combined}\n\n{KANNADA_SYSTEM_INSTRUCTION}".strip()
    return combined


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
    reply_language = body.get("reply_language")
    is_voice = bool(body.get("voice", False))
    system_prompt = _build_system_prompt(request, reply_language=reply_language)
    active = get_active_provider_config()

    # Phase 4: Check instant no-LLM commands (EN + KN) before touching cloud/Ollama.
    last_user_text = ""
    for m in reversed(messages):
        if m.get("role") == "user":
            last_user_text = str(m.get("content") or "")
            break
    if last_user_text:
        from openjarvis.core.instant_commands import try_instant_command

        lang = reply_language or get_voice_settings().get("reply_language", "en")
        cmd_res = try_instant_command(last_user_text, reply_language=lang, execute=True)
        if cmd_res.handled:
            async def _instant_stream():
                meta = {
                    "type": "meta",
                    "source": "instant",
                    "provider": "local-command",
                    "model": cmd_res.action,
                    **({"ui_control": cmd_res.ui_control} if cmd_res.ui_control else {}),
                }
                yield f"data: {json.dumps(meta)}\n\n"
                yield f"data: {json.dumps({'type': 'delta', 'content': cmd_res.reply})}\n\n"
                yield "data: [DONE]\n\n"

            return StreamingResponse(_instant_stream(), media_type="text/event-stream")

        # Phase 5: Local memory, notes, reminders, brief & cloud privacy guard.
        # NEVER sends memories or notes to Gemini without explicit approval.
        from openjarvis.core.daily_store import try_daily_command

        daily_res = try_daily_command(last_user_text, reply_language=lang)
        if daily_res.handled:
            async def _daily_stream():
                meta = {
                    "type": "meta",
                    "source": "local-daily",
                    "provider": "local-store",
                    "model": daily_res.action,
                }
                yield f"data: {json.dumps(meta)}\n\n"
                yield f"data: {json.dumps({'type': 'delta', 'content': daily_res.reply})}\n\n"
                yield "data: [DONE]\n\n"

            return StreamingResponse(_daily_stream(), media_type="text/event-stream")

        # Phase 6: Weather, search, news, clipboard, files, browser open & approval cards.
        # File/clipboard contents are NEVER sent to Gemini without explicit approval.
        from openjarvis.core.phase6_tools import try_phase6_command

        p6_res = await try_phase6_command(last_user_text, reply_language=lang)
        if p6_res.get("handled"):
            async def _p6_stream():
                meta = {
                    "type": "meta",
                    "source": "local-tools",
                    "provider": "phase6-tools",
                    "model": p6_res.get("action", "tool"),
                }
                yield f"data: {json.dumps(meta)}\n\n"
                yield f"data: {json.dumps({'type': 'delta', 'content': p6_res.get('reply', '')})}\n\n"
                yield "data: [DONE]\n\n"

            return StreamingResponse(_p6_stream(), media_type="text/event-stream")

        # Phase 7: Google Calendar (read-only) & Gmail (read/draft only, send hard-blocked).
        # NEVER sends email or calendar text to Gemini without explicit approval.
        from openjarvis.core.connections import try_connections_command

        p7_res = await try_connections_command(last_user_text, reply_language=lang)
        if p7_res.get("handled"):
            async def _p7_stream():
                meta = {
                    "type": "meta",
                    "source": "local-connections",
                    "provider": "connections",
                    "model": p7_res.get("action", "connection"),
                }
                yield f"data: {json.dumps(meta)}\n\n"
                yield f"data: {json.dumps({'type': 'delta', 'content': p7_res.get('reply', '')})}\n\n"
                yield "data: [DONE]\n\n"

            return StreamingResponse(_p7_stream(), media_type="text/event-stream")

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
                # For voice chat on Gemini, default to Flash-Lite for lowest latency.
                # For typed chat, try selected model first then Flash-Lite fallback.
                if pid == "gemini":
                    candidates = (
                        ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
                        if is_voice
                        else list(dict.fromkeys([used_model, "gemini-3.5-flash-lite"]))
                    )
                else:
                    candidates = [used_model]
                rate_limited = False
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
                        if "rate_limit_429" in last_err:
                            rate_limited = True
                        logger.warning(
                            "Cloud chat failed on %s/%s (%s)", pid, cand_model, last_err
                        )
                if source != "cloud":
                    fallback_reason = (
                        "Gemini free-tier limit reached (HTTP 429) — fell back to local Ollama."
                        if rate_limited or "rate_limit_429" in last_err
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


# ---------------------------------------------------------------------------
# Phase 2: Language & Gemini Male Voice TTS / Multilingual STT (no saved audio)
# ---------------------------------------------------------------------------

GEMINI_TTS_MODELS = (
    "gemini-3.8-flash-tts",
    "gemini-3.8-flash-lite-tts",
    "gemini-2.5-flash-preview-tts",
)
GEMINI_STT_MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite")


def _pcm_to_wav(pcm_bytes: bytes, sample_rate: int = 24000) -> bytes:
    """Wrap raw 16-bit mono little-endian PCM in a standard WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


@provider_router.get("/voice-settings")
async def read_voice_settings():
    """Return current language and voice routing preferences."""
    return {
        **get_voice_settings(),
        "gemini_configured": bool(get_provider_key("gemini")),
        "elevenlabs_configured": bool(get_provider_key("elevenlabs")),
    }


@provider_router.post("/voice-settings")
async def update_voice_settings(body: VoiceSettingsBody):
    """Persist language and voice routing preferences outside Git."""
    try:
        updated = set_voice_settings(
            reply_language=body.reply_language,
            tts_mode=body.tts_mode,
            stt_mode=body.stt_mode,
            gemini_voice=body.gemini_voice,
            elevenlabs_voice_id=body.elevenlabs_voice_id,
            elevenlabs_voice_name=body.elevenlabs_voice_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        **updated,
        "gemini_configured": bool(get_provider_key("gemini")),
        "elevenlabs_configured": bool(get_provider_key("elevenlabs")),
    }


# ---------------------------------------------------------------------------
# ElevenLabs v3 Kannada TTS, male voices, and remaining credits (never logs key)
# ---------------------------------------------------------------------------

ELEVENLABS_LOW_CREDITS_THRESHOLD = 1500


@provider_router.get("/elevenlabs/credits")
async def elevenlabs_credits():
    """Return remaining ElevenLabs character credits for the free plan."""
    api_key = get_provider_key("elevenlabs")
    if not api_key:
        return {"ok": False, "configured": False, "message": "No ElevenLabs key saved."}
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            r = await client.get(
                "https://api.elevenlabs.io/v1/user/subscription",
                headers={"xi-api-key": api_key},
            )
    except Exception as exc:
        return {"ok": False, "configured": True, "message": f"Connection failed: {type(exc).__name__}"}
    if r.status_code != 200:
        msg = (
            "Invalid ElevenLabs API key: paste the key starting with 'sk_', not the key ID."
            if r.status_code == 400 and "API key ID" in r.text
            else f"ElevenLabs returned HTTP {r.status_code}."
        )
        return {"ok": False, "configured": True, "message": msg}
    s = r.json()
    used = int(s.get("character_count") or 0)
    limit = int(s.get("character_limit") or 0)
    remaining = max(0, limit - used)
    low = remaining < ELEVENLABS_LOW_CREDITS_THRESHOLD or (limit > 0 and (remaining / limit) < 0.15)
    return {
        "ok": True,
        "configured": True,
        "tier": s.get("tier") or "free",
        "used": used,
        "limit": limit,
        "remaining": remaining,
        "low_credits": low,
        "warning": (
            f"ElevenLabs credits are low ({remaining:,} / {limit:,} remaining)."
            if low
            else ""
        ),
    }


@provider_router.get("/elevenlabs/voices")
async def elevenlabs_male_voices():
    """List male voices available on the user's ElevenLabs account with preview URLs."""
    api_key = get_provider_key("elevenlabs")
    if not api_key:
        return {"ok": False, "voices": [], "message": "No ElevenLabs key saved."}
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.get(
                "https://api.elevenlabs.io/v1/voices",
                headers={"xi-api-key": api_key},
            )
    except Exception as exc:
        return {"ok": False, "voices": [], "message": f"Connection failed: {type(exc).__name__}"}
    if r.status_code != 200:
        msg = (
            "Invalid ElevenLabs API key: paste the key starting with 'sk_', not the key ID."
            if r.status_code == 400 and "API key ID" in r.text
            else f"ElevenLabs returned HTTP {r.status_code}."
        )
        return {"ok": False, "voices": [], "message": msg}
    male_voices = []
    for v in r.json().get("voices") or []:
        labels = v.get("labels") or {}
        if str(labels.get("gender") or "").lower() == "male":
            male_voices.append(
                {
                    "voice_id": v.get("voice_id") or "",
                    "name": v.get("name") or "",
                    "category": v.get("category") or "",
                    "accent": labels.get("accent") or "",
                    "age": labels.get("age") or "",
                    "description": labels.get("description") or "",
                    "preview_url": v.get("preview_url") or "",
                }
            )
    return {"ok": True, "voices": male_voices}


async def _call_elevenlabs_tts(api_key: str, voice_id: str, text: str, model_id: str = "eleven_v3") -> bytes:
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
    payload = {
        "text": text,
        "model_id": model_id,
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        r = await client.post(
            url,
            params={"output_format": "mp3_44100_128"},
            headers={"xi-api-key": api_key, "Accept": "audio/mpeg"},
            json=payload,
        )
    if r.status_code == 429:
        raise RuntimeError("rate_limit_429")
    if r.status_code == 401 or r.status_code == 400:
        raise RuntimeError(f"elevenlabs_http_{r.status_code}")
    if r.status_code != 200:
        raise RuntimeError(f"elevenlabs_http_{r.status_code}")
    if not r.content:
        raise RuntimeError("elevenlabs_empty_audio")
    return r.content


async def _call_gemini_tts(api_key: str, model: str, text: str, voice: str) -> bytes:
    payload = {
        "contents": [{"parts": [{"text": text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": voice},
                }
            },
        },
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    async with httpx.AsyncClient(timeout=18.0) as client:
        r = await client.post(url, params={"key": api_key}, json=payload)
    if r.status_code == 429:
        raise RuntimeError("rate_limit_429")
    if r.status_code == 503:
        raise RuntimeError("high_demand_503")
    if r.status_code != 200:
        raise RuntimeError(f"gemini_tts_http_{r.status_code}")
    data = r.json()
    parts = (
        data.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [])
    )
    inline = parts[0].get("inlineData", {}) if parts else {}
    b64 = inline.get("data", "")
    if not b64:
        raise RuntimeError("gemini_tts_empty_audio")
    raw = base64.b64decode(b64)
    mime = (inline.get("mimeType") or "").lower()
    if "audio/l16" in mime or "codec=pcm" in mime:
        return _pcm_to_wav(raw, sample_rate=24000)
    return raw


@provider_router.post("/tts")
async def cloud_tts(body: GeminiTtsBody):
    """Synthesize speech in order: ElevenLabs (eleven_v3) -> Gemini TTS.

    For Kannada, Piper is never used as a fallback; if both cloud providers
    fail, returns HTTP 503 with ``X-TTS-Fallback: text_only``.
    """
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Missing 'text'")
    vs = get_voice_settings()
    lang = body.language or vs["reply_language"]
    if vs["tts_mode"] == "piper" and lang != "kn":
        raise HTTPException(status_code=503, detail="Cloud TTS disabled (piper mode).")

    errors: list[str] = []
    rate_limited = False

    # 1. Try ElevenLabs (eleven_v3) first when configured and voice selected
    el_key = get_provider_key("elevenlabs")
    el_voice = vs.get("elevenlabs_voice_id", "")
    if vs["tts_mode"] in ("auto", "elevenlabs") and el_key and el_voice:
        try:
            mp3_bytes = await _call_elevenlabs_tts(el_key, el_voice, text, model_id="eleven_v3")
            return Response(
                content=mp3_bytes,
                media_type="audio/mpeg",
                headers={
                    "X-TTS-Source": "elevenlabs:eleven_v3",
                    "X-Voice-Id": el_voice,
                },
            )
        except Exception as exc:
            err = str(exc).strip() or type(exc).__name__
            if "rate_limit_429" in err:
                rate_limited = True
            errors.append(f"ElevenLabs: {err}")
            logger.warning("ElevenLabs TTS failed (%s)", err)

    # 2. Fall back to Gemini TTS
    gemini_key = get_provider_key("gemini")
    if vs["tts_mode"] in ("auto", "elevenlabs", "gemini") and gemini_key:
        voice = body.voice or vs["gemini_voice"]
        last_err = ""
        for model in GEMINI_TTS_MODELS:
            try:
                wav_bytes = await _call_gemini_tts(gemini_key, model, text, voice)
                return Response(
                    content=wav_bytes,
                    media_type="audio/wav",
                    headers={
                        "X-TTS-Source": f"gemini:{model}",
                        "X-Voice-Id": voice,
                    },
                )
            except Exception as exc:
                last_err = str(exc).strip() or type(exc).__name__
                if "rate_limit_429" in last_err:
                    rate_limited = True
                logger.warning("Gemini TTS failed on %s (%s)", model, last_err)
        errors.append(f"Gemini: {last_err}")

    reason = "; ".join(errors) if errors else "No cloud TTS key configured."
    detail = (
        f"Voice unavailable ({reason}). Showing text reply only."
        if lang == "kn"
        else f"Cloud TTS unavailable ({reason}) — falling back to local Piper."
    )
    headers = {"X-TTS-Fallback": "text_only" if lang == "kn" else "piper"}
    if rate_limited:
        headers["X-Rate-Limit-Warning"] = "cloud_tts_429"
    raise HTTPException(status_code=503, detail=detail, headers=headers)


async def _call_gemini_stt(api_key: str, model: str, audio_bytes: bytes, mime_type: str) -> str:
    b64 = base64.b64encode(audio_bytes).decode("ascii")
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            "Transcribe this speech accurately. The speaker may use English, "
                            "Kannada, or a mix of both. Write Kannada words in Kannada script "
                            "and English words in English. Return ONLY the transcript text, "
                            "or an empty string if there is no clear speech."
                        )
                    },
                    {
                        "inlineData": {
                            "mimeType": mime_type,
                            "data": b64,
                        }
                    },
                ]
            }
        ]
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    async with httpx.AsyncClient(timeout=18.0) as client:
        r = await client.post(url, params={"key": api_key}, json=payload)
    if r.status_code == 429:
        raise RuntimeError("rate_limit_429")
    if r.status_code == 503:
        raise RuntimeError("high_demand_503")
    if r.status_code != 200:
        raise RuntimeError(f"gemini_stt_http_{r.status_code}")
    data = r.json()
    candidates = data.get("candidates") or []
    parts = (candidates[0].get("content", {}).get("parts") or []) if candidates else []
    return "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()


@provider_router.post("/stt")
async def gemini_stt(request: Request):
    """Transcribe in-memory audio using Gemini (EN + KN + mixed), never saved to disk."""
    vs = get_voice_settings()
    if vs["stt_mode"] == "local":
        raise HTTPException(status_code=503, detail="Cloud STT disabled (local mode).")
    api_key = get_provider_key("gemini")
    if not api_key:
        raise HTTPException(status_code=503, detail="No Gemini key configured.")

    form = await request.form()
    audio_file = form.get("file")
    if audio_file is None:
        raise HTTPException(status_code=400, detail="Missing 'file' field")
    audio_bytes = await audio_file.read()
    if not audio_bytes:
        return {"text": "", "language": vs["reply_language"], "source": "gemini"}
    mime_type = getattr(audio_file, "content_type", None) or "audio/wav"

    last_err = ""
    rate_limited = False
    for model in GEMINI_STT_MODELS:
        try:
            text = await _call_gemini_stt(api_key, model, audio_bytes, mime_type)
            return {
                "text": text,
                "language": vs["reply_language"],
                "source": f"gemini:{model}",
            }
        except Exception as exc:
            last_err = str(exc).strip() or type(exc).__name__
            if "rate_limit_429" in last_err:
                rate_limited = True
            logger.warning("Gemini STT failed on %s (%s)", model, last_err)
    detail = (
        "Gemini free-tier transcription limit reached (HTTP 429) — falling back to local Whisper."
        if rate_limited
        else f"Gemini STT unavailable ({last_err})."
    )
    raise HTTPException(
        status_code=503,
        detail=detail,
        headers={"X-Rate-Limit-Warning": "gemini_stt_429"} if rate_limited else None,
    )
