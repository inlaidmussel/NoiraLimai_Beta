"""
Assistant/trends_tab_widget.py — Полноценная страница «Для вас и Тренды» для NoiraMusic.

Показывает:
1. Блок «Для вас» — персональная подборка на основе топ-артистов из `MusicTasteEngine`
   (с автоматическим фоллбэком на публичный Deezer API при отсутствии Yandex-токена).
2. Блок «Тренды и чарт» — реальный топ-чарт (Yandex Music API `chart()` или публичный
   Deezer chart `https://api.deezer.com/chart/0/tracks?limit=25`), запуск в один клик.
"""

from __future__ import annotations

import json
import queue
import threading
import urllib.parse
import urllib.request
from typing import Any, List, Optional

from PySide6.QtCore import QCoreApplication, QSize, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from smooth_scroll import SmoothScrollArea
from ui_theme import SVG_PLAY, SVG_REFRESH, create_svg_icon
from yandex_music_service import TrackMeta

_UA = "NoiraLimai/5.0 (NoiraMusic Trends)"


def _fmt_dur(ms: int) -> str:
    sec = max(0, int(ms) // 1000)
    return f"{sec // 60}:{sec % 60:02d}"


def _http_get_json(url: str, timeout: float = 6.0) -> Optional[dict]:
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if getattr(resp, "status", 200) >= 400:
                return None
            return json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return None


def fetch_deezer_chart_tracks(limit: int = 25) -> List[TrackMeta]:
    """Публичный топ-чарт треков Deezer (без ключей и токенов)."""
    data = _http_get_json(f"https://api.deezer.com/chart/0/tracks?limit={max(5, min(50, limit))}")
    out: List[TrackMeta] = []
    for item in (data or {}).get("data") or []:
        title = str(item.get("title") or "").strip()
        preview = str(item.get("preview") or "").strip()
        if not title or not preview:
            continue
        art_obj = item.get("artist") or {}
        art_name = str(art_obj.get("name") or "Исполнитель").strip()
        alb_obj = item.get("album") or {}
        cov = str(alb_obj.get("cover_medium") or alb_obj.get("cover") or "").strip()
        out.append(
            TrackMeta(
                id=f"dz:{item.get('id')}",
                title=title,
                artists=[art_name],
                artist_str=art_name,
                duration_ms=int(item.get("duration") or 30) * 1000,
                cover_url=cov,
                source_type="deezer",
                stream_entry=preview,
            )
        )
    return out


def fetch_yandex_chart_tracks(ym_service: Any, limit: int = 25) -> List[TrackMeta]:
    """Топ-чарт Яндекс Музыки (при наличии подключённого токена)."""
    if ym_service is None or not getattr(ym_service, "has_token", lambda: False)():
        return []
    client = getattr(ym_service, "_client", None)
    if client is None or not hasattr(client, "chart"):
        return []
    lock = getattr(ym_service, "_api_lock", None)
    try:
        if lock is not None:
            with lock:
                ch = client.chart("russia")
        else:
            ch = client.chart("russia")
        chart_obj = getattr(ch, "chart", None)
        tracks_short = getattr(chart_obj, "tracks", None) or []
        out: List[TrackMeta] = []
        for ts in tracks_short[:limit]:
            tr_obj = getattr(ts, "track", None)
            if tr_obj is None:
                continue
            meta = ym_service._track_to_meta(tr_obj, station_id="chart:russia")
            if meta is not None:
                out.append(meta)
        return out
    except Exception:
        return []


def fetch_for_you_tracks(taste_engine: Any, ym_service: Any, limit: int = 8) -> List[TrackMeta]:
    """Персональные треки «Для вас» по топ-артистам из TasteEngine."""
    top_artists: List[str] = []
    if taste_engine is not None and hasattr(taste_engine, "get_top_artists"):
        top_artists = taste_engine.get_top_artists(limit=4)
    if not top_artists:
        from music_taste_engine import RESERVE_FEATURED_ARTISTS
        top_artists = list(RESERVE_FEATURED_ARTISTS[:4])

    from artist_mix_builder import build_artist_mix
    collected: List[TrackMeta] = []
    seen: set[str] = set()
    for aname in top_artists[:2]:
        try:
            mix, _bid = build_artist_mix(aname, ym_service=ym_service, max_tracks=6)
            for tr in mix:
                if tr.id not in seen:
                    seen.add(tr.id)
                    collected.append(tr)
                if len(collected) >= limit:
                    return collected
        except Exception:
            continue
    return collected


class TrendsTabWidget(QWidget):
    """Полноценная OLED-страница «Для вас и Тренды» с чартом и персональной подборкой."""

    artist_clicked = Signal(str)
    _data_ready = Signal(list, list, str)  # (for_you_tracks, chart_tracks, source_label)

    def __init__(
        self,
        controller: Any,
        taste_engine: Any = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("TrendsPage")
        self.ctrl = controller
        self.taste_engine = taste_engine
        self._for_you_tracks: List[TrackMeta] = []
        self._chart_tracks: List[TrackMeta] = []
        self._loading = False
        self._loaded_once = False
        self._bound_ym: Any = getattr(controller, "ym_service", None)
        self._row_dl_buttons: dict[str, list] = {}

        from noira_music_widgets import _CollectionCoverCache
        self._cover_cache = _CollectionCoverCache(self)
        self._cover_cache.cover_loaded.connect(self._cover_cache._on_cover_ready)

        self._data_q: "queue.SimpleQueue[tuple[List[TrackMeta], List[TrackMeta], str]]" = queue.SimpleQueue()
        self._data_timer: Optional[QTimer] = None
        if QCoreApplication.instance() is not None:
            self._data_timer = QTimer(self)
            self._data_timer.setInterval(30)
            self._data_timer.timeout.connect(self._drain_data_queue)
            self._data_timer.start()
        self._data_ready.connect(self._on_data_ready)
        dm = getattr(self.ctrl, "download_manager", None)
        if dm is not None:
            for sig_name in ("download_started", "download_finished", "download_failed"):
                sig = getattr(dm, sig_name, None)
                if sig is not None:
                    try:
                        sig.connect(self._sync_chart_dl_btn)
                    except Exception:
                        pass
            if hasattr(dm, "library_changed"):
                try:
                    dm.library_changed.connect(self._sync_all_chart_dl_btns)
                except Exception:
                    pass
        self._build_ui()
        self._load_trends_cache()

    def _drain_data_queue(self) -> None:
        for _ in range(8):
            try:
                for_you, chart, src_label = self._data_q.get_nowait()
            except queue.Empty:
                break
            try:
                self._on_data_ready(for_you, chart, src_label)
            except Exception:
                pass

    def set_yandex_service(self, ym_service: Any) -> None:
        self._bound_ym = ym_service

    def _build_ui(self) -> None:
        self.setStyleSheet("QWidget#TrendsPage { background-color: #000000; }")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 16)
        root.setSpacing(14)

        # Шапка
        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.title_lbl = QLabel("Для вас и Тренды")
        self.title_lbl.setStyleSheet(
            "color: #FFFFFF; font-size: 28px; font-weight: 800; letter-spacing: -0.6px; background: transparent;"
        )
        self.subtitle_lbl = QLabel("Персональная подборка и актуальный топ-чарт")
        self.subtitle_lbl.setStyleSheet("color: #787882; font-size: 13px; background: transparent;")
        title_col.addWidget(self.title_lbl)
        title_col.addWidget(self.subtitle_lbl)
        hdr.addLayout(title_col, 1)

        self.play_chart_btn = QPushButton("  Слушать чарт")
        self.play_chart_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_chart_btn.setFixedHeight(36)
        self.play_chart_btn.setIcon(create_svg_icon(SVG_PLAY, "#000000", "#000000", 14))
        self.play_chart_btn.setIconSize(QSize(14, 14))
        self.play_chart_btn.setStyleSheet(
            "QPushButton { background: #FFE600; color: #000000; border: none; border-radius: 18px; "
            "padding: 0 18px; font-size: 13px; font-weight: 700; }"
            "QPushButton:hover { background: #FFF04D; }"
        )
        self.play_chart_btn.clicked.connect(self._play_chart_all)
        hdr.addWidget(self.play_chart_btn)

        self.refresh_btn = QPushButton()
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.setFixedSize(36, 36)
        self.refresh_btn.setToolTip("Обновить подборку и чарт")
        self.refresh_btn.setIcon(create_svg_icon(SVG_REFRESH, "#A1A1AA", "#FFFFFF", 16))
        self.refresh_btn.setIconSize(QSize(16, 16))
        self.refresh_btn.setStyleSheet(
            "QPushButton { background: #121217; border: 1px solid #22222A; border-radius: 18px; }"
            "QPushButton:hover { background: #1C1C24; }"
        )
        self.refresh_btn.clicked.connect(lambda: self.refresh(force=True))
        hdr.addWidget(self.refresh_btn)
        root.addLayout(hdr)

        # Прокручиваемый контент
        self.scroll = SmoothScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollBar:vertical { background: #050507; width: 6px; margin: 0px; border: none; }"
            "QScrollBar::handle:vertical { background: #22222A; border-radius: 3px; min-height: 28px; }"
            "QScrollBar::handle:vertical:hover { background: #3A3A46; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; border: none; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"
        )

        self.content = QWidget()
        self.content.setStyleSheet("background: transparent;")
        self.content_lay = QVBoxLayout(self.content)
        self.content_lay.setContentsMargins(0, 4, 4, 24)
        self.content_lay.setSpacing(18)

        # Секция 1: Для вас
        fy_hdr = QLabel("Для вас")
        fy_hdr.setStyleSheet("color: #FFFFFF; font-size: 17px; font-weight: 700; background: transparent;")
        self.content_lay.addWidget(fy_hdr)

        self.for_you_box = QWidget()
        self.for_you_box.setStyleSheet("background: transparent;")
        self.for_you_row = QHBoxLayout(self.for_you_box)
        self.for_you_row.setContentsMargins(0, 0, 0, 0)
        self.for_you_row.setSpacing(12)
        self.for_you_row.addStretch(1)
        self.content_lay.addWidget(self.for_you_box)

        # Секция 2: Тренды / Чарт
        ch_hdr_row = QHBoxLayout()
        ch_hdr = QLabel("Тренды и чарт")
        ch_hdr.setStyleSheet("color: #FFFFFF; font-size: 17px; font-weight: 700; background: transparent;")
        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet("color: #71717A; font-size: 12px; background: transparent;")
        ch_hdr_row.addWidget(ch_hdr)
        ch_hdr_row.addStretch(1)
        ch_hdr_row.addWidget(self.status_lbl)
        self.content_lay.addLayout(ch_hdr_row)

        self.chart_container = QFrame()
        self.chart_container.setStyleSheet(
            "QFrame { background: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; }"
        )
        self.chart_lay = QVBoxLayout(self.chart_container)
        self.chart_lay.setContentsMargins(8, 8, 8, 8)
        self.chart_lay.setSpacing(2)
        self.content_lay.addWidget(self.chart_container)
        self.content_lay.addStretch(1)

        self.scroll.setWidget(self.content)
        root.addWidget(self.scroll, 1)

    @staticmethod
    def _trends_cache_path():
        from pathlib import Path
        return Path(__file__).resolve().parent.parent / "data" / "music_cache" / "trends_cache.json"

    def _load_trends_cache(self) -> bool:
        try:
            cp = self._trends_cache_path()
            if not cp.exists():
                return False
            raw = json.loads(cp.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return False
            from dataclasses import fields as _dc_fields
            t_fields = {f.name for f in _dc_fields(TrackMeta)}
            fy = [TrackMeta(**{k: v for k, v in d.items() if k in t_fields}) for d in (raw.get("for_you") or []) if isinstance(d, dict) and d.get("id")]
            ch = [TrackMeta(**{k: v for k, v in d.items() if k in t_fields}) for d in (raw.get("chart") or []) if isinstance(d, dict) and d.get("id")]
            src = str(raw.get("source_label") or "Кэш чарта")
            if fy or ch:
                self._for_you_tracks = fy
                self._chart_tracks = ch
                self._cover_cache.clear_targets()
                self.status_lbl.setText(f"{src} (кэш) · {len(ch)} треков")
                self._render_for_you()
                self._render_chart()
                return True
        except Exception:
            pass
        return False

    def _save_trends_cache(self, for_you: List[TrackMeta], chart: List[TrackMeta], source_label: str) -> None:
        try:
            from dataclasses import asdict as _dc_asdict
            cp = self._trends_cache_path()
            cp.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "source_label": source_label,
                "for_you": [_dc_asdict(t) for t in for_you[:16]],
                "chart": [_dc_asdict(t) for t in chart[:50]],
            }
            cp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def ensure_loaded(self) -> None:
        if not self._loaded_once and not self._loading:
            self.refresh(force=False)

    def refresh(self, *, force: bool = False) -> None:
        if self._loading:
            return
        if self._loaded_once and not force:
            return
        self._loading = True
        if self._chart_tracks:
            self.status_lbl.setText(f"Обновление в фоне · показано {len(self._chart_tracks)} из кэша")
        else:
            self.status_lbl.setText("Загрузка чарта...")
        ym_ref = self._bound_ym or getattr(self.ctrl, "ym_service", None)
        taste_ref = self.taste_engine or getattr(self.ctrl, "taste_engine", None)

        def _worker() -> None:
            for_you: List[TrackMeta] = []
            chart: List[TrackMeta] = []
            src_label = "Deezer Chart"
            try:
                chart = fetch_yandex_chart_tracks(ym_ref, limit=25)
                if chart:
                    src_label = "Noira / Yandex Chart"
                else:
                    chart = fetch_deezer_chart_tracks(limit=25)
                    src_label = "Noira Global Chart"
                for_you = fetch_for_you_tracks(taste_ref, ym_ref, limit=4)
            except Exception:
                pass
            self._data_q.put((for_you, chart, src_label))

        threading.Thread(target=_worker, daemon=True, name="noira-trends-fetch").start()

    def _on_data_ready(self, for_you: List[TrackMeta], chart: List[TrackMeta], source_label: str) -> None:
        self._loading = False
        self._loaded_once = True
        if for_you or chart:
            self._for_you_tracks = list(for_you or [])
            self._chart_tracks = list(chart or [])
            self._save_trends_cache(self._for_you_tracks, self._chart_tracks, source_label)
            self._cover_cache.clear_targets()
            self.status_lbl.setText(f"{source_label} · {len(self._chart_tracks)} треков")
            self._render_for_you()
            self._render_chart()
        elif not self._chart_tracks:
            self.status_lbl.setText("Не удалось загрузить")

    def _render_for_you(self) -> None:
        while self.for_you_row.count() > 1:
            item = self.for_you_row.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

        from noira_music_widgets import _make_rounded_cover_pixmap
        for idx, tr in enumerate(self._for_you_tracks[:4]):
            card = QPushButton()
            card.setCursor(Qt.CursorShape.PointingHandCursor)
            card.setFixedSize(190, 210)
            card.setStyleSheet(
                "QPushButton { background: #0B0B0E; border: 1px solid #18181D; border-radius: 12px; text-align: left; }"
                "QPushButton:hover { background: #121217; border-color: #2A2A35; }"
            )
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 12, 12, 10)
            cl.setSpacing(8)

            cov = QLabel()
            cov.setFixedSize(166, 132)
            cov.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cov.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            if tr.cover_url:
                self._cover_cache.bind_label(tr.cover_url, cov, 132, 10)
            else:
                cov.setPixmap(_make_rounded_cover_pixmap(None, 132, 10))
            cl.addWidget(cov, 0, Qt.AlignmentFlag.AlignCenter)

            tl = QLabel(tr.title or "Без названия")
            tl.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 700; background: transparent; border: none;")
            tl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            al = QLabel(tr.artist_str or (", ".join(tr.artists) if tr.artists else "Исполнитель"))
            al.setStyleSheet("color: #787882; font-size: 12px; background: transparent; border: none;")
            al.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            cl.addWidget(tl)
            cl.addWidget(al)

            card.clicked.connect(lambda _c=False, i=idx: self.ctrl.play_yandex_queue(self._for_you_tracks, i))
            self.for_you_row.insertWidget(self.for_you_row.count() - 1, card)

    def _sync_chart_dl_btn(self, track_id: str, _extra: str = "") -> None:
        for btn in self._row_dl_buttons.get(str(track_id or ""), ()):
            try:
                btn.sync_state()
            except RuntimeError:
                pass

    def _sync_all_chart_dl_btns(self) -> None:
        for btns in self._row_dl_buttons.values():
            for btn in btns:
                try:
                    btn.sync_state()
                except RuntimeError:
                    pass

    def _render_chart(self) -> None:
        self._row_dl_buttons.clear()
        while self.chart_lay.count():
            item = self.chart_lay.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

        from noira_music_widgets import _TrackDownloadButton, _make_rounded_cover_pixmap
        dm = getattr(self.ctrl, "download_manager", None)
        if not self._chart_tracks:
            empty = QLabel("Чарт пока пуст — нажмите кнопку обновления")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color: #71717A; font-size: 13px; padding: 24px; background: transparent; border: none;")
            self.chart_lay.addWidget(empty)
            return

        for idx, tr in enumerate(self._chart_tracks):
            row = QPushButton()
            row.setCursor(Qt.CursorShape.PointingHandCursor)
            row.setFixedHeight(52)
            row.setStyleSheet(
                "QPushButton { background: transparent; border: none; border-radius: 8px; padding: 0 8px; text-align: left; }"
                "QPushButton:hover { background: #14141B; }"
            )
            rl = QHBoxLayout(row)
            rl.setContentsMargins(6, 4, 10, 4)
            rl.setSpacing(12)

            num = QLabel(str(idx + 1))
            num.setFixedWidth(22)
            num.setAlignment(Qt.AlignmentFlag.AlignCenter)
            num.setStyleSheet(
                "color: #FFE600; font-size: 13px; font-weight: 800; background: transparent; border: none;"
                if idx < 3
                else "color: #71717A; font-size: 12px; font-weight: 600; background: transparent; border: none;"
            )
            num.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            rl.addWidget(num)

            cov = QLabel()
            cov.setFixedSize(40, 40)
            cov.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            if tr.cover_url:
                self._cover_cache.bind_label(tr.cover_url, cov, 40, 7)
            else:
                cov.setPixmap(_make_rounded_cover_pixmap(None, 40, 7))
            rl.addWidget(cov)

            txt = QVBoxLayout()
            txt.setContentsMargins(0, 0, 0, 0)
            txt.setSpacing(1)
            t_lbl = QLabel(tr.title or "Без названия")
            t_lbl.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 700; background: transparent; border: none;")
            t_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            a_lbl = QLabel(tr.artist_str or (", ".join(tr.artists) if tr.artists else "Исполнитель"))
            a_lbl.setStyleSheet("color: #787882; font-size: 12px; background: transparent; border: none;")
            a_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            txt.addWidget(t_lbl)
            txt.addWidget(a_lbl)
            rl.addLayout(txt, 1)

            dur = QLabel(_fmt_dur(tr.duration_ms))
            dur.setStyleSheet(
                "color: #71717A; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 11px; background: transparent; border: none;"
            )
            dur.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            rl.addWidget(dur)

            dl_btn = _TrackDownloadButton(
                meta=tr,
                download_manager=dm,
                size=26,
                icon_size=14,
                parent=row,
            )
            self._row_dl_buttons.setdefault(tr.id, []).append(dl_btn)
            rl.addWidget(dl_btn)

            row.clicked.connect(lambda _c=False, i=idx: self.ctrl.play_yandex_queue(self._chart_tracks, i))
            self.chart_lay.addWidget(row)

    def _play_chart_all(self) -> None:
        if self._chart_tracks:
            self.ctrl.play_yandex_queue(self._chart_tracks, 0)

    def shutdown(self) -> None:
        self._cover_cache.clear_targets()
