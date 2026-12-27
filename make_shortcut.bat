@echo off
cd /d %~dp0
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make_shortcut.ps1"
if errorlevel 1 (
  echo.
  echo Shortcut creation failed. Please show this screen to Kinako.
)
pause
