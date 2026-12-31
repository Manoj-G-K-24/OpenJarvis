"""Phase 4: Instant commands without the LLM (English + Kannada).

Safety rules:
- Strictly allowlisted apps only (never executes arbitrary shell commands).
- Logs every executed action to ``~/.openjarvis/action_log.jsonl`` with
  automatic redaction of secrets, OTPs, passwords, and card numbers.
- Zero network calls; works 100% offline.
"""

from __future__ import annotations

import ctypes
import datetime as _dt
import json
import logging
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from openjarvis.core.paths import get_config_dir

logger = logging.getLogger(__name__)

# Strict allowlist of desktop apps that may be opened or closed by voice/text.
ALLOWED_APPS: dict[str, tuple[str, str]] = {
    "notepad": ("notepad.exe", "notepad.exe"),
    "calculator": ("calc.exe", "CalculatorApp.exe"),
    "calc": ("calc.exe", "CalculatorApp.exe"),
    "explorer": ("explorer.exe", "explorer.exe"),
    "files": ("explorer.exe", "explorer.exe"),
    "chrome": ("chrome.exe", "chrome.exe"),
    "edge": ("msedge.exe", "msedge.exe"),
    "settings": ("ms-settings:", "SystemSettings.exe"),
    "vscode": ("code", "Code.exe"),
    "vs code": ("code", "Code.exe"),
    "terminal": ("wt.exe", "WindowsTerminal.exe"),
}

# Windows virtual-key codes for volume & media controls
_VK_VOLUME_MUTE = 0xAD
_VK_VOLUME_DOWN = 0xAE
_VK_VOLUME_UP = 0xAF
_VK_MEDIA_NEXT_TRACK = 0xB0
_VK_MEDIA_PREV_TRACK = 0xB1
_VK_MEDIA_PLAY_PAUSE = 0xB3
_KEYEVENTF_KEYUP = 0x0002

_REDACT_PATTERNS = (
    re.compile(r"(?i)\b(password|passwd|pwd|otp|pin|api[_ -]?key|secret|token)\s*[:=]\s*\S+"),
    re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bsk-[0-9A-Za-z_-]{16,}\b"),
)

_TIMERS_LOCK = threading.RLock()
_ACTIVE_TIMERS: list[dict[str, Any]] = []


@dataclass(slots=True)
class CommandResult:
    handled: bool
    action: str = ""
    reply: str = ""
    ui_control: str = ""  # "stop" | "pause" | "resume" | "clear" | ""


def redact_sensitive(text: str) -> str:
    cleaned = text or ""
    for pat in _REDACT_PATTERNS:
        cleaned = pat.sub("[REDACTED]", cleaned)
    return cleaned


def log_action(action: str, detail: str = "", *, path: Optional[Path] = None) -> None:
    log_path = path or (get_config_dir() / "action_log.jsonl")
    entry = {
        "ts": _dt.datetime.now().isoformat(timespec="seconds"),
        "action": action,
        "detail": redact_sensitive(detail),
    }
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as exc:
        logger.debug("Could not write action log: %s", exc)


def _tap_vk(vk: int, repeat: int = 1) -> bool:
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    for _ in range(max(1, repeat)):
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)
    return True


def _set_brightness(level: int) -> bool:
    if sys.platform != "win32":
        return False
    bounded = max(10, min(100, int(level)))
    cmd = (
        f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods)"
        f".WmiSetBrightness(1, {bounded})"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            check=False,
            timeout=4,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except Exception:
        return False


def _lock_workstation() -> bool:
    if sys.platform != "win32":
        return False
    return bool(ctypes.windll.user32.LockWorkStation())


def _open_app(app_key: str) -> bool:
    exe, _ = ALLOWED_APPS[app_key]
    if sys.platform != "win32":
        return False
    try:
        if exe.startswith("ms-"):
            subprocess.Popen(["cmd", "/c", "start", "", exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def _close_app(app_key: str) -> bool:
    _, proc_name = ALLOWED_APPS[app_key]
    if sys.platform != "win32":
        return False
    try:
        subprocess.run(
            ["taskkill", "/IM", proc_name, "/F"],
            check=False,
            timeout=4,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except Exception:
        return False


def start_timer(seconds: int, label: str = "Timer") -> dict[str, Any]:
    secs = max(1, min(86400, int(seconds)))
    ends_at = time.time() + secs
    entry: dict[str, Any] = {
        "id": f"t-{int(ends_at * 1000)}",
        "label": label,
        "seconds": secs,
        "ends_at": ends_at,
        "done": False,
    }
    with _TIMERS_LOCK:
        _ACTIVE_TIMERS.append(entry)

    def _finish() -> None:
        with _TIMERS_LOCK:
            entry["done"] = True
        log_action("timer_done", f"{label} ({secs}s)")

    t = threading.Timer(secs, _finish)
    t.daemon = True
    t.start()
    return entry


def list_timers() -> list[dict[str, Any]]:
    now = time.time()
    with _TIMERS_LOCK:
        out = []
        for t in _ACTIVE_TIMERS:
            rem = max(0, round(t["ends_at"] - now))
            out.append({**t, "remaining_seconds": rem})
        return out


def _fmt_time(lang: str) -> str:
    now = _dt.datetime.now()
    tstr = now.strftime("%I:%M %p").lstrip("0")
    if lang == "kn":
        return f"ಈಗ ಸಮಯ {tstr}."
    return f"It's {tstr}."


def _fmt_date(lang: str) -> str:
    now = _dt.datetime.now()
    dstr = now.strftime("%A, %d %B %Y")
    if lang == "kn":
        return f"ಇಂದಿನ ದಿನಾಂಕ {dstr}."
    return f"Today is {dstr}."


def try_instant_command(
    text: str,
    *,
    reply_language: str = "en",
    execute: bool = True,
) -> CommandResult:
    """Match and optionally execute a no-LLM instant command (EN + KN)."""
    raw = (text or "").strip()
    low = re.sub(r"[.!?,]+$", "", raw.lower()).strip()
    if not low:
        return CommandResult(handled=False)

    # 1. UI Control words
    if low in {"stop", "quiet", "silence", "ನಿಲ್ಲಿಸು", "ನಿಲ್ಲಿ", "ಸಾಕು"}:
        if execute:
            log_action("control_stop", raw)
        return CommandResult(True, "control_stop", "ನಿಲ್ಲಿಸಿದೆ." if reply_language == "kn" else "Stopped.", "stop")
    if low in {"pause", "hold", "ತಡೆ"}:
        if execute:
            log_action("control_pause", raw)
        return CommandResult(True, "control_pause", "ತಡೆಹಿಡಿದಿದ್ದೇನೆ." if reply_language == "kn" else "Paused.", "pause")
    if low in {"resume", "continue", "ಮುಂದುವರಿಸು"}:
        if execute:
            log_action("control_resume", raw)
        return CommandResult(True, "control_resume", "ಮುಂದುವರಿಸುತ್ತಿದ್ದೇನೆ." if reply_language == "kn" else "Resumed.", "resume")
    if low in {"clear", "clear chat", "clear transcript", "ಅಳಿಸು", "ಕ್ಲಿಯರ್"}:
        if execute:
            log_action("control_clear", raw)
        return CommandResult(True, "control_clear", "ಚಾಟ್ ಕ್ಲಿಯರ್ ಮಾಡಿದೆ." if reply_language == "kn" else "Cleared.", "clear")

    # 2. Time & Date
    if re.search(r"\b(what time|current time|time is it|time now)\b", low) or low in {"time", "ಸಮಯ", "ಸಮಯ ಎಷ್ಟು", "ಟೈಮ್ ಎಷ್ಟು"}:
        if execute:
            log_action("time", raw)
        return CommandResult(True, "time", _fmt_time(reply_language))
    if re.search(r"\b(what date|today'?s date|date today|what day is it)\b", low) or low in {"date", "ದಿನಾಂಕ", "ಇಂದಿನ ದಿನಾಂಕ"}:
        if execute:
            log_action("date", raw)
        return CommandResult(True, "date", _fmt_date(reply_language))

    # 3. Lock screen
    if re.search(r"\block (my )?(pc|laptop|screen|computer)\b", low) or low in {"lock", "ಲಾಕ್", "ಸ್ಕ್ರೀನ್ ಲಾಕ್"}:
        if execute:
            _lock_workstation()
            log_action("lock_screen", raw)
        return CommandResult(True, "lock_screen", "ಸ್ಕ್ರೀನ್ ಲಾಕ್ ಮಾಡುತ್ತಿದ್ದೇನೆ." if reply_language == "kn" else "Locking your screen.")

    # 4. Volume & Mute
    if re.search(r"\b(volume up|increase volume|louder|turn up)\b", low) or "ಶಬ್ದ ಹೆಚ್ಚು" in low:
        if execute:
            _tap_vk(_VK_VOLUME_UP, repeat=5)
            log_action("volume_up", raw)
        return CommandResult(True, "volume_up", "ಶಬ್ದ ಹೆಚ್ಚಿಸಿದೆ." if reply_language == "kn" else "Volume turned up.")
    if re.search(r"\b(volume down|decrease volume|quieter|turn down)\b", low) or "ಶಬ್ದ ಕಡಿಮೆ" in low:
        if execute:
            _tap_vk(_VK_VOLUME_DOWN, repeat=5)
            log_action("volume_down", raw)
        return CommandResult(True, "volume_down", "ಶಬ್ದ ಕಡಿಮೆ ಮಾಡಿದೆ." if reply_language == "kn" else "Volume turned down.")
    if re.search(r"\b(mute|unmute)\b", low) or "ಮ್ಯೂಟ್" in low:
        if execute:
            _tap_vk(_VK_VOLUME_MUTE, repeat=1)
            log_action("volume_mute", raw)
        return CommandResult(True, "volume_mute", "ಮ್ಯೂಟ್ ಬದಲಾಯಿಸಿದೆ." if reply_language == "kn" else "Toggled mute.")

    # 5. Media keys
    if re.search(r"\b(next song|next track|skip song)\b", low) or "ಮುಂದಿನ ಹಾಡು" in low:
        if execute:
            _tap_vk(_VK_MEDIA_NEXT_TRACK)
            log_action("media_next", raw)
        return CommandResult(True, "media_next", "ಮುಂದಿನ ಹಾಡು." if reply_language == "kn" else "Next track.")
    if re.search(r"\b(previous song|previous track|last song)\b", low) or "ಹಿಂದಿನ ಹಾಡು" in low:
        if execute:
            _tap_vk(_VK_MEDIA_PREV_TRACK)
            log_action("media_prev", raw)
        return CommandResult(True, "media_prev", "ಹಿಂದಿನ ಹಾಡು." if reply_language == "kn" else "Previous track.")
    if re.search(r"\b(play music|pause music|play pause)\b", low):
        if execute:
            _tap_vk(_VK_MEDIA_PLAY_PAUSE)
            log_action("media_play_pause", raw)
        return CommandResult(True, "media_play_pause", "ಮೀಡಿಯಾ ಬದಲಾಯಿಸಿದೆ." if reply_language == "kn" else "Toggled media playback.")

    # 6. Brightness
    m_br = re.search(r"\bbrightness (?:to )?(\d{1,3})\b", low)
    if m_br:
        lvl = max(10, min(100, int(m_br.group(1))))
        if execute:
            _set_brightness(lvl)
            log_action("brightness_set", f"{lvl}%")
        return CommandResult(True, "brightness_set", f"ಬ್ರೈಟ್‌ನೆಸ್ {lvl}% ಸೆಟ್ ಮಾಡಿದೆ." if reply_language == "kn" else f"Brightness set to {lvl}%.")
    if re.search(r"\b(brightness up|increase brightness|brighter)\b", low):
        if execute:
            _set_brightness(80)
            log_action("brightness_up", raw)
        return CommandResult(True, "brightness_up", "ಬ್ರೈಟ್‌ನೆಸ್ ಹೆಚ್ಚಿಸಿದೆ." if reply_language == "kn" else "Brightness increased.")
    if re.search(r"\b(brightness down|decrease brightness|dimmer)\b", low):
        if execute:
            _set_brightness(35)
            log_action("brightness_down", raw)
        return CommandResult(True, "brightness_down", "ಬ್ರೈಟ್‌ನೆಸ್ ಕಡಿಮೆ ಮಾಡಿದೆ." if reply_language == "kn" else "Brightness decreased.")

    # 7. Timers
    m_tm = re.search(r"(?:set (?:a )?)?timer (?:for )?(\d+)\s*(second|seconds|sec|minute|minutes|min|hour|hours|hr|ನಿಮಿಷ|ಸೆಕೆಂಡ್)", low)
    if m_tm:
        qty = int(m_tm.group(1))
        unit = m_tm.group(2)
        if unit in {"minute", "minutes", "min", "ನಿಮಿಷ"}:
            secs = qty * 60
        elif unit in {"hour", "hours", "hr"}:
            secs = qty * 3600
        else:
            secs = qty
        if execute:
            start_timer(secs, label=f"{qty} {unit}")
            log_action("timer_start", f"{qty} {unit}")
        return CommandResult(
            True,
            "timer_start",
            f"{qty} {unit} ಟೈಮರ್ ಶುರು ಮಾಡಿದ್ದೇನೆ." if reply_language == "kn" else f"Timer set for {qty} {unit}.",
        )

    # 8. Open / Close allowlisted apps
    m_open = re.match(r"^(?:open|launch|start)\s+([a-z ]+)$", low)
    if m_open:
        app_key = m_open.group(1).strip()
        if app_key in ALLOWED_APPS:
            if execute:
                _open_app(app_key)
                log_action("open_app", app_key)
            return CommandResult(
                True,
                "open_app",
                f"{app_key} ತೆರೆಯುತ್ತಿದ್ದೇನೆ." if reply_language == "kn" else f"Opening {app_key}.",
            )
    m_close = re.match(r"^(?:close|quit|exit)\s+([a-z ]+)$", low)
    if m_close:
        app_key = m_close.group(1).strip()
        if app_key in ALLOWED_APPS:
            if execute:
                _close_app(app_key)
                log_action("close_app", app_key)
            return CommandResult(
                True,
                "close_app",
                f"{app_key} ಮುಚ್ಚುತ್ತಿದ್ದೇನೆ." if reply_language == "kn" else f"Closing {app_key}.",
            )

    return CommandResult(handled=False)


__all__ = [
    "ALLOWED_APPS",
    "CommandResult",
    "list_timers",
    "log_action",
    "redact_sensitive",
    "start_timer",
    "try_instant_command",
]
