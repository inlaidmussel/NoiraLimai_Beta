"""
voice_io.py - Десктопные воркеры STT (Speech-to-Text) и TTS (Text-to-Speech) для NoiraLimai.
Связывает VoiceListener.speech_captured(bytes) -> распознавание речи -> AssistantAICore -> озвучка ответа.
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QThread, Signal

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from app_helpers import load_env_gemini_key
from shared.local_xtts import global_xtts_client, resolve_xtts_config

try:
    from shared.system_event_hub import emit_error, emit_event
except Exception:
    def emit_event(*args, **kwargs):
        return None

    def emit_error(*args, **kwargs):
        return None

logger = logging.getLogger("VoiceIO")

_WHISPER_LOCK = threading.Lock()
_WHISPER_CACHE: Dict[Tuple[str, str, str], Any] = {}
_FORCE_WHISPER_CPU: bool = False
VALID_STT_ENGINES = ("auto", "faster_whisper", "google", "vosk")
VALID_WHISPER_MODELS = ("tiny", "base", "small", "medium")


def _can_use_cuda_whisper() -> bool:
    """Проверяет, что CTranslate2 видит CUDA и на Windows доступна cublas64_12.dll."""
    if _FORCE_WHISPER_CPU:
        return False
    try:
        import ctranslate2

        if getattr(ctranslate2, "get_cuda_device_count", lambda: 0)() <= 0:
            return False
        if os.name == "nt":
            import ctypes

            ctypes.WinDLL("cublas64_12.dll")
        return True
    except Exception:
        return False


def _get_cached_whisper_model(model_size: str = "base", force_cpu: bool = False) -> Tuple[Any, str]:
    """Лениво загружает и кэширует модель faster-whisper (GPU CUDA при наличии или int8 CPU)."""
    from faster_whisper import WhisperModel

    size = model_size if model_size in VALID_WHISPER_MODELS else "base"
    device = "cpu"
    compute_type = "int8"
    if not force_cpu and _can_use_cuda_whisper():
        device = "cuda"
        compute_type = "float16"

    key = (size, device, compute_type)
    with _WHISPER_LOCK:
        if key in _WHISPER_CACHE:
            return _WHISPER_CACHE[key], device
        try:
            model = WhisperModel(size, device=device, compute_type=compute_type)
        except Exception:
            if device != "cpu":
                key = (size, "cpu", "int8")
                if key in _WHISPER_CACHE:
                    return _WHISPER_CACHE[key], "cpu"
                model = WhisperModel(size, device="cpu", compute_type="int8")
                device = "cpu"
            else:
                raise
        _WHISPER_CACHE[key] = model
        return model, device


def _wav_bytes_to_float32_audio(wav_bytes: bytes) -> Tuple[Any, int]:
    """Декодирует WAV PCM (int16/mono/stereo) в 16kHz float32 ndarray в памяти."""
    import numpy as np
    import wave

    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        sr = wf.getframerate() or 16000
        ch = max(1, int(wf.getnchannels() or 1))
        frames = wf.readframes(wf.getnframes())
    audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1 and audio.size >= ch:
        audio = audio.reshape(-1, ch).mean(axis=1)
    return audio, sr


def _clean_text_for_tts(text: str) -> str:
    """Очищает Markdown, ссылки и технические теги перед озвучкой ответа."""
    cleaned = re.sub(r"```[\s\S]*?```", " код в чате ", text or "")
    cleaned = re.sub(r"\[ACTION:[^\]]+\]", "", cleaned)
    cleaned = re.sub(r"https?://\S+", " ссылка ", cleaned)
    cleaned = re.sub(r"[*_`#>|•]", " ", cleaned)
    cleaned = " ".join(cleaned.split()).strip()
    if len(cleaned) > 600:
        cleaned = cleaned[:600].rsplit(" ", 1)[0] + "."
    return cleaned


def _detect_http_proxy() -> Optional[str]:
    for port in (10809, 7890, 8080):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.25)
        try:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return f"http://127.0.0.1:{port}"
        except Exception:
            pass
        finally:
            s.close()
    return None


class SpeechToTextWorker(QThread):
    """Распознаёт WAV-буфер из VoiceListener в русский текст без блокировки UI."""

    transcript_ready = Signal(str)
    transcript_alternatives = Signal(list)
    stt_failed = Signal(str)

    def __init__(
        self,
        wav_bytes: bytes,
        language: str = "ru-RU",
        *,
        quiet_on_miss: bool = False,
        stt_engine: str = "auto",
        whisper_model: str = "base",
        parent=None,
    ):
        super().__init__(parent)
        self.wav_bytes = wav_bytes
        self.language = language
        self.quiet_on_miss = bool(quiet_on_miss)
        eng = str(stt_engine or "auto").strip().lower()
        self.stt_engine = eng if eng in VALID_STT_ENGINES else "auto"
        wm = str(whisper_model or "base").strip().lower()
        self.whisper_model = wm if wm in VALID_WHISPER_MODELS else "base"

    @staticmethod
    def _extract_google_alternatives(raw_res: Any) -> List[str]:
        """Извлекает упорядоченный список N-best гипотез из ответа `recognize_google(..., show_all=True)`."""
        candidates: List[str] = []
        if isinstance(raw_res, dict):
            for alt in raw_res.get("alternative", []) or []:
                if isinstance(alt, dict):
                    txt = str(alt.get("transcript", "") or "").strip()
                    if txt:
                        candidates.append(txt)
        elif isinstance(raw_res, list):
            for item in raw_res:
                if isinstance(item, dict):
                    txt = str(item.get("transcript", "") or "").strip()
                    if txt:
                        candidates.append(txt)
                elif isinstance(item, str) and item.strip():
                    candidates.append(item.strip())
        elif isinstance(raw_res, str) and raw_res.strip():
            candidates.append(raw_res.strip())

        seen = set()
        unique: List[str] = []
        for cand in candidates:
            key = cand.lower()
            if key not in seen:
                seen.add(key)
                unique.append(cand)
        return unique

    def _emit_transcript(self, candidates: Sequence[str], source_label: str) -> bool:
        clean: List[str] = []
        seen = set()
        for cand in candidates:
            txt = str(cand or "").strip()
            if txt and txt.lower() not in seen:
                seen.add(txt.lower())
                clean.append(txt)
        if not clean:
            return False
        emit_event("noira", "SUCCESS", "VoiceSTT", f"Распознано ({source_label}): {clean[0]}")
        self.transcript_alternatives.emit(clean)
        self.transcript_ready.emit(clean[0])
        return True

    def _run_whisper_model(self, model: Any, audio_input: Any, lang_short: str) -> str:
        import inspect

        kwargs: Dict[str, Any] = {"language": lang_short, "vad_filter": False}
        try:
            sig_params = inspect.signature(model.transcribe).parameters
            if "beam_size" in sig_params:
                kwargs["beam_size"] = 3
            if "initial_prompt" in sig_params:
                kwargs["initial_prompt"] = "Ноира, открой, закрой, включи, выключи, сделай скриншот, громкость"
        except Exception:
            pass
        segments, _ = model.transcribe(audio_input, **kwargs)
        return " ".join(seg.text.strip() for seg in segments if getattr(seg, "text", None)).strip()

    def _try_faster_whisper(self) -> bool:
        """Оффлайн-распознавание через кэшированную модель faster-whisper (с автопереходом на CPU при сбое CUDA)."""
        global _FORCE_WHISPER_CPU
        try:
            model, dev_used = _get_cached_whisper_model(self.whisper_model)
            audio_input: Any
            try:
                audio_np, _sr = _wav_bytes_to_float32_audio(self.wav_bytes)
                audio_input = audio_np
            except Exception:
                with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                    tf.write(self.wav_bytes)
                    audio_input = tf.name
            try:
                lang_short = (self.language or "ru-RU").split("-")[0].lower() or "ru"
                try:
                    text = self._run_whisper_model(model, audio_input, lang_short)
                except Exception as cuda_exc:
                    if dev_used == "cuda":
                        _FORCE_WHISPER_CPU = True
                        emit_event(
                            "noira",
                            "WARNING",
                            "VoiceSTT",
                            f"Whisper CUDA недоступен ({cuda_exc}) — переключение на быстрый CPU int8",
                        )
                        model, dev_used = _get_cached_whisper_model(self.whisper_model, force_cpu=True)
                        text = self._run_whisper_model(model, audio_input, lang_short)
                    else:
                        raise
                if self._emit_transcript([text], f"Whisper-{self.whisper_model}/{dev_used}"):
                    return True
            finally:
                if isinstance(audio_input, str):
                    try:
                        os.remove(audio_input)
                    except Exception:
                        pass
        except ImportError:
            pass
        except Exception as exc:
            logger.debug(f"Whisper STT fallback: {exc}")
        return False

    def _try_google_stt(self) -> bool:
        """Распознавание через Google Speech API с N-best гипотезами и таймаутом."""
        try:
            import speech_recognition as sr

            rec = sr.Recognizer()
            rec.operation_timeout = 5
            with sr.AudioFile(io.BytesIO(self.wav_bytes)) as src:
                audio = rec.record(src)
            try:
                raw_res = rec.recognize_google(audio, language=self.language, show_all=True)
                alts = self._extract_google_alternatives(raw_res)
                if self._emit_transcript(alts, "STT"):
                    return True
            except sr.UnknownValueError:
                pass
            except sr.RequestError:
                proxy = _detect_http_proxy()
                speech_api_key = os.environ.get("GOOGLE_SPEECH_API_KEY", "").strip()
                if proxy and speech_api_key:
                    try:
                        import requests

                        flac_data = audio.get_flac_data(convert_rate=16000, convert_width=2)
                        resp = requests.post(
                            "https://www.google.com/speech-api/v2/recognize",
                            params={
                                "output": "json",
                                "lang": self.language,
                                "key": speech_api_key,
                            },
                            data=flac_data,
                            headers={"Content-Type": "audio/x-flac; rate=16000"},
                            proxies={"http": proxy, "https": proxy},
                            timeout=6,
                        )
                        if resp.ok:
                            for line in resp.text.splitlines():
                                if '"transcript"' in line:
                                    import json as _json

                                    payload = _json.loads(line)
                                    raw_alts = payload.get("result", [{}])[0].get("alternative", [])
                                    proxy_alts = self._extract_google_alternatives(raw_alts)
                                    if self._emit_transcript(proxy_alts, "STT Proxy"):
                                        return True
                    except Exception as p_exc:
                        logger.debug(f"SpeechRecognition proxy retry failed: {p_exc}")
        except ImportError:
            pass
        except Exception as exc:
            logger.debug(f"SpeechRecognition STT error: {exc}")
        return False

    def run(self) -> None:
        if not self.wav_bytes:
            self.stt_failed.emit("Пустой аудиобуфер.")
            return

        effective_engine = self.stt_engine
        if effective_engine == "vosk":
            vosk_dir = Path(__file__).resolve().parent / "models" / "vosk-model-small-ru"
            vosk_pkg_ok = False
            try:
                import importlib.util
                vosk_pkg_ok = bool(importlib.util.find_spec("vosk"))
            except Exception:
                vosk_pkg_ok = False
            if not (vosk_pkg_ok and vosk_dir.exists()):
                emit_event(
                    "noira",
                    "WARNING",
                    "VoiceSTT",
                    "Vosk или модель vosk-model-small-ru не установлены — автоматический переход на Google/Whisper",
                )
                effective_engine = "auto"

        if effective_engine == "faster_whisper":
            if self._try_faster_whisper():
                return
            emit_event("noira", "WARNING", "VoiceSTT", "faster-whisper не установлен или речь не распознана")
            self.stt_failed.emit("Локальный faster-whisper недоступен или речь не распознана.")
            return

        # 1. Google Speech API с N-best альтернативами (лучшее качество русского и отлова «Ноира»)
        if effective_engine in ("auto", "google"):
            if self._try_google_stt():
                return

        # 2. Локальный оффлайн fallback faster-whisper (если интернет/Google недоступны)
        if effective_engine == "auto":
            if self._try_faster_whisper():
                return

        # 3. Локальный оффлайн Vosk (если скачана модель в Assistant/models/vosk-model-small-ru)
        if effective_engine in ("auto", "vosk"):
            try:
                model_dir = Path(__file__).resolve().parent / "models" / "vosk-model-small-ru"
                if model_dir.exists():
                    import json as _json
                    import wave as _wave
                    import vosk

                    with _wave.open(io.BytesIO(self.wav_bytes), "rb") as wf:
                        sr_hz = wf.getframerate()
                        pcm_raw = wf.readframes(wf.getnframes())
                    v_model = vosk.Model(str(model_dir))
                    v_rec = vosk.KaldiRecognizer(v_model, sr_hz)
                    v_rec.AcceptWaveform(pcm_raw)
                    res_obj = _json.loads(v_rec.FinalResult() or "{}")
                    txt = str(res_obj.get("text", "")).strip()
                    if self._emit_transcript([txt], "Vosk"):
                        return
            except ImportError:
                pass
            except Exception as exc:
                logger.debug(f"Vosk STT fallback error: {exc}")

        # 4. Резерв через Google Gemini мультимодальный аудиоввод (пропускаем для фоновых проверок wake word)
        api_key = load_env_gemini_key()
        if api_key and not self.quiet_on_miss:
            try:
                from google import genai
                from google.genai import types

                client = genai.Client(api_key=api_key, http_options={"timeout": 8000})
                resp = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=[
                        "Транскрибируй дословно эту голосовую команду пользователя на русском языке. Выведи только распознанный текст без комментариев.",
                        types.Part.from_bytes(data=self.wav_bytes, mime_type="audio/wav"),
                    ],
                )
                txt = (getattr(resp, "text", "") or "").strip()
                if self._emit_transcript([txt], "Gemini Audio"):
                    return
            except Exception as exc:
                logger.debug(f"Gemini audio STT fallback failed: {exc}")

        if not self.quiet_on_miss:
            emit_event("noira", "WARNING", "VoiceSTT", "Не удалось распознать речь из аудиофрагмента")
        self.stt_failed.emit("Речь не распознана. Попробуйте сказать фразу чётче.")


class LocalTTSSpeaker(QThread):
    """Озвучивает ответ NoiraLimai через локальный Coqui XTTS-v2 с fallback на Edge-TTS и Windows SAPI."""

    finished_speaking = Signal()

    def __init__(
        self,
        text: str,
        voice_name: str = "ru-RU-SvetlanaNeural",
        tts_settings: Optional[Dict[str, Any]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.raw_text = text
        self.voice_name = voice_name
        self.tts_settings = dict(tts_settings or {})
        self._stop_flag = False

    def stop_speaking(self) -> None:
        self._stop_flag = True
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass

    def _play_wav_pcm(self, wav_path: Path) -> bool:
        try:
            import numpy as np
            import sounddevice as sd
            import wave

            if not wav_path.exists() or self._stop_flag:
                return False

            with wave.open(str(wav_path), "rb") as wf:
                sr = wf.getframerate()
                channels = max(1, int(wf.getnchannels() or 1))
                sampwidth = wf.getsampwidth()
                raw = wf.readframes(wf.getnframes())

            if sampwidth == 2:
                pcm = np.frombuffer(raw, dtype=np.int16)
            elif sampwidth == 4:
                pcm = (np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0)
            else:
                pcm = np.frombuffer(raw, dtype=np.int16)

            if channels > 1 and pcm.size >= channels:
                pcm = pcm.reshape(-1, channels)

            if pcm.size > 0 and not self._stop_flag:
                sd.play(pcm, samplerate=sr, blocking=True)
            return True
        except Exception as exc:
            logger.debug(f"WAV playback error ({wav_path}): {exc}")
            return False

    def _speak_xtts_local(self, clean_text: str) -> bool:
        cfg = resolve_xtts_config(self.tts_settings)
        if not cfg.get("enabled"):
            return False

        wav_path, desc = global_xtts_client.synthesize_to_wav(
            clean_text,
            settings_override=self.tts_settings,
        )
        if wav_path is None:
            emit_event("noira", "WARNING", "VoiceTTS", f"XTTS-v2 недоступен, пробую резерв ({desc})")
            return False

        is_temp_outside_cache = wav_path.parent == Path(tempfile.gettempdir())
        try:
            if self._stop_flag:
                return True
            emit_event("noira", "SUCCESS", "VoiceTTS", f"Синтез {desc}", clean_text[:90])
            return self._play_wav_pcm(wav_path)
        finally:
            if is_temp_outside_cache and wav_path.exists():
                try:
                    wav_path.unlink()
                except Exception:
                    pass

    def _speak_sapi(self, clean_text: str) -> bool:
        try:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            try:
                speaker = win32com.client.Dispatch("SAPI.SpVoice")
                speaker.Speak(clean_text)
                return True
            finally:
                pythoncom.CoUninitialize()
        except Exception as exc:
            logger.warning(f"SAPI TTS fallback error: {exc}")
            return False

    def _speak_edge_tts_with_playback(self, clean_text: str) -> bool:
        try:
            import edge_tts
        except ImportError:
            return False

        tmp_mp3 = os.path.join(tempfile.gettempdir(), f"noira_tts_{int(time.time() * 1000)}.mp3")
        tmp_wav = tmp_mp3.replace(".mp3", ".wav")
        try:
            proxy = _detect_http_proxy()

            async def _gen():
                comm = edge_tts.Communicate(clean_text, self.voice_name, proxy=proxy)
                await asyncio.wait_for(comm.save(tmp_mp3), timeout=7.0)

            asyncio.run(_gen())
            if not os.path.exists(tmp_mp3) or os.path.getsize(tmp_mp3) < 256:
                return False

            run_kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
            subprocess.run(
                ["ffmpeg", "-y", "-i", tmp_mp3, "-vn", "-acodec", "pcm_s16le", "-ar", "24000", "-ac", "1", tmp_wav],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=8,
                **run_kw,
            )
            return self._play_wav_pcm(Path(tmp_wav))
        except Exception as exc:
            logger.debug(f"Edge-TTS desktop playback fallback to SAPI: {exc}")
            return False
        finally:
            for p in (tmp_mp3, tmp_wav):
                try:
                    if os.path.exists(p):
                        os.remove(p)
                except Exception:
                    pass

    def run(self) -> None:
        try:
            clean_text = _clean_text_for_tts(self.raw_text)
            if not clean_text or self._stop_flag:
                return

            cfg = resolve_xtts_config(self.tts_settings)
            engine = cfg.get("tts_engine", "xtts_v2")
            emit_event("noira", "INFO", "VoiceTTS", f"Озвучка ответа ({engine})", clean_text[:100])

            spoken = False
            if engine == "xtts_v2":
                spoken = self._speak_xtts_local(clean_text)

            if not spoken and not self._stop_flag and engine != "sapi":
                spoken = self._speak_edge_tts_with_playback(clean_text)

            if not spoken and not self._stop_flag:
                self._speak_sapi(clean_text)
        except Exception as exc:
            emit_error("noira", "VoiceTTS", "Ошибка озвучки ответа", exc=exc)
        finally:
            self.finished_speaking.emit()
