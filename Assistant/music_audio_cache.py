"""
Assistant/music_audio_cache.py — Кольцевой временный кэш треков [-3 ... текущий ... +3] для NoiraMusic.

Обеспечивает:
- Заблаговременную загрузку текущего и 3 следующих треков в `data/tmp_audio_cache/`.
- Мгновенный возврат на 1–3 трека назад (`Prev`) с локального диска без обращения к сети.
- Безопасное удаление треков, отставших более чем на 3 позиции (`current_index - idx > 3`),
  если они не открыты ни в одной из дек и не стоят на повторе (`Repeat One`).
- Тихий retry с backoff при обрывах API Яндекс Музыки.
"""

from __future__ import annotations

import hashlib
import logging
import os
import queue
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal

logger = logging.getLogger("NoiraAudioCache")

_DEFAULT_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "tmp_audio_cache"


def _safe_track_key(track_id: str) -> str:
    clean = str(track_id or "").strip()
    return hashlib.sha1(clean.encode("utf-8", errors="ignore")).hexdigest()[:16]


class SlidingWindowAudioCache(QObject):
    """Фоновый Sliding-Window кэш аудиофайлов в окне [-3 ... +3]."""

    track_cached = Signal(str, str)        # (track_id, local_path)
    cache_status_changed = Signal(str)     # ("Кэш: готов (4/4)" | "Кэш: загрузка..." | ...)

    def __init__(
        self,
        cache_dir: Optional[Path] = None,
        ym_service: Optional[Any] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.cache_dir = Path(cache_dir) if cache_dir is not None else _DEFAULT_CACHE_DIR
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.ym_service = ym_service

        self._lock = threading.Lock()
        self._id_to_path: Dict[str, Path] = {}
        self._in_flight: Set[str] = set()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._shutting_down: bool = False
        self._paused: bool = False
        self._window_gen: int = 0
        self._latest_ahead_metas: List[Any] = []
        self._pending_targets: List[Any] = []
        self._worker_thread: Optional[threading.Thread] = None
        self._status_text: str = "Кэш: ожидание"

        # Thread-safe queue so raw worker thread NEVER calls Qt Signal.emit() directly
        self._ui_queue: "queue.SimpleQueue[tuple[str, Any]]" = queue.SimpleQueue()
        self._ui_timer: Optional[QTimer] = None
        if QCoreApplication.instance() is not None:
            self._ui_timer = QTimer(self)
            self._ui_timer.setInterval(40)
            self._ui_timer.timeout.connect(self._drain_ui_queue)
            self._ui_timer.start()

    def _enqueue_ui(self, kind: str, payload: Any) -> None:
        if self._shutting_down or self._stop_event.is_set():
            return
        self._ui_queue.put((kind, payload))
        if threading.current_thread() is threading.main_thread():
            self._drain_ui_queue()

    def _drain_ui_queue(self) -> None:
        if self._shutting_down:
            return
        for _ in range(32):
            try:
                kind, payload = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                if kind == "cached":
                    tid, saved = payload
                    self.track_cached.emit(tid, saved)
                elif kind == "status":
                    self.cache_status_changed.emit(str(payload))
            except RuntimeError:
                return

    def set_ym_service(self, ym_service: Any) -> None:
        self.ym_service = ym_service

    def status_text(self) -> str:
        return self._status_text

    def get_cached_path(self, track_id: str) -> Optional[str]:
        tid = str(track_id or "").strip()
        if not tid:
            return None
        with self._lock:
            p = self._id_to_path.get(tid)
            if p is not None and p.exists() and p.stat().st_size > 4096:
                return str(p)
        key = _safe_track_key(tid)
        for ext in ("mp3", "m4a", "flac", "ogg", "webm"):
            cand = self.cache_dir / f"{key}.{ext}"
            if cand.exists() and cand.stat().st_size > 4096:
                with self._lock:
                    self._id_to_path[tid] = cand
                return str(cand)
        return None

    def update_window(
        self,
        queue_tracks: List[Any],
        current_index: int,
        *,
        repeat_mode: str = "off",
        active_deck_paths: Iterable[str] = (),
        download_missing: bool = True,
    ) -> None:
        if not queue_tracks or current_index < 0 or current_index >= len(queue_tracks):
            return

        protected_paths: Set[str] = set()
        for raw_p in active_deck_paths or ():
            if raw_p:
                try:
                    protected_paths.add(str(Path(raw_p).resolve()).lower())
                except Exception:
                    pass

        lo = max(0, current_index - 3)
        hi = min(len(queue_tracks), current_index + 4)
        keep_ids: Set[str] = set()
        prefetch_targets: List[Any] = []
        ahead_targets: List[Any] = []

        for idx in range(lo, hi):
            meta = queue_tracks[idx]
            tid = str(getattr(meta, "id", "") or "").strip()
            if not tid:
                continue
            keep_ids.add(tid)
            if idx >= current_index:
                prefetch_targets.append(meta)
            if idx > current_index:
                ahead_targets.append(meta)

        if repeat_mode == "one":
            cur_meta = queue_tracks[current_index]
            cur_tid = str(getattr(cur_meta, "id", "") or "").strip()
            if cur_tid:
                keep_ids.add(cur_tid)

        # Удаляем старые треки строго вне окна [-3 ... +3]
        self._evict_outside_window(keep_ids, protected_paths)

        with self._lock:
            self._latest_ahead_metas = list(ahead_targets)

        if not download_missing:
            self._emit_window_status(ahead_targets)
            return

        with self._lock:
            self._window_gen += 1
            gen = self._window_gen
            in_flight_snap = set(self._in_flight)

        missing = [
            m for m in prefetch_targets
            if (tid := str(getattr(m, "id", "") or "").strip())
            and self.get_cached_path(tid) is None
            and tid not in in_flight_snap
        ]
        self._emit_window_status(ahead_targets)
        if not missing:
            return

        with self._lock:
            self._pending_targets = list(missing)
            need_start = (self._worker_thread is None or not self._worker_thread.is_alive())
            if need_start:
                self._worker_thread = threading.Thread(
                    target=self._worker_loop,
                    daemon=True,
                    name="NoiraSlidingAudioCache",
                )
                self._worker_thread.start()
        self._wake_event.set()

    def set_paused(self, paused: bool) -> None:
        self._paused = bool(paused)
        if not self._paused:
            self._wake_event.set()

    def is_paused(self) -> bool:
        return self._paused

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set() and not self._shutting_down:
            self._wake_event.wait(timeout=1.0)
            self._wake_event.clear()
            while not self._stop_event.is_set() and not self._shutting_down and not self._paused:
                with self._lock:
                    if not self._pending_targets:
                        break
                    meta = self._pending_targets.pop(0)
                    gen_snapshot = self._window_gen
                tid = str(getattr(meta, "id", "") or "").strip()
                if not tid or self.get_cached_path(tid) is not None:
                    continue
                with self._lock:
                    if tid in self._in_flight:
                        continue
                    self._in_flight.add(tid)
                try:
                    saved = self._download_track_with_retry(meta)
                    if saved and not self._shutting_down and not self._stop_event.is_set():
                        self._enqueue_ui("cached", (tid, saved))
                except Exception as exc:
                    logger.debug(f"Audio cache worker error for {tid}: {exc}")
                finally:
                    with self._lock:
                        self._in_flight.discard(tid)
                        cur_ahead = list(self._latest_ahead_metas)
                if not self._shutting_down and not self._stop_event.is_set():
                    self._emit_window_status(cur_ahead)
                    if gen_snapshot != self._window_gen:
                        continue

    sync_sliding_cache = update_window

    def preload_first_n(self, queue_tracks: List[Any], count: int = 3) -> None:
        """Заблаговременно скачивает первые `count` треков (0..count-1) в фоне при запуске приложения."""
        if not queue_tracks or count <= 0:
            return
        targets = list(queue_tracks[: max(1, int(count))])
        with self._lock:
            self._latest_ahead_metas = list(targets)
            self._window_gen += 1
            in_flight_snap = set(self._in_flight)

        missing = [
            m for m in targets
            if (tid := str(getattr(m, "id", "") or "").strip())
            and self.get_cached_path(tid) is None
            and tid not in in_flight_snap
        ]
        self._emit_window_status(targets)
        if not missing:
            return

        with self._lock:
            self._pending_targets = list(missing)
            need_start = (self._worker_thread is None or not self._worker_thread.is_alive())
            if need_start:
                self._worker_thread = threading.Thread(
                    target=self._worker_loop,
                    daemon=True,
                    name="NoiraSlidingAudioCache",
                )
                self._worker_thread.start()
        self._wake_event.set()

    def _emit_window_status(self, ahead_metas: List[Any]) -> None:
        if not ahead_metas:
            self._status_text = "Кэш: ожидание"
        else:
            ready = sum(1 for m in ahead_metas if self.get_cached_path(getattr(m, "id", "")) is not None)
            total = len(ahead_metas)
            with self._lock:
                downloading = len(self._in_flight) > 0
            if ready == total:
                self._status_text = f"Кэш: {ready}/{total} впереди"
            elif downloading:
                self._status_text = f"Кэш: {ready}/{total} впереди · докачка"
            else:
                self._status_text = f"Кэш: {ready}/{total} впереди"
        self._enqueue_ui("status", self._status_text)

    def _evict_outside_window(self, keep_ids: Set[str], protected_paths: Set[str]) -> None:
        keep_keys = {_safe_track_key(tid) for tid in keep_ids}
        with self._lock:
            stale_ids = [tid for tid in self._id_to_path if tid not in keep_ids]
            for tid in stale_ids:
                p = self._id_to_path.get(tid)
                if p is not None:
                    try:
                        if str(p.resolve()).lower() in protected_paths:
                            continue
                    except Exception:
                        pass
                    if p.exists():
                        try:
                            p.unlink()
                        except Exception:
                            continue
                self._id_to_path.pop(tid, None)

        # Подчищаем файлы на диске, чьи хэши не входят в активное окно
        for f in self.cache_dir.glob("*.*"):
            if f.suffix.lower() == ".tmp":
                continue
            if f.stem in keep_keys:
                continue
            try:
                if str(f.resolve()).lower() in protected_paths:
                    continue
                f.unlink()
            except Exception:
                pass

    def _download_track_with_retry(self, meta: Any) -> Optional[str]:
        src_type = str(getattr(meta, "source_type", "") or "").lower()
        if src_type == "local":
            lp = str(getattr(meta, "local_path", "") or "").strip()
            return lp if (lp and Path(lp).exists()) else None

        tid = str(getattr(meta, "id", "") or "").strip()
        key = _safe_track_key(tid)
        for attempt in range(3):
            if self._stop_event.is_set():
                return None
            url = self._resolve_url(meta, force_refresh=(attempt > 0))
            if url:
                ext = "m4a" if ".m4a" in url.lower() else "mp3"
                dest = self.cache_dir / f"{key}.{ext}"
                tmp = self.cache_dir / f"{key}.{ext}.tmp"
                try:
                    req = urllib.request.Request(
                        url,
                        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
                    )
                    with urllib.request.urlopen(req, timeout=25) as resp:
                        data = resp.read()
                    if data and len(data) > 8192:
                        tmp.write_bytes(data)
                        os.replace(tmp, dest)
                        with self._lock:
                            self._id_to_path[tid] = dest
                        return str(dest)
                except Exception as exc:
                    logger.debug(f"Audio cache download attempt {attempt + 1} failed for {tid}: {exc}")
                    try:
                        if tmp.exists():
                            tmp.unlink()
                    except Exception:
                        pass
            time.sleep(0.5 * (attempt + 1))
        return None

    def _resolve_url(self, meta: Any, force_refresh: bool = False) -> str:
        src_type = str(getattr(meta, "source_type", "") or "").lower()
        stream_entry = str(getattr(meta, "stream_entry", "") or "").strip()
        if stream_entry.startswith("http"):
            return stream_entry
        if src_type == "yandex" and self.ym_service is not None and hasattr(self.ym_service, "resolve_stream_url"):
            try:
                ok, u, _ = self.ym_service.resolve_stream_url(meta.id, force_refresh=force_refresh)
                if ok and u:
                    return u
            except Exception:
                pass
        if src_type in ("soundcloud", "youtube", "web", "ymstream"):
            try:
                from music_search_service import resolve_ytdlp_stream_url
                q = stream_entry or f"{getattr(meta, 'artist_str', '')} - {getattr(meta, 'title', '')}".strip(" -")
                ok, u, _ = resolve_ytdlp_stream_url(q)
                if ok and u:
                    return u
            except Exception:
                pass
        return ""

    def cleanup_orphans(self, active_deck_paths: Iterable[str] = ()) -> None:
        self._evict_outside_window(set(), {
            str(Path(p).resolve()).lower() for p in (active_deck_paths or ()) if p
        })

    def shutdown(self, cleanup: bool = True) -> None:
        self._shutting_down = True
        self._stop_event.set()
        self._wake_event.set()
        if self._ui_timer is not None:
            try:
                self._ui_timer.stop()
            except Exception:
                pass
        with self._lock:
            self._pending_targets.clear()
        if cleanup:
            self.cleanup_orphans()
