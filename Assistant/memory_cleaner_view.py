"""
memory_cleaner_view.py - Модуль оптимизации и очистки оперативной памяти (RAM).
"""

from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui_theme import SVG_CHECK, SVG_INFO, SVG_RAM, create_svg_icon
from workers import MemoryHogsWorker


class MemoryCleanerView(QWidget):
    """Dedicated full-screen memory optimization view without chat input."""

    back_to_chat_requested = Signal()
    toast_requested = Signal(str, str, str)

    def __init__(self, action_engine, parent=None):
        super().__init__(parent)
        self.action_engine = action_engine
        self._hogs_worker: Optional[MemoryHogsWorker] = None
        self.setObjectName("MemoryCleanerViewContainer")
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 20, 28, 20)
        layout.setSpacing(14)

        top_bar = QHBoxLayout()
        header_text_box = QVBoxLayout()
        header_text_box.setSpacing(4)

        main_title = QLabel("Очистка памяти (RAM)")
        main_title.setStyleSheet("color: #FFFFFF; font-size: 20px; font-weight: 700; letter-spacing: 0.3px;")
        subtitle = QLabel("Безопасный сброс неиспользуемых страниц активных процессов и высвобождение системного кэша")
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

        self.stats_card = QFrame()
        self.stats_card.setObjectName("MemoryStatsCard")
        stats_layout = QVBoxLayout(self.stats_card)
        stats_layout.setContentsMargins(20, 18, 20, 18)
        stats_layout.setSpacing(12)

        card_title = QLabel("Текущее состояние оперативной памяти")
        card_title.setStyleSheet("color: #A78BFA; font-size: 13px; font-weight: 700; letter-spacing: 0.3px;")
        stats_layout.addWidget(card_title)

        prog_row = QHBoxLayout()
        prog_row.setSpacing(16)
        self.ram_bar = QProgressBar()
        self.ram_bar.setRange(0, 100)
        self.ram_bar.setFixedHeight(8)
        self.ram_bar.setTextVisible(False)
        self.ram_bar.setStyleSheet("""
            QProgressBar {
                background-color: #0B0C12;
                border: 1px solid rgba(255, 255, 255, 0.06);
                border-radius: 4px;
            }
            QProgressBar::chunk {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3B82F6, stop:1 #8B5CF6);
                border-radius: 3px;
            }
        """)
        prog_row.addWidget(self.ram_bar, 1)

        self.ram_pct_lbl = QLabel("0%")
        self.ram_pct_lbl.setStyleSheet("color: #8B5CF6; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 16px; font-weight: 700;")
        prog_row.addWidget(self.ram_pct_lbl)
        stats_layout.addLayout(prog_row)

        self.numbers_lbl = QLabel("Загрузка данных...")
        self.numbers_lbl.setStyleSheet("color: #94A3B8; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 13px;")
        stats_layout.addWidget(self.numbers_lbl)

        btn_row = QHBoxLayout()
        self.clean_btn = QPushButton("  Выполнить очистку RAM")
        self.clean_btn.setIcon(create_svg_icon(SVG_RAM, "#FFFFFF", "#FFFFFF", 16))
        self.clean_btn.setIconSize(QSize(16, 16))
        self.clean_btn.setCursor(Qt.PointingHandCursor)
        self.clean_btn.setStyleSheet("""
            QPushButton {
                background-color: #7C3AED;
                color: #FFFFFF;
                font-size: 13px;
                font-weight: 600;
                padding: 10px 20px;
                border-radius: 10px;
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
        self.clean_btn.clicked.connect(self._run_cleaning)
        btn_row.addWidget(self.clean_btn)
        btn_row.addStretch()
        stats_layout.addLayout(btn_row)

        self.result_lbl = QLabel("")
        self.result_lbl.setWordWrap(True)
        self.result_lbl.setStyleSheet("""
            QLabel {
                color: #e2e8f0;
                font-size: 15px;
                font-weight: 500;
                background-color: #0c0d12;
                border: 1px solid #1e293b;
                border-radius: 8px;
                padding: 14px 16px;
            }
        """)
        self.result_lbl.setVisible(False)
        stats_layout.addWidget(self.result_lbl)

        layout.addWidget(self.stats_card)

        self.hogs_card = QFrame()
        self.hogs_card.setObjectName("MemoryStatsCard")
        hogs_layout = QVBoxLayout(self.hogs_card)
        hogs_layout.setContentsMargins(20, 16, 20, 16)
        hogs_layout.setSpacing(10)

        hogs_hdr = QHBoxLayout()
        hogs_title_box = QVBoxLayout()
        hogs_title_box.setSpacing(2)
        hogs_title = QLabel("ПРОГРАММЫ С НАИБОЛЬШИМ ПОТРЕБЛЕНИЕМ RAM")
        hogs_title.setStyleSheet("color: #60a5fa; font-size: 13px; font-weight: 700; letter-spacing: 0.5px;")
        hogs_sub = QLabel("Только запущенные вами приложения • Задачи Windows защищены от завершения")
        hogs_sub.setStyleSheet("color: #64748b; font-size: 11px;")
        hogs_title_box.addWidget(hogs_title)
        hogs_title_box.addWidget(hogs_sub)
        hogs_hdr.addLayout(hogs_title_box)
        hogs_hdr.addStretch()

        refresh_btn = QPushButton("⟳ ОБНОВИТЬ")
        refresh_btn.setObjectName("UtilityGithubBtn")
        refresh_btn.setCursor(Qt.PointingHandCursor)
        refresh_btn.clicked.connect(self._refresh_hogs)
        hogs_hdr.addWidget(refresh_btn)
        hogs_layout.addLayout(hogs_hdr)

        self.hogs_container = QVBoxLayout()
        self.hogs_container.setSpacing(6)
        hogs_layout.addLayout(self.hogs_container)

        layout.addWidget(self.hogs_card, 1)
        self.refresh_view()

    def refresh_view(self):
        """Мгновенно обновляет показатели RAM (<1мс) и асинхронно в фоне опрашивает тяжелые процессы."""
        stats = self.action_engine.get_memory_stats()
        if stats:
            pct = int(stats.get("percent", 0))
            self.ram_bar.setValue(pct)
            self.ram_pct_lbl.setText(f"{pct}%")
            self.numbers_lbl.setText(
                f"Занято: {stats.get('used_gb', 0)} ГБ  •  Свободно: {stats.get('free_gb', 0)} ГБ  •  Всего: {stats.get('total_gb', 0)} ГБ"
            )
        self._start_hogs_refresh()

    def _refresh_hogs(self):
        self._start_hogs_refresh()

    def _start_hogs_refresh(self):
        if self._hogs_worker and self._hogs_worker.isRunning():
            try:
                self._hogs_worker.hogs_ready.disconnect()
            except Exception:
                pass
            self._hogs_worker.stop()

        self._hogs_worker = MemoryHogsWorker(self.action_engine, threshold_mb=35, parent=self)
        self._hogs_worker.hogs_ready.connect(self._on_hogs_ready)
        self._hogs_worker.start()

    def _on_hogs_ready(self, hogs: list):
        while self.hogs_container.count():
            item = self.hogs_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not hogs:
            empty_lbl = QLabel("Тяжелых программ не обнаружено. Память в отличном состоянии.")
            empty_lbl.setStyleSheet("color: #64748b; font-size: 13px; padding: 10px 0;")
            self.hogs_container.addWidget(empty_lbl)
            return

        for p in hogs[:6]:
            row = QFrame()
            row.setStyleSheet("""
                QFrame {
                    background-color: #0B0C12;
                    border: 1px solid rgba(255, 255, 255, 0.06);
                    border-radius: 8px;
                }
                QFrame:hover {
                    border-color: rgba(124, 58, 237, 0.4);
                    background-color: #0E1018;
                }
            """)
            row_l = QHBoxLayout(row)
            row_l.setContentsMargins(14, 10, 14, 10)
            row_l.setSpacing(12)

            count = p.get("count", 1)
            if count > 1:
                label_text = f"{p['name']} ({count} процессов)"
            else:
                label_text = f"{p['name']} (PID: {p['pid']})"

            name_lbl = QLabel(label_text)
            name_lbl.setStyleSheet("color: #ffffff; font-size: 13px; font-weight: 600;")
            row_l.addWidget(name_lbl, 1)

            mem_lbl = QLabel(f"{p['memory_mb']:.1f} МБ ({p['percent']}%)")
            mem_lbl.setStyleSheet("color: #8B5CF6; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 13px; font-weight: 700;")
            row_l.addWidget(mem_lbl)

            kill_btn = QPushButton("ЗАВЕРШИТЬ")
            kill_btn.setCursor(Qt.PointingHandCursor)
            kill_btn.setStyleSheet("""
                QPushButton {
                    background-color: rgba(239, 68, 68, 0.12);
                    color: #F87171;
                    border: 1px solid rgba(239, 68, 68, 0.25);
                    border-radius: 6px;
                    padding: 5px 14px;
                    font-size: 11px;
                    font-weight: 700;
                }
                QPushButton:hover {
                    background-color: #EF4444;
                    color: #FFFFFF;
                }
            """)
            pids = p.get("pids", [p["pid"]])
            kill_btn.clicked.connect(lambda ch, pid=p["pid"], p_list=pids, nm=p["name"]: self._on_kill_proc(pid, p_list, nm))
            row_l.addWidget(kill_btn)

            self.hogs_container.addWidget(row)

    def _run_cleaning(self):
        self.clean_btn.setEnabled(False)
        self.clean_btn.setText("  ОПТИМИЗАЦИЯ...")
        QApplication.processEvents()

        res = self.action_engine.clean_ram()
        self.refresh_view()

        report_text = res.message.replace("**", "").strip()
        self.result_lbl.setText(report_text)
        self.result_lbl.setVisible(True)

        self.clean_btn.setEnabled(True)
        self.clean_btn.setText("  ВЫПОЛНИТЬ ОЧИСТКУ RAM СЕЙЧАС")

        freed = res.details.get("freed_mb", 0) if res.details else 0
        self.toast_requested.emit("Очистка RAM", f"Освобождено порядка ~{freed} МБ памяти.", SVG_CHECK)

    def _on_kill_proc(self, pid: int, pids: List[int], name: str):
        ok = self.action_engine.kill_process(pid, pids=pids)
        if ok:
            self.toast_requested.emit("Программа завершена", f"«{name}» успешно закрыта.", SVG_CHECK)
        else:
            self.toast_requested.emit("Защита", f"«{name}» защищена от завершения для стабильности ОС.", SVG_INFO)
        self.refresh_view()
