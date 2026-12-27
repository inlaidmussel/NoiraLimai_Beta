"""Tests for universal lyrics alignment (Silero VAD + FFT XCorr, strict LRC scoring, cache validation)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
ASSISTANT = ROOT / "Assistant"
for p in (str(ROOT), str(ASSISTANT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from PySide6.QtWidgets import QApplication  # noqa: E402
from lyrics_aligner import align_lrc_by_vad_xcorr, align_plain_lyrics_by_vad  # noqa: E402
from lyrics_engine import (  # noqa: E402
    LyricLine,
    _LyricsLookupWorker,
    _score_lrc_candidate,
    format_lrc,
)


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_vad_xcorr_recovers_large_global_shift():
    # Synthetic vocal curve: 3 verse blocks starting at 12.0s, 30.0s, 52.0s (frame = 32ms)
    frame_ms = 32.0
    n_frames = int(75_000 / frame_ms)
    vprob = np.zeros(n_frames, dtype=np.float32)
    true_starts_ms = [12000, 15000, 18000, 30000, 33000, 36000, 52000, 55000, 58000]
    for s in true_starts_ms:
        f0 = int(s / frame_ms)
        f1 = min(n_frames, int((s + 2200) / frame_ms))
        vprob[f0:f1] = 0.92

    # Deliberately shift LRC 4.5s EARLY (like mismatched YouTube vs Spotify intro)
    shifted_input = [LyricLine(time_ms=max(0, s - 4500), text=f"Line {i}") for i, s in enumerate(true_starts_ms)]
    aligned, best_shift_ms, best_scale, conf = align_lrc_by_vad_xcorr(shifted_input, vprob, frame_ms=frame_ms)

    assert abs(best_scale - 1.0) < 0.02
    assert conf > 0.70
    assert abs(best_shift_ms - 4500) <= 220
    assert abs(aligned[0].time_ms - 12000) <= 220


def test_plain_lyrics_by_vad_skips_instrumental_intro():
    frame_ms = 32.0
    n_frames = int(45_000 / frame_ms)
    vprob = np.zeros(n_frames, dtype=np.float32)
    # 14s pure instrumental intro, vocals start at 14.0s and end at 36.0s
    vprob[int(14000 / frame_ms) : int(36000 / frame_ms)] = 0.90

    lines = ["Деньги падают с небес", "Я забираю снова этот cash", "Мы бросаемся по кругу", "Я сегодня лали суперфреш"]
    out = align_plain_lyrics_by_vad(lines, vprob, frame_ms=frame_ms, duration_ms=45000, line_cls=LyricLine)
    assert len(out) == 4
    # Must NOT jump to 00:03.00 during the 14s instrumental intro!
    assert out[0].time_ms >= 13500
    assert all(out[i].time_ms < out[i + 1].time_ms for i in range(len(out) - 1))


def test_lrc_candidate_scoring_rejects_slowed_and_wrong_duration():
    s_exact = _score_lrc_candidate("ELLA", "SUPERFRESH", 185_000, "ELLA", "SUPERFRESH", 185_000)
    s_wrong_dur = _score_lrc_candidate("ELLA", "SUPERFRESH", 205_000, "ELLA", "SUPERFRESH", 185_000)
    s_slowed = _score_lrc_candidate("ELLA", "SUPERFRESH (slowed + reverb)", 185_000, "ELLA", "SUPERFRESH", 185_000)
    assert s_exact > s_wrong_dur + 0.5
    assert s_exact > s_slowed + 0.3


def test_legacy_autosync_cache_is_invalidated_and_metadata_saved(tmp_path):
    _app()
    cache_p = tmp_path / "superfresh.lrc"
    legacy = "[ar:ELLA, ХОЛОД]\n[ti:SUPERFRESH]\n[by:Яндекс.Музыка · Авто-синк]\n[00:03.00] Деньги падают с небес\n"
    cache_p.write_text(legacy, encoding="utf-8")

    worker = _LyricsLookupWorker(
        token=1,
        track_key="sf",
        track_id="sf",
        artist="ELLA, ХОЛОД",
        title="SUPERFRESH",
        duration_ms=190_000,
        source_type="yandex",
        audio_source="",
        cache_path=cache_p,
        ym_service=None,
        enable_web=False,
        enable_whisper=False,
        force_whisper=False,
        whisper_model_provider=lambda: None,
    )
    # Legacy Авто-синк must NOT be accepted as a valid final cache hit!
    assert worker._read_cache() is None

    # New format_lrc preserves [length:...] and [re:noira-align-v2]
    saved = format_lrc(
        [LyricLine(time_ms=14200, text="Деньги падают с небес")],
        artist="ELLA, ХОЛОД",
        title="SUPERFRESH",
        source_label="Noira Forced-Sync (48/60)",
        duration_ms=190_000,
        align_tag="noira-align-v2",
    )
    assert "[length:03:10.00]" in saved
    assert "[re:noira-align-v2]" in saved
    cache_p.write_text(saved, encoding="utf-8")
    hit = worker._read_cache()
    assert hit is not None
    assert "Forced-Sync" in hit[1]
    assert hit[0][0].time_ms == 14200
    # Mismatched duration > 2.5s invalidates cache automatically
    worker.duration_ms = 205_000
    assert worker._read_cache() is None


def test_low_vad_coverage_does_not_cram_lines_fast():
    frame_ms = 32.0
    n_frames = int(180_000 / frame_ms)
    vprob = np.zeros(n_frames, dtype=np.float32)
    # Dense beat confused Silero VAD: only 3 tiny blips totaling ~10s across a 180s song!
    for s in (12000, 75000, 140000):
        vprob[int(s / frame_ms) : int((s + 3000) / frame_ms)] = 0.90

    lines = [f"Line number {i} text here" for i in range(40)]
    out = align_plain_lyrics_by_vad(lines, vprob, frame_ms=frame_ms, duration_ms=180_000, line_cls=LyricLine)
    assert len(out) == 40
    # Must span the song instead of cramming 40 lines into 10 seconds!
    assert out[0].time_ms >= 11000
    assert out[-1].time_ms >= 120_000


def test_music_settings_tab_has_live_logs_widget():
    app = _app()
    from music_player_controller import MusicPlayerController
    from music_sync_log import get_music_sync_logger
    from noira_music_widgets import MusicSettingsTabWidget

    ctrl = MusicPlayerController(store=None, ym_service=None)
    st = MusicSettingsTabWidget(ctrl)
    assert st.music_logs_edit is not None
    assert st.logs_copy_btn is not None
    assert st.logs_clear_btn is not None
    assert st.logs_open_btn is not None

    logger = get_music_sync_logger()
    logger.log("TEST", "Проверка живого лога NoiraMusic")
    app.processEvents()
    assert "Проверка живого лога NoiraMusic" in st.music_logs_edit.toPlainText()


def test_dp_alignment_handles_variable_tempo_and_adlibs():
    from lyrics_aligner import align_known_lyrics_dp

    lines = [
        "Медленно падает снег",       # slow (starts 10.0s, gap 6.0s)
        "В пустом окне горит свет",   # slow (starts 16.0s, gap 6.0s)
        "Быстро лечу по биту снова",  # double-time rap (starts 22.0s, gap 1.2s)
        "Деньги падают с неба",       # double-time rap (starts 23.2s, gap 1.2s)
        "После паузы новый припев",   # after 10s instrumental break (starts 34.4s)
    ]
    # Simulate Whisper word output with extra ad-lib ("yeah", "э") and one slightly garbled word ("мелано" -> "медленно")
    whisper_words = [
        ("yeah", 8000, 8400),
        ("медлено", 10000, 10700), ("падает", 11200, 12000), ("снег", 12500, 13400),
        ("в", 16000, 16200), ("пустом", 16200, 17000), ("окне", 17400, 18100), ("горит", 18500, 19200), ("свет", 19500, 20300),
        ("э", 21500, 21800),
        ("быстро", 22000, 22250), ("лечу", 22260, 22500), ("по", 22510, 22650), ("биту", 22660, 22900), ("снова", 22910, 23180),
        ("деньги", 23200, 23450), ("падают", 23460, 23750), ("неба", 23800, 24200),
        ("после", 34400, 34900), ("паузы", 35000, 35600), ("новый", 35700, 36200), ("припев", 36300, 37000),
    ]
    aligned, anchors, total = align_known_lyrics_dp(lines, whisper_words, line_cls=LyricLine)
    assert total == 5
    assert anchors == 5
    expected = [10000, 16000, 22000, 23200, 34400]
    for ln, exp in zip(aligned, expected):
        assert abs(ln.time_ms - exp) <= 250, f"{ln.text}: got {ln.time_ms}, expected {exp}"


def test_vocal_separator_mid_side_and_stereo_decode(tmp_path):
    import wave
    import vocal_separator as vs

    sr = 16000
    n = sr * 2
    t = np.arange(n, dtype=np.float32) / float(sr)
    # Center voice-band signal (1000 Hz) + wide hard-panned guitar/noise (Side: L=+s, R=-s at 2200 Hz)
    mid_tone = 0.35 * np.sin(2.0 * np.pi * 1000.0 * t)
    side_tone = 0.50 * np.sin(2.0 * np.pi * 2200.0 * t)
    sub_bass = 0.40 * np.sin(2.0 * np.pi * 55.0 * t)
    left = mid_tone + side_tone + sub_bass
    right = mid_tone - side_tone + sub_bass

    wav_path = tmp_path / "stereo_mix.wav"
    pcm = np.stack([left, right], axis=1)
    pcm16 = np.clip(pcm * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16.tobytes())

    stereo = vs.decode_audio_stereo_16k(wav_path, max_seconds=5.0)
    assert stereo is not None
    assert stereo.shape[0] == 2
    assert abs(stereo.shape[1] - n) <= 32

    vocal, raw_mix, method = vs.load_vocal_stem_for_alignment(wav_path, max_seconds=5.0)
    assert vocal is not None and raw_mix is not None
    assert vocal.shape == raw_mix.shape
    assert "mid-side-stft" in method

    # Verify sub-bass (55 Hz) is strongly attenuated relative to voice band (1000 Hz)
    spec_in = np.abs(np.fft.rfft(raw_mix))
    spec_out = np.abs(np.fft.rfft(vocal))
    freqs = np.fft.rfftfreq(vocal.shape[0], d=1.0 / sr)
    sub_ratio_in = float(np.max(spec_in[(freqs >= 45) & (freqs <= 65)])) / float(np.max(spec_in[(freqs >= 980) & (freqs <= 1020)]) + 1e-6)
    sub_ratio_out = float(np.max(spec_out[(freqs >= 45) & (freqs <= 65)])) / float(np.max(spec_out[(freqs >= 980) & (freqs <= 1020)]) + 1e-6)
    assert sub_ratio_out < sub_ratio_in * 0.25


def test_whisper_setting_persists_across_restarts(tmp_path):
    from lyrics_engine import LyricsEngine

    cfg_path = tmp_path / "lyrics_config.json"
    eng1 = LyricsEngine(cache_dir=tmp_path / "cache", config_path=cfg_path, enable_whisper=True)
    assert eng1.enable_whisper is True
    eng1.set_whisper_enabled(False)
    assert cfg_path.exists()

    eng2 = LyricsEngine(cache_dir=tmp_path / "cache", config_path=cfg_path, enable_whisper=True)
    assert eng2.enable_whisper is False
    eng2.set_whisper_enabled(True)

    eng3 = LyricsEngine(cache_dir=tmp_path / "cache", config_path=cfg_path, enable_whisper=False)
    assert eng3.enable_whisper is True
