"""
telegram_auth_dialog.py - Диалоговое окно авторизации личного Telegram-аккаунта (Telethon)
Позволяет пользователю безопасно войти в свой Telegram по номеру телефона и одноразовому коду
с поддержкой двухфакторной аутентификации (2FA Cloud Password).
"""

from typing import Optional, Dict, Any
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QFrame
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor

from telegram_user_service import global_tg_service


class TelegramAuthDialog(QDialog):
    """Модальное окно для авторизации в Telegram через Telethon MTProto."""
    auth_completed = Signal(dict)

    def __init__(self, current_phone: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Авторизация в Telegram — NoiraLimai")
        self.setFixedSize(460, 480)
        self.setWindowFlags(Qt.Dialog | Qt.WindowCloseButtonHint)
        self.setStyleSheet("""
            QDialog {
                background-color: #0b0b0e;
                border: 1px solid #222234;
                border-radius: 12px;
            }
        """)

        self.phone_code_hash: Optional[str] = None
        self._build_ui(current_phone)

    def _build_ui(self, initial_phone: str):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)

        # Title
        title_box = QVBoxLayout()
        title_box.setSpacing(4)
        t_lbl = QLabel("ВХОД В TELEGRAM")
        t_lbl.setStyleSheet("color: #ffffff; font-size: 17px; font-weight: 800; letter-spacing: 0.5px;")
        sub_lbl = QLabel("Авторизация для автономной отправки сообщений от вашего лица")
        sub_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
        sub_lbl.setWordWrap(True)
        title_box.addWidget(t_lbl)
        title_box.addWidget(sub_lbl)
        layout.addLayout(title_box)

        # Info Box
        info = QLabel(
            "ℹ️ Telegram отправит официальный код подтверждения в приложение Telegram на вашем телефоне или ПК."
        )
        info.setWordWrap(True)
        info.setStyleSheet("""
            background-color: #12121c;
            border: 1px solid #262638;
            border-radius: 8px;
            color: #cbd5e1;
            font-size: 11px;
            padding: 8px 12px;
        """)
        layout.addWidget(info)

        # Шаг 1: Номер телефона
        p_lbl = QLabel("Номер телефона (+7...):")
        p_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600;")
        layout.addWidget(p_lbl)

        p_row = QHBoxLayout()
        p_row.setSpacing(8)

        self.phone_input = QLineEdit()
        self.phone_input.setPlaceholderText("+79991234567")
        self.phone_input.setText(initial_phone or "")
        self.phone_input.setFixedHeight(38)
        self.phone_input.setStyleSheet(self._input_style())
        p_row.addWidget(self.phone_input, 2)

        self.send_code_btn = QPushButton("Получить код")
        self.send_code_btn.setCursor(Qt.PointingHandCursor)
        self.send_code_btn.setFixedHeight(38)
        self.send_code_btn.setStyleSheet(self._btn_cyan_style())
        self.send_code_btn.clicked.connect(self._on_send_code_clicked)
        p_row.addWidget(self.send_code_btn, 1)

        layout.addLayout(p_row)

        # Разделитель
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("border: none; border-top: 1px solid #1a1a26; margin: 4px 0;")
        layout.addWidget(sep)

        # Шаг 2: Код из Telegram
        c_lbl = QLabel("Код подтверждения из Telegram:")
        c_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600;")
        layout.addWidget(c_lbl)

        self.code_input = QLineEdit()
        self.code_input.setPlaceholderText("Например: 12345")
        self.code_input.setFixedHeight(38)
        self.code_input.setStyleSheet(self._input_style())
        layout.addWidget(self.code_input)

        # Шаг 3: 2FA пароль (если включен)
        self.pass_lbl = QLabel("Облачный пароль 2FA (если включен):")
        self.pass_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600;")
        layout.addWidget(self.pass_lbl)

        self.pass_input = QLineEdit()
        self.pass_input.setPlaceholderText("Введите ваш двухфакторный пароль")
        self.pass_input.setEchoMode(QLineEdit.Password)
        self.pass_input.setFixedHeight(38)
        self.pass_input.setStyleSheet(self._input_style())
        layout.addWidget(self.pass_input)

        # Статус / Ошибка
        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet("color: #f59e0b; font-size: 11px;")
        layout.addWidget(self.status_lbl)

        layout.addStretch()

        # Кнопки внизу
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self.cancel_btn = QPushButton("Отмена")
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.setFixedHeight(40)
        self.cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #14141f;
                border: 1px solid #28283c;
                border-radius: 8px;
                color: #94a3b8;
                font-weight: 600;
                padding: 0 16px;
            }
            QPushButton:hover {
                background-color: #1d1d2c;
                color: #ffffff;
            }
        """)
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)

        self.confirm_btn = QPushButton("Подтвердить вход")
        self.confirm_btn.setCursor(Qt.PointingHandCursor)
        self.confirm_btn.setFixedHeight(40)
        self.confirm_btn.setStyleSheet("""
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
        self.confirm_btn.clicked.connect(self._on_confirm_clicked)
        btn_row.addWidget(self.confirm_btn)

        layout.addLayout(btn_row)

    def _input_style(self) -> str:
        return """
            QLineEdit {
                background-color: #14141f;
                border: 1px solid #27273a;
                border-radius: 8px;
                padding: 4px 12px;
                color: #f1f5f9;
                font-size: 13px;
                font-weight: 600;
            }
            QLineEdit:focus {
                border: 1.5px solid #38bdf8;
                background-color: #181826;
            }
        """

    def _btn_cyan_style(self) -> str:
        return """
            QPushButton {
                background-color: rgba(56, 189, 248, 0.12);
                border: 1px solid #38bdf8;
                border-radius: 8px;
                color: #38bdf8;
                font-size: 12px;
                font-weight: 700;
                padding: 0 12px;
            }
            QPushButton:hover {
                background-color: #38bdf8;
                color: #0b0b0e;
            }
        """

    def _on_send_code_clicked(self):
        phone = self.phone_input.text().strip()
        if not phone or len(phone) < 10:
            self.status_lbl.setText("❌ Введите корректный номер телефона (начиная с +7)")
            self.status_lbl.setStyleSheet("color: #f43f5e; font-size: 11px;")
            return

        self.status_lbl.setText("⏳ Отправка запроса в Telegram...")
        self.status_lbl.setStyleSheet("color: #38bdf8; font-size: 11px;")
        self.send_code_btn.setEnabled(False)

        ok, msg, code_hash = global_tg_service.request_login_code(phone)
        self.send_code_btn.setEnabled(True)

        if ok:
            self.phone_code_hash = code_hash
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
        self.confirm_btn.setEnabled(False)

        ok, msg, user_info = global_tg_service.submit_login_code(phone, code, self.phone_code_hash, pwd)
        self.confirm_btn.setEnabled(True)

        if ok and user_info:
            self.status_lbl.setText(f"🎉 {msg}")
            self.status_lbl.setStyleSheet("color: #22c55e; font-size: 11px;")
            self.auth_completed.emit(user_info)
            self.accept()
        else:
            if "REQUIRES_2FA_PASSWORD" in msg:
                self.status_lbl.setText("🔑 Введите ваш пароль двухфакторной аутентификации (2FA) ниже.")
                self.status_lbl.setStyleSheet("color: #fbbf24; font-size: 11px;")
                self.pass_input.setFocus()
            else:
                self.status_lbl.setText(f"❌ {msg}")
                self.status_lbl.setStyleSheet("color: #f43f5e; font-size: 11px;")
