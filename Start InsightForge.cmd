@echo off
setlocal
cd /d "%~dp0"
title InsightForge
echo Keep this window open while using InsightForge.
echo If the browser does not open, visit http://127.0.0.1:8000/
echo Close this window to stop the server.
echo.
if exist "%USERPROFILE%\miniconda3\python.exe" (
    "%USERPROFILE%\miniconda3\python.exe" -B backend\server.py --open --port 8000
) else (
    python -B backend\server.py --open --port 8000
)
if errorlevel 1 (
    echo Could not start InsightForge. If it is already running, use the address above.
    pause
)
