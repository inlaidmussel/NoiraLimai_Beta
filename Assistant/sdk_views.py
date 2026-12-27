"""OLED UI sub-tabs for NoiraLimai Autonomous System Core (Utilities center).

Contains:
- StartupManagerSubTab («Автозагрузка»)
- CrashDetectiveSubTab («Сбои (Crash Profiler)» + Digital Twin summary)
- PluginsSdkSubTab («Плагины (SDK)» + AgentSwarm status pills)
"""

from __future__ import annotations

import os
import queue
import subprocess
import threading
from pathlib import Path
from typing import Any, List, Optional

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from smooth_scroll import SmoothScrollArea
from ui_theme import (
    SVG_ACTIVITY,
    SVG_CHECK,
    SVG_CPU,
    SVG_FOLDER,
    SVG_INFO,
    SVG_REFRESH,
    SVG_SHIELD,
    SVG_SPARKLES,
    SVG_TOOLS,
    ThinSlider,
    ToggleSwitch,
    create_svg_icon,
    svg_to_pixmap,
)


def _open_folder_in_explorer(folder: Path) -> None:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(str(folder))
        else:
            subprocess.Popen(["xdg-open", str(folder)])
    except Exception:
        pass


def _make_dot_badge(text: str, dot_color: str) -> QFrame:
    badge = QFrame()
    badge.setStyleSheet(
        "QFrame { background-color: #121217; border: 1px solid #22222A; border-radius: 9px; }"
    )
    lay = QHBoxLayout(badge)
    lay.setContentsMargins(8, 2, 8, 2)
    lay.setSpacing(6)

    dot = QLabel()
    dot.setFixedSize(6, 6)
    dot.setStyleSheet(f"background-color: {dot_color}; border-radius: 3px; border: none;")
    lbl = QLabel(text)
    lbl.setStyleSheet(
        "color: #E4E4E7; font-family: 'JetBrains Mono', 'Consolas', monospace; "
        "font-size: 10px; font-weight: 600; background: transparent; border: none;"
    )
    lay.addWidget(dot)
    lay.addWidget(lbl)
    return badge


class StartupManagerSubTab(QWidget):
    """Sub-tab «Автозагрузка» backed by startup_manager plugin."""

    toast_requested = Signal(str, str, str)
    _scan_done = Signal(list)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._plugin_mgr: Any = None
        self._rows_box: Optional[QVBoxLayout] = None
        self._auto_scanned = False
        self._scan_q: "queue.SimpleQueue[List[dict]]" = queue.SimpleQueue()
        self._scan_timer = QTimer(self)
        self._scan_timer.setInterval(30)
        self._scan_timer.timeout.connect(self._drain_scan_queue)
        self._scan_done.connect(self._render_entries)
        self._build_ui()

    def _drain_scan_queue(self) -> None:
        got = False
        for _ in range(4):
            try:
                entries = self._scan_q.get_nowait()
            except queue.Empty:
                break
            got = True
            self._render_entries(entries)
        if got:
            self._scan_timer.stop()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._auto_scanned:
            self._auto_scanned = True
            QTimer.singleShot(50, self.refresh_async)

    def bind_plugin_manager(self, plugin_mgr: Any) -> None:
        self._plugin_mgr = plugin_mgr

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 2, 0, 0)
        root.setSpacing(10)

        hdr_card = QFrame()
        hdr_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        hdr_card.setStyleSheet(
            "QFrame { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; }"
        )
        hl = QHBoxLayout(hdr_card)
        hl.setContentsMargins(16, 12, 16, 12)
        hl.setSpacing(12)

        ico = QLabel()
        ico.setPixmap(svg_to_pixmap(SVG_SHIELD, "#8B5CF6", 18))
        ico.setStyleSheet("background: transparent; border: none;")
        hl.addWidget(ico)

        info = QVBoxLayout()
        info.setSpacing(2)
        t = QLabel("Менеджер автозагрузки Windows")
        t.setStyleSheet("color: #F4F4F5; font-size: 14px; font-weight: 600; background: transparent; border: none;")
        s = QLabel("Реестр HKCU/HKLM, папка Startup и задачи входа — отключение безопасно и обратимо")
        s.setStyleSheet("color: #71717A; font-size: 11px; background: transparent; border: none;")
        info.addWidget(t)
        info.addWidget(s)
        hl.addLayout(info, 1)

        self._count_lbl = QLabel("0 записей")
        self._count_lbl.setStyleSheet(
            "color: #A1A1AA; font-family: 'JetBrains Mono', monospace; font-size: 11px; background: transparent; border: none;"
        )
        hl.addWidget(self._count_lbl)

        self._refresh_btn = QPushButton(" Обновить")
        self._refresh_btn.setProperty("variant", "secondary")
        self._refresh_btn.setFixedHeight(30)
        self._refresh_btn.setIcon(create_svg_icon(SVG_REFRESH, "#E4E4E7", "#FFFFFF", 13))
        self._refresh_btn.setIconSize(QSize(13, 13))
        self._refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_btn.clicked.connect(self.refresh_async)
        hl.addWidget(self._refresh_btn)

        root.addWidget(hdr_card)

        list_card = QFrame()
        list_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        list_card.setStyleSheet(
            "QFrame { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; }"
        )
        lc_lay = QVBoxLayout(list_card)
        lc_lay.setContentsMargins(12, 10, 12, 10)

        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        inner = QWidget()
        inner.setStyleSheet("background: transparent;")
        self._rows_box = QVBoxLayout(inner)
        self._rows_box.setContentsMargins(0, 0, 4, 0)
        self._rows_box.setSpacing(6)
        self._empty_lbl = QLabel("Нажмите «Обновить», чтобы просканировать автозагрузку.")
        self._empty_lbl.setStyleSheet("color: #71717A; font-size: 12px; padding: 14px; background: transparent; border: none;")
        self._rows_box.addWidget(self._empty_lbl)
        self._rows_box.addStretch(1)

        scroll.setWidget(inner)
        lc_lay.addWidget(scroll, 1)
        root.addWidget(list_card, 1)

    def _get_plugin(self) -> Any:
        if self._plugin_mgr is None:
            return None
        return self._plugin_mgr.get_plugin_instance("startup_manager")

    def refresh_async(self) -> None:
        plugin = self._get_plugin()
        if plugin is None:
            self._render_entries([])
            self._count_lbl.setText("Плагин выключен")
            return
        self._refresh_btn.setEnabled(False)
        self._count_lbl.setText("Сканирование...")
        if hasattr(self, "_empty_lbl") and self._empty_lbl is not None:
            try:
                self._empty_lbl.setText("Загрузка списка автозагрузки...")
            except RuntimeError:
                pass
        if not self._scan_timer.isActive():
            self._scan_timer.start()

        def _worker() -> None:
            try:
                entries = plugin.scan_entries(include_tasks=True)
            except Exception:
                entries = []
            self._scan_q.put(entries)

        threading.Thread(target=_worker, daemon=True, name="StartupManagerScan").start()

    def _render_entries(self, entries: List[dict]) -> None:
        self._refresh_btn.setEnabled(True)
        if self._rows_box is None:
            return
        while self._rows_box.count():
            it = self._rows_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        self._count_lbl.setText(f"{len(entries)} записей")
        if not entries:
            msg = "Плагин «Менеджер автозагрузки» отключён." if self._get_plugin() is None else "Записи автозагрузки не найдены."
            empty = QLabel(msg)
            empty.setStyleSheet("color: #71717A; font-size: 12px; padding: 14px; background: transparent; border: none;")
            self._rows_box.addWidget(empty)
            self._rows_box.addStretch(1)
            return

        for entry in entries:
            row = QFrame()
            row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            row.setStyleSheet(
                "QFrame { background-color: #121217; border: 1px solid #1E1E26; border-radius: 10px; }"
                "QFrame:hover { border-color: #2E2E3A; }"
            )
            rl = QHBoxLayout(row)
            rl.setContentsMargins(14, 10, 14, 10)
            rl.setSpacing(12)

            meta = QVBoxLayout()
            meta.setSpacing(2)
            name_lbl = QLabel(str(entry.get("name") or "Без имени"))
            name_lbl.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 600; background: transparent; border: none;")
            path_lbl = QLabel(str(entry.get("path") or ""))
            path_lbl.setStyleSheet(
                "color: #71717A; font-family: 'JetBrains Mono', monospace; font-size: 10px; background: transparent; border: none;"
            )
            meta.addWidget(name_lbl)
            meta.addWidget(path_lbl)
            rl.addLayout(meta, 1)

            src_badge = QLabel(str(entry.get("source") or ""))
            src_badge.setStyleSheet(
                "color: #A1A1AA; background-color: #0B0B0E; border: 1px solid #22222A; "
                "border-radius: 6px; padding: 3px 8px; font-size: 10px; font-weight: 600;"
            )
            rl.addWidget(src_badge)

            sw = ToggleSwitch("")
            sw.setChecked(bool(entry.get("enabled", True)))
            eid = str(entry.get("id") or "")
            sw.toggled.connect(lambda checked, i=eid, w=sw: self._on_toggle(i, checked, w))
            rl.addWidget(sw)

            self._rows_box.addWidget(row)

        self._rows_box.addStretch(1)

    def _on_toggle(self, entry_id: str, enabled: bool, sw: ToggleSwitch) -> None:
        plugin = self._get_plugin()
        if plugin is None:
            return
        ok, msg = plugin.set_entry_enabled(entry_id, enabled)
        if not ok:
            sw.blockSignals(True)
            sw.setChecked(not enabled)
            sw.blockSignals(False)
        self.toast_requested.emit("Автозагрузка", msg, SVG_CHECK if ok else SVG_INFO)


class CrashDetectiveSubTab(QWidget):
    """Sub-tab «Сбои (Crash Profiler)» + Digital Twin system health summary."""

    toast_requested = Signal(str, str, str)
    _report_ready = Signal(list)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._plugin_mgr: Any = None
        self._auto_scanned = False
        self._rep_q: "queue.SimpleQueue[List[dict]]" = queue.SimpleQueue()
        self._rep_timer = QTimer(self)
        self._rep_timer.setInterval(30)
        self._rep_timer.timeout.connect(self._drain_rep_queue)
        self._report_ready.connect(self._render_report)
        self._build_ui()

    def _drain_rep_queue(self) -> None:
        got = False
        for _ in range(4):
            try:
                items = self._rep_q.get_nowait()
            except queue.Empty:
                break
            got = True
            self._render_report(items)
        if got:
            self._rep_timer.stop()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._auto_scanned:
            self._auto_scanned = True
            QTimer.singleShot(50, self.scan_now)

    def bind_plugin_manager(self, plugin_mgr: Any) -> None:
        self._plugin_mgr = plugin_mgr
        self.refresh_health_summary()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 2, 0, 0)
        root.setSpacing(10)

        # Digital Twin health summary strip
        twin_card = QFrame()
        twin_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        twin_card.setStyleSheet(
            "QFrame { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; }"
        )
        tl = QHBoxLayout(twin_card)
        tl.setContentsMargins(16, 12, 16, 12)
        tl.setSpacing(12)

        t_ico = QLabel()
        t_ico.setPixmap(svg_to_pixmap(SVG_ACTIVITY, "#10B981", 18))
        t_ico.setStyleSheet("background: transparent; border: none;")
        tl.addWidget(t_ico)

        t_info = QVBoxLayout()
        t_info.setSpacing(2)
        t_title = QLabel("Цифровой двойник системы")
        t_title.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 600; background: transparent; border: none;")
        self._twin_lbl = QLabel("Сбор базовой нормы телеметрии (data/health_history.db)...")
        self._twin_lbl.setStyleSheet(
            "color: #A1A1AA; font-family: 'JetBrains Mono', monospace; font-size: 11px; background: transparent; border: none;"
        )
        t_info.addWidget(t_title)
        t_info.addWidget(self._twin_lbl)
        tl.addLayout(t_info, 1)

        root.addWidget(twin_card)

        # Crash Detective header
        hdr_card = QFrame()
        hdr_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        hdr_card.setStyleSheet(
            "QFrame { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; }"
        )
        hl = QHBoxLayout(hdr_card)
        hl.setContentsMargins(16, 12, 16, 12)
        hl.setSpacing(12)

        info = QVBoxLayout()
        info.setSpacing(2)
        title = QLabel("Диагностика сбоев (Event Viewer + Blackbox)")
        title.setStyleSheet("color: #F4F4F5; font-size: 14px; font-weight: 600; background: transparent; border: none;")
        sub = QLabel("Kernel-Power 41, WHEA/BSOD и вылеты приложений (Event ID 1000 / 1001 / 1002)")
        sub.setStyleSheet("color: #71717A; font-size: 11px; background: transparent; border: none;")
        info.addWidget(title)
        info.addWidget(sub)
        hl.addLayout(info, 1)

        self._scan_btn = QPushButton(" Проверить журнал сейчас")
        self._scan_btn.setProperty("variant", "primary")
        self._scan_btn.setFixedHeight(32)
        self._scan_btn.setIcon(create_svg_icon(SVG_SPARKLES, "#FFFFFF", "#FFFFFF", 13))
        self._scan_btn.setIconSize(QSize(13, 13))
        self._scan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._scan_btn.clicked.connect(self.scan_now)
        hl.addWidget(self._scan_btn)

        root.addWidget(hdr_card)

        feed_card = QFrame()
        feed_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        feed_card.setStyleSheet(
            "QFrame { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; }"
        )
        fl = QVBoxLayout(feed_card)
        fl.setContentsMargins(12, 10, 12, 10)

        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        inner = QWidget()
        inner.setStyleSheet("background: transparent;")
        self._feed_box = QVBoxLayout(inner)
        self._feed_box.setContentsMargins(0, 0, 4, 0)
        self._feed_box.setSpacing(8)
        empty = QLabel("Нажмите «Проверить журнал сейчас» для анализа вылетов и аварийных завершений.")
        empty.setStyleSheet("color: #71717A; font-size: 12px; padding: 14px; background: transparent; border: none;")
        self._feed_box.addWidget(empty)
        self._feed_box.addStretch(1)

        scroll.setWidget(inner)
        fl.addWidget(scroll, 1)
        root.addWidget(feed_card, 1)

    def refresh_health_summary(self) -> None:
        if self._plugin_mgr is None:
            return
        twin = self._plugin_mgr.get_plugin_instance("predictive_health")
        if twin is None:
            self._twin_lbl.setText("Плагин «Цифровой двойник» отключён.")
            return
        summary = twin.get_health_summary()
        disk_s = f"{summary.get('disk_c_free_gb')} ГБ" if summary.get("disk_c_free_gb") is not None else "—"
        cpu_t = f"{summary.get('cpu_temp')}°C" if summary.get("cpu_temp") is not None else "—"
        gpu_t = f"{summary.get('gpu_temp')}°C" if summary.get("gpu_temp") is not None else "—"
        self._twin_lbl.setText(
            f"Снимков: {summary.get('samples', 0)} · CPU {cpu_t} · GPU {gpu_t} · Диск C: {disk_s} · {summary.get('status', '')}"
        )

    def scan_now(self) -> None:
        self.refresh_health_summary()
        if self._plugin_mgr is None:
            return
        detective = self._plugin_mgr.get_plugin_instance("crash_detective")
        if detective is None:
            self._render_report([])
            self.toast_requested.emit("Сбои", "Плагин «ИИ-детектив сбоев» отключён.", SVG_INFO)
            return
        self._scan_btn.setEnabled(False)
        self._scan_btn.setText(" Анализ журнала...")
        if not self._rep_timer.isActive():
            self._rep_timer.start()
        detective.scan_now(on_done=lambda items: self._rep_q.put(items))

    def _render_report(self, items: List[dict]) -> None:
        self._scan_btn.setEnabled(True)
        self._scan_btn.setText(" Проверить журнал сейчас")
        while self._feed_box.count():
            it = self._feed_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        if not items:
            lbl = QLabel("Критических сбоев и вылетов приложений в последних записях не найдено.")
            lbl.setStyleSheet("color: #10B981; font-size: 12px; padding: 14px; background: transparent; border: none;")
            self._feed_box.addWidget(lbl)
            self._feed_box.addStretch(1)
            return

        for rec in items:
            card = QFrame()
            card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            card.setStyleSheet(
                "QFrame { background-color: #121217; border: 1px solid #1E1E26; border-radius: 10px; }"
            )
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 12, 14, 12)
            cl.setSpacing(6)

            top = QHBoxLayout()
            top.setSpacing(8)
            dot_col = "#EF4444" if int(rec.get("event_id") or 0) in (41, 1001) else "#F59E0B"
            top.addWidget(_make_dot_badge(f"ID {rec.get('event_id')}", dot_col))
            p_lbl = QLabel(str(rec.get("process") or "Процесс"))
            p_lbl.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 600; background: transparent; border: none;")
            top.addWidget(p_lbl, 1)
            t_lbl = QLabel(str(rec.get("time") or ""))
            t_lbl.setStyleSheet(
                "color: #71717A; font-family: 'JetBrains Mono', monospace; font-size: 10px; background: transparent; border: none;"
            )
            top.addWidget(t_lbl)
            cl.addLayout(top)

            verdict_lbl = QLabel(str(rec.get("verdict") or ""))
            verdict_lbl.setWordWrap(True)
            verdict_lbl.setStyleSheet("color: #D4D4D8; font-size: 12px; background: transparent; border: none;")
            cl.addWidget(verdict_lbl)

            self._feed_box.addWidget(card)

        self._feed_box.addStretch(1)


class PluginsSdkSubTab(QWidget):
    """Sub-tab «Плагины (SDK)» showing installed plugins & AgentSwarm status."""

    toast_requested = Signal(str, str, str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._plugin_mgr: Any = None
        self._agent_swarm: Any = None
        self._build_ui()

    def bind_services(self, plugin_mgr: Any, agent_swarm: Any = None) -> None:
        self._plugin_mgr = plugin_mgr
        self._agent_swarm = agent_swarm
        if plugin_mgr is not None and hasattr(plugin_mgr, "plugins_changed"):
            try:
                plugin_mgr.plugins_changed.connect(self.refresh)
            except Exception:
                pass
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 2, 0, 0)
        root.setSpacing(10)

        hdr = QFrame()
        hdr.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        hdr.setStyleSheet(
            "QFrame { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; }"
        )
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(16, 12, 16, 12)
        hl.setSpacing(10)

        ico = QLabel()
        ico.setPixmap(svg_to_pixmap(SVG_TOOLS, "#8B5CF6", 18))
        ico.setStyleSheet("background: transparent; border: none;")
        hl.addWidget(ico)

        info = QVBoxLayout()
        info.setSpacing(2)
        t = QLabel("Расширения (Noira SDK)")
        t.setStyleSheet("color: #F4F4F5; font-size: 14px; font-weight: 600; background: transparent; border: none;")
        s = QLabel("Изолированные плагины с горячей перезагрузкой поверх шины событий EventBus")
        s.setStyleSheet("color: #71717A; font-size: 11px; background: transparent; border: none;")
        info.addWidget(t)
        info.addWidget(s)
        hl.addLayout(info, 1)

        folder_btn = QPushButton(" Папка plugins/")
        folder_btn.setProperty("variant", "secondary")
        folder_btn.setFixedHeight(30)
        folder_btn.setIcon(create_svg_icon(SVG_FOLDER, "#E4E4E7", "#FFFFFF", 13))
        folder_btn.setIconSize(QSize(13, 13))
        folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        folder_btn.clicked.connect(self._open_plugins_dir)
        hl.addWidget(folder_btn)

        reload_btn = QPushButton(" Перезагрузить плагины")
        reload_btn.setProperty("variant", "primary")
        reload_btn.setFixedHeight(30)
        reload_btn.setIcon(create_svg_icon(SVG_REFRESH, "#FFFFFF", "#FFFFFF", 13))
        reload_btn.setIconSize(QSize(13, 13))
        reload_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        reload_btn.clicked.connect(self._reload_plugins)
        hl.addWidget(reload_btn)

        root.addWidget(hdr)

        # Agent Swarm summary bar
        self._swarm_bar = QFrame()
        self._swarm_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._swarm_bar.setStyleSheet(
            "QFrame { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; }"
        )
        self._swarm_lay = QHBoxLayout(self._swarm_bar)
        self._swarm_lay.setContentsMargins(14, 8, 14, 8)
        self._swarm_lay.setSpacing(8)
        root.addWidget(self._swarm_bar)

        list_card = QFrame()
        list_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        list_card.setStyleSheet(
            "QFrame { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; }"
        )
        lc = QVBoxLayout(list_card)
        lc.setContentsMargins(12, 10, 12, 10)

        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        inner = QWidget()
        inner.setStyleSheet("background: transparent;")
        self._list_box = QVBoxLayout(inner)
        self._list_box.setContentsMargins(0, 0, 4, 0)
        self._list_box.setSpacing(8)
        self._list_box.addStretch(1)

        scroll.setWidget(inner)
        lc.addWidget(scroll, 1)
        root.addWidget(list_card, 1)

    def refresh(self) -> None:
        # Refresh swarm badges
        while self._swarm_lay.count():
            it = self._swarm_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        sw_title = QLabel("Рой агентов:")
        sw_title.setStyleSheet("color: #71717A; font-size: 11px; font-weight: 600; background: transparent; border: none;")
        self._swarm_lay.addWidget(sw_title)
        if self._agent_swarm is not None:
            st = self._agent_swarm.get_status()
            for ag in st.get("agents", []):
                col = "#10B981" if ag.get("active") else "#52525B"
                self._swarm_lay.addWidget(_make_dot_badge(str(ag.get("name")), col))
        self._swarm_lay.addStretch(1)

        # Refresh plugin rows
        while self._list_box.count():
            it = self._list_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        if self._plugin_mgr is None:
            lbl = QLabel("PluginManager ещё не инициализирован.")
            lbl.setStyleSheet("color: #71717A; font-size: 12px; padding: 12px; background: transparent; border: none;")
            self._list_box.addWidget(lbl)
            self._list_box.addStretch(1)
            return

        plugins = self._plugin_mgr.get_plugins()
        if not plugins:
            lbl = QLabel("Плагины в папке plugins/ не найдены.")
            lbl.setStyleSheet("color: #71717A; font-size: 12px; padding: 12px; background: transparent; border: none;")
            self._list_box.addWidget(lbl)
            self._list_box.addStretch(1)
            return

        for rec in plugins:
            card = QFrame()
            card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            card.setStyleSheet(
                "QFrame { background-color: #121217; border: 1px solid #1E1E26; border-radius: 10px; }"
                "QFrame:hover { border-color: #2E2E3A; }"
            )
            rl = QHBoxLayout(card)
            rl.setContentsMargins(16, 12, 16, 12)
            rl.setSpacing(12)

            info = QVBoxLayout()
            info.setSpacing(3)
            top_line = QHBoxLayout()
            top_line.setSpacing(8)
            n_lbl = QLabel(rec.name)
            n_lbl.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 600; background: transparent; border: none;")
            v_lbl = QLabel(f"v{rec.version}")
            v_lbl.setStyleSheet(
                "color: #71717A; font-family: 'JetBrains Mono', monospace; font-size: 10px; background: transparent; border: none;"
            )
            top_line.addWidget(n_lbl)
            top_line.addWidget(v_lbl)
            top_line.addStretch(1)
            info.addLayout(top_line)

            desc = QLabel(rec.description)
            desc.setWordWrap(True)
            desc.setStyleSheet("color: #A1A1AA; font-size: 11px; background: transparent; border: none;")
            info.addWidget(desc)

            if rec.status == "error" and rec.error_message:
                err_lbl = QLabel(f"Ошибка: {rec.error_message}")
                err_lbl.setWordWrap(True)
                err_lbl.setStyleSheet("color: #EF4444; font-size: 11px; background: transparent; border: none;")
                info.addWidget(err_lbl)

            rl.addLayout(info, 1)

            if rec.status == "active":
                badge = _make_dot_badge("Активен", "#10B981")
            elif rec.status == "error":
                badge = _make_dot_badge("Ошибка", "#EF4444")
            else:
                badge = _make_dot_badge("Выключен", "#52525B")
            rl.addWidget(badge)

            sw = ToggleSwitch("")
            sw.setChecked(bool(rec.enabled))
            pid = rec.id
            sw.toggled.connect(lambda checked, i=pid: self._toggle_plugin(i, checked))
            rl.addWidget(sw)

            self._list_box.addWidget(card)

        self._list_box.addStretch(1)

    def _toggle_plugin(self, plugin_id: str, enabled: bool) -> None:
        if self._plugin_mgr is None:
            return
        self._plugin_mgr.set_plugin_enabled(plugin_id, enabled)
        self.toast_requested.emit(
            "Noira SDK",
            f"Плагин «{plugin_id}» {'включён' if enabled else 'отключён'}.",
            SVG_CHECK,
        )

    def _reload_plugins(self) -> None:
        if self._plugin_mgr is None:
            return
        recs = self._plugin_mgr.reload_all()
        self.refresh()
        self.toast_requested.emit(
            "Noira SDK",
            f"Перезагружено плагинов: {len(recs)}.",
            SVG_REFRESH,
        )

    def _open_plugins_dir(self) -> None:
        if self._plugin_mgr is not None:
            _open_folder_in_explorer(Path(self._plugin_mgr.plugins_dir))


class ProBalanceSubTab(QWidget):
    """Sub-tab «ProBalance» (Process Lasso-style CPU/I/O balancer & power plan manager)."""

    toast_requested = Signal(str, str, str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._plugin_mgr: Any = None
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(2000)
        self._refresh_timer.timeout.connect(self.refresh)
        self._build_ui()

    def bind_plugin_manager(self, plugin_mgr: Any) -> None:
        self._plugin_mgr = plugin_mgr
        if plugin_mgr is not None:
            if hasattr(plugin_mgr, "plugins_changed"):
                try:
                    plugin_mgr.plugins_changed.connect(self.refresh)
                except Exception:
                    pass
            eb = getattr(plugin_mgr, "event_bus", None)
            if eb is not None and hasattr(eb, "subscribe"):
                try:
                    eb.subscribe("plugin.state_changed", lambda _e, pl: self._on_bus_state_changed(pl))
                    eb.subscribe("pro_balance.set_enabled", lambda _e, _pl: self.refresh())
                except Exception:
                    pass
        self.refresh()

    def _on_bus_state_changed(self, payload: Any) -> None:
        if isinstance(payload, dict) and payload.get("plugin_id") not in (None, "pro_balance"):
            return
        self.refresh()

    def _get_plugin(self) -> Any:
        if self._plugin_mgr is None:
            return None
        return self._plugin_mgr.get_plugin_instance("pro_balance")

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()
        self._refresh_timer.start()

    def hideEvent(self, event) -> None:
        self._refresh_timer.stop()
        super().hideEvent(event)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 2, 0, 0)
        root.setSpacing(10)

        # 3 compact metric cards
        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        def _card() -> QFrame:
            c = QFrame()
            c.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            c.setStyleSheet(
                "QFrame { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; }"
            )
            return c

        c1 = _card()
        c1l = QHBoxLayout(c1)
        c1l.setContentsMargins(14, 12, 14, 12)
        c1_info = QVBoxLayout()
        c1_t = QLabel("ProBalance")
        c1_t.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 600; background: transparent; border: none;")
        self._status_lbl = QLabel("Активен")
        self._status_lbl.setStyleSheet("color: #10B981; font-size: 11px; background: transparent; border: none;")
        c1_info.addWidget(c1_t)
        c1_info.addWidget(self._status_lbl)
        c1l.addLayout(c1_info, 1)
        self._master_sw = ToggleSwitch("")
        self._master_sw.setChecked(True)
        self._master_sw.toggled.connect(lambda v: self._set_cfg("enabled", v))
        c1l.addWidget(self._master_sw)
        top_row.addWidget(c1, 1)

        c2 = _card()
        c2l = QVBoxLayout(c2)
        c2l.setContentsMargins(14, 12, 14, 12)
        c2_t = QLabel("Погашено фризов за сессию")
        c2_t.setStyleSheet("color: #71717A; font-size: 11px; background: transparent; border: none;")
        self._freezes_val = QLabel("0")
        self._freezes_val.setStyleSheet(
            "color: #F4F4F5; font-family: 'JetBrains Mono', monospace; font-size: 20px; font-weight: 700; background: transparent; border: none;"
        )
        self._last_proc_lbl = QLabel("Последний: —")
        self._last_proc_lbl.setStyleSheet("color: #A1A1AA; font-size: 10px; background: transparent; border: none;")
        c2l.addWidget(c2_t)
        c2l.addWidget(self._freezes_val)
        c2l.addWidget(self._last_proc_lbl)
        top_row.addWidget(c2, 1)

        c3 = _card()
        c3l = QVBoxLayout(c3)
        c3l.setContentsMargins(14, 12, 14, 12)
        c3_t = QLabel("Схема питания Windows")
        c3_t.setStyleSheet("color: #71717A; font-size: 11px; background: transparent; border: none;")
        self._power_lbl = QLabel("Сбалансированная")
        self._power_lbl.setStyleSheet("color: #F4F4F5; font-size: 14px; font-weight: 600; background: transparent; border: none;")
        c3l.addWidget(c3_t)
        c3l.addWidget(self._power_lbl)
        c3l.addStretch(1)
        top_row.addWidget(c3, 1)
        root.addLayout(top_row)

        # Settings card
        cfg_card = _card()
        cfg_lay = QVBoxLayout(cfg_card)
        cfg_lay.setContentsMargins(16, 12, 16, 12)
        cfg_lay.setSpacing(8)

        sw_row = QHBoxLayout()
        sw_row.setSpacing(16)
        self._anti_sw = ToggleSwitch("Anti-Stutter (скачки CPU)")
        self._anti_sw.toggled.connect(lambda v: self._set_cfg("anti_stutter_enabled", v))
        self._throttle_sw = ToggleSwitch("Усыплять свёрнутые окна")
        self._throttle_sw.toggled.connect(lambda v: self._set_cfg("auto_throttle_enabled", v))
        self._power_sw = ToggleSwitch("Авто-схема питания для игр")
        self._power_sw.toggled.connect(lambda v: self._set_cfg("power_switch_enabled", v))
        sw_row.addWidget(self._anti_sw)
        sw_row.addWidget(self._throttle_sw)
        sw_row.addWidget(self._power_sw)
        sw_row.addStretch(1)
        cfg_lay.addLayout(sw_row)

        sl_row = QHBoxLayout()
        sl_row.setSpacing(10)
        sl_lbl = QLabel("Порог CPU для Anti-Stutter:")
        sl_lbl.setStyleSheet("color: #A1A1AA; font-size: 12px; background: transparent; border: none;")
        self._thr_slider = ThinSlider(Qt.Orientation.Horizontal)
        self._thr_slider.setRange(10, 40)
        self._thr_slider.setMaximumWidth(280)
        self._thr_val_lbl = QLabel("18%")
        self._thr_val_lbl.setStyleSheet(
            "color: #F4F4F5; font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 600; background: transparent; border: none;"
        )
        self._thr_slider.valueChanged.connect(self._on_threshold_changed)
        sl_row.addWidget(sl_lbl)
        sl_row.addWidget(self._thr_slider)
        sl_row.addWidget(self._thr_val_lbl)
        sl_row.addStretch(1)
        cfg_lay.addLayout(sl_row)
        root.addWidget(cfg_card)

        # Vertical splitter eliminating empty black gap between lists and live log
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setHandleWidth(6)
        splitter.setChildrenCollapsible(False)
        splitter.setStyleSheet(
            "QSplitter::handle { background: transparent; }"
            "QSplitter::handle:hover { background: #1E1E26; border-radius: 3px; }"
        )

        # 2-column lists (Whitelist / Priority List)
        lists_wrap = QWidget()
        lists_wrap.setStyleSheet("background: transparent;")
        lists_row = QHBoxLayout(lists_wrap)
        lists_row.setContentsMargins(0, 0, 0, 0)
        lists_row.setSpacing(10)
        self._white_box = self._build_list_panel(lists_row, "Белый список (не трогать)", "whitelist")
        self._prio_box = self._build_list_panel(lists_row, "Приоритетный список (High + Питание)", "priority_list")
        splitter.addWidget(lists_wrap)

        # Live console log (last 30 entries)
        log_card = _card()
        ll = QVBoxLayout(log_card)
        ll.setContentsMargins(12, 10, 12, 10)
        ll.setSpacing(6)
        log_hdr = QLabel("Живой журнал действий (последние 30 записей)")
        log_hdr.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600; background: transparent; border: none;")
        ll.addWidget(log_hdr)

        self._log_view = QPlainTextEdit()
        self._log_view.setReadOnly(True)
        self._log_view.setMinimumHeight(110)
        self._log_view.setStyleSheet(
            "QPlainTextEdit { background-color: #000000; color: #D4D4D8; "
            "border: 1px solid #18181D; border-radius: 8px; padding: 8px; "
            "font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 11px; }"
        )
        ll.addWidget(self._log_view, 1)
        splitter.addWidget(log_card)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([280, 190])
        root.addWidget(splitter, 1)

    def _build_list_panel(self, parent_lay: QHBoxLayout, title: str, list_key: str) -> QVBoxLayout:
        card = QFrame()
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        card.setStyleSheet(
            "QFrame { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; }"
        )
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(6)

        hdr = QHBoxLayout()
        lbl = QLabel(title)
        lbl.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 600; background: transparent; border: none;")
        add_btn = QPushButton("+ Добавить .exe")
        add_btn.setProperty("variant", "secondary")
        add_btn.setFixedHeight(26)
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.clicked.connect(lambda _c=False, k=list_key: self._add_exe_prompt(k))
        hdr.addWidget(lbl, 1)
        hdr.addWidget(add_btn)
        cl.addLayout(hdr)

        items_box = QVBoxLayout()
        items_box.setSpacing(4)
        cl.addLayout(items_box)
        cl.addStretch(1)
        parent_lay.addWidget(card, 1)
        return items_box

    def _set_cfg(self, key: str, value: Any) -> None:
        plugin = self._get_plugin()
        if key == "enabled" and self._plugin_mgr is not None:
            if plugin is not None:
                plugin.update_setting("enabled", bool(value))
            try:
                rec = next((r for r in self._plugin_mgr.get_plugins() if r.id == "pro_balance"), None)
                if rec is not None and bool(rec.enabled) != bool(value):
                    self._plugin_mgr.set_plugin_enabled("pro_balance", bool(value))
            except Exception:
                pass
            self.refresh()
            return
        if plugin is None:
            return
        plugin.update_setting(key, value)
        self.refresh()

    def _on_threshold_changed(self, val: int) -> None:
        self._thr_val_lbl.setText(f"{val}%")
        plugin = self._get_plugin()
        if plugin is not None:
            plugin.update_setting("cpu_threshold_pct", int(val))

    def _add_exe_prompt(self, list_key: str) -> None:
        plugin = self._get_plugin()
        if plugin is None:
            return
        name, ok = QInputDialog.getText(self, "Добавить процесс", "Имя файла или подстрока (например, obs64.exe):")
        if ok and name.strip():
            plugin.add_list_item(list_key, name.strip())
            self.refresh()

    def _render_list(self, box: QVBoxLayout, list_key: str, items: List[str]) -> None:
        while box.count():
            it = box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for item in items:
            row = QFrame()
            row.setStyleSheet("QFrame { background: #121217; border: 1px solid #1E1E26; border-radius: 6px; }")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(8, 3, 6, 3)
            lbl = QLabel(item)
            lbl.setStyleSheet(
                "color: #E4E4E7; font-family: 'JetBrains Mono', monospace; font-size: 11px; background: transparent; border: none;"
            )
            rm = QPushButton("×")
            rm.setFixedSize(20, 20)
            rm.setCursor(Qt.CursorShape.PointingHandCursor)
            rm.setStyleSheet(
                "QPushButton { background: transparent; border: none; color: #71717A; font-size: 13px; }"
                "QPushButton:hover { color: #EF4444; }"
            )
            rm.clicked.connect(lambda _c=False, k=list_key, nm=item: self._remove_exe(k, nm))
            rl.addWidget(lbl, 1)
            rl.addWidget(rm)
            box.addWidget(row)

    def _remove_exe(self, list_key: str, exe_name: str) -> None:
        plugin = self._get_plugin()
        if plugin is not None:
            plugin.remove_list_item(list_key, exe_name)
            self.refresh()

    def refresh(self) -> None:
        plugin = self._get_plugin()
        pm_enabled = None
        if self._plugin_mgr is not None:
            try:
                rec = next((r for r in self._plugin_mgr.get_plugins() if r.id == "pro_balance"), None)
                if rec is not None:
                    pm_enabled = bool(rec.enabled)
            except Exception:
                pass
        if plugin is None:
            self._master_sw.blockSignals(True)
            self._master_sw.setChecked(False)
            self._master_sw.blockSignals(False)
            self._status_lbl.setText("Плагин отключён")
            self._status_lbl.setStyleSheet("color: #71717A; font-size: 11px; background: transparent; border: none;")
            self._log_view.setPlainText("Плагин ProBalance отключён в «Утилиты → Плагины».")
            return
        st = plugin.get_state()
        cfg = st.get("config", {})
        enabled = bool(pm_enabled) if pm_enabled is not None else bool(cfg.get("enabled", True))
        if pm_enabled is True and not bool(cfg.get("enabled", True)):
            enabled = True
            plugin.update_setting("enabled", True)
        self._status_lbl.setText("Активен" if enabled else "Выключен")
        self._status_lbl.setStyleSheet(
            f"color: {'#10B981' if enabled else '#71717A'}; font-size: 11px; background: transparent; border: none;"
        )
        for sw, val in (
            (self._master_sw, enabled),
            (self._anti_sw, bool(cfg.get("anti_stutter_enabled", True))),
            (self._throttle_sw, bool(cfg.get("auto_throttle_enabled", True))),
            (self._power_sw, bool(cfg.get("power_switch_enabled", True))),
        ):
            sw.blockSignals(True)
            sw.setChecked(val)
            sw.blockSignals(False)

        thr = int(cfg.get("cpu_threshold_pct", 18))
        self._thr_slider.blockSignals(True)
        self._thr_slider.setValue(thr)
        self._thr_slider.blockSignals(False)
        self._thr_val_lbl.setText(f"{thr}%")

        self._freezes_val.setText(str(st.get("freezes_prevented", 0)))
        self._last_proc_lbl.setText(f"Последний: {st.get('last_throttled', '—')}")
        self._power_lbl.setText(str(st.get("power_scheme", "Сбалансированная")))

        self._render_list(self._white_box, "whitelist", list(cfg.get("whitelist", [])))
        self._render_list(self._prio_box, "priority_list", list(cfg.get("priority_list", [])))

        logs = st.get("logs", [])
        self._log_view.setPlainText("\n".join(logs) if logs else "Событий пока нет — мониторинг работает в фоне.")
