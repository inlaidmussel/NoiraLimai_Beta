"""Unit-тесты для SystemEventHub, tail-мониторинга логов ботов и LiveConsolePanel в SettingsMainView."""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

from shared.system_event_hub import SystemEventHub, _HubLoggingHandler

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_event_hub_emit_probe_error_filtering_and_ring_buffer(tmp_path):
    hub = SystemEventHub(max_events=5, system_log_file=tmp_path / "sys.log", root_dir=tmp_path)

    hub.emit("noira", "INFO", "MainWindow", "Окно открыто")
    hub.probe("Google Gemini API", "success", "200 OK")
    hub.emit("telegram", "DEBUG", "Telethon", "Отладочный пакет")
    hub.emit("discord", "WARNING", "Voice", "Переподключение к войсу")
    try:
        raise RuntimeError("boom_err")
    except RuntimeError as exc:
        hub.error("telegram", "Userbot", "Сбой отправки", exc=exc)

    rev, counts, all_non_debug = hub.get_snapshot(source_filter="all", include_debug=False)
    assert rev == 5
    assert counts["total"] == 5
    assert counts["errors"] == 1
    assert counts["warnings"] == 1
    assert len(all_non_debug) == 4  # DEBUG скрыт

    _, _, err_only = hub.get_snapshot(only_errors=True, include_debug=True)
    assert len(err_only) == 2
    assert err_only[1].level == "ERROR"
    assert "boom_err" in err_only[1].details

    _, _, dc_only = hub.get_snapshot(source_filter="discord")
    assert len(dc_only) == 1
    assert dc_only[0].component == "Voice"

    _, _, search_hit = hub.get_snapshot(search_text="gemini")
    assert len(search_hit) == 1
    assert search_hit[0].source == "probe"

    # Проверка вытеснения из ограниченного буфера (max_events=5) и корректности счётчиков
    hub.emit("noira", "INFO", "AIWorker", "Событие 6")
    hub.emit("discord", "INFO", "Player", "Событие 7")
    _, counts_after, items_after = hub.get_snapshot(include_debug=True)
    assert len(items_after) == 5
    assert counts_after["total"] == 5
    assert counts_after["probe"] == 0

    hub.clear()
    _, counts_cleared, items_cleared = hub.get_snapshot(include_debug=True)
    assert counts_cleared["total"] == 0
    assert items_cleared == []


def test_hub_logging_handler_routing_and_tracebacks(tmp_path):
    hub = SystemEventHub(max_events=50, system_log_file=tmp_path / "sys.log", root_dir=tmp_path)
    handler = _HubLoggingHandler(hub)

    dc_log = logging.getLogger("Test.DiscordBot")
    tg_log = logging.getLogger("Test.TelegramUser")
    noira_log = logging.getLogger("Test.NoiraApp")
    for lg in (dc_log, tg_log, noira_log):
        lg.setLevel(logging.INFO)
        lg.propagate = False
        lg.addHandler(handler)

    try:
        dc_log.info("Бот вошел в голосовой канал")
        tg_log.warning("Таймаут MTProto, повтор...")
        try:
            1 / 0
        except ZeroDivisionError:
            noira_log.exception("Критическое исключение")
    finally:
        for lg in (dc_log, tg_log, noira_log):
            lg.removeHandler(handler)

    _, counts, items = hub.get_snapshot()
    assert counts["discord"] == 1
    assert counts["telegram"] == 1
    assert counts["noira"] == 1
    assert counts["warnings"] == 1
    assert counts["errors"] == 1
    assert "ZeroDivisionError" in items[2].details


def test_poll_external_sources_incremental_tail_and_rotation(tmp_path):
    (tmp_path / "Assistant").mkdir()
    (tmp_path / "tgbotforpc").mkdir()
    (tmp_path / "discordbot").mkdir()

    tg_log = tmp_path / "tgbotforpc" / "userbot.log"
    dc_log = tmp_path / "discordbot" / "discord_bot.log"
    as_stdio = tmp_path / "Assistant" / "assistant_stdio.log"
    dc_act = tmp_path / "discordbot" / "discord_activity.json"

    tg_log.write_text("2026-11-25 10:00:01 | INFO | Userbot готов к работе\n", encoding="utf-8")
    dc_log.write_text("2026-11-25 10:00:02,100 [INFO] DiscordBot: Голосовой шлюз подключён\n", encoding="utf-8")
    as_stdio.write_text("2026-11-25 10:00:03 [SystemEventHub] echo_skip\n", encoding="utf-8")
    dc_act.write_text(
        json.dumps([{"id": "ev1", "time": "10:00:04", "timestamp": 100.0, "category": "music", "title": "Трек 1", "status": "success"}]),
        encoding="utf-8",
    )

    hub = SystemEventHub(max_events=100, system_log_file=tmp_path / "sys.log", root_dir=tmp_path)
    added1 = hub.poll_external_sources(initial_lines=20)
    assert added1 == 3  # SystemEventHub echo пропущен

    # Повторный вызов без новых данных ничего не дублирует
    assert hub.poll_external_sources() == 0

    # Дописываем ошибку в discord_bot.log
    with open(dc_log, "a", encoding="utf-8") as f:
        f.write("2026-11-25 10:01:00,200 [ERROR] DiscordBot: Ошибка ffmpeg\n")

    added2 = hub.poll_external_sources()
    assert added2 == 1
    _, counts, items = hub.get_snapshot(only_errors=True)
    assert counts["errors"] == 1
    assert "Ошибка ffmpeg" in items[-1].title

    # Имитация ротации файла (размер уменьшился)
    tg_log.write_text("2026-11-25 10:02:00 | WARNING | Переподключение TG\n", encoding="utf-8")
    added3 = hub.poll_external_sources()
    assert added3 == 1
    _, _, tg_items = hub.get_snapshot(source_filter="telegram")
    assert tg_items[-1].level == "WARNING"


def test_settings_view_live_console_panel_offscreen(monkeypatch, tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    assistant_dir = str(PROJECT_ROOT / "Assistant")
    if assistant_dir not in sys.path:
        sys.path.insert(0, assistant_dir)

    from PySide6.QtWidgets import QApplication
    from config_manager import ConfigManager
    import settings_view
    from shared.system_event_hub import global_event_hub

    monkeypatch.setattr(global_event_hub, "_system_log_file", tmp_path / "system_events.log")
    monkeypatch.setattr(global_event_hub, "_file_handler", None)
    monkeypatch.setattr(global_event_hub, "_root_dir", tmp_path)
    global_event_hub.clear()

    qapp = QApplication.instance() or QApplication([])
    cfg_mgr = ConfigManager(tmp_path / "config.json")
    view = settings_view.SettingsMainView(config_mgr=cfg_mgr)

    assert hasattr(view, "live_console")
    assert hasattr(view, "tab_params_btn")
    assert hasattr(view, "tab_console_btn")

    view.switch_to_console()
    assert view.tab_stack.currentWidget() is view.live_console

    global_event_hub.emit("probe", "ERROR", "TestProbe", "Проба теста консоли", "connection refused")
    view.live_console._sync_from_hub(force_rebuild=True)
    rendered = view.live_console.console_view.toPlainText()
    assert "Проба теста консоли" in rendered
    assert "connection refused" in rendered
    assert "1" in view.tab_console_btn.text() and "ошиб" in view.tab_console_btn.text().lower()

    view.live_console.errors_btn.setChecked(True)
    view.live_console._toggle_errors_only()
    assert "Проба теста консоли" in view.live_console.console_view.toPlainText()

    view.live_console._tail_timer.stop()
    view.live_console._status_timer.stop()
    view.ram_timer.stop()
    view.close()
    global_event_hub.clear()
    qapp.processEvents()
