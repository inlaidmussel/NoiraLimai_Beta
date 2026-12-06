"""
live_console_widget.py - Интерактивная консоль мониторинга реального времени для раздела «Настройки».
Отображает единую ленту событий от:
- NoiraLimai (GUI, ИИ-движок, сценарии, запуск программ, очистка, Qt/Python логи и исключения)
- Telegram-бота (tgbotforpc, Telethon, авторизация, мост)
- Discord-бота (discordbot, голосовые каналы, музыка, RVC, DAVE E2EE, мост)
- Проб подключений (Gemini API, Telegram MTProto/прокси, Discord API, Gmail IMAP, внешние API, приложения)
- Ошибок и предупреждений от всех источников
"""

from __future__ import annotations

import html
import json
import socket
import ssl
import sys
import urllib.request
import weakref
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import psutil
from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from shared.process_utils import open_with_os
from shared.system_event_hub import SystemEvent, emit_probe, global_event_hub

_SOURCE_META: Dict[str, Tuple[str, str, str]] = {
    "noira": ("NOIRA", "#A78BFA", "rgba(139, 92, 246, 0.16)"),
    "llm": ("LLM", "#F472B6", "rgba(244, 114, 182, 0.16)"),
    "telegram": ("TG-BOT", "#38BDF8", "rgba(56, 189, 248, 0.16)"),
    "discord": ("DISCORD", "#818CF8", "rgba(99, 102, 241, 0.16)"),
    "probe": ("PROBE", "#2DD4BF", "rgba(45, 212, 191, 0.16)"),
}

_LEVEL_META: Dict[str, Tuple[str, str, str]] = {
    "ERROR": ("ERR", "#FCA5A5", "rgba(239, 68, 68, 0.22)"),
    "WARNING": ("WARN", "#FCD34D", "rgba(245, 158, 11, 0.18)"),
    "SUCCESS": ("OK", "#6EE7B7", "rgba(16, 185, 129, 0.16)"),
    "INFO": ("INFO", "#CBD5E1", "rgba(148, 163, 184, 0.10)"),
    "DEBUG": ("DBG", "#64748B", "rgba(100, 116, 139, 0.08)"),
}


class _HubSignalBridge(QObject):
    """Безопасный мост Qt Signal из фоновых потоков в GUI-поток."""

    event_arrived = Signal()


class ConnectionDiagnosticsWorker(QThread):
    """Фоновый прогон диагностических проб подключений ко всем интеграциям и внешним шлюзам."""

    diagnostics_finished = Signal()

    def run(self):
        emit_probe("Диагностика всех интеграций", "start", "Запущена полная проверка сервисов и портов", component="Diagnostics")

        # 1. Локальные прокси-порты (SOCKS5 / HTTP)
        open_ports: List[str] = []
        for label, port in (("SOCKS5", 10808), ("SOCKS5-alt", 2080), ("HTTP", 10809), ("Clash/Proxy", 7890)):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(0.35)
            try:
                if sock.connect_ex(("127.0.0.1", port)) == 0:
                    open_ports.append(f"{label}:{port}")
            except Exception:
                pass
            finally:
                sock.close()
        if open_ports:
            emit_probe("Локальный прокси-шлюз", "success", f"Доступные порты: {', '.join(open_ports)}", component="ProxyProbe")
        else:
            emit_probe("Локальный прокси-шлюз", "info", "Локальные прокси-порты (10808/10809/2080/7890) не обнаружены (прямое соединение)", component="ProxyProbe")

        # 2. Интернет и внешнее API геолокации
        try:
            req = urllib.request.Request("https://api.ipify.org?format=json", headers={"User-Agent": "NoiraLimai/2.0"})
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                emit_probe("Интернет / api.ipify.org", "success", f"Внешний IPv4: {data.get('ip', '?')}", component="NetworkProbe")
        except Exception as exc:
            emit_probe("Интернет / api.ipify.org", "error", str(exc), component="NetworkProbe")

        # 3. Google Gemini API Key
        try:
            from app_helpers import load_env_gemini_key

            api_key = load_env_gemini_key()
            if not api_key:
                emit_probe("Google Gemini API", "warning", "API-ключ не настроен в .env или «Интеграциях»", component="GeminiAPI")
            else:
                from google import genai

                client = genai.Client(api_key=api_key)
                pager = client.models.list(config={"page_size": 1})
                model_name = "ok"
                for m in pager:
                    model_name = getattr(m, "name", "ok")
                    break
                emit_probe("Google Gemini API", "success", f"Ключ активен (модель: {model_name})", component="GeminiAPI")
        except Exception as exc:
            emit_probe("Google Gemini API", "error", str(exc)[:220], component="GeminiAPI")

        # 4. Telegram Bot процесс и сессия Telethon
        try:
            from telegram_bot_service import global_tg_bot_service
            from telegram_user_service import global_tg_service

            tg_running = global_tg_bot_service.is_running()
            emit_probe(
                "Telegram Userbot процесс",
                "success" if tg_running else "warning",
                "Фоновый процесс активен" if tg_running else "Бот остановлен",
                component="TelegramBot",
            )
            if global_tg_service.is_session_file_present():
                st = global_tg_service.get_account_status(force_refresh=True, timeout=2.5)
                if st.get("authorized"):
                    emit_probe("Личный Telegram (Telethon)", "success", f"Аккаунт: {st.get('name', 'OK')}", component="Telethon")
                else:
                    emit_probe("Личный Telegram (Telethon)", "warning", st.get("error", "Требуется вход"), component="Telethon")
            else:
                emit_probe("Личный Telegram (Telethon)", "info", "Сессия не привязана", component="Telethon")
        except Exception as exc:
            emit_probe("Telegram службы", "error", str(exc), component="TelegramProbe")

        # 5. Discord Bot процесс и REST API токена
        try:
            from discord_service import global_discord_service
            from integrations_manager import global_integrations_mgr

            dc_running = global_discord_service.is_running()
            emit_probe(
                "Discord-бот процесс",
                "success" if dc_running else "warning",
                "Фоновый процесс активен" if dc_running else "Бот остановлен",
                component="DiscordBot",
            )
            dc_cfg = global_integrations_mgr.get_discord(reload_from_disk=True)
            token = str(dc_cfg.get("token_or_webhook", "") or "").strip()
            if token:
                ok_tok, msg_tok, _ = global_discord_service.verify_token(token)
                emit_probe("Discord REST API", "success" if ok_tok else "error", msg_tok, component="DiscordAPI")
            else:
                emit_probe("Discord REST API", "info", "Токен Discord-бота не указан", component="DiscordAPI")
        except Exception as exc:
            emit_probe("Discord службы", "error", str(exc), component="DiscordProbe")

        # 6. Gmail IMAP SSL
        try:
            from gmail_service import verify_gmail_credentials
            from integrations_manager import global_integrations_mgr

            gm_cfg = global_integrations_mgr.get_gmail(reload_from_disk=True)
            email_addr = str(gm_cfg.get("email", "") or "").strip()
            app_pass = str(gm_cfg.get("app_password", "") or "").strip()
            if email_addr and app_pass:
                ok_gm, msg_gm, _ = verify_gmail_credentials(email_addr, app_pass, timeout=6)
                emit_probe("Gmail IMAP (imap.gmail.com:993)", "success" if ok_gm else "error", msg_gm, component="GmailIMAP")
            else:
                sock = socket.create_connection(("imap.gmail.com", 993), timeout=3.0)
                with ssl.create_default_context().wrap_socket(sock, server_hostname="imap.gmail.com"):
                    pass
                emit_probe("Gmail IMAP (imap.gmail.com:993)", "info", "Сервер IMAP доступен по TLS (логин/пароль не заданы)", component="GmailIMAP")
        except Exception as exc:
            emit_probe("Gmail IMAP (imap.gmail.com:993)", "error", str(exc), component="GmailIMAP")

        # 7. Локальные порты RVC (Applio / Gradio)
        rvc_open: List[int] = []
        for port in (6969, 7865):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(0.3)
            try:
                if sock.connect_ex(("127.0.0.1", port)) == 0:
                    rvc_open.append(port)
            except Exception:
                pass
            finally:
                sock.close()
        if rvc_open:
            emit_probe("Локальный RVC (Applio/WebUI)", "success", f"Обнаружены открытые порты: {rvc_open}", component="VoiceRVC")
        else:
            emit_probe("Локальный RVC (Applio/WebUI)", "info", "Локальные порты 6969/7865 не слушают", component="VoiceRVC")

        emit_probe("Диагностика всех интеграций", "success", "Комплексная проверка подключений завершена", component="Diagnostics")
        self.diagnostics_finished.emit()


class LiveConsolePanel(QWidget):
    """
    Отдельная Live-консоль в разделе «Настройки» для наблюдения за работой:
    NoiraLimai, Telegram-бота, Discord-бота, проб подключения и ошибок в реальном времени.
    """

    error_count_changed = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None, defer_initial_poll: bool = False):
        super().__init__(parent)
        self._source_filter = "all"
        self._errors_only = False
        self._include_debug = False
        self._search_text = ""
        self._paused = False
        self._auto_scroll = True

        self._last_revision = -1
        self._last_rendered_seq = 0
        self._last_filter_sig: Optional[Tuple[str, bool, bool, str]] = None
        self._last_error_count = -1
        self._diag_worker: Optional[ConnectionDiagnosticsWorker] = None
        self._initial_poll_done = not defer_initial_poll

        self._bridge = _HubSignalBridge(self)
        self._coalesce_timer = QTimer(self)
        self._coalesce_timer.setSingleShot(True)
        self._coalesce_timer.setInterval(80)
        self._coalesce_timer.timeout.connect(self._sync_from_hub)
        self._bridge.event_arrived.connect(self._schedule_coalesced_refresh)

        bridge_ref = weakref.ref(self._bridge)

        def _on_hub_event():
            b = bridge_ref()
            if b is not None:
                try:
                    b.event_arrived.emit()
                except RuntimeError:
                    pass

        self._hub_cb = _on_hub_event
        global_event_hub.subscribe(self._hub_cb)
        self.destroyed.connect(lambda _=None, cb=self._hub_cb: global_event_hub.unsubscribe(cb))

        self._build_ui()

        # Периодический опрос внешних лог-файлов ботов и статусов процессов (активен только когда консоль видима)
        self._tail_timer = QTimer(self)
        self._tail_timer.setInterval(800)
        self._tail_timer.timeout.connect(self._poll_and_refresh)
        self._tail_timer.start()

        self._status_timer = QTimer(self)
        self._status_timer.setInterval(3000)
        self._status_timer.timeout.connect(self._refresh_process_badges)
        self._status_timer.start()

        if defer_initial_poll:
            QTimer.singleShot(550, self._deferred_initial_populate)
        else:
            # Первичная загрузка данных
            global_event_hub.poll_external_sources(initial_lines=35)
            self._sync_from_hub(force_rebuild=True)
            self._refresh_process_badges()

    def _deferred_initial_populate(self):
        if self._initial_poll_done:
            return
        self._initial_poll_done = True
        self.refresh_now()

    def showEvent(self, event):
        super().showEvent(event)
        self._initial_poll_done = True
        QTimer.singleShot(20, self.refresh_now)

    def closeEvent(self, event):
        global_event_hub.unsubscribe(self._hub_cb)
        super().closeEvent(event)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 4, 0, 0)
        root.setSpacing(10)

        # 1. Верхняя строка статуса процессов и Live-индикатора
        status_card = QFrame()
        status_card.setObjectName("ConsoleStatusCard")
        status_card.setStyleSheet("""
            #ConsoleStatusCard {
                background-color: #11131C;
                border: 1px solid rgba(255, 255, 255, 0.06);
                border-top: 1px solid rgba(139, 92, 246, 0.25);
                border-radius: 12px;
            }
        """)
        status_lay = QHBoxLayout(status_card)
        status_lay.setContentsMargins(14, 10, 14, 10)
        status_lay.setSpacing(10)

        self.live_badge = QLabel("● LIVE")
        self.live_badge.setStyleSheet("""
            background-color: rgba(16, 185, 129, 0.14);
            border: 1px solid rgba(52, 211, 153, 0.45);
            border-radius: 6px;
            color: #34D399;
            font-size: 11px;
            font-weight: 800;
            padding: 3px 9px;
        """)
        status_lay.addWidget(self.live_badge)

        self.noira_state_lbl = QLabel("✨ NoiraLimai: Активна")
        self.noira_state_lbl.setStyleSheet(self._pill_badge_css("#A78BFA", "rgba(139, 92, 246, 0.12)"))
        status_lay.addWidget(self.noira_state_lbl)

        self.tg_state_lbl = QLabel("✈️ ТГ-бот: ...")
        self.tg_state_lbl.setStyleSheet(self._pill_badge_css("#94A3B8", "rgba(148, 163, 184, 0.10)"))
        status_lay.addWidget(self.tg_state_lbl)

        self.dc_state_lbl = QLabel("🎮 Discord-бот: ...")
        self.dc_state_lbl.setStyleSheet(self._pill_badge_css("#94A3B8", "rgba(148, 163, 184, 0.10)"))
        status_lay.addWidget(self.dc_state_lbl)

        status_lay.addStretch()

        self.probe_btn = QPushButton("⚡ Проверить подключения")
        self.probe_btn.setCursor(Qt.PointingHandCursor)
        self.probe_btn.setFixedHeight(30)
        self.probe_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(45, 212, 191, 0.14);
                border: 1px solid rgba(45, 212, 191, 0.45);
                border-radius: 7px;
                color: #5EEAD4;
                font-size: 11px;
                font-weight: 700;
                padding: 0 12px;
            }
            QPushButton:hover {
                background-color: rgba(45, 212, 191, 0.25);
                color: #FFFFFF;
            }
            QPushButton:disabled {
                background-color: #161824;
                border-color: #27293D;
                color: #64748B;
            }
        """)
        self.probe_btn.clicked.connect(self.run_connection_diagnostics)
        status_lay.addWidget(self.probe_btn)

        root.addWidget(status_card)

        # 2. Панель фильтров по источникам, ошибкам и живой поиск
        controls_card = QFrame()
        controls_card.setObjectName("ConsoleControlsCard")
        controls_card.setStyleSheet("""
            #ConsoleControlsCard {
                background-color: #11131C;
                border: 1px solid rgba(255, 255, 255, 0.05);
                border-radius: 12px;
            }
        """)
        ctrl_lay = QVBoxLayout(controls_card)
        ctrl_lay.setContentsMargins(14, 10, 14, 10)
        ctrl_lay.setSpacing(8)

        filters_row = QHBoxLayout()
        filters_row.setSpacing(6)

        self.filter_btns: Dict[str, QPushButton] = {}
        sources = [
            ("all", "🌐 Все (0)"),
            ("noira", "✨ NoiraLimai (0)"),
            ("llm", "🧠 Логи LLM (0)"),
            ("telegram", "✈️ ТГ-бот (0)"),
            ("discord", "🎮 Discord (0)"),
            ("probe", "🔌 Пробы (0)"),
        ]
        for key, label in sources:
            btn = QPushButton(label)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedHeight(28)
            btn.clicked.connect(lambda checked=False, k=key: self._set_source_filter(k))
            self.filter_btns[key] = btn
            filters_row.addWidget(btn)

        self.errors_btn = QPushButton("🚨 Ошибки (0)")
        self.errors_btn.setCursor(Qt.PointingHandCursor)
        self.errors_btn.setCheckable(True)
        self.errors_btn.setFixedHeight(28)
        self.errors_btn.clicked.connect(self._toggle_errors_only)
        filters_row.addWidget(self.errors_btn)

        filters_row.addStretch()

        self.debug_btn = QPushButton("DEBUG")
        self.debug_btn.setCursor(Qt.PointingHandCursor)
        self.debug_btn.setCheckable(True)
        self.debug_btn.setFixedHeight(28)
        self.debug_btn.setToolTip("Показывать отладочные записи (DAVE/пакеты/подробности)")
        self.debug_btn.clicked.connect(self._toggle_debug)
        filters_row.addWidget(self.debug_btn)

        ctrl_lay.addLayout(filters_row)

        search_row = QHBoxLayout()
        search_row.setSpacing(8)

        self.search_input = QLineEdit()
        self.search_input.setFixedHeight(34)
        self.search_input.setPlaceholderText("🔍 Фильтр по тексту, модулю, ошибке, URL, команде (!play, IMAP, Gemini)...")
        self.search_input.setStyleSheet("""
            QLineEdit {
                background-color: #090B12;
                border: 1px solid #252942;
                border-radius: 8px;
                color: #F1F5F9;
                padding: 0 12px;
                font-size: 12px;
            }
            QLineEdit:focus {
                border: 1.5px solid #8B5CF6;
            }
        """)
        self.search_input.textChanged.connect(self._on_search_changed)
        search_row.addWidget(self.search_input, 1)

        self.shown_lbl = QLabel("Показано: 0")
        self.shown_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; font-weight: 600; background: transparent; padding: 0 4px;")
        search_row.addWidget(self.shown_lbl)

        ctrl_lay.addLayout(search_row)
        root.addWidget(controls_card)

        # 3. Основное моноширинное окно Live-консоли
        self.console_view = QPlainTextEdit()
        self.console_view.setObjectName("UnifiedLiveConsoleText")
        self.console_view.setReadOnly(True)
        self.console_view.setMaximumBlockCount(1500)
        self.console_view.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        font = QFont("Cascadia Mono", 9)
        font.setStyleHint(QFont.Monospace)
        self.console_view.setFont(font)
        self.console_view.setStyleSheet("""
            #UnifiedLiveConsoleText {
                background-color: #07080F;
                border: 1px solid #22263D;
                border-radius: 12px;
                color: #E2E8F0;
                padding: 10px;
                selection-background-color: rgba(139, 92, 246, 0.4);
            }
            QScrollBar:vertical {
                border: none;
                background: transparent;
                width: 7px;
            }
            QScrollBar::handle:vertical {
                background: #272B42;
                border-radius: 3px;
                min-height: 24px;
            }
            QScrollBar::handle:vertical:hover {
                background: #8B5CF6;
            }
        """)
        root.addWidget(self.console_view, 1)

        # 4. Нижняя панель управления потоком вывода
        actions_row = QHBoxLayout()
        actions_row.setSpacing(8)

        self.pause_btn = QPushButton("⏸ Пауза")
        self.pause_btn.setCursor(Qt.PointingHandCursor)
        self.pause_btn.setFixedHeight(32)
        self.pause_btn.setStyleSheet(self._action_btn_css())
        self.pause_btn.clicked.connect(self._toggle_pause)
        actions_row.addWidget(self.pause_btn)

        self.autoscroll_btn = QPushButton("⬇ Автоскролл: ВКЛ")
        self.autoscroll_btn.setCursor(Qt.PointingHandCursor)
        self.autoscroll_btn.setCheckable(True)
        self.autoscroll_btn.setChecked(True)
        self.autoscroll_btn.setFixedHeight(32)
        self.autoscroll_btn.setStyleSheet(self._action_btn_css(active=True))
        self.autoscroll_btn.clicked.connect(self._toggle_autoscroll)
        actions_row.addWidget(self.autoscroll_btn)

        self.copy_btn = QPushButton("📋 Копировать")
        self.copy_btn.setCursor(Qt.PointingHandCursor)
        self.copy_btn.setFixedHeight(32)
        self.copy_btn.setStyleSheet(self._action_btn_css())
        self.copy_btn.clicked.connect(self._copy_console_text)
        actions_row.addWidget(self.copy_btn)

        self.open_logs_btn = QPushButton("📂 Открыть файл лога")
        self.open_logs_btn.setCursor(Qt.PointingHandCursor)
        self.open_logs_btn.setFixedHeight(32)
        self.open_logs_btn.setStyleSheet(self._action_btn_css())
        self.open_logs_btn.clicked.connect(self._open_log_file)
        actions_row.addWidget(self.open_logs_btn)

        actions_row.addStretch()

        self.clear_btn = QPushButton("🗑️ Очистить")
        self.clear_btn.setCursor(Qt.PointingHandCursor)
        self.clear_btn.setFixedHeight(32)
        self.clear_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(239, 68, 68, 0.12);
                border: 1px solid rgba(239, 68, 68, 0.32);
                border-radius: 7px;
                color: #FCA5A5;
                font-size: 11px;
                font-weight: 700;
                padding: 0 12px;
            }
            QPushButton:hover {
                background-color: rgba(239, 68, 68, 0.24);
                color: #FFFFFF;
            }
        """)
        self.clear_btn.clicked.connect(self._clear_events)
        actions_row.addWidget(self.clear_btn)

        root.addLayout(actions_row)
        self._update_filter_styles()

    @staticmethod
    def _pill_badge_css(fg: str, bg: str) -> str:
        return (
            f"background-color: {bg}; border: 1px solid rgba(255,255,255,0.08); "
            f"border-radius: 6px; color: {fg}; font-size: 11px; font-weight: 600; padding: 3px 9px;"
        )

    @staticmethod
    def _action_btn_css(active: bool = False) -> str:
        if active:
            return """
                QPushButton {
                    background-color: rgba(139, 92, 246, 0.22);
                    border: 1px solid #8B5CF6;
                    border-radius: 7px;
                    color: #DDD6FE;
                    font-size: 11px;
                    font-weight: 700;
                    padding: 0 12px;
                }
                QPushButton:hover {
                    background-color: rgba(139, 92, 246, 0.34);
                    color: #FFFFFF;
                }
            """
        return """
            QPushButton {
                background-color: #161826;
                border: 1px solid #282B44;
                border-radius: 7px;
                color: #CBD5E1;
                font-size: 11px;
                font-weight: 600;
                padding: 0 12px;
            }
            QPushButton:hover {
                background-color: #1F2236;
                border: 1px solid #6366F1;
                color: #FFFFFF;
            }
        """

    def _update_filter_styles(self):
        for key, btn in self.filter_btns.items():
            active = (key == self._source_filter)
            if active:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #7C3AED;
                        border: 1px solid #A78BFA;
                        border-radius: 6px;
                        color: #FFFFFF;
                        font-size: 11px;
                        font-weight: 700;
                        padding: 0 10px;
                    }
                """)
            else:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #161826;
                        border: 1px solid #262942;
                        border-radius: 6px;
                        color: #94A3B8;
                        font-size: 11px;
                        font-weight: 600;
                        padding: 0 10px;
                    }
                    QPushButton:hover {
                        background-color: #1E2136;
                        border: 1px solid #6366F1;
                        color: #E2E8F0;
                    }
                """)

        if self._errors_only:
            self.errors_btn.setStyleSheet("""
                QPushButton {
                    background-color: rgba(239, 68, 68, 0.28);
                    border: 1px solid #EF4444;
                    border-radius: 6px;
                    color: #FFFFFF;
                    font-size: 11px;
                    font-weight: 800;
                    padding: 0 10px;
                }
            """)
        else:
            self.errors_btn.setStyleSheet("""
                QPushButton {
                    background-color: rgba(239, 68, 68, 0.10);
                    border: 1px solid rgba(239, 68, 68, 0.28);
                    border-radius: 6px;
                    color: #FCA5A5;
                    font-size: 11px;
                    font-weight: 700;
                    padding: 0 10px;
                }
                QPushButton:hover {
                    background-color: rgba(239, 68, 68, 0.20);
                    color: #FFFFFF;
                }
            """)

        self.debug_btn.setStyleSheet(self._action_btn_css(active=self._include_debug))

    def _set_source_filter(self, key: str):
        self._source_filter = key
        self._update_filter_styles()
        self._sync_from_hub(force_rebuild=True)

    def _toggle_errors_only(self):
        self._errors_only = self.errors_btn.isChecked()
        self._update_filter_styles()
        self._sync_from_hub(force_rebuild=True)

    def _toggle_debug(self):
        self._include_debug = self.debug_btn.isChecked()
        self._update_filter_styles()
        self._sync_from_hub(force_rebuild=True)

    def _on_search_changed(self, text: str):
        self._search_text = text.strip()
        self._sync_from_hub(force_rebuild=True)

    def _toggle_pause(self):
        self._paused = not self._paused
        if self._paused:
            self.pause_btn.setText("▶ Продолжить")
            self.live_badge.setText("⏸ ПАУЗА")
            self.live_badge.setStyleSheet("""
                background-color: rgba(245, 158, 11, 0.16);
                border: 1px solid rgba(251, 191, 36, 0.45);
                border-radius: 6px;
                color: #FCD34D;
                font-size: 11px;
                font-weight: 800;
                padding: 3px 9px;
            """)
        else:
            self.pause_btn.setText("⏸ Пауза")
            self.live_badge.setText("● LIVE")
            self.live_badge.setStyleSheet("""
                background-color: rgba(16, 185, 129, 0.14);
                border: 1px solid rgba(52, 211, 153, 0.45);
                border-radius: 6px;
                color: #34D399;
                font-size: 11px;
                font-weight: 800;
                padding: 3px 9px;
            """)
            self._sync_from_hub(force_rebuild=True)

    def _toggle_autoscroll(self):
        self._auto_scroll = self.autoscroll_btn.isChecked()
        self.autoscroll_btn.setText("⬇ Автоскролл: ВКЛ" if self._auto_scroll else "⬇ Автоскролл: ВЫКЛ")
        self.autoscroll_btn.setStyleSheet(self._action_btn_css(active=self._auto_scroll))
        if self._auto_scroll:
            self._scroll_to_end()

    def _scroll_to_end(self):
        cursor = self.console_view.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.console_view.setTextCursor(cursor)
        self.console_view.ensureCursorVisible()

    def _schedule_coalesced_refresh(self):
        if not self._coalesce_timer.isActive():
            self._coalesce_timer.start()

    def _poll_and_refresh(self):
        if not self.isVisible():
            return
        global_event_hub.poll_external_sources(initial_lines=30)
        self._sync_from_hub()

    def refresh_now(self):
        """Принудительное обновление при переходе на вкладку консоли."""
        global_event_hub.poll_external_sources(initial_lines=35)
        self._refresh_process_badges(force=True)
        self._sync_from_hub()

    def _refresh_process_badges(self, force: bool = False):
        if not force and not self.isVisible():
            return
        try:
            rss_mb = psutil.Process().memory_info().rss / (1024 * 1024)
            self.noira_state_lbl.setText(f"✨ NoiraLimai: Активна ({rss_mb:.0f} МБ)")
        except Exception:
            pass

        try:
            from telegram_bot_service import global_tg_bot_service

            tg_on = global_tg_bot_service.is_running()
            if tg_on:
                self.tg_state_lbl.setText("✈️ ТГ-бот: Онлайн")
                self.tg_state_lbl.setStyleSheet(self._pill_badge_css("#38BDF8", "rgba(56, 189, 248, 0.14)"))
            else:
                self.tg_state_lbl.setText("✈️ ТГ-бот: Оффлайн")
                self.tg_state_lbl.setStyleSheet(self._pill_badge_css("#64748B", "rgba(100, 116, 139, 0.12)"))
        except Exception:
            pass

        try:
            from discord_service import global_discord_service

            dc_on = global_discord_service.is_running()
            if dc_on:
                self.dc_state_lbl.setText("🎮 Discord-бот: Онлайн")
                self.dc_state_lbl.setStyleSheet(self._pill_badge_css("#818CF8", "rgba(99, 102, 241, 0.16)"))
            else:
                self.dc_state_lbl.setText("🎮 Discord-бот: Оффлайн")
                self.dc_state_lbl.setStyleSheet(self._pill_badge_css("#64748B", "rgba(100, 116, 139, 0.12)"))
        except Exception:
            pass

    @staticmethod
    def _format_event_html(ev: SystemEvent) -> str:
        src_label, src_color, src_bg = _SOURCE_META.get(ev.source, ("APP", "#94A3B8", "rgba(148,163,184,0.12)"))
        lvl_label, lvl_color, lvl_bg = _LEVEL_META.get(ev.level, ("INFO", "#CBD5E1", "rgba(148,163,184,0.10)"))

        t_html = html.escape(ev.time_str)
        comp_html = html.escape(ev.component)
        title_html = html.escape(ev.title)
        title_color = "#FCA5A5" if ev.level == "ERROR" else ("#FDE68A" if ev.level == "WARNING" else ("#A7F3D0" if ev.level == "SUCCESS" else "#E2E8F0"))

        row_bg = "background-color: rgba(239, 68, 68, 0.08);" if ev.level == "ERROR" else ""
        line = (
            f"<div style='{row_bg} margin: 1px 0;'>"
            f"<span style='color:#64748B;'>{t_html}</span> "
            f"<span style='color:{src_color}; background-color:{src_bg}; font-weight:700;'>[{src_label}]</span> "
            f"<span style='color:{lvl_color}; background-color:{lvl_bg}; font-weight:700;'>[{lvl_label}]</span> "
            f"<span style='color:#94A3B8;'>[{comp_html}]</span> "
            f"<span style='color:{title_color};'>{title_html}</span>"
        )
        if ev.details:
            det_clean = html.escape(ev.details.replace("\r\n", "\n")).replace("\n", "<br>&nbsp;&nbsp;&nbsp;&nbsp;")
            line += f"<br><span style='color:#64748B;'>&nbsp;&nbsp;↳ {det_clean}</span>"
        line += "</div>"
        return line

    def _update_counters(self, counts: Dict[str, int], shown: int):
        self.filter_btns["all"].setText(f"🌐 Все ({counts.get('total', 0)})")
        self.filter_btns["noira"].setText(f"✨ NoiraLimai ({counts.get('noira', 0)})")
        if "llm" in self.filter_btns:
            self.filter_btns["llm"].setText(f"🧠 Логи LLM ({counts.get('llm', 0)})")
        self.filter_btns["telegram"].setText(f"✈️ ТГ-бот ({counts.get('telegram', 0)})")
        self.filter_btns["discord"].setText(f"🎮 Discord ({counts.get('discord', 0)})")
        self.filter_btns["probe"].setText(f"🔌 Пробы ({counts.get('probe', 0)})")

        err_cnt = counts.get("errors", 0)
        warn_cnt = counts.get("warnings", 0)
        self.errors_btn.setText(f"🚨 Ошибки ({err_cnt}" + (f"+{warn_cnt}⚠)" if warn_cnt else ")"))
        self.shown_lbl.setText(f"Показано: {shown}")

        if err_cnt != self._last_error_count:
            self._last_error_count = err_cnt
            self.error_count_changed.emit(err_cnt)

    def _sync_from_hub(self, force_rebuild: bool = False):
        filter_sig = (self._source_filter, self._errors_only, self._include_debug, self._search_text)
        rev = global_event_hub.get_revision()

        if not force_rebuild and rev == self._last_revision and filter_sig == self._last_filter_sig:
            return

        _, counts, filtered = global_event_hub.get_snapshot(
            source_filter=self._source_filter,
            only_errors=self._errors_only,
            include_debug=self._include_debug,
            search_text=self._search_text,
            limit=600,
        )
        self._update_counters(counts, len(filtered))

        if self._paused and not force_rebuild and filter_sig == self._last_filter_sig:
            return

        need_full_rebuild = (
            force_rebuild
            or filter_sig != self._last_filter_sig
            or not filtered
            or filtered[0].seq > self._last_rendered_seq
            or rev < self._last_revision
        )

        if need_full_rebuild:
            self.console_view.clear()
            if not filtered:
                self.console_view.appendHtml(
                    "<div style='color:#64748B; font-style:italic;'>"
                    "(Нет событий, подходящих под выбранные фильтры. Нажмите «⚡ Проверить подключения» или дождитесь новых событий.)"
                    "</div>"
                )
                self._last_rendered_seq = 0
            else:
                chunks = [self._format_event_html(ev) for ev in filtered]
                self.console_view.appendHtml("".join(chunks))
                self._last_rendered_seq = filtered[-1].seq
        else:
            new_events = [ev for ev in filtered if ev.seq > self._last_rendered_seq]
            if new_events:
                self.console_view.appendHtml("".join(self._format_event_html(ev) for ev in new_events))
                self._last_rendered_seq = new_events[-1].seq

        self._last_revision = rev
        self._last_filter_sig = filter_sig

        if self._auto_scroll and not self._paused:
            self._scroll_to_end()

    def run_connection_diagnostics(self):
        if self._diag_worker and self._diag_worker.isRunning():
            return
        self.probe_btn.setEnabled(False)
        self.probe_btn.setText("⏳ Проверка...")
        self._diag_worker = ConnectionDiagnosticsWorker(self)
        self._diag_worker.diagnostics_finished.connect(self._on_diagnostics_done)
        self._diag_worker.start()

    def _on_diagnostics_done(self):
        self.probe_btn.setEnabled(True)
        self.probe_btn.setText("⚡ Проверить подключения")
        self._refresh_process_badges()

    def _copy_console_text(self):
        text = self.console_view.toPlainText().strip()
        if text:
            QApplication.clipboard().setText(text)
            global_event_hub.emit("noira", "INFO", "LiveConsole", "Содержимое консоли скопировано в буфер обмена")

    def _open_log_file(self):
        log_path = global_event_hub._system_log_file
        try:
            if not log_path.exists():
                log_path.parent.mkdir(parents=True, exist_ok=True)
                log_path.write_text("", encoding="utf-8")
            open_with_os(str(log_path))
        except Exception as exc:
            global_event_hub.error("noira", "LiveConsole", f"Не удалось открыть лог-файл: {exc}")

    def _clear_events(self):
        global_event_hub.clear()
        self._sync_from_hub(force_rebuild=True)
