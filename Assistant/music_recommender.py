"""
Assistant/music_recommender.py — 4-ступенчатый гибридный движок рекомендаций NoiraMusic.

Этапы:
1. Мультикорзинный сбор кандидатов (external 40%, transitions 25%, comfort 15%,
   rediscovery 10%, explore 10% или 5% в режиме Flow Lock).
2. Жёсткие фильтры (дизлайки, artist affinity < -3.0, 24ч / 40 треков по base_norm_key,
   Vibe Shift бан на 30 мин, длительность 45..540 с, избирательный фильтр ремиксов
   и умная дедупликация внутри пула).
3. Контекстный скоринг:
   Score(c) = w1*U_long + w2*U_session + w3*U_ctx + w4*U_novelty - P_fatigue + B_remix + noise
   с записью `score_breakdown` на каждый `TrackMeta`.
4. MMR-переупорядочивание (lambda = 0.72) с разнесением артистов (>= 5 треков),
   альбомов (>= 8 треков) и мягким штрафом за 3-й подряд трек одного жанра.
"""

from __future__ import annotations

import math
import random
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from music_taste_engine import (
    MusicTasteEngine,
    _extract_full_meta,
    _is_recheck_meta,
    _norm_artist,
    _norm_genre,
    apply_time_decay,
    build_base_norm_key,
    detect_variant,
)

VIBE_SHIFT_BAN_SEC = 30 * 60.0
MMR_LAMBDA = 0.72
ARTIST_GAP_WINDOW = 5
ALBUM_GAP_WINDOW = 8
SESSION_DEDUP_WINDOW = 40
MIN_TRACK_DURATION_SEC = 45.0
MAX_TRACK_DURATION_SEC = 540.0

_SESSION_DECAY_WEIGHTS: Tuple[float, ...] = (1.0, 0.8, 0.6, 0.45, 0.3, 0.2)

# Строгий детектор англоязычных треков (для волны english_iconic_80s_plus)
_NON_LATIN_RE = re.compile(
    r"[\u0400-\u052F\u0590-\u06FF\u0370-\u03FF\u0E00-\u0E7F\u0900-\u097F"
    r"\u1100-\u11FF\u3040-\u30FF\u3130-\u318F\u3400-\u4DBF\u4E00-\u9FFF\uAC00-\uD7AF]"
)

_NON_ENGLISH_GENRES: Set[str] = {
    "ruspop", "rusrap", "rusrock", "rusestrada", "shanson", "chanson",
    "frenchpop", "frenchrap", "kpop", "k-pop", "jpop", "j-pop",
    "latin", "reggaeton", "german", "deutsch", "italian", "spanish",
    "turkish", "balkan", "caucasian", "bollywood", "afrobeat",
    "estrada", "folk_rus", "russian", "french", "portuguese",
    "arabic", "korean", "japanese",
}

_NON_ENGLISH_GENRE_SUBSTRS: Tuple[str, ...] = (
    "ruspop", "rusrap", "rusrock", "rusestrada", "shanson", "chanson",
    "frenchpop", "frenchrap", "kpop", "k-pop", "jpop", "j-pop",
    "reggaeton", "deutsch", "balkan", "caucas", "bollywood", "turkish",
    "russian", "french", "german", "spanish", "italian", "portuguese",
)

_NON_ENGLISH_DIACRITIC_RE = re.compile(
    r"[äöüßçœèêëàùñ¿¡ãõłżźśćřšžčáéíóúÄÖÜÇŒÈÊËÀÙÑÃÕŁŻŹŚĆŘŠŽČÁÉÍÓÚ]"
)

_DIACRITIC_WHITELIST_TOKENS: Tuple[str, ...] = (
    "mötley", "crüe", "beyoncé", "zoë", "café", "motörhead", "queensrÿche",
    "björk", "öyster", "rosé", "chloë", "renée", "fiancé", "naïve",
    "résumé", "cliché", "déjà", "pokémon", "noël", "haïti",
)

_NON_ENGLISH_STOP_WORDS_RE = re.compile(
    r"\b(?:"
    # Французский
    r"je|tu|nous|vous|les|des|une|dans|pour|avec|sans|pas|plus|tout|mon|ton|cest|"
    r"amour|nuit|coeur|cœur|rien|jamais|toujours|moi|toi|comme|mais|qui|quoi|"
    r"dernière|derniere|danse|papaoutai|"
    # Немецкий
    r"ich|dich|mich|wir|ihr|der|das|den|dem|ein|eine|und|nicht|mein|dein|sein|"
    r"mit|auf|aus|für|über|liebe|nacht|herz|leben|welt|immer|alles|wenn|schon|"
    r"du|hast|bist|luftballons|"
    # Испанский / Португальский / Итальянский
    r"los|las|una|por|para|con|pero|como|cuando|donde|quien|quiero|eres|estoy|"
    r"corazon|corazón|noche|vida|baila|siempre|nunca|nada|todo|você|não|são|"
    r"che|non|sono|amore|notte|cuore|sempre|despacito"
    r")\b",
    re.IGNORECASE,
)

# Слова, которые допустимы в известных англоязычных конструкциях (напр. "It's a Sin", "Fortunate Son")
_AMBIGUOUS_STOP_RE = re.compile(r"\b(?:sin|son)\b", re.IGNORECASE)
_ENGLISH_CONTEXT_RE = re.compile(
    r"\b(?:the|a|an|of|in|on|at|is|it|its|it's|my|your|his|her|our|you|me|we|they|"
    r"love|baby|night|life|world|time|heart|dont|don't|cant|can't|fortunate|original|deadly|preacher)\b",
    re.IGNORECASE,
)

_KNOWN_NON_ENGLISH_ARTISTS: Set[str] = {
    "stromae", "indila", "bad bunny", "daddy yankee", "rammstein", "nena",
    "luis fonsi", "zaz", "maître gims", "gims", "aya nakamura", "maluma",
    "j balvin", "karol g", "rosalía", "rosalia", "bts", "blackpink",
}


def is_strictly_english_track(meta: Any, *, min_year: int = 0) -> bool:
    """
    Строгий фильтр «Только английский язык» (и опциональный минимальный год релиза).
    Комбинирует: алфавит, жанры/теги API, язык текста, диакритику (с белым списком),
    списки стоп-слов FR/DE/ES/PT/IT и отсев известных неанглийских артистов.
    Короткие английские названия (Numb, Creep, Billie Jean, Take On Me) не отсеиваются.
    """
    info = _extract_full_meta(meta)
    title = str(info.get("title") or "").strip()
    version = str(info.get("version") or "").strip()
    artists = list(info.get("artists") or [])
    primary_artist = str(info.get("artist") or (artists[0] if artists else "")).strip()
    genre = str(info.get("genre") or "").strip().lower()
    year = int(info.get("year") or 0)
    lyrics_lang = str(info.get("lyrics_lang") or "").strip().lower()
    album_title = (
        str(meta.get("album_title") or "").strip()
        if isinstance(meta, dict)
        else str(getattr(meta, "album_title", "") or "").strip()
    )

    if min_year > 0 and year > 0 and year < min_year:
        return False

    # 1. Запрет нелатинских алфавитов
    combined_all = " ".join(p for p in (title, version, " ".join(artists), album_title) if p)
    if _NON_LATIN_RE.search(combined_all):
        return False

    # 2. Запрет неанглийских жанров и языка текста
    if genre:
        if genre in _NON_ENGLISH_GENRES or any(sub in genre for sub in _NON_ENGLISH_GENRE_SUBSTRS):
            return False
    if lyrics_lang and lyrics_lang not in ("en", "eng", "english"):
        return False

    # 3. Известные неанглийские артисты
    for a_name in (artists or ([primary_artist] if primary_artist else [])):
        if _norm_artist(a_name) in _KNOWN_NON_ENGLISH_ARTISTS:
            return False

    # 4. Диакритика FR/DE/ES/PT/PL/CZ в названии или имени основного артиста
    title_artist_clean = f"{title} {primary_artist}".lower()
    for wl in _DIACRITIC_WHITELIST_TOKENS:
        if wl in title_artist_clean:
            title_artist_clean = title_artist_clean.replace(wl, "")
    if _NON_ENGLISH_DIACRITIC_RE.search(title_artist_clean):
        return False

    # 5. Стоп-слова FR/DE/ES/PT/IT (целые слова)
    text_for_sw = f"{title} {primary_artist}".strip()
    if _NON_ENGLISH_STOP_WORDS_RE.search(text_for_sw):
        return False

    # 6. Осторожная проверка двусмысленных слов (sin / son)
    if _AMBIGUOUS_STOP_RE.search(title) and not _ENGLISH_CONTEXT_RE.search(title):
        return False

    return True


@dataclass(frozen=True)
class WavePreset:
    key: str
    label: str
    w1: float  # U_long
    w2: float  # U_session
    w3: float  # U_ctx
    w4: float  # U_novelty
    forced_context: str = ""
    prefer_familiar: bool = False
    prefer_rediscovery: bool = False
    is_artist_mix: bool = False
    english_only: bool = False
    min_year: int = 0


WAVE_PRESETS: Dict[str, WavePreset] = {
    "main": WavePreset("main", "Моя волна", 0.35, 0.30, 0.20, 0.15),
    "english_iconic_80s_plus": WavePreset(
        "english_iconic_80s_plus",
        "Английские хиты 80+",
        0.35,
        0.30,
        0.15,
        0.20,
        english_only=True,
        min_year=1980,
    ),
    "favorite": WavePreset("favorite", "Любимое", 0.65, 0.20, 0.10, 0.05, prefer_familiar=True),
    "popular": WavePreset("popular", "Вернувшийся хит", 0.55, 0.15, 0.10, 0.20, prefer_rediscovery=True),
    "night": WavePreset("night", "Ночной вайб", 0.25, 0.25, 0.40, 0.10, forced_context="night"),
    "active": WavePreset("active", "Бодрое", 0.25, 0.25, 0.35, 0.15, forced_context="gaming"),
    "artist": WavePreset("artist", "В стиле артиста", 0.20, 0.45, 0.10, 0.25, is_artist_mix=True),
}

_PRESET_ALIASES: Dict[str, str] = {
    "main": "main",
    "default": "main",
    "all": "main",
    "моя волна": "main",
    "english_iconic_80s_plus": "english_iconic_80s_plus",
    "английские хиты 80+": "english_iconic_80s_plus",
    "english hits 80+": "english_iconic_80s_plus",
    "favorite": "favorite",
    "любимое": "favorite",
    "popular": "popular",
    "вернувшийся хит": "popular",
    "rediscovery": "popular",
    "night": "night",
    "sad": "night",
    "calm": "night",
    "ночной вайб": "night",
    "атмосферный рок": "night",
    "active": "active",
    "fun": "active",
    "gaming": "active",
    "бодрое": "active",
    "поп-рок на английском": "active",
    "альт-поп-рок": "active",
    "artist": "artist",
    "в стиле артиста": "artist",
}


def resolve_wave_preset(name_or_key: str, group_key: str = "") -> WavePreset:
    gk = str(group_key or "").strip().lower()
    if gk == "artist":
        return WAVE_PRESETS["artist"]
    raw = re.sub(r"\s+", " ", str(name_or_key or "").strip().lower())
    if raw in _PRESET_ALIASES:
        return WAVE_PRESETS[_PRESET_ALIASES[raw]]
    if "английск" in raw and "80" in raw:
        return WAVE_PRESETS["english_iconic_80s_plus"]
    if "ноч" in raw or "спокой" in raw or "груст" in raw:
        return WAVE_PRESETS["night"]
    if "бодр" in raw or "энерг" in raw or "игр" in raw:
        return WAVE_PRESETS["active"]
    if "любим" in raw:
        return WAVE_PRESETS["favorite"]
    if "вернувш" in raw or "хит" in raw:
        return WAVE_PRESETS["popular"]
    if "стиле артиста" in raw:
        return WAVE_PRESETS["artist"]
    return WAVE_PRESETS["main"]


class SessionSteeringState:
    """Мгновенная адаптация сессии: Vibe Shift, Deep Dive, Flow Lock."""

    def __init__(self) -> None:
        self.consecutive_skips: int = 0
        self.consecutive_full_listens: int = 0
        self.last_two_skips: List[Tuple[str, str]] = []
        self.banned_artists: Dict[str, float] = {}
        self.banned_genres: Dict[str, float] = {}
        self.deep_dive_remaining: int = 0
        self.deep_dive_seed_meta: Optional[Any] = None
        self.deep_dive_artist: str = ""
        self.deep_dive_genre: str = ""
        self.vibe_shift_until: float = 0.0
        self.session_events: List[Dict[str, Any]] = []

    def reset(self) -> None:
        self.consecutive_skips = 0
        self.consecutive_full_listens = 0
        self.last_two_skips.clear()
        self.banned_artists.clear()
        self.banned_genres.clear()
        self.deep_dive_remaining = 0
        self.deep_dive_seed_meta = None
        self.deep_dive_artist = ""
        self.deep_dive_genre = ""
        self.vibe_shift_until = 0.0
        self.session_events.clear()

    def _prune_bans(self, now: float) -> None:
        for d in (self.banned_artists, self.banned_genres):
            expired = [k for k, exp_ts in d.items() if exp_ts <= now]
            for k in expired:
                del d[k]

    def is_banned(self, norm_artist: str, norm_genre: str, *, now: Optional[float] = None) -> bool:
        ts = float(now if now is not None else time.time())
        self._prune_bans(ts)
        if norm_artist and norm_artist in self.banned_artists:
            return True
        if norm_genre and norm_genre in self.banned_genres:
            return True
        return False

    def is_flow_lock(self) -> bool:
        return self.consecutive_full_listens >= 3

    def is_deep_dive(self) -> bool:
        return self.deep_dive_remaining > 0

    def is_vibe_shift(self, *, now: Optional[float] = None) -> bool:
        ts = float(now if now is not None else time.time())
        return ts < self.vibe_shift_until

    def active_mode_label(self, *, now: Optional[float] = None) -> str:
        ts = float(now if now is not None else time.time())
        if self.deep_dive_remaining > 0:
            return "Deep Dive"
        if self.is_flow_lock():
            return "Flow Lock"
        if ts < self.vibe_shift_until:
            return "Vibe Shift"
        return ""

    def trigger_deep_dive(self, meta: Any, *, count: int = 5) -> None:
        info = _extract_full_meta(meta)
        self.deep_dive_remaining = max(self.deep_dive_remaining, int(count))
        self.deep_dive_seed_meta = meta
        self.deep_dive_artist = _norm_artist(info["artist"])
        self.deep_dive_genre = str(info["genre"] or "").strip().lower()
        self.consecutive_skips = 0
        self.last_two_skips.clear()

    def record_outcome(self, meta: Any, outcome: str, *, now: Optional[float] = None) -> str:
        """
        Обновляет состояние сессии по исходу трека.
        Возвращает 'vibe_shift' | 'flow_lock' | 'deep_dive' | ''.
        """
        out = str(outcome or "").strip().lower()
        if out in ("protected", "neutral", ""):
            return ""
        ts = float(now if now is not None else time.time())
        info = _extract_full_meta(meta)
        recheck_flag = _is_recheck_meta(meta)
        bnk = build_base_norm_key(info["artist"], info["title"], info["version"])
        n_artist = _norm_artist(info["artist"])
        n_genre = _norm_genre(info["genre"])

        self.session_events.append(
            {
                "track_id": info["id"],
                "base_norm_key": bnk,
                "artist": info["artist"],
                "norm_artist": n_artist,
                "genre": n_genre,
                "outcome": out,
                "is_recheck": recheck_flag,
                "ts": ts,
            }
        )
        if len(self.session_events) > SESSION_DEDUP_WINDOW:
            del self.session_events[:-SESSION_DEDUP_WINDOW]

        # Защита текущего вайба: скип/дизлайк трека «Проверки вкуса» НЕ ломает серию и НЕ вызывает Vibe Shift!
        if recheck_flag:
            return ""

        if out in ("instant_skip", "early_skip", "dislike"):
            self.consecutive_full_listens = 0
            self.consecutive_skips += 1
            self.last_two_skips.append((n_artist, n_genre))
            if len(self.last_two_skips) > 2:
                del self.last_two_skips[:-2]
            if self.consecutive_skips >= 2:
                exp = ts + VIBE_SHIFT_BAN_SEC
                for ba, bg in self.last_two_skips:
                    if ba:
                        self.banned_artists[ba] = exp
                    if bg:
                        self.banned_genres[bg] = exp
                self.vibe_shift_until = exp
                self.consecutive_skips = 0
                self.last_two_skips.clear()
                return "vibe_shift"
            return ""

        if out == "full_listen":
            self.consecutive_skips = 0
            self.last_two_skips.clear()
            self.consecutive_full_listens += 1
            if self.deep_dive_remaining > 0:
                self.deep_dive_remaining -= 1
            if self.consecutive_full_listens >= 3:
                return "flow_lock"
            return ""

        if out == "late_skip":
            self.consecutive_skips = 0
            self.last_two_skips.clear()
            self.consecutive_full_listens = 0
            if self.deep_dive_remaining > 0:
                self.deep_dive_remaining -= 1
            return ""

        if out in ("like", "repeat"):
            self.trigger_deep_dive(meta, count=5)
            return "deep_dive"

        return ""

    def recent_session_keys(self) -> Set[str]:
        return {
            str(ev.get("base_norm_key") or "")
            for ev in self.session_events[-SESSION_DEDUP_WINDOW:]
            if ev.get("base_norm_key")
        }


def evaluate_remix_filter(
    meta: Any,
    taste_engine: MusicTasteEngine,
) -> Tuple[bool, float, bool]:
    """
    Избирательный фильтр ремиксов.
    Возвращает (allowed, b_remix, is_fav_remix).
    """
    info = _extract_full_meta(meta)
    is_var, vtype = detect_variant(info["title"], info["version"], info["artists"])
    if not is_var:
        return True, 0.0, False

    tid = info["id"]
    bnk = build_base_norm_key(info["artist"], info["title"], info["version"])
    t_rec = taste_engine.get_track_record(tid) if tid else {}
    song_pref = taste_engine.get_remix_pref(f"song:{bnk}") if bnk else {
        "remix_affinity": 0.0,
        "block_remixes": False,
        "preferred_track_id": "",
    }
    type_pref = taste_engine.get_remix_pref(f"type:{vtype}")

    # 1. Белый список: пропускать всегда, если конкретный ремикс нравится пользователю
    is_whitelisted = (
        bool(info["liked"])
        or int(t_rec.get("likes", 0) or 0) > 0
        or float(t_rec.get("ewma_score", 0.0) or 0.0) >= 0.5
        or (bool(song_pref.get("preferred_track_id")) and song_pref.get("preferred_track_id") == tid)
        or float(song_pref.get("remix_affinity", 0.0) or 0.0) > 0.3
    )
    if is_whitelisted:
        return True, 0.15, True

    # 2. Жёсткий отсев для конкретной песни после скипа/дизлайка ремикса
    if bool(song_pref.get("block_remixes", False)):
        return False, 0.0, False

    # 3. Не подсовывать непрошеный ремикс поверх любимого/сильного оригинала
    if bnk and taste_engine.has_liked_or_strong_original(bnk):
        return False, 0.0, False

    # 4. Незнакомая песня: проверяем глобальное отношение к типу эдита
    type_aff = float(type_pref.get("remix_affinity", -0.35))
    if type_aff < -0.6:
        return False, 0.0, False
    if type_aff < 0.0:
        return True, -0.25, False
    return True, 0.0, False


def _meta_attr_set(meta: Any, key: str, value: Any) -> None:
    if isinstance(meta, dict):
        meta[key] = value
    else:
        try:
            setattr(meta, key, value)
        except Exception:
            pass


def _copy_meta_with_breakdown(meta: Any, bd: Dict[str, Any]) -> Any:
    _meta_attr_set(meta, "score_breakdown", bd)
    return meta


def _track_matches_recent(track_id: str, bnk: str, recent_keys: Set[str]) -> bool:
    if bnk and bnk in recent_keys:
        return True
    if track_id and track_id in recent_keys:
        return True
    return False


class MusicRecommender:
    """4-ступенчатый гибридный рекомендатор для NoiraMusic."""

    def __init__(
        self,
        taste_engine: MusicTasteEngine,
        *,
        rng: Optional[random.Random] = None,
    ) -> None:
        self.taste_engine = taste_engine
        self.rng = rng or random.Random()
        self.steering = SessionSteeringState()
        self.active_preset: WavePreset = WAVE_PRESETS["main"]

    def set_preset(self, name_or_key: str, group_key: str = "") -> WavePreset:
        self.active_preset = resolve_wave_preset(name_or_key, group_key=group_key)
        return self.active_preset

    def record_outcome(self, meta: Any, outcome: str, *, now: Optional[float] = None) -> str:
        return self.steering.record_outcome(meta, outcome, now=now)

    def _prioritize_liked(self, items: Sequence[Any], *, now: float) -> List[Any]:
        """Стабильно поднимает треки liked-артистов и liked-жанров в начало корзины."""
        if not items:
            return []
        ranked: List[Tuple[int, int, Any]] = []
        for idx, it in enumerate(items):
            info = _extract_full_meta(it)
            a_st = self.taste_engine.get_artist_status(info["artist"], now=now) if info["artist"] else "neutral"
            g_st = self.taste_engine.get_genre_status(info["genre"], now=now) if info["genre"] else "neutral"
            prio = (1 if a_st == "liked" else 0) + (1 if g_st == "liked" else 0)
            ranked.append((prio, -idx, it))
        ranked.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [it for _, _, it in ranked]

    def _gather_buckets(
        self,
        *,
        external: Sequence[Any],
        transitions: Sequence[Any],
        comfort: Sequence[Any],
        rediscovery: Sequence[Any],
        explore: Sequence[Any],
        local_fallback: Sequence[Any],
        target_pool_size: int,
        now: float,
    ) -> List[Tuple[Any, str]]:
        # Базовые доли: 40% external, 25% transitions, 15% comfort, 10% rediscovery, 10% explore
        # В Flow Lock: explore 10% -> 5%, бонус в transitions/comfort.
        is_flow = self.steering.is_flow_lock()
        is_deep = self.steering.is_deep_dive()
        q_ext = max(1, int(round(target_pool_size * 0.40)))
        q_trans = max(1, int(round(target_pool_size * (0.28 if is_flow else 0.25))))
        if is_deep:
            q_trans += 5
        q_comf = max(1, int(round(target_pool_size * (0.17 if is_flow else 0.15))))
        q_redisc = max(1, int(round(target_pool_size * 0.10)))
        q_expl = max(1, int(round(target_pool_size * (0.05 if is_flow else 0.10))))

        bucket_specs = (
            ("external", list(external), q_ext),
            ("transitions", self._prioritize_liked(transitions, now=now), q_trans),
            ("comfort", list(comfort), q_comf),
            ("rediscovery", list(rediscovery), q_redisc),
            ("explore", self._prioritize_liked(explore, now=now), q_expl),
        )

        gathered: List[Tuple[Any, str]] = []
        seen_ids: Set[str] = set()
        leftovers: List[Tuple[Any, str]] = []

        for b_name, items, quota in bucket_specs:
            taken = 0
            for it in items:
                info = _extract_full_meta(it)
                tid = info["id"]
                if tid and tid in seen_ids:
                    continue
                if taken < quota:
                    gathered.append((it, b_name))
                    if tid:
                        seen_ids.add(tid)
                    taken += 1
                else:
                    leftovers.append((it, b_name))

        # Добираем до целевого размера пула, если часть корзин пуста (плавный фолбэк)
        for it, b_name in leftovers:
            if len(gathered) >= target_pool_size:
                break
            info = _extract_full_meta(it)
            tid = info["id"]
            if tid and tid in seen_ids:
                continue
            gathered.append((it, b_name))
            if tid:
                seen_ids.add(tid)

        if len(gathered) < min(12, target_pool_size) and local_fallback:
            for it in local_fallback:
                if len(gathered) >= target_pool_size:
                    break
                info = _extract_full_meta(it)
                tid = info["id"]
                if tid and tid in seen_ids:
                    continue
                gathered.append((it, "local"))
                if tid:
                    seen_ids.add(tid)

        return gathered

    def _filter_and_dedup(
        self,
        raw_pool: List[Tuple[Any, str]],
        *,
        now: float,
        extra_recent_keys: Optional[Set[str]],
        allow_duration_filter: bool,
        is_manual_selection: bool,
        enforce_recency: bool,
        enforce_vibe_ban: bool,
        preset: WavePreset,
    ) -> List[Dict[str, Any]]:
        recent_keys: Set[str] = set()
        if enforce_recency:
            recent_keys.update(self.taste_engine.get_recent_24h_keys(now=now))
            recent_keys.update(self.steering.recent_session_keys())
            if extra_recent_keys:
                recent_keys.update(k for k in extra_recent_keys if k)

        by_bnk: Dict[str, Dict[str, Any]] = {}
        passthrough_idx = 0

        for meta, bucket in raw_pool:
            info = _extract_full_meta(meta)
            tid = info["id"]
            if not tid:
                continue
            if preset.english_only and not is_strictly_english_track(meta, min_year=preset.min_year):
                continue
            n_artist = _norm_artist(info["artist"])
            n_genre = str(info["genre"] or "").strip().lower()
            is_var, vtype = detect_variant(info["title"], info["version"], info["artists"])
            bnk = build_base_norm_key(info["artist"], info["title"], info["version"])

            t_rec = self.taste_engine.get_track_record(tid)
            if bool(t_rec.get("disliked", False)):
                continue

            a_rec = self.taste_engine.get_artist_record(info["artist"], now=now) if info["artist"] else {}
            a_aff_eff = apply_time_decay(
                float(a_rec.get("affinity", 0.0) or 0.0),
                float(a_rec.get("last_played_ts", 0.0) or 0.0),
                now=now,
            )
            if a_aff_eff < -3.0:
                continue
            if str(a_rec.get("status") or "neutral") == "disliked":
                continue
            if n_genre and self.taste_engine.get_genre_status(n_genre, now=now) == "disliked":
                continue

            if enforce_recency and _track_matches_recent(tid, bnk, recent_keys):
                continue

            if enforce_vibe_ban and self.steering.is_banned(n_artist, n_genre, now=now):
                continue

            if allow_duration_filter and not is_manual_selection:
                dur_s = float(info["duration_sec"] or 0.0)
                if dur_s > 0.0 and (dur_s < MIN_TRACK_DURATION_SEC or dur_s > MAX_TRACK_DURATION_SEC):
                    continue

            allowed, b_remix, is_fav_remix = evaluate_remix_filter(meta, self.taste_engine)
            if not allowed:
                continue

            song_pref = self.taste_engine.get_remix_pref(f"song:{bnk}") if bnk else {}
            entry = {
                "meta": meta,
                "info": info,
                "bucket": bucket,
                "t_rec": t_rec,
                "a_rec": a_rec,
                "a_aff_eff": a_aff_eff,
                "n_artist": n_artist,
                "n_genre": n_genre,
                "is_variant": is_var,
                "variant_type": vtype,
                "bnk": bnk,
                "b_remix": b_remix,
                "fav_remix": is_fav_remix,
                "is_preferred": bool(song_pref.get("preferred_track_id") and song_pref.get("preferred_track_id") == tid),
            }

            dedup_key = bnk if bnk and bnk != "::" else f"__id__{tid}_{passthrough_idx}"
            passthrough_idx += 1

            prev = by_bnk.get(dedup_key)
            if prev is None:
                by_bnk[dedup_key] = entry
                continue

            # Умная дедупликация внутри пула:
            # 1) preferred_track_id  2) более высокий ewma_score  3) оригинал (not is_variant)
            cand_rank = (
                1 if entry["is_preferred"] else 0,
                round(float(entry["t_rec"].get("ewma_score", 0.0) or 0.0), 4),
                0 if entry["is_variant"] else 1,
            )
            prev_rank = (
                1 if prev["is_preferred"] else 0,
                round(float(prev["t_rec"].get("ewma_score", 0.0) or 0.0), 4),
                0 if prev["is_variant"] else 1,
            )
            if cand_rank > prev_rank:
                by_bnk[dedup_key] = entry

        return list(by_bnk.values())

    def _score_entry(
        self,
        entry: Dict[str, Any],
        *,
        preset: WavePreset,
        now: float,
    ) -> Tuple[float, Dict[str, Any]]:
        info = entry["info"]
        t_rec = entry["t_rec"]
        a_rec = entry["a_rec"]
        n_artist = entry["n_artist"]
        n_genre = entry["n_genre"]
        plays = int(t_rec.get("plays", 0) or 0)
        likes = int(t_rec.get("likes", 0) or 0)
        t_last = float(t_rec.get("last_played_ts", 0.0) or 0.0)
        raw_ewma = float(t_rec.get("ewma_score", 0.0) or 0.0)
        if raw_ewma == 0.0 and float(t_rec.get("track_weight", 1.0) or 1.0) != 1.0:
            raw_ewma = float(t_rec.get("track_weight", 1.0)) - 1.0
        eff_ewma = apply_time_decay(raw_ewma, t_last, now=now)
        eff_artist = float(entry["a_aff_eff"])

        ctxs = self.taste_engine.active_contexts(forced_context=preset.forced_context)
        genre_w_sum = 0.0
        ctx_sum = 0.0
        for ck in ctxs:
            if n_genre:
                gw = self.taste_engine.get_context_weight(ck, "genre", n_genre, now=now)
                genre_w_sum += gw
                ctx_sum += gw
            if n_artist:
                ctx_sum += self.taste_engine.get_context_weight(ck, "artist", n_artist, now=now)
        genre_w = genre_w_sum / max(1, len(ctxs))
        u_ctx = math.tanh(ctx_sum / max(1, len(ctxs)))

        # U_long: 0.5*tanh(track_ewma) + 0.35*tanh(artist_affinity) + 0.15*genre_weight
        # При plays == 0 перераспределяем вес трека на артиста и жанр
        if plays == 0 and likes == 0:
            u_long = 0.70 * math.tanh(eff_artist) + 0.30 * math.tanh(genre_w)
        else:
            u_long = (
                0.50 * math.tanh(eff_ewma)
                + 0.35 * math.tanh(eff_artist)
                + 0.15 * math.tanh(genre_w)
            )
        if preset.prefer_familiar and (plays >= 3 or likes > 0 or info["liked"]):
            u_long += 0.35
        if preset.prefer_rediscovery and t_last > 0.0 and (now - t_last) > (30.0 * 86400.0) and raw_ewma > 1.2:
            u_long += 0.35

        # U_session по скользящему окну последних 6 треков сессии
        u_session = 0.0
        recent_ev = list(reversed(self.steering.session_events[-len(_SESSION_DECAY_WEIGHTS):]))
        for idx, ev in enumerate(recent_ev):
            sw = _SESSION_DECAY_WEIGHTS[idx]
            ev_out = str(ev.get("outcome") or "")
            ev_art = str(ev.get("norm_artist") or "")
            ev_gen = str(ev.get("genre") or "")
            if ev_out in ("full_listen", "like", "repeat", "late_skip"):
                if n_genre and ev_gen and n_genre == ev_gen:
                    u_session += 0.50 * sw
                if n_artist and ev_art and n_artist != ev_art:
                    tr_w = self.taste_engine.get_transition_weight(ev_art, n_artist, now=now)
                    if tr_w > 0.0:
                        u_session += 0.40 * min(1.0, tr_w) * sw
            elif ev_out in ("instant_skip", "early_skip", "dislike"):
                if (n_artist and ev_art and n_artist == ev_art) or (n_genre and ev_gen and n_genre == ev_gen):
                    u_session -= 0.70 * sw
        if self.steering.is_deep_dive():
            if self.steering.deep_dive_genre and n_genre == self.steering.deep_dive_genre:
                u_session += 0.35
            if self.steering.deep_dive_artist and n_artist:
                tr_w = self.taste_engine.get_transition_weight(self.steering.deep_dive_artist, n_artist, now=now)
                if tr_w > 0.0:
                    u_session += 0.30 * min(1.0, tr_w)
        u_session = max(-1.5, min(1.5, u_session))

        # U_novelty = 1 / sqrt(1 + plays)
        u_novelty = 1.0 / math.sqrt(1.0 + max(0, plays))

        # P_fatigue = 0.8 * exp(-hours_since_artist_played / 6.0) + 0.15 * plays_last_14d
        a_last = float(a_rec.get("last_played_ts", 0.0) or 0.0)
        if a_last > 0.0 and now >= a_last:
            hrs_since_artist = (now - a_last) / 3600.0
            artist_rec_pen = 0.8 * math.exp(-hrs_since_artist / 6.0)
        else:
            artist_rec_pen = 0.0
        plays_14d = self.taste_engine.get_plays_last_14d(info["id"], now=now)
        p_fatigue = artist_rec_pen + 0.15 * float(plays_14d)

        # Веса с учётом Deep Dive
        w1, w2, w3, w4 = preset.w1, preset.w2, preset.w3, preset.w4
        if self.steering.is_deep_dive():
            w2 = w2 + 0.25
            s_w = w1 + w2 + w3 + w4
            w1, w2, w3, w4 = w1 / s_w, w2 / s_w, w3 / s_w, w4 / s_w

        sigma = 0.03 if self.steering.is_flow_lock() else 0.08
        noise = self.rng.gauss(0.0, sigma) if sigma > 0 else 0.0
        b_remix = float(entry["b_remix"])

        total = (
            w1 * u_long
            + w2 * u_session
            + w3 * u_ctx
            + w4 * u_novelty
            - p_fatigue
            + b_remix
            + noise
        )

        bd: Dict[str, Any] = {
            "total": round(float(total), 3),
            "u_long": round(float(u_long), 3),
            "u_session": round(float(u_session), 3),
            "u_ctx": round(float(u_ctx), 3),
            "u_novelty": round(float(u_novelty), 3),
            "fatigue": round(float(p_fatigue), 3),
            "b_remix": round(float(b_remix), 3),
            "variant_type": str(entry["variant_type"]),
            "source_bucket": str(entry["bucket"]),
            "steering_mode": self.steering.active_mode_label(now=now),
            "fav_remix": bool(entry["fav_remix"]),
        }
        return float(total), bd

    def _mmr_rerank(
        self,
        scored: List[Tuple[float, Dict[str, Any], Dict[str, Any]]],
        *,
        output_size: int,
        preset: WavePreset,
        seed_artist: str,
        artist_gap_window: int = ARTIST_GAP_WINDOW,
        album_gap_window: int = ALBUM_GAP_WINDOW,
        offline_mode: bool = False,
    ) -> List[Any]:
        if not scored:
            return []
        remaining = list(scored)
        remaining.sort(key=lambda x: x[0], reverse=True)

        # Нормализация скора в [0, 1] для устойчивой работы MMR
        max_s = remaining[0][0]
        min_s = remaining[-1][0]
        span = (max_s - min_s) if (max_s - min_s) > 1e-6 else 1.0

        norm_seed = _norm_artist(seed_artist)
        selected: List[Dict[str, Any]] = []
        result: List[Any] = []
        target = max(1, min(int(output_size), len(remaining)))
        eff_artist_gap = max(0, int(artist_gap_window))
        eff_album_gap = max(0, int(album_gap_window))

        while remaining and len(result) < target:
            recent_artists = (
                [e["n_artist"] for e in selected[-eff_artist_gap:] if e["n_artist"]]
                if eff_artist_gap > 0
                else []
            )
            recent_albums = (
                [e["info"]["album_id"] for e in selected[-eff_album_gap:] if e["info"]["album_id"]]
                if eff_album_gap > 0
                else []
            )
            last_two_genres = [e["n_genre"] for e in selected[-2:]]

            def _is_hard_blocked(e: Dict[str, Any]) -> bool:
                na = e["n_artist"]
                alb = e["info"]["album_id"]
                if na and na in recent_artists:
                    return True
                if alb and alb in recent_albums:
                    return True
                if preset.is_artist_mix and norm_seed and na == norm_seed:
                    # В режиме «В стиле артиста»: сам артист не чаще 1 из 4 треков
                    if any(x["n_artist"] == norm_seed for x in selected[-3:]):
                        return True
                return False

            feasible = [item for item in remaining if not _is_hard_blocked(item[1])]
            candidates_to_pick = feasible if feasible else remaining

            best_tuple = None
            best_mmr = -1e9
            for item in candidates_to_pick:
                raw_s, entry, _bd = item
                rel = (raw_s - min_s) / span
                sim = 0.0
                if not feasible:
                    # При неизбежном ослаблении жёсткого бана штрафуем недавних артистов/альбомы
                    na = entry["n_artist"]
                    alb = entry["info"]["album_id"]
                    if na and na in recent_artists:
                        sim = max(sim, 0.9 - 0.1 * recent_artists[::-1].index(na))
                    if alb and alb in recent_albums:
                        sim = max(sim, 0.8)
                ng = entry["n_genre"]
                if ng and len(last_two_genres) == 2 and last_two_genres[0] == ng and last_two_genres[1] == ng:
                    sim = max(sim, 0.4)
                mmr = MMR_LAMBDA * rel - (1.0 - MMR_LAMBDA) * sim
                if mmr > best_mmr:
                    best_mmr = mmr
                    best_tuple = item

            if best_tuple is None:
                break
            remaining.remove(best_tuple)
            _raw_s, best_entry, best_bd = best_tuple
            if offline_mode:
                best_bd = dict(best_bd)
                best_bd["source_bucket"] = "offline"
            selected.append(best_entry)
            meta = best_entry["meta"]
            _copy_meta_with_breakdown(meta, best_bd)
            result.append(meta)

        return result

    def build_queue(
        self,
        external_candidates: Sequence[Any],
        *,
        transition_candidates: Optional[Sequence[Any]] = None,
        comfort_candidates: Optional[Sequence[Any]] = None,
        rediscovery_candidates: Optional[Sequence[Any]] = None,
        explore_candidates: Optional[Sequence[Any]] = None,
        local_fallback: Optional[Sequence[Any]] = None,
        recheck_candidate: Optional[Any] = None,
        output_size: int = 10,
        target_pool_size: int = 60,
        seed_artist: str = "",
        extra_recent_keys: Optional[Set[str]] = None,
        allow_duration_filter: bool = True,
        is_manual_selection: bool = False,
        preset: Optional[WavePreset] = None,
        offline_mode: bool = False,
        now: Optional[float] = None,
    ) -> List[Any]:
        ts = float(now if now is not None else time.time())
        eff_preset = preset or self.active_preset

        raw_pool = self._gather_buckets(
            external=external_candidates or (),
            transitions=transition_candidates or (),
            comfort=comfort_candidates or (),
            rediscovery=rediscovery_candidates or (),
            explore=explore_candidates or (),
            local_fallback=local_fallback or (),
            target_pool_size=max(output_size, int(target_pool_size)),
            now=ts,
        )
        result: List[Any] = []
        if raw_pool:
            is_small_offline = bool(offline_mode and len(raw_pool) < 30)
            filtered = self._filter_and_dedup(
                raw_pool,
                now=ts,
                extra_recent_keys=extra_recent_keys,
                allow_duration_filter=allow_duration_filter,
                is_manual_selection=is_manual_selection,
                enforce_recency=True,
                enforce_vibe_ban=True,
                preset=eff_preset,
            )
            # Защита маленькой локальной библиотеки (< 30 треков):
            # если строгий фильтр 24ч / 40 треков оставил слишком мало кандидатов —
            # мягко ослабляем recency, сохраняя дизлайки, disliked артистов/жанры, ремикс-фильтр и english_only.
            if is_small_offline and len(filtered) < min(int(output_size), len(raw_pool)):
                relaxed_small = self._filter_and_dedup(
                    raw_pool,
                    now=ts,
                    extra_recent_keys=None,
                    allow_duration_filter=allow_duration_filter,
                    is_manual_selection=is_manual_selection,
                    enforce_recency=False,
                    enforce_vibe_ban=True,
                    preset=eff_preset,
                )
                if len(relaxed_small) > len(filtered):
                    filtered = relaxed_small
            # Если после жёстких фильтров пусто, аккуратно ослабляем только recency/vibe_ban
            # (дизлайки, artist/genre status == 'disliked', фильтр ремиксов и english_only остаются жёсткими!).
            if not filtered:
                filtered = self._filter_and_dedup(
                    raw_pool,
                    now=ts,
                    extra_recent_keys=None,
                    allow_duration_filter=allow_duration_filter,
                    is_manual_selection=is_manual_selection,
                    enforce_recency=False,
                    enforce_vibe_ban=True,
                    preset=eff_preset,
                )
            if not filtered:
                filtered = self._filter_and_dedup(
                    raw_pool,
                    now=ts,
                    extra_recent_keys=None,
                    allow_duration_filter=allow_duration_filter,
                    is_manual_selection=is_manual_selection,
                    enforce_recency=False,
                    enforce_vibe_ban=False,
                    preset=eff_preset,
                )
            if filtered:
                scored: List[Tuple[float, Dict[str, Any], Dict[str, Any]]] = []
                for entry in filtered:
                    total, bd = self._score_entry(entry, preset=eff_preset, now=ts)
                    scored.append((total, entry, bd))

                if is_small_offline:
                    uniq_artists = len({e["n_artist"] for e in filtered if e["n_artist"]})
                    uniq_albums = len({e["info"]["album_id"] for e in filtered if e["info"]["album_id"]})
                    eff_artist_gap = min(ARTIST_GAP_WINDOW, max(0, uniq_artists - 1))
                    eff_album_gap = min(ALBUM_GAP_WINDOW, max(0, uniq_albums - 1))
                else:
                    eff_artist_gap = ARTIST_GAP_WINDOW
                    eff_album_gap = ALBUM_GAP_WINDOW

                result = self._mmr_rerank(
                    scored,
                    output_size=output_size,
                    preset=eff_preset,
                    seed_artist=seed_artist,
                    artist_gap_window=eff_artist_gap,
                    album_gap_window=eff_album_gap,
                    offline_mode=offline_mode,
                )

        # Единственный слот «Проверка вкуса (1/100)» — в обход фильтра дизлайков, только вне «Любимое»,
        # и с обязательным соблюдением языкового/эпохального фильтра специализированной волны.
        if recheck_candidate is not None and eff_preset.key != "favorite":
            if eff_preset.english_only and not is_strictly_english_track(recheck_candidate, min_year=eff_preset.min_year):
                recheck_candidate = None
        if recheck_candidate is not None and eff_preset.key != "favorite":
            rec_info = _extract_full_meta(recheck_candidate)
            rec_id = rec_info["id"]
            if rec_id and not any(_extract_full_meta(x)["id"] == rec_id for x in result):
                _is_var, vtype = detect_variant(rec_info["title"], rec_info["version"], rec_info["artists"])
                rec_bd: Dict[str, Any] = {
                    "total": 0.0,
                    "u_long": 0.0,
                    "u_session": 0.0,
                    "u_ctx": 0.0,
                    "u_novelty": 0.0,
                    "fatigue": 0.0,
                    "b_remix": 0.0,
                    "variant_type": vtype,
                    "source_bucket": "recheck",
                    "steering_mode": self.steering.active_mode_label(now=ts),
                    "fav_remix": False,
                    "is_recheck": True,
                }
                _copy_meta_with_breakdown(recheck_candidate, rec_bd)
                _meta_attr_set(recheck_candidate, "is_recheck", True)
                if len(result) >= output_size and output_size >= 2:
                    result = result[: output_size - 1]
                insert_pos = min(len(result), 2) if len(result) >= 3 else len(result)
                result.insert(insert_pos, recheck_candidate)

        return result
