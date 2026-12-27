"""
Assistant/disk_cleaner_view.py - Модуль анализа и очистки дискового пространства (OLED TreeSize UI).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional, Tuple

from PySide6 import QtCore, QtGui
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from disk_analyzer import DiskAnalyzerService, DriveInfoDTO, FileItemDTO, QuickCleanReportDTO
from ui_theme import (
    SVG_CHECK,
    SVG_COPY,
    SVG_FILE,
    SVG_FOLDER,
    SVG_FOLDER_OPEN,
    SVG_INFO,
    SVG_LOCK,
    SVG_PLAY,
    SVG_SEARCH,
    SVG_SHIELD,
    SVG_TRASH,
    create_svg_icon,
)
from workers import DiskScanWorker, QuickCleanWorker


class DeleteConfirmDialog(QDialog):
    """
    Модальное окно подтверждения удаления файлов и папок в стиле OLED.
    """

    def __init__(
        self,
        item_name: str,
        item_path: str,
        size_str: str,
        is_batch: bool = False,
        count: int = 1,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Подтверждение удаления")
        self.setFixedSize(520, 320)
        self._recycle = True
        self.setStyleSheet(
            "QDialog { background-color: #050507; border: 1px solid #22222A; border-radius: 14px; }"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        t_ic = QLabel()
        t_ic.setFixedSize(18, 18)
        t_ic.setPixmap(create_svg_icon(SVG_TRASH, "#EF4444", "#EF4444", 16).pixmap(16, 16))
        title_row.addWidget(t_ic)

        title_text = f"Удаление выбранных объектов ({count} шт.)" if is_batch else "Удаление объекта"
        title_lbl = QLabel(title_text)
        title_lbl.setProperty("role", "h2")
        title_row.addWidget(title_lbl)
        title_row.addStretch()
        layout.addLayout(title_row)

        info_frame = QFrame()
        info_frame.setProperty("variant", "card")
        info_lay = QVBoxLayout(info_frame)
        info_lay.setContentsMargins(14, 12, 14, 12)
        info_lay.setSpacing(4)

        name_lbl = QLabel(f"{item_name}  ·  {size_str}")
        name_lbl.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 600; background: transparent;")
        path_lbl = QLabel(item_path)
        path_lbl.setWordWrap(True)
        path_lbl.setStyleSheet(
            "color: #71717A; font-family: 'JetBrains Mono', monospace; font-size: 11px; background: transparent;"
        )
        info_lay.addWidget(name_lbl)
        info_lay.addWidget(path_lbl)
        layout.addWidget(info_frame)

        seg_box = QFrame()
        seg_box.setProperty("variant", "segmented")
        seg_lay = QHBoxLayout(seg_box)
        seg_lay.setContentsMargins(3, 3, 3, 3)
        seg_lay.setSpacing(3)

        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)

        self.btn_recycle = QPushButton(" В Корзину (Безопасно)")
        self.btn_recycle.setProperty("variant", "segment")
        self.btn_recycle.setCheckable(True)
        self.btn_recycle.setFixedHeight(32)
        self.btn_recycle.setIcon(create_svg_icon(SVG_TRASH, "#A1A1AA", "#FFFFFF", 14))
        self.btn_recycle.setIconSize(QSize(14, 14))
        self.btn_recycle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_recycle.clicked.connect(lambda: self._set_mode(True))
        self._mode_group.addButton(self.btn_recycle)
        seg_lay.addWidget(self.btn_recycle, 1)

        self.btn_permanent = QPushButton(" Удалить навсегда")
        self.btn_permanent.setProperty("variant", "segment")
        self.btn_permanent.setCheckable(True)
        self.btn_permanent.setFixedHeight(32)
        self.btn_permanent.setIcon(create_svg_icon(SVG_SHIELD, "#A1A1AA", "#EF4444", 14))
        self.btn_permanent.setIconSize(QSize(14, 14))
        self.btn_permanent.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_permanent.clicked.connect(lambda: self._set_mode(False))
        self._mode_group.addButton(self.btn_permanent)
        seg_lay.addWidget(self.btn_permanent, 1)

        layout.addWidget(seg_box)

        self.hint_row = QHBoxLayout()
        self.hint_row.setSpacing(6)
        self.hint_icon = QLabel()
        self.hint_icon.setFixedSize(14, 14)
        self.hint_icon.setPixmap(create_svg_icon(SVG_INFO, "#71717A", "#71717A", 13).pixmap(13, 13))
        self.hint_lbl = QLabel("Объекты будут перемещены в Корзину Windows с возможностью восстановления.")
        self.hint_lbl.setWordWrap(True)
        self.hint_lbl.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        self.hint_row.addWidget(self.hint_icon)
        self.hint_row.addWidget(self.hint_lbl, 1)
        layout.addLayout(self.hint_row)

        layout.addStretch()

        btn_box = QHBoxLayout()
        btn_box.setSpacing(8)
        btn_box.addStretch()

        cancel_btn = QPushButton("Отмена")
        cancel_btn.setProperty("variant", "ghost")
        cancel_btn.setFixedHeight(34)
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btn_box.addWidget(cancel_btn)

        self.del_btn = QPushButton(" Удалить")
        self.del_btn.setProperty("variant", "danger")
        self.del_btn.setFixedHeight(34)
        self.del_btn.setIcon(create_svg_icon(SVG_TRASH, "#EF4444", "#FFFFFF", 14))
        self.del_btn.setIconSize(QSize(14, 14))
        self.del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.del_btn.clicked.connect(self.accept)
        btn_box.addWidget(self.del_btn)

        layout.addLayout(btn_box)
        self._set_mode(True)

    def _set_mode(self, recycle: bool) -> None:
        self._recycle = recycle
        self.btn_recycle.setChecked(recycle)
        self.btn_permanent.setChecked(not recycle)
        self.btn_recycle.setProperty("active", "true" if recycle else "false")
        self.btn_permanent.setProperty("active", "true" if not recycle else "false")
        for b in (self.btn_recycle, self.btn_permanent):
            b.style().unpolish(b)
            b.style().polish(b)
        if recycle:
            self.hint_icon.setPixmap(create_svg_icon(SVG_INFO, "#71717A", "#71717A", 13).pixmap(13, 13))
            self.hint_lbl.setText("Объекты будут перемещены в Корзину Windows с возможностью восстановления.")
            self.hint_lbl.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        else:
            self.hint_icon.setPixmap(create_svg_icon(SVG_INFO, "#EF4444", "#EF4444", 13).pixmap(13, 13))
            self.hint_lbl.setText("Данные будут удалены навсегда без возможности восстановления.")
            self.hint_lbl.setStyleSheet("color: #EF4444; font-size: 11px; background: transparent;")

    @property
    def to_recycle_bin(self) -> bool:
        return self._recycle


class DiskCleanerView(QWidget):
    """
    Полноэкранный модуль «Анализ и очистка диска» (OLED TreeSize UI).
    """

    back_to_chat_requested = Signal()
    toast_requested = Signal(str, str, str)

    def __init__(self, disk_analyzer: DiskAnalyzerService, parent=None):
        super().__init__(parent)
        self.disk_analyzer = disk_analyzer
        self.drives: List[DriveInfoDTO] = []
        self.current_drive: Optional[DriveInfoDTO] = None
        self.scan_worker: Optional[DiskScanWorker] = None
        self.clean_worker: Optional[QuickCleanWorker] = None
        self.current_root_items: List[FileItemDTO] = []

        self._build_ui()

    def _build_ui(self):
        self.setObjectName("DiskCleanerViewContainer")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        header_text_box = QVBoxLayout()
        header_text_box.setSpacing(2)

        main_title = QLabel("Анализ и очистка диска")
        main_title.setProperty("role", "h1")
        subtitle = QLabel("Анализ дискового пространства, визуализация тяжелых папок и безопасная очистка")
        subtitle.setProperty("role", "subtitle")
        header_text_box.addWidget(main_title)
        header_text_box.addWidget(subtitle)
        layout.addLayout(header_text_box)

        controls_card = QFrame()
        controls_card.setObjectName("MemoryStatsCard")
        controls_card.setProperty("variant", "card")
        controls_layout = QVBoxLayout(controls_card)
        controls_layout.setContentsMargins(16, 14, 16, 14)
        controls_layout.setSpacing(10)

        row1 = QHBoxLayout()
        row1.setSpacing(10)

        drive_lbl = QLabel("Диск:")
        drive_lbl.setProperty("role", "caption")
        row1.addWidget(drive_lbl)

        self.drive_combo = QComboBox()
        self.drive_combo.setMinimumWidth(300)
        self.drive_combo.setFixedHeight(34)
        self.drive_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.drive_combo.currentIndexChanged.connect(self._on_drive_changed)
        row1.addWidget(self.drive_combo)

        self.scan_btn = QPushButton(" Сканировать диск")
        self.scan_btn.setProperty("variant", "primary")
        self.scan_btn.setFixedHeight(34)
        self.scan_btn.setIcon(create_svg_icon(SVG_SEARCH, "#FFFFFF", "#FFFFFF", 14))
        self.scan_btn.setIconSize(QSize(14, 14))
        self.scan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.scan_btn.clicked.connect(self._start_scan)
        row1.addWidget(self.scan_btn)

        self.quick_clean_btn = QPushButton(" Быстрая очистка кэша")
        self.quick_clean_btn.setProperty("variant", "secondary")
        self.quick_clean_btn.setFixedHeight(34)
        self.quick_clean_btn.setIcon(create_svg_icon(SVG_TRASH, "#A1A1AA", "#F4F4F5", 14))
        self.quick_clean_btn.setIconSize(QSize(14, 14))
        self.quick_clean_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.quick_clean_btn.clicked.connect(self._run_quick_clean)
        row1.addWidget(self.quick_clean_btn)

        row1.addStretch()
        controls_layout.addLayout(row1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setFixedHeight(5)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setVisible(False)
        controls_layout.addWidget(self.progress_bar)

        self.scan_status_lbl = QLabel("")
        self.scan_status_lbl.setProperty("role", "caption")
        self.scan_status_lbl.setVisible(False)
        controls_layout.addWidget(self.scan_status_lbl)

        layout.addWidget(controls_card)

        self.bars_card = QFrame()
        self.bars_card.setObjectName("MemoryStatsCard")
        self.bars_card.setProperty("variant", "card")
        bars_layout = QVBoxLayout(self.bars_card)
        bars_layout.setContentsMargins(16, 12, 16, 12)
        bars_layout.setSpacing(8)

        bars_title_box = QHBoxLayout()
        bars_title = QLabel("Карта использования диска")
        bars_title.setProperty("role", "h2")
        bars_title_box.addWidget(bars_title)
        bars_title_box.addStretch()
        self._disk_legend_lbl = QLabel("Игры/Программы · Система · Кэш/Temp · Свободно")
        self._disk_legend_lbl.setStyleSheet(
            "color: #71717A; font-family: 'JetBrains Mono', monospace; font-size: 11px; background: transparent;"
        )
        bars_title_box.addWidget(self._disk_legend_lbl)
        bars_layout.addLayout(bars_title_box)

        self._seg_bar_frame = QFrame()
        self._seg_bar_frame.setFixedHeight(10)
        self._seg_bar_frame.setStyleSheet("background: #121217; border: 1px solid #18181D; border-radius: 5px;")
        seg_lay = QHBoxLayout(self._seg_bar_frame)
        seg_lay.setContentsMargins(1, 1, 1, 1)
        seg_lay.setSpacing(2)
        self._seg_apps = QFrame(); self._seg_apps.setStyleSheet("background: #8B5CF6; border-radius: 3px; border: none;")
        self._seg_sys = QFrame(); self._seg_sys.setStyleSheet("background: #6366F1; border-radius: 3px; border: none;")
        self._seg_temp = QFrame(); self._seg_temp.setStyleSheet("background: #F59E0B; border-radius: 3px; border: none;")
        self._seg_free = QFrame(); self._seg_free.setStyleSheet("background: #1E1E26; border-radius: 3px; border: none;")
        seg_lay.addWidget(self._seg_apps, 40)
        seg_lay.addWidget(self._seg_sys, 25)
        seg_lay.addWidget(self._seg_temp, 5)
        seg_lay.addWidget(self._seg_free, 30)
        bars_layout.addWidget(self._seg_bar_frame)

        self.bars_container = QVBoxLayout()
        self.bars_container.setSpacing(4)
        bars_layout.addLayout(self.bars_container)

        layout.addWidget(self.bars_card)

        self.tree_card = QFrame()
        self.tree_card.setObjectName("MemoryStatsCard")
        self.tree_card.setProperty("variant", "card")
        tree_layout = QVBoxLayout(self.tree_card)
        tree_layout.setContentsMargins(16, 12, 16, 12)
        tree_layout.setSpacing(10)

        tree_hdr = QHBoxLayout()
        tree_hdr.setSpacing(10)
        tree_title = QLabel("Проводник хранилища")
        tree_title.setProperty("role", "h2")
        tree_hdr.addWidget(tree_title)
        tree_hdr.addStretch()

        self.selected_count_lbl = QLabel("Выбрано: 0 объектов (0.0 МБ)")
        self.selected_count_lbl.setProperty("role", "caption")
        tree_hdr.addWidget(self.selected_count_lbl)

        self.batch_del_btn = QPushButton(" Удалить выбранные")
        self.batch_del_btn.setProperty("variant", "danger")
        self.batch_del_btn.setFixedHeight(28)
        self.batch_del_btn.setIcon(create_svg_icon(SVG_TRASH, "#EF4444", "#FFFFFF", 13))
        self.batch_del_btn.setIconSize(QSize(13, 13))
        self.batch_del_btn.setEnabled(False)
        self.batch_del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.batch_del_btn.clicked.connect(self._on_batch_delete_clicked)
        tree_hdr.addWidget(self.batch_del_btn)

        tree_layout.addLayout(tree_hdr)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(5)
        self.tree.setHeaderLabels(["Имя папки / файла", "Размер", "% диска", "Дата изменения", "Действия"])
        self.tree.setIconSize(QSize(15, 15))
        self.tree.setIndentation(18)

        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.tree.setColumnWidth(4, 150)

        try:
            from Assistant.ui_theme import _ensure_qss_svg_assets
            _chk_path, _, _ = _ensure_qss_svg_assets()
        except Exception:
            _chk_path = ""
        _chk_img = f"image: url({_chk_path});" if _chk_path else ""
        _tree_qss = f"""
            QTreeWidget {{
                background-color: #0B0B0E;
                border: 1px solid #18181D;
                border-radius: 10px;
                color: #F4F4F5;
                outline: none;
            }}
            QTreeWidget::item {{
                min-height: 36px;
                border-bottom: 1px solid #141419;
                padding: 4px 8px;
            }}
            QTreeWidget::item:hover {{
                background-color: #121217;
            }}
            QTreeWidget::item:selected {{
                background-color: rgba(139, 92, 246, 0.14);
                color: #FFFFFF;
            }}
            QTreeWidget::indicator {{
                width: 15px;
                height: 15px;
                border-radius: 4px;
                background-color: #121217;
                border: 1px solid #2C2C36;
            }}
            QTreeWidget::indicator:hover {{
                border: 1px solid #8B5CF6;
            }}
            QTreeWidget::indicator:checked {{
                background-color: #8B5CF6;
                border: 1px solid #8B5CF6;
                {_chk_img}
            }}
            QHeaderView::section {{
                background-color: #0B0B0E;
                color: #71717A;
                border: none;
                border-bottom: 1px solid #18181D;
                padding: 8px 10px;
                font-weight: 600;
                font-size: 11px;
            }}
            QTableCornerButton::section {{
                background-color: #0B0B0E;
                border: none;
            }}
            QScrollBar:vertical {{
                border: none;
                background: #050507;
                width: 6px;
                margin: 0px;
            }}
            QScrollBar::handle:vertical {{
                background: #22222A;
                min-height: 24px;
                border-radius: 3px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: #3A3A46;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                border: none;
                background: none;
                height: 0px;
                width: 0px;
            }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
                background: none;
            }}
            QScrollBar:horizontal {{
                border: none;
                background: #050507;
                height: 6px;
                margin: 0px;
            }}
            QScrollBar::handle:horizontal {{
                background: #22222A;
                min-width: 24px;
                border-radius: 3px;
            }}
            QScrollBar::handle:horizontal:hover {{
                background: #3A3A46;
            }}
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
                border: none;
                background: none;
                width: 0px;
                height: 0px;
            }}
            QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
                background: none;
            }}
        """
        self.tree.setStyleSheet(_tree_qss)
        header.setStyleSheet(
            "QHeaderView { background-color: #0B0B0E; border: none; }"
            "QHeaderView::section { background-color: #0B0B0E; color: #71717A; border: none; "
            "border-bottom: 1px solid #18181D; padding: 8px 10px; font-weight: 600; font-size: 11px; }"
        )

        self.tree.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tree.itemExpanded.connect(self._on_item_expanded)
        self.tree.itemChanged.connect(self._on_item_checked)
        self.tree.itemClicked.connect(self._on_item_clicked)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        tree_layout.addWidget(self.tree, 1)

        layout.addWidget(self.tree_card, 1)
        self.refresh_drives()

    def _cancel_active_scan(self):
        if self.scan_worker:
            try:
                self.scan_worker.progress.disconnect()
                self.scan_worker.finished.disconnect()
                self.scan_worker.error.disconnect()
            except Exception:
                pass
            if self.scan_worker.isRunning():
                self.scan_worker.stop()
            self.scan_worker = None

    def refresh_drives(self):
        if self.drive_combo.count() == 0 or not self.drives:
            self.drives = self.disk_analyzer.get_available_drives()
            self.drive_combo.blockSignals(True)
            self.drive_combo.clear()
            for d in self.drives:
                self.drive_combo.addItem(d.display_text, d)
            self.drive_combo.blockSignals(False)

            if self.drives:
                self.current_drive = self.drives[0]

    def _on_drive_changed(self, idx: int):
        if 0 <= idx < len(self.drives):
            self._cancel_active_scan()
            self.current_drive = self.drives[idx]
            self.scan_btn.setEnabled(True)
            self.scan_btn.setText(" Сканировать диск")
            self.progress_bar.setVisible(False)
            self.scan_status_lbl.setText(
                f"Выбран диск {self.current_drive.mountpoint}. Нажмите «Сканировать диск» для запуска анализа."
            )
            self.scan_status_lbl.setVisible(True)

    def _start_scan(self):
        if not self.current_drive:
            return

        self._cancel_active_scan()

        self.scan_btn.setEnabled(False)
        self.scan_btn.setText(" Сканирование...")
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.scan_status_lbl.setText(f"Инициализация сканирования диска {self.current_drive.mountpoint}...")
        self.scan_status_lbl.setVisible(True)

        self.scan_worker = DiskScanWorker(
            self.disk_analyzer,
            self.current_drive.mountpoint,
            self.current_drive.used_bytes,
        )
        self.scan_worker.progress.connect(self._on_scan_progress)
        self.scan_worker.finished.connect(self._on_scan_finished)
        self.scan_worker.error.connect(self._on_scan_error)
        self.scan_worker.start()

    def _on_scan_progress(self, pct: int, current_name: str):
        self.progress_bar.setValue(pct)
        self.scan_status_lbl.setText(f"Сканирование: {current_name} ({pct}%)")

    def _on_scan_finished(self, items: List[FileItemDTO]):
        self.current_root_items = items
        self.progress_bar.setVisible(False)
        self.scan_status_lbl.setVisible(False)
        self.scan_btn.setEnabled(True)
        self.scan_btn.setText(" Сканировать диск")

        self._populate_top_bars(items)
        self._populate_tree(items)

    def _on_scan_error(self, err_msg: str):
        self.progress_bar.setVisible(False)
        self.scan_status_lbl.setText(f"Ошибка сканирования: {err_msg}")
        self.scan_btn.setEnabled(True)
        self.scan_btn.setText(" Сканировать диск")

    def _populate_top_bars(self, items: List[FileItemDTO]):
        while self.bars_container.count():
            it = self.bars_container.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        drive = getattr(self, "current_drive", None)
        total_b = max(1, int(getattr(drive, "total_bytes", 0) or 1))
        free_b = max(0, int(getattr(drive, "free_bytes", 0) or 0))
        used_b = max(0, total_b - free_b)

        sys_b = 0
        temp_b = 0
        for item in items:
            low = (item.name or "").lower()
            if low in ("windows", "programdata", "system volume information"):
                sys_b += int(item.size_bytes or 0)
            elif any(k in low for k in ("temp", "cache", "tmp", "$recycle")):
                temp_b += int(item.size_bytes or 0)
        apps_b = max(0, used_b - sys_b - temp_b)

        def _pct(b: int) -> int:
            return max(1, int(round((b / float(total_b)) * 100))) if b > 0 else 0

        seg_lay = self._seg_bar_frame.layout()
        if seg_lay is not None:
            seg_lay.setStretch(0, max(1, _pct(apps_b)))
            seg_lay.setStretch(1, max(1, _pct(sys_b)))
            seg_lay.setStretch(2, max(1, _pct(temp_b)))
            seg_lay.setStretch(3, max(1, _pct(free_b)))

        def _gb(b: int) -> str:
            return f"{b / (1024 ** 3):.1f} ГБ"

        self._disk_legend_lbl.setText(
            f"● Игры/Программы {_gb(apps_b)}  ·  ● Система {_gb(sys_b)}  ·  ● Кэш/Temp {_gb(temp_b)}  ·  Свободно {_gb(free_b)}"
        )

    def _populate_tree(self, items: List[FileItemDTO]):
        self.tree.blockSignals(True)
        self.tree.clear()

        for it in items:
            node = self._create_tree_node(it)
            self.tree.addTopLevelItem(node)
            self._attach_action_widget(node, it)

        self.tree.blockSignals(False)
        self._update_selected_info()

    def _create_tree_node(self, it: FileItemDTO) -> QTreeWidgetItem:
        node = QTreeWidgetItem([
            it.name,
            it.size_formatted,
            f"{it.percent_of_disk}%",
            it.modified_time,
            "",
        ])
        node.setIcon(
            0,
            create_svg_icon(
                SVG_FOLDER if it.is_dir else SVG_FILE,
                "#A1A1AA" if it.is_dir else "#71717A",
                "#F4F4F5",
                14,
            ),
        )
        node.setData(0, Qt.ItemDataRole.UserRole, it.path)
        node.setData(1, Qt.ItemDataRole.UserRole, it.size_bytes)
        protected_names = {
            "windows", "program files", "program files (x86)", "programdata",
            "system volume information", "$recycle.bin", "recovery",
            "pagefile.sys", "hiberfil.sys", "swapfile.sys", "bootmgr",
        }
        eff_protected = bool(it.is_protected or (it.name or "").strip().lower() in protected_names)
        node.setData(2, Qt.ItemDataRole.UserRole, eff_protected)
        node.setData(3, Qt.ItemDataRole.UserRole, it.is_dir)

        if not eff_protected:
            node.setCheckState(0, Qt.CheckState.Unchecked)
        else:
            node.setFlags(node.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
            node.setData(0, Qt.ItemDataRole.CheckStateRole, None)
            node.setToolTip(0, "Системный объект Windows: защищен от удаления")

        if it.is_dir and it.has_children:
            dummy = QTreeWidgetItem(["Загрузка..."])
            node.addChild(dummy)

        return node

    def _attach_action_widget(self, node: QTreeWidgetItem, it: FileItemDTO):
        action_widget = QWidget()
        action_widget.setStyleSheet("background: transparent;")
        act_lay = QHBoxLayout(action_widget)
        act_lay.setContentsMargins(4, 2, 4, 2)
        act_lay.setSpacing(6)

        if it.is_protected:
            prot_box = QWidget()
            prot_box.setStyleSheet("background: transparent;")
            p_lay = QHBoxLayout(prot_box)
            p_lay.setContentsMargins(0, 0, 0, 0)
            p_lay.setSpacing(4)
            p_ic = QLabel()
            p_ic.setFixedSize(12, 12)
            p_ic.setPixmap(create_svg_icon(SVG_LOCK, "#52525B", "#52525B", 11).pixmap(11, 11))
            prot_lbl = QLabel("Системный")
            prot_lbl.setStyleSheet("color: #52525B; font-size: 11px; font-weight: 500; background: transparent;")
            p_lay.addWidget(p_ic)
            p_lay.addWidget(prot_lbl)
            act_lay.addWidget(prot_box)
        else:
            del_btn = QPushButton()
            del_btn.setProperty("variant", "ghost")
            del_btn.setFixedSize(26, 26)
            del_btn.setToolTip("Удалить объект")
            del_btn.setIcon(create_svg_icon(SVG_TRASH, "#71717A", "#EF4444", 14))
            del_btn.setIconSize(QSize(14, 14))
            del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            del_btn.clicked.connect(
                lambda _ch=False, p=it.path, sz=it.size_formatted, nm=it.name: self._on_delete_single(nm, p, sz)
            )
            act_lay.addWidget(del_btn)

        expl_btn = QPushButton()
        expl_btn.setProperty("variant", "ghost")
        expl_btn.setFixedSize(26, 26)
        expl_btn.setToolTip("Открыть в Проводнике Windows")
        expl_btn.setIcon(create_svg_icon(SVG_FOLDER_OPEN, "#71717A", "#F4F4F5", 14))
        expl_btn.setIconSize(QSize(14, 14))
        expl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        expl_btn.clicked.connect(lambda _ch=False, p=it.path: self.disk_analyzer.open_in_explorer(p))
        act_lay.addWidget(expl_btn)
        act_lay.addStretch()

        self.tree.setItemWidget(node, 4, action_widget)

    def _on_item_expanded(self, item: QTreeWidgetItem):
        if item.childCount() == 1 and item.child(0).text(0) == "Загрузка...":
            item.takeChild(0)
            path = item.data(0, Qt.ItemDataRole.UserRole)
            if path and self.current_drive:
                sub_items = self.disk_analyzer.scan_path(path, disk_used_bytes=self.current_drive.used_bytes)
                for sub in sub_items:
                    child_node = self._create_tree_node(sub)
                    item.addChild(child_node)
                    self._attach_action_widget(child_node, sub)

    def _on_item_clicked(self, item: QTreeWidgetItem, col: int):
        if col < 4:
            is_dir = item.data(3, Qt.ItemDataRole.UserRole)
            if is_dir and (item.childCount() > 0 or item.data(0, Qt.ItemDataRole.UserRole)):
                item.setExpanded(not item.isExpanded())

    def _on_item_double_clicked(self, item: QTreeWidgetItem, col: int):
        path = item.data(0, Qt.ItemDataRole.UserRole)
        is_dir = item.data(3, Qt.ItemDataRole.UserRole)
        if not path or not os.path.exists(path):
            return

        if is_dir:
            self.disk_analyzer.open_in_explorer(path)
        else:
            try:
                os.startfile(path)
            except Exception:
                self.disk_analyzer.open_in_explorer(path)

    def _show_context_menu(self, pos: QtCore.QPoint):
        item = self.tree.itemAt(pos)
        if not item:
            return
        path = item.data(0, Qt.ItemDataRole.UserRole)
        if not path or not os.path.exists(path):
            return

        is_protected = item.data(2, Qt.ItemDataRole.UserRole)
        is_dir = item.data(3, Qt.ItemDataRole.UserRole)
        name = Path(path).name
        size_str = item.text(1)

        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background-color: #0B0B0E; color: #F4F4F5; border: 1px solid #22222A; border-radius: 8px; padding: 4px; }"
            "QMenu::item { padding: 6px 16px 6px 10px; border-radius: 5px; font-size: 12px; }"
            "QMenu::item:selected { background-color: #18181E; color: #FFFFFF; }"
            "QMenu::separator { height: 1px; background-color: #18181D; margin: 4px 6px; }"
        )

        act_open = menu.addAction(
            create_svg_icon(SVG_FOLDER_OPEN if is_dir else SVG_PLAY, "#A1A1AA", "#F4F4F5", 13),
            "Открыть папку" if is_dir else "Открыть",
        )
        act_explorer = menu.addAction(
            create_svg_icon(SVG_FOLDER, "#A1A1AA", "#F4F4F5", 13),
            "Показать в Проводнике Windows",
        )
        act_copy = menu.addAction(
            create_svg_icon(SVG_COPY, "#A1A1AA", "#F4F4F5", 13),
            "Скопировать путь",
        )
        menu.addSeparator()

        act_delete = None
        if not is_protected:
            act_delete = menu.addAction(
                create_svg_icon(SVG_TRASH, "#EF4444", "#EF4444", 13),
                "Удалить объект...",
            )

        chosen = menu.exec(self.tree.viewport().mapToGlobal(pos))
        if not chosen:
            return

        if chosen == act_open:
            if is_dir:
                self.disk_analyzer.open_in_explorer(path)
            else:
                try:
                    os.startfile(path)
                except Exception:
                    self.disk_analyzer.open_in_explorer(path)
        elif chosen == act_explorer:
            self.disk_analyzer.open_in_explorer(path)
        elif chosen == act_copy:
            clipboard = QtGui.QGuiApplication.clipboard()
            clipboard.setText(path)
            self.toast_requested.emit("Путь скопирован", f"Путь «{name}» скопирован в буфер обмена.", SVG_CHECK)
        elif act_delete and chosen == act_delete:
            self._on_delete_single(name, path, size_str)

    def _scroll_to_and_expand_path(self, target_path: str):
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if item.data(0, Qt.ItemDataRole.UserRole) == target_path:
                self.tree.setCurrentItem(item)
                self.tree.scrollToItem(item)
                if item.childCount() > 0 and not item.isExpanded():
                    item.setExpanded(True)
                break

    def _on_item_checked(self, item: QTreeWidgetItem, col: int):
        if col == 0:
            self._update_selected_info()

    def _update_selected_info(self):
        selected_paths, total_bytes = self._get_selected_items()
        count = len(selected_paths)
        size_str = self.disk_analyzer.format_size(total_bytes)
        self.selected_count_lbl.setText(f"Выбрано: {count} объектов ({size_str})")
        self.batch_del_btn.setEnabled(count > 0)
        self.batch_del_btn.setText(
            f" Удалить выбранные ({count})" if count > 0 else " Удалить выбранные"
        )

    def _get_selected_items(self) -> Tuple[List[str], int]:
        selected: List[str] = []
        total_sz = 0

        def _traverse(node: QTreeWidgetItem):
            nonlocal total_sz
            if node.checkState(0) == Qt.CheckState.Checked:
                p = node.data(0, Qt.ItemDataRole.UserRole)
                sz = node.data(1, Qt.ItemDataRole.UserRole) or 0
                if p:
                    selected.append(p)
                    total_sz += sz
            for i in range(node.childCount()):
                _traverse(node.child(i))

        for i in range(self.tree.topLevelItemCount()):
            _traverse(self.tree.topLevelItem(i))

        return selected, total_sz

    def _on_delete_single(self, name: str, path: str, size_str: str):
        dlg = DeleteConfirmDialog(name, path, size_str, is_batch=False, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            res = self.disk_analyzer.delete_item(path, to_recycle_bin=dlg.to_recycle_bin)
            if res.get("success"):
                self.toast_requested.emit("Удаление выполнено", res.get("message", ""), SVG_CHECK)
                self._start_scan()
            else:
                self.toast_requested.emit("Ошибка удаления", res.get("message", ""), SVG_INFO)

    def _on_batch_delete_clicked(self):
        selected_paths, total_bytes = self._get_selected_items()
        if not selected_paths:
            return

        size_str = self.disk_analyzer.format_size(total_bytes)
        dlg = DeleteConfirmDialog(
            f"{len(selected_paths)} выбранных объектов",
            "Несколько путей",
            size_str,
            is_batch=True,
            count=len(selected_paths),
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            res = self.disk_analyzer.batch_delete(selected_paths, to_recycle_bin=dlg.to_recycle_bin)
            if res.get("success"):
                self.toast_requested.emit("Пакетное удаление", res.get("message", ""), SVG_CHECK)
                self._start_scan()
            else:
                self.toast_requested.emit("Ошибка", res.get("message", ""), SVG_INFO)

    def _run_quick_clean(self):
        self.quick_clean_btn.setEnabled(False)
        self.quick_clean_btn.setText(" Очистка...")
        QApplication.processEvents()

        self.clean_worker = QuickCleanWorker(self.disk_analyzer)
        self.clean_worker.finished.connect(self._on_quick_clean_finished)
        self.clean_worker.start()

    def _on_quick_clean_finished(self, rep: QuickCleanReportDTO):
        self.quick_clean_btn.setEnabled(True)
        self.quick_clean_btn.setText(" Быстрая очистка кэша")

        freed = rep.total_freed_mb
        cnt = rep.items_deleted
        msg = f"Освобождено ~{freed} МБ временного кэша и удалено {cnt} файлов."
        self.toast_requested.emit("Быстрая очистка кэша", msg, SVG_CHECK)
        self.refresh_drives()
