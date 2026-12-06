"""
Assistant/local_music_player.py - Движок локального MP3-плеера Ноиры и менеджер локальных плейлистов.

Возможности v3.0:
- Отдельные локальные плейлисты в `Assistant/local_playlists.json` (создание, удаление, добавление файлов/папок).
- Быстрый импорт скачанных треков из `<Корень Ноиры>/downloaded_youtube/`.
- Перемешивание (Shuffle), Повтор (`off` | `all` | `one`), перемотка (position / duration), независимая громкость 0..100%.
- Bridge-сигналы для голосового и текстового управления из `backend_engine.py`.
"""

from __future__ import annotations

import json
import logging
import random
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, QUrl, Signal

logger = logging.getLogger("LocalMusicPlayer")

ASSISTANT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = ASSISTANT_DIR.parent
LOCAL_PLAYLISTS_PATH = ASSISTANT_DIR / "local_playlists.json"
SUPPORTED_AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".opus"}


class LocalPlaylistStore:
    """Хранение и редактирование отдельных плейлистов локального MP3-плеера."""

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


class LocalMusicPlayerController(QObject):
    """
    Контроллер встроенного MP3-плеера на базе QtMultimedia (`QMediaPlayer` + `QAudioOutput`)
    с поддержкой голосовых команд и UI-синхронизации.
    """

    state_changed = Signal()
    track_changed = Signal(str, int, int)       # (title, index, total)
    position_changed = Signal(int, int)         # (position_ms, duration_ms)
    voice_command_received = Signal(str, object)

    def __init__(self, store: Optional[LocalPlaylistStore] = None, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.store = store or LocalPlaylistStore()
        self._current_index: int = -1
        self._duration_ms: int = 0
        self._position_ms: int = 0
        self._is_playing: bool = False
        self._player = None
        self._audio_output = None
        self._init_qt_audio()

    def _init_qt_audio(self) -> None:
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

            self._player = QMediaPlayer(self)
            self._audio_output = QAudioOutput(self)
            self._player.setAudioOutput(self._audio_output)
            self._audio_output.setVolume(self.store.get_volume() / 100.0)
            self._player.positionChanged.connect(self._on_qt_position)
            self._player.durationChanged.connect(self._on_qt_duration)
            self._player.playbackStateChanged.connect(self._on_qt_state)
            self._player.mediaStatusChanged.connect(self._on_qt_media_status)
        except Exception as exc:
            logger.warning(f"QtMultimedia недоступен (headless режим плеера): {exc}")
            self._player = None
            self._audio_output = None

    def _on_qt_position(self, pos: int) -> None:
        self._position_ms = int(pos)
        self.position_changed.emit(self._position_ms, self._duration_ms)

    def _on_qt_duration(self, dur: int) -> None:
        self._duration_ms = max(0, int(dur))
        self.position_changed.emit(self._position_ms, self._duration_ms)

    def _on_qt_state(self, state: Any) -> None:
        try:
            from PySide6.QtMultimedia import QMediaPlayer
            self._is_playing = (state == QMediaPlayer.PlaybackState.PlayingState)
        except Exception:
            self._is_playing = False
        self.state_changed.emit()

    def _on_qt_media_status(self, status: Any) -> None:
        try:
            from PySide6.QtMultimedia import QMediaPlayer
            if status == QMediaPlayer.MediaStatus.EndOfMedia:
                self.next_track(auto_advance=True)
        except Exception:
            pass

    def current_tracks(self) -> List[str]:
        return self.store.get_tracks()

    def current_track_path(self) -> str:
        tracks = self.current_tracks()
        if 0 <= self._current_index < len(tracks):
            return tracks[self._current_index]
        return ""

    def current_track_title(self) -> str:
        p = self.current_track_path()
        return Path(p).stem if p else "Трек не выбран"

    def play_index(self, idx: int) -> Tuple[bool, str]:
        tracks = self.current_tracks()
        if not tracks:
            return False, "Текущий плейлист пуст."
        safe_idx = max(0, min(idx, len(tracks) - 1))
        track_path = Path(tracks[safe_idx])
        if not track_path.exists():
            return False, f"Файл не найден: {track_path.name}"
        self._current_index = safe_idx
        if self._player is not None:
            self._player.setSource(QUrl.fromLocalFile(str(track_path)))
            self._player.play()
        self._is_playing = True
        self.track_changed.emit(track_path.stem, safe_idx, len(tracks))
        self.state_changed.emit()
        return True, f"Воспроизвожу: {track_path.stem}"

    def toggle_play_pause(self) -> Tuple[bool, str]:
        tracks = self.current_tracks()
        if not tracks:
            return False, "Добавьте MP3-треки в плейлист, чтобы начать воспроизведение."
        if self._current_index < 0 or self._current_index >= len(tracks):
            return self.play_index(0)
        if self._is_playing:
            if self._player is not None:
                self._player.pause()
            self._is_playing = False
            self.state_changed.emit()
            return True, f"Пауза: {self.current_track_title()}"
        if self._player is not None:
            if not self._player.source().isValid():
                return self.play_index(self._current_index)
            self._player.play()
        self._is_playing = True
        self.state_changed.emit()
        return True, f"Играет: {self.current_track_title()}"

    def pause(self) -> Tuple[bool, str]:
        if self._player is not None:
            self._player.pause()
        self._is_playing = False
        self.state_changed.emit()
        return True, "MP3-плеер поставлен на паузу."

    def resume(self) -> Tuple[bool, str]:
        if self._current_index < 0:
            return self.play_index(0)
        if self._player is not None:
            self._player.play()
        self._is_playing = True
        self.state_changed.emit()
        return True, f"Продолжаю: {self.current_track_title()}"

    def next_track(self, auto_advance: bool = False) -> Tuple[bool, str]:
        tracks = self.current_tracks()
        if not tracks:
            return False, "Плейлист пуст."
        repeat = self.store.get_repeat_mode()
        if auto_advance and repeat == "one" and 0 <= self._current_index < len(tracks):
            return self.play_index(self._current_index)
        if self.store.get_shuffle() and len(tracks) > 1:
            choices = [i for i in range(len(tracks)) if i != self._current_index]
            return self.play_index(random.choice(choices))
        nxt = self._current_index + 1
        if nxt >= len(tracks):
            if auto_advance and repeat == "off":
                self.pause()
                return True, "Плейлист завершён."
            nxt = 0
        return self.play_index(nxt)

    def prev_track(self) -> Tuple[bool, str]:
        tracks = self.current_tracks()
        if not tracks:
            return False, "Плейлист пуст."
        if self._position_ms > 4000 and self._player is not None:
            self._player.setPosition(0)
            return True, f"Сначала: {self.current_track_title()}"
        prv = (self._current_index - 1) % len(tracks)
        return self.play_index(prv)

    def seek_ms(self, pos_ms: int) -> None:
        if self._player is not None:
            self._player.setPosition(max(0, int(pos_ms)))

    def set_volume(self, volume: int) -> int:
        val = self.store.set_volume(volume)
        if self._audio_output is not None:
            self._audio_output.setVolume(val / 100.0)
        self.state_changed.emit()
        return val

    def handle_remote_command(self, action: str, value: Any = None) -> Tuple[bool, str]:
        act = (action or "").lower().strip()
        if act in ("play", "start"):
            if value:
                self.store.set_active_playlist(str(value))
                ok, msg = self.play_index(0)
            else:
                ok, msg = self.resume()
            self.voice_command_received.emit(act, value)
            return ok, msg
        if act == "pause":
            ok, msg = self.pause()
            self.voice_command_received.emit(act, value)
            return ok, msg
        if act in ("next", "skip"):
            ok, msg = self.next_track()
            self.voice_command_received.emit(act, value)
            return ok, msg
        if act in ("prev", "previous"):
            ok, msg = self.prev_track()
            self.voice_command_received.emit(act, value)
            return ok, msg
        if act == "volume":
            val = self.set_volume(int(value))
            self.voice_command_received.emit(act, val)
            return True, f"Громкость MP3-плеера установлена на {val}%."
        return False, "Неизвестная команда MP3-плеера."


global_local_player: Optional[LocalMusicPlayerController] = None


def get_global_local_player() -> LocalMusicPlayerController:
    global global_local_player
    if global_local_player is None:
        global_local_player = LocalMusicPlayerController()
    return global_local_player
