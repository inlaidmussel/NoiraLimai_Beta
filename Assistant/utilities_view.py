"""
utilities_view.py - Каталог открытых утилит настройки и оптимизации ПК.
"""

from __future__ import annotations

from typing import List

from PySide6 import QtCore, QtGui
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from smooth_scroll import SmoothScrollArea
from ui_theme import SVG_CHECK, SVG_INFO
from utilities_manager import InstallWorker, UtilitiesManager, UtilityInfo


class UtilityCardWidget(QFrame):
    launch_requested = Signal(object)
    install_requested = Signal(object)

    def __init__(self, util: UtilityInfo, mgr: UtilitiesManager, parent=None, defer_refresh: bool = False):
        super().__init__(parent)
        self.util = util
        self.mgr = mgr
        self._defer_refresh = defer_refresh
        self.setObjectName("UtilityCard")
        self._build_card()

    def _build_card(self):
        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(16, 14, 16, 14)
        vbox.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)

        cat_badge = QLabel(self.util.category.upper())
        cat_badge.setObjectName("UtilityCategoryBadge")
        top_row.addWidget(cat_badge)

        title = QLabel(self.util.name)
        title.setObjectName("UtilityTitle")
        title.setStyleSheet("background: transparent; border: none;")
        top_row.addWidget(title)
        top_row.addStretch()

        self.status_badge = QLabel()
        top_row.addWidget(self.status_badge)
        vbox.addLayout(top_row)

        desc = QLabel(self.util.description)
        desc.setObjectName("UtilityDescription")
        desc.setStyleSheet("background: transparent; border: none;")
        desc.setWordWrap(True)
        vbox.addWidget(desc)

        vbox.addStretch()

        bot_row = QHBoxLayout()
        bot_row.setSpacing(8)

        github_btn = QPushButton("GitHub ↗")
        github_btn.setObjectName("UtilityGithubBtn")
        github_btn.setCursor(Qt.PointingHandCursor)
        github_btn.clicked.connect(self._open_github)
        bot_row.addWidget(github_btn)

        bot_row.addStretch()

        self.action_btn = QPushButton()
        self.action_btn.setObjectName("UtilityActionBtn")
        self.action_btn.setCursor(Qt.PointingHandCursor)
        self.action_btn.clicked.connect(self._on_action_clicked)
        bot_row.addWidget(self.action_btn)

        vbox.addLayout(bot_row)
        if not self._defer_refresh:
            self.refresh_state()
        else:
            self.status_badge.setText("ПРОВЕРКА...")
            self.status_badge.setObjectName("UtilityStatusNotInstalled")
            self.action_btn.setText("  ОТКРЫТЬ")
            self.action_btn.setEnabled(True)

    def refresh_state(self):
        is_inst = self.mgr.is_installed(self.util)
        if is_inst:
            self.status_badge.setText("✓ УСТАНОВЛЕНА")
            self.status_badge.setObjectName("UtilityStatusInstalled")
            self.action_btn.setText("  ЗАПУСТИТЬ")
            self.action_btn.setEnabled(True)
            self.action_btn.setStyleSheet("""
                QPushButton {
                    background-color: #7C3AED;
                    color: #FFFFFF;
                    border: none;
                    border-radius: 8px;
                    padding: 6px 14px;
                    font-size: 11px;
                    font-weight: 700;
                }
                QPushButton:hover {
                    background-color: #8B5CF6;
                }
            """)
        else:
            self.status_badge.setText("НЕ УСТАНОВЛЕНА")
            self.status_badge.setObjectName("UtilityStatusNotInstalled")
            install_label = "  УСТАНОВИТЬ (WINGET)" if self.util.winget_id else "  УСТАНОВИТЬ (GITHUB)"
            self.action_btn.setText(install_label)
            self.action_btn.setEnabled(True)
            self.action_btn.setStyleSheet("""
                QPushButton {
                    background-color: #191C29;
                    color: #E5E7EB;
                    border: 1px solid rgba(255, 255, 255, 0.08);
                    border-radius: 8px;
                    padding: 6px 14px;
                    font-size: 11px;
                    font-weight: 600;
                }
                QPushButton:hover {
                    background-color: #212536;
                    border-color: #7C3AED;
                    color: #FFFFFF;
                }
            """)
        self.status_badge.style().unpolish(self.status_badge)
        self.status_badge.style().polish(self.status_badge)

    def _open_github(self):
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(self.util.github_url))

    def _on_action_clicked(self):
        if self.mgr.is_installed(self.util):
            self.launch_requested.emit(self.util)
        else:
            self.action_btn.setText("  УСТАНОВКА...")
            self.action_btn.setEnabled(False)
            self.install_requested.emit(self.util)


class UtilitiesView(QWidget):
    back_to_chat_requested = Signal()
    toast_requested = Signal(str, str, str)

    def __init__(self, mgr: UtilitiesManager, parent=None, defer_refresh: bool = False):
        super().__init__(parent)
        self.mgr = mgr
        self.cards: List[UtilityCardWidget] = []
        self.active_category = "Все"
        self._current_workers = []
        self._defer_refresh = defer_refresh
        self._refreshed_once = not defer_refresh
        self._build_ui()
        if defer_refresh:
            QTimer.singleShot(350, self.refresh_all)

    def _build_ui(self):
        self.setObjectName("UtilitiesViewContainer")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 20, 28, 20)
        layout.setSpacing(14)

        top_bar = QHBoxLayout()
        header_text_box = QVBoxLayout()
        header_text_box.setSpacing(4)

        main_title = QLabel("КАТАЛОГ УТИЛИТ")
        main_title.setStyleSheet("color: #ffffff; font-size: 20px; font-weight: 800; letter-spacing: 0.5px;")
        subtitle = QLabel("10 лучших проверенных Open-Source инструментов для настройки, очистки и оптимизации ПК")
        subtitle.setStyleSheet("color: #94a3b8; font-size: 12px;")
        header_text_box.addWidget(main_title)
        header_text_box.addWidget(subtitle)
        top_bar.addLayout(header_text_box)
        top_bar.addStretch()

        back_btn = QPushButton("  ← В ДИАЛОГ")
        back_btn.setObjectName("UtilityGithubBtn")
        back_btn.setCursor(Qt.PointingHandCursor)
        back_btn.clicked.connect(self.back_to_chat_requested.emit)
        top_bar.addWidget(back_btn)
        layout.addLayout(top_bar)

        controls_row = QHBoxLayout()
        controls_row.setSpacing(10)

        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("UtilitySearchEdit")
        self.search_edit.setPlaceholderText("Поиск утилит по названию, категории или описанию...")
        self.search_edit.textChanged.connect(self._filter_cards)
        controls_row.addWidget(self.search_edit, 1)

        self.filter_buttons = []
        categories = ["Все", "Система", "Очистка", "Диски", "Диагностика", "Сеть", "Файлы"]
        for cat in categories:
            btn = QPushButton(cat)
            btn.setProperty("class", "filter-chip")
            btn.setProperty("active", "true" if cat == "Все" else "false")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda ch, c=cat, b=btn: self._on_filter_clicked(c, b))
            controls_row.addWidget(btn)
            self.filter_buttons.append(btn)

        layout.addLayout(controls_row)

        scroll = SmoothScrollArea()
        scroll.setObjectName("UtilitiesScrollArea")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        container = QWidget()
        container.setObjectName("UtilitiesCardsContainer")
        self.grid = QGridLayout(container)
        self.grid.setContentsMargins(0, 6, 0, 14)
        self.grid.setSpacing(12)

        for i, util in enumerate(self.mgr.catalog):
            card = UtilityCardWidget(util, self.mgr, defer_refresh=self._defer_refresh)
            card.launch_requested.connect(self._on_launch_utility)
            card.install_requested.connect(self._on_install_utility)
            self.cards.append(card)
            self.grid.addWidget(card, i // 2, i % 2)

        scroll.setWidget(container)
        layout.addWidget(scroll, 1)

    def refresh_all(self):
        self._refreshed_once = True
        for card in self.cards:
            card.refresh_state()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._refreshed_once:
            self.refresh_all()

    def _on_filter_clicked(self, cat: str, clicked_btn: QPushButton):
        self.active_category = cat
        for btn in self.filter_buttons:
            btn.setProperty("active", "true" if btn == clicked_btn else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._filter_cards()

    def _filter_cards(self):
        query = self.search_edit.text().strip().lower()
        visible_idx = 0
        for card in self.cards:
            matches_cat = self.active_category == "Все" or card.util.category.lower() == self.active_category.lower()
            matches_search = (
                not query
                or query in card.util.name.lower()
                or query in card.util.description.lower()
                or query in card.util.category.lower()
            )
            is_visible = matches_cat and matches_search
            card.setVisible(is_visible)
            if is_visible:
                self.grid.removeWidget(card)
                self.grid.addWidget(card, visible_idx // 2, visible_idx % 2)
                visible_idx += 1

    def _on_launch_utility(self, util: UtilityInfo):
        ok = self.mgr.launch(util)
        if ok:
            self.toast_requested.emit("Утилита запущена", f"«{util.name}» успешно открыта.", SVG_CHECK)
        else:
            self.toast_requested.emit("Ошибка запуска", f"Не удалось запустить «{util.name}». Проверьте путь к файлу.", SVG_INFO)

    def _on_install_utility(self, util: UtilityInfo):
        src_name = "WinGet" if util.winget_id else "GitHub"
        self.toast_requested.emit("Установка началась", f"Фоновая загрузка и установка «{util.name}» ({src_name})...", SVG_INFO)
        worker = InstallWorker(util, self)
        worker.finished_signal.connect(self._on_install_finished)
        self._current_workers.append(worker)
        worker.start()

    def _on_install_finished(self, success: bool, util_id: str, msg: str):
        icon = SVG_CHECK if success else SVG_INFO
        title = "Установка завершена" if success else "Ошибка установки"
        self.toast_requested.emit(title, msg, icon)
        for card in self.cards:
            if card.util.id == util_id:
                card.refresh_state()
