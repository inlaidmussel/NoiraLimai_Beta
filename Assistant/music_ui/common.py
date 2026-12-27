"""Общие константы, QSS-тема, хелперы обложек/цветов, кэш, диалоги и базовые контролы NoiraMusic."""

from __future__ import annotations

import math
import re
import threading
import time
from pathlib import Path
from typing import (
    Any,
    Dict,
    List,
    Optional,
    Tuple,
)
from urllib.parse import parse_qs, urlparse

from PySide6.QtCore import (
    QEasingCurve,
    QObject,
    QParallelAnimationGroup,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui_theme import (
    SVG_DOWNLOAD,
    SVG_MUSIC,
    SVG_VOLUME,
    SVG_VOLUME_LOW,
    SVG_VOLUME_MUTE,
    create_svg_icon,
    svg_to_pixmap,
)
from yandex_music_service import TrackMeta


YANDEX_OAUTH_URL = (
    "https://oauth.yandex.ru/authorize?response_type=token&client_id=23cabbbdc6cd418abb4b39c32c41195d"
)


def extract_yandex_oauth_token(raw_text: str) -> str:
    """Извлекает чистый OAuth-токен из строки, полного URL редиректа или заголовка OAuth."""
    text = str(raw_text or "").strip()
    if not text:
        return ""
    if text.lower().startswith("oauth "):
        text = text[6:].strip()
    elif text.lower().startswith("bearer "):
        text = text[7:].strip()

    if "access_token=" in text:
        parsed = urlparse(text if "://" in text else f"https://dummy/?{text.lstrip('#?')}")
        for chunk in (parsed.fragment, parsed.query):
            if chunk:
                params = parse_qs(chunk)
                vals = params.get("access_token")
                if vals and vals[0].strip():
                    return vals[0].strip()
        m = re.search(r"access_token=([^&\s#]+)", text)
        if m:
            return m.group(1).strip()

    return text


def _fmt_ms(ms: int) -> str:
    sec = max(0, int(ms) // 1000)
    m, s = divmod(sec, 60)
    return f"{m}:{s:02d}"


def _format_track_line(meta: TrackMeta) -> str:
    artist = meta.artist_str or ", ".join(meta.artists)
    if artist and meta.title:
        return f"{artist} — {meta.title}"
    return meta.title or "Без названия"


def _make_rounded_cover_pixmap(
    image_bytes: Optional[bytes],
    size: int = 48,
    radius: int = 12,
    rim_color: Optional[QColor] = None,
) -> QPixmap:
    """Создаёт квадратный QPixmap со скруглёнными углами и опциональным световым ободком."""
    canvas = QPixmap(size, size)
    canvas.fill(Qt.GlobalColor.transparent)

    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, size, size), float(radius), float(radius))
    painter.setClipPath(clip)

    loaded = QPixmap()
    if isinstance(image_bytes, QPixmap):
        loaded = image_bytes
    elif image_bytes:
        loaded.loadFromData(image_bytes)

    if not loaded.isNull():
        scaled = loaded.scaled(
            size,
            size,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        sx = max(0, (scaled.width() - size) // 2)
        sy = max(0, (scaled.height() - size) // 2)
        painter.drawPixmap(0, 0, scaled, sx, sy, size, size)
    else:
        # Минималистичная тёмная OLED-заглушка с фирменным логотипом Noira в центре
        painter.fillRect(0, 0, size, size, QColor("#0B0B0E"))
        try:
            from music_yandex_shell import draw_noira_planet_icon
            draw_noira_planet_icon(
                painter,
                size / 2.0,
                size / 2.0,
                size * 0.34,
                QColor("#FFE600"),
                QColor("#8B5CF6"),
                tilt_deg=-24.0,
            )
        except Exception:
            ico_sz = max(14, size // 2)
            ico_pm = svg_to_pixmap(SVG_MUSIC, "#FFE600", ico_sz)
            off = (size - ico_sz) // 2
            painter.drawPixmap(off, off, ico_pm)

    painter.setClipping(False)
    if rim_color is not None and rim_color.isValid():
        border_col = QColor(rim_color.red(), rim_color.green(), rim_color.blue(), 110)
    else:
        border_col = QColor(255, 255, 255, 28)
    painter.setPen(QPen(border_col, 1.0))
    painter.drawRoundedRect(QRectF(0.5, 0.5, size - 1.0, size - 1.0), float(radius), float(radius))
    painter.end()
    return canvas


def _normalize_hsv_accent(h: float, s: float, v: float) -> QColor:
    """Нормализует насыщенность (0.55..0.85) и яркость (0.65..0.90) акцентного свечения."""
    h_norm = h % 1.0
    s_norm = max(0.55, min(0.85, float(s)))
    v_norm = max(0.65, min(0.90, float(v)))
    return QColor.fromHsvF(h_norm, s_norm, v_norm)


def extract_cover_palette(source: Any) -> Tuple[QColor, QColor, bool]:
    """
    Извлекает гармоничную пару цветов (primary_glow, secondary_glow, is_monochrome) из обложки.
    Уменьшает изображение до 32x32, анализирует пиксели в HSV с фильтрацией тёмных/пустых областей.
    Для монохромных/чёрно-белых обложек возвращает платиново-лунный градиент (#CBD5E1 / #94A3B8).
    """
    default_pair = (QColor("#8B5CF6"), QColor("#C084FC"), False)
    if source is None:
        return default_pair

    img = QImage()
    if isinstance(source, QPixmap):
        if source.isNull():
            return default_pair
        img = source.toImage()
    elif isinstance(source, QImage):
        if source.isNull():
            return default_pair
        img = source
    elif isinstance(source, (bytes, bytearray, memoryview)):
        if not source or not img.loadFromData(bytes(source)) or img.isNull():
            return default_pair
    else:
        return default_pair

    tiny = img.scaled(
        32,
        32,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )

    all_sat_sum = 0.0
    all_cnt = 0
    num_bins = 24
    bin_weights = [0.0] * num_bins
    bin_hue_sin = [0.0] * num_bins
    bin_hue_cos = [0.0] * num_bins
    bin_s_sum = [0.0] * num_bins
    bin_v_sum = [0.0] * num_bins

    for y in range(tiny.height()):
        for x in range(tiny.width()):
            c = tiny.pixelColor(x, y)
            if c.alphaF() < 0.25:
                continue
            s = c.saturationF()
            v = c.valueF()
            if v > 0.05:
                all_sat_sum += s
                all_cnt += 1
            if v < 0.18:
                continue
            if s < 0.12 and v > 0.88:
                continue
            h = c.hueF()
            if h < 0.0:
                continue
            b_idx = int(h * num_bins) % num_bins
            w = (0.35 + s * 2.2) * (0.4 + v * 0.6)
            angle = h * math.tau
            bin_weights[b_idx] += w
            bin_hue_sin[b_idx] += math.sin(angle) * w
            bin_hue_cos[b_idx] += math.cos(angle) * w
            bin_s_sum[b_idx] += s * w
            bin_v_sum[b_idx] += v * w

    if all_cnt == 0:
        return default_pair

    avg_sat = all_sat_sum / float(all_cnt)
    if avg_sat < 0.10:
        return QColor("#CBD5E1"), QColor("#94A3B8"), True

    total_w = sum(bin_weights)
    if total_w <= 0.05:
        return QColor("#CBD5E1"), QColor("#94A3B8"), True

    best_idx = max(range(num_bins), key=lambda i: bin_weights[i])
    best_w = bin_weights[best_idx]
    if best_w <= 0.01:
        return QColor("#CBD5E1"), QColor("#94A3B8"), True

    def _color_from_bin(idx: int) -> Tuple[QColor, float]:
        w = bin_weights[idx]
        avg_ang = math.atan2(bin_hue_sin[idx], bin_hue_cos[idx])
        h = (avg_ang / math.tau) % 1.0
        s = bin_s_sum[idx] / w
        v = bin_v_sum[idx] / w
        return _normalize_hsv_accent(h, s, v), h

    primary, h_primary = _color_from_bin(best_idx)

    # Вторичный гармоничный цвет: ищем заметный оттенок >= 45° от основного или сдвигаем на +38°
    second_idx = -1
    second_best_w = 0.0
    for idx in range(num_bins):
        if idx == best_idx:
            continue
        dist = min((idx - best_idx) % num_bins, (best_idx - idx) % num_bins)
        if dist >= 3 and bin_weights[idx] > second_best_w:
            second_best_w = bin_weights[idx]
            second_idx = idx

    if second_idx >= 0 and second_best_w >= best_w * 0.22:
        secondary, _ = _color_from_bin(second_idx)
    else:
        secondary = _normalize_hsv_accent(h_primary + 0.105, primary.saturationF() * 0.92, primary.valueF() * 0.88)

    return primary, secondary, False


def _extract_dominant_color(image_bytes: Optional[bytes], fallback: str = "#7C3AED") -> QColor:
    """Совместимая обёртка над `extract_cover_palette`, возвращающая primary_glow."""
    if not image_bytes:
        return QColor(fallback)
    primary, _secondary, _mono = extract_cover_palette(image_bytes)
    return primary


NOIRA_MUSIC_QSS = """
#NoiraMusicView {
    background-color: #000000;
    color: #F4F4F5;
}
#NoiraMusicSidebar {
    background-color: #000000;
    border: none;
    border-radius: 0px;
}
#NoiraMusicBrand {
    color: #FFE600;
    font-size: 18px;
    font-weight: 800;
    letter-spacing: -0.2px;
    background: transparent;
}
#NoiraMusicSubBrand {
    color: #787882;
    font-size: 11px;
    background: transparent;
}
QPushButton.noira-nav-btn {
    background-color: transparent;
    border: none;
    border-radius: 8px;
    color: #8A8A93;
    font-size: 14px;
    font-weight: 500;
    text-align: left;
    padding: 0px 10px;
    min-height: 36px;
    max-height: 36px;
}
QPushButton.noira-nav-btn:hover {
    background-color: transparent;
    color: #FFFFFF;
}
QPushButton.noira-nav-btn:checked {
    background-color: transparent;
    color: #FFFFFF;
    font-weight: 700;
}
#NoiraNavIndicator {
    background-color: transparent;
    border: none;
    border-radius: 0px;
}
#BackToChatBtn {
    background-color: #0B0B0F;
    border: 1px solid #18181D;
    border-radius: 8px;
    color: #A1A1AA;
    font-size: 12px;
    font-weight: 500;
    min-height: 32px;
    padding: 0px 12px;
}
#BackToChatBtn:hover {
    background-color: #121217;
    border-color: #272730;
    color: #FFFFFF;
}
#WavePage, #CollectionPage, #LocalFilesPage, #MusicSettingsPage {
    background-color: #000000;
}
QFrame.noira-card {
    background-color: #0B0B0F;
    border: 1px solid #18181D;
    border-radius: 12px;
}
QFrame.noira-banner {
    background-color: rgba(124, 58, 237, 0.12);
    border: 1px solid rgba(139, 92, 246, 0.35);
    border-radius: 10px;
}
#WaveTuneBtn {
    background-color: rgba(255, 255, 255, 0.08);
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 14px;
    color: #E4E4E7;
    font-size: 11px;
    font-weight: 600;
    padding: 0px 10px;
}
#WaveTuneBtn:hover {
    background-color: rgba(255, 255, 255, 0.14);
    border-color: rgba(255, 255, 255, 0.24);
    color: #FFFFFF;
}
#WaveTuneBtn:checked {
    background-color: rgba(139, 92, 246, 0.22);
    border-color: #8B5CF6;
    color: #FFFFFF;
}
#WaveSettingsPopover {
    background-color: rgba(11, 11, 15, 0.88);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 14px;
}
#WavePlayPauseBtn {
    background-color: #FFE600;
    border: none;
    border-radius: 27px;
    color: #000000;
    padding: 0px;
    min-width: 54px;
    max-width: 54px;
    min-height: 54px;
    max-height: 54px;
}
#WavePlayPauseBtn:hover {
    background-color: #FFF04D;
    border: none;
}
#WavePlayPauseBtn:pressed {
    background-color: #E6CF00;
}
QPushButton[class="wave-glass-circle"],
QPushButton.wave-glass-circle {
    background-color: rgba(255, 255, 255, 0.10);
    border: none;
    border-radius: 20px;
    color: #F4F4F5;
    padding: 0px;
}
QPushButton[class="wave-glass-circle"]:hover,
QPushButton.wave-glass-circle:hover {
    background-color: rgba(255, 255, 255, 0.18);
    border: none;
}
QPushButton[class="wave-glass-circle"]:checked,
QPushButton.wave-glass-circle:checked {
    background-color: rgba(255, 255, 255, 0.22);
    border: none;
}
QPushButton[class="wave-chip"] {
    background-color: #0B0B0F;
    border: 1px solid #18181D;
    border-radius: 8px;
    color: #A1A1AA;
    font-size: 11px;
    font-weight: 500;
    padding: 5px 12px;
}
QPushButton[class="wave-chip"]:hover {
    background-color: #121216;
    border-color: #272730;
    color: #F4F4F5;
}
QPushButton[class="wave-chip"]:checked {
    background-color: rgba(124, 58, 237, 0.22);
    border: 1px solid #7C3AED;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton.noira-primary-btn {
    background-color: #8B5CF6;
    border: none;
    border-radius: 8px;
    color: #FFFFFF;
    font-size: 12px;
    font-weight: 600;
    min-height: 32px;
    padding: 0px 14px;
}
QPushButton.noira-primary-btn:hover {
    background-color: #7C3AED;
}
QPushButton.noira-primary-btn:disabled {
    background-color: #121216;
    color: #52525B;
}
QPushButton.noira-secondary-btn {
    background-color: #121216;
    border: 1px solid #272730;
    border-radius: 8px;
    color: #E4E4E7;
    font-size: 12px;
    font-weight: 600;
    min-height: 32px;
    padding: 0px 12px;
}
QPushButton.noira-secondary-btn:hover {
    border-color: #32323E;
    background-color: #18181E;
    color: #FFFFFF;
}
QListWidget.noira-list {
    background-color: #0B0B0F;
    border: 1px solid #18181D;
    border-radius: 12px;
    color: #F4F4F5;
    font-size: 12px;
    padding: 4px;
    outline: none;
}
QListWidget.noira-list::item {
    padding: 8px 10px;
    border-radius: 8px;
}
QListWidget.noira-list::item:hover {
    background-color: #121216;
}
QListWidget.noira-list::item:selected {
    background-color: rgba(124, 58, 237, 0.24);
    border: 1px solid #7C3AED;
    color: #FFFFFF;
    font-weight: 600;
}
QLineEdit.noira-input, QComboBox.noira-combo {
    background-color: #08080A;
    border: 1px solid #1E1E24;
    border-radius: 8px;
    color: #F4F4F5;
    padding: 8px 12px;
    font-size: 12px;
}
QLineEdit.noira-input:focus, QComboBox.noira-combo:focus {
    border-color: #8B5CF6;
}
QComboBox.noira-combo QAbstractItemView {
    background-color: #0B0B0F;
    color: #F4F4F5;
    border: 1px solid #272730;
    selection-background-color: #7C3AED;
}
#QueueLyricsDrawer {
    background-color: #050507;
    border-left: 1px solid #18181D;
    border-radius: 12px;
}
#LyricsTextEdit {
    background-color: #0B0B0F;
    border: 1px solid #18181D;
    border-radius: 10px;
    color: #E4E4E7;
    font-size: 13px;
    padding: 10px;
}
#BottomPlayerBar {
    background-color: #050507;
    border: 1px solid #18181D;
    border-radius: 12px;
}
QSlider.noira-slider::groove:horizontal {
    height: 4px;
    background: #18181D;
    border-radius: 2px;
}
QSlider.noira-slider::handle:horizontal {
    width: 10px;
    height: 10px;
    margin: -3px 0;
    background: #F4F4F5;
    border: 1px solid #8B5CF6;
    border-radius: 5px;
}
QSlider.noira-slider::sub-page:horizontal {
    background: #8B5CF6;
    border-radius: 2px;
}
#PlayPauseBtn {
    background-color: #8B5CF6;
    border: none;
    border-radius: 18px;
    color: #FFFFFF;
}
#PlayPauseBtn:hover {
    background-color: #7C3AED;
}
QPushButton.bar-icon-btn {
    background-color: #121216;
    border: 1px solid #1E1E24;
    border-radius: 8px;
    color: #A1A1AA;
    font-size: 12px;
    font-weight: 600;
}
QPushButton.bar-icon-btn:hover {
    border-color: #272730;
    background-color: #18181E;
    color: #FFFFFF;
}
QPushButton.bar-icon-btn:checked {
    background-color: rgba(139, 92, 246, 0.22);
    border-color: #8B5CF6;
    color: #FFFFFF;
}
#DrawerToggleBtn {
    padding: 0 10px;
}
"""


def _lerp_qcolor(a: QColor, b: QColor, t: float) -> QColor:
    tt = max(0.0, min(1.0, float(t)))
    return QColor(
        int(a.red() + (b.red() - a.red()) * tt),
        int(a.green() + (b.green() - a.green()) * tt),
        int(a.blue() + (b.blue() - a.blue()) * tt),
        int(a.alpha() + (b.alpha() - a.alpha()) * tt),
    )


class ClickableArtistLabel(QLabel):
    """Интерактивная подпись исполнителя (поддерживает нескольких артистов через запятую)."""

    artist_clicked = Signal(str)

    def __init__(
        self,
        text: str = "",
        *,
        base_color: str = "#71717A",
        hover_color: str = "#FFFFFF",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._raw_text = ""
        self._base_color = base_color
        self._hover_color = hover_color
        self._hovered = False
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setOpenExternalLinks(False)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.linkActivated.connect(self._on_link_activated)
        self.setText(text)

    def setText(self, text: str) -> None:  # type: ignore[override]
        self._raw_text = str(text or "")
        self._render_html()

    def text(self) -> str:  # type: ignore[override]
        return self._raw_text

    def _render_html(self) -> None:
        import html as _html
        raw = self._raw_text.strip()
        if not raw or raw.upper() in ("NOIRAMUSIC", "МОЯ ВОЛНА", "ВЫБЕРИТЕ ТРЕК", "НЕИЗВЕСТНЫЙ ИСПОЛНИТЕЛЬ"):
            super().setText(_html.escape(raw))
            return
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        col = self._hover_color if self._hovered else self._base_color
        deco = "underline" if self._hovered else "none"
        links = [
            f'<a href="artist:{_html.escape(p, quote=True)}" style="color:{col}; text-decoration:{deco};">{_html.escape(p)}</a>'
            for p in parts
        ]
        super().setText(", ".join(links))

    def _on_link_activated(self, href: str) -> None:
        if href.startswith("artist:"):
            name = href[7:].strip()
            if name:
                self.artist_clicked.emit(name)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self._render_html()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._render_html()
        super().leaveEvent(event)


class _VerticalVolumeSlider(QWidget):
    """Ультратонкий вертикальный слайдер громкости: серая дорожка 4px + белая полоса #FFFFFF."""

    value_changed = Signal(int)
    slider_pressed = Signal()
    slider_released = Signal()
    wheel_step = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedSize(26, 152)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._value: int = 75
        self._accent: QColor = QColor("#FFFFFF")
        self._dragging: bool = False
        self._hovered: bool = False

    def value(self) -> int:
        return self._value

    def set_value(self, val: int) -> None:
        clamped = max(0, min(100, int(val)))
        if clamped != self._value:
            self._value = clamped
            self.update()

    def set_accent_color(self, color: QColor) -> None:
        if color is not None and color.isValid():
            self._accent = QColor("#FFFFFF")
            self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def _y_to_value(self, y: float) -> int:
        pad = 6.0
        usable = max(1.0, float(self.height()) - 2.0 * pad)
        ratio = 1.0 - (y - pad) / usable
        return max(0, min(100, int(round(ratio * 100.0))))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self.slider_pressed.emit()
            val = self._y_to_value(event.position().y())
            self.set_value(val)
            self.value_changed.emit(val)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            val = self._y_to_value(event.position().y())
            if val != self._value:
                self.set_value(val)
                self.value_changed.emit(val)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self.slider_released.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta != 0:
            self.wheel_step.emit(5 if delta > 0 else -5)
            event.accept()
            return
        super().wheelEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)

        cx = self.width() / 2.0
        pad = 6.0
        top_y = pad
        bot_y = self.height() - pad
        track_h = max(1.0, bot_y - top_y)
        track_w = 4.0

        # Тонкая серая дорожка 4px
        painter.setBrush(QColor(255, 255, 255, 58))
        painter.drawRoundedRect(QRectF(cx - track_w / 2.0, top_y, track_w, track_h), 2.0, 2.0)

        # Белая полоса текущего уровня громкости #FFFFFF снизу вверх
        ratio = max(0.0, min(1.0, self._value / 100.0))
        fill_h = track_h * ratio
        knob_y = bot_y - fill_h
        if fill_h > 0.5:
            painter.setBrush(QColor("#FFFFFF"))
            painter.drawRoundedRect(QRectF(cx - track_w / 2.0, knob_y, track_w, fill_h), 2.0, 2.0)

        if self._hovered or self._dragging:
            painter.setBrush(QColor("#FFFFFF"))
            painter.drawEllipse(QPointF(cx, knob_y), 5.0, 5.0)


class VolumePopover(QWidget):
    """Узкая вертикальная стеклянная капсула громкости 34x180px над кнопкой динамика."""

    CAPSULE_W = 34
    CAPSULE_H = 180
    SHADOW_PAD = 8

    volume_changed = Signal(int)
    mute_toggled = Signal()

    def __init__(self, controller: Any, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.ctrl = controller
        self.setObjectName("VolumePopover")
        self.setWindowFlags(
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(self.CAPSULE_W + self.SHADOW_PAD * 2, self.CAPSULE_H + self.SHADOW_PAD * 2)

        self._last_nonzero_vol: int = max(10, int(self.ctrl.store.get_volume() or 75))
        self.last_closed_ts: float = 0.0
        self._cursor_inside: bool = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(self.SHADOW_PAD, self.SHADOW_PAD, self.SHADOW_PAD, self.SHADOW_PAD)
        outer.setSpacing(0)

        self.capsule = QFrame(self)
        self.capsule.setObjectName("VolumePopoverCapsule")
        self.capsule.setFixedSize(self.CAPSULE_W, self.CAPSULE_H)
        self.capsule.setStyleSheet(
            """
            #VolumePopoverCapsule {
                background-color: rgba(24, 24, 30, 0.78);
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 17px;
            }
            """
        )
        shadow = QGraphicsDropShadowEffect(self.capsule)
        shadow.setBlurRadius(18)
        shadow.setOffset(0, 5)
        shadow.setColor(QColor(0, 0, 0, 145))
        self.capsule.setGraphicsEffect(shadow)

        cap_lay = QVBoxLayout(self.capsule)
        cap_lay.setContentsMargins(4, 14, 4, 14)
        cap_lay.setSpacing(0)
        cap_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # Сохраняем pct_lbl и mute_btn скрытыми для обратной программной совместимости
        self.pct_lbl = QLabel("75%", self.capsule)
        self.pct_lbl.setVisible(False)

        self.slider = _VerticalVolumeSlider(self.capsule)
        self.slider.slider_pressed.connect(self._on_slider_pressed)
        self.slider.slider_released.connect(self._on_slider_released)
        self.slider.value_changed.connect(self._on_slider_value)
        self.slider.wheel_step.connect(self.step_volume)
        cap_lay.addWidget(self.slider, 0, Qt.AlignmentFlag.AlignCenter)

        self.mute_btn = QPushButton(self.capsule)
        self.mute_btn.setVisible(False)
        self.mute_btn.clicked.connect(self._on_mute_clicked)

        outer.addWidget(self.capsule)

        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.setInterval(2600)
        self._idle_timer.timeout.connect(self.close_animated)

        self._open_group: Optional[QParallelAnimationGroup] = None
        self.sync_from_ctrl()

    def enterEvent(self, event) -> None:
        self._cursor_inside = True
        self._idle_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._cursor_inside = False
        self._idle_timer.start(420)
        super().leaveEvent(event)

    def set_accent_color(self, color: QColor) -> None:
        self.slider.set_accent_color(color)

    def sync_from_ctrl(self) -> None:
        vol = int(self.ctrl.store.get_volume())
        muted = bool(self.ctrl.get_muted()) if hasattr(self.ctrl, "get_muted") else False
        if vol > 0:
            self._last_nonzero_vol = vol
        eff_vol = 0 if muted else vol
        self.slider.set_value(eff_vol)
        self.pct_lbl.setText(f"{eff_vol}%")
        if muted or eff_vol == 0:
            ico = SVG_VOLUME_MUTE
        elif eff_vol < 50:
            ico = SVG_VOLUME_LOW
        else:
            ico = SVG_VOLUME
        self.mute_btn.setIcon(create_svg_icon(ico, "#F4F4F5" if not muted else "#EF4444", "#FFFFFF", 14))
        self.mute_btn.setIconSize(QSize(14, 14))

    def _on_slider_pressed(self) -> None:
        self._idle_timer.stop()

    def _on_slider_released(self) -> None:
        self._idle_timer.start()

    def _on_slider_value(self, val: int) -> None:
        if val > 0:
            self._last_nonzero_vol = val
            if hasattr(self.ctrl, "get_muted") and self.ctrl.get_muted():
                self.ctrl.set_muted(False)
        self.ctrl.set_volume(val)
        self.pct_lbl.setText(f"{val}%")
        self.volume_changed.emit(val)

    def _on_mute_clicked(self) -> None:
        vol = int(self.ctrl.store.get_volume())
        muted = bool(self.ctrl.get_muted()) if hasattr(self.ctrl, "get_muted") else False
        if muted or vol == 0:
            if hasattr(self.ctrl, "set_muted"):
                self.ctrl.set_muted(False)
            if vol == 0:
                self.ctrl.set_volume(self._last_nonzero_vol or 75)
        else:
            self._last_nonzero_vol = vol
            if hasattr(self.ctrl, "set_muted"):
                self.ctrl.set_muted(True)
        self.sync_from_ctrl()
        self.mute_toggled.emit()
        self._idle_timer.start()

    def step_volume(self, delta_pct: int) -> None:
        muted = bool(self.ctrl.get_muted()) if hasattr(self.ctrl, "get_muted") else False
        cur = 0 if muted else int(self.ctrl.store.get_volume())
        nxt = max(0, min(100, cur + int(delta_pct)))
        if nxt > 0 and muted and hasattr(self.ctrl, "set_muted"):
            self.ctrl.set_muted(False)
        self.ctrl.set_volume(nxt)
        self.sync_from_ctrl()
        if self.isVisible():
            self._idle_timer.start()

    def open_above(self, anchor_btn: QWidget) -> None:
        self.sync_from_ctrl()
        btn_global = anchor_btn.mapToGlobal(QPoint(0, 0))
        target_x = btn_global.x() + (anchor_btn.width() - self.width()) // 2
        target_y = btn_global.y() - (self.CAPSULE_H + self.SHADOW_PAD) - 10

        screen = QApplication.screenAt(btn_global) or QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            target_x = max(avail.left() + 6, min(avail.right() - self.width() - 6, target_x))
            if target_y < avail.top() + 6:
                target_y = btn_global.y() + anchor_btn.height() + 10 - self.SHADOW_PAD

        if self._open_group is not None:
            try:
                self._open_group.stop()
            except Exception:
                pass

        start_pos = QPoint(target_x, target_y + 8)
        end_pos = QPoint(target_x, target_y)
        self.move(start_pos)
        self.setWindowOpacity(0.0)
        self.show()

        anim_pos = QPropertyAnimation(self, b"pos", self)
        anim_pos.setDuration(200)
        anim_pos.setStartValue(start_pos)
        anim_pos.setEndValue(end_pos)
        anim_pos.setEasingCurve(QEasingCurve.Type.OutCubic)

        anim_op = QPropertyAnimation(self, b"windowOpacity", self)
        anim_op.setDuration(200)
        anim_op.setStartValue(0.0)
        anim_op.setEndValue(1.0)
        anim_op.setEasingCurve(QEasingCurve.Type.OutCubic)

        grp = QParallelAnimationGroup(self)
        grp.addAnimation(anim_pos)
        grp.addAnimation(anim_op)
        self._open_group = grp
        grp.start()
        self._idle_timer.start()

    def close_animated(self) -> None:
        self._idle_timer.stop()
        if self.isVisible():
            self.hide()

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta != 0:
            self.step_volume(5 if delta > 0 else -5)
            event.accept()
            return
        super().wheelEvent(event)

    def hideEvent(self, event) -> None:
        self._idle_timer.stop()
        self.last_closed_ts = time.monotonic()
        super().hideEvent(event)


class _HeroVolumeButton(QPushButton):
    """Круглая кнопка громкости с поддержкой колёсика мыши и открытия слайдера при наведении."""

    wheel_volume_step = Signal(int)
    hovered_in = Signal()
    hovered_out = Signal()

    def enterEvent(self, event) -> None:
        self.hovered_in.emit()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.hovered_out.emit()
        super().leaveEvent(event)

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta != 0:
            self.wheel_volume_step.emit(5 if delta > 0 else -5)
            event.accept()
            return
        super().wheelEvent(event)


_COVER_HTTP_LOCK = threading.Lock()


_COVER_HTTP_SESSION: Any = None


_COVER_FETCH_POOL: Any = None


def _get_shared_cover_session():
    global _COVER_HTTP_SESSION
    with _COVER_HTTP_LOCK:
        if _COVER_HTTP_SESSION is None:
            import requests
            s = requests.Session()
            s.headers.update({"User-Agent": "NoiraLimai/5.0"})
            _COVER_HTTP_SESSION = s
        return _COVER_HTTP_SESSION


def _get_shared_cover_pool():
    global _COVER_FETCH_POOL
    with _COVER_HTTP_LOCK:
        if _COVER_FETCH_POOL is None:
            from concurrent.futures import ThreadPoolExecutor
            _COVER_FETCH_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="noira-cover")
        return _COVER_FETCH_POOL


def _cover_disk_cache_path(url: str) -> Path:
    import hashlib
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    return Path(__file__).resolve().parent / "music_cache" / "covers" / f"{digest}.jpg"


class _CollectionCoverCache(QObject):
    """Асинхронный кэш обложек для карточек и строк коллекции (с fallback на градиент)."""

    cover_loaded = Signal(str, bytes)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._cache: Dict[str, bytes] = {}
        self._inflight: set[str] = set()
        self._inflight_lock = threading.Lock()
        self._targets: Dict[str, List[Tuple[QLabel, int, int]]] = {}
        self._ym_service: Any = None
        self._bound_ym: Any = None
        import queue as _q
        self._fetch_q: "_q.SimpleQueue[Tuple[str, bytes]]" = _q.SimpleQueue()
        self._fetch_timer = QTimer(self)
        self._fetch_timer.setInterval(35)
        self._fetch_timer.timeout.connect(self._drain_fetch_q)
        self._fetch_timer.start()

    def _drain_fetch_q(self) -> None:
        import queue as _q
        for _ in range(16):
            try:
                url, data = self._fetch_q.get_nowait()
            except _q.Empty:
                break
            self._on_cover_ready(url, data)

    def bind_ym_service(self, ym_service: Any) -> None:
        if self._bound_ym is ym_service:
            return
        if self._bound_ym is not None and hasattr(self._bound_ym, "cover_ready"):
            try:
                self._bound_ym.cover_ready.disconnect(self._on_cover_ready)
            except Exception:
                pass
        self._bound_ym = ym_service
        self._ym_service = ym_service
        if ym_service is not None and hasattr(ym_service, "cover_ready"):
            try:
                ym_service.cover_ready.connect(self._on_cover_ready)
            except Exception:
                pass

    def bind_label(self, url: str, label: QLabel, size: int, radius: int) -> None:
        clean = str(url or "").strip()
        if not clean:
            label.setPixmap(_make_rounded_cover_pixmap(None, size, radius))
            return
        if clean in self._cache:
            label.setPixmap(_make_rounded_cover_pixmap(self._cache[clean], size, radius))
            return
        if not clean.startswith(("http://", "https://")):
            lp = Path(clean)
            if lp.is_file():
                try:
                    raw_local = lp.read_bytes()
                    if raw_local:
                        if len(self._cache) > 400:
                            self._cache.clear()
                        self._cache[clean] = raw_local
                        label.setPixmap(_make_rounded_cover_pixmap(raw_local, size, radius))
                        return
                except Exception:
                    pass
            label.setPixmap(_make_rounded_cover_pixmap(None, size, radius))
            return
        label.setPixmap(_make_rounded_cover_pixmap(None, size, radius))
        self._targets.setdefault(clean, []).append((label, size, radius))
        with self._inflight_lock:
            if clean in self._inflight:
                return
            self._inflight.add(clean)
        if self._ym_service is not None and callable(getattr(self._ym_service, "request_cover_async", None)):
            try:
                self._ym_service.request_cover_async(clean)
                return
            except Exception:
                pass
        # Ограниченный пул (4 потока) + общий requests.Session (1 SSL-контекст) + дисковый кэш
        def _fetch() -> None:
            try:
                disk_p = _cover_disk_cache_path(clean)
                if disk_p.is_file():
                    raw = disk_p.read_bytes()
                    if raw:
                        self._fetch_q.put((clean, raw))
                        return
                sess = _get_shared_cover_session()
                r = sess.get(clean, timeout=8)
                if r.status_code == 200 and r.content:
                    try:
                        disk_p.parent.mkdir(parents=True, exist_ok=True)
                        disk_p.write_bytes(r.content)
                    except Exception:
                        pass
                    self._fetch_q.put((clean, r.content))
                    return
            except Exception:
                pass
            with self._inflight_lock:
                self._inflight.discard(clean)

        _get_shared_cover_pool().submit(_fetch)

    def clear_targets(self) -> None:
        self._targets.clear()

    def get_bytes(self, url: str) -> Optional[bytes]:
        return self._cache.get(str(url or "").strip())

    def _on_cover_ready(self, url: str, data: bytes) -> None:
        clean = str(url or "").strip()
        with self._inflight_lock:
            self._inflight.discard(clean)
        if not clean or not data:
            return
        if len(self._cache) > 400:
            self._cache.clear()
        self._cache[clean] = data
        for lbl, sz, rad in self._targets.pop(clean, []):
            try:
                if lbl is not None:
                    lbl.setPixmap(_make_rounded_cover_pixmap(data, sz, rad))
            except (RuntimeError, ReferenceError):
                pass


class CreatePlaylistDialog(QDialog):
    """Тёмная модалка создания пользовательского плейлиста (#050507, 1px #22222A, без эмодзи)."""

    SWATCHES: List[str] = ["#8B5CF6", "#EC4899", "#38BDF8", "#10B981", "#F59E0B", "#EF4444"]

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("CreatePlaylistDialog")
        self.setWindowTitle("Создать плейлист")
        self.setFixedWidth(380)
        self.selected_color: str = self.SWATCHES[0]
        self.selected_cover_path: str = ""
        self.setStyleSheet(
            "QDialog#CreatePlaylistDialog { background: #050507; border: 1px solid #22222A; border-radius: 14px; color: #F4F4F5; }"
            "QLineEdit { background: #0B0B0E; border: 1px solid #1E1E24; border-radius: 8px; padding: 8px 12px; color: #F4F4F5; font-size: 13px; }"
            "QLineEdit:focus { border-color: #8B5CF6; }"
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        hdr = QLabel("Новый плейлист")
        hdr.setStyleSheet("color: #F4F4F5; font-size: 16px; font-weight: 700; background: transparent;")
        lay.addWidget(hdr)

        self.name_edit = QLineEdit()
        self.name_edit.setObjectName("CreatePlaylistNameInput")
        self.name_edit.setPlaceholderText("Название плейлиста")
        lay.addWidget(self.name_edit)

        col_lbl = QLabel("Цвет обложки")
        col_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600; background: transparent;")
        lay.addWidget(col_lbl)

        sw_row = QHBoxLayout()
        sw_row.setSpacing(8)
        self._swatch_btns: List[QPushButton] = []
        for hx in self.SWATCHES:
            b = QPushButton()
            b.setFixedSize(28, 28)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, c=hx: self._pick_color(c))
            self._swatch_btns.append(b)
            sw_row.addWidget(b)
        sw_row.addStretch()
        lay.addLayout(sw_row)
        self._sync_swatch_styles()

        cov_row = QHBoxLayout()
        cov_row.setSpacing(8)
        self.cover_btn = QPushButton("Выбрать картинку...")
        self.cover_btn.setProperty("class", "noira-secondary-btn")
        self.cover_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cover_btn.clicked.connect(self._pick_cover_file)
        cov_row.addWidget(self.cover_btn)
        self.cover_lbl = QLabel("Градиент по умолчанию")
        self.cover_lbl.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        cov_row.addWidget(self.cover_lbl, 1)
        lay.addLayout(cov_row)

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton("Отмена")
        cancel_btn.setProperty("variant", "ghost")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet(
            "QPushButton { background: transparent; color: #A1A1AA; border: none; padding: 7px 14px; border-radius: 8px; font-size: 12px; }"
            "QPushButton:hover { background: #121217; color: #F4F4F5; }"
        )
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(cancel_btn)

        create_btn = QPushButton("Создать")
        create_btn.setObjectName("ConfirmCreatePlaylistBtn")
        create_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        create_btn.setStyleSheet(
            "QPushButton { background: #8B5CF6; color: #FFFFFF; border: none; padding: 7px 16px; border-radius: 8px; font-size: 12px; font-weight: 700; }"
            "QPushButton:hover { background: #7C3AED; }"
        )
        create_btn.clicked.connect(self._on_submit)
        btns.addWidget(create_btn)
        lay.addLayout(btns)
        self.name_edit.returnPressed.connect(self._on_submit)

    def _pick_color(self, hex_color: str) -> None:
        self.selected_color = hex_color
        self._sync_swatch_styles()

    def _sync_swatch_styles(self) -> None:
        for hx, btn in zip(self.SWATCHES, self._swatch_btns):
            sel = hx == self.selected_color
            btn.setStyleSheet(
                f"QPushButton {{ background: {hx}; border-radius: 14px; "
                f"border: {'2px solid #FFFFFF' if sel else '1px solid rgba(255,255,255,0.15)'}; }}"
            )

    def _pick_cover_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите обложку плейлиста",
            "",
            "Изображения (*.png *.jpg *.jpeg *.webp)",
        )
        if path:
            self.selected_cover_path = path
            self.cover_lbl.setText(Path(path).name)

    def _on_submit(self) -> None:
        if not self.name_edit.text().strip():
            self.name_edit.setFocus()
            return
        self.accept()


def confirm_delete_playlist_dialog(parent: Optional[QWidget], playlist_name: str) -> bool:
    dlg = QDialog(parent)
    dlg.setWindowTitle("Удалить плейлист")
    dlg.setFixedWidth(340)
    dlg.setStyleSheet(
        "QDialog { background: #050507; border: 1px solid #22222A; border-radius: 12px; color: #F4F4F5; }"
    )
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(18, 18, 18, 18)
    lay.setSpacing(12)
    lbl = QLabel(f"Удалить плейлист «{playlist_name}»?")
    lbl.setWordWrap(True)
    lbl.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 600; background: transparent;")
    lay.addWidget(lbl)

    row = QHBoxLayout()
    row.addStretch()
    cancel_b = QPushButton("Отмена")
    cancel_b.setCursor(Qt.CursorShape.PointingHandCursor)
    cancel_b.setStyleSheet(
        "QPushButton { background: transparent; color: #A1A1AA; border: none; padding: 6px 12px; border-radius: 7px; }"
        "QPushButton:hover { background: #121217; color: #F4F4F5; }"
    )
    cancel_b.clicked.connect(dlg.reject)
    row.addWidget(cancel_b)

    del_b = QPushButton("Удалить")
    del_b.setCursor(Qt.CursorShape.PointingHandCursor)
    del_b.setStyleSheet(
        "QPushButton { background: rgba(239, 68, 68, 0.14); color: #EF4444; border: 1px solid rgba(239, 68, 68, 0.3); "
        "padding: 6px 14px; border-radius: 7px; font-weight: 600; }"
        "QPushButton:hover { background: rgba(239, 68, 68, 0.24); }"
    )
    del_b.clicked.connect(dlg.accept)
    row.addWidget(del_b)
    lay.addLayout(row)
    return dlg.exec() == QDialog.DialogCode.Accepted


def _track_meta_to_dict(meta: Any) -> Dict[str, Any]:
    if isinstance(meta, TrackMeta):
        return {
            "id": meta.id,
            "title": meta.title,
            "artist": meta.artist_str or ", ".join(meta.artists) or "Неизвестный исполнитель",
            "source_type": meta.source_type,
            "url": getattr(meta, "stream_entry", "") or meta.local_path or "",
            "cover_url": meta.cover_url or "",
            "duration_ms": int(meta.duration_ms or 0),
        }
    if isinstance(meta, dict):
        return dict(meta)
    return {"id": str(meta), "title": str(meta), "artist": "", "source_type": "local"}


def show_add_to_playlist_menu(
    anchor_widget: QWidget,
    meta: Any,
    ym_service: Any = None,
    on_updated: Optional[Callable[[str], None]] = None,
) -> None:
    """Открывает выпадающее меню всех пользовательских плейлистов для добавления трека."""
    if meta is None:
        return
    from PySide6.QtWidgets import QMenu
    from playlists_store import UserPlaylistsStore

    store = UserPlaylistsStore()
    pls = store.list_playlists()
    menu = QMenu(anchor_widget)
    menu.setStyleSheet(
        "QMenu { background: #0B0B0E; color: #F4F4F5; border: 1px solid #22222A; border-radius: 8px; padding: 4px; }"
        "QMenu::item { padding: 6px 14px; border-radius: 5px; font-size: 12px; }"
        "QMenu::item:selected { background: #18181E; color: #FFFFFF; }"
        "QMenu::separator { height: 1px; background: #1E1E24; margin: 4px 6px; }"
    )

    actions_map: Dict[Any, str] = {}
    for pl in pls:
        pid = str(pl.get("id") or "")
        pname = str(pl.get("name") or "Плейлист")
        act = menu.addAction(pname)
        actions_map[act] = pid

    if pls:
        menu.addSeparator()
    new_act = menu.addAction("+ Создать новый плейлист...")

    chosen = menu.exec(anchor_widget.mapToGlobal(QPoint(0, anchor_widget.height())))
    if chosen is None:
        return

    target_pid = actions_map.get(chosen)
    if chosen == new_act:
        dlg = CreatePlaylistDialog(anchor_widget.window())
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        ok_c, created_pl, _msg = store.create_playlist(
            dlg.name_edit.text().strip(),
            cover_color=dlg.selected_color,
            cover_path=dlg.selected_cover_path,
        )
        if not ok_c and not created_pl:
            return
        target_pid = str(created_pl.get("id") or "")

    if target_pid:
        ok_add, msg_add = store.add_track(target_pid, _track_meta_to_dict(meta))
        # Опциональная синхронизация с Яндекс.Музыкой
        pl_obj = store.get_playlist(target_pid)
        if ok_add and pl_obj and pl_obj.get("ym_kind") and ym_service is not None and ym_service.has_token():
            def _sync_ym_add() -> None:
                try:
                    client, _ = ym_service._ensure_client()
                    if client is not None and getattr(meta, "source_type", "") == "yandex":
                        client.users_playlists_insert_track(
                            kind=pl_obj["ym_kind"],
                            track_id=meta.id,
                            album_id=getattr(meta, "album_id", None),
                        )
                except Exception:
                    pass
            threading.Thread(target=_sync_ym_add, daemon=True).start()
        if on_updated is not None:
            on_updated(msg_add)


_SVG_DOWNLOAD_DONE_CIRCLE = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="12" cy="12" r="9"/>'
    '<polyline points="8.5 12.2 11 14.8 15.8 9.6"/>'
    '</svg>'
)


_SVG_DOWNLOADING_ARROW = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="12" cy="12" r="9" stroke-dasharray="14 8"/>'
    '<line x1="12" y1="8" x2="12" y2="15"/>'
    '<polyline points="9.2 12.5 12 15.3 14.8 12.5"/>'
    '</svg>'
)


class _TrackDownloadButton(QPushButton):
    """Минималистичная векторная кнопка скачивания/оффлайн-статуса трека (без эмодзи)."""

    def __init__(
        self,
        meta: Optional[TrackMeta] = None,
        download_manager: Optional[Any] = None,
        *,
        size: int = 26,
        icon_size: int = 14,
        glass_circle: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.meta: Optional[TrackMeta] = meta
        self._dm: Optional[Any] = download_manager
        self._icon_size = int(icon_size)
        self._glass_circle = bool(glass_circle)
        self._state: str = "idle"
        self.setFixedSize(int(size), int(size))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if self._glass_circle:
            self.setProperty("class", "wave-glass-circle")
        else:
            rad = int(size) // 2
            self.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; border-radius: {rad}px; }}"
                "QPushButton:hover { background: rgba(255,255,255,0.08); }"
            )
        self.clicked.connect(self._on_clicked)
        self.sync_state()

    def set_download_manager(self, dm: Optional[Any]) -> None:
        self._dm = dm
        self.sync_state()

    def set_meta(self, meta: Optional[TrackMeta]) -> None:
        self.meta = meta
        self.sync_state()

    def _track_id(self) -> str:
        if self.meta is None:
            return ""
        return str(getattr(self.meta, "id", "") or "").strip()

    def sync_state(self) -> None:
        tid = self._track_id()
        dm = self._dm
        if not tid or dm is None:
            self._state = "idle"
            self.setEnabled(False)
            self.setToolTip("Скачать для оффлайна")
            self.setIcon(create_svg_icon(SVG_DOWNLOAD, "#52525B", "#71717A", self._icon_size))
            self.setIconSize(QSize(self._icon_size, self._icon_size))
            return
        self.setEnabled(True)
        if dm.is_downloaded(tid):
            self._state = "done"
            self.setToolTip("Скачано · нажмите, чтобы удалить локальную копию")
            self.setIcon(create_svg_icon(_SVG_DOWNLOAD_DONE_CIRCLE, "#10B981", "#34D399", self._icon_size))
        elif dm.is_downloading(tid):
            self._state = "loading"
            self.setToolTip("Скачивание для оффлайна...")
            self.setIcon(create_svg_icon(_SVG_DOWNLOADING_ARROW, "#8B5CF6", "#A78BFA", self._icon_size))
        else:
            self._state = "idle"
            self.setToolTip("Скачать для оффлайна")
            base_c = "#E5E5EA" if self._glass_circle else "#71717A"
            self.setIcon(create_svg_icon(SVG_DOWNLOAD, base_c, "#FFFFFF", self._icon_size))
        self.setIconSize(QSize(self._icon_size, self._icon_size))

    def _on_clicked(self) -> None:
        tid = self._track_id()
        dm = self._dm
        if not tid or dm is None or self.meta is None:
            return
        if dm.is_downloaded(tid):
            from PySide6.QtWidgets import QMenu
            menu = QMenu(self)
            menu.setStyleSheet(
                "QMenu { background: #0B0B0E; color: #F4F4F5; border: 1px solid #22222A; border-radius: 8px; padding: 4px; }"
                "QMenu::item { padding: 6px 14px; border-radius: 5px; font-size: 12px; }"
                "QMenu::item:selected { background: #18181E; color: #EF4444; }"
            )
            rm_act = menu.addAction("Удалить локальную копию")
            if menu.exec(self.mapToGlobal(QPoint(0, self.height()))) == rm_act:
                dm.remove_download(tid)
                self.sync_state()
            return
        if dm.is_downloading(tid):
            return
        dm.enqueue_track(self.meta, source_type="manual")
        self.sync_state()
