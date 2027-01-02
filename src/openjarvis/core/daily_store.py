"""Phase 5: Local-only memory, notes, reminders, morning brief, and persona settings.

Privacy & safety rules:
- Everything is stored ONLY on this laptop in ``~/.openjarvis/daily_store.db``.
- Remember something ONLY when the user explicitly asks to remember it.
- NEVER send memories or notes to Gemini/cloud without explicit user approval.
- Reminders fire while the server is running, and overdue unfired reminders are
  flagged as ``missed`` when the server restarts.
- Works in both English and Kannada.
"""

from __future__ import annotations

import datetime as _dt
import logging
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from openjarvis.core.instant_commands import log_action
from openjarvis.core.paths import get_config_dir

logger = logging.getLogger(__name__)

_DB_LOCK = threading.RLock()
_SCHED_LOCK = threading.RLock()
_SCHED_THREAD: Optional[threading.Thread] = None
_SCHED_STOP = threading.Event()

ALLOWED_TONES = ("warm_friend", "concise", "formal")
ALLOWED_LENGTHS = ("short", "medium", "detailed")


def _default_db_path() -> Path:
    return get_config_dir() / "daily_store.db"


def _connect(path: Optional[Path] = None) -> sqlite3.Connection:
    db_path = path or _default_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content TEXT NOT NULL,
            due_at REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',  -- pending | fired | missed | done
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS profile (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def _now_iso() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Persona / user settings (what to call me, tone, answer length)
# ---------------------------------------------------------------------------


def get_profile(path: Optional[Path] = None) -> dict[str, str]:
    with _DB_LOCK:
        conn = _connect(path)
        try:
            rows = conn.execute("SELECT key, value FROM profile").fetchall()
            data = {r["key"]: r["value"] for r in rows}
        finally:
            conn.close()
    tone = data.get("tone", "warm_friend")
    length = data.get("answer_length", "short")
    return {
        "user_name": data.get("user_name", ""),
        "tone": tone if tone in ALLOWED_TONES else "warm_friend",
        "answer_length": length if length in ALLOWED_LENGTHS else "short",
    }


def set_profile(
    *,
    user_name: Optional[str] = None,
    tone: Optional[str] = None,
    answer_length: Optional[str] = None,
    path: Optional[Path] = None,
) -> dict[str, str]:
    if tone is not None and tone not in ALLOWED_TONES:
        raise ValueError(f"Unsupported tone: {tone}")
    if answer_length is not None and answer_length not in ALLOWED_LENGTHS:
        raise ValueError(f"Unsupported answer_length: {answer_length}")
    with _DB_LOCK:
        conn = _connect(path)
        try:
            if user_name is not None:
                conn.execute(
                    "INSERT INTO profile(key, value) VALUES('user_name', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (user_name.strip()[:80],),
                )
            if tone is not None:
                conn.execute(
                    "INSERT INTO profile(key, value) VALUES('tone', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (tone,),
                )
            if answer_length is not None:
                conn.execute(
                    "INSERT INTO profile(key, value) VALUES('answer_length', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (answer_length,),
                )
            conn.commit()
        finally:
            conn.close()
    return get_profile(path)


def format_persona_prompt(path: Optional[Path] = None) -> str:
    p = get_profile(path)
    parts: list[str] = []
    if p["user_name"]:
        parts.append(f"Address the user as {p['user_name']}.")
    tone_map = {
        "warm_friend": "Speak like a warm, helpful friend.",
        "concise": "Be direct and concise.",
        "formal": "Be polite and formal.",
    }
    len_map = {
        "short": "Keep replies brief (1-3 short sentences).",
        "medium": "Keep replies clear and moderate in length.",
        "detailed": "Give thorough, detailed explanations.",
    }
    parts.append(tone_map[p["tone"]])
    parts.append(len_map[p["answer_length"]])
    return " ".join(parts)


# ---------------------------------------------------------------------------
# Memories (explicitly saved ONLY when user asks)
# ---------------------------------------------------------------------------


def add_memory(content: str, *, path: Optional[Path] = None) -> dict[str, Any]:
    text = (content or "").strip()
    if not text:
        raise ValueError("Memory content cannot be empty.")
    ts = _now_iso()
    with _DB_LOCK:
        conn = _connect(path)
        try:
            cur = conn.execute(
                "INSERT INTO memories(content, created_at, updated_at) VALUES(?, ?, ?)",
                (text, ts, ts),
            )
            conn.commit()
            mid = int(cur.lastrowid)
        finally:
            conn.close()
    log_action("memory_add", f"#{mid}")
    return {"id": mid, "content": text, "created_at": ts, "updated_at": ts}


def list_memories(*, path: Optional[Path] = None) -> list[dict[str, Any]]:
    with _DB_LOCK:
        conn = _connect(path)
        try:
            rows = conn.execute(
                "SELECT id, content, created_at, updated_at FROM memories ORDER BY id DESC"
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def update_memory(memory_id: int, content: str, *, path: Optional[Path] = None) -> bool:
    text = (content or "").strip()
    if not text:
        raise ValueError("Memory content cannot be empty.")
    with _DB_LOCK:
        conn = _connect(path)
        try:
            cur = conn.execute(
                "UPDATE memories SET content=?, updated_at=? WHERE id=?",
                (text, _now_iso(), int(memory_id)),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def delete_memory(memory_id: int, *, path: Optional[Path] = None) -> bool:
    with _DB_LOCK:
        conn = _connect(path)
        try:
            cur = conn.execute("DELETE FROM memories WHERE id=?", (int(memory_id),))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Notes
# ---------------------------------------------------------------------------


def add_note(content: str, *, title: str = "", path: Optional[Path] = None) -> dict[str, Any]:
    text = (content or "").strip()
    if not text:
        raise ValueError("Note content cannot be empty.")
    ts = _now_iso()
    with _DB_LOCK:
        conn = _connect(path)
        try:
            cur = conn.execute(
                "INSERT INTO notes(title, content, created_at, updated_at) VALUES(?, ?, ?, ?)",
                ((title or "").strip(), text, ts, ts),
            )
            conn.commit()
            nid = int(cur.lastrowid)
        finally:
            conn.close()
    log_action("note_add", f"#{nid}")
    return {"id": nid, "title": title.strip(), "content": text, "created_at": ts, "updated_at": ts}


def list_notes(*, path: Optional[Path] = None) -> list[dict[str, Any]]:
    with _DB_LOCK:
        conn = _connect(path)
        try:
            rows = conn.execute(
                "SELECT id, title, content, created_at, updated_at FROM notes ORDER BY id DESC"
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def update_note(
    note_id: int,
    content: str,
    *,
    title: Optional[str] = None,
    path: Optional[Path] = None,
) -> bool:
    text = (content or "").strip()
    if not text:
        raise ValueError("Note content cannot be empty.")
    with _DB_LOCK:
        conn = _connect(path)
        try:
            if title is not None:
                cur = conn.execute(
                    "UPDATE notes SET title=?, content=?, updated_at=? WHERE id=?",
                    (title.strip(), text, _now_iso(), int(note_id)),
                )
            else:
                cur = conn.execute(
                    "UPDATE notes SET content=?, updated_at=? WHERE id=?",
                    (text, _now_iso(), int(note_id)),
                )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def delete_note(note_id: int, *, path: Optional[Path] = None) -> bool:
    with _DB_LOCK:
        conn = _connect(path)
        try:
            cur = conn.execute("DELETE FROM notes WHERE id=?", (int(note_id),))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Reminders (fires while running, flags missed ones after restart)
# ---------------------------------------------------------------------------


def add_reminder(content: str, due_at: float, *, path: Optional[Path] = None) -> dict[str, Any]:
    text = (content or "").strip()
    if not text:
        raise ValueError("Reminder content cannot be empty.")
    ts = _now_iso()
    with _DB_LOCK:
        conn = _connect(path)
        try:
            cur = conn.execute(
                "INSERT INTO reminders(content, due_at, status, created_at) VALUES(?, ?, 'pending', ?)",
                (text, float(due_at), ts),
            )
            conn.commit()
            rid = int(cur.lastrowid)
        finally:
            conn.close()
    log_action("reminder_add", f"#{rid}")
    return {"id": rid, "content": text, "due_at": float(due_at), "status": "pending", "created_at": ts}


def list_reminders(*, path: Optional[Path] = None) -> list[dict[str, Any]]:
    with _DB_LOCK:
        conn = _connect(path)
        try:
            rows = conn.execute(
                "SELECT id, content, due_at, status, created_at FROM reminders ORDER BY due_at ASC"
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["due_iso"] = _dt.datetime.fromtimestamp(d["due_at"]).isoformat(timespec="seconds")
                out.append(d)
            return out
        finally:
            conn.close()


def update_reminder(reminder_id: int, *, content: Optional[str] = None, status: Optional[str] = None, path: Optional[Path] = None) -> bool:
    with _DB_LOCK:
        conn = _connect(path)
        try:
            sets = []
            params: list[Any] = []
            if content is not None:
                sets.append("content=?")
                params.append(content.strip())
            if status is not None and status in {"pending", "fired", "missed", "done"}:
                sets.append("status=?")
                params.append(status)
            if not sets:
                return False
            params.append(int(reminder_id))
            cur = conn.execute(f"UPDATE reminders SET {', '.join(sets)} WHERE id=?", params)
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def delete_reminder(reminder_id: int, *, path: Optional[Path] = None) -> bool:
    with _DB_LOCK:
        conn = _connect(path)
        try:
            cur = conn.execute("DELETE FROM reminders WHERE id=?", (int(reminder_id),))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def mark_missed_reminders_on_startup(*, path: Optional[Path] = None) -> int:
    """Flag overdue pending reminders as 'missed' after a server restart."""
    now = time.time()
    with _DB_LOCK:
        conn = _connect(path)
        try:
            cur = conn.execute(
                "UPDATE reminders SET status='missed' WHERE status='pending' AND due_at < ?",
                (now,),
            )
            conn.commit()
            count = cur.rowcount
        finally:
            conn.close()
    if count:
        log_action("reminders_missed_on_restart", f"{count} missed")
    return count


def fire_due_reminders(*, path: Optional[Path] = None) -> list[dict[str, Any]]:
    """Mark any pending reminder whose due_at <= now as 'fired' and return them."""
    now = time.time()
    fired: list[dict[str, Any]] = []
    with _DB_LOCK:
        conn = _connect(path)
        try:
            rows = conn.execute(
                "SELECT id, content, due_at, status, created_at FROM reminders WHERE status='pending' AND due_at <= ?",
                (now,),
            ).fetchall()
            for r in rows:
                conn.execute("UPDATE reminders SET status='fired' WHERE id=?", (r["id"],))
                fired.append(dict(r))
            if rows:
                conn.commit()
        finally:
            conn.close()
    for r in fired:
        log_action("reminder_fired", f"#{r['id']}")
    return fired


def start_reminder_scheduler(*, path: Optional[Path] = None) -> None:
    """Start the background reminder checker thread (idempotent)."""
    global _SCHED_THREAD
    with _SCHED_LOCK:
        if _SCHED_THREAD is not None and _SCHED_THREAD.is_alive():
            return
        mark_missed_reminders_on_startup(path=path)
        _SCHED_STOP.clear()

        def _loop() -> None:
            while not _SCHED_STOP.wait(timeout=3.0):
                try:
                    fire_due_reminders(path=path)
                except Exception as exc:
                    logger.debug("Reminder scheduler tick failed: %s", exc)

        t = threading.Thread(target=_loop, name="openjarvis-reminders", daemon=True)
        t.start()
        _SCHED_THREAD = t


def stop_reminder_scheduler() -> None:
    _SCHED_STOP.set()


# ---------------------------------------------------------------------------
# Morning Brief & "What did I miss?" (honest: only what is really available)
# ---------------------------------------------------------------------------


def build_morning_brief(
    *,
    reply_language: str = "en",
    path: Optional[Path] = None,
    calendar_events: Optional[list[dict[str, str]]] = None,
) -> str:
    now = _dt.datetime.now()
    p = get_profile(path)
    name = f" {p['user_name']}" if p["user_name"] else ""
    notes = list_notes(path=path)
    memories = list_memories(path=path)
    reminders = list_reminders(path=path)
    pending = [r for r in reminders if r["status"] == "pending"]
    missed = [r for r in reminders if r["status"] == "missed"]
    fired = [r for r in reminders if r["status"] == "fired"]

    cal_text_en = (
        f" Calendar ({len(calendar_events)}): " + "; ".join(f"{e['summary']} ({e['start']})" for e in calendar_events[:3]) + "."
        if calendar_events
        else ""
    )
    cal_text_kn = (
        f" ಕ್ಯಾಲೆಂಡರ್ ({len(calendar_events)}): " + "; ".join(f"{e['summary']} ({e['start']})" for e in calendar_events[:3]) + "."
        if calendar_events
        else ""
    )
    unconnected_en = (
        " Note: weather and email are not connected yet."
        if calendar_events is not None
        else " Note: weather, email, and calendar are not connected yet."
    )
    unconnected_kn = (
        " ಹವಾಮಾನ ಮತ್ತು ಇಮೇಲ್ ಇನ್ನೂ ಸಂಪರ್ಕಗೊಂಡಿಲ್ಲ."
        if calendar_events is not None
        else " ಹವಾಮಾನ, ಇಮೇಲ್ ಮತ್ತು ಕ್ಯಾಲೆಂಡರ್ ಇನ್ನೂ ಸಂಪರ್ಕಗೊಂಡಿಲ್ಲ."
    )

    if reply_language == "kn":
        return (
            f"ಶುಭೋದಯ{name}! ಇಂದು {now.strftime('%A, %d %B %Y')}, ಸಮಯ {now.strftime('%I:%M %p')}. "
            f"ನಿಮ್ಮಲ್ಲಿ {len(notes)} ಟಿಪ್ಪಣಿಗಳು, {len(memories)} ನೆನಪುಗಳು, "
            f"{len(pending)} ಬರುವ ಜ್ಞಾಪನೆಗಳು, {len(fired)} ಪೂರ್ಣಗೊಂಡವು ಮತ್ತು {len(missed)} ತಪ್ಪಿದ ಜ್ಞಾಪನೆಗಳಿವೆ."
            f"{cal_text_kn}{unconnected_kn}"
        )
    return (
        f"Good morning{name}! Today is {now.strftime('%A, %d %B %Y')}, {now.strftime('%I:%M %p').lstrip('0')}. "
        f"You have {len(notes)} note(s), {len(memories)} memory item(s), "
        f"{len(pending)} upcoming reminder(s), {len(fired)} fired, and {len(missed)} missed."
        f"{cal_text_en}{unconnected_en}"
    )


def build_what_did_i_miss(*, reply_language: str = "en", path: Optional[Path] = None) -> str:
    reminders = list_reminders(path=path)
    missed = [r for r in reminders if r["status"] == "missed"]
    fired = [r for r in reminders if r["status"] == "fired"]
    if not missed and not fired:
        if reply_language == "kn":
            return "ನೀವು ಯಾವ ಜ್ಞಾಪನೆಯನ್ನೂ ತಪ್ಪಿಸಿಕೊಂಡಿಲ್ಲ. ಹವಾಮಾನ, ಇಮೇಲ್ ಮತ್ತು ಕ್ಯಾಲೆಂಡರ್ ಇನ್ನೂ ಸಂಪರ್ಕಗೊಂಡಿಲ್ಲ."
        return "You have no missed or recently fired reminders. Weather, email, and calendar are not connected yet."
    parts: list[str] = []
    if missed:
        items = "; ".join(f"#{r['id']} {r['content']}" for r in missed)
        parts.append(f"Missed ({len(missed)}): {items}")
    if fired:
        items = "; ".join(f"#{r['id']} {r['content']}" for r in fired)
        parts.append(f"Fired ({len(fired)}): {items}")
    tail = (
        " ಹವಾಮಾನ, ಇಮೇಲ್ ಮತ್ತು ಕ್ಯಾಲೆಂಡರ್ ಇನ್ನೂ ಸಂಪರ್ಕಗೊಂಡಿಲ್ಲ."
        if reply_language == "kn"
        else " Weather, email, and calendar are not connected yet."
    )
    return " | ".join(parts) + tail


# ---------------------------------------------------------------------------
# Voice / text command router (EN + KN) — NEVER sends memories/notes to cloud
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class DailyCommandResult:
    handled: bool
    action: str = ""
    reply: str = ""


def _parse_relative_seconds(text: str) -> Optional[int]:
    m = re.search(r"\bin\s+(\d+)\s*(second|seconds|sec|minute|minutes|min|hour|hours|hr)\b", text, re.I)
    if not m:
        m = re.search(r"(\d+)\s*(ನಿಮಿಷ|ಸೆಕೆಂಡ್)", text)
    if not m:
        return None
    qty = int(m.group(1))
    unit = m.group(2).lower()
    if unit in {"minute", "minutes", "min", "ನಿಮಿಷ"}:
        return qty * 60
    if unit in {"hour", "hours", "hr"}:
        return qty * 3600
    return qty


def try_daily_command(
    text: str,
    *,
    reply_language: str = "en",
    path: Optional[Path] = None,
) -> DailyCommandResult:
    raw = (text or "").strip()
    low = raw.lower().strip()
    if not raw:
        return DailyCommandResult(False)

    # Morning brief
    if re.search(r"\b(morning brief|daily brief|my brief)\b", low) or "ಬೆಳಗಿನ ಮಾಹಿತಿ" in raw:
        return DailyCommandResult(True, "morning_brief", build_morning_brief(reply_language=reply_language, path=path))

    # What did I miss?
    if re.search(r"\b(what did i miss|missed reminders|any missed)\b", low) or "ನಾನು ಏನು ತಪ್ಪಿಸಿಕೊಂಡೆ" in raw:
        return DailyCommandResult(True, "what_did_i_miss", build_what_did_i_miss(reply_language=reply_language, path=path))

    # Remember (explicit ONLY!)
    m_mem = re.match(r"^(?:remember(?: that)?|ನೆನಪಿಟ್ಟುಕೋ|ನೆನಪಿಡಿ)\s+(.+)$", raw, re.I)
    if m_mem:
        item = add_memory(m_mem.group(1), path=path)
        reply = (
            f"ಸರಿ, ನೆನಪಿಟ್ಟುಕೊಂಡೆ (#{item['id']}): {item['content']} (ಈ ಲ್ಯಾಪ್‌ಟಾಪ್‌ನಲ್ಲಿ ಮಾತ್ರ ಉಳಿಸಲಾಗಿದೆ)."
            if reply_language == "kn"
            else f"Saved to local memory (#{item['id']}): {item['content']} (stored on this laptop only)."
        )
        return DailyCommandResult(True, "memory_add", reply)

    # List memories
    if re.search(r"\b(list memories|show memories|what do you remember|my memories)\b", low) or "ನೆನಪುಗಳು" in raw:
        mems = list_memories(path=path)
        if not mems:
            return DailyCommandResult(True, "memory_list", "ಯಾವ ನೆನಪೂ ಉಳಿಸಿಲ್ಲ." if reply_language == "kn" else "No saved memories yet.")
        lines = "\n".join(f"#{m['id']}: {m['content']}" for m in mems[:15])
        return DailyCommandResult(True, "memory_list", f"Local memories (kept on this laptop — never sent to Gemini without asking):\n{lines}")

    # Edit memory
    m_ed_mem = re.match(r"^edit memory\s+#?(\d+)\s+(?:to\s+)?(.+)$", raw, re.I)
    if m_ed_mem:
        ok = update_memory(int(m_ed_mem.group(1)), m_ed_mem.group(2), path=path)
        return DailyCommandResult(True, "memory_edit", "Memory updated." if ok else "Memory ID not found.")

    # Delete memory
    m_del_mem = re.match(r"^(?:delete|forget) memory\s+#?(\d+)$", raw, re.I)
    if m_del_mem:
        ok = delete_memory(int(m_del_mem.group(1)), path=path)
        return DailyCommandResult(True, "memory_delete", "Memory deleted." if ok else "Memory ID not found.")

    # Privacy guard: if user asks to send/share notes or memories to Gemini/cloud, ask first!
    if re.search(r"\b(send|share|use)\b.*\b(note|notes|memory|memories)\b.*\b(gemini|cloud|online)\b", low):
        return DailyCommandResult(
            True,
            "cloud_privacy_prompt",
            "Your notes and memories are stored on this laptop only. Do you want me to send them to Gemini? Please approve in the Memory & Daily panel first.",
        )

    # Add note
    m_note = re.match(r"^(?:add note|take a note|note:?|ಟಿಪ್ಪಣಿ)\s+(.+)$", raw, re.I)
    if m_note:
        item = add_note(m_note.group(1), path=path)
        reply = (
            f"ಟಿಪ್ಪಣಿ ಉಳಿಸಿದೆ (#{item['id']}): {item['content']}."
            if reply_language == "kn"
            else f"Saved local note (#{item['id']}): {item['content']}."
        )
        return DailyCommandResult(True, "note_add", reply)

    # List notes
    if re.search(r"\b(list notes|show notes|my notes)\b", low) or "ಟಿಪ್ಪಣಿಗಳು" in raw:
        notes = list_notes(path=path)
        if not notes:
            return DailyCommandResult(True, "note_list", "ಯಾವ ಟಿಪ್ಪಣಿಯೂ ಇಲ್ಲ." if reply_language == "kn" else "No notes saved yet.")
        lines = "\n".join(f"#{n['id']}: {n['content']}" for n in notes[:15])
        return DailyCommandResult(True, "note_list", f"Local notes:\n{lines}")

    # Edit / delete note
    m_ed_note = re.match(r"^edit note\s+#?(\d+)\s+(?:to\s+)?(.+)$", raw, re.I)
    if m_ed_note:
        ok = update_note(int(m_ed_note.group(1)), m_ed_note.group(2), path=path)
        return DailyCommandResult(True, "note_edit", "Note updated." if ok else "Note ID not found.")
    m_del_note = re.match(r"^delete note\s+#?(\d+)$", raw, re.I)
    if m_del_note:
        ok = delete_note(int(m_del_note.group(1)), path=path)
        return DailyCommandResult(True, "note_delete", "Note deleted." if ok else "Note ID not found.")

    # Add reminder
    m_rem = re.match(r"^(?:remind me to|add reminder|ಜ್ಞಾಪಿಸು)\s+(.+)$", raw, re.I)
    if m_rem:
        body = m_rem.group(1).strip()
        secs = _parse_relative_seconds(body)
        if secs is None:
            secs = 300  # default 5 min if no duration specified
        due_at = time.time() + secs
        item = add_reminder(body, due_at, path=path)
        when = _dt.datetime.fromtimestamp(due_at).strftime("%I:%M %p").lstrip("0")
        reply = (
            f"ಜ್ಞಾಪನೆ ಉಳಿಸಿದೆ (#{item['id']}): {body} ({when})."
            if reply_language == "kn"
            else f"Reminder saved (#{item['id']}): {body} at {when}."
        )
        return DailyCommandResult(True, "reminder_add", reply)

    # List / delete reminders
    if re.search(r"\b(list reminders|show reminders|my reminders)\b", low) or "ಜ್ಞಾಪನೆಗಳು" in raw:
        rems = list_reminders(path=path)
        if not rems:
            return DailyCommandResult(True, "reminder_list", "ಯಾವ ಜ್ಞಾಪನೆಯೂ ಇಲ್ಲ." if reply_language == "kn" else "No reminders saved yet.")
        lines = "\n".join(f"#{r['id']} [{r['status']}] {r['content']} ({r['due_iso']})" for r in rems[:15])
        return DailyCommandResult(True, "reminder_list", f"Reminders:\n{lines}")
    m_del_rem = re.match(r"^delete reminder\s+#?(\d+)$", raw, re.I)
    if m_del_rem:
        ok = delete_reminder(int(m_del_rem.group(1)), path=path)
        return DailyCommandResult(True, "reminder_delete", "Reminder deleted." if ok else "Reminder ID not found.")

    return DailyCommandResult(False)


__all__ = [
    "ALLOWED_LENGTHS",
    "ALLOWED_TONES",
    "DailyCommandResult",
    "add_memory",
    "add_note",
    "add_reminder",
    "build_morning_brief",
    "build_what_did_i_miss",
    "delete_memory",
    "delete_note",
    "delete_reminder",
    "fire_due_reminders",
    "format_persona_prompt",
    "get_profile",
    "list_memories",
    "list_notes",
    "list_reminders",
    "mark_missed_reminders_on_startup",
    "set_profile",
    "start_reminder_scheduler",
    "stop_reminder_scheduler",
    "try_daily_command",
    "update_memory",
    "update_note",
    "update_reminder",
]
