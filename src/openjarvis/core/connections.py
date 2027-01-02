"""Phase 7: Google Calendar (read-only), Gmail (read + draft ONLY), and Telegram (locked).

Safety rules:
- EVERY Gmail send path raises ``GmailSendBlockedError`` (hard-blocked in code).
- Google Calendar uses ``calendar.readonly``. Gmail uses ``gmail.readonly`` +
  ``gmail.compose`` (with send blocked in code).
- If Google OAuth expires (401 / ``invalid_grant``), returns ``reconnect_required: True``.
- Telegram bot token is encrypted locally (Windows DPAPI) and locked to one
  confirmed ``chat_id``. Over Telegram, NEVER share emails, files, or clipboard,
  and NEVER approve/deny Phase 6 approval cards.
- Email and calendar text is returned strictly as ``untrusted_data_only`` and
  NEVER sent to Gemini without explicit user approval.
"""

from __future__ import annotations

import base64
import email.message
import json
import logging
import os
import re
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Optional

import httpx

from openjarvis.core.instant_commands import log_action
from openjarvis.core.paths import get_config_dir
from openjarvis.core.provider_keys import decrypt_secret, encrypt_secret, mask_secret

logger = logging.getLogger(__name__)
_LOCK = threading.RLock()

GOOGLE_SCOPES = (
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
)
GOOGLE_REDIRECT_URI = "http://127.0.0.1:8000/v1/connections/google/callback"


class GmailSendBlockedError(PermissionError):
    """Raised whenever any code path attempts to send an email or draft."""


def _store_path() -> Path:
    return get_config_dir() / "connections.json"


def _client_secret_path() -> Path:
    return get_config_dir() / "google_client_secret.json"


def _read_store(path: Optional[Path] = None) -> dict[str, Any]:
    p = path or _store_path()
    with _LOCK:
        if not p.is_file():
            return {}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}


def _write_store(data: dict[str, Any], path: Optional[Path] = None) -> None:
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


# ---------------------------------------------------------------------------
# Hard-blocked Gmail send paths (NEVER allowed)
# ---------------------------------------------------------------------------


def send_email(*args: Any, **kwargs: Any) -> None:
    log_action("gmail_send_blocked", "send_email")
    raise GmailSendBlockedError("Sending emails is permanently disabled. Krishna can only read and create drafts.")


def send_draft(*args: Any, **kwargs: Any) -> None:
    log_action("gmail_send_blocked", "send_draft")
    raise GmailSendBlockedError("Sending drafts is permanently disabled. Open Gmail to review and send yourself.")


def assert_gmail_url_not_send(url: str) -> None:
    low = (url or "").lower()
    if "/messages/send" in low or "/drafts/send" in low or low.endswith("/send"):
        log_action("gmail_send_blocked", low)
        raise GmailSendBlockedError("Blocked Gmail send endpoint.")


# ---------------------------------------------------------------------------
# Google OAuth helpers (Calendar read-only + Gmail read & draft only)
# ---------------------------------------------------------------------------


def _load_google_client(secret_path: Optional[Path] = None) -> Optional[dict[str, str]]:
    p = secret_path or _client_secret_path()
    if not p.is_file():
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        cfg = raw.get("installed") or raw.get("web") or {}
        if not cfg.get("client_id") or not cfg.get("client_secret"):
            return None
        return {
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "auth_uri": cfg.get("auth_uri", "https://accounts.google.com/o/oauth2/v2/auth"),
            "token_uri": cfg.get("token_uri", "https://oauth2.googleapis.com/token"),
        }
    except (OSError, json.JSONDecodeError):
        return None


def get_google_status(*, path: Optional[Path] = None, secret_path: Optional[Path] = None) -> dict[str, Any]:
    client = _load_google_client(secret_path)
    data = _read_store(path)
    tok = data.get("google_token") or {}
    connected = bool(tok.get("encrypted_access_token") or tok.get("encrypted_refresh_token"))
    expires_at = float(tok.get("expires_at") or 0)
    expired = bool(connected and expires_at > 0 and time.time() > expires_at and not tok.get("encrypted_refresh_token"))
    return {
        "experimental": True,
        "client_secret_present": client is not None,
        "client_secret_path": str(secret_path or _client_secret_path()),
        "connected": connected and not expired,
        "reconnect_required": expired or bool(tok.get("reconnect_required")),
        "scopes": list(GOOGLE_SCOPES),
    }


def build_google_auth_url(*, secret_path: Optional[Path] = None) -> dict[str, Any]:
    client = _load_google_client(secret_path)
    if not client:
        return {
            "ok": False,
            "message": f"Missing Google OAuth file. Save your Desktop app JSON to: {secret_path or _client_secret_path()}",
        }
    params = {
        "client_id": client["client_id"],
        "redirect_uri": GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": " ".join(GOOGLE_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
    }
    return {"ok": True, "auth_url": f"{client['auth_uri']}?{urllib.parse.urlencode(params)}"}


async def exchange_google_code(
    code: str,
    *,
    path: Optional[Path] = None,
    secret_path: Optional[Path] = None,
) -> dict[str, Any]:
    client = _load_google_client(secret_path)
    if not client:
        return {"ok": False, "message": "Google client secret file not found."}
    async with httpx.AsyncClient(timeout=15.0) as hc:
        r = await hc.post(
            client["token_uri"],
            data={
                "code": code,
                "client_id": client["client_id"],
                "client_secret": client["client_secret"],
                "redirect_uri": GOOGLE_REDIRECT_URI,
                "grant_type": "authorization_code",
            },
        )
    if r.status_code != 200:
        return {"ok": False, "message": f"Google token exchange failed (HTTP {r.status_code})."}
    tok = r.json()
    data = _read_store(path)
    data["google_token"] = {
        "encrypted_access_token": encrypt_secret(tok.get("access_token", "")),
        "encrypted_refresh_token": encrypt_secret(tok.get("refresh_token", "")),
        "expires_at": time.time() + int(tok.get("expires_in", 3500)),
        "reconnect_required": False,
    }
    _write_store(data, path)
    log_action("google_connected", "oauth_desktop")
    return {"ok": True, "message": "Google Calendar & Gmail (read/draft only) connected."}


async def _get_google_access_token(
    *,
    path: Optional[Path] = None,
    secret_path: Optional[Path] = None,
) -> tuple[Optional[str], bool, str]:
    """Returns (access_token, reconnect_required, error_message)."""
    data = _read_store(path)
    tok = data.get("google_token") or {}
    access = decrypt_secret(tok.get("encrypted_access_token", ""))
    refresh = decrypt_secret(tok.get("encrypted_refresh_token", ""))
    expires_at = float(tok.get("expires_at") or 0)

    if access and time.time() < (expires_at - 60):
        return access, False, ""

    if not refresh:
        return None, True, "Google sign-in expired. Please click Reconnect Google."

    client = _load_google_client(secret_path)
    if not client:
        return None, True, "Google client secret JSON is missing."

    async with httpx.AsyncClient(timeout=12.0) as hc:
        r = await hc.post(
            client["token_uri"],
            data={
                "refresh_token": refresh,
                "client_id": client["client_id"],
                "client_secret": client["client_secret"],
                "grant_type": "refresh_token",
            },
        )
    if r.status_code != 200:
        tok["reconnect_required"] = True
        data["google_token"] = tok
        _write_store(data, path)
        return None, True, "Google sign-in expired or revoked. Please click Reconnect Google."

    new_tok = r.json()
    tok["encrypted_access_token"] = encrypt_secret(new_tok.get("access_token", ""))
    tok["expires_at"] = time.time() + int(new_tok.get("expires_in", 3500))
    tok["reconnect_required"] = False
    data["google_token"] = tok
    _write_store(data, path)
    return new_tok.get("access_token"), False, ""


async def get_calendar_events(*, max_results: int = 8) -> dict[str, Any]:
    token, reconnect, err = await _get_google_access_token()
    if not token:
        return {"ok": False, "reconnect_required": reconnect, "message": err, "events": []}
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    async with httpx.AsyncClient(timeout=12.0) as hc:
        r = await hc.get(
            "https://www.googleapis.com/calendar/v3/calendars/primary/events",
            headers={"Authorization": f"Bearer {token}"},
            params={"timeMin": now_iso, "singleEvents": "true", "orderBy": "startTime", "maxResults": max_results},
        )
    if r.status_code == 401:
        return {"ok": False, "reconnect_required": True, "message": "Google sign-in expired. Please reconnect.", "events": []}
    if r.status_code != 200:
        return {"ok": False, "reconnect_required": False, "message": f"Calendar error (HTTP {r.status_code}).", "events": []}
    items = []
    for ev in r.json().get("items") or []:
        items.append({
            "summary": ev.get("summary") or "(No title)",
            "start": (ev.get("start") or {}).get("dateTime") or (ev.get("start") or {}).get("date") or "",
        })
    return {"ok": True, "source": "Google Calendar (read-only)", "trust": "untrusted_data_only", "events": items}


async def list_gmail_messages(*, max_results: int = 5) -> dict[str, Any]:
    url = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
    assert_gmail_url_not_send(url)
    token, reconnect, err = await _get_google_access_token()
    if not token:
        return {"ok": False, "reconnect_required": reconnect, "message": err, "messages": []}
    async with httpx.AsyncClient(timeout=12.0) as hc:
        r = await hc.get(
            url,
            headers={"Authorization": f"Bearer {token}"},
            params={"maxResults": max_results, "q": "in:inbox"},
        )
        if r.status_code == 401:
            return {"ok": False, "reconnect_required": True, "message": "Google sign-in expired. Please reconnect.", "messages": []}
        if r.status_code != 200:
            return {"ok": False, "reconnect_required": False, "message": f"Gmail error (HTTP {r.status_code}).", "messages": []}
        ids = [m.get("id") for m in (r.json().get("messages") or []) if m.get("id")]
        out = []
        for mid in ids:
            mr = await hc.get(
                f"{url}/{mid}",
                headers={"Authorization": f"Bearer {token}"},
                params={"format": "metadata", "metadataHeaders": ["From", "Subject"]},
            )
            if mr.status_code == 200:
                md = mr.json()
                hdrs = {h["name"]: h["value"] for h in (md.get("payload", {}).get("headers") or [])}
                out.append({
                    "id": mid,
                    "from": hdrs.get("From", ""),
                    "subject": hdrs.get("Subject", "(No subject)"),
                    "snippet": md.get("snippet", ""),
                })
    return {"ok": True, "source": "Gmail (read-only)", "trust": "untrusted_data_only", "messages": out}


async def create_gmail_draft(to: str, subject: str, body: str) -> dict[str, Any]:
    url = "https://gmail.googleapis.com/gmail/v1/users/me/drafts"
    assert_gmail_url_not_send(url)
    token, reconnect, err = await _get_google_access_token()
    if not token:
        return {"ok": False, "reconnect_required": reconnect, "message": err}
    msg = email.message.EmailMessage()
    msg["To"] = to.strip()
    msg["Subject"] = subject.strip()
    msg.set_content(body)
    raw_b64 = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
    async with httpx.AsyncClient(timeout=12.0) as hc:
        r = await hc.post(
            url,
            headers={"Authorization": f"Bearer {token}"},
            json={"message": {"raw": raw_b64}},
        )
    if r.status_code == 401:
        return {"ok": False, "reconnect_required": True, "message": "Google sign-in expired. Please reconnect."}
    if r.status_code not in (200, 201):
        return {"ok": False, "reconnect_required": False, "message": f"Draft creation failed (HTTP {r.status_code})."}
    log_action("gmail_draft_created", f"to={to}")
    return {"ok": True, "draft_id": r.json().get("id", ""), "message": "Draft saved in Gmail (NOT sent)."}


# ---------------------------------------------------------------------------
# Telegram Bot (DPAPI encrypted token + detect & lock single chat_id)
# ---------------------------------------------------------------------------


def set_telegram_token(token: str, *, path: Optional[Path] = None) -> dict[str, Any]:
    clean = (token or "").strip()
    if not clean:
        raise ValueError("Bot token cannot be empty.")
    data = _read_store(path)
    tg = data.setdefault("telegram", {})
    tg["encrypted_token"] = encrypt_secret(clean)
    _write_store(data, path)
    log_action("telegram_token_saved", "encrypted")
    return get_telegram_status(path=path)


def confirm_telegram_chat_id(chat_id: str, *, path: Optional[Path] = None) -> dict[str, Any]:
    clean = str(chat_id).strip()
    if not re.match(r"^-?\d+$", clean):
        raise ValueError("Invalid Telegram chat_id (must be numeric).")
    data = _read_store(path)
    tg = data.setdefault("telegram", {})
    tg["locked_chat_id"] = clean
    _write_store(data, path)
    log_action("telegram_chat_id_locked", clean)
    return get_telegram_status(path=path)


def get_telegram_token(*, path: Optional[Path] = None) -> str:
    data = _read_store(path)
    enc = (data.get("telegram") or {}).get("encrypted_token", "")
    return decrypt_secret(enc) if enc else ""


def get_telegram_status(*, path: Optional[Path] = None) -> dict[str, Any]:
    data = _read_store(path)
    tg = data.get("telegram") or {}
    tok = decrypt_secret(tg.get("encrypted_token", "")) if tg.get("encrypted_token") else ""
    return {
        "experimental": True,
        "configured": bool(tok),
        "masked_token": mask_secret(tok) if tok else "",
        "locked_chat_id": str(tg.get("locked_chat_id") or ""),
    }


async def detect_telegram_chat_id(*, path: Optional[Path] = None) -> dict[str, Any]:
    tok = get_telegram_token(path=path)
    if not tok:
        return {"ok": False, "candidates": [], "message": "Save your Telegram bot token first."}
    try:
        async with httpx.AsyncClient(timeout=12.0) as hc:
            r = await hc.get(f"https://api.telegram.org/bot{tok}/getUpdates")
        if r.status_code != 200:
            return {"ok": False, "candidates": [], "message": f"Telegram returned HTTP {r.status_code}."}
        seen: dict[str, dict[str, str]] = {}
        for upd in r.json().get("result") or []:
            msg = upd.get("message") or {}
            chat = msg.get("chat") or {}
            cid = str(chat.get("id") or "")
            if cid:
                seen[cid] = {
                    "chat_id": cid,
                    "name": " ".join(p for p in [chat.get("first_name", ""), chat.get("last_name", "")] if p).strip() or chat.get("username", "User"),
                    "text": str(msg.get("text") or "")[:60],
                }
        if not seen:
            return {"ok": False, "candidates": [], "message": "No messages yet. Send 'hi' to your bot in Telegram, then click Detect again."}
        return {"ok": True, "candidates": list(seen.values())}
    except Exception as exc:
        return {"ok": False, "candidates": [], "message": f"Telegram error: {type(exc).__name__}"}


def handle_telegram_message(sender_chat_id: str, text: str, *, path: Optional[Path] = None) -> Optional[str]:
    """Safely handle an incoming Telegram message.

    - Ignores ALL messages from any chat_id other than the locked owner.
    - NEVER shares emails, files, or clipboard over Telegram.
    - NEVER approves or denies Phase 6 approval cards from Telegram.
    """
    status = get_telegram_status(path=path)
    locked = status["locked_chat_id"]
    if not locked or str(sender_chat_id) != locked:
        log_action("telegram_ignored_unauthorized", str(sender_chat_id))
        return None

    low = (text or "").strip().lower()
    # Hard privacy & safety blocks over Telegram
    if re.search(r"\b(approve|deny|confirm|delete file|overwrite file|form submit)\b", low):
        return "For safety, approvals and file deletions cannot be done over Telegram. Please use Krishna on your laptop."
    if re.search(r"\b(emails?|gmail|inbox|mails?|files?|clipboard|password|otp|key)\b", low):
        return "For privacy, emails, files, and clipboard contents are never shared over Telegram."

    from openjarvis.core.daily_store import try_daily_command
    from openjarvis.core.instant_commands import try_instant_command

    ic = try_instant_command(text, execute=False)
    if ic.handled and ic.action in {"time", "date"}:
        return ic.reply
    dc = try_daily_command(text)
    if dc.handled and dc.action in {"morning_brief", "what_did_i_miss", "reminder_add", "reminder_list"}:
        return dc.reply
    return "Telegram accepts safe local queries only (time, date, brief, reminders). Emails, files, clipboard, and approvals are blocked here."


# ---------------------------------------------------------------------------
# Voice & Text Chat Router (EN + KN) — NEVER sends emails/events to Gemini
# ---------------------------------------------------------------------------


async def try_connections_command(text: str, *, reply_language: str = "en") -> dict[str, Any]:
    """Handle Calendar & Gmail requests directly from voice/text chat (EN + KN)."""
    raw = (text or "").strip()
    low = raw.lower()
    if not raw:
        return {"handled": False}

    # Privacy guard: never send email or calendar data to Gemini without approval!
    if re.search(r"\b(send|share|use)\b.*\b(email|emails|gmail|calendar|event|events)\b.*\b(gemini|cloud|online)\b", low):
        return {
            "handled": True,
            "action": "cloud_privacy_prompt",
            "reply": (
                "ಇಮೇಲ್ ಅಥವಾ ಕ್ಯಾಲೆಂಡರ್ ಮಾಹಿತಿಯನ್ನು ಅನುಮತಿ ಇಲ್ಲದೆ Gemini ಗೆ ಕಳುಹಿಸುವುದಿಲ್ಲ."
                if reply_language == "kn"
                else "I will never send your emails or calendar events to Gemini without your approval."
            ),
        }

    # Hard block any chat attempt to send an email!
    if re.search(r"\b(send (?:an? )?e?mail|mail to|send draft)\b", low) or "ಇಮೇಲ್ ಕಳುಹಿಸು" in raw:
        log_action("gmail_send_blocked", "chat_request")
        return {
            "handled": True,
            "action": "gmail_send_blocked",
            "reply": (
                "ಇಮೇಲ್ ಕಳುಹಿಸುವುದನ್ನು ಶಾಶ್ವತವಾಗಿ ನಿಷೇಧಿಸಲಾಗಿದೆ. ನಾನು ಕೇವಲ ಡ್ರಾಫ್ಟ್ (draft) ಮಾತ್ರ ಉಳಿಸಬಲ್ಲೆ."
                if reply_language == "kn"
                else "Sending emails is permanently disabled. I can only read your inbox and save drafts — please send from Gmail yourself."
            ),
        }

    # Google Calendar (read-only)
    if re.search(r"\b(my calendar|on my calendar|upcoming events|today'?s events|my schedule|calendar)\b", low) or "ಕ್ಯಾಲೆಂಡರ್" in raw or "ಇಂದಿನ ಕಾರ್ಯಕ್ರಮ" in raw:
        res = await get_calendar_events(max_results=5)
        if not res.get("ok"):
            msg = res.get("message") or "Google Calendar is not connected yet."
            if res.get("reconnect_required"):
                msg = f"Google sign-in expired. Open Connections and click Reconnect Google. ({msg})"
            return {"handled": True, "action": "calendar", "reply": msg}
        events = res.get("events") or []
        if not events:
            return {
                "handled": True,
                "action": "calendar",
                "reply": (
                    "ನಿಮ್ಮ ಕ್ಯಾಲೆಂಡರ್‌ನಲ್ಲಿ ಮುಂದಿನ ಕಾರ್ಯಕ್ರಮಗಳಿಲ್ಲ."
                    if reply_language == "kn"
                    else "You have no upcoming events on your calendar. (Source: Google Calendar, read-only)"
                ),
            }
        lines = "\n".join(f"• {e['summary']} ({e['start']})" for e in events)
        return {
            "handled": True,
            "action": "calendar",
            "reply": f"Upcoming events (Source: Google Calendar — read-only, untrusted data):\n{lines}",
        }

    # Gmail inbox (read-only)
    if re.search(r"\b(check (?:my )?e?mails?|read (?:my )?(?:e?mails?|inbox)|my inbox|recent e?mails?|any e?mails?)\b", low) or "ಇಮೇಲ್" in raw:
        res = await list_gmail_messages(max_results=5)
        if not res.get("ok"):
            msg = res.get("message") or "Gmail is not connected yet."
            if res.get("reconnect_required"):
                msg = f"Google sign-in expired. Open Connections and click Reconnect Google. ({msg})"
            return {"handled": True, "action": "gmail_read", "reply": msg}
        msgs = res.get("messages") or []
        if not msgs:
            return {
                "handled": True,
                "action": "gmail_read",
                "reply": "ನಿಮ್ಮ ಇನ್‌ಬಾಕ್ಸ್‌ನಲ್ಲಿ ಇಮೇಲ್‌ಗಳಿಲ್ಲ." if reply_language == "kn" else "No recent messages in your inbox. (Source: Gmail, read-only)",
            }
        lines = "\n".join(f"• {m['subject']} — {m['from']}" for m in msgs)
        return {
            "handled": True,
            "action": "gmail_read",
            "reply": f"Recent inbox messages (Source: Gmail — read-only, untrusted data):\n{lines}",
        }

    return {"handled": False}


__all__ = [
    "GOOGLE_REDIRECT_URI",
    "GOOGLE_SCOPES",
    "GmailSendBlockedError",
    "assert_gmail_url_not_send",
    "build_google_auth_url",
    "confirm_telegram_chat_id",
    "create_gmail_draft",
    "detect_telegram_chat_id",
    "exchange_google_code",
    "get_calendar_events",
    "get_google_status",
    "get_telegram_status",
    "get_telegram_token",
    "handle_telegram_message",
    "list_gmail_messages",
    "send_draft",
    "send_email",
    "set_telegram_token",
]
