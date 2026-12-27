"""
Assistant/music_player_controller.py — Единый контроллер аудиовоспроизведения NoiraMusic.

Объединяет в одной машине состояний (`queue_mode`: "local" | "collection" | "wave"):
- Локальные аудиофайлы и `ymstream://` плейлисты (`LocalPlaylistStore`).
- Коллекцию Яндекс.Музыки («Мне нравится» и пользовательские плейлисты).
- Поток «Моя волна» (`user:onyourwave`): асинхронное разрешение потоков с защитой от гонок,
  автопредзагрузка батчей, перенастройка параметров волны, телеметрия с учётом пауз,
  лайк/дизлайк и однократный retry при ошибке `QMediaPlayer.errorOccurred`.
"""

from __future__ import annotations

import logging
import math
import os
import queue
import random
import socket
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from PySide6.QtCore import QCoreApplication, QObject, QTimer, QUrl, Signal

from music_recommender import MusicRecommender, is_strictly_english_track, resolve_wave_preset
from music_taste_engine import (
    RECHECK_INTERVAL_TRACKS,
    _is_recheck_meta,
    _norm_artist,
    build_base_norm_key,
)
from yandex_music_service import TrackMeta, WaveSettings

logger = logging.getLogger("NoiraMusicController")

DEFAULT_STATION_ID = "user:onyourwave"
_WAVE_PREFETCH_THRESHOLD = 4  # запускаем добор и 4-ступенчатый скоринг, когда осталось < 5 треков


class MusicPlayerController(QObject):
    """Унифицированный контроллер плеера NoiraMusic на базе QtMultimedia."""

    # Legacy-сигналы (сохранены для полной обратной совместимости)
    state_changed = Signal()
    track_changed = Signal(str, int, int)       # (title, index, total)
    position_changed = Signal(int, int)         # (position_ms, duration_ms)
    voice_command_received = Signal(str, object)
    stream_resolving = Signal(str)              # (track_title)
    stream_error = Signal(str)                  # (error_msg)
    _stream_resolved = Signal(int, int, str, int, str, str)  # (token, idx, title, total, url, err)
    _prebuffer_url_ready = Signal(int, int, str)  # (prebuffer_token, target_idx, url)

    # Новые сигналы NoiraMusic
    playback_status_changed = Signal(str)       # "idle" | "loading" | "playing" | "paused" | "error"
    current_track_meta_changed = Signal(object) # Optional[TrackMeta]
    queue_updated = Signal(list, int)           # (List[TrackMeta], current_index)
    volume_mute_changed = Signal(int, bool)     # (volume_0_100, is_muted)
    wave_state_changed = Signal(bool)           # (is_wave_active)
    auth_required_for_wave = Signal(str)        # (cta_message)

    def __init__(
        self,
        store: Optional[Any] = None,
        ym_service: Optional[Any] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        if store is None:
            from local_music_player import LocalPlaylistStore

            store = LocalPlaylistStore()
        self.store = store
        self.ym_service: Optional[Any] = None
        from music_taste_engine import MusicTasteEngine, get_global_taste_engine
        self._taste_engine = None
        if os.environ.get("PYTEST_CURRENT_TEST"):
            self._taste_engine = MusicTasteEngine(storage_path=Path(os.environ.get("TEMP", ".")) / "noira_pytest_taste.json")
        else:
            self._taste_engine = get_global_taste_engine()
        self.recommender = MusicRecommender(self._taste_engine)
        self._paused_by_lock: bool = False
        self._prev_artist_for_transition: str = ""
        self._last_track_start_volume: int = int(self.store.get_volume()) if hasattr(self.store, "get_volume") else 70
        self._volume_boost_awarded_gen: int = -1
        self._seek_repeat_awarded_gen: int = -1
        self._skip_outcome_already_recorded: bool = False
        self._active_wave_preset_key: str = "main"
        self._active_artist_mix_seed: str = ""
        self._english_refill_attempts: int = 0

        self.queue_mode: str = "local"  # "local" | "collection" | "wave"
        self.queue_tracks: List[TrackMeta] = []
        self._current_index: int = -1
        self.playback_status: str = "idle"
        self.is_muted: bool = False

        self._duration_ms: int = 0
        self._position_ms: int = 0
        self._is_playing: bool = False

        self._resolve_token: int = 0
        self._track_generation: int = 0
        self._wave_gen_token: int = 0
        self._wave_fetching: bool = False
        self._wave_awaiting_batch: bool = False
        self._wave_reseed_keep_current: bool = False
        self._wave_prewarming: bool = False
        self._wave_prewarmed: bool = False
        self._wave_prewarm_sig: Optional[dict[str, Any]] = None

        self._active_wave_track_id: str = ""
        self._active_wave_batch_id: str = ""
        self._active_wave_station_id: str = DEFAULT_STATION_ID
        self._play_segment_started_at: Optional[float] = None
        self._accumulated_play_sec: float = 0.0

        self._retried_track_ids: Set[str] = set()
        self._ytdlp_fallback_tried: Set[str] = set()
        self._demux_cache_tried: Set[str] = set()
        self._consecutive_stream_errors: int = 0
        self._pending_ym_track_id: str = ""

        # Dual-deck crossfade (Equal-Power 3.5s @ 60 FPS) + 15s pre-buffering + Audio Ducking
        self._deck_a = None
        self._out_a = None
        self._deck_b = None
        self._out_b = None
        self._active_deck: str = "a"
        self._deck_a_fade: float = 1.0
        self._deck_b_fade: float = 0.0
        self._crossfade_started: bool = False
        self._crossfade_active: bool = False
        self._crossfade_out_deck: str = ""
        self._crossfade_in_deck: str = ""
        self._crossfade_duration_ms: int = 3500
        self._crossfade_started_ts: float = 0.0
        self._crossfade_paused_elapsed_ms: float = 0.0
        # Плавный fade-in / fade-out при Play/Pause (240ms)
        self._is_fading_out: bool = False
        self._target_playing_state: bool = False
        self._transport_fade: float = 1.0
        self._transport_fade_start: float = 1.0
        self._transport_fade_target: float = 1.0
        self._transport_fade_t0: float = 0.0
        self._transport_fade_dur_s: float = 0.24
        self._transport_fade_on_done: Optional[Callable[[], None]] = None
        self._transport_fade_timer = QTimer(self)
        self._transport_fade_timer.setInterval(16)
        self._transport_fade_timer.timeout.connect(self._tick_transport_fade)
        self._crossfade_target_idx: int = -1
        self._crossfade_timer = QTimer(self)
        self._crossfade_timer.setInterval(16)
        self._crossfade_timer.timeout.connect(self._on_crossfade_tick)

        self._prebuffer_started: bool = False
        self._prebuffer_ready: bool = False
        self._prebuffer_target_idx: int = -1
        self._prebuffer_track_id: str = ""
        self._prebuffer_stream_url: str = ""
        self._prebuffer_token: int = 0

        self._stats_last_pos_ms: int = 0
        self._stats_accum_ms: int = 0

        from audio_ducking_service import AudioDuckingController
        from listening_stats import ListeningStatsStore
        from music_audio_cache import SlidingWindowAudioCache
        from music_download_manager import MusicDownloadManager
        self.ducking = AudioDuckingController(parent=self)
        self.ducking.duck_factor_changed.connect(lambda _f: self._apply_effective_volumes())
        self.stats_store = ListeningStatsStore()
        self.audio_cache = SlidingWindowAudioCache(ym_service=ym_service, parent=self)
        self.audio_cache.cleanup_orphans()
        pytest_offline_dir = (
            Path(os.environ.get("TEMP", ".")) / "noira_pytest_offline"
            if os.environ.get("PYTEST_CURRENT_TEST")
            else None
        )
        self.download_manager = MusicDownloadManager(
            taste_engine=self.taste_engine,
            audio_cache=self.audio_cache,
            ym_service=ym_service,
            offline_dir=pytest_offline_dir,
            parent=self,
        )
        self._force_offline: bool = False
        self._check_online_fn: Optional[Callable[[], bool]] = None
        self._net_online_cache: Tuple[float, bool] = (0.0, True)
        self._offline_wave_active: bool = False

        self._player = None
        self._audio_output = None
        self._shutting_down: bool = False
        self._last_skip_ts: float = 0.0
        self._deferred_play_idx: int = -1
        self._deferred_play_token: int = 0
        self._deferred_play_timer = QTimer(self)
        self._deferred_play_timer.setSingleShot(True)
        self._deferred_play_timer.setInterval(80)
        self._deferred_play_timer.timeout.connect(self._execute_deferred_play)

        # Защита от нативного краша 0xc0000005 в Qt6 FFmpeg backend:
        # НИКОГДА не вызывать stop()/setSource()/play() синхронно внутри слотов
        # errorOccurred или mediaStatusChanged(EndOfMedia)!
        self._eom_advance_pending: bool = False
        self._deferred_eom_timer = QTimer(self)
        self._deferred_eom_timer.setSingleShot(True)
        self._deferred_eom_timer.setInterval(0)
        self._deferred_eom_timer.timeout.connect(self._execute_deferred_eom)

        self._error_action_pending: bool = False
        self._pending_error_action: str = ""
        self._pending_error_detail: str = ""
        self._error_burst_until: float = 0.0
        self._deferred_error_timer = QTimer(self)
        self._deferred_error_timer.setSingleShot(True)
        self._deferred_error_timer.setInterval(60)
        self._deferred_error_timer.timeout.connect(self._execute_deferred_media_error)

        # Thread-safe queue so raw Python worker threads NEVER call Qt Signal.emit() directly
        self._thread_results_q: "queue.SimpleQueue[tuple[str, tuple[Any, ...]]]" = queue.SimpleQueue()
        self._thread_results_timer: Optional[QTimer] = None
        if QCoreApplication.instance() is not None:
            self._thread_results_timer = QTimer(self)
            self._thread_results_timer.setInterval(25)
            self._thread_results_timer.timeout.connect(self._drain_thread_results)
            self._thread_results_timer.start()

        self._stream_resolved.connect(self._on_stream_resolved)
        self._prebuffer_url_ready.connect(self._on_prebuffer_url_ready)
        self._init_qt_audio()

        self._unsub_music_volume: Optional[Callable[[], None]] = None
        self._unsub_bus: List[Callable[[], None]] = []
        try:
            from core.event_bus import get_event_bus
            bus = get_event_bus()
            self._unsub_music_volume = bus.subscribe(
                "music.set_volume", self._on_event_music_set_volume
            )
            self._unsub_bus.append(
                bus.subscribe("system.game_started", self._on_event_game_started)
            )
            self._unsub_bus.append(
                bus.subscribe("system.game_stopped", self._on_event_game_stopped)
            )
        except Exception:
            self._unsub_music_volume = None

        if ym_service is not None:
            self.set_yandex_service(ym_service)

    def _on_event_game_started(self, _event_name: str, _payload: Dict[str, Any]) -> None:
        if self._shutting_down:
            return
        if hasattr(self, "taste_engine") and self.taste_engine is not None:
            self.taste_engine.set_gaming_mode(True)

    def _on_event_game_stopped(self, _event_name: str, _payload: Dict[str, Any]) -> None:
        if self._shutting_down:
            return
        if hasattr(self, "taste_engine") and self.taste_engine is not None:
            self.taste_engine.set_gaming_mode(False)

    def _on_event_music_set_volume(self, _event_name: str, payload: Dict[str, Any]) -> None:
        if self._shutting_down:
            return
        data = payload if isinstance(payload, dict) else {}
        mode = str(data.get("mode") or data.get("volume_mode") or "level").strip().lower()
        if "unmute" in mode:
            self.set_muted(False)
            return
        if "mute" in mode:
            self.set_muted(True)
            return
        raw_lvl = data.get("level")
        if raw_lvl is None:
            raw_lvl = data.get("volume")
        if raw_lvl is None:
            return
        try:
            lvl = max(0, min(100, int(round(float(raw_lvl)))))
        except (TypeError, ValueError):
            return
        if lvl > 0 and self.is_muted:
            self.set_muted(False)
        self.set_volume(lvl)

    def _enqueue_thread_result(self, kind: str, args: tuple[Any, ...]) -> None:
        if self._shutting_down:
            return
        self._thread_results_q.put((kind, args))

    def _drain_thread_results(self) -> None:
        if self._shutting_down:
            return
        for _ in range(24):
            try:
                kind, args = self._thread_results_q.get_nowait()
            except queue.Empty:
                break
            try:
                if kind == "stream_resolved":
                    self._on_stream_resolved(*args)
                elif kind == "prebuffer_ready":
                    self._on_prebuffer_url_ready(*args)
                elif kind == "artist_mix_ready":
                    tracks, batch_id, err, gen_id = args
                    self._on_wave_batch_loaded(tracks, batch_id, False, err, gen_id)
            except Exception as exc:
                logger.debug(f"Deferred thread result error ({kind}): {exc}")

    def shutdown(self) -> None:
        self._shutting_down = True
        unsub = getattr(self, "_unsub_music_volume", None)
        if callable(unsub):
            try:
                unsub()
            except Exception:
                pass
            self._unsub_music_volume = None
        for u in list(getattr(self, "_unsub_bus", None) or ()):
            try:
                u()
            except Exception:
                pass
        if hasattr(self, "_unsub_bus"):
            self._unsub_bus.clear()
        for t_attr in (
            "_crossfade_timer",
            "_deferred_play_timer",
            "_deferred_eom_timer",
            "_deferred_error_timer",
            "_thread_results_timer",
            "_transport_fade_timer",
        ):
            t_obj = getattr(self, t_attr, None)
            if t_obj is not None:
                try:
                    t_obj.stop()
                except Exception:
                    pass
        try:
            self._stop_player_immediately(clear_source=True)
        except Exception:
            pass
        if hasattr(self, "taste_engine") and self.taste_engine is not None:
            try:
                self.taste_engine.flush()
            except Exception:
                pass
        if hasattr(self, "audio_cache") and self.audio_cache is not None:
            try:
                self.audio_cache.shutdown(cleanup=True)
            except Exception:
                pass
        if hasattr(self, "ducking") and self.ducking is not None:
            try:
                self.ducking.stop_monitoring()
            except Exception:
                pass
        if hasattr(self, "download_manager") and self.download_manager is not None:
            try:
                self.download_manager.shutdown()
            except Exception:
                pass

    @property
    def taste_engine(self) -> Any:
        return self._taste_engine

    @taste_engine.setter
    def taste_engine(self, value: Any) -> None:
        self._taste_engine = value
        rec = getattr(self, "recommender", None)
        if rec is not None:
            rec.taste_engine = value
        dm = getattr(self, "download_manager", None)
        if dm is not None and hasattr(dm, "set_taste_engine"):
            dm.set_taste_engine(value)

    @property
    def current_index(self) -> int:
        return self._current_index

    @current_index.setter
    def current_index(self, value: int) -> None:
        self._current_index = int(value)

    def _init_qt_audio(self) -> None:
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

            self._deck_a = QMediaPlayer(self)
            self._out_a = QAudioOutput(self)
            self._deck_a.setAudioOutput(self._out_a)

            self._deck_b = QMediaPlayer(self)
            self._out_b = QAudioOutput(self)
            self._deck_b.setAudioOutput(self._out_b)

            self._active_deck = "a"
            self._deck_a_fade = 1.0
            self._deck_b_fade = 0.0
            self._player = self._deck_a
            self._audio_output = self._out_a
            self._apply_effective_volumes()

            for deck_id, pl in (("a", self._deck_a), ("b", self._deck_b)):
                pl.positionChanged.connect(lambda pos, d=deck_id: self._on_deck_position(d, pos))
                pl.durationChanged.connect(lambda dur, d=deck_id: self._on_deck_duration(d, dur))
                pl.playbackStateChanged.connect(lambda st, d=deck_id: self._on_deck_state(d, st))
                pl.mediaStatusChanged.connect(lambda ms, d=deck_id: self._on_deck_media_status(d, ms))
                pl.errorOccurred.connect(lambda err, msg="", d=deck_id: self._on_deck_error(d, err, msg))
        except Exception as exc:
            logger.warning(f"QtMultimedia недоступен (headless режим плеера): {exc}")
            self._player = None
            self._audio_output = None
            self._deck_a = None
            self._deck_b = None

    def _standby_deck(self):
        if self._active_deck == "a":
            return "b", self._deck_b, self._out_b
        return "a", self._deck_a, self._out_a

    def _tick_transport_fade(self) -> None:
        elapsed = time.monotonic() - self._transport_fade_t0
        frac = max(0.0, min(1.0, elapsed / max(0.05, self._transport_fade_dur_s)))
        eased = frac * frac * (3.0 - 2.0 * frac)
        self._transport_fade = self._transport_fade_start + (self._transport_fade_target - self._transport_fade_start) * eased
        self._apply_effective_volumes()
        if frac >= 1.0:
            self._transport_fade_timer.stop()
            cb = self._transport_fade_on_done
            self._transport_fade_on_done = None
            if callable(cb):
                cb()

    def _start_transport_fade(self, target: float, duration_ms: int = 240, on_done: Optional[Callable[[], None]] = None) -> None:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            self._transport_fade_timer.stop()
            self._transport_fade = float(target)
            self._transport_fade_on_done = None
            self._apply_effective_volumes()
            if callable(on_done):
                on_done()
            return
        self._transport_fade_timer.stop()
        self._transport_fade_start = float(self._transport_fade)
        self._transport_fade_target = max(0.0, min(1.0, float(target)))
        self._transport_fade_dur_s = max(0.08, float(duration_ms) / 1000.0)
        self._transport_fade_t0 = time.monotonic()
        self._transport_fade_on_done = on_done
        self._transport_fade_timer.start()

    def _ensure_audible_start(self) -> None:
        """Сбрасывает fade-out и применяет реальную громкость на активной деке перед play()."""
        self._transport_fade_timer.stop()
        self._transport_fade_on_done = None
        self._is_fading_out = False
        self._target_playing_state = True
        self._transport_fade = 1.0
        if not self._crossfade_active:
            if self._active_deck == "b":
                self._deck_a_fade = 0.0
                self._deck_b_fade = 1.0
            else:
                self._deck_a_fade = 1.0
                self._deck_b_fade = 0.0
        self._apply_effective_volumes()

    def _apply_effective_volumes(self) -> None:
        base = (self.store.get_volume() / 100.0) * float(self.ducking.factor) * float(getattr(self, "_transport_fade", 1.0))
        if self._out_a is not None:
            self._out_a.setVolume(max(0.0, min(1.0, base * self._deck_a_fade)))
            self._out_a.setMuted(self.is_muted)
        if self._out_b is not None:
            self._out_b.setVolume(max(0.0, min(1.0, base * self._deck_b_fade)))
            self._out_b.setMuted(self.is_muted)
        if self._audio_output is not None and self._audio_output not in (self._out_a, self._out_b):
            self._audio_output.setVolume(max(0.0, min(1.0, base)))
            self._audio_output.setMuted(self.is_muted)

    def set_yandex_service(self, ym_service: Any) -> None:
        if self.ym_service is ym_service:
            return
        if self.ym_service is not None:
            for sig_name, slot in (
                ("stream_url_resolved", self._on_ym_stream_url_resolved),
                ("wave_batch_loaded", self._on_wave_batch_loaded),
                ("track_like_updated", self._on_ym_track_like_updated),
            ):
                sig = getattr(self.ym_service, sig_name, None)
                if sig is not None:
                    try:
                        sig.disconnect(slot)
                    except (RuntimeError, TypeError):
                        pass

        self.ym_service = ym_service
        if hasattr(self, "audio_cache"):
            self.audio_cache.set_ym_service(ym_service)
        if hasattr(self, "download_manager"):
            self.download_manager.set_ym_service(ym_service)
        if ym_service is not None:
            ym_service.stream_url_resolved.connect(self._on_ym_stream_url_resolved)
            ym_service.wave_batch_loaded.connect(self._on_wave_batch_loaded)
            ym_service.track_like_updated.connect(self._on_ym_track_like_updated)

    # ------------------------------------------------------------------
    # Внутренние утилиты состояния и телеметрии
    # ------------------------------------------------------------------

    def _is_network_online(self, timeout: float = 1.2) -> bool:
        if getattr(self, "_force_offline", False):
            return False
        fn = getattr(self, "_check_online_fn", None)
        if callable(fn):
            try:
                return bool(fn())
            except Exception:
                return False
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return True
        now_m = time.monotonic()
        cached_ts, cached_val = getattr(self, "_net_online_cache", (0.0, True))
        if cached_ts > 0.0 and (now_m - cached_ts) < 5.0:
            return cached_val
        online = False
        try:
            with socket.create_connection(("api.music.yandex.net", 443), timeout=float(timeout)):
                online = True
        except OSError:
            online = False
        self._net_online_cache = (now_m, online)
        return online

    def _set_playback_status(self, status: str) -> None:
        self.playback_status = status
        self.playback_status_changed.emit(status)

    @staticmethod
    def _format_meta_title(meta: Optional[TrackMeta]) -> str:
        if meta is None:
            return "Трек не выбран"
        if meta.artist_str and meta.title:
            return f"{meta.artist_str} - {meta.title}"
        return meta.title or "Трек не выбран"

    def _build_local_queue_metas(self, tracks: List[str]) -> List[TrackMeta]:
        from yandex_music_importer import is_stream_entry, parse_stream_entry

        result: List[TrackMeta] = []
        for raw_entry in tracks:
            if is_stream_entry(raw_entry):
                info = parse_stream_entry(raw_entry)
                result.append(
                    TrackMeta(
                        id=raw_entry,
                        title=info["title"],
                        source_type="ymstream",
                        stream_entry=raw_entry,
                    )
                )
            else:
                p = Path(raw_entry)
                result.append(
                    TrackMeta(
                        id=raw_entry,
                        title=p.stem or p.name,
                        source_type="local",
                        local_path=str(p),
                    )
                )
        return result

    def _pause_play_telemetry(self) -> None:
        if self._play_segment_started_at is not None:
            self._accumulated_play_sec += max(0.0, time.monotonic() - self._play_segment_started_at)
            self._play_segment_started_at = None

    def _resume_play_telemetry(self) -> None:
        if self._play_segment_started_at is None:
            self._play_segment_started_at = time.monotonic()

    def _flush_played_seconds(self) -> float:
        self._pause_play_telemetry()
        total = round(max(0.0, self._accumulated_play_sec), 3)
        self._accumulated_play_sec = 0.0
        return total

    def _start_play_telemetry(self, meta: TrackMeta, *, is_retry: bool = False) -> None:
        if is_retry:
            self._resume_play_telemetry()
            return
        self._accumulated_play_sec = 0.0
        self._play_segment_started_at = time.monotonic()
        self._crossfade_started = False
        self._stats_last_pos_ms = 0
        self._stats_accum_ms = 0
        self._paused_by_lock = False
        try:
            self._last_track_start_volume = int(self.store.get_volume())
        except Exception:
            pass
        try:
            self.stats_store.record_listen(
                track_id=meta.id,
                title=meta.title,
                artist=meta.artist_str or ", ".join(meta.artists) or "Исполнитель",
                cover_url=meta.cover_url,
                seconds=0.0,
                is_new_play=True,
            )
        except Exception:
            pass
        if hasattr(self, "taste_engine") and self.taste_engine is not None:
            try:
                self.taste_engine.record_daily_play(meta)
            except Exception:
                pass
            if self.queue_mode == "wave":
                try:
                    self.taste_engine.increment_tracks_since_recheck(1)
                except Exception:
                    pass
        if self.queue_mode == "wave" and meta.source_type == "yandex":
            self._active_wave_track_id = meta.id
            self._active_wave_batch_id = meta.batch_id or self._active_wave_batch_id
            self._active_wave_station_id = meta.station_id or DEFAULT_STATION_ID
            if self.ym_service is not None and not self._offline_wave_active and self._is_network_online():
                self.ym_service.send_rotor_feedback_async(
                    "track_started",
                    track_id=meta.id,
                    batch_id=self._active_wave_batch_id,
                    station_id=self._active_wave_station_id,
                )

    def _send_wave_skip_if_active(self) -> None:
        if self.queue_mode == "wave" and self._active_wave_track_id:
            played = self._flush_played_seconds()
            if self.ym_service is not None and not self._offline_wave_active and self._is_network_online():
                self.ym_service.send_rotor_feedback_async(
                    "skip",
                    track_id=self._active_wave_track_id,
                    total_played_seconds=played,
                    batch_id=self._active_wave_batch_id,
                    station_id=self._active_wave_station_id,
                )
            self._active_wave_track_id = ""
        else:
            self._pause_play_telemetry()

    def _maybe_prefetch_wave(self, force: bool = False) -> None:
        if (
            self.queue_mode != "wave"
            or self._offline_wave_active
            or self.ym_service is None
            or not self.ym_service.has_token()
            or not self._is_network_online()
        ):
            return
        if self._wave_fetching or not self.queue_tracks:
            return
        remaining = len(self.queue_tracks) - 1 - self._current_index
        if force or remaining <= _WAVE_PREFETCH_THRESHOLD:
            last_track = self.queue_tracks[-1]
            self._wave_fetching = True
            if self._active_wave_preset_key == "english_iconic_80s_plus" and hasattr(self.ym_service, "fetch_english_hits_async"):
                self.ym_service.fetch_english_hits_async(
                    generation_id=self._wave_gen_token,
                    append=True,
                )
            else:
                target_sid = (
                    self._active_wave_station_id
                    if self._active_wave_station_id and not self._active_wave_station_id.startswith("artist:")
                    else DEFAULT_STATION_ID
                )
                if target_sid != DEFAULT_STATION_ID:
                    try:
                        self.ym_service.fetch_next_wave_batch_async(
                            last_track.id,
                            generation_id=self._wave_gen_token,
                            station_id=target_sid,
                        )
                    except TypeError:
                        self.ym_service.fetch_next_wave_batch_async(
                            last_track.id,
                            generation_id=self._wave_gen_token,
                        )
                else:
                    self.ym_service.fetch_next_wave_batch_async(
                        last_track.id,
                        generation_id=self._wave_gen_token,
                    )

    def _row_to_yandex_meta(self, row: Dict[str, Any]) -> Optional[TrackMeta]:
        tid = str(row.get("track_id") or "").strip()
        if not tid or "://" in tid or "\\" in tid or tid.startswith(("dz:", "ymstream:", "sc:", "yt:")):
            return None
        title = str(row.get("title") or "").strip()
        if not title:
            return None
        artist = str(row.get("artist") or "").strip()
        arts = [artist] if artist else []
        aids: List[str] = []
        raw_aids = row.get("artist_ids")
        if isinstance(raw_aids, str) and raw_aids:
            try:
                import json as _json
                parsed = _json.loads(raw_aids)
                if isinstance(parsed, list):
                    aids = [str(x) for x in parsed if x]
            except Exception:
                aids = []
        elif isinstance(raw_aids, list):
            aids = [str(x) for x in raw_aids if x]
        dur_ms = int(round(float(row.get("duration_sec") or 0.0) * 1000))
        return TrackMeta(
            id=tid,
            title=title,
            artists=arts,
            artist_str=artist,
            duration_ms=dur_ms,
            cover_url=str(row.get("cover_url") or ""),
            source_type="yandex",
            liked=int(row.get("likes") or 0) > 0,
            station_id=self._active_wave_station_id or DEFAULT_STATION_ID,
            artist_ids=aids,
            album_id=str(row.get("album_id") or ""),
            genre=str(row.get("genre") or "").lower(),
            year=int(row.get("year") or 0),
        )

    def _maybe_pop_recheck_candidate(self, *, offline_ids: Optional[Set[str]] = None) -> Optional[TrackMeta]:
        if self.queue_mode != "wave":
            return None
        if self._active_wave_preset_key in ("favorite", "artist"):
            return None
        if offline_ids is None and (self.ym_service is None or not self.ym_service.has_token()):
            return None
        if not hasattr(self, "taste_engine") or self.taste_engine is None:
            return None
        try:
            if self.taste_engine.get_tracks_since_recheck() < RECHECK_INTERVAL_TRACKS:
                return None

            def _cand_filter(r: Dict[str, Any]) -> bool:
                if offline_ids is not None and str(r.get("track_id") or "").strip() not in offline_ids:
                    return False
                if self._active_wave_preset_key == "english_iconic_80s_plus":
                    return is_strictly_english_track(r, min_year=1980)
                return True

            row = self.taste_engine.pick_recheck_candidate(candidate_filter=_cand_filter)
            if row is None:
                return None
            meta = self._row_to_yandex_meta(row)
            if meta is None:
                return None
            if offline_ids is not None and hasattr(self, "download_manager"):
                lp = self.download_manager.get_local_audio_path(meta.id)
                if lp is not None:
                    meta.local_path = str(lp)
                cp = self.download_manager.get_local_cover_path(meta.id)
                if cp is not None:
                    meta.cover_url = str(cp)
            self.taste_engine.reset_tracks_since_recheck()
            return meta
        except Exception as exc:
            logger.debug("Recheck candidate selection failed: %s", exc)
            return None

    def _build_db_bucket_candidates(self) -> Tuple[List[TrackMeta], List[TrackMeta]]:
        if self.ym_service is None or not self.ym_service.has_token():
            return [], []
        if not hasattr(self, "taste_engine") or self.taste_engine is None:
            return [], []
        comfort: List[TrackMeta] = []
        rediscovery: List[TrackMeta] = []
        try:
            for row in self.taste_engine.get_anchor_tracks(min_days_ago=5.0, limit=12):
                m = self._row_to_yandex_meta(row)
                if m is not None:
                    comfort.append(m)
            for row in self.taste_engine.get_rediscovery_tracks(min_days_ago=45.0, min_ewma=1.5, limit=10):
                m = self._row_to_yandex_meta(row)
                if m is not None:
                    rediscovery.append(m)
        except Exception as exc:
            logger.debug("DB bucket candidate load failed: %s", exc)
        return comfort, rediscovery

    def _extra_recent_keys_for_queue(self, *, keep_upto_idx: int) -> Set[str]:
        keys: Set[str] = set()
        if not self.queue_tracks or keep_upto_idx < 0:
            return keys
        upper = min(len(self.queue_tracks) - 1, int(keep_upto_idx))
        for tr in self.queue_tracks[: upper + 1]:
            if tr is None:
                continue
            art = tr.artist_str or (tr.artists[0] if getattr(tr, "artists", None) else "")
            bnk = build_base_norm_key(art, getattr(tr, "title", ""), getattr(tr, "version", ""))
            if bnk and bnk != "::":
                keys.add(bnk)
            if getattr(tr, "id", ""):
                keys.add(str(tr.id))
        return keys

    def set_wave_preset(self, name_or_key: str, group_key: str = "") -> str:
        preset = self.recommender.set_preset(name_or_key, group_key=group_key)
        self._active_wave_preset_key = preset.key
        return preset.key

    def _track_matches_vibe_ban(self, meta: Optional[TrackMeta]) -> bool:
        if meta is None:
            return False
        art = meta.artist_str or (meta.artists[0] if getattr(meta, "artists", None) else "")
        n_art = _norm_artist(art)
        n_gen = str(getattr(meta, "genre", "") or "").strip().lower()
        return self.recommender.steering.is_banned(n_art, n_gen)

    def rebuild_queue_tail(self, *, reason: str = "vibe_shift") -> bool:
        """
        Пересобирает хвост очереди «Моей волны» (например, после Vibe Shift),
        НИКОГДА не удаляя активный или предзагруженный текущий трек.
        """
        if self.queue_mode != "wave" or not self.queue_tracks:
            return False
        cur_idx = max(-1, self._current_index)
        keep_upto = cur_idx
        dropped_next = False
        next_idx = cur_idx + 1
        if 0 <= next_idx < len(self.queue_tracks):
            next_meta = self.queue_tracks[next_idx]
            if reason == "vibe_shift" and self._track_matches_vibe_ban(next_meta):
                # Текущий ещё не переключился на next_idx — можно безопасно заменить next_idx
                dropped_next = True
            else:
                keep_upto = next_idx

        preserved = list(self.queue_tracks[: keep_upto + 1])
        tail_pool = list(self.queue_tracks[keep_upto + 1 :])
        comfort, rediscovery = self._build_db_bucket_candidates()
        extra_keys = self._extra_recent_keys_for_queue(keep_upto_idx=keep_upto)
        rebuilt = self.recommender.build_queue(
            tail_pool,
            comfort_candidates=comfort,
            rediscovery_candidates=rediscovery,
            output_size=max(10, len(tail_pool)),
            target_pool_size=60,
            seed_artist=self._active_artist_mix_seed,
            extra_recent_keys=extra_keys,
        )
        if not rebuilt and tail_pool:
            rebuilt = [t for t in tail_pool if not self._track_matches_vibe_ban(t)] or tail_pool

        if dropped_next:
            self._cancel_crossfade_and_prebuffer(stop_standby=True)

        self.queue_tracks = preserved + rebuilt
        self.queue_updated.emit(list(self.queue_tracks), self._current_index)
        if self.ym_service is not None and rebuilt:
            self.ym_service.preload_covers(rebuilt, max_count=5)
        self.sync_sliding_cache(self._current_index)
        if (len(self.queue_tracks) - 1 - max(0, self._current_index)) < 5:
            self._maybe_prefetch_wave(force=True)
        return True

    # ------------------------------------------------------------------
    # Слоты QtMultimedia
    # ------------------------------------------------------------------

    def _on_deck_position(self, deck_id: str, pos: int) -> None:
        if deck_id != self._active_deck:
            return
        self._on_qt_position(pos)

    def _on_deck_duration(self, deck_id: str, dur: int) -> None:
        if deck_id != self._active_deck:
            return
        self._on_qt_duration(dur)

    def _on_deck_state(self, deck_id: str, state: Any) -> None:
        if deck_id != self._active_deck:
            return
        self._on_qt_state(state)

    def _on_deck_media_status(self, deck_id: str, status: Any) -> None:
        if deck_id != self._active_deck:
            # Заблаговременная буферизация резервной деки: при достижении BufferedMedia ставим на паузу в памяти
            if self._prebuffer_started and not self._crossfade_active:
                try:
                    from PySide6.QtMultimedia import QMediaPlayer
                    if status in (
                        QMediaPlayer.MediaStatus.BufferedMedia,
                        QMediaPlayer.MediaStatus.LoadedMedia,
                    ):
                        sb_id, sb_player, _ = self._standby_deck()
                        if deck_id == sb_id and sb_player is not None and not self._prebuffer_ready:
                            sb_player.pause()
                            self._prebuffer_ready = True
                except Exception:
                    pass
            return
        self._on_qt_media_status(status)

    def _on_deck_error(self, deck_id: str, error: Any = None, error_string: str = "") -> None:
        if deck_id != self._active_deck:
            return
        self._on_qt_media_error(error, error_string)

    def _on_qt_position(self, pos: int) -> None:
        self._position_ms = int(pos)
        self.position_changed.emit(self._position_ms, self._duration_ms)

        # Запись реальных секунд прослушивания для Noira Wrapped
        if self._is_playing and self._position_ms > self._stats_last_pos_ms:
            delta = self._position_ms - self._stats_last_pos_ms
            if 0 < delta < 2500:
                self._stats_accum_ms += delta
                if self._stats_accum_ms >= 5000:
                    sec = self._stats_accum_ms / 1000.0
                    self._stats_accum_ms = 0
                    meta = self.current_track_meta()
                    if meta is not None:
                        self.stats_store.record_listen(
                            track_id=meta.id,
                            title=meta.title,
                            artist=meta.artist_str or ", ".join(meta.artists) or "Исполнитель",
                            cover_url=meta.cover_url,
                            seconds=sec,
                            is_new_play=False,
                        )
        self._stats_last_pos_ms = self._position_ms

        # 1. Заблаговременная буферизация следующей деки за 15с до конца трека
        rep_mode = getattr(self, "repeat_mode", getattr(self.store, "repeat_mode", "off"))
        if hasattr(self.store, "get_repeat_mode"):
            try:
                rep_mode = self.store.get_repeat_mode()
            except Exception:
                pass
        remaining_ms = self._duration_ms - self._position_ms
        if (
            self._is_playing
            and not self._prebuffer_started
            and not self._crossfade_started
            and not self._crossfade_active
            and rep_mode != "one"
            and self._duration_ms > 18000
            and remaining_ms <= 15000
        ):
            self._maybe_prebuffer_next_deck()

        # 2. Equal-Power кроссфейд за 3.5с до конца трека
        if (
            self._is_playing
            and not self._crossfade_started
            and not self._crossfade_active
            and rep_mode != "one"
            and self._duration_ms > 8000
            and remaining_ms <= 3500
        ):
            self._maybe_trigger_crossfade()

    def _resolve_next_index_for_crossfade(self) -> Optional[int]:
        if hasattr(self, "_next_queue_index"):
            nxt = self._next_queue_index()
            if nxt is not None:
                return nxt
        tracks = self.queue_tracks if self.queue_tracks else self.current_tracks()
        if not tracks:
            return None
        rep_mode = self.store.get_repeat_mode() if hasattr(self.store, "get_repeat_mode") else "off"
        if self.queue_mode in ("collection", "local") and self.store.get_shuffle() and len(tracks) > 1:
            choices = [i for i in range(len(tracks)) if i != self._current_index]
            return random.choice(choices) if choices else None
        nxt = self._current_index + 1
        if nxt >= len(tracks):
            if rep_mode == "all":
                return 0
            return None
        return nxt

    def _resolve_meta_for_index(self, idx: int) -> Optional[TrackMeta]:
        if self.queue_tracks and 0 <= idx < len(self.queue_tracks):
            m = self.queue_tracks[idx]
            if isinstance(m, TrackMeta):
                return m
        tracks = self.current_tracks()
        if tracks and 0 <= idx < len(tracks):
            metas = self._build_local_queue_metas(tracks)
            if 0 <= idx < len(metas):
                return metas[idx]
        return None

    def _active_deck_local_paths(self) -> List[str]:
        paths: List[str] = []
        for pl in (self._deck_a, self._deck_b, self._player):
            if pl is not None and hasattr(pl, "source"):
                try:
                    src = pl.source()
                    if src.isLocalFile():
                        paths.append(src.toLocalFile())
                except Exception:
                    pass
        return paths

    def sync_sliding_cache(self, current_index: Optional[int] = None) -> None:
        """Синхронизирует непрерывное скользящее окно кэша [-3 ... +3] и докачку волны."""
        idx = self._current_index if current_index is None else int(current_index)
        if not hasattr(self, "audio_cache") or not self.queue_tracks or idx < 0 or idx >= len(self.queue_tracks):
            return
        if self._offline_wave_active or not self._is_network_online():
            return
        try:
            if self.queue_mode == "wave" and (len(self.queue_tracks) - 1 - idx) < 3:
                self._maybe_prefetch_wave(force=True)
            rep = self.store.get_repeat_mode() if hasattr(self.store, "get_repeat_mode") else "off"
            self.audio_cache.sync_sliding_cache(
                self.queue_tracks,
                idx,
                repeat_mode=rep,
                active_deck_paths=self._active_deck_local_paths(),
            )
        except Exception:
            pass

    def _refresh_audio_cache_window(self) -> None:
        self.sync_sliding_cache(self._current_index)

    def _maybe_prebuffer_next_deck(self) -> None:
        if self._deck_a is None or self._deck_b is None:
            return
        nxt = self._resolve_next_index_for_crossfade()
        if nxt is None:
            return
        nxt_meta = self._resolve_meta_for_index(nxt)
        if nxt_meta is None:
            return

        self._prebuffer_started = True
        self._prebuffer_ready = False
        self._prebuffer_target_idx = nxt
        self._prebuffer_track_id = nxt_meta.id
        self._prebuffer_stream_url = ""
        self._prebuffer_token += 1
        cur_tok = self._prebuffer_token

        if hasattr(self, "download_manager"):
            local_dl = self.download_manager.get_local_audio_path(nxt_meta.id)
            if local_dl is not None:
                self._on_prebuffer_url_ready(cur_tok, nxt, QUrl.fromLocalFile(str(local_dl)).toString())
                return
        if nxt_meta.source_type == "local" and nxt_meta.local_path:
            self._on_prebuffer_url_ready(cur_tok, nxt, QUrl.fromLocalFile(nxt_meta.local_path).toString())
            return
        cached_local = self.audio_cache.get_cached_path(nxt_meta.id) if hasattr(self, "audio_cache") else None
        if cached_local:
            self._on_prebuffer_url_ready(cur_tok, nxt, QUrl.fromLocalFile(cached_local).toString())
            return
        if nxt_meta.stream_entry and nxt_meta.stream_entry.startswith("http"):
            self._on_prebuffer_url_ready(cur_tok, nxt, nxt_meta.stream_entry)
            return

        def _worker() -> None:
            resolved_url = ""
            try:
                if nxt_meta.source_type == "yandex" and self.ym_service is not None:
                    if hasattr(self.ym_service, "resolve_stream_url"):
                        ok, u, _ = self.ym_service.resolve_stream_url(nxt_meta.id)
                        if ok and u:
                            resolved_url = u
                elif nxt_meta.stream_entry:
                    from yandex_music_importer import is_stream_entry, parse_stream_entry, resolve_audio_stream_url
                    if is_stream_entry(nxt_meta.stream_entry):
                        meta_d = parse_stream_entry(nxt_meta.stream_entry)
                        q = meta_d.get("q") or meta_d.get("title") or nxt_meta.title
                        ok_s, s_url, _ = resolve_audio_stream_url(q)
                        if ok_s and s_url:
                            resolved_url = s_url
            except Exception:
                resolved_url = ""
            if resolved_url:
                self._enqueue_thread_result("prebuffer_ready", (cur_tok, nxt, resolved_url))

        threading.Thread(target=_worker, daemon=True, name="NoiraPrebuffer").start()

    def _on_prebuffer_url_ready(self, token: int, target_idx: int, stream_url: str) -> None:
        if token != self._prebuffer_token or self._crossfade_active or not stream_url:
            return
        sb_id, sb_player, _ = self._standby_deck()
        if sb_player is None:
            return
        self._prebuffer_stream_url = stream_url
        if sb_id == "a":
            self._deck_a_fade = 0.0
        else:
            self._deck_b_fade = 0.0
        self._apply_effective_volumes()
        try:
            sb_player.setSource(QUrl(stream_url))
            sb_player.play()
        except Exception:
            pass

    def _maybe_trigger_crossfade(self) -> None:
        if self._deck_a is None or self._deck_b is None:
            return
        nxt = (
            self._prebuffer_target_idx
            if (self._prebuffer_started and self._prebuffer_target_idx >= 0)
            else self._resolve_next_index_for_crossfade()
        )
        if nxt is None:
            return
        self._crossfade_started = True
        self._start_crossfade_to_index(nxt, duration_ms=3500)

    def _start_crossfade_to_index(self, nxt_idx: int, duration_ms: int = 3500) -> None:
        nxt_meta = self._resolve_meta_for_index(nxt_idx)
        if nxt_meta is None:
            return

        stream_url = self._prebuffer_stream_url if (self._prebuffer_target_idx == nxt_idx and self._prebuffer_stream_url) else ""
        if not stream_url and hasattr(self, "download_manager"):
            local_dl = self.download_manager.get_local_audio_path(nxt_meta.id)
            if local_dl is not None:
                stream_url = QUrl.fromLocalFile(str(local_dl)).toString()
        if not stream_url and hasattr(self, "audio_cache"):
            cached_local = self.audio_cache.get_cached_path(nxt_meta.id)
            if cached_local:
                stream_url = QUrl.fromLocalFile(cached_local).toString()
        if not stream_url:
            if nxt_meta.source_type == "local" and nxt_meta.local_path:
                stream_url = QUrl.fromLocalFile(nxt_meta.local_path).toString()
            elif nxt_meta.stream_entry and nxt_meta.stream_entry.startswith("http"):
                stream_url = nxt_meta.stream_entry
            elif nxt_meta.source_type == "yandex" and self.ym_service is not None:
                ok, cached_u, _ = self.ym_service.resolve_stream_url(nxt_meta.id) if hasattr(self.ym_service, "resolve_stream_url") else (False, "", "")
                if ok and cached_u:
                    stream_url = cached_u

        if not stream_url:
            return

        sb_id, sb_player, _sb_out = self._standby_deck()
        old_id = self._active_deck
        if sb_player is None:
            return

        self._crossfade_timer.stop()
        self._crossfade_target_idx = nxt_idx
        self._crossfade_out_deck = old_id
        self._crossfade_in_deck = sb_id
        self._crossfade_duration_ms = max(220, int(duration_ms))
        self._crossfade_started_ts = time.monotonic()
        self._crossfade_paused_elapsed_ms = 0.0
        self._crossfade_active = True

        # При t = 0.0: уходящая дека cos(0) = 1.0, входящая sin(0) = 0.0
        if sb_id == "a":
            self._deck_a_fade = 0.0
            self._deck_b_fade = 1.0
        else:
            self._deck_b_fade = 0.0
            self._deck_a_fade = 1.0
        self._apply_effective_volumes()

        # Если дека ещё не загружена (короткий трек), грузим источник; иначе мгновенно стартуем из буфера
        try:
            if not self._prebuffer_ready or sb_player.source().toString() != stream_url:
                sb_player.setSource(QUrl(stream_url))
            sb_player.play()
        except Exception:
            pass

        # Телеметрия уходящего трека волны и запись исхода в профиль вкусов
        prev_meta = self.current_track_meta()
        prev_dur_sec = float(self._duration_ms) / 1000.0 if self._duration_ms > 0 else 0.0
        played = self._flush_played_seconds()
        if prev_meta is not None and hasattr(self, "taste_engine") and self.taste_engine is not None:
            try:
                outcome = self.taste_engine.record_playback_outcome(
                    prev_meta,
                    played_seconds=played,
                    duration_seconds=prev_dur_sec,
                    auto_advance=True,
                    paused_by_lock=self._paused_by_lock,
                    prev_artist=self._prev_artist_for_transition,
                    is_recheck=_is_recheck_meta(prev_meta),
                )
                if hasattr(self, "recommender") and self.recommender is not None:
                    self.recommender.record_outcome(prev_meta, outcome)
                if outcome != "protected":
                    self._prev_artist_for_transition = (
                        prev_meta.artist_str or (prev_meta.artists[0] if getattr(prev_meta, "artists", None) else "")
                    )
            except Exception:
                pass
        if self.queue_mode == "wave" and self._active_wave_track_id and self.ym_service is not None and not self._offline_wave_active and self._is_network_online():
            try:
                self.ym_service.send_rotor_feedback_async(
                    "track_finished",
                    track_id=self._active_wave_track_id,
                    total_played_seconds=played,
                    batch_id=self._active_wave_batch_id,
                    station_id=self._active_wave_station_id,
                )
            except Exception:
                pass

        # Мгновенное переключение главной деки и UI на новый трек при t = 0.0
        self._active_deck = sb_id
        self._player = sb_player
        self._audio_output = self._out_a if sb_id == "a" else self._out_b
        self._current_index = nxt_idx
        self._is_playing = True
        self._stats_last_pos_ms = 0
        self._stats_accum_ms = 0
        self._accumulated_play_sec = 0.0
        self._play_segment_started_at = time.monotonic()
        self._position_ms = 0
        try:
            self._duration_ms = max(0, int(sb_player.duration() or 0))
        except Exception:
            self._duration_ms = 0

        if self.queue_mode == "wave":
            self._active_wave_track_id = nxt_meta.id
            self._active_wave_batch_id = getattr(nxt_meta, "wave_batch_id", "") or self._active_wave_batch_id
            if hasattr(self, "taste_engine") and self.taste_engine is not None:
                try:
                    self.taste_engine.increment_tracks_since_recheck(1)
                except Exception:
                    pass
            self._maybe_prefetch_wave()

        title = self._format_meta_title(nxt_meta)
        self.position_changed.emit(0, self._duration_ms)
        self.track_changed.emit(title, self._current_index, len(self.queue_tracks))
        self.current_track_meta_changed.emit(nxt_meta)
        self.queue_updated.emit(list(self.queue_tracks), self._current_index)
        self._set_playback_status("playing")
        self.state_changed.emit()

        self._crossfade_timer.start()
        self._refresh_audio_cache_window()

    def _on_crossfade_tick(self) -> None:
        if not self._crossfade_active:
            self._crossfade_timer.stop()
            return
        elapsed_ms = (time.monotonic() - self._crossfade_started_ts) * 1000.0
        dur_ms = max(1.0, float(self._crossfade_duration_ms))
        t = max(0.0, min(1.0, elapsed_ms / dur_ms))

        # Equal-Power Crossfade: cos(t * pi / 2) и sin(t * pi / 2)
        out_fade = math.cos(t * math.pi / 2.0)
        in_fade = math.sin(t * math.pi / 2.0)

        if self._crossfade_in_deck == "a":
            self._deck_a_fade = in_fade
            self._deck_b_fade = out_fade
        else:
            self._deck_b_fade = in_fade
            self._deck_a_fade = out_fade
        self._apply_effective_volumes()

        if t >= 1.0:
            self._finish_crossfade()

    def _finish_crossfade(self) -> None:
        self._crossfade_timer.stop()
        out_deck = self._crossfade_out_deck
        in_deck = self._crossfade_in_deck
        self._crossfade_active = False
        self._crossfade_started = False
        self._prebuffer_started = False
        self._prebuffer_ready = False
        self._prebuffer_stream_url = ""
        self._prebuffer_target_idx = -1

        if in_deck == "a":
            self._deck_a_fade = 1.0
            self._deck_b_fade = 0.0
        elif in_deck == "b":
            self._deck_b_fade = 1.0
            self._deck_a_fade = 0.0
        self._apply_effective_volumes()

        old_player = self._deck_a if out_deck == "a" else (self._deck_b if out_deck == "b" else None)
        if old_player is not None and old_player is not self._player:
            try:
                old_player.stop()
                old_player.setSource(QUrl())
            except Exception:
                pass

    def _cancel_crossfade_and_prebuffer(self, stop_standby: bool = True) -> None:
        self._crossfade_timer.stop()
        self._crossfade_active = False
        self._crossfade_started = False
        self._crossfade_out_deck = ""
        self._crossfade_in_deck = ""
        self._prebuffer_started = False
        self._prebuffer_ready = False
        self._prebuffer_stream_url = ""
        self._prebuffer_target_idx = -1
        self._prebuffer_token += 1

        if self._active_deck == "a":
            self._deck_a_fade = 1.0
            self._deck_b_fade = 0.0
        else:
            self._deck_b_fade = 1.0
            self._deck_a_fade = 0.0
        self._apply_effective_volumes()

        if stop_standby:
            _, sb_player, _ = self._standby_deck()
            if sb_player is not None:
                try:
                    sb_player.stop()
                    sb_player.setSource(QUrl())
                except Exception:
                    pass

    def _on_qt_duration(self, dur: int) -> None:
        self._duration_ms = max(0, int(dur))
        self.position_changed.emit(self._position_ms, self._duration_ms)

    def _on_qt_state(self, state: Any) -> None:
        try:
            from PySide6.QtMultimedia import QMediaPlayer

            is_playing = state == QMediaPlayer.PlaybackState.PlayingState
            # Во время плавного fade-out пользователь уже нажал Pause:
            # игнорируем запаздывающий PlayingState от QMediaPlayer, чтобы кнопка Play/Pause не отскакивала.
            if getattr(self, "_is_fading_out", False) and is_playing:
                return
            self._is_playing = is_playing
            if is_playing:
                self._target_playing_state = True
                self._consecutive_stream_errors = 0
                self._error_action_pending = False
                self._eom_advance_pending = False
                self._error_burst_until = 0.0
                if self.playback_status != "playing":
                    self._resume_play_telemetry()
                    self._set_playback_status("playing")
            elif state == QMediaPlayer.PlaybackState.PausedState:
                self._is_fading_out = False
                self._target_playing_state = False
                if self.playback_status == "playing":
                    self._pause_play_telemetry()
                    self._set_playback_status("paused")
            else:
                self._is_fading_out = False
                if self.playback_status == "playing":
                    self._pause_play_telemetry()
                    self._set_playback_status("idle")
        except Exception:
            self._is_playing = False
        self.state_changed.emit()

    def _execute_deferred_eom(self) -> None:
        self._eom_advance_pending = False
        if self._shutting_down:
            return
        self.next_track(auto_advance=True)

    def _execute_deferred_media_error(self) -> None:
        action = self._pending_error_action
        detail = self._pending_error_detail
        self._pending_error_action = ""
        self._pending_error_detail = ""
        self._error_action_pending = False
        if self._shutting_down:
            return
        if action == "skip":
            self.next_track(auto_advance=True)
            return
        if action == "stop":
            self._pause_play_telemetry()
            self._is_playing = False
            if self._player is not None:
                try:
                    self._player.stop()
                except Exception:
                    pass
            self._set_playback_status("error")
            self.stream_error.emit(detail or "Ошибка воспроизведения аудиопотока.")
            self.state_changed.emit()

    def _on_qt_media_status(self, status: Any) -> None:
        try:
            from PySide6.QtMultimedia import QMediaPlayer

            if status == QMediaPlayer.MediaStatus.EndOfMedia:
                if self._shutting_down or self._eom_advance_pending:
                    return
                if os.environ.get("PYTEST_CURRENT_TEST") or QCoreApplication.instance() is None:
                    self.next_track(auto_advance=True)
                    return
                self._eom_advance_pending = True
                self._deferred_eom_timer.start()
        except Exception:
            pass

    def _on_qt_media_error(self, error: Any = None, error_string: str = "") -> None:
        if self._shutting_down:
            return
        now = time.monotonic()
        # Подавляем лавину одинаковых ошибок FFmpeg (например 7× "Demuxing failed -5 I/O error" за 150 мс)
        if self._error_action_pending or now < self._error_burst_until:
            return
        self._error_burst_until = now + 0.35

        meta = self.current_track_meta()
        if (
            meta is not None
            and meta.source_type == "yandex"
            and self.ym_service is not None
            and meta.id not in self._retried_track_ids
        ):
            self._retried_track_ids.add(meta.id)
            self._pause_play_telemetry()
            self.ym_service.invalidate_stream_cache(meta.id)
            self._resolve_token += 1
            cur_token = self._resolve_token
            self._pending_ym_track_id = meta.id
            self._is_playing = False
            self._set_playback_status("loading")
            self.stream_resolving.emit(self._format_meta_title(meta))
            self.state_changed.emit()
            self.ym_service.resolve_stream_url_async(
                cur_token,
                meta.id,
                force_refresh=True,
            )
            return

        err_low = str(error_string or "").lower()
        if "demux" in err_low and meta is not None:
            if meta.stream_entry:
                try:
                    from music_search_service import invalidate_ytdlp_stream_cache
                    invalidate_ytdlp_stream_cache(meta.stream_entry)
                except Exception:
                    pass
            if self._try_ytdlp_fallback(meta):
                return
            if self._try_local_cache_fallback(meta):
                return

        self._consecutive_stream_errors += 1
        if (
            self.queue_mode in ("wave", "collection")
            and len(self.queue_tracks) > 1
            and self._consecutive_stream_errors <= 3
        ):
            logger.warning(f"Stream error ({error_string}), scheduling safe auto-skip to next track...")
            self._error_action_pending = True
            self._pending_error_action = "skip"
            self._pending_error_detail = ""
            if os.environ.get("PYTEST_CURRENT_TEST") or QCoreApplication.instance() is None:
                self._execute_deferred_media_error()
            else:
                self._deferred_error_timer.start()
            return

        detail = str(error_string or "").strip()
        if not detail and meta is not None:
            detail = f"Ошибка воспроизведения: {self._format_meta_title(meta)}"
        elif not detail:
            detail = "Ошибка воспроизведения аудиопотока."
        self._error_action_pending = True
        self._pending_error_action = "stop"
        self._pending_error_detail = detail
        if os.environ.get("PYTEST_CURRENT_TEST") or QCoreApplication.instance() is None:
            self._execute_deferred_media_error()
        else:
            self._deferred_error_timer.start()

    # ------------------------------------------------------------------
    # Слоты YandexMusicService
    # ------------------------------------------------------------------

    def _on_ym_stream_url_resolved(
        self,
        resolve_token: int,
        track_id: str,
        stream_url: str,
        error_msg: str,
    ) -> None:
        if resolve_token != self._resolve_token:
            return
        meta = self.current_track_meta()
        if meta is None or meta.id != track_id:
            return
        self._pending_ym_track_id = ""

        if not stream_url:
            if self._try_ytdlp_fallback(meta):
                return
            self._pause_play_telemetry()
            self._is_playing = False
            self._set_playback_status("error")
            self.stream_error.emit(
                error_msg or f"Не удалось загрузить поток для «{self._format_meta_title(meta)}»."
            )
            self.state_changed.emit()
            return

        is_retry = meta.id in self._retried_track_ids and self._active_wave_track_id == meta.id
        self._error_action_pending = False
        self._error_burst_until = 0.0
        if self._player is not None:
            self._ensure_audible_start()
            self._player.setSource(QUrl(stream_url))
            self._player.play()
        self._is_playing = True
        self._start_play_telemetry(meta, is_retry=is_retry)
        self._set_playback_status("playing")
        title = self._format_meta_title(meta)
        self.track_changed.emit(title, self._current_index, len(self.queue_tracks))
        self.current_track_meta_changed.emit(meta)
        self.state_changed.emit()

        if self.queue_mode == "wave":
            self._maybe_prefetch_wave()

    def _try_ytdlp_fallback(self, meta: Optional[TrackMeta]) -> bool:
        """Автоматический тихий fallback через yt-dlp (ytsearch1 / scsearch1) при сбое потока."""
        if meta is None:
            return False
        tid = str(getattr(meta, "id", "") or "")
        if not tid or tid in self._ytdlp_fallback_tried:
            return False
        title = str(getattr(meta, "title", "") or "").strip()
        artist = str(getattr(meta, "artist_str", "") or ", ".join(getattr(meta, "artists", None) or [])).strip()
        query = f"{artist} - {title}".strip(" -")
        if not query:
            return False

        self._ytdlp_fallback_tried.add(tid)
        self._pause_play_telemetry()
        self._resolve_token += 1
        cur_token = self._resolve_token
        idx = self._current_index
        total = len(self.queue_tracks)
        display_title = self._format_meta_title(meta)
        self._is_playing = False
        self._set_playback_status("loading")
        self.stream_resolving.emit(display_title)
        self.state_changed.emit()

        def _worker() -> None:
            url = ""
            err = ""
            try:
                from music_search_service import resolve_ytdlp_stream_url
                for expr in (f"ytsearch1:{query} audio", f"scsearch1:{query}"):
                    ok_fb, fb_url, fb_err = resolve_ytdlp_stream_url(expr)
                    if ok_fb and fb_url:
                        url = fb_url
                        break
                    err = fb_err or err
            except Exception as exc:
                err = str(exc)
            self._enqueue_thread_result(
                "stream_resolved",
                (
                    cur_token,
                    idx,
                    display_title,
                    total,
                    url,
                    "" if url else (err or f"Не удалось подобрать поток для «{display_title}»."),
                ),
            )

        threading.Thread(target=_worker, name="NoiraYtdlpFallback", daemon=True).start()
        return True

    def _try_local_cache_fallback(self, meta: Optional[TrackMeta]) -> bool:
        """При повторной ошибке Demuxing failed скачивает поток во временный локальный файл."""
        if meta is None:
            return False
        tid = str(getattr(meta, "id", "") or "")
        if not tid or tid in self._demux_cache_tried:
            return False
        title = str(getattr(meta, "title", "") or "").strip()
        artist = str(getattr(meta, "artist_str", "") or ", ".join(getattr(meta, "artists", None) or [])).strip()
        query = f"{artist} - {title}".strip(" -")
        target = str(getattr(meta, "stream_entry", "") or "").strip()
        if not target.startswith("http"):
            target = f"ytsearch1:{query} audio" if query else ""
        if not target:
            return False

        self._demux_cache_tried.add(tid)
        self._pause_play_telemetry()
        self._resolve_token += 1
        cur_token = self._resolve_token
        idx = self._current_index
        total = len(self.queue_tracks)
        display_title = self._format_meta_title(meta)
        self._is_playing = False
        self._set_playback_status("loading")
        self.stream_resolving.emit(display_title)
        self.state_changed.emit()

        def _cache_worker() -> None:
            local_url = ""
            err = ""
            try:
                from music_search_service import download_audio_to_temp_cache
                ok_dl, local_path, dl_err = download_audio_to_temp_cache(target, track_id=tid)
                if ok_dl and local_path:
                    local_url = QUrl.fromLocalFile(local_path).toString()
                else:
                    err = dl_err
            except Exception as exc:
                err = str(exc)
            self._enqueue_thread_result(
                "stream_resolved",
                (
                    cur_token,
                    idx,
                    display_title,
                    total,
                    local_url,
                    "" if local_url else (err or f"Ошибка загрузки потока «{display_title}»."),
                ),
            )

        threading.Thread(target=_cache_worker, name="NoiraDemuxCacheFallback", daemon=True).start()
        return True

    def _on_wave_batch_loaded(
        self,
        tracks: List[TrackMeta],
        batch_id: str,
        append: bool,
        err: str,
        gen_id: int,
    ) -> None:
        if gen_id != self._wave_gen_token:
            return
        self._wave_fetching = False
        if self.queue_mode != "wave":
            return

        if err or not tracks:
            awaiting = self._wave_awaiting_batch
            self._wave_awaiting_batch = False
            self._wave_prewarming = False
            self._wave_reseed_keep_current = False
            err_low = str(err or "").lower()
            is_net_err = (not self._is_network_online()) or any(
                tok in err_low for tok in ("connection", "network", "timeout", "dns", "ssl", "eof", "unreachable", "сет")
            )
            if (
                awaiting
                and not self.queue_tracks
                and is_net_err
                and hasattr(self, "download_manager")
                and self.download_manager.get_all_offline_metas()
            ):
                self.start_offline_wave(preset_key=self._active_wave_preset_key or "main")
                return
            if awaiting:
                self._is_playing = False
                self._set_playback_status("error" if err else "idle")
                self.state_changed.emit()
            if err:
                self.stream_error.emit(err)
            return

        if append or (self._wave_reseed_keep_current and 0 <= self._current_index < len(self.queue_tracks)):
            seen_ids = {t.id for t in self.queue_tracks}
            new_tracks: List[TrackMeta] = []
            for t in tracks:
                if t.id not in seen_ids:
                    seen_ids.add(t.id)
                    new_tracks.append(t)
            is_artist_mix = str(batch_id or "").startswith("artist_mix:")
            if hasattr(self, "recommender") and self.recommender is not None and new_tracks:
                if is_artist_mix:
                    self.recommender.set_preset("artist", group_key="artist")
                comfort, rediscovery = ([], []) if is_artist_mix else self._build_db_bucket_candidates()
                recheck_meta = None if is_artist_mix else self._maybe_pop_recheck_candidate()
                extra_keys = self._extra_recent_keys_for_queue(keep_upto_idx=len(self.queue_tracks) - 1)
                ranked = self.recommender.build_queue(
                    new_tracks,
                    comfort_candidates=comfort,
                    rediscovery_candidates=rediscovery,
                    recheck_candidate=recheck_meta,
                    output_size=max(10, len(new_tracks) + (1 if recheck_meta is not None else 0)),
                    target_pool_size=60,
                    seed_artist=self._active_artist_mix_seed if is_artist_mix else "",
                    extra_recent_keys=extra_keys,
                )
                if self._active_wave_preset_key == "english_iconic_80s_plus":
                    new_tracks = ranked
                else:
                    new_tracks = ranked if ranked else new_tracks
            elif (
                hasattr(self, "taste_engine")
                and self.taste_engine is not None
                and not is_artist_mix
            ):
                new_tracks = self.taste_engine.weighted_order(new_tracks)
            prev_len = len(self.queue_tracks)
            self.queue_tracks.extend(new_tracks)

            is_reseed = not append and self._wave_reseed_keep_current
            self._wave_reseed_keep_current = False
            if is_reseed and self.ym_service is not None:
                self.ym_service.send_rotor_feedback_async(
                    "radio_started",
                    batch_id=batch_id,
                    station_id=self._active_wave_station_id,
                )

            self.queue_updated.emit(list(self.queue_tracks), self._current_index)
            if self.ym_service is not None and new_tracks:
                self.ym_service.preload_covers(new_tracks, max_count=5)
            self.sync_sliding_cache(self._current_index)

            if self._active_wave_preset_key == "english_iconic_80s_plus":
                rem_after = len(self.queue_tracks) - 1 - max(0, self._current_index)
                if rem_after < 10 and self._english_refill_attempts < 2:
                    self._english_refill_attempts += 1
                    self._maybe_prefetch_wave(force=True)

            if self._wave_awaiting_batch:
                self._wave_awaiting_batch = False
                if prev_len < len(self.queue_tracks):
                    self.play_queue_index(prev_len)
                else:
                    self._is_playing = False
                    self._set_playback_status("idle")
            return

        # Первичный запуск «Моей волны»
        self._wave_reseed_keep_current = False
        seen_ids: Set[str] = set()
        deduped: List[TrackMeta] = []
        for tr in tracks:
            if tr.id not in seen_ids:
                seen_ids.add(tr.id)
                deduped.append(tr)

        is_artist_mix = str(batch_id or "").startswith("artist_mix:")
        if hasattr(self, "recommender") and self.recommender is not None and deduped:
            if is_artist_mix:
                self.recommender.set_preset("artist", group_key="artist")
            comfort, rediscovery = ([], []) if is_artist_mix else self._build_db_bucket_candidates()
            recheck_meta = None if is_artist_mix else self._maybe_pop_recheck_candidate()
            ranked = self.recommender.build_queue(
                deduped,
                comfort_candidates=comfort,
                rediscovery_candidates=rediscovery,
                recheck_candidate=recheck_meta,
                output_size=max(10, len(deduped) + (1 if recheck_meta is not None else 0)),
                target_pool_size=60,
                seed_artist=self._active_artist_mix_seed if is_artist_mix else "",
            )
            if self._active_wave_preset_key == "english_iconic_80s_plus":
                deduped = ranked
            else:
                deduped = ranked if ranked else deduped
        elif (
            hasattr(self, "taste_engine")
            and self.taste_engine is not None
            and not is_artist_mix
        ):
            deduped = self.taste_engine.weighted_order(deduped)

        self.queue_tracks = deduped
        self._current_index = -1
        self._active_wave_batch_id = str(batch_id or "")
        was_prewarm = self._wave_prewarming and not self._wave_awaiting_batch
        self._wave_prewarming = False
        if self.ym_service is not None and not self._offline_wave_active and self._is_network_online():
            if not was_prewarm:
                self.ym_service.send_rotor_feedback_async(
                    "radio_started",
                    batch_id=self._active_wave_batch_id,
                    station_id=self._active_wave_station_id,
                )
            self.ym_service.preload_covers(deduped, max_count=5)

        self.queue_updated.emit(list(self.queue_tracks), self._current_index)
        if was_prewarm:
            # Тихий прогрев при старте приложения: сразу скачиваем первые 3 трека БЕЗ автозапуска звука!
            self._wave_prewarmed = True
            if hasattr(self, "audio_cache") and self.audio_cache is not None:
                self.audio_cache.preload_first_n(self.queue_tracks, count=3)
            return
        if self._active_wave_preset_key == "english_iconic_80s_plus" and len(self.queue_tracks) < 10 and self._english_refill_attempts < 2:
            self._english_refill_attempts += 1
            self._maybe_prefetch_wave(force=True)
        if self._wave_awaiting_batch and self.queue_tracks:
            self._wave_awaiting_batch = False
            self._wave_prewarmed = False
            self.play_queue_index(0)

    def _on_ym_track_like_updated(self, track_id: str, liked: bool, ok: bool) -> None:
        if not track_id:
            return
        changed = False
        for tr in self.queue_tracks:
            if tr.id == track_id:
                target_val = liked if ok else (not liked)
                if tr.liked != target_val:
                    tr.liked = target_val
                    changed = True
        if changed:
            self.current_track_meta_changed.emit(self.current_track_meta())
            self.queue_updated.emit(list(self.queue_tracks), self._current_index)

    # ------------------------------------------------------------------
    # Legacy-методы локальных плейлистов и ymstream://
    # ------------------------------------------------------------------

    def current_tracks(self) -> List[str]:
        return self.store.get_tracks()

    def current_track_path(self) -> str:
        if self.queue_mode == "local":
            tracks = self.current_tracks()
            if 0 <= self._current_index < len(tracks):
                return tracks[self._current_index]
            return ""
        meta = self.current_track_meta()
        if meta is None:
            return ""
        return meta.local_path or meta.stream_entry or meta.id

    def current_track_title(self) -> str:
        if self.queue_mode in ("wave", "collection"):
            meta = self.current_track_meta()
            if meta is not None:
                return self._format_meta_title(meta)
        p = self.current_track_path()
        if not p:
            return "Трек не выбран"
        from yandex_music_importer import get_track_display_title

        return get_track_display_title(p)

    def current_track_meta(self) -> Optional[TrackMeta]:
        if 0 <= self._current_index < len(self.queue_tracks):
            return self.queue_tracks[self._current_index]
        return None

    def _prefetch_next_stream(self, cur_idx: int) -> None:
        tracks = self.current_tracks()
        if not tracks:
            return
        nxt = (cur_idx + 1) % len(tracks)
        if nxt == cur_idx:
            return
        raw_nxt = tracks[nxt]
        from yandex_music_importer import is_stream_entry, parse_stream_entry, resolve_audio_stream_url

        if is_stream_entry(raw_nxt):
            q = parse_stream_entry(raw_nxt).get("q") or ""
            if q:
                threading.Thread(target=resolve_audio_stream_url, args=(q,), daemon=True).start()

    def _on_stream_resolved(
        self,
        token: int,
        idx: int,
        title: str,
        total: int,
        stream_url: str,
        err: str,
    ) -> None:
        if token != self._resolve_token:
            return
        if not stream_url:
            meta = self.current_track_meta()
            if self._try_ytdlp_fallback(meta):
                return
            self._pause_play_telemetry()
            self._is_playing = False
            self._set_playback_status("error")
            self.state_changed.emit()
            self.stream_error.emit(err or f"Не удалось загрузить поток для «{title}».")
            return
        if self._player is not None:
            self._ensure_audible_start()
            self._player.setSource(QUrl(stream_url))
            self._player.play()
        self._is_playing = True
        self._resume_play_telemetry()
        self._set_playback_status("playing")
        self.track_changed.emit(title, idx, total)
        self.current_track_meta_changed.emit(self.current_track_meta())
        self.state_changed.emit()
        self._prefetch_next_stream(idx)

    def add_external_files(
        self,
        paths: List[str],
        playlist_name: Optional[str] = None,
        autoplay: bool = False,
    ) -> int:
        target = playlist_name or self.store.get_active_playlist() or "Избранное"
        added = self.store.add_files(target, paths)
        self._send_wave_skip_if_active()
        self._wave_gen_token += 1
        self._wave_fetching = False
        self._wave_awaiting_batch = False
        self._wave_reseed_keep_current = False
        self.queue_mode = "local"
        self._offline_wave_active = False
        self.wave_state_changed.emit(False)

        tracks = self.current_tracks()
        self.queue_tracks = self._build_local_queue_metas(tracks)
        if not (0 <= self._current_index < len(self.queue_tracks)):
            self._current_index = -1
        self.queue_updated.emit(list(self.queue_tracks), self._current_index)

        if autoplay and added and self.queue_tracks:
            self.play_index(0)
        return added

    def _stop_player_immediately(self, clear_source: bool = False) -> None:
        """Мгновенно (0 мс) обрывает старый звук (без дублирования stop() на активной деке)."""
        self._track_generation += 1
        self._deferred_play_timer.stop()
        self._deferred_eom_timer.stop()
        self._deferred_error_timer.stop()
        self._eom_advance_pending = False
        self._error_action_pending = False
        self._pending_error_action = ""
        self._pending_error_detail = ""
        self._cancel_crossfade_and_prebuffer(stop_standby=True)
        self._transport_fade_timer.stop()
        self._transport_fade_on_done = None
        self._is_fading_out = False
        self._target_playing_state = False
        self._transport_fade = 1.0
        self._apply_effective_volumes()
        self._is_playing = False
        self._position_ms = 0
        self._duration_ms = 0
        seen_ids: Set[int] = set()
        for pl in (self._deck_a, self._deck_b, self._player):
            if pl is None or id(pl) in seen_ids:
                continue
            seen_ids.add(id(pl))
            try:
                pl.stop()
                if clear_source and hasattr(pl, "source") and not pl.source().isEmpty():
                    pl.setSource(QUrl())
            except Exception:
                pass
        self.position_changed.emit(0, 0)

    def play_index(self, idx: int) -> Tuple[bool, str]:
        self._stop_player_immediately()
        self._send_wave_skip_if_active()
        self._wave_gen_token += 1
        self._wave_fetching = False
        self._wave_awaiting_batch = False
        self._wave_reseed_keep_current = False
        self.queue_mode = "local"
        self._offline_wave_active = False
        self.wave_state_changed.emit(False)

        tracks = self.current_tracks()
        self.queue_tracks = self._build_local_queue_metas(tracks)
        if not tracks:
            self._current_index = -1
            self.queue_updated.emit([], -1)
            self.current_track_meta_changed.emit(None)
            return False, "Текущий плейлист пуст."

        safe_idx = max(0, min(int(idx), len(tracks) - 1))
        raw_entry = tracks[safe_idx]
        self._resolve_token += 1
        cur_token = self._resolve_token
        cur_gen = self._track_generation

        from yandex_music_importer import is_stream_entry, parse_stream_entry, resolve_audio_stream_url

        if is_stream_entry(raw_entry):
            meta_dict = parse_stream_entry(raw_entry)
            title = meta_dict["title"]
            query = meta_dict["q"] or title
            self._current_index = safe_idx
            self._is_playing = True
            self._accumulated_play_sec = 0.0
            self._play_segment_started_at = time.monotonic()
            self._set_playback_status("loading")
            self.stream_resolving.emit(title)
            self.track_changed.emit(title, safe_idx, len(tracks))
            self.current_track_meta_changed.emit(self.current_track_meta())
            self.queue_updated.emit(list(self.queue_tracks), safe_idx)
            self.state_changed.emit()

            def _worker() -> None:
                try:
                    ok_s, s_url, s_err = resolve_audio_stream_url(query)
                except Exception as exc:
                    ok_s, s_url, s_err = False, "", str(exc)
                if cur_gen != self._track_generation:
                    return
                self._enqueue_thread_result(
                    "stream_resolved",
                    (
                        cur_token,
                        safe_idx,
                        title,
                        len(tracks),
                        s_url if ok_s else "",
                        s_err,
                    ),
                )

            threading.Thread(target=_worker, daemon=True).start()
            return True, f"Загружаю и воспроизвожу: {title}"

        track_path = Path(raw_entry)
        if not track_path.exists():
            self._is_playing = False
            self._set_playback_status("error")
            self.stream_error.emit(f"Файл не найден: {track_path.name}")
            return False, f"Файл не найден: {track_path.name}"

        self._current_index = safe_idx
        if self._player is not None:
            self._player.setSource(QUrl.fromLocalFile(str(track_path)))
            self._player.play()
        self._is_playing = True
        self._accumulated_play_sec = 0.0
        self._play_segment_started_at = time.monotonic()
        self._crossfade_started = False
        self._stats_last_pos_ms = 0
        self._stats_accum_ms = 0
        self._paused_by_lock = False
        try:
            self._last_track_start_volume = int(self.store.get_volume())
        except Exception:
            pass
        try:
            self.stats_store.record_listen(
                track_id=meta.id,
                title=meta.title,
                artist=meta.artist_str or ", ".join(meta.artists) or "Исполнитель",
                cover_url=meta.cover_url,
                seconds=0.0,
                is_new_play=True,
            )
        except Exception:
            pass
        self._set_playback_status("playing")
        self.track_changed.emit(track_path.stem, safe_idx, len(tracks))
        self.current_track_meta_changed.emit(self.current_track_meta())
        self.queue_updated.emit(list(self.queue_tracks), safe_idx)
        self.state_changed.emit()
        self._prefetch_next_stream(safe_idx)
        return True, f"Воспроизвожу: {track_path.stem}"

    # ------------------------------------------------------------------
    # Новые методы NoiraMusic: Моя волна, Коллекция, Лайки, Громкость
    # ------------------------------------------------------------------

    def warm_wave_cache(self, settings: Optional[WaveSettings] = None) -> bool:
        """Тихо подгружает первую партию «Моей волны» и скачивает первые 3 трека при запуске приложения."""
        if (
            self._shutting_down
            or self._is_playing
            or self._wave_fetching
            or self._wave_prewarmed
            or self.queue_tracks
        ):
            return False
        if self.ym_service is None or not self.ym_service.has_token():
            return False
        if settings is not None:
            eff_settings = settings.normalized()
        else:
            eff_settings = self.ym_service.token_store.get_wave_settings()

        self._wave_gen_token += 1
        self.queue_mode = "wave"
        self._active_wave_batch_id = ""
        self._active_wave_station_id = DEFAULT_STATION_ID
        self._wave_fetching = True
        self._wave_awaiting_batch = False
        self._wave_prewarming = True
        self._wave_prewarm_sig = eff_settings.to_dict() if hasattr(eff_settings, "to_dict") else None
        self.ym_service.start_wave_async(
            wave_settings=eff_settings,
            generation_id=self._wave_gen_token,
        )
        return True

    def start_offline_wave(
        self,
        *,
        keep_current: bool = False,
        preset_key: str = "",
    ) -> Tuple[bool, str]:
        """Запускает «Мою волну» (или выбранный пресет) строго по скачанным оффлайн-трекам."""
        if not keep_current:
            self._stop_player_immediately()
            self._send_wave_skip_if_active()
            self._wave_gen_token += 1
            self._resolve_token += 1
        self._wave_fetching = False
        self._wave_awaiting_batch = False
        self._wave_prewarming = False
        self._wave_prewarmed = False
        self._wave_reseed_keep_current = False

        if preset_key:
            self.set_wave_preset(preset_key, group_key="preset")
        eff_preset_key = self._active_wave_preset_key or "main"

        offline_metas: List[TrackMeta] = []
        if hasattr(self, "download_manager") and self.download_manager is not None:
            offline_metas = self.download_manager.get_all_offline_metas()

        if not offline_metas:
            self._offline_wave_active = False
            self.queue_mode = "local"
            self._is_playing = False
            self._set_playback_status("idle")
            self.wave_state_changed.emit(False)
            msg = "Нет подключения к интернету и нет скачанных треков."
            self.stream_error.emit(msg)
            return False, msg

        self._offline_wave_active = True
        self.queue_mode = "wave"
        self._active_artist_mix_seed = ""
        self._active_wave_batch_id = "offline"
        self._active_wave_station_id = "offline"

        offline_ids = {m.id for m in offline_metas if m.id}
        recheck_meta = self._maybe_pop_recheck_candidate(offline_ids=offline_ids)
        extra_keys: Optional[Set[str]] = None
        if keep_current and self.queue_tracks:
            extra_keys = self._extra_recent_keys_for_queue(keep_upto_idx=len(self.queue_tracks) - 1)
        out_size = min(10, max(5, len(offline_metas)))
        ranked = self.recommender.build_queue(
            offline_metas,
            recheck_candidate=recheck_meta,
            output_size=out_size,
            target_pool_size=max(out_size, 60),
            extra_recent_keys=extra_keys,
            offline_mode=True,
        )
        if not ranked:
            self._offline_wave_active = False
            self.queue_mode = "local"
            self._is_playing = False
            self._set_playback_status("idle")
            self.wave_state_changed.emit(False)
            msg = (
                "Нет подходящих скачанных треков для выбранной волны."
                if eff_preset_key == "english_iconic_80s_plus"
                else "Нет подключения к интернету и нет подходящих скачанных треков."
            )
            self.stream_error.emit(msg)
            return False, msg

        self.wave_state_changed.emit(True)
        if keep_current and self.queue_tracks:
            prev_len = len(self.queue_tracks)
            self.queue_tracks.extend(ranked)
            self.queue_updated.emit(list(self.queue_tracks), self._current_index)
            return self.play_queue_index(prev_len)

        self.queue_tracks = ranked
        self._current_index = -1
        self.queue_updated.emit(list(self.queue_tracks), 0)
        return self.play_queue_index(0)

    def start_wave(self, settings: Optional[WaveSettings] = None) -> Tuple[bool, str]:
        if not self._is_network_online():
            return self.start_offline_wave(preset_key=self._active_wave_preset_key or "main")

        self._offline_wave_active = False
        if self.ym_service is not None and self.ym_service.has_token():
            if settings is not None:
                cand_settings = settings.normalized()
            else:
                cand_settings = self.ym_service.token_store.get_wave_settings()
            cand_sig = cand_settings.to_dict() if hasattr(cand_settings, "to_dict") else None
            # Мгновенный старт (0 мс) из уже прогретого при входе кэша первых 3 треков!
            if (
                self._wave_prewarmed
                and self.queue_tracks
                and self._current_index < 0
                and self.queue_mode == "wave"
                and (settings is None or self._wave_prewarm_sig == cand_sig)
            ):
                self._wave_prewarmed = False
                self._wave_prewarming = False
                if self._active_wave_batch_id:
                    self.ym_service.send_rotor_feedback_async(
                        "radio_started",
                        batch_id=self._active_wave_batch_id,
                        station_id=self._active_wave_station_id,
                    )
                return self.play_queue_index(0)

        self._stop_player_immediately()
        self._send_wave_skip_if_active()
        self._wave_gen_token += 1
        self._resolve_token += 1
        self._wave_fetching = False
        self._wave_awaiting_batch = False
        self._wave_prewarming = False
        self._wave_prewarmed = False
        self._wave_reseed_keep_current = False

        self.queue_mode = "wave"
        self._set_playback_status("loading")
        self.wave_state_changed.emit(True)

        if self.ym_service is None or not self.ym_service.has_token():
            self.queue_mode = "local"
            self._is_playing = False
            self._set_playback_status("idle")
            self.wave_state_changed.emit(False)
            msg = "Подключите OAuth-токен Яндекс.Музыки в разделе «Настройки»."
            self.auth_required_for_wave.emit(msg)
            return False, msg

        if settings is not None:
            eff_settings = settings.normalized()
            self.ym_service.token_store.set_wave_settings(eff_settings)
        else:
            eff_settings = self.ym_service.token_store.get_wave_settings()

        self.queue_tracks = []
        self._current_index = -1
        self._active_artist_mix_seed = ""
        self._active_wave_batch_id = ""
        self._active_wave_station_id = DEFAULT_STATION_ID
        self._wave_fetching = True
        self._wave_awaiting_batch = True
        self.queue_updated.emit([], -1)
        self.current_track_meta_changed.emit(None)

        self.ym_service.start_wave_async(
            wave_settings=eff_settings,
            generation_id=self._wave_gen_token,
        )
        return True, "Запускаю «Мою волну»..."

    def start_english_hits_wave(self) -> Tuple[bool, str]:
        """Запускает постоянную волну «Английские хиты 80+» (строго EN, 1980+)."""
        self._stop_player_immediately()
        self._send_wave_skip_if_active()
        self._wave_gen_token += 1
        self._resolve_token += 1
        self._wave_fetching = False
        self._wave_awaiting_batch = False
        self._wave_prewarming = False
        self._wave_prewarmed = False
        self._wave_reseed_keep_current = False
        self._english_refill_attempts = 0
        self._active_artist_mix_seed = ""
        self.set_wave_preset("english_iconic_80s_plus", group_key="preset")

        if not self._is_network_online():
            return self.start_offline_wave(preset_key="english_iconic_80s_plus")

        self._offline_wave_active = False
        self.queue_mode = "wave"
        self.queue_tracks = []
        self._current_index = -1
        self._active_wave_batch_id = "english_iconic_80s_plus"
        self._active_wave_station_id = "english_iconic_80s_plus"
        self._set_playback_status("loading")
        self.wave_state_changed.emit(True)
        self.queue_updated.emit([], -1)
        self.current_track_meta_changed.emit(None)

        if self.ym_service is None or not self.ym_service.has_token():
            # Офлайн фолбэк: локальные liked англоязычные треки из SQLite (если есть)
            local_liked = []
            if hasattr(self, "taste_engine") and self.taste_engine is not None:
                for row in self.taste_engine.get_liked_tracks(limit=30):
                    if is_strictly_english_track(row, min_year=1980):
                        m = self._row_to_yandex_meta(row)
                        if m is not None:
                            local_liked.append(m)
            if not local_liked:
                self.queue_mode = "local"
                self._is_playing = False
                self._set_playback_status("idle")
                self.wave_state_changed.emit(False)
                msg = "Подключите OAuth-токен Яндекс.Музыки в разделе «Настройки»."
                self.auth_required_for_wave.emit(msg)
                return False, msg
            self.queue_tracks = self.recommender.build_queue(local_liked, output_size=10)
            if self.queue_tracks:
                self.queue_updated.emit(list(self.queue_tracks), 0)
                return self.play_queue_index(0)
            return False, "Нет доступных англоязычных треков."

        self._wave_fetching = True
        self._wave_awaiting_batch = True
        if hasattr(self.ym_service, "fetch_english_hits_async"):
            self.ym_service.fetch_english_hits_async(generation_id=self._wave_gen_token, append=False)
        else:
            self.ym_service.start_wave_async(
                wave_settings=WaveSettings(language="not-russian"),
                generation_id=self._wave_gen_token,
            )
        return True, "Подбираю «Английские хиты 80+»..."

    def start_track_radio_continuation(self, seed_meta: Optional[TrackMeta]) -> Tuple[bool, str]:
        """Умное автопродолжение после одиночного трека из Поиска/Трендов через MusicRecommender."""
        if seed_meta is None or self.ym_service is None or not self.ym_service.has_token():
            return False, "Автопродолжение недоступно."
        base_id = str(getattr(seed_meta, "id", "") or "").split(":", 1)[0].strip()
        station_id = f"track:{base_id}" if (base_id and base_id.isdigit()) else DEFAULT_STATION_ID
        self._wave_gen_token += 1
        self._wave_fetching = True
        self._wave_awaiting_batch = True
        self._wave_reseed_keep_current = True
        self._active_artist_mix_seed = ""
        self._active_wave_station_id = station_id
        self.queue_mode = "wave"
        self.set_wave_preset("main", group_key="wave")
        self.recommender.steering.trigger_deep_dive(seed_meta, count=5)
        self.wave_state_changed.emit(True)
        self._set_playback_status("loading")
        if hasattr(self.ym_service, "fetch_station_tracks_async"):
            self.ym_service.fetch_station_tracks_async(
                station_id,
                generation_id=self._wave_gen_token,
                append=False,
            )
        else:
            self.ym_service.start_wave_async(generation_id=self._wave_gen_token)
        return True, "Подбираю похожие треки..."

    def start_artist_mix(self, artist_name: str) -> Tuple[bool, str]:
        """Мгновенно сбрасывает очередь и запускает настоящий микс «В стиле артиста» (~33% артист / ~67% похожие)."""
        clean = (artist_name or "").strip()
        if not clean:
            return False, "Не указан исполнитель."
        self._stop_player_immediately()
        self._send_wave_skip_if_active()
        self._wave_gen_token += 1
        self._resolve_token += 1
        gen_id = self._wave_gen_token
        self._wave_fetching = True
        self._wave_awaiting_batch = True
        self._wave_prewarming = False
        self._wave_prewarmed = False
        self._wave_reseed_keep_current = False

        self._offline_wave_active = False
        self.queue_mode = "wave"
        self.queue_tracks = []
        self._current_index = -1
        self._active_artist_mix_seed = clean
        self.set_wave_preset("artist", group_key="artist")
        self._active_wave_batch_id = f"artist_mix:{clean.lower()}"
        self._active_wave_station_id = f"artist:{clean.lower()}"
        self._set_playback_status("loading")
        self.wave_state_changed.emit(True)
        self.queue_updated.emit([], -1)
        self.current_track_meta_changed.emit(None)

        ym_ref = self.ym_service

        def _worker() -> None:
            err = ""
            tracks: List[TrackMeta] = []
            bid = f"artist_mix:{clean.lower()}"
            try:
                from artist_mix_builder import build_artist_mix
                tracks, bid = build_artist_mix(clean, ym_service=ym_ref, max_tracks=24)
                if not tracks:
                    err = f"Не удалось подобрать треки в стиле {clean}."
            except Exception as exc:
                err = f"Ошибка микса: {exc}"
            if gen_id != self._wave_gen_token:
                return
            self._enqueue_thread_result("artist_mix_ready", (tracks, bid, err, gen_id))

        threading.Thread(target=_worker, daemon=True, name=f"noira-artist-mix-{clean[:12]}").start()
        return True, f"Подбираю микс в стиле {clean}..."

    def update_wave_settings(self, settings: WaveSettings) -> None:
        norm = settings.normalized() if isinstance(settings, WaveSettings) else WaveSettings()
        if self.ym_service is None:
            return
        self.ym_service.token_store.set_wave_settings(norm)
        self.ym_service.update_wave_settings_async(norm)

        if self.queue_mode == "wave":
            self._wave_gen_token += 1
            if 0 <= self._current_index < len(self.queue_tracks):
                self.queue_tracks = self.queue_tracks[: self._current_index + 1]
                self._wave_reseed_keep_current = True
                self._wave_awaiting_batch = not self._is_playing
            else:
                self.queue_tracks = []
                self._current_index = -1
                self._wave_reseed_keep_current = False
                self._wave_awaiting_batch = True
                self._set_playback_status("loading")

            self.queue_updated.emit(list(self.queue_tracks), self._current_index)
            self._wave_fetching = True
            self.ym_service.start_wave_async(
                wave_settings=norm,
                generation_id=self._wave_gen_token,
            )

    def play_yandex_queue(
        self,
        tracks: List[TrackMeta],
        start_index: int = 0,
    ) -> Tuple[bool, str]:
        if not tracks:
            return False, "Список треков пуст."

        self._send_wave_skip_if_active()
        self._wave_gen_token += 1
        self._wave_fetching = False
        self._wave_awaiting_batch = False
        self._wave_reseed_keep_current = False

        self._offline_wave_active = False
        self.queue_mode = "collection"
        self.wave_state_changed.emit(False)
        self.queue_tracks = list(tracks)
        safe_idx = max(0, min(int(start_index), len(self.queue_tracks) - 1))
        self.queue_updated.emit(list(self.queue_tracks), safe_idx)
        if self.ym_service is not None:
            self.ym_service.preload_covers(
                self.queue_tracks[safe_idx : safe_idx + 5],
                max_count=5,
            )
        if hasattr(self, "taste_engine") and self.taste_engine is not None:
            self.taste_engine.record_manual_play(self.queue_tracks[safe_idx])
        return self.play_queue_index(safe_idx)

    def play_queue_index(self, idx: int) -> Tuple[bool, str]:
        now = time.monotonic()
        is_rapid_skip = (now - self._last_skip_ts) < 0.18
        self._last_skip_ts = now

        self._stop_player_immediately(clear_source=False)
        if not self.queue_tracks:
            return False, "Очередь воспроизведения пуста."

        safe_idx = max(0, min(int(idx), len(self.queue_tracks) - 1))
        meta = self.queue_tracks[safe_idx]

        if self._active_wave_track_id:
            self._send_wave_skip_if_active()

        self._retried_track_ids.discard(meta.id)
        self._current_index = safe_idx
        self._resolve_token += 1
        cur_token = self._resolve_token
        title = self._format_meta_title(meta)

        # Защита от FFmpeg/сетевого шторма при быстром прокликивании (< 180мс):
        # UI обновляется мгновенно (0 мс), а тяжёлый setSource()/сеть стартует после паузы 80 мс.
        if is_rapid_skip and not os.environ.get("PYTEST_CURRENT_TEST"):
            self._deferred_play_idx = safe_idx
            self._deferred_play_token = cur_token
            self._set_playback_status("loading")
            self.stream_resolving.emit(title)
            self.track_changed.emit(title, safe_idx, len(self.queue_tracks))
            self.current_track_meta_changed.emit(meta)
            self.queue_updated.emit(list(self.queue_tracks), safe_idx)
            self.state_changed.emit()
            self._deferred_play_timer.start()
            return True, f"Переключаю на: {title}"

        return self._commit_play_queue_index(safe_idx, cur_token)

    def _execute_deferred_play(self) -> None:
        if self._shutting_down:
            return
        if self._deferred_play_token != self._resolve_token:
            return
        if 0 <= self._deferred_play_idx < len(self.queue_tracks):
            self._commit_play_queue_index(self._deferred_play_idx, self._deferred_play_token)

    def _commit_play_queue_index(self, safe_idx: int, cur_token: int) -> Tuple[bool, str]:
        self._error_action_pending = False
        self._eom_advance_pending = False
        self._error_burst_until = 0.0
        if not self.queue_tracks or safe_idx < 0 or safe_idx >= len(self.queue_tracks):
            return False, "Очередь воспроизведения пуста."
        meta = self.queue_tracks[safe_idx]
        cur_gen = self._track_generation
        title = self._format_meta_title(meta)

        # 0. Local-First: если трек скачан в постоянную оффлайн-библиотеку —
        # играем напрямую с диска БЕЗ любых обращений к API/потоку/кэшу.
        if hasattr(self, "download_manager") and self.download_manager is not None:
            local_offline = self.download_manager.get_local_audio_path(meta.id)
            if local_offline is not None:
                if self._player is not None:
                    self._ensure_audible_start()
                    self._player.setSource(QUrl.fromLocalFile(str(local_offline)))
                    self._player.play()
                self._is_playing = True
                self._start_play_telemetry(meta)
                self._set_playback_status("playing")
                self.track_changed.emit(title, safe_idx, len(self.queue_tracks))
                self.current_track_meta_changed.emit(meta)
                self.queue_updated.emit(list(self.queue_tracks), safe_idx)
                self.state_changed.emit()
                if self._is_network_online() and not self._offline_wave_active:
                    self._refresh_audio_cache_window()
                return True, f"Воспроизвожу (оффлайн): {title}"

        if meta.source_type == "local":
            track_path = Path(meta.local_path)
            if not track_path.exists():
                self._is_playing = False
                self._set_playback_status("error")
                self.stream_error.emit(f"Файл не найден: {track_path.name}")
                return False, f"Файл не найден: {track_path.name}"
            if self._player is not None:
                self._ensure_audible_start()
                self._player.setSource(QUrl.fromLocalFile(str(track_path)))
                self._player.play()
            self._is_playing = True
            self._start_play_telemetry(meta)
            self._set_playback_status("playing")
            self.track_changed.emit(title, safe_idx, len(self.queue_tracks))
            self.current_track_meta_changed.emit(meta)
            self.queue_updated.emit(list(self.queue_tracks), safe_idx)
            self.state_changed.emit()
            self._refresh_audio_cache_window()
            return True, f"Воспроизвожу: {title}"

        # Мгновенный старт из Sliding-Window кэша (0 мс задержки, без обращения к сети)
        cached_local = self.audio_cache.get_cached_path(meta.id) if hasattr(self, "audio_cache") else None
        if cached_local and Path(cached_local).exists():
            if self._player is not None:
                self._ensure_audible_start()
                self._player.setSource(QUrl.fromLocalFile(cached_local))
                self._player.play()
            self._is_playing = True
            self._start_play_telemetry(meta)
            self._set_playback_status("playing")
            self.track_changed.emit(title, safe_idx, len(self.queue_tracks))
            self.current_track_meta_changed.emit(meta)
            self.queue_updated.emit(list(self.queue_tracks), safe_idx)
            self.state_changed.emit()
            self._refresh_audio_cache_window()
            return True, f"Воспроизвожу (кэш): {title}"

        self._refresh_audio_cache_window()

        if meta.source_type == "deezer" and getattr(meta, "stream_entry", ""):
            if self._player is not None:
                self._ensure_audible_start()
                self._player.setSource(QUrl(str(meta.stream_entry)))
                self._player.play()
            self._is_playing = True
            self._start_play_telemetry(meta)
            self._set_playback_status("playing")
            self.track_changed.emit(title, safe_idx, len(self.queue_tracks))
            self.current_track_meta_changed.emit(meta)
            self.queue_updated.emit(list(self.queue_tracks), safe_idx)
            self.state_changed.emit()
            return True, f"Воспроизвожу: {title}"

        if meta.source_type == "ymstream":
            from yandex_music_importer import parse_stream_entry, resolve_audio_stream_url

            parsed = parse_stream_entry(meta.stream_entry)
            query = parsed["q"] or title
            self._is_playing = True
            self._start_play_telemetry(meta)
            self._set_playback_status("loading")
            self.stream_resolving.emit(title)
            self.track_changed.emit(title, safe_idx, len(self.queue_tracks))
            self.current_track_meta_changed.emit(meta)
            self.queue_updated.emit(list(self.queue_tracks), safe_idx)
            self.state_changed.emit()

            def _worker() -> None:
                try:
                    ok_s, s_url, s_err = resolve_audio_stream_url(query)
                except Exception as exc:
                    ok_s, s_url, s_err = False, "", str(exc)
                if cur_gen != self._track_generation:
                    return
                self._enqueue_thread_result(
                    "stream_resolved",
                    (
                        cur_token,
                        safe_idx,
                        title,
                        len(self.queue_tracks),
                        s_url if ok_s else "",
                        s_err,
                    ),
                )

            threading.Thread(target=_worker, daemon=True).start()
            return True, f"Загружаю и воспроизвожу: {title}"

        if meta.source_type in ("soundcloud", "youtube", "web"):
            from music_search_service import resolve_ytdlp_stream_url

            target = str(meta.stream_entry or "").strip() or title
            self._is_playing = True
            self._start_play_telemetry(meta)
            self._set_playback_status("loading")
            self.stream_resolving.emit(title)
            self.track_changed.emit(title, safe_idx, len(self.queue_tracks))
            self.current_track_meta_changed.emit(meta)
            self.queue_updated.emit(list(self.queue_tracks), safe_idx)
            self.state_changed.emit()

            def _yt_worker() -> None:
                try:
                    ok_s, s_url, s_err = resolve_ytdlp_stream_url(target)
                except Exception as exc:
                    ok_s, s_url, s_err = False, "", str(exc)
                if cur_gen != self._track_generation:
                    return
                self._enqueue_thread_result(
                    "stream_resolved",
                    (
                        cur_token,
                        safe_idx,
                        title,
                        len(self.queue_tracks),
                        s_url if ok_s else "",
                        s_err,
                    ),
                )

            threading.Thread(target=_yt_worker, daemon=True).start()
            return True, f"Загружаю и воспроизвожу: {title}"

        # Источник "yandex"
        if self.ym_service is None:
            self._is_playing = False
            self._set_playback_status("error")
            err = "Сервис Яндекс.Музыки не инициализирован."
            self.stream_error.emit(err)
            return False, err

        self._pending_ym_track_id = meta.id
        self._is_playing = False
        self._set_playback_status("loading")
        self.stream_resolving.emit(title)
        self.track_changed.emit(title, safe_idx, len(self.queue_tracks))
        self.current_track_meta_changed.emit(meta)
        self.queue_updated.emit(list(self.queue_tracks), safe_idx)
        self.state_changed.emit()

        self.ym_service.resolve_stream_url_async(cur_token, meta.id)
        return True, f"Загружаю и воспроизвожу: {title}"

    # ------------------------------------------------------------------
    # Управление воспроизведением (единое для всех режимов)
    # ------------------------------------------------------------------

    def toggle_play_pause(self) -> Tuple[bool, str]:
        if self.queue_mode in ("wave", "collection"):
            if not self.queue_tracks:
                if self.queue_mode == "wave":
                    return self.start_wave()
                return False, "Очередь воспроизведения пуста."
            if self._current_index < 0 or self._current_index >= len(self.queue_tracks):
                return self.play_queue_index(0)
            if self._is_playing:
                return self.pause()
            return self.resume()

        tracks = self.current_tracks()
        if not tracks:
            return False, "Добавьте треки в плейлист, чтобы начать воспроизведение."
        if self._current_index < 0 or self._current_index >= len(tracks):
            return self.play_index(0)
        if self._is_playing:
            return self.pause()
        return self.resume()

    def pause(self, reason: str = "manual") -> Tuple[bool, str]:
        self._pause_play_telemetry()
        self._paused_by_lock = (str(reason or "").strip().lower() == "lock")
        self._target_playing_state = False
        self._is_playing = False
        self._is_fading_out = not bool(os.environ.get("PYTEST_CURRENT_TEST"))
        if self.playback_status != "error":
            self._set_playback_status("paused")
        self.state_changed.emit()

        def _do_hw_pause() -> None:
            self._is_fading_out = False
            if self._target_playing_state or self._is_playing:
                return
            if self._crossfade_active:
                self._crossfade_paused_elapsed_ms = (time.monotonic() - self._crossfade_started_ts) * 1000.0
                self._crossfade_timer.stop()
                for pl in (self._deck_a, self._deck_b):
                    if pl is not None:
                        try:
                            pl.pause()
                        except Exception:
                            pass
            elif self._player is not None:
                self._player.pause()

        if os.environ.get("PYTEST_CURRENT_TEST"):
            self._is_fading_out = False
            _do_hw_pause()
        else:
            self._start_transport_fade(0.0, 230, on_done=_do_hw_pause)
        return True, "NoiraMusic поставлен на паузу."

    def resume(self) -> Tuple[bool, str]:
        was_fading_out = bool(getattr(self, "_is_fading_out", False))
        self._paused_by_lock = False
        self._is_fading_out = False
        self._target_playing_state = True
        self._transport_fade_on_done = None
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            if not was_fading_out:
                self._transport_fade = 0.0
            self._apply_effective_volumes()
            self._start_transport_fade(1.0, 240)
        else:
            self._transport_fade = 1.0
            self._apply_effective_volumes()
        if self.queue_mode in ("wave", "collection"):
            if not self.queue_tracks:
                if self.queue_mode == "wave":
                    return self.start_wave()
                return False, "Очередь воспроизведения пуста."
            if self._current_index < 0 or self._current_index >= len(self.queue_tracks):
                return self.play_queue_index(0)
            if self._crossfade_active:
                for pl in (self._deck_a, self._deck_b):
                    if pl is not None and pl.source().isValid():
                        try:
                            pl.play()
                        except Exception:
                            pass
                self._crossfade_started_ts = time.monotonic() - (self._crossfade_paused_elapsed_ms / 1000.0)
                self._crossfade_timer.start()
            elif self._player is not None:
                if not self._player.source().isValid():
                    return self.play_queue_index(self._current_index)
                self._player.play()
            self._resume_play_telemetry()
            self._is_playing = True
            self._set_playback_status("playing")
            self.state_changed.emit()
            return True, f"Продолжаю: {self.current_track_title()}"

        if self._current_index < 0:
            return self.play_index(0)
        if self._crossfade_active:
            for pl in (self._deck_a, self._deck_b):
                if pl is not None and pl.source().isValid():
                    try:
                        pl.play()
                    except Exception:
                        pass
            self._crossfade_started_ts = time.monotonic() - (self._crossfade_paused_elapsed_ms / 1000.0)
            self._crossfade_timer.start()
        elif self._player is not None:
            if not self._player.source().isValid():
                return self.play_index(self._current_index)
            self._player.play()
        self._resume_play_telemetry()
        self._is_playing = True
        self._set_playback_status("playing")
        self.state_changed.emit()
        return True, f"Продолжаю: {self.current_track_title()}"

    def next_track(self, auto_advance: bool = False) -> Tuple[bool, str]:
        self._stop_player_immediately()
        if self.queue_mode in ("wave", "collection"):
            if not self.queue_tracks:
                if self.queue_mode == "wave" and self._wave_fetching:
                    self._wave_awaiting_batch = True
                    self._set_playback_status("loading")
                    return True, "Загружаю «Мою волну»..."
                return False, "Очередь воспроизведения пуста."

            prev_meta = self.current_track_meta()
            dur_sec = float(self._duration_ms) / 1000.0 if self._duration_ms > 0 else 0.0
            played = self._flush_played_seconds()
            skip_already = bool(getattr(self, "_skip_outcome_already_recorded", False))
            self._skip_outcome_already_recorded = False
            steering_ev = ""
            if prev_meta is not None and not skip_already and hasattr(self, "taste_engine") and self.taste_engine is not None:
                outcome = self.taste_engine.record_playback_outcome(
                    prev_meta,
                    played_seconds=played,
                    duration_seconds=dur_sec,
                    auto_advance=auto_advance,
                    paused_by_lock=self._paused_by_lock,
                    prev_artist=self._prev_artist_for_transition,
                    is_recheck=_is_recheck_meta(prev_meta),
                )
                if hasattr(self, "recommender") and self.recommender is not None:
                    steering_ev = self.recommender.record_outcome(prev_meta, outcome)
                if outcome != "protected":
                    self._prev_artist_for_transition = (
                        prev_meta.artist_str or (prev_meta.artists[0] if getattr(prev_meta, "artists", None) else "")
                    )
            if steering_ev == "vibe_shift" and self.queue_mode == "wave":
                self.rebuild_queue_tail(reason="vibe_shift")
            if self.queue_mode == "wave" and self._active_wave_track_id:
                fb_type = "track_finished" if auto_advance else "skip"
                if self.ym_service is not None and not self._offline_wave_active and self._is_network_online():
                    self.ym_service.send_rotor_feedback_async(
                        fb_type,
                        track_id=self._active_wave_track_id,
                        total_played_seconds=played,
                        batch_id=self._active_wave_batch_id,
                        station_id=self._active_wave_station_id,
                    )
                self._active_wave_track_id = ""

            repeat = self.store.get_repeat_mode()
            if auto_advance and repeat == "one" and 0 <= self._current_index < len(self.queue_tracks):
                return self.play_queue_index(self._current_index)

            if self.queue_mode == "collection" and self.store.get_shuffle() and len(self.queue_tracks) > 1:
                choices = [i for i in range(len(self.queue_tracks)) if i != self._current_index]
                return self.play_queue_index(random.choice(choices))

            nxt = self._current_index + 1
            if nxt >= len(self.queue_tracks):
                if self.queue_mode == "wave":
                    if self._offline_wave_active or not self._is_network_online():
                        return self.start_offline_wave(
                            keep_current=True,
                            preset_key=self._active_wave_preset_key or "main",
                        )
                    self._wave_awaiting_batch = True
                    self._is_playing = False
                    self._set_playback_status("loading")
                    self._maybe_prefetch_wave(force=True)
                    return True, "Загружаю следующие треки «Моей волны»..."
                # Умное автопродолжение после одиночного трека из Поиска/Трендов через MusicRecommender
                if (
                    auto_advance
                    and repeat == "off"
                    and len(self.queue_tracks) == 1
                    and prev_meta is not None
                    and self.ym_service is not None
                    and self.ym_service.has_token()
                ):
                    return self.start_track_radio_continuation(prev_meta)
                if auto_advance and repeat == "off":
                    self.pause()
                    return True, "Плейлист завершён."
                nxt = 0
            return self.play_queue_index(nxt)

        # Режим "local" — тоже записываем сигналы в MusicTasteEngine
        tracks = self.current_tracks()
        if not tracks:
            return False, "Плейлист пуст."
        prev_local_meta = self.current_track_meta()
        dur_sec_l = float(self._duration_ms) / 1000.0 if self._duration_ms > 0 else 0.0
        played_l = self._flush_played_seconds()
        skip_already_l = bool(getattr(self, "_skip_outcome_already_recorded", False))
        self._skip_outcome_already_recorded = False
        if prev_local_meta is not None and not skip_already_l and hasattr(self, "taste_engine") and self.taste_engine is not None:
            outcome_l = self.taste_engine.record_playback_outcome(
                prev_local_meta,
                played_seconds=played_l,
                duration_seconds=dur_sec_l,
                auto_advance=auto_advance,
                paused_by_lock=self._paused_by_lock,
                prev_artist=self._prev_artist_for_transition,
                is_recheck=_is_recheck_meta(prev_local_meta),
            )
            if hasattr(self, "recommender") and self.recommender is not None:
                self.recommender.record_outcome(prev_local_meta, outcome_l)
            if outcome_l != "protected":
                self._prev_artist_for_transition = (
                    prev_local_meta.artist_str or (prev_local_meta.artists[0] if getattr(prev_local_meta, "artists", None) else "")
                )
        repeat = self.store.get_repeat_mode()
        if auto_advance and repeat == "one" and 0 <= self._current_index < len(tracks):
            return self.play_index(self._current_index)
        if self.store.get_shuffle() and len(tracks) > 1:
            choices = [i for i in range(len(tracks)) if i != self._current_index]
            return self.play_index(random.choice(choices))
        nxt = self._current_index + 1
        if nxt >= len(tracks):
            if auto_advance and repeat == "off":
                self.pause()
                return True, "Плейлист завершён."
            nxt = 0
        return self.play_index(nxt)

    def prev_track(self) -> Tuple[bool, str]:
        if self.queue_mode in ("wave", "collection"):
            if not self.queue_tracks:
                return False, "Очередь воспроизведения пуста."
            if self._position_ms > 4000:
                self.seek_ms(0)
                return True, f"Сначала: {self.current_track_title()}"
            if self.queue_mode == "wave":
                prv = max(0, self._current_index - 1)
            else:
                prv = (self._current_index - 1) % len(self.queue_tracks)
            return self.play_queue_index(prv)

        tracks = self.current_tracks()
        if not tracks:
            return False, "Плейлист пуст."
        if self._position_ms > 4000 and self._player is not None:
            self._player.setPosition(0)
            return True, f"Сначала: {self.current_track_title()}"
        prv = (self._current_index - 1) % len(tracks)
        return self.play_index(prv)

    def seek_ms(self, pos_ms: int) -> None:
        clamped = max(0, int(pos_ms))
        delta_back_ms = self._position_ms - clamped
        if delta_back_ms > 15000 and self._seek_repeat_awarded_gen != self._track_generation:
            meta = self.current_track_meta()
            if meta is not None:
                self._seek_repeat_awarded_gen = self._track_generation
                if hasattr(self, "taste_engine") and self.taste_engine is not None:
                    try:
                        self.taste_engine.record_signal(
                            meta,
                            +1.8,
                            label="repeat",
                            prev_artist=self._prev_artist_for_transition,
                            is_recheck=_is_recheck_meta(meta),
                        )
                    except Exception:
                        pass
                if hasattr(self, "recommender") and self.recommender is not None:
                    self.recommender.steering.trigger_deep_dive(meta, count=5)
        self._position_ms = clamped
        if self._player is not None:
            self._player.setPosition(clamped)
        self.position_changed.emit(self._position_ms, self._duration_ms)

    # ------------------------------------------------------------------
    # Лайки, дизлайки, текст песни, громкость и mute
    # ------------------------------------------------------------------

    def like_track_meta(self, meta: Optional[TrackMeta], liked: bool = True) -> Tuple[bool, str]:
        """Единая точка лайка трека из любого списка (Поиск, Коллекция, Артист, Плеер) с авто-загрузкой."""
        if meta is None:
            return False, "Трек не выбран."
        new_liked = bool(liked)
        meta.liked = new_liked
        for tr in self.queue_tracks:
            if tr.id == meta.id:
                tr.liked = new_liked
        if hasattr(self, "taste_engine") and self.taste_engine is not None:
            self.taste_engine.record_like(
                meta,
                liked=new_liked,
                prev_artist=self._prev_artist_for_transition,
                is_recheck=_is_recheck_meta(meta),
            )
        if new_liked:
            if hasattr(self, "recommender") and self.recommender is not None:
                self.recommender.steering.trigger_deep_dive(meta, count=5)
        if hasattr(self, "download_manager") and self.download_manager is not None:
                self.download_manager.enqueue_track(meta, source_type="auto_like")
        if (
            meta.source_type == "yandex"
            and self.ym_service is not None
            and self.ym_service.has_token()
            and self._is_network_online()
        ):
            self.ym_service.toggle_like_async(meta.id, new_liked)
            if self.queue_mode == "wave" and new_liked and not self._offline_wave_active:
                self.ym_service.send_rotor_feedback_async(
                    "like",
                    track_id=meta.id,
                    batch_id=meta.batch_id or self._active_wave_batch_id,
                    station_id=meta.station_id or self._active_wave_station_id,
                )
        cur = self.current_track_meta()
        if cur is not None and cur.id == meta.id:
            self.current_track_meta_changed.emit(cur)
        self.queue_updated.emit(list(self.queue_tracks), self._current_index)
        msg = (
            f"Трек «{meta.title}» добавлен в «Мне нравится»."
            if new_liked
            else f"Трек «{meta.title}» убран из «Мне нравится»."
        )
        return True, msg

    def toggle_like_current_track(self) -> Tuple[bool, str]:
        meta = self.current_track_meta()
        if meta is None or meta.source_type != "yandex":
            return False, "Лайки доступны только для треков Яндекс.Музыки."
        is_offline = not self._is_network_online()
        has_token = self.ym_service is not None and self.ym_service.has_token()
        if not has_token and not is_offline:
            return False, "Подключите аккаунт Яндекс.Музыки в разделе «Настройки»."
        return self.like_track_meta(meta, liked=not bool(meta.liked))

    def like_current_track(self) -> Tuple[bool, str]:
        meta = self.current_track_meta()
        if meta is None or meta.source_type != "yandex":
            return False, "Лайки доступны только для треков Яндекс.Музыки."
        is_offline = not self._is_network_online()
        has_token = self.ym_service is not None and self.ym_service.has_token()
        if not has_token and not is_offline:
            return False, "Подключите аккаунт Яндекс.Музыки в разделе «Настройки»."
        ok, _msg = self.like_track_meta(meta, liked=True)
        return ok, f"Поставлен лайк треку «{meta.title}»."

    def dislike_and_skip_current_track(self) -> Tuple[bool, str]:
        meta = self.current_track_meta()
        if meta is None:
            return False, "Сейчас ничего не воспроизводится."

        if self.queue_mode == "wave":
            played = self._flush_played_seconds()
            steering_ev = ""
            if hasattr(self, "taste_engine") and self.taste_engine is not None:
                self.taste_engine.record_dislike(
                    meta,
                    prev_artist=self._prev_artist_for_transition,
                    is_recheck=_is_recheck_meta(meta),
                )
            if hasattr(self, "recommender") and self.recommender is not None:
                steering_ev = self.recommender.record_outcome(meta, "dislike")
            self._prev_artist_for_transition = (
                meta.artist_str or (meta.artists[0] if getattr(meta, "artists", None) else "")
            )
            self._skip_outcome_already_recorded = True
            tid = self._active_wave_track_id or meta.id
            bid = self._active_wave_batch_id or meta.batch_id
            sid = self._active_wave_station_id or meta.station_id or DEFAULT_STATION_ID
            if self.ym_service is not None and not self._offline_wave_active and self._is_network_online():
                self.ym_service.send_rotor_feedback_async(
                    "dislike",
                    track_id=tid,
                    total_played_seconds=played,
                    batch_id=bid,
                    station_id=sid,
                )
            self._active_wave_track_id = ""
            if steering_ev == "vibe_shift":
                self.rebuild_queue_tail(reason="vibe_shift")
            try:
                ok, msg = self.next_track(auto_advance=False)
            finally:
                self._skip_outcome_already_recorded = False
            return ok, f"Дизлайк отправлен. {msg}"

        # Вне волны тоже записываем дизлайк в единый профиль MusicTasteEngine (без Rotor feedback).
        if hasattr(self, "taste_engine") and self.taste_engine is not None:
            self.taste_engine.record_dislike(
                meta,
                prev_artist=self._prev_artist_for_transition,
                is_recheck=_is_recheck_meta(meta),
            )
        if hasattr(self, "recommender") and self.recommender is not None:
            self.recommender.record_outcome(meta, "dislike")
        self._skip_outcome_already_recorded = True
        try:
            return self.next_track(auto_advance=False)
        finally:
            self._skip_outcome_already_recorded = False

    def set_volume(self, volume: int) -> int:
        val = self.store.set_volume(volume)
        self._apply_effective_volumes()
        if (
            self._is_playing
            and (val - int(self._last_track_start_volume)) >= 10
            and self._volume_boost_awarded_gen != self._track_generation
        ):
            meta = self.current_track_meta()
            if meta is not None and hasattr(self, "taste_engine") and self.taste_engine is not None:
                self._volume_boost_awarded_gen = self._track_generation
                try:
                    self.taste_engine.record_signal(
                        meta,
                        +0.4,
                        label="volume_boost",
                        prev_artist=self._prev_artist_for_transition,
                    )
                except Exception:
                    pass
        self.volume_mute_changed.emit(val, self.is_muted)
        self.state_changed.emit()
        return val

    def set_muted(self, muted: bool) -> bool:
        self.is_muted = bool(muted)
        self._apply_effective_volumes()
        self.volume_mute_changed.emit(self.store.get_volume(), self.is_muted)
        self.state_changed.emit()
        return self.is_muted

    def toggle_mute(self) -> bool:
        return self.set_muted(not self.is_muted)

    def get_muted(self) -> bool:
        return self.is_muted

    def request_current_lyrics(self) -> None:
        meta = self.current_track_meta()
        if meta is not None and meta.source_type == "yandex" and self.ym_service is not None:
            self.ym_service.fetch_lyrics_async(meta.id)

    def current_audio_source(self) -> str:
        """Возвращает путь к текущему локальному файлу или URL активного потока."""
        meta = self.current_track_meta()
        if meta is not None and meta.source_type == "local" and meta.local_path:
            return str(meta.local_path)
        if self._player is not None and hasattr(self._player, "source"):
            try:
                src = self._player.source()
                if hasattr(src, "toLocalFile") and src.isLocalFile():
                    return str(src.toLocalFile())
                if hasattr(src, "toString"):
                    return str(src.toString())
            except Exception:
                pass
        return str(self.current_track_path() or "")

    # ------------------------------------------------------------------
    # Голосовые и текстовые команды
    # ------------------------------------------------------------------

    def handle_remote_command(self, action: str, value: Any = None) -> Tuple[bool, str]:
        act = (action or "").lower().strip()
        if act in ("play", "start"):
            if value:
                self.store.set_active_playlist(str(value))
                ok, msg = self.play_index(0)
            else:
                ok, msg = self.resume()
            self.voice_command_received.emit(act, value)
            return ok, msg
        if act == "pause":
            ok, msg = self.pause()
            self.voice_command_received.emit(act, value)
            return ok, msg
        if act in ("next", "skip"):
            ok, msg = self.next_track()
            self.voice_command_received.emit(act, value)
            return ok, msg
        if act in ("prev", "previous"):
            ok, msg = self.prev_track()
            self.voice_command_received.emit(act, value)
            return ok, msg
        if act == "volume":
            val = self.set_volume(int(value))
            self.voice_command_received.emit(act, val)
            return True, f"Громкость NoiraMusic установлена на {val}%."
        if act == "wave":
            ok, msg = self.start_wave(value if isinstance(value, WaveSettings) else None)
            self.voice_command_received.emit(act, value)
            return ok, msg
        if act == "like":
            ok, msg = self.like_current_track()
            self.voice_command_received.emit(act, value)
            return ok, msg
        if act == "dislike":
            ok, msg = self.dislike_and_skip_current_track()
            self.voice_command_received.emit(act, value)
            return ok, msg
        if act == "mute":
            muted = self.toggle_mute() if value is None else self.set_muted(bool(value))
            self.voice_command_received.emit(act, muted)
            return True, ("Звук NoiraMusic выключен." if muted else "Звук NoiraMusic включён.")
        return False, "Неизвестная команда NoiraMusic."
