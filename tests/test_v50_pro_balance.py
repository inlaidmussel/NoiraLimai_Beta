import sys
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT_DIR / "Assistant"
for p in (str(ROOT_DIR), str(ASSISTANT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from core.event_bus import EventBus
from core.plugin_manager import PluginManager
from plugins.pro_balance.plugin import HARDCODED_NEVER_TOUCH, ProBalancePlugin
from utilities_manager import UtilitiesManager
from utilities_view import UtilitiesView


def _app():
    return QApplication.instance() or QApplication([])


class _FakeProc:
    def __init__(self, pid: int, name: str, cpu_val: float):
        self.pid = pid
        self.info = {"pid": pid, "name": name}
        self._cpu = cpu_val
        self._nice = 32  # NORMAL_PRIORITY_CLASS
        self._io = 2

    def cpu_percent(self, interval=None):
        return self._cpu

    def nice(self, val=None):
        if val is None:
            return self._nice
        self._nice = val

    def ionice(self, val=None):
        if val is None:
            return self._io
        self._io = val


def test_pro_balance_plugin_sdk_and_hardcoded_whitelist(tmp_path):
    _app()
    bus = EventBus()
    mgr = PluginManager(bus, plugins_dir=ROOT_DIR / "plugins", state_file=tmp_path / "state.json")
    mgr.discover_and_load_all()
    rec = mgr.get_plugin("pro_balance")
    assert rec is not None
    assert rec.status == "active"

    p = rec.instance
    assert p._is_whitelisted(99999, "svchost.exe") is True
    assert p._is_whitelisted(99999, "dwm.exe") is True
    assert p._is_whitelisted(99999, "explorer.exe") is True
    assert p._is_whitelisted(99999, "audiodg.exe") is True
    assert "system" in HARDCODED_NEVER_TOUCH
    mgr.shutdown()


def test_pro_balance_anti_stutter_throttle_event_and_restore(tmp_path):
    _app()
    bus = EventBus()
    events = []
    bus.subscribe("pro_balance.throttled", lambda _e, pl: events.append(pl))

    plugin = ProBalancePlugin({"id": "pro_balance"})
    plugin.config_path = tmp_path / "pb_cfg.json"
    plugin.on_load({"event_bus": bus})
    plugin.on_start()
    plugin.update_setting("cpu_threshold_pct", 15)
    plugin.update_setting("auto_throttle_enabled", False)

    # Simulate a background Python process burning 30% system CPU
    import psutil
    fake = _FakeProc(pid=424242, name="hog_script.exe", cpu_val=30.0 * max(1, psutil.cpu_count() or 1))
    with patch("plugins.pro_balance.plugin.psutil.process_iter", return_value=[fake]), \
         patch("plugins.pro_balance.plugin.psutil.Process", return_value=fake), \
         patch("plugins.pro_balance.plugin._get_foreground_pid", return_value=111):
        plugin.step_once()  # tick 1
        assert len(events) == 0
        plugin.step_once()  # tick 2 -> triggers throttle!
        assert len(events) == 1
        assert events[0]["process_name"] == "hog_script.exe"
        assert fake._nice == psutil.BELOW_NORMAL_PRIORITY_CLASS
        assert plugin.get_state()["freezes_prevented"] == 1

        # Stopping plugin MUST restore original priority (32)
        plugin.on_stop()
        assert fake._nice == 32


def test_pro_balance_config_lists_and_utilities_subtab(tmp_path):
    _app()
    bus = EventBus()
    mgr = PluginManager(bus, plugins_dir=ROOT_DIR / "plugins", state_file=tmp_path / "state.json")
    mgr.discover_and_load_all()
    pb = mgr.get_plugin_instance("pro_balance")
    pb.config_path = tmp_path / "pb_cfg.json"
    assert pb.add_list_item("whitelist", "mytool.exe") is True
    assert pb.remove_list_item("whitelist", "mytool.exe") is True

    view = UtilitiesView(UtilitiesManager(), defer_refresh=True)
    view.bind_sdk_services(mgr, event_bus=bus)
    labels = [b.text().strip() for b in view._subtab_btns]
    assert "ProBalance" in labels
    assert view.subtabs_stack.count() == 7
    mgr.shutdown()
