"""
telegram_user_service.py - Служба интеграции с личным Telegram-аккаунтом (Telethon MTProto)
Позволяет NoiraLimai отправлять сообщения контактам и группам от лица пользователя:
- Предварительная авторизация через Telethon (телефон, код, 2FA пароль)
- Проверка статуса авторизации перед любой отправкой
- Быстрый вызов друзей в Discord («Позови в дс 20 мин» -> «го в дс через 20 минут»)
- Отправка сообщений только в разрешенные/указанные чаты (по умолчанию: «Избранное»)
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import sys
import time
from pathlib import Path

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from shared import read_env_var
from shared.system_event_hub import emit_probe
from typing import Optional, Tuple, Dict, Any, List

TelegramClient = None
SessionPasswordNeededError = Exception
PhoneCodeInvalidError = Exception
PhoneCodeExpiredError = Exception
FloodWaitError = Exception
ApiIdInvalidError = Exception
_TELETHON_LOADED = False


def _ensure_telethon() -> None:
    global _TELETHON_LOADED, TelegramClient, SessionPasswordNeededError
    global PhoneCodeInvalidError, PhoneCodeExpiredError, FloodWaitError, ApiIdInvalidError
    if _TELETHON_LOADED:
        return
    from telethon import TelegramClient as _TC
    from telethon.errors import (
        SessionPasswordNeededError as _SPNE,
        PhoneCodeInvalidError as _PCIE,
        PhoneCodeExpiredError as _PCEE,
        FloodWaitError as _FWE,
        ApiIdInvalidError as _AIIE,
    )
    TelegramClient = _TC
    SessionPasswordNeededError = _SPNE
    PhoneCodeInvalidError = _PCIE
    PhoneCodeExpiredError = _PCEE
    FloodWaitError = _FWE
    ApiIdInvalidError = _AIIE
    _TELETHON_LOADED = True

logger = logging.getLogger("TelegramUserService")

_raw_tg_api_id = read_env_var("TELEGRAM_API_ID", "").strip()
TELEGRAM_API_ID = int(_raw_tg_api_id) if _raw_tg_api_id.isdigit() else 0
TELEGRAM_API_HASH = read_env_var("TELEGRAM_API_HASH", "").strip()

def get_best_telegram_proxy():
    """Автоматически определяет доступность локальных прокси-шлюзов на портах 10808 (SOCKS5) или 10809 (HTTP)."""
    import socket
    for port in [10808, 2080, 7890]:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.3)
        try:
            s.connect(("127.0.0.1", port))
            s.close()
            emit_probe("Telegram Proxy SOCKS5", "success", f"Найден локальный шлюз 127.0.0.1:{port}", component="TelegramProxy")
            return ("socks5", "127.0.0.1", port)
        except Exception:
            s.close()
    for port in [10809, 8080]:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.3)
        try:
            s.connect(("127.0.0.1", port))
            s.close()
            emit_probe("Telegram Proxy HTTP", "success", f"Найден локальный шлюз 127.0.0.1:{port}", component="TelegramProxy")
            return ("http", "127.0.0.1", port)
        except Exception:
            s.close()
    return None

SESSION_FILE_PATH = Path(__file__).resolve().parent / "assistant_session.session"

def get_session_file() -> Path:
    return SESSION_FILE_PATH

def get_session_name() -> str:
    return str(SESSION_FILE_PATH.with_suffix(""))


def format_discord_invite(time_text: str) -> str:
    """
    Преобразует строку времени в естественное приглашение:
    '20 мин' -> 'го в дс через 20 минут'
    '5 минут' -> 'го в дс через 5 минут'
    'полчаса' -> 'го в дс через полчаса'
    'сейчас' -> 'го в дс'
    """
    t = (time_text or "").strip().lower()
    if not t or t in ("сейчас", "щас", "прямо сейчас", "фаст", "быстро", "го"):
        return "го в дс"

    if t.startswith("через"):
        return f"го в дс {t}"

    # Парсим число минут
    m = re.search(r"(\d+)\s*(мин|минут[уы]?|м\b)?", t)
    if m:
        num = int(m.group(1))
        if num % 10 == 1 and num % 100 != 11:
            unit = "минуту"
        elif 2 <= num % 10 <= 4 and not (12 <= num % 100 <= 14):
            unit = "минуты"
        else:
            unit = "минут"
        return f"го в дс через {num} {unit}"

    if "полчас" in t:
        return "го в дс через полчаса"
    if "час" in t:
        return "го в дс через 1 час"

    return f"го в дс через {t}"


class TelegramUserService:
    """Сервис взаимодействия с личным Telegram-аккаунтом через Telethon MTProto."""

    def __init__(self):
        self.api_id = TELEGRAM_API_ID
        self.api_hash = TELEGRAM_API_HASH
        self._auth_client: Optional[TelegramClient] = None
        self._pending_phone: Optional[str] = None
        self._pending_phone_code_hash: Optional[str] = None
        self._cached_status: Optional[Dict[str, Any]] = None
        self._last_status_check: float = 0.0

    def is_session_file_present(self) -> bool:
        """Проверяет физическое наличие файла сессии."""
        return get_session_file().exists()

    async def _create_connected_client(self, timeout: float = 3.0) -> TelegramClient:
        _ensure_telethon()
        proxy = get_best_telegram_proxy()
        proxy_desc = f"через {proxy[0]}://127.0.0.1:{proxy[2]}" if proxy else "напрямую (без прокси)"
        emit_probe("Telegram MTProto", "start", f"Подключение {proxy_desc}", component="Telethon")
        client = TelegramClient(
            get_session_name(),
            self.api_id,
            self.api_hash,
            connection_retries=1,
            retry_delay=1,
            timeout=timeout,
            auto_reconnect=False,
            proxy=proxy,
        )
        try:
            await asyncio.wait_for(client.connect(), timeout=timeout)
            emit_probe("Telegram MTProto", "success", f"Соединение установлено {proxy_desc}", component="Telethon")
            return client
        except Exception as exc:
            emit_probe("Telegram MTProto", "error", f"{proxy_desc}: {exc}", component="Telethon")
            raise

    def get_account_status(self, force_refresh: bool = False, timeout: float = 2.0) -> Dict[str, Any]:
        """Возвращает информацию о текущем подключенном аккаунте с кэшированием и защитой от зависания."""
        if not self.is_session_file_present():
            return {"authorized": False, "error": "Файл сессии не найден. Требуется авторизация."}

        now = time.time()
        if not force_refresh and self._cached_status and (now - self._last_status_check < 120):
            return self._cached_status

        fallback_res = {"authorized": True, "name": "Владелец сессии", "phone": "", "cached": True}

        async def _check():
            client = await self._create_connected_client(timeout=timeout)
            try:
                auth = await asyncio.wait_for(client.is_user_authorized(), timeout=timeout)
                if not auth:
                    return {"authorized": False, "error": "Сессия не авторизована. Требуется вход по коду."}
                me = await asyncio.wait_for(client.get_me(), timeout=timeout)
                name_str = f"{me.first_name or ''} {me.last_name or ''}".strip() or "Пользователь"
                return {
                    "authorized": True,
                    "id": me.id,
                    "name": name_str,
                    "first_name": me.first_name or "",
                    "last_name": me.last_name or "",
                    "username": me.username or "",
                    "phone": me.phone or ""
                }
            finally:
                try:
                    await client.disconnect()
                except Exception:
                    pass

        try:
            res = asyncio.run(asyncio.wait_for(_check(), timeout=timeout + 0.5))
            self._cached_status = res
            self._last_status_check = now
            return res
        except Exception as e:
            logger.warning(f"get_account_status check skipped or timed out: {e}")
            if self._cached_status:
                return self._cached_status
            if self.is_session_file_present():
                return fallback_res
            return {"authorized": False, "error": str(e)}

    # ─────────────────────────────────────────────────────────────────────────
    # Шаги авторизации (Запрос кода -> Ввод кода / 2FA пароля)
    # ─────────────────────────────────────────────────────────────────────────

    def request_login_code(self, phone: str) -> Tuple[bool, str, Optional[str]]:
        """
        Шаг 1: Запрашивает код подтверждения Telegram на указанный номер телефона.
        Возвращает (success: bool, status_msg: str, phone_code_hash: Optional[str]).
        """
        clean_phone = re.sub(r"[^\d+]", "", phone.strip())
        if not clean_phone.startswith("+"):
            clean_phone = "+" + clean_phone

        async def _req():
            client = await self._create_connected_client()
            try:
                if await client.is_user_authorized():
                    me = await client.get_me()
                    await client.disconnect()
                    return True, f"Аккаунт уже авторизован как {me.first_name} (+{me.phone})", None

                res = await client.send_code_request(clean_phone)
                self._pending_phone = clean_phone
                self._pending_phone_code_hash = res.phone_code_hash
                return True, f"Код подтверждения отправлен в приложение Telegram для {clean_phone}", res.phone_code_hash
            except FloodWaitError as e:
                return False, f"Слишком много попыток входа. Подождите {e.seconds} секунд.", None
            except Exception as e:
                return False, f"Ошибка запроса кода: {str(e)}", None
            finally:
                await client.disconnect()

        try:
            return asyncio.run(_req())
        except Exception as e:
            return False, f"Ошибка сети при авторизации: {e}", None

    def submit_login_code(self, phone: str, code: str, phone_code_hash: Optional[str] = None, password: Optional[str] = None) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """
        Шаг 2: Ввод полученного кода подтверждения (и пароля 2FA, если включен).
        Возвращает (success: bool, message: str, account_info: Optional[Dict]).
        """
        clean_phone = re.sub(r"[^\d+]", "", phone.strip())
        if not clean_phone.startswith("+"):
            clean_phone = "+" + clean_phone
        clean_code = code.strip().replace(" ", "").replace("-", "")
        code_hash = phone_code_hash or self._pending_phone_code_hash

        async def _sign_in():
            client = await self._create_connected_client()
            try:
                try:
                    await client.sign_in(phone=clean_phone, code=clean_code, phone_code_hash=code_hash)
                except SessionPasswordNeededError:
                    if not password:
                        return False, "REQUIRES_2FA_PASSWORD: На аккаунте включен 2FA пароль. Введите облачный пароль.", None
                    await client.sign_in(password=password.strip())

                me = await client.get_me()
                user_info = {
                    "authorized": True,
                    "id": me.id,
                    "name": f"{me.first_name or ''} {me.last_name or ''}".strip(),
                    "username": me.username or "",
                    "phone": me.phone or clean_phone
                }
                return True, f"Вход успешно выполнен! Авторизован как {user_info['name']} (+{user_info['phone']})", user_info
            except PhoneCodeInvalidError:
                return False, "Неверный код подтверждения. Проверьте код в Telegram.", None
            except PhoneCodeExpiredError:
                return False, "Срок действия кода истек. Запросите новый код.", None
            except Exception as e:
                return False, f"Ошибка авторизации: {str(e)}", None
            finally:
                await client.disconnect()

        try:
            return asyncio.run(_sign_in())
        except Exception as e:
            return False, f"Ошибка при входе: {e}", None

    def logout(self) -> Tuple[bool, str]:
        """Выход из Telegram-сессии и удаление локальных файлов сессии."""
        async def _do_logout():
            client = await self._create_connected_client()
            try:
                if await client.is_user_authorized():
                    await client.log_out()
            except Exception:
                pass
            finally:
                await client.disconnect()

        try:
            asyncio.run(_do_logout())
        except Exception:
            pass

        # Удаляем локальные файлы сессии
        for loc in (get_session_file(),):
            try:
                if loc.exists():
                    os.remove(loc)
                journal = loc.with_suffix(".session-journal")
                if journal.exists():
                    os.remove(journal)
            except Exception:
                pass

        return True, "Сессия Telegram успешно завершена. Вы вышли из аккаунта."

    # ─────────────────────────────────────────────────────────────────────────
    # Загрузка диалогов и поиск сущностей
    # ─────────────────────────────────────────────────────────────────────────

    def get_known_dialog_names(self, force_refresh: bool = False) -> List[str]:
        """Возвращает список известных имен чатов, групп и контактов пользователя (кэшируется на 60 сек)."""
        now = time.time()
        if not force_refresh and hasattr(self, "_cached_dialog_names") and self._cached_dialog_names:
            if now - getattr(self, "_cached_dialogs_ts", 0) < 60:
                return self._cached_dialog_names

        async def _fetch():
            client = await self._create_connected_client()
            try:
                if not await client.is_user_authorized():
                    return ["Избранное (Saved Messages)"]
                dialogs = await client.get_dialogs(limit=50)
                names = ["Избранное (Saved Messages)"]
                for d in dialogs:
                    if d.name and d.name.strip():
                        n = d.name.strip()
                        if n not in names:
                            names.append(n)
                return names
            except Exception as e:
                logger.error(f"get_known_dialog_names error: {e}")
                return ["Избранное (Saved Messages)"]
            finally:
                await client.disconnect()

        try:
            res = asyncio.run(_fetch())
            if res:
                self._cached_dialog_names = res
                self._cached_dialogs_ts = now
            return res or ["Избранное (Saved Messages)"]
        except Exception:
            return getattr(self, "_cached_dialog_names", ["Избранное (Saved Messages)"])

    def get_dialog_aliases(self) -> Dict[str, str]:
        """Возвращает словарь синонимов и форм имен для быстрого распознавания получателей."""
        base_aliases: Dict[str, str] = {
            "паша": "Паша", "паше": "Паша", "пашу": "Паша", "павел": "Паша", "павлу": "Паша",
            "саша": "Саша", "саше": "Саша", "сашу": "Саша", "александр": "Саша", "александру": "Саша",
            "дима": "Дима", "диме": "Дима", "диму": "Дима", "дмитрий": "Дима", "дмитрию": "Дима",
            "артем": "Артем", "артему": "Артем", "артём": "Артем", "артёму": "Артем",
            "дискород": "Дискород", "дискороду": "Дискород", "дискороде": "Дискород",
            "избранное": "Избранное (Saved Messages)", "избранном": "Избранное (Saved Messages)",
            "себе": "Избранное (Saved Messages)", "заметки": "Избранное (Saved Messages)",
            "saved": "Избранное (Saved Messages)", "saved messages": "Избранное (Saved Messages)",
            "new rc": "New RC", "нью рс": "New RC", "ньюрк": "New RC", "newrc": "New RC"
        }
        try:
            known = self.get_known_dialog_names()
            for k in known:
                kl = k.lower().strip()
                base_aliases[kl] = k
                words = kl.split()
                if len(words) > 1 and len(words[0]) >= 3:
                    base_aliases[words[0]] = k
        except Exception:
            pass
        return base_aliases

    def get_recent_dialogs(self, limit: int = 25) -> List[Dict[str, Any]]:
        """Возвращает список недавних диалогов для выбора в интерфейсе."""
        async def _fetch():
            client = await self._create_connected_client()
            try:
                if not await client.is_user_authorized():
                    return []
                dialogs = await client.get_dialogs(limit=limit)
                result = []
                for d in dialogs:
                    dtype = "user" if d.is_user else ("group" if d.is_group else "channel")
                    result.append({
                        "id": d.id,
                        "name": d.name or "(Без имени)",
                        "type": dtype,
                        "is_group": d.is_group,
                        "is_user": d.is_user
                    })
                return result
            finally:
                await client.disconnect()

        try:
            return asyncio.run(_fetch())
        except Exception as e:
            logger.error(f"get_recent_dialogs error: {e}")
            return []

    async def _resolve_entity(self, client: TelegramClient, target: str) -> Tuple[Optional[Any], str]:
        """Находит сущность получателя (чат, группу, пользователя, избранное)."""
        target = target.strip()
        if not target:
            return None, "Не указан получатель"

        # Очистка префиксов вида «в чат », «чат », «в диалог », «диалог », «в »
        clean_target = re.sub(r'^(?:в\s+)?(?:чат\s+|беседу\s+|диалог\s+|группу\s+|канал\s+)?', '', target, flags=re.IGNORECASE).strip()
        if not clean_target:
            clean_target = target

        # 0. Избранное / Saved Messages / Me (ПРИОРИТЕТ ДЛЯ ТЕСТОВ)
        if clean_target.lower() in ("me", "избранное", "saved", "saved messages", "себе", "заметки", "избранные", "saved_messages", "избранном"):
            return "me", "Избранное (Saved Messages)"

        # 1. Если явный username, телефон или числовой ID
        if clean_target.startswith("@") or clean_target.startswith("+") or clean_target.isdigit() or clean_target.startswith("-100"):
            try:
                entity = await client.get_entity(clean_target)
                name = getattr(entity, 'title', None) or getattr(entity, 'first_name', clean_target)
                return entity, name
            except Exception:
                pass

        # 2. Поиск по диалогам (точное совпадение и по подстроке)
        dialogs = await client.get_dialogs(limit=100)
        target_lower = clean_target.lower()

        # Точное совпадение имени чата
        for d in dialogs:
            if d.name and d.name.lower() == target_lower:
                return d.entity, d.name

        # Подстрока в имени чата
        for d in dialogs:
            if d.name and target_lower in d.name.lower():
                return d.entity, d.name

        # Если запрошено в группу/беседу
        if target_lower in ("группа", "в группу", "группу", "беседа", "беседу", "чат"):
            for d in dialogs:
                if d.is_group:
                    return d.entity, d.name

        # 3. Алиасы имен
        aliases = {
            "паша": ["павел", "паша", "pasha", "pavel"],
            "пашу": ["павел", "паша", "pasha", "pavel"],
            "паше": ["павел", "паша", "pasha", "pavel"],
            "саша": ["александр", "саша", "alex", "alexander"],
            "сашу": ["александр", "саша", "alex", "alexander"],
            "саше": ["александр", "саша", "alex", "alexander"],
            "дима": ["дмитрий", "дима", "dima"],
            "диму": ["дмитрий", "дима", "dima"],
            "диме": ["дмитрий", "дима", "dima"],
            "артем": ["артём", "артем", "artem"],
            "артема": ["артём", "артем", "artem"],
            "артему": ["артём", "артем", "artem"],
        }
        synonyms = aliases.get(target_lower, [])
        for syn in synonyms:
            for d in dialogs:
                if d.name and syn in d.name.lower():
                    return d.entity, d.name

        # 4. Поиск по списку контактов
        try:
            from telethon.tl.functions.contacts import GetContactsRequest
            contacts = await client(GetContactsRequest(hash=0))
            for u in contacts.users:
                full_name = f"{u.first_name or ''} {u.last_name or ''}".strip().lower()
                u_name = (u.username or "").lower()
                if target_lower in full_name or target_lower == u_name or any(s in full_name for s in synonyms):
                    display = f"{u.first_name or ''} {u.last_name or ''}".strip()
                    return u, display
        except Exception:
            pass

        # 5. Fallback попытка через get_entity
        try:
            entity = await client.get_entity(target)
            name = getattr(entity, 'title', None) or getattr(entity, 'first_name', target)
            return entity, name
        except Exception:
            pass

        return None, f"Чат или контакт «{target}» не найден"

    # ─────────────────────────────────────────────────────────────────────────
    # Отправка сообщений
    # ─────────────────────────────────────────────────────────────────────────

    def send_message(self, target: str, message: str) -> Tuple[bool, str, str]:
        """
        Синхронная отправка сообщения в указанный чат.
        ПРОВЕРЯЕТ АВТОРИЗАЦИЮ ПЕРЕД ОТПРАВКОЙ!
        Возвращает (success: bool, resolved_target_name: str, message_or_error: str).
        """
        async def _send():
            client = await self._create_connected_client()
            try:
                # ОБЯЗАТЕЛЬНАЯ ПРОВЕРКА АВТОРИЗАЦИИ
                auth = await client.is_user_authorized()
                if not auth:
                    return False, target, "NOT_AUTHORIZED: Личный Telegram-аккаунт не авторизован. Сначала выполните вход по номеру телефона в меню «Интеграции»."

                entity, resolved_name = await self._resolve_entity(client, target)
                if not entity:
                    return False, target, resolved_name

                await client.send_message(entity, message)
                return True, resolved_name, message
            except Exception as e:
                logger.error(f"send_message error: {e}")
                return False, target, str(e)
            finally:
                await client.disconnect()

        try:
            return asyncio.run(_send())
        except Exception as e:
            return False, target, str(e)

    def send_messages(self, targets: List[str], message: str) -> List[Tuple[bool, str, str, str]]:
        """
        Синхронная отправка сообщения списку получателей (в рамках единого подключения к Telegram).
        Возвращает список кортежей: (success: bool, target_input: str, resolved_name: str, message_or_error: str).
        """
        async def _send_all():
            client = await self._create_connected_client()
            try:
                auth = await client.is_user_authorized()
                if not auth:
                    return [(False, t, t, "NOT_AUTHORIZED: Личный Telegram-аккаунт не авторизован") for t in targets]

                results = []
                for t in targets:
                    try:
                        entity, resolved_name = await self._resolve_entity(client, t)
                        if not entity:
                            results.append((False, t, resolved_name, resolved_name))
                            continue
                        await client.send_message(entity, message)
                        results.append((True, t, resolved_name, message))
                    except Exception as e:
                        logger.error(f"Error sending message to {t}: {e}")
                        results.append((False, t, t, str(e)))
                return results
            finally:
                await client.disconnect()

        try:
            return asyncio.run(_send_all())
        except Exception as e:
            return [(False, t, t, str(e)) for t in targets]

    def send_discord_call(self, target: Optional[str], time_query: str, default_chat: str = "") -> Tuple[bool, str, str, str]:
        """
        Специализированная функция вызова в Discord.
        Отправляет в указанный чат (или чат по умолчанию).
        Генерирует естественный текст (например, 'го в дс через 20 минут').
        Возвращает (success: bool, target_name: str, message_sent: str, details: str).
        """
        target_to_use = (target or "").strip()
        if not target_to_use:
            target_to_use = (default_chat or "").strip() or "Избранное (Saved Messages)"

        message_to_send = format_discord_invite(time_query)
        ok, resolved_name, details = self.send_message(target_to_use, message_to_send)
        return ok, resolved_name, message_to_send, details

    def get_unread_summary(self, limit: int = 8) -> Tuple[bool, List[Dict[str, Any]], str]:
        """Возвращает сводку по непрочитанным диалогам личного аккаунта Telegram."""
        if not self.is_session_file_present():
            return False, [], "NOT_AUTHORIZED: Личный Telegram-аккаунт не авторизован"

        async def _fetch():
            client = await self._create_connected_client()
            try:
                if not await client.is_user_authorized():
                    return False, [], "NOT_AUTHORIZED: Личный Telegram-аккаунт не авторизован"
                dialogs = await client.get_dialogs(limit=40)
                unread: List[Dict[str, Any]] = []
                for d in dialogs:
                    cnt = int(getattr(d, "unread_count", 0) or 0)
                    if cnt <= 0:
                        continue
                    last_msg = getattr(d, "message", None)
                    snippet = str(getattr(last_msg, "message", "") or "").strip()
                    if not snippet and last_msg is not None:
                        snippet = "[медиа/вложение]"
                    unread.append(
                        {
                            "id": d.id,
                            "name": d.name or "(Без имени)",
                            "unread_count": cnt,
                            "snippet": snippet[:120],
                        }
                    )
                    if len(unread) >= limit:
                        break
                return True, unread, ""
            finally:
                await client.disconnect()

        try:
            return asyncio.run(_fetch())
        except Exception as e:
            logger.error(f"get_unread_summary error: {e}")
            return False, [], str(e)

    def read_chat_messages(self, target: str, limit: int = 5) -> Tuple[bool, str, List[Dict[str, Any]], str]:
        """Читает последние `limit` сообщений из указанного чата/контакта Telegram."""
        if not self.is_session_file_present():
            return False, target, [], "NOT_AUTHORIZED: Личный Telegram-аккаунт не авторизован"

        async def _fetch():
            client = await self._create_connected_client()
            try:
                if not await client.is_user_authorized():
                    return False, target, [], "NOT_AUTHORIZED: Личный Telegram-аккаунт не авторизован"
                entity, resolved_name = await self._resolve_entity(client, target)
                if not entity:
                    return False, resolved_name, [], resolved_name
                msgs = await client.get_messages(entity, limit=limit)
                items: List[Dict[str, Any]] = []
                for m in reversed(list(msgs)):
                    txt = str(getattr(m, "message", "") or "").strip() or "[медиа/вложение]"
                    sender = await m.get_sender() if hasattr(m, "get_sender") else None
                    sender_name = (
                        getattr(sender, "first_name", None)
                        or getattr(sender, "title", None)
                        or getattr(sender, "username", None)
                        or "Собеседник"
                    )
                    if getattr(m, "out", False):
                        sender_name = "Вы"
                    dt = getattr(m, "date", None)
                    time_str = dt.strftime("%H:%M") if dt else ""
                    items.append({"sender": sender_name, "text": txt[:200], "time": time_str})
                return True, resolved_name, items, ""
            finally:
                await client.disconnect()

        try:
            return asyncio.run(_fetch())
        except Exception as e:
            logger.error(f"read_chat_messages error: {e}")
            return False, target, [], str(e)


global_tg_service = TelegramUserService()
