"""
automation_hub_view.py — Раздел «Команды и профили» (v2.1):
1. Конструктор пользовательских голосовых/текстовых макросов (CustomCommandManager).
2. Управление контекстными авто-профилями ПК (Gaming / Night / Work — AutoProfileManager).
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from custom_commands import ACTION_TYPES, CustomCommandManager, global_custom_commands
from profiles_service import (
    AutoProfileManager,
    default_profile_effect_kwargs,
    default_profile_restore_kwargs,
    global_profiles_mgr,
)
from ui_theme import SVG_CHECK

SVG_CROSS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg>"""


_INPUT_CSS = """
    QLineEdit, QComboBox, QSpinBox {
        background-color: #131422;
        border: 1px solid #262944;
        border-radius: 8px;
        padding: 2px 10px;
        color: #f1f5f9;
        font-size: 12px;
        font-weight: 600;
    }
    QLineEdit:hover, QComboBox:hover, QSpinBox:hover {
        border: 1px solid #6366f1;
    }
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
        border: 1.5px solid #8b5cf6;
        background-color: #17182c;
    }
"""

_BTN_PRIMARY_CSS = """
    QPushButton {
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #8b5cf6, stop:1 #7c3aed);
        border: 1px solid #a855f7;
        border-radius: 8px;
        color: #ffffff;
        font-size: 12px;
        font-weight: 700;
        padding: 6px 16px;
    }
    QPushButton:hover {
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #9333ea, stop:1 #8b5cf6);
        border: 1px solid #c084fc;
    }
"""

_BTN_SECONDARY_CSS = """
    QPushButton {
        background-color: #141625;
        border: 1px solid #2a2d4a;
        border-radius: 7px;
        color: #cbd5e1;
        font-size: 11px;
        font-weight: 600;
        padding: 5px 12px;
    }
    QPushButton:hover {
        background-color: #1e2238;
        border: 1px solid #6366f1;
        color: #ffffff;
    }
"""

_ACTION_LABELS = dict(ACTION_TYPES)


class AutomationHubView(QWidget):
    """Централизованный экран конструктора команд и контекстных авто-профилей."""

    back_to_chat_requested = Signal()
    toast_requested = Signal(str, str, str)
    run_command_requested = Signal(str)
    profile_state_changed = Signal(str)

    def __init__(
        self,
        custom_cmds_mgr: Optional[CustomCommandManager] = None,
        profiles_mgr: Optional[AutoProfileManager] = None,
        settings_mgr=None,
        scenario_mgr=None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.custom_cmds_mgr = custom_cmds_mgr or global_custom_commands
        self.profiles_mgr = profiles_mgr or global_profiles_mgr
        self.settings_mgr = settings_mgr
        self.scenario_mgr = scenario_mgr
        self._profile_widgets: dict[str, dict] = {}
        self._build_ui()
        self.refresh_view()

    def _build_card(self) -> QFrame:
        card = QFrame()
        card.setStyleSheet(
            """
            QFrame {
                background-color: #0f101a;
                border: 1px solid #1f2238;
                border-radius: 12px;
            }
            """
        )
        return card

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        top = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("⚡ Свои команды и контекстные профили")
        title.setStyleSheet("color: #ffffff; font-size: 19px; font-weight: 800; background: transparent;")
        subtitle = QLabel(
            "Конструктор голосовых макросов («Когда я скажу…») и автоматические режимы Игровой / Ночной / Рабочий"
        )
        subtitle.setStyleSheet("color: #94a3b8; font-size: 12px; background: transparent;")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        top.addLayout(title_box, 1)

        back_btn = QPushButton("← К чату")
        back_btn.setCursor(Qt.PointingHandCursor)
        back_btn.setFixedHeight(34)
        back_btn.setStyleSheet(_BTN_SECONDARY_CSS)
        back_btn.clicked.connect(self.back_to_chat_requested.emit)
        top.addWidget(back_btn)
        root.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        container = QWidget()
        container.setStyleSheet("background: transparent;")
        body = QVBoxLayout(container)
        body.setContentsMargins(0, 0, 6, 8)
        body.setSpacing(16)

        # 1. Конструктор пользовательских команд
        cmd_card = self._build_card()
        cmd_lay = QVBoxLayout(cmd_card)
        cmd_lay.setContentsMargins(18, 16, 18, 16)
        cmd_lay.setSpacing(12)

        cmd_hdr = QLabel("1. Конструктор пользовательских голосовых и чат-команд")
        cmd_hdr.setStyleSheet("color: #ffffff; font-size: 14px; font-weight: 700; border: none; background: transparent;")
        cmd_lay.addWidget(cmd_hdr)

        form_row1 = QHBoxLayout()
        form_row1.setSpacing(10)
        self.cmd_name_edit = QLineEdit()
        self.cmd_name_edit.setPlaceholderText("Название (напр. Режим стрима)")
        self.cmd_name_edit.setStyleSheet(_INPUT_CSS)
        self.cmd_name_edit.setFixedHeight(36)
        form_row1.addWidget(self.cmd_name_edit, 1)

        self.cmd_triggers_edit = QLineEdit()
        self.cmd_triggers_edit.setPlaceholderText("Фразы через запятую (напр. режим стрима, го стрим)")
        self.cmd_triggers_edit.setStyleSheet(_INPUT_CSS)
        self.cmd_triggers_edit.setFixedHeight(36)
        form_row1.addWidget(self.cmd_triggers_edit, 2)
        cmd_lay.addLayout(form_row1)

        form_row2 = QHBoxLayout()
        form_row2.setSpacing(10)

        self.cmd_action_combo = QComboBox()
        self.cmd_action_combo.setStyleSheet(_INPUT_CSS)
        self.cmd_action_combo.setFixedHeight(36)
        for key, label in ACTION_TYPES:
            self.cmd_action_combo.addItem(label, key)
        form_row2.addWidget(self.cmd_action_combo, 1)

        self.cmd_value_edit = QLineEdit()
        self.cmd_value_edit.setPlaceholderText("Цель / параметр (URL, программа, сценарий, трек или текст ответа)")
        self.cmd_value_edit.setStyleSheet(_INPUT_CSS)
        self.cmd_value_edit.setFixedHeight(36)
        form_row2.addWidget(self.cmd_value_edit, 2)

        self.cmd_mode_combo = QComboBox()
        self.cmd_mode_combo.setStyleSheet(_INPUT_CSS)
        self.cmd_mode_combo.setFixedHeight(36)
        self.cmd_mode_combo.addItem("Содержит фразу", "contains")
        self.cmd_mode_combo.addItem("Точное совпадение", "exact")
        self.cmd_mode_combo.addItem("Начинается с", "starts_with")
        form_row2.addWidget(self.cmd_mode_combo)

        self.cmd_add_btn = QPushButton("➕ Добавить")
        self.cmd_add_btn.setCursor(Qt.PointingHandCursor)
        self.cmd_add_btn.setFixedHeight(36)
        self.cmd_add_btn.setStyleSheet(_BTN_PRIMARY_CSS)
        self.cmd_add_btn.clicked.connect(self._on_add_custom_command)
        form_row2.addWidget(self.cmd_add_btn)
        cmd_lay.addLayout(form_row2)

        self.cmd_list_layout = QVBoxLayout()
        self.cmd_list_layout.setSpacing(8)
        cmd_lay.addLayout(self.cmd_list_layout)
        body.addWidget(cmd_card)

        # 2. Контекстные авто-режимы ПК
        prof_card = self._build_card()
        prof_lay = QVBoxLayout(prof_card)
        prof_lay.setContentsMargins(18, 16, 18, 16)
        prof_lay.setSpacing(12)

        prof_top = QHBoxLayout()
        prof_title_col = QVBoxLayout()
        prof_title_col.setSpacing(3)
        prof_hdr = QLabel("2. Авто-режимы ПК (гибкие профили)")
        prof_hdr.setStyleSheet("color: #ffffff; font-size: 14px; font-weight: 700; border: none; background: transparent;")
        prof_hint_lbl = QLabel(
            "Реально меняют поведение ПК под задачу: переключают схему питания Windows, повышают приоритет игры, "
            "очищают ОЗУ, включают/выключают откат клипов, закрывают лишний фон, запускают нужные программы, управляют звуком и сценариями."
        )
        prof_hint_lbl.setWordWrap(True)
        prof_hint_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; border: none; background: transparent;")
        prof_title_col.addWidget(prof_hdr)
        prof_title_col.addWidget(prof_hint_lbl)
        prof_top.addLayout(prof_title_col, 1)

        self.active_profile_lbl = QLabel("Активный профиль: нет")
        self.active_profile_lbl.setStyleSheet(
            "color: #38bdf8; font-size: 12px; font-weight: 700; border: none; background: transparent;"
        )
        prof_top.addWidget(self.active_profile_lbl)

        self.add_prof_btn = QPushButton("➕ Новый профиль")
        self.add_prof_btn.setCursor(Qt.PointingHandCursor)
        self.add_prof_btn.setStyleSheet(_BTN_PRIMARY_CSS)
        self.add_prof_btn.clicked.connect(self._on_add_profile)
        prof_top.addWidget(self.add_prof_btn)

        self.reset_prof_btn = QPushButton("↺ Шаблоны")
        self.reset_prof_btn.setToolTip("Восстановить стандартные пресеты (Игровой, Ночной, Рабочий) со всеми новыми настройками")
        self.reset_prof_btn.setCursor(Qt.PointingHandCursor)
        self.reset_prof_btn.setStyleSheet(_BTN_SECONDARY_CSS)
        self.reset_prof_btn.clicked.connect(self._on_reset_profiles)
        prof_top.addWidget(self.reset_prof_btn)

        self.deactivate_prof_btn = QPushButton("↺ Обычный режим")
        self.deactivate_prof_btn.setCursor(Qt.PointingHandCursor)
        self.deactivate_prof_btn.setStyleSheet(_BTN_SECONDARY_CSS)
        self.deactivate_prof_btn.clicked.connect(self._on_deactivate_profile)
        prof_top.addWidget(self.deactivate_prof_btn)
        prof_lay.addLayout(prof_top)

        self.profiles_list_layout = QVBoxLayout()
        self.profiles_list_layout.setSpacing(10)
        prof_lay.addLayout(self.profiles_list_layout)

        body.addWidget(prof_card)
        body.addStretch()

        scroll.setWidget(container)
        root.addWidget(scroll, 1)

    def _clear_layout(self, lay: QVBoxLayout) -> None:
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def refresh_view(self) -> None:
        """Перерисовывает список пользовательских команд и карточки профилей."""
        self.custom_cmds_mgr.reload()
        self.profiles_mgr.reload()

        self._clear_layout(self.cmd_list_layout)
        commands = list(self.custom_cmds_mgr.commands)
        if not commands:
            empty = QLabel("Пользовательских команд пока нет — добавьте первую выше.")
            empty.setStyleSheet("color: #64748b; font-size: 12px; padding: 6px 2px; border: none; background: transparent;")
            self.cmd_list_layout.addWidget(empty)
        else:
            for cmd in commands:
                row_frame = QFrame()
                row_frame.setStyleSheet(
                    "QFrame { background-color: #131524; border: 1px solid #22263f; border-radius: 8px; }"
                )
                rl = QHBoxLayout(row_frame)
                rl.setContentsMargins(12, 8, 12, 8)
                rl.setSpacing(10)

                chk = QCheckBox(cmd.name)
                chk.setChecked(cmd.enabled)
                chk.setStyleSheet("color: #f1f5f9; font-weight: 700; font-size: 12px; border: none;")
                chk.stateChanged.connect(
                    lambda state, cid=cmd.id: self._on_toggle_custom_command(cid, bool(state))
                )
                rl.addWidget(chk)

                triggers_str = ", ".join(cmd.triggers)
                act_lbl = _ACTION_LABELS.get(cmd.action_type, cmd.action_type)
                target_preview = cmd.target or cmd.value
                info = QLabel(f"Фразы: «{triggers_str}»  •  {act_lbl}: {target_preview}")
                info.setStyleSheet("color: #94a3b8; font-size: 11px; border: none; background: transparent;")
                info.setWordWrap(True)
                rl.addWidget(info, 1)

                test_btn = QPushButton("▶ Тест")
                test_btn.setCursor(Qt.PointingHandCursor)
                test_btn.setStyleSheet(_BTN_SECONDARY_CSS)
                first_trig = cmd.triggers[0] if cmd.triggers else cmd.name
                test_btn.clicked.connect(lambda _c=False, trig=first_trig: self.run_command_requested.emit(trig))
                rl.addWidget(test_btn)

                del_btn = QPushButton("🗑️")
                del_btn.setCursor(Qt.PointingHandCursor)
                del_btn.setStyleSheet(_BTN_SECONDARY_CSS)
                del_btn.clicked.connect(lambda _c=False, cid=cmd.id: self._on_delete_custom_command(cid))
                rl.addWidget(del_btn)

                self.cmd_list_layout.addWidget(row_frame)

        self._clear_layout(self.profiles_list_layout)
        self._profile_widgets.clear()
        active_id = self.profiles_mgr.active_profile_id
        if active_id:
            p_act = self.profiles_mgr.get_profile(active_id)
            self.active_profile_lbl.setText(f"Активный профиль: {p_act.name if p_act else active_id}")
        else:
            self.active_profile_lbl.setText("Активный профиль: нет (обычный режим)")

        scenario_names: list[str] = []
        if self.scenario_mgr is not None:
            try:
                scenario_names = [
                    str(getattr(sc, "name", "") or "").strip()
                    for sc in getattr(self.scenario_mgr, "scenarios", [])
                    if str(getattr(sc, "name", "") or "").strip()
                ]
            except Exception:
                scenario_names = []

        can_delete = len(self.profiles_mgr.profiles) > 1
        for prof in self.profiles_mgr.profiles:
            pf = QFrame()
            is_active = prof.id == active_id
            border_col = "#8b5cf6" if is_active else "#22263f"
            pf.setStyleSheet(
                f"QFrame {{ background-color: #131524; border: 1px solid {border_col}; border-radius: 10px; }}"
            )
            pl = QVBoxLayout(pf)
            pl.setContentsMargins(14, 12, 14, 12)
            pl.setSpacing(8)

            hdr_row = QHBoxLayout()
            hdr_row.setSpacing(8)
            auto_chk = QCheckBox("Авто-включение")
            auto_chk.setChecked(prof.enabled)
            auto_chk.setToolTip("Если включено, Ноира сама активирует этот режим при совпадении условий")
            auto_chk.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 700; border: none;")
            hdr_row.addWidget(auto_chk)

            name_edit = QLineEdit(prof.name)
            name_edit.setPlaceholderText("Название режима")
            name_edit.setStyleSheet(_INPUT_CSS)
            name_edit.setFixedHeight(32)
            name_edit.setMinimumWidth(180)
            hdr_row.addWidget(name_edit, 1)

            if is_active:
                badge = QLabel("● АКТИВЕН")
                badge.setStyleSheet("color: #34d399; font-size: 11px; font-weight: 800; border: none;")
                hdr_row.addWidget(badge)

            act_btn = QPushButton("⚡ Включить сейчас")
            act_btn.setCursor(Qt.PointingHandCursor)
            act_btn.setStyleSheet(_BTN_SECONDARY_CSS)
            act_btn.clicked.connect(lambda _c=False, pid=prof.id: self._on_activate_profile(pid))
            hdr_row.addWidget(act_btn)

            if can_delete:
                del_prof_btn = QPushButton("🗑️")
                del_prof_btn.setToolTip("Удалить профиль")
                del_prof_btn.setCursor(Qt.PointingHandCursor)
                del_prof_btn.setStyleSheet(_BTN_SECONDARY_CSS)
                del_prof_btn.clicked.connect(lambda _c=False, pid=prof.id: self._on_delete_profile(pid))
                hdr_row.addWidget(del_prof_btn)
            pl.addLayout(hdr_row)

            # Строка условий запуска (процессы, выбор из открытых окон, время, логика)
            tr_row = QHBoxLayout()
            tr_row.setSpacing(8)
            proc_edit = QLineEdit(", ".join(prof.trigger_processes))
            proc_edit.setPlaceholderText("Программы/игры через запятую (напр. dota2.exe, cs2.exe)")
            proc_edit.setStyleSheet(_INPUT_CSS)
            proc_edit.setFixedHeight(32)
            tr_row.addWidget(proc_edit, 2)

            pick_proc_btn = QPushButton("📋 Из запущенных")
            pick_proc_btn.setToolTip("Выбрать работающую сейчас игру или программу и добавить в триггеры")
            pick_proc_btn.setCursor(Qt.PointingHandCursor)
            pick_proc_btn.setStyleSheet(_BTN_SECONDARY_CSS)
            pick_proc_btn.setFixedHeight(32)
            pick_proc_btn.clicked.connect(lambda _c=False, pe=proc_edit, btn=pick_proc_btn: self._pick_running_process(pe, btn))
            tr_row.addWidget(pick_proc_btn)

            time_edit = QLineEdit(prof.trigger_time_range)
            time_edit.setPlaceholderText("Время ЧЧ:ММ-ЧЧ:ММ")
            time_edit.setStyleSheet(_INPUT_CSS)
            time_edit.setFixedHeight(32)
            time_edit.setFixedWidth(138)
            tr_row.addWidget(time_edit)

            match_combo = QComboBox()
            match_combo.setStyleSheet(_INPUT_CSS)
            match_combo.setFixedHeight(32)
            match_combo.addItem("Процесс ИЛИ время", "any")
            match_combo.addItem("Процесс И время", "all")
            m_idx = match_combo.findData(getattr(prof, "match_mode", "any"))
            match_combo.setCurrentIndex(m_idx if m_idx >= 0 else 0)
            tr_row.addWidget(match_combo)
            pl.addLayout(tr_row)

            # Строка 2: Оптимизация системы, игры и отката
            opt_row = QHBoxLayout()
            opt_row.setSpacing(8)

            power_combo = QComboBox()
            power_combo.setStyleSheet(_INPUT_CSS)
            power_combo.setFixedHeight(32)
            power_combo.addItem("Питание: не менять", "keep")
            power_combo.addItem("Питание: ⚡ Макс. производительность", "high")
            power_combo.addItem("Питание: ⚖️ Сбалансированное", "balanced")
            power_combo.addItem("Питание: 🌙 Экономия энергии", "saver")
            p_idx = power_combo.findData(getattr(prof, "power_plan", "keep"))
            power_combo.setCurrentIndex(p_idx if p_idx >= 0 else 0)
            opt_row.addWidget(power_combo)

            clips_combo = QComboBox()
            clips_combo.setStyleSheet(_INPUT_CSS)
            clips_combo.setFixedHeight(32)
            clips_combo.addItem("Откат клипов: не менять", "keep")
            clips_combo.addItem("Откат клипов: 🎬 Включить", "on")
            clips_combo.addItem("Откат клипов: ⏹ Выключить", "off")
            c_idx = clips_combo.findData(getattr(prof, "clips_buffer_mode", "keep"))
            clips_combo.setCurrentIndex(c_idx if c_idx >= 0 else 0)
            opt_row.addWidget(clips_combo)

            ram_chk = QCheckBox("Очистить ОЗУ")
            ram_chk.setChecked(bool(getattr(prof, "clean_ram_on_enter", False)))
            ram_chk.setToolTip("Освобождает неиспользуемую память перед запуском режима")
            ram_chk.setStyleSheet("color: #cbd5e1; font-size: 11px; border: none;")
            opt_row.addWidget(ram_chk)

            prio_chk = QCheckBox("Приоритет игры (High)")
            prio_chk.setChecked(bool(getattr(prof, "boost_trigger_priority", False)))
            prio_chk.setToolTip("Повышает приоритет CPU для запущенных программ-триггеров")
            prio_chk.setStyleSheet("color: #cbd5e1; font-size: 11px; border: none;")
            opt_row.addWidget(prio_chk)

            mute_chk = QCheckBox("Заглушить браузеры")
            mute_chk.setChecked(bool(prof.mute_browsers))
            mute_chk.setStyleSheet("color: #cbd5e1; font-size: 11px; border: none;")
            opt_row.addWidget(mute_chk)
            opt_row.addStretch()
            pl.addLayout(opt_row)

            # Строка 3: Звук, озвучка Ноиры и сценарий
            act_row = QHBoxLayout()
            act_row.setSpacing(8)

            vol_chk = QCheckBox("Громкость ПК:")
            vol_chk.setChecked(prof.master_volume is not None)
            vol_chk.setStyleSheet("color: #cbd5e1; font-size: 11px; border: none;")
            act_row.addWidget(vol_chk)

            vol_spin = QSpinBox()
            vol_spin.setRange(0, 100)
            vol_spin.setSuffix("%")
            vol_spin.setValue(int(prof.master_volume) if prof.master_volume is not None else 35)
            vol_spin.setEnabled(prof.master_volume is not None)
            vol_spin.setStyleSheet(_INPUT_CSS)
            vol_spin.setFixedHeight(32)
            vol_spin.setFixedWidth(78)
            vol_chk.toggled.connect(vol_spin.setEnabled)
            act_row.addWidget(vol_spin)

            tts_combo = QComboBox()
            tts_combo.setStyleSheet(_INPUT_CSS)
            tts_combo.setFixedHeight(32)
            tts_combo.addItem("Озвучка Ноиры: не менять", "keep")
            tts_combo.addItem("Озвучка Ноиры: включить", "on")
            tts_combo.addItem("Озвучка Ноиры: выключить", "off")
            tts_key = "keep" if prof.tts_enabled is None else ("on" if prof.tts_enabled else "off")
            tts_combo.setCurrentIndex(max(0, tts_combo.findData(tts_key)))
            act_row.addWidget(tts_combo)

            scen_combo = QComboBox()
            scen_combo.setStyleSheet(_INPUT_CSS)
            scen_combo.setFixedHeight(32)
            scen_combo.addItem("Без сценария", "")
            for sname in scenario_names:
                scen_combo.addItem(f"Сценарий: {sname}", sname)
            if prof.scenario_name and scen_combo.findData(prof.scenario_name) < 0:
                scen_combo.addItem(f"Сценарий: {prof.scenario_name}", prof.scenario_name)
            s_idx = scen_combo.findData(prof.scenario_name or "")
            scen_combo.setCurrentIndex(s_idx if s_idx >= 0 else 0)
            act_row.addWidget(scen_combo, 1)
            pl.addLayout(act_row)

            # Строка 4: Закрытие лишнего фона, автозапуск нужных программ и сохранение
            app_row = QHBoxLayout()
            app_row.setSpacing(8)

            kill_edit = QLineEdit(", ".join(getattr(prof, "kill_processes", []) or []))
            kill_edit.setPlaceholderText("Закрыть при входе (напр. qbittorrent.exe, epicgameslauncher.exe)")
            kill_edit.setStyleSheet(_INPUT_CSS)
            kill_edit.setFixedHeight(32)
            app_row.addWidget(kill_edit, 1)

            pick_kill_btn = QPushButton("📋")
            pick_kill_btn.setToolTip("Выбрать фоновый процесс для автозакрытия")
            pick_kill_btn.setCursor(Qt.PointingHandCursor)
            pick_kill_btn.setStyleSheet(_BTN_SECONDARY_CSS)
            pick_kill_btn.setFixedHeight(32)
            pick_kill_btn.clicked.connect(lambda _c=False, ke=kill_edit, btn=pick_kill_btn: self._pick_running_process(ke, btn))
            app_row.addWidget(pick_kill_btn)

            launch_edit = QLineEdit(", ".join(getattr(prof, "launch_apps", []) or []))
            launch_edit.setPlaceholderText("Запустить при входе (.exe, путь или https://...)")
            launch_edit.setStyleSheet(_INPUT_CSS)
            launch_edit.setFixedHeight(32)
            app_row.addWidget(launch_edit, 1)

            save_prof_btn = QPushButton("💾 Сохранить")
            save_prof_btn.setCursor(Qt.PointingHandCursor)
            save_prof_btn.setStyleSheet(_BTN_PRIMARY_CSS)
            save_prof_btn.setFixedHeight(32)
            save_prof_btn.clicked.connect(lambda _c=False, pid=prof.id: self._on_save_profile(pid))
            app_row.addWidget(save_prof_btn)
            pl.addLayout(app_row)

            self._profile_widgets[prof.id] = {
                "enabled": auto_chk,
                "name": name_edit,
                "processes": proc_edit,
                "time_range": time_edit,
                "match_mode": match_combo,
                "power_plan": power_combo,
                "clips_buffer": clips_combo,
                "clean_ram": ram_chk,
                "boost_prio": prio_chk,
                "tts_mode": tts_combo,
                "vol_enabled": vol_chk,
                "vol_value": vol_spin,
                "mute_browsers": mute_chk,
                "scenario": scen_combo,
                "kill_processes": kill_edit,
                "launch_apps": launch_edit,
            }
            self.profiles_list_layout.addWidget(pf)

    def _on_add_custom_command(self) -> None:
        name = self.cmd_name_edit.text().strip()
        triggers_raw = self.cmd_triggers_edit.text().strip()
        action_type = str(self.cmd_action_combo.currentData() or "text_reply")
        target_val = self.cmd_value_edit.text().strip()
        match_mode = str(self.cmd_mode_combo.currentData() or "contains")
        triggers = [t.strip() for t in triggers_raw.split(",") if t.strip()]

        if not name or not triggers or (not target_val and action_type != "save_clip"):
            self.toast_requested.emit("Заполните поля", "Укажите название, хотя бы одну фразу и параметр действия.", SVG_CROSS)
            return

        self.custom_cmds_mgr.add_command(
            name=name,
            triggers=triggers,
            action_type=action_type,
            target=target_val or "30",
            value=target_val,
            match_mode=match_mode,
        )
        self.cmd_name_edit.clear()
        self.cmd_triggers_edit.clear()
        self.cmd_value_edit.clear()
        self.refresh_view()
        self.toast_requested.emit("Команда добавлена", f"Макрос «{name}» сохранён.", SVG_CHECK)

    def _on_toggle_custom_command(self, cmd_id: str, enabled: bool) -> None:
        self.custom_cmds_mgr.toggle_command(cmd_id, enabled)

    def _on_delete_custom_command(self, cmd_id: str) -> None:
        if self.custom_cmds_mgr.delete_command(cmd_id):
            self.refresh_view()
            self.toast_requested.emit("Команда удалена", "Пользовательский макрос удалён.", SVG_CHECK)

    def _pick_running_process(self, proc_edit: QLineEdit, anchor_btn: QPushButton) -> None:
        names: list[str] = []
        try:
            import psutil

            skip = {
                "svchost.exe", "conhost.exe", "csrss.exe", "smss.exe", "wininit.exe",
                "services.exe", "lsass.exe", "dwm.exe", "fontdrvhost.exe", "taskhostw.exe",
                "runtimebroker.exe", "searchindexer.exe", "spoolsv.exe", "system", "registry",
            }
            seen: set[str] = set()
            for pr in psutil.process_iter(["name"]):
                nm = str((pr.info or {}).get("name") or "").strip()
                low = nm.lower()
                if nm and low.endswith(".exe") and low not in skip and low not in seen:
                    seen.add(low)
                    names.append(nm)
            names.sort(key=lambda s: s.lower())
        except Exception:
            names = []

        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background-color: #131524; color: #f1f5f9; border: 1px solid #2b2f4c; padding: 4px; }"
            "QMenu::item:selected { background-color: #7c3aed; color: #ffffff; }"
        )
        if not names:
            empty_act = menu.addAction("Активные процессы не обнаружены")
            empty_act.setEnabled(False)
        else:
            for nm in names[:35]:
                act = menu.addAction(nm)
                act.triggered.connect(lambda _c=False, p_name=nm, edit=proc_edit: self._append_process_name(edit, p_name))
        menu.exec(anchor_btn.mapToGlobal(anchor_btn.rect().bottomLeft()))

    @staticmethod
    def _append_process_name(proc_edit: QLineEdit, proc_name: str) -> None:
        cur = [p.strip() for p in proc_edit.text().split(",") if p.strip()]
        if proc_name.lower() not in {x.lower() for x in cur}:
            cur.append(proc_name)
        proc_edit.setText(", ".join(cur))

    def _on_add_profile(self) -> None:
        num = len(self.profiles_mgr.profiles) + 1
        prof = self.profiles_mgr.add_profile(name=f"Мой режим #{num}", enabled=True)
        self.refresh_view()
        self.toast_requested.emit(
            "Профиль создан",
            f"Добавлен профиль «{prof.name}». Настройте условия и действия, затем нажмите «Сохранить».",
            SVG_CHECK,
        )

    def _on_delete_profile(self, profile_id: str) -> None:
        prof = self.profiles_mgr.get_profile(profile_id)
        name = prof.name if prof else profile_id
        if self.profiles_mgr.delete_profile(profile_id):
            self.refresh_view()
            self.profile_state_changed.emit("")
            self.toast_requested.emit("Профиль удалён", f"Профиль «{name}» удалён.", SVG_CHECK)

    def _on_reset_profiles(self) -> None:
        self.profiles_mgr.reset_defaults()
        self.refresh_view()
        self.profile_state_changed.emit("")
        self.toast_requested.emit(
            "Шаблоны обновлены",
            "Восстановлены Игровой, Ночной и Рабочий режимы со всеми системными функциями.",
            SVG_CHECK,
        )

    def _on_save_profile(self, profile_id: str) -> None:
        widgets = self._profile_widgets.get(profile_id)
        if not widgets:
            return
        name = widgets["name"].text().strip() or "Профиль"
        procs = [p.strip() for p in widgets["processes"].text().split(",") if p.strip()]
        kill_procs = [p.strip() for p in widgets["kill_processes"].text().split(",") if p.strip()]
        launch_apps = [p.strip() for p in widgets["launch_apps"].text().split(",") if p.strip()]
        time_rng = widgets["time_range"].text().strip()
        enabled = bool(widgets["enabled"].isChecked())
        match_mode = str(widgets["match_mode"].currentData() or "any")
        power_plan = str(widgets["power_plan"].currentData() or "keep")
        clips_mode = str(widgets["clips_buffer"].currentData() or "keep")
        tts_key = str(widgets["tts_mode"].currentData() or "keep")
        tts_val = None if tts_key == "keep" else (tts_key == "on")
        master_vol = int(widgets["vol_value"].value()) if widgets["vol_enabled"].isChecked() else None
        scen_name = str(widgets["scenario"].currentData() or "").strip()

        self.profiles_mgr.update_profile_triggers(
            profile_id,
            name=name,
            enabled=enabled,
            trigger_processes=procs,
            trigger_time_range=time_rng,
            match_mode=match_mode,
            mute_browsers=bool(widgets["mute_browsers"].isChecked()),
            tts_enabled=tts_val,
            master_volume=master_vol,
            scenario_name=scen_name,
            power_plan=power_plan,
            clips_buffer_mode=clips_mode,
            clean_ram_on_enter=bool(widgets["clean_ram"].isChecked()),
            boost_trigger_priority=bool(widgets["boost_prio"].isChecked()),
            kill_processes=kill_procs,
            launch_apps=launch_apps,
        )
        self.refresh_view()
        self.toast_requested.emit("Профиль обновлён", f"Настройки профиля «{name}» сохранены.", SVG_CHECK)

    def _on_activate_profile(self, profile_id: str) -> None:
        run_scen_fn = None
        if self.scenario_mgr is not None:
            def _run_sc(sname: str):
                sc = self.scenario_mgr.find_scenario(sname)
                if sc is not None:
                    self.scenario_mgr.execute_scenario(sc)
            run_scen_fn = _run_sc
        ok, msg = self.profiles_mgr.activate_manual(
            profile_id,
            settings_mgr=self.settings_mgr,
            run_scenario_fn=run_scen_fn,
            **default_profile_effect_kwargs(),
        )
        self.refresh_view()
        if ok:
            self.profile_state_changed.emit(profile_id)
            self.toast_requested.emit("Профиль включён", msg, SVG_CHECK)
        else:
            self.toast_requested.emit("Ошибка профиля", msg, SVG_CROSS)

    def _on_deactivate_profile(self) -> None:
        ok, msg = self.profiles_mgr.deactivate_current(
            settings_mgr=self.settings_mgr,
            **default_profile_restore_kwargs(),
        )
        self.refresh_view()
        self.profile_state_changed.emit("")
        self.toast_requested.emit("Профиль сброшен", msg, SVG_CHECK if ok else SVG_CROSS)
