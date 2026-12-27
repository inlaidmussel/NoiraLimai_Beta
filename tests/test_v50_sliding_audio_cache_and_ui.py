import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

ASSISTANT_DIR = Path(__file__).resolve().parent.parent / "Assistant"
if str(ASSISTANT_DIR) not in sys.path:
    sys.path.insert(0, str(ASSISTANT_DIR))

from music_audio_cache import SlidingWindowAudioCache, _safe_track_key
from ui_theme import ThinSlider, ToggleSwitch
from yandex_music_service import TrackMeta


def _app():
    return QApplication.instance() or QApplication([])


def test_sliding_window_audio_cache_eviction_and_repeat_one(tmp_path):
    _app()
    cache = SlidingWindowAudioCache(cache_dir=tmp_path)
    tracks = [
        TrackMeta(id=f"tr_{i}", title=f"Song {i}", artists=["Artist"], source_type="yandex")
        for i in range(6)
    ]

    # Pre-populate files for tracks 0..5
    paths = {}
    for t in tracks:
        p = tmp_path / f"{_safe_track_key(t.id)}.mp3"
        p.write_bytes(b"0" * 8192)
        paths[t.id] = p

    # At index 0: window [-3..3] -> keeps 0..3, evicts 4, 5
    cache.update_window(tracks, 0, repeat_mode="off", download_missing=False)
    assert paths["tr_0"].exists()
    assert paths["tr_3"].exists()
    assert not paths["tr_4"].exists()
    assert not paths["tr_5"].exists()

    # Re-create tr_0..tr_5 and move to index 4 -> window [1..5] keeps 1,2,3 (3 back) + 4,5; evicts 0
    for t in tracks:
        paths[t.id].write_bytes(b"0" * 8192)
    cache.update_window(tracks, 4, repeat_mode="off", download_missing=False)
    assert not paths["tr_0"].exists()
    assert paths["tr_1"].exists()
    assert paths["tr_2"].exists()
    assert paths["tr_3"].exists()
    assert paths["tr_4"].exists()
    assert paths["tr_5"].exists()

    # Active deck protection prevents deletion even outside window
    paths["tr_0"].write_bytes(b"0" * 8192)
    cache.update_window(tracks, 4, active_deck_paths=[str(paths["tr_0"])], download_missing=False)
    assert paths["tr_0"].exists()

    # Repeat One keeps current track
    cache.update_window(tracks, 0, repeat_mode="one", download_missing=False)
    assert paths["tr_0"].exists()

    cache.shutdown(cleanup=True)
    assert not paths["tr_1"].exists()


def test_toggle_switch_and_thin_slider_api():
    _app()
    sw = ToggleSwitch("Test Toggle")
    events = []
    sw.toggled.connect(events.append)
    sw.setChecked(True)
    assert sw.isChecked() is True
    assert events == [True]

    sl = ThinSlider(Qt.Orientation.Horizontal)
    sl.setRange(10, 100)
    vals = []
    sl.valueChanged.connect(vals.append)
    sl.setValue(55)
    assert sl.value() == 55
    assert vals == [55]


def test_continuous_sliding_window_immediate_n_plus_4_and_status(tmp_path):
    _app()
    import time
    cache = SlidingWindowAudioCache(cache_dir=tmp_path)
    tracks = [
        TrackMeta(id=f"tr_{i}", title=f"Song {i}", artists=["Artist"], source_type="yandex")
        for i in range(6)
    ]

    downloaded_ids = []

    def _fake_dl(meta):
        tid = meta.id
        downloaded_ids.append(tid)
        p = tmp_path / f"{_safe_track_key(tid)}.mp3"
        p.write_bytes(b"0" * 8192)
        with cache._lock:
            cache._id_to_path[tid] = p
        return str(p)

    cache._download_track_with_retry = _fake_dl

    # Шаг 1: на индексе 0 загружаются 0..3 -> "Кэш: 3/3 впереди"
    cache.sync_sliding_cache(tracks, 0)
    deadline = time.time() + 2.0
    while time.time() < deadline and "3/3 впереди" not in cache.status_text():
        time.sleep(0.02)
    assert set(downloaded_ids) == {"tr_0", "tr_1", "tr_2", "tr_3"}
    assert "3/3 впереди" in cache.status_text()

    # Шаг 2: переход на индекс 1 мгновенно докачивает tr_4 (N+4)
    cache.sync_sliding_cache(tracks, 1)
    deadline = time.time() + 2.0
    while time.time() < deadline and ("tr_4" not in downloaded_ids or "3/3 впереди" not in cache.status_text()):
        time.sleep(0.02)
    assert "tr_4" in downloaded_ids
    assert cache.get_cached_path("tr_4") is not None
    assert "3/3 впереди" in cache.status_text()

    cache.shutdown(cleanup=True)
