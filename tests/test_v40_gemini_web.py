"""Unit- и UI-тесты функций NoiraLimai v4.0: Google AI Pro (Gemini Web), превью картинок и 3-позиционный свитчер."""

import base64
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT_DIR / "Assistant"
SHARED_DIR = ROOT_DIR / "shared"
for p in (str(ROOT_DIR), str(ASSISTANT_DIR), str(SHARED_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)


# 1x1 PNG pixel for image rendering tests
_PNG_1X1_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def test_integrations_manager_gemini_web_persistence(tmp_path):
    import integrations_manager as im_mod

    cfg_path = tmp_path / "integrations_config.json"
    mgr = im_mod.IntegrationsManager(config_path=cfg_path)
    assert mgr.get_gemini_web()["status"] == "not_linked"

    assert mgr.update_gemini_web(status="ready", status_label="Подключено (Pro)", enabled=True, headless=False) is True
    reloaded = im_mod.IntegrationsManager(config_path=cfg_path).get_gemini_web()
    assert reloaded["status"] == "ready"
    assert reloaded["enabled"] is True
    assert reloaded["headless"] is False


def test_settings_manager_allows_gemini_web_engine(tmp_path):
    from backend_engine import SettingsManager

    mgr = SettingsManager(config_path=tmp_path / "settings.json")
    mgr.update_ai_settings(ai_engine="gemini_web")
    assert SettingsManager(config_path=tmp_path / "settings.json").get_ai_settings()["ai_engine"] == "gemini_web"


def test_gemini_web_bridge_not_linked_and_save_image(tmp_path):
    import shared.gemini_web_bridge as gw_mod

    bridge = gw_mod.GeminiWebBridge(root_dir=tmp_path)
    with patch.object(gw_mod, "is_playwright_available", return_value=True):
        st, msg = bridge.check_session_status()
        assert st == "not_linked"

        res = bridge.send_prompt("нарисуй кота")
        assert res["ok"] is False
        assert res["status"] == "not_linked"

    saved = bridge._save_generated_image(
        page=MagicMock(),
        meta={"src": f"data:image/png;base64,{_PNG_1X1_B64}", "idx": 0},
    )
    assert saved is not None
    assert Path(saved).exists()
    assert Path(saved).parent == bridge.images_dir


def test_backend_routes_gemini_web_with_media_path(tmp_path):
    import backend_engine as be_mod
    import custom_commands as cc_mod
    import integrations_manager as im_mod
    import shared.gemini_web_bridge as gw_mod

    img_file = tmp_path / "banana.png"
    img_file.write_bytes(base64.b64decode(_PNG_1X1_B64))

    fake_settings = MagicMock()
    fake_settings.get_ai_settings.return_value = {"ai_engine": "gemini_web"}
    core = be_mod.AssistantAICore(fake_settings, MagicMock(), MagicMock())
    core._streamed_chunks_emitted = False
    core._process_v31_intent = lambda *args, **kwargs: None
    core._process_v30_intent = lambda *args, **kwargs: None
    core._process_v21_innovations_intent = lambda *args, **kwargs: None
    core._process_discord_intent = lambda *args, **kwargs: None
    core.todo_service.parse_and_create_from_query = MagicMock(return_value=None)
    core.scenario_manager.find_scenario = MagicMock(return_value=None)

    fake_cc = MagicMock()
    fake_cc.match_query.return_value = None
    fake_im = MagicMock()
    fake_im.get_gemini_web.return_value = {
        "headless": True,
        "account_key": "pro_user_gmail.com",
        "account_email": "pro_user@gmail.com",
    }

    fake_bridge = MagicMock()
    fake_bridge.send_prompt.return_value = {
        "ok": True,
        "status": "ready",
        "text": "Вот сгенерированная картинка кота!",
        "media_path": str(img_file),
    }

    with patch.object(cc_mod, "global_custom_commands", fake_cc), patch.object(
        gw_mod, "global_gemini_web_bridge", fake_bridge
    ), patch.object(im_mod, "global_integrations_mgr", fake_im):
        res = core._execute_query_pipeline("нарисуй кота в киберпанке", gemini_api_key=None)

    assert res["intent"] == "GEMINI_WEB_RESPONSE"
    assert res["media_path"] == str(img_file)
    assert "кота" in res["text"]
    fake_bridge.send_prompt.assert_called_once()


def test_ai_message_card_renders_inline_image(tmp_path):
    from PySide6.QtWidgets import QApplication
    import chat_widgets as cw

    img_file = tmp_path / "preview.png"
    img_file.write_bytes(base64.b64decode(_PNG_1X1_B64))

    qapp = QApplication.instance() or QApplication([])
    card = cw.AIMessageCard("Картинка готова", intent="GEMINI_WEB_RESPONSE", media_path=str(img_file))
    try:
        assert card.badge_lbl.text() == "Gemini Pro"
        assert card.media_frame.isHidden() is False
        assert card.media_img_lbl.pixmap() is not None and not card.media_img_lbl.pixmap().isNull()
    finally:
        # PySide6 6.12 + Python 3.14 (offscreen): очищаем QMimeData из буфера до выхода из процесса,
        # иначе QClipboard падает с 0xC0000005 при завершении интерпретатора.
        QApplication.clipboard().clear()
        card.close()
        assert qapp is not None


def test_main_window_v40_three_way_switcher_and_integrations_card(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication
    import app as assistant_app
    from backend_engine import SettingsManager

    monkeypatch.setattr(assistant_app.MainWindow, "_init_voice_pipeline", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_check_gemini_health_async", lambda self, force=False: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_gmail_monitor", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_discord_bot_bridge_watcher", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_telegram_bot_bridge_watcher", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_ensure_autorun_registered", lambda self: None)

    qapp = QApplication.instance() or QApplication([])
    win = assistant_app.MainWindow()
    try:
        win.settings_mgr = SettingsManager(config_path=tmp_path / "v40_settings.json")
        assert "5.0" in win.windowTitle()
        assert hasattr(win, "btn_engine_limai")
        assert hasattr(win, "btn_engine_gemini")
        assert hasattr(win, "btn_engine_gemini_web")
        win._ensure_tab_loaded(7)
        assert hasattr(win.integrations_view, "card_gemini_web")
        assert hasattr(win.integrations_view, "link_gemini_web_btn")
        assert hasattr(win.integrations_view, "confirm_gemini_web_btn")
        assert hasattr(win.integrations_view, "gemini_web_account_combo")
        assert win.integrations_view.gemini_web_account_combo.count() >= 1

        win._set_active_ai_engine("gemini_web", show_toast=False)
        assert win._active_ai_engine == "gemini_web"
        assert "Google Pro" in win.status_badge_lbl.text()
    finally:
        win.close()
        assert qapp is not None


def test_discover_chrome_profiles_and_per_account_isolation(tmp_path):
    import json
    import shared.gemini_web_bridge as gw_mod

    local_state = tmp_path / "Local State"
    local_state.write_text(
        json.dumps({
            "profile": {
                "info_cache": {
                    "Default": {"name": "Main", "user_name": "main@gmail.com"},
                    "Profile 1": {"name": "Pro", "user_name": "pro_acc@gmail.com"},
                }
            }
        }),
        encoding="utf-8",
    )

    profs = gw_mod.discover_chrome_profiles(local_state_path=local_state)
    assert len(profs) == 2
    assert any(p["email"] == "pro_acc@gmail.com" for p in profs)

    bridge = gw_mod.GeminiWebBridge(root_dir=tmp_path)
    p1 = bridge.set_account("main_gmail.com", "main@gmail.com")
    p2 = bridge.set_account("pro_acc_gmail.com", "pro_acc@gmail.com")
    assert p1 != p2
    assert p2.name == "gemini_pro_pro_acc_gmail.com"
    assert bridge.account_email == "pro_acc@gmail.com"


def test_cdp_browser_fallback_to_edge_without_automation_flags(tmp_path):
    import shared.gemini_web_bridge as gw_mod

    bridge = gw_mod.GeminiWebBridge(root_dir=tmp_path)
    bridge.set_account("pro_acc_gmail.com", "pro_acc@gmail.com")

    spawned_cmds = []
    proc_chrome = MagicMock()
    proc_chrome.poll.return_value = None
    proc_edge = MagicMock()
    proc_edge.poll.return_value = None

    def fake_popen(cmd, **kwargs):
        spawned_cmds.append(list(cmd))
        return proc_chrome if len(spawned_cmds) == 1 else proc_edge

    # Chrome fails CDP readiness, Edge succeeds
    with patch.object(
        gw_mod,
        "_find_browser_executables",
        return_value=[("chrome", Path("C:/Chrome/chrome.exe")), ("msedge", Path("C:/Edge/msedge.exe"))],
    ), patch.object(gw_mod, "_find_free_port", side_effect=[40101, 40102]), patch.object(
        gw_mod.subprocess, "Popen", side_effect=fake_popen
    ), patch.object(gw_mod, "_wait_cdp_ready", side_effect=[False, True]):
        proc, port, b_name = bridge._spawn_cdp_browser(bridge.profile_dir, headless=True)

    assert b_name == "msedge"
    assert port == 40102
    assert proc is proc_edge
    assert len(spawned_cmds) == 2
    for cmd in spawned_cmds:
        joined = " ".join(cmd)
        assert "--enable-automation" not in joined
        assert "AutomationControlled" not in joined
        assert "--headless=new" in joined
        assert "--remote-debugging-port=" in joined


def test_keep_alive_bg_process_reused_and_cleaned_on_switch_and_shutdown(tmp_path):
    import shared.gemini_web_bridge as gw_mod

    bridge = gw_mod.GeminiWebBridge(root_dir=tmp_path)
    bridge.set_account("acc1", "acc1@gmail.com")

    proc1 = MagicMock()
    proc1.poll.return_value = None
    proc2 = MagicMock()
    proc2.poll.return_value = None

    with patch.object(bridge, "_spawn_cdp_browser", side_effect=[(proc1, 41111, "chrome"), (proc2, 41112, "chrome")]), patch.object(
        gw_mod, "_is_cdp_endpoint_alive", return_value=True
    ):
        ep1, _ = bridge._ensure_bg_cdp_endpoint()
        ep2, _ = bridge._ensure_bg_cdp_endpoint()
        assert ep1 == ep2 == "http://127.0.0.1:41111"
        assert bridge._spawn_cdp_browser.call_count == 1

        # Switching account stops the old daemon cleanly
        bridge.set_account("acc2", "acc2@gmail.com")
        proc1.terminate.assert_called_once()

        ep3, _ = bridge._ensure_bg_cdp_endpoint()
        assert ep3 == "http://127.0.0.1:41112"
        bridge.shutdown()
        proc2.terminate.assert_called_once()


def test_guest_gemini_with_default_user_avatar_and_servicelogin_is_not_signed_in():
    import shared.gemini_web_bridge as gw_mod

    fake_page = MagicMock()
    fake_page.evaluate.return_value = {
        "labels": ["Приложения Google", "Войти"],
        "hasSignInBtn": True,
        "hasAvatar": False,
        "bodyHead": "Gemini",
    }
    info = gw_mod.GeminiWebBridge._inspect_signed_in_account(fake_page)
    assert info["signed_in"] is False


def test_wait_cdp_ready_survives_windows_de_elevation_exit(tmp_path):
    import shared.gemini_web_bridge as gw_mod

    # Имитируем Windows Chrome de-elevation: исходный процесс выходит с 0, пока child открывает CDP-порт
    launcher_proc = MagicMock()
    launcher_proc.poll.return_value = 0

    with patch.object(gw_mod, "_is_cdp_endpoint_alive", side_effect=[False, False, True]), patch.object(
        gw_mod, "_find_profile_browser_pids", return_value=[12345]
    ):
        assert gw_mod._wait_cdp_ready(56853, timeout_sec=5.0, proc=launcher_proc, user_data_dir=tmp_path) is True


def test_clean_response_text_canvas_image_save_and_pro_log_file(tmp_path):
    import shared.gemini_web_bridge as gw_mod

    assert gw_mod.GeminiWebBridge._clean_response_text("Ответ Gemini\nИзменить") == ""
    assert gw_mod.GeminiWebBridge._clean_response_text("Демонстрация готового результата") == ""
    assert gw_mod.GeminiWebBridge._clean_response_text("Ответ Gemini\nПривет!\nИзменить") == "Привет!"
    assert "model-response" not in gw_mod._RESPONSE_BLOCK_SELECTORS

    bridge = gw_mod.GeminiWebBridge(root_dir=tmp_path)
    bridge._log_pro("INFO", "Тестовое событие Pro", details="ok=True", emit_ui=False)
    assert bridge.log_file.exists()
    assert "Тестовое событие Pro" in bridge.log_file.read_text(encoding="utf-8")

    # Проверяем, что >512 байт PNG из canvas сохраняется даже для blob: URL
    png_bytes = base64.b64decode(_PNG_1X1_B64) + b"\x00" * 600
    canvas_uri = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")
    fake_page = MagicMock()
    fake_page.evaluate.return_value = canvas_uri

    saved = bridge._save_generated_image(
        page=fake_page,
        meta={"idx": 0, "src": "blob:https://gemini.google.com/abc", "w": 1024, "h": 1024},
    )
    assert saved is not None
    assert Path(saved).exists()
    assert Path(saved).stat().st_size > 512


def test_on_ai_response_replaces_streaming_status_card_text(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication
    import app as assistant_app

    monkeypatch.setattr(assistant_app.MainWindow, "_init_voice_pipeline", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_check_gemini_health_async", lambda self, force=False: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_gmail_monitor", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_discord_bot_bridge_watcher", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_telegram_bot_bridge_watcher", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_ensure_autorun_registered", lambda self: None)

    img_file = tmp_path / "cat_banana.png"
    img_file.write_bytes(base64.b64decode(_PNG_1X1_B64))

    qapp = QApplication.instance() or QApplication([])
    win = assistant_app.MainWindow()
    try:
        win._on_ai_chunk("🌐 Отправляю запрос в Google AI Pro (Gemini Web)...\n")
        card_ref = win._current_ai_card
        assert card_ref is not None

        win._on_ai_response({
            "intent": "GEMINI_WEB_RESPONSE",
            "text": "Вот котик с бананом!",
            "media_path": str(img_file),
            "action_result": {"engine": "gemini_web", "status": "success"},
            "gemini_status": "ready",
        })
        assert card_ref._displayed_text == "Вот котик с бананом!"
        assert card_ref._media_path == str(img_file)
        assert card_ref.badge_lbl.text() == "Gemini Pro"
    finally:
        win.close()
        assert qapp is not None


def test_ai_message_card_download_and_copy_image_controls(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication
    import chat_widgets as cw

    img_file = tmp_path / "cat_dog.png"
    img_file.write_bytes(base64.b64decode(_PNG_1X1_B64))
    save_target = tmp_path / "exported.png"

    qapp = QApplication.instance() or QApplication([])
    card = cw.AIMessageCard("Картинка готова", intent="GEMINI_WEB_RESPONSE", media_path=str(img_file))
    try:
        assert hasattr(card, "media_download_btn")
        assert hasattr(card, "media_copy_btn")
        assert hasattr(card, "media_open_btn")
        assert hasattr(card, "media_folder_btn")

        card._copy_media_image()
        clip_pm = QApplication.clipboard().pixmap()
        assert not clip_pm.isNull()

        monkeypatch.setattr(cw.QFileDialog, "getSaveFileName", lambda *args, **kwargs: (str(save_target), "PNG"))
        card._download_media_file()
        assert save_target.exists() and save_target.stat().st_size == img_file.stat().st_size
    finally:
        # PySide6 6.12 + Python 3.14 (offscreen): очищаем QMimeData из буфера до выхода из процесса,
        # иначе QClipboard падает с 0xC0000005 при завершении интерпретатора.
        QApplication.clipboard().clear()
        card.close()
        assert qapp is not None


def test_gemini_web_video_save_timecode_cleanup_and_chat_card(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication
    import shared.gemini_web_bridge as gw_mod
    import chat_widgets as cw

    assert gw_mod.GeminiWebBridge._clean_response_text("Ваше видео готово!\n0:00 / 0:10") == "Ваше видео готово!"

    bridge = gw_mod.GeminiWebBridge(root_dir=tmp_path)
    fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x11" * 5000
    fake_resp = MagicMock()
    fake_resp.ok = True
    fake_resp.body.return_value = fake_mp4
    fake_ctx = MagicMock()
    fake_ctx.request.get.return_value = fake_resp
    fake_page = MagicMock()
    fake_page.evaluate.return_value = None

    saved_vid = bridge._save_generated_video(
        page=fake_page,
        ctx=fake_ctx,
        meta={"idx": 0, "src": "https://contribution.usercontent.google.com/download?filename=video.mp4", "w": 1280, "h": 720, "duration": 10.0},
    )
    assert saved_vid is not None
    vid_path = Path(saved_vid)
    assert vid_path.exists() and vid_path.suffix == ".mp4"
    assert vid_path.stat().st_size == len(fake_mp4)

    # Постер рядом с видео + карточка чата с копированием файла и сохранением MP4
    poster_path = vid_path.with_name(f"{vid_path.stem}_poster.png")
    poster_path.write_bytes(base64.b64decode(_PNG_1X1_B64))
    save_target = tmp_path / "copied_video.mp4"

    qapp = QApplication.instance() or QApplication([])
    card = cw.AIMessageCard("Ваше видео готово!", intent="GEMINI_WEB_RESPONSE", media_path=str(vid_path))
    try:
        assert card.media_frame.isHidden() is False
        assert card.media_open_btn.text().strip() == "Открыть"
        assert card.media_play_btn.isHidden() is (not cw._HAS_QT_MULTIMEDIA)

        card._copy_media_image()
        mime = QApplication.clipboard().mimeData()
        assert mime is not None and mime.hasUrls()
        assert Path(mime.urls()[0].toLocalFile()).resolve() == vid_path.resolve()

        monkeypatch.setattr(cw.QFileDialog, "getSaveFileName", lambda *args, **kwargs: (str(save_target), "MP4"))
        card._download_media_file()
        assert save_target.exists() and save_target.read_bytes() == fake_mp4
    finally:
        # PySide6 6.12 + Python 3.14 (offscreen): очищаем QMimeData из буфера до выхода из процесса,
        # иначе QClipboard падает с 0xC0000005 при завершении интерпретатора.
        QApplication.clipboard().clear()
        card.close()
        assert qapp is not None


def test_slash_gemini_command_routes_directly_to_gemini_pro():
    import backend_engine as be_mod
    import custom_commands as cc_mod
    import integrations_manager as im_mod
    import shared.gemini_web_bridge as gw_mod

    fake_settings = MagicMock()
    # Активный движок — локальный Limai, но /gemini должен бить напрямую в Gemini Pro
    fake_settings.get_ai_settings.return_value = {"ai_engine": "limai"}
    core = be_mod.AssistantAICore(fake_settings, MagicMock(), MagicMock())
    core.todo_service.parse_and_create_from_query = MagicMock(return_value=None)
    core.scenario_manager.find_scenario = MagicMock(return_value=None)

    fake_cc = MagicMock()
    fake_cc.match_query.return_value = None
    fake_im = MagicMock()
    fake_im.get_gemini_web.return_value = {
        "headless": True,
        "account_key": "pro_user",
        "account_email": "pro@gmail.com",
    }
    fake_bridge = MagicMock()
    fake_bridge.has_saved_profile.return_value = True
    fake_bridge.account_email = "pro@gmail.com"
    fake_bridge.send_prompt.return_value = {
        "ok": True,
        "status": "ready",
        "text": "Ответ напрямую от Gemini Pro",
        "media_path": None,
    }

    with patch.object(cc_mod, "global_custom_commands", fake_cc), patch.object(
        gw_mod, "global_gemini_web_bridge", fake_bridge
    ), patch.object(im_mod, "global_integrations_mgr", fake_im):
        help_res = core._execute_query_pipeline("/gemini", gemini_api_key=None)
        assert help_res["intent"] == "GEMINI_WEB_RESPONSE"
        assert "/gemini" in help_res["text"]

        res = core._execute_query_pipeline("/gemini какая сейчас погода на Марсе", gemini_api_key=None)
        assert res["intent"] == "GEMINI_WEB_RESPONSE"
        assert res["text"] == "Ответ напрямую от Gemini Pro"
        fake_bridge.send_prompt.assert_called_with("какая сейчас погода на Марсе", new_chat=False, headless=True)

        res_new = core._execute_query_pipeline("/gemini new придумай идею игры", gemini_api_key=None)
        assert res_new["intent"] == "GEMINI_WEB_RESPONSE"
        fake_bridge.send_prompt.assert_called_with("придумай идею игры", new_chat=True, headless=True)


def test_submit_chat_prompt_does_not_route_slash_gemini_to_discord(monkeypatch):
    from PySide6.QtWidgets import QApplication
    import app as assistant_app
    import discord_service as ds_mod

    monkeypatch.setattr(assistant_app.MainWindow, "_init_voice_pipeline", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_check_gemini_health_async", lambda self, force=False: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_gmail_monitor", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_discord_bot_bridge_watcher", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_start_telegram_bot_bridge_watcher", lambda self: None)
    monkeypatch.setattr(assistant_app.MainWindow, "_ensure_autorun_registered", lambda self: None)

    started_prompts = []

    class _FakeWorker:
        def __init__(self, prompt_text, ai_core, input_mode="text", image_path=None, *args, **kwargs):
            started_prompts.append(prompt_text)
            self.chunk_received = MagicMock()
            self.stream_finished = MagicMock()
            self.response_ready = MagicMock()

        def start(self):
            pass

    qapp = QApplication.instance() or QApplication([])
    win = assistant_app.MainWindow()
    try:
        with patch.object(assistant_app, "AIWorker", _FakeWorker), patch.object(
            ds_mod.global_discord_service, "execute_command", side_effect=AssertionError("Discord must not intercept /gemini!")
        ):
            win._submit_chat_prompt("/gemini привет")
        assert started_prompts == ["/gemini привет"]
    finally:
        win.close()
        assert qapp is not None


def test_gemini_web_persists_chat_url_and_preserves_chat_on_same_account(tmp_path):
    import shared.gemini_web_bridge as gw_mod

    bridge = gw_mod.GeminiWebBridge(root_dir=tmp_path)
    bridge.set_account("pro_acc", "pro@gmail.com")
    bridge._pending_new_chat = False

    # Повторный вызов set_account с тем же аккаунтом не должен сбрасывать диалог
    bridge.set_account("pro_acc", "pro@gmail.com")
    assert bridge._pending_new_chat is False

    # Сохраняем URL чата и имитируем перезапуск Ноиры (новый экземпляр)
    chat_url = "https://gemini.google.com/app/a043b4d7cf963ccd"
    bridge._save_chat_url(chat_url)
    bridge._save_chat_url("https://gemini.google.com/app")  # Не перезаписывает пустым /app

    restarted = gw_mod.GeminiWebBridge(root_dir=tmp_path)
    restarted.set_account("pro_acc", "pro@gmail.com")
    assert restarted._load_saved_chat_url() == chat_url

    restarted.mark_new_chat()
    assert restarted._pending_new_chat is True
    assert restarted._load_saved_chat_url() == ""

    # Смена аккаунта на другой сбрасывает _pending_new_chat
    restarted._pending_new_chat = False
    restarted.set_account("other_acc", "other@gmail.com")
    assert restarted._pending_new_chat is True
