"""Сцена «Моя волна»: визуализатор, сферы настроений, капсула прогресса и очередь потока."""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import (
    Any,
    Dict,
    List,
    Optional,
    Tuple,
)

from PySide6.QtCore import (
    Property,
    QAbstractAnimation,
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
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
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from smooth_scroll import SmoothScrollArea
from ui_theme import (
    SVG_COMPASS,
    SVG_HEART,
    SVG_HEART_FILLED,
    SVG_MOON,
    SVG_MORE_HORIZONTAL,
    SVG_PAUSE,
    SVG_PLAY,
    SVG_SKIP_BACK,
    SVG_SKIP_FORWARD,
    SVG_SPARKLES,
    SVG_SUN,
    SVG_VOLUME,
    SVG_VOLUME_LOW,
    SVG_VOLUME_MUTE,
    SVG_ZAP,
    create_svg_icon,
    svg_to_pixmap,
)
from yandex_music_service import TrackMeta, WaveSettings

from .common import (
    ClickableArtistLabel,
    VolumePopover,
    _CollectionCoverCache,
    _HeroVolumeButton,
    _TrackDownloadButton,
    _format_track_line,
    _lerp_qcolor,
    _make_rounded_cover_pixmap,
    extract_cover_palette,
)


class _HeroTrackProgressPill(QWidget):
    """Центральная полупрозрачная капсула 390x46 px («Исполнитель — Название трека») с marquee и прозрачным fade по краям."""

    seek_requested = Signal(float)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedSize(390, 46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._title = "Моя волна"
        self._progress = 0.0
        self._explicit = False
        self._hover = False
        self._accent_color = QColor("#FFE600")
        self._marquee_offset: float = 0.0
        self._marquee_timer = QTimer(self)
        self._marquee_timer.setInterval(24)
        self._marquee_timer.timeout.connect(self._on_marquee_tick)
        self._marquee_timer.start()

    def _on_marquee_tick(self) -> None:
        if not self.isVisible():
            return
        self._marquee_offset += 0.65
        self.update()

    def set_accent_color(self, color: QColor) -> None:
        if color is not None and color.isValid():
            self._accent_color = QColor(color)
            self.update()

    def set_track_info(self, title: str, explicit: bool = False) -> None:
        self._title = title or "Моя волна"
        self._explicit = bool(explicit)
        self._marquee_offset = 0.0
        self.update()

    def set_progress(self, ratio: float) -> None:
        self._progress = max(0.0, min(1.0, float(ratio)))
        self.update()

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.width() > 0:
            x = event.position().x() if hasattr(event, "position") else float(event.pos().x())
            self.seek_requested.emit(max(0.0, min(1.0, x / float(self.width()))))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (event.buttons() & Qt.MouseButton.LeftButton) and self.width() > 0:
            x = event.position().x() if hasattr(event, "position") else float(event.pos().x())
            self.seek_requested.emit(max(0.0, min(1.0, x / float(self.width()))))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        rect = QRectF(0.0, 0.0, w, h)
        path = QPainterPath()
        path.addRoundedRect(rect, 23.0, 23.0)
        p.setClipPath(path)

        # Полупрозрачное тёмное стекло rgba(18, 18, 22, 0.58)
        bg_alpha = 172 if self._hover else 148
        p.fillRect(self.rect(), QColor(18, 18, 22, bg_alpha))
        if self._progress > 0.002:
            c = self._accent_color
            p.fillRect(QRectF(0.0, 0.0, w * self._progress, h), QColor(c.red(), c.green(), c.blue(), 38))

        # Текст в отдельном прозрачном буфере с настоящим альфа-затуханием по краям (~24px)
        txt_layer = QImage(max(1, int(w)), max(1, int(h)), QImage.Format.Format_ARGB32_Premultiplied)
        txt_layer.fill(Qt.GlobalColor.transparent)
        tp = QPainter(txt_layer)
        tp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tp.setPen(QColor("#E5E5EA"))
        f = QFont("Segoe UI", 14)
        f.setPixelSize(14)
        f.setWeight(QFont.Weight.DemiBold)
        tp.setFont(f)
        fm = QFontMetrics(f)
        pad_x = 24.0
        avail_w = w - pad_x * 2.0 - (24.0 if self._explicit else 0.0)
        tw = fm.horizontalAdvance(self._title)
        if tw <= avail_w:
            tp.drawText(QRectF(pad_x, 0.0, avail_w, h), Qt.AlignmentFlag.AlignCenter, self._title)
        else:
            gap = 52.0
            cycle = tw + gap
            off = self._marquee_offset % cycle
            tp.drawText(QRectF(pad_x - off, 0.0, tw + 8.0, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._title)
            tp.drawText(QRectF(pad_x - off + cycle, 0.0, tw + 8.0, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._title)

            # Настоящая прозрачная маска вырезания альфы на 24px слева и справа
            tp.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            lf = QLinearGradient(0, 0, 26, 0)
            lf.setColorAt(0.0, QColor(0, 0, 0, 255))
            lf.setColorAt(1.0, QColor(0, 0, 0, 0))
            tp.fillRect(QRectF(0, 0, 26, h), QBrush(lf))
            rf = QLinearGradient(w - 26, 0, w, 0)
            rf.setColorAt(0.0, QColor(0, 0, 0, 0))
            rf.setColorAt(1.0, QColor(0, 0, 0, 255))
            tp.fillRect(QRectF(w - 26, 0, 26, h), QBrush(rf))
        tp.end()
        p.drawImage(0, 0, txt_layer)

        if self._explicit:
            badge_r = QRectF(w - 30.0, (h - 16.0) / 2.0, 18.0, 16.0)
            p.setPen(QPen(QColor(255, 255, 255, 80), 1.0))
            p.setBrush(QBrush(QColor(255, 255, 255, 24)))
            p.drawRoundedRect(badge_r, 4.0, 4.0)
            p.setPen(QColor("#E4E4E7"))
            ef = QFont("Segoe UI", 10)
            ef.setPixelSize(10)
            ef.setWeight(QFont.Weight.Bold)
            p.setFont(ef)
            p.drawText(badge_r, Qt.AlignmentFlag.AlignCenter, "E")

        # Тончайшая рамка 1px solid rgba(255, 255, 255, 0.06)
        p.setClipping(False)
        p.setPen(QPen(QColor(255, 255, 255, 16), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 22.5, 22.5)
        p.end()


class AliveMoodOrb(QWidget):
    """54x54 живая анимированная сфера настроения (60 FPS 3-слойная плазма + магнитный отклик + SVG)."""

    def __init__(
        self,
        color: QColor,
        opacity: float = 1.0,
        icon_svg: str = SVG_SPARKLES,
        speed_mult: float = 1.0,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._color = QColor(color)
        self._opacity = max(0.35, min(1.0, float(opacity)))
        self._icon_svg = icon_svg or SVG_SPARKLES
        self._speed_mult = float(speed_mult)
        self._scale = 1.0
        self._active = False
        self._hovered = False
        self._phase = 0.0
        self._beat_pulse = 0.0
        self._mag_x = 0.0
        self._mag_y = 0.0
        self._target_mag_x = 0.0
        self._target_mag_y = 0.0
        self.setFixedSize(64, 64)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._scale_anim = QPropertyAnimation(self, b"sphere_scale", self)
        self._scale_anim.setDuration(180)
        self._scale_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._fps_timer = QTimer(self)
        self._fps_timer.setInterval(16)
        self._fps_timer.timeout.connect(self._on_tick)
        self._fps_timer.start()

    def get_sphere_scale(self) -> float:
        return self._scale

    def set_sphere_scale(self, val: float) -> None:
        self._scale = float(val)
        self.update()

    sphere_scale = Property(float, get_sphere_scale, set_sphere_scale)

    def set_hovered(self, hovered: bool) -> None:
        self._hovered = bool(hovered)
        if not hovered:
            self._target_mag_x = 0.0
            self._target_mag_y = 0.0
        self._scale_anim.stop()
        self._scale_anim.setStartValue(self._scale)
        self._scale_anim.setEndValue(1.14 if (hovered or self._active) else 1.0)
        self._scale_anim.start()

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        self.set_hovered(self._hovered)

    def set_cursor_offset(self, dx: float, dy: float) -> None:
        dist = math.hypot(dx, dy)
        if dist > 0.001:
            clamped = min(5.0, dist * 0.25)
            self._target_mag_x = (dx / dist) * clamped
            self._target_mag_y = (dy / dist) * clamped
        else:
            self._target_mag_x = 0.0
            self._target_mag_y = 0.0

    def set_beat_pulse(self, pulse: float) -> None:
        self._beat_pulse = max(0.0, min(1.0, float(pulse)))

    def _on_tick(self) -> None:
        if not self.isVisible():
            return
        self._phase = (self._phase + 0.028 * self._speed_mult) % (math.tau * 100.0)
        self._mag_x += (self._target_mag_x - self._mag_x) * 0.18
        self._mag_y += (self._target_mag_y - self._mag_y) * 0.18
        self._beat_pulse *= 0.90
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx = self.width() / 2.0 + self._mag_x
        cy = self.height() / 2.0 + self._mag_y
        r = 24.5 * self._scale * (1.0 + 0.05 * self._beat_pulse)

        c = self._color
        eff_op = 1.0 if (self._hovered or self._active) else self._opacity

        halo_mult = 1.42 if self._active else (1.34 if self._hovered else 1.24)
        halo_alpha = 165 if self._active else (140 if self._hovered else int(95 * eff_op))
        halo = QRadialGradient(cx, cy, r * halo_mult)
        halo.setColorAt(0.0, QColor(c.red(), c.green(), c.blue(), halo_alpha))
        halo.setColorAt(0.55, QColor(c.red(), c.green(), c.blue(), int(halo_alpha * 0.42)))
        halo.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(halo))
        p.drawEllipse(QRectF(cx - r * halo_mult, cy - r * halo_mult, r * 2.0 * halo_mult, r * 2.0 * halo_mult))

        clip_path = QPainterPath()
        clip_path.addEllipse(QRectF(cx - r, cy - r, r * 2.0, r * 2.0))
        p.save()
        p.setClipPath(clip_path)

        base_dark = c.darker(260)
        p.fillRect(QRectF(cx - r, cy - r, r * 2.0, r * 2.0), QColor(base_dark.red(), base_dark.green(), base_dark.blue(), int(225 * eff_op)))

        blobs = (
            (0.0, 1.0, 0.34, c.lighter(140), 0.92),
            (2.1, 1.35, 0.38, c, 0.85),
            (4.2, 0.78, 0.30, c.lighter(165), 0.65),
        )
        for offset, freq, amp, bc, ba in blobs:
            bx = cx + math.cos(self._phase * freq + offset) * (r * amp)
            by = cy + math.sin(self._phase * freq * 1.18 + offset) * (r * amp)
            br = r * (0.85 + 0.16 * self._beat_pulse)
            bg = QRadialGradient(bx, by, br)
            bg.setColorAt(0.0, QColor(bc.red(), bc.green(), bc.blue(), int(240 * ba * eff_op)))
            bg.setColorAt(0.65, QColor(bc.red(), bc.green(), bc.blue(), int(110 * ba * eff_op)))
            bg.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.setBrush(QBrush(bg))
            p.drawEllipse(QRectF(bx - br, by - br, br * 2.0, br * 2.0))
        p.restore()

        rim_alpha = 210 if self._active else (165 if self._hovered else int(72 * eff_op))
        p.setPen(QPen(QColor(255, 255, 255, rim_alpha) if self._active else QColor(c.red(), c.green(), c.blue(), rim_alpha), 1.3 if self._active else 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2.0, r * 2.0))

        pm = svg_to_pixmap(self._icon_svg, "#FFFFFF", 18)
        p.setOpacity(0.85 * eff_op)
        p.drawPixmap(int(cx - 9), int(cy - 9), pm)
        p.end()


_MixSphereGlyph = AliveMoodOrb


class _WaveMixTile(QWidget):
    """Элемент левой дуги миксов: 54x54 живая сфера + магнитный отклик + подпись."""

    clicked = Signal(str, str)

    def __init__(
        self,
        label: str,
        group_key: str,
        preset_val: str,
        color_hex: str,
        opacity: float = 1.0,
        arc_offset_px: int = 0,
        icon_svg: str = SVG_SPARKLES,
        speed_mult: float = 1.0,
        parent=None,
    ):
        super().__init__(parent)
        self._group_key = group_key
        self._preset_val = preset_val
        self._color = QColor(color_hex)
        self._opacity = opacity
        self._arc_offset_px = max(0, int(arc_offset_px))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setFixedHeight(64)

        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(self._arc_offset_px, 0, 4, 0)
        self._lay.setSpacing(10)

        self.sphere = AliveMoodOrb(self._color, opacity=opacity, icon_svg=icon_svg, speed_mult=speed_mult, parent=self)
        self._lay.addWidget(self.sphere)

        self.lbl = QLabel(label)
        self.lbl.setStyleSheet(
            f"color: rgba(255, 255, 255, {int(opacity * 255)}); font-size: 13px; font-weight: 700; background: transparent;"
        )
        self.lbl.setWordWrap(True)
        self._lay.addWidget(self.lbl, 1)

    def set_active(self, active: bool) -> None:
        self.sphere.set_active(active)

    def enterEvent(self, event) -> None:
        self.sphere.set_hovered(True)
        self._lay.setContentsMargins(self._arc_offset_px + 4, 0, 0, 0)
        self.lbl.setStyleSheet("color: #FFFFFF; font-size: 13px; font-weight: 700; background: transparent;")
        super().enterEvent(event)

    def mouseMoveEvent(self, event) -> None:
        pos = event.position() if hasattr(event, "position") else event.pos()
        cx = self.sphere.x() + self.sphere.width() / 2.0
        cy = self.sphere.y() + self.sphere.height() / 2.0
        self.sphere.set_cursor_offset(float(pos.x()) - cx, float(pos.y()) - cy)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self.sphere.set_hovered(False)
        self._lay.setContentsMargins(self._arc_offset_px, 0, 4, 0)
        self.lbl.setStyleSheet(
            f"color: rgba(255, 255, 255, {int(self._opacity * 255)}); font-size: 13px; font-weight: 700; background: transparent;"
        )
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._group_key, self._preset_val)
            event.accept()
            return
        super().mousePressEvent(event)


class WaveVisualizerCanvas(QWidget):
    """Полноэкранный OLED-холст #000000 на 60 FPS с 3 органическими облаками свечения под цвет обложки."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("WaveVisualizerCanvas")
        self.setMinimumSize(320, 260)

        self._pulse_phase: float = 0.0
        self._energy_level: float = 0.18
        self._pulse_burst: float = 0.0
        self._playback_state: str = "idle"
        self._audio_peak: float = 0.0
        self._is_monochrome: bool = False
        self._cover_widget: Optional[QWidget] = None

        self._cur_primary: QColor = QColor("#8B5CF6")
        self._cur_secondary: QColor = QColor("#C084FC")
        self._from_primary: QColor = QColor("#8B5CF6")
        self._from_secondary: QColor = QColor("#C084FC")
        self._to_primary: QColor = QColor("#8B5CF6")
        self._to_secondary: QColor = QColor("#C084FC")
        self._color_blend: float = 1.0

        self._meter: Any = None
        self._meter_init_done: bool = False

        self._phase_anim = QPropertyAnimation(self, b"pulse_phase", self)
        self._phase_anim.setStartValue(0.0)
        self._phase_anim.setEndValue(1.0)
        self._phase_anim.setDuration(4200)
        self._phase_anim.setLoopCount(-1)

        self._energy_anim = QPropertyAnimation(self, b"energy_level", self)
        self._energy_anim.setDuration(420)
        self._energy_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._burst_anim = QPropertyAnimation(self, b"pulse_burst", self)
        self._burst_anim.setDuration(520)
        self._burst_anim.setStartValue(1.0)
        self._burst_anim.setEndValue(0.0)
        self._burst_anim.setEasingCurve(QEasingCurve.Type.OutQuad)

        self._color_anim = QVariantAnimation(self)
        self._color_anim.setDuration(600)
        self._color_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._color_anim.setStartValue(0.0)
        self._color_anim.setEndValue(1.0)
        self._color_anim.valueChanged.connect(self._on_color_blend_step)

        self._fps_timer = QTimer(self)
        self._fps_timer.setInterval(16)
        self._fps_timer.timeout.connect(self._on_fps_tick)

        # 18 плавающих световых микро-частиц (60 FPS)
        import random as _rnd
        self._particles: List[Dict[str, float]] = [
            {
                "x": _rnd.random(),
                "y": _rnd.random(),
                "r": 1.2 + _rnd.random() * 1.8,
                "vy": 0.0005 + _rnd.random() * 0.0011,
                "vx": (_rnd.random() - 0.5) * 0.0004,
                "alpha": 0.14 + _rnd.random() * 0.28,
                "phase": _rnd.random() * math.tau,
            }
            for _ in range(18)
        ]

    def set_palette(
        self,
        primary: QColor,
        secondary: Optional[QColor] = None,
        *,
        is_monochrome: bool = False,
        animate: bool = True,
    ) -> None:
        if primary is None or not primary.isValid():
            return
        sec = secondary if (secondary is not None and secondary.isValid()) else primary.lighter(120)
        self._is_monochrome = bool(is_monochrome)

        self._from_primary = QColor(self._cur_primary)
        self._from_secondary = QColor(self._cur_secondary)
        self._to_primary = QColor(primary)
        self._to_secondary = QColor(sec)

        self._color_anim.stop()
        if animate and self.isVisible():
            self._color_blend = 0.0
            self._color_anim.start()
        else:
            self._color_blend = 1.0
            self._cur_primary = QColor(self._to_primary)
            self._cur_secondary = QColor(self._to_secondary)
            self.update()

    def set_dominant_color(self, color: QColor) -> None:
        self.set_palette(color, color.lighter(125), is_monochrome=False, animate=True)

    def _on_color_blend_step(self, val: Any) -> None:
        t = float(val)
        self._color_blend = t
        self._cur_primary = _lerp_qcolor(self._from_primary, self._to_primary, t)
        self._cur_secondary = _lerp_qcolor(self._from_secondary, self._to_secondary, t)
        self.update()

    def _sample_audio_peak(self) -> float:
        if self._playback_state != "playing":
            return 0.0
        if not self._meter_init_done:
            self._meter_init_done = True
            try:
                from ctypes import POINTER, cast
                from comtypes import CLSCTX_ALL
                from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

                speakers = AudioUtilities.GetSpeakers()
                iface = speakers.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None)
                self._meter = cast(iface, POINTER(IAudioMeterInformation))
            except Exception:
                self._meter = None
        if self._meter is not None:
            try:
                return max(0.0, min(1.0, float(self._meter.GetPeakValue() or 0.0)))
            except Exception:
                pass
        return 0.0

    def _on_fps_tick(self) -> None:
        raw_peak = self._sample_audio_peak()
        wave_fallback = 0.28 + 0.22 * math.sin(self._pulse_phase * math.tau * 2.0) if self._playback_state == "playing" else 0.0
        target = max(raw_peak, wave_fallback * 0.45)
        self._audio_peak += (target - self._audio_peak) * 0.22
        for p in self._particles:
            p["y"] -= p["vy"] * (1.0 + self._audio_peak * 1.4)
            p["x"] = (p["x"] + p["vx"]) % 1.0
            if p["y"] < -0.02:
                p["y"] = 1.02
        self.update()

    def get_pulse_phase(self) -> float:
        return self._pulse_phase

    def set_pulse_phase(self, value: float) -> None:
        self._pulse_phase = float(value) % 1.0
        self.update()

    pulse_phase = Property(float, get_pulse_phase, set_pulse_phase)

    def get_energy_level(self) -> float:
        return self._energy_level

    def set_energy_level(self, value: float) -> None:
        self._energy_level = max(0.0, min(1.0, float(value)))
        self.update()

    energy_level = Property(float, get_energy_level, set_energy_level)

    def get_pulse_burst(self) -> float:
        return self._pulse_burst

    def set_pulse_burst(self, value: float) -> None:
        self._pulse_burst = max(0.0, min(1.0, float(value)))
        self.update()

    pulse_burst = Property(float, get_pulse_burst, set_pulse_burst)

    @property
    def playback_state(self) -> str:
        return self._playback_state

    def is_phase_anim_running(self) -> bool:
        return self._phase_anim.state() == QAbstractAnimation.State.Running

    def set_playback_state(self, state: str) -> None:
        norm = str(state or "idle").strip().lower()
        if norm not in ("idle", "loading", "playing", "paused", "error"):
            norm = "idle"
        self._playback_state = norm

        if norm == "playing":
            self._phase_anim.setDuration(4200)
            if self._phase_anim.state() != QAbstractAnimation.State.Running:
                self._phase_anim.start()
            if not self._fps_timer.isActive():
                self._fps_timer.start()
            target_energy = 0.92
        elif norm == "loading":
            self._phase_anim.setDuration(1600)
            if self._phase_anim.state() != QAbstractAnimation.State.Running:
                self._phase_anim.start()
            if not self._fps_timer.isActive():
                self._fps_timer.start()
            target_energy = 0.58
        else:
            self._phase_anim.stop()
            self._fps_timer.stop()
            self._audio_peak = 0.0
            target_energy = 0.22 if norm in ("paused", "idle") else 0.12

        self._energy_anim.stop()
        self._energy_anim.setStartValue(self._energy_level)
        self._energy_anim.setEndValue(target_energy)
        self._energy_anim.start()
        self.update()

    def trigger_track_change_pulse(self) -> None:
        self._burst_anim.stop()
        self._pulse_burst = 1.0
        self._burst_anim.setStartValue(1.0)
        self._burst_anim.setEndValue(0.0)
        self._burst_anim.start()
        self.update()

    def stop_animations(self) -> None:
        self._fps_timer.stop()
        for anim in (self._phase_anim, self._energy_anim, self._burst_anim, self._color_anim):
            try:
                anim.stop()
            except RuntimeError:
                pass

    def set_cover_widget(self, widget: Optional[QWidget]) -> None:
        self._cover_widget = widget

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        painter.fillRect(self.rect(), QColor("#000000"))

        w = float(self.width())
        h = float(self.height())
        if w <= 2 or h <= 2:
            painter.end()
            return

        burst = self._pulse_burst
        beat = self._audio_peak
        t = self._pulse_phase * math.tau
        scale_pulse = 1.0 + 0.04 * math.sin(t) + 0.07 * beat + 0.09 * burst

        # Органическая «жидкая» волна (буфер 160x160 с мягкими вытянутыми эллипсами Безье + 2-ступенчатый Gaussian pyramid blur)
        buf_s = 160
        buf = QImage(buf_s, buf_s, QImage.Format.Format_ARGB32_Premultiplied)
        buf.fill(Qt.GlobalColor.transparent)
        bp = QPainter(buf)
        bp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bp.setPen(Qt.PenStyle.NoPen)

        def _soft_blob(cx: float, cy: float, rx: float, ry: float, angle_deg: float, color: QColor) -> None:
            bp.save()
            bp.translate(cx, cy)
            bp.rotate(angle_deg)
            bp.scale(rx * scale_pulse, ry * scale_pulse)
            g = QRadialGradient(0.0, 0.0, 1.0)
            g.setColorAt(0.0, QColor(color.red(), color.green(), color.blue(), color.alpha()))
            g.setColorAt(0.42, QColor(color.red(), color.green(), color.blue(), int(color.alpha() * 0.62)))
            g.setColorAt(0.75, QColor(color.red(), color.green(), color.blue(), int(color.alpha() * 0.22)))
            g.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
            bp.setBrush(QBrush(g))
            bp.drawEllipse(QPointF(0.0, 0.0), 1.0, 1.0)
            bp.restore()

        # Глубокий фиолетово-индиго нижний лепесток (задаёт диагональную асимметрию волны)
        _soft_blob(
            62.0 + math.sin(t * 0.45) * 6.0,
            82.0 + math.cos(t * 0.52) * 5.0,
            46.0, 32.0, -32.0 + math.sin(t * 0.35) * 10.0,
            QColor(115, 0, 175, 195),
        )
        # 2 крупных фиолетово-маджентовых лепестка, вытянутых вверх-влево и вверх от жёлтого ядра
        _soft_blob(
            56.0 + math.cos(t * 0.62) * 7.0,
            56.0 + math.sin(t * 0.50) * 6.0,
            44.0, 28.0, -40.0 + math.cos(t * 0.40) * 12.0,
            QColor(168, 0, 196, 225),  # #A800C4
        )
        _soft_blob(
            94.0 + math.sin(t * 0.58) * 7.0,
            52.0 + math.cos(t * 0.48) * 5.0,
            42.0, 27.0, 30.0 + math.sin(t * 0.42) * 11.0,
            QColor(196, 0, 140, 215),  # #C4008C
        )
        # 1 мягкое розово-сиреневое пятно, плавно дрейфующее сбоку
        _soft_blob(
            106.0 + math.cos(t * 0.68) * 6.0,
            88.0 + math.sin(t * 0.64) * 5.0,
            38.0, 26.0, 22.0 + math.cos(t * 0.50) * 12.0,
            QColor(217, 70, 239, 170),
        )
        # 2 крупных асимметричных золотисто-жёлтых пятна в центре и чуть ниже-правее
        _soft_blob(
            77.0 + math.sin(t * 0.55) * 4.5,
            66.0 + math.cos(t * 0.60) * 4.0,
            36.0, 26.0, -16.0 + math.sin(t * 0.38) * 9.0,
            QColor(212, 184, 0, 240),  # #D4B800
        )
        _soft_blob(
            89.0 + math.cos(t * 0.50) * 5.0,
            78.0 + math.sin(t * 0.54) * 4.0,
            31.0, 21.0, 26.0 + math.cos(t * 0.44) * 10.0,
            QColor(184, 155, 0, 215),  # #B89B00
        )
        bp.end()

        # Мягкое 2-проходное пирамидальное размытие — шёлковый shader-градиент без бандинга и краёв
        soft = buf.scaled(36, 36, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        soft = soft.scaled(120, 120, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)

        # Равномерное растягивание с запасом до границ, чтобы сверху не было плоского обреза
        gw = max(w * 1.04, h * 1.18)
        gh = max(h * 1.04, w * 0.88)
        gx = (w - gw) * 0.50
        gy = h * 0.42 - gh * 0.50
        painter.drawImage(QRectF(gx, gy, gw, gh), soft)
        painter.end()


class WaveHeroWidget(QWidget):
    """Главная сцена «Моя волна» с живым свечением под обложку, дугой миксов и поповером настройки."""

    settings_requested = Signal()
    drawer_toggle_requested = Signal()
    artist_clicked = Signal(str)
    play_requested = Signal()

    MOOD_CHIPS: List[Tuple[str, str, str]] = [
        ("ChipMoodAll", "all", "Любое"),
        ("ChipMoodActive", "active", "Бодрое"),
        ("ChipMoodFun", "fun", "Весёлое"),
        ("ChipMoodCalm", "calm", "Спокойное"),
        ("ChipMoodSad", "sad", "Грустное"),
    ]
    DIVERSITY_CHIPS: List[Tuple[str, str, str]] = [
        ("ChipDivDefault", "default", "Смешанное"),
        ("ChipDivDiscover", "discover", "Незнакомое"),
        ("ChipDivFavorite", "favorite", "Любимое"),
        ("ChipDivPopular", "popular", "Популярное"),
    ]
    LANGUAGE_CHIPS: List[Tuple[str, str, str]] = [
        ("ChipLangAny", "any", "Любой язык"),
        ("ChipLangRu", "russian", "Русский"),
        ("ChipLangForeign", "not-russian", "Иностранный"),
    ]

    def __init__(self, controller: Any, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("WavePage")
        self.ctrl = controller
        self._current_wave_active = False
        self._current_status = "idle"
        self._last_cover_bytes: Optional[bytes] = None
        self._primary_glow: QColor = QColor("#8B5CF6")
        self._play_handler: Optional[Any] = None
        self._chip_groups: Dict[str, QButtonGroup] = {}
        self._chips_by_key: Dict[str, Dict[str, QPushButton]] = {
            "mood_energy": {},
            "diversity": {},
            "language": {},
        }
        self._tune_anim: Optional[QPropertyAnimation] = None
        self._cover_cache = _CollectionCoverCache(self)
        self._cover_cache.cover_loaded.connect(self._cover_cache._on_cover_ready)
        self._next_up_debounce_timer = QTimer(self)
        self._next_up_debounce_timer.setSingleShot(True)
        self._next_up_debounce_timer.setInterval(60)
        self._next_up_debounce_timer.timeout.connect(self._refresh_next_up_now)
        self._build_ui()
        self.sync_from_store()
        self.sync_volume_state()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Auth CTA Banner (если нет OAuth-токена)
        self.auth_banner = QFrame()
        self.auth_banner.setObjectName("WaveAuthBanner")
        self.auth_banner.setProperty("class", "noira-banner")
        self.auth_banner.setVisible(False)
        banner_lay = QHBoxLayout(self.auth_banner)
        banner_lay.setContentsMargins(14, 8, 14, 8)
        banner_lay.setSpacing(12)

        self.auth_banner_lbl = QLabel(
            "Подключите OAuth-токен Яндекс.Музыки в разделе «Настройки», чтобы слушать «Мою волну»."
        )
        self.auth_banner_lbl.setWordWrap(True)
        self.auth_banner_lbl.setStyleSheet("color: #FDE68A; font-size: 12px; font-weight: 500;")
        banner_lay.addWidget(self.auth_banner_lbl, 1)

        self.auth_cta_btn = QPushButton("Подключить -> Настройки")
        self.auth_cta_btn.setObjectName("WaveGoSettingsBtn")
        self.auth_cta_btn.setProperty("class", "noira-primary-btn")
        self.auth_cta_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.auth_cta_btn.clicked.connect(self.settings_requested.emit)
        banner_lay.addWidget(self.auth_cta_btn)
        root.addWidget(self.auth_banner)

        # Полноэкранная живая сцена Моей волны
        self.visualizer = WaveVisualizerCanvas(self)
        stage_lay = QHBoxLayout(self.visualizer)
        stage_lay.setContentsMargins(18, 12, 18, 12)
        stage_lay.setSpacing(12)

        # Левая пластичная дуга миксов (скрыта — вынесена в центральную 340px колонку WaveArcWheel)
        self._mix_col_wrap = QWidget(self.visualizer)
        self._mix_col_wrap.setVisible(False)
        mix_col = QVBoxLayout(self._mix_col_wrap)
        mix_col.setContentsMargins(0, 0, 0, 0)
        mix_col.setSpacing(8)
        self._mix_tiles: List[Any] = []
        mix_col.addStretch(1)
        mix_items = [
            ("Бодрое", "mood_energy", "active", "#F59E0B", 0.65, 28, SVG_ZAP, 1.65),
            ("Весёлое", "mood_energy", "fun", "#EC4899", 0.82, 12, SVG_SUN, 1.25),
            ("Прожить грусть", "mood_energy", "sad", "#8B5CF6", 1.00, 0, SVG_MOON, 0.45),
            ("Незнакомое", "diversity", "discover", "#38BDF8", 0.82, 12, SVG_COMPASS, 0.85),
            ("Любимое", "diversity", "favorite", "#EF4444", 0.65, 28, SVG_HEART, 1.05),
        ]
        for lbl, gk, val, col, op, indent, svg_ic, spd in mix_items:
            tile = _WaveMixTile(
                lbl, gk, val, col,
                opacity=op, arc_offset_px=indent,
                icon_svg=svg_ic, speed_mult=spd,
                parent=self._mix_col_wrap,
            )
            tile.setObjectName(f"WaveMixTile_{val}")
            tile.clicked.connect(self._on_mix_tile_clicked)
            self._mix_tiles.append(tile)
            mix_col.addWidget(tile)
        mix_col.addStretch(1)

        # Центральный фокусный стек
        hero_center = QVBoxLayout()
        hero_center.setSpacing(0)
        hero_center.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_center.addStretch(4)

        self._mode_row_wrap = QWidget()
        self._mode_row_wrap.setVisible(False)
        mode_row = QHBoxLayout(self._mode_row_wrap)
        mode_icon = QLabel()
        mode_icon.setPixmap(svg_to_pixmap(SVG_SPARKLES, "#FFE600", 14))
        self.wave_subtitle_lbl = QLabel("Моя волна")
        self.wave_subtitle_lbl.setObjectName("WaveSubtitleLabel")
        mode_row.addWidget(mode_icon)
        mode_row.addWidget(self.wave_subtitle_lbl)

        # Скрытый совместимый контейнер настроек (кнопка «Настроить волну» удалена)
        self.settings_popover = QFrame()
        self.settings_popover.setObjectName("WaveSettingsPopover")
        self.settings_popover.setVisible(False)
        pop_lay = QVBoxLayout(self.settings_popover)
        pop_lay.addLayout(self._build_chip_row("Настроение", "mood_energy", self.MOOD_CHIPS))
        pop_lay.addLayout(self._build_chip_row("Характер", "diversity", self.DIVERSITY_CHIPS))
        pop_lay.addLayout(self._build_chip_row("Язык", "language", self.LANGUAGE_CHIPS))

        self.hero_artist_lbl = ClickableArtistLabel("Моя волна", base_color="#FFFFFF", hover_color="#FFFFFF", parent=self.visualizer)
        self.hero_artist_lbl.setObjectName("WaveHeroArtistLabel")
        self.hero_artist_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hero_artist_lbl.setStyleSheet(
            "color: #FFFFFF; font-family: 'Segoe UI', 'Inter', sans-serif; "
            "font-size: 68px; font-weight: 900; letter-spacing: -2.0px; background: transparent;"
        )
        self.hero_artist_lbl.artist_clicked.connect(self.artist_clicked.emit)
        hero_center.addWidget(self.hero_artist_lbl)

        hero_center.addSpacing(44)

        self.hero_cover_lbl = QLabel()
        self.hero_cover_lbl.setFixedSize(76, 76)
        self.hero_cover_lbl.setStyleSheet("background: transparent; border: none;")
        self.hero_cover_lbl.setPixmap(_make_rounded_cover_pixmap(None, 76, 10, None))
        self.visualizer.set_cover_widget(self.hero_cover_lbl)
        hero_center.addWidget(self.hero_cover_lbl, alignment=Qt.AlignmentFlag.AlignCenter)

        hero_center.addSpacing(24)

        pill_bar = QHBoxLayout()
        pill_bar.setSpacing(10)
        pill_bar.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.volume_popover = VolumePopover(self.ctrl, self)
        self.volume_popover.volume_changed.connect(lambda _v: self.sync_volume_state())
        self.volume_popover.mute_toggled.connect(self.sync_volume_state)

        self.hero_mute_btn = _HeroVolumeButton()
        self.hero_mute_btn.setProperty("class", "wave-glass-circle")
        self.hero_mute_btn.setFixedSize(40, 40)
        self.hero_mute_btn.setIcon(create_svg_icon(SVG_VOLUME, "#E5E5EA", "#FFFFFF", 16))
        self.hero_mute_btn.setIconSize(QSize(16, 16))
        self.hero_mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hero_mute_btn.setToolTip("Громкость (наведение/клик — ползунок, колесо — ±5%)")
        self.hero_mute_btn.clicked.connect(self._toggle_volume_popover)
        self.hero_mute_btn.hovered_in.connect(self._on_volume_btn_hover_in)
        self.hero_mute_btn.hovered_out.connect(self._on_volume_btn_hover_out)
        self.hero_mute_btn.wheel_volume_step.connect(self._on_wheel_volume_step)
        pill_bar.addWidget(self.hero_mute_btn)

        _SVG_HEART_CROSSED = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
            '<path d="M19.5 12.572l-7.5 7.428l-7.5 -7.428a5 5 0 1 1 7.5 -6.566a5 5 0 1 1 7.5 6.572"/>'
            '<line x1="3" y1="3" x2="21" y2="21"/>'
            '</svg>'
        )
        self.hero_dislike_btn = QPushButton()
        self.hero_dislike_btn.setProperty("class", "wave-glass-circle")
        self.hero_dislike_btn.setFixedSize(40, 40)
        self.hero_dislike_btn.setIcon(create_svg_icon(_SVG_HEART_CROSSED, "#E5E5EA", "#FFFFFF", 16))
        self.hero_dislike_btn.setIconSize(QSize(16, 16))
        self.hero_dislike_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hero_dislike_btn.setToolTip("Дизлайк и пропустить")
        self.hero_dislike_btn.clicked.connect(self.ctrl.dislike_and_skip_current_track)
        pill_bar.addWidget(self.hero_dislike_btn)

        self.hero_progress_pill = _HeroTrackProgressPill(self.visualizer)
        self.hero_progress_pill.seek_requested.connect(self._on_hero_seek_ratio)
        pill_bar.addWidget(self.hero_progress_pill)

        self.hero_like_btn = QPushButton()
        self.hero_like_btn.setProperty("class", "wave-glass-circle")
        self.hero_like_btn.setFixedSize(40, 40)
        self.hero_like_btn.setCheckable(True)
        self.hero_like_btn.setIcon(create_svg_icon(SVG_HEART, "#E5E5EA", "#FF3B5C", 16))
        self.hero_like_btn.setIconSize(QSize(16, 16))
        self.hero_like_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hero_like_btn.setToolTip("Мне нравится")
        self.hero_like_btn.clicked.connect(self.ctrl.toggle_like_current_track)
        pill_bar.addWidget(self.hero_like_btn)

        self.hero_more_btn = QPushButton()
        self.hero_more_btn.setProperty("class", "wave-glass-circle")
        self.hero_more_btn.setFixedSize(40, 40)
        self.hero_more_btn.setIcon(create_svg_icon(SVG_MORE_HORIZONTAL, "#E5E5EA", "#FFFFFF", 17))
        self.hero_more_btn.setIconSize(QSize(17, 17))
        self.hero_more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hero_more_btn.setToolTip("Текст песни и действия")
        self.hero_more_btn.clicked.connect(self.drawer_toggle_requested.emit)
        pill_bar.addWidget(self.hero_more_btn)

        self.hero_download_btn = _TrackDownloadButton(
            download_manager=getattr(self.ctrl, "download_manager", None),
            size=40,
            icon_size=16,
            glass_circle=True,
            parent=self.visualizer,
        )
        self.hero_download_btn.setObjectName("HeroDownloadBtn")
        pill_bar.addWidget(self.hero_download_btn)

        hero_center.addLayout(pill_bar)
        hero_center.addSpacing(18)

        tr_row = QHBoxLayout()
        tr_row.setSpacing(26)
        tr_row.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.hero_prev_btn = QPushButton()
        self.hero_prev_btn.setFixedSize(36, 36)
        self.hero_prev_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 18px; }"
            "QPushButton:hover { background: rgba(255, 255, 255, 0.08); }"
        )
        self.hero_prev_btn.setIcon(create_svg_icon(SVG_SKIP_BACK, "#9A9AA4", "#FFFFFF", 20))
        self.hero_prev_btn.setIconSize(QSize(20, 20))
        self.hero_prev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hero_prev_btn.clicked.connect(self.ctrl.prev_track)
        tr_row.addWidget(self.hero_prev_btn)

        self.wave_play_btn = QPushButton("")
        self.wave_play_btn.setObjectName("WavePlayPauseBtn")
        self.wave_play_btn.setFixedSize(54, 54)
        self.wave_play_btn.setIcon(create_svg_icon(SVG_PLAY, "#000000", "#000000", 22))
        self.wave_play_btn.setIconSize(QSize(22, 22))
        self.wave_play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.wave_play_btn.clicked.connect(self._on_wave_play_clicked)
        self._play_pulse_effect = QGraphicsOpacityEffect(self.wave_play_btn)
        self._play_pulse_effect.setOpacity(1.0)
        self.wave_play_btn.setGraphicsEffect(self._play_pulse_effect)
        self._play_pulse_anim = QPropertyAnimation(self._play_pulse_effect, b"opacity", self)
        self._play_pulse_anim.setDuration(680)
        self._play_pulse_anim.setStartValue(1.0)
        self._play_pulse_anim.setKeyValueAt(0.5, 0.56)
        self._play_pulse_anim.setEndValue(1.0)
        self._play_pulse_anim.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._play_pulse_anim.setLoopCount(-1)
        tr_row.addWidget(self.wave_play_btn)

        self.hero_next_btn = QPushButton()
        self.hero_next_btn.setFixedSize(36, 36)
        self.hero_next_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 18px; }"
            "QPushButton:hover { background: rgba(255, 255, 255, 0.08); }"
        )
        self.hero_next_btn.setIcon(create_svg_icon(SVG_SKIP_FORWARD, "#9A9AA4", "#FFFFFF", 20))
        self.hero_next_btn.setIconSize(QSize(20, 20))
        self.hero_next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hero_next_btn.clicked.connect(lambda: self.ctrl.next_track(auto_advance=False))
        tr_row.addWidget(self.hero_next_btn)

        hero_center.addLayout(tr_row)
        hero_center.addSpacing(26)

        self.stream_cache_lbl = QLabel("Поток: готов · Кэш: ожидание")
        self.stream_cache_lbl.setObjectName("WaveCacheStatusLabel")
        self.stream_cache_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stream_cache_lbl.setStyleSheet(
            "color: #F2F2F7; font-family: 'Segoe UI', 'Inter', sans-serif; "
            "font-size: 13px; font-weight: 600; background: transparent; border: none;"
        )
        hero_center.addWidget(self.stream_cache_lbl)
        if hasattr(self.ctrl, "audio_cache") and hasattr(self.ctrl.audio_cache, "cache_status_changed"):
            try:
                self.ctrl.audio_cache.cache_status_changed.connect(self._on_audio_cache_status)
            except Exception:
                pass

        self.now_wave_track_lbl = QLabel("")
        self.now_wave_track_lbl.setVisible(False)

        hero_center.addStretch(6)

        queue_corner_row = QHBoxLayout()
        queue_corner_row.setContentsMargins(0, 0, 10, 8)
        queue_corner_row.addStretch(1)
        self.hero_queue_btn = QPushButton("v5.0")
        self.hero_queue_btn.setCheckable(True)
        self.hero_queue_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hero_queue_btn.setToolTip("Очередь потока")
        self.hero_queue_btn.setStyleSheet(
            "QPushButton { background: #141418; color: #787882; border: none; border-radius: 10px; "
            "padding: 4px 10px; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 11px; font-weight: 600; }"
            "QPushButton:hover { background: #1D1D24; color: #E5E5EA; }"
            "QPushButton:checked { background: #1F1F28; color: #FFE600; }"
        )
        self.hero_queue_btn.toggled.connect(self._on_queue_panel_toggled)
        queue_corner_row.addWidget(self.hero_queue_btn)
        hero_center.addLayout(queue_corner_row)

        stage_lay.addLayout(hero_center, 1)

        # Правая полноценная колонка очереди потока (скрыта по умолчанию, открывается по кнопке)
        self.next_up_card = QFrame(self.visualizer)
        self.next_up_card.setObjectName("WaveNextUpCard")
        self.next_up_card.setMinimumWidth(0)
        self.next_up_card.setMaximumWidth(0)
        self.next_up_card.hide()
        self._queue_anim = None
        self.next_up_card.setStyleSheet(
            "QFrame#WaveNextUpCard { background: #0B0B0E; "
            "border: 1px solid #18181D; border-radius: 14px; }"
        )
        nu_lay = QVBoxLayout(self.next_up_card)
        nu_lay.setContentsMargins(12, 12, 12, 12)
        nu_lay.setSpacing(8)

        nu_top = QHBoxLayout()
        nu_top.setContentsMargins(2, 0, 2, 0)
        nu_hdr = QLabel("Очередь потока")
        nu_hdr.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 700; background: transparent; border: none;")
        self._next_up_count_lbl = QLabel("0")
        self._next_up_count_lbl.setStyleSheet(
            "color: #A1A1AA; background: #121217; border: 1px solid #22222A; border-radius: 6px; "
            "padding: 1px 6px; font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 600;"
        )
        nu_top.addWidget(nu_hdr)
        nu_top.addStretch(1)
        nu_top.addWidget(self._next_up_count_lbl)
        nu_lay.addLayout(nu_top)

        self._next_up_empty_lbl = QLabel("Запустите волну, чтобы увидеть очередь треков")
        self._next_up_empty_lbl.setWordWrap(True)
        self._next_up_empty_lbl.setStyleSheet("color: #71717A; font-size: 11px; background: transparent; border: none; padding: 6px 2px;")
        nu_lay.addWidget(self._next_up_empty_lbl)

        nu_scroll = SmoothScrollArea(self.next_up_card)
        nu_scroll.setWidgetResizable(True)
        nu_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nu_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        nu_inner = QWidget()
        nu_inner.setStyleSheet("background: transparent;")
        self._next_up_rows_box = QVBoxLayout(nu_inner)
        self._next_up_rows_box.setContentsMargins(0, 0, 2, 0)
        self._next_up_rows_box.setSpacing(4)
        self._next_up_rows_box.addStretch(1)
        nu_scroll.setWidget(nu_inner)
        nu_lay.addWidget(nu_scroll, 1)

        stage_lay.addWidget(self.next_up_card)

        root.addWidget(self.visualizer, 1)

    def _on_queue_panel_toggled(self, checked: bool) -> None:
        if getattr(self, "_queue_anim", None) is not None:
            try:
                self._queue_anim.stop()
            except Exception:
                pass
        if checked:
            self.next_up_card.show()
        anim = QPropertyAnimation(self.next_up_card, b"maximumWidth", self)
        anim.setDuration(220)
        anim.setStartValue(self.next_up_card.maximumWidth())
        anim.setEndValue(280 if checked else 0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        if not checked:
            anim.finished.connect(lambda: (not self.hero_queue_btn.isChecked()) and self.next_up_card.hide())
        self._queue_anim = anim
        anim.start()

    def _on_tune_toggled(self, checked: bool) -> None:
        if self._tune_anim is not None:
            try:
                self._tune_anim.stop()
            except Exception:
                pass
        target_h = 132 if checked else 0
        if checked:
            self.settings_popover.setVisible(True)
        anim = QPropertyAnimation(self.settings_popover, b"maximumHeight", self)
        anim.setDuration(220)
        anim.setStartValue(self.settings_popover.maximumHeight())
        anim.setEndValue(target_h)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        if not checked:
            anim.finished.connect(lambda: self.settings_popover.setVisible(False))
        self._tune_anim = anim
        anim.start()

    def _on_mix_tile_clicked(self, group_key: str, preset_val: str) -> None:
        # Сбрасываем противоположные группы на default/all, активируем выбранный пресет и запускаем волну
        for gk, default_val in (("mood_energy", "all"), ("diversity", "default")):
            target_v = preset_val if gk == group_key else default_val
            btn = self._chips_by_key.get(gk, {}).get(target_v)
            if btn is not None:
                btn.blockSignals(True)
                btn.setChecked(True)
                btn.blockSignals(False)

        for tile in self._mix_tiles:
            is_active = (
                getattr(tile, "_group_key", getattr(tile, "group_key", None)) == group_key
                and getattr(tile, "_preset_val", getattr(tile, "preset_val", None)) == preset_val
            )
            if hasattr(tile, "set_active"):
                tile.set_active(is_active)
            elif hasattr(tile, "sphere") and hasattr(tile.sphere, "set_hovered"):
                tile.sphere.set_hovered(is_active)
            lbl = getattr(tile, "lbl", getattr(tile, "text_lbl", None))
            if lbl is not None:
                lbl.setStyleSheet(
                    "color: #FFFFFF; font-size: 13px; font-weight: 700; background: transparent;"
                    if is_active
                    else "color: #A1A1AA; font-size: 12px; font-weight: 600; background: transparent;"
                )

        ws = self.current_wave_settings()
        self.ctrl.start_wave(ws)

    def _on_hero_seek_ratio(self, ratio: float) -> None:
        dur = 0
        if hasattr(self.ctrl, "_player") and self.ctrl._player is not None:
            try:
                dur = int(self.ctrl._player.duration())
            except Exception:
                dur = 0
        if dur > 0:
            self.ctrl.seek_ms(int(dur * ratio))

    def set_position(self, pos_ms: int, dur_ms: int) -> None:
        ratio = (float(pos_ms) / float(dur_ms)) if dur_ms > 0 else 0.0
        self.hero_progress_pill.set_progress(ratio)

    def set_cover_bytes(self, data: Optional[bytes]) -> None:
        self._last_cover_bytes = data
        primary, secondary, is_mono = extract_cover_palette(data)
        self._primary_glow = primary
        self.hero_cover_lbl.setPixmap(_make_rounded_cover_pixmap(data, 76, 10, primary))
        self.hero_progress_pill.set_accent_color(primary)
        self.volume_popover.set_accent_color(primary)
        self.visualizer.set_palette(primary, secondary, is_monochrome=is_mono, animate=True)

    def _on_volume_btn_hover_in(self) -> None:
        if not self.volume_popover.isVisible():
            self.volume_popover.open_above(self.hero_mute_btn)
        else:
            self.volume_popover._idle_timer.stop()

    def _on_volume_btn_hover_out(self) -> None:
        if self.volume_popover.isVisible() and not getattr(self.volume_popover, "_cursor_inside", False):
            self.volume_popover._idle_timer.start(420)

    def _toggle_volume_popover(self) -> None:
        if self.volume_popover.isVisible():
            self.volume_popover.close_animated()
            return
        if (time.monotonic() - getattr(self.volume_popover, "last_closed_ts", 0.0)) < 0.22:
            return
        self.volume_popover.open_above(self.hero_mute_btn)

    def _on_wheel_volume_step(self, delta_pct: int) -> None:
        self.volume_popover.step_volume(delta_pct)
        self.sync_volume_state()

    def sync_volume_state(self) -> None:
        vol = int(self.ctrl.store.get_volume())
        muted = bool(self.ctrl.get_muted()) if hasattr(self.ctrl, "get_muted") else False
        eff = 0 if muted else vol
        if muted or eff == 0:
            ico = SVG_VOLUME_MUTE
        elif eff < 50:
            ico = SVG_VOLUME_LOW
        else:
            ico = SVG_VOLUME
        self.hero_mute_btn.setIcon(create_svg_icon(ico, "#F4F4F5", "#FFFFFF", 16))
        self.volume_popover.sync_from_ctrl()

    def set_station_ready(self, title: str, accent_hex: str = "#FFE600", *, update_pill: bool = True) -> None:
        """Обновляет выбранную категорию без автозапуска — ждёт нажатия кнопки Play."""
        self.set_wave_mode_title(title, accent_hex)
        if update_pill:
            self.hero_progress_pill.set_track_info("Нажмите Play для запуска", explicit=False)
            self.hero_progress_pill.set_progress(0.0)

    def set_station_loading(self, title: str, accent_hex: str = "#FFE600") -> None:
        """Мгновенно отображает переключение станции: заголовок, статус 'Подбираем трек...' и пульсацию Play."""
        self.set_wave_mode_title(title, accent_hex)
        self.hero_progress_pill.set_track_info("Подбираем трек...", explicit=False)
        self.hero_progress_pill.set_progress(0.0)
        self.set_playback_state("loading")

    def set_wave_mode_title(self, title: str, accent_hex: str = "#FFE600") -> None:
        """Обновляет крупный заголовок активной волны в обычном регистре."""
        clean = (title or "Моя волна").strip()
        if hasattr(self, "hero_artist_lbl"):
            self.hero_artist_lbl.setText(clean)
        if hasattr(self, "wave_subtitle_lbl"):
            self.wave_subtitle_lbl.setText(clean)
        if hasattr(self, "visualizer") and hasattr(self.visualizer, "set_accent_palette"):
            try:
                self.visualizer.set_accent_palette(QColor(accent_hex), QColor("#B900D2"))
            except Exception:
                pass

    def _build_chip_row(
        self,
        caption: str,
        group_key: str,
        items: List[Tuple[str, str, str]],
    ) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        lbl = QLabel(caption)
        lbl.setFixedWidth(90)
        lbl.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 700;")
        row.addWidget(lbl)

        grp = QButtonGroup(self)
        grp.setExclusive(True)
        self._chip_groups[group_key] = grp

        for obj_name, value, text in items:
            btn = QPushButton(text)
            btn.setObjectName(obj_name)
            btn.setProperty("class", "wave-chip")
            btn.setProperty("wave_value", value)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            grp.addButton(btn)
            self._chips_by_key[group_key][value] = btn
            btn.clicked.connect(self._on_chip_clicked)
            row.addWidget(btn)

        row.addStretch()
        return row

    def _on_wave_play_clicked(self) -> None:
        if callable(self._play_handler):
            self._play_handler()
            return
        self.play_requested.emit()
        if getattr(self.ctrl, "_is_playing", False):
            self.ctrl.pause()
            return
        if getattr(self.ctrl, "playback_status", "idle") == "paused" and (
            getattr(self.ctrl, "queue_tracks", None) or (hasattr(self.ctrl, "current_track_path") and self.ctrl.current_track_path())
        ):
            self.ctrl.resume()
            return
        self.ctrl.start_wave(self.current_wave_settings())

    def _on_chip_clicked(self) -> None:
        ws = self.current_wave_settings()
        self.ctrl.update_wave_settings(ws)

    def current_wave_settings(self) -> WaveSettings:
        mood = "all"
        div = "default"
        lang = "any"
        for val, btn in self._chips_by_key["mood_energy"].items():
            if btn.isChecked():
                mood = val
                break
        for val, btn in self._chips_by_key["diversity"].items():
            if btn.isChecked():
                div = val
                break
        for val, btn in self._chips_by_key["language"].items():
            if btn.isChecked():
                lang = val
                break
        return WaveSettings(mood_energy=mood, diversity=div, language=lang).normalized()

    def sync_from_settings(self, settings: WaveSettings) -> None:
        norm = settings.normalized()
        mapping = {
            "mood_energy": norm.mood_energy,
            "diversity": norm.diversity,
            "language": norm.language,
        }
        for key, target_val in mapping.items():
            btn = self._chips_by_key[key].get(target_val)
            if btn is not None:
                btn.blockSignals(True)
                btn.setChecked(True)
                btn.blockSignals(False)

    def sync_from_store(self) -> None:
        ym = getattr(self.ctrl, "ym_service", None)
        if ym is not None and getattr(ym, "token_store", None) is not None:
            try:
                self.sync_from_settings(ym.token_store.get_wave_settings())
                return
            except Exception:
                pass
        self.sync_from_settings(WaveSettings())

    def set_playback_state(self, state: str) -> None:
        norm = str(state or "idle").strip().lower()
        is_fading_out = bool(getattr(self.ctrl, "_is_fading_out", False))
        if is_fading_out:
            norm = "paused"
        else:
            player = getattr(self.ctrl, "_player", None)
            if player is not None and hasattr(player, "playbackState"):
                try:
                    p_name = str(getattr(player.playbackState(), "name", "") or "").lower()
                    if p_name == "playingstate" and getattr(self.ctrl, "_target_playing_state", True):
                        norm = "playing"
                    elif p_name == "pausedstate" and norm not in ("loading", "error"):
                        norm = "paused"
                except Exception:
                    pass
        self._current_status = norm
        is_wave = getattr(self.ctrl, "queue_mode", "local") == "wave"
        self.visualizer.set_playback_state(norm)

        if norm == "playing":
            self.wave_play_btn.setText("")
            self.wave_play_btn.setIcon(create_svg_icon(SVG_PAUSE, "#000000", "#000000", 22))
            self.wave_subtitle_lbl.setText("Моя волна • В эфире" if is_wave else "Сейчас играет")
            if hasattr(self, "_play_pulse_anim"):
                self._play_pulse_anim.stop()
                self._play_pulse_effect.setOpacity(1.0)
            self.hide_auth_cta()
        elif norm == "loading":
            self.wave_play_btn.setText("")
            self.wave_play_btn.setIcon(create_svg_icon(SVG_PLAY, "#000000", "#000000", 22))
            self.wave_subtitle_lbl.setText("Моя волна • Настройка..." if is_wave else "Загрузка потока...")
            if hasattr(self, "_play_pulse_anim") and self._play_pulse_anim.state() != QAbstractAnimation.State.Running:
                self._play_pulse_anim.start()
        elif norm == "paused":
            self.wave_play_btn.setText("")
            self.wave_play_btn.setIcon(create_svg_icon(SVG_PLAY, "#000000", "#000000", 22))
            self.wave_subtitle_lbl.setText("Моя волна • Пауза" if is_wave else "Пауза")
            if hasattr(self, "_play_pulse_anim"):
                self._play_pulse_anim.stop()
                self._play_pulse_effect.setOpacity(1.0)
        elif norm == "error":
            self.wave_play_btn.setText("")
            self.wave_play_btn.setIcon(create_svg_icon(SVG_PLAY, "#000000", "#000000", 22))
            self.wave_subtitle_lbl.setText("Моя волна • Ошибка потока")
            if hasattr(self, "_play_pulse_anim"):
                self._play_pulse_anim.stop()
                self._play_pulse_effect.setOpacity(1.0)
        else:
            self.wave_play_btn.setText("")
            self.wave_play_btn.setIcon(create_svg_icon(SVG_PLAY, "#000000", "#000000", 22))
            self.wave_subtitle_lbl.setText("Моя волна")
            if hasattr(self, "_play_pulse_anim"):
                self._play_pulse_anim.stop()
                self._play_pulse_effect.setOpacity(1.0)

    def trigger_track_change_pulse(self) -> None:
        self.visualizer.trigger_track_change_pulse()

    def update_current_track(self, meta: Optional[TrackMeta]) -> None:
        if meta is not None:
            artist = (meta.artist_str or ", ".join(meta.artists) or "Моя волна")
            pill_txt = f"{artist} — {meta.title}" if (artist and meta.title) else (meta.title or artist or "Моя волна")
            self.hero_progress_pill.set_track_info(pill_txt, explicit=False)
            is_off_wave = bool(getattr(self.ctrl, "_offline_wave_active", False))
            if is_off_wave:
                self.stream_cache_lbl.setText(f"Noira Music · Оффлайн · {artist}" if artist else "Noira Music · Оффлайн")
            else:
                self.stream_cache_lbl.setText(f"Noira Music · {artist}" if artist else "Noira Music")
            if hasattr(self, "hero_download_btn"):
                self.hero_download_btn.set_download_manager(getattr(self.ctrl, "download_manager", None))
                self.hero_download_btn.set_meta(meta)
            te = getattr(self.ctrl, "taste_engine", None)
            if te is not None and hasattr(te, "format_track_reason"):
                try:
                    self.stream_cache_lbl.setToolTip(te.format_track_reason(meta))
                except Exception:
                    pass
            self.hero_like_btn.blockSignals(True)
            self.hero_like_btn.setChecked(bool(meta.liked))
            self.hero_like_btn.setIcon(
                create_svg_icon(SVG_HEART_FILLED if meta.liked else SVG_HEART, "#F43F5E" if meta.liked else "#F4F4F5", "#F43F5E", 16)
            )
            self.hero_like_btn.blockSignals(False)
            if getattr(self.ctrl, "queue_mode", "local") == "wave":
                self.now_wave_track_lbl.setText(f"Сейчас в потоке Моей волны: {_format_track_line(meta)}")
        else:
            # При переключении трека не мигаем заглушкой «Моя волна», если очередь активна
            has_queue = bool(getattr(self.ctrl, "queue_tracks", None))
            if self._current_status in ("loading", "playing", "paused") and has_queue:
                return
            self.hero_artist_lbl.setText("Моя волна")
            self.hero_progress_pill.set_track_info("Моя волна", explicit=False)
            self.hero_progress_pill.set_progress(0.0)
            self.set_cover_bytes(None)
            if hasattr(self, "hero_download_btn"):
                self.hero_download_btn.set_meta(None)
        self.refresh_next_up()

    def _on_audio_cache_status(self, text: str) -> None:
        if hasattr(self, "stream_cache_lbl"):
            meta = self.ctrl.current_track_meta() if hasattr(self.ctrl, "current_track_meta") else None
            src = "Noira Music"
            if meta is not None:
                st = str(getattr(meta, "source_type", "") or "").lower()
                src = "Noira Music" if st in ("yandex", "", "wave") else ("SoundCloud" if st == "soundcloud" else ("YouTube" if st == "youtube" else "Noira Music"))
            self.stream_cache_lbl.setText(f"{src} · {text}")
            te = getattr(self.ctrl, "taste_engine", None)
            if meta is not None and te is not None and hasattr(te, "format_track_reason"):
                try:
                    self.stream_cache_lbl.setToolTip(te.format_track_reason(meta))
                except Exception:
                    pass

    def refresh_next_up(self) -> None:
        """Дебаунс обновления правой колонки очереди при быстром прокликивании треков."""
        if hasattr(self, "_next_up_debounce_timer"):
            self._next_up_debounce_timer.start()
        else:
            self._refresh_next_up_now()

    def _refresh_next_up_now(self) -> None:
        """Обновляет правую колонку очереди потока (до 16 треков, с обложками 38x38 и длительностью)."""
        if hasattr(self, "_cover_cache"):
            self._cover_cache.clear_targets()
        while self._next_up_rows_box.count():
            item = self._next_up_rows_box.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        queue = list(getattr(self.ctrl, "queue_tracks", None) or [])
        raw_idx = getattr(self.ctrl, "current_index", -1)
        cur_idx = int(raw_idx) if raw_idx is not None else -1
        if hasattr(self, "_next_up_count_lbl"):
            self._next_up_count_lbl.setText(str(len(queue)))
        if not queue or cur_idx < 0:
            self._next_up_empty_lbl.setVisible(True)
            self._next_up_rows_box.addStretch(1)
            return

        start = max(0, cur_idx - 2)
        end = min(len(queue), start + 16)
        visible_items = [(i, queue[i]) for i in range(start, end)]
        if not visible_items:
            self._next_up_empty_lbl.setVisible(True)
            self._next_up_rows_box.addStretch(1)
            return

        self._next_up_empty_lbl.setVisible(False)
        for q_idx, item in visible_items:
            is_active = (q_idx == cur_idx)
            title = "Без названия"
            artist = ""
            cover_url = ""
            dur_str = ""
            if isinstance(item, TrackMeta):
                title = item.title or "Без названия"
                artist = item.artist_str or ", ".join(item.artists) or "Исполнитель"
                cover_url = item.cover_url or ""
                d_sec = int((getattr(item, "duration_ms", 0) or 0) // 1000)
                if d_sec > 0:
                    dur_str = f"{d_sec // 60}:{d_sec % 60:02d}"
            elif isinstance(item, str):
                title = Path(item).stem if not item.startswith("ymstream://") else item
                artist = "Локальный трек"

            row_btn = QPushButton()
            row_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            row_btn.setFixedHeight(50)
            if is_active:
                row_btn.setStyleSheet(
                    "QPushButton { background: rgba(139, 92, 246, 0.14); border: 1px solid rgba(139, 92, 246, 0.35); border-radius: 10px; text-align: left; padding: 0 6px; }"
                    "QPushButton:hover { background: rgba(139, 92, 246, 0.20); }"
                )
            else:
                row_btn.setStyleSheet(
                    "QPushButton { background: rgba(255,255,255,0.02); border: 1px solid transparent; border-radius: 10px; text-align: left; padding: 0 6px; }"
                    "QPushButton:hover { background: #121217; border-color: #22222A; }"
                )
            rlay = QHBoxLayout(row_btn)
            rlay.setContentsMargins(4, 4, 6, 4)
            rlay.setSpacing(8)

            cov = QLabel()
            cov.setFixedSize(38, 38)
            cov.setStyleSheet("border-radius: 7px; background: #18181E;")
            cov.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            cov.setPixmap(_make_rounded_cover_pixmap(None, 38, 7))
            if cover_url:
                self._cover_cache.bind_label(cover_url, cov, 38, 7)
            rlay.addWidget(cov)

            tbox = QVBoxLayout()
            tbox.setContentsMargins(0, 0, 0, 0)
            tbox.setSpacing(1)
            tlbl = QLabel(title)
            tlbl.setStyleSheet(
                f"color: {'#C4B5FD' if is_active else '#F4F4F5'}; font-size: 12px; font-weight: 600; background: transparent;"
            )
            tlbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            albl = QLabel(artist)
            albl.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
            albl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            tbox.addWidget(tlbl)
            tbox.addWidget(albl)
            rlay.addLayout(tbox, 1)

            if dur_str:
                dlbl = QLabel(dur_str)
                dlbl.setStyleSheet(
                    "color: #71717A; font-family: 'JetBrains Mono', monospace; font-size: 10px; background: transparent;"
                )
                dlbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                rlay.addWidget(dlbl)

            row_btn.clicked.connect(lambda _c=False, target_i=q_idx: self._on_next_up_clicked(target_i))
            self._next_up_rows_box.addWidget(row_btn)
        self._next_up_rows_box.addStretch(1)

    def _on_next_up_clicked(self, idx: int) -> None:
        if hasattr(self.ctrl, "play_queue_index") and getattr(self.ctrl, "queue_tracks", None):
            self.ctrl.play_queue_index(idx)
        elif hasattr(self.ctrl, "play_index"):
            self.ctrl.play_index(idx)

    def show_auth_cta(self, message: str = "") -> None:
        if message:
            self.auth_banner_lbl.setText(message)
        self.auth_banner.setVisible(True)
        self.set_playback_state("idle")

    def hide_auth_cta(self) -> None:
        self.auth_banner.setVisible(False)

    def shutdown(self) -> None:
        if self._tune_anim is not None:
            try:
                self._tune_anim.stop()
            except Exception:
                pass
            self._tune_anim = None
        if hasattr(self, "volume_popover"):
            self.volume_popover.close_animated()
        self.visualizer.stop_animations()
