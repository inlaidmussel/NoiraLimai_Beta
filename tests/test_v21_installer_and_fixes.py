"""Тесты компонентов v2.1: диагностика установщика, защита torch от повторного сбоя и поиск голосов."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = str(PROJECT_ROOT / "Assistant")
for _p in (str(PROJECT_ROOT), ASSISTANT_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def test_voice_listener_torch_single_init_guard(monkeypatch):
    import voice_listener as vl

    monkeypatch.setattr(vl, "_TORCH_IMPORT_ATTEMPTED", False)
    monkeypatch.setattr(vl, "_TORCH_MODULE", None)
    monkeypatch.setattr(vl, "_TORCH_IMPORT_ERROR", "")

    calls = {"count": 0}
    real_import = __import__

    def fake_import(name, *args, **kwargs):
        if name == "torch":
            calls["count"] += 1
            raise OSError("[WinError 126] Не найден указанный модуль c10.dll")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", fake_import)

    listener1 = vl.VoiceListener(wake_word_model="noira_ru")
    ok1, msg1 = listener1._load_models()
    ok2, msg2 = listener1._load_models()

    assert not ok1 and not ok2
    assert calls["count"] == 1
    assert "Visual C++ Redistributable" in msg1
    assert msg1 == msg2


def test_local_xtts_discovers_bundled_voices_and_tts_venv(monkeypatch, tmp_path):
    import shared.local_xtts as lx

    fake_root = tmp_path / "PC_v2.1"
    (fake_root / "voices" / "xtts_v2").mkdir(parents=True)
    (fake_root / "voices" / "xtts_v2" / "config.json").write_text("{}", encoding="utf-8")
    (fake_root / "voices" / "xtts_v2" / "model.pth").write_bytes(b"\x00" * 1024)
    (fake_root / "voices" / "silero_v4").mkdir(parents=True)
    (fake_root / "voices" / "silero_v4" / "v4_ru.pt").write_bytes(b"\x00" * 64)
    (fake_root / ".venv_tts" / "Scripts").mkdir(parents=True)
    (fake_root / ".venv_tts" / "Scripts" / "python.exe").write_text("", encoding="utf-8")

    monkeypatch.setattr(lx, "PROJECT_ROOT", fake_root)
    for k in ("NOIRA_XTTS_MODEL_DIR", "NOIRA_XTTS_PYTHON", "NOIRA_XTTS_ENABLED"):
        monkeypatch.delenv(k, raising=False)

    assets = lx.discover_voice_assets()
    cfg = lx.resolve_xtts_config()

    assert assets["xtts_v2_ready"] is True
    assert assets["silero_v4_ready"] is True
    assert Path(cfg["model_dir"]) == fake_root / "voices" / "xtts_v2"
    assert Path(cfg["python_exe"]) == fake_root / ".venv_tts" / "Scripts" / "python.exe"


def test_setup_exe_check_json_contract():
    setup_exe = PROJECT_ROOT / "NoiraLimai_Setup.exe"
    assert setup_exe.exists(), "NoiraLimai_Setup.exe должен существовать в корне PC_v2.1"

    proc = subprocess.run(
        [str(setup_exe), "--check", "--json", f"--dir={PROJECT_ROOT}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=45,
        check=False,
    )
    assert proc.returncode == 0
    data = json.loads(proc.stdout.strip())
    keys = {c["key"] for c in data["components"]}
    assert {"vcpp", "python", "core_deps", "tts_deps", "voices", "ffmpeg", "post"}.issubset(keys)
    assert data["target_dir"] == str(PROJECT_ROOT)


def test_find_python_runner_prefers_venv_over_base_prefix(monkeypatch, tmp_path):
    from shared.process_utils import find_python_runner

    base_dir = tmp_path / "Python314"
    venv_dir = tmp_path / "app" / ".venv"
    (base_dir).mkdir(parents=True)
    (base_dir / "pythonw.exe").write_text("", encoding="utf-8")
    (base_dir / "python.exe").write_text("", encoding="utf-8")
    (venv_dir / "Scripts").mkdir(parents=True)
    (venv_dir / "Scripts" / "pythonw.exe").write_text("", encoding="utf-8")
    (venv_dir / "Scripts" / "python.exe").write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "executable", str(venv_dir / "Scripts" / "python.exe"))
    monkeypatch.setattr(sys, "prefix", str(venv_dir))
    monkeypatch.setattr(sys, "base_prefix", str(base_dir))

    gui_runner = Path(find_python_runner(prefer_gui=True, project_root=tmp_path / "app"))
    cli_runner = Path(find_python_runner(prefer_gui=False, project_root=tmp_path / "app"))
    assert gui_runner == venv_dir / "Scripts" / "pythonw.exe"
    assert cli_runner == venv_dir / "Scripts" / "python.exe"


def test_splash_stage_progress_fallback_and_worker_process_detection(monkeypatch, tmp_path):
    import app as assistant_app
    import discord_service as ds_mod
    import telegram_bot_service as tg_mod
    from PySide6.QtWidgets import QApplication

    qapp = QApplication.instance() or QApplication([])
    assert qapp is not None

    status_file = tmp_path / "noira_splash_test.txt"
    monkeypatch.setenv("NOIRA_SPLASH_STATUS_FILE", str(status_file))
    assistant_app._report_splash_stage(42, "Загрузка ядра NoiraLimai...")
    assert status_file.read_text(encoding="utf-8") == "42|Загрузка ядра NoiraLimai..."

    splash = assistant_app._NoiraFallbackSplash(PROJECT_ROOT / "Assistant" / "nl_assistant.ico")
    splash.set_stage(77, "Проверка прогресса...")
    assert splash.bar.value() == 77
    assert splash.stage_lbl.text() == "Проверка прогресса..."
    splash.close()

    # Проверка обнаружения воркеров, запущенных как NoiraLimai.exe --noira-worker
    class _FakeProc:
        def __init__(self, pid, name, cmdline):
            self.pid = pid
            self.info = {"pid": pid, "name": name, "cmdline": cmdline}
            self._cmdline = cmdline

        def cmdline(self):
            return self._cmdline

    fake_ds = _FakeProc(
        7001,
        "NoiraLimai.exe",
        [str(PROJECT_ROOT / "Assistant" / "NoiraLimai.exe"), "--noira-worker", str(ds_mod.DISCORD_BOT_SCRIPT), "--hidden"],
    )
    fake_tg = _FakeProc(
        7002,
        "NoiraLimai.exe",
        [str(PROJECT_ROOT / "Assistant" / "NoiraLimai.exe"), "--noira-worker", str(tg_mod.TGBOT_SCRIPT), "--hidden"],
    )
    monkeypatch.setattr(ds_mod.psutil, "process_iter", lambda attrs=None: [fake_ds])
    ds_svc = ds_mod.DiscordBotService()
    found_ds = ds_svc.find_bot_processes(force=True)
    assert [p.pid for p in found_ds] == [7001]

    monkeypatch.setattr(tg_mod.psutil, "process_iter", lambda attrs=None: [fake_tg])
    monkeypatch.setattr(tg_mod.ctypes.windll.kernel32, "CreateToolhelp32Snapshot", lambda *_a: 1)
    monkeypatch.setattr(tg_mod.ctypes.windll.kernel32, "Process32First", lambda *_a: False)
    monkeypatch.setattr(tg_mod.ctypes.windll.kernel32, "CloseHandle", lambda *_a: True)
    tg_svc = tg_mod.TelegramBotService()
    found_tg = tg_svc._fast_scan_procs()
    assert [p.pid for p in found_tg] == [7002]


def test_launcher_branding_splash_and_shortcut_contract():
    launcher_cs = (PROJECT_ROOT / "Assistant" / "NoiraLimai_Launcher.cs").read_text(encoding="utf-8")
    manifest = (PROJECT_ROOT / "Assistant" / "NoiraLimai_Launcher.manifest").read_text(encoding="utf-8")
    exe_path = PROJECT_ROOT / "Assistant" / "NoiraLimai.exe"

    assert 'AssemblyTitle("NoiraLimai")' in launcher_cs
    assert "class NoiraSplashForm" in launcher_cs
    assert "--noira-worker" in launcher_cs
    assert "--noira-splash" in launcher_cs
    assert "[MTAThread]" in launcher_cs
    assert "Py_Main" in launcher_cs
    assert "PerMonitorV2" in manifest
    assert exe_path.exists()
