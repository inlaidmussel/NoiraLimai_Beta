"""Unit- и UI-тесты импорта плейлистов Яндекс.Музыки в локальный MP3-плеер Ноиры."""

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT_DIR / "Assistant"
SHARED_DIR = ROOT_DIR / "shared"
for p in (str(ROOT_DIR), str(ASSISTANT_DIR), str(SHARED_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)


def test_extract_yandex_payload_and_fetch_public_playlist():
    import yandex_music_importer as ym

    sample_json = json.dumps(
        {
            "playlist": {
                "title": "Любимый микс",
                "tracks": [
                    {"title": "Группа крови", "artists": [{"name": "Кино"}]},
                    {"track": {"title": "Numb", "artists": [{"name": "Linkin Park"}]}},
                ],
            }
        }
    )

    with patch.object(ym, "_fetch_text", return_value=(200, sample_json)):
        res = ym.fetch_yandex_playlist("https://music.yandex.ru/users/testuser/playlists/1005")

    assert res["ok"] is True
    assert res["title"] == "Любимый микс"
    assert [t["title"] for t in res["tracks"]] == ["Кино - Группа крови", "Linkin Park - Numb"]


def test_fetch_private_playlist_signals_login_required(tmp_path):
    import yandex_music_importer as ym

    with patch.object(ym, "_fetch_text", return_value=(403, "")), patch.object(
        ym, "has_yandex_session", return_value=False
    ):
        res = ym.fetch_yandex_playlist("https://music.yandex.ru/users/me/playlists/3", root_dir=tmp_path)

    assert res["ok"] is False
    assert res["requires_login"] is True


def test_store_stream_entries_replace_offline_and_player_resolution(tmp_path):
    from local_music_player import LocalMusicPlayerController, LocalPlaylistStore
    import yandex_music_importer as ym

    store = LocalPlaylistStore(store_path=tmp_path / "playlists.json")
    store.create_playlist("YM Test")
    e1 = ym.make_stream_entry("Кино - Группа крови", "Кино - Группа крови", "https://music.yandex.ru/users/u/playlists/1")
    assert ym.is_stream_entry(e1) is True
    assert ym.get_track_display_title(e1) == "Кино - Группа крови"

    added = store.add_entries("YM Test", [e1, e1])
    assert added == 1
    assert store.count_stream_tracks("YM Test") == 1

    # Проверяем замену потоковой записи на локальный скачанный MP3
    local_mp3 = tmp_path / "kino.mp3"
    local_mp3.write_bytes(b"ID3" + b"\x00" * 2000)
    assert store.replace_track("YM Test", 0, str(local_mp3)) is True
    assert store.count_stream_tracks("YM Test") == 0

    ctrl = LocalMusicPlayerController(store=store)
    assert ctrl.current_track_title() == "Трек не выбран"
    ok, msg = ctrl.play_index(0)
    assert ok is True
    assert "kino" in msg


def test_music_player_view_renders_yandex_controls_and_stream_tracks(tmp_path):
    from PySide6.QtWidgets import QApplication
    from local_music_player import LocalMusicPlayerController, LocalPlaylistStore
    import music_player_view as mpv
    import yandex_music_importer as ym

    qapp = QApplication.instance() or QApplication([])
    store = LocalPlaylistStore(store_path=tmp_path / "ui_playlists.json")
    store.create_playlist("Из Яндекса")
    entry = ym.make_stream_entry("Miyagi - Captain")
    store.add_entries("Из Яндекса", [entry])

    ctrl = LocalMusicPlayerController(store=store)
    view = mpv.MusicPlayerView(controller=ctrl)
    try:
        assert hasattr(view, "ym_import_btn")
        assert hasattr(view, "dl_offline_btn")
        assert view.dl_offline_btn.isHidden() is False
        assert view.tracks_list.count() == 1
        assert "Miyagi - Captain" in view.tracks_list.item(0).text()
        assert "Поток" in view.tracks_list.item(0).text()
    finally:
        view.close()
        assert qapp is not None


def test_backend_pipeline_imports_yandex_playlist(tmp_path):
    import backend_engine as be_mod
    import custom_commands as cc_mod
    from local_music_player import LocalMusicPlayerController, LocalPlaylistStore
    import yandex_music_importer as ym

    fake_settings = MagicMock()
    fake_settings.get_ai_settings.return_value = {"ai_engine": "gemini"}
    core = be_mod.AssistantAICore(fake_settings, MagicMock(), MagicMock())
    core.todo_service.parse_and_create_from_query = MagicMock(return_value=None)
    core.scenario_manager.find_scenario = MagicMock(return_value=None)
    fake_cc = MagicMock()
    fake_cc.match_query.return_value = None

    store = LocalPlaylistStore(store_path=tmp_path / "chat_pl.json")
    ctrl = LocalMusicPlayerController(store=store)

    fake_ym_res = {
        "ok": True,
        "title": "Дорога",
        "tracks": [{"title": "Баста - Сансара", "query": "Баста - Сансара"}],
        "requires_login": False,
        "error": "",
    }

    with patch.object(cc_mod, "global_custom_commands", fake_cc), patch.object(
        ym, "fetch_yandex_playlist", return_value=fake_ym_res
    ), patch("local_music_player.get_global_local_player", return_value=ctrl):
        res = core._execute_query_pipeline(
            "импортируй плейлист яндекс музыки https://music.yandex.ru/users/ars/playlists/777",
            gemini_api_key=None,
        )

    assert res["intent"] == "MP3_PLAYER"
    assert res["action_result"]["success"] is True
    assert res["action_result"]["playlist"] == "Дорога"
    assert res["action_result"]["added"] == 1
    assert "Дорога" in store.list_playlist_names()
