"""REST API routes for Phase 6 tools & approval queue."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from openjarvis.core.phase6_tools import (
    RSS_FEEDS,
    get_rss_news,
    get_weather,
    list_approvals,
    read_clipboard,
    read_safe_file,
    request_file_delete,
    request_file_overwrite,
    request_form_submit,
    resolve_approval,
    web_search,
    write_clipboard,
)

phase6_router = APIRouter(prefix="/v1/tools", tags=["phase6-tools"])


class FileReadBody(BaseModel):
    path: str


class FileOverwriteBody(BaseModel):
    path: str
    content: str


class FormSubmitBody(BaseModel):
    url: str
    summary: str


class ClipboardWriteBody(BaseModel):
    text: str


@phase6_router.get("/weather")
async def weather(city: str = "Bengaluru"):
    return await get_weather(city)


@phase6_router.get("/search")
async def search(q: str):
    return await web_search(q)


@phase6_router.get("/news")
async def news(feed: str = "the_hindu", limit: int = 8):
    return await get_rss_news(feed, limit=limit)


@phase6_router.get("/news/feeds")
async def news_feeds():
    return {"feeds": [{"key": k, "label": v[0]} for k, v in RSS_FEEDS.items()]}


@phase6_router.post("/files/read")
async def file_read(body: FileReadBody):
    return read_safe_file(body.path)


@phase6_router.post("/files/delete")
async def file_delete_request(body: FileReadBody):
    """Queues an approval card — NEVER deletes immediately."""
    return request_file_delete(body.path)


@phase6_router.post("/files/overwrite")
async def file_overwrite_request(body: FileOverwriteBody):
    """Queues an approval card — NEVER overwrites immediately."""
    return request_file_overwrite(body.path, body.content)


@phase6_router.post("/browser/form-submit")
async def form_submit_request(body: FormSubmitBody):
    """Queues an approval card — NEVER submits immediately."""
    return request_form_submit(body.url, body.summary)


@phase6_router.get("/clipboard")
async def clipboard_get():
    return read_clipboard()


@phase6_router.post("/clipboard")
async def clipboard_set(body: ClipboardWriteBody):
    return write_clipboard(body.text)


@phase6_router.get("/approvals")
async def approvals_list():
    return {"items": list_approvals()}


@phase6_router.post("/approvals/{approval_id}/approve")
async def approval_approve(approval_id: str):
    res = resolve_approval(approval_id, approved=True)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("message", "Approval failed"))
    return res


@phase6_router.post("/approvals/{approval_id}/deny")
async def approval_deny(approval_id: str):
    res = resolve_approval(approval_id, approved=False)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("message", "Deny failed"))
    return res
