"""
scenario_view.py - Пользовательский интерфейс модуля «Сценарии» (Scenarios).
Включает главный список сценариев с кнопками запуска (▶) в правом углу,
а также блочный визуальный конструктор цепочек автоматизации с соединительными линиями.
"""

import os
from typing import Optional, List, Callable

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QScrollArea, QLineEdit, QSpinBox, QSlider, QComboBox, QFileDialog,
    QStackedWidget, QSizePolicy, QProgressBar
)
from PySide6.QtCore import Qt, Signal, QSize, QTimer
from PySide6.QtGui import QColor, QFont, QPixmap, QIcon, QCursor

from scenario_manager import (
    ScenarioManager, ScenarioDTO, ScenarioBlockDTO, ScenarioRunnerThread
)
from smooth_scroll import SmoothScrollArea

# SVG Иконки для интерфейса сценариев
SVG_PLAY = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor"><polygon points="6 4 20 12 6 20 6 4"/></svg>"""
SVG_STOP = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor"><rect x="5" y="5" width="14" height="14" rx="2"/></svg>"""
SVG_EDIT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>"""
SVG_TRASH = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/></svg>"""
SVG_PLUS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>"""
SVG_ARROW_DOWN = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="4" x2="12" y2="20"/><polyline points="18 14 12 20 6 14"/></svg>"""
SVG_SCENARIOS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>"""
SVG_FOLDER = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>"""
SVG_CHECK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>"""


def render_svg_pixmap(svg_code: str, color: str = "#60a5fa", size: int = 24) -> QPixmap:
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtGui import QPainter
    renderer = QSvgRenderer(svg_code.replace('stroke="currentColor"', f'stroke="{color}"').replace('fill="currentColor"', f'fill="{color}"').encode("utf-8"))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return pixmap


# =============================================================================
# 1. КАРТОЧКА СЦЕНАРИЯ В СПИСКЕ (ScenarioCardWidget)
# =============================================================================
class ScenarioCardWidget(QFrame):
    """
    Горизонтальная карточка сценария.
    Справа строго в углу расположена акцентная кнопка Play (▶).
    """
    edit_requested = Signal(str)      # scen_id
    delete_requested = Signal(str)    # scen_id
    toast_requested = Signal(str, str, str)

    def __init__(self, scenario: ScenarioDTO, manager: ScenarioManager, parent=None):
        super().__init__(parent)
        self.scenario = scenario
        self.manager = manager
        self.runner_thread: Optional[ScenarioRunnerThread] = None
        self._build_ui()

    def _build_ui(self):
        self.setObjectName("ScenarioCard")
        self.setStyleSheet("""
            #ScenarioCard {
                background-color: #11131C;
                border: 1px solid rgba(255, 255, 255, 0.05);
                border-top: 1px solid rgba(255, 255, 255, 0.09);
                border-radius: 18px;
            }
            #ScenarioCard:hover {
                background-color: #161926;
                border-color: rgba(124, 58, 237, 0.4);
            }
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(16)

        # 1. Левая иконка сценария
        icon_box = QFrame()
        icon_box.setFixedSize(46, 46)
        icon_box.setStyleSheet("background-color: #161d2d; border: 1px solid #28354f; border-radius: 10px;")
        ib_layout = QVBoxLayout(icon_box)
        ib_layout.setContentsMargins(0, 0, 0, 0)
        ib_layout.setAlignment(Qt.AlignCenter)
        scen_icon = QLabel()
        scen_icon.setPixmap(render_svg_pixmap(SVG_SCENARIOS, "#60a5fa", 22))
        ib_layout.addWidget(scen_icon)
        layout.addWidget(icon_box)

        # 2. Информационная часть (Название, описание, превью шагов)
        info_box = QVBoxLayout()
        info_box.setSpacing(4)

        # Верхняя строка: Название + бейдж количества шагов
        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        self.name_lbl = QLabel(self.scenario.name)
        self.name_lbl.setStyleSheet("color: #ffffff; font-size: 16px; font-weight: 800; letter-spacing: 0.3px;")
        title_row.addWidget(self.name_lbl)

        steps_cnt = self.scenario.get_steps_count()
        step_word = "блоков"
        if steps_cnt % 10 == 1 and steps_cnt % 100 != 11:
            step_word = "блок"
        elif 2 <= steps_cnt % 10 <= 4 and not (12 <= steps_cnt % 100 <= 14):
            step_word = "блока"
        steps_badge = QLabel(f"{steps_cnt} {step_word}")
        steps_badge.setStyleSheet("""
            background-color: #172133;
            color: #60a5fa;
            border: 1px solid #2b3f66;
            border-radius: 6px;
            padding: 2px 8px;
            font-size: 11px;
            font-weight: 700;
        """)
        title_row.addWidget(steps_badge)
        title_row.addStretch()
        info_box.addLayout(title_row)

        # Превью последовательности шагов
        preview_text = " → ".join([b.get_summary() for b in self.scenario.blocks]) if self.scenario.blocks else "Нет действий"
        if len(preview_text) > 85:
            preview_text = preview_text[:82] + "..."
        self.preview_lbl = QLabel(preview_text)
        self.preview_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        info_box.addWidget(self.preview_lbl)

        # Статусная строка (скрыта по умолчанию, активна при выполнении)
        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet("color: #38bdf8; font-size: 11px; font-weight: 700; margin-top: 2px;")
        self.status_lbl.setVisible(False)
        info_box.addWidget(self.status_lbl)

        layout.addLayout(info_box, 1)

        # 3. Правая панель кнопок: Редактировать, Удалить и акцентный PLAY в правом углу
        controls_row = QHBoxLayout()
        controls_row.setSpacing(10)

        # Кнопка редактирования (карандаш)
        self.edit_btn = QPushButton()
        self.edit_btn.setFixedSize(36, 36)
        self.edit_btn.setCursor(Qt.PointingHandCursor)
        self.edit_btn.setIcon(QIcon(render_svg_pixmap(SVG_EDIT, "#94a3b8", 16)))
        self.edit_btn.setToolTip("Редактировать сценарий в конструкторе")
        self.edit_btn.setStyleSheet("""
            QPushButton {
                background-color: #121624;
                border: 1px solid #1f273d;
                border-radius: 8px;
            }
            QPushButton:hover {
                background-color: #1a2238;
                border-color: #3b82f6;
            }
        """)
        self.edit_btn.clicked.connect(lambda: self.edit_requested.emit(self.scenario.id))
        controls_row.addWidget(self.edit_btn)

        # Кнопка удаления (корзина)
        self.del_btn = QPushButton()
        self.del_btn.setFixedSize(36, 36)
        self.del_btn.setCursor(Qt.PointingHandCursor)
        self.del_btn.setIcon(QIcon(render_svg_pixmap(SVG_TRASH, "#ef4444", 16)))
        self.del_btn.setToolTip("Удалить сценарий")
        self.del_btn.setStyleSheet("""
            QPushButton {
                background-color: #161218;
                border: 1px solid #2e181e;
                border-radius: 8px;
            }
            QPushButton:hover {
                background-color: #2b1419;
                border-color: #dc2626;
            }
        """)
        self.del_btn.clicked.connect(lambda: self.delete_requested.emit(self.scenario.id))
        controls_row.addWidget(self.del_btn)

        # КНОПКА PLAY (ТРЕУГОЛЬНИК ▶) — строго справа в углу карточки, акцентная и заметная
        self.play_btn = QPushButton("  ▶ ПУСК")
        self.play_btn.setCursor(Qt.PointingHandCursor)
        self.play_btn.setToolTip("Запустить выполнение сценария")
        self._set_play_btn_idle_style()
        self.play_btn.clicked.connect(self._toggle_run)
        controls_row.addWidget(self.play_btn)

        layout.addLayout(controls_row)

    def _set_play_btn_idle_style(self):
        self.play_btn.setText("  ▶ ПУСК")
        self.play_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #ffffff;
                border: 1.5px solid #10b981;
                border-radius: 8px;
                padding: 8px 18px;
                font-weight: 800;
                font-size: 13px;
                letter-spacing: 0.5px;
            }
            QPushButton:hover {
                background-color: #047857;
                border-color: #34d399;
            }
        """)

    def _set_play_btn_running_style(self):
        self.play_btn.setText("  ⏹ СТОП")
        self.play_btn.setStyleSheet("""
            QPushButton {
                background-color: #dc2626;
                color: #ffffff;
                border: 1.5px solid #ef4444;
                border-radius: 8px;
                padding: 8px 18px;
                font-weight: 800;
                font-size: 13px;
                letter-spacing: 0.5px;
            }
            QPushButton:hover {
                background-color: #b91c1c;
            }
        """)

    def _toggle_run(self):
        if self.runner_thread and self.runner_thread.isRunning():
            self.runner_thread.stop()
            self._set_play_btn_idle_style()
            self.status_lbl.setText("⏹ Остановка сценария...")
        else:
            self.runner_thread = ScenarioRunnerThread(self.scenario, self.manager, self)
            self.runner_thread.step_progress.connect(self._on_step_progress)
            self.runner_thread.scenario_finished.connect(self._on_finished)
            self._set_play_btn_running_style()
            self.status_lbl.setVisible(True)
            self.status_lbl.setText("⏳ Запуск сценария...")
            self.runner_thread.start()

    def _on_step_progress(self, scen_id: str, step: int, total: int, title: str, detail: str):
        if scen_id == self.scenario.id:
            self.status_lbl.setVisible(True)
            self.status_lbl.setText(f"⚡ {detail}")

    def _on_finished(self, scen_id: str, success: bool, msg: str):
        if scen_id == self.scenario.id:
            self._set_play_btn_idle_style()
            self.status_lbl.setVisible(False)
            self.toast_requested.emit(
                f"Сценарий «{self.scenario.name}»",
                msg,
                SVG_CHECK if success else SVG_STOP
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
        self.setStyleSheet("""
            #BuilderBlockCard {
                background-color: #0e121e;
                border: 1.5px solid #202b42;
                border-radius: 10px;
            }
            QLabel {
                color: #e2e8f0;
            }
            QLineEdit, QSpinBox, QComboBox {
                background-color: #141826;
                border: 1px solid #27344f;
                border-radius: 6px;
                padding: 6px 10px;
                color: #ffffff;
                font-size: 12px;
            }
            QLineEdit:focus, QSpinBox:focus, QComboBox:focus {
                border-color: #3b82f6;
            }
        """)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(14, 12, 14, 12)
        main_layout.setSpacing(10)

        # 1. Шапка блока: Порядковый номер + выпадающий список типов + кнопки управления
        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        self.step_lbl = QLabel(f"БЛОК #{self.block.step}")
        self.step_lbl.setStyleSheet("color: #60a5fa; font-weight: 800; font-size: 12px;")
        top_row.addWidget(self.step_lbl)

        # Выбор типа действия
        self.type_combo = QComboBox()
        self.type_combo.setMinimumWidth(260)
        self.type_combo.addItem("🛑 Закрыть программу (CLOSE_APP)", "CLOSE_APP")
        self.type_combo.addItem("🚀 Открыть приложение / игру (OPEN_APP)", "OPEN_APP")
        self.type_combo.addItem("🌐 Открыть ссылку / медиа (OPEN_URL_OR_MEDIA)", "OPEN_URL_OR_MEDIA")
        self.type_combo.addItem("🔊 Настроить громкость (SET_VOLUME)", "SET_VOLUME")
        self.type_combo.addItem("⏳ Пауза / Ожидание (DELAY)", "DELAY")
        self.type_combo.addItem("⌨️ Эмуляция клавиш / Медиа (HOTKEY)", "HOTKEY")
        self.type_combo.addItem("🖱️ Клик мышью / по кнопке (MOUSE_CLICK)", "MOUSE_CLICK")
        self.type_combo.addItem("✨ Умный клик по тексту / Vision (SMART_CLICK)", "SMART_CLICK")

        # Устанавливаем текущий тип
        idx = self.type_combo.findData(self.block.type)
        if idx >= 0:
            self.type_combo.setCurrentIndex(idx)
        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        top_row.addWidget(self.type_combo)

        top_row.addStretch()

        # Кнопка «Вверх»
        up_btn = QPushButton("▲")
        up_btn.setFixedSize(28, 28)
        up_btn.setCursor(Qt.PointingHandCursor)
        up_btn.setToolTip("Переместить блок выше")
        up_btn.setStyleSheet("background-color: #171d2e; border: 1px solid #283652; border-radius: 5px; color: #94a3b8;")
        up_btn.clicked.connect(lambda: self.move_up_requested.emit(self))
        top_row.addWidget(up_btn)

        # Кнопка «Вниз»
        down_btn = QPushButton("▼")
        down_btn.setFixedSize(28, 28)
        down_btn.setCursor(Qt.PointingHandCursor)
        down_btn.setToolTip("Переместить блок ниже")
        down_btn.setStyleSheet("background-color: #171d2e; border: 1px solid #283652; border-radius: 5px; color: #94a3b8;")
        down_btn.clicked.connect(lambda: self.move_down_requested.emit(self))
        top_row.addWidget(down_btn)

        # Кнопка «Удалить»
        del_btn = QPushButton("✕")
        del_btn.setFixedSize(28, 28)
        del_btn.setCursor(Qt.PointingHandCursor)
        del_btn.setToolTip("Удалить этот блок")
        del_btn.setStyleSheet("background-color: #211317; border: 1px solid #451b23; border-radius: 5px; color: #ef4444; font-weight: bold;")
        del_btn.clicked.connect(lambda: self.delete_requested.emit(self))
        top_row.addWidget(del_btn)

        main_layout.addLayout(top_row)

        # 2. Динамический контейнер параметров действия
        self.params_container = QWidget()
        self.params_layout = QVBoxLayout(self.params_container)
        self.params_layout.setContentsMargins(0, 0, 0, 0)
        self.params_layout.setSpacing(6)
        main_layout.addWidget(self.params_container)

        self._render_params_fields()

    def update_step_number(self, step_num: int):
        self.block.step = step_num
        self.step_lbl.setText(f"БЛОК #{step_num}")

    def _on_type_changed(self):
        self.block.type = self.type_combo.currentData()
        self._render_params_fields()
        self.changed.emit()

    def _render_params_fields(self):
        """Перерисовывает поля ввода в зависимости от выбранного типа блока."""
        # Очищаем старые поля
        while self.params_layout.count():
            item = self.params_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                # Удаляем виджеты из вложенного лейаута
                while item.layout().count():
                    sub = item.layout().takeAt(0)
                    if sub.widget():
                        sub.widget().deleteLater()

        b_type = self.block.type

        # 1. CLOSE_APP
        if b_type == "CLOSE_APP":
            lbl = QLabel("Имя процесса или процессов через запятую:")
            lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700;")
            self.params_layout.addWidget(lbl)

            input_field = QLineEdit(self.block.target)
            input_field.setPlaceholderText("Например: chrome.exe, Telegram.exe, discord.exe")
            input_field.textChanged.connect(lambda txt: self._set_target(txt))
            self.params_layout.addWidget(input_field)

            hint = QLabel("ℹ️ Если программы уже закрыты, шаг не прервет сценарий и передаст ход следующему.")
            hint.setStyleSheet("color: #64748b; font-size: 10px;")
            self.params_layout.addWidget(hint)

        # 2. OPEN_APP
        elif b_type == "OPEN_APP":
            lbl = QLabel("Путь к .exe / ярлыку ИЛИ протокол запуска / название программы:")
            lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700;")
            self.params_layout.addWidget(lbl)

            row = QHBoxLayout()
            row.setSpacing(8)
            self.open_input = QLineEdit(self.block.target)
            self.open_input.setPlaceholderText("Например: steam://rungameid/570 или Dota 2 или C:\\Program Files\\...")
            self.open_input.textChanged.connect(lambda txt: self._set_target(txt))
            row.addWidget(self.open_input, 1)

            browse_btn = QPushButton("  Обзор...")
            browse_btn.setCursor(Qt.PointingHandCursor)
            browse_btn.setIcon(QIcon(render_svg_pixmap(SVG_FOLDER, "#ffffff", 14)))
            browse_btn.setStyleSheet("""
                QPushButton {
                    background-color: #1e293b;
                    color: #ffffff;
                    border: 1px solid #334155;
                    border-radius: 6px;
                    padding: 6px 14px;
                    font-size: 11px;
                    font-weight: 700;
                }
                QPushButton:hover {
                    background-color: #2b3a52;
                }
            """)
            browse_btn.clicked.connect(self._browse_app_file)
            row.addWidget(browse_btn)
            self.params_layout.addLayout(row)

        # 3. OPEN_URL_OR_MEDIA
        elif b_type == "OPEN_URL_OR_MEDIA":
            lbl = QLabel("URL-адрес, URI-ссылка или поисковый запрос плейлиста:")
            lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700;")
            self.params_layout.addWidget(lbl)

            input_field = QLineEdit(self.block.target)
            input_field.setPlaceholderText("Например: https://yandex.ru или playlist:zxcursed")
            input_field.textChanged.connect(lambda txt: self._set_target(txt))
            self.params_layout.addWidget(input_field)

            hint = QLabel("ℹ️ Префикс 'playlist:название' выполнит автоматический поиск и запуск в Яндекс.Музыке.")
            hint.setStyleSheet("color: #64748b; font-size: 10px;")
            self.params_layout.addWidget(hint)

        # 4. SET_VOLUME
        elif b_type == "SET_VOLUME":
            lbl = QLabel("Цель регулировки и уровень громкости (0-100%):")
            lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700;")
            self.params_layout.addWidget(lbl)

            row = QHBoxLayout()
            row.setSpacing(10)

            # Выбор цели: Система или Программа
            tgt_combo = QComboBox()
            tgt_combo.addItem("🔊 Вся система (Master)", "master")
            tgt_combo.addItem("🎵 Яндекс.Музыка", "Яндекс.Музыка")
            tgt_combo.addItem("🎮 Конкретное приложение...", "custom")
            curr_target = self.block.target or "master"
            if curr_target.lower() in ["master", "вся система", "система"]:
                tgt_combo.setCurrentIndex(0)
            elif curr_target in ["Яндекс.Музыка", "Яндекс Музыка", "yandexmusic"]:
                tgt_combo.setCurrentIndex(1)
            else:
                tgt_combo.setCurrentIndex(2)
            row.addWidget(tgt_combo)

            self.custom_app_input = QLineEdit(self.block.target if tgt_combo.currentIndex() == 2 else "")
            self.custom_app_input.setPlaceholderText("Имя программы, например: chrome.exe")
            self.custom_app_input.setVisible(tgt_combo.currentIndex() == 2)
            self.custom_app_input.textChanged.connect(lambda txt: self._set_target(txt))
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

            # Ползунок + спинбокс
            val = int(self.block.value if self.block.value is not None else 50)
            slider = QSlider(Qt.Horizontal)
            slider.setRange(0, 100)
            slider.setValue(val)
            spin = QSpinBox()
            spin.setRange(0, 100)
            spin.setValue(val)
            spin.setSuffix("%")

            slider.valueChanged.connect(spin.setValue)
            spin.valueChanged.connect(slider.setValue)
            spin.valueChanged.connect(lambda v: self._set_value(float(v)))

            row.addWidget(slider, 1)
            row.addWidget(spin)
            self.params_layout.addLayout(row)

        # 5. DELAY
        elif b_type == "DELAY":
            lbl = QLabel("Время ожидания (перед переходом к следующему блоку):")
            lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700;")
            self.params_layout.addWidget(lbl)

            row = QHBoxLayout()
            row.setSpacing(10)
            spin = QSpinBox()
            spin.setRange(1, 300)
            spin.setValue(int(self.block.value if self.block.value is not None else 3))
            spin.setSuffix(" сек")
            spin.valueChanged.connect(lambda v: self._set_value(float(v)))
            row.addWidget(spin)

            hint = QLabel("ℹ️ Пауза позволяет тяжелым играм и приложениям загрузиться.")
            hint.setStyleSheet("color: #64748b; font-size: 11px;")
            row.addWidget(hint, 1)
            self.params_layout.addLayout(row)

        # 6. HOTKEY
        elif b_type == "HOTKEY":
            lbl = QLabel("Медиа-команда или комбинация клавиш:")
            lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700;")
            self.params_layout.addWidget(lbl)

            row = QHBoxLayout()
            row.setSpacing(10)
            hk_combo = QComboBox()
            hk_combo.addItem("⏯️ Воспроизведение / Пауза (Play/Pause)", "play_pause")
            hk_combo.addItem("⏭️ Следующий трек (Next Track)", "next_track")
            hk_combo.addItem("⏮️ Предыдущий трек (Previous Track)", "prev_track")
            hk_combo.addItem("⏹️ Стоп (Stop)", "stop")
            hk_combo.addItem("🔇 Вкл/Выкл звук (Mute)", "mute")
            hk_combo.addItem("⌨️ Своя комбинация клавиш...", "custom")

            curr_hk = (self.block.target or "play_pause").lower()
            idx = -1
            for k_i in range(hk_combo.count()):
                if hk_combo.itemData(k_i) == curr_hk:
                    idx = k_i
                    break
            if idx >= 0:
                hk_combo.setCurrentIndex(idx)
            else:
                hk_combo.setCurrentIndex(5)  # Custom

            row.addWidget(hk_combo)

            self.custom_hk_input = QLineEdit(self.block.target if idx < 0 else "")
            self.custom_hk_input.setPlaceholderText("Например: Ctrl+Shift+Esc или Alt+Tab")
            self.custom_hk_input.setVisible(hk_combo.currentIndex() == 5)
            self.custom_hk_input.textChanged.connect(lambda txt: self._set_target(txt))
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

        # 7. MOUSE_CLICK (Клик мышью / кнопка "Слушать" / координаты)
        elif b_type == "MOUSE_CLICK":
            desc = QLabel("Параметры клика мыши (автопоиск жёлтой кнопки «Слушать» или точные координаты):")
            desc.setStyleSheet("color: #94a3b8; font-size: 11px;")
            self.params_layout.addWidget(desc)

            row = QHBoxLayout()
            row.setSpacing(10)

            click_mode_combo = QComboBox()
            click_mode_combo.addItem("⭐ Музыка «Всё в одном»: Слушать + Случайный (🔀) + Повтор (🔁)", "yandex_play_full")
            click_mode_combo.addItem("▶ Жёлтая кнопка «Слушать» (Яндекс Музыка)", "yellow_play_button")
            click_mode_combo.addItem("🔀 Кнопка «Случайный трек» (Яндекс Музыка)", "yandex_shuffle")
            click_mode_combo.addItem("🔁 Кнопка «Повторение плейлиста» (Яндекс Музыка)", "yandex_repeat")
            click_mode_combo.addItem("🎯 По точным координатам X, Y", "coords")
            click_mode_combo.addItem("🖱️ В текущей позиции курсора", "current")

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
            coords_edit.setPlaceholderText("X, Y (например: 215, 178)")
            if cur_target.startswith("coords:"):
                coords_edit.setText(cur_target[7:])
            is_coords = (click_mode_combo.currentData() == "coords")
            coords_edit.setVisible(is_coords)
            row.addWidget(coords_edit, 2)

            pick_btn = QPushButton("📍 Захватить мышь (3 сек)")
            pick_btn.setCursor(Qt.PointingHandCursor)
            pick_btn.setStyleSheet("background-color: #1e293b; color: #38bdf8; border: 1px solid #334155; border-radius: 6px; padding: 6px 10px; font-size: 11px;")
            pick_btn.setVisible(is_coords)
            row.addWidget(pick_btn, 1)

            self._pick_sec = 3
            def do_pick():
                self._pick_sec -= 1
                if self._pick_sec > 0:
                    pick_btn.setText(f"Наведите мышь... ({self._pick_sec})")
                    QTimer.singleShot(1000, do_pick)
                else:
                    pos = QCursor.pos()
                    coords_edit.setText(f"{pos.x()}, {pos.y()}")
                    self._set_target(f"coords:{pos.x()},{pos.y()}")
                    pick_btn.setText("📍 Захватить мышь (3 сек)")
                    pick_btn.setEnabled(True)

            def start_pick():
                self._pick_sec = 3
                pick_btn.setEnabled(False)
                pick_btn.setText("Наведите мышь... (3)")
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

            # Количество кликов
            clicks_row = QHBoxLayout()
            clicks_row.setSpacing(10)
            clicks_lbl = QLabel("Тип нажатия:")
            clicks_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px;")
            clicks_row.addWidget(clicks_lbl)

            clicks_spin = QSpinBox()
            clicks_spin.setRange(1, 2)
            clicks_spin.setValue(int(self.block.value or 1))
            clicks_spin.setSuffix(" клик(а)")
            clicks_spin.valueChanged.connect(lambda val: self._set_value(float(val)))
            clicks_row.addWidget(clicks_spin)
            clicks_row.addStretch()
            self.params_layout.addLayout(clicks_row)

        # 8. SMART_CLICK (Поиск кнопки/текста на экране через UIA / OCR / Gemini Vision)
        elif b_type == "SMART_CLICK":
            desc = QLabel("Опишите кнопку или текст на экране (UIA -> WinOCR -> Gemini Vision):")
            desc.setStyleSheet("color: #94a3b8; font-size: 11px;")
            self.params_layout.addWidget(desc)

            row = QHBoxLayout()
            row.setSpacing(10)

            target_edit = QLineEdit()
            target_edit.setPlaceholderText("Например: Кнопка Принять игру / Скачать / Пропустить заставку")
            target_edit.setText(self.block.target or "")
            target_edit.textChanged.connect(self._set_target)
            row.addWidget(target_edit, 3)

            clicks_spin = QSpinBox()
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
            "Исполняемые файлы (*.exe *.lnk *.url);;Все файлы (*.*)"
        )
        if file_path:
            self.open_input.setText(file_path)
            self._set_target(file_path)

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
    """
    Визуальный блочный конструктор сценария.
    Вертикальная цепочка блоков с визуальными соединительными стрелочками.
    """
    save_requested = Signal(ScenarioDTO)
    cancel_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.editing_scenario_id: Optional[str] = None
        self.block_widgets: List[BlockItemWidget] = []
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 20, 28, 20)
        layout.setSpacing(14)

        # 1. Шапка конструктора
        top_bar = QHBoxLayout()
        header_text_box = QVBoxLayout()
        header_text_box.setSpacing(3)

        self.header_title = QLabel("Конструктор сценария")
        self.header_title.setStyleSheet("color: #FFFFFF; font-size: 20px; font-weight: 700; letter-spacing: 0.3px;")
        self.header_sub = QLabel("Соберите последовательность действий для автоматизации ПК")
        self.header_sub.setStyleSheet("color: #94A3B8; font-size: 12px;")
        header_text_box.addWidget(self.header_title)
        header_text_box.addWidget(self.header_sub)
        top_bar.addLayout(header_text_box)
        top_bar.addStretch()

        # Кнопка возврата (Отмена)
        cancel_btn = QPushButton("  ✕ Отмена")
        cancel_btn.setCursor(Qt.PointingHandCursor)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #191C29;
                color: #E5E7EB;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 8px;
                padding: 7px 16px;
                font-weight: 600;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #212536;
                color: #FFFFFF;
            }
        """)
        cancel_btn.clicked.connect(self.cancel_requested.emit)
        top_bar.addWidget(cancel_btn)

        # Кнопка сохранения
        save_btn = QPushButton("  💾 Сохранить сценарий")
        save_btn.setCursor(Qt.PointingHandCursor)
        save_btn.setStyleSheet("""
            QPushButton {
                background-color: #7C3AED;
                color: #FFFFFF;
                border: none;
                border-radius: 8px;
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
        save_btn.clicked.connect(self._save_scenario)
        top_bar.addWidget(save_btn)
        layout.addLayout(top_bar)

        # 2. Метаданные сценария: Название и Описание
        meta_card = QFrame()
        meta_card.setStyleSheet("background-color: #0b0e17; border: 1.5px solid #1c2438; border-radius: 12px; padding: 6px;")
        meta_layout = QVBoxLayout(meta_card)
        meta_layout.setContentsMargins(16, 12, 16, 12)
        meta_layout.setSpacing(8)

        lbl_name = QLabel("НАЗВАНИЕ СЦЕНАРИЯ:")
        lbl_name.setStyleSheet("color: #60a5fa; font-size: 11px; font-weight: 800; letter-spacing: 0.5px;")
        meta_layout.addWidget(lbl_name)

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("Например: 'Dota2', 'Рабочее утро', 'Стрим'...")
        self.name_input.setStyleSheet("""
            QLineEdit {
                background-color: #111522;
                border: 1px solid #28354f;
                border-radius: 8px;
                padding: 8px 12px;
                color: #ffffff;
                font-size: 14px;
                font-weight: 700;
            }
            QLineEdit:focus {
                border-color: #3b82f6;
            }
        """)
        meta_layout.addWidget(self.name_input)

        lbl_desc = QLabel("КРАТКОЕ ОПИСАНИЕ (ОПЦИОНАЛЬНО):")
        lbl_desc.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700;")
        meta_layout.addWidget(lbl_desc)

        self.desc_input = QLineEdit()
        self.desc_input.setPlaceholderText("Краткая суть автоматизации...")
        self.desc_input.setStyleSheet("""
            QLineEdit {
                background-color: #111522;
                border: 1px solid #28354f;
                border-radius: 8px;
                padding: 7px 12px;
                color: #ffffff;
                font-size: 12px;
            }
            QLineEdit:focus {
                border-color: #3b82f6;
            }
        """)
        meta_layout.addWidget(self.desc_input)

        layout.addWidget(meta_card)

        # 3. Область цепочки блоков (ScrollArea)
        self.scroll_area = SmoothScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setAlignment(Qt.AlignHCenter)
        self.scroll_area.setStyleSheet("background: transparent; border: none;")
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self.chain_container = QWidget()
        self.chain_container.setMaximumWidth(1180)
        self.chain_container.setStyleSheet("background: transparent;")
        self.chain_vbox = QVBoxLayout(self.chain_container)
        self.chain_vbox.setContentsMargins(4, 8, 4, 16)
        self.chain_vbox.setSpacing(0)
        self.chain_vbox.setAlignment(Qt.AlignTop)

        self.scroll_area.setWidget(self.chain_container)
        layout.addWidget(self.scroll_area, 1)

        # 4. Нижняя кнопка: Добавить новый блок
        bottom_bar = QHBoxLayout()
        bottom_bar.setAlignment(Qt.AlignCenter)

        add_block_btn = QPushButton("  + ДОБАВИТЬ ДЕЙСТВИЕ В ЦЕПОЧКУ")
        add_block_btn.setCursor(Qt.PointingHandCursor)
        add_block_btn.setIcon(QIcon(render_svg_pixmap(SVG_PLUS, "#60a5fa", 16)))
        add_block_btn.setStyleSheet("""
            QPushButton {
                background-color: #141a29;
                color: #60a5fa;
                border: 1.5px dashed #2f4066;
                border-radius: 10px;
                padding: 10px 28px;
                font-weight: 800;
                font-size: 13px;
            }
            QPushButton:hover {
                background-color: #1e283d;
                border-color: #3b82f6;
                color: #ffffff;
            }
        """)
        add_block_btn.clicked.connect(self._add_empty_block)
        bottom_bar.addWidget(add_block_btn)
        layout.addLayout(bottom_bar)

    def load_scenario(self, scenario: Optional[ScenarioDTO] = None):
        """Загружает существующий сценарий для редактирования или подготавливает новый."""
        self._clear_chain()
        if scenario:
            self.editing_scenario_id = scenario.id
            self.header_title.setText(f"РЕДАКТИРОВАНИЕ: {scenario.name.upper()}")
            self.name_input.setText(scenario.name)
            self.desc_input.setText(scenario.description)
            for b in scenario.blocks:
                b_copy = ScenarioBlockDTO(step=b.step, block_type=b.type, target=b.target, value=b.value, enabled=b.enabled)
                self._append_block_widget(b_copy)
        else:
            self.editing_scenario_id = None
            self.header_title.setText("СОЗДАНИЕ НОВОГО СЦЕНАРИЯ")
            self.name_input.setText("")
            self.desc_input.setText("")
            # По умолчанию добавляем один пустой блок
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
            self.block_widgets[idx], self.block_widgets[idx - 1] = self.block_widgets[idx - 1], self.block_widgets[idx]
            self._refresh_step_numbers_and_connectors()

    def _move_block_down(self, widget: BlockItemWidget):
        idx = self.block_widgets.index(widget)
        if idx < len(self.block_widgets) - 1:
            self.block_widgets[idx], self.block_widgets[idx + 1] = self.block_widgets[idx + 1], self.block_widgets[idx]
            self._refresh_step_numbers_and_connectors()

    def _delete_block(self, widget: BlockItemWidget):
        if len(self.block_widgets) <= 1:
            # Не удаляем последний оставшийся блок, просто сбрасываем его
            widget.block.target = ""
            widget._render_params_fields()
            return
        self.block_widgets.remove(widget)
        self._refresh_step_numbers_and_connectors()

    def _create_connector_widget(self) -> QWidget:
        """Создает стильный визуальный соединитель между блоками со стрелочкой вниз."""
        connector = QWidget()
        connector.setFixedHeight(34)
        c_layout = QVBoxLayout(connector)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setAlignment(Qt.AlignCenter)

        arrow_lbl = QLabel()
        arrow_lbl.setPixmap(render_svg_pixmap(SVG_ARROW_DOWN, "#3b82f6", 18))
        arrow_lbl.setAlignment(Qt.AlignCenter)
        c_layout.addWidget(arrow_lbl)
        return connector

    def _refresh_step_numbers_and_connectors(self):
        """Перестраивает вертикальный список блоков с нумерацией и стрелочками связи."""
        while self.chain_vbox.count():
            item = self.chain_vbox.takeAt(0)
            if item.widget() and item.widget() not in self.block_widgets:
                item.widget().deleteLater()

        for idx, w in enumerate(self.block_widgets, start=1):
            w.update_step_number(idx)
            self.chain_vbox.addWidget(w)
            # Добавляем соединитель между блоками (кроме последнего)
            if idx < len(self.block_widgets):
                conn = self._create_connector_widget()
                self.chain_vbox.addWidget(conn)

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
            blocks=blocks_to_save
        )
        self.save_requested.emit(scen)


# =============================================================================
# 4. ГЛАВНЫЙ ЭКРАН РАЗДЕЛА «СЦЕНАРИИ» (ScenarioMainView)
# =============================================================================
class ScenarioMainView(QWidget):
    """
    Главный виджет для вкладки меню «СЦЕНАРИИ».
    Управляет переключением между режимом Списка и Конструктором.
    """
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

        self.stacked = QStackedWidget()
        root_layout.addWidget(self.stacked)

        # ---------------------------------------------------------------------
        # Страница 0: Список сценариев (List View)
        # ---------------------------------------------------------------------
        self.list_page = QWidget()
        self.list_page.setStyleSheet("background-color: #0A0B10;")
        list_layout = QVBoxLayout(self.list_page)
        list_layout.setContentsMargins(32, 20, 32, 20)
        list_layout.setSpacing(14)

        # Шапка страницы списка
        top_bar = QHBoxLayout()
        header_text_box = QVBoxLayout()
        header_text_box.setSpacing(4)

        main_title = QLabel("Сценарии автоматизации")
        main_title.setStyleSheet("color: #FFFFFF; font-size: 20px; font-weight: 700; letter-spacing: 0.3px;")
        subtitle = QLabel("Последовательные цепочки команд и запуск действий в один клик")
        subtitle.setStyleSheet("color: #94A3B8; font-size: 12px;")
        header_text_box.addWidget(main_title)
        header_text_box.addWidget(subtitle)
        top_bar.addLayout(header_text_box)
        top_bar.addStretch()

        # Кнопка создания нового сценария
        self.create_btn = QPushButton("  + Создать сценарий")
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
        self.create_btn.clicked.connect(self._open_new_scenario_builder)
        top_bar.addWidget(self.create_btn)

        # Кнопка возврата в диалог
        back_btn = QPushButton("  ← В диалог")
        back_btn.setObjectName("UtilityGithubBtn")
        back_btn.setCursor(Qt.PointingHandCursor)
        back_btn.clicked.connect(self.back_to_chat_requested.emit)
        top_bar.addWidget(back_btn)
        list_layout.addLayout(top_bar)

        # Рабочая область (Empty state или список карточек)
        self.work_area = QFrame()
        self.work_area.setObjectName("MemoryStatsCard")
        self.work_layout = QVBoxLayout(self.work_area)
        self.work_layout.setContentsMargins(18, 14, 18, 14)

        # Empty State
        self.empty_state_frame = QFrame()
        empty_vbox = QVBoxLayout(self.empty_state_frame)
        empty_vbox.setAlignment(Qt.AlignCenter)
        empty_vbox.setSpacing(14)

        empty_icon = QLabel()
        empty_icon.setPixmap(render_svg_pixmap(SVG_SCENARIOS, "#3b82f6", 48))
        empty_icon.setAlignment(Qt.AlignCenter)
        empty_vbox.addWidget(empty_icon)

        empty_text = QLabel("Нет сохраненных сценариев автоматизации. Создать новый?")
        empty_text.setStyleSheet("color: #94a3b8; font-size: 15px; font-weight: 600;")
        empty_text.setAlignment(Qt.AlignCenter)
        empty_vbox.addWidget(empty_text)

        empty_btn = QPushButton("  + СОЗДАТЬ ПЕРВЫЙ СЦЕНАРИЙ")
        empty_btn.setCursor(Qt.PointingHandCursor)
        empty_btn.setStyleSheet("""
            QPushButton {
                background-color: #1e293b;
                color: #60a5fa;
                border: 1.5px solid #3b82f6;
                border-radius: 8px;
                padding: 8px 20px;
                font-weight: 700;
                font-size: 13px;
            }
            QPushButton:hover {
                background-color: #2563eb;
                color: #ffffff;
            }
        """)
        empty_btn.clicked.connect(self._open_new_scenario_builder)
        empty_vbox.addWidget(empty_btn, alignment=Qt.AlignCenter)
        self.work_layout.addWidget(self.empty_state_frame)

        # ScrollArea для карточек
        self.scroll_area = SmoothScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setAlignment(Qt.AlignHCenter)
        self.scroll_area.setStyleSheet("background: transparent; border: none;")
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self.scenarios_container = QWidget()
        self.scenarios_container.setMaximumWidth(1180)
        self.scenarios_container.setStyleSheet("background: transparent;")
        self.scenarios_vbox = QVBoxLayout(self.scenarios_container)
        self.scenarios_vbox.setContentsMargins(4, 4, 4, 4)
        self.scenarios_vbox.setSpacing(12)
        self.scenarios_vbox.setAlignment(Qt.AlignTop)

        self.scroll_area.setWidget(self.scenarios_container)
        self.work_layout.addWidget(self.scroll_area)
        list_layout.addWidget(self.work_area, 1)

        self.stacked.addWidget(self.list_page)

        # ---------------------------------------------------------------------
        # Страница 1: Конструктор сценариев (Builder View)
        # ---------------------------------------------------------------------
        self.builder_view = ScenarioBuilderView(self)
        self.builder_view.save_requested.connect(self._on_scenario_saved)
        self.builder_view.cancel_requested.connect(self._switch_to_list)
        self.stacked.addWidget(self.builder_view)

        self.refresh_view()

    def refresh_view(self):
        """Обновляет список карточек сценариев."""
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
        self.stacked.setCurrentIndex(1)

    def _open_edit_scenario_builder(self, scen_id: str):
        scen = self.manager.get_scenario(scen_id)
        if scen:
            self.builder_view.load_scenario(scen)
            self.stacked.setCurrentIndex(1)

    def _switch_to_list(self):
        self.stacked.setCurrentIndex(0)
        self.refresh_view()

    def _on_scenario_saved(self, scen: ScenarioDTO):
        self.manager.save_scenario(scen)
        self.toast_requested.emit(
            "Сценарии",
            f"Сценарий «{scen.name}» успешно сохранен!",
            SVG_CHECK
        )
        self._switch_to_list()

    def _delete_scenario(self, scen_id: str):
        scen = self.manager.get_scenario(scen_id)
        name = scen.name if scen else "Сценарий"
        if self.manager.delete_scenario(scen_id):
            self.toast_requested.emit(
                "Сценарии",
                f"Сценарий «{name}» удален.",
                SVG_TRASH
            )
            self.refresh_view()
