"""Вкладка «Коллекция»: сетка плейлистов, строки треков и управление медиатекой."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import (
    Any,
    Dict,
    List,
    Optional,
    Tuple,
)

from PySide6.QtCore import (
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPixmap,
)
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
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
    SVG_REFRESH,
    SVG_TRASH,
    create_svg_icon,
    svg_to_pixmap,
)
from yandex_music_service import PlaylistMeta, TrackMeta

from .common import (
    ClickableArtistLabel,
    CreatePlaylistDialog,
    _CollectionCoverCache,
    _SVG_DOWNLOADING_ARROW,
    _TrackDownloadButton,
    _fmt_ms,
    _make_rounded_cover_pixmap,
    confirm_delete_playlist_dialog,
    show_add_to_playlist_menu,
)


class _PlaylistGridCard(QFrame):
    """Карточка плейлиста 130x130px с обложкой, названием и счётчиком треков."""

    clicked = Signal(str)

    def __init__(
        self,
        key: str,
        title: str,
        subtitle: str,
        cover_url: str,
        cover_cache: _CollectionCoverCache,
        is_likes: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.key = key
        self.setObjectName("CollectionPlaylistCard")
        self.setFixedWidth(144)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._selected = False
        self._update_style()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(7, 7, 7, 8)
        lay.setSpacing(6)

        self.cover_lbl = QLabel()
        self.cover_lbl.setFixedSize(130, 130)
        self.cover_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        if is_likes and not cover_url:
            pm = QPixmap(130, 130)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(0, 0, 130, 130), 10.0, 10.0)
            p.setClipPath(clip)
            grad = QLinearGradient(0, 0, 130, 130)
            grad.setColorAt(0.0, QColor("#7C3AED"))
            grad.setColorAt(0.55, QColor("#EC4899"))
            grad.setColorAt(1.0, QColor("#F43F5E"))
            p.fillRect(0, 0, 130, 130, grad)
            heart_pm = svg_to_pixmap(SVG_HEART_FILLED, "#FFFFFF", 42)
            p.drawPixmap(44, 44, heart_pm)
            p.end()
            self.cover_lbl.setPixmap(pm)
        else:
            cover_cache.bind_label(cover_url, self.cover_lbl, 130, 10)
        lay.addWidget(self.cover_lbl)

        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 700; background: transparent;")
        t_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(t_lbl)

        s_lbl = QLabel(subtitle)
        s_lbl.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        s_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(s_lbl)

    def set_selected(self, sel: bool) -> None:
        self._selected = bool(sel)
        self._update_style()

    def _update_style(self) -> None:
        if self._selected:
            self.setStyleSheet(
                "#CollectionPlaylistCard { background: #14141A; border: 1px solid #8B5CF6; border-radius: 12px; }"
            )
        else:
            self.setStyleSheet(
                "#CollectionPlaylistCard { background: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; }"
                "#CollectionPlaylistCard:hover { background: #121217; border-color: #272730; }"
            )

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.key)
        super().mouseReleaseEvent(event)


class _CollectionTrackRowWidget(QWidget):
    """Строка трека 54px с квадратной обложкой 40x40px, лайком, загрузкой и длительностью."""

    like_toggled = Signal(object)
    artist_clicked = Signal(str)

    def __init__(
        self,
        meta: TrackMeta,
        cover_cache: _CollectionCoverCache,
        parent: Optional[QWidget] = None,
        download_manager: Optional[Any] = None,
    ) -> None:
        super().__init__(parent)
        self.meta = meta
        self.setFixedHeight(54)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 7, 12, 7)
        lay.setSpacing(10)

        self.cover_lbl = QLabel()
        self.cover_lbl.setFixedSize(40, 40)
        cover_cache.bind_label(meta.cover_url, self.cover_lbl, 40, 6)
        lay.addWidget(self.cover_lbl)

        txt_col = QVBoxLayout()
        txt_col.setContentsMargins(0, 0, 0, 0)
        txt_col.setSpacing(2)
        t_lbl = QLabel(meta.title or "Без названия")
        t_lbl.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 700; background: transparent;")
        txt_col.addWidget(t_lbl)
        self.artist_lbl = ClickableArtistLabel(meta.artist_str or "Неизвестный исполнитель", base_color="#71717A", hover_color="#FFFFFF")
        self.artist_lbl.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        self.artist_lbl.artist_clicked.connect(self.artist_clicked.emit)
        txt_col.addWidget(self.artist_lbl)
        lay.addLayout(txt_col, 1)

        self.like_btn = QPushButton()
        self.like_btn.setFixedSize(28, 28)
        self.like_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.like_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 14px; }"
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
        self.add_pl_btn.setObjectName("CollectionRowAddPlaylistBtn")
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

        dur_lbl = QLabel(_fmt_ms(meta.duration_ms) if meta.duration_ms else "—:—")
        dur_lbl.setFixedWidth(44)
        dur_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        dur_lbl.setStyleSheet("color: #71717A; font-family: 'JetBrains Mono', monospace; font-size: 11px; background: transparent;")
        lay.addWidget(dur_lbl)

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
        self.like_toggled.emit(self.meta)


class CollectionTabWidget(QWidget):
    """Раздел «Коллекция»: сетка карточек 130x130px и список треков с обложками 40x40px."""

    settings_requested = Signal()
    playlists_changed = Signal()
    artist_clicked = Signal(str)

    def __init__(self, controller: Any, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("CollectionPage")
        self.ctrl = controller
        self._liked_tracks: List[TrackMeta] = []
        self._playlists: List[PlaylistMeta] = []
        self._playlist_tracks: Dict[str, List[TrackMeta]] = {}
        self._active_playlist_key: str = "__likes__"
        self._bound_ym: Any = None
        self._cards: Dict[str, _PlaylistGridCard] = {}
        self._cover_cache = _CollectionCoverCache(self)
        self._cover_cache.cover_loaded.connect(self._cover_cache._on_cover_ready)
        self._collection_ui_dirty = False
        self._active_dl_batch_id: str = ""
        self._active_dl_batch_key: str = ""
        self._bound_dm: Any = None
        self._build_ui()
        self._bind_download_manager(getattr(self.ctrl, "download_manager", None))
        self.bind_ym_service(getattr(self.ctrl, "ym_service", None))
        self._load_collection_cache(render_now=False)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if getattr(self, "_collection_ui_dirty", False):
            self._collection_ui_dirty = False
            self._rebuild_cards_grid()
            self._select_playlist_key(self._active_playlist_key or "__likes__")

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 14)
        root.setSpacing(12)

        top = QHBoxLayout()
        hdr = QLabel("Коллекция")
        hdr.setStyleSheet("font-size: 20px; font-weight: 700; color: #F4F4F5; background: transparent;")
        top.addWidget(hdr)
        top.addStretch()

        self.create_pl_btn = QPushButton(" Создать плейлист")
        self.create_pl_btn.setObjectName("CollectionCreatePlaylistBtn")
        self.create_pl_btn.setProperty("class", "noira-primary-btn")
        self.create_pl_btn.setIcon(create_svg_icon(SVG_PLUS, "#FFFFFF", "#FFFFFF", 13))
        self.create_pl_btn.setIconSize(QSize(13, 13))
        self.create_pl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.create_pl_btn.clicked.connect(self.open_create_playlist_dialog)
        top.addWidget(self.create_pl_btn)

        self.refresh_btn = QPushButton(" Обновить")
        self.refresh_btn.setObjectName("CollectionRefreshBtn")
        self.refresh_btn.setProperty("class", "noira-secondary-btn")
        self.refresh_btn.setIcon(create_svg_icon(SVG_REFRESH, "#E4E4E7", "#FFFFFF", 13))
        self.refresh_btn.setIconSize(QSize(13, 13))
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh_collection)
        top.addWidget(self.refresh_btn)
        root.addLayout(top)

        self.auth_banner = QFrame()
        self.auth_banner.setObjectName("CollectionAuthBanner")
        self.auth_banner.setProperty("class", "noira-banner")
        b_lay = QHBoxLayout(self.auth_banner)
        b_lay.setContentsMargins(14, 10, 14, 10)
        b_lay.setSpacing(10)
        b_lbl = QLabel("Подключите аккаунт Яндекс.Музыки в разделе «Настройки», чтобы загрузить лайки и плейлисты.")
        b_lbl.setWordWrap(True)
        b_lbl.setStyleSheet("color: #FDE68A; font-size: 12px; font-weight: 600;")
        b_lay.addWidget(b_lbl, 1)

        self.go_settings_btn = QPushButton("Настройки →")
        self.go_settings_btn.setObjectName("CollectionGoSettingsBtn")
        self.go_settings_btn.setProperty("class", "noira-primary-btn")
        self.go_settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.go_settings_btn.clicked.connect(self.settings_requested.emit)
        b_lay.addWidget(self.go_settings_btn)
        root.addWidget(self.auth_banner)

        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet("color: #71717A; font-size: 12px; background: transparent;")
        root.addWidget(self.status_lbl)

        # Основной сплит: слева сетка карточек плейлистов (130x130px), справа шапка (150x150px) и треки (54px)
        split = QHBoxLayout()
        split.setSpacing(16)

        self.cards_scroll = SmoothScrollArea()
        self.cards_scroll.setFixedWidth(322)
        self.cards_scroll.setWidgetResizable(True)
        self.cards_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.cards_scroll.setStyleSheet("background: transparent; border: none;")

        self.cards_host = QWidget()
        self.cards_host.setStyleSheet("background: transparent;")
        from PySide6.QtWidgets import QGridLayout
        self.cards_grid = QGridLayout(self.cards_host)
        self.cards_grid.setContentsMargins(0, 0, 4, 8)
        self.cards_grid.setSpacing(10)
        self.cards_scroll.setWidget(self.cards_host)
        split.addWidget(self.cards_scroll)

        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(12)

        # Шапка выбранного плейлиста (150x150px обложка + название + счётчик + Слушать #8B5CF6)
        self.detail_header = QFrame()
        self.detail_header.setObjectName("CollectionDetailHeader")
        self.detail_header.setStyleSheet(
            "#CollectionDetailHeader { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 14px; }"
        )
        dh_lay = QHBoxLayout(self.detail_header)
        dh_lay.setContentsMargins(16, 16, 16, 16)
        dh_lay.setSpacing(18)

        self.detail_cover_lbl = QLabel()
        self.detail_cover_lbl.setFixedSize(150, 150)
        self.detail_cover_lbl.setPixmap(_make_rounded_cover_pixmap(None, 150, 10))
        dh_lay.addWidget(self.detail_cover_lbl)

        dh_meta = QVBoxLayout()
        dh_meta.setSpacing(6)
        dh_meta.addStretch()
        tag = QLabel("ПЛЕЙЛИСТ")
        tag.setStyleSheet("color: #71717A; font-size: 10px; font-weight: 700; letter-spacing: 0.8px; background: transparent;")
        dh_meta.addWidget(tag)

        self.detail_title_lbl = QLabel("Мне нравится")
        self.detail_title_lbl.setStyleSheet("color: #F4F4F5; font-size: 22px; font-weight: 800; background: transparent;")
        dh_meta.addWidget(self.detail_title_lbl)

        self.detail_count_lbl = QLabel("0 треков")
        self.detail_count_lbl.setStyleSheet("color: #A1A1AA; font-size: 12px; background: transparent;")
        dh_meta.addWidget(self.detail_count_lbl)

        dh_meta.addSpacing(6)
        btn_row_hdr = QHBoxLayout()
        btn_row_hdr.setSpacing(10)
        self.detail_play_btn = QPushButton(" Слушать")
        self.detail_play_btn.setObjectName("CollectionListenBtn")
        self.detail_play_btn.setFixedSize(124, 36)
        self.detail_play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.detail_play_btn.setIcon(create_svg_icon(SVG_PLAY, "#FFFFFF", "#FFFFFF", 14))
        self.detail_play_btn.setIconSize(QSize(14, 14))
        self.detail_play_btn.setStyleSheet(
            "#CollectionListenBtn { background-color: #8B5CF6; border: none; border-radius: 18px; "
            "color: #FFFFFF; font-size: 13px; font-weight: 700; }"
            "#CollectionListenBtn:hover { background-color: #7C3AED; }"
        )
        self.detail_play_btn.clicked.connect(self._play_active_playlist)
        btn_row_hdr.addWidget(self.detail_play_btn)

        self.detail_download_btn = QPushButton(" Скачать всё")
        self.detail_download_btn.setObjectName("CollectionDownloadAllBtn")
        self.detail_download_btn.setFixedHeight(36)
        self.detail_download_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.detail_download_btn.setIcon(create_svg_icon(SVG_DOWNLOAD, "#E4E4E7", "#FFFFFF", 14))
        self.detail_download_btn.setIconSize(QSize(14, 14))
        self.detail_download_btn.setStyleSheet(
            "#CollectionDownloadAllBtn { background: rgba(255,255,255,0.06); border: 1px solid #22222A; "
            "border-radius: 18px; color: #E4E4E7; font-size: 12px; font-weight: 600; padding: 0 14px; }"
            "#CollectionDownloadAllBtn:hover { background: rgba(255,255,255,0.12); color: #FFFFFF; }"
        )
        self.detail_download_btn.clicked.connect(self._download_active_playlist)
        btn_row_hdr.addWidget(self.detail_download_btn)

        self.detail_delete_btn = QPushButton(" Удалить")
        self.detail_delete_btn.setObjectName("CollectionDeletePlaylistBtn")
        self.detail_delete_btn.setFixedHeight(36)
        self.detail_delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.detail_delete_btn.setIcon(create_svg_icon(SVG_TRASH, "#EF4444", "#F87171", 13))
        self.detail_delete_btn.setIconSize(QSize(13, 13))
        self.detail_delete_btn.setStyleSheet(
            "#CollectionDeletePlaylistBtn { background: rgba(239, 68, 68, 0.12); border: 1px solid rgba(239, 68, 68, 0.25); "
            "border-radius: 18px; color: #EF4444; font-size: 12px; font-weight: 600; padding: 0 14px; }"
            "#CollectionDeletePlaylistBtn:hover { background: rgba(239, 68, 68, 0.22); }"
        )
        self.detail_delete_btn.setVisible(False)
        self.detail_delete_btn.clicked.connect(self._delete_active_user_playlist)
        btn_row_hdr.addWidget(self.detail_delete_btn)
        btn_row_hdr.addStretch()
        dh_meta.addLayout(btn_row_hdr)
        dh_meta.addStretch()
        dh_lay.addLayout(dh_meta, 1)
        right_col.addWidget(self.detail_header)

        # Список треков (QListWidget с itemWidget высотой 54px, объект совместимости LikesListWidget)
        self.likes_list = QListWidget()
        self.likes_list.setObjectName("LikesListWidget")
        self.likes_list.setStyleSheet("""
            #LikesListWidget {
                background-color: #0B0B0E;
                border: 1px solid #18181D;
                border-radius: 12px;
                outline: none;
                padding: 4px 0px;
            }
            #LikesListWidget::item {
                background: transparent;
                border-bottom: 1px solid #141419;
            }
            #LikesListWidget::item:hover {
                background-color: #121217;
            }
            #LikesListWidget::item:selected {
                background-color: #18181E;
            }
        """)
        self.likes_list.itemDoubleClicked.connect(self._on_track_double_clicked)
        self.playlist_tracks_list = self.likes_list
        right_col.addWidget(self.likes_list, 1)

        split.addLayout(right_col, 1)
        root.addLayout(split, 1)

        self._update_auth_banner()

    def bind_ym_service(self, ym_service: Any) -> None:
        if self._bound_ym is ym_service:
            self._update_auth_banner()
            return
        self._unbind_ym_service()
        self._bound_ym = ym_service
        self._cover_cache.bind_ym_service(ym_service)
        if ym_service is not None:
            for sig_name, slot in (
                ("collection_loaded", self._on_collection_loaded),
                ("playlist_tracks_loaded", self._on_playlist_tracks_loaded),
                ("auth_validated", self._on_auth_validated),
            ):
                sig = getattr(ym_service, sig_name, None)
                if sig is not None:
                    sig.connect(slot)
        self._update_auth_banner()

    def _unbind_ym_service(self) -> None:
        if self._bound_ym is None:
            return
        for sig_name, slot in (
            ("collection_loaded", self._on_collection_loaded),
            ("playlist_tracks_loaded", self._on_playlist_tracks_loaded),
            ("auth_validated", self._on_auth_validated),
        ):
            sig = getattr(self._bound_ym, sig_name, None)
            if sig is not None:
                try:
                    sig.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        self._bound_ym = None

    def _update_auth_banner(self) -> None:
        has_tok = bool(self._bound_ym is not None and self._bound_ym.has_token())
        self.auth_banner.setVisible(not has_tok)
        self.refresh_btn.setEnabled(has_tok)

    def refresh_collection(self) -> None:
        self._update_auth_banner()
        if self._bound_ym is None or not self._bound_ym.has_token():
            return
        self.status_lbl.setText("Загружаю коллекцию Яндекс.Музыки...")
        self._bound_ym.fetch_collection_async()

    def _on_auth_validated(self, ok: bool, _msg: str, _info: dict) -> None:
        self._update_auth_banner()
        if ok and not self._liked_tracks and not self._playlists:
            self.refresh_collection()

    @staticmethod
    def _collection_cache_path() -> Path:
        return Path(__file__).resolve().parent.parent / "data" / "music_cache" / "collection_cache.json"

    def _bind_download_manager(self, dm: Any) -> None:
        if self._bound_dm is dm:
            return
        if self._bound_dm is not None:
            for sig_name, slot in (
                ("download_started", self._on_dl_row_changed),
                ("download_finished", self._on_dl_row_finished),
                ("download_failed", self._on_dl_row_finished),
                ("batch_progress", self._on_dl_batch_progress),
                ("library_changed", self._sync_detail_download_btn),
            ):
                sig = getattr(self._bound_dm, sig_name, None)
                if sig is not None:
                    try:
                        sig.disconnect(slot)
                    except (RuntimeError, TypeError):
                        pass
        self._bound_dm = dm
        if dm is not None:
            for sig_name, slot in (
                ("download_started", self._on_dl_row_changed),
                ("download_finished", self._on_dl_row_finished),
                ("download_failed", self._on_dl_row_finished),
                ("batch_progress", self._on_dl_batch_progress),
                ("library_changed", self._sync_detail_download_btn),
            ):
                sig = getattr(dm, sig_name, None)
                if sig is not None:
                    try:
                        sig.connect(slot)
                    except Exception:
                        pass

    def _on_dl_row_changed(self, track_id: str) -> None:
        self._sync_visible_row_dl_btn(track_id)

    def _on_dl_row_finished(self, track_id: str, _extra: str = "") -> None:
        self._sync_visible_row_dl_btn(track_id)
        self._sync_detail_download_btn()

    def _sync_visible_row_dl_btn(self, track_id: str) -> None:
        if not track_id or not hasattr(self, "likes_list"):
            return
        for i in range(self.likes_list.count()):
            it = self.likes_list.item(i)
            if it is None or str(it.data(Qt.ItemDataRole.UserRole) or "") != track_id:
                continue
            w = self.likes_list.itemWidget(it)
            if w is not None and hasattr(w, "download_btn"):
                w.download_btn.sync_state()

    def _on_dl_batch_progress(self, batch_id: str, done: int, total: int) -> None:
        if not batch_id or batch_id != self._active_dl_batch_id:
            return
        if total > 0 and done < total:
            self.detail_download_btn.setText(f" Скачивание {done}/{total}...")
            self.detail_download_btn.setIcon(create_svg_icon(_SVG_DOWNLOADING_ARROW, "#A78BFA", "#FFFFFF", 14))
            self.detail_download_btn.setStyleSheet(
                "#CollectionDownloadAllBtn { background: rgba(139,92,246,0.16); border: 1px solid rgba(139,92,246,0.4); "
                "border-radius: 18px; color: #DDD6FE; font-size: 12px; font-weight: 600; padding: 0 14px; }"
            )
        else:
            self._active_dl_batch_id = ""
            self._sync_detail_download_btn()

    def _sync_detail_download_btn(self) -> None:
        if not hasattr(self, "detail_download_btn"):
            return
        if self._active_dl_batch_id and self._active_dl_batch_key == self._active_playlist_key:
            return
        tracks = self._active_tracks()
        dm = getattr(self.ctrl, "download_manager", None)
        if dm is not None and tracks:
            done, total = dm.count_downloaded(tracks)
            if total > 0 and done >= total:
                self.detail_download_btn.setText(" Скачано")
                self.detail_download_btn.setIcon(create_svg_icon(SVG_CHECK, "#10B981", "#34D399", 14))
                self.detail_download_btn.setStyleSheet(
                    "#CollectionDownloadAllBtn { background: rgba(16,185,129,0.12); border: 1px solid rgba(16,185,129,0.32); "
                    "border-radius: 18px; color: #10B981; font-size: 12px; font-weight: 600; padding: 0 14px; }"
                    "#CollectionDownloadAllBtn:hover { background: rgba(16,185,129,0.20); }"
                )
                return
        lbl = " Скачать всё" if self._active_playlist_key == "__likes__" else " Скачать плейлист"
        self.detail_download_btn.setText(lbl)
        self.detail_download_btn.setIcon(create_svg_icon(SVG_DOWNLOAD, "#E4E4E7", "#FFFFFF", 14))
        self.detail_download_btn.setStyleSheet(
            "#CollectionDownloadAllBtn { background: rgba(255,255,255,0.06); border: 1px solid #22222A; "
            "border-radius: 18px; color: #E4E4E7; font-size: 12px; font-weight: 600; padding: 0 14px; }"
            "#CollectionDownloadAllBtn:hover { background: rgba(255,255,255,0.12); color: #FFFFFF; }"
        )

    def _save_offline_playlist_snapshot(self, key: str, title: str, cover_url: str, tracks: List[TrackMeta]) -> None:
        te = getattr(self.ctrl, "taste_engine", None)
        if te is None or not hasattr(te, "save_offline_playlist"):
            return
        try:
            from dataclasses import asdict as _dc_asdict
            te.save_offline_playlist(
                playlist_key=key,
                title=title,
                cover_url=cover_url,
                tracks=[_dc_asdict(t) for t in tracks if t is not None and getattr(t, "id", "")],
            )
        except Exception:
            pass

    def _load_offline_playlist_snapshot(self, key: str) -> List[TrackMeta]:
        te = getattr(self.ctrl, "taste_engine", None)
        if te is None or not hasattr(te, "get_offline_playlist"):
            return []
        try:
            snap = te.get_offline_playlist(key)
            if not snap:
                return []
            from dataclasses import fields as _dc_fields
            t_fields = {f.name for f in _dc_fields(TrackMeta)}
            dm = getattr(self.ctrl, "download_manager", None)
            out: List[TrackMeta] = []
            for d in snap.get("tracks") or []:
                if not isinstance(d, dict) or not d.get("id"):
                    continue
                m = TrackMeta(**{k: v for k, v in d.items() if k in t_fields})
                if dm is not None:
                    cp = dm.get_local_cover_path(m.id)
                    if cp is not None:
                        m.cover_url = str(cp)
                out.append(m)
            return out
        except Exception:
            return []

    def _download_active_playlist(self) -> None:
        tracks = self._active_tracks()
        dm = getattr(self.ctrl, "download_manager", None)
        if not tracks or dm is None:
            return
        title = self.detail_title_lbl.text() or "Плейлист"
        cov = tracks[0].cover_url if tracks else ""
        self._save_offline_playlist_snapshot(self._active_playlist_key, title, cov, tracks)
        bid, queued, total = dm.enqueue_tracks(tracks, source_type="playlist")
        if queued > 0:
            self._active_dl_batch_id = bid
            self._active_dl_batch_key = self._active_playlist_key
            done_now = max(0, total - queued)
            self.detail_download_btn.setText(f" Скачивание {done_now}/{total}...")
            self.status_lbl.setText(f"В очереди оффлайн-загрузки: {queued} из {total}")
        else:
            self._sync_detail_download_btn()
            self.status_lbl.setText("Все треки плейлиста уже скачаны.")

    def _load_collection_cache(self, *, render_now: bool = True) -> None:
        try:
            cp = self._collection_cache_path()
            if cp.exists():
                raw = json.loads(cp.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    from dataclasses import fields as _dc_fields
                    t_fields = {f.name for f in _dc_fields(TrackMeta)}
                    p_fields = {f.name for f in _dc_fields(PlaylistMeta)}
                    liked = [TrackMeta(**{k: v for k, v in d.items() if k in t_fields}) for d in (raw.get("liked_tracks") or []) if isinstance(d, dict) and d.get("id")]
                    pls = [PlaylistMeta(**{k: v for k, v in d.items() if k in p_fields}) for d in (raw.get("playlists") or []) if isinstance(d, dict) and d.get("title")]
                    if liked or pls:
                        self._liked_tracks = liked
                        self._playlists = pls
                        self.status_lbl.setText(f"Кэш: {len(liked)} любимых, {len(pls)} плейлистов")
                        if render_now:
                            self._collection_ui_dirty = False
                            self._rebuild_cards_grid()
                            self._select_playlist_key("__likes__")
                        else:
                            # Не строим 180+ виджетов и не качаем обложки до реального открытия «Коллекции».
                            self._collection_ui_dirty = True
                        return
            snap_likes = self._load_offline_playlist_snapshot("__likes__")
            if snap_likes:
                self._liked_tracks = snap_likes
                self.status_lbl.setText(f"Оффлайн-снимок: {len(snap_likes)} любимых треков")
                if render_now:
                    self._collection_ui_dirty = False
                    self._rebuild_cards_grid()
                    self._select_playlist_key("__likes__")
                else:
                    self._collection_ui_dirty = True
        except Exception:
            pass

    def _save_collection_cache(self) -> None:
        try:
            from dataclasses import asdict as _dc_asdict
            cp = self._collection_cache_path()
            cp.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "liked_tracks": [_dc_asdict(t) for t in self._liked_tracks[:300]],
                "playlists": [_dc_asdict(p) for p in self._playlists[:100]],
            }
            cp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def _on_collection_loaded(
        self,
        ok: bool,
        liked_tracks: List[TrackMeta],
        playlists: List[PlaylistMeta],
        err_msg: str,
    ) -> None:
        if not ok:
            self.status_lbl.setText(err_msg or "Не удалось загрузить коллекцию.")
            return
        self._liked_tracks = list(liked_tracks or [])
        self._playlists = list(playlists or [])
        self._save_collection_cache()
        self._save_offline_playlist_snapshot(
            "__likes__",
            "Мне нравится",
            self._liked_tracks[0].cover_url if self._liked_tracks else "",
            self._liked_tracks,
        )
        self.status_lbl.setText(
            f"Загружено: {len(self._liked_tracks)} любимых треков, {len(self._playlists)} плейлистов."
        )
        if self.isVisible():
            self._collection_ui_dirty = False
            self._rebuild_cards_grid()
            self._select_playlist_key("__likes__")
        else:
            self._collection_ui_dirty = True

    def _rebuild_cards_grid(self) -> None:
        while self.cards_grid.count():
            item = self.cards_grid.takeAt(0)
            if item and item.widget():
                w = item.widget()
                w.setParent(None)
                w.deleteLater()
        self._cards.clear()

        daily_cnt = 0
        te = getattr(self.ctrl, "taste_engine", None)
        if te is not None and hasattr(te, "get_daily_count"):
            try:
                daily_cnt = int(te.get_daily_count())
            except Exception:
                daily_cnt = 0

        entries: List[Tuple[str, str, str, str, bool]] = [
            ("__likes__", "Мне нравится", f"{len(self._liked_tracks)} треков", "", True),
            ("__daily__", "Плейлист дня", f"{daily_cnt} треков сегодня", "", False),
        ]
        for pl in self._playlists:
            key = f"{pl.owner_uid}:{pl.kind}"
            entries.append((key, pl.title, f"{pl.track_count} треков", pl.cover_url, pl.is_likes))

        from playlists_store import UserPlaylistsStore
        for upl in UserPlaylistsStore().list_playlists():
            uid = str(upl.get("id") or "")
            if not uid:
                continue
            utracks = upl.get("tracks") or []
            entries.append((f"userpl:{uid}", str(upl.get("name") or "Плейлист"), f"{len(utracks)} треков", str(upl.get("cover_path") or ""), False))

        for idx, (key, title, sub, cov_url, is_likes) in enumerate(entries):
            card = _PlaylistGridCard(key, title, sub, cov_url, self._cover_cache, is_likes=is_likes, parent=self.cards_host)
            card.clicked.connect(self._select_playlist_key)
            self._cards[key] = card
            self.cards_grid.addWidget(card, idx // 2, idx % 2)
        self.cards_grid.setRowStretch((len(entries) + 1) // 2 + 1, 1)

    def open_playlist_key(self, key: str) -> None:
        """Открывает конкретный плейлист (`__likes__`, `__daily__`, `userpl:...` и т.д.)."""
        self._collection_ui_dirty = False
        self._rebuild_cards_grid()
        self._select_playlist_key(key)

    def _load_daily_track_metas(self) -> List[TrackMeta]:
        te = getattr(self.ctrl, "taste_engine", None)
        if te is None or not hasattr(te, "get_daily_tracks"):
            return []
        raw_list = te.get_daily_tracks() or []
        metas: List[TrackMeta] = []
        for idx_t, t in enumerate(raw_list):
            artist = str(t.get("artist") or "").strip()
            metas.append(
                TrackMeta(
                    id=str(t.get("id") or f"daily_{idx_t}"),
                    title=str(t.get("title") or "Без названия"),
                    artists=[artist] if artist else [],
                    artist_str=artist,
                    cover_url=str(t.get("cover_url") or ""),
                    duration_ms=int(t.get("duration_ms") or 0),
                    source_type=str(t.get("source_type") or "search"),
                    stream_entry=str(t.get("stream_entry") or ""),
                    local_path=str(t.get("local_path") or ""),
                    liked=bool(t.get("liked", False)),
                )
            )
        return metas

    def _select_playlist_key(self, key: str) -> None:
        self._active_playlist_key = key
        for k, card in self._cards.items():
            card.set_selected(k == key)

        if key == "__likes__":
            self.detail_delete_btn.setVisible(False)
            self.detail_title_lbl.setText("Мне нравится")
            self.detail_count_lbl.setText(f"{len(self._liked_tracks)} треков")
            first_cov = self._liked_tracks[0].cover_url if self._liked_tracks else ""
            if first_cov:
                self._cover_cache.bind_label(first_cov, self.detail_cover_lbl, 150, 10)
            else:
                self.detail_cover_lbl.setPixmap(_make_rounded_cover_pixmap(None, 150, 10))
            self._render_tracks(self._liked_tracks)
            return

        if key == "__daily__":
            self.detail_delete_btn.setVisible(False)
            daily_tracks = self._load_daily_track_metas()
            self._playlist_tracks["__daily__"] = daily_tracks
            self.detail_title_lbl.setText("Плейлист дня")
            self.detail_count_lbl.setText(
                f"{len(daily_tracks)} треков за сегодня" if daily_tracks else "Сегодня вы ещё не слушали треки"
            )
            first_cov = next((t.cover_url for t in daily_tracks if t.cover_url), "")
            if first_cov:
                self._cover_cache.bind_label(first_cov, self.detail_cover_lbl, 150, 10)
            else:
                self.detail_cover_lbl.setPixmap(_make_rounded_cover_pixmap(None, 150, 10))
            self._render_tracks(daily_tracks)
            return

        if key.startswith("userpl:"):
            from playlists_store import UserPlaylistsStore
            uid = key.split(":", 1)[1]
            upl = UserPlaylistsStore().get_playlist(uid)
            if upl is not None:
                self.detail_delete_btn.setVisible(True)
                self.detail_title_lbl.setText(str(upl.get("name") or "Плейлист"))
                raw_tracks = upl.get("tracks") or []
                self.detail_count_lbl.setText(f"{len(raw_tracks)} треков")
                c_path = str(upl.get("cover_path") or "")
                if c_path and Path(c_path).exists():
                    self.detail_cover_lbl.setPixmap(_make_rounded_cover_pixmap(Path(c_path).read_bytes(), 150, 10))
                else:
                    self.detail_cover_lbl.setPixmap(_make_rounded_cover_pixmap(None, 150, 10))
                metas: List[TrackMeta] = []
                for idx_t, t in enumerate(raw_tracks):
                    metas.append(
                        TrackMeta(
                            id=str(t.get("id") or f"ut_{idx_t}"),
                            title=str(t.get("title") or "Без названия"),
                            artists=[str(t.get("artist") or "")] if t.get("artist") else [],
                            artist_str=str(t.get("artist") or ""),
                            cover_url=str(t.get("cover_url") or ""),
                            duration_ms=int(t.get("duration_ms") or 0),
                            source_type=str(t.get("source_type") or "search"),
                            stream_entry=str(t.get("url") or ""),
                        )
                    )
                self._playlist_tracks[key] = metas
                self._render_tracks(metas)
            return

        self.detail_delete_btn.setVisible(False)

        pl_obj = next((p for p in self._playlists if f"{p.owner_uid}:{p.kind}" == key), None)
        if pl_obj is not None:
            self.detail_title_lbl.setText(pl_obj.title)
            self.detail_count_lbl.setText(f"{pl_obj.track_count} треков")
            self._cover_cache.bind_label(pl_obj.cover_url, self.detail_cover_lbl, 150, 10)

        if key in self._playlist_tracks:
            self._render_tracks(self._playlist_tracks[key])
            return

        snap_tracks = self._load_offline_playlist_snapshot(key)
        is_online = True
        if hasattr(self.ctrl, "_is_network_online"):
            try:
                is_online = bool(self.ctrl._is_network_online())
            except Exception:
                is_online = True
        if snap_tracks and (not is_online or self._bound_ym is None or not self._bound_ym.has_token()):
            self._playlist_tracks[key] = snap_tracks
            self.status_lbl.setText(f"Открыто из оффлайн-снимка ({len(snap_tracks)} треков)")
            self._render_tracks(snap_tracks)
            return

        self.likes_list.clear()
        self._sync_detail_download_btn()
        if self._bound_ym is not None and pl_obj is not None and is_online:
            self.status_lbl.setText("Загружаю треки плейлиста...")
            self._bound_ym.fetch_playlist_tracks_async(pl_obj.owner_uid, pl_obj.kind)
        elif snap_tracks:
            self._playlist_tracks[key] = snap_tracks
            self._render_tracks(snap_tracks)

    def _on_playlist_tracks_loaded(self, playlist_key: str, tracks: List[TrackMeta], err_msg: str) -> None:
        if err_msg:
            snap_tracks = self._load_offline_playlist_snapshot(playlist_key)
            if snap_tracks:
                self._playlist_tracks[playlist_key] = snap_tracks
                if playlist_key == self._active_playlist_key:
                    self._render_tracks(snap_tracks)
                    self.status_lbl.setText(f"Оффлайн-снимок ({len(snap_tracks)} треков)")
                return
            self.status_lbl.setText(err_msg)
            return
        tr_list = list(tracks or [])
        self._playlist_tracks[playlist_key] = tr_list
        pl_obj = next((p for p in self._playlists if f"{p.owner_uid}:{p.kind}" == playlist_key), None)
        self._save_offline_playlist_snapshot(
            playlist_key,
            pl_obj.title if pl_obj else playlist_key,
            (pl_obj.cover_url if pl_obj else (tr_list[0].cover_url if tr_list else "")),
            tr_list,
        )
        if playlist_key == self._active_playlist_key:
            self._render_tracks(tr_list)
            self.status_lbl.setText("")

    def _render_tracks(self, tracks: List[TrackMeta]) -> None:
        self.likes_list.clear()
        dm = getattr(self.ctrl, "download_manager", None)
        for tr in tracks:
            if dm is not None:
                local_cov = dm.get_local_cover_path(tr.id)
                if local_cov is not None and (not tr.cover_url or (hasattr(self.ctrl, "_is_network_online") and not self.ctrl._is_network_online())):
                    tr.cover_url = str(local_cov)
            it = QListWidgetItem()
            it.setSizeHint(QSize(0, 54))
            it.setData(Qt.ItemDataRole.UserRole, tr.id)
            row_w = _CollectionTrackRowWidget(tr, self._cover_cache, self.likes_list, download_manager=dm)
            row_w.like_toggled.connect(self._on_row_like_toggled)
            row_w.artist_clicked.connect(self.artist_clicked.emit)
            self.likes_list.addItem(it)
            self.likes_list.setItemWidget(it, row_w)
        self._sync_detail_download_btn()

    def open_create_playlist_dialog(self) -> None:
        dlg = CreatePlaylistDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        from playlists_store import UserPlaylistsStore
        store = UserPlaylistsStore()
        ok, pl, msg = store.create_playlist(
            dlg.name_edit.text().strip(),
            cover_color=dlg.selected_color,
            cover_path=dlg.selected_cover_path,
        )
        self.status_lbl.setText(msg)
        if ok and pl and self._bound_ym is not None and self._bound_ym.has_token():
            pid = str(pl.get("id") or "")
            pname = str(pl.get("name") or "")
            def _ym_create() -> None:
                try:
                    client, _ = self._bound_ym._ensure_client()
                    if client is not None and hasattr(client, "users_playlists_create"):
                        created = client.users_playlists_create(pname, visibility="private")
                        kind = getattr(created, "kind", None)
                        if kind is not None:
                            store.set_ym_kind(pid, str(kind))
                except Exception:
                    pass
            threading.Thread(target=_ym_create, daemon=True).start()
        self._rebuild_cards_grid()
        if pl and pl.get("id"):
            self._select_playlist_key(f"userpl:{pl['id']}")
        self.playlists_changed.emit()

    def _delete_active_user_playlist(self) -> None:
        if not self._active_playlist_key.startswith("userpl:"):
            return
        uid = self._active_playlist_key.split(":", 1)[1]
        from playlists_store import UserPlaylistsStore
        store = UserPlaylistsStore()
        pl = store.get_playlist(uid)
        if pl is None:
            return
        if not confirm_delete_playlist_dialog(self, str(pl.get("name") or "Плейлист")):
            return
        ok, removed, msg = store.delete_playlist(uid)
        self.status_lbl.setText(msg)
        if ok and removed and removed.get("ym_kind") and self._bound_ym is not None and self._bound_ym.has_token():
            kind = removed["ym_kind"]
            def _ym_del() -> None:
                try:
                    client, _ = self._bound_ym._ensure_client()
                    if client is not None and hasattr(client, "users_playlists_delete"):
                        client.users_playlists_delete(kind=kind)
                except Exception:
                    pass
            threading.Thread(target=_ym_del, daemon=True).start()
        self._rebuild_cards_grid()
        self._select_playlist_key("__likes__")
        self.playlists_changed.emit()

    def _on_row_like_toggled(self, meta: TrackMeta) -> None:
        if hasattr(self.ctrl, "like_track_meta"):
            self.ctrl.like_track_meta(meta, liked=bool(meta.liked))
        elif self._bound_ym is not None and meta.source_type == "yandex":
            self._bound_ym.toggle_like_async(meta.id, like=meta.liked)

    def _active_tracks(self) -> List[TrackMeta]:
        if self._active_playlist_key == "__likes__":
            return self._liked_tracks
        return self._playlist_tracks.get(self._active_playlist_key) or []

    def _play_active_playlist(self) -> None:
        tracks = self._active_tracks()
        if tracks:
            self.ctrl.play_yandex_queue(tracks, 0)

    def _on_track_double_clicked(self, _item: QListWidgetItem) -> None:
        row = self.likes_list.currentRow()
        tracks = self._active_tracks()
        if 0 <= row < len(tracks):
            self.ctrl.play_yandex_queue(tracks, row)

    def shutdown(self) -> None:
        self._bind_download_manager(None)
        self._cover_cache.clear_targets()
        self._unbind_ym_service()
