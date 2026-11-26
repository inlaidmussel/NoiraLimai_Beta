"""Тесты новых команд v2.0: музыка в ДС, температура CPU/GPU, время, погода/градусы и выбор Telegram/AyuGram."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = str(PROJECT_ROOT / "Assistant")
for _p in (str(PROJECT_ROOT), ASSISTANT_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def test_discord_music_stop_play_track_and_volume_commands(monkeypatch, tmp_path):
    import backend_engine as be

    mgr = be.SettingsManager(config_path=tmp_path / "assistant_settings.json")
    core = be.AssistantAICore(mgr, be.PCActionEngine(), be.TelemetryService())

    calls: List[tuple] = []
    monkeypatch.setattr(be.global_discord_service, "stop_music", lambda: (calls.append(("stop",)) or True, "Музыка остановлена"))
    monkeypatch.setattr(be.global_discord_service, "resume_music", lambda: (calls.append(("resume",)) or True, "Возобновлено"))
    monkeypatch.setattr(be.global_discord_service, "play_music", lambda q: (calls.append(("play", q)) or True, f"Играет {q}"))
    monkeypatch.setattr(be.global_discord_service, "set_volume", lambda v: (calls.append(("volume", v)) or True, f"Громкость: {v}%"))

    r_stop1 = core.process_query("Ноира, останови музыку в дс", input_mode="voice")
    assert r_stop1["intent"] == "DISCORD_STOP"

    r_stop2 = core.process_query("Ноира, останови музыку", input_mode="voice")
    assert r_stop2["intent"] == "DISCORD_STOP"

    r_resume = core.process_query("Ноира, включи трек", input_mode="voice")
    assert r_resume["intent"] == "DISCORD_RESUME"

    r_play = core.process_query("Ноира, включи трек Комета", input_mode="voice")
    assert r_play["intent"] == "DISCORD_PLAY"

    r_vol = core.process_query("Ноира, громкость музыки 42", input_mode="voice")
    assert r_vol["intent"] == "DISCORD_VOLUME"
    assert "42%" in r_vol["text"]

    r_vol_clamp = core.process_query("громкость музыки 150", input_mode="text")
    assert r_vol_clamp["intent"] == "DISCORD_VOLUME"

    assert calls == [
        ("stop",),
        ("stop",),
        ("resume",),
        ("play", "Комета"),
        ("volume", 42),
        ("volume", 100),
    ]


def test_system_cpu_gpu_temperature_and_time_commands(monkeypatch, tmp_path):
    import backend_engine as be

    mgr = be.SettingsManager(config_path=tmp_path / "assistant_settings.json")
    tel = be.TelemetryService()
    fake_snap = be.TelemetrySnapshot(
        cpu_percent=24.0,
        cpu_freq_mhz=3850.0,
        ram_total_mb=16384,
        ram_used_mb=8192,
        ram_free_mb=8192,
        ram_percent=50.0,
        disk_c_total_gb=500.0,
        disk_c_used_gb=250.0,
        disk_c_free_gb=250.0,
        disk_c_percent=50.0,
        uptime_seconds=7200.0,
        process_count=120,
        timestamp="12:00:00",
        gpu_percent=18.0,
        gpu_name="NVIDIA GeForce GTX 1650",
        gpu_temp_c=57.0,
        gpu_mem_used_mb=1024,
        gpu_mem_total_mb=4096,
        cpu_temp_c=49.0,
    )
    monkeypatch.setattr(tel, "get_snapshot", lambda: fake_snap)
    core = be.AssistantAICore(mgr, be.PCActionEngine(), tel)

    # Не должны открывать браузер или улетать в погоду
    opened_urls = []
    monkeypatch.setattr("webbrowser.open", lambda url, **kw: opened_urls.append(url) or True)

    r_cpu = core.process_query("Ноира, температура процессора", input_mode="voice")
    assert r_cpu["intent"] == "CPU_TEMPERATURE"
    assert "49" in r_cpu["text"]

    r_gpu = core.process_query("Ноира, температура видеокарты", input_mode="voice")
    assert r_gpu["intent"] == "GPU_TEMPERATURE"
    assert "57" in r_gpu["text"]

    r_time = core.process_query("Ноира, время", input_mode="voice")
    assert r_time["intent"] == "CURRENT_TIME"
    assert "Сейчас " in r_time["text"]

    assert opened_urls == []


def test_weather_temp_only_vs_full_weather_with_wind(monkeypatch, tmp_path):
    import backend_engine as be
    from weather_service import CityWeatherDTO

    mgr = be.SettingsManager(config_path=tmp_path / "assistant_settings.json")
    core = be.AssistantAICore(mgr, be.PCActionEngine(), be.TelemetryService())

    dto = CityWeatherDTO(
        ru_name="Москва",
        en_name="Moscow",
        temp_c=-3,
        condition="небольшой дождь",
        emoji="🌦️",
        is_day=True,
        formatted_temp="-3°C",
        wind_speed_ms=6.4,
    )
    monkeypatch.setattr(core.weather_service, "get_weather_for_query", lambda q=None: dto)

    # «температура на улице» -> только градусы (без ветра и дождя)
    r_temp = core.process_query("Ноира, температура на улице", input_mode="voice")
    assert r_temp["intent"] == "WEATHER_TEMP_ONLY"
    assert r_temp["text"].strip() == "-3°C."
    assert "дождь" not in r_temp["text"].lower()
    assert "вет" not in r_temp["text"].lower()

    # «погода» -> градус, осадки и ветер (ветрено)
    r_full_voice = core.process_query("Ноира, погода", input_mode="voice")
    assert r_full_voice["intent"] == "WEATHER"
    assert "-3°C" in r_full_voice["text"]
    assert "небольшой дождь" in r_full_voice["text"]
    assert "ветрено" in r_full_voice["text"]

    r_full_text = core.process_query("погода", input_mode="text")
    assert r_full_text["intent"] == "WEATHER"
    assert "6 м/с" in r_full_text["text"]


def test_telegram_client_preference_and_settings_view_offscreen(monkeypatch, tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    import backend_engine as be
    import config_manager as cm_mod
    import settings_view as sv
    from shared.system_event_hub import global_event_hub

    monkeypatch.setattr(global_event_hub, "_system_log_file", tmp_path / "sys.log")
    monkeypatch.setattr(global_event_hub, "_file_handler", None)
    monkeypatch.setattr(global_event_hub, "_root_dir", tmp_path)
    monkeypatch.setattr(cm_mod, "LEGACY_SETTINGS_PATH", tmp_path / "legacy_settings.json")
    monkeypatch.setattr(sv, "list_input_devices", lambda: [])

    mgr = be.SettingsManager(config_path=tmp_path / "assistant_settings.json")
    assert mgr.get_telegram_client() == "telegram"

    qapp = QApplication.instance() or QApplication([])
    cfg_mgr = cm_mod.ConfigManager(config_path=tmp_path / "config.json")
    view = sv.SettingsMainView(config_mgr=cfg_mgr, settings_mgr=mgr)

    ayu_idx = view.tg_client_combo.findData("ayugram")
    assert ayu_idx >= 0
    view.tg_client_combo.setCurrentIndex(ayu_idx)
    view.save_settings()

    view.ram_timer.stop()
    view.live_console._tail_timer.stop()
    view.live_console._status_timer.stop()
    view.close()
    view.deleteLater()
    qapp.processEvents()

    reloaded_mgr = be.SettingsManager(config_path=tmp_path / "assistant_settings.json")
    assert reloaded_mgr.get_telegram_client(reload_from_disk=True) == "ayugram"

    core = be.AssistantAICore(reloaded_mgr, be.PCActionEngine(), be.TelemetryService())
    launched: List[str] = []
    monkeypatch.setattr(core.app_controller, "launch", lambda t: (launched.append(t) or True, f"Запущен {t}"))

    r_open = core.process_query("Ноира, открой телеграм", input_mode="voice")
    assert r_open["intent"] == "LAUNCH_APP"
    assert launched == ["аюграм"]

    # Обратно переключаем на стандартный Telegram Desktop -> открывает телеграм
    reloaded_mgr.update_telegram_client("telegram")
    launched.clear()
    r_open_tg = core.process_query("Ноира, открой телеграм", input_mode="voice")
    assert r_open_tg["intent"] == "LAUNCH_APP"
    assert launched == ["телеграм"]
