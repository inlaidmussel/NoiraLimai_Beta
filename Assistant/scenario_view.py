"""
Assistant/scenario_view.py - Пользовательский интерфейс модуля «Сценарии» (OLED minimal spec).
Включает главный список сценариев и блочный визуальный конструктор цепочек автоматизации.
"""

from __future__ import annotations

import os
import re
from typing import List, Optional

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from chat_widgets import AnimatedStackedWidget
from scenario_manager import (
    ScenarioBlockDTO,
    ScenarioDTO,
    ScenarioManager,
    ScenarioRunnerThread,
)
from smooth_scroll import SmoothScrollArea
from ui_theme import (
    SVG_ACTIVITY,
    SVG_BOLT,
    SVG_CHECK,
    SVG_CHEVRON_DOWN,
    SVG_CHEVRON_UP,
    SVG_FOLDER,
    SVG_GLOBE,
    SVG_HOURGLASS,
    SVG_INFO,
    SVG_MUSIC,
    SVG_PLAY,
    SVG_PLUS,
    SVG_SCENARIOS,
    SVG_SKIP_BACK,
    SVG_SKIP_FORWARD,
    SVG_SPARKLES,
    SVG_TRASH,
    SVG_VOLUME,
    SVG_VOLUME_MUTE,
    SVG_X,
    create_svg_icon,
    svg_to_pixmap,
)

SVG_EDIT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>"""
SVG_STOP = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>"""

_EMOJI_STRIP_RE = re.compile(
    r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u23F0-\u23FF\u25AA-\u25FF\u2B00-\u2BFF]+"
)


def _clean(text: str) -> str:
    return _EMOJI_STRIP_RE.sub("", text or "").strip()


def render_svg_pixmap(svg_code: str, color: str = "#8B5CF6", size: int = 24):
    return svg_to_pixmap(svg_code, color=color, size=size)


# =============================================================================
# 1. КАРТОЧКА СЦЕНАРИЯ В СПИСКЕ (ScenarioCardWidget)
# =============================================================================
class ScenarioCardWidget(QFrame):
    """Горизонтальная карточка сценария (OLED)."""

    edit_requested = Signal(str)
    delete_requested = Signal(str)
    toast_requested = Signal(str, str, str)

    def __init__(self, scenario: ScenarioDTO, manager: ScenarioManager, parent=None):
        super().__init__(parent)
        self.scenario = scenario
        self.manager = manager
        self.runner_thread: Optional[ScenarioRunnerThread] = None
        self._build_ui()

    def _build_ui(self):
        self.setObjectName("ScenarioCard")
        self.setProperty("variant", "card")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(14)

        icon_box = QFrame()
        icon_box.setFixedSize(42, 42)
        icon_box.setStyleSheet(
            "background-color: rgba(139, 92, 246, 0.12); border: 1px solid rgba(139, 92, 246, 0.25); border-radius: 10px;"
        )
        ib_layout = QVBoxLayout(icon_box)
        ib_layout.setContentsMargins(0, 0, 0, 0)
        ib_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        scen_icon = QLabel()
        scen_icon.setStyleSheet("background: transparent; border: none;")
        scen_icon.setPixmap(svg_to_pixmap(SVG_SCENARIOS, "#8B5CF6", 20))
        ib_layout.addWidget(scen_icon)
        layout.addWidget(icon_box)

        info_box = QVBoxLayout()
        info_box.setSpacing(4)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self.name_lbl = QLabel(self.scenario.name)
        self.name_lbl.setProperty("role", "h2")
        title_row.addWidget(self.name_lbl)

        steps_cnt = self.scenario.get_steps_count()
        step_word = "блоков"
        if steps_cnt % 10 == 1 and steps_cnt % 100 != 11:
            step_word = "блок"
        elif 2 <= steps_cnt % 10 <= 4 and not (12 <= steps_cnt % 100 <= 14):
            step_word = "блока"
        steps_badge = QLabel(f"{steps_cnt} {step_word}")
        steps_badge.setStyleSheet(
            "background-color: #121217; color: #A1A1AA; border: 1px solid #1E1E24; "
            "border-radius: 5px; padding: 2px 7px; font-family: 'JetBrains Mono', monospace; "
            "font-size: 10px; font-weight: 600;"
        )
        title_row.addWidget(steps_badge)
        title_row.addStretch()
        info_box.addLayout(title_row)

        preview_text = (
            " -> ".join([_clean(b.get_summary()) for b in self.scenario.blocks])
            if self.scenario.blocks
            else "Нет действий"
        )
        if len(preview_text) > 92:
            preview_text = preview_text[:89] + "..."
        self.preview_lbl = QLabel(preview_text)
        self.preview_lbl.setProperty("role", "caption")
        info_box.addWidget(self.preview_lbl)

        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet(
            "color: #8B5CF6; font-size: 11px; font-weight: 600; background: transparent;"
        )
        self.status_lbl.setVisible(False)
        info_box.addWidget(self.status_lbl)

        layout.addLayout(info_box, 1)

        controls_row = QHBoxLayout()
        controls_row.setSpacing(8)

        self.edit_btn = QPushButton()
        self.edit_btn.setProperty("variant", "secondary")
        self.edit_btn.setFixedSize(32, 32)
        self.edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit_btn.setIcon(create_svg_icon(SVG_EDIT, "#A1A1AA", "#F4F4F5", 14))
        self.edit_btn.setIconSize(QSize(14, 14))
        self.edit_btn.setToolTip("Редактировать сценарий")
        self.edit_btn.clicked.connect(lambda: self.edit_requested.emit(self.scenario.id))
        controls_row.addWidget(self.edit_btn)

        self.del_btn = QPushButton()
        self.del_btn.setProperty("variant", "ghost")
        self.del_btn.setFixedSize(32, 32)
        self.del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.del_btn.setIcon(create_svg_icon(SVG_TRASH, "#71717A", "#EF4444", 14))
        self.del_btn.setIconSize(QSize(14, 14))
        self.del_btn.setToolTip("Удалить сценарий")
        self.del_btn.clicked.connect(lambda: self.delete_requested.emit(self.scenario.id))
        controls_row.addWidget(self.del_btn)

        self.play_btn = QPushButton(" Пуск")
        self.play_btn.setFixedHeight(32)
        self.play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_btn.setToolTip("Запустить выполнение сценария")
        self._set_play_btn_idle_style()
        self.play_btn.clicked.connect(self._toggle_run)
        controls_row.addWidget(self.play_btn)

        layout.addLayout(controls_row)

    def _set_play_btn_idle_style(self):
        self.play_btn.setProperty("variant", "primary")
        self.play_btn.setText(" Пуск")
        self.play_btn.setIcon(create_svg_icon(SVG_PLAY, "#FFFFFF", "#FFFFFF", 13))
        self.play_btn.setIconSize(QSize(13, 13))
        self.play_btn.style().unpolish(self.play_btn)
        self.play_btn.style().polish(self.play_btn)

    def _set_play_btn_running_style(self):
        self.play_btn.setProperty("variant", "danger")
        self.play_btn.setText(" Стоп")
        self.play_btn.setIcon(create_svg_icon(SVG_STOP, "#EF4444", "#FFFFFF", 13))
        self.play_btn.setIconSize(QSize(13, 13))
        self.play_btn.style().unpolish(self.play_btn)
        self.play_btn.style().polish(self.play_btn)

    def _toggle_run(self):
        if self.runner_thread and self.runner_thread.isRunning():
            self.runner_thread.stop()
            self._set_play_btn_idle_style()
            self.status_lbl.setText("Остановка сценария...")
        else:
            self.runner_thread = ScenarioRunnerThread(self.scenario, self.manager, self)
            self.runner_thread.step_progress.connect(self._on_step_progress)
            self.runner_thread.scenario_finished.connect(self._on_finished)
            self._set_play_btn_running_style()
            self.status_lbl.setVisible(True)
            self.status_lbl.setText("Запуск сценария...")
            self.runner_thread.start()

    def _on_step_progress(self, scen_id: str, step: int, total: int, title: str, detail: str):
        if scen_id == self.scenario.id:
            self.status_lbl.setVisible(True)
            self.status_lbl.setText(_clean(detail))

    def _on_finished(self, scen_id: str, success: bool, msg: str):
        if scen_id == self.scenario.id:
            self._set_play_btn_idle_style()
            self.status_lbl.setVisible(False)
            self.toast_requested.emit(
                f"Сценарий «{self.scenario.name}»",
                _clean(msg),
                SVG_CHECK if success else SVG_INFO,
            )


# =============================================================================
# 2. ВИДЖЕТ ОТДЕЛЬНОГО БЛОКА В КОНСТРУКТОРЕ (BlockItemWidget)
# =============================================================================
class BlockItemWidget(QFrame):
    """Карточка отдельного действия в конструкторе сценария."""

    changed = Signal()
    move_up_requested = Signal(object)
    move_down_requested = Signal(object)
    delete_requested = Signal(object)

    def __init__(self, block: ScenarioBlockDTO, parent=None):
        super().__init__(parent)
        self.block = block
        self._build_ui()

    def _build_ui(self):
        self.setObjectName("BuilderBlockCard")
        self.setProperty("variant", "card")

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 14, 16, 14)
        main_layout.setSpacing(10)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)

        self.step_lbl = QLabel(f"ШАГ {self.block.step}")
        self.step_lbl.setStyleSheet(
            "color: #8B5CF6; font-family: 'JetBrains Mono', monospace; "
            "font-weight: 700; font-size: 11px; background: transparent;"
        )
        top_row.addWidget(self.step_lbl)

        self.type_combo = QComboBox()
        self.type_combo.setMinimumWidth(280)
        self.type_combo.setFixedHeight(34)
        block_types = [
            (SVG_X, "Закрыть программу (CLOSE_APP)", "CLOSE_APP"),
            (SVG_PLAY, "Открыть приложение / игру (OPEN_APP)", "OPEN_APP"),
            (SVG_GLOBE, "Открыть ссылку / медиа (OPEN_URL_OR_MEDIA)", "OPEN_URL_OR_MEDIA"),
            (SVG_VOLUME, "Настроить громкость (SET_VOLUME)", "SET_VOLUME"),
            (SVG_HOURGLASS, "Пауза / Ожидание (DELAY)", "DELAY"),
            (SVG_BOLT, "Эмуляция клавиш / Медиа (HOTKEY)", "HOTKEY"),
            (SVG_ACTIVITY, "Клик мышью / по кнопке (MOUSE_CLICK)", "MOUSE_CLICK"),
            (SVG_SPARKLES, "Умный клик / Vision (SMART_CLICK)", "SMART_CLICK"),
        ]
        for svg, lbl, val in block_types:
            self.type_combo.addItem(create_svg_icon(svg, "#A1A1AA", "#FFFFFF", 13), lbl, val)

        idx = self.type_combo.findData(self.block.type)
        if idx >= 0:
            self.type_combo.setCurrentIndex(idx)
        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        top_row.addWidget(self.type_combo)
        top_row.addStretch()

        up_btn = QPushButton()
        up_btn.setProperty("variant", "secondary")
        up_btn.setFixedSize(28, 28)
        up_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        up_btn.setToolTip("Переместить блок выше")
        up_btn.setIcon(create_svg_icon(SVG_CHEVRON_UP, "#A1A1AA", "#F4F4F5", 13))
        up_btn.setIconSize(QSize(13, 13))
        up_btn.clicked.connect(lambda: self.move_up_requested.emit(self))
        top_row.addWidget(up_btn)

        down_btn = QPushButton()
        down_btn.setProperty("variant", "secondary")
        down_btn.setFixedSize(28, 28)
        down_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        down_btn.setToolTip("Переместить блок ниже")
        down_btn.setIcon(create_svg_icon(SVG_CHEVRON_DOWN, "#A1A1AA", "#F4F4F5", 13))
        down_btn.setIconSize(QSize(13, 13))
        down_btn.clicked.connect(lambda: self.move_down_requested.emit(self))
        top_row.addWidget(down_btn)

        del_btn = QPushButton()
        del_btn.setProperty("variant", "ghost")
        del_btn.setFixedSize(28, 28)
        del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        del_btn.setToolTip("Удалить блок")
        del_btn.setIcon(create_svg_icon(SVG_X, "#71717A", "#EF4444", 13))
        del_btn.setIconSize(QSize(13, 13))
        del_btn.clicked.connect(lambda: self.delete_requested.emit(self))
        top_row.addWidget(del_btn)

        main_layout.addLayout(top_row)

        self.params_container = QWidget()
        self.params_container.setStyleSheet("background: transparent;")
        self.params_layout = QVBoxLayout(self.params_container)
        self.params_layout.setContentsMargins(0, 0, 0, 0)
        self.params_layout.setSpacing(6)
        main_layout.addWidget(self.params_container)

        self._render_params_fields()

    def update_step_number(self, step_num: int):
        self.block.step = step_num
        self.step_lbl.setText(f"ШАГ {step_num}")

    def _on_type_changed(self):
        self.block.type = self.type_combo.currentData()
        self._render_params_fields()
        self.changed.emit()

    def _render_params_fields(self):
        while self.params_layout.count():
            item = self.params_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                while item.layout().count():
                    sub = item.layout().takeAt(0)
                    if sub.widget():
                        sub.widget().deleteLater()

        b_type = self.block.type

        if b_type == "CLOSE_APP":
            lbl = QLabel("Имя процесса или процессов через запятую")
            lbl.setProperty("role", "caption")
            self.params_layout.addWidget(lbl)

            row = QHBoxLayout()
            row.setSpacing(8)
            self.close_input = QLineEdit(self.block.target)
            self.close_input.setFixedHeight(34)
            self.close_input.setPlaceholderText("Например: chrome.exe, Telegram.exe, discord.exe")
            self.close_input.textChanged.connect(self._set_target)
            row.addWidget(self.close_input, 1)

            tasks_btn = QPushButton("Задачи")
            tasks_btn.setProperty("variant", "secondary")
            tasks_btn.setFixedHeight(34)
            tasks_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            tasks_btn.setToolTip("Выбрать запущенный процесс из списка задач")
            tasks_btn.clicked.connect(self._pick_close_process_from_tasks)
            row.addWidget(tasks_btn)

            browse_btn = QPushButton(" Обзор...")
            browse_btn.setProperty("variant", "secondary")
            browse_btn.setFixedHeight(34)
            browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            browse_btn.setIcon(create_svg_icon(SVG_FOLDER, "#A1A1AA", "#F4F4F5", 13))
            browse_btn.setIconSize(QSize(13, 13))
            browse_btn.setToolTip("Выбрать .exe через проводник")
            browse_btn.clicked.connect(self._browse_close_process_file)
            row.addWidget(browse_btn)
            self.params_layout.addLayout(row)

            hint = QLabel("Если программы уже закрыты, шаг не прервет сценарий.")
            hint.setProperty("role", "caption")
            self.params_layout.addWidget(hint)

        elif b_type == "OPEN_APP":
            lbl = QLabel("Путь к .exe / ярлыку или URI-протокол запуска")
            lbl.setProperty("role", "caption")
            self.params_layout.addWidget(lbl)

            row = QHBoxLayout()
            row.setSpacing(8)
            self.open_input = QLineEdit(self.block.target)
            self.open_input.setFixedHeight(34)
            self.open_input.setPlaceholderText("Например: steam://rungameid/570 или C:\\Program Files\\...")
            self.open_input.textChanged.connect(self._set_target)
            row.addWidget(self.open_input, 1)

            tasks_btn = QPushButton("Задачи")
            tasks_btn.setProperty("variant", "secondary")
            tasks_btn.setFixedHeight(34)
            tasks_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            tasks_btn.setToolTip("Выбрать запущенную программу из списка задач")
            tasks_btn.clicked.connect(self._pick_open_app_from_tasks)
            row.addWidget(tasks_btn)

            browse_btn = QPushButton(" Обзор...")
            browse_btn.setProperty("variant", "secondary")
            browse_btn.setFixedHeight(34)
            browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            browse_btn.setIcon(create_svg_icon(SVG_FOLDER, "#A1A1AA", "#F4F4F5", 13))
            browse_btn.setIconSize(QSize(13, 13))
            browse_btn.setToolTip("Выбрать файл через проводник")
            browse_btn.clicked.connect(self._browse_app_file)
            row.addWidget(browse_btn)
            self.params_layout.addLayout(row)

        elif b_type == "OPEN_URL_OR_MEDIA":
            lbl = QLabel("URL-адрес, URI-ссылка или поисковый запрос плейлиста")
            lbl.setProperty("role", "caption")
            self.params_layout.addWidget(lbl)

            input_field = QLineEdit(self.block.target)
            input_field.setFixedHeight(34)
            input_field.setPlaceholderText("Например: https://yandex.ru или playlist:synthwave")
            input_field.textChanged.connect(self._set_target)
            self.params_layout.addWidget(input_field)

            hint = QLabel("Префикс 'playlist:название' выполнит поиск и запуск в Яндекс.Музыке.")
            hint.setProperty("role", "caption")
            self.params_layout.addWidget(hint)

        elif b_type == "SET_VOLUME":
            lbl = QLabel("Цель регулировки и уровень громкости (0–100%)")
            lbl.setProperty("role", "caption")
            self.params_layout.addWidget(lbl)

            row = QHBoxLayout()
            row.setSpacing(10)

            tgt_combo = QComboBox()
            tgt_combo.setFixedHeight(34)
            tgt_combo.addItem(create_svg_icon(SVG_VOLUME, "#A1A1AA", "#FFFFFF", 13), "Вся система (Master)", "master")
            tgt_combo.addItem(create_svg_icon(SVG_MUSIC, "#A1A1AA", "#FFFFFF", 13), "Яндекс.Музыка", "Яндекс.Музыка")
            tgt_combo.addItem(create_svg_icon(SVG_ACTIVITY, "#A1A1AA", "#FFFFFF", 13), "Конкретное приложение...", "custom")
            curr_target = self.block.target or "master"
            if curr_target.lower() in ["master", "вся система", "система"]:
                tgt_combo.setCurrentIndex(0)
            elif curr_target in ["Яндекс.Музыка", "Яндекс Музыка", "yandexmusic"]:
                tgt_combo.setCurrentIndex(1)
            else:
                tgt_combo.setCurrentIndex(2)
            row.addWidget(tgt_combo)

            self.custom_app_input = QLineEdit(self.block.target if tgt_combo.currentIndex() == 2 else "")
            self.custom_app_input.setFixedHeight(34)
            self.custom_app_input.setPlaceholderText("Имя программы, например: chrome.exe")
            self.custom_app_input.setVisible(tgt_combo.currentIndex() == 2)
            self.custom_app_input.textChanged.connect(self._set_target)
            row.addWidget(self.custom_app_input)

            def on_tgt_changed(i):
                if i == 0:
                    self._set_target("master")
                    self.custom_app_input.setVisible(False)
                elif i == 1:
                    self._set_target("Яндекс.Музыка")
                    self.custom_app_input.setVisible(False)
                else:
                    self.custom_app_input.setVisible(True)
                    self._set_target(self.custom_app_input.text())

            tgt_combo.currentIndexChanged.connect(on_tgt_changed)

            val = int(self.block.value if self.block.value is not None else 50)
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0, 100)
            slider.setValue(val)
            spin = QSpinBox()
            spin.setFixedHeight(34)
            spin.setRange(0, 100)
            spin.setValue(val)
            spin.setSuffix("%")

            slider.valueChanged.connect(spin.setValue)
            spin.valueChanged.connect(slider.setValue)
            spin.valueChanged.connect(lambda v: self._set_value(float(v)))

            row.addWidget(slider, 1)
            row.addWidget(spin)
            self.params_layout.addLayout(row)

        elif b_type == "DELAY":
            lbl = QLabel("Время ожидания перед переходом к следующему блоку")
            lbl.setProperty("role", "caption")
            self.params_layout.addWidget(lbl)

            row = QHBoxLayout()
            row.setSpacing(10)
            spin = QSpinBox()
            spin.setFixedHeight(34)
            spin.setRange(1, 300)
            spin.setValue(int(self.block.value if self.block.value is not None else 3))
            spin.setSuffix(" сек")
            spin.valueChanged.connect(lambda v: self._set_value(float(v)))
            row.addWidget(spin)

            hint = QLabel("Пауза позволяет тяжелым играм и приложениям полностью загрузиться.")
            hint.setProperty("role", "caption")
            row.addWidget(hint, 1)
            self.params_layout.addLayout(row)

        elif b_type == "HOTKEY":
            lbl = QLabel("Медиа-команда или комбинация клавиш")
            lbl.setProperty("role", "caption")
            self.params_layout.addWidget(lbl)

            row = QHBoxLayout()
            row.setSpacing(10)
            hk_combo = QComboBox()
            hk_combo.setFixedHeight(34)
            hk_combo.addItem(create_svg_icon(SVG_PLAY, "#A1A1AA", "#FFFFFF", 13), "Воспроизведение / Пауза (Play/Pause)", "play_pause")
            hk_combo.addItem(create_svg_icon(SVG_SKIP_FORWARD, "#A1A1AA", "#FFFFFF", 13), "Следующий трек (Next Track)", "next_track")
            hk_combo.addItem(create_svg_icon(SVG_SKIP_BACK, "#A1A1AA", "#FFFFFF", 13), "Предыдущий трек (Previous Track)", "prev_track")
            hk_combo.addItem(create_svg_icon(SVG_STOP, "#A1A1AA", "#FFFFFF", 13), "Стоп (Stop)", "stop")
            hk_combo.addItem(create_svg_icon(SVG_VOLUME_MUTE, "#A1A1AA", "#FFFFFF", 13), "Вкл/Выкл звук (Mute)", "mute")
            hk_combo.addItem(create_svg_icon(SVG_BOLT, "#A1A1AA", "#FFFFFF", 13), "Своя комбинация клавиш...", "custom")

            curr_hk = (self.block.target or "play_pause").lower()
            idx = -1
            for k_i in range(hk_combo.count()):
                if hk_combo.itemData(k_i) == curr_hk:
                    idx = k_i
                    break
            hk_combo.setCurrentIndex(idx if idx >= 0 else 5)
            row.addWidget(hk_combo)

            self.custom_hk_input = QLineEdit(self.block.target if idx < 0 else "")
            self.custom_hk_input.setFixedHeight(34)
            self.custom_hk_input.setPlaceholderText("Например: Ctrl+Shift+Esc или Alt+Tab")
            self.custom_hk_input.setVisible(hk_combo.currentIndex() == 5)
            self.custom_hk_input.textChanged.connect(self._set_target)
            row.addWidget(self.custom_hk_input, 1)

            def on_hk_changed(i):
                if i < 5:
                    self.custom_hk_input.setVisible(False)
                    self._set_target(hk_combo.itemData(i))
                else:
                    self.custom_hk_input.setVisible(True)
                    self._set_target(self.custom_hk_input.text())

            hk_combo.currentIndexChanged.connect(on_hk_changed)
            self.params_layout.addLayout(row)

        elif b_type == "MOUSE_CLICK":
            desc = QLabel("Параметры клика мыши или управления медиаплеером")
            desc.setProperty("role", "caption")
            self.params_layout.addWidget(desc)

            row = QHBoxLayout()
            row.setSpacing(10)

            click_mode_combo = QComboBox()
            click_mode_combo.setFixedHeight(34)
            click_mode_combo.addItem("Музыка Всё в одном: Слушать + Случайный + Повтор", "yandex_play_full")
            click_mode_combo.addItem("Кнопка «Слушать» (Яндекс Музыка)", "yellow_play_button")
            click_mode_combo.addItem("Кнопка «Случайный трек» (Яндекс Музыка)", "yandex_shuffle")
            click_mode_combo.addItem("Кнопка «Повтор плейлиста» (Яндекс Музыка)", "yandex_repeat")
            click_mode_combo.addItem("По точным координатам X, Y", "coords")
            click_mode_combo.addItem("В текущей позиции курсора", "current")

            cur_target = self.block.target or "yandex_play_full"
            idx_found = click_mode_combo.findData(cur_target)
            if idx_found >= 0:
                click_mode_combo.setCurrentIndex(idx_found)
            elif cur_target.startswith("coords:"):
                click_mode_combo.setCurrentIndex(click_mode_combo.findData("coords"))
            elif cur_target == "current":
                click_mode_combo.setCurrentIndex(click_mode_combo.findData("current"))
            else:
                click_mode_combo.setCurrentIndex(0)
            row.addWidget(click_mode_combo, 2)

            coords_edit = QLineEdit()
            coords_edit.setFixedHeight(34)
            coords_edit.setPlaceholderText("X, Y (например: 215, 178)")
            if cur_target.startswith("coords:"):
                coords_edit.setText(cur_target[7:])
            is_coords = click_mode_combo.currentData() == "coords"
            coords_edit.setVisible(is_coords)
            row.addWidget(coords_edit, 2)

            pick_btn = QPushButton(" Захватить мышь (3 сек)")
            pick_btn.setProperty("variant", "secondary")
            pick_btn.setFixedHeight(34)
            pick_btn.setIcon(create_svg_icon(SVG_ACTIVITY, "#8B5CF6", "#FFFFFF", 13))
            pick_btn.setIconSize(QSize(13, 13))
            pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            pick_btn.setVisible(is_coords)
            row.addWidget(pick_btn, 1)

            self._pick_sec = 3

            def do_pick():
                self._pick_sec -= 1
                if self._pick_sec > 0:
                    pick_btn.setText(f" Наведите мышь... ({self._pick_sec})")
                    QTimer.singleShot(1000, do_pick)
                else:
                    pos = QCursor.pos()
                    coords_edit.setText(f"{pos.x()}, {pos.y()}")
                    self._set_target(f"coords:{pos.x()},{pos.y()}")
                    pick_btn.setText(" Захватить мышь (3 сек)")
                    pick_btn.setEnabled(True)

            def start_pick():
                self._pick_sec = 3
                pick_btn.setEnabled(False)
                pick_btn.setText(" Наведите мышь... (3)")
                QTimer.singleShot(1000, do_pick)

            pick_btn.clicked.connect(start_pick)
            coords_edit.textChanged.connect(lambda txt: self._set_target(f"coords:{txt.strip()}"))

            def on_click_mode_changed(idx):
                mode = click_mode_combo.itemData(idx)
                if mode in ["yandex_play_full", "yellow_play_button", "yandex_shuffle", "yandex_repeat"]:
                    coords_edit.setVisible(False)
                    pick_btn.setVisible(False)
                    self._set_target(mode)
                elif mode == "coords":
                    coords_edit.setVisible(True)
                    pick_btn.setVisible(True)
                    val = coords_edit.text().strip() or "215, 178"
                    coords_edit.setText(val)
                    self._set_target(f"coords:{val}")
                elif mode == "current":
                    coords_edit.setVisible(False)
                    pick_btn.setVisible(False)
                    self._set_target("current")

            click_mode_combo.currentIndexChanged.connect(on_click_mode_changed)
            self.params_layout.addLayout(row)

            clicks_row = QHBoxLayout()
            clicks_row.setSpacing(10)
            clicks_lbl = QLabel("Тип нажатия:")
            clicks_lbl.setProperty("role", "caption")
            clicks_row.addWidget(clicks_lbl)

            clicks_spin = QSpinBox()
            clicks_spin.setFixedHeight(32)
            clicks_spin.setRange(1, 2)
            clicks_spin.setValue(int(self.block.value or 1))
            clicks_spin.setSuffix(" клик(а)")
            clicks_spin.valueChanged.connect(lambda val: self._set_value(float(val)))
            clicks_row.addWidget(clicks_spin)
            clicks_row.addStretch()
            self.params_layout.addLayout(clicks_row)

        elif b_type == "SMART_CLICK":
            desc = QLabel("Опишите кнопку или текст на экране (UIA -> WinOCR -> Gemini Vision)")
            desc.setProperty("role", "caption")
            self.params_layout.addWidget(desc)

            row = QHBoxLayout()
            row.setSpacing(10)

            target_edit = QLineEdit()
            target_edit.setFixedHeight(34)
            target_edit.setPlaceholderText("Например: Кнопка Принять игру / Скачать / Пропустить")
            target_edit.setText(self.block.target or "")
            target_edit.textChanged.connect(self._set_target)
            row.addWidget(target_edit, 3)

            clicks_spin = QSpinBox()
            clicks_spin.setFixedHeight(34)
            clicks_spin.setRange(1, 2)
            clicks_spin.setValue(int(self.block.value or 1))
            clicks_spin.setSuffix(" клик(а)")
            clicks_spin.valueChanged.connect(lambda val: self._set_value(float(val)))
            row.addWidget(clicks_spin)

            self.params_layout.addLayout(row)

    def _browse_app_file(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите исполняемый файл или ярлык",
            r"C:\Program Files",
            "Исполняемые файлы (*.exe *.lnk *.url);;Все файлы (*.*)",
        )
        if file_path:
            self.open_input.setText(file_path)
            self._set_target(file_path)

    def _pick_open_app_from_tasks(self):
        from process_picker_dialog import ProcessPickerDialog
        dlg = ProcessPickerDialog(
            self,
            title="Выбор программы для запуска из списка задач",
            return_full_path=True,
        )
        if dlg.exec() and dlg.selected_value():
            self.open_input.setText(dlg.selected_value())
            self._set_target(dlg.selected_value())

    def _pick_close_process_from_tasks(self):
        from process_picker_dialog import ProcessPickerDialog, append_process_token
        dlg = ProcessPickerDialog(
            self,
            title="Выбор процесса для закрытия из списка задач",
            return_full_path=False,
        )
        if dlg.exec() and dlg.selected_value():
            merged = append_process_token(self.close_input.text(), dlg.selected_value())
            self.close_input.setText(merged)
            self._set_target(merged)

    def _browse_close_process_file(self):
        from process_picker_dialog import append_process_token, path_to_process_name
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите исполняемый файл для закрытия",
            r"C:\Program Files",
            "Исполняемые файлы (*.exe);;Все файлы (*.*)",
        )
        if file_path:
            merged = append_process_token(self.close_input.text(), path_to_process_name(file_path))
            self.close_input.setText(merged)
            self._set_target(merged)

    def _set_target(self, txt: str):
        self.block.target = txt.strip()
        self.changed.emit()

    def _set_value(self, val: float):
        self.block.value = val
        self.changed.emit()


# =============================================================================
# 3. ЭКРАН КОНСТРУКТОРА СЦЕНАРИЯ (ScenarioBuilderView)
# =============================================================================
class ScenarioBuilderView(QWidget):
    """Визуальный блочный конструктор сценария (OLED)."""

    save_requested = Signal(ScenarioDTO)
    cancel_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.editing_scenario_id: Optional[str] = None
        self.block_widgets: List[BlockItemWidget] = []
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        top_bar = QHBoxLayout()
        header_text_box = QVBoxLayout()
        header_text_box.setSpacing(2)

        self.header_title = QLabel("Конструктор сценария")
        self.header_title.setProperty("role", "h1")
        self.header_sub = QLabel("Соберите последовательность действий для автоматизации ПК")
        self.header_sub.setProperty("role", "subtitle")
        header_text_box.addWidget(self.header_title)
        header_text_box.addWidget(self.header_sub)
        top_bar.addLayout(header_text_box)
        top_bar.addStretch()

        cancel_btn = QPushButton(" Отмена")
        cancel_btn.setProperty("variant", "ghost")
        cancel_btn.setFixedHeight(34)
        cancel_btn.setIcon(create_svg_icon(SVG_X, "#A1A1AA", "#F4F4F5", 13))
        cancel_btn.setIconSize(QSize(13, 13))
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.cancel_requested.emit)
        top_bar.addWidget(cancel_btn)

        save_btn = QPushButton(" Сохранить сценарий")
        save_btn.setProperty("variant", "primary")
        save_btn.setFixedHeight(34)
        save_btn.setIcon(create_svg_icon(SVG_CHECK, "#FFFFFF", "#FFFFFF", 14))
        save_btn.setIconSize(QSize(14, 14))
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.clicked.connect(self._save_scenario)
        top_bar.addWidget(save_btn)
        layout.addLayout(top_bar)

        meta_card = QFrame()
        meta_card.setProperty("variant", "card")
        meta_layout = QVBoxLayout(meta_card)
        meta_layout.setContentsMargins(16, 14, 16, 14)
        meta_layout.setSpacing(8)

        lbl_name = QLabel("Название сценария")
        lbl_name.setProperty("role", "caption")
        meta_layout.addWidget(lbl_name)

        self.name_input = QLineEdit()
        self.name_input.setFixedHeight(36)
        self.name_input.setPlaceholderText("Например: Игровой запуск, Рабочее утро, Стрим...")
        meta_layout.addWidget(self.name_input)

        lbl_desc = QLabel("Краткое описание (опционально)")
        lbl_desc.setProperty("role", "caption")
        meta_layout.addWidget(lbl_desc)

        self.desc_input = QLineEdit()
        self.desc_input.setFixedHeight(34)
        self.desc_input.setPlaceholderText("Краткая суть автоматизации...")
        meta_layout.addWidget(self.desc_input)

        layout.addWidget(meta_card)

        self.scroll_area = SmoothScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.scroll_area.setStyleSheet("background: transparent; border: none;")
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.chain_container = QWidget()
        self.chain_container.setMaximumWidth(1180)
        self.chain_container.setStyleSheet("background: transparent;")
        self.chain_vbox = QVBoxLayout(self.chain_container)
        self.chain_vbox.setContentsMargins(2, 6, 2, 14)
        self.chain_vbox.setSpacing(0)
        self.chain_vbox.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.scroll_area.setWidget(self.chain_container)
        layout.addWidget(self.scroll_area, 1)

        bottom_bar = QHBoxLayout()
        bottom_bar.setAlignment(Qt.AlignmentFlag.AlignCenter)

        add_block_btn = QPushButton(" Добавить действие в цепочку")
        add_block_btn.setProperty("variant", "secondary")
        add_block_btn.setFixedHeight(36)
        add_block_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_block_btn.setIcon(create_svg_icon(SVG_PLUS, "#8B5CF6", "#FFFFFF", 14))
        add_block_btn.setIconSize(QSize(14, 14))
        add_block_btn.clicked.connect(self._add_empty_block)
        bottom_bar.addWidget(add_block_btn)
        layout.addLayout(bottom_bar)

    def load_scenario(self, scenario: Optional[ScenarioDTO] = None):
        self._clear_chain()
        if scenario:
            self.editing_scenario_id = scenario.id
            self.header_title.setText(f"Редактирование: {scenario.name}")
            self.name_input.setText(scenario.name)
            self.desc_input.setText(scenario.description)
            for b in scenario.blocks:
                b_copy = ScenarioBlockDTO(
                    step=b.step,
                    block_type=b.type,
                    target=b.target,
                    value=b.value,
                    enabled=b.enabled,
                )
                self._append_block_widget(b_copy)
        else:
            self.editing_scenario_id = None
            self.header_title.setText("Создание сценария")
            self.name_input.setText("")
            self.desc_input.setText("")
            self._append_block_widget(ScenarioBlockDTO(step=1, block_type="OPEN_APP", target=""))

        self._refresh_step_numbers_and_connectors()

    def _clear_chain(self):
        while self.chain_vbox.count():
            item = self.chain_vbox.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.block_widgets = []

    def _append_block_widget(self, block: ScenarioBlockDTO):
        w = BlockItemWidget(block, self)
        w.move_up_requested.connect(self._move_block_up)
        w.move_down_requested.connect(self._move_block_down)
        w.delete_requested.connect(self._delete_block)
        self.block_widgets.append(w)

    def _add_empty_block(self):
        new_step = len(self.block_widgets) + 1
        new_block = ScenarioBlockDTO(step=new_step, block_type="OPEN_APP", target="")
        self._append_block_widget(new_block)
        self._refresh_step_numbers_and_connectors()

    def _move_block_up(self, widget: BlockItemWidget):
        idx = self.block_widgets.index(widget)
        if idx > 0:
            self.block_widgets[idx], self.block_widgets[idx - 1] = (
                self.block_widgets[idx - 1],
                self.block_widgets[idx],
            )
            self._refresh_step_numbers_and_connectors()

    def _move_block_down(self, widget: BlockItemWidget):
        idx = self.block_widgets.index(widget)
        if idx < len(self.block_widgets) - 1:
            self.block_widgets[idx], self.block_widgets[idx + 1] = (
                self.block_widgets[idx + 1],
                self.block_widgets[idx],
            )
            self._refresh_step_numbers_and_connectors()

    def _delete_block(self, widget: BlockItemWidget):
        if len(self.block_widgets) <= 1:
            widget.block.target = ""
            widget._render_params_fields()
            return
        self.block_widgets.remove(widget)
        self._refresh_step_numbers_and_connectors()

    def _create_connector_widget(self) -> QWidget:
        connector = QWidget()
        connector.setFixedHeight(28)
        connector.setStyleSheet("background: transparent;")
        c_layout = QVBoxLayout(connector)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        arrow_lbl = QLabel()
        arrow_lbl.setPixmap(svg_to_pixmap(SVG_CHEVRON_DOWN, "#52525B", 16))
        arrow_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        c_layout.addWidget(arrow_lbl)
        return connector

    def _refresh_step_numbers_and_connectors(self):
        while self.chain_vbox.count():
            item = self.chain_vbox.takeAt(0)
            if item.widget() and item.widget() not in self.block_widgets:
                item.widget().deleteLater()

        for idx, w in enumerate(self.block_widgets, start=1):
            w.update_step_number(idx)
            self.chain_vbox.addWidget(w)
            if idx < len(self.block_widgets):
                self.chain_vbox.addWidget(self._create_connector_widget())

    def _save_scenario(self):
        name = self.name_input.text().strip()
        if not name:
            self.name_input.setFocus()
            return

        blocks_to_save = [w.block for w in self.block_widgets]
        for idx, b in enumerate(blocks_to_save, start=1):
            b.step = idx

        scen = ScenarioDTO(
            id=self.editing_scenario_id or f"scen_{os.urandom(4).hex()}",
            name=name,
            description=self.desc_input.text().strip(),
            blocks=blocks_to_save,
        )
        self.save_requested.emit(scen)


# =============================================================================
# 4. ГЛАВНЫЙ ЭКРАН РАЗДЕЛА «СЦЕНАРИИ» (ScenarioMainView)
# =============================================================================
class ScenarioMainView(QWidget):
    """Главный виджет для раздела «Сценарии» (OLED)."""

    back_to_chat_requested = Signal()
    toast_requested = Signal(str, str, str)

    def __init__(self, manager: ScenarioManager, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.card_widgets: List[ScenarioCardWidget] = []
        self._build_ui()

    def _build_ui(self):
        self.setObjectName("ScenarioMainContainer")
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.stacked = AnimatedStackedWidget()
        root_layout.addWidget(self.stacked)

        self.list_page = QWidget()
        self.list_page.setStyleSheet("background: transparent;")
        list_layout = QVBoxLayout(self.list_page)
        list_layout.setContentsMargins(24, 20, 24, 20)
        list_layout.setSpacing(14)

        top_bar = QHBoxLayout()
        header_text_box = QVBoxLayout()
        header_text_box.setSpacing(2)

        main_title = QLabel("Сценарии автоматизации")
        main_title.setProperty("role", "h1")
        subtitle = QLabel("Последовательные цепочки команд и запуск действий в один клик")
        subtitle.setProperty("role", "subtitle")
        header_text_box.addWidget(main_title)
        header_text_box.addWidget(subtitle)
        top_bar.addLayout(header_text_box)
        top_bar.addStretch()

        # Segmented switcher: Шаблоны <-> Холст (Canvas)
        self._mode_seg = QFrame()
        self._mode_seg.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._mode_seg.setStyleSheet(
            "QFrame { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 10px; }"
        )
        ms_lay = QHBoxLayout(self._mode_seg)
        ms_lay.setContentsMargins(3, 3, 3, 3)
        ms_lay.setSpacing(3)
        self._btn_mode_templates = QPushButton("Шаблоны")
        self._btn_mode_canvas = QPushButton("Холст (Canvas)")
        for b, mode in ((self._btn_mode_templates, "templates"), (self._btn_mode_canvas, "canvas")):
            b.setCheckable(True)
            b.setFixedHeight(28)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, m=mode: self._switch_mode(m))
            ms_lay.addWidget(b)
        top_bar.addWidget(self._mode_seg)

        self.create_btn = QPushButton(" Создать сценарий")
        self.create_btn.setProperty("variant", "primary")
        self.create_btn.setFixedHeight(34)
        self.create_btn.setIcon(create_svg_icon(SVG_PLUS, "#FFFFFF", "#FFFFFF", 14))
        self.create_btn.setIconSize(QSize(14, 14))
        self.create_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.create_btn.clicked.connect(self._open_new_scenario_builder)
        top_bar.addWidget(self.create_btn)
        # Keep top_bar pinned above stacked pages by placing it in root_layout
        top_bar_host = QWidget()
        top_bar_host.setStyleSheet("background: transparent;")
        tbh_lay = QVBoxLayout(top_bar_host)
        tbh_lay.setContentsMargins(24, 18, 24, 8)
        tbh_lay.addLayout(top_bar)
        root_layout.insertWidget(0, top_bar_host)
        list_layout.setContentsMargins(24, 4, 24, 20)

        self.work_area = QFrame()
        self.work_area.setObjectName("MemoryStatsCard")
        self.work_area.setProperty("variant", "card")
        self.work_layout = QVBoxLayout(self.work_area)
        self.work_layout.setContentsMargins(16, 14, 16, 14)

        self.empty_state_frame = QFrame()
        self.empty_state_frame.setStyleSheet("background: transparent; border: none;")
        empty_vbox = QVBoxLayout(self.empty_state_frame)
        empty_vbox.setContentsMargins(6, 6, 6, 6)
        empty_vbox.setSpacing(12)

        tpl_hdr_row = QHBoxLayout()
        tpl_hdr_row.setContentsMargins(0, 0, 0, 0)
        tpl_hdr = QLabel("Быстрые шаблоны сценариев (в 1 клик)")
        tpl_hdr.setProperty("role", "h2")
        tpl_hdr_row.addWidget(tpl_hdr)
        tpl_hdr_row.addStretch(1)
        self._restore_templates_btn = QPushButton("Восстановить шаблоны")
        self._restore_templates_btn.setFixedHeight(28)
        self._restore_templates_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._restore_templates_btn.setStyleSheet(
            "QPushButton { background-color: #121217; border: 1px solid #22222A; border-radius: 8px; "
            "color: #A1A1AA; padding: 0 12px; font-size: 11px; font-weight: 500; }"
            "QPushButton:hover { background-color: #18181F; border-color: #8B5CF6; color: #FFFFFF; }"
        )
        self._restore_templates_btn.clicked.connect(self._restore_preset_templates)
        tpl_hdr_row.addWidget(self._restore_templates_btn)
        empty_vbox.addLayout(tpl_hdr_row)

        tpl_sub = QLabel("Запустите готовый профиль, откройте его на холсте или удалите ненужные шаблоны")
        tpl_sub.setProperty("role", "subtitle")
        empty_vbox.addWidget(tpl_sub)

        self._preset_templates = [
            ("Игровой режим", "Закрытие фоновых программ и громкость 80%", [
                ScenarioBlockDTO(step=1, block_type="CLOSE_APP", target="chrome.exe, Telegram.exe"),
                ScenarioBlockDTO(step=2, block_type="SET_VOLUME", target="Система", value=80),
            ]),
            ("Ночной режим", "Тихая громкость 25% и спокойный фон", [
                ScenarioBlockDTO(step=1, block_type="SET_VOLUME", target="Система", value=25),
            ]),
            ("Очистка перед игрой", "Закрытие браузера и мессенджеров перед запуском", [
                ScenarioBlockDTO(step=1, block_type="CLOSE_APP", target="chrome.exe, Discord.exe"),
            ]),
            ("Рабочий старт", "Комфортная громкость 50% и подготовка рабочего окружения", [
                ScenarioBlockDTO(step=1, block_type="SET_VOLUME", target="Система", value=50),
            ]),
        ]
        self.tpl_grid = QGridLayout()
        self.tpl_grid.setSpacing(14)
        self._template_cards: List[QFrame] = []
        self._tpl_empty_label = QLabel("Все шаблоны удалены. Создайте свой сценарий или нажмите «Восстановить шаблоны».")
        self._tpl_empty_label.setStyleSheet("color: #71717A; font-size: 13px; padding: 28px 8px; background: transparent; border: none;")
        self._tpl_empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._tpl_empty_label.setWordWrap(True)
        self._tpl_empty_label.setVisible(False)
        empty_vbox.addLayout(self.tpl_grid)
        empty_vbox.addWidget(self._tpl_empty_label)
        empty_vbox.addStretch(1)
        self.work_layout.addWidget(self.empty_state_frame)

        self.scroll_area = SmoothScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.scroll_area.setStyleSheet("background: transparent; border: none;")
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.scenarios_container = QWidget()
        self.scenarios_container.setMaximumWidth(1180)
        self.scenarios_container.setStyleSheet("background: transparent;")
        self.scenarios_vbox = QVBoxLayout(self.scenarios_container)
        self.scenarios_vbox.setContentsMargins(2, 4, 2, 4)
        self.scenarios_vbox.setSpacing(10)
        self.scenarios_vbox.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.scroll_area.setWidget(self.scenarios_container)
        self.work_layout.addWidget(self.scroll_area)
        list_layout.addWidget(self.work_area, 1)

        self.stacked.addWidget(self.list_page)

        self.builder_view = ScenarioBuilderView(self)
        self.builder_view.save_requested.connect(self._on_scenario_saved)
        self.builder_view.cancel_requested.connect(self._switch_to_list)
        self.stacked.addWidget(self.builder_view)

        # Page 2: Noira Command Canvas (Node-OS)
        from command_canvas import CommandCanvasWidget
        canvas_page = QWidget()
        canvas_page.setStyleSheet("background: transparent;")
        cp_lay = QVBoxLayout(canvas_page)
        cp_lay.setContentsMargins(24, 4, 24, 18)
        self.canvas_widget = CommandCanvasWidget(parent=canvas_page)
        self.canvas_widget.toast_requested.connect(self.toast_requested.emit)
        self.canvas_widget.scenarios_changed.connect(self._rebuild_templates_grid)
        cp_lay.addWidget(self.canvas_widget)
        self.stacked.addWidget(canvas_page)

        self._mode_seg.setVisible(False)
        self._rebuild_templates_grid()
        self.refresh_view()
        self._switch_mode("canvas")

    def bind_canvas_context(self, context: dict) -> None:
        if hasattr(self, "canvas_widget") and self.canvas_widget is not None:
            self.canvas_widget.bind_context(context)

    def shutdown(self) -> None:
        if hasattr(self, "canvas_widget") and self.canvas_widget is not None:
            try:
                self.canvas_widget.shutdown()
            except Exception:
                pass

    def _sync_mode_buttons(self, mode: str) -> None:
        for btn, is_act in (
            (self._btn_mode_templates, mode == "templates"),
            (self._btn_mode_canvas, mode == "canvas"),
        ):
            btn.blockSignals(True)
            btn.setChecked(is_act)
            btn.blockSignals(False)
            if is_act:
                btn.setStyleSheet(
                    "QPushButton { background-color: #181820; border: 1px solid #2E2E3A; "
                    "border-radius: 7px; color: #FFFFFF; font-size: 12px; font-weight: 600; padding: 0 14px; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { background-color: transparent; border: none; "
                    "border-radius: 7px; color: #A1A1AA; font-size: 12px; font-weight: 500; padding: 0 14px; }"
                    "QPushButton:hover { color: #F4F4F5; }"
                )

    def _switch_mode(self, mode: str) -> None:
        self._sync_mode_buttons(mode)
        idx = 2 if mode == "canvas" else 0
        if self.isVisible():
            self.stacked.setCurrentIndexAnimated(idx)
        else:
            self.stacked.setCurrentIndex(idx)
        self.create_btn.setVisible(mode == "templates")

    def _rebuild_templates_grid(self) -> None:
        while self.tpl_grid.count():
            item = self.tpl_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._template_cards = []

        store = getattr(getattr(self, "canvas_widget", None), "store", None)
        hidden = store.hidden_templates() if store is not None else []
        self._restore_templates_btn.setVisible(bool(hidden))

        visible_presets = [
            (n, d, b) for (n, d, b) in self._preset_templates
            if store is None or not store.is_template_hidden(n)
        ]
        self._tpl_empty_label.setVisible(not visible_presets)

        for idx, (p_name, p_desc, p_blocks) in enumerate(visible_presets):
            card = QFrame()
            card.setObjectName("ScenarioPresetCard")
            card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            card.setStyleSheet(
                "QFrame#ScenarioPresetCard {"
                "  background-color: #0B0B0E;"
                "  border: 1px solid #18181D;"
                "  border-radius: 14px;"
                "}"
                "QFrame#ScenarioPresetCard:hover {"
                "  background-color: #101016;"
                "  border: 1px solid rgba(139, 92, 246, 0.45);"
                "}"
            )
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(18, 16, 18, 16)
            c_lay.setSpacing(8)
            t_lbl = QLabel(p_name)
            t_lbl.setStyleSheet("color: #F4F4F5; font-size: 14px; font-weight: 600; background: transparent; border: none;")
            d_lbl = QLabel(p_desc)
            d_lbl.setStyleSheet("color: #71717A; font-size: 12px; background: transparent; border: none;")
            d_lbl.setWordWrap(True)
            c_lay.addWidget(t_lbl)
            c_lay.addWidget(d_lbl)
            c_lay.addStretch(1)

            btn_row = QHBoxLayout()
            btn_row.setSpacing(8)
            run_b = QPushButton("Запустить")
            run_b.setProperty("variant", "primary")
            run_b.setFixedHeight(30)
            run_b.setCursor(Qt.CursorShape.PointingHandCursor)
            run_b.clicked.connect(lambda _c=False, n=p_name, b=p_blocks: self._run_preset_template(n, b))
            edit_b = QPushButton("Редактировать")
            edit_b.setFixedHeight(30)
            edit_b.setCursor(Qt.CursorShape.PointingHandCursor)
            edit_b.setStyleSheet(
                "QPushButton { background-color: #121217; border: 1px solid #22222A; border-radius: 8px; "
                "color: #E4E4E7; padding: 0 12px; font-size: 12px; font-weight: 500; }"
                "QPushButton:hover { background-color: #18181F; border-color: #2E2E38; color: #FFFFFF; }"
            )
            edit_b.clicked.connect(lambda _c=False, n=p_name, b=p_blocks: self._edit_preset_template(n, b))
            del_b = QPushButton()
            del_b.setFixedSize(30, 30)
            del_b.setCursor(Qt.CursorShape.PointingHandCursor)
            del_b.setToolTip("Удалить шаблон")
            del_b.setIcon(create_svg_icon(SVG_TRASH, "#71717A", "#EF4444", 14))
            del_b.setIconSize(QSize(14, 14))
            del_b.setStyleSheet(
                "QPushButton { background-color: #121217; border: 1px solid #22222A; border-radius: 8px; }"
                "QPushButton:hover { background-color: rgba(239, 68, 68, 0.14); border-color: rgba(239, 68, 68, 0.55); }"
            )
            del_b.clicked.connect(lambda _c=False, n=p_name: self._delete_preset_template(n))
            btn_row.addWidget(run_b)
            btn_row.addWidget(edit_b)
            btn_row.addStretch(1)
            btn_row.addWidget(del_b)
            c_lay.addLayout(btn_row)
            self.tpl_grid.addWidget(card, idx // 2, idx % 2)
            self._template_cards.append(card)

    def _delete_preset_template(self, name: str) -> None:
        cw = getattr(self, "canvas_widget", None)
        if cw is not None and cw.store.hide_template(name):
            cw.runtime.register_background_triggers()
            cw.sync_from_store()
        self._rebuild_templates_grid()
        self.toast_requested.emit("Сценарии", f"Шаблон «{name}» удалён.", SVG_TRASH)

    def _restore_preset_templates(self) -> None:
        cw = getattr(self, "canvas_widget", None)
        if cw is not None:
            cw.store.restore_templates()
            cw.runtime.register_background_triggers()
            cw.sync_from_store()
        self._rebuild_templates_grid()
        self.toast_requested.emit("Сценарии", "Стандартные шаблоны восстановлены.", SVG_CHECK)

    def refresh_view(self):
        self._rebuild_templates_grid()
        while self.scenarios_vbox.count():
            item = self.scenarios_vbox.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.card_widgets = []

        scenarios = self.manager.get_all_scenarios()
        if not scenarios:
            self.empty_state_frame.setVisible(True)
            self.scroll_area.setVisible(False)
        else:
            self.empty_state_frame.setVisible(False)
            self.scroll_area.setVisible(True)

            for s in scenarios:
                card = ScenarioCardWidget(s, self.manager, self)
                card.edit_requested.connect(self._open_edit_scenario_builder)
                card.delete_requested.connect(self._delete_scenario)
                card.toast_requested.connect(self.toast_requested.emit)
                self.scenarios_vbox.addWidget(card)
                self.card_widgets.append(card)

    def _open_new_scenario_builder(self):
        self.builder_view.load_scenario(None)
        self.stacked.setCurrentIndexAnimated(1) if self.isVisible() else self.stacked.setCurrentIndex(1)

    def _open_edit_scenario_builder(self, scen_id: str):
        scen = self.manager.get_scenario(scen_id)
        if scen:
            self.builder_view.load_scenario(scen)
            self.stacked.setCurrentIndexAnimated(1) if self.isVisible() else self.stacked.setCurrentIndex(1)

    def _switch_to_list(self):
        self.stacked.setCurrentIndexAnimated(0) if self.isVisible() else self.stacked.setCurrentIndex(0)
        self.refresh_view()

    def _on_scenario_saved(self, scen: ScenarioDTO):
        self.manager.save_scenario(scen)
        self.toast_requested.emit(
            "Сценарии",
            f"Сценарий «{scen.name}» успешно сохранен.",
            SVG_CHECK,
        )
        self._switch_to_list()

    def _delete_scenario(self, scen_id: str):
        scen = self.manager.get_scenario(scen_id)
        name = scen.name if scen else "Сценарий"
        if self.manager.delete_scenario(scen_id):
            self.toast_requested.emit(
                "Сценарии",
                f"Сценарий «{name}» удален.",
                SVG_TRASH,
            )
            self.refresh_view()

    def _run_preset_template(self, name: str, blocks: List[ScenarioBlockDTO]) -> None:
        dto = ScenarioDTO(id="", name=name, blocks=[
            ScenarioBlockDTO(
                step=b.step,
                block_type=b.type,
                target=b.target,
                value=b.value,
                enabled=b.enabled,
            )
            for b in blocks
        ])
        self.manager.save_scenario(dto)
        self.refresh_view()
        ok, _res = self.manager.execute_scenario(dto)
        self.toast_requested.emit(
            "Сценарии",
            f"Сценарий «{name}» {'выполнен' if ok else 'завершился с ошибками'}.",
            SVG_CHECK,
        )

    def _edit_preset_template(self, name: str, blocks: List[ScenarioBlockDTO]) -> None:
        # Открываем готовый граф этого шаблона на интерактивном холсте (Node-OS)
        if hasattr(self, "canvas_widget") and self.canvas_widget is not None:
            self.canvas_widget.open_preset_by_name(name)
            self._switch_mode("canvas")
            return
        dto = ScenarioDTO(id="", name=name, blocks=[
            ScenarioBlockDTO(
                step=b.step,
                block_type=b.type,
                target=b.target,
                value=b.value,
                enabled=b.enabled,
            )
            for b in blocks
        ])
        self.builder_view.load_scenario(dto)
        self.stacked.setCurrentIndexAnimated(1) if self.isVisible() else self.stacked.setCurrentIndex(1)
