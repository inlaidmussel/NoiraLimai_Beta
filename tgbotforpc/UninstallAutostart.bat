@echo off
chcp 65001 >nul
title Отключение автозагрузки PC Assistant
cd /d "%~dp0"

echo ========================================================
echo    Удаление PC Assistant из автозагрузки Windows
echo ========================================================
echo.

if exist "PCAssistant.exe" (
    "PCAssistant.exe" --uninstall-startup
) else (
    python telegram_userbot.py --uninstall-startup
)

echo.
echo Нажмите любую клавишу для выхода...
pause >nul
