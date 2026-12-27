"""
Assistant/lyrics_aligner.py — Универсальный движок синхронизации текста с переменным темпом.

Ключевые исправления:
- УБРАН `vad_filter=True` внутри `faster-whisper` (именно он вырезал 95% музыки за 0.49s и давал `якорей=0/60`!).
- Используется предварительно отделённый вокал (Mid-Side STFT / optional ONNX из `vocal_separator.py`).
- **Глобальное монотонное DP-выравнивание (`align_known_lyrics_dp`)** на уровне отдельных слов:
  - идеально переносит резкие смены темпа (медленный припев → быстрый рэп-куплет → пауза → припев);
  - устойчиво к пропущенным словам, эдлибам, сленгу и опечаткам (`ё→е`, фонетическая нормализация);
  - не меняет ни одной буквы оригинального текста!
- **Двухэтапное прогрессивное выравнивание** (`transcribe_vocal_words` по окнам `0..45s`, затем `45s..end`),
  чтобы караоке попадало в ритм уже через ~3–6 секунд на CPU, пока остаток трека считается в фоне.
"""

from __future__ import annotations

import logging
import re
import threading
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable, List, Optional, Sequence, Tuple

import numpy as np

logger = logging.getLogger("NoiraLimai.LyricsAligner")

_SR = 16000
_FRAME_SAMPLES = 512  # 32 ms @ 16 kHz
_FRAME_MS = (_FRAME_SAMPLES * 1000.0) / float(_SR)

_TOKEN_RE = re.compile(r"[a-zа-яё0-9]+", re.IGNORECASE)
_CYR_RE = re.compile(r"[а-яё]", re.IGNORECASE)

_VAD_LOCK = threading.Lock()
_VAD_MODEL: Any = None
_VAD_LOAD_FAILED = False


def _normalize_word(word: str) -> str:
    s = str(word or "").lower().replace("ё", "е")
    tokens = _TOKEN_RE.findall(s)
    return tokens[0] if tokens else ""


def _phonetic_norm(word: str) -> str:
    """Упрощённая фонетическая нормализация для устойчивого матчинга быстрого рэпа/пения."""
    w = _normalize_word(word)
    if not w:
        return ""
    # Русские редуцированные гласные и парные согласные
    w = w.replace("о", "а").replace("е", "и").replace("я", "а").replace("ю", "у").replace("ы", "и")
    w = w.replace("ь", "").replace("ъ", "")
    # Схлопываем двойные буквы ("лла" -> "ла")
    w = re.sub(r"(.)\1+", r"\1", w)
    return w


def _word_similarity(known_w: str, whisper_w: str) -> float:
    if not known_w or not whisper_w:
        return 0.0
    if known_w == whisper_w:
        return 1.0
    p1 = _phonetic_norm(known_w)
    p2 = _phonetic_norm(whisper_w)
    if p1 and p1 == p2:
        return 0.94
    r_raw = SequenceMatcher(None, known_w, whisper_w).ratio()
    r_ph = SequenceMatcher(None, p1, p2).ratio() if (p1 and p2) else r_raw
    sim = max(r_raw, r_ph * 0.96)
    # Небольшой бонус за общий корень (4+ символов, удобно для русских окончаний)
    if len(known_w) >= 4 and len(whisper_w) >= 4 and known_w[:4] == whisper_w[:4]:
        sim = max(sim, 0.80)
    return sim


def _tokenize_line(text: str) -> List[str]:
    s = str(text or "").lower().replace("ё", "е")
    return [t for t in _TOKEN_RE.findall(s) if len(t) >= 2 or t.isdigit()]


def detect_cyrillic_language(lines: Sequence[str]) -> Optional[str]:
    sample = " ".join(lines[:16])
    if not sample:
        return None
    alpha = sum(1 for ch in sample if ch.isalpha())
    if alpha < 8:
        return None
    cyr = len(_CYR_RE.findall(sample))
    if cyr / float(alpha) >= 0.25:
        return "ru"
    return None


def _get_silero_vad_model() -> Any:
    global _VAD_MODEL, _VAD_LOAD_FAILED
    with _VAD_LOCK:
        if _VAD_MODEL is not None:
            return _VAD_MODEL
        if _VAD_LOAD_FAILED:
            return None
        try:
            from silero_vad import load_silero_vad
            _VAD_MODEL = load_silero_vad(onnx=True)
            return _VAD_MODEL
        except Exception as exc:
            logger.debug(f"Silero VAD load failed: {exc}")
            _VAD_LOAD_FAILED = True
            return None


def decode_audio_mono_16k(
    audio_path: str | Path,
    *,
    max_seconds: float = 360.0,
) -> Optional[np.ndarray]:
    """Декодирует локальный аудиофайл в float32 16 кГц mono с помощью PyAV (`av`)."""
    from vocal_separator import decode_audio_stereo_16k
    st = decode_audio_stereo_16k(audio_path, max_seconds=max_seconds)
    if st is None:
        return None
    mono = np.mean(st, axis=0).astype(np.float32) if st.shape[0] >= 2 else st[0].astype(np.float32)
    peak = float(np.max(np.abs(mono))) if mono.size else 0.0
    if peak > 1e-4:
        mono = (mono / peak) * 0.92
    return mono


def _bandpass_vocal(samples: np.ndarray, sr: int = _SR) -> np.ndarray:
    if samples.size < 64:
        return samples
    try:
        from scipy.signal import butter, sosfiltfilt
        sos = butter(4, [280.0, 3600.0], btype="bandpass", fs=sr, output="sos")
        return sosfiltfilt(sos, samples.astype(np.float64)).astype(np.float32)
    except Exception:
        return samples


def compute_vocal_activity_curve(
    samples_16k: np.ndarray,
    *,
    sr: int = _SR,
    frame_samples: int = _FRAME_SAMPLES,
) -> Tuple[np.ndarray, float]:
    """Вычисляет кривую вокальной активности `V(t) ∈ [0, 1]` с шагом 32мс."""
    frame_ms = (frame_samples * 1000.0) / float(sr)
    n_frames = max(1, samples_16k.shape[0] // frame_samples)
    vocal_sig = _bandpass_vocal(samples_16k, sr=sr)

    trimmed = vocal_sig[: n_frames * frame_samples].reshape(n_frames, frame_samples)
    rms = np.sqrt(np.mean(trimmed * trimmed, axis=1) + 1e-12)
    p95 = float(np.percentile(rms, 95)) if rms.size else 1.0
    rms_norm = np.clip(rms / max(1e-5, p95), 0.0, 1.0).astype(np.float32)

    vad = _get_silero_vad_model()
    if vad is None:
        return rms_norm, frame_ms

    try:
        import torch
        probs = np.zeros(n_frames, dtype=np.float32)
        with _VAD_LOCK:
            if hasattr(vad, "reset_states"):
                vad.reset_states()
            blend = (0.65 * vocal_sig + 0.35 * samples_16k).astype(np.float32)
            for i in range(n_frames):
                seg = blend[i * frame_samples : (i + 1) * frame_samples]
                tensor = torch.from_numpy(seg)
                val = vad(tensor, sr)
                probs[i] = float(val.item() if hasattr(val, "item") else val)
        if float(np.mean(probs)) < 0.12:
            return (0.45 * probs + 0.55 * rms_norm).astype(np.float32), frame_ms
        return probs, frame_ms
    except Exception as exc:
        logger.debug(f"Silero VAD inference failed: {exc}")
        return rms_norm, frame_ms


def extract_vocal_segments(
    vocal_prob: np.ndarray,
    frame_ms: float = _FRAME_MS,
    *,
    threshold: float = 0.34,
    min_speech_ms: float = 200.0,
    merge_gap_ms: float = 520.0,
) -> List[Tuple[int, int]]:
    if vocal_prob.size == 0:
        return []
    p85 = float(np.percentile(vocal_prob, 85))
    thr = min(threshold, max(0.16, p85 * 0.50))
    active = vocal_prob >= thr

    raw: List[Tuple[int, int]] = []
    start_idx: Optional[int] = None
    for i, flag in enumerate(active):
        if flag and start_idx is None:
            start_idx = i
        elif not flag and start_idx is not None:
            s_ms = int(round(start_idx * frame_ms))
            e_ms = int(round(i * frame_ms))
            if e_ms - s_ms >= min_speech_ms:
                raw.append((s_ms, e_ms))
            start_idx = None
    if start_idx is not None:
        s_ms = int(round(start_idx * frame_ms))
        e_ms = int(round(vocal_prob.size * frame_ms))
        if e_ms - s_ms >= min_speech_ms:
            raw.append((s_ms, e_ms))

    if not raw:
        return []
    merged: List[Tuple[int, int]] = [raw[0]]
    for s_ms, e_ms in raw[1:]:
        ps, pe = merged[-1]
        if s_ms - pe <= merge_gap_ms:
            merged[-1] = (ps, e_ms)
        else:
            merged.append((s_ms, e_ms))
    return merged


def _build_lrc_curve(
    lines: Sequence[Any],
    n_frames: int,
    frame_ms: float,
    *,
    scale: float = 1.0,
) -> np.ndarray:
    curve = np.zeros(n_frames, dtype=np.float32)
    count = len(lines)
    if count == 0 or n_frames <= 0:
        return curve
    for i, ln in enumerate(lines):
        t0 = float(getattr(ln, "time_ms", 0)) * scale
        if i + 1 < count:
            t1 = min(t0 + 4200.0, float(getattr(lines[i + 1], "time_ms", t0 + 2500.0)) * scale)
        else:
            t1 = t0 + 3000.0
        end_t = max(t0 + 300.0, t0 + (t1 - t0) * 0.80)
        f0 = max(0, min(n_frames - 1, int(round(t0 / frame_ms))))
        f1 = max(f0 + 1, min(n_frames, int(round(end_t / frame_ms))))
        curve[f0:f1] = 1.0
    k = np.array([0.08, 0.16, 0.24, 0.24, 0.16, 0.08], dtype=np.float32)
    k /= float(np.sum(k))
    return np.convolve(curve, k, mode="same").astype(np.float32)


def align_lrc_by_vad_xcorr(
    lines: Sequence[Any],
    vocal_prob: np.ndarray,
    frame_ms: float = _FRAME_MS,
    *,
    audio_duration_ms: int = 0,
    lrc_duration_ms: int = 0,
    max_shift_ms: int = 15000,
) -> Tuple[List[Any], int, float, float]:
    """FFT кросс-корреляция существующего .lrc с реальным вокалом."""
    if not lines or vocal_prob.size < 16:
        return list(lines), 0, 1.0, 0.0

    from scipy.signal import correlate

    n = int(vocal_prob.size)
    v = vocal_prob.astype(np.float32)
    v_centered = v - float(np.mean(v))
    v_norm = float(np.linalg.norm(v_centered)) + 1e-8

    scales = [1.0]
    if audio_duration_ms > 5000 and lrc_duration_ms > 5000 and abs(audio_duration_ms - lrc_duration_ms) > 1500:
        ratio = float(audio_duration_ms) / float(lrc_duration_ms)
        if 0.72 <= ratio <= 1.38:
            scales.append(ratio)

    max_lag = min(n // 2, int(round(max_shift_ms / frame_ms)))
    center = n - 1
    best_score = -1.0
    best_lag = 0
    best_scale = 1.0

    for sc in scales:
        l_curve = _build_lrc_curve(lines, n, frame_ms, scale=sc)
        l_centered = l_curve - float(np.mean(l_curve))
        l_norm = float(np.linalg.norm(l_centered))
        if l_norm < 1e-5:
            continue
        corr = correlate(v_centered, l_centered, mode="full", method="fft")
        lo = max(0, center - max_lag)
        hi = min(corr.size - 1, center + max_lag)
        window = corr[lo : hi + 1] / (v_norm * l_norm)
        lags = np.arange(lo - center, hi - center + 1, dtype=np.float32)
        prior = 1.0 - 0.03 * np.abs(lags) / max(1.0, float(max_lag))
        idx = int(np.argmax(window * prior))
        score = float(window[idx])
        lag = int(lags[idx])
        if score > best_score:
            best_score = score
            best_lag = lag
            best_scale = sc

    shift_ms = int(round(best_lag * frame_ms))
    if abs(shift_ms) < 120 and abs(best_scale - 1.0) < 0.01:
        shift_ms = 0

    cls = type(lines[0])
    out: List[Any] = []
    for ln in lines:
        new_ts = max(0, int(round(float(getattr(ln, "time_ms", 0)) * best_scale + shift_ms)))
        out.append(cls(time_ms=new_ts, text=getattr(ln, "text", "")))
    return out, shift_ms, best_scale, max(0.0, min(1.0, best_score))


def _snap_to_vocal_onset(
    target_ms: int,
    vocal_prob: Optional[np.ndarray],
    frame_ms: float,
    *,
    window_ms: int = 550,
) -> int:
    if vocal_prob is None or vocal_prob.size < 4:
        return max(0, int(target_ms))
    n = int(vocal_prob.size)
    c = int(round(target_ms / frame_ms))
    w = max(2, int(round(window_ms / frame_ms)))
    lo = max(1, c - w)
    hi = min(n - 1, c + w)
    if lo >= hi:
        return max(0, int(target_ms))
    diffs = vocal_prob[lo:hi] - vocal_prob[lo - 1 : hi - 1]
    best_rel = int(np.argmax(diffs))
    if float(diffs[best_rel]) >= 0.16:
        return max(0, int(round((lo + best_rel) * frame_ms)))
    return max(0, int(target_ms))


def align_plain_lyrics_by_vad(
    plain_lines: Sequence[str],
    vocal_prob: np.ndarray,
    frame_ms: float = _FRAME_MS,
    *,
    duration_ms: int = 0,
    line_cls: Any = None,
) -> List[Any]:
    clean = [str(ln).strip() for ln in plain_lines if str(ln).strip()]
    if not clean:
        return []
    segs = extract_vocal_segments(vocal_prob, frame_ms=frame_ms)
    total_audio_ms = int(round(vocal_prob.size * frame_ms)) if vocal_prob.size else int(duration_ms or 180000)
    if not segs:
        start_ms = min(6000, int(total_audio_ms * 0.06))
        end_ms = max(start_ms + 8000, total_audio_ms - min(5000, int(total_audio_ms * 0.05)))
        segs = [(start_ms, end_ms)]

    first_voc = segs[0][0]
    last_voc = max(first_voc + 10000, segs[-1][1], int(total_audio_ms * 0.90))
    span_ms = max(1000, last_voc - first_voc)
    raw_total_vocal = sum(max(1, e - s) for s, e in segs)
    coverage = float(raw_total_vocal) / float(max(1, total_audio_ms))

    if raw_total_vocal < int(span_ms * 0.45):
        segs = [(first_voc, last_voc)]
        try:
            from music_sync_log import log_music_sync
            log_music_sync(
                "VAD",
                f"Низкое покрытие вокала ({coverage * 100:.0f}%) — распределение по {first_voc / 1000:.1f}s..{last_voc / 1000:.1f}s",
            )
        except Exception:
            pass

    cum_ms: List[Tuple[int, int, int]] = []
    total_vocal = 0
    for s_ms, e_ms in segs:
        slen = max(1, e_ms - s_ms)
        cum_ms.append((total_vocal, s_ms, slen))
        total_vocal += slen

    def _vocal_to_real_ms(v_pos: float) -> int:
        vp = max(0.0, min(float(total_vocal - 1), v_pos))
        for c_start, s_ms, slen in cum_ms:
            if vp <= c_start + slen:
                return int(round(s_ms + (vp - c_start)))
        return segs[-1][1]

    weights = [max(4.0, float(len(re.sub(r"\s+", "", ln)))) for ln in clean]
    w_sum = sum(weights) or 1.0
    cursor = 0.0
    out: List[Any] = []
    for ln, w in zip(clean, weights):
        real_ms = _vocal_to_real_ms(cursor)
        if out and real_ms <= getattr(out[-1], "time_ms", -1):
            real_ms = getattr(out[-1], "time_ms", 0) + 400
        out.append(line_cls(time_ms=max(0, real_ms), text=ln) if line_cls else (max(0, real_ms), ln))
        cursor += (w / w_sum) * total_vocal
    return out


# ---------------------------------------------------------------------------
# Whisper transcription WITHOUT vad_filter (fixes 0.49s -> 0/60 anchors bug!)
# ---------------------------------------------------------------------------

def transcribe_vocal_words(
    samples_16k: np.ndarray,
    whisper_model: Any,
    *,
    offset_ms: int = 0,
    language: Optional[str] = None,
    initial_prompt: Optional[str] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> List[Tuple[str, int, int]]:
    """
    Распознаёт слова и их точные таймкоды БЕЗ `vad_filter=True`!
    Возвращает `[(norm_word, start_ms, end_ms), ...]`.
    """
    if whisper_model is None or samples_16k is None or samples_16k.size < 4000:
        return []
    try:
        segments, _info = whisper_model.transcribe(
            samples_16k,
            language=language,
            word_timestamps=True,
            vad_filter=False,                 # КРИТИЧНО: встроенный Silero VAD вырезает пение под бит!
            beam_size=1,
            temperature=0.0,
            condition_on_previous_text=False, # Предотвращает зацикливания и галлюцинации
            no_speech_threshold=0.92,
            log_prob_threshold=-1.8,
            compression_ratio_threshold=2.8,
            initial_prompt=(initial_prompt[:160] if initial_prompt else None),
        )
    except TypeError:
        # Совместимость с простыми mock-объектами в unit-тестах
        segments, _info = whisper_model.transcribe(samples_16k, word_timestamps=True)
    except Exception as exc:
        logger.debug(f"Whisper transcribe failed: {exc}")
        return []

    out: List[Tuple[str, int, int]] = []
    for seg in segments:
        if cancel_check and cancel_check():
            return []
        words = list(getattr(seg, "words", None) or [])
        if words:
            for w in words:
                nt = _normalize_word(getattr(w, "word", ""))
                if not nt:
                    continue
                s_ms = max(0, int(round(float(getattr(w, "start", 0.0)) * 1000.0)) + offset_ms)
                e_ms = max(s_ms + 70, int(round(float(getattr(w, "end", 0.0)) * 1000.0)) + offset_ms)
                out.append((nt, s_ms, e_ms))
        else:
            txt = str(getattr(seg, "text", "") or "").strip()
            toks = _tokenize_line(txt)
            if toks:
                s0 = max(0, int(round(float(getattr(seg, "start", 0.0)) * 1000.0)) + offset_ms)
                e0 = max(s0 + 180, int(round(float(getattr(seg, "end", 0.0)) * 1000.0)) + offset_ms)
                step = (e0 - s0) / float(len(toks))
                for idx_t, tk in enumerate(toks):
                    out.append((tk, int(round(s0 + idx_t * step)), int(round(s0 + (idx_t + 1) * step))))
    return out


# ---------------------------------------------------------------------------
# Global Monotonic DP / Needleman-Wunsch Alignment (handles ANY variable tempo!)
# ---------------------------------------------------------------------------

def align_known_lyrics_dp(
    known_lines: Sequence[str],
    whisper_words: Sequence[Tuple[str, int, int]],
    *,
    vocal_prob: Optional[np.ndarray] = None,
    frame_ms: float = _FRAME_MS,
    total_audio_ms: int = 0,
    line_cls: Any = None,
    partial_only: bool = False,
) -> Tuple[List[Any], int, int]:
    """
    Глобальное монотонное динамическое программирование (Needleman-Wunsch style)
    между ВСЕМИ словами известного текста и ВСЕМИ словами, услышанными Whisper.

    Отлично переносит переменный темп (медленный припев → быстрый рэп-куплет → пауза → припев),
    пропуски слов и фоновые эдлибы, не меняя ни одной буквы оригинального текста.
    Возвращает `(aligned_lines, matched_lines_count, total_lines)`.
    """
    clean_lines = [str(ln).strip() for ln in known_lines if str(ln).strip()]
    if not clean_lines or not whisper_words:
        return [], 0, len(clean_lines)

    # Разворачиваем строки в плоскую последовательность слов (line_idx, word_pos_in_line, norm_word)
    lyric_words: List[Tuple[int, int, str]] = []
    for li, ln in enumerate(clean_lines):
        toks = _tokenize_line(ln)
        for wi, tk in enumerate(toks):
            lyric_words.append((li, wi, tk))

    m = len(lyric_words)
    n = len(whisper_words)
    if m == 0 or n == 0:
        return [], 0, len(clean_lines)

    # При Stage 1 (partial_only=True, только первые ~45с) обрезаем слова текста до ~1.6× от найденных слов Whisper
    eff_m = min(m, max(12, int(n * 1.9))) if partial_only else m
    if partial_only and eff_m < m:
        last_li = lyric_words[eff_m - 1][0]
        clean_lines_eval = clean_lines[: last_li + 1]
    else:
        clean_lines_eval = clean_lines

    # Выделяем матрицу DP: match_score=+sim*3.0 (при sim>=0.58), gap_L=-0.55, gap_W=-0.35
    GAP_L = -0.55
    GAP_W = -0.35
    MIN_SIM = 0.56

    dp = np.full((eff_m + 1, n + 1), -1e9, dtype=np.float32)
    bt = np.zeros((eff_m + 1, n + 1), dtype=np.uint8)  # 1=diag, 2=up(skip L), 3=left(skip W)
    dp[0, 0] = 0.0
    for i in range(1, eff_m + 1):
        dp[i, 0] = dp[i - 1, 0] + GAP_L
        bt[i, 0] = 2
    for j in range(1, n + 1):
        dp[0, j] = dp[0, j - 1] + GAP_W
        bt[0, j] = 3

    for i in range(1, eff_m + 1):
        lw = lyric_words[i - 1][2]
        row_prev = dp[i - 1]
        row_cur = dp[i]
        bt_cur = bt[i]
        for j in range(1, n + 1):
            ww = whisper_words[j - 1][0]
            sim = _word_similarity(lw, ww)
            diag_bonus = (sim * 3.2) if sim >= MIN_SIM else (sim * 0.4 - 0.9)
            v_diag = row_prev[j - 1] + diag_bonus
            v_up = row_prev[j] + GAP_L
            v_left = row_cur[j - 1] + GAP_W
            if v_diag >= v_up and v_diag >= v_left:
                row_cur[j] = v_diag
                bt_cur[j] = 1
            elif v_up >= v_left:
                row_cur[j] = v_up
                bt_cur[j] = 2
            else:
                row_cur[j] = v_left
                bt_cur[j] = 3

    # Обратный проход: собираем уверенно совпавшие слова для каждой строки
    line_matches: dict[int, List[Tuple[int, int, int]]] = {}  # line_idx -> [(word_pos, start_ms, end_ms)]
    i, j = eff_m, n
    if partial_only:
        # Для частичного окна позволяем остановиться на лучшем конце по i
        best_i = int(np.argmax(dp[:, n]))
        i = max(1, best_i)

    while i > 0 and j > 0:
        move = int(bt[i, j])
        if move == 1:
            li, wi, lw = lyric_words[i - 1]
            ww, s_ms, e_ms = whisper_words[j - 1]
            if _word_similarity(lw, ww) >= MIN_SIM:
                line_matches.setdefault(li, []).append((wi, s_ms, e_ms))
            i -= 1
            j -= 1
        elif move == 2:
            i -= 1
        else:
            j -= 1

    # Преобразуем совпадения в точные якоря (line_idx -> start_ms)
    anchors: List[Tuple[int, int]] = []
    for li in sorted(line_matches.keys()):
        ms_list = sorted(line_matches[li], key=lambda x: x[0])
        first_wi, first_s, first_e = ms_list[0]
        # Если слово 0 пропущено — чуть откатываемся назад на ~220 мс * номер первого совпавшего слова
        est_start = max(0, first_s - first_wi * 220)
        if anchors and est_start <= anchors[-1][1]:
            est_start = anchors[-1][1] + 200
        anchors.append((li, est_start))

    if not anchors:
        return [], 0, len(clean_lines)

    # Интерполируем ТОЛЬКО несопоставленные строки между соседними DP-якорями (с весом по длине строк!)
    anchor_map = dict(anchors)
    target_lines = clean_lines_eval if partial_only else clean_lines
    char_weights = [max(4.0, float(len(re.sub(r"\s+", "", ln)))) for ln in target_lines]

    segs = extract_vocal_segments(vocal_prob, frame_ms=frame_ms) if vocal_prob is not None else []
    first_voc_ms = segs[0][0] if segs else min(4000, anchors[0][1])
    last_audio_ms = total_audio_ms or (whisper_words[-1][2] + 2000)
    last_voc_ms = segs[-1][1] if segs else max(last_audio_ms - 2000, anchors[-1][1] + 2500)

    resolved_ts: List[int] = [0] * len(target_lines)
    for li in range(len(target_lines)):
        if li in anchor_map:
            resolved_ts[li] = anchor_map[li]
            continue
        prev_a = next(((idx_a, t) for idx_a, t in reversed(anchors) if idx_a < li), None)
        next_a = next(((idx_a, t) for idx_a, t in anchors if idx_a > li), None)
        if prev_a is not None and next_a is not None:
            pi, pt = prev_a
            ni, nt = next_a
            w_total = sum(char_weights[pi:ni]) or 1.0
            w_part = sum(char_weights[pi:li])
            est = int(round(pt + (nt - pt) * (w_part / w_total)))
            est = _snap_to_vocal_onset(est, vocal_prob, frame_ms, window_ms=420)
        elif next_a is not None:
            ni, nt = next_a
            start = min(first_voc_ms, max(0, nt - ni * 2200))
            w_total = sum(char_weights[:ni]) or 1.0
            w_part = sum(char_weights[:li])
            est = int(round(start + (nt - start) * (w_part / w_total)))
            est = _snap_to_vocal_onset(est, vocal_prob, frame_ms, window_ms=420)
        else:
            pi, pt = prev_a  # type: ignore[misc]
            w_total = sum(char_weights[pi:]) or 1.0
            w_part = sum(char_weights[pi:li])
            end_t = max(pt + 2200 * (len(target_lines) - pi), last_voc_ms)
            est = int(round(pt + (end_t - pt) * (w_part / w_total)))
        resolved_ts[li] = max(0, est)

    for idx_k in range(1, len(resolved_ts)):
        if resolved_ts[idx_k] <= resolved_ts[idx_k - 1]:
            resolved_ts[idx_k] = resolved_ts[idx_k - 1] + 220

    out = [
        line_cls(time_ms=ts, text=txt) if line_cls else (ts, txt)
        for ts, txt in zip(resolved_ts, target_lines)
    ]
    return out, len(anchors), len(clean_lines)


def align_known_lyrics_with_whisper(
    known_lines: Sequence[str],
    samples_16k: np.ndarray,
    *,
    vocal_prob: Optional[np.ndarray] = None,
    frame_ms: float = _FRAME_MS,
    whisper_model: Any = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    line_cls: Any = None,
) -> Tuple[List[Any], int, int]:
    """Полное выравнивание одним вызовом (обёртка над `transcribe_vocal_words` + `align_known_lyrics_dp`)."""
    clean_lines = [str(ln).strip() for ln in known_lines if str(ln).strip()]
    if not clean_lines or whisper_model is None or samples_16k is None or samples_16k.size < 4000:
        return [], 0, len(clean_lines)
    lang = detect_cyrillic_language(clean_lines)
    prompt = " ".join(clean_lines[:4])
    words = transcribe_vocal_words(
        samples_16k,
        whisper_model,
        offset_ms=0,
        language=lang,
        initial_prompt=prompt,
        cancel_check=cancel_check,
    )
    if not words or (cancel_check and cancel_check()):
        return [], 0, len(clean_lines)
    total_ms = int(round(samples_16k.shape[0] * 1000.0 / float(_SR)))
    return align_known_lyrics_dp(
        clean_lines,
        words,
        vocal_prob=vocal_prob,
        frame_ms=frame_ms,
        total_audio_ms=total_ms,
        line_cls=line_cls,
        partial_only=False,
    )
