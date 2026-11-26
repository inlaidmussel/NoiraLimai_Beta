"""
settings_manager.py - Модуль совместимости для обратного вызова настроек NoiraLimai Assistant.
Перенаправляет вызовы в backend_engine.py.
"""
import sys
from pathlib import Path

_CURRENT_DIR = str(Path(__file__).resolve().parent)
if _CURRENT_DIR not in sys.path:
    sys.path.insert(0, _CURRENT_DIR)

from backend_engine import ComputerSettings, SettingsManager

__all__ = ["ComputerSettings", "SettingsManager"]
