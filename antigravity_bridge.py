"""
antigravity_bridge.py - Двусторонний коммуникационный мост между NoiraLimai и Antigravity.

Обеспечивает:
1. Передачу команд из Telegram / Диалога NoiraLimai напрямую в рабочий контекст Antigravity
2. Отслеживание статуса задач Antigravity и получение ответов
3. Отправку уведомлений и отчетов от Antigravity обратно пользователю в Telegram через NoiraLimai
"""

import os
import sys
import json
import uuid
import logging
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple

logger = logging.getLogger("AntigravityBridge")

BASE_DIR = Path(__file__).resolve().parent
BRIDGE_LOG_FILE = BASE_DIR / "antigravity_bridge.json"
TGBOT_DIR = BASE_DIR / "tgbotforpc"
CONTROL_BRIDGE_FILE = TGBOT_DIR / "control_bridge.json"
AUTH_USERS_FILE = TGBOT_DIR / "authorized_users.json"
BRAIN_BASE_DIR = Path.home() / ".gemini" / "antigravity" / "brain"

CURRENT_CONVERSATION_ID = os.getenv("ANTIGRAVITY_CONVERSATION_ID", "")


class AntigravityBridge:
    """Мост взаимодействия между помощницей NoiraLimai и AI-агентом Antigravity."""

    @classmethod
    def get_active_conversation_id(cls) -> str:
        """Определяет ID текущего активного диалога Antigravity."""
        if BRAIN_BASE_DIR.exists():
            try:
                candidates = [
                    d for d in BRAIN_BASE_DIR.iterdir()
                    if d.is_dir() and not d.name.startswith(".") and d.name not in ["scratch", "tempmediaStorage"]
                ]
                if candidates:
                    candidates.sort(key=lambda x: x.stat().st_mtime, reverse=True)
                    return candidates[0].name
            except Exception:
                pass
        return CURRENT_CONVERSATION_ID

    @classmethod
    def send_to_antigravity(cls, text: str, sender: str = "Telegram/NoiraLimai") -> Tuple[bool, str, Dict[str, Any]]:
        """
        Передает команду в Antigravity:
        1. Добавляет сообщение в системную очередь undelivered сообщений
        2. Записывает запрос в antigravity_bridge.json
        """
        if not text or not text.strip():
            return False, "Текст запроса пуст.", {}

        clean_text = text.strip()
        msg_id = str(uuid.uuid4())
        now_iso = datetime.now(timezone.utc).isoformat()
        conv_id = cls.get_active_conversation_id()

        # 1. Запись в undelivered директорию агента
        delivered_to_undelivered = False
        try:
            undelivered_dir = BRAIN_BASE_DIR / conv_id / ".system_generated" / "messages" / "undelivered"
            undelivered_dir.mkdir(parents=True, exist_ok=True)
            msg_payload = {
                "id": msg_id,
                "recipient": conv_id,
                "sender": sender,
                "priority": "MESSAGE_PRIORITY_HIGH",
                "timestamp": now_iso,
                "renderDetails": {
                    "messageTitle": "Входящая задача от пользователя через NoiraLimai"
                },
                "content": f"Входящая команда от пользователя ({sender}):\n\n{clean_text}"
            }
            msg_file = undelivered_dir / f"{msg_id}.json"
            msg_file.write_text(json.dumps(msg_payload, ensure_ascii=False, indent=2), encoding="utf-8")
            delivered_to_undelivered = True
        except Exception as e:
            logger.warning(f"Не удалось записать в undelivered: {e}")

        # 2. Логирование в antigravity_bridge.json
        try:
            entries = []
            if BRIDGE_LOG_FILE.exists():
                try:
                    entries = json.loads(BRIDGE_LOG_FILE.read_text(encoding="utf-8"))
                    if not isinstance(entries, list):
                        entries = []
                except Exception:
                    entries = []

            entry = {
                "id": msg_id,
                "conversation_id": conv_id,
                "source": sender,
                "text": clean_text,
                "timestamp": now_iso,
                "status": "delivered_to_antigravity",
                "delivered_system": delivered_to_undelivered,
                "reply": None,
                "reply_timestamp": None
            }
            entries.append(entry)
            BRIDGE_LOG_FILE.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            logger.warning(f"Ошибка сохранения bridge-лога: {e}")

        msg = (
            f"🚀 **Команда успешно передана в Antigravity!**\n\n"
            f"• **Запрос:** «{clean_text}»\n"
            f"• **ID задачи:** `{msg_id[:8]}`\n"
            f"• **Маршрут:** `Telegram` ➡️ `NoiraLimai` ➡️ `Antigravity`\n"
            f"• **Контекст:** `{conv_id[:8]}...`\n\n"
            f"✨ Сообщение помещено в очередь задач AI-агента Antigravity."
        )
        return True, msg, {
            "status": "success",
            "msg_id": msg_id,
            "conversation_id": conv_id,
            "text": clean_text
        }

    @classmethod
    def get_status(cls) -> Dict[str, Any]:
        """Возвращает статус последних переданных задач и ответов от Antigravity."""
        entries = []
        if BRIDGE_LOG_FILE.exists():
            try:
                data = json.loads(BRIDGE_LOG_FILE.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    entries = data
            except Exception:
                pass

        conv_id = cls.get_active_conversation_id()
        last_entry = entries[-1] if entries else None

        return {
            "active_conversation": conv_id,
            "total_bridged_tasks": len(entries),
            "last_task": last_entry,
            "status": "active"
        }

    @classmethod
    def post_reply_from_antigravity(cls, reply_text: str, task_id: Optional[str] = None) -> bool:
        """Позволяет Antigravity записать ответ на задачу в мост."""
        if not BRIDGE_LOG_FILE.exists():
            return False
        try:
            entries = json.loads(BRIDGE_LOG_FILE.read_text(encoding="utf-8"))
            now_iso = datetime.now(timezone.utc).isoformat()
            if not isinstance(entries, list):
                return False

            if task_id:
                for e in entries:
                    if e.get("id") == task_id or (task_id and e.get("id", "").startswith(task_id)):
                        e["reply"] = reply_text
                        e["reply_timestamp"] = now_iso
                        e["status"] = "completed"
                        break
            elif entries:
                entries[-1]["reply"] = reply_text
                entries[-1]["reply_timestamp"] = now_iso
                entries[-1]["status"] = "completed"

            BRIDGE_LOG_FILE.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
            return True
        except Exception as e:
            logger.error(f"Ошибка записи ответа Antigravity: {e}")
            return False

    @classmethod
    def send_telegram_notification(cls, text: str, chat_id: Any = None) -> bool:
        """
        Отправляет отчет или уведомление от Antigravity в Telegram через сервис NoiraLimai.
        По умолчанию отправляет авторизованному владельцу (из authorized_users.json или TELEGRAM_OWNER_ID).
        """
        target_chat = chat_id
        if not target_chat:
            if AUTH_USERS_FILE.exists():
                try:
                    adata = json.loads(AUTH_USERS_FILE.read_text(encoding="utf-8"))
                    users = adata.get("users", [])
                    if users:
                        target_chat = users[0]
                except Exception:
                    pass
        if not target_chat:
            try:
                from shared import read_env_var

                env_owner = read_env_var("TELEGRAM_OWNER_ID", "")
            except Exception:
                env_owner = os.getenv("TELEGRAM_OWNER_ID", "").strip()
            if env_owner.isdigit():
                target_chat = int(env_owner)
        if not target_chat:
            logger.warning("Не задан Telegram chat_id владельца (authorized_users.json / TELEGRAM_OWNER_ID)")
            return False

        payload = {
            "action": "send_message",
            "chat_id": target_chat,
            "text": text,
            "timestamp": datetime.now().isoformat()
        }
        try:
            CONTROL_BRIDGE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            return True
        except Exception as e:
            logger.error(f"Ошибка отправки Telegram-уведомления через control_bridge: {e}")
            return False
