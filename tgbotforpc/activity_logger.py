"""
activity_logger.py - Точка совместимости журнала активности Telegram-бота.
Общая реализация вынесена в shared/activity_logger.py.
"""

import sys
from pathlib import Path

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from shared.activity_logger import (  # noqa: E402
    TelegramActivityLogger,
    global_tg_activity_logger,
)

__all__ = ["TelegramActivityLogger", "global_tg_activity_logger"]
