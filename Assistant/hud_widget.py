"""
hud_widget.py - Dynamic Island ("Капелька") плавающий HUD для NoiraLimai v5.0 (DESIGN_SYSTEM.md §5).

Возможности:
- Компактная анти-алиасинговая капсула сверху по центру экрана:
  - Idle: 220x36 px (пульсирующая точка + Noira + компактная телеметрия CPU · RAM);
  - Music Active: 310x42 px (обложка с пульсацией на басах, бегущая строка названия/артиста,
    5-полосный 60 FPS аудио-визуализатор + фиолетовая/рубиновая подсветка рамки);
- При нажатии «Правый Alt» (WM_INPUT / GetAsyncKeyState) или клике по капсуле —
  плавный OutBack-морфинг (240 мс) в мини-диспетчер задач (420x310+ px) с 3-колоночной
  телеметрией CPU / RAM / GPU, мини-плеером, быстрой строкой команд и Топ-6 процессов;
- Полная обратная совместимость с API тестов v3.2 (`test_v32_hud.py`).
"""

from __future__ import annotations

import math
import time
import os
import re
from typing import Any, Dict, List, Optional

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QParallelAnimationGroup,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QScreen,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui_theme import (
    SVG_MIC,
    SVG_MONITOR,
    SVG_PAUSE,
    SVG_PLAY,
    SVG_SKIP_BACK,
    SVG_SKIP_FORWARD,
    SVG_VOLUME,
    SVG_VOLUME_LOW,
    SVG_VOLUME_MUTE,
    SVG_X,
    create_svg_icon,
    get_accent_palette,
    svg_to_pixmap,
)

try:
    from lyrics_engine import LyricLine, LyricsEngine, find_active_line_index
except ImportError:
    LyricLine = None
    LyricsEngine = None

    def find_active_line_index(lines: List[Any], position_ms: int) -> int:
        active = -1
        for i, line in enumerate(lines or []):
            if int(getattr(line, "time_ms", 0)) <= position_ms:
                active = i
            else:
                break
        return active

try:
    import psutil
except ImportError:
    psutil = None

_SYSTEM_PROCESS_NAMES = {
    "system",
    "secure system",
    "system idle process",
    "registry",
    "memcompression",
    "vmmem",
    "vmmemwsl",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "services.exe",
    "lsass.exe",
    "svchost.exe",
    "winlogon.exe",
    "dwm.exe",
    "explorer.exe",
    "audiodg.exe",
    "fontdrvhost.exe",
    "ctfmon.exe",
    "sihost.exe",
    "taskhostw.exe",
    "runtimebroker.exe",
    "searchapp.exe",
    "searchhost.exe",
    "searchindexer.exe",
    "startmenuexperiencehost.exe",
    "shellexperiencehost.exe",
    "textinputhost.exe",
    "wmiprvse.exe",
    "msmpeng.exe",
    "nissrv.exe",
    "securityhealthservice.exe",
    "securityhealthsystray.exe",
    "smartscreen.exe",
    "tiworker.exe",
    "trustedinstaller.exe",
    "conhost.exe",
    "dllhost.exe",
    "spoolsv.exe",
    "dashost.exe",
    "werfault.exe",
    "taskmgr.exe",
}

_PROTECTED_PROCESS_NAMES = _SYSTEM_PROCESS_NAMES | {"noiralimai.exe"}


def _is_hidden_system_process(pid: int, name: str, exe_path: str = "") -> bool:
    """Возвращает True для системных процессов и служб Windows."""
    if pid <= 4:
        return True
    name_low = (name or "").strip().lower()
    if not name_low or name_low in _SYSTEM_PROCESS_NAMES:
        return True
    exe_low = (exe_path or "").strip().lower()
    if exe_low:
        if exe_low == name_low or (":\\" not in exe_low and not exe_low.startswith("\\\\") and "/" not in exe_low):
            return True
        sys_root = os.environ.get("SystemRoot", r"C:\Windows").strip().lower().rstrip("\\/")
        if exe_low.startswith(sys_root + "\\") or exe_low.startswith(sys_root + "/"):
            return True
        if "\\microsoft\\windows defender\\" in exe_low:
            return True
    return False


def _compact_preview_text(raw_text: str, max_len: int = 260) -> str:
    """Преобразует markdown-ответ в компактный текст без смайлов и сырых токенов."""
    txt = (raw_text or "").strip()
    if not txt:
        return "Готово."
    txt = re.sub(r"```[\s\S]*?```", "[код]", txt)
    txt = re.sub(r"\*\*(.+?)\*\*", r"\1", txt)
    txt = re.sub(r"`([^`]+)`", r"\1", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt).strip()
    if len(txt) > max_len:
        txt = txt[: max_len - 1].rstrip() + "…"
    return txt


def collect_top_processes(sort_by: str = "ram", limit: int = 6, proc_cache: Optional[Dict[int, Any]] = None) -> List[Dict[str, Any]]:
    """Собирает список пользовательских процессов, наиболее нагружающих ПК."""
    if psutil is None:
        return []

    items: List[Dict[str, Any]] = []
    cache = proc_cache if proc_cache is not None else {}
    seen_pids = set()
    cpu_count = max(1, psutil.cpu_count(logical=True) or 1)
    self_pid = os.getpid()

    try:
        for proc in psutil.process_iter(["pid", "name", "exe", "memory_info"]):
            try:
                pid = int(proc.info.get("pid") or 0)
                name = (proc.info.get("name") or "").strip() or f"PID {pid}"
                exe_path = (proc.info.get("exe") or "").strip()
                if _is_hidden_system_process(pid, name, exe_path):
                    continue
                seen_pids.add(pid)

                cached_proc = cache.get(pid)
                if cached_proc is None:
                    cache[pid] = proc
                    cached_proc = proc
                raw_cpu = float(cached_proc.cpu_percent(interval=None) or 0.0)

                norm_cpu = min(100.0, max(0.0, raw_cpu / cpu_count))
                mem_info = proc.info.get("memory_info")
                mem_mb = round((mem_info.rss / (1024.0 * 1024.0)), 1) if mem_info else 0.0

                is_protected = (pid == self_pid) or (name.lower() in _PROTECTED_PROCESS_NAMES)
                items.append({
                    "pid": pid,
                    "name": name,
                    "cpu": norm_cpu,
                    "mem_mb": mem_mb,
                    "protected": is_protected,
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
            except Exception:
                continue
    except Exception:
        return []

    for stale_pid in [p for p in list(cache.keys()) if p not in seen_pids]:
        cache.pop(stale_pid, None)

    key_name = "mem_mb" if sort_by == "ram" else "cpu"
    items.sort(key=lambda x: (x[key_name], x["mem_mb"]), reverse=True)
    return items[:limit]


def _make_rounded_thumb(pm: Optional[QPixmap], size: int = 24, radius: int = 6, accent_hex: str = "#8B5CF6") -> QPixmap:
    canvas = QPixmap(size, size)
    canvas.fill(Qt.GlobalColor.transparent)
    p = QPainter(canvas)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, size, size), float(radius), float(radius))
    p.setClipPath(clip)

    if pm is not None and not pm.isNull():
        scaled = pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        sx = max(0, (scaled.width() - size) // 2)
        sy = max(0, (scaled.height() - size) // 2)
        p.drawPixmap(0, 0, scaled, sx, sy, size, size)
    else:
        p.fillRect(0, 0, size, size, QColor("#121217"))
        p.setPen(QColor(accent_hex))
        f = p.font()
        f.setPixelSize(max(10, size // 2))
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, "N")

    p.setClipping(False)
    p.setPen(QPen(QColor(255, 255, 255, 28), 1.0))
    p.drawRoundedRect(QRectF(0.5, 0.5, size - 1.0, size - 1.0), float(radius), float(radius))
    p.end()
    return canvas


def compute_6band_fft(samples: Any, sample_rate: int = 44100) -> List[float]:
    """Вычисляет 6-полосный спектр (40-150 Гц бас, 300-2500 Гц вокал, 4-12 кГц хай-хэты)."""
    try:
        import numpy as np

        arr = np.asarray(samples, dtype=np.float32).reshape(-1)
        if len(arr) < 64:
            return [0.16] * 6
        if len(arr) > 2048:
            arr = arr[-2048:]
        win = np.hanning(len(arr)).astype(np.float32)
        spec = np.abs(np.fft.rfft(arr * win))
        freqs = np.fft.rfftfreq(len(arr), d=1.0 / max(8000, int(sample_rate)))

        band_ranges = (
            (40.0, 85.0),      # 1: sub-bass
            (85.0, 150.0),     # 2: bass / kick
            (300.0, 900.0),    # 3: low-mid / vocals
            (900.0, 2500.0),   # 4: vocals / presence
            (4000.0, 7500.0),  # 5: hi-hats
            (7500.0, 12000.0), # 6: cymbals / air
        )
        out: List[float] = []
        norm_div = max(1.0, float(len(arr)) * 0.18)
        for idx, (f_lo, f_hi) in enumerate(band_ranges):
            mask = (freqs >= f_lo) & (freqs <= f_hi)
            if np.any(mask):
                val = float(np.mean(spec[mask])) / norm_div
                # Лёгкая компенсация спада ВЧ в музыкальном спектре
                boost = 1.0 if idx < 2 else (1.35 if idx < 4 else 1.75)
                lvl = max(0.16, min(1.0, math.sqrt(max(0.0, val * boost))))
            else:
                lvl = 0.16
            out.append(lvl)
        return out
    except Exception:
        return [0.16] * 6


def compute_7band_fft(
    samples: Any,
    sample_rate: int = 44100,
    agc_state: Optional[Dict[str, float]] = None,
) -> List[float]:
    """7-полосный логарифмический FFT (45 Гц - 14 кГц) с перцептивным наклоном, компрессией x^0.55 и AGC (2.5с)."""
    try:
        import numpy as np

        arr = np.asarray(samples, dtype=np.float32).reshape(-1)
        if len(arr) < 64:
            return [0.18] * 7
        if len(arr) > 2048:
            arr = arr[-2048:]
        win = np.hanning(len(arr)).astype(np.float32)
        spec = np.abs(np.fft.rfft(arr * win))
        freqs = np.fft.rfftfreq(len(arr), d=1.0 / max(8000, int(sample_rate)))

        band_ranges = (
            (45.0, 90.0),      # 1: саб-бас / кик
            (90.0, 180.0),     # 2: удар кика / бас
            (180.0, 450.0),    # 3: нижняя середина / бас-гитара
            (450.0, 1200.0),   # 4: основной вокал
            (1200.0, 3000.0),  # 5: вокал и слова
            (3000.0, 6500.0),  # 6: снейр и транзиенты
            (6500.0, 14000.0), # 7: хай-хэты и тарелки
        )
        tilt_gains = (1.0, 1.15, 1.45, 1.85, 2.3, 3.0, 3.8)

        raw_vals: List[float] = []
        norm_div = max(1.0, float(len(arr)) * 0.16)
        for idx, (f_lo, f_hi) in enumerate(band_ranges):
            mask = (freqs >= f_lo) & (freqs <= f_hi)
            if np.any(mask):
                b_spec = spec[mask]
                rms = float(np.sqrt(np.mean(b_spec ** 2)))
                pk = float(np.max(b_spec))
                energy = (0.65 * rms + 0.35 * pk) / norm_div
                raw_vals.append(max(0.0, energy * tilt_gains[idx]))
            else:
                raw_vals.append(0.0)

        frame_peak = max(raw_vals) if raw_vals else 0.0
        now_mono = time.monotonic()
        if agc_state is not None:
            prev_ts = float(agc_state.get("ts") or now_mono)
            dt = max(0.001, min(1.0, now_mono - prev_ts))
            prev_peak = float(agc_state.get("peak") or 0.25)
            decayed_peak = prev_peak * math.exp(-dt / 2.5)
            agc_peak = max(0.06, frame_peak, decayed_peak)
            agc_state["peak"] = agc_peak
            agc_state["ts"] = now_mono
        else:
            agc_peak = max(0.06, frame_peak)

        agc_gain = 1.0 / agc_peak
        out: List[float] = []
        for rv in raw_vals:
            compressed = math.pow(min(max(0.0, rv * agc_gain), 1.0), 0.55)
            out.append(max(0.16, min(1.0, compressed)))
        return out
    except Exception:
        return [0.18] * 7


class BeatBarsWidget(QWidget):
    """7-band live beat & vocal-reactive audio visualizer drawn via QPainter (60 FPS)."""

    def __init__(self, num_bars: int = 7, accent_hex: str = "#8B5CF6", parent=None):
        super().__init__(parent)
        self._num_bars = num_bars
        self._accent = QColor(accent_hex)
        self._heights = [0.18] * num_bars
        self._playing = False
        self._phase = 0.0
        self.setFixedSize(num_bars * 5 + 2, 18)

    def set_accent_color(self, accent_hex: str) -> None:
        self._accent = QColor(accent_hex)
        self.update()

    def step(self, playing: bool, peak: float = 0.0, bands: Optional[List[float]] = None) -> None:
        self._playing = playing
        self._phase += 0.24 if playing else 0.05
        for i in range(self._num_bars):
            if playing:
                if bands and i < len(bands):
                    target = max(0.16, min(1.0, float(bands[i])))
                else:
                    base = 0.45 + 0.42 * math.sin(self._phase * (1.0 + i * 0.23) + i * 1.15)
                    target = max(0.18, min(1.0, base * 0.72 + peak * 0.45))
            else:
                target = 0.16
            alpha = 0.72 if target > self._heights[i] else 0.25
            self._heights[i] = self._heights[i] * (1.0 - alpha) + target * alpha
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = self.height()
        bar_w = 2.5
        gap = 2.1
        min_bh = 4.0 if self._playing else 2.0
        c_top = QColor(self._accent).lighter(128)
        grad = QLinearGradient(0, h, 0, 0)
        grad.setColorAt(0.0, self._accent)
        grad.setColorAt(1.0, c_top)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(grad))

        for i, level in enumerate(self._heights):
            bh = max(min_bh, level * (h - 2.0))
            x = i * (bar_w + gap) + 1.0
            y = (h - bh) / 2.0
            painter.drawRoundedRect(QRectF(x, y, bar_w, bh), 1.3, 1.3)
        painter.end()


class _DynamicIslandCapsule(QWidget):
    """Anti-aliased #000000 capsule pill with 1px border, beat glow, marquee track title & live beat bars."""

    clicked = Signal()

    def __init__(self, accent_hex: str = "#8B5CF6", parent=None):
        super().__init__(parent)
        self._accent = QColor(accent_hex)
        self._music_active = False
        self._playing = False
        self._track_title = ""
        self._track_artist = ""
        self._cover_pm: Optional[QPixmap] = None
        self._cpu_pct = 0
        self._ram_pct = 0
        self._dot_phase = 0.0
        self._marquee_px = 0.0
        self._beat_level = 0.0
        self._bars = [0.18] * 7
        self._expanded = False
        self._press_global_pos: Optional[QPoint] = None
        self._did_drag = False
        self._drag_threshold = 4
        self._focus_rem_sec: int = 0
        self._focus_total_sec: int = 1
        self._focus_running: bool = False
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(220, 36)

    def set_focus_timer(self, rem_sec: int, total_sec: int, running: bool) -> None:
        self._focus_rem_sec = max(0, int(rem_sec))
        self._focus_total_sec = max(1, int(total_sec))
        self._focus_running = bool(running)
        self.update()

    def set_accent_color(self, accent_hex: str) -> None:
        self._accent = QColor(accent_hex)
        self.update()

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self.update()

    def set_telemetry(self, cpu_pct: int, ram_pct: int) -> None:
        self._cpu_pct = int(cpu_pct)
        self._ram_pct = int(ram_pct)
        self.update()

    def set_music_state(self, active: bool, playing: bool, title: str = "", artist: str = "", cover: Optional[QPixmap] = None) -> None:
        self._music_active = bool(active)
        self._playing = bool(playing)
        if title != self._track_title or artist != self._track_artist:
            self._marquee_px = 0.0
        self._track_title = title or ""
        self._track_artist = artist or ""
        if cover is not None and not cover.isNull():
            self._cover_pm = _make_rounded_thumb(cover, 24, 6, self._accent.name())
        elif not self._music_active:
            self._cover_pm = None
        self.update()

    def tick_animation(self, peak: float = 0.0, bands: Optional[List[float]] = None) -> None:
        self._dot_phase += 0.14 if self._playing else 0.07
        if self._dot_phase > 2 * math.pi * 100:
            self._dot_phase -= 2 * math.pi * 100
        if self._playing:
            bass_energy = float(bands[0] + bands[1]) * 0.5 if (bands and len(bands) >= 2) else peak
            wave = 0.5 + 0.5 * math.sin(self._dot_phase * 1.9)
            target_beat = max(0.0, min(1.0, wave * 0.30 + bass_energy * 0.70))
            b_alpha = 0.65 if target_beat > self._beat_level else 0.22
            self._beat_level = self._beat_level * (1.0 - b_alpha) + target_beat * b_alpha
            self._marquee_px += 0.55
            for i in range(7):
                if bands and i < len(bands):
                    t = max(0.16, min(1.0, float(bands[i])))
                elif peak > 0.01:
                    t = max(0.16, min(1.0, 0.16 + peak * 0.84))
                else:
                    t = 0.16
                alpha = 0.72 if t > self._bars[i] else 0.25
                self._bars[i] = self._bars[i] * (1.0 - alpha) + t * alpha
        else:
            self._beat_level *= 0.75
            for i in range(7):
                self._bars[i] = self._bars[i] * 0.75 + 0.16 * 0.25
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
            self._press_global_pos = pos
            self._did_drag = False
            host = self.window()
            if hasattr(host, "_begin_drag"):
                host._begin_drag(pos)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._press_global_pos is not None and (event.buttons() & Qt.LeftButton):
            pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
            if not self._did_drag and (pos - self._press_global_pos).manhattanLength() >= self._drag_threshold:
                self._did_drag = True
            if self._did_drag:
                host = self.window()
                if hasattr(host, "_update_drag"):
                    host._update_drag(pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            was_drag = self._did_drag
            self._press_global_pos = None
            self._did_drag = False
            host = self.window()
            if was_drag:
                if hasattr(host, "_end_drag"):
                    host._end_drag()
            else:
                if hasattr(host, "_cancel_drag"):
                    host._cancel_drag()
                self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        w = float(self.width())
        h = float(self.height())
        radius = h / 2.0

        # Pure #000000 surface with crisp 1px border + beat-synced violet/crimson glow
        rect = QRectF(0.75, 0.75, w - 1.5, h - 1.5)
        painter.setBrush(QBrush(QColor("#000000")))
        if self._music_active and self._playing:
            c_brd = QColor(self._accent)
            c_brd.setAlpha(int(90 + 75 * self._beat_level))
            painter.setPen(QPen(c_brd, 1.15))
        elif self._expanded:
            painter.setPen(QPen(QColor("#272730"), 1.0))
        else:
            painter.setPen(QPen(QColor("#1E1E24"), 1.0))
        painter.drawRoundedRect(rect, radius - 0.75, radius - 0.75)

        if not self._music_active:
            # Idle Dynamic Island: pulsing 6px dot + "Noira" on left | JetBrains Mono "CPU XX% · RAM XX%" on right
            pulse = 0.5 + 0.5 * math.sin(self._dot_phase)
            cx, cy = 17.0, h / 2.0
            halo = QColor(self._accent)
            halo.setAlpha(int(40 + pulse * 65))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(halo))
            painter.drawEllipse(QPointF(cx, cy), 5.0 + pulse * 2.0, 5.0 + pulse * 2.0)

            painter.setBrush(QBrush(self._accent))
            painter.drawEllipse(QPointF(cx, cy), 3.0, 3.0)

            if self._focus_running and self._focus_rem_sec > 0:
                arc_rect = QRectF(cx - 7.5, cy - 7.5, 15.0, 15.0)
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor("#272730"), 1.6))
                painter.drawArc(arc_rect, 0, 360 * 16)
                ratio = max(0.0, min(1.0, self._focus_rem_sec / float(self._focus_total_sec)))
                painter.setPen(QPen(QColor(self._accent), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawArc(arc_rect, 90 * 16, int(-360 * 16 * ratio))

            f_title = QFont("Inter", 9)
            f_title.setPixelSize(12)
            f_title.setWeight(QFont.Weight.DemiBold)
            painter.setFont(f_title)
            painter.setPen(QColor("#F4F4F5"))
            painter.drawText(QRectF(28.0, 0.0, 58.0, h), Qt.AlignVCenter | Qt.AlignLeft, "Noira")

            f_mono = QFont("JetBrains Mono", 9)
            f_mono.setStyleHint(QFont.StyleHint.Monospace)
            f_mono.setPixelSize(11)
            painter.setFont(f_mono)
            painter.setPen(QColor("#A78BFA") if (self._focus_running and self._focus_rem_sec > 0) else QColor("#71717A"))
            if self._focus_running and self._focus_rem_sec > 0:
                m_i, s_i = divmod(self._focus_rem_sec, 60)
                tel_txt = f"{m_i:02d}:{s_i:02d} · RAM {self._ram_pct}%"
            else:
                tel_txt = f"CPU {self._cpu_pct}% · RAM {self._ram_pct}%"
            painter.drawText(QRectF(78.0, 0.0, w - 92.0, h), Qt.AlignVCenter | Qt.AlignRight, tel_txt)
        else:
            # Active Music Dynamic Island: Cover (24x24, beat pulse) + 2-line marquee + 5 beat bars
            scale = 1.0 + (0.07 * self._beat_level if self._playing else 0.0)
            cov_sz = 24.0 * scale
            cov_x = 12.0 - (cov_sz - 24.0) / 2.0
            cov_y = (h - cov_sz) / 2.0
            pm = self._cover_pm or _make_rounded_thumb(None, 24, 6, self._accent.name())
            painter.drawPixmap(QRectF(cov_x, cov_y, cov_sz, cov_sz), pm, QRectF(pm.rect()))

            # Center two-line metadata (clipped cleanly)
            text_x = 44.0
            text_w = max(80.0, w - 92.0)
            painter.save()
            painter.setClipRect(QRectF(text_x, 3.0, text_w, h - 6.0))

            f_track = QFont("Inter", 9)
            f_track.setPixelSize(12)
            f_track.setBold(True)
            painter.setFont(f_track)
            painter.setPen(QColor("#F4F4F5"))
            title_str = self._track_title or "NoiraMusic"
            fm_t = QFontMetrics(f_track)
            tw = fm_t.horizontalAdvance(title_str)
            if tw > text_w and self._playing:
                span = tw + 36.0
                off = self._marquee_px % span
                painter.drawText(QPointF(text_x - off, 16.5), title_str)
                painter.drawText(QPointF(text_x - off + span, 16.5), title_str)
            else:
                painter.drawText(QRectF(text_x, 4.0, text_w, 16.0), Qt.AlignVCenter | Qt.AlignLeft, title_str)

            f_art = QFont("Inter", 8)
            f_art.setPixelSize(10)
            painter.setFont(f_art)
            painter.setPen(QColor("#A1A1AA"))
            painter.drawText(QRectF(text_x, 20.0, text_w, 14.0), Qt.AlignVCenter | Qt.AlignLeft, self._track_artist or "Моя волна")
            painter.restore()

            # 7-band FFT beat & vocal-reactive visualizer on right
            bar_x0 = w - 42.0
            bar_w = 2.4
            gap = 2.0
            min_bh = 4.0 if self._playing else 2.0
            c_top = QColor(self._accent).lighter(130)
            grad = QLinearGradient(0, h, 0, 0)
            grad.setColorAt(0.0, self._accent)
            grad.setColorAt(1.0, c_top)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(grad))
            for i, level in enumerate(self._bars):
                bh = max(min_bh, level * 18.0)
                bx = bar_x0 + i * (bar_w + gap)
                by = (h - bh) / 2.0
                painter.drawRoundedRect(QRectF(bx, by, bar_w, bh), 1.2, 1.2)

        painter.end()


class _HudKaraokeCanvas(QWidget):
    """Компактный 3-строчный караоке-рендер для раскрытого HUD с плавной прокруткой вверх (220ms OutCubic)."""

    _ROW_H = 19.0

    def __init__(self, accent_hex: str = "#8B5CF6", parent=None):
        super().__init__(parent)
        self._accent = QColor(accent_hex)
        self._lines: List[Any] = []
        self._active_idx: int = -1
        self._pos_ms: int = 0
        self._scroll_offset: float = 0.0
        self._status_text: str = ""
        self._scroll_anim: Optional[QPropertyAnimation] = None
        self.setMinimumHeight(0)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def sizeHint(self) -> QSize:
        return QSize(388, 60)

    def _get_scroll_offset(self) -> float:
        return float(self._scroll_offset)

    def _set_scroll_offset(self, val: float) -> None:
        self._scroll_offset = float(val)
        self.update()

    scrollOffset = Property(float, _get_scroll_offset, _set_scroll_offset)

    def set_accent_color(self, accent: Any) -> None:
        if isinstance(accent, QColor):
            self._accent = QColor(accent)
        else:
            c = QColor(str(accent or "#8B5CF6"))
            if c.isValid():
                self._accent = c
        self.update()

    def set_loading_status(self, msg: str) -> None:
        self._lines = []
        self._active_idx = -1
        self._scroll_offset = 0.0
        self._status_text = str(msg or "Поиск синхронизированного текста…")
        self.update()

    def set_synced_lyrics(self, lines: List[Any], empty_hint: str = "Синхронизированный текст не найден") -> None:
        self._lines = list(lines or [])
        self._status_text = "" if self._lines else empty_hint
        if self._lines:
            self._active_idx = find_active_line_index(self._lines, self._pos_ms)
        else:
            self._active_idx = -1
        self._scroll_offset = 0.0
        self.update()

    def set_position_ms(self, pos_ms: int, animate: bool = True) -> None:
        self._pos_ms = max(0, int(pos_ms))
        if not self._lines:
            return
        new_idx = find_active_line_index(self._lines, self._pos_ms)
        if new_idx == self._active_idx:
            return
        old_idx = self._active_idx
        self._active_idx = new_idx
        is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        if not animate or is_offscreen:
            self._scroll_offset = 0.0
            self.update()
            return
        if self._scroll_anim is not None:
            try:
                self._scroll_anim.stop()
            except Exception:
                pass
        start_px = self._ROW_H if new_idx > old_idx else -self._ROW_H
        anim = QPropertyAnimation(self, b"scrollOffset", self)
        anim.setDuration(220)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(float(start_px))
        anim.setEndValue(0.0)
        self._scroll_anim = anim
        anim.start()

    def _line_text_at(self, idx: int) -> str:
        if not self._lines:
            return ""
        if idx == -1 and self._active_idx == -1:
            return "• • •"
        if 0 <= idx < len(self._lines):
            return str(getattr(self._lines[idx], "text", "") or "").strip() or "♪"
        return ""

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = float(self.width())
        h = float(self.height())
        if w <= 10 or h <= 10:
            painter.end()
            return

        if not self._lines:
            f_hint = QFont("Inter", 8)
            f_hint.setPixelSize(11)
            painter.setFont(f_hint)
            painter.setPen(QColor("#71717A"))
            fm = QFontMetrics(f_hint)
            txt = fm.elidedText(self._status_text or "Синхронизация текста…", Qt.TextElideMode.ElideRight, int(w - 24))
            painter.drawText(QRectF(12.0, 0.0, w - 24.0, h), Qt.AlignmentFlag.AlignCenter, txt)
            painter.end()
            return

        center_y = h / 2.0
        row_h = self._ROW_H

        # Мягкая подсветка активной центральной строки под цвет обложки или #8B5CF6
        pill_rect = QRectF(8.0, center_y - row_h / 2.0 - 1.0, w - 16.0, row_h + 2.0)
        grad = QLinearGradient(pill_rect.left(), 0.0, pill_rect.right(), 0.0)
        c_edge = QColor(self._accent)
        c_edge.setAlpha(12)
        c_mid = QColor(self._accent)
        c_mid.setAlpha(38)
        grad.setColorAt(0.0, c_edge)
        grad.setColorAt(0.5, c_mid)
        grad.setColorAt(1.0, c_edge)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawRoundedRect(pill_rect, 6.0, 6.0)

        # Аккуратный левый световой штрих у активной строки
        bar_col = QColor(self._accent)
        bar_col.setAlpha(210)
        painter.setBrush(QBrush(bar_col))
        painter.drawRoundedRect(QRectF(10.0, center_y - 6.0, 2.5, 12.0), 1.25, 1.25)

        painter.save()
        painter.setClipRect(QRectF(14.0, 2.0, w - 28.0, h - 4.0))

        base_idx = self._active_idx
        f_sub = QFont("Inter", 8)
        f_sub.setPixelSize(11)
        f_cur = QFont("Inter", 9)
        f_cur.setPixelSize(12)
        f_cur.setBold(True)

        # Рисуем 5 слотов (-2 .. +2), чтобы при прокрутке новые строки плавно въезжали без рывков
        for rel in (-2, -1, 0, 1, 2):
            line_idx = base_idx + rel
            txt = self._line_text_at(line_idx)
            if not txt:
                continue
            y_mid = center_y + rel * row_h + self._scroll_offset
            dist = abs(y_mid - center_y)
            if dist > row_h * 2.1:
                continue

            if rel == 0 and abs(self._scroll_offset) < row_h * 0.55:
                font = f_cur
                color = QColor("#F4F4F5")
            elif rel < 0:
                font = f_sub
                color = QColor("#52525B")
            else:
                font = f_sub
                color = QColor("#71717A")

            fade = max(0.0, min(1.0, 1.0 - max(0.0, dist - row_h * 1.05) / (row_h * 0.95)))
            color.setAlpha(int(round(255 * fade)))
            painter.setFont(font)
            painter.setPen(color)
            fm = QFontMetrics(font)
            elided = fm.elidedText(txt, Qt.TextElideMode.ElideRight, int(w - 32))
            painter.drawText(
                QRectF(16.0, y_mid - row_h / 2.0, w - 32.0, row_h),
                Qt.AlignmentFlag.AlignCenter,
                elided,
            )

        painter.restore()
        painter.end()


class _HudAudioSlider(QWidget):
    """Компактный горизонтальный слайдер громкости (трек 4px, бегунок 10->12px на hover)."""

    value_changed = Signal(int)

    def __init__(self, accent_hex: str = "#8B5CF6", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(20)
        self.setMinimumWidth(60)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self._value: int = 75
        self._accent = QColor(accent_hex)
        self._hovered: bool = False
        self._dragging: bool = False

    def is_dragging(self) -> bool:
        return self._dragging

    def value(self) -> int:
        return self._value

    def set_value(self, val: int) -> None:
        clamped = max(0, min(100, int(val)))
        if clamped != self._value:
            self._value = clamped
            self.update()

    def set_accent_color(self, accent_hex: str) -> None:
        self._accent = QColor(accent_hex)
        self.update()

    def _x_to_val(self, x: float) -> int:
        pad = 6.0
        usable = max(1.0, float(self.width()) - 2.0 * pad)
        ratio = (x - pad) / usable
        return max(0, min(100, int(round(ratio * 100.0))))

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            val = self._x_to_val(event.position().x())
            self.set_value(val)
            self.value_changed.emit(val)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            val = self._x_to_val(event.position().x())
            if val != self._value:
                self.set_value(val)
                self.value_changed.emit(val)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)

        cy = self.height() / 2.0
        pad = 6.0
        track_w = max(1.0, float(self.width()) - 2.0 * pad)
        track_h = 4.0
        top_y = cy - track_h / 2.0

        painter.setBrush(QColor("#1E1E26"))
        painter.drawRoundedRect(QRectF(pad, top_y, track_w, track_h), 2.0, 2.0)

        ratio = max(0.0, min(1.0, self._value / 100.0))
        fill_w = track_w * ratio
        if fill_w > 0.5:
            painter.setBrush(self._accent)
            painter.drawRoundedRect(QRectF(pad, top_y, fill_w, track_h), 2.0, 2.0)

        knob_r = 6.0 if (self._hovered or self._dragging) else 5.0
        knob_x = pad + fill_w
        painter.setBrush(QColor("#FFFFFF"))
        painter.setPen(QPen(QColor(0, 0, 0, 90), 1.0))
        painter.drawEllipse(QPointF(knob_x, cy), knob_r, knob_r)


class _HudAudioCapsule(QFrame):
    """Аудио-капсула 36px в раскрытом HUD: Mute + Slider + % + переключатель Система/Музыка + wheelEvent."""

    mute_clicked = Signal()
    volume_changed = Signal(int)
    mode_toggled = Signal(str)
    wheel_step = Signal(int)

    def __init__(self, accent_hex: str = "#8B5CF6", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("HudAudioCapsule")
        self.setFixedHeight(36)
        self.setStyleSheet(
            "#HudAudioCapsule { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 10px; }"
        )
        self._mode: str = "system"  # "system" | "music"

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(10)

        self.mute_btn = QPushButton()
        self.mute_btn.setObjectName("HudAudioMuteBtn")
        self.mute_btn.setFixedSize(20, 20)
        self.mute_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mute_btn.setIcon(create_svg_icon(SVG_VOLUME, "#A1A1AA", "#FFFFFF", 16))
        self.mute_btn.setIconSize(QSize(16, 16))
        self.mute_btn.setStyleSheet("QPushButton { background: transparent; border: none; }")
        self.mute_btn.clicked.connect(self.mute_clicked.emit)
        lay.addWidget(self.mute_btn)

        self.slider = _HudAudioSlider(accent_hex=accent_hex, parent=self)
        self.slider.value_changed.connect(self.volume_changed.emit)
        lay.addWidget(self.slider, 1)

        self.pct_lbl = QLabel("75%")
        self.pct_lbl.setObjectName("HudAudioPctLabel")
        self.pct_lbl.setFixedWidth(34)
        self.pct_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.pct_lbl.setStyleSheet(
            "color: #F4F4F5; font-family: 'JetBrains Mono', 'Consolas', monospace; "
            "font-size: 11px; font-weight: 600; background: transparent; border: none;"
        )
        lay.addWidget(self.pct_lbl)

        self.mode_btn = QPushButton("Система")
        self.mode_btn.setObjectName("HudAudioModeBtn")
        self.mode_btn.setFixedHeight(22)
        self.mode_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.mode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_btn.setStyleSheet(
            """
            #HudAudioModeBtn {
                background-color: #141419;
                border: 1px solid #22222A;
                border-radius: 6px;
                padding: 0 8px;
                color: #E4E4E7;
                font-size: 10px;
                font-weight: 600;
            }
            #HudAudioModeBtn:hover {
                border-color: #32323E;
                color: #FFFFFF;
            }
            """
        )
        self.mode_btn.clicked.connect(self._toggle_mode)
        lay.addWidget(self.mode_btn)

    def mode(self) -> str:
        return self._mode

    def _toggle_mode(self) -> None:
        self._mode = "music" if self._mode == "system" else "system"
        self.mode_btn.setText("Система" if self._mode == "system" else "Музыка")
        self.mode_toggled.emit(self._mode)

    def set_accent_color(self, accent_hex: str) -> None:
        self.slider.set_accent_color(accent_hex)

    def update_display(self, vol: int, muted: bool) -> None:
        eff = 0 if muted else max(0, min(100, int(vol)))
        if not self.slider.is_dragging():
            self.slider.set_value(eff)
        self.pct_lbl.setText(f"{eff}%")
        if muted or eff == 0:
            self.mute_btn.setIcon(create_svg_icon(SVG_VOLUME_MUTE, "#EF4444", "#F87171", 16))
        elif eff < 50:
            self.mute_btn.setIcon(create_svg_icon(SVG_VOLUME_LOW, "#A1A1AA", "#FFFFFF", 16))
        else:
            self.mute_btn.setIcon(create_svg_icon(SVG_VOLUME, "#A1A1AA", "#FFFFFF", 16))

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta != 0:
            self.wheel_step.emit(5 if delta > 0 else -5)
            event.accept()
            return
        super().wheelEvent(event)


class FloatingHudWidget(QWidget):
    """Dynamic Island HUD ("Капелька") с разворачивающимся мини-диспетчером по Right Alt."""

    command_submitted = Signal(str)
    mic_toggle_requested = Signal()
    expand_main_requested = Signal()
    hud_closed = Signal()
    position_changed = Signal(int, int)
    file_dropped = Signal(str)

    COMPACT_IDLE_SIZE = (220, 36)
    COMPACT_MUSIC_SIZE = (310, 42)
    EXPANDED_WIDTH = 420

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowTitle("NoiraLimai HUD")
        self.setAcceptDrops(True)
        self.setFixedWidth(self.COMPACT_IDLE_SIZE[0])

        self._drag_offset: Optional[QPoint] = None
        self._press_global_pos: Optional[QPoint] = None
        self._is_dragging = False
        self._drag_threshold = 4
        self._anchor_center_x: Optional[int] = None
        self._anchor_top_y: Optional[int] = None
        self._has_user_anchor = False
        self._auto_hide_ms = 7000
        self._stats_open = False
        self._sort_by = "ram"
        self._proc_cache: Dict[int, Any] = {}
        self._r_alt_was_down = False
        self._r_alt_raw_down = False
        self._raw_input_registered = False
        self._overdrive = False
        self._music_ctrl = None
        self._lyrics_engine = None
        self._owns_lyrics_engine = False
        self._active_lyrics_track_key = ""
        self._last_polled_player_pos = -1
        self._cover_accent_color: Optional[QColor] = None
        self._music_active = False
        self._music_playing = False
        self._audio_buf_out: Any = None
        self._fft_bands: List[float] = [0.18] * 7
        self._agc_state: Dict[str, float] = {"peak": 0.25, "ts": 0.0}
        self._fft_last_ts: float = 0.0
        self._morph_width_val = self.COMPACT_IDLE_SIZE[0]
        self._lyrics_card_anim: Optional[QPropertyAnimation] = None
        self._last_metrics: Dict[str, Any] = {
            "cpu": 0,
            "cpu_temp": 0,
            "ram": 0,
            "ram_used_gb": 0.0,
            "ram_total_gb": 0.0,
            "gpu": 0,
            "gpu_temp": 0,
            "gpu_mem_used_mb": 0,
            "gpu_mem_total_mb": 0,
            "gpu_name": "",
        }

        self._response_timer = QTimer(self)
        self._response_timer.setSingleShot(True)
        self._response_timer.timeout.connect(self.hide_response)

        self._drawer_refresh_timer = QTimer(self)
        self._drawer_refresh_timer.setInterval(1800)
        self._drawer_refresh_timer.timeout.connect(self.refresh_task_manager)

        self._karaoke_tick_timer = QTimer(self)
        self._karaoke_tick_timer.setInterval(85)
        self._karaoke_tick_timer.timeout.connect(self._on_hud_karaoke_tick)

        self._r_alt_poll_timer = QTimer(self)
        self._r_alt_poll_timer.setInterval(25)
        self._r_alt_poll_timer.timeout.connect(self._poll_right_alt_key)

        self._anim_60fps_timer = QTimer(self)
        self._anim_60fps_timer.setInterval(16)
        self._anim_60fps_timer.timeout.connect(self._on_60fps_tick)

        self._morph_group: Optional[QParallelAnimationGroup] = None
        self._width_anim: Optional[QPropertyAnimation] = None
        self._snap_anim: Optional[QPropertyAnimation] = None
        self._active_game_name: str = ""
        self._current_beat_level: float = 0.0
        self._build_ui()
        self._game_dot_lbl = QLabel("●", self)
        self._game_dot_lbl.setObjectName("HudGameModeDot")
        self._game_dot_lbl.setFixedSize(12, 12)
        self._game_dot_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._game_dot_lbl.setStyleSheet(
            "color: #A78BFA; font-size: 9px; background: transparent; border: none;"
        )
        self._game_dot_lbl.setVisible(False)
        self._unsub_game_events: List[Any] = []
        try:
            from core.event_bus import get_event_bus
            bus = get_event_bus()
            self._unsub_game_events.append(bus.subscribe("system.game_started", self._on_game_mode_started))
            self._unsub_game_events.append(bus.subscribe("system.game_stopped", self._on_game_mode_stopped))
        except Exception:
            pass

    def _on_game_mode_started(self, _ev: str, payload: Dict[str, Any]) -> None:
        proc = str((payload or {}).get("process") or "Игра").strip()
        self._active_game_name = proc
        if hasattr(self, "_game_dot_lbl"):
            self._game_dot_lbl.setToolTip(f"Игровой режим активен: {proc}")
            self._game_dot_lbl.move(max(4, self.width() - 16), 3)
            self._game_dot_lbl.raise_()
            self._game_dot_lbl.setVisible(True)

    def _on_game_mode_stopped(self, _ev: str, _payload: Dict[str, Any]) -> None:
        self._active_game_name = ""
        if hasattr(self, "_game_dot_lbl"):
            self._game_dot_lbl.setVisible(False)

    def get_beat_level(self) -> float:
        if not self._music_playing:
            return 0.0
        bars = getattr(self, "ms_bars", None)
        if bars is not None and getattr(bars, "_heights", None):
            try:
                hs = list(bars._heights)
                return max(0.0, min(1.0, sum(hs) / max(1, len(hs))))
            except Exception:
                pass
        return float(self._current_beat_level)

    def _snap_target_point(self, x: int, y: int, width: int, height: int, threshold: int = 36) -> Optional[QPoint]:
        screen = QGuiApplication.screenAt(QPoint(x + width // 2, y + height // 2)) or QGuiApplication.primaryScreen()
        if screen is None:
            return None
        geo = screen.availableGeometry()
        m = 8
        candidates = [
            QPoint(geo.center().x() - width // 2, geo.top() + m),           # top-center
            QPoint(geo.left() + m, geo.top() + m),                          # top-left
            QPoint(geo.right() - width - m, geo.top() + m),                 # top-right
            QPoint(geo.left() + m, geo.bottom() - height - m),              # bottom-left
            QPoint(geo.right() - width - m, geo.bottom() - height - m),     # bottom-right
        ]
        cur = QPoint(x, y)
        best: Optional[QPoint] = None
        best_dist = float(threshold) + 0.001
        for pt in candidates:
            d = math.hypot(pt.x() - cur.x(), pt.y() - cur.y())
            if d <= threshold and d < best_dist:
                best_dist = d
                best = pt
        return best

    @staticmethod
    def is_pos_on_any_screen(x: int, y: int) -> bool:
        try:
            screens = QGuiApplication.screens()
            if not screens:
                return True
            pt = QPoint(int(x) + 40, int(y) + 16)
            return any(s.availableGeometry().adjusted(-20, -20, 20, 20).contains(pt) for s in screens)
        except Exception:
            return True

    def _get_morph_width(self) -> int:
        return int(self._morph_width_val)

    def _set_morph_width(self, w: int) -> None:
        w_int = max(self.COMPACT_IDLE_SIZE[0], int(round(w)))
        self._morph_width_val = w_int
        self.setFixedWidth(w_int)
        if self.stats_drawer.isVisible():
            self.stats_drawer.setFixedWidth(w_int)
        self.adjustSize()
        self._position_around_anchor(target_width=w_int, clamp=True)

    morphWidth = Property(int, _get_morph_width, _set_morph_width)

    def _accent_color(self) -> str:
        return get_accent_palette(self._overdrive)["primary"]

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)
        root.setAlignment(Qt.AlignHCenter | Qt.AlignTop)

        # 1. Dynamic Island Capsule ("Капелька")
        accent = self._accent_color()
        self.island_pill = _DynamicIslandCapsule(accent_hex=accent, parent=self)
        self.island_pill.clicked.connect(self.toggle_stats_drawer)
        root.addWidget(self.island_pill, alignment=Qt.AlignHCenter)

        # 2. Expanded Card (Mini Task Manager + Command Bar + Music Strip) — hidden by default
        self.stats_drawer = QFrame(self)
        self.stats_drawer.setObjectName("HudStatsDrawer")
        self.stats_drawer.setFixedWidth(self.EXPANDED_WIDTH)
        self.stats_drawer.setVisible(False)
        self.stats_drawer.setStyleSheet("""
            #HudStatsDrawer {
                background-color: #000000;
                border: 1px solid #22222A;
                border-radius: 20px;
            }
        """)
        dr_lay = QVBoxLayout(self.stats_drawer)
        dr_lay.setContentsMargins(14, 12, 14, 12)
        dr_lay.setSpacing(10)

        # 2A. Active Music Mini-Player Strip (visible when music is active)
        self.music_strip = QFrame()
        self.music_strip.setObjectName("HudMusicStrip")
        self.music_strip.setVisible(False)
        self.music_strip.setStyleSheet(
            "#HudMusicStrip { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 10px; }"
        )
        ms_lay = QHBoxLayout(self.music_strip)
        ms_lay.setContentsMargins(10, 6, 10, 6)
        ms_lay.setSpacing(8)

        self.ms_cover_lbl = QLabel()
        self.ms_cover_lbl.setFixedSize(28, 28)
        self.ms_cover_lbl.setPixmap(_make_rounded_thumb(None, 28, 6, accent))
        ms_lay.addWidget(self.ms_cover_lbl)

        ms_txt = QVBoxLayout()
        ms_txt.setSpacing(0)
        self.ms_title_lbl = QLabel("NoiraMusic")
        self.ms_title_lbl.setMinimumWidth(10)
        self.ms_title_lbl.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 600; background: transparent;")
        self.ms_artist_lbl = QLabel("Моя волна")
        self.ms_artist_lbl.setMinimumWidth(10)
        self.ms_artist_lbl.setStyleSheet("color: #A1A1AA; font-size: 10px; background: transparent;")
        ms_txt.addWidget(self.ms_title_lbl)
        ms_txt.addWidget(self.ms_artist_lbl)
        ms_lay.addLayout(ms_txt, 1)

        self.ms_bars = BeatBarsWidget(num_bars=7, accent_hex=accent, parent=self.music_strip)
        ms_lay.addWidget(self.ms_bars)

        btn_ghost = (
            "QPushButton { background: transparent; border: none; border-radius: 6px; padding: 2px; }"
            "QPushButton:hover { background: #121217; }"
        )
        self.ms_prev_btn = QPushButton()
        self.ms_prev_btn.setFixedSize(24, 24)
        self.ms_prev_btn.setIcon(create_svg_icon(SVG_SKIP_BACK, "#A1A1AA", "#FFFFFF", 13))
        self.ms_prev_btn.setStyleSheet(btn_ghost)
        self.ms_prev_btn.setCursor(Qt.PointingHandCursor)
        self.ms_prev_btn.clicked.connect(lambda: self._call_music("prev_track"))
        ms_lay.addWidget(self.ms_prev_btn)

        self.ms_play_btn = QPushButton()
        self.ms_play_btn.setFixedSize(26, 26)
        self.ms_play_btn.setIcon(create_svg_icon(SVG_PLAY, "#F4F4F5", "#FFFFFF", 13))
        self.ms_play_btn.setStyleSheet(btn_ghost)
        self.ms_play_btn.setCursor(Qt.PointingHandCursor)
        self.ms_play_btn.clicked.connect(lambda: self._call_music("toggle_play_pause"))
        ms_lay.addWidget(self.ms_play_btn)

        self.ms_next_btn = QPushButton()
        self.ms_next_btn.setFixedSize(24, 24)
        self.ms_next_btn.setIcon(create_svg_icon(SVG_SKIP_FORWARD, "#A1A1AA", "#FFFFFF", 13))
        self.ms_next_btn.setStyleSheet(btn_ghost)
        self.ms_next_btn.setCursor(Qt.PointingHandCursor)
        self.ms_next_btn.clicked.connect(lambda: self._call_music("next_track"))
        ms_lay.addWidget(self.ms_next_btn)

        dr_lay.addWidget(self.music_strip)

        # 2A-bis. Live Karaoke Lyrics Card (68px height, visible only while music is playing)
        self.hud_lyrics_card = QFrame()
        self.hud_lyrics_card.setObjectName("HudKaraokeCard")
        self.hud_lyrics_card.setMinimumHeight(0)
        self.hud_lyrics_card.setMaximumHeight(0)
        self.hud_lyrics_card.setVisible(False)
        self.hud_lyrics_card.setStyleSheet(
            "#HudKaraokeCard { background-color: #08080A; border: 1px solid #18181D; border-radius: 10px; }"
        )
        hl_lay = QVBoxLayout(self.hud_lyrics_card)
        hl_lay.setContentsMargins(2, 4, 2, 4)
        hl_lay.setSpacing(0)
        self.hud_lyrics_canvas = _HudKaraokeCanvas(accent_hex=accent, parent=self.hud_lyrics_card)
        self.hud_lyrics_canvas.setObjectName("HudKaraokeCanvas")
        hl_lay.addWidget(self.hud_lyrics_canvas)
        dr_lay.addWidget(self.hud_lyrics_card)

        # 2B. Top Quick-Command & Controls Bar
        cmd_row = QHBoxLayout()
        cmd_row.setSpacing(6)

        self.engine_badge = QLabel("Limai")
        self.engine_badge.setObjectName("HudEngineBadge")
        self.engine_badge.setStyleSheet(
            "background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 6px; "
            "padding: 3px 7px; color: #A1A1AA; font-size: 10px; font-weight: 600;"
        )
        cmd_row.addWidget(self.engine_badge)

        self.cmd_input = QLineEdit()
        self.cmd_input.setObjectName("HudCommandInput")
        self.cmd_input.setMinimumWidth(24)
        self.cmd_input.setPlaceholderText("Команда ассистенту…")
        self.cmd_input.setStyleSheet(f"""
            #HudCommandInput {{
                background-color: #08080A;
                border: 1px solid #18181D;
                border-radius: 8px;
                padding: 4px 10px;
                min-height: 24px;
                color: #F4F4F5;
                font-size: 11px;
            }}
            #HudCommandInput:focus {{ border: 1px solid {accent}; }}
        """)
        self.cmd_input.returnPressed.connect(self._on_submit_pressed)
        self.cmd_input.installEventFilter(self)
        cmd_row.addWidget(self.cmd_input, 1)

        self.mic_btn = QPushButton()
        self.mic_btn.setObjectName("HudMicButton")
        self.mic_btn.setFixedSize(26, 26)
        self.mic_btn.setIcon(create_svg_icon(SVG_MIC, "#A1A1AA", "#FFFFFF", 13))
        self.mic_btn.setIconSize(QSize(13, 13))
        self.mic_btn.setCursor(Qt.PointingHandCursor)
        self.mic_btn.setToolTip("Голосовой ввод")
        self.mic_btn.setStyleSheet(
            "#HudMicButton { background: #0B0B0E; border: 1px solid #18181D; border-radius: 7px; }"
            "#HudMicButton:hover { border-color: #272730; background: #121217; }"
        )
        self.mic_btn.clicked.connect(self.mic_toggle_requested.emit)
        cmd_row.addWidget(self.mic_btn)

        self.expand_main_btn = QPushButton()
        self.expand_main_btn.setFixedSize(26, 26)
        self.expand_main_btn.setIcon(create_svg_icon(SVG_MONITOR, "#A1A1AA", "#FFFFFF", 13))
        self.expand_main_btn.setIconSize(QSize(13, 13))
        self.expand_main_btn.setCursor(Qt.PointingHandCursor)
        self.expand_main_btn.setToolTip("Развернуть NoiraLimai")
        self.expand_main_btn.setStyleSheet(
            "QPushButton { background: #0B0B0E; border: 1px solid #18181D; border-radius: 7px; }"
            "QPushButton:hover { border-color: #272730; background: #121217; }"
        )
        self.expand_main_btn.clicked.connect(self.expand_main_requested.emit)
        cmd_row.addWidget(self.expand_main_btn)

        self.close_btn = QPushButton()
        self.close_btn.setObjectName("HudCloseButton")
        self.close_btn.setFixedSize(26, 26)
        self.close_btn.setIcon(create_svg_icon(SVG_X, "#A1A1AA", "#EF4444", 13))
        self.close_btn.setIconSize(QSize(13, 13))
        self.close_btn.setCursor(Qt.PointingHandCursor)
        self.close_btn.setToolTip("Скрыть HUD (Ctrl+Alt+H)")
        self.close_btn.setStyleSheet(
            "#HudCloseButton { background: #0B0B0E; border: 1px solid #18181D; border-radius: 7px; }"
            "#HudCloseButton:hover { border-color: rgba(239,68,68,0.4); background: rgba(239,68,68,0.12); }"
        )
        self.close_btn.clicked.connect(self._on_close_clicked)
        cmd_row.addWidget(self.close_btn)
        dr_lay.addLayout(cmd_row)

        # 2C. 3-Column Hardware Telemetry Grid (#0B0B0E blocks, 1px solid #18181D, 3px bars)
        hw_grid = QHBoxLayout()
        hw_grid.setSpacing(8)
        self.cpu_stat_lbl, self.cpu_sub_lbl, self.cpu_stat_bar = self._create_hw_card(hw_grid, "CPU", accent)
        self.ram_stat_lbl, self.ram_sub_lbl, self.ram_stat_bar = self._create_hw_card(hw_grid, "RAM", accent)
        self.gpu_stat_lbl, self.gpu_sub_lbl, self.gpu_stat_bar = self._create_hw_card(hw_grid, "GPU", accent)
        dr_lay.addLayout(hw_grid)

        # 2C-2. Full-width Compact Audio Capsule (36px height, 8px vertical margins)
        self.hud_audio_capsule = _HudAudioCapsule(accent_hex=accent, parent=self.stats_drawer)
        self.hud_audio_capsule.mute_clicked.connect(self._on_hud_audio_mute_clicked)
        self.hud_audio_capsule.volume_changed.connect(self._on_hud_audio_volume_changed)
        self.hud_audio_capsule.mode_toggled.connect(lambda _m: self._sync_hud_audio_ui())
        self.hud_audio_capsule.wheel_step.connect(self._on_hud_audio_wheel_step)
        dr_lay.addSpacing(2)
        dr_lay.addWidget(self.hud_audio_capsule)
        dr_lay.addSpacing(2)

        # 2D. Top Processes Mini-Table Header + Sort Toggle
        proc_hdr = QHBoxLayout()
        proc_hdr.setSpacing(6)
        p_title = QLabel("PROCESS")
        p_title.setStyleSheet(
            "color: #52525B; font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 700; background: transparent;"
        )
        p_cols = QLabel("CPU · RAM")
        p_cols.setStyleSheet(
            "color: #52525B; font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 700; background: transparent;"
        )
        self.sort_btn = QPushButton("Сорт: RAM")
        self.sort_btn.setObjectName("HudSortBtn")
        self.sort_btn.setCursor(Qt.PointingHandCursor)
        self.sort_btn.setStyleSheet("""
            #HudSortBtn {
                background: #0B0B0E;
                border: 1px solid #18181D;
                border-radius: 6px;
                padding: 2px 8px;
                color: #A1A1AA;
                font-size: 10px;
                font-weight: 600;
            }
            #HudSortBtn:hover { border-color: #272730; color: #F4F4F5; }
        """)
        self.sort_btn.clicked.connect(self._toggle_process_sort)
        proc_hdr.addWidget(p_title)
        proc_hdr.addStretch()
        proc_hdr.addWidget(p_cols)
        proc_hdr.addWidget(self.sort_btn)
        dr_lay.addLayout(proc_hdr)

        # Top 6 Process Rows (28px height, hover #121217, monochrome X kill)
        self._proc_rows: List[Dict[str, Any]] = []
        proc_table = QFrame()
        proc_table.setStyleSheet("QFrame { background: #0B0B0E; border: 1px solid #18181D; border-radius: 10px; }")
        pt_lay = QVBoxLayout(proc_table)
        pt_lay.setContentsMargins(6, 4, 6, 4)
        pt_lay.setSpacing(1)

        for idx in range(6):
            row_w = QFrame()
            row_w.setFixedHeight(28)
            row_w.setStyleSheet(
                "QFrame { background: transparent; border: none; border-radius: 6px; }"
                "QFrame:hover { background: #121217; }"
            )
            rw_lay = QHBoxLayout(row_w)
            rw_lay.setContentsMargins(6, 0, 4, 0)
            rw_lay.setSpacing(6)

            name_lbl = QLabel("—")
            name_lbl.setMinimumWidth(16)
            name_lbl.setStyleSheet("color: #E4E4E7; font-size: 11px; font-weight: 500; background: transparent;")
            val_lbl = QLabel("0% · 0 МБ")
            val_lbl.setStyleSheet(
                "color: #71717A; font-family: 'JetBrains Mono', monospace; font-size: 10px; background: transparent;"
            )
            kill_btn = QPushButton()
            kill_btn.setFixedSize(20, 20)
            kill_btn.setIcon(create_svg_icon(SVG_X, "#52525B", "#EF4444", 11))
            kill_btn.setIconSize(QSize(11, 11))
            kill_btn.setCursor(Qt.PointingHandCursor)
            kill_btn.setToolTip("Завершить процесс")
            kill_btn.setStyleSheet("""
                QPushButton { background: transparent; border: none; border-radius: 5px; }
                QPushButton:hover { background: rgba(239, 68, 68, 0.16); }
                QPushButton:disabled { opacity: 0.25; }
            """)
            kill_btn.clicked.connect(lambda _c=False, i=idx: self._kill_process_row(i))

            rw_lay.addWidget(name_lbl, 1)
            rw_lay.addWidget(val_lbl)
            rw_lay.addWidget(kill_btn)
            pt_lay.addWidget(row_w)
            self._proc_rows.append({"row": row_w, "name": name_lbl, "val": val_lbl, "kill": kill_btn, "pid": None})

        dr_lay.addWidget(proc_table)

        self.proc_status_lbl = QLabel("")
        self.proc_status_lbl.setStyleSheet("color: #F59E0B; font-size: 10px; background: transparent;")
        self.proc_status_lbl.setVisible(False)
        dr_lay.addWidget(self.proc_status_lbl)

        root.addWidget(self.stats_drawer, alignment=Qt.AlignHCenter)

        # 3. Всплывающий ответ ассистента под HUD
        self.response_frame = QFrame(self)
        self.response_frame.setObjectName("HudResponseFrame")
        self.response_frame.setFixedWidth(360)
        self.response_frame.setVisible(False)
        self.response_frame.setStyleSheet("""
            #HudResponseFrame {
                background-color: #050507;
                border: 1px solid #22222A;
                border-radius: 14px;
            }
        """)
        resp_lay = QVBoxLayout(self.response_frame)
        resp_lay.setContentsMargins(12, 9, 12, 10)
        resp_lay.setSpacing(6)

        resp_hdr = QHBoxLayout()
        resp_hdr.setSpacing(6)
        self.resp_title_lbl = QLabel("Ответ Ноиры")
        self.resp_title_lbl.setStyleSheet(
            f"color: {accent}; font-size: 11px; font-weight: 600; background: transparent;"
        )
        self.open_chat_btn = QPushButton("В чат")
        self.open_chat_btn.setObjectName("HudOpenChatBtn")
        self.open_chat_btn.setCursor(Qt.PointingHandCursor)
        self.open_chat_btn.setStyleSheet("""
            #HudOpenChatBtn {
                background-color: #121217;
                border: 1px solid #272730;
                border-radius: 6px;
                padding: 2px 8px;
                color: #F4F4F5;
                font-size: 10px;
                font-weight: 600;
            }
            #HudOpenChatBtn:hover { border-color: #8B5CF6; }
        """)
        self.open_chat_btn.setVisible(False)
        self.open_chat_btn.clicked.connect(self._on_open_chat_clicked)

        self.resp_close_btn = QPushButton()
        self.resp_close_btn.setFixedSize(18, 18)
        self.resp_close_btn.setIcon(create_svg_icon(SVG_X, "#71717A", "#F4F4F5", 11))
        self.resp_close_btn.setCursor(Qt.PointingHandCursor)
        self.resp_close_btn.setStyleSheet("QPushButton { background: transparent; border: none; }")
        self.resp_close_btn.clicked.connect(self.hide_response)

        resp_hdr.addWidget(self.resp_title_lbl)
        resp_hdr.addStretch()
        resp_hdr.addWidget(self.open_chat_btn)
        resp_hdr.addWidget(self.resp_close_btn)
        resp_lay.addLayout(resp_hdr)

        self.resp_body_lbl = QLabel("")
        self.resp_body_lbl.setObjectName("HudResponseBody")
        self.resp_body_lbl.setWordWrap(True)
        self.resp_body_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.resp_body_lbl.setStyleSheet("color: #F4F4F5; font-size: 11px; line-height: 1.35; background: transparent;")
        resp_lay.addWidget(self.resp_body_lbl)

        root.addWidget(self.response_frame, alignment=Qt.AlignHCenter)
        self.adjustSize()

    def _create_hw_card(self, parent_layout: QHBoxLayout, label: str, accent_hex: str):
        card = QFrame()
        card.setMinimumWidth(0)
        card.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        card.setStyleSheet("QFrame { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 10px; }")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(3)

        name_lbl = QLabel(label)
        name_lbl.setMinimumWidth(0)
        name_lbl.setStyleSheet(
            "color: #71717A; font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 700; background: transparent; border: none;"
        )
        val_lbl = QLabel("--%")
        val_lbl.setMinimumWidth(0)
        val_lbl.setStyleSheet(
            "color: #F4F4F5; font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 600; background: transparent; border: none;"
        )
        sub_lbl = QLabel("")
        sub_lbl.setMinimumWidth(0)
        sub_lbl.setStyleSheet(
            "color: #A1A1AA; font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 500; background: transparent; border: none;"
        )
        lay.addWidget(name_lbl)
        lay.addWidget(val_lbl)
        lay.addWidget(sub_lbl)
        lay.addStretch(1)

        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setTextVisible(False)
        bar.setFixedHeight(3)
        bar.setStyleSheet(f"""
            QProgressBar {{ background-color: #18181D; border: none; border-radius: 1px; }}
            QProgressBar::chunk {{ background-color: {accent_hex}; border-radius: 1px; }}
        """)
        lay.addWidget(bar)
        parent_layout.addWidget(card, 1)
        return val_lbl, sub_lbl, bar

    # ------------------------------------------------------------------
    # Dynamic Island Music Sync & 60 FPS Visualizer
    # ------------------------------------------------------------------

    def set_focus_timer(self, rem_sec: int, total_sec: int, running: bool) -> None:
        if hasattr(self, "island_pill"):
            self.island_pill.set_focus_timer(rem_sec, total_sec, running)

    def set_overdrive_mode(self, enabled: bool) -> None:
        self._overdrive = bool(enabled)
        accent = self._accent_color()
        self.island_pill.set_accent_color(accent)
        self.ms_bars.set_accent_color(accent)
        if self._cover_accent_color is None:
            self.hud_lyrics_canvas.set_accent_color(accent)
        if hasattr(self, "hud_audio_capsule"):
            self.hud_audio_capsule.set_accent_color(accent)
        for bar in (self.cpu_stat_bar, self.ram_stat_bar, self.gpu_stat_bar):
            bar.setStyleSheet(f"""
                QProgressBar {{ background-color: #18181D; border: none; border-radius: 1px; }}
                QProgressBar::chunk {{ background-color: {accent}; border-radius: 1px; }}
            """)
        self.resp_title_lbl.setStyleSheet(f"color: {accent}; font-size: 11px; font-weight: 600; background: transparent;")

    def bind_lyrics_engine(self, engine: Any) -> None:
        if engine is None or self._lyrics_engine is engine:
            return
        if self._lyrics_engine is not None:
            for sig_name, slot in (
                ("lyrics_ready", self._on_hud_lyrics_ready),
                ("lyrics_status", self._on_hud_lyrics_status),
                ("lyrics_failed", self._on_hud_lyrics_failed),
            ):
                sig = getattr(self._lyrics_engine, sig_name, None)
                if sig is not None:
                    try:
                        sig.disconnect(slot)
                    except Exception:
                        pass
        self._lyrics_engine = engine
        self._owns_lyrics_engine = False
        for sig_name, slot in (
            ("lyrics_ready", self._on_hud_lyrics_ready),
            ("lyrics_status", self._on_hud_lyrics_status),
            ("lyrics_failed", self._on_hud_lyrics_failed),
        ):
            sig = getattr(engine, sig_name, None)
            if sig is not None:
                try:
                    sig.connect(slot)
                except Exception:
                    pass

    def _ensure_lyrics_engine(self) -> Any:
        if self._lyrics_engine is not None:
            return self._lyrics_engine
        if LyricsEngine is None:
            return None
        ym = getattr(self._music_ctrl, "ym_service", None) if self._music_ctrl is not None else None
        eng = LyricsEngine(ym_service=ym, parent=self)
        self.bind_lyrics_engine(eng)
        self._owns_lyrics_engine = True
        return self._lyrics_engine

    def bind_music_controller(self, ctrl: Any) -> None:
        if ctrl is None or self._music_ctrl is ctrl:
            return
        self._music_ctrl = ctrl
        for sig_name, slot in (
            ("playback_status_changed", self._on_music_status),
            ("current_track_meta_changed", self._on_music_track_changed),
            ("position_changed", self._on_music_position_changed),
            ("volume_mute_changed", self._on_music_volume_mute_changed),
        ):
            sig = getattr(ctrl, sig_name, None)
            if sig is not None:
                try:
                    sig.connect(slot)
                except Exception:
                    pass
        ym = getattr(ctrl, "ym_service", None)
        if ym is not None:
            if self._lyrics_engine is not None and hasattr(self._lyrics_engine, "set_ym_service"):
                try:
                    self._lyrics_engine.set_ym_service(ym)
                except Exception:
                    pass
            if hasattr(ym, "cover_ready"):
                try:
                    ym.cover_ready.connect(self._on_music_cover_ready)
                except Exception:
                    pass
        self._attach_audio_buffer_output(ctrl)

        # Синхронизируем уже играющий/загруженный трек, если HUD открыли после запуска музыки
        try:
            cur_meta = ctrl.current_track_meta() if hasattr(ctrl, "current_track_meta") else None
            cur_status = getattr(ctrl, "playback_status", "idle")
            if cur_meta is not None or str(cur_status).lower() in ("playing", "paused", "loading"):
                if cur_meta is not None:
                    self._on_music_track_changed(cur_meta)
                self._on_music_status(str(cur_status))
                if cur_meta is not None and getattr(cur_meta, "cover_url", "") and ym is not None and hasattr(ym, "fetch_cover_async"):
                    ym.fetch_cover_async(cur_meta.cover_url, size="200x200")
        except Exception:
            pass

    def _attach_audio_buffer_output(self, ctrl: Any) -> None:
        try:
            from PySide6.QtMultimedia import QAudioBufferOutput

            if self._audio_buf_out is None:
                self._audio_buf_out = QAudioBufferOutput(self)
                self._audio_buf_out.audioBufferReceived.connect(self._on_audio_buffer_received)
            if not hasattr(self, "_audio_buf_out_b") or self._audio_buf_out_b is None:
                self._audio_buf_out_b = QAudioBufferOutput(self)
                self._audio_buf_out_b.audioBufferReceived.connect(self._on_audio_buffer_received)

            deck_a = getattr(ctrl, "_deck_a", None)
            deck_b = getattr(ctrl, "_deck_b", None)
            cur_pl = getattr(ctrl, "_player", None)
            if deck_a is not None and hasattr(deck_a, "setAudioBufferOutput"):
                deck_a.setAudioBufferOutput(self._audio_buf_out)
            if deck_b is not None and hasattr(deck_b, "setAudioBufferOutput"):
                deck_b.setAudioBufferOutput(self._audio_buf_out_b)
            if cur_pl is not None and cur_pl not in (deck_a, deck_b) and hasattr(cur_pl, "setAudioBufferOutput"):
                cur_pl.setAudioBufferOutput(self._audio_buf_out)
        except Exception:
            pass

    def _on_audio_buffer_received(self, audio_buf: Any) -> None:
        try:
            fmt = audio_buf.format()
            sr = int(fmt.sampleRate() or 44100)
            ch = max(1, int(fmt.channelCount() or 2))
            sfmt = fmt.sampleFormat()
            raw = bytes(audio_buf.constData() if hasattr(audio_buf, "constData") else audio_buf.data())
            if not raw:
                return
            import numpy as np

            fmt_name = getattr(sfmt, "name", str(sfmt))
            if "Float" in fmt_name:
                arr = np.frombuffer(raw, dtype=np.float32)
            elif "Int16" in fmt_name:
                arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            elif "Int32" in fmt_name:
                arr = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
            elif "UInt8" in fmt_name:
                arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
            else:
                return
            if ch > 1 and len(arr) >= ch:
                arr = arr[: (len(arr) // ch) * ch].reshape(-1, ch).mean(axis=1)
            if len(arr) >= 128:
                import time as _time
                self._fft_bands = compute_7band_fft(arr, sr, agc_state=self._agc_state)
                self._fft_last_ts = _time.monotonic()
        except Exception:
            pass

    def _call_music(self, method_name: str) -> None:
        ctrl = self._music_ctrl
        if ctrl is not None and hasattr(ctrl, method_name):
            try:
                getattr(ctrl, method_name)()
            except Exception:
                pass

    def _on_music_status(self, status: str) -> None:
        playing = str(status or "").lower() == "playing"
        self._music_playing = playing
        meta = self._music_ctrl.current_track_meta() if (self._music_ctrl and hasattr(self._music_ctrl, "current_track_meta")) else None
        self._music_active = playing or (meta is not None and str(status or "").lower() in ("paused", "loading"))
        self._sync_music_ui(meta)
        self._sync_hud_lyrics_visibility(animate=True)
        if self._stats_open and self._music_playing:
            self._request_hud_lyrics_if_needed(meta)
            if not self._karaoke_tick_timer.isActive():
                self._karaoke_tick_timer.start()
        else:
            self._karaoke_tick_timer.stop()

    def _on_music_track_changed(self, meta: Any) -> None:
        self._music_active = meta is not None
        new_key = self._hud_track_key(meta)
        if new_key != self._active_lyrics_track_key:
            self._active_lyrics_track_key = new_key
            self._last_polled_player_pos = -1
            self._cover_accent_color = None
            self.hud_lyrics_canvas.set_accent_color(self._accent_color())
            if meta is None:
                self.hud_lyrics_canvas.set_synced_lyrics([], empty_hint="")
            else:
                self.hud_lyrics_canvas.set_loading_status("Синхронизация текста…")
        self._sync_music_ui(meta)
        self._sync_hud_lyrics_visibility(animate=True)
        if self._stats_open and self._music_playing and meta is not None:
            self._request_hud_lyrics_if_needed(meta)

    def _on_music_position_changed(self, pos_ms: int, _dur_ms: int) -> None:
        if self._music_playing or self.hud_lyrics_card.isVisible():
            self.hud_lyrics_canvas.set_position_ms(pos_ms)

    def _on_hud_karaoke_tick(self) -> None:
        if not self._stats_open or not self._music_playing or not self.isVisible():
            self._karaoke_tick_timer.stop()
            return
        ctrl = self._music_ctrl
        if ctrl is None:
            return
        player = getattr(ctrl, "_player", None)
        if player is None or not hasattr(player, "position"):
            return
        try:
            pb_state = player.playbackState() if hasattr(player, "playbackState") else None
            if pb_state is not None and getattr(pb_state, "name", "") != "PlayingState":
                return
            pos = int(player.position())
        except Exception:
            return
        if pos <= 0 or pos == self._last_polled_player_pos:
            return
        self._last_polled_player_pos = pos
        offset_ms = 0
        if self._lyrics_engine is not None and hasattr(self._lyrics_engine, "get_track_offset_ms") and self._active_lyrics_track_key:
            try:
                offset_ms = int(self._lyrics_engine.get_track_offset_ms(self._active_lyrics_track_key) or 0)
            except Exception:
                offset_ms = 0
        self.hud_lyrics_canvas.set_position_ms(max(0, pos + offset_ms))

    def _hud_track_key(self, meta: Any) -> str:
        if meta is None:
            return ""
        tid = str(getattr(meta, "id", "") or "").strip()
        if tid:
            return tid
        return f"{getattr(meta, 'artist_str', '')}|{getattr(meta, 'title', '')}"

    def _request_hud_lyrics_if_needed(self, meta: Any = None) -> None:
        if meta is None and self._music_ctrl is not None and hasattr(self._music_ctrl, "current_track_meta"):
            meta = self._music_ctrl.current_track_meta()
        if meta is None:
            return
        tkey = self._hud_track_key(meta)
        if tkey and tkey == self._active_lyrics_track_key and self.hud_lyrics_canvas._lines:
            return
        self._active_lyrics_track_key = tkey
        eng = self._ensure_lyrics_engine()
        if eng is None:
            return
        ym = getattr(self._music_ctrl, "ym_service", None) if self._music_ctrl is not None else None
        if ym is not None and hasattr(eng, "set_ym_service"):
            eng.set_ym_service(ym)
        artist = getattr(meta, "artist_str", "") or ", ".join(getattr(meta, "artists", []) or [])
        audio_src = self._music_ctrl.current_audio_source() if (self._music_ctrl and hasattr(self._music_ctrl, "current_audio_source")) else ""
        self.hud_lyrics_canvas.set_loading_status("Поиск синхронизированного текста…")
        eng.request_lyrics(
            track_key=tkey,
            track_id=str(getattr(meta, "id", "") or ""),
            artist=str(artist),
            title=str(getattr(meta, "title", "") or ""),
            duration_ms=int(getattr(meta, "duration_ms", 0) or 0),
            source_type=str(getattr(meta, "source_type", "yandex") or "yandex"),
            audio_source=str(audio_src or ""),
            force_whisper=False,
        )

    def set_synced_lyrics(self, lines: List[Any], cover_accent: Optional[Any] = None) -> None:
        """Публичный метод установки строк караоке (для интеграции и тестов)."""
        if cover_accent is not None:
            self._cover_accent_color = QColor(cover_accent) if not isinstance(cover_accent, QColor) else QColor(cover_accent)
            self.hud_lyrics_canvas.set_accent_color(self._cover_accent_color)
        self.hud_lyrics_canvas.set_synced_lyrics(lines)

    def set_lyrics_position_ms(self, pos_ms: int, animate: bool = True) -> None:
        """Публичный метод обновления позиции караоке в HUD (мс)."""
        self.hud_lyrics_canvas.set_position_ms(pos_ms, animate=animate)

    def _on_hud_lyrics_ready(self, track_key: str, lines: list, _source_label: str, _raw_lrc: str) -> None:
        if self._active_lyrics_track_key and track_key != self._active_lyrics_track_key:
            return
        self.hud_lyrics_canvas.set_synced_lyrics(lines)
        ctrl = self._music_ctrl
        if ctrl is not None:
            player = getattr(ctrl, "_player", None)
            if player is not None and hasattr(player, "position"):
                try:
                    self.hud_lyrics_canvas.set_position_ms(int(player.position()), animate=False)
                except Exception:
                    pass

    def _on_hud_lyrics_status(self, track_key: str, msg: str) -> None:
        if self._active_lyrics_track_key and track_key != self._active_lyrics_track_key:
            return
        self.hud_lyrics_canvas.set_loading_status(msg)

    def _on_hud_lyrics_failed(self, track_key: str, reason: str) -> None:
        if self._active_lyrics_track_key and track_key != self._active_lyrics_track_key:
            return
        self.hud_lyrics_canvas.set_synced_lyrics([], empty_hint=reason or "Текст не найден")

    def _sync_hud_lyrics_visibility(self, animate: bool = True) -> None:
        want = bool(self._music_playing)
        is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        if self._lyrics_card_anim is not None:
            try:
                self._lyrics_card_anim.stop()
            except Exception:
                pass
            self._lyrics_card_anim = None

        if not animate or is_offscreen or not self._stats_open:
            self.hud_lyrics_card.setMinimumHeight(68 if want else 0)
            self.hud_lyrics_card.setMaximumHeight(68 if want else 0)
            self.hud_lyrics_card.setVisible(want)
            if self._stats_open:
                self.adjustSize()
                self._position_around_anchor(target_width=self.width(), clamp=True)
            return

        cur_h = self.hud_lyrics_card.height() if self.hud_lyrics_card.isVisible() else 0
        target_h = 68 if want else 0
        self.hud_lyrics_card.setMinimumHeight(0)
        if want:
            self.hud_lyrics_card.setVisible(True)
        if cur_h == target_h:
            self.hud_lyrics_card.setMinimumHeight(68 if want else 0)
            self.hud_lyrics_card.setVisible(want)
            return

        anim = QPropertyAnimation(self.hud_lyrics_card, b"maximumHeight", self)
        anim.setDuration(220 if want else 200)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(cur_h)
        anim.setEndValue(target_h)
        anim.valueChanged.connect(lambda _v: self.adjustSize())

        def _done() -> None:
            if self._music_playing:
                self.hud_lyrics_card.setMinimumHeight(68)
                self.hud_lyrics_card.setMaximumHeight(68)
            else:
                self.hud_lyrics_card.setMinimumHeight(0)
                self.hud_lyrics_card.setMaximumHeight(0)
                self.hud_lyrics_card.setVisible(False)
            self.adjustSize()
            self._position_around_anchor(target_width=self.width(), clamp=True)

        anim.finished.connect(_done)
        self._lyrics_card_anim = anim
        anim.start()

    def _on_music_cover_ready(self, cover_url: str, image_bytes: bytes) -> None:
        meta = self._music_ctrl.current_track_meta() if (self._music_ctrl and hasattr(self._music_ctrl, "current_track_meta")) else None
        if meta is not None and getattr(meta, "cover_url", "") == cover_url and image_bytes:
            pm = QPixmap()
            pm.loadFromData(image_bytes)
            if not pm.isNull():
                try:
                    from noira_music_widgets import extract_cover_palette
                    primary, _secondary, _mono = extract_cover_palette(pm)
                    self._cover_accent_color = primary
                    self.hud_lyrics_canvas.set_accent_color(primary)
                except Exception:
                    pass
                self.ms_cover_lbl.setPixmap(_make_rounded_thumb(pm, 28, 6, self._accent_color()))
                self.island_pill.set_music_state(
                    self._music_active,
                    self._music_playing,
                    getattr(meta, "title", ""),
                    getattr(meta, "artist_str", ""),
                    pm,
                )

    def _sync_music_ui(self, meta: Any = None) -> None:
        title = getattr(meta, "title", "") if meta is not None else ""
        artist = getattr(meta, "artist_str", "") if meta is not None else ""
        self.island_pill.set_music_state(self._music_active, self._music_playing, title, artist)
        self.music_strip.setVisible(self._music_active)
        if meta is not None:
            self.ms_title_lbl.setText(title or "NoiraMusic")
            self.ms_artist_lbl.setText(artist or "Моя волна")
        self.ms_play_btn.setIcon(
            create_svg_icon(SVG_PAUSE if self._music_playing else SVG_PLAY, "#F4F4F5", "#FFFFFF", 13)
        )
        if not self._stats_open and not self.response_frame.isVisible():
            target_sz = self.COMPACT_MUSIC_SIZE if self._music_active else self.COMPACT_IDLE_SIZE
            self._animate_compact_capsule(*target_sz)

    def _animate_compact_capsule(self, target_w: int, target_h: int) -> None:
        if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            self.island_pill.setFixedSize(target_w, target_h)
            self._morph_width_val = target_w
            self.setFixedWidth(target_w)
            self.adjustSize()
            self._position_around_anchor(target_width=target_w, clamp=True)
            return
        self.island_pill.setFixedHeight(target_h)
        if self.island_pill.width() == target_w and self.width() == target_w:
            self._position_around_anchor(target_width=target_w, clamp=True)
            return
        if self._width_anim is not None:
            try:
                self._width_anim.stop()
            except Exception:
                pass
        anim = QPropertyAnimation(self.island_pill, b"minimumWidth", self)
        anim.setDuration(200)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(self.island_pill.width())
        anim.setEndValue(target_w)

        def _on_val(v) -> None:
            wi = int(v)
            self.island_pill.setMaximumWidth(wi)
            self._morph_width_val = wi
            self.setFixedWidth(wi)
            self.adjustSize()
            self._position_around_anchor(target_width=wi, clamp=True)

        anim.valueChanged.connect(_on_val)
        self._width_anim = anim
        anim.start()

    def _read_audio_peak(self) -> float:
        if os.name != "nt" or not self._music_playing:
            return 0.0
        try:
            from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
            from comtypes import CLSCTX_ALL
            speakers = AudioUtilities.GetSpeakers()
            dev = getattr(speakers, "_dev", speakers)
            iface = dev.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None)
            meter = iface.QueryInterface(IAudioMeterInformation)
            return float(meter.GetPeakValue() or 0.0)
        except Exception:
            return 0.0

    def _on_60fps_tick(self) -> None:
        import time as _time
        peak = self._read_audio_peak() if self._music_playing else 0.0
        use_fft = self._music_playing and ((_time.monotonic() - self._fft_last_ts) < 0.85)
        bands = self._fft_bands if use_fft else None
        self.island_pill.tick_animation(peak, bands=bands)
        if self._stats_open and self.music_strip.isVisible():
            self.ms_bars.step(self._music_playing, peak, bands=bands)

    # ------------------------------------------------------------------
    # Visibility, Raw Input (Right Alt) & Native Hook
    # ------------------------------------------------------------------

    def _apply_noactivate_exstyle(self, enable: bool = True) -> None:
        if os.name != "nt":
            return
        try:
            import ctypes
            hwnd = int(self.winId())
            if not hwnd:
                return
            GWL_EXSTYLE = -20
            WS_EX_NOACTIVATE = 0x08000000
            u32 = ctypes.windll.user32
            cur_style = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            new_style = (cur_style | WS_EX_NOACTIVATE) if enable else (cur_style & ~WS_EX_NOACTIVATE)
            if new_style != cur_style:
                u32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
        except Exception:
            pass

    def eventFilter(self, watched, event) -> bool:
        if watched is getattr(self, "cmd_input", None):
            from PySide6.QtCore import QEvent

            if event.type() == QEvent.Type.MouseButtonPress or event.type() == QEvent.Type.FocusIn:
                self._apply_noactivate_exstyle(False)
            elif event.type() == QEvent.Type.FocusOut:
                self._apply_noactivate_exstyle(True)
        return super().eventFilter(watched, event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_noactivate_exstyle(True)
        self._anim_60fps_timer.start()
        if os.name == "nt" and not os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen":
            self._r_alt_was_down = False
            self._r_alt_raw_down = False
            if not self._register_raw_input():
                self._r_alt_poll_timer.start()

    def hideEvent(self, event) -> None:
        self._anim_60fps_timer.stop()
        self._karaoke_tick_timer.stop()
        self._r_alt_poll_timer.stop()
        self._unregister_raw_input()
        self._drawer_refresh_timer.stop()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:
        self._karaoke_tick_timer.stop()
        if self._owns_lyrics_engine and self._lyrics_engine is not None and hasattr(self._lyrics_engine, "shutdown"):
            try:
                self._lyrics_engine.shutdown()
            except Exception:
                pass
        super().closeEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape and self._stats_open:
            self.set_stats_open(False)
            event.accept()
            return
        super().keyPressEvent(event)

    def dragEnterEvent(self, event) -> None:
        md = event.mimeData()
        if md is not None and md.hasUrls():
            for u in md.urls():
                if u.isLocalFile():
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event) -> None:
        md = event.mimeData()
        if md is None or not md.hasUrls():
            return
        sent_any = False
        for u in md.urls():
            if u.isLocalFile():
                fp = u.toLocalFile()
                if fp:
                    self.file_dropped.emit(fp)
                    sent_any = True
        if sent_any:
            event.acceptProposedAction()

    def show_quiet_notification(self, title: str, message: str, severity: str = "info", open_folder: str = "") -> None:
        """Display a calm, non-intrusive status hint in the compact HUD pill."""
        text = f"{title}: {message}" if message else str(title)
        try:
            self.show_notification(text, duration_ms=4200)
        except Exception:
            try:
                if hasattr(self, "_toast_lbl") and self._toast_lbl is not None:
                    self._toast_lbl.setText(text)
            except Exception:
                pass

    def _register_raw_input(self) -> bool:
        if os.name != "nt" or self._raw_input_registered:
            return self._raw_input_registered
        try:
            import ctypes
            import ctypes.wintypes as wt

            class _RAWINPUTDEVICE(ctypes.Structure):
                _fields_ = [
                    ("usUsagePage", ctypes.c_ushort),
                    ("usUsage", ctypes.c_ushort),
                    ("dwFlags", ctypes.c_uint32),
                    ("hwndTarget", wt.HWND),
                ]

            hwnd = int(self.winId())
            if not hwnd:
                return False
            rid = _RAWINPUTDEVICE(0x01, 0x06, 0x00000100, hwnd)
            ok = bool(ctypes.windll.user32.RegisterRawInputDevices(ctypes.byref(rid), 1, ctypes.sizeof(rid)))
            self._raw_input_registered = ok
            return ok
        except Exception:
            return False

    def _unregister_raw_input(self) -> None:
        if os.name != "nt" or not self._raw_input_registered:
            return
        try:
            import ctypes
            import ctypes.wintypes as wt

            class _RAWINPUTDEVICE(ctypes.Structure):
                _fields_ = [
                    ("usUsagePage", ctypes.c_ushort),
                    ("usUsage", ctypes.c_ushort),
                    ("dwFlags", ctypes.c_uint32),
                    ("hwndTarget", wt.HWND),
                ]

            rid = _RAWINPUTDEVICE(0x01, 0x06, 0x00000001, None)
            ctypes.windll.user32.RegisterRawInputDevices(ctypes.byref(rid), 1, ctypes.sizeof(rid))
        except Exception:
            pass
        self._raw_input_registered = False

    def nativeEvent(self, eventType, message):
        if (
            os.name == "nt"
            and self.isVisible()
            and eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG")
        ):
            try:
                import ctypes
                import ctypes.wintypes as wt

                msg = wt.MSG.from_address(int(message))
                # WM_MOUSEACTIVATE (0x0021): никогда не активируем HUD при кликах (Play/Pause/Next/Prev/Drag),
                # кроме прямого клика в поле ввода команды (cmd_input)
                if msg.message == 0x0021:
                    cmd = getattr(self, "cmd_input", None)
                    over_cmd = False
                    if cmd is not None and cmd.isVisible():
                        try:
                            local_pt = cmd.mapFromGlobal(QCursor.pos())
                            over_cmd = cmd.rect().contains(local_pt)
                        except Exception:
                            over_cmd = False
                    if not over_cmd:
                        self._apply_noactivate_exstyle(True)
                        return True, 3  # MA_NOACTIVATE
                if msg.message == 0x00FF and self._raw_input_registered:
                    class _RAWINPUTHEADER(ctypes.Structure):
                        _fields_ = [
                            ("dwType", ctypes.c_uint32),
                            ("dwSize", ctypes.c_uint32),
                            ("hDevice", wt.HANDLE),
                            ("wParam", wt.WPARAM),
                        ]

                    class _RAWKEYBOARD(ctypes.Structure):
                        _fields_ = [
                            ("MakeCode", ctypes.c_ushort),
                            ("Flags", ctypes.c_ushort),
                            ("Reserved", ctypes.c_ushort),
                            ("VKey", ctypes.c_ushort),
                            ("Message", ctypes.c_uint32),
                            ("ExtraInformation", ctypes.c_ulong),
                        ]

                    class _RAWINPUT(ctypes.Structure):
                        _fields_ = [
                            ("header", _RAWINPUTHEADER),
                            ("keyboard", _RAWKEYBOARD),
                        ]

                    buf = (ctypes.c_ubyte * 64)()
                    pcb_size = wt.UINT(ctypes.sizeof(buf))
                    u32 = ctypes.windll.user32
                    u32.GetRawInputData.argtypes = [
                        wt.HANDLE, wt.UINT, wt.LPVOID, ctypes.POINTER(wt.UINT), wt.UINT
                    ]
                    u32.GetRawInputData.restype = wt.UINT
                    res = u32.GetRawInputData(
                        wt.HANDLE(msg.lParam),
                        0x10000003,
                        ctypes.byref(buf),
                        ctypes.byref(pcb_size),
                        ctypes.sizeof(_RAWINPUTHEADER),
                    )
                    if res not in (0xFFFFFFFF, 0) and res >= ctypes.sizeof(_RAWINPUT):
                        raw = _RAWINPUT.from_buffer_copy(buf)
                        if raw.header.dwType == 1:
                            kb = raw.keyboard
                            is_break = bool(kb.Flags & 0x0001)
                            is_e0 = bool(kb.Flags & 0x0002)
                            is_right_alt = (kb.MakeCode == 0x38 and is_e0) or (kb.VKey == 0xA5)
                            if is_right_alt:
                                if not is_break and not self._r_alt_raw_down:
                                    self._r_alt_raw_down = True
                                    self.toggle_stats_drawer()
                                elif is_break:
                                    self._r_alt_raw_down = False
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def _poll_right_alt_key(self) -> None:
        if os.name != "nt" or not self.isVisible():
            return
        try:
            import ctypes
            u32 = ctypes.windll.user32
            u32.GetAsyncKeyState.restype = ctypes.c_short
            r_alt_down = bool(u32.GetAsyncKeyState(0xA5) & 0x8000)
            l_alt_down = bool(u32.GetAsyncKeyState(0xA4) & 0x8000)
            if r_alt_down and not self._r_alt_was_down and not l_alt_down:
                self.toggle_stats_drawer()
            self._r_alt_was_down = r_alt_down
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Expand / Collapse Morphing (240ms OutBack -> 200ms OutCubic)
    # ------------------------------------------------------------------

    def toggle_stats_drawer(self) -> None:
        self.set_stats_open(not self._stats_open)

    def _active_screen(self) -> Optional[QScreen]:
        scr = None
        try:
            scr = self.screen()
        except Exception:
            scr = None
        if scr is None:
            try:
                scr = QGuiApplication.screenAt(self.geometry().center())
            except Exception:
                scr = None
        if scr is None:
            scr = QGuiApplication.primaryScreen()
        return scr

    def _clamp_to_available_geometry(
        self,
        x: int,
        y: int,
        w: int,
        h: Optional[int] = None,
        margin: int = 8,
    ) -> tuple[int, int]:
        screen = self._active_screen()
        if screen is None:
            return int(x), int(y)
        avail = screen.availableGeometry()
        cur_h = int(h if h is not None else max(self.height(), self.COMPACT_IDLE_SIZE[1]))
        min_x = avail.left() + margin
        max_x = max(min_x, avail.left() + avail.width() - int(w) - margin)
        min_y = avail.top() + margin
        max_y = max(min_y, avail.top() + avail.height() - cur_h - margin)
        return max(min_x, min(int(x), max_x)), max(min_y, min(int(y), max_y))

    def _init_default_anchor_if_unset(self) -> None:
        if self._anchor_center_x is not None and self._anchor_top_y is not None:
            return
        screen = self._active_screen()
        if screen is None:
            self._anchor_center_x = self.x() + self.width() // 2
            self._anchor_top_y = self.y()
            return
        s_geo = screen.geometry()
        self._anchor_center_x = s_geo.center().x()
        self._anchor_top_y = s_geo.top() + 10

    def _position_around_anchor(self, target_width: Optional[int] = None, clamp: bool = True) -> None:
        self._init_default_anchor_if_unset()
        cur_w = int(target_width if target_width is not None else self.width())
        nx = int(self._anchor_center_x) - cur_w // 2
        ny = int(self._anchor_top_y)
        if clamp:
            nx, ny = self._clamp_to_available_geometry(nx, ny, cur_w, margin=8)
        if self.x() != nx or self.y() != ny:
            self.move(nx, ny)

    def _anchor_to_screen_center(self, target_width: Optional[int] = None, force_top_y: bool = True) -> None:
        self._position_around_anchor(target_width=target_width, clamp=True)

    def _collapsed_pill_width(self) -> int:
        return self.COMPACT_MUSIC_SIZE[0] if self._music_active else self.COMPACT_IDLE_SIZE[0]

    def set_stats_open(self, open_flag: bool, animate: bool = True) -> None:
        target_open = bool(open_flag)
        if target_open == self._stats_open and self.stats_drawer.isVisible() == target_open:
            return
        self._stats_open = target_open
        self.island_pill.set_expanded(target_open)

        if self._morph_group is not None:
            try:
                self._morph_group.stop()
            except Exception:
                pass
            self._morph_group = None

        is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"

        if target_open:
            # Якорим раскрытие строго относительно текущего центра самой капельки
            if self.isVisible() and (self._has_user_anchor or self.x() != 0 or self.y() != 0):
                self._anchor_center_x = self.x() + self.width() // 2
                self._anchor_top_y = self.y()
            else:
                self._init_default_anchor_if_unset()

            self.refresh_task_manager()
            self._drawer_refresh_timer.start()
            self._sync_hud_lyrics_visibility(animate=False)
            if self._music_playing:
                self._request_hud_lyrics_if_needed()
                if not self._karaoke_tick_timer.isActive():
                    self._karaoke_tick_timer.start()
            else:
                self._karaoke_tick_timer.stop()

            self.stats_drawer.setVisible(True)
            self.stats_drawer.setFixedWidth(self.EXPANDED_WIDTH)
            self.stats_drawer.setMaximumHeight(16777215)
            target_w = max(self.EXPANDED_WIDTH, self.response_frame.width() if self.response_frame.isVisible() else self.EXPANDED_WIDTH)
            target_h = max(250, self.stats_drawer.sizeHint().height())

            if not animate or is_offscreen:
                self._morph_width_val = target_w
                self.setFixedWidth(target_w)
                self.stats_drawer.setFixedWidth(target_w)
                self.stats_drawer.setMaximumHeight(16777215)
                self.adjustSize()
                self._position_around_anchor(target_width=target_w, clamp=True)
                return

            start_w = max(self.COMPACT_IDLE_SIZE[0], self.width())
            self._morph_width_val = start_w
            self.stats_drawer.setFixedWidth(start_w)
            self.stats_drawer.setMaximumHeight(0)

            anim_w = QPropertyAnimation(self, b"morphWidth", self)
            anim_w.setDuration(240)
            anim_w.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim_w.setStartValue(start_w)
            anim_w.setEndValue(target_w)

            anim_h = QPropertyAnimation(self.stats_drawer, b"maximumHeight", self)
            anim_h.setDuration(240)
            curve = QEasingCurve(QEasingCurve.Type.OutBack)
            curve.setOvershoot(1.05)
            anim_h.setEasingCurve(curve)
            anim_h.setStartValue(0)
            anim_h.setEndValue(target_h)
            anim_h.valueChanged.connect(lambda _v: (self.adjustSize(), self._position_around_anchor(target_width=self.width(), clamp=True)))

            grp = QParallelAnimationGroup(self)
            grp.addAnimation(anim_w)
            grp.addAnimation(anim_h)
            grp.finished.connect(self._on_drawer_expand_finished)
            self._morph_group = grp
            grp.start()
        else:
            self._drawer_refresh_timer.stop()
            self._karaoke_tick_timer.stop()
            self._apply_noactivate_exstyle(True)
            cur_h = self.stats_drawer.height() if self.stats_drawer.isVisible() else 0
            pill_w = self._collapsed_pill_width()
            resp_w = self.response_frame.width() if self.response_frame.isVisible() else 0
            collapsed_w = max(pill_w, resp_w)

            if not animate or cur_h <= 0 or is_offscreen:
                self.stats_drawer.setMaximumHeight(0)
                self.stats_drawer.setVisible(False)
                self._sync_collapsed_width()
                self.adjustSize()
                self._position_around_anchor(target_width=self.width(), clamp=True)
                return

            start_w = max(collapsed_w, self.width())
            self._morph_width_val = start_w

            anim_w = QPropertyAnimation(self, b"morphWidth", self)
            anim_w.setDuration(200)
            anim_w.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim_w.setStartValue(start_w)
            anim_w.setEndValue(collapsed_w)

            anim_h = QPropertyAnimation(self.stats_drawer, b"maximumHeight", self)
            anim_h.setDuration(200)
            anim_h.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim_h.setStartValue(cur_h)
            anim_h.setEndValue(0)
            anim_h.valueChanged.connect(lambda _v: (self.adjustSize(), self._position_around_anchor(target_width=self.width(), clamp=True)))

            grp = QParallelAnimationGroup(self)
            grp.addAnimation(anim_w)
            grp.addAnimation(anim_h)
            grp.finished.connect(self._on_drawer_collapse_finished)
            self._morph_group = grp
            grp.start()

    def _sync_collapsed_width(self) -> None:
        if self._stats_open:
            return
        pill_w = self.COMPACT_MUSIC_SIZE[0] if self._music_active else self.COMPACT_IDLE_SIZE[0]
        pill_h = self.COMPACT_MUSIC_SIZE[1] if self._music_active else self.COMPACT_IDLE_SIZE[1]
        self.island_pill.setFixedSize(pill_w, pill_h)
        resp_w = self.response_frame.width() if self.response_frame.isVisible() else 0
        target_w = max(pill_w, resp_w)
        self._morph_width_val = target_w
        self.setFixedWidth(target_w)

    def _recenter_x_preserving_center(self, new_w: int) -> None:
        self._position_around_anchor(target_width=new_w, clamp=True)

    def _on_drawer_expand_finished(self) -> None:
        if self._stats_open:
            self.stats_drawer.setFixedWidth(self.EXPANDED_WIDTH)
            self.stats_drawer.setMaximumHeight(16777215)
            target_w = max(self.EXPANDED_WIDTH, self.response_frame.width() if self.response_frame.isVisible() else self.EXPANDED_WIDTH)
            self._morph_width_val = target_w
            self.setFixedWidth(target_w)
        self.adjustSize()
        self._position_around_anchor(target_width=self.width(), clamp=True)

    def _on_drawer_collapse_finished(self) -> None:
        if not self._stats_open:
            self.stats_drawer.setVisible(False)
            self._sync_collapsed_width()
        self.adjustSize()
        self._position_around_anchor(target_width=self.width(), clamp=True)

    # ------------------------------------------------------------------
    # Task Manager & Telemetry
    # ------------------------------------------------------------------

    def _toggle_process_sort(self) -> None:
        self._sort_by = "ram" if self._sort_by == "cpu" else "cpu"
        self.sort_btn.setText("Сорт: RAM" if self._sort_by == "ram" else "Сорт: CPU")
        self.refresh_task_manager()

    def _kill_process_row(self, row_idx: int) -> None:
        if psutil is None or row_idx < 0 or row_idx >= len(self._proc_rows):
            return
        row = self._proc_rows[row_idx]
        pid = row.get("pid")
        pname = row["name"].text()
        if not pid:
            return
        try:
            proc = psutil.Process(int(pid))
            proc.terminate()
            self.proc_status_lbl.setText(f"Завершён процесс: {pname} (PID {pid})")
            self.proc_status_lbl.setVisible(True)
            QTimer.singleShot(250, self.refresh_task_manager)
        except psutil.NoSuchProcess:
            self.refresh_task_manager()
        except psutil.AccessDenied:
            self.proc_status_lbl.setText(f"Нет прав для завершения {pname}")
            self.proc_status_lbl.setVisible(True)
        except Exception as exc:
            self.proc_status_lbl.setText(f"Ошибка: {exc}")
            self.proc_status_lbl.setVisible(True)

    def _on_music_volume_mute_changed(self, _vol: int, _muted: bool) -> None:
        if hasattr(self, "hud_audio_capsule") and self.hud_audio_capsule.mode() == "music":
            self._sync_hud_audio_ui()

    def _get_sys_audio_endpoint(self):
        if getattr(self, "_sys_ep_vol", None) is not None:
            return self._sys_ep_vol
        try:
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

            speakers = AudioUtilities.GetSpeakers()
            iface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            self._sys_ep_vol = cast(iface, POINTER(IAudioEndpointVolume))
            return self._sys_ep_vol
        except Exception:
            self._sys_ep_vol = None
            return None

    def _read_system_volume(self) -> tuple[int, bool]:
        ep = self._get_sys_audio_endpoint()
        if ep is None:
            return 75, False
        try:
            vol = int(round(float(ep.GetMasterVolumeLevelScalar()) * 100.0))
            muted = bool(ep.GetMute())
            return max(0, min(100, vol)), muted
        except Exception:
            return 75, False

    def _write_system_volume(self, vol: int) -> None:
        ep = self._get_sys_audio_endpoint()
        if ep is None:
            return
        try:
            clamped = max(0, min(100, int(vol)))
            ep.SetMasterVolumeLevelScalar(clamped / 100.0, None)
            if clamped > 0 and bool(ep.GetMute()):
                ep.SetMute(0, None)
        except Exception:
            pass

    def _sync_hud_audio_ui(self) -> None:
        if not hasattr(self, "hud_audio_capsule"):
            return
        if self.hud_audio_capsule.mode() == "music" and self._music_ctrl is not None:
            try:
                vol = int(self._music_ctrl.store.get_volume())
                muted = bool(self._music_ctrl.get_muted()) if hasattr(self._music_ctrl, "get_muted") else False
            except Exception:
                vol, muted = 75, False
            self.hud_audio_capsule.update_display(vol, muted)
        else:
            vol, muted = self._read_system_volume()
            self.hud_audio_capsule.update_display(vol, muted)

    def _on_hud_audio_volume_changed(self, val: int) -> None:
        if self.hud_audio_capsule.mode() == "music" and self._music_ctrl is not None:
            if val > 0 and hasattr(self._music_ctrl, "get_muted") and self._music_ctrl.get_muted():
                self._music_ctrl.set_muted(False)
            self._music_ctrl.set_volume(val)
        else:
            self._write_system_volume(val)
        self._sync_hud_audio_ui()

    def _on_hud_audio_mute_clicked(self) -> None:
        if self.hud_audio_capsule.mode() == "music" and self._music_ctrl is not None:
            if hasattr(self._music_ctrl, "toggle_mute"):
                self._music_ctrl.toggle_mute()
        else:
            ep = self._get_sys_audio_endpoint()
            if ep is not None:
                try:
                    ep.SetMute(0 if bool(ep.GetMute()) else 1, None)
                except Exception:
                    pass
        self._sync_hud_audio_ui()

    def _on_hud_audio_wheel_step(self, delta_pct: int) -> None:
        if self.hud_audio_capsule.mode() == "music" and self._music_ctrl is not None:
            muted = bool(self._music_ctrl.get_muted()) if hasattr(self._music_ctrl, "get_muted") else False
            cur = 0 if muted else int(self._music_ctrl.store.get_volume())
            nxt = max(0, min(100, cur + int(delta_pct)))
            if nxt > 0 and muted and hasattr(self._music_ctrl, "set_muted"):
                self._music_ctrl.set_muted(False)
            self._music_ctrl.set_volume(nxt)
        else:
            cur, muted = self._read_system_volume()
            nxt = max(0, min(100, (0 if muted else cur) + int(delta_pct)))
            self._write_system_volume(nxt)
        self._sync_hud_audio_ui()

    def refresh_task_manager(self) -> None:
        m = self._last_metrics
        cpu_pct = int(m.get("cpu", 0))
        ram_pct = int(m.get("ram", 0))
        ram_used = float(m.get("ram_used_gb", 0.0))
        ram_tot = float(m.get("ram_total_gb", 0.0))
        if psutil is not None and ram_tot <= 0:
            try:
                vm = psutil.virtual_memory()
                ram_pct = int(round(vm.percent))
                ram_used = vm.used / (1024 ** 3)
                ram_tot = vm.total / (1024 ** 3)
                if cpu_pct <= 0:
                    cpu_pct = int(round(psutil.cpu_percent(interval=None)))
            except Exception:
                pass

        cpu_t = int(m.get("cpu_temp", 0))
        cpu_txt = f"{cpu_pct}% · {cpu_t}°C" if cpu_t > 0 else f"{cpu_pct}%"
        self.cpu_stat_lbl.setText(cpu_txt)
        cores = os.cpu_count()
        self.cpu_sub_lbl.setText(f"{cores} потоков" if cores else "")
        self.cpu_stat_bar.setValue(max(0, min(100, cpu_pct)))

        self.ram_stat_lbl.setText(f"{ram_pct}%")
        self.ram_sub_lbl.setText(f"{ram_used:.1f} / {ram_tot:.1f} ГБ" if ram_tot > 0 else "")
        self.ram_stat_bar.setValue(max(0, min(100, ram_pct)))

        gpu_pct = int(m.get("gpu", 0))
        gpu_t = int(m.get("gpu_temp", 0))
        vram_u = int(m.get("gpu_mem_used_mb", 0))
        vram_t = int(m.get("gpu_mem_total_mb", 0))
        if m.get("gpu_name") or vram_t > 0 or gpu_pct > 0:
            gpu_top = f"{gpu_pct}% · {gpu_t}°C" if gpu_t > 0 else f"{gpu_pct}%"
            self.gpu_stat_lbl.setText(gpu_top)
            self.gpu_stat_lbl.setStyleSheet(
                f"color: {'#F59E0B' if gpu_t >= 75 else '#F4F4F5'}; "
                "font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 600; background: transparent; border: none;"
            )
            if vram_t > 0:
                self.gpu_sub_lbl.setText(f"{vram_u / 1024.0:.1f} / {vram_t / 1024.0:.1f} ГБ")
            else:
                self.gpu_sub_lbl.setText("")
            self.gpu_stat_bar.setValue(max(0, min(100, gpu_pct)))
        else:
            self.gpu_stat_lbl.setText("н/д")
            self.gpu_sub_lbl.setText("")
            self.gpu_stat_bar.setValue(0)

        self._sync_hud_audio_ui()
        top_procs = collect_top_processes(sort_by=self._sort_by, limit=6, proc_cache=self._proc_cache)
        for idx, row in enumerate(self._proc_rows):
            if idx < len(top_procs):
                p = top_procs[idx]
                row["pid"] = p["pid"]
                row["name"].setText(p["name"][:24])
                row["name"].setToolTip(f"{p['name']} (PID {p['pid']})")
                row["val"].setText(f"{p['cpu']:.1f}% · {p['mem_mb']:.0f} МБ")
                row["kill"].setEnabled(not p["protected"])
                row["kill"].setToolTip(
                    "Защищённый системный процесс" if p["protected"] else f"Завершить {p['name']} (PID {p['pid']})"
                )
                row["row"].setVisible(True)
            else:
                row["pid"] = None
                row["row"].setVisible(False)

    # ------------------------------------------------------------------
    # Commands, Status & Positioning
    # ------------------------------------------------------------------

    def _on_submit_pressed(self) -> None:
        txt = self.cmd_input.text().strip()
        if not txt:
            return
        self.cmd_input.clear()
        self.cmd_input.clearFocus()
        self._apply_noactivate_exstyle(True)
        self.show_response("Обрабатываю запрос…", title="Ноира думает", auto_hide_ms=0)
        self.command_submitted.emit(txt)

    def _on_open_chat_clicked(self) -> None:
        self.hide_response()

    def _on_close_clicked(self) -> None:
        self.hide_response()
        self.set_stats_open(False, animate=False)
        self.hide()
        self.hud_closed.emit()

    def set_engine_status(self, engine: str, label_text: str, color_hex: str = "#10B981") -> None:
        norm = (engine or "gemini").strip().lower()
        short_name = "Limai" if norm == "limai" else ("Pro" if norm == "gemini_web" else "API")
        low = (label_text or "").lower()
        if any(w in low for w in ("ошиб", "нет ", "не уст", "нужен", "не скач", "квота", "не привяз")):
            short_lbl = f"{short_name} · !"
        elif "провер" in low:
            short_lbl = f"{short_name} · …"
        else:
            short_lbl = short_name
        self.engine_badge.setText(short_lbl)
        self.engine_badge.setToolTip(label_text or short_name)
        self.engine_badge.setStyleSheet(
            f"background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 6px; "
            f"padding: 3px 7px; color: {color_hex}; font-size: 10px; font-weight: 600;"
        )

    def set_telemetry(self, cpu_pct: int, ram_pct: int, gpu_pct: Optional[int] = None) -> None:
        self._last_metrics["cpu"] = int(cpu_pct)
        self._last_metrics["ram"] = int(ram_pct)
        if gpu_pct is not None and gpu_pct >= 0:
            self._last_metrics["gpu"] = int(gpu_pct)
        self.island_pill.set_telemetry(self._last_metrics["cpu"], self._last_metrics["ram"])
        if self._stats_open:
            self.refresh_task_manager()

    def set_telemetry_snapshot(self, snap: Any) -> None:
        if snap is None:
            return
        self._last_metrics.update({
            "cpu": int(round(getattr(snap, "cpu_percent", 0) or 0)),
            "cpu_temp": int(round(getattr(snap, "cpu_temp_c", 0) or 0)),
            "ram": int(round(getattr(snap, "ram_percent", 0) or 0)),
            "ram_used_gb": float(getattr(snap, "ram_used_mb", 0) or 0) / 1024.0,
            "ram_total_gb": float(getattr(snap, "ram_total_mb", 0) or 0) / 1024.0,
            "gpu": int(round(getattr(snap, "gpu_percent", 0) or 0)),
            "gpu_temp": int(round(getattr(snap, "gpu_temp_c", 0) or 0)),
            "gpu_mem_used_mb": int(getattr(snap, "gpu_mem_used_mb", 0) or 0),
            "gpu_mem_total_mb": int(getattr(snap, "gpu_mem_total_mb", 0) or 0),
            "gpu_name": str(getattr(snap, "gpu_name", "") or ""),
        })
        self.island_pill.set_telemetry(self._last_metrics["cpu"], self._last_metrics["ram"])
        if self._stats_open:
            self.refresh_task_manager()

    def set_voice_state(self, state: str, color_hex: str = "#A1A1AA", detail: str = "") -> None:
        norm = (state or "off").strip().lower()
        is_listening = norm == "listening"
        bg = "rgba(239, 68, 68, 0.14)" if is_listening else "#0B0B0E"
        self.mic_btn.setIcon(create_svg_icon(SVG_MIC, color_hex if is_listening else "#A1A1AA", "#FFFFFF", 13))
        self.mic_btn.setStyleSheet(
            f"#HudMicButton {{ background: {bg}; border: 1px solid {color_hex if is_listening else '#18181D'}; border-radius: 7px; }}"
            f"#HudMicButton:hover {{ border-color: {color_hex}; background: #121217; }}"
        )
        self.mic_btn.setToolTip(detail or f"Голосовой ввод ({norm})")

    def show_response(self, text: str, title: str = "Ответ Ноиры", auto_hide_ms: Optional[int] = None) -> None:
        self._response_timer.stop()
        self.resp_title_lbl.setText(title)
        self.resp_body_lbl.setText(_compact_preview_text(text))
        self.response_frame.setVisible(True)
        if not self._stats_open:
            target_w = max(self.width(), self.response_frame.width())
            self._morph_width_val = target_w
            self.setFixedWidth(target_w)
        self.adjustSize()
        self._position_around_anchor(target_width=self.width(), clamp=True)
        ms = self._auto_hide_ms if auto_hide_ms is None else int(auto_hide_ms)
        if ms > 0 and not self.response_frame.underMouse():
            self._response_timer.start(ms)

    def _on_open_chat_clicked(self) -> None:
        self.hide_response()
        self.expand_main_requested.emit()

    def hide_response(self) -> None:
        self._response_timer.stop()
        if self.response_frame.isVisible():
            self.response_frame.setVisible(False)
            self._sync_collapsed_width()
            self.adjustSize()
            self._position_around_anchor(target_width=self.width(), clamp=True)

    def ensure_positioned(self, pos_x: int = -1, pos_y: int = -1) -> None:
        """Восстанавливает пользовательскую позицию HUD или ставит его сверху по центру при первом запуске."""
        if pos_x >= 0 and pos_y >= 0:
            cx, cy = self._clamp_to_available_geometry(pos_x, pos_y, self.width(), margin=8)
            self.move(cx, cy)
            self._has_user_anchor = True
            self._anchor_center_x = cx + self.width() // 2
            self._anchor_top_y = cy
            return
        self._has_user_anchor = False
        self._anchor_center_x = None
        self._anchor_top_y = None
        self._position_around_anchor(target_width=self.width(), clamp=False)

    def focus_input(self) -> None:
        self._apply_noactivate_exstyle(False)
        if not self._stats_open:
            self.set_stats_open(True, animate=True)
        self.cmd_input.setFocus()
        self.cmd_input.selectAll()

    def enterEvent(self, event) -> None:
        self._response_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if self.response_frame.isVisible() and "думает" not in self.resp_title_lbl.text().lower():
            self._response_timer.start(self._auto_hide_ms)
        super().leaveEvent(event)

    def _begin_drag(self, global_pos: QPoint) -> None:
        self._apply_noactivate_exstyle(True)
        self._press_global_pos = global_pos
        self._drag_offset = global_pos - self.frameGeometry().topLeft()
        self._is_dragging = False

    def _update_drag(self, global_pos: QPoint) -> None:
        if self._drag_offset is None or self._press_global_pos is None:
            return
        if not self._is_dragging and (global_pos - self._press_global_pos).manhattanLength() >= self._drag_threshold:
            self._is_dragging = True
        if self._is_dragging:
            target = global_pos - self._drag_offset
            cx, cy = self._clamp_to_available_geometry(target.x(), target.y(), self.width(), margin=8)
            self.move(cx, cy)

    def _end_drag(self) -> None:
        was_dragging = self._is_dragging
        self._drag_offset = None
        self._press_global_pos = None
        self._is_dragging = False
        if was_dragging:
            target_x, target_y = self.x(), self.y()
            snap_pt = self._snap_target_point(target_x, target_y, self.width(), self.height(), threshold=36)
            if snap_pt is not None:
                target_x, target_y = snap_pt.x(), snap_pt.y()
                if self._snap_anim is not None:
                    try:
                        self._snap_anim.stop()
                    except Exception:
                        pass
                anim = QPropertyAnimation(self, b"pos", self)
                anim.setDuration(180)
                anim.setStartValue(self.pos())
                anim.setEndValue(snap_pt)
                anim.setEasingCurve(QEasingCurve.Type.OutCubic)
                self._snap_anim = anim
                anim.start()
            self._has_user_anchor = True
            self._anchor_center_x = target_x + self.width() // 2
            self._anchor_top_y = target_y
            save_x = int(self._anchor_center_x) - self._collapsed_pill_width() // 2
            save_x, save_y = self._clamp_to_available_geometry(save_x, int(self._anchor_top_y), self._collapsed_pill_width(), margin=8)
            self.position_changed.emit(save_x, save_y)

    def _cancel_drag(self) -> None:
        self._drag_offset = None
        self._press_global_pos = None
        self._is_dragging = False

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
            local_pt = event.position().toPoint() if hasattr(event, "position") else event.pos()
            child = self.childAt(local_pt)
            if isinstance(child, (QPushButton, QLineEdit)):
                super().mousePressEvent(event)
                return
            self._begin_drag(pos)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and (event.buttons() & Qt.LeftButton):
            pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
            self._update_drag(pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_offset is not None:
            self._end_drag()
            event.accept()
            return
        super().mouseReleaseEvent(event)
