"""Unit tests for Phase 7: Gmail send hard-block, Telegram lock & privacy guards."""

from __future__ import annotations

from pathlib import Path

import pytest

from openjarvis.core.connections import (
    GmailSendBlockedError,
    assert_gmail_url_not_send,
    confirm_telegram_chat_id,
    get_telegram_status,
    handle_telegram_message,
    send_draft,
    send_email,
    set_telegram_token,
)


def test_every_gmail_send_path_is_hard_blocked() -> None:
    with pytest.raises(GmailSendBlockedError):
        send_email(to="a@example.com", subject="Hi", body="Test")
    with pytest.raises(GmailSendBlockedError):
        send_draft(draft_id="d123")
    with pytest.raises(GmailSendBlockedError):
        assert_gmail_url_not_send("https://gmail.googleapis.com/gmail/v1/users/me/messages/send")
    with pytest.raises(GmailSendBlockedError):
        assert_gmail_url_not_send("https://gmail.googleapis.com/gmail/v1/users/me/drafts/send")


@pytest.mark.asyncio
async def test_gmail_send_endpoints_return_403() -> None:
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from openjarvis.server.connections_routes import connections_router

    app = FastAPI()
    app.include_router(connections_router)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r1 = await client.post("/v1/connections/google/gmail/send")
        r2 = await client.post("/v1/connections/google/gmail/drafts/send")
    assert r1.status_code == 403
    assert r2.status_code == 403


def test_telegram_locks_chat_id_and_blocks_sensitive_actions(tmp_path: Path) -> None:
    store = tmp_path / "connections.json"
    fake_tok = "123456:TEST_BOT_TOKEN_NOT_REAL"
    set_telegram_token(fake_tok, path=store)
    confirm_telegram_chat_id("987654321", path=store)

    status = get_telegram_status(path=store)
    assert status["configured"] is True
    assert status["locked_chat_id"] == "987654321"
    assert fake_tok not in store.read_text(encoding="utf-8")

    # Wrong sender MUST be dropped silently (None)
    assert handle_telegram_message("111111111", "what time is it", path=store) is None

    # Owner cannot get emails, files, clipboard, or approve actions over Telegram
    r_mail = handle_telegram_message("987654321", "read my emails", path=store)
    assert r_mail is not None and "never shared" in r_mail.lower()

    r_file = handle_telegram_message("987654321", "read my files", path=store)
    assert r_file is not None and "never shared" in r_file.lower()

    r_clip = handle_telegram_message("987654321", "show clipboard", path=store)
    assert r_clip is not None and "never shared" in r_clip.lower()

    r_apr = handle_telegram_message("987654321", "approve delete file test.txt", path=store)
    assert r_apr is not None and "cannot be done over telegram" in r_apr.lower()

    # Safe local command works
    r_time = handle_telegram_message("987654321", "what time is it", path=store)
    assert r_time is not None and "It's" in r_time


@pytest.mark.asyncio
async def test_simulated_google_calendar_gmail_draft_and_expiry() -> None:
    from unittest.mock import AsyncMock, MagicMock, patch

    from openjarvis.core.connections import (
        create_gmail_draft,
        detect_telegram_chat_id,
        try_connections_command,
    )
    from openjarvis.core.daily_store import build_morning_brief

    # 1. Chat "send email" hard-blocked in EN and KN
    r_blk_en = await try_connections_command("send an email to bob@example.com")
    assert r_blk_en["handled"] is True and r_blk_en["action"] == "gmail_send_blocked"
    r_blk_kn = await try_connections_command("ಇಮೇಲ್ ಕಳುಹಿಸು", reply_language="kn")
    assert r_blk_kn["handled"] is True and r_blk_kn["action"] == "gmail_send_blocked"

    # 2. Cloud privacy guard blocks sending email/calendar to Gemini
    r_priv = await try_connections_command("send my emails to gemini")
    assert r_priv["handled"] is True and r_priv["action"] == "cloud_privacy_prompt"

    # 3. Simulated Calendar events in chat & morning brief
    sim_events = [{"summary": "Team Sync", "start": "2027-01-03T10:00:00+05:30"}]
    with patch(
        "openjarvis.core.connections.get_calendar_events",
        new=AsyncMock(return_value={"ok": True, "events": sim_events}),
    ):
        rc = await try_connections_command("what's on my calendar")
        assert rc["handled"] is True and "Team Sync" in rc["reply"]
        assert "untrusted data" in rc["reply"].lower()

    brief = build_morning_brief(calendar_events=sim_events)
    assert "Team Sync" in brief

    # 4. Simulated expired OAuth -> clear reconnect prompt
    with patch(
        "openjarvis.core.connections.list_gmail_messages",
        new=AsyncMock(return_value={"ok": False, "reconnect_required": True, "message": "expired"}),
    ):
        rg = await try_connections_command("check my emails")
        assert rg["handled"] is True and "reconnect" in rg["reply"].lower()

    # 5. Simulated Gmail draft creation (POSTs to /drafts, never /send)
    fake_resp = MagicMock(status_code=200)
    fake_resp.json.return_value = {"id": "draft-1"}
    fake_client = AsyncMock()
    fake_client.__aenter__.return_value = fake_client
    fake_client.post = AsyncMock(return_value=fake_resp)
    with (
        patch("openjarvis.core.connections._get_google_access_token", new=AsyncMock(return_value=("tok", False, ""))),
        patch("openjarvis.core.connections.httpx.AsyncClient", return_value=fake_client),
    ):
        rd = await create_gmail_draft("friend@example.com", "Hello", "Draft body")
        assert rd["ok"] is True and rd["draft_id"] == "draft-1"
        assert "NOT sent" in rd["message"]

    # 6. Simulated Telegram chat_id detection
    tg_resp = MagicMock(status_code=200)
    tg_resp.json.return_value = {
        "result": [{"message": {"chat": {"id": 555123, "first_name": "Manoj"}, "text": "hi"}}]
    }
    tg_client = AsyncMock()
    tg_client.__aenter__.return_value = tg_client
    tg_client.get = AsyncMock(return_value=tg_resp)
    with (
        patch("openjarvis.core.connections.get_telegram_token", return_value="fake-tok"),
        patch("openjarvis.core.connections.httpx.AsyncClient", return_value=tg_client),
    ):
        det = await detect_telegram_chat_id()
        assert det["ok"] is True
        assert det["candidates"][0]["chat_id"] == "555123"
