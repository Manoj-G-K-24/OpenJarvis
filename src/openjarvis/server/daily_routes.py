"""REST API routes for Phase 5: local memory, notes, reminders, brief, and profile.

All data stays strictly on this laptop in ``~/.openjarvis/daily_store.db``.
"""

from __future__ import annotations

import time
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from openjarvis.core.daily_store import (
    add_memory,
    add_note,
    add_reminder,
    build_morning_brief,
    build_what_did_i_miss,
    delete_memory,
    delete_note,
    delete_reminder,
    get_profile,
    list_memories,
    list_notes,
    list_reminders,
    set_profile,
    update_memory,
    update_note,
    update_reminder,
)

daily_router = APIRouter(prefix="/v1/daily", tags=["daily"])


class TextBody(BaseModel):
    content: str
    title: Optional[str] = ""


class ReminderBody(BaseModel):
    content: str
    in_seconds: Optional[int] = None
    due_at: Optional[float] = None


class ReminderPatchBody(BaseModel):
    content: Optional[str] = None
    status: Optional[str] = None


class ProfileBody(BaseModel):
    user_name: Optional[str] = None
    tone: Optional[str] = None
    answer_length: Optional[str] = None


@daily_router.get("/memories")
async def get_memories():
    return {"items": list_memories()}


@daily_router.post("/memories")
async def create_memory(body: TextBody):
    try:
        return add_memory(body.content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@daily_router.put("/memories/{memory_id}")
async def edit_memory(memory_id: int, body: TextBody):
    if not update_memory(memory_id, body.content):
        raise HTTPException(status_code=404, detail="Memory not found")
    return {"status": "updated", "id": memory_id}


@daily_router.delete("/memories/{memory_id}")
async def remove_memory(memory_id: int):
    if not delete_memory(memory_id):
        raise HTTPException(status_code=404, detail="Memory not found")
    return {"status": "deleted", "id": memory_id}


@daily_router.get("/notes")
async def get_notes():
    return {"items": list_notes()}


@daily_router.post("/notes")
async def create_note(body: TextBody):
    try:
        return add_note(body.content, title=body.title or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@daily_router.put("/notes/{note_id}")
async def edit_note(note_id: int, body: TextBody):
    if not update_note(note_id, body.content, title=body.title):
        raise HTTPException(status_code=404, detail="Note not found")
    return {"status": "updated", "id": note_id}


@daily_router.delete("/notes/{note_id}")
async def remove_note(note_id: int):
    if not delete_note(note_id):
        raise HTTPException(status_code=404, detail="Note not found")
    return {"status": "deleted", "id": note_id}


@daily_router.get("/reminders")
async def get_reminders():
    return {"items": list_reminders()}


@daily_router.post("/reminders")
async def create_reminder(body: ReminderBody):
    due = (
        float(body.due_at)
        if body.due_at is not None
        else time.time() + max(1, int(body.in_seconds or 300))
    )
    try:
        return add_reminder(body.content, due)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@daily_router.put("/reminders/{reminder_id}")
async def edit_reminder(reminder_id: int, body: ReminderPatchBody):
    if not update_reminder(reminder_id, content=body.content, status=body.status):
        raise HTTPException(status_code=404, detail="Reminder not found")
    return {"status": "updated", "id": reminder_id}


@daily_router.delete("/reminders/{reminder_id}")
async def remove_reminder(reminder_id: int):
    if not delete_reminder(reminder_id):
        raise HTTPException(status_code=404, detail="Reminder not found")
    return {"status": "deleted", "id": reminder_id}


@daily_router.get("/profile")
async def read_profile():
    return get_profile()


@daily_router.post("/profile")
async def write_profile(body: ProfileBody):
    try:
        return set_profile(
            user_name=body.user_name,
            tone=body.tone,
            answer_length=body.answer_length,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@daily_router.get("/brief")
async def read_brief(language: str = "en"):
    return {"brief": build_morning_brief(reply_language=language)}


@daily_router.get("/missed")
async def read_missed(language: str = "en"):
    return {"missed": build_what_did_i_miss(reply_language=language)}
