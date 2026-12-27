@echo off
chcp 65001 >nul
title PC Assistant - Disable Autostart
cd /d "%~dp0"

echo ========================================================
echo    Removing PC Assistant from Windows Autostart
echo ========================================================
echo.

if exist "PCAssistant.exe" (
    "PCAssistant.exe" --uninstall-startup
) else (
    python telegram_userbot.py --uninstall-startup
)

echo.
echo Press any key to exit...
pause >nul
