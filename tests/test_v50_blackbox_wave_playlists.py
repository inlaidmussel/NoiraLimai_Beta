import json
import sys
from pathlib import Path

from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QApplication

ASSISTANT_DIR = Path(__file__).resolve().parent.parent / "Assistant"
if str(ASSISTANT_DIR) not in sys.path:
    sys.path.insert(0, str(ASSISTANT_DIR))

from pc_blackbox import PCBlackboxLogger
from playlists_store import UserPlaylistsStore
from music_player_controller import MusicPlayerController
from noira_music_widgets import CollectionTabWidget, WaveHeroWidget, BottomPlayerBar
from yandex_music_service import TrackMeta, YandexTokenStore


def _app() -> QApplication:
    app = QApplication.instance()
    return app if app is not None else QApplication([])


def test_pc_blackbox_crash_preservation_and_clean_shutdown(tmp_path):
    bb_dir = tmp_path / "pc_blackbox"
    logger1 = PCBlackboxLogger(log_dir=bb_dir, interval_sec=30.0)
    assert logger1.start() is False
    assert logger1.live_path.exists()

    snap = json.loads(logger1.live_path.read_text(encoding="utf-8"))
    assert snap["clean_shutdown"] is False
    assert "timestamp" in snap
    assert "cpu" in snap and "ram" in snap and "disk" in snap and "gpu" in snap
    assert isinstance(snap["top_processes"], list)
    # Имитируем перезапуск самого приложения на том же boot_time ОС — это НЕ должно считаться сбоем ПК
    logger1._stop_event.set()
    if logger1._thread is not None:
        logger1._thread.join(timeout=1.0)

    logger_same_boot = PCBlackboxLogger(log_dir=bb_dir, interval_sec=30.0)
    assert logger_same_boot.start() is False
    logger_same_boot._stop_event.set()
    if logger_same_boot._thread is not None:
        logger_same_boot._thread.join(timeout=1.0)

    # Имитируем реальное внезапное выключение/перезагрузку ПК (boot_time ОС сменился)
    snap_reboot = json.loads(logger_same_boot.live_path.read_text(encoding="utf-8"))
    snap_reboot["boot_time"] = float(snap_reboot.get("boot_time") or 0.0) - 3600.0
    logger_same_boot.live_path.write_text(json.dumps(snap_reboot, ensure_ascii=False, indent=2), encoding="utf-8")

    logger2 = PCBlackboxLogger(log_dir=bb_dir, interval_sec=30.0)
    preserved = logger2.start()
    assert preserved is True
    assert logger2.crash_path.exists()
    crash_snap = logger2.read_last_crash_snapshot()
    assert crash_snap is not None and crash_snap["clean_shutdown"] is False

    # Штатное закрытие ставит clean_shutdown=True и не оставляет .tmp файлов
    logger2.stop()
    live_after = json.loads(logger2.live_path.read_text(encoding="utf-8"))
    assert live_after["clean_shutdown"] is True
    assert list(bb_dir.glob("*.tmp")) == []


def test_wave_next_up_card_particles_and_demux_fallback(tmp_path, monkeypatch):
    _app()
    store = YandexTokenStore(config_path=tmp_path / "ym.json")
    ctrl = MusicPlayerController(store=None, ym_service=None)

    tracks = [
        TrackMeta(id=f"t{i}", title=f"Track {i}", artists=[f"Artist {i}"], artist_str=f"Artist {i}", source_type="search", stream_entry=f"https://example.com/{i}.mp3")
        for i in range(1, 6)
    ]
    ctrl.queue_tracks = tracks
    ctrl.current_index = 0
    ctrl.queue_mode = "wave"

    hero = WaveHeroWidget(ctrl)
    try:
        # Панель очереди потока скрыта по умолчанию и открывается по кнопке (анимация до 280px)
        assert hero.next_up_card.isHidden() is True
        hero.hero_queue_btn.setChecked(True)
        assert hero._queue_anim is not None and hero._queue_anim.endValue() == 280
        assert hero.next_up_card.isHidden() is False
        assert len(hero.visualizer._particles) == 18

        hero.update_current_track(tracks[0])
        hero._refresh_next_up_now()
        row_widgets = [
            hero._next_up_rows_box.itemAt(i).widget()
            for i in range(hero._next_up_rows_box.count())
            if hero._next_up_rows_box.itemAt(i).widget() is not None
        ]
        assert len(row_widgets) == 5
        assert hero._next_up_empty_lbl.isHidden()

        # Проверка перехвата Demuxing failed в _try_ytdlp_fallback
        called = []
        monkeypatch.setattr(ctrl, "_try_ytdlp_fallback", lambda m: called.append(m.id) or True)
        ctrl._on_qt_media_error(QMediaPlayer.Error.FormatError, "Demuxing failed")
        assert called == ["t1"]
    finally:
        hero.shutdown()
        ctrl.ducking.stop_monitoring()
        ctrl.shutdown()


def test_user_playlists_store_and_collection_buttons(tmp_path):
    _app()
    pstore = UserPlaylistsStore(path=tmp_path / "playlists.json")
    ok, pl, _ = pstore.create_playlist("Мой микс", cover_color="#8B5CF6")
    assert ok is True
    pid = pl["id"]

    ok_add, _ = pstore.add_track(pid, {"id": "tr1", "title": "Song 1", "artist": "Art 1"})
    assert ok_add is True
    ok_dup, _ = pstore.add_track(pid, {"id": "tr1", "title": "Song 1", "artist": "Art 1"})
    assert ok_dup is False

    pls = pstore.list_playlists()
    assert len(pls) == 1 and len(pls[0]["tracks"]) == 1

    ok_del, _, _ = pstore.delete_playlist(pid)
    assert ok_del is True
    assert pstore.list_playlists() == []

    ctrl = MusicPlayerController(store=None, ym_service=None)
    col = CollectionTabWidget(ctrl)
    assert col.findChild(type(col.create_pl_btn), "CollectionCreatePlaylistBtn") is not None
    assert col.findChild(type(col.detail_delete_btn), "CollectionDeletePlaylistBtn") is not None

    bar = BottomPlayerBar(ctrl)
    assert bar.findChild(type(bar.add_pl_btn), "BottomAddPlaylistBtn") is not None
