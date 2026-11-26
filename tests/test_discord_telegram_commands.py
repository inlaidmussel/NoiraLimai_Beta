"""Тесты голосовых/текстовых команд Discord (включая вход в войс владельца) и Telegram."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = str(PROJECT_ROOT / "Assistant")
DISCORDBOT_DIR = str(PROJECT_ROOT / "discordbot")
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if ASSISTANT_DIR not in sys.path:
    sys.path.insert(0, ASSISTANT_DIR)


def test_discord_bridge_finds_owner_via_voice_states_and_joins():
    if DISCORDBOT_DIR not in sys.path:
        sys.path.insert(0, DISCORDBOT_DIR)
    import discord_bridge as db_mod

    mgr = db_mod.DiscordBridgeManager()

    class _FakeVoiceClient:
        def __init__(self, guild, channel):
            self.guild = guild
            self.channel = channel
            self._connected = True
            self.moved_to = []

        def is_connected(self):
            return self._connected

        async def move_to(self, ch):
            self.moved_to.append(ch.id)
            self.channel = ch

        async def disconnect(self, force=False):
            self._connected = False

    class _FakeVoiceChannel:
        def __init__(self, cid, name, voice_states=None):
            self.id = cid
            self.name = name
            self.members = []  # пустой кэш members (как без Members Intent)
            self.voice_states = voice_states or {}
            self.connect_calls = 0

        async def connect(self, timeout=12.0, reconnect=True):
            self.connect_calls += 1
            vc = _FakeVoiceClient(self.guild, self)
            self.guild.voice_client = vc
            return vc

    class _FakeGuild:
        def __init__(self, gid, name, channels):
            self.id = gid
            self.name = name
            self.voice_channels = channels
            self.text_channels = []
            self.voice_client = None
            for c in channels:
                c.guild = self

    owner_id = 123456789012345678
    ch_idle = _FakeVoiceChannel(101, "Общий", voice_states={})
    ch_owner = _FakeVoiceChannel(102, "Игровая", voice_states={owner_id: object()})
    ch_music = _FakeVoiceChannel(103, "Музыка", voice_states={})
    guild = _FakeGuild(1, "TestServer", [ch_idle, ch_owner, ch_music])

    fake_bot = SimpleNamespace(
        guilds=[guild],
        voice_clients=[],
        owner_id=owner_id,
        application=None,
        get_cog=lambda _name: None,
        get_guild=lambda gid: guild if gid == 1 else None,
        user=SimpleNamespace(name="NoiraLimai", discriminator="5990", id=999),
    )
    mgr.update_live_state = lambda *a, **kw: asyncio.sleep(0)

    # 1. Находит канал через voice_states и подключается именно к каналу владельца
    found_guild, found_ch = mgr.find_owner_voice_channel(fake_bot)
    assert found_guild is guild
    assert found_ch is ch_owner

    res_join = asyncio.run(mgr._execute_outgoing_command(fake_bot, {"action": "join", "params": {}}))
    assert ch_owner.connect_calls == 1
    assert "#Игровая" in res_join

    # 2. Переход в конкретный канал по имени («Музыка»)
    fake_bot.voice_clients = [guild.voice_client]
    res_move = asyncio.run(mgr._execute_outgoing_command(fake_bot, {"action": "join", "params": {"channel": "Музыка"}}))
    assert guild.voice_client.moved_to == [103]
    assert "#Музыка" in res_move


def test_discord_service_waits_for_bridge_result_and_respects_autostart(monkeypatch, tmp_path):
    import discord_service as ds_mod

    out_file = tmp_path / "discord_outgoing.json"
    cfg_file = tmp_path / "discord_config.json"
    bridge_file = tmp_path / "bot_control_bridge.json"
    cfg_file.write_text(json.dumps({"token": "dummy-token"}), encoding="utf-8")
    bridge_file.write_text(json.dumps({"status": "online", "updated_at": time.time()}), encoding="utf-8")

    monkeypatch.setattr(ds_mod, "DISCORD_OUTGOING_FILE", out_file)
    monkeypatch.setattr(ds_mod, "DISCORD_CONFIG_FILE", cfg_file)
    monkeypatch.setattr(ds_mod, "DISCORD_BRIDGE_FILE", bridge_file)

    svc = ds_mod.DiscordBotService()
    monkeypatch.setattr(svc, "is_running", lambda: True)

    def _simulate_bot_worker():
        for _ in range(30):
            if out_file.exists():
                items = json.loads(out_file.read_text(encoding="utf-8"))
                changed = False
                for it in items:
                    if it.get("status") == "pending":
                        it["status"] = "completed"
                        it["result"] = "Подключилась к вам в #Основной (TestServer)"
                        changed = True
                if changed:
                    out_file.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
                    return
            time.sleep(0.05)

    t = threading.Thread(target=_simulate_bot_worker, daemon=True)
    t.start()
    ok, msg = svc.join_voice()
    t.join(timeout=2.0)

    assert ok is True
    assert "#Основной" in msg

    # Когда бот выключен и auto_start=False (например leave), бот не запускается зря
    monkeypatch.setattr(svc, "is_running", lambda: False)
    started = []
    monkeypatch.setattr(svc, "start_bot", lambda: (started.append(True) or True, "ok"))
    ok_leave, msg_leave = svc.leave_voice()
    assert ok_leave is False
    assert started == []
    assert "не запущен" in msg_leave.lower()


def test_ai_core_discord_and_telegram_natural_commands(monkeypatch, tmp_path):
    import backend_engine as be
    from backend_engine import AssistantAICore, PCActionEngine, SettingsManager, TelemetryService

    settings_mgr = SettingsManager(config_path=tmp_path / "assistant_settings.json")
    core = AssistantAICore(settings_mgr, PCActionEngine(), TelemetryService())

    ds_calls = []
    monkeypatch.setattr(be.global_discord_service, "join_voice", lambda channel="": (ds_calls.append(("join", channel)) or True, f"Подключилась к вам в #{channel or 'Основной'} (TestServer)"))
    monkeypatch.setattr(be.global_discord_service, "leave_voice", lambda: (ds_calls.append(("leave", "")) or True, "Бот отключился от голосового канала."))
    monkeypatch.setattr(be.global_discord_service, "play_music", lambda q: (ds_calls.append(("play", q)) or True, f"Начато воспроизведение: «{q}»"))
    monkeypatch.setattr(be.global_discord_service, "skip_music", lambda: (ds_calls.append(("skip", "")) or True, "Трек пропущен."))
    monkeypatch.setattr(be.global_discord_service, "say_in_voice", lambda t: (ds_calls.append(("say", t)) or True, f"Фраза произнесена: {t}"))
    monkeypatch.setattr(be.global_discord_service, "start_stream", lambda: (ds_calls.append(("stream_start", "")) or True, "Трансляция запущена: http://127.0.0.1:8765"))
    monkeypatch.setattr(be.global_discord_service, "set_volume", lambda v: (ds_calls.append(("volume", v)) or True, f"Громкость: {v}%"))
    monkeypatch.setattr(be.global_discord_service, "get_bridge_status", lambda: {"status": "online", "is_voice_connected": True, "voice_channel_name": "Основной", "player": {"volume": 40, "is_playing": True, "title": "Track A", "queue": []}})
    monkeypatch.setattr(be.global_discord_service, "start_bot", lambda: (ds_calls.append(("bot_start", "")) or True, "Discord-бот запущен!"))

    # 1. Главное обращение пользователя: «Ноира, зайди в войс» -> заходит в войс владельца
    r1 = core.process_query("Ноира, зайди в войс", input_mode="voice")
    assert r1["intent"] == "DISCORD_JOIN"
    assert r1["action_result"]["status"] == "success"
    assert ("join", "") in ds_calls
    assert "Основной" in r1["text"]

    # Латинский STT-вариант «Зайди ко мне в Voice» (как в реальном Google Speech API)
    r1_lat = core.process_query("Зайди ко мне в Voice", input_mode="voice")
    assert r1_lat["intent"] == "DISCORD_JOIN"
    assert ds_calls[-1] == ("join", "")

    # Вариант «зайди в войс где сижу я» и явный канал «зайди в войс Музыка»
    r1b = core.process_query("Ноира, зайди в войс где сижу я", input_mode="voice")
    assert r1b["intent"] == "DISCORD_JOIN"
    assert ds_calls[-1] == ("join", "")

    r1c = core.process_query("зайди в голосовой канал Музыка", input_mode="text")
    assert r1c["intent"] == "DISCORD_JOIN"
    assert ds_calls[-1] == ("join", "музыка")

    # 2. Выход, музыка, громкость, озвучка и стрим в войсе (включая «Voice»)
    assert core.process_query("Ноира, выйди из войса", input_mode="voice")["intent"] == "DISCORD_LEAVE"
    assert core.process_query("выйди из Voice", input_mode="voice")["intent"] == "DISCORD_LEAVE"
    r_play = core.process_query("включи в войсе Король и Шут", input_mode="voice")
    assert r_play["intent"] == "DISCORD_PLAY"
    assert ("play", "Король и Шут") in ds_calls
    assert core.process_query("скипни трек в войсе", input_mode="voice")["intent"] == "DISCORD_SKIP"
    assert core.process_query("скажи в войсе всем привет", input_mode="voice")["intent"] == "DISCORD_SAY"
    assert core.process_query("погромче в дс", input_mode="voice")["intent"] == "DISCORD_VOLUME"
    assert ("volume", 55) in ds_calls
    assert core.process_query("запусти стрим в дс", input_mode="text")["intent"] == "DISCORD_STREAM_START"
    assert core.process_query("запусти дискорд бота", input_mode="text")["intent"] == "DISCORD_BOT_START"

    # Проверка фильтрации сторонних процессов discord_bot.py из другой папки
    import discord_service as ds_mod

    assert ds_mod.DiscordBotService._is_own_bot_cmdline(["C:\\Python315\\pythonw.exe", str(ds_mod.DISCORD_BOT_SCRIPT), "--hidden"]) is True
    assert ds_mod.DiscordBotService._is_own_bot_cmdline(["C:\\Python315\\pythonw.exe", "D:\\antigravity\\PC\\discordbot\\discord_bot.py", "--hidden"]) is False

    # 3. Обычный запуск приложения Discord без слов войс/бот остаётся LAUNCH_APP
    launched = []
    monkeypatch.setattr(core.app_controller, "launch", lambda t: (launched.append(t) or True, "launched"))
    r_app = core.process_query("открой дискорд", input_mode="voice")
    assert r_app["intent"] == "LAUNCH_APP"
    assert launched == ["дискорд"]

    # 4. Telegram команды (непрочитанные, чтение чата, список чатов, статус, вызов в дс, отправка)
    tg_calls = []
    monkeypatch.setattr(
        be.global_tg_service,
        "get_unread_summary",
        lambda limit=8: (True, [{"id": 1, "name": "Паша", "unread_count": 2, "snippet": "Го в доту"}], ""),
    )
    monkeypatch.setattr(
        be.global_tg_service,
        "read_chat_messages",
        lambda t, limit=5: (True, "Паша", [{"sender": "Паша", "text": "Заходи в дс", "time": "10:20"}], ""),
    )
    monkeypatch.setattr(
        be.global_tg_service,
        "get_recent_dialogs",
        lambda limit=12: [{"id": 1, "name": "Паша", "type": "user"}, {"id": 2, "name": "Избранное", "type": "user"}],
    )
    monkeypatch.setattr(be.global_tg_service, "get_account_status", lambda force_refresh=False: {"authorized": True, "username": "@user"})
    monkeypatch.setattr(be.global_tg_service, "send_discord_call", lambda target=None, time_query="", default_chat="Паша": (tg_calls.append(("call", target, time_query)) or True, target, f"го в дс {time_query}".strip(), "ok"))

    r_unr = core.process_query("проверь непрочитанные в тг", input_mode="voice")
    assert r_unr["intent"] == "TELEGRAM_UNREAD"
    assert "Паша" in r_unr["text"]

    r_read = core.process_query("прочитай сообщения от Паши в тг", input_mode="voice")
    assert r_read["intent"] == "TELEGRAM_READ_CHAT"
    assert "Заходи в дс" in r_read["text"]

    r_dlg = core.process_query("список чатов в тг", input_mode="text")
    assert r_dlg["intent"] == "TELEGRAM_DIALOGS"
    assert "Паша" in r_dlg["text"]

    r_st = core.process_query("статус телеграма", input_mode="voice")
    assert r_st["intent"] == "TELEGRAM_STATUS"

    r_call = core.process_query("позови Пашу в дс 15 мин", input_mode="voice")
    assert r_call["intent"] == "TELEGRAM_DISCORD_CALL"

    # 5. Поддержка «Voice громкость 30» и всех форм «ayugram» / «аюграм»
    r_vvol = core.process_query("Voice громкость 30", input_mode="voice")
    assert r_vvol["intent"] == "DISCORD_VOLUME"
    assert ("volume", 30) in ds_calls

    from app_manager import APP_ALIASES, ProcessManager

    for variant in ("ayugram", "Аюграм", "аюграмм", "аю грамм", "аюграма", "ayougram"):
        assert APP_ALIASES.get(variant.lower()) == "ayugram"
        assert "ayugram.exe" in [e.lower() for e in ProcessManager.resolve_process_names(variant)]

    closed = []
    monkeypatch.setattr(core.app_controller, "close", lambda t: (closed.append(t) or True, "closed"))
    r_open_ayu = core.process_query("Ноира, открой ayugram", input_mode="voice")
    assert r_open_ayu["intent"] == "LAUNCH_APP"
    assert "аюграм" in r_open_ayu["text"].lower()
    r_close_ayu = core.process_query("Ноира, закрой аюграм", input_mode="voice")
    assert r_close_ayu["intent"] == "CLOSE_APP"
    assert closed == ["аюграм"]

    # Сообщения/проверка через «в аюграм» и «в ayugram» маршрутизируются в Telegram
    monkeypatch.setattr(be.global_tg_service, "get_known_dialog_names", lambda: ["Паша", "Избранное"])
    monkeypatch.setattr(be.global_tg_service, "get_dialog_aliases", lambda: {"паша": "Паша", "паше": "Паша"})
    sent_tg = []
    monkeypatch.setattr(
        be.global_tg_service,
        "send_messages",
        lambda targets, body: (sent_tg.append((targets, body)) or [(True, targets[0], targets[0], body)]),
    )
    r_send_ayu = core.process_query("Напиши в аюграм Паше заходи в игру", input_mode="text")
    assert r_send_ayu["intent"] == "TELEGRAM_SEND_MESSAGE"
    assert sent_tg == [(["Паша"], "заходи в игру")]

    r_unr_ayu = core.process_query("Проверь непрочитанные в ayugram", input_mode="voice")
    assert r_unr_ayu["intent"] == "TELEGRAM_UNREAD"
