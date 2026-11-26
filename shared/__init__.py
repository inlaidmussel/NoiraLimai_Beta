"""
shared - Переиспользуемые общие модули для NoiraLimai PC Control
(Assistant, discordbot, tgbotforpc).
"""

from .activity_logger import (
    BaseActivityLogger,
    DiscordActivityLogger,
    TelegramActivityLogger,
    global_discord_activity_logger,
    global_tg_activity_logger,
)
from .logging_utils import RotatingStreamWrapper, create_rotating_handler, setup_background_stdio
from .process_utils import (
    build_shutdown_args,
    launch_no_shell,
    open_with_os,
    resolve_windows_unquoted_executable,
    run_command_no_shell,
    split_command_args,
)
from .system_event_hub import (
    SystemEvent,
    SystemEventHub,
    emit_error,
    emit_event,
    emit_probe,
    global_event_hub,
)

import os as _os
from pathlib import Path as _Path


def read_env_var(name: str, default: str = "") -> str:
    """Читает переменную окружения с fallback на корневой .env и Assistant/.env."""
    val = _os.environ.get(name, "").strip().strip('"').strip("'")
    if val:
        return val
    project_root = _Path(__file__).resolve().parent.parent
    for env_path in (project_root / ".env", project_root / "Assistant" / ".env"):
        if not env_path.exists():
            continue
        try:
            for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == name:
                    found = v.strip().strip('"').strip("'")
                    if found:
                        return found
        except Exception:
            pass
    return default


__all__ = [
    "BaseActivityLogger",
    "DiscordActivityLogger",
    "TelegramActivityLogger",
    "global_discord_activity_logger",
    "global_tg_activity_logger",
    "RotatingStreamWrapper",
    "create_rotating_handler",
    "setup_background_stdio",
    "build_shutdown_args",
    "launch_no_shell",
    "open_with_os",
    "resolve_windows_unquoted_executable",
    "run_command_no_shell",
    "split_command_args",
    "SystemEvent",
    "SystemEventHub",
    "global_event_hub",
    "emit_event",
    "emit_probe",
    "emit_error",
    "read_env_var",
]
