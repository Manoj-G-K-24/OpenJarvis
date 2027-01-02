# Krishna Assistant — Backup & Restore Guide

Backups are created in `C:\Users\manoj\.openjarvis\backups\krishna-backup-YYYYMMDD-HHMMSS.zip` (either from **Health & Backup → Create Backup** in the web app or `POST /v1/finishing/backup`).

## What Is Included
- **Settings & Local Data (`config/` inside the zip):**
  - `config.toml`
  - `daily_store.db` (local memory, notes, reminders, profile)
  - `tool_settings.json` (your allowed folders list)
  - `action_log.jsonl` (redacted action log)
- **Design & Image Assets (`assets/` inside the zip):**
  - `reference image/`
  - `stitch_dual_ai_assistant_interface/`
  - `frontend/public/assets/vedic/`

## What Is Strictly Excluded (Never Backed Up)
- `provider_keys.json` (Gemini / ElevenLabs API keys)
- `connections.json` (Google OAuth tokens & Telegram bot token)
- `google_client_secret.json`
- Voiceprints & `.onnx` speech / wake / KWS models

## How to Restore (Tested)

### 1. Stop the running server first
Close the terminal running `jarvis serve` (or stop it from Task Manager) so `daily_store.db` is not locked.

### 2. Run the safe restore helper from `D:\JARVIS`
Replace `<BACKUP_ZIP>` with your actual zip path:

```powershell
d:\JARVIS\.venv\Scripts\python.exe -c "from pathlib import Path; from openjarvis.core.finishing import restore_safe_backup; print(restore_safe_backup(Path(r'C:\Users\manoj\.openjarvis\backups\<BACKUP_ZIP>')))"
```

The helper automatically:
- Restores `config/*` → `C:\Users\manoj\.openjarvis\`
- Restores `assets/*` → `D:\JARVIS\`
- Blocks path traversal (`..`), unlisted files, and any secret/token/model filenames.

### 3. Re-add secrets manually (never stored in backups)
1. Start Krishna with `scripts\start_krishna.bat` (opens `http://127.0.0.1:8000`).
2. Open **Settings (sliders)** and re-enter your **Gemini** and **ElevenLabs** API keys if restoring onto a new laptop.
3. Re-add `google_client_secret.json` and reconnect Google/Telegram inside **Connections** if needed.
4. Rebuild the frontend (`cd frontend && npm run build`) if you restored `frontend/public/assets/vedic/` onto a fresh clone.
