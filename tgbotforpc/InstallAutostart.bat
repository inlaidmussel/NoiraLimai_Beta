@echo off
chcp 65001 >nul
title PC Assistant - Enable Autostart
cd /d "%~dp0"

echo ========================================================
echo    Adding PC Assistant to Windows Autostart
echo ========================================================
echo.

if exist "PCAssistant.exe" (
    "PCAssistant.exe" --install-startup
) else (
    python telegram_userbot.py --install-startup
)

echo.
echo Press any key to exit...
pause >nul
