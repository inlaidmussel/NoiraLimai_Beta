"""
config.py - Управление конфигурацией Discord-бота NoiraLimai.
"""

import os
import json
from pathlib import Path
from typing import Dict, Any, List

BOT_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BOT_DIR / "discord_config.json"
BRIDGE_FILE = BOT_DIR / "bot_control_bridge.json"

DEFAULT_CONFIG: Dict[str, Any] = {
    "token": "",
    "prefix": "!",
    "allowed_channels": [],
    "authorized_users": [],
    "default_voice_channel_id": "",
    "default_volume": 10,
    "autostart": False,
    "enabled": False,
    "stream_port": 8095,
}


def load_config() -> Dict[str, Any]:
    if not CONFIG_FILE.exists():
        save_config(DEFAULT_CONFIG)
        return DEFAULT_CONFIG.copy()
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        # Объединяем с дефолтными полями
        merged = DEFAULT_CONFIG.copy()
        merged.update(data)
        return merged
    except Exception:
        return DEFAULT_CONFIG.copy()


def save_config(cfg: Dict[str, Any]) -> bool:
    try:
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        return True
    except Exception:
        return False
