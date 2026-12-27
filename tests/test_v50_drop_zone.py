import sys
import zipfile
from pathlib import Path

from PySide6.QtWidgets import QApplication

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT_DIR / "Assistant"
for p in (str(ROOT_DIR), str(ASSISTANT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from core.event_bus import EventBus
from core.plugin_manager import PluginManager
from plugins.drop_zone.plugin import DropZoneOverlay, DropZonePlugin, classify_drop_payload


def _app():
    return QApplication.instance() or QApplication([])


def test_drop_zone_classifier_all_types(tmp_path):
    kind, _t, slots = classify_drop_payload([str(tmp_path / "clip.mp4")], [], "")
    assert kind == "video"
    assert any(s["id"] == "extract_mp3" for s in slots)

    kind, _t, slots = classify_drop_payload([str(tmp_path / "song.mp3")], [], "")
    assert kind == "audio"
    assert any(s["id"] == "open_music" for s in slots)

    kind, _t, slots = classify_drop_payload([str(tmp_path / "pic.png")], [], "")
    assert kind == "image"
    assert any(s["id"] == "convert_png" for s in slots)

    kind, _t, slots = classify_drop_payload([str(tmp_path / "arc.zip")], [], "")
    assert kind == "archive"
    assert any(s["id"] == "unzip_here" for s in slots)

    kind, _t, slots = classify_drop_payload([], ["https://example.com/video"], "")
    assert kind == "url"
    assert any(s["id"] == "ytdlp_download" for s in slots)

    kind, _t, slots = classify_drop_payload([], [], "def hello():\n    return 1")
    assert kind == "code"
    assert any(s["id"] == "save_text_file" for s in slots)

    kind, _t, slots = classify_drop_payload([], [], "просто заметка")
    assert kind == "text"
    assert any(s["id"] == "send_text_chat" for s in slots)


def test_drop_zone_plugin_sdk_and_actions(tmp_path):
    _app()
    bus = EventBus()
    completed = []
    bus.subscribe("drop_zone.action_completed", lambda _e, pl: completed.append(pl))

    mgr = PluginManager(bus, plugins_dir=ROOT_DIR / "plugins", state_file=tmp_path / "state.json")
    mgr.discover_and_load_all()
    rec = mgr.get_plugin("drop_zone")
    assert rec is not None
    assert rec.status == "active"

    plugin = rec.instance
    assert plugin is not None
    assert plugin.__class__.__name__ == "DropZonePlugin"
    plugin.inbox_root = tmp_path / "NoiraInbox"

    # ZIP + unzip
    sample = tmp_path / "doc.txt"
    sample.write_text("hello", encoding="utf-8")
    plugin._run_action("zip_archive", {"local_paths": [str(sample)], "urls": [], "text": ""})
    zip_path = tmp_path / "doc.zip"
    assert zip_path.exists()
    assert zipfile.is_zipfile(zip_path)

    # Save link
    plugin._run_action("save_link_inbox", {"local_paths": [], "urls": ["https://example.org"], "text": ""})
    assert (plugin.inbox_root / "Docs" / "links.txt").exists()

    # Save code snippet
    plugin._run_action("save_text_file", {"local_paths": [], "urls": [], "text": "def f(): pass"})
    assert any(p.suffix == ".py" for p in (plugin.inbox_root / "Docs").iterdir())

    assert len(completed) >= 3
    mgr.shutdown()


def test_drop_zone_overlay_builds_slots():
    _app()
    ov = DropZoneOverlay()
    ov._set_slots("video", "demo.mp4", [
        {"id": "extract_mp3", "label": "Извлечь MP3", "hint": "ffmpeg", "color": "#8B5CF6"},
        {"id": "send_telegram", "label": "В Telegram", "hint": "AgentCourier", "color": "#10B981"},
    ])
    assert ov._slots_box.count() == 2
    ov.close()
