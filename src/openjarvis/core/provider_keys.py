"""Encrypted local provider key store and cloud-to-Ollama routing helpers.

Keys are stored outside Git in ``<config_dir>/provider_keys.json`` and encrypted
using Windows DPAPI (``CryptProtectData`` / ``CryptUnprotectData``) bound to the
current Windows user account. On non-Windows hosts, keys are stored with
restricted file permissions (0o600).

Safety:
- Never log or return raw API keys from API responses (always mask).
- Never commit keys or send private data (memory, files, clipboard, emails)
  to cloud providers without explicit user approval.
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wintypes
import json
import logging
import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from openjarvis.core.paths import get_config_dir

logger = logging.getLogger(__name__)
_LOCK = threading.RLock()


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    """Metadata for a configurable AI / voice provider."""

    id: str
    label: str
    kind: str  # "llm" | "voice"
    requires_key: bool
    default_model: str
    models: tuple[str, ...]
    free_tier_note: str = ""


# Extensible provider registry — add new providers here.
PROVIDERS: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        id="gemini",
        label="Gemini (Google AI Studio)",
        kind="llm",
        requires_key=True,
        default_model="gemini-3.8-flash",
        models=(
            "gemini-3.8-flash",
            "gemini-3.5-flash-lite",
            "gemini-3.7-flash",
            "gemini-3.1-flash-lite",
            "gemini-flash-latest",
        ),
        free_tier_note="Default online brain (free tier): gemini-3.8-flash → gemini-3.5-flash-lite → local Ollama backup.",
    ),
    ProviderSpec(
        id="claude",
        label="Claude (Anthropic)",
        kind="llm",
        requires_key=True,
        default_model="claude-sonnet-4-5",
        models=("claude-sonnet-4-5", "claude-haiku-4-5"),
        free_tier_note="Optional paid API key required.",
    ),
    ProviderSpec(
        id="openai",
        label="OpenAI",
        kind="llm",
        requires_key=True,
        default_model="gpt-4o-mini",
        models=("gpt-4o-mini", "gpt-4o"),
        free_tier_note="Optional paid API key required.",
    ),
    ProviderSpec(
        id="nvidia",
        label="NVIDIA NIM",
        kind="llm",
        requires_key=True,
        default_model="meta/llama-3.1-8b-instruct",
        models=(
            "meta/llama-3.1-8b-instruct",
            "nvidia/llama-3.1-nemotron-70b-instruct",
        ),
        free_tier_note="Optional NVIDIA API key.",
    ),
    ProviderSpec(
        id="elevenlabs",
        label="ElevenLabs",
        kind="voice",
        requires_key=True,
        default_model="eleven_v3",
        models=("eleven_v3", "eleven_multilingual_v2"),
        free_tier_note="Optional alternative voice (key required).",
    ),
    ProviderSpec(
        id="sarvam",
        label="Sarvam AI",
        kind="voice",
        requires_key=True,
        default_model="sarvam-m",
        models=("sarvam-m", "bulbul:v2"),
        free_tier_note="Optional Indian-language alternative (key required).",
    ),
    ProviderSpec(
        id="ollama",
        label="Ollama (Local Backup)",
        kind="llm",
        requires_key=False,
        default_model="qwen2.5:1.5b",
        models=("qwen2.5:1.5b", "qwen2.5:3b", "llama3.2:1b"),
        free_tier_note="Free offline backup on this laptop. Loaded only when needed.",
    ),
)

PROVIDER_MAP: dict[str, ProviderSpec] = {p.id: p for p in PROVIDERS}


def _store_path() -> Path:
    return get_config_dir() / "provider_keys.json"


# ---------------------------------------------------------------------------
# Encryption helpers (Windows DPAPI via stdlib ctypes)
# ---------------------------------------------------------------------------


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_protect(plaintext: str) -> str:
    data = plaintext.encode("utf-8")
    in_buf = ctypes.create_string_buffer(data, len(data))
    in_blob = _DATA_BLOB(len(data), in_buf)
    out_blob = _DATA_BLOB()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    if not crypt32.CryptProtectData(
        ctypes.byref(in_blob), "OpenJarvisKey", None, None, None, 0, ctypes.byref(out_blob)
    ):
        raise RuntimeError("Windows DPAPI CryptProtectData failed")
    try:
        raw = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return "dpapi:" + base64.b64encode(raw).decode("ascii")
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(encoded: str) -> str:
    raw = base64.b64decode(encoded.removeprefix("dpapi:").encode("ascii"))
    in_buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DATA_BLOB(len(raw), in_buf)
    out_blob = _DATA_BLOB()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)
    ):
        raise RuntimeError("Windows DPAPI CryptUnprotectData failed")
    try:
        data = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return data.decode("utf-8")
    finally:
        kernel32.LocalFree(out_blob.pbData)


def encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    if sys.platform == "win32":
        return _dpapi_protect(plaintext)
    return "b64:" + base64.b64encode(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(stored: str) -> str:
    if not stored:
        return ""
    if stored.startswith("dpapi:") and sys.platform == "win32":
        return _dpapi_unprotect(stored)
    if stored.startswith("b64:"):
        return base64.b64decode(stored.removeprefix("b64:").encode("ascii")).decode("utf-8")
    return stored


def mask_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    if len(plaintext) <= 4:
        return "••••"
    return f"••••{plaintext[-4:]}"


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def _read_raw(path: Optional[Path] = None) -> dict[str, Any]:
    p = path or _store_path()
    with _LOCK:
        if not p.is_file():
            return {"active_provider": "ollama", "providers": {}}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {"active_provider": "ollama", "providers": {}}
            data.setdefault("active_provider", "ollama")
            data.setdefault("providers", {})
            return data
        except (OSError, json.JSONDecodeError):
            return {"active_provider": "ollama", "providers": {}}


def _write_raw(data: dict[str, Any], path: Optional[Path] = None) -> None:
    p = path or _store_path()
    with _LOCK:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, p)


def get_provider_key(provider_id: str, path: Optional[Path] = None) -> str:
    """Return decrypted key for internal server use only. Never send to UI."""
    data = _read_raw(path)
    entry = data.get("providers", {}).get(provider_id, {})
    enc = entry.get("encrypted_key", "")
    if not enc:
        return ""
    try:
        return decrypt_secret(enc)
    except Exception as exc:
        logger.warning("Could not decrypt key for provider %s: %s", provider_id, exc)
        return ""


def set_provider_key(
    provider_id: str,
    api_key: str,
    *,
    model: Optional[str] = None,
    path: Optional[Path] = None,
) -> dict[str, Any]:
    if provider_id not in PROVIDER_MAP:
        raise ValueError(f"Unknown provider: {provider_id}")
    spec = PROVIDER_MAP[provider_id]
    data = _read_raw(path)
    entry = data.setdefault("providers", {}).setdefault(provider_id, {})
    if api_key.strip():
        entry["encrypted_key"] = encrypt_secret(api_key.strip())
    if model and model.strip():
        entry["model"] = model.strip()
    elif "model" not in entry:
        entry["model"] = spec.default_model
    _write_raw(data, path)
    return list_provider_status(path=path)[provider_id]


def remove_provider_key(provider_id: str, path: Optional[Path] = None) -> dict[str, Any]:
    if provider_id not in PROVIDER_MAP:
        raise ValueError(f"Unknown provider: {provider_id}")
    data = _read_raw(path)
    entry = data.get("providers", {}).get(provider_id)
    if isinstance(entry, dict):
        entry.pop("encrypted_key", None)
    if data.get("active_provider") == provider_id and PROVIDER_MAP[provider_id].requires_key:
        data["active_provider"] = "ollama"
    _write_raw(data, path)
    return list_provider_status(path=path)[provider_id]


def set_active_provider(
    provider_id: str,
    *,
    model: Optional[str] = None,
    path: Optional[Path] = None,
) -> dict[str, Any]:
    if provider_id not in PROVIDER_MAP:
        raise ValueError(f"Unknown provider: {provider_id}")
    spec = PROVIDER_MAP[provider_id]
    if spec.kind != "llm":
        raise ValueError(f"{spec.label} is a voice provider, not an LLM brain.")
    if spec.requires_key and not get_provider_key(provider_id, path):
        raise ValueError(f"Save an API key for {spec.label} before selecting it.")
    data = _read_raw(path)
    data["active_provider"] = provider_id
    if model and model.strip():
        data.setdefault("providers", {}).setdefault(provider_id, {})["model"] = model.strip()
    _write_raw(data, path)
    return {
        "active_provider": provider_id,
        "model": (
            data.get("providers", {}).get(provider_id, {}).get("model")
            or spec.default_model
        ),
    }


def get_active_provider_config(path: Optional[Path] = None) -> dict[str, Any]:
    data = _read_raw(path)
    pid = data.get("active_provider", "ollama")
    if pid not in PROVIDER_MAP:
        pid = "ollama"
    spec = PROVIDER_MAP[pid]
    entry = data.get("providers", {}).get(pid, {})
    has_key = bool(entry.get("encrypted_key"))
    if spec.requires_key and not has_key:
        pid = "ollama"
        spec = PROVIDER_MAP["ollama"]
        entry = data.get("providers", {}).get("ollama", {})
    return {
        "provider": pid,
        "label": spec.label,
        "is_cloud": pid != "ollama",
        "model": entry.get("model") or spec.default_model,
    }


def list_provider_status(path: Optional[Path] = None) -> dict[str, dict[str, Any]]:
    data = _read_raw(path)
    active = data.get("active_provider", "ollama")
    stored_map = data.get("providers", {})
    result: dict[str, dict[str, Any]] = {}
    for spec in PROVIDERS:
        entry = stored_map.get(spec.id, {})
        raw_key = get_provider_key(spec.id, path) if entry.get("encrypted_key") else ""
        result[spec.id] = {
            "id": spec.id,
            "label": spec.label,
            "kind": spec.kind,
            "requires_key": spec.requires_key,
            "configured": (not spec.requires_key) or bool(raw_key),
            "masked_key": mask_secret(raw_key) if raw_key else "",
            "encrypted": bool(
                entry.get("encrypted_key", "").startswith("dpapi:")
            ),
            "selected_model": entry.get("model") or spec.default_model,
            "models": list(spec.models),
            "is_active": spec.id == active,
            "free_tier_note": spec.free_tier_note,
        }
    return result


# ---------------------------------------------------------------------------
# Voice & language settings (Phase 2: English + Kannada, Gemini male voice)
# ---------------------------------------------------------------------------

ALLOWED_LANGUAGES = ("en", "kn")
ALLOWED_TTS_MODES = ("auto", "elevenlabs", "gemini", "piper")
ALLOWED_STT_MODES = ("auto", "gemini", "local")
GEMINI_MALE_VOICES = ("Charon", "Orus", "Puck", "Fenrir", "Enceladus")


def get_voice_settings(path: Optional[Path] = None) -> dict[str, Any]:
    """Return persisted language and cloud/local speech preferences."""
    data = _read_raw(path)
    vs = data.get("voice_settings")
    if not isinstance(vs, dict):
        vs = {}
    lang = vs.get("reply_language", "en")
    tts_mode = vs.get("tts_mode", "auto")
    stt_mode = vs.get("stt_mode", "auto")
    gemini_voice = vs.get("gemini_voice", "Charon")
    return {
        "reply_language": lang if lang in ALLOWED_LANGUAGES else "en",
        "tts_mode": tts_mode if tts_mode in ALLOWED_TTS_MODES else "auto",
        "stt_mode": stt_mode if stt_mode in ALLOWED_STT_MODES else "auto",
        "gemini_voice": gemini_voice if gemini_voice in GEMINI_MALE_VOICES else "Charon",
        "available_voices": list(GEMINI_MALE_VOICES),
        "elevenlabs_voice_id": str(vs.get("elevenlabs_voice_id") or ""),
        "elevenlabs_voice_name": str(vs.get("elevenlabs_voice_name") or ""),
    }


def set_voice_settings(
    *,
    reply_language: Optional[str] = None,
    tts_mode: Optional[str] = None,
    stt_mode: Optional[str] = None,
    gemini_voice: Optional[str] = None,
    elevenlabs_voice_id: Optional[str] = None,
    elevenlabs_voice_name: Optional[str] = None,
    path: Optional[Path] = None,
) -> dict[str, Any]:
    """Persist language and cloud/local speech preferences outside Git."""
    data = _read_raw(path)
    vs = data.setdefault("voice_settings", {})
    if reply_language is not None:
        if reply_language not in ALLOWED_LANGUAGES:
            raise ValueError(f"Unsupported reply_language: {reply_language}")
        vs["reply_language"] = reply_language
    if tts_mode is not None:
        if tts_mode not in ALLOWED_TTS_MODES:
            raise ValueError(f"Unsupported tts_mode: {tts_mode}")
        vs["tts_mode"] = tts_mode
    if stt_mode is not None:
        if stt_mode not in ALLOWED_STT_MODES:
            raise ValueError(f"Unsupported stt_mode: {stt_mode}")
        vs["stt_mode"] = stt_mode
    if gemini_voice is not None:
        if gemini_voice not in GEMINI_MALE_VOICES:
            raise ValueError(f"Unsupported gemini_voice: {gemini_voice}")
        vs["gemini_voice"] = gemini_voice
    if elevenlabs_voice_id is not None:
        vs["elevenlabs_voice_id"] = elevenlabs_voice_id.strip()
    if elevenlabs_voice_name is not None:
        vs["elevenlabs_voice_name"] = elevenlabs_voice_name.strip()
    _write_raw(data, path)
    return get_voice_settings(path=path)
