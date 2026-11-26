@echo off
chcp 65001 >nul
title PC Assistant — Ввод мастер-пароля
cd /d "%~dp0"
python console_password_prompt.py
