"""Unit-тесты для общих модулей shared/activity_logger.py, shared/logging_utils.py и apply_dave_patch.py."""

from __future__ import annotations

import json
import sys
import threading

import apply_dave_patch
from shared.activity_logger import DiscordActivityLogger, TelegramActivityLogger
from shared.logging_utils import RotatingStreamWrapper, create_rotating_handler, setup_background_stdio


def test_discord_and_telegram_activity_loggers_isolated(tmp_path):
    dc_logger = DiscordActivityLogger(
        log_file=tmp_path / "dc.log",
        json_file=tmp_path / "dc.json",
    )
    dc_logger.log_music("Воспроизведение", "Test Track", user="Owner", server="Srv", channel="Voice", details="80%")
    events = dc_logger.get_events(limit=10, category="music")
    assert len(events) == 1
    assert events[0]["server"] == "Srv"
    assert events[0]["channel"] == "Voice"
    assert (tmp_path / "dc.log").exists()

    tg_logger = TelegramActivityLogger(
        log_file=tmp_path / "tg.log",
        json_file=tmp_path / "tg.json",
        bridge_file=tmp_path / "bridge.json",
    )
    tg_logger.log_command("/status", user="@owner", details="CPU 10%")
    assert len(tg_logger.get_events()) == 1
    bridge_data = json.loads((tmp_path / "bridge.json").read_text(encoding="utf-8"))
    assert len(bridge_data) == 1
    assert bridge_data[0]["status"] == "completed"

    assert tg_logger.clear() is True
    assert tg_logger.get_events() == []


def test_rotating_stream_wrapper_and_background_stdio(monkeypatch, tmp_path):
    log_path = tmp_path / "stdio.log"
    handler = create_rotating_handler(log_path, max_bytes=1024, backup_count=2)
    stream = RotatingStreamWrapper(handler, stream_label="STDERR")
    stream.write("first ")
    stream.write("line\nsecond")
    stream.flush()
    handler.close()

    text = log_path.read_text(encoding="utf-8")
    assert "first line" in text
    assert "second" in text

    # Тест setup_background_stdio при None stdout/stderr без побочных эффектов для pytest
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(sys, "excepthook", sys.__excepthook__)
    if hasattr(threading, "excepthook"):
        monkeypatch.setattr(threading, "excepthook", threading.__excepthook__)
    bg_log = tmp_path / "bg.log"
    bg_handler = setup_background_stdio(bg_log)
    assert bg_handler is not None
    print("captured background line")
    sys.stdout.flush()
    bg_handler.close()
    assert "captured background line" in bg_log.read_text(encoding="utf-8")


def test_apply_dave_patch_check_or_apply_file_idempotent(tmp_path):
    target = tmp_path / "sample.py"
    hunks = [("Replace greeting", "hello_old()", "hello_new()")]
    target.write_text("def f():\n    return hello_old()\n", encoding="utf-8")

    applied, already, unmatched = apply_dave_patch.check_or_apply_file(target, hunks, dry_run=True)
    assert (applied, already, unmatched) == (1, 0, 0)
    assert "hello_old()" in target.read_text(encoding="utf-8")

    applied, already, unmatched = apply_dave_patch.check_or_apply_file(target, hunks, dry_run=False)
    assert (applied, already, unmatched) == (1, 0, 0)
    assert target.with_suffix(".py.bak").exists()
    assert "hello_new()" in target.read_text(encoding="utf-8")

    # Повторный запуск ничего не ломает и определяет, что патч уже применён
    applied2, already2, unmatched2 = apply_dave_patch.check_or_apply_file(target, hunks, dry_run=False)
    assert (applied2, already2, unmatched2) == (0, 1, 0)
