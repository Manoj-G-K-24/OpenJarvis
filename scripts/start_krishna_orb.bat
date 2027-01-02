@echo off
setlocal
set JARVIS_NUM_CTX=4096
set "REPO_ROOT=%~dp0.."
cd /d "%REPO_ROOT%"
if not exist "%REPO_ROOT%\.venv\Scripts\jarvis.exe" (
    echo Virtual environment not found. Run scripts\setup_windows.ps1 first.
    pause
    exit /b 1
)
start "" "msedge.exe" --app=http://127.0.0.1:8000 --window-size=420,420
"%REPO_ROOT%\.venv\Scripts\jarvis.exe" serve --host 127.0.0.1 --port 8000
