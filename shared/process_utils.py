"""
process_utils.py - Безопасный разбор аргументов и запуск процессов без shell=True.
Обеспечивает защиту от command injection при передаче строковых команд,
путей реестра Windows, системных команд питания и открытия файлов/URL.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import webbrowser
from pathlib import Path
from typing import Any, List, Optional

_SHELL_OPERATOR_CHARS = set("&|;<>")
_ALLOWED_SHUTDOWN_FLAGS = frozenset({
    "/s", "/r", "/a", "/h", "/l", "/f", "/t",
    "-s", "-r", "-a", "-h", "-l", "-f", "-t",
})


def split_command_args(cmd_text: str, reject_shell_operators: bool = False) -> List[str]:
    """
    Разбирает командную строку в список аргументов для subprocess (shell=False).

    На Windows использует posix=False, чтобы сохранять обратные слеши в путях,
    и аккуратно снимает парные внешние кавычки после проверки неэкранированных
    операторов оболочки (&, |, ;, <, >).
    """
    text = (cmd_text or "").strip()
    if not text:
        return []

    raw_tokens = shlex.split(text, posix=(os.name != "nt"))
    cleaned: List[str] = []

    for tok in raw_tokens:
        is_quoted = (
            len(tok) >= 2
            and tok[0] == tok[-1]
            and tok[0] in ('"', "'")
        )
        if reject_shell_operators and not is_quoted:
            if any(ch in _SHELL_OPERATOR_CHARS for ch in tok):
                raise ValueError(
                    "Операторы оболочки (&, &&, ||, |, ;, >, <) запрещены по соображениям безопасности."
                )

        if is_quoted:
            cleaned.append(tok[1:-1])
        else:
            cleaned.append(tok)

    return cleaned


def resolve_windows_unquoted_executable(args: List[str]) -> List[str]:
    """
    Восстанавливает путь с пробелами без кавычек из реестра Windows (например, UninstallString).
    Если args[0] не является готовым бинарником, объединяет префиксы до расширения .exe/.msi/.bat/.cmd.
    """
    if len(args) <= 1:
        return args

    first = args[0]
    exe_exts = (".exe", ".msi", ".bat", ".cmd")
    if first.lower().endswith(exe_exts) or os.path.exists(first):
        return args

    looks_like_drive_path = bool(re.match(r"^[a-zA-Z]:[/\\]", first)) or first.startswith("\\\\")
    for idx in range(2, len(args) + 1):
        candidate = " ".join(args[:idx])
        if candidate.lower().endswith(exe_exts):
            if os.path.exists(candidate) or looks_like_drive_path:
                return [candidate] + args[idx:]
    return args


def build_shutdown_args(cmd_text: str) -> List[str]:
    """
    Преобразует команду управления питанием ('shutdown ...', 'reboot', 'poweroff')
    в безопасный список аргументов для shutdown.exe (shell=False).
    """
    tokens = split_command_args(cmd_text, reject_shell_operators=True)
    if not tokens:
        raise ValueError("Пустая команда управления питанием.")

    head = Path(tokens[0]).stem.lower()
    if head == "reboot" and len(tokens) == 1:
        return ["shutdown.exe", "/r", "/t", "0"]
    if head == "poweroff" and len(tokens) == 1:
        return ["shutdown.exe", "/s", "/t", "0"]
    if head != "shutdown":
        raise ValueError(f"Недопустимая команда питания: {tokens[0]}")

    result = ["shutdown.exe"]
    expect_timeout = False
    for arg in tokens[1:]:
        low = arg.lower()
        if expect_timeout:
            if not arg.isdigit():
                raise ValueError(f"Ожидалось целое число секунд после /t, получено: {arg}")
            result.append(arg)
            expect_timeout = False
            continue
        if low in _ALLOWED_SHUTDOWN_FLAGS:
            result.append(arg)
            if low in ("/t", "-t"):
                expect_timeout = True
        else:
            raise ValueError(f"Недопустимый аргумент команды shutdown: {arg}")

    if expect_timeout:
        raise ValueError("Не указано количество секунд после флага /t.")

    return result


def open_with_os(target: str) -> None:
    """Открывает файл, каталог, пакетный скрипт или URL средствами ОС без shell=True."""
    target_str = str(target)
    if os.name == "nt":
        os.startfile(target_str)
    elif target_str.startswith(("http://", "https://", "steam://", "ms-settings:")):
        webbrowser.open(target_str)
    else:
        subprocess.Popen(["xdg-open", target_str], shell=False)


def run_command_no_shell(
    cmd_text: str,
    timeout: int = 20,
    errors: str = "replace",
    reject_shell_operators: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Выполняет внешнюю команду списком аргументов через subprocess.run(..., shell=False)."""
    args = resolve_windows_unquoted_executable(
        split_command_args(cmd_text, reject_shell_operators=reject_shell_operators)
    )
    if not args:
        raise ValueError("Пустая команда для выполнения.")

    return subprocess.run(
        args,
        shell=False,
        capture_output=True,
        text=True,
        timeout=timeout,
        errors=errors,
    )


def launch_no_shell(
    args: List[str],
    cwd: Optional[str] = None,
    startupinfo: Any = None,
    creationflags: int = 0,
) -> subprocess.Popen[Any]:
    """Запускает процесс без shell=True по готовому списку аргументов."""
    return subprocess.Popen(
        args,
        cwd=cwd,
        startupinfo=startupinfo,
        creationflags=creationflags,
        shell=False,
    )
