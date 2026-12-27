import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

ASSISTANT_DIR = Path(__file__).resolve().parent.parent / "Assistant"
if str(ASSISTANT_DIR) not in sys.path:
    sys.path.insert(0, str(ASSISTANT_DIR))

from lyrics_engine import LyricLine, LyricsEngine, _LyricsLookupWorker
from music_player_controller import MusicPlayerController
from noira_music_widgets import ImmersiveLyricsOverlay
from yandex_music_service import TrackMeta


def _app() -> QApplication:
    app = QApplication.instance()
    return app if app is not None else QApplication([])


def test_lyrics_engine_offset_persistence_and_duration_mismatch(tmp_path):
    _app()
    eng = LyricsEngine(cache_dir=tmp_path / "lrc_cache", enable_web=False, enable_whisper=True)
    eng.set_track_offset_ms("track_abc", 750)
    assert eng.get_track_offset_ms("track_abc") == 750

    eng2 = LyricsEngine(cache_dir=tmp_path / "lrc_cache", enable_web=False, enable_whisper=True)
    assert eng2.get_track_offset_ms("track_abc") == 750
    eng2.set_track_offset_ms("track_abc", 0)
    assert eng2.get_track_offset_ms("track_abc") == 0

    # Проверка: при несовпадении длительности > 2с для удалённого URL (без локального аудио)
    # воркер НЕ блокируется на Whisper, а отдаёт LRC с меткой [re:pending] без записи в кэш навсегда.
    cache_file = tmp_path / "lrc_cache" / "m.lrc"
    worker = _LyricsLookupWorker(
        token=1,
        track_key="tk_mismatch",
        track_id="tk_mismatch",
        artist="Artist",
        title="Track",
        duration_ms=200_000,
        source_type="search",
        audio_source="https://example.com/audio.mp3",
        cache_path=cache_file,
        ym_service=None,
        enable_web=True,
        enable_whisper=True,
        force_whisper=False,
        whisper_model_provider=lambda: None,
    )
    worker._fetch_from_lrclib = lambda a, t, d: ("[00:05.00]Line 1", "Line 1", 180_000)
    whisper_called = []
    worker._transcribe_with_whisper = lambda: (
        whisper_called.append(True) or [LyricLine(time_ms=12000, text="Aligned Vocal")]
    )

    emitted = []
    worker.ready.connect(lambda tok, k, lines, src, raw: emitted.append((src, lines, raw)))
    worker.run()
    assert whisper_called == []
    assert emitted and "Lrclib" in emitted[0][0]
    assert "[re:pending]" in emitted[0][2]
    assert not cache_file.exists()

    # Проверка: при force_whisper=True запускается Whisper-синхронизация
    worker_fw = _LyricsLookupWorker(
        token=2,
        track_key="tk_mismatch",
        track_id="tk_mismatch",
        artist="Artist",
        title="Track",
        duration_ms=200_000,
        source_type="search",
        audio_source="https://example.com/audio.mp3",
        cache_path=cache_file,
        ym_service=None,
        enable_web=True,
        enable_whisper=True,
        force_whisper=True,
        whisper_model_provider=lambda: None,
    )
    worker_fw._transcribe_with_whisper = lambda: (
        whisper_called.append(True) or [LyricLine(time_ms=12000, text="Aligned Vocal")]
    )
    emitted.clear()
    worker_fw.ready.connect(lambda tok, k, lines, src, raw: emitted.append((src, lines, raw)))
    worker_fw.run()
    assert whisper_called == [True]
    assert emitted and emitted[0][0] == "AI Whisper · Synced"
    assert emitted[0][1][0].time_ms == 12000


def test_immersive_calibration_pill_keyboard_and_persistence(tmp_path):
    _app()
    eng = LyricsEngine(cache_dir=tmp_path / "lrc_cache", enable_web=False, enable_whisper=False)
    ctrl = MusicPlayerController(store=None, ym_service=None)
    ov = ImmersiveLyricsOverlay(ctrl)
    try:
        ov.set_lyrics_engine(eng)

        t1 = TrackMeta(id="t1", title="Song 1", artists=["Art"], artist_str="Art", source_type="yandex")
        t2 = TrackMeta(id="t2", title="Song 2", artists=["Art"], artist_str="Art", source_type="yandex")

        ov.set_track_meta(t1)
        assert ov._lyrics_offset_ms == 0

        # Клавиатура Right/Left (шаг 0.25с) и сохранение сдвига на трек
        ev_right = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier)
        ev_left = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier)
        ov.keyPressEvent(ev_right)
        ov.keyPressEvent(ev_right)
        assert ov._lyrics_offset_ms == 500
        assert eng.get_track_offset_ms("t1") == 500

        ov.keyPressEvent(ev_left)
        assert ov._lyrics_offset_ms == 250
        assert eng.get_track_offset_ms("t1") == 250

        # Переключение на t2 сбрасывает в 0, возврат на t1 восстанавливает 250
        ov.set_track_meta(t2)
        assert ov._lyrics_offset_ms == 0
        ov.set_track_meta(t1)
        assert ov._lyrics_offset_ms == 250
    finally:
        ctrl.shutdown()
        eng.shutdown()
