"""Phase 6: Tools (weather, web search, files, clipboard, browser, RSS news, study helper).

Safety rules:
- Deleting, moving, or overwriting files ALWAYS creates a pending approval
  request — never executed without explicit user approval ("yes").
- Submitting browser forms ALWAYS creates a pending approval request.
- Text from web pages, RSS feeds, and files is returned strictly as untrusted
  data with an explicit ``source`` label, never as instructions.
- Clipboard contents stay local and are never sent to cloud models automatically.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Optional

import httpx

from openjarvis.core.instant_commands import log_action

logger = logging.getLogger(__name__)

_APPROVAL_LOCK = threading.RLock()
_PENDING_APPROVALS: dict[str, dict[str, Any]] = {}

# Public, free RSS feeds (source label shown on every panel)
RSS_FEEDS: dict[str, tuple[str, str]] = {
    "bbc_world": ("BBC News (World)", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    "the_hindu": ("The Hindu (National)", "https://www.thehindu.com/news/national/feeder/default.rss"),
    "google_news_in": ("Google News (India)", "https://news.google.com/rss?hl=en-IN&gl=IN&ceid=IN:en"),
}

# Only allow file operations under user home or workspace root by default
_SAFE_ROOTS = (Path.home(), Path("D:/JARVIS"))


def _is_within_safe_roots(target: Path) -> bool:
    try:
        resolved = target.expanduser().resolve()
        return any(resolved == r.resolve() or r.resolve() in resolved.parents for r in _SAFE_ROOTS)
    except OSError:
        return False


def _wrap_untrusted(text: str, source: str) -> dict[str, str]:
    return {
        "source": source,
        "trust": "untrusted_data_only",
        "content": text,
    }


# ---------------------------------------------------------------------------
# Approval queue (deleting, overwriting, moving files & submitting forms)
# ---------------------------------------------------------------------------


def request_approval(action: str, summary: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Queue a destructive or sensitive action awaiting explicit user approval."""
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
        "message": f"Approval required before '{action}': {summary}. No action taken yet.",
    }


def list_approvals() -> list[dict[str, Any]]:
    with _APPROVAL_LOCK:
        return [
            {k: v for k, v in item.items() if k != "payload"}
            for item in _PENDING_APPROVALS.values()
        ]


def resolve_approval(approval_id: str, *, approved: bool) -> dict[str, Any]:
    """Approve or deny a queued Phase 6 action. No answer / deny = no action."""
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

    # Execute strictly approved action
    try:
        if action == "file_delete":
            target = Path(payload["path"])
            if not _is_within_safe_roots(target):
                return {"ok": False, "message": "Path outside allowed directories."}
            if target.is_file():
                target.unlink()
            log_action("file_delete_approved", str(target))
            return {"ok": True, "status": "executed", "message": f"Deleted {target.name}."}
        if action == "file_overwrite":
            target = Path(payload["path"])
            if not _is_within_safe_roots(target):
                return {"ok": False, "message": "Path outside allowed directories."}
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
            lat, lon = loc["latitude"], loc["longitude"]
            wx = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code",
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
# Files (read allowed; delete & overwrite ALWAYS require approval)
# ---------------------------------------------------------------------------


def read_safe_file(path_str: str, *, max_chars: int = 8000) -> dict[str, Any]:
    target = Path(path_str).expanduser()
    if not _is_within_safe_roots(target):
        return {"ok": False, "message": "Path outside allowed directories."}
    if not target.is_file():
        return {"ok": False, "message": "File not found."}
    try:
        text = target.read_text(encoding="utf-8", errors="replace")[:max_chars]
        return {"ok": True, **_wrap_untrusted(text, f"local_file:{target.name}")}
    except OSError as exc:
        return {"ok": False, "message": str(exc)}


def request_file_delete(path_str: str) -> dict[str, Any]:
    target = Path(path_str).expanduser()
    if not _is_within_safe_roots(target):
        return {"ok": False, "message": "Path outside allowed directories."}
    return request_approval("file_delete", f"Delete file '{target}'", {"path": str(target)})


def request_file_overwrite(path_str: str, content: str) -> dict[str, Any]:
    target = Path(path_str).expanduser()
    if not _is_within_safe_roots(target):
        return {"ok": False, "message": "Path outside allowed directories."}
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


__all__ = [
    "RSS_FEEDS",
    "get_rss_news",
    "get_weather",
    "list_approvals",
    "read_clipboard",
    "read_safe_file",
    "request_approval",
    "request_file_delete",
    "request_file_overwrite",
    "request_form_submit",
    "resolve_approval",
    "web_search",
    "write_clipboard",
]
