"""
integrations_view.py - Пользовательский интерфейс раздела «Интеграции» (Integrations) для NoiraLimai.
Оформлен в минималистичном фирменном темном стиле (Dark OLED #0b0b0e / #121216)
с неоновыми акцентами (#38bdf8 / #8b5cf6 / #a855f7) и эффектом frosted glass.

Содержит 3 функциональные карточки подключаемых аккаунтов (со статусом «В разработке»):
1. Личный Telegram-аккаунт — отправка сообщений людям от лица владельца (Telethon MTProto)
2. Telegram-аккаунт-бот — управление ПК и оповещения через бота (@BotFather Token)
3. Почта Gmail — мониторинг входящих писем и уведомления пользователя на ПК
"""

import sys
import os
import json
import time
from pathlib import Path
from typing import Dict, Any, Optional

import webbrowser

from PySide6 import QtGui
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QScrollArea, QLineEdit, QComboBox, QCheckBox, QSizePolicy, QSlider, QStyle,
    QGraphicsDropShadowEffect, QGraphicsOpacityEffect, QDialog, QApplication
)
from PySide6.QtCore import Qt, Signal, QSize, QTimer, QThread, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QColor, QFont, QPixmap, QIcon, QCursor
from PySide6.QtSvg import QSvgRenderer

from integrations_manager import IntegrationsManager, global_integrations_mgr
from telegram_user_service import global_tg_service, format_discord_invite
from telegram_auth_dialog import TelegramAuthDialog
from telegram_bot_service import global_tg_bot_service
from telegram_bot_dialog import TelegramBotCommandsDialog, HoverPasswordBadge, ChangeMasterPasswordDialog, TelegramBotAuthDialog
from discord_service import global_discord_service
from smooth_scroll import SmoothScrollArea

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from shared.system_event_hub import emit_probe

# -----------------------------------------------------------------------------
# SVG Icons
# -----------------------------------------------------------------------------
SVG_INTEGRATIONS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/></svg>"""
SVG_TG_USER = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>"""
SVG_TG_BOT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="18" height="10" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4"/><line x1="8" y1="16" x2="8" y2="16"/><line x1="16" y1="16" x2="16" y2="16"/></svg>"""
SVG_GMAIL = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="20" height="16" x="2" y="4" rx="2"/><path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/></svg>"""
SVG_DISCORD = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6h0a14.5 14.5 0 0 0-4-1.5 9.6 9.6 0 0 0-.5 1.5 13.8 13.8 0 0 0-3 0 9.6 9.6 0 0 0-.5-1.5 14.5 14.5 0 0 0-4 1.5C3.5 10.5 3 15 3.5 18a15.8 15.8 0 0 0 4.8 2.5 11.5 11.5 0 0 0 1-1.6 9.3 9.3 0 0 1-1.6-.8l.4-.3c3.1 1.5 6.5 1.5 9.6 0l.4.3a9.3 9.3 0 0 1-1.6.8 11.5 11.5 0 0 0 1 1.6 15.8 15.8 0 0 0 4.8-2.5c.6-3.8 0-8.3-2.3-12Z"/><circle cx="9" cy="13" r="1"/><circle cx="15" cy="13" r="1"/></svg>"""
SVG_GEMINI = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/><path d="M5 3v4"/><path d="M3 5h4"/><path d="M19 17v4"/><path d="M17 19h4"/></svg>"""
SVG_CHECK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>"""
SVG_INFO = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>"""
SVG_KEY = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m21 2-2 2m-1.5 1.5L14 9l-1.5-1.5L11 9l-1.5-1.5L8 9l-1.5-1.5L2 12l5 5 1.5-1.5L10 14l1.5 1.5L13 14l1.5 1.5L16 14l4.5-4.5a3 3 0 0 0 0-4.24l-1-1Z"/></svg>"""


def render_svg_pixmap(svg_code: str, color: str = "#38bdf8", size: int = 22) -> QPixmap:
    from PySide6.QtGui import QPainter
    renderer = QSvgRenderer(
        svg_code.replace('stroke="currentColor"', f'stroke="{color}"')
        .replace('fill="currentColor"', f'fill="{color}"')
        .encode("utf-8")
    )
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return pixmap


class GeminiVerificationWorker(QThread):
    """Фоновый поток для реальной проверки работоспособности Gemini API Key без блокировки GUI."""
    result_ready = Signal(bool, str, str)  # (ok, message, normalized_state)

    def __init__(self, api_key: str, parent=None):
        super().__init__(parent)
        self.api_key = api_key.strip()

    def run(self):
        from app_helpers import probe_gemini_api_key

        emit_probe("Google Gemini API Key", "start", "Проверка валидности API-ключа", component="GeminiAPI")
        state, msg = probe_gemini_api_key(self.api_key)
        if state == "ready":
            emit_probe("Google Gemini API Key", "success", "Ключ проверен и активен", component="GeminiAPI")
            self.result_ready.emit(True, msg, "ready")
        else:
            emit_probe("Google Gemini API Key", "error", msg[:180], component="GeminiAPI")
            self.result_ready.emit(False, msg, state)


class GmailInstructionDialog(QDialog):
    """
    Интерактивное модальное окно с подробной пошаговой инструкцией подключения Gmail к NoiraLimai:
    - Включение 2-этапной защиты (2FA)
    - Создание пароля приложения Google (16 символов)
    - Ввод реквизитов и проверка IMAP
    - Часто задаваемые вопросы и решение ошибок
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Инструкция по подключению Gmail к NoiraLimai")
        self.setFixedSize(720, 640)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        main_frame = QFrame(self)
        main_frame.setObjectName("MainDialog")
        main_frame.setStyleSheet("""
            QFrame#MainDialog {
                background-color: #0b0b14;
                border: 1.5px solid #2d1e3e;
                border-radius: 14px;
            }
        """)
        root.addWidget(main_frame)
        layout = QVBoxLayout(main_frame)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        # Header
        header = QHBoxLayout()
        header.setSpacing(12)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(render_svg_pixmap(SVG_GMAIL, "#f43f5e", 26))
        header.addWidget(icon_lbl)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Инструкция по подключению Gmail к NoiraLimai")
        title.setStyleSheet("color: #ffffff; font-size: 16px; font-weight: 700; background: transparent;")
        sub = QLabel("Быстрая настройка за 4 простых шага через пароль приложения Google")
        sub.setStyleSheet("color: #94a3b8; font-size: 11px; background: transparent;")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        header.addLayout(title_box)
        header.addStretch()

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(30, 30)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: #1a1a28;
                border: 1px solid #2b2b40;
                border-radius: 6px;
                color: #94a3b8;
                font-size: 13px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #f43f5e;
                border: 1px solid #fb7185;
                color: #ffffff;
            }
        """)
        close_btn.clicked.connect(self.accept)
        header.addWidget(close_btn)
        layout.addLayout(header)

        # Scroll Area for Content
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("""
            QScrollArea {
                background: transparent;
                border: none;
            }
            QScrollBar:vertical {
                background: #0d0d16;
                width: 8px;
                margin: 0;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical {
                background: #2b2b42;
                min-height: 24px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical:hover {
                background: #f43f5e;
            }
        """)

        scroll_widget = QWidget()
        scroll_widget.setStyleSheet("background: transparent;")
        content_vbox = QVBoxLayout(scroll_widget)
        content_vbox.setContentsMargins(0, 4, 10, 4)
        content_vbox.setSpacing(10)

        # Step Builder Helper
        def add_step_card(step_num: str, step_title: str, text: str, hint: str = ""):
            card = QFrame()
            card.setStyleSheet("""
                QFrame {
                    background-color: #11111c;
                    border: 1px solid #231c33;
                    border-radius: 9px;
                }
            """)
            cv = QVBoxLayout(card)
            cv.setContentsMargins(14, 10, 14, 10)
            cv.setSpacing(6)

            sh = QHBoxLayout()
            sbadge = QLabel(f"ШАГ {step_num}")
            sbadge.setStyleSheet("""
                background-color: rgba(244, 63, 94, 0.16);
                border: 1px solid #f43f5e;
                border-radius: 5px;
                color: #fb7185;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 0.5px;
                padding: 2px 8px;
            """)
            stitle = QLabel(step_title)
            stitle.setStyleSheet("color: #ffffff; font-size: 13px; font-weight: 700; background: transparent;")
            sh.addWidget(sbadge)
            sh.addWidget(stitle)
            sh.addStretch()
            cv.addLayout(sh)

            body = QLabel(text)
            body.setWordWrap(True)
            body.setStyleSheet("color: #cbd5e1; font-size: 12px; line-height: 1.4; background: transparent;")
            cv.addWidget(body)

            if hint:
                hlbl = QLabel(f"💡 <i>{hint}</i>")
                hlbl.setWordWrap(True)
                hlbl.setStyleSheet("color: #a78bfa; font-size: 11px; background: transparent;")
                cv.addWidget(hlbl)

            content_vbox.addWidget(card)

        add_step_card(
            "1",
            "Включите 2-этапную аутентификацию (2FA) в Google",
            "Для подключения сторонних клиентов и автоматических агентов Google требует обязательную защиту аккаунта. "
            "Перейдите в настройки безопасности Google Аккаунта (Раздел «Безопасность» → «Двухэтапная аутентификация») и включите ее, если она еще отключена.",
            "Без включенной 2-этапной защиты создание паролей приложений заблокировано политиками безопасности Google."
        )

        add_step_card(
            "2",
            "Создайте Пароль приложения (App Password)",
            "Основной пароль от аккаунта Google не принимает в целях безопасности. "
            "Перейдите на страницу создания паролей приложений Google (ссылка внизу), в поле названия введите <b>«NoiraLimai»</b> и нажмите кнопку <b>«Создать»</b>.<br>"
            "Google сгенерирует 16-значный персональный пароль из букв (например: <code>abcd efgh ijkl mnop</code>).",
            "Прямая ссылка: myaccount.google.com/apppasswords"
        )

        add_step_card(
            "3",
            "Вставьте почту и 16-значный пароль в NoiraLimai",
            "В карточке «3. Почта Gmail» введите ваш полный адрес электронной почты <b>username@gmail.com</b>, "
            "а в поле «Пароль приложения» вставьте сгенерированный 16-значный код. Пробелы между буквами можно не удалять — NoiraLimai автоматически их очистит.",
            "Пароль приложения сохраняется локально на вашем компьютере в защищенной конфигурации."
        )

        add_step_card(
            "4",
            "Проверьте соединение и включите мониторинг",
            "Нажмите кнопку <b>«✉️ Проверить подключение»</b>. NoiraLimai безопасно свяжется с сервером imap.gmail.com:993 и покажет число непрочитанных писем, а бейдж окрасится в зеленый цвет <b>🟢 ПОДКЛЮЧЕНО</b>.<br>"
            "После этого включите чекбокс <b>«Включить фоновый мониторинг новых писем Gmail»</b> и нажмите <b>«💾 Сохранить Gmail»</b>.",
            "Готово! Теперь при входящих письмах NoiraLimai мгновенно пришлет уведомление со сниппетом в диалог на ПК и вам в Telegram."
        )

        # FAQ & Security Card
        faq_card = QFrame()
        faq_card.setStyleSheet("""
            QFrame {
                background-color: #0e0d18;
                border: 1px dashed #2d2642;
                border-radius: 9px;
            }
        """)
        fv = QVBoxLayout(faq_card)
        fv.setContentsMargins(14, 10, 14, 10)
        fv.setSpacing(6)

        ftitle = QLabel("🔒 Безопасность и частые вопросы (FAQ):")
        ftitle.setStyleSheet("color: #38bdf8; font-size: 12px; font-weight: 700; background: transparent;")
        fv.addWidget(ftitle)

        faq_text = QLabel(
            "• <b>Помечаются ли письма прочитанными?</b> — Нет! Заголовки и текст проверяются в безопасном режиме <code>RFC822.PEEK</code>, поэтому в вашем телефоне или веб-версии письма остаются непрочитанными.<br>"
            "• <b>Куда приходят уведомления?</b> — В диалог NoiraLimai со звуковым сигналом и в ваш Telegram юзеру-хозяину бота (указанному в настройках интеграции).<br>"
            "• <b>Ошибка AUTHENTICATIONFAILED?</b> — Проверьте правильность email и убедитесь, что скопировали все 16 букв пароля приложения, а не основной пароль от учетной записи Google."
        )
        faq_text.setWordWrap(True)
        faq_text.setStyleSheet("color: #94a3b8; font-size: 11px; line-height: 1.45; background: transparent;")
        fv.addWidget(faq_text)
        content_vbox.addWidget(faq_card)

        scroll.setWidget(scroll_widget)
        layout.addWidget(scroll, 1)

        # Bottom Action Bar
        btn_bar = QHBoxLayout()
        btn_bar.setSpacing(10)

        open_web_btn = QPushButton("🌐 Открыть Google App Passwords")
        open_web_btn.setCursor(Qt.PointingHandCursor)
        open_web_btn.setFixedHeight(36)
        open_web_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #be123c, stop:1 #e11d48);
                border: 1px solid #f43f5e;
                border-radius: 8px;
                color: #ffffff;
                font-size: 12px;
                font-weight: 700;
                padding: 0 16px;
            }
            QPushButton:hover {
                background: #be123c;
                border: 1px solid #fda4af;
            }
        """)
        open_web_btn.clicked.connect(self._open_google_link)
        btn_bar.addWidget(open_web_btn)

        copy_link_btn = QPushButton("📋 Скопировать ссылку")
        copy_link_btn.setCursor(Qt.PointingHandCursor)
        copy_link_btn.setFixedHeight(36)
        copy_link_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(56, 189, 248, 0.12);
                border: 1px solid #38bdf8;
                border-radius: 8px;
                color: #38bdf8;
                font-size: 12px;
                font-weight: 700;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: #38bdf8;
                color: #0b0b0e;
            }
        """)
        copy_link_btn.clicked.connect(self._copy_link)
        btn_bar.addWidget(copy_link_btn)

        btn_bar.addStretch()

        ok_btn = QPushButton("✓ Закрыть инструкцию")
        ok_btn.setCursor(Qt.PointingHandCursor)
        ok_btn.setFixedHeight(36)
        ok_btn.setStyleSheet("""
            QPushButton {
                background-color: #1a1a2a;
                border: 1px solid #32324e;
                border-radius: 8px;
                color: #cbd5e1;
                font-size: 12px;
                font-weight: 700;
                padding: 0 18px;
            }
            QPushButton:hover {
                background-color: #27273f;
                color: #ffffff;
                border: 1px solid #4f4f7a;
            }
        """)
        ok_btn.clicked.connect(self.accept)
        btn_bar.addWidget(ok_btn)

        layout.addLayout(btn_bar)

    def _open_google_link(self):
        webbrowser.open("https://myaccount.google.com/apppasswords")

    def _copy_link(self):
        QApplication.clipboard().setText("https://myaccount.google.com/apppasswords")


class DiscordInstructionDialog(QDialog):
    """
    Интерактивное модальное окно с пошаговой инструкцией по созданию Discord-бота:
    - Создание приложения в Discord Developer Portal
    - Получение Bot Token
    - Включение Privileged Gateway Intents (Message Content Intent)
    - Добавление бота на сервер через OAuth2 URL Generator
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Инструкция по подключению Discord-бота к NoiraLimai")
        self.setFixedSize(740, 680)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        main_frame = QFrame(self)
        main_frame.setObjectName("MainDialog")
        main_frame.setStyleSheet("""
            QFrame#MainDialog {
                background-color: #0b0b14;
                border: 1.5px solid #2d1e3e;
                border-radius: 14px;
            }
        """)
        root.addWidget(main_frame)
        layout = QVBoxLayout(main_frame)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        # Header
        header = QHBoxLayout()
        header.setSpacing(12)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(render_svg_pixmap(SVG_DISCORD, "#5865f2", 26))
        header.addWidget(icon_lbl)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Инструкция по подключению Discord-бота к NoiraLimai")
        title.setStyleSheet("color: #ffffff; font-size: 16px; font-weight: 700; background: transparent;")
        sub = QLabel("Пошаговое создание бота с музыкой, стримингом экрана и командами")
        sub.setStyleSheet("color: #94a3b8; font-size: 11px; background: transparent;")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        header.addLayout(title_box)
        header.addStretch()

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(30, 30)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: #1a1a28;
                border: 1px solid #2d2d42;
                border-radius: 15px;
                color: #94a3b8;
                font-size: 13px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #ef4444;
                border-color: #ef4444;
                color: #ffffff;
            }
        """)
        close_btn.clicked.connect(self.reject)
        header.addWidget(close_btn)
        layout.addLayout(header)

        # Scroll Area for steps
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("""
            QScrollArea {
                background: transparent;
                border: none;
            }
            QScrollBar:vertical {
                background: #10101a;
                width: 8px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical {
                background: #33334d;
                border-radius: 4px;
                min-height: 25px;
            }
            QScrollBar::handle:vertical:hover {
                background: #5865f2;
            }
        """)

        content = QWidget()
        content.setStyleSheet("background: transparent;")
        c_layout = QVBoxLayout(content)
        c_layout.setContentsMargins(0, 0, 10, 0)
        c_layout.setSpacing(10)

        # Шаг 1
        c_layout.addWidget(self._build_step_card(
            step_num="ШАГ 1",
            title="Откройте портал разработчиков Discord",
            desc="Войдите в свою учетную запись Discord на портале разработчиков приложений. Все боты создаются бесплатно.",
            badge="PORTAL",
            color="#5865f2"
        ))

        # Action links row
        links_box = QHBoxLayout()
        links_box.setSpacing(10)
        open_btn = QPushButton("🌐 Открыть Discord Developer Portal")
        open_btn.setCursor(Qt.PointingHandCursor)
        open_btn.setFixedHeight(32)
        open_btn.setStyleSheet("""
            QPushButton {
                background-color: #5865f2;
                border: none;
                border-radius: 6px;
                color: #ffffff;
                font-size: 11px;
                font-weight: 700;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: #4752c4;
            }
        """)
        open_btn.clicked.connect(self._open_discord_portal)
        links_box.addWidget(open_btn)

        copy_btn = QPushButton("📋 Скопировать ссылку")
        copy_btn.setCursor(Qt.PointingHandCursor)
        copy_btn.setFixedHeight(32)
        copy_btn.setStyleSheet("""
            QPushButton {
                background-color: #1a1a2e;
                border: 1px solid #32324d;
                border-radius: 6px;
                color: #cbd5e1;
                font-size: 11px;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: #27273f;
                color: #ffffff;
            }
        """)
        copy_btn.clicked.connect(self._copy_portal_link)
        links_box.addWidget(copy_btn)
        links_box.addStretch()
        c_layout.addLayout(links_box)

        # Шаг 2
        c_layout.addWidget(self._build_step_card(
            step_num="ШАГ 2",
            title="Создайте новое приложение (New Application)",
            desc="В правом верхнем углу нажмите синюю кнопку <b>«New Application»</b>. Введите имя помощницы (например, <b>NoiraLimai</b>), примите условия использования и нажмите <b>«Create»</b>.",
            badge="APPLICATION",
            color="#38bdf8"
        ))

        # Шаг 3
        c_layout.addWidget(self._build_step_card(
            step_num="ШАГ 3",
            title="Вкладка «Bot» и получение токена (Bot Token)",
            desc="В левой колонке перейдите в раздел <b>«Bot»</b>. Под аватаркой бота нажмите кнопку <b>«Reset Token»</b>, подтвердите действие и нажмите <b>«Copy»</b>. Скопированный ключ — это токен управления вашим ботом.",
            badge="TOKEN",
            color="#ec4899"
        ))

        # Шаг 4
        c_layout.addWidget(self._build_step_card(
            step_num="ШАГ 4",
            title="Включите Privileged Gateway Intents (Обязательно!)",
            desc="На той же вкладке <b>«Bot»</b> прокрутите страницу вниз до блока <b>«Privileged Gateway Intents»</b>.<br>"
                 "Включите 3 переключателя:<br>"
                 "• <b>PRESENCE INTENT</b> (статус онлайн)<br>"
                 "• <b>SERVER MEMBERS INTENT</b> (список участников)<br>"
                 "• <b>MESSAGE CONTENT INTENT</b> (чтение команд <code>!play</code>, <code>!screen</code> и др.)<br>"
                 "Нажмите зеленую кнопку <b>«Save Changes»</b> внизу страницы.",
            badge="ВАЖНО (INTENTS)",
            color="#f59e0b"
        ))

        # Шаг 5
        c_layout.addWidget(self._build_step_card(
            step_num="ШАГ 5",
            title="Добавьте бота на ваш Discord-сервер (OAuth2)",
            desc="В левом меню откройте <b>«OAuth2» → «URL Generator»</b>:<br>"
                 "1. В поле <b>Scopes</b> отметьте галочки: <code>bot</code> и <code>applications.commands</code>.<br>"
                 "2. В появившемся блоке <b>Bot Permissions</b> отметьте: <code>Administrator</code> (или <i>Send Messages, Attach Files, Connect, Speak</i>).<br>"
                 "3. Скопируйте ссылку в самом низу страницы (GENERATED URL), откройте в браузере и выберите ваш сервер Discord.",
            badge="INVITE",
            color="#8b5cf6"
        ))

        # Шаг 6
        c_layout.addWidget(self._build_step_card(
            step_num="ШАГ 6",
            title="Вставьте токен в NoiraLimai и нажмите «Запустить бота»",
            desc="Вставьте скопированный токен в поле ниже, включите галочку <b>«Включить интеграцию»</b> и нажмите кнопку <b>«▶️ Запустить бота»</b>. Бот сразу появится на вашем сервере онлайн!",
            badge="ГОТОВО",
            color="#22c55e"
        ))

        # FAQ Card
        faq_frame = QFrame()
        faq_frame.setStyleSheet("""
            QFrame {
                background-color: #0e0e1a;
                border: 1px solid #1f1f33;
                border-radius: 8px;
                padding: 12px 14px;
            }
        """)
        f_layout = QVBoxLayout(faq_frame)
        f_layout.setContentsMargins(10, 8, 10, 8)
        f_layout.setSpacing(6)

        faq_title = QLabel("🔒 Безопасность и возможности:")
        faq_title.setStyleSheet("color: #38bdf8; font-size: 12px; font-weight: 700;")
        f_layout.addWidget(faq_title)

        faq_text = QLabel(
            "• <b>Трансляция экрана:</b> бот умеет делать мгновенные снимки экрана (<code>!screen</code>), записывать клипы (<code>!clip 5</code>) и запускать живой веб-стрим (<code>!livestream</code>). Все работает в фоновом режиме, не отвлекая вас от игр (CS2).<br>"
            "• <b>Музыка в войсе:</b> поддерживает треки и стримы из YouTube, SoundCloud, веб-радио и прямые ссылки (<code>!play</code>, <code>!pause</code>, <code>!skip</code>, <code>!volume</code>).<br>"
            "• <b>Безопасность:</b> токен бота хранится локально на вашем ПК в зашифрованном виде и никогда не передается третьим лицам."
        )
        faq_text.setWordWrap(True)
        faq_text.setStyleSheet("color: #94a3b8; font-size: 11px; line-height: 1.4;")
        f_layout.addWidget(faq_text)
        c_layout.addWidget(faq_frame)

        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

        # Bottom Button Bar
        btn_bar = QHBoxLayout()
        btn_bar.addStretch()
        ok_btn = QPushButton("Понятно, закрыть")
        ok_btn.setFixedSize(160, 36)
        ok_btn.setCursor(Qt.PointingHandCursor)
        ok_btn.setStyleSheet("""
            QPushButton {
                background-color: #1a1a2e;
                border: 1px solid #3b3b5c;
                border-radius: 8px;
                color: #e2e8f0;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #27273f;
                color: #ffffff;
                border: 1px solid #4f4f7a;
            }
        """)
        ok_btn.clicked.connect(self.accept)
        btn_bar.addWidget(ok_btn)
        layout.addLayout(btn_bar)

    def _build_step_card(self, step_num: str, title: str, desc: str, badge: str, color: str) -> QFrame:
        card = QFrame()
        card.setStyleSheet("""
            QFrame {
                background-color: #121220;
                border: 1px solid #232338;
                border-radius: 8px;
                padding: 10px 14px;
            }
        """)
        l = QVBoxLayout(card)
        l.setContentsMargins(12, 10, 12, 10)
        l.setSpacing(4)

        top_row = QHBoxLayout()
        num_lbl = QLabel(f"<b>{step_num}:</b> {title}")
        num_lbl.setStyleSheet(f"color: #ffffff; font-size: 12px; font-weight: 700;")
        top_row.addWidget(num_lbl)
        top_row.addStretch()

        b_lbl = QLabel(badge)
        b_lbl.setStyleSheet(f"""
            background-color: rgba(255, 255, 255, 0.05);
            border: 1px solid {color};
            border-radius: 4px;
            color: {color};
            font-size: 9px;
            font-weight: 800;
            padding: 2px 6px;
        """)
        top_row.addWidget(b_lbl)
        l.addLayout(top_row)

        desc_lbl = QLabel(desc)
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px; line-height: 1.4;")
        l.addWidget(desc_lbl)

        return card

    def _open_discord_portal(self):
        webbrowser.open("https://discord.com/developers/applications")

    def _copy_portal_link(self):
        QApplication.clipboard().setText("https://discord.com/developers/applications")


class DiscordCommandsDialog(QDialog):
    """
    Модальное окно со справочником команд Discord-бота NoiraLimai.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Справочник команд Discord-бота NoiraLimai")
        self.setFixedSize(700, 620)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        main_frame = QFrame(self)
        main_frame.setObjectName("MainDialog")
        main_frame.setStyleSheet("""
            QFrame#MainDialog {
                background-color: #0b0b14;
                border: 1.5px solid #2d1e3e;
                border-radius: 14px;
            }
        """)
        root.addWidget(main_frame)
        layout = QVBoxLayout(main_frame)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        # Header
        header = QHBoxLayout()
        header.setSpacing(12)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(render_svg_pixmap(SVG_DISCORD, "#5865f2", 26))
        header.addWidget(icon_lbl)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Список команд Discord-бота NoiraLimai")
        title.setStyleSheet("color: #ffffff; font-size: 16px; font-weight: 700; background: transparent;")
        sub = QLabel("Команды для управления музыкой, трансляции экрана и системных действий")
        sub.setStyleSheet("color: #94a3b8; font-size: 11px; background: transparent;")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        header.addLayout(title_box)
        header.addStretch()

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(30, 30)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: #1a1a28;
                border: 1px solid #2d2d42;
                border-radius: 15px;
                color: #94a3b8;
                font-size: 13px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #ef4444;
                border-color: #ef4444;
                color: #ffffff;
            }
        """)
        close_btn.clicked.connect(self.reject)
        header.addWidget(close_btn)
        layout.addLayout(header)

        # Scroll
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        content = QWidget()
        content.setStyleSheet("background: transparent;")
        c_layout = QVBoxLayout(content)
        c_layout.setContentsMargins(0, 0, 10, 0)
        c_layout.setSpacing(12)

        # 0. Безопасность и Авторизация
        c_layout.addWidget(self._build_category_box("🔒 Безопасность и Защита мастер-паролем", [
            ("!auth <пароль> / <пароль в ЛС>", "Подтвердить доступ к ПК мастер-паролем (как в Telegram)"),
            ("!lock / !logout", "Заблокировать сессию и отозвать доступ к управлению ПК"),
            ("!authstatus / !whoami", "Проверить текущий статус авторизации пользователя"),
            ("!authlist", "Посмотреть список авторизованных Discord-пользователей"),
            ("!authrevoke <ID/@юзер>", "Отозвать доступ у конкретного пользователя")
        ], color="#f43f5e"))

        # 1. Музыка
        c_layout.addWidget(self._build_category_box("🎵 Музыка в голосовом канале (Для всех)", [
            ("!play <название/ссылка>", "Включить музыку из YouTube, SoundCloud, радио или по ссылке"),
            ("!pause / !resume", "Приостановить или возобновить воспроизведение"),
            ("!skip", "Пропустить текущий трек и включить следующий из очереди"),
            ("!stop", "Остановить воспроизведение и полностью очистить очередь"),
            ("!queue", "Посмотреть список следующих треков в очереди"),
            ("!nowplaying", "Информация о текущей песне и авторе"),
            ("!volume <0-100>", "Установить громкость воспроизведения бота"),
            ("!cpl <название> / !create playlist", "Создать плейлист (названия треков вводятся в чат)"),
            ("!spl / !save playlist", "Сохранить созданный плейлист после ввода треков"),
            ("!pl <название> / !playlist", "Включить сохраненный плейлист в голосовом канале"),
            ("!pls / !playlists", "Посмотреть список всех доступных плейлистов"),
            ("!join / !leave", "Подключить или отключить бота от голосового канала")
        ], color="#38bdf8"))

        # 2. Экран и Стриминг
        c_layout.addWidget(self._build_category_box("🖥️ Трансляция экрана и Клипы (🔒 Владелец)", [
            ("!screen", "🔒 Мгновенный снимок экрана хоста (CS2, рабочий стол) в высоком качестве"),
            ("!clip [3-15]", "🔒 Записать короткий видеоклип экрана в MP4 и отправить в чат"),
            ("!livestream", "🔒 Запустить сервер живой веб-трансляции экрана (30 кадров/сек)"),
            ("!stopstream", "🔒 Остановить сервер живой веб-трансляции экрана"),
            ("!watch [интервал]", "🔒 Непрерывный мониторинг экрана в чате каждые N секунд"),
            ("!unwatch", "🔒 Остановить режим непрерывного мониторинга экрана")
        ], color="#a855f7"))

        # 3. Состояние ПК и ИИ
        c_layout.addWidget(self._build_category_box("⚙️ Состояние ПК и Управление (🔒 Владелец)", [
            ("!status", "🔒 Показать процессор (CPU), видеокарту (GPU), память и активную игру"),
            ("!chat <вопрос>", "🔒 Задать вопрос искусственному интеллекту помощницы NoiraLimai"),
            ("!say <текст>", "🔒 Произнести текст вслух через колонки компьютера (TTS)"),
            ("!help", "Показать подробную справку по командам бота в Discord")
        ], color="#22c55e"))

        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

        # Bottom
        btn_bar = QHBoxLayout()
        btn_bar.addStretch()
        ok_btn = QPushButton("Закрыть")
        ok_btn.setFixedSize(140, 36)
        ok_btn.setCursor(Qt.PointingHandCursor)
        ok_btn.setStyleSheet("""
            QPushButton {
                background-color: #1a1a2e;
                border: 1px solid #3b3b5c;
                border-radius: 8px;
                color: #e2e8f0;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #27273f;
                color: #ffffff;
            }
        """)
        ok_btn.clicked.connect(self.accept)
        btn_bar.addWidget(ok_btn)
        layout.addLayout(btn_bar)

    def _build_category_box(self, title: str, commands_list: list, color: str) -> QFrame:
        frame = QFrame()
        frame.setStyleSheet("""
            QFrame {
                background-color: #121220;
                border: 1px solid #232338;
                border-radius: 8px;
                padding: 10px 14px;
            }
        """)
        l = QVBoxLayout(frame)
        l.setContentsMargins(12, 10, 12, 10)
        l.setSpacing(6)

        t_lbl = QLabel(title)
        t_lbl.setStyleSheet(f"color: {color}; font-size: 13px; font-weight: 700;")
        l.addWidget(t_lbl)

        for cmd, desc in commands_list:
            row = QHBoxLayout()
            row.setSpacing(8)
            cmd_lbl = QLabel(cmd)
            cmd_lbl.setStyleSheet("color: #ffffff; font-family: Consolas, monospace; font-size: 11px; font-weight: 600; background-color: #1a1a28; border-radius: 4px; padding: 2px 6px;")
            desc_lbl = QLabel(desc)
            desc_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
            desc_lbl.setWordWrap(True)
            row.addWidget(cmd_lbl)
            row.addWidget(desc_lbl, 1)
            l.addLayout(row)

        return frame


class BotActivityLogViewerDialog(QDialog):
    """
    Модальное окно для полноразмерного просмотра истории действий и логов бота
    (Discord или Telegram) с поиском, фильтрацией по категориям и копированием.
    """
    def __init__(self, bot_title: str, bot_type: str, service: Any, parent=None):
        super().__init__(parent)
        self.bot_title = bot_title
        self.bot_type = bot_type.lower()
        self.service = service
        self._current_cat = "all"
        self._search_text = ""
        self.setWindowTitle(f"Журнал действий — {bot_title}")
        self.resize(780, 560)
        self.setStyleSheet("""
            QDialog {
                background-color: #0b0c14;
                color: #e2e8f0;
            }
        """)
        self._build_ui()
        self._refresh_list()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        # Header
        hdr = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        t_lbl = QLabel(f"📋 Полный журнал: {self.bot_title}")
        t_lbl.setStyleSheet("color: #ffffff; font-size: 17px; font-weight: 700;")
        sub_lbl = QLabel("История последних действий, вызовов команд, подключений и системных событий бота")
        sub_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
        title_box.addWidget(t_lbl)
        title_box.addWidget(sub_lbl)
        hdr.addLayout(title_box)
        hdr.addStretch()

        refresh_btn = QPushButton("↺ Обновить")
        refresh_btn.setCursor(Qt.PointingHandCursor)
        refresh_btn.setFixedHeight(28)
        refresh_btn.setStyleSheet("""
            QPushButton {
                background-color: #171828;
                border: 1px solid #2d2e48;
                border-radius: 6px;
                color: #cbd5e1;
                font-size: 11px;
                padding: 0 12px;
            }
            QPushButton:hover {
                background-color: #24263e;
                color: #ffffff;
            }
        """)
        refresh_btn.clicked.connect(self._refresh_list)
        hdr.addWidget(refresh_btn)
        layout.addLayout(hdr)

        # Filter and Search bar
        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(10)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("🔍 Поиск по названию, пользователю или параметрам...")
        self.search_input.setFixedHeight(32)
        self.search_input.setStyleSheet("""
            QLineEdit {
                background-color: #121324;
                border: 1px solid #282c50;
                border-radius: 6px;
                color: #ffffff;
                padding: 0 10px;
                font-size: 12px;
            }
            QLineEdit:focus {
                border: 1px solid #7c3aed;
            }
        """)
        self.search_input.textChanged.connect(self._on_search_changed)
        filter_bar.addWidget(self.search_input, 1)

        # Categories
        cat_pills = [("Все", "all")]
        if self.bot_type == "discord":
            cat_pills.extend([("🎵 Музыка", "music"), ("🎙️ Войс", "voice"), ("⚡ Команды", "command"), ("🔗 Приложение", "bridge"), ("🔐 Доступ", "auth"), ("⚙️ Система", "system")])
        else:
            cat_pills.extend([("⚡ Команды", "command"), ("⚙️ Система", "system"), ("🔐 Доступ", "auth"), ("🔗 Приложение", "bridge"), ("📁 Файлы", "file")])

        self.cat_btns = {}
        for c_lbl, c_val in cat_pills:
            b = QPushButton(c_lbl)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(30)
            self._style_cat_btn(b, active=(c_val == "all"))
            b.clicked.connect(lambda ch, v=c_val: self._on_cat_selected(v))
            self.cat_btns[c_val] = b
            filter_bar.addWidget(b)

        layout.addLayout(filter_bar)

        # Scroll area for items
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("""
            QScrollArea {
                background-color: #0c0d18;
                border: 1px solid #1e2038;
                border-radius: 8px;
            }
        """)
        self.list_container = QWidget()
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setContentsMargins(12, 12, 12, 12)
        self.list_layout.setSpacing(6)
        self.list_layout.addStretch()
        self.scroll.setWidget(self.list_container)
        layout.addWidget(self.scroll, 1)

        # Bottom Bar
        btm = QHBoxLayout()
        btm.setSpacing(10)

        open_file_btn = QPushButton("📂 Открыть лог на диске")
        open_file_btn.setCursor(Qt.PointingHandCursor)
        open_file_btn.setFixedHeight(32)
        open_file_btn.setStyleSheet("""
            QPushButton {
                background-color: #171828;
                border: 1px solid #2d2e48;
                border-radius: 6px;
                color: #cbd5e1;
                font-size: 12px;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: #24263e;
                color: #ffffff;
            }
        """)
        open_file_btn.clicked.connect(self._open_file_on_disk)
        btm.addWidget(open_file_btn)

        copy_btn = QPushButton("📋 Скопировать журнал")
        copy_btn.setCursor(Qt.PointingHandCursor)
        copy_btn.setFixedHeight(32)
        copy_btn.setStyleSheet("""
            QPushButton {
                background-color: #171828;
                border: 1px solid #2d2e48;
                border-radius: 6px;
                color: #cbd5e1;
                font-size: 12px;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: #24263e;
                color: #ffffff;
            }
        """)
        copy_btn.clicked.connect(self._copy_all_to_clipboard)
        btm.addWidget(copy_btn)

        clear_btn = QPushButton("🗑️ Очистить")
        clear_btn.setCursor(Qt.PointingHandCursor)
        clear_btn.setFixedHeight(32)
        clear_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(239, 68, 68, 0.12);
                border: 1px solid rgba(239, 68, 68, 0.3);
                border-radius: 6px;
                color: #f87171;
                font-size: 12px;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: rgba(239, 68, 68, 0.25);
                color: #ffffff;
            }
        """)
        clear_btn.clicked.connect(self._clear_log)
        btm.addWidget(clear_btn)

        btm.addStretch()

        close_btn = QPushButton("Закрыть")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setFixedSize(120, 32)
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: #7c3aed;
                border: 1px solid #8b5cf6;
                border-radius: 6px;
                color: #ffffff;
                font-size: 12px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #6d28d9;
            }
        """)
        close_btn.clicked.connect(self.accept)
        btm.addWidget(close_btn)

        layout.addLayout(btm)

    def _style_cat_btn(self, btn: QPushButton, active: bool):
        if active:
            btn.setStyleSheet("""
                QPushButton {
                    background-color: #7c3aed;
                    border: 1px solid #8b5cf6;
                    border-radius: 6px;
                    color: #ffffff;
                    font-size: 11px;
                    font-weight: 700;
                    padding: 0 10px;
                }
            """)
        else:
            btn.setStyleSheet("""
                QPushButton {
                    background-color: #121324;
                    border: 1px solid #232746;
                    border-radius: 6px;
                    color: #94a3b8;
                    font-size: 11px;
                    padding: 0 10px;
                }
                QPushButton:hover {
                    background-color: #1a1c35;
                    color: #ffffff;
                }
            """)

    def _on_cat_selected(self, cat: str):
        self._current_cat = cat
        for c, b in self.cat_btns.items():
            self._style_cat_btn(b, active=(c == cat))
        self._refresh_list()

    def _on_search_changed(self, text: str):
        self._search_text = text.strip().lower()
        self._refresh_list()

    def _refresh_list(self):
        while self.list_layout.count() > 1:
            item = self.list_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        events = []
        if hasattr(self.service, "get_activity_log"):
            events = self.service.get_activity_log(limit=100, category=self._current_cat)

        if self._search_text:
            filtered = []
            for ev in events:
                haystack = f"{ev.get('title', '')} {ev.get('details', '')} {ev.get('user', '')} {ev.get('server', '')} {ev.get('channel', '')}".lower()
                if self._search_text in haystack:
                    filtered.append(ev)
            events = filtered

        if not events:
            lbl = QLabel("(Журнал пуст или нет событий, подходящих под фильтр)")
            lbl.setStyleSheet("color: #64748b; font-style: italic; font-size: 12px; padding: 20px 0; text-align: center;")
            lbl.setAlignment(Qt.AlignCenter)
            self.list_layout.insertWidget(0, lbl)
            return

        for ev in events:
            card = self._build_event_card(ev)
            self.list_layout.insertWidget(self.list_layout.count() - 1, card)

    def _build_event_card(self, ev: Dict[str, Any]) -> QFrame:
        card = QFrame()
        card.setStyleSheet("""
            QFrame {
                background-color: #101120;
                border: 1px solid #1e2038;
                border-radius: 6px;
            }
            QFrame:hover {
                border: 1px solid #3b3d68;
                background-color: #141628;
            }
        """)
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(10, 8, 10, 8)
        c_lay.setSpacing(4)

        top_r = QHBoxLayout()
        top_r.setSpacing(8)

        # Time
        time_lbl = QLabel(f"[{ev.get('time', ev.get('datetime', '')[:8])}]")
        time_lbl.setStyleSheet("color: #6b7280; font-family: monospace; font-size: 11px;")
        top_r.addWidget(time_lbl)

        # Category Badge
        cat = ev.get("category", "info").lower()
        cat_colors = {
            "music": ("#a855f7", "rgba(168, 85, 247, 0.15)", "🎵 Музыка"),
            "voice": ("#38bdf8", "rgba(56, 189, 248, 0.15)", "🎙️ Войс"),
            "command": ("#34d399", "rgba(52, 211, 153, 0.15)", "⚡ Команда"),
            "bridge": ("#fbbf24", "rgba(251, 191, 36, 0.15)", "🔗 Приложение"),
            "auth": ("#f472b6", "rgba(244, 114, 182, 0.15)", "🔐 Безопасность"),
            "system": ("#818cf8", "rgba(129, 140, 248, 0.15)", "⚙️ Система"),
            "file": ("#2dd4bf", "rgba(45, 212, 191, 0.15)", "📁 Файл"),
        }
        fg, bg, label = cat_colors.get(cat, ("#94a3b8", "rgba(148, 163, 184, 0.15)", cat.upper()))
        cat_badge = QLabel(label)
        cat_badge.setStyleSheet(f"color: {fg}; background-color: {bg}; border-radius: 4px; padding: 1px 6px; font-size: 10px; font-weight: 600;")
        top_r.addWidget(cat_badge)

        # Title
        t_text = ev.get("title", "")
        title_lbl = QLabel(t_text)
        title_lbl.setStyleSheet("color: #ffffff; font-size: 12px; font-weight: 600;")
        top_r.addWidget(title_lbl, 1)

        # Status
        status = ev.get("status", "success")
        st_icon = "✅" if status == "success" else ("ℹ️" if status == "info" else ("⚠️" if status == "warning" else "❌"))
        st_lbl = QLabel(st_icon)
        top_r.addWidget(st_lbl)

        c_lay.addLayout(top_r)

        # Details row
        det_parts = []
        if ev.get("details"):
            det_parts.append(ev.get("details"))
        if ev.get("user"):
            det_parts.append(f"👤 {ev.get('user')}")
        if ev.get("server"):
            det_parts.append(f"🌐 {ev.get('server')}")
        if ev.get("channel"):
            det_parts.append(f"#{ev.get('channel')}")

        if det_parts:
            det_lbl = QLabel(" • ".join(det_parts))
            det_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
            det_lbl.setWordWrap(True)
            c_lay.addWidget(det_lbl)

        return card

    def _open_file_on_disk(self):
        if hasattr(self.service, "get_activity_log_path"):
            p = self.service.get_activity_log_path()
            if p and Path(p).exists():
                try:
                    os.startfile(str(p))
                except Exception as e:
                    print(f"Ошибка открытия файла: {e}")

    def _copy_all_to_clipboard(self):
        if hasattr(self.service, "get_activity_log_path"):
            p = self.service.get_activity_log_path()
            if p and Path(p).exists():
                try:
                    txt = Path(p).read_text(encoding="utf-8")
                    QApplication.clipboard().setText(txt)
                except Exception:
                    pass

    def _clear_log(self):
        if hasattr(self.service, "clear_activity_log"):
            self.service.clear_activity_log()
            self._refresh_list()


class JumpSlider(QSlider):
    """
    Горизонтальный слайдер громкости с мгновенным переходом
    к координате клика и плавным отслеживанием перетаскивания.
    """
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            pos_x = int(event.position().x() if hasattr(event, "position") else event.x())
            val = QStyle.sliderValueFromPosition(
                self.minimum(),
                self.maximum(),
                pos_x,
                self.width()
            )
            self.setValue(val)
        super().mousePressEvent(event)


class IntegrationsMainView(QWidget):
    """
    Экран управления подключениями аккаунтов (меню «Интеграции»).
    Встраивается в stacked_widget главного окна MainWindow.
    """
    back_to_chat_requested = Signal()
    toast_requested = Signal(str, str, str)  # title, message, icon_svg
    settings_saved = Signal()
    new_email_received = Signal(object)
    manual_check_report = Signal(str)
    gemini_status_changed = Signal(str, str)  # (state, detail)

    def showEvent(self, event: QtGui.QShowEvent):
        super().showEvent(event)
        try:
            self.mgr.reload()
            self._load_values()
        except Exception:
            pass

    def __init__(self, integrations_mgr: Optional[IntegrationsManager] = None, parent=None):
        super().__init__(parent)
        self.mgr = integrations_mgr or global_integrations_mgr
        self._build_ui()
        self._load_values()

        self._bot_poll_timer = QTimer(self)
        self._bot_poll_timer.setInterval(1000)
        self._bot_poll_timer.timeout.connect(self._on_bot_poll_tick)
        self._bot_poll_timer.start()

    def _on_bot_poll_tick(self):
        if self.isVisible():
            self._update_tg_bot_status()
            self._update_tg_bot_log_display()
            self._update_discord_status_display()
            self._update_discord_log_display()

    def _build_ui(self):
        self.setObjectName("IntegrationsMainContainer")
        self.setStyleSheet("""
            #IntegrationsMainContainer {
                background-color: #0A0B10;
            }
        """)

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(32, 20, 32, 20)
        root_layout.setSpacing(14)

        # ---------------------------------------------------------------------
        # 1. Верхняя панель (Header): Заголовок + Кнопка «← В диалог»
        # ---------------------------------------------------------------------
        top_bar = QHBoxLayout()
        top_bar.setSpacing(12)

        header_vbox = QVBoxLayout()
        header_vbox.setSpacing(3)

        self.title_label = QLabel("Интеграции и аккаунты")
        self.title_label.setStyleSheet("color: #FFFFFF; font-size: 20px; font-weight: 700; letter-spacing: 0.3px;")
        header_vbox.addWidget(self.title_label)

        self.subtitle_label = QLabel("Подключение внешних сервисов и аккаунтов для автономных действий NoiraLimai")
        self.subtitle_label.setStyleSheet("color: #94A3B8; font-size: 12px;")
        header_vbox.addWidget(self.subtitle_label)

        top_bar.addLayout(header_vbox)
        top_bar.addStretch()

        self.back_btn = QPushButton("  ← В диалог")
        self.back_btn.setObjectName("IntegrationsBackBtn")
        self.back_btn.setCursor(Qt.PointingHandCursor)
        self.back_btn.setFixedHeight(36)
        self.back_btn.setStyleSheet("""
            #IntegrationsBackBtn {
                background-color: #191C29;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 8px;
                color: #E5E7EB;
                font-size: 12px;
                font-weight: 600;
                padding: 0 16px;
            }
            #IntegrationsBackBtn:hover {
                background-color: #212536;
                border: 1px solid #7C3AED;
                color: #FFFFFF;
            }
            #IntegrationsBackBtn:pressed {
                background-color: #1C1F2E;
            }
        """)
        self.back_btn.clicked.connect(self.back_to_chat_requested.emit)
        top_bar.addWidget(self.back_btn)

        root_layout.addLayout(top_bar)

        # ---------------------------------------------------------------------
        # 2. Скроллируемая область с 3 карточками интеграций
        # ---------------------------------------------------------------------
        self.scroll_area = SmoothScrollArea()
        self.scroll_area.setObjectName("IntegrationsScrollArea")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setAlignment(Qt.AlignHCenter)
        self.scroll_area.setFrameShape(QFrame.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll_area.setStyleSheet("""
            #IntegrationsScrollArea {
                background: transparent;
                border: none;
            }
            QScrollBar:horizontal {
                height: 0px;
                background: transparent;
                border: none;
            }
            QScrollBar:vertical {
                border: none;
                background: transparent;
                width: 6px;
                margin: 0px;
            }
            QScrollBar::handle:vertical {
                background: #262A3D;
                min-height: 24px;
                border-radius: 3px;
            }
            QScrollBar::handle:vertical:hover {
                background: #7C3AED;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                border: none;
                background: none;
                height: 0px;
            }
        """)

        cards_container = QWidget()
        cards_container.setObjectName("CardsContainer")
        cards_container.setMaximumWidth(1180)
        cards_container.setStyleSheet("#CardsContainer { background: transparent; }")

        cards_layout = QVBoxLayout(cards_container)
        cards_layout.setContentsMargins(0, 4, 8, 8)
        cards_layout.setSpacing(16)

        # =====================================================================
        # КАРТОЧКА 1: Личный Telegram-аккаунт
        # =====================================================================
        self.card_tg_user = self._build_card_frame()
        card1_layout = QVBoxLayout(self.card_tg_user)
        card1_layout.setContentsMargins(20, 18, 20, 18)
        card1_layout.setSpacing(12)

        # Header 1
        h1 = QHBoxLayout()
        icon1 = QLabel()
        icon1.setPixmap(render_svg_pixmap(SVG_TG_USER, "#38bdf8", 22))
        icon1.setStyleSheet("background: transparent; border: none;")
        h1.addWidget(icon1)

        t1_box = QVBoxLayout()
        t1_box.setSpacing(2)
        lbl1_title = QLabel("1. Личный Telegram-аккаунт")
        lbl1_title.setStyleSheet("color: #ffffff; font-size: 15px; font-weight: 700; background: transparent;")
        lbl1_sub = QLabel("Отправка сообщений и важных уведомлений контактам от вашего лица")
        lbl1_sub.setStyleSheet("color: #94a3b8; font-size: 11px; background: transparent;")
        t1_box.addWidget(lbl1_title)
        t1_box.addWidget(lbl1_sub)
        h1.addLayout(t1_box)
        h1.addStretch()

        self.tg_badge = QLabel("🔒 НЕ АВТОРИЗОВАН")
        self.tg_badge.setStyleSheet("""
            background-color: rgba(245, 158, 11, 0.12);
            border: 1px solid #f59e0b;
            border-radius: 6px;
            color: #fbbf24;
            font-size: 10px;
            font-weight: 800;
            letter-spacing: 0.6px;
            padding: 3px 10px;
        """)
        h1.addWidget(self.tg_badge)
        card1_layout.addLayout(h1)

        # Info Box 1
        desc1 = QLabel(
            "ℹ️ <b>Назначение:</b> После интеграции NoiraLimai в ваш Telegram-аккаунт, "
            "она сможет передавать вашим контактам сообщения и напоминания прямо из диалога приложения."
        )
        desc1.setWordWrap(True)
        desc1.setStyleSheet("""
            background-color: #161624;
            border: 1px solid #232338;
            border-radius: 8px;
            color: #cbd5e1;
            font-size: 12px;
            line-height: 1.4;
            padding: 10px 14px;
        """)
        card1_layout.addWidget(desc1)

        # Controls 1 - Номер телефона владельца
        phone_vbox = QVBoxLayout()
        phone_vbox.setSpacing(4)
        phone_lbl = QLabel("Номер телефона владельца:")
        phone_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600;")
        phone_vbox.addWidget(phone_lbl)

        self.tg_phone_input = QLineEdit()
        self.tg_phone_input.setPlaceholderText("+7 (999) 000-00-00")
        self.tg_phone_input.setFixedHeight(38)
        self.tg_phone_input.setStyleSheet(self._input_style())
        phone_vbox.addWidget(self.tg_phone_input)

        card1_layout.addLayout(phone_vbox)

        # Controls 1 - Row 2 (Кнопка настройки авторизации)
        row2 = QHBoxLayout()
        row2.setSpacing(12)

        self.tg_user_auth_btn = QPushButton("⚙️ Настроить авторизацию Telethon")
        self.tg_user_auth_btn.setCursor(Qt.PointingHandCursor)
        self.tg_user_auth_btn.setFixedHeight(38)
        self.tg_user_auth_btn.setStyleSheet(self._secondary_btn_style())
        self.tg_user_auth_btn.clicked.connect(self._on_tg_user_auth_clicked)
        row2.addWidget(self.tg_user_auth_btn, 1)

        card1_layout.addLayout(row2)

        # Checkbox 1
        self.tg_user_chk = QCheckBox("Разрешить NoiraLimai отправлять сообщения контактам от моего лица")
        self.tg_user_chk.setStyleSheet(self._checkbox_style())
        card1_layout.addWidget(self.tg_user_chk)

        cards_layout.addWidget(self.card_tg_user)

        # =====================================================================
        # КАРТОЧКА 2: Telegram-аккаунт-бот (Управление ПК)
        # =====================================================================
        self.card_tg_bot = self._build_card_frame()
        card2_layout = QVBoxLayout(self.card_tg_bot)
        card2_layout.setContentsMargins(20, 18, 20, 18)
        card2_layout.setSpacing(12)

        # Header 2
        h2 = QHBoxLayout()
        icon2 = QLabel()
        icon2.setPixmap(render_svg_pixmap(SVG_TG_BOT, "#c084fc", 22))
        icon2.setStyleSheet("background: transparent; border: none;")
        h2.addWidget(icon2)

        t2_box = QVBoxLayout()
        t2_box.setSpacing(2)
        lbl2_title = QLabel("2. Telegram-аккаунт-бот (Управление ПК)")
        lbl2_title.setStyleSheet("color: #ffffff; font-size: 15px; font-weight: 700; background: transparent;")
        lbl2_sub = QLabel("Удаленный контроль ПК через отдельный (второй) Telegram-аккаунт со смартфона (30+ команд)")
        lbl2_sub.setStyleSheet("color: #94a3b8; font-size: 11px; background: transparent;")
        t2_box.addWidget(lbl2_title)
        t2_box.addWidget(lbl2_sub)
        h2.addLayout(t2_box)
        h2.addStretch()

        self.tg_bot_badge = QLabel("⚪ ОСТАНОВЛЕН")
        self.tg_bot_badge.setStyleSheet("""
            background-color: rgba(100, 116, 139, 0.15);
            border: 1px solid #64748b;
            border-radius: 6px;
            color: #94a3b8;
            font-size: 10px;
            font-weight: 800;
            letter-spacing: 0.6px;
            padding: 3px 10px;
        """)
        h2.addWidget(self.tg_bot_badge)
        card2_layout.addLayout(h2)

        # Info Box 2 (Требование 2-го аккаунта)
        desc2 = QLabel(
            "ℹ️ <b>Назначение и 2-й аккаунт:</b> Бот запускается на вашем ПК от лица <b>второго (отдельного) аккаунта Telegram</b>. "
            "Со своего личного Telegram-аккаунта со смартфона вы отправляете команды этому боту (<code>Скриншот</code>, <code>Статус ПК</code>, "
            "<code>Открой Chrome</code> / <code>Закрой Discord</code>, <code>Выключи ПК</code>). "
            "Для безопасности доступ к управлению подтверждается мастер-паролем."
        )
        desc2.setWordWrap(True)
        desc2.setStyleSheet("""
            background-color: #161624;
            border: 1px solid #232338;
            border-radius: 8px;
            color: #cbd5e1;
            font-size: 12px;
            line-height: 1.4;
            padding: 10px 14px;
        """)
        card2_layout.addWidget(desc2)

        # ── Строка авторизации ВТОРОГО аккаунта Telegram (Бот) ───────────────
        bot_acc_frame = QFrame()
        bot_acc_frame.setStyleSheet("""
            QFrame {
                background-color: #12101e;
                border: 1px solid #251c3d;
                border-radius: 8px;
            }
        """)
        bot_acc_layout = QHBoxLayout(bot_acc_frame)
        bot_acc_layout.setContentsMargins(12, 8, 12, 8)
        bot_acc_layout.setSpacing(10)

        bot_acc_title = QLabel("🤖 Второй Telegram-аккаунт бота:")
        bot_acc_title.setStyleSheet("color: #cbd5e1; font-size: 11px; font-weight: 600; border: none; background: transparent;")
        bot_acc_layout.addWidget(bot_acc_title)

        self.bot_account_status_btn = QPushButton("⚪ Привязать второй аккаунт Telegram")
        self.bot_account_status_btn.setCursor(Qt.PointingHandCursor)
        self.bot_account_status_btn.setFixedHeight(30)
        self.bot_account_status_btn.setStyleSheet(self._secondary_btn_style())
        self.bot_account_status_btn.clicked.connect(self._on_bot_auth_clicked)
        bot_acc_layout.addWidget(self.bot_account_status_btn)

        self.bot_console_auth_btn = QPushButton("🖥️ Консоль входа")
        self.bot_console_auth_btn.setCursor(Qt.PointingHandCursor)
        self.bot_console_auth_btn.setFixedHeight(30)
        self.bot_console_auth_btn.setStyleSheet(self._ghost_btn_style())
        self.bot_console_auth_btn.setToolTip("Запустить интерактивную консоль Windows для авторизации второго номера")
        self.bot_console_auth_btn.clicked.connect(self._on_bot_console_auth_clicked)
        bot_acc_layout.addWidget(self.bot_console_auth_btn)

        self.bot_reset_auth_btn = QPushButton("🗑️ Сбросить аккаунт")
        self.bot_reset_auth_btn.setCursor(Qt.PointingHandCursor)
        self.bot_reset_auth_btn.setFixedHeight(30)
        self.bot_reset_auth_btn.setStyleSheet(self._danger_btn_style())
        self.bot_reset_auth_btn.setToolTip("Удалить сессию бота и отвязать аккаунт")
        self.bot_reset_auth_btn.clicked.connect(self._on_bot_reset_auth_clicked)
        bot_acc_layout.addWidget(self.bot_reset_auth_btn)

        bot_acc_layout.addStretch()
        card2_layout.addWidget(bot_acc_frame)

        # Main Action Buttons Row
        btn_row2 = QHBoxLayout()
        btn_row2.setSpacing(10)

        self.tg_bot_toggle_btn = QPushButton("▶️ Запустить бота")
        self.tg_bot_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.tg_bot_toggle_btn.setFixedHeight(36)
        self.tg_bot_toggle_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #059669, stop:1 #10b981);
                border: 1px solid #34d399;
                border-radius: 8px;
                color: #ffffff;
                font-size: 12px;
                font-weight: 700;
                padding: 0 16px;
            }
            QPushButton:hover {
                background: #047857;
                border: 1px solid #6ee7b7;
            }
        """)
        self.tg_bot_toggle_btn.clicked.connect(self._on_toggle_tg_bot_clicked)
        btn_row2.addWidget(self.tg_bot_toggle_btn)

        self.tg_bot_status_btn = QPushButton("🔄 Проверить статус")
        self.tg_bot_status_btn.setCursor(Qt.PointingHandCursor)
        self.tg_bot_status_btn.setFixedHeight(36)
        self.tg_bot_status_btn.setStyleSheet(self._secondary_btn_style())
        self.tg_bot_status_btn.clicked.connect(self._on_refresh_tg_bot_status)
        btn_row2.addWidget(self.tg_bot_status_btn)

        self.tg_bot_commands_btn = QPushButton("📖 Каталог команд (30+)")
        self.tg_bot_commands_btn.setCursor(Qt.PointingHandCursor)
        self.tg_bot_commands_btn.setFixedHeight(36)
        self.tg_bot_commands_btn.setStyleSheet(self._ghost_btn_style())
        self.tg_bot_commands_btn.clicked.connect(self._on_tg_bot_commands_clicked)
        btn_row2.addWidget(self.tg_bot_commands_btn)

        self.tg_bot_grant_btn = QPushButton("⚡ Разрешить доступ к ПК")
        self.tg_bot_grant_btn.setCursor(Qt.PointingHandCursor)
        self.tg_bot_grant_btn.setFixedHeight(36)
        self.tg_bot_grant_btn.setStyleSheet(self._purple_btn_style())
        self.tg_bot_grant_btn.setToolTip("Мгновенно подтвердить входящий запрос на управление ПК из Telegram без ввода пароля в чат")
        self.tg_bot_grant_btn.clicked.connect(self._on_grant_access_clicked)
        btn_row2.addWidget(self.tg_bot_grant_btn)

        self.tg_bot_console_btn = QPushButton("💻 Консоль ввода")
        self.tg_bot_console_btn.setCursor(Qt.PointingHandCursor)
        self.tg_bot_console_btn.setFixedHeight(36)
        self.tg_bot_console_btn.setStyleSheet(self._secondary_btn_style())
        self.tg_bot_console_btn.setToolTip("Открыть консольное окно для безопасного ввода мастер-пароля прямо на ПК")
        self.tg_bot_console_btn.clicked.connect(self._on_open_password_console_clicked)
        btn_row2.addWidget(self.tg_bot_console_btn)

        btn_row2.addStretch()
        card2_layout.addLayout(btn_row2)

        # Security & Password Row
        sec_frame = QFrame()
        sec_frame.setStyleSheet("""
            QFrame {
                background-color: #141422;
                border: 1px solid #24243a;
                border-radius: 8px;
            }
        """)
        sec_layout = QVBoxLayout(sec_frame)
        sec_layout.setContentsMargins(12, 10, 12, 10)
        sec_layout.setSpacing(8)

        pw_row = QHBoxLayout()
        pw_row.setSpacing(10)

        pw_title = QLabel("🔑 Мастер-пароль подтверждения доступа:")
        pw_title.setStyleSheet("color: #cbd5e1; font-size: 11px; font-weight: 600; border: none; background: transparent;")
        pw_row.addWidget(pw_title)

        self.pw_badge = HoverPasswordBadge(global_tg_bot_service.get_master_password())
        pw_row.addWidget(self.pw_badge)

        self.edit_pw_btn = QPushButton("✏️ Изменить")
        self.edit_pw_btn.setCursor(Qt.PointingHandCursor)
        self.edit_pw_btn.setFixedHeight(28)
        self.edit_pw_btn.setStyleSheet(self._ghost_btn_style())
        self.edit_pw_btn.clicked.connect(self._on_edit_master_password)
        pw_row.addWidget(self.edit_pw_btn)

        self.reset_pw_btn = QPushButton("🗑️ Сбросить")
        self.reset_pw_btn.setCursor(Qt.PointingHandCursor)
        self.reset_pw_btn.setFixedHeight(28)
        self.reset_pw_btn.setStyleSheet(self._danger_btn_style())
        self.reset_pw_btn.setToolTip("Сбросить мастер-пароль бота")
        self.reset_pw_btn.clicked.connect(self._on_reset_master_password)
        pw_row.addWidget(self.reset_pw_btn)

        self.copy_pw_btn = QPushButton("📋 Копировать")
        self.copy_pw_btn.setCursor(Qt.PointingHandCursor)
        self.copy_pw_btn.setFixedHeight(28)
        self.copy_pw_btn.setStyleSheet(self._ghost_btn_style())
        self.copy_pw_btn.clicked.connect(self._on_copy_master_password)
        pw_row.addWidget(self.copy_pw_btn)

        self.revoke_auth_btn = QPushButton("🔒 Сбросить доступ")
        self.revoke_auth_btn.setCursor(Qt.PointingHandCursor)
        self.revoke_auth_btn.setFixedHeight(28)
        self.revoke_auth_btn.setStyleSheet(self._secondary_btn_style())
        self.revoke_auth_btn.setToolTip("Отозвать доступ со всех Telegram-аккаунтов. При следующем обращении бот потребует ввести мастер-пароль.")
        self.revoke_auth_btn.clicked.connect(self._on_revoke_telegram_sessions)
        pw_row.addWidget(self.revoke_auth_btn)
        pw_row.addStretch()
        sec_layout.addLayout(pw_row)

        pw_hint = QLabel("(Наведите на пароль, чтобы увидеть. Для безопасности в группах пишите пароль боту в ЛС или подтверждайте на ПК)")
        pw_hint.setWordWrap(True)
        pw_hint.setStyleSheet("color: #64748b; font-size: 11px; border: none; background: transparent; padding-top: 2px;")
        sec_layout.addWidget(pw_hint)

        card2_layout.addWidget(sec_frame)

        # Checkboxes for Autostart
        chk_box = QHBoxLayout()
        chk_box.setSpacing(20)

        self.tg_bot_autostart_app_chk = QCheckBox("Запускать бота автоматически при запуске NoiraLimai")
        self.tg_bot_autostart_app_chk.setStyleSheet(self._checkbox_style())
        chk_box.addWidget(self.tg_bot_autostart_app_chk)

        self.tg_bot_autostart_win_chk = QCheckBox("Включить в автозагрузку Windows (запуск в фоне при включении ПК)")
        self.tg_bot_autostart_win_chk.setStyleSheet(self._checkbox_style())
        self.tg_bot_autostart_win_chk.toggled.connect(self._on_win_autostart_toggled)
        chk_box.addWidget(self.tg_bot_autostart_win_chk)

        chk_box.addStretch()
        card2_layout.addLayout(chk_box)

        # Live Commands Log Frame (DialogBridge)
        log_frame = QFrame()
        log_frame.setStyleSheet("""
            QFrame {
                background-color: #10101c;
                border: 1px solid #1f1f32;
                border-radius: 8px;
            }
        """)
        log_box = QVBoxLayout(log_frame)
        log_box.setContentsMargins(12, 10, 12, 10)
        log_box.setSpacing(8)

        log_hdr = QHBoxLayout()
        log_title = QLabel("📜 Журнал недавних команд из Telegram (DialogBridge):")
        log_title.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700; border: none; background: transparent;")
        log_hdr.addWidget(log_title)
        log_hdr.addStretch()

        refresh_log_btn = QPushButton("↺ Обновить")
        refresh_log_btn.setCursor(Qt.PointingHandCursor)
        refresh_log_btn.setFixedHeight(24)
        refresh_log_btn.setStyleSheet(self._ghost_btn_style())
        refresh_log_btn.clicked.connect(lambda: self._update_tg_bot_log_display(force=True))
        log_hdr.addWidget(refresh_log_btn)

        view_tg_log_btn = QPushButton("🔍 Полный журнал")
        view_tg_log_btn.setCursor(Qt.PointingHandCursor)
        view_tg_log_btn.setFixedHeight(24)
        view_tg_log_btn.setStyleSheet(self._ghost_btn_style())
        view_tg_log_btn.clicked.connect(self._on_view_full_tg_log)
        log_hdr.addWidget(view_tg_log_btn)

        open_tg_log_btn = QPushButton("📂 Файл лога")
        open_tg_log_btn.setCursor(Qt.PointingHandCursor)
        open_tg_log_btn.setFixedHeight(24)
        open_tg_log_btn.setStyleSheet(self._ghost_btn_style())
        open_tg_log_btn.clicked.connect(self._on_open_tg_log_file)
        log_hdr.addWidget(open_tg_log_btn)

        clear_log_btn = QPushButton("🗑️ Очистить")
        clear_log_btn.setCursor(Qt.PointingHandCursor)
        clear_log_btn.setFixedHeight(24)
        clear_log_btn.setStyleSheet(self._ghost_btn_style())
        clear_log_btn.clicked.connect(self._on_clear_tg_bot_log)
        log_hdr.addWidget(clear_log_btn)
        log_box.addLayout(log_hdr)

        self.tg_bot_log_container = QWidget()
        self.tg_bot_log_layout = QVBoxLayout(self.tg_bot_log_container)
        self.tg_bot_log_layout.setContentsMargins(0, 0, 0, 0)
        self.tg_bot_log_layout.setSpacing(4)
        log_box.addWidget(self.tg_bot_log_container)

        card2_layout.addWidget(log_frame)

        cards_layout.addWidget(self.card_tg_bot)

        # =====================================================================
        # КАРТОЧКА 3: Почта Gmail
        # =====================================================================
        self.card_gmail = self._build_card_frame()
        card3_layout = QVBoxLayout(self.card_gmail)
        card3_layout.setContentsMargins(20, 18, 20, 18)
        card3_layout.setSpacing(12)

        # Header 3
        h3 = QHBoxLayout()
        icon3 = QLabel()
        icon3.setPixmap(render_svg_pixmap(SVG_GMAIL, "#f43f5e", 22))
        icon3.setStyleSheet("background: transparent; border: none;")
        h3.addWidget(icon3)

        t3_box = QVBoxLayout()
        t3_box.setSpacing(2)
        lbl3_title = QLabel("3. Почта Gmail")
        lbl3_title.setStyleSheet("color: #ffffff; font-size: 15px; font-weight: 700; background: transparent;")
        lbl3_sub = QLabel("Мониторинг входящей почты, уведомления в диалог NoiraLimai и Telegram юзеру-хозяину")
        lbl3_sub.setStyleSheet("color: #94a3b8; font-size: 11px; background: transparent;")
        t3_box.addWidget(lbl3_title)
        t3_box.addWidget(lbl3_sub)
        h3.addLayout(t3_box)
        h3.addStretch()

        self.gmail_badge = QLabel("⚪ НЕ НАСТРОЕНО")
        self.gmail_badge.setStyleSheet("""
            background-color: rgba(100, 116, 139, 0.15);
            border: 1px solid #64748b;
            border-radius: 6px;
            color: #94a3b8;
            font-size: 10px;
            font-weight: 800;
            letter-spacing: 0.6px;
            padding: 3px 10px;
        """)
        h3.addWidget(self.gmail_badge)
        card3_layout.addLayout(h3)

        # Instruction Box 3
        inst_box = QFrame()
        inst_box.setStyleSheet("""
            QFrame {
                background-color: #12101e;
                border: 1px solid #2a1f3d;
                border-radius: 10px;
            }
        """)
        inst_layout = QVBoxLayout(inst_box)
        inst_layout.setContentsMargins(14, 12, 14, 12)
        inst_layout.setSpacing(10)

        inst_hdr = QHBoxLayout()
        inst_hdr_title = QLabel("📋 Пошаговая инструкция подключения Gmail к NoiraLimai:")
        inst_hdr_title.setStyleSheet("color: #ffffff; font-size: 13px; font-weight: 700; background: transparent; border: none;")
        inst_hdr.addWidget(inst_hdr_title)
        inst_hdr.addStretch()

        self.gmail_full_guide_btn = QPushButton("📖 Полная инструкция и FAQ")
        self.gmail_full_guide_btn.setCursor(Qt.PointingHandCursor)
        self.gmail_full_guide_btn.setFixedHeight(28)
        self.gmail_full_guide_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(244, 63, 94, 0.15);
                border: 1px solid #f43f5e;
                border-radius: 6px;
                color: #fb7185;
                font-size: 11px;
                font-weight: 700;
                padding: 0 12px;
            }
            QPushButton:hover {
                background-color: #f43f5e;
                color: #ffffff;
            }
        """)
        self.gmail_full_guide_btn.clicked.connect(self._on_gmail_instructions_clicked)
        inst_hdr.addWidget(self.gmail_full_guide_btn)
        inst_layout.addLayout(inst_hdr)

        # 4 Steps row
        steps_grid = QHBoxLayout()
        steps_grid.setSpacing(10)

        def make_step_card(step_num: str, title: str, text: str):
            c = QFrame()
            c.setStyleSheet("""
                QFrame {
                    background-color: #0b0a13;
                    border: 1px solid #1f1a2e;
                    border-radius: 7px;
                }
            """)
            cv = QVBoxLayout(c)
            cv.setContentsMargins(10, 8, 10, 8)
            cv.setSpacing(4)

            badge_lbl = QLabel(f"ШАГ {step_num}")
            badge_lbl.setStyleSheet("color: #fb7185; font-size: 9px; font-weight: 800; background: transparent; border: none;")
            t_lbl = QLabel(title)
            t_lbl.setStyleSheet("color: #f1f5f9; font-size: 11px; font-weight: 700; background: transparent; border: none;")
            d_lbl = QLabel(text)
            d_lbl.setWordWrap(True)
            d_lbl.setStyleSheet("color: #94a3b8; font-size: 10px; line-height: 1.35; background: transparent; border: none;")

            cv.addWidget(badge_lbl)
            cv.addWidget(t_lbl)
            cv.addWidget(d_lbl)
            cv.addStretch()
            return c

        s1 = make_step_card("1", "Включите 2FA в Google", "В myaccount.google.com/security включите 2-этапную защиту.")
        s2 = make_step_card("2", "Пароль приложения", "В myaccount.google.com/apppasswords создайте пароль для «NoiraLimai».")
        s3 = make_step_card("3", "Вставьте 16 букв", "Скопируйте 16-значный код и вставьте в поле пароля ниже вместе с email.")
        s4 = make_step_card("4", "Проверьте связь", "Нажмите «Проверить подключение», включите галочку и сохраните.")

        steps_grid.addWidget(s1, 1)
        steps_grid.addWidget(s2, 1)
        steps_grid.addWidget(s3, 1)
        steps_grid.addWidget(s4, 1)
        inst_layout.addLayout(steps_grid)

        # Quick Links Row
        links_row = QHBoxLayout()
        links_row.setSpacing(10)

        link_note = QLabel("🔑 Ссылка генератора паролей: <code>myaccount.google.com/apppasswords</code>")
        link_note.setTextFormat(Qt.RichText)
        link_note.setStyleSheet("color: #cbd5e1; font-size: 11px; background: transparent; border: none;")
        links_row.addWidget(link_note)
        links_row.addStretch()

        open_link_btn = QPushButton("🌐 Открыть в браузере")
        open_link_btn.setCursor(Qt.PointingHandCursor)
        open_link_btn.setFixedHeight(26)
        open_link_btn.setStyleSheet("""
            QPushButton {
                background-color: #181528;
                border: 1px solid #362852;
                border-radius: 5px;
                color: #c084fc;
                font-size: 11px;
                font-weight: 600;
                padding: 0 10px;
            }
            QPushButton:hover {
                background-color: #3b1d5c;
                border: 1px solid #a855f7;
                color: #ffffff;
            }
        """)
        open_link_btn.clicked.connect(lambda: webbrowser.open("https://myaccount.google.com/apppasswords"))
        links_row.addWidget(open_link_btn)

        copy_link_btn = QPushButton("📋 Скопировать ссылку")
        copy_link_btn.setCursor(Qt.PointingHandCursor)
        copy_link_btn.setFixedHeight(26)
        copy_link_btn.setStyleSheet("""
            QPushButton {
                background-color: #181528;
                border: 1px solid #362852;
                border-radius: 5px;
                color: #38bdf8;
                font-size: 11px;
                font-weight: 600;
                padding: 0 10px;
            }
            QPushButton:hover {
                background-color: #0c3350;
                border: 1px solid #38bdf8;
                color: #ffffff;
            }
        """)
        copy_link_btn.clicked.connect(self._copy_gmail_passwords_link)
        links_row.addWidget(copy_link_btn)

        inst_layout.addLayout(links_row)
        card3_layout.addWidget(inst_box)

        # Controls 3 (Строка 1: Почта, Пароль, Интервал)
        row3 = QHBoxLayout()
        row3.setSpacing(12)

        email_vbox = QVBoxLayout()
        email_vbox.setSpacing(4)
        email_lbl = QLabel("Gmail адрес:")
        email_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600;")
        email_vbox.addWidget(email_lbl)

        self.gmail_input = QLineEdit()
        self.gmail_input.setPlaceholderText("username@gmail.com")
        self.gmail_input.setFixedHeight(38)
        self.gmail_input.setStyleSheet(self._input_style())
        email_vbox.addWidget(self.gmail_input)
        row3.addLayout(email_vbox, 2)

        pass_vbox = QVBoxLayout()
        pass_vbox.setSpacing(4)
        pass_lbl = QLabel("Пароль приложения (App Password):")
        pass_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600;")
        pass_vbox.addWidget(pass_lbl)

        pass_input_row = QHBoxLayout()
        pass_input_row.setSpacing(6)
        self.gmail_pass_input = QLineEdit()
        self.gmail_pass_input.setPlaceholderText("xxxx xxxx xxxx xxxx")
        self.gmail_pass_input.setEchoMode(QLineEdit.Password)
        self.gmail_pass_input.setFixedHeight(38)
        self.gmail_pass_input.setStyleSheet(self._input_style())
        pass_input_row.addWidget(self.gmail_pass_input, 1)

        self.toggle_gmail_pass_btn = QPushButton("👁️")
        self.toggle_gmail_pass_btn.setFixedSize(38, 38)
        self.toggle_gmail_pass_btn.setCursor(Qt.PointingHandCursor)
        self.toggle_gmail_pass_btn.setStyleSheet(self._eye_btn_style())
        self.toggle_gmail_pass_btn.clicked.connect(self._toggle_gmail_pass_visibility)
        pass_input_row.addWidget(self.toggle_gmail_pass_btn)
        pass_vbox.addLayout(pass_input_row)
        row3.addLayout(pass_vbox, 2)

        interval_vbox = QVBoxLayout()
        interval_vbox.setSpacing(4)
        interval_lbl = QLabel("Интервал проверки:")
        interval_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600;")
        interval_vbox.addWidget(interval_lbl)

        self.gmail_interval_combo = QComboBox()
        self.gmail_interval_combo.setFixedHeight(38)
        self.gmail_interval_combo.addItems([
            "Каждую 1 минуту (быстрый мониторинг)",
            "Каждые 2 минуты (рекомендуется)",
            "Каждые 5 минут",
            "Каждые 15 минут",
            "Каждые 30 минут",
            "Каждый час"
        ])
        self.gmail_interval_combo.setStyleSheet(self._combo_style())
        interval_vbox.addWidget(self.gmail_interval_combo)
        row3.addLayout(interval_vbox, 2)

        card3_layout.addLayout(row3)

        # Controls 3 (Строка 2: Юзер-хозяин Telegram для уведомлений)
        owner_row = QHBoxLayout()
        owner_row.setSpacing(12)

        owner_vbox = QVBoxLayout()
        owner_vbox.setSpacing(4)
        owner_lbl = QLabel("Telegram юзера-хозяина бота для уведомлений:")
        owner_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px; font-weight: 600;")
        owner_vbox.addWidget(owner_lbl)

        self.gmail_tg_owner_input = QLineEdit()
        self.gmail_tg_owner_input.setPlaceholderText("@username или Telegram Chat ID")
        self.gmail_tg_owner_input.setFixedHeight(38)
        self.gmail_tg_owner_input.setStyleSheet(self._input_style())
        owner_vbox.addWidget(self.gmail_tg_owner_input)
        owner_row.addLayout(owner_vbox, 2)

        owner_hint_vbox = QVBoxLayout()
        owner_hint_vbox.setSpacing(4)
        owner_hint_lbl = QLabel("Канал отправки Telegram:")
        owner_hint_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600;")
        owner_hint_vbox.addWidget(owner_hint_lbl)

        self.gmail_tg_channel_info = QLabel("🤖 Через Telegram-бота NoiraLimai (@noiralimai)")
        self.gmail_tg_channel_info.setFixedHeight(38)
        self.gmail_tg_channel_info.setStyleSheet("""
            background-color: #0d0d17;
            border: 1px solid #1f1f32;
            border-radius: 8px;
            color: #a78bfa;
            font-size: 12px;
            font-weight: 600;
            padding-left: 12px;
        """)
        owner_hint_vbox.addWidget(self.gmail_tg_channel_info)
        owner_row.addLayout(owner_hint_vbox, 2)
        card3_layout.addLayout(owner_row)

        # Buttons row 3
        btn_row3 = QHBoxLayout()
        btn_row3.setSpacing(10)

        self.verify_gmail_btn = QPushButton("✉️ Проверить подключение")
        self.verify_gmail_btn.setCursor(Qt.PointingHandCursor)
        self.verify_gmail_btn.setFixedHeight(36)
        self.verify_gmail_btn.setStyleSheet(self._secondary_btn_style())
        self.verify_gmail_btn.clicked.connect(self._on_verify_gmail_clicked)
        btn_row3.addWidget(self.verify_gmail_btn)

        self.check_gmail_now_btn = QPushButton("📨 Проверить почту сейчас")
        self.check_gmail_now_btn.setCursor(Qt.PointingHandCursor)
        self.check_gmail_now_btn.setFixedHeight(36)
        self.check_gmail_now_btn.setStyleSheet(self._secondary_btn_style())
        self.check_gmail_now_btn.clicked.connect(self._on_check_gmail_now_clicked)
        btn_row3.addWidget(self.check_gmail_now_btn)

        self.save_gmail_btn = QPushButton("💾 Сохранить Gmail")
        self.save_gmail_btn.setCursor(Qt.PointingHandCursor)
        self.save_gmail_btn.setFixedHeight(36)
        self.save_gmail_btn.setStyleSheet(self._primary_btn_style())
        self.save_gmail_btn.clicked.connect(self._on_save_gmail_clicked)
        btn_row3.addWidget(self.save_gmail_btn)

        self.gmail_instructions_btn = QPushButton("📖 Инструкция")
        self.gmail_instructions_btn.setCursor(Qt.PointingHandCursor)
        self.gmail_instructions_btn.setFixedHeight(36)
        self.gmail_instructions_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(244, 63, 94, 0.12);
                border: 1px solid #f43f5e;
                border-radius: 8px;
                color: #fb7185;
                font-size: 12px;
                font-weight: 700;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: #f43f5e;
                color: #ffffff;
            }
        """)
        self.gmail_instructions_btn.clicked.connect(self._on_gmail_instructions_clicked)
        btn_row3.addWidget(self.gmail_instructions_btn)

        btn_row3.addStretch()
        card3_layout.addLayout(btn_row3)

        # Checkboxes row 3
        chk_layout3 = QVBoxLayout()
        chk_layout3.setSpacing(8)

        self.gmail_chk = QCheckBox("Включить фоновый мониторинг новых писем Gmail")
        self.gmail_chk.setStyleSheet(self._checkbox_style())
        chk_layout3.addWidget(self.gmail_chk)

        sub_chk_row = QHBoxLayout()
        sub_chk_row.setSpacing(20)

        self.gmail_notify_dialog_chk = QCheckBox("Уведомлять в диалог NoiraLimai на ПК")
        self.gmail_notify_dialog_chk.setChecked(True)
        self.gmail_notify_dialog_chk.setStyleSheet(self._checkbox_style())
        sub_chk_row.addWidget(self.gmail_notify_dialog_chk)

        self.gmail_notify_tg_chk = QCheckBox("Уведомлять в Telegram юзеру-хозяину бота")
        self.gmail_notify_tg_chk.setChecked(True)
        self.gmail_notify_tg_chk.setStyleSheet(self._checkbox_style())
        sub_chk_row.addWidget(self.gmail_notify_tg_chk)

        self.gmail_sound_chk = QCheckBox("Звуковое оповещение")
        self.gmail_sound_chk.setChecked(True)
        self.gmail_sound_chk.setStyleSheet(self._checkbox_style())
        sub_chk_row.addWidget(self.gmail_sound_chk)

        sub_chk_row.addStretch()
        chk_layout3.addLayout(sub_chk_row)
        card3_layout.addLayout(chk_layout3)

        cards_layout.addWidget(self.card_gmail)

        # =====================================================================
        # КАРТОЧКА 4: Discord (Бот, Музыка, Стрим экрана)
        # =====================================================================
        self.card_discord = self._build_card_frame()
        card4_layout = QVBoxLayout(self.card_discord)
        card4_layout.setContentsMargins(20, 18, 20, 18)
        card4_layout.setSpacing(12)

        # Header 4
        h4 = QHBoxLayout()
        icon4 = QLabel()
        icon4.setPixmap(render_svg_pixmap(SVG_DISCORD, "#5865f2", 22))
        icon4.setStyleSheet("background: transparent; border: none;")
        h4.addWidget(icon4)

        t4_box = QVBoxLayout()
        t4_box.setSpacing(2)
        lbl4_title = QLabel("4. Discord-бот (Музыка, Стрим экрана, Команды)")
        lbl4_title.setStyleSheet("color: #ffffff; font-size: 15px; font-weight: 700; background: transparent;")
        lbl4_sub = QLabel("Автономный бот для голосовых каналов (плеер), бесшумного захвата экрана и удаленного контроля ПК")
        lbl4_sub.setStyleSheet("color: #94a3b8; font-size: 11px; background: transparent;")
        t4_box.addWidget(lbl4_title)
        t4_box.addWidget(lbl4_sub)
        h4.addLayout(t4_box)
        h4.addStretch()

        self.discord_badge = QLabel("⚪ ОСТАНОВЛЕН")
        self.discord_badge.setStyleSheet("""
            background-color: rgba(100, 116, 139, 0.15);
            border: 1px solid #64748b;
            border-radius: 6px;
            color: #94a3b8;
            font-size: 10px;
            font-weight: 800;
            letter-spacing: 0.6px;
            padding: 3px 10px;
        """)
        h4.addWidget(self.discord_badge)
        card4_layout.addLayout(h4)

        # Info Box 4
        desc4 = QLabel(
            "ℹ️ <b>Возможности Discord-бота NoiraLimai:</b><br>"
            "• <b>Музыка в Voice-каналах:</b> <code>!play [название/url]</code>, <code>!pause</code>, <code>!resume</code>, <code>!skip</code>, <code>!queue</code>, <code>!volume</code> (YouTube, SoundCloud, Web-потоки).<br>"
            "• <b>Трансляция и скриншоты экрана:</b> <code>!screen</code> (мгновенный снимок монитора/игры CS2), <code>!clip [сек]</code> (фоновая запись видео в MP4), <code>!livestream</code> (онлайн MJPEG-вебстрим на 30 FPS).<br>"
            "• <b>Статус и диалог:</b> <code>!status</code> (загрузка CPU/RAM/GPU, активное окно), <code>!chat [вопрос]</code> (ответ ИИ NoiraLimai), <code>!say [текст]</code> (озвучка голосом на ПК)."
        )
        desc4.setTextFormat(Qt.RichText)
        desc4.setWordWrap(True)
        desc4.setStyleSheet("""
            background-color: #121324;
            border: 1px solid #232746;
            border-radius: 8px;
            color: #cbd5e1;
            font-size: 12px;
            line-height: 1.45;
            padding: 10px 14px;
        """)
        card4_layout.addWidget(desc4)

        # Инструкция шагов подключения Discord
        inst_box_dc = QFrame()
        inst_box_dc.setStyleSheet("""
            QFrame {
                background-color: #0f101d;
                border: 1px solid #282c50;
                border-radius: 8px;
            }
        """)
        inst_layout_dc = QVBoxLayout(inst_box_dc)
        inst_layout_dc.setContentsMargins(14, 12, 14, 12)
        inst_layout_dc.setSpacing(10)

        inst_h_dc = QHBoxLayout()
        inst_h_icon_dc = QLabel("📖")
        inst_h_icon_dc.setStyleSheet("font-size: 13px; background: transparent; border: none;")
        inst_h_dc.addWidget(inst_h_icon_dc)

        inst_h_t_dc = QLabel("ПОШАГОВАЯ ИНСТРУКЦИЯ ПОДКЛЮЧЕНИЯ DISCORD-БОТА:")
        inst_h_t_dc.setStyleSheet("color: #818cf8; font-size: 11px; font-weight: 800; letter-spacing: 0.5px; background: transparent; border: none;")
        inst_h_dc.addWidget(inst_h_t_dc)
        inst_h_dc.addStretch()

        open_full_inst_dc_btn = QPushButton("📑 Полная инструкция и FAQ")
        open_full_inst_dc_btn.setCursor(Qt.PointingHandCursor)
        open_full_inst_dc_btn.setFixedHeight(24)
        open_full_inst_dc_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(99, 102, 241, 0.15);
                border: 1px solid #6366f1;
                border-radius: 4px;
                color: #a5b4fc;
                font-size: 10px;
                font-weight: 700;
                padding: 0 10px;
            }
            QPushButton:hover {
                background-color: #6366f1;
                color: #ffffff;
            }
        """)
        open_full_inst_dc_btn.clicked.connect(self._on_discord_instruction_clicked)
        inst_h_dc.addWidget(open_full_inst_dc_btn)
        inst_layout_dc.addLayout(inst_h_dc)

        # 4 шага в карточках
        steps_grid_dc = QHBoxLayout()
        steps_grid_dc.setSpacing(10)

        def make_dc_step_card(step_num: str, title: str, text: str):
            c = QFrame()
            c.setStyleSheet("""
                QFrame {
                    background-color: #0c0d17;
                    border: 1px solid #1f223f;
                    border-radius: 7px;
                }
            """)
            cv = QVBoxLayout(c)
            cv.setContentsMargins(10, 8, 10, 8)
            cv.setSpacing(4)

            badge_lbl = QLabel(f"ШАГ {step_num}")
            badge_lbl.setStyleSheet("color: #818cf8; font-size: 9px; font-weight: 800; background: transparent; border: none;")
            t_lbl = QLabel(title)
            t_lbl.setStyleSheet("color: #f1f5f9; font-size: 11px; font-weight: 700; background: transparent; border: none;")
            d_lbl = QLabel(text)
            d_lbl.setWordWrap(True)
            d_lbl.setStyleSheet("color: #94a3b8; font-size: 10px; line-height: 1.35; background: transparent; border: none;")

            cv.addWidget(badge_lbl)
            cv.addWidget(t_lbl)
            cv.addWidget(d_lbl)
            cv.addStretch()
            return c

        dc_s1 = make_dc_step_card("1", "Создайте Bot Application", "На discord.com/developers/applications создайте приложение и перейдите во вкладку Bot.")
        dc_s2 = make_dc_step_card("2", "Включите Intents", "В секции «Privileged Gateway Intents» включите галочку «Message Content Intent».")
        dc_s3 = make_dc_step_card("3", "Скопируйте Token", "Нажмите «Reset Token», скопируйте секретный токен и вставьте в поле токена ниже.")
        dc_s4 = make_dc_step_card("4", "Пригласите бота", "В OAuth2 -> URL Generator выберите bot + Administrator и откройте ссылку в браузере.")

        steps_grid_dc.addWidget(dc_s1, 1)
        steps_grid_dc.addWidget(dc_s2, 1)
        steps_grid_dc.addWidget(dc_s3, 1)
        steps_grid_dc.addWidget(dc_s4, 1)
        inst_layout_dc.addLayout(steps_grid_dc)

        # Quick Links Row
        links_row_dc = QHBoxLayout()
        links_row_dc.setSpacing(10)

        link_note_dc = QLabel("🌐 Портал разработчиков: <code>discord.com/developers/applications</code>")
        link_note_dc.setTextFormat(Qt.RichText)
        link_note_dc.setStyleSheet("color: #cbd5e1; font-size: 11px; background: transparent; border: none;")
        links_row_dc.addWidget(link_note_dc)
        links_row_dc.addStretch()

        open_dev_btn = QPushButton("🌐 Открыть в браузере")
        open_dev_btn.setCursor(Qt.PointingHandCursor)
        open_dev_btn.setFixedHeight(26)
        open_dev_btn.setStyleSheet("""
            QPushButton {
                background-color: #1a1b32;
                border: 1px solid #3d4177;
                border-radius: 5px;
                color: #a5b4fc;
                font-size: 11px;
                font-weight: 600;
                padding: 0 10px;
            }
            QPushButton:hover {
                background-color: #5865f2;
                border: 1px solid #818cf8;
                color: #ffffff;
            }
        """)
        open_dev_btn.clicked.connect(self._open_discord_dev_portal)
        links_row_dc.addWidget(open_dev_btn)

        copy_dev_btn = QPushButton("📋 Скопировать ссылку")
        copy_dev_btn.setCursor(Qt.PointingHandCursor)
        copy_dev_btn.setFixedHeight(26)
        copy_dev_btn.setStyleSheet("""
            QPushButton {
                background-color: #1a1b32;
                border: 1px solid #3d4177;
                border-radius: 5px;
                color: #38bdf8;
                font-size: 11px;
                font-weight: 600;
                padding: 0 10px;
            }
            QPushButton:hover {
                background-color: #0c3350;
                border: 1px solid #38bdf8;
                color: #ffffff;
            }
        """)
        copy_dev_btn.clicked.connect(self._copy_discord_dev_portal_link)
        links_row_dc.addWidget(copy_dev_btn)

        inst_layout_dc.addLayout(links_row_dc)
        card4_layout.addWidget(inst_box_dc)

        # Controls 4 (Inputs Row)
        row4 = QHBoxLayout()
        row4.setSpacing(12)

        token_vbox = QVBoxLayout()
        token_vbox.setSpacing(4)
        token_lbl = QLabel("Discord Bot Token (Секретный токен бота):")
        token_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px; font-weight: 600;")
        token_vbox.addWidget(token_lbl)

        token_input_row = QHBoxLayout()
        token_input_row.setSpacing(6)
        self.discord_token_input = QLineEdit()
        self.discord_token_input.setPlaceholderText("Вставьте Bot Token (MTE2... / NTk...)")
        self.discord_token_input.setEchoMode(QLineEdit.Password)
        self.discord_token_input.setFixedHeight(38)
        self.discord_token_input.setStyleSheet(self._input_style())
        token_input_row.addWidget(self.discord_token_input, 1)

        self.toggle_discord_token_btn = QPushButton("👁️")
        self.toggle_discord_token_btn.setFixedSize(38, 38)
        self.toggle_discord_token_btn.setCursor(Qt.PointingHandCursor)
        self.toggle_discord_token_btn.setStyleSheet(self._eye_btn_style())
        self.toggle_discord_token_btn.clicked.connect(self._toggle_discord_token_visibility)
        token_input_row.addWidget(self.toggle_discord_token_btn)
        token_vbox.addLayout(token_input_row)
        row4.addLayout(token_vbox, 3)

        ch_vbox = QVBoxLayout()
        ch_vbox.setSpacing(4)
        ch_lbl = QLabel("ID канала (необязательно для фильтра):")
        ch_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600;")
        ch_vbox.addWidget(ch_lbl)

        self.discord_channel_input = QLineEdit()
        self.discord_channel_input.setPlaceholderText("Пусто = все каналы разрешены")
        self.discord_channel_input.setFixedHeight(38)
        self.discord_channel_input.setStyleSheet(self._input_style())
        ch_vbox.addWidget(self.discord_channel_input)
        row4.addLayout(ch_vbox, 2)

        prefix_vbox = QVBoxLayout()
        prefix_vbox.setSpacing(4)
        prefix_lbl = QLabel("Префикс команд:")
        prefix_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600;")
        prefix_vbox.addWidget(prefix_lbl)

        self.discord_prefix_input = QLineEdit()
        self.discord_prefix_input.setText("!")
        self.discord_prefix_input.setPlaceholderText("!")
        self.discord_prefix_input.setFixedHeight(38)
        self.discord_prefix_input.setFixedWidth(90)
        self.discord_prefix_input.setStyleSheet(self._input_style())
        prefix_vbox.addWidget(self.discord_prefix_input)
        row4.addLayout(prefix_vbox, 1)

        card4_layout.addLayout(row4)

        # Security & Master Password Row (Карточка 4 - Защита как в Telegram + Список доверенных)
        sec_frame4 = QFrame()
        sec_frame4.setStyleSheet("""
            QFrame {
                background-color: #141422;
                border: 1px solid #24243a;
                border-radius: 10px;
            }
        """)
        sec_layout4 = QVBoxLayout(sec_frame4)
        sec_layout4.setContentsMargins(14, 10, 14, 12)
        sec_layout4.setSpacing(10)

        # Верхняя строка: Мастер-пароль, счетчик и кнопка сброса
        sec_top_row = QHBoxLayout()
        sec_top_row.setSpacing(10)

        pw_title4 = QLabel("🔑 Мастер-пароль подтверждения доступа:")
        pw_title4.setStyleSheet("color: #cbd5e1; font-size: 11px; font-weight: 600; border: none; background: transparent;")
        sec_top_row.addWidget(pw_title4)

        self.discord_pw_badge = HoverPasswordBadge(global_discord_service.get_master_password())
        sec_top_row.addWidget(self.discord_pw_badge)

        self.discord_auth_count_lbl = QLabel(f"👥 Доверенных аккаунтов: {len(global_discord_service.get_authorized_users())}")
        self.discord_auth_count_lbl.setStyleSheet("color: #a78bfa; font-size: 11px; font-weight: 600; border: none; background: transparent;")
        sec_top_row.addWidget(self.discord_auth_count_lbl)

        sec_top_row.addStretch()

        self.discord_reset_auth_btn = QPushButton("🗑️ Сбросить всё")
        self.discord_reset_auth_btn.setCursor(Qt.PointingHandCursor)
        self.discord_reset_auth_btn.setFixedHeight(28)
        self.discord_reset_auth_btn.setStyleSheet(self._danger_btn_style())
        self.discord_reset_auth_btn.setToolTip("Отозвать доступ у всех пользователей Discord")
        self.discord_reset_auth_btn.clicked.connect(self._on_reset_discord_auth_clicked)
        sec_top_row.addWidget(self.discord_reset_auth_btn)
        sec_layout4.addLayout(sec_top_row)

        # Строка добавления доверенного пользователя
        add_user_row = QHBoxLayout()
        add_user_row.setSpacing(8)

        add_user_lbl = QLabel("➕ Добавить пользователя:")
        add_user_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600; border: none; background: transparent;")
        add_user_row.addWidget(add_user_lbl)

        self.discord_add_auth_input = QLineEdit()
        self.discord_add_auth_input.setPlaceholderText("ID пользователя Discord (например: 123456789012345678)...")
        self.discord_add_auth_input.setFixedHeight(30)
        self.discord_add_auth_input.setStyleSheet(self._input_style())
        self.discord_add_auth_input.returnPressed.connect(self._on_add_discord_auth_clicked)
        add_user_row.addWidget(self.discord_add_auth_input, 1)

        self.discord_add_auth_btn = QPushButton("Добавить")
        self.discord_add_auth_btn.setCursor(Qt.PointingHandCursor)
        self.discord_add_auth_btn.setFixedHeight(30)
        self.discord_add_auth_btn.setStyleSheet(self._secondary_btn_style())
        self.discord_add_auth_btn.clicked.connect(self._on_add_discord_auth_clicked)
        add_user_row.addWidget(self.discord_add_auth_btn)
        sec_layout4.addLayout(add_user_row)

        # Контейнер для динамического списка доверенных пользователей
        self.discord_auth_list_container = QWidget()
        self.discord_auth_list_container.setStyleSheet("background: transparent; border: none;")
        self.discord_auth_list_layout = QVBoxLayout(self.discord_auth_list_container)
        self.discord_auth_list_layout.setContentsMargins(0, 4, 0, 0)
        self.discord_auth_list_layout.setSpacing(6)
        sec_layout4.addWidget(self.discord_auth_list_container)

        self._last_auth_users_hash = ""
        self._refresh_discord_auth_list()

        card4_layout.addWidget(sec_frame4)

        # Buttons row 4
        btn_row4 = QHBoxLayout()
        btn_row4.setSpacing(10)

        self.discord_toggle_btn = QPushButton("▶️ Запустить бота")
        self.discord_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.discord_toggle_btn.setFixedHeight(36)
        self.discord_toggle_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #059669, stop:1 #10b981);
                border: 1px solid #34d399;
                border-radius: 8px;
                color: #ffffff;
                font-size: 12px;
                font-weight: 700;
                padding: 0 16px;
            }
            QPushButton:hover {
                background: #047857;
                border: 1px solid #6ee7b7;
            }
        """)
        self.discord_toggle_btn.clicked.connect(self._on_toggle_discord_bot_clicked)
        btn_row4.addWidget(self.discord_toggle_btn)

        self.verify_discord_btn = QPushButton("🎮 Проверить токен")
        self.verify_discord_btn.setCursor(Qt.PointingHandCursor)
        self.verify_discord_btn.setFixedHeight(36)
        self.verify_discord_btn.setStyleSheet(self._secondary_btn_style())
        self.verify_discord_btn.clicked.connect(self._on_verify_discord_clicked)
        btn_row4.addWidget(self.verify_discord_btn)

        self.save_discord_btn = QPushButton("💾 Сохранить Discord")
        self.save_discord_btn.setCursor(Qt.PointingHandCursor)
        self.save_discord_btn.setFixedHeight(36)
        self.save_discord_btn.setStyleSheet(self._primary_btn_style())
        self.save_discord_btn.clicked.connect(self._on_save_discord_clicked)
        btn_row4.addWidget(self.save_discord_btn)

        self.discord_instruct_btn = QPushButton("📖 Инструкция")
        self.discord_instruct_btn.setCursor(Qt.PointingHandCursor)
        self.discord_instruct_btn.setFixedHeight(36)
        self.discord_instruct_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(99, 102, 241, 0.12);
                border: 1px solid #6366f1;
                border-radius: 8px;
                color: #a5b4fc;
                font-size: 12px;
                font-weight: 700;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: #6366f1;
                color: #ffffff;
            }
        """)
        self.discord_instruct_btn.clicked.connect(self._on_discord_instruction_clicked)
        btn_row4.addWidget(self.discord_instruct_btn)

        self.discord_commands_btn = QPushButton("🎵 Команды бота (15+)")
        self.discord_commands_btn.setCursor(Qt.PointingHandCursor)
        self.discord_commands_btn.setFixedHeight(36)
        self.discord_commands_btn.setStyleSheet(self._ghost_btn_style())
        self.discord_commands_btn.clicked.connect(self._on_discord_commands_clicked)
        btn_row4.addWidget(self.discord_commands_btn)

        btn_row4.addStretch()
        card4_layout.addLayout(btn_row4)

        # =====================================================================
        # Discord Bridge & Live Player Hub (Двухсторонний мост и HUD управления)
        # =====================================================================
        self.discord_bridge_hub = QFrame()
        self.discord_bridge_hub.setStyleSheet("""
            QFrame {
                background-color: #0b0c14;
                border: 1px solid rgba(124, 58, 237, 0.25);
                border-radius: 12px;
            }
        """)
        hub_layout = QVBoxLayout(self.discord_bridge_hub)
        hub_layout.setContentsMargins(14, 12, 14, 12)
        hub_layout.setSpacing(10)

        # 1. Header & Voice Connection Row
        hub_header = QHBoxLayout()
        hub_title = QLabel("🎮 Двухсторонний мост и Музыкальный Плеер (Discord Live Hub)")
        hub_title.setStyleSheet("color: #a78bfa; font-size: 12px; font-weight: 700; background: transparent; border: none;")
        hub_header.addWidget(hub_title)
        hub_header.addStretch()

        self.discord_voice_badge = QLabel("🎙️ Голос: Не подключен")
        self.discord_voice_badge.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600; background: rgba(255,255,255,0.04); padding: 3px 8px; border-radius: 6px; border: 1px solid rgba(255,255,255,0.06);")
        hub_header.addWidget(self.discord_voice_badge)

        self.discord_join_btn = QPushButton("🎙️ Войти")
        self.discord_join_btn.setFixedHeight(26)
        self.discord_join_btn.setCursor(Qt.PointingHandCursor)
        self.discord_join_btn.setStyleSheet(self._secondary_btn_style())
        self.discord_join_btn.clicked.connect(self._on_discord_join_clicked)
        hub_header.addWidget(self.discord_join_btn)

        self.discord_leave_btn = QPushButton("🚪 Выйти")
        self.discord_leave_btn.setFixedHeight(26)
        self.discord_leave_btn.setCursor(Qt.PointingHandCursor)
        self.discord_leave_btn.setStyleSheet(self._secondary_btn_style())
        self.discord_leave_btn.clicked.connect(self._on_discord_leave_clicked)
        hub_header.addWidget(self.discord_leave_btn)
        hub_layout.addLayout(hub_header)

        # 2. Player Controls & Now Playing Row
        player_row = QHBoxLayout()
        player_row.setSpacing(8)

        self.discord_now_playing_lbl = QLabel("🎵 Ничего не воспроизводится")
        self.discord_now_playing_lbl.setStyleSheet("color: #e2e8f0; font-size: 12px; font-weight: 600; background: transparent; border: none;")
        player_row.addWidget(self.discord_now_playing_lbl, 1)

        self.discord_play_pause_btn = QPushButton("⏯️ Пауза / Плей")
        self.discord_play_pause_btn.setFixedHeight(30)
        self.discord_play_pause_btn.setCursor(Qt.PointingHandCursor)
        self.discord_play_pause_btn.setStyleSheet(self._secondary_btn_style())
        self.discord_play_pause_btn.clicked.connect(self._on_discord_play_pause_clicked)
        player_row.addWidget(self.discord_play_pause_btn)

        self.discord_skip_btn = QPushButton("⏭️ Скип")
        self.discord_skip_btn.setFixedHeight(30)
        self.discord_skip_btn.setCursor(Qt.PointingHandCursor)
        self.discord_skip_btn.setStyleSheet(self._secondary_btn_style())
        self.discord_skip_btn.clicked.connect(self._on_discord_skip_clicked)
        player_row.addWidget(self.discord_skip_btn)

        self.discord_stop_btn = QPushButton("⏹️ Стоп")
        self.discord_stop_btn.setFixedHeight(30)
        self.discord_stop_btn.setCursor(Qt.PointingHandCursor)
        self.discord_stop_btn.setStyleSheet(self._secondary_btn_style())
        self.discord_stop_btn.clicked.connect(self._on_discord_stop_clicked)
        player_row.addWidget(self.discord_stop_btn)

        self.discord_vol_lbl = QLabel("🔊 50%")
        self.discord_vol_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; min-width: 52px; background: transparent; border: none;")
        player_row.addWidget(self.discord_vol_lbl)

        self._vol_debounce_timer = QTimer(self)
        self._vol_debounce_timer.setSingleShot(True)
        self._vol_debounce_timer.setInterval(150)
        self._vol_debounce_timer.timeout.connect(self._flush_discord_volume)

        self.discord_vol_slider = JumpSlider(Qt.Horizontal)
        self.discord_vol_slider.setRange(0, 100)
        self.discord_vol_slider.setValue(50)
        self.discord_vol_slider.setFixedWidth(110)
        self.discord_vol_slider.setCursor(Qt.PointingHandCursor)
        self.discord_vol_slider.setStyleSheet("""
            QSlider {
                min-height: 20px;
                max-height: 20px;
                background: transparent;
            }
            QSlider::groove:horizontal {
                height: 4px;
                background: #24243a;
                border-radius: 2px;
            }
            QSlider::sub-page:horizontal {
                background: #7c3aed;
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #a78bfa;
                border: 1px solid #c4b5fd;
                width: 14px;
                height: 14px;
                margin: -5px 0;
                border-radius: 7px;
            }
            QSlider::handle:horizontal:hover {
                background: #c084fc;
                border: 1px solid #ffffff;
            }
        """)
        self.discord_vol_slider.valueChanged.connect(self._on_discord_volume_slider_changed)
        self.discord_vol_slider.sliderReleased.connect(self._on_discord_volume_slider_released)
        player_row.addWidget(self.discord_vol_slider)
        hub_layout.addLayout(player_row)

        # 3. Interactive Quick Actions: Play Track & Send Message
        quick_grid = QHBoxLayout()
        quick_grid.setSpacing(10)

        # 3a. Quick Play Track
        play_input_row = QHBoxLayout()
        play_input_row.setSpacing(6)
        self.discord_play_input = QLineEdit()
        self.discord_play_input.setPlaceholderText("🎵 Включить трек или YouTube-ссылку в войс...")
        self.discord_play_input.setFixedHeight(32)
        self.discord_play_input.setStyleSheet(self._input_style())
        self.discord_play_input.returnPressed.connect(self._on_discord_play_input_submit)
        play_input_row.addWidget(self.discord_play_input, 1)

        self.discord_play_submit_btn = QPushButton("▶ Включить")
        self.discord_play_submit_btn.setFixedHeight(32)
        self.discord_play_submit_btn.setCursor(Qt.PointingHandCursor)
        self.discord_play_submit_btn.setStyleSheet(self._primary_btn_style())
        self.discord_play_submit_btn.clicked.connect(self._on_discord_play_input_submit)
        play_input_row.addWidget(self.discord_play_submit_btn)
        quick_grid.addLayout(play_input_row, 1)

        # 3b. Quick Send Discord Message
        msg_input_row = QHBoxLayout()
        msg_input_row.setSpacing(6)
        self.discord_msg_input = QLineEdit()
        self.discord_msg_input.setPlaceholderText("💬 Отправить сообщение на сервер...")
        self.discord_msg_input.setFixedHeight(32)
        self.discord_msg_input.setStyleSheet(self._input_style())
        self.discord_msg_input.returnPressed.connect(self._on_discord_msg_input_submit)
        msg_input_row.addWidget(self.discord_msg_input, 1)

        self.discord_msg_submit_btn = QPushButton("✉️ Отправить")
        self.discord_msg_submit_btn.setFixedHeight(32)
        self.discord_msg_submit_btn.setCursor(Qt.PointingHandCursor)
        self.discord_msg_submit_btn.setStyleSheet(self._secondary_btn_style())
        self.discord_msg_submit_btn.clicked.connect(self._on_discord_msg_input_submit)
        msg_input_row.addWidget(self.discord_msg_submit_btn)
        quick_grid.addLayout(msg_input_row, 1)

        hub_layout.addLayout(quick_grid)

        # 3c. Direct Command Input (Командная строка Discord-бота)
        cmd_box = QVBoxLayout()
        cmd_box.setSpacing(6)

        cmd_input_row = QHBoxLayout()
        cmd_input_row.setSpacing(8)

        self.discord_cmd_input = QLineEdit()
        self.discord_cmd_input.setPlaceholderText("⚡ Введите команду бота (!say Привет, !play песня, !volume 80, !status, !join, !leave)...")
        self.discord_cmd_input.setFixedHeight(32)
        self.discord_cmd_input.setStyleSheet(self._input_style())
        self.discord_cmd_input.returnPressed.connect(self._on_discord_cmd_submit)
        cmd_input_row.addWidget(self.discord_cmd_input, 1)

        self.discord_cmd_submit_btn = QPushButton("⚡ Выполнить")
        self.discord_cmd_submit_btn.setFixedHeight(32)
        self.discord_cmd_submit_btn.setCursor(Qt.PointingHandCursor)
        self.discord_cmd_submit_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #7c3aed, stop:1 #6366f1);
                border: 1px solid #8b5cf6;
                border-radius: 6px;
                color: #ffffff;
                font-size: 12px;
                font-weight: 700;
                padding: 0 14px;
            }
            QPushButton:hover {
                background: #6d28d9;
                border: 1px solid #a78bfa;
            }
        """)
        self.discord_cmd_submit_btn.clicked.connect(self._on_discord_cmd_submit)
        cmd_input_row.addWidget(self.discord_cmd_submit_btn)
        cmd_box.addLayout(cmd_input_row)

        chips_row = QHBoxLayout()
        chips_row.setSpacing(6)
        chips = [
            ("!say Привет", "!say Привет! Я NoiraLimai."),
            ("!status", "!status"),
            ("!play Lofi", "!play Lofi hip hop"),
            ("!pause", "!pause"),
            ("!volume 80", "!volume 80"),
            ("!join", "!join"),
            ("!leave", "!leave"),
        ]
        for chip_lbl, chip_val in chips:
            chip_btn = QPushButton(chip_lbl)
            chip_btn.setFixedHeight(22)
            chip_btn.setCursor(Qt.PointingHandCursor)
            chip_btn.setStyleSheet("""
                QPushButton {
                    background-color: rgba(124, 58, 237, 0.12);
                    border: 1px solid rgba(124, 58, 237, 0.25);
                    border-radius: 4px;
                    color: #c4b5fd;
                    font-size: 11px;
                    font-weight: 600;
                    padding: 0 8px;
                }
                QPushButton:hover {
                    background-color: rgba(124, 58, 237, 0.3);
                    border: 1px solid #a78bfa;
                    color: #ffffff;
                }
            """)
            chip_btn.clicked.connect(lambda ch, v=chip_val: self._on_quick_cmd_chip_clicked(v))
            chips_row.addWidget(chip_btn)
        chips_row.addStretch()
        cmd_box.addLayout(chips_row)
        hub_layout.addLayout(cmd_box)

        card4_layout.addWidget(self.discord_bridge_hub)

        # Checkboxes 4
        chk_layout4 = QVBoxLayout()
        chk_layout4.setSpacing(6)

        self.discord_chk = QCheckBox("Включить интеграцию с Discord (музыкальный плеер, стрим экрана, команды управления)")
        self.discord_chk.setStyleSheet(self._checkbox_style())
        chk_layout4.addWidget(self.discord_chk)

        sub_chk_row_dc = QHBoxLayout()
        sub_chk_row_dc.setContentsMargins(24, 0, 0, 0)
        sub_chk_row_dc.setSpacing(16)

        self.discord_autostart_app_chk = QCheckBox("Автозапуск Discord-бота при старте NoiraLimai")
        self.discord_autostart_app_chk.setStyleSheet(self._checkbox_style())
        sub_chk_row_dc.addWidget(self.discord_autostart_app_chk)

        self.discord_autostart_win_chk = QCheckBox("Автозагрузка бота в Windows")
        self.discord_autostart_win_chk.setStyleSheet(self._checkbox_style())
        self.discord_autostart_win_chk.stateChanged.connect(self._on_discord_win_autostart_changed)
        sub_chk_row_dc.addWidget(self.discord_autostart_win_chk)

        sub_chk_row_dc.addStretch()
        chk_layout4.addLayout(sub_chk_row_dc)
        card4_layout.addLayout(chk_layout4)

        # Live Activity Log Frame (Discord Bot)
        dc_log_frame = QFrame()
        dc_log_frame.setStyleSheet("""
            QFrame {
                background-color: #10101c;
                border: 1px solid #1f1f32;
                border-radius: 8px;
            }
        """)
        dc_log_box = QVBoxLayout(dc_log_frame)
        dc_log_box.setContentsMargins(12, 10, 12, 10)
        dc_log_box.setSpacing(8)

        dc_log_hdr = QHBoxLayout()
        dc_log_title = QLabel("📜 Журнал активности Discord-бота:")
        dc_log_title.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700; border: none; background: transparent;")
        dc_log_hdr.addWidget(dc_log_title)
        dc_log_hdr.addStretch()

        dc_refresh_log_btn = QPushButton("↺ Обновить")
        dc_refresh_log_btn.setCursor(Qt.PointingHandCursor)
        dc_refresh_log_btn.setFixedHeight(24)
        dc_refresh_log_btn.setStyleSheet(self._ghost_btn_style())
        dc_refresh_log_btn.clicked.connect(lambda: self._update_discord_log_display(force=True))
        dc_log_hdr.addWidget(dc_refresh_log_btn)

        dc_view_log_btn = QPushButton("🔍 Полный журнал")
        dc_view_log_btn.setCursor(Qt.PointingHandCursor)
        dc_view_log_btn.setFixedHeight(24)
        dc_view_log_btn.setStyleSheet(self._ghost_btn_style())
        dc_view_log_btn.clicked.connect(self._on_view_full_discord_log)
        dc_log_hdr.addWidget(dc_view_log_btn)

        dc_open_log_btn = QPushButton("📂 Файл лога")
        dc_open_log_btn.setCursor(Qt.PointingHandCursor)
        dc_open_log_btn.setFixedHeight(24)
        dc_open_log_btn.setStyleSheet(self._ghost_btn_style())
        dc_open_log_btn.clicked.connect(self._on_open_discord_log_file)
        dc_log_hdr.addWidget(dc_open_log_btn)

        dc_clear_log_btn = QPushButton("🗑️ Очистить")
        dc_clear_log_btn.setCursor(Qt.PointingHandCursor)
        dc_clear_log_btn.setFixedHeight(24)
        dc_clear_log_btn.setStyleSheet(self._ghost_btn_style())
        dc_clear_log_btn.clicked.connect(self._on_clear_discord_log)
        dc_log_hdr.addWidget(dc_clear_log_btn)
        dc_log_box.addLayout(dc_log_hdr)

        self.discord_log_container = QWidget()
        self.discord_log_layout = QVBoxLayout(self.discord_log_container)
        self.discord_log_layout.setContentsMargins(0, 0, 0, 0)
        self.discord_log_layout.setSpacing(4)
        dc_log_box.addWidget(self.discord_log_container)

        card4_layout.addWidget(dc_log_frame)

        cards_layout.addWidget(self.card_discord)

        # =====================================================================
        # КАРТОЧКА 5: Google Gemini API Key
        # =====================================================================
        self.card_gemini = self._build_card_frame()
        card5_layout = QVBoxLayout(self.card_gemini)
        card5_layout.setContentsMargins(20, 18, 20, 18)
        card5_layout.setSpacing(12)

        # Header 5
        h5 = QHBoxLayout()
        icon5 = QLabel()
        icon5.setPixmap(render_svg_pixmap(SVG_GEMINI, "#a855f7", 22))
        icon5.setStyleSheet("background: transparent; border: none;")
        h5.addWidget(icon5)

        t5_box = QVBoxLayout()
        t5_box.setSpacing(2)
        lbl5_title = QLabel("5. Google Gemini API Key")
        lbl5_title.setStyleSheet("color: #ffffff; font-size: 15px; font-weight: 700; background: transparent;")
        lbl5_sub = QLabel("Персональный ключ API для глубокого анализа, мультимодального зрения и сложных рассуждений")
        lbl5_sub.setStyleSheet("color: #94a3b8; font-size: 11px; background: transparent;")
        t5_box.addWidget(lbl5_title)
        t5_box.addWidget(lbl5_sub)
        h5.addLayout(t5_box)
        h5.addStretch()

        self.gemini_badge = QLabel("⚙️ В РАЗРАБОТКЕ")
        self.gemini_badge.setStyleSheet("""
            background-color: rgba(245, 158, 11, 0.12);
            border: 1px solid #f59e0b;
            border-radius: 6px;
            color: #fbbf24;
            font-size: 10px;
            font-weight: 800;
            letter-spacing: 0.6px;
            padding: 3px 10px;
        """)
        h5.addWidget(self.gemini_badge)
        card5_layout.addLayout(h5)

        # Info Box 5
        desc5 = QLabel(
            "ℹ️ <b>Назначение:</b> Персональный ключ Google Gemini API расширяет возможности NoiraLimai: "
            "контекстное зрение на экране, детальный анализ содержимого файлов и документов, а также глубокое планирование при сложных многошаговых задачах."
        )
        desc5.setWordWrap(True)
        desc5.setStyleSheet("""
            background-color: #161624;
            border: 1px solid #232338;
            border-radius: 8px;
            color: #cbd5e1;
            font-size: 12px;
            line-height: 1.4;
            padding: 10px 14px;
        """)
        card5_layout.addWidget(desc5)

        # Controls 5
        row5 = QHBoxLayout()
        row5.setSpacing(12)

        key_vbox = QVBoxLayout()
        key_vbox.setSpacing(4)
        key_lbl = QLabel("Gemini API Key:")
        key_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600;")
        key_vbox.addWidget(key_lbl)

        key_input_row = QHBoxLayout()
        key_input_row.setSpacing(6)
        self.gemini_key_input = QLineEdit()
        self.gemini_key_input.setPlaceholderText("AIzaSy...")
        self.gemini_key_input.setEchoMode(QLineEdit.Password)
        self.gemini_key_input.setFixedHeight(38)
        self.gemini_key_input.setStyleSheet(self._input_style())
        key_input_row.addWidget(self.gemini_key_input, 1)

        self.toggle_gemini_key_btn = QPushButton("👁️")
        self.toggle_gemini_key_btn.setFixedSize(38, 38)
        self.toggle_gemini_key_btn.setCursor(Qt.PointingHandCursor)
        self.toggle_gemini_key_btn.setStyleSheet(self._eye_btn_style())
        self.toggle_gemini_key_btn.clicked.connect(self._toggle_gemini_key_visibility)
        key_input_row.addWidget(self.toggle_gemini_key_btn)
        key_vbox.addLayout(key_input_row)
        row5.addLayout(key_vbox, 3)

        model_vbox = QVBoxLayout()
        model_vbox.setSpacing(4)
        model_lbl = QLabel("Модель ИИ (Model):")
        model_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600;")
        model_vbox.addWidget(model_lbl)

        self.gemini_model_combo = QComboBox()
        self.gemini_model_combo.setFixedHeight(38)
        self.gemini_model_combo.addItems([
            "gemini-3.8-flash (рекомендуется)",
            "gemini-3.6-flash",
            "gemini-2.5-flash",
            "gemini-3.5-flash-lite (рекомендуется)",
            "gemini-3.1-flash-lite",
            "gemini-2.5-pro"
        ])
        self.gemini_model_combo.setStyleSheet(self._combo_style())
        model_vbox.addWidget(self.gemini_model_combo)
        row5.addLayout(model_vbox, 2)

        card5_layout.addLayout(row5)

        # Buttons row 5
        btn_row5 = QHBoxLayout()
        btn_row5.setSpacing(10)

        self.verify_gemini_btn = QPushButton("✨ Проверить работоспособность ключа")
        self.verify_gemini_btn.setCursor(Qt.PointingHandCursor)
        self.verify_gemini_btn.setFixedHeight(34)
        self.verify_gemini_btn.setStyleSheet(self._secondary_btn_style())
        self.verify_gemini_btn.clicked.connect(self._on_verify_gemini_clicked)
        btn_row5.addWidget(self.verify_gemini_btn)

        btn_row5.addStretch()
        card5_layout.addLayout(btn_row5)

        # Checkbox 5
        self.gemini_chk = QCheckBox("Использовать персональный Google Gemini API для автономных задач")
        self.gemini_chk.setStyleSheet(self._checkbox_style())
        card5_layout.addWidget(self.gemini_chk)

        cards_layout.addWidget(self.card_gemini)
        cards_layout.addStretch()

        self.scroll_area.setWidget(cards_container)
        root_layout.addWidget(self.scroll_area, 1)

        # ---------------------------------------------------------------------
        # 3. Нижняя панель действий (Action Bar): «Сохранить» + «Сбросить»
        # ---------------------------------------------------------------------
        footer_frame = QFrame()
        footer_frame.setFixedHeight(64)
        footer_frame.setStyleSheet("""
            background-color: #0b0b0e;
            border-top: 1px solid #1a1a26;
        """)
        footer_layout = QHBoxLayout(footer_frame)
        footer_layout.setContentsMargins(0, 10, 0, 4)
        footer_layout.setSpacing(14)

        self.reset_btn = QPushButton("  ↺ Сбросить поля")
        self.reset_btn.setCursor(Qt.PointingHandCursor)
        self.reset_btn.setFixedHeight(42)
        self.reset_btn.setStyleSheet("""
            QPushButton {
                background-color: #14141f;
                border: 1px solid #28283c;
                border-radius: 8px;
                color: #94a3b8;
                font-size: 13px;
                font-weight: 600;
                padding: 0 18px;
            }
            QPushButton:hover {
                background-color: #1d1d2c;
                color: #ffffff;
                border: 1px solid #3d3d56;
            }
        """)
        self.reset_btn.clicked.connect(self._on_reset_clicked)
        footer_layout.addWidget(self.reset_btn)

        footer_layout.addStretch()

        self.save_btn = QPushButton("  💾 Сохранить параметры")
        self.save_btn.setCursor(Qt.PointingHandCursor)
        self.save_btn.setFixedHeight(44)
        self.save_btn.setMinimumWidth(220)
        self.save_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #7C3AED, stop:1 #6366F1);
                border: 1px solid rgba(255, 255, 255, 0.15);
                border-radius: 12px;
                color: #ffffff;
                font-size: 13px;
                font-weight: 700;
                letter-spacing: 0.5px;
                padding: 0 24px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #8B5CF6, stop:1 #7C3AED);
                border: 1px solid rgba(255, 255, 255, 0.3);
            }
            QPushButton:pressed {
                background: #6D28D9;
            }
        """)
        self.save_btn.clicked.connect(self.save_settings)
        footer_layout.addWidget(self.save_btn)

        root_layout.addWidget(footer_frame)

    # -------------------------------------------------------------------------
    # Вспомогательные методы верстки и стилей
    # -------------------------------------------------------------------------
    def _build_card_frame(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("IntegrationCardFrame")
        frame.setStyleSheet("""
            #IntegrationCardFrame {
                background-color: #11131C;
                border: 1px solid rgba(255, 255, 255, 0.04);
                border-top: 1px solid rgba(255, 255, 255, 0.09);
                border-radius: 18px;
            }
        """)
        return frame

    def _build_dev_badge(self) -> QLabel:
        badge = QLabel("🛠️ В разработке")
        badge.setStyleSheet("""
            background-color: rgba(245, 158, 11, 0.12);
            border: 1px solid rgba(245, 158, 11, 0.3);
            border-radius: 999px;
            color: #FBBF24;
            font-size: 10px;
            font-weight: 700;
            padding: 2px 8px;
        """)
        return badge

    def _input_style(self) -> str:
        return """
            QLineEdit {
                background-color: #0B0C12;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 11px;
                padding: 8px 14px;
                color: #F1F5F9;
                font-size: 13px;
                font-weight: 500;
            }
            QLineEdit:hover {
                border: 1px solid rgba(124, 58, 237, 0.5);
                background-color: #0E1018;
            }
            QLineEdit:focus {
                border: 1.5px solid #7C3AED;
                background-color: #0E1018;
            }
        """

    def _combo_style(self) -> str:
        return """
            QComboBox {
                background-color: #0B0C12;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 11px;
                padding: 8px 14px;
                color: #F1F5F9;
                font-size: 12px;
                font-weight: 500;
            }
            QComboBox:hover {
                border-color: #7C3AED;
            }
            QComboBox::drop-down {
                border: none;
                width: 24px;
            }
            QComboBox QAbstractItemView {
                background-color: #0B0C12;
                border: 1px solid #1A1D2B;
                border-radius: 8px;
                selection-background-color: #7C3AED;
                selection-color: #FFFFFF;
                color: #F1F5F9;
                outline: none;
            }
        """

    def _primary_btn_style(self) -> str:
        return """
            QPushButton {
                background-color: #7C3AED;
                border: none;
                border-radius: 10px;
                color: #FFFFFF;
                font-size: 12px;
                font-weight: 600;
                padding: 0 16px;
            }
            QPushButton:hover {
                background-color: #8B5CF6;
            }
            QPushButton:pressed {
                background-color: #6D28D9;
            }
        """

    def _secondary_btn_style(self) -> str:
        return """
            QPushButton {
                background-color: #191C29;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 10px;
                color: #E5E7EB;
                font-size: 12px;
                font-weight: 500;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: #212536;
                border-color: #7C3AED;
                color: #FFFFFF;
            }
            QPushButton:pressed {
                background-color: #1C1F2E;
            }
        """

    def _ghost_btn_style(self) -> str:
        return """
            QPushButton {
                background-color: #191C29;
                border: 1px solid rgba(255, 255, 255, 0.06);
                border-radius: 10px;
                color: #94A3B8;
                font-size: 12px;
                font-weight: 500;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: #212536;
                border-color: #7C3AED;
                color: #E5E7EB;
            }
        """

    def _danger_btn_style(self) -> str:
        return """
            QPushButton {
                background-color: rgba(239, 68, 68, 0.12);
                border: 1px solid rgba(239, 68, 68, 0.25);
                border-radius: 10px;
                color: #F87171;
                font-size: 11px;
                font-weight: 600;
                padding: 0 12px;
            }
            QPushButton:hover {
                background-color: rgba(239, 68, 68, 0.22);
                border-color: #EF4444;
                color: #FFFFFF;
            }
            QPushButton:disabled {
                border-color: rgba(239, 68, 68, 0.1);
                color: #6B7280;
                background-color: transparent;
            }
        """

    def _purple_btn_style(self) -> str:
        return """
            QPushButton {
                background-color: rgba(124, 58, 237, 0.14);
                border: 1px solid rgba(124, 58, 237, 0.35);
                border-radius: 8px;
                color: #C084FC;
                font-size: 11px;
                font-weight: 600;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: #7C3AED;
                color: #FFFFFF;
            }
        """

    def _eye_btn_style(self) -> str:
        return """
            QPushButton {
                background-color: #0B0C12;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 8px;
                color: #94A3B8;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #191C29;
                border-color: #7C3AED;
                color: #FFFFFF;
            }
        """

    def _checkbox_style(self) -> str:
        return """
            QCheckBox {
                color: #94a3b8;
                font-size: 12px;
                font-weight: 500;
                spacing: 8px;
                background: transparent;
            }
            QCheckBox:hover {
                color: #f1f5f9;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
                border-radius: 4px;
                border: 1px solid #2a2a3e;
                background-color: #14141f;
            }
            QCheckBox::indicator:hover {
                border: 1px solid #38bdf8;
            }
            QCheckBox::indicator:checked {
                background-color: #0284c7;
                border: 1px solid #38bdf8;
            }
        """

    # -------------------------------------------------------------------------
    # Загрузка и сохранение
    # -------------------------------------------------------------------------
    def _update_tg_status_display(self, force_online: bool = False):
        if not global_tg_service.is_session_file_present():
            self.tg_badge.setText("🔒 НЕ АВТОРИЗОВАН")
            self.tg_badge.setStyleSheet("""
                background-color: rgba(245, 158, 11, 0.12);
                border: 1px solid #f59e0b;
                border-radius: 6px;
                color: #fbbf24;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 0.6px;
                padding: 3px 10px;
            """)
            self.tg_user_auth_btn.setText("⚙️ Настроить авторизацию Telethon")
            self.tg_user_auth_btn.setStyleSheet(self._secondary_btn_style())
            return

        cached = getattr(global_tg_service, "_cached_status", None)
        if cached and not force_online:
            st = cached
        elif not force_online:
            phone = self.tg_phone_input.text() or ""
            st = {"authorized": True, "name": "Владелец", "phone": phone}
        else:
            st = global_tg_service.get_account_status(force_refresh=True, timeout=2.0)

        if st.get("authorized"):
            name = st.get("name") or st.get("first_name") or "Пользователь"
            phone = st.get("phone") or self.tg_phone_input.text()
            self.tg_badge.setText("🟢 АВТОРИЗОВАН")
            self.tg_badge.setStyleSheet("""
                background-color: rgba(34, 197, 94, 0.12);
                border: 1px solid #22c55e;
                border-radius: 6px;
                color: #4ade80;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 0.6px;
                padding: 3px 10px;
            """)
            display_phone = f" (+{phone})" if phone else ""
            self.tg_user_auth_btn.setText(f"👤 {name}{display_phone}")
            self.tg_user_auth_btn.setStyleSheet(self._secondary_btn_style())
        else:
            self.tg_badge.setText("🔒 НЕ АВТОРИЗОВАН")
            self.tg_badge.setStyleSheet("""
                background-color: rgba(245, 158, 11, 0.12);
                border: 1px solid #f59e0b;
                border-radius: 6px;
                color: #fbbf24;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 0.6px;
                padding: 3px 10px;
            """)
            self.tg_user_auth_btn.setText("⚙️ Настроить авторизацию Telethon")
            self.tg_user_auth_btn.setStyleSheet(self._secondary_btn_style())

    def _load_values(self):
        cfg = self.mgr.config

        # 1. Личный Telegram
        tg_u = cfg.get("telegram_user", {})
        self.tg_phone_input.setText(tg_u.get("phone", ""))
        self.tg_user_chk.setChecked(bool(tg_u.get("enabled", False)))
        self._update_tg_status_display()

        # 2. Telegram-бот (Управление ПК)
        tg_b = cfg.get("telegram_bot", {})
        self.tg_bot_autostart_app_chk.setChecked(bool(tg_b.get("autostart_with_app", True)))
        self.tg_bot_autostart_win_chk.setChecked(global_tg_bot_service.is_windows_autostart_enabled())
        if hasattr(self, "pw_badge"):
            self.pw_badge.set_password(global_tg_bot_service.get_master_password())
        self._update_tg_bot_status()
        self._update_tg_bot_log_display()
        self._update_bot_account_display()

        # 3. Gmail
        gm = cfg.get("gmail", {})
        self.gmail_input.setText(gm.get("email", ""))
        self.gmail_pass_input.setText(gm.get("app_password", ""))
        self.gmail_chk.setChecked(bool(gm.get("enabled", False)))
        self.gmail_tg_owner_input.setText(gm.get("owner_username", ""))
        self.gmail_notify_dialog_chk.setChecked(bool(gm.get("notify_dialog", True)))
        self.gmail_notify_tg_chk.setChecked(bool(gm.get("notify_telegram", True)))
        self.gmail_sound_chk.setChecked(bool(gm.get("sound_enabled", True)))

        gm_status = gm.get("status", "not_configured")
        gm_label = gm.get("status_label", "Не настроено")
        self._update_gmail_badge(gm_status, gm_label)

        interval = gm.get("check_interval_min", 2)
        if interval == 1:
            self.gmail_interval_combo.setCurrentIndex(0)
        elif interval == 2:
            self.gmail_interval_combo.setCurrentIndex(1)
        elif interval == 5:
            self.gmail_interval_combo.setCurrentIndex(2)
        elif interval == 15:
            self.gmail_interval_combo.setCurrentIndex(3)
        elif interval == 30:
            self.gmail_interval_combo.setCurrentIndex(4)
        elif interval == 60:
            self.gmail_interval_combo.setCurrentIndex(5)
        else:
            self.gmail_interval_combo.setCurrentIndex(1)

        # 4. Discord
        dc = cfg.get("discord", {})
        self.discord_token_input.setText(dc.get("token_or_webhook", ""))
        self.discord_channel_input.setText(dc.get("channel_id", ""))
        self.discord_chk.setChecked(bool(dc.get("enabled", False)))
        if hasattr(self, "discord_autostart_app_chk"):
            self.discord_autostart_app_chk.setChecked(bool(dc.get("autostart", False)))
        if hasattr(self, "discord_autostart_win_chk"):
            self.discord_autostart_win_chk.setChecked(global_discord_service.is_windows_autostart_enabled())
        self._update_discord_status_display(force=True)

        # 5. Gemini
        gm_ai = cfg.get("gemini", {})
        self.gemini_key_input.setText(gm_ai.get("api_key", ""))
        model_name = gm_ai.get("model", "gemini-3.8-flash (рекомендуется)")
        found_idx = 0
        for i in range(self.gemini_model_combo.count()):
            item_text = self.gemini_model_combo.itemText(i)
            if item_text == model_name or item_text.split()[0] == model_name.split()[0]:
                found_idx = i
                break
        self.gemini_model_combo.setCurrentIndex(found_idx)
        self.gemini_chk.setChecked(bool(gm_ai.get("enabled", False)))

        key_val = gm_ai.get("api_key", "").strip()
        status = gm_ai.get("status", "")
        if status == "verified" or (key_val and gm_ai.get("enabled")):
            self._update_gemini_badge("verified")
        elif status == "error":
            self._update_gemini_badge("error")
        elif key_val:
            self._update_gemini_badge("default")
        else:
            self._update_gemini_badge("not_configured")

    def refresh_view(self):
        self._load_values()

    def save_settings(self):
        # 1. Telegram User
        phone = self.tg_phone_input.text().strip()
        user_enabled = self.tg_user_chk.isChecked()
        self.mgr.update_telegram_user(phone, enabled=user_enabled, auto_save=False)

        # 2. Telegram Bot
        autostart_app = self.tg_bot_autostart_app_chk.isChecked()
        autostart_win = self.tg_bot_autostart_win_chk.isChecked()
        bot_enabled = global_tg_bot_service.is_running()
        self.mgr.update_telegram_bot(
            enabled=bot_enabled,
            autostart_with_app=autostart_app,
            autostart_windows=autostart_win,
            auto_save=False
        )

        # 3. Gmail
        email = self.gmail_input.text().strip()
        password = self.gmail_pass_input.text().strip()
        interval_map = [5, 15, 30, 60]
        interval_idx = self.gmail_interval_combo.currentIndex()
        interval = interval_map[interval_idx] if 0 <= interval_idx < len(interval_map) else 5
        gmail_enabled = self.gmail_chk.isChecked()
        owner_username = self.gmail_tg_owner_input.text().strip()
        notify_dialog = self.gmail_notify_dialog_chk.isChecked()
        notify_tg = self.gmail_notify_tg_chk.isChecked()
        sound = self.gmail_sound_chk.isChecked()

        self.mgr.update_gmail(
            email=email,
            app_password=password,
            check_interval_min=interval,
            enabled=gmail_enabled,
            owner_username=owner_username,
            notify_dialog=notify_dialog,
            notify_telegram=notify_tg,
            sound_enabled=sound,
            auto_save=False
        )

        # 4. Discord
        discord_token = self.discord_token_input.text().strip()
        discord_channel = self.discord_channel_input.text().strip()
        discord_enabled = self.discord_chk.isChecked()
        discord_autostart = self.discord_autostart_app_chk.isChecked() if hasattr(self, "discord_autostart_app_chk") else False
        self.mgr.update_discord(discord_token, discord_channel, enabled=discord_enabled, autostart=discord_autostart, auto_save=False)
        self._update_discord_status_display(force=True)

        # 5. Gemini
        gemini_key = self.gemini_key_input.text().strip()
        selected_model = self.gemini_model_combo.currentText().strip() or "gemini-3.8-flash (рекомендуется)"
        gemini_enabled = self.gemini_chk.isChecked()
        self.mgr.update_gemini(gemini_key, selected_model, enabled=gemini_enabled, auto_save=False)

        ok = self.mgr.save()
        if ok:
            self.settings_saved.emit()
            self.toast_requested.emit(
                "Параметры сохранены",
                "Настройки интеграций успешно записаны в integrations_config.json",
                SVG_CHECK
            )
        else:
            self.toast_requested.emit(
                "Ошибка сохранения",
                "Не удалось записать файл конфигурации интеграций",
                SVG_INFO
            )

    def _on_reset_clicked(self):
        self._load_values()
        self.toast_requested.emit(
            "Поля сброшены",
            "Восстановлены последние сохраненные параметры",
            SVG_INFO
        )

    # -------------------------------------------------------------------------
    # Обработчики действий в карточках
    # -------------------------------------------------------------------------
    def _update_tg_bot_status(self, force: bool = False):
        """Обновляет индикатор статуса бота и состояние кнопки запуска только при реальном изменении."""
        running, info = global_tg_bot_service.get_status_summary()
        current_pid = info.get("pid") if info else None
        state_key = (running, current_pid)

        if not force and getattr(self, "_last_bot_state_key", None) == state_key:
            return
        self._last_bot_state_key = state_key

        if running:
            pid_str = f" • PID {current_pid}" if current_pid else ""
            self.tg_bot_badge.setText(f"🟢 РАБОТАЕТ{pid_str}")
            self.tg_bot_badge.setStyleSheet("""
                background-color: rgba(34, 197, 94, 0.15);
                border: 1px solid #22c55e;
                border-radius: 6px;
                color: #4ade80;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 0.6px;
                padding: 3px 10px;
            """)
            self.tg_bot_toggle_btn.setText("⏹️ Остановить бота")
            self.tg_bot_toggle_btn.setStyleSheet("""
                QPushButton {
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #b91c1c, stop:1 #ef4444);
                    border: 1px solid #f87171;
                    border-radius: 8px;
                    color: #ffffff;
                    font-size: 12px;
                    font-weight: 700;
                    padding: 0 16px;
                }
                QPushButton:hover {
                    background: #991b1b;
                    border: 1px solid #fca5a5;
                }
            """)
        else:
            self.tg_bot_badge.setText("⚪ ОСТАНОВЛЕН")
            self.tg_bot_badge.setStyleSheet("""
                background-color: rgba(100, 116, 139, 0.15);
                border: 1px solid #64748b;
                border-radius: 6px;
                color: #94a3b8;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 0.6px;
                padding: 3px 10px;
            """)
            self.tg_bot_toggle_btn.setText("▶️ Запустить бота")
            self.tg_bot_toggle_btn.setStyleSheet("""
                QPushButton {
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #059669, stop:1 #10b981);
                    border: 1px solid #34d399;
                    border-radius: 8px;
                    color: #ffffff;
                    font-size: 12px;
                    font-weight: 700;
                    padding: 0 16px;
                }
                QPushButton:hover {
                    background: #047857;
                    border: 1px solid #6ee7b7;
                }
            """)
        self._update_bot_account_display()

    def _on_toggle_tg_bot_clicked(self):
        if global_tg_bot_service.is_running():
            ok, msg = global_tg_bot_service.stop_bot()
            self._update_tg_bot_status(force=True)
            self.toast_requested.emit(
                "Бот остановлен",
                msg,
                SVG_CHECK if ok else SVG_INFO
            )
        else:
            if not global_tg_bot_service.is_bot_session_present():
                self.toast_requested.emit(
                    "Требуется 2-й аккаунт",
                    "Для работы бота привяжите отдельный (второй) аккаунт Telegram!",
                    SVG_INFO
                )
                self._on_bot_auth_clicked()
                return

            if not global_tg_bot_service.get_master_password():
                self.toast_requested.emit(
                    "Пароль не установлен",
                    "Сначала установите мастер-пароль подтверждения доступа!",
                    SVG_INFO
                )
                self._on_edit_master_password()
                return

            self.toast_requested.emit("Запуск бота...", "Инициализация фонового процесса...", SVG_TG_BOT)
            ok, msg = global_tg_bot_service.start_bot()
            self._update_tg_bot_status(force=True)
            self._update_tg_bot_log_display(force=True)
            self.toast_requested.emit(
                "Запуск бота" if ok else "Ошибка запуска",
                msg,
                SVG_CHECK if ok else SVG_INFO
            )

    def _update_bot_account_display(self):
        """Обновляет статус привязки второго аккаунта Telegram и мастер-пароля."""
        if hasattr(self, "bot_account_status_btn"):
            has_session = global_tg_bot_service.is_bot_session_present()
            if has_session:
                info = global_tg_bot_service.get_bot_account_info()
                name = info.get("name") or "Второй аккаунт"
                phone = info.get("phone")
                phone_str = f" (+{phone})" if phone else ""
                self.bot_account_status_btn.setText(f"🟢 {name}{phone_str}")
                self.bot_account_status_btn.setStyleSheet(self._purple_btn_style())
                if hasattr(self, "bot_reset_auth_btn"):
                    self.bot_reset_auth_btn.setEnabled(True)
            else:
                self.bot_account_status_btn.setText("⚪ Привязать второй аккаунт Telegram")
                self.bot_account_status_btn.setStyleSheet(self._secondary_btn_style())
                if hasattr(self, "bot_reset_auth_btn"):
                    self.bot_reset_auth_btn.setEnabled(False)

        if hasattr(self, "pw_badge"):
            pw = global_tg_bot_service.get_master_password()
            self.pw_badge.set_password(pw)
            if hasattr(self, "edit_pw_btn"):
                self.edit_pw_btn.setText("✏️ Изменить" if pw else "➕ Задать пароль")
            if hasattr(self, "reset_pw_btn"):
                self.reset_pw_btn.setEnabled(bool(pw))
            if hasattr(self, "copy_pw_btn"):
                self.copy_pw_btn.setEnabled(bool(pw))

    def _on_bot_auth_clicked(self):
        dlg = TelegramBotAuthDialog(parent=self)
        dlg.auth_completed.connect(self._on_bot_auth_completed)
        dlg.exec()

    def _on_bot_auth_completed(self, user_info: dict):
        self._update_bot_account_display()
        self._update_tg_bot_status(force=True)
        name = user_info.get("name") or "Второй аккаунт"
        self.toast_requested.emit(
            "Второй аккаунт подключен",
            f"Telegram-бот успешно авторизован как {name}!",
            SVG_CHECK
        )

    def _on_bot_console_auth_clicked(self):
        ok, msg = global_tg_bot_service.start_bot_console_auth()
        self.toast_requested.emit(
            "Консоль авторизации",
            msg,
            SVG_CHECK if ok else SVG_INFO
        )

    def _on_bot_reset_auth_clicked(self):
        ok, msg = global_tg_bot_service.reset_bot_auth()
        self._update_bot_account_display()
        self._update_tg_bot_status(force=True)
        self.toast_requested.emit(
            "Сброс аккаунта бота",
            msg,
            SVG_CHECK if ok else SVG_INFO
        )

    def _on_reset_master_password(self):
        ok, msg = global_tg_bot_service.reset_master_password()
        self._update_bot_account_display()
        self.toast_requested.emit(
            "Сброс пароля",
            msg,
            SVG_CHECK if ok else SVG_INFO
        )

    def _on_revoke_telegram_sessions(self):
        ok, msg = global_tg_bot_service.reset_authorized_users()
        self.toast_requested.emit(
            "Доступ отозван",
            "Все активные сессии Telegram успешно сброшены. Теперь при обращении к боту потребуется ввод мастер-пароля.",
            SVG_CHECK if ok else SVG_INFO
        )

    def _on_refresh_tg_bot_status(self):
        self._update_tg_bot_status()
        self._update_tg_bot_log_display()
        self._update_bot_account_display()
        running = global_tg_bot_service.is_running()
        info = global_tg_bot_service.get_process_info()
        if running and info:
            msg = f"Бот активен (PID: {info['pid']}, память: ~{info['memory_mb']} МБ)"
        else:
            msg = "Telegram-бот управления ПК в данный момент остановлен."
        self.toast_requested.emit("Статус Telegram-бота", msg, SVG_TG_BOT)

    def _on_tg_bot_commands_clicked(self):
        dlg = TelegramBotCommandsDialog(parent=self)
        dlg.exec()

    def _on_grant_access_clicked(self):
        ok, msg = global_tg_bot_service.grant_access()
        self.toast_requested.emit(
            "Подтверждение доступа",
            msg,
            SVG_CHECK if ok else SVG_INFO
        )

    def _on_open_password_console_clicked(self):
        ok, msg = global_tg_bot_service.open_password_console()
        self.toast_requested.emit(
            "Консоль ввода пароля",
            msg,
            SVG_CHECK if ok else SVG_INFO
        )

    def _on_tg_bot_screenshot_clicked(self):
        try:
            from PIL import ImageGrab
            ss = ImageGrab.grab()
            save_path = Path.home() / "Downloads" / f"screen_test_{int(time.time())}.png"
            ss.save(save_path)
            self.toast_requested.emit(
                "📸 Скриншот готов",
                f"Снимок экрана сохранен в Загрузки:\n{save_path.name}",
                SVG_CHECK
            )
        except Exception as e:
            self.toast_requested.emit("Ошибка скриншота", str(e), SVG_INFO)

    def _on_copy_master_password(self):
        pw = self.pw_badge.get_password() if hasattr(self, "pw_badge") else global_tg_bot_service.get_master_password()
        clipboard = QApplication.clipboard()
        if clipboard:
            clipboard.setText(pw)
        self.toast_requested.emit(
            "Пароль скопирован",
            "Мастер-пароль скопирован в буфер обмена Windows.",
            SVG_CHECK
        )

    def _on_edit_master_password(self):
        current_pw = self.pw_badge.get_password() if hasattr(self, "pw_badge") else global_tg_bot_service.get_master_password()
        dlg = ChangeMasterPasswordDialog(current_password=current_pw, parent=self)
        dlg.password_changed.connect(self._on_master_password_changed)
        dlg.exec()

    def _on_master_password_changed(self, new_pw: str):
        if hasattr(self, "pw_badge"):
            self.pw_badge.set_password(new_pw)
        self.toast_requested.emit(
            "Мастер-пароль изменен",
            f"Новый пароль «{new_pw}» успешно установлен для Telegram-бота.",
            SVG_CHECK
        )

    def _on_win_autostart_toggled(self, checked: bool):
        ok, msg = global_tg_bot_service.set_windows_autostart(checked)
        self.toast_requested.emit(
            "Автозагрузка Windows",
            msg,
            SVG_CHECK if ok else SVG_INFO
        )

    def _update_tg_bot_log_display(self, force: bool = False):
        if not hasattr(self, "tg_bot_log_layout"):
            return
        events = global_tg_bot_service.get_activity_log(limit=6)
        events_sig = [(e.get("time", ""), e.get("title", ""), e.get("status", "")) for e in events]
        if not force and getattr(self, "_last_tg_log_signature", None) == events_sig:
            return
        self._last_tg_log_signature = events_sig

        while self.tg_bot_log_layout.count():
            item = self.tg_bot_log_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        if not events:
            empty_lbl = QLabel("(Журнал пуст — активности Telegram-бота пока не зафиксировано)")
            empty_lbl.setStyleSheet("color: #64748b; font-size: 11px; font-style: italic; padding: 4px 0; background: transparent; border: none;")
            self.tg_bot_log_layout.addWidget(empty_lbl)
            return

        cat_colors = {
            "command": ("#34d399", "rgba(52, 211, 153, 0.12)", "⚡"),
            "system": ("#818cf8", "rgba(129, 140, 248, 0.12)", "⚙️"),
            "auth": ("#f472b6", "rgba(244, 114, 182, 0.12)", "🔐"),
            "bridge": ("#fbbf24", "rgba(251, 191, 36, 0.12)", "🔗"),
            "file": ("#2dd4bf", "rgba(45, 212, 191, 0.12)", "📁"),
        }

        for ev in events:
            row = QFrame()
            row.setStyleSheet("""
                QFrame {
                    background-color: #0B0C12;
                    border: 1px solid rgba(255, 255, 255, 0.08);
                    border-radius: 8px;
                }
            """)
            rlay = QHBoxLayout(row)
            rlay.setContentsMargins(10, 6, 10, 6)
            rlay.setSpacing(8)

            t_lbl = QLabel(f"[{ev.get('time', '')}]")
            t_lbl.setStyleSheet("color: #6B7280; font-size: 11px; font-family: 'JetBrains Mono', 'Consolas', monospace; border: none; background: transparent;")
            rlay.addWidget(t_lbl)

            cat = ev.get("category", "command").lower()
            fg, bg, icon = cat_colors.get(cat, ("#94a3b8", "rgba(148, 163, 184, 0.12)", "•"))
            c_badge = QLabel(f"{icon} {cat.upper()[:6]}")
            c_badge.setStyleSheet(f"color: {fg}; background-color: {bg}; border-radius: 4px; padding: 1px 6px; font-size: 10px; font-weight: 700; border: none;")
            rlay.addWidget(c_badge)

            title_text = ev.get("title", "")
            if ev.get("user"):
                title_text += f" ({ev.get('user')})"
            title_lbl = QLabel(title_text)
            title_lbl.setStyleSheet("color: #F1F5F9; font-size: 12px; font-weight: 500; border: none; background: transparent;")
            rlay.addWidget(title_lbl, 1)

            st = ev.get("status", "success")
            st_text = "✅ Успех" if st == "success" else ("ℹ️ Инфо" if st == "info" else ("⚠️ Внимание" if st == "warning" else "❌ Ошибка"))
            st_color = "#34D399" if st == "success" else ("#38bdf8" if st == "info" else ("#fbbf24" if st == "warning" else "#f87171"))
            s_lbl = QLabel(st_text)
            s_lbl.setStyleSheet(f"color: {st_color}; background-color: rgba(255, 255, 255, 0.05); border-radius: 999px; padding: 2px 8px; font-size: 10px; font-weight: 600; border: none;")
            rlay.addWidget(s_lbl)

            self.tg_bot_log_layout.addWidget(row)

    def _update_discord_log_display(self, force: bool = False):
        if not hasattr(self, "discord_log_layout"):
            return
        events = global_discord_service.get_activity_log(limit=6)
        events_sig = [(e.get("time", ""), e.get("title", ""), e.get("status", "")) for e in events]
        if not force and getattr(self, "_last_discord_log_signature", None) == events_sig:
            return
        self._last_discord_log_signature = events_sig

        while self.discord_log_layout.count():
            item = self.discord_log_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        if not events:
            empty_lbl = QLabel("(Журнал пуст — активности Discord-бота пока не зафиксировано)")
            empty_lbl.setStyleSheet("color: #64748b; font-size: 11px; font-style: italic; padding: 4px 0; background: transparent; border: none;")
            self.discord_log_layout.addWidget(empty_lbl)
            return

        cat_colors = {
            "music": ("#a855f7", "rgba(168, 85, 247, 0.15)", "🎵"),
            "voice": ("#38bdf8", "rgba(56, 189, 248, 0.15)", "🎙️"),
            "command": ("#34d399", "rgba(52, 211, 153, 0.15)", "⚡"),
            "bridge": ("#fbbf24", "rgba(251, 191, 36, 0.15)", "🔗"),
            "auth": ("#f472b6", "rgba(244, 114, 182, 0.15)", "🔐"),
            "system": ("#818cf8", "rgba(129, 140, 248, 0.15)", "⚙️"),
        }

        for ev in events:
            row = QFrame()
            row.setStyleSheet("""
                QFrame {
                    background-color: #0B0C12;
                    border: 1px solid rgba(255, 255, 255, 0.08);
                    border-radius: 8px;
                }
            """)
            rlay = QHBoxLayout(row)
            rlay.setContentsMargins(10, 6, 10, 6)
            rlay.setSpacing(8)

            t_lbl = QLabel(f"[{ev.get('time', '')}]")
            t_lbl.setStyleSheet("color: #6B7280; font-size: 11px; font-family: 'JetBrains Mono', 'Consolas', monospace; border: none; background: transparent;")
            rlay.addWidget(t_lbl)

            cat = ev.get("category", "command").lower()
            fg, bg, icon = cat_colors.get(cat, ("#94a3b8", "rgba(148, 163, 184, 0.15)", "•"))
            c_badge = QLabel(f"{icon} {cat.upper()[:6]}")
            c_badge.setStyleSheet(f"color: {fg}; background-color: {bg}; border-radius: 4px; padding: 1px 6px; font-size: 10px; font-weight: 700; border: none;")
            rlay.addWidget(c_badge)

            title_text = ev.get("title", "")
            loc = []
            if ev.get("user"):
                loc.append(ev.get("user"))
            if ev.get("server"):
                loc.append(ev.get("server"))
            if loc:
                title_text += f" ({', '.join(loc)})"

            title_lbl = QLabel(title_text)
            title_lbl.setStyleSheet("color: #F1F5F9; font-size: 12px; font-weight: 500; border: none; background: transparent;")
            rlay.addWidget(title_lbl, 1)

            st = ev.get("status", "success")
            st_text = "✅ Успех" if st == "success" else ("ℹ️ Инфо" if st == "info" else ("⚠️ Внимание" if st == "warning" else "❌ Ошибка"))
            st_color = "#34D399" if st == "success" else ("#38bdf8" if st == "info" else ("#fbbf24" if st == "warning" else "#f87171"))
            s_lbl = QLabel(st_text)
            s_lbl.setStyleSheet(f"color: {st_color}; background-color: rgba(255, 255, 255, 0.05); border-radius: 999px; padding: 2px 8px; font-size: 10px; font-weight: 600; border: none;")
            rlay.addWidget(s_lbl)

            self.discord_log_layout.addWidget(row)

    def _on_clear_tg_bot_log(self):
        global_tg_bot_service.clear_activity_log()
        self._update_tg_bot_log_display(force=True)
        self.toast_requested.emit("Журнал очищен", "История активности Telegram-бота очищена.", SVG_CHECK)

    def _on_clear_discord_log(self):
        global_discord_service.clear_activity_log()
        self._update_discord_log_display(force=True)
        self.toast_requested.emit("Журнал очищен", "История активности Discord-бота очищена.", SVG_CHECK)

    def _on_open_tg_log_file(self):
        p = global_tg_bot_service.get_activity_log_path()
        if p and Path(p).exists():
            try:
                os.startfile(str(p))
            except Exception as e:
                self.toast_requested.emit("Ошибка", f"Не удалось открыть файл: {e}", SVG_INFO)
        else:
            self.toast_requested.emit("Лог-файл", "Файл лога активности Telegram-бота еще не создан.", SVG_INFO)

    def _on_open_discord_log_file(self):
        p = global_discord_service.get_activity_log_path()
        if p and Path(p).exists():
            try:
                os.startfile(str(p))
            except Exception as e:
                self.toast_requested.emit("Ошибка", f"Не удалось открыть файл: {e}", SVG_INFO)
        else:
            self.toast_requested.emit("Лог-файл", "Файл лога активности Discord-бота еще не создан.", SVG_INFO)

    def _on_view_full_tg_log(self):
        dlg = BotActivityLogViewerDialog(bot_title="Telegram-бот NoiraLimai", bot_type="telegram", service=global_tg_bot_service, parent=self)
        dlg.exec()

    def _on_view_full_discord_log(self):
        dlg = BotActivityLogViewerDialog(bot_title="Discord-бот NoiraLimai", bot_type="discord", service=global_discord_service, parent=self)
        dlg.exec()

    def _toggle_gmail_pass_visibility(self):
        if self.gmail_pass_input.echoMode() == QLineEdit.Password:
            self.gmail_pass_input.setEchoMode(QLineEdit.Normal)
            self.toggle_gmail_pass_btn.setText("🔒")
        else:
            self.gmail_pass_input.setEchoMode(QLineEdit.Password)
            self.toggle_gmail_pass_btn.setText("👁️")

    def _on_tg_user_auth_clicked(self):
        phone = self.tg_phone_input.text().strip()
        dlg = TelegramAuthDialog(current_phone=phone, parent=self)
        dlg.auth_completed.connect(self._on_auth_completed)
        dlg.exec()

    def _on_auth_completed(self, user_info: dict):
        if user_info.get("phone"):
            self.tg_phone_input.setText(user_info["phone"])
            self.save_settings()
        self._update_tg_status_display()
        self.toast_requested.emit(
            "Вход выполнен",
            f"Telegram-аккаунт {user_info.get('name', '')} успешно подключен к NoiraLimai!",
            SVG_CHECK
        )

    def _update_gmail_badge(self, status: str, label: str = ""):
        if status in ("connected", "verified"):
            text = f"🟢 {label.upper() if label else 'ПОДКЛЮЧЕНО'}"
            style = """
                background-color: rgba(16, 185, 129, 0.15);
                border: 1px solid #10b981;
                border-radius: 6px;
                color: #34d399;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 0.6px;
                padding: 3px 10px;
            """
        elif status == "checking":
            text = "⏳ ПРОВЕРКА..."
            style = """
                background-color: rgba(245, 158, 11, 0.15);
                border: 1px solid #f59e0b;
                border-radius: 6px;
                color: #fbbf24;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 0.6px;
                padding: 3px 10px;
            """
        elif status == "error":
            text = f"🔴 {label.upper() if label else 'ОШИБКА АВТОРИЗАЦИИ'}"
            style = """
                background-color: rgba(244, 63, 94, 0.15);
                border: 1px solid #f43f5e;
                border-radius: 6px;
                color: #fb7185;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 0.6px;
                padding: 3px 10px;
            """
        else:
            text = "⚪ НЕ НАСТРОЕНО"
            style = """
                background-color: rgba(100, 116, 139, 0.15);
                border: 1px solid #64748b;
                border-radius: 6px;
                color: #94a3b8;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 0.6px;
                padding: 3px 10px;
            """
        self.gmail_badge.setText(text)
        self.gmail_badge.setStyleSheet(style)

    def _on_verify_gmail_clicked(self):
        email_addr = self.gmail_input.text().strip()
        app_password = self.gmail_pass_input.text().strip()

        if not email_addr:
            self.toast_requested.emit(
                "Почта Gmail",
                "Сначала введите ваш адрес @gmail.com",
                SVG_INFO
            )
            return

        if "@" not in email_addr:
            self.toast_requested.emit(
                "Неверный адрес",
                "Укажите корректный адрес электронной почты (например, name@gmail.com)",
                SVG_INFO
            )
            return

        if not app_password:
            self.toast_requested.emit(
                "Пароль приложения",
                "Введите 16-значный пароль приложения (App Password) из аккаунта Google",
                SVG_INFO
            )
            return

        self._update_gmail_badge("checking", "ПРОВЕРКА...")
        self.verify_gmail_btn.setEnabled(False)
        self.verify_gmail_btn.setText("⏳ Проверка подключения...")

        try:
            from gmail_service import GmailVerificationWorker
            self._gmail_verify_worker = GmailVerificationWorker(email_addr, app_password)
            self._gmail_verify_worker.result_ready.connect(self._on_gmail_verified)
            self._gmail_verify_worker.start()
        except Exception as e:
            self.verify_gmail_btn.setEnabled(True)
            self.verify_gmail_btn.setText("✉️ Проверить подключение")
            self._update_gmail_badge("error", "ОШИБКА")
            self.toast_requested.emit("Ошибка запуска проверки", str(e), SVG_INFO)

    def _on_gmail_verified(self, success: bool, message: str, unread_count: int):
        self.verify_gmail_btn.setEnabled(True)
        self.verify_gmail_btn.setText("✉️ Проверить подключение")

        if success:
            self._update_gmail_badge("connected", "ПОДКЛЮЧЕНО")
            self.mgr.update_gmail_status("connected", "Подключено")
            self.toast_requested.emit(
                "Gmail подключен",
                f"Подключение успешно! Непрочитанных писем в ящике: {unread_count}",
                SVG_GMAIL
            )
        else:
            self._update_gmail_badge("error", "ОШИБКА АВТОРИЗАЦИИ")
            self.mgr.update_gmail_status("error", "Ошибка авторизации")
            self.toast_requested.emit(
                "Ошибка подключения Gmail",
                message,
                SVG_INFO
            )

    def _on_check_gmail_now_clicked(self):
        email_addr = self.gmail_input.text().strip()
        app_password = self.gmail_pass_input.text().strip()

        if not email_addr or not app_password:
            self.toast_requested.emit(
                "Почта Gmail",
                "Сначала укажите адрес @gmail.com и пароль приложения",
                SVG_INFO
            )
            return

        self.check_gmail_now_btn.setEnabled(False)
        self.check_gmail_now_btn.setText("⏳ Проверка почты...")
        self._manual_new_emails_count = 0

        try:
            from gmail_service import GmailCheckWorker, load_seen_message_ids
            seen = load_seen_message_ids()
            self._gmail_check_worker = GmailCheckWorker(email_addr, app_password, seen)
            self._gmail_check_worker.new_emails_found.connect(self._on_new_emails_found)
            self._gmail_check_worker.check_finished.connect(self._on_manual_gmail_check_finished)
            self._gmail_check_worker.start()
        except Exception as e:
            self.check_gmail_now_btn.setEnabled(True)
            self.check_gmail_now_btn.setText("📨 Проверить почту сейчас")
            self.toast_requested.emit("Ошибка проверки почты", str(e), SVG_INFO)

    def _on_new_emails_found(self, new_emails: list):
        self._manual_new_emails_count = len(new_emails)
        for em in new_emails:
            self.new_email_received.emit(em)

    def _on_manual_gmail_check_finished(self, total_unread: int, err: str):
        self.check_gmail_now_btn.setEnabled(True)
        self.check_gmail_now_btn.setText("📨 Проверить почту сейчас")

        if err:
            self._update_gmail_badge("error", "ОШИБКА")
            self.toast_requested.emit("Ошибка при проверке почты", err, SVG_INFO)
        else:
            self._update_gmail_badge("connected", "ПОДКЛЮЧЕНО")
            if getattr(self, "_manual_new_emails_count", 0) > 0:
                self.toast_requested.emit(
                    "Новые письма Gmail",
                    f"Найдено новых писем: {self._manual_new_emails_count} (всего в ящике: {total_unread})",
                    SVG_GMAIL
                )
            else:
                self.toast_requested.emit(
                    "Проверка Gmail завершена",
                    f"Все входящие синхронизированы. Непрочитанных: {total_unread}. Фоновый мониторинг активен.",
                    SVG_GMAIL
                )
                self.manual_check_report.emit(
                    f"📨 **Проверка почты Gmail:**\n"
                    f"Все входящие письма синхронизированы. Всего непрочитанных в папке «Входящие»: **{total_unread}**.\n"
                    f"🟢 Фоновый мониторинг активен — при поступлении любого нового входящего письма NoiraLimai "
                    f"мгновенно уведомит вас всплывающим окном, карточкой в чате и звуковым сигналом."
                )

    def _on_save_gmail_clicked(self):
        email_addr = self.gmail_input.text().strip()
        app_password = self.gmail_pass_input.text().strip()
        interval_map = [1, 2, 5, 15, 30, 60]
        interval_idx = self.gmail_interval_combo.currentIndex()
        interval = interval_map[interval_idx] if 0 <= interval_idx < len(interval_map) else 2
        gmail_enabled = self.gmail_chk.isChecked()
        owner_username = self.gmail_tg_owner_input.text().strip()
        notify_dialog = self.gmail_notify_dialog_chk.isChecked()
        notify_tg = self.gmail_notify_tg_chk.isChecked()
        sound = self.gmail_sound_chk.isChecked()

        self.mgr.update_gmail(
            email=email_addr,
            app_password=app_password,
            check_interval_min=interval,
            enabled=gmail_enabled,
            owner_username=owner_username,
            notify_dialog=notify_dialog,
            notify_telegram=notify_tg,
            sound_enabled=sound,
            status="connected" if (email_addr and app_password) else "not_configured",
            status_label="Подключено" if (email_addr and app_password) else "Не настроено",
            auto_save=True
        )
        if email_addr and app_password:
            self._update_gmail_badge("connected", "ПОДКЛЮЧЕНО")
        self.settings_saved.emit()
        self.toast_requested.emit(
            "Настройки Gmail сохранены",
            f"Gmail: {'ВКЛ' if gmail_enabled else 'ВЫКЛ'}, интервал: {interval} мин, хозяин: {owner_username}",
            SVG_CHECK
        )

    def _on_gmail_instructions_clicked(self):
        dlg = GmailInstructionDialog(parent=self)
        dlg.exec()

    def _copy_gmail_passwords_link(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText("https://myaccount.google.com/apppasswords")
        self.toast_requested.emit(
            "Ссылка скопирована",
            "Ссылка myaccount.google.com/apppasswords скопирована в буфер обмена",
            SVG_CHECK
        )

    def _toggle_discord_token_visibility(self):
        if self.discord_token_input.echoMode() == QLineEdit.Password:
            self.discord_token_input.setEchoMode(QLineEdit.Normal)
            self.toggle_discord_token_btn.setText("🔒")
        else:
            self.discord_token_input.setEchoMode(QLineEdit.Password)
            self.toggle_discord_token_btn.setText("👁️")

    def _toggle_gemini_key_visibility(self):
        if self.gemini_key_input.echoMode() == QLineEdit.Password:
            self.gemini_key_input.setEchoMode(QLineEdit.Normal)
            self.toggle_gemini_key_btn.setText("🔒")
        else:
            self.gemini_key_input.setEchoMode(QLineEdit.Password)
            self.toggle_gemini_key_btn.setText("👁️")

    def _open_discord_dev_portal(self):
        import webbrowser
        webbrowser.open("https://discord.com/developers/applications")

    def _copy_discord_dev_portal_link(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText("https://discord.com/developers/applications")
        self.toast_requested.emit(
            "Ссылка скопирована",
            "Ссылка discord.com/developers/applications скопирована в буфер обмена",
            SVG_CHECK
        )

    def _on_discord_instruction_clicked(self):
        dlg = DiscordInstructionDialog(self)
        dlg.exec()

    def _on_discord_commands_clicked(self):
        dlg = DiscordCommandsDialog(self)
        dlg.exec()

    def _on_discord_win_autostart_changed(self, state: int):
        enable = bool(state)
        ok, msg = global_discord_service.set_windows_autostart(enable)
        self.toast_requested.emit(
            "Автозагрузка в Windows",
            msg,
            SVG_CHECK if ok else SVG_INFO
        )

    def _on_toggle_discord_bot_clicked(self):
        if global_discord_service.is_running():
            ok, msg = global_discord_service.stop_bot()
            self._update_discord_status_display(force=True)
            self.toast_requested.emit(
                "Discord-бот остановлен",
                msg,
                SVG_CHECK if ok else SVG_INFO
            )
        else:
            token = self.discord_token_input.text().strip()
            if not token:
                self.toast_requested.emit(
                    "Требуется токен",
                    "Сначала укажите Bot Token в поле настроек!",
                    SVG_INFO
                )
                return

            channel = self.discord_channel_input.text().strip()
            autostart = self.discord_autostart_app_chk.isChecked() if hasattr(self, "discord_autostart_app_chk") else False
            self.mgr.update_discord(token, channel, enabled=True, autostart=autostart, auto_save=True)

            self.toast_requested.emit("Запуск Discord-бота...", "Инициализация музыкального плеера и видео-сервера...", SVG_DISCORD)
            ok, msg = global_discord_service.start_bot()
            self._update_discord_status_display(force=True)
            if ok:
                self.toast_requested.emit("Discord-бот запущен", msg, SVG_DISCORD)
            else:
                self.toast_requested.emit("Ошибка запуска", msg, SVG_INFO)

    def _on_verify_discord_clicked(self):
        token = self.discord_token_input.text().strip()
        if not token:
            self.toast_requested.emit(
                "Discord интеграция",
                "Сначала укажите Discord Bot Token в поле настроек",
                SVG_INFO
            )
            return

        self.toast_requested.emit("Проверка токена...", "Запрос к Discord REST API...", SVG_DISCORD)
        ok, msg, data = global_discord_service.verify_token(token)
        if ok:
            bot_tag = data.get("username", "Bot")
            self.toast_requested.emit(
                "Токен подтвержден!",
                f"Успешное подключение к Discord API. Бот: {bot_tag}",
                SVG_CHECK
            )
        else:
            self.toast_requested.emit(
                "Ошибка проверки токена",
                msg,
                SVG_INFO
            )

    def _on_save_discord_clicked(self):
        token = self.discord_token_input.text().strip()
        channel = self.discord_channel_input.text().strip()
        enabled = self.discord_chk.isChecked()
        autostart = self.discord_autostart_app_chk.isChecked() if hasattr(self, "discord_autostart_app_chk") else False
        self.mgr.update_discord(token, channel, enabled=enabled, autostart=autostart, auto_save=False)
        ok = self.mgr.save()
        self._update_discord_status_display(force=True)
        if ok:
            self.settings_saved.emit()
            self.toast_requested.emit(
                "Discord сохранен",
                "Настройки Discord-бота успешно сохранены и синхронизированы",
                SVG_CHECK
            )
        else:
            self.toast_requested.emit("Ошибка сохранения", "Не удалось записать конфигурацию", SVG_INFO)

    def _update_discord_status_display(self, force: bool = False):
        if not hasattr(self, "discord_badge"):
            return

        running = global_discord_service.is_running()
        info = global_discord_service.get_process_info() if running else None
        current_pid = info.get("pid") if info else None
        state_key = (running, current_pid)

        # 1. Обновляем статус процесса и бейдж онлайна при изменении
        if force or getattr(self, "_last_discord_state_key", None) != state_key:
            self._last_discord_state_key = state_key
            token = self.discord_token_input.text().strip() if hasattr(self, "discord_token_input") else ""

            if running:
                pid_str = f" • PID {current_pid}" if current_pid else ""
                self.discord_badge.setText(f"🟢 ОНЛАЙН{pid_str}")
                self.discord_badge.setStyleSheet("""
                    background-color: rgba(34, 197, 94, 0.15);
                    border: 1px solid #22c55e;
                    border-radius: 6px;
                    color: #4ade80;
                    font-size: 10px;
                    font-weight: 800;
                    letter-spacing: 0.6px;
                    padding: 3px 10px;
                """)
                if hasattr(self, "discord_toggle_btn"):
                    self.discord_toggle_btn.setText("⏹️ Остановить бота")
                    self.discord_toggle_btn.setStyleSheet("""
                        QPushButton {
                            background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #b91c1c, stop:1 #ef4444);
                            border: 1px solid #f87171;
                            border-radius: 8px;
                            color: #ffffff;
                            font-size: 12px;
                            font-weight: 700;
                            padding: 0 16px;
                        }
                        QPushButton:hover {
                            background: #991b1b;
                            border: 1px solid #fca5a5;
                        }
                    """)
            else:
                if not token:
                    self.discord_badge.setText("🔒 НЕ НАСТРОЕНО")
                    self.discord_badge.setStyleSheet("""
                        background-color: rgba(100, 116, 139, 0.15);
                        border: 1px solid #64748b;
                        border-radius: 6px;
                        color: #94a3b8;
                        font-size: 10px;
                        font-weight: 800;
                        letter-spacing: 0.6px;
                        padding: 3px 10px;
                    """)
                else:
                    self.discord_badge.setText("⚪ ОСТАНОВЛЕН")
                    self.discord_badge.setStyleSheet("""
                        background-color: rgba(100, 116, 139, 0.15);
                        border: 1px solid #64748b;
                        border-radius: 6px;
                        color: #94a3b8;
                        font-size: 10px;
                        font-weight: 800;
                        letter-spacing: 0.6px;
                        padding: 3px 10px;
                    """)

                if hasattr(self, "discord_toggle_btn"):
                    self.discord_toggle_btn.setText("▶️ Запустить бота")
                    self.discord_toggle_btn.setStyleSheet("""
                        QPushButton {
                            background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #059669, stop:1 #10b981);
                            border: 1px solid #34d399;
                            border-radius: 8px;
                            color: #ffffff;
                            font-size: 12px;
                            font-weight: 700;
                            padding: 0 16px;
                        }
                        QPushButton:hover {
                            background: #047857;
                            border: 1px solid #6ee7b7;
                        }
                    """)

        if hasattr(self, "discord_pw_badge"):
            self.discord_pw_badge.set_password(global_discord_service.get_master_password())
        if hasattr(self, "discord_auth_count_lbl"):
            self.discord_auth_count_lbl.setText(f"👥 Доверенных аккаунтов: {len(global_discord_service.get_authorized_users())}")
            curr_hash = str(global_discord_service.get_authorized_users())
            if getattr(self, "_last_auth_users_hash", None) != curr_hash:
                self._refresh_discord_auth_list()

        # 2. Обновляем живое состояние Live Hub (музыка, громкость, голосовой канал)
        if hasattr(self, "discord_now_playing_lbl"):
            if running:
                st = global_discord_service.get_bridge_status()
                vc_conn = st.get("is_voice_connected", False)
                vc_name = st.get("voice_channel_name")
                if vc_conn and vc_name:
                    self.discord_voice_badge.setText(f"🎙️ Голос: {vc_name}")
                    self.discord_voice_badge.setStyleSheet("color: #34d399; font-size: 11px; font-weight: 600; background: rgba(52, 211, 153, 0.12); padding: 3px 8px; border-radius: 6px; border: 1px solid rgba(52, 211, 153, 0.25);")
                else:
                    self.discord_voice_badge.setText("🎙️ Голос: Не подключен")
                    self.discord_voice_badge.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600; background: rgba(255, 255, 255, 0.04); padding: 3px 8px; border-radius: 6px; border: 1px solid rgba(255, 255, 255, 0.06);")

                player = st.get("player", {})
                curr_title = player.get("title")
                is_p = player.get("is_playing", False)
                is_paused = player.get("is_paused", False)
                vol = player.get("volume", 50)
                dur = player.get("duration_str", "")

                if curr_title:
                    pfx = "⏸️ [Пауза] " if is_paused else "▶️ "
                    dur_str = f" ({dur})" if dur else ""
                    self.discord_now_playing_lbl.setText(f"{pfx}«{curr_title}»{dur_str}")
                    self.discord_now_playing_lbl.setStyleSheet("color: #38bdf8; font-size: 12px; font-weight: 600; background: transparent; border: none;")
                else:
                    self.discord_now_playing_lbl.setText("🎵 Ничего не воспроизводится")
                    self.discord_now_playing_lbl.setStyleSheet("color: #94a3b8; font-size: 12px; font-weight: 500; background: transparent; border: none;")

                import time
                now = time.time()
                is_dragging = hasattr(self, "discord_vol_slider") and self.discord_vol_slider.isSliderDown()
                is_recent = (now - getattr(self, "_last_user_vol_time", 0.0)) < 2.5
                has_pending = getattr(self, "_pending_discord_vol", None) is not None

                if not (is_dragging or is_recent or has_pending):
                    if hasattr(self, "discord_vol_slider"):
                        if self.discord_vol_slider.value() != vol:
                            self.discord_vol_slider.blockSignals(True)
                            self.discord_vol_slider.setValue(vol)
                            self.discord_vol_slider.blockSignals(False)
                    if hasattr(self, "discord_vol_lbl"):
                        self.discord_vol_lbl.setText(self._format_vol_text(vol))
            else:
                self.discord_voice_badge.setText("🎙️ Голос: Оффлайн")
                self.discord_voice_badge.setStyleSheet("color: #64748b; font-size: 11px; font-weight: 600; background: rgba(255, 255, 255, 0.04); padding: 3px 8px; border-radius: 6px; border: 1px solid rgba(255, 255, 255, 0.06);")
                self.discord_now_playing_lbl.setText("🎵 Бот выключен")
                self.discord_now_playing_lbl.setStyleSheet("color: #64748b; font-size: 12px; font-weight: 500; background: transparent; border: none;")

    def _on_discord_join_clicked(self):
        ok, msg = global_discord_service.join_voice()
        self.toast_requested.emit("Discord Голос", msg, SVG_DISCORD)

    def _on_discord_leave_clicked(self):
        ok, msg = global_discord_service.leave_voice()
        self.toast_requested.emit("Discord Голос", msg, SVG_DISCORD)

    def _on_discord_play_pause_clicked(self):
        st = global_discord_service.get_bridge_status()
        player = st.get("player", {})
        if player.get("is_paused"):
            ok, msg = global_discord_service.resume_music()
            self.toast_requested.emit("Discord Музыка", "Воспроизведение возобновлено", SVG_DISCORD)
        else:
            ok, msg = global_discord_service.pause_music()
            self.toast_requested.emit("Discord Музыка", "Музыка поставлена на паузу", SVG_DISCORD)

    def _on_discord_skip_clicked(self):
        ok, msg = global_discord_service.skip_music()
        self.toast_requested.emit("Discord Музыка", "Трек пропущен", SVG_DISCORD)

    def _on_discord_stop_clicked(self):
        ok, msg = global_discord_service.stop_music()
        self.toast_requested.emit("Discord Музыка", "Воспроизведение остановлено", SVG_DISCORD)

    def _format_vol_text(self, val: int) -> str:
        if val == 0:
            return "🔇 0%"
        elif val < 40:
            return f"🔉 {val}%"
        else:
            return f"🔊 {val}%"

    def _on_discord_volume_slider_changed(self, val: int):
        import time
        self._last_user_vol_time = time.time()
        self._pending_discord_vol = val
        if hasattr(self, "discord_vol_lbl"):
            self.discord_vol_lbl.setText(self._format_vol_text(val))
        if hasattr(self, "_vol_debounce_timer"):
            self._vol_debounce_timer.start(150)

    def _on_discord_volume_slider_released(self):
        self._flush_discord_volume()

    def _flush_discord_volume(self):
        val = getattr(self, "_pending_discord_vol", None)
        if val is not None:
            self._pending_discord_vol = None
            global_discord_service.set_volume(val)

    def _on_discord_play_input_submit(self):
        txt = self.discord_play_input.text().strip()
        if not txt:
            return
        if hasattr(self, "discord_now_playing_lbl"):
            self.discord_now_playing_lbl.setText(f"⏳ Поиск и запуск: «{txt}»...")
            self.discord_now_playing_lbl.setStyleSheet("color: #a78bfa; font-size: 12px; font-weight: 600; background: transparent; border: none;")
        ok, msg = global_discord_service.play_music(txt)
        self.discord_play_input.clear()
        self.toast_requested.emit("Discord Музыка", msg if ok else f"Ошибка: {msg}", SVG_DISCORD)
        QTimer.singleShot(1000, self._update_discord_status_display)
        QTimer.singleShot(2500, self._update_discord_status_display)

    def _on_discord_msg_input_submit(self):
        txt = self.discord_msg_input.text().strip()
        if not txt:
            return
        ok, msg = global_discord_service.send_message(txt)
        self.discord_msg_input.clear()
        self.toast_requested.emit("Discord Чат", f"Отправлено: {txt}", SVG_DISCORD)

    def _on_discord_cmd_submit(self):
        txt = self.discord_cmd_input.text().strip()
        if not txt:
            return
        ok, msg = global_discord_service.execute_command(txt)
        self.discord_cmd_input.clear()
        self.toast_requested.emit("Команда Discord", f"Передано: {txt}", SVG_DISCORD)

    def _on_quick_cmd_chip_clicked(self, cmd_val: str):
        self.discord_cmd_input.setText(cmd_val)
        self._on_discord_cmd_submit()

    def _on_add_discord_auth_clicked(self):
        txt = self.discord_add_auth_input.text().strip()
        if not txt:
            return
        ok, msg = global_discord_service.add_authorized_user(txt)
        if ok:
            self.discord_add_auth_input.clear()
            self._refresh_discord_auth_list()
            self.toast_requested.emit("Доверенный пользователь", msg, SVG_CHECK)
        else:
            self.toast_requested.emit("Добавление пользователя", msg, SVG_INFO)

    def _remove_discord_trusted_user(self, uid: int):
        ok, msg = global_discord_service.remove_authorized_user(uid)
        if ok:
            self._refresh_discord_auth_list()
            self.toast_requested.emit("Доступ отозван", msg, SVG_INFO)
        else:
            self.toast_requested.emit("Отзыв доступа", msg, SVG_INFO)

    def _refresh_discord_auth_list(self):
        if not hasattr(self, "discord_auth_list_layout"):
            return
        users = global_discord_service.get_authorized_users_detailed()
        self._last_auth_users_hash = str([u["id"] for u in users])

        while self.discord_auth_list_layout.count():
            item = self.discord_auth_list_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        if hasattr(self, "discord_auth_count_lbl"):
            self.discord_auth_count_lbl.setText(f"👥 Доверенных аккаунтов: {len(users)}")

        if not users:
            empty_lbl = QLabel("Список доверенных пользователей пуст. Введите ID выше или подтвердите мастер-пароль в Discord.")
            empty_lbl.setStyleSheet("color: #64748b; font-size: 11px; font-style: italic; padding: 4px 0; border: none; background: transparent;")
            self.discord_auth_list_layout.addWidget(empty_lbl)
            return

        for u in users:
            uid = u["id"]
            name = u["name"]
            is_owner = u["is_owner"]

            row = QFrame()
            row.setStyleSheet("""
                QFrame {
                    background-color: #0b0c14;
                    border: 1px solid #1f2133;
                    border-radius: 6px;
                }
                QFrame:hover {
                    border: 1px solid #3b3f5c;
                }
            """)
            r_layout = QHBoxLayout(row)
            r_layout.setContentsMargins(10, 5, 8, 5)
            r_layout.setSpacing(8)

            user_icon = QLabel("👤")
            user_icon.setStyleSheet("font-size: 12px; background: transparent; border: none;")
            r_layout.addWidget(user_icon)

            name_lbl = QLabel(f"<b>{name}</b> <span style='color: #64748b; font-size: 11px;'>(ID: {uid})</span>")
            name_lbl.setStyleSheet("color: #e2e8f0; font-size: 12px; background: transparent; border: none;")
            r_layout.addWidget(name_lbl)

            if is_owner:
                badge = QLabel("Владелец")
                badge.setStyleSheet("color: #a78bfa; background: rgba(167, 139, 250, 0.15); border: 1px solid rgba(167, 139, 250, 0.3); border-radius: 4px; font-size: 10px; font-weight: 700; padding: 1px 6px;")
                r_layout.addWidget(badge)

            r_layout.addStretch()

            del_btn = QPushButton("✕")
            del_btn.setFixedSize(22, 22)
            del_btn.setCursor(Qt.PointingHandCursor)
            del_btn.setToolTip(f"Отозвать статус доверенного пользователя у ID {uid}")
            del_btn.setStyleSheet("""
                QPushButton {
                    background-color: rgba(239, 68, 68, 0.12);
                    border: 1px solid rgba(239, 68, 68, 0.3);
                    border-radius: 11px;
                    color: #ef4444;
                    font-size: 12px;
                    font-weight: 700;
                    padding: 0;
                    margin: 0;
                }
                QPushButton:hover {
                    background-color: #ef4444;
                    border: 1px solid #f87171;
                    color: #ffffff;
                }
            """)
            del_btn.clicked.connect(lambda checked, user_id=uid: self._remove_discord_trusted_user(user_id))
            r_layout.addWidget(del_btn)

            self.discord_auth_list_layout.addWidget(row)

    def _on_reset_discord_auth_clicked(self):
        ok, msg = global_discord_service.reset_authorized_users()
        self._refresh_discord_auth_list()
        self.toast_requested.emit("Сброс сессий Discord", msg, SVG_INFO)

    def _update_gemini_badge(self, state: str):
        if not hasattr(self, "gemini_badge"):
            return
        if state == "verified":
            self.gemini_badge.setText("🟢 РАБОТАЕТ")
            self.gemini_badge.setStyleSheet("""
                background-color: rgba(34, 197, 94, 0.12);
                border: 1px solid #22c55e;
                border-radius: 6px;
                color: #4ade80;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 0.6px;
                padding: 3px 10px;
            """)
        elif state == "checking":
            self.gemini_badge.setText("⏳ ПРОВЕРКА...")
            self.gemini_badge.setStyleSheet("""
                background-color: rgba(56, 189, 248, 0.12);
                border: 1px solid #38bdf8;
                border-radius: 6px;
                color: #38bdf8;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 0.6px;
                padding: 3px 10px;
            """)
        elif state == "error":
            self.gemini_badge.setText("🔴 ОШИБКА КЛЮЧА")
            self.gemini_badge.setStyleSheet("""
                background-color: rgba(244, 63, 94, 0.12);
                border: 1px solid #f43f5e;
                border-radius: 6px;
                color: #fda4af;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 0.6px;
                padding: 3px 10px;
            """)
        elif state == "not_configured":
            self.gemini_badge.setText("🔒 НЕ НАСТРОЕН")
            self.gemini_badge.setStyleSheet("""
                background-color: rgba(148, 163, 184, 0.12);
                border: 1px solid #64748b;
                border-radius: 6px;
                color: #94a3b8;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 0.6px;
                padding: 3px 10px;
            """)
        else:
            self.gemini_badge.setText("⚙️ В РАЗРАБОТКЕ")
            self.gemini_badge.setStyleSheet("""
                background-color: rgba(245, 158, 11, 0.12);
                border: 1px solid #f59e0b;
                border-radius: 6px;
                color: #fbbf24;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 0.6px;
                padding: 3px 10px;
            """)

    def _on_verify_gemini_clicked(self):
        key = self.gemini_key_input.text().strip()
        if not key:
            self.toast_requested.emit(
                "Google Gemini API",
                "Сначала введите ваш персональный API-ключ Gemini",
                SVG_INFO
            )
            return

        self.verify_gemini_btn.setEnabled(False)
        self.verify_gemini_btn.setText("⏳ Проверка ключа в Google AI...")
        self._update_gemini_badge("checking")
        self.gemini_status_changed.emit("checking", "Проверка Gemini API Key...")

        self._gemini_worker = GeminiVerificationWorker(key, parent=self)
        self._gemini_worker.result_ready.connect(self._on_gemini_verification_result)
        self._gemini_worker.start()

    def _on_gemini_verification_result(self, ok: bool, message: str, state: str = ""):
        self.verify_gemini_btn.setEnabled(True)
        self.verify_gemini_btn.setText("✨ Проверить работоспособность ключа")

        if ok:
            self._update_gemini_badge("verified")
            self.gemini_chk.setChecked(True)
            if "gemini" in self.mgr.config:
                self.mgr.config["gemini"]["status"] = "verified"
                self.mgr.config["gemini"]["status_label"] = "Работает"
            self.save_settings()
            self.gemini_status_changed.emit("ready", message)
            self.toast_requested.emit(
                "Google Gemini API",
                message,
                SVG_CHECK
            )
        else:
            self._update_gemini_badge("error")
            if "gemini" in self.mgr.config:
                self.mgr.config["gemini"]["status"] = "error"
                self.mgr.config["gemini"]["status_label"] = "Ошибка ключа"
            self.gemini_status_changed.emit(state or "error", message)
            self.toast_requested.emit(
                "Google Gemini API",
                message,
                SVG_INFO
            )
