"""
Assistant/music_player_view.py — Главное представление NoiraMusic:
боковая навигация («Моя волна», «Коллекция», «Локальные файлы», «Настройки»),
стеки страниц, выдвижная панель очереди/текста и нижняя панель плеера.

Сохраняет полную обратную совместимость с legacy API (`MusicPlayerView`,
`YandexMusicImportDialog`, `YandexLoginWorker`, `YandexPlaylistFetchWorker`,
`PlaylistOfflineDownloadWorker`, `ym_import_btn`, `dl_offline_btn`,
`tracks_list`, `playlists_list`, `add_external_files`, `refresh_playlists`,
`refresh_tracks`).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, List, Optional

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from chat_widgets import AnimatedStackedWidget
from smooth_scroll import SmoothScrollArea

from local_music_player import LocalMusicPlayerController, get_global_local_player
from lyrics_engine import LyricsEngine
from artist_avatar_loader import ArtistAvatarLoader
from music_taste_engine import get_global_taste_engine
from music_search_service import ArtistCatalogService, MultiSourceMusicSearch
from trends_tab_widget import TrendsTabWidget
from music_yandex_shell import (
    BRAND_YELLOW,
    NOIRA_MUSIC_BRAND_NAME,
    SVG_NOIRA_PLANET,
    BrandBurstWidget,
    PlusBadgeWidget,
    SidebarAvatarWidget,
    SidebarBottomFade,
    WaveArcItem,
    WaveArcWheel,
    make_circular_avatar_pixmap,
)
from noira_music_widgets import (
    NOIRA_MUSIC_QSS,
    ArtistProfileView,
    BottomPlayerBar,
    CollectionTabWidget,
    ImmersiveLyricsOverlay,
    LocalFilesTabWidget,
    MusicSettingsTabWidget,
    PlaylistOfflineDownloadWorker,
    QueueLyricsDrawer,
    SearchTabWidget,
    WaveHeroWidget,
    WrappedTabWidget,
    YandexLoginWorker,
    YandexMusicImportDialog,
    YandexPlaylistFetchWorker,
    _CollectionCoverCache,
)
from ui_theme import (
    SVG_ACTIVITY,
    SVG_CALENDAR,
    SVG_COMPASS,
    SVG_HEART,
    SVG_INFO,
    SVG_MIC,
    SVG_MUSIC,
    SVG_SEARCH,
    SVG_SETTINGS,
    SVG_SPARKLES,
    SVG_SUN,
    create_svg_icon,
)
from yandex_music_service import TrackMeta

__all__ = [
    "NoiraMusicView",
    "MusicPlayerView",
    "YandexMusicImportDialog",
    "YandexLoginWorker",
    "YandexPlaylistFetchWorker",
    "PlaylistOfflineDownloadWorker",
]


class NoiraMusicView(QWidget):
    """Современный интерфейс NoiraMusic в тёмной палитре Яндекс.Музыки."""

    back_to_chat_requested = Signal()
    toast_requested = Signal(str, str, str)

    TAB_SEARCH = 0
    TAB_WAVE = 1
    TAB_COLLECTION = 2
    TAB_LOCAL = 3
    TAB_WRAPPED = 4
    TAB_SETTINGS = 5
    TAB_ARTIST = 6
    TAB_TRENDS = 7

    def __init__(
        self,
        controller: Optional[LocalMusicPlayerController] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("NoiraMusicView")
        self.ctrl = controller or get_global_local_player()
        self._bound_ym: Any = None
        self._signals_bound = False
        self._shut_down = False
        self._last_wave_track_id = ""
        self._active_lyrics_track_key = ""
        self._track_generation = 0
        self._pending_lyrics_payload: Optional[tuple] = None
        self._artist_photo_urls: dict[str, str] = {}
        self._artist_photo_inflight: set[str] = set()
        self._sidebar_artist_thumbs: dict[str, list[QLabel]] = {}
        self._session_featured_artists: List[str] = []
        self.taste_engine = getattr(self.ctrl, "taste_engine", None) or get_global_taste_engine()
        self._sidebar_cover_cache = _CollectionCoverCache(self)
        self._sidebar_cover_cache.cover_loaded.connect(self._on_sidebar_cover_loaded)
        self.avatar_loader = ArtistAvatarLoader(
            ym_service=getattr(self.ctrl, "ym_service", None),
            parent=self,
        )
        self.avatar_loader.avatar_loaded.connect(self._on_artist_avatar_loaded)

        self._nav_buttons: List[QPushButton] = []
        self._nav_anim: Optional[QPropertyAnimation] = None
        self._bar_anim: Optional[QPropertyAnimation] = None
        self._selected_wave_spec: tuple[str, str, str, str] = ("wave", "main", "Моя волна", BRAND_YELLOW)
        self._started_wave_spec: Optional[tuple[str, str, str, str]] = None
        self._pending_wave_selection: bool = True

        self.lyrics_engine = LyricsEngine(
            ym_service=getattr(self.ctrl, "ym_service", None),
            enable_whisper=True,
            whisper_model_size="base",
            parent=self,
        )
        self.lyrics_engine.lyrics_ready.connect(self._on_engine_lyrics_ready)
        self.lyrics_engine.lyrics_static_ready.connect(self._on_engine_lyrics_static)
        self.lyrics_engine.lyrics_status.connect(self._on_engine_lyrics_status)
        self.lyrics_engine.lyrics_failed.connect(self._on_engine_lyrics_failed)

        self.search_service = MultiSourceMusicSearch(
            ym_service=getattr(self.ctrl, "ym_service", None),
            store=getattr(self.ctrl, "store", None),
            parent=self,
        )
        self.search_service.cover_loaded.connect(self._on_search_cover_ready)

        self.artist_service = ArtistCatalogService(
            ym_service=getattr(self.ctrl, "ym_service", None),
            parent=self,
        )
        self._prev_tab_before_artist: int = self.TAB_WAVE

        self._karaoke_timer = QTimer(self)
        self._karaoke_timer.setInterval(50)
        self._karaoke_timer.timeout.connect(self._on_karaoke_tick)

        self._lyrics_debounce_timer = QTimer(self)
        self._lyrics_debounce_timer.setSingleShot(True)
        self._lyrics_debounce_timer.setInterval(300)
        self._lyrics_debounce_timer.timeout.connect(self._dispatch_debounced_lyrics)

        self._lyrics_resync_timer = QTimer(self)
        self._lyrics_resync_timer.setSingleShot(True)
        self._lyrics_resync_timer.setInterval(4000)
        self._lyrics_resync_timer.timeout.connect(self._try_resync_from_cached_audio)
        self._lyrics_resync_attempts: int = 0
        self._lyrics_resync_track_key: str = ""
        self._lyrics_resync_done_keys: set[str] = set()

        self.setStyleSheet(NOIRA_MUSIC_QSS)
        self._build_ui()
        self._bind_controller_signals()
        if hasattr(self.ctrl, "ducking"):
            self.ctrl.ducking.start_monitoring()
        self.set_yandex_service(getattr(self.ctrl, "ym_service", None))

        # Инициализационное обновление локальных плейлистов и треков (инвариант dl_offline_btn)
        self.refresh_playlists()
        self.refresh_tracks()
        self._sync_controls()

    # ------------------------------------------------------------------
    # Обратная совместимость атрибутов
    # ------------------------------------------------------------------

    @property
    def playlists_list(self):
        return self.local_tab.playlists_list

    @property
    def tracks_list(self):
        return self.local_tab.tracks_list

    @property
    def ym_import_btn(self):
        return self.local_tab.ym_import_btn

    @property
    def dl_offline_btn(self):
        return self.local_tab.dl_offline_btn

    # ------------------------------------------------------------------
    # Построение UI
    # ------------------------------------------------------------------

    def _publish_bus(self, event_name: str, payload: dict) -> None:
        try:
            from core.event_bus import get_event_bus
            get_event_bus().publish(event_name, payload)
        except Exception:
            pass

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        # ------------------------------------------------------------------
        # Колонка 1: Левая навигация, плейлисты/артисты и профиль (235px, #000000)
        # ------------------------------------------------------------------
        self.sidebar = QFrame()
        self.sidebar.setObjectName("NoiraMusicSidebar")
        self.sidebar.setFixedWidth(235)
        sb_lay = QVBoxLayout(self.sidebar)
        sb_lay.setContentsMargins(0, 0, 0, 0)
        sb_lay.setSpacing(0)

        # Верхний двухстрочный логотип Noira Music (30x30px вспышка + Noira / Music #FFE600)
        brand_wrap = QWidget()
        brand_wrap.setStyleSheet("background: transparent;")
        brand_row = QHBoxLayout(brand_wrap)
        brand_row.setContentsMargins(18, 16, 12, 16)
        brand_row.setSpacing(10)
        brand_icon = BrandBurstWidget(size=30, color_hex=BRAND_YELLOW, parent=brand_wrap)
        brand_row.addWidget(brand_icon, 0, Qt.AlignmentFlag.AlignVCenter)

        brand_txt_col = QVBoxLayout()
        brand_txt_col.setContentsMargins(0, 0, 0, 0)
        brand_txt_col.setSpacing(0)
        self._brand_line1_lbl = QLabel("Noira")
        self._brand_line1_lbl.setObjectName("NoiraMusicBrandTop")
        self._brand_line1_lbl.setStyleSheet(
            f"color: {BRAND_YELLOW}; font-family: 'Segoe UI', 'Inter', sans-serif; "
            "font-size: 13px; font-weight: 700; line-height: 13px; "
            "margin-bottom: -1px; background: transparent; border: none;"
        )
        self._brand_line2_lbl = QLabel("Music")
        self._brand_line2_lbl.setObjectName("NoiraMusicBrand")
        self._brand_line2_lbl.setStyleSheet(
            f"color: {BRAND_YELLOW}; font-family: 'Segoe UI', 'Inter', sans-serif; "
            "font-size: 20px; font-weight: 900; letter-spacing: -0.5px; "
            "background: transparent; border: none;"
        )
        brand_txt_col.addWidget(self._brand_line1_lbl)
        brand_txt_col.addWidget(self._brand_line2_lbl)
        brand_row.addLayout(brand_txt_col, 1)
        sb_lay.addWidget(brand_wrap)

        # Главное меню (7 пунктов в стиле Яндекс Музыки, высота 36px, иконка 18px, текст 14px)
        self._nav_container = QWidget()
        self._nav_container.setStyleSheet("background: transparent;")
        nav_lay = QVBoxLayout(self._nav_container)
        nav_lay.setContentsMargins(12, 0, 12, 0)
        nav_lay.setSpacing(2)

        self._nav_indicator = QFrame(self._nav_container)
        self._nav_indicator.setObjectName("NoiraNavIndicator")
        self._nav_indicator.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._nav_indicator.hide()

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_meta: List[tuple] = []

        # Главное меню (строго 4 чистых пункта: Поиск, Моя волна, Для вас и Тренды, Коллекция)
        nav_items = [
            ("NavTabSearch", "Поиск", SVG_SEARCH, self.TAB_SEARCH, None),
            ("NavTabWave", "Моя волна", SVG_NOIRA_PLANET, self.TAB_WAVE, ("wave", "main", "Моя волна", BRAND_YELLOW)),
            ("NavTabTrends", "Для вас и Тренды", SVG_COMPASS, self.TAB_TRENDS, None),
            ("NavTabCollection", "Коллекция", SVG_HEART, self.TAB_COLLECTION, None),
        ]
        for idx_i, (obj_name, label, icon_svg, target_tab, preset_info) in enumerate(nav_items):
            btn = QPushButton(f"  {label}")
            btn.setObjectName(obj_name)
            btn.setProperty("class", "noira-nav-btn")
            btn.setIcon(create_svg_icon(icon_svg, "#8A8A93", "#FFFFFF", 18))
            btn.setIconSize(QSize(18, 18))
            btn.setFixedHeight(36)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._nav_group.addButton(btn, idx_i)
            self._nav_buttons.append(btn)
            self._nav_meta.append((btn, icon_svg, target_tab, preset_info))
            btn.clicked.connect(
                lambda _c=False, t=target_tab, p=preset_info, bi=idx_i: self._on_primary_nav_clicked(t, p, bi)
            )
            nav_lay.addWidget(btn)

        sb_lay.addWidget(self._nav_container)
        # Чистый отступ 18px между «Коллекция» и списком плейлистов (без заголовка «Медиатека +»)
        sb_lay.addSpacing(18)

        # Скрытая кнопка создания плейлиста для обратной совместимости
        self.sidebar_create_pl_btn = QPushButton("+")
        self.sidebar_create_pl_btn.setObjectName("SidebarCreatePlaylistBtn")
        self.sidebar_create_pl_btn.setVisible(False)
        self.sidebar_create_pl_btn.clicked.connect(lambda: self.collection_tab.open_create_playlist_dialog())

        # Список плейлистов и артистов без видимого скроллбара + мягкий градиент снизу в #000000
        self._quick_list_wrap = QWidget()
        self._quick_list_wrap.setStyleSheet("background: transparent;")
        qlw_lay = QVBoxLayout(self._quick_list_wrap)
        qlw_lay.setContentsMargins(0, 0, 0, 0)
        qlw_lay.setSpacing(0)

        self._quick_playlists_scroll = QScrollArea(self._quick_list_wrap)
        self._quick_playlists_scroll.setWidgetResizable(True)
        self._quick_playlists_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._quick_playlists_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._quick_playlists_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self._quick_playlists_host = QWidget()
        self._quick_playlists_host.setStyleSheet("background: transparent;")
        self._quick_playlists_lay = QVBoxLayout(self._quick_playlists_host)
        self._quick_playlists_lay.setContentsMargins(12, 0, 12, 28)
        self._quick_playlists_lay.setSpacing(2)
        self._quick_playlists_lay.addStretch()
        self._quick_playlists_scroll.setWidget(self._quick_playlists_host)
        qlw_lay.addWidget(self._quick_playlists_scroll)

        self._sidebar_bottom_fade = SidebarBottomFade(self._quick_list_wrap)
        self._sidebar_bottom_fade.raise_()
        sb_lay.addWidget(self._quick_list_wrap, 1)

        # Нижний блок профиля (закреплён внизу сайдбара): аватарка 36x36 + имя + градиент «+ Плюс» + тихие иконки
        profile_wrap = QWidget()
        profile_wrap.setObjectName("SidebarProfileWrap")
        profile_wrap.setStyleSheet("QWidget#SidebarProfileWrap { background: #000000; }")
        prof_lay = QHBoxLayout(profile_wrap)
        prof_lay.setContentsMargins(16, 10, 12, 14)
        prof_lay.setSpacing(10)

        self._profile_avatar = SidebarAvatarWidget("N", size=36, parent=profile_wrap)
        prof_lay.addWidget(self._profile_avatar)

        prof_txt = QVBoxLayout()
        prof_txt.setContentsMargins(0, 0, 0, 0)
        prof_txt.setSpacing(3)
        self._profile_name_lbl = QLabel("Пользователь")
        self._profile_name_lbl.setStyleSheet("color: #FFFFFF; font-size: 13px; font-weight: 700; background: transparent;")
        self._plus_badge = PlusBadgeWidget("✦ Noira Pro", parent=profile_wrap)
        prof_txt.addWidget(self._profile_name_lbl)
        prof_txt.addWidget(self._plus_badge)
        prof_lay.addLayout(prof_txt, 1)

        # Кнопка настроек NoiraMusic и логов (минималистичная шестерёнка справа от профиля)
        settings_gear = QPushButton(profile_wrap)
        settings_gear.setObjectName("NavTabSettings")
        settings_gear.setFixedSize(28, 28)
        settings_gear.setCursor(Qt.CursorShape.PointingHandCursor)
        settings_gear.setToolTip("Настройки NoiraMusic и логи")
        settings_gear.setIcon(create_svg_icon(SVG_SETTINGS, "#71717A", "#FFFFFF", 16))
        settings_gear.setIconSize(QSize(16, 16))
        settings_gear.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 14px; }"
            "QPushButton:hover { background: rgba(255, 255, 255, 0.08); }"
        )
        settings_gear.clicked.connect(lambda: self.switch_tab(self.TAB_SETTINGS))
        prof_lay.addWidget(settings_gear, 0, Qt.AlignmentFlag.AlignVCenter)

        # Скрытые кнопки для программной совместимости
        for obj_name, target_tab in (
            ("NavTabLocal", self.TAB_LOCAL),
            ("NavTabWrapped", self.TAB_WRAPPED),
        ):
            ub = QPushButton(profile_wrap)
            ub.setObjectName(obj_name)
            ub.setVisible(False)
            ub.clicked.connect(lambda _c=False, t=target_tab: self.switch_tab(t))

        sb_lay.addWidget(profile_wrap)
        body.addWidget(self.sidebar)

        # ------------------------------------------------------------------
        # Колонка 2: Дуговая карусель волн и артистов (340px, 60 FPS, #000000)
        # ------------------------------------------------------------------
        self.wave_arc_wheel = WaveArcWheel(self)
        self.wave_arc_wheel.item_activated_ex.connect(self._on_wave_arc_activated_ex)
        self.wave_arc_wheel.item_focused.connect(self._on_wave_arc_focused)
        body.addWidget(self.wave_arc_wheel)

        # ------------------------------------------------------------------
        # Колонка 3: Главная сцена «Моя волна» + остальные вкладки (stretch 1, #000000)
        # ------------------------------------------------------------------
        self.stack = AnimatedStackedWidget()
        self.stack.setObjectName("NoiraMusicStack")
        self.stack.setStyleSheet("QStackedWidget#NoiraMusicStack { background: #000000; }")

        self.search_tab = SearchTabWidget(self.ctrl, self.search_service, self)
        self.search_tab.artist_clicked.connect(self.open_artist_profile)
        self.stack.addWidget(self.search_tab)

        self.wave_hero = WaveHeroWidget(self.ctrl, self)
        self.wave_hero._play_handler = self._on_hero_play_clicked
        self.wave_hero.settings_requested.connect(lambda: self.switch_tab(self.TAB_SETTINGS))
        self.wave_hero.drawer_toggle_requested.connect(self._toggle_drawer_from_hero)
        self.wave_hero.artist_clicked.connect(self.open_artist_profile)
        self.stack.addWidget(self.wave_hero)

        self.collection_tab = CollectionTabWidget(self.ctrl, self)
        self.collection_tab.playlists_changed.connect(self._refresh_quick_playlists)
        self.collection_tab.settings_requested.connect(lambda: self.switch_tab(self.TAB_SETTINGS))
        self.collection_tab.artist_clicked.connect(self.open_artist_profile)
        self.stack.addWidget(self.collection_tab)

        self.local_tab = LocalFilesTabWidget(self.ctrl, self)
        self.local_tab.toast_requested.connect(self.toast_requested.emit)
        self.stack.addWidget(self.local_tab)

        self.wrapped_tab = WrappedTabWidget(self.ctrl, self)
        self.wrapped_tab.toast_requested.connect(self.toast_requested.emit)
        self.stack.addWidget(self.wrapped_tab)

        self.settings_tab = MusicSettingsTabWidget(self.ctrl, self)
        self.settings_tab.toast_requested.connect(self.toast_requested.emit)
        self.settings_tab._lyrics_engine = self.lyrics_engine
        if hasattr(self.settings_tab, "whisper_auto_cb"):
            self.settings_tab.whisper_auto_cb.blockSignals(True)
            self.settings_tab.whisper_auto_cb.setChecked(bool(self.lyrics_engine.enable_whisper))
            self.settings_tab.whisper_auto_cb.blockSignals(False)
            self.settings_tab.whisper_auto_cb.toggled.connect(self.lyrics_engine.set_whisper_enabled)
        self.stack.addWidget(self.settings_tab)

        self.artist_tab = ArtistProfileView(self.ctrl, self.artist_service, self)
        self.artist_tab.back_requested.connect(self._on_artist_back)
        self.artist_tab.toast_requested.connect(self.toast_requested.emit)
        self.stack.addWidget(self.artist_tab)

        self.trends_tab = TrendsTabWidget(self.ctrl, taste_engine=self.taste_engine, parent=self)
        self.trends_tab.artist_clicked.connect(self.open_artist_profile)
        self.stack.addWidget(self.trends_tab)

        body.addWidget(self.stack, 1)
        root.addLayout(body, 1)

        # Нижняя панель плеера (показывается вне экрана Моей волны или при открытом тексте)
        self.bottom_bar = BottomPlayerBar(self.ctrl, self)
        self.bottom_bar.drawer_toggled.connect(self._on_drawer_toggled)
        self.bottom_bar.artist_clicked.connect(self.open_artist_profile)
        root.addWidget(self.bottom_bar)

        # Полноэкранный иммерсивный оверлей текста песни
        self.drawer = ImmersiveLyricsOverlay(self.ctrl, self)
        self.drawer.set_lyrics_engine(self.lyrics_engine)
        self.drawer.artist_clicked.connect(self.open_artist_profile)
        self.immersive_lyrics = self.drawer
        self.drawer.setVisible(False)
        self.drawer.whisper_requested.connect(lambda: self._request_current_lyrics(force_whisper=True))
        self.drawer.line_seek_requested.connect(self.ctrl.seek_ms)
        self.drawer.close_requested.connect(self._close_immersive_lyrics)

        self.switch_tab(self.TAB_WAVE, animate=False)
        self._sync_bottom_bar_visibility(animate=False)
        self._sync_profile_card()
        QTimer.singleShot(0, self._position_sidebar_fade)

    def _position_sidebar_fade(self) -> None:
        if hasattr(self, "_sidebar_bottom_fade") and hasattr(self, "_quick_list_wrap"):
            w = self._quick_list_wrap.width()
            h = self._quick_list_wrap.height()
            fade_h = min(64, max(32, int(h * 0.20)))
            self._sidebar_bottom_fade.setGeometry(0, max(0, h - fade_h), w, fade_h)
            self._sidebar_bottom_fade.raise_()

    def _sync_profile_card(self) -> None:
        name = "Пользователь"
        ym = getattr(self.ctrl, "ym_service", None)
        if ym is not None and hasattr(ym, "get_account_info"):
            try:
                info = ym.get_account_info() or {}
                cand = str(info.get("display_name") or info.get("full_name") or info.get("login") or "").strip()
                if cand:
                    name = cand
            except Exception:
                pass
        if hasattr(self, "_profile_name_lbl"):
            self._profile_name_lbl.setText(name)
        if hasattr(self, "_profile_avatar"):
            self._profile_avatar.set_user(name)

    def _on_primary_nav_clicked(self, target_tab: int, preset_info: Any, btn_idx: int) -> None:
        self._highlight_nav_button(btn_idx)
        self.switch_tab(target_tab)
        if preset_info is not None and target_tab == self.TAB_WAVE:
            gk, val, title, col_hex = preset_info
            self.wave_arc_wheel.set_active_by_group_value(gk, val)
            self._select_wave_category(gk, val, title, col_hex)

    def _highlight_nav_button(self, active_btn_idx: int) -> None:
        for i, (btn, icon_svg, _tt, _pi) in enumerate(getattr(self, "_nav_meta", [])):
            is_act = (i == active_btn_idx)
            btn.blockSignals(True)
            btn.setChecked(is_act)
            btn.blockSignals(False)
            btn.setIcon(create_svg_icon(icon_svg, "#FFFFFF" if is_act else "#8A8A93", "#FFFFFF", 18))

    def _on_wave_arc_focused(self, item: WaveArcItem) -> None:
        if hasattr(self, "wave_hero"):
            self.wave_hero.set_wave_mode_title(item.title, item.color_hex)

    def _on_wave_arc_activated(self, item: WaveArcItem) -> None:
        self._on_wave_arc_activated_ex(item, False)

    def _on_wave_arc_activated_ex(self, item: WaveArcItem, was_already_active: bool = False) -> None:
        # Выбор категории на карусели НЕ включает музыку автоматически — запуск только по кнопке Play.
        self._select_wave_category(item.group_key, item.value, item.title, item.color_hex)
        self._publish_bus(
            "music.wave_selected",
            {"id": item.id, "title": item.title, "kind": item.kind, "group": item.group_key, "value": item.value},
        )

    def _select_wave_category(self, group_key: str, value: str, title: str, color_hex: str) -> None:
        spec = (str(group_key or "wave"), str(value or "main"), str(title or "Моя волна"), str(color_hex or BRAND_YELLOW))
        self._selected_wave_spec = spec
        is_same_started = (self._started_wave_spec == spec)
        self._pending_wave_selection = not is_same_started

        if hasattr(self.ctrl, "set_wave_preset"):
            try:
                if spec[1] == "english_iconic_80s_plus":
                    self.ctrl.set_wave_preset("english_iconic_80s_plus", group_key="preset")
                elif spec[0] == "artist":
                    self.ctrl.set_wave_preset(spec[2], group_key="artist")
                else:
                    self.ctrl.set_wave_preset(spec[2] or spec[1], group_key=spec[0])
            except Exception:
                pass

        if hasattr(self, "wave_hero"):
            is_playing_now = bool(getattr(self.ctrl, "_is_playing", False))
            has_active_track = bool(getattr(self.ctrl, "current_track_meta", lambda: None)() is not None)
            should_update_pill = (not is_playing_now) and (not has_active_track or self._pending_wave_selection)
            self.wave_hero.set_station_ready(spec[2], spec[3], update_pill=should_update_pill)

    def _on_hero_play_clicked(self) -> None:
        is_playing_now = bool(getattr(self.ctrl, "_is_playing", False))
        pb_status = str(getattr(self.ctrl, "playback_status", "idle") or "idle")
        if self._pending_wave_selection:
            self._pending_wave_selection = False
            self._started_wave_spec = self._selected_wave_spec
            self._apply_wave_selection(*self._selected_wave_spec)
            return
        if is_playing_now:
            self.ctrl.pause()
            return
        if pb_status == "paused" and (
            getattr(self.ctrl, "queue_tracks", None)
            or (hasattr(self.ctrl, "current_track_path") and self.ctrl.current_track_path())
        ):
            self.ctrl.resume()
            return
        self._started_wave_spec = self._selected_wave_spec
        self._apply_wave_selection(*self._selected_wave_spec)

    def _apply_wave_selection(self, group_key: str, value: str, title: str, color_hex: str) -> None:
        # Мгновенный визуальный отклик: заголовок, 'Подбираем трек...', мягкая пульсация кнопки Play
        if hasattr(self, "wave_hero"):
            self.wave_hero.set_station_loading(title, color_hex)

        if value == "english_iconic_80s_plus":
            if hasattr(self.ctrl, "set_wave_preset"):
                try:
                    self.ctrl.set_wave_preset("english_iconic_80s_plus", group_key="preset")
                except Exception:
                    pass
            if hasattr(self.ctrl, "start_english_hits_wave"):
                try:
                    self.ctrl.start_english_hits_wave()
                    return
                except Exception:
                    pass
            return

        if group_key == "artist" and value:
            if hasattr(self.ctrl, "set_wave_preset"):
                try:
                    self.ctrl.set_wave_preset(title, group_key="artist")
                except Exception:
                    pass
            if hasattr(self.ctrl, "start_artist_mix"):
                try:
                    self.ctrl.start_artist_mix(value)
                    return
                except Exception:
                    pass
            self.open_artist_profile(value)
            return

        # Применяем веса 4-ступенчатого пресета волны
        if hasattr(self.ctrl, "set_wave_preset"):
            try:
                self.ctrl.set_wave_preset(title or value, group_key=group_key)
            except Exception:
                pass

        # Корректный объект WaveSettings для мгновенного сброса очереди и автостарта (autoplay=True)
        from yandex_music_service import WaveSettings
        if group_key == "mood_energy":
            ws = WaveSettings(mood_energy=str(value or "all")).normalized()
        elif group_key == "diversity":
            ws = WaveSettings(diversity=str(value or "default")).normalized()
        else:
            ws = WaveSettings().normalized()

        if hasattr(self.ctrl, "start_wave"):
            try:
                ok, _msg = self.ctrl.start_wave(ws)
                if not ok and hasattr(self.ctrl, "start_artist_mix"):
                    # Если нет Yandex-токена — оставляем понятный статус, не падая
                    pass
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Сигналы и переключение вкладок
    # ------------------------------------------------------------------

    def _sync_nav_indicator(self, animate: bool = True) -> None:
        # В чистом OLED-дизайне Яндекс Музыки нет прямоугольной рамки вокруг активного пункта
        if hasattr(self, "_nav_indicator"):
            self._nav_indicator.hide()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_profile_card()
        QTimer.singleShot(0, self._position_sidebar_fade)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._position_sidebar_fade()
        if hasattr(self, "drawer") and not self.drawer.isHidden():
            self.drawer.setGeometry(0, 0, self.width(), self.height())

    def switch_tab(self, index: int, *, animate: bool = True) -> None:
        safe_idx = max(0, min(int(index), self.stack.count() - 1))
        # Подсвечиваем подходящий пункт 7-элементного меню
        matched_btn_idx = -1
        for i, (_btn, _svg, target_tab, preset_info) in enumerate(getattr(self, "_nav_meta", [])):
            if target_tab == safe_idx and (preset_info is None or preset_info[1] == "main"):
                matched_btn_idx = i
                break
        if matched_btn_idx >= 0:
            self._highlight_nav_button(matched_btn_idx)

        # Показываем центральную дуговую карусель только на экране «Моя волна»
        if hasattr(self, "wave_arc_wheel"):
            self.wave_arc_wheel.setVisible(safe_idx == self.TAB_WAVE)

        if animate and self.isVisible() and self.stack.isVisible():
            self.stack.setCurrentIndexAnimated(safe_idx)
        else:
            self.stack.setCurrentIndex(safe_idx)

        self._sync_nav_indicator(animate=animate)
        self._sync_bottom_bar_visibility(animate=animate)
        self._publish_bus("music.tab_changed", {"tab_index": safe_idx})

        if safe_idx == self.TAB_SEARCH:
            self.search_tab.focus_search()
        elif safe_idx == self.TAB_COLLECTION:
            self.collection_tab._update_auth_banner()
        elif safe_idx == self.TAB_TRENDS:
            self.trends_tab.ensure_loaded()
        elif safe_idx == self.TAB_WRAPPED:
            self.wrapped_tab.refresh_stats()
        elif safe_idx == self.TAB_SETTINGS:
            self.settings_tab.sync_from_store()

    def _sync_bottom_bar_visibility(self, *, animate: bool = True) -> None:
        if not hasattr(self, "bottom_bar") or not hasattr(self, "stack"):
            return
        should_show = (self.stack.currentIndex() != self.TAB_WAVE) or (not self.drawer.isHidden())
        if self._bar_anim is not None:
            try:
                self._bar_anim.stop()
            except Exception:
                pass
            self._bar_anim = None

        target_h = 72 if should_show else 0
        if not animate or not self.isVisible():
            self.bottom_bar.setMaximumHeight(target_h if should_show else 0)
            self.bottom_bar.setVisible(should_show)
            return

        if should_show:
            self.bottom_bar.setVisible(True)
        anim = QPropertyAnimation(self.bottom_bar, b"maximumHeight", self)
        anim.setDuration(220)
        anim.setStartValue(self.bottom_bar.height() if self.bottom_bar.isVisible() else 0)
        anim.setEndValue(target_h)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        if not should_show:
            anim.finished.connect(lambda: self.bottom_bar.setVisible(False))
        self._bar_anim = anim
        anim.start()

    def set_yandex_service(self, ym_service: Any) -> None:
        if self._bound_ym is ym_service:
            return
        self._unbind_ym_signals()
        self._bound_ym = ym_service
        if hasattr(self, "lyrics_engine"):
            self.lyrics_engine.set_yandex_service(ym_service)
        if hasattr(self, "search_service"):
            self.search_service.set_services(ym_service=ym_service)
        if hasattr(self, "artist_service"):
            self.artist_service.set_ym_service(ym_service)
        if hasattr(self, "avatar_loader"):
            self.avatar_loader.set_ym_service(ym_service)
        if hasattr(self, "trends_tab"):
            self.trends_tab.set_yandex_service(ym_service)
        if ym_service is not None:
            for sig_name, slot in (
                ("cover_ready", self._on_cover_ready),
                ("lyrics_loaded", self._on_lyrics_loaded),
                ("auth_validated", self._on_auth_validated),
                ("service_error", self._on_service_error),
            ):
                sig = getattr(ym_service, sig_name, None)
                if sig is not None:
                    sig.connect(slot)

        self.collection_tab.bind_ym_service(ym_service)
        self.settings_tab.bind_ym_service(ym_service)
        self.wave_hero.sync_from_store()
        if ym_service is not None and getattr(ym_service, "has_token", lambda: False)():
            self._schedule_wave_prewarm()

    def _unbind_ym_signals(self) -> None:
        if self._bound_ym is None:
            return
        for sig_name, slot in (
            ("cover_ready", self._on_cover_ready),
            ("lyrics_loaded", self._on_lyrics_loaded),
            ("auth_validated", self._on_auth_validated),
            ("service_error", self._on_service_error),
        ):
            sig = getattr(self._bound_ym, sig_name, None)
            if sig is not None:
                try:
                    sig.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        self._bound_ym = None

    def _bind_controller_signals(self) -> None:
        if self._signals_bound:
            return
        self._signals_bound = True
        self.ctrl.state_changed.connect(self._sync_controls)
        self.ctrl.track_changed.connect(self._on_track_changed)
        self.ctrl.position_changed.connect(self._on_pos_changed)
        self.ctrl.stream_resolving.connect(self._on_stream_resolving)
        self.ctrl.stream_error.connect(self._on_stream_error)
        self.ctrl.playback_status_changed.connect(self._on_playback_status_changed)
        self.ctrl.current_track_meta_changed.connect(self._on_current_track_meta_changed)
        self.ctrl.queue_updated.connect(self._on_queue_updated)
        self.ctrl.volume_mute_changed.connect(self._on_volume_mute_changed)
        self.ctrl.wave_state_changed.connect(self._on_wave_state_changed)
        self.ctrl.auth_required_for_wave.connect(self._on_auth_required_for_wave)
        dm = getattr(self.ctrl, "download_manager", None)
        if dm is not None:
            for sig_name in ("download_started", "download_finished", "download_failed"):
                sig = getattr(dm, sig_name, None)
                if sig is not None:
                    try:
                        sig.connect(self._on_download_state_changed)
                    except Exception:
                        pass
            if hasattr(dm, "library_changed"):
                try:
                    dm.library_changed.connect(lambda: self._on_download_state_changed(""))
                except Exception:
                    pass

    def _on_download_state_changed(self, _track_id: str = "", _extra: str = "") -> None:
        if hasattr(self, "wave_hero") and hasattr(self.wave_hero, "hero_download_btn"):
            self.wave_hero.hero_download_btn.sync_state()
        if hasattr(self, "bottom_bar") and hasattr(self.bottom_bar, "download_btn"):
            self.bottom_bar.download_btn.sync_state()

    def _unbind_controller_signals(self) -> None:
        if not self._signals_bound:
            return
        self._signals_bound = False
        pairs = (
            ("state_changed", self._sync_controls),
            ("track_changed", self._on_track_changed),
            ("position_changed", self._on_pos_changed),
            ("stream_resolving", self._on_stream_resolving),
            ("stream_error", self._on_stream_error),
            ("playback_status_changed", self._on_playback_status_changed),
            ("current_track_meta_changed", self._on_current_track_meta_changed),
            ("queue_updated", self._on_queue_updated),
            ("volume_mute_changed", self._on_volume_mute_changed),
            ("wave_state_changed", self._on_wave_state_changed),
            ("auth_required_for_wave", self._on_auth_required_for_wave),
        )
        for sig_name, slot in pairs:
            sig = getattr(self.ctrl, sig_name, None)
            if sig is not None:
                try:
                    sig.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass

    # ------------------------------------------------------------------
    # Публичные методы совместимости
    # ------------------------------------------------------------------

    def refresh_playlists(self) -> None:
        self.local_tab.refresh_playlists()
        self._refresh_quick_playlists()

    def _refresh_quick_playlists(self) -> None:
        if not hasattr(self, "_quick_playlists_lay"):
            return
        while self._quick_playlists_lay.count() > 1:
            item = self._quick_playlists_lay.takeAt(0)
            w = item.widget() if item else None
            if w is not None:
                w.deleteLater()

        from playlists_store import UserPlaylistsStore
        user_pls = UserPlaylistsStore().list_playlists()
        for upl in user_pls:
            uid = str(upl.get("id") or "")
            uname = str(upl.get("name") or "Плейлист")
            ucnt = len(upl.get("tracks") or [])
            ucol = str(upl.get("cover_color") or "#8B5CF6")

            row_btn = QPushButton()
            row_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            row_btn.setFixedHeight(44)
            row_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            row_btn.setStyleSheet(
                "QPushButton { background: transparent; border: none; border-radius: 8px; text-align: left; padding: 4px 6px; }"
                "QPushButton:hover { background: #121217; }"
            )
            rlay = QHBoxLayout(row_btn)
            rlay.setContentsMargins(4, 3, 4, 3)
            rlay.setSpacing(8)
            thumb = QLabel()
            thumb.setFixedSize(32, 32)
            thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            thumb.setStyleSheet(f"background: {ucol}; border-radius: 6px;")
            thumb.setPixmap(create_svg_icon(SVG_MUSIC, "#FFFFFF", "#FFFFFF", 14).pixmap(14, 14))
            rlay.addWidget(thumb)

            txt_col = QVBoxLayout()
            txt_col.setContentsMargins(0, 0, 0, 0)
            txt_col.setSpacing(1)
            t_lbl = QLabel(uname)
            t_lbl.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 600; background: transparent;")
            t_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            s_lbl = QLabel(f"Плейлист · {ucnt} треков")
            s_lbl.setStyleSheet("color: #71717A; font-size: 10px; background: transparent;")
            s_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            txt_col.addWidget(t_lbl)
            txt_col.addWidget(s_lbl)
            rlay.addLayout(txt_col, 1)

            row_btn.clicked.connect(lambda _c=False, target_id=uid: self._open_user_playlist(target_id))
            row_btn.customContextMenuRequested.connect(
                lambda pos, b=row_btn, target_id=uid, target_name=uname: self._on_sidebar_user_playlist_context(b, pos, target_id, target_name)
            )
            self._quick_playlists_lay.insertWidget(max(0, self._quick_playlists_lay.count() - 1), row_btn)

        store = getattr(self.ctrl, "store", None)
        playlists = getattr(store, "playlists", {}) if store else {}
        for pl_name, tracks in list(playlists.items())[:12]:
            row_btn = QPushButton()
            row_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            row_btn.setFixedHeight(44)
            row_btn.setStyleSheet(
                "QPushButton { background: transparent; border: none; border-radius: 8px; text-align: left; padding: 4px 6px; }"
                "QPushButton:hover { background: #121217; }"
            )
            rlay = QHBoxLayout(row_btn)
            rlay.setContentsMargins(4, 3, 4, 3)
            rlay.setSpacing(8)

            thumb = QLabel()
            thumb.setFixedSize(32, 32)
            thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            thumb.setStyleSheet(
                "background: #121217; border: 1px solid #1E1E24; border-radius: 6px;"
            )
            thumb.setPixmap(create_svg_icon(SVG_MUSIC, "#8B5CF6", "#A78BFA", 15).pixmap(15, 15))
            rlay.addWidget(thumb)

            txt_col = QVBoxLayout()
            txt_col.setContentsMargins(0, 0, 0, 0)
            txt_col.setSpacing(1)
            t_lbl = QLabel(str(pl_name))
            t_lbl.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 600; background: transparent;")
            t_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            cnt = len(tracks) if isinstance(tracks, (list, tuple)) else 0
            s_lbl = QLabel(f"Плейлист · {cnt} треков")
            s_lbl.setStyleSheet("color: #71717A; font-size: 10px; background: transparent;")
            s_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            txt_col.addWidget(t_lbl)
            txt_col.addWidget(s_lbl)
            rlay.addLayout(txt_col, 1)

            row_btn.clicked.connect(
                lambda _c=False, name=str(pl_name): self._open_quick_playlist(name)
            )
            self._quick_playlists_lay.insertWidget(
                max(0, self._quick_playlists_lay.count() - 1),
                row_btn,
            )

        # Два фиксированных пункта внизу сайдбара: «Мне нравится» и «Плейлист дня» (сегодняшние треки)
        self._sidebar_artist_thumbs.clear()
        self._sidebar_cover_cache.clear_targets()

        likes_cnt = len(getattr(self.collection_tab, "_liked_tracks", None) or []) if hasattr(self, "collection_tab") else 0
        likes_sub = f"Плейлист · {likes_cnt} треков" if likes_cnt else "Плейлист"
        likes_btn = self._make_sidebar_media_row(
            "Мне нравится",
            likes_sub,
            is_artist=False,
            color_hex="#EC4899",
            icon_svg=SVG_HEART,
        )
        likes_btn.setObjectName("SidebarLikesBtn")
        likes_btn.clicked.connect(self._open_likes_playlist)
        self._quick_playlists_lay.insertWidget(0, likes_btn)

        daily_cnt = self.taste_engine.get_daily_count() if hasattr(self.taste_engine, "get_daily_count") else 0
        daily_sub = f"Сегодня · {daily_cnt} треков" if daily_cnt else "Слушали сегодня"
        daily_btn = self._make_sidebar_media_row(
            "Плейлист дня",
            daily_sub,
            is_artist=False,
            color_hex="#8B5CF6",
            icon_svg=SVG_MUSIC,
        )
        daily_btn.setObjectName("SidebarDailyBtn")
        daily_btn.clicked.connect(self._open_daily_playlist)
        self._quick_playlists_lay.insertWidget(1, daily_btn)

        # Собираем кандидатов артистов ТОЛЬКО из реальных лайков и очереди пользователя (никаких зашитых артистов!)
        seen_artists: List[str] = []
        artist_cover_map: dict[str, str] = {}
        queue = list(
            getattr(self.ctrl, "queue_tracks", None)
            or getattr(self.ctrl, "queue", None)
            or getattr(getattr(self.ctrl, "store", None), "queue", [])
            or []
        )
        liked = list(getattr(self.collection_tab, "_liked_tracks", None) or []) if hasattr(self, "collection_tab") else []
        for tr in liked + queue:
            t_cover = str(getattr(tr, "cover_url", "") or "").strip()
            arts = getattr(tr, "artists", None) or []
            if not arts:
                raw_a = str(getattr(tr, "artist", "") or "").strip()
                arts = [x.strip() for x in raw_a.split(",") if x.strip()] if raw_a else []
            for a in arts:
                ca = str(a or "").strip()
                if not ca:
                    continue
                low = ca.lower()
                if t_cover and low not in artist_cover_map:
                    artist_cover_map[low] = t_cover
                if low not in {x.lower() for x in seen_artists} and len(seen_artists) < 20:
                    seen_artists.append(ca)

        if not self._session_featured_artists or (len(self._session_featured_artists) < 3 and seen_artists):
            self._session_featured_artists = self.taste_engine.pick_featured_artists(
                fallback_artists=seen_artists,
                count=3,
            )
        artist_items_for_wheel: List[tuple] = []
        for aname in self._session_featured_artists[:3]:
            low = aname.lower()
            c_url = self._artist_photo_urls.get(low) or artist_cover_map.get(low, "")
            artist_items_for_wheel.append((aname, None, c_url))
            if not c_url:
                self._schedule_artist_photo_lookup(aname)

        if hasattr(self, "wave_arc_wheel") and artist_items_for_wheel:
            self.wave_arc_wheel.merge_artist_items(artist_items_for_wheel)

        # Загружаем реальные круглые аватарки для WaveArcWheel
        all_wheel_artists = set(self._session_featured_artists[:3])
        if hasattr(self, "wave_arc_wheel"):
            for it in self.wave_arc_wheel.items():
                if it.kind == "artist":
                    all_wheel_artists.add(it.title)
        for aname in all_wheel_artists:
            low = aname.lower()
            hint = self._artist_photo_urls.get(low) or artist_cover_map.get(low, "")
            pm_now = self.avatar_loader.request(aname, hint_url=hint)
            if pm_now is not None and not pm_now.isNull():
                self._on_artist_avatar_loaded(aname, pm_now)

        self._sync_profile_card()
        QTimer.singleShot(0, self._position_sidebar_fade)

    def _open_likes_playlist(self) -> None:
        self.switch_tab(self.TAB_COLLECTION)
        if hasattr(self, "collection_tab") and hasattr(self.collection_tab, "open_playlist_key"):
            self.collection_tab.open_playlist_key("__likes__")

    def _open_daily_playlist(self) -> None:
        self.switch_tab(self.TAB_COLLECTION)
        if hasattr(self, "collection_tab") and hasattr(self.collection_tab, "open_playlist_key"):
            self.collection_tab.open_playlist_key("__daily__")

    def _on_artist_avatar_loaded(self, artist_name: str, pixmap) -> None:
        if pixmap is None or pixmap.isNull():
            return
        if hasattr(self, "wave_arc_wheel"):
            self.wave_arc_wheel.update_artist_pixmap(artist_name, pixmap)
        low = (artist_name or "").strip().lower()
        lbls = self._sidebar_artist_thumbs.get(low) or []
        if lbls:
            circ = make_circular_avatar_pixmap(pixmap, 36, border_alpha=76)
            for lbl in lbls:
                try:
                    lbl.setStyleSheet("background: transparent; border: none;")
                    lbl.setPixmap(circ)
                except RuntimeError:
                    pass

    def _on_sidebar_cover_loaded(self, url: str, data: bytes) -> None:
        self._sidebar_cover_cache._on_cover_ready(url, data)
        if not url or not data:
            return
        from PySide6.QtGui import QPixmap
        pm = QPixmap()
        if not pm.loadFromData(data) or pm.isNull():
            return
        if hasattr(self, "wave_arc_wheel"):
            for it in self.wave_arc_wheel.items():
                if it.kind == "artist" and (
                    it.cover_url == url
                    or self._artist_photo_urls.get(it.title.lower(), "") == url
                ):
                    self.wave_arc_wheel.update_artist_pixmap(it.title, pm)
        # Обновляем круглые миниатюры в сайдбаре
        for aname, lbls in list(self._sidebar_artist_thumbs.items()):
            if self._artist_photo_urls.get(aname.lower(), "") == url:
                for lbl in lbls:
                    try:
                        self._sidebar_cover_cache.bind_label(url, lbl, 36, 18)
                    except RuntimeError:
                        pass

    def _schedule_artist_photo_lookup(self, artist_name: str) -> None:
        clean = (artist_name or "").strip()
        if not clean:
            return
        low = clean.lower()
        if low in self._artist_photo_urls or low in self._artist_photo_inflight:
            return
        ym = getattr(self.ctrl, "ym_service", None)
        if ym is None or not getattr(ym, "is_connected", False):
            return
        self._artist_photo_inflight.add(low)
        import threading

        def _worker() -> None:
            found_url = ""
            try:
                client = getattr(ym, "_client", None)
                lock = getattr(ym, "_api_lock", None)
                if client is not None:
                    res = None
                    if lock is not None:
                        with lock:
                            res = client.search(clean, type_="artist", nocorrect=True)
                    else:
                        res = client.search(clean, type_="artist", nocorrect=True)
                    artists_res = getattr(res, "artists", None)
                    results = getattr(artists_res, "results", None) or []
                    if results:
                        first = results[0]
                        cover = getattr(first, "cover", None)
                        uri = getattr(cover, "uri", None) if cover else None
                        if uri:
                            found_url = f"https://{str(uri).replace('%%', '200x200')}"
            except Exception:
                found_url = ""

            def _apply() -> None:
                self._artist_photo_inflight.discard(low)
                if found_url:
                    self._artist_photo_urls[low] = found_url
                    if hasattr(self, "wave_arc_wheel"):
                        for it in self.wave_arc_wheel.items():
                            if it.kind == "artist" and it.title.lower() == low:
                                it.cover_url = found_url
                    self._sidebar_cover_cache.request(found_url)

            QTimer.singleShot(0, self, _apply)

        threading.Thread(target=_worker, daemon=True, name=f"noira-artist-pic-{low[:12]}").start()

    def _make_sidebar_media_row(
        self,
        title: str,
        subtitle: str,
        *,
        is_artist: bool = False,
        color_hex: str = "#8B5CF6",
        cover_url: str = "",
        icon_svg: str = "",
    ) -> QPushButton:
        row_btn = QPushButton()
        row_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        row_btn.setFixedHeight(46)
        row_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 8px; text-align: left; padding: 3px 4px; }"
            "QPushButton:hover { background: #121216; }"
        )
        rlay = QHBoxLayout(row_btn)
        rlay.setContentsMargins(4, 3, 4, 3)
        rlay.setSpacing(10)

        thumb = QLabel()
        thumb.setFixedSize(36, 36)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        radius = 18 if is_artist else 6
        thumb.setStyleSheet(
            f"background: {color_hex}; border-radius: {radius}px; color: #FFFFFF; font-size: 13px; font-weight: 700;"
        )
        thumb.setPixmap(create_svg_icon(icon_svg or SVG_MUSIC, "#FFFFFF", "#FFFFFF", 16).pixmap(16, 16))
        if is_artist:
            self._sidebar_artist_thumbs.setdefault(title.lower(), []).append(thumb)
        if cover_url:
            if is_artist:
                self._artist_photo_urls[title.lower()] = cover_url
            self._sidebar_cover_cache.bind_label(cover_url, thumb, 36, radius)
        rlay.addWidget(thumb)

        txt_col = QVBoxLayout()
        txt_col.setContentsMargins(0, 0, 0, 0)
        txt_col.setSpacing(1)
        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("color: #FFFFFF; font-size: 13px; font-weight: 600; background: transparent;")
        t_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        s_lbl = QLabel(subtitle)
        s_lbl.setStyleSheet("color: #787882; font-size: 11px; background: transparent;")
        s_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        txt_col.addWidget(t_lbl)
        txt_col.addWidget(s_lbl)
        rlay.addLayout(txt_col, 1)
        return row_btn

    def open_artist_profile(self, artist_name: str) -> None:
        clean = str(artist_name or "").strip()
        if not clean:
            return
        self._publish_bus("music.artist_opened", {"artist": clean})
        if not self.drawer.isHidden():
            btn = getattr(self.bottom_bar, "drawer_toggle_btn", None)
            if btn is not None and btn.isChecked():
                btn.setChecked(False)
            else:
                self._on_drawer_toggled(False)
        cur = self.stack.currentIndex()
        if cur != self.TAB_ARTIST:
            self._prev_tab_before_artist = cur
        self.artist_tab.load_artist(clean)
        self.switch_tab(self.TAB_ARTIST)

    def _on_artist_back(self) -> None:
        target = getattr(self, "_prev_tab_before_artist", self.TAB_WAVE)
        if target == self.TAB_ARTIST:
            target = self.TAB_WAVE
        self.switch_tab(target)

    def _open_user_playlist(self, uid: str) -> None:
        self._publish_bus("music.playlist_opened", {"id": uid, "kind": "user"})
        self.switch_tab(self.TAB_COLLECTION)
        try:
            self.collection_tab._rebuild_cards_grid()
            self.collection_tab._select_playlist_key(f"userpl:{uid}")
        except Exception:
            pass

    def _on_sidebar_user_playlist_context(self, btn: QPushButton, pos: Any, uid: str, name: str) -> None:
        from PySide6.QtWidgets import QMenu
        from noira_music_widgets import confirm_delete_playlist_dialog
        from playlists_store import UserPlaylistsStore

        menu = QMenu(btn)
        menu.setStyleSheet(
            "QMenu { background: #0B0B0E; color: #F4F4F5; border: 1px solid #22222A; border-radius: 8px; padding: 4px; }"
            "QMenu::item { padding: 6px 14px; border-radius: 5px; font-size: 12px; }"
            "QMenu::item:selected { background: #18181E; }"
        )
        open_act = menu.addAction("Открыть")
        del_act = menu.addAction("Удалить плейлист")
        chosen = menu.exec(btn.mapToGlobal(pos))
        if chosen == open_act:
            self._open_user_playlist(uid)
        elif chosen == del_act and confirm_delete_playlist_dialog(self, name):
            UserPlaylistsStore().delete_playlist(uid)
            self.collection_tab._rebuild_cards_grid()
            self.collection_tab._select_playlist_key("__likes__")
            self._refresh_quick_playlists()

    def _open_quick_playlist(self, name: str) -> None:
        self.switch_tab(self.TAB_LOCAL)
        try:
            self.local_tab.select_playlist(name)
        except Exception:
            pass

    def _toggle_drawer_from_hero(self) -> None:
        btn = getattr(self.bottom_bar, "drawer_toggle_btn", None)
        if btn is not None:
            btn.setChecked(not btn.isChecked())
        else:
            self._on_drawer_toggled(self.drawer.isHidden())

    def refresh_tracks(self) -> None:
        self.local_tab.refresh_tracks()

    def add_external_files(self, paths: List[str]) -> None:
        self.local_tab.add_external_files(paths)

    # ------------------------------------------------------------------
    # Слоты контроллера и сервиса
    # ------------------------------------------------------------------

    def _sync_controls(self) -> None:
        self.bottom_bar.sync_controls()

    def _on_volume_mute_changed(self, _vol: int, _muted: bool) -> None:
        self.bottom_bar.sync_controls()
        self.wave_hero.sync_volume_state()

    def _on_pos_changed(self, pos_ms: int, dur_ms: int) -> None:
        self.bottom_bar.set_position(pos_ms, dur_ms)
        self.wave_hero.set_position(pos_ms, dur_ms)
        if not self.drawer.isHidden():
            self.drawer.set_position_ms(pos_ms, dur_ms)

    def _on_karaoke_tick(self) -> None:
        if self.drawer.isHidden() or getattr(self.ctrl, "playback_status", "idle") != "playing":
            self._karaoke_timer.stop()
            return
        player = getattr(self.ctrl, "_player", None)
        if player is None or not hasattr(player, "position"):
            return
        try:
            pb_state = player.playbackState() if hasattr(player, "playbackState") else None
            if pb_state is not None and getattr(pb_state, "name", "") not in ("", "PlayingState"):
                return
            pos = int(player.position())
            if pos <= 0:
                return
            dur = int(player.duration()) if hasattr(player, "duration") else 0
            self.drawer.set_position_ms(pos, dur)
            if dur > 0:
                self.wave_hero.set_position(pos, dur)
        except Exception:
            pass

    def _on_stream_resolving(self, title: str) -> None:
        self.bottom_bar.set_resolving(title)

    def _on_stream_error(self, err_msg: str) -> None:
        self.bottom_bar.set_error(err_msg)
        self.toast_requested.emit("Ошибка потока", err_msg, SVG_INFO)

    def _on_playback_status_changed(self, status: str) -> None:
        self.wave_hero.set_playback_state(status)
        self.bottom_bar.sync_controls()
        if status == "playing" and not self.drawer.isHidden():
            if not self._karaoke_timer.isActive():
                self._karaoke_timer.start()
        elif status != "playing":
            self._karaoke_timer.stop()

    def _on_wave_state_changed(self, _is_active: bool) -> None:
        self.wave_hero.set_playback_state(getattr(self.ctrl, "playback_status", "idle"))
        self.wave_hero.update_current_track(self.ctrl.current_track_meta())

    def _on_auth_required_for_wave(self, message: str) -> None:
        self.wave_hero.show_auth_cta(message)
        self.toast_requested.emit("Яндекс.Музыка", message, SVG_INFO)

    def _on_track_changed(self, _title: str, _idx: int, _total: int) -> None:
        if getattr(self.ctrl, "queue_mode", "local") == "local":
            self.local_tab.refresh_tracks()
        self.bottom_bar.sync_controls()

    def _on_current_track_meta_changed(self, meta: Optional[TrackMeta]) -> None:
        self._track_generation += 1
        self._lyrics_debounce_timer.stop()
        self.bottom_bar.set_track_meta(meta)
        self.wave_hero.update_current_track(meta)
        self.drawer.set_track_meta(meta)

        if meta is not None and getattr(self.ctrl, "queue_mode", "local") == "wave":
            if meta.id != self._last_wave_track_id:
                self._last_wave_track_id = meta.id
                self.wave_hero.trigger_track_change_pulse()
        elif meta is None:
            self._last_wave_track_id = ""

        local_cov_applied = False
        if meta is not None:
            dm = getattr(self.ctrl, "download_manager", None)
            if dm is not None:
                try:
                    local_cp = dm.get_local_cover_path(meta.id)
                    if local_cp is not None and local_cp.is_file():
                        raw_cov = local_cp.read_bytes()
                        if raw_cov:
                            self._apply_cover_bytes_everywhere(raw_cov)
                            local_cov_applied = True
                except Exception:
                    local_cov_applied = False
            if not local_cov_applied and meta.cover_url and not meta.cover_url.startswith(("http://", "https://")):
                cp = Path(meta.cover_url)
                if cp.is_file():
                    try:
                        raw_cov = cp.read_bytes()
                        if raw_cov:
                            self._apply_cover_bytes_everywhere(raw_cov)
                            local_cov_applied = True
                    except Exception:
                        local_cov_applied = False

        if not local_cov_applied and meta is not None and meta.cover_url:
            if meta.source_type in ("soundcloud", "youtube", "web"):
                cached = self.search_service.get_cached_cover(meta.cover_url)
                if cached:
                    self._apply_cover_bytes_everywhere(cached)
                else:
                    self.search_service.request_cover(meta.cover_url)
            elif self._bound_ym is not None:
                req_fn = getattr(self._bound_ym, "request_cover_async", None)
                if callable(req_fn):
                    req_fn(meta.cover_url)

        if not self.drawer.isHidden():
            self._request_current_lyrics(force_whisper=False)

    def _on_queue_updated(self, tracks: List[TrackMeta], current_index: int) -> None:
        self.drawer.set_queue(tracks, current_index)
        if tracks and len(self._session_featured_artists) < 3:
            self._refresh_quick_playlists()

    def _close_immersive_lyrics(self) -> None:
        btn = getattr(self.bottom_bar, "drawer_toggle_btn", None)
        if btn is not None and btn.isChecked():
            btn.setChecked(False)
        else:
            self._on_drawer_toggled(False)

    def _on_drawer_toggled(self, visible: bool) -> None:
        if visible:
            cur_meta = self.ctrl.current_track_meta()
            self.drawer.set_track_meta(cur_meta)
            cov_bytes = None
            if cur_meta is not None:
                dm = getattr(self.ctrl, "download_manager", None)
                if dm is not None:
                    try:
                        local_cp = dm.get_local_cover_path(cur_meta.id)
                        if local_cp is not None and local_cp.is_file():
                            cov_bytes = local_cp.read_bytes()
                    except Exception:
                        cov_bytes = None
                if not cov_bytes and cur_meta.cover_url:
                    if not cur_meta.cover_url.startswith(("http://", "https://")) and Path(cur_meta.cover_url).is_file():
                        try:
                            cov_bytes = Path(cur_meta.cover_url).read_bytes()
                        except Exception:
                            cov_bytes = None
                    elif cur_meta.source_type in ("soundcloud", "youtube", "web"):
                        cov_bytes = self.search_service.get_cached_cover(cur_meta.cover_url)
                    elif self._bound_ym is not None:
                        get_cached = getattr(self._bound_ym, "get_cached_cover_bytes", None)
                        if callable(get_cached):
                            cov_bytes = get_cached(cur_meta.cover_url)
            if not cov_bytes:
                cov_bytes = getattr(self.wave_hero, "_last_cover_bytes", None)
            self.drawer.set_cover_bytes(cov_bytes)
            self.drawer.open_animated(animate=self.isVisible())
            self._sync_bottom_bar_visibility(animate=True)
            self._request_current_lyrics(force_whisper=False)
            if getattr(self.ctrl, "playback_status", "idle") == "playing" and not self._karaoke_timer.isActive():
                self._karaoke_timer.start()
        else:
            self.drawer.close_animated(animate=self.isVisible())
            self._sync_bottom_bar_visibility(animate=True)
            self._karaoke_timer.stop()

    def _track_key_for_meta(self, meta: Optional[TrackMeta]) -> str:
        if meta is None:
            return ""
        return str(meta.id or f"{meta.artist_str}|{meta.title}")

    def _request_current_lyrics(self, *, force_whisper: bool = False) -> None:
        self._lyrics_debounce_timer.stop()
        self._track_generation += 1
        cur_gen = self._track_generation
        meta = self.ctrl.current_track_meta()
        if meta is None:
            self._active_lyrics_track_key = ""
            self._pending_lyrics_payload = None
            self.drawer.set_lyrics("", ok=False, error_msg="Включите трек для отображения текста")
            return

        tkey = self._track_key_for_meta(meta)
        self._active_lyrics_track_key = tkey

        # Для mock-сервисов в тестах без fetch_raw_lyrics сохраняем синхронный вызов ctrl.request_current_lyrics()
        if (
            not force_whisper
            and meta.source_type == "yandex"
            and self._bound_ym is not None
            and not hasattr(self._bound_ym, "fetch_raw_lyrics")
        ):
            self.drawer.set_loading_status("Загрузка текста...")
            self.ctrl.request_current_lyrics()
            return

        artist = meta.artist_str or ", ".join(meta.artists)
        # Приоритет локальному файлу из Rolling Cache для мгновенного Silero VAD + Forced-Sync!
        audio_src = ""
        if hasattr(self.ctrl, "audio_cache") and self.ctrl.audio_cache is not None:
            try:
                cached_p = self.ctrl.audio_cache.get_cached_path(meta.id)
                if cached_p and Path(cached_p).is_file():
                    audio_src = str(cached_p)
            except Exception:
                audio_src = ""
        if not audio_src:
            audio_src = self.ctrl.current_audio_source() if hasattr(self.ctrl, "current_audio_source") else ""

        # Реальная длительность загруженного аудиопотока имеет приоритет над метаданными
        real_dur_ms = 0
        player = getattr(self.ctrl, "_player", None)
        if player is not None and hasattr(player, "duration"):
            try:
                pd = int(player.duration() or 0)
                if pd > 5000:
                    real_dur_ms = pd
            except Exception:
                pass
        eff_dur_ms = real_dur_ms or int(meta.duration_ms or 0)

        self.drawer.set_loading_status("Поиск синхронизированного текста...")
        payload = (
            cur_gen,
            tkey,
            meta.id,
            artist,
            meta.title,
            eff_dur_ms,
            meta.source_type,
            audio_src,
            force_whisper,
        )
        if force_whisper:
            self._pending_lyrics_payload = payload
            self._dispatch_debounced_lyrics()
        else:
            self._pending_lyrics_payload = payload
            self._lyrics_debounce_timer.start()

    def _dispatch_debounced_lyrics(self) -> None:
        payload = self._pending_lyrics_payload
        self._pending_lyrics_payload = None
        if not payload:
            return
        cur_gen, tkey, tid, artist, title, dur_ms, src_type, audio_src, force_whisper = payload
        if cur_gen != self._track_generation:
            return
        self.lyrics_engine.request_lyrics(
            track_key=tkey,
            track_id=tid,
            artist=artist,
            title=title,
            duration_ms=dur_ms,
            source_type=src_type,
            audio_source=audio_src,
            force_whisper=force_whisper,
        )

    def _on_engine_lyrics_static(self, track_key: str, lines: list, status_label: str) -> None:
        if self._active_lyrics_track_key and track_key != self._active_lyrics_track_key:
            return
        if hasattr(self.drawer, "set_static_lyrics"):
            self.drawer.set_static_lyrics(lines, status_label=status_label)

    def _on_engine_lyrics_ready(self, track_key: str, lines: list, source_label: str, _raw_lrc: str) -> None:
        if self._active_lyrics_track_key and track_key != self._active_lyrics_track_key:
            return
        self.drawer.set_synced_lyrics(lines, source_label=source_label)
        player = getattr(self.ctrl, "_player", None)
        if player is not None and hasattr(player, "position"):
            try:
                self.drawer.set_position_ms(int(player.position()))
            except Exception:
                pass
        # Если получили невыровненный внешний LRC (pending) — ОДИН раз до-выровняем,
        # когда аудио появится в Rolling Cache и никакой воркер НЕ занят (никаких зацикливаний!)
        from music_sync_log import log_music_sync
        log_music_sync("UI", f"Текст готов для {track_key}: '{source_label}' ({len(lines)} строк)")
        low_src = str(source_label or "").lower()
        needs_resync = (
            ("synced lrc" in low_src or ("авто-синк" in low_src and "silero vad" not in low_src))
            and "подгонка" not in low_src
            and "синхронизация" not in low_src
            and "часть 1" not in low_src
            and "dp-sync" not in low_src
            and "auto-sync" not in low_src
            and "forced-sync" not in low_src
            and "vad ✓" not in low_src
            and "яндекс.музыка · lrc" not in low_src
        )
        if needs_resync and track_key not in self._lyrics_resync_done_keys and self._lyrics_resync_track_key != track_key:
            self._lyrics_resync_track_key = track_key
            self._lyrics_resync_attempts = 0
            self._lyrics_resync_timer.start()
        elif not needs_resync:
            self._lyrics_resync_timer.stop()

    def _try_resync_from_cached_audio(self) -> None:
        from music_sync_log import log_music_sync
        if self.lyrics_engine.is_busy():
            log_music_sync("RESYNC", "Воркер занят — перевыравнивание пропущено (защита от цикла)")
            return
        meta = self.ctrl.current_track_meta() if hasattr(self.ctrl, "current_track_meta") else None
        if meta is None or not self._active_lyrics_track_key:
            return
        tkey = str(getattr(meta, "id", "") or "")
        if tkey != self._active_lyrics_track_key or tkey in self._lyrics_resync_done_keys:
            return
        cached_p = ""
        if hasattr(self.ctrl, "audio_cache") and self.ctrl.audio_cache is not None:
            try:
                cp = self.ctrl.audio_cache.get_cached_path(meta.id)
                if cp and Path(cp).is_file():
                    cached_p = str(cp)
            except Exception:
                cached_p = ""
        if not cached_p:
            self._lyrics_resync_attempts += 1
            if self._lyrics_resync_attempts < 4:
                self._lyrics_resync_timer.start()
            else:
                log_music_sync("RESYNC", f"{tkey}: локальный файл так и не появился в кэше — стоп")
            return
        self._lyrics_resync_timer.stop()
        self._lyrics_resync_done_keys.add(tkey)
        log_music_sync("RESYNC", f"{tkey}: однократный до-синк по локальному кэшу {Path(cached_p).name}")
        dur_ms = int(meta.duration_ms or 0)
        player = getattr(self.ctrl, "_player", None)
        if player is not None and hasattr(player, "duration"):
            try:
                pd = int(player.duration() or 0)
                if pd > 5000:
                    dur_ms = pd
            except Exception:
                pass
        self.lyrics_engine.request_lyrics(
            track_key=tkey,
            track_id=meta.id,
            artist=meta.artist_str or ", ".join(meta.artists),
            title=meta.title,
            duration_ms=dur_ms,
            source_type=meta.source_type,
            audio_source=cached_p,
            force_whisper=False,
        )

    def _on_engine_lyrics_status(self, track_key: str, msg: str) -> None:
        if self._active_lyrics_track_key and track_key != self._active_lyrics_track_key:
            return
        self.drawer.set_loading_status(msg)

    def _on_engine_lyrics_failed(self, track_key: str, reason: str) -> None:
        if self._active_lyrics_track_key and track_key != self._active_lyrics_track_key:
            return
        self.drawer.set_lyrics("", ok=False, error_msg=reason)

    def _apply_cover_bytes_everywhere(self, image_bytes: bytes) -> None:
        if not image_bytes:
            return
        self.bottom_bar.set_cover_bytes(image_bytes)
        self.wave_hero.set_cover_bytes(image_bytes)
        self.drawer.set_cover_bytes(image_bytes)

    def _on_search_cover_ready(self, cover_url: str, image_bytes: bytes) -> None:
        cur = self.ctrl.current_track_meta()
        if cur is not None and cur.cover_url == cover_url and image_bytes:
            self._apply_cover_bytes_everywhere(image_bytes)

    def _on_cover_ready(self, cover_url: str, image_bytes: bytes) -> None:
        if cover_url and cover_url == self.bottom_bar.current_cover_url and image_bytes:
            self._apply_cover_bytes_everywhere(image_bytes)

    def _on_lyrics_loaded(self, track_id: str, lyrics_text: str, ok: bool, err_msg: str) -> None:
        meta = self.ctrl.current_track_meta()
        if meta is not None and track_id and meta.id != track_id:
            return
        self.drawer.set_lyrics(lyrics_text, ok=ok, error_msg=err_msg)

    def _schedule_wave_prewarm(self) -> None:
        if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return
        if self._shut_down:
            return
        QTimer.singleShot(450, self._maybe_warm_wave_cache)

    def _maybe_warm_wave_cache(self) -> None:
        if self._shut_down or os.environ.get("PYTEST_CURRENT_TEST"):
            return
        if hasattr(self.ctrl, "warm_wave_cache"):
            try:
                self.ctrl.warm_wave_cache()
            except Exception:
                pass

    def _on_auth_validated(self, ok: bool, _msg: str, _info: dict) -> None:
        if ok:
            self.wave_hero.hide_auth_cta()
            self._schedule_wave_prewarm()

    def _on_service_error(self, err_msg: str) -> None:
        if err_msg:
            self.toast_requested.emit("Яндекс.Музыка", err_msg, SVG_INFO)

    # ------------------------------------------------------------------
    # Завершение работы
    # ------------------------------------------------------------------

    def shutdown(self) -> None:
        if self._shut_down:
            return
        self._shut_down = True
        self._karaoke_timer.stop()
        self._lyrics_debounce_timer.stop()
        if hasattr(self, "lyrics_engine"):
            self.lyrics_engine.shutdown()
        if self._bar_anim is not None:
            try:
                self._bar_anim.stop()
            except Exception:
                pass
            self._bar_anim = None
        if self._nav_anim is not None:
            try:
                self._nav_anim.stop()
            except Exception:
                pass
            self._nav_anim = None
        if hasattr(self, "wave_hero"):
            self.wave_hero.shutdown()
        if hasattr(self, "stack") and hasattr(self.stack, "_cleanup_current_animation"):
            self.stack._cleanup_current_animation()
        self._unbind_controller_signals()
        self._unbind_ym_signals()
        if hasattr(self.ctrl, "ducking"):
            self.ctrl.ducking.stop_monitoring()
        if hasattr(self.ctrl, "audio_cache"):
            self.ctrl.audio_cache.shutdown(cleanup=True)
        if hasattr(self.ctrl, "shutdown"):
            self.ctrl.shutdown()
        self.wave_hero.shutdown()
        self.collection_tab.shutdown()
        self.local_tab.shutdown()
        self.settings_tab.shutdown()

    def closeEvent(self, event) -> None:
        self.shutdown()
        super().closeEvent(event)


MusicPlayerView = NoiraMusicView
