"""Unit- и интеграционные тесты исправлений и нововведений NoiraLimai v3.1."""

import imaplib
import json
import ssl
import sys
import types
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT_DIR / "Assistant"
DISCORDBOT_DIR = ROOT_DIR / "discordbot"
SHARED_DIR = ROOT_DIR / "shared"
for p in (str(ROOT_DIR), str(ASSISTANT_DIR), str(DISCORDBOT_DIR), str(SHARED_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)


# ---------------------------------------------------------------------------
# 1. ScenarioManager: сценарий Dota2 не должен создаваться по умолчанию
# ---------------------------------------------------------------------------
def test_scenario_manager_no_default_dota2_on_missing_or_empty(tmp_path):
    import scenario_manager as sm_mod

    scen_file = tmp_path / "scenarios.json"
    mgr = sm_mod.ScenarioManager(storage_path=scen_file)
    assert mgr.get_all_scenarios() == []
    assert not any(s.id == "scen_dota2" or s.name.lower() == "dota2" for s in mgr.get_all_scenarios())

    # Пустой массив [] на диске тоже остаётся пустым после перезапуска
    scen_file.write_text("[]", encoding="utf-8")
    mgr_reloaded = sm_mod.ScenarioManager(storage_path=scen_file)
    assert mgr_reloaded.get_all_scenarios() == []


# ---------------------------------------------------------------------------
# 2. Gmail IMAP: SSL OP_IGNORE_UNEXPECTED_EOF, STATUS и повтор при обрыве TLS
# ---------------------------------------------------------------------------
def test_gmail_verify_uses_ssl_tolerance_status_and_retry():
    import gmail_service as gs

    ctx = gs._create_imap_ssl_context()
    if hasattr(ssl, "OP_IGNORE_UNEXPECTED_EOF"):
        assert (ctx.options & ssl.OP_IGNORE_UNEXPECTED_EOF) != 0

    assert gs._is_transient_imap_error(ssl.SSLEOFError("EOF occurred in violation of protocol")) is True
    assert gs._is_transient_imap_error(TimeoutError("timed out")) is True

    calls = {"count": 0}

    class _FakeMail:
        def login(self, email_addr, password):
            calls["count"] += 1
            if calls["count"] == 1:
                raise ssl.SSLEOFError("[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol")
            return ("OK", [b"Logged in"])

        def status(self, mailbox, criteria):
            assert mailbox == "INBOX"
            assert "UNSEEN" in criteria
            return ("OK", [b'"INBOX" (UNSEEN 4)'])

        def logout(self):
            return ("BYE", [])

    created_timeouts = []

    def _fake_imap4_ssl(host, port, ssl_context=None, timeout=None):
        created_timeouts.append(timeout)
        assert ssl_context is not None
        return _FakeMail()

    with patch.object(gs.imaplib, "IMAP4_SSL", side_effect=_fake_imap4_ssl), patch.object(gs.time, "sleep"):
        ok, msg, unread = gs.verify_gmail_credentials("user@gmail.com", "abcd efgh ijkl mnop")

    assert ok is True
    assert unread == 4
    assert "4" in msg
    assert calls["count"] == 2
    assert created_timeouts == [18, 18]


def test_gmail_verify_distinguishes_auth_error():
    import gmail_service as gs

    class _AuthFailMail:
        def login(self, email_addr, password):
            raise imaplib.IMAP4.error(b"[AUTHENTICATIONFAILED] Invalid credentials (Failure)")

        def logout(self):
            return ("BYE", [])

    with patch.object(gs.imaplib, "IMAP4_SSL", return_value=_AuthFailMail()):
        ok, msg, unread = gs.verify_gmail_credentials("user@gmail.com", "badpass1234567890")

    assert ok is False
    assert unread == 0
    assert "авторизации" in msg.lower()


# ---------------------------------------------------------------------------
# 3. Шапка GUI: Limai status pill не затирается фоновым Gemini health-check
# ---------------------------------------------------------------------------
def test_limai_status_pill_not_overwritten_by_gemini_health(monkeypatch):
    from PySide6.QtWidgets import QApplication
    import app as app_mod
    import shared.local_llm as local_llm_mod

    qapp = QApplication.instance() or QApplication([])

    fake_self = SimpleNamespace()
    fake_self._active_ai_engine = "limai"
    fake_self._gemini_health_checking = False
    fake_self.status_badge_lbl = MagicMock()
    fake_self.status_pill = MagicMock()
    fake_self.integrations_view = MagicMock()
    fake_self.settings_mgr = MagicMock()
    fake_self.settings_mgr.get_api_key.return_value = ""
    fake_self.settings_mgr.get_ai_settings.return_value = {"ai_engine": "limai", "limai_model_key": "qwen2.5-1.5b"}
    fake_self._set_status_pill_style = lambda color, label: fake_self.status_badge_lbl.setText(label)

    # Проверяем _on_health_timer_tick при active_engine == "limai"
    fake_self._refresh_limai_pill = lambda: app_mod.MainWindow._refresh_limai_pill(fake_self)
    fake_self._check_gemini_health_async = lambda force=False: app_mod.MainWindow._check_gemini_health_async(fake_self, force=force)

    fake_status = {
        "model_downloaded": True,
        "installed": True,
        "llama_installed": True,
        "ready": True,
        "device_label": "GPU CUDA",
        "model_label": "1.5B",
    }
    with patch.object(local_llm_mod, "get_limai_status", return_value=fake_status):
        app_mod.MainWindow._on_health_timer_tick(fake_self)
        app_mod.MainWindow._check_gemini_health_async(fake_self, force=True)
        app_mod.MainWindow._on_integrations_gemini_status(fake_self, "no_key", "Нет ключа")

    texts = [call.args[0] for call in fake_self.status_badge_lbl.setText.call_args_list]
    assert texts, "Ожидались обновления статус-пилюли для Limai"
    assert all("Нет Gemini ключа" not in t for t in texts)
    assert any("Limai" in t for t in texts)
    assert qapp is not None


# ---------------------------------------------------------------------------
# 4. Backend v3.1: CLEAR_HISTORY, DAILY_BRIEFING, FIND_FILES, autostart, scenario
# ---------------------------------------------------------------------------
def test_backend_v31_intents_and_bugfixes(tmp_path):
    import backend_engine as be_mod

    core = be_mod.AssistantAICore.__new__(be_mod.AssistantAICore)
    core.conversation_history = [{"role": "user", "text": "привет"}, {"role": "assistant", "text": "привет!"}]
    core.weather_service = MagicMock()
    core.weather_service.get_weather_for_query.return_value = SimpleNamespace(
        emoji="☀️", ru_name="Москва", formatted_temp="+18°C", condition="Ясно", wind_speed_ms=3.0
    )
    core.rates_service = MagicMock()
    core.rates_service.get_rates.return_value = {"usd_rub": "92.5", "eur_rub": "99.1", "btc_usd": "95000"}
    core.todo_service = MagicMock()
    core.todo_service.get_all_tasks.return_value = [SimpleNamespace(title="Тестовая задача", is_active=True)]
    core.telemetry = MagicMock()
    core.telemetry.get_snapshot.return_value = SimpleNamespace(cpu_percent=12.0, ram_percent=41.0, disk_c_free_gb=120.0)

    # CLEAR_HISTORY
    res_clear = core._process_v31_intent("забудь разговор", "забудь разговор")
    assert res_clear is not None
    assert res_clear["intent"] == "CLEAR_HISTORY"
    assert core.conversation_history == []

    # DAILY_BRIEFING
    res_brief = core._process_v31_intent("сводка дня", "сводка дня")
    assert res_brief is not None
    assert res_brief["intent"] == "DAILY_BRIEFING"
    assert "Москва" in res_brief["text"]
    assert "92.5" in res_brief["text"]
    assert "Тестовая задача" in res_brief["text"]

    # FIND_FILES (без вызова LLM)
    target_file = tmp_path / "noira_budget_v31.txt"
    target_file.write_text("ok", encoding="utf-8")
    with patch.dict("os.environ", {"NOIRA_DOWNLOADS_DIR": str(tmp_path)}):
        res_find = core._process_v31_intent("найди файл noira_budget_v31", "найди файл noira_budget_v31")
    assert res_find is not None
    assert res_find["intent"] == "FIND_FILES"
    assert "noira_budget_v31.txt" in res_find["text"]

    # Custom command scenario tuple unpacking bugfix
    fake_block = SimpleNamespace(get_type_label=lambda: "Открыть")
    core.scenario_manager = MagicMock()
    core.scenario_manager.find_scenario.return_value = SimpleNamespace(name="Работа")
    core.scenario_manager.execute_scenario.return_value = (True, [(fake_block, True, "Открыто")])
    fake_cmd = SimpleNamespace(id="cmd1", name="Старт", action_type="scenario", target="Работа", value="")
    res_scen = core._execute_custom_command(fake_cmd)
    assert res_scen["intent"] == "CUSTOM_COMMAND"
    assert "Открыть" in res_scen["text"] and "Открыто" in res_scen["text"]


def test_backend_autostart_intent_calls_set_windows_autostart():
    import backend_engine as be_mod
    import custom_commands as cc_mod
    import telegram_bot_service as tg_mod

    tg_mock = MagicMock()
    tg_mock.set_windows_autostart.return_value = (True, "Автозапуск включён")

    core = be_mod.AssistantAICore.__new__(be_mod.AssistantAICore)
    core._streamed_chunks_emitted = False
    core.settings_mgr = MagicMock()
    core.app_controller = MagicMock()
    core._process_v31_intent = lambda *args, **kwargs: None
    core._process_v30_intent = lambda *args, **kwargs: None
    core._process_v21_innovations_intent = lambda *args, **kwargs: None
    core._process_discord_intent = lambda *args, **kwargs: None

    fake_cc_mgr = MagicMock()
    fake_cc_mgr.match_query.return_value = None

    with patch.object(be_mod, "global_tg_bot_service", tg_mock, create=True), patch.object(
        tg_mod, "global_tg_bot_service", tg_mock
    ), patch.object(cc_mod, "global_custom_commands", fake_cc_mgr):
        res = core._execute_query_pipeline("включи автозагрузку", gemini_api_key=None)

    assert res is not None
    assert res["intent"] == "ENABLE_AUTOSTART"
    tg_mock.set_windows_autostart.assert_called_once_with(True)


# ---------------------------------------------------------------------------
# 5. Discord ScreenStreamServer: обязательная токен-авторизация
# ---------------------------------------------------------------------------
def test_stream_server_token_protection():
    from stream_server import ScreenStreamServer

    srv = ScreenStreamServer(port=0)
    ok, msg = srv.start(require_token=True)
    assert ok is True
    try:
        actual_port = srv.httpd.server_address[1]
        assert len(srv.auth_token) >= 12
        urls = srv.get_stream_urls()
        assert all(f"?token={srv.auth_token}" in u for u in urls)

        # Без токена -> 403
        denied = False
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{actual_port}/", timeout=2)
        except urllib.error.HTTPError as err:
            denied = (err.code == 403)
        assert denied is True

        # С валидным токеном -> 200 и HTML с токенизированным /stream.mjpg
        with urllib.request.urlopen(f"http://127.0.0.1:{actual_port}/?token={srv.auth_token}", timeout=2) as resp:
            assert resp.status == 200
            html = resp.read().decode("utf-8")
            assert f"/stream.mjpg?token={srv.auth_token}" in html
    finally:
        srv.stop()


# ---------------------------------------------------------------------------
# 6. UI карточки: кнопки копирования и озвучки + бейдж Limai
# ---------------------------------------------------------------------------
def test_ai_message_card_has_copy_and_speak_buttons():
    from PySide6.QtWidgets import QApplication
    import chat_widgets as cw

    qapp = QApplication.instance() or QApplication([])
    card = cw.AIMessageCard("Привет, тест v3.1", intent="LIMAI_RESPONSE")
    spoken = []
    card.speak_requested.connect(spoken.append)

    card.speak_btn.click()
    assert spoken == ["Привет, тест v3.1"]
    assert hasattr(card, "copy_btn")
    assert qapp is not None


# ---------------------------------------------------------------------------
# 7. IntegrationsManager.update_discord сохраняет существующие ключи
# ---------------------------------------------------------------------------
def test_integrations_manager_preserves_discord_extra_keys(tmp_path):
    import integrations_manager as im_mod

    fake_assistant_dir = tmp_path / "Assistant"
    fake_assistant_dir.mkdir(parents=True, exist_ok=True)
    dc_cfg = tmp_path / "discordbot" / "discord_config.json"
    dc_cfg.parent.mkdir(parents=True, exist_ok=True)
    dc_cfg.write_text(json.dumps({"token": "old", "guild_id": "12345", "custom_flag": True}), encoding="utf-8")

    with patch.object(im_mod, "__file__", str(fake_assistant_dir / "integrations_manager.py")):
        mgr = im_mod.IntegrationsManager(config_path=tmp_path / "int_cfg.json")
        mgr.update_discord(token_or_webhook="new_tok", enabled=True)

    saved = json.loads(dc_cfg.read_text(encoding="utf-8"))
    assert saved["token"] == "new_tok"
    assert saved["guild_id"] == "12345"
    assert saved["custom_flag"] is True
