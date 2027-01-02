"""Unit tests for Phase 8: safe backups (never include keys/tokens) and autostart toggle."""

from __future__ import annotations

import zipfile
from pathlib import Path

from openjarvis.core.finishing import (
    create_safe_backup,
    get_autostart_status,
    list_backups,
    set_autostart,
)


def test_backup_excludes_keys_tokens_and_voiceprints(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text('[assistant]\nname = "Krishna"\n', encoding="utf-8")
    (tmp_path / "daily_store.db").write_bytes(b"sqlite-fake")
    (tmp_path / "provider_keys.json").write_text('{"secret":"MUST_NOT_BACKUP"}', encoding="utf-8")
    (tmp_path / "connections.json").write_text('{"token":"MUST_NOT_BACKUP"}', encoding="utf-8")
    (tmp_path / "google_client_secret.json").write_text('{"client_secret":"NO"}', encoding="utf-8")
    (tmp_path / "my_voiceprint.onnx").write_bytes(b"voice")

    res = create_safe_backup(config_dir=tmp_path)
    assert res["ok"] is True
    assert "config.toml" in res["included"]
    assert "daily_store.db" in res["included"]

    with zipfile.ZipFile(res["backup_path"], "r") as zf:
        names = set(zf.namelist())
    assert "config.toml" in names
    assert "daily_store.db" in names
    assert "provider_keys.json" not in names
    assert "connections.json" not in names
    assert "google_client_secret.json" not in names
    assert "my_voiceprint.onnx" not in names
    assert len(list_backups(config_dir=tmp_path)) == 1


def test_autostart_off_by_default_and_toggles_cleanly(tmp_path: Path) -> None:
    shortcut = tmp_path / "KrishnaAssistant.bat"
    assert get_autostart_status(shortcut_path=shortcut)["enabled"] is False

    res_on = set_autostart(True, shortcut_path=shortcut)
    assert res_on["enabled"] is True
    assert shortcut.is_file()

    res_off = set_autostart(False, shortcut_path=shortcut)
    assert res_off["enabled"] is False
    assert not shortcut.is_file()
