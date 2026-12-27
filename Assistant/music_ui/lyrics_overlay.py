"""Панель очереди/текстов, караоке-рендер и полноэкранный иммерсивный оверлей текста."""

from __future__ import annotations

from typing import (
    Any,
    List,
    Optional,
    Tuple,
)

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from smooth_scroll import SmoothScrollArea
from lyrics_engine import LyricLine, find_active_line_index
from ui_theme import (
    SVG_CHEVRON_DOWN,
    SVG_MIC,
    SVG_SPARKLES,
    create_svg_icon,
    svg_to_pixmap,
)
from yandex_music_service import TrackMeta

from .common import (
    ClickableArtistLabel,
    _lerp_qcolor,
    _make_rounded_cover_pixmap,
    extract_cover_palette,
)


class _KaraokeLineWidget(QWidget):
    """Отдельная интерактивная строка караоке с плавной подсветкой и масштабом."""

    clicked = Signal(int)

    def __init__(self, index: int, time_ms: int, text: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.index = index
        self.time_ms = int(time_ms)
        self.text = text
        self._active = False
        self._hover = False
        self._scale = 1.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 5, 6, 5)
        lay.setSpacing(0)

        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.label)

        self._scale_anim = QPropertyAnimation(self, b"highlight_scale", self)
        self._scale_anim.setDuration(240)
        self._scale_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._apply_visual_state(initial=True)

    def get_highlight_scale(self) -> float:
        return self._scale

    def set_highlight_scale(self, val: float) -> None:
        self._scale = float(val)
        px = 13.5 * self._scale
        weight = 700 if self._active else (600 if self._hover else 500)
        color = "#FFFFFF" if self._active else ("#A1A1AA" if self._hover else "#52525B")
        self.label.setStyleSheet(
            f"color: {color}; font-size: {px:.1f}px; font-weight: {weight}; "
            f"line-height: 1.38; background: transparent; border: none;"
        )

    highlight_scale = Property(float, get_highlight_scale, set_highlight_scale)

    def set_active(self, active: bool) -> None:
        active_b = bool(active)
        if active_b == self._active:
            return
        self._active = active_b
        self._apply_visual_state(initial=False)

    def _apply_visual_state(self, initial: bool = False) -> None:
        target = 1.04 if self._active else 1.0
        if initial:
            self.set_highlight_scale(target)
            return
        self._scale_anim.stop()
        self._scale_anim.setStartValue(self._scale)
        self._scale_anim.setEndValue(target)
        self._scale_anim.start()

    def enterEvent(self, event) -> None:
        self._hover = True
        if not self._active:
            self.set_highlight_scale(self._scale)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        if not self._active:
            self.set_highlight_scale(self._scale)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.time_ms >= 0:
            self.clicked.emit(self.time_ms)
            event.accept()
            return
        super().mousePressEvent(event)


class KaraokeLyricsWidget(QWidget):
    """Синхронизированный караоке-рендер текста песни с OutCubic-автоскроллом по центру."""

    line_seek_requested = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("KaraokeLyricsWidget")
        self._lines: List[LyricLine] = []
        self._line_widgets: List[_KaraokeLineWidget] = []
        self._active_index: int = -1
        self._scroll_anim: Optional[QPropertyAnimation] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.scroll = SmoothScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("background: transparent; border: none;")

        self.host = QWidget()
        self.host.setStyleSheet("background: transparent;")
        self.vbox = QVBoxLayout(self.host)
        self.vbox.setContentsMargins(8, 28, 8, 48)
        self.vbox.setSpacing(6)

        self.placeholder_lbl = QLabel("Текст песни недоступен")
        self.placeholder_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder_lbl.setWordWrap(True)
        self.placeholder_lbl.setStyleSheet("color: #71717A; font-size: 13px; background: transparent; padding: 24px 8px;")
        self.vbox.addWidget(self.placeholder_lbl)
        self.vbox.addStretch(1)

        self.scroll.setWidget(self.host)
        root.addWidget(self.scroll, 1)

    def set_placeholder(self, text: str) -> None:
        self._clear_lines()
        self.placeholder_lbl.setText(text or "Текст песни недоступен")
        self.placeholder_lbl.setVisible(True)

    def set_synced_lines(self, lines: List[LyricLine]) -> None:
        self._clear_lines()
        if not lines:
            self.placeholder_lbl.setText("Текст песни недоступен")
            self.placeholder_lbl.setVisible(True)
            return

        self.placeholder_lbl.setVisible(False)
        self._lines = list(lines)
        for idx, ln in enumerate(self._lines):
            w = _KaraokeLineWidget(idx, ln.time_ms, ln.text, parent=self.host)
            w.clicked.connect(self.line_seek_requested.emit)
            self.vbox.insertWidget(self.vbox.count() - 1, w)
            self._line_widgets.append(w)

    def _clear_lines(self) -> None:
        if self._scroll_anim is not None:
            try:
                self._scroll_anim.stop()
            except Exception:
                pass
            self._scroll_anim = None
        for w in self._line_widgets:
            self.vbox.removeWidget(w)
            w.deleteLater()
        self._line_widgets.clear()
        self._lines.clear()
        self._active_index = -1

    def update_position(self, position_ms: int) -> None:
        if not self._lines or not self._line_widgets:
            return
        idx = find_active_line_index(self._lines, position_ms)
        if idx == self._active_index:
            return
        if 0 <= self._active_index < len(self._line_widgets):
            self._line_widgets[self._active_index].set_active(False)
        self._active_index = idx
        if 0 <= idx < len(self._line_widgets):
            target_w = self._line_widgets[idx]
            target_w.set_active(True)
            self._smooth_center_widget(target_w)

    def _smooth_center_widget(self, target_w: QWidget) -> None:
        sb = self.scroll.verticalScrollBar()
        vp = self.scroll.viewport()
        if sb is None or vp is None or sb.maximum() <= 0:
            return
        center_y = target_w.y() + target_w.height() // 2
        desired = max(0, min(sb.maximum(), center_y - vp.height() // 2))
        if abs(desired - sb.value()) <= 2:
            return
        if self._scroll_anim is not None:
            try:
                self._scroll_anim.stop()
            except Exception:
                pass
        anim = QPropertyAnimation(sb, b"value", self)
        anim.setDuration(280)
        anim.setStartValue(sb.value())
        anim.setEndValue(desired)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._scroll_anim = anim
        anim.start()


class QueueLyricsDrawer(QFrame):
    """Выдвижная панель справа для синхронизированных текстов песен (Караоке + AI Whisper)."""

    whisper_requested = Signal()
    line_seek_requested = Signal(int)

    def __init__(self, controller: Any, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("QueueLyricsDrawer")
        self.setFixedWidth(320)
        self.ctrl = controller
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)

        ico = QLabel()
        ico.setPixmap(svg_to_pixmap(SVG_MIC, "#8B5CF6", 16))
        ico.setStyleSheet("background: transparent;")
        hdr.addWidget(ico)

        title = QLabel("Текст песни")
        title.setStyleSheet("color: #F4F4F5; font-size: 14px; font-weight: 700; background: transparent;")
        hdr.addWidget(title)
        hdr.addStretch()

        self.whisper_btn = QPushButton(" AI")
        self.whisper_btn.setObjectName("LyricsWhisperBtn")
        self.whisper_btn.setProperty("class", "bar-icon-btn")
        self.whisper_btn.setFixedHeight(26)
        self.whisper_btn.setIcon(create_svg_icon(SVG_SPARKLES, "#A78BFA", "#FFFFFF", 12))
        self.whisper_btn.setIconSize(QSize(12, 12))
        self.whisper_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.whisper_btn.setToolTip("Распознать текст через нейросеть Whisper")
        self.whisper_btn.clicked.connect(self.whisper_requested.emit)
        hdr.addWidget(self.whisper_btn)
        root.addLayout(hdr)

        self.source_badge = QLabel("Ожидание трека")
        self.source_badge.setObjectName("LyricsSourceBadge")
        self.source_badge.setStyleSheet(
            "color: #A1A1AA; background-color: #0B0B0F; border: 1px solid #18181D; "
            "border-radius: 6px; padding: 3px 8px; font-size: 10px; font-weight: 600;"
        )
        root.addWidget(self.source_badge)

        self.karaoke = KaraokeLyricsWidget(self)
        self.karaoke.line_seek_requested.connect(self.line_seek_requested.emit)
        root.addWidget(self.karaoke, 1)

        # Совместимый текстовый буфер (синхронизируется при обновлении текста)
        self.lyrics_edit = QTextEdit(self)
        self.lyrics_edit.setObjectName("LyricsTextEdit")
        self.lyrics_edit.setReadOnly(True)
        self.lyrics_edit.setPlainText("Текст песни недоступен")
        self.lyrics_edit.setVisible(False)

    def set_queue(self, _tracks: List[TrackMeta], _current_index: int) -> None:
        """Интерфейс совместимости (вкладка Очередь удалена из панели текста)."""
        return

    def set_loading_status(self, msg: str) -> None:
        self.source_badge.setText(msg or "Поиск текста...")
        self.karaoke.set_placeholder(msg or "Поиск текста...")

    def set_static_lyrics(self, lines: List[LyricLine], status_label: str = "Точная синхронизация…") -> None:
        if hasattr(self.karaoke, "set_static_lines"):
            self.karaoke.set_static_lines(lines, status_label)
        plain = "\n".join(ln.text for ln in lines) if lines else "Текст песни недоступен"
        self.lyrics_edit.setPlainText(plain)

    def set_synced_lyrics(self, lines: List[LyricLine], source_label: str = "") -> None:
        if source_label:
            self.source_badge.setText(source_label)
        self.karaoke.set_synced_lines(lines)
        plain = "\n".join(ln.text for ln in lines) if lines else "Текст песни недоступен"
        self.lyrics_edit.setPlainText(plain)

    def set_position_ms(self, pos_ms: int) -> None:
        self.karaoke.update_position(pos_ms)

    def set_lyrics(self, lyrics_text: str, ok: bool = True, error_msg: str = "") -> None:
        clean = str(lyrics_text or "").strip()
        if ok and clean:
            self.lyrics_edit.setPlainText(clean)
            if not self.karaoke._lines:
                from lyrics_engine import distribute_plain_lyrics, has_lrc_timestamps, parse_lrc

                if has_lrc_timestamps(clean):
                    self.karaoke.set_synced_lines(parse_lrc(clean))
                else:
                    self.karaoke.set_synced_lines(distribute_plain_lyrics(clean, 180000))
        elif error_msg:
            self.lyrics_edit.setPlainText(error_msg)
            self.source_badge.setText("Нет данных")
            self.karaoke.set_placeholder(error_msg)
        else:
            self.lyrics_edit.setPlainText("Текст песни недоступен")
            self.source_badge.setText("Нет данных")
            self.karaoke.set_placeholder("Текст песни недоступен")

    def show_lyrics_tab(self) -> None:
        return


class _ImmersiveCoverWidget(QWidget):
    """Обложка 300x300px (radius 14px) с мягкой тенью без вложенных QGraphicsEffect."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedSize(360, 350)
        self._rounded_pm = _make_rounded_cover_pixmap(None, 300, 14)

    def set_cover_pixmap(self, pm: Optional[QPixmap]) -> None:
        self._rounded_pm = _make_rounded_cover_pixmap(pm, 300, 14)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        cov_x = (self.width() - 300) / 2.0
        cov_y = 14.0

        # Мягкая глубокая тень (имитация 0 18px 40px rgba(0, 0, 0, 0.45))
        painter.setPen(Qt.PenStyle.NoPen)
        for step in range(8, 0, -1):
            expand = step * 2.6
            alpha = int(round(16 * (9 - step) / 8.0))
            painter.setBrush(QBrush(QColor(0, 0, 0, alpha)))
            painter.drawRoundedRect(
                QRectF(cov_x - expand * 0.6, cov_y + 14.0 - expand * 0.35, 300.0 + expand * 1.2, 300.0 + expand * 1.2),
                14.0 + expand * 0.4,
                14.0 + expand * 0.4,
            )

        painter.drawPixmap(int(cov_x), int(cov_y), self._rounded_pm)
        painter.end()


class _ImmersiveProgressBar(QWidget):
    """Минималистичная полоса прогресса 300x3px с кликом и перетаскиванием для перемотки."""

    seek_requested = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedSize(300, 14)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pos_ms = 0
        self._dur_ms = 0
        self._dragging = False

    def set_position(self, pos_ms: int, dur_ms: int) -> None:
        if self._dragging:
            return
        self._pos_ms = max(0, int(pos_ms))
        self._dur_ms = max(0, int(dur_ms))
        self.update()

    def _seek_at_x(self, x: float) -> None:
        if self._dur_ms <= 0:
            return
        ratio = max(0.0, min(1.0, x / max(1.0, float(self.width()))))
        target = int(round(ratio * self._dur_ms))
        self._pos_ms = target
        self.update()
        self.seek_requested.emit(target)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            x = event.position().x() if hasattr(event, "position") else float(event.x())
            self._seek_at_x(x)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            x = event.position().x() if hasattr(event, "position") else float(event.x())
            self._seek_at_x(x)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging:
            self._dragging = False
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = float(self.width())
        cy = float(self.height()) / 2.0
        bar_h = 3.0
        y = cy - bar_h / 2.0

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(255, 255, 255, 46)))
        painter.drawRoundedRect(QRectF(0.0, y, w, bar_h), 1.5, 1.5)

        if self._dur_ms > 0:
            ratio = max(0.0, min(1.0, float(self._pos_ms) / float(self._dur_ms)))
            fill_w = w * ratio
            if fill_w > 0.5:
                painter.setBrush(QBrush(QColor("#FFFFFF")))
                painter.drawRoundedRect(QRectF(0.0, y, fill_w, bar_h), 1.5, 1.5)
        painter.end()


class ImmersiveLyricsCanvas(QWidget):
    """Сверхплавный 60 FPS QPainter-рендер караоке с физикой lerp и затуханием по краям."""

    line_seek_requested = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("ImmersiveLyricsCanvas")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._lines: List[LyricLine] = []
        self._active_idx = -1
        self._placeholder = "Включите трек для отображения текста"
        self._current_y = 0.0
        self._target_y = 0.0
        self._line_centers: List[float] = []
        self._line_heights: List[float] = []
        self._line_rects: List[Tuple[QRectF, int]] = []
        self._last_layout_w = -1

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(16)
        self._tick_timer.timeout.connect(self._on_lerp_tick)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._tick_timer.isActive():
            self._tick_timer.start()

    def hideEvent(self, event) -> None:
        self._tick_timer.stop()
        super().hideEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._last_layout_w = -1
        self._recompute_layout(snap=True)

    def set_placeholder(self, text: str) -> None:
        self._lines = []
        self._static_mode = False
        self._status_badge = ""
        self._active_idx = -1
        self._line_centers = []
        self._line_heights = []
        self._line_rects = []
        self._placeholder = text or "Текст песни недоступен"
        self.update()

    def set_static_lines(self, lines: List[LyricLine], status_badge: str = "Точная синхронизация…") -> None:
        """Показывает полный статичный текст БЕЗ ложного перескакивания строк, пока идёт DP-Sync."""
        self._lines = list(lines or [])
        self._static_mode = True
        self._status_badge = status_badge
        self._active_idx = -1
        self._last_layout_w = -1
        self._recompute_layout(snap=True)
        if self._line_centers:
            # Показываем верхние строки красиво центрированными
            self._current_y = self._line_centers[min(2, len(self._line_centers) - 1)]
            self._target_y = self._current_y
        self.update()

    def set_synced_lines(self, lines: List[LyricLine]) -> None:
        self._lines = list(lines or [])
        self._static_mode = False
        self._status_badge = ""
        self._active_idx = 0 if self._lines else -1
        self._last_layout_w = -1
        self._recompute_layout(snap=True)
        self.update()

    def update_position(self, pos_ms: int) -> None:
        if not self._lines or getattr(self, "_static_mode", False):
            return
        idx = find_active_line_index(self._lines, max(0, int(pos_ms)))
        if idx < 0:
            idx = 0
        if idx != self._active_idx:
            self._active_idx = idx
            if 0 <= idx < len(self._line_centers):
                self._target_y = self._line_centers[idx]
            self.update()

    def _recompute_layout(self, snap: bool = False) -> None:
        w = max(240, self.width())
        if not self._lines:
            return
        if w == self._last_layout_w and self._line_centers:
            return
        self._last_layout_w = w
        font = QFont("Inter", 20)
        font.setPixelSize(27)
        font.setWeight(QFont.Weight.ExtraBold)
        fm = QFontMetrics(font)
        max_text_w = max(180, int((w - 64) / 1.05))

        centers: List[float] = []
        heights: List[float] = []
        y_cursor = 0.0
        for ln in self._lines:
            txt = (ln.text or "").strip() or "♪"
            br = fm.boundingRect(
                QRect(0, 0, max_text_w, 600),
                Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignHCenter,
                txt,
            )
            block_h = max(42.0, float(br.height()) * 1.15)
            centers.append(y_cursor + block_h / 2.0)
            heights.append(block_h)
            y_cursor += block_h + 22.0

        self._line_centers = centers
        self._line_heights = heights
        if 0 <= self._active_idx < len(centers):
            self._target_y = centers[self._active_idx]
            if snap:
                self._current_y = self._target_y

    def _on_lerp_tick(self) -> None:
        if not self._lines:
            return
        diff = self._target_y - self._current_y
        if abs(diff) > 0.25:
            self._current_y += diff * 0.14
            self.update()
        elif diff != 0.0:
            self._current_y = self._target_y
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._line_rects:
            pt = event.position() if hasattr(event, "position") else event.localPos()
            for rect, time_ms in self._line_rects:
                if rect.contains(pt):
                    self.line_seek_requested.emit(time_ms)
                    break
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        w = float(self.width())
        h = float(self.height())
        if w <= 20 or h <= 20:
            painter.end()
            return

        if not self._lines:
            f_ph = QFont("Inter", 14)
            f_ph.setPixelSize(20)
            f_ph.setWeight(QFont.Weight.DemiBold)
            painter.setFont(f_ph)
            painter.setPen(QColor(255, 255, 255, 130))
            painter.drawText(
                QRectF(32.0, 0.0, w - 64.0, h),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                self._placeholder,
            )
            painter.end()
            return

        self._recompute_layout(snap=False)
        mid_y = h * 0.50
        self._line_rects = []

        font = QFont("Inter", 20)
        font.setPixelSize(27)
        font.setWeight(QFont.Weight.ExtraBold)
        painter.setFont(font)

        max_text_w = max(180.0, (w - 64.0) / 1.05)
        is_static = bool(getattr(self, "_static_mode", False))

        if is_static and getattr(self, "_status_badge", ""):
            bf = QFont("Inter", 11)
            bf.setPixelSize(12)
            bf.setWeight(QFont.Weight.DemiBold)
            painter.setFont(bf)
            painter.setPen(QColor(255, 230, 0, 210))
            painter.drawText(QRectF(24.0, 22.0, w - 48.0, 24.0), Qt.AlignmentFlag.AlignCenter, self._status_badge)
            painter.setFont(font)

        for idx, ln in enumerate(self._lines):
            cy = mid_y + (self._line_centers[idx] - self._current_y)
            bh = self._line_heights[idx]
            if cy + bh < -40.0 or cy - bh > h + 40.0:
                continue

            if is_static:
                edge_dist = abs(cy - mid_y) / max(1.0, mid_y)
                alpha = 0.72 * max(0.0, 1.0 - max(0.0, edge_dist - 0.55) / 0.45)
                scale = 0.96
            else:
                is_active = idx == self._active_idx
                step_dist = abs(idx - self._active_idx) if self._active_idx >= 0 else idx
                if is_active:
                    alpha = 1.0
                    scale = 1.04
                else:
                    alpha_stops = (1.0, 0.40, 0.22, 0.10, 0.03)
                    alpha = alpha_stops[min(step_dist, len(alpha_stops) - 1)]
                    # Дополнительное плавное затухание у верхнего/нижнего краёв
                    edge_dist = abs(cy - mid_y) / max(1.0, mid_y)
                    if edge_dist > 0.72:
                        alpha *= max(0.0, 1.0 - (edge_dist - 0.72) / 0.28)
                    scale = 0.96

            if alpha <= 0.01:
                continue

            rect_screen = QRectF(32.0, cy - bh / 2.0, w - 64.0, bh)
            if not is_static:
                self._line_rects.append((rect_screen, int(ln.time_ms)))

            painter.save()
            painter.translate(w / 2.0, cy)
            painter.scale(scale, scale)
            col = QColor(255, 255, 255, int(round(255 * alpha)))
            painter.setPen(col)
            txt = (ln.text or "").strip() or "♪"
            painter.drawText(
                QRectF(-max_text_w / 2.0, -bh / 2.0, max_text_w, bh),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                txt,
            )
            painter.restore()

        painter.end()


class ImmersiveLyricsOverlay(QWidget):
    """Полноэкранный иммерсивный режим текста песни (50/50 split, 420ms OutQuint, адаптивный фон)."""

    whisper_requested = Signal()
    line_seek_requested = Signal(int)
    close_requested = Signal()
    artist_clicked = Signal(str)

    def __init__(self, controller: Any, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("QueueLyricsDrawer")
        self.ctrl = controller
        self._bg_color = QColor("#121316")
        self._bg_start_color = QColor("#121316")
        self._bg_target_color = QColor("#121316")
        self._bg_anim: Optional[QVariantAnimation] = None
        self._open_anim_group: Optional[QParallelAnimationGroup] = None
        self._is_closing = False
        self._cover_pm: Optional[QPixmap] = None
        self._lyrics_offset_ms: int = 0
        self._last_pos_ms: int = 0
        self._current_track_key: str = ""
        self._lyrics_engine: Any = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._opacity_fx = QGraphicsOpacityEffect(self)
        self._opacity_fx.setOpacity(1.0)
        self.setGraphicsEffect(self._opacity_fx)

        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.stage = QWidget(self)
        self.stage.setObjectName("ImmersiveStage")
        self.stage.setStyleSheet("background: transparent;")
        stage_lay = QVBoxLayout(self.stage)
        stage_lay.setContentsMargins(36, 24, 36, 32)
        stage_lay.setSpacing(0)

        # Верхняя панель: справа кнопка сворачивания (38x38px круг)
        top_bar = QHBoxLayout()
        top_bar.addStretch()
        self.close_btn = QPushButton()
        self.close_btn.setObjectName("ImmersiveCloseBtn")
        self.close_btn.setFixedSize(38, 38)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setToolTip("Свернуть текст песни (Esc)")
        self.close_btn.setIcon(create_svg_icon(SVG_CHEVRON_DOWN, "#FFFFFF", "#FFFFFF", 18))
        self.close_btn.setIconSize(QSize(18, 18))
        self.close_btn.setStyleSheet("""
            #ImmersiveCloseBtn {
                background-color: rgba(255, 255, 255, 0.10);
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 19px;
            }
            #ImmersiveCloseBtn:hover {
                background-color: rgba(255, 255, 255, 0.18);
            }
        """)
        self.close_btn.clicked.connect(self.close_requested.emit)
        top_bar.addWidget(self.close_btn)
        stage_lay.addLayout(top_bar)

        # 50% / 50% Split
        split = QHBoxLayout()
        split.setContentsMargins(20, 0, 20, 0)
        split.setSpacing(32)

        # Левая половина: 300x300 обложка + название + артист + 300x3px прогресс-бар
        left_pane = QWidget()
        left_pane.setStyleSheet("background: transparent;")
        left_lay = QVBoxLayout(left_pane)
        left_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left_lay.setSpacing(0)

        self.cover_lbl = _ImmersiveCoverWidget(left_pane)
        left_lay.addWidget(self.cover_lbl, alignment=Qt.AlignmentFlag.AlignHCenter)

        left_lay.addSpacing(8)

        self.title_lbl = QLabel("NoiraMusic")
        self.title_lbl.setFixedWidth(320)
        self.title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_lbl.setWordWrap(True)
        self.title_lbl.setStyleSheet(
            "color: #FFFFFF; font-size: 16px; font-weight: 700; background: transparent;"
        )
        left_lay.addWidget(self.title_lbl, alignment=Qt.AlignmentFlag.AlignHCenter)

        left_lay.addSpacing(4)

        self.artist_lbl = ClickableArtistLabel("Моя волна", base_color="rgba(255, 255, 255, 0.65)", hover_color="#FFFFFF", parent=left_pane)
        self.artist_lbl.setFixedWidth(320)
        self.artist_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.artist_lbl.setStyleSheet(
            "color: rgba(255, 255, 255, 0.65); font-size: 13px; font-weight: 500; background: transparent;"
        )
        self.artist_lbl.artist_clicked.connect(self.artist_clicked.emit)
        left_lay.addWidget(self.artist_lbl, alignment=Qt.AlignmentFlag.AlignHCenter)

        left_lay.addSpacing(16)

        self.progress_bar = _ImmersiveProgressBar(left_pane)
        self.progress_bar.seek_requested.connect(self.line_seek_requested.emit)
        left_lay.addWidget(self.progress_bar, alignment=Qt.AlignmentFlag.AlignHCenter)

        split.addWidget(left_pane, 1)

        # Правая половина: 60 FPS QPainter караоке без скроллбаров и бейджей
        self.karaoke = ImmersiveLyricsCanvas(self.stage)
        self.karaoke.line_seek_requested.connect(self.line_seek_requested.emit)
        split.addWidget(self.karaoke, 1)

        stage_lay.addLayout(split, 1)
        outer.addWidget(self.stage)

        # Скрытый буфер совместимости для legacy-тестов (LyricsTextEdit)
        self.lyrics_edit = QTextEdit(self)
        self.lyrics_edit.setObjectName("LyricsTextEdit")
        self.lyrics_edit.setReadOnly(True)
        self.lyrics_edit.setPlainText("Текст песни недоступен")
        self.lyrics_edit.setVisible(False)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_requested.emit()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Left:
            self._adjust_lyrics_offset(-250)
            event.accept()
            return
        if event.key() == Qt.Key.Key_Right:
            self._adjust_lyrics_offset(250)
            event.accept()
            return
        super().keyPressEvent(event)

    def set_lyrics_engine(self, engine: Any) -> None:
        self._lyrics_engine = engine
        if self._current_track_key and engine is not None and hasattr(engine, "get_track_offset_ms"):
            self._lyrics_offset_ms = int(engine.get_track_offset_ms(self._current_track_key) or 0)
            self._update_offset_label()

    def _update_offset_label(self) -> None:
        if hasattr(self, "offset_status_lbl"):
            sec = self._lyrics_offset_ms / 1000.0
            sign = "+" if sec > 0 else ""
            self.offset_status_lbl.setText(f"Сдвиг: {sign}{sec:g}с")

    def set_track_meta(self, meta: Optional[TrackMeta]) -> None:
        self._last_pos_ms = 0
        self._current_track_key = str(getattr(meta, "id", "") or "").strip() if meta is not None else ""
        if self._current_track_key and self._lyrics_engine is not None and hasattr(self._lyrics_engine, "get_track_offset_ms"):
            self._lyrics_offset_ms = int(self._lyrics_engine.get_track_offset_ms(self._current_track_key) or 0)
        else:
            self._lyrics_offset_ms = 0
        self._update_offset_label()
        if meta is None:
            self.title_lbl.setText("NoiraMusic")
            self.artist_lbl.setText("Выберите трек")
            self.set_cover_pixmap(None)
            return
        self.title_lbl.setText(meta.title or "Без названия")
        self.artist_lbl.setText(meta.artist_str or "Неизвестный исполнитель")

    def set_cover_bytes(self, data: Optional[bytes]) -> None:
        if not data:
            self.set_cover_pixmap(None)
            return
        pm = QPixmap()
        pm.loadFromData(data)
        self.set_cover_pixmap(pm if not pm.isNull() else None)

    def set_cover_pixmap(self, pm: Optional[QPixmap]) -> None:
        self._cover_pm = pm
        self.cover_lbl.set_cover_pixmap(pm)
        target = QColor("#121316")
        if pm is not None and not pm.isNull():
            primary, _sec, is_mono = extract_cover_palette(pm)
            if not is_mono:
                h, s, v, _a = primary.getHsvF()
                s_clamped = max(0.45, min(0.70, s))
                v_clamped = max(0.16, min(0.24, v * 0.28 if v > 0.24 else 0.19))
                target = QColor.fromHsvF(max(0.0, h), s_clamped, v_clamped)
        self._animate_bg_to(target)

    def _animate_bg_to(self, target: QColor) -> None:
        if self._bg_anim is not None:
            try:
                self._bg_anim.stop()
            except Exception:
                pass
            self._bg_anim = None

        self._bg_start_color = QColor(self._bg_color)
        self._bg_target_color = QColor(target)
        if not self.isVisible():
            self._bg_color = QColor(target)
            self.update()
            return

        anim = QVariantAnimation(self)
        anim.setDuration(650)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.valueChanged.connect(self._on_bg_anim_step)
        self._bg_anim = anim
        anim.start()

    def _on_bg_anim_step(self, t: Any) -> None:
        self._bg_color = _lerp_qcolor(self._bg_start_color, self._bg_target_color, float(t))
        self.update()

    def open_animated(self, animate: bool = True) -> None:
        if self._open_anim_group is not None:
            try:
                self._open_anim_group.stop()
            except Exception:
                pass
            self._open_anim_group = None
        self._is_closing = False
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(0, 0, parent.width(), parent.height())
        self.show()
        self.raise_()
        self.setFocus()

        if not animate or not self.isVisible():
            self._opacity_fx.setOpacity(1.0)
            self.stage.move(0, 0)
            return

        self._opacity_fx.setOpacity(0.0)
        self.stage.move(0, 28)

        op_anim = QPropertyAnimation(self._opacity_fx, b"opacity", self)
        op_anim.setDuration(420)
        op_anim.setEasingCurve(QEasingCurve.Type.OutQuint)
        op_anim.setStartValue(0.0)
        op_anim.setEndValue(1.0)

        pos_anim = QPropertyAnimation(self.stage, b"pos", self)
        pos_anim.setDuration(420)
        pos_anim.setEasingCurve(QEasingCurve.Type.OutQuint)
        pos_anim.setStartValue(QPoint(0, 28))
        pos_anim.setEndValue(QPoint(0, 0))

        grp = QParallelAnimationGroup(self)
        grp.addAnimation(op_anim)
        grp.addAnimation(pos_anim)
        self._open_anim_group = grp
        grp.start()

    def close_animated(self, animate: bool = True) -> None:
        if self._open_anim_group is not None:
            try:
                self._open_anim_group.stop()
            except Exception:
                pass
            self._open_anim_group = None
        if not animate or not self.isVisible():
            self._opacity_fx.setOpacity(0.0)
            self.hide()
            return

        self._is_closing = True
        op_anim = QPropertyAnimation(self._opacity_fx, b"opacity", self)
        op_anim.setDuration(420)
        op_anim.setEasingCurve(QEasingCurve.Type.OutQuint)
        op_anim.setStartValue(self._opacity_fx.opacity())
        op_anim.setEndValue(0.0)

        pos_anim = QPropertyAnimation(self.stage, b"pos", self)
        pos_anim.setDuration(420)
        pos_anim.setEasingCurve(QEasingCurve.Type.OutQuint)
        pos_anim.setStartValue(self.stage.pos())
        pos_anim.setEndValue(QPoint(0, 28))

        grp = QParallelAnimationGroup(self)
        grp.addAnimation(op_anim)
        grp.addAnimation(pos_anim)
        grp.finished.connect(self._on_close_finished)
        self._open_anim_group = grp
        grp.start()

    def _on_close_finished(self) -> None:
        if self._is_closing:
            self.hide()
            self.stage.move(0, 0)
            self._opacity_fx.setOpacity(1.0)
            self._is_closing = False

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = float(self.width())
        h = float(self.height())
        painter.fillRect(self.rect(), self._bg_color)

        # Мягкое радиальное виньетирование по краям
        rad = max(w, h) * 0.72
        vig = QRadialGradient(w * 0.5, h * 0.5, rad)
        vig.setColorAt(0.0, QColor(0, 0, 0, 0))
        vig.setColorAt(0.7, QColor(0, 0, 0, 45))
        vig.setColorAt(1.0, QColor(0, 0, 0, 155))
        painter.fillRect(self.rect(), QBrush(vig))
        painter.end()

    # Совместимость с интерфейсом QueueLyricsDrawer
    def set_queue(self, _tracks: List[TrackMeta], _current_index: int) -> None:
        return

    def set_loading_status(self, msg: str) -> None:
        self.karaoke.set_placeholder(msg or "Поиск текста…")

    def set_static_lyrics(self, lines: List[LyricLine], status_label: str = "Точная синхронизация…") -> None:
        if hasattr(self.karaoke, "set_static_lines"):
            self.karaoke.set_static_lines(lines, status_label)
        plain = "\n".join(ln.text for ln in lines) if lines else "Текст песни недоступен"
        self.lyrics_edit.setPlainText(plain)

    def set_synced_lyrics(self, lines: List[LyricLine], source_label: str = "") -> None:
        self.karaoke.set_synced_lines(lines)
        plain = "\n".join(ln.text for ln in lines) if lines else "Текст песни недоступен"
        self.lyrics_edit.setPlainText(plain)

    def _adjust_lyrics_offset(self, delta_ms: int) -> None:
        self._lyrics_offset_ms += int(delta_ms)
        self._update_offset_label()
        if self._current_track_key and self._lyrics_engine is not None and hasattr(self._lyrics_engine, "set_track_offset_ms"):
            self._lyrics_engine.set_track_offset_ms(self._current_track_key, self._lyrics_offset_ms)
        self.karaoke.update_position(max(0, self._last_pos_ms + self._lyrics_offset_ms))

    def set_position_ms(self, pos_ms: int, dur_ms: int = 0) -> None:
        self._last_pos_ms = max(0, int(pos_ms))
        if self._last_pos_ms >= 0:
            self.karaoke.update_position(max(0, self._last_pos_ms + self._lyrics_offset_ms))
        if dur_ms > 0:
            self.progress_bar.set_position(pos_ms, dur_ms)
        else:
            cur_meta = self.ctrl.current_track_meta() if (self.ctrl and hasattr(self.ctrl, "current_track_meta")) else None
            d = int(getattr(self.ctrl, "_duration_ms", 0) or (cur_meta.duration_ms if cur_meta else 0) or 0)
            self.progress_bar.set_position(pos_ms, d)

    def set_lyrics(self, lyrics_text: str, ok: bool = True, error_msg: str = "") -> None:
        clean = str(lyrics_text or "").strip()
        if ok and clean:
            self.lyrics_edit.setPlainText(clean)
            if not self.karaoke._lines:
                from lyrics_engine import distribute_plain_lyrics, has_lrc_timestamps, parse_lrc

                if has_lrc_timestamps(clean):
                    self.karaoke.set_synced_lines(parse_lrc(clean))
                else:
                    self.karaoke.set_synced_lines(distribute_plain_lyrics(clean, 180000))
        elif error_msg:
            self.lyrics_edit.setPlainText(error_msg)
            self.karaoke.set_placeholder(error_msg)
        else:
            self.lyrics_edit.setPlainText("Текст песни недоступен")
            self.karaoke.set_placeholder("Текст песни недоступен")
