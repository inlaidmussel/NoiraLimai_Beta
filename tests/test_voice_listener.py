"""Тесты голосового движка VoiceListener (openWakeWord + Silero VAD), настроек и UI-интеграции."""

from __future__ import annotations

import io
import os
import sys
import wave
from pathlib import Path
from typing import Any, List

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = str(PROJECT_ROOT / "Assistant")
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if ASSISTANT_DIR not in sys.path:
    sys.path.insert(0, ASSISTANT_DIR)

import voice_listener as vl  # noqa: E402


class _FakeWakeWordModel:
    """Модель-заглушка openWakeWord, срабатывающая при высокой амплитуде или явном триггере."""

    def __init__(self, target_name: str = "hey_jarvis", trigger_rms: int = 12000):
        self.target_name = target_name
        self.trigger_rms = trigger_rms
        self.reset_calls = 0

    def predict(self, chunk_int16: Any):
        peak = int(np.max(np.abs(chunk_int16))) if len(chunk_int16) > 0 else 0
        score = 0.88 if peak >= self.trigger_rms else 0.02
        return {self.target_name: score}

    def reset(self):
        self.reset_calls += 1


class _FakeSileroVAD:
    """Модель-заглушка Silero VAD, определяющая речь по амплитуде окна 512 сэмплов."""

    def __init__(self, speech_amp: int = 3000):
        self.speech_amp = speech_amp
        self.reset_calls = 0

    def __call__(self, window_tensor: Any, sample_rate: int):
        assert sample_rate == vl.SAMPLE_RATE
        assert len(window_tensor) == vl.VAD_CHUNK_SAMPLES
        peak = float(np.max(np.abs(np.asarray(window_tensor)))) * 32768.0
        return 0.92 if peak >= self.speech_amp else 0.04

    def reset_states(self):
        self.reset_calls += 1


def _init_listener_for_unit_test(
    *,
    wake_threshold: float = 0.5,
    vad_threshold: float = 0.5,
    speech_start_timeout_sec: float = 4.0,
    silence_timeout_sec: float = 1.2,
    max_record_sec: float = 20.0,
    pre_roll_ms: int = 320,
):
    chimes: List[bool] = []
    listener = vl.VoiceListener(
        wake_word_model="hey_jarvis",
        wake_word_threshold=wake_threshold,
        vad_threshold=vad_threshold,
        speech_start_timeout_sec=speech_start_timeout_sec,
        silence_timeout_sec=silence_timeout_sec,
        max_record_sec=max_record_sec,
        pre_roll_ms=pre_roll_ms,
        wake_model_factory=lambda name: _FakeWakeWordModel(name),
        vad_model_factory=lambda: _FakeSileroVAD(),
        chime_fn=lambda: chimes.append(True),
    )
    ok, err = listener._load_models()
    assert ok, err
    listener._set_state(vl.STATE_IDLE)

    states: List[str] = []
    wakes: List[str] = []
    captured: List[bytes] = []
    errors: List[str] = []
    listener.state_changed.connect(states.append)
    listener.wake_word_detected.connect(wakes.append)
    listener.speech_captured.connect(captured.append)
    listener.error_occurred.connect(errors.append)
    return listener, states, wakes, captured, errors, chimes


def _make_chunk(amplitude: int, samples: int = vl.WAKE_CHUNK_SAMPLES) -> np.ndarray:
    if amplitude == 0:
        return np.zeros(samples, dtype=np.int16)
    return np.full(samples, amplitude, dtype=np.int16)


def test_voice_state_machine_idle_listening_processing_speaking_idle():
    listener, states, wakes, captured, errors, chimes = _init_listener_for_unit_test(
        pre_roll_ms=320,
        silence_timeout_sec=1.2,
    )

    t = 100.0
    # 1. Тишина в IDLE наполняет pre-roll (~4 чанка по 80 мс = 320 мс)
    for _ in range(5):
        listener.process_audio_chunk(_make_chunk(100), now=t)
        t += 0.08
    assert listener.state == vl.STATE_IDLE
    assert wakes == []

    # 2. Триггер Wake Word -> LISTENING + chime
    listener.process_audio_chunk(_make_chunk(15000), now=t)
    t += 0.08
    assert listener.state == vl.STATE_LISTENING
    assert wakes == ["hey_jarvis"]
    assert len(chimes) == 1

    # 3. Небольшая пауза (0.32 с) после активации до начала слова, затем активная речь (0.40 с)
    for _ in range(4):
        listener.process_audio_chunk(_make_chunk(150), now=t)
        t += 0.08
    for _ in range(5):
        listener.process_audio_chunk(_make_chunk(5000), now=t)
        t += 0.08
    assert listener.state == vl.STATE_LISTENING
    assert captured == []

    # 4. Пауза после речи: сначала < 1.2 с (не закрывает фразу), затем >= 1.2 с -> PROCESSING + WAV
    for _ in range(10):  # 0.80 с тишины — ещё слушаем
        listener.process_audio_chunk(_make_chunk(50), now=t)
        t += 0.08
    assert listener.state == vl.STATE_LISTENING
    assert captured == []

    for _ in range(8):  # ещё до ~0.64 с -> суммарно > 1.2 с непрерывной тишины
        listener.process_audio_chunk(_make_chunk(50), now=t)
        t += 0.08
        if captured:
            break

    assert listener.state == vl.STATE_PROCESSING
    assert len(captured) == 1
    assert errors == []

    # Проверяем валидность WAV (16 kHz, 1 канал, 16-bit) и сохранённый pre-roll
    with wave.open(io.BytesIO(captured[0]), "rb") as wf:
        assert wf.getframerate() == 16000
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        # Должно быть: pre-roll чанки (>=4) + речь (5) + тишина до срабатывания timeout
        assert wf.getnframes() >= 10 * vl.WAKE_CHUNK_SAMPLES

    # 5. Пока обрабатываем/говорим, повторный wake-word в IDLE игнорируется
    listener.set_speaking()
    assert listener.state == vl.STATE_SPEAKING
    listener.process_audio_chunk(_make_chunk(18000), now=t + 0.1)
    assert listener.state == vl.STATE_SPEAKING

    # 6. По завершении озвучки возвращаемся в IDLE
    listener.resume_listening()
    assert listener.state == vl.STATE_IDLE
    assert states == [
        vl.STATE_LISTENING,
        vl.STATE_PROCESSING,
        vl.STATE_SPEAKING,
        vl.STATE_IDLE,
    ]


def test_listening_returns_to_idle_on_speech_start_timeout():
    listener, states, wakes, captured, _errors, _chimes = _init_listener_for_unit_test(
        speech_start_timeout_sec=4.0,
    )

    t = 10.0
    listener.process_audio_chunk(_make_chunk(15000), now=t)
    assert listener.state == vl.STATE_LISTENING

    # 4.2 секунды тишины без единого речевого фрагмента -> возврат в IDLE
    for step in range(55):
        listener.process_audio_chunk(_make_chunk(20), now=t + step * 0.08)

    assert listener.state == vl.STATE_IDLE
    assert captured == []
    assert states == [vl.STATE_LISTENING, vl.STATE_IDLE]


def test_listening_cuts_off_at_max_record_sec_even_without_pause():
    listener, states, _wakes, captured, _errors, _chimes = _init_listener_for_unit_test(
        silence_timeout_sec=1.5,
        max_record_sec=3.0,
    )

    t = 50.0
    listener.process_audio_chunk(_make_chunk(16000), now=t)
    assert listener.state == vl.STATE_LISTENING

    # Непрерывная речь в течение ~3.2 сек (выше max_record_sec=3.0)
    for step in range(42):
        listener.process_audio_chunk(_make_chunk(6000), now=t + 0.08 * (step + 1))
        if captured:
            break

    assert len(captured) == 1
    assert listener.state == vl.STATE_PROCESSING
    assert states == [vl.STATE_LISTENING, vl.STATE_PROCESSING]


def test_graceful_fallback_when_no_microphone_available(monkeypatch):
    monkeypatch.setattr(vl, "list_input_devices", lambda: [])

    listener = vl.VoiceListener(
        wake_model_factory=lambda name: _FakeWakeWordModel(name),
        vad_model_factory=lambda: _FakeSileroVAD(),
    )
    errors: List[str] = []
    states: List[str] = []
    listener.error_occurred.connect(errors.append)
    listener.state_changed.connect(states.append)

    # Запускаем синхронно .run(), чтобы проверить отсутствие необработанных исключений
    listener.run()

    assert listener.state == vl.STATE_ERROR
    assert any("микрофон" in err.lower() for err in errors)
    assert vl.STATE_ERROR in states


def test_graceful_fallback_when_openwakeword_missing_allows_manual_vad(monkeypatch):
    # Имитируем окружение без установленного openwakeword (например, Python 3.15)
    monkeypatch.setitem(sys.modules, "openwakeword", None)
    monkeypatch.setitem(sys.modules, "openwakeword.model", None)
    monkeypatch.setitem(sys.modules, "openwakeword.utils", None)

    listener = vl.VoiceListener(
        wake_word_model="hey_jarvis",
        wake_model_factory=None,
        vad_model_factory=lambda: _FakeSileroVAD(),
        chime_fn=lambda: None,
    )
    errors: List[str] = []
    captured: List[bytes] = []
    listener.error_occurred.connect(errors.append)
    listener.speech_captured.connect(captured.append)

    ok, err = listener._load_models()
    assert ok, err
    assert listener._wake_available is False
    assert any("openwakeword" in msg.lower() for msg in errors)

    # Ручная активация через Push-to-Talk всё равно работает с Silero VAD
    listener.resume_listening()
    assert listener.state == vl.STATE_PAUSED
    listener.trigger_manual_listening()
    assert listener.state == vl.STATE_LISTENING

    base_t = 200.0
    listener._listening_started_at = base_t
    for i in range(4):
        listener.process_audio_chunk(_make_chunk(5000), now=base_t + 0.08 * (i + 1))
    for i in range(18):
        listener.process_audio_chunk(_make_chunk(10), now=base_t + 0.4 + 0.08 * (i + 1))
        if captured:
            break

    assert len(captured) == 1
    assert listener.state == vl.STATE_PROCESSING


def test_settings_manager_voice_persistence_and_clamping(tmp_path):
    from backend_engine import SettingsManager

    cfg_path = tmp_path / "assistant_settings.json"
    mgr = SettingsManager(config_path=cfg_path)

    defaults = mgr.get_voice_settings()
    assert defaults["voice_handsfree_enabled"] is False
    assert defaults["wake_word_model"] == "noira_ru"
    assert defaults["wake_word_threshold"] == 0.5
    assert defaults["vad_threshold"] == 0.5
    assert defaults["vad_silence_timeout"] == 1.2
    assert defaults["input_device_index"] is None

    ok = mgr.update_voice_settings(
        voice_handsfree_enabled=True,
        wake_word_model="alexa",
        wake_word_threshold=1.8,   # должен зажаться в 0.95
        vad_threshold=-0.5,        # должен зажаться в 0.10
        vad_silence_timeout=1.65,
        input_device_index=3,
    )
    assert ok is True

    mgr_reloaded = SettingsManager(config_path=cfg_path)
    loaded = mgr_reloaded.get_voice_settings(reload_from_disk=True)
    assert loaded["voice_handsfree_enabled"] is True
    assert loaded["wake_word_model"] == "alexa"
    assert loaded["wake_word_threshold"] == 0.95
    assert loaded["vad_threshold"] == 0.1
    assert loaded["vad_silence_timeout"] == 1.65
    assert loaded["input_device_index"] == 3

    # Сброс микрофона обратно в None (системный по умолчанию)
    assert mgr_reloaded.update_voice_settings(input_device_index=None) is True
    assert mgr_reloaded.get_voice_settings(reload_from_disk=True)["input_device_index"] is None


def test_settings_view_and_main_window_voice_ui_offscreen(monkeypatch, tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    import app as assistant_app
    from backend_engine import SettingsManager
    import config_manager as cm_mod
    import settings_view as sv
    from shared.system_event_hub import global_event_hub

    monkeypatch.setattr(global_event_hub, "_system_log_file", tmp_path / "sys.log")
    monkeypatch.setattr(global_event_hub, "_file_handler", None)
    monkeypatch.setattr(global_event_hub, "_root_dir", tmp_path)
    monkeypatch.setattr(cm_mod, "LEGACY_SETTINGS_PATH", tmp_path / "legacy_settings.json")
    monkeypatch.setattr(sv, "list_input_devices", lambda: [{"index": 2, "name": "Test USB Mic", "is_default": True}])

    qapp = QApplication.instance() or QApplication([])

    cfg_mgr = cm_mod.ConfigManager(config_path=tmp_path / "config.json")
    voice_mgr = SettingsManager(config_path=tmp_path / "assistant_settings.json")

    view = sv.SettingsMainView(config_mgr=cfg_mgr, settings_mgr=voice_mgr)
    view._refresh_voice_devices()
    emitted: List[dict] = []
    view.voice_settings_changed.connect(emitted.append)

    view.voice_enabled_cb.setChecked(True)
    view.wake_model_combo.setCurrentText("alexa")
    view.wake_threshold_slider.setValue(65)
    view.vad_threshold_slider.setValue(45)
    view.vad_silence_slider.setValue(18)
    mic_pos = view.voice_mic_combo.findData(2)
    assert mic_pos >= 0
    view.voice_mic_combo.setCurrentIndex(mic_pos)

    view.save_settings()
    view.ram_timer.stop()
    view.live_console._tail_timer.stop()
    view.live_console._status_timer.stop()
    view.close()

    assert len(emitted) == 1
    assert emitted[0]["voice_handsfree_enabled"] is True
    assert emitted[0]["wake_word_model"] == "alexa"
    assert emitted[0]["wake_word_threshold"] == 0.65
    assert emitted[0]["vad_threshold"] == 0.45
    assert emitted[0]["vad_silence_timeout"] == 1.8
    assert emitted[0]["input_device_index"] == 2

    # Проверяем отображение статуса голосового режима в MainWindow (с изолированным assistant_settings.json)
    win_settings_mgr = SettingsManager(config_path=tmp_path / "win_assistant_settings.json")
    monkeypatch.setattr(assistant_app, "SettingsManager", lambda *a, **kw: win_settings_mgr)
    monkeypatch.setattr(assistant_app, "load_env_gemini_key", lambda: "")
    monkeypatch.setattr(assistant_app.MainWindow, "_ensure_autorun_registered", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_check_telegram_bot_autostart", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_check_discord_bot_autostart", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_gmail_monitor", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_discord_bot_bridge_watcher", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_telegram_bot_bridge_watcher", lambda self: None)

    win = assistant_app.MainWindow()
    assert win.voice_header_pill.text() == "Голос: Выкл"
    win._on_voice_state_changed(vl.STATE_IDLE)
    assert win.voice_header_pill.text() == "Жду «Ноира» (IDLE)"
    win._on_voice_state_changed(vl.STATE_LISTENING)
    assert win.voice_header_pill.text() == "Слушаю... (LISTENING)"
    win._on_voice_state_changed(vl.STATE_PROCESSING)
    assert win.voice_header_pill.text() == "Распознаю... (PROCESSING)"
    win._on_voice_state_changed(vl.STATE_SPEAKING)
    assert win.voice_header_pill.text() == "Говорю... (SPEAKING)"

    win.telemetry_timer.stop()
    win.todo_timer.stop()
    win._gemini_health_timer.stop()
    if win.settings_view is not None:
        win.settings_view.live_console._tail_timer.stop()
        win.settings_view.live_console._status_timer.stop()
        win.settings_view.ram_timer.stop()
    win.close()
    win.deleteLater()
    global_event_hub.clear()
    qapp.processEvents()


def test_wake_phrase_parser_noira_variants():
    from shared.wake_phrase import is_noira_wake_model, parse_wake_command, strip_wake_prefix_for_ai

    assert is_noira_wake_model("noira_ru") is True
    assert is_noira_wake_model("hey_jarvis") is False

    assert parse_wake_command("Ноира, запусти Spotify") == (True, "запусти Spotify")
    assert parse_wake_command("Привет, Ноира закрой все окна") == (True, "закрой все окна")
    assert parse_wake_command("Эй Нойра: поставь таймер на 5 минут") == (True, "поставь таймер на 5 минут")
    assert parse_wake_command("Noira, open discord") == (True, "open discord")
    assert parse_wake_command("Ноира") == (True, "")
    assert parse_wake_command("Слушай, Ноира") == (True, "")

    # Обычная речь без обращения в начале не должна вызывать срабатывание
    matched_bg, orig_bg = parse_wake_command("сегодня вечером посмотрим фильм")
    assert matched_bg is False
    assert orig_bg == "сегодня вечером посмотрим фильм"

    matched_mid, _ = parse_wake_command("лиса залезла в нору на поляне")
    assert matched_mid is False

    assert strip_wake_prefix_for_ai("Ноира, запусти Spotify") == "запусти Spotify"
    assert strip_wake_prefix_for_ai("Ноира") == "Ноира"


def test_ai_core_handles_noira_spotify_and_close_all_windows(monkeypatch, tmp_path):
    from backend_engine import AssistantAICore, PCActionEngine, SettingsManager, TelemetryService

    settings_mgr = SettingsManager(config_path=tmp_path / "assistant_settings.json")
    core = AssistantAICore(settings_mgr, PCActionEngine(), TelemetryService())

    launched: List[str] = []
    closed_all_calls: List[bool] = []

    monkeypatch.setattr(
        core.app_controller,
        "launch",
        lambda target: (launched.append(target) or True, f"Запущено {target}"),
    )
    monkeypatch.setattr(
        core.app_controller,
        "close_all_windows",
        lambda: (closed_all_calls.append(True) or True, "Закрыты все окна (3 шт.)."),
    )

    res_sp = core.process_query("Ноира, запусти Spotify")
    assert res_sp["intent"] == "LAUNCH_APP"
    assert launched == ["spotify"]

    res_close = core.process_query("Ноира, закрой все окна")
    assert res_close["intent"] == "CLOSE_ALL_WINDOWS"
    assert closed_all_calls == [True]


def test_noira_ru_mode_works_without_openwakeword_and_filters_noise(monkeypatch):
    monkeypatch.setitem(sys.modules, "openwakeword", None)

    listener = vl.VoiceListener(
        wake_word_model="noira_ru",
        vad_threshold=0.5,
        silence_timeout_sec=0.8,
        wake_model_factory=None,
        vad_model_factory=lambda: _FakeSileroVAD(),
        chime_fn=lambda: None,
    )
    errors: List[str] = []
    utterances: List[bytes] = []
    states: List[str] = []
    listener.error_occurred.connect(errors.append)
    listener.wake_utterance_captured.connect(utterances.append)
    listener.state_changed.connect(states.append)

    ok, err = listener._load_models()
    assert ok, err
    assert errors == []
    assert listener._noira_vad_wake_mode is True
    listener._set_state(vl.STATE_IDLE)

    # Одиночный щелчок/клик (всего 1 VAD окно >= порога в чанке из 1280 сэмплов -> должен отфильтроваться)
    single_hit_chunk = np.concatenate((
        np.full(600, 5000, dtype=np.int16),
        np.zeros(vl.WAKE_CHUNK_SAMPLES - 600, dtype=np.int16),
    ))
    t = 10.0
    listener.process_audio_chunk(single_hit_chunk, now=t)
    for i in range(8):
        listener.process_audio_chunk(_make_chunk(20), now=t + 0.08 * (i + 1))

    assert utterances == []
    assert listener.state == vl.STATE_IDLE

    # Полноценная фраза ("Ноира, запусти Spotify") -> захват и переход в PROCESSING
    t = 20.0
    for i in range(6):
        listener.process_audio_chunk(_make_chunk(5000), now=t + 0.08 * i)
    for j in range(16):
        listener.process_audio_chunk(_make_chunk(20), now=t + 0.5 + 0.08 * j)
        if utterances:
            break

    assert len(utterances) == 1
    # В непрерывном режиме noira_ru поток остаётся в IDLE и не отбрасывает микрофон на время STT
    assert listener.state == vl.STATE_IDLE
    assert vl.STATE_PROCESSING not in states


def test_main_window_wake_stt_routing_offscreen(monkeypatch, tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    import app as assistant_app
    from shared.system_event_hub import global_event_hub

    monkeypatch.setattr(global_event_hub, "_system_log_file", tmp_path / "sys.log")
    monkeypatch.setattr(global_event_hub, "_file_handler", None)
    monkeypatch.setattr(global_event_hub, "_root_dir", tmp_path)
    from backend_engine import SettingsManager
    iso_mgr = SettingsManager(config_path=tmp_path / "iso_assistant_settings.json")
    monkeypatch.setattr(assistant_app, "SettingsManager", lambda *a, **kw: iso_mgr)
    monkeypatch.setattr(assistant_app, "load_env_gemini_key", lambda: "")
    monkeypatch.setattr(assistant_app, "play_activation_chime", lambda: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_ensure_autorun_registered", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_check_telegram_bot_autostart", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_check_discord_bot_autostart", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_gmail_monitor", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_discord_bot_bridge_watcher", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_telegram_bot_bridge_watcher", lambda self: None)

    qapp = QApplication.instance() or QApplication([])
    win = assistant_app.MainWindow()

    submitted: List[tuple] = []
    manual_calls: List[bool] = []
    finished_turns: List[bool] = []

    class _DummyListener:
        def isRunning(self):
            return True

        def trigger_manual_listening(self):
            manual_calls.append(True)

    win.voice_listener = _DummyListener()
    monkeypatch.setattr(win, "_submit_chat_prompt", lambda text, from_voice=False: submitted.append((text, from_voice)))
    monkeypatch.setattr(win, "_finish_voice_turn", lambda: finished_turns.append(True))

    # 1. Случайная речь без обращения «Ноира» -> пропускается
    win._on_wake_stt_transcript("как прошла неделя")
    assert submitted == []
    assert finished_turns == [True]

    # 2. Только имя «Ноира» -> переход к активному слушанию команды
    win._on_wake_stt_transcript("Ноира")
    assert manual_calls == [True]
    assert submitted == []

    # 3. Команда в одну фразу -> сразу отправляется в чат/ИИ с озвучкой ответа
    win._on_wake_stt_transcript("Ноира, запусти Spotify")
    assert submitted == [("Ноира, запусти Spotify", True)]

    # 4. Проверяем, что _submit_chat_prompt передаёт верный input_mode ("voice" vs "text") в AIWorker
    created_workers: List[tuple] = []

    class _FakeSignal:
        def connect(self, _fn):
            pass

    class _FakeAIWorker:
        def __init__(self, prompt, ai_core, input_mode="text", image_path=None, *args, **kwargs):
            created_workers.append((prompt, input_mode))
            self.chunk_received = _FakeSignal()
            self.stream_finished = _FakeSignal()
            self.response_ready = _FakeSignal()

        def start(self):
            pass

    monkeypatch.setattr(
        win,
        "_submit_chat_prompt",
        assistant_app.MainWindow._submit_chat_prompt.__get__(win, assistant_app.MainWindow),
    )
    monkeypatch.setattr(win, "_start_tts_reply", lambda _txt: None)
    monkeypatch.setattr(assistant_app, "AIWorker", _FakeAIWorker)
    monkeypatch.setattr(assistant_app, "play_bubble_entrance", lambda w: None)
    win._submit_chat_prompt("Ноира, запусти Spotify", from_voice=True)
    win._on_ai_response({"text": "Запустила spotify.", "intent": "LAUNCH_APP"})
    win._submit_chat_prompt("подробно разбери архитектуру", from_voice=False)
    win._on_ai_response({"text": "Подробный разбор.", "intent": "GEMINI_RESPONSE"})

    assert created_workers == [
        ("Ноира, запусти Spotify", "voice"),
        ("подробно разбери архитектуру", "text"),
    ]

    win.telemetry_timer.stop()
    win.todo_timer.stop()
    win._gemini_health_timer.stop()
    if getattr(win, "settings_view", None) is not None:
        win.settings_view.live_console._tail_timer.stop()
        win.settings_view.live_console._status_timer.stop()
        win.settings_view.ram_timer.stop()
    win.voice_listener = None
    win.close()
    win.deleteLater()
    global_event_hub.clear()
    qapp.processEvents()


def test_input_mode_voice_short_vs_written_detailed_local_intents(monkeypatch, tmp_path):
    from backend_engine import AssistantAICore, PCActionEngine, SettingsManager, TelemetryService

    settings_mgr = SettingsManager(config_path=tmp_path / "assistant_settings.json")
    core = AssistantAICore(settings_mgr, PCActionEngine(), TelemetryService())

    monkeypatch.setattr(
        core.app_controller,
        "launch",
        lambda target: (True, f"Программа «{target}» запущена."),
    )
    monkeypatch.setattr(
        core.app_controller,
        "close_all_windows",
        lambda: (True, "Закрытие всех открытых окон выполнено (4 шт.)."),
    )

    # 1. Голосовой ввод: максимально короткий и чёткий ответ без Markdown-инструкций
    voice_launch = core.process_query("Ноира, запусти Spotify", input_mode="voice")
    assert voice_launch["intent"] == "LAUNCH_APP"
    assert voice_launch["input_mode"] == "voice"
    assert voice_launch["text"] == "Запустила spotify."
    assert "**" not in voice_launch["text"]
    assert "Ход выполнения" not in voice_launch["text"]

    # 2. Письменный ввод: подробное описание процесса по шагам
    text_launch = core.process_query("запусти Spotify", input_mode="text")
    assert text_launch["intent"] == "LAUNCH_APP"
    assert text_launch["input_mode"] == "text"
    assert "Ход выполнения (письменный режим)" in text_launch["text"]
    assert len(text_launch["text"]) > len(voice_launch["text"]) * 3

    # 3. Закрытие всех окон: голос vs текст
    voice_close = core.process_query("Ноира, закрой все окна", input_mode="voice")
    assert voice_close["intent"] == "CLOSE_ALL_WINDOWS"
    assert voice_close["text"] == "Закрыла все окна (4)."

    text_close = core.process_query("закрой все окна", input_mode="text")
    assert text_close["intent"] == "CLOSE_ALL_WINDOWS"
    assert "EnumWindows" in text_close["text"]
    assert "WM_CLOSE" in text_close["text"]

    # 4. Оффлайн fallback для общего вопроса без API ключа
    import backend_engine as _be
    monkeypatch.setattr(_be.global_integrations_mgr, "get_gemini", lambda: {"enabled": False, "api_key": ""})
    voice_chat = core.process_query("расскажи что-нибудь интересное", gemini_api_key="", input_mode="voice")
    text_chat = core.process_query("расскажи что-нибудь интересное", gemini_api_key="", input_mode="text")
    assert voice_chat["intent"] == "GENERAL_CHAT"
    assert text_chat["intent"] == "GENERAL_CHAT"
    assert len(voice_chat["text"]) < 90
    assert "Ход обработки (письменный режим)" in text_chat["text"]


def test_input_mode_propagates_to_gemini_prompt_and_ai_worker(monkeypatch, tmp_path):
    import types
    from backend_engine import AssistantAICore, PCActionEngine, SettingsManager, TelemetryService

    captured_contents: List[str] = []

    class _FakeResp:
        def __init__(self, txt):
            self.text = txt

    class _FakeModels:
        def generate_content(self, model=None, contents=""):
            captured_contents.append(contents)
            if "ГОЛОСОВОЙ ВВОД" in contents:
                return _FakeResp("Кэш хранит часто используемые данные для быстрого доступа.")
            return _FakeResp("**Принцип работы кэша:**\n1. Сохранение...\n2. Повторное чтение...")

    class _FakeClient:
        def __init__(self, api_key=None):
            self.models = _FakeModels()

    fake_google = types.ModuleType("google")
    fake_genai = types.ModuleType("google.genai")
    fake_genai.Client = _FakeClient
    fake_google.genai = fake_genai
    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai)

    settings_mgr = SettingsManager(config_path=tmp_path / "assistant_settings.json")
    core = AssistantAICore(settings_mgr, PCActionEngine(), TelemetryService())

    res_v = core.process_query("объясни что такое кэш", gemini_api_key="AIzaDummyTestKey", input_mode="voice")
    res_t = core.process_query("объясни что такое кэш", gemini_api_key="AIzaDummyTestKey", input_mode="text")

    assert res_v["intent"] == "GEMINI_RESPONSE"
    assert res_v["input_mode"] == "voice"
    assert "ГОЛОСОВОЙ ВВОД" in captured_contents[0]
    assert "МАКСИМАЛЬНО КОРОТКО" in captured_contents[0]

    assert res_t["intent"] == "GEMINI_RESPONSE"
    assert res_t["input_mode"] == "text"
    assert "ПИСЬМЕННЫЙ ЗАПРОС" in captured_contents[1]
    assert "ПОДРОБНО" in captured_contents[1]


def test_wake_phrase_alternatives_and_noisy_stt_variants():
    from shared.wake_phrase import parse_wake_command_from_alternatives

    assert parse_wake_command_from_alternatives(["неврологи", "noira"]) == (True, "noira", "")
    assert parse_wake_command_from_alternatives(["Но Ира"]) == (True, "Но Ира", "")
    assert parse_wake_command_from_alternatives(["noe Ира"]) == (True, "noe Ира", "")
    assert parse_wake_command_from_alternatives(["Ной рад discord", "Ноира открой discord"]) == (
        True,
        "Ноира открой discord",
        "открой discord",
    )
    assert parse_wake_command_from_alternatives(["Ной рад discord"]) == (
        True,
        "Ной рад discord",
        "discord",
    )
    matched, selected, cmd = parse_wake_command_from_alternatives(["открой discord", "включи музыку"])
    assert matched is False
    assert selected == "открой discord"
    assert cmd == "открой discord"


def test_chime_echo_suppression_and_preserve_speech_activation(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])

    chimes: List[bool] = []
    captured: List[bytes] = []
    listener = vl.VoiceListener(
        wake_word_model="noira_ru",
        vad_threshold=0.5,
        speech_start_timeout_sec=6.0,
        silence_timeout_sec=0.8,
        vad_model_factory=lambda: _FakeSileroVAD(speech_amp=3000),
        chime_fn=lambda: chimes.append(True),
    )
    ok, err = listener._load_models()
    assert ok, err
    listener.speech_captured.connect(captured.append)
    listener.resume_listening()
    assert listener.state == vl.STATE_IDLE

    # 1. Активируем LISTENING со звуковым сигналом -> первые ~280 мс глушат эхо бипа
    listener.activate_listening_preserve_speech(play_chime=True)
    assert listener.state == vl.STATE_LISTENING
    assert len(chimes) == 1

    start_t = listener._listening_started_at
    # Эхо динамиков на 80 мс и 160 мс не должно запускать запись речи
    listener.process_audio_chunk(_make_chunk(10000), now=start_t + 0.08)
    listener.process_audio_chunk(_make_chunk(10000), now=start_t + 0.16)
    assert listener._speech_started is False

    # Одиночный 32-мс импульс после бипа (1 окно VAD) тоже не должен запускать запись
    one_hit = _make_chunk(50)
    one_hit[:512] = 5000
    listener.process_audio_chunk(one_hit, now=start_t + 0.35)
    assert listener._speech_started is False
    listener.process_audio_chunk(_make_chunk(20), now=start_t + 0.43)
    assert listener._listen_vad_hits == 0

    # Устойчивая речь (2+ окна VAD) запускает запись, а пауза > 0.8 с отдаёт speech_captured
    for i in range(4):
        listener.process_audio_chunk(_make_chunk(5000), now=start_t + 0.60 + 0.08 * i)
    assert listener._speech_started is True
    for j in range(14):
        listener.process_audio_chunk(_make_chunk(20), now=start_t + 0.95 + 0.08 * j)
        if captured:
            break
    assert len(captured) == 1

    # 2. Если пользователь уже начал говорить следующую команду в IDLE (пока STT проверял «Ноира»),
    # activate_listening_preserve_speech переносит накопленную речь в LISTENING без обрезки
    captured.clear()
    listener.resume_listening()
    t2 = 500.0
    for i in range(3):
        listener.process_audio_chunk(_make_chunk(5000), now=t2 + 0.08 * i)
    assert listener._ambient_speech_active is True
    listener.activate_listening_preserve_speech(play_chime=True)
    assert listener.state == vl.STATE_LISTENING
    assert listener._speech_started is True
    assert len(chimes) == 1  # не проигрывает бип и не глушит уже идущую команду
    for j in range(16):
        listener.process_audio_chunk(_make_chunk(20), now=t2 + 0.24 + 0.08 * j)
        if captured:
            break
    assert len(captured) == 1


def test_main_window_pending_wake_wav_and_stt_alternatives_routing(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from shared.system_event_hub import global_event_hub
    import app as assistant_app

    from backend_engine import SettingsManager

    iso_mgr = SettingsManager(config_path=tmp_path / "assistant_settings.json")
    monkeypatch.setattr(global_event_hub, "_system_log_file", tmp_path / "sys.log")
    monkeypatch.setattr(global_event_hub, "_file_handler", None)
    monkeypatch.setattr(global_event_hub, "_root_dir", tmp_path)
    monkeypatch.setattr(assistant_app, "SettingsManager", lambda *a, **kw: iso_mgr)
    monkeypatch.setattr(assistant_app, "load_env_gemini_key", lambda: "")
    monkeypatch.setattr(assistant_app, "play_activation_chime", lambda: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_ensure_autorun_registered", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_check_telegram_bot_autostart", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_check_discord_bot_autostart", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_gmail_monitor", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_sync_voice_listener_from_settings", lambda self, force_start=False: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_discord_bot_bridge_watcher", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_telegram_bot_bridge_watcher", lambda self: None)

    qapp = QApplication.instance() or QApplication([])
    win = assistant_app.MainWindow()

    captured_direct: List[bytes] = []
    submitted: List[tuple] = []

    class _RunningWorker:
        def isRunning(self):
            return True

    win.stt_worker = _RunningWorker()
    win.voice_listener = type("_Dummy", (), {"isRunning": lambda self: True, "state": vl.STATE_IDLE})()
    monkeypatch.setattr(win, "_on_voice_speech_captured", lambda wav: captured_direct.append(wav))
    monkeypatch.setattr(win, "_submit_chat_prompt", lambda text, from_voice=False: submitted.append((text, from_voice)))

    # Пока первый STT ещё проверяет «Ноира», пришедшая следом команда сохраняется в _pending_wake_wav
    win._on_wake_utterance_captured(b"WAV_COMMAND_NEXT")
    assert win._pending_wake_wav == b"WAV_COMMAND_NEXT"

    # Альтернатива «Но Ира» при топ-1 шуме «неврологи» подтверждает активацию и сразу запускает pending-команду
    win._on_wake_stt_alternatives(["неврологи", "Но Ира"])
    assert captured_direct == [b"WAV_COMMAND_NEXT"]
    assert win._pending_wake_wav is None

    # Одиночная команда в N-best гипотезах запускает чат с голосовым режимом
    win._on_wake_stt_alternatives(["Ной рад discord", "Ноира открой discord"])
    assert submitted == [("Ноира открой discord", True)]

    win.telemetry_timer.stop()
    win.todo_timer.stop()
    win._gemini_health_timer.stop()
    if getattr(win, "settings_view", None) is not None:
        win.settings_view.live_console._tail_timer.stop()
        win.settings_view.live_console._status_timer.stop()
        win.settings_view.ram_timer.stop()
    win.voice_listener = None
    win.close()
    win.deleteLater()
    global_event_hub.clear()
    qapp.processEvents()


def test_list_input_devices_skips_wdm_ks_and_detects_non_tuple_default(monkeypatch):
    import types

    class _DefaultPair:
        def __len__(self):
            return 2

        def __getitem__(self, item):
            return [1, 5][item]

    fake_apis = [
        {"name": "MME"},
        {"name": "Windows WASAPI"},
        {"name": "Windows WDM-KS"},
    ]
    fake_devs = [
        {"name": "Microsoft Sound Mapper - Input", "hostapi": 0, "max_input_channels": 2, "default_samplerate": 44100},
        {"name": "Микрофон (4- Fifine Microphone)", "hostapi": 0, "max_input_channels": 1, "default_samplerate": 44100},
        {"name": "Микрофон (4- Fifine Microphone)", "hostapi": 1, "max_input_channels": 1, "default_samplerate": 48000},
        {"name": "Лин. вход (Realtek HD Audio Line input)", "hostapi": 2, "max_input_channels": 2, "default_samplerate": 44100},
    ]
    fake_sd = types.SimpleNamespace(
        query_devices=lambda: fake_devs,
        query_hostapis=lambda: fake_apis,
        default=types.SimpleNamespace(device=_DefaultPair()),
    )
    monkeypatch.setitem(sys.modules, "sounddevice", fake_sd)

    listed = vl.list_input_devices()
    assert all(d["hostapi"] != "Windows WDM-KS" for d in listed)
    assert listed[0]["index"] == 2
    assert listed[0]["hostapi"] == "Windows WASAPI"
    assert listed[0]["is_default"] is True


def test_voice_listener_auto_fallbacks_when_custom_mic_drops_active():
    opened_devices: List[Any] = []
    states: List[str] = []

    class _DroppingThenHealthyStream:
        def __init__(self, idx, listener_ref):
            self.idx = idx
            self.listener_ref = listener_ref
            self.checks = 0

        @property
        def active(self):
            if self.idx == 27:
                # Имитируем реальный обрыв WDM-KS через момент после start()
                return False
            return True

        def start(self):
            if self.idx != 27:
                # На системном микрофоне корректно останавливаем поток через цикл проверки
                self.listener_ref._running = False
                self.listener_ref._stop_event.set()

        def stop(self):
            pass

        def close(self):
            pass

    holder = {}

    def _stream_factory(dev_idx):
        opened_devices.append(dev_idx)
        return _DroppingThenHealthyStream(dev_idx, holder["listener"])

    listener = vl.VoiceListener(
        wake_word_model="noira_ru",
        input_device_index=27,
        vad_model_factory=lambda: _FakeSileroVAD(),
        stream_factory=_stream_factory,
    )
    holder["listener"] = listener
    listener.state_changed.connect(states.append)

    errors: List[str] = []
    listener.error_occurred.connect(errors.append)
    listener.run()

    assert opened_devices == [27, None]
    assert errors == []
    assert vl.STATE_ERROR not in states
