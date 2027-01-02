@echo off
setlocal
set JARVIS_NUM_CTX=4096
cd /d D:\JARVIS
start "" "http://127.0.0.1:8000"
"D:\JARVIS\.venv\Scripts\jarvis.exe" serve --host 127.0.0.1 --port 8000
