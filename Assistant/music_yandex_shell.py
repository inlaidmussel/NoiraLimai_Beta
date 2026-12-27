"""
Assistant/music_yandex_shell.py — 3-колоночные OLED-виджеты в стиле Яндекс Музыки (1-в-1) для NoiraMusic.

Содержит:
- WaveArcWheel: бесконечная цикличная 60 FPS вертикальная дуговая карусель
  (scroll_pos без границ, кратчайшее циклическое смещение delta, инерция,
  мягкий доводчик, полная яркость 5-6 центральных элементов, затухание только
  на верхних/нижних 12%, выразительные асимметричные иконки 58x58px с уникальной геометрией).
- BrandBurstWidget / draw_burst_icon: векторная вспышка/звезда #FFE600.
- SidebarBottomFade: мягкое градиентное затухание списка плейлистов снизу в #000000.
- PlusBadgeWidget: градиентный бейдж «+ Плюс» (#FF4D8D -> #8B5CF6 -> #3B82F6).
- SidebarAvatarWidget: круглая аватарка профиля 36x36px.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

NOIRA_MUSIC_BRAND_NAME = "Noira Music"
BRAND_YELLOW = "#FFE600"

# Минималистичная монохромная SVG-иконка планеты/орбиты Noira (18x18px в меню)
SVG_NOIRA_PLANET = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="12" cy="12" r="5.2"/>'
    '<ellipse cx="12" cy="12" rx="10.2" ry="3.7" transform="rotate(-24 12 12)"/>'
    '<circle cx="19.2" cy="7.0" r="1.0" fill="currentColor" stroke="none"/>'
    '</svg>'
)


def draw_noira_planet_icon(
    painter: QPainter,
    cx: float,
    cy: float,
    outer_r: float,
    color: QColor,
    secondary_color: Optional[QColor] = None,
    *,
    tilt_deg: float = -24.0,
    ring_width: float = 0.0,
) -> None:
    """Фирменная векторная планета Noira с наклонным орбитальным кольцом."""
    painter.save()
    painter.translate(cx, cy)
    painter.rotate(tilt_deg)

    c1 = QColor(color)
    c2 = QColor(secondary_color) if (secondary_color is not None and secondary_color.isValid()) else c1.darker(145)
    core_r = outer_r * 0.49
    rx = outer_r * 0.96
    ry = outer_r * 0.34
    rw = ring_width if ring_width > 0.0 else max(1.6, outer_r * 0.145)
    ring_rect = QRectF(-rx, -ry, rx * 2.0, ry * 2.0)

    # 1. Задняя дуга орбитального кольца
    painter.setBrush(Qt.BrushStyle.NoBrush)
    back_col = QColor(c1.red(), c1.green(), c1.blue(), 195)
    painter.setPen(QPen(back_col, rw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawArc(ring_rect, 0 * 16, 180 * 16)

    # 2. Сфера планеты с мягким диагональным градиентом
    sphere_g = QLinearGradient(-core_r * 0.7, -core_r * 0.8, core_r * 0.8, core_r * 0.9)
    sphere_g.setColorAt(0.0, c1.lighter(116))
    sphere_g.setColorAt(0.58, c1)
    sphere_g.setColorAt(1.0, c2)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(sphere_g))
    painter.drawEllipse(QPointF(0.0, 0.0), core_r, core_r)

    # Тонкий внутренний блик на сфере
    glint = QRadialGradient(-core_r * 0.34, -core_r * 0.36, core_r * 0.72)
    glint.setColorAt(0.0, QColor(255, 255, 255, 90))
    glint.setColorAt(1.0, QColor(255, 255, 255, 0))
    painter.setBrush(QBrush(glint))
    painter.drawEllipse(QPointF(0.0, 0.0), core_r, core_r)

    # 3. Передняя дуга орбитального кольца (поверх сферы)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(c1.lighter(110), rw * 1.05, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawArc(ring_rect, 180 * 16, 180 * 16)

    # 4. Маленькая точка-спутник на правом верхнем краю орбиты
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(255, 255, 255, 230) if secondary_color is not None else c1.lighter(135))
    dot_r = max(1.3, outer_r * 0.095)
    painter.drawEllipse(QPointF(rx * 0.86, -ry * 0.56), dot_r, dot_r)
    painter.restore()


def make_circular_avatar_pixmap(source: QPixmap, size: int, *, border_alpha: int = 76) -> QPixmap:
    """Круглая фото-аватарка с Center Crop (KeepAspectRatioByExpanding) и тонким белым ободком."""
    canvas = QPixmap(size, size)
    canvas.fill(Qt.GlobalColor.transparent)
    p = QPainter(canvas)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    rect = QRectF(0.0, 0.0, float(size), float(size))
    clip = QPainterPath()
    clip.addEllipse(rect)
    p.setClipPath(clip)

    if source is not None and not source.isNull():
        scaled = source.scaled(
            size,
            size,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        sx = max(0, (scaled.width() - size) // 2)
        sy = max(0, (scaled.height() - size) // 2)
        p.drawPixmap(0, 0, scaled, sx, sy, size, size)

    p.setClipping(False)
    p.setPen(QPen(QColor(255, 255, 255, border_alpha), 1.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(rect.adjusted(0.5, 0.5, -0.5, -0.5))
    p.end()
    return canvas


def draw_burst_icon(
    painter: QPainter,
    cx: float,
    cy: float,
    outer_r: float,
    color: QColor,
    *,
    rays: int = 8,
    inner_ratio: float = 0.28,
    angle_offset: float = 0.0,
) -> None:
    """Сохранённый алиас отрисовки эмблемы Noira (обратная совместимость)."""
    draw_noira_planet_icon(painter, cx, cy, outer_r, color)


class BrandBurstWidget(QWidget):
    """Фирменная векторная планета Noira с наклонным орбитальным кольцом (30x30px, #FFE600)."""

    def __init__(self, size: int = 30, color_hex: str = BRAND_YELLOW, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._color = QColor(color_hex)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        r = min(self.width(), self.height()) * 0.46
        draw_noira_planet_icon(p, cx, cy, r, self._color, self._color.darker(155), tilt_deg=-24.0)
        p.end()


class SidebarBottomFade(QWidget):
    """Мягкая градиентная маска снизу списка плейлистов в чистый #000000."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        grad = QLinearGradient(0, 0, 0, self.height())
        grad.setColorAt(0.0, QColor(0, 0, 0, 0))
        grad.setColorAt(0.65, QColor(0, 0, 0, 175))
        grad.setColorAt(1.0, QColor(0, 0, 0, 255))
        p.fillRect(self.rect(), QBrush(grad))
        p.end()


class PlusBadgeWidget(QWidget):
    """Фирменный градиентный бейдж-капсула «✦ Noira Pro» (#FF4D8D -> #8B5CF6 -> #3B82F6)."""

    def __init__(self, text: str = "✦ Noira Pro", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._text = text
        self.setFixedHeight(19)
        self.setFixedWidth(84)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0, 0, self.width(), self.height())
        grad = QLinearGradient(0, 0, rect.width(), rect.height())
        grad.setColorAt(0.0, QColor("#FF4D8D"))
        grad.setColorAt(0.52, QColor("#8B5CF6"))
        grad.setColorAt(1.0, QColor("#3B82F6"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(rect, 9.5, 9.5)

        p.setPen(QColor("#FFFFFF"))
        f = QFont("Segoe UI", 8)
        f.setPixelSize(10)
        f.setWeight(QFont.Weight.Bold)
        p.setFont(f)
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._text)
        p.end()


class SidebarAvatarWidget(QWidget):
    """Круглая аватарка профиля 36x36px."""

    def __init__(self, initial: str = "N", size: int = 36, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._initial = (initial or "N")[:1].upper()
        self._pixmap: Optional[QPixmap] = None
        self.setFixedSize(size, size)

    def set_user(self, name: str, pixmap: Optional[QPixmap] = None) -> None:
        clean = (name or "N").strip()
        self._initial = (clean[:1] or "N").upper()
        self._pixmap = pixmap
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        s = float(min(self.width(), self.height()))
        clip = QPainterPath()
        clip.addEllipse(QRectF(0, 0, s, s))
        p.setClipPath(clip)

        if self._pixmap is not None and not self._pixmap.isNull():
            scaled = self._pixmap.scaled(
                int(s), int(s),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            sx = max(0, (scaled.width() - int(s)) // 2)
            sy = max(0, (scaled.height() - int(s)) // 2)
            p.drawPixmap(0, 0, scaled, sx, sy, int(s), int(s))
        else:
            grad = QLinearGradient(0, 0, s, s)
            grad.setColorAt(0.0, QColor("#7C3AED"))
            grad.setColorAt(1.0, QColor("#3B82F6"))
            p.fillRect(QRectF(0, 0, s, s), QBrush(grad))
            p.setPen(QColor("#FFFFFF"))
            f = QFont("Segoe UI", 13)
            f.setPixelSize(14)
            f.setWeight(QFont.Weight.Bold)
            p.setFont(f)
            p.drawText(QRectF(0, 0, s, s), Qt.AlignmentFlag.AlignCenter, self._initial)

        p.setClipping(False)
        p.setPen(QPen(QColor(255, 255, 255, 38), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(0.5, 0.5, s - 1.0, s - 1.0))
        p.end()


@dataclass
class WaveArcItem:
    """Один элемент бесконечной дуговой карусели волн и артистов."""

    id: str
    title: str
    kind: str  # "organic" | "artist" | "preset" | "burst"
    shape: str = "splash"  # "splash" | "star4" | "crystal" | "notes" | "monogram" | "burst" | "heart" | "bolt"
    color_hex: str = "#4A7BFF"
    secondary_hex: str = "#8B5CF6"
    group_key: str = "mood_energy"
    value: str = "all"
    icon_svg: str = ""
    cover_url: str = ""
    pixmap: Optional[QPixmap] = None
    phase_seed: float = 0.0
    subtitle: str = ""


def default_wave_arc_items() -> List[WaveArcItem]:
    """Базовые станции, жанры и настроения без зашитых случайных артистов."""
    return [
        WaveArcItem("genre_pop_rock_en", "Поп-рок на английском", "organic", "splash", "#FF3B9A", "#FF9533", "mood_energy", "active", phase_seed=0.2),
        WaveArcItem("english_iconic_80s_plus", "Английские хиты 80+", "preset", "vinyl", "#38BDF8", "#8B5CF6", "preset", "english_iconic_80s_plus", phase_seed=0.8),
        WaveArcItem("genre_atmos_rock", "Атмосферный рок", "organic", "crystal", "#4A7BFF", "#2563EB", "mood_energy", "calm", phase_seed=1.1),
        WaveArcItem("genre_alt_pop", "Альт-поп-рок", "organic", "notes", "#FF3B9A", "#9333EA", "mood_energy", "fun", phase_seed=2.4),
        WaveArcItem("wave_main", "Моя волна", "burst", "burst", "#FFE600", "#FF9533", "wave", "main", phase_seed=3.0),
        WaveArcItem("preset_fav", "Любимое", "preset", "heart", "#FF3B5C", "#FF3B9A", "diversity", "favorite", phase_seed=3.6),
        WaveArcItem("genre_hit", "Вернувшийся хит", "organic", "star4", "#FF9533", "#FF3B5C", "diversity", "popular", phase_seed=4.8),
        WaveArcItem("preset_active", "Бодрое", "preset", "bolt", "#FF9533", "#FFE600", "mood_energy", "active", phase_seed=5.4),
        WaveArcItem("genre_indie", "Ночной вайб", "organic", "monogram", "#6B8299", "#4A7BFF", "mood_energy", "sad", phase_seed=6.1),
    ]


class WaveArcWheel(QWidget):
    """
    Полностью цикличная (бесконечная в обе стороны) 60 FPS дуговая карусель.
    - scroll_pos НЕ ограничен [0, N-1]
    - кратчайшее циклическое смещение: delta = ((i - scroll_pos + N / 2.0) % N) - N / 2.0
    - полная яркость (opacity = 1.0) для всех 5-6 центральных элементов
    - затухание ТОЛЬКО на верхних ~12% и нижних ~12% высоты
    """

    item_activated = Signal(object)            # WaveArcItem
    item_activated_ex = Signal(object, bool)   # (WaveArcItem, was_already_active)
    item_focused = Signal(object)              # WaveArcItem

    ITEM_SPACING = 92.0
    ICON_SIZE = 58.0
    ARC_CURVE_K = 55.0

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("WaveArcWheel")
        self.setFixedWidth(340)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._items: List[WaveArcItem] = default_wave_arc_items()
        self.scroll_pos: float = 4.0       # НЕ ограничен min/max — бесконечная прокрутка!
        self._target_pos: float = 4.0
        self._velocity: float = 0.0
        self._anim_phase: float = 0.0
        self._hovered_idx: int = -1
        self._active_idx: int = 4

        self._dragging: bool = False
        self._drag_moved: bool = False
        self._drag_start_x: float = 0.0
        self._drag_start_y: float = 0.0
        self._drag_last_y: float = 0.0
        self._item_hit_rects: List[Tuple[int, QRectF]] = []

        self._snap_timer = QTimer(self)
        self._snap_timer.setSingleShot(True)
        self._snap_timer.setInterval(120)
        self._snap_timer.timeout.connect(self._snap_to_nearest)

        self._frame_timer = QTimer(self)
        self._frame_timer.setInterval(16)  # ~60 FPS
        self._frame_timer.timeout.connect(self._on_tick)
        self._frame_timer.start()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def items(self) -> List[WaveArcItem]:
        return list(self._items)

    def active_item(self) -> Optional[WaveArcItem]:
        if not self._items:
            return None
        return self._items[self._active_idx % len(self._items)]

    def set_items(self, items: List[WaveArcItem], *, select_id: str = "") -> None:
        if not items:
            return
        cur_id = select_id or (
            self._items[self._active_idx % len(self._items)].id if self._items else ""
        )
        self._items = list(items)
        new_idx = min(len(self._items) - 1, 4 if len(self._items) > 4 else 0)
        if cur_id:
            for i, it in enumerate(self._items):
                if it.id == cur_id:
                    new_idx = i
                    break
        self._active_idx = new_idx
        self.scroll_pos = float(new_idx)
        self._target_pos = float(new_idx)
        self._velocity = 0.0
        self.update()

    def merge_artist_items(self, artists: List[Tuple[str, Optional[QPixmap], str]]) -> None:
        base = [it for it in default_wave_arc_items() if it.kind != "artist"]
        if not artists:
            self.set_items(default_wave_arc_items())
            return

        palette = [("#4A7BFF", "#6B8299"), ("#FF3B9A", "#FF9533"), ("#FF3B5C", "#8B5CF6"), ("#6B8299", "#3B82F6")]
        artist_entries: List[WaveArcItem] = []
        for i, (name, pm, cover_url) in enumerate(artists[:6]):
            clean = (name or "").strip()
            if not clean:
                continue
            c1, c2 = palette[i % len(palette)]
            artist_entries.append(
                WaveArcItem(
                    id=f"artist::{clean.lower()}",
                    title=clean,
                    kind="artist",
                    shape="circle",
                    color_hex=c1,
                    secondary_hex=c2,
                    group_key="artist",
                    value=clean,
                    cover_url=cover_url or "",
                    pixmap=pm,
                    phase_seed=float(i) * 0.9,
                    subtitle="В стиле артиста",
                )
            )

        merged: List[WaveArcItem] = []
        ai = 0
        for bi, b_item in enumerate(base):
            merged.append(b_item)
            if bi in (1, 3, 5, 7) and ai < len(artist_entries):
                merged.append(artist_entries[ai])
                ai += 1
        while ai < len(artist_entries):
            merged.append(artist_entries[ai])
            ai += 1
        self.set_items(merged)

    def update_artist_pixmap(self, artist_name: str, pixmap: QPixmap) -> None:
        low = (artist_name or "").strip().lower()
        target = f"artist::{low}"
        changed = False
        for it in self._items:
            if it.kind == "artist" and (it.id == target or it.title.strip().lower() == low):
                it.pixmap = pixmap
                changed = True
        if changed:
            self.update()

    def set_active_by_group_value(self, group_key: str, value: str) -> None:
        for i, it in enumerate(self._items):
            if it.group_key == group_key and str(it.value).lower() == str(value).lower():
                self._select_index(i, emit_signal=False)
                return

    # ------------------------------------------------------------------
    # Infinite Cyclic Physics (60 FPS)
    # ------------------------------------------------------------------

    def _cyclic_delta(self, idx: int, pos: float) -> float:
        n = len(self._items)
        if n <= 0:
            return 0.0
        return ((idx - pos + n / 2.0) % n) - n / 2.0

    def _select_index(self, idx: int, *, emit_signal: bool = True) -> None:
        n = len(self._items)
        if n <= 0:
            return
        wrapped = int(idx) % n
        was_active = (wrapped == self._active_idx)
        shortest = self._cyclic_delta(wrapped, self.scroll_pos)
        self._target_pos = self.scroll_pos + shortest
        self._active_idx = wrapped
        self._velocity = 0.0
        it = self._items[wrapped]
        if emit_signal:
            self.item_focused.emit(it)
            self.item_activated.emit(it)
            self.item_activated_ex.emit(it, was_active)
        self.update()

    def _snap_to_nearest(self) -> None:
        n = len(self._items)
        if self._dragging or n <= 0:
            return
        nearest_abs = round(self._target_pos)
        self._target_pos = float(nearest_abs)
        new_idx = int(nearest_abs) % n
        if new_idx != self._active_idx:
            self._active_idx = new_idx
            self.item_focused.emit(self._items[new_idx])

    def _on_tick(self) -> None:
        if not self.isVisible():
            return
        self._anim_phase += 0.025

        if not self._dragging:
            if abs(self._velocity) > 0.0015:
                self._target_pos += self._velocity
                self._velocity *= 0.90
                if abs(self._velocity) <= 0.012:
                    self._snap_timer.start()
            diff = self._target_pos - self.scroll_pos
            if abs(diff) > 0.0008:
                self.scroll_pos += diff * 0.16
            else:
                self.scroll_pos = self._target_pos

        self.update()

    # ------------------------------------------------------------------
    # Input Events (Infinite scrolling in both directions)
    # ------------------------------------------------------------------

    def wheelEvent(self, event) -> None:  # noqa: N802
        delta = event.angleDelta().y()
        if delta == 0:
            delta = event.pixelDelta().y()
        if delta == 0:
            return
        step = -delta / 150.0
        self._target_pos += step
        self._velocity = step * 0.24
        self._snap_timer.start()
        event.accept()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_moved = False
            self._drag_start_x = event.position().x()
            self._drag_start_y = event.position().y()
            self._drag_last_y = self._drag_start_y
            self._velocity = 0.0
            self._snap_timer.stop()
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        pos = event.position()
        if self._dragging:
            dy = pos.y() - self._drag_last_y
            if math.hypot(pos.x() - self._drag_start_x, pos.y() - self._drag_start_y) >= 6.0:
                self._drag_moved = True
            if self._drag_moved:
                delta_idx = -dy / self.ITEM_SPACING
                self.scroll_pos += delta_idx
                self._target_pos = self.scroll_pos
                self._velocity = delta_idx * 0.65
                self._drag_last_y = pos.y()
                self.update()
            event.accept()
            return

        new_hover = -1
        for idx, hit in self._item_hit_rects:
            if hit.contains(pos):
                new_hover = idx
                break
        if new_hover != self._hovered_idx:
            self._hovered_idx = new_hover
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            was_drag = self._drag_moved
            self._dragging = False
            if not was_drag:
                pos = event.position()
                for idx, hit in self._item_hit_rects:
                    if hit.contains(pos):
                        self._select_index(idx, emit_signal=True)
                        event.accept()
                        return
            else:
                self._snap_timer.start()
            event.accept()

    def leaveEvent(self, _event) -> None:  # noqa: N802
        if self._hovered_idx != -1:
            self._hovered_idx = -1
            self.update()

    # ------------------------------------------------------------------
    # Expressive Asymmetric Silhouettes (58x58px, ZERO circular halos!)
    # ------------------------------------------------------------------

    def _build_shape_path(self, shape: str, cx: float, cy: float, r: float) -> QPainterPath:
        path = QPainterPath()
        if shape == "burst":
            inner_r = r * 0.27
            rays = 8
            angle_offset = -0.22 + self._anim_phase * 0.08
            for i in range(rays * 2):
                ang = angle_offset + (math.pi * i) / float(rays)
                rr = r * 0.94 if (i % 2 == 0) else inner_r
                px, py = cx + math.cos(ang) * rr, cy + math.sin(ang) * rr
                if i == 0:
                    path.moveTo(px, py)
                else:
                    path.lineTo(px, py)
            path.closeSubpath()
            return path

        if shape == "star4":
            # Выразительный слегка скошенный 4-лучевой ромб с вогнутыми дугами
            s = r * 0.95
            path.moveTo(cx + s * 0.08, cy - s)
            path.quadTo(cx + s * 0.14, cy - s * 0.16, cx + s, cy - s * 0.04)
            path.quadTo(cx + s * 0.18, cy + s * 0.14, cx - s * 0.06, cy + s)
            path.quadTo(cx - s * 0.16, cy + s * 0.18, cx - s, cy + s * 0.05)
            path.quadTo(cx - s * 0.18, cy - s * 0.14, cx + s * 0.08, cy - s)
            path.closeSubpath()
            return path

        if shape == "crystal":
            # Гранёный асимметричный кристалл-силуэт
            path.moveTo(cx - r * 0.12, cy - r * 0.94)
            path.lineTo(cx + r * 0.78, cy - r * 0.24)
            path.lineTo(cx + r * 0.42, cy + r * 0.86)
            path.lineTo(cx - r * 0.54, cy + r * 0.62)
            path.lineTo(cx - r * 0.82, cy - r * 0.18)
            path.closeSubpath()
            return path

        if shape == "heart":
            # Живое чуть наклонённое сердце
            s = r * 0.88
            path.moveTo(cx - s * 0.04, cy + s * 0.84)
            path.cubicTo(cx - s * 1.18, cy + s * 0.16, cx - s * 1.00, cy - s * 0.90, cx + s * 0.02, cy - s * 0.28)
            path.cubicTo(cx + s * 0.96, cy - s * 0.92, cx + s * 1.18, cy + s * 0.08, cx - s * 0.04, cy + s * 0.84)
            return path

        if shape == "bolt":
            # Энергичная диагональная молния
            s = r * 0.92
            path.moveTo(cx + s * 0.18, cy - s * 0.94)
            path.lineTo(cx - s * 0.62, cy + s * 0.10)
            path.lineTo(cx - s * 0.02, cy + s * 0.10)
            path.lineTo(cx - s * 0.22, cy + s * 0.94)
            path.lineTo(cx + s * 0.66, cy - s * 0.18)
            path.lineTo(cx + s * 0.08, cy - s * 0.18)
            path.closeSubpath()
            return path

        if shape == "notes":
            # Изогнутая двойная нота
            path.moveTo(cx - r * 0.36, cy - r * 0.54)
            path.quadTo(cx + r * 0.14, cy - r * 0.88, cx + r * 0.64, cy - r * 0.68)
            path.lineTo(cx + r * 0.64, cy + r * 0.24)
            path.lineTo(cx + r * 0.44, cy + r * 0.24)
            path.lineTo(cx + r * 0.44, cy - r * 0.46)
            path.quadTo(cx + r * 0.08, cy - r * 0.58, cx - r * 0.18, cy - r * 0.36)
            path.lineTo(cx - r * 0.18, cy + r * 0.34)
            path.lineTo(cx - r * 0.36, cy + r * 0.34)
            path.closeSubpath()
            head1 = QPainterPath()
            head1.addEllipse(QPointF(cx - r * 0.44, cy + r * 0.36), r * 0.30, r * 0.22)
            head2 = QPainterPath()
            head2.addEllipse(QPointF(cx + r * 0.34, cy + r * 0.28), r * 0.30, r * 0.22)
            return path.united(head1).united(head2)

        if shape == "monogram":
            # Асимметричная двойная волна-лента (вместо квадратика с буквой!)
            s = r * 0.90
            path.moveTo(cx - s * 0.86, cy + s * 0.22)
            path.cubicTo(cx - s * 0.72, cy - s * 0.86, cx - s * 0.06, cy - s * 0.94, cx + s * 0.10, cy - s * 0.14)
            path.cubicTo(cx + s * 0.22, cy + s * 0.44, cx + s * 0.62, cy - s * 0.54, cx + s * 0.88, cy - s * 0.36)
            path.cubicTo(cx + s * 0.92, cy + s * 0.56, cx + s * 0.26, cy + s * 0.96, cx - s * 0.18, cy + s * 0.34)
            path.cubicTo(cx - s * 0.44, cy + s * 0.02, cx - s * 0.62, cy + s * 0.78, cx - s * 0.86, cy + s * 0.22)
            path.closeSubpath()
            return path

        # "splash": изогнутая асимметричная «клякса-звезда»
        pts = 32
        for k in range(pts + 1):
            ang = (2.0 * math.pi * k) / pts
            rr = r * (0.74 + 0.20 * math.sin(ang * 3.0 + 0.55) + 0.11 * math.cos(ang * 4.0 - 0.8 + self._anim_phase * 0.45))
            px = cx + math.cos(ang) * rr
            py = cy + math.sin(ang) * rr
            if k == 0:
                path.moveTo(px, py)
            else:
                path.lineTo(px, py)
        path.closeSubpath()
        return path

    def _paint_slot_icon(self, p: QPainter, item: WaveArcItem, rect: QRectF, is_active: bool) -> None:
        cx, cy = rect.center().x(), rect.center().y()
        r = rect.width() / 2.0
        c1 = QColor(item.color_hex)
        c2 = QColor(item.secondary_hex)

        # Круглая аватарка артиста 60x60px: Center Crop, QPainterPath.addEllipse, тонкий белый ободок, НУЛЕВОЕ свечение
        if item.kind == "artist":
            av_rect = rect.adjusted(-1.0, -1.0, 1.0, 1.0)
            clip = QPainterPath()
            clip.addEllipse(av_rect)
            p.save()
            p.setClipPath(clip)
            if item.pixmap is not None and not item.pixmap.isNull():
                sz = int(round(av_rect.width()))
                sc = item.pixmap.scaled(
                    sz, sz,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                sx = max(0, (sc.width() - sz) // 2)
                sy = max(0, (sc.height() - sz) // 2)
                p.drawPixmap(int(round(av_rect.x())), int(round(av_rect.y())), sc, sx, sy, sz, sz)
            else:
                grad = QLinearGradient(av_rect.topLeft(), av_rect.bottomRight())
                grad.setColorAt(0.0, c1)
                grad.setColorAt(1.0, c2)
                p.fillRect(av_rect, QBrush(grad))
                draw_noira_planet_icon(p, cx, cy, r * 0.52, QColor(255, 255, 255, 210), c2, tilt_deg=-24.0)
            p.restore()
            p.setPen(QPen(QColor(255, 255, 255, 102 if is_active else 72), 1.0))  # ~0.28 opacity
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(av_rect.adjusted(0.5, 0.5, -0.5, -0.5))
            return

        # Элемент «Моя волна»: крупная жёлто-фиолетовая фирменная эмблема Noira (планета с орбитой)
        if item.shape == "burst":
            p.save()
            p.setOpacity(0.35)
            draw_noira_planet_icon(p, cx - 4.0, cy - 4.0, r * 0.96, QColor("#FFE600"), QColor("#8B5CF6"), tilt_deg=-24.0 + math.sin(self._anim_phase * 0.6) * 4.0)
            p.restore()
            draw_noira_planet_icon(p, cx, cy, r * 0.96, QColor("#FFE600"), QColor("#8B5CF6"), tilt_deg=-24.0 + math.sin(self._anim_phase * 0.6) * 4.0)
            return

        # Элемент «Английские хиты 80+»: стилизованная векторная виниловая пластинка в OLED-градиенте
        if item.shape == "vinyl":
            disc_r = r * 0.92
            p.save()
            p.setOpacity(0.35)
            p.setPen(Qt.PenStyle.NoPen)
            eg = QLinearGradient(cx - disc_r - 4.0, cy - disc_r - 4.0, cx + disc_r - 4.0, cy + disc_r - 4.0)
            eg.setColorAt(0.0, c1.lighter(128))
            eg.setColorAt(1.0, c2.lighter(115))
            p.setBrush(QBrush(eg))
            p.drawEllipse(QPointF(cx - 4.0, cy - 4.0), disc_r, disc_r)
            p.restore()

            p.save()
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            rim_grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            rim_grad.setColorAt(0.0, c1)
            rim_grad.setColorAt(1.0, c2)
            p.setBrush(QColor("#0F1016"))
            p.setPen(QPen(QBrush(rim_grad), 2.4))
            p.drawEllipse(QPointF(cx, cy), disc_r - 1.2, disc_r - 1.2)

            # Дорожки винила (тонкие полупрозрачные окружности)
            for frac in (0.76, 0.60):
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(255, 255, 255, 42), 1.0))
                p.drawEllipse(QPointF(cx, cy), disc_r * frac, disc_r * frac)

            # Мягкий вращающийся блик по поверхности пластинки
            rot_deg = int((self._anim_phase * 18.0) % 360)
            sheen_rect = QRectF(cx - disc_r * 0.68, cy - disc_r * 0.68, disc_r * 1.36, disc_r * 1.36)
            p.setPen(QPen(c1.lighter(130), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(sheen_rect, rot_deg * 16, 46 * 16)
            p.drawArc(sheen_rect, (rot_deg + 180) * 16, 46 * 16)

            # Центральное «яблоко» пластинки и отверстие
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(rim_grad))
            p.drawEllipse(QPointF(cx, cy), disc_r * 0.36, disc_r * 0.36)
            p.setBrush(QColor("#000000"))
            p.drawEllipse(QPointF(cx, cy), disc_r * 0.11, disc_r * 0.11)
            p.restore()
            return

        # Асимметричная фигура БЕЗ круглого тумана: мягкий сдвинутый край (-4px, -4px) @ 0.35 + резкий основной силуэт
        main_path = self._build_shape_path(item.shape, cx, cy, r)
        echo_path = self._build_shape_path(item.shape, cx - 4.0, cy - 4.0, r)

        echo_grad = QLinearGradient(rect.topLeft() - QPointF(4, 4), rect.bottomRight() - QPointF(4, 4))
        echo_grad.setColorAt(0.0, c1.lighter(128))
        echo_grad.setColorAt(1.0, c2.lighter(115))

        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setOpacity(0.35)
        p.setBrush(QBrush(echo_grad))
        p.drawPath(echo_path)
        p.restore()

        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0.0, c1.lighter(112))
        grad.setColorAt(1.0, c2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(grad))
        p.drawPath(main_path)

        # Лёгкая светлая грань только у кристалла
        if item.shape == "crystal":
            p.setBrush(QColor(255, 255, 255, 62))
            facet = QPainterPath()
            facet.moveTo(cx - r * 0.12, cy - r * 0.94)
            facet.lineTo(cx + r * 0.78, cy - r * 0.24)
            facet.lineTo(cx + r * 0.04, cy + r * 0.04)
            facet.closeSubpath()
            p.drawPath(facet)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        w, h = float(self.width()), float(self.height())
        p.fillRect(self.rect(), QColor("#000000"))

        n = len(self._items)
        if n <= 0:
            p.end()
            return

        cy_mid = h / 2.0
        half_h = max(120.0, h * 0.50)
        base_x = 18.0
        self._item_hit_rects = []

        for idx, item in enumerate(self._items):
            delta = self._cyclic_delta(idx, self.scroll_pos)
            dy = delta * self.ITEM_SPACING
            item_cy = cy_mid + dy
            if item_cy < -80.0 or item_cy > h + 80.0:
                continue

            norm_y = max(-1.15, min(1.15, dy / half_h))
            # Мягкая выпуклая влево парабола: 0px в центре -> +55px у верха и низа
            x_offset = self.ARC_CURVE_K * (norm_y * norm_y)
            is_active = abs(delta) < 0.45
            is_hover = (idx == self._hovered_idx)

            icon_sz = self.ICON_SIZE
            ix = base_x + x_offset
            iy = item_cy - icon_sz * 0.5
            icon_rect = QRectF(ix, iy, icon_sz, icon_sz)

            # Полная яркость (opacity = 1.0) для ВСЕХ видимых центральных элементов!
            p.save()
            p.setOpacity(1.0)
            self._paint_slot_icon(p, item, icon_rect, is_active)

            tx = ix + icon_sz + 18.0
            max_tw = max(40.0, w - tx - 12.0)

            if item.kind == "artist":
                sf = QFont("Segoe UI", 12)
                sf.setPixelSize(12)
                sf.setWeight(QFont.Weight.Normal)
                p.setFont(sf)
                p.setPen(QColor("#787882"))
                p.drawText(QRectF(tx, item_cy - 19.0, max_tw, 17.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, item.subtitle or "В стиле артиста")

                nf = QFont("Segoe UI", 15)
                nf.setPixelSize(15)
                nf.setWeight(QFont.Weight.Bold)
                p.setFont(nf)
                elided = QFontMetrics(nf).elidedText(item.title, Qt.TextElideMode.ElideRight, int(max_tw))
                p.setPen(QColor("#FFFFFF"))
                p.drawText(QRectF(tx, item_cy - 1.0, max_tw, 22.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)
            else:
                tf = QFont("Segoe UI", 15)
                tf.setPixelSize(16 if (is_active or is_hover) else 15)
                tf.setWeight(QFont.Weight.Bold if (is_active or is_hover) else QFont.Weight.DemiBold)
                p.setFont(tf)
                elided = QFontMetrics(tf).elidedText(item.title, Qt.TextElideMode.ElideRight, int(max_tw))
                p.setPen(QColor("#FFFFFF"))
                p.drawText(QRectF(tx, item_cy - 14.0, max_tw, 28.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)
            p.restore()

            self._item_hit_rects.append((idx, QRectF(base_x + x_offset - 8.0, item_cy - 40.0, w - x_offset, 80.0)))

        # Затухание ТОЛЬКО на самом верху (~12%) и самом низу (~12%) в чистый #000000
        mask_h = max(48.0, h * 0.12)
        top_g = QLinearGradient(0, 0, 0, mask_h)
        top_g.setColorAt(0.0, QColor(0, 0, 0, 255))
        top_g.setColorAt(0.60, QColor(0, 0, 0, 120))
        top_g.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, mask_h), QBrush(top_g))

        bot_g = QLinearGradient(0, h - mask_h, 0, h)
        bot_g.setColorAt(0.0, QColor(0, 0, 0, 0))
        bot_g.setColorAt(0.40, QColor(0, 0, 0, 120))
        bot_g.setColorAt(1.0, QColor(0, 0, 0, 255))
        p.fillRect(QRectF(0, h - mask_h, w, mask_h), QBrush(bot_g))

        p.end()
