"""Unit-тесты единого контроллера NoiraMusic (Milestone M2)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QApplication

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT_DIR / "Assistant"
for p in (str(ROOT_DIR), str(ASSISTANT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import local_music_player as lmp  # noqa: E402
import music_player_controller as mpc  # noqa: E402
from yandex_music_service import TrackMeta, WaveSettings, YandexTokenStore  # noqa: E402


def _ensure_qt_app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _make_track(idx: int, *, liked: bool = False, batch_id: str = "batch-1") -> TrackMeta:
    return TrackMeta(
        id=f"{100 + idx}:{200 + idx}",
        title=f"Track {idx}",
        artists=[f"Artist {idx}"],
        artist_str=f"Artist {idx}",
        album_title=f"Album {idx}",
        duration_ms=180000,
        cover_url=f"https://example.com/cover_{idx}.jpg",
        source_type="yandex",
        liked=liked,
        batch_id=batch_id,
        station_id="user:onyourwave",
        lyrics_available=True,
    )


class _FakeMediaPlayer:
    def __init__(self) -> None:
        self.sources: list[QUrl] = []
        self.play_calls = 0
        self.pause_calls = 0
        self.stop_calls = 0
        self.positions: list[int] = []
        self._source = QUrl()

    def setSource(self, url: QUrl) -> None:
        self._source = url
        self.sources.append(url)

    def source(self) -> QUrl:
        return self._source

    def play(self) -> None:
        self.play_calls += 1

    def pause(self) -> None:
        self.pause_calls += 1

    def stop(self) -> None:
        self.stop_calls += 1

    def setPosition(self, pos: int) -> None:
        self.positions.append(int(pos))


class _FakeAudioOutput:
    def __init__(self) -> None:
        self.volumes: list[float] = []
        self.muted: bool = False

    def setVolume(self, vol: float) -> None:
        self.volumes.append(float(vol))

    def setMuted(self, muted: bool) -> None:
        self.muted = bool(muted)


class _FakeYandexMusicService(QObject):
    stream_url_resolved = Signal(int, str, str, str)
    wave_batch_loaded = Signal(list, str, bool, str, int)
    track_like_updated = Signal(str, bool, bool)

    def __init__(self, token_store: YandexTokenStore, *, has_tok: bool = True) -> None:
        super().__init__()
        self.token_store = token_store
        self._has_token = has_tok
        self.resolve_calls: list[tuple[int, str, bool]] = []
        self.start_wave_calls: list[tuple[WaveSettings, int]] = []
        self.next_batch_calls: list[tuple[str, int]] = []
        self.update_settings_calls: list[WaveSettings] = []
        self.feedback_calls: list[dict] = []
        self.like_calls: list[tuple[str, bool]] = []
        self.invalidated_ids: list[str | None] = []
        self.preloaded_batches: list[list[TrackMeta]] = []
        self.lyrics_requests: list[str] = []

    def has_token(self) -> bool:
        return self._has_token

    def resolve_stream_url_async(
        self,
        resolve_token: int,
        track_id: str,
        quality: str | None = None,
        force_refresh: bool = False,
    ) -> None:
        self.resolve_calls.append((resolve_token, track_id, force_refresh))

    def start_wave_async(
        self,
        wave_settings: WaveSettings | None = None,
        generation_id: int = 0,
    ) -> None:
        self.start_wave_calls.append((wave_settings or WaveSettings(), generation_id))

    def fetch_next_wave_batch_async(self, last_track_id: str, generation_id: int = 0) -> None:
        self.next_batch_calls.append((last_track_id, generation_id))

    def update_wave_settings_async(self, settings: WaveSettings) -> None:
        self.update_settings_calls.append(settings)

    def send_rotor_feedback_async(
        self,
        feedback_type: str,
        track_id: str = "",
        total_played_seconds: float = 0.0,
        batch_id: str = "",
        station_id: str = "user:onyourwave",
    ) -> None:
        self.feedback_calls.append(
            {
                "type": feedback_type,
                "track_id": track_id,
                "total_played_seconds": total_played_seconds,
                "batch_id": batch_id,
                "station_id": station_id,
            }
        )

    def toggle_like_async(self, track_id: str, liked: bool) -> None:
        self.like_calls.append((track_id, liked))

    def invalidate_stream_cache(self, track_id: str | None = None) -> None:
        self.invalidated_ids.append(track_id)

    def preload_covers(self, tracks: list[TrackMeta], max_count: int = 5) -> None:
        self.preloaded_batches.append(list(tracks[:max_count]))

    def fetch_lyrics_async(self, track_id: str) -> None:
        self.lyrics_requests.append(track_id)


def _make_controller(
    tmp_path: Path,
    *,
    ym_service: _FakeYandexMusicService | None = None,
) -> tuple[lmp.LocalMusicPlayerController, _FakeMediaPlayer, _FakeAudioOutput]:
    _ensure_qt_app()
    from music_recommender import MusicRecommender
    from music_taste_engine import MusicTasteEngine

    store = lmp.LocalPlaylistStore(store_path=tmp_path / "playlists.json")
    ctrl = lmp.LocalMusicPlayerController(store=store, ym_service=ym_service)
    if hasattr(ctrl, "taste_engine") and ctrl.taste_engine is not None:
        ctrl.taste_engine.close()
    ctrl.taste_engine = MusicTasteEngine(storage_path=tmp_path / "taste.db")
    ctrl.recommender = MusicRecommender(ctrl.taste_engine)
    fake_player = _FakeMediaPlayer()
    fake_audio = _FakeAudioOutput()
    ctrl._player = fake_player
    ctrl._audio_output = fake_audio
    return ctrl, fake_player, fake_audio


def test_local_and_ymstream_backward_compatibility(tmp_path, monkeypatch):
    import yandex_music_importer as ymi

    ctrl, fake_player, _ = _make_controller(tmp_path, ym_service=None)
    assert isinstance(ctrl, lmp.LocalMusicPlayerController)
    assert isinstance(ctrl, mpc.MusicPlayerController)
    assert ctrl.queue_mode == "local"
    assert ctrl.current_track_title() == "Трек не выбран"

    # Пустой плейлист -> обновлённое сообщение NoiraMusic без "MP3-плеер"/"MP3-треки"
    ok_empty, msg_empty = ctrl.toggle_play_pause()
    assert ok_empty is False
    assert "MP3" not in msg_empty

    # Локальные файлы + ymstream://
    f1 = tmp_path / "Alpha Song.mp3"
    f1.write_bytes(b"ID3" + b"\x00" * 64)
    f2 = tmp_path / "Beta Song.mp3"
    f2.write_bytes(b"ID3" + b"\x00" * 64)
    stream_entry = ymi.make_stream_entry("Gamma Stream", "Gamma Stream")

    added = ctrl.add_external_files([str(f1)])
    assert added == 1
    ctrl.store.add_entries(ctrl.store.get_active_playlist(), [stream_entry, str(f2)])

    wave_events: list[bool] = []
    ctrl.wave_state_changed.connect(wave_events.append)

    ok_play, _ = ctrl.play_index(0)
    assert ok_play is True
    assert ctrl.queue_mode == "local"
    assert wave_events[-1] is False
    assert ctrl.current_track_title() == "Alpha Song"
    assert ctrl.playback_status == "playing"
    assert fake_player.play_calls == 1

    # Проверяем ymstream:// разрешение через поток
    monkeypatch.setattr(
        ymi,
        "resolve_audio_stream_url",
        lambda q: (True, f"https://stream.local/{q.replace(' ', '_')}.mp3", ""),
    )
    ok_stream, _ = ctrl.play_index(1)
    assert ok_stream is True
    assert ctrl.current_track_title() == "Gamma Stream"

    app = _ensure_qt_app()
    for _ in range(50):
        app.processEvents()
        if fake_player.sources and "Gamma_Stream" in fake_player.sources[-1].toString():
            break
    assert fake_player.sources[-1].toString().endswith("Gamma_Stream.mp3")

    # EndOfMedia с repeat="one" повторяет текущий трек
    ctrl.store.set_repeat_mode("one")
    ctrl._on_qt_media_status(QMediaPlayer.MediaStatus.EndOfMedia)
    assert ctrl.current_index == 1

    # EndOfMedia с repeat="off" на последнем треке ставит на паузу
    ctrl.store.set_repeat_mode("off")
    ctrl.play_index(2)
    assert ctrl.current_track_title() == "Beta Song"
    ctrl._on_qt_media_status(QMediaPlayer.MediaStatus.EndOfMedia)
    assert ctrl._is_playing is False
    assert ctrl.playback_status == "paused"

    # Проверка обновлённых сообщений pause / remote
    ok_p, msg_p = ctrl.pause()
    assert ok_p is True and "NoiraMusic" in msg_p
    ok_v, msg_v = ctrl.handle_remote_command("volume", 42)
    assert ok_v is True and "NoiraMusic" in msg_v
    ok_bad, msg_bad = ctrl.handle_remote_command("unknown_cmd")
    assert ok_bad is False and "NoiraMusic" in msg_bad


def test_wave_unauthenticated_emits_cta_without_hanging_loading(tmp_path):
    token_store = YandexTokenStore(config_path=tmp_path / "ym_cfg.json")
    ym_unauth = _FakeYandexMusicService(token_store, has_tok=False)

    # 1. Без токена
    ctrl, _, _ = _make_controller(tmp_path, ym_service=ym_unauth)
    statuses: list[str] = []
    wave_states: list[bool] = []
    ctas: list[str] = []
    ctrl.playback_status_changed.connect(statuses.append)
    ctrl.wave_state_changed.connect(wave_states.append)
    ctrl.auth_required_for_wave.connect(ctas.append)

    ok, msg = ctrl.start_wave()
    assert ok is False
    assert "Настройки" in msg
    assert statuses == ["loading", "idle"]
    assert wave_states == [True, False]
    assert len(ctas) == 1
    assert ctrl.playback_status == "idle"

    # 2. С ym_service=None
    ctrl_none, _, _ = _make_controller(tmp_path, ym_service=None)
    ctas_none: list[str] = []
    ctrl_none.auth_required_for_wave.connect(ctas_none.append)
    ok_none, _ = ctrl_none.start_wave()
    assert ok_none is False
    assert ctrl_none.playback_status == "idle"
    assert len(ctas_none) == 1


def test_wave_start_prefetch_reseed_dedup_and_race_guard(tmp_path):
    token_store = YandexTokenStore(config_path=tmp_path / "ym_cfg.json")
    ym = _FakeYandexMusicService(token_store, has_tok=True)
    ctrl, fake_player, _ = _make_controller(tmp_path, ym_service=ym)

    wave_states: list[bool] = []
    ctrl.wave_state_changed.connect(wave_states.append)

    custom_ws = WaveSettings(mood_energy="active", diversity="discover", language="russian")
    ok, _ = ctrl.start_wave(custom_ws)
    assert ok is True
    assert ctrl.queue_mode == "wave"
    assert ctrl.playback_status == "loading"
    assert wave_states[-1] is True
    assert len(ym.start_wave_calls) == 1
    gen1 = ym.start_wave_calls[0][1]
    assert token_store.get_wave_settings() == custom_ws

    # Имитируем приход 4 треков первой волны (4-ступенчатый скорер ранжирует пул; порог < 5 треков запускает prefetch)
    batch1 = [_make_track(1, batch_id="b1"), _make_track(2, batch_id="b1"), _make_track(3, batch_id="b1"), _make_track(4, batch_id="b1")]
    ym.wave_batch_loaded.emit(batch1, "b1", False, "", gen1)

    assert len(ctrl.queue_tracks) == 4
    assert {t.id for t in ctrl.queue_tracks} == {t.id for t in batch1}
    first_id = ctrl.queue_tracks[0].id
    second_id = ctrl.queue_tracks[1].id
    anchor_id = ctrl.queue_tracks[-1].id
    assert ctrl.current_index == 0
    assert any(f["type"] == "radio_started" and f["batch_id"] == "b1" for f in ym.feedback_calls)
    assert len(ym.resolve_calls) == 1
    tok1, tid1, force1 = ym.resolve_calls[0]
    assert tid1 == first_id and force1 is False

    # Старый токен не должен ломать более новый вызов play_queue_index
    ctrl.play_queue_index(1)
    tok2, tid2, _ = ym.resolve_calls[-1]
    assert tok2 > tok1 and tid2 == second_id

    # Приходит устаревший stream_url от tok1 -> игнорируется
    ym.stream_url_resolved.emit(tok1, tid1, "https://cdn.example/stale.mp3", "")
    assert fake_player.sources == []

    # Приходит актуальный stream_url от tok2 -> начинает играть и вызывает prefetch!
    ym.stream_url_resolved.emit(tok2, tid2, "https://cdn.example/track2.mp3", "")
    assert len(fake_player.sources) == 1
    assert fake_player.sources[0].toString() == "https://cdn.example/track2.mp3"
    assert ctrl.playback_status == "playing"
    assert len(ym.next_batch_calls) == 1
    assert ym.next_batch_calls[0] == (anchor_id, gen1)

    # Приходит второй батч с одним дубликатом (Track 4) и двумя новыми треками
    prev_ids = [t.id for t in ctrl.queue_tracks]
    batch2 = [_make_track(4, batch_id="b2"), _make_track(5, batch_id="b2"), _make_track(6, batch_id="b2")]
    ym.wave_batch_loaded.emit(batch2, "b2", True, "", gen1)
    assert [t.id for t in ctrl.queue_tracks[:4]] == prev_ids
    assert set(t.id for t in ctrl.queue_tracks[4:]) == {batch2[1].id, batch2[2].id}

    # Обновление WaveSettings: сбрасывает несыгранный хвост после current_index (1) и запрашивает новый seed
    new_ws = WaveSettings(mood_energy="calm", diversity="favorite", language="any")
    ctrl.update_wave_settings(new_ws)
    assert len(ym.update_settings_calls) == 1
    assert len(ctrl.queue_tracks) == 2  # только треки [0, 1]
    assert len(ym.start_wave_calls) == 2
    gen2 = ym.start_wave_calls[1][1]
    assert gen2 > gen1

    # Устаревший batch с gen1 должен быть проигнорирован
    ym.wave_batch_loaded.emit([_make_track(99, batch_id="old")], "old", True, "", gen1)
    assert len(ctrl.queue_tracks) == 2

    # Новый re-seed batch с gen2 добавляется после текущего трека и шлёт radio_started
    reseed_tracks = [_make_track(10, batch_id="b3"), _make_track(11, batch_id="b3")]
    ym.wave_batch_loaded.emit(reseed_tracks, "b3", False, "", gen2)
    assert len(ctrl.queue_tracks) == 4
    assert {ctrl.queue_tracks[2].id, ctrl.queue_tracks[3].id} == {reseed_tracks[0].id, reseed_tracks[1].id}
    assert any(f["type"] == "radio_started" and f["batch_id"] == "b3" for f in ym.feedback_calls)


def test_pause_aware_telemetry_end_of_media_and_skip(tmp_path, monkeypatch):
    fake_now = [100.0]
    monkeypatch.setattr(mpc.time, "monotonic", lambda: fake_now[0])

    token_store = YandexTokenStore(config_path=tmp_path / "ym_cfg.json")
    ym = _FakeYandexMusicService(token_store, has_tok=True)
    ctrl, _, _ = _make_controller(tmp_path, ym_service=ym)

    ctrl.start_wave()
    gen = ym.start_wave_calls[0][1]
    tracks = [_make_track(1, batch_id="b1"), _make_track(2, batch_id="b1"), _make_track(3, batch_id="b1")]
    ym.wave_batch_loaded.emit(tracks, "b1", False, "", gen)

    # Старт первого трека на t=100.0
    first_t = ctrl.queue_tracks[0]
    second_t = ctrl.queue_tracks[1]
    tok1 = ym.resolve_calls[-1][0]
    ym.stream_url_resolved.emit(tok1, first_t.id, "https://cdn.example/1.mp3", "")
    assert any(f["type"] == "track_started" and f["track_id"] == first_t.id for f in ym.feedback_calls)

    # Играем 12.5 секунд, затем пауза на 60 секунд (не должна попасть в telemetry!), затем ещё 4.25 секунд
    fake_now[0] = 112.5
    ctrl.pause()
    assert ctrl.playback_status == "paused"
    fake_now[0] = 172.5
    ctrl.resume()
    assert ctrl.playback_status == "playing"
    fake_now[0] = 176.75

    # EndOfMedia -> track_finished с total_played_seconds == 16.75
    ctrl._on_qt_media_status(QMediaPlayer.MediaStatus.EndOfMedia)
    finished = [f for f in ym.feedback_calls if f["type"] == "track_finished"]
    assert len(finished) == 1
    assert finished[0]["track_id"] == first_t.id
    assert abs(finished[0]["total_played_seconds"] - 16.75) < 0.01

    # Старт второго трека на t=176.75, слушаем 3.5 сек, затем ручной skip
    tok2 = ym.resolve_calls[-1][0]
    ym.stream_url_resolved.emit(tok2, second_t.id, "https://cdn.example/2.mp3", "")
    fake_now[0] = 180.25
    ctrl.next_track(auto_advance=False)
    skips = [f for f in ym.feedback_calls if f["type"] == "skip"]
    assert len(skips) == 1
    assert skips[0]["track_id"] == second_t.id
    assert abs(skips[0]["total_played_seconds"] - 3.5) < 0.01


def test_like_toggle_dislike_and_collection_mode_transitions(tmp_path):
    token_store = YandexTokenStore(config_path=tmp_path / "ym_cfg.json")
    ym = _FakeYandexMusicService(token_store, has_tok=True)
    ctrl, _, _ = _make_controller(tmp_path, ym_service=ym)

    # Волна
    ctrl.start_wave()
    gen = ym.start_wave_calls[0][1]
    t1 = _make_track(1, liked=False, batch_id="bw")
    t2 = _make_track(2, liked=False, batch_id="bw")
    t3 = _make_track(3, liked=False, batch_id="bw")
    ym.wave_batch_loaded.emit([t1, t2, t3], "bw", False, "", gen)
    first_w = ctrl.queue_tracks[0]
    ym.stream_url_resolved.emit(ym.resolve_calls[-1][0], first_w.id, "https://cdn.example/1.mp3", "")

    # toggle_like_current_track -> ставит лайк + шлёт rotor like
    ok_l, _ = ctrl.toggle_like_current_track()
    assert ok_l is True
    assert ctrl.current_track_meta().liked is True
    assert ym.like_calls[-1] == (first_w.id, True)
    assert any(f["type"] == "like" and f["track_id"] == first_w.id for f in ym.feedback_calls)

    # Ошибка API при лайке откатывает флаг
    ym.track_like_updated.emit(first_w.id, True, False)
    assert ctrl.current_track_meta().liked is False

    # Явный like_current_track
    ok_l2, _ = ctrl.like_current_track()
    assert ok_l2 is True
    assert ctrl.current_track_meta().liked is True

    # dislike_and_skip_current_track в волне -> шлёт dislike и переходит на следующий трек без лишнего skip
    ym.feedback_calls.clear()
    ok_d, _ = ctrl.dislike_and_skip_current_track()
    assert ok_d is True
    assert ctrl.current_index == 1
    fb_types = [f["type"] for f in ym.feedback_calls]
    assert "dislike" in fb_types
    assert "skip" not in fb_types

    # Переход в режим коллекции
    col_tracks = [_make_track(10), _make_track(11)]
    wave_states: list[bool] = []
    ctrl.wave_state_changed.connect(wave_states.append)
    ym.feedback_calls.clear()

    ok_col, _ = ctrl.play_yandex_queue(col_tracks, start_index=0)
    assert ok_col is True
    assert ctrl.queue_mode == "collection"
    assert wave_states[-1] is False
    ym.stream_url_resolved.emit(ym.resolve_calls[-1][0], col_tracks[0].id, "https://cdn.example/10.mp3", "")

    # dislike_and_skip_current_track в collection НЕ отправляет Rotor dislike, а просто скипает
    ym.feedback_calls.clear()
    ctrl.dislike_and_skip_current_track()
    assert ctrl.current_index == 1
    assert ym.feedback_calls == []

    # В collection EndOfMedia при repeat="off" завершает плейлист на последнем треке
    ctrl.store.set_repeat_mode("off")
    ym.stream_url_resolved.emit(ym.resolve_calls[-1][0], col_tracks[1].id, "https://cdn.example/11.mp3", "")
    ctrl._on_qt_media_status(QMediaPlayer.MediaStatus.EndOfMedia)
    assert ctrl._is_playing is False
    assert ctrl.playback_status == "paused"


def test_media_error_retry_once_and_recovery(tmp_path):
    token_store = YandexTokenStore(config_path=tmp_path / "ym_cfg.json")
    ym = _FakeYandexMusicService(token_store, has_tok=True)
    ctrl, fake_player, _ = _make_controller(tmp_path, ym_service=ym)

    t1 = _make_track(1)
    ctrl.play_yandex_queue([t1], start_index=0)
    tok1 = ym.resolve_calls[-1][0]
    ym.stream_url_resolved.emit(tok1, t1.id, "https://cdn.example/expired.mp3", "")
    assert ctrl.playback_status == "playing"

    # Первая ошибка QMediaPlayer -> invalidates cache + 1 retry с force_refresh=True
    ctrl._on_qt_media_error(QMediaPlayer.Error.NetworkError, "403 Forbidden")
    assert ym.invalidated_ids == [t1.id]
    assert len(ym.resolve_calls) == 2
    tok2, _, force2 = ym.resolve_calls[-1]
    assert force2 is True
    assert ctrl.playback_status == "loading"

    # Обновлённая ссылка приходит и воспроизведение восстанавливается
    ym.stream_url_resolved.emit(tok2, t1.id, "https://cdn.example/fresh.mp3", "")
    assert ctrl.playback_status == "playing"
    assert fake_player.sources[-1].toString() == "https://cdn.example/fresh.mp3"

    # Повторная ошибка на этой же попытке -> не зацикливается, переходит в "error" и шлёт stream_error
    errors: list[str] = []
    ctrl.stream_error.connect(errors.append)
    ctrl._on_qt_media_error(QMediaPlayer.Error.NetworkError, "Still failing")
    assert len(ym.resolve_calls) == 2  # больше не ретраит
    assert ctrl.playback_status == "error"
    assert ctrl._is_playing is False
    assert errors == ["Still failing"]


def test_seek_volume_mute_lyrics_and_voice_commands(tmp_path):
    token_store = YandexTokenStore(config_path=tmp_path / "ym_cfg.json")
    ym = _FakeYandexMusicService(token_store, has_tok=True)
    ctrl, fake_player, fake_audio = _make_controller(tmp_path, ym_service=ym)

    vol_events: list[tuple[int, bool]] = []
    pos_events: list[tuple[int, int]] = []
    ctrl.volume_mute_changed.connect(lambda v, m: vol_events.append((v, m)))
    ctrl.position_changed.connect(lambda p, d: pos_events.append((p, d)))

    assert ctrl.set_volume(65) == 65
    assert ctrl.store.get_volume() == 65
    assert abs(fake_audio.volumes[-1] - 0.65) < 1e-6

    assert ctrl.toggle_mute() is True
    assert ctrl.get_muted() is True
    assert fake_audio.muted is True
    assert ctrl.store.get_volume() == 65

    assert ctrl.set_muted(False) is False
    assert fake_audio.muted is False
    assert vol_events[-1] == (65, False)

    ctrl.seek_ms(12500)
    assert fake_player.positions[-1] == 12500
    assert pos_events[-1][0] == 12500

    # Lyrics + prev_track (> 4000ms restarts at 0)
    t1 = _make_track(7)
    ctrl.play_yandex_queue([t1], start_index=0)
    ym.stream_url_resolved.emit(ym.resolve_calls[-1][0], t1.id, "https://cdn.example/7.mp3", "")
    ctrl.seek_ms(12500)
    assert fake_player.positions[-1] == 12500
    ctrl.request_current_lyrics()
    assert ym.lyrics_requests == [t1.id]

    ok_prev, _ = ctrl.prev_track()
    assert ok_prev is True
    assert fake_player.positions[-1] == 0

    # Голосовые команды wave / like / mute
    ok_like, _ = ctrl.handle_remote_command("like")
    assert ok_like is True
    assert ym.like_calls[-1] == (t1.id, True)
    ok_mute, _ = ctrl.handle_remote_command("mute", True)
    assert ok_mute is True and ctrl.get_muted() is True
    ok_wave, _ = ctrl.handle_remote_command("wave")
    assert ok_wave is True and ctrl.queue_mode == "wave"
