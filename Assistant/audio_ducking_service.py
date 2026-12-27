"""
audio_ducking_service.py - Автоматическое приглушение музыки при речи пользователя
(голосовой ввод Ноиры) или входящем звуке Discord.exe (pycaw IAudioMeterInformation).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import QEasingCurve, QObject, QTimer, QVariantAnimation, Signal


DEFAULT_DUCKING_CFG_PATH = Path(__file__).resolve().parent.parent / "data" / "audio_ducking_config.json"


class AudioDuckingController(QObject):
    """Управляет плавным коэффициентом громкости (1.0 <-> 0.20) с debounce 800ms."""

    duck_factor_changed = Signal(float)
    duck_state_changed = Signal(bool)

    DUCK_TARGET = 0.20
    ATTACK_MS = 300
    RELEASE_MS = 450
    DEBOUNCE_MS = 800
    POLL_MS = 100
    DISCORD_PEAK_THRESHOLD = 0.03

    def __init__(self, config_path: Optional[Path] = None, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.config_path = Path(config_path) if config_path else DEFAULT_DUCKING_CFG_PATH
        self._enabled: bool = True
        self._load_config()

        self._voice_listening: bool = False
        self._discord_speaking: bool = False
        self._is_ducked: bool = False
        self._factor: float = 1.0

        self._anim = QVariantAnimation(self)
        self._anim.valueChanged.connect(self._on_anim_value)

        self._release_timer = QTimer(self)
        self._release_timer.setSingleShot(True)
        self._release_timer.setInterval(self.DEBOUNCE_MS)
        self._release_timer.timeout.connect(self._restore_volume)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(self.POLL_MS)
        self._poll_timer.timeout.connect(self._poll_discord_audio)

    def _load_config(self) -> None:
        if not self.config_path.exists():
            return
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(data, dict):
                self._enabled = bool(data.get("enabled", True))
        except Exception:
            pass

    def _save_config(self) -> None:
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.config_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps({"enabled": self._enabled}, indent=2), encoding="utf-8")
            os.replace(tmp, self.config_path)
        except Exception:
            pass

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def factor(self) -> float:
        return self._factor

    @property
    def is_ducked(self) -> bool:
        return self._is_ducked

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self._save_config()
        if not self._enabled:
            self._release_timer.stop()
            self._voice_listening = False
            self._discord_speaking = False
            self._restore_volume()

    def start_monitoring(self) -> None:
        if os.name == "nt" and not self._poll_timer.isActive():
            self._poll_timer.start()

    def stop_monitoring(self) -> None:
        self._poll_timer.stop()
        self._release_timer.stop()
        self._anim.stop()

    def set_voice_listening(self, active: bool) -> None:
        self._voice_listening = bool(active)
        self._evaluate_triggers()

    def set_discord_speaking(self, active: bool) -> None:
        self._discord_speaking = bool(active)
        self._evaluate_triggers()

    def _read_discord_peak(self) -> float:
        if os.name != "nt":
            return 0.0
        try:
            from pycaw.pycaw import AudioUtilities, IAudioMeterInformation  # type: ignore

            sessions = AudioUtilities.GetAllSessions()
            max_peak = 0.0
            for sess in sessions:
                proc = getattr(sess, "Process", None)
                if proc is None:
                    continue
                try:
                    pname = str(proc.name() or "").lower()
                except Exception:
                    continue
                if "discord" in pname:
                    try:
                        ctl = getattr(sess, "_ctl", None)
                        if ctl is not None:
                            meter = ctl.QueryInterface(IAudioMeterInformation)
                            p = float(meter.GetPeakValue() or 0.0)
                            if p > max_peak:
                                max_peak = p
                    except Exception:
                        continue
            return max_peak
        except Exception:
            return 0.0

    def _poll_discord_audio(self) -> None:
        if not self._enabled:
            return
        peak = self._read_discord_peak()
        speaking = peak >= self.DISCORD_PEAK_THRESHOLD
        if speaking != self._discord_speaking:
            self._discord_speaking = speaking
            self._evaluate_triggers()

    def _evaluate_triggers(self) -> None:
        if not self._enabled:
            return
        want_duck = self._voice_listening or self._discord_speaking
        if want_duck:
            self._release_timer.stop()
            if not self._is_ducked:
                self._duck_volume()
        else:
            if self._is_ducked and not self._release_timer.isActive():
                self._release_timer.start()

    def _duck_volume(self) -> None:
        self._is_ducked = True
        self.duck_state_changed.emit(True)
        self._anim.stop()
        self._anim.setDuration(self.ATTACK_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.setStartValue(self._factor)
        self._anim.setEndValue(self.DUCK_TARGET)
        self._anim.start()

    def _restore_volume(self) -> None:
        if not self._is_ducked and abs(self._factor - 1.0) < 0.005:
            return
        self._is_ducked = False
        self.duck_state_changed.emit(False)
        self._anim.stop()
        self._anim.setDuration(self.RELEASE_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._anim.setStartValue(self._factor)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def _on_anim_value(self, val: Any) -> None:
        self._factor = max(0.05, min(1.0, float(val)))
        self.duck_factor_changed.emit(self._factor)
