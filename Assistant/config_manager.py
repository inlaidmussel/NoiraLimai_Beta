"""
config_manager.py - Менеджер глобальной конфигурации приложения (config.json).
Обеспечивает сохранение и загрузку 4 ключевых параметров:
1. Язык (language: ru, en, de, es)
2. Местоположение (location: city, region, country, auto_detected)
3. Тема (theme: dark, light, system)
4. Лимит оперативной памяти (ram_limit_mb: 512..8192)
А также синхронизирует имя ПК и пользователя с assistant_settings.json.
"""

import copy
import json
import logging
import os
import socket
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, Optional

logger = logging.getLogger("ConfigManager")

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
LEGACY_SETTINGS_PATH = BASE_DIR / "assistant_settings.json"

DEFAULT_CONFIG: Dict[str, Any] = {
    "language": "ru",
    "location": {
        "city": "Москва",
        "region": "Москва",
        "country": "Россия",
        "auto_detected": False
    },
    "theme": "dark",
    "ram_limit_mb": 2048,
    "computer_name": socket.gethostname().upper() if socket.gethostname() else "PC-ASSISTANT",
    "user_name": os.getenv("USERNAME", "Пользователь") or "Пользователь",
    "last_updated": ""
}


class ConfigManager:
    """Синглтон/сервис управления файлом config.json."""

    def __init__(self, config_path: Optional[Path] = None):
        self.config_path = config_path or CONFIG_PATH
        self._config = self.load()

    def load(self) -> Dict[str, Any]:
        """Загружает config.json или создает его со значениями по умолчанию."""
        cfg = copy.deepcopy(DEFAULT_CONFIG)

        # Попытка подгрузить имя ПК и пользователя из assistant_settings.json если есть
        if LEGACY_SETTINGS_PATH.exists():
            try:
                with open(LEGACY_SETTINGS_PATH, "r", encoding="utf-8") as f:
                    legacy_data = json.load(f)
                    if "computer_name" in legacy_data:
                        cfg["computer_name"] = legacy_data["computer_name"]
                    if "user_profile" in legacy_data and isinstance(legacy_data["user_profile"], dict):
                        cfg["user_name"] = legacy_data["user_profile"].get("user_name", cfg["user_name"])
            except Exception as e:
                logger.warning(f"Ошибка чтения legacy settings: {e}")

        # Если config.json существует, читаем и объединяем с дефолтами
        if self.config_path.exists():
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    if isinstance(loaded, dict):
                        # Рекурсивное или аккуратное слияние
                        for k, v in loaded.items():
                            if k == "location" and isinstance(v, dict):
                                cfg["location"].update(v)
                            else:
                                cfg[k] = v
                        return cfg
            except Exception as e:
                logger.error(f"Ошибка чтения {self.config_path}: {e}")

        # Если файла нет — сохраняем дефолтный config.json
        self.save(cfg)
        return cfg

    def save(self, config_data: Optional[Dict[str, Any]] = None) -> bool:
        """Сохраняет конфигурацию в config.json и синхронизирует assistant_settings.json."""
        if config_data is not None:
            self._config = config_data

        self._config["last_updated"] = datetime.now().isoformat()

        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(self._config, f, ensure_ascii=False, indent=2)

            # Синхронизация с assistant_settings.json
            self._sync_legacy_settings()
            return True
        except Exception as e:
            logger.error(f"Не удалось сохранить {self.config_path}: {e}")
            return False

    def _sync_legacy_settings(self):
        """Синхронизирует компьютерное имя, пользователя и тему с assistant_settings.json."""
        try:
            legacy_data = {}
            if LEGACY_SETTINGS_PATH.exists():
                try:
                    with open(LEGACY_SETTINGS_PATH, "r", encoding="utf-8") as f:
                        legacy_data = json.load(f)
                except Exception:
                    pass

            default_pc = socket.gethostname().upper() if socket.gethostname() else "PC-ASSISTANT"
            default_user = os.getenv("USERNAME", "Пользователь") or "Пользователь"
            legacy_data["computer_name"] = self._config.get("computer_name", default_pc)
            legacy_data.setdefault("user_profile", {})
            if isinstance(legacy_data["user_profile"], dict):
                legacy_data["user_profile"]["user_name"] = self._config.get("user_name", default_user)
            legacy_data["theme"] = "dark_modern" if self._config.get("theme") == "dark" else self._config.get("theme", "dark_modern")
            legacy_data["last_modified"] = datetime.now().isoformat()

            with open(LEGACY_SETTINGS_PATH, "w", encoding="utf-8") as f:
                json.dump(legacy_data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning(f"Ошибка синхронизации legacy settings: {e}")

    @property
    def config(self) -> Dict[str, Any]:
        return self._config

    def get(self, key: str, default: Any = None) -> Any:
        return self._config.get(key, default)

    def set(self, key: str, value: Any, auto_save: bool = True) -> bool:
        self._config[key] = value
        if auto_save:
            return self.save()
        return True

    def get_language(self) -> str:
        return self._config.get("language", "ru")

    def set_language(self, lang: str, auto_save: bool = True) -> bool:
        return self.set("language", lang, auto_save)

    def get_city(self) -> str:
        loc = self._config.get("location", {})
        if isinstance(loc, dict):
            return loc.get("city", "Москва")
        return "Москва"

    def set_location(self, city: str, region: str = "", country: str = "", auto_detected: bool = False, auto_save: bool = True) -> bool:
        self._config["location"] = {
            "city": city.strip() or "Москва",
            "region": region.strip(),
            "country": country.strip(),
            "auto_detected": auto_detected
        }
        if auto_save:
            return self.save()
        return True

    def get_theme(self) -> str:
        return self._config.get("theme", "dark")

    def set_theme(self, theme: str, auto_save: bool = True) -> bool:
        return self.set("theme", theme, auto_save)

    def get_ram_limit_mb(self) -> int:
        try:
            return int(self._config.get("ram_limit_mb", 2048))
        except (ValueError, TypeError):
            return 2048

    def set_ram_limit_mb(self, ram_mb: int, auto_save: bool = True) -> bool:
        return self.set("ram_limit_mb", max(512, min(8192, int(ram_mb))), auto_save)


# Глобальный инстанс по умолчанию
global_config_mgr = ConfigManager()
