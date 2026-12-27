"""Вкладки настроек и локальных файлов, диалог импорта и фоновые воркеры Яндекс.Музыки."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import (
    Any,
    Dict,
    List,
    Optional,
    Tuple,
)

from PySide6.QtCore import (
    QSize,
    Qt,
    QThread,
    QUrl,
    Signal,
)
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from smooth_scroll import SmoothScrollArea
from ui_theme import (
    SVG_CHECK,
    SVG_COPY,
    SVG_DOWNLOAD,
    SVG_EYE,
    SVG_EYE_OFF,
    SVG_GLOBE,
    SVG_INFO,
    SVG_MUSIC,
    SVG_TRASH,
    create_svg_icon,
)
from yandex_music_importer import (
    download_track_to_mp3,
    fetch_yandex_playlist,
    get_track_display_title,
    has_yandex_session,
    is_stream_entry,
    make_stream_entry,
    open_yandex_login_window,
    parse_stream_entry,
)
from youtube_downloader import get_downloaded_youtube_dir

from .common import YANDEX_OAUTH_URL, extract_yandex_oauth_token


class YandexLoginWorker(QThread):
    result_ready = Signal(bool, str)

    def run(self) -> None:
        ok, msg = open_yandex_login_window()
        self.result_ready.emit(ok, msg)


class YandexPlaylistFetchWorker(QThread):
    result_ready = Signal(object)

    def __init__(self, url: str, parent=None) -> None:
        super().__init__(parent)
        self.url = url

    def run(self) -> None:
        res = fetch_yandex_playlist(self.url)
        self.result_ready.emit(res)


class PlaylistOfflineDownloadWorker(QThread):
    progress_changed = Signal(int, int, str)  # (done, total, current_title)
    track_downloaded = Signal(str, int, str)  # (playlist_name, index, local_mp3_path)
    finished_summary = Signal(int, int, str)  # (saved_cnt, total_cnt, playlist_name)

    def __init__(self, playlist_name: str, items: List[tuple], dest_dir: Path, parent=None) -> None:
        super().__init__(parent)
        self.playlist_name = playlist_name
        self.items = items
        self.dest_dir = dest_dir
        self.cancel_event = threading.Event()

    def stop(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        saved = 0
        total = len(self.items)
        for pos, (idx, entry) in enumerate(self.items):
            if self.cancel_event.is_set():
                break
            meta = parse_stream_entry(entry)
            title = meta["title"]
            query = meta["q"] or title
            self.progress_changed.emit(pos, total, title)
            ok, mp3_path, _err = download_track_to_mp3(
                title, query, self.dest_dir, cancel_event=self.cancel_event
            )
            if ok and mp3_path:
                saved += 1
                self.track_downloaded.emit(self.playlist_name, idx, mp3_path)
        self.finished_summary.emit(saved, total, self.playlist_name)


class YandexMusicImportDialog(QDialog):
    """Диалог быстрого импорта плейлиста или альбома Яндекс.Музыки по URL."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Импорт из Яндекс.Музыки")
        self.setFixedWidth(520)
        self.setStyleSheet("background-color: #0B0B0F; color: #F8FAFC;")
        self.imported_payload: Optional[Dict[str, Any]] = None
        self._fetch_worker: Optional[YandexPlaylistFetchWorker] = None
        self._login_worker: Optional[YandexLoginWorker] = None
        self._build_ui()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        hdr = QLabel("Импорт плейлиста / альбома Яндекс.Музыки")
        hdr.setStyleSheet("font-size: 15px; font-weight: 700; color: #F4F4F5;")
        lay.addWidget(hdr)

        sub = QLabel(
            "Вставьте ссылку на плейлист или альбом (например, https://music.yandex.ru/users/.../playlists/...). "
            "Треки добавятся за секунду в потоковом режиме — при желании их можно скачать в MP3."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("font-size: 11px; color: #94A3B8;")
        lay.addWidget(sub)

        inp_css = (
            "QLineEdit { background: #121216; border: 1px solid rgba(255,255,255,0.12); border-radius: 10px; "
            "color: #F8FAFC; padding: 8px 10px; font-size: 12px; }"
            "QLineEdit:focus { border-color: #A855F7; }"
        )
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://music.yandex.ru/users/.../playlists/...")
        self.url_edit.setStyleSheet(inp_css)
        lay.addWidget(self.url_edit)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Название плейлиста (необязательно — подтянется автоматически)")
        self.name_edit.setStyleSheet(inp_css)
        lay.addWidget(self.name_edit)

        self.autoplay_chk = QCheckBox("Сразу начать воспроизведение после импорта")
        self.autoplay_chk.setChecked(True)
        self.autoplay_chk.setStyleSheet("color: #CBD5E1; font-size: 12px;")
        lay.addWidget(self.autoplay_chk)

        self.status_lbl = QLabel(
            "Сессия Яндекса сохранена (доступны закрытые плейлисты)"
            if has_yandex_session()
            else "Публичные плейлисты импортируются без входа"
        )
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet("color: #A855F7; font-size: 11px;")
        lay.addWidget(self.status_lbl)

        btn_css = (
            "QPushButton { background: #191922; border: 1px solid rgba(255,255,255,0.10); border-radius: 10px; "
            "color: #E2E8F0; font-size: 12px; font-weight: 600; padding: 7px 12px; }"
            "QPushButton:hover { border-color: #A855F7; color: #FFFFFF; }"
        )
        row = QHBoxLayout()
        row.setSpacing(8)

        self.login_btn = QPushButton(" Войти в Яндекс (для закрытых)")
        self.login_btn.setIcon(create_svg_icon(SVG_GLOBE, "#E4E4E7", "#FFFFFF", 14))
        self.login_btn.setIconSize(QSize(14, 14))
        self.login_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.login_btn.setStyleSheet(btn_css)
        self.login_btn.clicked.connect(self._on_login_clicked)
        row.addWidget(self.login_btn)
        row.addStretch()

        self.cancel_btn = QPushButton("Отмена")
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.setStyleSheet(btn_css)
        self.cancel_btn.clicked.connect(self.reject)
        row.addWidget(self.cancel_btn)

        self.import_btn = QPushButton("Импортировать")
        self.import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.import_btn.setStyleSheet(
            "QPushButton { background: #7C3AED; border: none; border-radius: 10px; "
            "color: #FFFFFF; font-size: 12px; font-weight: 700; padding: 7px 16px; }"
            "QPushButton:hover { background: #A855F7; }"
            "QPushButton:disabled { background: #262633; color: #64748B; }"
        )
        self.import_btn.clicked.connect(self._on_import_clicked)
        row.addWidget(self.import_btn)
        lay.addLayout(row)

    def _on_login_clicked(self) -> None:
        self.login_btn.setEnabled(False)
        self.import_btn.setEnabled(False)
        self.status_lbl.setText("Откройте вход в Яндекс в появившемся окне Chrome и закройте его после авторизации...")
        self._login_worker = YandexLoginWorker(self)
        self._login_worker.result_ready.connect(self._on_login_done)
        self._login_worker.start()

    def _on_login_done(self, ok: bool, msg: str) -> None:
        self.login_btn.setEnabled(True)
        self.import_btn.setEnabled(True)
        self.status_lbl.setStyleSheet("color: #34D399; font-size: 11px;" if ok else "color: #FBBF24; font-size: 11px;")
        self.status_lbl.setText(msg)

    def _on_import_clicked(self) -> None:
        url = self.url_edit.text().strip()
        if not url:
            self.status_lbl.setStyleSheet("color: #F87171; font-size: 11px;")
            self.status_lbl.setText("Вставьте ссылку на плейлист или альбом Яндекс.Музыки.")
            return
        self.import_btn.setEnabled(False)
        self.login_btn.setEnabled(False)
        self.status_lbl.setStyleSheet("color: #A855F7; font-size: 11px;")
        self.status_lbl.setText("Загружаю список треков из Яндекс.Музыки...")
        self._fetch_worker = YandexPlaylistFetchWorker(url, self)
        self._fetch_worker.result_ready.connect(self._on_fetch_done)
        self._fetch_worker.start()

    def _on_fetch_done(self, res: Any) -> None:
        self.import_btn.setEnabled(True)
        self.login_btn.setEnabled(True)
        if not isinstance(res, dict) or not res.get("ok"):
            err = (res or {}).get("error") or "Не удалось загрузить плейлист."
            self.status_lbl.setStyleSheet("color: #FBBF24; font-size: 11px;")
            self.status_lbl.setText(err)
            return
        custom_name = self.name_edit.text().strip()
        res["chosen_name"] = custom_name or str(res.get("title") or "Яндекс.Музыка")
        res["source_url"] = self.url_edit.text().strip()
        res["autoplay"] = bool(self.autoplay_chk.isChecked())
        self.imported_payload = res
        self.accept()

    def closeEvent(self, event) -> None:
        for w in (self._fetch_worker, self._login_worker):
            if w is not None and w.isRunning():
                w.wait(500)
        super().closeEvent(event)


class LocalFilesTabWidget(QWidget):
    """Раздел «Локальные файлы»: локальные плейлисты, импорт из downloaded_youtube и ymstream://."""

    toast_requested = Signal(str, str, str)

    def __init__(self, controller: Any, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("LocalFilesPage")
        self.ctrl = controller
        self._dl_worker: Optional[PlaylistOfflineDownloadWorker] = None
        self._build_ui()
        self.refresh_playlists()
        self.refresh_tracks()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 14)
        root.setSpacing(12)

        hdr = QLabel("Локальные файлы и плейлисты")
        hdr.setStyleSheet("font-size: 22px; font-weight: 800; color: #F8FAFC;")
        root.addWidget(hdr)

        split = QHBoxLayout()
        split.setSpacing(14)

        # Левая карточка: плейлисты
        pl_card = QFrame()
        pl_card.setFixedWidth(270)
        pl_card.setProperty("class", "noira-card")
        pl_lay = QVBoxLayout(pl_card)
        pl_lay.setContentsMargins(14, 14, 14, 14)
        pl_lay.setSpacing(10)

        pl_hdr = QLabel("ПЛЕЙЛИСТЫ")
        pl_hdr.setStyleSheet("color: #A855F7; font-size: 11px; font-weight: 800;")
        pl_lay.addWidget(pl_hdr)

        self.playlists_list = QListWidget()
        self.playlists_list.setObjectName("LocalPlaylistsList")
        self.playlists_list.setProperty("class", "noira-list")
        self.playlists_list.currentItemChanged.connect(self._on_playlist_selected)
        pl_lay.addWidget(self.playlists_list, 1)

        pl_btns = QHBoxLayout()
        pl_btns.setSpacing(6)
        new_btn = QPushButton("+ Создать")
        new_btn.setProperty("class", "noira-secondary-btn")
        new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        new_btn.clicked.connect(self._create_playlist)
        pl_btns.addWidget(new_btn)

        del_btn = QPushButton(" Удалить")
        del_btn.setProperty("class", "noira-secondary-btn")
        del_btn.setIcon(create_svg_icon(SVG_TRASH, "#E4E4E7", "#EF4444", 13))
        del_btn.setIconSize(QSize(13, 13))
        del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        del_btn.clicked.connect(self._delete_playlist)
        pl_btns.addWidget(del_btn)
        pl_lay.addLayout(pl_btns)

        yt_btn = QPushButton(" Импорт из downloaded_youtube")
        yt_btn.setProperty("class", "noira-secondary-btn")
        yt_btn.setIcon(create_svg_icon(SVG_DOWNLOAD, "#E4E4E7", "#FFFFFF", 13))
        yt_btn.setIconSize(QSize(13, 13))
        yt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        yt_btn.clicked.connect(self._import_from_downloaded_youtube)
        pl_lay.addWidget(yt_btn)

        self.ym_import_btn = QPushButton(" Импорт по ссылке Яндекс.Музыки")
        self.ym_import_btn.setObjectName("LocalYmImportBtn")
        self.ym_import_btn.setProperty("class", "noira-primary-btn")
        self.ym_import_btn.setIcon(create_svg_icon(SVG_MUSIC, "#FFFFFF", "#FFFFFF", 13))
        self.ym_import_btn.setIconSize(QSize(13, 13))
        self.ym_import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ym_import_btn.setToolTip("Быстрый потоковый импорт плейлиста Яндекс.Музыки по ссылке")
        self.ym_import_btn.clicked.connect(self._open_yandex_import_dialog)
        pl_lay.addWidget(self.ym_import_btn)

        split.addWidget(pl_card)

        # Правая карточка: треки
        tr_card = QFrame()
        tr_card.setProperty("class", "noira-card")
        tr_lay = QVBoxLayout(tr_card)
        tr_lay.setContentsMargins(16, 14, 16, 14)
        tr_lay.setSpacing(10)

        tr_top = QHBoxLayout()
        tr_top.setSpacing(8)
        self.tr_hdr_lbl = QLabel("ТРЕКИ")
        self.tr_hdr_lbl.setStyleSheet("color: #A855F7; font-size: 11px; font-weight: 800;")
        tr_top.addWidget(self.tr_hdr_lbl)
        tr_top.addStretch()

        self.dl_offline_btn = QPushButton(" Скачать в MP3")
        self.dl_offline_btn.setObjectName("LocalDownloadOfflineBtn")
        self.dl_offline_btn.setProperty("class", "noira-secondary-btn")
        self.dl_offline_btn.setIcon(create_svg_icon(SVG_DOWNLOAD, "#E4E4E7", "#FFFFFF", 13))
        self.dl_offline_btn.setIconSize(QSize(13, 13))
        self.dl_offline_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dl_offline_btn.setToolTip("Скачать потоковые треки этого плейлиста в локальные MP3 для работы оффлайн")
        self.dl_offline_btn.setVisible(False)
        self.dl_offline_btn.clicked.connect(self._on_download_offline_clicked)
        tr_top.addWidget(self.dl_offline_btn)

        add_files_btn = QPushButton("+ Добавить MP3")
        add_files_btn.setProperty("class", "noira-secondary-btn")
        add_files_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_files_btn.clicked.connect(self._add_files)
        tr_top.addWidget(add_files_btn)

        add_dir_btn = QPushButton("+ Папку")
        add_dir_btn.setProperty("class", "noira-secondary-btn")
        add_dir_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_dir_btn.clicked.connect(self._add_folder)
        tr_top.addWidget(add_dir_btn)

        rem_btn = QPushButton("Убрать трек")
        rem_btn.setProperty("class", "noira-secondary-btn")
        rem_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        rem_btn.clicked.connect(self._remove_selected_track)
        tr_top.addWidget(rem_btn)
        tr_lay.addLayout(tr_top)

        self.tracks_list = QListWidget()
        self.tracks_list.setObjectName("LocalTracksList")
        self.tracks_list.setProperty("class", "noira-list")
        self.tracks_list.itemDoubleClicked.connect(self._on_track_double_clicked)
        tr_lay.addWidget(self.tracks_list, 1)

        split.addWidget(tr_card, 1)
        root.addLayout(split, 1)

    def refresh_playlists(self) -> None:
        self.playlists_list.blockSignals(True)
        self.playlists_list.clear()
        active = self.ctrl.store.get_active_playlist()
        selected_row = 0
        for idx, name in enumerate(self.ctrl.store.list_playlist_names()):
            cnt = len(self.ctrl.store.get_tracks(name))
            it = QListWidgetItem(f"{name} ({cnt})")
            it.setIcon(create_svg_icon(SVG_MUSIC, "#8B5CF6", "#FFFFFF", 14))
            it.setData(Qt.ItemDataRole.UserRole, name)
            self.playlists_list.addItem(it)
            if name == active:
                selected_row = idx
        if self.playlists_list.count() > 0:
            self.playlists_list.setCurrentRow(selected_row)
        self.playlists_list.blockSignals(False)

    def refresh_tracks(self) -> None:
        self.tracks_list.clear()
        active = self.ctrl.store.get_active_playlist()
        tracks = self.ctrl.store.get_tracks(active)
        self.tr_hdr_lbl.setText(f"ПЛЕЙЛИСТ «{active.upper()}» • {len(tracks)} ТРЕКОВ")
        cur_p = self.ctrl.current_track_path() if self.ctrl.queue_mode == "local" else ""
        stream_cnt = 0
        for i, p_str in enumerate(tracks):
            disp = get_track_display_title(p_str)
            is_stream = is_stream_entry(p_str)
            if is_stream:
                stream_cnt += 1
            badge = " [Поток]" if is_stream else ""
            prefix = "> " if p_str == cur_p else f"{i + 1}. "
            it = QListWidgetItem(f"{prefix}{disp}{badge}")
            it.setToolTip(parse_stream_entry(p_str)["q"] if is_stream else p_str)
            it.setData(Qt.ItemDataRole.UserRole, p_str)
            self.tracks_list.addItem(it)

        if self._dl_worker is not None and self._dl_worker.isRunning():
            self.dl_offline_btn.setVisible(True)
        else:
            self.dl_offline_btn.setVisible(stream_cnt > 0)
            if stream_cnt > 0:
                self.dl_offline_btn.setText(f" Скачать в MP3 ({stream_cnt})")

    def add_external_files(self, paths: List[str]) -> None:
        active = self.ctrl.store.get_active_playlist() or "Избранное"
        added = self.ctrl.store.add_files(active, paths)
        if added:
            self.refresh_playlists()
            self.refresh_tracks()
            self.toast_requested.emit("NoiraMusic обновлён", f"Добавлено треков в «{active}»: {added}", SVG_CHECK)

    def _on_playlist_selected(self, cur: Optional[QListWidgetItem], _prev) -> None:
        if cur is None:
            return
        name = cur.data(Qt.ItemDataRole.UserRole)
        if name:
            self.ctrl.store.set_active_playlist(str(name))
            self.refresh_tracks()

    def _create_playlist(self) -> None:
        name, ok = QInputDialog.getText(self, "Новый плейлист", "Введите название плейлиста:")
        if ok and name.strip():
            created, msg = self.ctrl.store.create_playlist(name.strip())
            self.refresh_playlists()
            self.refresh_tracks()
            self.toast_requested.emit("Плейлисты", msg, SVG_CHECK if created else SVG_INFO)

    def _delete_playlist(self) -> None:
        active = self.ctrl.store.get_active_playlist()
        if not active:
            return
        ok, msg = self.ctrl.store.delete_playlist(active)
        self.refresh_playlists()
        self.refresh_tracks()
        self.toast_requested.emit("Плейлисты", msg, SVG_CHECK if ok else SVG_INFO)

    def _import_from_downloaded_youtube(self) -> None:
        active = self.ctrl.store.get_active_playlist() or "Избранное"
        yt_dir = get_downloaded_youtube_dir()
        added = self.ctrl.store.add_folder(active, str(yt_dir), recursive=False)
        self.refresh_playlists()
        self.refresh_tracks()
        self.toast_requested.emit(
            "Импорт из YouTube",
            f"Добавлено {added} аудиофайлов в «{active}»." if added else "Новых MP3 в downloaded_youtube не найдено.",
            SVG_CHECK if added else SVG_INFO,
        )

    def _open_yandex_import_dialog(self) -> None:
        dlg = YandexMusicImportDialog(parent=self.window())
        if dlg.exec() and dlg.imported_payload:
            payload = dlg.imported_payload
            pl_name = str(payload.get("chosen_name") or "Яндекс.Музыка").strip()
            raw_tracks = payload.get("tracks") or []
            src_url = str(payload.get("source_url") or "")
            entries = [
                make_stream_entry(t["title"], t.get("query") or t["title"], src_url)
                for t in raw_tracks
                if t.get("title")
            ]
            self.ctrl.store.create_playlist(pl_name)
            added = self.ctrl.store.add_entries(pl_name, entries)
            self.ctrl.store.set_active_playlist(pl_name)
            if src_url:
                self.ctrl.store.set_playlist_source(pl_name, src_url)
            self.refresh_playlists()
            self.refresh_tracks()
            self.toast_requested.emit(
                "Яндекс.Музыка импортирована",
                f"Плейлист «{pl_name}»: добавлено {added} треков (всего {len(entries)}).",
                SVG_CHECK if added else SVG_INFO,
            )
            if payload.get("autoplay") and len(self.ctrl.store.get_tracks(pl_name)) > 0:
                self.ctrl.play_index(0)

    def _on_download_offline_clicked(self) -> None:
        if self._dl_worker is not None and self._dl_worker.isRunning():
            self._dl_worker.stop()
            self.dl_offline_btn.setText(" Останавливаю...")
            return

        active = self.ctrl.store.get_active_playlist()
        tracks = self.ctrl.store.get_tracks(active)
        pending = [(idx, e) for idx, e in enumerate(tracks) if is_stream_entry(e)]
        if not pending:
            return

        safe_dir_name = "".join(c if c.isalnum() or c in " _-" else "_" for c in active).strip() or "YandexMusic"
        dest_dir = get_downloaded_youtube_dir() / safe_dir_name
        self._dl_worker = PlaylistOfflineDownloadWorker(active, pending, dest_dir, self)
        self._dl_worker.progress_changed.connect(
            lambda done, tot, _title: self.dl_offline_btn.setText(f" Стоп ({done + 1}/{tot})")
        )
        self._dl_worker.track_downloaded.connect(self._on_offline_track_downloaded)
        self._dl_worker.finished_summary.connect(self._on_offline_download_finished)
        self.dl_offline_btn.setText(f" Стоп (0/{len(pending)})")
        self._dl_worker.start()

    def _on_offline_track_downloaded(self, playlist_name: str, index: int, mp3_path: str) -> None:
        self.ctrl.store.replace_track(playlist_name, index, mp3_path)
        if self.ctrl.store.get_active_playlist() == playlist_name:
            self.refresh_tracks()

    def _on_offline_download_finished(self, saved_cnt: int, total_cnt: int, playlist_name: str) -> None:
        self._dl_worker = None
        self.refresh_playlists()
        self.refresh_tracks()
        self.toast_requested.emit(
            "Оффлайн-загрузка завершена",
            f"Плейлист «{playlist_name}»: скачано {saved_cnt} из {total_cnt} треков в MP3.",
            SVG_CHECK if saved_cnt else SVG_INFO,
        )

    def _add_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Выберите аудиофайлы",
            str(Path.home() / "Music"),
            "Audio (*.mp3 *.wav *.flac *.ogg *.m4a *.aac *.opus)",
        )
        if files:
            self.add_external_files(files)

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Выберите папку с музыкой", str(Path.home() / "Music"))
        if folder:
            active = self.ctrl.store.get_active_playlist() or "Избранное"
            added = self.ctrl.store.add_folder(active, folder, recursive=True)
            self.refresh_playlists()
            self.refresh_tracks()
            self.toast_requested.emit("Папка добавлена", f"Добавлено треков: {added}", SVG_CHECK if added else SVG_INFO)

    def _remove_selected_track(self) -> None:
        row = self.tracks_list.currentRow()
        if row < 0:
            return
        active = self.ctrl.store.get_active_playlist()
        if self.ctrl.store.remove_track(active, row):
            self.refresh_playlists()
            self.refresh_tracks()

    def _on_track_double_clicked(self, _item: QListWidgetItem) -> None:
        row = self.tracks_list.currentRow()
        if row >= 0:
            self.ctrl.play_index(row)

    def shutdown(self) -> None:
        if self._dl_worker is not None and self._dl_worker.isRunning():
            self._dl_worker.stop()
            self._dl_worker.wait(1500)
        self._dl_worker = None


class MusicSettingsTabWidget(QWidget):
    """Раздел «Настройки»: OAuth-токен Яндекс.Музыки и качество аудиопотока."""

    toast_requested = Signal(str, str, str)

    QUALITY_OPTIONS: List[Tuple[str, str]] = [
        ("Высокое — 320 kbps", "high"),
        ("Среднее — 192 kbps", "medium"),
        ("Экономия — 128 kbps", "low"),
    ]

    def __init__(self, controller: Any, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("MusicSettingsPage")
        self.ctrl = controller
        self._bound_ym: Any = None
        self._build_ui()
        self.bind_ym_service(getattr(self.ctrl, "ym_service", None))

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        outer.addWidget(scroll)

        content = QWidget()
        content.setObjectName("MusicSettingsScrollContent")
        content.setStyleSheet("#MusicSettingsScrollContent { background: transparent; }")
        scroll.setWidget(content)

        root = QVBoxLayout(content)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(14)

        hdr = QLabel("Настройки NoiraMusic")
        hdr.setStyleSheet("font-size: 22px; font-weight: 800; color: #F8FAFC;")
        root.addWidget(hdr)

        # Карточка подключения Яндекс.Музыки
        auth_card = QFrame()
        auth_card.setProperty("class", "noira-card")
        auth_lay = QVBoxLayout(auth_card)
        auth_lay.setContentsMargins(18, 16, 18, 16)
        auth_lay.setSpacing(10)

        a_title = QLabel("Аккаунт Яндекс.Музыки (OAuth-токен)")
        a_title.setStyleSheet("font-size: 15px; font-weight: 700; color: #F8FAFC;")
        auth_lay.addWidget(a_title)

        self.oauth_spoiler_btn = QPushButton("Как обновить токен ▸")
        self.oauth_spoiler_btn.setObjectName("OAuthSpoilerBtn")
        self.oauth_spoiler_btn.setCheckable(True)
        self.oauth_spoiler_btn.setChecked(False)
        self.oauth_spoiler_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.oauth_spoiler_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #A78BFA; "
            "font-size: 12px; font-weight: 600; text-align: left; padding: 2px 0; }"
            "QPushButton:hover { color: #DDD6FE; }"
        )
        self.oauth_spoiler_btn.toggled.connect(self._on_oauth_spoiler_toggled)
        auth_lay.addWidget(self.oauth_spoiler_btn)

        self.guide_box = QFrame()
        guide_box = self.guide_box
        guide_box.setObjectName("OAuthGuideBox")
        guide_box.setStyleSheet(
            "#OAuthGuideBox {"
            "  background-color: rgba(124, 58, 237, 0.10);"
            "  border: 1px solid rgba(168, 85, 247, 0.28);"
            "  border-radius: 12px;"
            "}"
        )
        guide_lay = QVBoxLayout(guide_box)
        guide_lay.setContentsMargins(14, 12, 14, 12)
        guide_lay.setSpacing(8)

        guide_hdr = QLabel("Подробная инструкция: как получить OAuth-токен за 30 секунд")
        guide_hdr.setStyleSheet("font-size: 13px; font-weight: 700; color: #E2E8F0; background: transparent;")
        guide_lay.addWidget(guide_hdr)

        help_lbl = QLabel(
            "<b>Шаг 1.</b> Войдите в свой аккаунт Яндекса в браузере (желательно с подпиской Яндекс Плюс).<br>"
            "<b>Шаг 2.</b> Нажмите кнопку <b>«Открыть OAuth Яндекса»</b> ниже — откроется официальная страница "
            "авторизации Яндекс.Музыки. Подтвердите вход.<br>"
            "<b>Шаг 3.</b> После редиректа в адресной строке браузера появится ссылка вида:<br>"
            "<code style='color:#C4B5FD;'>https://oauth.yandex.ru/verification_code#access_token=y0_AgAAAA...&amp;expires_in=...</code><br>"
            "<i>(Даже если страница покажет «Не удаётся открыть» — нужный токен уже в адресной строке!)</i><br>"
            "<b>Шаг 4.</b> Скопируйте <b>всю ссылку целиком</b> (или значение после <code>access_token=</code>) и вставьте "
            "в поле ниже — <b>NoiraMusic автоматически извлечёт токен</b> из ссылки.<br>"
            "<span style='color:#94A3B8;'>Альтернатива: расширение «Яндекс Музыка Token» для Chrome/Edge, либо Python: "
            "<code>Client().device_auth(...)</code>. Токен хранится только локально в "
            "<code>Assistant/yandex_music_config.json</code>.</span>"
        )
        help_lbl.setWordWrap(True)
        help_lbl.setTextFormat(Qt.TextFormat.RichText)
        help_lbl.setStyleSheet("font-size: 12px; color: #CBD5E1; line-height: 1.45; background: transparent;")
        guide_lay.addWidget(help_lbl)

        oauth_btn_row = QHBoxLayout()
        oauth_btn_row.setSpacing(8)
        self.open_oauth_btn = QPushButton(" Открыть OAuth Яндекса")
        self.open_oauth_btn.setObjectName("OpenOAuthPageBtn")
        self.open_oauth_btn.setProperty("class", "noira-secondary-btn")
        self.open_oauth_btn.setIcon(create_svg_icon(SVG_GLOBE, "#E4E4E7", "#FFFFFF", 13))
        self.open_oauth_btn.setIconSize(QSize(13, 13))
        self.open_oauth_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_oauth_btn.clicked.connect(self._on_open_oauth_clicked)
        oauth_btn_row.addWidget(self.open_oauth_btn)

        self.copy_oauth_btn = QPushButton(" Скопировать ссылку")
        self.copy_oauth_btn.setObjectName("CopyOAuthUrlBtn")
        self.copy_oauth_btn.setProperty("class", "noira-secondary-btn")
        self.copy_oauth_btn.setIcon(create_svg_icon(SVG_COPY, "#E4E4E7", "#FFFFFF", 13))
        self.copy_oauth_btn.setIconSize(QSize(13, 13))
        self.copy_oauth_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_oauth_btn.clicked.connect(self._on_copy_oauth_clicked)
        oauth_btn_row.addWidget(self.copy_oauth_btn)
        oauth_btn_row.addStretch()
        guide_lay.addLayout(oauth_btn_row)

        auth_lay.addWidget(guide_box)

        tok_row = QHBoxLayout()
        tok_row.setSpacing(8)
        self.token_edit = QLineEdit()
        self.token_edit.setObjectName("TokenLineEdit")
        self.token_edit.setProperty("class", "noira-input")
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setPlaceholderText("Вставьте токен (y0_AgAAAA...) или полную ссылку #access_token=...")
        tok_row.addWidget(self.token_edit, 1)

        self.show_hide_btn = QPushButton(" Показать")
        self.show_hide_btn.setObjectName("TokenShowHideBtn")
        self.show_hide_btn.setProperty("class", "noira-secondary-btn")
        self.show_hide_btn.setIcon(create_svg_icon(SVG_EYE, "#E4E4E7", "#FFFFFF", 13))
        self.show_hide_btn.setIconSize(QSize(13, 13))
        self.show_hide_btn.setCheckable(True)
        self.show_hide_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.show_hide_btn.toggled.connect(self._on_toggle_token_visibility)
        tok_row.addWidget(self.show_hide_btn)
        auth_lay.addLayout(tok_row)

        act_row = QHBoxLayout()
        act_row.setSpacing(8)
        self.save_verify_btn = QPushButton("Проверить и подключить")
        self.save_verify_btn.setObjectName("TokenSaveVerifyBtn")
        self.save_verify_btn.setProperty("class", "noira-primary-btn")
        self.save_verify_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_verify_btn.clicked.connect(self._on_verify_clicked)
        act_row.addWidget(self.save_verify_btn)

        self.clear_btn = QPushButton("Выйти")
        self.clear_btn.setObjectName("TokenClearBtn")
        self.clear_btn.setProperty("class", "noira-secondary-btn")
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.clicked.connect(self._on_clear_clicked)
        act_row.addWidget(self.clear_btn)
        act_row.addStretch()
        auth_lay.addLayout(act_row)

        self.auth_status_lbl = QLabel("Статус: не подключено")
        self.auth_status_lbl.setObjectName("AuthStatusLabel")
        self.auth_status_lbl.setWordWrap(True)
        self.auth_status_lbl.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600;")
        auth_lay.addWidget(self.auth_status_lbl)

        root.addWidget(auth_card)

        # Карточка качества звука
        q_card = QFrame()
        q_card.setProperty("class", "noira-card")
        q_lay = QVBoxLayout(q_card)
        q_lay.setContentsMargins(18, 16, 18, 16)
        q_lay.setSpacing(10)

        q_title = QLabel("Качество аудиопотока")
        q_title.setStyleSheet("font-size: 15px; font-weight: 700; color: #F8FAFC;")
        q_lay.addWidget(q_title)

        q_row = QHBoxLayout()
        q_row.setSpacing(12)
        q_lbl = QLabel("Предпочитаемый битрейт:")
        q_lbl.setStyleSheet("color: #CBD5E1; font-size: 12px;")
        q_row.addWidget(q_lbl)

        self.quality_selector = QComboBox()
        self.quality_selector.setObjectName("QualitySelector")
        self.quality_selector.setProperty("class", "noira-combo")
        for label, code in self.QUALITY_OPTIONS:
            self.quality_selector.addItem(label, code)
        self.quality_selector.currentIndexChanged.connect(self._on_quality_changed)
        q_row.addWidget(self.quality_selector)
        q_row.addStretch()
        q_lay.addLayout(q_row)

        self.whisper_auto_cb = QCheckBox("AI-распознавание текста (faster-whisper), если текст не найден в сети")
        self.whisper_auto_cb.setObjectName("WhisperAutoCheckBox")
        self.whisper_auto_cb.setCursor(Qt.CursorShape.PointingHandCursor)
        self.whisper_auto_cb.setStyleSheet("color: #A1A1AA; font-size: 12px; background: transparent; padding-top: 4px;")
        try:
            from lyrics_engine import load_lyrics_config
            _lcfg = load_lyrics_config()
            self.whisper_auto_cb.setChecked(bool(_lcfg.get("enable_whisper", True)))
        except Exception:
            self.whisper_auto_cb.setChecked(True)
        q_lay.addWidget(self.whisper_auto_cb)

        self.music_discord_rpc_cb = QCheckBox("Discord Rich Presence (Статус в профиле)")
        self.music_discord_rpc_cb.setObjectName("MusicDiscordRpcCheckBox")
        self.music_discord_rpc_cb.setCursor(Qt.CursorShape.PointingHandCursor)
        self.music_discord_rpc_cb.setStyleSheet("color: #A1A1AA; font-size: 12px; background: transparent; padding-top: 4px;")
        try:
            from discord_rpc_service import get_discord_rpc_manager
            _rpc_tmp = get_discord_rpc_manager()
            self.music_discord_rpc_cb.setChecked(_rpc_tmp.enabled)
            self.music_discord_rpc_cb.toggled.connect(_rpc_tmp.set_enabled)
        except Exception:
            pass
        q_lay.addWidget(self.music_discord_rpc_cb)

        self.audio_ducking_cb = QCheckBox("Авто-приглушение при голосе (Audio Ducking)")
        self.audio_ducking_cb.setObjectName("AudioDuckingCheckBox")
        self.audio_ducking_cb.setCursor(Qt.CursorShape.PointingHandCursor)
        self.audio_ducking_cb.setStyleSheet("color: #A1A1AA; font-size: 12px; background: transparent; padding-top: 4px;")
        duck = getattr(self.ctrl, "ducking", None)
        if duck is not None:
            self.audio_ducking_cb.setChecked(bool(duck.enabled))
            self.audio_ducking_cb.toggled.connect(duck.set_enabled)
        q_lay.addWidget(self.audio_ducking_cb)

        save_row = QHBoxLayout()
        save_row.setContentsMargins(0, 6, 0, 0)
        save_row.setSpacing(10)
        self.save_settings_btn = QPushButton("Сохранить настройки")
        self.save_settings_btn.setObjectName("MusicSaveSettingsBtn")
        self.save_settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_settings_btn.setFixedHeight(34)
        self.save_settings_btn.setStyleSheet(
            "QPushButton { background: #FFE600; color: #000000; border: none; border-radius: 9px; "
            "padding: 0 18px; font-size: 12px; font-weight: 700; }"
            "QPushButton:hover { background: #FFF04D; }"
        )
        self.save_settings_btn.clicked.connect(self._save_all_music_settings)
        save_row.addWidget(self.save_settings_btn)

        self.save_status_lbl = QLabel("")
        self.save_status_lbl.setStyleSheet("color: #34D399; font-size: 12px; font-weight: 600; background: transparent;")
        save_row.addWidget(self.save_status_lbl)
        save_row.addStretch(1)
        q_lay.addLayout(save_row)

        root.addWidget(q_card)

        # Выделенная карточка живых логов синхронизации текстов и NoiraMusic
        log_card = QFrame()
        log_card.setProperty("class", "noira-card")
        log_lay = QVBoxLayout(log_card)
        log_lay.setContentsMargins(16, 14, 16, 14)
        log_lay.setSpacing(8)

        log_hdr_row = QHBoxLayout()
        log_hdr = QLabel("Логи NoiraMusic (текст и синхронизация)")
        log_hdr.setStyleSheet("font-size: 14px; font-weight: 700; color: #F4F4F5; background: transparent;")
        log_hdr_row.addWidget(log_hdr)
        log_hdr_row.addStretch(1)

        btn_css = (
            "QPushButton { background: #121217; color: #E4E4E7; border: 1px solid #22222A; "
            "border-radius: 7px; padding: 4px 10px; font-size: 11px; font-weight: 600; }"
            "QPushButton:hover { background: #1C1C24; color: #FFFFFF; }"
        )
        self.logs_copy_btn = QPushButton("Скопировать")
        self.logs_copy_btn.setObjectName("MusicLogsCopyBtn")
        self.logs_copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.logs_copy_btn.setStyleSheet(btn_css)
        self.logs_copy_btn.clicked.connect(self._copy_music_logs)
        log_hdr_row.addWidget(self.logs_copy_btn)

        self.logs_open_btn = QPushButton("Открыть файл")
        self.logs_open_btn.setObjectName("MusicLogsOpenBtn")
        self.logs_open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.logs_open_btn.setStyleSheet(btn_css)
        self.logs_open_btn.clicked.connect(self._open_music_log_file)
        log_hdr_row.addWidget(self.logs_open_btn)

        self.logs_clear_btn = QPushButton("Очистить")
        self.logs_clear_btn.setObjectName("MusicLogsClearBtn")
        self.logs_clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.logs_clear_btn.setStyleSheet(btn_css)
        self.logs_clear_btn.clicked.connect(self._clear_music_logs)
        log_hdr_row.addWidget(self.logs_clear_btn)
        log_lay.addLayout(log_hdr_row)

        self.music_logs_edit = QPlainTextEdit()
        self.music_logs_edit.setObjectName("MusicSyncLogsEdit")
        self.music_logs_edit.setReadOnly(True)
        self.music_logs_edit.setMinimumHeight(180)
        self.music_logs_edit.setMaximumHeight(280)
        self.music_logs_edit.setPlaceholderText("Здесь будут появляться логи поиска и синхронизации текстов...")
        self.music_logs_edit.setStyleSheet(
            "QPlainTextEdit { background-color: #050507; color: #A1A1AA; border: 1px solid #18181D; "
            "border-radius: 10px; padding: 8px 10px; font-family: 'JetBrains Mono', 'Consolas', monospace; "
            "font-size: 11px; }"
            "QScrollBar:vertical { background: #050507; width: 6px; border: none; }"
            "QScrollBar::handle:vertical { background: #22222A; border-radius: 3px; min-height: 24px; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
        )
        log_lay.addWidget(self.music_logs_edit)

        try:
            from music_sync_log import get_music_sync_logger
            _mlog = get_music_sync_logger()
            existing = _mlog.get_text()
            if existing:
                self.music_logs_edit.setPlainText(existing)
                sb = self.music_logs_edit.verticalScrollBar()
                sb.setValue(sb.maximum())
            _mlog.entry_added.connect(self._append_music_log_line)
            _mlog.cleared.connect(self.music_logs_edit.clear)
        except Exception:
            pass

        root.addWidget(log_card)
        root.addStretch()

    def _save_all_music_settings(self) -> None:
        try:
            if self._bound_ym is not None and hasattr(self._bound_ym, "token_store"):
                store = self._bound_ym.token_store
                tok = self.token_edit.text().strip()
                if tok:
                    store.set_token(tok)
                q_code = self.quality_selector.currentData()
                if q_code:
                    store.set_stream_quality(str(q_code))
        except Exception:
            pass
        try:
            from discord_rpc_service import get_discord_rpc_manager
            get_discord_rpc_manager().set_enabled(self.music_discord_rpc_cb.isChecked())
        except Exception:
            pass
        try:
            le_obj = getattr(self, "_lyrics_engine", None)
            if le_obj is not None and hasattr(le_obj, "set_whisper_enabled"):
                le_obj.set_whisper_enabled(self.whisper_auto_cb.isChecked())
            else:
                from lyrics_engine import load_lyrics_config, save_lyrics_config
                _lcfg = load_lyrics_config()
                _lcfg["enable_whisper"] = bool(self.whisper_auto_cb.isChecked())
                save_lyrics_config(_lcfg)
        except Exception:
            pass
        duck = getattr(self.ctrl, "ducking", None)
        if duck is not None:
            try:
                duck.set_enabled(self.audio_ducking_cb.isChecked())
            except Exception:
                pass
        if hasattr(self, "save_status_lbl"):
            self.save_status_lbl.setText("Настройки сохранены")
        self.toast_requested.emit("NoiraMusic", "Настройки сохранены.", SVG_INFO)

    def _append_music_log_line(self, line: str) -> None:
        if not hasattr(self, "music_logs_edit"):
            return
        self.music_logs_edit.appendPlainText(line)
        sb = self.music_logs_edit.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _copy_music_logs(self) -> None:
        try:
            QApplication.clipboard().setText(self.music_logs_edit.toPlainText())
            self.toast_requested.emit("Логи NoiraMusic", "Логи скопированы в буфер обмена.", SVG_INFO)
        except Exception:
            pass

    def _open_music_log_file(self) -> None:
        try:
            from music_sync_log import get_music_sync_logger
            p = get_music_sync_logger().log_path
            p.parent.mkdir(parents=True, exist_ok=True)
            if not p.exists():
                p.write_text("", encoding="utf-8")
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
        except Exception:
            pass

    def _clear_music_logs(self) -> None:
        try:
            from music_sync_log import get_music_sync_logger
            get_music_sync_logger().clear()
        except Exception:
            self.music_logs_edit.clear()

    def bind_ym_service(self, ym_service: Any) -> None:
        if self._bound_ym is ym_service:
            self.sync_from_store()
            return
        self._unbind_ym_service()
        self._bound_ym = ym_service
        if ym_service is not None:
            sig = getattr(ym_service, "auth_validated", None)
            if sig is not None:
                sig.connect(self._on_auth_validated)
        self.sync_from_store()

    def _unbind_ym_service(self) -> None:
        if self._bound_ym is None:
            return
        sig = getattr(self._bound_ym, "auth_validated", None)
        if sig is not None:
            try:
                sig.disconnect(self._on_auth_validated)
            except (RuntimeError, TypeError):
                pass
        self._bound_ym = None

    def sync_from_store(self) -> None:
        if self._bound_ym is None:
            self.auth_status_lbl.setText("Сервис Яндекс.Музыки не инициализирован.")
            self.auth_status_lbl.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600;")
            return

        store = getattr(self._bound_ym, "token_store", None)
        if store is None:
            return

        tok = store.get_token()
        self.token_edit.blockSignals(True)
        self.token_edit.setText(tok)
        self.token_edit.blockSignals(False)

        quality = store.get_stream_quality()
        idx = self.quality_selector.findData(quality)
        if idx >= 0:
            self.quality_selector.blockSignals(True)
            self.quality_selector.setCurrentIndex(idx)
            self.quality_selector.blockSignals(False)

        if self._bound_ym.is_authenticated():
            info = self._bound_ym.get_account_info() if hasattr(self._bound_ym, "get_account_info") else {}
            name = info.get("name") or store.load().get("account_name") or "Яндекс.Музыка"
            self.auth_status_lbl.setText(f"Подключено: {name}")
            self.auth_status_lbl.setStyleSheet("color: #34D399; font-size: 12px; font-weight: 600;")
            self._set_oauth_guide_expanded(False, authed=True)
        elif tok:
            self.auth_status_lbl.setText("Токен сохранён (нажмите «Проверить и подключить» для проверки).")
            self.auth_status_lbl.setStyleSheet("color: #FBBF24; font-size: 12px; font-weight: 600;")
            self._set_oauth_guide_expanded(False, authed=True)
        else:
            self.auth_status_lbl.setText("Статус: не подключено")
            self.auth_status_lbl.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600;")
            self._set_oauth_guide_expanded(True, authed=False)

    def _set_oauth_guide_expanded(self, expanded: bool, *, authed: bool = True) -> None:
        if not hasattr(self, "guide_box") or not hasattr(self, "oauth_spoiler_btn"):
            return
        label = "Как обновить токен" if authed else "Как получить OAuth-токен"
        self.oauth_spoiler_btn.blockSignals(True)
        self.oauth_spoiler_btn.setChecked(expanded)
        self.oauth_spoiler_btn.setText(f"{label} {'▾' if expanded else '▸'}")
        self.oauth_spoiler_btn.blockSignals(False)
        self.guide_box.setVisible(expanded)

    def _on_oauth_spoiler_toggled(self, checked: bool) -> None:
        authed = bool(self._bound_ym is not None and self._bound_ym.has_token())
        self._set_oauth_guide_expanded(checked, authed=authed)

    def _on_toggle_token_visibility(self, checked: bool) -> None:
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password)
        self.show_hide_btn.setText(" Скрыть" if checked else " Показать")
        self.show_hide_btn.setIcon(create_svg_icon(SVG_EYE_OFF if checked else SVG_EYE, "#E4E4E7", "#FFFFFF", 13))

    def _on_open_oauth_clicked(self) -> None:
        QDesktopServices.openUrl(QUrl(YANDEX_OAUTH_URL))
        self.toast_requested.emit(
            "OAuth Яндекс.Музыки",
            "Страница авторизации открыта. После входа скопируйте ссылку из адресной строки и вставьте сюда.",
            SVG_INFO,
        )

    def _on_copy_oauth_clicked(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(YANDEX_OAUTH_URL)
        self.toast_requested.emit(
            "Ссылка скопирована",
            "OAuth-ссылка Яндекс.Музыки скопирована в буфер обмена.",
            SVG_CHECK,
        )

    def _on_verify_clicked(self) -> None:
        if self._bound_ym is None:
            self.auth_status_lbl.setText("Сервис Яндекс.Музыки недоступен.")
            return
        raw_input = self.token_edit.text().strip()
        token = extract_yandex_oauth_token(raw_input)
        if token and token != raw_input:
            self.token_edit.blockSignals(True)
            self.token_edit.setText(token)
            self.token_edit.blockSignals(False)
        if not token:
            self.auth_status_lbl.setText("Введите OAuth-токен Яндекс.Музыки или ссылку с access_token.")
            self.auth_status_lbl.setStyleSheet("color: #F87171; font-size: 12px; font-weight: 600;")
            return
        self.save_verify_btn.setEnabled(False)
        self.auth_status_lbl.setText("Проверяю токен...")
        self.auth_status_lbl.setStyleSheet("color: #A855F7; font-size: 12px; font-weight: 600;")
        self._bound_ym.validate_token_async(token)

    def _on_clear_clicked(self) -> None:
        self.token_edit.clear()
        if self._bound_ym is not None:
            self._bound_ym.disconnect()
        self.auth_status_lbl.setText("Статус: отключено")
        self.auth_status_lbl.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600;")
        self.toast_requested.emit("Яндекс.Музыка", "Токен удалён, сессия завершена.", SVG_INFO)

    def _on_auth_validated(self, ok: bool, msg: str, _info: dict) -> None:
        self.save_verify_btn.setEnabled(True)
        self.auth_status_lbl.setText(msg)
        self.auth_status_lbl.setStyleSheet(
            "color: #34D399; font-size: 12px; font-weight: 600;"
            if ok
            else "color: #FBBF24; font-size: 12px; font-weight: 600;"
        )
        self.toast_requested.emit("Яндекс.Музыка", msg, SVG_CHECK if ok else SVG_INFO)

    def _on_quality_changed(self, idx: int) -> None:
        code = str(self.quality_selector.itemData(idx) or "high")
        if self._bound_ym is not None and getattr(self._bound_ym, "token_store", None) is not None:
            self._bound_ym.token_store.set_stream_quality(code)

    def set_quality(self, quality: str) -> None:
        idx = self.quality_selector.findData(str(quality).strip().lower())
        if idx >= 0:
            self.quality_selector.setCurrentIndex(idx)

    def current_quality(self) -> str:
        return str(self.quality_selector.currentData() or "high")

    def shutdown(self) -> None:
        self._unbind_ym_service()
