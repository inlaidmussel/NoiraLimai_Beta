"""Unit-тесты для antigravity_bridge.py с моками файловой системы."""

from __future__ import annotations

import json
import os

import antigravity_bridge
from antigravity_bridge import AntigravityBridge


def test_get_active_conversation_id_picks_latest_non_dot_dir(monkeypatch, tmp_path):
    brain_dir = tmp_path / "brain"
    brain_dir.mkdir()
    (brain_dir / ".hidden").mkdir()
    (brain_dir / "scratch").mkdir()
    old_conv = brain_dir / "conv-old"
    new_conv = brain_dir / "conv-new"
    old_conv.mkdir()
    new_conv.mkdir()
    os.utime(old_conv, (1000, 1000))
    os.utime(new_conv, (2000, 2000))

    monkeypatch.setattr(antigravity_bridge, "BRAIN_BASE_DIR", brain_dir)
    assert AntigravityBridge.get_active_conversation_id() == "conv-new"


def test_send_to_antigravity_validates_empty_and_writes_files(monkeypatch, tmp_path):
    brain_dir = tmp_path / "brain"
    conv_dir = brain_dir / "conv-12345678"
    conv_dir.mkdir(parents=True)
    bridge_log = tmp_path / "antigravity_bridge.json"

    monkeypatch.setattr(antigravity_bridge, "BRAIN_BASE_DIR", brain_dir)
    monkeypatch.setattr(antigravity_bridge, "BRIDGE_LOG_FILE", bridge_log)

    ok_empty, _, _ = AntigravityBridge.send_to_antigravity("   ")
    assert ok_empty is False

    ok, msg, meta = AntigravityBridge.send_to_antigravity("Проверь статус", sender="Tester")
    assert ok is True
    assert "Проверь статус" in msg
    assert meta["conversation_id"] == "conv-12345678"

    undelivered_file = conv_dir / ".system_generated" / "messages" / "undelivered" / f"{meta['msg_id']}.json"
    assert undelivered_file.exists()
    payload = json.loads(undelivered_file.read_text(encoding="utf-8"))
    assert payload["sender"] == "Tester"
    assert "Проверь статус" in payload["content"]

    log_entries = json.loads(bridge_log.read_text(encoding="utf-8"))
    assert len(log_entries) == 1
    assert log_entries[0]["id"] == meta["msg_id"]
    assert log_entries[0]["status"] == "delivered_to_antigravity"


def test_post_reply_and_get_status(monkeypatch, tmp_path):
    brain_dir = tmp_path / "brain"
    (brain_dir / "conv-abcd").mkdir(parents=True)
    bridge_log = tmp_path / "antigravity_bridge.json"

    monkeypatch.setattr(antigravity_bridge, "BRAIN_BASE_DIR", brain_dir)
    monkeypatch.setattr(antigravity_bridge, "BRIDGE_LOG_FILE", bridge_log)

    assert AntigravityBridge.post_reply_from_antigravity("No file yet") is False

    _, _, meta = AntigravityBridge.send_to_antigravity("Задача 1")
    short_id = meta["msg_id"][:8]
    assert AntigravityBridge.post_reply_from_antigravity("Готово!", task_id=short_id) is True

    status = AntigravityBridge.get_status()
    assert status["total_bridged_tasks"] == 1
    assert status["last_task"]["status"] == "completed"
    assert status["last_task"]["reply"] == "Готово!"


def test_send_telegram_notification_uses_auth_users_and_control_bridge(monkeypatch, tmp_path):
    auth_file = tmp_path / "authorized_users.json"
    control_bridge = tmp_path / "control_bridge.json"
    auth_file.write_text(json.dumps({"users": [998877]}), encoding="utf-8")

    monkeypatch.setattr(antigravity_bridge, "AUTH_USERS_FILE", auth_file)
    monkeypatch.setattr(antigravity_bridge, "CONTROL_BRIDGE_FILE", control_bridge)

    assert AntigravityBridge.send_telegram_notification("Привет из теста!") is True
    payload = json.loads(control_bridge.read_text(encoding="utf-8"))
    assert payload["action"] == "send_message"
    assert payload["chat_id"] == 998877
    assert payload["text"] == "Привет из теста!"
