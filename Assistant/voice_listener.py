"""
voice_listener.py - Единый модуль фонового голосового режима (Hands-Free) для NoiraLimai.
Реализует конечный автомат (State Machine):
1. IDLE: чтение аудиопотока 16 kHz / 16-bit PCM (80 мс / 1280 сэмплов) + openWakeWord.
2. LISTENING: детекция начала и конца речи через Silero VAD (512 сэмплов / 32 мс) с pre-roll ~300 мс.
3. PROCESSING / SPEAKING: пауза прослушивания wake word на время обработки ИИ и озвучки ответа TTS.
"""

from __future__ import annotations

import collections
import gc
import io
import logging
import sys
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from PySide6.QtCore import QThread, Signal

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

try:
    from shared.system_event_hub import emit_error, emit_event
except Exception:
    def emit_event(*args, **kwargs):
        return None

    def emit_error(*args, **kwargs):
        return None

from shared.wake_phrase import NOIRA_MODEL_ID, is_noira_wake_model

logger = logging.getLogger("VoiceListener")

_TORCH_IMPORT_ATTEMPTED: bool = False
_TORCH_MODULE: Any = None
_TORCH_IMPORT_ERROR: str = ""
_TORCH_IMPORT_LOCK = threading.Lock()


def _safe_import_torch() -> Tuple[Any, str]:
    """Импортирует torch не более одного раза за жизнь процесса, предотвращая повторный сбой инициализации."""
    global _TORCH_IMPORT_ATTEMPTED, _TORCH_MODULE, _TORCH_IMPORT_ERROR
    if _TORCH_IMPORT_ATTEMPTED:
        return _TORCH_MODULE, _TORCH_IMPORT_ERROR

    with _TORCH_IMPORT_LOCK:
        if _TORCH_IMPORT_ATTEMPTED:
            return _TORCH_MODULE, _TORCH_IMPORT_ERROR
        _TORCH_IMPORT_ATTEMPTED = True
        gc_was_enabled = gc.isenabled()
        if gc_was_enabled:
            gc.disable()
        try:
            import torch

            _TORCH_MODULE = torch
            _TORCH_IMPORT_ERROR = ""
        except Exception as exc:
            _TORCH_MODULE = None
            err_str = str(exc)
            low = err_str.lower()
            if any(tok in low for tok in ("dll", "winerror", "c10", "libiomp", "once per process")):
                _TORCH_IMPORT_ERROR = (
                    f"{err_str} (проверьте наличие Visual C++ Redistributable x64 и запустите NoiraLimai_Setup.exe)"
                )
            else:
                _TORCH_IMPORT_ERROR = err_str
        finally:
            if gc_was_enabled:
                gc.enable()
    return _TORCH_MODULE, _TORCH_IMPORT_ERROR

SAMPLE_RATE = 16000
WAKE_CHUNK_SAMPLES = 1280   # 80 мс при 16 kHz
VAD_CHUNK_SAMPLES = 512     # 32 мс при 16 kHz (требование Silero VAD 16kHz)

STATE_IDLE = "idle"
STATE_LISTENING = "listening"
STATE_PROCESSING = "processing"
STATE_SPEAKING = "speaking"
STATE_PAUSED = "paused"
STATE_ERROR = "error"

BUILTIN_WAKE_MODELS = [
    NOIRA_MODEL_ID,
    "hey_jarvis",
    "alexa",
    "hey_mycroft",
    "hey_rhasspy",
]


@dataclass
class VoiceListenerConfig:
    """Параметры детектора Wake Word и VAD."""

    wake_word_model: str = NOIRA_MODEL_ID
    wake_word_threshold: float = 0.5
    vad_threshold: float = 0.5
    speech_start_timeout_sec: float = 6.0
    silence_timeout_sec: float = 1.2
    max_record_sec: float = 20.0
    pre_roll_ms: int = 300
    input_device_index: Optional[int] = None


def int16_to_wav_bytes(pcm_int16: bytes, sample_rate: int = SAMPLE_RATE) -> bytes:
    """Упаковывает сырой моно 16-bit PCM в стандартный WAV-буфер."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_int16)
    return buf.getvalue()


def list_input_devices() -> List[Dict[str, Any]]:
    """
    Возвращает список доступных устройств записи (микрофонов) без дублей.
    Безопасно возвращает [] при отсутствии sounddevice или ошибке PortAudio.
    """
    try:
        import sounddevice as sd
    except Exception:
        return []

    try:
        devices = sd.query_devices()
        hostapis = sd.query_hostapis()
        default_in = None
        default_in_name = ""
        raw_def = sd.default.device
        try:
            if raw_def is not None:
                cand_raw = raw_def if isinstance(raw_def, (int, float)) else raw_def[0]
                if cand_raw is not None:
                    cand_def = int(cand_raw)
                    if 0 <= cand_def < len(devices):
                        default_in = cand_def
                        default_in_name = str(devices[cand_def].get("name", "")).strip().lower()
        except Exception:
            default_in = None
    except Exception as exc:
        logger.warning(f"Ошибка опроса аудиоустройств: {exc}")
        return []

    def _host_name_for(dev_obj: Any) -> str:
        h_idx = int(dev_obj.get("hostapi", 0) or 0)
        if 0 <= h_idx < len(hostapis):
            return str(hostapis[h_idx].get("name", "")).strip()
        return ""

    # WDM-KS часто отображает отключённые/виртуальные линии и обрывает stream.active через ~0.7с;
    # скрываем WDM-KS, если в системе доступны обычные драйверы WASAPI/MME/DirectSound.
    has_usermode_api = any(
        int(d.get("max_input_channels", 0) or 0) > 0 and _host_name_for(d).lower() != "windows wdm-ks"
        for d in devices
    )

    seen_names: Dict[str, Dict[str, Any]] = {}
    api_priority = {"windows wasapi": 3, "mme": 2, "windows directsound": 1}
    generic_mapper_prefixes = ("microsoft sound mapper", "первичный драйвер записи")

    for idx, dev in enumerate(devices):
        max_in = int(dev.get("max_input_channels", 0) or 0)
        if max_in <= 0:
            continue
        raw_name = str(dev.get("name", f"Microphone {idx}")).strip()
        host_name = _host_name_for(dev)
        if has_usermode_api and host_name.lower() == "windows wdm-ks":
            continue

        lower_name = raw_name.lower()
        is_generic_mapper = lower_name.startswith(generic_mapper_prefixes)
        is_default_match = (idx == default_in) or (
            bool(default_in_name) and not is_generic_mapper and lower_name == default_in_name
        )

        prio = api_priority.get(host_name.lower(), 0)
        if is_default_match:
            prio += 10
        if is_generic_mapper:
            prio -= 5

        item = {
            "index": idx,
            "name": raw_name,
            "hostapi": host_name,
            "channels": max_in,
            "default_samplerate": int(float(dev.get("default_samplerate", SAMPLE_RATE) or SAMPLE_RATE)),
            "is_default": is_default_match,
            "_prio": prio,
        }

        prev = seen_names.get(lower_name)
        if prev is None or prio > prev["_prio"]:
            seen_names[lower_name] = item

    result = sorted(seen_names.values(), key=lambda d: (not d["is_default"], -d["_prio"], d["index"]))
    for it in result:
        it.pop("_prio", None)
    return result


def get_voice_capabilities(check_devices: bool = True) -> Dict[str, Any]:
    """Проверяет доступность библиотек и микрофонов для голосового режима (без тяжёлого импорта на GUI-потоке)."""
    import importlib.util

    caps: Dict[str, Any] = {
        "sounddevice": False,
        "numpy": False,
        "silero_vad": False,
        "openwakeword": False,
        "microphone_count": 0,
        "missing": [],
    }

    for mod_name in ("sounddevice", "numpy", "silero_vad", "openwakeword"):
        try:
            if mod_name in sys.modules:
                caps[mod_name] = True
                continue
            spec = importlib.util.find_spec(mod_name)
            if spec is None:
                caps["missing"].append((mod_name, "module not found"))
                continue
            if mod_name == "silero_vad":
                if _TORCH_IMPORT_ERROR:
                    caps["missing"].append((mod_name, _TORCH_IMPORT_ERROR))
                    continue
                if "torch" not in sys.modules and importlib.util.find_spec("torch") is None:
                    caps["missing"].append((mod_name, "torch not found"))
                    continue
            caps[mod_name] = True
        except Exception as exc:
            caps["missing"].append((mod_name, str(exc)))

    if check_devices and caps["sounddevice"]:
        mics = list_input_devices()
        caps["microphone_count"] = len(mics)
    return caps


def play_activation_chime() -> None:
    """Короткий неблокирующий звуковой сигнал активации при срабатывании Wake Word."""

    def _beep():
        try:
            import winsound

            winsound.Beep(880, 70)
            winsound.Beep(1175, 90)
        except Exception:
            pass

    threading.Thread(target=_beep, daemon=True, name="WakeChime").start()


class VoiceListener(QThread):
    """
    Поток захвата микрофона и конечного автомата голосового режима:
    IDLE (openWakeWord) -> LISTENING (Silero VAD) -> PROCESSING -> SPEAKING -> IDLE.
    """

    state_changed = Signal(str)
    wake_word_detected = Signal(str)
    speech_captured = Signal(bytes)
    wake_utterance_captured = Signal(bytes)
    error_occurred = Signal(str)
    audio_level = Signal(float)

    def __init__(
        self,
        wake_word_model: str = NOIRA_MODEL_ID,
        wake_word_threshold: float = 0.5,
        vad_threshold: float = 0.5,
        speech_start_timeout_sec: float = 6.0,
        silence_timeout_sec: float = 1.2,
        max_record_sec: float = 20.0,
        pre_roll_ms: int = 300,
        input_device_index: Optional[int] = None,
        *,
        wake_model_factory: Optional[Callable[[str], Any]] = None,
        vad_model_factory: Optional[Callable[[], Any]] = None,
        stream_factory: Optional[Callable[..., Any]] = None,
        chime_fn: Optional[Callable[[], None]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._lock = threading.RLock()
        self.wake_word_model = (wake_word_model or NOIRA_MODEL_ID).strip()
        self.wake_word_threshold = max(0.1, min(0.95, float(wake_word_threshold)))
        self.vad_threshold = max(0.1, min(0.95, float(vad_threshold)))
        self.speech_start_timeout_sec = max(1.0, float(speech_start_timeout_sec))
        self.silence_timeout_sec = max(0.3, float(silence_timeout_sec))
        self.max_record_sec = max(3.0, float(max_record_sec))
        self.pre_roll_ms = max(0, int(pre_roll_ms))
        self.input_device_index = input_device_index

        self._wake_model_factory = wake_model_factory
        self._vad_model_factory = vad_model_factory
        self._stream_factory = stream_factory
        self._chime_fn = chime_fn if chime_fn is not None else play_activation_chime

        self._state: str = STATE_PAUSED
        self._running = False
        self._stop_event = threading.Event()
        self._audio_queue: Deque[bytes] = collections.deque(maxlen=256)
        self._queue_cond = threading.Condition()

        # Внутренние буферы конечного автомата
        pre_roll_chunks = max(1, round(self.pre_roll_ms / 80.0))
        self._pre_roll: Deque[Any] = collections.deque(maxlen=pre_roll_chunks)
        self._recorded_chunks: List[Any] = []
        self._vad_tail: Optional[Any] = None
        self._speech_started: bool = False
        self._listen_vad_hits: int = 0
        self._listen_suppress_sec: float = 0.0
        self._listening_started_at: float = 0.0
        self._speech_started_at: float = 0.0
        self._last_speech_at: Optional[float] = None
        self._wake_available: bool = False
        self._noira_vad_wake_mode: bool = False

        # Буферы для локального режима ожидания фразы «Ноира, ...» по Silero VAD
        self._ambient_vad_tail: Optional[Any] = None
        self._ambient_speech_active: bool = False
        self._ambient_vad_hits: int = 0
        self._ambient_chunks: List[Any] = []
        self._ambient_started_at: float = 0.0
        self._ambient_last_speech_at: float = 0.0

        self._wake_model: Any = None
        self._vad_model: Any = None
        self._np: Any = None
        self._torch: Any = None

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    def _set_state(self, new_state: str) -> None:
        with self._lock:
            if self._state == new_state:
                return
            self._state = new_state
        self.state_changed.emit(new_state)

    def update_config(
        self,
        *,
        wake_word_model: Optional[str] = None,
        wake_word_threshold: Optional[float] = None,
        vad_threshold: Optional[float] = None,
        silence_timeout_sec: Optional[float] = None,
        input_device_index: Optional[int] = ...,
    ) -> bool:
        """Обновляет параметры в реальном времени; возвращает True, если требуется переоткрыть поток/модель."""
        need_restart = False
        with self._lock:
            if wake_word_model is not None and wake_word_model.strip() != self.wake_word_model:
                self.wake_word_model = wake_word_model.strip() or "hey_jarvis"
                need_restart = True
            if wake_word_threshold is not None:
                self.wake_word_threshold = max(0.1, min(0.95, float(wake_word_threshold)))
            if vad_threshold is not None:
                self.vad_threshold = max(0.1, min(0.95, float(vad_threshold)))
            if silence_timeout_sec is not None:
                self.silence_timeout_sec = max(0.3, float(silence_timeout_sec))
            if input_device_index is not ... and input_device_index != self.input_device_index:
                self.input_device_index = input_device_index
                need_restart = True
        return need_restart

    def set_speaking(self) -> None:
        """Переводит автомат в SPEAKING на время озвучки ответа TTS."""
        with self._lock:
            self._clear_listen_buffers()
        self._set_state(STATE_SPEAKING)

    def pause_listening(self) -> None:
        """Ставит распознавание wake word на паузу (например, во время обработки запроса)."""
        with self._lock:
            self._clear_listen_buffers()
        self._set_state(STATE_PAUSED)

    def resume_listening(self) -> None:
        """Возвращает автомат в IDLE (или в PAUSED, если Wake Word недоступен без openwakeword)."""
        with self._lock:
            self._clear_listen_buffers()
            self._drain_audio_queue()
            self._reset_models_state()
            target_state = STATE_IDLE if self._wake_available else STATE_PAUSED
        self._set_state(target_state)

    def trigger_manual_listening(self) -> None:
        """Ручная активация фазы LISTENING (Push-to-Talk или при отсутствии openwakeword)."""
        now = time.monotonic()
        with self._lock:
            if self._vad_model is None:
                self.error_occurred.emit("VAD-модель ещё не загружена или недоступна.")
                return
            self._enter_listening_locked(now, label="manual_ptt", play_chime=True)

    def activate_listening_preserve_speech(self, play_chime: bool = True) -> None:
        """
        Переход в LISTENING после подтверждения «Ноира».
        Если пользователь уже начал говорить команду во время фонового STT «Ноира»,
        переносит накопленный фрагмент в LISTENING без потери начала слова и без глушения VAD сигналом.
        """
        now = time.monotonic()
        with self._lock:
            if self._vad_model is None:
                self.error_occurred.emit("VAD-модель ещё не загружена или недоступна.")
                return
            if self._ambient_speech_active and self._ambient_vad_hits >= 2 and self._ambient_chunks:
                ambient_chunks = list(self._ambient_chunks)
                ambient_started = self._ambient_started_at or now
                ambient_last = self._ambient_last_speech_at or now
                ambient_hits = int(self._ambient_vad_hits)
                ambient_tail = self._ambient_vad_tail
                self._clear_ambient_buffers()
                self._pre_roll.clear()
                self._recorded_chunks = ambient_chunks
                self._vad_tail = ambient_tail
                self._listen_vad_hits = ambient_hits
                self._listen_suppress_sec = 0.0
                self._speech_started = True
                self._listening_started_at = ambient_started
                self._speech_started_at = ambient_started
                self._last_speech_at = ambient_last
                self._state = STATE_LISTENING
                emit_event(
                    "noira",
                    "SUCCESS",
                    "VoiceListener",
                    "Активация голосового ввода (noira_ru, с сохранением начатой команды)",
                )
                self.wake_word_detected.emit("noira_ru")
                self.state_changed.emit(STATE_LISTENING)
                return

            self._enter_listening_locked(now, label="noira_ru", play_chime=play_chime)

    def stop_listener(self, timeout_ms: int = 2500) -> None:
        """Корректно останавливает аудиопоток и фоновый QThread."""
        self._running = False
        self._stop_event.set()
        with self._queue_cond:
            self._queue_cond.notify_all()
        if self.isRunning():
            self.wait(timeout_ms)

    def _clear_listen_buffers(self) -> None:
        self._recorded_chunks.clear()
        self._vad_tail = None
        self._speech_started = False
        self._listen_vad_hits = 0
        self._listen_suppress_sec = 0.0
        self._listening_started_at = 0.0
        self._speech_started_at = 0.0
        self._last_speech_at = None
        self._pre_roll.clear()
        self._clear_ambient_buffers()

    def _clear_ambient_buffers(self) -> None:
        self._ambient_vad_tail = None
        self._ambient_speech_active = False
        self._ambient_vad_hits = 0
        self._ambient_chunks.clear()
        self._ambient_started_at = 0.0
        self._ambient_last_speech_at = 0.0

    def _drain_audio_queue(self) -> None:
        with self._queue_cond:
            self._audio_queue.clear()

    def _reset_models_state(self) -> None:
        if self._wake_model is not None and hasattr(self._wake_model, "reset"):
            try:
                self._wake_model.reset()
            except Exception:
                pass
        if self._vad_model is not None and hasattr(self._vad_model, "reset_states"):
            try:
                self._vad_model.reset_states()
            except Exception:
                pass

    def _enter_listening_locked(self, now: float, label: str, play_chime: bool = True) -> None:
        """Переход в LISTENING с сохранением pre-roll буфера (вызывать под _lock)."""
        pre_chunks = list(self._pre_roll)
        self._clear_ambient_buffers()
        self._pre_roll.clear()
        self._recorded_chunks = list(pre_chunks)
        self._vad_tail = None
        self._speech_started = False
        self._listen_vad_hits = 0
        self._listening_started_at = now
        self._speech_started_at = 0.0
        self._last_speech_at = None

        if self._wake_model is not None and hasattr(self._wake_model, "reset"):
            try:
                self._wake_model.reset()
            except Exception:
                pass
        if self._vad_model is not None and hasattr(self._vad_model, "reset_states"):
            try:
                self._vad_model.reset_states()
            except Exception:
                pass

        self._drain_audio_queue()
        should_chime = bool(play_chime and self._chime_fn is not None)
        # Гасим эхо короткого бипа динамиков в течение ~280 мс, чтобы VAD не схватил сигнал за речь
        self._listen_suppress_sec = 0.28 if should_chime else 0.0
        self._state = STATE_LISTENING
        if should_chime:
            try:
                self._chime_fn()
            except Exception:
                pass

        emit_event("noira", "SUCCESS", "VoiceListener", f"Активация голосового ввода ({label})")
        self.wake_word_detected.emit(label)
        self.state_changed.emit(STATE_LISTENING)

    def _load_models(self) -> Tuple[bool, str]:
        """Загружает numpy, Silero VAD и (если доступен) openWakeWord. Никогда не падает необработанно."""
        try:
            import numpy as np

            self._np = np
        except ImportError as exc:
            return False, f"Отсутствует пакет numpy: {exc}"

        if self._vad_model_factory is not None:
            try:
                self._vad_model = self._vad_model_factory()
            except Exception as exc:
                return False, f"Не удалось загрузить модель Silero VAD: {exc}"
        else:
            torch_mod, torch_err = _safe_import_torch()
            self._torch = torch_mod
            if torch_mod is None:
                return False, f"Не удалось инициализировать PyTorch для Silero VAD: {torch_err or 'модуль не установлен'}"
            try:
                import warnings
                import silero_vad

                with warnings.catch_warnings():
                    warnings.filterwarnings(
                        "ignore",
                        message=".*torch\\.jit\\.load.*is not supported.*",
                        category=FutureWarning,
                    )
                    self._vad_model = silero_vad.load_silero_vad(onnx=False)
                if self._torch is not None and hasattr(self._vad_model, "eval"):
                    self._vad_model.eval()
            except Exception as exc:
                return False, f"Не удалось загрузить модель Silero VAD: {exc}"

        # 2. Встроенный русский режим «Ноира» (Silero VAD ambient wake + STT) или openWakeWord
        if is_noira_wake_model(self.wake_word_model) and self._wake_model_factory is None:
            self._wake_model = None
            self._noira_vad_wake_mode = True
            self._wake_available = True
            return True, ""

        self._noira_vad_wake_mode = False
        try:
            if self._wake_model_factory is not None:
                self._wake_model = self._wake_model_factory(self.wake_word_model)
                self._wake_available = self._wake_model is not None
            else:
                from openwakeword.model import Model as OWWModel
                from openwakeword import utils as oww_utils

                model_spec = self.wake_word_model or NOIRA_MODEL_ID
                model_path = Path(model_spec)
                if not model_path.exists():
                    try:
                        oww_utils.download_models(model_names=[model_spec])
                    except Exception as dl_err:
                        logger.debug(f"Предзагрузка openwakeword пропущена: {dl_err}")
                self._wake_model = OWWModel(wakeword_models=[model_spec])
                self._wake_available = True
        except ImportError as exc:
            self._wake_model = None
            self._wake_available = False
            msg = (
                "openWakeWord недоступен в текущем окружении (требуется onnxruntime / Python 3.11–3.14). "
                "Доступна активация по кнопке микрофона (VAD)."
            )
            logger.warning(f"{msg} ({exc})")
            emit_event("noira", "WARNING", "VoiceListener", msg)
            self.error_occurred.emit(msg)
        except Exception as exc:
            self._wake_model = None
            self._wake_available = False
            msg = f"Не удалось инициализировать Wake Word «{self.wake_word_model}»: {exc}"
            logger.warning(msg)
            emit_error("noira", "VoiceListener", msg)
            self.error_occurred.emit(msg)

        return True, ""

    def _predict_wake_word(self, frame_int16: Any) -> Tuple[Optional[str], float]:
        """Возвращает (название_сработавшей_модели, max_score) для кадра 1280 сэмплов."""
        if self._wake_model is None:
            return None, 0.0
        preds = self._wake_model.predict(frame_int16)
        if not isinstance(preds, dict) or not preds:
            return None, 0.0

        target_stem = Path(self.wake_word_model).stem.lower()
        best_name: Optional[str] = None
        best_score = 0.0
        for name, score in preds.items():
            try:
                val = float(score)
            except (TypeError, ValueError):
                continue
            if target_stem and target_stem in str(name).lower():
                if val > best_score:
                    best_score = val
                    best_name = str(name)
            elif val > best_score and best_name is None:
                best_score = val
                best_name = str(name)

        if best_name is None:
            best_name, best_score = max(((str(k), float(v)) for k, v in preds.items()), key=lambda kv: kv[1])
        return best_name, best_score

    def _eval_vad_probability(self, window_int16: Any) -> float:
        """Вычисляет вероятность речи для окна 512 сэмплов (16 kHz)."""
        if self._vad_model is None or self._np is None:
            return 0.0
        np = self._np
        samples_f32 = window_int16.astype(np.float32) / 32768.0
        if self._torch is not None:
            try:
                with self._torch.no_grad():
                    tensor = self._torch.from_numpy(samples_f32)
                    res = self._vad_model(tensor, SAMPLE_RATE)
                    if hasattr(res, "detach"):
                        return float(res.detach().item())
                    return float(res)
            except TypeError:
                pass
        return float(self._vad_model(samples_f32, SAMPLE_RATE))

    def _count_vad_speech_hits(self, arr: Any, tail_buf: Optional[Any]) -> Tuple[int, Optional[Any]]:
        """Прогоняет чанк через Silero VAD окнами по 512 сэмплов и возвращает (число_речевых_окон, хвост)."""
        np = self._np
        vad_buf = arr if tail_buf is None else np.concatenate((tail_buf, arr))
        pos = 0
        hits = 0
        while pos + VAD_CHUNK_SAMPLES <= vad_buf.size:
            win = vad_buf[pos : pos + VAD_CHUNK_SAMPLES]
            pos += VAD_CHUNK_SAMPLES
            try:
                prob = self._eval_vad_probability(win)
            except Exception as exc:
                logger.warning(f"Ошибка Silero VAD: {exc}")
                prob = 0.0
            if prob >= self.vad_threshold:
                hits += 1
        new_tail = vad_buf[pos:] if pos < vad_buf.size else None
        return hits, new_tail

    def _process_idle_noira_vad(self, arr: Any, cur_time: float) -> None:
        """Локальный режим ожидания обращения «Ноира, ...» через Silero VAD."""
        np = self._np
        hits, self._ambient_vad_tail = self._count_vad_speech_hits(arr, self._ambient_vad_tail)

        if not self._ambient_speech_active:
            self._pre_roll.append(arr)
            if hits <= 0:
                return
            self._ambient_speech_active = True
            self._ambient_vad_hits = hits
            self._ambient_started_at = cur_time
            self._ambient_last_speech_at = cur_time
            self._ambient_chunks = list(self._pre_roll)
            self._pre_roll.clear()
            return

        self._ambient_chunks.append(arr)
        if hits > 0:
            self._ambient_vad_hits += hits
            self._ambient_last_speech_at = cur_time

        silence_elapsed = cur_time - self._ambient_last_speech_at
        utterance_duration = cur_time - self._ambient_started_at

        # Короткий одиночный клик (< 2 речевых окон за ~0.45 с) отбрасываем без запуска STT
        if self._ambient_vad_hits < 2:
            if silence_elapsed >= 0.45 or utterance_duration >= 1.2:
                self._clear_ambient_buffers()
                if self._vad_model is not None and hasattr(self._vad_model, "reset_states"):
                    try:
                        self._vad_model.reset_states()
                    except Exception:
                        pass
            return

        ambient_pause = min(self.silence_timeout_sec, 1.0)
        if silence_elapsed >= ambient_pause or utterance_duration >= min(self.max_record_sec, 12.0):
            merged = np.concatenate(self._ambient_chunks) if self._ambient_chunks else arr
            wav_bytes = int16_to_wav_bytes(merged.tobytes(), sample_rate=SAMPLE_RATE)
            self._clear_ambient_buffers()
            self._pre_roll.clear()
            self._reset_models_state()
            # Остаёмся в IDLE, не сбрасывая поток в STATE_PROCESSING, чтобы не терять
            # последующие слова пользователя во время фоновой проверки «Ноира» в STT.
            self.wake_utterance_captured.emit(wav_bytes)

    def process_audio_chunk(self, chunk_int16: Any, now: Optional[float] = None) -> None:
        """
        Обрабатывает один аудиочанк (16 kHz, int16 mono, обычно 1280 сэмплов = 80 мс)
        через конечный автомат VoiceListener. Вынесено для детерминированного тестирования.
        """
        if self._np is None:
            import numpy as np

            self._np = np
        np = self._np
        arr = np.asarray(chunk_int16, dtype=np.int16).reshape(-1)
        if arr.size == 0:
            return

        cur_time = time.monotonic() if now is None else float(now)

        # Публикуем RMS уровень громкости (0.0..1.0) для UI индикаторов
        try:
            rms = float(np.sqrt(np.mean((arr.astype(np.float32) / 32768.0) ** 2)))
            self.audio_level.emit(min(1.0, max(0.0, rms * 3.5)))
        except Exception:
            pass

        with self._lock:
            state = self._state

            if state in (STATE_PROCESSING, STATE_SPEAKING, STATE_PAUSED, STATE_ERROR):
                return

            if state == STATE_IDLE:
                if self._noira_vad_wake_mode and self._vad_model is not None:
                    self._process_idle_noira_vad(arr, cur_time)
                    return

                self._pre_roll.append(arr)
                if not self._wake_available or self._wake_model is None:
                    return
                try:
                    matched_name, score = self._predict_wake_word(arr)
                except Exception as exc:
                    logger.warning(f"Ошибка openWakeWord: {exc}")
                    return

                if score >= self.wake_word_threshold:
                    self._enter_listening_locked(cur_time, label=matched_name or self.wake_word_model, play_chime=True)
                return

            if state == STATE_LISTENING:
                suppressed = (
                    self._listen_suppress_sec > 0.0
                    and cur_time >= self._listening_started_at
                    and (cur_time - self._listening_started_at) < self._listen_suppress_sec
                )
                if suppressed:
                    return

                # 1. Накапливаем аудио
                if not self._speech_started:
                    # Пока пользователь ещё не начал говорить, поддерживаем скользящий pre-roll ~300мс
                    self._pre_roll.append(arr)
                else:
                    self._recorded_chunks.append(arr)

                # 2. Прогоняем через Silero VAD окнами по 512 сэмплов (32 мс)
                vad_hits, self._vad_tail = self._count_vad_speech_hits(arr, self._vad_tail)

                if vad_hits > 0:
                    self._listen_vad_hits += vad_hits
                    if self._listen_vad_hits >= 2:
                        if not self._speech_started:
                            self._speech_started = True
                            self._speech_started_at = cur_time
                            # Забираем pre-roll в итоговую запись, чтобы не обрезать начало слова
                            self._recorded_chunks = list(self._pre_roll)
                            self._pre_roll.clear()
                        self._last_speech_at = cur_time
                elif not self._speech_started:
                    # Одиночный 32-мс щелчок не должен накапливаться со случайным шумом спустя секунды
                    self._listen_vad_hits = 0

                # 3. Условия завершения фазы LISTENING
                if not self._speech_started:
                    if (cur_time - self._listening_started_at) >= self.speech_start_timeout_sec:
                        emit_event("noira", "INFO", "VoiceListener", "Таймаут ожидания начала речи, возврат в IDLE")
                        self._clear_listen_buffers()
                        self._reset_models_state()
                        next_st = STATE_IDLE if self._wake_available else STATE_PAUSED
                        self._state = next_st
                        self.state_changed.emit(next_st)
                    return

                silence_elapsed = (cur_time - self._last_speech_at) if self._last_speech_at is not None else 0.0
                speech_duration = cur_time - self._speech_started_at

                if silence_elapsed >= self.silence_timeout_sec or speech_duration >= self.max_record_sec:
                    merged = np.concatenate(self._recorded_chunks) if self._recorded_chunks else arr
                    wav_bytes = int16_to_wav_bytes(merged.tobytes(), sample_rate=SAMPLE_RATE)
                    self._clear_listen_buffers()
                    self._reset_models_state()
                    self._state = STATE_PROCESSING
                    emit_event(
                        "noira",
                        "INFO",
                        "VoiceListener",
                        f"Фраза записана ({len(wav_bytes)} байт WAV, {speech_duration:.1f} с) -> STT",
                    )
                    self.state_changed.emit(STATE_PROCESSING)
                    self.speech_captured.emit(wav_bytes)

    def _open_audio_stream(self, force_default: bool = False):
        """Открывает неблокирующий InputStream 16 kHz mono (с ресемплингом и защитой от WDM-KS)."""
        if self._stream_factory is not None:
            return self._stream_factory(None if force_default else self.input_device_index), SAMPLE_RATE

        import sounddevice as sd

        mics = list_input_devices()
        if not mics:
            raise RuntimeError("Не обнаружено ни одного доступного микрофона в системе.")

        dev_idx = None if force_default else self.input_device_index
        if dev_idx is not None:
            known_ids = {m["index"] for m in mics}
            if dev_idx not in known_ids:
                # Проверяем напрямую: возможно, пользователь случайно выбрал устаревший или WDM-KS индекс
                try:
                    info = sd.query_devices(dev_idx)
                    hostapis = sd.query_hostapis()
                    h_idx = int(info.get("hostapi", 0) or 0)
                    h_name = str(hostapis[h_idx].get("name", "")).strip() if 0 <= h_idx < len(hostapis) else ""
                    if int(info.get("max_input_channels", 0) or 0) <= 0:
                        dev_idx = None
                    elif h_name.lower() == "windows wdm-ks" and mics:
                        preferred = next((m for m in mics if m.get("is_default")), mics[0])
                        msg = (
                            f"Устройство #{dev_idx} ({info.get('name', '')}) использует нестабильный WDM-KS — "
                            f"автопереключение на #{preferred['index']} ({preferred['name']})."
                        )
                        logger.warning(msg)
                        emit_event("noira", "WARNING", "VoiceListener", msg)
                        dev_idx = int(preferred["index"])
                except Exception:
                    dev_idx = None

        np = self._np

        def _make_callback(src_rate: int):
            def _cb(indata, frames, time_info, status):
                if status:
                    logger.debug(f"Audio stream status: {status}")
                if not self._running:
                    return
                pcm = np.asarray(indata[:, 0], dtype=np.int16).copy()
                if src_rate != SAMPLE_RATE and pcm.size > 0:
                    new_len = max(1, int(round(pcm.size * SAMPLE_RATE / float(src_rate))))
                    xp = np.linspace(0.0, 1.0, num=pcm.size, endpoint=False)
                    x_new = np.linspace(0.0, 1.0, num=new_len, endpoint=False)
                    pcm = np.interp(x_new, xp, pcm.astype(np.float32)).astype(np.int16)
                with self._queue_cond:
                    self._audio_queue.append(pcm.tobytes())
                    self._queue_cond.notify()

            return _cb

        # Пробуем 16 kHz напрямую, при несовместимости устройства берём native sample rate + ресемплинг
        try:
            stream = sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="int16",
                blocksize=WAKE_CHUNK_SAMPLES,
                device=dev_idx,
                callback=_make_callback(SAMPLE_RATE),
            )
            return stream, SAMPLE_RATE
        except Exception as first_err:
            try:
                dev_info = sd.query_devices(dev_idx, kind="input")
                native_rate = int(float(dev_info.get("default_samplerate", 44100) or 44100))
                native_block = max(256, int(round(native_rate * (WAKE_CHUNK_SAMPLES / float(SAMPLE_RATE)))))
                stream = sd.InputStream(
                    samplerate=native_rate,
                    channels=1,
                    dtype="int16",
                    blocksize=native_block,
                    device=dev_idx,
                    callback=_make_callback(native_rate),
                )
                logger.info(f"Микрофон открыт с ресемплингом {native_rate} -> {SAMPLE_RATE} Hz")
                return stream, native_rate
            except Exception:
                raise first_err

    def run(self) -> None:
        self._stop_event.clear()
        self._running = True

        ok_models, err_msg = self._load_models()
        if not ok_models:
            emit_error("noira", "VoiceListener", err_msg)
            self._set_state(STATE_ERROR)
            self.error_occurred.emit(err_msg)
            self._running = False
            return

        np = self._np
        fallback_used = False
        reopen_attempts = 0
        started_announced = False

        try:
            while self._running and not self._stop_event.is_set():
                stream = None
                pcm_accumulator = np.zeros(0, dtype=np.int16)
                try:
                    stream, _ = self._open_audio_stream(force_default=fallback_used)
                    stream.start()
                    self._drain_audio_queue()
                    if not started_announced:
                        self._set_state(STATE_IDLE if self._wake_available else STATE_PAUSED)
                        emit_event(
                            "noira",
                            "SUCCESS",
                            "VoiceListener",
                            "Голосовой движок запущен"
                            if self._wake_available
                            else "Голосовой движок запущен (режим VAD по кнопке микрофона)",
                        )
                        started_announced = True

                    while self._running and not self._stop_event.is_set():
                        # Проверка отключения потока драйвером
                        if hasattr(stream, "active") and not stream.active:
                            raise RuntimeError("Аудиопоток микрофона был прерван (устройство отключено).")

                        chunk_bytes: Optional[bytes] = None
                        with self._queue_cond:
                            if not self._audio_queue:
                                self._queue_cond.wait(timeout=0.2)
                            if self._audio_queue:
                                chunk_bytes = self._audio_queue.popleft()

                        if not chunk_bytes:
                            continue

                        incoming = np.frombuffer(chunk_bytes, dtype=np.int16)
                        if incoming.size == 0:
                            continue

                        if pcm_accumulator.size > 0:
                            combined = np.concatenate((pcm_accumulator, incoming))
                        else:
                            combined = incoming

                        offset = 0
                        while offset + WAKE_CHUNK_SAMPLES <= combined.size:
                            frame = combined[offset : offset + WAKE_CHUNK_SAMPLES]
                            offset += WAKE_CHUNK_SAMPLES
                            self.process_audio_chunk(frame)

                        pcm_accumulator = (
                            combined[offset:] if offset < combined.size else np.zeros(0, dtype=np.int16)
                        )
                except Exception as exc:
                    if not self._running or self._stop_event.is_set():
                        break
                    err_text = str(exc)
                    # Если в системе вообще нет ни одного микрофона — сразу переходим в ERROR
                    if "не обнаружено ни одного доступного микрофона" in err_text.lower():
                        msg = f"Ошибка открытия микрофона: {exc}"
                        emit_error("noira", "VoiceListener", msg)
                        self._set_state(STATE_ERROR)
                        self.error_occurred.emit(msg)
                        break
                    # Если отказало выбранное устройство, автоматически откатываемся на системный микрофон
                    if not fallback_used and self.input_device_index is not None:
                        fallback_used = True
                        warn_msg = (
                            f"Устройство микрофона #{self.input_device_index} прервало захват ({exc}) — "
                            "автопереключение на системный микрофон по умолчанию."
                        )
                        logger.warning(warn_msg)
                        emit_event("noira", "WARNING", "VoiceListener", warn_msg)
                        time.sleep(0.25)
                        continue
                    # Разовый авто-перезапуск при кратковременном сбое аудиопотока
                    if reopen_attempts < 1:
                        reopen_attempts += 1
                        emit_event("noira", "WARNING", "VoiceListener", f"Переподключение аудиопотока: {exc}")
                        time.sleep(0.35)
                        continue

                    msg = (
                        f"Ошибка открытия микрофона: {exc}"
                        if not started_announced
                        else f"Сбой голосового захвата (возможно, отключён микрофон): {exc}"
                    )
                    emit_error("noira", "VoiceListener", msg)
                    self._set_state(STATE_ERROR)
                    self.error_occurred.emit(msg)
                    break
                finally:
                    if stream is not None:
                        for method in ("stop", "close"):
                            try:
                                getattr(stream, method)()
                            except Exception:
                                pass
        finally:
            self._running = False
            with self._lock:
                self._clear_listen_buffers()
            if self.state != STATE_ERROR:
                self._set_state(STATE_PAUSED)
