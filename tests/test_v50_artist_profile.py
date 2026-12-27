import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

ASSISTANT_DIR = Path(__file__).resolve().parent.parent / "Assistant"
if str(ASSISTANT_DIR) not in sys.path:
    sys.path.insert(0, str(ASSISTANT_DIR))

from music_player_controller import MusicPlayerController
from music_player_view import NoiraMusicView
from music_search_service import ArtistAlbumMeta, ArtistCatalogService
from noira_music_widgets import ArtistProfileView, ClickableArtistLabel
from yandex_music_service import TrackMeta


def _app() -> QApplication:
    app = QApplication.instance()
    return app if app is not None else QApplication([])


def test_clickable_artist_label_splits_multiple_artists():
    _app()
    lbl = ClickableArtistLabel("Artist One, Artist Two")
    clicked = []
    lbl.artist_clicked.connect(clicked.append)
    lbl.linkActivated.emit("artist:Artist One")
    lbl.linkActivated.emit("artist:Artist Two")
    assert clicked == ["Artist One", "Artist Two"]


def test_artist_profile_view_navigation_and_catalog_render(monkeypatch):
    _app()
    ctrl = MusicPlayerController(store=None, ym_service=None)
    view = NoiraMusicView(controller=ctrl)

    # Перехватываем реальный сетевой запрос в тесте
    monkeypatch.setattr(view.artist_service, "load_artist", lambda name: 777)

    # Проверка: все ключевые экраны имеют ClickableArtistLabel
    assert isinstance(view.wave_hero.hero_artist_lbl, ClickableArtistLabel)
    assert isinstance(view.bottom_bar.artist_lbl, ClickableArtistLabel)
    assert isinstance(view.drawer.artist_lbl, ClickableArtistLabel)

    # Открытие профиля артиста через WaveHeroWidget
    view.wave_hero.artist_clicked.emit("ROAR")
    assert view.stack.currentIndex() == view.TAB_ARTIST
    assert view.artist_tab.name_lbl.text() == "ROAR"

    # Эмулируем загрузку дискографии
    tracks = [
        TrackMeta(id=f"r{i}", title=f"Song {i}", artists=["ROAR"], artist_str="ROAR", duration_ms=150000, source_type="yandex")
        for i in range(1, 4)
    ]
    albums = [ArtistAlbumMeta(id="alb1", title="I Can't Handle Change", year="2010", track_count=6)]
    view.artist_tab._active_gen = 777
    view.artist_tab._on_catalog_loaded(777, {"name": "ROAR", "photo_url": "", "tracks": tracks, "albums": albums})

    assert len(view.artist_tab._all_tracks) == 3
    assert view.artist_tab.albums_section.isHidden() is False
    assert "Треков: 3" in view.artist_tab.status_lbl.text()

    # Клик «Назад» возвращает на прошлую вкладку
    view.artist_tab.back_btn.click()
    assert view.stack.currentIndex() == view.TAB_WAVE

    view.shutdown()
    ctrl.ducking.stop_monitoring()
