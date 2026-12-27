"""Unit tests for seamless offline downloading and offline wave mode in NoiraMusic."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT / "Assistant"
if str(ASSISTANT_DIR) not in sys.path:
    sys.path.insert(0, str(ASSISTANT_DIR))

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from music_download_manager import MusicDownloadManager, safe_track_id
from music_player_controller import MusicPlayerController
from music_taste_engine import MusicTasteEngine
from yandex_music_service import TrackMeta, WaveSettings


class _FakeStore:
    def __init__(self) -> None:
        self._vol = 70
        self._shuffle = False
        self._repeat = "off"
        self.playlists = {}

    def get_volume(self) -> int:
        return self._vol

    def set_volume(self, v: int) -> int:
        self._vol = max(0, min(100, int(v)))
        return self._vol

    def get_shuffle(self) -> bool:
        return self._shuffle

    def set_shuffle(self, val: bool) -> None:
        self._shuffle = bool(val)

    def get_repeat_mode(self) -> str:
        return self._repeat

    def set_repeat_mode(self, mode: str) -> None:
        self._repeat = str(mode)

    def get_tracks(self) -> List[str]:
        return []


class _FakeYMService(QObject):
    stream_url_resolved = Signal(int, str, str, str)
    wave_batch_loaded = Signal(list, str, bool, str, int)
    track_like_updated = Signal(str, bool, bool)
    cover_ready = Signal(str, bytes)
    lyrics_loaded = Signal(str, str, bool, str)
    auth_validated = Signal(bool, str, dict)
    service_error = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.resolve_calls: List[str] = []
        self.resolve_async_calls: List[str] = []
        self.rotor_feedback_calls: List[str] = []
        self.like_calls: List[tuple] = []
        self.wave_calls: int = 0

    def has_token(self) -> bool:
        return True

    def resolve_stream_url(self, track_id: str, force_refresh: bool = False):
        self.resolve_calls.append(track_id)
        return False, "", "network should not be called"

    def resolve_stream_url_async(self, token: int, track_id: str, force_refresh: bool = False) -> None:
        self.resolve_async_calls.append(track_id)

    def send_rotor_feedback_async(self, event_type: str, **kwargs) -> None:
        self.rotor_feedback_calls.append(event_type)

    def toggle_like_async(self, track_id: str, like: bool = True) -> None:
        self.like_calls.append((track_id, like))

    def preload_covers(self, tracks, max_count: int = 5) -> None:
        pass

    def start_wave_async(self, wave_settings=None, generation_id: int = 0) -> None:
        self.wave_calls += 1


class _FakeAudioCache:
    def __init__(self, mapping: Dict[str, Path]) -> None:
        self.mapping = mapping
        self.queries: List[str] = []

    def get_cached_path(self, track_id: str) -> Optional[str]:
        self.queries.append(track_id)
        p = self.mapping.get(track_id)
        return str(p) if (p is not None and p.is_file()) else None


def _ensure_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _wait_until(cond, timeout: float = 4.0) -> bool:
    app = _ensure_app()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return bool(cond())


def _make_ctrl(tmp_path: Path):
    _ensure_app()
    ym = _FakeYMService()
    ctrl = MusicPlayerController(store=_FakeStore(), ym_service=ym)
    # Isolate DB and offline storage to tmp_path
    ctrl.taste_engine = MusicTasteEngine(storage_path=tmp_path / "music_taste.db")
    ctrl.recommender.taste_engine = ctrl.taste_engine
    ctrl.download_manager.shutdown()
    ctrl.download_manager = MusicDownloadManager(
        taste_engine=ctrl.taste_engine,
        audio_cache=ctrl.audio_cache,
        ym_service=ym,
        offline_dir=tmp_path / "music_offline",
        parent=ctrl,
    )
    return ctrl, ym


def _make_meta(tid: str, title: str, artist: str, *, genre: str = "rock", year: int = 2015, cover_url: str = "") -> TrackMeta:
    return TrackMeta(
        id=tid,
        title=title,
        artists=[artist],
        artist_str=artist,
        album_id=f"alb_{tid}",
        album_title=f"Album {tid}",
        genre=genre,
        duration_ms=195000,
        year=year,
        cover_url=cover_url,
        source_type="yandex",
    )


def test_download_reuses_sliding_cache_atomically_without_network(tmp_path: Path) -> None:
    _ensure_app()
    engine = MusicTasteEngine(storage_path=tmp_path / "taste.db")
    ym = _FakeYMService()
    cache_file = tmp_path / "cached_101.mp3"
    cache_file.write_bytes(b"ID3" + b"\x00" * 5000)
    cov_src = tmp_path / "cov_101.jpg"
    cov_src.write_bytes(b"\xff\xd8\xff\xe0coverdata")
    audio_cache = _FakeAudioCache({"101:202": cache_file})

    dm = MusicDownloadManager(
        taste_engine=engine,
        audio_cache=audio_cache,
        ym_service=ym,
        offline_dir=tmp_path / "offline",
    )
    try:
        meta = _make_meta("101:202", "Cached Song", "Test Artist", cover_url=str(cov_src))
        assert dm.enqueue_track(meta, source_type="manual") is True
        assert _wait_until(lambda: dm.is_downloaded("101:202"))

        # Zero network calls to Yandex resolver
        assert ym.resolve_calls == []
        local_audio = dm.get_local_audio_path("101:202")
        local_cov = dm.get_local_cover_path("101:202")
        assert local_audio is not None and local_audio.is_file()
        assert local_audio.parent == (tmp_path / "offline" / "audio")
        assert safe_track_id("101:202") in local_audio.name
        assert local_cov is not None and local_cov.is_file()
        assert list((tmp_path / "offline" / "audio").glob("*.part")) == []

        row = engine.get_offline_track("101:202")
        assert row is not None
        assert row["source_type"] == "manual"
        assert row["file_size"] == cache_file.stat().st_size
        assert row["title"] == "Cached Song"
    finally:
        dm.shutdown()


def test_local_first_playback_skips_api_and_resolves_local_cover(tmp_path: Path) -> None:
    ctrl, ym = _make_ctrl(tmp_path)
    try:
        cov_src = tmp_path / "local_cov.jpg"
        cov_src.write_bytes(b"\xff\xd8\xff\xe0jpg")
        aud_src = tmp_path / "local_src.mp3"
        aud_src.write_bytes(b"ID3" + b"\x11" * 5000)

        meta = _make_meta("555:1", "Local First", "Offline Hero", cover_url=str(cov_src))
        meta.local_path = str(aud_src)
        assert ctrl.download_manager.enqueue_track(meta, source_type="manual") is True
        assert _wait_until(lambda: ctrl.download_manager.is_downloaded("555:1"))

        # Clear local_path on the queued meta to prove playback resolves from download_manager
        q_meta = _make_meta("555:1", "Local First", "Offline Hero", cover_url="https://example.invalid/cover.jpg")
        ctrl._force_offline = True
        ok, msg = ctrl.play_yandex_queue([q_meta], start_index=0)
        assert ok is True
        assert "оффлайн" in msg.lower()
        assert ctrl.playback_status == "playing"
        assert ym.resolve_calls == []
        assert ym.resolve_async_calls == []
        assert ctrl.download_manager.get_local_cover_path("555:1") is not None
    finally:
        ctrl.shutdown()


def test_auto_download_on_like_and_no_duplicate(tmp_path: Path) -> None:
    ctrl, _ym = _make_ctrl(tmp_path)
    try:
        src = tmp_path / "like_src.mp3"
        src.write_bytes(b"ID3" + b"\x22" * 5000)
        meta = _make_meta("777:9", "Liked Track", "Like Artist")
        meta.local_path = str(src)

        ok, _msg = ctrl.like_track_meta(meta, liked=True)
        assert ok is True
        assert _wait_until(lambda: ctrl.download_manager.is_downloaded("777:9"))
        row = ctrl.taste_engine.get_offline_track("777:9")
        assert row is not None and row["source_type"] == "auto_like"

        # Liking again must NOT enqueue a duplicate download
        assert ctrl.download_manager.enqueue_track(meta, source_type="auto_like") is False
    finally:
        ctrl.shutdown()


def test_batch_download_skips_existing_and_reports_progress(tmp_path: Path) -> None:
    _ensure_app()
    engine = MusicTasteEngine(storage_path=tmp_path / "batch.db")
    ym = _FakeYMService()
    dm = MusicDownloadManager(
        taste_engine=engine,
        ym_service=ym,
        offline_dir=tmp_path / "offline_batch",
    )
    try:
        progress_events: List[tuple] = []
        dm.batch_progress.connect(lambda bid, d, t: progress_events.append((bid, d, t)))

        metas = []
        for i in range(3):
            f = tmp_path / f"b_{i}.mp3"
            f.write_bytes(b"ID3" + bytes([i + 1]) * 5000)
            m = _make_meta(f"900:{i}", f"Batch {i}", f"Artist {i}")
            m.local_path = str(f)
            metas.append(m)

        # Pre-download track 0
        assert dm.enqueue_track(metas[0], source_type="manual") is True
        assert _wait_until(lambda: dm.is_downloaded("900:0"))

        # Batch enqueue all 3 -> only 2 should be queued!
        bid, queued, total = dm.enqueue_tracks(metas, source_type="playlist")
        assert total == 3
        assert queued == 2
        assert _wait_until(lambda: dm.is_downloaded("900:1") and dm.is_downloaded("900:2"))
        assert _wait_until(lambda: any(ev == (bid, 3, 3) for ev in progress_events))

        # Re-running batch on fully downloaded playlist queues 0
        _bid2, queued2, total2 = dm.enqueue_tracks(metas, source_type="playlist")
        assert queued2 == 0 and total2 == 3
    finally:
        dm.shutdown()


def test_offline_wave_small_library_and_empty_library(tmp_path: Path) -> None:
    ctrl, ym = _make_ctrl(tmp_path)
    try:
        ctrl._force_offline = True
        wave_states: List[bool] = []
        errors: List[str] = []
        ctrl.wave_state_changed.connect(wave_states.append)
        ctrl.stream_error.connect(errors.append)

        # Case A: 0 downloaded tracks -> clean message, no eternal loading, no crash
        ok0, msg0 = ctrl.start_wave(WaveSettings())
        assert ok0 is False
        assert msg0 == "Нет подключения к интернету и нет скачанных треков."
        assert ctrl.playback_status == "idle"
        assert wave_states[-1] is False
        assert ym.wave_calls == 0

        # Case B: 5 downloaded tracks (small library < 30), even with recent plays recorded
        for i in range(5):
            f = tmp_path / f"w_{i}.mp3"
            f.write_bytes(b"ID3" + bytes([i + 10]) * 5000)
            m = _make_meta(f"800:{i}", f"Offline Wave {i}", "Solo Artist" if i < 2 else f"Band {i}")
            m.local_path = str(f)
            assert ctrl.download_manager.enqueue_track(m, source_type="playlist") is True
            ctrl.taste_engine.record_playback_outcome(m, played_seconds=190.0, duration_seconds=195.0, auto_advance=True)
        assert _wait_until(lambda: all(ctrl.download_manager.is_downloaded(f"800:{i}") for i in range(5)))

        ok1, _msg1 = ctrl.start_wave(WaveSettings())
        assert ok1 is True
        assert ctrl._offline_wave_active is True
        assert ctrl.queue_mode == "wave"
        assert len(ctrl.queue_tracks) == 5
        assert ctrl.playback_status == "playing"
        assert ym.wave_calls == 0
        assert ym.rotor_feedback_calls == []

        first = ctrl.queue_tracks[0]
        assert first.score_breakdown.get("source_bucket") == "offline"
        reason = ctrl.taste_engine.format_track_reason(first)
        assert "Локальная библиотека (Оффлайн)" in reason
    finally:
        ctrl.shutdown()


def test_offline_playlist_snapshot_roundtrip(tmp_path: Path) -> None:
    _ensure_app()
    engine = MusicTasteEngine(storage_path=tmp_path / "snap.db")
    tracks = [
        {"id": "12:1", "title": "Track One", "artist_str": "Art 1", "artists": ["Art 1"], "source_type": "yandex"},
        {"id": "12:2", "title": "Track Two", "artist_str": "Art 2", "artists": ["Art 2"], "source_type": "yandex"},
    ]
    engine.save_offline_playlist("__likes__", "Мне нравится", "https://cov/1.jpg", tracks)
    snap = engine.get_offline_playlist("__likes__")
    assert snap is not None
    assert snap["title"] == "Мне нравится"
    assert len(snap["tracks"]) == 2
    assert snap["tracks"][0]["id"] == "12:1"
