"""
shared/local_llm.py - Локальный движок LLM «Limai» (Qwen2.5-1.5B / 3B-Instruct GGUF).

Философия v3.0:
- Limai — лёгкий локальный помощник, который запускается ТОЛЬКО когда локальные быстрые
  команды не сработали, а также выполняет классификацию намерений и свободный диалог.
- Умная балансировка CPU / GPU: автоматически выбирает GPU (CUDA offload), гибрид или CPU
  в зависимости от текущей нагрузки CPU (`psutil`), загрузки GPU и свободной VRAM (`pynvml` / `nvidia-smi`).
- Безопасные инструменты доступа к ПК: поиск, чтение и создание текстовых файлов пользователя.
- Единый журнал вызовов LLM (`Limai` и `Gemini`) для консоли в настройках.
"""

from __future__ import annotations

import collections
import dataclasses
import importlib.util
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

import psutil

from shared.system_event_hub import emit_event

logger = logging.getLogger("LimaiLLM")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODELS_LIMAI_DIR = PROJECT_ROOT / "models" / "limai"
DEFAULT_LLM_LOG_FILE = PROJECT_ROOT / "Assistant" / "llm_calls.log"

LIMAI_MODELS_CATALOG: Dict[str, Dict[str, Any]] = {
    "qwen2.5-3b-q4_k_m": {
        "name": "Qwen2.5-3B-Instruct (Q4_K_M)",
        "filename": "qwen2.5-3b-instruct-q4_k_m.gguf",
        "url": "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf?download=true",
        "size_gb": 1.95,
        "min_vram_mb": 2100,
    },
    "qwen2.5-1.5b-q4_k_m": {
        "name": "Qwen2.5-1.5B-Instruct (Q4_K_M)",
        "filename": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "url": "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf?download=true",
        "size_gb": 1.05,
        "min_vram_mb": 1250,
    },
}

DEFAULT_LIMAI_MODEL_KEY = "qwen2.5-3b-q4_k_m"

# Каталог безопасных секретных имён, к которым LLM file-tools не должны иметь доступа
_SECRET_FILE_NAMES = {
    ".env",
    "integrations_config.json",
    "discord_config.json",
    "bot_config.json",
    "authorized_users.json",
}
_SECRET_SUFFIXES = (".session", ".session-journal", ".key", ".pem")
_BLOCKED_WRITE_ROOTS = (
    "c:\\windows",
    "c:\\program files",
    "c:\\program files (x86)",
    "c:\\programdata",
)
_SKIP_SEARCH_DIRS = {
    "$recycle.bin",
    "system volume information",
    "windows",
    ".git",
    "__pycache__",
    ".venv",
    ".venv_tts",
    "node_modules",
    "installer",
}


@dataclasses.dataclass
class HardwareBalanceDecision:
    device_mode: str  # "gpu" | "hybrid" | "cpu"
    n_gpu_layers: int
    cpu_percent: float
    gpu_percent: float
    vram_free_mb: int
    vram_total_mb: int
    gpu_name: str
    reason: str


@dataclasses.dataclass
class LlmCallLogEntry:
    timestamp: str
    engine: str          # "Limai" | "Gemini"
    device: str          # "GPU" | "CPU" | "GPU+CPU" | "Cloud"
    model: str
    prompt_preview: str
    intent: str
    elapsed_ms: int
    tokens_per_sec: float
    status: str          # "ok" | "error"
    response_preview: str = ""
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)


_LLM_LOG_LOCK = threading.RLock()
_LLM_LOG_RING: Deque[LlmCallLogEntry] = collections.deque(maxlen=400)


def record_llm_log(
    *,
    engine: str,
    device: str,
    model: str,
    prompt: str,
    intent: str,
    elapsed_ms: int,
    tokens_per_sec: float = 0.0,
    status: str = "ok",
    response_preview: str = "",
    error: str = "",
) -> LlmCallLogEntry:
    """Фиксирует вызов LLM в кольцевом журнале, файле и SystemEventHub (фильтр 'llm')."""
    now_str = datetime.now().strftime("%H:%M:%S")
    clean_prompt = " ".join((prompt or "").strip().split())
    if len(clean_prompt) > 180:
        clean_prompt = clean_prompt[:177] + "..."
    clean_resp = " ".join((response_preview or "").strip().split())
    if len(clean_resp) > 220:
        clean_resp = clean_resp[:217] + "..."

    entry = LlmCallLogEntry(
        timestamp=now_str,
        engine=engine,
        device=device,
        model=model or "-",
        prompt_preview=clean_prompt,
        intent=intent or "UNKNOWN",
        elapsed_ms=max(0, int(elapsed_ms)),
        tokens_per_sec=round(max(0.0, float(tokens_per_sec)), 1),
        status=status,
        response_preview=clean_resp,
        error=(error or "").strip(),
    )
    with _LLM_LOG_LOCK:
        _LLM_LOG_RING.append(entry)
        try:
            DEFAULT_LLM_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(DEFAULT_LLM_LOG_FILE, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry.to_dict(), ensure_ascii=False) + "\n")
        except Exception:
            pass

    lvl = "ERROR" if status != "ok" else "SUCCESS"
    speed_note = f" • {entry.tokens_per_sec} tok/s" if entry.tokens_per_sec > 0 else ""
    title = f"[{engine} | {device}] {intent} ({entry.elapsed_ms} мс{speed_note})"
    det = f"Запрос: «{clean_prompt}»"
    if clean_resp:
        det += f" | Ответ: {clean_resp}"
    if entry.error:
        det += f" | Ошибка: {entry.error}"
    emit_event("llm", lvl, f"{engine}:{model}" if model else engine, title, det)
    return entry


def get_llm_logs(limit: int = 200) -> List[Dict[str, Any]]:
    with _LLM_LOG_LOCK:
        items = list(_LLM_LOG_RING)
    if limit and len(items) > limit:
        items = items[-limit:]
    return [it.to_dict() for it in items]


def clear_llm_logs() -> None:
    with _LLM_LOG_LOCK:
        _LLM_LOG_RING.clear()
        try:
            if DEFAULT_LLM_LOG_FILE.exists():
                DEFAULT_LLM_LOG_FILE.write_text("", encoding="utf-8")
        except Exception:
            pass


def is_llama_cpp_installed() -> bool:
    return importlib.util.find_spec("llama_cpp") is not None


def get_limai_model_search_dirs() -> List[Path]:
    return [
        MODELS_LIMAI_DIR,
        PROJECT_ROOT / "Assistant" / "models" / "limai",
        PROJECT_ROOT / "models",
    ]


def find_limai_model_path(preferred_key: Optional[str] = None) -> Optional[Path]:
    """Ищет скачанный GGUF-файл модели Limai в приоритетных директориях."""
    candidates: List[str] = []
    if preferred_key and preferred_key in LIMAI_MODELS_CATALOG:
        candidates.append(LIMAI_MODELS_CATALOG[preferred_key]["filename"])
    for meta in LIMAI_MODELS_CATALOG.values():
        if meta["filename"] not in candidates:
            candidates.append(meta["filename"])

    for d in get_limai_model_search_dirs():
        if not d.exists():
            continue
        for fname in candidates:
            fp = d / fname
            if fp.is_file() and fp.stat().st_size > 50 * 1024 * 1024:
                return fp
        # Любой пользовательский *.gguf в папке limai
        if d.name == "limai":
            for g in sorted(d.glob("*.gguf")):
                if g.is_file() and g.stat().st_size > 50 * 1024 * 1024:
                    return g
    return None


def get_limai_status(preferred_key: Optional[str] = None) -> Dict[str, Any]:
    """Возвращает структурированный статус готовности локальной модели Limai."""
    pkg_ok = is_llama_cpp_installed()
    model_path = find_limai_model_path(preferred_key=preferred_key)
    model_ok = model_path is not None
    hw = inspect_hardware_balance()
    if pkg_ok and model_ok:
        state = "ready"
        detail = f"Модель {model_path.name} готова ({hw.device_mode.upper()}: {hw.reason})"
    elif not pkg_ok and not model_ok:
        state = "not_installed"
        detail = "Модуль llama-cpp-python и GGUF-модель Limai не установлены."
    elif not pkg_ok:
        state = "no_runtime"
        detail = "GGUF-модель найдена, но не установлен пакет llama-cpp-python."
    else:
        state = "no_model"
        detail = "Не скачан файл GGUF-модели Limai (Qwen2.5-3B / 1.5B) в models/limai/."

    return {
        "state": state,
        "ready": bool(pkg_ok and model_ok),
        "llama_cpp_installed": pkg_ok,
        "model_path": str(model_path) if model_path else "",
        "model_name": model_path.name if model_path else "",
        "recommended_device": hw.device_mode.upper(),
        "n_gpu_layers": hw.n_gpu_layers,
        "hw_reason": hw.reason,
        "cpu_percent": hw.cpu_percent,
        "gpu_percent": hw.gpu_percent,
        "vram_free_mb": hw.vram_free_mb,
        "detail": detail,
    }


def _query_nvidia_gpu_stats() -> Tuple[str, float, int, int]:
    """Возвращает (gpu_name, gpu_util_percent, vram_total_mb, vram_free_mb)."""
    # 1. Быстрая попытка через pynvml (если установлен)
    try:
        import pynvml  # type: ignore

        pynvml.nvmlInit()
        handle = pynvml.nvmlDeviceGetHandleByIndex(0)
        name_raw = pynvml.nvmlDeviceGetName(handle)
        name = name_raw.decode("utf-8", errors="ignore") if isinstance(name_raw, bytes) else str(name_raw)
        util = float(pynvml.nvmlDeviceGetUtilizationRates(handle).gpu)
        mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
        total_mb = int(mem.total // (1024 * 1024))
        free_mb = int(mem.free // (1024 * 1024))
        pynvml.nvmlShutdown()
        return name, util, total_mb, free_mb
    except Exception:
        pass

    # 2. Надёжный опрос nvidia-smi без мигания консоли
    nvsmi = shutil.which("nvidia-smi")
    if not nvsmi:
        std_smi = Path(r"C:\Windows\System32\nvidia-smi.exe")
        if std_smi.exists():
            nvsmi = str(std_smi)
    if nvsmi:
        try:
            kw: Dict[str, Any] = {}
            if os.name == "nt":
                kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            res = subprocess.run(
                [
                    nvsmi,
                    "--query-gpu=name,utilization.gpu,memory.total,memory.free",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=1.8,
                shell=False,
                **kw,
            )
            if res.returncode == 0 and res.stdout.strip():
                first = res.stdout.strip().splitlines()[0]
                parts = [p.strip() for p in first.split(",")]
                if len(parts) >= 4:
                    return (
                        parts[0],
                        float(parts[1]),
                        int(float(parts[2])),
                        int(float(parts[3])),
                    )
        except Exception:
            pass
    return "", 0.0, 0, 0


def decide_compute_target(
    cpu_percent: float,
    gpu_percent: float,
    vram_free_mb: int,
    vram_total_mb: int = 0,
    gpu_name: str = "",
) -> HardwareBalanceDecision:
    """
    Чистая функция балансировки CPU / GPU для локальной LLM Limai:
    - Если CPU сильно нагружен, а GPU простаивает (и хватает VRAM) -> GPU (n_gpu_layers=-1).
    - Если GPU занят (например, игрой >=60% или не хватает VRAM) -> CPU (n_gpu_layers=0).
    - Если достаточно VRAM на 1.5B/часть 3B (1100..2099 МБ) и GPU не занят -> hybrid.
    """
    has_gpu = bool(gpu_name or vram_total_mb > 0)
    if not has_gpu or vram_free_mb < 950:
        return HardwareBalanceDecision(
            device_mode="cpu",
            n_gpu_layers=0,
            cpu_percent=round(cpu_percent, 1),
            gpu_percent=round(gpu_percent, 1),
            vram_free_mb=int(vram_free_mb),
            vram_total_mb=int(vram_total_mb),
            gpu_name=gpu_name,
            reason=f"CPU режим (GPU/VRAM недоступны или свободно {vram_free_mb} МБ)",
        )

    # GPU активно нагружен (игра, рендер, стрим) -> уходим на CPU
    if gpu_percent >= 60.0 and cpu_percent < 80.0:
        return HardwareBalanceDecision(
            device_mode="cpu",
            n_gpu_layers=0,
            cpu_percent=round(cpu_percent, 1),
            gpu_percent=round(gpu_percent, 1),
            vram_free_mb=int(vram_free_mb),
            vram_total_mb=int(vram_total_mb),
            gpu_name=gpu_name,
            reason=f"GPU занят ({gpu_percent:.0f}%), переключение Limai на CPU",
        )

    # CPU нагружен, GPU простаивает и VRAM хватает -> полная выгрузка на GPU
    if cpu_percent >= 50.0 and gpu_percent < 60.0 and vram_free_mb >= 1850:
        return HardwareBalanceDecision(
            device_mode="gpu",
            n_gpu_layers=-1,
            cpu_percent=round(cpu_percent, 1),
            gpu_percent=round(gpu_percent, 1),
            vram_free_mb=int(vram_free_mb),
            vram_total_mb=int(vram_total_mb),
            gpu_name=gpu_name,
            reason=f"CPU нагружен ({cpu_percent:.0f}%), GPU свободен ({gpu_percent:.0f}%) -> CUDA/GPU",
        )

    # Оба относительно свободны и достаточно VRAM -> GPU быстрее
    if gpu_percent < 50.0 and vram_free_mb >= 2100:
        return HardwareBalanceDecision(
            device_mode="gpu",
            n_gpu_layers=-1,
            cpu_percent=round(cpu_percent, 1),
            gpu_percent=round(gpu_percent, 1),
            vram_free_mb=int(vram_free_mb),
            vram_total_mb=int(vram_total_mb),
            gpu_name=gpu_name,
            reason=f"GPU свободен ({vram_free_mb} МБ VRAM свободно) -> полная выгрузка GPU",
        )

    if gpu_percent < 55.0 and 1100 <= vram_free_mb < 2100:
        return HardwareBalanceDecision(
            device_mode="hybrid",
            n_gpu_layers=14,
            cpu_percent=round(cpu_percent, 1),
            gpu_percent=round(gpu_percent, 1),
            vram_free_mb=int(vram_free_mb),
            vram_total_mb=int(vram_total_mb),
            gpu_name=gpu_name,
            reason=f"Гибрид GPU+CPU ({vram_free_mb} МБ VRAM, GPU {gpu_percent:.0f}%)",
        )

    return HardwareBalanceDecision(
        device_mode="cpu",
        n_gpu_layers=0,
        cpu_percent=round(cpu_percent, 1),
        gpu_percent=round(gpu_percent, 1),
        vram_free_mb=int(vram_free_mb),
        vram_total_mb=int(vram_total_mb),
        gpu_name=gpu_name,
        reason=f"CPU режим (CPU {cpu_percent:.0f}%, GPU {gpu_percent:.0f}%)",
    )


def inspect_hardware_balance() -> HardwareBalanceDecision:
    cpu_pct = float(psutil.cpu_percent(interval=0.05))
    gpu_name, gpu_util, vram_total, vram_free = _query_nvidia_gpu_stats()
    return decide_compute_target(cpu_pct, gpu_util, vram_free, vram_total, gpu_name)


# =============================================================================
# Безопасные локальные файловые инструменты ПК для Limai (search / read / write)
# =============================================================================

def _is_secret_path(path: Path) -> bool:
    name_low = path.name.lower()
    if name_low in _SECRET_FILE_NAMES:
        return True
    return any(name_low.endswith(suf) for suf in _SECRET_SUFFIXES)


def _is_blocked_system_write(path: Path) -> bool:
    resolved = str(path.resolve()).lower()
    return any(resolved.startswith(prefix) for prefix in _BLOCKED_WRITE_ROOTS)


def pc_tool_search_files(query: str, root_dir: Optional[str] = None, limit: int = 15) -> Dict[str, Any]:
    """Ищет файлы/папки на диске пользователя по подстроке имени."""
    needle = (query or "").strip().lower()
    if not needle:
        return {"ok": False, "error": "Пустой поисковый запрос.", "matches": []}

    user_home = Path.home()
    roots: List[Path] = []
    if root_dir:
        cand = Path(os.path.expandvars(root_dir.strip()))
        if cand.exists():
            roots.append(cand)
    if not roots:
        for d in (
            user_home / "Desktop",
            user_home / "Documents",
            user_home / "Downloads",
            PROJECT_ROOT,
        ):
            if d.exists():
                roots.append(d)

    matches: List[Dict[str, Any]] = []
    seen = set()
    for base in roots:
        for r, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d.lower() not in _SKIP_SEARCH_DIRS]
            depth = len(Path(r).parts) - len(base.parts)
            if depth > 4:
                dirs.clear()
                continue
            for fn in files:
                if needle in fn.lower():
                    fp = Path(r) / fn
                    if _is_secret_path(fp):
                        continue
                    key = str(fp).lower()
                    if key in seen:
                        continue
                    seen.add(key)
                    try:
                        size_kb = round(fp.stat().st_size / 1024, 1)
                    except Exception:
                        size_kb = 0.0
                    matches.append({"path": str(fp), "name": fn, "size_kb": size_kb})
                    if len(matches) >= max(1, min(limit, 30)):
                        return {"ok": True, "matches": matches}
    return {"ok": True, "matches": matches}


def pc_tool_read_file(path_str: str, max_chars: int = 3500) -> Dict[str, Any]:
    """Читает текстовый файл пользователя с защитой секретных конфигов."""
    raw = (path_str or "").strip().strip('"').strip("'")
    if not raw:
        return {"ok": False, "error": "Не указан путь к файлу."}
    p = Path(os.path.expandvars(raw))
    if not p.is_absolute():
        p = Path.home() / "Desktop" / p
    if _is_secret_path(p):
        return {"ok": False, "error": "Доступ к приватным файлам токенов/сессий запрещён."}
    if not p.exists() or not p.is_file():
        return {"ok": False, "error": f"Файл не найден: {p}"}
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
        truncated = len(text) > max_chars
        return {
            "ok": True,
            "path": str(p),
            "content": text[:max_chars],
            "truncated": truncated,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def pc_tool_write_file(path_str: str, content: str, mode: str = "create") -> Dict[str, Any]:
    """Создаёт, перезаписывает или дополняет файл пользователя (вне системных директорий Windows)."""
    raw = (path_str or "").strip().strip('"').strip("'")
    if not raw:
        return {"ok": False, "error": "Не указано имя или путь к файлу."}
    p = Path(os.path.expandvars(raw))
    if not p.is_absolute():
        p = Path.home() / "Desktop" / p
    if _is_secret_path(p) or _is_blocked_system_write(p):
        return {"ok": False, "error": f"Запись в защищённый путь запрещена: {p}"}
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        if mode == "append":
            with open(p, "a", encoding="utf-8") as fh:
                fh.write(content)
        else:
            p.write_text(content, encoding="utf-8")
        return {"ok": True, "path": str(p), "bytes": len(content.encode("utf-8"))}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


# =============================================================================
# Скачивание GGUF-модели и установка llama-cpp-python
# =============================================================================

def install_llama_cpp_runtime(
    prefer_cuda: bool = True,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> Tuple[bool, str]:
    """Устанавливает совместимый бинарный wheel llama-cpp-python (0.3.21) в текущий Python."""
    if is_llama_cpp_installed():
        return True, "Пакет llama-cpp-python уже установлен."

    urls: List[Tuple[str, str]] = [
        ("AVX2/CPU (совместимая сборка 0.3.21)", "https://abetlen.github.io/llama-cpp-python/whl/cpu"),
    ]

    kw: Dict[str, Any] = {}
    if os.name == "nt":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    last_err = ""
    attempts: List[Tuple[str, str, bool]] = []
    for label, index_url in urls:
        attempts.append((label, index_url, False))
        attempts.append((f"{label} (зеркало Tsinghua)", index_url, True))

    for idx, (label, index_url, use_mirror) in enumerate(attempts):
        if progress_cb:
            pct = min(90, 15 + idx * 35)
            progress_cb(pct, f"Установка llama-cpp-python ({label})...")
        pkgs = ["llama-cpp-python==0.3.21", "nvidia-ml-py"]
        cmd = [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--only-binary=llama-cpp-python",
            "--prefer-binary",
        ]
        if use_mirror:
            cmd.extend(["-i", "https://pypi.tuna.tsinghua.edu.cn/simple/", "--trusted-host", "pypi.tuna.tsinghua.edu.cn"])
        cmd.extend(["--extra-index-url", index_url, *pkgs])
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=600, shell=False, **kw)
            if res.returncode == 0 and is_llama_cpp_installed():
                if progress_cb:
                    progress_cb(100, f"llama-cpp-python ({label}) установлен!")
                return True, f"Пакет llama-cpp-python ({label}) успешно установлен."
            last_err = (res.stderr or res.stdout or f"код {res.returncode}")[-300:].strip()
        except Exception as exc:
            last_err = str(exc)

    return False, f"Не удалось установить llama-cpp-python: {last_err}"


def download_limai_model(
    model_key: str = DEFAULT_LIMAI_MODEL_KEY,
    target_dir: Optional[Path] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> Tuple[bool, str, Optional[Path]]:
    """Скачивает GGUF-модель Limai в models/limai с отображением прогресса."""
    meta = LIMAI_MODELS_CATALOG.get(model_key, LIMAI_MODELS_CATALOG[DEFAULT_LIMAI_MODEL_KEY])
    out_dir = Path(target_dir) if target_dir else MODELS_LIMAI_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    final_path = out_dir / meta["filename"]
    part_path = out_dir / (meta["filename"] + ".part")

    if final_path.is_file() and final_path.stat().st_size > 50 * 1024 * 1024:
        return True, f"Модель {meta['name']} уже скачана.", final_path

    try:
        req = urllib.request.Request(
            meta["url"],
            headers={"User-Agent": "NoiraLimai/3.0"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            downloaded = 0
            chunk_size = 512 * 1024
            last_pct = -1
            with open(part_path, "wb") as fh:
                while True:
                    chunk = resp.read(chunk_size)
                    if not chunk:
                        break
                    fh.write(chunk)
                    downloaded += len(chunk)
                    if total > 0 and progress_cb:
                        pct = int(downloaded * 100 / total)
                        if pct != last_pct:
                            last_pct = pct
                            mb_done = downloaded / (1024 * 1024)
                            mb_tot = total / (1024 * 1024)
                            progress_cb(pct, f"Скачивание {meta['name']}: {mb_done:.0f}/{mb_tot:.0f} МБ ({pct}%)")
        if final_path.exists():
            final_path.unlink()
        part_path.rename(final_path)
        if progress_cb:
            progress_cb(100, f"Модель {meta['name']} готова!")
        return True, f"Модель {meta['name']} успешно загружена.", final_path
    except Exception as exc:
        try:
            if part_path.exists():
                part_path.unlink()
        except Exception:
            pass
        return False, f"Ошибка загрузки модели Limai: {exc}", None


# =============================================================================
# Основной инференс-движок Limai (Llama.cpp + автобалансировка CPU/GPU + JSON-маршрутизатор)
# =============================================================================

_COMPACT_COMMAND_SCHEMA = """Доступные команды NoiraLimai (если запрос пользователя соответствует одной из них — верни ТОЛЬКО JSON):
1. {"mode":"command","intent":"LAUNCH_APP","target":"<программа>"} — открыть/запустить программу или игру
2. {"mode":"command","intent":"CLOSE_APP","target":"<программа>"} — закрыть программу/процесс
3. {"mode":"command","intent":"CLEAN_RAM","target":""} — очистить оперативную память
4. {"mode":"command","intent":"SAVE_CLIP","target":"30"} — сохранить видеоклип/откат экрана (секунды в target)
5. {"mode":"command","intent":"SCREENSHOT","target":""} — сделать скриншот экрана
6. {"mode":"command","intent":"PLAY_DISCORD","target":"<трек или ссылка>"} — включить музыку в Discord
7. {"mode":"command","intent":"MP3_CONTROL","target":"play|pause|next|prev|wave|like|dislike|mute|volume:50"} — управлять встроенным плеером NoiraMusic
8. {"mode":"command","intent":"YT_DOWNLOAD","target":"<url>","value":"mp3|mp4"} — скачать видео/музыку с YouTube
9. {"mode":"command","intent":"OPEN_URL","target":"<url или запрос>"} — открыть сайт в браузере
10. {"mode":"command","intent":"PC_STATUS","target":""} — показать статус и температуру ПК
11. {"mode":"command","intent":"WEATHER","target":"<город>"} — узнать погоду
12. {"mode":"command","intent":"SEND_TG","target":"<получатель>","value":"<текст>"} — отправить сообщение в Telegram

Инструменты доступа к ПК (если нужно найти, прочитать или создать файл — используй тег и я верну результат):
- [TOOL:SEARCH_FILES:<имя или маска>]
- [TOOL:READ_FILE:<путь к файлу>]
- [TOOL:WRITE_FILE:<путь или имя на рабочем столе>:<текст>]

Если запрос НИ на одну команду не похож (вопрос, совет, беседа) — отвечай от лица помощницы Ноиры (строго ЖЕНСКИЙ РОД, по-русски, дружелюбно и по делу)."""


def _extract_command_json(raw_text: str) -> Optional[Dict[str, Any]]:
    text = (raw_text or "").strip()
    if not text:
        return None
    # Ищем {"mode": "command", ...} даже если модель обернула в ```json ... ```
    m = re.search(r'\{[^{}]*"mode"\s*:\s*"command"[^{}]*\}', text, re.DOTALL)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
        if isinstance(data, dict) and data.get("mode") == "command" and data.get("intent"):
            return data
    except Exception:
        pass
    return None


class LocalLimaiEngine:
    """Управляет загрузкой, CPU/GPU-балансировкой и инференсом локальной LLM Limai."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._llm = None
        self._loaded_model_path: str = ""
        self._loaded_n_gpu_layers: int = 0
        self._loaded_device: str = "CPU"

    def unload(self) -> None:
        with self._lock:
            self._llm = None
            self._loaded_model_path = ""

    def _ensure_loaded(
        self,
        model_path: Path,
        n_gpu_layers: int,
        device_label: str,
    ) -> Any:
        from llama_cpp import Llama  # type: ignore

        target_str = str(model_path.resolve())
        with self._lock:
            if (
                self._llm is not None
                and self._loaded_model_path == target_str
                and self._loaded_n_gpu_layers == n_gpu_layers
            ):
                return self._llm

            # Если профиль CPU/GPU изменился (например, запустили тяжёлую игру), перегружаем слои
            self._llm = None
            n_threads = max(2, min(8, (os.cpu_count() or 4) // 2))
            try:
                self._llm = Llama(
                    model_path=target_str,
                    n_ctx=2048,
                    n_gpu_layers=n_gpu_layers,
                    n_threads=n_threads,
                    verbose=False,
                )
                self._loaded_n_gpu_layers = n_gpu_layers
                self._loaded_device = device_label
            except Exception as exc_gpu:
                if n_gpu_layers != 0:
                    logger.warning(f"CUDA offload failed ({exc_gpu}), fallback to CPU")
                    self._llm = Llama(
                        model_path=target_str,
                        n_ctx=2048,
                        n_gpu_layers=0,
                        n_threads=n_threads,
                        verbose=False,
                    )
                    self._loaded_n_gpu_layers = 0
                    self._loaded_device = "CPU (Fallback)"
                else:
                    raise
            self._loaded_model_path = target_str
            return self._llm

    def _run_tool_if_requested(self, raw_text: str) -> Tuple[Optional[str], Optional[str]]:
        m_search = re.search(r"\[TOOL:SEARCH_FILES:([^\]]+)\]", raw_text)
        if m_search:
            q = m_search.group(1).strip()
            res = pc_tool_search_files(q)
            return f"search_files({q})", json.dumps(res, ensure_ascii=False)[:1800]

        m_read = re.search(r"\[TOOL:READ_FILE:([^\]]+)\]", raw_text)
        if m_read:
            p = m_read.group(1).strip()
            res = pc_tool_read_file(p)
            return f"read_file({p})", json.dumps(res, ensure_ascii=False)[:2400]

        m_write = re.search(r"\[TOOL:WRITE_FILE:([^:\]]+):([^\]]+)\]", raw_text, re.DOTALL)
        if m_write:
            p, content = m_write.group(1).strip(), m_write.group(2)
            res = pc_tool_write_file(p, content)
            return f"write_file({p})", json.dumps(res, ensure_ascii=False)[:800]

        return None, None

    def process_user_query(
        self,
        query: str,
        *,
        preferred_model_key: str = DEFAULT_LIMAI_MODEL_KEY,
        user_name: str = "Пользователь",
        comp_name: str = "PC",
        context_hints: str = "",
        history: Optional[List[Dict[str, str]]] = None,
        input_mode: str = "text",
        force_device: str = "auto",
        on_chunk: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        hw = inspect_hardware_balance()
        if force_device == "cpu":
            n_layers, dev_label = 0, "CPU"
        elif force_device == "gpu":
            n_layers, dev_label = -1, "GPU"
        else:
            n_layers = hw.n_gpu_layers
            dev_label = "GPU" if hw.device_mode == "gpu" else ("GPU+CPU" if hw.device_mode == "hybrid" else "CPU")

        if not is_llama_cpp_installed():
            err = "Не установлен пакет llama-cpp-python."
            record_llm_log(
                engine="Limai",
                device=dev_label,
                model="Qwen2.5-3B",
                prompt=query,
                intent="ERROR",
                elapsed_ms=int((time.perf_counter() - t0) * 1000),
                status="error",
                error=err,
            )
            return {"ok": False, "mode": "error", "error": err, "device": dev_label}

        model_path = find_limai_model_path(preferred_key=preferred_model_key)
        if not model_path:
            err = "GGUF-модель Limai не найдена в models/limai/."
            record_llm_log(
                engine="Limai",
                device=dev_label,
                model="missing",
                prompt=query,
                intent="ERROR",
                elapsed_ms=int((time.perf_counter() - t0) * 1000),
                status="error",
                error=err,
            )
            return {"ok": False, "mode": "error", "error": err, "device": dev_label}

        try:
            llm = self._ensure_loaded(model_path, n_layers, dev_label)
            actual_dev = self._loaded_device
            style = (
                "ОТВЕЧАЙ МАКСИМАЛЬНО КОРОТКО (1-2 простых предложения для голосовой озвучки Noira, без списков и смайлов)."
                if input_mode == "voice"
                else "Отвечай кратко, ясно и дружелюбно по-русски."
            )
            sys_prompt = (
                f"Ты — Limai, встроенная локальная ИИ-помощница NoiraLimai (строго женский род: «я нашла», «я готова»). "
                f"Пользователь: {user_name}, ПК: {comp_name}. {style}\n\n"
                f"{_COMPACT_COMMAND_SCHEMA}"
            )
            if context_hints:
                sys_prompt += f"\n\nКонтекст:\n{context_hints[:1200]}"

            messages: List[Dict[str, str]] = [
                {"role": "system", "content": sys_prompt},
            ]
            if history:
                for h_item in history[-8:]:
                    role = str(h_item.get("role") or "").strip().lower()
                    content = str(h_item.get("content") or "").strip()
                    if role in ("user", "assistant") and content:
                        messages.append({"role": role, "content": content[:360]})
            messages.append({"role": "user", "content": query})

            tools_used: List[str] = []
            total_tokens = 0
            final_raw = ""

            for _step in range(3):
                resp = llm.create_chat_completion(
                    messages=messages,
                    temperature=0.25,
                    max_tokens=360 if input_mode == "text" else 140,
                )
                usage = resp.get("usage") or {}
                total_tokens += int(usage.get("completion_tokens") or 0)
                final_raw = str(resp["choices"][0]["message"]["content"] or "").strip()

                tool_name, tool_out = self._run_tool_if_requested(final_raw)
                if tool_name and tool_out is not None:
                    tools_used.append(tool_name)
                    messages.append({"role": "assistant", "content": final_raw})
                    messages.append({
                        "role": "user",
                        "content": f"Результат инструмента {tool_name}:\n{tool_out}\nСформулируй окончательный ответ пользователю.",
                    })
                    continue
                break

            elapsed_ms = max(1, int((time.perf_counter() - t0) * 1000))
            tok_sec = round(total_tokens / (elapsed_ms / 1000.0), 1) if total_tokens > 0 else 0.0

            cmd_obj = _extract_command_json(final_raw)
            if cmd_obj:
                record_llm_log(
                    engine="Limai",
                    device=actual_dev,
                    model=model_path.name,
                    prompt=query,
                    intent=str(cmd_obj.get("intent")),
                    elapsed_ms=elapsed_ms,
                    tokens_per_sec=tok_sec,
                    status="ok",
                    response_preview=json.dumps(cmd_obj, ensure_ascii=False),
                )
                return {
                    "ok": True,
                    "mode": "command",
                    "intent": str(cmd_obj.get("intent") or "").upper(),
                    "target": str(cmd_obj.get("target") or "").strip(),
                    "value": str(cmd_obj.get("value") or "").strip(),
                    "device": actual_dev,
                    "model": model_path.name,
                    "elapsed_ms": elapsed_ms,
                    "tok_per_sec": tok_sec,
                    "tools_used": tools_used,
                }

            clean_reply = re.sub(r"\[TOOL:[^\]]+\]", "", final_raw).strip()
            if on_chunk and clean_reply:
                try:
                    on_chunk(clean_reply)
                except Exception:
                    pass

            record_llm_log(
                engine="Limai",
                device=actual_dev,
                model=model_path.name,
                prompt=query,
                intent="LIMAI_CHAT",
                elapsed_ms=elapsed_ms,
                tokens_per_sec=tok_sec,
                status="ok",
                response_preview=clean_reply,
            )
            return {
                "ok": True,
                "mode": "answer",
                "reply": clean_reply or "Готово!",
                "device": actual_dev,
                "model": model_path.name,
                "elapsed_ms": elapsed_ms,
                "tok_per_sec": tok_sec,
                "tools_used": tools_used,
                "hw_reason": hw.reason,
            }
        except Exception as exc:
            elapsed_ms = max(1, int((time.perf_counter() - t0) * 1000))
            record_llm_log(
                engine="Limai",
                device=dev_label,
                model=model_path.name if model_path else "Limai",
                prompt=query,
                intent="ERROR",
                elapsed_ms=elapsed_ms,
                status="error",
                error=str(exc),
            )
            return {"ok": False, "mode": "error", "error": str(exc), "device": dev_label}


global_limai_engine = LocalLimaiEngine()
