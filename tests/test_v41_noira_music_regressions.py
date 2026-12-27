"""Regression tests for NoiraMusic v4.1 edge cases (backend routing & wave queue dedup)."""

from __future__ import annotations

import os
import sys
import time
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = str(PROJECT_ROOT / "Assistant")
SHARED_DIR = str(PROJECT_ROOT / "shared")
for _p in (str(PROJECT_ROOT), ASSISTANT_DIR, SHARED_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def test_noiramusic_queries_do_not_trigger_clean_ram_or_discord(tmp_path):
    """'NoiraMusic' contains 'ram' substring and must never false-trigger CLEAN_RAM or Discord play."""
    import backend_engine as be_mod
    import custom_commands as cc_mod
    from shared import local_llm as ll

    sm = be_mod.SettingsManager(config_path=tmp_path / "settings.json")
    ae = be_mod.PCActionEngine()
    ae.clean_ram = MagicMock(
        return_value=MagicMock(success=True, message="clean_ram", to_dict=lambda: {"success": True})
    )
    core = be_mod.AssistantAICore(sm, ae, be_mod.TelemetryService())
    core.todo_service.parse_and_create_from_query = MagicMock(return_value=None)
    core.scenario_manager.find_scenario = MagicMock(return_value=None)
    fake_cc = MagicMock()
    fake_cc.match_query.return_value = None

    with patch.object(cc_mod, "global_custom_commands", fake_cc), \
         patch.object(be_mod.global_discord_service, "play_playlist", return_value=(True, "ds_pl")), \
         patch.object(be_mod.global_discord_service, "play_music", return_value=(True, "ds_play")), \
         patch("discordbot.playlist_manager.parse_external_playlist_tracks", return_value=("DS_PL", ["t1"])), \
         patch("discordbot.playlist_manager.save_playlist", return_value=(True, "saved_ds")), \
         patch.object(
             ll.global_limai_engine,
             "process_user_query",
             return_value={
                 "ok": True,
                 "mode": "answer",
                 "reply": "LLM_OK",
                 "device": "CPU",
                 "model": "mock",
                 "elapsed_ms": 1,
                 "tok_per_sec": 1,
             },
         ):
        r_add = core._execute_query_pipeline("добавь плейлист в NoiraMusic", gemini_api_key=None)
        assert r_add["intent"] != "CLEAN_RAM", f"False CLEAN_RAM on NoiraMusic query: {r_add}"
        assert ae.clean_ram.call_count == 0

        r_what = core._execute_query_pipeline("что такое NoiraMusic", gemini_api_key=None)
        assert r_what["intent"] != "CLEAN_RAM", f"False CLEAN_RAM on NoiraMusic query: {r_what}"
        assert ae.clean_ram.call_count == 0

        r_track = core._execute_query_pipeline("поставь трек Сектор Газа в NoiraMusic", gemini_api_key=None)
        assert r_track["intent"] != "DISCORD_PLAY", f"Misrouted NoiraMusic track to Discord: {r_track}"

        r_ds = core._execute_query_pipeline(
            "добавь плейлист https://music.yandex.ru/users/u/playlists/3 в дс",
            gemini_api_key=None,
        )
        assert r_ds["intent"] == "DISCORD_PLAYLIST", f"Misrouted Discord playlist import: {r_ds}"


def test_wave_pagination_deduplicates_duplicate_ids_within_batch(tmp_path):
    """Duplicate track IDs returned within a single rotor_station_tracks pagination batch must be deduplicated."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from local_music_player import LocalMusicPlayerController, LocalPlaylistStore
    from yandex_music_service import YandexMusicService, YandexTokenStore

    qapp = QApplication.instance() or QApplication([])
    store = YandexTokenStore(config_path=tmp_path / "ym.json")
    store.set_token("y0_tok")
    lstore = LocalPlaylistStore(store_path=tmp_path / "lp.json")

    def make_tr(tid, aid, title):
        obj = types.SimpleNamespace(
            id=tid,
            track_id=f"{tid}:{aid}",
            title=title,
            albums=[types.SimpleNamespace(id=aid, title="Album")],
            artists=[types.SimpleNamespace(name="Artist")],
            duration_ms=120000,
            cover_uri="",
            lyrics_available=False,
        )
        obj.get_download_info = lambda get_direct_links=True: [
            types.SimpleNamespace(codec="mp3", bitrate_in_kbps=320, direct_link=f"https://cdn.example/{tid}.mp3")
        ]
        return obj

    def make_client(_tok):
        client = types.SimpleNamespace(
            me=types.SimpleNamespace(
                account=types.SimpleNamespace(uid="1", login="u", full_name="U", display_name="U"),
                plus=types.SimpleNamespace(has_plus=True),
            )
        )

        def rotor_tracks(station="user:onyourwave", settings2=True, queue=None):
            if queue is None:
                return types.SimpleNamespace(
                    batch_id="b1",
                    sequence=[types.SimpleNamespace(track=make_tr(i, 1, f"T{i}"), liked=False) for i in range(1, 5)],
                )
            dup_tr = make_tr(999, 1, "Dup999")
            return types.SimpleNamespace(
                batch_id="b2",
                sequence=[
                    types.SimpleNamespace(track=dup_tr, liked=False),
                    types.SimpleNamespace(track=dup_tr, liked=False),
                    types.SimpleNamespace(track=make_tr(1000, 1, "T1000"), liked=False),
                ],
            )

        client.rotor_station_tracks = rotor_tracks
        client.rotor_station_settings2 = lambda **kw: True
        client.rotor_station_feedback_radio_started = lambda *a, **kw: True
        client.rotor_station_feedback_track_started = lambda *a, **kw: True
        client.rotor_station_feedback_track_finished = lambda *a, **kw: True
        client.rotor_station_feedback_skip = lambda *a, **kw: True
        client.rotor_station_feedback = lambda *a, **kw: True
        return client

    svc = YandexMusicService(
        token_store=store,
        client_factory=make_client,
        cover_cache_dir=tmp_path / "covers",
    )
    ctrl = LocalMusicPlayerController(store=lstore, ym_service=svc)
    ctrl._player = None
    ctrl._audio_output = None

    try:
        ctrl.start_wave()
        for _ in range(60):
            qapp.processEvents()
            if ctrl.queue_tracks:
                break
            time.sleep(0.02)

        ctrl.next_track()
        for _ in range(60):
            qapp.processEvents()
            if len(ctrl.queue_tracks) > 4:
                break
            time.sleep(0.02)

        ids = [t.id for t in ctrl.queue_tracks]
        assert len(ids) == len(set(ids)), f"Duplicate track IDs in wave queue: {ids}"
        assert set(ids) == {"1:1", "2:1", "3:1", "4:1", "999:1", "1000:1"}
    finally:
        svc.shutdown(2000)


def test_sidebar_noiramusic_routes_to_music_not_ram():
    """Sidebar click on 'NoiraMusic' must open page 9 (NoiraMusicView), never page 2 (RAM cleaner)."""
    import app as app_mod

    assert app_mod.resolve_sidebar_tab_index("NoiraMusic") == 9
    assert app_mod.resolve_sidebar_tab_index("Очистка RAM") == 2
    assert app_mod.resolve_sidebar_tab_index("RAM") == 2
    assert app_mod.resolve_sidebar_tab_index("Диалог") == 0
    assert app_mod.resolve_sidebar_tab_index("Интеграции") == 7
    assert app_mod.resolve_sidebar_tab_index("Настройки") == 6

