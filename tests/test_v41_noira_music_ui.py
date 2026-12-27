"""UI-тесты NoiraMusic (Milestone M3) под QT_QPA_PLATFORM=offscreen."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QObject, Qt, Signal
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSlider,
    QStackedWidget,
    QTextEdit,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT_DIR / "Assistant"
for p in (str(ROOT_DIR), str(ASSISTANT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import local_music_player as lmp  # noqa: E402
import music_player_view as mpv  # noqa: E402
import yandex_music_importer as ymi  # noqa: E402
from yandex_music_service import PlaylistMeta, TrackMeta, WaveSettings, YandexTokenStore  # noqa: E402


def _ensure_qt_app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _make_png_bytes(color_hex: str = "#7C3AED") -> bytes:
    img = QImage(32, 32, QImage.Format.Format_RGBA8888)
    img.fill(QColor(color_hex))
    arr = QByteArray()
    buf = QBuffer(arr)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(arr)


def _make_track(idx: int, *, liked: bool = False) -> TrackMeta:
    return TrackMeta(
        id=f"{500 + idx}:{900 + idx}",
        title=f"Neon Track {idx}",
        artists=[f"Synth Artist {idx}"],
        artist_str=f"Synth Artist {idx}",
        album_title=f"Album {idx}",
        duration_ms=215000,
        cover_url=f"https://cdn.example.com/cover_{idx}.png",
        source_type="yandex",
        liked=liked,
        batch_id="batch-ui",
        station_id="user:onyourwave",
        lyrics_available=True,
    )


class _FakeMediaPlayer:
    def __init__(self) -> None:
        self.sources = []
        self.positions = []
        self._source = None

    def setSource(self, url) -> None:
        self._source = url
        self.sources.append(url)

    def source(self):
        return self._source

    def play(self) -> None:
        pass

    def pause(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def setPosition(self, pos: int) -> None:
        self.positions.append(int(pos))


class _FakeAudioOutput:
    def __init__(self) -> None:
        self.volume = 0.75
        self.muted = False

    def setVolume(self, vol: float) -> None:
        self.volume = float(vol)

    def setMuted(self, muted: bool) -> None:
        self.muted = bool(muted)


class _MockYandexMusicService(QObject):
    auth_validated = Signal(bool, str, dict)
    collection_loaded = Signal(bool, list, list, str)
    playlist_tracks_loaded = Signal(str, list, str)
    wave_batch_loaded = Signal(list, str, bool, str, int)
    wave_settings_updated = Signal(bool, object, str)
    track_like_updated = Signal(str, bool, bool)
    lyrics_loaded = Signal(str, str, bool, str)
    cover_ready = Signal(str, bytes)
    stream_url_resolved = Signal(int, str, str, str)
    service_error = Signal(str)

    def __init__(self, token_store: YandexTokenStore, *, authenticated: bool = True) -> None:
        super().__init__()
        self.token_store = token_store
        self._authenticated = authenticated
        self.validate_calls: list[str | None] = []
        self.disconnect_calls = 0
        self.update_settings_calls: list[WaveSettings] = []
        self.start_wave_calls: list[tuple[WaveSettings, int]] = []
        self.resolve_calls: list[tuple[int, str]] = []
        self.cover_requests: list[str] = []
        self.lyrics_requests: list[str] = []
        self.collection_requests = 0
        self.playlist_requests: list[tuple[str, str]] = []
        self.like_calls: list[tuple[str, bool]] = []
        self.feedback_calls: list[dict] = []

    def has_token(self) -> bool:
        return bool(self.token_store.get_token()) if self._authenticated else False

    def is_authenticated(self) -> bool:
        return self._authenticated and self.has_token()

    def get_account_info(self) -> dict:
        return {"name": "Noira Listener", "login": "noira_user"} if self.is_authenticated() else {}

    def validate_token_async(self, token: str | None = None) -> None:
        self.validate_calls.append(token)
        if token:
            self.token_store.set_token(token)
            self._authenticated = True
            self.auth_validated.emit(True, "Подключён аккаунт: Noira Listener", {"name": "Noira Listener"})
        else:
            self._authenticated = False
            self.auth_validated.emit(False, "OAuth-токен Яндекс.Музыки не указан.", {})

    def disconnect(self) -> None:
        self.disconnect_calls += 1
        self._authenticated = False
        self.token_store.clear_token()

    def fetch_collection_async(self) -> None:
        self.collection_requests += 1

    def fetch_playlist_tracks_async(self, owner_uid: str, kind: str) -> None:
        self.playlist_requests.append((owner_uid, kind))

    def start_wave_async(self, wave_settings: WaveSettings | None = None, generation_id: int = 0) -> None:
        self.start_wave_calls.append((wave_settings or WaveSettings(), generation_id))

    def fetch_next_wave_batch_async(self, last_track_id: str, generation_id: int = 0) -> None:
        pass

    def update_wave_settings_async(self, settings: WaveSettings) -> None:
        self.update_settings_calls.append(settings)

    def resolve_stream_url_async(
        self,
        resolve_token: int,
        track_id: str,
        quality: str | None = None,
        force_refresh: bool = False,
    ) -> None:
        self.resolve_calls.append((resolve_token, track_id))

    def send_rotor_feedback_async(
        self,
        feedback_type: str,
        track_id: str = "",
        total_played_seconds: float = 0.0,
        batch_id: str = "",
        station_id: str = "user:onyourwave",
    ) -> None:
        self.feedback_calls.append({"type": feedback_type, "track_id": track_id})

    def toggle_like_async(self, track_id: str, liked: bool) -> None:
        self.like_calls.append((track_id, liked))

    def invalidate_stream_cache(self, track_id: str | None = None) -> None:
        pass

    def preload_covers(self, tracks: list[TrackMeta], max_count: int = 5) -> None:
        pass

    def request_cover_async(self, cover_url: str) -> None:
        self.cover_requests.append(cover_url)

    def fetch_lyrics_async(self, track_id: str) -> None:
        self.lyrics_requests.append(track_id)


def _create_controller(tmp_path: Path, ym_service=None) -> lmp.LocalMusicPlayerController:
    _ensure_qt_app()
    store = lmp.LocalPlaylistStore(store_path=tmp_path / "playlists.json")
    ctrl = lmp.LocalMusicPlayerController(store=store, ym_service=ym_service)
    ctrl._player = _FakeMediaPlayer()
    ctrl._audio_output = _FakeAudioOutput()
    return ctrl


def test_sidebar_tabs_dark_palette_and_no_legacy_mp3_player_labels(tmp_path):
    _ensure_qt_app()
    token_store = YandexTokenStore(config_path=tmp_path / "ym_cfg.json")
    token_store.set_token("y0_test_token_1234")
    ym = _MockYandexMusicService(token_store, authenticated=True)
    ctrl = _create_controller(tmp_path, ym_service=ym)
    view = mpv.NoiraMusicView(controller=ctrl)

    try:
        assert mpv.MusicPlayerView is mpv.NoiraMusicView
        assert view.objectName() == "NoiraMusicView"

        # Проверка тёмной палитры Yandex.Music (#0B0B0F / #121216) в QSS
        qss = view.styleSheet()
        assert "#0B0B0F" in qss
        assert "#121216" in qss
        assert "#7C3AED" in qss

        # Проверка отсутствия старого названия "MP3-плеер" / "MP3-ПЛЕЕР НОИРЫ"
        visible_texts = [w.text() for w in view.findChildren(QLabel)] + [
            w.text() for w in view.findChildren(QPushButton)
        ]
        for txt in visible_texts:
            low = txt.lower()
            assert "mp3-плеер" not in low, f"Found legacy label: {txt}"

        # 4 вкладки сайдбара (кнопка «В диалог» и «Очередь» удалены согласно спецификации)
        nav_wave = view.findChild(QPushButton, "NavTabWave")
        nav_col = view.findChild(QPushButton, "NavTabCollection")
        nav_loc = view.findChild(QPushButton, "NavTabLocal")
        nav_set = view.findChild(QPushButton, "NavTabSettings")
        back_btn = view.findChild(QPushButton, "BackToChatBtn")
        stack = view.findChild(QStackedWidget, "NoiraMusicStack")

        assert all(w is not None for w in (nav_wave, nav_col, nav_loc, nav_set, stack))
        assert back_btn is None
        assert "Моя волна" in nav_wave.text()
        assert "Коллекция" in nav_col.text()
        assert nav_loc.isHidden() is True
        assert nav_set.isHidden() is False

        # BottomPlayerBar скрыт на «Моей волне» (при закрытом тексте), виден на «Коллекции» и «Локальных файлах»
        assert stack.currentWidget().objectName() == "WavePage"
        assert view.bottom_bar.isHidden() is True
        nav_col.click()
        assert stack.currentWidget().objectName() == "CollectionPage"
        assert view.bottom_bar.isHidden() is False
        nav_loc.click()
        assert stack.currentWidget().objectName() == "LocalFilesPage"
        assert view.bottom_bar.isHidden() is False
        nav_set.click()
        assert stack.currentWidget().objectName() == "MusicSettingsPage"
        nav_wave.click()
        assert stack.currentWidget().objectName() == "WavePage"
        assert view.bottom_bar.isHidden() is True
    finally:
        view.shutdown()
        view.close()


def test_bottom_player_bar_controls_cover_and_drawer(tmp_path):
    app = _ensure_qt_app()
    token_store = YandexTokenStore(config_path=tmp_path / "ym_cfg.json")
    token_store.set_token("y0_test_token_1234")
    ym = _MockYandexMusicService(token_store, authenticated=True)
    ctrl = _create_controller(tmp_path, ym_service=ym)
    view = mpv.NoiraMusicView(controller=ctrl)

    try:
        # Проверяем наличие всех контролов BottomPlayerBar
        required_names = [
            ("CoverArtLabel", QLabel),
            ("TrackTitleLabel", QLabel),
            ("TrackArtistLabel", QLabel),
            ("LikeBtn", QPushButton),
            ("DislikeBtn", QPushButton),
            ("ShuffleBtn", QPushButton),
            ("PrevBtn", QPushButton),
            ("PlayPauseBtn", QPushButton),
            ("NextBtn", QPushButton),
            ("RepeatBtn", QPushButton),
            ("SeekSlider", QSlider),
            ("TimePosLabel", QLabel),
            ("TimeDurLabel", QLabel),
            ("MuteBtn", QPushButton),
            ("VolumeSlider", QSlider),
            ("VolumeLabel", QLabel),
            ("DrawerToggleBtn", QPushButton),
        ]
        for obj_name, cls in required_names:
            assert view.findChild(cls, obj_name) is not None, f"Missing {obj_name}"

        drawer = view.findChild(QObject, "QueueLyricsDrawer")
        queue_list = view.findChild(QListWidget, "QueueListWidget")
        lyrics_edit = view.findChild(QTextEdit, "LyricsTextEdit")
        karaoke_w = view.findChild(QObject, "ImmersiveLyricsCanvas")
        drawer_btn = view.findChild(QPushButton, "DrawerToggleBtn")
        cover_lbl = view.findChild(QLabel, "CoverArtLabel")
        title_lbl = view.findChild(QLabel, "TrackTitleLabel")
        artist_lbl = view.findChild(QLabel, "TrackArtistLabel")
        like_btn = view.findChild(QPushButton, "LikeBtn")
        mute_btn = view.findChild(QPushButton, "MuteBtn")
        vol_slider = view.findChild(QSlider, "VolumeSlider")
        vol_lbl = view.findChild(QLabel, "VolumeLabel")

        assert queue_list is None
        assert karaoke_w is not None
        assert "Текст" in drawer_btn.text()
        assert "Очередь" not in drawer_btn.text()
        assert drawer.isHidden() is True
        assert lyrics_edit.toPlainText() == "Текст песни недоступен"

        # Запуск очереди коллекции из 2 треков
        t1 = _make_track(1, liked=False)
        t2 = _make_track(2, liked=True)
        ctrl.play_yandex_queue([t1, t2], start_index=0)
        assert len(ctrl.queue_tracks) == 2
        assert title_lbl.text() == "Neon Track 1"
        assert artist_lbl.text() == "Synth Artist 1"
        assert t1.cover_url in ym.cover_requests

        # Обновление обложки через cover_ready (цветная + ч/б палитра)
        png_bytes = _make_png_bytes("#F59E0B")
        ym.cover_ready.emit(t1.cover_url, png_bytes)
        pix = cover_lbl.pixmap()
        assert pix is not None and not pix.isNull()
        assert pix.width() == 44 and pix.height() == 44

        # Открываем панель Текста и проверяем загрузку текста
        drawer_btn.click()
        assert drawer.isHidden() is False
        assert view.bottom_bar.isHidden() is False
        assert t1.id in ym.lyrics_requests
        ym.lyrics_loaded.emit(t1.id, "Строка 1\nСтрока 2", True, "")
        assert "Строка 1" in lyrics_edit.toPlainText()
        assert len(karaoke_w._lines) == 2

        # Переключение трека на t2 в контроллере -> ошибка загрузки текста -> fallback
        ctrl.play_queue_index(1)
        assert ctrl.current_index == 1
        assert title_lbl.text() == "Neon Track 2"
        ym.lyrics_loaded.emit(t2.id, "", False, "")
        assert lyrics_edit.toPlainText() == "Текст песни недоступен"

        # Mute & Volume
        vol_slider.setValue(40)
        assert ctrl.store.get_volume() == 40
        assert vol_lbl.text() == "40%"
        mute_btn.click()
        assert ctrl.get_muted() is True
        assert mute_btn.isChecked() is True

        # Like toggle
        like_btn.click()
        assert ym.like_calls[-1] == (t2.id, False)
        app.processEvents()
    finally:
        view.shutdown()
        view.close()


def test_wave_hero_animations_tuning_chips_and_settings_quality(tmp_path):
    _ensure_qt_app()
    token_store = YandexTokenStore(config_path=tmp_path / "ym_cfg.json")
    token_store.set_token("y0_test_token_1234")
    ym = _MockYandexMusicService(token_store, authenticated=True)
    ctrl = _create_controller(tmp_path, ym_service=ym)
    view = mpv.NoiraMusicView(controller=ctrl)

    try:
        wave_hero = view.wave_hero
        viz = wave_hero.visualizer
        wave_btn = view.findChild(QPushButton, "WavePlayPauseBtn")

        assert viz.playback_state == "idle"
        assert viz.is_phase_anim_running() is False

        # Запуск волны -> loading
        wave_btn.click()
        assert ctrl.queue_mode == "wave"
        assert viz.playback_state == "loading"
        assert viz.is_phase_anim_running() is True

        # Приход батча и резолв -> playing (ранжировщик MMR может переставить порядок t1/t2)
        gen = ym.start_wave_calls[-1][1]
        t1 = _make_track(10)
        t2 = _make_track(11)
        ym.wave_batch_loaded.emit([t1, t2], "bw1", False, "", gen)
        tok1, resolved_tid = ym.resolve_calls[-1]
        ym.stream_url_resolved.emit(tok1, resolved_tid, "https://cdn.example/10.mp3", "")

        assert viz.playback_state == "playing"
        assert viz.is_phase_anim_running() is True
        assert not wave_btn.icon().isNull()

        # Смена трека -> pulse burst
        wave_hero.trigger_track_change_pulse()
        assert viz.get_pulse_burst() > 0.0

        # Пауза -> paused
        wave_btn.click()
        assert viz.playback_state == "paused"
        assert viz.is_phase_anim_running() is False
        assert not wave_btn.icon().isNull()

        # Левые сферы настроений запускают волну с выбранным тегом, а кнопка Настроить волну удалена
        assert view.findChild(QPushButton, "WaveTuneBtn") is None
        tile_active = view.findChild(QObject, "WaveMixTile_active")
        assert tile_active is not None
        tile_active.clicked.emit("mood_energy", "active")
        assert token_store.get_wave_settings() == WaveSettings(mood_energy="active")

        tile_disc = view.findChild(QObject, "WaveMixTile_discover")
        assert tile_disc is not None
        tile_disc.clicked.emit("diversity", "discover")
        assert token_store.get_wave_settings() == WaveSettings(diversity="discover")

        # Настройки: QualitySelector + TokenLineEdit
        quality_combo = view.findChild(QComboBox, "QualitySelector")
        tok_edit = view.findChild(QLineEdit, "TokenLineEdit")
        show_btn = view.findChild(QPushButton, "TokenShowHideBtn")

        assert tok_edit.echoMode() == QLineEdit.EchoMode.Password
        show_btn.click()
        assert tok_edit.echoMode() == QLineEdit.EchoMode.Normal

        idx_med = quality_combo.findData("medium")
        quality_combo.setCurrentIndex(idx_med)
        assert token_store.get_stream_quality() == "medium"

        idx_low = quality_combo.findData("low")
        quality_combo.setCurrentIndex(idx_low)
        assert token_store.get_stream_quality() == "low"
    finally:
        view.shutdown()
        view.close()


def test_unauthenticated_wave_cta_jumps_to_settings_and_no_ym_service_safe(tmp_path):
    _ensure_qt_app()

    # 1. Без ym_service (None) — инициализация и LocalFiles инвариант не падают
    store = lmp.LocalPlaylistStore(store_path=tmp_path / "local_only.json")
    store.create_playlist("Поток")
    store.add_entries("Поток", [ymi.make_stream_entry("Test Artist - Test Track")])
    ctrl_none = lmp.LocalMusicPlayerController(store=store, ym_service=None)
    ctrl_none._player = _FakeMediaPlayer()
    ctrl_none._audio_output = _FakeAudioOutput()

    view_none = mpv.MusicPlayerView(controller=ctrl_none)
    try:
        # Даже при активной WavePage кнопка dl_offline_btn уже видна (isHidden() is False)
        assert view_none.stack.currentWidget().objectName() == "WavePage"
        assert view_none.dl_offline_btn.isHidden() is False

        # Нажатие Моя волна без сервиса не застревает в loading и показывает CTA
        view_none.findChild(QPushButton, "WavePlayPauseBtn").click()
        assert ctrl_none.playback_status == "idle"
        assert view_none.wave_hero.visualizer.playback_state == "idle"
        banner = view_none.findChild(QObject, "WaveAuthBanner")
        cta_btn = view_none.findChild(QPushButton, "WaveGoSettingsBtn")
        assert banner.isHidden() is False
        cta_btn.click()
        assert view_none.stack.currentWidget().objectName() == "MusicSettingsPage"
    finally:
        view_none.shutdown()
        view_none.close()

    # 2. С неавторизованным ym_service — коллекция и волна предлагают перейти в Настройки
    token_store = YandexTokenStore(config_path=tmp_path / "ym_empty.json")
    ym_unauth = _MockYandexMusicService(token_store, authenticated=False)
    ctrl_unauth = _create_controller(tmp_path, ym_service=ym_unauth)
    view_unauth = mpv.NoiraMusicView(controller=ctrl_unauth)
    try:
        view_unauth.findChild(QPushButton, "WavePlayPauseBtn").click()
        assert ctrl_unauth.playback_status == "idle"
        assert view_unauth.findChild(QObject, "WaveAuthBanner").isHidden() is False

        view_unauth.findChild(QPushButton, "NavTabCollection").click()
        col_banner = view_unauth.findChild(QObject, "CollectionAuthBanner")
        assert col_banner.isHidden() is False
        view_unauth.findChild(QPushButton, "CollectionGoSettingsBtn").click()
        assert view_unauth.stack.currentWidget().objectName() == "MusicSettingsPage"

        # Ввод токена и проверка авторизации через кнопку TokenSaveVerifyBtn
        tok_edit = view_unauth.findChild(QLineEdit, "TokenLineEdit")
        verify_btn = view_unauth.findChild(QPushButton, "TokenSaveVerifyBtn")
        status_lbl = view_unauth.findChild(QLabel, "AuthStatusLabel")
        tok_edit.setText("y0_new_valid_token")
        verify_btn.click()
        assert "Noira Listener" in status_lbl.text()
        assert view_unauth.findChild(QObject, "WaveAuthBanner").isHidden() is True
    finally:
        view_unauth.shutdown()
        view_unauth.close()


def test_collection_tab_double_click_starts_playback(tmp_path):
    _ensure_qt_app()
    token_store = YandexTokenStore(config_path=tmp_path / "ym_col.json")
    token_store.set_token("y0_col_token")
    ym = _MockYandexMusicService(token_store, authenticated=True)
    ctrl = _create_controller(tmp_path, ym_service=ym)
    view = mpv.NoiraMusicView(controller=ctrl)

    try:
        t1 = _make_track(21, liked=True)
        t2 = _make_track(22, liked=True)
        pl = PlaylistMeta(kind="101", owner_uid="42", title="Вечерний микс", track_count=2)
        ym.collection_loaded.emit(True, [t1, t2], [pl], "")
        view.switch_tab(view.TAB_COLLECTION, animate=False)
        view.collection_tab.open_playlist_key("__likes__")

        likes_list = view.findChild(QListWidget, "LikesListWidget")
        assert likes_list.count() == 2
        likes_list.setCurrentRow(1)
        likes_list.itemDoubleClicked.emit(likes_list.item(1))

        assert ctrl.queue_mode == "collection"
        assert ctrl.current_index == 1
        assert ym.resolve_calls[-1][1] == t2.id
    finally:
        view.shutdown()
        view.close()


def test_animated_nav_switch_and_oauth_guide_url_extraction(tmp_path):
    app = _ensure_qt_app()
    from chat_widgets import AnimatedStackedWidget
    from noira_music_widgets import extract_yandex_oauth_token

    assert extract_yandex_oauth_token("y0_plain_token") == "y0_plain_token"
    assert (
        extract_yandex_oauth_token(
            "https://oauth.yandex.ru/verification_code#access_token=y0_AgAAAA123&token_type=bearer&expires_in=31536000"
        )
        == "y0_AgAAAA123"
    )
    assert extract_yandex_oauth_token("OAuth y0_header_tok") == "y0_header_tok"

    token_store = YandexTokenStore(config_path=tmp_path / "ym_anim.json")
    ym = _MockYandexMusicService(token_store, authenticated=False)
    ctrl = _create_controller(tmp_path, ym_service=ym)
    view = mpv.NoiraMusicView(controller=ctrl)

    try:
        assert isinstance(view.stack, AnimatedStackedWidget)
        assert hasattr(view, "_nav_indicator")
        view.resize(980, 680)
        view.show()
        app.processEvents()

        view.findChild(QPushButton, "NavTabSettings").click()
        app.processEvents()
        assert view.stack.currentIndex() == view.TAB_SETTINGS
        assert view.findChild(QPushButton, "OpenOAuthPageBtn") is not None
        assert view.findChild(QPushButton, "CopyOAuthUrlBtn") is not None

        tok_edit = view.findChild(QLineEdit, "TokenLineEdit")
        verify_btn = view.findChild(QPushButton, "TokenSaveVerifyBtn")
        tok_edit.setText("https://oauth.yandex.ru/verification_code#access_token=y0_FromRedirect&expires_in=100")
        verify_btn.click()
        assert ym.validate_calls[-1] == "y0_FromRedirect"
        assert tok_edit.text() == "y0_FromRedirect"
    finally:
        view.shutdown()
        view.close()

