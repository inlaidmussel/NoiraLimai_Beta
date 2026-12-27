"""
integrations_manager.py - Менеджер конфигурации меню «Интеграции» для NoiraLimai.
Управляет сохранением и валидацией настроек внешних аккаунтов:
1. Личный Telegram-аккаунт (Telethon MTProto Userbot)
2. Telegram-аккаунт-бот (Bot API для удаленного контроля)
3. Почта Gmail (Google Mail API / IMAP мониторинг писем)
"""

import json
import logging
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, Optional

logger = logging.getLogger("IntegrationsManager")

BASE_DIR = Path(__file__).resolve().parent
INTEGRATIONS_CONFIG_PATH = BASE_DIR / "integrations_config.json"

DEFAULT_INTEGRATIONS_CONFIG: Dict[str, Any] = {
    "telegram_user": {
        "name": "Личный Telegram-аккаунт",
        "phone": "",
        "status": "not_authorized",
        "status_label": "Не авторизован",
        "enabled": False,
        "last_sync": "",
        "description": "После интеграции NoiraLimai в ваш Telegram-аккаунт, она сможет передавать вашим контактам сообщения и напоминания прямо из диалога приложения."
    },
    "telegram_bot": {
        "name": "Telegram-аккаунт-бот (Управление ПК)",
        "status": "stopped",
        "status_label": "Остановлен",
        "enabled": False,
        "autostart_with_app": True,
        "autostart_windows": False,
        "master_password": "",
        "last_sync": "",
        "description": "Удаленное управление компьютером через Telegram со смартфона: скриншоты (/screen), статус железа (/status), звук, запуск и закрытие программ, питание (30+ команд)."
    },
    "gmail": {
        "name": "Почта Gmail",
        "email": "",
        "app_password": "",
        "check_interval_min": 5,
        "owner_username": "",
        "owner_chat_id": 0,
        "notify_dialog": True,
        "notify_telegram": True,
        "sound_enabled": True,
        "status": "not_configured",
        "status_label": "Не настроено",
        "enabled": False,
        "last_sync": "",
        "last_checked": "",
        "description": "Периодический мониторинг входящей почты Gmail с отправкой уведомлений в диалог NoiraLimai и в Telegram юзеру-хозяину бота."
    },
    "discord": {
        "name": "Discord-бот (Музыка, Стриминг и Команды)",
        "token_or_webhook": "",
        "channel_id": "",
        "status": "not_configured",
        "status_label": "Не настроено",
        "enabled": False,
        "autostart": False,
        "last_sync": "",
        "description": "Discord-бот NoiraLimai: воспроизведение музыки в голосовых каналах, трансляция экрана хоста, запись клипов и управление ПК."
    },
    "gemini": {
        "name": "Google Gemini API Key",
        "api_key": "",
        "model": "gemini-3.8-flash (рекомендуется)",
        "status": "in_development",
        "status_label": "В разработке",
        "enabled": False,
        "last_sync": "",
        "description": "Персональный API-ключ Gemini для глубокого контекстного диалога, сложного анализа файлов и мультимодального распознавания экрана."
    },
    "gemini_web": {
        "name": "Google AI Pro (Gemini Web)",
        "account_key": "custom",
        "account_email": "",
        "account_label": "",
        "is_pro": False,
        "status": "not_linked",
        "status_label": "Не привязан",
        "enabled": False,
        "headless": True,
        "last_sync": "",
        "description": "Подключение личного аккаунта Google (подписка Google AI Pro) через управляемый браузер для ответов и генерации картинок (Nano Banana)."
    },
    "last_updated": ""
}


class IntegrationsManager:
    """Сервис управления и сохранения параметров интеграций."""

    def __init__(self, config_path: Optional[Path] = None):
        self.config_path = config_path or INTEGRATIONS_CONFIG_PATH
        self._config = self.load()

    def load(self) -> Dict[str, Any]:
        """Загружает файл конфигурации или создает дефолтный."""
        if not self.config_path.exists():
            cfg = DEFAULT_INTEGRATIONS_CONFIG.copy()
            cfg["last_updated"] = datetime.now().isoformat()
            self._save_to_disk(cfg)
            return cfg

        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            # Дополняем недостающие ключи дефолтными
            for k, v in DEFAULT_INTEGRATIONS_CONFIG.items():
                if k not in data:
                    data[k] = v
                elif isinstance(v, dict) and isinstance(data[k], dict):
                    for sub_k, sub_v in v.items():
                        if sub_k not in data[k]:
                            data[k][sub_k] = sub_v
            return data
        except Exception as e:
            logger.error(f"Ошибка загрузки integrations_config.json: {e}")
            return DEFAULT_INTEGRATIONS_CONFIG.copy()

    def _save_to_disk(self, data: Dict[str, Any]) -> bool:
        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            return True
        except Exception as e:
            logger.error(f"Ошибка записи integrations_config.json: {e}")
            return False

    @property
    def config(self) -> Dict[str, Any]:
        return self._config

    def reload(self) -> Dict[str, Any]:
        """Принудительно перезагружает конфигурацию с диска."""
        self._config = self.load()
        return self._config

    def save(self) -> bool:
        self._config["last_updated"] = datetime.now().isoformat()
        return self._save_to_disk(self._config)

    def get_telegram_user(self) -> Dict[str, Any]:
        return self._config.get("telegram_user", DEFAULT_INTEGRATIONS_CONFIG["telegram_user"])

    def update_telegram_user(self, phone: str, default_chat: Optional[str] = None, enabled: bool = True, auto_save: bool = True) -> bool:
        if "telegram_user" not in self._config:
            self._config["telegram_user"] = DEFAULT_INTEGRATIONS_CONFIG["telegram_user"].copy()
        self._config["telegram_user"]["phone"] = phone.strip()
        if default_chat is not None:
            self._config["telegram_user"]["default_chat"] = default_chat.strip()
        else:
            self._config["telegram_user"].pop("default_chat", None)
        self._config["telegram_user"]["enabled"] = enabled
        if auto_save:
            return self.save()
        return True

    def get_telegram_bot(self) -> Dict[str, Any]:
        return self._config.get("telegram_bot", DEFAULT_INTEGRATIONS_CONFIG["telegram_bot"])

    def update_telegram_bot(self, enabled: bool = False, autostart_with_app: bool = True, autostart_windows: bool = False, bot_token: str = "", chat_id: str = "", auto_save: bool = True) -> bool:
        if "telegram_bot" not in self._config:
            self._config["telegram_bot"] = DEFAULT_INTEGRATIONS_CONFIG["telegram_bot"].copy()
        self._config["telegram_bot"]["enabled"] = enabled
        self._config["telegram_bot"]["autostart_with_app"] = autostart_with_app
        self._config["telegram_bot"]["autostart_windows"] = autostart_windows
        if bot_token:
            self._config["telegram_bot"]["bot_token"] = bot_token.strip()
        if chat_id:
            self._config["telegram_bot"]["chat_id"] = chat_id.strip()
        if auto_save:
            return self.save()
        return True

    def get_gmail(self, reload_from_disk: bool = False) -> Dict[str, Any]:
        if reload_from_disk:
            self.reload()
        return self._config.get("gmail", DEFAULT_INTEGRATIONS_CONFIG["gmail"])

    def update_gmail(
        self,
        email: str,
        app_password: str,
        check_interval_min: int = 5,
        enabled: bool = False,
        owner_username: str = "",
        owner_chat_id: Any = None,
        notify_dialog: bool = True,
        notify_telegram: bool = True,
        sound_enabled: bool = True,
        status: str = "",
        status_label: str = "",
        auto_save: bool = True
    ) -> bool:
        if "gmail" not in self._config:
            self._config["gmail"] = DEFAULT_INTEGRATIONS_CONFIG["gmail"].copy()
        self._config["gmail"]["email"] = email.strip()
        self._config["gmail"]["app_password"] = app_password.strip()
        self._config["gmail"]["check_interval_min"] = int(check_interval_min)
        self._config["gmail"]["enabled"] = enabled
        if owner_username:
            self._config["gmail"]["owner_username"] = owner_username.strip()
        if owner_chat_id is not None:
            self._config["gmail"]["owner_chat_id"] = owner_chat_id
        self._config["gmail"]["notify_dialog"] = notify_dialog
        self._config["gmail"]["notify_telegram"] = notify_telegram
        self._config["gmail"]["sound_enabled"] = sound_enabled
        if status:
            self._config["gmail"]["status"] = status
        if status_label:
            self._config["gmail"]["status_label"] = status_label
        if auto_save:
            return self.save()
        return True

    def update_gmail_status(self, status: str, status_label: str, last_checked: str = "", auto_save: bool = True) -> bool:
        if "gmail" not in self._config:
            self._config["gmail"] = DEFAULT_INTEGRATIONS_CONFIG["gmail"].copy()
        self._config["gmail"]["status"] = status
        self._config["gmail"]["status_label"] = status_label
        if last_checked:
            self._config["gmail"]["last_checked"] = last_checked
        if auto_save:
            return self.save()
        return True

    def get_discord(self) -> Dict[str, Any]:
        return self._config.get("discord", DEFAULT_INTEGRATIONS_CONFIG["discord"])

    def update_discord(self, token_or_webhook: str = "", channel_id: str = "", enabled: bool = False, autostart: bool = False, auto_save: bool = True) -> bool:
        if "discord" not in self._config:
            self._config["discord"] = DEFAULT_INTEGRATIONS_CONFIG["discord"].copy()
        self._config["discord"]["token_or_webhook"] = token_or_webhook.strip()
        self._config["discord"]["channel_id"] = channel_id.strip()
        self._config["discord"]["enabled"] = enabled
        self._config["discord"]["autostart"] = autostart
        if token_or_webhook.strip():
            self._config["discord"]["status"] = "connected" if enabled else "configured"
            self._config["discord"]["status_label"] = "ВКЛЮЧЕНО" if enabled else "ГОТОВО К ЗАПУСКУ"
        else:
            self._config["discord"]["status"] = "not_configured"
            self._config["discord"]["status_label"] = "Не настроено"

        # Синхронизируем с discord_config.json без потери дополнительных ключей (authorized_users, stream_port и др.)
        try:
            bot_cfg_path = Path(__file__).resolve().parent.parent / "discordbot" / "discord_config.json"
            bot_cfg_path.parent.mkdir(parents=True, exist_ok=True)
            bot_cfg = {}
            if bot_cfg_path.exists():
                try:
                    loaded_cfg = json.loads(bot_cfg_path.read_text(encoding="utf-8"))
                    if isinstance(loaded_cfg, dict):
                        bot_cfg = loaded_cfg
                except Exception:
                    bot_cfg = {}
            bot_cfg.update({
                "token": token_or_webhook.strip(),
                "prefix": bot_cfg.get("prefix") or "!",
                "allowed_channels": [channel_id.strip()] if channel_id.strip() else [],
                "enabled": enabled,
                "autostart": autostart
            })
            bot_cfg_path.write_text(json.dumps(bot_cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

        if auto_save:
            return self.save()
        return True

    def get_gemini(self) -> Dict[str, Any]:
        return self._config.get("gemini", DEFAULT_INTEGRATIONS_CONFIG["gemini"])

    def update_gemini(self, api_key: str = "", model: str = "gemini-3.8-flash (рекомендуется)", enabled: bool = False, auto_save: bool = True) -> bool:
        if "gemini" not in self._config:
            self._config["gemini"] = DEFAULT_INTEGRATIONS_CONFIG["gemini"].copy()
        self._config["gemini"]["api_key"] = api_key.strip()
        self._config["gemini"]["model"] = model.strip() or "gemini-3.8-flash (рекомендуется)"
        self._config["gemini"]["enabled"] = enabled
        if auto_save:
            return self.save()
        return True

    def get_gemini_web(self) -> Dict[str, Any]:
        return self._config.get("gemini_web", DEFAULT_INTEGRATIONS_CONFIG["gemini_web"])

    def update_gemini_web(
        self,
        *,
        account_key: Optional[str] = None,
        account_email: Optional[str] = None,
        account_label: Optional[str] = None,
        is_pro: Optional[bool] = None,
        status: Optional[str] = None,
        status_label: Optional[str] = None,
        enabled: Optional[bool] = None,
        headless: Optional[bool] = None,
        auto_save: bool = True,
    ) -> bool:
        if "gemini_web" not in self._config:
            self._config["gemini_web"] = DEFAULT_INTEGRATIONS_CONFIG["gemini_web"].copy()
        gw = self._config["gemini_web"]
        if account_key is not None:
            gw["account_key"] = str(account_key)
        if account_email is not None:
            gw["account_email"] = str(account_email).strip()
        if account_label is not None:
            gw["account_label"] = str(account_label).strip()
        if is_pro is not None:
            gw["is_pro"] = bool(is_pro)
        if status is not None:
            gw["status"] = str(status)
        if status_label is not None:
            gw["status_label"] = str(status_label)
        if enabled is not None:
            gw["enabled"] = bool(enabled)
        if headless is not None:
            gw["headless"] = bool(headless)
        gw["last_sync"] = datetime.now().strftime("%d.%m.%Y %H:%M")
        if auto_save:
            return self.save()
        return True


global_integrations_mgr = IntegrationsManager()
