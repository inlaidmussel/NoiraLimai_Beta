"""
Assistant/music_search_service.py — Мультиплатформенный параллельный поиск музыки
(Яндекс.Музыка, SoundCloud, YouTube Music / Web + Spotify-ссылки, Локальные файлы).
"""

from __future__ import annotations

import json
import logging
import os
import queue
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from yandex_music_service import TrackMeta, _format_cover_url

logger = logging.getLogger("NoiraMusicSearch")

_STREAM_CACHE_LOCK = threading.RLock()
_STREAM_URL_CACHE: Dict[str, Tuple[float, str]] = {}
_STREAM_CACHE_TTL_SEC = 300.0

_SPOTIFY_TRACK_URL_RE = re.compile(r"https?://open\.spotify\.com/(?:intl-[a-z-]+/)?track/([A-Za-z0-9]+)", re.IGNORECASE)


@dataclass
class ArtistSearchResult:
    id: str
    name: str
    cover_url: str = ""
    source_type: str = "yandex"
    track_count: int = 0


def format_duration_mmss(duration_ms: int) -> str:
    sec = max(0, int(duration_ms or 0) // 1000)
    m, s = divmod(sec, 60)
    return f"{m:02d}:{s:02d}"


def resolve_spotify_track_query(url_or_text: str) -> str:
    """Если передана ссылка Spotify на трек, извлекает название и артиста через oEmbed."""
    raw = str(url_or_text or "").strip()
    if not _SPOTIFY_TRACK_URL_RE.search(raw):
        return raw
    try:
        import requests

        resp = requests.get(
            "https://open.spotify.com/oembed",
            params={"url": raw},
            timeout=6,
            headers={"User-Agent": "NoiraLimai/5.0"},
        )
        if resp.status_code == 200:
            data = resp.json()
            title = str(data.get("title") or "").strip()
            author = str(data.get("author_name") or "").strip()
            if title and author:
                return f"{author} - {title}"
            if title:
                return title
    except Exception:
        pass
    return raw


def _resolve_python_for_ytdlp() -> Optional[str]:
    """Возвращает путь к python.exe для изолированного запуска yt-dlp в подпроцессе."""
    root = Path(__file__).resolve().parent.parent
    for c in (root / ".venv" / "Scripts" / "python.exe", root / ".venv" / "Scripts" / "pythonw.exe"):
        if c.exists():
            return str(c)
    exe = str(sys.executable or "")
    if exe and "python" in Path(exe).name.lower() and Path(exe).exists():
        return exe
    return None


def _subprocess_no_window_flags() -> int:
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) if os.name == "nt" else 0


def resolve_ytdlp_stream_url(url_or_query: str) -> Tuple[bool, str, str]:
    """Извлекает прямой аудиопоток (bestaudio) через изолированный подпроцесс yt-dlp.

    Изоляция полностью исключает краш CPython 3.14 GC (python314.dll + 0xb2a37)
    внутри главного процесса PySide6 при парсинге YouTube / SoundCloud.
    """
    target = str(url_or_query or "").strip()
    if not target:
        return False, "", "Пустой адрес аудиопотока."

    now = time.monotonic()
    with _STREAM_CACHE_LOCK:
        cached = _STREAM_URL_CACHE.get(target)
        if cached and (now - cached[0]) < _STREAM_CACHE_TTL_SEC:
            return True, cached[1], ""

    def _is_progressive_url(u: str, fmt: Optional[Dict[str, Any]] = None) -> bool:
        ul = u.lower()
        if not ul.startswith("http"):
            return False
        if ".m3u8" in ul or "manifest" in ul:
            return False
        if fmt:
            proto = str(fmt.get("protocol") or "").lower()
            if "m3u8" in proto or "dash" in proto:
                return False
        return True

    def _pick_url_from_info(info: Dict[str, Any]) -> str:
        stream_url = str(info.get("url") or "").strip()
        if not _is_progressive_url(stream_url, info) and isinstance(info.get("formats"), list):
            audio_fmts = [
                f for f in info["formats"]
                if f.get("url")
                and f.get("acodec") not in (None, "none")
                and _is_progressive_url(str(f.get("url") or ""), f)
            ]
            if not audio_fmts:
                audio_fmts = [
                    f for f in info["formats"]
                    if f.get("url") and f.get("acodec") not in (None, "none")
                ]
            if audio_fmts:
                audio_fmts.sort(
                    key=lambda f: (
                        1 if str(f.get("ext") or "") in ("m4a", "mp3") else 0,
                        float(f.get("abr") or f.get("tbr") or 0.0),
                    ),
                    reverse=True,
                )
                stream_url = str(audio_fmts[0].get("url") or "").strip()
        return stream_url

    try:
        py_exe = _resolve_python_for_ytdlp()
        if not py_exe:
            return False, "", "Не найден Python для запуска yt-dlp."
        cmd = [
            py_exe, "-m", "yt_dlp",
            "--dump-single-json",
            "--no-playlist",
            "--no-warnings",
            "--quiet",
            "--socket-timeout", "12",
            "-f", "bestaudio[ext=m4a][protocol!*=m3u8]/bestaudio[ext=mp3][protocol!*=m3u8]/bestaudio[protocol!*=m3u8]/bestaudio/best",
            target,
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=22,
            creationflags=_subprocess_no_window_flags(),
        )
        if proc.returncode == 0 and proc.stdout.strip():
            info = json.loads(proc.stdout.strip().splitlines()[-1])
            if isinstance(info, dict) and "entries" in info and info["entries"]:
                info = info["entries"][0]
            if isinstance(info, dict):
                stream_url = _pick_url_from_info(info)
                if stream_url:
                    with _STREAM_CACHE_LOCK:
                        _STREAM_URL_CACHE[target] = (now, stream_url)
                    return True, stream_url, ""
        return False, "", (proc.stderr or "Не удалось получить прямую ссылку на аудиопоток.").strip()[:240]
    except Exception as exc:
        logger.warning("yt-dlp stream resolve failed for %s: %s", target, exc)
        return False, "", f"Ошибка извлечения аудиопотока: {exc}"


def invalidate_ytdlp_stream_cache(url_or_query: str = "") -> None:
    """Удаляет устаревшую/битую ссылку из кэша потоков yt-dlp."""
    key = str(url_or_query or "").strip()
    with _STREAM_CACHE_LOCK:
        if key:
            _STREAM_URL_CACHE.pop(key, None)
        else:
            _STREAM_URL_CACHE.clear()


def download_audio_to_temp_cache(target_url_or_query: str, track_id: str = "") -> Tuple[bool, str, str]:
    """Скачивает проблемный поток в локальный временный кэш через изолированный подпроцесс yt-dlp.

    Изоляция в отдельном процессе полностью устраняет краш python314.dll + 0xb2a37
    во время сборки мусора (Garbage-collecting) внутри yt_dlp.traverse_obj.
    """
    target = str(target_url_or_query or "").strip()
    if not target:
        return False, "", "Пустой источник."
    try:
        import hashlib
        import tempfile

        cache_dir = Path(tempfile.gettempdir()) / "noira_stream_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha1(f"{track_id}|{target}".encode("utf-8", errors="ignore")).hexdigest()[:16]

        for ext in ("m4a", "mp3", "webm", "ogg", "opus"):
            existing = cache_dir / f"{digest}.{ext}"
            if existing.exists() and existing.stat().st_size > 16384:
                return True, str(existing), ""

        # Ограничиваем размер кэша до 20 последних файлов
        try:
            files = sorted(cache_dir.glob("*.*"), key=lambda p: p.stat().st_mtime)
            for old_f in files[:-20]:
                try:
                    old_f.unlink()
                except Exception:
                    pass
        except Exception:
            pass

        py_exe = _resolve_python_for_ytdlp()
        if not py_exe:
            return False, "", "Не найден Python для запуска yt-dlp."

        out_tpl = str(cache_dir / f"{digest}.%(ext)s")
        cmd = [
            py_exe, "-m", "yt_dlp",
            "-f", "bestaudio[ext=m4a]/bestaudio[ext=mp3]/bestaudio/best",
            "-o", out_tpl,
            "--no-playlist",
            "--no-warnings",
            "--quiet",
            "--max-filesize", "30M",
            "--socket-timeout", "15",
            target,
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
            creationflags=_subprocess_no_window_flags(),
        )

        for cand in cache_dir.glob(f"{digest}.*"):
            if cand.suffix.lower() not in (".part", ".ytdl") and cand.exists() and cand.stat().st_size > 4096:
                return True, str(cand), ""

        err_msg = (proc.stderr or "").strip()[:240]
        return False, "", err_msg or "Не удалось закэшировать аудиофайл."
    except Exception as exc:
        logger.warning("download_audio_to_temp_cache failed for %s: %s", target, exc)
        return False, "", str(exc)


def _pick_best_thumb(entry: Dict[str, Any]) -> str:
    thumb = str(entry.get("thumbnail") or "").strip()
    if thumb:
        return thumb
    thumbs = entry.get("thumbnails")
    if isinstance(thumbs, list) and thumbs:
        for item in reversed(thumbs):
            if isinstance(item, dict) and item.get("url"):
                return str(item["url"]).strip()
    return ""


_ANON_YM_LOCK = threading.Lock()
_ANON_YM_CLIENT: Any = None


def _get_anonymous_ym_client() -> Any:
    global _ANON_YM_CLIENT
    with _ANON_YM_LOCK:
        if _ANON_YM_CLIENT is not None:
            return _ANON_YM_CLIENT
        try:
            from yandex_music import Client

            _ANON_YM_CLIENT = Client().init()
        except Exception as exc:
            logger.debug("Anonymous YM client init failed: %s", exc)
            _ANON_YM_CLIENT = None
        return _ANON_YM_CLIENT


def _search_yandex_sync(ym_service: Any, query: str) -> Tuple[List[TrackMeta], List[ArtistSearchResult]]:
    tracks: List[TrackMeta] = []
    artists: List[ArtistSearchResult] = []

    client = None
    ym_lock = getattr(ym_service, "_lock", None) if ym_service is not None else None
    if ym_service is not None:
        client = getattr(ym_service, "_client", None)
        if client is None and callable(getattr(ym_service, "_ensure_client", None)):
            try:
                client, _err = ym_service._ensure_client()
            except Exception as exc:
                logger.debug("YM _ensure_client failed during search: %s", exc)
                client = None

    if client is None:
        client = _get_anonymous_ym_client()
    if client is None:
        return tracks, artists

    try:
        if ym_lock is not None and ym_service is not None and client is getattr(ym_service, "_client", None):
            with ym_lock:
                res = client.search(query, type_="all", nocorrect=False)
        else:
            res = client.search(query, type_="all", nocorrect=False)
        if res is None:
            return tracks, artists

        artists_obj = getattr(res, "artists", None)
        for art in (getattr(artists_obj, "results", None) or [])[:8]:
            aid = str(getattr(art, "id", "") or "").strip()
            name = str(getattr(art, "name", "") or "").strip()
            if not name:
                continue
            cover_obj = getattr(art, "cover", None)
            cover_uri = str(getattr(cover_obj, "uri", "") or "").strip()
            cover_url = _format_cover_url(cover_uri, "200x200") if cover_uri else ""
            artists.append(
                ArtistSearchResult(
                    id=aid or name,
                    name=name,
                    cover_url=cover_url,
                    source_type="yandex",
                )
            )

        tracks_obj = getattr(res, "tracks", None)
        for tr in (getattr(tracks_obj, "results", None) or [])[:12]:
            tid = str(getattr(tr, "id", "") or "").strip()
            title = str(getattr(tr, "title", "") or "").strip()
            if not tid or not title:
                continue
            art_names = [str(getattr(a, "name", "") or "").strip() for a in (getattr(tr, "artists", None) or [])]
            art_names = [a for a in art_names if a]
            artist_str = ", ".join(art_names) if art_names else "Неизвестный исполнитель"
            albums = getattr(tr, "albums", None) or []
            album_title = str(getattr(albums[0], "title", "") or "").strip() if albums else ""
            dur_ms = int(getattr(tr, "duration_ms", 0) or 0)
            cover_uri = str(getattr(tr, "cover_uri", "") or "").strip()
            if not cover_uri and albums:
                cover_uri = str(getattr(albums[0], "cover_uri", "") or "").strip()
            cover_url = _format_cover_url(cover_uri, "400x400") if cover_uri else ""
            tracks.append(
                TrackMeta(
                    id=tid,
                    title=title,
                    artists=art_names,
                    artist_str=artist_str,
                    album_title=album_title,
                    duration_ms=dur_ms,
                    cover_uri=cover_uri,
                    cover_url=cover_url,
                    source_type="yandex",
                    lyrics_available=bool(getattr(getattr(tr, "lyrics_info", None), "has_available_sync_lyrics", False)),
                )
            )
    except Exception as exc:
        logger.debug("Yandex search error: %s", exc)
    return tracks, artists


def _search_ytdlp_sync(search_expr: str, source_type: str, limit: int = 10) -> List[TrackMeta]:
    tracks: List[TrackMeta] = []
    try:
        py_exe = _resolve_python_for_ytdlp()
        if not py_exe:
            return tracks
        cmd = [
            py_exe, "-m", "yt_dlp",
            "--dump-single-json",
            "--flat-playlist",
            "--no-warnings",
            "--quiet",
            "--ignore-errors",
            "--socket-timeout", "5",
            "--retries", "0",
            "--extractor-retries", "0",
            search_expr,
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=16,
            creationflags=_subprocess_no_window_flags(),
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return tracks
        info = json.loads(proc.stdout.strip().splitlines()[-1])
        entries = (info or {}).get("entries") or []
        for idx, entry in enumerate(entries):
            if not isinstance(entry, dict):
                continue
            title = str(entry.get("title") or "").strip()
            if not title or title == "[Deleted video]" or title == "[Private video]":
                continue
            raw_url = str(entry.get("webpage_url") or entry.get("url") or "").strip()
            if not raw_url:
                continue
            if source_type == "youtube" and not raw_url.startswith("http"):
                raw_url = f"https://www.youtube.com/watch?v={raw_url}"
            artist = str(entry.get("uploader") or entry.get("channel") or entry.get("artist") or "").strip()
            if not artist and " - " in title:
                parts = title.split(" - ", 1)
                artist = parts[0].strip()
                title = parts[1].strip()
            if not artist:
                artist = "SoundCloud" if source_type == "soundcloud" else "YouTube Music"
            dur_sec = float(entry.get("duration") or 0.0)
            dur_ms = int(dur_sec * 1000) if dur_sec > 0 else 0
            tid = str(entry.get("id") or f"{source_type}_{idx}_{hash(raw_url)}")
            cover_url = _pick_best_thumb(entry)
            tracks.append(
                TrackMeta(
                    id=f"{source_type}:{tid}",
                    title=title,
                    artists=[artist],
                    artist_str=artist,
                    duration_ms=dur_ms,
                    cover_url=cover_url,
                    source_type=source_type,
                    stream_entry=raw_url,
                )
            )
            if len(tracks) >= limit:
                break
    except Exception as exc:
        logger.debug("%s search failed: %s", source_type, exc)
    return tracks


def _search_local_sync(store: Any, query: str) -> List[TrackMeta]:
    tracks: List[TrackMeta] = []
    if store is None:
        return tracks
    q_low = query.strip().lower()
    if not q_low:
        return tracks

    seen: Set[str] = set()
    try:
        from yandex_music_importer import get_track_display_title, is_stream_entry

        playlists = getattr(store, "playlists", {}) or {}
        for _pl_name, items in playlists.items():
            for raw in items or []:
                raw_s = str(raw or "").strip()
                if not raw_s or raw_s in seen or is_stream_entry(raw_s):
                    continue
                disp = get_track_display_title(raw_s)
                if q_low in disp.lower() or q_low in Path(raw_s).stem.lower():
                    seen.add(raw_s)
                    artist_str = "Локальный файл"
                    title = disp
                    if " - " in disp:
                        a, t = disp.split(" - ", 1)
                        artist_str = a.strip() or artist_str
                        title = t.strip() or title
                    tracks.append(
                        TrackMeta(
                            id=f"local:{raw_s}",
                            title=title,
                            artists=[artist_str],
                            artist_str=artist_str,
                            source_type="local",
                            local_path=raw_s,
                        )
                    )
                    if len(tracks) >= 15:
                        return tracks
    except Exception as exc:
        logger.debug("Local search failed: %s", exc)
    return tracks


class _SearchWorkerSignals(QObject):
    done = Signal(int, str, list, list)


class _ProviderSearchRunnable(QRunnable):
    def __init__(
        self,
        gen_id: int,
        source_key: str,
        query: str,
        ym_service: Any,
        store: Any,
        result_q: Optional["queue.SimpleQueue[tuple]"] = None,
    ) -> None:
        super().__init__()
        self.gen_id = gen_id
        self.source_key = source_key
        self.query = query
        self.ym_service = ym_service
        self.store = store
        self._result_q = result_q
        self.signals = _SearchWorkerSignals()

    def run(self) -> None:
        tracks: List[TrackMeta] = []
        artists: List[ArtistSearchResult] = []
        try:
            eff_query = resolve_spotify_track_query(self.query)
            if self.source_key == "yandex":
                tracks, artists = _search_yandex_sync(self.ym_service, eff_query)
            elif self.source_key == "soundcloud":
                tracks = _search_ytdlp_sync(f"scsearch10:{eff_query}", "soundcloud", limit=10)
            elif self.source_key == "youtube":
                tracks = _search_ytdlp_sync(f"ytsearch8:{eff_query} audio", "youtube", limit=8)
            elif self.source_key == "local":
                tracks = _search_local_sync(self.store, eff_query)
        except Exception as exc:
            logger.debug("Search worker (%s) error: %s", self.source_key, exc)
        if self._result_q is not None:
            self._result_q.put(("search", (self.gen_id, self.source_key, tracks, artists)))
        else:
            self.signals.done.emit(self.gen_id, self.source_key, tracks, artists)


class _CoverFetchSignals(QObject):
    loaded = Signal(str, bytes)


class _CoverFetchRunnable(QRunnable):
    def __init__(self, url: str, result_q: Optional["queue.SimpleQueue[tuple]"] = None) -> None:
        super().__init__()
        self.url = url
        self._result_q = result_q
        self.signals = _CoverFetchSignals()

    def run(self) -> None:
        try:
            import requests

            resp = requests.get(self.url, timeout=8, headers={"User-Agent": "NoiraLimai/5.0"})
            if resp.status_code == 200 and resp.content:
                if self._result_q is not None:
                    self._result_q.put(("cover", (self.url, resp.content)))
                else:
                    self.signals.loaded.emit(self.url, resp.content)
        except Exception:
            pass


class MultiSourceMusicSearch(QObject):
    """Асинхронный параллельный поиск по Яндекс.Музыке, SoundCloud, YouTube Music и локальным файлам."""

    results_ready = Signal(int, str, list, list)  # (gen_id, source_key, tracks, artists)
    search_finished = Signal(int)                  # (gen_id)
    cover_loaded = Signal(str, bytes)              # (cover_url, image_bytes)

    ALL_SOURCES = ("yandex", "soundcloud", "youtube", "local")

    def __init__(
        self,
        ym_service: Any = None,
        store: Any = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.ym_service = ym_service
        self.store = store
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(6)
        self._gen_id = 0
        self._pending_sources: Set[str] = set()
        self._cover_cache: Dict[str, bytes] = {}
        self._inflight_covers: Set[str] = set()
        self._active_runnables: List[QRunnable] = []
        # Потокобезопасная очередь: воркеры QThreadPool никогда не вызывают Signal.emit() напрямую
        self._result_q: "queue.SimpleQueue[tuple]" = queue.SimpleQueue()
        from PySide6.QtCore import QCoreApplication, QTimer
        self._drain_timer: Optional[QTimer] = None
        if QCoreApplication.instance() is not None:
            self._drain_timer = QTimer(self)
            self._drain_timer.setInterval(20)
            self._drain_timer.timeout.connect(self._drain_results)
            self._drain_timer.start()

    def _drain_results(self) -> None:
        for _ in range(16):
            try:
                kind, payload = self._result_q.get_nowait()
            except queue.Empty:
                break
            try:
                if kind == "search":
                    gen_id, source_key, tracks, artists = payload
                    self._on_worker_done(gen_id, source_key, tracks, artists)
                elif kind == "cover":
                    url, data = payload
                    self._on_cover_fetched(url, data)
            except Exception as exc:
                logger.debug("MultiSourceMusicSearch drain error: %s", exc)

    def set_services(self, ym_service: Any = None, store: Any = None) -> None:
        if ym_service is not None:
            self.ym_service = ym_service
        if store is not None:
            self.store = store

    def search(self, query: str, source_filter: str = "all") -> int:
        clean = str(query or "").strip()
        self._gen_id += 1
        gen = self._gen_id
        if not clean:
            self._pending_sources.clear()
            self.search_finished.emit(gen)
            return gen

        if source_filter in self.ALL_SOURCES:
            sources = (source_filter,)
        else:
            sources = self.ALL_SOURCES

        self._pending_sources = set(sources)

        for src in sources:
            runnable = _ProviderSearchRunnable(gen, src, clean, self.ym_service, self.store, result_q=self._result_q)
            runnable.setAutoDelete(False)
            self._active_runnables.append(runnable)
            self._pool.start(runnable)
        return gen

    def _on_worker_done(self, gen_id: int, source_key: str, tracks: list, artists: list) -> None:
        self._active_runnables = [
            r for r in self._active_runnables
            if not (getattr(r, "gen_id", None) == gen_id and getattr(r, "source_key", None) == source_key)
        ]
        if gen_id != self._gen_id:
            return
        self._pending_sources.discard(source_key)
        self.results_ready.emit(gen_id, source_key, tracks, artists)
        if not self._pending_sources:
            self.search_finished.emit(gen_id)

    def get_cached_cover(self, url: str) -> Optional[bytes]:
        return self._cover_cache.get(str(url or "").strip())

    def request_cover(self, url: str) -> None:
        clean = str(url or "").strip()
        if not clean or not clean.startswith("http"):
            return
        if clean in self._cover_cache:
            self.cover_loaded.emit(clean, self._cover_cache[clean])
            return
        if clean in self._inflight_covers:
            return
        self._inflight_covers.add(clean)
        runnable = _CoverFetchRunnable(clean, result_q=self._result_q)
        self._pool.start(runnable)

    def _on_cover_fetched(self, url: str, data: bytes) -> None:
        self._inflight_covers.discard(url)
        if data:
            if len(self._cover_cache) > 250:
                self._cover_cache.clear()
            self._cover_cache[url] = data
            self.cover_loaded.emit(url, data)


@dataclass
class ArtistAlbumMeta:
    id: str
    title: str
    year: str = ""
    cover_url: str = ""
    track_count: int = 0


class _ArtistCatalogSignals(QObject):
    loaded = Signal(int, dict)


class ArtistCatalogWorker(QRunnable):
    """Фоновый воркер QThreadPool для загрузки дискографии артиста (Яндекс.Музыка + yt-dlp fallback)."""

    def __init__(
        self,
        gen_id: int,
        artist_name: str,
        ym_service: Any = None,
        is_stale: Optional[Callable[[int], bool]] = None,
    ) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self.gen_id = int(gen_id)
        self.artist_name = str(artist_name or "").strip()
        self.ym_service = ym_service
        self._is_stale = is_stale
        self.signals = _ArtistCatalogSignals()

    def _cancelled(self) -> bool:
        return bool(self._is_stale and self._is_stale(self.gen_id))

    def run(self) -> None:
        result: Dict[str, Any] = {
            "name": self.artist_name,
            "artist_id": "",
            "photo_url": "",
            "tracks": [],
            "albums": [],
        }
        if not self.artist_name or self._cancelled():
            self.signals.loaded.emit(self.gen_id, result)
            return

        seen_titles: set[str] = set()
        ym_tracks: List[TrackMeta] = []
        ym_albums: List[ArtistAlbumMeta] = []

        # 1. Источник 1: Яндекс.Музыка
        if self.ym_service is not None and getattr(self.ym_service, "has_token", lambda: False)():
            try:
                client, _ = self.ym_service._ensure_client()
                if client is not None and not self._cancelled():
                    sr = client.search(self.artist_name, type_="artist")
                    artists_res = getattr(getattr(sr, "artists", None), "results", None) or []
                    if artists_res:
                        art_obj = artists_res[0]
                        aid = str(getattr(art_obj, "id", "") or "")
                        result["artist_id"] = aid
                        result["name"] = str(getattr(art_obj, "name", "") or self.artist_name)
                        cov_uri = getattr(getattr(art_obj, "cover", None), "uri", None) or getattr(art_obj, "cover_uri", None)
                        if cov_uri:
                            result["photo_url"] = "https://" + str(cov_uri).replace("%%", "400x400")

                        if aid and not self._cancelled():
                            try:
                                tr_resp = client.artists_tracks(aid, page=0, page_size=25)
                                raw_trs = getattr(tr_resp, "tracks", None) or []
                                for t in raw_trs:
                                    t_title = str(getattr(t, "title", "") or "").strip()
                                    if not t_title:
                                        continue
                                    t_arts = [str(getattr(a, "name", "") or "").strip() for a in (getattr(t, "artists", None) or [])]
                                    t_art_str = ", ".join(a for a in t_arts if a) or result["name"]
                                    albs = getattr(t, "albums", None) or []
                                    alb_title = str(getattr(albs[0], "title", "") or "") if albs else ""
                                    c_uri = str(getattr(t, "cover_uri", "") or "")
                                    if not c_uri and albs:
                                        c_uri = str(getattr(albs[0], "cover_uri", "") or "")
                                    c_url = ("https://" + c_uri.replace("%%", "200x200")) if c_uri else ""
                                    if not result["photo_url"] and c_url:
                                        result["photo_url"] = c_url.replace("200x200", "400x400")
                                    norm_k = t_title.lower()
                                    seen_titles.add(norm_k)
                                    ym_tracks.append(
                                        TrackMeta(
                                            id=str(getattr(t, "id", "") or norm_k),
                                            title=t_title,
                                            artists=[a for a in t_arts if a] or [result["name"]],
                                            artist_str=t_art_str,
                                            album_title=alb_title,
                                            duration_ms=int(getattr(t, "duration_ms", 0) or 0),
                                            cover_uri=c_uri,
                                            cover_url=c_url,
                                            source_type="yandex",
                                        )
                                    )
                            except Exception:
                                pass

                        if aid and not self._cancelled():
                            try:
                                al_resp = client.artists_direct_albums(aid, page=0, page_size=15)
                                raw_albs = getattr(al_resp, "albums", None) or []
                                for al in raw_albs:
                                    al_id = str(getattr(al, "id", "") or "")
                                    al_title = str(getattr(al, "title", "") or "").strip()
                                    if not al_id or not al_title:
                                        continue
                                    ac_uri = str(getattr(al, "cover_uri", "") or "")
                                    ac_url = ("https://" + ac_uri.replace("%%", "200x200")) if ac_uri else ""
                                    ym_albums.append(
                                        ArtistAlbumMeta(
                                            id=al_id,
                                            title=al_title,
                                            year=str(getattr(al, "year", "") or ""),
                                            cover_url=ac_url,
                                            track_count=int(getattr(al, "track_count", 0) or 0),
                                        )
                                    )
                            except Exception:
                                pass
            except Exception as exc:
                logger.debug("YM artist fetch error for %s: %s", self.artist_name, exc)

        # 2. Источник 2: Дополнение через yt-dlp (SoundCloud + YouTube), если треков < 8
        ext_tracks: List[TrackMeta] = []
        if len(ym_tracks) < 8 and not self._cancelled():
            bad_words = ("karaoke", "караоке", "tutorial", "урок", "разбор", "реакция", "cover by", "кавер ")
            art_low = self.artist_name.lower()
            try:
                import yt_dlp
                try:
                    from yandex_music_importer import _ensure_ytdlp_thread_safe
                    _ensure_ytdlp_thread_safe()
                except Exception:
                    pass

                opts = {
                    "quiet": True,
                    "no_warnings": True,
                    "extract_flat": True,
                    "skip_download": True,
                    "socket_timeout": 10,
                }
                with yt_dlp.YoutubeDL(opts) as ydl:
                    for expr, src_tag in (
                        (f"scsearch15:{self.artist_name}", "sc"),
                        (f"ytsearch10:{self.artist_name} audio", "yt"),
                    ):
                        if self._cancelled():
                            break
                        try:
                            info = ydl.extract_info(expr, download=False)
                            for entry in (info.get("entries") or []):
                                if not isinstance(entry, dict):
                                    continue
                                raw_title = str(entry.get("title") or "").strip()
                                url = str(entry.get("url") or entry.get("webpage_url") or "").strip()
                                if not raw_title or not url:
                                    continue
                                low_t = raw_title.lower()
                                if any(bw in low_t for bw in bad_words) and not any(bw in art_low for bw in bad_words):
                                    continue
                                clean_title = raw_title
                                if " - " in raw_title:
                                    parts = raw_title.split(" - ", 1)
                                    if art_low in parts[0].lower():
                                        clean_title = parts[1].strip()
                                norm_k = clean_title.lower()
                                if norm_k in seen_titles:
                                    continue
                                seen_titles.add(norm_k)
                                thumb = _pick_best_thumb(entry)
                                if not result["photo_url"] and thumb:
                                    result["photo_url"] = thumb
                                dur_s = float(entry.get("duration") or 0)
                                ext_tracks.append(
                                    TrackMeta(
                                        id=f"{src_tag}:{entry.get('id') or len(ext_tracks)}",
                                        title=clean_title,
                                        artists=[self.artist_name],
                                        artist_str=self.artist_name,
                                        duration_ms=int(dur_s * 1000),
                                        cover_url=thumb,
                                        source_type="soundcloud" if src_tag == "sc" else "youtube",
                                        stream_entry=url,
                                    )
                                )
                        except Exception:
                            continue
            except Exception as exc:
                logger.debug("yt-dlp artist supplement error for %s: %s", self.artist_name, exc)

        result["tracks"] = ym_tracks + ext_tracks
        result["albums"] = ym_albums
        if not self._cancelled():
            self.signals.loaded.emit(self.gen_id, result)


class _AlbumTracksSignals(QObject):
    loaded = Signal(int, str, list)


class _AlbumTracksWorker(QRunnable):
    def __init__(self, gen_id: int, album_id: str, ym_service: Any) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self.gen_id = gen_id
        self.album_id = str(album_id or "")
        self.ym_service = ym_service
        self.signals = _AlbumTracksSignals()

    def run(self) -> None:
        tracks: List[TrackMeta] = []
        if self.ym_service is not None and self.album_id:
            try:
                client, _ = self.ym_service._ensure_client()
                if client is not None:
                    alb = client.albums_with_tracks(self.album_id)
                    al_title = str(getattr(alb, "title", "") or "")
                    al_cov = str(getattr(alb, "cover_uri", "") or "")
                    al_cov_url = ("https://" + al_cov.replace("%%", "200x200")) if al_cov else ""
                    for vol in (getattr(alb, "volumes", None) or []):
                        for t in (vol or []):
                            t_arts = [str(getattr(a, "name", "") or "").strip() for a in (getattr(t, "artists", None) or [])]
                            c_uri = str(getattr(t, "cover_uri", "") or al_cov)
                            c_url = ("https://" + c_uri.replace("%%", "200x200")) if c_uri else al_cov_url
                            tracks.append(
                                TrackMeta(
                                    id=str(getattr(t, "id", "") or ""),
                                    title=str(getattr(t, "title", "") or "Без названия"),
                                    artists=[a for a in t_arts if a],
                                    artist_str=", ".join(a for a in t_arts if a),
                                    album_title=al_title,
                                    duration_ms=int(getattr(t, "duration_ms", 0) or 0),
                                    cover_uri=c_uri,
                                    cover_url=c_url,
                                    source_type="yandex",
                                )
                            )
            except Exception:
                pass
        self.signals.loaded.emit(self.gen_id, self.album_id, tracks)


class ArtistCatalogService(QObject):
    """Управляет фоновой загрузкой профиля артиста и треков альбомов с защитой от гонок."""

    catalog_loaded = Signal(int, dict)
    album_tracks_loaded = Signal(int, str, list)

    def __init__(self, ym_service: Any = None, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.ym_service = ym_service
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(3)
        self._gen_id = 0
        self._active_workers: List[QRunnable] = []

    def set_ym_service(self, ym_service: Any) -> None:
        self.ym_service = ym_service

    def load_artist(self, artist_name: str) -> int:
        self._gen_id += 1
        gen = self._gen_id
        w = ArtistCatalogWorker(
            gen_id=gen,
            artist_name=artist_name,
            ym_service=self.ym_service,
            is_stale=lambda g: g != self._gen_id,
        )
        w.signals.loaded.connect(self._on_loaded)
        self._active_workers.append(w)
        self._pool.start(w)
        return gen

    def load_album_tracks(self, album_id: str) -> int:
        self._gen_id += 1
        gen = self._gen_id
        w = _AlbumTracksWorker(gen, album_id, self.ym_service)
        w.signals.loaded.connect(self._on_album_loaded)
        self._active_workers.append(w)
        self._pool.start(w)
        return gen

    def _on_loaded(self, gen_id: int, data: dict) -> None:
        if gen_id == self._gen_id:
            self.catalog_loaded.emit(gen_id, data)

    def _on_album_loaded(self, gen_id: int, album_id: str, tracks: list) -> None:
        if gen_id == self._gen_id:
            self.album_tracks_loaded.emit(gen_id, album_id, tracks)
