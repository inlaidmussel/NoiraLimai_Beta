"""
listening_stats.py - Локальный трекер прослушиваний Noira Wrapped (data/listening_stats.json).
Хранит события прослушивания (трек, артист, настроение, секунды) с атомарной записью.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Dict, List, Optional


DEFAULT_STATS_PATH = Path(__file__).resolve().parent.parent / "data" / "listening_stats.json"


class ListeningStatsStore:
    """Потокобезопасное хранилище статистики прослушиваний для Noira Wrapped."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path else DEFAULT_STATS_PATH
        self._lock = threading.RLock()
        self._events: List[Dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        with self._lock:
            if not self.path.exists():
                self._events = []
                return
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(raw, dict) and isinstance(raw.get("events"), list):
                    self._events = [dict(e) for e in raw["events"] if isinstance(e, dict)]
                elif isinstance(raw, list):
                    self._events = [dict(e) for e in raw if isinstance(e, dict)]
                else:
                    self._events = []
            except Exception:
                self._events = []

    def _save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps({"events": self._events[-5000:]}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp, self.path)

    def record_listen(
        self,
        *,
        track_id: str,
        title: str,
        artist: str,
        cover_url: str = "",
        mood: str = "",
        seconds: float = 0.0,
        is_new_play: bool = False,
        now_ts: Optional[float] = None,
    ) -> None:
        tid = str(track_id or title or "").strip()
        if not tid:
            return
        sec = max(0.0, float(seconds))
        ts = int(now_ts if now_ts is not None else time.time())
        with self._lock:
            # Агрегируем в последнюю запись того же трека в пределах 2 часов, чтобы файл не пух
            if self._events:
                last = self._events[-1]
                if (
                    str(last.get("track_id") or "") == tid
                    and abs(ts - int(last.get("ts") or 0)) < 7200
                ):
                    last["seconds"] = round(float(last.get("seconds") or 0.0) + sec, 1)
                    if is_new_play:
                        last["plays"] = int(last.get("plays") or 0) + 1
                    if cover_url and not last.get("cover_url"):
                        last["cover_url"] = cover_url
                    last["ts"] = ts
                    self._save()
                    return

            self._events.append(
                {
                    "track_id": tid,
                    "title": str(title or "Без названия").strip(),
                    "artist": str(artist or "Неизвестный исполнитель").strip(),
                    "cover_url": str(cover_url or "").strip(),
                    "mood": str(mood or "").strip(),
                    "seconds": round(sec, 1),
                    "plays": 1 if is_new_play or sec > 0 else 0,
                    "ts": ts,
                }
            )
            self._save()

    def get_summary(self, period: str = "7d", now_ts: Optional[float] = None) -> Dict[str, Any]:
        now = float(now_ts if now_ts is not None else time.time())
        cutoff = 0.0
        if period == "7d":
            cutoff = now - 7 * 86400
        elif period == "30d":
            cutoff = now - 30 * 86400

        with self._lock:
            filtered = [e for e in self._events if float(e.get("ts") or 0) >= cutoff]

        total_sec = 0.0
        total_plays = 0
        artists_map: Dict[str, Dict[str, Any]] = {}
        tracks_map: Dict[str, Dict[str, Any]] = {}

        for e in filtered:
            sec = float(e.get("seconds") or 0.0)
            plays = int(e.get("plays") or 0)
            total_sec += sec
            total_plays += plays

            art = str(e.get("artist") or "Неизвестный исполнитель").strip()
            a_key = art.lower()
            if a_key not in artists_map:
                artists_map[a_key] = {
                    "name": art,
                    "plays": 0,
                    "seconds": 0.0,
                    "cover_url": str(e.get("cover_url") or ""),
                }
            artists_map[a_key]["plays"] += plays
            artists_map[a_key]["seconds"] += sec
            if e.get("cover_url") and not artists_map[a_key]["cover_url"]:
                artists_map[a_key]["cover_url"] = str(e.get("cover_url"))

            tid = str(e.get("track_id") or e.get("title") or "")
            if tid not in tracks_map:
                tracks_map[tid] = {
                    "track_id": tid,
                    "title": str(e.get("title") or "Без названия"),
                    "artist": art,
                    "cover_url": str(e.get("cover_url") or ""),
                    "plays": 0,
                    "seconds": 0.0,
                }
            tracks_map[tid]["plays"] += plays
            tracks_map[tid]["seconds"] += sec
            if e.get("cover_url") and not tracks_map[tid]["cover_url"]:
                tracks_map[tid]["cover_url"] = str(e.get("cover_url"))

        sorted_artists = sorted(
            artists_map.values(),
            key=lambda x: (x["seconds"], x["plays"]),
            reverse=True,
        )
        sorted_tracks = sorted(
            tracks_map.values(),
            key=lambda x: (x["plays"], x["seconds"]),
            reverse=True,
        )

        top_artist = sorted_artists[0] if sorted_artists else None
        return {
            "period": period,
            "total_seconds": round(total_sec, 1),
            "total_minutes": int(round(total_sec / 60.0)),
            "total_plays": total_plays,
            "top_artist": top_artist,
            "top_artists": sorted_artists[:5],
            "top_tracks": sorted_tracks[:5],
        }
