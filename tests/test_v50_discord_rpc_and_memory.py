import json
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

ASSISTANT_DIR = Path(__file__).resolve().parent.parent / "Assistant"
if str(ASSISTANT_DIR) not in sys.path:
    sys.path.insert(0, str(ASSISTANT_DIR))

from contextual_memory import ContextualMemoryEngine
from discord_rpc_service import DiscordRPCManager
from memory_cleaner_view import MemoryCleanerView
from youtube_downloader_view import YouTubeDownloaderWidget
from noira_music_widgets import MusicSettingsTabWidget
from music_player_controller import MusicPlayerController


def _app() -> QApplication:
    app = QApplication.instance()
    return app if app is not None else QApplication([])


def test_discord_rpc_manager_priorities_and_config(tmp_path):
    cfg_path = tmp_path / "discord_rpc_config.json"
    rpc = DiscordRPCManager(config_path=cfg_path)
    rpc.set_enabled(False)
    rpc.set_client_id("999888777666555444")

    rpc2 = DiscordRPCManager(config_path=cfg_path)
    assert rpc2.enabled is False
    assert rpc2.client_id == "999888777666555444"

    # Когда музыка не играет -> пустой payload (никаких данных о ПК)
    assert rpc2.build_presence_payload(now_unix=1700000000.0) == {}

    # Играющий трек в стиле Spotify: ActivityType.LISTENING (2), чистая обложка, альбом в large_text
    rpc2.update_music_state(
        status="playing",
        title="Повод",
        artist="MORGENSHTERN",
        album="Повод (Single)",
        cover_url="https://avatars.yandex.net/get-music-content/1/cover.png",
        pos_ms=30000,
        dur_ms=180000,
    )
    p_play = rpc2.build_presence_payload(now_unix=1700000100.0)
    assert p_play["activity_type"] == 2
    assert p_play["details"] == "Повод"
    assert p_play["state"] == "MORGENSHTERN"
    assert p_play["large_image"] == "https://avatars.yandex.net/get-music-content/1/cover.png"
    assert p_play["large_text"] == "Повод (Single)"
    assert "small_image" not in p_play and "small_text" not in p_play
    assert p_play["start"] == 1700000070
    assert p_play["end"] == 1700000250

    # На паузе статус сразу очищается ({} -> rpc.clear())
    rpc2.update_music_state(
        status="paused",
        title="Local Track",
        artist="Artist",
        cover_url="",
    )
    assert rpc2.build_presence_payload(now_unix=1700000100.0) == {}


def test_contextual_memory_engine_habits_and_llm_block(tmp_path):
    mem_path = tmp_path / "contextual_memory.json"
    mem = ContextualMemoryEngine(path=mem_path)

    # 1. Память процессов RAM
    assert mem.record_process_kill("DiscordUpdate.exe") == 1
    assert mem.is_recommended_to_kill("DiscordUpdate.exe") is False
    assert mem.record_process_kill("DiscordUpdate.exe") == 2
    assert mem.is_recommended_to_kill("DiscordUpdate.exe") is True

    mem.add_protected_process("cs2.exe")
    mem.record_process_kill("cs2.exe")
    mem.record_process_kill("cs2.exe")
    assert mem.is_recommended_to_kill("cs2.exe") is False

    # 2. Раздельные папки MP4 / MP3 и качество
    mem.set_youtube_pref(mode="mp4", folder_path="D:/Videos", quality="1080p")
    mem.set_youtube_pref(mode="mp3", folder_path="D:/Music", quality="320k")
    prefs = mem.get_youtube_prefs()
    assert prefs["mp4_dir"] == "D:/Videos"
    assert prefs["mp3_dir"] == "D:/Music"
    assert prefs["preferred_quality"] == "1080p"
    assert prefs["preferred_audio_quality"] == "320k"

    # 3. Обучение в чате и алиасы
    ok, msg = mem.try_learn_from_chat('запомни: когда я говорю "режим катки", запускай сценарий Dota2')
    assert ok is True and "режим катки" in msg
    al = mem.match_alias("Включи режим катки пожалуйста")
    assert al is not None and al["action"] == "сценарий Dota2"

    ok_f, _ = mem.try_learn_from_chat("запомни: я предпочитаю тёмную тему")
    assert ok_f is True

    # Перезагрузка с диска и проверка LLM-блока
    mem2 = ContextualMemoryEngine(path=mem_path)
    ctx = mem2.build_llm_context_block(active_profile="Игровой режим")
    assert "[Локальный контекст ПК и привычки пользователя]" in ctx
    assert "D:/Videos" in ctx and "D:/Music" in ctx
    assert "cs2.exe" in ctx
    assert "режим катки" in ctx


def test_ui_widgets_expose_rpc_and_memory_controls():
    _app()
    class _DummyEngine:
        def get_memory_stats(self):
            return {"used_gb": 8.0, "total_gb": 16.0, "percent": 50}
        def get_top_memory_hogs(self, limit=15):
            return []
    mc = MemoryCleanerView(action_engine=_DummyEngine())
    assert mc.findChild(type(mc.smart_clean_btn), "SmartCleanRamBtn") is not None

    yt = YouTubeDownloaderWidget()
    assert yt.findChild(type(yt.choose_dir_btn), "YouTubeChooseDirBtn") is not None
    assert yt.findChild(type(yt.quality_combo), "YouTubeQualityCombo") is not None

    ctrl = MusicPlayerController(store=None, ym_service=None)
    ms = MusicSettingsTabWidget(ctrl)
    assert ms.findChild(type(ms.music_discord_rpc_cb), "MusicDiscordRpcCheckBox") is not None
