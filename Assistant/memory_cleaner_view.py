"""
Assistant/memory_cleaner_view.py - Модуль оптимизации и очистки оперативной памяти (RAM).
"""

from __future__ import annotations

from collections import deque
from typing import Deque, List, Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from smooth_scroll import SmoothScrollArea
from ui_theme import (
    SVG_CHECK,
    SVG_CPU,
    SVG_INFO,
    SVG_RAM,
    SVG_REFRESH,
    create_svg_icon,
)
from workers import MemoryHogsWorker


class _RamSparklineWidget(QWidget):
    """Живой sparkline-график потребления ОЗУ за последние 5 минут (150 точек по 2 сек)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(44)
        self._samples: Deque[float] = deque(maxlen=150)

    def push_sample(self, pct: float) -> None:
        self._samples.append(max(0.0, min(100.0, float(pct))))
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        p.setPen(QPen(QColor("#18181D"), 1.0))
        p.setBrush(QColor("#08080A"))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 8.0, 8.0)

        pts = list(self._samples)
        if len(pts) < 2:
            pts = [pts[0], pts[0]] if pts else [0.0, 0.0]

        pad_x, pad_y = 6.0, 6.0
        usable_w = max(1.0, w - 2.0 * pad_x)
        usable_h = max(1.0, h - 2.0 * pad_y)
        coords = [
            QPointF(pad_x + (i / float(len(pts) - 1)) * usable_w, pad_y + (1.0 - v / 100.0) * usable_h)
            for i, v in enumerate(pts)
        ]

        line_path = QPainterPath()
        line_path.moveTo(coords[0])
        for pt in coords[1:]:
            line_path.lineTo(pt)

        fill_path = QPainterPath(line_path)
        fill_path.lineTo(QPointF(coords[-1].x(), h - pad_y))
        fill_path.lineTo(QPointF(coords[0].x(), h - pad_y))
        fill_path.closeSubpath()

        grad = QLinearGradient(0.0, pad_y, 0.0, h - pad_y)
        grad.setColorAt(0.0, QColor(139, 92, 246, 70))
        grad.setColorAt(1.0, QColor(139, 92, 246, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawPath(fill_path)

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#8B5CF6"), 1.6))
        p.drawPath(line_path)


class _ProcessHogRow(QFrame):
    """Строка процесса с кнопкой «Завершить», проявляющейся при наведении."""

    def __init__(self, kill_btn: QPushButton, border_bot: str = "1px solid #141419", parent=None):
        super().__init__(parent)
        self._kill_btn = kill_btn
        self._kill_btn.setVisible(False)
        self.setObjectName("ProcessHogRow")
        self.setFixedHeight(42)
        self.setStyleSheet(
            f"#ProcessHogRow {{ background: transparent; border: none; border-bottom: {border_bot}; }}"
            "#ProcessHogRow:hover { background: #121217; }"
        )

    def enterEvent(self, event) -> None:
        self._kill_btn.setVisible(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._kill_btn.setVisible(False)
        super().leaveEvent(event)


class MemoryCleanerView(QWidget):
    """Dedicated full-screen memory optimization view (OLED minimal spec)."""

    back_to_chat_requested = Signal()
    toast_requested = Signal(str, str, str)

    def __init__(self, action_engine, parent=None):
        super().__init__(parent)
        self.action_engine = action_engine
        self._hogs_worker: Optional[MemoryHogsWorker] = None
        self._rec_kill_count: int = 0
        self.setObjectName("MemoryCleanerViewContainer")
        self._build_ui()
        self._spark_timer = QTimer(self)
        self._spark_timer.setInterval(2000)
        self._spark_timer.timeout.connect(self._sample_sparkline)
        self._spark_timer.start()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        header_text_box = QVBoxLayout()
        header_text_box.setSpacing(2)

        main_title = QLabel("Очистка памяти (RAM)")
        main_title.setProperty("role", "h1")
        subtitle = QLabel(
            "Безопасный сброс неиспользуемых страниц процессов и высвобождение системного кэша"
        )
        subtitle.setProperty("role", "subtitle")
        header_text_box.addWidget(main_title)
        header_text_box.addWidget(subtitle)
        layout.addLayout(header_text_box)

        # Compact Hero Memory Gauge Card
        self.stats_card = QFrame()
        self.stats_card.setObjectName("MemoryStatsCard")
        self.stats_card.setProperty("variant", "card")
        stats_layout = QVBoxLayout(self.stats_card)
        stats_layout.setContentsMargins(18, 16, 18, 16)
        stats_layout.setSpacing(10)

        hero_top = QHBoxLayout()
        hero_top.setSpacing(12)

        gauge_col = QVBoxLayout()
        gauge_col.setSpacing(3)
        card_title = QLabel("Использование оперативной памяти")
        card_title.setProperty("role", "h2")
        self.numbers_lbl = QLabel("Загрузка данных...")
        self.numbers_lbl.setProperty("role", "mono")
        self.numbers_lbl.setStyleSheet(
            "color: #A1A1AA; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 12px; background: transparent;"
        )
        gauge_col.addWidget(card_title)
        gauge_col.addWidget(self.numbers_lbl)
        hero_top.addLayout(gauge_col, 1)

        self.ram_pct_lbl = QLabel("0%")
        self.ram_pct_lbl.setStyleSheet(
            "color: #F4F4F5; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 18px; font-weight: 700; background: transparent;"
        )
        hero_top.addWidget(self.ram_pct_lbl)

        self.smart_clean_btn = QPushButton(" Умная очистка RAM")
        self.smart_clean_btn.setObjectName("SmartCleanRamBtn")
        self.smart_clean_btn.setProperty("variant", "secondary")
        self.smart_clean_btn.setFixedHeight(34)
        self.smart_clean_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.smart_clean_btn.setToolTip("Закрыть только часто завершаемые фоновые процессы из локальной памяти")
        self.smart_clean_btn.clicked.connect(self._run_smart_cleaning)
        hero_top.addWidget(self.smart_clean_btn)

        self.clean_btn = QPushButton(" Очистить RAM")
        self.clean_btn.setProperty("variant", "primary")
        self.clean_btn.setFixedHeight(34)
        self.clean_btn.setIcon(create_svg_icon(SVG_RAM, "#FFFFFF", "#FFFFFF", 14))
        self.clean_btn.setIconSize(QSize(14, 14))
        self.clean_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clean_btn.clicked.connect(self._run_cleaning)
        hero_top.addWidget(self.clean_btn)
        stats_layout.addLayout(hero_top)

        self.ram_bar = QProgressBar()
        self.ram_bar.setRange(0, 100)
        self.ram_bar.setFixedHeight(6)
        self.ram_bar.setTextVisible(False)
        stats_layout.addWidget(self.ram_bar)

        self.sparkline = _RamSparklineWidget(self.stats_card)
        stats_layout.addWidget(self.sparkline)

        self.summary_lbl = QLabel("Кэш системы: — · Свободно: — · Рекомендовано к закрытию: 0")
        self.summary_lbl.setStyleSheet(
            "color: #A1A1AA; font-family: 'JetBrains Mono', monospace; font-size: 11px; background: transparent; border: none;"
        )
        stats_layout.addWidget(self.summary_lbl)

        self.result_lbl = QLabel("")
        self.result_lbl.setWordWrap(True)
        self.result_lbl.setStyleSheet(
            "color: #E4E4E7; font-size: 12px; background-color: #08080A; "
            "border: 1px solid #18181D; border-radius: 8px; padding: 10px 12px;"
        )
        self.result_lbl.setVisible(False)
        stats_layout.addWidget(self.result_lbl)

        layout.addWidget(self.stats_card)

        # Unified High-Density Process Table Card
        self.hogs_card = QFrame()
        self.hogs_card.setObjectName("MemoryStatsCard")
        self.hogs_card.setProperty("variant", "card")
        hogs_layout = QVBoxLayout(self.hogs_card)
        hogs_layout.setContentsMargins(16, 14, 16, 14)
        hogs_layout.setSpacing(10)

        hogs_hdr = QHBoxLayout()
        hogs_title_box = QVBoxLayout()
        hogs_title_box.setSpacing(2)
        hogs_title = QLabel("Потребители памяти (RAM)")
        hogs_title.setProperty("role", "h2")
        hogs_sub = QLabel(
            "Пользовательские приложения с наибольшим расходом памяти · Системные процессы защищены"
        )
        hogs_sub.setProperty("role", "caption")
        hogs_title_box.addWidget(hogs_title)
        hogs_title_box.addWidget(hogs_sub)
        hogs_hdr.addLayout(hogs_title_box, 1)

        refresh_btn = QPushButton(" Обновить")
        refresh_btn.setProperty("variant", "secondary")
        refresh_btn.setFixedHeight(30)
        refresh_btn.setIcon(create_svg_icon(SVG_REFRESH, "#A1A1AA", "#F4F4F5", 13))
        refresh_btn.setIconSize(QSize(13, 13))
        refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_btn.clicked.connect(self._refresh_hogs)
        hogs_hdr.addWidget(refresh_btn)
        hogs_layout.addLayout(hogs_hdr)

        table_frame = QFrame()
        table_frame.setStyleSheet(
            "QFrame { background-color: #08080A; border: 1px solid #18181D; border-radius: 10px; }"
        )
        table_lay = QVBoxLayout(table_frame)
        table_lay.setContentsMargins(0, 0, 0, 0)
        table_lay.setSpacing(0)

        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("background: transparent; border: none;")

        hogs_host = QWidget()
        hogs_host.setStyleSheet("background: transparent;")
        self.hogs_container = QVBoxLayout(hogs_host)
        self.hogs_container.setContentsMargins(0, 0, 0, 0)
        self.hogs_container.setSpacing(0)
        self.hogs_container.addStretch()

        scroll.setWidget(hogs_host)
        table_lay.addWidget(scroll)
        hogs_layout.addWidget(table_frame, 1)

        layout.addWidget(self.hogs_card, 1)
        self.refresh_view()

    def _sample_sparkline(self) -> None:
        stats = self.action_engine.get_memory_stats()
        if stats and hasattr(self, "sparkline"):
            self.sparkline.push_sample(float(stats.get("percent", 0)))

    def refresh_view(self):
        """Мгновенно обновляет показатели RAM (<1мс) и асинхронно опрашивает процессы."""
        stats = self.action_engine.get_memory_stats()
        if stats:
            pct = int(stats.get("percent", 0))
            self.ram_bar.setValue(pct)
            self.ram_pct_lbl.setText(f"{pct}%")
            used = stats.get("used_gb", 0)
            free = stats.get("free_gb", 0)
            total = stats.get("total_gb", 0)
            self.numbers_lbl.setText(f"{used} / {total} ГБ занято · {free} ГБ свободно")
            if hasattr(self, "sparkline"):
                self.sparkline.push_sample(pct)
            if hasattr(self, "summary_lbl"):
                cached = stats.get("cached_gb", max(0.0, round(float(total) - float(used) - float(free), 1)))
                self.summary_lbl.setText(
                    f"Кэш системы: {cached} ГБ  ·  Свободно: {free} ГБ  ·  Рекомендовано к закрытию: {self._rec_kill_count}"
                )
        self._start_hogs_refresh()

    def _refresh_hogs(self):
        self._start_hogs_refresh()

    def _start_hogs_refresh(self, threshold_mb: int = 10):
        if self._hogs_worker and self._hogs_worker.isRunning():
            try:
                self._hogs_worker.hogs_ready.disconnect()
            except Exception:
                pass
            self._hogs_worker.stop()

        self._hogs_worker = MemoryHogsWorker(self.action_engine, threshold_mb=max(1, int(threshold_mb)), parent=self)
        self._hogs_worker.hogs_ready.connect(self._on_hogs_ready)
        self._hogs_worker.start()

    def _on_hogs_ready(self, hogs: list):
        while self.hogs_container.count() > 1:
            item = self.hogs_container.takeAt(0)
            w = item.widget() if item else None
            if w is not None:
                w.deleteLater()

        if not hogs:
            empty_lbl = QLabel("Тяжелых процессов не обнаружено. Память свободна.")
            empty_lbl.setStyleSheet(
                "color: #71717A; font-size: 12px; padding: 18px 16px; background: transparent; border: none;"
            )
            self.hogs_container.insertWidget(0, empty_lbl)
            return

        top_list = hogs[:10]
        max_mb = max((float(p.get("memory_mb", 0.0)) for p in top_list), default=1.0) or 1.0
        rec_count = 0

        for idx, p in enumerate(top_list):
            kill_btn = QPushButton("Завершить")
            kill_btn.setProperty("variant", "danger")
            kill_btn.setFixedHeight(26)
            kill_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            pids = p.get("pids", [p["pid"]])
            kill_btn.clicked.connect(
                lambda _ch=False, pid=p["pid"], p_list=pids, nm=p["name"]: self._on_kill_proc(pid, p_list, nm)
            )

            border_bot = "1px solid #141419" if idx < len(top_list) - 1 else "none"
            row = _ProcessHogRow(kill_btn, border_bot=border_bot)
            row_l = QHBoxLayout(row)
            row_l.setContentsMargins(14, 0, 14, 0)
            row_l.setSpacing(12)

            ic = QLabel()
            ic.setFixedSize(16, 16)
            ic.setStyleSheet("background: transparent; border: none;")
            ic.setPixmap(create_svg_icon(SVG_CPU, "#71717A", "#71717A", 14).pixmap(14, 14))
            row_l.addWidget(ic)

            count = p.get("count", 1)
            if count > 1:
                label_text = f"{p['name']}"
                badge_text = f"{count} проц."
            else:
                label_text = f"{p['name']}"
                badge_text = f"PID {p['pid']}"

            name_lbl = QLabel(label_text)
            name_lbl.setStyleSheet(
                "color: #F4F4F5; font-size: 13px; font-weight: 500; background: transparent; border: none;"
            )
            row_l.addWidget(name_lbl)

            pid_badge = QLabel(badge_text)
            pid_badge.setStyleSheet(
                "color: #71717A; background: #121217; border: 1px solid #1E1E24; "
                "border-radius: 5px; padding: 1px 6px; font-family: 'JetBrains Mono', monospace; font-size: 10px;"
            )
            row_l.addWidget(pid_badge)

            try:
                from contextual_memory import get_contextual_memory
                if get_contextual_memory().is_recommended_to_kill(p["name"]):
                    rec_count += 1
                    rec_badge = QLabel("● Рекомендовано к закрытию")
                    rec_badge.setObjectName("RecommendedKillBadge")
                    rec_badge.setStyleSheet(
                        "color: #C4B5FD; background: rgba(139, 92, 246, 0.14); "
                        "border: 1px solid rgba(139, 92, 246, 0.30); border-radius: 5px; "
                        "padding: 1px 7px; font-size: 10px; font-weight: 600;"
                    )
                    row_l.addWidget(rec_badge)
            except Exception:
                pass

            row_l.addStretch()

            mini_bar = QProgressBar()
            mini_bar.setRange(0, 100)
            mini_bar.setFixedSize(80, 4)
            mini_bar.setTextVisible(False)
            mini_bar.setValue(max(4, min(100, int((float(p["memory_mb"]) / max_mb) * 100))))
            row_l.addWidget(mini_bar)

            mem_lbl = QLabel(f"{p['memory_mb']:.0f} МБ · {p['percent']}%")
            mem_lbl.setFixedWidth(120)
            mem_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            mem_lbl.setStyleSheet(
                "color: #E4E4E7; font-family: 'JetBrains Mono', 'Consolas', monospace; "
                "font-size: 12px; font-weight: 600; background: transparent; border: none;"
            )
            row_l.addWidget(mem_lbl)
            row_l.addWidget(kill_btn)

            self.hogs_container.insertWidget(
                max(0, self.hogs_container.count() - 1),
                row,
            )
        self._rec_kill_count = rec_count
        stats = self.action_engine.get_memory_stats()
        if stats and hasattr(self, "summary_lbl"):
            used = stats.get("used_gb", 0)
            free = stats.get("free_gb", 0)
            total = stats.get("total_gb", 0)
            cached = stats.get("cached_gb", max(0.0, round(float(total) - float(used) - float(free), 1)))
            self.summary_lbl.setText(
                f"Кэш системы: {cached} ГБ  ·  Свободно: {free} ГБ  ·  Рекомендовано к закрытию: {rec_count}"
            )

    def _run_cleaning(self):
        self.clean_btn.setEnabled(False)
        self.clean_btn.setText(" Оптимизация...")
        QApplication.processEvents()

        res = self.action_engine.clean_ram()
        self.refresh_view()
        # После EmptyWorkingSet рабочие наборы процессов кратковременно проседают —
        # обновляем таблицу повторно через 400 мс с низким порогом, чтобы список не пустел.
        QTimer.singleShot(400, lambda: self._start_hogs_refresh(threshold_mb=5))

        report_text = res.message.replace("**", "").strip()
        self.result_lbl.setText(report_text)
        self.result_lbl.setVisible(True)

        self.clean_btn.setEnabled(True)
        self.clean_btn.setText(" Очистить RAM")

        raw_freed = float((res.details or {}).get("freed_mb", 0) or 0)
        freed = max(0.0, raw_freed)
        if freed > 0.0:
            self.toast_requested.emit("Очистка RAM", f"Освобождено ~{freed:.1f} МБ памяти.", SVG_CHECK)
        else:
            self.toast_requested.emit("Очистка RAM", "Память уже оптимизирована.", SVG_CHECK)

    def _run_smart_cleaning(self):
        from contextual_memory import get_contextual_memory
        mem = get_contextual_memory()
        rec_names = set(mem.get_recommended_processes())
        if not rec_names:
            self.toast_requested.emit(
                "Умная очистка RAM",
                "Пока нет накопленных процессов (завершите фоновый процесс >= 2 раз).",
                SVG_INFO,
            )
            return

        hogs = self.action_engine.get_top_memory_hogs(limit=30)
        killed = 0
        freed_mb = 0.0
        for p in hogs:
            pname = str(p.get("name") or "").strip().lower()
            if pname in rec_names and not mem.is_protected_process(pname):
                if self.action_engine.kill_process(p["pid"], pids=p.get("pids", [p["pid"]])):
                    killed += 1
                    freed_mb += float(p.get("memory_mb") or 0.0)
        self.refresh_view()
        self.toast_requested.emit(
            "Умная очистка RAM",
            f"Закрыто {killed} фоновых процессов (~{int(freed_mb)} МБ).",
            SVG_CHECK if killed else SVG_INFO,
        )

    def _on_kill_proc(self, pid: int, pids: List[int], name: str):
        ok = self.action_engine.kill_process(pid, pids=pids)
        if ok:
            try:
                from contextual_memory import get_contextual_memory
                get_contextual_memory().record_process_kill(name)
            except Exception:
                pass
            self.toast_requested.emit("Программа завершена", f"«{name}» успешно закрыта.", SVG_CHECK)
        else:
            self.toast_requested.emit(
                "Защита",
                f"«{name}» защищена от завершения для стабильности ОС.",
                SVG_INFO,
            )
        self.refresh_view()
