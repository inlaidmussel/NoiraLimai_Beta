"""
Assistant/youtube_downloader_view.py - Виджет загрузки видео/музыки с YouTube (MP4 / MP3)
в <Корень Ноиры>/downloaded_youtube/.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from shared.process_utils import open_with_os
from ui_theme import (
    SVG_CHECK,
    SVG_DOWNLOAD,
    SVG_FOLDER_OPEN,
    SVG_INFO,
    SVG_MUSIC,
    SVG_REFRESH,
    SVG_VIDEO,
    create_svg_icon,
)
from youtube_downloader import (
    YouTubeDownloadWorker,
    get_downloaded_youtube_dir,
    is_valid_youtube_url,
    list_downloaded_media,
)


class YouTubeDownloaderWidget(QWidget):
    """Встраиваемый интерфейс YouTube-загрузчика (MP4 / MP3)."""

    toast_requested = Signal(str, str, str)
    send_to_player_requested = Signal(list)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._fmt = "mp4"
        self._worker: Optional[YouTubeDownloadWorker] = None
        self._build_ui()
        self.refresh_downloads_list()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 4, 0, 0)
        root.setSpacing(12)

        card = QFrame()
        card.setProperty("variant", "card")
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(16, 16, 16, 16)
        c_lay.setSpacing(12)

        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(8)
        hdr_icon = QLabel()
        hdr_icon.setFixedSize(18, 18)
        hdr_icon.setPixmap(create_svg_icon(SVG_DOWNLOAD, "#8B5CF6", "#8B5CF6", 18).pixmap(18, 18))
        hdr_row.addWidget(hdr_icon)

        title = QLabel("YouTube Загрузчик (MP4 / MP3)")
        title.setProperty("role", "h2")
        hdr_row.addWidget(title)
        hdr_row.addStretch()
        c_lay.addLayout(hdr_row)

        sub = QLabel(
            f"Сохранение видео и аудио в локальную папку: {get_downloaded_youtube_dir()}"
        )
        sub.setProperty("role", "caption")
        sub.setWordWrap(True)
        c_lay.addWidget(sub)

        url_row = QHBoxLayout()
        url_row.setSpacing(10)
        self.url_input = QLineEdit()
        self.url_input.setFixedHeight(36)
        self.url_input.setPlaceholderText(
            "Вставьте ссылку на видео, Shorts или плейлист YouTube (https://youtube.com/...)"
        )
        url_row.addWidget(self.url_input, 1)

        seg_box = QFrame()
        seg_box.setProperty("variant", "segmented")
        seg_lay = QHBoxLayout(seg_box)
        seg_lay.setContentsMargins(3, 3, 3, 3)
        seg_lay.setSpacing(3)

        self._fmt_group = QButtonGroup(self)
        self._fmt_group.setExclusive(True)

        self.btn_mp4 = QPushButton(" MP4 Видео")
        self.btn_mp4.setProperty("variant", "segment")
        self.btn_mp4.setCheckable(True)
        self.btn_mp4.setFixedHeight(30)
        self.btn_mp4.setIcon(create_svg_icon(SVG_VIDEO, "#A1A1AA", "#FFFFFF", 14))
        self.btn_mp4.setIconSize(QSize(14, 14))
        self.btn_mp4.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mp4.clicked.connect(lambda: self._set_format("mp4"))
        self._fmt_group.addButton(self.btn_mp4)
        seg_lay.addWidget(self.btn_mp4)

        self.btn_mp3 = QPushButton(" MP3 Аудио")
        self.btn_mp3.setProperty("variant", "segment")
        self.btn_mp3.setCheckable(True)
        self.btn_mp3.setFixedHeight(30)
        self.btn_mp3.setIcon(create_svg_icon(SVG_MUSIC, "#A1A1AA", "#FFFFFF", 14))
        self.btn_mp3.setIconSize(QSize(14, 14))
        self.btn_mp3.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mp3.clicked.connect(lambda: self._set_format("mp3"))
        self._fmt_group.addButton(self.btn_mp3)
        seg_lay.addWidget(self.btn_mp3)

        url_row.addWidget(seg_box)
        c_lay.addLayout(url_row)

        prefs_row = QHBoxLayout()
        prefs_row.setSpacing(8)
        self.save_dir_lbl = QLabel("Папка: downloaded_youtube")
        self.save_dir_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; background: transparent;")
        prefs_row.addWidget(self.save_dir_lbl, 1)

        self.choose_dir_btn = QPushButton("Папка...")
        self.choose_dir_btn.setObjectName("YouTubeChooseDirBtn")
        self.choose_dir_btn.setProperty("variant", "secondary")
        self.choose_dir_btn.setFixedHeight(28)
        self.choose_dir_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.choose_dir_btn.clicked.connect(self._choose_save_dir)
        prefs_row.addWidget(self.choose_dir_btn)

        from PySide6.QtWidgets import QComboBox
        self.quality_combo = QComboBox()
        self.quality_combo.setObjectName("YouTubeQualityCombo")
        self.quality_combo.setFixedHeight(28)
        self.quality_combo.currentIndexChanged.connect(self._on_quality_changed)
        prefs_row.addWidget(self.quality_combo)
        c_lay.addLayout(prefs_row)

        actions_row = QHBoxLayout()
        actions_row.setSpacing(8)
        self.download_btn = QPushButton(" Скачать")
        self.download_btn.setProperty("variant", "primary")
        self.download_btn.setFixedHeight(34)
        self.download_btn.setIcon(create_svg_icon(SVG_DOWNLOAD, "#FFFFFF", "#FFFFFF", 14))
        self.download_btn.setIconSize(QSize(14, 14))
        self.download_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.download_btn.clicked.connect(self._start_download)
        actions_row.addWidget(self.download_btn)

        self.open_dir_btn = QPushButton(" Папка downloaded_youtube")
        self.open_dir_btn.setProperty("variant", "secondary")
        self.open_dir_btn.setFixedHeight(34)
        self.open_dir_btn.setIcon(create_svg_icon(SVG_FOLDER_OPEN, "#A1A1AA", "#F4F4F5", 14))
        self.open_dir_btn.setIconSize(QSize(14, 14))
        self.open_dir_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_dir_btn.clicked.connect(lambda: open_with_os(str(get_downloaded_youtube_dir())))
        actions_row.addWidget(self.open_dir_btn)

        self.refresh_btn = QPushButton(" Обновить")
        self.refresh_btn.setProperty("variant", "secondary")
        self.refresh_btn.setFixedHeight(34)
        self.refresh_btn.setIcon(create_svg_icon(SVG_REFRESH, "#A1A1AA", "#F4F4F5", 14))
        self.refresh_btn.setIconSize(QSize(14, 14))
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh_downloads_list)
        actions_row.addWidget(self.refresh_btn)

        actions_row.addStretch()
        c_lay.addLayout(actions_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(5)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        c_lay.addWidget(self.progress_bar)

        self.status_lbl = QLabel("Готов к загрузке в папку downloaded_youtube/")
        self.status_lbl.setProperty("role", "caption")
        c_lay.addWidget(self.status_lbl)

        root.addWidget(card)

        hist_card = QFrame()
        hist_card.setProperty("variant", "card")
        h_lay = QVBoxLayout(hist_card)
        h_lay.setContentsMargins(16, 14, 16, 14)
        h_lay.setSpacing(10)

        h_top = QHBoxLayout()
        h_icon = QLabel()
        h_icon.setFixedSize(16, 16)
        h_icon.setPixmap(create_svg_icon(SVG_FOLDER_OPEN, "#A1A1AA", "#A1A1AA", 15).pixmap(15, 15))
        h_top.addWidget(h_icon)

        h_lbl = QLabel("Загруженные файлы (downloaded_youtube)")
        h_lbl.setProperty("role", "h2")
        h_top.addWidget(h_lbl)
        h_top.addStretch()

        self.to_player_btn = QPushButton(" Отправить MP3 в NoiraMusic")
        self.to_player_btn.setProperty("variant", "secondary")
        self.to_player_btn.setFixedHeight(28)
        self.to_player_btn.setIcon(create_svg_icon(SVG_MUSIC, "#8B5CF6", "#A78BFA", 13))
        self.to_player_btn.setIconSize(QSize(13, 13))
        self.to_player_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.to_player_btn.clicked.connect(self._send_mp3s_to_player)
        h_top.addWidget(self.to_player_btn)
        h_lay.addLayout(h_top)

        self.files_list = QListWidget()
        self.files_list.setIconSize(QSize(15, 15))
        self.files_list.itemDoubleClicked.connect(self._open_selected_file)
        h_lay.addWidget(self.files_list, 1)

        root.addWidget(hist_card, 1)
        self._set_format("mp4")

    def _set_format(self, fmt: str) -> None:
        self._fmt = fmt
        self.btn_mp4.blockSignals(True)
        self.btn_mp3.blockSignals(True)
        self.btn_mp4.setChecked(fmt == "mp4")
        self.btn_mp3.setChecked(fmt == "mp3")
        self.btn_mp4.setProperty("active", "true" if fmt == "mp4" else "false")
        self.btn_mp3.setProperty("active", "true" if fmt == "mp3" else "false")
        self.btn_mp4.blockSignals(False)
        self.btn_mp3.blockSignals(False)
        for btn in (self.btn_mp4, self.btn_mp3):
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._sync_prefs_ui()

    def _sync_prefs_ui(self) -> None:
        from contextual_memory import get_contextual_memory
        prefs = get_contextual_memory().get_youtube_prefs()
        saved_dir = prefs.get("mp3_dir") if self._fmt == "mp3" else prefs.get("mp4_dir")
        self._current_save_dir = saved_dir or str(get_downloaded_youtube_dir())
        self.save_dir_lbl.setText(f"Папка ({self._fmt.upper()}): {self._current_save_dir}")

        self.quality_combo.blockSignals(True)
        self.quality_combo.clear()
        if self._fmt == "mp3":
            opts = ["bestaudio", "320k", "192k", "128k"]
            target_q = prefs.get("preferred_audio_quality") or "bestaudio"
        else:
            opts = ["1080p", "720p", "480p", "best"]
            target_q = prefs.get("preferred_quality") or "1080p"
        self.quality_combo.addItems(opts)
        idx = self.quality_combo.findText(target_q)
        if idx >= 0:
            self.quality_combo.setCurrentIndex(idx)
        self.quality_combo.blockSignals(False)

    def _choose_save_dir(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        from contextual_memory import get_contextual_memory
        chosen = QFileDialog.getExistingDirectory(
            self,
            f"Выберите папку для {self._fmt.upper()}",
            getattr(self, "_current_save_dir", str(get_downloaded_youtube_dir())),
        )
        if chosen:
            get_contextual_memory().set_youtube_pref(mode=self._fmt, folder_path=chosen)
            self._sync_prefs_ui()

    def _on_quality_changed(self) -> None:
        from contextual_memory import get_contextual_memory
        q = self.quality_combo.currentText().strip()
        if q:
            get_contextual_memory().set_youtube_pref(mode=self._fmt, quality=q)

    def _start_download(self) -> None:
        url = self.url_input.text().strip()
        if not is_valid_youtube_url(url):
            self.toast_requested.emit(
                "Некорректная ссылка",
                "Вставьте ссылку вида https://youtube.com/watch?v=...",
                SVG_INFO,
            )
            return
        if self._worker is not None and self._worker.isRunning():
            return

        self.download_btn.setEnabled(False)
        self.progress_bar.setValue(2)
        self.status_lbl.setText(f"Инициализация загрузки {self._fmt.upper()}...")

        self._worker = YouTubeDownloadWorker(url, fmt=self._fmt, parent=self)
        self._worker.progress_signal.connect(self._on_progress)
        self._worker.finished_signal.connect(self._on_finished)
        self._worker.start()

    def _on_progress(self, pct: int, msg: str) -> None:
        self.progress_bar.setValue(max(0, min(100, pct)))
        self.status_lbl.setText(msg)

    def _on_finished(self, res: dict) -> None:
        self.download_btn.setEnabled(True)
        if res.get("ok"):
            self.progress_bar.setValue(100)
            title = res.get("title") or "Медиа"
            self.status_lbl.setText(f"Скачано: {title}")
            self.toast_requested.emit(
                "YouTube скачан",
                f"Файл «{title}» сохранён в downloaded_youtube/",
                SVG_CHECK,
            )
            self.refresh_downloads_list()
            if res.get("format") == "mp3" and res.get("files"):
                self.send_to_player_requested.emit(list(res["files"]))
        else:
            self.progress_bar.setValue(0)
            err = res.get("error") or "Неизвестная ошибка"
            self.status_lbl.setText(f"Ошибка: {err}")
            self.toast_requested.emit("Ошибка загрузки YouTube", err, SVG_INFO)

    def refresh_downloads_list(self) -> None:
        self.files_list.clear()
        for fp in list_downloaded_media():
            size_mb = fp.stat().st_size / (1024 * 1024)
            is_audio = fp.suffix.lower() in (".mp3", ".m4a", ".wav", ".ogg", ".flac")
            icon = create_svg_icon(
                SVG_MUSIC if is_audio else SVG_VIDEO,
                "#8B5CF6" if is_audio else "#A1A1AA",
                "#FFFFFF",
                15,
            )
            item = QListWidgetItem(icon, f"{fp.name}  ({size_mb:.1f} МБ)")
            item.setData(Qt.ItemDataRole.UserRole, str(fp))
            self.files_list.addItem(item)

    def _open_selected_file(self, item: QListWidgetItem) -> None:
        fp = item.data(Qt.ItemDataRole.UserRole)
        if fp:
            open_with_os(str(fp))

    def _send_mp3s_to_player(self) -> None:
        mp3s = [
            str(p)
            for p in list_downloaded_media()
            if p.suffix.lower() in (".mp3", ".m4a", ".wav", ".ogg", ".flac")
        ]
        if not mp3s:
            self.toast_requested.emit(
                "Нет аудиофайлов",
                "В папке downloaded_youtube пока нет MP3-треков.",
                SVG_INFO,
            )
            return
        self.send_to_player_requested.emit(mp3s)
