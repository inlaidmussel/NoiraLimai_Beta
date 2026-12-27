"""
contextual_memory.py - Локальная контекстная память и привычки пользователя (data/contextual_memory.json).
Хранит:
  1. Часто завершаемые процессы (killed_counts >= 2) и защищённые процессы (protected_processes).
  2. Предпочтения YouTube-загрузчика (отдельные папки для MP4 и MP3, предпочитаемое качество).
  3. Короткие пользовательские алиасы и запоминаемые факты/привычки для LLM и сценариев.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple


DEFAULT_CONTEXTUAL_MEMORY_PATH = Path(__file__).resolve().parent.parent / "data" / "contextual_memory.json"


class ContextualMemoryEngine:
    """Потокобезопасный движок локальной контекстной памяти с атомарной записью."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path else DEFAULT_CONTEXTUAL_MEMORY_PATH
        self._lock = threading.RLock()
        self._data: Dict[str, Any] = self._default_schema()
        self._load()

    @staticmethod
    def _default_schema() -> Dict[str, Any]:
        return {
            "killed_counts": {},
            "protected_processes": [],
            "youtube_prefs": {
                "mp4_dir": "",
                "mp3_dir": "",
                "preferred_quality": "1080p",
                "preferred_audio_quality": "bestaudio",
            },
            "aliases": [],
            "facts": [],
        }

    def _load(self) -> None:
        with self._lock:
            if not self.path.exists():
                self._data = self._default_schema()
                return
            try:
                raw = self.path.read_text(encoding="utf-8", errors="ignore").strip()
                parsed = json.loads(raw) if raw else {}
                if not isinstance(parsed, dict):
                    self._data = self._default_schema()
                    return
                base = self._default_schema()
                if isinstance(parsed.get("killed_counts"), dict):
                    base["killed_counts"] = {
                        str(k).lower(): int(v)
                        for k, v in parsed["killed_counts"].items()
                        if isinstance(v, (int, float))
                    }
                if isinstance(parsed.get("protected_processes"), list):
                    base["protected_processes"] = [
                        str(x).strip().lower() for x in parsed["protected_processes"] if str(x).strip()
                    ]
                if isinstance(parsed.get("youtube_prefs"), dict):
                    base["youtube_prefs"].update(parsed["youtube_prefs"])
                if isinstance(parsed.get("aliases"), list):
                    base["aliases"] = [dict(a) for a in parsed["aliases"] if isinstance(a, dict)]
                if isinstance(parsed.get("facts"), list):
                    base["facts"] = [dict(f) for f in parsed["facts"] if isinstance(f, dict)]
                self._data = base
            except Exception:
                self._data = self._default_schema()

    def _save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)

    # ------------------------------------------------------------------
    # 1. Память процессов RAM
    # ------------------------------------------------------------------

    @staticmethod
    def _norm_proc(name: str) -> str:
        return str(name or "").strip().lower()

    def record_process_kill(self, name: str) -> int:
        key = self._norm_proc(name)
        if not key:
            return 0
        with self._lock:
            counts = self._data.setdefault("killed_counts", {})
            counts[key] = int(counts.get(key, 0)) + 1
            self._save()
            return counts[key]

    def get_kill_count(self, name: str) -> int:
        key = self._norm_proc(name)
        with self._lock:
            return int(self._data.get("killed_counts", {}).get(key, 0))

    def is_protected_process(self, name: str) -> bool:
        key = self._norm_proc(name)
        with self._lock:
            return key in set(self._data.get("protected_processes", []))

    def add_protected_process(self, name: str) -> bool:
        key = self._norm_proc(name)
        if not key:
            return False
        with self._lock:
            lst = self._data.setdefault("protected_processes", [])
            if key not in lst:
                lst.append(key)
                self._save()
                return True
            return False

    def remove_protected_process(self, name: str) -> bool:
        key = self._norm_proc(name)
        with self._lock:
            lst = self._data.get("protected_processes", [])
            if key in lst:
                lst.remove(key)
                self._save()
                return True
            return False

    def list_protected_processes(self) -> List[str]:
        with self._lock:
            return list(self._data.get("protected_processes", []))

    def is_recommended_to_kill(self, name: str) -> bool:
        key = self._norm_proc(name)
        if not key:
            return False
        with self._lock:
            if key in set(self._data.get("protected_processes", [])):
                return False
            return int(self._data.get("killed_counts", {}).get(key, 0)) >= 2

    def get_recommended_processes(self) -> List[str]:
        with self._lock:
            prot = set(self._data.get("protected_processes", []))
            return [
                k for k, cnt in self._data.get("killed_counts", {}).items()
                if int(cnt) >= 2 and k not in prot
            ]

    # ------------------------------------------------------------------
    # 2. Предпочтения YouTube-загрузчика (MP4 / MP3)
    # ------------------------------------------------------------------

    def get_youtube_prefs(self) -> Dict[str, str]:
        with self._lock:
            return dict(self._data.get("youtube_prefs", {}))

    def set_youtube_pref(
        self,
        *,
        mode: str = "mp4",
        folder_path: Optional[str] = None,
        quality: Optional[str] = None,
    ) -> None:
        m = str(mode or "mp4").strip().lower()
        with self._lock:
            prefs = self._data.setdefault("youtube_prefs", {})
            if folder_path is not None and str(folder_path).strip():
                key = "mp3_dir" if m == "mp3" else "mp4_dir"
                prefs[key] = str(folder_path).strip()
            if quality is not None and str(quality).strip():
                qkey = "preferred_audio_quality" if m == "mp3" else "preferred_quality"
                prefs[qkey] = str(quality).strip()
            self._save()

    # ------------------------------------------------------------------
    # 3. Контекстные алиасы и факты
    # ------------------------------------------------------------------

    def list_aliases(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(a) for a in self._data.get("aliases", [])]

    def add_alias(self, phrase: str, action: str) -> Dict[str, Any]:
        p = str(phrase or "").strip()
        act = str(action or "").strip()
        if not p or not act:
            return {}
        with self._lock:
            aliases = self._data.setdefault("aliases", [])
            for ex in aliases:
                if str(ex.get("phrase") or "").strip().lower() == p.lower():
                    ex["action"] = act
                    ex["updated_at"] = int(time.time())
                    self._save()
                    return dict(ex)
            entry = {
                "id": f"al_{uuid.uuid4().hex[:8]}",
                "phrase": p,
                "action": act,
                "created_at": int(time.time()),
            }
            aliases.append(entry)
            self._save()
            return dict(entry)

    def remove_alias(self, alias_id_or_phrase: str) -> bool:
        target = str(alias_id_or_phrase or "").strip().lower()
        with self._lock:
            aliases = self._data.get("aliases", [])
            for i, a in enumerate(aliases):
                if str(a.get("id") or "").lower() == target or str(a.get("phrase") or "").lower() == target:
                    aliases.pop(i)
                    self._save()
                    return True
            return False

    def match_alias(self, user_text: str) -> Optional[Dict[str, Any]]:
        low = str(user_text or "").strip().lower()
        if not low:
            return None
        with self._lock:
            for a in self._data.get("aliases", []):
                ph = str(a.get("phrase") or "").strip().lower()
                if ph and (low == ph or ph in low):
                    return dict(a)
        return None

    def list_facts(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(f) for f in self._data.get("facts", [])]

    def add_fact(self, text: str) -> Dict[str, Any]:
        clean = str(text or "").strip()
        if not clean:
            return {}
        with self._lock:
            facts = self._data.setdefault("facts", [])
            for ex in facts:
                if str(ex.get("text") or "").strip().lower() == clean.lower():
                    return dict(ex)
            entry = {
                "id": f"ft_{uuid.uuid4().hex[:8]}",
                "text": clean,
                "created_at": int(time.time()),
            }
            facts.append(entry)
            self._save()
            return dict(entry)

    def remove_fact(self, fact_id: str) -> bool:
        fid = str(fact_id or "").strip()
        with self._lock:
            facts = self._data.get("facts", [])
            for i, f in enumerate(facts):
                if str(f.get("id") or "") == fid:
                    facts.pop(i)
                    self._save()
                    return True
            return False

    def try_learn_from_chat(self, user_text: str) -> Tuple[bool, str]:
        """Распознаёт команды вида «запомни: когда я говорю "X", запускай Y» или «запомни: <факт>»."""
        raw = str(user_text or "").strip()
        m = re.match(r"^(?:ноира[, ]+)?запомни[:\s]+(.+)$", raw, flags=re.IGNORECASE)
        if not m:
            return False, ""
        body = m.group(1).strip()
        if not body:
            return False, ""

        alias_m = re.match(
            r'^(?:когда\s+я\s+говорю|если\s+я\s+(?:скажу|пишу))\s+[«"\']([^»"\']+)[»"\']\s*[,—–-]*\s*(?:запускай|делай|включай|открывай)?\s*(.+)$',
            body,
            flags=re.IGNORECASE,
        )
        if alias_m:
            phrase = alias_m.group(1).strip()
            action = alias_m.group(2).strip()
            if phrase and action:
                self.add_alias(phrase, action)
                return True, f"Запомнила алиас: «{phrase}» -> «{action}»."

        self.add_fact(body)
        return True, f"Сохранила в локальную память: «{body}»."

    def build_llm_context_block(self, *, active_profile: str = "", active_track: str = "") -> str:
        with self._lock:
            lines: List[str] = []
            if active_profile:
                lines.append(f"- Активный режим ПК: {active_profile}")
            if active_track:
                lines.append(f"- Сейчас играет в NoiraMusic: {active_track}")

            prefs = self._data.get("youtube_prefs", {})
            if prefs.get("mp4_dir"):
                lines.append(f"- Папка для видео (MP4): {prefs['mp4_dir']}")
            if prefs.get("mp3_dir"):
                lines.append(f"- Папка для аудио (MP3): {prefs['mp3_dir']}")

            prot = self._data.get("protected_processes", [])
            if prot:
                lines.append(f"- Защищённые процессы (не закрывать): {', '.join(prot[:10])}")

            rec = self.get_recommended_processes()
            if rec:
                lines.append(f"- Часто закрываемые фоновые процессы: {', '.join(rec[:8])}")

            aliases = self._data.get("aliases", [])
            if aliases:
                al_str = "; ".join(f"«{a.get('phrase')}» -> {a.get('action')}" for a in aliases[:8])
                lines.append(f"- Алиасы пользователя: {al_str}")

            facts = self._data.get("facts", [])
            if facts:
                ft_str = "; ".join(str(f.get("text") or "") for f in facts[:8])
                lines.append(f"- Запомненные привычки: {ft_str}")

            if not lines:
                return ""
            return "[Локальный контекст ПК и привычки пользователя]\n" + "\n".join(lines)


_GLOBAL_MEM_LOCK = threading.Lock()
_GLOBAL_MEM_INSTANCE: Optional[ContextualMemoryEngine] = None


def get_contextual_memory() -> ContextualMemoryEngine:
    global _GLOBAL_MEM_INSTANCE
    with _GLOBAL_MEM_LOCK:
        if _GLOBAL_MEM_INSTANCE is None:
            _GLOBAL_MEM_INSTANCE = ContextualMemoryEngine()
        return _GLOBAL_MEM_INSTANCE
