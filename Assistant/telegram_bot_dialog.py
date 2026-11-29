"""
telegram_bot_dialog.py — Диалоговое окно со справочником команд Telegram-бота управления ПК.
Отображает структурированный каталог всех 30+ системных команд с интерактивным поиском и фильтрацией.
"""

from typing import Optional

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QFrame, QScrollArea, QWidget, QSizePolicy
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QPixmap
from PySide6.QtSvg import QSvgRenderer

from telegram_bot_service import global_tg_bot_service, COMMAND_CATEGORIES

SVG_SEARCH = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>"""
SVG_CLOSE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>"""
SVG_BOT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="18" height="10" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4"/><line x1="8" y1="16" x2="8" y2="16"/><line x1="16" y1="16" x2="16" y2="16"/></svg>"""


def _render_svg(svg_code: str, color: str = "#38bdf8", size: int = 18) -> QPixmap:
    from PySide6.QtGui import QPainter
    renderer = QSvgRenderer(svg_code.encode("utf-8"))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
    painter.fillRect(pixmap.rect(), QColor(color))
    painter.end()
    return pixmap


class TelegramBotCommandsDialog(QDialog):
    """Интерактивный справочник 30+ команд Telegram-бота управления ПК."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Каталог команд Telegram-бота")
        self.setFixedSize(680, 620)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

        self._command_widgets = []
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        # Главный контейнер с темным фоном и скруглением
        main_frame = QFrame()
        main_frame.setStyleSheet("""
            QFrame#MainDialog {
                background-color: #0d0d16;
                border: 1.5px solid #282844;
                border-radius: 14px;
            }
        """)
        main_frame.setObjectName("MainDialog")
        layout = QVBoxLayout(main_frame)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(14)

        # ── Заголовок ────────────────────────────────────────────────────────
        header = QHBoxLayout()
        icon_lbl = QLabel()
        icon_lbl.setPixmap(_render_svg(SVG_BOT, "#c084fc", 24))
        header.addWidget(icon_lbl)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Каталог команд Telegram-бота управления ПК")
        title.setStyleSheet("color: #ffffff; font-size: 16px; font-weight: 700;")
        sub = QLabel("Более 30 системных команд: скриншоты, звук, программы, файлы и питание")
        sub.setStyleSheet("color: #94a3b8; font-size: 11px;")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        header.addLayout(title_box)

        header.addStretch()

        close_btn = QPushButton()
        close_btn.setFixedSize(28, 28)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setIcon(_render_svg(SVG_CLOSE, "#94a3b8", 16))
        close_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: 1px solid #28283c;
                border-radius: 6px;
            }
            QPushButton:hover {
                background-color: #262638;
                border: 1px solid #f43f5e;
            }
        """)
        close_btn.clicked.connect(self.accept)
        header.addWidget(close_btn)
        layout.addLayout(header)

        # ── Поле поиска ──────────────────────────────────────────────────────
        search_box = QHBoxLayout()
        search_box.setSpacing(8)

        search_icon = QLabel()
        search_icon.setPixmap(_render_svg(SVG_SEARCH, "#38bdf8", 18))
        search_box.addWidget(search_icon)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("🔍 Поиск команды (например: скриншот, звук, хром, статус, выключить)...")
        self.search_input.setFixedHeight(38)
        self.search_input.setStyleSheet("""
            QLineEdit {
                background-color: #141422;
                border: 1px solid #27273e;
                border-radius: 8px;
                padding: 4px 12px;
                color: #f1f5f9;
                font-size: 13px;
                font-weight: 500;
            }
            QLineEdit:focus {
                border: 1.5px solid #38bdf8;
                background-color: #171728;
            }
        """)
        self.search_input.textChanged.connect(self._on_search_changed)
        search_box.addWidget(self.search_input)
        layout.addLayout(search_box)

        # ── Список команд со скроллом ────────────────────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("""
            QScrollArea {
                background: transparent;
                border: none;
            }
            QScrollBar:vertical {
                background-color: #10101a;
                width: 6px;
                margin: 0;
            }
            QScrollBar::handle:vertical {
                background-color: #2b2b42;
                border-radius: 3px;
                min-height: 20px;
            }
            QScrollBar::handle:vertical:hover {
                background-color: #38bdf8;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0;
            }
        """)

        container = QWidget()
        container_layout = QVBoxLayout(container)
        container_layout.setContentsMargins(0, 4, 8, 4)
        container_layout.setSpacing(16)

        categories = global_tg_bot_service.get_command_categories()
        for cat_name, commands in categories.items():
            cat_frame = QFrame()
            cat_frame.setStyleSheet("""
                QFrame {
                    background-color: #12121e;
                    border: 1px solid #1f1f32;
                    border-radius: 10px;
                }
            """)
            cat_layout = QVBoxLayout(cat_frame)
            cat_layout.setContentsMargins(14, 12, 14, 12)
            cat_layout.setSpacing(10)

            cat_header = QLabel(cat_name)
            cat_header.setStyleSheet("color: #38bdf8; font-size: 13px; font-weight: 800; border: none; background: transparent;")
            cat_layout.addWidget(cat_header)

            cat_widgets = []
            for name, trigger, desc in commands:
                cmd_item = QFrame()
                cmd_item.setStyleSheet("""
                    QFrame {
                        background-color: #161626;
                        border: 1px solid #24243a;
                        border-radius: 6px;
                    }
                    QFrame:hover {
                        border: 1px solid #38bdf8;
                        background-color: #18182c;
                    }
                """)
                c_lay = QVBoxLayout(cmd_item)
                c_lay.setContentsMargins(10, 8, 10, 8)
                c_lay.setSpacing(4)

                top_row = QHBoxLayout()
                t_lbl = QLabel(name)
                t_lbl.setStyleSheet("color: #ffffff; font-size: 12px; font-weight: 700; background: transparent; border: none;")
                top_row.addWidget(t_lbl)

                top_row.addStretch()

                trig_lbl = QLabel(trigger)
                trig_lbl.setStyleSheet("""
                    background-color: rgba(168, 85, 247, 0.15);
                    border: 1px solid #a855f7;
                    border-radius: 4px;
                    color: #c084fc;
                    font-size: 10px;
                    font-weight: 700;
                    padding: 2px 8px;
                """)
                top_row.addWidget(trig_lbl)
                c_lay.addLayout(top_row)

                d_lbl = QLabel(desc)
                d_lbl.setWordWrap(True)
                d_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; background: transparent; border: none;")
                c_lay.addWidget(d_lbl)

                cat_layout.addWidget(cmd_item)
                cat_widgets.append((name, trigger, desc, cmd_item))

            container_layout.addWidget(cat_frame)
            self._command_widgets.append((cat_header, cat_frame, cat_widgets))

        container_layout.addStretch()
        scroll.setWidget(container)
        layout.addWidget(scroll, 1)

        # ── Нижняя плашка (Мастер-пароль + Закрыть) ──────────────────────────
        footer = QHBoxLayout()
        footer.setSpacing(10)

        pw_label = QLabel(f"🔑 <b>Мастер-пароль подтверждения:</b> <code style='color:#38bdf8;'>{global_tg_bot_service.get_master_password()}</code>")
        pw_label.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        footer.addWidget(pw_label)

        footer.addStretch()

        close_action_btn = QPushButton("Понятно, закрыть")
        close_action_btn.setCursor(Qt.PointingHandCursor)
        close_action_btn.setFixedHeight(34)
        close_action_btn.setStyleSheet("""
            QPushButton {
                background-color: #1e1e30;
                border: 1px solid #38bdf8;
                border-radius: 6px;
                color: #38bdf8;
                font-size: 12px;
                font-weight: 700;
                padding: 0 16px;
            }
            QPushButton:hover {
                background-color: #38bdf8;
                color: #0b0b0e;
            }
        """)
        close_action_btn.clicked.connect(self.accept)
        footer.addWidget(close_action_btn)
        layout.addLayout(footer)

        root.addWidget(main_frame)

    def _on_search_changed(self, text: str):
        query = text.strip().lower()
        for cat_header, cat_frame, cat_widgets in self._command_widgets:
            any_visible = False
            for name, trigger, desc, widget in cat_widgets:
                matches = not query or (query in name.lower() or query in trigger.lower() or query in desc.lower())
                widget.setVisible(matches)
                if matches:
                    any_visible = True
            cat_frame.setVisible(any_visible)


# ─────────────────────────────────────────────────────────────────────────────
#  Интерактивный бэйдж пароля со скрытием и показом при наведении (Hover)
# ─────────────────────────────────────────────────────────────────────────────

class HoverPasswordBadge(QLabel):
    """
    Интерактивный бэйдж мастер-пароля:
    - По умолчанию скрыт точками (••••••••••••••)
    - При наведении курсора (hover) отображает настоящий пароль
    - При уходе курсора мгновенно скрывается обратно
    """
    def __init__(self, password: str = "", parent=None):
        super().__init__(parent)
        self._password = password or ""
        self._is_hovered = False
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Наведите курсор, чтобы увидеть пароль")
        self._apply_style()
        self._update_display()

    def set_password(self, password: str):
        self._password = password or ""
        self._update_display()

    setPassword = set_password

    def get_password(self) -> str:
        return self._password

    getPassword = get_password

    def _apply_style(self):
        if not self._password:
            self.setStyleSheet("""
                QLabel {
                    background-color: rgba(244, 63, 94, 0.12);
                    border: 1px dashed #f43f5e;
                    border-radius: 6px;
                    color: #fda4af;
                    font-size: 11px;
                    font-weight: 700;
                    padding: 4px 10px;
                }
                QLabel:hover {
                    background-color: rgba(244, 63, 94, 0.22);
                    border: 1px solid #f43f5e;
                    color: #ffffff;
                }
            """)
        else:
            self.setStyleSheet("""
                QLabel {
                    background-color: #1a1a2e;
                    border: 1px solid #8b5cf6;
                    border-radius: 6px;
                    color: #c084fc;
                    font-family: Consolas, 'Courier New', monospace;
                    font-size: 13px;
                    font-weight: 700;
                    padding: 4px 12px;
                    letter-spacing: 1px;
                }
                QLabel:hover {
                    background-color: #261c3e;
                    border: 1.5px solid #a855f7;
                    color: #ffffff;
                }
            """)

    def _update_display(self):
        self._apply_style()
        if not self._password:
            self.setText("⚠️ НЕ УСТАНОВЛЕН")
            self.setToolTip("Мастер-пароль сброшен. Нажмите «Задать пароль» для установки.")
            return

        self.setToolTip("Наведите курсор, чтобы увидеть пароль")
        if self._is_hovered:
            self.setText(self._password)
        else:
            dot_count = max(8, len(self._password))
            self.setText("• " * (dot_count // 2 + 3))

    def enterEvent(self, event):
        self._is_hovered = True
        self._update_display()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._is_hovered = False
        self._update_display()
        super().leaveEvent(event)


# ─────────────────────────────────────────────────────────────────────────────
#  Модальное окно для смены мастер-пароля
# ─────────────────────────────────────────────────────────────────────────────

SVG_KEY = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m21 2-2 2m-1.5 1.5L14 9l-1.5-1.5L11 9l-1.5-1.5L8 9l-1.5-1.5L2 12l5 5 1.5-1.5L10 14l1.5 1.5L13 14l1.5 1.5L16 14l4.5-4.5a3 3 0 0 0 0-4.24l-1-1Z"/></svg>"""

class ChangeMasterPasswordDialog(QDialog):
    """Модальное окно для изменения мастер-пароля Telegram-бота."""
    password_changed = Signal(str)

    def __init__(self, current_password: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Смена мастер-пароля")
        self.setFixedSize(480, 280)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._current_pw = current_password
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        main_frame = QFrame()
        main_frame.setStyleSheet("""
            QFrame#DialogFrame {
                background-color: #0d0d16;
                border: 1.5px solid #38bdf8;
                border-radius: 12px;
            }
        """)
        main_frame.setObjectName("DialogFrame")
        layout = QVBoxLayout(main_frame)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(_render_svg(SVG_KEY, "#38bdf8", 22))
        hdr.addWidget(icon)

        t_box = QVBoxLayout()
        t_box.setSpacing(2)
        title = QLabel("Смена мастер-пароля")
        title.setStyleSheet("color: #ffffff; font-size: 15px; font-weight: 700;")
        sub = QLabel("Пароль подтверждения прав управления ПК через Telegram")
        sub.setStyleSheet("color: #94a3b8; font-size: 11px;")
        t_box.addWidget(title)
        t_box.addWidget(sub)
        hdr.addLayout(t_box)
        hdr.addStretch()

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(26, 26)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: 1px solid #28283c;
                border-radius: 6px;
                color: #94a3b8;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #f43f5e;
                color: #ffffff;
                border: 1px solid #f43f5e;
            }
        """)
        close_btn.clicked.connect(self.reject)
        hdr.addWidget(close_btn)
        layout.addLayout(hdr)

        # Input label
        lbl = QLabel("Новый мастер-пароль:")
        lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600;")
        layout.addWidget(lbl)

        # Input + toggle row
        input_row = QHBoxLayout()
        input_row.setSpacing(6)

        self.pw_input = QLineEdit()
        self.pw_input.setText(self._current_pw)
        self.pw_input.setPlaceholderText("Введите новый пароль (минимум 4 символа)...")
        self.pw_input.setFixedHeight(38)
        self.pw_input.setEchoMode(QLineEdit.Password)
        self.pw_input.setStyleSheet("""
            QLineEdit {
                background-color: #141422;
                border: 1px solid #27273e;
                border-radius: 8px;
                padding: 4px 12px;
                color: #f1f5f9;
                font-size: 13px;
                font-weight: 600;
            }
            QLineEdit:focus {
                border: 1.5px solid #38bdf8;
                background-color: #171728;
            }
        """)
        input_row.addWidget(self.pw_input, 1)

        self.toggle_btn = QPushButton("👁️")
        self.toggle_btn.setFixedSize(38, 38)
        self.toggle_btn.setCursor(Qt.PointingHandCursor)
        self.toggle_btn.setStyleSheet("""
            QPushButton {
                background-color: #141422;
                border: 1px solid #27273e;
                border-radius: 8px;
                color: #94a3b8;
                font-size: 14px;
            }
            QPushButton:hover {
                border: 1px solid #38bdf8;
                color: #ffffff;
            }
        """)
        self.toggle_btn.clicked.connect(self._toggle_eye)
        input_row.addWidget(self.toggle_btn)
        layout.addLayout(input_row)

        # Error / Hint label
        self.hint_label = QLabel("Минимум 4 символа без пробелов. Запомните или сохраните новый пароль.")
        self.hint_label.setStyleSheet("color: #64748b; font-size: 11px;")
        layout.addWidget(self.hint_label)

        # Action Buttons
        btn_box = QHBoxLayout()
        btn_box.setSpacing(10)
        btn_box.addStretch()

        cancel_btn = QPushButton("Отмена")
        cancel_btn.setCursor(Qt.PointingHandCursor)
        cancel_btn.setFixedHeight(34)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #141422;
                border: 1px solid #28283c;
                border-radius: 8px;
                color: #94a3b8;
                font-size: 12px;
                font-weight: 600;
                padding: 0 16px;
            }
            QPushButton:hover {
                background-color: #1d1d2c;
                color: #ffffff;
            }
        """)
        cancel_btn.clicked.connect(self.reject)
        btn_box.addWidget(cancel_btn)

        save_btn = QPushButton("💾 Сохранить пароль")
        save_btn.setCursor(Qt.PointingHandCursor)
        save_btn.setFixedHeight(34)
        save_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0284c7, stop:1 #2563eb);
                border: 1px solid #38bdf8;
                border-radius: 8px;
                color: #ffffff;
                font-size: 12px;
                font-weight: 700;
                padding: 0 20px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0369a1, stop:1 #1d4ed8);
            }
        """)
        save_btn.clicked.connect(self._on_save_clicked)
        btn_box.addWidget(save_btn)

        layout.addLayout(btn_box)
        root.addWidget(main_frame)

    def _toggle_eye(self):
        if self.pw_input.echoMode() == QLineEdit.Password:
            self.pw_input.setEchoMode(QLineEdit.Normal)
            self.toggle_btn.setText("🔒")
        else:
            self.pw_input.setEchoMode(QLineEdit.Password)
            self.toggle_btn.setText("👁️")

    def _on_save_clicked(self):
        new_pw = self.pw_input.text().strip()
        ok, msg = global_tg_bot_service.set_master_password(new_pw)
        if not ok:
            self.hint_label.setText(f"⚠️ {msg}")
            self.hint_label.setStyleSheet("color: #f43f5e; font-size: 11px; font-weight: 600;")
            return

        self.password_changed.emit(new_pw)
        self.accept()


# ─────────────────────────────────────────────────────────────────────────────
#  Модальное окно авторизации ВТОРОГО Telegram-аккаунта (Бот управления ПК)
# ─────────────────────────────────────────────────────────────────────────────

SVG_BOT_ICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 8V4H8"/><rect width="16" height="12" x="4" y="8" rx="2"/><path d="M2 14h2"/><path d="M20 14h2"/><path d="M15 13v2"/><path d="M9 13v2"/></svg>"""

class TelegramBotAuthDialog(QDialog):
    """Модальное окно для привязки второго аккаунта Telegram для бота управления ПК."""
    auth_completed = Signal(dict)

    def __init__(self, current_phone: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Привязка второго Telegram-аккаунта (Бот управления ПК)")
        self.setFixedSize(580, 570)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._phone_code_hash: Optional[str] = None
        self._setup_ui(current_phone)

    def _setup_ui(self, initial_phone: str):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        main_frame = QFrame()
        main_frame.setStyleSheet("""
            QFrame#AuthDialogFrame {
                background-color: #0d0d16;
                border: 1.5px solid #a855f7;
                border-radius: 12px;
            }
        """)
        main_frame.setObjectName("AuthDialogFrame")
        layout = QVBoxLayout(main_frame)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(_render_svg(SVG_BOT_ICON, "#c084fc", 24))
        hdr.addWidget(icon)

        t_box = QVBoxLayout()
        t_box.setSpacing(2)
        title = QLabel("Привязка второго аккаунта Telegram")
        title.setStyleSheet("color: #ffffff; font-size: 15px; font-weight: 700;")
        sub = QLabel("Отдельный аккаунт для бота управления ПК со смартфона")
        sub.setStyleSheet("color: #94a3b8; font-size: 11px;")
        t_box.addWidget(title)
        t_box.addWidget(sub)
        hdr.addLayout(t_box)
        hdr.addStretch()

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(26, 26)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: 1px solid #28283c;
                border-radius: 6px;
                color: #94a3b8;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #f43f5e;
                color: #ffffff;
                border: 1px solid #f43f5e;
            }
        """)
        close_btn.clicked.connect(self.reject)
        hdr.addWidget(close_btn)
        layout.addLayout(hdr)

        # Info Box
        info = QLabel(
            "ℹ️ <b>Важно:</b> Бот запускается на компьютере от имени <b>второго аккаунта</b>. "
            "Со своего личного Telegram вы будете отправлять команды («Скриншот», «Статус», «Выключи ПК») в диалог с этим вторым аккаунтом."
        )
        info.setWordWrap(True)
        info.setStyleSheet("""
            background-color: #151224;
            border: 1px solid #2b1f48;
            border-radius: 8px;
            color: #d8b4fe;
            font-size: 11px;
            padding: 8px 12px;
            line-height: 1.4;
        """)
        layout.addWidget(info)

        # Шаг 1: Телефон
        p_lbl = QLabel("1. Номер телефона второго аккаунта (+7...):")
        p_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px; font-weight: 600;")
        layout.addWidget(p_lbl)

        p_row = QHBoxLayout()
        p_row.setSpacing(8)

        self.phone_input = QLineEdit()
        self.phone_input.setPlaceholderText("+79991234567")
        self.phone_input.setText(initial_phone or "")
        self.phone_input.setFixedHeight(36)
        self.phone_input.setStyleSheet("""
            QLineEdit {
                background-color: #141422;
                border: 1px solid #27273e;
                border-radius: 8px;
                padding: 4px 12px;
                color: #f1f5f9;
                font-size: 13px;
                font-weight: 600;
            }
            QLineEdit:focus {
                border: 1.5px solid #a855f7;
                background-color: #18152b;
            }
        """)
        p_row.addWidget(self.phone_input, 2)

        self.send_code_btn = QPushButton("Получить код")
        self.send_code_btn.setCursor(Qt.PointingHandCursor)
        self.send_code_btn.setFixedHeight(36)
        self.send_code_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(168, 85, 247, 0.15);
                border: 1px solid #a855f7;
                border-radius: 8px;
                color: #c084fc;
                font-size: 12px;
                font-weight: 700;
                padding: 0 12px;
            }
            QPushButton:hover {
                background-color: #a855f7;
                color: #ffffff;
            }
        """)
        self.send_code_btn.clicked.connect(self._on_send_code_clicked)
        p_row.addWidget(self.send_code_btn, 1)
        layout.addLayout(p_row)

        # Шаг 2: Код из Telegram
        c_lbl = QLabel("2. Одноразовый код из Telegram:")
        c_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px; font-weight: 600;")
        layout.addWidget(c_lbl)

        self.code_input = QLineEdit()
        self.code_input.setPlaceholderText("Код подтверждения (например: 54321)")
        self.code_input.setFixedHeight(36)
        self.code_input.setStyleSheet("""
            QLineEdit {
                background-color: #141422;
                border: 1px solid #27273e;
                border-radius: 8px;
                padding: 4px 12px;
                color: #f1f5f9;
                font-size: 13px;
                font-weight: 600;
            }
            QLineEdit:focus {
                border: 1.5px solid #a855f7;
                background-color: #18152b;
            }
        """)
        layout.addWidget(self.code_input)

        # Шаг 3: 2FA пароль
        pass_lbl = QLabel("3. Облачный 2FA пароль (если включен на аккаунте):")
        pass_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px; font-weight: 600;")
        layout.addWidget(pass_lbl)

        self.pass_input = QLineEdit()
        self.pass_input.setPlaceholderText("Введите двухфакторный пароль (если требуется)")
        self.pass_input.setEchoMode(QLineEdit.Password)
        self.pass_input.setFixedHeight(36)
        self.pass_input.setStyleSheet("""
            QLineEdit {
                background-color: #141422;
                border: 1px solid #27273e;
                border-radius: 8px;
                padding: 4px 12px;
                color: #f1f5f9;
                font-size: 13px;
                font-weight: 600;
            }
            QLineEdit:focus {
                border: 1.5px solid #a855f7;
                background-color: #18152b;
            }
        """)
        layout.addWidget(self.pass_input)

        # Статус
        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
        layout.addWidget(self.status_lbl)

        layout.addStretch()

        # ── Кнопки управления ────────────────────────────────────────────────
        sep_btn = QFrame()
        sep_btn.setFrameShape(QFrame.HLine)
        sep_btn.setStyleSheet("border: none; border-top: 1px solid #1f1b32; margin: 2px 0;")
        layout.addWidget(sep_btn)

        # 1. Основные действия (Отмена / Подтвердить вход)
        btn_box = QHBoxLayout()
        btn_box.setSpacing(12)

        cancel_btn = QPushButton("Отмена")
        cancel_btn.setCursor(Qt.PointingHandCursor)
        cancel_btn.setFixedHeight(38)
        cancel_btn.setMinimumWidth(110)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #141422;
                border: 1px solid #28283c;
                border-radius: 8px;
                color: #94a3b8;
                font-size: 12px;
                font-weight: 600;
                padding: 0 16px;
            }
            QPushButton:hover {
                background-color: #1d1d2c;
                color: #ffffff;
            }
        """)
        cancel_btn.clicked.connect(self.reject)
        btn_box.addWidget(cancel_btn)

        confirm_btn = QPushButton("✅ Подтвердить вход")
        confirm_btn.setCursor(Qt.PointingHandCursor)
        confirm_btn.setFixedHeight(38)
        confirm_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        confirm_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #7c3aed, stop:1 #9333ea);
                border: 1px solid #c084fc;
                border-radius: 8px;
                color: #ffffff;
                font-size: 12px;
                font-weight: 700;
                padding: 0 20px;
                min-width: 180px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #6d28d9, stop:1 #7e22ce);
            }
        """)
        confirm_btn.clicked.connect(self._on_confirm_clicked)
        btn_box.addWidget(confirm_btn, 1)

        layout.addLayout(btn_box)

        # 2. Альтернативный вход через официальную консоль
        console_row = QHBoxLayout()
        console_btn = QPushButton("🖥️ Открыть консоль Windows для альтернативного входа (StartConsole.bat)")
        console_btn.setCursor(Qt.PointingHandCursor)
        console_btn.setFixedHeight(32)
        console_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        console_btn.setStyleSheet("""
            QPushButton {
                background-color: #12101e;
                border: 1px dashed #352854;
                border-radius: 6px;
                color: #a78bfa;
                font-size: 11px;
                font-weight: 600;
                padding: 0 12px;
            }
            QPushButton:hover {
                background-color: #1d1730;
                border: 1px solid #a855f7;
                color: #ffffff;
            }
        """)
        console_btn.clicked.connect(self._on_console_login_clicked)
        console_row.addWidget(console_btn)
        layout.addLayout(console_row)

        root.addWidget(main_frame)

    def _on_send_code_clicked(self):
        phone = self.phone_input.text().strip()
        if not phone or len(phone) < 10:
            self.status_lbl.setText("❌ Введите корректный номер телефона второго аккаунта (+7...)")
            self.status_lbl.setStyleSheet("color: #f43f5e; font-size: 11px;")
            return

        self.status_lbl.setText("⏳ Отправка запроса в Telegram...")
        self.status_lbl.setStyleSheet("color: #38bdf8; font-size: 11px;")
        self.send_code_btn.setEnabled(False)

        ok, msg, code_hash = global_tg_bot_service.request_bot_login_code(phone)
        self.send_code_btn.setEnabled(True)

        if ok:
            self._phone_code_hash = code_hash
            self.status_lbl.setText(f"✅ {msg}")
            self.status_lbl.setStyleSheet("color: #22c55e; font-size: 11px;")
            self.code_input.setFocus()
        else:
            self.status_lbl.setText(f"❌ {msg}")
            self.status_lbl.setStyleSheet("color: #f43f5e; font-size: 11px;")

    def _on_confirm_clicked(self):
        phone = self.phone_input.text().strip()
        code = self.code_input.text().strip()
        pwd = self.pass_input.text().strip() or None

        if not code:
            self.status_lbl.setText("❌ Введите код подтверждения из Telegram")
            self.status_lbl.setStyleSheet("color: #f43f5e; font-size: 11px;")
            return

        self.status_lbl.setText("⏳ Проверка кода и вход...")
        self.status_lbl.setStyleSheet("color: #38bdf8; font-size: 11px;")

        ok, msg, user_info = global_tg_bot_service.submit_bot_login_code(phone, code, self._phone_code_hash, pwd)
        if ok and user_info:
            self.status_lbl.setText(f"🎉 {msg}")
            self.status_lbl.setStyleSheet("color: #22c55e; font-size: 11px;")
            self.auth_completed.emit(user_info)
            self.accept()
        else:
            if "REQUIRES_2FA_PASSWORD" in msg:
                self.status_lbl.setText("🔑 На аккаунте включен 2FA пароль. Введите его в поле 3.")
                self.status_lbl.setStyleSheet("color: #fbbf24; font-size: 11px;")
                self.pass_input.setFocus()
            else:
                self.status_lbl.setText(f"❌ {msg}")
                self.status_lbl.setStyleSheet("color: #f43f5e; font-size: 11px;")

    def _on_console_login_clicked(self):
        ok, msg = global_tg_bot_service.start_bot_console_auth()
        if ok:
            self.status_lbl.setText(f"🖥️ {msg}")
            self.status_lbl.setStyleSheet("color: #38bdf8; font-size: 11px;")
            self.accept()
        else:
            self.status_lbl.setText(f"❌ {msg}")
            self.status_lbl.setStyleSheet("color: #f43f5e; font-size: 11px;")
