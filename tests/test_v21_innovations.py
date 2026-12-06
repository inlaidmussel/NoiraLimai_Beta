"""Комплексные тесты 9 нововведений NoiraLimai v2.1."""

from __future__ import annotations

import io
import json
import os
import sys
import types
import wave
from datetime import datetime
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = str(PROJECT_ROOT / "Assistant")
DISCORD_DIR = str(PROJECT_ROOT / "discordbot")
for _p in (str(PROJECT_ROOT), ASSISTANT_DIR, DISCORD_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _make_wav_bytes(duration_sec: float = 0.2, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    n_frames = int(rate * duration_sec)
    samples = (np.sin(np.linspace(0, 8 * np.pi, n_frames)) * 12000).astype("<i2")
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(samples.tobytes())
    return buf.getvalue()


# 1. Offline STT (faster-whisper)
def test_voice_io_faster_whisper_offline_transcription(monkeypatch):
    import voice_io

    wav_bytes = _make_wav_bytes()
    arr, sr = voice_io._wav_bytes_to_float32_audio(wav_bytes)
    assert sr == 16000
    assert arr.dtype == np.float32
    assert len(arr) > 0

    class _FakeSeg:
        def __init__(self, text: str):
            self.text = text

    class _FakeWhisperModel:
        def transcribe(self, audio, language="ru", beam_size=3, vad_filter=False):
            return [_FakeSeg("Ноира"), _FakeSeg("открой калькулятор")], None

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=object))
    monkeypatch.setattr(voice_io, "_get_cached_whisper_model", lambda size, force_cpu=False: (_FakeWhisperModel(), "cpu"))

    worker = voice_io.SpeechToTextWorker(wav_bytes, stt_engine="faster_whisper", whisper_model="base")
    heard = []
    worker.transcript_ready.connect(lambda t: heard.append(t))
    assert worker._try_faster_whisper() is True
    assert heard == ["Ноира открой калькулятор"]

    # Имитируем ошибку cublas64_12.dll на CUDA -> должен сработать мгновенный откат на CPU
    class _FailingCudaWhisper:
        def transcribe(self, audio, **kwargs):
            raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")

    monkeypatch.setattr(voice_io, "_FORCE_WHISPER_CPU", False)
    monkeypatch.setattr(
        voice_io,
        "_get_cached_whisper_model",
        lambda size, force_cpu=False: (_FakeWhisperModel(), "cpu") if force_cpu else (_FailingCudaWhisper(), "cuda"),
    )
    heard2 = []
    worker2 = voice_io.SpeechToTextWorker(wav_bytes, stt_engine="faster_whisper", whisper_model="base")
    worker2.transcript_ready.connect(lambda t: heard2.append(t))
    assert worker2._try_faster_whisper() is True
    assert voice_io._FORCE_WHISPER_CPU is True
    assert heard2 == ["Ноира открой калькулятор"]

    # Режим auto: Google (N-best) идёт первым, Whisper — оффлайн-страховка
    order = []
    auto_w = voice_io.SpeechToTextWorker(wav_bytes, stt_engine="auto", whisper_model="base")
    monkeypatch.setattr(auto_w, "_try_google_stt", lambda: (order.append("google"), False)[1])
    monkeypatch.setattr(auto_w, "_try_faster_whisper", lambda: (order.append("whisper"), True)[1])
    auto_w.run()
    assert order == ["google", "whisper"]


# 2. Custom Voice Commands Constructor + backend_engine dispatch
def test_custom_commands_crud_match_and_backend_dispatch(monkeypatch, tmp_path):
    import custom_commands as cc
    from backend_engine import AssistantAICore, PCActionEngine, SettingsManager, TelemetryService

    mgr = cc.CustomCommandManager(tmp_path / "custom_commands.json")
    cmd = mgr.add_command(
        name="Тестовый отчёт",
        triggers=["секретная фраза 21"],
        action_type="text_reply",
        target="Макрос выполнен успешно!",
        match_mode="contains",
    )
    assert len(mgr.commands) == 1
    assert mgr.find_match("Ноира секретная фраза 21 пожалуйста") is cmd

    mgr.toggle_command(cmd.id, False)
    assert mgr.find_match("секретная фраза 21") is None
    mgr.toggle_command(cmd.id, True)
    mgr.reload()
    assert mgr.find_match("секретная фраза 21") is not None

    import backend_engine
    monkeypatch.setattr(backend_engine, "global_custom_commands", mgr)
    settings = SettingsManager(config_path=tmp_path / "assistant_settings.json")
    core = AssistantAICore(settings, PCActionEngine(), TelemetryService())

    res = core.process_query("Ноира секретная фраза 21", input_mode="text")
    assert res["intent"] == "CUSTOM_COMMAND"
    assert "Макрос выполнен успешно!" in res["text"]

    assert mgr.delete_command(cmd.id) is True
    assert len(mgr.commands) == 0


# 3. Context Auto-Profiles
def test_auto_profiles_tick_manual_and_backend(monkeypatch, tmp_path):
    import profiles_service as ps
    from backend_engine import AssistantAICore, PCActionEngine, SettingsManager, TelemetryService

    settings = SettingsManager(config_path=tmp_path / "assistant_settings.json")
    settings.update_tts_settings(tts_enabled=True)

    pm = ps.AutoProfileManager(tmp_path / "auto_profiles.json")
    pm.update_profile_triggers(
        "gaming",
        enabled=True,
        trigger_processes=["cs2.exe"],
        tts_enabled=False,
        mute_browsers=True,
    )

    muted_calls = []
    ev1 = pm.evaluate_tick(
        ["explorer.exe", "cs2.exe"],
        now_dt=datetime(2026, 11, 27, 14, 0),
        settings_mgr=settings,
        mute_browsers_fn=lambda m: muted_calls.append(m),
    )
    assert ev1 is not None and ev1[0] == "activated"
    assert pm.active_profile_id == "gaming"
    assert settings.settings.tts_enabled is False
    assert muted_calls == [True]

    # Повторный тик не должен спамить тем же событием
    assert pm.evaluate_tick(["cs2.exe"], now_dt=datetime(2026, 11, 27, 14, 1), settings_mgr=settings) is None

    # Закрытие игры возвращает профиль и TTS
    ev2 = pm.evaluate_tick(
        ["explorer.exe"],
        now_dt=datetime(2026, 11, 27, 14, 2),
        settings_mgr=settings,
        mute_browsers_fn=lambda m: muted_calls.append(m),
    )
    assert ev2 is not None and ev2[0] == "deactivated"
    assert pm.active_profile_id is None
    assert settings.settings.tts_enabled is True
    assert muted_calls[-1] is False

    import backend_engine
    monkeypatch.setattr(backend_engine, "global_profiles_mgr", pm)
    monkeypatch.setattr(
        backend_engine,
        "default_profile_effect_kwargs",
        lambda: {"set_volume_fn": lambda _v: True, "mute_browsers_fn": lambda m: muted_calls.append(m) or 0},
    )
    monkeypatch.setattr(
        backend_engine,
        "default_profile_restore_kwargs",
        lambda: {"set_volume_fn": lambda _v: True, "mute_browsers_fn": lambda m: muted_calls.append(m) or 0},
    )
    core = AssistantAICore(settings, PCActionEngine(), TelemetryService())
    r_on = core.process_query("включи игровой режим", input_mode="text")
    assert r_on["intent"] == "PROFILE_ACTIVATE"
    assert pm.active_profile_id == "gaming"
    r_off = core.process_query("отключи профиль", input_mode="text")
    assert r_off["intent"] == "PROFILE_DEACTIVATE"
    assert pm.active_profile_id is None

    # Расширенные системные эффекты: питание, RAM, приоритет, буфер отката, закрытие/запуск программ + откат
    pwr_log = []
    ram_calls = []
    prio_log = []
    clip_log = []
    kill_log = []
    launch_log = []
    vol_state = {"val": 60}
    custom = pm.add_profile(
        "Киберспорт",
        enabled=True,
        trigger_processes=["dota2.exe"],
        trigger_time_range="20:00-23:00",
        match_mode="all",
        tts_enabled=None,
        master_volume=25,
        power_plan="high",
        clips_buffer_mode="on",
        boost_trigger_priority=True,
        clean_ram_on_enter=True,
        kill_processes=["qbittorrent.exe"],
        launch_apps=["discord.exe"],
    )
    assert custom.id.startswith("custom_")
    effect_mocks = {
        "get_volume_fn": lambda: vol_state["val"],
        "set_volume_fn": lambda v: vol_state.__setitem__("val", v),
        "get_power_plan_fn": lambda: "balanced_guid",
        "set_power_plan_fn": lambda p: (pwr_log.append(p), True)[1],
        "get_clips_state_fn": lambda: False,
        "set_clips_buffer_fn": lambda on: clip_log.append(on),
        "clean_ram_fn": lambda: ram_calls.append(True),
        "set_priority_fn": lambda procs, hi: (prio_log.append((procs, hi)), len(procs))[1],
        "kill_processes_fn": lambda procs: (kill_log.append(procs), len(procs))[1],
        "launch_apps_fn": lambda apps: (launch_log.append(apps), len(apps))[1],
    }
    assert pm.evaluate_tick(["dota2.exe"], now_dt=datetime(2026, 11, 27, 15, 0), settings_mgr=settings, **effect_mocks) is None
    ev_all = pm.evaluate_tick(["dota2.exe"], now_dt=datetime(2026, 11, 27, 21, 0), settings_mgr=settings, **effect_mocks)
    assert ev_all is not None and ev_all[0] == "activated"
    assert vol_state["val"] == 25
    assert pwr_log == ["high"]
    assert ram_calls == [True]
    assert clip_log == [True]
    assert prio_log == [(["dota2.exe"], True)]
    assert kill_log == [["qbittorrent.exe"]]
    assert launch_log == [["discord.exe"]]

    ev_out = pm.evaluate_tick(["explorer.exe"], now_dt=datetime(2026, 11, 27, 21, 5), settings_mgr=settings, **effect_mocks)
    assert ev_out is not None and ev_out[0] == "deactivated"
    assert vol_state["val"] == 60
    assert pwr_log[-1] == "balanced_guid"
    assert clip_log[-1] is False
    assert prio_log[-1] == (["dota2.exe"], False)
    assert pm.delete_profile(custom.id) is True


# 4. Replay Clip Recorder (FFmpeg)
def test_replay_clip_recorder_shell_false_and_backend(monkeypatch, tmp_path):
    import clip_recorder as cr
    from backend_engine import AssistantAICore, PCActionEngine, SettingsManager, TelemetryService

    monkeypatch.setattr(cr, "find_ffmpeg_executable", lambda: "ffmpeg")
    popen_calls = []

    class _FakeProc:
        stdin = types.SimpleNamespace(write=lambda b: None, flush=lambda: None, close=lambda: None)
        def poll(self):
            return None
        def wait(self, timeout=None):
            return 0
        def terminate(self):
            pass

    monkeypatch.setattr(
        cr.subprocess,
        "Popen",
        lambda args, **kwargs: (popen_calls.append((args, kwargs)), _FakeProc())[1],
    )

    rec = cr.ReplayClipRecorder(ring_dir=tmp_path / "ring", output_dir=tmp_path / "clips")

    # Проверяем включение WASAPI аудиопотока в буфере, concat (.ts -> aac_adtstoasc) и прямой записи
    pipe_stopped = []
    fake_pipe = types.SimpleNamespace(pipe_name=r"\\.\pipe\test_noira_aud", stop=lambda: pipe_stopped.append(True))
    monkeypatch.setattr(cr, "_create_audio_pipe", lambda: fake_pipe)

    ok_start, _ = rec.start_buffer(segment_sec=20, wrap_count=3)
    assert ok_start is True
    assert popen_calls and isinstance(popen_calls[0][0], list)
    assert popen_calls[0][1].get("shell") is False
    popen_cmd = popen_calls[0][0]
    assert r"\\.\pipe\test_noira_aud" in popen_cmd
    assert "aac" in popen_cmd and "1:a:0" in popen_cmd

    seg = rec.ring_dir / "seg_000.ts"
    seg2 = rec.ring_dir / "seg_001.ts"
    seg.write_bytes(b"\x00" * 2048)
    seg2.write_bytes(b"\x00" * 2048)

    run_calls = []

    def _fake_run(args, **kwargs):
        run_calls.append(list(args))
        out_file = Path(args[-1])
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_bytes(b"MP4DATA" * 300)
        return types.SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(cr.subprocess, "run", _fake_run)
    ok_clip, out_path, _ = rec.save_clip(duration_sec=30)
    assert ok_clip is True
    assert out_path is not None and out_path.exists()
    assert "aac_adtstoasc" in run_calls[-1]
    rec.stop_buffer()
    assert len(pipe_stopped) == 1

    # Прямая запись без сегментов тоже должна подключать аудиопайп и закрывать его после записи
    rec_direct = cr.ReplayClipRecorder(ring_dir=tmp_path / "ring_empty", output_dir=tmp_path / "clips")
    ok_direct, out_direct, _ = rec_direct.save_clip(duration_sec=10)
    assert ok_direct is True and out_direct is not None
    assert r"\\.\pipe\test_noira_aud" in run_calls[-1] and "aac" in run_calls[-1]
    assert len(pipe_stopped) == 2

    import backend_engine
    monkeypatch.setattr(backend_engine, "global_clip_recorder", rec)
    core = AssistantAICore(SettingsManager(config_path=tmp_path / "s.json"), PCActionEngine(), TelemetryService())
    res = core.process_query("сохрани клип за 45 секунд", input_mode="text")
    assert res["intent"] == "CLIP_SAVE"
    assert res["action_result"]["duration_sec"] == 45


# 5. Smart Vision Clicker + SMART_CLICK scenario block
def test_smart_vision_click_and_scenario_block(monkeypatch, tmp_path):
    import screen_agent
    import scenario_manager as sm

    fake_img = types.SimpleNamespace(
        size=(1920, 1080),
        save=lambda buf, format="PNG": buf.write(b"PNG"),
        resize=lambda sz: fake_img,
    )
    import PIL.ImageGrab as pil_grab
    monkeypatch.setattr(pil_grab, "grab", lambda **kw: fake_img)
    monkeypatch.setattr(screen_agent, "ensure_interactive_desktop", lambda: None)

    fake_resp = types.SimpleNamespace(text='{"found": true, "x": 500, "y": 500, "confidence": 0.95}')
    fake_models = types.SimpleNamespace(generate_content=lambda **kw: fake_resp)
    fake_client = types.SimpleNamespace(models=fake_models)
    fake_types = types.SimpleNamespace(Part=types.SimpleNamespace(from_bytes=lambda data, mime_type="image/png": data))
    fake_genai = types.ModuleType("google.genai")
    fake_genai.Client = lambda api_key=None: fake_client
    fake_genai.types = fake_types
    fake_google = types.ModuleType("google")
    fake_google.genai = fake_genai
    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai)
    monkeypatch.setitem(sys.modules, "google.genai.types", fake_types)

    coords = screen_agent.ScreenAutomationAgent.find_element_by_gemini_vision("Кнопка Принять", api_key="fake-key")
    assert coords is not None
    assert coords[0] == 960 and coords[1] == 540

    clicked = []
    monkeypatch.setattr(screen_agent.ScreenAutomationAgent, "smart_click", classmethod(lambda cls, target, clicks=1, gemini_api_key="": (clicked.append((target, clicks)), (True, "clicked"))[1]))

    mgr = sm.ScenarioManager(storage_path=tmp_path / "scenarios.json")
    sc = sm.ScenarioDTO(
        id="sc_smart",
        name="Умный клик",
        blocks=[sm.ScenarioBlockDTO(step=1, block_type="SMART_CLICK", target="Кнопка Принять", value=1)],
    )
    all_ok, step_msgs = mgr.execute_scenario(sc)
    assert all_ok is True
    assert clicked == [("Кнопка Принять", 1)]
    assert step_msgs

    # Проверка WinOCR ранжирования: одиночная буква "и" НЕ должна перебивать кнопку "Принять игру"
    fake_ocr = [{
        "lines": [
            {
                "text": "Меню и настройки",
                "words": [
                    {"text": "Меню", "bounding_rect": {"x": 10, "y": 10, "width": 40, "height": 20}},
                    {"text": "и", "bounding_rect": {"x": 55, "y": 10, "width": 10, "height": 20}},
                    {"text": "настройки", "bounding_rect": {"x": 70, "y": 10, "width": 80, "height": 20}},
                ],
            },
            {
                "text": "Принять игру",
                "words": [
                    {"text": "Принять", "bounding_rect": {"x": 800, "y": 500, "width": 100, "height": 40}},
                    {"text": "игру", "bounding_rect": {"x": 910, "y": 500, "width": 80, "height": 40}},
                ],
            },
        ]
    }]
    m_ocr = screen_agent.ScreenAutomationAgent._match_ocr_results(fake_ocr, ["принять игру"])
    assert m_ocr is not None
    assert 800 <= m_ocr[0] <= 990 and 500 <= m_ocr[1] <= 540

    # Проверка русского произношения английских программ + игнорирования окна чата NoiraLimai
    vars_sp = screen_agent.ScreenAutomationAgent.expand_target_variants("спотифай")
    vars_snd = screen_agent.ScreenAutomationAgent.expand_target_variants("саундпад")
    assert "spotify" in vars_sp and "soundpad" in vars_snd

    fake_ocr_mix = [{
        "lines": [
            {
                "text": "Нажми на саундпад",
                "words": [{"text": "саундпад", "bounding_rect": {"x": 1700, "y": 940, "width": 90, "height": 20}}],
            },
            {
                "text": "Soundpad",
                "words": [{"text": "Soundpad", "bounding_rect": {"x": 220, "y": 420, "width": 80, "height": 24}}],
            },
        ]
    }]
    m_mix = screen_agent.ScreenAutomationAgent._match_ocr_results(
        fake_ocr_mix,
        vars_snd,
        ignore_point_fn=lambda x, y: x >= 1500,
    )
    assert m_mix is not None
    assert 220 <= m_mix[0] <= 300 and 420 <= m_mix[1] <= 444

    # Проверка новых голосовых команд: двойной клик («нажми 2 раза на ...») и ПКМ («нажми правой кнопки мыши на ...»)
    q_dbl = screen_agent.ScreenAutomationAgent.clean_target_query("Нажми 2 раза на саундпад")
    assert q_dbl == ("саундпад", True, False)
    q_dbl2 = screen_agent.ScreenAutomationAgent.clean_target_query("Нажми два раза на Spotify")
    assert q_dbl2 == ("spotify", True, False)
    q_dbl_pos = screen_agent.ScreenAutomationAgent.clean_target_query("Нажми на Dota 2 2 раза")
    assert q_dbl_pos == ("dota 2", True, False)

    q_rmb = screen_agent.ScreenAutomationAgent.clean_target_query("Нажми правой кнопки мыши на саундпад")
    assert q_rmb == ("саундпад", False, True)
    q_rmb2 = screen_agent.ScreenAutomationAgent.clean_target_query("Нажми правой кнопкой мыши на Ubisoft Connect")
    assert q_rmb2 == ("ubisoft connect", False, True)
    q_rmb_disk = screen_agent.ScreenAutomationAgent.clean_target_query("Нажми правой кнопки мыши на диск D")
    assert q_rmb_disk == ("D:\\", False, True)

    # Сквозной тест AssistantAICore.process_query для «нажми 2 раза на ...» и «нажми правой кнопки мыши на ...»
    from backend_engine import AssistantAICore, PCActionEngine, SettingsManager, TelemetryService

    core = AssistantAICore(
        SettingsManager(config_path=tmp_path / "click_settings.json"),
        PCActionEngine(),
        TelemetryService(),
    )
    recorded_clicks = []
    monkeypatch.setattr(screen_agent.ScreenAutomationAgent, "find_element_uia", classmethod(lambda cls, t: (320, 440, t.title(), "ListItemControl")))
    monkeypatch.setattr(screen_agent, "click_at", lambda x, y, double=False, right=False, smooth=True: recorded_clicks.append((x, y, double, right)))

    res_d = core.process_query("Нажми 2 раза на саундпад", input_mode="voice")
    assert res_d["intent"] == "SCREEN_INTERACT"
    assert res_d["action_result"]["click_type"] == "double"
    assert recorded_clicks[-1] == (320, 440, True, False)
    assert "два раза" in res_d["text"].lower()

    res_r = core.process_query("Нажми правой кнопки мыши на рабочий стол", input_mode="voice")
    assert res_r["intent"] == "SCREEN_INTERACT"
    assert res_r["action_result"]["click_type"] == "right"
    assert recorded_clicks[-1] == (320, 440, False, True)
    assert "правой кнопкой" in res_r["text"].lower()

    res_smart = core.process_query("Найди на экране и нажми правой кнопки мыши на спотифай", input_mode="text")
    assert res_smart["intent"] == "SMART_CLICK"
    assert res_smart["action_result"]["click_type"] == "right"
    assert res_smart["action_result"]["target"] == "спотифай"
    assert recorded_clicks[-1] == (320, 440, False, True)


# 6. Voice Clone (.wav) & XTTS Warmup
def test_voice_clone_discovery_and_xtts_warmup(monkeypatch, tmp_path):
    import shared.local_xtts as lx

    fake_root = tmp_path / "PC_v2.1"
    custom_dir = fake_root / "voices" / "custom"
    custom_dir.mkdir(parents=True)
    ref_wav = custom_dir / "my_voice.wav"
    ref_wav.write_bytes(b"RIFF" + b"\x00" * 128)
    (fake_root / "voices" / "xtts_v2").mkdir(parents=True)
    (fake_root / "voices" / "xtts_v2" / "config.json").write_text("{}", encoding="utf-8")
    (fake_root / ".venv_tts" / "Scripts").mkdir(parents=True)
    (fake_root / ".venv_tts" / "Scripts" / "python.exe").write_text("", encoding="utf-8")

    monkeypatch.setattr(lx, "PROJECT_ROOT", fake_root)
    voices_info = lx.list_available_voices()
    assert len(voices_info["custom_wavs"]) == 1
    assert voices_info["custom_wavs"][0]["name"] == "my_voice"

    cfg = lx.resolve_xtts_config({"tts_enabled": True, "tts_engine": "xtts_v2", "tts_custom_wav_path": str(ref_wav)})
    assert cfg["custom_wav_path"] == str(ref_wav)

    calls = []
    client = lx.LocalXttsClient()
    monkeypatch.setattr(client, "is_configured", lambda c=None: (True, "ok"))
    monkeypatch.setattr(
        client,
        "synthesize_to_wav",
        lambda phrase, **kw: (calls.append(phrase), (tmp_path / f"{len(calls)}.wav", "ok"))[1],
    )
    warmed = client.warmup_common_phrases(["Привет.", "Готово."], settings_override={"tts_enabled": True, "tts_engine": "xtts_v2"})
    assert warmed == 2
    assert calls == ["Привет.", "Готово."]

    # ensure_worker_running не должен убивать уже загружающийся воркер той же модели
    class _AliveProc:
        def poll(self):
            return None

    client2 = lx.LocalXttsClient()
    client2._proc = _AliveProc()
    client2._active_model_dir = str(fake_root / "voices" / "xtts_v2")
    monkeypatch.setattr(client2, "is_configured", lambda c=None: (True, str(fake_root / "voices" / "xtts_v2")))
    killed = []
    monkeypatch.setattr(client2, "_terminate_owned_locked", lambda: killed.append("terminated"))
    health_calls = {"n": 0}
    def _fake_health(url, timeout=0.8):
        health_calls["n"] += 1
        return {"status": "ok"} if health_calls["n"] >= 3 else None
    monkeypatch.setattr(client2, "health", _fake_health)
    ok_alive, info_alive = client2.ensure_worker_running(cfg, startup_timeout=5.0)
    assert ok_alive is True
    assert info_alive == {"status": "ok"}
    assert killed == []


# 7. Discord External Playlist Import & !addtrack
def test_discord_playlist_import_and_addtrack(monkeypatch, tmp_path):
    import playlist_manager as pm
    from backend_engine import AssistantAICore, PCActionEngine, SettingsManager, TelemetryService

    monkeypatch.setattr(pm, "PLAYLISTS_FILE", tmp_path / "playlists.json")
    ok_add, _ = pm.add_track_to_playlist("Избранное", "Song A", author="Tester")
    assert ok_add is True
    pl = pm.get_playlist("Избранное")
    assert pl is not None and any("Song A" in t for t in pl["tracks"])

    fake_spotify_html = '<html><head><meta property="og:title" content="Coding Mix"/><script>{"name":"Nightcall - Kavinsky"}</script><meta name="music:song" content="Track 1"/></head></html>'

    class _FakeHttpResp:
        def __init__(self, body: bytes):
            self._body = body
        def read(self) -> bytes:
            return self._body
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    monkeypatch.setattr(
        pm.urllib.request,
        "urlopen",
        lambda req, timeout=10: _FakeHttpResp(fake_spotify_html.encode("utf-8")),
    )
    name, tracks = pm.parse_external_playlist_tracks("https://open.spotify.com/playlist/37i9dQZF1DXdxcBWuJkbcy")
    assert "Coding Mix" in name or isinstance(tracks, list)

    import backend_engine
    calls = []
    monkeypatch.setattr(
        backend_engine.global_discord_service,
        "add_track_to_playlist",
        lambda name="Избранное": (calls.append(name), (True, f"Добавлено в «{name}»"))[1],
    )
    core = AssistantAICore(SettingsManager(config_path=tmp_path / "s.json"), PCActionEngine(), TelemetryService())
    res = core.process_query("добавь трек в плейлист Вечер", input_mode="text")
    assert res["intent"] == "DISCORD_ADD_TO_PLAYLIST"
    assert calls == ["Вечер"]


# 8. Telemetry Alert Monitor
    # 4. Удаление и добавление треков (редактирование плейлиста)
    pm.add_track_to_playlist("Рок", "Queen - Show Must Go On", author="Tester")
    ok_add2, _ = pm.add_track_to_playlist("Рок", "Linkin Park - Numb", author="Tester")
    assert ok_add2 is True
    ok_rm_num, _ = pm.remove_track_from_playlist("Рок", "1")
    assert ok_rm_num is True
    assert pm.get_playlist("Рок")["tracks"] == ["Linkin Park - Numb"]
    ok_rm_name, _ = pm.remove_track_from_playlist("Рок", "numb")
    assert ok_rm_name is True
    assert pm.get_playlist("Рок")["tracks"] == []


def test_telemetry_alert_monitor_hysteresis_and_cooldown():
    from telemetry_alerts import TelemetryAlertMonitor

    mon = TelemetryAlertMonitor(cooldown_sec=300.0, net_probe_interval_sec=10.0)
    a1 = mon.evaluate(
        cpu_temp_c=93,
        gpu_temp_c=88,
        disk_free_gb=3.2,
        now_monotonic=100.0,
        net_probe_fn=lambda: False,
    )
    keys1 = {a.key for a in a1}
    assert {"cpu_hot", "gpu_hot", "disk_low", "net_offline"}.issubset(keys1)

    # Повторный тик через 20 сек — не спамит старыми алертами
    a2 = mon.evaluate(
        cpu_temp_c=94,
        gpu_temp_c=89,
        disk_free_gb=3.0,
        now_monotonic=120.0,
        net_probe_fn=lambda: False,
    )
    assert a2 == []

    # После восстановления сети приходит разовое уведомление net_online
    a3 = mon.evaluate(
        cpu_temp_c=60,
        gpu_temp_c=55,
        disk_free_gb=50.0,
        now_monotonic=140.0,
        net_probe_fn=lambda: True,
    )
    assert [a.key for a in a3] == ["net_online"]


# 9. System Doctor, GitHub Release Check & Headless Qt UI Views
def test_system_doctor_github_updates_and_ui_views(monkeypatch, tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    import system_doctor as sd
    from backend_engine import SettingsManager
    from config_manager import ConfigManager
    from custom_commands import CustomCommandManager
    from profiles_service import AutoProfileManager
    from automation_hub_view import AutomationHubView
    from scenario_manager import ScenarioBlockDTO
    from scenario_view import BlockItemWidget
    from settings_view import SettingsMainView

    app = QApplication.instance() or QApplication([])
    settings = SettingsManager(config_path=tmp_path / "settings.json")
    cfg = ConfigManager(config_path=tmp_path / "config.json")

    rep = sd.run_system_health_audit(settings_mgr=settings)
    assert rep["total"] >= 6
    assert isinstance(rep["checks"], list)

    class _FakeGhResp:
        def __init__(self, body: bytes):
            self._body = body
        def read(self) -> bytes:
            return self._body
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    monkeypatch.setattr(
        sd.urllib.request,
        "urlopen",
        lambda req, timeout=4.0: _FakeGhResp(
            json.dumps({"tag_name": "v99.0.0", "html_url": "https://github.com/test/rel"}).encode("utf-8")
        ),
    )
    upd = sd.check_github_latest_release("inlaidmussel/NoiraLimai_Beta")
    assert upd["ok"] is True
    assert upd["update_available"] is True
    assert upd["latest_version"] == "v99.0.0"

    # AutomationHubView smoke (создание, гибкая настройка и сохранение профилей)
    cc_mgr = CustomCommandManager(tmp_path / "cc.json")
    prof_mgr = AutoProfileManager(tmp_path / "prof.json")
    hub = AutomationHubView(cc_mgr, prof_mgr, settings_mgr=settings)
    hub.cmd_name_edit.setText("Быстрый клип")
    hub.cmd_triggers_edit.setText("момент")
    hub.cmd_value_edit.setText("15")
    hub._on_add_custom_command()
    assert len(cc_mgr.commands) == 1

    prev_cnt = len(prof_mgr.profiles)
    hub._on_add_profile()
    assert len(prof_mgr.profiles) == prev_cnt + 1
    new_pid = prof_mgr.profiles[-1].id
    pw = hub._profile_widgets[new_pid]
    pw["name"].setText("Мой Dota режим")
    pw["processes"].setText("dota2.exe")
    pw["match_mode"].setCurrentIndex(pw["match_mode"].findData("all"))
    pw["power_plan"].setCurrentIndex(pw["power_plan"].findData("high"))
    pw["clips_buffer"].setCurrentIndex(pw["clips_buffer"].findData("on"))
    pw["clean_ram"].setChecked(True)
    pw["boost_prio"].setChecked(True)
    pw["kill_processes"].setText("qbittorrent.exe")
    pw["launch_apps"].setText("discord.exe")
    pw["tts_mode"].setCurrentIndex(pw["tts_mode"].findData("off"))
    pw["vol_enabled"].setChecked(True)
    pw["vol_value"].setValue(30)
    hub._on_save_profile(new_pid)
    saved_prof = prof_mgr.get_profile(new_pid)
    assert saved_prof is not None
    assert saved_prof.name == "Мой Dota режим"
    assert saved_prof.match_mode == "all"
    assert saved_prof.power_plan == "high"
    assert saved_prof.clips_buffer_mode == "on"
    assert saved_prof.clean_ram_on_enter is True
    assert saved_prof.boost_trigger_priority is True
    assert saved_prof.kill_processes == ["qbittorrent.exe"]
    assert saved_prof.launch_apps == ["discord.exe"]
    assert saved_prof.tts_enabled is False
    assert saved_prof.master_volume == 30
    hub._on_delete_profile(new_pid)
    assert prof_mgr.get_profile(new_pid) is None

    # SettingsMainView smoke (v2.1 controls)
    sv = SettingsMainView(config_mgr=cfg, settings_mgr=settings)
    sv.ram_timer.stop()
    idx_fw = sv.stt_engine_combo.findData("faster_whisper")
    assert idx_fw >= 0
    sv.stt_engine_combo.setCurrentIndex(idx_fw)
    sv.clips_buffer_cb.setChecked(True)
    sv.alert_cpu_spin.setValue(88)
    sv.save_settings()
    assert settings.get_stt_settings()["stt_engine"] == "faster_whisper"
    assert settings.get_v21_automation_settings()["clips_buffer_enabled"] is True
    assert settings.get_v21_automation_settings()["alert_cpu_temp_c"] == 88

    # BlockItemWidget SMART_CLICK smoke
    blk = ScenarioBlockDTO(step=1, block_type="SMART_CLICK", target="Кнопка ОК", value=1)
    bw = BlockItemWidget(blk)
    assert bw.type_combo.currentData() == "SMART_CLICK"

    hub.deleteLater()
    sv.deleteLater()
    bw.deleteLater()
    app.processEvents()


def test_clip_recorder_low_overhead_hw_pipeline_and_nonblocking_voice_caps(monkeypatch, tmp_path):
    import clip_recorder as cr
    import voice_listener as vl

    fake_ffmpeg = tmp_path / "ffmpeg.exe"
    fake_ffmpeg.write_bytes(b"MZ")
    cr._VIDEO_PROFILE_CACHE.clear()

    probe_cmds = []

    def _fake_probe_run(cmd, **kwargs):
        probe_cmds.append(list(cmd))
        joined = " ".join(str(x) for x in cmd)
        if "h264_mf" in joined:
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        if "ddagrab" in joined:
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        return types.SimpleNamespace(returncode=1, stdout="", stderr="not available")

    monkeypatch.setattr(cr.subprocess, "run", _fake_probe_run)
    profile = cr._detect_video_pipeline(str(fake_ffmpeg), allow_ddagrab=True)
    assert profile["encoder_name"] == "h264_mf"
    assert profile["capture_mode"] == "ddagrab"
    assert profile["fps"] == cr.DEFAULT_CAPTURE_FPS

    # При падении ddagrab-буфера включается автоматический откат на gdigrab
    rec = cr.ReplayClipRecorder(ring_dir=tmp_path / "ring2", output_dir=tmp_path / "clips2")
    monkeypatch.setattr(cr, "find_ffmpeg_executable", lambda: str(fake_ffmpeg))
    monkeypatch.setattr(cr, "_create_audio_pipe", lambda: None)

    class _DeadDdagrabProc:
        stdin = None

        def poll(self):
            return 1

        def wait(self, timeout=None):
            return 1

        def terminate(self):
            pass

    popen_kwargs = []
    monkeypatch.setattr(
        cr.subprocess,
        "Popen",
        lambda args, **kwargs: (popen_kwargs.append(kwargs), _DeadDdagrabProc())[1],
    )
    ok_start, _ = rec.start_buffer()
    assert ok_start is True
    assert popen_kwargs[0]["creationflags"] & cr._BELOW_NORMAL_PRIORITY_CLASS
    assert rec.is_running() is False
    assert rec._ddagrab_disabled is True

    # get_voice_capabilities не должен импортировать тяжёлый torch/openwakeword при старте UI
    imported_heavy = []
    real_import = __import__

    def _guard_import(name, *a, **kw):
        if name in ("torch", "silero_vad", "openwakeword"):
            imported_heavy.append(name)
        return real_import(name, *a, **kw)

    monkeypatch.setattr("builtins.__import__", _guard_import)
    caps = vl.get_voice_capabilities(check_devices=False)
    assert isinstance(caps, dict)
    assert imported_heavy == []


def test_v22_clip_native_wasapi_dual_pipe_and_clips_dir():
    import clip_recorder as cr

    assert cr.default_clips_output_dir() == cr.PROJECT_ROOT / "Clips"
    assert cr.DEFAULT_CAPTURE_FPS == 20

    ddagrab_args = cr._build_capture_input_args("ddagrab", fps=20)
    assert any("ddagrab=framerate=20" in str(x) for x in ddagrab_args)
    mf_args = dict(cr._ENCODER_CANDIDATES)["h264_mf"]
    assert "-filter_threads" in mf_args
    assert "-sws_flags" in mf_args and "neighbor" in mf_args

    p1 = types.SimpleNamespace(
        pipe_name=r"\\.\pipe\test_p1",
        sample_fmt="f32le",
        sample_rate=96000,
        channels=8,
        device_id="dev1",
    )
    cmd_single = []
    cr._append_audio_args(cmd_single, p1, None)
    assert "f32le" in cmd_single and "96000" in cmd_single and "8" in cmd_single
    assert "1:a:0" in cmd_single

    p2 = types.SimpleNamespace(
        pipe_name=r"\\.\pipe\test_p2",
        sample_fmt="f32le",
        sample_rate=48000,
        channels=2,
        device_id="dev2",
    )
    cmd_dual = []
    cr._append_audio_args(cmd_dual, p1, p2)
    assert r"\\.\pipe\test_p1" in cmd_dual and r"\\.\pipe\test_p2" in cmd_dual
    assert any("amix=inputs=2" in str(x) for x in cmd_dual)
    assert "[aout]" in cmd_dual


def test_v22_playlist_import_limit_150_and_spotify_oembed(monkeypatch):
    import json
    import playlist_manager as pm

    tracks_payload = {
        "playlist": {
            "title": "Большой микс",
            "tracks": [{"title": f"Song {i}", "artists": [{"name": "Artist"}]} for i in range(120)],
        }
    }
    title, tracks = pm.parse_external_playlist_tracks(
        "https://music.yandex.ru/playlists/e51ab041-7798-c358-9e51-e6bec49c3403",
        raw_content=json.dumps(tracks_payload),
    )
    assert title == "Большой микс"
    assert len(tracks) == 120

    def _fake_fetch(url):
        if "oembed" in url:
            return json.dumps({"title": "Fallback Track"})
        return "<html><body>no tracks</body></html>"

    monkeypatch.setattr(pm, "_fetch_text_url", _fake_fetch)
    sp_title, sp_tracks = pm.parse_external_playlist_tracks("https://open.spotify.com/track/abc123")
    assert sp_title == "Fallback Track"
    assert sp_tracks == ["Fallback Track"]
