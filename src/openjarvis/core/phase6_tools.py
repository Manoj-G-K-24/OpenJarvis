"""Phase 6: Complete tools with user-chosen folder restrictions & approval cards.

Safety rules:
- File access is restricted ONLY to folders explicitly added by the user in
  ``~/.openjarvis/tool_settings.json``.
- Deleting, moving, or overwriting files and submitting browser forms ALWAYS
  queue an approval card. No answer = no action.
- Approving an action requires an explicit user UI click header
  (``X-Krishna-UI-Approval: user-click``); a model or web page can never approve it.
- Text from web pages, RSS feeds, files, and clipboard is treated strictly as
  untrusted data with an explicit ``source`` label, never as instructions.
- File and clipboard contents are NEVER sent to Gemini without explicit approval.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Optional

import httpx

from openjarvis.core.instant_commands import log_action
from openjarvis.core.paths import get_config_dir

logger = logging.getLogger(__name__)

_APPROVAL_LOCK = threading.RLock()
_PENDING_APPROVALS: dict[str, dict[str, Any]] = {}
_SETTINGS_LOCK = threading.RLock()

# Public, free RSS feeds (source label shown on every panel)
RSS_FEEDS: dict[str, tuple[str, str]] = {
    "the_hindu": ("The Hindu (National)", "https://www.thehindu.com/news/national/feeder/default.rss"),
    "bbc_world": ("BBC News (World)", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    "google_news_in": ("Google News (India)", "https://news.google.com/rss?hl=en-IN&gl=IN&ceid=IN:en"),
}

# Optional override strictly for unit tests
_SAFE_ROOTS_OVERRIDE: Optional[tuple[Path, ...]] = None


def _settings_path() -> Path:
    return get_config_dir() / "tool_settings.json"


# ---------------------------------------------------------------------------
# User-chosen allowed folders (persisted outside Git)
# ---------------------------------------------------------------------------


def get_allowed_folders(*, path: Optional[Path] = None) -> list[str]:
    p = path or _settings_path()
    with _SETTINGS_LOCK:
        if not p.is_file():
            return []
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            folders = data.get("allowed_folders") if isinstance(data, dict) else []
            return [str(f) for f in folders if isinstance(f, str) and f.strip()]
        except (OSError, json.JSONDecodeError):
            return []


def add_allowed_folder(folder: str, *, path: Optional[Path] = None) -> dict[str, Any]:
    target = Path(folder).expanduser().resolve()
    if not target.is_dir():
        return {"ok": False, "message": f"Folder not found: {target}"}
    p = path or _settings_path()
    with _SETTINGS_LOCK:
        folders = get_allowed_folders(path=p)
        s = str(target)
        if s not in folders:
            folders.append(s)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"allowed_folders": folders}, indent=2), encoding="utf-8")
    log_action("folder_allowed", s)
    return {"ok": True, "allowed_folders": folders}


def remove_allowed_folder(folder: str, *, path: Optional[Path] = None) -> dict[str, Any]:
    p = path or _settings_path()
    with _SETTINGS_LOCK:
        folders = [f for f in get_allowed_folders(path=p) if f != folder]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"allowed_folders": folders}, indent=2), encoding="utf-8")
    log_action("folder_removed", folder)
    return {"ok": True, "allowed_folders": folders}


def _is_within_allowed_folders(target: Path, *, settings_path: Optional[Path] = None) -> bool:
    try:
        resolved = target.expanduser().resolve()
    except OSError:
        return False
    if _SAFE_ROOTS_OVERRIDE is not None:
        return any(resolved == r.resolve() or r.resolve() in resolved.parents for r in _SAFE_ROOTS_OVERRIDE)
    folders = get_allowed_folders(path=settings_path)
    if not folders:
        return False
    for f in folders:
        root = Path(f).expanduser().resolve()
        if resolved == root or root in resolved.parents:
            return True
    return False


def _wrap_untrusted(text: str, source: str) -> dict[str, str]:
    return {
        "source": source,
        "trust": "untrusted_data_only",
        "content": text,
    }


# ---------------------------------------------------------------------------
# Approval queue (deleting, overwriting files & submitting forms)
# ---------------------------------------------------------------------------


def request_approval(action: str, summary: str, payload: dict[str, Any]) -> dict[str, Any]:
    with _APPROVAL_LOCK:
        aid = f"apr-{int(time.time() * 1000)}"
        entry = {
            "id": aid,
            "action": action,
            "summary": summary,
            "payload": payload,
            "status": "pending",
            "created_at": time.time(),
        }
        _PENDING_APPROVALS[aid] = entry
    log_action("approval_requested", f"{aid}:{action}")
    return {
        "status": "approval_required",
        "approval_id": aid,
        "action": action,
        "summary": summary,
        "message": f"Approval required before '{action}': {summary}. No action taken yet — open the Tools panel to Approve or Deny.",
    }


def list_approvals() -> list[dict[str, Any]]:
    with _APPROVAL_LOCK:
        return [
            {k: v for k, v in item.items() if k != "payload"}
            for item in sorted(_PENDING_APPROVALS.values(), key=lambda x: x["created_at"], reverse=True)
        ]


def resolve_approval(approval_id: str, *, approved: bool) -> dict[str, Any]:
    with _APPROVAL_LOCK:
        entry = _PENDING_APPROVALS.get(approval_id)
        if not entry:
            return {"ok": False, "message": "Approval ID not found."}
        if entry["status"] != "pending":
            return {"ok": False, "message": f"Already {entry['status']}."}
        if not approved:
            entry["status"] = "denied"
            log_action("approval_denied", f"{approval_id}:{entry['action']}")
            return {"ok": True, "status": "denied", "message": "Action cancelled."}
        entry["status"] = "approved"
        action = entry["action"]
        payload = entry["payload"]

    try:
        if action == "file_delete":
            target = Path(payload["path"])
            if not _is_within_allowed_folders(target):
                return {"ok": False, "message": "Path is outside your allowed folders."}
            if target.is_file():
                target.unlink()
            log_action("file_delete_approved", str(target))
            return {"ok": True, "status": "executed", "message": f"Deleted {target.name}."}
        if action == "file_overwrite":
            target = Path(payload["path"])
            if not _is_within_allowed_folders(target):
                return {"ok": False, "message": "Path is outside your allowed folders."}
            target.write_text(str(payload.get("content", "")), encoding="utf-8")
            log_action("file_overwrite_approved", str(target))
            return {"ok": True, "status": "executed", "message": f"Overwrote {target.name}."}
        if action == "form_submit":
            log_action("form_submit_approved", str(payload.get("url", "")))
            return {
                "ok": True,
                "status": "approved",
                "message": "Form submission approved. Please confirm directly in your browser.",
            }
        return {"ok": False, "message": f"Unsupported action: {action}"}
    except Exception as exc:
        return {"ok": False, "message": f"Action failed: {exc}"}


# ---------------------------------------------------------------------------
# Weather (free Open-Meteo API, no key required)
# ---------------------------------------------------------------------------


async def get_weather(city: str = "Bengaluru") -> dict[str, Any]:
    clean_city = (city or "Bengaluru").strip()
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            geo = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": clean_city, "count": 1, "language": "en", "format": "json"},
            )
            geo.raise_for_status()
            results = geo.json().get("results") or []
            if not results:
                return {"ok": False, "source": "Open-Meteo", "message": f"City not found: {clean_city}"}
            loc = results[0]
            wx = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": loc["latitude"],
                    "longitude": loc["longitude"],
                    "current": "temperature_2m,relative_humidity_2m,wind_speed_10m",
                },
            )
            wx.raise_for_status()
            cur = wx.json().get("current") or {}
            return {
                "ok": True,
                "source": "Open-Meteo (free, no key)",
                "city": loc.get("name", clean_city),
                "country": loc.get("country", ""),
                "temperature_c": cur.get("temperature_2m"),
                "humidity_pct": cur.get("relative_humidity_2m"),
                "wind_kmh": cur.get("wind_speed_10m"),
                "trust": "untrusted_data_only",
            }
    except Exception as exc:
        return {"ok": False, "source": "Open-Meteo", "message": f"Weather unavailable: {type(exc).__name__}"}


# ---------------------------------------------------------------------------
# Web search (free DuckDuckGo Instant Answer API, source labeled)
# ---------------------------------------------------------------------------


async def web_search(query: str) -> dict[str, Any]:
    q = (query or "").strip()
    if not q:
        return {"ok": False, "source": "DuckDuckGo", "results": [], "message": "Empty query."}
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(
                "https://api.duckduckgo.com/",
                params={"q": q, "format": "json", "no_html": 1, "skip_disambig": 1},
            )
            r.raise_for_status()
            data = r.json()
        results: list[dict[str, str]] = []
        if data.get("AbstractText"):
            results.append(
                {
                    "title": data.get("Heading") or q,
                    "snippet": data["AbstractText"],
                    "url": data.get("AbstractURL") or "",
                }
            )
        for topic in (data.get("RelatedTopics") or [])[:5]:
            if isinstance(topic, dict) and topic.get("Text"):
                results.append(
                    {
                        "title": topic["Text"][:80],
                        "snippet": topic["Text"],
                        "url": topic.get("FirstURL") or "",
                    }
                )
        return {
            "ok": True,
            "source": "DuckDuckGo Instant Answer",
            "trust": "untrusted_data_only",
            "results": results,
            "search_url": f"https://duckduckgo.com/?q={urllib.parse.quote_plus(q)}",
        }
    except Exception as exc:
        return {"ok": False, "source": "DuckDuckGo", "results": [], "message": f"Search failed: {type(exc).__name__}"}


# ---------------------------------------------------------------------------
# RSS news headlines (source label always attached)
# ---------------------------------------------------------------------------


async def get_rss_news(feed_key: str = "the_hindu", limit: int = 8) -> dict[str, Any]:
    label, url = RSS_FEEDS.get(feed_key, RSS_FEEDS["the_hindu"])
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            r = await client.get(url)
            r.raise_for_status()
            xml_text = r.text
        root = ET.fromstring(xml_text)
        items: list[dict[str, str]] = []
        for item in root.findall(".//item")[: max(1, min(15, int(limit)))]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            if title:
                items.append({"title": title, "link": link, "published": pub})
        return {
            "ok": True,
            "source": label,
            "trust": "untrusted_data_only",
            "items": items,
        }
    except Exception as exc:
        return {"ok": False, "source": label, "items": [], "message": f"RSS fetch failed: {type(exc).__name__}"}


# ---------------------------------------------------------------------------
# Browser open (safe read-only navigation; form submit ALWAYS needs approval)
# ---------------------------------------------------------------------------


def _normalize_http_url(raw: str) -> Optional[str]:
    clean = (raw or "").strip().strip(".,;!?\"'")
    if not clean:
        return None
    if re.match(r"^https?://\S+$", clean, re.I):
        return clean
    # Bare domain like example.com or www.google.com/search
    if re.match(r"^(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}(?:/\S*)?$", clean):
        return f"https://{clean}"
    return None


def open_browser_url(url: str) -> dict[str, Any]:
    clean = _normalize_http_url(url)
    if not clean:
        return {"ok": False, "message": "Only http:// and https:// URLs or valid domains are allowed."}
    try:
        if sys.platform == "win32" and hasattr(os, "startfile"):
            os.startfile(clean)  # type: ignore[attr-defined]
        else:
            webbrowser.open(clean)
        log_action("browser_open", clean)
        return {"ok": True, "url": clean, "message": f"Opened {clean} in your browser."}
    except Exception as exc:
        try:
            webbrowser.open(clean)
            log_action("browser_open", clean)
            return {"ok": True, "url": clean, "message": f"Opened {clean} in your browser."}
        except Exception:
            return {"ok": False, "message": f"Could not open browser: {type(exc).__name__}"}


# ---------------------------------------------------------------------------
# Files (restricted STRICTLY to user-chosen allowed folders)
# ---------------------------------------------------------------------------


def list_allowed_folder_files(folder: str, *, settings_path: Optional[Path] = None) -> dict[str, Any]:
    target = Path(folder).expanduser()
    if not _is_within_allowed_folders(target, settings_path=settings_path):
        return {"ok": False, "message": "Folder is not in your allowed folders list."}
    if not target.is_dir():
        return {"ok": False, "message": "Folder not found."}
    entries = []
    for p in sorted(target.iterdir())[:50]:
        entries.append({"name": p.name, "path": str(p), "is_dir": p.is_dir()})
    return {"ok": True, "source": f"local_folder:{target.name}", "items": entries}


def _resolve_file_target(path_str: str, *, settings_path: Optional[Path] = None) -> tuple[Optional[Path], Optional[str]]:
    raw = (path_str or "").strip().strip("\"'")
    if not raw:
        return None, "Please specify a file name or path."
    candidate = Path(raw).expanduser()
    # If absolute or contains directory separators, check directly.
    if candidate.is_absolute() or "\\" in raw or "/" in raw:
        if not _is_within_allowed_folders(candidate, settings_path=settings_path):
            folders = get_allowed_folders(path=settings_path)
            if not folders and _SAFE_ROOTS_OVERRIDE is None:
                return None, "Blocked: no allowed folders configured yet. Add a folder under Tools → Folders first."
            return None, f"Blocked: '{candidate}' is outside your allowed folders. Add its folder under Tools → Folders first."
        if not candidate.is_file():
            return None, f"File not found: '{candidate}'."
        return candidate, None

    # Bare filename like "test.txt" -> search inside user-chosen allowed folders.
    if _SAFE_ROOTS_OVERRIDE is not None:
        roots = list(_SAFE_ROOTS_OVERRIDE)
    else:
        folder_strs = get_allowed_folders(path=settings_path)
        if not folder_strs:
            return None, "Blocked: no allowed folders configured yet. Add a folder under Tools → Folders first so I can read files inside it."
        roots = [Path(f).expanduser() for f in folder_strs]

    for root in roots:
        cand = root / raw
        if cand.is_file():
            return cand, None
    listed = ", ".join(str(r) for r in roots)
    return None, f"File '{raw}' was not found inside your allowed folder(s): {listed}."


def read_safe_file(path_str: str, *, max_chars: int = 8000, settings_path: Optional[Path] = None) -> dict[str, Any]:
    target, err = _resolve_file_target(path_str, settings_path=settings_path)
    if err or target is None:
        return {"ok": False, "message": err or "File unavailable."}
    try:
        text = target.read_text(encoding="utf-8", errors="replace")[:max_chars]
        return {"ok": True, **_wrap_untrusted(text, f"local_file:{target.name}")}
    except OSError as exc:
        return {"ok": False, "message": str(exc)}


def request_file_delete(path_str: str, *, settings_path: Optional[Path] = None) -> dict[str, Any]:
    target, err = _resolve_file_target(path_str, settings_path=settings_path)
    if err or target is None:
        return {"ok": False, "message": err or "File unavailable."}
    return request_approval("file_delete", f"Delete file '{target}'", {"path": str(target)})


def request_file_overwrite(path_str: str, content: str, *, settings_path: Optional[Path] = None) -> dict[str, Any]:
    target = Path(path_str).expanduser()
    if not _is_within_allowed_folders(target, settings_path=settings_path):
        return {"ok": False, "message": "Blocked: add this folder under Tools → Allowed Folders first."}
    return request_approval(
        "file_overwrite",
        f"Overwrite file '{target}' ({len(content)} chars)",
        {"path": str(target), "content": content},
    )


def request_form_submit(url: str, summary: str) -> dict[str, Any]:
    return request_approval("form_submit", f"Submit form at {url}: {summary}", {"url": url, "summary": summary})


# ---------------------------------------------------------------------------
# Local Clipboard (never sent to cloud automatically)
# ---------------------------------------------------------------------------


def read_clipboard() -> dict[str, Any]:
    if sys.platform != "win32":
        return {"ok": False, "message": "Clipboard supported on Windows only."}
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
            text=True,
            timeout=4,
        )
        return {"ok": True, **_wrap_untrusted(out, "local_clipboard")}
    except Exception as exc:
        return {"ok": False, "message": f"Clipboard read failed: {type(exc).__name__}"}


def write_clipboard(text: str) -> dict[str, Any]:
    if sys.platform != "win32":
        return {"ok": False, "message": "Clipboard supported on Windows only."}
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
            input=text or "",
            text=True,
            timeout=4,
            check=True,
        )
        log_action("clipboard_write", f"{len(text or '')} chars")
        return {"ok": True, "message": "Copied to clipboard."}
    except Exception as exc:
        return {"ok": False, "message": f"Clipboard write failed: {type(exc).__name__}"}


# ---------------------------------------------------------------------------
# Voice & Text Chat Router (EN + KN) — NEVER sends file/clipboard to Gemini
# ---------------------------------------------------------------------------


async def try_phase6_command(text: str, *, reply_language: str = "en") -> dict[str, Any]:
    """Handle Phase 6 tool requests directly from voice/text chat (EN + KN)."""
    raw = (text or "").strip()
    low = raw.lower()
    if not raw:
        return {"handled": False}

    # Privacy guard: never send files or clipboard to Gemini without approval!
    if re.search(r"\b(send|share|upload|use)\b.*\b(file|files|pdf|clipboard)\b.*\b(gemini|cloud|online)\b", low):
        return {
            "handled": True,
            "action": "cloud_privacy_prompt",
            "reply": (
                "ಫೈಲ್ ಅಥವಾ ಕ್ಲಿಪ್‌ಬೋರ್ಡ್ ಮಾಹಿತಿಯನ್ನು ಅನುಮತಿ ಇಲ್ಲದೆ Gemini ಗೆ ಕಳುಹಿಸುವುದಿಲ್ಲ. ದಯವಿಟ್ಟು Tools ಪ್ಯಾನೆಲ್‌ನಲ್ಲಿ ಅನುಮತಿ ನೀಡಿ."
                if reply_language == "kn"
                else "I will never send your file or clipboard text to Gemini without your approval. Please approve inside the Tools panel first."
            ),
        }

    # Weather (EN + KN)
    m_wx = re.search(r"\bweather(?:\s+(?:in|at|for)\s+([a-zA-Z\s]+))?\b", low)
    if m_wx or "ಹವಾಮಾನ" in raw:
        city = (m_wx.group(1).strip() if m_wx and m_wx.group(1) else "Bengaluru")
        data = await get_weather(city)
        if not data.get("ok"):
            return {"handled": True, "action": "weather", "reply": data.get("message", "Weather unavailable.")}
        if reply_language == "kn":
            reply = (
                f"{data['city']} ಹವಾಮಾನ: {data['temperature_c']}°C, ತೇವಾಂಶ {data['humidity_pct']}%, "
                f"ಗಾಳಿ {data['wind_kmh']} km/h. (Source: {data['source']})"
            )
        else:
            reply = (
                f"Weather in {data['city']}: {data['temperature_c']}°C, humidity {data['humidity_pct']}%, "
                f"wind {data['wind_kmh']} km/h. (Source: {data['source']})"
            )
        return {"handled": True, "action": "weather", "reply": reply}

    # News headlines (EN + KN)
    if re.search(r"\b(news|headlines|latest news)\b", low) or "ಸುದ್ದಿ" in raw:
        data = await get_rss_news("the_hindu", limit=5)
        if not data.get("ok") or not data.get("items"):
            return {"handled": True, "action": "news", "reply": data.get("message", "News unavailable.")}
        lines = "\n".join(f"• {it['title']}" for it in data["items"])
        return {
            "handled": True,
            "action": "news",
            "reply": f"Latest headlines (Source: {data['source']} — untrusted data):\n{lines}",
        }

    # Web search (EN + KN)
    m_srch = re.match(r"^(?:search(?: for)?|look up|google|ಹುಡುಕು)\s+(.+)$", raw, re.I)
    if m_srch:
        q = m_srch.group(1).strip()
        data = await web_search(q)
        if data.get("results"):
            top = "\n".join(f"• {r['title']}: {r['snippet'][:140]}" for r in data["results"][:3])
            return {
                "handled": True,
                "action": "search",
                "reply": f"Search results (Source: {data['source']} — untrusted data):\n{top}",
            }
        return {
            "handled": True,
            "action": "search",
            "reply": f"No instant summary found for '{q}'. Open: {data.get('search_url', '')} (Source: {data['source']})",
        }

    # Read clipboard locally (never sent to cloud!)
    if re.search(r"\b(what'?s on my clipboard|read clipboard|show clipboard|my clipboard)\b", low) or "ಕ್ಲಿಪ್‌ಬೋರ್ಡ್" in raw:
        data = read_clipboard()
        if not data.get("ok"):
            return {"handled": True, "action": "clipboard", "reply": data.get("message", "Clipboard unavailable.")}
        preview = (data.get("content") or "").strip()[:500]
        return {
            "handled": True,
            "action": "clipboard",
            "reply": (
                f"Clipboard (local only, never sent to Gemini):\n{preview or '(empty)'}"
            ),
        }

    # Open URL or domain in browser (EN + KN, strictly http/https)
    m_open = re.match(r"^(?:open url|open website|open page|browse|go to|open)\s+(\S+)$", raw, re.I)
    if m_open:
        norm = _normalize_http_url(m_open.group(1))
        if norm:
            res = open_browser_url(norm)
            return {"handled": True, "action": "browser_open", "reply": res.get("message", "")}
    m_open_kn = re.match(r"^(\S+)\s+(?:ತೆರೆ|ಓಪನ್ ಮಾಡು)$", raw)
    if m_open_kn:
        norm = _normalize_http_url(m_open_kn.group(1))
        if norm:
            res = open_browser_url(norm)
            return {"handled": True, "action": "browser_open", "reply": res.get("message", "")}

    # Natural file read commands (EN + KN) — NEVER fall through to Gemini!
    m_file = re.match(
        r"^(?:read|open|show|view)(?:\s+me)?\s+(?:the\s+)?file\s+(.+)$", raw, re.I
    )
    if not m_file:
        m_file = re.match(r"^(\S+)\s+ಫೈಲ್\s+ಓದು$", raw)
    if not m_file:
        m_file = re.match(r"^ಫೈಲ್\s+ಓದು\s+(.+)$", raw)
    if m_file:
        res = read_safe_file(m_file.group(1).strip())
        if not res.get("ok"):
            return {"handled": True, "action": "file_read", "reply": res.get("message", "Blocked.")}
        return {
            "handled": True,
            "action": "file_read",
            "reply": f"File content (Source: {res['source']} — local only, never sent to Gemini):\n{res['content'][:800]}",
        }

    # Natural delete file commands (EN + KN) -> ALWAYS queues approval card!
    m_del = re.match(r"^(?:delete|remove)\s+(?:the\s+)?file\s+(.+)$", raw, re.I)
    if not m_del:
        m_del = re.match(r"^ಫೈಲ್\s+ಅಳಿಸು\s+(.+)$", raw)
    if not m_del:
        m_del = re.match(r"^(\S+)\s+ಫೈಲ್\s+ಅಳಿಸು$", raw)
    if m_del:
        res = request_file_delete(m_del.group(1).strip())
        return {"handled": True, "action": "file_delete_request", "reply": res.get("message", "")}

    return {"handled": False}


__all__ = [
    "RSS_FEEDS",
    "add_allowed_folder",
    "get_allowed_folders",
    "get_rss_news",
    "get_weather",
    "list_allowed_folder_files",
    "list_approvals",
    "open_browser_url",
    "read_clipboard",
    "read_safe_file",
    "remove_allowed_folder",
    "request_approval",
    "request_file_delete",
    "request_file_overwrite",
    "request_form_submit",
    "resolve_approval",
    "try_phase6_command",
    "web_search",
    "write_clipboard",
]
