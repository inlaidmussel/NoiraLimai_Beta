"""Unit-тесты для проверки устранения shell=True, безопасного парсинга команд и переносимых путей."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from shared.process_utils import (
    build_shutdown_args,
    resolve_windows_unquoted_executable,
    run_command_no_shell,
    split_command_args,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_split_command_args_preserves_windows_paths_and_blocks_shell_injection():
    assert split_command_args("ipconfig /all") == ["ipconfig", "/all"]

    quoted = split_command_args(r'"C:\Program Files\My App\tool.exe" --msg "a & b"')
    assert quoted == [r"C:\Program Files\My App\tool.exe", "--msg", "a & b"]

    for dangerous in (
        "ipconfig && calc.exe",
        "whoami || notepad.exe",
        "tasklist | findstr python",
        "ping 127.0.0.1; calc.exe",
        "echo test > out.txt",
        "cmd.exe&calc.exe",
    ):
        with pytest.raises(ValueError):
            split_command_args(dangerous, reject_shell_operators=True)


def test_resolve_unquoted_executable_and_shutdown_validation():
    raw_args = ["C:\\Program", "Files", "(x86)\\Vendor", "App\\uninst.exe", "/SILENT"]
    assert resolve_windows_unquoted_executable(raw_args) == [
        "C:\\Program Files (x86)\\Vendor App\\uninst.exe",
        "/SILENT",
    ]

    assert build_shutdown_args("shutdown /s /t 60") == ["shutdown.exe", "/s", "/t", "60"]
    assert build_shutdown_args("reboot") == ["shutdown.exe", "/r", "/t", "0"]
    assert build_shutdown_args("poweroff") == ["shutdown.exe", "/s", "/t", "0"]

    for bad_cmd in (
        "shutdown /s && calc.exe",
        "shutdown /s /t not_a_number",
        "shutdown /unknown",
        "calc.exe",
    ):
        with pytest.raises(ValueError):
            build_shutdown_args(bad_cmd)


def test_run_command_no_shell_forces_shell_false(monkeypatch):
    recorded = {}

    def fake_run(args, **kwargs):
        recorded["args"] = args
        recorded["kwargs"] = kwargs
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    res = run_command_no_shell("ipconfig /flushdns", timeout=10)

    assert res.stdout == "ok"
    assert recorded["args"] == ["ipconfig", "/flushdns"]
    assert recorded["kwargs"]["shell"] is False
    assert recorded["kwargs"]["timeout"] == 10


def test_no_shell_true_calls_anywhere_in_project_ast():
    import os

    skip_dirs = {
        "__pycache__", ".pytest_cache", ".ruff_cache", "dist", "build",
        ".venv", ".venv_tts", "venv", "models", "voices", "tools",
        "downloaded_youtube", "payload",
    }
    violations = []

    for cur_root, dirnames, filenames in os.walk(PROJECT_ROOT):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs]
        for fname in filenames:
            if not fname.endswith(".py"):
                continue
            py_file = Path(cur_root) / fname
            tree = ast.parse(py_file.read_text(encoding="utf-8", errors="ignore"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    for kw in node.keywords:
                        if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            violations.append(f"{py_file.relative_to(PROJECT_ROOT)}:{node.lineno}")

    assert violations == [], f"Найдены вызовы с shell=True: {violations}"


def test_utilities_manager_env_and_config_path_overrides(monkeypatch, tmp_path):
    assistant_dir = str(PROJECT_ROOT / "Assistant")
    if assistant_dir not in sys.path:
        sys.path.insert(0, assistant_dir)

    import utilities_manager

    fake_cfg = tmp_path / "config.json"
    fake_cfg.write_text(
        json.dumps({"utility_paths": {"ventoy": str(tmp_path / "Ventoy2Disk.exe")}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(utilities_manager, "_BASE_DIR", tmp_path)
    monkeypatch.setattr(utilities_manager, "_CONFIG_FILE", fake_cfg)
    monkeypatch.delenv("NOIRA_TRAFFICMONITOR_PATH", raising=False)
    monkeypatch.delenv("NOIRA_VENTOY_PATH", raising=False)

    assert utilities_manager.get_configured_utility_path("ventoy") == str(tmp_path / "Ventoy2Disk.exe")

    env_exe = str(tmp_path / "TrafficMonitor.exe")
    monkeypatch.setenv("NOIRA_TRAFFICMONITOR_PATH", env_exe)
    assert utilities_manager.get_configured_utility_path("trafficmonitor") == env_exe


def test_voice_engine_local_rvc_path_configurable(monkeypatch, tmp_path):
    discord_dir = str(PROJECT_ROOT / "discordbot")
    if discord_dir not in sys.path:
        sys.path.insert(0, discord_dir)

    import voice_engine

    monkeypatch.delenv("NOIRA_LOCAL_RVC_PATH", raising=False)
    monkeypatch.delenv("APPLIO_PATH", raising=False)
    monkeypatch.setattr(voice_engine, "BOT_DIR", tmp_path)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    assert voice_engine.resolve_local_rvc_path("") == ""
    assert voice_engine.resolve_local_rvc_path(str(tmp_path / "CustomApplio")) == str(tmp_path / "CustomApplio")

    monkeypatch.setenv("NOIRA_LOCAL_RVC_PATH", str(tmp_path / "EnvApplio"))
    assert voice_engine.resolve_local_rvc_path("") == str(tmp_path / "EnvApplio")


def test_app_manager_dynamic_antigravity_and_user_dirs(monkeypatch, tmp_path):
    assistant_dir = str(PROJECT_ROOT / "Assistant")
    if assistant_dir not in sys.path:
        sys.path.insert(0, assistant_dir)

    import app_manager

    monkeypatch.delenv("NOIRA_ANTIGRAVITY_PATH", raising=False)
    local_app = tmp_path / "LocalAppData"
    fake_exe = local_app / "Programs" / "antigravity" / "Antigravity.exe"
    fake_exe.parent.mkdir(parents=True, exist_ok=True)
    fake_exe.write_text("", encoding="utf-8")

    monkeypatch.setenv("LOCALAPPDATA", str(local_app))
    assert Path(app_manager._resolve_antigravity_executable()) == fake_exe

    custom_exe = tmp_path / "Custom" / "Antigravity.exe"
    monkeypatch.setenv("NOIRA_ANTIGRAVITY_PATH", str(custom_exe))
    assert app_manager._resolve_antigravity_executable() == str(custom_exe)

    custom_dl = tmp_path / "CustomDL"
    monkeypatch.setenv("NOIRA_DOWNLOADS_DIR", str(custom_dl))
    dirs = app_manager._get_candidate_download_dirs()
    assert dirs[0] == custom_dl
