"""
Assistant/telegram_bot_dialog.py — Диалоговые окна и виджеты Telegram-бота управления ПК (OLED spec).
"""

from __future__ import annotations

import re
from typing import Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from smooth_scroll import SmoothScrollArea
from telegram_bot_service import global_tg_bot_service
from ui_theme import (
    SVG_BOT,
    SVG_CHECK,
    SVG_EYE,
    SVG_EYE_OFF,
    SVG_INFO,
    SVG_KEY,
    SVG_SEARCH,
    SVG_TERMINAL,
    SVG_X,
    create_svg_icon,
    svg_to_pixmap,
)

_EMOJI_STRIP_RE = re.compile(
    r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u23F0-\u23FF\u25AA-\u25FF\u2B00-\u2BFF]+"
)


def _clean(text: str) -> str:
    return _EMOJI_STRIP_RE.sub("", text or "").strip()


class TelegramBotCommandsDialog(QDialog):
    """Интерактивный справочник 30+ команд Telegram-бота управления ПК."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Каталог команд Telegram-бота")
        self.setFixedSize(680, 620)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._command_widgets = []
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        main_frame = QFrame()
        main_frame.setObjectName("MainDialog")
        main_frame.setStyleSheet(
            "QFrame#MainDialog { background-color: #050507; border: 1px solid #22222A; border-radius: 14px; }"
        )
        layout = QVBoxLayout(main_frame)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(10)
        icon_lbl = QLabel()
        icon_lbl.setFixedSize(22, 22)
        icon_lbl.setPixmap(svg_to_pixmap(SVG_BOT, "#8B5CF6", 20))
        header.addWidget(icon_lbl)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Каталог команд Telegram-бота управления ПК")
        title.setProperty("role", "h2")
        sub = QLabel("Системные команды: скриншоты, звук, программы, файлы и питание")
        sub.setProperty("role", "caption")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        header.addLayout(title_box)
        header.addStretch()

        close_btn = QPushButton()
        close_btn.setProperty("variant", "ghost")
        close_btn.setFixedSize(28, 28)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setIcon(create_svg_icon(SVG_X, "#71717A", "#F4F4F5", 14))
        close_btn.setIconSize(QSize(14, 14))
        close_btn.clicked.connect(self.accept)
        header.addWidget(close_btn)
        layout.addLayout(header)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Поиск команды (например: скриншот, звук, хром, статус, выключить)...")
        self.search_input.setFixedHeight(36)
        self.search_input.addAction(
            create_svg_icon(SVG_SEARCH, "#71717A", "#71717A", 14),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.search_input.textChanged.connect(self._on_search_changed)
        layout.addWidget(self.search_input)

        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("background: transparent; border: none;")

        container = QWidget()
        container.setStyleSheet("background: transparent;")
        container_layout = QVBoxLayout(container)
        container_layout.setContentsMargins(0, 4, 6, 4)
        container_layout.setSpacing(12)

        categories = global_tg_bot_service.get_command_categories()
        for cat_name, commands in categories.items():
            cat_frame = QFrame()
            cat_frame.setProperty("variant", "card")
            cat_layout = QVBoxLayout(cat_frame)
            cat_layout.setContentsMargins(14, 12, 14, 12)
            cat_layout.setSpacing(8)

            cat_header = QLabel(_clean(cat_name))
            cat_header.setStyleSheet(
                "color: #8B5CF6; font-size: 12px; font-weight: 700; border: none; background: transparent;"
            )
            cat_layout.addWidget(cat_header)

            cat_widgets = []
            for name, trigger, desc in commands:
                cmd_item = QFrame()
                cmd_item.setStyleSheet(
                    "QFrame { background-color: #08080A; border: 1px solid #18181D; border-radius: 8px; }"
                    "QFrame:hover { border: 1px solid #272730; background-color: #121217; }"
                )
                c_lay = QVBoxLayout(cmd_item)
                c_lay.setContentsMargins(10, 8, 10, 8)
                c_lay.setSpacing(4)

                top_row = QHBoxLayout()
                t_lbl = QLabel(_clean(name))
                t_lbl.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 600; background: transparent; border: none;")
                top_row.addWidget(t_lbl)
                top_row.addStretch()

                trig_lbl = QLabel(trigger)
                trig_lbl.setStyleSheet(
                    "background-color: rgba(139, 92, 246, 0.14); border: 1px solid rgba(139, 92, 246, 0.30); "
                    "border-radius: 5px; color: #C4B5FD; font-family: 'JetBrains Mono', monospace; "
                    "font-size: 10px; font-weight: 600; padding: 2px 7px;"
                )
                top_row.addWidget(trig_lbl)
                c_lay.addLayout(top_row)

                d_lbl = QLabel(_clean(desc))
                d_lbl.setWordWrap(True)
                d_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; background: transparent; border: none;")
                c_lay.addWidget(d_lbl)

                cat_layout.addWidget(cmd_item)
                cat_widgets.append((name, trigger, desc, cmd_item))

            container_layout.addWidget(cat_frame)
            self._command_widgets.append((cat_header, cat_frame, cat_widgets))

        container_layout.addStretch()
        scroll.setWidget(container)
        layout.addWidget(scroll, 1)

        footer = QHBoxLayout()
        footer.setSpacing(10)

        key_ic = QLabel()
        key_ic.setFixedSize(14, 14)
        key_ic.setPixmap(svg_to_pixmap(SVG_KEY, "#8B5CF6", 13))
        footer.addWidget(key_ic)

        pw_label = QLabel(
            f"<b>Мастер-пароль:</b> <code style='color:#C4B5FD;'>{global_tg_bot_service.get_master_password()}</code>"
        )
        pw_label.setStyleSheet("color: #A1A1AA; font-size: 11px; background: transparent;")
        footer.addWidget(pw_label)
        footer.addStretch()

        close_action_btn = QPushButton("Закрыть")
        close_action_btn.setProperty("variant", "secondary")
        close_action_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_action_btn.setFixedHeight(32)
        close_action_btn.clicked.connect(self.accept)
        footer.addWidget(close_action_btn)
        layout.addLayout(footer)

        root.addWidget(main_frame)

    def _on_search_changed(self, text: str):
        query = text.strip().lower()
        for _cat_header, cat_frame, cat_widgets in self._command_widgets:
            any_visible = False
            for name, trigger, desc, widget in cat_widgets:
                matches = not query or (query in name.lower() or query in trigger.lower() or query in desc.lower())
                widget.setVisible(matches)
                if matches:
                    any_visible = True
            cat_frame.setVisible(any_visible)


class HoverPasswordBadge(QLabel):
    """Интерактивный бэйдж мастер-пароля со скрытием и показом при наведении."""

    def __init__(self, password: str = "", parent=None):
        super().__init__(parent)
        self._password = password or ""
        self._is_hovered = False
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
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
            self.setStyleSheet(
                "QLabel { background-color: rgba(239, 68, 68, 0.12); border: 1px solid rgba(239, 68, 68, 0.28); "
                "border-radius: 6px; color: #EF4444; font-size: 11px; font-weight: 600; padding: 4px 10px; }"
                "QLabel:hover { background-color: rgba(239, 68, 68, 0.22); color: #FFFFFF; }"
            )
        else:
            self.setStyleSheet(
                "QLabel { background-color: #08080A; border: 1px solid #272730; border-radius: 6px; "
                "color: #C4B5FD; font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 600; "
                "padding: 4px 10px; letter-spacing: 1px; }"
                "QLabel:hover { background-color: #121217; border: 1px solid #8B5CF6; color: #FFFFFF; }"
            )

    def _update_display(self):
        self._apply_style()
        if not self._password:
            self.setText("НЕ УСТАНОВЛЕН")
            self.setToolTip("Мастер-пароль сброшен. Нажмите «Задать пароль» для установки.")
            return

        self.setToolTip("Наведите курсор, чтобы увидеть пароль")
        if self._is_hovered:
            self.setText(self._password)
        else:
            dot_count = max(8, len(self._password))
            self.setText("• " * (dot_count // 2 + 2))

    def enterEvent(self, event):
        self._is_hovered = True
        self._update_display()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._is_hovered = False
        self._update_display()
        super().leaveEvent(event)


class ChangeMasterPasswordDialog(QDialog):
    """Модальное окно для изменения мастер-пароля Telegram-бота (OLED)."""

    password_changed = Signal(str)

    def __init__(self, current_password: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Смена мастер-пароля")
        self.setFixedSize(460, 260)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._current_pw = current_password
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        main_frame = QFrame()
        main_frame.setObjectName("DialogFrame")
        main_frame.setStyleSheet(
            "QFrame#DialogFrame { background-color: #050507; border: 1px solid #22222A; border-radius: 14px; }"
        )
        layout = QVBoxLayout(main_frame)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        icon = QLabel()
        icon.setFixedSize(20, 20)
        icon.setPixmap(svg_to_pixmap(SVG_KEY, "#8B5CF6", 18))
        hdr.addWidget(icon)

        t_box = QVBoxLayout()
        t_box.setSpacing(2)
        title = QLabel("Смена мастер-пароля")
        title.setProperty("role", "h2")
        sub = QLabel("Пароль подтверждения прав управления ПК через Telegram")
        sub.setProperty("role", "caption")
        t_box.addWidget(title)
        t_box.addWidget(sub)
        hdr.addLayout(t_box)
        hdr.addStretch()

        close_btn = QPushButton()
        close_btn.setProperty("variant", "ghost")
        close_btn.setFixedSize(28, 28)
        close_btn.setIcon(create_svg_icon(SVG_X, "#71717A", "#F4F4F5", 14))
        close_btn.setIconSize(QSize(14, 14))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.reject)
        hdr.addWidget(close_btn)
        layout.addLayout(hdr)

        lbl = QLabel("Новый мастер-пароль")
        lbl.setProperty("role", "caption")
        layout.addWidget(lbl)

        input_row = QHBoxLayout()
        input_row.setSpacing(8)

        self.pw_input = QLineEdit()
        self.pw_input.setText(self._current_pw)
        self.pw_input.setPlaceholderText("Введите новый пароль (минимум 4 символа)...")
        self.pw_input.setFixedHeight(36)
        self.pw_input.setEchoMode(QLineEdit.EchoMode.Password)
        input_row.addWidget(self.pw_input, 1)

        self.toggle_btn = QPushButton()
        self.toggle_btn.setProperty("variant", "secondary")
        self.toggle_btn.setFixedSize(36, 36)
        self.toggle_btn.setIcon(create_svg_icon(SVG_EYE, "#A1A1AA", "#F4F4F5", 15))
        self.toggle_btn.setIconSize(QSize(15, 15))
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.clicked.connect(self._toggle_eye)
        input_row.addWidget(self.toggle_btn)
        layout.addLayout(input_row)

        self.hint_label = QLabel("Минимум 4 символа без пробелов.")
        self.hint_label.setProperty("role", "caption")
        layout.addWidget(self.hint_label)

        layout.addStretch()

        btn_box = QHBoxLayout()
        btn_box.setSpacing(8)
        btn_box.addStretch()

        cancel_btn = QPushButton("Отмена")
        cancel_btn.setProperty("variant", "ghost")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setFixedHeight(34)
        cancel_btn.clicked.connect(self.reject)
        btn_box.addWidget(cancel_btn)

        save_btn = QPushButton(" Сохранить пароль")
        save_btn.setProperty("variant", "primary")
        save_btn.setIcon(create_svg_icon(SVG_CHECK, "#FFFFFF", "#FFFFFF", 14))
        save_btn.setIconSize(QSize(14, 14))
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setFixedHeight(34)
        save_btn.clicked.connect(self._on_save_clicked)
        btn_box.addWidget(save_btn)

        layout.addLayout(btn_box)
        root.addWidget(main_frame)

    def _toggle_eye(self):
        if self.pw_input.echoMode() == QLineEdit.EchoMode.Password:
            self.pw_input.setEchoMode(QLineEdit.EchoMode.Normal)
            self.toggle_btn.setIcon(create_svg_icon(SVG_EYE_OFF, "#A1A1AA", "#F4F4F5", 15))
        else:
            self.pw_input.setEchoMode(QLineEdit.EchoMode.Password)
            self.toggle_btn.setIcon(create_svg_icon(SVG_EYE, "#A1A1AA", "#F4F4F5", 15))

    def _on_save_clicked(self):
        new_pw = self.pw_input.text().strip()
        ok, msg = global_tg_bot_service.set_master_password(new_pw)
        if not ok:
            self.hint_label.setText(msg)
            self.hint_label.setStyleSheet("color: #EF4444; font-size: 11px; font-weight: 600; background: transparent;")
            return

        self.password_changed.emit(new_pw)
        self.accept()


class TelegramBotAuthDialog(QDialog):
    """Модальное окно для привязки второго аккаунта Telegram для бота управления ПК."""

    auth_completed = Signal(dict)

    def __init__(self, current_phone: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Привязка второго Telegram-аккаунта")
        self.setFixedSize(540, 540)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._phone_code_hash: Optional[str] = None
        self._setup_ui(current_phone)

    def _setup_ui(self, initial_phone: str):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        main_frame = QFrame()
        main_frame.setObjectName("AuthDialogFrame")
        main_frame.setStyleSheet(
            "QFrame#AuthDialogFrame { background-color: #050507; border: 1px solid #22222A; border-radius: 14px; }"
        )
        layout = QVBoxLayout(main_frame)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        icon = QLabel()
        icon.setFixedSize(22, 22)
        icon.setPixmap(svg_to_pixmap(SVG_BOT, "#8B5CF6", 20))
        hdr.addWidget(icon)

        t_box = QVBoxLayout()
        t_box.setSpacing(2)
        title = QLabel("Привязка второго аккаунта Telegram")
        title.setProperty("role", "h2")
        sub = QLabel("Отдельный аккаунт для бота управления ПК со смартфона")
        sub.setProperty("role", "caption")
        t_box.addWidget(title)
        t_box.addWidget(sub)
        hdr.addLayout(t_box)
        hdr.addStretch()

        close_btn = QPushButton()
        close_btn.setProperty("variant", "ghost")
        close_btn.setFixedSize(28, 28)
        close_btn.setIcon(create_svg_icon(SVG_X, "#71717A", "#F4F4F5", 14))
        close_btn.setIconSize(QSize(14, 14))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.reject)
        hdr.addWidget(close_btn)
        layout.addLayout(hdr)

        info_card = QFrame()
        info_card.setProperty("variant", "card")
        i_lay = QHBoxLayout(info_card)
        i_lay.setContentsMargins(12, 10, 12, 10)
        i_lay.setSpacing(10)
        i_ic = QLabel()
        i_ic.setFixedSize(16, 16)
        i_ic.setPixmap(svg_to_pixmap(SVG_INFO, "#8B5CF6", 15))
        i_lay.addWidget(i_ic)

        info = QLabel(
            "Бот запускается на ПК от имени <b>второго аккаунта</b>. "
            "Со своего личного Telegram отправляйте команды управления в диалог с этим аккаунтом."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color: #A1A1AA; font-size: 11px; background: transparent;")
        i_lay.addWidget(info, 1)
        layout.addWidget(info_card)

        p_lbl = QLabel("1. Номер телефона второго аккаунта (+7...)")
        p_lbl.setProperty("role", "caption")
        layout.addWidget(p_lbl)

        p_row = QHBoxLayout()
        p_row.setSpacing(8)

        self.phone_input = QLineEdit()
        self.phone_input.setPlaceholderText("+79991234567")
        self.phone_input.setText(initial_phone or "")
        self.phone_input.setFixedHeight(36)
        p_row.addWidget(self.phone_input, 2)

        self.send_code_btn = QPushButton("Получить код")
        self.send_code_btn.setProperty("variant", "secondary")
        self.send_code_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_code_btn.setFixedHeight(36)
        self.send_code_btn.clicked.connect(self._on_send_code_clicked)
        p_row.addWidget(self.send_code_btn, 1)
        layout.addLayout(p_row)

        c_lbl = QLabel("2. Одноразовый код из Telegram")
        c_lbl.setProperty("role", "caption")
        layout.addWidget(c_lbl)

        self.code_input = QLineEdit()
        self.code_input.setPlaceholderText("Код подтверждения (например: 54321)")
        self.code_input.setFixedHeight(36)
        layout.addWidget(self.code_input)

        pass_lbl = QLabel("3. Облачный 2FA пароль (если включен)")
        pass_lbl.setProperty("role", "caption")
        layout.addWidget(pass_lbl)

        self.pass_input = QLineEdit()
        self.pass_input.setPlaceholderText("Введите двухфакторный пароль (если требуется)")
        self.pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.pass_input.setFixedHeight(36)
        layout.addWidget(self.pass_input)

        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; background: transparent;")
        layout.addWidget(self.status_lbl)

        layout.addStretch()

        sep_btn = QFrame()
        sep_btn.setFrameShape(QFrame.Shape.HLine)
        sep_btn.setStyleSheet("border: none; border-top: 1px solid #18181D; margin: 2px 0;")
        layout.addWidget(sep_btn)

        btn_box = QHBoxLayout()
        btn_box.setSpacing(8)
        btn_box.addStretch()

        cancel_btn = QPushButton("Отмена")
        cancel_btn.setProperty("variant", "ghost")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setFixedHeight(34)
        cancel_btn.clicked.connect(self.reject)
        btn_box.addWidget(cancel_btn)

        confirm_btn = QPushButton(" Подтвердить вход")
        confirm_btn.setProperty("variant", "primary")
        confirm_btn.setIcon(create_svg_icon(SVG_CHECK, "#FFFFFF", "#FFFFFF", 14))
        confirm_btn.setIconSize(QSize(14, 14))
        confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        confirm_btn.setFixedHeight(34)
        confirm_btn.clicked.connect(self._on_confirm_clicked)
        btn_box.addWidget(confirm_btn)

        layout.addLayout(btn_box)

        console_row = QHBoxLayout()
        console_btn = QPushButton(" Открыть консоль Windows для альтернативного входа (StartConsole.bat)")
        console_btn.setProperty("variant", "secondary")
        console_btn.setIcon(create_svg_icon(SVG_TERMINAL, "#A1A1AA", "#F4F4F5", 13))
        console_btn.setIconSize(QSize(13, 13))
        console_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        console_btn.setFixedHeight(32)
        console_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        console_btn.clicked.connect(self._on_console_login_clicked)
        console_row.addWidget(console_btn)
        layout.addLayout(console_row)

        root.addWidget(main_frame)

    def _on_send_code_clicked(self):
        phone = self.phone_input.text().strip()
        if not phone or len(phone) < 10:
            self.status_lbl.setText("Введите корректный номер телефона второго аккаунта (+7...).")
            self.status_lbl.setStyleSheet("color: #EF4444; font-size: 11px; background: transparent;")
            return

        self.status_lbl.setText("Отправка запроса в Telegram...")
        self.status_lbl.setStyleSheet("color: #8B5CF6; font-size: 11px; background: transparent;")
        self.send_code_btn.setEnabled(False)

        ok, msg, code_hash = global_tg_bot_service.request_bot_login_code(phone)
        self.send_code_btn.setEnabled(True)

        if ok:
            self._phone_code_hash = code_hash
            self.status_lbl.setText(msg)
            self.status_lbl.setStyleSheet("color: #10B981; font-size: 11px; background: transparent;")
            self.code_input.setFocus()
        else:
            self.status_lbl.setText(msg)
            self.status_lbl.setStyleSheet("color: #EF4444; font-size: 11px; background: transparent;")

    def _on_confirm_clicked(self):
        phone = self.phone_input.text().strip()
        code = self.code_input.text().strip()
        pwd = self.pass_input.text().strip() or None

        if not code:
            self.status_lbl.setText("Введите код подтверждения из Telegram.")
            self.status_lbl.setStyleSheet("color: #EF4444; font-size: 11px; background: transparent;")
            return

        self.status_lbl.setText("Проверка кода и вход...")
        self.status_lbl.setStyleSheet("color: #8B5CF6; font-size: 11px; background: transparent;")

        ok, msg, user_info = global_tg_bot_service.submit_bot_login_code(phone, code, self._phone_code_hash, pwd)
        if ok and user_info:
            self.status_lbl.setText(msg)
            self.status_lbl.setStyleSheet("color: #10B981; font-size: 11px; background: transparent;")
            self.auth_completed.emit(user_info)
            self.accept()
        else:
            if "REQUIRES_2FA_PASSWORD" in msg:
                self.status_lbl.setText("На аккаунте включен 2FA пароль. Введите его в поле 3.")
                self.status_lbl.setStyleSheet("color: #F59E0B; font-size: 11px; background: transparent;")
                self.pass_input.setFocus()
            else:
                self.status_lbl.setText(msg)
                self.status_lbl.setStyleSheet("color: #EF4444; font-size: 11px; background: transparent;")

    def _on_console_login_clicked(self):
        ok, msg = global_tg_bot_service.start_bot_console_auth()
        if ok:
            self.status_lbl.setText(msg)
            self.status_lbl.setStyleSheet("color: #10B981; font-size: 11px; background: transparent;")
            self.accept()
        else:
            self.status_lbl.setText(msg)
            self.status_lbl.setStyleSheet("color: #EF4444; font-size: 11px; background: transparent;")
