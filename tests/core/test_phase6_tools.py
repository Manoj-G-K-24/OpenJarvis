"""Unit tests for Phase 6 tools: user-chosen folders, approval header guard, and chat routing."""

from __future__ import annotations

from pathlib import Path

import pytest

import openjarvis.core.phase6_tools as mod
from openjarvis.core.phase6_tools import (
    add_allowed_folder,
    get_allowed_folders,
    read_safe_file,
    request_file_delete,
    request_file_overwrite,
    request_form_submit,
    resolve_approval,
    try_phase6_command,
)


def test_user_chosen_allowed_folders(tmp_path: Path) -> None:
    settings = tmp_path / "tool_settings.json"
    allowed_dir = tmp_path / "allowed"
    allowed_dir.mkdir()
    blocked_file = tmp_path / "secret.txt"
    blocked_file.write_text("do not read", encoding="utf-8")
    ok_file = allowed_dir / "note.txt"
    ok_file.write_text("hello", encoding="utf-8")

    # Initially empty -> blocks everything
    assert get_allowed_folders(path=settings) == []
    assert read_safe_file(str(ok_file), settings_path=settings)["ok"] is False

    # Add folder -> allows inside only, still blocks outside
    res = add_allowed_folder(str(allowed_dir), path=settings)
    assert res["ok"] is True
    assert read_safe_file(str(ok_file), settings_path=settings)["ok"] is True
    assert read_safe_file(str(blocked_file), settings_path=settings)["ok"] is False


def test_file_delete_and_overwrite_require_approval(tmp_path: Path) -> None:
    target = tmp_path / "keep_me.txt"
    target.write_text("important", encoding="utf-8")
    orig = mod._SAFE_ROOTS_OVERRIDE
    mod._SAFE_ROOTS_OVERRIDE = (tmp_path,)
    try:
        req = request_file_delete(str(target))
        assert req["status"] == "approval_required"
        assert target.exists()
        assert resolve_approval(req["approval_id"], approved=False)["status"] == "denied"
        assert target.exists()

        req2 = request_file_overwrite(str(target), "updated")
        assert req2["status"] == "approval_required"
        assert target.read_text(encoding="utf-8") == "important"
        assert resolve_approval(req2["approval_id"], approved=True)["status"] == "executed"
        assert target.read_text(encoding="utf-8") == "updated"
    finally:
        mod._SAFE_ROOTS_OVERRIDE = orig


@pytest.mark.asyncio
async def test_chat_privacy_guard_blocks_sending_file_or_clipboard() -> None:
    r = await try_phase6_command("send my clipboard to gemini")
    assert r["handled"] is True
    assert r["action"] == "cloud_privacy_prompt"


@pytest.mark.asyncio
async def test_approval_endpoint_rejects_missing_ui_header() -> None:
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from openjarvis.server.phase6_routes import phase6_router

    app = FastAPI()
    app.include_router(phase6_router)
    req = request_form_submit("https://example.com", "Test form")
    aid = req["approval_id"]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r_no_hdr = await client.post(f"/v1/tools/approvals/{aid}/approve")
        assert r_no_hdr.status_code == 403

        r_ok = await client.post(
            f"/v1/tools/approvals/{aid}/deny",
            headers={"X-Krishna-UI-Approval": "user-click"},
        )
        assert r_ok.status_code == 200


@pytest.mark.asyncio
async def test_natural_browser_and_file_commands_en_and_kn(tmp_path: Path) -> None:
    from unittest.mock import patch

    f = tmp_path / "test.txt"
    f.write_text("Kannada and English OK", encoding="utf-8")
    orig = mod._SAFE_ROOTS_OVERRIDE
    mod._SAFE_ROOTS_OVERRIDE = (tmp_path,)
    try:
        with patch("openjarvis.core.phase6_tools.open_browser_url", return_value={"ok": True, "message": "Opened https://example.com in your browser."}) as mock_open:
            r1 = await try_phase6_command("open example.com")
            assert r1["handled"] is True and r1["action"] == "browser_open"
            mock_open.assert_called_with("https://example.com")

            r2 = await try_phase6_command("example.com ತೆರೆ", reply_language="kn")
            assert r2["handled"] is True and r2["action"] == "browser_open"

        r_read = await try_phase6_command("read the file test.txt")
        assert r_read["handled"] is True and r_read["action"] == "file_read"
        assert "Kannada and English OK" in r_read["reply"]

        r_read_kn = await try_phase6_command("test.txt ಫೈಲ್ ಓದು", reply_language="kn")
        assert r_read_kn["handled"] is True and r_read_kn["action"] == "file_read"

        r_del = await try_phase6_command("delete the file test.txt")
        assert r_del["handled"] is True and r_del["action"] == "file_delete_request"
        assert "approval" in r_del["reply"].lower()
        assert f.exists()  # must NOT be deleted before approval!
    finally:
        mod._SAFE_ROOTS_OVERRIDE = orig
