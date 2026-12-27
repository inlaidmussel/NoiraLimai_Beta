import json
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT_DIR / "Assistant"
for p in (str(ROOT_DIR), str(ASSISTANT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from core.agent_swarm import AgentSwarm
from core.event_bus import EventBus
from core.plugin_manager import PluginManager
from plugins.crash_detective.plugin import _parse_app_error_message, explain_crash
from plugins.file_courier.plugin import FileCourierPlugin
from utilities_manager import UtilitiesManager
from utilities_view import UtilitiesView


def _app():
    return QApplication.instance() or QApplication([])


def test_event_bus_pubsub_and_error_isolation():
    _app()
    bus = EventBus()
    received = []

    def bad_handler(_ev, _pl):
        raise RuntimeError("boom")

    def good_handler(ev, pl):
        received.append((ev, pl))

    bus.subscribe("test.ping", bad_handler)
    unsub = bus.subscribe("test.ping", good_handler)
    bus.publish("test.ping", {"ok": True})
    assert received == [("test.ping", {"ok": True})]

    unsub()
    bus.publish("test.ping", {"ok": False})
    assert len(received) == 1


def test_plugin_manager_loads_all_4_plugins_and_isolates_toggle(tmp_path):
    _app()
    bus = EventBus()
    state_file = tmp_path / "plugins_state.json"
    mgr = PluginManager(bus, plugins_dir=ROOT_DIR / "plugins", state_file=state_file)
    recs = mgr.discover_and_load_all()
    ids = {r.id for r in recs}
    assert {"crash_detective", "predictive_health", "startup_manager", "file_courier"}.issubset(ids)
    for r in recs:
        assert r.status == "active", f"Plugin {r.id} failed: {r.error_message}"

    # Disable one plugin — others stay active
    assert mgr.set_plugin_enabled("startup_manager", False) is True
    assert mgr.get_plugin("startup_manager").status == "disabled"
    assert mgr.get_plugin("crash_detective").status == "active"

    # Re-enable
    assert mgr.set_plugin_enabled("startup_manager", True) is True
    assert mgr.get_plugin("startup_manager").status == "active"
    mgr.shutdown()


def test_plugin_manager_isolates_broken_plugin(tmp_path):
    _app()
    pdir = tmp_path / "broken_plugin"
    pdir.mkdir()
    (pdir / "manifest.json").write_text(
        json.dumps({"id": "broken_test", "name": "Broken", "entry": "plugin.py"}),
        encoding="utf-8",
    )
    (pdir / "plugin.py").write_text("raise RuntimeError('load fail')\n", encoding="utf-8")

    bus = EventBus()
    mgr = PluginManager(bus, plugins_dir=tmp_path, state_file=tmp_path / "state.json")
    recs = mgr.discover_and_load_all()
    assert len(recs) == 1
    assert recs[0].status == "error"
    assert "load fail" in recs[0].error_message
    mgr.shutdown()


def test_agent_swarm_optimizer_and_guard():
    _app()
    bus = EventBus()
    swarm = AgentSwarm(bus)
    swarm.guard.notify_cooldown_sec = 60.0
    swarm.start()

    hud_events = []
    bus.subscribe("hud.notify", lambda _e, pl: hud_events.append(pl))

    # Game start triggers Optimizer pause + Guard notification
    bus.publish("system.game_started", {"process": "cs2.exe"})
    assert swarm.optimizer.heavy_tasks_paused is True
    assert len(hud_events) == 1

    # Duplicate notify inside cooldown is blocked by AgentGuard
    bus.publish(
        "guard.notify_request",
        {"source": "AgentOptimizer", "dedup_key": "game_mode:cs2.exe", "title": "Spam", "message": "x"},
    )
    assert len(hud_events) == 1
    assert swarm.guard.blocked_notifications >= 1

    # Game stop resumes heavy tasks
    bus.publish("system.game_stopped", {"process": "cs2.exe"})
    assert swarm.optimizer.heavy_tasks_paused is False

    # Critical path protection
    assert swarm.guard.is_path_safe_to_delete(r"C:\Windows\System32\cmd.exe") is False
    assert swarm.guard.is_path_safe_to_delete(str(Path.home() / "Downloads" / "temp.txt")) is True
    swarm.stop()


def test_crash_detective_parsing_and_verdict():
    msg = (
        "Имя сбойного приложения: cs2.exe, версия: 1.0.0\n"
        "Имя сбойного модуля: discordhook64.dll, версия: 1.0\n"
        "Код исключения: 0xc0000005\n"
    )
    parsed = _parse_app_error_message(msg)
    assert parsed["process"] == "cs2.exe"
    assert parsed["module"] == "discordhook64.dll"
    assert parsed["code"] == "0xc0000005"

    verdict = explain_crash(parsed["process"], parsed["module"], parsed["code"], 1000)
    assert "Discord" in verdict
    assert "Access Violation" in verdict


def test_file_courier_sorting_and_telegram_outbox(tmp_path):
    _app()
    bus = EventBus()
    plugin = FileCourierPlugin({"id": "file_courier"})
    plugin.on_load({"event_bus": bus})
    plugin.inbox_root = tmp_path / "NoiraInbox"
    plugin.control_bridge_file = tmp_path / "tgbotforpc" / "control_bridge.json"
    plugin.control_bridge_file.parent.mkdir(parents=True)
    plugin.on_start()

    src_img = tmp_path / "photo.png"
    src_img.write_bytes(b"PNG")
    moved = plugin.sort_incoming_file(str(src_img))
    assert moved is not None
    assert moved.parent.name == "Images"
    assert moved.exists()

    ok, _msg = plugin.send_file_to_telegram(str(moved))
    assert ok is True
    data = json.loads(plugin.control_bridge_file.read_text(encoding="utf-8"))
    assert data["action"] == "send_message"
    assert data["media"] == str(moved.resolve())


def test_utilities_view_has_autonomous_core_subtabs(tmp_path):
    _app()
    bus = EventBus()
    mgr = PluginManager(bus, plugins_dir=ROOT_DIR / "plugins", state_file=tmp_path / "state.json")
    mgr.discover_and_load_all()
    swarm = AgentSwarm(bus)
    swarm.start()

    view = UtilitiesView(UtilitiesManager(), defer_refresh=True)
    view.bind_sdk_services(mgr, event_bus=bus, agent_swarm=swarm)
    labels = [b.text().strip() for b in view._subtab_btns]
    assert "Автозагрузка" in labels
    assert "Сбои" in labels
    assert "Плагины" in labels
    assert view.subtabs_stack.count() >= 6

    swarm.stop()
    mgr.shutdown()
