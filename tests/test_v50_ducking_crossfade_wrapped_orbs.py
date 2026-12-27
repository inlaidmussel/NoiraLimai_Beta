import sys
import time
from pathlib import Path

from PySide6.QtWidgets import QApplication

ASSISTANT_DIR = Path(__file__).resolve().parent.parent / "Assistant"
if str(ASSISTANT_DIR) not in sys.path:
    sys.path.insert(0, str(ASSISTANT_DIR))

from audio_ducking_service import AudioDuckingController
from listening_stats import ListeningStatsStore
from music_player_controller import MusicPlayerController
from music_player_view import NoiraMusicView
from noira_music_widgets import AliveMoodOrb, MusicSettingsTabWidget, WaveHeroWidget, WrappedTabWidget
from yandex_music_service import TrackMeta


def _app() -> QApplication:
    app = QApplication.instance()
    return app if app is not None else QApplication([])


def test_audio_ducking_and_dual_deck_crossfade(tmp_path, monkeypatch):
    _app()
    duck = AudioDuckingController(config_path=tmp_path / "duck.json")
    assert duck.enabled is True
    duck.set_enabled(False)
    assert AudioDuckingController(config_path=tmp_path / "duck.json").enabled is False
    duck.set_enabled(True)

    duck.set_voice_listening(True)
    assert duck.is_ducked is True
    duck._on_anim_value(0.20)
    assert duck.factor == 0.20
    duck.stop_monitoring()

    ctrl = MusicPlayerController(store=None, ym_service=None)
    monkeypatch.setattr(ctrl.store, "get_repeat_mode", lambda: "off")
    try:
        assert ctrl._deck_a is not None and ctrl._deck_b is not None
        sb_id, _, _ = ctrl._standby_deck()
        assert sb_id == "b"

        # Проверка триггера кроссфейда за 4с до конца
        triggered = []
        monkeypatch.setattr(ctrl, "_maybe_trigger_crossfade", lambda: triggered.append(True))
        ctrl._is_playing = True
        ctrl._duration_ms = 180_000
        ctrl._on_qt_position(176_500)
        assert triggered == [True]
    finally:
        ctrl.ducking.stop_monitoring()
        ctrl.shutdown()


def test_listening_stats_and_wrapped_tab(tmp_path):
    _app()
    now = time.time()
    stats = ListeningStatsStore(path=tmp_path / "stats.json")
    stats.record_listen(track_id="1", title="Track A", artist="Artist X", seconds=120.0, is_new_play=True, now_ts=now)
    stats.record_listen(track_id="2", title="Track B", artist="Artist X", seconds=60.0, is_new_play=True, now_ts=now - 2 * 86400)
    stats.record_listen(track_id="3", title="Old Track", artist="Old Art", seconds=300.0, is_new_play=True, now_ts=now - 20 * 86400)

    s7 = stats.get_summary("7d", now_ts=now)
    assert s7["total_minutes"] == 3
    assert s7["top_artist"]["name"] == "Artist X"
    assert len(s7["top_tracks"]) == 2

    s30 = stats.get_summary("30d", now_ts=now)
    assert s30["total_minutes"] == 8
    assert len(s30["top_tracks"]) == 3

    ctrl = MusicPlayerController(store=None, ym_service=None)
    ctrl.stats_store = stats
    wrapped = WrappedTabWidget(ctrl)
    assert wrapped.findChild(type(wrapped.hero_card), "WrappedTopArtistCard") is not None
    assert wrapped.findChild(type(wrapped.build_mix_btn), "WrappedBuildMixBtn") is not None
    assert "Artist X" in wrapped.top_artist_lbl.text()
    ctrl.ducking.stop_monitoring()


def test_alive_mood_orbs_and_settings_ducking_checkbox():
    _app()
    ctrl = MusicPlayerController(store=None, ym_service=None)
    hero = WaveHeroWidget(ctrl)
    assert len(hero._mix_tiles) == 5
    speeds = set()
    icons = set()
    for tile in hero._mix_tiles:
        assert isinstance(tile.sphere, AliveMoodOrb)
        speeds.add(tile.sphere._speed_mult)
        icons.add(tile.sphere._icon_svg)
        tile.sphere.set_cursor_offset(10.0, -4.0)
        assert tile.sphere._target_mag_x != 0.0

    # У всех 5 сфер уникальные иконки и разные скорости дыхания
    assert len(icons) == 5
    assert len(speeds) == 5

    ms = MusicSettingsTabWidget(ctrl)
    assert ms.findChild(type(ms.audio_ducking_cb), "AudioDuckingCheckBox") is not None

    view = NoiraMusicView(controller=ctrl)
    assert view.findChild(type(view._nav_buttons[0]), "NavTabWrapped") is not None
    view.shutdown()
    ctrl.ducking.stop_monitoring()
