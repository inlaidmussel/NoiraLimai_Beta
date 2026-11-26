"""
ai_core.py - Общая точка доступа к ядру ИИ NoiraLimai (AssistantAICore,
SettingsManager, PCActionEngine, TelemetryService) для Assistant и discordbot.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = PROJECT_ROOT / "Assistant"

if ASSISTANT_DIR.exists() and str(ASSISTANT_DIR) not in sys.path:
    sys.path.insert(0, str(ASSISTANT_DIR))

from backend_engine import (  # noqa: E402
    AssistantAICore,
    PCActionEngine,
    SettingsManager,
    TelemetryService,
)

__all__ = [
    "ASSISTANT_DIR",
    "AssistantAICore",
    "PCActionEngine",
    "SettingsManager",
    "TelemetryService",
    "create_ai_core",
    "get_global_ai_core",
]

_global_ai_core: Optional[AssistantAICore] = None


def create_ai_core() -> AssistantAICore:
    """Создает новый экземпляр AssistantAICore со стандартными менеджерами."""
    return AssistantAICore(SettingsManager(), PCActionEngine(), TelemetryService())


def get_global_ai_core() -> AssistantAICore:
    """Возвращает лениво инициализируемый синглтон AssistantAICore."""
    global _global_ai_core
    if _global_ai_core is None:
        _global_ai_core = create_ai_core()
    return _global_ai_core
