"""Unit tests for Phase 8: safe backups (incl. image folders, excl. secrets), restore, and autostart."""

from __future__ import annotations

import zipfile
from pathlib import Path

from openjarvis.core.finishing import (
    create_safe_backup,
    get_autostart_status,
    list_backups,
    restore_safe_backup,
    set_autostart,
)


def test_backup_includes_assets_and_excludes_secrets(tmp_path: Path) -> None:
    cfg = tmp_path / "cfg"
    repo = tmp_path / "repo"
    cfg.mkdir()
    (repo / "reference image").mkdir(parents=True)
    (repo / "stitch_dual_ai_assistant_interface" / "hud").mkdir(parents=True)
    (repo / "frontend" / "public" / "assets" / "vedic").mkdir(parents=True)

    # Non-secret config/db
    (cfg / "config.toml").write_text('[assistant]\nname = "Krishna"\n', encoding="utf-8")
    (cfg / "daily_store.db").write_bytes(b"sqlite-fake")
    # Secrets that MUST be excluded
    (cfg / "provider_keys.json").write_text('{"secret":"MUST_NOT_BACKUP"}', encoding="utf-8")
    (cfg / "connections.json").write_text('{"token":"MUST_NOT_BACKUP"}', encoding="utf-8")
    (cfg / "google_client_secret.json").write_text('{"client_secret":"NO"}', encoding="utf-8")
    (cfg / "my_voiceprint.onnx").write_bytes(b"voice")

    # Design & generated image assets
    (repo / "reference image" / "ref.jpg").write_bytes(b"ref-img")
    (repo / "stitch_dual_ai_assistant_interface" / "hud" / "screen.png").write_bytes(b"screen-img")
    (repo / "frontend" / "public" / "assets" / "vedic" / "krishna.webp").write_bytes(b"webp-img")
    # Sneaky secret inside an asset folder MUST still be excluded
    (repo / "reference image" / "api_token.txt").write_text("NO", encoding="utf-8")

    res = create_safe_backup(config_dir=cfg, repo_root=repo)
    assert res["ok"] is True

    with zipfile.ZipFile(res["backup_path"], "r") as zf:
        names = set(zf.namelist())
    assert "config/config.toml" in names
    assert "config/daily_store.db" in names
    assert "assets/reference image/ref.jpg" in names
    assert "assets/stitch_dual_ai_assistant_interface/hud/screen.png" in names
    assert "assets/frontend/public/assets/vedic/krishna.webp" in names
    assert "config/provider_keys.json" not in names
    assert "config/connections.json" not in names
    assert "config/google_client_secret.json" not in names
    assert "config/my_voiceprint.onnx" not in names
    assert "assets/reference image/api_token.txt" not in names
    assert len(list_backups(config_dir=cfg)) == 1

    # Restore into clean target directories and verify byte-for-byte match
    restore_cfg = tmp_path / "restored_cfg"
    restore_repo = tmp_path / "restored_repo"
    rest = restore_safe_backup(Path(res["backup_path"]), config_dir=restore_cfg, repo_root=restore_repo)
    assert rest["ok"] is True
    assert (restore_cfg / "config.toml").read_text(encoding="utf-8") == '[assistant]\nname = "Krishna"\n'
    assert (restore_cfg / "daily_store.db").read_bytes() == b"sqlite-fake"
    assert (restore_repo / "reference image" / "ref.jpg").read_bytes() == b"ref-img"
    assert (restore_repo / "stitch_dual_ai_assistant_interface" / "hud" / "screen.png").read_bytes() == b"screen-img"
    assert (restore_repo / "frontend" / "public" / "assets" / "vedic" / "krishna.webp").read_bytes() == b"webp-img"
    assert not (restore_cfg / "provider_keys.json").exists()


def test_restore_blocks_traversal_and_unlisted_files(tmp_path: Path) -> None:
    zpath = tmp_path / "bad.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("config/../../evil.txt", "bad")
        zf.writestr("config/provider_keys.json", "bad")
        zf.writestr("random/file.txt", "bad")
    res = restore_safe_backup(zpath, config_dir=tmp_path / "c", repo_root=tmp_path / "r")
    assert res["restored"] == []
    assert len(res["skipped"]) == 3


def test_autostart_off_by_default_and_toggles_cleanly(tmp_path: Path) -> None:
    shortcut = tmp_path / "KrishnaAssistant.bat"
    assert get_autostart_status(shortcut_path=shortcut)["enabled"] is False

    res_on = set_autostart(True, shortcut_path=shortcut)
    assert res_on["enabled"] is True
    assert shortcut.is_file()

    res_off = set_autostart(False, shortcut_path=shortcut)
    assert res_off["enabled"] is False
    assert not shortcut.is_file()
