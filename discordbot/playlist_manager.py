"""
playlist_manager.py - Менеджер плейлистов для Discord-бота NoiraLimai.
Позволяет создавать, сохранять, просматривать, удалять и загружать плейлисты треков.
"""

import re
import json
import time
import urllib.request
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

PLAYLISTS_FILE = Path(__file__).resolve().parent / "playlists.json"


def _clean_name(raw: str) -> str:
    """Очищает название плейлиста от окружающих кавычек и лишних пробелов."""
    if not raw:
        return ""
    s = raw.strip()
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        s = s[1:-1].strip()
    if (s.startswith('«') and s.endswith('»')) or (s.startswith('“') and s.endswith('”')):
        s = s[1:-1].strip()
    return s


def load_playlists() -> Dict[str, Any]:
    if not PLAYLISTS_FILE.exists():
        return {}
    try:
        data = json.loads(PLAYLISTS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
        return {}
    except Exception:
        return {}


def save_all_playlists(data: Dict[str, Any]) -> bool:
    try:
        PLAYLISTS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except Exception:
        return False


def get_playlist(name: str) -> Optional[Dict[str, Any]]:
    clean = _clean_name(name)
    if not clean:
        return None
    key = clean.lower()
    data = load_playlists()
    if key in data:
        return data[key]
    for k, v in data.items():
        if k == key or v.get("name", "").lower() == key:
            return v
    return None


def save_playlist(name: str, tracks: List[str], author: str = "") -> Tuple[bool, str]:
    clean = _clean_name(name)
    if not clean:
        return False, "Название плейлиста не может быть пустым."
    clean_tracks = [t.strip() for t in tracks if t and t.strip()]
    if not clean_tracks:
        return False, "В плейлисте должен быть хотя бы один трек."

    key = clean.lower()
    data = load_playlists()
    data[key] = {
        "name": clean,
        "tracks": clean_tracks,
        "created_by": author,
        "updated_at": time.time(),
        "track_count": len(clean_tracks)
    }
    ok = save_all_playlists(data)
    if ok:
        return True, f"Плейлист «{clean}» успешно сохранен ({len(clean_tracks)} треков)."
    return False, "Ошибка сохранения файла плейлистов."


def delete_playlist(name: str) -> Tuple[bool, str]:
    clean = _clean_name(name)
    if not clean:
        return False, "Название не указано."
    key = clean.lower()
    data = load_playlists()
    found_key = None
    if key in data:
        found_key = key
    else:
        for k, v in data.items():
            if k == key or v.get("name", "").lower() == key:
                found_key = k
                break
    if not found_key:
        return False, f"Плейлист «{clean}» не найден."
    del data[found_key]
    save_all_playlists(data)
    return True, f"Плейлист «{clean}» успешно удален."


def list_playlists() -> List[Dict[str, Any]]:
    data = load_playlists()
    res = []
    for k, v in data.items():
        res.append({
            "key": k,
            "name": v.get("name", k),
            "tracks": v.get("tracks", []),
            "count": len(v.get("tracks", [])),
            "created_by": v.get("created_by", ""),
            "updated_at": v.get("updated_at", 0)
        })
    return sorted(res, key=lambda x: x["name"].lower())


def add_track_to_playlist(name: str, track: str, author: str = "") -> Tuple[bool, str]:
    """Добавляет трек в существующий плейлист или создаёт новый при отсутствии."""
    clean = _clean_name(name)
    clean_track = (track or "").strip()
    if not clean:
        return False, "Не указано название плейлиста."
    if not clean_track:
        return False, "Не указан трек для добавления."

    data = load_playlists()
    key = clean.lower()
    entry = data.get(key)
    if entry is None:
        return save_playlist(clean, [clean_track], author=author)

    tracks = list(entry.get("tracks", []))
    if clean_track in tracks:
        return True, f"Трек «{clean_track}» уже есть в плейлисте «{entry.get('name', clean)}»."
    tracks.append(clean_track)
    entry["tracks"] = tracks
    entry["updated_at"] = time.time()
    entry["track_count"] = len(tracks)
    if save_all_playlists(data):
        return True, f"Трек «{clean_track}» добавлен в плейлист «{entry.get('name', clean)}» ({len(tracks)} шт.)."
    return False, "Ошибка сохранения файла плейлистов."


def remove_track_from_playlist(name: str, target: str) -> Tuple[bool, str]:
    """Удаляет трек из плейлиста по номеру (1-based) или по части названия."""
    clean = _clean_name(name)
    query = (target or "").strip()
    if not clean:
        return False, "Не указано название плейлиста."
    if not query:
        return False, "Укажите номер трека или часть его названия для удаления."

    data = load_playlists()
    key = clean.lower()
    entry = data.get(key)
    if entry is None:
        for k, v in data.items():
            if k == key or v.get("name", "").lower() == key:
                key = k
                entry = v
                break
    if entry is None:
        return False, f"Плейлист «{clean}» не найден."

    tracks = list(entry.get("tracks", []))
    if not tracks:
        return False, f"Плейлист «{entry.get('name', clean)}» уже пуст."

    remove_idx: Optional[int] = None
    if query.isdigit():
        num = int(query)
        if 1 <= num <= len(tracks):
            remove_idx = num - 1
        else:
            return False, f"В плейлисте «{entry.get('name', clean)}» только {len(tracks)} трек(ов), номер {num} вне диапазона."
    else:
        q_low = query.lower()
        for i, tr in enumerate(tracks):
            if q_low in tr.lower():
                remove_idx = i
                break

    if remove_idx is None:
        return False, f"Трек «{query}» не найден в плейлисте «{entry.get('name', clean)}»."

    removed_track = tracks.pop(remove_idx)
    entry["tracks"] = tracks
    entry["updated_at"] = time.time()
    entry["track_count"] = len(tracks)
    if save_all_playlists(data):
        return True, f"Трек «{removed_track}» удалён из плейлиста «{entry.get('name', clean)}» (осталось {len(tracks)} шт.)."
    return False, "Ошибка сохранения файла плейлистов."


def _fetch_text_url(url: str, timeout: float = 8.0) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def _extract_tracks_from_spotify_html(html: str) -> Tuple[str, List[str]]:
    tracks: List[str] = []
    title = "Spotify Плейлист"

    m_next = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
    if m_next:
        try:
            payload = json.loads(m_next.group(1))
            entity = payload.get("props", {}).get("pageProps", {}).get("state", {}).get("data", {}).get("entity", {})
            if entity.get("name"):
                title = str(entity["name"])
            for tr in entity.get("trackList", []) or []:
                t_name = str(tr.get("title") or tr.get("name") or "").strip()
                sub = str(tr.get("subtitle") or "").strip()
                if t_name:
                    tracks.append(f"{sub} - {t_name}" if sub else t_name)
        except Exception:
            pass

    if not tracks:
        m_title = re.search(r'<meta[^>]+property="og:title"[^>]+content="([^"]+)"', html)
        if m_title:
            title = m_title.group(1).strip()
        for m in re.finditer(r'"title"\s*:\s*"([^"]{2,120})"\s*,\s*"subtitle"\s*:\s*"([^"]{1,100})"', html):
            t_name, artist = m.group(1).strip(), m.group(2).strip()
            entry = f"{artist} - {t_name}" if artist else t_name
            if entry not in tracks:
                tracks.append(entry)
    return title, tracks


def _extract_tracks_from_yandex_payload(raw_text: str) -> Tuple[str, List[str]]:
    tracks: List[str] = []
    title = "Яндекс Музыка Плейлист"

    try:
        data = json.loads(raw_text)
        pl = data.get("playlist") or data.get("result") or data
        if isinstance(pl, dict):
            if pl.get("title"):
                title = str(pl["title"])
            for raw_tr in pl.get("tracks", []) or []:
                if not isinstance(raw_tr, dict):
                    continue
                tr = raw_tr.get("track") if isinstance(raw_tr.get("track"), dict) else raw_tr
                t_title = str(tr.get("title") or "").strip()
                artists = [str(a.get("name") or "").strip() for a in (tr.get("artists") or []) if isinstance(a, dict) and a.get("name")]
                if t_title:
                    tracks.append(f"{', '.join(artists)} - {t_title}" if artists else t_title)
        if tracks:
            return title, tracks
    except Exception:
        pass

    m_title = re.search(r'<meta[^>]+property="og:title"[^>]+content="([^"]+)"', raw_text)
    if m_title:
        title = m_title.group(1).strip()
    for m in re.finditer(r'"title"\s*:\s*"([^"]{2,120})"[^}]{0,260}"artists"\s*:\s*\[\s*\{[^}]*"name"\s*:\s*"([^"]{1,100})"', raw_text):
        t_name, artist = m.group(1).strip(), m.group(2).strip()
        entry = f"{artist} - {t_name}" if artist else t_name
        if entry not in tracks:
            tracks.append(entry)
    return title, tracks


def parse_external_playlist_tracks(url: str, raw_content: Optional[str] = None, limit: int = 150) -> Tuple[str, List[str]]:
    """Извлекает список треков из публичной ссылки Яндекс.Музыки или Spotify."""
    clean_url = (url or "").strip()
    low = clean_url.lower()

    if "open.spotify.com" in low:
        embed_url = clean_url
        m = re.search(r"open\.spotify\.com/(playlist|album|track)/([A-Za-z0-9]+)", clean_url)
        if m and "/embed/" not in low:
            embed_url = f"https://open.spotify.com/embed/{m.group(1)}/{m.group(2)}"
        html = raw_content if raw_content is not None else _fetch_text_url(embed_url)
        title, tracks = _extract_tracks_from_spotify_html(html)
        if not tracks and raw_content is None:
            try:
                from urllib.parse import quote
                oembed_raw = _fetch_text_url(f"https://open.spotify.com/oembed?url={quote(clean_url, safe='')}")
                oembed = json.loads(oembed_raw)
                o_title = str(oembed.get("title") or "").strip()
                if o_title:
                    title = o_title
                    if m and m.group(1) == "track":
                        tracks = [o_title]
            except Exception:
                pass
        return title, tracks[:limit]

    if "music.yandex." in low:
        raw = raw_content
        if raw is None:
            m_ym = re.search(r"/users/([^/]+)/playlists/(\d+)", clean_url)
            m_uuid = re.search(r"/playlists/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", clean_url, re.IGNORECASE)
            if m_ym:
                api_url = f"https://music.yandex.ru/handlers/playlist.jsx?owner={m_ym.group(1)}&kinds={m_ym.group(2)}"
                try:
                    raw = _fetch_text_url(api_url)
                except Exception:
                    raw = _fetch_text_url(clean_url)
            elif m_uuid:
                api_url = f"https://api.music.yandex.net/playlist/{m_uuid.group(1)}"
                try:
                    raw = _fetch_text_url(api_url)
                except Exception:
                    raw = _fetch_text_url(clean_url)
            else:
                raw = _fetch_text_url(clean_url)
        title, tracks = _extract_tracks_from_yandex_payload(raw)
        return title, tracks[:limit]

    return "", []
