"""
conftest.py - Настройка sys.path для запуска тестов из корня проекта без побочных эффектов.
"""

import sys
from pathlib import Path

PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)
