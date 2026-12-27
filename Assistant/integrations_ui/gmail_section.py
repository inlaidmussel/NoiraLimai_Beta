"""Секция Gmail IMAP (верификация и ручная проверка писем) для IntegrationsMainView."""

from PySide6.QtWidgets import (
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QLineEdit,
    QComboBox,
    QApplication,
)
from PySide6.QtCore import Qt, QSize

from ui_theme import (
    create_svg_icon,
    SVG_EYE,
    SVG_EYE_OFF,
    SVG_HELP,
    SVG_REFRESH,
)
from ui_theme import ToggleSwitch

from .common import (
    SVG_CHECK,
    SVG_EYE,
    SVG_EYE_OFF,
    SVG_GMAIL,
    SVG_HELP,
    SVG_INFO,
    SVG_REFRESH,
    render_svg_pixmap,
)

from .dialogs import GmailInstructionDialog


class GmailSectionMixin:
    """Карточка Gmail IMAP, верификация, проверка почты и сохранение настроек."""

    def _build_gmail_card(self, cards_layout: QVBoxLayout) -> None:
        # =====================================================================
        # КАРТОЧКА 3: Почта Gmail (Progressive Disclosure [?])
        # =====================================================================
        self.card_gmail = self._build_card_frame()
        card3_layout = QVBoxLayout(self.card_gmail)
        card3_layout.setContentsMargins(18, 16, 18, 16)
        card3_layout.setSpacing(12)

        # Header 3
        h3 = QHBoxLayout()
        h3.setSpacing(10)
        icon3 = QLabel()
        icon3.setPixmap(render_svg_pixmap(SVG_GMAIL, "#8B5CF6", 20))
        icon3.setStyleSheet("background: transparent; border: none;")
        h3.addWidget(icon3)

        t3_box = QVBoxLayout()
        t3_box.setSpacing(2)
        lbl3_title = QLabel("3. Почта Gmail")
        lbl3_title.setStyleSheet("color: #F4F4F5; font-size: 14px; font-weight: 700; background: transparent;")
        lbl3_sub = QLabel("Мониторинг входящей почты, уведомления в диалог NoiraLimai и Telegram юзеру-хозяину")
        lbl3_sub.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        t3_box.addWidget(lbl3_title)
        t3_box.addWidget(lbl3_sub)
        h3.addLayout(t3_box)
        h3.addStretch()

        self.gmail_instructions_btn = QPushButton()
        self.gmail_instructions_btn.setIcon(create_svg_icon(SVG_HELP, "#A1A1AA", "#F4F4F5", 14))
        self.gmail_instructions_btn.setIconSize(QSize(14, 14))
        self.gmail_instructions_btn.setFixedSize(28, 28)
        self.gmail_instructions_btn.setCursor(Qt.PointingHandCursor)
        self.gmail_instructions_btn.setToolTip("Пошаговая инструкция подключения Gmail и FAQ")
        self.gmail_instructions_btn.setStyleSheet(self._help_btn_style())
        self.gmail_instructions_btn.clicked.connect(self._on_gmail_instructions_clicked)
        self.gmail_full_guide_btn = self.gmail_instructions_btn
        h3.addWidget(self.gmail_instructions_btn)

        self.gmail_badge = QLabel("НЕ НАСТРОЕНО")
        self.gmail_badge.setStyleSheet(self._badge_style("muted"))
        h3.addWidget(self.gmail_badge)
        card3_layout.addLayout(h3)

        # Controls 3 - 2-col Grid Row 1 (Email + App Password)
        row3 = QHBoxLayout()
        row3.setSpacing(12)

        email_vbox = QVBoxLayout()
        email_vbox.setSpacing(4)
        email_lbl = QLabel("Gmail адрес:")
        email_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600;")
        email_vbox.addWidget(email_lbl)

        self.gmail_input = QLineEdit()
        self.gmail_input.setPlaceholderText("username@gmail.com")
        self.gmail_input.setFixedHeight(36)
        self.gmail_input.setStyleSheet(self._input_style())
        email_vbox.addWidget(self.gmail_input)
        row3.addLayout(email_vbox, 1)

        pass_vbox = QVBoxLayout()
        pass_vbox.setSpacing(4)
        pass_lbl = QLabel("Пароль приложения (App Password):")
        pass_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600;")
        pass_vbox.addWidget(pass_lbl)

        pass_input_row = QHBoxLayout()
        pass_input_row.setSpacing(6)
        self.gmail_pass_input = QLineEdit()
        self.gmail_pass_input.setPlaceholderText("xxxx xxxx xxxx xxxx")
        self.gmail_pass_input.setEchoMode(QLineEdit.Password)
        self.gmail_pass_input.setFixedHeight(36)
        self.gmail_pass_input.setStyleSheet(self._input_style())
        pass_input_row.addWidget(self.gmail_pass_input, 1)

        self.toggle_gmail_pass_btn = QPushButton()
        self.toggle_gmail_pass_btn.setFixedSize(36, 36)
        self.toggle_gmail_pass_btn.setCursor(Qt.PointingHandCursor)
        self.toggle_gmail_pass_btn.setIcon(create_svg_icon(SVG_EYE, "#A1A1AA", "#F4F4F5", 15))
        self.toggle_gmail_pass_btn.setIconSize(QSize(15, 15))
        self.toggle_gmail_pass_btn.setStyleSheet(self._eye_btn_style())
        self.toggle_gmail_pass_btn.clicked.connect(self._toggle_gmail_pass_visibility)
        pass_input_row.addWidget(self.toggle_gmail_pass_btn)
        pass_vbox.addLayout(pass_input_row)
        row3.addLayout(pass_vbox, 1)

        card3_layout.addLayout(row3)

        # Controls 3 - 2-col Grid Row 2 (Interval + Telegram Owner)
        owner_row = QHBoxLayout()
        owner_row.setSpacing(12)

        interval_vbox = QVBoxLayout()
        interval_vbox.setSpacing(4)
        interval_lbl = QLabel("Интервал проверки:")
        interval_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600;")
        interval_vbox.addWidget(interval_lbl)

        self.gmail_interval_combo = QComboBox()
        self.gmail_interval_combo.setFixedHeight(36)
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
        owner_row.addLayout(interval_vbox, 1)

        owner_vbox = QVBoxLayout()
        owner_vbox.setSpacing(4)
        owner_lbl = QLabel("Telegram юзера-хозяина бота для уведомлений:")
        owner_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600;")
        owner_vbox.addWidget(owner_lbl)

        self.gmail_tg_owner_input = QLineEdit()
        self.gmail_tg_owner_input.setPlaceholderText("@username или Telegram Chat ID")
        self.gmail_tg_owner_input.setFixedHeight(36)
        self.gmail_tg_owner_input.setStyleSheet(self._input_style())
        owner_vbox.addWidget(self.gmail_tg_owner_input)
        owner_row.addLayout(owner_vbox, 1)

        card3_layout.addLayout(owner_row)

        self.gmail_tg_channel_info = QLabel("Канал доставки Telegram: через бота NoiraLimai (@noiralimai)")
        self.gmail_tg_channel_info.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        card3_layout.addWidget(self.gmail_tg_channel_info)

        # Buttons row 3
        btn_row3 = QHBoxLayout()
        btn_row3.setSpacing(8)

        self.save_gmail_btn = QPushButton("Сохранить Gmail")
        self.save_gmail_btn.setIcon(create_svg_icon(SVG_CHECK, "#FFFFFF", "#FFFFFF", 14))
        self.save_gmail_btn.setIconSize(QSize(14, 14))
        self.save_gmail_btn.setCursor(Qt.PointingHandCursor)
        self.save_gmail_btn.setFixedHeight(32)
        self.save_gmail_btn.setStyleSheet(self._primary_btn_style())
        self.save_gmail_btn.clicked.connect(self._on_save_gmail_clicked)
        btn_row3.addWidget(self.save_gmail_btn)

        self.verify_gmail_btn = QPushButton("Проверить подключение")
        self.verify_gmail_btn.setIcon(create_svg_icon(SVG_GMAIL, "#E4E4E7", "#FFFFFF", 13))
        self.verify_gmail_btn.setIconSize(QSize(13, 13))
        self.verify_gmail_btn.setCursor(Qt.PointingHandCursor)
        self.verify_gmail_btn.setFixedHeight(32)
        self.verify_gmail_btn.setStyleSheet(self._secondary_btn_style())
        self.verify_gmail_btn.clicked.connect(self._on_verify_gmail_clicked)
        btn_row3.addWidget(self.verify_gmail_btn)

        self.check_gmail_now_btn = QPushButton("Проверить почту сейчас")
        self.check_gmail_now_btn.setIcon(create_svg_icon(SVG_REFRESH, "#E4E4E7", "#FFFFFF", 13))
        self.check_gmail_now_btn.setIconSize(QSize(13, 13))
        self.check_gmail_now_btn.setCursor(Qt.PointingHandCursor)
        self.check_gmail_now_btn.setFixedHeight(32)
        self.check_gmail_now_btn.setStyleSheet(self._secondary_btn_style())
        self.check_gmail_now_btn.clicked.connect(self._on_check_gmail_now_clicked)
        btn_row3.addWidget(self.check_gmail_now_btn)

        btn_row3.addStretch()
        card3_layout.addLayout(btn_row3)

        # Checkboxes row 3
        chk_layout3 = QVBoxLayout()
        chk_layout3.setSpacing(8)

        self.gmail_chk = ToggleSwitch("Включить фоновый мониторинг новых писем Gmail")
        self.gmail_chk.setStyleSheet(self._checkbox_style())
        chk_layout3.addWidget(self.gmail_chk)

        sub_chk_row = QHBoxLayout()
        sub_chk_row.setSpacing(20)

        self.gmail_notify_dialog_chk = ToggleSwitch("Уведомлять в диалог NoiraLimai на ПК")
        self.gmail_notify_dialog_chk.setChecked(True)
        self.gmail_notify_dialog_chk.setStyleSheet(self._checkbox_style())
        sub_chk_row.addWidget(self.gmail_notify_dialog_chk)

        self.gmail_notify_tg_chk = ToggleSwitch("Уведомлять в Telegram юзеру-хозяину бота")
        self.gmail_notify_tg_chk.setChecked(True)
        self.gmail_notify_tg_chk.setStyleSheet(self._checkbox_style())
        sub_chk_row.addWidget(self.gmail_notify_tg_chk)

        self.gmail_sound_chk = ToggleSwitch("Звуковое оповещение")
        self.gmail_sound_chk.setChecked(True)
        self.gmail_sound_chk.setStyleSheet(self._checkbox_style())
        sub_chk_row.addWidget(self.gmail_sound_chk)

        sub_chk_row.addStretch()
        chk_layout3.addLayout(sub_chk_row)
        card3_layout.addLayout(chk_layout3)

        cards_layout.addWidget(self.card_gmail)

    def _toggle_gmail_pass_visibility(self):
        if self.gmail_pass_input.echoMode() == QLineEdit.Password:
            self.gmail_pass_input.setEchoMode(QLineEdit.Normal)
            self.toggle_gmail_pass_btn.setIcon(create_svg_icon(SVG_EYE_OFF, "#8B5CF6", "#F4F4F5", 15))
        else:
            self.gmail_pass_input.setEchoMode(QLineEdit.Password)
            self.toggle_gmail_pass_btn.setIcon(create_svg_icon(SVG_EYE, "#A1A1AA", "#F4F4F5", 15))

    def _update_gmail_badge(self, status: str, label: str = ""):
        if status in ("connected", "verified"):
            text = label.upper() if label else "ПОДКЛЮЧЕНО"
            style = self._badge_style("success")
        elif status == "checking":
            text = "ПРОВЕРКА..."
            style = self._badge_style("warning")
        elif status == "error":
            text = label.upper() if label else "ОШИБКА АВТОРИЗАЦИИ"
            style = self._badge_style("danger")
        else:
            text = "НЕ НАСТРОЕНО"
            style = self._badge_style("muted")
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
        self.verify_gmail_btn.setText("Проверка подключения...")

        try:
            from gmail_service import GmailVerificationWorker
            self._gmail_verify_worker = GmailVerificationWorker(email_addr, app_password)
            self._gmail_verify_worker.result_ready.connect(self._on_gmail_verified)
            self._gmail_verify_worker.start()
        except Exception as e:
            self.verify_gmail_btn.setEnabled(True)
            self.verify_gmail_btn.setText("Проверить подключение")
            self._update_gmail_badge("error", "ОШИБКА")
            self.toast_requested.emit("Ошибка запуска проверки", str(e), SVG_INFO)

    def _on_gmail_verified(self, success: bool, message: str, unread_count: int):
        self.verify_gmail_btn.setEnabled(True)
        self.verify_gmail_btn.setText("Проверить подключение")

        if success:
            self._update_gmail_badge("connected", "ПОДКЛЮЧЕНО")
            self.mgr.update_gmail_status("connected", "Подключено")
            self.toast_requested.emit(
                "Gmail подключен",
                f"Подключение успешно! Непрочитанных писем в ящике: {unread_count}",
                SVG_GMAIL
            )
        else:
            low_msg = (message or "").lower()
            is_auth_err = any(k in low_msg for k in ("авторизац", "пароль", "authenticationfailed", "логин"))
            badge_lbl = "ОШИБКА АВТОРИЗАЦИИ" if is_auth_err else "ОШИБКА СЕТИ"
            status_lbl = "Ошибка авторизации" if is_auth_err else "Ошибка сети / TLS"
            self._update_gmail_badge("error", badge_lbl)
            self.mgr.update_gmail_status("error", status_lbl)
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
        self.check_gmail_now_btn.setText("Проверка почты...")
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
            self.check_gmail_now_btn.setText("Проверить почту сейчас")
            self.toast_requested.emit("Ошибка проверки почты", str(e), SVG_INFO)

    def _on_new_emails_found(self, new_emails: list):
        self._manual_new_emails_count = len(new_emails)
        for em in new_emails:
            self.new_email_received.emit(em)

    def _on_manual_gmail_check_finished(self, total_unread: int, err: str):
        self.check_gmail_now_btn.setEnabled(True)
        self.check_gmail_now_btn.setText("Проверить почту сейчас")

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
                    f"**Проверка почты Gmail:**\n"
                    f"Все входящие письма синхронизированы. Всего непрочитанных в папке «Входящие»: **{total_unread}**.\n"
                    f"Фоновый мониторинг активен — при поступлении любого нового входящего письма NoiraLimai "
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
            status="checking" if (email_addr and app_password) else "not_configured",
            status_label="Проверка..." if (email_addr and app_password) else "Не настроено",
            auto_save=True
        )
        self.settings_saved.emit()
        if not (email_addr and app_password):
            self._update_gmail_badge("not_configured", "НЕ НАСТРОЕНО")
            self.toast_requested.emit(
                "Настройки Gmail сохранены",
                "Укажите email и пароль приложения, чтобы запустить проверку.",
                SVG_INFO
            )
            return

        # Не ставим ложный зелёный статус до реального ответа IMAP-сервера
        self._update_gmail_badge("checking", "ПРОВЕРКА...")
        self.save_gmail_btn.setEnabled(False)
        self.toast_requested.emit(
            "Настройки Gmail сохранены",
            "Проверяю подключение к imap.gmail.com:993...",
            SVG_INFO
        )
        try:
            from gmail_service import GmailVerificationWorker
            self._gmail_verify_worker = GmailVerificationWorker(email_addr, app_password)
            self._gmail_verify_worker.result_ready.connect(self._on_gmail_save_verified)
            self._gmail_verify_worker.start()
        except Exception as e:
            self.save_gmail_btn.setEnabled(True)
            self._update_gmail_badge("error", "ОШИБКА СЕТИ")
            self.mgr.update_gmail_status("error", f"Ошибка сети: {e}")
            self.toast_requested.emit("Ошибка подключения Gmail", str(e), SVG_INFO)

    def _on_gmail_save_verified(self, success: bool, message: str, unread_count: int):
        self.save_gmail_btn.setEnabled(True)
        self._on_gmail_verified(success, message, unread_count)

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
