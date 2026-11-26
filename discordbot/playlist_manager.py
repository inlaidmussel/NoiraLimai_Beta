"""
playlist_manager.py - Менеджер плейлистов для Discord-бота NoiraLimai.
Позволяет создавать, сохранять, просматривать, удалять и загружать плейлисты треков.
"""

import os
import json
import time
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
