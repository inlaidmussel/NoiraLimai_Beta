"""Нижняя панель управления воспроизведением (BottomPlayerBar) и слайдер прогресса."""

from __future__ import annotations

from typing import Any, Optional, Tuple

from PySide6.QtCore import (
    QEasingCurve,
    QRectF,
    QSize,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QBrush, QColor, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ui_theme import (
    SVG_HEART,
    SVG_HEART_FILLED,
    SVG_MIC,
    SVG_PAUSE,
    SVG_PLAY,
    SVG_PLUS,
    SVG_REPEAT,
    SVG_REPEAT_ONE,
    SVG_SHUFFLE,
    SVG_SKIP_BACK,
    SVG_SKIP_FORWARD,
    SVG_THUMBS_DOWN,
    SVG_VOLUME,
    SVG_VOLUME_MUTE,
    create_svg_icon,
)
from yandex_music_service import TrackMeta

from .common import (
    ClickableArtistLabel,
    _TrackDownloadButton,
    _fmt_ms,
    _lerp_qcolor,
    _make_rounded_cover_pixmap,
    show_add_to_playlist_menu,
)


class _SpotifyHoverSlider(QSlider):
    """Сверхтонкий слайдер (3px -> 5px при наведении) с плавным 10x10px бегунком только при hover."""

    def __init__(self, orientation: Qt.Orientation, parent: Optional[QWidget] = None) -> None:
        super().__init__(orientation, parent)
        self._hover_t = 0.0
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(140)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._on_hover_step)
        self.setMouseTracking(True)

    def _on_hover_step(self, val: Any) -> None:
        self._hover_t = float(val)
        self.update()

    def enterEvent(self, event) -> None:
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_t)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_t)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()
        super().leaveEvent(event)

    def _value_for_x(self, x: float) -> int:
        mn = self.minimum()
        mx = self.maximum()
        if mx <= mn:
            return mn
        pad = 5.0
        usable = max(1.0, float(self.width()) - 2.0 * pad)
        ratio = max(0.0, min(1.0, (x - pad) / usable))
        return int(round(mn + ratio * (mx - mn)))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            x = event.position().x() if hasattr(event, "position") else float(event.x())
            self.setSliderDown(True)
            self.setValue(self._value_for_x(x))
            self.sliderPressed.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self.isSliderDown() or (event.buttons() & Qt.MouseButton.LeftButton):
            x = event.position().x() if hasattr(event, "position") else float(event.x())
            self.setValue(self._value_for_x(x))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.isSliderDown():
            x = event.position().x() if hasattr(event, "position") else float(event.x())
            self.setValue(self._value_for_x(x))
            self.setSliderDown(False)
            self.sliderReleased.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        cy = h / 2.0
        pad = 5.0
        usable = max(1.0, w - 2.0 * pad)

        track_h = 3.0 + 2.0 * self._hover_t
        y_track = cy - track_h / 2.0
        rad = track_h / 2.0

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor("#1E1E24")))
        painter.drawRoundedRect(QRectF(pad, y_track, usable, track_h), rad, rad)

        mn = self.minimum()
        mx = self.maximum()
        ratio = float(self.value() - mn) / float(mx - mn) if mx > mn else 0.0
        ratio = max(0.0, min(1.0, ratio))

        fill_col = _lerp_qcolor(QColor("#FFFFFF"), QColor("#8B5CF6"), self._hover_t)
        fill_w = usable * ratio
        if fill_w > 0.5:
            painter.setBrush(QBrush(fill_col))
            painter.drawRoundedRect(QRectF(pad, y_track, fill_w, track_h), rad, rad)

        if self._hover_t > 0.02 or self.isSliderDown():
            knob_t = 1.0 if self.isSliderDown() else self._hover_t
            knob_r = 5.0 * knob_t
            kx = pad + fill_w
            painter.setBrush(QBrush(QColor("#FFFFFF")))
            painter.drawEllipse(QRectF(kx - knob_r, cy - knob_r, knob_r * 2.0, knob_r * 2.0))

        painter.end()


class BottomPlayerBar(QFrame):
    """Нижняя закреплённая панель управления воспроизведением NoiraMusic."""

    drawer_toggled = Signal(bool)
    artist_clicked = Signal(str)

    def __init__(self, controller: Any, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("BottomPlayerBar")
        self.ctrl = controller
        self._seeking = False
        self._current_cover_url = ""
        self._build_ui()
        self.sync_controls()

    def _build_ui(self) -> None:
        self.setFixedHeight(72)
        self.setStyleSheet("""
            #BottomPlayerBar {
                background-color: #050507;
                border: none;
                border-top: 1px solid #141419;
                border-radius: 0px;
            }
            QPushButton.spotify-icon-btn {
                background: transparent;
                border: none;
                border-radius: 14px;
                padding: 0px;
            }
            QPushButton.spotify-icon-btn:hover {
                background: rgba(255, 255, 255, 0.06);
            }
            QPushButton#PlayPauseBtn {
                background-color: #FFFFFF;
                border: none;
                border-radius: 17px;
            }
            QPushButton#PlayPauseBtn:hover {
                background-color: #E4E4E7;
            }
            QPushButton#DrawerToggleBtn {
                background: transparent;
                border: none;
                border-radius: 8px;
                padding: 4px 10px;
                color: #A1A1AA;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton#DrawerToggleBtn:hover {
                color: #FFFFFF;
                background: rgba(255, 255, 255, 0.06);
            }
            QPushButton#DrawerToggleBtn:checked {
                color: #8B5CF6;
            }
            QSlider.spotify-slider::groove:horizontal {
                height: 3px;
                background: #1E1E24;
                border-radius: 1px;
            }
            QSlider.spotify-slider:hover::groove:horizontal {
                height: 5px;
                border-radius: 2px;
            }
            QSlider.spotify-slider::sub-page:horizontal {
                height: 3px;
                background: #FFFFFF;
                border-radius: 1px;
            }
            QSlider.spotify-slider:hover::sub-page:horizontal {
                height: 5px;
                background: #8B5CF6;
                border-radius: 2px;
            }
            QSlider.spotify-slider::handle:horizontal {
                width: 10px;
                height: 10px;
                margin: -4px 0;
                border-radius: 5px;
                background: transparent;
            }
            QSlider.spotify-slider:hover::handle:horizontal {
                background: #FFFFFF;
            }
        """)

        root = QHBoxLayout(self)
        root.setContentsMargins(16, 8, 16, 8)
        root.setSpacing(16)

        # LEFT (30%): 44x44 CoverArt + Title/Artist + frameless Like/Dislike
        left_wrap = QWidget()
        left_wrap.setMinimumWidth(0)
        left_wrap.setStyleSheet("background: transparent;")
        left = QHBoxLayout(left_wrap)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(10)

        self.cover_lbl = QLabel()
        self.cover_lbl.setObjectName("CoverArtLabel")
        self.cover_lbl.setFixedSize(44, 44)
        self.cover_lbl.setPixmap(_make_rounded_cover_pixmap(None, 44, 6))
        left.addWidget(self.cover_lbl)

        meta_col = QVBoxLayout()
        meta_col.setContentsMargins(0, 0, 0, 0)
        meta_col.setSpacing(2)
        self.title_lbl = QLabel("Выберите трек или запустите «Мою волну»")
        self.title_lbl.setObjectName("TrackTitleLabel")
        self.title_lbl.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 700; background: transparent;")
        self.title_lbl.setMinimumWidth(80)
        self.title_lbl.setMaximumWidth(240)

        self.artist_lbl = ClickableArtistLabel("NoiraMusic", base_color="#71717A", hover_color="#FFFFFF", parent=self)
        self.artist_lbl.setObjectName("TrackArtistLabel")
        self.artist_lbl.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        self.artist_lbl.setMaximumWidth(240)
        self.artist_lbl.artist_clicked.connect(self.artist_clicked.emit)
        meta_col.addWidget(self.title_lbl)
        meta_col.addWidget(self.artist_lbl)
        left.addLayout(meta_col, 1)

        self.like_btn = QPushButton()
        self.like_btn.setObjectName("LikeBtn")
        self.like_btn.setProperty("class", "spotify-icon-btn")
        self.like_btn.setCheckable(True)
        self.like_btn.setFixedSize(28, 28)
        self.like_btn.setIcon(create_svg_icon(SVG_HEART, "#A1A1AA", "#F43F5E", 16))
        self.like_btn.setIconSize(QSize(16, 16))
        self.like_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.like_btn.setToolTip("Мне нравится")
        self.like_btn.clicked.connect(self.ctrl.toggle_like_current_track)
        left.addWidget(self.like_btn)

        self.add_pl_btn = QPushButton()
        self.add_pl_btn.setObjectName("BottomAddPlaylistBtn")
        self.add_pl_btn.setProperty("class", "spotify-icon-btn")
        self.add_pl_btn.setFixedSize(28, 28)
        self.add_pl_btn.setIcon(create_svg_icon(SVG_PLUS, "#A1A1AA", "#FFFFFF", 15))
        self.add_pl_btn.setIconSize(QSize(15, 15))
        self.add_pl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_pl_btn.setToolTip("Добавить в плейлист")
        self.add_pl_btn.clicked.connect(
            lambda: show_add_to_playlist_menu(
                self.add_pl_btn,
                self.ctrl.current_track_meta(),
                ym_service=getattr(self.ctrl, "ym_service", None),
            )
        )
        left.addWidget(self.add_pl_btn)

        self.dislike_btn = QPushButton()
        self.dislike_btn.setObjectName("DislikeBtn")
        self.dislike_btn.setProperty("class", "spotify-icon-btn")
        self.dislike_btn.setFixedSize(28, 28)
        self.dislike_btn.setIcon(create_svg_icon(SVG_THUMBS_DOWN, "#A1A1AA", "#FFFFFF", 16))
        self.dislike_btn.setIconSize(QSize(16, 16))
        self.dislike_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dislike_btn.setToolTip("Дизлайк и пропустить")
        self.dislike_btn.clicked.connect(self.ctrl.dislike_and_skip_current_track)
        left.addWidget(self.dislike_btn)

        self.download_btn = _TrackDownloadButton(
            download_manager=getattr(self.ctrl, "download_manager", None),
            size=28,
            icon_size=15,
            parent=self,
        )
        self.download_btn.setObjectName("BottomDownloadBtn")
        left.addWidget(self.download_btn)

        root.addWidget(left_wrap, 3)

        # CENTER (40%): Transport + ultra-thin SeekSlider
        center_wrap = QWidget()
        center_wrap.setMinimumWidth(0)
        center_wrap.setStyleSheet("background: transparent;")
        center = QVBoxLayout(center_wrap)
        center.setContentsMargins(0, 0, 0, 0)
        center.setSpacing(4)

        transport = QHBoxLayout()
        transport.setSpacing(12)
        transport.addStretch()

        def _make_dot_col(btn: QPushButton) -> Tuple[QVBoxLayout, QLabel]:
            col = QVBoxLayout()
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(2)
            col.setAlignment(Qt.AlignmentFlag.AlignCenter)
            col.addWidget(btn, alignment=Qt.AlignmentFlag.AlignCenter)
            dot = QLabel()
            dot.setFixedSize(3, 3)
            dot.setStyleSheet("background-color: #8B5CF6; border-radius: 1px;")
            dot.setVisible(False)
            col.addWidget(dot, alignment=Qt.AlignmentFlag.AlignCenter)
            return col, dot

        self.shuffle_btn = QPushButton()
        self.shuffle_btn.setObjectName("ShuffleBtn")
        self.shuffle_btn.setProperty("class", "spotify-icon-btn")
        self.shuffle_btn.setCheckable(True)
        self.shuffle_btn.setFixedSize(28, 28)
        self.shuffle_btn.setIcon(create_svg_icon(SVG_SHUFFLE, "#A1A1AA", "#8B5CF6", 16))
        self.shuffle_btn.setIconSize(QSize(16, 16))
        self.shuffle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.shuffle_btn.setToolTip("Перемешать")
        self.shuffle_btn.clicked.connect(self._toggle_shuffle)
        shuf_col, self._shuffle_dot = _make_dot_col(self.shuffle_btn)
        transport.addLayout(shuf_col)

        self.prev_btn = QPushButton()
        self.prev_btn.setObjectName("PrevBtn")
        self.prev_btn.setProperty("class", "spotify-icon-btn")
        self.prev_btn.setFixedSize(28, 28)
        self.prev_btn.setIcon(create_svg_icon(SVG_SKIP_BACK, "#A1A1AA", "#FFFFFF", 16))
        self.prev_btn.setIconSize(QSize(16, 16))
        self.prev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.prev_btn.clicked.connect(self.ctrl.prev_track)
        transport.addWidget(self.prev_btn)

        self.play_pause_btn = QPushButton()
        self.play_pause_btn.setObjectName("PlayPauseBtn")
        self.play_pause_btn.setFixedSize(34, 34)
        self.play_pause_btn.setStyleSheet(
            "QPushButton#PlayPauseBtn { background-color: #FFFFFF; border: none; border-radius: 17px; padding: 0px; }"
            "QPushButton#PlayPauseBtn:hover { background-color: #E4E4E7; }"
        )
        self.play_pause_btn.setIcon(create_svg_icon(SVG_PLAY, "#050507", "#050507", 15))
        self.play_pause_btn.setIconSize(QSize(15, 15))
        self.play_pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_pause_btn.clicked.connect(self.ctrl.toggle_play_pause)
        transport.addWidget(self.play_pause_btn)

        self.next_btn = QPushButton()
        self.next_btn.setObjectName("NextBtn")
        self.next_btn.setProperty("class", "spotify-icon-btn")
        self.next_btn.setFixedSize(28, 28)
        self.next_btn.setIcon(create_svg_icon(SVG_SKIP_FORWARD, "#A1A1AA", "#FFFFFF", 16))
        self.next_btn.setIconSize(QSize(16, 16))
        self.next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_btn.clicked.connect(lambda: self.ctrl.next_track(auto_advance=False))
        transport.addWidget(self.next_btn)

        self.repeat_btn = QPushButton()
        self.repeat_btn.setObjectName("RepeatBtn")
        self.repeat_btn.setProperty("class", "spotify-icon-btn")
        self.repeat_btn.setCheckable(True)
        self.repeat_btn.setFixedSize(28, 28)
        self.repeat_btn.setIcon(create_svg_icon(SVG_REPEAT, "#A1A1AA", "#8B5CF6", 16))
        self.repeat_btn.setIconSize(QSize(16, 16))
        self.repeat_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.repeat_btn.setToolTip("Режим повтора (Выкл / Все / Один)")
        self.repeat_btn.clicked.connect(self._cycle_repeat)
        rep_col, self._repeat_dot = _make_dot_col(self.repeat_btn)
        transport.addLayout(rep_col)

        transport.addStretch()
        center.addLayout(transport)

        seek_row = QHBoxLayout()
        seek_row.setSpacing(8)
        self.time_pos_lbl = QLabel("0:00")
        self.time_pos_lbl.setObjectName("TimePosLabel")
        self.time_pos_lbl.setStyleSheet(
            "color: #71717A; font-family: 'JetBrains Mono', monospace; font-size: 10px; background: transparent;"
        )
        seek_row.addWidget(self.time_pos_lbl)

        from PySide6.QtWidgets import QSizePolicy
        self.seek_slider = _SpotifyHoverSlider(Qt.Orientation.Horizontal, self)
        self.seek_slider.setObjectName("SeekSlider")
        self.seek_slider.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.seek_slider.setMinimumWidth(60)
        self.seek_slider.setFixedHeight(14)
        self.seek_slider.setRange(0, 0)
        self.seek_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.seek_slider.sliderPressed.connect(lambda: setattr(self, "_seeking", True))
        self.seek_slider.sliderReleased.connect(self._on_seek_released)
        seek_row.addWidget(self.seek_slider, 1)

        self.time_dur_lbl = QLabel("0:00")
        self.time_dur_lbl.setObjectName("TimeDurLabel")
        self.time_dur_lbl.setStyleSheet(
            "color: #71717A; font-family: 'JetBrains Mono', monospace; font-size: 10px; background: transparent;"
        )
        seek_row.addWidget(self.time_dur_lbl)
        center.addLayout(seek_row)

        root.addWidget(center_wrap, 4)

        # RIGHT (30%): Ghost Текст + Mute + 84px VolumeSlider
        right_wrap = QWidget()
        right_wrap.setMinimumWidth(0)
        right_wrap.setStyleSheet("background: transparent;")
        right = QHBoxLayout(right_wrap)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(8)
        right.addStretch()

        self.drawer_toggle_btn = QPushButton(" Текст")
        self.drawer_toggle_btn.setObjectName("DrawerToggleBtn")
        self.drawer_toggle_btn.setCheckable(True)
        self.drawer_toggle_btn.setFixedHeight(26)
        self.drawer_toggle_btn.setIcon(create_svg_icon(SVG_MIC, "#A1A1AA", "#8B5CF6", 15))
        self.drawer_toggle_btn.setIconSize(QSize(15, 15))
        self.drawer_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.drawer_toggle_btn.setToolTip("Показать / скрыть текст песни")
        self.drawer_toggle_btn.toggled.connect(self._on_drawer_btn_toggled)
        drw_col, self._drawer_dot = _make_dot_col(self.drawer_toggle_btn)
        right.addLayout(drw_col)

        self.mute_btn = QPushButton()
        self.mute_btn.setObjectName("MuteBtn")
        self.mute_btn.setProperty("class", "spotify-icon-btn")
        self.mute_btn.setCheckable(True)
        self.mute_btn.setFixedSize(28, 28)
        self.mute_btn.setIcon(create_svg_icon(SVG_VOLUME, "#A1A1AA", "#FFFFFF", 16))
        self.mute_btn.setIconSize(QSize(16, 16))
        self.mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mute_btn.clicked.connect(self.ctrl.toggle_mute)
        right.addWidget(self.mute_btn)

        self.volume_slider = _SpotifyHoverSlider(Qt.Orientation.Horizontal, self)
        self.volume_slider.setObjectName("VolumeSlider")
        self.volume_slider.setFixedSize(84, 14)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.volume_slider.setValue(self.ctrl.store.get_volume())
        self.volume_slider.valueChanged.connect(self._on_volume_changed)
        right.addWidget(self.volume_slider)

        self.volume_lbl = QLabel(f"{self.ctrl.store.get_volume()}%")
        self.volume_lbl.setObjectName("VolumeLabel")
        self.volume_lbl.setVisible(False)
        right.addWidget(self.volume_lbl)

        root.addWidget(right_wrap, 3)

    @property
    def current_cover_url(self) -> str:
        return self._current_cover_url

    def set_track_meta(self, meta: Optional[TrackMeta]) -> None:
        self._lyrics_offset_ms = 0
        self._last_pos_ms = 0
        if meta is None:
            self.title_lbl.setText("Выберите трек или запустите «Мою волну»")
            self.artist_lbl.setText("NoiraMusic")
            self.like_btn.setChecked(False)
            self._current_cover_url = ""
            self.set_cover_bytes(None)
            if hasattr(self, "download_btn"):
                self.download_btn.set_meta(None)
            return

        self.title_lbl.setText(meta.title or "Без названия")
        artist = meta.artist_str or ", ".join(meta.artists) or (
            "Поток" if meta.source_type == "ymstream" else "Локальный файл"
        )
        self.artist_lbl.setText(artist)
        self.like_btn.setChecked(bool(meta.liked))
        self.like_btn.setEnabled(meta.source_type == "yandex")
        self.like_btn.setIcon(
            create_svg_icon(
                SVG_HEART_FILLED if meta.liked else SVG_HEART,
                "#F43F5E" if meta.liked else "#A1A1AA",
                "#FFFFFF",
                16,
            )
        )
        if hasattr(self, "download_btn"):
            self.download_btn.set_download_manager(getattr(self.ctrl, "download_manager", None))
            self.download_btn.set_meta(meta)

        new_url = str(meta.cover_url or "").strip()
        if new_url != self._current_cover_url:
            self._current_cover_url = new_url
            if not new_url:
                self.set_cover_bytes(None)

    def set_cover_bytes(self, data: Optional[bytes]) -> None:
        self.cover_lbl.setPixmap(_make_rounded_cover_pixmap(data, 44, 6))

    def set_position(self, pos_ms: int, dur_ms: int) -> None:
        self.time_pos_lbl.setText(_fmt_ms(pos_ms))
        self.time_dur_lbl.setText(_fmt_ms(dur_ms))
        if not self._seeking:
            self.seek_slider.setRange(0, max(0, dur_ms))
            self.seek_slider.setValue(max(0, min(pos_ms, dur_ms)))

    def set_resolving(self, title: str) -> None:
        self.title_lbl.setText(title)
        self.artist_lbl.setText("Загрузка потока...")

    def set_error(self, err_msg: str) -> None:
        self.artist_lbl.setText(err_msg)

    def sync_controls(self) -> None:
        self.play_pause_btn.setIcon(
            create_svg_icon(SVG_PAUSE if self.ctrl._is_playing else SVG_PLAY, "#050507", "#050507", 15)
        )

        vol = self.ctrl.store.get_volume()
        muted = bool(self.ctrl.get_muted()) if hasattr(self.ctrl, "get_muted") else False
        self.volume_slider.blockSignals(True)
        self.volume_slider.setValue(vol)
        self.volume_slider.blockSignals(False)
        self.volume_lbl.setText(f"{vol}%")

        self.mute_btn.blockSignals(True)
        self.mute_btn.setChecked(muted)
        self.mute_btn.setIcon(
            create_svg_icon(SVG_VOLUME_MUTE if muted else SVG_VOLUME, "#A1A1AA", "#FFFFFF", 15)
        )
        self.mute_btn.blockSignals(False)

        shuf = bool(self.ctrl.store.get_shuffle())
        self.shuffle_btn.blockSignals(True)
        self.shuffle_btn.setChecked(shuf)
        self.shuffle_btn.blockSignals(False)
        if hasattr(self, "_shuffle_dot"):
            self._shuffle_dot.setVisible(shuf)

        rep = self.ctrl.store.get_repeat_mode()
        self.repeat_btn.setText("")
        rep_ico = SVG_REPEAT_ONE if rep == "one" else SVG_REPEAT
        self.repeat_btn.setIcon(create_svg_icon(rep_ico, "#8B5CF6" if rep != "off" else "#A1A1AA", "#FFFFFF", 16))
        self.repeat_btn.blockSignals(True)
        self.repeat_btn.setChecked(rep != "off")
        self.repeat_btn.blockSignals(False)
        if hasattr(self, "_repeat_dot"):
            self._repeat_dot.setVisible(rep != "off")

    def _on_drawer_btn_toggled(self, checked: bool) -> None:
        if hasattr(self, "_drawer_dot"):
            self._drawer_dot.setVisible(bool(checked))
        self.drawer_toggled.emit(bool(checked))

    def _on_seek_released(self) -> None:
        val = self.seek_slider.value()
        self._seeking = False
        self.ctrl.seek_ms(val)

    def _toggle_shuffle(self) -> None:
        cur = self.ctrl.store.get_shuffle()
        self.ctrl.store.set_shuffle(not cur)
        self.sync_controls()

    def _cycle_repeat(self) -> None:
        order = ["off", "all", "one"]
        cur = self.ctrl.store.get_repeat_mode()
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "off"
        self.ctrl.store.set_repeat_mode(nxt)
        self.sync_controls()

    def _on_volume_changed(self, val: int) -> None:
        self.ctrl.set_volume(val)
        self.volume_lbl.setText(f"{val}%")
