"""
Assistant/telegram_auth_dialog.py - Диалоговое окно авторизации личного Telegram-аккаунта (Telethon).
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from telegram_user_service import global_tg_service
from ui_theme import SVG_INFO, SVG_KEY, create_svg_icon


class TelegramAuthDialog(QDialog):
    """Модальное окно для авторизации в Telegram через Telethon MTProto (OLED)."""

    auth_completed = Signal(dict)

    def __init__(self, current_phone: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Авторизация в Telegram — NoiraLimai")
        self.setFixedSize(460, 470)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowCloseButtonHint)
        self.setStyleSheet(
            "QDialog { background-color: #050507; border: 1px solid #22222A; border-radius: 14px; }"
        )

        self.phone_code_hash: Optional[str] = None
        self._build_ui(current_phone)

    def _build_ui(self, initial_phone: str):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        t_lbl = QLabel("Вход в Telegram")
        t_lbl.setProperty("role", "h2")
        sub_lbl = QLabel("Авторизация для автономной отправки сообщений от вашего имени")
        sub_lbl.setProperty("role", "caption")
        sub_lbl.setWordWrap(True)
        title_box.addWidget(t_lbl)
        title_box.addWidget(sub_lbl)
        layout.addLayout(title_box)

        info_card = QFrame()
        info_card.setProperty("variant", "card")
        i_lay = QHBoxLayout(info_card)
        i_lay.setContentsMargins(12, 10, 12, 10)
        i_lay.setSpacing(10)

        i_icon = QLabel()
        i_icon.setFixedSize(16, 16)
        i_icon.setPixmap(create_svg_icon(SVG_INFO, "#8B5CF6", "#8B5CF6", 15).pixmap(15, 15))
        i_lay.addWidget(i_icon)

        info = QLabel(
            "Telegram отправит официальный код подтверждения в приложение Telegram на вашем устройстве."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color: #A1A1AA; font-size: 11px; background: transparent;")
        i_lay.addWidget(info, 1)
        layout.addWidget(info_card)

        p_lbl = QLabel("Номер телефона (+7...)")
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

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("border: none; border-top: 1px solid #18181D; margin: 2px 0;")
        layout.addWidget(sep)

        c_lbl = QLabel("Код подтверждения из Telegram")
        c_lbl.setProperty("role", "caption")
        layout.addWidget(c_lbl)

        self.code_input = QLineEdit()
        self.code_input.setPlaceholderText("Например: 12345")
        self.code_input.setFixedHeight(36)
        layout.addWidget(self.code_input)

        self.pass_lbl = QLabel("Облачный пароль 2FA (если включен)")
        self.pass_lbl.setProperty("role", "caption")
        layout.addWidget(self.pass_lbl)

        self.pass_input = QLineEdit()
        self.pass_input.setPlaceholderText("Введите двухфакторный пароль")
        self.pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.pass_input.setFixedHeight(36)
        self.pass_input.addAction(
            create_svg_icon(SVG_KEY, "#71717A", "#71717A", 14),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        layout.addWidget(self.pass_input)

        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; background: transparent;")
        layout.addWidget(self.status_lbl)

        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch()

        self.cancel_btn = QPushButton("Отмена")
        self.cancel_btn.setProperty("variant", "ghost")
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.setFixedHeight(34)
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)

        self.confirm_btn = QPushButton("Подтвердить вход")
        self.confirm_btn.setProperty("variant", "primary")
        self.confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.confirm_btn.setFixedHeight(34)
        self.confirm_btn.clicked.connect(self._on_confirm_clicked)
        btn_row.addWidget(self.confirm_btn)

        layout.addLayout(btn_row)

    def _on_send_code_clicked(self):
        phone = self.phone_input.text().strip()
        if not phone or len(phone) < 10:
            self.status_lbl.setText("Введите корректный номер телефона (начиная с +7).")
            self.status_lbl.setStyleSheet("color: #EF4444; font-size: 11px; background: transparent;")
            return

        self.status_lbl.setText("Отправка запроса в Telegram...")
        self.status_lbl.setStyleSheet("color: #8B5CF6; font-size: 11px; background: transparent;")
        self.send_code_btn.setEnabled(False)

        ok, msg, code_hash = global_tg_service.request_login_code(phone)
        self.send_code_btn.setEnabled(True)

        if ok:
            self.phone_code_hash = code_hash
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
        self.confirm_btn.setEnabled(False)

        ok, msg, user_info = global_tg_service.submit_login_code(phone, code, self.phone_code_hash, pwd)
        self.confirm_btn.setEnabled(True)

        if ok and user_info:
            self.status_lbl.setText(msg)
            self.status_lbl.setStyleSheet("color: #10B981; font-size: 11px; background: transparent;")
            self.auth_completed.emit(user_info)
            self.accept()
        else:
            if "REQUIRES_2FA_PASSWORD" in msg:
                self.status_lbl.setText("Введите ваш пароль двухфакторной аутентификации (2FA) ниже.")
                self.status_lbl.setStyleSheet("color: #F59E0B; font-size: 11px; background: transparent;")
                self.pass_input.setFocus()
            else:
                self.status_lbl.setText(msg)
                self.status_lbl.setStyleSheet("color: #EF4444; font-size: 11px; background: transparent;")
