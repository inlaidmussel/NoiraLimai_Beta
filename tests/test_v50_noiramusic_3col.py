"""Tests for NoiraMusic 3-column pure OLED Yandex Music replica."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
ASSISTANT = ROOT / "Assistant"
for p in (str(ROOT), str(ASSISTANT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_noiramusic_3column_layout_and_sidebar_items(qapp):
    from music_player_view import NoiraMusicView
    from music_yandex_shell import WaveArcWheel

    view = NoiraMusicView()
    assert view.sidebar.width() == 235
    assert isinstance(view.wave_arc_wheel, WaveArcWheel)
    assert view.wave_arc_wheel.width() == 340
    assert len(view._nav_buttons) == 4

    # Clean 4 primary menu items (removed Concerts, Podcasts, Kids)
    labels = [b.text().strip() for b in view._nav_buttons]
    assert labels == [
        "Поиск",
        "Моя волна",
        "Для вас и Тренды",
        "Коллекция",
    ]

    # Sidebar lower list has dedicated Likes & Daily Playlist buttons
    likes_btn = view.findChild(QPushButton, "SidebarLikesBtn")
    daily_btn = view.findChild(QPushButton, "SidebarDailyBtn")
    assert likes_btn is not None
    assert daily_btn is not None

    # Clicking Daily Playlist routes straight to Collection -> __daily__
    daily_btn.click()
    assert view.stack.currentIndex() == view.TAB_COLLECTION
    assert view.collection_tab._active_playlist_key == "__daily__"
    assert view.collection_tab.detail_title_lbl.text() == "Плейлист дня"

    # Clicking Likes routes straight to Collection -> __likes__
    likes_btn.click()
    assert view.stack.currentIndex() == view.TAB_COLLECTION
    assert view.collection_tab._active_playlist_key == "__likes__"
    assert view.collection_tab.detail_title_lbl.text() == "Мне нравится"

    # WaveArcWheel visible on TAB_WAVE, hidden on other tabs (including TAB_TRENDS)
    view.switch_tab(view.TAB_WAVE, animate=False)
    assert view.wave_arc_wheel.isHidden() is False
    view.switch_tab(view.TAB_TRENDS, animate=False)
    assert view.wave_arc_wheel.isHidden() is True
    view.switch_tab(view.TAB_SEARCH, animate=False)
    assert view.wave_arc_wheel.isHidden() is True
    view.switch_tab(view.TAB_COLLECTION, animate=False)
    assert view.wave_arc_wheel.isHidden() is True

    # Settings gear is visible next to profile; Local & Wrapped stay hidden
    st_btn = view.findChild(QPushButton, "NavTabSettings")
    assert st_btn is not None
    assert st_btn.isHidden() is False
    for name in ("NavTabLocal", "NavTabWrapped"):
        ub = view.findChild(QPushButton, name)
        assert ub is not None
        assert ub.isHidden() is True

    # Profile + Plus badge exist
    assert view._profile_name_lbl is not None
    assert view._plus_badge is not None
    view.shutdown()


def test_wave_arc_wheel_infinite_cyclic_and_shapes(qapp):
    from music_yandex_shell import WaveArcWheel

    wheel = WaveArcWheel()
    n = len(wheel.items())
    assert n >= 8

    # Distinct expressive silhouettes present (no hardcoded fake artists on clean start)
    shapes = {it.shape for it in wheel.items()}
    assert {"splash", "crystal", "notes", "star4", "heart", "bolt", "monogram", "burst"}.issubset(shapes)
    assert all(it.title not in ("Macan", "Кино", "Три дня дождя", "Miyagi & Эндшпиль") for it in wheel.items())

    # Unbounded scroll_pos wraps cyclically in both directions
    wheel.scroll_pos = float(n * 3 + 2.25)
    wheel._target_pos = wheel.scroll_pos
    for i in range(n):
        d = wheel._cyclic_delta(i, wheel.scroll_pos)
        assert -n / 2.0 <= d <= n / 2.0

    wheel.scroll_pos = float(-n * 2 - 1.5)
    wheel._target_pos = wheel.scroll_pos
    for i in range(n):
        d = wheel._cyclic_delta(i, wheel.scroll_pos)
        assert -n / 2.0 <= d <= n / 2.0

    # Shortest-path selection wraps smoothly across boundary (0 <-> n-1)
    wheel.scroll_pos = 0.0
    wheel._select_index(n - 1, emit_signal=False)
    assert abs(wheel._target_pos - (-1.0)) < 1e-6
    assert wheel.active_item().id == wheel.items()[n - 1].id


def test_wave_hero_1to1_geometry_and_yellow_play(qapp):
    from music_player_view import NoiraMusicView

    view = NoiraMusicView()
    view.resize(1360, 780)
    view.show()
    view.switch_tab(view.TAB_WAVE, animate=False)
    qapp.processEvents()

    wh = view.wave_hero
    assert wh.wave_play_btn.width() == 54
    assert wh.wave_play_btn.height() == 54
    assert wh.wave_play_btn.text() == ""
    assert wh.hero_cover_lbl.width() == 76
    assert wh.hero_cover_lbl.height() == 76
    assert wh.hero_progress_pill.width() == 390
    assert wh.hero_progress_pill.height() == 46
    assert wh.volume_popover.CAPSULE_W == 34
    assert wh.volume_popover.CAPSULE_H == 180
    assert view._brand_line1_lbl.text() == "Noira"
    assert view._brand_line2_lbl.text() == "Music"
    assert view._plus_badge._text == "✦ Noira Pro"
    wh._on_audio_cache_status("Кэш: 1/3 впереди")
    assert "Noira Music" in wh.stream_cache_lbl.text()
    assert "Яндекс Музыка" not in wh.stream_cache_lbl.text()
    assert wh._mode_row_wrap.isHidden() is True
    assert view.stack.styleSheet().strip().startswith("QStackedWidget")
    view.shutdown()


def test_artist_avatar_loader_normalize_and_circular_crop(qapp, tmp_path):
    from PySide6.QtGui import QColor, QPixmap
    from artist_avatar_loader import ArtistAvatarLoader, normalize_cover_url
    from music_yandex_shell import make_circular_avatar_pixmap

    assert normalize_cover_url("avatars.yandex.net/get-music-content/123/abc/%%", "200x200") == (
        "https://avatars.yandex.net/get-music-content/123/abc/200x200"
    )
    assert normalize_cover_url("//cdn.example.com/a/%%", "400x400") == "https://cdn.example.com/a/400x400"

    loader = ArtistAvatarLoader(cache_dir=tmp_path)
    assert loader.get_cached("NonExistentArtistXYZ") is None

    # Circular center-crop returns exact square transparent-corner QPixmap
    src = QPixmap(120, 80)
    src.fill(QColor("#8B5CF6"))
    circ = make_circular_avatar_pixmap(src, 60)
    assert circ.width() == 60 and circ.height() == 60
    assert circ.toImage().pixelColor(0, 0).alpha() == 0
    assert circ.toImage().pixelColor(30, 30).alpha() == 255


def test_wave_arc_wheel_types_artist_merge_and_eventbus(qapp):
    from core.event_bus import get_event_bus
    from music_player_view import NoiraMusicView

    view = NoiraMusicView()
    wheel = view.wave_arc_wheel

    # Merge real artists so all 4 visual types (organic, artist, preset, burst) and circle shape are present
    wheel.merge_artist_items([("Test Artist", None, ""), ("Second Artist", None, "")])
    kinds = {it.kind for it in wheel.items()}
    assert {"organic", "artist", "preset", "burst"}.issubset(kinds)
    assert "circle" in {it.shape for it in wheel.items()}

    # EventBus receives wave_selected when activating an item
    events = []
    bus = get_event_bus()
    unsub = bus.subscribe("music.wave_selected", lambda ev, pl: events.append((ev, pl)))
    try:
        wheel._select_index(0, emit_signal=True)
        qapp.processEvents()
        assert events and events[0][0] == "music.wave_selected"
        assert events[0][1]["title"] == wheel.items()[0].title
    finally:
        unsub()
    view.shutdown()
