"""Unit-тесты для discordbot/security.py с полной изоляцией ФС и без реального Discord API."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from discordbot import security


def _isolate_security_paths(monkeypatch, tmp_path):
    auth_file = tmp_path / "authorized_users.json"
    dc_cfg = tmp_path / "discord_config.json"
    asst_cfg = tmp_path / "integrations_config.json"
    tg_cfg = tmp_path / "bot_config.json"

    monkeypatch.setattr(security, "AUTH_USERS_FILE", auth_file)
    monkeypatch.setattr(security, "DISCORD_CONFIG_FILE", dc_cfg)
    monkeypatch.setattr(security, "ASSISTANT_CONFIG_FILE", asst_cfg)
    monkeypatch.setattr(security, "TG_CONFIG_FILE", tg_cfg)
    return auth_file, dc_cfg, asst_cfg, tg_cfg


def test_master_password_priority(monkeypatch, tmp_path):
    _, dc_cfg, asst_cfg, tg_cfg = _isolate_security_paths(monkeypatch, tmp_path)

    assert security.get_current_master_password() == ""

    tg_cfg.write_text(json.dumps({"master_password": "  tg_pass  "}), encoding="utf-8")
    assert security.get_current_master_password() == "tg_pass"

    asst_cfg.write_text(
        json.dumps({"telegram_bot": {"master_password": "asst_pass"}}),
        encoding="utf-8",
    )
    assert security.get_current_master_password() == "asst_pass"

    dc_cfg.write_text(json.dumps({"master_password": "dc_pass"}), encoding="utf-8")
    assert security.get_current_master_password() == "dc_pass"


def test_security_manager_authorize_deauthorize_and_clear(monkeypatch, tmp_path):
    auth_file, dc_cfg, _, _ = _isolate_security_paths(monkeypatch, tmp_path)
    dc_cfg.write_text(json.dumps({"authorized_users": [200]}), encoding="utf-8")

    mgr = security.DiscordSecurityManager()
    assert mgr.is_authorized(200) is True
    assert mgr.is_authorized(100) is False

    assert mgr.authorize(100) is True
    assert mgr.is_authorized(100) is True

    saved_auth = json.loads(auth_file.read_text(encoding="utf-8"))
    saved_dc = json.loads(dc_cfg.read_text(encoding="utf-8"))
    assert saved_auth["users"] == [100, 200]
    assert saved_dc["authorized_users"] == [100, 200]

    assert mgr.deauthorize(100) is True
    assert mgr.is_authorized(100) is False
    assert mgr.deauthorize(999) is False

    mgr.clear_all()
    assert mgr.authorized_users == set()
    assert json.loads(auth_file.read_text(encoding="utf-8"))["users"] == []


def test_require_auth_check_blocks_unauthorized_and_allows_authorized(monkeypatch, tmp_path):
    _, dc_cfg, _, _ = _isolate_security_paths(monkeypatch, tmp_path)
    dc_cfg.write_text(json.dumps({"master_password": "secret"}), encoding="utf-8")

    isolated_mgr = security.DiscordSecurityManager()
    monkeypatch.setattr(security, "global_security", isolated_mgr)

    # Оборачиваем dummy coroutine, чтобы получить check predicate от commands.check
    @security.require_auth()
    async def dummy_cmd(ctx):
        return True

    check_fn = dummy_cmd.__commands_checks__[0]

    ctx_unauth = SimpleNamespace(
        author=SimpleNamespace(id=555),
        guild=SimpleNamespace(name="TestGuild"),
        bot=SimpleNamespace(user=SimpleNamespace(mention="@Bot")),
        send=AsyncMock(),
    )
    allowed = asyncio.run(check_fn(ctx_unauth))
    assert allowed is False
    assert 555 in isolated_mgr.pending_commands
    ctx_unauth.send.assert_awaited_once()

    isolated_mgr.authorize(555)
    ctx_auth = SimpleNamespace(
        author=SimpleNamespace(id=555),
        guild=None,
        bot=SimpleNamespace(user=SimpleNamespace(mention="@Bot")),
        send=AsyncMock(),
    )
    assert asyncio.run(check_fn(ctx_auth)) is True
    ctx_auth.send.assert_not_awaited()
