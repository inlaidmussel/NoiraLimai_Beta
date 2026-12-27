import sys
import wave
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

ASSISTANT_DIR = Path(__file__).resolve().parent.parent / "Assistant"
if str(ASSISTANT_DIR) not in sys.path:
    sys.path.insert(0, str(ASSISTANT_DIR))

from music_player_controller import MusicPlayerController
from music_player_view import NoiraMusicView
from yandex_music_service import TrackMeta


def _app():
    return QApplication.instance() or QApplication([])


def test_rapid_track_skipping_stress_and_clean_shutdown(tmp_path):
    app = _app()
    ctrl = MusicPlayerController(store=None, ym_service=None)
    ctrl.store.get_repeat_mode = lambda: "off"
    view = NoiraMusicView(ctrl)

    tracks = []
    for i in range(10):
        p = tmp_path / f"track_{i}.wav"
        with wave.open(str(p), "w") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"\x00\x00" * 4000)
        tracks.append(
            TrackMeta(
                id=f"rapid_{i}",
                title=f"Rapid {i}",
                artists=["Artist"],
                source_type="local",
                local_path=str(p),
            )
        )

    ctrl.queue_mode = "collection"
    ctrl.queue_tracks = tracks

    count = [0]

    def _step():
        count[0] += 1
        if count[0] > 45:
            app.quit()
            return
        ctrl.play_queue_index(count[0] % len(tracks))

    timer = QTimer()
    timer.timeout.connect(_step)
    timer.start(8)
    app.exec()
    timer.stop()

    assert count[0] > 45
    assert ctrl.current_index == 45 % len(tracks)

    # _on_stream_resolved with empty URL must not raise NameError for undefined meta
    ctrl._on_stream_resolved(ctrl._resolve_token, ctrl.current_index, "Test", len(tracks), "", "err")

    view.shutdown()
    assert ctrl._shutting_down is True
