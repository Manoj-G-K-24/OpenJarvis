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
