"""Unit-тесты для Assistant/yandex_music_service.py (Milestone M1 NoiraMusic)."""

from __future__ import annotations

import logging
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PySide6.QtWidgets import QApplication

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT_DIR / "Assistant"
for p in (str(ROOT_DIR), str(ASSISTANT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import yandex_music_service as yms  # noqa: E402


def _ensure_qt_app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _pump_until(predicate, timeout_sec: float = 3.0) -> bool:
    app = _ensure_qt_app()
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    app.processEvents()
    return bool(predicate())


def _make_mock_track(
    track_id: str = "1001:2001",
    title: str = "Starlight",
    artists: list[str] | None = None,
    album_title: str = "Cosmic",
    duration_ms: int = 215000,
    cover_uri: str = "avatars.yandex.net/get-music-content/1/abc/%%",
    lyrics_available: bool = True,
) -> MagicMock:
    tid_num, _, alb_num = track_id.partition(":")
    tr = MagicMock()
    tr.id = int(tid_num) if tid_num.isdigit() else tid_num
    tr.track_id = track_id
    tr.title = title
    tr.artists = [SimpleNamespace(name=n) for n in (artists or ["Noira Artist"])]
    tr.albums = [SimpleNamespace(id=int(alb_num) if alb_num.isdigit() else 2001, title=album_title)]
    tr.duration_ms = duration_ms
    tr.cover_uri = cover_uri
    tr.lyrics_available = lyrics_available
    tr.get_cover_url.side_effect = lambda size="400x400": f"https://{cover_uri.replace('%%', size)}"
    return tr


def _make_mock_client() -> MagicMock:
    client = MagicMock()
    # Удаляем несуществующие в yandex-music 3.2.3 helper-атрибуты по умолчанию,
    # чтобы проверить реальный путь через rotor_station_feedback.
    del client.rotor_station_feedback_like
    del client.rotor_station_feedback_dislike

    client.me = SimpleNamespace(
        account=SimpleNamespace(
            uid=777001,
            login="noira_user",
            full_name="Noira User",
            display_name="Noira",
        ),
        plus=SimpleNamespace(has_plus=True),
    )
    return client


def test_token_store_persistence_env_fallback_and_thread_safety(tmp_path, monkeypatch):
    cfg_path = tmp_path / "yandex_music_config.json"
    monkeypatch.delenv("YANDEX_MUSIC_TOKEN", raising=False)

    store = yms.YandexTokenStore(config_path=cfg_path)
    assert store.get_token() == ""
    assert store.get_stream_quality() == "high"
    assert store.get_wave_settings() == yms.WaveSettings("all", "default", "any")

    # Fallback на переменную окружения при пустом токене в конфиге
    monkeypatch.setenv("YANDEX_MUSIC_TOKEN", "y0_env_secret_token")
    assert store.get_token() == "y0_env_secret_token"

    # Явный токен в конфиге перекрывает env
    store.set_token("y0_saved_user_token_1234")
    assert store.get_token() == "y0_saved_user_token_1234"
    assert store.set_stream_quality("medium") == "medium"
    assert store.set_stream_quality("invalid_quality") == "high"
    store.set_wave_settings(yms.WaveSettings(mood_energy="active", diversity="discover", language="russian"))

    reloaded = yms.YandexTokenStore(config_path=cfg_path)
    assert reloaded.get_token() == "y0_saved_user_token_1234"
    assert reloaded.get_stream_quality() == "high"
    assert reloaded.get_wave_settings() == yms.WaveSettings("active", "discover", "russian")

    # Потокобезопасность при конкурентных записях
    errors: list[Exception] = []

    def _worker(idx: int) -> None:
        try:
            for j in range(10):
                reloaded.set_stream_quality("low" if (idx + j) % 2 == 0 else "medium")
                _ = reloaded.get_wave_settings()
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
    assert errors == []

    monkeypatch.delenv("YANDEX_MUSIC_TOKEN", raising=False)
    reloaded.clear_token()
    assert reloaded.get_token() == ""


def test_validate_token_sync_async_and_token_masking(tmp_path, caplog):
    _ensure_qt_app()
    cfg_path = tmp_path / "ym_cfg.json"
    store = yms.YandexTokenStore(config_path=cfg_path)
    secret_token = "y0_AgAAAA_SUPER_SECRET_RAW_TOKEN_9876"

    mock_client = _make_mock_client()

    class FakeUnauthorizedError(Exception):
        pass

    def factory(tok: str):
        if tok == secret_token:
            return mock_client
        raise FakeUnauthorizedError("401 Unauthorized")

    svc = yms.YandexMusicService(token_store=store, client_factory=factory, cover_cache_dir=tmp_path / "covers")
    try:
        with caplog.at_level(logging.INFO):
            ok_empty, _, _ = svc.validate_token()
            assert ok_empty is False
            assert svc.is_authenticated() is False

            ok_bad, msg_bad, _ = svc.validate_token("bad_raw_token_xyz")
            assert ok_bad is False
            assert "токен" in msg_bad.lower() or "ошибка" in msg_bad.lower()

            ok_good, msg_good, info = svc.validate_token(secret_token)
            assert ok_good is True
            assert "Noira" in msg_good
            assert info["login"] == "noira_user"
            assert info["has_plus"] is True
            assert svc.is_authenticated() is True
            assert store.get_token() == secret_token

        # Ни один лог не должен содержать сырой OAuth-токен
        assert secret_token not in caplog.text
        assert "bad_raw_token_xyz" not in caplog.text

        # Проверка неблокирующей валидации через QThreadPool
        async_results = []
        svc.auth_validated.connect(lambda ok, msg, data: async_results.append((ok, msg, data)))
        svc.validate_token_async()
        assert _pump_until(lambda: len(async_results) == 1)
        assert async_results[0][0] is True
        assert async_results[0][2]["uid"] == "777001"
    finally:
        svc.shutdown()


def test_collection_and_playlist_tracks_fetch(tmp_path):
    _ensure_qt_app()
    store = yms.YandexTokenStore(config_path=tmp_path / "cfg.json")
    store.set_token("y0_valid_token_12345")

    t1 = _make_mock_track("11:101", "Любимый трек", ["Кино"])
    t2 = _make_mock_track("22:202", "Трек из плейлиста", ["Земфира"])

    likes_list = MagicMock()
    likes_list.tracks = [SimpleNamespace(id=11, album_id=101, track_id="11:101")]
    likes_list.fetch_tracks.return_value = [t1]

    pl_short = SimpleNamespace(
        kind=1005,
        uid=777001,
        title="Вечерний рок",
        track_count=1,
        cover=SimpleNamespace(uri="avatars.yandex.net/get-music-plc/1/xyz/%%"),
        og_image=None,
    )
    pl_full = SimpleNamespace(
        tracks=[SimpleNamespace(id=22, album_id=202, track_id="22:202", track=None)]
    )

    mock_client = _make_mock_client()
    mock_client.users_likes_tracks.return_value = likes_list
    mock_client.users_playlists_list.return_value = [pl_short]
    mock_client.users_playlists.return_value = pl_full
    mock_client.tracks.return_value = [t2]

    svc = yms.YandexMusicService(
        token_store=store,
        client_factory=lambda _t: mock_client,
        cover_cache_dir=tmp_path / "covers",
    )
    try:
        ok, liked, playlists, err = svc.fetch_collection()
        assert ok is True
        assert err == ""
        assert len(liked) == 1
        assert liked[0].id == "11:101"
        assert liked[0].title == "Любимый трек"
        assert liked[0].artist_str == "Кино"
        assert liked[0].liked is True
        assert len(playlists) == 1
        assert playlists[0].title == "Вечерний рок"
        assert playlists[0].kind == "1005"
        assert playlists[0].owner_uid == "777001"
        assert "400x400" in playlists[0].cover_url

        ok_pl, pl_tracks, err_pl = svc.fetch_playlist_tracks("777001", "1005")
        assert ok_pl is True
        assert err_pl == ""
        assert len(pl_tracks) == 1
        assert pl_tracks[0].id == "22:202"
        assert pl_tracks[0].title == "Трек из плейлиста"
        mock_client.users_playlists.assert_called_once_with("1005", user_id="777001")
    finally:
        svc.shutdown()


def test_wave_tracks_pagination_settings_and_rotor_feedback(tmp_path):
    _ensure_qt_app()
    store = yms.YandexTokenStore(config_path=tmp_path / "cfg.json")
    store.set_token("y0_wave_token_5678")

    w1 = _make_mock_track("301:401", "Волна 1", ["Артист 1"])
    w2 = _make_mock_track("302:402", "Волна 2", ["Артист 2"])
    w3 = _make_mock_track("303:403", "Волна 3", ["Артист 3"])

    batch1 = SimpleNamespace(
        batch_id="batch-001",
        sequence=[
            SimpleNamespace(type="track", track=w1, liked=False),
            SimpleNamespace(type="track", track=w2, liked=True),
        ],
    )
    batch2 = SimpleNamespace(
        batch_id="batch-002",
        sequence=[SimpleNamespace(type="track", track=w3, liked=False)],
    )

    mock_client = _make_mock_client()
    mock_client.rotor_station_settings2.return_value = True
    mock_client.rotor_station_tracks.side_effect = [batch1, batch2]
    mock_client.rotor_station_feedback_radio_started.return_value = True
    mock_client.rotor_station_feedback_track_started.return_value = True
    mock_client.rotor_station_feedback_track_finished.return_value = True
    mock_client.rotor_station_feedback_skip.return_value = True
    mock_client.rotor_station_feedback.return_value = True
    mock_client.users_likes_tracks_add.return_value = True
    mock_client.users_likes_tracks_remove.return_value = True

    svc = yms.YandexMusicService(
        token_store=store,
        client_factory=lambda _t: mock_client,
        cover_cache_dir=tmp_path / "covers",
    )
    try:
        ws = yms.WaveSettings(mood_energy="active", diversity="discover", language="russian")
        wave_events = []
        svc.wave_batch_loaded.connect(
            lambda tracks, bid, append, err, gen: wave_events.append((tracks, bid, append, err, gen))
        )

        # Первый запуск волны
        svc.start_wave_async(wave_settings=ws, generation_id=42)
        assert _pump_until(lambda: len(wave_events) == 1)
        tracks1, bid1, append1, err1, gen1 = wave_events[0]
        assert err1 == ""
        assert append1 is False
        assert gen1 == 42
        assert bid1 == "batch-001"
        assert [t.id for t in tracks1] == ["301:401", "302:402"]
        assert tracks1[1].liked is True
        mock_client.rotor_station_settings2.assert_called_once_with(
            station="user:onyourwave",
            mood_energy="active",
            diversity="discover",
            language="russian",
        )
        mock_client.rotor_station_tracks.assert_called_with(
            station="user:onyourwave",
            settings2=True,
            queue=None,
        )

        # Пагинация следующего батча с queue=last_track_id
        svc.fetch_next_wave_batch_async("302:402", generation_id=42)
        assert _pump_until(lambda: len(wave_events) == 2)
        tracks2, bid2, append2, err2, gen2 = wave_events[1]
        assert err2 == ""
        assert append2 is True
        assert bid2 == "batch-002"
        assert [t.id for t in tracks2] == ["303:403"]
        mock_client.rotor_station_tracks.assert_called_with(
            station="user:onyourwave",
            settings2=True,
            queue="302:402",
        )

        # Все 6 видов телеметрии Rotor
        assert svc.send_rotor_feedback("radio_started", batch_id="batch-001") is True
        assert svc.send_rotor_feedback("track_started", track_id="301:401", batch_id="batch-001") is True
        assert svc.send_rotor_feedback(
            "track_finished", track_id="301:401", total_played_seconds=214.5, batch_id="batch-001"
        ) is True
        assert svc.send_rotor_feedback(
            "skip", track_id="302:402", total_played_seconds=12.0, batch_id="batch-001"
        ) is True
        assert svc.send_rotor_feedback("like", track_id="302:402", batch_id="batch-001") is True
        assert svc.send_rotor_feedback("dislike", track_id="303:403", batch_id="batch-002") is True

        mock_client.rotor_station_feedback_radio_started.assert_called_once()
        mock_client.rotor_station_feedback_track_started.assert_called_once_with(
            "user:onyourwave", "301:401", batch_id="batch-001"
        )
        mock_client.rotor_station_feedback_track_finished.assert_called_once_with(
            "user:onyourwave", "301:401", 214.5, batch_id="batch-001"
        )
        mock_client.rotor_station_feedback_skip.assert_called_once_with(
            "user:onyourwave", "302:402", 12.0, batch_id="batch-001"
        )
        assert mock_client.rotor_station_feedback.call_count == 2

        # Лайк / снятие лайка
        assert svc.set_track_like("301:401", True) is True
        assert svc.set_track_like("301:401", False) is True
        mock_client.users_likes_tracks_add.assert_called_once_with("301:401")
        mock_client.users_likes_tracks_remove.assert_called_once_with("301:401")
    finally:
        svc.shutdown()


def test_stream_url_quality_selection_ttl_cache_and_invalidation(tmp_path):
    _ensure_qt_app()
    store = yms.YandexTokenStore(config_path=tmp_path / "cfg.json")
    store.set_token("y0_stream_token_1234")

    # flac с bitrate_in_kbps=0 не должен ломать выбор low/high
    di_low = SimpleNamespace(codec="mp3", bitrate_in_kbps=128, direct_link="https://cdn.ym/128.mp3")
    di_med = SimpleNamespace(codec="aac", bitrate_in_kbps=192, direct_link="https://cdn.ym/192.aac")
    di_high = SimpleNamespace(codec="mp3", bitrate_in_kbps=320, direct_link="https://cdn.ym/320.mp3")
    di_flac = SimpleNamespace(codec="flac", bitrate_in_kbps=0, direct_link="https://cdn.ym/lossless.flac")

    tr = _make_mock_track("555:666", "Quality Test")
    tr.get_download_info.return_value = [di_low, di_med, di_high, di_flac]

    mock_client = _make_mock_client()
    mock_client.tracks.return_value = [tr]

    svc = yms.YandexMusicService(
        token_store=store,
        client_factory=lambda _t: mock_client,
        cover_cache_dir=tmp_path / "covers",
    )
    try:
        ok_h, url_h, _ = svc.resolve_stream_url("555:666", quality="high")
        ok_m, url_m, _ = svc.resolve_stream_url("555:666", quality="medium")
        ok_l, url_l, _ = svc.resolve_stream_url("555:666", quality="low")

        assert ok_h and url_h == "https://cdn.ym/320.mp3"
        assert ok_m and url_m == "https://cdn.ym/192.aac"
        assert ok_l and url_l == "https://cdn.ym/128.mp3"
        assert tr.get_download_info.call_count == 3

        # Повторный запрос high попадает в TTL-кэш без обращения к API
        ok_cached, url_cached, _ = svc.resolve_stream_url("555:666", quality="high")
        assert ok_cached and url_cached == "https://cdn.ym/320.mp3"
        assert tr.get_download_info.call_count == 3

        # После invalidate_stream_cache запрос снова идёт в API
        svc.invalidate_stream_cache("555:666")
        ok_ref, url_ref, _ = svc.resolve_stream_url("555:666", quality="high")
        assert ok_ref and url_ref == "https://cdn.ym/320.mp3"
        assert tr.get_download_info.call_count == 4

        # Если есть только flac — используется flac fallback
        tr_flac_only = _make_mock_track("777:888", "Flac Only")
        tr_flac_only.get_download_info.return_value = [di_flac]
        mock_client.tracks.return_value = [tr_flac_only]
        ok_flac, url_flac, _ = svc.resolve_stream_url("777:888", quality="high")
        assert ok_flac and url_flac == "https://cdn.ym/lossless.flac"
    finally:
        svc.shutdown()


def test_fetch_lyrics_lrc_stripping_and_supplement_fallback(tmp_path):
    _ensure_qt_app()
    store = yms.YandexTokenStore(config_path=tmp_path / "cfg.json")
    store.set_token("y0_lyrics_token_1234")

    lrc_obj = MagicMock()
    lrc_obj.fetch_lyrics.return_value = (
        "[ar:Кино]\n[ti:Звезда]\n[00:12.34]Белый снег, серый лёд\n[00:16.50]На растрескавшейся земле"
    )

    mock_client = _make_mock_client()
    mock_client.tracks_lyrics.return_value = lrc_obj

    svc = yms.YandexMusicService(
        token_store=store,
        client_factory=lambda _t: mock_client,
        cover_cache_dir=tmp_path / "covers",
    )
    try:
        ok, text, err = svc.fetch_lyrics("900:100")
        assert ok is True
        assert err == ""
        assert text == "Белый снег, серый лёд\nНа растрескавшейся земле"

        # Fallback на track.get_supplement().lyrics.full_lyrics
        mock_client.tracks_lyrics.side_effect = RuntimeError("Not found")
        tr_supp = _make_mock_track("901:100", "Fallback")
        tr_supp.get_supplement.return_value = SimpleNamespace(
            lyrics=SimpleNamespace(full_lyrics="Текст из supplement")
        )
        mock_client.tracks.return_value = [tr_supp]

        ok2, text2, err2 = svc.fetch_lyrics("901:100")
        assert ok2 is True
        assert err2 == ""
        assert text2 == "Текст из supplement"
    finally:
        svc.shutdown()


def test_background_cover_preloading_cache_and_shutdown(tmp_path):
    _ensure_qt_app()
    store = yms.YandexTokenStore(config_path=tmp_path / "cfg.json")
    mock_client = _make_mock_client()
    svc = yms.YandexMusicService(
        token_store=store,
        client_factory=lambda _t: mock_client,
        cover_cache_dir=tmp_path / "covers",
    )

    fake_png = b"\x89PNG\r\n\x1a\nFAKE_COVER_DATA"
    tracks = [
        yms.TrackMeta(id=f"{i}:1", title=f"Track {i}", cover_url=f"https://avatars.yandex.net/cover_{i}.jpg")
        for i in range(6)
    ]
    ready_events: list[tuple[str, bytes]] = []
    svc.cover_ready.connect(lambda url, data: ready_events.append((url, data)))

    try:
        with patch.object(
            yms.requests,
            "get",
            return_value=SimpleNamespace(status_code=200, content=fake_png),
        ) as mock_get:
            svc.preload_covers(tracks, max_count=3)
            assert _pump_until(lambda: len(ready_events) == 3)
            assert mock_get.call_count == 3

            # Повторный запрос той же обложки идёт из кэша без HTTP
            cached_bytes = svc.download_cover_bytes(tracks[0].cover_url)
            assert cached_bytes == fake_png
            assert mock_get.call_count == 3
    finally:
        svc.shutdown(timeout_ms=2000)
        # Проверка защиты от падения после shutdown
        svc.preload_covers(tracks, max_count=2)
