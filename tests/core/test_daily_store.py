"""Unit tests for Phase 5: local memory, notes, reminders, brief, and privacy guards."""

from __future__ import annotations

import time
from pathlib import Path

from openjarvis.core.daily_store import (
    add_memory,
    add_note,
    add_reminder,
    build_morning_brief,
    build_what_did_i_miss,
    delete_memory,
    delete_note,
    fire_due_reminders,
    format_persona_prompt,
    list_memories,
    list_notes,
    list_reminders,
    mark_missed_reminders_on_startup,
    set_profile,
    try_daily_command,
    update_memory,
    update_note,
)


def test_memory_and_notes_crud(tmp_path: Path) -> None:
    db = tmp_path / "daily.db"
    m = add_memory("My favorite tea is masala chai", path=db)
    assert len(list_memories(path=db)) == 1
    assert update_memory(m["id"], "My favorite tea is ginger chai", path=db) is True
    assert "ginger" in list_memories(path=db)[0]["content"]
    assert delete_memory(m["id"], path=db) is True
    assert list_memories(path=db) == []

    n = add_note("Buy milk and ragi", title="Groceries", path=db)
    assert len(list_notes(path=db)) == 1
    assert update_note(n["id"], "Buy milk, ragi and jaggery", path=db) is True
    assert "jaggery" in list_notes(path=db)[0]["content"]
    assert delete_note(n["id"], path=db) is True


def test_reminders_fire_and_missed_on_restart(tmp_path: Path) -> None:
    db = tmp_path / "daily.db"
    r_past = add_reminder("Stretch break", time.time() - 30, path=db)
    r_future = add_reminder("Evening walk", time.time() + 3600, path=db)

    missed_count = mark_missed_reminders_on_startup(path=db)
    assert missed_count == 1
    statuses = {r["id"]: r["status"] for r in list_reminders(path=db)}
    assert statuses[r_past["id"]] == "missed"
    assert statuses[r_future["id"]] == "pending"

    r_due = add_reminder("Drink water", time.time() - 1, path=db)
    fired = fire_due_reminders(path=db)
    assert any(x["id"] == r_due["id"] for x in fired)


def test_brief_and_missed_are_honest(tmp_path: Path) -> None:
    db = tmp_path / "daily.db"
    set_profile(user_name="Manoj", tone="warm_friend", answer_length="short", path=db)
    assert "Manoj" in format_persona_prompt(path=db)

    brief = build_morning_brief(reply_language="en", path=db)
    assert "Manoj" in brief
    assert "weather, email, and calendar are not connected yet" in brief.lower()

    missed = build_what_did_i_miss(reply_language="kn", path=db)
    assert "ಹವಾಮಾನ" in missed


def test_voice_text_commands_and_cloud_privacy_guard(tmp_path: Path) -> None:
    db = tmp_path / "daily.db"
    r1 = try_daily_command("remember that my bike key is on the shelf", path=db)
    assert r1.handled is True
    assert len(list_memories(path=db)) == 1

    r_kn = try_daily_command("ನೆನಪಿಟ್ಟುಕೋ ನಾಳೆ ಮೀಟಿಂಗ್ ಇದೆ", reply_language="kn", path=db)
    assert r_kn.handled is True
    assert len(list_memories(path=db)) == 2

    # Privacy guard: must ask before sending memories/notes to Gemini
    r_priv = try_daily_command("send my notes to gemini", path=db)
    assert r_priv.handled is True
    assert r_priv.action == "cloud_privacy_prompt"
    assert "approve" in r_priv.reply.lower()
