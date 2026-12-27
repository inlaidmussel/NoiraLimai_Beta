import sys
from pathlib import Path

from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT_DIR / "Assistant"
for p in (str(ROOT_DIR), str(ASSISTANT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from command_canvas import (
    BezierEdgeItem,
    CanvasStore,
    CommandCanvasWidget,
    build_preset_graph,
)
from core.event_bus import EventBus
from scenario_manager import ScenarioManager
from scenario_view import ScenarioMainView


def _app():
    return QApplication.instance() or QApplication([])


def test_canvas_store_presets_and_persistence(tmp_path):
    store_path = tmp_path / "canvas_scenarios.json"
    store = CanvasStore(path=store_path)
    all_g = store.all()
    names = {g["name"] for g in all_g}
    assert {"Игровой режим", "Ночной режим", "Очистка перед игрой", "Рабочий старт"}.issubset(names)
    assert store_path.exists()

    custom = {
        "id": "custom_1",
        "name": "Мой граф",
        "active": True,
        "nodes": [{"id": "n1", "node_type": "trigger_manual", "x": 10.0, "y": 20.0, "params": {}}],
        "edges": [],
    }
    store.upsert(custom)
    reloaded = CanvasStore(path=store_path)
    assert reloaded.get("custom_1") is not None
    assert reloaded.get("custom_1")["nodes"][0]["x"] == 10.0


def test_command_canvas_connect_move_pulse_and_eventbus_trigger(tmp_path):
    _app()
    store = CanvasStore(path=tmp_path / "canvas.json")
    widget = CommandCanvasWidget(store=store)
    bus = EventBus()
    fired = []
    bus.subscribe("guard.notify_request", lambda _e, pl: fired.append(pl))

    widget.bind_context({"event_bus": bus})
    widget.open_preset_by_name("Игровой режим")
    assert len(widget._nodes) >= 3
    assert len(widget._edges) >= 2

    # Move node and verify edge updates
    n1 = widget._nodes["n1"]
    e1 = next(e for e in n1.edges if e.src_node is n1)
    before_path = e1.path()
    n1.setPos(n1.pos() + QPointF(40, 25))
    assert e1.path() != before_path

    # Save persists moved position
    widget.save_current_graph(silent=True)
    reloaded = CanvasStore(path=tmp_path / "canvas.json")
    saved_n1 = next(n for n in reloaded.get("preset_gaming")["nodes"] if n["id"] == "n1")
    assert saved_n1["x"] == round(n1.pos().x(), 1)

    # Background EventBus trigger on active graph executes TTS action -> guard.notify_request
    tg = {
        "id": "bg_test",
        "name": "BG Test",
        "active": True,
        "nodes": [
            {"id": "t1", "node_type": "trigger_game", "x": 0, "y": 0, "params": {"process": "dota2.exe"}},
            {"id": "a1", "node_type": "act_tts", "x": 240, "y": 0, "params": {"text": "Dota запущена"}},
        ],
        "edges": [{"id": "e1", "src": "t1", "dst": "a1"}],
    }
    store.upsert(tg)
    widget.runtime.register_background_triggers()
    bus.publish("system.game_started", {"process": "dota2.exe"})
    assert len(fired) == 1
    assert "Dota запущена" in fired[0]["message"]

    # Inline pulse execution does not error
    widget._execute_from_node(n1)
    widget.shutdown()


def test_scenario_view_mode_switcher_and_edit_opens_canvas():
    _app()
    view = ScenarioMainView(ScenarioManager())
    assert view._btn_mode_templates.text() == "Шаблоны"
    assert view._btn_mode_canvas.text() == "Холст (Canvas)"
    assert view.stacked.count() == 3

    view._edit_preset_template("Игровой режим", [])
    assert view.stacked.currentIndex() == 2
    assert view.canvas_widget._current_graph_id == "preset_gaming"
    view.shutdown()
