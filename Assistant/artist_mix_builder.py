"""
Assistant/artist_mix_builder.py — Генератор настоящего микса «В стиле артиста».

Пропорция микса:
- ~30-35% треков самого выбранного артиста;
- ~65-70% треков похожих исполнителей (чередуются так, чтобы один и тот же артист
  не шёл больше 2 раз подряд).

Источники похожих артистов и треков:
1. Yandex Music API: `rotor_station_tracks(f"artist:{artist_id}")` и/или `artists_brief_info(artist_id)` -> `similar_artists`.
2. Автоматический фоллбэк без ключей: публичный Deezer API (`https://api.deezer.com/artist/<id>/related`)
   + поиск треков через Yandex/Deezer (`TrackMeta` с `cover_url` и `stream_url`/preview при отсутствии токена).
"""

from __future__ import annotations

import json
import random
import re
import urllib.parse
import urllib.request
from typing import Any, List, Optional, Sequence, Tuple

from yandex_music_service import TrackMeta, _format_cover_url

_UA = "NoiraLimai/5.0 (NoiraMusic ArtistMix)"


def _norm_name(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip().lower())


def _primary_artist_name(track: TrackMeta) -> str:
    if getattr(track, "artists", None):
        return str(track.artists[0] or "").strip()
    return str(getattr(track, "artist", "") or "").strip()


def _http_get_json(url: str, timeout: float = 5.5) -> Optional[dict]:
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if getattr(resp, "status", 200) >= 400:
                return None
            return json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return None


def fetch_deezer_related_artists(artist_name: str, limit: int = 8) -> Tuple[Optional[int], List[str]]:
    """Находит artist_id и список похожих исполнителей через публичный Deezer API."""
    candidates = [artist_name.strip()]
    for sep in ("&", ",", "feat.", "ft.", " x "):
        if sep in artist_name:
            head = artist_name.split(sep, 1)[0].strip()
            if head and head not in candidates:
                candidates.append(head)
            break

    dz_id: Optional[int] = None
    for q in candidates:
        if not q:
            continue
        url = "https://api.deezer.com/search/artist?limit=3&q=" + urllib.parse.quote(q)
        data = _http_get_json(url)
        items = (data or {}).get("data") or []
        if items:
            dz_id = items[0].get("id")
            if dz_id:
                break

    if not dz_id:
        return None, []

    rel_url = f"https://api.deezer.com/artist/{dz_id}/related?limit={max(4, min(15, limit))}"
    rel_data = _http_get_json(rel_url)
    related: List[str] = []
    for item in (rel_data or {}).get("data") or []:
        n = str(item.get("name") or "").strip()
        if n and _norm_name(n) != _norm_name(artist_name):
            related.append(n)
    return int(dz_id), related


def fetch_deezer_artist_tracks(artist_name: str, limit: int = 5) -> List[TrackMeta]:
    """Фоллбэк: популярные треки артиста через Deezer (30s preview URL, если нет YM токена)."""
    url = f"https://api.deezer.com/search/track?limit={max(1, limit * 2)}&q=" + urllib.parse.quote(artist_name)
    data = _http_get_json(url)
    tracks: List[TrackMeta] = []
    target_norm = _norm_name(artist_name)
    for item in (data or {}).get("data") or []:
        preview = str(item.get("preview") or "").strip()
        title = str(item.get("title") or "").strip()
        art_obj = item.get("artist") or {}
        art_name = str(art_obj.get("name") or artist_name).strip()
        alb_obj = item.get("album") or {}
        cover_url = str(alb_obj.get("cover_medium") or alb_obj.get("cover") or "").strip()
        tid = f"dz:{item.get('id')}"
        if not title or not preview:
            continue
        # Приоритет трекам искомого артиста
        if target_norm and target_norm not in _norm_name(art_name) and _norm_name(art_name) not in target_norm:
            continue
        tracks.append(
            TrackMeta(
                id=tid,
                title=title,
                artists=[art_name],
                duration_ms=int(item.get("duration") or 30) * 1000,
                cover_url=cover_url,
                source_type="deezer",
                stream_entry=preview,
            )
        )
        if len(tracks) >= limit:
            break
    return tracks


def interleave_artist_mix(
    seed_tracks: Sequence[TrackMeta],
    similar_tracks: Sequence[TrackMeta],
    seed_artist_name: str,
    *,
    max_tracks: int = 24,
    seed_ratio: float = 0.33,
    rng: Optional[random.Random] = None,
) -> List[TrackMeta]:
    """
    Собирает сбалансированный микс: ~33% seed-артиста и ~67% похожих исполнителей.
    Гарантирует, что один и тот же артист не идёт больше 2 раз подряд.
    """
    r = rng or random
    seed_pool = list(seed_tracks)
    sim_pool = list(similar_tracks)
    r.shuffle(seed_pool)
    r.shuffle(sim_pool)

    # Убираем дубликаты по ID
    seen: set[str] = set()
    uniq_seed: List[TrackMeta] = []
    for t in seed_pool:
        if t.id not in seen:
            seen.add(t.id)
            uniq_seed.append(t)
    uniq_sim: List[TrackMeta] = []
    for t in sim_pool:
        if t.id not in seen:
            seen.add(t.id)
            uniq_sim.append(t)

    if not uniq_seed and not uniq_sim:
        return []
    if not uniq_sim:
        return uniq_seed[:max_tracks]
    if not uniq_seed:
        return uniq_sim[:max_tracks]

    target_seed = max(1, int(round(max_tracks * seed_ratio)))
    result: List[TrackMeta] = []
    last_artists: List[str] = []
    seed_used = 0

    def _pick_from(pool: List[TrackMeta]) -> Optional[TrackMeta]:
        if not pool:
            return None
        # Не даём одному артисту идти больше 2 раз подряд
        blocked = last_artists[-1] if (len(last_artists) >= 2 and last_artists[-1] == last_artists[-2]) else ""
        for i, cand in enumerate(pool):
            anorm = _norm_name(_primary_artist_name(cand))
            if not blocked or anorm != blocked:
                return pool.pop(i)
        return pool.pop(0)

    step = 0
    while len(result) < max_tracks and (uniq_seed or uniq_sim):
        # Шаблон 1-из-3 (~33% seed, ~67% similar): позиции 0, 3, 6, ...
        want_seed = (step % 3 == 0) and seed_used < target_seed and bool(uniq_seed)
        if not uniq_sim:
            want_seed = True
        picked = _pick_from(uniq_seed if want_seed else uniq_sim)
        if picked is None:
            picked = _pick_from(uniq_sim if want_seed else uniq_seed)
        if picked is None:
            break
        result.append(picked)
        anorm = _norm_name(_primary_artist_name(picked))
        if anorm == _norm_name(seed_artist_name) or want_seed:
            if anorm == _norm_name(seed_artist_name):
                seed_used += 1
        last_artists.append(anorm)
        step += 1

    return result


def build_artist_mix(
    artist_name: str,
    ym_service: Any = None,
    *,
    max_tracks: int = 24,
) -> Tuple[List[TrackMeta], str]:
    """
    Собирает настоящий микс «В стиле артиста <artist_name>».
    Возвращает `(tracks, batch_id)`.
    """
    clean = (artist_name or "").strip()
    if not clean:
        return [], ""

    seed_tracks: List[TrackMeta] = []
    similar_tracks: List[TrackMeta] = []
    batch_id = f"artist_mix:{_norm_name(clean)}"

    # Источник 1: Yandex Music API (rotor_station_tracks + artists_brief_info -> similar_artists)
    if ym_service is not None and getattr(ym_service, "has_token", lambda: False)():
        client = getattr(ym_service, "_client", None)
        lock = getattr(ym_service, "_api_lock", None)
        if client is not None:
            try:
                def _call(fn):
                    if lock is not None:
                        with lock:
                            return fn()
                    return fn()

                sres = _call(lambda: client.search(clean, type_="artist", nocorrect=True))
                a_results = getattr(getattr(sres, "artists", None), "results", None) or []
                if a_results:
                    artist_id = str(getattr(a_results[0], "id", "") or "").strip()
                    if artist_id:
                        # 1a. Пробуем радио-станцию по артисту
                        try:
                            st_id = f"artist:{artist_id}"
                            ok, st_tracks, st_batch, _err = ym_service.fetch_wave_tracks(station_id=st_id)
                            if ok and st_tracks:
                                batch_id = st_batch or batch_id
                                seed_norm = _norm_name(clean)
                                for tr in st_tracks:
                                    if _norm_name(_primary_artist_name(tr)) == seed_norm:
                                        seed_tracks.append(tr)
                                    else:
                                        similar_tracks.append(tr)
                        except Exception:
                            pass

                        # 1b. Если мало похожих или seed — добираем из artists_brief_info
                        if len(seed_tracks) < 6 or len(similar_tracks) < 10:
                            try:
                                brief = _call(lambda: client.artists_brief_info(artist_id))
                                for tr_obj in (getattr(brief, "popular_tracks", None) or [])[:10]:
                                    meta = ym_service._track_to_meta(tr_obj, station_id=f"artist:{artist_id}")
                                    if meta is not None:
                                        seed_tracks.append(meta)
                                sim_artists = (getattr(brief, "similar_artists", None) or [])[:7]
                                for sa in sim_artists:
                                    sa_id = str(getattr(sa, "id", "") or "").strip()
                                    if not sa_id:
                                        continue
                                    try:
                                        sa_tracks = _call(lambda sid=sa_id: client.artists_tracks(sid, page=0, page_size=4))
                                        for tr_obj in getattr(sa_tracks, "tracks", None) or []:
                                            meta = ym_service._track_to_meta(tr_obj, station_id=f"artist:{artist_id}")
                                            if meta is not None:
                                                similar_tracks.append(meta)
                                    except Exception:
                                        continue
                            except Exception:
                                pass
            except Exception:
                pass

    # Источник 2: Фоллбэк через публичный Deezer API (related artists -> поиск в Yandex / Deezer)
    if len(similar_tracks) < 6 or len(seed_tracks) < 3:
        _dz_id, rel_names = fetch_deezer_related_artists(clean, limit=8)
        ym_ok = bool(ym_service is not None and getattr(ym_service, "has_token", lambda: False)())

        def _search_ym_tracks(q: str, limit: int) -> List[TrackMeta]:
            if not ym_ok:
                return []
            client = getattr(ym_service, "_client", None)
            lock = getattr(ym_service, "_api_lock", None)
            if client is None:
                return []
            try:
                if lock is not None:
                    with lock:
                        res = client.search(q, type_="track", nocorrect=True)
                else:
                    res = client.search(q, type_="track", nocorrect=True)
                out: List[TrackMeta] = []
                for tr_obj in (getattr(getattr(res, "tracks", None), "results", None) or [])[:limit]:
                    meta = ym_service._track_to_meta(tr_obj, station_id=batch_id)
                    if meta is not None:
                        out.append(meta)
                return out
            except Exception:
                return []

        if len(seed_tracks) < 3:
            found_seed = _search_ym_tracks(clean, 8) or fetch_deezer_artist_tracks(clean, limit=8)
            seed_tracks.extend(found_seed)

        for rname in rel_names[:7]:
            found_sim = _search_ym_tracks(rname, 3) or fetch_deezer_artist_tracks(rname, limit=3)
            similar_tracks.extend(found_sim)

    mixed = interleave_artist_mix(seed_tracks, similar_tracks, clean, max_tracks=max_tracks, seed_ratio=0.33)
    return mixed, batch_id
