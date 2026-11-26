@echo off
chcp 65001 >nul
title PC Assistant Console
cd /d "%~dp0"

echo ========================================================
echo    PC Assistant — Консоль управления Telegram-ботом ПК
echo ========================================================
echo.

:: Проверяем, запущен ли уже фоновый бот
tasklist /fi "imagename eq PCAssistant.exe" 2>nul | find /i "PCAssistant.exe" >nul
if %ERRORLEVEL% equ 0 (
    echo [ℹ️] Telegram-бот уже активен и работает в фоне.
    echo Открываю интерактивную консоль ввода мастер-пароля...
    echo.
    python console_password_prompt.py
    goto end
)

:: Если не запущен — запускаем полный процесс
if exist "PCAssistant.exe" (
    "PCAssistant.exe"
) else (
    python telegram_userbot.py
)

:end
pause
