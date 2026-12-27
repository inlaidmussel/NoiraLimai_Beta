"""
playlists_store.py - Локальное хранилище пользовательских плейлистов (playlists.json)
с опциональной синхронизацией в Яндекс.Музыку.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple


DEFAULT_PLAYLISTS_PATH = Path(__file__).resolve().parent / "playlists.json"


class UserPlaylistsStore:
    """Потокобезопасное хранилище пользовательских плейлистов в playlists.json."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path else DEFAULT_PLAYLISTS_PATH
        self._lock = threading.RLock()
        self._data: Dict[str, Any] = {"playlists": []}
        self._load()

    def _load(self) -> None:
        with self._lock:
            if not self.path.exists():
                self._data = {"playlists": []}
                return
            try:
                raw = self.path.read_text(encoding="utf-8", errors="ignore").strip()
                parsed = json.loads(raw) if raw else {}
                if isinstance(parsed, dict) and isinstance(parsed.get("playlists"), list):
                    self._data = parsed
                else:
                    self._data = {"playlists": []}
            except Exception:
                self._data = {"playlists": []}

    def _save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)

    def list_playlists(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(p) for p in self._data.get("playlists", []) if isinstance(p, dict)]

    def get_playlist(self, playlist_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            for p in self._data.get("playlists", []):
                if str(p.get("id") or "") == str(playlist_id):
                    return dict(p)
        return None

    def create_playlist(
        self,
        name: str,
        *,
        cover_color: str = "#8B5CF6",
        cover_path: str = "",
        ym_kind: Optional[str] = None,
    ) -> Tuple[bool, Dict[str, Any], str]:
        clean = str(name or "").strip()
        if not clean:
            return False, {}, "Введите название плейлиста."
        with self._lock:
            for p in self._data["playlists"]:
                if str(p.get("name") or "").strip().lower() == clean.lower():
                    return False, dict(p), f"Плейлист «{clean}» уже существует."
            pl = {
                "id": f"pl_{uuid.uuid4().hex[:10]}",
                "name": clean,
                "cover_color": str(cover_color or "#8B5CF6"),
                "cover_path": str(cover_path or ""),
                "ym_kind": str(ym_kind) if ym_kind is not None else None,
                "created_at": int(time.time()),
                "tracks": [],
            }
            self._data["playlists"].append(pl)
            self._save()
            return True, dict(pl), f"Плейлист «{clean}» создан."

    def delete_playlist(self, playlist_id: str) -> Tuple[bool, Optional[Dict[str, Any]], str]:
        pid = str(playlist_id or "").strip()
        with self._lock:
            pls = self._data.get("playlists", [])
            for idx, p in enumerate(pls):
                if str(p.get("id") or "") == pid or str(p.get("name") or "") == pid:
                    removed = dict(pls.pop(idx))
                    self._save()
                    return True, removed, f"Плейлист «{removed.get('name', pid)}» удалён."
            return False, None, "Плейлист не найден."

    def add_track(self, playlist_id: str, track: Dict[str, Any]) -> Tuple[bool, str]:
        pid = str(playlist_id or "").strip()
        if not isinstance(track, dict):
            return False, "Некорректные данные трека."
        tid = str(track.get("id") or track.get("url") or track.get("title") or "").strip()
        if not tid:
            return False, "Не удалось определить трек."
        with self._lock:
            for p in self._data.get("playlists", []):
                if str(p.get("id") or "") == pid:
                    tracks = p.setdefault("tracks", [])
                    for ex in tracks:
                        ex_id = str(ex.get("id") or ex.get("url") or ex.get("title") or "").strip()
                        if ex_id == tid:
                            return False, f"Трек уже есть в «{p.get('name')}»."
                    tracks.append(dict(track))
                    self._save()
                    return True, f"Добавлено в «{p.get('name')}»."
            return False, "Плейлист не найден."

    def set_ym_kind(self, playlist_id: str, ym_kind: str) -> None:
        with self._lock:
            for p in self._data.get("playlists", []):
                if str(p.get("id") or "") == str(playlist_id):
                    p["ym_kind"] = str(ym_kind)
                    self._save()
                    return
