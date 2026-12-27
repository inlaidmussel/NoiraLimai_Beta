"""Секция Telegram (личный аккаунт и Telegram-бот управления ПК) для IntegrationsMainView."""

import os
import time
from pathlib import Path

from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QFrame,
    QLineEdit,
    QApplication,
)
from PySide6.QtCore import Qt, QSize

from telegram_user_service import global_tg_service
from telegram_auth_dialog import TelegramAuthDialog
from telegram_bot_service import global_tg_bot_service
from telegram_bot_dialog import (
    TelegramBotCommandsDialog,
    HoverPasswordBadge,
    ChangeMasterPasswordDialog,
    TelegramBotAuthDialog,
)
from ui_theme import (
    create_svg_icon,
    SVG_REFRESH,
    SVG_TRASH,
    SVG_SEARCH,
    SVG_COPY,
    SVG_FOLDER_OPEN,
    SVG_PLAY,
    SVG_PAUSE,
    SVG_USER,
    SVG_BOLT,
    SVG_LIST,
    SVG_SETTINGS,
    SVG_LOCK,
    SVG_TERMINAL,
)
from ui_theme import ToggleSwitch

from .common import (
    SVG_BOLT,
    SVG_CHECK,
    SVG_COPY,
    SVG_FOLDER_OPEN,
    SVG_INFO,
    SVG_KEY,
    SVG_LIST,
    SVG_LOCK,
    SVG_PAUSE,
    SVG_PLAY,
    SVG_REFRESH,
    SVG_SEARCH,
    SVG_SETTINGS,
    SVG_TERMINAL,
    SVG_TG_BOT,
    SVG_TG_USER,
    SVG_TRASH,
    SVG_USER,
    render_svg_pixmap,
)

from .dialogs import BotActivityLogViewerDialog


class TelegramSectionMixin:
    """Карточки и обработчики личного Telegram-аккаунта и Telegram-бота управления ПК."""

    def _build_telegram_cards(self, cards_layout: QVBoxLayout) -> None:
        # =====================================================================
        # КАРТОЧКА 1: Личный Telegram-аккаунт
        # =====================================================================
        self.card_tg_user = self._build_card_frame()
        card1_layout = QVBoxLayout(self.card_tg_user)
        card1_layout.setContentsMargins(18, 16, 18, 16)
        card1_layout.setSpacing(12)

        # Header 1
        h1 = QHBoxLayout()
        h1.setSpacing(10)
        icon1 = QLabel()
        icon1.setPixmap(render_svg_pixmap(SVG_TG_USER, "#8B5CF6", 20))
        icon1.setStyleSheet("background: transparent; border: none;")
        h1.addWidget(icon1)

        t1_box = QVBoxLayout()
        t1_box.setSpacing(2)
        lbl1_title = QLabel("1. Личный Telegram-аккаунт")
        lbl1_title.setStyleSheet("color: #F4F4F5; font-size: 14px; font-weight: 700; background: transparent;")
        lbl1_sub = QLabel("Отправка сообщений и важных уведомлений контактам от вашего лица")
        lbl1_sub.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        t1_box.addWidget(lbl1_title)
        t1_box.addWidget(lbl1_sub)
        h1.addLayout(t1_box)
        h1.addStretch()

        self.tg_badge = QLabel("НЕ АВТОРИЗОВАН")
        self.tg_badge.setStyleSheet(self._badge_style("warning"))
        h1.addWidget(self.tg_badge)
        card1_layout.addLayout(h1)

        # Controls 1 - 2-col: телефон + кнопка авторизации
        row1 = QHBoxLayout()
        row1.setSpacing(12)

        phone_vbox = QVBoxLayout()
        phone_vbox.setSpacing(4)
        phone_lbl = QLabel("Номер телефона владельца:")
        phone_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600;")
        phone_vbox.addWidget(phone_lbl)

        self.tg_phone_input = QLineEdit()
        self.tg_phone_input.setPlaceholderText("+7 (999) 000-00-00")
        self.tg_phone_input.setFixedHeight(36)
        self.tg_phone_input.setStyleSheet(self._input_style())
        phone_vbox.addWidget(self.tg_phone_input)
        row1.addLayout(phone_vbox, 1)

        auth_vbox = QVBoxLayout()
        auth_vbox.setSpacing(4)
        auth_lbl = QLabel("Сессия Telethon:")
        auth_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600;")
        auth_vbox.addWidget(auth_lbl)

        self.tg_user_auth_btn = QPushButton("Настроить авторизацию Telethon")
        self.tg_user_auth_btn.setIcon(create_svg_icon(SVG_SETTINGS, "#E4E4E7", "#FFFFFF", 14))
        self.tg_user_auth_btn.setIconSize(QSize(14, 14))
        self.tg_user_auth_btn.setCursor(Qt.PointingHandCursor)
        self.tg_user_auth_btn.setFixedHeight(36)
        self.tg_user_auth_btn.setStyleSheet(self._secondary_btn_style())
        self.tg_user_auth_btn.clicked.connect(self._on_tg_user_auth_clicked)
        auth_vbox.addWidget(self.tg_user_auth_btn)
        row1.addLayout(auth_vbox, 1)

        card1_layout.addLayout(row1)

        # Checkbox 1
        self.tg_user_chk = ToggleSwitch("Разрешить NoiraLimai отправлять сообщения контактам от моего лица")
        self.tg_user_chk.setStyleSheet(self._checkbox_style())
        card1_layout.addWidget(self.tg_user_chk)

        cards_layout.addWidget(self.card_tg_user)

        # =====================================================================
        # КАРТОЧКА 2: Telegram-аккаунт-бот (Управление ПК)
        # =====================================================================
        self.card_tg_bot = self._build_card_frame()
        card2_layout = QVBoxLayout(self.card_tg_bot)
        card2_layout.setContentsMargins(18, 16, 18, 16)
        card2_layout.setSpacing(12)

        # Header 2
        h2 = QHBoxLayout()
        h2.setSpacing(10)
        icon2 = QLabel()
        icon2.setPixmap(render_svg_pixmap(SVG_TG_BOT, "#8B5CF6", 20))
        icon2.setStyleSheet("background: transparent; border: none;")
        h2.addWidget(icon2)

        t2_box = QVBoxLayout()
        t2_box.setSpacing(2)
        lbl2_title = QLabel("2. Telegram-аккаунт-бот (Управление ПК)")
        lbl2_title.setStyleSheet("color: #F4F4F5; font-size: 14px; font-weight: 700; background: transparent;")
        lbl2_sub = QLabel("Удаленный контроль ПК через отдельный (второй) Telegram-аккаунт с мастер-паролем (30+ команд)")
        lbl2_sub.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        t2_box.addWidget(lbl2_title)
        t2_box.addWidget(lbl2_sub)
        h2.addLayout(t2_box)
        h2.addStretch()

        self.tg_bot_badge = QLabel("ОСТАНОВЛЕН")
        self.tg_bot_badge.setStyleSheet(self._badge_style("muted"))
        h2.addWidget(self.tg_bot_badge)
        card2_layout.addLayout(h2)

        # Строка авторизации второго аккаунта Telegram (Бот)
        bot_acc_frame = QFrame()
        bot_acc_frame.setStyleSheet("""
            QFrame {
                background-color: #08080A;
                border: 1px solid #18181D;
                border-radius: 8px;
            }
        """)
        bot_acc_layout = QHBoxLayout(bot_acc_frame)
        bot_acc_layout.setContentsMargins(12, 8, 12, 8)
        bot_acc_layout.setSpacing(8)

        bot_acc_title = QLabel("Второй аккаунт бота:")
        bot_acc_title.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600; border: none; background: transparent;")
        bot_acc_layout.addWidget(bot_acc_title)

        self.bot_account_status_btn = QPushButton("Привязать второй аккаунт Telegram")
        self.bot_account_status_btn.setIcon(create_svg_icon(SVG_USER, "#E4E4E7", "#FFFFFF", 13))
        self.bot_account_status_btn.setIconSize(QSize(13, 13))
        self.bot_account_status_btn.setCursor(Qt.PointingHandCursor)
        self.bot_account_status_btn.setFixedHeight(30)
        self.bot_account_status_btn.setStyleSheet(self._secondary_btn_style())
        self.bot_account_status_btn.clicked.connect(self._on_bot_auth_clicked)
        bot_acc_layout.addWidget(self.bot_account_status_btn)

        self.bot_console_auth_btn = QPushButton("Консоль входа")
        self.bot_console_auth_btn.setIcon(create_svg_icon(SVG_TERMINAL, "#A1A1AA", "#F4F4F5", 13))
        self.bot_console_auth_btn.setIconSize(QSize(13, 13))
        self.bot_console_auth_btn.setCursor(Qt.PointingHandCursor)
        self.bot_console_auth_btn.setFixedHeight(30)
        self.bot_console_auth_btn.setStyleSheet(self._ghost_btn_style())
        self.bot_console_auth_btn.setToolTip("Запустить интерактивную консоль Windows для авторизации второго номера")
        self.bot_console_auth_btn.clicked.connect(self._on_bot_console_auth_clicked)
        bot_acc_layout.addWidget(self.bot_console_auth_btn)

        self.bot_reset_auth_btn = QPushButton("Сбросить аккаунт")
        self.bot_reset_auth_btn.setIcon(create_svg_icon(SVG_TRASH, "#EF4444", "#FFFFFF", 13))
        self.bot_reset_auth_btn.setIconSize(QSize(13, 13))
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
        btn_row2.setSpacing(8)

        self.tg_bot_toggle_btn = QPushButton("Запустить бота")
        self.tg_bot_toggle_btn.setIcon(create_svg_icon(SVG_PLAY, "#FFFFFF", "#FFFFFF", 14))
        self.tg_bot_toggle_btn.setIconSize(QSize(14, 14))
        self.tg_bot_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.tg_bot_toggle_btn.setFixedHeight(32)
        self.tg_bot_toggle_btn.setStyleSheet(self._primary_btn_style())
        self.tg_bot_toggle_btn.clicked.connect(self._on_toggle_tg_bot_clicked)
        btn_row2.addWidget(self.tg_bot_toggle_btn)

        self.tg_bot_status_btn = QPushButton("Проверить статус")
        self.tg_bot_status_btn.setIcon(create_svg_icon(SVG_REFRESH, "#E4E4E7", "#FFFFFF", 13))
        self.tg_bot_status_btn.setIconSize(QSize(13, 13))
        self.tg_bot_status_btn.setCursor(Qt.PointingHandCursor)
        self.tg_bot_status_btn.setFixedHeight(32)
        self.tg_bot_status_btn.setStyleSheet(self._secondary_btn_style())
        self.tg_bot_status_btn.clicked.connect(self._on_refresh_tg_bot_status)
        btn_row2.addWidget(self.tg_bot_status_btn)

        self.tg_bot_commands_btn = QPushButton("Каталог команд (30+)")
        self.tg_bot_commands_btn.setIcon(create_svg_icon(SVG_LIST, "#A1A1AA", "#F4F4F5", 13))
        self.tg_bot_commands_btn.setIconSize(QSize(13, 13))
        self.tg_bot_commands_btn.setCursor(Qt.PointingHandCursor)
        self.tg_bot_commands_btn.setFixedHeight(32)
        self.tg_bot_commands_btn.setStyleSheet(self._ghost_btn_style())
        self.tg_bot_commands_btn.clicked.connect(self._on_tg_bot_commands_clicked)
        btn_row2.addWidget(self.tg_bot_commands_btn)

        self.tg_bot_grant_btn = QPushButton("Разрешить доступ к ПК")
        self.tg_bot_grant_btn.setIcon(create_svg_icon(SVG_BOLT, "#A78BFA", "#FFFFFF", 13))
        self.tg_bot_grant_btn.setIconSize(QSize(13, 13))
        self.tg_bot_grant_btn.setCursor(Qt.PointingHandCursor)
        self.tg_bot_grant_btn.setFixedHeight(32)
        self.tg_bot_grant_btn.setStyleSheet(self._purple_btn_style())
        self.tg_bot_grant_btn.setToolTip("Мгновенно подтвердить входящий запрос на управление ПК из Telegram без ввода пароля в чат")
        self.tg_bot_grant_btn.clicked.connect(self._on_grant_access_clicked)
        btn_row2.addWidget(self.tg_bot_grant_btn)

        self.tg_bot_console_btn = QPushButton("Консоль ввода")
        self.tg_bot_console_btn.setIcon(create_svg_icon(SVG_TERMINAL, "#E4E4E7", "#FFFFFF", 13))
        self.tg_bot_console_btn.setIconSize(QSize(13, 13))
        self.tg_bot_console_btn.setCursor(Qt.PointingHandCursor)
        self.tg_bot_console_btn.setFixedHeight(32)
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
                background-color: #08080A;
                border: 1px solid #18181D;
                border-radius: 8px;
            }
        """)
        sec_layout = QVBoxLayout(sec_frame)
        sec_layout.setContentsMargins(12, 10, 12, 10)
        sec_layout.setSpacing(6)

        pw_row = QHBoxLayout()
        pw_row.setSpacing(8)

        pw_title = QLabel("Мастер-пароль подтверждения доступа:")
        pw_title.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600; border: none; background: transparent;")
        pw_row.addWidget(pw_title)

        self.pw_badge = HoverPasswordBadge(global_tg_bot_service.get_master_password())
        pw_row.addWidget(self.pw_badge)

        self.edit_pw_btn = QPushButton("Изменить")
        self.edit_pw_btn.setIcon(create_svg_icon(SVG_KEY, "#A1A1AA", "#F4F4F5", 12))
        self.edit_pw_btn.setIconSize(QSize(12, 12))
        self.edit_pw_btn.setCursor(Qt.PointingHandCursor)
        self.edit_pw_btn.setFixedHeight(28)
        self.edit_pw_btn.setStyleSheet(self._ghost_btn_style())
        self.edit_pw_btn.clicked.connect(self._on_edit_master_password)
        pw_row.addWidget(self.edit_pw_btn)

        self.reset_pw_btn = QPushButton("Сбросить")
        self.reset_pw_btn.setIcon(create_svg_icon(SVG_TRASH, "#EF4444", "#FFFFFF", 12))
        self.reset_pw_btn.setIconSize(QSize(12, 12))
        self.reset_pw_btn.setCursor(Qt.PointingHandCursor)
        self.reset_pw_btn.setFixedHeight(28)
        self.reset_pw_btn.setStyleSheet(self._danger_btn_style())
        self.reset_pw_btn.setToolTip("Сбросить мастер-пароль бота")
        self.reset_pw_btn.clicked.connect(self._on_reset_master_password)
        pw_row.addWidget(self.reset_pw_btn)

        self.copy_pw_btn = QPushButton("Копировать")
        self.copy_pw_btn.setIcon(create_svg_icon(SVG_COPY, "#A1A1AA", "#F4F4F5", 12))
        self.copy_pw_btn.setIconSize(QSize(12, 12))
        self.copy_pw_btn.setCursor(Qt.PointingHandCursor)
        self.copy_pw_btn.setFixedHeight(28)
        self.copy_pw_btn.setStyleSheet(self._ghost_btn_style())
        self.copy_pw_btn.clicked.connect(self._on_copy_master_password)
        pw_row.addWidget(self.copy_pw_btn)

        self.revoke_auth_btn = QPushButton("Сбросить доступ")
        self.revoke_auth_btn.setIcon(create_svg_icon(SVG_LOCK, "#E4E4E7", "#FFFFFF", 12))
        self.revoke_auth_btn.setIconSize(QSize(12, 12))
        self.revoke_auth_btn.setCursor(Qt.PointingHandCursor)
        self.revoke_auth_btn.setFixedHeight(28)
        self.revoke_auth_btn.setStyleSheet(self._secondary_btn_style())
        self.revoke_auth_btn.setToolTip("Отозвать доступ со всех Telegram-аккаунтов. При следующем обращении бот потребует ввести мастер-пароль.")
        self.revoke_auth_btn.clicked.connect(self._on_revoke_telegram_sessions)
        pw_row.addWidget(self.revoke_auth_btn)
        pw_row.addStretch()
        sec_layout.addLayout(pw_row)

        pw_hint = QLabel("Наведите на пароль, чтобы увидеть. В группах пишите пароль боту в ЛС или подтверждайте на ПК.")
        pw_hint.setWordWrap(True)
        pw_hint.setStyleSheet("color: #71717A; font-size: 11px; border: none; background: transparent;")
        sec_layout.addWidget(pw_hint)

        card2_layout.addWidget(sec_frame)

        # Checkboxes for Autostart
        chk_box = QHBoxLayout()
        chk_box.setSpacing(20)

        self.tg_bot_autostart_app_chk = ToggleSwitch("Запускать бота автоматически при запуске NoiraLimai")
        self.tg_bot_autostart_app_chk.setStyleSheet(self._checkbox_style())
        chk_box.addWidget(self.tg_bot_autostart_app_chk)

        self.tg_bot_autostart_win_chk = ToggleSwitch("Включить в автозагрузку Windows (запуск в фоне при включении ПК)")
        self.tg_bot_autostart_win_chk.setStyleSheet(self._checkbox_style())
        self.tg_bot_autostart_win_chk.toggled.connect(self._on_win_autostart_toggled)
        chk_box.addWidget(self.tg_bot_autostart_win_chk)

        chk_box.addStretch()
        card2_layout.addLayout(chk_box)

        # Live Commands Log Frame (DialogBridge)
        log_frame = QFrame()
        log_frame.setStyleSheet("""
            QFrame {
                background-color: #08080A;
                border: 1px solid #18181D;
                border-radius: 8px;
            }
        """)
        log_box = QVBoxLayout(log_frame)
        log_box.setContentsMargins(12, 10, 12, 10)
        log_box.setSpacing(8)

        log_hdr = QHBoxLayout()
        log_hdr.setSpacing(6)
        log_title = QLabel("Журнал недавних команд из Telegram (DialogBridge)")
        log_title.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 700; border: none; background: transparent;")
        log_hdr.addWidget(log_title)
        log_hdr.addStretch()

        refresh_log_btn = QPushButton("Обновить")
        refresh_log_btn.setIcon(create_svg_icon(SVG_REFRESH, "#A1A1AA", "#F4F4F5", 12))
        refresh_log_btn.setIconSize(QSize(12, 12))
        refresh_log_btn.setCursor(Qt.PointingHandCursor)
        refresh_log_btn.setFixedHeight(26)
        refresh_log_btn.setStyleSheet(self._ghost_btn_style())
        refresh_log_btn.clicked.connect(lambda: self._update_tg_bot_log_display(force=True))
        log_hdr.addWidget(refresh_log_btn)

        view_tg_log_btn = QPushButton("Полный журнал")
        view_tg_log_btn.setIcon(create_svg_icon(SVG_SEARCH, "#A1A1AA", "#F4F4F5", 12))
        view_tg_log_btn.setIconSize(QSize(12, 12))
        view_tg_log_btn.setCursor(Qt.PointingHandCursor)
        view_tg_log_btn.setFixedHeight(26)
        view_tg_log_btn.setStyleSheet(self._ghost_btn_style())
        view_tg_log_btn.clicked.connect(self._on_view_full_tg_log)
        log_hdr.addWidget(view_tg_log_btn)

        open_tg_log_btn = QPushButton("Файл лога")
        open_tg_log_btn.setIcon(create_svg_icon(SVG_FOLDER_OPEN, "#A1A1AA", "#F4F4F5", 12))
        open_tg_log_btn.setIconSize(QSize(12, 12))
        open_tg_log_btn.setCursor(Qt.PointingHandCursor)
        open_tg_log_btn.setFixedHeight(26)
        open_tg_log_btn.setStyleSheet(self._ghost_btn_style())
        open_tg_log_btn.clicked.connect(self._on_open_tg_log_file)
        log_hdr.addWidget(open_tg_log_btn)

        clear_log_btn = QPushButton("Очистить")
        clear_log_btn.setIcon(create_svg_icon(SVG_TRASH, "#A1A1AA", "#EF4444", 12))
        clear_log_btn.setIconSize(QSize(12, 12))
        clear_log_btn.setCursor(Qt.PointingHandCursor)
        clear_log_btn.setFixedHeight(26)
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

    def _update_tg_status_display(self, force_online: bool = False):
        if not global_tg_service.is_session_file_present():
            self.tg_badge.setText("НЕ АВТОРИЗОВАН")
            self.tg_badge.setStyleSheet(self._badge_style("warning"))
            self.tg_user_auth_btn.setText("Настроить авторизацию Telethon")
            self.tg_user_auth_btn.setIcon(create_svg_icon(SVG_SETTINGS, "#E4E4E7", "#FFFFFF", 14))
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
            self.tg_badge.setText("АВТОРИЗОВАН")
            self.tg_badge.setStyleSheet(self._badge_style("success"))
            display_phone = f" (+{phone})" if phone else ""
            self.tg_user_auth_btn.setText(f"{name}{display_phone}")
            self.tg_user_auth_btn.setIcon(create_svg_icon(SVG_USER, "#E4E4E7", "#FFFFFF", 14))
            self.tg_user_auth_btn.setStyleSheet(self._secondary_btn_style())
        else:
            self.tg_badge.setText("НЕ АВТОРИЗОВАН")
            self.tg_badge.setStyleSheet(self._badge_style("warning"))
            self.tg_user_auth_btn.setText("Настроить авторизацию Telethon")
            self.tg_user_auth_btn.setIcon(create_svg_icon(SVG_SETTINGS, "#E4E4E7", "#FFFFFF", 14))
            self.tg_user_auth_btn.setStyleSheet(self._secondary_btn_style())

    def _update_tg_bot_status(self, force: bool = False):
        """Обновляет индикатор статуса бота и состояние кнопки запуска только при реальном изменении."""
        running, info = global_tg_bot_service.get_status_summary()
        current_pid = info.get("pid") if info else None
        state_key = (running, current_pid)

        if not force and getattr(self, "_last_bot_state_key", None) == state_key:
            return
        self._last_bot_state_key = state_key

        if running:
            pid_str = f" · PID {current_pid}" if current_pid else ""
            self.tg_bot_badge.setText(f"РАБОТАЕТ{pid_str}")
            self.tg_bot_badge.setStyleSheet(self._badge_style("success"))
            self.tg_bot_toggle_btn.setText("Остановить бота")
            self.tg_bot_toggle_btn.setIcon(create_svg_icon(SVG_PAUSE, "#EF4444", "#FFFFFF", 14))
            self.tg_bot_toggle_btn.setStyleSheet(self._danger_btn_style())
        else:
            self.tg_bot_badge.setText("ОСТАНОВЛЕН")
            self.tg_bot_badge.setStyleSheet(self._badge_style("muted"))
            self.tg_bot_toggle_btn.setText("Запустить бота")
            self.tg_bot_toggle_btn.setIcon(create_svg_icon(SVG_PLAY, "#FFFFFF", "#FFFFFF", 14))
            self.tg_bot_toggle_btn.setStyleSheet(self._primary_btn_style())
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
                self.bot_account_status_btn.setText(f"{name}{phone_str}")
                self.bot_account_status_btn.setIcon(create_svg_icon(SVG_USER, "#A78BFA", "#FFFFFF", 13))
                self.bot_account_status_btn.setStyleSheet(self._purple_btn_style())
                if hasattr(self, "bot_reset_auth_btn"):
                    self.bot_reset_auth_btn.setEnabled(True)
            else:
                self.bot_account_status_btn.setText("Привязать второй аккаунт Telegram")
                self.bot_account_status_btn.setIcon(create_svg_icon(SVG_USER, "#E4E4E7", "#FFFFFF", 13))
                self.bot_account_status_btn.setStyleSheet(self._secondary_btn_style())
                if hasattr(self, "bot_reset_auth_btn"):
                    self.bot_reset_auth_btn.setEnabled(False)

        if hasattr(self, "pw_badge"):
            pw = global_tg_bot_service.get_master_password()
            self.pw_badge.set_password(pw)
            if hasattr(self, "edit_pw_btn"):
                self.edit_pw_btn.setText("Изменить" if pw else "Задать пароль")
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
                "Скриншот готов",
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
            "command": ("#10B981", "rgba(16, 185, 129, 0.12)", "CMD"),
            "system": ("#A1A1AA", "rgba(161, 161, 170, 0.12)", "SYS"),
            "auth": ("#EF4444", "rgba(239, 68, 68, 0.12)", "AUTH"),
            "bridge": ("#F59E0B", "rgba(245, 158, 11, 0.12)", "BRIDGE"),
            "file": ("#10B981", "rgba(16, 185, 129, 0.12)", "FILE"),
        }

        for ev in events:
            row = QFrame()
            row.setStyleSheet("""
                QFrame {
                    background-color: #0B0B0E;
                    border: 1px solid #18181D;
                    border-radius: 6px;
                }
            """)
            rlay = QHBoxLayout(row)
            rlay.setContentsMargins(10, 6, 10, 6)
            rlay.setSpacing(8)

            t_lbl = QLabel(f"[{ev.get('time', '')}]")
            t_lbl.setStyleSheet("color: #71717A; font-size: 11px; font-family: 'JetBrains Mono', 'Consolas', monospace; border: none; background: transparent;")
            rlay.addWidget(t_lbl)

            cat = ev.get("category", "command").lower()
            fg, _bg, badge_txt = cat_colors.get(cat, ("#A1A1AA", "rgba(161, 161, 170, 0.12)", cat.upper()[:6]))
            c_badge = QLabel(f"<span style='color:{fg};'>●</span> {badge_txt}")
            c_badge.setStyleSheet("color: #E4E4E7; background-color: #121217; border: 1px solid #22222A; border-radius: 5px; padding: 2px 7px; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 10px; font-weight: 600;")
            rlay.addWidget(c_badge)

            title_text = ev.get("title", "")
            if ev.get("user"):
                title_text += f" ({ev.get('user')})"
            title_lbl = QLabel(title_text)
            title_lbl.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 500; border: none; background: transparent;")
            rlay.addWidget(title_lbl, 1)

            st = ev.get("status", "success")
            st_text = "Успех" if st == "success" else ("Инфо" if st == "info" else ("Внимание" if st == "warning" else "Ошибка"))
            st_color = "#10B981" if st == "success" else ("#A1A1AA" if st == "info" else ("#F59E0B" if st == "warning" else "#EF4444"))
            s_lbl = QLabel(f"<span style='color:{st_color};'>●</span> {st_text}")
            s_lbl.setStyleSheet("color: #A1A1AA; background-color: #121217; border: 1px solid #22222A; border-radius: 6px; padding: 2px 8px; font-size: 10px; font-weight: 600;")
            rlay.addWidget(s_lbl)

            self.tg_bot_log_layout.addWidget(row)

    def _on_clear_tg_bot_log(self):
        global_tg_bot_service.clear_activity_log()
        self._update_tg_bot_log_display(force=True)
        self.toast_requested.emit("Журнал очищен", "История активности Telegram-бота очищена.", SVG_CHECK)

    def _on_open_tg_log_file(self):
        p = global_tg_bot_service.get_activity_log_path()
        if p and Path(p).exists():
            try:
                os.startfile(str(p))
            except Exception as e:
                self.toast_requested.emit("Ошибка", f"Не удалось открыть файл: {e}", SVG_INFO)
        else:
            self.toast_requested.emit("Лог-файл", "Файл лога активности Telegram-бота еще не создан.", SVG_INFO)

    def _on_view_full_tg_log(self):
        dlg = BotActivityLogViewerDialog(bot_title="Telegram-бот NoiraLimai", bot_type="telegram", service=global_tg_bot_service, parent=self)
        dlg.exec()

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
