"""
disk_cleaner_view.py - Модуль анализа и очистки дискового пространства (TreeSize UI).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional, Tuple

from PySide6 import QtCore, QtGui
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from disk_analyzer import DiskAnalyzerService, DriveInfoDTO, FileItemDTO, QuickCleanReportDTO
from ui_theme import SVG_CHECK, SVG_INFO
from workers import DiskScanWorker, QuickCleanWorker


class DeleteConfirmDialog(QDialog):
    """
    Модальное окно подтверждения удаления файлов и папок.
    Позволяет выбрать безопасное перемещение в Корзину или безвозвратное удаление.
    """

    def __init__(self, item_name: str, item_path: str, size_str: str, is_batch: bool = False, count: int = 1, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Подтверждение удаления")
        self.setFixedSize(540, 340)
        self.setStyleSheet("""
            QDialog {
                background-color: #090a0f;
                border: 1px solid #1e293b;
                border-radius: 12px;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        title_text = f"УДАЛЕНИЕ ВЫБРАННЫХ ОБЪЕКТОВ ({count} шт.)" if is_batch else "УДАЛЕНИЕ ОБЪЕКТА"
        title_lbl = QLabel(title_text)
        title_lbl.setStyleSheet("color: #f87171; font-size: 15px; font-weight: 700; letter-spacing: 0.5px;")
        layout.addWidget(title_lbl)

        info_frame = QFrame()
        info_frame.setStyleSheet("""
            QFrame {
                background-color: #0f1117;
                border: 1px solid #1e2536;
                border-radius: 8px;
                padding: 10px;
            }
        """)
        info_lay = QVBoxLayout(info_frame)
        info_lay.setSpacing(4)

        name_lbl = QLabel(f"Объект: {item_name}  •  Объем: {size_str}")
        name_lbl.setStyleSheet("color: #ffffff; font-size: 13px; font-weight: 600;")
        path_lbl = QLabel(f"Путь: {item_path}")
        path_lbl.setWordWrap(True)
        path_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
        info_lay.addWidget(name_lbl)
        info_lay.addWidget(path_lbl)
        layout.addWidget(info_frame)

        self.rb_recycle = QRadioButton("Переместить в Корзину Windows (Безопасный режим)")
        self.rb_recycle.setChecked(True)
        self.rb_recycle.setCursor(Qt.PointingHandCursor)
        self.rb_recycle.setStyleSheet("color: #60a5fa; font-size: 13px; font-weight: 600;")
        layout.addWidget(self.rb_recycle)

        sub_rec = QLabel("   Файлы будут помещены в Корзину, откуда их можно восстановить.")
        sub_rec.setStyleSheet("color: #64748b; font-size: 11px;")
        layout.addWidget(sub_rec)

        self.rb_permanent = QRadioButton("Удалить безвозвратно с диска")
        self.rb_permanent.setCursor(Qt.PointingHandCursor)
        self.rb_permanent.setStyleSheet("color: #ef4444; font-size: 13px; font-weight: 600;")
        layout.addWidget(self.rb_permanent)

        sub_perm = QLabel("   ⚠️ Внимание: данные будут стерты навсегда без возможности восстановления.")
        sub_perm.setStyleSheet("color: #f87171; font-size: 11px;")
        layout.addWidget(sub_perm)

        layout.addStretch()

        btn_box = QHBoxLayout()
        btn_box.setSpacing(10)

        cancel_btn = QPushButton("ОТМЕНА")
        cancel_btn.setCursor(Qt.PointingHandCursor)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #1e293b;
                color: #e2e8f0;
                border: 1px solid #334155;
                border-radius: 6px;
                padding: 9px 20px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #334155;
            }
        """)
        cancel_btn.clicked.connect(self.reject)
        btn_box.addWidget(cancel_btn)

        self.del_btn = QPushButton("ПОДТВЕРДИТЬ УДАЛЕНИЕ")
        self.del_btn.setCursor(Qt.PointingHandCursor)
        self.del_btn.setStyleSheet("""
            QPushButton {
                background-color: #dc2626;
                color: #ffffff;
                border: none;
                border-radius: 6px;
                padding: 9px 20px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #ef4444;
            }
        """)
        self.del_btn.clicked.connect(self.accept)
        btn_box.addWidget(self.del_btn)

        layout.addLayout(btn_box)

    @property
    def to_recycle_bin(self) -> bool:
        return self.rb_recycle.isChecked()


class DiskCleanerView(QWidget):
    """
    Полноэкранный модуль «Очистка диска и Анализ хранилища» (WinDirStat / TreeSize UI).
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
        layout.setContentsMargins(28, 20, 28, 20)
        layout.setSpacing(14)

        top_bar = QHBoxLayout()
        header_text_box = QVBoxLayout()
        header_text_box.setSpacing(4)

        main_title = QLabel("Анализ и очистка диска")
        main_title.setStyleSheet("color: #FFFFFF; font-size: 20px; font-weight: 700; letter-spacing: 0.3px;")
        subtitle = QLabel("Анализ дискового пространства, визуализация тяжелых папок и безопасная очистка")
        subtitle.setStyleSheet("color: #94A3B8; font-size: 12px;")
        header_text_box.addWidget(main_title)
        header_text_box.addWidget(subtitle)
        top_bar.addLayout(header_text_box)
        top_bar.addStretch()

        back_btn = QPushButton("  ← В диалог")
        back_btn.setObjectName("UtilityGithubBtn")
        back_btn.setCursor(Qt.PointingHandCursor)
        back_btn.clicked.connect(self.back_to_chat_requested.emit)
        top_bar.addWidget(back_btn)
        layout.addLayout(top_bar)

        controls_card = QFrame()
        controls_card.setObjectName("MemoryStatsCard")
        controls_layout = QVBoxLayout(controls_card)
        controls_layout.setContentsMargins(18, 14, 18, 14)
        controls_layout.setSpacing(10)

        row1 = QHBoxLayout()
        row1.setSpacing(12)

        drive_lbl = QLabel("Выбор диска:")
        drive_lbl.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600;")
        row1.addWidget(drive_lbl)

        self.drive_combo = QComboBox()
        self.drive_combo.setCursor(Qt.PointingHandCursor)
        self.drive_combo.setStyleSheet("""
            QComboBox {
                background-color: #0B0C12;
                color: #FFFFFF;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 8px;
                padding: 7px 14px;
                font-size: 13px;
                font-weight: 500;
                min-width: 320px;
            }
            QComboBox:hover {
                border-color: #7C3AED;
            }
            QComboBox::drop-down {
                border: none;
                width: 24px;
            }
            QComboBox QAbstractItemView {
                background-color: #0B0C12;
                color: #FFFFFF;
                selection-background-color: #7C3AED;
                border: 1px solid #1A1D2B;
                padding: 4px;
            }
        """)
        self.drive_combo.currentIndexChanged.connect(self._on_drive_changed)
        row1.addWidget(self.drive_combo)

        self.scan_btn = QPushButton("  ⚡ Сканировать диск")
        self.scan_btn.setCursor(Qt.PointingHandCursor)
        self.scan_btn.setStyleSheet("""
            QPushButton {
                background-color: #7C3AED;
                color: #FFFFFF;
                font-size: 13px;
                font-weight: 600;
                padding: 8px 18px;
                border-radius: 8px;
                border: none;
            }
            QPushButton:hover {
                background-color: #8B5CF6;
            }
            QPushButton:pressed {
                background-color: #6D28D9;
            }
            QPushButton:disabled {
                background-color: #191C29;
                color: #6B7280;
            }
        """)
        self.scan_btn.clicked.connect(self._start_scan)
        row1.addWidget(self.scan_btn)

        self.quick_clean_btn = QPushButton("  🧹 Быстрая очистка кэша")
        self.quick_clean_btn.setCursor(Qt.PointingHandCursor)
        self.quick_clean_btn.setStyleSheet("""
            QPushButton {
                background-color: #191C29;
                color: #E5E7EB;
                font-size: 13px;
                font-weight: 600;
                padding: 8px 18px;
                border-radius: 8px;
                border: 1px solid rgba(255, 255, 255, 0.08);
            }
            QPushButton:hover {
                background-color: #212536;
                border-color: #7C3AED;
                color: #FFFFFF;
            }
            QPushButton:disabled {
                background-color: #191C29;
                color: #6B7280;
            }
        """)
        self.quick_clean_btn.clicked.connect(self._run_quick_clean)
        row1.addWidget(self.quick_clean_btn)

        row1.addStretch()
        controls_layout.addLayout(row1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setStyleSheet("""
            QProgressBar {
                background-color: #0B0C12;
                border: 1px solid rgba(255, 255, 255, 0.06);
                border-radius: 3px;
            }
            QProgressBar::chunk {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3B82F6, stop:1 #8B5CF6);
                border-radius: 2px;
            }
        """)
        self.progress_bar.setVisible(False)
        controls_layout.addWidget(self.progress_bar)

        self.scan_status_lbl = QLabel("")
        self.scan_status_lbl.setStyleSheet("color: #8B5CF6; font-size: 12px; font-weight: 500;")
        self.scan_status_lbl.setVisible(False)
        controls_layout.addWidget(self.scan_status_lbl)

        layout.addWidget(controls_card)

        self.bars_card = QFrame()
        self.bars_card.setObjectName("MemoryStatsCard")
        bars_layout = QVBoxLayout(self.bars_card)
        bars_layout.setContentsMargins(18, 12, 18, 12)
        bars_layout.setSpacing(8)

        bars_title_box = QHBoxLayout()
        bars_title = QLabel("Топ наиболее тяжелых папок диска")
        bars_title.setStyleSheet("color: #A78BFA; font-size: 13px; font-weight: 700; letter-spacing: 0.3px;")
        bars_title_box.addWidget(bars_title)
        bars_title_box.addStretch()
        bars_layout.addLayout(bars_title_box)

        self.bars_container = QVBoxLayout()
        self.bars_container.setSpacing(6)
        bars_layout.addLayout(self.bars_container)

        layout.addWidget(self.bars_card)

        self.tree_card = QFrame()
        self.tree_card.setObjectName("MemoryStatsCard")
        tree_layout = QVBoxLayout(self.tree_card)
        tree_layout.setContentsMargins(18, 12, 18, 12)
        tree_layout.setSpacing(8)

        tree_hdr = QHBoxLayout()
        tree_title = QLabel("ПРОВОДНИК ХРАНИЛИЩА (ДРЕВОВИДНЫЙ АНАЛИЗАТОР)")
        tree_title.setStyleSheet("color: #60a5fa; font-size: 13px; font-weight: 700; letter-spacing: 0.5px;")
        tree_hdr.addWidget(tree_title)
        tree_hdr.addStretch()

        self.selected_count_lbl = QLabel("Выбрано: 0 объектов (0.0 МБ)")
        self.selected_count_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        tree_hdr.addWidget(self.selected_count_lbl)

        self.batch_del_btn = QPushButton("🗑️ УДАЛИТЬ ВЫБРАННЫЕ")
        self.batch_del_btn.setEnabled(False)
        self.batch_del_btn.setCursor(Qt.PointingHandCursor)
        self.batch_del_btn.setStyleSheet("""
            QPushButton {
                background-color: #18181b;
                color: #f87171;
                border: 1px solid #2e2e34;
                border-radius: 6px;
                padding: 5px 14px;
                font-size: 11px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #ef4444;
                color: #ffffff;
            }
            QPushButton:disabled {
                background-color: #121214;
                color: #4b5563;
                border-color: #1e2536;
            }
        """)
        self.batch_del_btn.clicked.connect(self._on_batch_delete_clicked)
        tree_hdr.addWidget(self.batch_del_btn)

        tree_layout.addLayout(tree_hdr)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(5)
        self.tree.setHeaderLabels(["Имя папки / файла", "Размер", "% диска", "Дата изменения", "Действия"])
        self.tree.setStyleSheet("""
            QTreeWidget {
                background-color: #070709;
                color: #ffffff;
                border: 1px solid #141418;
                border-radius: 6px;
                font-size: 12px;
            }
            QTreeWidget::item {
                padding: 4px;
                border-bottom: 1px solid #0f1015;
            }
            QTreeWidget::item:hover {
                background-color: #12141c;
            }
            QTreeWidget::item:selected {
                background-color: #1e293b;
            }
            QHeaderView::section {
                background-color: #0c0d12;
                color: #94a3b8;
                font-size: 11px;
                font-weight: 700;
                padding: 6px;
                border: none;
                border-bottom: 1px solid #1e293b;
            }
        """)
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.Fixed)
        self.tree.setColumnWidth(4, 230)

        self.tree.setCursor(Qt.PointingHandCursor)
        self.tree.itemExpanded.connect(self._on_item_expanded)
        self.tree.itemChanged.connect(self._on_item_checked)
        self.tree.itemClicked.connect(self._on_item_clicked)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        tree_layout.addWidget(self.tree, 1)

        layout.addWidget(self.tree_card, 1)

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
            self.scan_btn.setText("  ⚡ СКАНИРОВАТЬ ДИСК")
            self.progress_bar.setVisible(False)
            self.scan_status_lbl.setText(f"Выбран диск {self.current_drive.mountpoint}. Нажмите «Сканировать диск» для запуска анализа.")
            self.scan_status_lbl.setVisible(True)

    def _start_scan(self):
        if not self.current_drive:
            return

        self._cancel_active_scan()

        self.scan_btn.setEnabled(False)
        self.scan_btn.setText("  СКАНИРОВАНИЕ...")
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
        self.scan_btn.setText("  ⚡ СКАНИРОВАТЬ ДИСК")

        self._populate_top_bars(items)
        self._populate_tree(items)

    def _on_scan_error(self, err_msg: str):
        self.progress_bar.setVisible(False)
        self.scan_status_lbl.setText(f"Ошибка сканирования: {err_msg}")
        self.scan_btn.setEnabled(True)
        self.scan_btn.setText("  ⚡ СКАНИРОВАТЬ ДИСК")

    def _populate_top_bars(self, items: List[FileItemDTO]):
        while self.bars_container.count():
            it = self.bars_container.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        top_items = [it for it in items if it.size_bytes > 0][:8]
        if not top_items:
            empty_lbl = QLabel("Диск свободен или не содержит крупных объектов.")
            empty_lbl.setStyleSheet("color: #64748b; font-size: 12px;")
            self.bars_container.addWidget(empty_lbl)
            return

        colors = [
            ("#3b82f6", "#60a5fa"),
            ("#6366f1", "#818cf8"),
            ("#8b5cf6", "#a78bfa"),
            ("#a855f7", "#c084fc"),
            ("#0284c7", "#38bdf8"),
            ("#0ea5e9", "#7dd3fc"),
            ("#0d9488", "#2dd4bf"),
            ("#10b981", "#34d399"),
        ]

        for i, it in enumerate(top_items):
            row_frame = QFrame()
            row_frame.setCursor(Qt.PointingHandCursor)
            row_frame.setStyleSheet("""
                QFrame {
                    background-color: transparent;
                    border-radius: 4px;
                    padding: 1px 4px;
                }
                QFrame:hover {
                    background-color: #12141c;
                }
            """)
            row = QHBoxLayout(row_frame)
            row.setContentsMargins(4, 2, 4, 2)
            row.setSpacing(10)

            c1, c2 = colors[i % len(colors)]
            icon = "📁 " if it.is_dir else "📄 "

            name_lbl = QLabel(f"{icon}{it.name}")
            name_lbl.setFixedWidth(200)
            name_lbl.setStyleSheet("color: #ffffff; font-size: 12px; font-weight: 600;")
            row.addWidget(name_lbl)

            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setFixedHeight(8)
            bar.setValue(min(100, int(it.percent_of_disk * 2.5)))
            bar.setTextVisible(False)
            bar.setStyleSheet(f"""
                QProgressBar {{
                    background-color: #121214;
                    border: 1px solid #1f2536;
                    border-radius: 4px;
                }}
                QProgressBar::chunk {{
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {c1}, stop:1 {c2});
                    border-radius: 3px;
                }}
            """)
            row.addWidget(bar, 1)

            size_lbl = QLabel(f"{it.size_formatted} ({it.percent_of_disk}%)")
            size_lbl.setFixedWidth(130)
            size_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            size_lbl.setStyleSheet(f"color: {c2}; font-size: 12px; font-weight: 700;")
            row.addWidget(size_lbl)

            row_frame.mousePressEvent = lambda ev, p=it.path: self._scroll_to_and_expand_path(p)
            row_frame.show()
            self.bars_container.addWidget(row_frame)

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
        icon = "📁 " if it.is_dir else "📄 "
        display_name = f"{icon}{it.name}"

        node = QTreeWidgetItem([
            display_name,
            it.size_formatted,
            f"{it.percent_of_disk}%",
            it.modified_time,
            "",
        ])
        node.setData(0, Qt.UserRole, it.path)
        node.setData(1, Qt.UserRole, it.size_bytes)
        node.setData(2, Qt.UserRole, it.is_protected)
        node.setData(3, Qt.UserRole, it.is_dir)

        if not it.is_protected:
            node.setCheckState(0, Qt.Unchecked)
        else:
            node.setToolTip(0, "Системный объект Windows: защищен от удаления")

        if it.is_dir and it.has_children:
            dummy = QTreeWidgetItem(["Загрузка..."])
            node.addChild(dummy)

        return node

    def _attach_action_widget(self, node: QTreeWidgetItem, it: FileItemDTO):
        action_widget = QWidget()
        act_lay = QHBoxLayout(action_widget)
        act_lay.setContentsMargins(4, 2, 4, 2)
        act_lay.setSpacing(6)

        if it.is_protected:
            prot_lbl = QLabel("🛡️ СИСТЕМА")
            prot_lbl.setStyleSheet("color: #64748b; font-size: 10px; font-weight: 700; padding: 2px 6px; background-color: #0d0e14; border: 1px solid #1a1e29; border-radius: 4px; height: 20px;")
            act_lay.addWidget(prot_lbl)
        else:
            del_btn = QPushButton("🗑️ Удалить")
            del_btn.setCursor(Qt.PointingHandCursor)
            del_btn.setStyleSheet("""
                QPushButton {
                    background-color: #18181b;
                    color: #f87171;
                    border: 1px solid #2e2e34;
                    border-radius: 4px;
                    padding: 2px 8px;
                    font-size: 11px;
                    font-weight: 700;
                    min-height: 22px;
                }
                QPushButton:hover {
                    background-color: #ef4444;
                    color: #ffffff;
                    border: 1px solid #dc2626;
                }
            """)
            del_btn.clicked.connect(lambda ch, p=it.path, sz=it.size_formatted, nm=it.name: self._on_delete_single(nm, p, sz))
            act_lay.addWidget(del_btn)

        expl_btn = QPushButton("📂 Проводник")
        expl_btn.setToolTip("Показать в Проводнике Windows")
        expl_btn.setCursor(Qt.PointingHandCursor)
        expl_btn.setStyleSheet("""
            QPushButton {
                background-color: #18181b;
                color: #94a3b8;
                border: 1px solid #2e2e34;
                border-radius: 4px;
                padding: 2px 8px;
                font-size: 11px;
                font-weight: 600;
                min-height: 22px;
            }
            QPushButton:hover {
                background-color: #27272a;
                color: #ffffff;
                border: 1px solid #3b82f6;
            }
        """)
        expl_btn.clicked.connect(lambda ch, p=it.path: self.disk_analyzer.open_in_explorer(p))
        act_lay.addWidget(expl_btn)
        act_lay.addStretch()

        self.tree.setItemWidget(node, 4, action_widget)

    def _on_item_expanded(self, item: QTreeWidgetItem):
        if item.childCount() == 1 and item.child(0).text(0) == "Загрузка...":
            item.takeChild(0)
            path = item.data(0, Qt.UserRole)
            if path and self.current_drive:
                sub_items = self.disk_analyzer.scan_path(path, disk_used_bytes=self.current_drive.used_bytes)
                for sub in sub_items:
                    child_node = self._create_tree_node(sub)
                    item.addChild(child_node)
                    self._attach_action_widget(child_node, sub)

    def _on_item_clicked(self, item: QTreeWidgetItem, col: int):
        if col < 4:
            is_dir = item.data(3, Qt.UserRole)
            if is_dir and (item.childCount() > 0 or item.data(0, Qt.UserRole)):
                item.setExpanded(not item.isExpanded())

    def _on_item_double_clicked(self, item: QTreeWidgetItem, col: int):
        path = item.data(0, Qt.UserRole)
        is_dir = item.data(3, Qt.UserRole)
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
        path = item.data(0, Qt.UserRole)
        if not path or not os.path.exists(path):
            return

        is_protected = item.data(2, Qt.UserRole)
        is_dir = item.data(3, Qt.UserRole)
        name = Path(path).name
        size_str = item.text(1)

        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #0c0d12;
                color: #ffffff;
                border: 1px solid #1e2536;
                border-radius: 6px;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 18px 6px 10px;
                border-radius: 4px;
                font-size: 12px;
            }
            QMenu::item:selected {
                background-color: #2563eb;
            }
            QMenu::separator {
                height: 1px;
                background-color: #1e2536;
                margin: 4px 6px;
            }
        """)

        act_open = menu.addAction("▶️ Открыть" if not is_dir else "📂 Открыть папку")
        act_explorer = menu.addAction("📂 Показать в Проводнике Windows")
        act_copy = menu.addAction("📋 Скопировать путь")
        menu.addSeparator()

        act_delete = None
        if not is_protected:
            act_delete = menu.addAction("🗑️ Удалить объект...")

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
            if item.data(0, Qt.UserRole) == target_path:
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
        self.batch_del_btn.setText(f"🗑️ УДАЛИТЬ ВЫБРАННЫЕ ({count})")

    def _get_selected_items(self) -> Tuple[List[str], int]:
        selected: List[str] = []
        total_sz = 0

        def _traverse(node: QTreeWidgetItem):
            nonlocal total_sz
            if node.checkState(0) == Qt.Checked:
                p = node.data(0, Qt.UserRole)
                sz = node.data(1, Qt.UserRole) or 0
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
        if dlg.exec() == QDialog.Accepted:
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
        if dlg.exec() == QDialog.Accepted:
            res = self.disk_analyzer.batch_delete(selected_paths, to_recycle_bin=dlg.to_recycle_bin)
            if res.get("success"):
                self.toast_requested.emit("Пакетное удаление", res.get("message", ""), SVG_CHECK)
                self._start_scan()
            else:
                self.toast_requested.emit("Ошибка", res.get("message", ""), SVG_INFO)

    def _run_quick_clean(self):
        self.quick_clean_btn.setEnabled(False)
        self.quick_clean_btn.setText("  ОЧИСТКА...")
        QApplication.processEvents()

        self.clean_worker = QuickCleanWorker(self.disk_analyzer)
        self.clean_worker.finished.connect(self._on_quick_clean_finished)
        self.clean_worker.start()

    def _on_quick_clean_finished(self, rep: QuickCleanReportDTO):
        self.quick_clean_btn.setEnabled(True)
        self.quick_clean_btn.setText("  🧹 БЫСТРАЯ ОЧИСТКА КЭША")

        freed = rep.total_freed_mb
        cnt = rep.items_deleted
        msg = f"Освобождено ~{freed} МБ временного кэша и удалено {cnt} файлов."
        self.toast_requested.emit("Быстрая очистка кэша", msg, SVG_CHECK)
        self.refresh_drives()
