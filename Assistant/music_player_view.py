"""
Assistant/music_player_view.py - Встроенный локальный MP3-плеер Ноиры с отдельными плейлистами,
независимой громкостью, перемоткой, Shuffle/Repeat и импортом из downloaded_youtube.
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from local_music_player import LocalMusicPlayerController, get_global_local_player
from ui_theme import SVG_CHECK, SVG_INFO
from youtube_downloader import get_downloaded_youtube_dir


def _fmt_ms(ms: int) -> str:
    sec = max(0, int(ms) // 1000)
    m, s = divmod(sec, 60)
    return f"{m}:{s:02d}"


class MusicPlayerView(QWidget):
    back_to_chat_requested = Signal()
    toast_requested = Signal(str, str, str)

    def __init__(self, controller: Optional[LocalMusicPlayerController] = None, parent=None) -> None:
        super().__init__(parent)
        self.ctrl = controller or get_global_local_player()
        self._seeking = False
        self._build_ui()
        self._bind_signals()
        self.refresh_playlists()
        self.refresh_tracks()
        self._sync_controls()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 20)
        root.setSpacing(14)

        top_bar = QHBoxLayout()
        hdr_box = QVBoxLayout()
        hdr_box.setSpacing(3)
        title = QLabel("MP3-ПЛЕЕР НОИРЫ")
        title.setStyleSheet("color: #FFFFFF; font-size: 20px; font-weight: 800; letter-spacing: 0.5px;")
        sub = QLabel("Локальные плейлисты, воспроизведение из downloaded_youtube и управление голосом")
        sub.setStyleSheet("color: #94A3B8; font-size: 12px;")
        hdr_box.addWidget(title)
        hdr_box.addWidget(sub)
        top_bar.addLayout(hdr_box)
        top_bar.addStretch()

        back_btn = QPushButton("  ← В ДИАЛОГ")
        back_btn.setCursor(Qt.PointingHandCursor)
        back_btn.setStyleSheet("""
            QPushButton {
                background-color: #161826;
                border: 1px solid #2A2E46;
                border-radius: 8px;
                color: #CBD5E1;
                font-size: 12px;
                font-weight: 700;
                padding: 7px 14px;
            }
            QPushButton:hover { border-color: #7C3AED; color: #FFFFFF; }
        """)
        back_btn.clicked.connect(self.back_to_chat_requested.emit)
        top_bar.addWidget(back_btn)
        root.addLayout(top_bar)

        # Основная область: слева Плейлисты, справа Треки
        main_split = QHBoxLayout()
        main_split.setSpacing(14)

        pl_card = QFrame()
        pl_card.setFixedWidth(280)
        pl_card.setStyleSheet("""
            QFrame {
                background-color: #11131D;
                border: 1px solid #23273B;
                border-radius: 14px;
            }
        """)
        pl_lay = QVBoxLayout(pl_card)
        pl_lay.setContentsMargins(14, 14, 14, 14)
        pl_lay.setSpacing(10)

        pl_hdr = QLabel("📂 ПЛЕЙЛИСТЫ")
        pl_hdr.setStyleSheet("color: #A78BFA; font-size: 11px; font-weight: 800; border: none; background: transparent;")
        pl_lay.addWidget(pl_hdr)

        self.playlists_list = QListWidget()
        self.playlists_list.setStyleSheet("""
            QListWidget {
                background-color: #090B11;
                border: 1px solid #1E2235;
                border-radius: 10px;
                color: #E2E8F0;
                font-size: 12px;
                padding: 4px;
            }
            QListWidget::item { padding: 8px 10px; border-radius: 7px; }
            QListWidget::item:selected { background-color: #7C3AED; color: #FFFFFF; font-weight: 700; }
        """)
        self.playlists_list.currentItemChanged.connect(self._on_playlist_selected)
        pl_lay.addWidget(self.playlists_list, 1)

        pl_btns = QHBoxLayout()
        pl_btns.setSpacing(6)
        btn_css = """
            QPushButton {
                background-color: #181B29;
                border: 1px solid #2D324D;
                border-radius: 8px;
                color: #E2E8F0;
                font-size: 11px;
                font-weight: 600;
                padding: 6px 10px;
            }
            QPushButton:hover { border-color: #7C3AED; color: #FFFFFF; }
        """
        new_pl_btn = QPushButton("+ Создать")
        new_pl_btn.setCursor(Qt.PointingHandCursor)
        new_pl_btn.setStyleSheet(btn_css)
        new_pl_btn.clicked.connect(self._create_playlist)
        pl_btns.addWidget(new_pl_btn)

        del_pl_btn = QPushButton("🗑 Удалить")
        del_pl_btn.setCursor(Qt.PointingHandCursor)
        del_pl_btn.setStyleSheet(btn_css)
        del_pl_btn.clicked.connect(self._delete_playlist)
        pl_btns.addWidget(del_pl_btn)
        pl_lay.addLayout(pl_btns)

        yt_imp_btn = QPushButton("📥 Импорт из downloaded_youtube")
        yt_imp_btn.setCursor(Qt.PointingHandCursor)
        yt_imp_btn.setStyleSheet(btn_css)
        yt_imp_btn.clicked.connect(self._import_from_downloaded_youtube)
        pl_lay.addWidget(yt_imp_btn)

        main_split.addWidget(pl_card)

        tr_card = QFrame()
        tr_card.setStyleSheet(pl_card.styleSheet())
        tr_lay = QVBoxLayout(tr_card)
        tr_lay.setContentsMargins(16, 14, 16, 14)
        tr_lay.setSpacing(10)

        tr_top = QHBoxLayout()
        self.tr_hdr_lbl = QLabel("🎵 ТРЕКИ")
        self.tr_hdr_lbl.setStyleSheet("color: #A78BFA; font-size: 11px; font-weight: 800; border: none; background: transparent;")
        tr_top.addWidget(self.tr_hdr_lbl)
        tr_top.addStretch()

        add_files_btn = QPushButton("+ Добавить MP3")
        add_files_btn.setCursor(Qt.PointingHandCursor)
        add_files_btn.setStyleSheet(btn_css)
        add_files_btn.clicked.connect(self._add_files)
        tr_top.addWidget(add_files_btn)

        add_dir_btn = QPushButton("+ Папку")
        add_dir_btn.setCursor(Qt.PointingHandCursor)
        add_dir_btn.setStyleSheet(btn_css)
        add_dir_btn.clicked.connect(self._add_folder)
        tr_top.addWidget(add_dir_btn)

        rem_tr_btn = QPushButton("Убрать трек")
        rem_tr_btn.setCursor(Qt.PointingHandCursor)
        rem_tr_btn.setStyleSheet(btn_css)
        rem_tr_btn.clicked.connect(self._remove_selected_track)
        tr_top.addWidget(rem_tr_btn)
        tr_lay.addLayout(tr_top)

        self.tracks_list = QListWidget()
        self.tracks_list.setStyleSheet(self.playlists_list.styleSheet())
        self.tracks_list.itemDoubleClicked.connect(self._on_track_double_clicked)
        tr_lay.addWidget(self.tracks_list, 1)

        main_split.addWidget(tr_card, 1)
        root.addLayout(main_split, 1)

        # Нижняя дека плеера
        deck = QFrame()
        deck.setStyleSheet("""
            QFrame {
                background-color: #121524;
                border: 1px solid rgba(139, 92, 246, 0.35);
                border-radius: 16px;
            }
        """)
        deck_lay = QVBoxLayout(deck)
        deck_lay.setContentsMargins(18, 12, 18, 12)
        deck_lay.setSpacing(8)

        seek_row = QHBoxLayout()
        seek_row.setSpacing(10)
        self.time_pos_lbl = QLabel("0:00")
        self.time_pos_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; border: none; background: transparent;")
        seek_row.addWidget(self.time_pos_lbl)

        self.seek_slider = QSlider(Qt.Horizontal)
        self.seek_slider.setRange(0, 0)
        self.seek_slider.sliderPressed.connect(lambda: setattr(self, "_seeking", True))
        self.seek_slider.sliderReleased.connect(self._on_seek_released)
        self.seek_slider.setStyleSheet("""
            QSlider::groove:horizontal { height: 6px; background: #1E2235; border-radius: 3px; }
            QSlider::handle:horizontal { width: 14px; height: 14px; margin: -4px 0; background: #A78BFA; border-radius: 7px; }
            QSlider::sub-page:horizontal { background: #7C3AED; border-radius: 3px; }
        """)
        seek_row.addWidget(self.seek_slider, 1)

        self.time_dur_lbl = QLabel("0:00")
        self.time_dur_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; border: none; background: transparent;")
        seek_row.addWidget(self.time_dur_lbl)
        deck_lay.addLayout(seek_row)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(10)

        self.now_playing_lbl = QLabel("🎵 Выберите трек или нажмите Play")
        self.now_playing_lbl.setStyleSheet("color: #F8FAFC; font-size: 13px; font-weight: 700; border: none; background: transparent;")
        self.now_playing_lbl.setMinimumWidth(220)
        ctrl_row.addWidget(self.now_playing_lbl, 1)

        self.shuffle_btn = QPushButton("🔀")
        self.shuffle_btn.setFixedSize(34, 34)
        self.shuffle_btn.setCursor(Qt.PointingHandCursor)
        self.shuffle_btn.setToolTip("Перемешать (Shuffle)")
        self.shuffle_btn.clicked.connect(self._toggle_shuffle)
        ctrl_row.addWidget(self.shuffle_btn)

        prev_btn = QPushButton("⏮")
        prev_btn.setFixedSize(36, 36)
        prev_btn.setCursor(Qt.PointingHandCursor)
        prev_btn.setStyleSheet(btn_css)
        prev_btn.clicked.connect(self.ctrl.prev_track)
        ctrl_row.addWidget(prev_btn)

        self.play_btn = QPushButton("▶")
        self.play_btn.setFixedSize(44, 40)
        self.play_btn.setCursor(Qt.PointingHandCursor)
        self.play_btn.setStyleSheet("""
            QPushButton {
                background-color: #7C3AED;
                border: none;
                border-radius: 20px;
                color: #FFFFFF;
                font-size: 15px;
                font-weight: 800;
            }
            QPushButton:hover { background-color: #8B5CF6; }
        """)
        self.play_btn.clicked.connect(self.ctrl.toggle_play_pause)
        ctrl_row.addWidget(self.play_btn)

        next_btn = QPushButton("⏭")
        next_btn.setFixedSize(36, 36)
        next_btn.setCursor(Qt.PointingHandCursor)
        next_btn.setStyleSheet(btn_css)
        next_btn.clicked.connect(lambda: self.ctrl.next_track(auto_advance=False))
        ctrl_row.addWidget(next_btn)

        self.repeat_btn = QPushButton("🔁")
        self.repeat_btn.setFixedSize(56, 34)
        self.repeat_btn.setCursor(Qt.PointingHandCursor)
        self.repeat_btn.setToolTip("Режим повтора (Выкл / Все / Один)")
        self.repeat_btn.clicked.connect(self._cycle_repeat)
        ctrl_row.addWidget(self.repeat_btn)

        ctrl_row.addSpacing(12)
        vol_ico = QLabel("🔊")
        vol_ico.setStyleSheet("color: #A78BFA; font-size: 13px; border: none; background: transparent;")
        ctrl_row.addWidget(vol_ico)

        self.vol_slider = QSlider(Qt.Horizontal)
        self.vol_slider.setFixedWidth(120)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(self.ctrl.store.get_volume())
        self.vol_slider.valueChanged.connect(self._on_volume_changed)
        self.vol_slider.setStyleSheet(self.seek_slider.styleSheet())
        ctrl_row.addWidget(self.vol_slider)

        self.vol_lbl = QLabel(f"{self.ctrl.store.get_volume()}%")
        self.vol_lbl.setFixedWidth(38)
        self.vol_lbl.setStyleSheet("color: #CBD5E1; font-size: 11px; font-weight: 700; border: none; background: transparent;")
        ctrl_row.addWidget(self.vol_lbl)

        deck_lay.addLayout(ctrl_row)
        root.addWidget(deck)

    def _bind_signals(self) -> None:
        self.ctrl.state_changed.connect(self._sync_controls)
        self.ctrl.track_changed.connect(self._on_track_changed)
        self.ctrl.position_changed.connect(self._on_pos_changed)

    def refresh_playlists(self) -> None:
        self.playlists_list.blockSignals(True)
        self.playlists_list.clear()
        active = self.ctrl.store.get_active_playlist()
        selected_row = 0
        for idx, name in enumerate(self.ctrl.store.list_playlist_names()):
            cnt = len(self.ctrl.store.get_tracks(name))
            it = QListWidgetItem(f"🎵 {name} ({cnt})")
            it.setData(Qt.UserRole, name)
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
        self.tr_hdr_lbl.setText(f"🎵 ПЛЕЙЛИСТ «{active.upper()}» • {len(tracks)} ТРЕКОВ")
        cur_p = self.ctrl.current_track_path()
        for i, p_str in enumerate(tracks):
            p = Path(p_str)
            prefix = "▶ " if p_str == cur_p else f"{i + 1}. "
            it = QListWidgetItem(f"{prefix}{p.stem}")
            it.setToolTip(p_str)
            it.setData(Qt.UserRole, p_str)
            self.tracks_list.addItem(it)

    def add_external_files(self, paths: List[str]) -> None:
        active = self.ctrl.store.get_active_playlist() or "Избранное"
        added = self.ctrl.store.add_files(active, paths)
        if added:
            self.refresh_playlists()
            self.refresh_tracks()
            self.toast_requested.emit("Плеер обновлён", f"Добавлено треков в «{active}»: {added}", SVG_CHECK)

    def _on_playlist_selected(self, cur: Optional[QListWidgetItem], _prev) -> None:
        if cur is None:
            return
        name = cur.data(Qt.UserRole)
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

    def _on_track_changed(self, title: str, idx: int, total: int) -> None:
        self.now_playing_lbl.setText(f"🎵 {title} ({idx + 1}/{total})")
        self.refresh_tracks()

    def _on_pos_changed(self, pos_ms: int, dur_ms: int) -> None:
        self.time_pos_lbl.setText(_fmt_ms(pos_ms))
        self.time_dur_lbl.setText(_fmt_ms(dur_ms))
        if not self._seeking:
            self.seek_slider.setRange(0, max(0, dur_ms))
            self.seek_slider.setValue(max(0, min(pos_ms, dur_ms)))

    def _on_seek_released(self) -> None:
        val = self.seek_slider.value()
        self._seeking = False
        self.ctrl.seek_ms(val)

    def _toggle_shuffle(self) -> None:
        cur = self.ctrl.store.get_shuffle()
        self.ctrl.store.set_shuffle(not cur)
        self._sync_controls()

    def _cycle_repeat(self) -> None:
        order = ["off", "all", "one"]
        cur = self.ctrl.store.get_repeat_mode()
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "off"
        self.ctrl.store.set_repeat_mode(nxt)
        self._sync_controls()

    def _on_volume_changed(self, val: int) -> None:
        self.ctrl.set_volume(val)
        self.vol_lbl.setText(f"{val}%")

    def _sync_controls(self) -> None:
        self.play_btn.setText("⏸" if self.ctrl._is_playing else "▶")
        vol = self.ctrl.store.get_volume()
        self.vol_slider.blockSignals(True)
        self.vol_slider.setValue(vol)
        self.vol_slider.blockSignals(False)
        self.vol_lbl.setText(f"{vol}%")

        shuf = self.ctrl.store.get_shuffle()
        self.shuffle_btn.setStyleSheet(
            "QPushButton { background-color: #7C3AED; border-radius: 8px; color: #FFF; font-weight: 700; }"
            if shuf
            else "QPushButton { background-color: #181B29; border: 1px solid #2D324D; border-radius: 8px; color: #94A3B8; }"
        )
        rep = self.ctrl.store.get_repeat_mode()
        rep_txt = {"off": "🔁 Выкл", "all": "🔁 Все", "one": "🔂 1"}[rep]
        self.repeat_btn.setText(rep_txt)
        self.repeat_btn.setStyleSheet(
            "QPushButton { background-color: #7C3AED; border-radius: 8px; color: #FFF; font-size: 11px; font-weight: 700; }"
            if rep != "off"
            else "QPushButton { background-color: #181B29; border: 1px solid #2D324D; border-radius: 8px; color: #94A3B8; font-size: 11px; }"
        )
