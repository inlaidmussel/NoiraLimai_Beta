"""Unit-тесты 4-ступенчатого гибридного движка рекомендаций NoiraMusic."""

from __future__ import annotations

import json
import math
import os
import random
import sqlite3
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

import music_taste_engine as mte  # noqa: E402
from music_recommender import (  # noqa: E402
    WAVE_PRESETS,
    MusicRecommender,
    evaluate_remix_filter,
    resolve_wave_preset,
)
from music_taste_engine import (  # noqa: E402
    MusicTasteEngine,
    apply_time_decay,
    build_base_norm_key,
    detect_variant,
)
from yandex_music_service import TrackMeta  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_json_to_sqlite_migration_and_backup(tmp_path, monkeypatch):
    # Имитируем дефолтный путь миграции, чтобы проверить переименование в .json.bak
    fake_json = tmp_path / "music_taste.json"
    fake_db = tmp_path / "music_taste.db"
    monkeypatch.setattr(mte, "DEFAULT_TASTE_JSON_PATH", fake_json)
    monkeypatch.setattr(mte, "DEFAULT_TASTE_DB_PATH", fake_db)

    payload = {
        "tracks": {
            "101:1": {
                "title": "Midnight City",
                "artist": "M83",
                "cover_url": "https://example.com/1.jpg",
                "track_weight": 2.4,
                "completes": 3,
                "skips": 0,
                "manual_plays": 1,
                "likes": 1,
                "dislikes": 0,
                "disliked": False,
                "last_played_at": 1_700_000_000.0,
                "cooldown_until": 0.0,
            },
            "202:2": {
                "title": "Bad Track (Slowed & Reverb)",
                "artist": "Someone",
                "track_weight": 0.0,
                "disliked": True,
                "dislikes": 1,
            },
        },
        "artists": {
            "m83": {
                "name": "M83",
                "artist_score": 1.75,
                "completes": 3,
                "likes": 1,
            }
        },
        "recent_track_ids": ["101:1"],
        "daily_history": {"date": time.strftime("%Y-%m-%d"), "tracks": [{"id": "101:1", "title": "Midnight City"}]},
    }
    fake_json.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    eng = MusicTasteEngine(storage_path=fake_db)
    try:
        assert fake_db.exists()
        assert (tmp_path / "music_taste.json.bak").exists()
        assert not fake_json.exists()

        # Проверяем наличие всех 6 таблиц + WAL режим
        conn = sqlite3.connect(str(fake_db))
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        conn.close()
        assert {"tracks", "artists", "transitions", "context_weights", "remix_preferences", "play_events"}.issubset(tables)

        r1 = eng.get_track_record("101:1")
        assert r1["title"] == "Midnight City"
        assert r1["likes"] == 1 and r1["plays"] == 4
        r2 = eng.get_track_record("202:2")
        assert r2["disliked"] is True and r2["is_variant"] is True and r2["variant_type"] == "slowed"
        assert abs(eng.get_artist_record("M83")["affinity"] - 1.75) < 1e-3
        assert eng.get_daily_count() == 1
        # Глобальные дефолты remix_preferences = -0.35
        assert abs(eng.get_remix_pref("type:slowed")["remix_affinity"] - (-0.35)) < 1e-3
    finally:
        eng.close()


def test_detect_variant_and_base_norm_key():
    assert detect_variant("Track A (Speed Up)") == (True, "speed_up")
    assert detect_variant("Track A", version="ускоренная версия") == (True, "speed_up")
    assert detect_variant("Track B (Hardtekk Edit)") == (True, "hardtekk")
    assert detect_variant("Track C - slowed & reverb") == (True, "slowed")
    assert detect_variant("Track D", version="Slowed + Reverb") == (True, "slowed")
    assert detect_variant("Track E [Nightcore]") == (True, "nightcore")
    assert detect_variant("Track F (Phonk Remix)") == (True, "phonk")
    assert detect_variant("Track G (Bass Boosted)") == (True, "bass_boosted")
    assert detect_variant("Track H (DJ X Remix)") == (True, "remix")
    assert detect_variant("Track I (Remastered 2020)") == (False, "original")

    k1 = build_base_norm_key("Artist One", "My Song (Remastered 2020) (feat. Guest)")
    k2 = build_base_norm_key("Artist One", "My Song (Slowed & Reverb)")
    k3 = build_base_norm_key("Artist One", "My Song - Speed Up (Explicit)")
    assert k1 == k2 == k3 == "artist one::my song"


def test_selective_remix_filter_rules(tmp_path):
    eng = MusicTasteEngine(storage_path=tmp_path / "taste.db")
    try:
        now = 1_750_000_000.0
        # 1. Лайкнутый hardtekk/speed_up ремикс -> свободно проходит через белый список
        fav_remix = TrackMeta(id="rx_fav", title="Pulse (Hardtekk Speed Up)", artists=["Raver"], duration_ms=180000)
        eng.record_like(fav_remix, liked=True, now=now)
        allowed, b_remix, is_fav = evaluate_remix_filter(fav_remix, eng)
        assert allowed is True and b_remix > 0.0 and is_fav is True

        # 2. Непрошеный slowed & reverb / speed up любимого оригинала -> жёсткий отсев
        orig = TrackMeta(id="orig_1", title="Sunrise", artists=["Solar"], duration_ms=200000)
        eng.record_like(orig, liked=True, now=now)
        unsolicited_slowed = TrackMeta(id="orig_1_sl", title="Sunrise (Slowed & Reverb)", artists=["Solar"], duration_ms=210000)
        unsolicited_speed = TrackMeta(id="orig_1_sp", title="Sunrise (Speed Up)", artists=["Solar"], duration_ms=170000)
        assert evaluate_remix_filter(unsolicited_slowed, eng)[0] is False
        assert evaluate_remix_filter(unsolicited_speed, eng)[0] is False

        # 3. Скип ремикса ставит block_remixes=True для ЭТОЙ песни, не трогая лайкнутые ремиксы других песен
        skipped_remix = TrackMeta(id="rx_bad", title="Wave (Speed Up)", artists=["Other"], duration_ms=180000)
        eng.record_early_skip(skipped_remix, played_seconds=5.0, duration_seconds=180.0, now=now)
        bnk_bad = build_base_norm_key("Other", "Wave (Speed Up)")
        assert eng.get_remix_pref(f"song:{bnk_bad}")["block_remixes"] is True
        another_remix_same_song = TrackMeta(id="rx_bad2", title="Wave (Nightcore)", artists=["Other"], duration_ms=170000)
        assert evaluate_remix_filter(another_remix_same_song, eng)[0] is False

        # При этом лайкнутый ремикс ДРУГОЙ песни по-прежнему проходит!
        assert evaluate_remix_filter(fav_remix, eng)[0] is True

        # 4. Незнакомая песня с дефолтным type:slowed = -0.35 проходит со штрафом -0.25
        unknown_slowed = TrackMeta(id="unk_sl", title="Mystery (Slowed)", artists=["Ghost"], duration_ms=180000)
        ok_u, pen_u, fav_u = evaluate_remix_filter(unknown_slowed, eng)
        assert ok_u is True and abs(pen_u - (-0.25)) < 1e-6 and fav_u is False
    finally:
        eng.close()


def test_time_decay_tau_45_days():
    now = 1_750_000_000.0
    raw = 2.0
    assert abs(apply_time_decay(raw, now, now=now) - raw) < 1e-6
    eff_45 = apply_time_decay(raw, now - 45.0 * 86400.0, now=now)
    assert abs(eff_45 - (raw * math.exp(-1.0))) < 1e-4
    eff_90 = apply_time_decay(raw, now - 90.0 * 86400.0, now=now)
    assert eff_90 < eff_45 < raw


def test_mmr_artist_spacing_at_least_5_tracks(tmp_path):
    eng = MusicTasteEngine(storage_path=tmp_path / "mmr.db")
    try:
        rec = MusicRecommender(eng, rng=random.Random(7))
        pool = []
        # 6 треков одного очень любимого артиста + 8 треков разных артистов
        for i in range(6):
            t = TrackMeta(id=f"dup_{i}", title=f"Hit {i}", artists=["StarArtist"], album_id=f"alb_s{i}", genre="rock", duration_ms=190000)
            eng.record_like(t, liked=True, now=1_750_000_000.0 - 10 * 86400.0)
            pool.append(t)
        for i in range(8):
            pool.append(TrackMeta(id=f"alt_{i}", title=f"Song {i}", artists=[f"Artist_{i}"], album_id=f"alb_a{i}", genre=f"g_{i % 4}", duration_ms=190000))

        queue = rec.build_queue(pool, output_size=10, target_pool_size=40, now=1_750_000_000.0)
        assert len(queue) == 10
        # Проверяем: ни один артист не повторяется ближе чем через 5 треков (разность индексов >= 6 -> окно последних 5)
        last_seen: dict[str, int] = {}
        for idx, tr in enumerate(queue):
            art = tr.artists[0]
            if art in last_seen:
                assert idx - last_seen[art] > 5, f"Artist {art} repeated too close at {last_seen[art]} and {idx}"
            last_seen[art] = idx
    finally:
        eng.close()


def test_session_steering_vibe_shift_deep_dive_flow_lock(tmp_path):
    eng = MusicTasteEngine(storage_path=tmp_path / "steer.db")
    try:
        rec = MusicRecommender(eng, rng=random.Random(12))
        now = 1_750_000_000.0

        # Vibe Shift после 2 скипов подряд
        s1 = TrackMeta(id="s1", title="Sad 1", artists=["BadA"], genre="pop", duration_ms=180000)
        s2 = TrackMeta(id="s2", title="Sad 2", artists=["BadB"], genre="electronic", duration_ms=180000)
        assert rec.record_outcome(s1, "instant_skip", now=now) == ""
        assert rec.record_outcome(s2, "early_skip", now=now + 10) == "vibe_shift"
        assert rec.steering.is_banned("bada", "pop", now=now + 60) is True
        assert rec.steering.is_banned("badb", "electronic", now=now + 60) is True
        assert rec.steering.active_mode_label(now=now + 60) == "Vibe Shift"

        # Проверка пересборки: забаненные артисты/жанры исключаются
        cand = [
            TrackMeta(id="c1", title="Skip Me", artists=["BadA"], genre="indie", duration_ms=180000),
            TrackMeta(id="c2", title="Pop Track", artists=["Good1"], genre="pop", duration_ms=180000),
            TrackMeta(id="c3", title="Fresh Rock", artists=["RockHero"], genre="rock", duration_ms=180000),
        ]
        out = rec.build_queue(cand, output_size=5, now=now + 60)
        assert [t.id for t in out] == ["c3"]

        # Deep Dive после лайка
        fav = TrackMeta(id="f1", title="Love", artists=["Muse"], genre="alt_rock", duration_ms=210000)
        assert rec.record_outcome(fav, "like", now=now + 120) == "deep_dive"
        assert rec.steering.is_deep_dive() is True
        assert rec.steering.deep_dive_remaining == 5
        assert rec.steering.active_mode_label(now=now + 120) == "Deep Dive"

        # Flow Lock после 3 полных прослушиваний подряд
        rec.steering.reset()
        for i in range(3):
            ev = rec.record_outcome(
                TrackMeta(id=f"fl_{i}", title=f"FL {i}", artists=[f"FLArt_{i}"], genre="rock", duration_ms=200000),
                "full_listen",
                now=now + 200 + i * 200,
            )
        assert ev == "flow_lock"
        assert rec.steering.is_flow_lock() is True
        assert rec.steering.active_mode_label(now=now + 1000) == "Flow Lock"
    finally:
        eng.close()


def test_no_false_skip_on_win_lock_and_tooltip_format(tmp_path, qapp):
    from local_music_player import LocalPlaylistStore
    from music_player_controller import MusicPlayerController

    eng = MusicTasteEngine(storage_path=tmp_path / "lock.db")
    try:
        t1 = TrackMeta(id="l1", title="Locked Track", artists=["SafeArtist"], duration_ms=200000)
        out = eng.record_playback_outcome(
            t1,
            played_seconds=6.0,
            duration_seconds=200.0,
            auto_advance=False,
            paused_by_lock=True,
        )
        assert out == "protected"
        assert eng.get_track_record("l1") == {}

        # Проверка ctrl.pause(reason="lock") -> next_track не записывает скип!
        ctrl = MusicPlayerController(store=LocalPlaylistStore(store_path=tmp_path / "pl.json"))
        ctrl.taste_engine = eng
        ctrl.recommender = MusicRecommender(eng)
        ctrl.queue_mode = "wave"
        ctrl.queue_tracks = [t1, TrackMeta(id="l2", title="Next Track", artists=["OtherArt"], duration_ms=200000)]
        ctrl._current_index = 0
        ctrl._accumulated_play_sec = 7.0
        ctrl._duration_ms = 200000
        ctrl.pause(reason="lock")
        assert ctrl._paused_by_lock is True
        ctrl.next_track(auto_advance=False)
        assert eng.get_track_record("l1") == {}
        assert ctrl.recommender.steering.consecutive_skips == 0

        # Проверка score_breakdown тултипа
        t1.score_breakdown = {
            "total": 0.87,
            "u_long": 0.42,
            "u_session": 0.31,
            "u_ctx": 0.14,
            "u_novelty": 0.5,
            "fatigue": 0.1,
            "b_remix": 0.15,
            "variant_type": "hardtekk",
            "source_bucket": "transitions",
            "steering_mode": "Deep Dive",
            "fav_remix": True,
        }
        tip = eng.format_track_reason(t1)
        assert "Скор 0.87" in tip
        assert "Вкус +0.42" in tip
        assert "Сессия +0.31" in tip
        assert "Контекст +0.14" in tip
        assert "Граф переходов" in tip
        assert "Deep Dive" in tip
        assert "Любимый ремикс" in tip

        # Проверка всех 6 пресетов WaveArcWheel
        assert resolve_wave_preset("Моя волна").key == "main"
        assert resolve_wave_preset("Любимое").key == "favorite"
        assert resolve_wave_preset("Вернувшийся хит").key == "popular"
        assert resolve_wave_preset("Ночной вайб").forced_context == "night"
        assert resolve_wave_preset("Бодрое").forced_context == "gaming"
        assert resolve_wave_preset("В стиле артиста", group_key="artist").is_artist_mix is True
        assert (WAVE_PRESETS["main"].w1, WAVE_PRESETS["main"].w2, WAVE_PRESETS["main"].w3, WAVE_PRESETS["main"].w4) == (0.35, 0.30, 0.20, 0.15)
        ctrl.shutdown()
    finally:
        eng.close()


def test_artist_and_genre_classification_thresholds(tmp_path):
    eng = MusicTasteEngine(storage_path=tmp_path / "cls.db")
    try:
        now = 1_750_000_000.0
        # Одиночный скип НЕ должен банить ни артиста, ни жанр
        single_skip = TrackMeta(id="sk1", title="One Skip", artists=["NeutralArt"], genre="jazz", duration_ms=200000)
        assert eng.record_early_skip(single_skip, played_seconds=10.0, duration_seconds=200.0, now=now) is True
        assert eng.get_artist_status("NeutralArt", now=now) == "neutral"
        assert eng.get_genre_status("jazz", now=now) == "neutral"

        # Артист -> liked (2 лайка, skips <= likes) и жанр -> liked (eff >= 2.0 и plays >= 3)
        for i in range(4):
            tr = TrackMeta(id=f"lk_{i}", title=f"Good {i}", artists=["FavBand"], genre="indie_rock", duration_ms=200000)
            eng.record_full_listen(tr, now=now)
            eng.record_like(tr, liked=True, now=now)
        assert eng.get_artist_status("FavBand", now=now) == "liked"
        assert eng.get_genre_status("indie_rock", now=now) == "liked"

        # Артист -> disliked (2 дизлайка)
        for i in range(2):
            tr = TrackMeta(id=f"bd_{i}", title=f"Bad {i}", artists=["HateArt"], genre="noise_pop", duration_ms=200000)
            eng.record_dislike(tr, now=now)
        assert eng.get_artist_status("HateArt", now=now) == "disliked"

        # Жанр -> disliked (eff <= -2.5, skips+dislikes >= 5, neg_ratio >= 0.70)
        for i in range(11):
            tr = TrackMeta(id=f"ng_{i}", title=f"Noise {i}", artists=[f"NArt_{i}"], genre="hyper_noise", duration_ms=200000)
            eng.record_dislike(tr, now=now)
        assert eng.get_genre_status("hyper_noise", now=now) == "disliked"

        # Проверка API списков и сводки
        summary = eng.get_taste_profile_summary(now=now)
        assert any(a["name"] == "FavBand" for a in summary["liked_artists"])
        assert any(a["name"] == "HateArt" for a in summary["disliked_artists"])
        assert any(g["genre_name"] == "indie_rock" for g in summary["liked_genres"])
        assert any(g["genre_name"] == "hyper_noise" for g in summary["disliked_genres"])
        assert len(eng.get_liked_artists(now=now)) == 1
        assert len(eng.get_disliked_genres(now=now)) == 1

        # Артист со скипами >= 4 и долей >= 75% -> disliked
        for i in range(4):
            tr = TrackMeta(id=f"sks_{i}", title=f"S {i}", artists=["SkipKing"], genre="pop", duration_ms=200000)
            eng.record_early_skip(tr, played_seconds=12.0, duration_seconds=200.0, now=now)
        assert eng.get_artist_status("SkipKing", now=now) == "disliked"
    finally:
        eng.close()


def test_disliked_artists_and_genres_filtered_out_and_liked_prioritized(tmp_path):
    eng = MusicTasteEngine(storage_path=tmp_path / "filt.db")
    try:
        now = 1_750_000_000.0
        for i in range(4):
            tr = TrackMeta(id=f"fav_{i}", title=f"Fav {i}", artists=["LovedArt"], genre="alt_rock", duration_ms=200000)
            eng.record_full_listen(tr, now=now - 10 * 86400.0)
            eng.record_like(tr, liked=True, now=now - 10 * 86400.0)
        for i in range(2):
            eng.record_dislike(
                TrackMeta(id=f"hate_{i}", title=f"Hate {i}", artists=["BannedArt"], genre="pop", duration_ms=200000),
                now=now - 10 * 86400.0,
            )
        # 14 дизлайков => -3.50 * exp(-10/45) = -2.80 <= -2.5 (остаётся disliked даже спустя 10 дней decay)
        for i in range(14):
            eng.record_dislike(
                TrackMeta(id=f"bg_{i}", title=f"BG {i}", artists=[f"BGArt_{i}"], genre="banned_genre", duration_ms=200000),
                now=now - 10 * 86400.0,
            )

        rec = MusicRecommender(eng, rng=random.Random(3))
        candidates = [
            TrackMeta(id="c_bad_art", title="No1", artists=["BannedArt"], genre="rock", duration_ms=200000),
            TrackMeta(id="c_bad_gen", title="No2", artists=["FineArt"], genre="banned_genre", duration_ms=200000),
            TrackMeta(id="c_ok_neutral", title="Yes1", artists=["OkArt"], genre="rock", duration_ms=200000),
            TrackMeta(id="c_ok_liked", title="Yes2", artists=["LovedArt"], genre="alt_rock", duration_ms=200000),
        ]
        # Передаём через explore/transitions чтобы проверить приоритизацию liked + жёсткий фильтр disliked
        out = rec.build_queue([], transition_candidates=candidates, output_size=10, now=now)
        out_ids = [t.id for t in out]
        assert "c_bad_art" not in out_ids
        assert "c_bad_gen" not in out_ids
        assert set(out_ids) == {"c_ok_neutral", "c_ok_liked"}
        assert out[0].score_breakdown["source_bucket"] == "transitions"
        assert out[0].id == "c_ok_liked"
    finally:
        eng.close()


def test_recheck_triggers_at_100_persists_across_restart(tmp_path):
    db_path = tmp_path / "recheck.db"
    now = 1_750_000_000.0
    eng1 = MusicTasteEngine(storage_path=db_path)
    try:
        # Создаём дизлайкнутый трек старше 14 дней (прошёл кулдаун)
        bad = TrackMeta(id="bad_1", title="Old Dislike", artists=["OldBadArt"], genre="synth", duration_ms=200000)
        eng1.record_dislike(bad, now=now - 20 * 86400.0)
        for _ in range(99):
            eng1.increment_tracks_since_recheck(1)
        assert eng1.get_tracks_since_recheck() == 99
    finally:
        eng1.close()

    # Перезапускаем движок -> счётчик обязан сохраниться
    eng2 = MusicTasteEngine(storage_path=db_path)
    try:
        assert eng2.get_tracks_since_recheck() == 99
        assert eng2.increment_tracks_since_recheck(1) == 100
        cand_row = eng2.pick_recheck_candidate(rng=random.Random(1), now=now)
        assert cand_row is not None and cand_row["track_id"] == "bad_1"

        # Проверка вставки слота «Проверка вкуса» в обход фильтра дизлайков в «Моей волне»
        rec = MusicRecommender(eng2, rng=random.Random(5))
        recheck_meta = TrackMeta(id="bad_1", title="Old Dislike", artists=["OldBadArt"], genre="synth", duration_ms=200000)
        normal = [TrackMeta(id=f"n_{i}", title=f"N{i}", artists=[f"A{i}"], genre="rock", duration_ms=200000) for i in range(5)]
        q_main = rec.build_queue(normal, recheck_candidate=recheck_meta, output_size=6, now=now)
        matched = [t for t in q_main if t.id == "bad_1"]
        assert len(matched) == 1
        assert matched[0].score_breakdown["is_recheck"] is True
        tip = eng2.format_track_reason(matched[0])
        assert "Проверка вкуса (1/100)" in tip
        assert "Проверяем, не изменилось ли мнение" in tip

        # В режиме «Любимое» проверочный трек НЕ вставляется
        rec.set_preset("Любимое")
        q_fav = rec.build_queue(normal, recheck_candidate=TrackMeta(id="bad_1", title="Old Dislike", artists=["OldBadArt"], genre="synth", duration_ms=200000), output_size=6, now=now)
        assert all(t.id != "bad_1" for t in q_fav)

        eng2.reset_tracks_since_recheck()
        assert eng2.get_tracks_since_recheck() == 0
    finally:
        eng2.close()


def test_recheck_rehabilitation_and_exponential_cooldown(tmp_path):
    eng = MusicTasteEngine(storage_path=tmp_path / "rehab.db")
    try:
        now = 1_750_000_000.0
        # 1. Трек для реабилитации
        t_ok = TrackMeta(id="r_ok", title="Changed Mind", artists=["Comeback"], genre="dream", duration_ms=200000)
        eng.record_dislike(t_ok, now=now - 30 * 86400.0)
        eng.record_dislike(TrackMeta(id="r_ok2", title="Other", artists=["Comeback"], genre="dream", duration_ms=200000), now=now - 30 * 86400.0)
        assert eng.get_artist_status("Comeback", now=now) == "disliked"

        t_ok.score_breakdown = {"is_recheck": True}
        out_ok = eng.record_playback_outcome(t_ok, played_seconds=180.0, duration_seconds=200.0, auto_advance=True, now=now)
        assert out_ok == "full_listen"
        rec_ok = eng.get_track_record("r_ok")
        assert rec_ok["disliked"] is False
        assert rec_ok["recheck_fails"] == 0
        assert rec_ok["ewma_score"] >= 0.8
        # 2 дизлайка (-1.20) + реабилитационный бонус (+1.20) = 0.0
        assert abs(eng.get_artist_record("Comeback", now=now)["affinity"] - 0.0) < 1e-3
        assert eng.get_genre_record("dream", now=now)["affinity"] > 0.0

        # 2. Трек для повторного провала проверки -> рост recheck_fails и кулдауна (14 -> 28 дней)
        eng2 = MusicTasteEngine(storage_path=tmp_path / "rehab_cd.db")
        try:
            t_no = TrackMeta(id="r_no", title="Still Bad", artists=["Nope"], genre="harsh", duration_ms=200000)
            eng2.record_dislike(t_no, now=now - 20 * 86400.0)
            t_no.score_breakdown = {"is_recheck": True}
            assert eng2.record_early_skip(t_no, played_seconds=5.0, duration_seconds=200.0, now=now) is True
            rec_no = eng2.get_track_record("r_no")
            assert rec_no["recheck_fails"] == 1
            assert rec_no["disliked"] is True
            # На 20-й день (меньше 28 дней кулдауна при fails=1) не должен выбираться
            assert eng2.pick_recheck_candidate(now=now + 20 * 86400.0) is None
            # На 29-й день снова доступен
            picked = eng2.pick_recheck_candidate(now=now + 29 * 86400.0)
            assert picked is not None and picked["track_id"] == "r_no"
        finally:
            eng2.close()
    finally:
        eng.close()


def test_recheck_skip_does_not_trigger_vibe_shift(tmp_path):
    eng = MusicTasteEngine(storage_path=tmp_path / "novibe.db")
    try:
        rec = MusicRecommender(eng, rng=random.Random(9))
        now = 1_750_000_000.0
        normal_skip = TrackMeta(id="s_norm", title="Normal", artists=["ArtN"], genre="pop", duration_ms=200000)
        recheck_skip = TrackMeta(
            id="s_rec",
            title="Recheck",
            artists=["ArtR"],
            genre="synth",
            duration_ms=200000,
            score_breakdown={"is_recheck": True},
        )
        assert rec.record_outcome(normal_skip, "early_skip", now=now) == ""
        assert rec.steering.consecutive_skips == 1
        # Второй скип — на проверочном треке -> Vibe Shift НЕ запускается!
        assert rec.record_outcome(recheck_skip, "instant_skip", now=now + 5) == ""
        assert rec.steering.is_vibe_shift(now=now + 10) is False
        assert rec.steering.consecutive_skips == 1
        assert rec.steering.is_banned("artr", "synth", now=now + 10) is False
    finally:
        eng.close()


def test_is_strictly_english_track():
    from music_recommender import is_strictly_english_track

    # Культовые англоязычные хиты 1980–2020-х (включая короткие 1–2 слова и исключения диакритики)
    allowed = [
        TrackMeta(id="e1", title="Take On Me", artists=["a-ha"], genre="pop", year=1985),
        TrackMeta(id="e2", title="Numb", artists=["Linkin Park"], genre="rock", year=2003),
        TrackMeta(id="e3", title="Creep", artists=["Radiohead"], genre="alt_rock", year=1992),
        TrackMeta(id="e4", title="Blinding Lights", artists=["The Weeknd"], genre="pop", year=2019),
        TrackMeta(id="e5", title="Billie Jean", artists=["Michael Jackson"], genre="pop", year=1982),
        TrackMeta(id="e6", title="Thriller", artists=["Michael Jackson"], genre="pop", year=1982),
        TrackMeta(id="e7", title="It's a Sin", artists=["Pet Shop Boys"], genre="synthpop", year=1987),
        TrackMeta(id="e8", title="Fortunate Son", artists=["Creedence Clearwater Revival"], genre="rock", year=1980),
        TrackMeta(id="e9", title="Kickstart My Heart", artists=["Mötley Crüe"], genre="rock", year=1989),
        TrackMeta(id="e10", title="Crazy in Love", artists=["Beyoncé"], genre="rnb", year=2003),
    ]
    for tr in allowed:
        assert is_strictly_english_track(tr, min_year=1980) is True, f"False reject on {tr.artist_str} - {tr.title}"

    # Жёсткий отсев неанглийских и до-1980 треков
    rejected = [
        TrackMeta(id="x1", title="Papaoutai", artists=["Stromae"], genre="pop", year=2013),
        TrackMeta(id="x2", title="Dernière danse", artists=["Indila"], genre="pop", year=2013),
        TrackMeta(id="x3", title="Du hast", artists=["Rammstein"], genre="metal", year=1997),
        TrackMeta(id="x4", title="99 Luftballons", artists=["Nena"], genre="pop", year=1983),
        TrackMeta(id="x5", title="Despacito", artists=["Luis Fonsi"], genre="pop", year=2017),
        TrackMeta(id="x6", title="Tití Me Preguntó", artists=["Bad Bunny"], genre="latin", year=2022),
        TrackMeta(id="x7", title="Группа крови", artists=["Кино"], genre="rock", year=1988),
        TrackMeta(id="x8", title="Blood Type", artists=["Kino"], genre="rusrock", year=1988),
        TrackMeta(id="x9", title="Dynamite", artists=["BTS"], genre="kpop", year=2020),
        TrackMeta(id="x10", title="Bohemian Rhapsody", artists=["Queen"], genre="rock", year=1975),
        TrackMeta(id="x11", title="La Vie En Rose", artists=["Unknown"], genre="chanson", year=1990),
    ]
    for tr in rejected:
        assert is_strictly_english_track(tr, min_year=1980) is False, f"Missed reject on {tr.artist_str} - {tr.title}"


def test_english_hits_80s_plus_wave_filters_and_wheel_item(tmp_path):
    from music_yandex_shell import default_wave_arc_items

    items = default_wave_arc_items()
    en_items = [it for it in items if it.id == "english_iconic_80s_plus"]
    assert len(en_items) == 1
    assert en_items[0].title == "Английские хиты 80+"
    assert en_items[0].shape == "vinyl"

    preset = resolve_wave_preset("english_iconic_80s_plus")
    assert (preset.w1, preset.w2, preset.w3, preset.w4) == (0.35, 0.30, 0.15, 0.20)
    assert preset.english_only is True and preset.min_year == 1980

    eng = MusicTasteEngine(storage_path=tmp_path / "en_wave.db")
    try:
        now = 1_750_000_000.0
        # Любимый оригинал -> его непрошеный speed up должен отсеяться
        orig = TrackMeta(id="orig_en", title="Take On Me", artists=["a-ha"], genre="pop", year=1985, duration_ms=225000)
        eng.record_like(orig, liked=True, now=now - 10 * 86400.0)
        unsolicited_remix = TrackMeta(id="orig_en_sp", title="Take On Me (Speed Up)", artists=["a-ha"], genre="pop", year=2023, duration_ms=190000)

        # Лайкнутый ремикс другой песни -> проходит
        liked_rx = TrackMeta(id="rx_ok_en", title="Midnight (Remix)", artists=["SynthHero"], genre="electronic", year=2020, duration_ms=200000)
        eng.record_like(liked_rx, liked=True, now=now - 10 * 86400.0)

        # Disliked артист
        for i in range(2):
            eng.record_dislike(TrackMeta(id=f"d_{i}", title=f"Bad {i}", artists=["BadEngArt"], genre="pop", year=2010, duration_ms=200000), now=now - 10 * 86400.0)

        # Неанглийский проверочный трек НЕ должен попадать в волну english_iconic_80s_plus
        ru_recheck = TrackMeta(id="ru_rec", title="Привет", artists=["РуАртист"], genre="ruspop", year=2015, duration_ms=200000)

        rec = MusicRecommender(eng, rng=random.Random(4))
        rec.set_preset("english_iconic_80s_plus")
        pool = [
            orig,
            unsolicited_remix,
            liked_rx,
            TrackMeta(id="bad_art_en", title="No Song", artists=["BadEngArt"], genre="rock", year=2005, duration_ms=200000),
            TrackMeta(id="fr_1", title="Dernière danse", artists=["Indila"], genre="pop", year=2013, duration_ms=210000),
            TrackMeta(id="old_75", title="Classic 75", artists=["OldBand"], genre="rock", year=1975, duration_ms=210000),
            TrackMeta(id="ok_90s", title="Creep", artists=["Radiohead"], genre="alt_rock", year=1992, duration_ms=238000),
        ]
        out = rec.build_queue(pool, recheck_candidate=ru_recheck, output_size=10, now=now)
        ids = {t.id for t in out}
        assert "orig_en" in ids
        assert "rx_ok_en" in ids
        assert "ok_90s" in ids
        assert "orig_en_sp" not in ids
        assert "bad_art_en" not in ids
        assert "fr_1" not in ids
        assert "old_75" not in ids
        assert "ru_rec" not in ids
        for t in out:
            assert isinstance(t.score_breakdown, dict) and "total" in t.score_breakdown
    finally:
        eng.close()


def test_cross_mode_signals_and_single_track_auto_continue(tmp_path, qapp):
    from local_music_player import LocalPlaylistStore
    from music_player_controller import MusicPlayerController
    from yandex_music_service import WaveSettings

    class _MockYM:
        def __init__(self):
            self.station_calls = []
            self.stream_url_resolved = type("S", (), {"connect": lambda *_a: None, "disconnect": lambda *_a: None})()
            self.wave_batch_loaded = type("S", (), {"connect": lambda *_a: None, "disconnect": lambda *_a: None})()
            self.track_like_updated = type("S", (), {"connect": lambda *_a: None, "disconnect": lambda *_a: None})()
            self.token_store = type("TS", (), {"get_wave_settings": lambda _s: WaveSettings()})()

        def has_token(self):
            return True

        def send_rotor_feedback_async(self, *_a, **_kw):
            pass

        def toggle_like_async(self, *_a, **_kw):
            pass

        def resolve_stream_url_async(self, *_a, **_kw):
            pass

        def fetch_station_tracks_async(self, station_id, generation_id=0, **_kw):
            self.station_calls.append((station_id, generation_id))

        def preload_covers(self, *_a, **_kw):
            pass

    eng = MusicTasteEngine(storage_path=tmp_path / "cross.db")
    try:
        ctrl = MusicPlayerController(store=LocalPlaylistStore(store_path=tmp_path / "pl.json"))
        ctrl.taste_engine.close()
        ctrl.taste_engine = eng
        ctrl.recommender = MusicRecommender(eng)
        ym = _MockYM()
        ctrl.ym_service = ym

        # 1. Трек, запущенный из Поиска / Коллекции (НЕ из Моей волны) -> дизлайк и лайк ОБЯЗАТЕЛЬНО пишутся в профиль
        t_search = TrackMeta(id="999:1", title="Search Track", artists=["SearchArt"], genre="indie", year=2021, duration_ms=200000)
        ctrl.play_yandex_queue([t_search], start_index=0)
        assert ctrl.queue_mode == "collection"
        ok_d, _ = ctrl.dislike_and_skip_current_track()
        assert eng.get_track_record("999:1")["disliked"] is True
        assert eng.get_artist_record("SearchArt")["dislikes"] == 1
        assert eng.get_genre_record("indie")["dislikes"] == 1

        # 2. Завершение одиночного трека из Поиска/Трендов -> умное автопродолжение через MusicRecommender (track:<id>)
        t_single = TrackMeta(id="12345:1", title="Solo Hit", artists=["SoloHero"], genre="rock", year=2018, duration_ms=200000)
        ctrl.play_yandex_queue([t_single], start_index=0)
        ctrl.store.set_repeat_mode("off")
        ctrl._accumulated_play_sec = 190.0
        ctrl._duration_ms = 200000
        ctrl.next_track(auto_advance=True)
        assert ctrl.queue_mode == "wave"
        assert ctrl.recommender.steering.is_deep_dive() is True
        assert ym.station_calls and ym.station_calls[-1][0] == "track:12345"
        assert eng.get_artist_record("SoloHero")["completes"] == 1

        # 3. Сигнал от трека из коллекции реально отсеивает его в english_iconic_80s_plus
        rec = MusicRecommender(eng, rng=random.Random(2))
        rec.set_preset("english_iconic_80s_plus")
        q_en = rec.build_queue([t_search, t_single])
        assert all(t.id != "999:1" for t in q_en)
        ctrl.shutdown()
    finally:
        eng.close()

