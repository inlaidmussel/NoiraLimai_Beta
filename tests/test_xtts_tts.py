"""Тесты локального Coqui XTTS-v2 (конфигурация, SHA-256 WAV-кэш, HTTP-воркер, fallback и UI)."""

from __future__ import annotations

import json
import os
import sys
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = str(PROJECT_ROOT / "Assistant")
DISCORD_DIR = str(PROJECT_ROOT / "discordbot")
for _p in (str(PROJECT_ROOT), ASSISTANT_DIR, DISCORD_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import shared.local_xtts as lx  # noqa: E402


def _write_dummy_wav(path: Path, sample_rate: int = 24000, frames: int = 2400) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x01\x00" * frames)


def test_xtts_config_resolution_from_env_and_settings(monkeypatch, tmp_path):
    for k in list(os.environ.keys()):
        if k.startswith("NOIRA_XTTS_"):
            monkeypatch.delenv(k, raising=False)

    fake_root = tmp_path / "PC_v2.0"
    (fake_root / "Assistant").mkdir(parents=True)
    fake_model = tmp_path / "sandbox" / "xtts_v2"
    fake_model.mkdir(parents=True)
    (fake_model / "config.json").write_text("{}", encoding="utf-8")
    fake_py = tmp_path / "sandbox" / "python.exe"
    fake_py.write_text("", encoding="utf-8")

    (fake_root / ".env").write_text(
        "\n".join(
            [
                "NOIRA_XTTS_ENABLED=1",
                f"NOIRA_XTTS_MODEL_DIR={fake_model}",
                f"NOIRA_XTTS_PYTHON={fake_py}",
                "NOIRA_XTTS_SPEAKER=Nova Hogarth",
                "NOIRA_XTTS_LANGUAGE=ru",
                "NOIRA_XTTS_SPEED=1.15",
                "NOIRA_XTTS_DEVICE=cuda",
            ]
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(lx, "PROJECT_ROOT", fake_root)
    cfg = lx.resolve_xtts_config()
    assert cfg["enabled"] is True
    assert cfg["model_dir"] == str(fake_model)
    assert cfg["python_exe"] == str(fake_py)
    assert cfg["speaker"] == "Nova Hogarth"
    assert cfg["language"] == "ru"
    assert cfg["speed"] == 1.15
    assert cfg["device"] == "cuda"

    # Настройки пользователя из assistant_settings.json переопределяют .env и зажимают speed в 0.5..2.0
    overridden = lx.resolve_xtts_config({"tts_speaker": "Sofia Hellen", "tts_speed": 3.5, "tts_device": "cpu"})
    assert overridden["speaker"] == "Sofia Hellen"
    assert overridden["speed"] == 2.0
    assert overridden["device"] == "cpu"


def test_xtts_wav_cache_hit_miss_and_lru_pruning(tmp_path):
    cache_dir = tmp_path / "tts_cache"
    cache = lx.XttsWavCache(cache_dir=cache_dir, max_entries=10)

    src = tmp_path / "sample.wav"
    _write_dummy_wav(src)

    cached = cache.put(src, "Готово, запустила Spotify.", "Nova Hogarth", "ru", 1.0, "xtts_dir")
    assert cached is not None and cached.exists()

    # Cache HIT при точном совпадении
    hit = cache.get("Готово, запустила Spotify.", "Nova Hogarth", "ru", 1.0, "xtts_dir")
    assert hit == cached

    # Cache MISS при другой скорости или другом голосе
    assert cache.get("Готово, запустила Spotify.", "Nova Hogarth", "ru", 1.25, "xtts_dir") is None
    assert cache.get("Готово, запустила Spotify.", "Sofia Hellen", "ru", 1.0, "xtts_dir") is None

    # Повреждённый (пустой) WAV игнорируется
    corrupt = tmp_path / "bad.wav"
    corrupt.write_bytes(b"bad")
    assert cache.put(corrupt, "Тест", "Nova Hogarth", "ru", 1.0, "xtts_dir") is None

    # Проверка LRU-очистки при превышении max_entries=10
    for i in range(14):
        cache.put(src, f"Фраза номер {i}", "Nova Hogarth", "ru", 1.0, "xtts_dir")
    assert len(list(cache_dir.glob("xtts_*.wav"))) <= 10


def test_xtts_client_uses_cache_and_http_worker(monkeypatch, tmp_path):
    synth_calls: List[dict] = []

    class _MockXttsHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            return

        def do_GET(self):
            if self.path == "/health":
                body = json.dumps({"ok": True, "loaded": True, "device": "cuda", "model_dir": str(model_dir)}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        def do_POST(self):
            if self.path == "/synthesize":
                length = int(self.headers.get("Content-Length", "0") or "0")
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                synth_calls.append(payload)
                _write_dummy_wav(Path(payload["output_path"]))
                body = json.dumps({"ok": True, "device": "cuda"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

    model_dir = tmp_path / "xtts_v2"
    model_dir.mkdir()
    (model_dir / "config.json").write_text("{}", encoding="utf-8")
    fake_py = tmp_path / "python.exe"
    fake_py.write_text("", encoding="utf-8")

    server = ThreadingHTTPServer(("127.0.0.1", 0), _MockXttsHandler)
    port = server.server_address[1]
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()

    try:
        monkeypatch.setenv("NOIRA_XTTS_ENABLED", "1")
        monkeypatch.setenv("NOIRA_XTTS_MODEL_DIR", str(model_dir))
        monkeypatch.setenv("NOIRA_XTTS_PYTHON", str(fake_py))
        monkeypatch.setenv("NOIRA_XTTS_URL", f"http://127.0.0.1:{port}")
        monkeypatch.setenv("NOIRA_XTTS_CACHE_DIR", str(tmp_path / "cache"))
        monkeypatch.setattr(lx, "PROJECT_ROOT", tmp_path)

        client = lx.LocalXttsClient()

        # Первый вызов синтезирует через воркер
        wav1, desc1 = client.synthesize_to_wav("Слушаю вас.", speaker="Nova Hogarth", language="ru", speed=1.0)
        assert wav1 is not None and wav1.exists()
        assert "cuda" in desc1.lower()
        assert len(synth_calls) == 1
        assert synth_calls[0]["speaker"] == "Nova Hogarth"
        assert synth_calls[0]["language"] == "ru"
        assert synth_calls[0]["speed"] == 1.0

        # Повторный вызов той же короткой фразы отдаётся мгновенно из кэша без HTTP-запроса
        wav2, desc2 = client.synthesize_to_wav("Слушаю вас.", speaker="Nova Hogarth", language="ru", speed=1.0)
        assert wav2 is not None and wav2.exists()
        assert "кэш" in desc2.lower()
        assert len(synth_calls) == 1
    finally:
        server.shutdown()
        server.server_close()


def test_settings_manager_and_view_tts_persistence_offscreen(monkeypatch, tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from backend_engine import SettingsManager
    import config_manager as cm_mod
    import settings_view as sv
    from shared.system_event_hub import global_event_hub

    monkeypatch.setattr(global_event_hub, "_system_log_file", tmp_path / "sys.log")
    monkeypatch.setattr(global_event_hub, "_file_handler", None)
    monkeypatch.setattr(global_event_hub, "_root_dir", tmp_path)
    monkeypatch.setattr(cm_mod, "LEGACY_SETTINGS_PATH", tmp_path / "legacy_settings.json")
    monkeypatch.setattr(sv, "list_input_devices", lambda: [])

    mgr = SettingsManager(config_path=tmp_path / "assistant_settings.json")
    defaults = mgr.get_tts_settings()
    assert defaults["tts_engine"] == "xtts_v2"
    assert defaults["tts_speaker"] == "Nova Hogarth"
    assert defaults["tts_language"] == "ru"
    assert defaults["tts_speed"] == 1.0
    assert defaults["tts_device"] == "auto"

    qapp = QApplication.instance() or QApplication([])
    cfg_mgr = cm_mod.ConfigManager(config_path=tmp_path / "config.json")
    view = sv.SettingsMainView(config_mgr=cfg_mgr, settings_mgr=mgr)

    view.tts_speaker_combo.setCurrentText("Sofia Hellen")
    view.tts_speed_slider.setValue(125)
    dev_idx = view.tts_device_combo.findData("cpu")
    view.tts_device_combo.setCurrentIndex(dev_idx)
    view.save_settings()

    view.ram_timer.stop()
    view.live_console._tail_timer.stop()
    view.live_console._status_timer.stop()
    view.close()
    view.deleteLater()
    qapp.processEvents()

    reloaded = SettingsManager(config_path=tmp_path / "assistant_settings.json").get_tts_settings(reload_from_disk=True)
    assert reloaded["tts_enabled"] is True
    assert reloaded["tts_speaker"] == "Sofia Hellen"
    assert reloaded["tts_speed"] == 1.25
    assert reloaded["tts_device"] == "cpu"

    # Отключение озвучки через SettingsMainView сохраняется и сбрасывается дефолтом
    view2 = sv.SettingsMainView(config_mgr=cfg_mgr, settings_mgr=mgr)
    assert view2.tts_enabled_cb.isChecked() is True
    view2.tts_enabled_cb.setChecked(False)
    view2.save_settings()
    assert SettingsManager(config_path=tmp_path / "assistant_settings.json").get_tts_settings(reload_from_disk=True)["tts_enabled"] is False
    view2.ram_timer.stop()
    view2.live_console._tail_timer.stop()
    view2.live_console._status_timer.stop()
    view2.close()
    view2.deleteLater()
    qapp.processEvents()


def test_local_tts_speaker_uses_xtts_and_falls_back(monkeypatch, tmp_path):
    import voice_io

    sample = tmp_path / "out.wav"
    _write_dummy_wav(sample)

    played: List[Path] = []
    edge_calls: List[str] = []

    speaker = voice_io.LocalTTSSpeaker("Готово!", tts_settings={"tts_engine": "xtts_v2"})
    monkeypatch.setattr(
        voice_io.global_xtts_client,
        "synthesize_to_wav",
        lambda text, settings_override=None: (sample, "XTTS-v2 (Nova Hogarth, cuda)"),
    )
    monkeypatch.setattr(speaker, "_play_wav_pcm", lambda p: played.append(p) or True)
    monkeypatch.setattr(speaker, "_speak_edge_tts_with_playback", lambda t: edge_calls.append(t) or True)
    monkeypatch.setattr(speaker, "_speak_sapi", lambda t: edge_calls.append("sapi") or True)

    speaker.run()
    assert played == [sample]
    assert edge_calls == []

    # Fallback: когда XTTS-v2 недоступен -> срабатывает Edge-TTS
    speaker_fb = voice_io.LocalTTSSpeaker("Привет!", tts_settings={"tts_engine": "xtts_v2"})
    monkeypatch.setattr(
        voice_io.global_xtts_client,
        "synthesize_to_wav",
        lambda text, settings_override=None: (None, "unavailable"),
    )
    monkeypatch.setattr(speaker_fb, "_speak_edge_tts_with_playback", lambda t: edge_calls.append(t) or True)
    monkeypatch.setattr(speaker_fb, "_speak_sapi", lambda t: edge_calls.append("sapi") or True)
    speaker_fb.run()
    assert edge_calls == ["Привет!"]


def test_discord_voice_engine_prioritizes_xtts(monkeypatch, tmp_path):
    import asyncio
    import discordbot.voice_engine as ve

    monkeypatch.setattr(ve, "VOICE_CONFIG_FILE", tmp_path / "voice_config.json")

    def _fake_synth(text, *, out_path=None, settings_override=None):
        _write_dummy_wav(Path(out_path))
        return Path(out_path), "XTTS-v2 (Nova Hogarth, cuda)"

    monkeypatch.setattr(ve.global_xtts_client, "is_configured", lambda cfg=None: (True, "ok"))
    monkeypatch.setattr(ve.global_xtts_client, "synthesize_to_wav", _fake_synth)

    engine = ve.VoiceEngine()
    out_wav, desc = asyncio.run(engine.generate_speech("Запустила Spotify."))
    assert out_wav is not None and Path(out_wav).exists()
    assert "XTTS-v2 (Nova Hogarth, cuda)" in desc


def test_voice_assistant_tts_toggle_commands_and_mainwindow_gate(monkeypatch, tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    import app as assistant_app
    import backend_engine as be
    from shared.system_event_hub import global_event_hub

    monkeypatch.setattr(global_event_hub, "_system_log_file", tmp_path / "sys.log")
    monkeypatch.setattr(global_event_hub, "_file_handler", None)
    monkeypatch.setattr(global_event_hub, "_root_dir", tmp_path)

    mgr = be.SettingsManager(config_path=tmp_path / "assistant_settings.json")
    core = be.AssistantAICore(mgr, be.PCActionEngine(), be.TelemetryService())

    # 1. Голосовые/текстовые команды переключения озвучки голосового помощника
    r_off = core.process_query("Ноира, выключи голосового помощника", input_mode="voice")
    assert r_off["intent"] == "VOICE_OUTPUT_OFF"
    assert r_off["action_result"]["tts_enabled"] is False
    assert mgr.get_tts_settings()["tts_enabled"] is False

    r_on = core.process_query("Ноира, включи озвучку", input_mode="voice")
    assert r_on["intent"] == "VOICE_OUTPUT_ON"
    assert r_on["action_result"]["tts_enabled"] is True
    assert mgr.get_tts_settings()["tts_enabled"] is True

    r_off2 = core.process_query("Ноира, не озвучивай в войсе", input_mode="voice")
    assert r_off2["intent"] == "VOICE_OUTPUT_OFF"
    assert mgr.get_tts_settings()["tts_enabled"] is False
    mgr.update_tts_settings(tts_enabled=True)

    # Системный mute и Discord voice не перехватываются
    import ctypes
    keybd_calls = []
    monkeypatch.setattr(ctypes.windll.user32, "keybd_event", lambda *a: keybd_calls.append(a))
    r_mute = core.process_query("Ноира, выключи звук", input_mode="voice")
    assert r_mute["intent"] == "VOLUME_MUTE"
    assert len(keybd_calls) == 2

    monkeypatch.setattr(be.global_discord_service, "join_voice", lambda channel="": (True, "ok"))
    r_ds = core.process_query("Ноира, зайди в войс", input_mode="voice")
    assert r_ds["intent"] == "DISCORD_JOIN"

    # 2. UI переключатель tts_toggle_pill в MainWindow и блокировка озвучки голосовых запросов
    monkeypatch.setattr(assistant_app, "SettingsManager", lambda *a, **kw: mgr)
    monkeypatch.setattr(assistant_app, "load_env_gemini_key", lambda: "")
    monkeypatch.setattr(assistant_app.MainWindow, "_ensure_autorun_registered", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_check_telegram_bot_autostart", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_check_discord_bot_autostart", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_gmail_monitor", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_discord_bot_bridge_watcher", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_telegram_bot_bridge_watcher", lambda self: None)

    qapp = QApplication.instance() or QApplication([])
    win = assistant_app.MainWindow()
    win._ensure_tab_loaded(6)

    tts_calls: List[str] = []
    finished_turns: List[bool] = []
    monkeypatch.setattr(win, "_start_tts_reply", lambda text: tts_calls.append(text))
    monkeypatch.setattr(win, "_finish_voice_turn", lambda: finished_turns.append(True))

    # Пока озвучка включена -> голосовой запрос озвучивается
    assert "Вкл" in win.tts_toggle_pill.text()
    win._last_prompt_was_voice = True
    win._on_ai_response({"intent": "GENERAL_CHAT", "text": "Готово, открыла."})
    assert tts_calls == ["Готово, открыла."]
    assert win._last_prompt_was_voice is False

    # Кликаем переключатель в шапке -> озвучка выключается и синхронизируется с настройками
    win.tts_toggle_pill.click()
    assert "Выкл" in win.tts_toggle_pill.text()
    assert win.settings_view.tts_enabled_cb.isChecked() is False
    assert mgr.get_tts_settings()["tts_enabled"] is False

    # Следующий голосовой запрос выполняется БЕЗ озвучки, но корректно завершает голосовой ход
    tts_calls.clear()
    finished_turns.clear()
    win._last_prompt_was_voice = True
    win._on_ai_response({"intent": "GENERAL_CHAT", "text": "Spotify запущен."})
    assert tts_calls == []
    assert finished_turns == [True]
    assert win._last_prompt_was_voice is False

    # Повторный клик возвращает озвучку
    win.tts_toggle_pill.click()
    assert "Вкл" in win.tts_toggle_pill.text()
    assert win.settings_view.tts_enabled_cb.isChecked() is True
    win._last_prompt_was_voice = True
    win._on_ai_response({"intent": "GENERAL_CHAT", "text": "Снова говорю!"})
    assert tts_calls == ["Снова говорю!"]

    win.close()
    win.deleteLater()
    qapp.processEvents()
