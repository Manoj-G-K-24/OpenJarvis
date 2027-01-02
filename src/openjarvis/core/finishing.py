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


def _backups_dir(config_dir: Optional[Path] = None) -> Path:
    return (config_dir or get_config_dir()) / "backups"


def _startup_shortcut_path() -> Path:
    appdata = os.environ.get("APPDATA", "")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "KrishnaAssistant.bat"


def create_safe_backup(*, config_dir: Optional[Path] = None) -> dict[str, Any]:
    """Create a zip backup of non-secret settings, notes, reminders & logs ONLY."""
    cdir = config_dir or get_config_dir()
    bdir = _backups_dir(cdir)
    bdir.mkdir(parents=True, exist_ok=True)
    ts = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    zip_path = bdir / f"krishna-backup-{ts}.zip"

    included: list[str] = []
    excluded: list[str] = []
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname in BACKUP_ALLOWLIST:
            fp = cdir / fname
            if fp.is_file():
                low = fp.name.lower()
                if any(bad in low for bad in BACKUP_DENY_SUBSTRINGS):
                    excluded.append(fname)
                    continue
                zf.write(fp, arcname=fname)
                included.append(fname)
        # Note explicitly which sensitive files were skipped
        for item in cdir.iterdir() if cdir.is_dir() else ():
            if item.is_file() and item.name not in BACKUP_ALLOWLIST:
                if any(bad in item.name.lower() for bad in BACKUP_DENY_SUBSTRINGS):
                    excluded.append(item.name)

    log_action("backup_created", f"{zip_path.name} ({len(included)} files)")
    return {
        "ok": True,
        "backup_file": zip_path.name,
        "backup_path": str(zip_path),
        "included": included,
        "excluded_secrets": sorted(set(excluded)),
        "size_bytes": zip_path.stat().st_size,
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

    launcher = launcher_path or Path("D:/JARVIS/scripts/start_krishna.bat")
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
    "BACKUP_DENY_SUBSTRINGS",
    "create_safe_backup",
    "get_autostart_status",
    "get_system_health_summary",
    "list_backups",
    "set_autostart",
]
