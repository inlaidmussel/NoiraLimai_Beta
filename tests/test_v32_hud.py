"""Offscreen- и unit-тесты плавающего HUD-виджета NoiraLimai v3.2."""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT_DIR / "Assistant"
for p in (str(ROOT_DIR), str(ASSISTANT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)


def test_hud_settings_persistence(tmp_path):
    from backend_engine import SettingsManager

    cfg_path = tmp_path / "assistant_settings.json"
    mgr = SettingsManager(config_path=cfg_path)
    init = mgr.get_hud_settings()
    assert init["hud_enabled"] is False
    assert init["hud_pos_x"] == -1
    assert init["hud_pos_y"] == -1

    assert mgr.update_hud_settings(hud_enabled=True, hud_pos_x=420, hud_pos_y=64) is True
    reloaded = SettingsManager(config_path=cfg_path).get_hud_settings()
    assert reloaded == {"hud_enabled": True, "hud_pos_x": 420, "hud_pos_y": 64}


def test_floating_hud_widget_controls_and_response():
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from hud_widget import FloatingHudWidget

    qapp = QApplication.instance() or QApplication([])
    hud = FloatingHudWidget()
    hud.show()
    try:
        hud.set_engine_status("limai", "Limai (Локальная) | Готова (GPU)", "#34D399")
        assert "Limai" in hud.engine_badge.text()

        hud.set_engine_status("gemini", "Gemini API | Нет ключа", "#FCD34D")
        assert ("API" in hud.engine_badge.text() or "Gemini" in hud.engine_badge.text()) and "!" in hud.engine_badge.text()

        hud.set_engine_status("gemini_web", "Google Pro (Web) | Привязан", "#34D399")
        assert "Pro" in hud.engine_badge.text()

        from types import SimpleNamespace
        snap = SimpleNamespace(
            cpu_percent=28.0,
            cpu_temp_c=52.0,
            ram_percent=54.0,
            ram_used_mb=8700,
            ram_total_mb=16384,
            gpu_percent=17.0,
            gpu_temp_c=44.0,
            gpu_mem_used_mb=1400,
            gpu_mem_total_mb=4096,
            gpu_name="GTX 1650",
        )
        hud.set_telemetry_snapshot(snap)
        assert hud.width() <= 370
        assert hud.stats_drawer.isVisible() is False

        # Открытие выдвижного мини-диспетчера (Правый Alt / кнопка ▾)
        hud.set_stats_open(True, animate=False)
        assert hud.stats_drawer.isVisible() is True
        assert "28%" in hud.cpu_stat_lbl.text() and "52°C" in hud.cpu_stat_lbl.text()
        assert "54%" in hud.ram_stat_lbl.text()
        assert "17%" in hud.gpu_stat_lbl.text() and "44°C" in hud.gpu_stat_lbl.text()
        assert "1.4 / 4.0 ГБ" in hud.gpu_sub_lbl.text()
        assert any(r["row"].isVisible() for r in hud._proc_rows)

        # По умолчанию сортировка по RAM (кто ест больше оперативки) и переключение RAM <-> CPU
        assert "RAM" in hud.sort_btn.text()
        hud.sort_btn.click()
        assert "CPU" in hud.sort_btn.text()
        hud.sort_btn.click()
        assert "RAM" in hud.sort_btn.text()

        # Закрытие мини-диспетчера
        hud.set_stats_open(False, animate=False)
        assert hud.stats_drawer.isVisible() is False

        submitted = []
        mic_clicks = []
        expand_clicks = []
        closed_events = []
        hud.command_submitted.connect(submitted.append)
        hud.mic_toggle_requested.connect(lambda: mic_clicks.append(True))
        hud.expand_main_requested.connect(lambda: expand_clicks.append(True))
        hud.hud_closed.connect(lambda: closed_events.append(True))

        hud.cmd_input.setText("привет ноира")
        QTest.keyClick(hud.cmd_input, Qt.Key_Return)
        assert submitted == ["привет ноира"]
        assert hud.cmd_input.text() == ""
        assert hud.response_frame.isVisible() is True

        hud.show_response("**Готово!** Файл `test.txt` открыт.", auto_hide_ms=0)
        assert "Готово! Файл test.txt открыт." in hud.resp_body_lbl.text()

        hud.mic_btn.click()
        assert len(mic_clicks) == 1

        hud.open_chat_btn.click()
        assert len(expand_clicks) == 1
        assert hud.response_frame.isVisible() is False

        hud.close_btn.click()
        assert len(closed_events) == 1
    finally:
        hud.close()
        assert qapp is not None


def test_main_window_hud_toggle_and_response_sync(monkeypatch, tmp_path):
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
        win.settings_mgr = SettingsManager(config_path=tmp_path / "hud_main_settings.json")
        assert hasattr(win, "hud_toggle_pill")
        win._ensure_tab_loaded(6)
        assert hasattr(win.settings_view, "card_hotkeys")
        hotkeys_text = " ".join(lbl.text() for lbl in win.settings_view.card_hotkeys.findChildren(type(win.settings_view.title_label)))
        assert "Ctrl + Alt + Space" in hotkeys_text and "Ctrl + Alt + H" in hotkeys_text and "Right Alt" in hotkeys_text

        # Включаем HUD кнопкой шапки
        win.hud_toggle_pill.click()
        assert win.hud_widget is not None
        assert win.hud_widget.isVisible() is True
        assert win.settings_mgr.get_hud_settings()["hud_enabled"] is True

        # Отправка команды через HUD маршрутизируется в _submit_chat_prompt
        with patch.object(win, "_submit_chat_prompt") as submit_mock:
            win._on_hud_command_submitted("сводка дня")
            submit_mock.assert_called_once_with("сводка дня", from_voice=False)

        # Ответ ИИ синхронизируется с всплывающим ответом на HUD
        win._last_submitted_prompt = ""
        with patch.object(win, "_append_chat_history"):
            win._on_ai_response({"text": "☀️ Всё отлично!", "intent": "DAILY_BRIEFING"})
        assert win.hud_widget.response_frame.isVisible() is True
        assert "Всё отлично!" in win.hud_widget.resp_body_lbl.text()

        # Закрытие HUD сохраняет hud_enabled=False
        win.hud_widget.close_btn.click()
        assert win.hud_widget.isVisible() is False
        assert win.settings_mgr.get_hud_settings()["hud_enabled"] is False
    finally:
        win.close()
        assert qapp is not None


def test_hud_hides_windows_system_processes():
    from types import SimpleNamespace
    import hud_widget as hw

    assert hw._is_hidden_system_process(4, "System", "") is True
    assert hw._is_hidden_system_process(2212, "MemCompression", "MemCompression") is True
    assert hw._is_hidden_system_process(3624, "MsMpEng.exe", r"C:\ProgramData\Microsoft\Windows Defender\Platform\MsMpEng.exe") is True
    assert hw._is_hidden_system_process(800, "dwm.exe", r"C:\Windows\System32\dwm.exe") is True
    assert hw._is_hidden_system_process(308, "cs2.exe", r"D:\SteamLibrary\cs2.exe") is False

    class _FakeProc:
        def __init__(self, pid, name, exe, rss_mb, cpu):
            self.info = {
                "pid": pid,
                "name": name,
                "exe": exe,
                "memory_info": SimpleNamespace(rss=int(rss_mb * 1024 * 1024)),
            }
            self._cpu = cpu

        def cpu_percent(self, interval=None):
            return self._cpu

    fake_list = [
        _FakeProc(2212, "MemCompression", "MemCompression", 1900, 1.0),
        _FakeProc(1988, "explorer.exe", r"C:\Windows\explorer.exe", 200, 1.0),
        _FakeProc(308, "cs2.exe", r"D:\Games\cs2.exe", 2800, 25.0),
        _FakeProc(16784, "Discord.exe", r"C:\Users\user\AppData\Local\Discord\Discord.exe", 420, 5.0),
    ]
    with patch.object(hw.psutil, "process_iter", return_value=fake_list), patch.object(hw.psutil, "cpu_count", return_value=12):
        res = hw.collect_top_processes(sort_by="ram", limit=4)

    names = [r["name"] for r in res]
    assert names == ["cs2.exe", "Discord.exe"]


def test_hud_symmetric_center_and_live_karaoke():
    import time
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication
    from hud_widget import FloatingHudWidget
    from lyrics_engine import parse_lrc
    from yandex_music_service import TrackMeta
    import music_player_controller as mpc

    def _pump_until_lyrics_anim_done(expect_visible: bool = True, timeout_sec: float = 1.5) -> None:
        deadline = time.perf_counter() + timeout_sec
        while time.perf_counter() < deadline:
            QApplication.processEvents()
            anim = getattr(hud, "_lyrics_card_anim", None)
            anim_done = (anim is None or anim.state() != anim.State.Running)
            vis_ok = (hud.hud_lyrics_card.height() == 68) if expect_visible else (hud.hud_lyrics_card.isVisible() is False)
            if anim_done and vis_ok:
                break
            time.sleep(0.015)

    qapp = QApplication.instance() or QApplication([])
    hud = FloatingHudWidget()
    ctrl = mpc.MusicPlayerController()
    hud.bind_music_controller(ctrl)
    hud.ensure_positioned()
    hud.show()
    try:
        screen = hud._active_screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            s_geo = screen.geometry()
            cx = s_geo.center().x()
            assert hud.x() == cx - hud.width() // 2
            assert hud.y() == s_geo.top() + 10

        # Без музыки караоке-блок скрыт
        hud.set_stats_open(True, animate=False)
        if screen is not None:
            s_geo = screen.geometry()
            cx = s_geo.center().x()
            assert hud.width() == hud.EXPANDED_WIDTH
            assert hud.x() == cx - hud.width() // 2
            assert hud.y() == s_geo.top() + 10
        assert hud.hud_lyrics_card.isVisible() is False

        # При воспроизведении трека блок караоке появляется (68px) и реагирует на таймкоды
        meta = TrackMeta(
            id="hud_karaoke_1",
            title="Test Song",
            artists=["Test Artist"],
            artist_str="Test Artist",
            duration_ms=120000,
            source_type="local",
        )
        lines = parse_lrc(
            "[00:05.00]Первая строка\n[00:12.00]Активная строка\n[00:20.00]Следующая строка\n"
        )
        ctrl.current_track_meta_changed.emit(meta)
        ctrl.playback_status_changed.emit("playing")
        _pump_until_lyrics_anim_done(expect_visible=True)
        hud.set_synced_lyrics(lines, cover_accent="#EC4899")
        hud.set_lyrics_position_ms(14000, animate=False)

        assert hud.hud_lyrics_card.isVisible() is True
        assert hud.hud_lyrics_card.height() == 68
        assert hud.hud_lyrics_canvas._active_idx == 1

        hud.set_lyrics_position_ms(22000, animate=False)
        assert hud.hud_lyrics_canvas._active_idx == 2

        # Остановка/пауза плавно скрывает караоке-блок
        ctrl.playback_status_changed.emit("paused")
        _pump_until_lyrics_anim_done(expect_visible=False)
        assert hud.hud_lyrics_card.isVisible() is False

        # При сворачивании центр по X сохраняется
        hud.set_stats_open(False, animate=False)
        if screen is not None:
            s_geo = screen.geometry()
            cx = s_geo.center().x()
            assert hud.x() == cx - hud.width() // 2
    finally:
        hud.close()
        assert qapp is not None


def test_hud_free_drag_persistence_and_edge_clamped_expand():
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication
    from hud_widget import FloatingHudWidget

    qapp = QApplication.instance() or QApplication([])
    hud = FloatingHudWidget()
    hud.ensure_positioned()
    hud.show()
    try:
        screen = hud._active_screen() or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()

        saved_positions = []
        hud.position_changed.connect(lambda x, y: saved_positions.append((x, y)))

        # 1. Смещение < 4px считается кликом, а не перетаскиванием
        p0 = QPoint(hud.x() + 20, hud.y() + 10)
        hud._begin_drag(p0)
        hud._update_drag(p0 + QPoint(2, 1))
        assert hud._is_dragging is False
        hud._end_drag()
        assert saved_positions == []

        # 2. Перетаскивание >= 4px в левую часть экрана (близко к краю)
        target_drag = QPoint(avail.left() + 12, avail.top() + 40)
        hud._begin_drag(p0)
        hud._update_drag(p0 + (target_drag - hud.pos()))
        assert hud._is_dragging is True
        hud._end_drag()
        assert len(saved_positions) == 1
        user_x, user_y = hud.x(), hud.y()
        assert user_x < avail.center().x() - 200

        # 3. Телеметрия и 60 FPS тики НЕ сбрасывают пользовательскую позицию в центр
        hud.set_telemetry(33, 61, 15)
        hud._on_60fps_tick()
        assert hud.x() == user_x and hud.y() == user_y

        # 4. Раскрытие по Right Alt: прижимается к краю (margin=8) без выхода за монитор,
        # а при сворачивании возвращается к пользовательской позиции
        hud.set_stats_open(True, animate=False)
        assert hud.x() >= avail.left() + 8
        assert hud.x() + hud.width() <= avail.left() + avail.width() - 8
        hud.set_stats_open(False, animate=False)
        assert hud.x() == user_x and hud.y() == user_y

        # 5. Перетаскивание к центру/середине левой половины: раскрытие симметрично вокруг центра самой капельки
        mid_left_x = avail.left() + 340
        hud.move(mid_left_x, avail.top() + 55)
        hud._has_user_anchor = True
        hud._anchor_center_x = hud.x() + hud.width() // 2
        hud._anchor_top_y = hud.y()
        pill_cx = hud.x() + hud.width() // 2
        hud.set_stats_open(True, animate=False)
        assert abs((hud.x() + hud.width() // 2) - pill_cx) <= 1
        hud.set_stats_open(False, animate=False)
        assert hud.x() == mid_left_x

        # 6. Восстановление сохранённых координат после перезапуска
        hud2 = FloatingHudWidget()
        hud2.ensure_positioned(*saved_positions[-1])
        assert hud2.x() == saved_positions[-1][0] and hud2.y() == saved_positions[-1][1]
        hud2.close()
    finally:
        hud.close()
        assert qapp is not None
