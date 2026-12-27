"""
Assistant/utilities_view.py - Центр утилит NoiraLimai v5.0 (OLED Store Grid + Essential + YouTube).
"""

from __future__ import annotations

from typing import Dict, List

from PySide6 import QtCore, QtGui
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from chat_widgets import AnimatedStackedWidget
from smooth_scroll import SmoothScrollArea
from ui_theme import (
    SVG_ACTIVITY,
    SVG_CHECK,
    SVG_CPU,
    SVG_DISK,
    SVG_DOWNLOAD,
    SVG_EXTERNAL_LINK,
    SVG_FOLDER,
    SVG_GLOBE,
    SVG_INFO,
    SVG_MONITOR,
    SVG_PACKAGE,
    SVG_PLAY,
    SVG_SEARCH,
    SVG_SHIELD,
    SVG_SPARKLES,
    SVG_TOOLS,
    SVG_TRASH,
    SVG_VOLUME,
    create_svg_icon,
)
from sdk_views import CrashDetectiveSubTab, PluginsSdkSubTab, ProBalanceSubTab, StartupManagerSubTab
from utilities_manager import (
    EssentialBatchInstallWorker,
    InstallWorker,
    UtilitiesManager,
    UtilityInfo,
)
from youtube_downloader_view import YouTubeDownloaderWidget


def _category_svg(category: str) -> str:
    low = (category or "").lower()
    if "система" in low:
        return SVG_CPU
    if "очистка" in low:
        return SVG_TRASH
    if "диск" in low:
        return SVG_DISK
    if "диагностик" in low:
        return SVG_ACTIVITY
    if "gpu" in low or "игр" in low:
        return SVG_MONITOR
    if "сет" in low:
        return SVG_GLOBE
    if "файл" in low:
        return SVG_FOLDER
    if "звук" in low or "медиа" in low:
        return SVG_VOLUME
    if "безопас" in low:
        return SVG_SHIELD
    return SVG_TOOLS


class UtilityCardWidget(QFrame):
    launch_requested = Signal(object)
    install_requested = Signal(object)

    def __init__(
        self,
        util: UtilityInfo,
        mgr: UtilitiesManager,
        parent=None,
        defer_refresh: bool = False,
    ):
        super().__init__(parent)
        self.util = util
        self.mgr = mgr
        self._defer_refresh = defer_refresh
        self.setObjectName("UtilityCard")
        self.setProperty("variant", "card")
        self._build_card()

    def _build_card(self):
        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(16, 14, 16, 14)
        vbox.setSpacing(10)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)

        cat_icon = QLabel()
        cat_icon.setFixedSize(18, 18)
        cat_icon.setStyleSheet("background: transparent; border: none;")
        cat_icon.setPixmap(create_svg_icon(_category_svg(self.util.category), "#A1A1AA", "#F4F4F5", 16).pixmap(16, 16))
        top_row.addWidget(cat_icon)

        title = QLabel(self.util.name)
        title.setObjectName("UtilityTitle")
        title.setStyleSheet("background: transparent; border: none;")
        top_row.addWidget(title)

        self.installed_dot = QLabel()
        self.installed_dot.setFixedSize(6, 6)
        self.installed_dot.setStyleSheet(
            "background-color: #10B981; border-radius: 3px; border: none;"
        )
        self.installed_dot.setVisible(False)
        top_row.addWidget(self.installed_dot)

        top_row.addStretch()

        self.cat_badge = QLabel(self.util.category)
        self.cat_badge.setObjectName("UtilityCategoryBadge")
        top_row.addWidget(self.cat_badge)

        # Kept hidden for backward compatibility with any inspector
        self.status_badge = QLabel()
        self.status_badge.setVisible(False)
        top_row.addWidget(self.status_badge)

        vbox.addLayout(top_row)

        desc = QLabel(self.util.description)
        desc.setObjectName("UtilityDescription")
        desc.setStyleSheet("background: transparent; border: none;")
        desc.setWordWrap(True)
        desc.setMinimumHeight(46)
        desc.setMaximumHeight(60)
        vbox.addWidget(desc)

        vbox.addStretch()

        bot_row = QHBoxLayout()
        bot_row.setSpacing(8)

        github_btn = QPushButton()
        github_btn.setProperty("variant", "ghost")
        github_btn.setIcon(create_svg_icon(SVG_EXTERNAL_LINK, "#71717A", "#F4F4F5", 13))
        github_btn.setIconSize(QSize(13, 13))
        github_btn.setFixedSize(28, 28)
        github_btn.setToolTip("Открыть официальный сайт / репозиторий")
        github_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        github_btn.clicked.connect(self._open_github)
        bot_row.addWidget(github_btn)

        bot_row.addStretch()

        self.action_btn = QPushButton()
        self.action_btn.setObjectName("UtilityActionBtn")
        self.action_btn.setFixedHeight(28)
        self.action_btn.setIconSize(QSize(13, 13))
        self.action_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.action_btn.clicked.connect(self._on_action_clicked)
        bot_row.addWidget(self.action_btn)

        vbox.addLayout(bot_row)
        if not self._defer_refresh:
            self.refresh_state()
        else:
            self.action_btn.setProperty("variant", "secondary")
            self.action_btn.setText(" Открыть")
            self.action_btn.setEnabled(True)

    def refresh_state(self):
        is_inst = self.mgr.is_installed(self.util)
        self.installed_dot.setVisible(is_inst)
        if is_inst:
            self.status_badge.setText("Установлена")
            self.action_btn.setProperty("variant", "primary")
            self.action_btn.setText(" Запустить")
            self.action_btn.setIcon(create_svg_icon(SVG_PLAY, "#FFFFFF", "#FFFFFF", 12))
            self.action_btn.setEnabled(True)
        else:
            self.status_badge.setText("Не установлена")
            self.action_btn.setProperty("variant", "secondary")
            self.action_btn.setText(" Установить")
            self.action_btn.setIcon(create_svg_icon(SVG_DOWNLOAD, "#E4E4E7", "#FFFFFF", 12))
            self.action_btn.setEnabled(True)
        self.action_btn.style().unpolish(self.action_btn)
        self.action_btn.style().polish(self.action_btn)

    def _open_github(self):
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(self.util.github_url))

    def _on_action_clicked(self):
        if self.mgr.is_installed(self.util):
            self.launch_requested.emit(self.util)
        else:
            self.action_btn.setText(" Установка...")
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
        self._status_dots: Dict[str, QLabel] = {}
        self._worker: EssentialBatchInstallWorker | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 4, 0, 0)
        root.setSpacing(12)

        banner = QFrame()
        banner.setProperty("variant", "card")
        b_lay = QVBoxLayout(banner)
        b_lay.setContentsMargins(16, 14, 16, 14)
        b_lay.setSpacing(10)

        top_r = QHBoxLayout()
        top_r.setSpacing(10)
        t_box = QVBoxLayout()
        t_box.setSpacing(2)
        t_lbl = QLabel("Пакет программ для чистой Windows")
        t_lbl.setProperty("role", "h2")
        s_lbl = QLabel(
            "Быстрая пакетная установка: Chrome, AyuGram, Steam, Epic Games, Spotify, "
            "Яндекс Музыка, Discord, Happ, G HUB, GlideX, Ubisoft, NVIDIA App, GitHub Desktop"
        )
        s_lbl.setProperty("role", "caption")
        s_lbl.setWordWrap(True)
        t_box.addWidget(t_lbl)
        t_box.addWidget(s_lbl)
        top_r.addLayout(t_box, 1)

        sel_all_btn = QPushButton(" Выбрать все")
        sel_all_btn.setProperty("variant", "secondary")
        sel_all_btn.setFixedHeight(32)
        sel_all_btn.setIcon(create_svg_icon(SVG_CHECK, "#A1A1AA", "#F4F4F5", 13))
        sel_all_btn.setIconSize(QSize(13, 13))
        sel_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sel_all_btn.clicked.connect(lambda: self._select_mode("all"))
        top_r.addWidget(sel_all_btn)

        sel_miss_btn = QPushButton(" Только недостающие")
        sel_miss_btn.setProperty("variant", "secondary")
        sel_miss_btn.setFixedHeight(32)
        sel_miss_btn.setIcon(create_svg_icon(SVG_DOWNLOAD, "#A1A1AA", "#F4F4F5", 13))
        sel_miss_btn.setIconSize(QSize(13, 13))
        sel_miss_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sel_miss_btn.clicked.connect(lambda: self._select_mode("missing"))
        top_r.addWidget(sel_miss_btn)

        self.install_btn = QPushButton(" Установить выбранное")
        self.install_btn.setProperty("variant", "primary")
        self.install_btn.setFixedHeight(32)
        self.install_btn.setIcon(create_svg_icon(SVG_PLAY, "#FFFFFF", "#FFFFFF", 13))
        self.install_btn.setIconSize(QSize(13, 13))
        self.install_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.install_btn.clicked.connect(self._start_batch_install)
        top_r.addWidget(self.install_btn)
        b_lay.addLayout(top_r)

        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(5)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        b_lay.addWidget(self.progress_bar)

        self.status_lbl = QLabel("Выберите программы и нажмите «Установить выбранное».")
        self.status_lbl.setProperty("role", "caption")
        b_lay.addWidget(self.status_lbl)

        root.addWidget(banner)

        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        container = QWidget()
        container.setStyleSheet("background: transparent;")
        grid = QGridLayout(container)
        grid.setContentsMargins(0, 4, 0, 12)
        grid.setSpacing(10)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        for i, app in enumerate(self.mgr.essential_apps):
            card = QFrame()
            card.setProperty("variant", "card")
            c_lay = QHBoxLayout(card)
            c_lay.setContentsMargins(14, 10, 14, 10)
            c_lay.setSpacing(10)

            cb = QCheckBox()
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            self._checkboxes[app.id] = cb
            c_lay.addWidget(cb)

            info_box = QVBoxLayout()
            info_box.setSpacing(2)
            name_lbl = QLabel(f"{app.name} · {app.category}")
            name_lbl.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 600; border: none; background: transparent;")
            desc_lbl = QLabel(app.description)
            desc_lbl.setStyleSheet("color: #71717A; font-size: 11px; border: none; background: transparent;")
            desc_lbl.setWordWrap(True)
            info_box.addWidget(name_lbl)
            info_box.addWidget(desc_lbl)
            c_lay.addLayout(info_box, 1)

            dot = QLabel()
            dot.setFixedSize(6, 6)
            dot.setStyleSheet("background: #52525B; border-radius: 3px; border: none;")
            self._status_dots[app.id] = dot
            c_lay.addWidget(dot)

            st_lbl = QLabel("Проверка...")
            st_lbl.setStyleSheet("color: #71717A; font-size: 11px; font-weight: 500; border: none; background: transparent;")
            self._status_labels[app.id] = st_lbl
            c_lay.addWidget(st_lbl)

            grid.addWidget(card, i // 2, i % 2)

        scroll.setWidget(container)
        root.addWidget(scroll, 1)

    def refresh_states(self) -> None:
        for app in self.mgr.essential_apps:
            is_inst = self.mgr.is_installed(app)
            st_lbl = self._status_labels[app.id]
            dot = self._status_dots[app.id]
            cb = self._checkboxes[app.id]
            if is_inst:
                dot.setStyleSheet("background: #10B981; border-radius: 3px; border: none;")
                st_lbl.setText("Установлена")
                st_lbl.setStyleSheet("color: #10B981; font-size: 11px; font-weight: 600; border: none; background: transparent;")
                cb.setChecked(False)
            else:
                dot.setStyleSheet("background: #52525B; border-radius: 3px; border: none;")
                st_lbl.setText("Не установлена")
                st_lbl.setStyleSheet("color: #71717A; font-size: 11px; font-weight: 500; border: none; background: transparent;")
                cb.setChecked(True)

    def _select_mode(self, mode: str) -> None:
        for app in self.mgr.essential_apps:
            cb = self._checkboxes[app.id]
            cb.setChecked(True if mode == "all" else not self.mgr.is_installed(app))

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
        dot = self._status_dots.get(app_id)
        if dot:
            dot.setStyleSheet(
                f"background: {'#10B981' if ok else '#EF4444'}; border-radius: 3px; border: none;"
            )
        if st_lbl:
            st_lbl.setText("Готово" if ok else "Ошибка")
            st_lbl.setToolTip(msg)
            st_lbl.setStyleSheet(
                f"color: {'#10B981' if ok else '#EF4444'}; font-size: 11px; font-weight: 600; border: none; background: transparent;"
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
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        top_bar = QHBoxLayout()
        header_text_box = QVBoxLayout()
        header_text_box.setSpacing(2)

        main_title = QLabel("Центр утилит")
        main_title.setProperty("role", "h1")
        subtitle = QLabel(
            f"{len(self.mgr.catalog)} инструментов для ПК, пакет чистой Windows и YouTube-загрузчик"
        )
        subtitle.setProperty("role", "subtitle")
        header_text_box.addWidget(main_title)
        header_text_box.addWidget(subtitle)
        top_bar.addLayout(header_text_box)
        top_bar.addStretch()

        # Чистая сегментированная панель вкладок без эмодзи
        seg_bar = QFrame()
        seg_bar.setProperty("variant", "segmented")
        subtabs_row = QHBoxLayout(seg_bar)
        subtabs_row.setContentsMargins(3, 3, 3, 3)
        subtabs_row.setSpacing(3)

        self._subtab_group = QButtonGroup(self)
        self._subtab_group.setExclusive(True)
        self._subtab_btns: List[QPushButton] = []
        subtabs = [
            (f" Каталог ({len(self.mgr.catalog)})", SVG_TOOLS),
            (f" Софт ({len(self.mgr.essential_apps)})", SVG_PACKAGE),
            (" YouTube", SVG_DOWNLOAD),
            (" Автозагрузка", SVG_SHIELD),
            (" Сбои", SVG_ACTIVITY),
            (" Плагины", SVG_SPARKLES),
            (" ProBalance", SVG_CPU),
        ]
        for idx, (text, svg) in enumerate(subtabs):
            b = QPushButton(text)
            b.setProperty("variant", "segment")
            b.setCheckable(True)
            b.setIcon(create_svg_icon(svg, "#A1A1AA", "#FFFFFF", 14))
            b.setIconSize(QSize(14, 14))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedHeight(30)
            b.clicked.connect(lambda _c=False, i=idx: self.switch_subtab(i))
            self._subtab_group.addButton(b, idx)
            subtabs_row.addWidget(b)
            self._subtab_btns.append(b)
        top_bar.addWidget(seg_bar)
        layout.addLayout(top_bar)

        self.subtabs_stack = AnimatedStackedWidget()

        # --- Subtab 0: 3-Column Store Grid ---
        cat_page = QWidget()
        cat_lay = QVBoxLayout(cat_page)
        cat_lay.setContentsMargins(0, 2, 0, 0)
        cat_lay.setSpacing(10)

        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("UtilitySearchEdit")
        self.search_edit.setFixedHeight(36)
        self.search_edit.addAction(
            create_svg_icon(SVG_SEARCH, "#71717A", "#71717A", 14),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.search_edit.setPlaceholderText("Поиск утилит по названию, категории или задаче...")
        self.search_edit.textChanged.connect(self._filter_cards)
        cat_lay.addWidget(self.search_edit)

        cats_row = QHBoxLayout()
        cats_row.setSpacing(6)
        self.filter_buttons = []
        categories = [
            "Все", "Система", "Очистка", "Диски", "Диагностика",
            "Игры/GPU", "Сеть", "Файлы", "Звук/Медиа", "Безопасность",
        ]
        cat_counts: Dict[str, int] = {"Все": len(self.mgr.catalog)}
        for u in self.mgr.catalog:
            cat_counts[u.category] = cat_counts.get(u.category, 0) + 1
        for cat in categories:
            cnt = cat_counts.get(cat, 0)
            btn = QPushButton(f"{cat} ({cnt})")
            btn.setProperty("class", "filter-chip")
            btn.setProperty("active", "true" if cat == "Все" else "false")
            btn.setFixedHeight(26)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda ch, c=cat, b=btn: self._on_filter_clicked(c, b))
            cats_row.addWidget(btn)
            self.filter_buttons.append(btn)
        cats_row.addStretch()
        cat_lay.addLayout(cats_row)

        scroll = SmoothScrollArea()
        scroll.setObjectName("UtilitiesScrollArea")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        container = QWidget()
        container.setObjectName("UtilitiesCardsContainer")
        container.setStyleSheet("background: transparent;")
        self.grid = QGridLayout(container)
        self.grid.setContentsMargins(0, 4, 0, 14)
        self.grid.setSpacing(12)
        for col in range(3):
            self.grid.setColumnStretch(col, 1)

        for i, util in enumerate(self.mgr.catalog):
            card = UtilityCardWidget(util, self.mgr, defer_refresh=self._defer_refresh)
            card.launch_requested.connect(self._on_launch_utility)
            card.install_requested.connect(self._on_install_utility)
            self.cards.append(card)
            self.grid.addWidget(card, i // 3, i % 3)

        scroll.setWidget(container)
        cat_lay.addWidget(scroll, 1)
        self.subtabs_stack.addWidget(cat_page)

        # --- Subtab 1: Clean Windows Essential Bundle ---
        self.essential_widget = EssentialBundleWidget(self.mgr, parent=self)
        self.essential_widget.toast_requested.connect(self.toast_requested.emit)
        self.subtabs_stack.addWidget(self.essential_widget)

        # --- Subtab 2: YouTube Downloader (MP4 / MP3) ---
        self.youtube_widget = YouTubeDownloaderWidget(parent=self)
        self.youtube_widget.toast_requested.connect(self.toast_requested.emit)
        self.youtube_widget.send_to_player_requested.connect(self.send_youtube_mp3_to_player.emit)
        self.subtabs_stack.addWidget(self.youtube_widget)

        # --- Subtab 3: Startup Manager (Автозагрузка) ---
        self.startup_subtab = StartupManagerSubTab(parent=self)
        self.startup_subtab.toast_requested.connect(self.toast_requested.emit)
        self.subtabs_stack.addWidget(self.startup_subtab)

        # --- Subtab 4: Crash Detective & Digital Twin (Сбои) ---
        self.crash_subtab = CrashDetectiveSubTab(parent=self)
        self.crash_subtab.toast_requested.connect(self.toast_requested.emit)
        self.subtabs_stack.addWidget(self.crash_subtab)

        # --- Subtab 5: Plugins SDK & Agent Swarm (Плагины) ---
        self.plugins_subtab = PluginsSdkSubTab(parent=self)
        self.plugins_subtab.toast_requested.connect(self.toast_requested.emit)
        self.subtabs_stack.addWidget(self.plugins_subtab)

        # --- Subtab 6: Noira ProBalance ---
        self.pro_balance_subtab = ProBalanceSubTab(parent=self)
        self.pro_balance_subtab.toast_requested.connect(self.toast_requested.emit)
        self.subtabs_stack.addWidget(self.pro_balance_subtab)

        layout.addWidget(self.subtabs_stack, 1)
        self.switch_subtab(0, animate=False)

    def bind_sdk_services(self, plugin_mgr, event_bus=None, agent_swarm=None) -> None:
        self.startup_subtab.bind_plugin_manager(plugin_mgr)
        self.crash_subtab.bind_plugin_manager(plugin_mgr)
        self.plugins_subtab.bind_services(plugin_mgr, agent_swarm=agent_swarm)
        self.pro_balance_subtab.bind_plugin_manager(plugin_mgr)

    def switch_subtab(self, index: int, animate: bool = True) -> None:
        if animate and self.isVisible() and self.subtabs_stack.isVisible():
            self.subtabs_stack.setCurrentIndexAnimated(index)
        else:
            self.subtabs_stack.setCurrentIndex(index)
        for i, btn in enumerate(self._subtab_btns):
            active = (i == index)
            btn.blockSignals(True)
            btn.setChecked(active)
            btn.setProperty("active", "true" if active else "false")
            btn.blockSignals(False)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if index == 1 and self._refreshed_once:
            self.essential_widget.refresh_states()
        elif index == 3:
            self.startup_subtab.refresh_async()
        elif index == 4:
            self.crash_subtab.refresh_health_summary()
        elif index == 5:
            self.plugins_subtab.refresh()
        elif index == 6:
            self.pro_balance_subtab.refresh()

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
            matches_cat = (
                self.active_category == "Все"
                or card.util.category.lower() == self.active_category.lower()
            )
            matches_search = (
                not query
                or query in card.util.name.lower()
                or query in card.util.description.lower()
                or query in card.util.category.lower()
            )
            is_visible = matches_cat and matches_search
            if hasattr(card, "cat_badge"):
                card.cat_badge.setVisible(self.active_category == "Все")
            card.setVisible(is_visible)
            if is_visible:
                self.grid.removeWidget(card)
                self.grid.addWidget(card, visible_idx // 3, visible_idx % 3)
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
