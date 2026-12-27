"""
gmail_service.py - Модуль интеграции и фонового мониторинга почты Gmail.
Поддерживает проверку подключения через IMAP SSL, безопасный разбор заголовков MIME,
парсинг сниппетов писем без изменения статуса прочтения (RFC822.PEEK),
и отправку уведомлений в диалог NoiraLimai и в Telegram юзеру-хозяину бота.
"""

from __future__ import annotations

import email
import email.header
import html
import imaplib
import json
import logging
import re
import ssl
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from PySide6.QtCore import QObject, QThread, Signal

from shared.system_event_hub import emit_probe

# Настройка логирования
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("GmailService")

BASE_DIR = Path(__file__).resolve().parent
SEEN_IDS_FILE = BASE_DIR / "gmail_seen_ids.json"
TGBOT_DIR = BASE_DIR.parent / "tgbotforpc"
CONTROL_BRIDGE_FILE = TGBOT_DIR / "control_bridge.json"
SOUND_FILE = BASE_DIR / "sounds" / "over_the_horizon.wav"


def play_gmail_notification_sound():
    """Воспроизводит фирменное звуковое оповещение о новом письме (over_the_horizon.wav)."""
    try:
        import winsound
        if SOUND_FILE.exists():
            winsound.PlaySound(str(SOUND_FILE), winsound.SND_FILENAME | winsound.SND_ASYNC)
        else:
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
    except Exception as e:
        log.warning(f"Ошибка воспроизведения звука Gmail: {e}")


@dataclass
class EmailMessage:
    uid: str
    message_id: str
    sender: str
    sender_name: str
    sender_email: str
    subject: str
    date_str: str
    snippet: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def clean_app_password(pw: str) -> str:
    """Удаляет пробелы и табуляции из 16-значного пароля приложения Google."""
    if not pw:
        return ""
    return re.sub(r"\s+", "", pw.strip())


def decode_mime_header(header_value: Optional[str]) -> str:
    """Декодирует заголовки почты с поддержкой любых кодировок (RFC 2047)."""
    if not header_value:
        return ""
    try:
        parts = email.header.decode_header(header_value)
        decoded = []
        for content, enc in parts:
            if isinstance(content, bytes):
                enc_clean = (enc or "utf-8").lower()
                try:
                    decoded.append(content.decode(enc_clean, errors="replace"))
                except Exception:
                    decoded.append(content.decode("utf-8", errors="replace"))
            else:
                decoded.append(str(content))
        return "".join(decoded).strip()
    except Exception as e:
        log.warning(f"Ошибка декодирования MIME заголовка: {e}")
        return str(header_value)


def extract_clean_snippet(msg: email.message.Message, max_len: int = 250) -> str:
    """Извлекает читаемый текстовый фрагмент (сниппет) из письма."""
    text_parts: List[str] = []

    try:
        if msg.is_multipart():
            for part in msg.walk():
                ctype = part.get_content_type()
                cdisp = str(part.get("Content-Disposition", ""))
                if "attachment" in cdisp.lower():
                    continue

                if ctype == "text/plain":
                    payload = part.get_payload(decode=True)
                    if payload:
                        charset = part.get_content_charset() or "utf-8"
                        text_parts.append(payload.decode(charset, errors="replace"))
                        break
                elif ctype == "text/html" and not text_parts:
                    payload = part.get_payload(decode=True)
                    if payload:
                        charset = part.get_content_charset() or "utf-8"
                        text_parts.append(payload.decode(charset, errors="replace"))
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                charset = msg.get_content_charset() or "utf-8"
                text_parts.append(payload.decode(charset, errors="replace"))
    except Exception as e:
        log.warning(f"Ошибка извлечения тела письма: {e}")

    raw_text = " ".join(text_parts) if text_parts else ""

    # Удаляем HTML теги и стили
    clean = re.sub(r"<style[\s\S]*?</style>", "", raw_text, flags=re.IGNORECASE)
    clean = re.sub(r"<script[\s\S]*?</script>", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"<[^>]+>", " ", clean)
    clean = html.unescape(clean)
    clean = " ".join(clean.split())

    if len(clean) > max_len:
        clean = clean[:max_len] + "..."
    return clean or "(текст письма отсутствует или является медиа-файлом)"


def parse_sender_info(sender_header: str) -> Tuple[str, str, str]:
    """Разбирает заголовок From на полное отображение, имя и чистый email."""
    decoded = decode_mime_header(sender_header)
    match = re.search(r"<([^>]+)>", decoded)
    if match:
        email_addr = match.group(1).strip()
        name = decoded.replace(f"<{email_addr}>", "").strip(' "\'')
        return decoded, (name or email_addr), email_addr
    return decoded, decoded, decoded


def load_seen_message_ids() -> Set[str]:
    """Загружает список уже обработанных Message-ID писем."""
    if not SEEN_IDS_FILE.exists():
        return set()
    try:
        data = json.loads(SEEN_IDS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return set(data)
        if isinstance(data, dict):
            return set(data.get("seen_ids", []))
    except Exception as e:
        log.warning(f"Ошибка чтения {SEEN_IDS_FILE}: {e}")
    return set()


def save_seen_message_ids(seen_ids: Set[str]):
    """Сохраняет актуальный список Message-ID (ограничение до последних 2000)."""
    try:
        trimmed = list(seen_ids)[-2000:]
        SEEN_IDS_FILE.write_text(
            json.dumps({"seen_ids": trimmed, "updated_at": datetime.now().isoformat()}, ensure_ascii=False, indent=2),
            encoding="utf-8"
        )
    except Exception as e:
        log.warning(f"Ошибка сохранения seen_ids: {e}")


def _create_imap_ssl_context() -> ssl.SSLContext:
    """Создает SSL-контекст для IMAP с терпимостью к обрывам close_notify в OpenSSL 3.x."""
    ctx = ssl.create_default_context()
    if hasattr(ssl, "OP_IGNORE_UNEXPECTED_EOF"):
        ctx.options |= ssl.OP_IGNORE_UNEXPECTED_EOF
    return ctx


def _is_transient_imap_error(exc: Exception) -> bool:
    """Определяет транзиентные сетевые/TLS ошибки, при которых стоит повторить запрос."""
    if isinstance(exc, (ssl.SSLEOFError, TimeoutError, ConnectionResetError, BrokenPipeError)):
        return True
    low = str(exc or "").lower()
    return any(
        tok in low
        for tok in (
            "unexpected_eof_while_reading",
            "eof occurred in violation of protocol",
            "timed out",
            "connection reset",
            "broken pipe",
            "socket error",
        )
    )


def verify_gmail_credentials(email_addr: str, app_pass: str, timeout: int = 18) -> Tuple[bool, str, int]:
    """
    Проверяет валидность учетных данных Gmail через IMAP SSL.
    Возвращает (success, message, unread_count).
    """
    email_clean = email_addr.strip().lower()
    pass_clean = clean_app_password(app_pass)

    if not email_clean:
        return False, "Укажите адрес электронной почты @gmail.com", 0
    if not pass_clean:
        return False, "Укажите пароль приложения (App Password)", 0
    if "@" not in email_clean:
        return False, "Неверный формат адреса электронной почты", 0

    ctx = _create_imap_ssl_context()
    last_exc: Optional[Exception] = None

    for attempt in range(2):
        mail = None
        selected = False
        try:
            if attempt == 0:
                emit_probe("Gmail IMAP SSL (imap.gmail.com:993)", "start", f"Аккаунт: {email_clean}", component="GmailIMAP")
            mail = imaplib.IMAP4_SSL("imap.gmail.com", 993, ssl_context=ctx, timeout=timeout)
            mail.login(email_clean, pass_clean)

            unread_count = 0
            counted = False
            try:
                st_code, st_data = mail.status("INBOX", "(UNSEEN)")
                if st_code == "OK" and st_data:
                    raw_status = b" ".join(x for x in st_data if isinstance(x, (bytes, bytearray))).decode("ascii", errors="ignore")
                    m_unseen = re.search(r"UNSEEN\s+(\d+)", raw_status, flags=re.IGNORECASE)
                    if m_unseen:
                        unread_count = int(m_unseen.group(1))
                        counted = True
            except Exception:
                counted = False

            if not counted:
                status, _ = mail.select("INBOX", readonly=True)
                if status != "OK":
                    emit_probe("Gmail IMAP SSL (imap.gmail.com:993)", "error", "Не удалось открыть INBOX", component="GmailIMAP")
                    return False, "Не удалось открыть папку «Входящие» (INBOX)", 0
                selected = True
                _, search_res = mail.search(None, "UNSEEN")
                unread_ids = search_res[0].split() if search_res and search_res[0] else []
                unread_count = len(unread_ids)

            emit_probe("Gmail IMAP SSL (imap.gmail.com:993)", "success", f"Непрочитанных писем: {unread_count}", component="GmailIMAP")
            return True, f"Подключение успешно! Непрочитанных писем в папке «Входящие»: {unread_count}", unread_count

        except imaplib.IMAP4.error as e:
            err_str = str(e)
            if "AUTHENTICATIONFAILED" in err_str:
                emit_probe("Gmail IMAP SSL (imap.gmail.com:993)", "error", err_str[:180], component="GmailIMAP")
                return (
                    False,
                    "Ошибка авторизации: неверный логин или пароль приложения (App Password).\n"
                    "Создайте 16-значный пароль приложения в: myaccount.google.com -> Безопасность -> Пароли приложений.",
                    0
                )
            last_exc = e
            if attempt == 0 and _is_transient_imap_error(e):
                time.sleep(0.5)
                continue
            emit_probe("Gmail IMAP SSL (imap.gmail.com:993)", "error", err_str[:180], component="GmailIMAP")
            return False, f"Ошибка IMAP: {err_str}", 0
        except Exception as e:
            last_exc = e
            if attempt == 0 and _is_transient_imap_error(e):
                time.sleep(0.5)
                continue
            break
        finally:
            if mail:
                if selected:
                    try:
                        mail.close()
                    except Exception:
                        pass
                try:
                    mail.logout()
                except Exception:
                    pass

    if isinstance(last_exc, TimeoutError):
        emit_probe("Gmail IMAP SSL (imap.gmail.com:993)", "error", "Таймаут соединения", component="GmailIMAP")
        return False, "Превышено время ожидания сервера imap.gmail.com. Проверьте интернет или прокси.", 0
    err_msg = str(last_exc or "Неизвестная ошибка")
    emit_probe("Gmail IMAP SSL (imap.gmail.com:993)", "error", err_msg, component="GmailIMAP")
    return False, f"Не удалось подключиться к Gmail (сеть/TLS): {err_msg}", 0


def fetch_new_unread_emails(
    email_addr: str,
    app_pass: str,
    seen_ids: Set[str],
    max_fetch: int = 10,
    timeout: int = 18
) -> Tuple[List[EmailMessage], int, Optional[str]]:
    """
    Получает новые непрочитанные письма из Gmail без изменения их статуса на сервере (PEEK).
    Использует двухэтапную быструю загрузку (сначала пакетные заголовки 0.2с, затем сниппеты
    только для новых писем) и повтор при кратковременном обрыве TLS/таймауте.
    Возвращает (список новых писем, общее количество непрочитанных, ошибка или None).
    """
    email_clean = email_addr.strip().lower()
    pass_clean = clean_app_password(app_pass)

    if not email_clean or not pass_clean:
        return [], 0, "Учетные данные не заданы"

    ctx = _create_imap_ssl_context()
    new_messages: List[EmailMessage] = []
    total_unseen = 0
    is_first_sync = len(seen_ids) == 0
    last_err: Optional[Exception] = None

    for attempt in range(2):
        mail = None
        selected = False
        new_messages = []
        try:
            mail = imaplib.IMAP4_SSL("imap.gmail.com", 993, ssl_context=ctx, timeout=timeout)
            mail.login(email_clean, pass_clean)
            status, _ = mail.select("INBOX", readonly=True)
            if status != "OK":
                return [], 0, "Не удалось открыть INBOX"
            selected = True

            _, search_res = mail.search(None, "UNSEEN")
            if not search_res or not search_res[0]:
                return [], 0, None

            msg_ids = search_res[0].split()
            total_unseen = len(msg_ids)
            if total_unseen == 0:
                return [], 0, None

            # Берем последние непрочитанные письма (от новых к старым)
            latest_ids = msg_ids[-max_fetch:]
            latest_ids.reverse()

            # 1. Быстрый пакетный запрос только заголовков (Message-ID, Subject, From, Date)
            id_str = ",".join(m.decode("ascii", errors="ignore") for m in latest_ids)
            headers_by_seq: Dict[bytes, email.message.Message] = {}
            try:
                _, header_data = mail.fetch(id_str, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID SUBJECT FROM DATE)])")
                if header_data:
                    for item in header_data:
                        if isinstance(item, tuple) and len(item) >= 2:
                            m_seq = re.match(r"^(\d+)", item[0].decode("ascii", errors="ignore"))
                            if m_seq:
                                seq_bytes = m_seq.group(1).encode("ascii")
                                try:
                                    headers_by_seq[seq_bytes] = email.message_from_bytes(item[1])
                                except Exception:
                                    pass
            except Exception as h_err:
                log.warning(f"Ошибка пакетного чтения заголовков IMAP: {h_err}")

            # 2. Обработка писем
            for mid in latest_ids:
                try:
                    hdr = headers_by_seq.get(mid)
                    if hdr is None:
                        # Фоллбек: одиночный запрос заголовка
                        _, single_hdr = mail.fetch(mid, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID SUBJECT FROM DATE)])")
                        if single_hdr and isinstance(single_hdr[0], tuple):
                            hdr = email.message_from_bytes(single_hdr[0][1])

                    msg_id_header = (hdr.get("Message-ID") if hdr else "") or ""
                    clean_mid = msg_id_header.strip() if msg_id_header else f"seq_{mid.decode('ascii', errors='ignore')}"

                    # Если письмо уже видели ранее — мгновенно пропускаем
                    if clean_mid in seen_ids:
                        continue

                    # Только для НОВОГО письма скачиваем тело для формирования сниппета
                    _, data = mail.fetch(mid, "(BODY.PEEK[])")
                    if not data or not isinstance(data[0], tuple):
                        continue

                    raw_bytes = data[0][1]
                    msg = email.message_from_bytes(raw_bytes)

                    final_mid = (msg.get("Message-ID") or clean_mid).strip()
                    subject = decode_mime_header(msg.get("Subject", "(без темы)"))
                    raw_from = msg.get("From", "Неизвестный отправитель")
                    full_sender, sender_name, sender_email = parse_sender_info(raw_from)

                    date_header = msg.get("Date", "")
                    decoded_date = decode_mime_header(date_header)
                    if not decoded_date:
                        decoded_date = datetime.now().strftime("%d.%m.%Y %H:%M")

                    snippet = extract_clean_snippet(msg, max_len=260)

                    email_obj = EmailMessage(
                        uid=mid.decode("ascii", errors="ignore"),
                        message_id=final_mid,
                        sender=full_sender,
                        sender_name=sender_name,
                        sender_email=sender_email,
                        subject=subject,
                        date_str=decoded_date,
                        snippet=snippet
                    )
                    new_messages.append(email_obj)
                    seen_ids.add(final_mid)
                except Exception as item_err:
                    log.warning(f"Ошибка парсинга письма ID {mid}: {item_err}")

            # Сохраняем актуализированный список
            save_seen_message_ids(seen_ids)

            # Если это было самое первое подключение с тысячами старых писем,
            # возвращаем 1 самое последнее письмо, чтобы уведомить пользователя о подключении
            if is_first_sync and len(new_messages) > 1:
                return new_messages[:1], total_unseen, None

            return new_messages, total_unseen, None

        except Exception as e:
            last_err = e
            if attempt == 0 and _is_transient_imap_error(e):
                time.sleep(0.5)
                continue
            log.error(f"Ошибка проверки почты Gmail: {e}")
            return [], total_unseen, str(e)
        finally:
            if mail:
                if selected:
                    try:
                        mail.close()
                    except Exception:
                        pass
                try:
                    mail.logout()
                except Exception:
                    pass

    log.error(f"Ошибка проверки почты Gmail: {last_err}")
    return [], total_unseen, str(last_err or "Ошибка IMAP")


def notify_telegram_owner(
    email_msg: EmailMessage,
    owner_username: str = "",
    owner_chat_id: Any = None
) -> bool:
    """
    Отправляет форматированное уведомление о новом письме в Telegram юзеру-хозяину бота
    через IPC мост control_bridge.json.
    """
    try:
        tg_text = (
            f"📧 **Новое письмо в Gmail!**\n\n"
            f"👤 **От:** {email_msg.sender_name} (`{email_msg.sender_email}`)\n"
            f"📌 **Тема:** {email_msg.subject}\n"
            f"🕒 **Время:** {email_msg.date_str}\n\n"
            f"📝 **Краткое содержание:**\n"
            f"_{email_msg.snippet}_"
        )

        target_chat = owner_chat_id if owner_chat_id else owner_username
        if isinstance(target_chat, str) and target_chat.strip().lstrip("-").isdigit():
            target_chat = int(target_chat.strip())

        if not target_chat:
            return False

        req = {
            "action": "send_message",
            "chat_id": target_chat,
            "username": owner_username or "",
            "text": tg_text
        }

        # Пишем в control_bridge.json для немедленной отправки через telegram_userbot
        CONTROL_BRIDGE_FILE.write_text(json.dumps(req, ensure_ascii=False, indent=2), encoding="utf-8")
        log.info(f"[Gmail -> Telegram] Уведомление о письме отправлено в bridge для {target_chat}")
        return True
    except Exception as e:
        log.error(f"Не удалось отправить уведомление о письме в Telegram: {e}")
        return False


# =============================================================================
# Потоки Qt для асинхронной проверки без блокировки графического интерфейса
# =============================================================================

class GmailVerificationWorker(QThread):
    """Фоновый поток для проверки учетных данных Gmail."""
    result_ready = Signal(bool, str, int)  # success, message, unread_count

    def __init__(self, email_addr: str, app_pass: str):
        super().__init__()
        self.email_addr = email_addr
        self.app_pass = app_pass

    def run(self):
        success, msg, unread = verify_gmail_credentials(self.email_addr, self.app_pass)
        self.result_ready.emit(success, msg, unread)


class GmailCheckWorker(QThread):
    """Фоновый поток для периодической проверки новых писем."""
    new_emails_found = Signal(list)  # List[EmailMessage]
    check_finished = Signal(int, str)  # total_unread, error_or_empty

    def __init__(self, email_addr: str, app_pass: str, seen_ids: Set[str], max_fetch: int = 10):
        super().__init__()
        self.email_addr = email_addr
        self.app_pass = app_pass
        self.seen_ids = seen_ids
        self.max_fetch = max_fetch

    def run(self):
        new_msgs, total_unread, err = fetch_new_unread_emails(
            self.email_addr,
            self.app_pass,
            self.seen_ids,
            self.max_fetch
        )
        if new_msgs:
            self.new_emails_found.emit(new_msgs)
        self.check_finished.emit(total_unread, err or "")
