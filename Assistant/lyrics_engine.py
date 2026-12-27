"""
lyrics_engine.py — Каскадный движок синхронизированных текстов песен (.lrc) для NoiraMusic.

Каскад источников для любого трека:
1. Локальный дисковый кэш `.lrc`.
2. Яндекс.Музыка (LRC с таймкодами, либо обычный текст с автосинхронизацией).
3. Веб-поиск LRC (`lrclib.net`) и очищенный текст с популярных текстовых площадок.
4. Локальная нейросетевая транскрибация через `faster-whisper` (`small`/`base`,
   `word_timestamps=True`) по локальному файлу, аудиопотоку или WASAPI Loopback.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import queue
import re
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote_plus

from PySide6.QtCore import QObject, QThread, QTimer, Signal

try:
    import requests
except Exception:  # pragma: no cover - optional in bare envs
    requests = None  # type: ignore[assignment]

try:
    from bs4 import BeautifulSoup
except Exception:  # pragma: no cover - optional
    BeautifulSoup = None  # type: ignore[assignment]

logger = logging.getLogger("NoiraLimai.LyricsEngine")

_LRC_LINE_TS_RE = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")
_LRC_OFFSET_RE = re.compile(r"^\[offset:\s*([+-]?\d+)\s*\]$", re.IGNORECASE)
_LRC_META_RE = re.compile(r"^\[(?:ar|ti|al|by|au|length|offset|re|ve):.*\]$", re.IGNORECASE)
_NOISE_BRACKETS_RE = re.compile(
    r"\s*[\(\[](?:feat\.?|ft\.?|featuring|with|prod\.?|official|video|audio|"
    r"lyrics|visualizer|explicit|clean|radio\s*edit|remaster(?:ed)?|deluxe|"
    r"bonus\s*track|sped\s*up|slowed|reverb|live|acoustic|remix)[^\)\]]*[\)\]]",
    re.IGNORECASE,
)
_FEAT_TAIL_RE = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.*$", re.IGNORECASE)
_WS_RE = re.compile(r"\s+")

_HTTP_HEADERS = {
    "User-Agent": "NoiraLimai/5.0 (NoiraMusic Desktop Player)",
    "Accept": "application/json,text/html;q=0.9,*/*;q=0.8",
}


@dataclass(frozen=True)
class LyricLine:
    """Одна строка синхронизированного текста песни с таймкодом."""

    time_ms: int
    text: str


def clean_artist_title(artist: str, title: str) -> Tuple[str, str]:
    """Очищает имя исполнителя и название трека от шумовых тегов для точного поиска."""
    raw_artist = str(artist or "").strip()
    raw_title = str(title or "").strip()

    if not raw_artist:
        for sep in (" — ", " - ", " – "):
            if sep in raw_title:
                left, right = raw_title.split(sep, 1)
                if left.strip() and right.strip():
                    raw_artist = left.strip()
                    raw_title = right.strip()
                    break

    def _strip(text: str) -> str:
        cleaned = _NOISE_BRACKETS_RE.sub("", text)
        cleaned = _FEAT_TAIL_RE.sub("", cleaned)
        cleaned = _WS_RE.sub(" ", cleaned).strip(" -–—\t\r\n")
        return cleaned

    clean_a = _strip(raw_artist)
    if "," in clean_a:
        clean_a = clean_a.split(",", 1)[0].strip()
    clean_t = _strip(raw_title)
    return clean_a or raw_artist, clean_t or raw_title


def has_lrc_timestamps(raw_text: str) -> bool:
    """Проверяет, содержит ли текст хотя бы один валидный LRC-таймкод."""
    return bool(_LRC_LINE_TS_RE.search(str(raw_text or "")))


def parse_lrc(lrc_text: str) -> List[LyricLine]:
    """Парсит `.lrc` текст в отсортированный список `LyricLine`."""
    raw = str(lrc_text or "")
    if not raw.strip():
        return []

    offset_ms = 0
    lines: List[LyricLine] = []
    for raw_line in raw.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        off_m = _LRC_OFFSET_RE.match(stripped)
        if off_m:
            try:
                offset_ms = int(off_m.group(1))
            except Exception:
                pass
            continue
        if _LRC_META_RE.match(stripped):
            continue

        matches = list(_LRC_LINE_TS_RE.finditer(stripped))
        if not matches:
            continue
        lyric = _LRC_LINE_TS_RE.sub("", stripped).strip()
        if not lyric:
            continue
        for m in matches:
            mins = int(m.group(1))
            secs = int(m.group(2))
            frac = m.group(3) or "0"
            if len(frac) == 1:
                ms_part = int(frac) * 100
            elif len(frac) == 2:
                ms_part = int(frac) * 10
            else:
                ms_part = int(frac[:3])
            ts = max(0, (mins * 60 + secs) * 1000 + ms_part - offset_ms)
            lines.append(LyricLine(time_ms=ts, text=lyric))

    lines.sort(key=lambda item: item.time_ms)
    return lines


def format_lrc(
    lines: List[LyricLine],
    artist: str = "",
    title: str = "",
    source_label: str = "",
    duration_ms: int = 0,
    align_tag: str = "",
) -> str:
    """Сериализует список `LyricLine` в стандартный `.lrc` формат с метаданными длины и выравнивания."""
    out: List[str] = []
    if artist:
        out.append(f"[ar:{artist}]")
    if title:
        out.append(f"[ti:{title}]")
    if source_label:
        out.append(f"[by:{source_label}]")
    if duration_ms > 0:
        mins = int(duration_ms) // 60000
        secs = (int(duration_ms) % 60000) / 1000.0
        out.append(f"[length:{mins:02d}:{secs:05.2f}]")
    if align_tag:
        out.append(f"[re:{align_tag}]")
    for ln in lines:
        total_ms = max(0, int(ln.time_ms))
        mins = total_ms // 60000
        secs = (total_ms % 60000) // 1000
        cs = (total_ms % 1000) // 10
        out.append(f"[{mins:02d}:{secs:02d}.{cs:02d}] {ln.text}")
    return "\n".join(out)


def _score_lrc_candidate(
    cand_artist: str,
    cand_title: str,
    cand_dur_ms: int,
    target_artist: str,
    target_title: str,
    target_dur_ms: int,
) -> float:
    """Оценка качества LRC-кандидата: имя, название, штрафы за mismatch версий и разницу длительности."""
    from difflib import SequenceMatcher

    ta = str(target_artist or "").lower().strip()
    tt = str(target_title or "").lower().strip()
    ca = str(cand_artist or "").lower().strip()
    ct = str(cand_title or "").lower().strip()

    t_sim = SequenceMatcher(None, tt, ct).ratio() if (tt and ct) else 0.5
    a_sim = SequenceMatcher(None, ta, ca).ratio() if (ta and ca) else 0.6
    score = 0.55 * t_sim + 0.45 * a_sim

    # Штраф за несовпадение версий (slowed/sped up/remix/live/acoustic/instrumental)
    version_tags = ("slowed", "sped up", "speed up", "nightcore", "remix", "live", "acoustic", "instrumental", "karaoke", "cover")
    for tag in version_tags:
        in_t = tag in tt or tag in ta
        in_c = tag in ct or tag in ca
        if in_t != in_c:
            score -= 0.35

    if target_dur_ms > 5000 and cand_dur_ms > 5000:
        diff_s = abs(cand_dur_ms - target_dur_ms) / 1000.0
        if diff_s <= 1.5:
            score += 0.40
        elif diff_s <= 3.0:
            score += 0.18
        elif diff_s <= 6.0:
            score -= 0.25
        else:
            score -= 0.65
    return score


def _split_plain_lyric_lines(plain_text: str) -> List[str]:
    clean_lines = [
        _LRC_LINE_TS_RE.sub("", ln).strip()
        for ln in str(plain_text or "").splitlines()
    ]
    return [ln for ln in clean_lines if ln and not _LRC_META_RE.match(ln)]


def distribute_plain_lyrics(plain_text: str, duration_ms: int = 180000) -> List[LyricLine]:
    """Равномерно распределяет строки обычного текста по длительности трека."""
    clean_lines = [
        _LRC_LINE_TS_RE.sub("", ln).strip()
        for ln in str(plain_text or "").splitlines()
    ]
    non_empty = [ln for ln in clean_lines if ln and not _LRC_META_RE.match(ln)]
    if not non_empty:
        return []

    dur = max(20000, int(duration_ms or 180000))
    start_ms = min(3000, int(dur * 0.04))
    end_ms = max(start_ms + 8000, dur - min(5000, int(dur * 0.05)))
    span = max(1000, end_ms - start_ms)
    count = len(non_empty)

    result: List[LyricLine] = []
    for idx, text in enumerate(non_empty):
        ts = start_ms + int((span * idx) / max(1, count))
        result.append(LyricLine(time_ms=ts, text=text))
    return result


def find_active_line_index(lines: List[LyricLine], position_ms: int) -> int:
    """Бинарный поиск индекса текущей поющейся строки по позиции трека (мс)."""
    if not lines:
        return -1
    pos = max(0, int(position_ms))
    if pos < lines[0].time_ms:
        return -1
    lo, hi = 0, len(lines) - 1
    ans = 0
    while lo <= hi:
        mid = (lo + hi) // 2
        if lines[mid].time_ms <= pos:
            ans = mid
            lo = mid + 1
        else:
            hi = mid - 1
    return ans


def _default_cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / "NoiraLimai" / "lyrics_cache"
    return Path.home() / ".noiralimai" / "lyrics_cache"


DEFAULT_LYRICS_CFG_PATH = Path(__file__).resolve().parent.parent / "data" / "lyrics_config.json"


def _effective_lyrics_cfg_path(config_path: Optional[Path] = None) -> Path:
    if config_path is not None:
        return Path(config_path)
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return Path(tempfile.gettempdir()) / "noira_pytest_lyrics_config.json"
    return DEFAULT_LYRICS_CFG_PATH


def load_lyrics_config(config_path: Optional[Path] = None) -> Dict[str, Any]:
    path = _effective_lyrics_cfg_path(config_path)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_lyrics_config(data: Dict[str, Any], config_path: Optional[Path] = None) -> None:
    path = _effective_lyrics_cfg_path(config_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except Exception as exc:
        logger.debug(f"Lyrics config save error: {exc}")


class _LyricsLookupWorker(QThread):
    """Фоновый поток каскадного поиска / Whisper-транскрибации текста песни."""

    ready = Signal(int, str, list, str, str)
    static_ready = Signal(int, str, list, str)
    status = Signal(int, str, str)
    failed = Signal(int, str, str)

    def __init__(
        self,
        token: int,
        track_key: str,
        track_id: str,
        artist: str,
        title: str,
        duration_ms: int,
        source_type: str,
        audio_source: str,
        cache_path: Path,
        ym_service: Any,
        enable_web: bool,
        enable_whisper: bool,
        force_whisper: bool,
        whisper_model_provider: Callable[[], Any],
        result_queue: Optional[queue.SimpleQueue] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.token = int(token)
        self.track_key = track_key
        self.track_id = track_id
        self.artist = artist
        self.title = title
        self.duration_ms = int(duration_ms or 0)
        self.source_type = source_type
        self.audio_source = audio_source
        self.cache_path = cache_path
        self.ym_service = ym_service
        self.enable_web = bool(enable_web)
        self.enable_whisper = bool(enable_whisper)
        self.force_whisper = bool(force_whisper)
        self._whisper_model_provider = whisper_model_provider
        self._result_queue = result_queue
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def _cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def _emit_status(self, msg: str) -> None:
        if not self._cancelled():
            if self._result_queue is not None:
                self._result_queue.put(("status", self.token, self.track_key, msg))
                return
            try:
                self.status.emit(self.token, self.track_key, msg)
            except RuntimeError:
                pass

    def _emit_static_ready(self, lines: List[LyricLine], status_label: str) -> None:
        if self._result_queue is not None:
            self._result_queue.put(("static_ready", self.token, self.track_key, lines, status_label))
            return
        try:
            self.static_ready.emit(self.token, self.track_key, lines, status_label)
        except RuntimeError:
            pass

    def _emit_ready(self, lines: List[LyricLine], source_label: str, raw_lrc: str) -> None:
        if self._result_queue is not None:
            self._result_queue.put(("ready", self.token, self.track_key, lines, source_label, raw_lrc))
            return
        try:
            self.ready.emit(self.token, self.track_key, lines, source_label, raw_lrc)
        except RuntimeError:
            pass

    def _emit_failed(self, reason: str) -> None:
        if self._result_queue is not None:
            self._result_queue.put(("failed", self.token, self.track_key, reason))
            return
        try:
            self.failed.emit(self.token, self.track_key, reason)
        except RuntimeError:
            pass

    def _save_cache(self, lines: List[LyricLine], source_label: str, *, align_tag: str = "noira-align-v2") -> str:
        lrc_str = format_lrc(
            lines,
            self.artist,
            self.title,
            source_label=source_label,
            duration_ms=self.duration_ms,
            align_tag=align_tag,
        )
        # Не сохраняем временный/невыровненный Авто-синк как финальный кэш навсегда
        if align_tag in ("pending", "temp"):
            return lrc_str
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_suffix(".lrc.tmp")
            tmp.write_text(lrc_str, encoding="utf-8")
            os.replace(tmp, self.cache_path)
        except Exception as exc:
            logger.debug(f"Lyrics cache save error: {exc}")
        return lrc_str

    def _read_cache(self) -> Optional[Tuple[List[LyricLine], str, str]]:
        if not self.cache_path.exists():
            return None
        try:
            raw = self.cache_path.read_text(encoding="utf-8")
            lines = parse_lrc(raw)
            if not lines:
                return None
            source_label = "Локальный кэш · LRC"
            cached_len_ms = 0
            align_tag = ""
            for ln in raw.splitlines()[:8]:
                low = ln.lower().strip()
                if low.startswith("[by:") and ln.endswith("]"):
                    val = ln[4:-1].strip()
                    if val:
                        source_label = val
                elif low.startswith("[length:") and ln.endswith("]"):
                    val = ln[8:-1].strip()
                    m = re.match(r"^(\d+):(\d+(?:\.\d+)?)$", val)
                    if m:
                        cached_len_ms = int(round((int(m.group(1)) * 60.0 + float(m.group(2))) * 1000.0))
                elif low.startswith("[re:") and ln.endswith("]"):
                    align_tag = ln[4:-1].strip().lower()

            # Авто-инвалидация старых слепых «Авто-синк» записей (как SUPERFRESH), чтобы перевыровнять их по аудио!
            if "авто-синк" in source_label.lower() and align_tag != "noira-align-v2":
                return None
            if "vad-синк" in source_label.lower() and self._has_local_audio():
                return None
            # Если в кэше сохранена длительность и она расходится > 2.5с с текущим аудио — перевыравниваем
            if cached_len_ms > 5000 and self.duration_ms > 5000 and abs(cached_len_ms - self.duration_ms) > 2500:
                return None
            # Старый Lrclib-кэш без метаданных выравнивания перевыравниваем, если доступен локальный аудиофайл
            if "lrclib" in source_label.lower() and not align_tag and self._has_local_audio():
                return None
            # Старый Forced-Sync v2 (где работал vad_filter=True) перевыравниваем новым DP-v3 при наличии аудио
            if align_tag == "noira-align-v2" and "яндекс.музыка" not in source_label.lower() and self._has_local_audio():
                return None
            return lines, source_label, raw
        except Exception:
            return None

    def _has_local_audio(self) -> bool:
        src = str(self.audio_source or "").strip()
        return bool(src and Path(src).is_file())

    def _prepare_audio_for_align(self) -> Tuple[Optional[Any], Optional[Any], Optional[Any], float, str, Optional[Path]]:
        """Возвращает `(vocal_16k, raw_mix_16k, vocal_prob, frame_ms, sep_method, temp_path_to_clean)`."""
        temp_audio: Optional[Path] = None
        src = str(self.audio_source or "").strip()
        target_path: Optional[Path] = None
        if src and Path(src).is_file():
            target_path = Path(src)
        elif src.startswith(("http://", "https://")) and requests is not None:
            temp_audio = self._download_stream_snippet(src)
            if temp_audio is not None:
                target_path = temp_audio
        if target_path is None:
            return None, None, None, 32.0, "none", temp_audio
        try:
            from lyrics_aligner import compute_vocal_activity_curve
            from vocal_separator import load_vocal_stem_for_alignment
            vocal, raw_mix, method = load_vocal_stem_for_alignment(target_path)
            if vocal is None or vocal.size < 4000:
                return None, None, None, 32.0, method, temp_audio
            vprob, f_ms = compute_vocal_activity_curve(vocal)
            return vocal, raw_mix, vprob, f_ms, method, temp_audio
        except Exception as exc:
            logger.debug(f"Audio prepare for alignment failed: {exc}")
            return None, None, None, 32.0, "err", temp_audio

    def _run_two_stage_dp_sync(
        self,
        known_lines: List[str],
        vocal: Any,
        raw_mix: Any,
        vprob: Any,
        f_ms: float,
    ) -> Optional[Tuple[List[LyricLine], int, int]]:
        """
        Двухэтапное прогрессивное CPU-выравнивание:
        - Stage 0: статичный полный текст + 'Точная синхронизация…'
        - Stage 1: первые ~45 сек → сразу включает живое караоке!
        - Stage 2: остаток трека (45с..конец) → глобальный DP по ВСЕЙ песне (переменный темп!).
        """
        import time as _t
        from lyrics_aligner import (
            align_known_lyrics_dp,
            detect_cyrillic_language,
            transcribe_vocal_words,
        )
        from music_sync_log import log_music_sync

        if not known_lines or vocal is None or self._cancelled():
            return None

        # Stage 0: мгновенно показываем полный статичный текст (без ложного прыжка строк!)
        static_objs = [LyricLine(time_ms=0, text=txt) for txt in known_lines]
        self._emit_static_ready(static_objs, "Точная синхронизация…")

        t_wm = _t.monotonic()
        try:
            model = self._whisper_model_provider()
        except Exception as exc:
            log_music_sync("WHISPER", f"Ошибка загрузки модели: {exc}")
            return None
        if model is None or self._cancelled():
            return None
        log_music_sync("WHISPER", f"Модель готова ({_t.monotonic() - t_wm:.2f}s), старт Stage 1 (0..45s, vad_filter=False)")

        lang = detect_cyrillic_language(known_lines)
        prompt = " ".join(known_lines[:4])
        sr = 16000
        split_samples = min(int(vocal.shape[0]), 45 * sr)
        total_ms = int(round(vocal.shape[0] * 1000.0 / float(sr)))

        # Stage 1: первые 45 секунд
        t1 = _t.monotonic()
        active_sig = vocal
        words_1 = transcribe_vocal_words(
            active_sig[:split_samples],
            model,
            offset_ms=0,
            language=lang,
            initial_prompt=prompt,
            cancel_check=self._cancelled,
        )
        if self._cancelled():
            return None
        # Если на выделенном Mid-Side вокале слов почти нет (очень узкое/нестандартное сведение) — пробуем сырой микс
        if len(words_1) < 6 and raw_mix is not None and raw_mix.size >= split_samples:
            log_music_sync("STAGE1", f"Мало слов на vocal ({len(words_1)}) — повтор на raw_mix")
            alt_w1 = transcribe_vocal_words(
                raw_mix[:split_samples],
                model,
                offset_ms=0,
                language=lang,
                initial_prompt=prompt,
                cancel_check=self._cancelled,
            )
            if len(alt_w1) > len(words_1):
                words_1 = alt_w1
                active_sig = raw_mix

        log_music_sync("STAGE1", f"Готово за {_t.monotonic() - t1:.2f}s | слов={len(words_1)}")
        if words_1 and not self._cancelled():
            part_lines, p_anch, p_tot = align_known_lyrics_dp(
                known_lines,
                words_1,
                vocal_prob=vprob,
                frame_ms=f_ms,
                total_audio_ms=total_ms,
                line_cls=LyricLine,
                partial_only=True,
            )
            if part_lines and p_anch >= 2:
                head1 = " | ".join(f"{ln.time_ms/1000:.1f}s:{ln.text[:16]}" for ln in part_lines[:3])
                log_music_sync("STAGE1-SYNC", f"якорей={p_anch}/{len(part_lines)} | {head1}")
                # Не сохраняем как финальный кэш — сразу оживляем караоке!
                self._emit_ready(
                    part_lines,
                    f"Noira DP-Sync (часть 1, {p_anch}/{len(part_lines)})",
                    format_lrc(part_lines, self.artist, self.title, source_label="Noira DP-Sync · часть 1"),
                )

        # Stage 2: остаток трека (45s..end) → единое глобальное DP по всей песне!
        all_words = list(words_1)
        if active_sig.shape[0] > split_samples + sr * 2 and not self._cancelled():
            t2 = _t.monotonic()
            tail_sig = active_sig[split_samples:]
            # Режем хвост на окна по 60с для устойчивого времени/памяти Whisper
            chunk_sec = 60
            cur_off_samples = split_samples
            while cur_off_samples < active_sig.shape[0] and not self._cancelled():
                end_samples = min(active_sig.shape[0], cur_off_samples + chunk_sec * sr)
                off_ms = int(round(cur_off_samples * 1000.0 / float(sr)))
                cw = transcribe_vocal_words(
                    active_sig[cur_off_samples:end_samples],
                    model,
                    offset_ms=off_ms,
                    language=lang,
                    initial_prompt=None,
                    cancel_check=self._cancelled,
                )
                all_words.extend(cw)
                cur_off_samples = end_samples
            log_music_sync("STAGE2", f"Хвост готов за {_t.monotonic() - t2:.2f}s | всего слов={len(all_words)}")

        if self._cancelled() or not all_words:
            return None

        aligned, anchors, total = align_known_lyrics_dp(
            known_lines,
            all_words,
            vocal_prob=vprob,
            frame_ms=f_ms,
            total_audio_ms=total_ms,
            line_cls=LyricLine,
            partial_only=False,
        )
        log_music_sync("DP-SYNC", f"Финал: якорей={anchors}/{total} | слов Whisper={len(all_words)}")
        if aligned and anchors >= max(2, int(total * 0.10)):
            return aligned, anchors, total
        return None

    def run(self) -> None:
        try:
            self._run_impl()
        except Exception as exc:
            logger.debug(f"Lyrics lookup worker error: {exc}")
            if not self._cancelled():
                self._emit_failed("Текст песни недоступен")

    def _run_impl(self) -> None:
        if self._cancelled():
            return

        from music_sync_log import log_music_sync
        log_music_sync(
            "START",
            f"{self.artist} — {self.title} | src={self.source_type} | dur={self.duration_ms}ms | "
            f"audio={'FILE' if self._has_local_audio() else ('URL' if self.audio_source else 'NONE')} | "
            f"whisper={self.enable_whisper}",
        )

        # 0. Локальный дисковый кэш .lrc (с авто-валидацией длины и устаревшего Авто-синка)
        if not self.force_whisper:
            cached = self._read_cache()
            if cached is not None:
                c_lines, c_src, c_raw = cached
                head = " | ".join(f"{ln.time_ms/1000:.1f}s:{ln.text[:20]}" for ln in c_lines[:2])
                log_music_sync("CACHE", f"HIT '{c_src}' ({len(c_lines)} строк) | {head}")
                self._emit_ready(c_lines, c_src, c_raw)
                return
            log_music_sync("CACHE", "MISS или инвалидирован (авто-синк / mismatch длины)")

        clean_a, clean_t = clean_artist_title(self.artist, self.title)
        ym_plain_fallback = ""

        # 1. Источник 1: Яндекс.Музыка
        if not self.force_whisper and self.source_type == "yandex" and self.ym_service is not None and self.track_id:
            self._emit_status("Загрузка текста с Яндекс.Музыки...")
            ym_raw = self._fetch_from_yandex(self.track_id)
            if self._cancelled():
                return
            if ym_raw:
                if has_lrc_timestamps(ym_raw):
                    parsed = parse_lrc(ym_raw)
                    if parsed:
                        src = "Яндекс.Музыка · LRC"
                        head = " | ".join(f"{ln.time_ms/1000:.1f}s:{ln.text[:20]}" for ln in parsed[:2])
                        log_music_sync("YANDEX", f"Synced LRC ({len(parsed)} строк) | {head}")
                        raw_lrc = self._save_cache(parsed, src, align_tag="noira-align-v2")
                        self._emit_ready(parsed, src, raw_lrc)
                        return
                log_music_sync("YANDEX", "Только обычный текст (без таймкодов)")
                ym_plain_fallback = ym_raw

        # 2. Источник 2: Веб-поиск синхронизированного LRC (LRCLIB -> NetEase) + обычный текст
        web_plain_fallback = ""
        ext_lrc_lines: Optional[List[LyricLine]] = None
        ext_lrc_src = ""
        ext_lrc_dur_ms = 0
        dur_mismatch = False

        if not self.force_whisper and self.enable_web and (clean_t or clean_a):
            self._emit_status("Поиск синхронизированного LRC в сети...")
            lrc_text, plain_text, lrc_dur_ms = self._fetch_from_lrclib(clean_a, clean_t, self.duration_ms)
            if self._cancelled():
                return
            if lrc_text and has_lrc_timestamps(lrc_text):
                parsed = parse_lrc(lrc_text)
                if parsed:
                    ext_lrc_lines = parsed
                    ext_lrc_src = "Lrclib · Synced LRC"
                    ext_lrc_dur_ms = lrc_dur_ms
                    dur_mismatch = (
                        self.duration_ms > 5000
                        and lrc_dur_ms > 5000
                        and abs(lrc_dur_ms - self.duration_ms) > 2000
                    )
                    log_music_sync(
                        "LRCLIB",
                        f"Synced LRC ({len(parsed)} строк) | lrc_dur={lrc_dur_ms}ms vs audio_dur={self.duration_ms}ms | mismatch={dur_mismatch}",
                    )
            if plain_text:
                web_plain_fallback = plain_text

            # Вторичный источник LRC: NetEase Cloud Music (если LRCLIB не дал точного LRC)
            if (ext_lrc_lines is None or dur_mismatch) and not self._cancelled():
                ne_lrc, ne_plain, ne_dur_ms = self._fetch_from_netease(clean_a, clean_t, self.duration_ms)
                if ne_lrc and has_lrc_timestamps(ne_lrc):
                    ne_parsed = parse_lrc(ne_lrc)
                    if ne_parsed:
                        ne_mismatch = (
                            self.duration_ms > 5000
                            and ne_dur_ms > 5000
                            and abs(ne_dur_ms - self.duration_ms) > 2000
                        )
                        if ext_lrc_lines is None or (dur_mismatch and not ne_mismatch):
                            ext_lrc_lines = ne_parsed
                            ext_lrc_src = "NetEase · Synced LRC"
                            ext_lrc_dur_ms = ne_dur_ms
                            dur_mismatch = ne_mismatch
                if ne_plain and not web_plain_fallback:
                    web_plain_fallback = ne_plain

            if not ym_plain_fallback and not web_plain_fallback and ext_lrc_lines is None:
                self._emit_status("Поиск текста на музыкальных площадках...")
                scraped = self._fetch_from_web_sites(clean_a, clean_t)
                if self._cancelled():
                    return
                if scraped:
                    web_plain_fallback = scraped

        plain_best = ym_plain_fallback or web_plain_fallback

        # 2b. Универсальное авто-выравнивание внешнего LRC (Уровень 1: Silero VAD + FFT XCorr,
        # а при conf < 0.35 или mismatch длительности > 2с — 2-Stage DP-Sync с сохранением исходного текста!)
        if ext_lrc_lines is not None and not self.force_whisper:
            if self._has_local_audio():
                self._emit_status("Авто-выравнивание LRC по вокалу (Silero VAD)...")
                vocal, raw_mix, vprob, f_ms, sep_method, tmp_p = self._prepare_audio_for_align()
                try:
                    if self._cancelled():
                        return
                    if vprob is not None:
                        from lyrics_aligner import align_lrc_by_vad_xcorr
                        aligned, shift_ms, scale, conf = align_lrc_by_vad_xcorr(
                            ext_lrc_lines,
                            vprob,
                            frame_ms=f_ms,
                            audio_duration_ms=self.duration_ms,
                            lrc_duration_ms=ext_lrc_dur_ms,
                        )
                        if conf >= 0.35 and not dur_mismatch:
                            tag = f"Auto-sync {shift_ms / 1000.0:+.1f}s" if shift_ms else "VAD ✓"
                            src = f"{ext_lrc_src.split('·')[0].strip()} · {tag}"
                            log_music_sync("VAD-XCORR", f"OK [{sep_method}] shift={shift_ms:+d}ms scale={scale:.3f} conf={conf:.2f} -> '{src}'")
                            raw_lrc = self._save_cache(aligned, src, align_tag="noira-dp-v3")
                            self._emit_ready(aligned, src, raw_lrc)
                            return
                        log_music_sync("VAD-XCORR", f"conf={conf:.2f} < 0.35 или dur_mismatch={dur_mismatch} -> запуск 2-Stage DP-Sync")
                        if vocal is not None:
                            res_dp = self._run_two_stage_dp_sync(
                                [ln.text for ln in ext_lrc_lines],
                                vocal,
                                raw_mix,
                                vprob,
                                f_ms,
                            )
                            if res_dp is not None and not self._cancelled():
                                fa_lines, anchors, total = res_dp
                                src = f"Noira DP-Sync ({anchors}/{total})"
                                raw_lrc = self._save_cache(fa_lines, src, align_tag="noira-dp-v3")
                                self._emit_ready(fa_lines, src, raw_lrc)
                                return
                        # Если DP не сработал, но confidence разумный — отдаём сдвинутый LRC
                        if conf >= 0.18:
                            tag = f"Auto-sync {shift_ms / 1000.0:+.1f}s" if shift_ms else "Synced"
                            src = f"{ext_lrc_src.split('·')[0].strip()} · {tag}"
                            raw_lrc = self._save_cache(aligned, src, align_tag="noira-dp-v3")
                            self._emit_ready(aligned, src, raw_lrc)
                            return
                finally:
                    if tmp_p is not None:
                        try:
                            tmp_p.unlink(missing_ok=True)
                        except Exception:
                            pass

            # Локального аудио ещё нет (стрим буферизуется) — показываем сразу, но НЕ блокируем кэш навсегда
            raw_lrc = self._save_cache(
                ext_lrc_lines,
                ext_lrc_src,
                align_tag="pending" if (dur_mismatch or self.source_type != "yandex") else "noira-align-v2",
            )
            self._emit_ready(ext_lrc_lines, ext_lrc_src, raw_lrc)
            return

        # 3. Есть ТОЛЬКО обычный текст (как ELLA, ХОЛОД — SUPERFRESH!):
        # Stage 0: статичный текст + бейдж 'Точная синхронизация…'
        # Stage 1 (0..45s) + Stage 2 (45s..конец): Mid-Side вокал + Whisper (vad_filter=False) + глобальный DP!
        if plain_best and not self.force_whisper:
            plain_lines = _split_plain_lyric_lines(plain_best)
            if plain_lines and (self._has_local_audio() or self.enable_whisper):
                import time as _t
                t_prep = _t.monotonic()
                vocal, raw_mix, vprob, f_ms, sep_method, tmp_p = self._prepare_audio_for_align()
                log_music_sync(
                    "ALIGN",
                    f"Аудио ({sep_method}) для {len(plain_lines)} строк за {_t.monotonic() - t_prep:.2f}s | "
                    f"samples={0 if vocal is None else int(vocal.shape[0])} | vad={vprob is not None}",
                )
                try:
                    if self._cancelled():
                        log_music_sync("CANCEL", "Отменено перед DP-Sync")
                        return

                    if vocal is not None and not self._cancelled():
                        res_dp = self._run_two_stage_dp_sync(plain_lines, vocal, raw_mix, vprob, f_ms)
                        if res_dp is not None and not self._cancelled():
                            fa_lines, anchors, total = res_dp
                            src = f"Noira DP-Sync ({anchors}/{total})"
                            head = " | ".join(f"{ln.time_ms/1000:.1f}s:{ln.text[:18]}" for ln in fa_lines[:3])
                            log_music_sync("DONE", f"{src} | {head}")
                            raw_lrc = self._save_cache(fa_lines, src, align_tag="noira-dp-v3")
                            self._emit_ready(fa_lines, src, raw_lrc)
                            return

                    # Резервный безопасный VAD-fallback (если модель недоступна или якорей совсем 0)
                    if vprob is not None and not self._cancelled():
                        from lyrics_aligner import align_plain_lyrics_by_vad
                        vad_lines = align_plain_lyrics_by_vad(
                            plain_lines,
                            vprob,
                            frame_ms=f_ms,
                            duration_ms=self.duration_ms,
                            line_cls=LyricLine,
                        )
                        if vad_lines:
                            src = "Silero VAD · Авто-синк"
                            head = " | ".join(f"{ln.time_ms/1000:.1f}s:{ln.text[:18]}" for ln in vad_lines[:3])
                            log_music_sync("VAD-FALLBACK", f"{len(vad_lines)} строк | {head}")
                            raw_lrc = self._save_cache(vad_lines, src, align_tag="temp")
                            self._emit_ready(vad_lines, src, raw_lrc)
                            return
                finally:
                    if tmp_p is not None:
                        try:
                            tmp_p.unlink(missing_ok=True)
                        except Exception:
                            pass

        # 4. Полная транскрибация через Whisper (если текста вообще нет или force_whisper=True)
        if self.enable_whisper or self.force_whisper:
            self._emit_status("AI-синхронизация вокала (Whisper)...")
            w_lines = self._transcribe_with_whisper()
            if self._cancelled():
                return
            if w_lines:
                src = "AI Whisper · Synced"
                raw_lrc = self._save_cache(w_lines, src, align_tag="noira-align-v2")
                self._emit_ready(w_lines, src, raw_lrc)
                return

        if plain_best:
            lines = distribute_plain_lyrics(plain_best, self.duration_ms)
            if lines:
                src = "Яндекс.Музыка · Авто-синк" if ym_plain_fallback else "Web · Авто-синк"
                # Помечаем как temp, чтобы при появлении локального аудио файл автоматически перевыровнялся
                raw_lrc = self._save_cache(lines, src, align_tag="temp")
                self._emit_ready(lines, src, raw_lrc)
                return

        self._emit_failed("Текст песни недоступен")

    def _fetch_from_yandex(self, track_id: str) -> str:
        from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError

        def _do_fetch() -> str:
            ym_lock = getattr(self.ym_service, "_lock", None)
            if ym_lock is not None:
                with ym_lock:
                    return self._fetch_from_yandex_unlocked(track_id)
            return self._fetch_from_yandex_unlocked(track_id)

        pool = ThreadPoolExecutor(max_workers=1)
        fut = pool.submit(_do_fetch)
        try:
            return fut.result(timeout=2.5)
        except FuturesTimeoutError:
            logger.debug(f"Yandex lyrics fetch timed out after 2.5s for {track_id}")
            return ""
        except Exception as exc:
            logger.debug(f"Yandex lyrics fetch failed: {exc}")
            return ""
        finally:
            pool.shutdown(wait=False)

    def _fetch_from_yandex_unlocked(self, track_id: str) -> str:
        raw_fn = getattr(self.ym_service, "fetch_raw_lyrics", None)
        if callable(raw_fn):
            ok, text, _err = raw_fn(track_id)
            if ok and isinstance(text, str) and text.strip():
                return text.strip()
        plain_fn = getattr(self.ym_service, "fetch_lyrics", None)
        if callable(plain_fn):
            ok, text, _err = plain_fn(track_id)
            if ok and isinstance(text, str) and text.strip():
                return text.strip()
        return ""

    def _fetch_from_lrclib(
        self,
        artist: str,
        title: str,
        duration_ms: int,
    ) -> Tuple[str, str, int]:
        if requests is None or not title:
            return "", "", 0

        params: dict[str, Any] = {"track_name": title}
        if artist:
            params["artist_name"] = artist
        if duration_ms > 5000:
            params["duration"] = int(round(duration_ms / 1000.0))

        try:
            resp = requests.get(
                "https://lrclib.net/api/get",
                params=params,
                headers=_HTTP_HEADERS,
                timeout=6,
            )
            if resp.status_code == 200:
                data = resp.json() or {}
                synced = str(data.get("syncedLyrics") or "").strip()
                plain = str(data.get("plainLyrics") or "").strip()
                dur_ms = int(round(float(data.get("duration") or 0) * 1000))
                if synced or plain:
                    return synced, plain, dur_ms
        except Exception as exc:
            logger.debug(f"lrclib /api/get error: {exc}")

        if self._cancelled():
            return "", "", 0

        try:
            q = f"{artist} {title}".strip()
            resp = requests.get(
                "https://lrclib.net/api/search",
                params={"q": q},
                headers=_HTTP_HEADERS,
                timeout=6,
            )
            if resp.status_code == 200:
                items = resp.json() or []
                if isinstance(items, list):
                    best_plain = ""
                    best_plain_dur = 0
                    # Если известна длительность, сначала ищем LRC с разницей <= 2с
                    candidates = [it for it in items[:12] if isinstance(it, dict)]
                    candidates.sort(
                        key=lambda it: _score_lrc_candidate(
                            it.get("artistName", ""),
                            it.get("trackName", ""),
                            int(round(float(it.get("duration") or 0) * 1000)),
                            artist,
                            title,
                            duration_ms,
                        ),
                        reverse=True,
                    )
                    best_synced = ("", "", 0, -999.0)
                    for item in candidates:
                        synced = str(item.get("syncedLyrics") or "").strip()
                        plain = str(item.get("plainLyrics") or "").strip()
                        dur_ms = int(round(float(item.get("duration") or 0) * 1000))
                        sc = _score_lrc_candidate(
                            item.get("artistName", ""),
                            item.get("trackName", ""),
                            dur_ms,
                            artist,
                            title,
                            duration_ms,
                        )
                        if synced and sc > best_synced[3]:
                            best_synced = (synced, plain, dur_ms, sc)
                        if plain and not best_plain:
                            best_plain = plain
                            best_plain_dur = dur_ms
                    if best_synced[0] and best_synced[3] >= 0.35:
                        return best_synced[0], best_synced[1], best_synced[2]
                    if best_plain:
                        return "", best_plain, best_plain_dur
        except Exception as exc:
            logger.debug(f"lrclib /api/search error: {exc}")

        return "", "", 0

    def _fetch_from_netease(
        self,
        artist: str,
        title: str,
        duration_ms: int,
    ) -> Tuple[str, str, int]:
        """Вторичный источник синхронизированных LRC: NetEase Cloud Music."""
        if requests is None or not title:
            return "", "", 0
        q = f"{artist} {title}".strip()
        try:
            resp = requests.get(
                "https://music.163.com/api/search/get/web",
                params={"s": q, "type": 1, "limit": 6},
                headers={"User-Agent": _HTTP_HEADERS["User-Agent"], "Referer": "https://music.163.com/"},
                timeout=5,
            )
            if resp.status_code != 200:
                return "", "", 0
            songs = ((resp.json() or {}).get("result") or {}).get("songs") or []
            if not songs:
                return "", "", 0
            scored = []
            for s in songs:
                if not isinstance(s, dict):
                    continue
                sid = s.get("id")
                sname = str(s.get("name") or "")
                s_dur = int(s.get("duration") or 0)
                s_arts = ", ".join(str(a.get("name") or "") for a in (s.get("artists") or []) if isinstance(a, dict))
                sc = _score_lrc_candidate(s_arts, sname, s_dur, artist, title, duration_ms)
                scored.append((sc, sid, s_dur))
            scored.sort(key=lambda x: x[0], reverse=True)
            for sc, sid, s_dur in scored[:2]:
                if sc < 0.45 or not sid or self._cancelled():
                    continue
                lresp = requests.get(
                    "https://music.163.com/api/song/lyric",
                    params={"id": sid, "lv": 1, "tv": -1},
                    headers={"User-Agent": _HTTP_HEADERS["User-Agent"], "Referer": "https://music.163.com/"},
                    timeout=5,
                )
                if lresp.status_code != 200:
                    continue
                lrc_raw = str(((lresp.json() or {}).get("lrc") or {}).get("lyric") or "").strip()
                if lrc_raw and has_lrc_timestamps(lrc_raw):
                    return lrc_raw, "", s_dur
        except Exception as exc:
            logger.debug(f"NetEase lyrics lookup error: {exc}")
        return "", "", 0

    def _fetch_from_web_sites(self, artist: str, title: str) -> str:
        """Пытается получить чистый текст через публичные страницы текстов песен."""
        if requests is None or BeautifulSoup is None or not title:
            return ""

        query = f"{artist} {title}".strip()
        try:
            search_resp = requests.get(
                f"https://genius.com/api/search/multi?per_page=3&q={quote_plus(query)}",
                headers=_HTTP_HEADERS,
                timeout=6,
            )
            if search_resp.status_code == 200:
                payload = search_resp.json() or {}
                sections = ((payload.get("response") or {}).get("sections") or [])
                song_url = ""
                for sec in sections:
                    if sec.get("type") in ("top_hit", "song"):
                        for hit in sec.get("hits") or []:
                            res = hit.get("result") or {}
                            u = str(res.get("url") or "")
                            if "genius.com/" in u and u.endswith("-lyrics"):
                                song_url = u
                                break
                    if song_url:
                        break
                if song_url and not self._cancelled():
                    page = requests.get(song_url, headers=_HTTP_HEADERS, timeout=6)
                    if page.status_code == 200:
                        soup = BeautifulSoup(page.text, "html.parser")
                        blocks = soup.select('div[data-lyrics-container="true"]')
                        if blocks:
                            parts: List[str] = []
                            for blk in blocks:
                                for br in blk.find_all("br"):
                                    br.replace_with("\n")
                                txt = blk.get_text("\n")
                                for line in txt.splitlines():
                                    s = line.strip()
                                    if s and not (s.startswith("[") and s.endswith("]")):
                                        parts.append(s)
                            joined = "\n".join(parts).strip()
                            if len(joined) >= 40:
                                return joined
        except Exception as exc:
            logger.debug(f"Web lyrics fallback error: {exc}")
        return ""

    def _transcribe_with_whisper(self) -> List[LyricLine]:
        model = None
        try:
            model = self._whisper_model_provider()
        except Exception as exc:
            logger.warning(f"Whisper model init failed: {exc}")
            return []
        if model is None or self._cancelled():
            return []

        temp_audio: Optional[Path] = None
        audio_input: Any = None
        try:
            src = str(self.audio_source or "").strip()
            if src and Path(src).is_file():
                audio_input = src
            elif src.startswith(("http://", "https://")) and requests is not None:
                self._emit_status("Загрузка аудио для AI-распознавания...")
                temp_audio = self._download_stream_snippet(src)
                if temp_audio is not None:
                    audio_input = str(temp_audio)

            if audio_input is None and not self._cancelled():
                self._emit_status("Захват системного звука (WASAPI Loopback)...")
                audio_input = self._capture_wasapi_loopback()

            if audio_input is None or self._cancelled():
                return []

            self._emit_status("Транскрибация речи/вокала (Whisper)...")
            segments, _info = model.transcribe(
                audio_input,
                word_timestamps=True,
                vad_filter=False,
            )
            lines: List[LyricLine] = []
            for seg in segments:
                if self._cancelled():
                    return []
                words = list(getattr(seg, "words", None) or [])
                if words:
                    buf: List[str] = []
                    phrase_start_ms: Optional[int] = None
                    for w in words:
                        w_txt = str(getattr(w, "word", "") or "").strip()
                        if not w_txt:
                            continue
                        if phrase_start_ms is None:
                            phrase_start_ms = max(0, int(float(getattr(w, "start", 0.0)) * 1000))
                        buf.append(w_txt)
                        if len(buf) >= 7 or w_txt.endswith((".", "!", "?", ",")):
                            lines.append(LyricLine(time_ms=phrase_start_ms, text=" ".join(buf)))
                            buf = []
                            phrase_start_ms = None
                    if buf and phrase_start_ms is not None:
                        lines.append(LyricLine(time_ms=phrase_start_ms, text=" ".join(buf)))
                else:
                    txt = str(getattr(seg, "text", "") or "").strip()
                    if txt:
                        t_ms = max(0, int(float(getattr(seg, "start", 0.0)) * 1000))
                        lines.append(LyricLine(time_ms=t_ms, text=txt))
            return lines
        except Exception as exc:
            logger.warning(f"Whisper transcribe failed: {exc}")
            return []
        finally:
            if temp_audio is not None:
                try:
                    temp_audio.unlink(missing_ok=True)
                except Exception:
                    pass

    def _download_stream_snippet(self, url: str, max_bytes: int = 18 * 1024 * 1024) -> Optional[Path]:
        if requests is None:
            return None
        try:
            with requests.get(url, headers=_HTTP_HEADERS, stream=True, timeout=10) as resp:
                if resp.status_code >= 400:
                    return None
                fd, tmp_name = tempfile.mkstemp(prefix="noira_whisper_", suffix=".audio")
                os.close(fd)
                tmp_path = Path(tmp_name)
                written = 0
                with tmp_path.open("wb") as fh:
                    for chunk in resp.iter_content(chunk_size=65536):
                        if self._cancelled():
                            tmp_path.unlink(missing_ok=True)
                            return None
                        if not chunk:
                            continue
                        fh.write(chunk)
                        written += len(chunk)
                        if written >= max_bytes:
                            break
                return tmp_path if written > 2048 else None
        except Exception as exc:
            logger.debug(f"Whisper stream download error: {exc}")
            return None

    def _capture_wasapi_loopback(self, seconds: float = 12.0) -> Any:
        """Резервный захват системного звука через sounddevice WASAPI loopback."""
        try:
            import numpy as np
            import sounddevice as sd
        except Exception:
            return None

        try:
            hostapis = sd.query_hostapis()
            wasapi_idx = None
            for idx, ha in enumerate(hostapis):
                if "wasapi" in str(ha.get("name", "")).lower():
                    wasapi_idx = idx
                    break
            devices = sd.query_devices()
            target_dev = None
            for dev in devices:
                if dev.get("max_input_channels", 0) > 0:
                    name_low = str(dev.get("name", "")).lower()
                    if "loopback" in name_low or "stereo mix" in name_low or "стерео микшер" in name_low:
                        target_dev = dev
                        break
            if target_dev is None and wasapi_idx is not None:
                default_out = hostapis[wasapi_idx].get("default_output_device", -1)
                if default_out >= 0:
                    target_dev = devices[default_out]
            if target_dev is None:
                return None

            sr = int(target_dev.get("default_samplerate") or 16000)
            frames = int(seconds * sr)
            extra = None
            if hasattr(sd, "WasapiSettings"):
                try:
                    extra = sd.WasapiSettings(loopback=True)  # type: ignore[call-arg]
                except Exception:
                    extra = None
            rec = sd.rec(
                frames,
                samplerate=sr,
                channels=1,
                dtype="float32",
                device=target_dev.get("index"),
                extra_settings=extra,
            )
            sd.wait()
            audio = np.asarray(rec, dtype=np.float32).reshape(-1)
            if sr != 16000 and len(audio) > 0:
                x_old = np.linspace(0.0, 1.0, num=len(audio), endpoint=False)
                new_len = max(1, int(len(audio) * 16000 / sr))
                x_new = np.linspace(0.0, 1.0, num=new_len, endpoint=False)
                audio = np.interp(x_new, x_old, audio).astype(np.float32)
            return audio if float(np.max(np.abs(audio))) > 1e-4 else None
        except Exception as exc:
            logger.debug(f"WASAPI loopback unavailable: {exc}")
            return None


class LyricsEngine(QObject):
    """Асинхронный оркестратор синхронизированных текстов для NoiraMusic."""

    lyrics_ready = Signal(str, list, str, str)
    lyrics_static_ready = Signal(str, list, str)
    lyrics_status = Signal(str, str)
    lyrics_failed = Signal(str, str)

    def __init__(
        self,
        *,
        ym_service: Any = None,
        cache_dir: Optional[Path] = None,
        config_path: Optional[Path] = None,
        enable_web: bool = True,
        enable_whisper: bool = False,
        whisper_model_size: str = "base",
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.ym_service = ym_service
        self.cache_dir = Path(cache_dir) if cache_dir is not None else _default_cache_dir()
        self.config_path = _effective_lyrics_cfg_path(config_path)
        self.enable_web = bool(enable_web)
        cfg = load_lyrics_config(self.config_path)
        if "enable_whisper" in cfg:
            self.enable_whisper = bool(cfg["enable_whisper"])
        else:
            self.enable_whisper = bool(enable_whisper)
        self.whisper_model_size = str(whisper_model_size or "small")

        self._token = 0
        self._active_worker: Optional[_LyricsLookupWorker] = None
        self._active_thread: Optional[threading.Thread] = None
        self._retired_workers: List[_LyricsLookupWorker] = []
        self._retired_threads: List[threading.Thread] = []
        self._result_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(20)
        self._poll_timer.timeout.connect(self._drain_result_queue)
        self._whisper_lock = threading.Lock()
        self._whisper_model: Any = None
        self._offsets_lock = threading.Lock()
        self._offsets_path = self.cache_dir / "lyrics_offsets.json"

    def get_track_offset_ms(self, track_key: str) -> int:
        key = str(track_key or "").strip()
        if not key:
            return 0
        with self._offsets_lock:
            if not self._offsets_path.exists():
                return 0
            try:
                data = json.loads(self._offsets_path.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(data, dict):
                    return int(data.get(key, 0) or 0)
            except Exception:
                pass
        return 0

    def set_track_offset_ms(self, track_key: str, offset_ms: int) -> None:
        key = str(track_key or "").strip()
        if not key:
            return
        with self._offsets_lock:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            data: Dict[str, int] = {}
            if self._offsets_path.exists():
                try:
                    raw = json.loads(self._offsets_path.read_text(encoding="utf-8", errors="ignore"))
                    if isinstance(raw, dict):
                        data = {str(k): int(v) for k, v in raw.items() if isinstance(v, (int, float))}
                except Exception:
                    data = {}
            val = int(offset_ms)
            if val == 0:
                data.pop(key, None)
            else:
                data[key] = val
            tmp = self._offsets_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self._offsets_path)

    def set_yandex_service(self, ym_service: Any) -> None:
        self.ym_service = ym_service

    def set_whisper_enabled(self, enabled: bool) -> None:
        self.enable_whisper = bool(enabled)
        cfg = load_lyrics_config(self.config_path)
        cfg["enable_whisper"] = self.enable_whisper
        save_lyrics_config(cfg, self.config_path)

    def _cache_path_for(self, track_key: str, artist: str, title: str) -> Path:
        raw_key = f"{track_key}|{artist.lower()}|{title.lower()}"
        digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:24]
        return self.cache_dir / f"{digest}.lrc"

    def _get_whisper_model(self) -> Any:
        with self._whisper_lock:
            if self._whisper_model is not None:
                return self._whisper_model
            from faster_whisper import WhisperModel

            last_err: Optional[Exception] = None
            for size in (self.whisper_model_size, "base"):
                for local_only in (True, False):
                    for dev, ctype in (("cpu", "int8"), ("auto", "int8")):
                        try:
                            self._whisper_model = WhisperModel(
                                size,
                                device=dev,
                                compute_type=ctype,
                                local_files_only=local_only,
                            )
                            return self._whisper_model
                        except Exception as exc:
                            last_err = exc
            if last_err is not None:
                raise last_err
            return None

    def is_busy(self) -> bool:
        return (
            (self._active_thread is not None and self._active_thread.is_alive())
            or (self._active_worker is not None and self._active_worker.isRunning())
        )

    def _drain_result_queue(self) -> None:
        while True:
            try:
                item = self._result_queue.get_nowait()
            except queue.Empty:
                break
            kind = item[0]
            if kind == "ready":
                _k, tok, tkey, lines, src, raw_lrc = item
                self._on_worker_ready(tok, tkey, lines, src, raw_lrc)
            elif kind == "static_ready":
                _k, tok, tkey, lines, status_label = item
                self._on_worker_static_ready(tok, tkey, lines, status_label)
            elif kind == "status":
                _k, tok, tkey, msg = item
                self._on_worker_status(tok, tkey, msg)
            elif kind == "failed":
                _k, tok, tkey, reason = item
                self._on_worker_failed(tok, tkey, reason)
            elif kind == "done":
                _k, _tok, worker = item
                self._cleanup_worker(worker)
        if not self.is_busy() and not any(t.is_alive() for t in self._retired_threads):
            self._retired_threads.clear()
            self._retired_workers.clear()
            if self._poll_timer.isActive():
                self._poll_timer.stop()

    def _cleanup_worker(self, worker: _LyricsLookupWorker) -> None:
        if worker in self._retired_workers:
            self._retired_workers.remove(worker)
        if self._active_worker is worker:
            self._active_worker = None
            self._active_thread = None
        self._retired_threads = [t for t in self._retired_threads if t.is_alive()]

    def cancel_active(self, wait_timeout_sec: float = 0.25) -> None:
        self._token += 1
        worker = self._active_worker
        thread = self._active_thread
        if worker is not None:
            worker.cancel()
            if thread is not None and thread.is_alive():
                if worker not in self._retired_workers:
                    self._retired_workers.append(worker)
                if thread not in self._retired_threads:
                    self._retired_threads.append(thread)
            self._active_worker = None
            self._active_thread = None
        for rw in list(self._retired_workers):
            rw.cancel()
        alive_threads: List[threading.Thread] = []
        for rt in list(self._retired_threads):
            if rt.is_alive():
                try:
                    rt.join(timeout=wait_timeout_sec)
                except Exception:
                    pass
            if rt.is_alive():
                alive_threads.append(rt)
        self._retired_threads = alive_threads
        if not alive_threads:
            self._retired_workers.clear()

    def request_lyrics(
        self,
        *,
        track_key: str,
        track_id: str = "",
        artist: str = "",
        title: str = "",
        duration_ms: int = 0,
        source_type: str = "local",
        audio_source: str = "",
        force_whisper: bool = False,
    ) -> int:
        self._token += 1
        cur_token = self._token

        prev = self._active_worker
        prev_t = self._active_thread
        if prev is not None:
            prev.cancel()
            if prev_t is not None and prev_t.is_alive():
                if prev not in self._retired_workers:
                    self._retired_workers.append(prev)
                if prev_t not in self._retired_threads:
                    self._retired_threads.append(prev_t)
            self._active_worker = None
            self._active_thread = None

        cache_path = self._cache_path_for(track_key, artist, title)
        worker = _LyricsLookupWorker(
            token=cur_token,
            track_key=track_key,
            track_id=track_id,
            artist=artist,
            title=title,
            duration_ms=duration_ms,
            source_type=source_type,
            audio_source=audio_source,
            cache_path=cache_path,
            ym_service=self.ym_service,
            enable_web=self.enable_web,
            enable_whisper=self.enable_whisper or force_whisper,
            force_whisper=force_whisper,
            whisper_model_provider=self._get_whisper_model,
            result_queue=self._result_queue,
            parent=None,
        )
        res_q = self._result_queue

        def _runner() -> None:
            try:
                worker.run()
            finally:
                res_q.put(("done", cur_token, worker))

        thread = threading.Thread(
            target=_runner,
            name=f"NoiraLyrics-{cur_token}",
            daemon=True,
        )
        self._active_worker = worker
        self._active_thread = thread
        if not self._poll_timer.isActive():
            self._poll_timer.start()
        thread.start()
        return cur_token

    def _on_worker_ready(
        self,
        token: int,
        track_key: str,
        lines: list,
        source_label: str,
        raw_lrc: str,
    ) -> None:
        if token != self._token:
            return
        self.lyrics_ready.emit(track_key, lines, source_label, raw_lrc)

    def _on_worker_static_ready(
        self,
        token: int,
        track_key: str,
        lines: list,
        status_label: str,
    ) -> None:
        if token != self._token:
            return
        self.lyrics_static_ready.emit(track_key, lines, status_label)

    def _on_worker_status(self, token: int, track_key: str, msg: str) -> None:
        if token != self._token:
            return
        self.lyrics_status.emit(track_key, msg)

    def _on_worker_failed(self, token: int, track_key: str, reason: str) -> None:
        if token != self._token:
            return
        self.lyrics_failed.emit(track_key, reason)

    def shutdown(self) -> None:
        self._poll_timer.stop()
        self.cancel_active(wait_timeout_sec=0.35)
        while True:
            try:
                self._result_queue.get_nowait()
            except queue.Empty:
                break
