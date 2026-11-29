@echo off
chcp 65001 >nul
echo Installing scheduled task: Resonance Daily Refresh (13:35)...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_resonance_task_v1.ps1"
echo.
pause
