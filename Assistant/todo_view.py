"""
todo_view.py - Пользовательский интерфейс для раздела «Список дел»
Включает экран со списком задач, Empty State, модальное окно создания и окно срабатывания сигнала.
"""

import datetime
from typing import Optional, List, Callable

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QScrollArea, QDialog, QLineEdit, QDateTimeEdit, QTimeEdit, QSpinBox,
    QComboBox, QRadioButton, QButtonGroup, QTabWidget, QGraphicsDropShadowEffect,
    QSizePolicy
)
from PySide6.QtCore import Qt, Signal, QSize, QTime, QDate, QDateTime
from PySide6.QtGui import QColor, QFont, QPixmap, QIcon

from todo_service import TodoService, TaskItemDTO
from smooth_scroll import SmoothScrollArea

# Вспомогательные векторные иконки SVG
SVG_BELL = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg>"""
SVG_CLOCK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>"""
SVG_CALENDAR = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>"""
SVG_PLUS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>"""
SVG_CHECK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>"""
SVG_TRASH = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/></svg>"""
SVG_PLAY = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="5 3 19 12 5 21 5 3"/></svg>"""
SVG_PAUSE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/></svg>"""
SVG_RESET = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/></svg>"""


def render_svg_pixmap(svg_code: str, color: str = "#60a5fa", size: int = 24) -> QPixmap:
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtGui import QPainter
    renderer = QSvgRenderer(svg_code.replace('stroke="currentColor"', f'stroke="{color}"').encode("utf-8"))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return pixmap


# =============================================================================
# 1. МОДАЛЬНОЕ ОКНО СОЗДАНИЯ ЗАДАЧИ (CreateTaskDialog)
# =============================================================================
class CreateTaskDialog(QDialog):
    """
    Модальное окно создания новой записи:
    Режим А: Напоминание / Будильник
    Режим Б: Таймер
    """
    def __init__(self, todo_service: TodoService, parent=None):
        super().__init__(parent)
        self.todo_service = todo_service
        self.setWindowTitle("Создание новой задачи")
        self.setFixedSize(520, 560)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._build_ui()

    def _build_ui(self):
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(10, 10, 10, 10)

        # Главная карточка модального окна
        container = QFrame()
        container.setObjectName("ModalCard")
        container.setStyleSheet("""
            #ModalCard {
                background-color: #0A0B10;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 18px;
            }
            QLabel {
                color: #e2e8f0;
                font-family: inherit;
            }
            QLineEdit, QSpinBox, QDateTimeEdit, QTimeEdit, QComboBox {
                background-color: #0B0C12;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 11px;
                padding: 8px 12px;
                color: #ffffff;
                font-size: 13px;
                selection-background-color: #7C3AED;
            }
            QLineEdit:hover, QSpinBox:hover, QDateTimeEdit:hover, QTimeEdit:hover, QComboBox:hover {
                border: 1px solid rgba(124, 58, 237, 0.5);
                background-color: #0E1018;
            }
            QLineEdit:focus, QSpinBox:focus, QDateTimeEdit:focus, QTimeEdit:focus, QComboBox:focus {
                border: 1.5px solid #7C3AED;
                background-color: #0E1018;
            }
            QComboBox::drop-down {
                border: none;
                width: 24px;
            }
            QTabWidget::pane {
                border: 1px solid #1e2436;
                border-radius: 10px;
                background-color: #0b0d14;
                padding: 14px;
            }
            QTabBar::tab {
                background-color: #0e111a;
                color: #94a3b8;
                padding: 10px 22px;
                font-weight: 700;
                font-size: 12px;
                border-top-left-radius: 8px;
                border-top-right-radius: 8px;
                border: 1px solid #1a2030;
                border-bottom: none;
                margin-right: 4px;
            }
            QTabBar::tab:selected {
                background-color: #1e293b;
                color: #60a5fa;
                border: 1px solid #3b82f6;
                border-bottom: none;
            }
        """)

        shadow = QGraphicsDropShadowEffect(container)
        shadow.setBlurRadius(32)
        shadow.setColor(QColor(0, 0, 0, 220))
        shadow.setOffset(0, 8)
        container.setGraphicsEffect(shadow)

        layout = QVBoxLayout(container)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(14)

        # Шапка модального окна
        hdr = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        m_title = QLabel("Создание новой задачи")
        m_title.setStyleSheet("color: #A78BFA; font-size: 16px; font-weight: 700; letter-spacing: 0.3px;")
        m_sub = QLabel("Напоминания, будильники и точные таймеры")
        m_sub.setStyleSheet("color: #64748b; font-size: 11px;")
        title_box.addWidget(m_title)
        title_box.addWidget(m_sub)
        hdr.addLayout(title_box)
        hdr.addStretch()

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(28, 28)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                color: #64748b;
                border: 1px solid #1e2436;
                border-radius: 14px;
                font-size: 13px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #271418;
                color: #ef4444;
                border-color: #7f1d1d;
            }
        """)
        close_btn.clicked.connect(self.reject)
        hdr.addWidget(close_btn)
        layout.addLayout(hdr)

        # Вкладки: 1. Напоминание / Будильник | 2. Таймер
        self.tabs = QTabWidget()
        self.tab_reminder = QWidget()
        self.tab_timer = QWidget()

        self._build_reminder_tab()
        self._build_timer_tab()

        self.tabs.addTab(self.tab_reminder, "📅 НАПОМИНАНИЕ / БУДИЛЬНИК")
        self.tabs.addTab(self.tab_timer, "⏳ ТАЙМЕР")
        layout.addWidget(self.tabs)

        root_layout.addWidget(container)

    # -------------------------------------------------------------------------
    # Вкладка А: Напоминание / Будильник
    # -------------------------------------------------------------------------
    def _build_reminder_tab(self):
        vbox = QVBoxLayout(self.tab_reminder)
        vbox.setSpacing(10)
        vbox.setContentsMargins(6, 10, 6, 6)

        # 1. Переключатель типа (Напоминание / Будильник)
        type_lbl = QLabel("ТИП ЗАПИСИ:")
        type_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700;")
        vbox.addWidget(type_lbl)

        type_row = QVBoxLayout()
        type_row.setSpacing(6)
        self.rb_reminder = QRadioButton("📅 Напоминание")
        self.rb_alarm = QRadioButton("⏰ Будильник")
        self.rb_reminder.setChecked(True)
        self.rb_reminder.setStyleSheet("color: #ffffff; font-size: 12px; font-weight: 600;")
        self.rb_alarm.setStyleSheet("color: #ffffff; font-size: 12px; font-weight: 600;")
        type_row.addWidget(self.rb_reminder)
        type_row.addWidget(self.rb_alarm)
        vbox.addLayout(type_row)

        self.btn_group = QButtonGroup(self)
        self.btn_group.addButton(self.rb_reminder)
        self.btn_group.addButton(self.rb_alarm)
        self.rb_reminder.toggled.connect(self._on_type_changed)

        # 2. Поля времени/даты
        self.when_lbl = QLabel("ДАТА И ВРЕМЯ СРАБАТЫВАНИЯ:")
        self.when_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700; margin-top: 4px;")
        vbox.addWidget(self.when_lbl)

        now = QDateTime.currentDateTime().addSecs(3600)
        self.dt_edit = QDateTimeEdit(now)
        self.dt_edit.setCalendarPopup(True)
        self.dt_edit.setDisplayFormat("dd.MM.yyyy HH:mm")
        vbox.addWidget(self.dt_edit)

        self.time_edit = QTimeEdit(QTime.currentTime().addSecs(3600))
        self.time_edit.setDisplayFormat("HH:mm")
        self.time_edit.setVisible(False)
        vbox.addWidget(self.time_edit)

        # 3. Описание задачи
        desc_lbl = QLabel("ОПИСАНИЕ ЗАДАЧИ:")
        desc_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700; margin-top: 4px;")
        vbox.addWidget(desc_lbl)

        self.desc_input = QLineEdit()
        self.desc_input.setPlaceholderText("Например: 'Встреча с клиентом', 'Принять таблетки'...")
        vbox.addWidget(self.desc_input)

        # 4. Как уведомить
        notify_lbl = QLabel("КАК УВЕДОМИТЬ:")
        notify_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700; margin-top: 4px;")
        vbox.addWidget(notify_lbl)

        self.notify_combo = QComboBox()
        self.notify_combo.addItem("🔔 Со звуком и уведомлением", "sound_and_popup")
        self.notify_combo.addItem("🔊 Только звук", "sound_only")
        self.notify_combo.addItem("🔕 Только уведомление", "popup_only")
        vbox.addWidget(self.notify_combo)

        vbox.addStretch()

        # Кнопки
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Отмена")
        cancel_btn.setCursor(Qt.PointingHandCursor)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #191C29;
                color: #E5E7EB;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 8px;
                padding: 8px 18px;
                font-weight: 600;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #212536;
                color: #FFFFFF;
            }
        """)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        save_btn = QPushButton("  Создать")
        save_btn.setIcon(QIcon(render_svg_pixmap(SVG_CHECK, "#FFFFFF", 14)))
        save_btn.setCursor(Qt.PointingHandCursor)
        save_btn.setStyleSheet("""
            QPushButton {
                background-color: #7C3AED;
                color: #FFFFFF;
                border: none;
                border-radius: 8px;
                padding: 8px 22px;
                font-weight: 600;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #8B5CF6;
            }
            QPushButton:pressed {
                background-color: #6D28D9;
            }
        """)
        save_btn.clicked.connect(self._create_reminder_or_alarm)
        btn_row.addWidget(save_btn)
        vbox.addLayout(btn_row)

    def _on_type_changed(self):
        is_rem = self.rb_reminder.isChecked()
        self.when_lbl.setText("ДАТА И ВРЕМЯ СРАБАТЫВАНИЯ:" if is_rem else "ВРЕМЯ БУДИЛЬНИКА:")
        self.dt_edit.setVisible(is_rem)
        self.time_edit.setVisible(not is_rem)

    def _create_reminder_or_alarm(self):
        desc = self.desc_input.text().strip()
        notify_mode = self.notify_combo.currentData()
        if self.rb_reminder.isChecked():
            qdt = self.dt_edit.dateTime()
            py_dt = qdt.toPython()
            self.todo_service.add_reminder(desc or "Напоминание", py_dt, notify_mode)
        else:
            t_str = self.time_edit.time().toString("HH:mm")
            self.todo_service.add_alarm(desc or "Будильник", t_str, notify_mode)
        self.accept()

    # -------------------------------------------------------------------------
    # Вкладка Б: Таймер
    # -------------------------------------------------------------------------
    def _build_timer_tab(self):
        vbox = QVBoxLayout(self.tab_timer)
        vbox.setSpacing(10)
        vbox.setContentsMargins(6, 10, 6, 6)

        dur_lbl = QLabel("НА КАКОЕ ВРЕМЯ ЗАВЕСТИ ТАЙМЕР:")
        dur_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700;")
        vbox.addWidget(dur_lbl)

        # Колонки для часов, минут и секунд
        dur_row = QHBoxLayout()
        dur_row.setSpacing(10)

        # Часы
        h_box = QVBoxLayout()
        h_lbl = QLabel("Часы:")
        h_lbl.setStyleSheet("color: #64748b; font-size: 10px;")
        self.spin_h = QSpinBox()
        self.spin_h.setRange(0, 99)
        self.spin_h.setValue(0)
        h_box.addWidget(h_lbl)
        h_box.addWidget(self.spin_h)
        dur_row.addLayout(h_box)

        # Минуты
        m_box = QVBoxLayout()
        m_lbl = QLabel("Минуты:")
        m_lbl.setStyleSheet("color: #64748b; font-size: 10px;")
        self.spin_m = QSpinBox()
        self.spin_m.setRange(0, 60)
        self.spin_m.setValue(0)
        self.spin_m.valueChanged.connect(self._on_minutes_spin_changed)
        m_box.addWidget(m_lbl)
        m_box.addWidget(self.spin_m)
        dur_row.addLayout(m_box)

        # Секунды
        s_box = QVBoxLayout()
        s_lbl = QLabel("Секунды:")
        s_lbl.setStyleSheet("color: #64748b; font-size: 10px;")
        self.spin_s = QSpinBox()
        self.spin_s.setRange(0, 60)
        self.spin_s.setValue(0)
        self.spin_s.valueChanged.connect(self._on_seconds_spin_changed)
        s_box.addWidget(s_lbl)
        s_box.addWidget(self.spin_s)
        dur_row.addLayout(s_box)

        vbox.addLayout(dur_row)

        # Быстрые пресеты таймера (в порядке справа налево: +10 сек, +30 сек, +10 мин, +15 мин, +30 мин, +1 час)
        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        presets = [
            ("+1 час", 60, 0),
            ("+30 мин", 30, 0),
            ("+15 мин", 15, 0),
            ("+10 мин", 10, 0),
            ("+30 сек", 0, 30),
            ("+10 сек", 0, 10)
        ]
        for p_label, add_min, add_sec in presets:
            btn = QPushButton(p_label)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet("""
                QPushButton {
                    background-color: #12141c;
                    color: #60a5fa;
                    border: 1px solid #1f2537;
                    border-radius: 6px;
                    padding: 4px 6px;
                    font-size: 11px;
                    font-weight: 700;
                }
                QPushButton:hover {
                    background-color: #1f293d;
                    border-color: #3b82f6;
                }
            """)
            btn.clicked.connect(lambda ch, m=add_min, s=add_sec: self._add_time(minutes=m, seconds=s))
            preset_row.addWidget(btn)
        vbox.addLayout(preset_row)

        # Описание таймера
        t_desc_lbl = QLabel("ОПИСАНИЕ ТАЙМЕРА:")
        t_desc_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700; margin-top: 4px;")
        vbox.addWidget(t_desc_lbl)

        self.timer_desc_input = QLineEdit()
        self.timer_desc_input.setPlaceholderText("Например: 'Выключить духовку', 'Варка кофе'...")
        vbox.addWidget(self.timer_desc_input)

        # Режим уведомления
        t_notif_lbl = QLabel("КАК УВЕДОМИТЬ:")
        t_notif_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700; margin-top: 4px;")
        vbox.addWidget(t_notif_lbl)

        self.timer_notify_combo = QComboBox()
        self.timer_notify_combo.addItem("🔔 Со звуком и уведомлением", "sound_and_popup")
        self.timer_notify_combo.addItem("🔊 Только звук", "sound_only")
        self.timer_notify_combo.addItem("🔕 Только уведомление", "popup_only")
        vbox.addWidget(self.timer_notify_combo)

        vbox.addStretch()

        # Кнопки
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Отмена")
        cancel_btn.setCursor(Qt.PointingHandCursor)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #191C29;
                color: #E5E7EB;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 8px;
                padding: 8px 18px;
                font-weight: 600;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #212536;
                color: #FFFFFF;
            }
        """)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        launch_btn = QPushButton("  Запустить таймер")
        launch_btn.setIcon(QIcon(render_svg_pixmap(SVG_PLAY, "#FFFFFF", 14)))
        launch_btn.setCursor(Qt.PointingHandCursor)
        launch_btn.setStyleSheet("""
            QPushButton {
                background-color: #7C3AED;
                color: #FFFFFF;
                border: none;
                border-radius: 8px;
                padding: 8px 22px;
                font-weight: 600;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #8B5CF6;
            }
            QPushButton:pressed {
                background-color: #6D28D9;
            }
        """)
        launch_btn.clicked.connect(self._create_timer)
        btn_row.addWidget(launch_btn)
        vbox.addLayout(btn_row)

    def _add_time(self, minutes: int = 0, seconds: int = 0):
        total = (
            self.spin_h.value() * 3600
            + self.spin_m.value() * 60
            + self.spin_s.value()
            + minutes * 60
            + seconds
        )
        h = total // 3600
        m = (total % 3600) // 60
        s = total % 60
        self.spin_h.setValue(min(99, h))
        self.spin_s.blockSignals(True)
        self.spin_m.blockSignals(True)
        self.spin_m.setValue(m)
        self.spin_s.setValue(s)
        self.spin_s.blockSignals(False)
        self.spin_m.blockSignals(False)

    def _on_seconds_spin_changed(self, val: int):
        if val >= 60:
            self.spin_s.blockSignals(True)
            self.spin_s.setValue(val - 60)
            self.spin_s.blockSignals(False)
            self._add_time(minutes=1)

    def _on_minutes_spin_changed(self, val: int):
        if val >= 60:
            self.spin_m.blockSignals(True)
            self.spin_m.setValue(val - 60)
            self.spin_m.blockSignals(False)
            self.spin_h.setValue(min(99, self.spin_h.value() + 1))

    def _create_timer(self):
        total_sec = self.spin_h.value() * 3600 + self.spin_m.value() * 60 + self.spin_s.value()
        if total_sec <= 0:
            total_sec = 60
        desc = self.timer_desc_input.text().strip() or "Таймер"
        notify_mode = self.timer_notify_combo.currentData()
        self.todo_service.add_timer(desc, total_sec, notify_mode)
        self.accept()


# =============================================================================
# 2. ДИАЛОГОВОЕ ОКНО СРАБАТЫВАНИЯ СИГНАЛА (AlarmTriggerDialog)
# =============================================================================
class AlarmTriggerDialog(QDialog):
    """Модальное окно, всплывающее при наступлении времени напоминания, будильника или окончания таймера."""
    def __init__(self, task: TaskItemDTO, todo_service: TodoService, parent=None):
        super().__init__(parent)
        self.task = task
        self.todo_service = todo_service
        self.setFixedSize(480, 260)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        card = QFrame()
        card.setObjectName("AlarmAlertCard")
        card.setStyleSheet("""
            #AlarmAlertCard {
                background-color: #0c0d14;
                border: 2px solid #f59e0b;
                border-radius: 14px;
            }
        """)
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(36)
        shadow.setColor(QColor(245, 158, 11, 160))
        shadow.setOffset(0, 8)
        card.setGraphicsEffect(shadow)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)

        hdr_row = QHBoxLayout()
        icon_lbl = QLabel()
        icon_lbl.setPixmap(render_svg_pixmap(SVG_BELL, "#fbbf24", 28))
        hdr_row.addWidget(icon_lbl)

        title_text = "ВРЕМЯ ВЫШЛО! ТАЙМЕР ЗАВЕРШЕН" if self.task.task_type == "timer" else "СРАБОТАЛ СИГНАЛ!"
        hdr_title = QLabel(title_text)
        hdr_title.setStyleSheet("color: #fbbf24; font-size: 15px; font-weight: 800; letter-spacing: 0.5px;")
        hdr_row.addWidget(hdr_title)
        hdr_row.addStretch()
        layout.addLayout(hdr_row)

        desc_lbl = QLabel(self.task.title)
        desc_lbl.setStyleSheet("color: #ffffff; font-size: 18px; font-weight: 700;")
        desc_lbl.setWordWrap(True)
        layout.addWidget(desc_lbl)

        time_lbl = QLabel(f"Тип: {self.task.get_type_label()}  •  Режим: {self.task.get_notify_mode_label()}")
        time_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        layout.addWidget(time_lbl)

        layout.addStretch()

        stop_btn = QPushButton("  ОСТАНОВИТЬ / ОК")
        stop_btn.setIcon(QIcon(render_svg_pixmap(SVG_CHECK, "#ffffff", 16)))
        stop_btn.setCursor(Qt.PointingHandCursor)
        stop_btn.setStyleSheet("""
            QPushButton {
                background-color: #d97706;
                color: #ffffff;
                border: 1px solid #f59e0b;
                border-radius: 8px;
                padding: 10px;
                font-weight: 800;
                font-size: 13px;
                letter-spacing: 0.5px;
            }
            QPushButton:hover {
                background-color: #b45309;
            }
        """)
        stop_btn.clicked.connect(self._stop_and_dismiss)
        layout.addWidget(stop_btn)

        root.addWidget(card)

    def _stop_and_dismiss(self):
        self.todo_service.ringer.stop_ringing()
        self.accept()


# =============================================================================
# 3. ВИДЖЕТ КАРТОЧКИ ЗАДАЧИ В СПИСКЕ (TaskCardWidget)
# =============================================================================
class TaskCardWidget(QFrame):
    """Карточка отдельной задачи в списке дел."""
    action_requested = Signal()

    def __init__(self, task: TaskItemDTO, todo_service: TodoService, parent=None):
        super().__init__(parent)
        self.task = task
        self.todo_service = todo_service
        self._build_ui()

    def _build_ui(self):
        self.setObjectName("TaskCardFrame")
        self.setStyleSheet("""
            #TaskCardFrame {
                background-color: #11131C;
                border: 1px solid rgba(255, 255, 255, 0.05);
                border-top: 1px solid rgba(255, 255, 255, 0.09);
                border-radius: 18px;
            }
            #TaskCardFrame:hover {
                background-color: #161926;
                border-color: rgba(124, 58, 237, 0.4);
            }
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(14)

        # 1. Бейдж типа задачи
        type_badge = QLabel(self.task.get_type_label())
        if self.task.task_type == "timer":
            bg_col = "#241806"
            txt_col = "#fbbf24"
            b_col = "#78350f"
        elif self.task.task_type == "alarm":
            bg_col = "#1e0b2b"
            txt_col = "#c084fc"
            b_col = "#581c87"
        else:
            bg_col = "#0c1b33"
            txt_col = "#60a5fa"
            b_col = "#1e3a8a"

        type_badge.setStyleSheet(f"""
            background-color: {bg_col};
            color: {txt_col};
            border: 1px solid {b_col};
            border-radius: 6px;
            padding: 4px 10px;
            font-size: 11px;
            font-weight: 700;
        """)
        type_badge.setFixedWidth(135)
        type_badge.setAlignment(Qt.AlignCenter)
        layout.addWidget(type_badge)

        # 2. Время (крупный живой счетчик ЧЧ:ММ:СС для таймера или дата и время наступления)
        self.time_lbl = QLabel(self.task.get_formatted_time())
        if self.task.task_type == "timer":
            self.time_lbl.setStyleSheet("color: #38bdf8; font-size: 16px; font-weight: 800; font-family: Consolas, monospace;")
        else:
            self.time_lbl.setStyleSheet("color: #ffffff; font-size: 13px; font-weight: 700;")
        self.time_lbl.setFixedWidth(175)
        layout.addWidget(self.time_lbl)

        # 3. Описание задачи
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        self.desc_lbl = QLabel(self.task.title)
        self.desc_lbl.setStyleSheet("color: #f1f5f9; font-size: 13px; font-weight: 600;")
        self.desc_lbl.setWordWrap(True)

        notif_lbl = QLabel(self.task.get_notify_mode_label())
        notif_lbl.setStyleSheet("color: #64748b; font-size: 11px;")
        title_box.addWidget(self.desc_lbl)
        title_box.addWidget(notif_lbl)
        layout.addLayout(title_box, 1)

        # 4. Кнопки управления
        controls_box = QHBoxLayout()
        controls_box.setSpacing(8)

        if self.task.task_type == "timer":
            # Кнопка Пауза/Старт
            self.pause_btn = QPushButton("⏸️ Пауза" if not self.task.is_paused else "▶️ Пуск")
            self.pause_btn.setCursor(Qt.PointingHandCursor)
            self.pause_btn.setStyleSheet("""
                QPushButton {
                    background-color: #121624;
                    color: #94a3b8;
                    border: 1px solid #232c45;
                    border-radius: 6px;
                    padding: 5px 10px;
                    font-size: 11px;
                    font-weight: 700;
                }
                QPushButton:hover {
                    background-color: #1f273d;
                    color: #ffffff;
                }
            """)
            self.pause_btn.clicked.connect(self._toggle_timer_pause)
            controls_box.addWidget(self.pause_btn)

            # Кнопка Сброс
            reset_btn = QPushButton("🔄 Сброс")
            reset_btn.setCursor(Qt.PointingHandCursor)
            reset_btn.setStyleSheet("""
                QPushButton {
                    background-color: #121624;
                    color: #94a3b8;
                    border: 1px solid #232c45;
                    border-radius: 6px;
                    padding: 5px 10px;
                    font-size: 11px;
                    font-weight: 700;
                }
                QPushButton:hover {
                    background-color: #1f273d;
                    color: #ffffff;
                }
            """)
            reset_btn.clicked.connect(self._reset_timer)
            controls_box.addWidget(reset_btn)

        else:
            # Для напоминаний/будильников: тумблер Вкл/Выкл
            self.toggle_btn = QPushButton("🟢 Вкл" if self.task.is_active else "⚪ Выкл")
            self.toggle_btn.setCursor(Qt.PointingHandCursor)
            b_col = "#10b981" if self.task.is_active else "#64748b"
            self.toggle_btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: #121624;
                    color: {b_col};
                    border: 1px solid #232c45;
                    border-radius: 6px;
                    padding: 5px 12px;
                    font-size: 11px;
                    font-weight: 700;
                }}
                QPushButton:hover {{
                    background-color: #1f273d;
                }}
            """)
            self.toggle_btn.clicked.connect(self._toggle_active)
            controls_box.addWidget(self.toggle_btn)

        # Кнопка удаления
        del_btn = QPushButton("🗑️")
        del_btn.setFixedSize(30, 30)
        del_btn.setCursor(Qt.PointingHandCursor)
        del_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                color: #64748b;
                border: 1px solid #1f2536;
                border-radius: 6px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #271418;
                color: #ef4444;
                border-color: #7f1d1d;
            }
        """)
        del_btn.clicked.connect(self._delete_task)
        controls_box.addWidget(del_btn)

        layout.addLayout(controls_box)

    def update_countdown(self):
        """Обновляет живое отображение таймера каждую секунду."""
        if self.task.task_type == "timer":
            self.time_lbl.setText(self.task.get_formatted_time())

    def _toggle_timer_pause(self):
        if self.task.is_paused:
            self.todo_service.resume_timer(self.task.id)
            self.pause_btn.setText("⏸️ Пауза")
        else:
            self.todo_service.pause_timer(self.task.id)
            self.pause_btn.setText("▶️ Пуск")
        self.action_requested.emit()

    def _reset_timer(self):
        self.todo_service.reset_timer(self.task.id)
        self.pause_btn.setText("▶️ Пуск")
        self.update_countdown()
        self.action_requested.emit()

    def _toggle_active(self):
        new_state = not self.task.is_active
        self.todo_service.toggle_task_active(self.task.id, new_state)
        b_col = "#10b981" if new_state else "#64748b"
        self.toggle_btn.setText("🟢 Вкл" if new_state else "⚪ Выкл")
        self.toggle_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: #121624;
                color: {b_col};
                border: 1px solid #232c45;
                border-radius: 6px;
                padding: 5px 12px;
                font-size: 11px;
                font-weight: 700;
            }}
            QPushButton:hover {{
                background-color: #1f273d;
            }}
        """)
        self.action_requested.emit()

    def _delete_task(self):
        self.todo_service.delete_task(self.task.id)
        self.action_requested.emit()


# =============================================================================
# 4. ГЛАВНЫЙ ЭКРАН СПИСКА ДЕЛ (TodoListView)
# =============================================================================
class TodoListView(QWidget):
    """
    Экран «Список дел» (Будильники, таймеры, напоминания).
    Включает шапку с кнопкой создания, Empty State и динамический список карточек.
    """
    back_to_chat_requested = Signal()
    toast_requested = Signal(str, str, str)

    def __init__(self, todo_service: TodoService, parent=None):
        super().__init__(parent)
        self.todo_service = todo_service
        self.card_widgets: List[TaskCardWidget] = []
        self._build_ui()

    def _build_ui(self):
        self.setObjectName("TodoListViewContainer")
        self.setStyleSheet("""
            #TodoListViewContainer {
                background-color: #0A0B10;
            }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 20, 32, 20)
        layout.setSpacing(14)

        # 1. Шапка раздела
        top_bar = QHBoxLayout()
        header_text_box = QVBoxLayout()
        header_text_box.setSpacing(4)

        main_title = QLabel("Список дел и напоминания")
        main_title.setStyleSheet("color: #FFFFFF; font-size: 20px; font-weight: 700; letter-spacing: 0.3px;")
        subtitle = QLabel("Будильники, таймеры и напоминания с системными оповещениями")
        subtitle.setStyleSheet("color: #94A3B8; font-size: 12px;")
        header_text_box.addWidget(main_title)
        header_text_box.addWidget(subtitle)
        top_bar.addLayout(header_text_box)
        top_bar.addStretch()

        # Кнопка создания новой записи
        self.create_btn = QPushButton("  + Создать задачу")
        self.create_btn.setCursor(Qt.PointingHandCursor)
        self.create_btn.setStyleSheet("""
            QPushButton {
                background-color: #7C3AED;
                color: #FFFFFF;
                border: none;
                border-radius: 11px;
                padding: 7px 18px;
                font-weight: 600;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #8B5CF6;
            }
            QPushButton:pressed {
                background-color: #6D28D9;
            }
        """)
        self.create_btn.clicked.connect(self._open_create_dialog)
        top_bar.addWidget(self.create_btn)

        # Кнопка возврата в диалог
        back_btn = QPushButton("  ← В диалог")
        back_btn.setObjectName("UtilityGithubBtn")
        back_btn.setCursor(Qt.PointingHandCursor)
        back_btn.clicked.connect(self.back_to_chat_requested.emit)
        top_bar.addWidget(back_btn)
        layout.addLayout(top_bar)

        # 2. Основная рабочая область (Empty state или Список карточек)
        self.work_area = QFrame()
        self.work_area.setObjectName("MemoryStatsCard")
        self.work_layout = QVBoxLayout(self.work_area)
        self.work_layout.setContentsMargins(18, 14, 18, 14)

        # Empty State контейнер
        self.empty_state_frame = QFrame()
        empty_vbox = QVBoxLayout(self.empty_state_frame)
        empty_vbox.setAlignment(Qt.AlignCenter)
        empty_vbox.setSpacing(14)

        empty_icon = QLabel()
        empty_icon.setPixmap(render_svg_pixmap(SVG_CLOCK, "#8B5CF6", 48))
        empty_icon.setAlignment(Qt.AlignCenter)
        empty_vbox.addWidget(empty_icon)

        empty_text = QLabel("Нет напоминаний или будильников. Создать новое?")
        empty_text.setStyleSheet("color: #94A3B8; font-size: 15px; font-weight: 600;")
        empty_text.setAlignment(Qt.AlignCenter)
        empty_vbox.addWidget(empty_text)

        empty_btn = QPushButton("  + Создать первую задачу")
        empty_btn.setCursor(Qt.PointingHandCursor)
        empty_btn.setStyleSheet("""
            QPushButton {
                background-color: #191C29;
                color: #E5E7EB;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 8px;
                padding: 8px 20px;
                font-weight: 600;
                font-size: 13px;
            }
            QPushButton:hover {
                background-color: #212536;
                border-color: #7C3AED;
                color: #FFFFFF;
            }
        """)
        empty_btn.clicked.connect(self._open_create_dialog)
        empty_vbox.addWidget(empty_btn, alignment=Qt.AlignCenter)

        self.work_layout.addWidget(self.empty_state_frame)

        # ScrollArea для карточек задач
        self.scroll_area = SmoothScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setAlignment(Qt.AlignHCenter)
        self.scroll_area.setStyleSheet("background: transparent; border: none;")
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self.tasks_container = QWidget()
        self.tasks_container.setMaximumWidth(1180)
        self.tasks_container.setStyleSheet("background: transparent;")
        self.tasks_vbox = QVBoxLayout(self.tasks_container)
        self.tasks_vbox.setContentsMargins(4, 4, 4, 4)
        self.tasks_vbox.setSpacing(10)
        self.tasks_vbox.setAlignment(Qt.AlignTop)

        self.scroll_area.setWidget(self.tasks_container)
        self.work_layout.addWidget(self.scroll_area)

        layout.addWidget(self.work_area, 1)

        self.refresh_view()

    def refresh_view(self):
        """Перечитывает все задачи из сервиса и перестраивает список карточек."""
        # Очищаем старые виджеты
        while self.tasks_vbox.count():
            item = self.tasks_vbox.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.card_widgets = []

        tasks = self.todo_service.get_all_tasks()
        if not tasks:
            self.empty_state_frame.setVisible(True)
            self.scroll_area.setVisible(False)
        else:
            self.empty_state_frame.setVisible(False)
            self.scroll_area.setVisible(True)

            for t in tasks:
                card = TaskCardWidget(t, self.todo_service, self)
                card.action_requested.connect(self.refresh_view)
                self.tasks_vbox.addWidget(card)
                self.card_widgets.append(card)

    def update_timers(self):
        """Вызывается каждую секунду из главного цикла для плавного обратного отсчета."""
        for card in self.card_widgets:
            card.update_countdown()

    def _open_create_dialog(self):
        dlg = CreateTaskDialog(self.todo_service, self)
        if dlg.exec():
            self.refresh_view()
