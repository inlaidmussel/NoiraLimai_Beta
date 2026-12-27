"""
Assistant/splash_screen.py — Современный OLED-экран запуска NoiraLimai v5.0.

Особенности:
- Полностью прозрачное безрамочное окно 512×272px (WA_TranslucentBackground + WA_NoSystemBackground,
  без QGraphicsDropShadowEffect и без background-color на корневом виджете — 0 чёрных уголков!).
- Внутренняя OLED-карточка 480×240px (#07070A -> #0B0B10, радиус 18px) с многослойной мягкой тенью
  и градиентной 1px-обводкой, отрисованными напрямую в paintEvent.
- Фирменная анимированная 3D чёрная дыра (68×68px, -26°, Painter's Algorithm, 60 FPS).
- Единый 4-этапный степпер в ровную линию: Ядро · Телеметрия · NoiraMusic · Интерфейс.
- Плавный прогресс-бар 4px (#7C3AED -> #A78BFA -> #DDD6FE) с shimmer-бликом и lerp-интерполяцией.
- Плавное появление (fade-in 200ms) и закрытие (fade-out 180ms) через windowOpacity.
"""

from __future__ import annotations

import math
import time
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)


class _SplashBlackHoleIcon(QWidget):
    """Компактная 3D чёрная дыра NoiraLimai (68×68px, -26°, Painter's Algorithm, 60 FPS)."""

    DISK_TILT_DEG = -26.0
    HOLE_R = 11.5
    RING_RX = 25.0
    RING_RY = 7.4

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedSize(68, 68)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._breath_t: float = 0.0
        self._stream_angle: float = 0.0
        self._photon_angle: float = 0.0
        self._dust: List[Tuple[float, float, float, float, float]] = [
            (0.4, 30.0, 0.28, 0.85, 1.3),
            (1.9, 28.0, 0.30, 0.65, 1.1),
            (3.4, 31.0, 0.26, 0.95, 1.4),
            (4.8, 27.0, 0.32, 0.72, 1.2),
            (5.9, 32.0, 0.25, 0.58, 1.1),
        ]
        self._dust_angles: List[float] = [d[0] for d in self._dust]

    def advance(self, dt_sec: float = 0.016) -> None:
        dt = max(0.001, min(0.05, float(dt_sec)))
        self._breath_t += dt
        self._stream_angle = (self._stream_angle + dt * 68.0) % 360.0
        self._photon_angle = (self._photon_angle - dt * 36.0) % 360.0
        for i, (_a0, _rx, _ry_r, spd, _sz) in enumerate(self._dust):
            self._dust_angles[i] = (self._dust_angles[i] + dt * spd) % math.tau
        self.update()

    def _draw_dust(self, painter: QPainter, front: bool) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        for i, (_a0, rx, ry_r, _spd, sz) in enumerate(self._dust):
            ang = self._dust_angles[i]
            sy = math.sin(ang)
            if (sy >= 0.0) != front:
                continue
            x = rx * math.cos(ang)
            y = rx * ry_r * sy
            col = QColor("#FFFFFF") if (i % 2 == 0) else QColor("#C4B5FD")
            col.setAlpha(215 if front else 105)
            painter.setBrush(col)
            painter.drawEllipse(QPointF(x, y), sz * 0.6, sz * 0.6)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        rx, ry = self.RING_RX, self.RING_RY
        ring_rect = QRectF(-rx, -ry, rx * 2.0, ry * 2.0)

        breath = 1.0 + 0.14 * math.sin(self._breath_t * (math.tau / 4.0))

        # Слой 1: мягкое фиолетовое фоновое свечение (alpha ~0.22)
        aura_r = 33.5
        aura = QRadialGradient(cx, cy, aura_r)
        aura.setColorAt(0.0, QColor(139, 92, 246, int(min(115, 60 * breath))))
        aura.setColorAt(0.55, QColor(109, 40, 217, int(min(50, 24 * breath))))
        aura.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(aura)
        painter.drawEllipse(QPointF(cx, cy), aura_r, aura_r)

        # Слой 2: задняя половина аккреционного кольца (0°..180°) + задние частицы
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(self.DISK_TILT_DEG)
        self._draw_dust(painter, front=False)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(139, 92, 246, 68), 3.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(ring_rect, 0, 180 * 16)
        painter.setPen(QPen(QColor(221, 214, 254, 185), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(ring_rect, 0, 180 * 16)
        painter.restore()

        # Слой 3: абсолютно чёрная сфера горизонта событий (#000000) и фотонное кольцо
        hr = self.HOLE_R
        painter.setPen(QPen(QColor(167, 139, 250, 88), 2.4))
        painter.setBrush(QBrush(QColor("#000000")))
        painter.drawEllipse(QPointF(cx, cy), hr, hr)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor("#000000")))
        painter.drawEllipse(QPointF(cx, cy), hr - 0.25, hr - 0.25)

        p_grad = QConicalGradient(QPointF(cx, cy), self._photon_angle)
        p_grad.setColorAt(0.00, QColor("#EDE9FE"))
        p_grad.setColorAt(0.18, QColor("#C4B5FD"))
        p_grad.setColorAt(0.42, QColor("#8B5CF6"))
        p_grad.setColorAt(0.70, QColor(109, 40, 217, 190))
        p_grad.setColorAt(1.00, QColor("#EDE9FE"))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QBrush(p_grad), 1.45))
        painter.drawEllipse(QPointF(cx, cy), hr, hr)

        # Слой 4: передняя половина аккреционного кольца (180°..360°) с бегущим бликом
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(self.DISK_TILT_DEG)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(167, 139, 250, 88), 4.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(ring_rect, 180 * 16, 180 * 16)
        painter.setPen(QPen(QColor("#FFFFFF"), 1.85, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(ring_rect, 180 * 16, 180 * 16)

        painter.save()
        painter.scale(1.0, ry / rx)
        s_grad = QConicalGradient(QPointF(0.0, 0.0), self._stream_angle)
        s_grad.setColorAt(0.00, QColor(255, 255, 255, 235))
        s_grad.setColorAt(0.10, QColor(221, 214, 254, 175))
        s_grad.setColorAt(0.22, QColor(139, 92, 246, 0))
        s_grad.setColorAt(0.50, QColor(255, 255, 255, 160))
        s_grad.setColorAt(0.64, QColor(139, 92, 246, 0))
        s_grad.setColorAt(1.00, QColor(255, 255, 255, 235))
        s_pen = QPen(QBrush(s_grad), 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        s_pen.setCosmetic(True)
        painter.setPen(s_pen)
        painter.drawArc(QRectF(-rx, -rx, rx * 2.0, rx * 2.0), 180 * 16, 180 * 16)
        painter.restore()

        # Слой 5: передние частицы пыли
        self._draw_dust(painter, front=True)
        painter.restore()
        painter.end()


class _StageStepperBar(QWidget):
    """Единая капсула #0D0D12 с 4 равными по ширине этапами, соединёнными линией 1px."""

    def __init__(self, stages: Tuple[str, ...], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._stages = stages
        self._active_idx: int = 0
        self._all_done: bool = False
        self._pulse: float = 0.0
        self.setFixedHeight(40)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

    def set_state(self, active_idx: int, all_done: bool, pulse: float) -> None:
        self._active_idx = int(active_idx)
        self._all_done = bool(all_done)
        self._pulse = float(pulse)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)

        # Капсула #0D0D12 с рамкой 1px solid #18181F
        painter.setBrush(QColor("#0D0D12"))
        painter.setPen(QPen(QColor("#18181F"), 1.0))
        painter.drawRoundedRect(rect, 10.0, 10.0)

        n = len(self._stages)
        if n == 0:
            return
        seg_w = w / float(n)
        dot_y = h * 0.36

        # Соединительная линия 1px между центрами этапов
        for i in range(n - 1):
            x1 = seg_w * (i + 0.5)
            x2 = seg_w * (i + 1.5)
            line_done = self._all_done or i < self._active_idx
            painter.setPen(QPen(QColor(16, 185, 129, 130) if line_done else QColor("#22222C"), 1.0))
            painter.drawLine(QPointF(x1 + 8.0, dot_y), QPointF(x2 - 8.0, dot_y))

        # Точки и подписи этапов (строго равные доли ширины)
        font_base = painter.font()
        font_base.setFamily("Inter")
        font_base.setPixelSize(10)

        for i, name in enumerate(self._stages):
            cx = seg_w * (i + 0.5)
            is_done = self._all_done or i < self._active_idx
            is_act = (not self._all_done) and (i == self._active_idx)

            if is_done:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(16, 185, 129, 44))
                painter.drawEllipse(QPointF(cx, dot_y), 6.2, 6.2)
                painter.setBrush(QColor("#10B981"))
                painter.drawEllipse(QPointF(cx, dot_y), 3.6, 3.6)
                txt_col = QColor("#D1D5DB")
                font_base.setWeight(font_base.Weight.Medium)
            elif is_act:
                p = 0.5 + 0.5 * math.sin(self._pulse)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(139, 92, 246, int(48 + 62 * p)))
                painter.drawEllipse(QPointF(cx, dot_y), 5.2 + 2.0 * p, 5.2 + 2.0 * p)
                painter.setBrush(QColor("#8B5CF6"))
                painter.drawEllipse(QPointF(cx, dot_y), 3.3, 3.3)
                txt_col = QColor("#FFFFFF")
                font_base.setWeight(font_base.Weight.DemiBold)
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#2E2E38"))
                painter.drawEllipse(QPointF(cx, dot_y), 2.8, 2.8)
                txt_col = QColor("#52525B")
                font_base.setWeight(font_base.Weight.Normal)

            painter.setFont(font_base)
            painter.setPen(txt_col)
            painter.drawText(
                QRectF(seg_w * i + 2.0, dot_y + 7.0, seg_w - 4.0, 16.0),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                name,
            )

        painter.end()


class _SmoothProgressBar(QWidget):
    """Сверхплавный прогресс-бар 4px (#7C3AED -> #A78BFA -> #DDD6FE) с glow и shimmer-бликом."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(4)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._value: float = 0.0
        self._shimmer: float = -0.25

    def set_value(self, val: float, shimmer_pos: Optional[float] = None) -> None:
        self._value = max(0.0, min(100.0, float(val)))
        if shimmer_pos is not None:
            self._shimmer = float(shimmer_pos)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)

        w = float(self.width())
        h = float(self.height())
        r = h / 2.0

        # Трек #16161D
        painter.setBrush(QColor("#16161D"))
        painter.drawRoundedRect(QRectF(0.0, 0.0, w, h), r, r)

        fill_w = w * (self._value / 100.0)
        if fill_w <= 0.5:
            painter.end()
            return

        fill_rect = QRectF(0.0, 0.0, fill_w, h)
        fill_path = QPainterPath()
        fill_path.addRoundedRect(fill_rect, r, r)

        grad = QLinearGradient(0.0, 0.0, max(fill_w, 1.0), 0.0)
        grad.setColorAt(0.0, QColor("#7C3AED"))
        grad.setColorAt(0.62, QColor("#A78BFA"))
        grad.setColorAt(1.0, QColor("#DDD6FE"))
        painter.setBrush(grad)
        painter.drawPath(fill_path)

        # Бегущий световой блик (shimmer) внутри заполненной части
        painter.save()
        painter.setClipPath(fill_path)
        sh_x = self._shimmer * fill_w
        sh_w = max(28.0, fill_w * 0.28)
        sh_grad = QLinearGradient(sh_x - sh_w, 0.0, sh_x + sh_w, 0.0)
        sh_grad.setColorAt(0.0, QColor(255, 255, 255, 0))
        sh_grad.setColorAt(0.5, QColor(255, 255, 255, 130))
        sh_grad.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setBrush(sh_grad)
        painter.drawRect(QRectF(sh_x - sh_w, 0.0, sh_w * 2.0, h))
        painter.restore()

        # Мягкое свечение на кончике
        edge_x = max(2.0, fill_w - 1.0)
        tip = QRadialGradient(edge_x, h / 2.0, 12.0)
        tip.setColorAt(0.0, QColor(237, 233, 254, 220))
        tip.setColorAt(1.0, QColor(167, 139, 250, 0))
        painter.setBrush(tip)
        painter.drawRoundedRect(QRectF(max(0.0, fill_w - 16.0), 0.0, min(fill_w, 16.0), h), r, r)
        painter.end()


class NoiraSplashScreen(QWidget):
    """Современное полностью прозрачное OLED-окно запуска NoiraLimai v5.0 (512×272px, карточка 480×240px)."""

    CARD_W = 480
    CARD_H = 240
    SHADOW_PAD = 16
    CARD_RADIUS = 18.0

    STAGES: Tuple[str, ...] = (
        "Ядро",
        "Телеметрия",
        "NoiraMusic",
        "Интерфейс",
    )

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("NoiraSplashScreen")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.SplashScreen
        )
        # Полная попиксельная прозрачность без системного чёрного фона и без QGraphicsDropShadowEffect
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFixedSize(self.CARD_W + self.SHADOW_PAD * 2, self.CARD_H + self.SHADOW_PAD * 2)

        self._started_ts: float = time.monotonic()
        self._last_tick_t: float = time.perf_counter()
        self._target_pct: float = 0.0
        self._display_pct: float = 0.0
        self._shimmer_pos: float = -0.25
        self._active_stage_idx: int = 0
        self._target_stage_idx: int = 0
        self._all_done: bool = False
        self._pulse_phase: float = 0.0
        self._fade_anim: Optional[QPropertyAnimation] = None
        self._did_fade_in: bool = False
        self._card_bg_cache: Optional[object] = None
        self._card_bg_dpr: float = 0.0

        # Внешний отступ 16px под мягкую многослойную тень (полностью прозрачный!)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(self.SHADOW_PAD, self.SHADOW_PAD, self.SHADOW_PAD, self.SHADOW_PAD)
        outer.setSpacing(0)

        # Прозрачный контейнер карточки (фон/тень/граница рисуются напрямую в paintEvent родителя)
        self.card = QWidget(self)
        self.card.setObjectName("NoiraSplashCard")
        self.card.setFixedSize(self.CARD_W, self.CARD_H)
        self.card.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.card.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        outer.addWidget(self.card)

        root = QVBoxLayout(self.card)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(0)

        # Верхний блок: чёрная дыра 68×68px + заголовок NoiraLimai + капсула v5.0
        header = QHBoxLayout()
        header.setSpacing(14)
        header.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        self.core_orb = _SplashBlackHoleIcon(self.card)
        header.addWidget(self.core_orb)

        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        title_col.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        title_row = QHBoxLayout()
        title_row.setSpacing(9)
        title_row.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.title_lbl = QLabel("NoiraLimai")
        self.title_lbl.setStyleSheet(
            "color: #FFFFFF; font-size: 24px; font-weight: 800; letter-spacing: -0.5px; "
            "background: transparent; border: none;"
        )
        title_row.addWidget(self.title_lbl)

        self.version_badge = QLabel("v5.0")
        self.version_badge.setFixedHeight(20)
        self.version_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.version_badge.setStyleSheet(
            "color: #C4B5FD; background-color: rgba(139, 92, 246, 0.14); "
            "border: 1px solid rgba(139, 92, 246, 0.35); border-radius: 10px; "
            "padding: 0 8px; font-family: 'JetBrains Mono', 'Consolas', monospace; "
            "font-size: 11px; font-weight: 600;"
        )
        title_row.addWidget(self.version_badge)
        title_row.addStretch(1)
        title_col.addLayout(title_row)

        self.subtitle_lbl = QLabel("ИИ-система управления ПК")
        self.subtitle_lbl.setStyleSheet(
            "color: #787882; font-size: 12px; font-weight: 400; "
            "background: transparent; border: none;"
        )
        title_col.addWidget(self.subtitle_lbl)
        header.addLayout(title_col, 1)

        root.addLayout(header)
        root.addSpacing(20)

        # Средний блок: единый ровный степпер из 4 равных этапов
        self.stepper = _StageStepperBar(self.STAGES, self.card)
        root.addWidget(self.stepper)
        self._stage_widgets = [self.stepper] * len(self.STAGES)
        root.addStretch(1)

        # Нижний блок: статус + моноширинные % / время + плавный прогресс-бар
        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        self.stage_lbl = QLabel("Инициализация ядра и памяти...")
        self.stage_lbl.setStyleSheet(
            "color: #A1A1AA; font-size: 12px; font-weight: 500; "
            "background: transparent; border: none;"
        )
        status_row.addWidget(self.stage_lbl, 1)

        self.pct_lbl = QLabel("0% · 0.0s")
        self.pct_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.pct_lbl.setStyleSheet(
            "color: #787882; font-family: 'JetBrains Mono', 'Consolas', monospace; "
            "font-size: 12px; font-weight: 500; background: transparent; border: none;"
        )
        status_row.addWidget(self.pct_lbl)
        root.addLayout(status_row)
        root.addSpacing(8)

        self.progress_bar = _SmoothProgressBar(self.card)
        root.addWidget(self.progress_bar)

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(16)
        self._tick_timer.timeout.connect(self._on_tick)
        self._tick_timer.start()

        self._refresh_stage_chips()

    def _ensure_card_bg_cache(self, dpr: float) -> object:
        from PySide6.QtGui import QPixmap
        if self._card_bg_cache is not None and abs(self._card_bg_dpr - dpr) < 0.01:
            return self._card_bg_cache

        pw = max(1, int(round(self.width() * dpr)))
        ph = max(1, int(round(self.height() * dpr)))
        pm = QPixmap(pw, ph)
        pm.fill(Qt.GlobalColor.transparent)
        pm.setDevicePixelRatio(dpr)

        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        pad = float(self.SHADOW_PAD)
        card_rect = QRectF(pad, pad, float(self.CARD_W), float(self.CARD_H))
        r = self.CARD_RADIUS

        # Сверхплавная многослойная внешняя тень в пределах 16px отступа (квадратичное затухание, без ступенек и чёрных углов)
        painter.setPen(Qt.PenStyle.NoPen)
        layers = 14
        for i in range(layers, 0, -1):
            t = i / float(layers)
            spread = 14.0 * t
            y_off = 3.5 * (1.0 - t * 0.45)
            alpha = int(max(1, round(30.0 * ((1.0 - t * 0.92) ** 2.1))))
            sr = card_rect.adjusted(-spread, -spread + y_off, spread, spread + y_off)
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(sr, r + spread * 0.55, r + spread * 0.55)

        # Деликатный фиолетовый ореол прямо у края карточки
        painter.setBrush(QColor(139, 92, 246, 12))
        painter.drawRoundedRect(card_rect.adjusted(-2.5, -2.5, 2.5, 2.5), r + 2.0, r + 2.0)

        # Основной OLED-фон карточки (#07070A -> #0B0B10)
        card_path = QPainterPath()
        card_path.addRoundedRect(card_rect, r, r)
        painter.save()
        painter.setClipPath(card_path)

        bg_grad = QLinearGradient(card_rect.topLeft(), card_rect.bottomRight())
        bg_grad.setColorAt(0.0, QColor("#07070A"))
        bg_grad.setColorAt(1.0, QColor("#0B0B10"))
        painter.fillRect(card_rect, bg_grad)

        # Деликатное рассеянное свечение за областью чёрной дыры
        glow = QRadialGradient(pad + 58.0, pad + 56.0, 195.0)
        glow.setColorAt(0.0, QColor(139, 92, 246, 36))
        glow.setColorAt(0.55, QColor(109, 40, 217, 12))
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setBrush(glow)
        painter.drawRect(card_rect)
        painter.restore()

        # Тонкая градиентная обводка 1px (сверху светлее, по бокам #8B5CF6/0.16, снизу мягкая)
        border_rect = card_rect.adjusted(0.5, 0.5, -0.5, -0.5)
        border_grad = QLinearGradient(border_rect.topLeft(), border_rect.bottomLeft())
        border_grad.setColorAt(0.0, QColor(255, 255, 255, 31))   # 0.12
        border_grad.setColorAt(0.45, QColor(139, 92, 246, 41))  # 0.16
        border_grad.setColorAt(1.0, QColor(255, 255, 255, 10))  # 0.04
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QBrush(border_grad), 1.0))
        painter.drawRoundedRect(border_rect, r - 0.5, r - 0.5)
        painter.end()

        self._card_bg_cache = pm
        self._card_bg_dpr = dpr
        return pm

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        dpr = max(1.0, float(self.devicePixelRatioF()))
        pm = self._ensure_card_bg_cache(dpr)
        painter.drawPixmap(0, 0, pm)
        painter.end()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._did_fade_in:
            self._did_fade_in = True
            self.setWindowOpacity(0.0)
            anim = QPropertyAnimation(self, b"windowOpacity", self)
            anim.setDuration(200)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._fade_anim = anim
            anim.start()

    @staticmethod
    def _stage_index_for_pct(pct: int) -> int:
        if pct >= 80:
            return 3
        if pct >= 55:
            return 2
        if pct >= 30:
            return 1
        return 0

    def _refresh_stage_chips(self) -> None:
        self.stepper.set_state(self._active_stage_idx, self._all_done, self._pulse_phase)

    def _on_tick(self) -> None:
        now = time.perf_counter()
        dt = max(0.001, min(0.05, now - self._last_tick_t))
        self._last_tick_t = now

        self.core_orb.advance(dt)
        self._pulse_phase = (self._pulse_phase + dt * 5.2) % math.tau
        self._shimmer_pos += dt * 0.95
        if self._shimmer_pos > 1.35:
            self._shimmer_pos = -0.35

        diff = self._target_pct - self._display_pct
        if abs(diff) < 0.25:
            self._display_pct = self._target_pct
        else:
            self._display_pct += diff * min(1.0, dt * 6.5)

        # Строго последовательный переход 0 -> 1 -> 2 -> 3 по мере плавного роста процента
        pct_stage = self._stage_index_for_pct(int(round(self._display_pct)))
        desired_stage = max(self._active_stage_idx, min(self._target_stage_idx, pct_stage))
        if desired_stage > self._active_stage_idx:
            # Переходим не более чем на 1 этап за кадр, чтобы кружочки не перескакивали
            self._active_stage_idx += 1

        self.progress_bar.set_value(self._display_pct, self._shimmer_pos)
        elapsed = max(0.0, time.monotonic() - self._started_ts)
        self.pct_lbl.setText(f"{int(round(self._display_pct))}% · {elapsed:.1f}s")
        self._refresh_stage_chips()

    def set_stage(self, pct: int, text: str, stage_index: Optional[int] = None) -> None:
        clamped = max(0, min(100, int(pct)))
        # Монотонность: прогресс и этап никогда не откатываются назад во время загрузки
        if not self._all_done and clamped < int(self._target_pct):
            clamped = int(self._target_pct)
        self._target_pct = float(clamped)
        self.stage_lbl.setText(text)
        if stage_index is not None:
            cand_idx = max(0, min(len(self.STAGES) - 1, int(stage_index)))
        else:
            cand_idx = self._stage_index_for_pct(clamped)
        if cand_idx > self._target_stage_idx:
            self._target_stage_idx = cand_idx
        if clamped >= 100:
            self._all_done = True
            self._active_stage_idx = len(self.STAGES) - 1
            self._target_stage_idx = len(self.STAGES) - 1
        elif self._target_stage_idx == self._active_stage_idx + 1 and self._display_pct >= float((self._active_stage_idx + 1) * 25 - 2):
            self._active_stage_idx = self._target_stage_idx
        self._refresh_stage_chips()

    def finish_and_fade_out(self, on_finished: Optional[Callable[[], None]] = None) -> None:
        self._all_done = True
        self._target_pct = 100.0
        self._display_pct = 100.0
        self.progress_bar.set_value(100.0, 1.0)
        elapsed = max(0.0, time.monotonic() - self._started_ts)
        self.pct_lbl.setText(f"100% · {elapsed:.1f}s")
        self.stage_lbl.setText("Готово! Открываю интерфейс...")
        self._refresh_stage_chips()

        self._tick_timer.stop()
        if self._fade_anim is not None:
            try:
                self._fade_anim.stop()
            except Exception:
                pass
        anim = QPropertyAnimation(self, b"windowOpacity", self)
        anim.setDuration(180)
        anim.setStartValue(float(self.windowOpacity()))
        anim.setEndValue(0.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def _cleanup() -> None:
            self.close()
            self.deleteLater()
            if callable(on_finished):
                on_finished()

        anim.finished.connect(_cleanup)
        self._fade_anim = anim
        anim.start()
