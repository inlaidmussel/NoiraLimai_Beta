"""
ai_core.py - Модуль совместимости NoiraLimai Assistant.
Делегирует общую инициализацию ядра ИИ в shared/ai_core.py.
"""

import sys
from pathlib import Path

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from shared.ai_core import (  # noqa: E402
    AssistantAICore,
    PCActionEngine,
    SettingsManager,
    TelemetryService,
    get_global_ai_core,
)

__all__ = [
    "AssistantAICore",
    "SettingsManager",
    "PCActionEngine",
    "TelemetryService",
    "global_ai_core",
]

global_ai_core = get_global_ai_core()
