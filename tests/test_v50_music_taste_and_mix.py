"""Tests for MusicTasteEngine, ArtistMixBuilder, dynamic rotation, and instant click-to-play."""

from __future__ import annotations

import json
import os
import random
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
ASSISTANT = ROOT / "Assistant"
for p in (str(ROOT), str(ASSISTANT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from PySide6.QtWidgets import QApplication  # noqa: E402
from yandex_music_service import TrackMeta  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_taste_engine_weights_cooldown_and_persistence(tmp_path):
    from music_taste_engine import MusicTasteEngine

    taste_file = tmp_path / "music_taste.json"
    eng = MusicTasteEngine(storage_path=taste_file)

    t1 = TrackMeta(id="t1", title="Hit Song", artists=["Alpha"])
    t2 = TrackMeta(id="t2", title="Skip Song", artists=["Beta"])
    t3 = TrackMeta(id="t3", title="Hate Song", artists=["Gamma"])

    now = 1_700_000_000.0
    # full_listen (+0.35 / +0.35), manual_play (+0.50 / +0.35), like (+0.80 / +0.70)
    eng.record_full_listen(t1, now=now, save=False)
    eng.record_manual_play(t1, now=now, save=False)
    eng.record_like(t1, liked=True, now=now, save=False)

    r1 = eng.get_track_record("t1")
    a1 = eng.get_artist_record("Alpha")
    assert abs(r1["track_weight"] - 2.65) < 1e-3
    assert r1["completes"] == 1 and r1["manual_plays"] == 1 and r1["likes"] == 1
    assert abs(a1["artist_score"] - 1.40) < 1e-3

    # Early skip (< 2s) must NOT penalize
    assert eng.record_early_skip(t2, played_seconds=1.5, duration_seconds=180.0, now=now, save=False) is False
    # Early skip (> 2s and < 30%) penalizes x0.55, artist -0.15, 72h cooldown
    assert eng.record_early_skip(t2, played_seconds=10.0, duration_seconds=180.0, now=now, save=False) is True
    r2 = eng.get_track_record("t2")
    a2 = eng.get_artist_record("Beta")
    assert abs(r2["track_weight"] - 0.55) < 1e-3
    assert r2["skips"] == 1
    assert abs(a2["artist_score"] - (-0.15)) < 1e-3
    assert r2["cooldown_until"] >= now + 71.9 * 3600.0
    assert eng.compute_final_weight(t2, now=now + 60.0) == 0.0

    # Dislike sets weight to 0.0, artist -0.60
    eng.record_dislike(t3, now=now, save=False)
    assert eng.get_track_record("t3")["track_weight"] == 0.0
    assert eng.compute_final_weight(t3, now=now + 10_000_000.0, ignore_cooldown=True) == 0.0
    assert abs(eng.get_artist_record("Gamma")["artist_score"] - (-0.60)) < 1e-3

    # Persistence check across reload
    eng.save_sync()
    assert taste_file.exists()
    raw = json.loads(taste_file.read_text(encoding="utf-8"))
    assert "t1" in raw["tracks"] and "t2" in raw["tracks"]

    eng2 = MusicTasteEngine(storage_path=taste_file)
    assert abs(eng2.get_track_record("t1")["track_weight"] - 2.65) < 1e-3
    assert eng2.get_track_record("t2")["skips"] == 1

    # Weighted ordering puts high-weight t1 first far more often than skipped t2 (after cooldown)
    wins = 0
    rng = random.Random(42)
    for _ in range(100):
        ordered = eng2.weighted_order([t1, t2], rng=rng, now=now + 80 * 3600.0)
        if ordered[0].id == "t1":
            wins += 1
    assert wins > 70


def test_dynamic_featured_artist_rotation_no_repeats(tmp_path):
    from music_taste_engine import MusicTasteEngine

    taste_file = tmp_path / "taste_rot.json"
    eng = MusicTasteEngine(storage_path=taste_file)
    favs = ["Art1", "Art2", "Art3", "Art4", "Art5", "Art6", "Art7", "Art8"]
    for a in favs:
        eng.record_full_listen(TrackMeta(id=f"id_{a}", title="Song", artists=[a]), save=False)
    # Negative-score artist must be excluded
    eng.record_dislike(TrackMeta(id="bad", title="Bad", artists=["BadArt"]), save=False)

    run1 = eng.pick_featured_artists(count=3, rng=random.Random(1), save=False)
    eng.save_sync()
    assert len(run1) == 3
    assert "BadArt" not in run1

    # Second launch reads last_featured_artists and picks 3 DIFFERENT artists
    eng_relaunch = MusicTasteEngine(storage_path=taste_file)
    run2 = eng_relaunch.pick_featured_artists(count=3, rng=random.Random(2), save=False)
    eng_relaunch.save_sync()
    assert len(run2) == 3
    assert set(run1).isdisjoint(set(run2))
    assert "BadArt" not in run2


def test_interleave_artist_mix_ratio_and_streak():
    from artist_mix_builder import interleave_artist_mix

    seed = [TrackMeta(id=f"s{i}", title=f"Seed {i}", artists=["MainArtist"]) for i in range(10)]
    sim = [
        TrackMeta(id=f"r{i}", title=f"Sim {i}", artists=[f"Sim{i % 6}"])
        for i in range(20)
    ]
    mixed = interleave_artist_mix(seed, sim, "MainArtist", max_tracks=21, seed_ratio=0.33, rng=random.Random(7))
    assert len(mixed) == 21
    seed_cnt = sum(1 for t in mixed if t.artists[0] == "MainArtist")
    assert 6 <= seed_cnt <= 8  # ~30-35% seed

    # No artist more than 2 times in a row
    for i in range(2, len(mixed)):
        assert not (mixed[i].artists[0] == mixed[i - 1].artists[0] == mixed[i - 2].artists[0])


def test_wave_arc_click_sets_loading_and_triggers_station(qapp):
    from music_player_view import NoiraMusicView

    view = NoiraMusicView()
    view.resize(1360, 780)
    view.show()
    view.switch_tab(view.TAB_WAVE, animate=False)

    called = []
    view.ctrl.start_artist_mix = lambda name: (called.append(("artist", name)), (True, "ok"))[1]
    view.ctrl.start_wave = lambda ws=None: (called.append(("wave", ws)), (True, "ok"))[1]

    # Clicking "Моя волна" in left sidebar MUST NOT start music automatically
    wave_nav_idx = next(i for i, (_b, _svg, t, _p) in enumerate(view._nav_meta) if t == view.TAB_WAVE)
    view._on_primary_nav_clicked(view.TAB_WAVE, ("wave", "main", "Моя волна", "#FFE600"), wave_nav_idx)
    assert called == []
    assert view.wave_hero.hero_progress_pill._title == "Нажмите Play для запуска"

    # Clicking artist item only selects category WITHOUT auto-starting playback
    view.wave_arc_wheel.merge_artist_items([("whatsaheart", None, "")])
    artist_item = next(it for it in view.wave_arc_wheel.items() if it.kind == "artist")
    view._on_wave_arc_activated_ex(artist_item, False)
    assert called == []
    assert view.wave_hero.hero_progress_pill._title == "Нажмите Play для запуска"

    # Pressing Play starts the selected artist mix + shows 'Подбираем трек...'
    view.wave_hero.wave_play_btn.click()
    assert called[-1][0] == "artist"
    assert called[-1][1] == artist_item.value
    assert view.wave_hero.hero_progress_pill._title == "Подбираем трек..."

    # Selecting mood item while music is playing switches pending category without auto-skipping
    view.ctrl._is_playing = True
    mood_item = next(it for it in view.wave_arc_wheel.items() if it.group_key == "mood_energy")
    prev_len = len(called)
    view._on_wave_arc_activated_ex(mood_item, False)
    assert len(called) == prev_len

    # Pressing Play launches the newly selected mood category with a real WaveSettings object
    view.wave_hero.wave_play_btn.click()
    assert called[-1][0] == "wave"
    assert called[-1][1].mood_energy == mood_item.value

    # Pressing Play again on the same active playing category pauses playback
    paused = []
    view.ctrl._is_playing = True
    view.ctrl.pause = lambda reason="manual": (paused.append(reason), (True, "ok"))[1]
    view.wave_hero.wave_play_btn.click()
    assert paused == ["manual"]
    view.shutdown()


def test_daily_playlist_history_dedup_and_midnight_reset(tmp_path):
    from music_taste_engine import MusicTasteEngine

    f = tmp_path / "taste_daily.json"
    eng = MusicTasteEngine(storage_path=f)
    t1 = TrackMeta(id="d1", title="First", artists=["A1"])
    t2 = TrackMeta(id="d2", title="Second", artists=["A2"])

    eng.record_daily_play(t1, save=False)
    eng.record_daily_play(t2, save=False)
    eng.record_daily_play(t1, save=False)  # re-play moves t1 to top, no duplicate
    eng.save_sync()

    daily = eng.get_daily_tracks()
    assert [t["id"] for t in daily] == ["d1", "d2"]
    assert eng.get_daily_count() == 2

    # Simulate yesterday's date in JSON -> auto-reset to empty on load
    raw = json.loads(f.read_text(encoding="utf-8"))
    raw["daily_history"]["date"] = "2020-01-01"
    f.write_text(json.dumps(raw), encoding="utf-8")

    eng2 = MusicTasteEngine(storage_path=f)
    assert eng2.get_daily_count() == 0
    assert eng2.get_daily_tracks() == []


def test_featured_artists_never_injects_hardcoded_artists_and_reads_stats(tmp_path):
    from music_taste_engine import MusicTasteEngine

    taste_p = tmp_path / "taste.json"
    stats_p = tmp_path / "listening_stats.json"
    eng = MusicTasteEngine(storage_path=taste_p)

    # Completely empty history & fallback -> MUST return empty list, never Macan/Кино/Три дня дождя!
    assert eng.pick_featured_artists(count=3, stats_path=stats_p, save=False) == []

    # With real listening_stats.json -> picks user's real artists & filters out synthetic test names
    stats_p.write_text(
        json.dumps(
            {
                "events": [
                    {"artist": "Synth Artist 10", "seconds": 9999.0},
                    {"artist": "whatsaheart", "seconds": 1465.0},
                    {"artist": "билборды", "seconds": 866.0},
                    {"artist": "Melanie Martinez", "seconds": 620.0},
                    {"artist": "Artist 1", "seconds": 500.0},
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    picked = eng.pick_featured_artists(count=3, stats_path=stats_p, rng=random.Random(3), save=False)
    assert set(picked) == {"whatsaheart", "билборды", "Melanie Martinez"}
    for banned in ("Macan", "Кино", "Три дня дождя", "Miyagi & Эндшпиль", "Synth Artist 10", "Artist 1"):
        assert banned not in picked


def test_startup_wave_prewarm_downloads_first_3_and_fast_starts(qapp, tmp_path):
    from music_audio_cache import SlidingWindowAudioCache
    from music_player_controller import MusicPlayerController
    from yandex_music_service import WaveSettings

    downloaded: list[str] = []
    cache = SlidingWindowAudioCache(cache_dir=tmp_path / "audio_cache")
    cache._download_track_with_retry = lambda meta: (downloaded.append(meta.id) or str(tmp_path / f"{meta.id}.mp3"))

    ctrl = MusicPlayerController(store=None, ym_service=None)
    ctrl.audio_cache.shutdown(cleanup=False)
    ctrl.audio_cache = cache

    # Fake YM service that delivers 5 wave tracks without auto-playing
    class _FakeYM:
        def has_token(self):
            return True

        class token_store:
            @staticmethod
            def get_wave_settings():
                return WaveSettings()

        def __init__(self):
            self.start_calls = 0
            self.feedback = []

        def start_wave_async(self, wave_settings=None, generation_id=0):
            self.start_calls += 1

        def send_rotor_feedback_async(self, fb_type, **_kw):
            self.feedback.append(fb_type)

        def preload_covers(self, _tracks, max_count=5):
            pass

    ym = _FakeYM()
    ctrl.ym_service = ym
    assert ctrl.warm_wave_cache() is True
    assert ym.start_calls == 1
    assert ctrl._is_playing is False
    assert ctrl.playback_status == "idle"

    batch = [TrackMeta(id=f"w{i}", title=f"W{i}", artists=["whatsaheart"]) for i in range(5)]
    ctrl._on_wave_batch_loaded(batch, "batch-1", False, "", ctrl._wave_gen_token)
    assert ctrl._wave_prewarmed is True
    assert ctrl._is_playing is False
    assert ctrl._current_index == -1

    # Give cache worker a moment to grab first 3 tracks
    deadline = time.time() + 2.0
    while len(downloaded) < 3 and time.time() < deadline:
        qapp.processEvents()
        time.sleep(0.02)
    assert downloaded == [t.id for t in ctrl.queue_tracks[:3]]
    assert set(downloaded).issubset({t.id for t in batch})

    # Pressing Play on Моя волна MUST reuse the prewarmed queue without re-fetching!
    played_idx: list[int] = []
    ctrl.play_queue_index = lambda idx: (played_idx.append(idx), (True, "ok"))[1]
    ok, _msg = ctrl.start_wave(WaveSettings())
    assert ok is True
    assert played_idx == [0]
    assert ym.start_calls == 1
    cache.shutdown(cleanup=True)
