"""Assistant/ui_sounds.py — Ультратихий процедурный UI-саунддизайн для NoiraLimai.

Генерирует при первом запуске 3 коротких приглушённых WAV (30–50ms, низкая громкость)
в `data/ui_sounds/` через стандартные `wave` + `math` и воспроизводит их неблокирующе
через `QSoundEffect` (если включена настройка `ui_sounds_enabled`).
"""

from __future__ import annotations

import math
import os
import struct
import wave
from pathlib import Path
from typing import Dict, Optional

from PySide6.QtCore import QCoreApplication, QUrl

_SOUNDS_DIR = Path(__file__).resolve().parent.parent / "data" / "ui_sounds"
_SAMPLE_RATE = 44100


def _write_wav(path: Path, samples: list[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(_SAMPLE_RATE)
        frames = bytearray()
        for s in samples:
            v = max(-1.0, min(1.0, float(s)))
            frames.extend(struct.pack("<h", int(v * 32767.0)))
        wf.writeframes(bytes(frames))


def _gen_sweep(duration_ms: float, f_start: float, f_end: float, amp: float, decay: float) -> list[float]:
    n = max(1, int(_SAMPLE_RATE * (duration_ms / 1000.0)))
    out: list[float] = []
    phase = 0.0
    for i in range(n):
        t = i / float(n)
        freq = f_start + (f_end - f_start) * (t ** 0.75)
        phase += math.tau * freq / _SAMPLE_RATE
        attack = min(1.0, i / max(1.0, _SAMPLE_RATE * 0.004))
        env = attack * math.exp(-decay * t)
        val = math.sin(phase) * env * amp
        out.append(val)
    return out


def ensure_ui_sounds(sounds_dir: Optional[Path] = None) -> Dict[str, Path]:
    base = Path(sounds_dir) if sounds_dir is not None else _SOUNDS_DIR
    specs = {
        "wave_switch": lambda: _gen_sweep(36.0, 880.0, 520.0, 0.16, 6.0),
        "ram_clean": lambda: _gen_sweep(48.0, 185.0, 88.0, 0.19, 5.2),
        "scenario_run": lambda: (
            _gen_sweep(22.0, 523.25, 523.25, 0.14, 4.0)
            + _gen_sweep(24.0, 659.25, 659.25, 0.14, 5.0)
        ),
    }
    paths: Dict[str, Path] = {}
    for key, builder in specs.items():
        p = base / f"{key}.wav"
        if not p.exists() or p.stat().st_size < 100:
            try:
                _write_wav(p, builder())
            except Exception:
                continue
        paths[key] = p
    return paths


class UISoundPlayer:
    """Лёгкий ленивый проигрыватель тактильных UI-звуков через QSoundEffect."""

    def __init__(self, settings_mgr=None, sounds_dir: Optional[Path] = None) -> None:
        self._settings_mgr = settings_mgr
        self._sounds_dir = Path(sounds_dir) if sounds_dir is not None else _SOUNDS_DIR
        self._effects: Dict[str, object] = {}
        self._paths: Dict[str, Path] = ensure_ui_sounds(self._sounds_dir)

    def bind_settings_manager(self, settings_mgr) -> None:
        self._settings_mgr = settings_mgr

    def is_enabled(self) -> bool:
        if self._settings_mgr is None:
            return True
        try:
            getter = getattr(self._settings_mgr, "get_ui_sounds_enabled", None)
            if callable(getter):
                return bool(getter())
            data = getattr(self._settings_mgr, "settings", None)
            if isinstance(data, dict) and "ui_sounds_enabled" in data:
                return bool(data.get("ui_sounds_enabled"))
            cfg_p = getattr(self._settings_mgr, "config_path", None)
            if cfg_p and Path(cfg_p).exists():
                import json
                raw = json.loads(Path(cfg_p).read_text(encoding="utf-8", errors="ignore"))
                if isinstance(raw, dict) and "ui_sounds_enabled" in raw:
                    return bool(raw.get("ui_sounds_enabled"))
        except Exception:
            pass
        return True

    def play(self, sound_name: str) -> bool:
        if not self.is_enabled():
            return False
        if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return False
        if QCoreApplication.instance() is None:
            return False
        p = self._paths.get(sound_name)
        if p is None or not p.exists():
            self._paths = ensure_ui_sounds(self._sounds_dir)
            p = self._paths.get(sound_name)
        if p is None or not p.exists():
            return False
        try:
            eff = self._effects.get(sound_name)
            if eff is None:
                from PySide6.QtMultimedia import QSoundEffect
                eff = QSoundEffect(QCoreApplication.instance())
                eff.setSource(QUrl.fromLocalFile(str(p)))
                eff.setVolume(0.22)
                self._effects[sound_name] = eff
            eff.stop()
            eff.play()
            return True
        except Exception:
            return False


_GLOBAL_UI_SOUND: Optional[UISoundPlayer] = None


def get_ui_sound_player(settings_mgr=None) -> UISoundPlayer:
    global _GLOBAL_UI_SOUND
    if _GLOBAL_UI_SOUND is None:
        _GLOBAL_UI_SOUND = UISoundPlayer(settings_mgr=settings_mgr)
    elif settings_mgr is not None:
        _GLOBAL_UI_SOUND.bind_settings_manager(settings_mgr)
    return _GLOBAL_UI_SOUND


def play_ui_sound(sound_name: str, settings_mgr=None) -> bool:
    return get_ui_sound_player(settings_mgr=settings_mgr).play(sound_name)
