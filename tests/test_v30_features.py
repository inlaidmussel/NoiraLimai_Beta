"""Unit- и UI-тесты функций NoiraLimai v3.0: Limai LLM, балансировка CPU/GPU, YouTube, MP3-плеер, 30+ утилит, 13 программ и FAQ."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import types
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = str(PROJECT_ROOT / "Assistant")
for _p in (str(PROJECT_ROOT), ASSISTANT_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def test_limai_cpu_gpu_balancer_and_pc_tools(tmp_path, monkeypatch):
    from shared import local_llm as ll

    # CPU нагружен, GPU простаивает и хватает VRAM -> GPU (-1)
    d1 = ll.decide_compute_target(cpu_percent=78.0, gpu_percent=12.0, vram_free_mb=2700, vram_total_mb=4096, gpu_name="GTX 1650")
    assert d1.device_mode == "gpu"
    assert d1.n_gpu_layers == -1

    # GPU нагружен игрой (>=60%), CPU свободен -> CPU (0)
    d2 = ll.decide_compute_target(cpu_percent=30.0, gpu_percent=88.0, vram_free_mb=1800, vram_total_mb=4096, gpu_name="GTX 1650")
    assert d2.device_mode == "cpu"
    assert d2.n_gpu_layers == 0

    # Средний свободный VRAM -> hybrid
    d3 = ll.decide_compute_target(cpu_percent=20.0, gpu_percent=20.0, vram_free_mb=1400, vram_total_mb=4096, gpu_name="GTX 1650")
    assert d3.device_mode == "hybrid"
    assert d3.n_gpu_layers > 0

    # Файловые инструменты ПК (поиск, чтение, запись + блокировка секретов и C:\Windows)
    note = tmp_path / "my_report.txt"
    w_res = ll.pc_tool_write_file(str(note), "Отчёт готов v3.0")
    assert w_res["ok"] is True

    s_res = ll.pc_tool_search_files("report", root_dir=str(tmp_path))
    assert s_res["ok"] is True and any("my_report.txt" in m["name"] for m in s_res["matches"])

    r_res = ll.pc_tool_read_file(str(note))
    assert r_res["ok"] is True and "Отчёт готов v3.0" in r_res["content"]

    sec_env = tmp_path / ".env"
    sec_env.write_text("SECRET=123", encoding="utf-8")
    assert ll.pc_tool_read_file(str(sec_env))["ok"] is False
    assert ll.pc_tool_write_file(r"C:\Windows\Temp\bad_test.txt", "x")["ok"] is False

    # Журнал LLM и SystemEventHub фильтр "llm"
    monkeypatch.setattr(ll, "DEFAULT_LLM_LOG_FILE", tmp_path / "llm_calls.log")
    ll.clear_llm_logs()
    ll.record_llm_log(
        engine="Limai",
        device="GPU",
        model="Qwen2.5-3B",
        prompt="привет ноира",
        intent="LIMAI_CHAT",
        elapsed_ms=240,
        tokens_per_sec=32.5,
        status="ok",
        response_preview="Привет!",
    )
    logs = ll.get_llm_logs()
    assert len(logs) == 1
    assert logs[0]["device"] == "GPU" and logs[0]["elapsed_ms"] == 240


def test_backend_limai_assistant_architecture(monkeypatch, tmp_path):
    from backend_engine import AssistantAICore, PCActionEngine, SettingsManager, TelemetryService
    from shared import local_llm as ll

    sm = SettingsManager(config_path=tmp_path / "settings.json")
    sm.update_ai_settings(ai_engine="limai", limai_model_key="qwen2.5-3b-q4_k_m", limai_device_mode="auto")
    core = AssistantAICore(sm, PCActionEngine(), TelemetryService())

    limai_calls = []

    def _fake_limai(query, **_kw):
        limai_calls.append(query)
        if "память" in query.lower():
            return {"ok": True, "mode": "command", "intent": "CLEAN_RAM", "target": "", "value": "", "device": "GPU", "elapsed_ms": 110}
        return {"ok": True, "mode": "answer", "reply": "Советую обновить драйвер.", "device": "CPU", "model": "Qwen2.5-3B", "elapsed_ms": 180, "tok_per_sec": 18.0}

    monkeypatch.setattr(ll.global_limai_engine, "process_user_query", _fake_limai)

    # 1. Быстрая локальная команда НЕ вызывает LLM
    res_local = core.process_query("сделай скриншот", input_mode="text")
    assert res_local["intent"] in ("SCREENSHOT", "TAKE_SCREENSHOT") or limai_calls == []
    assert limai_calls == []

    # 2. Нестандартный запрос идёт в Limai и классифицирует команду
    monkeypatch.setattr(core.action_engine, "clean_ram", lambda: types.SimpleNamespace(success=True, message="Очищено 500 МБ", to_dict=lambda: {"success": True}))
    res_mapped = core.process_query("слушай, что-то подлагивает память", input_mode="text")
    assert res_mapped["intent"] == "CLEAN_RAM"
    assert len(limai_calls) == 1

    # 3. Обычный вопрос/речь идёт в свободный ответ Limai
    res_chat = core.process_query("посоветуй что поделать вечером", input_mode="voice")
    assert res_chat["intent"] == "LIMAI_RESPONSE"
    assert "Советую обновить драйвер." in res_chat["text"]


def test_youtube_downloader_and_mp3_player(monkeypatch, tmp_path):
    import youtube_downloader as ytd
    from local_music_player import LocalMusicPlayerController, LocalPlaylistStore

    assert ytd.DEFAULT_YT_DOWNLOAD_DIR == PROJECT_ROOT / "downloaded_youtube"
    assert ytd.is_valid_youtube_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ") is True
    assert ytd.is_valid_youtube_url("https://youtu.be/dQw4w9WgXcQ") is True
    assert ytd.is_valid_youtube_url("https://example.com/video") is False

    # Mock yt_dlp for MP3 download into tmp_path
    out_file = tmp_path / "Test Track.mp3"

    class _FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=True):
            out_file.write_bytes(b"ID3" + b"\x00" * 64)
            return {"title": "Test Track", "requested_downloads": [{"filepath": str(out_file)}]}

    fake_yt_mod = types.ModuleType("yt_dlp")
    fake_yt_mod.YoutubeDL = _FakeYDL
    monkeypatch.setitem(sys.modules, "yt_dlp", fake_yt_mod)

    res = ytd.download_youtube("https://youtu.be/dQw4w9WgXcQ", fmt="mp3", output_dir=tmp_path)
    assert res["ok"] is True
    assert res["format"] == "mp3"
    assert str(out_file) in res["files"]

    # MP3 player store & remote voice control
    store = LocalPlaylistStore(store_path=tmp_path / "local_playlists.json")
    ok_c, _ = store.create_playlist("YouTube Hits")
    assert ok_c is True
    mp3_2 = tmp_path / "Second Track.mp3"
    mp3_2.write_bytes(b"ID3" + b"\x00" * 32)
    assert store.add_files("YouTube Hits", [str(out_file), str(mp3_2)]) == 2

    ctrl = LocalMusicPlayerController(store=store)
    ctrl._player = None
    ctrl._audio_output = None
    assert ctrl.handle_remote_command("play")[0] is True
    assert ctrl.current_track_title() == "Test Track"
    assert ctrl.handle_remote_command("next")[0] is True
    assert ctrl.current_track_title() == "Second Track"
    assert ctrl.handle_remote_command("volume", 30)[0] is True
    assert store.get_volume() == 30


def test_utilities_30_unique_and_13_essential_apps():
    from utilities_manager import ESSENTIAL_WINDOWS_APPS, UTILITIES_CATALOG

    assert len(UTILITIES_CATALOG) >= 30
    ids = [u.id for u in UTILITIES_CATALOG]
    names = [u.name for u in UTILITIES_CATALOG]
    assert len(ids) == len(set(ids)), "Найдены дубликаты ID утилит!"
    assert len(names) == len(set(names)), "Найдены дубликаты названий утилит!"

    assert len(ESSENTIAL_WINDOWS_APPS) == 13
    ess_names = " ".join(a.name.lower() for a in ESSENTIAL_WINDOWS_APPS)
    for expected in [
        "chrome", "ayugram", "steam", "epic", "spotify",
        "яндекс", "discord", "happ", "logitech", "glidex",
        "ubisoft", "nvidia", "github",
    ]:
        assert expected in ess_names, f"Отсутствует базовая программа: {expected}"


def test_v30_ui_switcher_faq_utilities_and_setup(monkeypatch, tmp_path):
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
    monkeypatch.setattr(assistant_app.MainWindow, "_ensure_autorun_registered", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_check_telegram_bot_autostart", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_check_discord_bot_autostart", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_gmail_monitor", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_discord_bot_bridge_watcher", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_telegram_bot_bridge_watcher", lambda self: None)

    qapp = QApplication.instance() or QApplication([])
    win = assistant_app.MainWindow()
    assert "5.0" in win.windowTitle()
    assert hasattr(win, "btn_engine_limai") and hasattr(win, "btn_engine_gemini")
    # Ленивая загрузка вкладок перед проверкой их виджетов
    win._ensure_tab_loaded(1)
    win._ensure_tab_loaded(6)
    win._ensure_tab_loaded(9)
    assert hasattr(win, "music_player_view")
    assert hasattr(win, "noira_music_view")
    assert hasattr(win, "yandex_music_service")
    assert win.noira_music_view is win.music_player_view
    assert win.music_player_ctrl.ym_service is win.yandex_music_service
    assert win.utilities_view.subtabs_stack.count() == 7
    assert win.settings_view.tab_stack.count() == 4
    assert isinstance(win.settings_view.faq_items, list)
    assert "llm" in win.settings_view.live_console.filter_btns
    sidebar_labels = [name for _b, name, _svg in win.sidebar_btn_registry_full]
    assert "NoiraMusic" in sidebar_labels
    assert "MP3-плеер" not in sidebar_labels
    assert "Интеграции" in sidebar_labels
    assert not hasattr(win, "user_btn")

    win._set_active_ai_engine("limai", show_toast=False)
    assert "Limai" in win.status_badge_lbl.text()
    win._set_active_ai_engine("gemini", show_toast=False)

    win.telemetry_timer.stop()
    win.todo_timer.stop()
    win._gemini_health_timer.stop()
    win.settings_view.live_console._tail_timer.stop()
    win.settings_view.live_console._status_timer.stop()
    win.settings_view.ram_timer.stop()
    win.close()
    global_event_hub.clear()
    qapp.processEvents()

    # Проверка опционального компонента limai_llm в NoiraLimai_Setup.exe
    setup_exe = PROJECT_ROOT / "NoiraLimai_Setup.exe"
    proc = subprocess.run(
        [str(setup_exe), "--check", "--json", f"--dir={PROJECT_ROOT}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=45,
        check=False,
    )
    assert proc.returncode == 0
    keys = {c["key"] for c in json.loads(proc.stdout.strip())["components"]}
    assert "limai_llm" in keys


def test_noiramusic_backend_intents_discord_guard_and_mp3_control(monkeypatch, tmp_path):
    import backend_engine as be_mod
    import local_music_player as lmp

    sm = be_mod.SettingsManager(config_path=tmp_path / "settings.json")
    core = be_mod.AssistantAICore(sm, be_mod.PCActionEngine(), be_mod.TelemetryService())

    calls = []

    class _FakeCtrl:
        def start_wave(self):
            calls.append(("start_wave",))
            return True, "Волна запущена"

        def like_current_track(self):
            calls.append(("like",))
            return True, "Лайк поставлен"

        def dislike_and_skip_current_track(self):
            calls.append(("dislike",))
            return True, "Дизлайк и пропуск"

        def handle_remote_command(self, action, value=None):
            calls.append(("remote", action, value))
            return True, f"ok:{action}:{value}"

    fake_ctrl = _FakeCtrl()
    monkeypatch.setattr(lmp, "get_global_local_player", lambda: fake_ctrl)

    r_wave = core._process_v30_intent("включи мою волну", "включи мою волну")
    assert r_wave["intent"] == "MP3_PLAYER"
    assert r_wave["action_result"]["success"] is True

    r_nm = core._process_v30_intent("включи noiramusic", "включи noiramusic")
    assert r_nm["intent"] == "MP3_PLAYER"

    r_like = core._process_v30_intent("лайк треку", "лайк треку")
    assert r_like["intent"] == "MP3_PLAYER"

    r_dislike = core._process_v30_intent("дизлайк треку", "дизлайк треку")
    assert r_dislike["intent"] == "MP3_PLAYER"

    r_skip = core._process_v30_intent("пропусти трек", "пропусти трек")
    assert r_skip["intent"] == "MP3_PLAYER"

    # Discord playlist guard must exempt NoiraMusic / Моя волна
    assert core._process_discord_intent("запусти плейлист моя волна", "запусти плейлист моя волна") is None
    assert core._process_discord_intent("включи плейлист noiramusic", "включи плейлист noiramusic") is None

    # MP3_CONTROL via Limai JSON command supports wave, like, dislike, mute
    for tgt in ("wave", "like", "dislike", "mute:false"):
        res_cmd = core._dispatch_llm_mapped_command("MP3_CONTROL", tgt, "", tgt, tgt)
        assert res_cmd["intent"] == "MP3_PLAYER"
        assert res_cmd["action_result"]["success"] is True

    assert ("start_wave",) in calls
    assert ("like",) in calls
    assert calls.count(("dislike",)) == 2
    assert ("remote", "wave", None) in calls
    assert ("remote", "like", None) in calls
    assert ("remote", "dislike", None) in calls
    assert ("remote", "mute", False) in calls
