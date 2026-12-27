"""Секция Discord-бота (плеер, громкость, доверенные пользователи, логи) для IntegrationsMainView."""

import os
import time
from pathlib import Path
import webbrowser

from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QFrame,
    QLineEdit,
    QApplication,
)
from PySide6.QtCore import Qt, QSize, QTimer

from telegram_bot_dialog import HoverPasswordBadge
from discord_service import global_discord_service
from ui_theme import (
    create_svg_icon,
    svg_to_pixmap,
    SVG_EYE,
    SVG_EYE_OFF,
    SVG_HELP,
    SVG_REFRESH,
    SVG_TRASH,
    SVG_SEARCH,
    SVG_FOLDER_OPEN,
    SVG_PLAY,
    SVG_PAUSE,
    SVG_SKIP_FORWARD,
    SVG_X,
    SVG_USER,
    SVG_BOLT,
    SVG_LIST,
    SVG_SHIELD,
    SVG_MIC,
    SVG_PLUS,
)
from ui_theme import ToggleSwitch

from .common import (
    JumpSlider,
    SVG_BOLT,
    SVG_CHECK,
    SVG_DISCORD,
    SVG_EYE,
    SVG_EYE_OFF,
    SVG_FOLDER_OPEN,
    SVG_HELP,
    SVG_INFO,
    SVG_LIST,
    SVG_MIC,
    SVG_PAUSE,
    SVG_PLAY,
    SVG_PLUS,
    SVG_REFRESH,
    SVG_SEARCH,
    SVG_SHIELD,
    SVG_SKIP_FORWARD,
    SVG_TRASH,
    SVG_USER,
    SVG_X,
    render_svg_pixmap,
)

from .dialogs import BotActivityLogViewerDialog, DiscordCommandsDialog, DiscordInstructionDialog


class DiscordSectionMixin:
    """Карточка Discord-бота, аудиоплеера, доверенных пользователей и журнала событий."""

    def _build_discord_card(self, cards_layout: QVBoxLayout) -> None:
        # =====================================================================
        # КАРТОЧКА 4: Discord (Progressive Disclosure [?])
        # =====================================================================
        self.card_discord = self._build_card_frame()
        card4_layout = QVBoxLayout(self.card_discord)
        card4_layout.setContentsMargins(18, 16, 18, 16)
        card4_layout.setSpacing(12)

        # Header 4
        h4 = QHBoxLayout()
        h4.setSpacing(10)
        icon4 = QLabel()
        icon4.setPixmap(render_svg_pixmap(SVG_DISCORD, "#8B5CF6", 20))
        icon4.setStyleSheet("background: transparent; border: none;")
        h4.addWidget(icon4)

        t4_box = QVBoxLayout()
        t4_box.setSpacing(2)
        lbl4_title = QLabel("4. Discord-бот (Музыка, Стрим экрана, Команды)")
        lbl4_title.setStyleSheet("color: #F4F4F5; font-size: 14px; font-weight: 700; background: transparent;")
        lbl4_sub = QLabel("Автономный бот для голосовых каналов (плеер), бесшумного захвата экрана и удаленного контроля ПК")
        lbl4_sub.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        t4_box.addWidget(lbl4_title)
        t4_box.addWidget(lbl4_sub)
        h4.addLayout(t4_box)
        h4.addStretch()

        self.discord_instruct_btn = QPushButton()
        self.discord_instruct_btn.setIcon(create_svg_icon(SVG_HELP, "#A1A1AA", "#F4F4F5", 14))
        self.discord_instruct_btn.setIconSize(QSize(14, 14))
        self.discord_instruct_btn.setFixedSize(28, 28)
        self.discord_instruct_btn.setCursor(Qt.PointingHandCursor)
        self.discord_instruct_btn.setToolTip("Пошаговая инструкция создания Discord-бота и Intents")
        self.discord_instruct_btn.setStyleSheet(self._help_btn_style())
        self.discord_instruct_btn.clicked.connect(self._on_discord_instruction_clicked)
        h4.addWidget(self.discord_instruct_btn)

        self.discord_badge = QLabel("ОСТАНОВЛЕН")
        self.discord_badge.setStyleSheet(self._badge_style("muted"))
        h4.addWidget(self.discord_badge)
        card4_layout.addLayout(h4)

        # Controls 4 (Inputs Row)
        row4 = QHBoxLayout()
        row4.setSpacing(12)

        token_vbox = QVBoxLayout()
        token_vbox.setSpacing(4)
        token_lbl = QLabel("Discord Bot Token (Секретный токен бота):")
        token_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600;")
        token_vbox.addWidget(token_lbl)

        token_input_row = QHBoxLayout()
        token_input_row.setSpacing(6)
        self.discord_token_input = QLineEdit()
        self.discord_token_input.setPlaceholderText("Вставьте Bot Token (MTE2... / NTk...)")
        self.discord_token_input.setEchoMode(QLineEdit.Password)
        self.discord_token_input.setFixedHeight(36)
        self.discord_token_input.setStyleSheet(self._input_style())
        token_input_row.addWidget(self.discord_token_input, 1)

        self.toggle_discord_token_btn = QPushButton()
        self.toggle_discord_token_btn.setFixedSize(36, 36)
        self.toggle_discord_token_btn.setCursor(Qt.PointingHandCursor)
        self.toggle_discord_token_btn.setIcon(create_svg_icon(SVG_EYE, "#A1A1AA", "#F4F4F5", 15))
        self.toggle_discord_token_btn.setIconSize(QSize(15, 15))
        self.toggle_discord_token_btn.setStyleSheet(self._eye_btn_style())
        self.toggle_discord_token_btn.clicked.connect(self._toggle_discord_token_visibility)
        token_input_row.addWidget(self.toggle_discord_token_btn)
        token_vbox.addLayout(token_input_row)
        row4.addLayout(token_vbox, 3)

        ch_vbox = QVBoxLayout()
        ch_vbox.setSpacing(4)
        ch_lbl = QLabel("ID канала (необязательно для фильтра):")
        ch_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600;")
        ch_vbox.addWidget(ch_lbl)

        self.discord_channel_input = QLineEdit()
        self.discord_channel_input.setPlaceholderText("Пусто = все каналы разрешены")
        self.discord_channel_input.setFixedHeight(36)
        self.discord_channel_input.setStyleSheet(self._input_style())
        ch_vbox.addWidget(self.discord_channel_input)
        row4.addLayout(ch_vbox, 2)

        prefix_vbox = QVBoxLayout()
        prefix_vbox.setSpacing(4)
        prefix_lbl = QLabel("Префикс:")
        prefix_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600;")
        prefix_vbox.addWidget(prefix_lbl)

        self.discord_prefix_input = QLineEdit()
        self.discord_prefix_input.setText("!")
        self.discord_prefix_input.setPlaceholderText("!")
        self.discord_prefix_input.setFixedHeight(36)
        self.discord_prefix_input.setFixedWidth(72)
        self.discord_prefix_input.setStyleSheet(self._input_style())
        prefix_vbox.addWidget(self.discord_prefix_input)
        row4.addLayout(prefix_vbox, 0)

        card4_layout.addLayout(row4)

        # Security & Master Password Row (Карточка 4)
        sec_frame4 = QFrame()
        sec_frame4.setStyleSheet("""
            QFrame {
                background-color: #08080A;
                border: 1px solid #18181D;
                border-radius: 8px;
            }
        """)
        sec_layout4 = QVBoxLayout(sec_frame4)
        sec_layout4.setContentsMargins(12, 10, 12, 10)
        sec_layout4.setSpacing(8)

        sec_top_row = QHBoxLayout()
        sec_top_row.setSpacing(10)

        pw_title4 = QLabel("Мастер-пароль подтверждения доступа:")
        pw_title4.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 600; border: none; background: transparent;")
        sec_top_row.addWidget(pw_title4)

        self.discord_pw_badge = HoverPasswordBadge(global_discord_service.get_master_password())
        sec_top_row.addWidget(self.discord_pw_badge)

        self.discord_auth_count_lbl = QLabel(f"Доверенных аккаунтов: {len(global_discord_service.get_authorized_users())}")
        self.discord_auth_count_lbl.setStyleSheet("color: #A78BFA; font-size: 11px; font-weight: 600; border: none; background: transparent;")
        sec_top_row.addWidget(self.discord_auth_count_lbl)

        sec_top_row.addStretch()

        self.discord_reset_auth_btn = QPushButton("Сбросить всё")
        self.discord_reset_auth_btn.setIcon(create_svg_icon(SVG_TRASH, "#EF4444", "#FFFFFF", 12))
        self.discord_reset_auth_btn.setIconSize(QSize(12, 12))
        self.discord_reset_auth_btn.setCursor(Qt.PointingHandCursor)
        self.discord_reset_auth_btn.setFixedHeight(28)
        self.discord_reset_auth_btn.setStyleSheet(self._danger_btn_style())
        self.discord_reset_auth_btn.setToolTip("Отозвать доступ у всех пользователей Discord")
        self.discord_reset_auth_btn.clicked.connect(self._on_reset_discord_auth_clicked)
        sec_top_row.addWidget(self.discord_reset_auth_btn)
        sec_layout4.addLayout(sec_top_row)

        add_user_row = QHBoxLayout()
        add_user_row.setSpacing(8)

        add_user_lbl = QLabel("Добавить пользователя:")
        add_user_lbl.setStyleSheet("color: #71717A; font-size: 11px; font-weight: 600; border: none; background: transparent;")
        add_user_row.addWidget(add_user_lbl)

        self.discord_add_auth_input = QLineEdit()
        self.discord_add_auth_input.setPlaceholderText("ID пользователя Discord (например: 123456789012345678)...")
        self.discord_add_auth_input.setFixedHeight(32)
        self.discord_add_auth_input.setStyleSheet(self._input_style())
        self.discord_add_auth_input.returnPressed.connect(self._on_add_discord_auth_clicked)
        add_user_row.addWidget(self.discord_add_auth_input, 1)

        self.discord_add_auth_btn = QPushButton("Добавить")
        self.discord_add_auth_btn.setIcon(create_svg_icon(SVG_PLUS, "#E4E4E7", "#FFFFFF", 12))
        self.discord_add_auth_btn.setIconSize(QSize(12, 12))
        self.discord_add_auth_btn.setCursor(Qt.PointingHandCursor)
        self.discord_add_auth_btn.setFixedHeight(32)
        self.discord_add_auth_btn.setStyleSheet(self._secondary_btn_style())
        self.discord_add_auth_btn.clicked.connect(self._on_add_discord_auth_clicked)
        add_user_row.addWidget(self.discord_add_auth_btn)
        sec_layout4.addLayout(add_user_row)

        self.discord_auth_list_container = QWidget()
        self.discord_auth_list_container.setStyleSheet("background: transparent; border: none;")
        self.discord_auth_list_layout = QVBoxLayout(self.discord_auth_list_container)
        self.discord_auth_list_layout.setContentsMargins(0, 4, 0, 0)
        self.discord_auth_list_layout.setSpacing(6)
        sec_layout4.addWidget(self.discord_auth_list_container)

        self._last_auth_users_hash = ""
        self._refresh_discord_auth_list()

        card4_layout.addWidget(sec_frame4)

        # Buttons row 4 (Max 1 Primary)
        btn_row4 = QHBoxLayout()
        btn_row4.setSpacing(8)

        self.discord_toggle_btn = QPushButton("Запустить бота")
        self.discord_toggle_btn.setIcon(create_svg_icon(SVG_PLAY, "#FFFFFF", "#FFFFFF", 14))
        self.discord_toggle_btn.setIconSize(QSize(14, 14))
        self.discord_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.discord_toggle_btn.setFixedHeight(32)
        self.discord_toggle_btn.setStyleSheet(self._primary_btn_style())
        self.discord_toggle_btn.clicked.connect(self._on_toggle_discord_bot_clicked)
        btn_row4.addWidget(self.discord_toggle_btn)

        self.verify_discord_btn = QPushButton("Проверить токен")
        self.verify_discord_btn.setIcon(create_svg_icon(SVG_SHIELD, "#E4E4E7", "#FFFFFF", 13))
        self.verify_discord_btn.setIconSize(QSize(13, 13))
        self.verify_discord_btn.setCursor(Qt.PointingHandCursor)
        self.verify_discord_btn.setFixedHeight(32)
        self.verify_discord_btn.setStyleSheet(self._secondary_btn_style())
        self.verify_discord_btn.clicked.connect(self._on_verify_discord_clicked)
        btn_row4.addWidget(self.verify_discord_btn)

        self.save_discord_btn = QPushButton("Сохранить Discord")
        self.save_discord_btn.setIcon(create_svg_icon(SVG_CHECK, "#E4E4E7", "#FFFFFF", 13))
        self.save_discord_btn.setIconSize(QSize(13, 13))
        self.save_discord_btn.setCursor(Qt.PointingHandCursor)
        self.save_discord_btn.setFixedHeight(32)
        self.save_discord_btn.setStyleSheet(self._secondary_btn_style())
        self.save_discord_btn.clicked.connect(self._on_save_discord_clicked)
        btn_row4.addWidget(self.save_discord_btn)

        self.discord_commands_btn = QPushButton("Команды бота (15+)")
        self.discord_commands_btn.setIcon(create_svg_icon(SVG_LIST, "#A1A1AA", "#F4F4F5", 13))
        self.discord_commands_btn.setIconSize(QSize(13, 13))
        self.discord_commands_btn.setCursor(Qt.PointingHandCursor)
        self.discord_commands_btn.setFixedHeight(32)
        self.discord_commands_btn.setStyleSheet(self._ghost_btn_style())
        self.discord_commands_btn.clicked.connect(self._on_discord_commands_clicked)
        btn_row4.addWidget(self.discord_commands_btn)

        btn_row4.addStretch()
        card4_layout.addLayout(btn_row4)

        # Discord Bridge & Live Player Hub
        self.discord_bridge_hub = QFrame()
        self.discord_bridge_hub.setStyleSheet("""
            QFrame {
                background-color: #08080A;
                border: 1px solid #18181D;
                border-radius: 10px;
            }
        """)
        hub_layout = QVBoxLayout(self.discord_bridge_hub)
        hub_layout.setContentsMargins(14, 12, 14, 12)
        hub_layout.setSpacing(10)

        hub_header = QHBoxLayout()
        hub_title = QLabel("Двухсторонний мост и музыкальный плеер (Discord Live Hub)")
        hub_title.setStyleSheet("color: #A78BFA; font-size: 12px; font-weight: 700; background: transparent; border: none;")
        hub_header.addWidget(hub_title)
        hub_header.addStretch()

        self.discord_voice_badge = QLabel("Голос: Не подключен")
        self.discord_voice_badge.setStyleSheet(self._badge_style("muted"))
        hub_header.addWidget(self.discord_voice_badge)

        self.discord_join_btn = QPushButton("Войти")
        self.discord_join_btn.setIcon(create_svg_icon(SVG_MIC, "#E4E4E7", "#FFFFFF", 12))
        self.discord_join_btn.setIconSize(QSize(12, 12))
        self.discord_join_btn.setFixedHeight(28)
        self.discord_join_btn.setCursor(Qt.PointingHandCursor)
        self.discord_join_btn.setStyleSheet(self._secondary_btn_style())
        self.discord_join_btn.clicked.connect(self._on_discord_join_clicked)
        hub_header.addWidget(self.discord_join_btn)

        self.discord_leave_btn = QPushButton("Выйти")
        self.discord_leave_btn.setFixedHeight(28)
        self.discord_leave_btn.setCursor(Qt.PointingHandCursor)
        self.discord_leave_btn.setStyleSheet(self._ghost_btn_style())
        self.discord_leave_btn.clicked.connect(self._on_discord_leave_clicked)
        hub_header.addWidget(self.discord_leave_btn)
        hub_layout.addLayout(hub_header)

        player_row = QHBoxLayout()
        player_row.setSpacing(8)

        self.discord_now_playing_lbl = QLabel("Ничего не воспроизводится")
        self.discord_now_playing_lbl.setStyleSheet("color: #A1A1AA; font-size: 12px; font-weight: 500; background: transparent; border: none;")
        player_row.addWidget(self.discord_now_playing_lbl, 1)

        self.discord_play_pause_btn = QPushButton("Пауза / Плей")
        self.discord_play_pause_btn.setIcon(create_svg_icon(SVG_PAUSE, "#E4E4E7", "#FFFFFF", 12))
        self.discord_play_pause_btn.setIconSize(QSize(12, 12))
        self.discord_play_pause_btn.setFixedHeight(30)
        self.discord_play_pause_btn.setCursor(Qt.PointingHandCursor)
        self.discord_play_pause_btn.setStyleSheet(self._secondary_btn_style())
        self.discord_play_pause_btn.clicked.connect(self._on_discord_play_pause_clicked)
        player_row.addWidget(self.discord_play_pause_btn)

        self.discord_skip_btn = QPushButton("Скип")
        self.discord_skip_btn.setIcon(create_svg_icon(SVG_SKIP_FORWARD, "#E4E4E7", "#FFFFFF", 12))
        self.discord_skip_btn.setIconSize(QSize(12, 12))
        self.discord_skip_btn.setFixedHeight(30)
        self.discord_skip_btn.setCursor(Qt.PointingHandCursor)
        self.discord_skip_btn.setStyleSheet(self._secondary_btn_style())
        self.discord_skip_btn.clicked.connect(self._on_discord_skip_clicked)
        player_row.addWidget(self.discord_skip_btn)

        self.discord_stop_btn = QPushButton("Стоп")
        self.discord_stop_btn.setFixedHeight(30)
        self.discord_stop_btn.setCursor(Qt.PointingHandCursor)
        self.discord_stop_btn.setStyleSheet(self._secondary_btn_style())
        self.discord_stop_btn.clicked.connect(self._on_discord_stop_clicked)
        player_row.addWidget(self.discord_stop_btn)

        self.discord_vol_lbl = QLabel("50%")
        self.discord_vol_lbl.setStyleSheet("color: #A1A1AA; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 11px; min-width: 40px; background: transparent; border: none;")
        player_row.addWidget(self.discord_vol_lbl)

        self._vol_debounce_timer = QTimer(self)
        self._vol_debounce_timer.setSingleShot(True)
        self._vol_debounce_timer.setInterval(150)
        self._vol_debounce_timer.timeout.connect(self._flush_discord_volume)

        self.discord_vol_slider = JumpSlider(Qt.Horizontal)
        self.discord_vol_slider.setRange(0, 100)
        self.discord_vol_slider.setValue(50)
        self.discord_vol_slider.setFixedWidth(110)
        self.discord_vol_slider.setCursor(Qt.PointingHandCursor)
        self.discord_vol_slider.valueChanged.connect(self._on_discord_volume_slider_changed)
        self.discord_vol_slider.sliderReleased.connect(self._on_discord_volume_slider_released)
        player_row.addWidget(self.discord_vol_slider)
        hub_layout.addLayout(player_row)

        quick_grid = QHBoxLayout()
        quick_grid.setSpacing(10)

        play_input_row = QHBoxLayout()
        play_input_row.setSpacing(6)
        self.discord_play_input = QLineEdit()
        self.discord_play_input.setPlaceholderText("Включить трек или YouTube-ссылку в войс...")
        self.discord_play_input.setFixedHeight(32)
        self.discord_play_input.setStyleSheet(self._input_style())
        self.discord_play_input.returnPressed.connect(self._on_discord_play_input_submit)
        play_input_row.addWidget(self.discord_play_input, 1)

        self.discord_play_submit_btn = QPushButton("Включить")
        self.discord_play_submit_btn.setIcon(create_svg_icon(SVG_PLAY, "#E4E4E7", "#FFFFFF", 12))
        self.discord_play_submit_btn.setIconSize(QSize(12, 12))
        self.discord_play_submit_btn.setFixedHeight(32)
        self.discord_play_submit_btn.setCursor(Qt.PointingHandCursor)
        self.discord_play_submit_btn.setStyleSheet(self._secondary_btn_style())
        self.discord_play_submit_btn.clicked.connect(self._on_discord_play_input_submit)
        play_input_row.addWidget(self.discord_play_submit_btn)
        quick_grid.addLayout(play_input_row, 1)

        msg_input_row = QHBoxLayout()
        msg_input_row.setSpacing(6)
        self.discord_msg_input = QLineEdit()
        self.discord_msg_input.setPlaceholderText("Отправить сообщение на сервер...")
        self.discord_msg_input.setFixedHeight(32)
        self.discord_msg_input.setStyleSheet(self._input_style())
        self.discord_msg_input.returnPressed.connect(self._on_discord_msg_input_submit)
        msg_input_row.addWidget(self.discord_msg_input, 1)

        self.discord_msg_submit_btn = QPushButton("Отправить")
        self.discord_msg_submit_btn.setFixedHeight(32)
        self.discord_msg_submit_btn.setCursor(Qt.PointingHandCursor)
        self.discord_msg_submit_btn.setStyleSheet(self._secondary_btn_style())
        self.discord_msg_submit_btn.clicked.connect(self._on_discord_msg_input_submit)
        msg_input_row.addWidget(self.discord_msg_submit_btn)
        quick_grid.addLayout(msg_input_row, 1)

        hub_layout.addLayout(quick_grid)

        cmd_box = QVBoxLayout()
        cmd_box.setSpacing(6)

        cmd_input_row = QHBoxLayout()
        cmd_input_row.setSpacing(8)

        self.discord_cmd_input = QLineEdit()
        self.discord_cmd_input.setPlaceholderText("Введите команду бота (!say Привет, !play песня, !volume 80, !status, !join, !leave)...")
        self.discord_cmd_input.setFixedHeight(32)
        self.discord_cmd_input.setStyleSheet(self._input_style())
        self.discord_cmd_input.returnPressed.connect(self._on_discord_cmd_submit)
        cmd_input_row.addWidget(self.discord_cmd_input, 1)

        self.discord_cmd_submit_btn = QPushButton("Выполнить")
        self.discord_cmd_submit_btn.setIcon(create_svg_icon(SVG_BOLT, "#A78BFA", "#FFFFFF", 13))
        self.discord_cmd_submit_btn.setIconSize(QSize(13, 13))
        self.discord_cmd_submit_btn.setFixedHeight(32)
        self.discord_cmd_submit_btn.setCursor(Qt.PointingHandCursor)
        self.discord_cmd_submit_btn.setStyleSheet(self._purple_btn_style())
        self.discord_cmd_submit_btn.clicked.connect(self._on_discord_cmd_submit)
        cmd_input_row.addWidget(self.discord_cmd_submit_btn)
        cmd_box.addLayout(cmd_input_row)

        chips_row = QHBoxLayout()
        chips_row.setSpacing(6)
        chips = [
            ("!say Привет", "!say Привет! Я NoiraLimai."),
            ("!status", "!status"),
            ("!play Lofi", "!play Lofi hip hop"),
            ("!pause", "!pause"),
            ("!volume 80", "!volume 80"),
            ("!join", "!join"),
            ("!leave", "!leave"),
        ]
        for chip_lbl, chip_val in chips:
            chip_btn = QPushButton(chip_lbl)
            chip_btn.setFixedHeight(22)
            chip_btn.setCursor(Qt.PointingHandCursor)
            chip_btn.setStyleSheet("""
                QPushButton {
                    background-color: rgba(139, 92, 246, 0.12);
                    border: 1px solid rgba(139, 92, 246, 0.25);
                    border-radius: 5px;
                    color: #A78BFA;
                    font-family: 'JetBrains Mono', 'Consolas', monospace;
                    font-size: 11px;
                    font-weight: 600;
                    padding: 0 8px;
                }
                QPushButton:hover {
                    background-color: rgba(139, 92, 246, 0.24);
                    border: 1px solid #8B5CF6;
                    color: #FFFFFF;
                }
            """)
            chip_btn.clicked.connect(lambda ch, v=chip_val: self._on_quick_cmd_chip_clicked(v))
            chips_row.addWidget(chip_btn)
        chips_row.addStretch()
        cmd_box.addLayout(chips_row)
        hub_layout.addLayout(cmd_box)

        card4_layout.addWidget(self.discord_bridge_hub)

        # Checkboxes 4
        chk_layout4 = QVBoxLayout()
        chk_layout4.setSpacing(6)

        self.discord_chk = ToggleSwitch("Включить интеграцию с Discord (музыкальный плеер, стрим экрана, команды управления)")
        self.discord_chk.setStyleSheet(self._checkbox_style())
        chk_layout4.addWidget(self.discord_chk)

        sub_chk_row_dc = QHBoxLayout()
        sub_chk_row_dc.setContentsMargins(24, 0, 0, 0)
        sub_chk_row_dc.setSpacing(16)

        self.discord_autostart_app_chk = ToggleSwitch("Автозапуск Discord-бота при старте NoiraLimai")
        self.discord_autostart_app_chk.setStyleSheet(self._checkbox_style())
        sub_chk_row_dc.addWidget(self.discord_autostart_app_chk)

        self.discord_autostart_win_chk = ToggleSwitch("Автозагрузка бота в Windows")
        self.discord_autostart_win_chk.setStyleSheet(self._checkbox_style())
        self.discord_autostart_win_chk.stateChanged.connect(self._on_discord_win_autostart_changed)
        sub_chk_row_dc.addWidget(self.discord_autostart_win_chk)

        sub_chk_row_dc.addStretch()
        chk_layout4.addLayout(sub_chk_row_dc)

        rpc_row = QHBoxLayout()
        rpc_row.setContentsMargins(0, 4, 0, 0)
        rpc_row.setSpacing(10)
        self.discord_rpc_chk = ToggleSwitch("Discord Rich Presence (Статус в профиле)")
        self.discord_rpc_chk.setObjectName("DiscordRpcCheckBox")
        self.discord_rpc_chk.setStyleSheet(self._checkbox_style())
        rpc_row.addWidget(self.discord_rpc_chk)

        rpc_id_lbl = QLabel("Application Client ID:")
        rpc_id_lbl.setStyleSheet("color: #71717A; font-size: 11px; background: transparent; border: none;")
        rpc_row.addWidget(rpc_id_lbl)

        self.discord_rpc_client_id_edit = QLineEdit()
        self.discord_rpc_client_id_edit.setObjectName("DiscordRpcClientIdEdit")
        self.discord_rpc_client_id_edit.setPlaceholderText("1317401189993578526")
        self.discord_rpc_client_id_edit.setFixedWidth(180)
        self.discord_rpc_client_id_edit.setStyleSheet(
            "QLineEdit { background: #08080A; border: 1px solid #1E1E24; border-radius: 6px; "
            "padding: 4px 8px; color: #F4F4F5; font-family: 'JetBrains Mono', monospace; font-size: 11px; }"
            "QLineEdit:focus { border-color: #8B5CF6; }"
        )
        rpc_row.addWidget(self.discord_rpc_client_id_edit)

        self.discord_rpc_status_lbl = QLabel("")
        self.discord_rpc_status_lbl.setStyleSheet("color: #F59E0B; font-size: 11px; background: transparent; border: none;")
        rpc_row.addWidget(self.discord_rpc_status_lbl)
        rpc_row.addStretch()
        try:
            from discord_rpc_service import get_discord_rpc_manager
            _rpc_cfg = get_discord_rpc_manager()
            self.discord_rpc_chk.setChecked(_rpc_cfg.enabled)
            self.discord_rpc_client_id_edit.setText(_rpc_cfg.client_id)
            if _rpc_cfg.is_connected:
                self.discord_rpc_status_lbl.setText("● Подключено")
                self.discord_rpc_status_lbl.setStyleSheet("color: #10B981; font-size: 11px; background: transparent; border: none;")
            elif _rpc_cfg.last_error:
                self.discord_rpc_status_lbl.setText(_rpc_cfg.last_error)
            self.discord_rpc_chk.toggled.connect(_rpc_cfg.set_enabled)
            self.discord_rpc_client_id_edit.editingFinished.connect(
                lambda: _rpc_cfg.set_client_id(self.discord_rpc_client_id_edit.text())
            )
        except Exception:
            pass
        chk_layout4.addLayout(rpc_row)

        card4_layout.addLayout(chk_layout4)

        # Live Activity Log Frame (Discord Bot)
        dc_log_frame = QFrame()
        dc_log_frame.setStyleSheet("""
            QFrame {
                background-color: #08080A;
                border: 1px solid #18181D;
                border-radius: 8px;
            }
        """)
        dc_log_box = QVBoxLayout(dc_log_frame)
        dc_log_box.setContentsMargins(12, 10, 12, 10)
        dc_log_box.setSpacing(8)

        dc_log_hdr = QHBoxLayout()
        dc_log_hdr.setSpacing(6)
        dc_log_title = QLabel("Журнал активности Discord-бота")
        dc_log_title.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 700; border: none; background: transparent;")
        dc_log_hdr.addWidget(dc_log_title)
        dc_log_hdr.addStretch()

        dc_refresh_log_btn = QPushButton("Обновить")
        dc_refresh_log_btn.setIcon(create_svg_icon(SVG_REFRESH, "#A1A1AA", "#F4F4F5", 12))
        dc_refresh_log_btn.setIconSize(QSize(12, 12))
        dc_refresh_log_btn.setCursor(Qt.PointingHandCursor)
        dc_refresh_log_btn.setFixedHeight(26)
        dc_refresh_log_btn.setStyleSheet(self._ghost_btn_style())
        dc_refresh_log_btn.clicked.connect(lambda: self._update_discord_log_display(force=True))
        dc_log_hdr.addWidget(dc_refresh_log_btn)

        dc_view_log_btn = QPushButton("Полный журнал")
        dc_view_log_btn.setIcon(create_svg_icon(SVG_SEARCH, "#A1A1AA", "#F4F4F5", 12))
        dc_view_log_btn.setIconSize(QSize(12, 12))
        dc_view_log_btn.setCursor(Qt.PointingHandCursor)
        dc_view_log_btn.setFixedHeight(26)
        dc_view_log_btn.setStyleSheet(self._ghost_btn_style())
        dc_view_log_btn.clicked.connect(self._on_view_full_discord_log)
        dc_log_hdr.addWidget(dc_view_log_btn)

        dc_open_log_btn = QPushButton("Файл лога")
        dc_open_log_btn.setIcon(create_svg_icon(SVG_FOLDER_OPEN, "#A1A1AA", "#F4F4F5", 12))
        dc_open_log_btn.setIconSize(QSize(12, 12))
        dc_open_log_btn.setCursor(Qt.PointingHandCursor)
        dc_open_log_btn.setFixedHeight(26)
        dc_open_log_btn.setStyleSheet(self._ghost_btn_style())
        dc_open_log_btn.clicked.connect(self._on_open_discord_log_file)
        dc_log_hdr.addWidget(dc_open_log_btn)

        dc_clear_log_btn = QPushButton("Очистить")
        dc_clear_log_btn.setIcon(create_svg_icon(SVG_TRASH, "#A1A1AA", "#EF4444", 12))
        dc_clear_log_btn.setIconSize(QSize(12, 12))
        dc_clear_log_btn.setCursor(Qt.PointingHandCursor)
        dc_clear_log_btn.setFixedHeight(26)
        dc_clear_log_btn.setStyleSheet(self._ghost_btn_style())
        dc_clear_log_btn.clicked.connect(self._on_clear_discord_log)
        dc_log_hdr.addWidget(dc_clear_log_btn)
        dc_log_box.addLayout(dc_log_hdr)

        self.discord_log_container = QWidget()
        self.discord_log_layout = QVBoxLayout(self.discord_log_container)
        self.discord_log_layout.setContentsMargins(0, 0, 0, 0)
        self.discord_log_layout.setSpacing(4)
        dc_log_box.addWidget(self.discord_log_container)

        card4_layout.addWidget(dc_log_frame)

        cards_layout.addWidget(self.card_discord)

    def _update_discord_log_display(self, force: bool = False):
        if not hasattr(self, "discord_log_layout"):
            return
        events = global_discord_service.get_activity_log(limit=6)
        events_sig = [(e.get("time", ""), e.get("title", ""), e.get("status", "")) for e in events]
        if not force and getattr(self, "_last_discord_log_signature", None) == events_sig:
            return
        self._last_discord_log_signature = events_sig

        while self.discord_log_layout.count():
            item = self.discord_log_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        if not events:
            empty_lbl = QLabel("(Журнал пуст — активности Discord-бота пока не зафиксировано)")
            empty_lbl.setStyleSheet("color: #71717A; font-size: 11px; font-style: italic; padding: 4px 0; background: transparent; border: none;")
            self.discord_log_layout.addWidget(empty_lbl)
            return

        cat_colors = {
            "music": ("#A78BFA", "rgba(139, 92, 246, 0.12)", "MUSIC"),
            "voice": ("#10B981", "rgba(16, 185, 129, 0.12)", "VOICE"),
            "command": ("#10B981", "rgba(16, 185, 129, 0.12)", "CMD"),
            "bridge": ("#F59E0B", "rgba(245, 158, 11, 0.12)", "BRIDGE"),
            "auth": ("#EF4444", "rgba(239, 68, 68, 0.12)", "AUTH"),
            "system": ("#A1A1AA", "rgba(161, 161, 170, 0.12)", "SYS"),
        }

        for ev in events:
            row = QFrame()
            row.setStyleSheet("""
                QFrame {
                    background-color: #0B0B0E;
                    border: 1px solid #18181D;
                    border-radius: 6px;
                }
            """)
            rlay = QHBoxLayout(row)
            rlay.setContentsMargins(10, 6, 10, 6)
            rlay.setSpacing(8)

            t_lbl = QLabel(f"[{ev.get('time', '')}]")
            t_lbl.setStyleSheet("color: #71717A; font-size: 11px; font-family: 'JetBrains Mono', 'Consolas', monospace; border: none; background: transparent;")
            rlay.addWidget(t_lbl)

            cat = ev.get("category", "command").lower()
            fg, _bg, badge_txt = cat_colors.get(cat, ("#A1A1AA", "rgba(161, 161, 170, 0.12)", cat.upper()[:6]))
            c_badge = QLabel(f"<span style='color:{fg};'>●</span> {badge_txt}")
            c_badge.setStyleSheet("color: #E4E4E7; background-color: #121217; border: 1px solid #22222A; border-radius: 5px; padding: 2px 7px; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 10px; font-weight: 600;")
            rlay.addWidget(c_badge)

            title_text = ev.get("title", "")
            loc = []
            if ev.get("user"):
                loc.append(ev.get("user"))
            if ev.get("server"):
                loc.append(ev.get("server"))
            if loc:
                title_text += f" ({', '.join(loc)})"

            title_lbl = QLabel(title_text)
            title_lbl.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 500; border: none; background: transparent;")
            rlay.addWidget(title_lbl, 1)

            st = ev.get("status", "success")
            st_text = "Успех" if st == "success" else ("Инфо" if st == "info" else ("Внимание" if st == "warning" else "Ошибка"))
            st_color = "#10B981" if st == "success" else ("#A1A1AA" if st == "info" else ("#F59E0B" if st == "warning" else "#EF4444"))
            st_bg = "rgba(16, 185, 129, 0.12)" if st == "success" else ("rgba(161, 161, 170, 0.12)" if st == "info" else ("rgba(245, 158, 11, 0.12)" if st == "warning" else "rgba(239, 68, 68, 0.12)"))
            s_lbl = QLabel(st_text)
            s_lbl.setStyleSheet(f"color: {st_color}; background-color: {st_bg}; border-radius: 6px; padding: 2px 8px; font-size: 10px; font-weight: 600; border: none;")
            rlay.addWidget(s_lbl)

            self.discord_log_layout.addWidget(row)

    def _on_clear_discord_log(self):
        global_discord_service.clear_activity_log()
        self._update_discord_log_display(force=True)
        self.toast_requested.emit("Журнал очищен", "История активности Discord-бота очищена.", SVG_CHECK)

    def _on_open_discord_log_file(self):
        p = global_discord_service.get_activity_log_path()
        if p and Path(p).exists():
            try:
                os.startfile(str(p))
            except Exception as e:
                self.toast_requested.emit("Ошибка", f"Не удалось открыть файл: {e}", SVG_INFO)
        else:
            self.toast_requested.emit("Лог-файл", "Файл лога активности Discord-бота еще не создан.", SVG_INFO)

    def _on_view_full_discord_log(self):
        dlg = BotActivityLogViewerDialog(bot_title="Discord-бот NoiraLimai", bot_type="discord", service=global_discord_service, parent=self)
        dlg.exec()

    def _toggle_discord_token_visibility(self):
        if self.discord_token_input.echoMode() == QLineEdit.Password:
            self.discord_token_input.setEchoMode(QLineEdit.Normal)
            self.toggle_discord_token_btn.setIcon(create_svg_icon(SVG_EYE_OFF, "#8B5CF6", "#F4F4F5", 15))
        else:
            self.discord_token_input.setEchoMode(QLineEdit.Password)
            self.toggle_discord_token_btn.setIcon(create_svg_icon(SVG_EYE, "#A1A1AA", "#F4F4F5", 15))

    def _open_discord_dev_portal(self):
        import webbrowser
        webbrowser.open("https://discord.com/developers/applications")

    def _copy_discord_dev_portal_link(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText("https://discord.com/developers/applications")
        self.toast_requested.emit(
            "Ссылка скопирована",
            "Ссылка discord.com/developers/applications скопирована в буфер обмена",
            SVG_CHECK
        )

    def _on_discord_instruction_clicked(self):
        dlg = DiscordInstructionDialog(self)
        dlg.exec()

    def _on_discord_commands_clicked(self):
        dlg = DiscordCommandsDialog(self)
        dlg.exec()

    def _on_discord_win_autostart_changed(self, state: int):
        enable = bool(state)
        ok, msg = global_discord_service.set_windows_autostart(enable)
        self.toast_requested.emit(
            "Автозагрузка в Windows",
            msg,
            SVG_CHECK if ok else SVG_INFO
        )

    def _on_toggle_discord_bot_clicked(self):
        if global_discord_service.is_running():
            ok, msg = global_discord_service.stop_bot()
            self._update_discord_status_display(force=True)
            self.toast_requested.emit(
                "Discord-бот остановлен",
                msg,
                SVG_CHECK if ok else SVG_INFO
            )
        else:
            token = self.discord_token_input.text().strip()
            if not token:
                self.toast_requested.emit(
                    "Требуется токен",
                    "Сначала укажите Bot Token в поле настроек!",
                    SVG_INFO
                )
                return

            channel = self.discord_channel_input.text().strip()
            autostart = self.discord_autostart_app_chk.isChecked() if hasattr(self, "discord_autostart_app_chk") else False
            self.mgr.update_discord(token, channel, enabled=True, autostart=autostart, auto_save=True)

            self.toast_requested.emit("Запуск Discord-бота...", "Инициализация музыкального плеера и видео-сервера...", SVG_DISCORD)
            ok, msg = global_discord_service.start_bot()
            self._update_discord_status_display(force=True)
            if ok:
                self.toast_requested.emit("Discord-бот запущен", msg, SVG_DISCORD)
            else:
                self.toast_requested.emit("Ошибка запуска", msg, SVG_INFO)

    def _on_verify_discord_clicked(self):
        token = self.discord_token_input.text().strip()
        if not token:
            self.toast_requested.emit(
                "Discord интеграция",
                "Сначала укажите Discord Bot Token в поле настроек",
                SVG_INFO
            )
            return

        self.toast_requested.emit("Проверка токена...", "Запрос к Discord REST API...", SVG_DISCORD)
        ok, msg, data = global_discord_service.verify_token(token)
        if ok:
            bot_tag = data.get("username", "Bot")
            self.toast_requested.emit(
                "Токен подтвержден!",
                f"Успешное подключение к Discord API. Бот: {bot_tag}",
                SVG_CHECK
            )
        else:
            self.toast_requested.emit(
                "Ошибка проверки токена",
                msg,
                SVG_INFO
            )

    def _on_save_discord_clicked(self):
        token = self.discord_token_input.text().strip()
        channel = self.discord_channel_input.text().strip()
        enabled = self.discord_chk.isChecked()
        autostart = self.discord_autostart_app_chk.isChecked() if hasattr(self, "discord_autostart_app_chk") else False
        self.mgr.update_discord(token, channel, enabled=enabled, autostart=autostart, auto_save=False)
        ok = self.mgr.save()
        self._update_discord_status_display(force=True)
        if ok:
            self.settings_saved.emit()
            self.toast_requested.emit(
                "Discord сохранен",
                "Настройки Discord-бота успешно сохранены и синхронизированы",
                SVG_CHECK
            )
        else:
            self.toast_requested.emit("Ошибка сохранения", "Не удалось записать конфигурацию", SVG_INFO)

    def _update_discord_status_display(self, force: bool = False):
        if not hasattr(self, "discord_badge"):
            return

        running = global_discord_service.is_running()
        info = global_discord_service.get_process_info() if running else None
        current_pid = info.get("pid") if info else None
        state_key = (running, current_pid)

        # 1. Обновляем статус процесса и бейдж онлайна при изменении
        if force or getattr(self, "_last_discord_state_key", None) != state_key:
            self._last_discord_state_key = state_key
            token = self.discord_token_input.text().strip() if hasattr(self, "discord_token_input") else ""

            if running:
                pid_str = f" · PID {current_pid}" if current_pid else ""
                self.discord_badge.setText(f"ОНЛАЙН{pid_str}")
                self.discord_badge.setStyleSheet(self._badge_style("success"))
                if hasattr(self, "discord_toggle_btn"):
                    self.discord_toggle_btn.setText("Остановить бота")
                    self.discord_toggle_btn.setIcon(create_svg_icon(SVG_PAUSE, "#EF4444", "#FFFFFF", 14))
                    self.discord_toggle_btn.setStyleSheet(self._danger_btn_style())
            else:
                if not token:
                    self.discord_badge.setText("НЕ НАСТРОЕНО")
                else:
                    self.discord_badge.setText("ОСТАНОВЛЕН")
                self.discord_badge.setStyleSheet(self._badge_style("muted"))

                if hasattr(self, "discord_toggle_btn"):
                    self.discord_toggle_btn.setText("Запустить бота")
                    self.discord_toggle_btn.setIcon(create_svg_icon(SVG_PLAY, "#FFFFFF", "#FFFFFF", 14))
                    self.discord_toggle_btn.setStyleSheet(self._primary_btn_style())

        if hasattr(self, "discord_pw_badge"):
            self.discord_pw_badge.set_password(global_discord_service.get_master_password())
        if hasattr(self, "discord_auth_count_lbl"):
            self.discord_auth_count_lbl.setText(f"Доверенных аккаунтов: {len(global_discord_service.get_authorized_users())}")
            curr_hash = str(global_discord_service.get_authorized_users())
            if getattr(self, "_last_auth_users_hash", None) != curr_hash:
                self._refresh_discord_auth_list()

        # 2. Обновляем живое состояние Live Hub (музыка, громкость, голосовой канал)
        if hasattr(self, "discord_now_playing_lbl"):
            if running:
                st = global_discord_service.get_bridge_status()
                vc_conn = st.get("is_voice_connected", False)
                vc_name = st.get("voice_channel_name")
                if vc_conn and vc_name:
                    self.discord_voice_badge.setText(f"Голос: {vc_name}")
                    self.discord_voice_badge.setStyleSheet(self._badge_style("success"))
                else:
                    self.discord_voice_badge.setText("Голос: Не подключен")
                    self.discord_voice_badge.setStyleSheet(self._badge_style("muted"))

                player = st.get("player", {})
                curr_title = player.get("title")
                is_p = player.get("is_playing", False)
                is_paused = player.get("is_paused", False)
                vol = player.get("volume", 50)
                dur = player.get("duration_str", "")

                if curr_title:
                    pfx = "[Пауза] " if is_paused else "Сейчас играет: "
                    dur_str = f" ({dur})" if dur else ""
                    self.discord_now_playing_lbl.setText(f"{pfx}«{curr_title}»{dur_str}")
                    self.discord_now_playing_lbl.setStyleSheet("color: #A78BFA; font-size: 12px; font-weight: 600; background: transparent; border: none;")
                else:
                    self.discord_now_playing_lbl.setText("Ничего не воспроизводится")
                    self.discord_now_playing_lbl.setStyleSheet("color: #A1A1AA; font-size: 12px; font-weight: 500; background: transparent; border: none;")

                import time
                now = time.time()
                is_dragging = hasattr(self, "discord_vol_slider") and self.discord_vol_slider.isSliderDown()
                is_recent = (now - getattr(self, "_last_user_vol_time", 0.0)) < 2.5
                has_pending = getattr(self, "_pending_discord_vol", None) is not None

                if not (is_dragging or is_recent or has_pending):
                    if hasattr(self, "discord_vol_slider"):
                        if self.discord_vol_slider.value() != vol:
                            self.discord_vol_slider.blockSignals(True)
                            self.discord_vol_slider.setValue(vol)
                            self.discord_vol_slider.blockSignals(False)
                    if hasattr(self, "discord_vol_lbl"):
                        self.discord_vol_lbl.setText(self._format_vol_text(vol))
            else:
                self.discord_voice_badge.setText("Голос: Оффлайн")
                self.discord_voice_badge.setStyleSheet(self._badge_style("muted"))
                self.discord_now_playing_lbl.setText("Бот выключен")
                self.discord_now_playing_lbl.setStyleSheet("color: #71717A; font-size: 12px; font-weight: 500; background: transparent; border: none;")

    def _on_discord_join_clicked(self):
        ok, msg = global_discord_service.join_voice()
        self.toast_requested.emit("Discord Голос", msg, SVG_DISCORD)

    def _on_discord_leave_clicked(self):
        ok, msg = global_discord_service.leave_voice()
        self.toast_requested.emit("Discord Голос", msg, SVG_DISCORD)

    def _on_discord_play_pause_clicked(self):
        st = global_discord_service.get_bridge_status()
        player = st.get("player", {})
        if player.get("is_paused"):
            ok, msg = global_discord_service.resume_music()
            self.toast_requested.emit("Discord Музыка", "Воспроизведение возобновлено", SVG_DISCORD)
        else:
            ok, msg = global_discord_service.pause_music()
            self.toast_requested.emit("Discord Музыка", "Музыка поставлена на паузу", SVG_DISCORD)

    def _on_discord_skip_clicked(self):
        ok, msg = global_discord_service.skip_music()
        self.toast_requested.emit("Discord Музыка", "Трек пропущен", SVG_DISCORD)

    def _on_discord_stop_clicked(self):
        ok, msg = global_discord_service.stop_music()
        self.toast_requested.emit("Discord Музыка", "Воспроизведение остановлено", SVG_DISCORD)

    def _format_vol_text(self, val: int) -> str:
        return f"{val}%"

    def _on_discord_volume_slider_changed(self, val: int):
        import time
        self._last_user_vol_time = time.time()
        self._pending_discord_vol = val
        if hasattr(self, "discord_vol_lbl"):
            self.discord_vol_lbl.setText(self._format_vol_text(val))
        if hasattr(self, "_vol_debounce_timer"):
            self._vol_debounce_timer.start(150)

    def _on_discord_volume_slider_released(self):
        self._flush_discord_volume()

    def _flush_discord_volume(self):
        val = getattr(self, "_pending_discord_vol", None)
        if val is not None:
            self._pending_discord_vol = None
            global_discord_service.set_volume(val)

    def _on_discord_play_input_submit(self):
        txt = self.discord_play_input.text().strip()
        if not txt:
            return
        if hasattr(self, "discord_now_playing_lbl"):
            self.discord_now_playing_lbl.setText(f"Поиск и запуск: «{txt}»...")
            self.discord_now_playing_lbl.setStyleSheet("color: #A78BFA; font-size: 12px; font-weight: 600; background: transparent; border: none;")
        ok, msg = global_discord_service.play_music(txt)
        self.discord_play_input.clear()
        self.toast_requested.emit("Discord Музыка", msg if ok else f"Ошибка: {msg}", SVG_DISCORD)
        QTimer.singleShot(1000, self._update_discord_status_display)
        QTimer.singleShot(2500, self._update_discord_status_display)

    def _on_discord_msg_input_submit(self):
        txt = self.discord_msg_input.text().strip()
        if not txt:
            return
        ok, msg = global_discord_service.send_message(txt)
        self.discord_msg_input.clear()
        self.toast_requested.emit("Discord Чат", f"Отправлено: {txt}", SVG_DISCORD)

    def _on_discord_cmd_submit(self):
        txt = self.discord_cmd_input.text().strip()
        if not txt:
            return
        ok, msg = global_discord_service.execute_command(txt)
        self.discord_cmd_input.clear()
        self.toast_requested.emit("Команда Discord", f"Передано: {txt}", SVG_DISCORD)

    def _on_quick_cmd_chip_clicked(self, cmd_val: str):
        self.discord_cmd_input.setText(cmd_val)
        self._on_discord_cmd_submit()

    def _on_add_discord_auth_clicked(self):
        txt = self.discord_add_auth_input.text().strip()
        if not txt:
            return
        ok, msg = global_discord_service.add_authorized_user(txt)
        if ok:
            self.discord_add_auth_input.clear()
            self._refresh_discord_auth_list()
            self.toast_requested.emit("Доверенный пользователь", msg, SVG_CHECK)
        else:
            self.toast_requested.emit("Добавление пользователя", msg, SVG_INFO)

    def _remove_discord_trusted_user(self, uid: int):
        ok, msg = global_discord_service.remove_authorized_user(uid)
        if ok:
            self._refresh_discord_auth_list()
            self.toast_requested.emit("Доступ отозван", msg, SVG_INFO)
        else:
            self.toast_requested.emit("Отзыв доступа", msg, SVG_INFO)

    def _refresh_discord_auth_list(self):
        if not hasattr(self, "discord_auth_list_layout"):
            return
        users = global_discord_service.get_authorized_users_detailed()
        self._last_auth_users_hash = str([u["id"] for u in users])

        while self.discord_auth_list_layout.count():
            item = self.discord_auth_list_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        if hasattr(self, "discord_auth_count_lbl"):
            self.discord_auth_count_lbl.setText(f"Доверенных аккаунтов: {len(users)}")

        if not users:
            empty_lbl = QLabel("Список доверенных пользователей пуст. Введите ID выше или подтвердите мастер-пароль в Discord.")
            empty_lbl.setStyleSheet("color: #71717A; font-size: 11px; font-style: italic; padding: 4px 0; border: none; background: transparent;")
            self.discord_auth_list_layout.addWidget(empty_lbl)
            return

        for u in users:
            uid = u["id"]
            name = u["name"]
            is_owner = u["is_owner"]

            row = QFrame()
            row.setStyleSheet("""
                QFrame {
                    background-color: #0B0B0E;
                    border: 1px solid #18181D;
                    border-radius: 6px;
                }
                QFrame:hover {
                    border: 1px solid #272730;
                }
            """)
            r_layout = QHBoxLayout(row)
            r_layout.setContentsMargins(10, 5, 8, 5)
            r_layout.setSpacing(8)

            user_icon = QLabel()
            user_icon.setPixmap(svg_to_pixmap(SVG_USER, "#A1A1AA", 13))
            user_icon.setStyleSheet("background: transparent; border: none;")
            r_layout.addWidget(user_icon)

            name_lbl = QLabel(f"<b>{name}</b> <span style='color: #71717A; font-size: 11px;'>(ID: {uid})</span>")
            name_lbl.setStyleSheet("color: #F4F4F5; font-size: 12px; background: transparent; border: none;")
            r_layout.addWidget(name_lbl)

            if is_owner:
                badge = QLabel("Владелец")
                badge.setStyleSheet("color: #A78BFA; background: rgba(139, 92, 246, 0.14); border: 1px solid rgba(139, 92, 246, 0.3); border-radius: 4px; font-size: 10px; font-weight: 700; padding: 1px 6px;")
                r_layout.addWidget(badge)

            r_layout.addStretch()

            del_btn = QPushButton()
            del_btn.setFixedSize(24, 24)
            del_btn.setCursor(Qt.PointingHandCursor)
            del_btn.setIcon(create_svg_icon(SVG_X, "#EF4444", "#FFFFFF", 12))
            del_btn.setIconSize(QSize(12, 12))
            del_btn.setToolTip(f"Отозвать статус доверенного пользователя у ID {uid}")
            del_btn.setStyleSheet("""
                QPushButton {
                    background-color: rgba(239, 68, 68, 0.12);
                    border: 1px solid rgba(239, 68, 68, 0.25);
                    border-radius: 6px;
                    padding: 0;
                    margin: 0;
                }
                QPushButton:hover {
                    background-color: #EF4444;
                    border: 1px solid #EF4444;
                }
            """)
            del_btn.clicked.connect(lambda checked, user_id=uid: self._remove_discord_trusted_user(user_id))
            r_layout.addWidget(del_btn)

            self.discord_auth_list_layout.addWidget(row)

    def _on_reset_discord_auth_clicked(self):
        ok, msg = global_discord_service.reset_authorized_users()
        self._refresh_discord_auth_list()
        self.toast_requested.emit("Сброс сессий Discord", msg, SVG_INFO)
