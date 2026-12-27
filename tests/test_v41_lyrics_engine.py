"""Тесты палитры обложек NoiraMusic, каскада LyricsEngine (.lrc + Whisper) и караоке-синхронизации."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QByteArray, QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT_DIR / "Assistant"
for p in (str(ROOT_DIR), str(ASSISTANT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import lyrics_engine as le  # noqa: E402
from noira_music_widgets import KaraokeLyricsWidget, extract_cover_palette  # noqa: E402


def _ensure_qt_app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _png_solid(hex_color: str) -> bytes:
    img = QImage(64, 64, QImage.Format.Format_RGBA8888)
    img.fill(QColor(hex_color))
    arr = QByteArray()
    buf = QBuffer(arr)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(arr)


def test_extract_cover_palette_colored_and_monochrome():
    _ensure_qt_app()

    # 1. Яркая цветная обложка -> HSV нормализация S [0.55..0.85], V [0.65..0.90]
    p_orange, s_orange, mono_orange = extract_cover_palette(_png_solid("#F97316"))
    assert mono_orange is False
    assert 0.54 <= p_orange.saturationF() <= 0.86
    assert 0.64 <= p_orange.valueF() <= 0.91
    assert s_orange.isValid()

    # 2. Чёрно-белая / монохромная обложка -> платиново-лунный градиент (#CBD5E1 / #94A3B8)
    p_mono, s_mono, is_mono = extract_cover_palette(_png_solid("#737373"))
    assert is_mono is True
    assert p_mono.name().upper() == "#CBD5E1"
    assert s_mono.name().upper() == "#94A3B8"


def test_lrc_parsing_cleaning_and_karaoke_sync():
    _ensure_qt_app()
    a, t = le.clean_artist_title("", "MORGENSHTERN - ПОВОД (Official Video) feat. X")
    assert a == "MORGENSHTERN"
    assert t == "ПОВОД"

    lrc = "[ar:Artist]\n[00:05.00] Первая строка\n[00:12.50] Вторая строка\n[00:25.00] Финал"
    lines = le.parse_lrc(lrc)
    assert [ln.time_ms for ln in lines] == [5000, 12500, 25000]
    assert le.find_active_line_index(lines, 1000) == -1
    assert le.find_active_line_index(lines, 6000) == 0
    assert le.find_active_line_index(lines, 14000) == 1
    assert le.find_active_line_index(lines, 30000) == 2

    kw = KaraokeLyricsWidget()
    kw.set_synced_lines(lines)
    kw.update_position(13000)
    assert kw._active_index == 1
    assert kw._line_widgets[1]._active is True
    assert "#FFFFFF" in kw._line_widgets[1].label.styleSheet()
    assert "#52525B" in kw._line_widgets[0].label.styleSheet()
    kw.close()


def test_lyrics_engine_cascade_yandex_web_and_whisper_cache(tmp_path, monkeypatch):
    app = _ensure_qt_app()

    class _FakeYM:
        def fetch_raw_lyrics(self, tid: str):
            if tid == "ym-lrc":
                return True, "[00:02.00] Яндекс строка один\n[00:08.00] Яндекс строка два", ""
            return False, "", "Нет текста"

    # 1. Источник 1: Яндекс.Музыка LRC
    eng = le.LyricsEngine(ym_service=_FakeYM(), cache_dir=tmp_path / "cache")
    results = []
    eng.lyrics_ready.connect(lambda k, lines, src, raw: results.append((k, lines, src, raw)))

    eng.request_lyrics(track_key="ym-lrc", track_id="ym-lrc", artist="Test", title="Song", source_type="yandex")
    deadline = time.time() + 4.0
    while not results and time.time() < deadline:
        app.processEvents()
        time.sleep(0.02)

    assert len(results) == 1
    assert "Яндекс.Музыка" in results[0][2]
    assert len(results[0][1]) == 2
    assert (tmp_path / "cache").exists() and list((tmp_path / "cache").glob("*.lrc"))

    # 2. Источник 2: Lrclib fallback
    class _Resp:
        def __init__(self, code, payload):
            self.status_code = code
            self._payload = payload

        def json(self):
            return self._payload

    monkeypatch.setattr(
        le.requests,
        "get",
        lambda url, **_kw: _Resp(
            200,
            {"syncedLyrics": "[00:04.00] Lrclib line 1\n[00:10.00] Lrclib line 2"},
        )
        if "lrclib.net/api/get" in url
        else _Resp(404, {}),
    )
    results.clear()
    eng.request_lyrics(track_key="web-1", track_id="missing", artist="Daft Punk", title="One More Time", source_type="local")
    deadline = time.time() + 4.0
    while not results and time.time() < deadline:
        app.processEvents()
        time.sleep(0.02)

    assert len(results) == 1
    assert "Lrclib" in results[0][2]
    assert results[0][1][0].text == "Lrclib line 1"

    # 3. Источник 3: faster-whisper транскрибация локального аудиофайла
    monkeypatch.setattr(le.requests, "get", lambda *_a, **_kw: _Resp(404, {}))
    fake_audio = tmp_path / "vocal.mp3"
    fake_audio.write_bytes(b"ID3dummy-audio")

    class _FakeWhisperModel:
        def transcribe(self, path, **_kw):
            assert str(path) == str(fake_audio)
            seg = SimpleNamespace(
                words=[
                    SimpleNamespace(word="Привет", start=1.2),
                    SimpleNamespace(word="мир.", start=1.8),
                ],
                text="Привет мир.",
                start=1.2,
            )
            return [seg], None

    eng._whisper_model = _FakeWhisperModel()
    eng.set_whisper_enabled(True)
    results.clear()
    eng.request_lyrics(
        track_key="whisper-1",
        artist="Unknown",
        title="Freestyle",
        source_type="local",
        audio_source=str(fake_audio),
    )
    deadline = time.time() + 4.0
    while not results and time.time() < deadline:
        app.processEvents()
        time.sleep(0.02)

    assert len(results) == 1
    assert "Whisper" in results[0][2]
    assert results[0][1][0].time_ms == 1200
    assert "Привет мир." in results[0][1][0].text
    eng.shutdown()
