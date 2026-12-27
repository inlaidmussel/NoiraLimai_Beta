"""Noira Command Canvas (Node-OS) — visual OLED node graph builder & EventBus runtime.

Features:
- Infinite #000000 QGraphicsView canvas with subtle #18181D dot grid (24px step).
- Panning (MMB or Space+LMB), cursor-anchored zoom (0.4x..1.8x), Fit/Reset View.
- Collapsible 210px side node palette (click or drag-and-drop onto canvas).
- Living BaseNodeItem cards (Triggers #8B5CF6, Conditions #F59E0B, Actions #10B981)
  with inline ▶ test button, status badge, live RAM reading, and parameter editor.
- BezierEdgeItem connections with 60 FPS glowing light-pulse animation (350-450ms).
- Persistence in data/canvas_scenarios.json & background EventBus trigger execution.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import subprocess
import tempfile
import threading
import time
import uuid
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    import psutil
except Exception:  # pragma: no cover
    psutil = None

from PySide6.QtCore import (
    QEasingCurve,
    QMimeData,
    QPoint,
    QPointF,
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
    QDrag,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from canvas_nodes_extra import (
    EXTRA_NODE_SPECS_RAW,
    FOLDER_PARAMS,
    MULTILINE_PARAMS,
    PARAM_CHOICES,
    PARAM_LABELS,
    CanvasBackgroundWatchers,
    ExecutionContext,
    capture_screen_jpeg_bytes,
    clean_temp_safe,
    execute_pc_power_action,
    is_foreground_fullscreen,
    is_process_running,
    is_time_in_range,
    set_system_volume,
    set_windows_power_plan,
)

from smooth_scroll import SmoothScrollArea
from ui_theme import (
    SVG_CHECK,
    SVG_INFO,
    SVG_PLAY,
    SVG_PLUS,
    SVG_REFRESH,
    SVG_SPARKLES,
    SVG_TRASH,
    ToggleSwitch,
    create_svg_icon,
)

logger = logging.getLogger("NoiraCommandCanvas")

NODE_W = 224.0
NODE_H = 100.0
GRID_STEP = 24
MIME_NODE_TYPE = "application/x-noira-canvas-node"
LEGACY_MIME_NODE_TYPE = "application/x-noira-node-type"


def _snap_node_pos_for_center(scene_pos: QPointF, step: int = GRID_STEP) -> QPointF:
    """Snaps the desired node center to the dot grid and returns its top-left corner."""
    cx = round(scene_pos.x() / step) * step
    cy = round(scene_pos.y() / step) * step
    return QPointF(float(cx - NODE_W / 2.0), float(cy - NODE_H / 2.0))

CAT_COLORS: Dict[str, str] = {
    "trigger": "#8B5CF6",
    "condition": "#F59E0B",
    "action": "#10B981",
}

CAT_LABELS: Dict[str, str] = {
    "trigger": "Триггеры",
    "condition": "Условия / Логика",
    "action": "Действия",
}

BRANCHING_COND_TYPES = {
    "cond_ram",
    "cond_confirm_hud",
    "cond_time_range",
    "cond_process_running",
    "cond_fullscreen",
    "cond_cpu",
    "cond_disk_free",
}

HEAVY_ASYNC_NODE_TYPES = {
    "act_clean_disk",
    "act_power_plan",
    "cond_cpu",
    "cond_delay",
}


@dataclass(frozen=True)
class NodeSpec:
    node_type: str
    category: str  # "trigger" | "condition" | "action"
    title: str
    desc: str
    default_params: Dict[str, Any]


NODE_SPECS: Dict[str, NodeSpec] = {
    # Triggers (#8B5CF6)
    "trigger_manual": NodeSpec(
        "trigger_manual", "trigger", "Кнопка / Хоткей", "Ручной запуск цепочки",
        {"hotkey": "Ctrl+Alt+1"},
    ),
    "trigger_game": NodeSpec(
        "trigger_game", "trigger", "Запуск игры / EXE", "Событие system.game_started",
        {"process": "cs2.exe"},
    ),
    "trigger_timer": NodeSpec(
        "trigger_timer", "trigger", "Таймер / Интервал", "Периодический запуск",
        {"interval_sec": 300},
    ),
    "trigger_telegram_file": NodeSpec(
        "trigger_telegram_file", "trigger", "Входящий файл (TG)", "Событие от AgentCourier",
        {},
    ),
    "trigger_gpu_temp": NodeSpec(
        "trigger_gpu_temp", "trigger", "Температура GPU > N°C", "Событие system.anomaly",
        {"threshold_c": 80},
    ),
    # Conditions (#F59E0B)
    "cond_ram": NodeSpec(
        "cond_ram", "condition", "Если RAM > N%", "Проверка загрузки ОЗУ",
        {"threshold_pct": 70},
    ),
    "cond_delay": NodeSpec(
        "cond_delay", "condition", "Задержка (N сек)", "Пауза перед следующим шагом",
        {"seconds": 2},
    ),
    "cond_confirm_hud": NodeSpec(
        "cond_confirm_hud", "condition", "Подтвердить в HUD", "Запрос подтверждения",
        {"message": "Выполнить цепочку?"},
    ),
    # Actions (#10B981)
    "act_clean_ram": NodeSpec(
        "act_clean_ram", "action", "Очистить кэш RAM", "Освобождение памяти ПК",
        {},
    ),
    "act_music_wave": NodeSpec(
        "act_music_wave", "action", "Включить «Мою волну»", "Запуск потока NoiraMusic",
        {},
    ),
    "act_music_pause": NodeSpec(
        "act_music_pause", "action", "Пауза NoiraMusic", "Остановка текущего трека",
        {},
    ),
    "act_kill_process": NodeSpec(
        "act_kill_process", "action", "Завершить процесс", "Закрытие выбранного EXE",
        {"process": "chrome.exe"},
    ),
    "act_tts": NodeSpec(
        "act_tts", "action", "Озвучить (TTS)", "Голосовое сообщение Ноиры",
        {"text": "Сценарий выполнен"},
    ),
    "act_screenshot_tg": NodeSpec(
        "act_screenshot_tg", "action", "Скриншот → Telegram", "Снимок экрана владельцу",
        {},
    ),
}

for _ex in EXTRA_NODE_SPECS_RAW:
    NODE_SPECS[_ex.node_type] = NodeSpec(
        _ex.node_type, _ex.category, _ex.title, _ex.desc, dict(_ex.default_params)
    )


def _default_storage_path() -> Path:
    return Path(__file__).resolve().parent.parent / "data" / "canvas_scenarios.json"


def build_preset_graph(name: str) -> Dict[str, Any]:
    """Generate a ready-to-edit Node-OS graph matching the 4 preset templates."""
    key = (name or "").lower()
    if "игров" in key:
        nodes = [
            {"id": "n1", "node_type": "trigger_game", "x": -340.0, "y": -50.0, "params": {"process": "cs2.exe"}},
            {"id": "n2", "node_type": "cond_ram", "x": -70.0, "y": -50.0, "params": {"threshold_pct": 65}},
            {"id": "n3", "node_type": "act_clean_ram", "x": 200.0, "y": -115.0, "params": {}},
            {"id": "n4", "node_type": "act_music_pause", "x": 200.0, "y": 25.0, "params": {}},
        ]
        edges = [
            {"id": "e1", "src": "n1", "dst": "n2"},
            {"id": "e2", "src": "n2", "dst": "n3"},
            {"id": "e3", "src": "n1", "dst": "n4"},
        ]
        return {"id": "preset_gaming", "name": "Игровой режим", "active": False, "nodes": nodes, "edges": edges}

    if "ночн" in key:
        nodes = [
            {"id": "n1", "node_type": "trigger_manual", "x": -260.0, "y": -50.0, "params": {"hotkey": "Ctrl+Alt+N"}},
            {"id": "n2", "node_type": "act_music_pause", "x": 10.0, "y": -50.0, "params": {}},
            {"id": "n3", "node_type": "act_tts", "x": 280.0, "y": -50.0, "params": {"text": "Ночной режим активирован"}},
        ]
        edges = [
            {"id": "e1", "src": "n1", "dst": "n2"},
            {"id": "e2", "src": "n2", "dst": "n3"},
        ]
        return {"id": "preset_night", "name": "Ночной режим", "active": False, "nodes": nodes, "edges": edges}

    if "очист" in key:
        nodes = [
            {"id": "n1", "node_type": "trigger_manual", "x": -260.0, "y": -50.0, "params": {"hotkey": "Ctrl+Alt+C"}},
            {"id": "n2", "node_type": "act_kill_process", "x": 10.0, "y": -50.0, "params": {"process": "chrome.exe"}},
            {"id": "n3", "node_type": "act_clean_ram", "x": 280.0, "y": -50.0, "params": {}},
        ]
        edges = [
            {"id": "e1", "src": "n1", "dst": "n2"},
            {"id": "e2", "src": "n2", "dst": "n3"},
        ]
        return {"id": "preset_cleanup", "name": "Очистка перед игрой", "active": False, "nodes": nodes, "edges": edges}

    nodes = [
        {"id": "n1", "node_type": "trigger_manual", "x": -260.0, "y": -50.0, "params": {"hotkey": "Ctrl+Alt+W"}},
        {"id": "n2", "node_type": "act_music_wave", "x": 10.0, "y": -50.0, "params": {}},
        {"id": "n3", "node_type": "act_tts", "x": 280.0, "y": -50.0, "params": {"text": "Рабочее окружение готово"}},
    ]
    edges = [
        {"id": "e1", "src": "n1", "dst": "n2"},
        {"id": "e2", "src": "n2", "dst": "n3"},
    ]
    return {"id": "preset_work", "name": name or "Рабочий старт", "active": False, "nodes": nodes, "edges": edges}


class CanvasStore:
    """JSON persistence for Node-OS graphs (data/canvas_scenarios.json)."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path is not None else _default_storage_path()
        self._scenarios: List[Dict[str, Any]] = []
        self._hidden_templates: List[str] = []
        self._seeded: bool = False
        self.load()

    def load(self) -> List[Dict[str, Any]]:
        file_existed = self.path.exists()
        parsed_ok = False
        try:
            if file_existed:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("scenarios"), list):
                    self._scenarios = raw["scenarios"]
                    self._seeded = bool(raw.get("seeded", True))
                    ht = raw.get("hidden_templates", [])
                    self._hidden_templates = [str(x) for x in ht if str(x).strip()] if isinstance(ht, list) else []
                    parsed_ok = True
                elif isinstance(raw, list):
                    self._scenarios = raw
                    self._seeded = True
                    parsed_ok = True
        except Exception as exc:
            logger.debug("CanvasStore load error: %s", exc)
            self._scenarios = []
            parsed_ok = False

        if (not file_existed or not parsed_ok) or (not self._scenarios and not self._seeded):
            self._scenarios = [
                build_preset_graph("Игровой режим"),
                build_preset_graph("Ночной режим"),
                build_preset_graph("Очистка перед игрой"),
                build_preset_graph("Рабочий старт"),
            ]
            self._seeded = True
            self._hidden_templates = []
            self.save()
        return list(self._scenarios)

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(
                    {
                        "scenarios": self._scenarios,
                        "seeded": True,
                        "hidden_templates": self._hidden_templates,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            os.replace(tmp, self.path)
        except Exception as exc:
            logger.warning("CanvasStore save error: %s", exc)

    def all(self) -> List[Dict[str, Any]]:
        return [dict(s) for s in self._scenarios]

    def get(self, scenario_id: str) -> Optional[Dict[str, Any]]:
        for s in self._scenarios:
            if s.get("id") == scenario_id:
                return s
        return None

    def upsert(self, graph: Dict[str, Any]) -> Dict[str, Any]:
        gid = str(graph.get("id") or "").strip()
        if not gid:
            gid = f"canvas_{uuid.uuid4().hex[:8]}"
            graph["id"] = gid
        for i, existing in enumerate(self._scenarios):
            if existing.get("id") == gid:
                self._scenarios[i] = graph
                self.save()
                return graph
        self._scenarios.append(graph)
        self.save()
        return graph

    def delete(self, scenario_id: str) -> bool:
        target_id = str(scenario_id or "").strip()
        if not target_id:
            return False
        for i, existing in enumerate(self._scenarios):
            if existing.get("id") == target_id:
                removed = self._scenarios.pop(i)
                name = str(removed.get("name") or "").strip()
                if target_id.startswith("preset_") and name and name not in self._hidden_templates:
                    self._hidden_templates.append(name)
                self._seeded = True
                self.save()
                return True
        return False

    def hidden_templates(self) -> List[str]:
        return list(self._hidden_templates)

    def is_template_hidden(self, name: str) -> bool:
        low = str(name or "").strip().lower()
        return any(str(x).strip().lower() == low for x in self._hidden_templates)

    def hide_template(self, name: str) -> bool:
        clean = str(name or "").strip()
        if not clean:
            return False
        changed = False
        if not self.is_template_hidden(clean):
            self._hidden_templates.append(clean)
            changed = True
        before = len(self._scenarios)
        self._scenarios = [
            s for s in self._scenarios
            if not (str(s.get("id") or "").startswith("preset_") and str(s.get("name") or "").strip().lower() == clean.lower())
        ]
        if len(self._scenarios) != before:
            changed = True
        if changed:
            self._seeded = True
            self.save()
        return changed

    def restore_templates(self) -> int:
        preset_names = ("Игровой режим", "Ночной режим", "Очистка перед игрой", "Рабочий старт")
        existing_ids = {str(s.get("id") or "") for s in self._scenarios}
        restored = len(self._hidden_templates)
        self._hidden_templates = []
        for pname in preset_names:
            pg = build_preset_graph(pname)
            if pg["id"] not in existing_ids:
                self._scenarios.append(pg)
                existing_ids.add(pg["id"])
                restored = max(restored, 1)
        self._seeded = True
        self.save()
        return restored


# ---------------------------------------------------------------------------
# Node & Edge Graphics Items
# ---------------------------------------------------------------------------


class _PortDotItem(QGraphicsEllipseItem):
    """Input (left) or output (right: default / true / false) port dot on a node card."""

    def __init__(self, node: "BaseNodeItem", is_output: bool, port_name: str = "default") -> None:
        super().__init__(-6.0, -6.0, 12.0, 12.0, node)
        self.node = node
        self.is_output = is_output
        self.port_name = port_name  # "default" | "true" | "false"
        if is_output and port_name == "true":
            self._accent = QColor("#10B981")
            self.setToolTip("Да (True) · ЛКМ: обычная связь (Да), ПКМ: противоположная (Иначе)")
            y_pos = NODE_H * 0.34
        elif is_output and port_name == "false":
            self._accent = QColor("#EF4444")
            self.setToolTip("Иначе (False) · ЛКМ: Иначе, ПКМ: Да")
            y_pos = NODE_H * 0.72
        else:
            self._accent = QColor(CAT_COLORS.get(node.spec.category, "#8B5CF6"))
            if is_output:
                self.setToolTip("ЛКМ: обычная связь")
            y_pos = NODE_H * 0.5
        self.setAcceptHoverEvents(True)
        self.setBrush(QBrush(QColor("#121217")))
        pen_col = self._accent if (is_output and port_name in ("true", "false")) else QColor("#3F3F4A")
        self._base_pen = QPen(pen_col, 1.6)
        self.setPen(self._base_pen)
        self.setZValue(3)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setPos(NODE_W if is_output else 0.0, y_pos)

    def hoverEnterEvent(self, event) -> None:
        self.setBrush(QBrush(self._accent))
        self.setPen(QPen(QColor("#FFFFFF"), 1.2))
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        self.setBrush(QBrush(QColor("#121217")))
        self.setPen(self._base_pen)
        super().hoverLeaveEvent(event)

    def shape(self) -> QPainterPath:
        # Slightly larger invisible hit target so grabbing ports with LMB/RMB is effortless
        sp = QPainterPath()
        sp.addEllipse(-10.0, -10.0, 20.0, 20.0)
        return sp

    def scene_center(self) -> QPointF:
        return self.mapToScene(QPointF(0.0, 0.0))


class BezierEdgeItem(QGraphicsPathItem):
    """Smooth cubic Bezier wire with 60 FPS light-pulse particle animation and branch port."""

    def __init__(
        self,
        edge_id: str,
        src_node: "BaseNodeItem",
        dst_node: "BaseNodeItem",
        parent=None,
        port_name: str = "default",
    ) -> None:
        super().__init__(parent)
        self.edge_id = edge_id
        self.src_node = src_node
        self.dst_node = dst_node
        self.port_name = str(port_name or "default")
        self._pulse_t: float = -1.0
        self._pulse_color: QColor = QColor("#8B5CF6")
        self._pulse_anim: Optional[QVariantAnimation] = None
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setAcceptHoverEvents(True)
        self._hovered = False
        self.setZValue(0)
        self.update_path()

    def update_path(self) -> None:
        p1 = self.src_node.get_output_port(self.port_name).scene_center()
        p2 = self.dst_node.input_port.scene_center()
        dx = max(54.0, abs(p2.x() - p1.x()) * 0.5)
        c1 = QPointF(p1.x() + dx, p1.y())
        c2 = QPointF(p2.x() - dx, p2.y())
        path = QPainterPath(p1)
        path.cubicTo(c1, c2, p2)
        self.setPath(path)

    def trigger_pulse(
        self,
        color_hex: str = "#8B5CF6",
        duration_ms: int = 400,
        on_arrived: Optional[Callable[[], None]] = None,
    ) -> None:
        if self._pulse_anim is not None:
            try:
                self._pulse_anim.stop()
            except Exception:
                pass
        self._pulse_color = QColor(color_hex)
        anim = QVariantAnimation()
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(max(200, int(duration_ms)))
        anim.setEasingCurve(QEasingCurve.Type.InOutCubic)

        def _step(val: Any) -> None:
            self._pulse_t = float(val)
            self.update()

        def _done() -> None:
            self._pulse_t = -1.0
            self.update()
            if callable(on_arrived):
                on_arrived()

        anim.valueChanged.connect(_step)
        anim.finished.connect(_done)
        self._pulse_anim = anim
        anim.start()

    def hoverEnterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().hoverLeaveEvent(event)

    def boundingRect(self) -> QRectF:
        return super().boundingRect().adjusted(-18.0, -18.0, 18.0, 18.0)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p = self.path()
        if self.isSelected() or self._hovered:
            pen = QPen(QColor("#8B5CF6"), 2.4)
        elif self.port_name == "true":
            pen = QPen(QColor(16, 185, 129, 175), 2.1)
        elif self.port_name == "false":
            pen = QPen(QColor(239, 68, 68, 175), 2.1)
        else:
            pen = QPen(QColor("#2A2A34"), 2.0)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(p)

        if 0.0 <= self._pulse_t <= 1.0:
            pt = p.pointAtPercent(self._pulse_t)
            c = self._pulse_color
            glow = QRadialGradient(pt, 14.0)
            glow.setColorAt(0.0, QColor(c.red(), c.green(), c.blue(), 220))
            glow.setColorAt(0.45, QColor(c.red(), c.green(), c.blue(), 95))
            glow.setColorAt(1.0, QColor(c.red(), c.green(), c.blue(), 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(glow))
            painter.drawEllipse(pt, 14.0, 14.0)

            painter.setBrush(QBrush(QColor("#FFFFFF")))
            painter.drawEllipse(pt, 4.0, 4.0)

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "id": self.edge_id,
            "src": self.src_node.node_id,
            "dst": self.dst_node.node_id,
        }
        if self.port_name in ("true", "false"):
            out["port"] = self.port_name
        return out


class BaseNodeItem(QGraphicsObject):
    """OLED dark node card with inline ▶ button, status text, glow pulse & ports."""

    play_clicked = Signal(object)
    edit_requested = Signal(object)
    moved = Signal(object)

    def __init__(
        self,
        node_id: str,
        node_type: str,
        params: Optional[Dict[str, Any]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.node_id = node_id
        self.node_type = node_type
        self.spec = NODE_SPECS.get(node_type) or NODE_SPECS["trigger_manual"]
        self.params: Dict[str, Any] = dict(self.spec.default_params)
        if params:
            self.params.update(params)

        self._accent = QColor(CAT_COLORS.get(self.spec.category, "#8B5CF6"))
        self._status_text: str = "Готов"
        self._status_color: QColor = QColor("#71717A")
        self._live_hint: str = ""
        self._glow: float = 0.0
        self._glow_anim: Optional[QVariantAnimation] = None
        self._gear_rect = QRectF(NODE_W - 56.0, 9.0, 22.0, 22.0)
        self._play_rect = QRectF(NODE_W - 30.0, 9.0, 22.0, 22.0)
        self._hovered_btn: str = ""  # "" | "gear" | "play"

        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setAcceptHoverEvents(True)
        self.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
        self.setZValue(2)

        self.input_port = _PortDotItem(self, is_output=False)
        self.has_dual_ports = self.node_type in BRANCHING_COND_TYPES
        if self.has_dual_ports:
            self.output_port = _PortDotItem(self, is_output=True, port_name="true")
            self.false_output_port: Optional[_PortDotItem] = _PortDotItem(self, is_output=True, port_name="false")
        else:
            self.output_port = _PortDotItem(self, is_output=True, port_name="default")
            self.false_output_port = None
        self.input_port.setVisible(self.spec.category != "trigger")
        self.edges: List[BezierEdgeItem] = []

    def get_output_port(self, port_name: str = "default") -> _PortDotItem:
        if port_name == "false" and self.false_output_port is not None:
            return self.false_output_port
        return self.output_port

    def boundingRect(self) -> QRectF:
        return QRectF(-8.0, -8.0, NODE_W + 16.0, NODE_H + 16.0)

    def set_status(self, text: str, color_hex: str = "#71717A") -> None:
        self._status_text = text
        self._status_color = QColor(color_hex)
        self.update()

    def set_live_hint(self, text: str) -> None:
        if text != self._live_hint:
            self._live_hint = text
            self.update()

    def flash_glow(self) -> None:
        if self._glow_anim is not None:
            try:
                self._glow_anim.stop()
            except Exception:
                pass
        anim = QVariantAnimation()
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.setDuration(550)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(lambda v: (setattr(self, "_glow", float(v)), self.update()))
        self._glow_anim = anim
        anim.start()

    def _param_summary(self) -> str:
        p = self.params
        nt = self.node_type
        if nt in ("trigger_game", "trigger_game_exit", "cond_process_running"):
            return f"EXE: {p.get('process', 'cs2.exe')}"[:34]
        if nt == "trigger_manual":
            return f"Хоткей: {p.get('hotkey', '—')}"
        if nt == "trigger_timer":
            return f"Каждые {p.get('interval_sec', 300)} сек"
        if nt == "trigger_gpu_temp":
            return f"Порог: > {p.get('threshold_c', 80)}°C"
        if nt == "trigger_new_file":
            return f"{Path(str(p.get('folder') or '')).name or 'Downloads'} · {p.get('mask', '*')}"[:34]
        if nt == "trigger_bot_command":
            return f"Команда: {p.get('command', '/mode')}"
        if nt == "trigger_afk":
            return f"AFK > {p.get('afk_minutes', 10)} мин"
        if nt == "trigger_clipboard":
            flt = str(p.get("filter") or "").strip()
            return f"Фильтр: {flt[:22]}" if flt else "Любой текст → {{clipboard}}"
        if nt == "trigger_device_connected":
            return f"{p.get('device_type', 'Любое')} · {p.get('device_name', '') or 'все'}"[:34]
        if nt == "trigger_schedule":
            return f"{p.get('time_hhmm', '09:00')} · {p.get('days', 'Каждый день')}"[:34]
        if nt == "cond_ram":
            extra = f" · {self._live_hint}" if self._live_hint else ""
            return f"Порог: > {p.get('threshold_pct', 70)}%{extra}"
        if nt == "cond_cpu":
            extra = f" · {self._live_hint}" if self._live_hint else ""
            return f"Порог: > {p.get('threshold_pct', 80)}%{extra}"
        if nt == "cond_time_range":
            return f"{p.get('start_time', '23:00')} — {p.get('end_time', '07:00')}"
        if nt == "cond_disk_free":
            return f"{p.get('drive', 'C:')} < {p.get('min_free_gb', 20)} ГБ"
        if nt == "cond_loop":
            return f"Повторить {p.get('count', 3)}× · пауза {p.get('pause_sec', 1)}с"
        if nt == "cond_delay":
            return f"Пауза: {p.get('seconds', 2)} сек"
        if nt == "cond_confirm_hud":
            return str(p.get("message", "Подтвердить?"))[:28]
        if nt == "act_kill_process":
            return f"Процесс: {p.get('process', 'chrome.exe')}"
        if nt == "act_launch":
            return f"{p.get('launch_mode', 'EXE')}: {str(p.get('target', ''))[:20]}"
        if nt == "act_volume":
            m = str(p.get("volume_mode") or "Уровень %")
            return f"{p.get('volume_target', 'Система')}: {p.get('level', 50)}%" if "%" in m else f"{p.get('volume_target', 'Система')}: {m}"
        if nt == "act_power_plan":
            return str(p.get("power_plan_action", ""))[:32]
        if nt == "act_pc_power":
            return f"{p.get('pc_power_mode', 'Блок')} · {p.get('delay_sec', 10)}с"
        if nt in ("act_send_bot", "act_hud_notify"):
            return str(p.get("text", ""))[:32] or self.spec.desc
        if nt == "act_tts":
            return str(p.get("text", ""))[:30] or "Голосовой вывод"
        return self.spec.desc

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        card_rect = QRectF(0.0, 0.0, NODE_W, NODE_H)

        # Soft arrival/execution glow
        if self._glow > 0.01:
            gc = QColor(self._accent.red(), self._accent.green(), self._accent.blue(), int(95 * self._glow))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(gc))
            painter.drawRoundedRect(card_rect.adjusted(-4, -4, 4, 4), 15.0, 15.0)

        border_col = QColor("#8B5CF6") if self.isSelected() else QColor("#1E1E26")
        if self._glow > 0.25:
            border_col = self._accent
        painter.setBrush(QBrush(QColor("#0B0B0E")))
        painter.setPen(QPen(border_col, 1.3 if (self.isSelected() or self._glow > 0.25) else 1.0))
        painter.drawRoundedRect(card_rect, 12.0, 12.0)

        # Subtle header band
        hdr_path = QPainterPath()
        hdr_path.addRoundedRect(QRectF(0.5, 0.5, NODE_W - 1.0, 38.0), 11.5, 11.5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor("#101016")))
        painter.drawPath(hdr_path)
        painter.setPen(QPen(QColor("#18181D"), 1.0))
        painter.drawLine(QPointF(1.0, 39.0), QPointF(NODE_W - 1.0, 39.0))

        # Accent dot
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(self._accent))
        painter.drawEllipse(QPointF(16.0, 20.0), 4.0, 4.0)

        # Title (elided so it never overlaps the gear & play corner buttons)
        title_rect = QRectF(27.0, 6.0, NODE_W - 88.0, 28.0)
        title_font = QFont("Inter", 9, QFont.Weight.DemiBold)
        painter.setPen(QColor("#F4F4F5"))
        painter.setFont(title_font)
        elided_title = QFontMetrics(title_font).elidedText(
            self.spec.title, Qt.TextElideMode.ElideRight, int(title_rect.width())
        )
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided_title)

        # Inline corner ⚙ settings button
        gear_hover = self._hovered_btn == "gear"
        painter.setBrush(QBrush(QColor("#242430" if gear_hover else "#181820")))
        painter.setPen(QPen(QColor("#8B5CF6" if gear_hover else "#2A2A35"), 1.0))
        painter.drawRoundedRect(self._gear_rect, 6.0, 6.0)
        gc = self._gear_rect.center()
        gear_col = QColor("#FFFFFF" if gear_hover else "#A1A1AA")
        painter.save()
        painter.translate(gc)
        painter.setPen(QPen(gear_col, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for ang in range(0, 360, 45):
            painter.save()
            painter.rotate(ang)
            painter.drawLine(QPointF(0.0, -4.6), QPointF(0.0, -6.2))
            painter.restore()
        painter.setBrush(QBrush(QColor("#242430" if gear_hover else "#181820")))
        painter.drawEllipse(QPointF(0.0, 0.0), 4.0, 4.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(gear_col))
        painter.drawEllipse(QPointF(0.0, 0.0), 1.6, 1.6)
        painter.restore()

        # Inline ▶ test button
        play_hover = self._hovered_btn == "play"
        painter.setBrush(QBrush(QColor("#242430" if play_hover else "#181820")))
        painter.setPen(QPen(QColor("#8B5CF6" if play_hover else "#2A2A35"), 1.0))
        painter.drawRoundedRect(self._play_rect, 6.0, 6.0)
        painter.setPen(QColor("#FFFFFF" if play_hover else "#E4E4E7"))
        painter.setFont(QFont("Segoe UI", 8))
        painter.drawText(self._play_rect, Qt.AlignmentFlag.AlignCenter, "▶")

        # Parameter summary
        painter.setPen(QColor("#A1A1AA"))
        painter.setFont(QFont("Inter", 8))
        painter.drawText(QRectF(14.0, 46.0, NODE_W - 28.0, 22.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._param_summary())

        # Mini status dot + text
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(self._status_color))
        painter.drawEllipse(QPointF(18.0, 81.0), 3.0, 3.0)
        painter.setPen(self._status_color)
        painter.setFont(QFont("JetBrains Mono", 8))
        max_st_w = NODE_W - 68.0 if self.has_dual_ports else NODE_W - 40.0
        painter.drawText(QRectF(27.0, 71.0, max_st_w, 20.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._status_text)

        # Tiny branch labels next to dual condition output ports
        if self.has_dual_ports:
            painter.setFont(QFont("Inter", 7, QFont.Weight.DemiBold))
            painter.setPen(QColor("#10B981"))
            painter.drawText(QRectF(NODE_W - 40.0, NODE_H * 0.34 - 8.0, 31.0, 16.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, "Да")
            painter.setPen(QColor("#EF4444"))
            painter.drawText(QRectF(NODE_W - 48.0, NODE_H * 0.72 - 8.0, 39.0, 16.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, "Иначе")

    def hoverMoveEvent(self, event) -> None:
        pos = event.pos()
        if self._gear_rect.contains(pos):
            nxt = "gear"
            self.setToolTip("Настроить параметры")
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif self._play_rect.contains(pos):
            nxt = "play"
            self.setToolTip("Запустить с этого блока")
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            nxt = ""
            self.setToolTip("")
            self.unsetCursor()
        if nxt != self._hovered_btn:
            self._hovered_btn = nxt
            self.update()
        super().hoverMoveEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        if self._hovered_btn:
            self._hovered_btn = ""
            self.setToolTip("")
            self.unsetCursor()
            self.update()
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self._gear_rect.contains(event.pos()):
                self.edit_requested.emit(self)
                event.accept()
                return
            if self._play_rect.contains(event.pos()):
                self.play_clicked.emit(self)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        self.edit_requested.emit(self)
        event.accept()

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value: Any) -> Any:
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            for e in self.edges:
                e.update_path()
            self.moved.emit(self)
        return super().itemChange(change, value)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.node_id,
            "node_type": self.node_type,
            "x": round(self.pos().x(), 1),
            "y": round(self.pos().y(), 1),
            "params": dict(self.params),
        }


# ---------------------------------------------------------------------------
# Node Parameter Dialog (OLED Dark)
# ---------------------------------------------------------------------------


class _NodeParamsDialog(QDialog):
    def __init__(self, node: BaseNodeItem, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.node = node
        self.setWindowTitle(f"Параметры: {node.spec.title}")
        self.setMinimumWidth(420)
        self.setStyleSheet(
            "QDialog { background: #050507; color: #F4F4F5; border: 1px solid #1E1E26; }"
            "QLabel { color: #A1A1AA; font-size: 12px; background: transparent; }"
            "QLineEdit, QSpinBox, QComboBox, QPlainTextEdit { background: #121217; color: #F4F4F5; "
            "border: 1px solid #22222A; border-radius: 8px; padding: 6px 10px; }"
            "QComboBox QAbstractItemView { background: #121217; color: #F4F4F5; selection-background-color: rgba(139,92,246,0.35); }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)

        hdr = QLabel(node.spec.title)
        hdr.setStyleSheet("color: #F4F4F5; font-size: 14px; font-weight: 600;")
        lay.addWidget(hdr)

        form = QFormLayout()
        form.setSpacing(10)
        self._editors: Dict[str, Any] = {}
        has_text = False
        for k, v in node.params.items():
            label = PARAM_LABELS.get(k, k)
            if isinstance(v, bool):
                sw = ToggleSwitch("")
                sw.setChecked(v)
                self._editors[k] = sw
                form.addRow(label, sw)
            elif k in PARAM_CHOICES:
                cb = QComboBox()
                cb.setEditable(k in ("drive", "days"))
                cb.addItems(PARAM_CHOICES[k])
                cur_s = str(v)
                idx = cb.findText(cur_s)
                if idx >= 0:
                    cb.setCurrentIndex(idx)
                else:
                    cb.setCurrentText(cur_s)
                self._editors[k] = cb
                form.addRow(label, cb)
            elif isinstance(v, int):
                sp = QSpinBox()
                if k == "count":
                    sp.setRange(1, 100)
                elif k in ("level", "threshold_pct"):
                    sp.setRange(0, 100)
                elif k == "delay_sec":
                    sp.setRange(0, 30)
                elif k == "top_k":
                    sp.setRange(1, 10)
                elif k == "max_steps":
                    sp.setRange(1, 40)
                elif k == "afk_minutes":
                    sp.setRange(1, 240)
                else:
                    sp.setRange(0, 86400)
                sp.setValue(v)
                self._editors[k] = sp
                form.addRow(label, sp)
            elif k in FOLDER_PARAMS:
                wrap = QHBoxLayout()
                wrap.setSpacing(6)
                le = QLineEdit(str(v))
                browse_b = QPushButton("...")
                browse_b.setFixedWidth(34)
                browse_b.setProperty("variant", "secondary")
                def _pick_dir(_=False, edit=le) -> None:
                    try:
                        cur = edit.text().strip()
                        init_dir = cur if (cur and Path(cur).exists()) else str(Path.home())
                        chosen = QFileDialog.getExistingDirectory(
                            self,
                            "Выберите папку",
                            init_dir,
                            QFileDialog.Option.DontUseNativeDialog | QFileDialog.Option.ShowDirsOnly,
                        )
                        if chosen:
                            edit.setText(chosen)
                    except Exception as exc:
                        logger.warning("Folder picker error: %s", exc)
                browse_b.clicked.connect(_pick_dir)
                wrap.addWidget(le, 1)
                wrap.addWidget(browse_b)
                self._editors[k] = le
                form.addRow(label, wrap)
            elif k == "process" or (k == "target" and node.node_type == "act_launch"):
                has_text = True
                is_launch = (node.node_type == "act_launch")
                wrap = QHBoxLayout()
                wrap.setSpacing(6)
                le = QLineEdit(str(v))
                tasks_b = QPushButton("Задачи")
                tasks_b.setProperty("variant", "secondary")
                tasks_b.setCursor(Qt.CursorShape.PointingHandCursor)
                tasks_b.setToolTip("Выбрать из списка запущенных задач")
                browse_b = QPushButton("Обзор...")
                browse_b.setProperty("variant", "secondary")
                browse_b.setCursor(Qt.CursorShape.PointingHandCursor)
                browse_b.setToolTip("Выбрать файл через проводник")

                def _pick_task(_=False, edit=le, full=is_launch) -> None:
                    from process_picker_dialog import ProcessPickerDialog
                    dlg_p = ProcessPickerDialog(
                        self,
                        title="Выбор программы для запуска" if full else "Выбор процесса из списка задач",
                        return_full_path=full,
                    )
                    if dlg_p.exec() and dlg_p.selected_value():
                        edit.setText(dlg_p.selected_value())

                def _pick_file(_=False, edit=le, full=is_launch) -> None:
                    try:
                        from process_picker_dialog import path_to_process_name
                        start_dir = str(Path.home())
                        cur_txt = edit.text().strip()
                        if cur_txt:
                            p_cur = Path(cur_txt)
                            if p_cur.is_absolute() and p_cur.parent.exists():
                                start_dir = str(p_cur.parent)
                        elif Path(r"C:\Program Files").exists():
                            start_dir = r"C:\Program Files"
                        # DontUseNativeDialog защищает от зависания/вылета Windows IFileOpenDialog (COM/PySide6 6.12)
                        chosen, _flt = QFileDialog.getOpenFileName(
                            self,
                            "Выберите программу или файл",
                            start_dir,
                            "Программы и ярлыки (*.exe *.bat *.cmd *.lnk *.url);;Все файлы (*.*)",
                            options=QFileDialog.Option.DontUseNativeDialog,
                        )
                        if chosen:
                            edit.setText(chosen if full else path_to_process_name(chosen))
                    except Exception as exc:
                        logger.warning("File picker error: %s", exc)

                tasks_b.clicked.connect(_pick_task)
                browse_b.clicked.connect(_pick_file)
                wrap.addWidget(le, 1)
                wrap.addWidget(tasks_b)
                wrap.addWidget(browse_b)
                self._editors[k] = le
                form.addRow(label, wrap)
            elif k == "file_path":
                has_text = True
                wrap = QHBoxLayout()
                wrap.setSpacing(6)
                le = QLineEdit(str(v))
                browse_b = QPushButton("Обзор...")
                browse_b.setProperty("variant", "secondary")
                browse_b.setCursor(Qt.CursorShape.PointingHandCursor)

                def _pick_any(_=False, edit=le) -> None:
                    try:
                        cur = edit.text().strip()
                        init_dir = str(Path(cur).parent) if (cur and Path(cur).is_absolute() and Path(cur).parent.exists()) else str(Path.home())
                        chosen, _flt = QFileDialog.getOpenFileName(
                            self,
                            "Выберите файл",
                            init_dir,
                            "Все файлы (*.*)",
                            options=QFileDialog.Option.DontUseNativeDialog,
                        )
                        if chosen:
                            edit.setText(chosen)
                    except Exception as exc:
                        logger.warning("Any file picker error: %s", exc)

                browse_b.clicked.connect(_pick_any)
                wrap.addWidget(le, 1)
                wrap.addWidget(browse_b)
                self._editors[k] = le
                form.addRow(label, wrap)
            elif k in MULTILINE_PARAMS:
                has_text = True
                te = QPlainTextEdit(str(v))
                te.setFixedHeight(78)
                self._editors[k] = te
                form.addRow(label, te)
            else:
                has_text = True
                le = QLineEdit(str(v))
                self._editors[k] = le
                form.addRow(label, le)
        if not self._editors:
            lay.addWidget(QLabel("У этого блока нет настраиваемых параметров."))
        else:
            lay.addLayout(form)
            if has_text:
                hint = QLabel("Переменные: {{clipboard}} {{file_path}} {{file_name}} {{process_name}} {{tg_args}} {{last_output}}")
                hint.setWordWrap(True)
                hint.setStyleSheet("color: #71717A; font-size: 10px;")
                lay.addWidget(hint)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel_b = QPushButton("Отмена")
        cancel_b.setProperty("variant", "secondary")
        cancel_b.clicked.connect(self.reject)
        save_b = QPushButton("Сохранить")
        save_b.setProperty("variant", "primary")
        save_b.clicked.connect(self.accept)
        row.addWidget(cancel_b)
        row.addWidget(save_b)
        lay.addLayout(row)

    def get_params(self) -> Dict[str, Any]:
        out = dict(self.node.params)
        for k, w in self._editors.items():
            if isinstance(w, ToggleSwitch):
                out[k] = w.isChecked()
            elif isinstance(w, QComboBox):
                out[k] = w.currentText().strip()
            elif isinstance(w, QSpinBox):
                out[k] = int(w.value())
            elif isinstance(w, QPlainTextEdit):
                out[k] = w.toPlainText().strip()
            elif isinstance(w, QLineEdit):
                out[k] = w.text().strip()
        return out


# ---------------------------------------------------------------------------
# Infinite OLED Graphics View
# ---------------------------------------------------------------------------


class _GhostNodePreviewItem(QGraphicsItem):
    """Lightweight dashed OLED drop-target outline shown while dragging a node over the canvas."""

    def __init__(self, node_type: str = "") -> None:
        super().__init__()
        self._node_type: str = ""
        self._title: str = ""
        self._accent: QColor = QColor("#8B5CF6")
        self.setZValue(100)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
        if node_type:
            self.set_node_type(node_type)

    def set_node_type(self, node_type: str) -> None:
        if node_type == self._node_type:
            return
        self._node_type = node_type
        spec = NODE_SPECS.get(node_type)
        if spec is not None:
            self._title = spec.title
            self._accent = QColor(CAT_COLORS.get(spec.category, "#8B5CF6"))
        else:
            self._title = node_type
            self._accent = QColor("#8B5CF6")
        self.update()

    def boundingRect(self) -> QRectF:
        return QRectF(-4.0, -4.0, NODE_W + 8.0, NODE_H + 8.0)

    def paint(self, painter: QPainter, _option, _widget=None) -> None:
        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            rect = QRectF(0.0, 0.0, NODE_W, NODE_H)
            fill_tint = QColor(self._accent)
            fill_tint.setAlpha(28)
            base_bg = QColor(11, 11, 14, 150)

            path = QPainterPath()
            path.addRoundedRect(rect, 12.0, 12.0)
            painter.fillPath(path, base_bg)
            painter.fillPath(path, fill_tint)

            pen_col = QColor(self._accent)
            pen_col.setAlpha(225)
            pen = QPen(pen_col, 1.8, Qt.PenStyle.DashLine)
            pen.setDashPattern([6.0, 4.0])
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

            dot_col = QColor(self._accent)
            dot_col.setAlpha(220)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(dot_col)
            painter.drawEllipse(QPointF(20.0, NODE_H / 2.0), 4.0, 4.0)

            font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
            painter.setFont(font)
            fm = QFontMetrics(font)
            elided = fm.elidedText(self._title, Qt.TextElideMode.ElideRight, int(NODE_W - 46))
            txt_col = QColor(244, 244, 245, 215)
            painter.setPen(txt_col)
            painter.drawText(
                QRectF(32.0, 0.0, NODE_W - 44.0, NODE_H),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                elided,
            )
        finally:
            painter.restore()


class CommandCanvasView(QGraphicsView):
    """60 FPS dot-grid infinite canvas supporting pan, zoom, drag-connect & drop."""

    node_dropped = Signal(str, float, float)
    graph_changed = Signal()

    def __init__(self, scene: QGraphicsScene, parent: Optional[QWidget] = None) -> None:
        super().__init__(scene, parent)
        self.setObjectName("CommandCanvasView")
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.SmartViewportUpdate)
        self.setCacheMode(QGraphicsView.CacheModeFlag.CacheBackground)
        self.setOptimizationFlag(QGraphicsView.OptimizationFlag.DontAdjustForAntialiasing, True)
        self.setOptimizationFlag(QGraphicsView.OptimizationFlag.DontSavePainterState, True)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("background-color: #000000; border: none;")

        # Предвычисленный тайл 24x24px для мгновенной нативной заливки сетки (без циклов Python на кадр)
        tile = QPixmap(GRID_STEP, GRID_STEP)
        tile.fill(QColor("#000000"))
        tp = QPainter(tile)
        tp.setPen(Qt.PenStyle.NoPen)
        tp.setBrush(QBrush(QColor("#1E1E26")))
        tp.drawEllipse(QPointF(1.0, 1.0), 1.0, 1.0)
        tp.end()
        self._grid_brush = QBrush(tile)

        self._zoom: float = 1.0
        self._panning: bool = False
        self._space_held: bool = False
        self._pan_start: QPointF = QPointF()
        self._wire_src: Optional[BaseNodeItem] = None
        self._wire_src_port: str = "default"
        self._temp_wire: Optional[QGraphicsPathItem] = None
        self._drag_ghost: Optional[_GhostNodePreviewItem] = None
        self._suppress_ctx_menu: bool = False

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        painter.fillRect(rect, self._grid_brush)

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = 1.12 if delta > 0 else (1.0 / 1.12)
        nxt_zoom = self._zoom * factor
        if 0.40 <= nxt_zoom <= 1.80:
            self._zoom = nxt_zoom
            self.scale(factor, factor)

    def fit_reset_view(self) -> None:
        self.resetTransform()
        self._zoom = 1.0
        items_rect = self.scene().itemsBoundingRect()
        if not items_rect.isEmpty():
            self.centerOn(items_rect.center())
        else:
            self.centerOn(0.0, 0.0)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space:
            self._space_held = True
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self._delete_selected()
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space:
            self._space_held = False
            self._panning = False
            self.unsetCursor()
            event.accept()
            return
        super().keyReleaseEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton and self._space_held
        ):
            self._panning = True
            self._pan_start = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
            item = self.itemAt(event.pos())
            if isinstance(item, _PortDotItem) and item.is_output:
                port_name = item.port_name
                if event.button() == Qt.MouseButton.RightButton:
                    self._suppress_ctx_menu = True
                    if item.node.has_dual_ports:
                        port_name = "true" if item.port_name == "false" else "false"
                self._wire_src = item.node
                self._wire_src_port = port_name
                self._temp_wire = QGraphicsPathItem()
                wire_col = "#10B981" if port_name == "true" else ("#EF4444" if port_name == "false" else "#8B5CF6")
                self._temp_wire.setPen(QPen(QColor(wire_col), 2.0, Qt.PenStyle.DashLine))
                self._temp_wire.setZValue(1)
                self.scene().addItem(self._temp_wire)
                self._update_temp_wire(self.mapToScene(event.pos()))
                event.accept()
                return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._panning:
            delta = event.position() - self._pan_start
            self._pan_start = event.position()
            hs = self.horizontalScrollBar()
            vs = self.verticalScrollBar()
            hs.setValue(int(hs.value() - delta.x()))
            vs.setValue(int(vs.value() - delta.y()))
            event.accept()
            return

        if self._temp_wire is not None and self._wire_src is not None:
            self._update_temp_wire(self.mapToScene(event.pos()))
            event.accept()
            return

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._panning:
            self._panning = False
            self.setCursor(Qt.CursorShape.OpenHandCursor if self._space_held else Qt.CursorShape.ArrowCursor)
            event.accept()
            return

        if self._temp_wire is not None and self._wire_src is not None:
            end_item = self.itemAt(event.pos())
            target_node: Optional[BaseNodeItem] = None
            if isinstance(end_item, _PortDotItem) and not end_item.is_output:
                target_node = end_item.node
            elif isinstance(end_item, BaseNodeItem) and end_item.spec.category != "trigger":
                target_node = end_item
            if target_node is not None and target_node is not self._wire_src:
                self._connect_nodes(self._wire_src, target_node, port_name=self._wire_src_port)
            self.scene().removeItem(self._temp_wire)
            self._temp_wire = None
            self._wire_src = None
            self._wire_src_port = "default"
            if self._suppress_ctx_menu:
                QTimer.singleShot(60, lambda: setattr(self, "_suppress_ctx_menu", False))
            event.accept()
            return

        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:
        if self._suppress_ctx_menu:
            self._suppress_ctx_menu = False
            event.accept()
            return
        item = self.itemAt(event.pos())
        if isinstance(item, BezierEdgeItem):
            menu = QMenu(self)
            menu.setStyleSheet(
                "QMenu { background: #121217; color: #F4F4F5; border: 1px solid #22222A; border-radius: 8px; padding: 4px; }"
                "QMenu::item { padding: 6px 14px; border-radius: 6px; }"
                "QMenu::item:selected { background: rgba(139, 92, 246, 0.22); }"
            )
            flip = None
            if item.src_node.has_dual_ports:
                target_lbl = "Иначе (False)" if item.port_name != "false" else "Да (True)"
                flip = menu.addAction(f"Переключить на «{target_lbl}»")
            rm = menu.addAction("Удалить связь")
            act = menu.exec(event.globalPos())
            if flip is not None and act == flip:
                item.port_name = "false" if item.port_name != "false" else "true"
                item.update_path()
                item.update()
                self.graph_changed.emit()
            elif act == rm:
                self._remove_edge(item)
            return
        if isinstance(item, BaseNodeItem):
            menu = QMenu(self)
            menu.setStyleSheet(
                "QMenu { background: #121217; color: #F4F4F5; border: 1px solid #22222A; border-radius: 8px; padding: 4px; }"
                "QMenu::item { padding: 6px 14px; border-radius: 6px; }"
                "QMenu::item:selected { background: rgba(139, 92, 246, 0.22); }"
            )
            ed = menu.addAction("Настроить параметры")
            rm = menu.addAction("Удалить блок")
            act = menu.exec(event.globalPos())
            if act == ed:
                item.edit_requested.emit(item)
            elif act == rm:
                self._remove_node(item)
            return
        super().contextMenuEvent(event)

    def _extract_mime_node_type(self, mime: Optional[QMimeData]) -> Optional[str]:
        if mime is None:
            return None
        fmt = MIME_NODE_TYPE if mime.hasFormat(MIME_NODE_TYPE) else (
            LEGACY_MIME_NODE_TYPE if mime.hasFormat(LEGACY_MIME_NODE_TYPE) else None
        )
        if fmt is None:
            return None
        raw = bytes(mime.data(fmt)).decode("utf-8", errors="ignore").strip()
        if not raw or raw not in NODE_SPECS:
            return None
        return raw

    def _show_drag_ghost(self, node_type: str, scene_pos: QPointF) -> None:
        sc = self.scene()
        if sc is None:
            return
        snapped = _snap_node_pos_for_center(scene_pos)
        ghost = self._drag_ghost
        try:
            in_scene = ghost is not None and ghost.scene() is sc
        except RuntimeError:
            ghost = None
            in_scene = False
        if not in_scene:
            ghost = _GhostNodePreviewItem(node_type)
            sc.addItem(ghost)
            self._drag_ghost = ghost
        else:
            ghost.set_node_type(node_type)
        ghost.setPos(snapped)
        ghost.setVisible(True)

    def _hide_drag_ghost(self) -> None:
        ghost = self._drag_ghost
        self._drag_ghost = None
        if ghost is None:
            return
        try:
            sc = ghost.scene()
            if sc is not None:
                sc.removeItem(ghost)
        except RuntimeError:
            pass

    def hideEvent(self, event) -> None:
        self._hide_drag_ghost()
        super().hideEvent(event)

    def dragEnterEvent(self, event) -> None:
        try:
            node_type = self._extract_mime_node_type(event.mimeData())
            if node_type is not None:
                scene_pos = self.mapToScene(event.position().toPoint())
                self._show_drag_ghost(node_type, scene_pos)
                event.setDropAction(Qt.DropAction.CopyAction)
                event.acceptProposedAction()
                return
            self._hide_drag_ghost()
            event.ignore()
        except Exception:
            logger.exception("CommandCanvasView.dragEnterEvent failed")
            self._hide_drag_ghost()
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        try:
            node_type = self._extract_mime_node_type(event.mimeData())
            if node_type is not None:
                scene_pos = self.mapToScene(event.position().toPoint())
                self._show_drag_ghost(node_type, scene_pos)
                event.setDropAction(Qt.DropAction.CopyAction)
                event.acceptProposedAction()
                return
            self._hide_drag_ghost()
            event.ignore()
        except Exception:
            logger.exception("CommandCanvasView.dragMoveEvent failed")
            self._hide_drag_ghost()
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._hide_drag_ghost()
        event.accept()

    def dropEvent(self, event) -> None:
        try:
            node_type = self._extract_mime_node_type(event.mimeData())
            if node_type is not None:
                scene_pos = self.mapToScene(event.position().toPoint())
                snapped = _snap_node_pos_for_center(scene_pos)
                self._hide_drag_ghost()
                self.node_dropped.emit(node_type, snapped.x(), snapped.y())
                event.setDropAction(Qt.DropAction.CopyAction)
                event.acceptProposedAction()
                return
            event.ignore()
        except Exception:
            logger.exception("CommandCanvasView.dropEvent failed")
            event.ignore()
        finally:
            self._hide_drag_ghost()

    def _update_temp_wire(self, p2: QPointF) -> None:
        if self._wire_src is None or self._temp_wire is None:
            return
        p1 = self._wire_src.get_output_port(self._wire_src_port).scene_center()
        dx = max(48.0, abs(p2.x() - p1.x()) * 0.5)
        path = QPainterPath(p1)
        path.cubicTo(QPointF(p1.x() + dx, p1.y()), QPointF(p2.x() - dx, p2.y()), p2)
        self._temp_wire.setPath(path)

    def _connect_nodes(self, src: BaseNodeItem, dst: BaseNodeItem, port_name: str = "default") -> Optional[BezierEdgeItem]:
        eff_port = port_name if src.has_dual_ports else "default"
        for e in src.edges:
            if e.src_node is src and e.dst_node is dst and e.port_name == eff_port:
                return e
        edge = BezierEdgeItem(f"e_{uuid.uuid4().hex[:6]}", src, dst, port_name=eff_port)
        src.edges.append(edge)
        dst.edges.append(edge)
        self.scene().addItem(edge)
        self.graph_changed.emit()
        return edge

    def _remove_edge(self, edge: BezierEdgeItem) -> None:
        if edge in edge.src_node.edges:
            edge.src_node.edges.remove(edge)
        if edge in edge.dst_node.edges:
            edge.dst_node.edges.remove(edge)
        self.scene().removeItem(edge)
        self.graph_changed.emit()

    def _remove_node(self, node: BaseNodeItem) -> None:
        for e in list(node.edges):
            self._remove_edge(e)
        self.scene().removeItem(node)
        self.graph_changed.emit()

    def _delete_selected(self) -> None:
        for item in list(self.scene().selectedItems()):
            if isinstance(item, BezierEdgeItem):
                self._remove_edge(item)
            elif isinstance(item, BaseNodeItem):
                self._remove_node(item)


# ---------------------------------------------------------------------------
# Side Palette Draggable Item
# ---------------------------------------------------------------------------


class _PaletteNodeButton(QFrame):
    clicked = Signal(str)

    def __init__(self, spec: NodeSpec, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.spec = spec
        self._drag_start_pos: Optional[QPoint] = None
        self._was_dragged: bool = False
        self._pressed: bool = False
        self._hovered: bool = False
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("QFrame { background: transparent; border: none; }")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(8)

        dot = QLabel()
        dot.setFixedSize(7, 7)
        dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        col = CAT_COLORS.get(spec.category, "#8B5CF6")
        dot.setStyleSheet(f"background-color: {col}; border-radius: 3px; border: none;")
        lay.addWidget(dot)

        lbl = QLabel(spec.title)
        lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lbl.setStyleSheet("color: #E4E4E7; font-size: 11px; font-weight: 500; background: transparent; border: none;")
        lay.addWidget(lbl, 1)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        if self._pressed:
            bg = QColor("#1C1C26")
            bd = QColor("#8B5CF6")
        elif self._hovered:
            bg = QColor("#181820")
            bd = QColor("#2E2E3A")
        else:
            bg = QColor("#121217")
            bd = QColor("#1E1E26")
        painter.setBrush(bg)
        painter.setPen(QPen(bd, 1.0))
        painter.drawRoundedRect(rect, 8.0, 8.0)
        painter.end()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def _set_pressed_visual(self, pressed: bool) -> None:
        if self._pressed == pressed:
            return
        self._pressed = pressed
        self.update()

    def _build_drag_pixmap(self) -> QPixmap:
        """Captures the button via grab() into a translucent (0.85) QPixmap for QDrag."""
        src = self.grab()
        if src.isNull():
            return src
        dpr = float(src.devicePixelRatio() or 1.0)
        out = QPixmap(src.size())
        out.setDevicePixelRatio(dpr)
        out.fill(Qt.GlobalColor.transparent)
        painter = QPainter(out)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setOpacity(0.85)
        painter.drawPixmap(0, 0, src)
        painter.end()
        return out

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.position().toPoint()
            self._was_dragged = False
            self._set_pressed_visual(True)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (
            self._drag_start_pos is not None
            and bool(event.buttons() & Qt.MouseButton.LeftButton)
        ):
            pos = event.position().toPoint()
            if (pos - self._drag_start_pos).manhattanLength() >= QApplication.startDragDistance():
                drag_start = self._drag_start_pos
                self._drag_start_pos = None
                self._was_dragged = True
                self._set_pressed_visual(False)
                self._hovered = False
                try:
                    logger.debug("Palette QDrag start: %s", self.spec.node_type)
                    drag = QDrag(self)
                    mime = QMimeData()
                    mime.setData(MIME_NODE_TYPE, self.spec.node_type.encode("utf-8"))
                    drag.setMimeData(mime)

                    pm = self._build_drag_pixmap()
                    if not pm.isNull():
                        drag.setPixmap(pm)
                        dpr = float(pm.devicePixelRatio() or 1.0)
                        w_log = pm.width() / dpr
                        h_log = pm.height() / dpr
                        hx = max(0, min(int(round(w_log)) - 1, drag_start.x()))
                        hy = max(0, min(int(round(h_log)) - 1, drag_start.y()))
                        drag.setHotSpot(QPoint(hx, hy))

                    drag.exec(Qt.DropAction.CopyAction)
                except Exception:
                    logger.exception("Palette QDrag failed for %s", self.spec.node_type)
                finally:
                    self._drag_start_pos = None
                    self._set_pressed_visual(False)
                    self._hovered = False
                    self.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
                    self.setCursor(Qt.CursorShape.OpenHandCursor)
                    self.update()
                event.accept()
                return
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            should_click = (
                not self._was_dragged
                and self._drag_start_pos is not None
                and (pos - self._drag_start_pos).manhattanLength() < QApplication.startDragDistance()
            )
            self._drag_start_pos = None
            self._was_dragged = False
            self._set_pressed_visual(False)
            if should_click:
                self.clicked.emit(self.spec.node_type)
            event.accept()
            return
        super().mouseReleaseEvent(event)


# ---------------------------------------------------------------------------
# Background EventBus Runtime + Visual Executor
# ---------------------------------------------------------------------------


class CanvasRuntime:
    """Executes canvas graphs visually (with light pulses & {{...}} ctx) or headless via EventBus."""

    def __init__(self, store: CanvasStore, parent_widget: Optional[QWidget] = None) -> None:
        self.store = store
        self.parent_widget = parent_widget
        self.context: Dict[str, Any] = {}
        self._unsubs: List[Callable[[], None]] = []
        self._timer_objects: List[QTimer] = []
        self._watchers = CanvasBackgroundWatchers(self, parent=parent_widget)

    def bind_context(self, context: Dict[str, Any]) -> None:
        self.context = dict(context or {})
        self.register_background_triggers()

    def unregister_background_triggers(self) -> None:
        for unsub in self._unsubs:
            try:
                unsub()
            except Exception:
                pass
        self._unsubs.clear()
        for t in self._timer_objects:
            try:
                t.stop()
                t.deleteLater()
            except Exception:
                pass
        self._timer_objects.clear()
        self._watchers.stop_all()

    def register_background_triggers(self) -> None:
        self.unregister_background_triggers()
        bus = self.context.get("event_bus")
        graphs = self.store.all()
        if bus is not None:
            for graph in graphs:
                if not graph.get("active", False):
                    continue
                for n in graph.get("nodes", []):
                    ntype = n.get("node_type")
                    params = n.get("params") or {}
                    if ntype == "trigger_game":
                        target_proc = str(params.get("process") or "").lower().strip()
                        def _on_game(_ev, pl, g=graph, tp=target_proc):
                            proc = str(pl.get("process") or "").lower()
                            if not tp or tp in proc:
                                self.execute_graph_headless(g, ctx=ExecutionContext({"process_name": str(pl.get("process") or "")}))
                        self._unsubs.append(bus.subscribe("system.game_started", _on_game))
                    elif ntype == "trigger_telegram_file":
                        def _on_tg_file(_e, pl, g=graph):
                            fp = str(pl.get("saved_to") or pl.get("path") or "")
                            self.execute_graph_headless(g, ctx=ExecutionContext({"file_path": fp}))
                        self._unsubs.append(bus.subscribe("courier.file_sorted", _on_tg_file))
                    elif ntype == "trigger_gpu_temp":
                        self._unsubs.append(bus.subscribe("system.anomaly", lambda _e, pl, g=graph: (
                            "gpu" in str(pl.get("kind") or "").lower() and self.execute_graph_headless(g, ctx=ExecutionContext())
                        )))
                    elif ntype == "trigger_timer" and not os.environ.get("PYTEST_CURRENT_TEST"):
                        sec = max(10, int(params.get("interval_sec") or 300))
                        t = QTimer(self.parent_widget)
                        t.setInterval(sec * 1000)
                        t.timeout.connect(lambda g=graph: self.execute_graph_headless(g, ctx=ExecutionContext()))
                        t.start()
                        self._timer_objects.append(t)
        extra_unsubs = self._watchers.register_for_graphs(graphs, bus)
        self._unsubs.extend(extra_unsubs)

    def execute_node_action(
        self,
        node_type: str,
        params: Dict[str, Any],
        ctx: Optional[ExecutionContext] = None,
    ) -> Tuple[bool, str]:
        """Execute a single trigger, condition, or action node safely."""
        if ctx is None:
            ctx = ExecutionContext()
        if ctx.stop_requested:
            return False, "Остановлено"

        if node_type.startswith("trigger_"):
            if node_type == "trigger_clipboard":
                ctx.snapshot_clipboard()
            return True, "Триггер"

        # --- Conditions / Logic ---
        if node_type == "cond_ram":
            thr = float(params.get("threshold_pct") or 70)
            if psutil is None:
                return True, "RAM check skip"
            cur = float(psutil.virtual_memory().percent)
            ok = cur >= thr
            ctx.last_condition_result = ok
            return ok, f"RAM {cur:.0f}% {'>=' if ok else '<'} {thr:.0f}%"

        if node_type == "cond_cpu":
            thr = float(params.get("threshold_pct") or 80)
            if psutil is None:
                return True, "CPU check skip"
            cur = float(psutil.cpu_percent(interval=0.2))
            ok = cur >= thr
            ctx.last_condition_result = ok
            return ok, f"CPU {cur:.0f}% {'>=' if ok else '<'} {thr:.0f}%"

        if node_type == "cond_time_range":
            s_t = str(params.get("start_time") or "23:00")
            e_t = str(params.get("end_time") or "07:00")
            ok = is_time_in_range(s_t, e_t)
            ctx.last_condition_result = ok
            return ok, f"{s_t}-{e_t}: {'Да' if ok else 'Нет'}"

        if node_type == "cond_process_running":
            p_raw = ctx.render(params.get("process") or "")
            ok, found = is_process_running(p_raw)
            if found:
                ctx.set("process_name", found)
            ctx.last_condition_result = ok
            return ok, (f"Запущен: {found}"[:24] if ok else "Не запущен")

        if node_type == "cond_fullscreen":
            ok, proc = is_foreground_fullscreen()
            if proc:
                ctx.set("process_name", proc)
            ctx.last_condition_result = ok
            return ok, ("Fullscreen: Да" if ok else "Fullscreen: Нет")

        if node_type == "cond_disk_free":
            drv = str(params.get("drive") or "C:").strip()
            if len(drv) == 1:
                drv += ":"
            root_path = drv if drv.endswith(("\\", "/")) else drv + "\\"
            min_gb = float(params.get("min_free_gb") or 20)
            try:
                import shutil as _sh
                free_gb = _sh.disk_usage(root_path).free / (1024.0 ** 3)
                ok = free_gb < min_gb
                ctx.last_condition_result = ok
                return ok, f"{drv} {free_gb:.1f} ГБ {'<' if ok else '>='} {min_gb:.0f}"
            except Exception as exc:
                ctx.last_condition_result = False
                return False, f"Диск: {exc}"[:24]

        if node_type == "cond_else":
            return True, "Иначе"

        if node_type == "cond_loop":
            cnt = max(1, min(100, int(params.get("count") or 1)))
            return True, f"Цикл: {cnt}×"

        if node_type == "cond_delay":
            secs = max(0, min(300, int(params.get("seconds") or 1)))
            end_t = time.monotonic() + secs
            while time.monotonic() < end_t:
                if ctx.stop_requested:
                    return False, "Прервано"
                time.sleep(min(0.1, max(0.01, end_t - time.monotonic())))
            return True, f"Пауза {secs}с"

        if node_type == "cond_confirm_hud":
            msg = ctx.render(params.get("message") or "Подтвердите действие")
            bus = self.context.get("event_bus")
            if bus is not None:
                bus.publish("guard.notify_request", {
                    "source": "CommandCanvas",
                    "title": "Подтверждение сценария",
                    "message": msg,
                })
            ctx.last_condition_result = True
            return True, "Запрошено в HUD"

        # --- Actions ---
        if node_type == "act_clean_ram":
            ae = self.context.get("action_engine")
            if ae is not None and hasattr(ae, "clean_memory"):
                try:
                    res = ae.clean_memory()
                    msg = str(res.get("message", "RAM очищена")) if isinstance(res, dict) else "RAM очищена"
                    ctx.set("last_output", msg)
                    return True, msg
                except Exception as exc:
                    return False, str(exc)
            return True, "Очистка RAM выполнена"

        if node_type == "act_clean_disk":
            ok, msg = clean_temp_safe()
            ctx.set("last_output", msg)
            return ok, msg

        if node_type == "act_music_wave":
            ctrl = self.context.get("music_ctrl")
            if ctrl is not None and hasattr(ctrl, "start_wave"):
                try:
                    ctrl.start_wave()
                    return True, "Волна запущена"
                except Exception as exc:
                    return False, str(exc)
            return True, "Команда «Моя волна»"

        if node_type == "act_music_pause":
            ctrl = self.context.get("music_ctrl")
            if ctrl is not None and hasattr(ctrl, "pause"):
                try:
                    ctrl.pause()
                    return True, "Музыка на паузе"
                except Exception as exc:
                    return False, str(exc)
            return True, "Пауза NoiraMusic"

        if node_type == "act_volume":
            target = str(params.get("volume_target") or "Система Windows")
            vmode = str(params.get("volume_mode") or "Уровень %")
            lvl = max(0, min(100, int(params.get("level") if params.get("level") is not None else 50)))
            if "noira" in target.lower() or "музык" in target.lower():
                ctrl = self.context.get("music_ctrl")
                bus = self.context.get("event_bus")
                if bus is not None:
                    bus.publish("music.set_volume", {"mode": vmode, "level": lvl})
                elif ctrl is not None:
                    try:
                        if "unmute" in vmode.lower():
                            if getattr(ctrl, "is_muted", False) and hasattr(ctrl, "toggle_mute"):
                                ctrl.toggle_mute()
                        elif "mute" in vmode.lower():
                            if not getattr(ctrl, "is_muted", False) and hasattr(ctrl, "toggle_mute"):
                                ctrl.toggle_mute()
                        elif hasattr(ctrl, "set_volume"):
                            ctrl.set_volume(lvl)
                    except Exception:
                        pass
                return True, f"Музыка: {lvl}%" if "%" in vmode else f"Музыка: {vmode}"
            return set_system_volume(vmode, lvl)

        if node_type == "act_power_plan":
            act = str(params.get("power_plan_action") or "Макс. производительность")
            if "probalance" in act.lower():
                enabled = "вкл" in act.lower()
                bus = self.context.get("event_bus")
                if bus is not None:
                    bus.publish("pro_balance.set_enabled", {"enabled": enabled})
                return True, f"ProBalance: {'Вкл' if enabled else 'Выкл'}"
            return set_windows_power_plan(act)

        if node_type == "act_launch":
            lmode = str(params.get("launch_mode") or "EXE / файл")
            tgt = ctx.render(params.get("target") or "").strip()
            hidden = bool(params.get("hidden_window", False))
            if not tgt:
                return False, "Не указан путь/команда"
            try:
                if "url" in lmode.lower():
                    webbrowser.open(tgt)
                    return True, "URL открыт"
                if "cmd" in lmode.lower() or "powershell" in lmode.lower():
                    import sys as _sys
                    _proj_root = str(Path(__file__).resolve().parent.parent)
                    if _proj_root not in _sys.path:
                        _sys.path.insert(0, _proj_root)
                    from shared.process_utils import (
                        launch_no_shell,
                        resolve_windows_unquoted_executable,
                        split_command_args,
                    )
                    args = resolve_windows_unquoted_executable(
                        split_command_args(tgt, reject_shell_operators=True)
                    )
                    if not args:
                        return False, "Пустая команда"
                    flags = 0x08000000 if (os.name == "nt" and hidden) else 0
                    launch_no_shell(args, creationflags=flags)
                    return True, "Команда запущена"
                if os.name == "nt":
                    os.startfile(tgt)  # type: ignore[attr-defined]
                else:
                    subprocess.Popen([tgt])
                return True, "Запущено"
            except Exception as exc:
                return False, str(exc)[:24]

        if node_type == "act_pc_power":
            mode = str(params.get("pc_power_mode") or "Заблокировать")
            delay = int(params.get("delay_sec") if params.get("delay_sec") is not None else 10)
            return execute_pc_power_action(mode, delay_sec=delay, event_bus=self.context.get("event_bus"))

        if node_type == "act_kill_process":
            target = ctx.render(params.get("process") or "").strip().lower()
            if not target:
                return False, "Не указан процесс"
            if target in ("explorer.exe", "csrss.exe", "winlogon.exe", "system", "lsass.exe"):
                return False, "Системный процесс защищён"
            killed = 0
            if psutil is not None:
                for p in psutil.process_iter(attrs=["name"]):
                    try:
                        if str(p.info.get("name") or "").lower() == target:
                            p.terminate()
                            killed += 1
                    except Exception:
                        pass
            return True, f"Закрыто: {killed}"

        if node_type == "act_tts":
            text = ctx.render(params.get("text") or "Сценарий выполнен").strip()
            tts_fn = self.context.get("tts_callback")
            if callable(tts_fn):
                try:
                    tts_fn(text)
                except Exception:
                    pass
            bus = self.context.get("event_bus")
            if bus is not None:
                bus.publish("guard.notify_request", {
                    "source": "CommandCanvas",
                    "title": "Озвучка (TTS)",
                    "message": text,
                })
            ctx.set("last_output", text)
            return True, "Озвучено"

        if node_type == "act_hud_notify":
            title = ctx.render(params.get("title") or "Сценарий").strip()
            text = ctx.render(params.get("text") or "").strip() or ctx.render("{{last_output}}")
            sev_map = {"инфо": "info", "успех": "success", "предупреждение": "warning", "ошибка": "error"}
            sev = sev_map.get(str(params.get("severity") or "Инфо").strip().lower(), "info")
            dur = max(2, min(30, int(params.get("duration_sec") or 6)))
            bus = self.context.get("event_bus")
            if bus is not None:
                bus.publish("hud.notify", {
                    "source": "CommandCanvas",
                    "title": title,
                    "message": text,
                    "severity": sev,
                    "duration_sec": dur,
                })
            ctx.set("last_output", text)
            return True, "HUD уведомление"

        if node_type == "act_send_bot":
            ch = str(params.get("bot_channel") or "Telegram").strip().lower()
            text = ctx.render(params.get("text") or "").strip()
            fpath = ctx.render(params.get("file_path") or "").strip()
            bus = self.context.get("event_bus")
            if bus is not None:
                bus.publish("courier.send_text_request", {
                    "channel": "discord" if "disc" in ch else "telegram",
                    "text": text,
                    "path": fpath,
                })
            ctx.set("last_output", text)
            return True, f"→ {'Discord' if 'disc' in ch else 'Telegram'}"

        if node_type == "act_screenshot_tg":
            try:
                screen = QGuiApplication.primaryScreen()
                if screen is None:
                    return False, "Экран не найден"
                pix = screen.grabWindow(0)
                fp = Path(tempfile.gettempdir()) / "noira_canvas_screenshot.png"
                pix.save(str(fp), "PNG")
                ctx.set("file_path", str(fp))
                bus = self.context.get("event_bus")
                if bus is not None:
                    bus.publish("courier.send_file_request", {"path": str(fp), "caption": "Скриншот сценария"})
                return True, "Отправлено в Telegram"
            except Exception as exc:
                return False, str(exc)

        return True, "OK"

    def execute_graph_headless(self, graph: Dict[str, Any], ctx: Optional[ExecutionContext] = None) -> ExecutionContext:
        """Run a graph in background with {{...}} context, True/False branching, cond_else, and loops."""
        run_ctx = ctx if ctx is not None else ExecutionContext()
        nodes = {n["id"]: n for n in graph.get("nodes", []) if "id" in n}
        adj: Dict[str, List[Dict[str, Any]]] = {}
        has_incoming = set()
        for e in graph.get("edges", []):
            adj.setdefault(e["src"], []).append(e)
            has_incoming.add(e["dst"])
        starts = [nid for nid, n in nodes.items() if str(n.get("node_type", "")).startswith("trigger_") or nid not in has_incoming]
        visited: set = set()

        def _walk(nid: str, allow_reenter: bool = False) -> None:
            if run_ctx.stop_requested or nid not in nodes:
                return
            if not allow_reenter and nid in visited:
                return
            visited.add(nid)
            n = nodes[nid]
            nt = str(n.get("node_type") or "")
            params = dict(n.get("params") or {})

            if nt == "cond_loop":
                count = max(1, min(100, int(params.get("count") or 1)))
                pause_s = max(0, min(60, int(params.get("pause_sec") or 0)))
                children = adj.get(nid, [])
                for i in range(count):
                    if run_ctx.stop_requested:
                        break
                    for ed in children:
                        _walk(ed["dst"], allow_reenter=True)
                    if pause_s > 0 and i + 1 < count and not run_ctx.stop_requested:
                        time.sleep(pause_s)
                return

            ok, _msg = self.execute_node_action(nt, params, ctx=run_ctx)
            out_edges = adj.get(nid, [])

            if nt in BRANCHING_COND_TYPES:
                for ed in out_edges:
                    dst_id = ed["dst"]
                    dst_node = nodes.get(dst_id, {})
                    port = str(ed.get("port") or "default")
                    is_else_node = dst_node.get("node_type") == "cond_else"
                    if port == "false" or is_else_node:
                        if not ok:
                            _walk(dst_id, allow_reenter=allow_reenter)
                    else:
                        if ok:
                            _walk(dst_id, allow_reenter=allow_reenter)
                return

            if not ok and SPEC_CATEGORY(nt) == "condition":
                return
            if not ok:
                return
            for ed in out_edges:
                _walk(ed["dst"], allow_reenter=allow_reenter)

        for st in starts:
            _walk(st)
        return run_ctx


def SPEC_CATEGORY(node_type: str) -> str:
    sp = NODE_SPECS.get(node_type)
    return sp.category if sp is not None else "action"


# ---------------------------------------------------------------------------
# Main Embeddable Command Canvas Widget
# ---------------------------------------------------------------------------


class CommandCanvasWidget(QWidget):
    """Full Command Canvas IDE widget embedded inside «Сценарии» tab."""

    toast_requested = Signal(str, str, str)
    scenarios_changed = Signal()

    def __init__(self, store: Optional[CanvasStore] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.store = store or CanvasStore()
        self.runtime = CanvasRuntime(self.store, parent_widget=self)
        self._current_graph_id: str = ""
        self._dirty: bool = False
        self._nodes: Dict[str, BaseNodeItem] = {}
        self._edges: List[BezierEdgeItem] = []

        self.scene = QGraphicsScene(self)
        self.scene.setSceneRect(-2400, -1600, 4800, 3200)

        self._ram_timer = QTimer(self)
        self._ram_timer.setInterval(2500)
        self._ram_timer.timeout.connect(self._update_live_ram_hints)

        self._active_ctx: Optional[ExecutionContext] = None
        self._async_q: "queue.SimpleQueue[tuple[BaseNodeItem, bool, str, ExecutionContext, set, bool]]" = queue.SimpleQueue()
        self._async_timer = QTimer(self)
        self._async_timer.setInterval(25)
        self._async_timer.timeout.connect(self._drain_async_results)
        self._async_timer.start()

        self._palette_buttons: List[Tuple[str, _PaletteNodeButton]] = []
        self._cat_headers: Dict[str, Tuple[QPushButton, List[_PaletteNodeButton], bool]] = {}

        self._build_ui()
        self._populate_scenario_combo()
        if self.store.all():
            self.load_graph(self.store.all()[0]["id"])
        else:
            self._clear_canvas_empty_state()

    def bind_context(self, context: Dict[str, Any]) -> None:
        self.runtime.bind_context(context)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # Mini top action toolbar
        bar = QFrame()
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bar.setStyleSheet(
            "QFrame { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; }"
        )
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(12, 8, 12, 8)
        bl.setSpacing(8)

        self.palette_toggle_btn = QPushButton("Блоки")
        self.palette_toggle_btn.setProperty("variant", "secondary")
        self.palette_toggle_btn.setFixedHeight(30)
        self.palette_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.palette_toggle_btn.clicked.connect(self._toggle_palette)
        bl.addWidget(self.palette_toggle_btn)

        self.scenario_combo = QComboBox()
        self.scenario_combo.setMinimumWidth(190)
        self.scenario_combo.setFixedHeight(30)
        self.scenario_combo.currentIndexChanged.connect(self._on_combo_changed)
        bl.addWidget(self.scenario_combo)

        self.delete_scenario_btn = QPushButton()
        self.delete_scenario_btn.setFixedSize(30, 30)
        self.delete_scenario_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.delete_scenario_btn.setToolTip("Удалить выбранный сценарий или шаблон")
        self.delete_scenario_btn.setIcon(create_svg_icon(SVG_TRASH, "#71717A", "#EF4444", 14))
        self.delete_scenario_btn.setIconSize(QSize(14, 14))
        self.delete_scenario_btn.setStyleSheet(
            "QPushButton { background-color: #121217; border: 1px solid #22222A; border-radius: 8px; }"
            "QPushButton:hover { background-color: rgba(239, 68, 68, 0.14); border-color: rgba(239, 68, 68, 0.55); }"
            "QPushButton:disabled { background-color: #0B0B0E; border-color: #18181D; }"
        )
        self.delete_scenario_btn.clicked.connect(lambda: self.delete_scenario(confirm=True))
        bl.addWidget(self.delete_scenario_btn)

        self.active_switch = ToggleSwitch("Активен")
        self.active_switch.toggled.connect(self._on_active_toggled)
        bl.addWidget(self.active_switch)

        bl.addStretch(1)

        new_btn = QPushButton(" + Сценарий")
        new_btn.setProperty("variant", "secondary")
        new_btn.setFixedHeight(30)
        new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        new_btn.clicked.connect(self._create_new_scenario)
        bl.addWidget(new_btn)

        self.layout_btn = QPushButton("Авто-раскладка")
        self.layout_btn.setProperty("variant", "secondary")
        self.layout_btn.setFixedHeight(30)
        self.layout_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.layout_btn.clicked.connect(self.auto_layout)
        bl.addWidget(self.layout_btn)

        self.save_btn = QPushButton(" Сохранить")
        self.save_btn.setProperty("variant", "secondary")
        self.save_btn.setFixedHeight(30)
        self.save_btn.setIcon(create_svg_icon(SVG_CHECK, "#E4E4E7", "#FFFFFF", 13))
        self.save_btn.setIconSize(QSize(13, 13))
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.clicked.connect(self.save_current_graph)
        bl.addWidget(self.save_btn)

        self.stop_btn = QPushButton(" ■ Стоп")
        self.stop_btn.setProperty("variant", "secondary")
        self.stop_btn.setFixedHeight(30)
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.setToolTip("Остановить текущий сценарий / цикл")
        self.stop_btn.clicked.connect(self.stop_current_graph)
        bl.addWidget(self.stop_btn)

        self.run_btn = QPushButton(" Запустить")
        self.run_btn.setProperty("variant", "primary")
        self.run_btn.setFixedHeight(30)
        self.run_btn.setIcon(create_svg_icon(SVG_PLAY, "#FFFFFF", "#FFFFFF", 13))
        self.run_btn.setIconSize(QSize(13, 13))
        self.run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.run_btn.clicked.connect(self.run_current_graph)
        bl.addWidget(self.run_btn)

        root.addWidget(bar)

        # Workspace: collapsible 228px palette (search + 4 collapsible categories) + infinite OLED canvas
        body = QHBoxLayout()
        body.setSpacing(10)

        self.palette_panel = QFrame()
        self.palette_panel.setFixedWidth(228)
        self.palette_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.palette_panel.setStyleSheet(
            "QFrame { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; }"
        )
        pl = QVBoxLayout(self.palette_panel)
        pl.setContentsMargins(10, 10, 10, 10)
        pl.setSpacing(6)

        self.palette_search = QLineEdit()
        self.palette_search.setPlaceholderText("Поиск блока...")
        self.palette_search.setClearButtonEnabled(True)
        self.palette_search.setStyleSheet(
            "QLineEdit { background: #121217; color: #F4F4F5; border: 1px solid #22222A; "
            "border-radius: 8px; padding: 5px 9px; font-size: 11px; }"
            "QLineEdit:focus { border-color: #8B5CF6; }"
        )
        self.palette_search.textChanged.connect(self._filter_palette)
        pl.addWidget(self.palette_search)

        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        p_inner = QWidget()
        p_inner.setStyleSheet("background: transparent;")
        p_vbox = QVBoxLayout(p_inner)
        p_vbox.setContentsMargins(0, 0, 2, 0)
        p_vbox.setSpacing(5)

        for cat in ("trigger", "condition", "action"):
            col = CAT_COLORS[cat]
            hdr_btn = QPushButton(f"▾  {CAT_LABELS[cat]}")
            hdr_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            hdr_btn.setStyleSheet(
                f"QPushButton {{ text-align: left; color: {col}; font-size: 10px; font-weight: 700; "
                "letter-spacing: 0.5px; padding: 5px 4px 2px 2px; background: transparent; border: none; }}"
                "QPushButton:hover { color: #FFFFFF; }"
            )
            hdr_btn.clicked.connect(lambda _=False, c=cat: self._toggle_palette_category(c))
            p_vbox.addWidget(hdr_btn)

            cat_items: List[_PaletteNodeButton] = []
            for spec in NODE_SPECS.values():
                if spec.category != cat:
                    continue
                item_btn = _PaletteNodeButton(spec)
                item_btn.clicked.connect(lambda nt: self._add_node_centered(nt))
                p_vbox.addWidget(item_btn)
                cat_items.append(item_btn)
                self._palette_buttons.append((cat, item_btn))
            self._cat_headers[cat] = (hdr_btn, cat_items, True)
        p_vbox.addStretch(1)
        scroll.setWidget(p_inner)
        pl.addWidget(scroll, 1)
        body.addWidget(self.palette_panel)

        canvas_wrap = QFrame()
        canvas_wrap.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        canvas_wrap.setStyleSheet(
            "QFrame { background-color: #000000; border: 1px solid #18181D; border-radius: 12px; }"
        )
        cw_lay = QVBoxLayout(canvas_wrap)
        cw_lay.setContentsMargins(1, 1, 1, 1)
        self.view = CommandCanvasView(self.scene, canvas_wrap)
        self.view.node_dropped.connect(self._on_node_dropped)
        self.view.graph_changed.connect(self._on_graph_changed)
        cw_lay.addWidget(self.view)

        # Corner Fit / Reset View floating button
        self.reset_view_btn = QPushButton("⌖ Центр", self.view)
        self.reset_view_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_view_btn.setFixedHeight(26)
        self.reset_view_btn.setStyleSheet(
            "QPushButton { background: rgba(18, 18, 23, 0.90); border: 1px solid #272730; "
            "border-radius: 7px; color: #A1A1AA; font-size: 11px; padding: 0 10px; }"
            "QPushButton:hover { color: #FFFFFF; border-color: #8B5CF6; }"
        )
        self.reset_view_btn.clicked.connect(self.view.fit_reset_view)
        self.reset_view_btn.move(12, 12)

        body.addWidget(canvas_wrap, 1)
        root.addLayout(body, 1)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._update_live_ram_hints()
        self._ram_timer.start()

    def hideEvent(self, event) -> None:
        self._ram_timer.stop()
        super().hideEvent(event)

    def _toggle_palette(self) -> None:
        self.palette_panel.setVisible(not self.palette_panel.isVisible())

    def _toggle_palette_category(self, cat: str) -> None:
        entry = self._cat_headers.get(cat)
        if not entry:
            return
        hdr_btn, items, expanded = entry
        new_exp = not expanded
        self._cat_headers[cat] = (hdr_btn, items, new_exp)
        hdr_btn.setText(f"{'▾' if new_exp else '▸'}  {CAT_LABELS[cat]}")
        self._filter_palette(self.palette_search.text())

    def _filter_palette(self, text: str) -> None:
        q = str(text or "").strip().lower()
        for cat, (hdr_btn, items, expanded) in self._cat_headers.items():
            any_match = False
            for btn in items:
                hay = f"{btn.spec.title} {btn.spec.desc} {btn.spec.node_type}".lower()
                matched = (not q) or (q in hay)
                if matched:
                    any_match = True
                btn.setVisible(matched and (bool(q) or expanded))
            hdr_btn.setVisible(any_match or not q)

    def _populate_scenario_combo(self) -> None:
        self.scenario_combo.blockSignals(True)
        self.scenario_combo.clear()
        for g in self.store.all():
            self.scenario_combo.addItem(str(g.get("name") or "Сценарий"), g.get("id"))
        self.scenario_combo.blockSignals(False)

    def _on_combo_changed(self, idx: int) -> None:
        gid = self.scenario_combo.itemData(idx)
        if gid:
            self.load_graph(str(gid))

    def _on_active_toggled(self, checked: bool) -> None:
        self.save_current_graph(silent=True)
        self.runtime.register_background_triggers()
        self.toast_requested.emit(
            "Command Canvas",
            f"Фоновый запуск {'включён' if checked else 'выключен'}.",
            SVG_CHECK if checked else SVG_INFO,
        )

    def _create_new_scenario(self) -> None:
        name, ok = QInputDialog.getText(self, "Новый сценарий", "Название сценария:")
        if not ok or not name.strip():
            return
        g = {
            "id": f"canvas_{uuid.uuid4().hex[:8]}",
            "name": name.strip(),
            "active": False,
            "nodes": [
                {"id": "n1", "node_type": "trigger_manual", "x": -180.0, "y": -40.0, "params": {"hotkey": "—"}},
            ],
            "edges": [],
        }
        self.store.upsert(g)
        self._populate_scenario_combo()
        idx = self.scenario_combo.findData(g["id"])
        if idx >= 0:
            self.scenario_combo.setCurrentIndex(idx)
        self.load_graph(g["id"])

    def open_preset_by_name(self, name: str) -> None:
        for g in self.store.all():
            if str(g.get("name") or "").lower() == name.lower():
                idx = self.scenario_combo.findData(g["id"])
                if idx >= 0:
                    self.scenario_combo.setCurrentIndex(idx)
                self.load_graph(g["id"])
                return
        g = build_preset_graph(name)
        self.store.upsert(g)
        self._populate_scenario_combo()
        idx = self.scenario_combo.findData(g["id"])
        if idx >= 0:
            self.scenario_combo.setCurrentIndex(idx)
        self.load_graph(g["id"])

    def _update_toolbar_enabled(self, has_graph: bool) -> None:
        for w in (
            self.delete_scenario_btn,
            self.active_switch,
            self.layout_btn,
            self.save_btn,
            self.run_btn,
        ):
            w.setEnabled(has_graph)
        self.scenario_combo.setEnabled(has_graph)

    def _clear_canvas_empty_state(self) -> None:
        self._current_graph_id = ""
        self.active_switch.blockSignals(True)
        self.active_switch.setChecked(False)
        self.active_switch.blockSignals(False)
        self.scene.clear()
        self.view._hide_drag_ghost()
        self._nodes.clear()
        self._edges.clear()
        self._set_dirty(False)
        self._update_toolbar_enabled(False)

    def sync_from_store(self) -> None:
        prev_id = self._current_graph_id
        self._populate_scenario_combo()
        if prev_id and self.store.get(prev_id) is not None:
            idx = self.scenario_combo.findData(prev_id)
            if idx >= 0:
                self.scenario_combo.blockSignals(True)
                self.scenario_combo.setCurrentIndex(idx)
                self.scenario_combo.blockSignals(False)
            self._update_toolbar_enabled(True)
            return
        remaining = self.store.all()
        if remaining:
            first_id = str(remaining[0]["id"])
            idx = self.scenario_combo.findData(first_id)
            if idx >= 0:
                self.scenario_combo.blockSignals(True)
                self.scenario_combo.setCurrentIndex(idx)
                self.scenario_combo.blockSignals(False)
            self.load_graph(first_id)
        else:
            self._clear_canvas_empty_state()

    def delete_scenario(self, scenario_id: Optional[str] = None, confirm: bool = True) -> bool:
        target_id = str(scenario_id or self._current_graph_id or "").strip()
        if not target_id:
            return False
        graph = self.store.get(target_id)
        if graph is None:
            return False
        name = str(graph.get("name") or "Сценарий")
        if confirm:
            box = QMessageBox(self)
            box.setWindowTitle("Удалить сценарий")
            kind = "шаблон" if target_id.startswith("preset_") else "сценарий"
            box.setText(f"Удалить {kind} «{name}»?")
            box.setInformativeText("Граф и все его связи будут удалены.")
            box.setStyleSheet(
                "QMessageBox { background-color: #0B0B0E; color: #F4F4F5; }"
                "QLabel { color: #E4E4E7; font-size: 13px; background: transparent; }"
                "QPushButton { background-color: #121217; border: 1px solid #22222A; border-radius: 8px; "
                "color: #E4E4E7; padding: 6px 14px; font-size: 12px; min-width: 84px; }"
                "QPushButton:hover { background-color: #1C1C24; border-color: #3A3A46; color: #FFFFFF; }"
            )
            btn_yes = box.addButton("Удалить", QMessageBox.ButtonRole.DestructiveRole)
            btn_yes.setStyleSheet(
                "QPushButton { background-color: #DC2626; border: 1px solid #EF4444; border-radius: 8px; "
                "color: #FFFFFF; padding: 6px 14px; font-size: 12px; font-weight: 600; min-width: 84px; }"
                "QPushButton:hover { background-color: #EF4444; }"
            )
            box.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is not btn_yes:
                return False

        if not self.store.delete(target_id):
            return False
        self.runtime.register_background_triggers()
        self.sync_from_store()
        self.toast_requested.emit("Command Canvas", f"Сценарий «{name}» удалён.", SVG_TRASH)
        self.scenarios_changed.emit()
        return True

    def load_graph(self, scenario_id: str) -> None:
        graph = self.store.get(scenario_id)
        if graph is None:
            return
        self._current_graph_id = scenario_id
        self._update_toolbar_enabled(True)
        self.active_switch.blockSignals(True)
        self.active_switch.setChecked(bool(graph.get("active", False)))
        self.active_switch.blockSignals(False)

        self.scene.clear()
        self.view._hide_drag_ghost()
        self._nodes.clear()
        self._edges.clear()

        for nd in graph.get("nodes", []):
            item = self._create_node_item(
                str(nd.get("id") or f"n_{uuid.uuid4().hex[:6]}"),
                str(nd.get("node_type") or "trigger_manual"),
                float(nd.get("x") or 0.0),
                float(nd.get("y") or 0.0),
                nd.get("params") or {},
            )
            self._nodes[item.node_id] = item

        for ed in graph.get("edges", []):
            src = self._nodes.get(str(ed.get("src") or ""))
            dst = self._nodes.get(str(ed.get("dst") or ""))
            if src is not None and dst is not None:
                port_name = str(ed.get("port") or "default")
                edge = BezierEdgeItem(
                    str(ed.get("id") or f"e_{uuid.uuid4().hex[:6]}"),
                    src,
                    dst,
                    port_name=port_name,
                )
                src.edges.append(edge)
                dst.edges.append(edge)
                self.scene.addItem(edge)
                self._edges.append(edge)

        self._set_dirty(False)
        self._update_live_ram_hints()
        QTimer.singleShot(30, self.view.fit_reset_view)

    def _create_node_item(
        self, node_id: str, node_type: str, x: float, y: float, params: Dict[str, Any]
    ) -> BaseNodeItem:
        node = BaseNodeItem(node_id, node_type, params=params)
        node.setPos(x, y)
        node.play_clicked.connect(self._execute_from_node)
        node.edit_requested.connect(self._edit_node_params)
        self.scene.addItem(node)
        return node

    def _set_dirty(self, dirty: bool) -> None:
        self._dirty = bool(dirty)
        if not hasattr(self, "save_btn"):
            return
        if self._dirty:
            self.save_btn.setText(" Сохранить •")
            self.save_btn.setToolTip("Есть несохранённые изменения")
            self.save_btn.setStyleSheet(
                "QPushButton { background-color: #16161E; border: 1px solid #8B5CF6; "
                "border-radius: 8px; color: #FFFFFF; padding: 0 12px; font-size: 12px; font-weight: 600; }"
                "QPushButton:hover { background-color: #1E1E2A; border-color: #A78BFA; }"
            )
        else:
            self.save_btn.setText(" Сохранить")
            self.save_btn.setToolTip("")
            self.save_btn.setStyleSheet("")

    def _on_graph_changed(self) -> None:
        self._sync_edges_from_scene()
        self._set_dirty(True)

    def _add_node_centered(self, node_type: str) -> None:
        center = self.view.mapToScene(self.view.viewport().rect().center())
        snapped = _snap_node_pos_for_center(center)
        self._on_node_dropped(node_type, snapped.x(), snapped.y())

    def _on_node_dropped(self, node_type: str, x: float, y: float) -> None:
        if node_type not in NODE_SPECS:
            return
        nid = f"n_{uuid.uuid4().hex[:6]}"
        node = self._create_node_item(nid, node_type, x, y, {})
        self._nodes[nid] = node
        self.scene.clearSelection()
        node.setSelected(True)
        self.view.setFocus()
        self._update_toolbar_enabled(True)
        self._set_dirty(True)
        self._update_live_ram_hints()

    def _edit_node_params(self, node: BaseNodeItem) -> None:
        dlg = _NodeParamsDialog(node, self)
        if dlg.exec():
            node.params = dlg.get_params()
            node.update()
            self.save_current_graph(silent=True)

    def _sync_edges_from_scene(self) -> None:
        self._nodes = {it.node_id: it for it in self.scene.items() if isinstance(it, BaseNodeItem)}
        self._edges = [it for it in self.scene.items() if isinstance(it, BezierEdgeItem)]

    def current_graph_dict(self) -> Dict[str, Any]:
        self._sync_edges_from_scene()
        existing = self.store.get(self._current_graph_id) or {}
        return {
            "id": self._current_graph_id or f"canvas_{uuid.uuid4().hex[:8]}",
            "name": str(existing.get("name") or self.scenario_combo.currentText() or "Сценарий"),
            "active": self.active_switch.isChecked(),
            "nodes": [n.to_dict() for n in self._nodes.values()],
            "edges": [e.to_dict() for e in self._edges],
        }

    def save_current_graph(self, silent: bool = False) -> None:
        data = self.current_graph_dict()
        self.store.upsert(data)
        self.runtime.register_background_triggers()
        self._set_dirty(False)
        if not silent:
            self.toast_requested.emit("Command Canvas", f"Граф «{data['name']}» сохранён.", SVG_CHECK)

    def auto_layout(self) -> None:
        self._sync_edges_from_scene()
        if not self._nodes:
            return
        cols: Dict[str, List[BaseNodeItem]] = {"trigger": [], "condition": [], "action": []}
        for n in self._nodes.values():
            cols.setdefault(n.spec.category, []).append(n)
        x_positions = {"trigger": -320.0, "condition": -20.0, "action": 280.0}
        for cat in ("trigger", "condition", "action"):
            items = cols.get(cat, [])
            total_h = max(0, len(items) - 1) * 128.0
            for i, n in enumerate(items):
                n.setPos(x_positions[cat], -total_h / 2.0 + i * 128.0 - NODE_H / 2.0)
        self.view.fit_reset_view()

    def stop_current_graph(self) -> None:
        if self._active_ctx is not None:
            self._active_ctx.stop_requested = True
        self.toast_requested.emit("Command Canvas", "Остановка сценария запрошена.", SVG_INFO)

    def run_current_graph(self) -> None:
        self._sync_edges_from_scene()
        self._active_ctx = ExecutionContext()
        self._active_ctx.snapshot_clipboard()
        starts = [n for n in self._nodes.values() if n.spec.category == "trigger"]
        if not starts and self._nodes:
            starts = [next(iter(self._nodes.values()))]
        for s in starts:
            self._execute_from_node(s, ctx=self._active_ctx)

    def _drain_async_results(self) -> None:
        for _ in range(16):
            try:
                node, ok, msg, ctx, visited, allow_reenter = self._async_q.get_nowait()
            except queue.Empty:
                break
            try:
                self._finish_node_step(node, ok, msg, ctx, visited, allow_reenter=allow_reenter)
            except Exception as exc:
                logger.debug("Canvas async finish error: %s", exc)

    def _execute_from_node(
        self,
        node: BaseNodeItem,
        _visited: Optional[set] = None,
        ctx: Optional[ExecutionContext] = None,
        allow_reenter: bool = False,
    ) -> None:
        if ctx is None:
            ctx = ExecutionContext()
            ctx.snapshot_clipboard()
            self._active_ctx = ctx
        if ctx.stop_requested:
            node.set_status("Остановлено", "#71717A")
            return
        visited = _visited if _visited is not None else set()
        if not allow_reenter and node.node_id in visited:
            return
        visited.add(node.node_id)

        node.flash_glow()
        node.set_status("Выполняется...", "#8B5CF6")
        if _visited is None:
            try:
                from ui_sounds import play_ui_sound
                play_ui_sound("scenario_run")
            except Exception:
                pass

        if node.node_type == "cond_loop":
            count = max(1, min(100, int(node.params.get("count") or 1)))
            pause_ms = max(0, min(60000, int(node.params.get("pause_sec") or 0) * 1000))
            out_edges = [e for e in node.edges if e.src_node is node]
            node.set_status(f"Цикл 0/{count}", "#F59E0B")

            def _run_iter(i: int) -> None:
                if ctx.stop_requested or i >= count:
                    node.set_status("Остановлено" if ctx.stop_requested else f"Готово {i}/{count}", "#71717A" if ctx.stop_requested else "#10B981")
                    return
                node.set_status(f"Цикл {i + 1}/{count}", "#F59E0B")
                for edge in out_edges:
                    edge.trigger_pulse(
                        color_hex="#F59E0B",
                        duration_ms=300,
                        on_arrived=lambda dst=edge.dst_node, v=visited, c=ctx: self._execute_from_node(dst, v, ctx=c, allow_reenter=True),
                    )
                if i + 1 < count and not ctx.stop_requested:
                    QTimer.singleShot(max(350, pause_ms), lambda nxt=i + 1: _run_iter(nxt))
                else:
                    node.set_status(f"Готово {count}/{count}", "#10B981")

            _run_iter(0)
            return

        if node.node_type in HEAVY_ASYNC_NODE_TYPES and not os.environ.get("PYTEST_CURRENT_TEST"):
            nt = node.node_type
            params = dict(node.params)

            def _bg() -> None:
                ok_bg, msg_bg = self.runtime.execute_node_action(nt, params, ctx=ctx)
                self._async_q.put((node, ok_bg, msg_bg, ctx, visited, allow_reenter))

            threading.Thread(target=_bg, daemon=True, name=f"CanvasNode-{nt}").start()
            return

        ok, msg = self.runtime.execute_node_action(node.node_type, node.params, ctx=ctx)
        self._finish_node_step(node, ok, msg, ctx, visited, allow_reenter=allow_reenter)

    def _finish_node_step(
        self,
        node: BaseNodeItem,
        ok: bool,
        msg: str,
        ctx: ExecutionContext,
        visited: set,
        *,
        allow_reenter: bool = False,
    ) -> None:
        if node.has_dual_ports:
            node.set_status(msg[:24] or ("Да" if ok else "Иначе"), "#10B981" if ok else "#F59E0B")
            out_edges = [e for e in node.edges if e.src_node is node]
            for edge in out_edges:
                is_else = edge.port_name == "false" or edge.dst_node.node_type == "cond_else"
                should_fire = (not ok) if is_else else ok
                if not should_fire:
                    continue
                edge.trigger_pulse(
                    color_hex="#F59E0B" if is_else else "#10B981",
                    duration_ms=350,
                    on_arrived=lambda dst=edge.dst_node, v=visited, c=ctx, r=allow_reenter: self._execute_from_node(dst, v, ctx=c, allow_reenter=r),
                )
            return

        if not ok:
            node.set_status(msg[:24] or "Пропуск", "#F59E0B" if node.spec.category == "condition" else "#EF4444")
            return
        node.set_status(msg[:24] or "OK", "#10B981")

        out_edges = [e for e in node.edges if e.src_node is node]
        for edge in out_edges:
            col = CAT_COLORS.get(node.spec.category, "#8B5CF6")
            edge.trigger_pulse(
                color_hex=col,
                duration_ms=350,
                on_arrived=lambda dst=edge.dst_node, v=visited, c=ctx, r=allow_reenter: self._execute_from_node(dst, v, ctx=c, allow_reenter=r),
            )

    def _update_live_ram_hints(self) -> None:
        if psutil is None:
            return
        try:
            ram_pct = float(psutil.virtual_memory().percent)
            cpu_pct = float(psutil.cpu_percent(interval=None))
            for n in self._nodes.values():
                if n.node_type == "cond_ram":
                    n.set_live_hint(f"сейчас {ram_pct:.0f}%")
                elif n.node_type == "cond_cpu":
                    n.set_live_hint(f"сейчас {cpu_pct:.0f}%")
        except Exception:
            pass

    def shutdown(self) -> None:
        self._ram_timer.stop()
        self._async_timer.stop()
        if self._active_ctx is not None:
            self._active_ctx.stop_requested = True
        self.runtime.unregister_background_triggers()
