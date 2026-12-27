"""
Assistant/music_taste_engine.py — SQLite-профиль вкусов «Моей волны» (WAL + RLock).

Хранит:
- tracks (ewma_score, base_norm_key, variant_type, likes, skips, disliked, plays);
- artists (affinity, consecutive_skips, last_played_ts);
- transitions (граф переходов артист -> артист);
- context_weights (morning / day / evening / night / gaming);
- remix_preferences (per-song `song:<base_norm_key>` и глобальные `type:<variant_type>`);
- play_events (журнал сигналов за 90 дней для plays_last_14d и 24ч-дедупликации).

При первом запуске автоматически мигрирует `data/music_taste.json` в `data/music_taste.db`
и сохраняет резервную копию `data/music_taste.json.bak`.
"""

from __future__ import annotations

import json
import logging
import math
import os
import random
import re
import shutil
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

logger = logging.getLogger("NoiraMusicTaste")

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TASTE_JSON_PATH = _ROOT / "data" / "music_taste.json"
DEFAULT_TASTE_DB_PATH = _ROOT / "data" / "music_taste.db"
# Backward-compatible alias used by older imports/tests
DEFAULT_TASTE_PATH = DEFAULT_TASTE_DB_PATH

MIN_TRACK_WEIGHT = 0.05
MAX_TRACK_WEIGHT = 4.0
EARLY_SKIP_COOLDOWN_SEC = 72 * 3600.0
RECENT_HISTORY_LIMIT = 40
TIME_DECAY_TAU_DAYS = 45.0
PLAY_EVENTS_RETENTION_SEC = 90 * 86400.0
DEFAULT_GLOBAL_REMIX_AFFINITY = -0.35
RECHECK_INTERVAL_TRACKS = 100
RECHECK_BASE_COOLDOWN_DAYS = 14.0
RECHECK_MAX_COOLDOWN_DAYS = 180.0
RECHECK_TOOLTIP_TEXT = "Проверка вкуса (1/100) · Проверяем, не изменилось ли мнение"

VARIANT_TYPES: Tuple[str, ...] = (
    "speed_up",
    "slowed",
    "hardtekk",
    "nightcore",
    "phonk",
    "bass_boosted",
    "remix",
)

# Priority order matters: specific styles first, generic "remix/edit" last.
_VARIANT_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("hardtekk", re.compile(r"(?:\bhardtekk\b|\bhardstyle\b|\btekk\b|\btekno\b)", re.IGNORECASE)),
    ("nightcore", re.compile(r"\bnightcore\b", re.IGNORECASE)),
    ("phonk", re.compile(r"(?:phonk\s+remix|phonk\s+edit)", re.IGNORECASE)),
    ("bass_boosted", re.compile(r"(?:bass\s*boost(?:ed)?|\bbassboost\b)", re.IGNORECASE)),
    ("speed_up", re.compile(r"(?:speed\s*up|sped\s*up|\bspeedup\b|ускорен\w*)", re.IGNORECASE)),
    ("slowed", re.compile(r"(?:slowed\s*(?:&|\+|and)?\s*reverb|\bslowed\b|\breverb\b|замедлен\w*)", re.IGNORECASE)),
    ("remix", re.compile(r"(?:\bremix\b|\bedit\b|\bmashup\b|\bbootleg\b|\bflip\b|\brmx\b|\bcover\b)", re.IGNORECASE)),
)

_STRIP_TAG_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"[\(\[\{][^)\]\}]*(?:feat\.?|ft\.?|remaster\w*|explicit|clean|radio\s*edit|original\s*mix|version|ver\.?|speed\s*up|sped\s*up|speedup|ускорен\w*|slowed|reverb|замедлен\w*|hardtekk|hardstyle|tekk|tekno|nightcore|phonk|bass\s*boost\w*|remix|edit|mashup|bootleg|flip|rmx|cover|live|acoustic|demo|deluxe|bonus)[^)\]\}]*[\)\]\}]", re.IGNORECASE),
    re.compile(r"\b(?:feat\.?|ft\.?)\s+[^-\(\[\{]+", re.IGNORECASE),
    re.compile(r"\s*[-–—|]\s*(?:speed\s*up|sped\s*up|speedup|ускорен\w*|slowed(?:\s*(?:&|\+|and)?\s*reverb)?|reverb|замедлен\w*|hardtekk|hardstyle|tekk|tekno|nightcore|phonk\s*(?:remix|edit)|bass\s*boost\w*|remix|edit|mashup|bootleg|flip|rmx|cover|remastered).*$", re.IGNORECASE),
    re.compile(r"(?:\bhardtekk\b|\bhardstyle\b|\btekk\b|\btekno\b|\bnightcore\b|phonk\s+remix|phonk\s+edit|bass\s*boost(?:ed)?|\bbassboost\b|speed\s*up|sped\s*up|\bspeedup\b|ускорен\w*|slowed\s*(?:&|\+|and)?\s*reverb|\bslowed\b|\breverb\b|замедлен\w*|\bremix\b|\bedit\b|\bmashup\b|\bbootleg\b|\bflip\b|\brmx\b|\bcover\b|\bremastered\b|\bexplicit\b)", re.IGNORECASE),
)

RESERVE_FEATURED_ARTISTS: List[str] = []

_TEST_ARTIST_RE = re.compile(r"^(?:synth\s*artist|artist|test\s*artist|mainartist|sim)\s*\d*$", re.IGNORECASE)
_NOISE_ARTIST_NAMES = {"slowed tiktok", "неизвестен", "unknown", "исполнитель", ""}


def _is_valid_real_artist(name: str) -> bool:
    clean = (name or "").strip()
    if not clean or len(clean) < 2:
        return False
    low = clean.lower()
    if low in _NOISE_ARTIST_NAMES:
        return False
    if _TEST_ARTIST_RE.match(clean):
        return False
    return True


def recheck_cooldown_sec(recheck_fails: int) -> float:
    """Экспоненциальный кулдаун проверки вкуса: 14 -> 28 -> 56 -> 112 -> 180 дней."""
    days = min(RECHECK_MAX_COOLDOWN_DAYS, RECHECK_BASE_COOLDOWN_DAYS * (2 ** max(0, int(recheck_fails))))
    return days * 86400.0


def compute_artist_status(
    affinity: float,
    last_played_ts: float,
    *,
    plays: int = 0,
    skips: int = 0,
    likes: int = 0,
    dislikes: int = 0,
    now: Optional[float] = None,
) -> str:
    """Вычисляет статус артиста ('liked' / 'neutral' / 'disliked') с Time Decay."""
    eff = apply_time_decay(float(affinity or 0.0), float(last_played_ts or 0.0), now=now)
    p = max(0, int(plays or 0))
    s = max(0, int(skips or 0))
    lk = max(0, int(likes or 0))
    dl = max(0, int(dislikes or 0))
    skip_ratio = (s / p) if p > 0 else (1.0 if s > 0 else 0.0)
    if eff <= -1.8 or dl >= 2 or (s >= 4 and skip_ratio >= 0.75):
        return "disliked"
    if eff >= 1.5 or (lk >= 2 and s <= lk):
        return "liked"
    return "neutral"


def compute_genre_status(
    affinity: float,
    last_played_ts: float,
    *,
    plays: int = 0,
    skips: int = 0,
    likes: int = 0,
    dislikes: int = 0,
    now: Optional[float] = None,
) -> str:
    """Вычисляет статус жанра ('liked' / 'neutral' / 'disliked') с Time Decay."""
    eff = apply_time_decay(float(affinity or 0.0), float(last_played_ts or 0.0), now=now)
    p = max(0, int(plays or 0))
    neg = max(0, int(skips or 0)) + max(0, int(dislikes or 0))
    neg_ratio = (neg / p) if p > 0 else (1.0 if neg > 0 else 0.0)
    if eff <= -2.5 and neg >= 5 and neg_ratio >= 0.70:
        return "disliked"
    if eff >= 2.0 and p >= 3:
        return "liked"
    return "neutral"


def _is_recheck_meta(meta: Any) -> bool:
    if meta is None:
        return False
    bd = meta.get("score_breakdown") if isinstance(meta, dict) else getattr(meta, "score_breakdown", None)
    if isinstance(bd, dict) and bool(bd.get("is_recheck")):
        return True
    if isinstance(meta, dict):
        return bool(meta.get("is_recheck", False))
    return bool(getattr(meta, "is_recheck", False))


def _norm_artist(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip().lower())


def _norm_genre(genre: str) -> str:
    return re.sub(r"\s+", " ", (genre or "").strip().lower())


def apply_time_decay(
    raw_value: float,
    last_ts: float,
    *,
    now: Optional[float] = None,
    tau_days: float = TIME_DECAY_TAU_DAYS,
) -> float:
    """Applies exponential time decay: effective = raw * exp(-days_since / tau_days)."""
    if raw_value == 0.0:
        return 0.0
    if last_ts <= 0.0:
        return float(raw_value)
    cur = float(now if now is not None else time.time())
    days_since = max(0.0, (cur - float(last_ts)) / 86400.0)
    return float(raw_value) * math.exp(-days_since / max(1.0, float(tau_days)))


def current_context_key(now_struct: Optional[time.struct_time] = None) -> str:
    """Returns time-of-day bucket: morning (06-12), day (12-18), evening (18-23), night (23-06)."""
    st = now_struct or time.localtime()
    hr = int(st.tm_hour)
    if 6 <= hr < 12:
        return "morning"
    if 12 <= hr < 18:
        return "day"
    if 18 <= hr < 23:
        return "evening"
    return "night"


def detect_variant(
    title: str,
    version: str = "",
    artists: Optional[Sequence[str]] = None,
) -> Tuple[bool, str]:
    """Detects remix/edit variants across title, API version, and artist names."""
    parts = [str(title or ""), str(version or "")]
    if isinstance(artists, str):
        parts.append(artists)
    elif isinstance(artists, (list, tuple)):
        parts.extend(str(a or "") for a in artists)
    hay = " ".join(p for p in parts if p).strip()
    if not hay:
        return False, "original"
    for vtype, pat in _VARIANT_PATTERNS:
        if pat.search(hay):
            return True, vtype
    return False, "original"


def _strip_variant_noise(text: str) -> str:
    s = str(text or "")
    for pat in _STRIP_TAG_PATTERNS:
        s = pat.sub(" ", s)
    s = re.sub(r"[\(\)\[\]\{\}]", " ", s)
    s = re.sub(r"[^\w\sа-яёА-ЯЁ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


def build_base_norm_key(artist: str, title: str, version: str = "") -> str:
    """Builds canonical normalized key `(artist, title)` stripped of remix/version/feat tags."""
    a_raw = str(artist or "").split(",", 1)[0].strip()
    a_norm = _strip_variant_noise(a_raw)
    t_norm = _strip_variant_noise(str(title or ""))
    if not t_norm and version:
        t_norm = _strip_variant_noise(str(version))
    return f"{a_norm}::{t_norm}"


def _extract_full_meta(meta: Any) -> Dict[str, Any]:
    """Extracts complete track metadata from TrackMeta or dict safely."""
    if meta is None:
        return {
            "id": "", "title": "", "version": "", "artists": [], "artist": "",
            "artist_id": "", "artist_ids": [], "album_id": "", "genre": "",
            "cover_url": "", "duration_sec": 0.0, "liked": False,
        }
    if isinstance(meta, dict):
        tid = str(meta.get("id") or meta.get("track_id") or "").strip()
        title = str(meta.get("title") or "").strip()
        version = str(meta.get("version") or "").strip()
        raw_arts = meta.get("artists")
        if isinstance(raw_arts, (list, tuple)):
            arts = [str(a).strip() for a in raw_arts if str(a).strip()]
        else:
            arts = []
        artist = str(meta.get("artist") or (arts[0] if arts else "") or "").strip()
        if "," in artist:
            artist = artist.split(",", 1)[0].strip()
        if artist and not arts:
            arts = [artist]
        raw_aids = meta.get("artist_ids")
        if isinstance(raw_aids, (list, tuple)):
            aids = [str(x).strip() for x in raw_aids if str(x).strip()]
        else:
            aids = []
        artist_id = str(meta.get("artist_id") or (aids[0] if aids else "") or "").strip()
        if not artist_id and artist:
            artist_id = _norm_artist(artist)
        if artist_id and not aids:
            aids = [artist_id]
        album_id = str(meta.get("album_id") or "").strip()
        genre = str(meta.get("genre") or "").strip().lower()
        year = int(meta.get("year") or 0) if str(meta.get("year") or "").isdigit() else 0
        lyrics_lang = str(meta.get("lyrics_lang") or "").strip().lower()
        cover_url = str(meta.get("cover_url") or "").strip()
        dur_ms = float(meta.get("duration_ms") or 0.0)
        dur_sec = float(meta.get("duration_sec") or (dur_ms / 1000.0 if dur_ms > 0 else 0.0))
        liked = bool(meta.get("liked", False))
    else:
        tid = str(getattr(meta, "id", "") or "").strip()
        title = str(getattr(meta, "title", "") or "").strip()
        version = str(getattr(meta, "version", "") or "").strip()
        raw_arts = getattr(meta, "artists", None) or []
        arts = [str(a).strip() for a in raw_arts if str(a).strip()] if isinstance(raw_arts, (list, tuple)) else []
        artist = arts[0] if arts else str(getattr(meta, "artist_str", "") or getattr(meta, "artist", "") or "").strip()
        if "," in artist:
            artist = artist.split(",", 1)[0].strip()
        if artist and not arts:
            arts = [artist]
        raw_aids = getattr(meta, "artist_ids", None) or []
        aids = [str(x).strip() for x in raw_aids if str(x).strip()] if isinstance(raw_aids, (list, tuple)) else []
        artist_id = str(getattr(meta, "artist_id", "") or (aids[0] if aids else "") or "").strip()
        if not artist_id and artist:
            artist_id = _norm_artist(artist)
        if artist_id and not aids:
            aids = [artist_id]
        album_id = str(getattr(meta, "album_id", "") or "").strip()
        genre = str(getattr(meta, "genre", "") or "").strip().lower()
        raw_y = getattr(meta, "year", 0) or 0
        year = int(raw_y) if isinstance(raw_y, (int, float)) and int(raw_y) > 0 else 0
        lyrics_lang = str(getattr(meta, "lyrics_lang", "") or "").strip().lower()
        cover_url = str(getattr(meta, "cover_url", "") or "").strip()
        dur_ms = float(getattr(meta, "duration_ms", 0) or 0.0)
        dur_sec = float(getattr(meta, "duration_sec", 0.0) or (dur_ms / 1000.0 if dur_ms > 0 else 0.0))
        liked = bool(getattr(meta, "liked", False))

    return {
        "id": tid,
        "title": title,
        "version": version,
        "artists": arts,
        "artist": artist,
        "artist_id": artist_id,
        "artist_ids": aids,
        "album_id": album_id,
        "genre": genre,
        "year": year,
        "lyrics_lang": lyrics_lang,
        "cover_url": cover_url,
        "duration_sec": dur_sec,
        "liked": liked,
    }


def _extract_meta_fields(meta: Any) -> Tuple[str, str, str, str, str]:
    info = _extract_full_meta(meta)
    return info["id"], info["title"], info["artist"], info["artist_id"], info["cover_url"]


class MusicTasteEngine:
    """Потокобезопасный SQLite-движок вкусов пользователя (WAL + RLock) с миграцией из JSON."""

    def __init__(self, storage_path: Optional[Path] = None) -> None:
        raw_path = Path(storage_path) if storage_path is not None else DEFAULT_TASTE_DB_PATH
        self._legacy_json_mirror: bool = False
        self._json_source_path: Optional[Path] = None

        if raw_path.suffix.lower() == ".json":
            self.storage_path = raw_path
            self.db_path = raw_path.with_suffix(".db")
            self._json_source_path = raw_path
            # Legacy callers/tests passing an explicit .json path expect save_sync() to write it too.
            self._legacy_json_mirror = (raw_path.resolve() != DEFAULT_TASTE_JSON_PATH.resolve())
        else:
            self.db_path = raw_path
            self.storage_path = raw_path
            if raw_path.resolve() == DEFAULT_TASTE_DB_PATH.resolve():
                self._json_source_path = DEFAULT_TASTE_JSON_PATH
            else:
                cand = raw_path.with_suffix(".json")
                if cand.exists():
                    self._json_source_path = cand

        self._lock = threading.RLock()
        self._gaming_mode: bool = False
        self._daily_date: str = self._today_str()
        self._conn = self._open_connection()
        self._init_schema()
        self._migrate_json_if_needed()
        self._prune_old_events()

    @staticmethod
    def _today_str() -> str:
        return time.strftime("%Y-%m-%d", time.localtime())

    def _open_connection(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS tracks (
                    track_id TEXT PRIMARY KEY,
                    base_norm_key TEXT DEFAULT '',
                    is_variant INTEGER DEFAULT 0,
                    variant_type TEXT DEFAULT 'original',
                    title TEXT DEFAULT '',
                    artist TEXT DEFAULT '',
                    artist_ids TEXT DEFAULT '[]',
                    album_id TEXT DEFAULT '',
                    genre TEXT DEFAULT '',
                    cover_url TEXT DEFAULT '',
                    duration_sec REAL DEFAULT 0.0,
                    plays INTEGER DEFAULT 0,
                    completes INTEGER DEFAULT 0,
                    skips INTEGER DEFAULT 0,
                    manual_plays INTEGER DEFAULT 0,
                    likes INTEGER DEFAULT 0,
                    dislikes INTEGER DEFAULT 0,
                    disliked INTEGER DEFAULT 0,
                    track_weight REAL DEFAULT 1.0,
                    ewma_score REAL DEFAULT 0.0,
                    last_played_ts REAL DEFAULT 0.0,
                    first_heard_ts REAL DEFAULT 0.0,
                    cooldown_until REAL DEFAULT 0.0,
                    last_recheck_ts REAL DEFAULT 0.0,
                    recheck_fails INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_tracks_base_norm_key ON tracks(base_norm_key);

                CREATE TABLE IF NOT EXISTS artists (
                    artist_id TEXT PRIMARY KEY,
                    name TEXT DEFAULT '',
                    affinity REAL DEFAULT 0.0,
                    plays INTEGER DEFAULT 0,
                    completes INTEGER DEFAULT 0,
                    skips INTEGER DEFAULT 0,
                    manual_plays INTEGER DEFAULT 0,
                    likes INTEGER DEFAULT 0,
                    dislikes INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'neutral',
                    consecutive_skips INTEGER DEFAULT 0,
                    last_played_ts REAL DEFAULT 0.0
                );

                CREATE TABLE IF NOT EXISTS genres (
                    genre_name TEXT PRIMARY KEY,
                    affinity REAL DEFAULT 0.0,
                    plays INTEGER DEFAULT 0,
                    skips INTEGER DEFAULT 0,
                    likes INTEGER DEFAULT 0,
                    dislikes INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'neutral',
                    last_played_ts REAL DEFAULT 0.0
                );

                CREATE TABLE IF NOT EXISTS engine_state (
                    key TEXT PRIMARY KEY,
                    value TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS offline_tracks (
                    track_id TEXT PRIMARY KEY,
                    file_path TEXT DEFAULT '',
                    cover_path TEXT DEFAULT '',
                    file_size INTEGER DEFAULT 0,
                    title TEXT DEFAULT '',
                    artists_json TEXT DEFAULT '[]',
                    album_id TEXT DEFAULT '',
                    album_title TEXT DEFAULT '',
                    genre TEXT DEFAULT '',
                    duration_sec REAL DEFAULT 0.0,
                    year INTEGER DEFAULT 0,
                    version TEXT DEFAULT '',
                    base_norm_key TEXT DEFAULT '',
                    is_variant INTEGER DEFAULT 0,
                    variant_type TEXT DEFAULT 'original',
                    source_type TEXT DEFAULT 'manual',
                    downloaded_at REAL DEFAULT 0.0
                );

                CREATE TABLE IF NOT EXISTS offline_playlists (
                    playlist_key TEXT PRIMARY KEY,
                    title TEXT DEFAULT '',
                    cover_url TEXT DEFAULT '',
                    tracks_json TEXT DEFAULT '[]',
                    updated_at REAL DEFAULT 0.0
                );

                CREATE TABLE IF NOT EXISTS transitions (
                    from_artist_id TEXT NOT NULL,
                    to_artist_id TEXT NOT NULL,
                    weight REAL DEFAULT 0.0,
                    updated_ts REAL DEFAULT 0.0,
                    PRIMARY KEY (from_artist_id, to_artist_id)
                );

                CREATE TABLE IF NOT EXISTS context_weights (
                    context_key TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    weight REAL DEFAULT 0.0,
                    updated_ts REAL DEFAULT 0.0,
                    PRIMARY KEY (context_key, entity_type, entity_id)
                );

                CREATE TABLE IF NOT EXISTS remix_preferences (
                    scope TEXT PRIMARY KEY,
                    remix_affinity REAL DEFAULT 0.0,
                    block_remixes INTEGER DEFAULT 0,
                    preferred_track_id TEXT DEFAULT '',
                    updated_ts REAL DEFAULT 0.0
                );

                CREATE TABLE IF NOT EXISTS play_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    track_id TEXT NOT NULL,
                    base_norm_key TEXT DEFAULT '',
                    artist_id TEXT DEFAULT '',
                    signal REAL NOT NULL,
                    context_key TEXT DEFAULT '',
                    ts REAL NOT NULL,
                    is_recheck INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_play_events_ts ON play_events(ts);
                CREATE INDEX IF NOT EXISTS idx_play_events_track_ts ON play_events(track_id, ts);

                CREATE TABLE IF NOT EXISTS kv_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT DEFAULT ''
                );
                """
            )
            # Безопасная миграция уже существующих БД (ALTER TABLE только для недостающих колонок)
            self._ensure_columns_locked(
                "tracks",
                (
                    ("last_recheck_ts", "REAL DEFAULT 0.0"),
                    ("recheck_fails", "INTEGER DEFAULT 0"),
                    ("year", "INTEGER DEFAULT 0"),
                ),
            )
            added_artist_cols = self._ensure_columns_locked(
                "artists",
                (
                    ("plays", "INTEGER DEFAULT 0"),
                    ("skips", "INTEGER DEFAULT 0"),
                    ("likes", "INTEGER DEFAULT 0"),
                    ("dislikes", "INTEGER DEFAULT 0"),
                    ("status", "TEXT DEFAULT 'neutral'"),
                ),
            )
            self._ensure_columns_locked(
                "play_events",
                (
                    ("is_recheck", "INTEGER DEFAULT 0"),
                ),
            )
            if "plays" in added_artist_cols:
                self._conn.execute(
                    "UPDATE artists SET plays = MAX(0, completes + skips + manual_plays) WHERE plays = 0"
                )
            self._conn.execute(
                "INSERT OR IGNORE INTO engine_state(key, value) VALUES ('tracks_since_recheck', '0')"
            )
            now_ts = time.time()
            for vt in VARIANT_TYPES:
                cur.execute(
                    "INSERT OR IGNORE INTO remix_preferences(scope, remix_affinity, block_remixes, preferred_track_id, updated_ts) "
                    "VALUES (?, ?, 0, '', ?)",
                    (f"type:{vt}", DEFAULT_GLOBAL_REMIX_AFFINITY, now_ts),
                )
            self._recalculate_all_statuses_locked(now_ts)
            self._conn.commit()

    def _ensure_columns_locked(self, table: str, columns: Sequence[Tuple[str, str]]) -> List[str]:
        existing = {
            str(r[1]) for r in self._conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        added: List[str] = []
        for col_name, col_def in columns:
            if col_name not in existing:
                self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")
                added.append(col_name)
        return added

    def _recalculate_all_statuses_locked(self, now_ts: float) -> None:
        for r in self._conn.execute("SELECT * FROM artists").fetchall():
            st = compute_artist_status(
                float(r["affinity"] or 0.0),
                float(r["last_played_ts"] or 0.0),
                plays=int(r["plays"] or 0),
                skips=int(r["skips"] or 0),
                likes=int(r["likes"] or 0),
                dislikes=int(r["dislikes"] or 0),
                now=now_ts,
            )
            if st != str(r["status"] or "neutral"):
                self._conn.execute("UPDATE artists SET status = ? WHERE artist_id = ?", (st, r["artist_id"]))
        for r in self._conn.execute("SELECT * FROM genres").fetchall():
            st = compute_genre_status(
                float(r["affinity"] or 0.0),
                float(r["last_played_ts"] or 0.0),
                plays=int(r["plays"] or 0),
                skips=int(r["skips"] or 0),
                likes=int(r["likes"] or 0),
                dislikes=int(r["dislikes"] or 0),
                now=now_ts,
            )
            if st != str(r["status"] or "neutral"):
                self._conn.execute("UPDATE genres SET status = ? WHERE genre_name = ?", (st, r["genre_name"]))

    def _migrate_json_if_needed(self) -> None:
        json_path = self._json_source_path
        if json_path is None or not json_path.exists():
            return
        with self._lock:
            row = self._conn.execute("SELECT value FROM kv_meta WHERE key = 'migrated_from_json'").fetchone()
            t_cnt = int(self._conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0])
            a_cnt = int(self._conn.execute("SELECT COUNT(*) FROM artists").fetchone()[0])
            if row is not None or (t_cnt > 0 or a_cnt > 0):
                return
            try:
                raw = json.loads(json_path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    return
            except Exception as exc:
                logger.warning("Не удалось прочитать %s для миграции: %s", json_path, exc)
                return

            now_ts = time.time()
            tracks_map = raw.get("tracks") or {}
            artists_map = raw.get("artists") or {}
            cur = self._conn.cursor()

            for tid, rec in tracks_map.items():
                if not isinstance(rec, dict) or not tid:
                    continue
                title = str(rec.get("title") or "").strip()
                artist = str(rec.get("artist") or "").strip()
                is_var, vtype = detect_variant(title, "", [artist])
                bnk = build_base_norm_key(artist, title)
                comps = int(rec.get("completes", 0) or 0)
                skips = int(rec.get("skips", 0) or 0)
                mplays = int(rec.get("manual_plays", 0) or 0)
                likes = int(rec.get("likes", 0) or 0)
                dislikes = int(rec.get("dislikes", 0) or 0)
                disliked = 1 if bool(rec.get("disliked", False)) else 0
                tw = float(rec.get("track_weight", 1.0) or 1.0)
                last_ts = float(rec.get("last_played_at", 0.0) or 0.0)
                cd = float(rec.get("cooldown_until", 0.0) or 0.0)
                plays = max(0, comps + mplays + skips)
                ewma = -3.0 if disliked else max(-2.5, min(3.0, (tw - 1.0)))
                a_norm = _norm_artist(artist.split(",", 1)[0]) if artist else ""
                cur.execute(
                    """
                    INSERT OR REPLACE INTO tracks (
                        track_id, base_norm_key, is_variant, variant_type, title, artist,
                        artist_ids, album_id, genre, cover_url, duration_sec,
                        plays, completes, skips, manual_plays, likes, dislikes, disliked,
                        track_weight, ewma_score, last_played_ts, first_heard_ts, cooldown_until
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, '', '', ?, 0.0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(tid), bnk, 1 if is_var else 0, vtype, title, artist,
                        json.dumps([a_norm] if a_norm else [], ensure_ascii=False),
                        str(rec.get("cover_url") or ""),
                        plays, comps, skips, mplays, likes, dislikes, disliked,
                        tw, ewma, last_ts, last_ts or now_ts, cd,
                    ),
                )

            for a_key, rec in artists_map.items():
                if not isinstance(rec, dict) or not a_key:
                    continue
                name = str(rec.get("name") or a_key).strip()
                aid = _norm_artist(name) or _norm_artist(str(a_key))
                if not aid:
                    continue
                score = float(rec.get("artist_score", rec.get("score", 0.0)) or 0.0)
                a_comps = int(rec.get("completes", 0) or 0)
                a_skips = int(rec.get("skips", 0) or 0)
                a_mplays = int(rec.get("manual_plays", 0) or 0)
                a_likes = int(rec.get("likes", 0) or 0)
                a_dislikes = int(rec.get("dislikes", 0) or 0)
                a_plays = max(0, a_comps + a_skips + a_mplays + a_dislikes)
                a_ts = now_ts if score != 0.0 else 0.0
                a_status = compute_artist_status(
                    score, a_ts, plays=a_plays, skips=a_skips, likes=a_likes, dislikes=a_dislikes, now=now_ts
                )
                cur.execute(
                    """
                    INSERT OR REPLACE INTO artists (
                        artist_id, name, affinity, plays, completes, skips, manual_plays, likes, dislikes,
                        status, consecutive_skips, last_played_ts
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        aid, name, score, a_plays,
                        a_comps, a_skips, a_mplays, a_likes, a_dislikes,
                        a_status, a_ts,
                    ),
                )

            for k in ("recent_track_ids", "last_featured_artists", "daily_history"):
                if k in raw:
                    self._kv_set_locked(k, raw[k])
            self._kv_set_locked("migrated_from_json", {"source": str(json_path), "ts": now_ts})
            self._conn.commit()

            # Preserve original JSON as .json.bak (only when migrating default DB, not mirrored legacy test path)
            if not self._legacy_json_mirror:
                bak_path = json_path.with_suffix(".json.bak")
                try:
                    if not bak_path.exists():
                        shutil.copy2(json_path, bak_path)
                    json_path.unlink(missing_ok=True)
                except Exception as exc:
                    logger.debug("Не удалось переместить %s -> %s: %s", json_path, bak_path, exc)
            logger.info("Миграция music_taste.json -> %s завершена (%d треков, %d артистов).", self.db_path, len(tracks_map), len(artists_map))

    def _prune_old_events(self) -> None:
        cutoff = time.time() - PLAY_EVENTS_RETENTION_SEC
        with self._lock:
            try:
                self._conn.execute("DELETE FROM play_events WHERE ts < ?", (cutoff,))
                self._conn.commit()
            except Exception:
                pass

    def _kv_get_locked(self, key: str, default: Any) -> Any:
        row = self._conn.execute("SELECT value FROM kv_meta WHERE key = ?", (key,)).fetchone()
        if row is None or not row["value"]:
            return default
        try:
            return json.loads(row["value"])
        except Exception:
            return default

    def _kv_set_locked(self, key: str, value: Any) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO kv_meta(key, value) VALUES (?, ?)",
            (key, json.dumps(value, ensure_ascii=False)),
        )

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.commit()
                self._conn.close()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Context / Gaming state
    # ------------------------------------------------------------------

    def set_gaming_mode(self, active: bool) -> None:
        with self._lock:
            self._gaming_mode = bool(active)

    def is_gaming_mode(self) -> bool:
        with self._lock:
            return bool(self._gaming_mode)

    def active_contexts(self, *, forced_context: str = "", now_struct: Optional[time.struct_time] = None) -> List[str]:
        base = forced_context.strip().lower() if forced_context else current_context_key(now_struct)
        ctxs = [base] if base else [current_context_key(now_struct)]
        if self.is_gaming_mode() and "gaming" not in ctxs:
            ctxs.append("gaming")
        return ctxs

    # ------------------------------------------------------------------
    # Persistence compatibility
    # ------------------------------------------------------------------

    def save_sync(self) -> None:
        with self._lock:
            try:
                self._conn.commit()
            except Exception:
                pass
            if self._legacy_json_mirror:
                self._write_json_mirror_locked()

    def save_async(self) -> None:
        # SQLite WAL commits are already fast & durable on every mutation; mirror legacy json if requested.
        if self._legacy_json_mirror:
            with self._lock:
                snap = self._export_json_snapshot_locked()
            target = self.storage_path

            def _write() -> None:
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    tmp = target.with_suffix(".json.tmp")
                    tmp.write_text(snap, encoding="utf-8")
                    os.replace(tmp, target)
                except Exception:
                    pass

            threading.Thread(target=_write, daemon=True, name="noira-taste-json-mirror").start()

    def flush(self) -> None:
        self.save_sync()

    def _export_json_snapshot_locked(self) -> str:
        tracks: Dict[str, Any] = {}
        for r in self._conn.execute("SELECT * FROM tracks").fetchall():
            tracks[r["track_id"]] = {
                "title": r["title"],
                "artist": r["artist"],
                "cover_url": r["cover_url"],
                "track_weight": r["track_weight"],
                "ewma_score": r["ewma_score"],
                "completes": r["completes"],
                "skips": r["skips"],
                "manual_plays": r["manual_plays"],
                "likes": r["likes"],
                "dislikes": r["dislikes"],
                "disliked": bool(r["disliked"]),
                "last_played_at": r["last_played_ts"],
                "cooldown_until": r["cooldown_until"],
                "base_norm_key": r["base_norm_key"],
                "is_variant": bool(r["is_variant"]),
                "variant_type": r["variant_type"],
            }
        artists: Dict[str, Any] = {}
        for r in self._conn.execute("SELECT * FROM artists").fetchall():
            artists[r["artist_id"]] = {
                "name": r["name"],
                "artist_id": r["artist_id"],
                "artist_score": r["affinity"],
                "completes": r["completes"],
                "skips": r["skips"],
                "manual_plays": r["manual_plays"],
                "likes": r["likes"],
                "dislikes": r["dislikes"],
            }
        payload = {
            "version": 2,
            "tracks": tracks,
            "artists": artists,
            "recent_track_ids": self._kv_get_locked("recent_track_ids", []),
            "last_featured_artists": self._kv_get_locked("last_featured_artists", []),
            "daily_history": self._kv_get_locked("daily_history", {"date": self._today_str(), "tracks": []}),
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def _write_json_mirror_locked(self) -> None:
        try:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.storage_path.with_suffix(".json.tmp")
            tmp.write_text(self._export_json_snapshot_locked(), encoding="utf-8")
            os.replace(tmp, self.storage_path)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Internal row upsert helpers
    # ------------------------------------------------------------------

    def _ensure_track_locked(self, info: Dict[str, Any], now_ts: float) -> sqlite3.Row:
        tid = info["id"]
        row = self._conn.execute("SELECT * FROM tracks WHERE track_id = ?", (tid,)).fetchone()
        is_var, vtype = detect_variant(info["title"], info["version"], info["artists"])
        bnk = build_base_norm_key(info["artist"], info["title"], info["version"])
        if row is None:
            self._conn.execute(
                """
                INSERT INTO tracks (
                    track_id, base_norm_key, is_variant, variant_type, title, artist,
                    artist_ids, album_id, genre, cover_url, duration_sec, year,
                    plays, completes, skips, manual_plays, likes, dislikes, disliked,
                    track_weight, ewma_score, last_played_ts, first_heard_ts, cooldown_until
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, 0, 0, 0, 0, 1.0, 0.0, 0.0, ?, 0.0)
                """,
                (
                    tid, bnk, 1 if is_var else 0, vtype, info["title"], info["artist"],
                    json.dumps(info["artist_ids"], ensure_ascii=False),
                    info["album_id"], info["genre"], info["cover_url"], info["duration_sec"],
                    int(info.get("year") or 0),
                    now_ts,
                ),
            )
            return self._conn.execute("SELECT * FROM tracks WHERE track_id = ?", (tid,)).fetchone()

        updates: List[str] = []
        params: List[Any] = []
        if bnk and not row["base_norm_key"]:
            updates.append("base_norm_key = ?")
            params.append(bnk)
        if info["title"] and not row["title"]:
            updates.append("title = ?")
            params.append(info["title"])
        if info["artist"] and not row["artist"]:
            updates.append("artist = ?")
            params.append(info["artist"])
        if info["album_id"] and not row["album_id"]:
            updates.append("album_id = ?")
            params.append(info["album_id"])
        if info["genre"] and not row["genre"]:
            updates.append("genre = ?")
            params.append(info["genre"])
        if info["cover_url"] and not row["cover_url"]:
            updates.append("cover_url = ?")
            params.append(info["cover_url"])
        if info["duration_sec"] > 0 and float(row["duration_sec"] or 0.0) <= 0.0:
            updates.append("duration_sec = ?")
            params.append(info["duration_sec"])
        if info.get("year", 0) > 0 and int(row["year"] or 0) <= 0:
            updates.append("year = ?")
            params.append(int(info["year"]))
        if is_var and not row["is_variant"]:
            updates.append("is_variant = 1, variant_type = ?")
            params.append(vtype)
        if updates:
            params.append(tid)
            self._conn.execute(f"UPDATE tracks SET {', '.join(updates)} WHERE track_id = ?", params)
            row = self._conn.execute("SELECT * FROM tracks WHERE track_id = ?", (tid,)).fetchone()
        return row

    def _ensure_artist_locked(self, artist_id: str, artist_name: str) -> Optional[sqlite3.Row]:
        aid = _norm_artist(artist_id or artist_name)
        if not aid:
            return None
        row = self._conn.execute("SELECT * FROM artists WHERE artist_id = ?", (aid,)).fetchone()
        if row is None:
            self._conn.execute(
                "INSERT INTO artists(artist_id, name, affinity, plays, completes, skips, manual_plays, likes, dislikes, status, consecutive_skips, last_played_ts) "
                "VALUES (?, ?, 0.0, 0, 0, 0, 0, 0, 0, 'neutral', 0, 0.0)",
                (aid, (artist_name or artist_id).strip()),
            )
            return self._conn.execute("SELECT * FROM artists WHERE artist_id = ?", (aid,)).fetchone()
        if artist_name.strip() and (not row["name"] or row["name"] == aid):
            self._conn.execute("UPDATE artists SET name = ? WHERE artist_id = ?", (artist_name.strip(), aid))
        return row

    def _ensure_genre_locked(self, genre_name: str) -> Optional[sqlite3.Row]:
        g = _norm_genre(genre_name)
        if not g:
            return None
        row = self._conn.execute("SELECT * FROM genres WHERE genre_name = ?", (g,)).fetchone()
        if row is None:
            self._conn.execute(
                "INSERT INTO genres(genre_name, affinity, plays, skips, likes, dislikes, status, last_played_ts) "
                "VALUES (?, 0.0, 0, 0, 0, 0, 'neutral', 0.0)",
                (g,),
            )
            return self._conn.execute("SELECT * FROM genres WHERE genre_name = ?", (g,)).fetchone()
        return row

    def _update_artist_stats_locked(
        self,
        artist_id: str,
        artist_name: str,
        *,
        delta: float,
        plays_inc: int = 0,
        completes_inc: int = 0,
        skips_inc: int = 0,
        manual_plays_inc: int = 0,
        likes_inc: int = 0,
        dislikes_inc: int = 0,
        reset_consec_skips: bool = False,
        inc_consec_skips: bool = False,
        ts: float,
    ) -> None:
        arow = self._ensure_artist_locked(artist_id, artist_name)
        if arow is None:
            return
        aid = str(arow["artist_id"])
        new_aff = round(float(arow["affinity"] or 0.0) + float(delta), 4)
        new_plays = max(0, int(arow["plays"] or 0) + int(plays_inc))
        new_comp = max(0, int(arow["completes"] or 0) + int(completes_inc))
        new_skips = max(0, int(arow["skips"] or 0) + int(skips_inc))
        new_mplays = max(0, int(arow["manual_plays"] or 0) + int(manual_plays_inc))
        new_likes = max(0, int(arow["likes"] or 0) + int(likes_inc))
        new_dislikes = max(0, int(arow["dislikes"] or 0) + int(dislikes_inc))
        consec = 0 if reset_consec_skips else (int(arow["consecutive_skips"] or 0) + (1 if inc_consec_skips else 0))
        new_status = compute_artist_status(
            new_aff, ts, plays=new_plays, skips=new_skips, likes=new_likes, dislikes=new_dislikes, now=ts
        )
        self._conn.execute(
            "UPDATE artists SET affinity=?, plays=?, completes=?, skips=?, manual_plays=?, likes=?, dislikes=?, status=?, consecutive_skips=?, last_played_ts=? WHERE artist_id=?",
            (new_aff, new_plays, new_comp, new_skips, new_mplays, new_likes, new_dislikes, new_status, consec, ts, aid),
        )

    def _update_genre_stats_locked(
        self,
        genre_name: str,
        *,
        delta: float,
        plays_inc: int = 0,
        skips_inc: int = 0,
        likes_inc: int = 0,
        dislikes_inc: int = 0,
        ts: float,
    ) -> None:
        grow = self._ensure_genre_locked(genre_name)
        if grow is None:
            return
        g = str(grow["genre_name"])
        new_aff = round(float(grow["affinity"] or 0.0) + float(delta), 4)
        new_plays = max(0, int(grow["plays"] or 0) + int(plays_inc))
        new_skips = max(0, int(grow["skips"] or 0) + int(skips_inc))
        new_likes = max(0, int(grow["likes"] or 0) + int(likes_inc))
        new_dislikes = max(0, int(grow["dislikes"] or 0) + int(dislikes_inc))
        new_status = compute_genre_status(
            new_aff, ts, plays=new_plays, skips=new_skips, likes=new_likes, dislikes=new_dislikes, now=ts
        )
        self._conn.execute(
            "UPDATE genres SET affinity=?, plays=?, skips=?, likes=?, dislikes=?, status=?, last_played_ts=? WHERE genre_name=?",
            (new_aff, new_plays, new_skips, new_likes, new_dislikes, new_status, ts, g),
        )

    def _push_recent_locked(self, tid: str) -> None:
        if not tid:
            return
        recent = list(self._kv_get_locked("recent_track_ids", []) or [])
        if tid in recent:
            recent.remove(tid)
        recent.append(tid)
        if len(recent) > RECENT_HISTORY_LIMIT:
            del recent[:-RECENT_HISTORY_LIMIT]
        self._kv_set_locked("recent_track_ids", recent)

    def _update_remix_pref_locked(
        self,
        *,
        is_variant: bool,
        variant_type: str,
        base_norm_key: str,
        track_id: str,
        signal: float,
        liked: bool,
        disliked: bool,
        now_ts: float,
    ) -> None:
        if not is_variant:
            return
        song_scope = f"song:{base_norm_key}" if base_norm_key else ""
        type_scope = f"type:{variant_type}" if variant_type and variant_type != "original" else ""

        if liked or signal >= 1.0:
            boost = 0.65 if liked else 0.35
            if song_scope:
                row = self._conn.execute("SELECT * FROM remix_preferences WHERE scope = ?", (song_scope,)).fetchone()
                cur_aff = float(row["remix_affinity"]) if row else 0.0
                new_aff = max(-3.0, min(3.0, cur_aff + boost))
                self._conn.execute(
                    "INSERT OR REPLACE INTO remix_preferences(scope, remix_affinity, block_remixes, preferred_track_id, updated_ts) "
                    "VALUES (?, ?, 0, ?, ?)",
                    (song_scope, round(new_aff, 4), track_id, now_ts),
                )
            if type_scope:
                row = self._conn.execute("SELECT * FROM remix_preferences WHERE scope = ?", (type_scope,)).fetchone()
                cur_aff = float(row["remix_affinity"]) if row else DEFAULT_GLOBAL_REMIX_AFFINITY
                new_aff = max(-3.0, min(3.0, cur_aff + (0.25 if liked else 0.12)))
                self._conn.execute(
                    "INSERT OR REPLACE INTO remix_preferences(scope, remix_affinity, block_remixes, preferred_track_id, updated_ts) "
                    "VALUES (?, ?, 0, '', ?)",
                    (type_scope, round(new_aff, 4), now_ts),
                )
        elif disliked or signal <= -0.5:
            penalty = -0.35 if disliked else -0.15
            if song_scope:
                row = self._conn.execute("SELECT * FROM remix_preferences WHERE scope = ?", (song_scope,)).fetchone()
                cur_aff = float(row["remix_affinity"]) if row else 0.0
                new_aff = max(-3.0, min(3.0, cur_aff + (-0.8 if disliked else -0.4)))
                self._conn.execute(
                    "INSERT OR REPLACE INTO remix_preferences(scope, remix_affinity, block_remixes, preferred_track_id, updated_ts) "
                    "VALUES (?, ?, 1, '', ?)",
                    (song_scope, round(new_aff, 4), now_ts),
                )
            if type_scope:
                row = self._conn.execute("SELECT * FROM remix_preferences WHERE scope = ?", (type_scope,)).fetchone()
                cur_aff = float(row["remix_affinity"]) if row else DEFAULT_GLOBAL_REMIX_AFFINITY
                new_aff = max(-3.0, min(3.0, cur_aff + penalty))
                self._conn.execute(
                    "INSERT OR REPLACE INTO remix_preferences(scope, remix_affinity, block_remixes, preferred_track_id, updated_ts) "
                    "VALUES (?, ?, 0, '', ?)",
                    (type_scope, round(new_aff, 4), now_ts),
                )

    def _update_context_weights_locked(self, ctxs: List[str], artist_id: str, genre: str, signal: float, now_ts: float) -> None:
        delta = max(-0.6, min(0.6, signal * 0.25))
        if abs(delta) < 1e-6:
            return
        for ck in ctxs:
            if artist_id:
                row = self._conn.execute(
                    "SELECT weight FROM context_weights WHERE context_key = ? AND entity_type = 'artist' AND entity_id = ?",
                    (ck, artist_id),
                ).fetchone()
                val = max(-3.0, min(3.0, (float(row["weight"]) if row else 0.0) + delta))
                self._conn.execute(
                    "INSERT OR REPLACE INTO context_weights(context_key, entity_type, entity_id, weight, updated_ts) "
                    "VALUES (?, 'artist', ?, ?, ?)",
                    (ck, artist_id, round(val, 4), now_ts),
                )
            if genre:
                row = self._conn.execute(
                    "SELECT weight FROM context_weights WHERE context_key = ? AND entity_type = 'genre' AND entity_id = ?",
                    (ck, genre),
                ).fetchone()
                val = max(-3.0, min(3.0, (float(row["weight"]) if row else 0.0) + delta))
                self._conn.execute(
                    "INSERT OR REPLACE INTO context_weights(context_key, entity_type, entity_id, weight, updated_ts) "
                    "VALUES (?, 'genre', ?, ?, ?)",
                    (ck, genre, round(val, 4), now_ts),
                )

    def update_transition(
        self,
        from_artist: str,
        to_artist: str,
        signal: float,
        *,
        now: Optional[float] = None,
    ) -> None:
        f_id = _norm_artist(from_artist)
        t_id = _norm_artist(to_artist)
        if not f_id or not t_id or f_id == t_id:
            return
        delta = 0.35 if signal >= 0.8 else (-0.25 if signal <= -0.5 else 0.0)
        if delta == 0.0:
            return
        ts = float(now if now is not None else time.time())
        with self._lock:
            row = self._conn.execute(
                "SELECT weight FROM transitions WHERE from_artist_id = ? AND to_artist_id = ?",
                (f_id, t_id),
            ).fetchone()
            new_w = max(-2.0, min(5.0, (float(row["weight"]) if row else 0.0) + delta))
            self._conn.execute(
                "INSERT OR REPLACE INTO transitions(from_artist_id, to_artist_id, weight, updated_ts) "
                "VALUES (?, ?, ?, ?)",
                (f_id, t_id, round(new_w, 4), ts),
            )
            self._conn.commit()

    def record_signal(
        self,
        meta: Any,
        signal: float,
        *,
        label: str = "signal",
        prev_artist: str = "",
        context_key: str = "",
        is_recheck: Optional[bool] = None,
        now: Optional[float] = None,
        save: bool = True,
    ) -> None:
        """Applies weighted signal S in [-3.0, +3.0] to SQLite tables."""
        info = _extract_full_meta(meta)
        tid = info["id"]
        if not tid:
            return
        recheck_flag = _is_recheck_meta(meta) if is_recheck is None else bool(is_recheck)
        if recheck_flag and label in ("repeat", "full_listen", "like", "instant_skip", "early_skip", "dislike"):
            self.apply_recheck_outcome(meta, label, now=now)
            return
        s = max(-3.0, min(3.0, float(signal)))
        if s == 0.0:
            return
        ts = float(now if now is not None else time.time())
        ctxs = self.active_contexts(forced_context=context_key)
        is_var, vtype = detect_variant(info["title"], info["version"], info["artists"])
        bnk = build_base_norm_key(info["artist"], info["title"], info["version"])
        aid = _norm_artist(info["artist"] or info["artist_id"])

        with self._lock:
            trow = self._ensure_track_locked(info, ts)
            old_ewma = float(trow["ewma_score"] or 0.0)
            old_plays = int(trow["plays"] or 0)
            new_ewma = s if old_plays == 0 and old_ewma == 0.0 else (0.7 * old_ewma + 0.3 * s)
            new_ewma = max(-3.0, min(3.0, round(new_ewma, 4)))
            new_plays = old_plays + (1 if label in ("full_listen", "instant_skip", "early_skip", "late_skip", "manual_play") else 0)
            self._conn.execute(
                "UPDATE tracks SET ewma_score = ?, plays = ?, last_played_ts = ? WHERE track_id = ?",
                (new_ewma, new_plays, ts, tid),
            )
            if label == "repeat":
                self._update_artist_stats_locked(aid, info["artist"], delta=0.50, reset_consec_skips=True, ts=ts)
                self._update_genre_stats_locked(info["genre"], delta=0.25, ts=ts)
            elif label == "late_skip":
                self._update_artist_stats_locked(aid, info["artist"], delta=0.0, plays_inc=1, ts=ts)
                self._update_genre_stats_locked(info["genre"], delta=0.0, plays_inc=1, ts=ts)
            self._update_context_weights_locked(ctxs, aid, info["genre"], s, ts)
            self._update_remix_pref_locked(
                is_variant=is_var,
                variant_type=vtype,
                base_norm_key=bnk,
                track_id=tid,
                signal=s,
                liked=(label == "like"),
                disliked=(label == "dislike"),
                now_ts=ts,
            )
            self._conn.execute(
                "INSERT INTO play_events(track_id, base_norm_key, artist_id, signal, context_key, ts, is_recheck) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (tid, bnk, aid, s, ctxs[0], ts, 1 if recheck_flag else 0),
            )
            self._conn.commit()
        if prev_artist and info["artist"]:
            self.update_transition(prev_artist, info["artist"], s, now=ts)
        if save and self._legacy_json_mirror:
            self.save_async()

    # ------------------------------------------------------------------
    # Classic / Public event recorders (backward compatible + SQLite rich)
    # ------------------------------------------------------------------

    def record_daily_play(self, meta: Any, *, now: Optional[float] = None, save: bool = True) -> None:
        info = _extract_full_meta(meta)
        tid = info["id"]
        if not tid:
            return
        ts = float(now if now is not None else time.time())
        duration_ms = int(round(info["duration_sec"] * 1000))
        source_type = str(getattr(meta, "source_type", "") or (meta.get("source_type", "") if isinstance(meta, dict) else "") or "search")
        stream_entry = str(getattr(meta, "stream_entry", "") or (meta.get("stream_entry", "") if isinstance(meta, dict) else "") or "")
        local_path = str(getattr(meta, "local_path", "") or (meta.get("local_path", "") if isinstance(meta, dict) else "") or "")
        entry = {
            "id": tid,
            "title": info["title"] or "Без названия",
            "artist": info["artist"],
            "cover_url": info["cover_url"],
            "duration_ms": duration_ms,
            "source_type": source_type,
            "stream_entry": stream_entry,
            "local_path": local_path,
            "liked": bool(info["liked"]),
            "played_at": ts,
        }
        today = self._today_str()
        with self._lock:
            dh = self._kv_get_locked("daily_history", {"date": today, "tracks": []})
            if not isinstance(dh, dict) or dh.get("date") != today or not isinstance(dh.get("tracks"), list):
                dh = {"date": today, "tracks": []}
            tracks = [t for t in dh["tracks"] if str(t.get("id") or "") != tid]
            tracks.insert(0, entry)
            dh["tracks"] = tracks[:100]
            self._kv_set_locked("daily_history", dh)
            self._conn.commit()
        if save and self._legacy_json_mirror:
            self.save_async()

    def get_daily_tracks(self) -> List[Dict[str, Any]]:
        today = self._today_str()
        with self._lock:
            dh = self._kv_get_locked("daily_history", {"date": today, "tracks": []})
            if not isinstance(dh, dict) or dh.get("date") != today:
                return []
            return [dict(t) for t in dh.get("tracks") or []]

    def get_daily_count(self) -> int:
        return len(self.get_daily_tracks())

    def get_top_artists(self, limit: int = 5, *, now: Optional[float] = None) -> List[str]:
        cur = float(now if now is not None else time.time())
        with self._lock:
            rows = self._conn.execute("SELECT name, affinity, last_played_ts FROM artists").fetchall()
        scored: List[Tuple[str, float]] = []
        for r in rows:
            nm = str(r["name"] or "").strip()
            if not nm:
                continue
            eff = apply_time_decay(float(r["affinity"] or 0.0), float(r["last_played_ts"] or 0.0), now=cur)
            if eff >= 0.0:
                scored.append((nm, eff))
        scored.sort(key=lambda x: x[1], reverse=True)
        return [nm for nm, _ in scored[:limit]]

    def record_full_listen(
        self,
        meta: Any,
        *,
        prev_artist: str = "",
        is_recheck: Optional[bool] = None,
        now: Optional[float] = None,
        save: bool = True,
    ) -> None:
        info = _extract_full_meta(meta)
        tid = info["id"]
        if not tid:
            return
        recheck_flag = _is_recheck_meta(meta) if is_recheck is None else bool(is_recheck)
        if recheck_flag:
            self.apply_recheck_outcome(meta, "full_listen", now=now)
            return
        ts = float(now if now is not None else time.time())
        is_var, vtype = detect_variant(info["title"], info["version"], info["artists"])
        bnk = build_base_norm_key(info["artist"], info["title"], info["version"])
        aid = _norm_artist(info["artist"] or info["artist_id"])
        with self._lock:
            trow = self._ensure_track_locked(info, ts)
            disliked = bool(trow["disliked"])
            new_w = float(trow["track_weight"] or 1.0)
            if not disliked:
                new_w = round(max(MIN_TRACK_WEIGHT, min(MAX_TRACK_WEIGHT, new_w + 0.35)), 4)
            old_ewma = float(trow["ewma_score"] or 0.0)
            new_ewma = round(max(-3.0, min(3.0, 1.0 if int(trow["plays"] or 0) == 0 and old_ewma == 0.0 else (0.7 * old_ewma + 0.3 * 1.0))), 4)
            self._conn.execute(
                "UPDATE tracks SET track_weight=?, ewma_score=?, plays=plays+1, completes=completes+1, last_played_ts=?, cooldown_until=0.0 WHERE track_id=?",
                (new_w, new_ewma, ts, tid),
            )
            self._update_artist_stats_locked(
                aid, info["artist"], delta=0.35, plays_inc=1, completes_inc=1, reset_consec_skips=True, ts=ts
            )
            self._update_genre_stats_locked(info["genre"], delta=0.20, plays_inc=1, ts=ts)
            ctxs = self.active_contexts()
            self._update_context_weights_locked(ctxs, aid, info["genre"], 1.0, ts)
            self._update_remix_pref_locked(
                is_variant=is_var, variant_type=vtype, base_norm_key=bnk,
                track_id=tid, signal=1.0, liked=False, disliked=False, now_ts=ts,
            )
            self._conn.execute(
                "INSERT INTO play_events(track_id, base_norm_key, artist_id, signal, context_key, ts, is_recheck) VALUES (?, ?, ?, 1.0, ?, ?, 0)",
                (tid, bnk, aid, ctxs[0], ts),
            )
            self._push_recent_locked(tid)
            self._conn.commit()
        if prev_artist and info["artist"]:
            self.update_transition(prev_artist, info["artist"], 1.0, now=ts)
        if save and self._legacy_json_mirror:
            self.save_async()

    def record_manual_play(self, meta: Any, *, now: Optional[float] = None, save: bool = True) -> None:
        info = _extract_full_meta(meta)
        tid = info["id"]
        if not tid:
            return
        ts = float(now if now is not None else time.time())
        aid = _norm_artist(info["artist"] or info["artist_id"])
        with self._lock:
            trow = self._ensure_track_locked(info, ts)
            new_w = float(trow["track_weight"] or 1.0)
            if not bool(trow["disliked"]):
                new_w = round(max(MIN_TRACK_WEIGHT, min(MAX_TRACK_WEIGHT, new_w + 0.50)), 4)
            self._conn.execute(
                "UPDATE tracks SET track_weight=?, plays=plays+1, manual_plays=manual_plays+1, last_played_ts=?, cooldown_until=0.0 WHERE track_id=?",
                (new_w, ts, tid),
            )
            self._update_artist_stats_locked(
                aid, info["artist"], delta=0.35, plays_inc=1, manual_plays_inc=1, ts=ts
            )
            self._push_recent_locked(tid)
            self._conn.commit()
        if save and self._legacy_json_mirror:
            self.save_async()

    def record_like(
        self,
        meta: Any,
        *,
        liked: bool = True,
        prev_artist: str = "",
        is_recheck: Optional[bool] = None,
        now: Optional[float] = None,
        save: bool = True,
    ) -> None:
        info = _extract_full_meta(meta)
        tid = info["id"]
        if not tid or not liked:
            return
        recheck_flag = _is_recheck_meta(meta) if is_recheck is None else bool(is_recheck)
        if recheck_flag:
            self.apply_recheck_outcome(meta, "like", now=now)
            return
        ts = float(now if now is not None else time.time())
        is_var, vtype = detect_variant(info["title"], info["version"], info["artists"])
        bnk = build_base_norm_key(info["artist"], info["title"], info["version"])
        aid = _norm_artist(info["artist"] or info["artist_id"])
        with self._lock:
            trow = self._ensure_track_locked(info, ts)
            new_w = round(min(MAX_TRACK_WEIGHT, max(MIN_TRACK_WEIGHT, float(trow["track_weight"] or 1.0)) + 0.80), 4)
            old_ewma = float(trow["ewma_score"] or 0.0)
            new_ewma = round(max(-3.0, min(3.0, max(old_ewma, 0.7 * old_ewma + 0.3 * 2.5))), 4)
            self._conn.execute(
                "UPDATE tracks SET disliked=0, track_weight=?, ewma_score=?, likes=likes+1, cooldown_until=0.0 WHERE track_id=?",
                (new_w, new_ewma, tid),
            )
            self._update_artist_stats_locked(
                aid, info["artist"], delta=0.70, likes_inc=1, reset_consec_skips=True, ts=ts
            )
            self._update_genre_stats_locked(info["genre"], delta=0.35, likes_inc=1, ts=ts)
            ctxs = self.active_contexts()
            self._update_context_weights_locked(ctxs, aid, info["genre"], 2.5, ts)
            self._update_remix_pref_locked(
                is_variant=is_var, variant_type=vtype, base_norm_key=bnk,
                track_id=tid, signal=2.5, liked=True, disliked=False, now_ts=ts,
            )
            self._conn.execute(
                "INSERT INTO play_events(track_id, base_norm_key, artist_id, signal, context_key, ts, is_recheck) VALUES (?, ?, ?, 2.5, ?, ?, 0)",
                (tid, bnk, aid, ctxs[0], ts),
            )
            self._conn.commit()
        if prev_artist and info["artist"]:
            self.update_transition(prev_artist, info["artist"], 2.5, now=ts)
        if save and self._legacy_json_mirror:
            self.save_async()

    def record_early_skip(
        self,
        meta: Any,
        *,
        played_seconds: float = 0.0,
        duration_seconds: float = 0.0,
        prev_artist: str = "",
        is_recheck: Optional[bool] = None,
        now: Optional[float] = None,
        save: bool = True,
    ) -> bool:
        """Фиксирует ранний скип (< 35% трека и > 2 сек). Возвращает True, если засчитано."""
        if played_seconds <= 2.0:
            return False
        if duration_seconds > 0.0 and (played_seconds / duration_seconds) >= 0.35:
            return False
        info = _extract_full_meta(meta)
        tid = info["id"]
        if not tid:
            return False
        is_instant = played_seconds < 8.0
        recheck_flag = _is_recheck_meta(meta) if is_recheck is None else bool(is_recheck)
        if recheck_flag:
            self.apply_recheck_outcome(meta, "instant_skip" if is_instant else "early_skip", now=now)
            return True
        ts = float(now if now is not None else time.time())
        sig = -1.0 if is_instant else -0.5
        a_delta = -0.25 if is_instant else -0.15
        g_delta = -0.12 if is_instant else -0.08
        is_var, vtype = detect_variant(info["title"], info["version"], info["artists"])
        bnk = build_base_norm_key(info["artist"], info["title"], info["version"])
        aid = _norm_artist(info["artist"] or info["artist_id"])
        with self._lock:
            trow = self._ensure_track_locked(info, ts)
            new_w = float(trow["track_weight"] or 1.0)
            if not bool(trow["disliked"]):
                new_w = round(max(MIN_TRACK_WEIGHT, min(MAX_TRACK_WEIGHT, new_w * 0.55)), 4)
            old_ewma = float(trow["ewma_score"] or 0.0)
            new_ewma = round(max(-3.0, min(3.0, 0.7 * old_ewma + 0.3 * sig)), 4)
            self._conn.execute(
                "UPDATE tracks SET track_weight=?, ewma_score=?, plays=plays+1, skips=skips+1, last_played_ts=?, cooldown_until=? WHERE track_id=?",
                (new_w, new_ewma, ts, ts + EARLY_SKIP_COOLDOWN_SEC, tid),
            )
            self._update_artist_stats_locked(
                aid, info["artist"], delta=a_delta, plays_inc=1, skips_inc=1, inc_consec_skips=True, ts=ts
            )
            self._update_genre_stats_locked(
                info["genre"], delta=g_delta, plays_inc=1, skips_inc=1, ts=ts
            )
            ctxs = self.active_contexts()
            self._update_context_weights_locked(ctxs, aid, info["genre"], sig, ts)
            self._update_remix_pref_locked(
                is_variant=is_var, variant_type=vtype, base_norm_key=bnk,
                track_id=tid, signal=sig, liked=False, disliked=False, now_ts=ts,
            )
            self._conn.execute(
                "INSERT INTO play_events(track_id, base_norm_key, artist_id, signal, context_key, ts, is_recheck) VALUES (?, ?, ?, ?, ?, ?, 0)",
                (tid, bnk, aid, sig, ctxs[0], ts),
            )
            self._push_recent_locked(tid)
            self._conn.commit()
        if prev_artist and info["artist"]:
            self.update_transition(prev_artist, info["artist"], sig, now=ts)
        if save and self._legacy_json_mirror:
            self.save_async()
        return True

    def record_dislike(
        self,
        meta: Any,
        *,
        prev_artist: str = "",
        is_recheck: Optional[bool] = None,
        now: Optional[float] = None,
        save: bool = True,
    ) -> None:
        info = _extract_full_meta(meta)
        tid = info["id"]
        if not tid:
            return
        recheck_flag = _is_recheck_meta(meta) if is_recheck is None else bool(is_recheck)
        if recheck_flag:
            self.apply_recheck_outcome(meta, "dislike", now=now)
            return
        ts = float(now if now is not None else time.time())
        is_var, vtype = detect_variant(info["title"], info["version"], info["artists"])
        bnk = build_base_norm_key(info["artist"], info["title"], info["version"])
        aid = _norm_artist(info["artist"] or info["artist_id"])
        with self._lock:
            self._ensure_track_locked(info, ts)
            self._conn.execute(
                "UPDATE tracks SET track_weight=0.0, ewma_score=-3.0, disliked=1, dislikes=dislikes+1, last_played_ts=?, cooldown_until=? WHERE track_id=?",
                (ts, ts + EARLY_SKIP_COOLDOWN_SEC * 30.0, tid),
            )
            self._update_artist_stats_locked(
                aid, info["artist"], delta=-0.60, plays_inc=1, dislikes_inc=1, inc_consec_skips=True, ts=ts
            )
            self._update_genre_stats_locked(
                info["genre"], delta=-0.25, plays_inc=1, dislikes_inc=1, ts=ts
            )
            ctxs = self.active_contexts()
            self._update_context_weights_locked(ctxs, aid, info["genre"], -3.0, ts)
            self._update_remix_pref_locked(
                is_variant=is_var, variant_type=vtype, base_norm_key=bnk,
                track_id=tid, signal=-3.0, liked=False, disliked=True, now_ts=ts,
            )
            self._conn.execute(
                "INSERT INTO play_events(track_id, base_norm_key, artist_id, signal, context_key, ts, is_recheck) VALUES (?, ?, ?, -3.0, ?, ?, 0)",
                (tid, bnk, aid, ctxs[0], ts),
            )
            self._push_recent_locked(tid)
            self._conn.commit()
        if prev_artist and info["artist"]:
            self.update_transition(prev_artist, info["artist"], -3.0, now=ts)
        if save and self._legacy_json_mirror:
            self.save_async()

    def record_playback_outcome(
        self,
        meta: Any,
        *,
        played_seconds: float,
        duration_seconds: float,
        auto_advance: bool = False,
        paused_by_lock: bool = False,
        prev_artist: str = "",
        is_recheck: Optional[bool] = None,
        now: Optional[float] = None,
    ) -> str:
        """Автоматически классифицирует исход прослушивания. При Win+L / ручной паузе S=0."""
        if paused_by_lock:
            return "protected"
        recheck_flag = _is_recheck_meta(meta) if is_recheck is None else bool(is_recheck)
        ratio = (played_seconds / duration_seconds) if duration_seconds > 0.0 else 0.0
        if auto_advance or (duration_seconds > 5.0 and ratio >= 0.80):
            self.record_full_listen(meta, prev_artist=prev_artist, is_recheck=recheck_flag, now=now)
            return "full_listen"
        if not auto_advance and played_seconds >= 8.0 and 0.35 <= ratio < 0.75:
            self.record_signal(meta, +0.1, label="late_skip", prev_artist=prev_artist, is_recheck=recheck_flag, now=now)
            return "late_skip"
        if not auto_advance and self.record_early_skip(
            meta,
            played_seconds=played_seconds,
            duration_seconds=duration_seconds,
            prev_artist=prev_artist,
            is_recheck=recheck_flag,
            now=now,
        ):
            return "instant_skip" if played_seconds < 8.0 else "early_skip"
        info = _extract_full_meta(meta)
        if info["id"]:
            ts_val = float(now if now is not None else time.time())
            with self._lock:
                self._ensure_track_locked(info, ts_val)
                self._conn.execute(
                    "UPDATE tracks SET last_played_ts=? WHERE track_id=?",
                    (ts_val, info["id"]),
                )
                self._push_recent_locked(info["id"])
                self._conn.commit()
        return "neutral"

    # ------------------------------------------------------------------
    # Проверка вкуса (1 нелюбимый трек раз в 100 треков)
    # ------------------------------------------------------------------

    def get_engine_state(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute("SELECT value FROM engine_state WHERE key = ?", (str(key),)).fetchone()
            return str(row[0]) if row is not None and row[0] is not None else default

    def set_engine_state(self, key: str, value: Any) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO engine_state(key, value) VALUES (?, ?)",
                (str(key), str(value)),
            )
            self._conn.commit()

    def get_tracks_since_recheck(self) -> int:
        raw = self.get_engine_state("tracks_since_recheck", "0")
        try:
            return max(0, int(raw))
        except (TypeError, ValueError):
            return 0

    def increment_tracks_since_recheck(self, delta: int = 1) -> int:
        with self._lock:
            row = self._conn.execute("SELECT value FROM engine_state WHERE key = 'tracks_since_recheck'").fetchone()
            try:
                cur = max(0, int(row[0])) if row is not None and row[0] is not None else 0
            except (TypeError, ValueError):
                cur = 0
            nxt = max(0, cur + int(delta))
            self._conn.execute(
                "INSERT OR REPLACE INTO engine_state(key, value) VALUES ('tracks_since_recheck', ?)",
                (str(nxt),),
            )
            self._conn.commit()
            return nxt

    def reset_tracks_since_recheck(self) -> None:
        self.set_engine_state("tracks_since_recheck", "0")

    def pick_recheck_candidate(
        self,
        *,
        candidate_filter: Optional[Callable[[Dict[str, Any]], bool]] = None,
        rng: Optional[random.Random] = None,
        now: Optional[float] = None,
    ) -> Optional[Dict[str, Any]]:
        """Подбирает 1 трек для «Проверки вкуса» с экспоненциальным кулдауном."""
        cur = float(now if now is not None else time.time())
        r = rng or random
        with self._lock:
            disliked_artists = {
                str(ar["artist_id"])
                for ar in self._conn.execute("SELECT * FROM artists").fetchall()
                if compute_artist_status(
                    float(ar["affinity"] or 0.0),
                    float(ar["last_played_ts"] or 0.0),
                    plays=int(ar["plays"] or 0),
                    skips=int(ar["skips"] or 0),
                    likes=int(ar["likes"] or 0),
                    dislikes=int(ar["dislikes"] or 0),
                    now=cur,
                ) == "disliked"
            }
            disliked_genres = {
                str(gr["genre_name"])
                for gr in self._conn.execute("SELECT * FROM genres").fetchall()
                if compute_genre_status(
                    float(gr["affinity"] or 0.0),
                    float(gr["last_played_ts"] or 0.0),
                    plays=int(gr["plays"] or 0),
                    skips=int(gr["skips"] or 0),
                    likes=int(gr["likes"] or 0),
                    dislikes=int(gr["dislikes"] or 0),
                    now=cur,
                ) == "disliked"
            }
            rows = self._conn.execute("SELECT * FROM tracks").fetchall()

        eligible: List[Dict[str, Any]] = []
        for row in rows:
            d = dict(row)
            a_id = _norm_artist(str(d.get("artist") or "").split(",", 1)[0])
            g_name = _norm_genre(str(d.get("genre") or ""))
            is_bad = (
                bool(d.get("disliked"))
                or float(d.get("ewma_score") or 0.0) <= -0.8
                or (a_id and a_id in disliked_artists)
                or (g_name and g_name in disliked_genres)
            )
            if not is_bad:
                continue
            fails = int(d.get("recheck_fails") or 0)
            last_neg_or_check = max(float(d.get("last_played_ts") or 0.0), float(d.get("last_recheck_ts") or 0.0))
            if last_neg_or_check > 0.0 and (cur - last_neg_or_check) < recheck_cooldown_sec(fails):
                continue
            if candidate_filter is not None:
                try:
                    if not bool(candidate_filter(d)):
                        continue
                except Exception:
                    continue
            eligible.append(d)

        if not eligible:
            return None

        zero_fail = [d for d in eligible if int(d.get("recheck_fails") or 0) == 0]
        pool = zero_fail if zero_fail else eligible
        pool.sort(key=lambda d: float(d.get("last_played_ts") or 0.0))
        top_slice = pool[: max(1, (len(pool) + 1) // 2)]
        chosen = r.choice(top_slice)
        chosen["disliked"] = bool(chosen.get("disliked"))
        chosen["is_variant"] = bool(chosen.get("is_variant"))
        return chosen

    def apply_recheck_outcome(
        self,
        meta: Any,
        outcome: str,
        *,
        now: Optional[float] = None,
    ) -> str:
        """
        Обрабатывает реакцию на трек «Проверки вкуса»:
        - full_listen / repeat / like -> реабилитация трека, бонус артисту (+1.2) и жанру (+0.6).
        - instant_skip / early_skip / dislike -> recheck_fails += 1, last_recheck_ts = now.
        """
        info = _extract_full_meta(meta)
        tid = info["id"]
        if not tid:
            return ""
        out = str(outcome or "").strip().lower()
        ts = float(now if now is not None else time.time())
        bnk = build_base_norm_key(info["artist"], info["title"], info["version"])
        aid = _norm_artist(info["artist"] or info["artist_id"])
        ctxs = self.active_contexts()

        if out in ("full_listen", "repeat", "like"):
            min_ewma = 1.5 if out == "like" else 0.8
            min_tw = 1.8 if out == "like" else 1.4
            sig = 2.5 if out == "like" else (1.8 if out == "repeat" else 1.0)
            with self._lock:
                trow = self._ensure_track_locked(info, ts)
                new_ewma = round(max(float(trow["ewma_score"] or 0.0), min_ewma), 4)
                new_tw = round(max(float(trow["track_weight"] or 1.0), min_tw), 4)
                self._conn.execute(
                    "UPDATE tracks SET disliked=0, recheck_fails=0, ewma_score=?, track_weight=?, "
                    "plays=plays+?, completes=completes+?, likes=likes+?, last_played_ts=?, last_recheck_ts=?, cooldown_until=0.0 "
                    "WHERE track_id=?",
                    (
                        new_ewma, new_tw,
                        1 if out == "full_listen" else 0,
                        1 if out == "full_listen" else 0,
                        1 if out == "like" else 0,
                        ts, ts, tid,
                    ),
                )
                self._update_artist_stats_locked(
                    aid, info["artist"],
                    delta=1.20,
                    plays_inc=1 if out == "full_listen" else 0,
                    completes_inc=1 if out == "full_listen" else 0,
                    likes_inc=1 if out == "like" else 0,
                    reset_consec_skips=True,
                    ts=ts,
                )
                self._update_genre_stats_locked(
                    info["genre"],
                    delta=0.60,
                    plays_inc=1 if out == "full_listen" else 0,
                    likes_inc=1 if out == "like" else 0,
                    ts=ts,
                )
                self._conn.execute(
                    "INSERT INTO play_events(track_id, base_norm_key, artist_id, signal, context_key, ts, is_recheck) "
                    "VALUES (?, ?, ?, ?, ?, ?, 1)",
                    (tid, bnk, aid, sig, ctxs[0], ts),
                )
                self._push_recent_locked(tid)
                self._conn.commit()
            return "rehabilitated"

        if out in ("instant_skip", "early_skip", "dislike"):
            sig = -3.0 if out == "dislike" else (-1.0 if out == "instant_skip" else -0.5)
            with self._lock:
                trow = self._ensure_track_locked(info, ts)
                new_fails = int(trow["recheck_fails"] or 0) + 1
                new_disliked = 1 if (out == "dislike" or bool(trow["disliked"])) else 0
                cd_until = ts + recheck_cooldown_sec(new_fails)
                self._conn.execute(
                    "UPDATE tracks SET recheck_fails=?, last_recheck_ts=?, disliked=?, cooldown_until=? WHERE track_id=?",
                    (new_fails, ts, new_disliked, cd_until, tid),
                )
                self._conn.execute(
                    "INSERT INTO play_events(track_id, base_norm_key, artist_id, signal, context_key, ts, is_recheck) "
                    "VALUES (?, ?, ?, ?, ?, ?, 1)",
                    (tid, bnk, aid, sig, ctxs[0], ts),
                )
                self._conn.commit()
            return "recheck_failed"
        return ""

    # ------------------------------------------------------------------
    # Read / Query helpers for Recommender & UI
    # ------------------------------------------------------------------

    def get_track_record(self, track_id: str) -> Dict[str, Any]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM tracks WHERE track_id = ?", (str(track_id),)).fetchone()
            if row is None:
                return {}
            d = dict(row)
            d["disliked"] = bool(d.get("disliked"))
            d["is_variant"] = bool(d.get("is_variant"))
            d["last_played_at"] = d.get("last_played_ts", 0.0)
            return d

    def get_artist_record(self, artist_name: str, *, now: Optional[float] = None) -> Dict[str, Any]:
        aid = _norm_artist(artist_name)
        if not aid:
            return {}
        with self._lock:
            row = self._conn.execute("SELECT * FROM artists WHERE artist_id = ?", (aid,)).fetchone()
            if row is None:
                return {}
            d = dict(row)
            d["artist_score"] = d.get("affinity", 0.0)
            d["effective_affinity"] = round(
                apply_time_decay(float(d.get("affinity") or 0.0), float(d.get("last_played_ts") or 0.0), now=now), 4
            )
            d["status"] = compute_artist_status(
                float(d.get("affinity") or 0.0),
                float(d.get("last_played_ts") or 0.0),
                plays=int(d.get("plays") or 0),
                skips=int(d.get("skips") or 0),
                likes=int(d.get("likes") or 0),
                dislikes=int(d.get("dislikes") or 0),
                now=now,
            )
            return d

    def get_genre_record(self, genre_name: str, *, now: Optional[float] = None) -> Dict[str, Any]:
        g = _norm_genre(genre_name)
        if not g:
            return {}
        with self._lock:
            row = self._conn.execute("SELECT * FROM genres WHERE genre_name = ?", (g,)).fetchone()
            if row is None:
                return {}
            d = dict(row)
            d["effective_affinity"] = round(
                apply_time_decay(float(d.get("affinity") or 0.0), float(d.get("last_played_ts") or 0.0), now=now), 4
            )
            d["status"] = compute_genre_status(
                float(d.get("affinity") or 0.0),
                float(d.get("last_played_ts") or 0.0),
                plays=int(d.get("plays") or 0),
                skips=int(d.get("skips") or 0),
                likes=int(d.get("likes") or 0),
                dislikes=int(d.get("dislikes") or 0),
                now=now,
            )
            return d

    def get_artist_status(self, artist_name: str, *, now: Optional[float] = None) -> str:
        rec = self.get_artist_record(artist_name, now=now)
        return str(rec.get("status") or "neutral") if rec else "neutral"

    def get_genre_status(self, genre_name: str, *, now: Optional[float] = None) -> str:
        rec = self.get_genre_record(genre_name, now=now)
        return str(rec.get("status") or "neutral") if rec else "neutral"

    def _list_artists_by_status(self, status: str, limit: int, *, now: Optional[float] = None) -> List[Dict[str, Any]]:
        cur = float(now if now is not None else time.time())
        with self._lock:
            rows = self._conn.execute("SELECT * FROM artists").fetchall()
        matched: List[Dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            eff = apply_time_decay(float(d.get("affinity") or 0.0), float(d.get("last_played_ts") or 0.0), now=cur)
            st = compute_artist_status(
                float(d.get("affinity") or 0.0),
                float(d.get("last_played_ts") or 0.0),
                plays=int(d.get("plays") or 0),
                skips=int(d.get("skips") or 0),
                likes=int(d.get("likes") or 0),
                dislikes=int(d.get("dislikes") or 0),
                now=cur,
            )
            if st == status:
                d["effective_affinity"] = round(eff, 4)
                d["status"] = st
                d["artist_score"] = d.get("affinity", 0.0)
                matched.append(d)
        matched.sort(key=lambda x: x["effective_affinity"], reverse=(status == "liked"))
        return matched[: max(0, int(limit))]

    def _list_genres_by_status(self, status: str, limit: int, *, now: Optional[float] = None) -> List[Dict[str, Any]]:
        cur = float(now if now is not None else time.time())
        with self._lock:
            rows = self._conn.execute("SELECT * FROM genres").fetchall()
        matched: List[Dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            eff = apply_time_decay(float(d.get("affinity") or 0.0), float(d.get("last_played_ts") or 0.0), now=cur)
            st = compute_genre_status(
                float(d.get("affinity") or 0.0),
                float(d.get("last_played_ts") or 0.0),
                plays=int(d.get("plays") or 0),
                skips=int(d.get("skips") or 0),
                likes=int(d.get("likes") or 0),
                dislikes=int(d.get("dislikes") or 0),
                now=cur,
            )
            if st == status:
                d["effective_affinity"] = round(eff, 4)
                d["status"] = st
                matched.append(d)
        matched.sort(key=lambda x: x["effective_affinity"], reverse=(status == "liked"))
        return matched[: max(0, int(limit))]

    def get_liked_artists(self, limit: int = 50, *, now: Optional[float] = None) -> List[Dict[str, Any]]:
        return self._list_artists_by_status("liked", limit, now=now)

    def get_disliked_artists(self, limit: int = 50, *, now: Optional[float] = None) -> List[Dict[str, Any]]:
        return self._list_artists_by_status("disliked", limit, now=now)

    def get_liked_genres(self, limit: int = 30, *, now: Optional[float] = None) -> List[Dict[str, Any]]:
        return self._list_genres_by_status("liked", limit, now=now)

    def get_disliked_genres(self, limit: int = 30, *, now: Optional[float] = None) -> List[Dict[str, Any]]:
        return self._list_genres_by_status("disliked", limit, now=now)

    def get_liked_tracks(self, limit: int = 30, *, now: Optional[float] = None) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM tracks WHERE disliked = 0 AND (likes > 0 OR ewma_score >= 0.8) "
                "ORDER BY likes DESC, ewma_score DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Оффлайн-библиотека (offline_tracks + offline_playlists)
    # ------------------------------------------------------------------

    def upsert_offline_track(self, record: Dict[str, Any]) -> None:
        tid = str(record.get("track_id") or "").strip()
        if not tid:
            return
        now_ts = float(record.get("downloaded_at") or time.time())
        artists_val = record.get("artists_json")
        if not isinstance(artists_val, str):
            artists_val = json.dumps(list(record.get("artists") or []), ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO offline_tracks (
                    track_id, file_path, cover_path, file_size, title, artists_json,
                    album_id, album_title, genre, duration_sec, year, version,
                    base_norm_key, is_variant, variant_type, source_type, downloaded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tid,
                    str(record.get("file_path") or ""),
                    str(record.get("cover_path") or ""),
                    int(record.get("file_size") or 0),
                    str(record.get("title") or ""),
                    artists_val,
                    str(record.get("album_id") or ""),
                    str(record.get("album_title") or ""),
                    str(record.get("genre") or "").lower(),
                    float(record.get("duration_sec") or 0.0),
                    int(record.get("year") or 0),
                    str(record.get("version") or ""),
                    str(record.get("base_norm_key") or ""),
                    1 if record.get("is_variant") else 0,
                    str(record.get("variant_type") or "original"),
                    str(record.get("source_type") or "manual"),
                    now_ts,
                ),
            )
            self._conn.commit()

    def remove_offline_track(self, track_id: str) -> Optional[Dict[str, Any]]:
        tid = str(track_id or "").strip()
        if not tid:
            return None
        with self._lock:
            row = self._conn.execute("SELECT * FROM offline_tracks WHERE track_id = ?", (tid,)).fetchone()
            if row is None:
                return None
            self._conn.execute("DELETE FROM offline_tracks WHERE track_id = ?", (tid,))
            self._conn.commit()
            d = dict(row)
            d["is_variant"] = bool(d.get("is_variant"))
            return d

    def get_offline_track(self, track_id: str) -> Optional[Dict[str, Any]]:
        tid = str(track_id or "").strip()
        if not tid:
            return None
        with self._lock:
            row = self._conn.execute("SELECT * FROM offline_tracks WHERE track_id = ?", (tid,)).fetchone()
            if row is None:
                return None
            d = dict(row)
            d["is_variant"] = bool(d.get("is_variant"))
            return d

    def list_offline_tracks(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM offline_tracks ORDER BY downloaded_at DESC").fetchall()
            out: List[Dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["is_variant"] = bool(d.get("is_variant"))
                out.append(d)
            return out

    def get_offline_track_ids(self) -> set[str]:
        with self._lock:
            rows = self._conn.execute("SELECT track_id FROM offline_tracks").fetchall()
            return {str(r[0]) for r in rows if r[0]}

    def save_offline_playlist(
        self,
        playlist_key: str,
        title: str,
        cover_url: str,
        tracks: Sequence[Any],
    ) -> None:
        key = str(playlist_key or "").strip()
        if not key:
            return
        from dataclasses import asdict as _dc_asdict, is_dataclass as _is_dc
        serialized: List[Dict[str, Any]] = []
        for tr in (tracks or ())[:300]:
            if _is_dc(tr):
                serialized.append(_dc_asdict(tr))
            elif isinstance(tr, dict):
                serialized.append(dict(tr))
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO offline_playlists(playlist_key, title, cover_url, tracks_json, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (key, str(title or ""), str(cover_url or ""), json.dumps(serialized, ensure_ascii=False), time.time()),
            )
            self._conn.commit()

    def get_offline_playlist(self, playlist_key: str) -> Optional[Dict[str, Any]]:
        key = str(playlist_key or "").strip()
        if not key:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM offline_playlists WHERE playlist_key = ?", (key,)
            ).fetchone()
            if row is None:
                return None
            try:
                tracks = json.loads(row["tracks_json"] or "[]")
            except Exception:
                tracks = []
            return {
                "playlist_key": str(row["playlist_key"]),
                "title": str(row["title"] or ""),
                "cover_url": str(row["cover_url"] or ""),
                "tracks": tracks if isinstance(tracks, list) else [],
                "updated_at": float(row["updated_at"] or 0.0),
            }

    def list_offline_playlists(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT playlist_key, title, cover_url, updated_at FROM offline_playlists ORDER BY updated_at DESC").fetchall()
            return [dict(r) for r in rows]

    def get_taste_profile_summary(self, *, now: Optional[float] = None) -> Dict[str, Any]:
        return {
            "liked_artists": self.get_liked_artists(limit=50, now=now),
            "disliked_artists": self.get_disliked_artists(limit=50, now=now),
            "liked_genres": self.get_liked_genres(limit=30, now=now),
            "disliked_genres": self.get_disliked_genres(limit=30, now=now),
            "tracks_since_recheck": self.get_tracks_since_recheck(),
            "recheck_interval": RECHECK_INTERVAL_TRACKS,
        }

    def get_remix_pref(self, scope: str) -> Dict[str, Any]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM remix_preferences WHERE scope = ?", (scope,)).fetchone()
            if row is None:
                if scope.startswith("type:"):
                    return {"scope": scope, "remix_affinity": DEFAULT_GLOBAL_REMIX_AFFINITY, "block_remixes": False, "preferred_track_id": ""}
                return {"scope": scope, "remix_affinity": 0.0, "block_remixes": False, "preferred_track_id": ""}
            return {
                "scope": row["scope"],
                "remix_affinity": float(row["remix_affinity"] or 0.0),
                "block_remixes": bool(row["block_remixes"]),
                "preferred_track_id": str(row["preferred_track_id"] or ""),
            }

    def has_liked_or_strong_original(self, base_norm_key: str) -> bool:
        if not base_norm_key:
            return False
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM tracks WHERE base_norm_key = ? AND is_variant = 0 AND (likes > 0 OR ewma_score >= 0.5) LIMIT 1",
                (base_norm_key,),
            ).fetchone()
            return row is not None

    def get_transition_weight(self, from_artist: str, to_artist: str, *, now: Optional[float] = None) -> float:
        f_id, t_id = _norm_artist(from_artist), _norm_artist(to_artist)
        if not f_id or not t_id:
            return 0.0
        with self._lock:
            row = self._conn.execute(
                "SELECT weight, updated_ts FROM transitions WHERE from_artist_id = ? AND to_artist_id = ?",
                (f_id, t_id),
            ).fetchone()
            if row is None:
                return 0.0
            return apply_time_decay(float(row["weight"] or 0.0), float(row["updated_ts"] or 0.0), now=now)

    def get_top_transition_artists(self, from_artist: str, limit: int = 8, *, now: Optional[float] = None) -> List[Tuple[str, float]]:
        f_id = _norm_artist(from_artist)
        if not f_id:
            return []
        with self._lock:
            rows = self._conn.execute(
                "SELECT to_artist_id, weight, updated_ts FROM transitions WHERE from_artist_id = ?",
                (f_id,),
            ).fetchall()
        out = []
        for r in rows:
            eff = apply_time_decay(float(r["weight"] or 0.0), float(r["updated_ts"] or 0.0), now=now)
            if eff > 0.0:
                out.append((str(r["to_artist_id"]), eff))
        out.sort(key=lambda x: x[1], reverse=True)
        return out[:limit]

    def get_context_weight(self, context_key: str, entity_type: str, entity_id: str, *, now: Optional[float] = None) -> float:
        if not context_key or not entity_id:
            return 0.0
        with self._lock:
            row = self._conn.execute(
                "SELECT weight, updated_ts FROM context_weights WHERE context_key = ? AND entity_type = ? AND entity_id = ?",
                (context_key, entity_type, entity_id.lower().strip()),
            ).fetchone()
            if row is None:
                return 0.0
            return apply_time_decay(float(row["weight"] or 0.0), float(row["updated_ts"] or 0.0), now=now)

    def get_recent_24h_keys(self, *, now: Optional[float] = None) -> set[str]:
        cutoff = float(now if now is not None else time.time()) - 86400.0
        with self._lock:
            rows = self._conn.execute(
                "SELECT DISTINCT base_norm_key FROM play_events WHERE ts >= ? AND base_norm_key != ''",
                (cutoff,),
            ).fetchall()
            return {str(r[0]) for r in rows}

    def get_plays_last_14d(self, track_id: str, *, now: Optional[float] = None) -> int:
        cutoff = float(now if now is not None else time.time()) - 14 * 86400.0
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM play_events WHERE track_id = ? AND ts >= ? AND signal >= -1.0",
                (str(track_id), cutoff),
            ).fetchone()
            return int(row[0]) if row else 0

    def get_anchor_tracks(self, *, min_days_ago: float = 5.0, limit: int = 12, now: Optional[float] = None) -> List[Dict[str, Any]]:
        cutoff = float(now if now is not None else time.time()) - min_days_ago * 86400.0
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM tracks WHERE disliked = 0 AND (likes > 0 OR ewma_score >= 0.5 OR track_weight >= 1.5) "
                "AND (last_played_ts <= ? OR last_played_ts = 0) ORDER BY ewma_score DESC, likes DESC LIMIT ?",
                (cutoff, int(limit)),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_rediscovery_tracks(self, *, min_days_ago: float = 45.0, min_ewma: float = 1.5, limit: int = 10, now: Optional[float] = None) -> List[Dict[str, Any]]:
        cutoff = float(now if now is not None else time.time()) - min_days_ago * 86400.0
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM tracks WHERE disliked = 0 AND ewma_score > ? AND last_played_ts > 0 AND last_played_ts <= ? "
                "ORDER BY ewma_score DESC LIMIT ?",
                (float(min_ewma), cutoff, int(limit)),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_top_genres(self, limit: int = 5, *, now: Optional[float] = None) -> List[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT entity_id, weight, updated_ts FROM context_weights WHERE entity_type = 'genre'"
            ).fetchall()
        totals: Dict[str, float] = {}
        for r in rows:
            g = str(r["entity_id"] or "")
            eff = apply_time_decay(float(r["weight"] or 0.0), float(r["updated_ts"] or 0.0), now=now)
            totals[g] = totals.get(g, 0.0) + eff
        return [g for g, w in sorted(totals.items(), key=lambda x: x[1], reverse=True) if w > 0][:limit]

    def format_track_reason(self, meta: Any) -> str:
        """Возвращает подробную причину выбора трека (`score_breakdown` или сводку из SQLite)."""
        bd = None
        if meta is not None:
            bd = meta.get("score_breakdown") if isinstance(meta, dict) else getattr(meta, "score_breakdown", None)
        if isinstance(bd, dict) and bd.get("is_recheck"):
            return RECHECK_TOOLTIP_TEXT
        if isinstance(bd, dict) and "total" in bd:
            src_map = {
                "external": "Внешний поток",
                "transitions": "Граф переходов",
                "comfort": "Якорь комфорта",
                "rediscovery": "Вернувшийся хит",
                "explore": "Разведка",
                "local": "Локальная очередь",
                "offline": "Локальная библиотека (Оффлайн)",
            }
            src_lbl = src_map.get(str(bd.get("source_bucket") or ""), str(bd.get("source_bucket") or "Моя волна"))
            parts = [
                f"Скор {float(bd.get('total', 0.0)):.2f}",
                f"Вкус {float(bd.get('u_long', 0.0)):+.2f}",
                f"Сессия {float(bd.get('u_session', 0.0)):+.2f}",
                f"Контекст {float(bd.get('u_ctx', 0.0)):+.2f} (Источник: {src_lbl})",
            ]
            line = " · ".join(parts)
            st_mode = str(bd.get("steering_mode") or "").strip()
            if st_mode:
                line += f" · [{st_mode}]"
            if bd.get("fav_remix"):
                line += " · Любимый ремикс"
            return line

        tid, _title, artist, _aid, _cov = _extract_meta_fields(meta)
        t_rec = self.get_track_record(tid) if tid else {}
        a_rec = self.get_artist_record(artist) if artist else {}
        tw = float(t_rec.get("track_weight", 1.0))
        comps = int(t_rec.get("completes", 0))
        skips = int(t_rec.get("skips", 0))
        a_score = float(a_rec.get("affinity", 0.0))
        return (
            f"Вес трека: {tw:.2f} · Дослушиваний: {comps} · "
            f"Скипов: {skips} · Рейтинг артиста: {a_score:+.1f}"
        )

    def compute_final_weight(self, meta: Any, *, now: Optional[float] = None, ignore_cooldown: bool = False) -> float:
        tid, _title, artist, _aid, _cov = _extract_meta_fields(meta)
        ts = float(now if now is not None else time.time())
        with self._lock:
            trow = self._conn.execute("SELECT * FROM tracks WHERE track_id = ?", (tid,)).fetchone() if tid else None
            if trow is not None:
                if bool(trow["disliked"]):
                    return 0.0
                if not ignore_cooldown and float(trow["cooldown_until"] or 0.0) > ts:
                    return 0.0
                raw_tw = float(trow["track_weight"] or 1.0)
                if raw_tw <= 0.0:
                    return 0.0
                track_weight = 1.0 + apply_time_decay(raw_tw - 1.0, float(trow["last_played_ts"] or 0.0), now=ts)
            else:
                track_weight = 1.0

            aid = _norm_artist(artist)
            arow = self._conn.execute("SELECT affinity, last_played_ts FROM artists WHERE artist_id = ?", (aid,)).fetchone() if aid else None
            artist_score = apply_time_decay(float(arow["affinity"] or 0.0), float(arow["last_played_ts"] or 0.0), now=ts) if arow else 0.0
            artist_mult = max(0.4, min(2.0, 1.0 + 0.25 * artist_score))

            recent = list(self._kv_get_locked("recent_track_ids", []) or [])
            recency_factor = 1.0
            if tid and tid in recent:
                dist_from_end = len(recent) - 1 - recent.index(tid)
                if dist_from_end < 10:
                    recency_factor = 0.15
                elif dist_from_end < 25:
                    recency_factor = 0.45

            return max(0.01, track_weight * artist_mult * recency_factor)

    def weighted_order(
        self,
        tracks: Sequence[Any],
        *,
        rng: Optional[random.Random] = None,
        now: Optional[float] = None,
    ) -> List[Any]:
        items = list(tracks)
        if len(items) <= 1:
            return items
        r = rng or random
        ts = float(now if now is not None else time.time())

        pool: List[Tuple[Any, float]] = []
        for tr in items:
            w = self.compute_final_weight(tr, now=ts, ignore_cooldown=False)
            if w > 0.0:
                pool.append((tr, w))
        if not pool:
            for tr in items:
                w = self.compute_final_weight(tr, now=ts, ignore_cooldown=True)
                if w > 0.0:
                    pool.append((tr, w))
        if not pool:
            return items

        weights_only = [pw for _, pw in pool]
        if max(weights_only) - min(weights_only) < 1e-6:
            return [tr for tr, _ in pool]

        result: List[Any] = []
        while pool:
            ws = [pw for _, pw in pool]
            chosen_idx = r.choices(range(len(pool)), weights=ws, k=1)[0]
            result.append(pool.pop(chosen_idx)[0])
        return result

    def _load_listening_stats_artists(self, stats_path: Optional[Path] = None, limit: int = 20) -> List[Tuple[str, float]]:
        path = Path(stats_path) if stats_path is not None else (self.db_path.parent / "listening_stats.json")
        if not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
            events = raw.get("events") if isinstance(raw, dict) else None
            if not isinstance(events, list):
                return []
            totals: Dict[str, Tuple[str, float]] = {}
            for ev in events:
                if not isinstance(ev, dict):
                    continue
                raw_a = str(ev.get("artist") or "").strip()
                if not raw_a:
                    continue
                primary = raw_a.split(",", 1)[0].strip()
                if not _is_valid_real_artist(primary):
                    continue
                norm = _norm_artist(primary)
                sec = float(ev.get("seconds", 0.0) or 0.0)
                if sec <= 0.0:
                    sec = float(ev.get("plays", 0) or 0) * 15.0
                prev_name, prev_sec = totals.get(norm, (primary, 0.0))
                totals[norm] = (prev_name, prev_sec + max(0.0, sec))
            ranked = sorted(totals.values(), key=lambda x: x[1], reverse=True)
            return ranked[:limit]
        except Exception:
            return []

    def pick_featured_artists(
        self,
        fallback_artists: Optional[Iterable[str]] = None,
        *,
        count: int = 3,
        rng: Optional[random.Random] = None,
        save: bool = True,
        stats_path: Optional[Path] = None,
    ) -> List[str]:
        r = rng or random
        with self._lock:
            last_set = {_norm_artist(a) for a in (self._kv_get_locked("last_featured_artists", []) or []) if a}
            ranked: List[Tuple[str, float]] = []
            seen_norm: set[str] = set()

            artist_rows = self._conn.execute("SELECT * FROM artists ORDER BY affinity DESC").fetchall()
            scores_map = {str(ar["artist_id"]): float(ar["affinity"] or 0.0) for ar in artist_rows}

            def _is_disliked(norm: str) -> bool:
                return scores_map.get(norm, 0.0) < -0.1

            for ar in artist_rows:
                score = float(ar["affinity"] or 0.0)
                name = str(ar["name"] or "").strip()
                norm = _norm_artist(name)
                if not _is_valid_real_artist(name) or norm in seen_norm or score < 0.0:
                    continue
                if score > 0.0 or int(ar["completes"] or 0) > 0 or int(ar["manual_plays"] or 0) > 0:
                    ranked.append((name, max(0.5, 1.0 + score)))
                    seen_norm.add(norm)
                if len(ranked) >= 15:
                    break

            if len(ranked) < 15:
                today = self._today_str()
                dh = self._kv_get_locked("daily_history", {"date": today, "tracks": []})
                for tr in (dh.get("tracks") if isinstance(dh, dict) and dh.get("date") == today else []) or []:
                    if not isinstance(tr, dict):
                        continue
                    name = str(tr.get("artist") or "").split(",", 1)[0].strip()
                    norm = _norm_artist(name)
                    if not _is_valid_real_artist(name) or norm in seen_norm or _is_disliked(norm):
                        continue
                    ranked.append((name, 1.15))
                    seen_norm.add(norm)
                    if len(ranked) >= 15:
                        break

            if len(ranked) < 15:
                for name, sec in self._load_listening_stats_artists(stats_path=stats_path, limit=25):
                    norm = _norm_artist(name)
                    if norm in seen_norm or _is_disliked(norm):
                        continue
                    ranked.append((name, 0.8 + min(2.0, sec / 600.0)))
                    seen_norm.add(norm)
                    if len(ranked) >= 15:
                        break

            if fallback_artists and len(ranked) < 15:
                for raw in fallback_artists:
                    name = str(raw or "").split(",", 1)[0].strip()
                    norm = _norm_artist(name)
                    if not _is_valid_real_artist(name) or norm in seen_norm or _is_disliked(norm):
                        continue
                    ranked.append((name, 0.95))
                    seen_norm.add(norm)
                    if len(ranked) >= 15:
                        break

            if not ranked:
                self._kv_set_locked("last_featured_artists", [])
                self._conn.commit()
                return []

            fresh = [(n, w) for n, w in ranked if _norm_artist(n) not in last_set]
            pool = fresh if len(fresh) >= count else list(ranked)

            chosen: List[str] = []
            local_pool = list(pool)
            while local_pool and len(chosen) < count:
                ws = [w for _, w in local_pool]
                idx = r.choices(range(len(local_pool)), weights=ws, k=1)[0]
                name, _ = local_pool.pop(idx)
                chosen.append(name)

            if len(chosen) < count:
                chosen_norm = {_norm_artist(x) for x in chosen}
                for name, _ in ranked:
                    if _norm_artist(name) not in chosen_norm:
                        chosen.append(name)
                        chosen_norm.add(_norm_artist(name))
                    if len(chosen) >= count:
                        break

            self._kv_set_locked("last_featured_artists", list(chosen))
            self._conn.commit()

        if save and self._legacy_json_mirror:
            self.save_async()
        return chosen


_GLOBAL_TASTE_ENGINE: Optional[MusicTasteEngine] = None
_GLOBAL_LOCK = threading.Lock()


def get_global_taste_engine() -> MusicTasteEngine:
    global _GLOBAL_TASTE_ENGINE
    with _GLOBAL_LOCK:
        if _GLOBAL_TASTE_ENGINE is None:
            _GLOBAL_TASTE_ENGINE = MusicTasteEngine()
        return _GLOBAL_TASTE_ENGINE
