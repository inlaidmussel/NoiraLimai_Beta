"""
local_xtts.py - Клиент, менеджер конфигурации и WAV-кэш локального Coqui XTTS-v2 для Assistant и discordbot.
Использует переносимые пути из .env / assistant_settings.json (без жёсткой привязки к диску в коде),
запускает персистентный воркер (CUDA GTX 1650 с fallback на CPU) и кэширует короткие частые фразы.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import json
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("LocalXTTS")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WORKER_SCRIPT_PATH = Path(__file__).resolve().parent / "xtts_worker_server.py"

SOFT_XTTS_VOICES: List[str] = [
    "Nova Hogarth",
    "Sofia Hellen",
    "Tammie Ema",
    "Daisy Studious",
    "Ana Florence",
    "Asya Anara",
    "Maja Ruoho",
    "Lilya Stainthorpe",
    "Alexandra Hisakawa",
    "Camilla Holmström",
    "Claribel Dervla",
]

DEFAULT_XTTS_SPEAKER = "Nova Hogarth"
DEFAULT_XTTS_LANGUAGE = "ru"
DEFAULT_XTTS_SPEED = 1.0
DEFAULT_XTTS_DEVICE = "auto"
DEFAULT_XTTS_URL = "http://127.0.0.1:5055"
MAX_CACHED_TEXT_LEN = 450


def read_project_env() -> Dict[str, str]:
    """Считывает переменные из Assistant/.env и корневого .env с приоритетом os.environ."""
    merged: Dict[str, str] = {}
    for env_path in (PROJECT_ROOT / ".env", PROJECT_ROOT / "Assistant" / ".env"):
        if not env_path.exists():
            continue
        try:
            for raw_line in env_path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k:
                    merged[k] = v
        except Exception:
            pass
    for k, v in os.environ.items():
        if k.startswith("NOIRA_XTTS_") and v is not None:
            merged[k] = str(v).strip().strip('"').strip("'")
    return merged


def _discover_sandbox_root() -> Optional[Path]:
    """Ищет директорию TTS-песочницы или встроенные каталоги голосов/окружений относительно корня проекта."""
    for candidate in (PROJECT_ROOT.parent / "tts_models_sandbox", PROJECT_ROOT / "tts_models_sandbox"):
        if candidate.exists():
            return candidate
    return None


def _discover_voice_model_dir(sandbox: Optional[Path]) -> str:
    """Ищет модель XTTS-v2 (голоса Ноиры) во встроенных папках проекта и в tts_models_sandbox."""
    candidates = [
        PROJECT_ROOT / "voices" / "xtts_v2",
        PROJECT_ROOT / "models" / "xtts_v2",
        PROJECT_ROOT / "Assistant" / "models" / "xtts_v2",
        PROJECT_ROOT / "installer" / "payload" / "voices" / "xtts_v2",
    ]
    if sandbox is not None:
        candidates.append(sandbox / "local_tts" / "xtts_v2")
    for cand in candidates:
        if (cand / "config.json").exists():
            return str(cand)
    return ""


def _discover_xtts_python(sandbox: Optional[Path]) -> str:
    """Ищет Python-рантайм для запуска XTTS-воркера (отдельное окружение или .venv проекта)."""
    candidates = [
        PROJECT_ROOT / ".venv_tts" / "Scripts" / "python.exe",
        PROJECT_ROOT / "tts_venv" / "Scripts" / "python.exe",
    ]
    if sandbox is not None:
        candidates.append(sandbox / ".venv" / "Scripts" / "python.exe")
    candidates.append(PROJECT_ROOT / ".venv" / "Scripts" / "python.exe")
    for cand in candidates:
        if cand.exists():
            return str(cand)
    return ""


def discover_voice_assets() -> Dict[str, Any]:
    """Возвращает статус локальных голосовых моделей (XTTS-v2 и Silero v4)."""
    sandbox = _discover_sandbox_root()
    xtts_dir = _discover_voice_model_dir(sandbox)
    silero_candidates = [
        PROJECT_ROOT / "voices" / "silero_v4" / "v4_ru.pt",
        PROJECT_ROOT / "models" / "silero_v4" / "v4_ru.pt",
        PROJECT_ROOT / "installer" / "payload" / "voices" / "silero_v4" / "v4_ru.pt",
    ]
    if sandbox is not None:
        silero_candidates.append(sandbox / "local_tts" / "silero_v4" / "v4_ru.pt")
    silero_path = next((str(p) for p in silero_candidates if p.exists()), "")
    return {
        "xtts_v2_dir": xtts_dir,
        "xtts_v2_ready": bool(xtts_dir and (Path(xtts_dir) / "model.pth").exists()),
        "silero_v4_path": silero_path,
        "silero_v4_ready": bool(silero_path),
        "tts_python": _discover_xtts_python(sandbox),
    }


def resolve_xtts_config(settings_override: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Собирает единую конфигурацию Coqui XTTS-v2 из настроек UI, .env и переносимых путей.
    """
    env_map = read_project_env()
    cfg = dict(settings_override or {})

    enabled_raw = str(env_map.get("NOIRA_XTTS_ENABLED", "1")).strip().lower()
    env_enabled = enabled_raw not in {"0", "false", "no", "off"}

    engine = str(cfg.get("tts_engine") or ("xtts_v2" if env_enabled else "edge_tts")).strip().lower()
    if engine not in {"xtts_v2", "edge_tts", "sapi"}:
        engine = "xtts_v2"

    sandbox = _discover_sandbox_root()

    model_dir = str(cfg.get("tts_xtts_model_dir") or env_map.get("NOIRA_XTTS_MODEL_DIR") or "").strip()
    if not model_dir:
        model_dir = _discover_voice_model_dir(sandbox)

    python_exe = str(cfg.get("tts_xtts_python") or env_map.get("NOIRA_XTTS_PYTHON") or "").strip()
    if not python_exe:
        python_exe = _discover_xtts_python(sandbox)

    speaker = str(
        cfg.get("tts_speaker") or env_map.get("NOIRA_XTTS_SPEAKER") or DEFAULT_XTTS_SPEAKER
    ).strip() or DEFAULT_XTTS_SPEAKER

    language = str(
        cfg.get("tts_language") or env_map.get("NOIRA_XTTS_LANGUAGE") or DEFAULT_XTTS_LANGUAGE
    ).strip() or DEFAULT_XTTS_LANGUAGE

    raw_speed = cfg.get("tts_speed", env_map.get("NOIRA_XTTS_SPEED", DEFAULT_XTTS_SPEED))
    try:
        speed = max(0.5, min(2.0, round(float(raw_speed), 2)))
    except (TypeError, ValueError):
        speed = DEFAULT_XTTS_SPEED

    raw_dev = str(cfg.get("tts_device") or env_map.get("NOIRA_XTTS_DEVICE") or DEFAULT_XTTS_DEVICE).strip().lower()
    device = raw_dev if raw_dev in {"auto", "cuda", "cpu"} else DEFAULT_XTTS_DEVICE

    custom_wav_raw = str(cfg.get("tts_custom_wav_path") or env_map.get("NOIRA_XTTS_CUSTOM_WAV") or "").strip()
    custom_wav_path = os.path.expandvars(custom_wav_raw) if custom_wav_raw else ""

    worker_url = str(env_map.get("NOIRA_XTTS_URL") or DEFAULT_XTTS_URL).strip().rstrip("/")
    cache_dir_raw = str(env_map.get("NOIRA_XTTS_CACHE_DIR") or "").strip()
    cache_dir = Path(os.path.expandvars(cache_dir_raw)) if cache_dir_raw else (PROJECT_ROOT / "Assistant" / "tts_cache")

    return {
        "enabled": env_enabled and (engine == "xtts_v2"),
        "tts_engine": engine,
        "model_dir": os.path.expandvars(model_dir) if model_dir else "",
        "python_exe": os.path.expandvars(python_exe) if python_exe else "",
        "speaker": speaker,
        "custom_wav_path": custom_wav_path,
        "language": language,
        "speed": speed,
        "device": device,
        "worker_url": worker_url,
        "cache_dir": cache_dir,
    }


def list_available_voices() -> Dict[str, Any]:
    """Возвращает встроенные голоса XTTS-v2 и пользовательские .wav образцы из voices/custom."""
    custom_dir = PROJECT_ROOT / "voices" / "custom"
    custom_wavs: List[Dict[str, str]] = []
    if custom_dir.exists():
        for wav in sorted(custom_dir.glob("*.wav")):
            custom_wavs.append({"name": wav.stem, "path": str(wav)})
    return {
        "builtin": list(SOFT_XTTS_VOICES),
        "custom_wavs": custom_wavs,
        "custom_dir": str(custom_dir),
    }


class XttsWavCache:
    """Файловый кэш коротких и частых фраз XTTS-v2 по хешу (text, speaker, language, speed, model_dir)."""

    def __init__(self, cache_dir: Optional[Path] = None, max_entries: int = 250) -> None:
        self.cache_dir = cache_dir or (PROJECT_ROOT / "Assistant" / "tts_cache")
        self.max_entries = max(10, int(max_entries))
        self._lock = threading.Lock()

    @staticmethod
    def build_key(text: str, speaker: str, language: str, speed: float, model_dir: str = "") -> str:
        norm = f"{text.strip()}\0{speaker.strip()}\0{language.strip()}\0{speed:.2f}\0{model_dir.strip().lower()}"
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:24]

    @staticmethod
    def is_valid_wav(path: Path) -> bool:
        try:
            if not path.exists() or path.stat().st_size < 512:
                return False
            with wave.open(str(path), "rb") as wf:
                return wf.getnframes() > 0 and wf.getframerate() > 0
        except Exception:
            return False

    def get(self, text: str, speaker: str, language: str, speed: float, model_dir: str = "") -> Optional[Path]:
        if not text or len(text) > MAX_CACHED_TEXT_LEN:
            return None
        key = self.build_key(text, speaker, language, speed, model_dir)
        target = self.cache_dir / f"xtts_{key}.wav"
        with self._lock:
            if self.is_valid_wav(target):
                try:
                    os.utime(target, None)
                except Exception:
                    pass
                return target
        return None

    def put(self, src_wav: Path, text: str, speaker: str, language: str, speed: float, model_dir: str = "") -> Optional[Path]:
        if not text or len(text) > MAX_CACHED_TEXT_LEN or not self.is_valid_wav(src_wav):
            return None
        key = self.build_key(text, speaker, language, speed, model_dir)
        with self._lock:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            dst = self.cache_dir / f"xtts_{key}.wav"
            tmp = self.cache_dir / f".xtts_{key}.{os.getpid()}.part.wav"
            try:
                shutil.copy2(src_wav, tmp)
                os.replace(tmp, dst)
                self._prune_if_needed_locked()
                return dst
            except Exception as exc:
                logger.debug(f"XTTS cache write skipped: {exc}")
                try:
                    if tmp.exists():
                        tmp.unlink()
                except Exception:
                    pass
                return None

    def _prune_if_needed_locked(self) -> None:
        files = [p for p in self.cache_dir.glob("xtts_*.wav") if p.is_file()]
        if len(files) <= self.max_entries:
            return
        files.sort(key=lambda p: p.stat().st_mtime)
        for old_p in files[: len(files) - self.max_entries]:
            try:
                old_p.unlink()
            except Exception:
                pass


def _http_json(url: str, payload: Optional[Dict[str, Any]] = None, timeout: float = 5.0) -> Tuple[int, Dict[str, Any]]:
    """Локальный HTTP-вызов в обход системного прокси (важно для 127.0.0.1)."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    headers = {"Content-Type": "application/json; charset=utf-8"} if payload is not None else {}
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    with opener.open(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return resp.status, json.loads(raw or "{}")


class LocalXttsClient:
    """Управляет жизненным циклом локального CUDA-воркера XTTS-v2, кэшем и синтезом WAV."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[Any]] = None
        self._log_file_handle: Optional[Any] = None
        self._active_model_dir: str = ""

    def health(self, worker_url: str, timeout: float = 1.0) -> Optional[Dict[str, Any]]:
        try:
            code, data = _http_json(f"{worker_url.rstrip('/')}/health", payload=None, timeout=timeout)
            if code == 200 and isinstance(data, dict) and data.get("loaded"):
                return data
        except Exception:
            pass
        return None

    def is_configured(self, config: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
        cfg = config or resolve_xtts_config()
        if not cfg.get("enabled"):
            return False, "XTTS-v2 отключён настройками"
        model_dir = Path(cfg.get("model_dir") or "")
        py_exe = Path(cfg.get("python_exe") or "")
        if not model_dir or not (model_dir / "config.json").exists():
            return False, "Не найдена директория весов XTTS-v2 (NOIRA_XTTS_MODEL_DIR)"
        if not py_exe or not py_exe.exists():
            return False, "Не найден Python-рантайм для XTTS-v2 (NOIRA_XTTS_PYTHON)"
        if not WORKER_SCRIPT_PATH.exists():
            return False, f"Не найден воркер: {WORKER_SCRIPT_PATH}"
        return True, str(model_dir)

    def ensure_worker_running(
        self,
        config: Optional[Dict[str, Any]] = None,
        startup_timeout: float = 110.0,
    ) -> Tuple[bool, Dict[str, Any] | str]:
        cfg = config or resolve_xtts_config()
        worker_url = cfg["worker_url"]

        existing = self.health(worker_url, timeout=0.8)
        if existing is not None:
            same_model = Path(existing.get("model_dir", "")).resolve() == Path(cfg["model_dir"]).resolve() if cfg["model_dir"] else True
            if same_model:
                return True, existing

        ok_cfg, reason = self.is_configured(cfg)
        if not ok_cfg:
            return False, reason

        with self._lock:
            existing = self.health(worker_url, timeout=0.8)
            if existing is not None:
                return True, existing

            # Если этот же воркер уже загружается (не упал и модель та же) — не убиваем его, а ждём прогрева!
            same_active_model = False
            try:
                if self._active_model_dir and cfg.get("model_dir"):
                    same_active_model = Path(self._active_model_dir).resolve() == Path(cfg["model_dir"]).resolve()
            except Exception:
                same_active_model = (self._active_model_dir == str(cfg.get("model_dir") or ""))

            reuse_existing = (
                self._proc is not None
                and self._proc.poll() is None
                and same_active_model
            )

            log_path = PROJECT_ROOT / "Assistant" / "xtts_worker.log"
            if not reuse_existing:
                if self._proc is not None:
                    self._terminate_owned_locked()

                parsed = urllib.parse.urlparse(worker_url)
                host = parsed.hostname or "127.0.0.1"
                port = int(parsed.port or 5055)

                cmd = [
                    str(cfg["python_exe"]),
                    "-u",
                    str(WORKER_SCRIPT_PATH),
                    "--host",
                    host,
                    "--port",
                    str(port),
                    "--model-dir",
                    str(cfg["model_dir"]),
                    "--device",
                    str(cfg["device"]),
                    "--default-speaker",
                    str(cfg["speaker"]),
                    "--default-language",
                    str(cfg["language"]),
                ]
                run_kw: Dict[str, Any] = {}
                if os.name == "nt":
                    run_kw["creationflags"] = subprocess.CREATE_NO_WINDOW

                try:
                    log_path.parent.mkdir(parents=True, exist_ok=True)
                    self._log_file_handle = open(log_path, "a", encoding="utf-8")
                except Exception:
                    self._log_file_handle = None

                out_target = self._log_file_handle if self._log_file_handle is not None else subprocess.DEVNULL
                self._proc = subprocess.Popen(
                    cmd,
                    cwd=str(PROJECT_ROOT),
                    stdout=out_target,
                    stderr=out_target,
                    shell=False,
                    **run_kw,
                )
                self._active_model_dir = str(cfg["model_dir"])

            deadline = time.monotonic() + float(startup_timeout)
            while time.monotonic() < deadline:
                if self._proc is not None and self._proc.poll() is not None:
                    return False, f"XTTS-воркер завершился с кодом {self._proc.returncode} (см. {log_path.name})"
                info = self.health(worker_url, timeout=0.8)
                if info is not None:
                    return True, info
                time.sleep(0.35)

            return False, "Таймаут запуска локального XTTS-v2 воркера"

    def synthesize_to_wav(
        self,
        text: str,
        *,
        speaker: Optional[str] = None,
        language: Optional[str] = None,
        speed: Optional[float] = None,
        device: Optional[str] = None,
        out_path: Optional[Path] = None,
        settings_override: Optional[Dict[str, Any]] = None,
        timeout: float = 45.0,
    ) -> Tuple[Optional[Path], str]:
        """
        Синтезирует текст в WAV через кэш или локальный XTTS-v2 воркер.
        Возвращает `(путь_к_wav, описание_источника)` или `(None, причина_отказа)`.
        """
        clean = (text or "").strip()
        if not clean:
            return None, "Пустой текст для синтеза"

        merged_override = dict(settings_override or {})
        if speaker is not None:
            merged_override["tts_speaker"] = speaker
        if language is not None:
            merged_override["tts_language"] = language
        if speed is not None:
            merged_override["tts_speed"] = speed
        if device is not None:
            merged_override["tts_device"] = device

        cfg = resolve_xtts_config(merged_override)
        if not cfg.get("enabled"):
            return None, "XTTS-v2 отключён настройками"

        effective_speaker = f"wav:{cfg['custom_wav_path']}" if (cfg.get("custom_wav_path") and Path(cfg["custom_wav_path"]).exists()) else cfg["speaker"]
        cache = XttsWavCache(cfg["cache_dir"])
        cached = cache.get(clean, effective_speaker, cfg["language"], cfg["speed"], cfg["model_dir"])
        if cached is not None:
            if out_path is not None:
                out_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(cached, out_path)
                return out_path, f"XTTS-v2 (кэш, {cfg['speaker']})"
            return cached, f"XTTS-v2 (кэш, {cfg['speaker']})"

        ok_worker, info_or_err = self.ensure_worker_running(cfg)
        if not ok_worker:
            return None, str(info_or_err)

        own_tmp = False
        if out_path is None:
            fd, raw_tmp = tempfile.mkstemp(prefix="noira_xtts_", suffix=".wav")
            os.close(fd)
            target_wav = Path(raw_tmp)
            own_tmp = True
        else:
            target_wav = Path(out_path)
            target_wav.parent.mkdir(parents=True, exist_ok=True)

        try:
            synth_payload: Dict[str, Any] = {
                "text": clean,
                "speaker": cfg["speaker"],
                "language": cfg["language"],
                "speed": cfg["speed"],
                "output_path": str(target_wav),
            }
            if cfg.get("custom_wav_path") and Path(cfg["custom_wav_path"]).exists():
                synth_payload["speaker_wav"] = cfg["custom_wav_path"]

            code, res = _http_json(
                f"{cfg['worker_url']}/synthesize",
                payload=synth_payload,
                timeout=timeout,
            )
            if code != 200 or not res.get("ok") or not XttsWavCache.is_valid_wav(target_wav):
                raise RuntimeError(str(res.get("error") or f"HTTP {code}"))

            cached_copy = cache.put(target_wav, clean, effective_speaker, cfg["language"], cfg["speed"], cfg["model_dir"])
            if own_tmp and cached_copy is not None:
                try:
                    target_wav.unlink()
                except Exception:
                    pass
                target_wav = cached_copy

            dev_used = str(res.get("device") or cfg["device"])
            label = Path(cfg["custom_wav_path"]).stem if synth_payload.get("speaker_wav") else cfg["speaker"]
            return target_wav, f"XTTS-v2 ({label}, {dev_used})"
        except Exception as exc:
            if own_tmp and target_wav.exists():
                try:
                    target_wav.unlink()
                except Exception:
                    pass
            return None, f"Ошибка синтеза XTTS-v2: {exc}"

    def _terminate_owned_locked(self) -> None:
        if self._proc is not None:
            try:
                if self._proc.poll() is None:
                    self._proc.terminate()
                    self._proc.wait(timeout=3.0)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
        if self._log_file_handle is not None:
            try:
                self._log_file_handle.close()
            except Exception:
                pass
            self._log_file_handle = None

    def warmup_common_phrases(
        self,
        phrases: Optional[List[str]] = None,
        *,
        settings_override: Optional[Dict[str, Any]] = None,
    ) -> int:
        """Фоново прогревает WAV-кэш частых коротких реплик Ноиры для мгновенного отклика."""
        defaults = phrases or [
            "Слушаю.",
            "Готово.",
            "Выполняю.",
            "Хорошо.",
            "Секунду.",
        ]
        cfg = resolve_xtts_config(settings_override)
        if not cfg.get("enabled"):
            return 0
        ok_cfg, _ = self.is_configured(cfg)
        if not ok_cfg:
            return 0

        cache = XttsWavCache(cfg["cache_dir"])
        eff_speaker = (
            f"wav:{cfg['custom_wav_path']}"
            if (cfg.get("custom_wav_path") and Path(cfg["custom_wav_path"]).exists())
            else cfg["speaker"]
        )
        warmed = 0
        for phrase in defaults:
            clean = (phrase or "").strip()
            if not clean:
                continue
            if cache.get(clean, eff_speaker, cfg["language"], cfg["speed"], cfg["model_dir"]) is not None:
                continue
            wav_p, _ = self.synthesize_to_wav(clean, settings_override=settings_override, timeout=35.0)
            if wav_p is not None:
                warmed += 1
        return warmed

    def stop_worker(self) -> None:
        """Корректно завершает только собственный запущенный XTTS-воркер."""
        with self._lock:
            if self._proc is None:
                return
            worker_url = resolve_xtts_config().get("worker_url", DEFAULT_XTTS_URL)
            try:
                _http_json(f"{worker_url}/shutdown", payload={}, timeout=1.5)
            except Exception:
                pass
            self._terminate_owned_locked()


global_xtts_client = LocalXttsClient()
