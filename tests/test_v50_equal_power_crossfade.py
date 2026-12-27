import math
import sys
import time
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QApplication

ASSISTANT_DIR = Path(__file__).resolve().parent.parent / "Assistant"
if str(ASSISTANT_DIR) not in sys.path:
    sys.path.insert(0, str(ASSISTANT_DIR))

from music_player_controller import MusicPlayerController
from yandex_music_service import TrackMeta


def _app():
    return QApplication.instance() or QApplication([])


class _FakeDeck:
    def __init__(self):
        self.src = QUrl()
        self.playing = False
        self.paused = False
        self.stopped = False
        self.pos = 0
        self.dur = 120000

    def setSource(self, url: QUrl):
        self.src = url

    def source(self) -> QUrl:
        return self.src

    def play(self):
        self.playing = True
        self.paused = False
        self.stopped = False

    def pause(self):
        self.paused = True
        self.playing = False

    def stop(self):
        self.stopped = True
        self.playing = False
        self.paused = False

    def setPosition(self, p: int):
        self.pos = p

    def position(self) -> int:
        return self.pos

    def duration(self) -> int:
        return self.dur

    def playbackState(self):
        if self.playing:
            return QMediaPlayer.PlaybackState.PlayingState
        if self.paused:
            return QMediaPlayer.PlaybackState.PausedState
        return QMediaPlayer.PlaybackState.StoppedState


class _FakeOut:
    def __init__(self):
        self.vol = 1.0
        self.muted = False

    def setVolume(self, v: float):
        self.vol = v

    def setMuted(self, m: bool):
        self.muted = m


def test_prebuffer_15s_and_equal_power_crossfade_with_ducking(tmp_path):
    _app()
    ctrl = MusicPlayerController(store=None, ym_service=None)
    ctrl.store.set_volume(80)
    ctrl.store.get_repeat_mode = lambda: "off"
    ctrl._deck_a = _FakeDeck()
    ctrl._deck_b = _FakeDeck()
    ctrl._out_a = _FakeOut()
    ctrl._out_b = _FakeOut()
    ctrl._active_deck = "a"
    ctrl._player = ctrl._deck_a
    ctrl._audio_output = ctrl._out_a

    f1 = tmp_path / "t1.mp3"
    f2 = tmp_path / "t2.mp3"
    f1.write_bytes(b"1")
    f2.write_bytes(b"2")

    t1 = TrackMeta(id="1", title="Track One", artists=["A1"], source_type="local", local_path=str(f1))
    t2 = TrackMeta(id="2", title="Track Two", artists=["A2"], source_type="local", local_path=str(f2))
    ctrl._deck_a.setSource(QUrl.fromLocalFile(str(f1)))
    ctrl._deck_a.play()
    ctrl.queue_mode = "wave"
    ctrl.queue_tracks = [t1, t2]
    ctrl._current_index = 0
    ctrl._is_playing = True
    ctrl._duration_ms = 60000

    meta_events = []
    ctrl.current_track_meta_changed.connect(meta_events.append)

    # 1. За 14с до конца запускается предбуферизация на деку B
    ctrl._on_qt_position(46000)
    assert ctrl._prebuffer_started is True
    assert ctrl._prebuffer_target_idx == 1
    assert Path(ctrl._deck_b.src.toLocalFile()) == f2
    assert ctrl._deck_b.playing is True
    assert ctrl._out_b.vol == 0.0

    # При BufferedMedia резервная дека ставится на паузу в памяти
    ctrl._on_deck_media_status("b", QMediaPlayer.MediaStatus.BufferedMedia)
    assert ctrl._prebuffer_ready is True
    assert ctrl._deck_b.paused is True

    # 2. За 3.4с до конца стартует Equal-Power кроссфейд и UI сразу переключается на Track Two
    ctrl._on_qt_position(56600)
    assert ctrl._crossfade_active is True
    assert ctrl._active_deck == "b"
    assert ctrl._current_index == 1
    assert meta_events and meta_events[-1].id == "2"
    assert ctrl._deck_b.playing is True

    # Проверяем кривую равной мощности в середине перехода (t = 0.5) + Audio Ducking (0.25)
    ctrl.ducking._factor = 0.25
    ctrl._crossfade_started_ts = time.monotonic() - 1.75
    ctrl._on_crossfade_tick()
    expected = 0.80 * 0.25 * math.cos(0.5 * math.pi / 2.0)
    assert abs(ctrl._out_a.vol - expected) < 0.03
    assert abs(ctrl._out_b.vol - expected) < 0.03

    # 3. Пауза во время кроссфейда ставит на паузу обе деки
    ctrl.pause()
    assert ctrl._deck_a.paused is True
    assert ctrl._deck_b.paused is True
    assert not ctrl._crossfade_timer.isActive()

    ctrl.resume()
    assert ctrl._deck_a.playing is True
    assert ctrl._deck_b.playing is True
    assert ctrl._crossfade_timer.isActive()

    # 4. Завершение кроссфейда останавливает и очищает старую деку A
    ctrl._crossfade_started_ts = time.monotonic() - 4.0
    ctrl._on_crossfade_tick()
    assert ctrl._crossfade_active is False
    assert ctrl._deck_a.stopped is True
    assert ctrl._deck_a.src.isEmpty()
    assert abs(ctrl._out_b.vol - (0.80 * 0.25)) < 0.001

    # 5. Ручной стоп/скип очищает обе деки
    ctrl._stop_player_immediately()
    assert ctrl._deck_a.stopped is True
    assert ctrl._deck_b.stopped is True
