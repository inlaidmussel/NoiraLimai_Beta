"""
Assistant/todo_view.py - Пользовательский интерфейс для раздела «Список дел» (OLED spec).
Включает экран со списком задач, Empty State, модальное окно создания с сегментированными табами и окно сигнала.
"""

from __future__ import annotations

import re
from typing import List

from PySide6.QtCore import QDateTime, QRectF, QSize, Qt, QTime, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from chat_widgets import AnimatedStackedWidget
from smooth_scroll import SmoothScrollArea
from todo_service import TaskItemDTO, TodoService
from ui_theme import (
    SVG_BELL,
    SVG_BELL_OFF,
    SVG_CALENDAR,
    SVG_CHECK,
    SVG_CLOCK,
    SVG_HOURGLASS,
    SVG_PAUSE,
    SVG_PLAY,
    SVG_PLUS,
    SVG_REFRESH,
    SVG_TRASH,
    SVG_VOLUME,
    SVG_X,
    create_svg_icon,
    svg_to_pixmap,
)

_EMOJI_STRIP_RE = re.compile(
    r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u23F0-\u23FF\u25AA-\u25FF\u2B00-\u2BFF]+"
)


def _strip_emojis(text: str) -> str:
    return _EMOJI_STRIP_RE.sub("", text or "").strip()


def render_svg_pixmap(svg_code: str, color: str = "#8B5CF6", size: int = 24):
    return svg_to_pixmap(svg_code, color=color, size=size)


# =============================================================================
# 1. МОДАЛЬНОЕ ОКНО СОЗДАНИЯ ЗАДАЧИ (CreateTaskDialog)
# =============================================================================
class CreateTaskDialog(QDialog):
    """Модальное окно создания напоминания, будильника или таймера."""

    def __init__(self, todo_service: TodoService, parent=None):
        super().__init__(parent)
        self.todo_service = todo_service
        self.setWindowTitle("Создание новой задачи")
        self.setFixedSize(500, 530)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._build_ui()

    def _build_ui(self):
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(10, 10, 10, 10)

        container = QFrame()
        container.setObjectName("ModalCard")
        container.setStyleSheet(
            "#ModalCard { background-color: #050507; border: 1px solid #22222A; border-radius: 14px; }"
        )

        layout = QVBoxLayout(container)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        hdr = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        m_title = QLabel("Создание новой задачи")
        m_title.setProperty("role", "h2")
        m_sub = QLabel("Напоминания, будильники и точные таймеры")
        m_sub.setProperty("role", "caption")
        title_box.addWidget(m_title)
        title_box.addWidget(m_sub)
        hdr.addLayout(title_box)
        hdr.addStretch()

        close_btn = QPushButton()
        close_btn.setProperty("variant", "ghost")
        close_btn.setFixedSize(28, 28)
        close_btn.setIcon(create_svg_icon(SVG_X, "#71717A", "#F4F4F5", 14))
        close_btn.setIconSize(QSize(14, 14))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.reject)
        hdr.addWidget(close_btn)
        layout.addLayout(hdr)

        # Сегментированный переключатель вкладок (без эмодзи)
        seg_box = QFrame()
        seg_box.setProperty("variant", "segmented")
        seg_lay = QHBoxLayout(seg_box)
        seg_lay.setContentsMargins(3, 3, 3, 3)
        seg_lay.setSpacing(3)

        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)

        self.tab_btn_rem = QPushButton(" Напоминание / Будильник")
        self.tab_btn_rem.setProperty("variant", "segment")
        self.tab_btn_rem.setCheckable(True)
        self.tab_btn_rem.setFixedHeight(32)
        self.tab_btn_rem.setIcon(create_svg_icon(SVG_CLOCK, "#A1A1AA", "#FFFFFF", 14))
        self.tab_btn_rem.setIconSize(QSize(14, 14))
        self.tab_btn_rem.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tab_btn_rem.clicked.connect(lambda: self._switch_mode_tab(0))
        self._tab_group.addButton(self.tab_btn_rem, 0)
        seg_lay.addWidget(self.tab_btn_rem, 1)

        self.tab_btn_timer = QPushButton(" Таймер")
        self.tab_btn_timer.setProperty("variant", "segment")
        self.tab_btn_timer.setCheckable(True)
        self.tab_btn_timer.setFixedHeight(32)
        self.tab_btn_timer.setIcon(create_svg_icon(SVG_HOURGLASS, "#A1A1AA", "#FFFFFF", 14))
        self.tab_btn_timer.setIconSize(QSize(14, 14))
        self.tab_btn_timer.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tab_btn_timer.clicked.connect(lambda: self._switch_mode_tab(1))
        self._tab_group.addButton(self.tab_btn_timer, 1)
        seg_lay.addWidget(self.tab_btn_timer, 1)

        layout.addWidget(seg_box)

        self.tabs = AnimatedStackedWidget()
        self.tab_reminder = QWidget()
        self.tab_timer = QWidget()
        self._build_reminder_tab()
        self._build_timer_tab()
        self.tabs.addWidget(self.tab_reminder)
        self.tabs.addWidget(self.tab_timer)
        layout.addWidget(self.tabs, 1)

        root_layout.addWidget(container)
        self._switch_mode_tab(0, animate=False)

    def _switch_mode_tab(self, index: int, animate: bool = True) -> None:
        if animate and self.isVisible():
            self.tabs.setCurrentIndexAnimated(index)
        else:
            self.tabs.setCurrentIndex(index)
        self.tab_btn_rem.setChecked(index == 0)
        self.tab_btn_timer.setChecked(index == 1)
        self.tab_btn_rem.setProperty("active", "true" if index == 0 else "false")
        self.tab_btn_timer.setProperty("active", "true" if index == 1 else "false")
        for b in (self.tab_btn_rem, self.tab_btn_timer):
            b.style().unpolish(b)
            b.style().polish(b)

    def _populate_notify_combo(self, combo: QComboBox) -> None:
        combo.addItem(
            create_svg_icon(SVG_BELL, "#A1A1AA", "#FFFFFF", 13),
            "Со звуком и уведомлением",
            "sound_and_popup",
        )
        combo.addItem(
            create_svg_icon(SVG_VOLUME, "#A1A1AA", "#FFFFFF", 13),
            "Только звук",
            "sound_only",
        )
        combo.addItem(
            create_svg_icon(SVG_BELL_OFF, "#A1A1AA", "#FFFFFF", 13),
            "Только уведомление",
            "popup_only",
        )

    def _build_reminder_tab(self):
        vbox = QVBoxLayout(self.tab_reminder)
        vbox.setSpacing(10)
        vbox.setContentsMargins(0, 4, 0, 0)

        type_lbl = QLabel("Тип записи")
        type_lbl.setProperty("role", "caption")
        vbox.addWidget(type_lbl)

        type_seg = QFrame()
        type_seg.setProperty("variant", "segmented")
        type_lay = QHBoxLayout(type_seg)
        type_lay.setContentsMargins(3, 3, 3, 3)
        type_lay.setSpacing(3)

        self.btn_group = QButtonGroup(self)
        self.btn_group.setExclusive(True)

        self.rb_reminder = QPushButton(" Напоминание")
        self.rb_reminder.setProperty("variant", "segment")
        self.rb_reminder.setCheckable(True)
        self.rb_reminder.setChecked(True)
        self.rb_reminder.setFixedHeight(32)
        self.rb_reminder.setIcon(create_svg_icon(SVG_CALENDAR, "#A1A1AA", "#FFFFFF", 14))
        self.rb_reminder.setIconSize(QSize(14, 14))
        self.rb_reminder.setCursor(Qt.CursorShape.PointingHandCursor)

        self.rb_alarm = QPushButton(" Будильник")
        self.rb_alarm.setProperty("variant", "segment")
        self.rb_alarm.setCheckable(True)
        self.rb_alarm.setFixedHeight(32)
        self.rb_alarm.setIcon(create_svg_icon(SVG_BELL, "#A1A1AA", "#FFFFFF", 14))
        self.rb_alarm.setIconSize(QSize(14, 14))
        self.rb_alarm.setCursor(Qt.CursorShape.PointingHandCursor)

        self.btn_group.addButton(self.rb_reminder)
        self.btn_group.addButton(self.rb_alarm)
        self.rb_reminder.toggled.connect(self._on_type_changed)

        type_lay.addWidget(self.rb_reminder, 1)
        type_lay.addWidget(self.rb_alarm, 1)
        vbox.addWidget(type_seg)

        self.when_lbl = QLabel("Дата и время срабатывания")
        self.when_lbl.setProperty("role", "caption")
        vbox.addWidget(self.when_lbl)

        now = QDateTime.currentDateTime().addSecs(3600)
        self.dt_edit = QDateTimeEdit(now)
        self.dt_edit.setCalendarPopup(True)
        self.dt_edit.setDisplayFormat("dd.MM.yyyy HH:mm")
        self.dt_edit.setFixedHeight(36)
        vbox.addWidget(self.dt_edit)

        self.time_edit = QTimeEdit(QTime.currentTime().addSecs(3600))
        self.time_edit.setDisplayFormat("HH:mm")
        self.time_edit.setFixedHeight(36)
        self.time_edit.setVisible(False)
        vbox.addWidget(self.time_edit)

        desc_lbl = QLabel("Описание задачи")
        desc_lbl.setProperty("role", "caption")
        vbox.addWidget(desc_lbl)

        self.desc_input = QLineEdit()
        self.desc_input.setFixedHeight(36)
        self.desc_input.setPlaceholderText("Например: Встреча с командой, Принять витамины...")
        vbox.addWidget(self.desc_input)

        notify_lbl = QLabel("Способ уведомления")
        notify_lbl.setProperty("role", "caption")
        vbox.addWidget(notify_lbl)

        self.notify_combo = QComboBox()
        self.notify_combo.setFixedHeight(36)
        self._populate_notify_combo(self.notify_combo)
        vbox.addWidget(self.notify_combo)

        vbox.addStretch()

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch()
        cancel_btn = QPushButton("Отмена")
        cancel_btn.setProperty("variant", "ghost")
        cancel_btn.setFixedHeight(34)
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        save_btn = QPushButton(" Создать")
        save_btn.setProperty("variant", "primary")
        save_btn.setFixedHeight(34)
        save_btn.setIcon(create_svg_icon(SVG_CHECK, "#FFFFFF", "#FFFFFF", 14))
        save_btn.setIconSize(QSize(14, 14))
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.clicked.connect(self._create_reminder_or_alarm)
        btn_row.addWidget(save_btn)
        vbox.addLayout(btn_row)

        self._on_type_changed()

    def _on_type_changed(self):
        is_rem = self.rb_reminder.isChecked()
        self.rb_reminder.setProperty("active", "true" if is_rem else "false")
        self.rb_alarm.setProperty("active", "true" if not is_rem else "false")
        for b in (self.rb_reminder, self.rb_alarm):
            b.style().unpolish(b)
            b.style().polish(b)
        self.when_lbl.setText("Дата и время срабатывания" if is_rem else "Время будильника")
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

    def _build_timer_tab(self):
        vbox = QVBoxLayout(self.tab_timer)
        vbox.setSpacing(10)
        vbox.setContentsMargins(0, 4, 0, 0)

        dur_lbl = QLabel("Длительность таймера")
        dur_lbl.setProperty("role", "caption")
        vbox.addWidget(dur_lbl)

        dur_row = QHBoxLayout()
        dur_row.setSpacing(10)

        h_box = QVBoxLayout()
        h_lbl = QLabel("Часы")
        h_lbl.setProperty("role", "caption")
        self.spin_h = QSpinBox()
        self.spin_h.setRange(0, 99)
        self.spin_h.setFixedHeight(36)
        h_box.addWidget(h_lbl)
        h_box.addWidget(self.spin_h)
        dur_row.addLayout(h_box)

        m_box = QVBoxLayout()
        m_lbl = QLabel("Минуты")
        m_lbl.setProperty("role", "caption")
        self.spin_m = QSpinBox()
        self.spin_m.setRange(0, 60)
        self.spin_m.setFixedHeight(36)
        self.spin_m.valueChanged.connect(self._on_minutes_spin_changed)
        m_box.addWidget(m_lbl)
        m_box.addWidget(self.spin_m)
        dur_row.addLayout(m_box)

        s_box = QVBoxLayout()
        s_lbl = QLabel("Секунды")
        s_lbl.setProperty("role", "caption")
        self.spin_s = QSpinBox()
        self.spin_s.setRange(0, 60)
        self.spin_s.setFixedHeight(36)
        self.spin_s.valueChanged.connect(self._on_seconds_spin_changed)
        s_box.addWidget(s_lbl)
        s_box.addWidget(self.spin_s)
        dur_row.addLayout(s_box)

        vbox.addLayout(dur_row)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        presets = [
            ("+1 ч", 60, 0),
            ("+30 м", 30, 0),
            ("+15 м", 15, 0),
            ("+10 м", 10, 0),
            ("+30 с", 0, 30),
            ("+10 с", 0, 10),
        ]
        for p_label, add_min, add_sec in presets:
            btn = QPushButton(p_label)
            btn.setProperty("variant", "secondary")
            btn.setFixedHeight(28)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _ch=False, m=add_min, s=add_sec: self._add_time(minutes=m, seconds=s))
            preset_row.addWidget(btn)
        vbox.addLayout(preset_row)

        t_desc_lbl = QLabel("Описание таймера")
        t_desc_lbl.setProperty("role", "caption")
        vbox.addWidget(t_desc_lbl)

        self.timer_desc_input = QLineEdit()
        self.timer_desc_input.setFixedHeight(36)
        self.timer_desc_input.setPlaceholderText("Например: Снять пасту, Заварить чай...")
        vbox.addWidget(self.timer_desc_input)

        t_notif_lbl = QLabel("Способ уведомления")
        t_notif_lbl.setProperty("role", "caption")
        vbox.addWidget(t_notif_lbl)

        self.timer_notify_combo = QComboBox()
        self.timer_notify_combo.setFixedHeight(36)
        self._populate_notify_combo(self.timer_notify_combo)
        vbox.addWidget(self.timer_notify_combo)

        vbox.addStretch()

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch()
        cancel_btn = QPushButton("Отмена")
        cancel_btn.setProperty("variant", "ghost")
        cancel_btn.setFixedHeight(34)
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        launch_btn = QPushButton(" Создать")
        launch_btn.setProperty("variant", "primary")
        launch_btn.setFixedHeight(34)
        launch_btn.setIcon(create_svg_icon(SVG_PLAY, "#FFFFFF", "#FFFFFF", 14))
        launch_btn.setIconSize(QSize(14, 14))
        launch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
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
    """Модальное окно при срабатывании напоминания, будильника или таймера."""

    def __init__(self, task: TaskItemDTO, todo_service: TodoService, parent=None):
        super().__init__(parent)
        self.task = task
        self.todo_service = todo_service
        self.setFixedSize(460, 240)
        self.setWindowFlags(
            Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        card = QFrame()
        card.setObjectName("AlarmAlertCard")
        card.setStyleSheet(
            "#AlarmAlertCard { background-color: #050507; border: 1px solid rgba(245, 158, 11, 0.55); border-radius: 14px; }"
        )

        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(8)
        icon_lbl = QLabel()
        icon_lbl.setFixedSize(22, 22)
        icon_lbl.setPixmap(svg_to_pixmap(SVG_BELL, "#F59E0B", 20))
        hdr_row.addWidget(icon_lbl)

        title_text = "Таймер завершён" if self.task.task_type == "timer" else "Сработал сигнал"
        hdr_title = QLabel(title_text)
        hdr_title.setStyleSheet("color: #F59E0B; font-size: 13px; font-weight: 700; background: transparent;")
        hdr_row.addWidget(hdr_title)
        hdr_row.addStretch()
        layout.addLayout(hdr_row)

        desc_lbl = QLabel(self.task.title)
        desc_lbl.setStyleSheet("color: #F4F4F5; font-size: 16px; font-weight: 700; background: transparent;")
        desc_lbl.setWordWrap(True)
        layout.addWidget(desc_lbl)

        t_lbl = _strip_emojis(self.task.get_type_label())
        m_lbl = _strip_emojis(self.task.get_notify_mode_label())
        time_lbl = QLabel(f"{t_lbl} · {m_lbl}")
        time_lbl.setProperty("role", "caption")
        layout.addWidget(time_lbl)

        layout.addStretch()

        stop_btn = QPushButton(" Остановить")
        stop_btn.setProperty("variant", "primary")
        stop_btn.setFixedHeight(36)
        stop_btn.setIcon(create_svg_icon(SVG_CHECK, "#FFFFFF", "#FFFFFF", 14))
        stop_btn.setIconSize(QSize(14, 14))
        stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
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
    """Карточка отдельной задачи в списке дел (OLED)."""

    action_requested = Signal()

    def __init__(self, task: TaskItemDTO, todo_service: TodoService, parent=None):
        super().__init__(parent)
        self.task = task
        self.todo_service = todo_service
        self._build_ui()

    def _build_ui(self):
        self.setObjectName("TaskCardFrame")
        self.setProperty("variant", "card")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)

        # 1. Иконка + Бейдж типа (12% subtle semantic tint)
        if self.task.task_type == "timer":
            svg_kind = SVG_HOURGLASS
            tint_bg = "rgba(245, 158, 11, 0.12)"
            txt_col = "#F59E0B"
            b_col = "rgba(245, 158, 11, 0.28)"
        elif self.task.task_type == "alarm":
            svg_kind = SVG_BELL
            tint_bg = "rgba(139, 92, 246, 0.14)"
            txt_col = "#A78BFA"
            b_col = "rgba(139, 92, 246, 0.30)"
        else:
            svg_kind = SVG_CALENDAR
            tint_bg = "rgba(16, 185, 129, 0.12)"
            txt_col = "#10B981"
            b_col = "rgba(16, 185, 129, 0.28)"

        icon_pill = QFrame()
        icon_pill.setFixedHeight(26)
        icon_pill.setStyleSheet(
            f"QFrame {{ background-color: {tint_bg}; border: 1px solid {b_col}; border-radius: 6px; }}"
        )
        pill_lay = QHBoxLayout(icon_pill)
        pill_lay.setContentsMargins(8, 0, 10, 0)
        pill_lay.setSpacing(6)
        ic = QLabel()
        ic.setFixedSize(12, 12)
        ic.setPixmap(svg_to_pixmap(svg_kind, txt_col, 12))
        ic.setStyleSheet("background: transparent; border: none;")
        pill_lay.addWidget(ic)

        type_lbl = QLabel(_strip_emojis(self.task.get_type_label()))
        type_lbl.setStyleSheet(
            f"color: {txt_col}; font-size: 11px; font-weight: 600; background: transparent; border: none;"
        )
        pill_lay.addWidget(type_lbl)
        icon_pill.setFixedWidth(124)
        layout.addWidget(icon_pill)

        # 2. Время (JetBrains Mono)
        self.time_lbl = QLabel(self.task.get_formatted_time())
        self.time_lbl.setStyleSheet(
            "color: #F4F4F5; font-family: 'JetBrains Mono', 'Consolas', monospace; "
            "font-size: 14px; font-weight: 600; background: transparent;"
        )
        self.time_lbl.setFixedWidth(160)
        layout.addWidget(self.time_lbl)

        # 3. Описание задачи
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        self.desc_lbl = QLabel(self.task.title)
        self.desc_lbl.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 500; background: transparent;")
        self.desc_lbl.setWordWrap(True)

        notif_lbl = QLabel(_strip_emojis(self.task.get_notify_mode_label()))
        notif_lbl.setProperty("role", "caption")
        title_box.addWidget(self.desc_lbl)
        title_box.addWidget(notif_lbl)
        layout.addLayout(title_box, 1)

        # 4. Кнопки управления
        controls_box = QHBoxLayout()
        controls_box.setSpacing(6)

        if self.task.task_type == "timer":
            is_paused = self.task.is_paused
            self.pause_btn = QPushButton(" Пуск" if is_paused else " Пауза")
            self.pause_btn.setProperty("variant", "secondary")
            self.pause_btn.setFixedHeight(28)
            self.pause_btn.setIcon(
                create_svg_icon(SVG_PLAY if is_paused else SVG_PAUSE, "#A1A1AA", "#F4F4F5", 12)
            )
            self.pause_btn.setIconSize(QSize(12, 12))
            self.pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.pause_btn.clicked.connect(self._toggle_timer_pause)
            controls_box.addWidget(self.pause_btn)

            reset_btn = QPushButton(" Сброс")
            reset_btn.setProperty("variant", "secondary")
            reset_btn.setFixedHeight(28)
            reset_btn.setIcon(create_svg_icon(SVG_REFRESH, "#A1A1AA", "#F4F4F5", 12))
            reset_btn.setIconSize(QSize(12, 12))
            reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            reset_btn.clicked.connect(self._reset_timer)
            controls_box.addWidget(reset_btn)
        else:
            self.toggle_btn = QPushButton("Активно" if self.task.is_active else "Выключено")
            self.toggle_btn.setProperty("variant", "secondary")
            self.toggle_btn.setFixedHeight(28)
            self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._style_toggle_btn(self.task.is_active)
            self.toggle_btn.clicked.connect(self._toggle_active)
            controls_box.addWidget(self.toggle_btn)

        del_btn = QPushButton()
        del_btn.setProperty("variant", "ghost")
        del_btn.setFixedSize(28, 28)
        del_btn.setToolTip("Удалить задачу")
        del_btn.setIcon(create_svg_icon(SVG_TRASH, "#71717A", "#EF4444", 13))
        del_btn.setIconSize(QSize(13, 13))
        del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        del_btn.clicked.connect(self._delete_task)
        controls_box.addWidget(del_btn)

        layout.addLayout(controls_box)

    def _style_toggle_btn(self, active: bool) -> None:
        if active:
            self.toggle_btn.setText(" Вкл")
            self.toggle_btn.setIcon(create_svg_icon(SVG_CHECK, "#10B981", "#10B981", 12))
        else:
            self.toggle_btn.setText(" Выкл")
            self.toggle_btn.setIcon(create_svg_icon(SVG_PAUSE, "#71717A", "#A1A1AA", 12))
        self.toggle_btn.setIconSize(QSize(12, 12))

    def update_countdown(self):
        if self.task.task_type == "timer":
            self.time_lbl.setText(self.task.get_formatted_time())

    def _toggle_timer_pause(self):
        if self.task.is_paused:
            self.todo_service.resume_timer(self.task.id)
            self.pause_btn.setText(" Пауза")
            self.pause_btn.setIcon(create_svg_icon(SVG_PAUSE, "#A1A1AA", "#F4F4F5", 12))
        else:
            self.todo_service.pause_timer(self.task.id)
            self.pause_btn.setText(" Пуск")
            self.pause_btn.setIcon(create_svg_icon(SVG_PLAY, "#A1A1AA", "#F4F4F5", 12))
        self.action_requested.emit()

    def _reset_timer(self):
        self.todo_service.reset_timer(self.task.id)
        self.pause_btn.setText(" Пуск")
        self.pause_btn.setIcon(create_svg_icon(SVG_PLAY, "#A1A1AA", "#F4F4F5", 12))
        self.update_countdown()
        self.action_requested.emit()

    def _toggle_active(self):
        new_state = not self.task.is_active
        self.todo_service.toggle_task_active(self.task.id, new_state)
        self._style_toggle_btn(new_state)
        self.action_requested.emit()

    def _delete_task(self):
        self.todo_service.delete_task(self.task.id)
        self.action_requested.emit()


# =============================================================================
# 4. ГЛАВНЫЙ ЭКРАН СПИСКА ДЕЛ (TodoListView)
# =============================================================================
class _QuickTimerRing(QWidget):
    """Кольцевой индикатор быстрого таймера (120x120px, QPainter, прозрачный фон)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(120, 120)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("background: transparent; border: none;")
        self._total_sec: int = 25 * 60
        self._rem_sec: int = 25 * 60
        self._running: bool = False

    def set_state(self, rem_sec: int, total_sec: int, running: bool) -> None:
        self._rem_sec = max(0, int(rem_sec))
        self._total_sec = max(1, int(total_sec))
        self._running = bool(running)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(10.0, 10.0, self.width() - 20.0, self.height() - 20.0)

        # Тонкий фоновый трек
        p.setPen(QPen(QColor("#1E1E26"), 5.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(rect, 0, 360 * 16)

        # Активная дуга прогресса
        ratio = max(0.0, min(1.0, self._rem_sec / float(self._total_sec)))
        col = QColor("#8B5CF6") if self._running else QColor(139, 92, 246, 150)
        p.setPen(QPen(col, 5.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(rect, 90 * 16, int(-360 * 16 * ratio))

        mins, secs = divmod(self._rem_sec, 60)
        hrs, mins = divmod(mins, 60)
        txt = f"{hrs}:{mins:02d}:{secs:02d}" if hrs > 0 else f"{mins:02d}:{secs:02d}"
        p.setPen(QColor("#F4F4F5"))
        f = QFont("JetBrains Mono", 15 if hrs == 0 else 12, QFont.Weight.DemiBold)
        p.setFont(f)
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, txt)


class TodoListView(QWidget):
    """Экран «Список дел» (2-колоночный дашборд: задачи + быстрый таймер)."""

    back_to_chat_requested = Signal()
    toast_requested = Signal(str, str, str)
    timer_updated = Signal(int, int, bool)  # (remaining_sec, total_sec, running)

    def __init__(self, todo_service: TodoService, parent=None):
        super().__init__(parent)
        self.todo_service = todo_service
        self.card_widgets: List[TaskCardWidget] = []
        self._quick_total_sec: int = 25 * 60
        self._quick_rem_sec: int = 25 * 60
        self._quick_running: bool = False
        self._quick_timer = QTimer(self)
        self._quick_timer.setInterval(1000)
        self._quick_timer.timeout.connect(self._on_quick_timer_tick)
        self._build_ui()

    def _build_ui(self):
        self.setObjectName("TodoListViewContainer")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        top_bar = QHBoxLayout()
        header_text_box = QVBoxLayout()
        header_text_box.setSpacing(2)

        main_title = QLabel("Список дел и напоминания")
        main_title.setProperty("role", "h1")
        subtitle = QLabel("Будильники, таймеры и напоминания с системными оповещениями")
        subtitle.setProperty("role", "subtitle")
        header_text_box.addWidget(main_title)
        header_text_box.addWidget(subtitle)
        top_bar.addLayout(header_text_box)
        top_bar.addStretch()

        self.create_btn = QPushButton(" Создать задачу")
        self.create_btn.setProperty("variant", "primary")
        self.create_btn.setFixedHeight(34)
        self.create_btn.setIcon(create_svg_icon(SVG_PLUS, "#FFFFFF", "#FFFFFF", 14))
        self.create_btn.setIconSize(QSize(14, 14))
        self.create_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.create_btn.clicked.connect(self._open_create_dialog)
        top_bar.addWidget(self.create_btn)

        layout.addLayout(top_bar)

        # 2-колоночный дашборд: слева список задач, справа быстрый таймер и фокус дня
        cols = QHBoxLayout()
        cols.setSpacing(14)

        self.work_area = QFrame()
        self.work_area.setObjectName("MemoryStatsCard")
        self.work_area.setProperty("variant", "card")
        self.work_layout = QVBoxLayout(self.work_area)
        self.work_layout.setContentsMargins(16, 14, 16, 14)

        self.empty_state_frame = QFrame()
        self.empty_state_frame.setStyleSheet("background: transparent; border: none;")
        empty_vbox = QVBoxLayout(self.empty_state_frame)
        empty_vbox.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_vbox.setSpacing(12)

        empty_icon = QLabel()
        empty_icon.setPixmap(svg_to_pixmap(SVG_CLOCK, "#8B5CF6", 40))
        empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_vbox.addWidget(empty_icon)

        empty_text = QLabel("Активных напоминаний, будильников и таймеров пока нет")
        empty_text.setProperty("role", "subtitle")
        empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_vbox.addWidget(empty_text)

        empty_btn = QPushButton(" Создать первую задачу")
        empty_btn.setProperty("variant", "secondary")
        empty_btn.setFixedHeight(34)
        empty_btn.setIcon(create_svg_icon(SVG_PLUS, "#E4E4E7", "#FFFFFF", 14))
        empty_btn.setIconSize(QSize(14, 14))
        empty_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        empty_btn.clicked.connect(self._open_create_dialog)
        empty_vbox.addWidget(empty_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        self.work_layout.addWidget(self.empty_state_frame)

        self.scroll_area = SmoothScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.scroll_area.setStyleSheet("background: transparent; border: none;")
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.tasks_container = QWidget()
        self.tasks_container.setMaximumWidth(1180)
        self.tasks_container.setStyleSheet("background: transparent;")
        self.tasks_vbox = QVBoxLayout(self.tasks_container)
        self.tasks_vbox.setContentsMargins(2, 4, 2, 4)
        self.tasks_vbox.setSpacing(8)
        self.tasks_vbox.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.scroll_area.setWidget(self.tasks_container)
        self.work_layout.addWidget(self.scroll_area)
        cols.addWidget(self.work_area, 1)

        right_panel = QFrame()
        right_panel.setObjectName("TodoQuickTimerCard")
        right_panel.setProperty("variant", "card")
        right_panel.setFixedWidth(316)
        rp_lay = QVBoxLayout(right_panel)
        rp_lay.setContentsMargins(16, 16, 16, 16)
        rp_lay.setSpacing(12)

        rp_title = QLabel("Быстрый таймер")
        rp_title.setProperty("role", "h2")
        rp_title.setStyleSheet("background: transparent; border: none;")
        rp_lay.addWidget(rp_title)

        self.timer_ring = _QuickTimerRing(right_panel)
        rp_lay.addWidget(self.timer_ring, 0, Qt.AlignmentFlag.AlignCenter)

        presets_grid = QGridLayout()
        presets_grid.setSpacing(8)
        presets_grid.setColumnStretch(0, 1)
        presets_grid.setColumnStretch(1, 1)
        self._preset_btns = []
        for idx, (lbl, mins) in enumerate((("5м", 5), ("15м", 15), ("25м", 25), ("1ч", 60))):
            pb = QPushButton(lbl)
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.setFixedHeight(32)
            pb._preset_mins = mins
            pb.clicked.connect(lambda _c=False, m=mins: self._set_quick_timer(m * 60, auto_start=True))
            presets_grid.addWidget(pb, idx // 2, idx % 2)
            self._preset_btns.append(pb)
        self._sync_preset_btn_styles()
        rp_lay.addLayout(presets_grid)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(8)
        self.timer_toggle_btn = QPushButton("Старт")
        self.timer_toggle_btn.setProperty("variant", "primary")
        self.timer_toggle_btn.setFixedHeight(34)
        self.timer_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.timer_toggle_btn.clicked.connect(self._toggle_quick_timer)
        ctrl_row.addWidget(self.timer_toggle_btn, 2)

        reset_btn = QPushButton("Сброс")
        reset_btn.setProperty("variant", "secondary")
        reset_btn.setFixedHeight(34)
        reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        reset_btn.clicked.connect(self._reset_quick_timer)
        ctrl_row.addWidget(reset_btn, 1)
        rp_lay.addLayout(ctrl_row)

        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet("background-color: #18181D; border: none;")
        rp_lay.addWidget(sep)

        focus_lbl = QLabel("Фокус дня")
        focus_lbl.setProperty("role", "h2")
        focus_lbl.setStyleSheet("background: transparent; border: none;")
        rp_lay.addWidget(focus_lbl)

        self.focus_input = QLineEdit()
        self.focus_input.setPlaceholderText("Главная цель на сегодня...")
        rp_lay.addWidget(self.focus_input)
        rp_lay.addStretch(1)

        cols.addWidget(right_panel)
        layout.addLayout(cols, 1)
        self.refresh_view()

    def _sync_preset_btn_styles(self) -> None:
        active_mins = int(round(self._quick_total_sec / 60))
        for pb in getattr(self, "_preset_btns", []):
            is_act = (getattr(pb, "_preset_mins", -1) == active_mins)
            if is_act:
                pb.setStyleSheet(
                    "QPushButton { background-color: rgba(139, 92, 246, 0.14); "
                    "border: 1px solid rgba(139, 92, 246, 0.55); border-radius: 8px; "
                    "color: #F4F4F5; padding: 0 6px; font-size: 12px; font-weight: 600; }"
                    "QPushButton:hover { background-color: rgba(139, 92, 246, 0.22); }"
                )
            else:
                pb.setStyleSheet(
                    "QPushButton { background-color: #121217; border: 1px solid #22222A; "
                    "border-radius: 8px; color: #E4E4E7; padding: 0 6px; font-size: 12px; font-weight: 500; }"
                    "QPushButton:hover { background-color: #18181F; border-color: #32323E; color: #FFFFFF; }"
                )

    def _set_quick_timer(self, seconds: int, auto_start: bool = False) -> None:
        self._quick_total_sec = max(1, int(seconds))
        self._quick_rem_sec = self._quick_total_sec
        self._quick_running = bool(auto_start)
        if self._quick_running:
            self._quick_timer.start()
            self.timer_toggle_btn.setText("Пауза")
        else:
            self._quick_timer.stop()
            self.timer_toggle_btn.setText("Старт")
        self._sync_preset_btn_styles()
        self.timer_ring.set_state(self._quick_rem_sec, self._quick_total_sec, self._quick_running)
        self.timer_updated.emit(self._quick_rem_sec, self._quick_total_sec, self._quick_running)

    def _toggle_quick_timer(self) -> None:
        if self._quick_rem_sec <= 0:
            self._quick_rem_sec = self._quick_total_sec
        self._quick_running = not self._quick_running
        if self._quick_running:
            self._quick_timer.start()
            self.timer_toggle_btn.setText("Пауза")
        else:
            self._quick_timer.stop()
            self.timer_toggle_btn.setText("Старт")
        self.timer_ring.set_state(self._quick_rem_sec, self._quick_total_sec, self._quick_running)
        self.timer_updated.emit(self._quick_rem_sec, self._quick_total_sec, self._quick_running)

    def _reset_quick_timer(self) -> None:
        self._set_quick_timer(self._quick_total_sec, auto_start=False)

    def _on_quick_timer_tick(self) -> None:
        if not self._quick_running:
            return
        self._quick_rem_sec = max(0, self._quick_rem_sec - 1)
        if self._quick_rem_sec == 0:
            self._quick_running = False
            self._quick_timer.stop()
            self.timer_toggle_btn.setText("Старт")
            self.toast_requested.emit("Таймер завершён", "Время фокуса вышло!", SVG_CLOCK)
        self.timer_ring.set_state(self._quick_rem_sec, self._quick_total_sec, self._quick_running)
        self.timer_updated.emit(self._quick_rem_sec, self._quick_total_sec, self._quick_running)

    def refresh_view(self):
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
        for card in self.card_widgets:
            card.update_countdown()

    def _open_create_dialog(self):
        dlg = CreateTaskDialog(self.todo_service, self)
        if dlg.exec():
            self.refresh_view()
