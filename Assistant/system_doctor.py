"""
system_doctor.py - Встроенный «Доктор системы» и проверка обновлений NoiraLimai на GitHub.
"""

from __future__ import annotations

import importlib.util
import json
import os
import platform
import shutil
import sys
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

CURRENT_VERSION = "3.0.0"
DEFAULT_GITHUB_REPO = os.environ.get("NOIRA_GITHUB_REPO", "inlaidmussel/NoiraLimai_Beta").strip()

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _check_vcpp_x64() -> Tuple[bool, str]:
    if os.name != "nt":
        return False, "Только Windows"
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64") as rk:
            inst, _ = winreg.QueryValueEx(rk, "Installed")
            ver, _ = winreg.QueryValueEx(rk, "Version")
            if int(inst) == 1:
                return True, f"Установлен ({ver})"
    except Exception:
        pass
    return False, "Не найден в реестре"


def run_system_health_audit(settings_mgr: Any = None) -> Dict[str, Any]:
    """Проверяет состояние ключевых компонентов NoiraLimai на текущем ПК."""
    checks: List[Dict[str, Any]] = []

    # 1. ОС
    is_win10 = os.name == "nt" and platform.release() == "10"
    checks.append({
        "name": "Операционная система",
        "ok": is_win10,
        "detail": f"{platform.system()} {platform.release()} (Build {platform.version()})" if os.name == "nt" else platform.platform(),
    })

    # 2. Visual C++ x64
    vc_ok, vc_detail = _check_vcpp_x64()
    checks.append({"name": "Visual C++ 2015–2022 x64", "ok": vc_ok, "detail": vc_detail})

    # 3. Python
    py_ver = f"{sys.version_info[0]}.{sys.version_info[1]}.{sys.version_info[2]}"
    py_full = (3, 11) <= sys.version_info[:2] <= (3, 14)
    checks.append({
        "name": "Python",
        "ok": py_full or sys.version_info[:2] == (3, 15),
        "detail": f"{py_ver} ({'полная совместимость TTS/openWakeWord' if py_full else 'без openWakeWord'})",
    })

    # 4. CUDA GPU / PyTorch
    torch_ok = importlib.util.find_spec("torch") is not None
    cuda_detail = "PyTorch не найден"
    cuda_ok = False
    if torch_ok:
        try:
            import torch

            if torch.cuda.is_available():
                cuda_ok = True
                cuda_detail = f"CUDA готова ({torch.cuda.get_device_name(0)})"
            else:
                cuda_detail = "PyTorch CPU (CUDA недоступна)"
        except Exception as exc:
            cuda_detail = f"Ошибка torch: {exc}"
    checks.append({"name": "PyTorch / GPU CUDA", "ok": torch_ok, "detail": cuda_detail, "cuda": cuda_ok})

    # 5. Оффлайн STT (faster-whisper / Vosk)
    fw_ok = importlib.util.find_spec("faster_whisper") is not None
    checks.append({
        "name": "Оффлайн STT (faster-whisper)",
        "ok": fw_ok,
        "detail": "Доступен (оффлайн)" if fw_ok else "Не установлен (работает Google STT fallback)",
    })

    # 6. Голоса Ноиры
    try:
        from shared.local_xtts import discover_voice_assets

        assets = discover_voice_assets()
        voices_ok = bool(assets.get("xtts_v2_ready"))
        v_detail = "XTTS-v2 и Silero v4 готовы" if (voices_ok and assets.get("silero_v4_ready")) else (
            "XTTS-v2 готов" if voices_ok else "Модели XTTS-v2 не найдены"
        )
    except Exception as exc:
        voices_ok = False
        v_detail = str(exc)
    checks.append({"name": "Голоса Ноиры (XTTS-v2)", "ok": voices_ok, "detail": v_detail})

    # 7. FFmpeg
    ff_local = PROJECT_ROOT / "tools" / "ffmpeg" / "ffmpeg.exe"
    ff_ok = ff_local.exists() or (shutil.which("ffmpeg") is not None)
    checks.append({
        "name": "FFmpeg",
        "ok": ff_ok,
        "detail": str(ff_local) if ff_local.exists() else ("Найден в PATH" if ff_ok else "Не найден"),
    })

    # 8. Патч DAVE E2EE
    dave_ok = False
    dave_detail = "Пакет discord не найден"
    try:
        import apply_dave_patch

        discord_dir = apply_dave_patch.find_discord_package_dir()
        if discord_dir and discord_dir.exists():
            total_already = 0
            total_hunks = sum(len(h) for _, h in apply_dave_patch.PATCH_SPECS)
            for filename, hunks in apply_dave_patch.PATCH_SPECS:
                fp = discord_dir / filename
                if fp.exists():
                    _, already, _ = apply_dave_patch.check_or_apply_file(fp, hunks, dry_run=True)
                    total_already += already
            dave_ok = (total_already == total_hunks)
            dave_detail = "Применён" if dave_ok else f"Требуется патч ({total_already}/{total_hunks})"
    except Exception:
        dave_detail = "Проверьте python apply_dave_patch.py --check"
    checks.append({"name": "Патч Discord DAVE E2EE", "ok": dave_ok, "detail": dave_detail})

    # 9. Локальная LLM «Limai» (опционально)
    try:
        from shared.local_llm import get_limai_status

        l_st = get_limai_status()
        checks.append({
            "name": "Локальная LLM Limai (опционально)",
            "ok": bool(l_st.get("ready")),
            "detail": str(l_st.get("detail") or "Не установлена"),
        })
    except Exception as exc:
        checks.append({"name": "Локальная LLM Limai (опционально)", "ok": False, "detail": str(exc)})

    passed = sum(1 for c in checks if c["ok"])
    return {
        "version": CURRENT_VERSION,
        "passed": passed,
        "total": len(checks),
        "checks": checks,
    }


def _parse_semver(tag: str) -> Tuple[int, ...]:
    nums = []
    for part in (tag or "").lstrip("vV").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        if digits:
            nums.append(int(digits))
    return tuple(nums or [0])


def check_github_latest_release(repo: Optional[str] = None, timeout: float = 4.0) -> Dict[str, Any]:
    """Проверяет последний релиз (или тег) на GitHub без блокировки приложения."""
    target_repo = (repo or DEFAULT_GITHUB_REPO).strip()
    if not target_repo or "/" not in target_repo:
        return {"ok": False, "current_version": CURRENT_VERSION, "error": "Не указан GitHub-репозиторий."}

    url = f"https://api.github.com/repos/{target_repo}/releases/latest"
    req = urllib.request.Request(url, headers={"User-Agent": f"NoiraLimai/{CURRENT_VERSION}", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        latest_tag = str(data.get("tag_name") or data.get("name") or "").strip()
        html_url = str(data.get("html_url") or f"https://github.com/{target_repo}/releases")
        update_available = _parse_semver(latest_tag) > _parse_semver(CURRENT_VERSION)
        return {
            "ok": True,
            "current_version": CURRENT_VERSION,
            "latest_version": latest_tag or CURRENT_VERSION,
            "update_available": update_available,
            "url": html_url,
            "repo": target_repo,
        }
    except Exception as exc:
        return {
            "ok": False,
            "current_version": CURRENT_VERSION,
            "latest_version": CURRENT_VERSION,
            "update_available": False,
            "url": f"https://github.com/{target_repo}",
            "error": str(exc),
        }
