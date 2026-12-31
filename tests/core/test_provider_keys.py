"""Tests for Phase 1: encrypted provider key store and cloud/local routing."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from openjarvis.core.provider_keys import (
    PROVIDERS,
    decrypt_secret,
    encrypt_secret,
    get_active_provider_config,
    get_provider_key,
    list_provider_status,
    mask_secret,
    remove_provider_key,
    set_active_provider,
    set_provider_key,
)


def test_encrypt_decrypt_roundtrip_and_mask() -> None:
    fake = "test-placeholder-key-123456"
    enc = encrypt_secret(fake)
    assert enc != fake
    assert decrypt_secret(enc) == fake
    assert mask_secret(fake) == "••••3456"
    assert mask_secret("ab") == "••••"


def test_provider_registry_contains_all_required_providers() -> None:
    ids = {p.id for p in PROVIDERS}
    assert {
        "gemini",
        "claude",
        "openai",
        "nvidia",
        "elevenlabs",
        "sarvam",
        "ollama",
    }.issubset(ids)


def test_save_mask_use_and_remove_key(tmp_path: Path) -> None:
    store = tmp_path / "provider_keys.json"
    fake_key = "not-a-real-key-9876"

    status = set_provider_key("gemini", fake_key, model="gemini-3.8-flash", path=store)
    assert status["configured"] is True
    assert status["masked_key"] == "••••9876"
    assert fake_key not in json.dumps(status)

    # Disk file must NOT contain plaintext key
    raw_disk = store.read_text(encoding="utf-8")
    assert fake_key not in raw_disk

    # Can decrypt internally
    assert get_provider_key("gemini", path=store) == fake_key

    # Switch active provider to Gemini
    set_active_provider("gemini", path=store)
    active = get_active_provider_config(path=store)
    assert active["provider"] == "gemini"
    assert active["is_cloud"] is True

    # Removing active cloud key automatically falls back to Ollama
    remove_provider_key("gemini", path=store)
    active_after = get_active_provider_config(path=store)
    assert active_after["provider"] == "ollama"
    assert active_after["is_cloud"] is False


def test_cannot_activate_cloud_provider_without_key(tmp_path: Path) -> None:
    store = tmp_path / "provider_keys.json"
    with pytest.raises(ValueError, match="Save an API key"):
        set_active_provider("gemini", path=store)


def test_cannot_activate_voice_provider_as_llm(tmp_path: Path) -> None:
    store = tmp_path / "provider_keys.json"
    set_provider_key("elevenlabs", "fake-voice-key-1111", path=store)
    with pytest.raises(ValueError, match="voice provider"):
        set_active_provider("elevenlabs", path=store)


@pytest.mark.asyncio
async def test_routed_chat_falls_back_to_ollama_on_429(tmp_path: Path) -> None:
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from openjarvis.server.provider_routes import provider_router

    app = FastAPI()
    app.include_router(provider_router)

    class _FakeEngine:
        async def stream(self, messages, model):
            yield "Hello from local Ollama!"

    app.state.engine = _FakeEngine()
    app.state.model = "qwen2.5:1.5b"

    fake_active = {
        "provider": "gemini",
        "label": "Gemini",
        "is_cloud": True,
        "model": "gemini-2.5-flash",
    }
    with (
        patch("openjarvis.server.provider_routes.get_active_provider_config", return_value=fake_active),
        patch("openjarvis.server.provider_routes.get_provider_key", return_value="fake-key"),
        patch(
            "openjarvis.server.provider_routes._call_gemini",
            new=AsyncMock(side_effect=RuntimeError("rate_limit_429")),
        ),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r = await client.post(
                "/v1/providers/chat",
                json={"messages": [{"role": "user", "content": "Hi"}]},
            )
    assert r.status_code == 200
    assert '"source": "local"' in r.text
    assert "limit reached" in r.text.lower()
    assert "Hello from local Ollama!" in r.text


def test_voice_settings_roundtrip_and_validation(tmp_path: Path) -> None:
    from openjarvis.core.provider_keys import get_voice_settings, set_voice_settings

    store = tmp_path / "provider_keys.json"
    defaults = get_voice_settings(path=store)
    assert defaults["reply_language"] == "en"
    assert defaults["gemini_voice"] == "Charon"

    updated = set_voice_settings(
        reply_language="kn",
        tts_mode="gemini",
        stt_mode="gemini",
        gemini_voice="Orus",
        path=store,
    )
    assert updated["reply_language"] == "kn"
    assert updated["tts_mode"] == "gemini"
    assert updated["stt_mode"] == "gemini"
    assert updated["gemini_voice"] == "Orus"

    with pytest.raises(ValueError, match="Unsupported reply_language"):
        set_voice_settings(reply_language="fr", path=store)


@pytest.mark.asyncio
async def test_gemini_tts_and_kannada_prompt() -> None:
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from openjarvis.server.provider_routes import provider_router

    app = FastAPI()
    app.include_router(provider_router)

    fake_vs = {
        "reply_language": "kn",
        "tts_mode": "auto",
        "stt_mode": "auto",
        "gemini_voice": "Charon",
        "available_voices": ["Charon", "Orus"],
    }
    with (
        patch("openjarvis.server.provider_routes.get_voice_settings", return_value=fake_vs),
        patch("openjarvis.server.provider_routes.get_provider_key", return_value="fake-key"),
        patch(
            "openjarvis.server.provider_routes._call_gemini_tts",
            new=AsyncMock(return_value=b"RIFFfakewav"),
        ),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r = await client.post("/v1/providers/tts", json={"text": "ನಮಸ್ಕಾರ"})
    assert r.status_code == 200
    assert r.content == b"RIFFfakewav"
    assert r.headers["x-tts-source"].startswith("gemini:")
    assert r.headers["x-voice-id"] == "Charon"


@pytest.mark.asyncio
async def test_elevenlabs_v3_priority_and_kannada_text_only_fallback() -> None:
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from openjarvis.server.provider_routes import provider_router

    app = FastAPI()
    app.include_router(provider_router)

    fake_vs = {
        "reply_language": "kn",
        "tts_mode": "auto",
        "stt_mode": "auto",
        "gemini_voice": "Charon",
        "available_voices": ["Charon"],
        "elevenlabs_voice_id": "voice123",
        "elevenlabs_voice_name": "Adam",
    }

    def _fake_key(pid: str) -> str:
        return "fake-el-key" if pid == "elevenlabs" else "fake-gemini-key"

    # 1. ElevenLabs v3 succeeds first
    with (
        patch("openjarvis.server.provider_routes.get_voice_settings", return_value=fake_vs),
        patch("openjarvis.server.provider_routes.get_provider_key", side_effect=_fake_key),
        patch("openjarvis.server.provider_routes._call_elevenlabs_tts", new=AsyncMock(return_value=b"ID3mp3")),
        patch("openjarvis.server.provider_routes._call_gemini_tts", new=AsyncMock()) as g_mock,
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r = await client.post("/v1/providers/tts", json={"text": "ನಮಸ್ಕಾರ", "language": "kn"})
    assert r.status_code == 200
    assert r.headers["x-tts-source"] == "elevenlabs:eleven_v3"
    assert r.content == b"ID3mp3"
    g_mock.assert_not_awaited()

    # 2. Both fail on Kannada -> HTTP 503 with X-TTS-Fallback: text_only (NEVER Piper)
    with (
        patch("openjarvis.server.provider_routes.get_voice_settings", return_value=fake_vs),
        patch("openjarvis.server.provider_routes.get_provider_key", side_effect=_fake_key),
        patch(
            "openjarvis.server.provider_routes._call_elevenlabs_tts",
            new=AsyncMock(side_effect=RuntimeError("rate_limit_429")),
        ),
        patch(
            "openjarvis.server.provider_routes._call_gemini_tts",
            new=AsyncMock(side_effect=RuntimeError("rate_limit_429")),
        ),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r2 = await client.post("/v1/providers/tts", json={"text": "ನಮಸ್ಕಾರ", "language": "kn"})
    assert r2.status_code == 503
    assert r2.headers["x-tts-fallback"] == "text_only"
    assert "text reply only" in r2.json()["detail"].lower()
