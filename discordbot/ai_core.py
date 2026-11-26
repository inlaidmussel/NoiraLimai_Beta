"""
ai_core.py - Модуль-мост ядра ИИ NoiraLimai для discordbot.
Делегирует общую логику в shared/ai_core.py.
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
    create_ai_core,
)

__all__ = [
    "AssistantAICore",
    "SettingsManager",
    "PCActionEngine",
    "TelemetryService",
    "create_ai_core",
]
