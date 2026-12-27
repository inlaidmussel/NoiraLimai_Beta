"""Главный виджет вкладки «Интеграции» (IntegrationsMainView)."""

from typing import Dict, Optional

from PySide6 import QtGui
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QFrame,
)
from PySide6.QtCore import (
    Qt,
    Signal,
    QSize,
    QTimer,
)

from integrations_manager import IntegrationsManager, global_integrations_mgr
from telegram_bot_service import global_tg_bot_service
from discord_service import global_discord_service
from smooth_scroll import SmoothScrollArea
from ui_theme import create_svg_icon, SVG_REFRESH

from .common import (
    IntegrationsStyleMixin,
    SVG_CHECK,
    SVG_INFO,
    SVG_REFRESH,
)

from .telegram_section import TelegramSectionMixin
from .discord_section import DiscordSectionMixin
from .gmail_section import GmailSectionMixin
from .ai_section import AISectionMixin


class IntegrationsMainView(
    TelegramSectionMixin,
    DiscordSectionMixin,
    GmailSectionMixin,
    AISectionMixin,
    IntegrationsStyleMixin,
    QWidget,
):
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
    gemini_web_status_changed = Signal(str, str)  # (state, detail)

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
                background-color: #000000;
            }
        """)

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(24, 20, 24, 20)
        root_layout.setSpacing(14)

        # ---------------------------------------------------------------------
        # 1. Верхняя панель (Header)
        # ---------------------------------------------------------------------
        top_bar = QHBoxLayout()
        top_bar.setSpacing(12)

        header_vbox = QVBoxLayout()
        header_vbox.setSpacing(2)

        self.title_label = QLabel("Интеграции и аккаунты")
        self.title_label.setProperty("role", "h1")
        header_vbox.addWidget(self.title_label)

        self.subtitle_label = QLabel("Подключение внешних сервисов и аккаунтов для автономных действий NoiraLimai")
        self.subtitle_label.setProperty("role", "subtitle")
        header_vbox.addWidget(self.subtitle_label)

        top_bar.addLayout(header_vbox)
        top_bar.addStretch()

        root_layout.addLayout(top_bar)

        # Сегментированные подвкладки: Telegram | Discord | Gmail | ИИ-движки
        seg_bar = QFrame()
        seg_bar.setObjectName("IntegrationsSubtabBar")
        seg_bar.setStyleSheet(
            "QFrame#IntegrationsSubtabBar { background: #0B0B0E; border: 1px solid #18181D; border-radius: 10px; }"
        )
        seg_lay = QHBoxLayout(seg_bar)
        seg_lay.setContentsMargins(4, 4, 4, 4)
        seg_lay.setSpacing(4)
        self._subtab_buttons: Dict[str, QPushButton] = {}
        self._current_subtab = "telegram"
        for key, title in (
            ("telegram", "Telegram"),
            ("discord", "Discord"),
            ("gmail", "Gmail"),
            ("ai", "ИИ-движки"),
        ):
            btn = QPushButton(title)
            btn.setObjectName(f"IntegrationsTab_{key}")
            btn.setCheckable(True)
            btn.setFixedHeight(30)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, k=key: self.set_subtab(k))
            seg_lay.addWidget(btn)
            self._subtab_buttons[key] = btn
        seg_bar.setMaximumWidth(460)
        root_layout.addWidget(seg_bar)

        # ---------------------------------------------------------------------
        # 2. Скроллируемая область с карточками интеграций
        # ---------------------------------------------------------------------
        self.scroll_area = SmoothScrollArea()
        self.scroll_area.setObjectName("IntegrationsScrollArea")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setAlignment(Qt.AlignHCenter)
        self.scroll_area.setFrameShape(QFrame.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll_area.setStyleSheet("#IntegrationsScrollArea { background: transparent; border: none; }")

        cards_container = QWidget()
        cards_container.setObjectName("CardsContainer")
        cards_container.setMaximumWidth(1160)
        cards_container.setStyleSheet("#CardsContainer { background: transparent; }")

        cards_layout = QVBoxLayout(cards_container)
        cards_layout.setContentsMargins(0, 4, 8, 72)
        cards_layout.setSpacing(14)


        self._build_telegram_cards(cards_layout)

        self._build_gmail_card(cards_layout)

        self._build_discord_card(cards_layout)

        self._build_ai_cards(cards_layout)
        cards_layout.addStretch()

        self.scroll_area.setWidget(cards_container)
        root_layout.addWidget(self.scroll_area, 1)

        # ---------------------------------------------------------------------
        # 3. Нижняя панель действий (Action Bar)
        # ---------------------------------------------------------------------
        footer_frame = QFrame()
        footer_frame.setFixedHeight(56)
        footer_frame.setStyleSheet("""
            background-color: #050507;
            border-top: 1px solid #18181D;
        """)
        footer_layout = QHBoxLayout(footer_frame)
        footer_layout.setContentsMargins(0, 10, 0, 2)
        footer_layout.setSpacing(12)

        self.reset_btn = QPushButton("Сбросить поля")
        self.reset_btn.setIcon(create_svg_icon(SVG_REFRESH, "#A1A1AA", "#F4F4F5", 13))
        self.reset_btn.setIconSize(QSize(13, 13))
        self.reset_btn.setCursor(Qt.PointingHandCursor)
        self.reset_btn.setFixedHeight(36)
        self.reset_btn.setStyleSheet(self._secondary_btn_style())
        self.reset_btn.clicked.connect(self._on_reset_clicked)
        footer_layout.addWidget(self.reset_btn)

        footer_layout.addStretch()

        self.save_btn = QPushButton("Сохранить параметры")
        self.save_btn.setIcon(create_svg_icon(SVG_CHECK, "#FFFFFF", "#FFFFFF", 14))
        self.save_btn.setIconSize(QSize(14, 14))
        self.save_btn.setCursor(Qt.PointingHandCursor)
        self.save_btn.setFixedHeight(36)
        self.save_btn.setMinimumWidth(200)
        self.save_btn.setStyleSheet(self._primary_btn_style())
        self.save_btn.clicked.connect(self.save_settings)
        footer_layout.addWidget(self.save_btn)

        root_layout.addWidget(footer_frame)
        self.set_subtab("telegram")

    def set_subtab(self, key: str) -> None:
        valid = {"telegram", "discord", "gmail", "ai"}
        target = key if key in valid else "telegram"
        self._current_subtab = target
        for k, btn in getattr(self, "_subtab_buttons", {}).items():
            active = (k == target)
            btn.blockSignals(True)
            btn.setChecked(active)
            btn.blockSignals(False)
            btn.setStyleSheet(
                "QPushButton { background: #181822; color: #FFFFFF; border: 1px solid #8B5CF6; "
                "border-radius: 7px; font-size: 12px; font-weight: 600; padding: 0 14px; }"
                if active
                else "QPushButton { background: transparent; color: #A1A1AA; border: 1px solid transparent; "
                     "border-radius: 7px; font-size: 12px; font-weight: 500; padding: 0 14px; }"
                     "QPushButton:hover { color: #FFFFFF; background: #121217; }"
            )
        card_groups = {
            "telegram": (getattr(self, "card_tg_user", None), getattr(self, "card_tg_bot", None)),
            "discord": (getattr(self, "card_discord", None),),
            "gmail": (getattr(self, "card_gmail", None),),
            "ai": (getattr(self, "card_gemini", None), getattr(self, "card_gemini_web", None)),
        }
        for grp_key, widgets in card_groups.items():
            vis = (grp_key == target)
            for w in widgets:
                if w is not None:
                    w.setVisible(vis)
        if hasattr(self, "scroll_area") and self.scroll_area.verticalScrollBar() is not None:
            self.scroll_area.verticalScrollBar().setValue(0)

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
        was_tg_win_blocked = self.tg_bot_autostart_win_chk.blockSignals(True)
        self.tg_bot_autostart_win_chk.setChecked(global_tg_bot_service.is_windows_autostart_enabled())
        self.tg_bot_autostart_win_chk.blockSignals(was_tg_win_blocked)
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
            was_dc_win_blocked = self.discord_autostart_win_chk.blockSignals(True)
            self.discord_autostart_win_chk.setChecked(global_discord_service.is_windows_autostart_enabled())
            self.discord_autostart_win_chk.blockSignals(was_dc_win_blocked)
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

        # 6. Google AI Pro (Gemini Web)
        gw = cfg.get("gemini_web", {})
        if hasattr(self, "gemini_web_headless_chk"):
            self.gemini_web_headless_chk.setChecked(bool(gw.get("headless", True)))
        self._populate_gemini_web_accounts(selected_key=str(gw.get("account_key") or ""))
        self._sync_gemini_web_card_state(gw)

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
        interval_map = [1, 2, 5, 15, 30, 60]
        interval_idx = self.gmail_interval_combo.currentIndex()
        interval = interval_map[interval_idx] if 0 <= interval_idx < len(interval_map) else 2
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

        # 6. Google AI Pro (Gemini Web)
        gw_headless = self.gemini_web_headless_chk.isChecked() if hasattr(self, "gemini_web_headless_chk") else True
        sel_data = self.gemini_web_account_combo.currentData() if hasattr(self, "gemini_web_account_combo") else None
        sel_key = str(sel_data.get("account_key") or "custom") if isinstance(sel_data, dict) else None
        sel_email = str(sel_data.get("email") or "") if isinstance(sel_data, dict) else None
        sel_lbl = self.gemini_web_account_combo.currentText() if hasattr(self, "gemini_web_account_combo") else None
        self.mgr.update_gemini_web(
            account_key=sel_key,
            account_email=sel_email,
            account_label=sel_lbl,
            headless=gw_headless,
            auto_save=False,
        )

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
