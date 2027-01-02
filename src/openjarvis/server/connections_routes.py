"""REST API routes for Phase 7: Google Calendar, Gmail (read/draft only), and Telegram."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from openjarvis.core.connections import (
    GmailSendBlockedError,
    build_google_auth_url,
    confirm_telegram_chat_id,
    create_gmail_draft,
    detect_telegram_chat_id,
    exchange_google_code,
    get_calendar_events,
    get_google_status,
    get_telegram_status,
    list_gmail_messages,
    send_draft,
    send_email,
    set_telegram_token,
)

connections_router = APIRouter(prefix="/v1/connections", tags=["connections"])


class DraftBody(BaseModel):
    to: str
    subject: str
    body: str


class TelegramTokenBody(BaseModel):
    token: str


class TelegramChatIdBody(BaseModel):
    chat_id: str


@connections_router.get("/status")
async def connections_status():
    return {
        "google": get_google_status(),
        "telegram": get_telegram_status(),
    }


@connections_router.get("/google/auth-url")
async def google_auth_url():
    return build_google_auth_url()


@connections_router.get("/google/callback")
async def google_callback(code: str = ""):
    if not code:
        return HTMLResponse("<h3>Missing authorization code.</h3>", status_code=400)
    res = await exchange_google_code(code)
    color = "#10b981" if res.get("ok") else "#ef4444"
    return HTMLResponse(
        f"<body style='background:#0f0d18;color:#e6e0f0;font-family:sans-serif;padding:2rem'>"
        f"<h2 style='color:{color}'>{res.get('message','')}</h2>"
        f"<p>You can close this tab and return to Krishna.</p></body>"
    )


@connections_router.get("/google/calendar")
async def calendar_events(max_results: int = 8):
    return await get_calendar_events(max_results=max_results)


@connections_router.get("/google/gmail")
async def gmail_messages(max_results: int = 5):
    return await list_gmail_messages(max_results=max_results)


@connections_router.post("/google/gmail/draft")
async def gmail_draft(body: DraftBody):
    return await create_gmail_draft(body.to, body.subject, body.body)


@connections_router.post("/google/gmail/send")
async def gmail_send_blocked():
    try:
        send_email()
    except GmailSendBlockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@connections_router.post("/google/gmail/drafts/send")
async def gmail_draft_send_blocked():
    try:
        send_draft()
    except GmailSendBlockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@connections_router.post("/telegram/token")
async def telegram_save_token(body: TelegramTokenBody):
    try:
        return set_telegram_token(body.token)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@connections_router.post("/telegram/detect")
async def telegram_detect():
    return await detect_telegram_chat_id()


@connections_router.post("/telegram/confirm-chat-id")
async def telegram_confirm(body: TelegramChatIdBody):
    try:
        return confirm_telegram_chat_id(body.chat_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
