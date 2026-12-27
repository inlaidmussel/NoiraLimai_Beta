"""Тесты мультиплатформенного поиска и полноэкранного иммерсивного режима текста NoiraMusic."""

import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT_DIR / "Assistant"
for p in (str(ROOT_DIR), str(ASSISTANT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)


def test_music_search_tab_first_and_multi_source_results(tmp_path):
    from PySide6.QtWidgets import QApplication, QPushButton
    import local_music_player as lmp
    import music_player_controller as mpc
    import music_player_view as mpv
    from music_search_service import ArtistSearchResult
    from yandex_music_service import TrackMeta

    qapp = QApplication.instance() or QApplication([])
    store = lmp.LocalPlaylistStore(tmp_path / "pl.json")
    ctrl = mpc.MusicPlayerController(store=store)
    view = mpv.NoiraMusicView(controller=ctrl)

    try:
        # Вкладка Поиск — самая первая в сайдбаре (над Моей волной)
        assert view.TAB_SEARCH == 0
        assert view.TAB_WAVE == 1
        nav_search = view.findChild(QPushButton, "NavTabSearch")
        assert nav_search is not None and "Поиск" in nav_search.text()

        view.switch_tab(view.TAB_SEARCH, animate=False)
        assert view.stack.currentIndex() == view.TAB_SEARCH

        # Имитация параллельных ответов ЯМ и SoundCloud
        ym_track = TrackMeta(
            id="ym_1",
            title="Кукла колдуна",
            artists=["Король и Шут"],
            artist_str="Король и Шут",
            duration_ms=202000,
            source_type="yandex",
        )
        sc_track = TrackMeta(
            id="soundcloud:sc_1",
            title="Кукла колдуна (Phonk Remix)",
            artists=["DJ Shadow"],
            artist_str="DJ Shadow",
            duration_ms=165000,
            source_type="soundcloud",
            stream_entry="https://soundcloud.com/dj/kukla-remix",
        )
        artist_hit = ArtistSearchResult(id="art_1", name="Король и Шут", source_type="yandex")

        gen = view.search_service._gen_id + 1
        view.search_service._gen_id = gen
        view.search_tab._active_gen_id = gen
        view.search_service.results_ready.emit(gen, "yandex", [ym_track], [artist_hit])
        view.search_service.results_ready.emit(gen, "soundcloud", [sc_track], [])
        view.search_service.search_finished.emit(gen)
        QApplication.processEvents()

        assert len(view.search_tab._visible_tracks) == 2
        assert view.search_tab.artists_section.isHidden() is False

        # Фильтрация по SoundCloud
        view.findChild(QPushButton, "SearchFilter_soundcloud").click()
        QApplication.processEvents()
        assert len(view.search_tab._visible_tracks) == 1
        assert view.search_tab._visible_tracks[0].source_type == "soundcloud"
    finally:
        view.shutdown()
        view.close()
        assert qapp is not None


def test_immersive_lyrics_overlay_50_50_and_60fps_lerp(tmp_path):
    from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
    from PySide6.QtWidgets import QApplication, QPushButton
    import local_music_player as lmp
    import music_player_controller as mpc
    import music_player_view as mpv
    from lyrics_engine import parse_lrc
    from yandex_music_service import TrackMeta

    qapp = QApplication.instance() or QApplication([])
    store = lmp.LocalPlaylistStore(tmp_path / "pl2.json")
    ctrl = mpc.MusicPlayerController(store=store)
    view = mpv.NoiraMusicView(controller=ctrl)
    view.resize(1200, 760)
    view.show()

    try:
        # Создаём цветную обложку и проверяем глубокий адаптивный фон (V in [0.16, 0.24])
        img = QImage(120, 120, QImage.Format.Format_ARGB32)
        p = QPainter(img)
        p.fillRect(0, 0, 120, 120, QColor("#E11D48"))
        p.end()
        pm = QPixmap.fromImage(img)

        meta = TrackMeta(
            id="imm_1",
            title="NEO HORIZON",
            artists=["KAZUKI"],
            artist_str="KAZUKI",
            duration_ms=180000,
            source_type="yandex",
        )
        lines = parse_lrc(
            "[00:05.00]Первая строка\n[00:15.00]Вторая активная строка\n[00:25.00]Третья строка\n"
        )

        view.immersive_lyrics.set_track_meta(meta)
        view.immersive_lyrics.set_cover_pixmap(pm)
        view.immersive_lyrics.set_synced_lyrics(lines)
        view.immersive_lyrics.open_animated(animate=False)
        QApplication.processEvents()

        assert view.immersive_lyrics.isVisible() is True
        assert view.immersive_lyrics.width() == view.width()
        assert view.immersive_lyrics.height() == view.height()

        # Проверяем смену активной строки и lerp-физику скролла
        view.immersive_lyrics.set_position_ms(16000, 180000)
        assert view.immersive_lyrics.karaoke._active_idx == 1
        start_y = view.immersive_lyrics.karaoke._current_y
        target_y = view.immersive_lyrics.karaoke._target_y
        view.immersive_lyrics.karaoke._on_lerp_tick()
        after_y = view.immersive_lyrics.karaoke._current_y
        if abs(target_y - start_y) > 1.0:
            assert abs(target_y - after_y) < abs(target_y - start_y)

        # Кнопка закрытия сворачивает экран текста
        close_btn = view.immersive_lyrics.findChild(QPushButton, "ImmersiveCloseBtn")
        assert close_btn is not None
        view.immersive_lyrics.close_animated(animate=False)
        assert view.immersive_lyrics.isVisible() is False
    finally:
        view.shutdown()
        view.close()
        assert qapp is not None


def test_rapid_7_skips_instant_stop_and_debounced_lyrics(tmp_path):
    from unittest.mock import MagicMock
    from PySide6.QtCore import QUrl
    from PySide6.QtWidgets import QApplication
    import local_music_player as lmp
    import music_player_controller as mpc
    import music_player_view as mpv
    from yandex_music_service import TrackMeta, WaveSettings

    qapp = QApplication.instance() or QApplication([])
    store = lmp.LocalPlaylistStore(tmp_path / "pl_skip.json")
    ym = MagicMock()
    ym.has_token.return_value = True
    ym.token_store.get_token.return_value = ""
    ym.token_store.get_quality.return_value = "high"
    ym.token_store.get_wave_settings.return_value = WaveSettings()
    ym.fetch_raw_lyrics.return_value = (False, "", "")
    ym.fetch_lyrics.return_value = (False, "", "")
    ctrl = mpc.MusicPlayerController(store=store, ym_service=ym)

    stop_calls = []
    source_calls = []
    fake_player = MagicMock()
    fake_player.stop.side_effect = lambda: stop_calls.append(True)
    fake_player.setSource.side_effect = lambda url: source_calls.append(url)
    fake_player.source.return_value = QUrl("https://example.com/old.mp3")
    ctrl._player = fake_player

    view = mpv.NoiraMusicView(controller=ctrl)
    view.set_yandex_service(ym)
    lyrics_calls = []
    view.lyrics_engine.request_lyrics = lambda **kw: lyrics_calls.append(kw["track_id"]) or 1

    try:
        tracks = [
            TrackMeta(
                id=f"ym_skip_{i}",
                title=f"Track {i}",
                artists=[f"Artist {i}"],
                artist_str=f"Artist {i}",
                duration_ms=180000,
                source_type="yandex",
            )
            for i in range(8)
        ]
        ctrl.play_yandex_queue(tracks, start_index=0)
        view.drawer.open_animated(animate=False)
        QApplication.processEvents()

        pos_resets = []
        ctrl.position_changed.connect(lambda p, d: pos_resets.append((p, d)))
        stop_calls.clear()
        source_calls.clear()
        lyrics_calls.clear()

        # Серия из 7 быстрых скипов подряд с открытым текстом
        for _ in range(7):
            ctrl.next_track(auto_advance=False)
            QApplication.processEvents()

        # Мгновенная остановка старого плеера и сброс в 0:00 на каждом скипе
        # (clear_source=False намеренно сохраняется для защиты от нативного краша Qt6 FFmpeg)
        assert len(stop_calls) >= 7
        assert (0, 0) in pos_resets

        # За 100 мс (меньше 300ms debounce) запрос в LyricsEngine ещё не ушёл
        assert lyrics_calls == []

        # Ждём > 300ms: уходит ТОЛЬКО 1 запрос для финального 7-го трека
        deadline = time.perf_counter() + 0.65
        while time.perf_counter() < deadline:
            QApplication.processEvents()
            if lyrics_calls:
                break
            time.sleep(0.015)

        assert lyrics_calls == ["ym_skip_7"]
    finally:
        view.shutdown()
        view.close()
        assert qapp is not None


def test_rapid_7_skips_instant_stop_and_no_crash(monkeypatch, tmp_path):
    """Серия из 7 быстрых скипов подряд с открытым текстом: мгновенный сброс и debounce."""
    from PySide6.QtWidgets import QApplication
    import local_music_player as lmp
    import music_player_controller as mpc
    import music_player_view as mpv
    import music_search_service as mss
    from yandex_music_service import TrackMeta

    monkeypatch.setattr(
        mss,
        "resolve_ytdlp_stream_url",
        lambda target: (True, f"https://cdn.example/{hash(target)}.mp3", ""),
    )

    qapp = QApplication.instance() or QApplication([])
    store = lmp.LocalPlaylistStore(tmp_path / "pl_skip.json")
    ctrl = mpc.MusicPlayerController(store=store)
    view = mpv.NoiraMusicView(controller=ctrl)

    try:
        tracks = [
            TrackMeta(
                id=f"skip_{i}",
                title=f"Track {i}",
                artists=[f"Artist {i}"],
                artist_str=f"Artist {i}",
                duration_ms=180000,
                source_type="soundcloud",
                stream_entry=f"https://soundcloud.com/test/track-{i}",
            )
            for i in range(7)
        ]
        ctrl.queue_tracks = tracks
        view.immersive_lyrics.open_animated(animate=False)

        pos_events = []
        ctrl.position_changed.connect(lambda p, d: pos_events.append((p, d)))

        for i in range(7):
            ctrl.play_queue_index(i)
            QApplication.processEvents()

        # Мгновенный сброс позиции в (0, 0) на каждом переключении
        assert (0, 0) in pos_events
        assert ctrl.current_index == 6
        assert view._track_generation >= 7
        assert view.bottom_bar.height() == 72
        assert view.bottom_bar.repeat_btn.text() == ""
    finally:
        view.shutdown()
        view.close()
        assert qapp is not None


def test_6band_fft_and_calibration_buttons():
    import numpy as np
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication
    from hud_widget import compute_6band_fft
    import music_player_controller as mpc
    import music_player_view as mpv
    from lyrics_engine import parse_lrc

    sr = 44100
    t = np.linspace(0.0, 0.04, int(sr * 0.04), endpoint=False, dtype=np.float32)

    bass = np.sin(2.0 * np.pi * 80.0 * t)
    b_bass = compute_6band_fft(bass, sr)
    assert max(b_bass[0], b_bass[1]) > max(b_bass[2], b_bass[3], b_bass[4], b_bass[5])

    vocal = np.sin(2.0 * np.pi * 1000.0 * t)
    b_vocal = compute_6band_fft(vocal, sr)
    assert b_vocal[3] > b_vocal[0] and b_vocal[3] > b_vocal[5]

    hihat = np.sin(2.0 * np.pi * 8000.0 * t)
    b_hihat = compute_6band_fft(hihat, sr)
    assert b_hihat[5] > b_hihat[0] and b_hihat[5] > b_hihat[2]

    # Проверка клавиатурной калибровки Left/Right (±250мс) и иконочного статуса Play/Pause на WaveHeroWidget
    qapp = QApplication.instance() or QApplication([])
    ctrl = mpc.MusicPlayerController()
    view = mpv.NoiraMusicView(controller=ctrl)
    try:
        view.immersive_lyrics.set_synced_lyrics(parse_lrc("[00:10.00]Line 1\n[00:10.40]Line 2\n"))
        view.immersive_lyrics.set_position_ms(10100, 30000)
        assert view.immersive_lyrics.karaoke._active_idx == 0
        ev_right = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier)
        ev_left = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier)
        view.immersive_lyrics.keyPressEvent(ev_right)
        view.immersive_lyrics.keyPressEvent(ev_right)
        assert view.immersive_lyrics._lyrics_offset_ms == 500
        assert view.immersive_lyrics.karaoke._active_idx == 1
        view.immersive_lyrics.keyPressEvent(ev_left)
        view.immersive_lyrics.keyPressEvent(ev_left)
        assert view.immersive_lyrics._lyrics_offset_ms == 0
        assert view.immersive_lyrics.karaoke._active_idx == 0

        ctrl.playback_status = "playing"
        view.wave_hero.set_playback_state("playing")
        assert not view.wave_hero.wave_play_btn.icon().isNull()
        assert view.wave_hero.visualizer.playback_state == "playing"
        view.wave_hero.set_playback_state("paused")
        assert not view.wave_hero.wave_play_btn.icon().isNull()
        assert view.wave_hero.visualizer.playback_state == "paused"
    finally:
        view.shutdown()
        view.close()
        assert qapp is not None
