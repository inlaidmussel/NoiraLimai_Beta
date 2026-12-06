"""
utilities_view.py - Центр утилит NoiraLimai v3.0:
1. Каталог из 37 уникальных инструментов настройки, диагностики, GPU, дисков и сети.
2. Мастер 1-клик установки 13 обязательных программ для чистой Windows.
3. YouTube Загрузчик (MP4 / MP3) в <Корень Ноиры>/downloaded_youtube/.
"""

from __future__ import annotations

from typing import Dict, List

from PySide6 import QtCore, QtGui
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from smooth_scroll import SmoothScrollArea
from ui_theme import SVG_CHECK, SVG_INFO
from utilities_manager import (
    EssentialBatchInstallWorker,
    InstallWorker,
    UtilitiesManager,
    UtilityInfo,
)
from youtube_downloader_view import YouTubeDownloaderWidget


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

        github_btn = QPushButton("Сайт / GitHub ↗")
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
                QPushButton:hover { background-color: #8B5CF6; }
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


class EssentialBundleWidget(QWidget):
    """Утилита установки 13 базовых программ для чистой Windows в один клик."""

    toast_requested = Signal(str, str, str)

    def __init__(self, mgr: UtilitiesManager, parent=None) -> None:
        super().__init__(parent)
        self.mgr = mgr
        self._checkboxes: Dict[str, QCheckBox] = {}
        self._status_labels: Dict[str, QLabel] = {}
        self._worker: EssentialBatchInstallWorker | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 4, 0, 0)
        root.setSpacing(10)

        banner = QFrame()
        banner.setStyleSheet("""
            QFrame {
                background-color: #11131D;
                border: 1px solid #23273B;
                border-radius: 14px;
            }
        """)
        b_lay = QVBoxLayout(banner)
        b_lay.setContentsMargins(16, 14, 16, 14)
        b_lay.setSpacing(8)

        top_r = QHBoxLayout()
        t_box = QVBoxLayout()
        t_box.setSpacing(2)
        t_lbl = QLabel("📦 Пакет программ для чистой Windows (1 клик)")
        t_lbl.setStyleSheet("color: #F8FAFC; font-size: 16px; font-weight: 800; border: none; background: transparent;")
        s_lbl = QLabel("Быстрая установка всех нужных программ: Chrome, AyuGram, Steam, Epic Games, Spotify, Яндекс Музыка, Discord, Happ, G HUB, GlideX, Ubisoft, NVIDIA App, GitHub Desktop")
        s_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; border: none; background: transparent;")
        s_lbl.setWordWrap(True)
        t_box.addWidget(t_lbl)
        t_box.addWidget(s_lbl)
        top_r.addLayout(t_box, 1)

        btn_css = """
            QPushButton {
                background-color: #181B29;
                border: 1px solid #2D324D;
                border-radius: 8px;
                color: #E2E8F0;
                font-size: 11px;
                font-weight: 600;
                padding: 7px 12px;
            }
            QPushButton:hover { border-color: #7C3AED; color: #FFFFFF; }
        """
        sel_all_btn = QPushButton("✓ Выбрать все")
        sel_all_btn.setCursor(Qt.PointingHandCursor)
        sel_all_btn.setStyleSheet(btn_css)
        sel_all_btn.clicked.connect(lambda: self._select_mode("all"))
        top_r.addWidget(sel_all_btn)

        sel_miss_btn = QPushButton("⬇ Только недостающие")
        sel_miss_btn.setCursor(Qt.PointingHandCursor)
        sel_miss_btn.setStyleSheet(btn_css)
        sel_miss_btn.clicked.connect(lambda: self._select_mode("missing"))
        top_r.addWidget(sel_miss_btn)

        self.install_btn = QPushButton("🚀 Установить выбранное")
        self.install_btn.setCursor(Qt.PointingHandCursor)
        self.install_btn.setStyleSheet("""
            QPushButton {
                background-color: #7C3AED;
                border: none;
                border-radius: 8px;
                color: #FFFFFF;
                font-size: 12px;
                font-weight: 700;
                padding: 8px 16px;
            }
            QPushButton:hover { background-color: #8B5CF6; }
            QPushButton:disabled { background-color: #312E59; color: #94A3B8; }
        """)
        self.install_btn.clicked.connect(self._start_batch_install)
        top_r.addWidget(self.install_btn)
        b_lay.addLayout(top_r)

        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(8)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setStyleSheet("""
            QProgressBar { background-color: #090B11; border: 1px solid #23273B; border-radius: 4px; }
            QProgressBar::chunk { background-color: #10B981; border-radius: 3px; }
        """)
        b_lay.addWidget(self.progress_bar)

        self.status_lbl = QLabel("Выберите программы и нажмите «Установить выбранное».")
        self.status_lbl.setStyleSheet("color: #A78BFA; font-size: 11px; font-weight: 600; border: none; background: transparent;")
        b_lay.addWidget(self.status_lbl)

        root.addWidget(banner)

        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        container = QWidget()
        grid = QGridLayout(container)
        grid.setContentsMargins(0, 4, 0, 12)
        grid.setSpacing(10)

        for i, app in enumerate(self.mgr.essential_apps):
            card = QFrame()
            card.setStyleSheet("""
                QFrame {
                    background-color: #11131D;
                    border: 1px solid #202438;
                    border-radius: 12px;
                }
            """)
            c_lay = QHBoxLayout(card)
            c_lay.setContentsMargins(14, 10, 14, 10)
            c_lay.setSpacing(10)

            cb = QCheckBox()
            cb.setCursor(Qt.PointingHandCursor)
            self._checkboxes[app.id] = cb
            c_lay.addWidget(cb)

            info_box = QVBoxLayout()
            info_box.setSpacing(2)
            name_lbl = QLabel(f"{app.name}  ({app.category})")
            name_lbl.setStyleSheet("color: #F8FAFC; font-size: 12px; font-weight: 700; border: none; background: transparent;")
            desc_lbl = QLabel(app.description)
            desc_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; border: none; background: transparent;")
            desc_lbl.setWordWrap(True)
            info_box.addWidget(name_lbl)
            info_box.addWidget(desc_lbl)
            c_lay.addLayout(info_box, 1)

            st_lbl = QLabel("ПРОВЕРКА...")
            st_lbl.setStyleSheet("color: #94A3B8; font-size: 10px; font-weight: 700; border: none; background: transparent;")
            self._status_labels[app.id] = st_lbl
            c_lay.addWidget(st_lbl)

            grid.addWidget(card, i // 2, i % 2)

        scroll.setWidget(container)
        root.addWidget(scroll, 1)

    def refresh_states(self) -> None:
        for app in self.mgr.essential_apps:
            is_inst = self.mgr.is_installed(app)
            st_lbl = self._status_labels[app.id]
            cb = self._checkboxes[app.id]
            if is_inst:
                st_lbl.setText("✓ УСТАНОВЛЕНА")
                st_lbl.setStyleSheet("color: #34D399; font-size: 10px; font-weight: 800; border: none; background: transparent;")
                cb.setChecked(False)
            else:
                st_lbl.setText("НЕ УСТАНОВЛЕНА")
                st_lbl.setStyleSheet("color: #FBBF24; font-size: 10px; font-weight: 800; border: none; background: transparent;")
                cb.setChecked(True)

    def _select_mode(self, mode: str) -> None:
        for app in self.mgr.essential_apps:
            cb = self._checkboxes[app.id]
            if mode == "all":
                cb.setChecked(True)
            else:
                cb.setChecked(not self.mgr.is_installed(app))

    def _start_batch_install(self) -> None:
        selected = [app for app in self.mgr.essential_apps if self._checkboxes[app.id].isChecked()]
        if not selected:
            self.toast_requested.emit("Нечего устанавливать", "Отметьте хотя бы одну программу.", SVG_INFO)
            return
        if self._worker is not None and self._worker.isRunning():
            return
        self.install_btn.setEnabled(False)
        self.progress_bar.setValue(0)
        self._worker = EssentialBatchInstallWorker(selected, parent=self)
        self._worker.progress_signal.connect(self._on_progress)
        self._worker.item_finished_signal.connect(self._on_item_done)
        self._worker.all_finished_signal.connect(self._on_all_done)
        self._worker.start()

    def _on_progress(self, pct: int, msg: str) -> None:
        self.progress_bar.setValue(max(0, min(100, pct)))
        self.status_lbl.setText(msg)

    def _on_item_done(self, app_id: str, ok: bool, msg: str) -> None:
        st_lbl = self._status_labels.get(app_id)
        if st_lbl:
            st_lbl.setText("✓ ГОТОВО" if ok else "✗ ОШИБКА")
            st_lbl.setToolTip(msg)
            st_lbl.setStyleSheet(
                f"color: {'#34D399' if ok else '#F87171'}; font-size: 10px; font-weight: 800; border: none; background: transparent;"
            )

    def _on_all_done(self, ok_cnt: int, fail_cnt: int) -> None:
        self.install_btn.setEnabled(True)
        self.refresh_states()
        self.toast_requested.emit(
            "Установка пакета завершена",
            f"Установлено/готово: {ok_cnt}, ошибок: {fail_cnt}.",
            SVG_CHECK if fail_cnt == 0 else SVG_INFO,
        )


class UtilitiesView(QWidget):
    back_to_chat_requested = Signal()
    toast_requested = Signal(str, str, str)
    send_youtube_mp3_to_player = Signal(list)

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
        layout.setSpacing(12)

        top_bar = QHBoxLayout()
        header_text_box = QVBoxLayout()
        header_text_box.setSpacing(4)

        main_title = QLabel("ЦЕНТР УТИЛИТ NOIRALIMAI v3.0")
        main_title.setStyleSheet("color: #ffffff; font-size: 20px; font-weight: 800; letter-spacing: 0.5px;")
        subtitle = QLabel(f"{len(self.mgr.catalog)} уникальных инструментов для ПК, 1-клик пакет чистой Windows и YouTube-загрузчик")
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

        # Переключатель 3 разделов
        subtabs_row = QHBoxLayout()
        subtabs_row.setSpacing(8)
        self._subtab_btns: List[QPushButton] = []
        subtabs = [
            f"🔧 Каталог утилит ({len(self.mgr.catalog)})",
            f"📦 Софт для чистой Windows ({len(self.mgr.essential_apps)})",
            "📥 YouTube Загрузчик (MP4 / MP3)",
        ]
        for idx, text in enumerate(subtabs):
            b = QPushButton(text)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(34)
            b.clicked.connect(lambda _c=False, i=idx: self.switch_subtab(i))
            subtabs_row.addWidget(b)
            self._subtab_btns.append(b)
        subtabs_row.addStretch()
        layout.addLayout(subtabs_row)

        self.subtabs_stack = QStackedWidget()

        # --- Subtab 0: 37 Unique Utilities Catalog ---
        cat_page = QWidget()
        cat_lay = QVBoxLayout(cat_page)
        cat_lay.setContentsMargins(0, 4, 0, 0)
        cat_lay.setSpacing(10)

        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("UtilitySearchEdit")
        self.search_edit.setPlaceholderText("Поиск утилит по названию, категории или задаче...")
        self.search_edit.textChanged.connect(self._filter_cards)
        cat_lay.addWidget(self.search_edit)

        cats_row = QHBoxLayout()
        cats_row.setSpacing(6)
        self.filter_buttons = []
        categories = ["Все", "Система", "Очистка", "Диски", "Диагностика", "Игры/GPU", "Сеть", "Файлы", "Звук/Медиа", "Безопасность"]
        for cat in categories:
            btn = QPushButton(cat)
            btn.setProperty("class", "filter-chip")
            btn.setProperty("active", "true" if cat == "Все" else "false")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda ch, c=cat, b=btn: self._on_filter_clicked(c, b))
            cats_row.addWidget(btn)
            self.filter_buttons.append(btn)
        cats_row.addStretch()
        cat_lay.addLayout(cats_row)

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
        cat_lay.addWidget(scroll, 1)
        self.subtabs_stack.addWidget(cat_page)

        # --- Subtab 1: 13 Clean Windows Essential Bundle ---
        self.essential_widget = EssentialBundleWidget(self.mgr, parent=self)
        self.essential_widget.toast_requested.connect(self.toast_requested.emit)
        self.subtabs_stack.addWidget(self.essential_widget)

        # --- Subtab 2: YouTube Downloader (MP4 / MP3) ---
        self.youtube_widget = YouTubeDownloaderWidget(parent=self)
        self.youtube_widget.toast_requested.connect(self.toast_requested.emit)
        self.youtube_widget.send_to_player_requested.connect(self.send_youtube_mp3_to_player.emit)
        self.subtabs_stack.addWidget(self.youtube_widget)

        layout.addWidget(self.subtabs_stack, 1)
        self.switch_subtab(0)

    def switch_subtab(self, index: int) -> None:
        self.subtabs_stack.setCurrentIndex(index)
        for i, btn in enumerate(self._subtab_btns):
            active = (i == index)
            btn.setStyleSheet(
                """
                QPushButton {
                    background-color: #7C3AED;
                    border: 1px solid #A78BFA;
                    border-radius: 9px;
                    color: #FFFFFF;
                    font-size: 12px;
                    font-weight: 700;
                    padding: 0 14px;
                }
                """
                if active
                else """
                QPushButton {
                    background-color: #161826;
                    border: 1px solid #262A42;
                    border-radius: 9px;
                    color: #94A3B8;
                    font-size: 12px;
                    font-weight: 600;
                    padding: 0 14px;
                }
                QPushButton:hover { border-color: #7C3AED; color: #FFFFFF; }
                """
            )
        if index == 1 and self._refreshed_once:
            self.essential_widget.refresh_states()

    def refresh_all(self):
        self._refreshed_once = True
        for card in self.cards:
            card.refresh_state()
        self.essential_widget.refresh_states()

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
