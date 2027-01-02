"""REST API routes for Phase 8: health summary, safe backups, and autostart toggle."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from openjarvis.core.finishing import (
    create_safe_backup,
    get_autostart_status,
    get_system_health_summary,
    list_backups,
    set_autostart,
)

finishing_router = APIRouter(prefix="/v1/finishing", tags=["finishing"])


class AutostartBody(BaseModel):
    enabled: bool


@finishing_router.get("/health")
async def finishing_health():
    return get_system_health_summary()


@finishing_router.get("/backups")
async def finishing_backups():
    return {"items": list_backups()}


@finishing_router.post("/backup")
async def finishing_create_backup():
    return create_safe_backup()


@finishing_router.get("/autostart")
async def finishing_autostart_get():
    return get_autostart_status()


@finishing_router.post("/autostart")
async def finishing_autostart_set(body: AutostartBody):
    return set_autostart(body.enabled)
