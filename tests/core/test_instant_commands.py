"""Unit tests for Phase 4: instant no-LLM commands and action log redaction."""

from __future__ import annotations

from pathlib import Path

from openjarvis.core.instant_commands import (
    log_action,
    redact_sensitive,
    try_instant_command,
)


def test_time_and_date_en_and_kn() -> None:
    r_en = try_instant_command("What time is it?", reply_language="en", execute=False)
    assert r_en.handled is True
    assert r_en.action == "time"

    r_kn = try_instant_command("ಸಮಯ ಎಷ್ಟು", reply_language="kn", execute=False)
    assert r_kn.handled is True
    assert "ಸಮಯ" in r_kn.reply

    r_date = try_instant_command("today's date", reply_language="en", execute=False)
    assert r_date.handled is True
    assert r_date.action == "date"


def test_control_words_and_media_and_volume() -> None:
    assert try_instant_command("stop", execute=False).ui_control == "stop"
    assert try_instant_command("ನಿಲ್ಲಿಸು", reply_language="kn", execute=False).ui_control == "stop"
    assert try_instant_command("clear", execute=False).ui_control == "clear"
    assert try_instant_command("volume up", execute=False).action == "volume_up"
    assert try_instant_command("lock my laptop", execute=False).action == "lock_screen"
    assert try_instant_command("next song", execute=False).action == "media_next"


def test_allowlisted_app_open_and_reject_unknown() -> None:
    assert try_instant_command("open notepad", execute=False).action == "open_app"
    assert try_instant_command("close chrome", execute=False).action == "close_app"
    # Unknown / arbitrary shell command must NOT be handled as an instant command
    assert try_instant_command("open powershell -c rm -rf", execute=False).handled is False


def test_timer_parsing() -> None:
    r = try_instant_command("set a timer for 5 minutes", execute=False)
    assert r.handled is True
    assert r.action == "timer_start"
    assert "5" in r.reply


def test_action_log_redacts_secrets(tmp_path: Path) -> None:
    secret_line = "password=supersecret123 otp=998877 key=AIzaSyDummyKeyForTesting123456"
    red = redact_sensitive(secret_line)
    assert "supersecret123" not in red
    assert "998877" not in red
    assert "AIzaSyDummyKeyForTesting123456" not in red

    lp = tmp_path / "action_log.jsonl"
    log_action("test", secret_line, path=lp)
    disk = lp.read_text(encoding="utf-8")
    assert "supersecret123" not in disk
    assert "[REDACTED]" in disk
