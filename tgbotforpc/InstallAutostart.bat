@echo off
chcp 65001 >nul
title Включение автозагрузки PC Assistant
cd /d "%~dp0"

echo ========================================================
echo    Добавление PC Assistant в автозагрузку Windows
echo ========================================================
echo.

if exist "PCAssistant.exe" (
    "PCAssistant.exe" --install-startup
) else (
    python telegram_userbot.py --install-startup
)

echo.
echo Нажмите любую клавишу для выхода...
pause >nul
