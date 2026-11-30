@echo off
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" %*
set "start_status=%errorlevel%"
if not "%start_status%"=="0" pause
exit /b %start_status%
