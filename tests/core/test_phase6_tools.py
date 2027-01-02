"""Unit tests for Phase 6 tools: approval gates for delete, overwrite, and form submit."""

from __future__ import annotations

from pathlib import Path

from openjarvis.core.phase6_tools import (
    read_safe_file,
    request_file_delete,
    request_file_overwrite,
    request_form_submit,
    resolve_approval,
)


def test_file_delete_requires_approval(tmp_path: Path) -> None:
    target = tmp_path / "keep_me.txt"
    target.write_text("important", encoding="utf-8")

    # Outside safe roots is blocked; mock safe roots for tmp_path
    import openjarvis.core.phase6_tools as mod

    orig = mod._SAFE_ROOTS
    mod._SAFE_ROOTS = (tmp_path,)
    try:
        req = request_file_delete(str(target))
        assert req["status"] == "approval_required"
        assert target.exists()  # MUST NOT be deleted before approval!

        denied = resolve_approval(req["approval_id"], approved=False)
        assert denied["status"] == "denied"
        assert target.exists()

        req2 = request_file_delete(str(target))
        ok = resolve_approval(req2["approval_id"], approved=True)
        assert ok["status"] == "executed"
        assert not target.exists()
    finally:
        mod._SAFE_ROOTS = orig


def test_file_overwrite_and_read_untrusted(tmp_path: Path) -> None:
    import openjarvis.core.phase6_tools as mod

    target = tmp_path / "note.txt"
    target.write_text("original", encoding="utf-8")
    orig = mod._SAFE_ROOTS
    mod._SAFE_ROOTS = (tmp_path,)
    try:
        read_res = read_safe_file(str(target))
        assert read_res["ok"] is True
        assert read_res["trust"] == "untrusted_data_only"
        assert read_res["content"] == "original"

        req = request_file_overwrite(str(target), "new content")
        assert req["status"] == "approval_required"
        assert target.read_text(encoding="utf-8") == "original"  # untouched!

        ok = resolve_approval(req["approval_id"], approved=True)
        assert ok["status"] == "executed"
        assert target.read_text(encoding="utf-8") == "new content"
    finally:
        mod._SAFE_ROOTS = orig


def test_form_submit_requires_approval() -> None:
    req = request_form_submit("https://example.com/form", "Submit test form")
    assert req["status"] == "approval_required"
    assert req["action"] == "form_submit"
    denied = resolve_approval(req["approval_id"], approved=False)
    assert denied["status"] == "denied"
