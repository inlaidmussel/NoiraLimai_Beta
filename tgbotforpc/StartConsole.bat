@echo off
chcp 65001 >nul
title PC Assistant Console
cd /d "%~dp0"

echo ========================================================
echo    PC Assistant - Konsol upravleniya Telegram-botom PK
echo ========================================================
echo.

set "PY_BIN=python"
if exist "%~dp0..\.venv\Scripts\python.exe" set "PY_BIN=%~dp0..\.venv\Scripts\python.exe"

REM Check if background bot is already running
tasklist /fi "imagename eq PCAssistant.exe" 2>nul | find /i "PCAssistant.exe" >nul
if %ERRORLEVEL% equ 0 (
    echo [INFO] Telegram-bot uzhe aktiven i rabotaet v fone.
    echo Otkryvayu konsol vvoda master-parolya...
    echo.
    "%PY_BIN%" console_password_prompt.py
    goto end
)

REM Start full process if not running
if exist "PCAssistant.exe" (
    "PCAssistant.exe"
) else (
    "%PY_BIN%" telegram_userbot.py
)

:end
pause
