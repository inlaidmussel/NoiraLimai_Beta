"""
Assistant/music_download_manager.py — Потокобезопасный менеджер оффлайн-загрузок NoiraMusic.

Возможности:
- Хранилище отдельно от `data/tmp_audio_cache/`:
  * `data/music_offline/audio/<safe_track_id>.<ext>`
  * `data/music_offline/covers/<safe_track_id>.jpg`
- Пул из 2 фоновых потоков с дедупликацией очереди.
- Умное переиспользование валидного файла из `SlidingWindowAudioCache` без обращения в сеть.
- Атомарная запись через временный `.part` файл + `os.replace(...)`.
- Мгновенные проверки `is_downloaded()` / `get_local_audio_path()` / `get_local_cover_path()`.
- Безопасная доставка всех событий в UI через `SimpleQueue` + `QTimer` и `EventBus`
  (строго на главном потоке Qt — Python 3.14 + PySide6 6.12).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import queue
import re
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal

from music_taste_engine import (
    _extract_full_meta,
    build_base_norm_key,
    detect_variant,
)
from yandex_music_service import TrackMeta

logger = logging.getLogger("NoiraDownloadManager")

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OFFLINE_DIR = _ROOT / "data" / "music_offline"
_COVER_CACHE_DIR = Path(__file__).resolve().parent / "music_cache" / "covers"


def safe_track_id(track_id: str) -> str:
    """Превращает произвольный track_id в безопасное имя файла без коллизий."""
    clean = str(track_id or "").strip()
    if not clean:
        return "empty"
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", clean).strip("._-")
    digest = hashlib.sha1(clean.encode("utf-8", errors="ignore")).hexdigest()[:10]
    if not sanitized:
        return f"t_{digest}"
    if len(sanitized) > 48:
        sanitized = sanitized[:48]
    if sanitized != clean:
        return f"{sanitized}_{digest}"
    return sanitized


def _guess_audio_ext(url: str, fallback: str = "mp3") -> str:
    low = str(url or "").lower().split("?", 1)[0]
    for ext in ("flac", "m4a", "ogg", "webm", "mp3", "wav"):
        if low.endswith(f".{ext}"):
            return ext
    if ".m4a" in low:
        return "m4a"
    if ".flac" in low:
        return "flac"
    return fallback


class MusicDownloadManager(QObject):
    """Менеджер постоянного локального хранилища треков NoiraMusic."""

    download_started = Signal(str)               # (track_id)
    download_progress = Signal(str, float)       # (track_id, ratio_0_1)
    download_finished = Signal(str, str)         # (track_id, local_file_path)
    download_failed = Signal(str, str)           # (track_id, error_msg)
    batch_progress = Signal(str, int, int)       # (batch_id, done, total)
    library_changed = Signal()

    def __init__(
        self,
        taste_engine: Any,
        *,
        audio_cache: Optional[Any] = None,
        ym_service: Optional[Any] = None,
        offline_dir: Optional[Path] = None,
        max_workers: int = 2,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.taste_engine = taste_engine
        self.audio_cache = audio_cache
        self.ym_service = ym_service

        base_dir = Path(offline_dir) if offline_dir is not None else DEFAULT_OFFLINE_DIR
        self.offline_dir = base_dir
        self.audio_dir = base_dir / "audio"
        self.covers_dir = base_dir / "covers"
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        self.covers_dir.mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        self._downloaded_ids: Set[str] = set()
        self._audio_paths: Dict[str, Path] = {}
        self._cover_paths: Dict[str, Path] = {}
        self._queued_ids: Set[str] = set()
        self._active_ids: Set[str] = set()
        self._batches: Dict[str, Dict[str, Any]] = {}  # batch_id -> {total, done, tracks: set[str]}

        self._shutting_down = False
        self._session: Any = None
        self._executor = ThreadPoolExecutor(max_workers=max(1, min(2, int(max_workers))), thread_name_prefix="noira-dl")

        self._ui_queue: "queue.SimpleQueue[Tuple[str, Tuple[Any, ...]]]" = queue.SimpleQueue()
        self._ui_timer: Optional[QTimer] = None
        if QCoreApplication.instance() is not None:
            self._ui_timer = QTimer(self)
            self._ui_timer.setInterval(40)
            self._ui_timer.timeout.connect(self._drain_ui_queue)
            self._ui_timer.start()

        self._cleanup_stale_parts()
        self._warm_index_from_db()

    # ------------------------------------------------------------------
    # Инициализация и безопасные очереди сигналов
    # ------------------------------------------------------------------

    def _cleanup_stale_parts(self) -> None:
        for folder in (self.audio_dir, self.covers_dir):
            try:
                for p in folder.glob("*.part"):
                    p.unlink(missing_ok=True)
            except Exception:
                pass

    def _warm_index_from_db(self) -> None:
        if self.taste_engine is None or not hasattr(self.taste_engine, "list_offline_tracks"):
            return
        try:
            rows = self.taste_engine.list_offline_tracks()
        except Exception:
            rows = []
        with self._lock:
            self._downloaded_ids.clear()
            self._audio_paths.clear()
            self._cover_paths.clear()
            for r in rows:
                tid = str(r.get("track_id") or "").strip()
                fp_raw = str(r.get("file_path") or "").strip()
                if not tid or not fp_raw:
                    continue
                fp = Path(fp_raw)
                if fp.is_file() and fp.stat().st_size > 0:
                    self._downloaded_ids.add(tid)
                    self._audio_paths[tid] = fp
                    cp_raw = str(r.get("cover_path") or "").strip()
                    if cp_raw:
                        cp = Path(cp_raw)
                        if cp.is_file() and cp.stat().st_size > 0:
                            self._cover_paths[tid] = cp

    def _get_session(self):
        with self._lock:
            if self._session is None:
                import requests
                s = requests.Session()
                s.headers.update({"User-Agent": "NoiraLimai/5.0 (NoiraMusic Offline)"})
                self._session = s
            return self._session

    def _enqueue_ui(self, kind: str, args: Tuple[Any, ...]) -> None:
        if self._shutting_down:
            return
        self._ui_queue.put((kind, args))
        if threading.current_thread() is threading.main_thread():
            self._drain_ui_queue()

    def _publish_event(self, event_name: str, payload: Dict[str, Any]) -> None:
        try:
            from core.event_bus import get_event_bus
            get_event_bus().publish(event_name, payload)
        except Exception:
            pass

    def _drain_ui_queue(self) -> None:
        if self._shutting_down:
            return
        for _ in range(48):
            try:
                kind, args = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                if kind == "started":
                    tid = str(args[0])
                    self.download_started.emit(tid)
                    self._publish_event("music.download_started", {"track_id": tid})
                elif kind == "progress":
                    tid, ratio = str(args[0]), float(args[1])
                    self.download_progress.emit(tid, ratio)
                    self._publish_event("music.download_progress", {"track_id": tid, "progress": ratio})
                elif kind == "finished":
                    tid, fp = str(args[0]), str(args[1])
                    self.download_finished.emit(tid, fp)
                    self.library_changed.emit()
                    self._publish_event("music.download_finished", {"track_id": tid, "file_path": fp})
                elif kind == "failed":
                    tid, err = str(args[0]), str(args[1])
                    self.download_failed.emit(tid, err)
                    self._publish_event("music.download_failed", {"track_id": tid, "error": err})
                elif kind == "batch":
                    bid, done, total = str(args[0]), int(args[1]), int(args[2])
                    self.batch_progress.emit(bid, done, total)
                    self._publish_event("music.batch_progress", {"batch_id": bid, "done": done, "total": total})
                elif kind == "library":
                    self.library_changed.emit()
            except RuntimeError:
                return

    def set_ym_service(self, ym_service: Any) -> None:
        self.ym_service = ym_service

    def set_audio_cache(self, audio_cache: Any) -> None:
        self.audio_cache = audio_cache

    def set_taste_engine(self, taste_engine: Any) -> None:
        self.taste_engine = taste_engine
        self._warm_index_from_db()

    # ------------------------------------------------------------------
    # Быстрые проверки (O(1) для UI-списков и Local-First старта)
    # ------------------------------------------------------------------

    def is_downloaded(self, track_id: str) -> bool:
        tid = str(track_id or "").strip()
        if not tid:
            return False
        with self._lock:
            return tid in self._downloaded_ids

    def is_downloading(self, track_id: str) -> bool:
        tid = str(track_id or "").strip()
        if not tid:
            return False
        with self._lock:
            return tid in self._queued_ids or tid in self._active_ids

    def get_local_audio_path(self, track_id: str) -> Optional[Path]:
        tid = str(track_id or "").strip()
        if not tid:
            return None
        with self._lock:
            p = self._audio_paths.get(tid)
        if p is not None and p.is_file() and p.stat().st_size > 0:
            return p
        # Fallback на случай ручного вызова после записи из другого экземпляра
        if self.taste_engine is not None and hasattr(self.taste_engine, "get_offline_track"):
            try:
                row = self.taste_engine.get_offline_track(tid)
            except Exception:
                row = None
            if row and row.get("file_path"):
                fp = Path(str(row["file_path"]))
                if fp.is_file() and fp.stat().st_size > 0:
                    with self._lock:
                        self._downloaded_ids.add(tid)
                        self._audio_paths[tid] = fp
                    return fp
        if p is not None:
            with self._lock:
                self._downloaded_ids.discard(tid)
                self._audio_paths.pop(tid, None)
        return None

    def get_local_cover_path(self, track_id: str) -> Optional[Path]:
        tid = str(track_id or "").strip()
        if not tid:
            return None
        with self._lock:
            p = self._cover_paths.get(tid)
        if p is not None and p.is_file() and p.stat().st_size > 0:
            return p
        if self.taste_engine is not None and hasattr(self.taste_engine, "get_offline_track"):
            try:
                row = self.taste_engine.get_offline_track(tid)
            except Exception:
                row = None
            if row and row.get("cover_path"):
                cp = Path(str(row["cover_path"]))
                if cp.is_file() and cp.stat().st_size > 0:
                    with self._lock:
                        self._cover_paths[tid] = cp
                    return cp
        return None

    def get_all_offline_metas(self) -> List[TrackMeta]:
        if self.taste_engine is None or not hasattr(self.taste_engine, "list_offline_tracks"):
            return []
        try:
            rows = self.taste_engine.list_offline_tracks()
        except Exception:
            rows = []
        metas: List[TrackMeta] = []
        for r in rows:
            tid = str(r.get("track_id") or "").strip()
            fp_raw = str(r.get("file_path") or "").strip()
            if not tid or not fp_raw:
                continue
            fp = Path(fp_raw)
            if not fp.is_file() or fp.stat().st_size <= 0:
                continue
            try:
                arts = json.loads(r.get("artists_json") or "[]")
                if not isinstance(arts, list):
                    arts = []
            except Exception:
                arts = []
            arts_clean = [str(a).strip() for a in arts if str(a).strip()]
            cp_raw = str(r.get("cover_path") or "").strip()
            metas.append(
                TrackMeta(
                    id=tid,
                    title=str(r.get("title") or "Без названия"),
                    artists=arts_clean,
                    artist_str=", ".join(arts_clean),
                    album_id=str(r.get("album_id") or ""),
                    album_title=str(r.get("album_title") or ""),
                    genre=str(r.get("genre") or "").lower(),
                    duration_ms=int(round(float(r.get("duration_sec") or 0.0) * 1000.0)),
                    year=int(r.get("year") or 0),
                    version=str(r.get("version") or ""),
                    cover_url=cp_raw if (cp_raw and Path(cp_raw).is_file()) else "",
                    source_type="yandex" if (":" in tid and tid.split(":", 1)[0].isdigit()) else "local",
                    local_path=str(fp),
                )
            )
        return metas

    def count_downloaded(self, tracks: Sequence[Any]) -> Tuple[int, int]:
        total = 0
        done = 0
        for tr in tracks or ():
            tid = str(getattr(tr, "id", "") or (tr.get("id") if isinstance(tr, dict) else "") or "").strip()
            if not tid:
                continue
            total += 1
            if self.is_downloaded(tid):
                done += 1
        return done, total

    # ------------------------------------------------------------------
    # Постановка в очередь и удаление
    # ------------------------------------------------------------------

    def enqueue_track(
        self,
        meta: Any,
        source_type: str = "manual",
        batch_id: str = "",
    ) -> bool:
        if self._shutting_down or meta is None:
            return False
        info = _extract_full_meta(meta)
        tid = info["id"]
        if not tid:
            return False
        if self.get_local_audio_path(tid) is not None:
            return False
        with self._lock:
            if tid in self._queued_ids or tid in self._active_ids:
                if batch_id and batch_id in self._batches:
                    self._batches[batch_id]["tracks"].add(tid)
                return False
            self._queued_ids.add(tid)
            if batch_id and batch_id in self._batches:
                self._batches[batch_id]["tracks"].add(tid)
        self._executor.submit(self._run_download_task, meta, str(source_type or "manual"), batch_id)
        return True

    def enqueue_tracks(
        self,
        track_list: Sequence[Any],
        source_type: str = "playlist",
        batch_id: str = "",
    ) -> Tuple[str, int, int]:
        """Ставит в очередь только недостающие треки. Возвращает (batch_id, queued, total)."""
        bid = str(batch_id or f"batch_{uuid.uuid4().hex[:8]}")
        items = list(track_list or ())
        total = 0
        already = 0
        missing: List[Any] = []
        seen: Set[str] = set()
        for meta in items:
            if meta is None:
                continue
            info = _extract_full_meta(meta)
            tid = info["id"]
            if not tid or tid in seen:
                continue
            seen.add(tid)
            total += 1
            if self.get_local_audio_path(tid) is not None:
                already += 1
            else:
                missing.append(meta)

        if not missing:
            self._enqueue_ui("batch", (bid, already, total))
            return bid, 0, total

        with self._lock:
            self._batches[bid] = {
                "total": total,
                "done": already,
                "tracks": set(),
            }

        queued = 0
        for meta in missing:
            if self.enqueue_track(meta, source_type=source_type, batch_id=bid):
                queued += 1
        self._enqueue_ui("batch", (bid, already, total))
        return bid, queued, total

    def remove_download(self, track_id: str) -> bool:
        tid = str(track_id or "").strip()
        if not tid:
            return False
        audio_p: Optional[Path] = None
        cover_p: Optional[Path] = None
        with self._lock:
            self._downloaded_ids.discard(tid)
            audio_p = self._audio_paths.pop(tid, None)
            cover_p = self._cover_paths.pop(tid, None)
        if self.taste_engine is not None and hasattr(self.taste_engine, "remove_offline_track"):
            row = self.taste_engine.remove_offline_track(tid)
            if row:
                if audio_p is None and row.get("file_path"):
                    audio_p = Path(str(row["file_path"]))
                if cover_p is None and row.get("cover_path"):
                    cover_p = Path(str(row["cover_path"]))
        removed = False
        for p in (audio_p, cover_p):
            if p is not None:
                try:
                    if p.exists():
                        p.unlink(missing_ok=True)
                        removed = True
                except Exception:
                    pass
        self._enqueue_ui("library", ())
        return removed or (audio_p is not None)

    # ------------------------------------------------------------------
    # Фоновый воркер скачивания
    # ------------------------------------------------------------------

    def _finish_batch_item(self, batch_id: str, track_id: str) -> None:
        if not batch_id:
            return
        emit_args: Optional[Tuple[str, int, int]] = None
        with self._lock:
            b = self._batches.get(batch_id)
            if b is not None:
                b["done"] = min(b["total"], int(b["done"]) + 1)
                b["tracks"].discard(track_id)
                emit_args = (batch_id, int(b["done"]), int(b["total"]))
                if b["done"] >= b["total"] or not b["tracks"]:
                    self._batches.pop(batch_id, None)
        if emit_args is not None:
            self._enqueue_ui("batch", emit_args)

    def _save_cover_offline(self, tid: str, safe_id: str, cover_url: str) -> str:
        raw_url = str(cover_url or "").strip()
        if not raw_url:
            return ""
        dest = self.covers_dir / f"{safe_id}.jpg"
        part = self.covers_dir / f"{safe_id}.jpg.part"
        try:
            # Локальный путь обложки
            if Path(raw_url).is_file():
                shutil.copy2(raw_url, part)
                os.replace(part, dest)
                return str(dest)
            # Переиспользование дискового кэша обложек
            digest = hashlib.sha256(raw_url.encode("utf-8")).hexdigest()[:24]
            cached_cov = _COVER_CACHE_DIR / f"{digest}.jpg"
            if cached_cov.is_file() and cached_cov.stat().st_size > 0:
                shutil.copy2(cached_cov, part)
                os.replace(part, dest)
                return str(dest)
            # Скачивание по HTTP
            if raw_url.startswith(("http://", "https://")):
                resp = self._get_session().get(raw_url, timeout=10)
                if resp.status_code == 200 and resp.content:
                    part.write_bytes(resp.content)
                    os.replace(part, dest)
                    return str(dest)
        except Exception as exc:
            logger.debug("Offline cover download skipped for %s: %s", tid, exc)
            try:
                part.unlink(missing_ok=True)
            except Exception:
                pass
        return ""

    def _resolve_stream_url_for_download(self, meta: Any) -> Tuple[str, str]:
        src_type = str(getattr(meta, "source_type", "") or "").lower()
        stream_entry = str(getattr(meta, "stream_entry", "") or "").strip()
        if stream_entry.startswith("http"):
            return stream_entry, _guess_audio_ext(stream_entry, "mp3")
        info = _extract_full_meta(meta)
        tid = info["id"]
        if src_type == "yandex" and self.ym_service is not None and hasattr(self.ym_service, "resolve_stream_url"):
            ok, u, err = self.ym_service.resolve_stream_url(tid, force_refresh=False)
            if ok and u:
                return u, _guess_audio_ext(u, "mp3")
            return "", str(err or "Не удалось получить ссылку на аудиопоток.")
        if src_type in ("soundcloud", "youtube", "web", "ymstream"):
            try:
                from music_search_service import resolve_ytdlp_stream_url
                q = stream_entry or f"{info['artist']} - {info['title']}".strip(" -")
                ok, u, err = resolve_ytdlp_stream_url(q)
                if ok and u:
                    return u, _guess_audio_ext(u, "m4a")
                return "", str(err or "Не удалось получить поток.")
            except Exception as exc:
                return "", str(exc)
        return "", "Источник трека не поддерживает загрузку."

    def _run_download_task(self, meta: Any, source_type: str, batch_id: str) -> None:
        info = _extract_full_meta(meta)
        tid = info["id"]
        with self._lock:
            self._queued_ids.discard(tid)
            if self._shutting_down or tid in self._downloaded_ids:
                self._finish_batch_item(batch_id, tid)
                return
            self._active_ids.add(tid)

        self._enqueue_ui("started", (tid,))
        part_path: Optional[Path] = None
        try:
            safe_id = safe_track_id(tid)
            dest_path: Optional[Path] = None

            # 1. Умное переиспользование SlidingWindowAudioCache (БЕЗ сетевого запроса!)
            cached_str = None
            if self.audio_cache is not None and hasattr(self.audio_cache, "get_cached_path"):
                try:
                    cached_str = self.audio_cache.get_cached_path(tid)
                except Exception:
                    cached_str = None
            if cached_str:
                cached_p = Path(cached_str)
                if cached_p.is_file() and cached_p.stat().st_size > 0:
                    ext = cached_p.suffix.lstrip(".").lower() or "mp3"
                    dest_path = self.audio_dir / f"{safe_id}.{ext}"
                    part_path = self.audio_dir / f"{safe_id}.{ext}.part"
                    shutil.copy2(cached_p, part_path)
                    os.replace(part_path, dest_path)
                    part_path = None
                    self._enqueue_ui("progress", (tid, 1.0))

            # 2. Существующий локальный файл
            if dest_path is None:
                local_src = str(getattr(meta, "local_path", "") or (meta.get("local_path", "") if isinstance(meta, dict) else "") or "").strip()
                if local_src and Path(local_src).is_file() and Path(local_src).stat().st_size > 0:
                    lp = Path(local_src)
                    ext = lp.suffix.lstrip(".").lower() or "mp3"
                    dest_path = self.audio_dir / f"{safe_id}.{ext}"
                    part_path = self.audio_dir / f"{safe_id}.{ext}.part"
                    shutil.copy2(lp, part_path)
                    os.replace(part_path, dest_path)
                    part_path = None
                    self._enqueue_ui("progress", (tid, 1.0))

            # 3. Загрузка по сети в .part + os.replace()
            if dest_path is None:
                url, ext = self._resolve_stream_url_for_download(meta)
                if not url:
                    raise RuntimeError(ext or "Пустая ссылка на аудиопоток.")
                dest_path = self.audio_dir / f"{safe_id}.{ext}"
                part_path = self.audio_dir / f"{safe_id}.{ext}.part"
                with self._get_session().get(url, stream=True, timeout=30) as resp:
                    if resp.status_code >= 400:
                        raise RuntimeError(f"HTTP {resp.status_code}")
                    total_bytes = int(resp.headers.get("Content-Length") or 0)
                    written = 0
                    last_emit = 0.0
                    with open(part_path, "wb") as fh:
                        for chunk in resp.iter_content(chunk_size=65536):
                            if self._shutting_down:
                                raise RuntimeError("Загрузка прервана при закрытии приложения.")
                            if not chunk:
                                continue
                            fh.write(chunk)
                            written += len(chunk)
                            if total_bytes > 0:
                                now_m = time.monotonic()
                                if now_m - last_emit >= 0.15:
                                    last_emit = now_m
                                    self._enqueue_ui("progress", (tid, min(0.99, written / total_bytes)))
                if not part_path.is_file() or part_path.stat().st_size <= 0:
                    raise RuntimeError("Скачан пустой аудиофайл.")
                os.replace(part_path, dest_path)
                part_path = None
                self._enqueue_ui("progress", (tid, 1.0))

            # 4. Сохранение обложки для оффлайна
            cover_path = self._save_cover_offline(tid, safe_id, info.get("cover_url", ""))

            # 5. Запись в SQLite offline_tracks
            is_var, vtype = detect_variant(info["title"], info["version"], info["artists"])
            bnk = build_base_norm_key(info["artist"], info["title"], info["version"])
            album_title = (
                str(meta.get("album_title") or "")
                if isinstance(meta, dict)
                else str(getattr(meta, "album_title", "") or "")
            )
            fsize = int(dest_path.stat().st_size)
            rec = {
                "track_id": tid,
                "file_path": str(dest_path),
                "cover_path": cover_path,
                "file_size": fsize,
                "title": info["title"],
                "artists": info["artists"],
                "album_id": info["album_id"],
                "album_title": album_title,
                "genre": info["genre"],
                "duration_sec": info["duration_sec"],
                "year": int(info.get("year") or 0),
                "version": info["version"],
                "base_norm_key": bnk,
                "is_variant": is_var,
                "variant_type": vtype,
                "source_type": str(source_type or "manual"),
                "downloaded_at": time.time(),
            }
            if self.taste_engine is not None and hasattr(self.taste_engine, "upsert_offline_track"):
                self.taste_engine.upsert_offline_track(rec)

            with self._lock:
                self._downloaded_ids.add(tid)
                self._audio_paths[tid] = dest_path
                if cover_path:
                    self._cover_paths[tid] = Path(cover_path)

            self._enqueue_ui("finished", (tid, str(dest_path)))
        except Exception as exc:
            if part_path is not None:
                try:
                    part_path.unlink(missing_ok=True)
                except Exception:
                    pass
            logger.debug("Offline download failed for %s: %s", tid, exc)
            self._enqueue_ui("failed", (tid, str(exc)))
        finally:
            with self._lock:
                self._active_ids.discard(tid)
            self._finish_batch_item(batch_id, tid)

    def shutdown(self) -> None:
        self._shutting_down = True
        if self._ui_timer is not None:
            try:
                self._ui_timer.stop()
            except Exception:
                pass
        try:
            self._executor.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass
        self._cleanup_stale_parts()
