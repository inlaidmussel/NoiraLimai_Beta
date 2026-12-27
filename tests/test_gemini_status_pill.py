"""Unit- и UI-тесты зависимости индикатора шапки NoiraLimai от работы Gemini API Key."""

from __future__ import annotations

import os
import sys
import types
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = str(PROJECT_ROOT / "Assistant")
if ASSISTANT_DIR not in sys.path:
    sys.path.insert(0, ASSISTANT_DIR)


def test_classify_gemini_error_variants():
    import app_helpers

    assert app_helpers.classify_gemini_error("API key not valid. Please pass a valid API key.")[0] == "invalid_key"
    assert app_helpers.classify_gemini_error("403 PERMISSION_DENIED")[0] == "invalid_key"
    assert app_helpers.classify_gemini_error("429 RESOURCE_EXHAUSTED: QUOTA_EXCEEDED")[0] == "quota"
    assert app_helpers.classify_gemini_error("HTTPSConnectionPool: Read timed out")[0] == "error"


def test_probe_gemini_api_key_no_key_short_and_mocked_client(monkeypatch):
    import app_helpers

    assert app_helpers.probe_gemini_api_key("")[0] == "no_key"
    assert app_helpers.probe_gemini_api_key("your_gemini_api_key_here")[0] == "no_key"
    assert app_helpers.probe_gemini_api_key("short_key")[0] == "invalid_key"

    class _FakeModelsOK:
        def list(self, config=None):
            return iter(["models/gemini-2.5-flash"])

    class _FakeClientOK:
        def __init__(self, api_key):
            self.api_key = api_key
            self.models = _FakeModelsOK()

    fake_google = types.ModuleType("google")
    fake_genai = types.ModuleType("google.genai")
    fake_genai.Client = _FakeClientOK
    fake_google.genai = fake_genai
    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai)

    state, _ = app_helpers.probe_gemini_api_key("AIzaSyDummyValidLookingKey1234567890")
    assert state == "ready"

    class _FakeModelsQuota:
        def list(self, config=None):
            raise RuntimeError("429 RESOURCE_EXHAUSTED")

    class _FakeClientQuota:
        def __init__(self, api_key):
            self.models = _FakeModelsQuota()

    fake_genai.Client = _FakeClientQuota
    state_q, _ = app_helpers.probe_gemini_api_key("AIzaSyDummyValidLookingKey1234567890")
    assert state_q == "quota"


def test_load_env_gemini_key_respects_enabled_flag_and_placeholders(monkeypatch, tmp_path):
    import app_helpers
    from integrations_manager import IntegrationsManager

    cfg_file = tmp_path / "integrations_config.json"
    mgr = IntegrationsManager(config_path=cfg_file)
    env_file = tmp_path / ".env"
    root_env_file = tmp_path / "root.env"
    monkeypatch.setattr(app_helpers, "ENV_PATH", env_file)
    monkeypatch.setattr(app_helpers, "ROOT_ENV_PATH", root_env_file)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    import integrations_manager
    monkeypatch.setattr(integrations_manager, "global_integrations_mgr", mgr)

    # Когда ключ задан и включён -> возвращается из конфига
    mgr.update_gemini("AIzaSyConfiguredKey1234567890", enabled=True, auto_save=True)
    assert app_helpers.load_env_gemini_key() == "AIzaSyConfiguredKey1234567890"

    # Когда ключ сохранён, но интеграция выключена -> возвращает ""
    mgr.update_gemini("AIzaSyConfiguredKey1234567890", enabled=False, auto_save=True)
    env_file.write_text("GEMINI_API_KEY=AIzaSyShouldNotLeakWhenDisabled123\n", encoding="utf-8")
    assert app_helpers.load_env_gemini_key() == ""

    # Когда в конфиге пусто, шаблон игнорируется, рабочий ключ из .env подхватывается
    mgr.update_gemini("", enabled=False, auto_save=True)
    env_file.write_text("GEMINI_API_KEY=your_gemini_api_key_here\n", encoding="utf-8")
    assert app_helpers.load_env_gemini_key() == ""
    env_file.write_text("GEMINI_API_KEY=AIzaSyRealEnvFallbackKey12345678\n", encoding="utf-8")
    assert app_helpers.load_env_gemini_key() == "AIzaSyRealEnvFallbackKey12345678"


def test_status_pill_reflects_gemini_states_offscreen(monkeypatch, tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    import app as assistant_app
    from backend_engine import SettingsManager
    from shared.system_event_hub import global_event_hub

    iso_settings = SettingsManager(config_path=tmp_path / "assistant_settings.json")
    monkeypatch.setattr(assistant_app, "SettingsManager", lambda *a, **kw: iso_settings)
    monkeypatch.setattr(global_event_hub, "_system_log_file", tmp_path / "sys.log")
    monkeypatch.setattr(global_event_hub, "_file_handler", None)
    monkeypatch.setattr(global_event_hub, "_root_dir", tmp_path)
    monkeypatch.setattr(assistant_app, "load_env_gemini_key", lambda: "")

    qapp = QApplication.instance() or QApplication([])
    # Подменяем фоновые таймеры/потоки MainWindow, чтобы проверить только header pill без побочных эффектов
    monkeypatch.setattr(assistant_app.MainWindow, "_ensure_autorun_registered", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_check_telegram_bot_autostart", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_check_discord_bot_autostart", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_gmail_monitor", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_discord_bot_bridge_watcher", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_telegram_bot_bridge_watcher", lambda self: None)

    win = assistant_app.MainWindow()
    assert win.status_badge_lbl.text() == "Система активна | Нет Gemini ключа"

    win._apply_gemini_status_pill("ready", "OK")
    assert win.status_badge_lbl.text() == "Система активна | AI Ready"
    assert win.status_dot._color.name().lower() == "#10b981"

    win._apply_gemini_status_pill("invalid_key", "Bad key")
    assert win.status_badge_lbl.text() == "Система активна | Неверный Gemini ключ"
    assert win.status_dot._color.name().lower() == "#ef4444"

    win._on_ai_response({"text": "fallback", "intent": "GENERAL_CHAT", "gemini_status": "quota", "gemini_error": "429"})
    assert win.status_badge_lbl.text() == "Система активна | Лимит Gemini (429)"
    assert win.status_dot._color.name().lower() == "#f59e0b"

    win.telemetry_timer.stop()
    win.todo_timer.stop()
    win._gemini_health_timer.stop()
    if getattr(win, "settings_view", None) is not None:
        win.settings_view.live_console._tail_timer.stop()
        win.settings_view.live_console._status_timer.stop()
        win.settings_view.ram_timer.stop()
    win.close()
    global_event_hub.clear()
    qapp.processEvents()
