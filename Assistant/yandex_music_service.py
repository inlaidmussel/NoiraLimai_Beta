"""
Assistant/yandex_music_service.py — Сервис интеграции с API Яндекс.Музыки для NoiraMusic.

Возможности:
- Потокобезопасное хранение OAuth-токена, качества потока и настроек «Моей волны»
  в выделенном файле `Assistant/yandex_music_config.json` (`YandexTokenStore`).
- Синхронная обёртка над `yandex_music.Client`, выполняемая в собственном `QThreadPool`
  через `_FnWorker(QRunnable)` без блокировки UI-потока PySide6 и без проблем с Python 3.14.
- Авторизация и валидация аккаунта, загрузка коллекции («Мне нравится» и плейлисты).
- Поток «Моя волна» (`user:onyourwave`): получение батчей, пагинация по `queue`,
  настройка параметров `rotor_station_settings2` и отправка телеметрии/фидбека.
- Разрешение прямых аудиопотоков (`high` / `medium` / `low` с 600s TTL-кэшем и безопасной
  обработкой `flac` с `bitrate_in_kbps=0`), загрузка текстов (LRC/TEXT/Supplement)
  и фоновая предзагрузка обложек (память LRU + дисковый кэш `Assistant/music_cache/covers/`).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import os
import queue
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import requests
from PySide6.QtCore import QCoreApplication, QObject, QRunnable, QThreadPool, QTimer, Signal

logger = logging.getLogger("YandexMusicService")

ASSISTANT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = ASSISTANT_DIR.parent
YANDEX_MUSIC_CONFIG_PATH = ASSISTANT_DIR / "yandex_music_config.json"
DEFAULT_COVER_CACHE_DIR = ASSISTANT_DIR / "music_cache" / "covers"

DEFAULT_STATION_ID = "user:onyourwave"
STREAM_URL_TTL_SEC = 600.0
_MAX_STREAM_CACHE_ENTRIES = 256
_MAX_TRACK_CACHE_ENTRIES = 500
_MAX_COVER_MEM_ENTRIES = 200

VALID_STREAM_QUALITIES = ("high", "medium", "low")
VALID_MOOD_ENERGY = ("all", "fun", "active", "calm", "sad")
VALID_DIVERSITY = ("default", "favorite", "popular", "discover")
VALID_LANGUAGE = ("any", "russian", "not-russian")

_LRC_TIMESTAMP_RE = re.compile(r"\[\d{1,2}:\d{2}(?:[.:]\d{1,3})?\]\s*")
_LRC_META_LINE_RE = re.compile(r"^\[(?:ar|ti|al|by|au|length|offset|re|ve):.*\]$", re.IGNORECASE)


def mask_token(token: str) -> str:
    """Возвращает замаскированный токен для безопасного логирования."""
    clean = str(token or "").strip()
    if not clean:
        return "<empty>"
    if len(clean) <= 8:
        return "***"
    return f"{clean[:3]}...{clean[-4:]}"


def _normalize_quality(quality: Optional[str]) -> str:
    q = str(quality or "high").strip().lower()
    return q if q in VALID_STREAM_QUALITIES else "high"


def _strip_lrc_timestamps(raw_text: str) -> str:
    """Очищает LRC-разметку [mm:ss.xx] и служебные теги [ar:...] в читаемый текст."""
    if not raw_text:
        return ""
    lines: List[str] = []
    for raw_line in raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        stripped = raw_line.strip()
        if stripped and _LRC_META_LINE_RE.match(stripped):
            continue
        cleaned = _LRC_TIMESTAMP_RE.sub("", raw_line).strip()
        lines.append(cleaned)
    # Убираем лишние пустые строки в начале и конце
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines).strip()


def _format_cover_url(uri: str, size: str = "400x400") -> str:
    raw = str(uri or "").strip()
    if not raw:
        return ""
    if "%%" in raw:
        raw = raw.replace("%%", size)
    if raw.startswith("http://") or raw.startswith("https://"):
        return raw
    return f"https://{raw.lstrip('/')}"


def _base_track_id(track_id: str) -> str:
    raw = str(track_id or "").strip()
    if ":" in raw:
        return raw.split(":", 1)[0].strip()
    return raw


@dataclass
class TrackMeta:
    id: str
    title: str
    artists: List[str] = field(default_factory=list)
    artist_str: str = ""
    album_title: str = ""
    duration_ms: int = 0
    cover_uri: str = ""
    cover_url: str = ""
    source_type: str = "yandex"  # "yandex" | "ymstream" | "local"
    local_path: str = ""
    stream_entry: str = ""
    liked: bool = False
    batch_id: str = ""
    station_id: str = ""
    lyrics_available: bool = False
    version: str = ""
    artist_ids: List[str] = field(default_factory=list)
    album_id: str = ""
    genre: str = ""
    year: int = 0
    lyrics_lang: str = ""
    score_breakdown: Optional[Dict[str, Any]] = None


@dataclass
class PlaylistMeta:
    kind: str
    owner_uid: str
    title: str
    track_count: int = 0
    cover_url: str = ""
    is_likes: bool = False


@dataclass
class WaveSettings:
    mood_energy: str = "all"  # "all" | "fun" | "active" | "calm" | "sad"
    diversity: str = "default"  # "default" | "favorite" | "popular" | "discover"
    language: str = "any"  # "any" | "russian" | "not-russian"

    def normalized(self) -> "WaveSettings":
        mood = str(self.mood_energy or "all").strip().lower()
        div = str(self.diversity or "default").strip().lower()
        lang = str(self.language or "any").strip().lower()
        return WaveSettings(
            mood_energy=mood if mood in VALID_MOOD_ENERGY else "all",
            diversity=div if div in VALID_DIVERSITY else "default",
            language=lang if lang in VALID_LANGUAGE else "any",
        )

    def to_dict(self) -> Dict[str, str]:
        norm = self.normalized()
        return {
            "mood_energy": norm.mood_energy,
            "diversity": norm.diversity,
            "language": norm.language,
        }

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "WaveSettings":
        if not isinstance(data, dict):
            return cls()
        return cls(
            mood_energy=str(data.get("mood_energy", "all") or "all"),
            diversity=str(data.get("diversity", "default") or "default"),
            language=str(data.get("language", "any") or "any"),
        ).normalized()


class YandexTokenStore:
    """Потокобезопасное хранилище OAuth-токена и настроек NoiraMusic."""

    def __init__(self, config_path: Optional[Path] = None) -> None:
        self.config_path = Path(config_path) if config_path else YANDEX_MUSIC_CONFIG_PATH
        self._lock = threading.RLock()
        self._api_lock = threading.RLock()
        self._data: Dict[str, Any] = self._default_data()
        self.load()

    @staticmethod
    def _default_data() -> Dict[str, Any]:
        return {
            "oauth_token": "",
            "stream_quality": "high",
            "wave_settings": WaveSettings().to_dict(),
            "account_name": "",
            "account_login": "",
            "status": "not_configured",
            "last_sync": "",
        }

    def _normalize_data(self, raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        base = self._default_data()
        if not isinstance(raw, dict):
            return base
        token = raw.get("oauth_token", "")
        base["oauth_token"] = str(token).strip() if token is not None else ""
        base["stream_quality"] = _normalize_quality(raw.get("stream_quality", "high"))
        base["wave_settings"] = WaveSettings.from_dict(raw.get("wave_settings")).to_dict()
        base["account_name"] = str(raw.get("account_name", "") or "").strip()
        base["account_login"] = str(raw.get("account_login", "") or "").strip()
        base["status"] = str(raw.get("status", "not_configured") or "not_configured").strip()
        base["last_sync"] = str(raw.get("last_sync", "") or "").strip()
        return base

    def load(self) -> Dict[str, Any]:
        with self._lock:
            if self.config_path.exists():
                try:
                    raw = json.loads(self.config_path.read_text(encoding="utf-8"))
                    self._data = self._normalize_data(raw)
                    return json.loads(json.dumps(self._data))
                except Exception as exc:
                    logger.warning(f"Ошибка чтения {self.config_path}: {exc}")
            self._data = self._default_data()
            return json.loads(json.dumps(self._data))

    def save(self, data: Optional[Dict[str, Any]] = None) -> bool:
        with self._lock:
            if data is not None:
                self._data = self._normalize_data(data)
            try:
                self.config_path.parent.mkdir(parents=True, exist_ok=True)
                self.config_path.write_text(
                    json.dumps(self._data, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                return True
            except Exception as exc:
                logger.warning(f"Ошибка сохранения {self.config_path}: {exc}")
                return False

    def get_token(self) -> str:
        with self._lock:
            cfg_token = str(self._data.get("oauth_token", "") or "").strip()
            if cfg_token:
                return cfg_token
        return str(os.environ.get("YANDEX_MUSIC_TOKEN", "") or "").strip()

    def set_token(self, token: str) -> None:
        clean = str(token or "").strip()
        with self._lock:
            self._data["oauth_token"] = clean
            if not clean:
                self._data["account_name"] = ""
                self._data["account_login"] = ""
                self._data["status"] = "not_configured"
                self._data["last_sync"] = ""
            elif self._data.get("status") == "not_configured":
                self._data["status"] = "configured"
            self.save()

    def clear_token(self) -> None:
        with self._lock:
            self._data["oauth_token"] = ""
            self._data["account_name"] = ""
            self._data["account_login"] = ""
            self._data["status"] = "not_configured"
            self._data["last_sync"] = ""
            self.save()

    def get_stream_quality(self) -> str:
        with self._lock:
            return _normalize_quality(self._data.get("stream_quality", "high"))

    def set_stream_quality(self, quality: str) -> str:
        norm = _normalize_quality(quality)
        with self._lock:
            self._data["stream_quality"] = norm
            self.save()
            return norm

    def get_wave_settings(self) -> WaveSettings:
        with self._lock:
            return WaveSettings.from_dict(self._data.get("wave_settings"))

    def set_wave_settings(self, ws: WaveSettings) -> None:
        norm = ws.normalized() if isinstance(ws, WaveSettings) else WaveSettings()
        with self._lock:
            self._data["wave_settings"] = norm.to_dict()
            self.save()

    def set_account_status(
        self,
        *,
        status: str,
        account_name: Optional[str] = None,
        account_login: Optional[str] = None,
        last_sync: Optional[str] = None,
    ) -> None:
        with self._lock:
            self._data["status"] = str(status or "not_configured").strip()
            if account_name is not None:
                self._data["account_name"] = str(account_name).strip()
            if account_login is not None:
                self._data["account_login"] = str(account_login).strip()
            if last_sync is not None:
                self._data["last_sync"] = str(last_sync).strip()
            self.save()


class _FnWorker(QRunnable):
    """Воркер для выполнения синхронной функции в QThreadPool."""

    def __init__(
        self,
        fn: Callable[[], None],
        is_shutting_down: Optional[Callable[[], bool]] = None,
    ) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._fn = fn
        self._is_shutting_down = is_shutting_down

    def run(self) -> None:
        if self._is_shutting_down and self._is_shutting_down():
            return
        try:
            self._fn()
        except Exception as exc:
            logger.debug(f"Ошибка фонового воркера YandexMusicService: {exc}")


def _select_download_info(infos: List[Any], quality: str) -> Optional[Any]:
    """Выбирает оптимальный DownloadInfo по качеству ('high' | 'medium' | 'low').

    В `yandex-music` кодек `flac` часто имеет `bitrate_in_kbps=0`. Чтобы не выбирать
    его случайно как самый низкий битрейт и обеспечить стабильный стриминг в `QtMultimedia`
    на Windows, приоритет отдаётся воспроизводимым кодекам (`mp3` / `aac`), а `flac`
    используется только как резервный вариант, если lossy-варианты отсутствуют.
    """
    if not infos:
        return None
    q = _normalize_quality(quality)

    playable: List[Tuple[int, int, Any]] = []
    flac_fallback: List[Any] = []

    for info in infos:
        codec = str(getattr(info, "codec", "") or "").strip().lower()
        raw_br = getattr(info, "bitrate_in_kbps", 0)
        br = int(raw_br) if isinstance(raw_br, (int, float)) else 0
        if codec == "flac":
            flac_fallback.append(info)
            continue
        codec_pref = 2 if codec == "mp3" else (1 if codec == "aac" else 0)
        playable.append((br, codec_pref, info))

    if not playable:
        return flac_fallback[0] if flac_fallback else None

    positive = [item for item in playable if item[0] > 0]
    pool = positive if positive else playable

    if q == "high":
        best = max(pool, key=lambda x: (x[0], x[1]))
        return best[2]

    if q == "low":
        best = min(pool, key=lambda x: (x[0] if x[0] > 0 else 10**9, -x[1]))
        return best[2]

    # medium (~192 kbps)
    if positive:
        le_192 = [item for item in positive if item[0] <= 192]
        if le_192:
            best = max(le_192, key=lambda x: (x[0], x[1]))
            return best[2]
        gt_192 = [item for item in positive if item[0] > 192]
        if gt_192:
            best = min(gt_192, key=lambda x: (x[0], -x[1]))
            return best[2]
    return pool[0][2]


class YandexMusicService(QObject):
    """Сервис работы с Яндекс.Музыкой: авторизация, коллекция, «Моя волна», потоки и кэш."""

    auth_validated = Signal(bool, str, dict)
    collection_loaded = Signal(bool, list, list, str)
    playlist_tracks_loaded = Signal(str, list, str)
    wave_batch_loaded = Signal(list, str, bool, str, int)
    wave_settings_updated = Signal(bool, object, str)
    track_like_updated = Signal(str, bool, bool)
    lyrics_loaded = Signal(str, str, bool, str)
    cover_ready = Signal(str, bytes)
    stream_url_resolved = Signal(int, str, str, str)
    service_error = Signal(str)

    def __init__(
        self,
        token_store: Optional[YandexTokenStore] = None,
        client_factory: Optional[Callable[[str], Any]] = None,
        parent: Optional[QObject] = None,
        *,
        cover_cache_dir: Optional[Path] = None,
    ) -> None:
        super().__init__(parent)
        self._token_store = token_store or YandexTokenStore()
        self._client_factory = client_factory or self._default_client_factory
        self._cover_cache_dir = Path(cover_cache_dir) if cover_cache_dir else DEFAULT_COVER_CACHE_DIR

        self._lock = threading.RLock()
        self._api_lock = threading.RLock()
        self._client: Any = None
        self._client_token: str = ""
        self._authenticated: bool = False
        self._account_info: Dict[str, Any] = {}
        self._liked_ids: Set[str] = set()

        self._track_obj_cache: OrderedDict[str, Any] = OrderedDict()
        self._stream_cache: Dict[Tuple[str, str], Tuple[str, float]] = {}
        self._cover_mem_cache: OrderedDict[str, bytes] = OrderedDict()
        self._inflight_covers: Set[str] = set()

        self._thread_pool = QThreadPool(self)
        self._thread_pool.setMaxThreadCount(4)
        self._shutting_down = False
        # Потокобезопасная очередь сигналов: воркеры QThreadPool НЕ зовут Signal.emit() с Python-объектами
        # напрямую (защита от GC/refcount краша 0xc0000005 в Python 3.14 + PySide6 6.12)
        self._emit_q: "queue.SimpleQueue[tuple[Any, tuple[Any, ...]]]" = queue.SimpleQueue()
        self._emit_timer: Optional[QTimer] = None
        if QCoreApplication.instance() is not None:
            self._emit_timer = QTimer(self)
            self._emit_timer.setInterval(20)
            self._emit_timer.timeout.connect(self._drain_emit_queue)
            self._emit_timer.start()

    def _drain_emit_queue(self) -> None:
        if self._shutting_down:
            return
        for _ in range(32):
            try:
                sig, args = self._emit_q.get_nowait()
            except queue.Empty:
                break
            try:
                sig.emit(*args)
            except RuntimeError:
                return
            except Exception:
                pass

    @staticmethod
    def _default_client_factory(token: str) -> Any:
        import yandex_music

        return yandex_music.Client(token).init()

    @property
    def token_store(self) -> YandexTokenStore:
        return self._token_store

    def has_token(self) -> bool:
        return bool(self._token_store.get_token())

    def is_authenticated(self) -> bool:
        with self._lock:
            return bool(self._authenticated and self.has_token())

    def get_account_info(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._account_info)

    def _emit_safe(self, sig: Any, *args: Any) -> None:
        if self._shutting_down:
            return
        if (
            threading.current_thread() is not threading.main_thread()
            and self._emit_timer is not None
            and not os.environ.get("PYTEST_CURRENT_TEST")
        ):
            self._emit_q.put((sig, args))
            return
        try:
            sig.emit(*args)
        except RuntimeError:
            pass

    def _submit(self, fn: Callable[[], None]) -> None:
        if self._shutting_down:
            return
        try:
            self._thread_pool.start(_FnWorker(fn, lambda: self._shutting_down))
        except RuntimeError:
            pass

    def _cache_track_obj(self, track_id: str, track_obj: Any) -> None:
        if not track_id or track_obj is None:
            return
        with self._lock:
            for key in (track_id, _base_track_id(track_id)):
                if not key:
                    continue
                if key in self._track_obj_cache:
                    self._track_obj_cache.move_to_end(key)
                self._track_obj_cache[key] = track_obj
            while len(self._track_obj_cache) > _MAX_TRACK_CACHE_ENTRIES:
                self._track_obj_cache.popitem(last=False)

    def _get_cached_track_obj(self, track_id: str) -> Any:
        with self._lock:
            obj = self._track_obj_cache.get(track_id)
            if obj is None:
                obj = self._track_obj_cache.get(_base_track_id(track_id))
            return obj

    def _ensure_client(self) -> Tuple[Optional[Any], str]:
        token = self._token_store.get_token()
        if not token:
            with self._lock:
                self._client = None
                self._client_token = ""
                self._authenticated = False
            return None, "OAuth-токен Яндекс.Музыки не настроен."

        with self._lock:
            if self._client is not None and self._client_token == token:
                return self._client, ""

        try:
            client = self._client_factory(token)
            if getattr(client, "me", None) is None and callable(getattr(client, "init", None)):
                client.init()
            with self._lock:
                self._client = client
                self._client_token = token
                if getattr(getattr(client, "me", None), "account", None) is not None:
                    self._authenticated = True
            return client, ""
        except Exception as exc:
            msg = self._format_api_error(exc, "Не удалось инициализировать клиент Яндекс.Музыки")
            logger.warning(f"Ошибка инициализации клиента ({mask_token(token)}): {msg}")
            return None, msg

    @staticmethod
    def _format_api_error(exc: Exception, default_prefix: str = "Ошибка Яндекс.Музыки") -> str:
        cls_name = type(exc).__name__
        detail = str(exc or "").strip()
        if "Unauthorized" in cls_name or "401" in detail:
            return "Неверный или просроченный OAuth-токен Яндекс.Музыки."
        if "Network" in cls_name or "Timeout" in cls_name or "Connection" in cls_name:
            return f"Сетевая ошибка Яндекс.Музыки: {detail or cls_name}"
        if "NotFound" in cls_name:
            return "Запрошенные данные не найдены в Яндекс.Музыке."
        if detail:
            return f"{default_prefix}: {detail}"
        return f"{default_prefix} ({cls_name})"

    def _extract_account_info(self, client: Any) -> Dict[str, Any]:
        me = getattr(client, "me", None)
        account = getattr(me, "account", None)
        plus = getattr(me, "plus", None)
        if account is None:
            return {}

        uid = getattr(account, "uid", "")
        login = getattr(account, "login", "")
        full_name = getattr(account, "full_name", "")
        display_name = getattr(account, "display_name", "")
        has_plus = getattr(plus, "has_plus", False)

        info = {
            "uid": str(uid) if isinstance(uid, (str, int)) else "",
            "login": str(login) if isinstance(login, str) else "",
            "full_name": str(full_name) if isinstance(full_name, str) else "",
            "display_name": str(display_name) if isinstance(display_name, str) else "",
            "has_plus": bool(has_plus) if isinstance(has_plus, bool) else False,
        }
        info["name"] = info["display_name"] or info["full_name"] or info["login"] or "Пользователь Яндекс.Музыки"
        return info

    def _track_to_meta(
        self,
        track_obj: Any,
        *,
        liked: Optional[bool] = None,
        batch_id: str = "",
        station_id: str = "",
    ) -> Optional[TrackMeta]:
        if track_obj is None:
            return None

        # Если передан TrackShort с уже вложенным .track
        inner = getattr(track_obj, "track", None)
        if inner is not None and not isinstance(getattr(track_obj, "title", None), str):
            track_obj = inner

        raw_tid = getattr(track_obj, "track_id", None)
        tid = str(raw_tid).strip() if isinstance(raw_tid, (str, int)) and str(raw_tid).strip() else ""

        raw_id = getattr(track_obj, "id", None)
        base_id = str(raw_id).strip() if isinstance(raw_id, (str, int)) and str(raw_id).strip() else ""

        albums = getattr(track_obj, "albums", None)
        album_id = ""
        album_title = ""
        if isinstance(albums, (list, tuple)) and len(albums) > 0:
            first_alb = albums[0]
            raw_aid = getattr(first_alb, "id", None)
            if isinstance(raw_aid, (str, int)) and str(raw_aid).strip():
                album_id = str(raw_aid).strip()
            raw_atitle = getattr(first_alb, "title", None)
            if isinstance(raw_atitle, str):
                album_title = raw_atitle.strip()

        if not tid:
            if base_id and album_id:
                tid = f"{base_id}:{album_id}"
            else:
                tid = base_id
        if not tid:
            return None

        raw_title = getattr(track_obj, "title", None)
        title = raw_title.strip() if isinstance(raw_title, str) and raw_title.strip() else "Без названия"

        artists: List[str] = []
        artist_ids: List[str] = []
        raw_artists = getattr(track_obj, "artists", None)
        if isinstance(raw_artists, (list, tuple)):
            for artist in raw_artists:
                aname = getattr(artist, "name", None)
                if isinstance(aname, str) and aname.strip():
                    artists.append(aname.strip())
                aid_raw = getattr(artist, "id", None)
                if isinstance(aid_raw, (str, int)) and str(aid_raw).strip():
                    artist_ids.append(str(aid_raw).strip())
        artist_str = ", ".join(artists)
        if not artist_str:
            raw_astr = getattr(track_obj, "artist_str", None)
            if isinstance(raw_astr, str) and raw_astr.strip():
                artist_str = raw_astr.strip()

        raw_ver = getattr(track_obj, "version", None)
        version = raw_ver.strip() if isinstance(raw_ver, str) else ""
        genre = ""
        year = 0
        if isinstance(albums, (list, tuple)) and len(albums) > 0:
            raw_genre = getattr(albums[0], "genre", None)
            if isinstance(raw_genre, str) and raw_genre.strip():
                genre = raw_genre.strip().lower()
            raw_yr = getattr(albums[0], "year", None)
            if isinstance(raw_yr, (int, float)) and 1900 <= int(raw_yr) <= 2100:
                year = int(raw_yr)
        if not year:
            raw_tyr = getattr(track_obj, "year", None)
            if isinstance(raw_tyr, (int, float)) and 1900 <= int(raw_tyr) <= 2100:
                year = int(raw_tyr)
        lyrics_lang = ""
        for _obj in (track_obj, albums[0] if isinstance(albums, (list, tuple)) and albums else None):
            if _obj is None:
                continue
            raw_ll = getattr(_obj, "language", None)
            if isinstance(raw_ll, str) and raw_ll.strip():
                lyrics_lang = raw_ll.strip().lower()
                break

        raw_dur = getattr(track_obj, "duration_ms", 0)
        duration_ms = int(raw_dur) if isinstance(raw_dur, (int, float)) and raw_dur > 0 else 0

        raw_uri = getattr(track_obj, "cover_uri", None)
        cover_uri = raw_uri.strip() if isinstance(raw_uri, str) else ""
        cover_url = _format_cover_url(cover_uri, "400x400") if cover_uri else ""
        if not cover_url:
            get_cover = getattr(track_obj, "get_cover_url", None)
            if callable(get_cover):
                try:
                    candidate = get_cover("400x400")
                    if isinstance(candidate, str) and candidate.strip():
                        cover_url = _format_cover_url(candidate, "400x400")
                except Exception:
                    pass

        raw_lyrics_avail = getattr(track_obj, "lyrics_available", None)
        lyrics_available = bool(raw_lyrics_avail) if isinstance(raw_lyrics_avail, bool) else False
        if not lyrics_available:
            li = getattr(track_obj, "lyrics_info", None)
            if li is not None:
                sync_av = getattr(li, "has_available_sync_lyrics", False)
                text_av = getattr(li, "has_available_text_lyrics", False)
                lyrics_available = (
                    (isinstance(sync_av, bool) and sync_av)
                    or (isinstance(text_av, bool) and text_av)
                )

        if isinstance(liked, bool):
            is_liked = liked
        else:
            with self._lock:
                is_liked = tid in self._liked_ids or _base_track_id(tid) in self._liked_ids

        self._cache_track_obj(tid, track_obj)

        return TrackMeta(
            id=tid,
            title=title,
            artists=artists,
            artist_str=artist_str,
            album_title=album_title,
            duration_ms=duration_ms,
            cover_uri=cover_uri,
            cover_url=cover_url,
            source_type="yandex",
            version=version,
            artist_ids=artist_ids,
            album_id=album_id,
            genre=genre,
            year=year,
            lyrics_lang=lyrics_lang,
            liked=is_liked,
            batch_id=str(batch_id or ""),
            station_id=str(station_id or ""),
            lyrics_available=lyrics_available,
        )

    def _playlist_to_meta(self, pl_obj: Any) -> Optional[PlaylistMeta]:
        if pl_obj is None:
            return None
        raw_kind = getattr(pl_obj, "kind", None)
        kind = str(raw_kind).strip() if isinstance(raw_kind, (str, int)) and str(raw_kind).strip() else ""
        if not kind:
            return None

        raw_uid = getattr(pl_obj, "uid", None)
        owner_uid = str(raw_uid).strip() if isinstance(raw_uid, (str, int)) and str(raw_uid).strip() else ""
        if not owner_uid:
            owner = getattr(pl_obj, "owner", None)
            raw_ouid = getattr(owner, "uid", None)
            if isinstance(raw_ouid, (str, int)) and str(raw_ouid).strip():
                owner_uid = str(raw_ouid).strip()

        raw_title = getattr(pl_obj, "title", None)
        title = raw_title.strip() if isinstance(raw_title, str) and raw_title.strip() else f"Плейлист #{kind}"

        raw_count = getattr(pl_obj, "track_count", 0)
        track_count = int(raw_count) if isinstance(raw_count, (int, float)) else 0

        cover_url = ""
        cover = getattr(pl_obj, "cover", None)
        if cover is not None:
            uri = getattr(cover, "uri", None)
            if isinstance(uri, str) and uri.strip():
                cover_url = _format_cover_url(uri, "400x400")
            else:
                items_uri = getattr(cover, "items_uri", None)
                if isinstance(items_uri, (list, tuple)) and items_uri and isinstance(items_uri[0], str):
                    cover_url = _format_cover_url(items_uri[0], "400x400")
        if not cover_url:
            og = getattr(pl_obj, "og_image", None)
            if isinstance(og, str) and og.strip():
                cover_url = _format_cover_url(og, "400x400")

        return PlaylistMeta(
            kind=kind,
            owner_uid=owner_uid,
            title=title,
            track_count=track_count,
            cover_url=cover_url,
            is_likes=False,
        )

    def _resolve_track_shorts(self, client: Any, items: List[Any]) -> List[Any]:
        """Разворачивает смешанный список Track / TrackShort в полные объекты Track."""
        if not items:
            return []
        resolved: List[Optional[Any]] = [None] * len(items)
        missing_indices: List[int] = []
        missing_ids: List[str] = []

        for idx, item in enumerate(items):
            if item is None:
                continue
            if isinstance(getattr(item, "title", None), str) and getattr(item, "title", "").strip():
                resolved[idx] = item
                continue
            inner = getattr(item, "track", None)
            if inner is not None and isinstance(getattr(inner, "title", None), str):
                resolved[idx] = inner
                continue
            raw_tid = getattr(item, "track_id", None)
            if isinstance(raw_tid, (str, int)) and str(raw_tid).strip():
                tid = str(raw_tid).strip()
            else:
                raw_id = getattr(item, "id", None)
                raw_aid = getattr(item, "album_id", None)
                if isinstance(raw_id, (str, int)) and str(raw_id).strip():
                    tid = (
                        f"{raw_id}:{raw_aid}"
                        if isinstance(raw_aid, (str, int)) and str(raw_aid).strip()
                        else str(raw_id).strip()
                    )
                else:
                    tid = ""
            if tid:
                missing_indices.append(idx)
                missing_ids.append(tid)

        if missing_ids:
            fetched_map: Dict[str, Any] = {}
            chunk_size = 100
            for start in range(0, len(missing_ids), chunk_size):
                chunk = missing_ids[start : start + chunk_size]
                try:
                    full_list = client.tracks(chunk) or []
                    for tr in full_list:
                        raw_tid = getattr(tr, "track_id", None)
                        raw_id = getattr(tr, "id", None)
                        if isinstance(raw_tid, (str, int)) and str(raw_tid).strip():
                            fetched_map[str(raw_tid).strip()] = tr
                        if isinstance(raw_id, (str, int)) and str(raw_id).strip():
                            fetched_map[str(raw_id).strip()] = tr
                except Exception as exc:
                    logger.warning(f"Ошибка догрузки метаданных треков: {exc}")

            for idx, tid in zip(missing_indices, missing_ids):
                tr = fetched_map.get(tid) or fetched_map.get(_base_track_id(tid))
                if tr is not None:
                    resolved[idx] = tr

        return [item for item in resolved if item is not None]

    # ------------------------------------------------------------------
    # Синхронное API (пригодно для прямых unit-тестов и фоновых воркеров)
    # ------------------------------------------------------------------

    def validate_token(self, token: Optional[str] = None) -> Tuple[bool, str, Dict[str, Any]]:
        explicit = token is not None
        effective_token = str(token).strip() if explicit else self._token_store.get_token()
        if not effective_token:
            with self._lock:
                self._authenticated = False
                self._account_info = {}
                if not explicit:
                    self._client = None
                    self._client_token = ""
            return False, "OAuth-токен Яндекс.Музыки не указан.", {}

        try:
            client = self._client_factory(effective_token)
            if getattr(client, "me", None) is None and callable(getattr(client, "init", None)):
                client.init()
            info = self._extract_account_info(client)
            if not info:
                with self._lock:
                    self._authenticated = False
                if not explicit:
                    self._token_store.set_account_status(status="invalid_token")
                return False, "Не удалось получить данные аккаунта Яндекс.Музыки.", {}

            if explicit:
                self._token_store.set_token(effective_token)

            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
            self._token_store.set_account_status(
                status="connected",
                account_name=info.get("name", ""),
                account_login=info.get("login", ""),
                last_sync=now_iso,
            )

            with self._lock:
                self._client = client
                self._client_token = effective_token
                self._authenticated = True
                self._account_info = dict(info)

            logger.info(
                f"Аккаунт Яндекс.Музыки подключён: login={info.get('login') or '-'}, "
                f"token={mask_token(effective_token)}"
            )
            return True, f"Подключён аккаунт: {info.get('name', 'Яндекс.Музыка')}", info
        except Exception as exc:
            msg = self._format_api_error(exc, "Ошибка авторизации в Яндекс.Музыке")
            logger.warning(f"Проверка токена ({mask_token(effective_token)}) не удалась: {msg}")
            with self._lock:
                if not explicit or self._client_token == effective_token:
                    self._authenticated = False
                    self._account_info = {}
                    self._client = None
                    self._client_token = ""
            if not explicit:
                self._token_store.set_account_status(status="auth_error")
            return False, msg, {}

    def disconnect(self) -> None:
        """Сбрасывает OAuth-токен и состояние текущей сессии."""
        self._token_store.clear_token()
        with self._lock:
            self._client = None
            self._client_token = ""
            self._authenticated = False
            self._account_info = {}
            self._liked_ids.clear()
            self._stream_cache.clear()
            self._track_obj_cache.clear()

    def fetch_collection(self) -> Tuple[bool, List[TrackMeta], List[PlaylistMeta], str]:
        client, err = self._ensure_client()
        if client is None:
            return False, [], [], err

        try:
            liked_tracks: List[TrackMeta] = []
            likes_res = client.users_likes_tracks()
            full_liked_objs: List[Any] = []
            if likes_res is not None:
                raw_shorts = getattr(likes_res, "tracks", None) or []
                fetch_fn = getattr(likes_res, "fetch_tracks", None)
                if callable(fetch_fn) and raw_shorts:
                    try:
                        fetched = fetch_fn()
                        if isinstance(fetched, list) and fetched:
                            full_liked_objs = fetched
                    except Exception:
                        full_liked_objs = []
                if not full_liked_objs and raw_shorts:
                    full_liked_objs = self._resolve_track_shorts(client, list(raw_shorts))

            new_liked_ids: Set[str] = set()
            for obj in full_liked_objs:
                meta = self._track_to_meta(obj, liked=True)
                if meta is not None:
                    liked_tracks.append(meta)
                    new_liked_ids.add(meta.id)
                    new_liked_ids.add(_base_track_id(meta.id))

            with self._lock:
                self._liked_ids = new_liked_ids

            playlists: List[PlaylistMeta] = []
            raw_playlists = client.users_playlists_list() or []
            for pl in raw_playlists:
                pmeta = self._playlist_to_meta(pl)
                if pmeta is not None:
                    playlists.append(pmeta)

            return True, liked_tracks, playlists, ""
        except Exception as exc:
            msg = self._format_api_error(exc, "Ошибка загрузки коллекции Яндекс.Музыки")
            logger.warning(msg)
            return False, [], [], msg

    def fetch_playlist_tracks(self, owner_uid: str, kind: str) -> Tuple[bool, List[TrackMeta], str]:
        client, err = self._ensure_client()
        if client is None:
            return False, [], err

        try:
            pl = client.users_playlists(kind, user_id=owner_uid)
            if isinstance(pl, list):
                pl = pl[0] if pl else None
            if pl is None:
                return False, [], "Плейлист не найден."

            raw_tracks = getattr(pl, "tracks", None) or []
            if not raw_tracks and callable(getattr(pl, "fetch_tracks", None)):
                try:
                    raw_tracks = pl.fetch_tracks() or []
                except Exception:
                    raw_tracks = []

            full_objs = self._resolve_track_shorts(client, list(raw_tracks))
            tracks: List[TrackMeta] = []
            for obj in full_objs:
                meta = self._track_to_meta(obj)
                if meta is not None:
                    tracks.append(meta)

            return True, tracks, ""
        except Exception as exc:
            msg = self._format_api_error(exc, "Ошибка загрузки треков плейлиста")
            logger.warning(msg)
            return False, [], msg

    def apply_wave_settings(
        self,
        settings: WaveSettings,
        station_id: str = DEFAULT_STATION_ID,
    ) -> Tuple[bool, str]:
        norm = settings.normalized() if isinstance(settings, WaveSettings) else WaveSettings()
        self._token_store.set_wave_settings(norm)

        client, err = self._ensure_client()
        if client is None:
            return False, err

        try:
            res = client.rotor_station_settings2(
                station=station_id,
                mood_energy=norm.mood_energy,
                diversity=norm.diversity,
                language=norm.language,
            )
            ok = True if res is None else bool(res)
            if not ok:
                return False, "Яндекс.Музыка отклонила настройки волны."
            return True, ""
        except Exception as exc:
            msg = self._format_api_error(exc, "Ошибка применения настроек «Моей волны»")
            logger.warning(msg)
            return False, msg

    def fetch_wave_tracks(
        self,
        station_id: str = DEFAULT_STATION_ID,
        queue_track_id: Optional[str] = None,
        wave_settings: Optional[WaveSettings] = None,
    ) -> Tuple[bool, List[TrackMeta], str, str]:
        client, err = self._ensure_client()
        if client is None:
            return False, [], "", err

        try:
            if wave_settings is not None and not queue_track_id:
                self.apply_wave_settings(wave_settings, station_id=station_id)

            res = client.rotor_station_tracks(
                station=station_id,
                settings2=True,
                queue=queue_track_id,
            )
            if res is None:
                return False, [], "", "Станция «Моя волна» не вернула треки."

            batch_id = str(getattr(res, "batch_id", "") or "")
            tracks: List[TrackMeta] = []
            for seq in getattr(res, "sequence", None) or []:
                tr_obj = getattr(seq, "track", None)
                if tr_obj is None:
                    continue
                seq_liked = getattr(seq, "liked", None)
                liked_val = seq_liked if isinstance(seq_liked, bool) else None
                meta = self._track_to_meta(
                    tr_obj,
                    liked=liked_val,
                    batch_id=batch_id,
                    station_id=station_id,
                )
                if meta is not None:
                    if meta.liked:
                        with self._lock:
                            self._liked_ids.add(meta.id)
                            self._liked_ids.add(_base_track_id(meta.id))
                    tracks.append(meta)

            if not tracks:
                return False, [], batch_id, "Очередь «Моей волны» пуста."
            return True, tracks, batch_id, ""
        except Exception as exc:
            msg = self._format_api_error(exc, "Ошибка загрузки «Моей волны»")
            logger.warning(msg)
            return False, [], "", msg

    @staticmethod
    def _call_feedback(
        client: Any,
        station_id: str,
        feedback_type: str,
        track_id: str = "",
        total_played_seconds: float = 0.0,
        batch_id: str = "",
    ) -> bool:
        """Безопасно отправляет телеметрию Rotor с учётом различий версий `yandex-music`."""
        ftype = str(feedback_type or "").strip().lower()
        batch_arg = batch_id or None
        played = max(0.0, float(total_played_seconds or 0.0))

        def _try_call(fn: Any, *args: Any, **kwargs: Any) -> Optional[bool]:
            if not callable(fn):
                return None
            try:
                return bool(fn(*args, **kwargs))
            except TypeError:
                # Повторная попытка без batch_id или позиционно для моков/старых версий
                clean_kw = {k: v for k, v in kwargs.items() if k != "batch_id"}
                try:
                    return bool(fn(*args, **clean_kw))
                except TypeError:
                    return None

        if ftype == "radio_started":
            fn = getattr(client, "rotor_station_feedback_radio_started", None)
            res = _try_call(fn, station_id, from_="desktop-noira-music", batch_id=batch_arg)
            if res is not None:
                return res
            generic = getattr(client, "rotor_station_feedback", None)
            res = _try_call(generic, station_id, "radioStarted", from_="desktop-noira-music", batch_id=batch_arg)
            return bool(res) if res is not None else False

        if ftype == "track_started":
            fn = getattr(client, "rotor_station_feedback_track_started", None)
            res = _try_call(fn, station_id, track_id, batch_id=batch_arg)
            if res is not None:
                return res
            generic = getattr(client, "rotor_station_feedback", None)
            res = _try_call(generic, station_id, "trackStarted", track_id=track_id, batch_id=batch_arg)
            return bool(res) if res is not None else False

        if ftype == "track_finished":
            fn = getattr(client, "rotor_station_feedback_track_finished", None)
            res = _try_call(fn, station_id, track_id, played, batch_id=batch_arg)
            if res is not None:
                return res
            generic = getattr(client, "rotor_station_feedback", None)
            res = _try_call(
                generic,
                station_id,
                "trackFinished",
                track_id=track_id,
                total_played_seconds=played,
                batch_id=batch_arg,
            )
            return bool(res) if res is not None else False

        if ftype == "skip":
            fn = getattr(client, "rotor_station_feedback_skip", None)
            res = _try_call(fn, station_id, track_id, played, batch_id=batch_arg)
            if res is not None:
                return res
            generic = getattr(client, "rotor_station_feedback", None)
            res = _try_call(
                generic,
                station_id,
                "skip",
                track_id=track_id,
                total_played_seconds=played,
                batch_id=batch_arg,
            )
            return bool(res) if res is not None else False

        if ftype == "like":
            # В yandex-music 3.2.3 нет отдельного helper rotor_station_feedback_like,
            # поэтому проверяем helper (для совместимости с моками/форками) и fallback на rotor_station_feedback.
            fn = getattr(client, "rotor_station_feedback_like", None)
            res = _try_call(fn, station_id, track_id, batch_id=batch_arg)
            if res is not None:
                return res
            generic = getattr(client, "rotor_station_feedback", None)
            res = _try_call(generic, station_id, "like", track_id=track_id, batch_id=batch_arg)
            return bool(res) if res is not None else False

        if ftype == "dislike":
            fn = getattr(client, "rotor_station_feedback_dislike", None)
            res = _try_call(fn, station_id, track_id, batch_id=batch_arg)
            if res is not None:
                return res
            generic = getattr(client, "rotor_station_feedback", None)
            res = _try_call(generic, station_id, "dislike", track_id=track_id, batch_id=batch_arg)
            return bool(res) if res is not None else False

        return False

    def send_rotor_feedback(
        self,
        feedback_type: str,
        track_id: str = "",
        total_played_seconds: float = 0.0,
        batch_id: str = "",
        station_id: str = DEFAULT_STATION_ID,
    ) -> bool:
        client, _ = self._ensure_client()
        if client is None:
            return False
        try:
            return self._call_feedback(
                client,
                station_id,
                feedback_type,
                track_id=track_id,
                total_played_seconds=total_played_seconds,
                batch_id=batch_id,
            )
        except Exception as exc:
            logger.warning(f"Ошибка отправки фидбека '{feedback_type}': {exc}")
            return False

    def set_track_like(self, track_id: str, liked: bool) -> bool:
        clean_id = str(track_id or "").strip()
        if not clean_id:
            return False
        client, _ = self._ensure_client()
        if client is None:
            return False

        try:
            if liked:
                ok = bool(client.users_likes_tracks_add(clean_id))
            else:
                ok = bool(client.users_likes_tracks_remove(clean_id))
            if ok:
                with self._lock:
                    if liked:
                        self._liked_ids.add(clean_id)
                        self._liked_ids.add(_base_track_id(clean_id))
                    else:
                        self._liked_ids.discard(clean_id)
                        self._liked_ids.discard(_base_track_id(clean_id))
            return ok
        except Exception as exc:
            logger.warning(f"Ошибка изменения лайка для {clean_id}: {exc}")
            return False

    def invalidate_stream_cache(self, track_id: Optional[str] = None) -> None:
        with self._lock:
            if track_id is None:
                self._stream_cache.clear()
            else:
                clean = str(track_id).strip()
                base = _base_track_id(clean)
                keys = [k for k in self._stream_cache if k[0] in (clean, base)]
                for k in keys:
                    self._stream_cache.pop(k, None)

    def resolve_stream_url(
        self,
        track_id: str,
        quality: Optional[str] = None,
        force_refresh: bool = False,
    ) -> Tuple[bool, str, str]:
        clean_id = str(track_id or "").strip()
        if not clean_id:
            return False, "", "Не указан идентификатор трека."

        q = _normalize_quality(quality or self._token_store.get_stream_quality())
        cache_key = (clean_id, q)

        if not force_refresh:
            with self._lock:
                cached = self._stream_cache.get(cache_key)
                if cached and cached[1] > time.monotonic():
                    return True, cached[0], ""
                if cached:
                    self._stream_cache.pop(cache_key, None)

        client, err = self._ensure_client()
        if client is None:
            return False, "", err

        try:
            infos: List[Any] = []
            track_obj = self._get_cached_track_obj(clean_id)
            if track_obj is None:
                with self._api_lock:
                    fetched = client.tracks([clean_id]) or []
                if fetched:
                    track_obj = fetched[0]
                    self._cache_track_obj(clean_id, track_obj)

            if track_obj is not None and callable(getattr(track_obj, "get_download_info", None)):
                try:
                    with self._api_lock:
                        infos = track_obj.get_download_info(get_direct_links=True) or []
                except TypeError:
                    with self._api_lock:
                        infos = track_obj.get_download_info() or []

            if not infos and callable(getattr(client, "tracks_download_info", None)):
                try:
                    with self._api_lock:
                        infos = client.tracks_download_info(clean_id, get_direct_links=True) or []
                except TypeError:
                    with self._api_lock:
                        infos = client.tracks_download_info(clean_id) or []

            chosen = _select_download_info(list(infos), q)
            direct_link = None
            is_preview = bool(getattr(chosen, "preview", False)) if chosen is not None else False
            has_plus = bool(getattr(getattr(getattr(client, "me", None), "plus", None), "has_plus", True))

            if chosen is not None and not is_preview and has_plus:
                direct_link = getattr(chosen, "direct_link", None)
                if not isinstance(direct_link, str) or not direct_link.startswith("http"):
                    get_link = getattr(chosen, "get_direct_link", None)
                    if callable(get_link):
                        direct_link = get_link()

            if (not isinstance(direct_link, str) or not direct_link.startswith("http")) or is_preview or not has_plus:
                # Автоматический fallback для аккаунтов без Яндекс Плюса (или при 30-сек превью)
                if track_obj is not None:
                    t_title = str(getattr(track_obj, "title", "") or "").strip()
                    t_arts = [str(getattr(a, "name", "") or "").strip() for a in (getattr(track_obj, "artists", None) or [])]
                    t_art = ", ".join(a for a in t_arts if a)
                    search_q = f"{t_art} - {t_title}".strip(" -")
                    if search_q:
                        try:
                            from music_search_service import resolve_ytdlp_stream_url
                            for expr in (f"ytsearch1:{search_q} audio", f"scsearch1:{search_q}"):
                                ok_fb, fb_url, _fb_err = resolve_ytdlp_stream_url(expr)
                                if ok_fb and fb_url:
                                    direct_link = fb_url
                                    break
                        except Exception as fb_exc:
                            logger.debug(f"Non-Plus fallback failed for {clean_id}: {fb_exc}")

            if not isinstance(direct_link, str) or not direct_link.startswith("http"):
                return False, "", "Аудиопоток для этого трека недоступен."

            now = time.monotonic()
            with self._lock:
                # Очистка устаревших записей перед вставкой
                if len(self._stream_cache) >= _MAX_STREAM_CACHE_ENTRIES:
                    expired = [k for k, v in self._stream_cache.items() if v[1] <= now]
                    for k in expired:
                        self._stream_cache.pop(k, None)
                    while len(self._stream_cache) >= _MAX_STREAM_CACHE_ENTRIES:
                        oldest_key = next(iter(self._stream_cache))
                        self._stream_cache.pop(oldest_key, None)
                self._stream_cache[cache_key] = (direct_link, now + STREAM_URL_TTL_SEC)

            return True, direct_link, ""
        except Exception as exc:
            msg = self._format_api_error(exc, "Ошибка получения аудиопотока")
            logger.warning(f"resolve_stream_url({clean_id}): {msg}")
            return False, "", msg

    def _fetch_raw_lyrics_internal(self, track_id: str) -> Tuple[bool, str, str]:
        clean_id = str(track_id or "").strip()
        if not clean_id:
            return False, "", "Не указан идентификатор трека."
        client, err = self._ensure_client()
        if client is None:
            return False, "", err

        base_id = _base_track_id(clean_id)
        track_obj = self._get_cached_track_obj(clean_id)

        def _try_tracks_lyrics(fmt: str) -> str:
            try:
                lyrics_obj = None
                try:
                    lyrics_obj = client.tracks_lyrics(base_id, format_=fmt)
                except TypeError:
                    try:
                        lyrics_obj = client.tracks_lyrics(base_id, format=fmt)
                    except TypeError:
                        lyrics_obj = client.tracks_lyrics(base_id, fmt)
                if lyrics_obj is not None:
                    fetch_fn = getattr(lyrics_obj, "fetch_lyrics", None)
                    if callable(fetch_fn):
                        raw = fetch_fn()
                        if isinstance(raw, str) and raw.strip():
                            return raw
                    raw_attr = getattr(lyrics_obj, "lyrics", None)
                    if isinstance(raw_attr, str) and raw_attr.strip():
                        return raw_attr
            except Exception:
                return ""
            return ""

        raw_lyrics = _try_tracks_lyrics("LRC")
        if not raw_lyrics:
            raw_lyrics = _try_tracks_lyrics("TEXT")

        if not raw_lyrics:
            try:
                if track_obj is None:
                    fetched = client.tracks([clean_id]) or []
                    if fetched:
                        track_obj = fetched[0]
                        self._cache_track_obj(clean_id, track_obj)
                if track_obj is not None and callable(getattr(track_obj, "get_supplement", None)):
                    supp = track_obj.get_supplement()
                    supp_lyrics = getattr(supp, "lyrics", None)
                    full_text = getattr(supp_lyrics, "full_lyrics", None)
                    if isinstance(full_text, str) and full_text.strip():
                        raw_lyrics = full_text
            except Exception:
                pass

        if not raw_lyrics or not raw_lyrics.strip():
            return False, "", "Текст песни недоступен."
        return True, raw_lyrics.strip(), ""

    def fetch_raw_lyrics(self, track_id: str) -> Tuple[bool, str, str]:
        """Возвращает исходный текст песни (включая LRC-таймкоды, если есть)."""
        return self._fetch_raw_lyrics_internal(track_id)

    def fetch_lyrics(self, track_id: str) -> Tuple[bool, str, str]:
        ok, raw_lyrics, err = self._fetch_raw_lyrics_internal(track_id)
        if not ok:
            return False, "", err
        cleaned = _strip_lrc_timestamps(raw_lyrics)
        if not cleaned:
            return False, "", "Текст песни недоступен."
        return True, cleaned, ""

    def _cover_cache_path(self, cover_url: str) -> Path:
        digest = hashlib.sha256(cover_url.encode("utf-8")).hexdigest()[:24]
        return self._cover_cache_dir / f"{digest}.jpg"

    def download_cover_bytes(self, cover_url: str) -> Optional[bytes]:
        url = str(cover_url or "").strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            return None

        with self._lock:
            cached = self._cover_mem_cache.get(url)
            if cached:
                self._cover_mem_cache.move_to_end(url)
                return cached

        disk_path = self._cover_cache_path(url)
        try:
            if disk_path.exists() and disk_path.is_file():
                data = disk_path.read_bytes()
                if data:
                    self._store_cover_mem(url, data)
                    return data
        except Exception:
            pass

        try:
            resp = requests.get(url, timeout=6.0)
            if resp.status_code == 200 and resp.content:
                data = bytes(resp.content)
                self._store_cover_mem(url, data)
                try:
                    disk_path.parent.mkdir(parents=True, exist_ok=True)
                    disk_path.write_bytes(data)
                except Exception:
                    pass
                return data
        except Exception as exc:
            logger.debug(f"Не удалось скачать обложку {url}: {exc}")
        return None

    def _store_cover_mem(self, cover_url: str, data: bytes) -> None:
        with self._lock:
            if cover_url in self._cover_mem_cache:
                self._cover_mem_cache.move_to_end(cover_url)
            self._cover_mem_cache[cover_url] = data
            while len(self._cover_mem_cache) > _MAX_COVER_MEM_ENTRIES:
                self._cover_mem_cache.popitem(last=False)

    # ------------------------------------------------------------------
    # Неблокирующее Async API (QThreadPool)
    # ------------------------------------------------------------------

    def validate_token_async(self, token: Optional[str] = None) -> None:
        def _task() -> None:
            ok, msg, info = self.validate_token(token=token)
            self._emit_safe(self.auth_validated, ok, msg, info)

        self._submit(_task)

    def fetch_collection_async(self) -> None:
        def _task() -> None:
            ok, liked, playlists, err = self.fetch_collection()
            self._emit_safe(self.collection_loaded, ok, liked, playlists, err)
            if not ok and err:
                self._emit_safe(self.service_error, err)

        self._submit(_task)

    def fetch_playlist_tracks_async(self, owner_uid: str, kind: str) -> None:
        playlist_key = f"{owner_uid}:{kind}"

        def _task() -> None:
            ok, tracks, err = self.fetch_playlist_tracks(owner_uid, kind)
            self._emit_safe(self.playlist_tracks_loaded, playlist_key, tracks, err if not ok else "")
            if not ok and err:
                self._emit_safe(self.service_error, err)

        self._submit(_task)

    def start_wave_async(
        self,
        wave_settings: Optional[WaveSettings] = None,
        generation_id: int = 0,
    ) -> None:
        def _task() -> None:
            ok, tracks, batch_id, err = self.fetch_wave_tracks(
                station_id=DEFAULT_STATION_ID,
                queue_track_id=None,
                wave_settings=wave_settings,
            )
            self._emit_safe(
                self.wave_batch_loaded,
                tracks if ok else [],
                batch_id,
                False,
                "" if ok else err,
                generation_id,
            )
            if ok and tracks:
                self.preload_covers(tracks, max_count=5)
            elif not ok and err:
                self._emit_safe(self.service_error, err)

        self._submit(_task)

    def fetch_english_hits_pool(self, max_tracks: int = 80) -> Tuple[bool, List[TrackMeta], str, str]:
        """Собирает мультиэпохальный пул англоязычных хитов (1980-е — настоящее время)."""
        client, err = self._ensure_client()
        if client is None:
            return False, [], "", err

        stations = (
            "epoch:eighties",
            "epoch:nineties",
            "epoch:two-thousands",
            "epoch:twenty-tens",
            "genre:foreignpop",
            "genre:rock",
            "genre:indie",
            "genre:rnb",
        )
        collected: List[TrackMeta] = []
        seen_ids: Set[str] = set()
        first_batch_id = "english_iconic_80s_plus"

        for st_id in stations:
            if len(collected) >= max_tracks:
                break
            try:
                res = client.rotor_station_tracks(station=st_id, settings2=True)
                if res is None:
                    continue
                bid = str(getattr(res, "batch_id", "") or "")
                for seq in getattr(res, "sequence", None) or []:
                    tr_obj = getattr(seq, "track", None)
                    if tr_obj is None:
                        continue
                    seq_liked = getattr(seq, "liked", None)
                    liked_val = seq_liked if isinstance(seq_liked, bool) else None
                    meta = self._track_to_meta(
                        tr_obj,
                        liked=liked_val,
                        batch_id=bid or first_batch_id,
                        station_id=st_id,
                    )
                    if meta is None or meta.id in seen_ids:
                        continue
                    seen_ids.add(meta.id)
                    collected.append(meta)
            except Exception as exc:
                logger.debug("English hits station %s skipped: %s", st_id, exc)

        # Мировые чарты как источник актуальных хитов 2020-х
        if len(collected) < max_tracks and callable(getattr(client, "chart", None)):
            try:
                ch = client.chart("world")
                pl = getattr(ch, "chart", None)
                items = getattr(pl, "tracks", None) or []
                for tr_obj in self._resolve_track_shorts(client, list(items)[:30]):
                    meta = self._track_to_meta(
                        tr_obj,
                        batch_id=first_batch_id,
                        station_id="chart:world",
                    )
                    if meta is None or meta.id in seen_ids:
                        continue
                    seen_ids.add(meta.id)
                    collected.append(meta)
            except Exception as exc:
                logger.debug("World chart fetch skipped: %s", exc)

        # Дополнительный фолбэк: Моя волна с language='not-russian'
        if len(collected) < 20:
            ok_fb, fb_tracks, fb_bid, _ = self.fetch_wave_tracks(
                station_id=DEFAULT_STATION_ID,
                wave_settings=WaveSettings(mood_energy="all", diversity="default", language="not-russian"),
            )
            if ok_fb:
                for m in fb_tracks:
                    if m.id not in seen_ids:
                        seen_ids.add(m.id)
                        collected.append(m)
                if fb_bid and first_batch_id == "english_iconic_80s_plus":
                    first_batch_id = fb_bid

        if not collected:
            return False, [], first_batch_id, "Не удалось загрузить англоязычные хиты 80+."
        return True, collected, first_batch_id, ""

    def fetch_english_hits_async(self, generation_id: int = 0, *, append: bool = False) -> None:
        def _task() -> None:
            ok, tracks, batch_id, err = self.fetch_english_hits_pool(max_tracks=80)
            self._emit_safe(
                self.wave_batch_loaded,
                tracks if ok else [],
                batch_id,
                append,
                "" if ok else err,
                generation_id,
            )
            if ok and tracks:
                self.preload_covers(tracks, max_count=5)
            elif not ok and err:
                self._emit_safe(self.service_error, err)

        self._submit(_task)

    def fetch_station_tracks_async(
        self,
        station_id: str,
        generation_id: int = 0,
        *,
        wave_settings: Optional[WaveSettings] = None,
        append: bool = False,
    ) -> None:
        def _task() -> None:
            ok, tracks, batch_id, err = self.fetch_wave_tracks(
                station_id=station_id,
                queue_track_id=None,
                wave_settings=wave_settings,
            )
            self._emit_safe(
                self.wave_batch_loaded,
                tracks if ok else [],
                batch_id,
                append,
                "" if ok else err,
                generation_id,
            )
            if ok and tracks:
                self.preload_covers(tracks, max_count=5)
            elif not ok and err:
                self._emit_safe(self.service_error, err)

        self._submit(_task)

    def fetch_next_wave_batch_async(
        self,
        last_track_id: str,
        generation_id: int = 0,
        station_id: str = DEFAULT_STATION_ID,
    ) -> None:
        def _task() -> None:
            ok, tracks, batch_id, err = self.fetch_wave_tracks(
                station_id=station_id or DEFAULT_STATION_ID,
                queue_track_id=last_track_id,
                wave_settings=None,
            )
            self._emit_safe(
                self.wave_batch_loaded,
                tracks if ok else [],
                batch_id,
                True,
                "" if ok else err,
                generation_id,
            )
            if ok and tracks:
                self.preload_covers(tracks, max_count=5)
            elif not ok and err:
                self._emit_safe(self.service_error, err)

        self._submit(_task)

    def update_wave_settings_async(self, settings: WaveSettings) -> None:
        def _task() -> None:
            ok, err = self.apply_wave_settings(settings)
            norm = settings.normalized() if isinstance(settings, WaveSettings) else WaveSettings()
            self._emit_safe(self.wave_settings_updated, ok, norm, err)

        self._submit(_task)

    def resolve_stream_url_async(
        self,
        resolve_token: int,
        track_id: str,
        quality: Optional[str] = None,
        force_refresh: bool = False,
    ) -> None:
        def _task() -> None:
            ok, url, err = self.resolve_stream_url(
                track_id,
                quality=quality,
                force_refresh=force_refresh,
            )
            self._emit_safe(
                self.stream_url_resolved,
                resolve_token,
                track_id,
                url if ok else "",
                "" if ok else err,
            )

        self._submit(_task)

    def send_rotor_feedback_async(
        self,
        feedback_type: str,
        track_id: str = "",
        total_played_seconds: float = 0.0,
        batch_id: str = "",
        station_id: str = DEFAULT_STATION_ID,
    ) -> None:
        def _task() -> None:
            self.send_rotor_feedback(
                feedback_type,
                track_id=track_id,
                total_played_seconds=total_played_seconds,
                batch_id=batch_id,
                station_id=station_id,
            )

        self._submit(_task)

    def toggle_like_async(self, track_id: str, liked: bool) -> None:
        def _task() -> None:
            ok = self.set_track_like(track_id, liked)
            self._emit_safe(self.track_like_updated, track_id, liked, ok)

        self._submit(_task)

    def fetch_lyrics_async(self, track_id: str) -> None:
        def _task() -> None:
            ok, text, err = self.fetch_lyrics(track_id)
            self._emit_safe(self.lyrics_loaded, track_id, text, ok, err)

        self._submit(_task)

    def request_cover_async(self, cover_url: str) -> None:
        url = str(cover_url or "").strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            return
        with self._lock:
            cached = self._cover_mem_cache.get(url)
            if cached:
                self._emit_safe(self.cover_ready, url, cached)
                return
            if url in self._inflight_covers:
                return
            self._inflight_covers.add(url)

        def _task() -> None:
            try:
                data = self.download_cover_bytes(url)
                if data:
                    self._emit_safe(self.cover_ready, url, data)
            finally:
                with self._lock:
                    self._inflight_covers.discard(url)

        self._submit(_task)

    def preload_covers(self, tracks: List[TrackMeta], max_count: int = 5) -> None:
        if self._shutting_down or not tracks or max_count <= 0:
            return
        count = 0
        seen: Set[str] = set()
        for track in tracks:
            url = str(getattr(track, "cover_url", "") or "").strip()
            if not url or url in seen:
                continue
            seen.add(url)
            self.request_cover_async(url)
            count += 1
            if count >= max_count:
                break

    def shutdown(self, timeout_ms: int = 2000) -> None:
        """Корректно завершает фоновые потоки сервиса при закрытии окна или тестов."""
        self._shutting_down = True
        try:
            self._thread_pool.clear()
        except RuntimeError:
            pass
        try:
            self._thread_pool.waitForDone(max(0, int(timeout_ms)))
        except RuntimeError:
            pass
