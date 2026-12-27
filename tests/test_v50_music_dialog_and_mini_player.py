"""Tests for NoiraMusic dialog/voice NL controller and GlobalMiniPlayerBar."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT_DIR / "Assistant"
for p in (str(ROOT_DIR), str(ASSISTANT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from global_mini_player import GlobalMiniPlayerBar  # noqa: E402
from noira_music_dialog_bridge import (  # noqa: E402
    NoiraMusicDialogController,
    parse_noiramusic_intent,
)


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


class _FakeStore:
    def __init__(self) -> None:
        self.vol = 60
        self.shuffle = False
        self.repeat = "off"

    def get_volume(self) -> int:
        return self.vol

    def set_volume(self, v: int) -> int:
        self.vol = max(0, min(100, int(v)))
        return self.vol

    def set_shuffle(self, val: bool) -> bool:
        self.shuffle = bool(val)
        return self.shuffle

    def set_repeat_mode(self, mode: str) -> str:
        self.repeat = mode
        return self.repeat


class _FakeCtrl(QObject):
    playback_status_changed = Signal(str)
    current_track_meta_changed = Signal(object)
    position_changed = Signal(int, int)
    volume_mute_changed = Signal(int, bool)

    def __init__(self) -> None:
        super().__init__()
        self.store = _FakeStore()
        self.playback_status = "idle"
        self.is_muted = False
        self._last_position_ms = 42000
        self._meta = None
        self.queue_tracks = []
        self.calls = []
        self.ym_service = None

    def current_track_meta(self):
        return self._meta

    def pause(self):
        self.calls.append(("pause",))
        self.playback_status = "paused"
        self.playback_status_changed.emit("paused")
        return True, "Пауза."

    def resume(self):
        self.calls.append(("resume",))
        self.playback_status = "playing"
        self.playback_status_changed.emit("playing")
        return True, "Продолжаю."

    def toggle_play_pause(self):
        return self.pause() if self.playback_status == "playing" else self.resume()

    def next_track(self, auto_advance=False):
        self.calls.append(("next", auto_advance))
        return True, "Следующий трек."

    def prev_track(self):
        self.calls.append(("prev",))
        return True, "Предыдущий трек."

    def start_wave(self):
        self.calls.append(("wave",))
        return True, "Моя волна запущена."

    def start_artist_mix(self, artist):
        self.calls.append(("artist_mix", artist))
        return True, f"Волна по артисту {artist}."

    def like_current_track(self):
        self.calls.append(("like",))
        if self._meta:
            self._meta.liked = True
            self.current_track_meta_changed.emit(self._meta)
        return True, "Лайк поставлен."

    def toggle_like_current_track(self):
        self.calls.append(("toggle_like",))
        if self._meta:
            self._meta.liked = not self._meta.liked
            self.current_track_meta_changed.emit(self._meta)
        return True, "Лайк переключён."

    def dislike_and_skip_current_track(self):
        self.calls.append(("dislike",))
        return True, "Дизлайк и пропуск."

    def seek_ms(self, ms):
        self.calls.append(("seek_ms", ms))
        self._last_position_ms = ms

    def set_volume(self, v):
        val = self.store.set_volume(v)
        self.calls.append(("volume", val))
        self.volume_mute_changed.emit(val, self.is_muted)
        return val

    def set_muted(self, m):
        self.is_muted = bool(m)
        self.calls.append(("mute", self.is_muted))
        self.volume_mute_changed.emit(self.store.vol, self.is_muted)
        return self.is_muted

    def toggle_mute(self):
        return self.set_muted(not self.is_muted)

    def play_yandex_queue(self, tracks, start_index=0):
        self.calls.append(("play_yandex_queue", len(tracks), start_index))
        return True, "OK"


def test_parse_noiramusic_smart_priority_and_intents():
    # Discord and system exclusions MUST return None
    assert parse_noiramusic_intent("включи музыку в дискорд", player_active=True) is None
    assert parse_noiramusic_intent("discord skip", player_active=True) is None
    assert parse_noiramusic_intent("громкость системы 50", player_active=True) is None
    assert parse_noiramusic_intent("выключи пк", player_active=True) is None
    assert parse_noiramusic_intent("включи cs2", player_active=False) is None

    # Short generic words route to NoiraMusic ONLY when player_active=True
    assert parse_noiramusic_intent("пауза", player_active=False) is None
    assert parse_noiramusic_intent("дальше", player_active=False) is None
    assert parse_noiramusic_intent("тише", player_active=False) is None
    assert parse_noiramusic_intent("пауза", player_active=True) == ("pause", None)
    assert parse_noiramusic_intent("дальше", player_active=True) == ("next", None)
    assert parse_noiramusic_intent("тише", player_active=True) == ("volume_rel", -15)

    # Full natural commands work even when player is idle
    assert parse_noiramusic_intent("включи мою волну") == ("wave", None)
    assert parse_noiramusic_intent("в стиле Daft Punk") == ("artist_mix", "Daft Punk")
    assert parse_noiramusic_intent("включи Nirvana Smells Like Teen Spirit") == ("search_play", "Nirvana Smells Like Teen Spirit")
    assert parse_noiramusic_intent("включи любимое") == ("playlist_liked", None)
    assert parse_noiramusic_intent("включи плейлист дня") == ("playlist_daily", None)
    assert parse_noiramusic_intent("что сейчас играет?") == ("now_playing", None)
    assert parse_noiramusic_intent("поставь лайк") == ("like", None)
    assert parse_noiramusic_intent("дизлайк") == ("dislike", None)
    assert parse_noiramusic_intent("перемешай") == ("shuffle", True)
    assert parse_noiramusic_intent("повтор трека") == ("repeat", "one")
    assert parse_noiramusic_intent("перемотай на 1:30") == ("seek_abs", 90000)
    assert parse_noiramusic_intent("перемотай вперёд на 30 сек", player_active=True) == ("seek_rel", 30000)
    assert parse_noiramusic_intent("громкость музыки 40%") == ("volume", 40)


def test_dialog_controller_executes_commands_and_now_playing():
    _app()
    ctrl = _FakeCtrl()
    ctrl._meta = SimpleNamespace(
        id="t1", title="SUPERFRESH", artist_str="ELLA", artists=["ELLA"],
        duration_ms=180000, liked=False, cover_url="",
    )
    ctrl.playback_status = "playing"

    dc = NoiraMusicDialogController(ctrl_getter=lambda: ctrl)
    ok, msg = dc.try_handle("что сейчас играет?")
    assert ok is True and "SUPERFRESH" in msg and "ELLA" in msg

    ok, msg = dc.try_handle("перемотай на 1:15")
    assert ok is True and ("seek_ms", 75000) in ctrl.calls

    ok, _msg = dc.try_handle("перемешай")
    assert ok is True and ctrl.store.shuffle is True

    ok, _msg = dc.try_handle("повтор трека")
    assert ok is True and ctrl.store.repeat == "one"

    ok, _msg = dc.try_handle("громкость музыки 35%")
    assert ok is True and ctrl.store.vol == 35

    ok, _msg = dc.try_handle("лайк")
    assert ok is True and ctrl._meta.liked is True
    dc.shutdown()


def test_global_mini_player_visibility_controls_and_dismiss():
    _app()
    ctrl = _FakeCtrl()
    bar = GlobalMiniPlayerBar(controller=ctrl)

    # Idle -> hidden
    assert bar.isHidden() is True

    # Load track + play -> visible
    meta1 = SimpleNamespace(
        id="t1", title="Track One", artist_str="Artist A", artists=["Artist A"],
        duration_ms=200000, liked=False, cover_url="",
    )
    ctrl._meta = meta1
    ctrl.current_track_meta_changed.emit(meta1)
    ctrl.playback_status_changed.emit("playing")
    assert bar.isHidden() is False
    assert "Track One" in bar.title_btn.text()

    # Paused -> stays visible
    ctrl.playback_status_changed.emit("paused")
    assert bar.isHidden() is False

    # Dismiss hides for current track
    bar.dismiss_current()
    assert bar.isHidden() is True

    # Next track auto-shows again
    meta2 = SimpleNamespace(
        id="t2", title="Track Two", artist_str="Artist B", artists=["Artist B"],
        duration_ms=150000, liked=True, cover_url="",
    )
    ctrl._meta = meta2
    ctrl.current_track_meta_changed.emit(meta2)
    assert bar.isHidden() is False

    # Hidden on NoiraMusic tab itself
    bar.set_on_music_tab(True)
    assert bar.isHidden() is True
    bar.set_on_music_tab(False)
    assert bar.isHidden() is False

    # Transport & open signals
    opened = []
    bar.open_music_requested.connect(lambda: opened.append(True))
    bar.cover_btn.click()
    assert opened == [True]
    bar.next_btn.click()
    assert ("next", False) in ctrl.calls
    bar.like_btn.click()
    assert ("toggle_like",) in ctrl.calls

    # Idle -> hidden
    ctrl.playback_status_changed.emit("idle")
    assert bar.isHidden() is True
    bar.shutdown()
