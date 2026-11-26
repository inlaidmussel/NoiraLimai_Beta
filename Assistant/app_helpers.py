"""
app_helpers.py - Вспомогательные функции конфигурации и окружения для Assistant.
"""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path
from typing import Any, Dict, Tuple

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"
ROOT_ENV_PATH = BASE_DIR.parent / ".env"
SETTINGS_PATH = BASE_DIR / "assistant_settings.json"

DEFAULT_SETTINGS: Dict[str, Any] = {
    "computer_name": socket.gethostname().upper() if socket.gethostname() else "PC-ASSISTANT",
    "user_name": os.getenv("USERNAME", "Пользователь") or "Пользователь",
    "theme": "dark_modern",
}


def _is_placeholder_key(val: str) -> bool:
    low = (val or "").strip().lower()
    return not low or "your_gemini" in low or low in ("none", "null", "empty")


def load_env_gemini_key(reload_from_disk: bool = True) -> str:
    """Reads GEMINI_API_KEY from integrations_config.json or .env files."""
    try:
        from integrations_manager import global_integrations_mgr

        if reload_from_disk and hasattr(global_integrations_mgr, "reload"):
            global_integrations_mgr.reload()
        g_cfg = global_integrations_mgr.get_gemini()
        cfg_key = str(g_cfg.get("api_key", "") or "").strip()
        cfg_enabled = bool(g_cfg.get("enabled", False))
        if cfg_enabled and not _is_placeholder_key(cfg_key):
            return cfg_key
        # Если пользователь явно выключил Gemini при сохранённом ключе — не подставляем ключ из .env
        if cfg_key and not cfg_enabled:
            return ""
    except Exception:
        pass

    for env_candidate in (ENV_PATH, ROOT_ENV_PATH):
        if env_candidate.exists():
            try:
                with open(env_candidate, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith("GEMINI_API_KEY="):
                            raw = line.split("=", 1)[1].strip().strip('"').strip("'")
                            if not _is_placeholder_key(raw):
                                return raw
            except Exception:
                pass

    env_val = os.environ.get("GEMINI_API_KEY", "").strip()
    return "" if _is_placeholder_key(env_val) else env_val


def classify_gemini_error(err_str: str) -> Tuple[str, str]:
    """Classifies Gemini API exception string into (state, message)."""
    err = str(err_str or "").strip()
    low = err.lower()
    if "api key not valid" in low or "api_key_invalid" in low or "invalid_argument" in low:
        return "invalid_key", "Недействительный API-ключ Gemini. Проверьте ключ в Google AI Studio."
    if "permission_denied" in low or "403" in low:
        return "invalid_key", "Ошибка доступа (403): проверьте разрешения ключа или регион."
    if "quota_exceeded" in low or "resource_exhausted" in low or "429" in low:
        return "quota", "Превышена квота запросов (429) для Gemini API-ключа."
    if any(tok in low for tok in ("timeout", "timed out", "connection", "network", "ssl", "eof", "name resolution", "getaddrinfo")):
        return "error", f"Ошибка сети при обращении к Google AI: {err[:120]}"
    return "error", f"Ошибка проверки API-ключа: {err[:120]}"


def probe_gemini_api_key(api_key: str) -> Tuple[str, str]:
    """
    Выполняет лёгкую проверку работоспособности Gemini API Key.
    Возвращает (state, message), где state ∈ {'no_key', 'ready', 'invalid_key', 'quota', 'error'}.
    """
    key = (api_key or "").strip()
    if _is_placeholder_key(key):
        return "no_key", "API-ключ Gemini не задан или отключён в меню «Интеграции»."
    if len(key) < 20:
        return "invalid_key", "Неверный формат: длина ключа должна быть не менее 20 символов."

    try:
        from google import genai

        client = genai.Client(api_key=key)
        pager = client.models.list(config={"page_size": 1})
        for _ in pager:
            break
        return "ready", "API-ключ успешно проверен! Подключение к Google Gemini API работает стабильно."
    except Exception as exc:
        return classify_gemini_error(str(exc))


def load_settings() -> Dict[str, Any]:
    if SETTINGS_PATH.exists():
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                return {**DEFAULT_SETTINGS, **data}
        except Exception:
            pass
    return DEFAULT_SETTINGS.copy()


def save_settings(settings: Dict[str, Any]) -> None:
    try:
        with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
