"""Phase 8: Health panel, safe backups (excludes keys/tokens), autostart toggle, and status.

Safety rules:
- Backups STRICTLY exclude ``provider_keys.json``, ``connections.json``,
  ``google_client_secret.json``, voiceprints, and any secret/token/model files.
- Start with Windows is strictly OFF by default until the user enables it.
- Never prints or returns raw API keys or tokens.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any, Optional

from openjarvis.core.instant_commands import log_action
from openjarvis.core.paths import get_config_dir

# Files ALLOWED in backups (strict allowlist — never backup keys or tokens!)
BACKUP_ALLOWLIST = (
    "config.toml",
    "daily_store.db",
    "tool_settings.json",
    "action_log.jsonl",
)

# Extra hard-deny check so secrets can never slip in even by accident
BACKUP_DENY_SUBSTRINGS = (
    "provider_keys",
    "connections.json",
    "client_secret",
    "token",
    "voiceprint",
    "speaker_models",
    "wake_models",
    "kws_models",
    ".onnx",
)

# Relative asset folders under repo root included in safe backups (if present)
BACKUP_ASSET_FOLDERS = (
    "reference image",
    "stitch_dual_ai_assistant_interface",
    "frontend/public/assets/vedic",
)


def _is_denied_path(rel_or_name: str) -> bool:
    low = rel_or_name.lower()
    return any(bad in low for bad in BACKUP_DENY_SUBSTRINGS)


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _backups_dir(config_dir: Optional[Path] = None) -> Path:
    return (config_dir or get_config_dir()) / "backups"


def _startup_shortcut_path() -> Path:
    appdata = os.environ.get("APPDATA", "")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "KrishnaAssistant.bat"


def create_safe_backup(
    *,
    config_dir: Optional[Path] = None,
    repo_root: Optional[Path] = None,
) -> dict[str, Any]:
    """Create a zip backup of non-secret settings, notes, reminders, logs & image assets ONLY."""
    cdir = config_dir or get_config_dir()
    rroot = repo_root or _default_repo_root()
    bdir = _backups_dir(cdir)
    bdir.mkdir(parents=True, exist_ok=True)
    ts = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    zip_path = bdir / f"krishna-backup-{ts}.zip"

    included: list[str] = []
    excluded: list[str] = []
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 1. Config / DB / logs allowlist
        for fname in BACKUP_ALLOWLIST:
            fp = cdir / fname
            if fp.is_file():
                if _is_denied_path(fp.name):
                    excluded.append(fname)
                    continue
                zf.write(fp, arcname=f"config/{fname}")
                included.append(f"config/{fname}")

        # Explicitly record skipped secret files in config_dir
        for item in cdir.iterdir() if cdir.is_dir() else ():
            if item.is_file() and item.name not in BACKUP_ALLOWLIST:
                if _is_denied_path(item.name):
                    excluded.append(item.name)

        # 2. User image & design asset folders (still enforcing secret deny-list)
        for rel_folder in BACKUP_ASSET_FOLDERS:
            folder_path = rroot / rel_folder
            if not folder_path.is_dir():
                continue
            for fp in sorted(folder_path.rglob("*")):
                if not fp.is_file():
                    continue
                rel = fp.relative_to(rroot).as_posix()
                if _is_denied_path(rel):
                    excluded.append(rel)
                    continue
                arcname = f"assets/{rel}"
                zf.write(fp, arcname=arcname)
                included.append(arcname)

    log_action("backup_created", f"{zip_path.name} ({len(included)} files)")
    return {
        "ok": True,
        "backup_file": zip_path.name,
        "backup_path": str(zip_path),
        "included": included,
        "excluded_secrets": sorted(set(excluded)),
        "size_bytes": zip_path.stat().st_size,
    }


def restore_safe_backup(
    backup_zip: Path,
    *,
    config_dir: Optional[Path] = None,
    repo_root: Optional[Path] = None,
) -> dict[str, Any]:
    """Safely restore a backup zip into config_dir and repo_root (blocks path traversal & secrets)."""
    cdir = (config_dir or get_config_dir()).resolve()
    rroot = (repo_root or _default_repo_root()).resolve()
    cdir.mkdir(parents=True, exist_ok=True)
    rroot.mkdir(parents=True, exist_ok=True)

    restored: list[str] = []
    skipped: list[str] = []
    with zipfile.ZipFile(backup_zip, "r") as zf:
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            if info.is_dir() or ".." in name.split("/") or name.startswith("/"):
                skipped.append(name)
                continue
            if _is_denied_path(name):
                skipped.append(name)
                continue

            if name.startswith("config/"):
                rel = name.removeprefix("config/")
                if rel not in BACKUP_ALLOWLIST:
                    skipped.append(name)
                    continue
                target = (cdir / rel).resolve()
                if cdir not in target.parents:
                    skipped.append(name)
                    continue
            elif name.startswith("assets/"):
                rel = name.removeprefix("assets/")
                if not any(rel == f or rel.startswith(f + "/") for f in BACKUP_ASSET_FOLDERS):
                    skipped.append(name)
                    continue
                target = (rroot / rel).resolve()
                if rroot not in target.parents:
                    skipped.append(name)
                    continue
            else:
                skipped.append(name)
                continue

            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            restored.append(name)

    log_action("backup_restored", f"{backup_zip.name} ({len(restored)} files)")
    return {
        "ok": True,
        "backup_file": backup_zip.name,
        "restored": restored,
        "skipped": skipped,
    }


def list_backups(*, config_dir: Optional[Path] = None) -> list[dict[str, Any]]:
    bdir = _backups_dir(config_dir)
    if not bdir.is_dir():
        return []
    out = []
    for p in sorted(bdir.glob("krishna-backup-*.zip"), reverse=True):
        out.append({"name": p.name, "size_bytes": p.stat().st_size})
    return out


def get_autostart_status(*, shortcut_path: Optional[Path] = None) -> dict[str, Any]:
    sp = shortcut_path or _startup_shortcut_path()
    return {
        "enabled": sp.is_file(),
        "path": str(sp),
    }


def set_autostart(enabled: bool, *, launcher_path: Optional[Path] = None, shortcut_path: Optional[Path] = None) -> dict[str, Any]:
    """Enable or disable Start with Windows (OFF until user enables it)."""
    sp = shortcut_path or _startup_shortcut_path()
    if not enabled:
        if sp.is_file():
            sp.unlink()
        log_action("autostart_disabled", str(sp))
        return {"ok": True, "enabled": False, "path": str(sp)}

    launcher = launcher_path or (_default_repo_root() / "scripts" / "start_krishna.bat")
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(f'@echo off\ncall "{launcher}"\n', encoding="utf-8")
    log_action("autostart_enabled", str(sp))
    return {"ok": True, "enabled": True, "path": str(sp)}


def get_system_health_summary() -> dict[str, Any]:
    """Return real disk & local component status without exposing secrets."""
    cdir = get_config_dir()
    total, used, free = shutil.disk_usage(cdir if cdir.exists() else Path.home())
    from openjarvis.core.connections import get_google_status, get_telegram_status
    from openjarvis.core.provider_keys import get_active_provider_config, list_provider_status

    providers = list_provider_status()
    return {
        "disk_free_gb": round(free / (1024**3), 1),
        "disk_total_gb": round(total / (1024**3), 1),
        "active_brain": get_active_provider_config(),
        "gemini_key_saved": bool(providers.get("gemini", {}).get("configured")),
        "elevenlabs_key_saved": bool(providers.get("elevenlabs", {}).get("configured")),
        "google": get_google_status(),
        "telegram": get_telegram_status(),
        "autostart": get_autostart_status(),
        "mute_shortcut": "Ctrl+Alt+M",
        "backup_count": len(list_backups()),
        "platform": sys.platform,
    }


__all__ = [
    "BACKUP_ALLOWLIST",
    "BACKUP_ASSET_FOLDERS",
    "BACKUP_DENY_SUBSTRINGS",
    "create_safe_backup",
    "get_autostart_status",
    "get_system_health_summary",
    "list_backups",
    "restore_safe_backup",
    "set_autostart",
]
