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
    """Ищет соседнюю директорию tts_models_sandbox относительно корня проекта (без хардкода диска)."""
    for candidate in (PROJECT_ROOT.parent / "tts_models_sandbox", PROJECT_ROOT / "tts_models_sandbox"):
        if candidate.exists():
            return candidate
    return None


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
    if not model_dir and sandbox is not None:
        cand_model = sandbox / "local_tts" / "xtts_v2"
        if (cand_model / "config.json").exists():
            model_dir = str(cand_model)

    python_exe = str(cfg.get("tts_xtts_python") or env_map.get("NOIRA_XTTS_PYTHON") or "").strip()
    if not python_exe and sandbox is not None:
        cand_py = sandbox / ".venv" / "Scripts" / "python.exe"
        if cand_py.exists():
            python_exe = str(cand_py)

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

    worker_url = str(env_map.get("NOIRA_XTTS_URL") or DEFAULT_XTTS_URL).strip().rstrip("/")
    cache_dir_raw = str(env_map.get("NOIRA_XTTS_CACHE_DIR") or "").strip()
    cache_dir = Path(os.path.expandvars(cache_dir_raw)) if cache_dir_raw else (PROJECT_ROOT / "Assistant" / "tts_cache")

    return {
        "enabled": env_enabled and (engine == "xtts_v2"),
        "tts_engine": engine,
        "model_dir": os.path.expandvars(model_dir) if model_dir else "",
        "python_exe": os.path.expandvars(python_exe) if python_exe else "",
        "speaker": speaker,
        "language": language,
        "speed": speed,
        "device": device,
        "worker_url": worker_url,
        "cache_dir": cache_dir,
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
        startup_timeout: float = 65.0,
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

            # Останавливаем старый воркер, если сменилась модель или процесс упал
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

            log_path = PROJECT_ROOT / "Assistant" / "xtts_worker.log"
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

            deadline = time.monotonic() + startup_timeout
            while time.monotonic() < deadline:
                if self._proc.poll() is not None:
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

        cache = XttsWavCache(cfg["cache_dir"])
        cached = cache.get(clean, cfg["speaker"], cfg["language"], cfg["speed"], cfg["model_dir"])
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
            code, res = _http_json(
                f"{cfg['worker_url']}/synthesize",
                payload={
                    "text": clean,
                    "speaker": cfg["speaker"],
                    "language": cfg["language"],
                    "speed": cfg["speed"],
                    "output_path": str(target_wav),
                },
                timeout=timeout,
            )
            if code != 200 or not res.get("ok") or not XttsWavCache.is_valid_wav(target_wav):
                raise RuntimeError(str(res.get("error") or f"HTTP {code}"))

            cached_copy = cache.put(target_wav, clean, cfg["speaker"], cfg["language"], cfg["speed"], cfg["model_dir"])
            if own_tmp and cached_copy is not None:
                try:
                    target_wav.unlink()
                except Exception:
                    pass
                target_wav = cached_copy

            dev_used = str(res.get("device") or cfg["device"])
            return target_wav, f"XTTS-v2 ({cfg['speaker']}, {dev_used})"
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
