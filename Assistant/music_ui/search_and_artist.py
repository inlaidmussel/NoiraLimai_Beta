"""Вкладки поиска, «Wrapped» и профиль исполнителя NoiraMusic."""

from __future__ import annotations

from typing import (
    Any,
    Dict,
    List,
    Optional,
)

from PySide6.QtCore import (
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from smooth_scroll import SmoothScrollArea
from ui_theme import (
    SVG_CHECK,
    SVG_DOWNLOAD,
    SVG_HEART,
    SVG_HEART_FILLED,
    SVG_PLAY,
    SVG_PLUS,
    SVG_SEARCH,
    SVG_SPARKLES,
    SVG_X,
    create_svg_icon,
    svg_to_pixmap,
)
from yandex_music_service import TrackMeta, WaveSettings

from .common import (
    ClickableArtistLabel,
    _CollectionCoverCache,
    _SVG_DOWNLOADING_ARROW,
    _TrackDownloadButton,
    _fmt_ms,
    _make_rounded_cover_pixmap,
    extract_cover_palette,
    show_add_to_playlist_menu,
)


_SOURCE_BADGE_MAP = {
    "yandex": ("ЯМ", "#A78BFA", "rgba(139, 92, 246, 0.16)"),
    "soundcloud": ("SC", "#FB923C", "rgba(251, 146, 60, 0.14)"),
    "youtube": ("YT", "#F87171", "rgba(248, 113, 113, 0.14)"),
    "local": ("Локально", "#34D399", "rgba(52, 211, 153, 0.14)"),
}


class _SearchTrackRow(QFrame):
    """Компактная строка результата поиска (52px, обложка 38x38, бейдж источника, длительность, лайк)."""

    play_requested = Signal(int)
    like_requested = Signal(object)
    artist_clicked = Signal(str)

    def __init__(
        self,
        row_index: int,
        meta: TrackMeta,
        parent: Optional[QWidget] = None,
        download_manager: Optional[Any] = None,
    ) -> None:
        super().__init__(parent)
        self.row_index = row_index
        self.meta = meta
        self.setObjectName("SearchTrackRow")
        self.setFixedHeight(52)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            "#SearchTrackRow { background: transparent; border: none; border-bottom: 1px solid #141419; }"
            "#SearchTrackRow:hover { background: #121217; }"
        )

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 12, 6)
        lay.setSpacing(12)

        self.cover_lbl = QLabel()
        self.cover_lbl.setFixedSize(38, 38)
        self.cover_lbl.setPixmap(_make_rounded_cover_pixmap(None, 38, 6))
        self.cover_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(self.cover_lbl)

        txt_col = QVBoxLayout()
        txt_col.setContentsMargins(0, 0, 0, 0)
        txt_col.setSpacing(2)

        self.title_lbl = QLabel(meta.title or "Без названия")
        self.title_lbl.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 700; background: transparent;")
        self.title_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        txt_col.addWidget(self.title_lbl)

        self.artist_lbl = ClickableArtistLabel(meta.artist_str or "Неизвестный исполнитель", base_color="#71717A", hover_color="#FFFFFF", parent=self)
        self.artist_lbl.setStyleSheet("color: #71717A; font-size: 12px; font-weight: 400; background: transparent;")
        self.artist_lbl.artist_clicked.connect(self.artist_clicked.emit)
        txt_col.addWidget(self.artist_lbl)
        lay.addLayout(txt_col, 1)

        badge_txt, badge_fg, badge_bg = _SOURCE_BADGE_MAP.get(
            meta.source_type, ("Web", "#A1A1AA", "rgba(255,255,255,0.08)")
        )
        badge = QLabel(badge_txt)
        badge.setObjectName("SearchSourceBadge")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(
            f"color: {badge_fg}; background: {badge_bg}; border: 1px solid rgba(255,255,255,0.08); "
            "border-radius: 5px; padding: 2px 7px; font-family: 'JetBrains Mono', monospace; "
            "font-size: 10px; font-weight: 600;"
        )
        badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(badge)

        dur_txt = _fmt_ms(meta.duration_ms) if meta.duration_ms > 0 else "—:—"
        dur_lbl = QLabel(dur_txt)
        dur_lbl.setFixedWidth(44)
        dur_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        dur_lbl.setStyleSheet(
            "color: #71717A; font-family: 'JetBrains Mono', monospace; font-size: 11px; background: transparent;"
        )
        dur_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(dur_lbl)

        self.like_btn = QPushButton()
        self.like_btn.setFixedSize(28, 28)
        self.like_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.like_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 6px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.08); }"
        )
        self._sync_like_icon()
        self.like_btn.clicked.connect(lambda: self.like_requested.emit(self.meta))
        lay.addWidget(self.like_btn)

        self.download_btn = _TrackDownloadButton(
            meta=self.meta,
            download_manager=download_manager,
            size=28,
            icon_size=14,
            parent=self,
        )
        lay.addWidget(self.download_btn)

        self.add_pl_btn = QPushButton()
        self.add_pl_btn.setObjectName("SearchRowAddPlaylistBtn")
        self.add_pl_btn.setFixedSize(28, 28)
        self.add_pl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_pl_btn.setToolTip("Добавить в плейлист")
        self.add_pl_btn.setIcon(create_svg_icon(SVG_PLUS, "#71717A", "#FFFFFF", 14))
        self.add_pl_btn.setIconSize(QSize(14, 14))
        self.add_pl_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 6px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.08); }"
        )
        self.add_pl_btn.clicked.connect(lambda: show_add_to_playlist_menu(self.add_pl_btn, self.meta))
        lay.addWidget(self.add_pl_btn)

    def _sync_like_icon(self) -> None:
        if self.meta.liked:
            self.like_btn.setIcon(create_svg_icon(SVG_HEART_FILLED, "#EF4444", "#F87171", 14))
        else:
            self.like_btn.setIcon(create_svg_icon(SVG_HEART, "#71717A", "#FFFFFF", 14))
        self.like_btn.setIconSize(QSize(14, 14))

    def set_cover_bytes(self, data: bytes) -> None:
        if not data:
            return
        pm = QPixmap()
        pm.loadFromData(data)
        if not pm.isNull():
            self.cover_lbl.setPixmap(_make_rounded_cover_pixmap(pm, 38, 6))

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.play_requested.emit(self.row_index)
        super().mouseReleaseEvent(event)


class SearchTabWidget(QWidget):
    """Страница мультиплатформенного поиска треков и артистов NoiraMusic."""

    artist_clicked = Signal(str)

    def __init__(self, controller: Any, search_service: Any, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("SearchPage")
        self.ctrl = controller
        self.search_service = search_service
        self._active_filter = "all"
        self._active_gen_id = 0
        self._last_query = ""
        self._results_by_source: Dict[str, List[TrackMeta]] = {}
        self._artists_by_source: Dict[str, List[Any]] = {}
        self._visible_tracks: List[TrackMeta] = []
        self._row_widgets_by_cover: Dict[str, List[QLabel]] = {}
        self._row_dl_buttons: Dict[str, List[_TrackDownloadButton]] = {}

        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.setInterval(350)
        self._debounce_timer.timeout.connect(self._run_search_now)

        self._build_ui()
        dm = getattr(self.ctrl, "download_manager", None)
        if dm is not None:
            for sig_name in ("download_started", "download_finished", "download_failed"):
                sig = getattr(dm, sig_name, None)
                if sig is not None:
                    try:
                        sig.connect(self._sync_search_dl_btn)
                    except Exception:
                        pass
            if hasattr(dm, "library_changed"):
                try:
                    dm.library_changed.connect(self._sync_all_search_dl_btns)
                except Exception:
                    pass
        if self.search_service is not None:
            self.search_service.results_ready.connect(self._on_results_ready)
            self.search_service.search_finished.connect(self._on_search_finished)
            self.search_service.cover_loaded.connect(self._on_cover_loaded)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 14)
        root.setSpacing(12)

        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(10)
        title = QLabel("Поиск")
        title.setStyleSheet("color: #F4F4F5; font-size: 20px; font-weight: 700; background: transparent;")
        hdr_row.addWidget(title)

        self.status_lbl = QLabel("Яндекс Музыка · SoundCloud · YouTube · Локально")
        self.status_lbl.setStyleSheet("color: #71717A; font-size: 12px; background: transparent;")
        hdr_row.addStretch()
        hdr_row.addWidget(self.status_lbl)
        root.addLayout(hdr_row)

        # Капсула поиска (44px, radius 22px)
        self.search_box = QFrame()
        self.search_box.setObjectName("SearchInputBox")
        self.search_box.setFixedHeight(44)
        self.search_box.setStyleSheet("""
            #SearchInputBox {
                background-color: #0B0B0E;
                border: 1px solid #1E1E24;
                border-radius: 22px;
            }
            #SearchInputBox[focused="true"] {
                border: 1px solid #8B5CF6;
            }
        """)
        sb_lay = QHBoxLayout(self.search_box)
        sb_lay.setContentsMargins(16, 0, 12, 0)
        sb_lay.setSpacing(10)

        ico_lbl = QLabel()
        ico_lbl.setPixmap(svg_to_pixmap(SVG_SEARCH, "#71717A", 16))
        ico_lbl.setStyleSheet("background: transparent;")
        sb_lay.addWidget(ico_lbl)

        self.search_input = QLineEdit()
        self.search_input.setObjectName("SearchLineEdit")
        self.search_input.setPlaceholderText("Трек, исполнитель, ремикс или ссылка Spotify…")
        self.search_input.setStyleSheet(
            "QLineEdit { background: transparent; border: none; color: #F4F4F5; font-size: 13px; }"
        )
        self.search_input.textChanged.connect(self._on_text_changed)
        self.search_input.returnPressed.connect(self._run_search_now)
        self.search_input.installEventFilter(self)
        sb_lay.addWidget(self.search_input, 1)

        self.clear_btn = QPushButton()
        self.clear_btn.setObjectName("SearchClearBtn")
        self.clear_btn.setFixedSize(26, 26)
        self.clear_btn.setIcon(create_svg_icon(SVG_X, "#71717A", "#FFFFFF", 13))
        self.clear_btn.setIconSize(QSize(13, 13))
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.setVisible(False)
        self.clear_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 13px; }"
            "QPushButton:hover { background: #18181E; }"
        )
        self.clear_btn.clicked.connect(self._clear_query)
        sb_lay.addWidget(self.clear_btn)
        root.addWidget(self.search_box)

        # Пилюли фильтров источников
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        self._filter_group = QButtonGroup(self)
        self._filter_group.setExclusive(True)
        self._filter_buttons: Dict[str, QPushButton] = {}
        pills = [
            ("all", "Все источники"),
            ("yandex", "Яндекс Музыка"),
            ("soundcloud", "SoundCloud"),
            ("youtube", "YouTube Music / Web"),
            ("local", "Локальные"),
        ]
        for key, label in pills:
            btn = QPushButton(label)
            btn.setObjectName(f"SearchFilter_{key}")
            btn.setCheckable(True)
            btn.setChecked(key == "all")
            btn.setFixedHeight(28)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet("""
                QPushButton {
                    background-color: #0B0B0E;
                    border: 1px solid #18181D;
                    border-radius: 14px;
                    padding: 0 12px;
                    color: #A1A1AA;
                    font-size: 11px;
                    font-weight: 600;
                }
                QPushButton:hover { border-color: #272730; color: #F4F4F5; }
                QPushButton:checked {
                    background-color: rgba(139, 92, 246, 0.16);
                    border: 1px solid #8B5CF6;
                    color: #FFFFFF;
                }
            """)
            btn.clicked.connect(lambda _c=False, k=key: self._on_filter_selected(k))
            self._filter_group.addButton(btn)
            self._filter_buttons[key] = btn
            filter_row.addWidget(btn)
        filter_row.addStretch()
        root.addLayout(filter_row)

        # Прокручиваемая область результатов
        self.scroll = SmoothScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("background: transparent; border: none;")

        self.results_host = QWidget()
        self.results_host.setStyleSheet("background: transparent;")
        self.results_lay = QVBoxLayout(self.results_host)
        self.results_lay.setContentsMargins(0, 2, 0, 8)
        self.results_lay.setSpacing(14)

        # Полка артистов (горизонтальная, скрыта если пусто)
        self.artists_section = QWidget()
        self.artists_section.setVisible(False)
        as_lay = QVBoxLayout(self.artists_section)
        as_lay.setContentsMargins(0, 0, 0, 0)
        as_lay.setSpacing(8)
        a_hdr = QLabel("Артисты")
        a_hdr.setStyleSheet("color: #A1A1AA; font-size: 12px; font-weight: 700; background: transparent;")
        as_lay.addWidget(a_hdr)
        self.artists_row = QHBoxLayout()
        self.artists_row.setContentsMargins(0, 0, 0, 0)
        self.artists_row.setSpacing(14)
        self.artists_row.addStretch()
        as_lay.addLayout(self.artists_row)
        self.results_lay.addWidget(self.artists_section)

        # Контейнер списка треков (#0B0B0E, 1px solid #18181D, radius 12px)
        self.tracks_container = QFrame()
        self.tracks_container.setObjectName("SearchResultsContainer")
        self.tracks_container.setStyleSheet(
            "#SearchResultsContainer { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; }"
        )
        self.tracks_lay = QVBoxLayout(self.tracks_container)
        self.tracks_lay.setContentsMargins(0, 4, 0, 4)
        self.tracks_lay.setSpacing(0)

        self.empty_lbl = QLabel("Введите запрос, чтобы найти треки на Яндекс Музыке, SoundCloud, YouTube и в локальных файлах")
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_lbl.setWordWrap(True)
        self.empty_lbl.setStyleSheet("color: #71717A; font-size: 12px; padding: 36px 20px; background: transparent;")
        self.tracks_lay.addWidget(self.empty_lbl)

        self.results_lay.addWidget(self.tracks_container)
        self.results_lay.addStretch()
        self.scroll.setWidget(self.results_host)
        root.addWidget(self.scroll, 1)

    def eventFilter(self, watched, event) -> bool:
        if watched is self.search_input:
            from PySide6.QtCore import QEvent

            if event.type() == QEvent.Type.FocusIn:
                self.search_box.setProperty("focused", "true")
                self.search_box.style().unpolish(self.search_box)
                self.search_box.style().polish(self.search_box)
            elif event.type() == QEvent.Type.FocusOut:
                self.search_box.setProperty("focused", "false")
                self.search_box.style().unpolish(self.search_box)
                self.search_box.style().polish(self.search_box)
        return super().eventFilter(watched, event)

    def focus_search(self) -> None:
        QTimer.singleShot(40, lambda: self.search_input.setFocus())

    def _clear_query(self) -> None:
        self.search_input.clear()
        self._results_by_source.clear()
        self._artists_by_source.clear()
        self._render_results()
        self.status_lbl.setText("Яндекс Музыка · SoundCloud · YouTube · Локально")
        self.search_input.setFocus()

    def _on_text_changed(self, txt: str) -> None:
        self.clear_btn.setVisible(bool(txt.strip()))
        self._debounce_timer.stop()
        if txt.strip():
            self._debounce_timer.start()
        else:
            self._results_by_source.clear()
            self._artists_by_source.clear()
            self._render_results()

    def _on_filter_selected(self, key: str) -> None:
        self._active_filter = key
        q = self.search_input.text().strip()
        if q and key != "all" and key not in self._results_by_source:
            self._run_search_now()
        else:
            self._render_results()

    def _run_search_now(self) -> None:
        self._debounce_timer.stop()
        q = self.search_input.text().strip()
        if not q or self.search_service is None:
            return
        self._last_query = q
        self._results_by_source.clear()
        self._artists_by_source.clear()
        self._render_results(loading=True)
        self.status_lbl.setText(f"Ищу «{q}»…")
        self._active_gen_id = self.search_service.search(q, source_filter=self._active_filter)

    def _on_results_ready(self, gen_id: int, source_key: str, tracks: list, artists: list) -> None:
        if gen_id != self._active_gen_id:
            return
        self._results_by_source[source_key] = list(tracks or [])
        if artists:
            self._artists_by_source[source_key] = list(artists)
        self._render_results(loading=False)

    def _on_search_finished(self, gen_id: int) -> None:
        if gen_id != self._active_gen_id:
            return
        total = len(self._visible_tracks)
        self.status_lbl.setText(f"Найдено: {total}" if total else "Ничего не найдено")

    def _on_cover_loaded(self, url: str, data: bytes) -> None:
        if not url or not data:
            return
        pm = QPixmap()
        pm.loadFromData(data)
        if pm.isNull():
            return
        for lbl in self._row_widgets_by_cover.get(url, []):
            try:
                is_circle = bool(lbl.property("is_circle"))
                sz = lbl.width() or 38
                lbl.setPixmap(_make_rounded_cover_pixmap(pm, sz, sz // 2 if is_circle else 6))
            except RuntimeError:
                pass

    def _render_results(self, loading: bool = False) -> None:
        # Очистка полки артистов (с синхронным отсоединением setParent(None), чтобы не накладывались)
        while self.artists_row.count() > 1:
            item = self.artists_row.takeAt(0)
            if item and item.widget():
                w = item.widget()
                w.setParent(None)
                w.deleteLater()

        # Очистка треков
        while self.tracks_lay.count() > 1:
            item = self.tracks_lay.takeAt(1)
            if item and item.widget():
                w = item.widget()
                w.setParent(None)
                w.deleteLater()
        self._row_widgets_by_cover.clear()
        self._row_dl_buttons.clear()

        # Сбор артистов
        artists_all: List[Any] = []
        if self._active_filter in ("all", "yandex"):
            artists_all.extend(self._artists_by_source.get("yandex", [])[:6])
        self.artists_section.setVisible(bool(artists_all))
        for art in artists_all:
            card = QPushButton()
            card.setFixedSize(88, 92)
            card.setCursor(Qt.CursorShape.PointingHandCursor)
            card.setStyleSheet(
                "QPushButton { background: transparent; border: none; border-radius: 10px; padding: 4px; }"
                "QPushButton:hover { background: #121217; }"
            )
            clay = QVBoxLayout(card)
            clay.setContentsMargins(4, 4, 4, 4)
            clay.setSpacing(6)
            clay.setAlignment(Qt.AlignmentFlag.AlignCenter)

            av = QLabel()
            av.setFixedSize(56, 56)
            av.setProperty("is_circle", True)
            av.setPixmap(_make_rounded_cover_pixmap(None, 56, 28))
            av.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            clay.addWidget(av, alignment=Qt.AlignmentFlag.AlignCenter)

            nm = QLabel(art.name)
            nm.setAlignment(Qt.AlignmentFlag.AlignCenter)
            nm.setStyleSheet("color: #E4E4E7; font-size: 11px; font-weight: 600; background: transparent;")
            nm.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            clay.addWidget(nm)

            if art.cover_url and self.search_service is not None:
                cached = self.search_service.get_cached_cover(art.cover_url)
                if cached:
                    pm = QPixmap()
                    pm.loadFromData(cached)
                    if not pm.isNull():
                        av.setPixmap(_make_rounded_cover_pixmap(pm, 56, 28))
                else:
                    self._row_widgets_by_cover.setdefault(art.cover_url, []).append(av)
                    self.search_service.request_cover(art.cover_url)

            card.clicked.connect(lambda _c=False, n=art.name: self._search_artist(n))
            self.artists_row.insertWidget(self.artists_row.count() - 1, card)

        # Сбор и дедупликация треков в порядке приоритета источников
        order = ("yandex", "soundcloud", "youtube", "local") if self._active_filter == "all" else (self._active_filter,)
        merged: List[TrackMeta] = []
        seen_keys = set()
        for src in order:
            for tr in self._results_by_source.get(src, []):
                dedupe_key = (tr.source_type, tr.id)
                if dedupe_key in seen_keys:
                    continue
                seen_keys.add(dedupe_key)
                merged.append(tr)

        self._visible_tracks = merged
        if not merged:
            if loading:
                self.empty_lbl.setText("Идёт параллельный поиск по всем площадкам…")
            elif self.search_input.text().strip():
                self.empty_lbl.setText("Треки не найдены. Попробуйте уточнить запрос или сменить источник.")
            else:
                self.empty_lbl.setText("Введите запрос, чтобы найти треки на Яндекс Музыке, SoundCloud, YouTube и в локальных файлах")
            self.empty_lbl.setVisible(True)
            return

        self.empty_lbl.setVisible(False)
        dm = getattr(self.ctrl, "download_manager", None)
        for idx, meta in enumerate(merged):
            row = _SearchTrackRow(idx, meta, self.tracks_container, download_manager=dm)
            row.play_requested.connect(self._play_search_index)
            row.like_requested.connect(self._toggle_like_meta)
            row.artist_clicked.connect(self.artist_clicked.emit)
            self._row_dl_buttons.setdefault(meta.id, []).append(row.download_btn)
            if meta.cover_url and self.search_service is not None:
                cached = self.search_service.get_cached_cover(meta.cover_url)
                if cached:
                    row.set_cover_bytes(cached)
                else:
                    self._row_widgets_by_cover.setdefault(meta.cover_url, []).append(row.cover_lbl)
                    self.search_service.request_cover(meta.cover_url)
            self.tracks_lay.addWidget(row)

    def _search_artist(self, artist_name: str) -> None:
        self.search_input.setText(artist_name)
        self._run_search_now()

    def _play_search_index(self, idx: int) -> None:
        if not (0 <= idx < len(self._visible_tracks)) or self.ctrl is None:
            return
        self.ctrl.play_yandex_queue(self._visible_tracks, start_index=idx)

    def _sync_search_dl_btn(self, track_id: str, _extra: str = "") -> None:
        for btn in self._row_dl_buttons.get(str(track_id or ""), ()):
            try:
                btn.sync_state()
            except RuntimeError:
                pass

    def _sync_all_search_dl_btns(self) -> None:
        for btns in self._row_dl_buttons.values():
            for btn in btns:
                try:
                    btn.sync_state()
                except RuntimeError:
                    pass

    def _toggle_like_meta(self, meta: TrackMeta) -> None:
        if meta.source_type != "yandex":
            return
        new_liked = not bool(meta.liked)
        if hasattr(self.ctrl, "like_track_meta"):
            self.ctrl.like_track_meta(meta, liked=new_liked)
            self._render_results()
        elif getattr(self.ctrl, "ym_service", None) is not None:
            meta.liked = new_liked
            self.ctrl.ym_service.toggle_like_async(meta.id, like=meta.liked)
            self._render_results()


class WrappedTabWidget(QWidget):
    """Раздел «Итоги» (Noira Wrapped): статистика прослушиваний и генерация персонального микса."""

    toast_requested = Signal(str, str, str)

    def __init__(self, controller: Any, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("WrappedPage")
        self.ctrl = controller
        self._period: str = "7d"
        self._cover_cache = _CollectionCoverCache(self)
        self._cover_cache.cover_loaded.connect(self._cover_cache._on_cover_ready)
        self._period_btns: Dict[str, QPushButton] = {}
        self._top_tracks_data: List[Dict[str, Any]] = []
        self._build_ui()
        self.refresh_stats()

    def _build_ui(self) -> None:
        self.setStyleSheet("QWidget#WrappedPage { background-color: #000000; }")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 16)
        root.setSpacing(14)

        top = QHBoxLayout()
        hdr = QLabel("Итоги · Noira Wrapped")
        hdr.setStyleSheet("font-size: 20px; font-weight: 800; color: #F4F4F5; background: transparent;")
        top.addWidget(hdr)
        top.addStretch()

        seg = QFrame()
        seg.setStyleSheet("QFrame { background: #08080A; border: 1px solid #18181D; border-radius: 10px; }")
        seg_lay = QHBoxLayout(seg)
        seg_lay.setContentsMargins(3, 3, 3, 3)
        seg_lay.setSpacing(4)
        for code, title in (("7d", "За 7 дней"), ("30d", "За 30 дней"), ("all", "За всё время")):
            btn = QPushButton(title)
            btn.setObjectName(f"WrappedPeriodBtn_{code}")
            btn.setCheckable(True)
            btn.setFixedHeight(28)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, p=code: self.set_period(p))
            self._period_btns[code] = btn
            seg_lay.addWidget(btn)
        top.addWidget(seg)
        root.addLayout(top)

        # Верхняя карточка: Топ-1 Артист + общее время + кнопка «Собрать микс по моим итогам»
        self.hero_card = QFrame()
        self.hero_card.setObjectName("WrappedTopArtistCard")
        self.hero_card.setStyleSheet(
            "QFrame#WrappedTopArtistCard { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, "
            "stop:0 rgba(139, 92, 246, 0.20), stop:1 #0B0B0E); "
            "border: 1px solid #1E1E24; border-radius: 16px; }"
        )
        hc_lay = QHBoxLayout(self.hero_card)
        hc_lay.setContentsMargins(20, 18, 20, 18)
        hc_lay.setSpacing(18)

        self.artist_cover_lbl = QLabel()
        self.artist_cover_lbl.setFixedSize(96, 96)
        self.artist_cover_lbl.setPixmap(_make_rounded_cover_pixmap(None, 96, 48))
        hc_lay.addWidget(self.artist_cover_lbl)

        meta_col = QVBoxLayout()
        meta_col.setSpacing(4)
        tag = QLabel("ТОП-1 АРТИСТ")
        tag.setStyleSheet("color: #A78BFA; font-size: 10px; font-weight: 700; letter-spacing: 0.9px; background: transparent;")
        meta_col.addWidget(tag)

        self.top_artist_lbl = QLabel("Пока нет данных")
        self.top_artist_lbl.setStyleSheet("color: #F4F4F5; font-size: 22px; font-weight: 800; background: transparent;")
        meta_col.addWidget(self.top_artist_lbl)

        self.top_artist_sub = QLabel("Послушайте несколько треков в NoiraMusic")
        self.top_artist_sub.setStyleSheet("color: #A1A1AA; font-size: 12px; background: transparent;")
        meta_col.addWidget(self.top_artist_sub)

        self.total_time_lbl = QLabel("Всего в эфире: 0 мин")
        self.total_time_lbl.setObjectName("WrappedTotalMinutesLabel")
        self.total_time_lbl.setStyleSheet(
            "color: #E4E4E7; font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 600; background: transparent; padding-top: 4px;"
        )
        meta_col.addWidget(self.total_time_lbl)
        hc_lay.addLayout(meta_col, 1)

        self.build_mix_btn = QPushButton(" Собрать микс по моим итогам")
        self.build_mix_btn.setObjectName("WrappedBuildMixBtn")
        self.build_mix_btn.setFixedHeight(38)
        self.build_mix_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.build_mix_btn.setIcon(create_svg_icon(SVG_SPARKLES, "#FFFFFF", "#FFFFFF", 14))
        self.build_mix_btn.setIconSize(QSize(14, 14))
        self.build_mix_btn.setStyleSheet(
            "QPushButton#WrappedBuildMixBtn { background: #8B5CF6; border: none; border-radius: 19px; "
            "color: #FFFFFF; font-size: 12px; font-weight: 700; padding: 0 16px; }"
            "QPushButton#WrappedBuildMixBtn:hover { background: #7C3AED; }"
        )
        self.build_mix_btn.clicked.connect(self._on_build_mix_clicked)
        hc_lay.addWidget(self.build_mix_btn)
        root.addWidget(self.hero_card)

        # Топ-5 треков периода
        list_card = QFrame()
        list_card.setStyleSheet("QFrame { background: #0B0B0E; border: 1px solid #18181D; border-radius: 14px; }")
        lc_lay = QVBoxLayout(list_card)
        lc_lay.setContentsMargins(16, 14, 16, 14)
        lc_lay.setSpacing(10)

        lc_hdr = QLabel("Топ-5 любимых треков")
        lc_hdr.setStyleSheet("color: #F4F4F5; font-size: 14px; font-weight: 700; background: transparent; border: none;")
        lc_lay.addWidget(lc_hdr)

        self.top_tracks_box = QVBoxLayout()
        self.top_tracks_box.setSpacing(6)
        lc_lay.addLayout(self.top_tracks_box)

        self.empty_tracks_lbl = QLabel("Треки появятся здесь после прослушивания.")
        self.empty_tracks_lbl.setStyleSheet("color: #71717A; font-size: 12px; background: transparent; border: none;")
        lc_lay.addWidget(self.empty_tracks_lbl)
        lc_lay.addStretch()
        root.addWidget(list_card, 1)

        self._sync_period_buttons()

    def _sync_period_buttons(self) -> None:
        for code, btn in self._period_btns.items():
            active = code == self._period
            btn.setChecked(active)
            btn.setStyleSheet(
                "QPushButton { background: #8B5CF6; color: #FFFFFF; border: none; border-radius: 7px; font-size: 11px; font-weight: 700; padding: 0 10px; }"
                if active
                else "QPushButton { background: transparent; color: #A1A1AA; border: none; border-radius: 7px; font-size: 11px; font-weight: 600; padding: 0 10px; }"
                "QPushButton:hover { color: #FFFFFF; background: #121217; }"
            )

    def set_period(self, period: str) -> None:
        self._period = period if period in ("7d", "30d", "all") else "7d"
        self._sync_period_buttons()
        self.refresh_stats()

    def refresh_stats(self) -> None:
        stats = getattr(self.ctrl, "stats_store", None)
        if stats is None:
            from listening_stats import ListeningStatsStore
            stats = ListeningStatsStore()
        summary = stats.get_summary(self._period)

        total_min = int(summary.get("total_minutes") or 0)
        total_plays = int(summary.get("total_plays") or 0)
        self.total_time_lbl.setText(f"Всего в эфире: {total_min} мин · Прослушиваний: {total_plays}")

        ta = summary.get("top_artist")
        if ta:
            self.top_artist_lbl.setText(str(ta.get("name") or "Артист"))
            ta_min = max(1, int(round(float(ta.get("seconds") or 0.0) / 60.0)))
            self.top_artist_sub.setText(f"Прослушиваний: {ta.get('plays', 0)} · {ta_min} мин в эфире")
            cov = str(ta.get("cover_url") or "")
            if cov:
                self._cover_cache.bind_label(cov, self.artist_cover_lbl, 96, 48)
            else:
                self.artist_cover_lbl.setPixmap(_make_rounded_cover_pixmap(None, 96, 48))
        else:
            self.top_artist_lbl.setText("Пока нет данных")
            self.top_artist_sub.setText("Послушайте несколько треков в NoiraMusic")
            self.artist_cover_lbl.setPixmap(_make_rounded_cover_pixmap(None, 96, 48))

        while self.top_tracks_box.count():
            it = self.top_tracks_box.takeAt(0)
            if it and it.widget():
                it.widget().deleteLater()

        top_tracks = list(summary.get("top_tracks") or [])
        self._top_tracks_data = top_tracks
        self.empty_tracks_lbl.setVisible(not top_tracks)

        for rank, tr in enumerate(top_tracks, start=1):
            row = QPushButton()
            row.setCursor(Qt.CursorShape.PointingHandCursor)
            row.setFixedHeight(50)
            row.setStyleSheet(
                "QPushButton { background: #08080A; border: 1px solid #18181D; border-radius: 10px; text-align: left; padding: 0 10px; }"
                "QPushButton:hover { background: #121217; border-color: #272730; }"
            )
            rl = QHBoxLayout(row)
            rl.setContentsMargins(4, 4, 8, 4)
            rl.setSpacing(10)

            num = QLabel(f"#{rank}")
            num.setFixedWidth(22)
            num.setStyleSheet("color: #8B5CF6; font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 700; background: transparent;")
            num.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            rl.addWidget(num)

            cov_lbl = QLabel()
            cov_lbl.setFixedSize(38, 38)
            cov_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            cov_lbl.setPixmap(_make_rounded_cover_pixmap(None, 38, 6))
            if tr.get("cover_url"):
                self._cover_cache.bind_label(str(tr["cover_url"]), cov_lbl, 38, 6)
            rl.addWidget(cov_lbl)

            tc = QVBoxLayout()
            tc.setContentsMargins(0, 0, 0, 0)
            tc.setSpacing(1)
            tl = QLabel(str(tr.get("title") or "Без названия"))
            tl.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 700; background: transparent;")
            tl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            al = QLabel(str(tr.get("artist") or ""))
            al.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
            al.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            tc.addWidget(tl)
            tc.addWidget(al)
            rl.addLayout(tc, 1)

            mins = max(1, int(round(float(tr.get("seconds") or 0.0) / 60.0)))
            st_lbl = QLabel(f"{tr.get('plays', 0)}x · {mins} мин")
            st_lbl.setStyleSheet("color: #A1A1AA; font-family: 'JetBrains Mono', monospace; font-size: 11px; background: transparent;")
            st_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            rl.addWidget(st_lbl)

            row.clicked.connect(lambda _c=False, idx_r=rank - 1: self._play_top_track(idx_r))
            self.top_tracks_box.addWidget(row)

    def _build_metas_from_stats(self) -> List[TrackMeta]:
        metas: List[TrackMeta] = []
        for tr in self._top_tracks_data:
            tid = str(tr.get("track_id") or "")
            is_ym = tid.isdigit() or ":" in tid
            metas.append(
                TrackMeta(
                    id=tid or str(tr.get("title") or ""),
                    title=str(tr.get("title") or "Без названия"),
                    artists=[str(tr.get("artist") or "")] if tr.get("artist") else [],
                    artist_str=str(tr.get("artist") or ""),
                    cover_url=str(tr.get("cover_url") or ""),
                    source_type="yandex" if is_ym else "search",
                    stream_entry="" if is_ym else f"ytsearch1:{tr.get('artist', '')} - {tr.get('title', '')} audio",
                )
            )
        return metas

    def _play_top_track(self, idx: int) -> None:
        metas = self._build_metas_from_stats()
        if 0 <= idx < len(metas):
            self.ctrl.play_yandex_queue(metas, start_index=idx)

    def _on_build_mix_clicked(self) -> None:
        metas = self._build_metas_from_stats()
        if metas:
            self.ctrl.play_yandex_queue(metas, start_index=0)
            self.toast_requested.emit("Noira Wrapped", f"Запущен персональный микс из {len(metas)} треков.", SVG_SPARKLES)
        else:
            ws = WaveSettings(diversity="favorite")
            self.ctrl.start_wave(ws)
            self.toast_requested.emit("Noira Wrapped", "Запущена волна по вашему вкусу.", SVG_SPARKLES)


class _ArtistTrackRow(QFrame):
    """Строка трека артиста (52px): номер, обложка 38x38, название, бейдж источника, длительность, Лайк, +."""

    play_requested = Signal(int)
    like_requested = Signal(object)

    def __init__(
        self,
        row_index: int,
        meta: TrackMeta,
        cover_cache: _CollectionCoverCache,
        parent: Optional[QWidget] = None,
        download_manager: Optional[Any] = None,
    ) -> None:
        super().__init__(parent)
        self.row_index = row_index
        self.meta = meta
        self.setObjectName("ArtistTrackRow")
        self.setFixedHeight(52)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            "#ArtistTrackRow { background: transparent; border: none; border-bottom: 1px solid #141419; }"
            "#ArtistTrackRow:hover { background: #121217; }"
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 12, 6)
        lay.setSpacing(10)

        num_lbl = QLabel(str(row_index + 1))
        num_lbl.setFixedWidth(22)
        num_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        num_lbl.setStyleSheet("color: #71717A; font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 600; background: transparent;")
        num_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(num_lbl)

        self.cover_lbl = QLabel()
        self.cover_lbl.setFixedSize(38, 38)
        self.cover_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        cover_cache.bind_label(meta.cover_url, self.cover_lbl, 38, 6)
        lay.addWidget(self.cover_lbl)

        title_lbl = QLabel(meta.title or "Без названия")
        title_lbl.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 600; background: transparent;")
        title_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(title_lbl, 1)

        badge_txt, badge_fg, badge_bg = _SOURCE_BADGE_MAP.get(
            meta.source_type, ("Web", "#A1A1AA", "rgba(255,255,255,0.08)")
        )
        badge = QLabel(badge_txt)
        badge.setFixedHeight(20)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(
            f"color: {badge_fg}; background: {badge_bg}; border-radius: 5px; "
            "padding: 0 7px; font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 700;"
        )
        badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(badge)

        dur_lbl = QLabel(_fmt_ms(meta.duration_ms) if meta.duration_ms else "—:—")
        dur_lbl.setFixedWidth(44)
        dur_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        dur_lbl.setStyleSheet("color: #71717A; font-family: 'JetBrains Mono', monospace; font-size: 11px; background: transparent;")
        dur_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(dur_lbl)

        self.like_btn = QPushButton()
        self.like_btn.setFixedSize(26, 26)
        self.like_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.like_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 13px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.08); }"
        )
        self._sync_like()
        self.like_btn.clicked.connect(self._on_like_clicked)
        lay.addWidget(self.like_btn)

        self.download_btn = _TrackDownloadButton(
            meta=self.meta,
            download_manager=download_manager,
            size=26,
            icon_size=14,
            parent=self,
        )
        lay.addWidget(self.download_btn)

        self.add_pl_btn = QPushButton()
        self.add_pl_btn.setFixedSize(26, 26)
        self.add_pl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_pl_btn.setToolTip("Добавить в плейлист")
        self.add_pl_btn.setIcon(create_svg_icon(SVG_PLUS, "#71717A", "#FFFFFF", 13))
        self.add_pl_btn.setIconSize(QSize(13, 13))
        self.add_pl_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 13px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.08); }"
        )
        self.add_pl_btn.clicked.connect(lambda: show_add_to_playlist_menu(self.add_pl_btn, self.meta))
        lay.addWidget(self.add_pl_btn)

    def _sync_like(self) -> None:
        self.like_btn.setIcon(
            create_svg_icon(
                SVG_HEART_FILLED if self.meta.liked else SVG_HEART,
                "#F43F5E" if self.meta.liked else "#71717A",
                "#FFFFFF",
                14,
            )
        )
        self.like_btn.setIconSize(QSize(14, 14))

    def _on_like_clicked(self) -> None:
        self.meta.liked = not self.meta.liked
        self._sync_like()
        self.like_requested.emit(self.meta)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.play_requested.emit(self.row_index)
        super().mouseReleaseEvent(event)


class ArtistProfileView(QWidget):
    """Полноценная страница исполнителя в стиле Яндекс Музыки / Spotify."""

    back_requested = Signal()
    toast_requested = Signal(str, str, str)

    def __init__(self, controller: Any, artist_service: Any, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("ArtistProfilePage")
        self.ctrl = controller
        self.artist_service = artist_service
        self._cover_cache = _CollectionCoverCache(self)
        self._cover_cache.cover_loaded.connect(self._cover_cache._on_cover_ready)
        self._artist_name: str = ""
        self._all_tracks: List[TrackMeta] = []
        self._displayed_tracks: List[TrackMeta] = []
        self._active_gen: int = 0
        self._active_dl_batch_id: str = ""
        self._row_dl_buttons: Dict[str, List[_TrackDownloadButton]] = {}
        self._build_ui()

        dm = getattr(self.ctrl, "download_manager", None)
        if dm is not None:
            for sig_name in ("download_started", "download_finished", "download_failed"):
                sig = getattr(dm, sig_name, None)
                if sig is not None:
                    try:
                        sig.connect(self._sync_artist_dl_btn)
                    except Exception:
                        pass
            if hasattr(dm, "batch_progress"):
                try:
                    dm.batch_progress.connect(self._on_artist_batch_progress)
                except Exception:
                    pass
            if hasattr(dm, "library_changed"):
                try:
                    dm.library_changed.connect(self._sync_artist_download_all_btn)
                except Exception:
                    pass

        if self.artist_service is not None:
            self.artist_service.catalog_loaded.connect(self._on_catalog_loaded)
            self.artist_service.album_tracks_loaded.connect(self._on_album_tracks_loaded)

    def _build_ui(self) -> None:
        self.setStyleSheet("QWidget#ArtistProfilePage { background-color: #000000; }")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        outer.addWidget(scroll)

        self.content = QWidget()
        self.content.setStyleSheet("background: transparent;")
        scroll.setWidget(self.content)

        root = QVBoxLayout(self.content)
        root.setContentsMargins(0, 0, 0, 24)
        root.setSpacing(18)

        # Шапка артиста с адаптивным градиентом
        self.header_frame = QFrame()
        self.header_frame.setObjectName("ArtistProfileHeader")
        self._apply_header_gradient(QColor("#6D28D9"))
        h_lay = QVBoxLayout(self.header_frame)
        h_lay.setContentsMargins(24, 16, 24, 20)
        h_lay.setSpacing(14)

        top_bar = QHBoxLayout()
        self.back_btn = QPushButton("← Назад")
        self.back_btn.setObjectName("ArtistBackBtn")
        self.back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_btn.setFixedHeight(30)
        self.back_btn.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.12); "
            "border-radius: 15px; color: #F4F4F5; font-size: 12px; font-weight: 600; padding: 0 14px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.16); }"
        )
        self.back_btn.clicked.connect(self.back_requested.emit)
        top_bar.addWidget(self.back_btn)
        top_bar.addStretch()
        h_lay.addLayout(top_bar)

        hero_row = QHBoxLayout()
        hero_row.setSpacing(22)

        self.avatar_lbl = QLabel()
        self.avatar_lbl.setObjectName("ArtistAvatarLabel")
        self.avatar_lbl.setFixedSize(132, 132)
        self.avatar_lbl.setStyleSheet(
            "border-radius: 66px; border: 1px solid rgba(255,255,255,0.12); background: #121217;"
        )
        self.avatar_lbl.setPixmap(_make_rounded_cover_pixmap(None, 132, 66))
        hero_row.addWidget(self.avatar_lbl)

        info_col = QVBoxLayout()
        info_col.setSpacing(6)
        info_col.addStretch()

        badge = QLabel("ИСПОЛНИТЕЛЬ")
        badge.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 700; letter-spacing: 0.9px; background: transparent;")
        info_col.addWidget(badge)

        self.name_lbl = QLabel("Артист")
        self.name_lbl.setObjectName("ArtistProfileNameLabel")
        self.name_lbl.setStyleSheet("color: #FFFFFF; font-size: 34px; font-weight: 800; background: transparent;")
        info_col.addWidget(self.name_lbl)

        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet("color: #A1A1AA; font-size: 12px; background: transparent;")
        info_col.addWidget(self.status_lbl)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.play_all_btn = QPushButton(" Слушать")
        self.play_all_btn.setObjectName("ArtistPlayAllBtn")
        self.play_all_btn.setFixedHeight(36)
        self.play_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_all_btn.setIcon(create_svg_icon(SVG_PLAY, "#FFFFFF", "#FFFFFF", 14))
        self.play_all_btn.setIconSize(QSize(14, 14))
        self.play_all_btn.setStyleSheet(
            "QPushButton { background: #8B5CF6; border: none; border-radius: 18px; "
            "color: #FFFFFF; font-size: 13px; font-weight: 700; padding: 0 18px; }"
            "QPushButton:hover { background: #7C3AED; }"
        )
        self.play_all_btn.clicked.connect(lambda: self._play_at_index(0))
        btn_row.addWidget(self.play_all_btn)

        self.wave_btn = QPushButton("Волна по артисту")
        self.wave_btn.setObjectName("ArtistWaveBtn")
        self.wave_btn.setFixedHeight(36)
        self.wave_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.wave_btn.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.14); "
            "border-radius: 18px; color: #F4F4F5; font-size: 12px; font-weight: 600; padding: 0 16px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.15); }"
        )
        self.wave_btn.clicked.connect(self._start_artist_wave)
        btn_row.addWidget(self.wave_btn)

        self.download_all_btn = QPushButton(" Скачать все треки")
        self.download_all_btn.setObjectName("ArtistDownloadAllBtn")
        self.download_all_btn.setFixedHeight(36)
        self.download_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.download_all_btn.setIcon(create_svg_icon(SVG_DOWNLOAD, "#E4E4E7", "#FFFFFF", 14))
        self.download_all_btn.setIconSize(QSize(14, 14))
        self.download_all_btn.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.12); "
            "border-radius: 18px; color: #F4F4F5; font-size: 12px; font-weight: 600; padding: 0 16px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.14); }"
        )
        self.download_all_btn.clicked.connect(self._download_all_artist_tracks)
        btn_row.addWidget(self.download_all_btn)
        btn_row.addStretch()
        info_col.addLayout(btn_row)
        info_col.addStretch()
        hero_row.addLayout(info_col, 1)
        h_lay.addLayout(hero_row)
        root.addWidget(self.header_frame)

        # Секция «Популярные треки»
        tracks_wrap = QVBoxLayout()
        tracks_wrap.setContentsMargins(24, 0, 24, 0)
        tracks_wrap.setSpacing(10)

        tr_hdr_row = QHBoxLayout()
        self.tracks_hdr_lbl = QLabel("Популярные треки")
        self.tracks_hdr_lbl.setStyleSheet("color: #F4F4F5; font-size: 16px; font-weight: 700; background: transparent;")
        tr_hdr_row.addWidget(self.tracks_hdr_lbl)
        self.reset_album_btn = QPushButton("← Все треки артиста")
        self.reset_album_btn.setVisible(False)
        self.reset_album_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_album_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #8B5CF6; font-size: 12px; font-weight: 600; }"
            "QPushButton:hover { color: #A78BFA; }"
        )
        self.reset_album_btn.clicked.connect(self._restore_all_tracks)
        tr_hdr_row.addWidget(self.reset_album_btn)
        tr_hdr_row.addStretch()
        tracks_wrap.addLayout(tr_hdr_row)

        self.tracks_card = QFrame()
        self.tracks_card.setObjectName("ArtistPopularTracksCard")
        self.tracks_card.setStyleSheet(
            "QFrame#ArtistPopularTracksCard { background: #0B0B0E; border: 1px solid #18181D; border-radius: 14px; }"
        )
        self.tracks_lay = QVBoxLayout(self.tracks_card)
        self.tracks_lay.setContentsMargins(0, 4, 0, 4)
        self.tracks_lay.setSpacing(0)
        tracks_wrap.addWidget(self.tracks_card)
        root.addLayout(tracks_wrap)

        # Секция «Альбомы и релизы»
        self.albums_section = QWidget()
        alb_wrap = QVBoxLayout(self.albums_section)
        alb_wrap.setContentsMargins(24, 0, 24, 0)
        alb_wrap.setSpacing(10)

        alb_hdr = QLabel("Альбомы и релизы")
        alb_hdr.setStyleSheet("color: #F4F4F5; font-size: 16px; font-weight: 700; background: transparent;")
        alb_wrap.addWidget(alb_hdr)

        self.albums_scroll = SmoothScrollArea()
        self.albums_scroll.setFixedHeight(204)
        self.albums_scroll.setWidgetResizable(True)
        self.albums_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.albums_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.albums_host = QWidget()
        self.albums_host.setStyleSheet("background: transparent;")
        self.albums_lay = QHBoxLayout(self.albums_host)
        self.albums_lay.setContentsMargins(0, 0, 0, 4)
        self.albums_lay.setSpacing(12)
        self.albums_lay.addStretch()
        self.albums_scroll.setWidget(self.albums_host)
        alb_wrap.addWidget(self.albums_scroll)
        root.addWidget(self.albums_section)
        root.addStretch()

    def _apply_header_gradient(self, primary: QColor) -> None:
        self.header_frame.setStyleSheet(
            f"QFrame#ArtistProfileHeader {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, "
            f"stop:0 rgba({primary.red()},{primary.green()},{primary.blue()},0.38), stop:1 #000000); border: none; }}"
        )

    def load_artist(self, artist_name: str) -> None:
        clean = str(artist_name or "").strip()
        if not clean:
            return
        self._artist_name = clean
        self.name_lbl.setText(clean)
        self.status_lbl.setText("Загружаю дискографию...")
        self.avatar_lbl.setPixmap(_make_rounded_cover_pixmap(None, 132, 66))
        self._apply_header_gradient(QColor("#6D28D9"))
        self._render_tracks([])
        self._render_albums([])
        if self.artist_service is not None:
            self._active_gen = self.artist_service.load_artist(clean)

    def _on_catalog_loaded(self, gen_id: int, data: dict) -> None:
        if gen_id != self._active_gen:
            return
        self.name_lbl.setText(str(data.get("name") or self._artist_name))
        self._all_tracks = list(data.get("tracks") or [])
        self._displayed_tracks = list(self._all_tracks)
        albums = list(data.get("albums") or [])

        photo_url = str(data.get("photo_url") or "")
        if photo_url:
            self._cover_cache.bind_label(photo_url, self.avatar_lbl, 132, 66)
            # Подтягиваем палитру под фото артиста для градиента шапки
            def _on_av_ready(_u: str, raw: bytes) -> None:
                if raw:
                    pm = QPixmap()
                    if pm.loadFromData(raw):
                        prim, _sec, _mono = extract_cover_palette(pm)
                        self._apply_header_gradient(prim)
            self._cover_cache.cover_loaded.connect(lambda u, r: _on_av_ready(u, r) if u == photo_url else None)

        self.status_lbl.setText(f"Треков: {len(self._all_tracks)} · Релизов: {len(albums)}")
        self.tracks_hdr_lbl.setText("Популярные треки")
        self.reset_album_btn.setVisible(False)
        self._render_tracks(self._displayed_tracks)
        self._render_albums(albums)

    def _render_tracks(self, tracks: List[TrackMeta]) -> None:
        self._row_dl_buttons.clear()
        while self.tracks_lay.count():
            it = self.tracks_lay.takeAt(0)
            if it and it.widget():
                it.widget().deleteLater()
        if not tracks:
            lbl = QLabel("Треки загружаются или не найдены...")
            lbl.setStyleSheet("color: #71717A; font-size: 12px; padding: 14px; background: transparent;")
            self.tracks_lay.addWidget(lbl)
            self._sync_artist_download_all_btn()
            return
        dm = getattr(self.ctrl, "download_manager", None)
        for idx, meta in enumerate(tracks):
            row = _ArtistTrackRow(idx, meta, self._cover_cache, self.tracks_card, download_manager=dm)
            row.play_requested.connect(self._play_at_index)
            row.like_requested.connect(self._on_row_like_requested)
            self._row_dl_buttons.setdefault(meta.id, []).append(row.download_btn)
            self.tracks_lay.addWidget(row)
        self._sync_artist_download_all_btn()

    def _on_row_like_requested(self, meta: TrackMeta) -> None:
        if hasattr(self.ctrl, "like_track_meta"):
            self.ctrl.like_track_meta(meta, liked=bool(meta.liked))

    def _sync_artist_dl_btn(self, track_id: str, _extra: str = "") -> None:
        for btn in self._row_dl_buttons.get(str(track_id or ""), ()):
            try:
                btn.sync_state()
            except RuntimeError:
                pass
        self._sync_artist_download_all_btn()

    def _on_artist_batch_progress(self, batch_id: str, done: int, total: int) -> None:
        if not batch_id or batch_id != self._active_dl_batch_id:
            return
        if total > 0 and done < total:
            self.download_all_btn.setText(f" Скачивание {done}/{total}...")
            self.download_all_btn.setIcon(create_svg_icon(_SVG_DOWNLOADING_ARROW, "#A78BFA", "#FFFFFF", 14))
            self.download_all_btn.setStyleSheet(
                "QPushButton { background: rgba(139,92,246,0.16); border: 1px solid rgba(139,92,246,0.4); "
                "border-radius: 18px; color: #DDD6FE; font-size: 12px; font-weight: 600; padding: 0 16px; }"
            )
        else:
            self._active_dl_batch_id = ""
            self._sync_artist_download_all_btn()

    def _sync_artist_download_all_btn(self) -> None:
        if not hasattr(self, "download_all_btn") or self._active_dl_batch_id:
            return
        tracks = self._displayed_tracks or self._all_tracks
        dm = getattr(self.ctrl, "download_manager", None)
        if dm is not None and tracks:
            done, total = dm.count_downloaded(tracks)
            if total > 0 and done >= total:
                self.download_all_btn.setText(" Скачано")
                self.download_all_btn.setIcon(create_svg_icon(SVG_CHECK, "#10B981", "#34D399", 14))
                self.download_all_btn.setStyleSheet(
                    "QPushButton { background: rgba(16,185,129,0.12); border: 1px solid rgba(16,185,129,0.32); "
                    "border-radius: 18px; color: #10B981; font-size: 12px; font-weight: 600; padding: 0 16px; }"
                    "QPushButton:hover { background: rgba(16,185,129,0.20); }"
                )
                return
        self.download_all_btn.setText(" Скачать все треки")
        self.download_all_btn.setIcon(create_svg_icon(SVG_DOWNLOAD, "#E4E4E7", "#FFFFFF", 14))
        self.download_all_btn.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.12); "
            "border-radius: 18px; color: #F4F4F5; font-size: 12px; font-weight: 600; padding: 0 16px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.14); }"
        )

    def _download_all_artist_tracks(self) -> None:
        tracks = self._displayed_tracks or self._all_tracks
        dm = getattr(self.ctrl, "download_manager", None)
        if not tracks or dm is None:
            return
        bid, queued, total = dm.enqueue_tracks(tracks, source_type="artist")
        if queued > 0:
            self._active_dl_batch_id = bid
            done_now = max(0, total - queued)
            self.download_all_btn.setText(f" Скачивание {done_now}/{total}...")
            self.status_lbl.setText(f"В очереди оффлайн-загрузки: {queued} из {total}")
        else:
            self._sync_artist_download_all_btn()
            self.status_lbl.setText("Все треки артиста уже скачаны.")

    def _render_albums(self, albums: List[Any]) -> None:
        while self.albums_lay.count() > 1:
            it = self.albums_lay.takeAt(0)
            if it and it.widget():
                it.widget().deleteLater()
        self.albums_section.setVisible(bool(albums))
        for al in albums:
            card = QPushButton()
            card.setFixedSize(148, 192)
            card.setCursor(Qt.CursorShape.PointingHandCursor)
            card.setStyleSheet(
                "QPushButton { background: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; text-align: left; }"
                "QPushButton:hover { background: #121217; border-color: #272730; }"
            )
            cl = QVBoxLayout(card)
            cl.setContentsMargins(6, 6, 6, 8)
            cl.setSpacing(6)
            cov = QLabel()
            cov.setFixedSize(136, 136)
            cov.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self._cover_cache.bind_label(getattr(al, "cover_url", ""), cov, 136, 8)
            cl.addWidget(cov)
            tl = QLabel(getattr(al, "title", ""))
            tl.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 600; background: transparent;")
            tl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            cl.addWidget(tl)
            yl = QLabel(str(getattr(al, "year", "") or "Релиз"))
            yl.setStyleSheet("color: #71717A; font-size: 10px; background: transparent;")
            yl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            cl.addWidget(yl)
            aid = str(getattr(al, "id", "") or "")
            atitle = str(getattr(al, "title", "") or "Альбом")
            card.clicked.connect(lambda _c=False, a_id=aid, a_t=atitle: self._open_album(a_id, a_t))
            self.albums_lay.insertWidget(max(0, self.albums_lay.count() - 1), card)

    def _open_album(self, album_id: str, album_title: str) -> None:
        if not album_id or self.artist_service is None:
            return
        self.tracks_hdr_lbl.setText(f"Альбом: {album_title}")
        self.reset_album_btn.setVisible(True)
        self._render_tracks([])
        self._active_gen = self.artist_service.load_album_tracks(album_id)

    def _on_album_tracks_loaded(self, gen_id: int, _album_id: str, tracks: list) -> None:
        if gen_id != self._active_gen:
            return
        self._displayed_tracks = list(tracks or [])
        self._render_tracks(self._displayed_tracks)

    def _restore_all_tracks(self) -> None:
        self.tracks_hdr_lbl.setText("Популярные треки")
        self.reset_album_btn.setVisible(False)
        self._displayed_tracks = list(self._all_tracks)
        self._render_tracks(self._displayed_tracks)

    def _play_at_index(self, idx: int) -> None:
        if self._displayed_tracks and 0 <= idx < len(self._displayed_tracks):
            self.ctrl.play_yandex_queue(list(self._displayed_tracks), start_index=idx)

    def _start_artist_wave(self) -> None:
        if self._all_tracks:
            self.ctrl.play_yandex_queue(list(self._all_tracks), start_index=0)
            self.toast_requested.emit("Волна по артисту", f"Запущен поток треков {self._artist_name}.", SVG_SPARKLES)
        else:
            ws = WaveSettings(diversity="discover")
            self.ctrl.start_wave(ws)
