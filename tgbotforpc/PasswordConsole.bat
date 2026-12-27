@echo off
chcp 65001 >nul
title PC Assistant - Master Password
cd /d "%~dp0"
set "PY_BIN=python"
if exist "%~dp0..\.venv\Scripts\python.exe" set "PY_BIN=%~dp0..\.venv\Scripts\python.exe"
"%PY_BIN%" console_password_prompt.py
