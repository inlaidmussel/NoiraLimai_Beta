"""Compact OLED global mini-player bar for NoiraMusic.

Behavior:
- Shows automatically when playback status is "playing" or "paused".
- Hides when status is "idle", when dismissed via ✕ (until next play/track change),
  or when the user is currently viewing the full NoiraMusic tab.
- Displays mini cover, title/artist, clickable progress bar + time,
  Prev / Play-Pause / Next, Like ♥, Mute/Volume slider, and ✕ dismiss button.
- Clicking the cover or title jumps straight to the NoiraMusic tab.
"""

from __future__ import annotations

import queue
import threading
from typing import Any, Dict, Optional

from PySide6.QtCore import QEvent, QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPixmap, QRadialGradient
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from ui_theme import (
    SVG_HEART,
    SVG_MUSIC,
    SVG_PAUSE,
    SVG_PLAY,
    SVG_SKIP_BACK,
    SVG_SKIP_FORWARD,
    SVG_VOLUME,
    SVG_VOLUME_MUTE,
    SVG_X,
    create_svg_icon,
    svg_to_pixmap,
)


def _fmt_ms(ms: int) -> str:
    sec = max(0, int(ms) // 1000)
    return f"{sec // 60}:{sec % 60:02d}"


def _rounded_pixmap(pix: QPixmap, size: int = 40, radius: int = 8) -> QPixmap:
    scaled = pix.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    x = max(0, (scaled.width() - size) // 2)
    y = max(0, (scaled.height() - size) // 2)
    cropped = scaled.copy(x, y, size, size)
    out = QPixmap(size, size)
    out.fill(QColor(0, 0, 0, 0))
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    path = QPainterPath()
    path.addRoundedRect(0.0, 0.0, float(size), float(size), float(radius), float(radius))
    p.setClipPath(path)
    p.drawPixmap(0, 0, cropped)
    p.end()
    return out


class _ClickableSeekBar(QSlider):
    """Thin OLED horizontal progress slider supporting direct click-to-seek."""

    seek_requested = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setRange(0, 1000)
        self.setFixedHeight(14)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._dragging = False
        self.setStyleSheet(
            "QSlider::groove:horizontal { background: #1E1E26; height: 4px; border-radius: 2px; }"
            "QSlider::sub-page:horizontal { background: #8B5CF6; height: 4px; border-radius: 2px; }"
            "QSlider::handle:horizontal { background: #FFFFFF; width: 10px; height: 10px; "
            "margin: -3px 0; border-radius: 5px; }"
        )

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.width() > 0:
            self._dragging = True
            frac = max(0.0, min(1.0, event.position().x() / float(self.width())))
            val = int(round(frac * self.maximum()))
            self.setValue(val)
            self.seek_requested.emit(val)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging and self.width() > 0:
            frac = max(0.0, min(1.0, event.position().x() / float(self.width())))
            self.setValue(int(round(frac * self.maximum())))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging and self.width() > 0:
            self._dragging = False
            frac = max(0.0, min(1.0, event.position().x() / float(self.width())))
            val = int(round(frac * self.maximum()))
            self.setValue(val)
            self.seek_requested.emit(val)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class GlobalMiniPlayerBar(QFrame):
    """Compact OLED now-playing bar bound to NoiraMusic controller."""

    open_music_requested = Signal()
    visibility_changed = Signal(bool)

    def __init__(self, controller: Any = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("GlobalMiniPlayerBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(64)
        self.setStyleSheet(
            "QFrame#GlobalMiniPlayerBar {"
            "  background-color: #0B0B0E;"
            "  border: 1px solid #1C1C24;"
            "  border-radius: 14px;"
            "}"
        )

        self.ctrl: Any = None
        self._status: str = "idle"
        self._duration_ms: int = 0
        self._position_ms: int = 0
        self._track_key: str = ""
        self._dismissed_key: str = ""
        self._on_music_tab: bool = False
        self._is_liked: bool = False
        self._is_muted: bool = False
        self._last_cover_url: str = ""
        self._cover_cache: Dict[str, QPixmap] = {}
        self._cover_color_cache: Dict[str, QColor] = {}
        self._glow_color: QColor = QColor("#8B5CF6")
        self._glow_target: QColor = QColor("#8B5CF6")
        self._glow_timer = QTimer(self)
        self._glow_timer.setInterval(16)
        self._glow_timer.timeout.connect(self._tick_glow_lerp)
        self._cover_q: "queue.SimpleQueue[tuple[str, bytes]]" = queue.SimpleQueue()
        self._cover_timer = QTimer(self)
        self._cover_timer.setInterval(40)
        self._cover_timer.timeout.connect(self._drain_cover_queue)
        self._cover_timer.start()

        self._build_ui()
        if controller is not None:
            self.bind_controller(controller)
        self._sync_visibility()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(12, 8, 10, 8)
        root.setSpacing(10)

        # Left: Clickable cover + title/artist -> jump to NoiraMusic
        self.cover_btn = QPushButton()
        self.cover_btn.setFixedSize(42, 42)
        self.cover_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cover_btn.setToolTip("Открыть NoiraMusic")
        self.cover_btn.setStyleSheet(
            "QPushButton { background-color: #14141A; border: 1px solid #24242E; border-radius: 8px; padding: 0; }"
            "QPushButton:hover { border-color: #8B5CF6; }"
        )
        self._set_default_cover()
        self.cover_btn.clicked.connect(self.open_music_requested.emit)
        self.cover_btn.installEventFilter(self)
        root.addWidget(self.cover_btn)

        info_col = QVBoxLayout()
        info_col.setContentsMargins(0, 1, 0, 1)
        info_col.setSpacing(1)

        self.title_btn = QPushButton("Не играет")
        self.title_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.title_btn.setToolTip("Открыть NoiraMusic")
        self.title_btn.setStyleSheet(
            "QPushButton { color: #F4F4F5; font-size: 12px; font-weight: 600; "
            "text-align: left; background: transparent; border: none; padding: 0; }"
            "QPushButton:hover { color: #FFFFFF; text-decoration: underline; }"
        )
        self.title_btn.clicked.connect(self.open_music_requested.emit)
        self.title_btn.setMaximumWidth(175)
        self.title_btn.setMinimumWidth(90)

        self.artist_lbl = QLabel("")
        self.artist_lbl.setStyleSheet("color: #71717A; font-size: 11px; background: transparent; border: none;")
        self.artist_lbl.setMaximumWidth(175)

        info_col.addWidget(self.title_btn)
        info_col.addWidget(self.artist_lbl)
        root.addLayout(info_col)

        # Center: Transport controls + clickable progress bar
        center_col = QVBoxLayout()
        center_col.setContentsMargins(4, 0, 4, 0)
        center_col.setSpacing(2)

        tr_row = QHBoxLayout()
        tr_row.setContentsMargins(0, 0, 0, 0)
        tr_row.setSpacing(6)
        tr_row.addStretch(1)

        self.prev_btn = self._icon_btn(SVG_SKIP_BACK, 26, 13, "Предыдущий трек")
        self.prev_btn.clicked.connect(self._on_prev)
        tr_row.addWidget(self.prev_btn)

        self.play_btn = QPushButton()
        self.play_btn.setFixedSize(30, 30)
        self.play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_btn.setToolTip("Пауза / Воспроизведение")
        self.play_btn.setIcon(create_svg_icon(SVG_PLAY, "#FFFFFF", "#FFFFFF", 13))
        self.play_btn.setIconSize(QSize(13, 13))
        self.play_btn.setStyleSheet(
            "QPushButton { background-color: #8B5CF6; border: none; border-radius: 15px; }"
            "QPushButton:hover { background-color: #7C3AED; }"
        )
        self.play_btn.clicked.connect(self._on_toggle_play)
        tr_row.addWidget(self.play_btn)

        self.next_btn = self._icon_btn(SVG_SKIP_FORWARD, 26, 13, "Следующий трек")
        self.next_btn.clicked.connect(self._on_next)
        tr_row.addWidget(self.next_btn)

        tr_row.addStretch(1)
        center_col.addLayout(tr_row)

        seek_row = QHBoxLayout()
        seek_row.setContentsMargins(0, 0, 0, 0)
        seek_row.setSpacing(6)
        self.elapsed_lbl = QLabel("0:00")
        self.elapsed_lbl.setFixedWidth(30)
        self.elapsed_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.elapsed_lbl.setStyleSheet(
            "color: #71717A; font-family: 'JetBrains Mono', monospace; font-size: 9px; background: transparent; border: none;"
        )
        self.seek_slider = _ClickableSeekBar(self)
        self.seek_slider.seek_requested.connect(self._on_seek_requested)
        self.total_lbl = QLabel("0:00")
        self.total_lbl.setFixedWidth(30)
        self.total_lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.total_lbl.setStyleSheet(
            "color: #71717A; font-family: 'JetBrains Mono', monospace; font-size: 9px; background: transparent; border: none;"
        )
        seek_row.addWidget(self.elapsed_lbl)
        seek_row.addWidget(self.seek_slider, 1)
        seek_row.addWidget(self.total_lbl)
        center_col.addLayout(seek_row)
        root.addLayout(center_col, 1)

        # Right: Like ♥, Volume Mute + slider, Dismiss ✕
        self.like_btn = self._icon_btn(SVG_HEART, 26, 14, "Нравится / Убрать лайк")
        self.like_btn.clicked.connect(self._on_like)
        root.addWidget(self.like_btn)

        self.mute_btn = self._icon_btn(SVG_VOLUME, 26, 14, "Звук / Без звука")
        self.mute_btn.clicked.connect(self._on_mute)
        self.mute_btn.installEventFilter(self)
        root.addWidget(self.mute_btn)

        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setFixedWidth(64)
        self.vol_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.vol_slider.setToolTip("Громкость NoiraMusic")
        self.vol_slider.setStyleSheet(
            "QSlider::groove:horizontal { background: #1E1E26; height: 3px; border-radius: 2px; }"
            "QSlider::sub-page:horizontal { background: #8B5CF6; height: 3px; border-radius: 2px; }"
            "QSlider::handle:horizontal { background: #F4F4F5; width: 10px; height: 10px; "
            "margin: -3px 0; border-radius: 5px; }"
        )
        self.vol_slider.valueChanged.connect(self._on_volume_changed)
        root.addWidget(self.vol_slider)

        self.close_btn = self._icon_btn(SVG_X, 24, 12, "Скрыть до следующего трека")
        self.close_btn.clicked.connect(self.dismiss_current)
        root.addWidget(self.close_btn)

    def _icon_btn(self, svg: str, box_sz: int, ico_sz: int, tooltip: str) -> QPushButton:
        b = QPushButton()
        b.setFixedSize(box_sz, box_sz)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(tooltip)
        b.setIcon(create_svg_icon(svg, "#A1A1AA", "#FFFFFF", ico_sz))
        b.setIconSize(QSize(ico_sz, ico_sz))
        b.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; border-radius: {box_sz // 2}px; }}"
            "QPushButton:hover { background-color: rgba(255, 255, 255, 0.08); }"
        )
        return b

    @staticmethod
    def _extract_dominant_color(pix: QPixmap) -> QColor:
        try:
            img = pix.toImage().scaled(8, 8, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
            sr, sg, sb, sw = 0.0, 0.0, 0.0, 0.0
            for y in range(img.height()):
                for x in range(img.width()):
                    c = img.pixelColor(x, y)
                    sat = c.saturationF()
                    val = c.valueF()
                    w = 0.15 + sat * 1.8 * (0.3 + val)
                    if val < 0.08:
                        continue
                    sr += c.red() * w
                    sg += c.green() * w
                    sb += c.blue() * w
                    sw += w
            if sw > 0.0:
                return QColor(int(min(255, sr / sw)), int(min(255, sg / sw)), int(min(255, sb / sw)))
        except Exception:
            pass
        return QColor("#8B5CF6")

    def _set_glow_target(self, color: QColor) -> None:
        self._glow_target = QColor(color)
        if not self._glow_timer.isActive():
            self._glow_timer.start()

    def _tick_glow_lerp(self) -> None:
        r = self._glow_color.redF() + (self._glow_target.redF() - self._glow_color.redF()) * 0.14
        g = self._glow_color.greenF() + (self._glow_target.greenF() - self._glow_color.greenF()) * 0.14
        b = self._glow_color.blueF() + (self._glow_target.blueF() - self._glow_color.blueF()) * 0.14
        self._glow_color.setRgbF(r, g, b)
        if abs(r - self._glow_target.redF()) < 0.008 and abs(g - self._glow_target.greenF()) < 0.008 and abs(b - self._glow_target.blueF()) < 0.008:
            self._glow_color = QColor(self._glow_target)
            self._glow_timer.stop()
        self.update()

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.MiddleButton:
            if obj is self.cover_btn:
                self._on_like()
                return True
            if obj is self.mute_btn:
                self._on_mute()
                return True
        return super().eventFilter(obj, event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = QPainterPath()
        path.addRoundedRect(1.0, 1.0, float(self.width() - 2), float(self.height() - 2), 13.0, 13.0)
        p.setClipPath(path)
        gc = QColor(self._glow_color)
        gc.setAlpha(15)  # ~5.9% ultra-soft OLED glow
        grad = QRadialGradient(QPointF(self.width() * 0.22, self.height() * 1.05), max(160.0, self.width() * 0.55))
        grad.setColorAt(0.0, gc)
        grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawRect(self.rect())
        p.end()

    def _set_default_cover(self) -> None:
        pix = svg_to_pixmap(SVG_MUSIC, "#8B5CF6", 20)
        self.cover_btn.setIcon(pix)
        self.cover_btn.setIconSize(QSize(20, 20))
        self._set_glow_target(QColor("#8B5CF6"))

    def bind_controller(self, ctrl: Any) -> None:
        self.ctrl = ctrl
        if ctrl is None:
            return
        try:
            ctrl.playback_status_changed.connect(self._on_status_changed)
            ctrl.current_track_meta_changed.connect(self._on_meta_changed)
            ctrl.position_changed.connect(self._on_position_changed)
            ctrl.volume_mute_changed.connect(self._on_volume_mute_changed)
        except Exception:
            pass
        self._status = str(getattr(ctrl, "playback_status", "idle") or "idle").lower()
        vol = 70
        store = getattr(ctrl, "store", None)
        if store is not None and hasattr(store, "get_volume"):
            try:
                vol = int(store.get_volume())
            except Exception:
                pass
        self._on_volume_mute_changed(vol, bool(getattr(ctrl, "is_muted", False)))
        meta = ctrl.current_track_meta() if hasattr(ctrl, "current_track_meta") else None
        if meta is not None:
            self._on_meta_changed(meta)
        self._sync_visibility()

    def set_on_music_tab(self, on_music: bool) -> None:
        self._on_music_tab = bool(on_music)
        self._sync_visibility()

    def dismiss_current(self) -> None:
        self._dismissed_key = self._track_key or "__current__"
        self._sync_visibility()

    def _sync_visibility(self) -> None:
        active = self._status in ("playing", "paused")
        dismissed = bool(self._dismissed_key) and self._dismissed_key == (self._track_key or "__current__")
        should_show = active and (not dismissed) and (not self._on_music_tab)
        changed = (self.isVisibleTo(self.parentWidget()) if self.parentWidget() is not None else self.isVisible()) != should_show
        self.setVisible(should_show)
        if changed:
            self.visibility_changed.emit(should_show)

    def _on_status_changed(self, status: str) -> None:
        new_st = str(status or "idle").lower()
        prev_st = self._status
        self._status = new_st
        # Re-open if user resumed/started playback fresh
        if new_st == "playing" and prev_st in ("idle", "stopped", "error"):
            self._dismissed_key = ""
        ico_svg = SVG_PAUSE if new_st == "playing" else SVG_PLAY
        self.play_btn.setIcon(create_svg_icon(ico_svg, "#FFFFFF", "#FFFFFF", 13))
        self._sync_visibility()

    def _on_meta_changed(self, meta: Any) -> None:
        if meta is None:
            self._track_key = ""
            self.title_btn.setText("Не играет")
            self.artist_lbl.setText("")
            self._set_default_cover()
            self._update_like_visual(False)
            self._sync_visibility()
            return
        tid = str(getattr(meta, "id", "") or getattr(meta, "file_path", "") or getattr(meta, "title", ""))
        title = str(getattr(meta, "title", "") or "Трек")
        artist = str(getattr(meta, "artist_str", "") or ", ".join(getattr(meta, "artists", None) or []))
        if tid != self._track_key:
            self._track_key = tid
            self._dismissed_key = ""
        fm_t = QFontMetrics(self.title_btn.font())
        self.title_btn.setText(fm_t.elidedText(title, Qt.TextElideMode.ElideRight, 165))
        self.title_btn.setToolTip(f"{title} — {artist}\nНажмите, чтобы открыть NoiraMusic")
        fm_a = QFontMetrics(self.artist_lbl.font())
        self.artist_lbl.setText(fm_a.elidedText(artist or "NoiraMusic", Qt.TextElideMode.ElideRight, 165))
        self._update_like_visual(bool(getattr(meta, "liked", False)))

        dur = int(getattr(meta, "duration_ms", 0) or 0)
        if dur > 0:
            self._duration_ms = dur
            self.total_lbl.setText(_fmt_ms(dur))

        cover_url = str(getattr(meta, "cover_url", "") or "").strip()
        self._load_cover_async(cover_url)
        self._sync_visibility()

    def _update_like_visual(self, liked: bool) -> None:
        self._is_liked = bool(liked)
        col = "#EC4899" if liked else "#A1A1AA"
        hover = "#F472B6" if liked else "#FFFFFF"
        self.like_btn.setIcon(create_svg_icon(SVG_HEART, col, hover, 14))

    def _load_cover_async(self, cover_url: str) -> None:
        if cover_url == self._last_cover_url:
            return
        self._last_cover_url = cover_url
        if not cover_url:
            self._set_default_cover()
            return
        cached = self._cover_cache.get(cover_url)
        if cached is not None:
            self.cover_btn.setIcon(cached)
            self.cover_btn.setIconSize(QSize(40, 40))
            if cover_url in self._cover_color_cache:
                self._set_glow_target(self._cover_color_cache[cover_url])
            return
        self._set_default_cover()
        ym = getattr(self.ctrl, "ym_service", None) if self.ctrl is not None else None
        if ym is None or not hasattr(ym, "download_cover_bytes"):
            return

        def _fetch(url: str = cover_url) -> None:
            try:
                data = ym.download_cover_bytes(url)
                if data:
                    self._cover_q.put((url, data))
            except Exception:
                pass

        threading.Thread(target=_fetch, name="NoiraMiniCover", daemon=True).start()

    def _drain_cover_queue(self) -> None:
        for _ in range(4):
            try:
                url, data = self._cover_q.get_nowait()
            except queue.Empty:
                break
            pix = QPixmap()
            if pix.loadFromData(data):
                rounded = _rounded_pixmap(pix, 40, 8)
                dom_col = self._extract_dominant_color(pix)
                self._cover_cache[url] = rounded
                self._cover_color_cache[url] = dom_col
                if url == self._last_cover_url:
                    self.cover_btn.setIcon(rounded)
                    self.cover_btn.setIconSize(QSize(40, 40))
                    self._set_glow_target(dom_col)

    def _on_position_changed(self, pos_ms: int, dur_ms: int) -> None:
        self._position_ms = max(0, int(pos_ms))
        if dur_ms > 0:
            self._duration_ms = int(dur_ms)
        self.elapsed_lbl.setText(_fmt_ms(self._position_ms))
        self.total_lbl.setText(_fmt_ms(self._duration_ms))
        if not self.seek_slider._dragging and self._duration_ms > 0:
            val = int(round((self._position_ms / float(self._duration_ms)) * self.seek_slider.maximum()))
            self.seek_slider.blockSignals(True)
            self.seek_slider.setValue(max(0, min(self.seek_slider.maximum(), val)))
            self.seek_slider.blockSignals(False)

    def _on_volume_mute_changed(self, volume: int, muted: bool) -> None:
        self._is_muted = bool(muted)
        self.vol_slider.blockSignals(True)
        self.vol_slider.setValue(0 if muted else max(0, min(100, int(volume))))
        self.vol_slider.blockSignals(False)
        svg = SVG_VOLUME_MUTE if (muted or int(volume) <= 0) else SVG_VOLUME
        col = "#EF4444" if muted else "#A1A1AA"
        self.mute_btn.setIcon(create_svg_icon(svg, col, "#FFFFFF", 14))

    def _on_prev(self) -> None:
        if self.ctrl is not None and hasattr(self.ctrl, "prev_track"):
            self.ctrl.prev_track()

    def _on_toggle_play(self) -> None:
        if self.ctrl is not None and hasattr(self.ctrl, "toggle_play_pause"):
            self.ctrl.toggle_play_pause()

    def _on_next(self) -> None:
        if self.ctrl is not None and hasattr(self.ctrl, "next_track"):
            self.ctrl.next_track(auto_advance=False)

    def _on_seek_requested(self, slider_val: int) -> None:
        if self.ctrl is not None and self._duration_ms > 0 and hasattr(self.ctrl, "seek_ms"):
            target_ms = int(round((slider_val / float(self.seek_slider.maximum())) * self._duration_ms))
            self.ctrl.seek_ms(target_ms)

    def _on_like(self) -> None:
        if self.ctrl is not None and hasattr(self.ctrl, "toggle_like_current_track"):
            self.ctrl.toggle_like_current_track()

    def _on_mute(self) -> None:
        if self.ctrl is not None and hasattr(self.ctrl, "toggle_mute"):
            self.ctrl.toggle_mute()

    def _on_volume_changed(self, val: int) -> None:
        if self.ctrl is not None and hasattr(self.ctrl, "set_volume"):
            self.ctrl.set_volume(int(val))

    def wheelEvent(self, event) -> None:
        if self.ctrl is None or not hasattr(self.ctrl, "set_volume"):
            super().wheelEvent(event)
            return
        delta = event.angleDelta().y()
        if delta == 0:
            return
        step = 5 if delta > 0 else -5
        cur = int(self.vol_slider.value())
        nxt = max(0, min(100, cur + step))
        self.ctrl.set_volume(nxt)
        try:
            gpos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
            QToolTip.showText(gpos, f"Громкость: {nxt}%", self)
        except Exception:
            pass
        event.accept()

    def shutdown(self) -> None:
        try:
            self._cover_timer.stop()
            self._glow_timer.stop()
        except Exception:
            pass
