@echo off
setlocal
set JARVIS_NUM_CTX=4096
cd /d D:\JARVIS
start "" "msedge.exe" --app=http://127.0.0.1:8000 --window-size=420,420
"D:\JARVIS\.venv\Scripts\jarvis.exe" serve --host 127.0.0.1 --port 8000
