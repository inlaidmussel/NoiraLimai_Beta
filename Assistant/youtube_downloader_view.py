"""
Assistant/youtube_downloader_view.py - Виджет загрузки видео/музыки с YouTube (MP4 / MP3)
в <Корень Ноиры>/downloaded_youtube/.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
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
from ui_theme import SVG_CHECK, SVG_INFO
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
        card.setStyleSheet("""
            QFrame {
                background-color: #11131D;
                border: 1px solid #23273B;
                border-radius: 14px;
            }
        """)
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(18, 16, 18, 16)
        c_lay.setSpacing(12)

        title = QLabel("📥 YouTube Загрузчик (MP4 / MP3)")
        title.setStyleSheet("color: #F8FAFC; font-size: 16px; font-weight: 800; border: none; background: transparent;")
        sub = QLabel(
            f"Скачивает видео или музыку с YouTube в локальную папку: {get_downloaded_youtube_dir()}"
        )
        sub.setStyleSheet("color: #94A3B8; font-size: 11px; border: none; background: transparent;")
        sub.setWordWrap(True)
        c_lay.addWidget(title)
        c_lay.addWidget(sub)

        url_row = QHBoxLayout()
        url_row.setSpacing(10)
        self.url_input = QLineEdit()
        self.url_input.setFixedHeight(38)
        self.url_input.setPlaceholderText("Вставьте ссылку на видео, Shorts или плейлист YouTube (https://youtube.com/...)")
        self.url_input.setStyleSheet("""
            QLineEdit {
                background-color: #090B11;
                border: 1px solid #2A2F48;
                border-radius: 10px;
                color: #F1F5F9;
                padding: 0 12px;
                font-size: 12px;
            }
            QLineEdit:focus {
                border: 1.5px solid #8B5CF6;
            }
        """)
        url_row.addWidget(self.url_input, 1)

        self.btn_mp4 = QPushButton("🎬 MP4 (Видео)")
        self.btn_mp4.setFixedHeight(38)
        self.btn_mp4.setCursor(Qt.PointingHandCursor)
        self.btn_mp4.clicked.connect(lambda: self._set_format("mp4"))
        url_row.addWidget(self.btn_mp4)

        self.btn_mp3 = QPushButton("🎵 MP3 (Аудио)")
        self.btn_mp3.setFixedHeight(38)
        self.btn_mp3.setCursor(Qt.PointingHandCursor)
        self.btn_mp3.clicked.connect(lambda: self._set_format("mp3"))
        url_row.addWidget(self.btn_mp3)
        c_lay.addLayout(url_row)

        actions_row = QHBoxLayout()
        actions_row.setSpacing(10)
        self.download_btn = QPushButton("⬇ Скачать с YouTube")
        self.download_btn.setFixedHeight(38)
        self.download_btn.setCursor(Qt.PointingHandCursor)
        self.download_btn.setStyleSheet("""
            QPushButton {
                background-color: #7C3AED;
                border: none;
                border-radius: 10px;
                color: #FFFFFF;
                font-size: 12px;
                font-weight: 700;
                padding: 0 20px;
            }
            QPushButton:hover { background-color: #8B5CF6; }
            QPushButton:disabled { background-color: #312E59; color: #94A3B8; }
        """)
        self.download_btn.clicked.connect(self._start_download)
        actions_row.addWidget(self.download_btn)

        self.open_dir_btn = QPushButton("📁 Открыть downloaded_youtube")
        self.open_dir_btn.setFixedHeight(38)
        self.open_dir_btn.setCursor(Qt.PointingHandCursor)
        self.open_dir_btn.setStyleSheet("""
            QPushButton {
                background-color: #181B29;
                border: 1px solid #2D324D;
                border-radius: 10px;
                color: #E2E8F0;
                font-size: 12px;
                font-weight: 600;
                padding: 0 14px;
            }
            QPushButton:hover { border-color: #7C3AED; color: #FFFFFF; }
        """)
        self.open_dir_btn.clicked.connect(lambda: open_with_os(str(get_downloaded_youtube_dir())))
        actions_row.addWidget(self.open_dir_btn)

        self.refresh_btn = QPushButton("↻ Обновить список")
        self.refresh_btn.setFixedHeight(38)
        self.refresh_btn.setCursor(Qt.PointingHandCursor)
        self.refresh_btn.setStyleSheet(self.open_dir_btn.styleSheet())
        self.refresh_btn.clicked.connect(self.refresh_downloads_list)
        actions_row.addWidget(self.refresh_btn)

        actions_row.addStretch()
        c_lay.addLayout(actions_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(10)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setStyleSheet("""
            QProgressBar {
                background-color: #090B12;
                border: 1px solid #23273B;
                border-radius: 5px;
            }
            QProgressBar::chunk {
                background-color: #8B5CF6;
                border-radius: 4px;
            }
        """)
        c_lay.addWidget(self.progress_bar)

        self.status_lbl = QLabel("Готов к загрузке в папку downloaded_youtube/")
        self.status_lbl.setStyleSheet("color: #A78BFA; font-size: 11px; font-weight: 600; border: none; background: transparent;")
        c_lay.addWidget(self.status_lbl)

        root.addWidget(card)

        hist_card = QFrame()
        hist_card.setStyleSheet(card.styleSheet())
        h_lay = QVBoxLayout(hist_card)
        h_lay.setContentsMargins(18, 14, 18, 14)
        h_lay.setSpacing(8)

        h_top = QHBoxLayout()
        h_lbl = QLabel("📂 Загруженные файлы (downloaded_youtube)")
        h_lbl.setStyleSheet("color: #F8FAFC; font-size: 13px; font-weight: 700; border: none; background: transparent;")
        h_top.addWidget(h_lbl)
        h_top.addStretch()

        self.to_player_btn = QPushButton("🎵 Отправить все MP3 в плеер")
        self.to_player_btn.setFixedHeight(28)
        self.to_player_btn.setCursor(Qt.PointingHandCursor)
        self.to_player_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(139, 92, 246, 0.16);
                border: 1px solid #7C3AED;
                border-radius: 7px;
                color: #DDD6FE;
                font-size: 11px;
                font-weight: 700;
                padding: 0 12px;
            }
            QPushButton:hover { background-color: #7C3AED; color: #FFFFFF; }
        """)
        self.to_player_btn.clicked.connect(self._send_mp3s_to_player)
        h_top.addWidget(self.to_player_btn)
        h_lay.addLayout(h_top)

        self.files_list = QListWidget()
        self.files_list.setStyleSheet("""
            QListWidget {
                background-color: #090B11;
                border: 1px solid #1E2235;
                border-radius: 10px;
                color: #E2E8F0;
                font-size: 12px;
                padding: 4px;
            }
            QListWidget::item {
                padding: 6px 8px;
                border-radius: 6px;
            }
            QListWidget::item:selected {
                background-color: rgba(124, 58, 237, 0.28);
                color: #FFFFFF;
            }
        """)
        self.files_list.itemDoubleClicked.connect(self._open_selected_file)
        h_lay.addWidget(self.files_list, 1)

        root.addWidget(hist_card, 1)
        self._set_format("mp4")

    def _set_format(self, fmt: str) -> None:
        self._fmt = fmt
        active_css = """
            QPushButton {
                background-color: #7C3AED;
                border: 1px solid #A78BFA;
                border-radius: 10px;
                color: #FFFFFF;
                font-size: 12px;
                font-weight: 700;
                padding: 0 14px;
            }
        """
        idle_css = """
            QPushButton {
                background-color: #161826;
                border: 1px solid #2A2E46;
                border-radius: 10px;
                color: #94A3B8;
                font-size: 12px;
                font-weight: 600;
                padding: 0 14px;
            }
            QPushButton:hover { border-color: #7C3AED; color: #E2E8F0; }
        """
        self.btn_mp4.setStyleSheet(active_css if fmt == "mp4" else idle_css)
        self.btn_mp3.setStyleSheet(active_css if fmt == "mp3" else idle_css)

    def _start_download(self) -> None:
        url = self.url_input.text().strip()
        if not is_valid_youtube_url(url):
            self.toast_requested.emit("Некорректная ссылка", "Вставьте ссылку вида https://youtube.com/watch?v=...", SVG_INFO)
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
            self.status_lbl.setText(f"✓ Скачано: {title}")
            self.toast_requested.emit("YouTube скачан", f"Файл «{title}» сохранён в downloaded_youtube/", SVG_CHECK)
            self.refresh_downloads_list()
            if res.get("format") == "mp3" and res.get("files"):
                self.send_to_player_requested.emit(list(res["files"]))
        else:
            self.progress_bar.setValue(0)
            err = res.get("error") or "Неизвестная ошибка"
            self.status_lbl.setText(f"❌ Ошибка: {err}")
            self.toast_requested.emit("Ошибка загрузки YouTube", err, SVG_INFO)

    def refresh_downloads_list(self) -> None:
        self.files_list.clear()
        for fp in list_downloaded_media():
            size_mb = fp.stat().st_size / (1024 * 1024)
            icon = "🎵" if fp.suffix.lower() in (".mp3", ".m4a", ".wav") else "🎬"
            item = QListWidgetItem(f"{icon} {fp.name}  ({size_mb:.1f} МБ)")
            item.setData(Qt.UserRole, str(fp))
            self.files_list.addItem(item)

    def _open_selected_file(self, item: QListWidgetItem) -> None:
        fp = item.data(Qt.UserRole)
        if fp:
            open_with_os(str(fp))

    def _send_mp3s_to_player(self) -> None:
        mp3s = [str(p) for p in list_downloaded_media() if p.suffix.lower() in (".mp3", ".m4a", ".wav", ".ogg", ".flac")]
        if not mp3s:
            self.toast_requested.emit("Нет аудиофайлов", "В папке downloaded_youtube пока нет MP3-треков.", SVG_INFO)
            return
        self.send_to_player_requested.emit(mp3s)
