"""Unit-тесты для Assistant/config_manager.py."""

from __future__ import annotations

import json

from Assistant import config_manager


def test_config_manager_creates_default_and_merges_partial(monkeypatch, tmp_path):
    cfg_path = tmp_path / "config.json"
    legacy_path = tmp_path / "assistant_settings.json"
    monkeypatch.setattr(config_manager, "LEGACY_SETTINGS_PATH", legacy_path)

    mgr = config_manager.ConfigManager(config_path=cfg_path)
    assert cfg_path.exists()
    assert legacy_path.exists()
    assert mgr.get_language() == "ru"
    assert mgr.get_city() == "Москва"
    assert mgr.get_ram_limit_mb() == 2048

    # Частичное обновление на диске должно смержиться с дефолтами location
    cfg_path.write_text(
        json.dumps({"language": "en", "location": {"city": "Berlin"}}),
        encoding="utf-8",
    )
    mgr2 = config_manager.ConfigManager(config_path=cfg_path)
    assert mgr2.get_language() == "en"
    assert mgr2.get_city() == "Berlin"
    assert mgr2.config["location"]["country"] == "Россия"


def test_config_manager_setters_clamping_and_legacy_sync(monkeypatch, tmp_path):
    cfg_path = tmp_path / "config.json"
    legacy_path = tmp_path / "assistant_settings.json"
    monkeypatch.setattr(config_manager, "LEGACY_SETTINGS_PATH", legacy_path)

    mgr = config_manager.ConfigManager(config_path=cfg_path)
    assert mgr.set_language("de") is True
    assert mgr.set_location("Munich", region="Bavaria", country="Germany", auto_detected=True) is True
    assert mgr.set_theme("light") is True
    assert mgr.set_ram_limit_mb(128) is True
    assert mgr.get_ram_limit_mb() == 512

    assert mgr.set_ram_limit_mb(32768) is True
    assert mgr.get_ram_limit_mb() == 8192

    legacy = json.loads(legacy_path.read_text(encoding="utf-8"))
    assert legacy["theme"] == "light"

    mgr.set_theme("dark")
    legacy_dark = json.loads(legacy_path.read_text(encoding="utf-8"))
    assert legacy_dark["theme"] == "dark_modern"
