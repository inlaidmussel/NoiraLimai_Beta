"""Секция ИИ-движков (Google Gemini API Key и Google AI Pro Web) для IntegrationsMainView."""

from typing import Dict, Any

from PySide6.QtWidgets import (
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QLineEdit,
    QComboBox,
)
from PySide6.QtCore import Qt, QSize

from ui_theme import (
    create_svg_icon,
    SVG_EYE,
    SVG_EYE_OFF,
    SVG_REFRESH,
    SVG_TRASH,
    SVG_SEARCH,
    SVG_GLOBE,
    SVG_SPARKLES,
)
from ui_theme import ToggleSwitch

from .common import (
    GeminiVerificationWorker,
    GeminiWebWorker,
    SVG_CHECK,
    SVG_EYE,
    SVG_EYE_OFF,
    SVG_GEMINI,
    SVG_GLOBE,
    SVG_INFO,
    SVG_REFRESH,
    SVG_SEARCH,
    SVG_SPARKLES,
    SVG_TRASH,
    render_svg_pixmap,
)


class AISectionMixin:
    """Карточки Google Gemini API Key и Google AI Pro (Gemini Web)."""

    def _build_ai_cards(self, cards_layout: QVBoxLayout) -> None:
        # =====================================================================
        # КАРТОЧКА 5: Google Gemini API Key
        # =====================================================================
        self.card_gemini = self._build_card_frame()
        card5_layout = QVBoxLayout(self.card_gemini)
        card5_layout.setContentsMargins(18, 16, 18, 16)
        card5_layout.setSpacing(12)

        h5 = QHBoxLayout()
        h5.setSpacing(10)
        icon5 = QLabel()
        icon5.setPixmap(render_svg_pixmap(SVG_GEMINI, "#8B5CF6", 20))
        icon5.setStyleSheet("background: transparent; border: none;")
        h5.addWidget(icon5)

        t5_box = QVBoxLayout()
        t5_box.setSpacing(2)
        lbl5_title = QLabel("5. Google Gemini API Key")
        lbl5_title.setStyleSheet("color: #F4F4F5; font-size: 14px; font-weight: 700; background: transparent;")
        lbl5_sub = QLabel("Персональный ключ API для глубокого анализа, мультимодального зрения и сложных рассуждений")
        lbl5_sub.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        t5_box.addWidget(lbl5_title)
        t5_box.addWidget(lbl5_sub)
        h5.addLayout(t5_box)
        h5.addStretch()

        self.gemini_badge = QLabel("НЕ НАСТРОЕН")
        self.gemini_badge.setStyleSheet(self._badge_style("muted"))
        h5.addWidget(self.gemini_badge)
        card5_layout.addLayout(h5)

        # Controls 5 (2-col)
        row5 = QHBoxLayout()
        row5.setSpacing(12)

        key_vbox = QVBoxLayout()
        key_vbox.setSpacing(4)
        key_lbl = QLabel("Gemini API Key:")
        key_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600;")
        key_vbox.addWidget(key_lbl)

        key_input_row = QHBoxLayout()
        key_input_row.setSpacing(6)
        self.gemini_key_input = QLineEdit()
        self.gemini_key_input.setPlaceholderText("AIzaSy...")
        self.gemini_key_input.setEchoMode(QLineEdit.Password)
        self.gemini_key_input.setFixedHeight(36)
        self.gemini_key_input.setStyleSheet(self._input_style())
        key_input_row.addWidget(self.gemini_key_input, 1)

        self.toggle_gemini_key_btn = QPushButton()
        self.toggle_gemini_key_btn.setFixedSize(36, 36)
        self.toggle_gemini_key_btn.setCursor(Qt.PointingHandCursor)
        self.toggle_gemini_key_btn.setIcon(create_svg_icon(SVG_EYE, "#A1A1AA", "#F4F4F5", 15))
        self.toggle_gemini_key_btn.setIconSize(QSize(15, 15))
        self.toggle_gemini_key_btn.setStyleSheet(self._eye_btn_style())
        self.toggle_gemini_key_btn.clicked.connect(self._toggle_gemini_key_visibility)
        key_input_row.addWidget(self.toggle_gemini_key_btn)
        key_vbox.addLayout(key_input_row)
        row5.addLayout(key_vbox, 1)

        model_vbox = QVBoxLayout()
        model_vbox.setSpacing(4)
        model_lbl = QLabel("Модель ИИ (Model):")
        model_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600;")
        model_vbox.addWidget(model_lbl)

        self.gemini_model_combo = QComboBox()
        self.gemini_model_combo.setFixedHeight(36)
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
        row5.addLayout(model_vbox, 1)

        card5_layout.addLayout(row5)

        btn_row5 = QHBoxLayout()
        btn_row5.setSpacing(8)

        self.verify_gemini_btn = QPushButton("Проверить работоспособность ключа")
        self.verify_gemini_btn.setIcon(create_svg_icon(SVG_SPARKLES, "#E4E4E7", "#FFFFFF", 13))
        self.verify_gemini_btn.setIconSize(QSize(13, 13))
        self.verify_gemini_btn.setCursor(Qt.PointingHandCursor)
        self.verify_gemini_btn.setFixedHeight(32)
        self.verify_gemini_btn.setStyleSheet(self._secondary_btn_style())
        self.verify_gemini_btn.clicked.connect(self._on_verify_gemini_clicked)
        btn_row5.addWidget(self.verify_gemini_btn)

        btn_row5.addStretch()
        card5_layout.addLayout(btn_row5)

        self.gemini_chk = ToggleSwitch("Использовать персональный Google Gemini API для автономных задач")
        self.gemini_chk.setStyleSheet(self._checkbox_style())
        card5_layout.addWidget(self.gemini_chk)

        cards_layout.addWidget(self.card_gemini)

        # =====================================================================
        # КАРТОЧКА 6: Google AI Pro (Gemini Web — текст и картинки Nano Banana)
        # =====================================================================
        self.card_gemini_web = self._build_card_frame()
        card6_layout = QVBoxLayout(self.card_gemini_web)
        card6_layout.setContentsMargins(18, 16, 18, 16)
        card6_layout.setSpacing(12)

        h6 = QHBoxLayout()
        h6.setSpacing(10)
        icon6 = QLabel()
        icon6.setPixmap(render_svg_pixmap(SVG_GEMINI, "#8B5CF6", 20))
        icon6.setStyleSheet("background: transparent; border: none;")
        h6.addWidget(icon6)

        t6_box = QVBoxLayout()
        t6_box.setSpacing(2)
        lbl6_title = QLabel("6. Google AI Pro (Gemini Web + Nano Banana)")
        lbl6_title.setStyleSheet("color: #F4F4F5; font-size: 14px; font-weight: 700; background: transparent;")
        lbl6_sub = QLabel("Привязка вашего Google-аккаунта с подпиской Pro для диалога и генерации картинок через веб-Gemini")
        lbl6_sub.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        t6_box.addWidget(lbl6_title)
        t6_box.addWidget(lbl6_sub)
        h6.addLayout(t6_box)
        h6.addStretch()

        self.gemini_web_badge = QLabel("НЕ ПРИВЯЗАН")
        self.gemini_web_badge.setStyleSheet(self._badge_style("muted"))
        h6.addWidget(self.gemini_web_badge)
        card6_layout.addLayout(h6)

        acct_row6 = QHBoxLayout()
        acct_row6.setSpacing(8)
        acct_lbl6 = QLabel("Google-аккаунт:")
        acct_lbl6.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600;")
        acct_row6.addWidget(acct_lbl6)

        self.gemini_web_account_combo = QComboBox()
        self.gemini_web_account_combo.setFixedHeight(36)
        self.gemini_web_account_combo.setStyleSheet(self._combo_style())
        self.gemini_web_account_combo.currentIndexChanged.connect(self._on_gemini_web_account_changed)
        acct_row6.addWidget(self.gemini_web_account_combo, 1)

        self.refresh_gemini_web_profiles_btn = QPushButton()
        self.refresh_gemini_web_profiles_btn.setFixedSize(36, 36)
        self.refresh_gemini_web_profiles_btn.setCursor(Qt.PointingHandCursor)
        self.refresh_gemini_web_profiles_btn.setIcon(create_svg_icon(SVG_REFRESH, "#A1A1AA", "#F4F4F5", 14))
        self.refresh_gemini_web_profiles_btn.setIconSize(QSize(14, 14))
        self.refresh_gemini_web_profiles_btn.setToolTip("Обновить список профилей из Google Chrome")
        self.refresh_gemini_web_profiles_btn.setStyleSheet(self._secondary_btn_style())
        self.refresh_gemini_web_profiles_btn.clicked.connect(self._populate_gemini_web_accounts)
        acct_row6.addWidget(self.refresh_gemini_web_profiles_btn)
        card6_layout.addLayout(acct_row6)

        self.gemini_web_account_status_lbl = QLabel("Профиль не выбран")
        self.gemini_web_account_status_lbl.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        card6_layout.addWidget(self.gemini_web_account_status_lbl)

        btn_row6 = QHBoxLayout()
        btn_row6.setSpacing(8)

        self.link_gemini_web_btn = QPushButton("Привязать / Войти в аккаунт")
        self.link_gemini_web_btn.setIcon(create_svg_icon(SVG_GLOBE, "#FFFFFF", "#FFFFFF", 13))
        self.link_gemini_web_btn.setIconSize(QSize(13, 13))
        self.link_gemini_web_btn.setCursor(Qt.PointingHandCursor)
        self.link_gemini_web_btn.setFixedHeight(32)
        self.link_gemini_web_btn.setStyleSheet(self._primary_btn_style())
        self.link_gemini_web_btn.clicked.connect(self._on_link_gemini_web_clicked)
        btn_row6.addWidget(self.link_gemini_web_btn)

        self.confirm_gemini_web_btn = QPushButton("Подтвердить вход")
        self.confirm_gemini_web_btn.setIcon(create_svg_icon(SVG_CHECK, "#10B981", "#FFFFFF", 13))
        self.confirm_gemini_web_btn.setIconSize(QSize(13, 13))
        self.confirm_gemini_web_btn.setCursor(Qt.PointingHandCursor)
        self.confirm_gemini_web_btn.setFixedHeight(32)
        self.confirm_gemini_web_btn.setVisible(False)
        self.confirm_gemini_web_btn.setStyleSheet(
            "QPushButton { background-color: rgba(16, 185, 129, 0.14); border: 1px solid rgba(16, 185, 129, 0.35); border-radius: 8px; "
            "color: #10B981; font-size: 12px; font-weight: 600; padding: 0 12px; }"
            "QPushButton:hover { background-color: rgba(16, 185, 129, 0.25); color: #FFFFFF; }"
        )
        self.confirm_gemini_web_btn.clicked.connect(self._on_confirm_gemini_web_clicked)
        btn_row6.addWidget(self.confirm_gemini_web_btn)

        self.verify_gemini_web_btn = QPushButton("Проверить сессию")
        self.verify_gemini_web_btn.setIcon(create_svg_icon(SVG_SEARCH, "#E4E4E7", "#FFFFFF", 13))
        self.verify_gemini_web_btn.setIconSize(QSize(13, 13))
        self.verify_gemini_web_btn.setCursor(Qt.PointingHandCursor)
        self.verify_gemini_web_btn.setFixedHeight(32)
        self.verify_gemini_web_btn.setStyleSheet(self._secondary_btn_style())
        self.verify_gemini_web_btn.clicked.connect(self._on_verify_gemini_web_clicked)
        btn_row6.addWidget(self.verify_gemini_web_btn)

        self.clear_gemini_web_btn = QPushButton("Сбросить сессию")
        self.clear_gemini_web_btn.setIcon(create_svg_icon(SVG_TRASH, "#EF4444", "#FFFFFF", 13))
        self.clear_gemini_web_btn.setIconSize(QSize(13, 13))
        self.clear_gemini_web_btn.setCursor(Qt.PointingHandCursor)
        self.clear_gemini_web_btn.setFixedHeight(32)
        self.clear_gemini_web_btn.setStyleSheet(self._danger_btn_style())
        self.clear_gemini_web_btn.clicked.connect(self._on_clear_gemini_web_clicked)
        btn_row6.addWidget(self.clear_gemini_web_btn)

        btn_row6.addStretch()
        card6_layout.addLayout(btn_row6)

        self.gemini_web_headless_chk = ToggleSwitch("Выполнять запросы в фоне (скрытый браузер без всплывающего окна)")
        self.gemini_web_headless_chk.setChecked(True)
        self.gemini_web_headless_chk.setStyleSheet(self._checkbox_style())
        card6_layout.addWidget(self.gemini_web_headless_chk)

        cards_layout.addWidget(self.card_gemini_web)

    def _toggle_gemini_key_visibility(self):
        if self.gemini_key_input.echoMode() == QLineEdit.Password:
            self.gemini_key_input.setEchoMode(QLineEdit.Normal)
            self.toggle_gemini_key_btn.setIcon(create_svg_icon(SVG_EYE_OFF, "#8B5CF6", "#F4F4F5", 15))
        else:
            self.gemini_key_input.setEchoMode(QLineEdit.Password)
            self.toggle_gemini_key_btn.setIcon(create_svg_icon(SVG_EYE, "#A1A1AA", "#F4F4F5", 15))

    def _update_gemini_badge(self, state: str):
        if not hasattr(self, "gemini_badge"):
            return
        if state == "verified":
            self.gemini_badge.setText("РАБОТАЕТ")
            self.gemini_badge.setStyleSheet(self._badge_style("success"))
        elif state == "checking":
            self.gemini_badge.setText("ПРОВЕРКА...")
            self.gemini_badge.setStyleSheet(self._badge_style("info"))
        elif state == "error":
            self.gemini_badge.setText("ОШИБКА КЛЮЧА")
            self.gemini_badge.setStyleSheet(self._badge_style("danger"))
        elif state == "not_configured":
            self.gemini_badge.setText("НЕ НАСТРОЕН")
            self.gemini_badge.setStyleSheet(self._badge_style("muted"))
        else:
            self.gemini_badge.setText("В РАЗРАБОТКЕ")
            self.gemini_badge.setStyleSheet(self._badge_style("warning"))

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
        self.verify_gemini_btn.setText("Проверка ключа в Google AI...")
        self._update_gemini_badge("checking")
        self.gemini_status_changed.emit("checking", "Проверка Gemini API Key...")

        self._gemini_worker = GeminiVerificationWorker(key, parent=self)
        self._gemini_worker.result_ready.connect(self._on_gemini_verification_result)
        self._gemini_worker.start()

    def _on_gemini_verification_result(self, ok: bool, message: str, state: str = ""):
        self.verify_gemini_btn.setEnabled(True)
        self.verify_gemini_btn.setText("Проверить работоспособность ключа")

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

    def _populate_gemini_web_accounts(self, _checked: bool = False, selected_key: str = ""):
        if not hasattr(self, "gemini_web_account_combo"):
            return
        from shared.gemini_web_bridge import discover_chrome_profiles

        cur_data = self.gemini_web_account_combo.currentData()
        cur_key = selected_key or (cur_data.get("account_key") if isinstance(cur_data, dict) else "") or str(
            self.mgr.get_gemini_web().get("account_key") or ""
        )

        self.gemini_web_account_combo.blockSignals(True)
        self.gemini_web_account_combo.clear()
        for prof in discover_chrome_profiles():
            self.gemini_web_account_combo.addItem(f"{prof['label']}", prof)
        self.gemini_web_account_combo.addItem(
            "Другой аккаунт Google (выбрать вручную при входе)",
            {"account_key": "custom", "email": "", "label": "Другой аккаунт (вручную)"},
        )

        target_idx = 0
        if cur_key:
            for i in range(self.gemini_web_account_combo.count()):
                d = self.gemini_web_account_combo.itemData(i)
                if isinstance(d, dict) and d.get("account_key") == cur_key:
                    target_idx = i
                    break
        self.gemini_web_account_combo.setCurrentIndex(target_idx)
        self.gemini_web_account_combo.blockSignals(False)
        self._on_gemini_web_account_changed()

    def _selected_gemini_web_account(self) -> Dict[str, str]:
        if hasattr(self, "gemini_web_account_combo"):
            d = self.gemini_web_account_combo.currentData()
            if isinstance(d, dict):
                return {
                    "account_key": str(d.get("account_key") or "custom"),
                    "email": str(d.get("email") or ""),
                    "label": str(d.get("label") or self.gemini_web_account_combo.currentText()),
                }
        return {"account_key": "custom", "email": "", "label": "Другой аккаунт"}

    def _on_gemini_web_account_changed(self):
        acc = self._selected_gemini_web_account()
        try:
            from shared.gemini_web_bridge import global_gemini_web_bridge
            global_gemini_web_bridge.set_account(acc["account_key"], acc["email"])
        except Exception:
            pass
        gw = self.mgr.get_gemini_web()
        same_saved = gw.get("account_key") == acc["account_key"]
        self._sync_gemini_web_card_state(gw if same_saved else {"status": "unknown"})

    def _sync_gemini_web_card_state(self, gw: Dict[str, Any]):
        acc = self._selected_gemini_web_account()
        try:
            from shared.gemini_web_bridge import global_gemini_web_bridge
            global_gemini_web_bridge.set_account(acc["account_key"], acc["email"])
            has_prof = global_gemini_web_bridge.has_saved_profile()
        except Exception:
            has_prof = False

        gw_status = str(gw.get("status") or "not_linked")
        saved_email = str(gw.get("account_email") or acc["email"] or "").strip()
        is_pro = bool(gw.get("is_pro", False))

        if gw_status == "ready" and has_prof:
            self._update_gemini_web_badge("ready")
            pro_lbl = " · Google AI Pro" if is_pro else ""
            if hasattr(self, "gemini_web_account_status_lbl"):
                self.gemini_web_account_status_lbl.setText(f"Привязан профиль: {saved_email or acc['label']}{pro_lbl}")
                self.gemini_web_account_status_lbl.setStyleSheet("color: #10B981; font-size: 11px; font-weight: 600; background: transparent;")
        elif gw_status == "login_required":
            self._update_gemini_web_badge("login_required" if has_prof else "not_linked")
            if hasattr(self, "gemini_web_account_status_lbl"):
                self.gemini_web_account_status_lbl.setText("Требуется вход в выбранный Google-аккаунт")
                self.gemini_web_account_status_lbl.setStyleSheet("color: #F59E0B; font-size: 11px; background: transparent;")
        elif gw_status == "error":
            self._update_gemini_web_badge("error")
        elif has_prof:
            self._update_gemini_web_badge("ready")
            if hasattr(self, "gemini_web_account_status_lbl"):
                self.gemini_web_account_status_lbl.setText(f"Сохранен профиль для {saved_email or acc['label']} (нажмите «Проверить сессию»)")
                self.gemini_web_account_status_lbl.setStyleSheet("color: #A78BFA; font-size: 11px; background: transparent;")
        else:
            self._update_gemini_web_badge("not_linked")
            if hasattr(self, "gemini_web_account_status_lbl"):
                self.gemini_web_account_status_lbl.setText(f"Аккаунт {saved_email or acc['label']} ещё не привязан — нажмите «Привязать / Войти»")
                self.gemini_web_account_status_lbl.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")

    def _update_gemini_web_badge(self, state: str):
        if not hasattr(self, "gemini_web_badge"):
            return
        if state == "ready":
            self.gemini_web_badge.setText("ПОДКЛЮЧЕНО (PRO)")
            kind = "success"
        elif state == "checking":
            self.gemini_web_badge.setText("ПРОВЕРКА...")
            kind = "info"
        elif state == "login_required":
            self.gemini_web_badge.setText("НУЖЕН ВХОД")
            kind = "warning"
        elif state == "error":
            self.gemini_web_badge.setText("ОШИБКА")
            kind = "danger"
        else:
            self.gemini_web_badge.setText("НЕ ПРИВЯЗАН")
            kind = "muted"
        self.gemini_web_badge.setStyleSheet(self._badge_style(kind))

    def _on_link_gemini_web_clicked(self):
        import threading

        acc = self._selected_gemini_web_account()
        self._gemini_web_confirm_event = threading.Event()

        self.link_gemini_web_btn.setEnabled(False)
        self.verify_gemini_web_btn.setEnabled(False)
        self.gemini_web_account_combo.setEnabled(False)
        self.link_gemini_web_btn.setText("Войдите в окне Chrome...")
        self.confirm_gemini_web_btn.setVisible(True)
        self._update_gemini_web_badge("checking")
        self.gemini_web_status_changed.emit("checking", f"Войдите в {acc['email'] or 'нужный аккаунт Google'} и нажмите «Подтвердить вход»...")

        self._gemini_web_worker = GeminiWebWorker(
            mode="login",
            account_key=acc["account_key"],
            email=acc["email"],
            confirm_event=self._gemini_web_confirm_event,
            parent=self,
        )
        self._gemini_web_worker.result_ready.connect(self._on_gemini_web_worker_result)
        self._gemini_web_worker.start()

    def _on_confirm_gemini_web_clicked(self):
        ev = getattr(self, "_gemini_web_confirm_event", None)
        if ev is not None:
            ev.set()
        self.confirm_gemini_web_btn.setEnabled(False)
        self.confirm_gemini_web_btn.setText("Проверка входа...")

    def _on_verify_gemini_web_clicked(self):
        acc = self._selected_gemini_web_account()
        self.link_gemini_web_btn.setEnabled(False)
        self.verify_gemini_web_btn.setEnabled(False)
        self.gemini_web_account_combo.setEnabled(False)
        self.verify_gemini_web_btn.setText("Проверка сессии...")
        self._update_gemini_web_badge("checking")
        self.gemini_web_status_changed.emit("checking", f"Проверка веб-сессии ({acc['email'] or acc['account_key']})...")

        self._gemini_web_worker = GeminiWebWorker(
            mode="check",
            account_key=acc["account_key"],
            email=acc["email"],
            parent=self,
        )
        self._gemini_web_worker.result_ready.connect(self._on_gemini_web_worker_result)
        self._gemini_web_worker.start()

    def _on_gemini_web_worker_result(self, ok: bool, message: str, state: str, info: object = None):
        self.link_gemini_web_btn.setEnabled(True)
        self.verify_gemini_web_btn.setEnabled(True)
        self.gemini_web_account_combo.setEnabled(True)
        self.link_gemini_web_btn.setText("Привязать / Войти в аккаунт")
        self.verify_gemini_web_btn.setText("Проверить сессию")
        self.confirm_gemini_web_btn.setVisible(False)
        self.confirm_gemini_web_btn.setEnabled(True)
        self.confirm_gemini_web_btn.setText("Подтвердить вход")

        acc = self._selected_gemini_web_account()
        info_dict = info if isinstance(info, dict) else {}
        detected_email = str(info_dict.get("email") or acc["email"] or "").strip()
        is_pro = bool(info_dict.get("is_pro", False))

        norm_state = "ready" if ok else (state or "error")
        self.mgr.update_gemini_web(
            account_key=acc["account_key"],
            account_email=detected_email,
            account_label=acc["label"],
            is_pro=is_pro,
            status=norm_state,
            status_label="Подключено (Pro)" if ok else "Требуется вход",
            enabled=ok,
            headless=self.gemini_web_headless_chk.isChecked(),
            auto_save=True,
        )
        self._sync_gemini_web_card_state(self.mgr.get_gemini_web())
        self.gemini_web_status_changed.emit(norm_state, message)
        self.toast_requested.emit("Google AI Pro (Web)", message, SVG_CHECK if ok else SVG_INFO)

    def _on_clear_gemini_web_clicked(self):
        from shared.gemini_web_bridge import global_gemini_web_bridge
        acc = self._selected_gemini_web_account()
        global_gemini_web_bridge.set_account(acc["account_key"], acc["email"])
        ok, msg = global_gemini_web_bridge.clear_session()
        self.mgr.update_gemini_web(
            account_key=acc["account_key"],
            account_email=acc["email"],
            status="not_linked",
            status_label="Не привязан",
            enabled=False,
            is_pro=False,
            auto_save=True,
        )
        self._sync_gemini_web_card_state(self.mgr.get_gemini_web())
        self.gemini_web_status_changed.emit("not_linked", msg)
        self.toast_requested.emit("Google AI Pro (Web)", msg, SVG_CHECK if ok else SVG_INFO)
