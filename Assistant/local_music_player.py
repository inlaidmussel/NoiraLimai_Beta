"""
Assistant/local_music_player.py - Движок локальных плейлистов NoiraMusic и обёртка совместимости.

Возможности:
- Отдельные локальные плейлисты в `Assistant/local_playlists.json` (создание, удаление, добавление файлов/папок).
- Быстрый импорт скачанных треков из `<Корень Ноиры>/downloaded_youtube/`.
- Перемешивание (Shuffle), Повтор (`off` | `all` | `one`), перемотка (position / duration), независимая громкость 0..100%.
- Bridge-сигналы для голосового и текстового управления из `backend_engine.py`.
- Обратная совместимость `LocalMusicPlayerController` поверх единого `MusicPlayerController`.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QObject

logger = logging.getLogger("LocalMusicPlayer")

ASSISTANT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = ASSISTANT_DIR.parent
LOCAL_PLAYLISTS_PATH = ASSISTANT_DIR / "local_playlists.json"
SUPPORTED_AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".opus"}


class LocalPlaylistStore:
    """Хранение и редактирование отдельных плейлистов NoiraMusic."""

    def __init__(self, store_path: Optional[Path] = None) -> None:
        self.store_path = Path(store_path) if store_path else LOCAL_PLAYLISTS_PATH
        self._lock = threading.RLock()
        self._data: Dict[str, Any] = self._load()

    def _default_data(self) -> Dict[str, Any]:
        return {
            "active_playlist": "Избранное",
            "volume": 75,
            "shuffle": False,
            "repeat_mode": "off",
            "playlists": {
                "Избранное": [],
            },
            "playlist_sources": {},
        }

    def _load(self) -> Dict[str, Any]:
        if self.store_path.exists():
            try:
                raw = json.loads(self.store_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    base = self._default_data()
                    if isinstance(raw.get("playlists"), dict) and raw["playlists"]:
                        base["playlists"] = {
                            str(k): [str(p) for p in v if str(p).strip()]
                            for k, v in raw["playlists"].items()
                            if isinstance(v, list)
                        }
                    if isinstance(raw.get("playlist_sources"), dict):
                        base["playlist_sources"] = {
                            str(k): str(v)
                            for k, v in raw["playlist_sources"].items()
                            if str(k).strip() and str(v).strip()
                        }
                    if raw.get("active_playlist") in base["playlists"]:
                        base["active_playlist"] = str(raw["active_playlist"])
                    elif base["playlists"]:
                        base["active_playlist"] = next(iter(base["playlists"].keys()))
                    base["volume"] = max(0, min(100, int(raw.get("volume", 75))))
                    base["shuffle"] = bool(raw.get("shuffle", False))
                    rm = str(raw.get("repeat_mode", "off") or "off").lower()
                    base["repeat_mode"] = rm if rm in ("off", "all", "one") else "off"
                    return base
            except Exception as exc:
                logger.warning(f"Ошибка чтения {self.store_path}: {exc}")
        data = self._default_data()
        self._save(data)
        return data

    def _save(self, data: Optional[Dict[str, Any]] = None) -> None:
        if data is not None:
            self._data = data
        try:
            self.store_path.parent.mkdir(parents=True, exist_ok=True)
            self.store_path.write_text(
                json.dumps(self._data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            logger.warning(f"Ошибка сохранения {self.store_path}: {exc}")

    def list_playlist_names(self) -> List[str]:
        with self._lock:
            return list(self._data.get("playlists", {}).keys())

    def get_active_playlist(self) -> str:
        with self._lock:
            return str(self._data.get("active_playlist") or "")

    def set_active_playlist(self, name: str) -> bool:
        clean = (name or "").strip()
        with self._lock:
            if clean in self._data["playlists"]:
                self._data["active_playlist"] = clean
                self._save()
                return True
            for k in self._data["playlists"]:
                if k.lower() == clean.lower():
                    self._data["active_playlist"] = k
                    self._save()
                    return True
            return False

    def get_tracks(self, playlist_name: Optional[str] = None) -> List[str]:
        with self._lock:
            target = playlist_name or self._data.get("active_playlist") or ""
            return list(self._data.get("playlists", {}).get(target, []))

    def create_playlist(self, name: str) -> Tuple[bool, str]:
        clean = (name or "").strip()
        if not clean:
            return False, "Введите название плейлиста."
        with self._lock:
            for existing in self._data["playlists"]:
                if existing.lower() == clean.lower():
                    self._data["active_playlist"] = existing
                    self._save()
                    return False, f"Плейлист «{existing}» уже существует."
            self._data["playlists"][clean] = []
            self._data["active_playlist"] = clean
            self._save()
            return True, f"Создан плейлист «{clean}»."

    def delete_playlist(self, name: str) -> Tuple[bool, str]:
        clean = (name or "").strip()
        with self._lock:
            if clean not in self._data["playlists"]:
                return False, f"Плейлист «{clean}» не найден."
            if len(self._data["playlists"]) <= 1:
                self._data["playlists"][clean] = []
                self._save()
                return True, f"Плейлист «{clean}» очищен (единственный плейлист нельзя удалить)."
            del self._data["playlists"][clean]
            if self._data.get("active_playlist") == clean:
                self._data["active_playlist"] = next(iter(self._data["playlists"].keys()))
            self._save()
            return True, f"Плейлист «{clean}» удалён."

    def add_files(self, playlist_name: str, paths: List[str]) -> int:
        added = 0
        with self._lock:
            if playlist_name not in self._data["playlists"]:
                self._data["playlists"][playlist_name] = []
            lst = self._data["playlists"][playlist_name]
            existing_low = {p.lower() for p in lst}
            for raw in paths:
                p = Path(raw)
                if p.is_file() and p.suffix.lower() in SUPPORTED_AUDIO_EXTS:
                    sp = str(p.resolve())
                    if sp.lower() not in existing_low:
                        lst.append(sp)
                        existing_low.add(sp.lower())
                        added += 1
            if added:
                self._save()
        return added

    def add_folder(self, playlist_name: str, folder_path: str, recursive: bool = True) -> int:
        base = Path(folder_path)
        if not base.exists() or not base.is_dir():
            return 0
        pattern = "**/*" if recursive else "*"
        files = [str(p) for p in sorted(base.glob(pattern)) if p.is_file() and p.suffix.lower() in SUPPORTED_AUDIO_EXTS]
        return self.add_files(playlist_name, files)

    def add_entries(self, playlist_name: str, entries: List[str]) -> int:
        """Добавляет произвольные записи (локальные файлы или ymstream://...) в плейлист."""
        added = 0
        with self._lock:
            if playlist_name not in self._data["playlists"]:
                self._data["playlists"][playlist_name] = []
            lst = self._data["playlists"][playlist_name]
            existing_low = {p.lower() for p in lst}
            for raw in entries:
                val = str(raw or "").strip()
                if not val:
                    continue
                if val.lower() not in existing_low:
                    lst.append(val)
                    existing_low.add(val.lower())
                    added += 1
            if added:
                self._save()
        return added

    def replace_track(self, playlist_name: str, index: int, new_entry: str) -> bool:
        """Заменяет запись по индексу (например, ymstream:// -> скачанный локальный .mp3)."""
        with self._lock:
            lst = self._data["playlists"].get(playlist_name)
            if lst is None or not (0 <= index < len(lst)):
                return False
            lst[index] = str(new_entry)
            self._save()
            return True

    def count_stream_tracks(self, playlist_name: Optional[str] = None) -> int:
        from yandex_music_importer import is_stream_entry
        tracks = self.get_tracks(playlist_name)
        return sum(1 for t in tracks if is_stream_entry(t))

    def set_playlist_source(self, playlist_name: str, source_url: str) -> None:
        with self._lock:
            sources = self._data.setdefault("playlist_sources", {})
            if source_url:
                sources[str(playlist_name)] = str(source_url)
            else:
                sources.pop(str(playlist_name), None)
            self._save()

    def get_playlist_source(self, playlist_name: Optional[str] = None) -> str:
        with self._lock:
            target = playlist_name or self._data.get("active_playlist") or ""
            return str(self._data.get("playlist_sources", {}).get(target, ""))

    def remove_track(self, playlist_name: str, index_or_path: Any) -> bool:
        with self._lock:
            lst = self._data["playlists"].get(playlist_name)
            if lst is None:
                return False
            if isinstance(index_or_path, int):
                if 0 <= index_or_path < len(lst):
                    lst.pop(index_or_path)
                    self._save()
                    return True
                return False
            needle = str(index_or_path)
            if needle in lst:
                lst.remove(needle)
                self._save()
                return True
            return False

    def get_volume(self) -> int:
        with self._lock:
            return int(self._data.get("volume", 75))

    def set_volume(self, volume: int) -> int:
        val = max(0, min(100, int(volume)))
        with self._lock:
            self._data["volume"] = val
            self._save()
        return val

    def get_shuffle(self) -> bool:
        with self._lock:
            return bool(self._data.get("shuffle", False))

    def set_shuffle(self, enabled: bool) -> bool:
        with self._lock:
            self._data["shuffle"] = bool(enabled)
            self._save()
        return bool(enabled)

    def get_repeat_mode(self) -> str:
        with self._lock:
            return str(self._data.get("repeat_mode", "off"))

    def set_repeat_mode(self, mode: str) -> str:
        norm = mode if mode in ("off", "all", "one") else "off"
        with self._lock:
            self._data["repeat_mode"] = norm
            self._save()
        return norm


from music_player_controller import MusicPlayerController


class LocalMusicPlayerController(MusicPlayerController):
    """
    Совместимый контроллер NoiraMusic поверх единого `MusicPlayerController`
    (`QMediaPlayer` + `QAudioOutput`) с поддержкой локальных плейлистов,
    Яндекс.Музыки и голосовых команд.
    """

    def __init__(
        self,
        store: Optional[LocalPlaylistStore] = None,
        ym_service: Optional[Any] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(
            store=store or LocalPlaylistStore(),
            ym_service=ym_service,
            parent=parent,
        )


global_local_player: Optional[LocalMusicPlayerController] = None


def get_global_local_player() -> LocalMusicPlayerController:
    global global_local_player
    if global_local_player is None:
        global_local_player = LocalMusicPlayerController()
    return global_local_player
