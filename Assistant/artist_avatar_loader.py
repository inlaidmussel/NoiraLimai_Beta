"""
Assistant/artist_avatar_loader.py — Надёжный асинхронный загрузчик реальных фото-аватарок исполнителей.

Приоритет источников:
1. Локальный кэш на диске `data/music_cache/avatars/<sha1>.jpg` (мгновенно).
2. Yandex Music API (`cover.uri` / `og_image`, `%%` -> `200x200`, авто-префикс `https://`).
3. Публичный Deezer API без ключей (`https://api.deezer.com/search/artist?q=...` -> `picture_medium` / `picture_big`).

Потокобезопасность:
- Загрузка происходит в фоновом пуле потоков.
- В рабочий поток передаются только байты; `QPixmap` создаётся строго в GUI-потоке перед эмитом `avatar_loaded(str, QPixmap)`.
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import threading
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal
from PySide6.QtGui import QPixmap

_UA = "NoiraLimai/5.0 (NoiraMusic AvatarLoader)"
_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_AVATAR_CACHE_DIR = _ROOT / "data" / "music_cache" / "avatars"


def normalize_cover_url(uri_or_url: str, size: str = "200x200") -> str:
    """Превращает `cover.uri` / `og_image` в рабочий `https://` URL с нужным размером."""
    raw = str(uri_or_url or "").strip()
    if not raw:
        return ""
    raw = raw.replace("%%", size)
    if raw.startswith("//"):
        return "https:" + raw
    if not raw.startswith("http://") and not raw.startswith("https://"):
        return "https://" + raw.lstrip("/")
    return raw


def _artist_key(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip().lower())


def _cache_path_for(cache_dir: Path, artist_name: str) -> Path:
    digest = hashlib.sha1(_artist_key(artist_name).encode("utf-8")).hexdigest()[:20]
    return cache_dir / f"{digest}.jpg"


def _http_get_bytes(url: str, timeout: float = 6.0) -> Optional[bytes]:
    if not url or not url.startswith(("http://", "https://")):
        return None
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if getattr(resp, "status", 200) >= 400:
                return None
            data = resp.read()
            return data if data and len(data) > 512 else None
    except Exception:
        return None


def _fetch_deezer_avatar_url(artist_name: str, timeout: float = 5.0) -> str:
    """Публичный поиск фото артиста через Deezer API (без ключей и токенов)."""
    candidates: List[str] = [artist_name.strip()]
    # Если имя составное ("Miyagi & Эндшпиль"), при пустом ответе пробуем основного исполнителя
    for sep in ("&", ",", "feat.", "ft.", " x ", " X "):
        if sep in artist_name:
            head = artist_name.split(sep, 1)[0].strip()
            if head and head not in candidates:
                candidates.append(head)
            break

    for q in candidates:
        if not q:
            continue
        url = "https://api.deezer.com/search/artist?limit=3&q=" + urllib.parse.quote(q)
        raw = _http_get_bytes(url, timeout=timeout)
        if not raw:
            continue
        try:
            payload = json.loads(raw.decode("utf-8", errors="ignore"))
            items = payload.get("data") or []
            for item in items:
                pic = (
                    item.get("picture_big")
                    or item.get("picture_medium")
                    or item.get("picture")
                    or ""
                )
                if pic and "artist//250x250" not in pic and "d41d8cd98f00b204e9800998ecf8427e" not in pic:
                    return str(pic)
        except Exception:
            continue
    return ""


def _fetch_yandex_avatar_url(ym_service: Any, artist_name: str) -> str:
    """Источник 1: Yandex Music API (`cover.uri` / `og_image`)."""
    if ym_service is None:
        return ""
    client = getattr(ym_service, "_client", None)
    if client is None:
        return ""
    lock = getattr(ym_service, "_api_lock", None)
    try:
        if lock is not None:
            with lock:
                res = client.search(artist_name, type_="artist", nocorrect=True)
        else:
            res = client.search(artist_name, type_="artist", nocorrect=True)
        artists_res = getattr(res, "artists", None)
        results = getattr(artists_res, "results", None) or []
        if not results:
            return ""
        first = results[0]
        cover = getattr(first, "cover", None)
        uri = (getattr(cover, "uri", None) if cover is not None else None) or getattr(first, "og_image", None)
        return normalize_cover_url(uri, "200x200") if uri else ""
    except Exception:
        return ""


class ArtistAvatarLoader(QObject):
    """Асинхронный загрузчик и кэш круглых аватарок артистов для WaveArcWheel и MusicSidebar."""

    avatar_loaded = Signal(str, QPixmap)   # (artist_name, QPixmap) — всегда в GUI-потоке
    _raw_ready = Signal(str, bytes)        # внутренний мост worker -> GUI

    def __init__(
        self,
        ym_service: Any = None,
        cache_dir: Optional[Path] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.ym_service = ym_service
        self.cache_dir = Path(cache_dir) if cache_dir is not None else DEFAULT_AVATAR_CACHE_DIR
        self._mem_cache: Dict[str, QPixmap] = {}
        self._inflight: Set[str] = set()
        self._failed_keys: Set[str] = set()
        self._lock = threading.Lock()
        self._sem = threading.Semaphore(4)
        # Потокобезопасная очередь: фоновые threading.Thread НИКОГДА не вызывают Signal.emit() напрямую
        # (в Python 3.14 + PySide6 6.12 это ломает refcount/GC -> 0xc0000005 python314.dll+0xb2a37)
        self._raw_q: "queue.SimpleQueue[tuple[str, bytes]]" = queue.SimpleQueue()
        self._raw_timer: Optional[QTimer] = None
        if QCoreApplication.instance() is not None:
            self._raw_timer = QTimer(self)
            self._raw_timer.setInterval(25)
            self._raw_timer.timeout.connect(self._drain_raw_queue)
            self._raw_timer.start()
        self._raw_ready.connect(self._on_raw_ready)

    def _drain_raw_queue(self) -> None:
        for _ in range(16):
            try:
                artist_name, data = self._raw_q.get_nowait()
            except queue.Empty:
                break
            try:
                self._on_raw_ready(artist_name, data)
            except Exception:
                pass

    def set_ym_service(self, ym_service: Any) -> None:
        self.ym_service = ym_service

    def get_cached(self, artist_name: str) -> Optional[QPixmap]:
        """Мгновенно возвращает аватар из памяти или с диска, если он уже есть."""
        key = _artist_key(artist_name)
        if not key:
            return None
        pm = self._mem_cache.get(key)
        if pm is not None and not pm.isNull():
            return pm
        path = _cache_path_for(self.cache_dir, artist_name)
        if path.exists() and path.stat().st_size > 512:
            try:
                data = path.read_bytes()
                loaded = QPixmap()
                if loaded.loadFromData(data) and not loaded.isNull():
                    self._mem_cache[key] = loaded
                    return loaded
            except Exception:
                pass
        return None

    def request(self, artist_name: str, *, hint_url: str = "", force: bool = False) -> Optional[QPixmap]:
        """Возвращает готовый QPixmap сразу, либо запускает фоновую загрузку (Yandex -> Deezer)."""
        clean = (artist_name or "").strip()
        key = _artist_key(clean)
        if not key:
            return None

        if not force:
            cached = self.get_cached(clean)
            if cached is not None:
                return cached

        with self._lock:
            if key in self._inflight:
                return None
            if not force and key in self._failed_keys:
                return None
            self._inflight.add(key)

        norm_hint = normalize_cover_url(hint_url, "200x200") if hint_url else ""

        def _worker() -> None:
            data: Optional[bytes] = None
            with self._sem:
                try:
                    # 1. Явный hint URL (например cover.uri из трека или объекта артиста)
                    if norm_hint:
                        data = _http_get_bytes(norm_hint, timeout=6.0)

                    # 2. Источник 1: Yandex Music API
                    if not data:
                        ym_url = _fetch_yandex_avatar_url(self.ym_service, clean)
                        if ym_url:
                            data = _http_get_bytes(ym_url, timeout=6.0)

                    # 3. Источник 2: Публичный Deezer API (фоллбэк без ключей)
                    if not data:
                        dz_url = _fetch_deezer_avatar_url(clean, timeout=6.0)
                        if dz_url:
                            data = _http_get_bytes(dz_url, timeout=6.0)

                    if data:
                        try:
                            self.cache_dir.mkdir(parents=True, exist_ok=True)
                            target = _cache_path_for(self.cache_dir, clean)
                            tmp = target.with_suffix(".jpg.tmp")
                            tmp.write_bytes(data)
                            os.replace(tmp, target)
                        except Exception:
                            pass
                        self._raw_q.put((clean, data))
                        return
                except Exception:
                    pass
                finally:
                    with self._lock:
                        self._inflight.discard(key)
                        if not data:
                            self._failed_keys.add(key)

        threading.Thread(target=_worker, daemon=True, name=f"noira-avatar-{key[:12]}").start()
        return None

    def _on_raw_ready(self, artist_name: str, data: bytes) -> None:
        key = _artist_key(artist_name)
        pm = QPixmap()
        if not data or not pm.loadFromData(data) or pm.isNull():
            return
        self._mem_cache[key] = pm
        self._failed_keys.discard(key)
        self.avatar_loaded.emit(artist_name, pm)
