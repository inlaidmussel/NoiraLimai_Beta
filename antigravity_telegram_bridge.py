"""
Antigravity Telegram Bridge
Allows Antigravity, NoiraLimai, and background scripts to send messages,
notifications, and files to the user's authorized Telegram account.
"""
import os
import json
import time
from pathlib import Path
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent / "tgbotforpc"
CONTROL_BRIDGE_FILE = BASE_DIR / "control_bridge.json"
AUTH_USERS_FILE = BASE_DIR / "authorized_users.json"
BRIDGE_LOG_FILE = Path(__file__).resolve().parent / "antigravity_bridge.json"


def send_telegram_message(text: str, chat_id: Optional[int] = None, media_path: Optional[str] = None) -> bool:
    """
    Sends a message or file to the user's authorized Telegram account.
    If chat_id is not specified, uses the first authorized user ID.
    """
    try:
        if not chat_id and AUTH_USERS_FILE.exists():
            try:
                data = json.loads(AUTH_USERS_FILE.read_text(encoding="utf-8"))
                users = data.get("users", [])
                if users:
                    chat_id = users[0]
            except Exception:
                pass

        payload = {
            "action": "send_message",
            "chat_id": chat_id,
            "text": text,
            "media": str(media_path) if media_path else None,
            "timestamp": time.time()
        }
        CONTROL_BRIDGE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except Exception as e:
        print(f"Error sending to Telegram: {e}")
        return False


def get_latest_antigravity_commands(limit: int = 5) -> list:
    """Reads latest commands forwarded from Telegram to Antigravity."""
    if not BRIDGE_LOG_FILE.exists():
        return []
    try:
        entries = json.loads(BRIDGE_LOG_FILE.read_text(encoding="utf-8"))
        if isinstance(entries, list):
            return entries[-limit:]
    except Exception:
        pass
    return []
