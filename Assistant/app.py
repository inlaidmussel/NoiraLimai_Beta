"""
app.py - Главная точка входа десктопного приложения NoiraLimai PC Assistant v5.0.
"""

try:
    import ctypes
    import win32con
    import win32service

    hDesk = win32service.OpenDesktop("default", 0, False, win32con.GENERIC_ALL)
    ctypes.windll.user32.SetThreadDesktop(int(hDesk))
except Exception:
    pass

try:
    import ctypes

    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NoiraLimai.PC.Assistant.5.0")
except Exception:
    pass

import datetime
import json
import logging
import math
import os
import re
import sys
import time
from pathlib import Path
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR.parent
for _p in (str(ROOT_DIR), str(BASE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _report_splash_stage(pct: int, stage_text: str) -> None:
    """Обновляет прогресс и текущий этап нативного окна загрузки NoiraLimai.exe."""
    status_path = os.environ.get("NOIRA_SPLASH_STATUS_FILE", "").strip()
    if not status_path:
        return
    try:
        tmp_path = f"{status_path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as sf:
            sf.write(f"{int(pct)}|{stage_text}")
        os.replace(tmp_path, status_path)
    except Exception:
        pass


def _signal_splash_ready() -> None:
    """Сигнализирует нативному окну загрузки NoiraLimai.exe о готовности к закрытию."""
    evt_name = os.environ.get("NOIRA_SPLASH_EVENT", "").strip()
    if not evt_name or os.name != "nt":
        return
    _report_splash_stage(100, "Готово! Открываю интерфейс...")
    try:
        import ctypes
        h_evt = ctypes.windll.kernel32.OpenEventW(0x0002, False, evt_name)
        if h_evt:
            ctypes.windll.kernel32.SetEvent(h_evt)
            ctypes.windll.kernel32.CloseHandle(h_evt)
    except Exception:
        pass


_BUNDLED_FFMPEG_DIR = ROOT_DIR / "tools" / "ffmpeg"
if _BUNDLED_FFMPEG_DIR.exists():
    _cur_path = os.environ.get("PATH", "")
    if str(_BUNDLED_FFMPEG_DIR) not in _cur_path:
        os.environ["PATH"] = f"{_BUNDLED_FFMPEG_DIR}{os.pathsep}{_cur_path}"

try:
    os.chdir(str(BASE_DIR))
except Exception:
    pass

from shared.logging_utils import setup_background_stdio
from shared.system_event_hub import emit_error, emit_event, global_event_hub

setup_background_stdio(BASE_DIR / "assistant_stdio.log", max_bytes=5 * 1024 * 1024, backup_count=3)
try:
    import faulthandler as _faulthandler
    _crash_fh_path = BASE_DIR / "crash_faulthandler.log"
    _CRASH_FH = open(_crash_fh_path, "a", encoding="utf-8", buffering=1)
    _CRASH_FH.write(f"\n--- Session start {datetime.datetime.now().isoformat()} PID={os.getpid()} ---\n")
    _faulthandler.enable(file=_CRASH_FH, all_threads=True)
except Exception:
    _CRASH_FH = None
global_event_hub.install_global_hooks()
global_event_hub.emit("noira", "SUCCESS", "Startup", "Инициализация модулей NoiraLimai PC Assistant v5.0")
logger = logging.getLogger("NoiraLimaiApp")
_report_splash_stage(14, "Загрузка графического движка PySide6...")

try:
    import psutil
except ImportError:
    psutil = None

from PySide6 import QtCore, QtGui
from PySide6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    QPointF,
    QPropertyAnimation,
    QRect,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import QBrush, QColor, QIcon, QKeySequence, QPainter, QRadialGradient, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QProgressBar,
    QPushButton,
    QSizeGrip,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

_RUNTIME_MODULES_LOADED = False
_VOICE_PILL_STATES = {}


def _load_runtime_modules(pump_cb=None) -> None:
    """Загружает прикладные и UI-модули после показа сплэш-экрана (либо сразу при импорте)."""
    global _RUNTIME_MODULES_LOADED
    if _RUNTIME_MODULES_LOADED:
        return

    def _pump(pct: int, text: str, stage_idx: int) -> None:
        if callable(pump_cb):
            pump_cb(pct, text, stage_idx)

    _report_splash_stage(22, "Загрузка ядра ИИ и системных модулей...")
    _pump(18, "Загрузка ядра и настроек...", 0)

    from app_helpers import (
        DEFAULT_SETTINGS,
        ENV_PATH,
        SETTINGS_PATH,
        load_env_gemini_key,
        load_settings,
        save_settings,
    )
    from backend_engine import (
        AssistantAICore,
        PCActionEngine,
        SettingsManager,
        TelemetryService,
    )
    from config_manager import global_config_mgr
    from disk_analyzer import DiskAnalyzerService
    from integrations_manager import global_integrations_mgr
    from clip_recorder import global_clip_recorder
    from telemetry_alerts import global_telemetry_alerts
    from todo_service import TaskItemDTO
    from utilities_manager import UtilitiesManager
    from shared.local_xtts import global_xtts_client, resolve_xtts_config
    from shared.wake_phrase import NOIRA_MODEL_ID, parse_wake_command_from_alternatives

    _pump(28, "Загрузка компонентов интерфейса...", 1)
    from ui_theme import (
        GLOBAL_STYLE,
        SVG_ACTIVITY,
        SVG_BOLT,
        SVG_BOT,
        SVG_CHAT,
        SVG_CHECK,
        SVG_CPU,
        SVG_DISCORD,
        SVG_DISK,
        SVG_GLOBE,
        SVG_GMAIL,
        SVG_INFO,
        SVG_INTEGRATIONS,
        SVG_LIST,
        SVG_MIC,
        SVG_MONITOR,
        SVG_MUSIC,
        SVG_PANEL_LEFT_CLOSE,
        SVG_PANEL_LEFT_OPEN,
        SVG_RAM,
        SVG_SCENARIOS,
        SVG_SEND,
        SVG_SETTINGS,
        SVG_SPARKLES,
        SVG_TOOLS,
        SVG_TRASH,
        SVG_VOLUME,
        SVG_VOLUME_MUTE,
        build_global_stylesheet,
        create_svg_icon,
        get_accent_palette,
        play_bubble_entrance,
        svg_to_pixmap,
    )
    from smooth_scroll import SmoothScrollArea
    from chat_widgets import (
        AIMessageCard,
        AmbientParticlesWidget,
        AnimatedStackedWidget,
        BuildCreditsPopup,
        ChatEmptyStateWidget,
        ChatInputTextEdit,
        CustomTitleBar,
        NLBadgeEmblem,
        PulsingStatusDot,
        RenameComputerDialog,
        ToastNotification,
        TypingIndicatorCard,
        UserMessageCard,
        UserProfileDialog,
    )

    _pump(38, "Загрузка модулей очистки и задач...", 1)
    from disk_cleaner_view import DeleteConfirmDialog, DiskCleanerView
    from memory_cleaner_view import MemoryCleanerView
    from todo_view import AlarmTriggerDialog, TodoListView
    from utilities_view import UtilitiesView, UtilityCardWidget
    from hud_widget import FloatingHudWidget

    _pump(50, "Загрузка модулей NoiraMusic...", 2)
    from local_music_player import get_global_local_player
    from music_player_view import MusicPlayerView, NoiraMusicView
    from yandex_music_service import YandexMusicService

    _pump(62, "Загрузка сценариев, настроек и голоса...", 2)
    from scenario_view import ScenarioMainView
    from settings_view import SettingsMainView
    from integrations_view import IntegrationsMainView
    from voice_io import LocalTTSSpeaker, SpeechToTextWorker
    from voice_listener import (
        STATE_ERROR,
        STATE_IDLE,
        STATE_LISTENING,
        STATE_PAUSED,
        STATE_PROCESSING,
        STATE_SPEAKING,
        VoiceListener,
        play_activation_chime,
    )
    from workers import (
        AIWorker,
        DiskScanWorker,
        GeminiHealthProbeWorker,
        MemoryHogsWorker,
        QuickCleanWorker,
        TelegramRemoteWorker,
    )

    voice_states = {
        "off": ("Голос: Выкл", "#71717A", "#A1A1AA", "#0B0B0E", "#18181D"),
        STATE_IDLE: ("Жду «Ноира» (IDLE)", "#8B5CF6", "#C4B5FD", "rgba(139, 92, 246, 0.12)", "rgba(139, 92, 246, 0.35)"),
        STATE_LISTENING: ("Слушаю... (LISTENING)", "#10B981", "#6EE7B7", "rgba(16, 185, 129, 0.12)", "rgba(16, 185, 129, 0.35)"),
        STATE_PROCESSING: ("Распознаю... (PROCESSING)", "#8B5CF6", "#C4B5FD", "rgba(139, 92, 246, 0.14)", "rgba(139, 92, 246, 0.40)"),
        STATE_SPEAKING: ("Говорю... (SPEAKING)", "#A855F7", "#E9D5FF", "rgba(168, 85, 247, 0.14)", "rgba(168, 85, 247, 0.40)"),
        STATE_PAUSED: ("Голос: Пауза (PTT)", "#F59E0B", "#FCD34D", "rgba(245, 158, 11, 0.12)", "rgba(245, 158, 11, 0.32)"),
        STATE_ERROR: ("Ошибка микрофона", "#EF4444", "#FCA5A5", "rgba(239, 68, 68, 0.12)", "rgba(239, 68, 68, 0.35)"),
    }

    globals().update(locals())
    globals()["_VOICE_PILL_STATES"] = voice_states
    _RUNTIME_MODULES_LOADED = True


if __name__ != "__main__":
    _load_runtime_modules()

_GEMINI_PILL_STATES = {
    "checking": ("Система активна | Проверка Gemini...", "#A1A1AA", "#E4E4E7", "#0B0B0E", "#18181D"),
    "ready": ("Система активна | AI Ready", "#10B981", "#34D399", "rgba(16, 185, 129, 0.10)", "rgba(16, 185, 129, 0.25)"),
    "no_key": ("Система активна | Нет Gemini ключа", "#F59E0B", "#FCD34D", "rgba(245, 158, 11, 0.10)", "rgba(245, 158, 11, 0.28)"),
    "invalid_key": ("Система активна | Неверный Gemini ключ", "#EF4444", "#FCA5A5", "rgba(239, 68, 68, 0.12)", "rgba(239, 68, 68, 0.35)"),
    "quota": ("Система активна | Лимит Gemini (429)", "#F59E0B", "#FCD34D", "rgba(245, 158, 11, 0.12)", "rgba(245, 158, 11, 0.35)"),
    "error": ("Система активна | Ошибка Gemini API", "#EF4444", "#FCA5A5", "rgba(239, 68, 68, 0.12)", "rgba(239, 68, 68, 0.35)"),
}

__all__ = [
    "DEFAULT_SETTINGS",
    "ENV_PATH",
    "SETTINGS_PATH",
    "load_env_gemini_key",
    "load_settings",
    "save_settings",
    "AIWorker",
    "DiskScanWorker",
    "MemoryHogsWorker",
    "QuickCleanWorker",
    "TelegramRemoteWorker",
    "AIMessageCard",
    "UserMessageCard",
    "TypingIndicatorCard",
    "ToastNotification",
    "RenameComputerDialog",
    "UserProfileDialog",
    "UtilitiesView",
    "UtilityCardWidget",
    "MemoryCleanerView",
    "DiskCleanerView",
    "DeleteConfirmDialog",
    "MainWindow",
    "main",
]

def resolve_sidebar_tab_index(name: str) -> Optional[int]:
    """Return stacked_widget page index for a sidebar navigation item name."""
    norm_name = (name or "").upper().strip()
    if any(k in norm_name for k in ("УТИЛИТЫ", "UTILITIES")):
        return 1
    if any(k in norm_name for k in ("NOIRAMUSIC", "MP3-ПЛЕЕР", "ПЛЕЕР", "MUSIC")):
        return 9
    if "ОЧИСТКА RAM" in norm_name or "CLEAN RAM" in norm_name or re.search(r"\bRAM\b", norm_name):
        return 2
    if any(k in norm_name for k in ("ДИАЛОГ", "CHAT")):
        return 0
    if any(k in norm_name for k in ("ОЧИСТКА ДИСКА", "ДИСК", "CLEAN DISK")):
        return 3
    if any(k in norm_name for k in ("СПИСОК ДЕЛ", "TODO")):
        return 4
    if any(k in norm_name for k in ("СЦЕНАРИИ", "SCENARIOS")):
        return 5
    if any(k in norm_name for k in ("ИНТЕГРАЦИИ", "INTEGRATIONS")):
        return 7
    if any(k in norm_name for k in ("НАСТРОЙКИ", "SETTINGS")):
        return 6
    return None


class LazyTabPlaceholder(QWidget):
    """Лёгкая OLED-заглушка для отложенной (ленивой) инициализации тяжёлых вкладок."""

    def __init__(self, label: str = "Загрузка раздела...", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("LazyTabPlaceholder")
        self.setStyleSheet("background-color: #000000; border: none;")
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        lbl = QLabel(label)
        lbl.setStyleSheet("color: #71717A; font-size: 13px; background: transparent; border: none;")
        lay.addWidget(lbl)


class _AmbientWorkArea(QWidget):
    """Main workspace backdrop with subtle top radial wash over pure OLED black #000000."""

    def __init__(self, accent_hex: str = "#8B5CF6", parent=None):
        super().__init__(parent)
        self._accent = QColor(accent_hex)

    def set_accent_color(self, accent_hex: str) -> None:
        self._accent = QColor(accent_hex)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#000000"))
        w = max(1, self.width())
        cx = w / 2.0
        grad = QRadialGradient(QPointF(cx, 32.0), max(280.0, w * 0.55))
        c = QColor(self._accent)
        c.setAlpha(16)
        grad.setColorAt(0.0, c)
        grad.setColorAt(0.65, QColor(c.red(), c.green(), c.blue(), 5))
        grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(0, 0, w, min(320, self.height()), QBrush(grad))
        painter.end()


# -----------------------------------------------------------------------------
# Main Application Window
# -----------------------------------------------------------------------------
class MainWindow(QMainWindow):
    def __init__(self, splash_cb=None):
        super().__init__()
        self._splash_cb = splash_cb
        if callable(splash_cb):
            splash_cb(66, "Сборка ядра и диалога...", 2)
        self.settings_mgr = SettingsManager()
        self.action_engine = PCActionEngine()
        self.telemetry = TelemetryService()
        self.disk_analyzer = DiskAnalyzerService()
        self.ai_core = AssistantAICore(self.settings_mgr, self.action_engine, self.telemetry)
        self.todo_service = self.ai_core.todo_service
        self.scenario_manager = self.ai_core.scenario_manager
        self.config_mgr = global_config_mgr
        self.computer_name = self.config_mgr.get("computer_name", self.settings_mgr.get_computer_name())
        self.user_name = self.config_mgr.get("user_name", self.settings_mgr.get_user_name())
        self.toast = None
        self.worker = None
        self.sidebar_buttons = []
        self.sidebar_btn_registry = []
        self._overdrive_enabled = False
        self._optimizer_paused = False
        self._paused_by_lock = False
        self._wts_registered = False
        self._attached_image_path = ""
        self._top_procs_cache = ""
        self._top_procs_ts = 0.0
        self._top_procs_fetching = False
        self._last_pro_balance_toast_ts = 0.0
        self._credits_popup = None

        # Voice Hands-Free state (openWakeWord + Silero VAD + STT/TTS)
        self.voice_listener = None
        self.stt_worker = None
        self._retired_stt_workers = []
        self._pending_wake_wav = None
        self.tts_speaker = None
        self.tray_icon = None
        self._voice_state = "off"
        self._voice_state_detail = ""
        self._last_prompt_was_voice = False
        self._manual_listen_pending = False
        self._warned_missing_wakeword = False
        self._is_closing = False
        self._v21_eval_tick = 0

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setWindowTitle("NoiraLimai — Помощница для ПК v5.0")
        self.setAcceptDrops(True)
        ico_file = Path(__file__).resolve().parent / "nl_assistant.ico"
        if not ico_file.exists():
            ico_file = Path(__file__).resolve().parent / "im_assistant.ico"
        if not ico_file.exists():
            ico_file = Path(__file__).resolve().parent / "assistant.ico"
        if ico_file.exists():
            self.setWindowIcon(QIcon(str(ico_file)))
        self.resize(1140, 750)
        self.setMinimumSize(960, 640)

        self._build_ui()
        self._start_telemetry_timer()
        self._start_todo_timer()

        # Resizing grip at bottom-right corner
        self.size_grip = QSizeGrip(self)
        self.size_grip.setFixedSize(16, 16)
        self.size_grip.setStyleSheet("background: transparent;")

        # Фоновая проверка и регистрация актуального автозапуска Windows
        QTimer.singleShot(2000, self._ensure_autorun_registered)

        # Фоновый запуск и монитор событий Telegram-бота (DialogBridge)
        QTimer.singleShot(2500, self._check_telegram_bot_autostart)
        self._start_telegram_bot_bridge_watcher()

        # Фоновый монитор событий Discord-бота (двухсторонний мост)
        self._start_discord_bot_bridge_watcher()

        # Фоновый монитор входящей почты Gmail
        self._start_gmail_monitor()

        # Фоновый «Чёрный ящик» состояния ПК (снимки каждые 30 сек)
        if callable(getattr(self, "_splash_cb", None)):
            self._splash_cb(90, "Запуск датчиков и PCBlackboxLogger...", 3)
        self.pc_blackbox = None
        try:
            from pc_blackbox import PCBlackboxLogger
            self.pc_blackbox = PCBlackboxLogger()
            if self.pc_blackbox.start():
                global_event_hub.emit(
                    "noira",
                    "WARNING",
                    "Blackbox",
                    "Сохранён предсмертный снимок ПК перед прошлым внезапным выключением: logs/pc_blackbox/last_unexpected_shutdown.json",
                )
                QTimer.singleShot(
                    1600,
                    lambda: self._show_toast(
                        "Чёрный ящик ПК",
                        "Сохранён снимок состояния ПК перед прошлым внезапным выключением.",
                        SVG_ACTIVITY,
                    ) if hasattr(self, "_show_toast") else None,
                )
        except Exception:
            self.pc_blackbox = None

        # Фоновый Discord Rich Presence (NoiraMusic + режим ПК / OVERDRIVE)
        self.discord_rpc = None
        try:
            from discord_rpc_service import get_discord_rpc_manager
            self.discord_rpc = get_discord_rpc_manager()
            self.discord_rpc.start()
            ctrl = getattr(self, "music_player_ctrl", None)
            if ctrl is not None:
                ctrl.playback_status_changed.connect(lambda _s: self._push_music_to_discord_rpc())
                ctrl.current_track_meta_changed.connect(lambda _m: self._push_music_to_discord_rpc())
                ctrl.position_changed.connect(
                    lambda pos, dur: self.discord_rpc.update_music_position(pos, dur)
                    if getattr(self, "discord_rpc", None) is not None else None
                )
        except Exception:
            self.discord_rpc = None

        # Autonomous System Core: EventBus + Noira SDK PluginManager + AgentSwarm
        self.event_bus = None
        self.plugin_manager = None
        self.agent_swarm = None
        try:
            from core.event_bus import get_event_bus
            from core.plugin_manager import PluginManager
            from core.agent_swarm import AgentSwarm

            self.event_bus = get_event_bus()
            self.event_bus.subscribe("hud.notify", self._on_core_hud_notify)
            self.event_bus.subscribe("courier.send_text_request", self._on_canvas_send_bot)
            self.event_bus.subscribe("optimizer.pause_heavy_tasks", self._on_optimizer_pause)
            self.event_bus.subscribe("optimizer.resume_heavy_tasks", self._on_optimizer_resume)
            self.event_bus.subscribe("crash_detective.report_ready", self._on_crash_detective_report)
            self.event_bus.subscribe("pro_balance.throttled", self._on_pro_balance_throttled)
            app_ctx = {
                "event_bus": self.event_bus,
                "main_window": self,
                "pc_blackbox": self.pc_blackbox,
                "settings_mgr": self.settings_mgr,
                "action_engine": self.action_engine,
            }
            self.plugin_manager = PluginManager(self.event_bus, app_context=app_ctx, parent=self)
            self.plugin_manager.discover_and_load_all()
            self.agent_swarm = AgentSwarm(self.event_bus, pc_blackbox=self.pc_blackbox)
            self.agent_swarm.start()
            if getattr(self, "utilities_view", None) is not None:
                self.utilities_view.bind_sdk_services(
                    self.plugin_manager,
                    event_bus=self.event_bus,
                    agent_swarm=self.agent_swarm,
                )
            if getattr(self, "scenario_view", None) is not None:
                self.scenario_view.bind_canvas_context({
                    "event_bus": self.event_bus,
                    "action_engine": self.action_engine,
                    "music_ctrl": getattr(self, "music_player_ctrl", None),
                    "agent_swarm": self.agent_swarm,
                    "tts_callback": lambda txt: self._speak_assistant_reply(txt) if hasattr(self, "_speak_assistant_reply") else None,
                })
            # Если в data/canvas_scenarios.json есть активный сценарий — подгрузим наблюдатели после показа окна
            QTimer.singleShot(1500, self._maybe_autoload_active_canvas_scenarios)
        except Exception as exc:
            global_event_hub.emit("noira", "WARNING", "SystemCore", f"SDK init fallback: {exc}")

        # Фоновый автозапуск Discord-бота (если включен в настройках)
        QTimer.singleShot(3000, self._check_discord_bot_autostart)

        # Проверка работоспособности активного ИИ-движка (Limai / Gemini) и обновление индикатора в шапке
        self._gemini_probe_worker = None
        self._gemini_pill_state = "checking"
        self._last_gemini_probe_ts = 0.0
        self._last_gemini_probe_key = ""
        self._active_ai_engine = self.settings_mgr.get_ai_settings().get("ai_engine", "gemini")
        self._sync_ai_engine_toggle_ui()
        if self._active_ai_engine == "limai":
            self._refresh_limai_pill()
        elif self._active_ai_engine == "gemini_web":
            self._refresh_gemini_web_pill()
        else:
            self._refresh_gemini_pill_initial()
            QTimer.singleShot(450, lambda: self._check_gemini_health_async(force=True))

        self._gemini_health_timer = QTimer(self)
        self._gemini_health_timer.setInterval(180_000)
        self._gemini_health_timer.timeout.connect(self._on_health_timer_tick)
        self._gemini_health_timer.start()

        # Контролируемая сборка циклического мусора строго на главном Qt-потоке
        # (защита от 0xc0000005 в python314.dll + 0xb2a37 при автозапуске GC из фоновых потоков!)
        self._safe_gc_ticks = 0
        self._safe_gc_timer = QTimer(self)
        self._safe_gc_timer.setInterval(30_000)
        self._safe_gc_timer.timeout.connect(self._run_safe_main_thread_gc)
        self._safe_gc_timer.start()

        # Инициализация системного трея и голосового режима (Hands-Free по настройке)
        self._init_voice_pipeline()

        # Фоновый запуск кольцевого буфера клипов (если включён в настройках v2.1)
        QTimer.singleShot(2200, self._sync_clip_buffer_from_settings)

        # Secret Overdrive shortcut (Ctrl + Shift + Alt + O / Щ)
        self._overdrive_shortcut = QShortcut(QKeySequence("Ctrl+Shift+Alt+O"), self)
        self._overdrive_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self._overdrive_shortcut.activated.connect(self._toggle_overdrive_mode)
        self._overdrive_shortcut_ru = QShortcut(QKeySequence("Ctrl+Shift+Alt+Щ"), self)
        self._overdrive_shortcut_ru.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self._overdrive_shortcut_ru.activated.connect(self._toggle_overdrive_mode)

        # Universal Drop-Zone manual toggle (Ctrl+Shift+D / В)
        self._dropzone_shortcut = QShortcut(QKeySequence("Ctrl+Shift+D"), self)
        self._dropzone_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self._dropzone_shortcut.activated.connect(
            lambda: self.event_bus.publish("drop_zone.toggle", {}) if getattr(self, "event_bus", None) is not None else None
        )
        self._dropzone_shortcut_ru = QShortcut(QKeySequence("Ctrl+Shift+В"), self)
        self._dropzone_shortcut_ru.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self._dropzone_shortcut_ru.activated.connect(
            lambda: self.event_bus.publish("drop_zone.toggle", {}) if getattr(self, "event_bus", None) is not None else None
        )

        # v3.1/v3.2: восстановление истории чата, HUD и регистрация глобальных хоткеев Ctrl+Alt+Space / Ctrl+Alt+H
        self._hotkey_registered = False
        self._hotkey_id = 0x4E4C
        self._hud_hotkey_registered = False
        self._hud_hotkey_id = 0x4E49
        self._last_submitted_prompt = ""
        self._last_hud_command_pending = False
        self.hud_widget: Optional[FloatingHudWidget] = None
        if callable(getattr(self, "_splash_cb", None)):
            self._splash_cb(95, "Завершение инициализации и HUD...", 3)
        self._load_chat_history()
        QTimer.singleShot(500, self._register_global_hotkey)
        QTimer.singleShot(850, self._restore_hud_if_enabled)
        QTimer.singleShot(900, self._validate_yandex_music_startup)

    def _run_safe_main_thread_gc(self) -> None:
        if getattr(self, "_is_closing", False):
            return
        try:
            import gc as _gc
            self._safe_gc_ticks = getattr(self, "_safe_gc_ticks", 0) + 1
            if self._safe_gc_ticks % 6 == 0:
                _gc.collect(2)
            else:
                _gc.collect(1)
        except Exception:
            pass

    def _validate_yandex_music_startup(self):
        if getattr(self, "_is_closing", False):
            return
        svc = getattr(self, "yandex_music_service", None)
        if svc is not None:
            try:
                svc.validate_token_async()
            except RuntimeError:
                pass

    def _ensure_autorun_registered(self):
        try:
            from add_to_autorun import configure_autorun
            configure_autorun()
            emit_event("noira", "INFO", "Autorun", "Проверка автозапуска Windows выполнена")
        except Exception as exc:
            emit_error("noira", "Autorun", "Ошибка проверки автозапуска Windows", exc=exc)

    def _check_telegram_bot_autostart(self):
        try:
            from telegram_bot_service import global_tg_bot_service
            from integrations_manager import global_integrations_mgr
            tg_bot_cfg = global_integrations_mgr.get_telegram_bot()
            if not tg_bot_cfg.get("user_stopped", False) and tg_bot_cfg.get("autostart_with_app", True):
                if not global_tg_bot_service.is_running():
                    emit_event("telegram", "INFO", "TelegramAutostart", "Автозапуск фонового Telegram-бота...")
                    ok, msg = global_tg_bot_service.start_bot()
                    if ok:
                        emit_event("telegram", "SUCCESS", "TelegramAutostart", "Telegram-бот запущен в фоне", msg)
                        self.show_toast("Telegram-бот запущен", "Фоновый бот управления ПК готов к работе.", SVG_BOT)
                    else:
                        emit_event("telegram", "WARNING", "TelegramAutostart", "Не удалось запустить Telegram-бот", msg)
        except Exception as exc:
            emit_error("telegram", "TelegramAutostart", "Исключение при автозапуске Telegram-бота", exc=exc)

    def _check_discord_bot_autostart(self):
        try:
            from discord_service import global_discord_service
            from integrations_manager import global_integrations_mgr
            dc_cfg = global_integrations_mgr.get_discord()
            if dc_cfg.get("enabled", False) and dc_cfg.get("autostart", False):
                token = dc_cfg.get("token_or_webhook", "").strip()
                if token and not global_discord_service.is_running():
                    emit_event("discord", "INFO", "DiscordAutostart", "Автозапуск фонового Discord-бота...")
                    ok, msg = global_discord_service.start_bot()
                    if ok:
                        emit_event("discord", "SUCCESS", "DiscordAutostart", "Discord-бот запущен в фоне", msg)
                        self.show_toast("Discord-бот запущен", "Фоновый Discord-бот (музыка и стрим) готов к работе.", SVG_DISCORD)
                    else:
                        emit_event("discord", "WARNING", "DiscordAutostart", "Не удалось запустить Discord-бот", msg)
        except Exception as exc:
            emit_error("discord", "DiscordAutostart", "Исключение при автозапуске Discord-бота", exc=exc)

    def _start_discord_bot_bridge_watcher(self):
        self._discord_bridge_timer = QTimer(self)
        self._discord_bridge_timer.setInterval(600)
        self._discord_bridge_timer.timeout.connect(self._poll_discord_bot_bridge)
        self._discord_bridge_timer.start()

    def _poll_discord_bot_bridge(self):
        try:
            from discord_service import global_discord_service
            events = global_discord_service.get_pending_incoming_events()
            for ev in events:
                emit_event(
                    "discord",
                    "INFO",
                    "DiscordBridge",
                    f"Входящее событие ({ev.get('type', 'event')}): {ev.get('author', '?')}",
                    ev.get("content", "")[:140],
                )
                self._handle_incoming_discord_event(ev)
                content = str(ev.get("content") or "").strip()
                if content.startswith("/") and getattr(self, "event_bus", None) is not None:
                    parts = content.split(None, 1)
                    self.event_bus.publish("bot.command", {
                        "command": parts[0].lower(),
                        "args": parts[1] if len(parts) > 1 else "",
                        "source": "discord",
                    })
        except Exception as exc:
            emit_error("discord", "DiscordBridge", "Ошибка чтения входящего моста Discord", exc=exc)

    def _handle_incoming_discord_event(self, ev: dict):
        """Обрабатывает входящее событие из Discord (сообщение, команда или AI-ответ)."""
        ev_type = ev.get("type", "")
        author = ev.get("author", "Пользователь")
        ch_name = ev.get("channel_name", "чат")
        content = ev.get("content", "").strip()
        reply = ev.get("reply", "")

        # 1. Показываем всплывающее уведомление (Toast)
        if ev_type == "discord_to_telegram":
            self.show_toast(
                f"Discord -> Telegram (#{ch_name})",
                f"{author}: {content[:60]}",
                SVG_DISCORD
            )
        elif ev_type in ("ai_chat", "say"):
            self.show_toast(
                f"Discord (#{ch_name})",
                f"{author}: {content[:60]}",
                SVG_DISCORD
            )
        elif ev_type == "command":
            self.show_toast(
                f"Discord команда (#{ch_name})",
                f"{author}: {content[:60]}",
                SVG_DISCORD
            )

        # 2. Добавляем карточки в чат диалога NoiraLimai
        if content:
            card_prefix = "[Discord -> Telegram]" if ev_type == "discord_to_telegram" else f"[{author} в Discord #{ch_name}]"
            user_card = UserMessageCard(f"{card_prefix}:\n{content}", accent_hex=self._accent_color())
            if hasattr(self, "chat_vbox") and self.chat_vbox is not None:
                self.chat_vbox.addWidget(user_card)
                if reply:
                    ai_card = AIMessageCard(reply, intent="DISCORD", accent_hex=self._accent_color())
                    self.chat_vbox.addWidget(ai_card)
                self._update_chat_empty_state()
                self._scroll_to_bottom()

    def _start_telegram_bot_bridge_watcher(self):
        self._bridge_timer = QTimer(self)
        self._bridge_timer.setInterval(500)
        self._bridge_timer.timeout.connect(self._poll_telegram_bot_bridge)
        self._bridge_timer.start()

    def _poll_telegram_bot_bridge(self):
        try:
            # 1. Принимаем входящие команды из Telegram и передаем в диалог NoiraLimai
            self._process_incoming_telegram_bridge()

            from telegram_bot_service import global_tg_bot_service
            new_events = global_tg_bot_service.get_new_events()
            for ev in new_events:
                cmd = ev.get("command", "")
                if cmd == "download_incoming_file" and getattr(self, "event_bus", None) is not None:
                    ev_data = ev.get("payload") or ev.get("data") or ev
                    self.event_bus.publish(
                        "courier.file_received",
                        {
                            "saved_to": str(ev_data.get("saved_to") or ""),
                            "url": str(ev_data.get("url") or ""),
                        },
                    )
                if cmd and cmd != "access_requested":
                    self.show_toast(
                        "Telegram-управление",
                        f"Выполнена команда: {cmd}",
                        SVG_BOT
                    )

            # Фоновый watchdog: держит бота активным 24/7 без необходимости открывать консоль
            self._tg_bot_watchdog_ticks = getattr(self, "_tg_bot_watchdog_ticks", 0) + 1
            if self._tg_bot_watchdog_ticks >= 20:  # каждые 10 секунд (20 * 500мс)
                self._tg_bot_watchdog_ticks = 0
                from integrations_manager import global_integrations_mgr
                tg_bot_cfg = global_integrations_mgr.get_telegram_bot()
                if not tg_bot_cfg.get("user_stopped", False) and not getattr(global_tg_bot_service, "_user_manually_stopped", False) and tg_bot_cfg.get("autostart_with_app", True) and global_tg_bot_service.is_bot_session_present() and global_tg_bot_service.get_master_password():
                    if not global_tg_bot_service.is_running():
                        ok, _ = global_tg_bot_service.start_bot()
                        if ok:
                            if hasattr(self, "integrations_view") and self.integrations_view is not None:
                                self.integrations_view._update_tg_bot_status()
        except Exception:
            pass

    def _process_incoming_telegram_bridge(self):
        """Проверяет tg_incoming.json и передает команды в диалог приложения."""
        try:
            from telegram_bot_service import TGBOT_DIR
            req_file = TGBOT_DIR / "tg_incoming.json"
            if not req_file.exists():
                return
            raw = req_file.read_text(encoding="utf-8").strip()
            if not raw:
                return
            requests = json.loads(raw)
            if isinstance(requests, dict):
                requests = [requests]
            if not isinstance(requests, list) or not requests:
                return

            pending = [r for r in requests if r.get("status") == "pending"]
            if not pending:
                return

            req = pending[0]
            remaining = [r for r in requests if r.get("id") != req.get("id")]
            req_file.write_text(json.dumps(remaining, ensure_ascii=False, indent=2), encoding="utf-8")

            self._execute_remote_telegram_command(req)
        except Exception:
            pass

    def _execute_remote_telegram_command(self, req: dict):
        """Передает сообщение в диалог NoiraLimai, выполняет команду и отправляет ответ в Telegram."""
        text = req.get("text", "").strip()
        if not text:
            return
        if text.startswith("/"):
            if getattr(self, "event_bus", None) is not None:
                parts = text.split(None, 1)
                self.event_bus.publish("bot.command", {
                    "command": parts[0].lower(),
                    "args": parts[1] if len(parts) > 1 else "",
                    "source": "telegram",
                })
            cmd_head = text.split(None, 1)[0].lower()
            emit_event(
                "telegram",
                "INFO",
                "TelegramRemote",
                f"Slash-команда {cmd_head} передана только в сценарии (не отправлена как команда ПК/ИИ)",
                text[:120],
            )
            try:
                from telegram_bot_service import TGBOT_DIR
                from datetime import datetime as dt_cls
                resp_file = TGBOT_DIR / "tg_responses.json"
                responses = []
                if resp_file.exists():
                    try:
                        responses = json.loads(resp_file.read_text(encoding="utf-8"))
                    except Exception:
                        responses = []
                responses.append({
                    "req_id": req.get("id"),
                    "chat_id": req.get("chat_id"),
                    "reply_text": f"Сценарий по команде {cmd_head} запущен.",
                    "media_path": None,
                    "timestamp": dt_cls.now().strftime("%Y-%m-%d %H:%M:%S"),
                })
                resp_file.write_text(json.dumps(responses, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass
            return

        sender = req.get("sender_username") or req.get("sender_name") or "Telegram"

        # Переключаемся на вкладку «Диалог», если открыты другие вкладки
        if hasattr(self, "stacked_widget") and hasattr(self, "chat_view_container"):
            if self.stacked_widget.currentWidget() != self.chat_view_container:
                self.stacked_widget.setCurrentWidget(self.chat_view_container)

        # 1. Добавляем карточку пользователя в чат диалога NoiraLimai
        user_card = UserMessageCard(f"[{sender} в Telegram]:\n{text}", accent_hex=self._accent_color())
        self.chat_vbox.addWidget(user_card)
        self._update_chat_empty_state()
        self._scroll_to_bottom()

        # 2. Добавляем карточку индикатора набора
        typing_card = TypingIndicatorCard(accent_hex=self._accent_color())
        self.chat_vbox.addWidget(typing_card)
        self._scroll_to_bottom()

        worker = TelegramRemoteWorker(text, self.ai_core)

        def on_done(res: dict):
            # Удаляем индикатор набора
            try:
                self.chat_vbox.removeWidget(typing_card)
                typing_card.deleteLater()
            except Exception:
                pass

            reply_text = res.get("text", "") or "Команда выполнена."
            intent = res.get("intent", "OFFLINE")
            act_res = res.get("action_result")
            media_path = res.get("media_path") or (act_res.get("file_path") if isinstance(act_res, dict) else None)

            # Добавляем карточку ответа NoiraLimai в диалог
            ai_card = AIMessageCard(reply_text, intent=intent, accent_hex=self._accent_color())
            ai_card.speak_requested.connect(lambda txt: self._start_tts_reply(txt, force=True))
            self.chat_vbox.addWidget(ai_card)
            self._update_chat_empty_state()
            self._scroll_to_bottom()

            # Обновляем To-Do или интерфейс, если создана задача
            if hasattr(self, "todo_view"):
                self.todo_view.refresh_view()

            # Записываем ответ для Telegram-бота
            from telegram_bot_service import TGBOT_DIR, global_tg_bot_service
            resp_file = TGBOT_DIR / "tg_responses.json"
            responses = []
            if resp_file.exists():
                try:
                    responses = json.loads(resp_file.read_text(encoding="utf-8"))
                except Exception:
                    responses = []

            from datetime import datetime as dt_cls
            responses.append({
                "req_id": req.get("id"),
                "chat_id": req.get("chat_id"),
                "reply_text": reply_text,
                "media_path": media_path,
                "status": "completed",
                "timestamp": dt_cls.now().isoformat()
            })
            try:
                resp_file.write_text(json.dumps(responses, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass

            # Записываем в журнал интеграций
            global_tg_bot_service.log_executed_command(text, status="completed")

            if hasattr(self, "_tg_remote_workers") and worker in self._tg_remote_workers:
                try:
                    self._tg_remote_workers.remove(worker)
                except ValueError:
                    pass

        worker.finished_with_result.connect(on_done)
        if not hasattr(self, "_tg_remote_workers"):
            self._tg_remote_workers = []
        self._tg_remote_workers.append(worker)
        worker.start()

    def _start_gmail_monitor(self):
        """Запускает или перезапускает фоновый таймер проверки почты Gmail."""
        try:
            from integrations_manager import global_integrations_mgr
            gm_cfg = global_integrations_mgr.get_gmail(reload_from_disk=True)
            enabled = bool(gm_cfg.get("enabled", False))
            interval_min = int(gm_cfg.get("check_interval_min", 2))

            if not hasattr(self, "_gmail_timer") or self._gmail_timer is None:
                self._gmail_timer = QTimer(self)
                self._gmail_timer.timeout.connect(self._check_gmail_tick)

            self._gmail_timer.stop()
            if enabled:
                ms = max(interval_min, 1) * 60 * 1000
                self._gmail_timer.setInterval(ms)
                self._gmail_timer.start()
                # Первичная проверка через 4 секунды после старта/сохранения
                QTimer.singleShot(4000, self._check_gmail_tick)
        except Exception:
            pass

    def _check_gmail_tick(self):
        """Выполняет периодическую проверку ящика Gmail в фоновом потоке."""
        try:
            from integrations_manager import global_integrations_mgr
            from gmail_service import GmailCheckWorker, load_seen_message_ids

            gm_cfg = global_integrations_mgr.get_gmail(reload_from_disk=True)
            if not gm_cfg.get("enabled", False):
                return

            email_addr = gm_cfg.get("email", "").strip()
            app_pass = gm_cfg.get("app_password", "").strip()
            if not email_addr or not app_pass:
                return

            if hasattr(self, "_bg_gmail_worker") and self._bg_gmail_worker is not None:
                if self._bg_gmail_worker.isRunning():
                    return

            seen = load_seen_message_ids()
            self._bg_gmail_worker = GmailCheckWorker(email_addr, app_pass, seen)
            self._bg_gmail_worker.new_emails_found.connect(self._on_gmail_new_emails)
            self._bg_gmail_worker.start()
        except Exception:
            pass

    def _on_gmail_new_emails(self, new_emails: list):
        """Обрабатывает входящие письма: выводит в диалог NoiraLimai и отправляет в Telegram юзеру-хозяину бота."""
        try:
            from integrations_manager import global_integrations_mgr
            from gmail_service import notify_telegram_owner, play_gmail_notification_sound

            from shared import read_env_var

            gm_cfg = global_integrations_mgr.get_gmail()
            notify_dialog = bool(gm_cfg.get("notify_dialog", True))
            notify_tg = bool(gm_cfg.get("notify_telegram", True))
            sound_enabled = bool(gm_cfg.get("sound_enabled", True))
            owner_username = gm_cfg.get("owner_username", "")
            raw_chat_id = gm_cfg.get("owner_chat_id") or read_env_var("TELEGRAM_OWNER_ID", "0")
            try:
                owner_chat_id = int(raw_chat_id)
            except (TypeError, ValueError):
                owner_chat_id = 0

            for em in new_emails:
                # 1. Вывод карточки письма в диалог NoiraLimai
                if notify_dialog:
                    card_text = (
                        f"**Новое письмо в Gmail**\n\n"
                        f"**От:** {em.sender_name} (`{em.sender_email}`)\n"
                        f"**Тема:** {em.subject}\n"
                        f"**Время:** {em.date_str}\n\n"
                        f"**Краткое содержание:**\n"
                        f"{em.snippet}"
                    )
                    ai_card = AIMessageCard(card_text, intent="OFFLINE", accent_hex=self._accent_color())
                    self.chat_vbox.addWidget(ai_card)
                    self._update_chat_empty_state()
                    self._scroll_to_bottom()
                    self.show_toast("Новое письмо Gmail", f"{em.sender_name}: {em.subject}", SVG_GMAIL)

                # 2. Звуковой сигнал
                if sound_enabled:
                    play_gmail_notification_sound()

                # 3. Отправка уведомления в Telegram юзеру-хозяину бота
                if notify_tg:
                    notify_telegram_owner(em, owner_username=owner_username, owner_chat_id=owner_chat_id)
        except Exception:
            pass

    def _on_gmail_status_report(self, text: str):
        """Отображает отчет о ручной проверке почты в чате диалога."""
        try:
            ai_card = AIMessageCard(text, intent="OFFLINE", accent_hex=self._accent_color())
            self.chat_vbox.addWidget(ai_card)
            self._update_chat_empty_state()
            self._scroll_to_bottom()
        except Exception:
            pass

    def resizeEvent(self, event: QtGui.QResizeEvent):
        super().resizeEvent(event)
        if hasattr(self, "size_grip"):
            self.size_grip.move(self.width() - 16, self.height() - 16)

    def changeEvent(self, event: QtCore.QEvent):
        if event.type() == QtCore.QEvent.WindowStateChange:
            is_max = self.isMaximized()
            if hasattr(self, "custom_titlebar") and hasattr(self.custom_titlebar, "sync_maximize_icon"):
                self.custom_titlebar.sync_maximize_icon(is_max)
            if hasattr(self, "size_grip"):
                self.size_grip.setVisible(not is_max)
        super().changeEvent(event)

    def closeEvent(self, event: QtGui.QCloseEvent):
        self._is_closing = True
        self._unregister_global_hotkey()
        if getattr(self, "_wts_registered", False) and os.name == "nt":
            try:
                hwnd = int(self.winId())
                if hwnd:
                    ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification(hwnd)
            except Exception:
                pass
            self._wts_registered = False
        if getattr(self, "_safe_gc_timer", None) is not None:
            try:
                self._safe_gc_timer.stop()
            except Exception:
                pass
        if getattr(self, "_beat_sync_timer", None) is not None:
            try:
                self._beat_sync_timer.stop()
            except Exception:
                pass
        if getattr(self, "hud_widget", None) is not None:
            try:
                self.hud_widget.close()
            except Exception:
                pass
        for t_attr in ("telemetry_timer", "todo_timer", "_gemini_health_timer"):
            t_obj = getattr(self, t_attr, None)
            if t_obj is not None:
                try:
                    t_obj.stop()
                except Exception:
                    pass
        if getattr(self, "settings_view", None) is not None:
            for st_obj in (
                getattr(self.settings_view, "ram_timer", None),
                getattr(getattr(self.settings_view, "live_console", None), "_tail_timer", None),
                getattr(getattr(self.settings_view, "live_console", None), "_status_timer", None),
            ):
                if st_obj is not None:
                    try:
                        st_obj.stop()
                    except Exception:
                        pass
        self._stop_voice_listener()
        if getattr(self, "tts_speaker", None) and self.tts_speaker.isRunning():
            self.tts_speaker.stop_speaking()
            self.tts_speaker.wait(1200)
        global_xtts_client.stop_worker()
        try:
            from shared.gemini_web_bridge import global_gemini_web_bridge
            global_gemini_web_bridge.shutdown()
        except Exception:
            pass
        try:
            global_clip_recorder.stop_buffer()
        except Exception:
            pass
        if getattr(self, "agent_swarm", None) is not None:
            try:
                self.agent_swarm.stop()
            except Exception:
                pass
        if getattr(self, "scenario_view", None) is not None and hasattr(self.scenario_view, "shutdown"):
            try:
                self.scenario_view.shutdown()
            except Exception:
                pass
        if getattr(self, "plugin_manager", None) is not None:
            try:
                self.plugin_manager.shutdown()
            except Exception:
                pass
        if getattr(self, "music_player_view", None) is not None:
            try:
                self.music_player_view.shutdown()
            except Exception:
                pass
        elif getattr(self, "music_player_ctrl", None) is not None:
            try:
                self.music_player_ctrl.shutdown()
            except Exception:
                pass
        if getattr(self, "yandex_music_service", None) is not None:
            try:
                self.yandex_music_service.shutdown(2000)
            except Exception:
                pass
        if getattr(self, "pc_blackbox", None) is not None:
            try:
                self.pc_blackbox.stop()
            except Exception:
                pass
        if getattr(self, "global_mini_player", None) is not None:
            try:
                self.global_mini_player.shutdown()
            except Exception:
                pass
        if getattr(self, "_music_dialog_ctrl", None) is not None:
            try:
                self._music_dialog_ctrl.shutdown()
            except Exception:
                pass
        if getattr(self, "discord_rpc", None) is not None:
            try:
                self.discord_rpc.shutdown()
            except Exception:
                pass
        if getattr(self, "tray_icon", None):
            self.tray_icon.hide()
        super().closeEvent(event)

    def _build_ui(self):
        central_widget = QWidget()
        central_widget.setObjectName("CentralWidget")
        self.setCentralWidget(central_widget)

        window_vbox = QVBoxLayout(central_widget)
        window_vbox.setContentsMargins(0, 0, 0, 0)
        window_vbox.setSpacing(0)

        # 0. Custom Title Bar (Pure Black #000000)
        self.custom_titlebar = CustomTitleBar(self)
        window_vbox.addWidget(self.custom_titlebar)

        # Body container (Sidebar + Main Work Area)
        body_widget = QWidget()
        body_layout = QHBoxLayout(body_widget)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        # 1. Left Sidebar
        sidebar = self._build_sidebar()
        body_layout.addWidget(sidebar)

        # 2. Right Main Work Area (Pure OLED black + subtle radial top wash)
        self.main_work_area = _AmbientWorkArea(accent_hex=self._accent_color())
        main_layout = QVBoxLayout(self.main_work_area)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # 2.1 Header
        header = self._build_header()
        main_layout.addWidget(header)

        # Dedicated 1px hairline under Header
        header_sep = QFrame()
        header_sep.setFixedHeight(1)
        header_sep.setStyleSheet("background-color: #141418; border: none;")
        main_layout.addWidget(header_sep)

        # 2.2 Stacked Widget with 60 FPS transitions
        self.stacked_widget = AnimatedStackedWidget()

        # Page 0: Chat View (Persistent Ambient Particles + Empty State / Transparent Scroll Feed + Input Dock)
        class _DialogTabContainer(QWidget):
            def __init__(self, particles_w: QWidget, parent: Optional[QWidget] = None):
                super().__init__(parent)
                self._particles_w = particles_w
                self.setStyleSheet("background: transparent;")

            def resizeEvent(self, event):
                super().resizeEvent(event)
                if self._particles_w is not None:
                    self._particles_w.setGeometry(self.rect())
                    self._particles_w.lower()

        self.dialog_particles = AmbientParticlesWidget(accent_hex=self._accent_color())
        chat_page = _DialogTabContainer(self.dialog_particles)
        self.dialog_particles.setParent(chat_page)
        self.dialog_particles.setGeometry(chat_page.rect())
        self.dialog_particles.lower()
        self.chat_view_container = chat_page
        chat_page_layout = QVBoxLayout(chat_page)
        chat_page_layout.setContentsMargins(0, 0, 0, 0)
        chat_page_layout.setSpacing(0)

        self.chat_feed_stack = AnimatedStackedWidget()
        self.chat_feed_stack.setStyleSheet("background: transparent;")
        self.chat_feed_stack.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.empty_state_widget = ChatEmptyStateWidget(accent_hex=self._accent_color(), parent=chat_page)
        self.empty_state_widget.action_triggered.connect(self._on_empty_state_action)
        if hasattr(self.empty_state_widget, "core_widget"):
            self.empty_state_widget.core_widget.clicked.connect(self._on_black_hole_clicked)
        self.chat_feed_stack.addWidget(self.empty_state_widget)

        self.chat_scroll = SmoothScrollArea()
        self.chat_scroll.setObjectName("ChatScrollArea")
        self.chat_scroll.setWidgetResizable(True)
        self.chat_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.chat_scroll.setStyleSheet("QScrollArea#ChatScrollArea { background: transparent; border: none; }")
        self.chat_scroll.viewport().setAutoFillBackground(False)
        self.chat_scroll.viewport().setStyleSheet("background: transparent;")

        self.chat_container = QWidget()
        self.chat_container.setObjectName("ChatContainerWidget")
        self.chat_container.setStyleSheet("QWidget#ChatContainerWidget { background: transparent; }")
        self.chat_container.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.chat_vbox = QVBoxLayout(self.chat_container)
        self.chat_vbox.setContentsMargins(32, 20, 32, 20)
        self.chat_vbox.setSpacing(14)
        self.chat_vbox.setAlignment(Qt.AlignTop)

        self.chat_scroll.setWidget(self.chat_container)
        self.chat_feed_stack.addWidget(self.chat_scroll)
        chat_page_layout.addWidget(self.chat_feed_stack, 1)

        input_bar = self._build_input_bar()
        chat_page_layout.addWidget(input_bar)

        self.stacked_widget.addWidget(chat_page)

        # Лёгкие менеджеры и фоновые сервисы (создаются сразу, даже если вкладки ещё ленивые)
        self.utilities_mgr = UtilitiesManager()
        self.integrations_mgr = global_integrations_mgr
        self.yandex_music_service = YandexMusicService(parent=self)
        self.music_player_ctrl = get_global_local_player()
        self.music_player_ctrl.set_yandex_service(self.yandex_music_service)
        self.music_player_ctrl.set_volume(self.settings_mgr.get_mp3_volume())

        self.utilities_view = None
        self.scenario_view = None
        self.settings_view = None
        self.integrations_view = None
        self.noira_music_view = None
        self.music_player_view = None
        self._lazy_tab_builders = {
            1: self._build_utilities_tab,
            5: self._build_scenario_tab,
            6: self._build_settings_tab,
            7: self._build_integrations_tab,
            9: self._build_music_tab,
        }
        self._lazy_tabs_loaded = set()

        # Page 1: Utilities View (Lazy)
        self.stacked_widget.addWidget(LazyTabPlaceholder("Загрузка утилит...", self))

        # Page 2: Memory Cleaner View
        self.memory_view = MemoryCleanerView(self.action_engine, self)
        self.memory_view.back_to_chat_requested.connect(self._switch_to_chat)
        self.memory_view.toast_requested.connect(self.show_toast)
        self.stacked_widget.addWidget(self.memory_view)

        # Page 3: Disk Cleaner View
        self.disk_view = DiskCleanerView(self.disk_analyzer, self)
        self.disk_view.back_to_chat_requested.connect(self._switch_to_chat)
        self.disk_view.toast_requested.connect(self.show_toast)
        self.stacked_widget.addWidget(self.disk_view)

        # Page 4: Todo View
        self.todo_view = TodoListView(self.todo_service, self)
        self.todo_view.timer_updated.connect(
            lambda r, t, run: self.hud_widget.set_focus_timer(r, t, run) if getattr(self, "hud_widget", None) is not None else None
        )
        self.todo_view.back_to_chat_requested.connect(self._switch_to_chat)
        self.todo_view.toast_requested.connect(self.show_toast)
        self.stacked_widget.addWidget(self.todo_view)

        # Page 5: Scenario View (Lazy)
        self.stacked_widget.addWidget(LazyTabPlaceholder("Загрузка сценариев...", self))

        # Page 6: Settings View (Lazy)
        self.stacked_widget.addWidget(LazyTabPlaceholder("Загрузка настроек...", self))

        # Page 7: Integrations View (Lazy)
        self.stacked_widget.addWidget(LazyTabPlaceholder("Загрузка интеграций...", self))

        # Page 8: Reserved empty slot (keeps NoiraMusic=9 index stable)
        self._removed_automation_placeholder = QWidget(self)
        self.stacked_widget.addWidget(self._removed_automation_placeholder)

        # Page 9: NoiraMusic (Lazy UI, controller already live!)
        self.stacked_widget.addWidget(LazyTabPlaceholder("Загрузка NoiraMusic...", self))

        main_layout.addWidget(self.stacked_widget, 1)

        # Глобальный нижний слот для мини-плеера (показывается на вкладках кроме «Диалог» и «NoiraMusic»)
        self._global_mini_slot_wrap = QWidget(self.main_work_area)
        self._global_mini_slot_wrap.setStyleSheet("background: transparent;")
        self._global_mini_slot = QVBoxLayout(self._global_mini_slot_wrap)
        self._global_mini_slot.setContentsMargins(20, 4, 20, 12)
        self._global_mini_slot.setSpacing(0)
        self._global_mini_slot_wrap.setVisible(False)
        main_layout.addWidget(self._global_mini_slot_wrap)

        # Компактный OLED мини-плеер NoiraMusic + диалоговый NL-контроллер
        from global_mini_player import GlobalMiniPlayerBar
        from noira_music_dialog_bridge import NoiraMusicDialogController
        self.global_mini_player = GlobalMiniPlayerBar(controller=self.music_player_ctrl, parent=self.main_work_area)
        self.global_mini_player.open_music_requested.connect(lambda: self._switch_tab(9))
        self.global_mini_player.visibility_changed.connect(self._on_mini_player_visibility_changed)
        self._current_main_tab_idx = 0
        self._music_dialog_ctrl = NoiraMusicDialogController(
            ctrl_getter=lambda: getattr(self, "music_player_ctrl", None),
            on_async_reply=self._post_music_dialog_reply,
            parent=self,
        )
        self._sync_mini_player_slot(0)

        body_layout.addWidget(self.main_work_area, 1)
        window_vbox.addWidget(body_widget, 1)
        QTimer.singleShot(0, self._update_chat_empty_state)

    # -------------------------------------------------------------------------
    # Lazy Tab Builders (preserves stacked_widget indices 0..9)
    # -------------------------------------------------------------------------
    def _ensure_tab_loaded(self, index: int) -> Optional[QWidget]:
        builders = getattr(self, "_lazy_tab_builders", None)
        if not builders or index not in builders:
            return self.stacked_widget.widget(index) if hasattr(self, "stacked_widget") else None
        if index in self._lazy_tabs_loaded:
            return self.stacked_widget.widget(index)
        builder = builders[index]
        real_widget = builder()
        old_widget = self.stacked_widget.widget(index)
        was_current = self.stacked_widget.currentIndex() == index
        if old_widget is not None:
            self.stacked_widget.removeWidget(old_widget)
            old_widget.deleteLater()
        self.stacked_widget.insertWidget(index, real_widget)
        if was_current:
            self.stacked_widget.setCurrentIndex(index)
        self._lazy_tabs_loaded.add(index)
        return real_widget

    def _build_utilities_tab(self) -> QWidget:
        view = UtilitiesView(self.utilities_mgr, self, defer_refresh=True)
        view.back_to_chat_requested.connect(self._switch_to_chat)
        view.toast_requested.connect(self.show_toast)
        view.send_youtube_mp3_to_player.connect(
            lambda files: (
                self._ensure_tab_loaded(9),
                self.music_player_view.add_external_files(files) if getattr(self, "music_player_view", None) is not None else None,
            )
        )
        if getattr(self, "plugin_manager", None) is not None:
            view.bind_sdk_services(
                self.plugin_manager,
                event_bus=getattr(self, "event_bus", None),
                agent_swarm=getattr(self, "agent_swarm", None),
            )
        self.utilities_view = view
        return view

    def _build_scenario_tab(self) -> QWidget:
        view = ScenarioMainView(self.scenario_manager, self)
        view.back_to_chat_requested.connect(self._switch_to_chat)
        view.toast_requested.connect(self.show_toast)
        if getattr(self, "event_bus", None) is not None:
            view.bind_canvas_context({
                "event_bus": self.event_bus,
                "action_engine": self.action_engine,
                "music_ctrl": getattr(self, "music_player_ctrl", None),
                "agent_swarm": getattr(self, "agent_swarm", None),
                "tts_callback": lambda txt: self._speak_assistant_reply(txt) if hasattr(self, "_speak_assistant_reply") else None,
            })
        self.scenario_view = view
        return view

    def _build_settings_tab(self) -> QWidget:
        view = SettingsMainView(
            self.config_mgr,
            self,
            settings_mgr=self.settings_mgr,
            defer_device_scan=True,
        )
        view.back_to_chat_requested.connect(self._switch_to_chat)
        view.toast_requested.connect(self.show_toast)
        view.voice_settings_changed.connect(self._on_voice_settings_changed)
        view.tts_settings_changed.connect(self._on_tts_settings_changed)
        view.v21_automation_changed.connect(self._on_v21_automation_changed)
        view.ai_engine_changed.connect(lambda eng: self._set_active_ai_engine(eng, show_toast=False))
        self.settings_view = view
        return view

    def _build_integrations_tab(self) -> QWidget:
        view = IntegrationsMainView(self.integrations_mgr, self)
        view.back_to_chat_requested.connect(self._switch_to_chat)
        view.toast_requested.connect(self.show_toast)
        view.settings_saved.connect(self._start_gmail_monitor)
        view.settings_saved.connect(lambda: self._check_gemini_health_async(force=False))
        view.gemini_status_changed.connect(self._on_integrations_gemini_status)
        view.gemini_web_status_changed.connect(self._on_integrations_gemini_web_status)
        view.new_email_received.connect(lambda em: self._on_gmail_new_emails([em]))
        view.manual_check_report.connect(self._on_gmail_status_report)
        self.integrations_view = view
        return view

    def _build_music_tab(self) -> QWidget:
        view = NoiraMusicView(controller=self.music_player_ctrl, parent=self)
        view.back_to_chat_requested.connect(self._switch_to_chat)
        view.toast_requested.connect(self.show_toast)
        self.noira_music_view = view
        self.music_player_view = view
        hud = getattr(self, "hud_widget", None)
        if hud is not None and getattr(view, "lyrics_engine", None) is not None:
            try:
                hud.bind_lyrics_engine(view.lyrics_engine)
            except Exception:
                pass
        return view

    def _maybe_autoload_active_canvas_scenarios(self) -> None:
        if getattr(self, "_is_closing", False) or 5 in getattr(self, "_lazy_tabs_loaded", set()):
            return
        try:
            cs_path = ROOT_DIR / "data" / "canvas_scenarios.json"
            if not cs_path.exists():
                return
            data = json.loads(cs_path.read_text(encoding="utf-8", errors="ignore"))
            scenarios = data.get("scenarios", []) if isinstance(data, dict) else []
            if any(isinstance(s, dict) and s.get("active", False) for s in scenarios):
                self._ensure_tab_loaded(5)
        except Exception:
            pass

    # -------------------------------------------------------------------------
    # Sidebar Construction
    # -------------------------------------------------------------------------
    def _build_sidebar(self) -> QWidget:
        self.sidebar_frame = QFrame()
        self.sidebar_frame.setObjectName("SidebarContainer")
        self.sidebar_frame.setFixedWidth(250)
        self._sidebar_collapsed = False

        layout = QVBoxLayout(self.sidebar_frame)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(4)

        # Brand Header (52px height, Singularity 34px + NoiraLimai / PC Control v5.0 + minimalist collapse btn)
        self.brand_header_widget = QWidget()
        self.brand_header_widget.setFixedHeight(52)
        brand_layout = QHBoxLayout(self.brand_header_widget)
        brand_layout.setContentsMargins(2, 9, 2, 9)
        brand_layout.setSpacing(10)

        self.logo = NLBadgeEmblem(accent_hex=self._accent_color(), parent=self.brand_header_widget)
        self.logo.setToolTip("NoiraLimai v5.0 (нажмите для информации о сборке)")
        self.logo.clicked.connect(self._on_nl_badge_clicked)
        brand_layout.addWidget(self.logo)

        self.brand_text_container = QWidget()
        brand_text_vbox = QVBoxLayout(self.brand_text_container)
        brand_text_vbox.setContentsMargins(0, 0, 0, 0)
        brand_text_vbox.setSpacing(1)
        self.brand_title_lbl = QLabel("NoiraLimai")
        self.brand_title_lbl.setObjectName("BrandTitle")

        sub_row = QHBoxLayout()
        sub_row.setContentsMargins(0, 0, 0, 0)
        sub_row.setSpacing(5)
        self._brand_status_dot = QLabel("●")
        self._brand_status_dot.setStyleSheet(
            "color: #10B981; font-size: 7px; background: transparent; border: none;"
        )
        self._brand_status_dot.setToolTip("Система онлайн")
        self.brand_sub_lbl = QLabel("PC Control v5.0")
        self.brand_sub_lbl.setObjectName("BrandSubtitle")
        sub_row.addWidget(self._brand_status_dot)
        sub_row.addWidget(self.brand_sub_lbl)
        sub_row.addStretch(1)

        brand_text_vbox.addWidget(self.brand_title_lbl)
        brand_text_vbox.addLayout(sub_row)
        brand_layout.addWidget(self.brand_text_container)
        brand_layout.addStretch(1)

        # Minimalist Collapse Button (28x28px, 6px radius)
        self.collapse_btn_expanded = QPushButton()
        self.collapse_btn_expanded.setFixedSize(28, 28)
        self.collapse_btn_expanded.setIcon(create_svg_icon(SVG_PANEL_LEFT_CLOSE, "#71717A", "#E4E4E7", 15))
        self.collapse_btn_expanded.setIconSize(QSize(15, 15))
        self.collapse_btn_expanded.setCursor(Qt.PointingHandCursor)
        self.collapse_btn_expanded.setToolTip("Свернуть боковую панель")
        self.collapse_btn_expanded.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 6px; }"
            "QPushButton:hover { background-color: rgba(255, 255, 255, 0.05); }"
        )
        self.collapse_btn_expanded.clicked.connect(self._toggle_sidebar)
        brand_layout.addWidget(self.collapse_btn_expanded)

        layout.addWidget(self.brand_header_widget)

        # Expand Button in Collapsed Mode (Shown ONLY when collapsed, centered directly below the logo)
        self.collapse_btn_collapsed = QPushButton()
        self.collapse_btn_collapsed.setFixedSize(28, 28)
        self.collapse_btn_collapsed.setIcon(create_svg_icon(SVG_PANEL_LEFT_OPEN, "#71717A", "#E4E4E7", 15))
        self.collapse_btn_collapsed.setIconSize(QSize(15, 15))
        self.collapse_btn_collapsed.setCursor(Qt.PointingHandCursor)
        self.collapse_btn_collapsed.setToolTip("Развернуть боковую панель")
        self.collapse_btn_collapsed.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 6px; }"
            "QPushButton:hover { background-color: rgba(255, 255, 255, 0.05); }"
        )
        self.collapse_btn_collapsed.clicked.connect(self._toggle_sidebar)

        self.collapsed_toggle_container = QWidget()
        coll_layout = QHBoxLayout(self.collapsed_toggle_container)
        coll_layout.setContentsMargins(0, 0, 0, 0)
        coll_layout.setAlignment(Qt.AlignCenter)
        coll_layout.addWidget(self.collapse_btn_collapsed)
        self.collapsed_toggle_container.setVisible(False)
        layout.addWidget(self.collapsed_toggle_container)

        # Subtle hairline separator
        sep0 = QFrame()
        sep0.setFixedHeight(1)
        sep0.setStyleSheet("background-color: rgba(255, 255, 255, 0.03); border: none; margin: 2px 0px;")
        layout.addWidget(sep0)

        # Navigation section header
        self.sec_label = QLabel("НАВИГАЦИЯ")
        self.sec_label.setObjectName("SidebarSectionLabel")
        layout.addWidget(self.sec_label)

        # Navigation Container with Crisp 3x18px Vertical Accent Indicator
        self.nav_container = QWidget()
        self.nav_container.setStyleSheet("background: transparent;")
        self.nav_layout = QVBoxLayout(self.nav_container)
        self.nav_layout.setContentsMargins(0, 0, 0, 0)
        self.nav_layout.setSpacing(2)

        self.sliding_indicator = QFrame(self.nav_container)
        self.sliding_indicator.setObjectName("SidebarAccentIndicator")
        self.sliding_indicator.setFixedSize(3, 18)
        self.sliding_indicator.setStyleSheet(
            f"background-color: {self._accent_color()}; border-radius: 2px; border: none;"
        )
        self.sliding_indicator.setAttribute(Qt.WA_TransparentForMouseEvents)

        self.sidebar_buttons = []
        self.sidebar_btn_registry_full = []
        nav_items = [
            ("Диалог", SVG_CHAT),
            ("Список дел", SVG_LIST),
            ("Очистка RAM", SVG_RAM),
            ("Очистка диска", SVG_DISK),
            ("Утилиты", SVG_TOOLS),
            ("Сценарии", SVG_SCENARIOS),
            ("NoiraMusic", SVG_MUSIC),
            ("Интеграции", SVG_INTEGRATIONS),
        ]

        for key_name, svg_markup in nav_items:
            is_active = (key_name == "Диалог")
            btn = self._create_sidebar_nav_button(key_name, svg_markup, is_active=is_active)
            btn.clicked.connect(lambda checked, name=key_name, b=btn: self._on_sidebar_item_clicked(name, b))
            self.nav_layout.addWidget(btn)
            self.sidebar_buttons.append(btn)
            self.sidebar_btn_registry_full.append((btn, key_name, svg_markup))

        self.sliding_indicator.raise_()
        layout.addWidget(self.nav_container)
        layout.addStretch()

        # Compact System Monitoring Card (Bottom Sidebar)
        self.stats_card = QFrame()
        self.stats_card.setObjectName("SidebarStatsCard")
        stats_vbox = QVBoxLayout(self.stats_card)
        stats_vbox.setContentsMargins(10, 8, 10, 8)
        stats_vbox.setSpacing(4)

        stats_hdr_layout = QHBoxLayout()
        stats_hdr_layout.setSpacing(6)
        stats_icon = QLabel()
        stats_icon.setPixmap(svg_to_pixmap(SVG_ACTIVITY, "#71717A", 13))
        stats_icon.setStyleSheet("background: transparent; border: none;")
        stats_hdr = QLabel("МОНИТОРИНГ")
        stats_hdr.setObjectName("SidebarStatsTitle")
        self.uptime_val = QLabel("0ч 0м")
        self.uptime_val.setStyleSheet(
            "color: #71717A; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 10px; font-weight: 500; background: transparent;"
        )
        stats_hdr_layout.addWidget(stats_icon)
        stats_hdr_layout.addWidget(stats_hdr)
        stats_hdr_layout.addStretch()
        stats_hdr_layout.addWidget(self.uptime_val)
        stats_vbox.addLayout(stats_hdr_layout)

        # CPU Row
        cpu_header = QHBoxLayout()
        cpu_title = QLabel("CPU")
        cpu_title.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 500; background: transparent;")
        self.cpu_val = QLabel("15%")
        self.cpu_val.setStyleSheet("color: #F4F4F5; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 11px; font-weight: 600; background: transparent;")
        cpu_header.addWidget(cpu_title)
        cpu_header.addStretch()
        cpu_header.addWidget(self.cpu_val)
        stats_vbox.addLayout(cpu_header)

        self.cpu_bar = QProgressBar()
        self.cpu_bar.setProperty("class", "sidebar-progress")
        self.cpu_bar.setTextVisible(False)
        self.cpu_bar.setRange(0, 100)
        self.cpu_bar.setValue(15)
        stats_vbox.addWidget(self.cpu_bar)

        # RAM Row (кликабельная — быстрая фоновая очистка кэша RAM)
        self.ram_row_widget = QWidget()
        self.ram_row_widget.setStyleSheet("background: transparent; border: none;")
        self.ram_row_widget.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ram_row_widget.setToolTip("Нажмите, чтобы быстро очистить кэш RAM")
        self.ram_row_widget.installEventFilter(self)
        ram_row_v = QVBoxLayout(self.ram_row_widget)
        ram_row_v.setContentsMargins(0, 0, 0, 0)
        ram_row_v.setSpacing(3)
        ram_header = QHBoxLayout()
        ram_title = QLabel("RAM")
        ram_title.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 500; background: transparent;")
        self.ram_val = QLabel("40%")
        self.ram_val.setStyleSheet("color: #F4F4F5; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 11px; font-weight: 600; background: transparent;")
        ram_header.addWidget(ram_title)
        ram_header.addStretch()
        ram_header.addWidget(self.ram_val)
        ram_row_v.addLayout(ram_header)

        self.ram_bar = QProgressBar()
        self.ram_bar.setProperty("class", "sidebar-progress")
        self.ram_bar.setTextVisible(False)
        self.ram_bar.setRange(0, 100)
        self.ram_bar.setValue(40)
        self.ram_bar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ram_bar.setToolTip("Нажмите, чтобы быстро очистить кэш RAM")
        self.ram_bar.installEventFilter(self)
        ram_row_v.addWidget(self.ram_bar)
        stats_vbox.addWidget(self.ram_row_widget)

        # GPU Row
        gpu_header = QHBoxLayout()
        gpu_title = QLabel("GPU")
        gpu_title.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 500; background: transparent;")
        self.gpu_val = QLabel("0%")
        self.gpu_val.setStyleSheet("color: #F4F4F5; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 11px; font-weight: 600; background: transparent;")
        gpu_header.addWidget(gpu_title)
        gpu_header.addStretch()
        gpu_header.addWidget(self.gpu_val)
        stats_vbox.addLayout(gpu_header)

        self.gpu_bar = QProgressBar()
        self.gpu_bar.setProperty("class", "sidebar-progress")
        self.gpu_bar.setTextVisible(False)
        self.gpu_bar.setRange(0, 100)
        self.gpu_bar.setValue(0)
        stats_vbox.addWidget(self.gpu_bar)

        bb_row = QHBoxLayout()
        bb_row.setContentsMargins(0, 4, 0, 0)
        bb_row.setSpacing(6)
        self.blackbox_folder_btn = QPushButton("Открыть папку логов")
        self.blackbox_folder_btn.setObjectName("BlackboxFolderBtn")
        self.blackbox_folder_btn.setProperty("variant", "ghost")
        self.blackbox_folder_btn.setFixedHeight(22)
        self.blackbox_folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.blackbox_folder_btn.setStyleSheet(
            "font-size: 10px; color: #71717A; padding: 0 6px; border-radius: 5px; background: #121217; border: 1px solid #1E1E24;"
        )
        self.blackbox_folder_btn.clicked.connect(self._open_blackbox_logs_dir)
        bb_row.addWidget(self.blackbox_folder_btn, 1)

        self.blackbox_view_btn = QPushButton("Сбой")
        self.blackbox_view_btn.setObjectName("BlackboxViewBtn")
        self.blackbox_view_btn.setProperty("variant", "ghost")
        self.blackbox_view_btn.setFixedHeight(22)
        self.blackbox_view_btn.setToolTip("Просмотр последнего снимка перед выключением")
        self.blackbox_view_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.blackbox_view_btn.setStyleSheet(
            "font-size: 10px; color: #A1A1AA; padding: 0 8px; border-radius: 5px; background: #121217; border: 1px solid #1E1E24;"
        )
        self.blackbox_view_btn.clicked.connect(self._show_blackbox_snapshot_dialog)
        bb_row.addWidget(self.blackbox_view_btn)
        stats_vbox.addLayout(bb_row)

        layout.addWidget(self.stats_card)

        sep1 = QFrame()
        sep1.setFixedHeight(1)
        sep1.setStyleSheet("background-color: #141418; border: none; margin: 4px 0px;")
        layout.addWidget(sep1)

        # Bottom pinned item: Настройки
        self.settings_btn = self._create_sidebar_nav_button("Настройки", SVG_SETTINGS, is_active=False)
        self.settings_btn.clicked.connect(lambda: self._on_sidebar_item_clicked("Настройки", self.settings_btn))
        layout.addWidget(self.settings_btn)
        self.sidebar_buttons.append(self.settings_btn)
        self.sidebar_btn_registry_full.append((self.settings_btn, "Настройки", SVG_SETTINGS))

        QTimer.singleShot(60, lambda: self._move_sliding_indicator(self.sidebar_buttons[0], instant=True))

        return self.sidebar_frame

    def _accent_color(self) -> str:
        return get_accent_palette(self._overdrive_enabled)["primary"]

    def _on_nl_badge_clicked(self):
        try:
            if self._credits_popup is None:
                self._credits_popup = BuildCreditsPopup(accent_hex=self._accent_color(), parent=self)
            else:
                self._credits_popup.set_accent_color(self._accent_color())
            pos = self.logo.mapToGlobal(self.logo.rect().bottomLeft())
            self._credits_popup.move(pos.x(), pos.y() + 8)
            self._credits_popup.show()
            self._credits_popup.raise_()
        except Exception:
            pass

    def _on_chat_input_focus_changed(self, focused: bool):
        if hasattr(self, "input_dock_capsule"):
            self.input_dock_capsule.setProperty("focused", "true" if focused else "false")
            self.input_dock_capsule.style().unpolish(self.input_dock_capsule)
            self.input_dock_capsule.style().polish(self.input_dock_capsule)

    def _update_chat_empty_state(self):
        if not hasattr(self, "chat_feed_stack") or not hasattr(self, "chat_vbox"):
            return
        has_messages = self.chat_vbox.count() > 0
        target_idx = 1 if has_messages else 0
        if self.chat_feed_stack.currentIndex() != target_idx:
            if self.chat_feed_stack.isVisible():
                self.chat_feed_stack.setCurrentIndexAnimated(target_idx)
            else:
                self.chat_feed_stack.setCurrentIndex(target_idx)
        on_chat_tab = getattr(self, "stacked_widget", None) is not None and self.stacked_widget.currentIndex() == 0
        paused_by_opt = bool(getattr(self, "_optimizer_paused", False))
        if hasattr(self, "empty_state_widget"):
            self.empty_state_widget.set_animations_active((not has_messages) and on_chat_tab and (not paused_by_opt))
        if hasattr(self, "dialog_particles") and self.dialog_particles is not None:
            self.dialog_particles.set_active(on_chat_tab and (not paused_by_opt))

    def _on_empty_state_action(self, query: str):
        if query == "__OPEN_SCENARIOS__":
            for btn, orig_text, _svg in getattr(self, "sidebar_btn_registry_full", []):
                if "СЦЕНАРИИ" in orig_text.upper():
                    self._on_sidebar_item_clicked(orig_text, btn)
                    return
            return
        if query == "__OPEN_MUSIC__":
            for btn, orig_text, _svg in getattr(self, "sidebar_btn_registry_full", []):
                if "NOIRAMUSIC" in orig_text.upper():
                    self._on_sidebar_item_clicked(orig_text, btn)
                    return
            return
        self._on_chip_clicked(query)

    def _toggle_overdrive_mode(self):
        self._overdrive_enabled = not getattr(self, "_overdrive_enabled", False)
        pal = get_accent_palette(self._overdrive_enabled)
        accent = pal["primary"]

        app_inst = QApplication.instance()
        if app_inst is not None:
            app_inst.setStyleSheet(build_global_stylesheet(overdrive=self._overdrive_enabled))

        if hasattr(self, "main_work_area"):
            self.main_work_area.set_accent_color(accent)
        if hasattr(self, "logo") and hasattr(self.logo, "set_accent_color"):
            self.logo.set_accent_color(accent)
            self.logo.trigger_interaction()
        if hasattr(self, "sliding_indicator"):
            self.sliding_indicator.setStyleSheet(f"background-color: {accent}; border-radius: 2px; border: none;")
        if hasattr(self, "empty_state_widget"):
            self.empty_state_widget.set_accent_color(accent)
            if hasattr(self, "dialog_particles") and self.dialog_particles is not None:
                self.dialog_particles.set_accent_color(accent)
        for btn, _orig_text, svg_code in getattr(self, "sidebar_btn_registry_full", []):
            is_act = (btn.property("active") == "true")
            btn.setIcon(create_svg_icon(svg_code, accent if is_act else "#A1A1AA", "#FFFFFF", 16))
        self._sync_ai_engine_toggle_ui()
        self._apply_tts_toggle_ui()
        self._sync_hud_toggle_pill_ui(getattr(self, "hud_widget", None) is not None and self.hud_widget.isVisible())

        if hasattr(self, "chat_vbox"):
            for i in range(self.chat_vbox.count()):
                w = self.chat_vbox.itemAt(i).widget()
                if w is not None and hasattr(w, "set_accent_color"):
                    w.set_accent_color(accent)

        if getattr(self, "hud_widget", None) is not None and hasattr(self.hud_widget, "set_overdrive_mode"):
            self.hud_widget.set_overdrive_mode(self._overdrive_enabled)

        if self._overdrive_enabled:
            if hasattr(self, "status_pill"):
                self.status_pill.setStyleSheet(
                    "#StatusBadge { background-color: rgba(244, 63, 94, 0.14); border: 1px solid rgba(244, 63, 94, 0.45); border-radius: 6px; }"
                )
            if hasattr(self, "status_dot"):
                self.status_dot.set_color("#F43F5E")
            if hasattr(self, "status_badge_lbl"):
                self.status_badge_lbl.setText("OVERDRIVE · UNLOCKED")
                self.status_badge_lbl.setStyleSheet(
                    "color: #FDA4AF; font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 700; background: transparent; border: none;"
                )
            self.show_toast("Протокол Overdrive", "Протокол Overdrive активирован", SVG_BOLT)
        else:
            cur_eng = getattr(self, "_active_ai_engine", "gemini")
            if cur_eng == "limai":
                self._refresh_limai_pill()
            elif cur_eng == "gemini_web":
                self._refresh_gemini_web_pill()
            else:
                self._apply_gemini_status_pill(getattr(self, "_gemini_pill_state", "checking"))
            self.show_toast("Протокол Overdrive", "Стандартный режим восстановлен", SVG_BOLT)

    def _toggle_sidebar(self):
        """Collapses or expands the sidebar between 250px and 68px (icon-only mode) with 240ms InOutCubic animation."""
        if hasattr(self, "_sidebar_anim_group") and self._sidebar_anim_group.state() == QParallelAnimationGroup.State.Running:
            try:
                self._sidebar_anim_group.stop()
            except Exception:
                pass

        is_collapsed = getattr(self, "_sidebar_collapsed", False)
        target_w = 250 if is_collapsed else 68
        self._sidebar_collapsed = not is_collapsed

        anim1 = QPropertyAnimation(self.sidebar_frame, b"minimumWidth", self)
        anim1.setDuration(240)
        anim1.setStartValue(self.sidebar_frame.width())
        anim1.setEndValue(target_w)
        anim1.setEasingCurve(QEasingCurve.Type.InOutCubic)

        anim2 = QPropertyAnimation(self.sidebar_frame, b"maximumWidth", self)
        anim2.setDuration(240)
        anim2.setStartValue(self.sidebar_frame.width())
        anim2.setEndValue(target_w)
        anim2.setEasingCurve(QEasingCurve.Type.InOutCubic)

        self._sidebar_anim_group = QParallelAnimationGroup(self)
        self._sidebar_anim_group.addAnimation(anim1)
        self._sidebar_anim_group.addAnimation(anim2)

        def update_labels():
            c = self._sidebar_collapsed
            self.brand_text_container.setVisible(not c)
            self.collapse_btn_expanded.setVisible(not c)
            self.collapsed_toggle_container.setVisible(c)
            self.sec_label.setVisible(not c)
            self.stats_card.setVisible(not c)
            for btn, orig_text, svg in self.sidebar_btn_registry_full:
                btn.setText("" if c else f"  {orig_text}")
                btn.setToolTip(orig_text if c else "")
            if hasattr(self, "sliding_indicator"):
                active_btn = next((b for b, t, s in self.sidebar_btn_registry_full if b.property("active") == "true"), None)
                if active_btn:
                    QTimer.singleShot(20, lambda: self._move_sliding_indicator(active_btn, instant=True))

        if not is_collapsed:
            update_labels()
        self._sidebar_anim_group.finished.connect(update_labels)
        self._sidebar_anim_group.start()

    def _create_sidebar_nav_button(self, key_name: str, svg_markup: str, is_active: bool = False) -> QPushButton:
        btn = QPushButton("")
        btn.setProperty("class", "sidebar-btn")
        btn.setFixedHeight(36)
        btn.setProperty("active", "true" if is_active else "false")
        btn.setCursor(Qt.PointingHandCursor)
        btn._nav_svg = svg_markup
        btn._nav_full_text = key_name

        lay = QHBoxLayout(btn)
        lay.setContentsMargins(16, 0, 12, 0)
        lay.setSpacing(10)
        lay.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        icon_lbl = QLabel(btn)
        icon_lbl.setFixedSize(20, 20)
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        icon_lbl.setStyleSheet("background: transparent; border: none;")
        icon_col = self._accent_color() if is_active else "#A1A1AA"
        icon_lbl.setPixmap(svg_to_pixmap(svg_markup, icon_col, 16))
        btn._nav_icon_lbl = icon_lbl

        text_lbl = QLabel(key_name, btn)
        text_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        text_lbl.setStyleSheet(
            f"background: transparent; border: none; color: {'#FFFFFF' if is_active else '#A1A1AA'}; "
            f"font-size: 13px; font-weight: {'600' if is_active else '500'};"
        )
        btn._nav_text_lbl = text_lbl

        lay.addWidget(icon_lbl)
        lay.addWidget(text_lbl, 1)

        def _sync_icon(icon_obj):
            # Sync pixmap color when caller updates active state
            act = (btn.property("active") == "true")
            col = self._accent_color() if act else "#A1A1AA"
            icon_lbl.setPixmap(svg_to_pixmap(svg_markup, col, 16))
            text_lbl.setStyleSheet(
                f"background: transparent; border: none; color: {'#FFFFFF' if act else '#A1A1AA'}; "
                f"font-size: 13px; font-weight: {'600' if act else '500'};"
            )

        def _set_nav_text(txt: str):
            collapsed = (txt.strip() == "")
            text_lbl.setVisible(not collapsed)
            lay.setContentsMargins(0 if collapsed else 16, 0, 0 if collapsed else 12, 0)
            lay.setAlignment(
                (Qt.AlignmentFlag.AlignCenter) if collapsed else (Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            )

        btn.setIcon = _sync_icon
        btn.setText = _set_nav_text
        btn.text = lambda: "" if not text_lbl.isVisible() else key_name
        return btn

    def _move_sliding_indicator(self, target_btn: QPushButton, instant: bool = False):
        if not hasattr(self, "sliding_indicator") or not target_btn:
            return
        if target_btn.parent() is not self.nav_container:
            self.sliding_indicator.hide()
            return

        self.sliding_indicator.show()
        self.sliding_indicator.raise_()
        bg = target_btn.geometry()
        target_geom = QRect(0, bg.center().y() - 9, 3, 18)
        if instant or not self.sliding_indicator.geometry().isValid() or bg.height() <= 0:
            self.sliding_indicator.setGeometry(target_geom)
            return

        if hasattr(self, "_indicator_anim") and self._indicator_anim:
            try:
                self._indicator_anim.stop()
            except Exception:
                pass

        anim = QPropertyAnimation(self.sliding_indicator, b"geometry", self)
        anim.setDuration(200)
        anim.setStartValue(self.sliding_indicator.geometry())
        anim.setEndValue(target_geom)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.start()
        self._indicator_anim = anim

    # -------------------------------------------------------------------------
    # Header Construction
    # -------------------------------------------------------------------------
    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("HeaderContainer")
        header.setFixedHeight(52)

        layout = QHBoxLayout(header)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(10)

        # Left: Clickable Workspace Pill with clean monitor icon
        display_pc = self.computer_name.capitalize() if self.computer_name else "PC-Assistant"
        self.comp_btn = QPushButton(f"  {display_pc}")
        self.comp_btn.setObjectName("ComputerNameButton")
        self.comp_btn.setFixedHeight(28)
        self.comp_btn.setIcon(create_svg_icon(SVG_MONITOR, "#A1A1AA", "#F4F4F5", 14))
        self.comp_btn.setIconSize(QSize(14, 14))
        self.comp_btn.setCursor(Qt.PointingHandCursor)
        self.comp_btn.setToolTip("Нажмите для изменения имени компьютера")
        self.comp_btn.clicked.connect(self._open_rename_dialog)
        layout.addWidget(self.comp_btn)

        # Center: AI Engine Switcher + Live Status Pill
        layout.addStretch()
        ai_switch_box = QFrame()
        ai_switch_box.setObjectName("AiEngineSwitchBox")
        ai_switch_box.setProperty("variant", "segmented")
        ai_switch_box.setFixedHeight(28)
        ai_sw_lay = QHBoxLayout(ai_switch_box)
        ai_sw_lay.setContentsMargins(3, 2, 3, 2)
        ai_sw_lay.setSpacing(2)

        self.btn_engine_limai = QPushButton(" Limai")
        self.btn_engine_limai.setFixedHeight(22)
        self.btn_engine_limai.setIcon(create_svg_icon(SVG_CPU, "#A1A1AA", "#FFFFFF", 13))
        self.btn_engine_limai.setIconSize(QSize(13, 13))
        self.btn_engine_limai.setCursor(Qt.PointingHandCursor)
        self.btn_engine_limai.setToolTip("Локальная LLM Limai (Qwen2.5-3B / 1.5B)")
        self.btn_engine_limai.clicked.connect(lambda: self._set_active_ai_engine("limai", show_toast=True))
        ai_sw_lay.addWidget(self.btn_engine_limai)

        self.btn_engine_gemini = QPushButton(" API")
        self.btn_engine_gemini.setFixedHeight(22)
        self.btn_engine_gemini.setIcon(create_svg_icon(SVG_SPARKLES, "#A1A1AA", "#FFFFFF", 13))
        self.btn_engine_gemini.setIconSize(QSize(13, 13))
        self.btn_engine_gemini.setCursor(Qt.PointingHandCursor)
        self.btn_engine_gemini.setToolTip("Облачный Google Gemini API Key")
        self.btn_engine_gemini.clicked.connect(lambda: self._set_active_ai_engine("gemini", show_toast=True))
        ai_sw_lay.addWidget(self.btn_engine_gemini)

        self.btn_engine_gemini_web = QPushButton(" Pro")
        self.btn_engine_gemini_web.setFixedHeight(22)
        self.btn_engine_gemini_web.setIcon(create_svg_icon(SVG_GLOBE, "#A1A1AA", "#FFFFFF", 13))
        self.btn_engine_gemini_web.setIconSize(QSize(13, 13))
        self.btn_engine_gemini_web.setCursor(Qt.PointingHandCursor)
        self.btn_engine_gemini_web.setToolTip("Google AI Pro (веб-Gemini + генерация картинок)")
        self.btn_engine_gemini_web.clicked.connect(lambda: self._set_active_ai_engine("gemini_web", show_toast=True))
        ai_sw_lay.addWidget(self.btn_engine_gemini_web)
        layout.addWidget(ai_switch_box)

        self.status_pill = QFrame()
        self.status_pill.setObjectName("StatusBadge")
        self.status_pill.setFixedHeight(28)
        self.status_pill.setCursor(Qt.PointingHandCursor)
        self.status_pill.installEventFilter(self)
        status_pill_layout = QHBoxLayout(self.status_pill)
        status_pill_layout.setContentsMargins(10, 0, 12, 0)
        status_pill_layout.setSpacing(6)

        self.status_dot = PulsingStatusDot(self.status_pill, size=10, color="#8B5CF6")
        status_pill_layout.addWidget(self.status_dot)

        self.status_badge_lbl = QLabel("Система активна...")
        self.status_badge_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; font-weight: 500; background: transparent; border: none;")
        status_pill_layout.addWidget(self.status_badge_lbl)
        if getattr(self, "_active_ai_engine", "gemini") == "limai":
            self._refresh_limai_pill()
        elif getattr(self, "_active_ai_engine", "gemini") == "gemini_web":
            self._refresh_gemini_web_pill()
        else:
            self._apply_gemini_status_pill("checking", "Инициализация проверки Gemini API Key...")
        layout.addWidget(self.status_pill)
        layout.addStretch()

        # Voice State Pill
        self.voice_header_pill = QPushButton("Голос: Выкл")
        self.voice_header_pill.setObjectName("VoiceHeaderPill")
        self.voice_header_pill.setFixedHeight(28)
        self.voice_header_pill.setIcon(create_svg_icon(SVG_MIC, "#A1A1AA", "#F4F4F5", 13))
        self.voice_header_pill.setIconSize(QSize(13, 13))
        self.voice_header_pill.setCursor(Qt.PointingHandCursor)
        self.voice_header_pill.setToolTip("Нажмите для активации голосового ввода (или остановки речи)")
        self.voice_header_pill.clicked.connect(self._on_voice_mic_clicked)
        layout.addWidget(self.voice_header_pill)

        # Voice Output (TTS) Quick Toggle Pill
        self.tts_toggle_pill = QPushButton("Озвучка: Вкл")
        self.tts_toggle_pill.setObjectName("TtsTogglePill")
        self.tts_toggle_pill.setFixedHeight(28)
        self.tts_toggle_pill.setCursor(Qt.PointingHandCursor)
        self.tts_toggle_pill.clicked.connect(self._on_tts_toggle_clicked)
        self._apply_tts_toggle_ui()
        layout.addWidget(self.tts_toggle_pill)

        # Floating HUD Overlay Toggle Button
        self.hud_toggle_pill = QPushButton(" HUD")
        self.hud_toggle_pill.setObjectName("HudTogglePill")
        self.hud_toggle_pill.setFixedHeight(28)
        self.hud_toggle_pill.setIcon(create_svg_icon(SVG_MONITOR, "#A1A1AA", "#FFFFFF", 13))
        self.hud_toggle_pill.setIconSize(QSize(13, 13))
        self.hud_toggle_pill.setCursor(Qt.PointingHandCursor)
        self.hud_toggle_pill.setToolTip("Показать/скрыть плавающий HUD (Ctrl+Alt+H)")
        self.hud_toggle_pill.clicked.connect(self._toggle_hud_overlay)
        self._sync_hud_toggle_pill_ui(False)
        layout.addWidget(self.hud_toggle_pill)

        return header

    # -------------------------------------------------------------------------
    # Bottom Centered Raycast-Style Input Dock
    # -------------------------------------------------------------------------
    def _build_input_bar(self) -> QWidget:
        container = QFrame()
        container.setObjectName("InputBarContainer")

        outer_lay = QHBoxLayout(container)
        outer_lay.setContentsMargins(24, 4, 24, 16)
        outer_lay.setSpacing(0)
        outer_lay.addStretch(1)

        dock_wrapper = QWidget(container)
        dock_wrapper.setMaximumWidth(780)
        dock_wrapper.setMinimumWidth(460)
        dock_wrapper.setStyleSheet("background: transparent;")

        dock_col = QVBoxLayout(dock_wrapper)
        dock_col.setContentsMargins(0, 0, 0, 0)
        dock_col.setSpacing(8)

        # Слот мини-плеера внутри «Диалога» (по центру над чипами и полем ввода)
        self._chat_mini_slot = QVBoxLayout()
        self._chat_mini_slot.setContentsMargins(0, 0, 0, 0)
        self._chat_mini_slot.setSpacing(0)
        dock_col.addLayout(self._chat_mini_slot)

        # Компактные быстрые команды-чипы над полем ввода (выровнены по левому краю капсулы)
        chips_row = QHBoxLayout()
        chips_row.setContentsMargins(0, 0, 0, 0)
        chips_row.setSpacing(6)
        for cmd_text, cmd_tip in (
            ("/music", "Открыть или управлять NoiraMusic"),
            ("/ram", "Очистить оперативную память"),
            ("/status", "Показать состояние ПК"),
            ("/scenario", "Открыть или запустить сценарии"),
        ):
            chip = QPushButton(cmd_text)
            chip.setObjectName("QuickCmdChip")
            chip.setFixedHeight(22)
            chip.setCursor(Qt.PointingHandCursor)
            chip.setToolTip(cmd_tip)
            chip.setStyleSheet(
                "QPushButton#QuickCmdChip { background-color: #0B0B0E; border: 1px solid #18181D; "
                "border-radius: 6px; padding: 0 9px; color: #A1A1AA; "
                "font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 600; }"
                "QPushButton#QuickCmdChip:hover { background-color: #121217; border-color: #2A2A35; color: #F4F4F5; }"
            )
            chip.clicked.connect(lambda _c=False, t=cmd_text: self._on_quick_cmd_chip(t))
            chips_row.addWidget(chip)
        chips_row.addStretch(1)
        dock_col.addLayout(chips_row)

        # Компактная миниатюра вставленной картинки (Ctrl+V, 56x56px, r=8px + крестик удаления)
        self._paste_preview_wrap = QWidget(dock_wrapper)
        self._paste_preview_wrap.setStyleSheet("background: transparent;")
        self._paste_preview_wrap.setVisible(False)
        pp_lay = QHBoxLayout(self._paste_preview_wrap)
        pp_lay.setContentsMargins(2, 2, 2, 4)
        pp_lay.setSpacing(6)
        self._paste_thumb_box = QFrame(self._paste_preview_wrap)
        self._paste_thumb_box.setFixedSize(56, 56)
        self._paste_thumb_box.setStyleSheet(
            "background-color: #121217; border: 1px solid #2A2A35; border-radius: 8px;"
        )
        self._paste_thumb_lbl = QLabel(self._paste_thumb_box)
        self._paste_thumb_lbl.setGeometry(0, 0, 56, 56)
        self._paste_thumb_lbl.setAlignment(Qt.AlignCenter)
        self._paste_remove_btn = QPushButton("×", self._paste_thumb_box)
        self._paste_remove_btn.setFixedSize(18, 18)
        self._paste_remove_btn.move(36, 2)
        self._paste_remove_btn.setCursor(Qt.PointingHandCursor)
        self._paste_remove_btn.setToolTip("Убрать изображение")
        self._paste_remove_btn.setStyleSheet(
            "QPushButton { background: rgba(11,11,14,220); color: #F4F4F5; border: 1px solid #3F3F46; "
            "border-radius: 9px; font-size: 11px; font-weight: 700; padding: 0; }"
            "QPushButton:hover { background: #EF4444; border-color: #EF4444; color: #FFFFFF; }"
        )
        self._paste_remove_btn.clicked.connect(self._clear_attached_image)
        pp_lay.addWidget(self._paste_thumb_box)
        pp_lay.addStretch(1)
        dock_col.addWidget(self._paste_preview_wrap)

        self.input_dock_capsule = QFrame(dock_wrapper)
        self.input_dock_capsule.setObjectName("InputDockCapsule")
        self.input_dock_capsule.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.input_dock_capsule.setProperty("focused", "false")

        cap_lay = QHBoxLayout(self.input_dock_capsule)
        cap_lay.setContentsMargins(10, 6, 10, 6)
        cap_lay.setSpacing(6)

        # Multiline / responsive chat input (borderless inside capsule)
        self.chat_input = ChatInputTextEdit()
        self.chat_input.setMinimumWidth(0)
        self.chat_input.setStyleSheet("QPlainTextEdit#ChatInput { border: none; background: transparent; padding: 6px 4px; }")
        self.chat_input.send_requested.connect(self._handle_send)
        self.chat_input.focus_changed.connect(self._on_chat_input_focus_changed)
        self.chat_input.image_pasted.connect(self._on_chat_image_pasted)
        cap_lay.addWidget(self.chat_input, 1)

        # Clear Chat Button (SVG Trash)
        self.clear_chat_btn = QPushButton()
        self.clear_chat_btn.setObjectName("ClearChatButton")
        self.clear_chat_btn.setProperty("variant", "ghost")
        self.clear_chat_btn.setFixedSize(34, 34)
        self.clear_chat_btn.setIcon(create_svg_icon(SVG_TRASH, "#71717A", "#F4F4F5", 15))
        self.clear_chat_btn.setIconSize(QSize(15, 15))
        self.clear_chat_btn.setCursor(Qt.PointingHandCursor)
        self.clear_chat_btn.setToolTip("Новый диалог (очистить чат и память контекста ИИ)")
        self.clear_chat_btn.clicked.connect(self._on_clear_chat_clicked)
        cap_lay.addWidget(self.clear_chat_btn, alignment=Qt.AlignBottom)

        # Voice Mic Button
        self.voice_btn = QPushButton()
        self.voice_btn.setObjectName("VoiceMicButton")
        self.voice_btn.setFixedSize(34, 34)
        self.voice_btn.setCursor(Qt.PointingHandCursor)
        self.voice_btn.setIcon(create_svg_icon(SVG_MIC, "#A1A1AA", "#FFFFFF", 16))
        self.voice_btn.setIconSize(QSize(16, 16))
        self.voice_btn.setToolTip("Голосовой ввод (Push-to-Talk / Hands-Free)")
        self.voice_btn.clicked.connect(self._on_voice_mic_clicked)
        cap_lay.addWidget(self.voice_btn, alignment=Qt.AlignBottom)

        # Primary Send Button (34x34px, radius 10px)
        self.send_btn = QPushButton()
        self.send_btn.setObjectName("SendButton")
        self.send_btn.setFixedSize(34, 34)
        self.send_btn.setIcon(create_svg_icon(SVG_SEND, "#FFFFFF", "#FFFFFF", 15))
        self.send_btn.setIconSize(QSize(15, 15))
        self.send_btn.setToolTip("Отправить (Enter)")
        self.send_btn.setCursor(Qt.PointingHandCursor)
        self.send_btn.clicked.connect(self._handle_send)
        cap_lay.addWidget(self.send_btn, alignment=Qt.AlignBottom)

        dock_col.addWidget(self.input_dock_capsule)
        outer_lay.addWidget(dock_wrapper, 10)
        outer_lay.addStretch(1)
        return container

    def _switch_tab(self, tab_idx: int) -> None:
        for btn, orig_text, _svg in getattr(self, "sidebar_btn_registry_full", []):
            if resolve_sidebar_tab_index(orig_text) == tab_idx:
                self._on_sidebar_item_clicked(orig_text, btn)
                return
        if hasattr(self, "stacked_widget") and self.stacked_widget is not None:
            self._ensure_tab_loaded(tab_idx)
            self.stacked_widget.setCurrentIndexAnimated(tab_idx)

    def _on_quick_cmd_chip(self, cmd: str) -> None:
        if cmd == "/music":
            self._switch_tab(9)
            return
        if cmd == "/ram":
            self._switch_tab(2)
            return
        if cmd == "/scenario":
            self._switch_tab(5)
            return
        if cmd == "/status":
            self.chat_input.setPlainText("Покажи текущее состояние ПК")
            self._handle_send()
            return

    # -------------------------------------------------------------------------
    # Initial Starter Content
    # -------------------------------------------------------------------------
    def _add_starter_message(self):
        # Initial starter message removed per user request
        pass

    # -------------------------------------------------------------------------
    # Live Telemetry
    # -------------------------------------------------------------------------
    def _on_black_hole_clicked(self) -> None:
        if hasattr(self, "dialog_particles") and self.dialog_particles is not None and hasattr(self, "empty_state_widget"):
            bh = getattr(self.empty_state_widget, "core_widget", None)
            if bh is not None:
                g_center = bh.mapToGlobal(QtCore.QPoint(bh.width() // 2, bh.height() // 2))
                l_center = self.dialog_particles.mapFromGlobal(g_center)
                self.dialog_particles.trigger_gravity_pulse(QPointF(l_center))
        try:
            from ui_sounds import play_ui_sound
            play_ui_sound("wave_switch", self.settings_mgr)
        except Exception:
            pass

    def _on_chat_image_pasted(self, path: str) -> None:
        p = str(path or "").strip()
        if not p or not Path(p).exists():
            return
        self._attached_image_path = p
        pix = QtGui.QPixmap(p)
        if not pix.isNull():
            scaled = pix.scaled(54, 54, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            self._paste_thumb_lbl.setPixmap(scaled)
        self._paste_preview_wrap.setVisible(True)

    def _clear_attached_image(self) -> None:
        self._attached_image_path = ""
        if hasattr(self, "_paste_thumb_lbl"):
            self._paste_thumb_lbl.clear()
        if hasattr(self, "_paste_preview_wrap"):
            self._paste_preview_wrap.setVisible(False)

    def _refresh_top_procs_tooltip_async(self) -> None:
        if psutil is None or getattr(self, "_top_procs_fetching", False):
            return
        now = time.monotonic()
        if (now - getattr(self, "_top_procs_ts", 0.0)) < 2.2:
            return
        self._top_procs_fetching = True

        def _scan() -> None:
            rows = []
            try:
                for p in psutil.process_iter(["name", "cpu_percent", "memory_percent"]):
                    try:
                        info = p.info
                        nm = str(info.get("name") or "").strip()
                        if not nm or nm.lower() in ("system idle process", "idle"):
                            continue
                        rows.append((float(info.get("cpu_percent") or 0.0), float(info.get("memory_percent") or 0.0), nm))
                    except Exception:
                        pass
                rows.sort(key=lambda r: (r[0], r[1]), reverse=True)
                top = rows[:3]
                if top:
                    lines = [f"{i + 1}. {nm} — CPU {c:.0f}% · RAM {m:.1f}%" for i, (c, m, nm) in enumerate(top)]
                    self._top_procs_cache = "Топ-3 процессов:\n" + "\n".join(lines)
                self._top_procs_ts = time.monotonic()
            except Exception:
                pass
            finally:
                self._top_procs_fetching = False

        import threading
        threading.Thread(target=_scan, daemon=True, name="SidebarTopProcs").start()

    def _trigger_sidebar_ram_clean(self) -> None:
        if getattr(self, "_sidebar_ram_cleaning", False):
            return
        self._sidebar_ram_cleaning = True
        try:
            from ui_sounds import play_ui_sound
            play_ui_sound("ram_clean", self.settings_mgr)
        except Exception:
            pass
        if hasattr(self, "ram_val"):
            self.ram_val.setText("...")

        import queue as _q
        import threading
        res_q: "_q.SimpleQueue[tuple[bool, str]]" = _q.SimpleQueue()

        def _bg_clean() -> None:
            try:
                cmd_res = self.action_engine.clean_ram()
                ok = bool(getattr(cmd_res, "success", True))
                detail = str(getattr(cmd_res, "message", "") or getattr(cmd_res, "text", "") or "").strip()
                res_q.put((ok, detail))
            except Exception as exc:
                res_q.put((False, str(exc)))

        poll_t = QTimer(self)
        poll_t.setInterval(40)
        self._sidebar_ram_poll_timer = poll_t

        def _check_done() -> None:
            try:
                ok, detail = res_q.get_nowait()
            except _q.Empty:
                return
            poll_t.stop()
            poll_t.deleteLater()
            self._sidebar_ram_poll_timer = None
            self._sidebar_ram_cleaning = False
            msg = detail if detail else ("Кэш RAM очищен" if ok else "Не удалось очистить RAM")
            self.show_toast("Очистка RAM", msg[:140], SVG_RAM)
            hud = getattr(self, "hud_widget", None)
            if hud is not None and hasattr(hud, "show_quiet_notification"):
                try:
                    hud.show_quiet_notification("Очистка RAM", msg[:140], severity="success" if ok else "warning")
                except Exception:
                    pass
            self._update_telemetry()

        poll_t.timeout.connect(_check_done)
        poll_t.start()
        threading.Thread(target=_bg_clean, daemon=True, name="SidebarRamClean").start()

    def _start_telemetry_timer(self):
        self.telemetry_timer = QTimer(self)
        self.telemetry_timer.setInterval(2500)
        self.telemetry_timer.timeout.connect(self._update_telemetry)
        self.telemetry_timer.start()
        # Лёгкий опрос амплитуды бита для живой короны чёрной дыры
        self._beat_sync_timer = QTimer(self)
        self._beat_sync_timer.setInterval(65)
        self._beat_sync_timer.timeout.connect(self._sync_black_hole_beat)
        self._beat_sync_timer.start()
        self._update_telemetry()

    def _sync_black_hole_beat(self) -> None:
        es = getattr(self, "empty_state_widget", None)
        bh = getattr(es, "core_widget", None) if es is not None else None
        if bh is None or not bh.isVisible() or not bh._timer.isActive():
            return
        hud = getattr(self, "hud_widget", None)
        ctrl = getattr(self, "music_player_ctrl", None)
        playing = ctrl is not None and str(getattr(ctrl, "playback_status", "idle")).lower() == "playing"
        lvl = 0.0
        if playing:
            if hud is not None and hasattr(hud, "get_beat_level"):
                lvl = float(hud.get_beat_level())
            if lvl <= 0.01:
                lvl = 0.35 + 0.3 * abs(math.sin(time.monotonic() * 4.5))
        bh.set_audio_level(lvl)

    def _update_telemetry(self):
        try:
            snap = self.telemetry.get_snapshot()
            cpu = max(1, min(100, int(snap.cpu_percent)))
            ram = max(1, min(100, int(snap.ram_percent)))
            gpu = max(0, min(100, int(snap.gpu_percent)))
            cpu_t = int(snap.cpu_temp_c) if snap.cpu_temp_c > 0 else 42
            gpu_t = int(snap.gpu_temp_c) if snap.gpu_temp_c > 0 else 35

            self.cpu_bar.setValue(cpu)
            self.cpu_val.setText(f"{cpu}% • {cpu_t}°C")
            self.ram_bar.setValue(ram)
            self.ram_val.setText(f"{ram}%")
            self.gpu_bar.setValue(gpu)
            self.gpu_val.setText(f"{gpu}% • {gpu_t}°C")

            self._refresh_top_procs_tooltip_async()
            top_txt = getattr(self, "_top_procs_cache", "")
            cpu_tt = f"AMD Ryzen 5 2600X\nНагрузка: {cpu}%\nТемпература: {cpu_t}°C\nЧастота: ~{int(snap.cpu_freq_mhz)} МГц"
            if top_txt:
                cpu_tt += f"\n\n{top_txt}"
            self.cpu_bar.setToolTip(cpu_tt)
            self.cpu_val.setToolTip(cpu_tt)

            if snap.gpu_name:
                tt = f"{snap.gpu_name}\nНагрузка: {gpu}%\nТемпература: {gpu_t}°C\nПамять: {snap.gpu_mem_used_mb} / {snap.gpu_mem_total_mb} МБ"
                if top_txt:
                    tt += f"\n\n{top_txt}"
                self.gpu_bar.setToolTip(tt)
                self.gpu_val.setToolTip(tt)

            # Температурная индикация фотонного кольца чёрной дыры (>80°C -> янтарно-оранжевый)
            es = getattr(self, "empty_state_widget", None)
            bh = getattr(es, "core_widget", None) if es is not None else None
            if bh is not None and hasattr(bh, "set_hardware_temp"):
                bh.set_hardware_temp(float(max(cpu_t, gpu_t)))

            # Live System Uptime calculation
            if hasattr(self, "uptime_val") and psutil:
                try:
                    boot_t = psutil.boot_time()
                    up_sec = int(time.time() - boot_t)
                    hrs = up_sec // 3600
                    mins = (up_sec % 3600) // 60
                    self.uptime_val.setText(f"{hrs}ч {mins}м")
                except Exception:
                    pass

            if getattr(self, "hud_widget", None) is not None and self.hud_widget.isVisible():
                self.hud_widget.set_telemetry_snapshot(snap)

            if hasattr(self, "empty_state_widget") and hasattr(self.empty_state_widget, "update_live_telemetry"):
                try:
                    ram_u = float(getattr(snap, "ram_used_gb", 0.0) or 0.0)
                    ram_t = float(getattr(snap, "ram_total_gb", 0.0) or 0.0)
                    if ram_t <= 0.0 and psutil:
                        vm = psutil.virtual_memory()
                        ram_u = vm.used / (1024 ** 3)
                        ram_t = vm.total / (1024 ** 3)
                    self.empty_state_widget.update_live_telemetry(
                        cpu_pct=cpu,
                        cpu_temp=cpu_t,
                        ram_pct=ram,
                        ram_used_gb=ram_u,
                        ram_total_gb=ram_t,
                        gpu_temp=gpu_t,
                    )
                except Exception:
                    pass

            # v2.1: периодическая оценка авто-профилей и температурных алертов (не чаще 1 раза в 3 тика)
            self._v21_eval_tick = getattr(self, "_v21_eval_tick", 0) + 1
            if self._v21_eval_tick % 3 == 0:
                self._evaluate_v21_background_monitors(snap)
        except Exception:
            pass

    def _push_music_to_discord_rpc(self) -> None:
        rpc = getattr(self, "discord_rpc", None)
        ctrl = self._active_music_ctrl()
        if rpc is None or ctrl is None:
            return
        meta = ctrl.current_track_meta()
        status = getattr(ctrl, "playback_status", "idle")
        q_mode = getattr(ctrl, "queue_mode", "wave")
        ctx = "Моя волна" if q_mode == "wave" else "Плейлист"
        pos_ms = 0
        dur_ms = int(getattr(meta, "duration_ms", 0) or 0) if meta is not None else 0
        player = getattr(ctrl, "_player", None)
        if player is not None:
            try:
                pos_ms = int(player.position())
                p_dur = int(player.duration())
                if p_dur > 0:
                    dur_ms = p_dur
            except Exception:
                pass
        if meta is not None:
            t_title = getattr(meta, "title", "") or "NoiraMusic"
            t_art = getattr(meta, "artist_str", "") or ", ".join(getattr(meta, "artists", None) or [])
            if hasattr(self, "empty_state_widget") and hasattr(self.empty_state_widget, "update_last_track"):
                self.empty_state_widget.update_last_track(f"{t_art} — {t_title}".strip(" —"))
            rpc.update_music_state(
                status=status,
                title=getattr(meta, "title", "") or "NoiraMusic",
                artist=getattr(meta, "artist_str", "") or ", ".join(getattr(meta, "artists", None) or []),
                album=getattr(meta, "album_title", "") or "",
                cover_url=getattr(meta, "cover_url", "") or "",
                pos_ms=pos_ms,
                dur_ms=dur_ms,
            )
        else:
            rpc.update_music_state(status="idle")

    def _open_blackbox_logs_dir(self) -> None:
        try:
            if getattr(self, "pc_blackbox", None) is not None:
                log_dir = self.pc_blackbox.log_dir
            else:
                log_dir = Path(__file__).resolve().parent.parent / "logs" / "pc_blackbox"
            log_dir.mkdir(parents=True, exist_ok=True)
            os.startfile(str(log_dir))
        except Exception:
            pass

    def _show_blackbox_snapshot_dialog(self) -> None:
        import json as _json
        from PySide6.QtWidgets import QDialog, QPlainTextEdit
        bb = getattr(self, "pc_blackbox", None)
        snap = bb.read_last_crash_snapshot() if bb is not None else None
        title = "Снимок перед прошлым выключением"
        if snap is None:
            title = "Текущий снимок «Чёрного ящика» (сбоев не зафиксировано)"
            if bb is not None and bb.live_path.exists():
                try:
                    snap = _json.loads(bb.live_path.read_text(encoding="utf-8", errors="ignore"))
                except Exception:
                    snap = None
        dlg = QDialog(self)
        dlg.setWindowTitle(title)
        dlg.resize(520, 420)
        dlg.setStyleSheet(
            "QDialog { background: #050507; color: #F4F4F5; border: 1px solid #22222A; }"
            "QPlainTextEdit { background: #0B0B0E; color: #E4E4E7; border: 1px solid #18181D; border-radius: 8px; "
            "font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 11px; padding: 10px; }"
        )
        v = QVBoxLayout(dlg)
        v.setContentsMargins(16, 16, 16, 16)
        v.setSpacing(10)
        hdr = QLabel(title)
        hdr.setStyleSheet("font-size: 14px; font-weight: 600; color: #F4F4F5; background: transparent;")
        v.addWidget(hdr)
        txt = QPlainTextEdit()
        txt.setReadOnly(True)
        txt.setPlainText(_json.dumps(snap, ensure_ascii=False, indent=2) if snap else "Снимков пока нет.")
        v.addWidget(txt, 1)
        close_btn = QPushButton("Закрыть")
        close_btn.setProperty("variant", "secondary")
        close_btn.clicked.connect(dlg.accept)
        v.addWidget(close_btn, 0, Qt.AlignmentFlag.AlignRight)
        dlg.exec()

    def _sync_clip_buffer_from_settings(self):
        if getattr(self, "_is_closing", False):
            return
        try:
            v21_cfg = self.settings_mgr.get_v21_automation_settings()
            if v21_cfg.get("clips_buffer_enabled", False):
                ok, msg = global_clip_recorder.start_buffer()
                emit_event("noira", "INFO" if ok else "WARNING", "ClipRecorder", msg)
            else:
                global_clip_recorder.stop_buffer()
        except Exception as exc:
            emit_error("noira", "ClipRecorder", "Ошибка управления буфером клипов", exc=exc)

    def _on_v21_automation_changed(self, cfg: dict):
        self._sync_clip_buffer_from_settings()

    def _evaluate_v21_background_monitors(self, snap):
        # Неблокирующий монитор перегрева, свободного места и автовосстановление буфера клипов
        try:
            v21_cfg = self.settings_mgr.get_v21_automation_settings()
            if (
                v21_cfg.get("clips_buffer_enabled", False)
                and not getattr(global_clip_recorder, "_stopped_by_user", False)
                and not global_clip_recorder.is_running()
            ):
                ok_rec, msg_rec = global_clip_recorder.start_buffer()
                emit_event("noira", "INFO" if ok_rec else "WARNING", "ClipRecorder", msg_rec)
            if not v21_cfg.get("alerts_enabled", True):
                return
            free_gb = 999.0
            if psutil:
                drive_root = os.path.splitdrive(str(BASE_DIR))[0] or "C:"
                usage = psutil.disk_usage(drive_root + "\\")
                free_gb = round(usage.free / (1024 ** 3), 2)
            alerts = global_telemetry_alerts.evaluate(
                cpu_temp_c=float(getattr(snap, "cpu_temp_c", 0.0) or 0.0),
                gpu_temp_c=float(getattr(snap, "gpu_temp_c", 0.0) or 0.0),
                disk_free_gb=free_gb,
                enabled=True,
                cpu_threshold=int(v21_cfg.get("alert_cpu_temp_c", 85)),
                gpu_threshold=int(v21_cfg.get("alert_gpu_temp_c", 85)),
                disk_threshold_gb=float(v21_cfg.get("alert_disk_free_gb", 10)),
                net_probe_fn=lambda: True,
            )
            for al in alerts:
                emit_event("noira", al.severity, "TelemetryAlert", al.title, al.message)
                self.show_toast(al.title, al.message, SVG_INFO)
        except Exception:
            pass

    # -------------------------------------------------------------------------
    # Todo & Timers Engine
    # -------------------------------------------------------------------------
    def _start_todo_timer(self):
        self.todo_timer = QTimer(self)
        self.todo_timer.setInterval(1000)
        self.todo_timer.timeout.connect(self._on_todo_tick)
        self.todo_timer.start()

    def _on_todo_tick(self):
        try:
            triggered = self.todo_service.tick_second()
            if hasattr(self, "todo_view"):
                self.todo_view.update_timers()
            for t in triggered:
                self._on_task_triggered(t)
        except Exception:
            pass

    def _on_task_triggered(self, task: TaskItemDTO):
        if task.notify_mode in ["sound_and_popup", "sound_only"]:
            self.todo_service.ringer.start_ringing()

        if task.notify_mode in ["sound_and_popup", "popup_only"]:
            self.show_toast(
                title="Время вышло!" if task.task_type == "timer" else "Сработал сигнал!",
                message=f"{task.get_type_label()}: {task.title}",
                icon_svg=SVG_INFO
            )
            dlg = AlarmTriggerDialog(task, self.todo_service, self)
            dlg.exec()
        elif task.notify_mode == "sound_only":
            self.show_toast(
                title="Звуковой сигнал!",
                message=f"{task.get_type_label()}: {task.title}",
                icon_svg=SVG_INFO
            )

        if hasattr(self, "todo_view"):
            self.todo_view.refresh_view()

    # -------------------------------------------------------------------------
    # Toast Notification System
    # -------------------------------------------------------------------------
    def show_toast(self, title: str, message: str, icon_svg: str = ""):
        if not icon_svg:
            icon_svg = SVG_INFO
        if self.toast:
            try:
                self.toast.close()
            except Exception:
                pass
        self.toast = ToastNotification(self, title, message, icon_svg, accent_hex=self._accent_color())
        self.toast.show_toast(duration_ms=2800)

    # -------------------------------------------------------------------------
    # User Interactions & Handlers
    # -------------------------------------------------------------------------
    def _on_sidebar_item_clicked(self, name: str, button: QPushButton):
        accent = self._accent_color()
        for btn, orig_text, svg_code in getattr(self, "sidebar_btn_registry_full", []):
            is_target = (btn == button)
            was_active = (btn.property("active") == "true")
            if is_target != was_active:
                btn.setProperty("active", "true" if is_target else "false")
                btn.setIcon(create_svg_icon(svg_code, accent if is_target else "#A1A1AA", "#FFFFFF", 16))
                btn.style().unpolish(btn)
                btn.style().polish(btn)

        self._move_sliding_indicator(button)

        tab_idx = resolve_sidebar_tab_index(name)
        if tab_idx is None:
            self.show_toast(
                title="Раздел в разработке",
                message=f"Раздел «{name}» будет доступен в следующем обновлении.",
                icon_svg=SVG_INFO
            )
            return

        self._ensure_tab_loaded(tab_idx)
        self.stacked_widget.setCurrentIndexAnimated(tab_idx)
        self._sync_mini_player_slot(tab_idx)
        self._update_chat_empty_state()
        if tab_idx == 2:
            QTimer.singleShot(160, self.memory_view.refresh_view)
        elif tab_idx == 3:
            QTimer.singleShot(160, self.disk_view.refresh_drives)
        elif tab_idx == 4:
            QTimer.singleShot(160, self.todo_view.refresh_view)
        elif tab_idx == 5 and getattr(self, "scenario_view", None) is not None:
            QTimer.singleShot(160, self.scenario_view.refresh_view)
        elif tab_idx == 6 and getattr(self, "settings_view", None) is not None:
            QTimer.singleShot(160, self.settings_view.refresh_view)
        elif tab_idx == 7 and getattr(self, "integrations_view", None) is not None:
            QTimer.singleShot(40, self.integrations_view.refresh_view)
        elif tab_idx == 9 and getattr(self, "music_player_view", None) is not None:
            self.music_player_view.refresh_playlists()
            self.music_player_view.refresh_tracks()

    def _on_integrations_clicked(self):
        accent = self._accent_color()
        self._ensure_tab_loaded(7)
        self.stacked_widget.setCurrentIndexAnimated(7)
        self._sync_mini_player_slot(7)
        self._update_chat_empty_state()
        if getattr(self, "integrations_view", None) is not None:
            QTimer.singleShot(40, self.integrations_view.refresh_view)
        target_btn = None
        for btn, orig_text, svg_code in getattr(self, "sidebar_btn_registry_full", []):
            is_int = "ИНТЕГРАЦИИ" in orig_text.upper()
            if is_int:
                target_btn = btn
            if btn.property("active") != ("true" if is_int else "false"):
                btn.setProperty("active", "true" if is_int else "false")
                btn.setIcon(create_svg_icon(svg_code, accent if is_int else "#A1A1AA", "#FFFFFF", 16))
                btn.style().unpolish(btn)
                btn.style().polish(btn)
        if target_btn is not None:
            self._move_sliding_indicator(target_btn)
        elif hasattr(self, 'sliding_indicator'):
            self.sliding_indicator.hide()

    def _switch_to_chat(self):
        accent = self._accent_color()
        self.stacked_widget.setCurrentIndexAnimated(0)
        self._sync_mini_player_slot(0)
        self._update_chat_empty_state()
        for btn, orig_text, svg_code in getattr(self, "sidebar_btn_registry_full", []):
            is_chat = any(k in orig_text.upper() for k in ("ДИАЛОГ", "CHAT"))
            was_active = (btn.property("active") == "true")
            if is_chat != was_active:
                btn.setProperty("active", "true" if is_chat else "false")
                btn.setIcon(create_svg_icon(svg_code, accent if is_chat else "#A1A1AA", "#FFFFFF", 16))
                btn.style().unpolish(btn)
                btn.style().polish(btn)
            if is_chat:
                self._move_sliding_indicator(btn)

    def _open_rename_dialog(self):
        dlg = RenameComputerDialog(self.computer_name, self)
        dlg.name_changed.connect(self._on_computer_renamed)
        dlg.exec()

    def _on_computer_renamed(self, new_name: str):
        self.computer_name = new_name
        self.settings_mgr.set_computer_name(new_name)

        self.comp_btn.setText(f"  {self.computer_name}")
        self.show_toast(
            title="Имя обновлено",
            message=f"Отображаемое имя ПК изменено на: {new_name}",
            icon_svg=SVG_CHECK
        )
        self._add_system_chat_note(f"Имя компьютера изменено на «{new_name}».")

    def _open_user_profile_dialog(self):
        dlg = UserProfileDialog(self.user_name, self.computer_name, self)
        dlg.exec()

    def _on_chip_clicked(self, query: str):
        self.chat_input.setPlainText(query)
        self._handle_send()

    def _add_system_chat_note(self, text: str):
        clean_text = text.replace("**", "").strip()
        note = QLabel(f"— {clean_text} —")
        note.setAlignment(Qt.AlignCenter)
        note.setWordWrap(True)
        note.setStyleSheet("color: #71717A; font-size: 12px; font-weight: 500; margin: 8px 0; background: transparent;")
        self.chat_vbox.addWidget(note)
        self._update_chat_empty_state()
        self._scroll_to_bottom()

    def _handle_send(self):
        text = self.chat_input.toPlainText().strip()
        img_path = getattr(self, "_attached_image_path", "")
        if not text and not img_path:
            return
        if not text and img_path:
            text = "Опиши это изображение."
        self.chat_input.clear()
        self._submit_chat_prompt(text, from_voice=False)

    def _on_mini_player_visibility_changed(self, visible: bool) -> None:
        glob_wrap = getattr(self, "_global_mini_slot_wrap", None)
        if glob_wrap is None:
            return
        cur = getattr(self, "_current_main_tab_idx", 0)
        glob_wrap.setVisible(bool(visible) and cur not in (0, 9))

    def _sync_mini_player_slot(self, tab_idx: int) -> None:
        self._current_main_tab_idx = int(tab_idx)
        mp = getattr(self, "global_mini_player", None)
        chat_slot = getattr(self, "_chat_mini_slot", None)
        glob_slot = getattr(self, "_global_mini_slot", None)
        glob_wrap = getattr(self, "_global_mini_slot_wrap", None)
        if mp is None or chat_slot is None or glob_slot is None or glob_wrap is None:
            return
        if tab_idx == 9:
            mp.set_on_music_tab(True)
            glob_wrap.setVisible(False)
            return
        if tab_idx == 0:
            if glob_slot.indexOf(mp) >= 0:
                glob_slot.removeWidget(mp)
            if chat_slot.indexOf(mp) < 0:
                chat_slot.addWidget(mp)
            glob_wrap.setVisible(False)
            mp.set_on_music_tab(False)
        else:
            if chat_slot.indexOf(mp) >= 0:
                chat_slot.removeWidget(mp)
            if glob_slot.indexOf(mp) < 0:
                glob_slot.addWidget(mp)
            mp.set_on_music_tab(False)
            glob_wrap.setVisible(mp._status in ("playing", "paused") and not (
                bool(mp._dismissed_key) and mp._dismissed_key == (mp._track_key or "__current__")
            ))

    def _post_music_dialog_reply(self, reply_text: str, intent: str = "NOIRA_MUSIC") -> None:
        resp_card = AIMessageCard(reply_text, intent=intent, accent_hex=self._accent_color())
        resp_card.speak_requested.connect(lambda t: self._start_tts_reply(t, force=True))
        self.chat_vbox.addWidget(resp_card)
        self._update_chat_empty_state()
        play_bubble_entrance(resp_card)
        self._scroll_to_bottom(force=True)
        if getattr(self, "hud_widget", None) is not None and (self.hud_widget.isVisible() or getattr(self, "_last_hud_command_pending", False)):
            self.hud_widget.show_response(reply_text)
        if getattr(self, "_last_prompt_was_voice", False) and self._is_tts_output_enabled():
            clean_tts = re.sub(r"[*_`🎵▶⏸⏭⏮✦♥♡👎]+", "", reply_text).strip()
            if clean_tts:
                self._start_tts_reply(clean_tts)

    def _submit_chat_prompt(self, text: str, from_voice: bool = False):
        text = (text or "").strip()
        if not text:
            return

        # Secret Overdrive command intercepted silently before LLM / Discord
        if text.lower() in ("/overdrive", "!overdrive"):
            self._toggle_overdrive_mode()
            self.chat_input.setFocus()
            return

        # Локальная контекстная память: обучение в чате («запомни: ...») и алиасы
        try:
            from contextual_memory import get_contextual_memory
            _mem = get_contextual_memory()
            learned, learn_reply = _mem.try_learn_from_chat(text)
            if learned:
                user_card = UserMessageCard(text, accent_hex=self._accent_color())
                self.chat_vbox.addWidget(user_card)
                ai_card = AIMessageCard(learn_reply, accent_hex=self._accent_color())
                self.chat_vbox.addWidget(ai_card)
                self._update_chat_empty_state()
                self._scroll_to_bottom(force=True)
                return
            matched_al = _mem.match_alias(text)
            if matched_al and matched_al.get("action"):
                text = str(matched_al["action"])
        except Exception:
            pass

        self._last_prompt_was_voice = bool(from_voice)
        self._last_submitted_prompt = text
        input_mode = "voice" if from_voice else "text"
        self.send_btn.setEnabled(False)

        # 1. Add user message with entrance animation
        user_card = UserMessageCard(text, accent_hex=self._accent_color())
        self.chat_vbox.addWidget(user_card)
        self._update_chat_empty_state()
        play_bubble_entrance(user_card)
        self._scroll_to_bottom(force=True)

        # 2. Если введена команда для Discord-бота (!say, !play, !status, !volume...),
        #    но пропускаем встроенные slash-команды Ноиры (/gemini, /ag, /screen)
        low_t = text.lower()
        _noira_builtin_prefixes = (
            "/gemini", "!gemini", "/ag", "/ag_status", "/agstatus", "/screen",
        )
        is_noira_builtin = any(
            low_t == p or low_t.startswith(p + " ") or low_t.startswith(p + ":")
            for p in _noira_builtin_prefixes
        )
        if text.startswith("/") and not is_noira_builtin:
            parts = text.split(None, 1)
            if getattr(self, "event_bus", None) is not None:
                self.event_bus.publish("bot.command", {
                    "command": parts[0].lower(),
                    "args": parts[1] if len(parts) > 1 else "",
                    "source": "chat",
                })
            self.send_btn.setEnabled(True)
            self.chat_input.setFocus()
            return
        if text.startswith("!") and not is_noira_builtin:
            try:
                from discord_service import global_discord_service
                ok, res_msg = global_discord_service.execute_command(text)
                card_msg = (
                    res_msg
                    if from_voice
                    else f"**Команда Discord передана боту:** `{text}`\n\n**Процесс выполнения:**\n1. Команда передана через мост Discord-сервиса.\n2. Результат: {res_msg}"
                )
                resp_card = AIMessageCard(card_msg, intent="DISCORD_CMD", accent_hex=self._accent_color())
                resp_card.speak_requested.connect(lambda t: self._start_tts_reply(t, force=True))
                self.chat_vbox.addWidget(resp_card)
                self._update_chat_empty_state()
                play_bubble_entrance(resp_card)
                self._append_chat_history(text, card_msg, intent="DISCORD_CMD")
                if getattr(self, "hud_widget", None) is not None and (self.hud_widget.isVisible() or getattr(self, "_last_hud_command_pending", False)):
                    self.hud_widget.show_response(res_msg)
                self._last_hud_command_pending = False
                self._scroll_to_bottom(force=True)
                self.send_btn.setEnabled(True)
                self.chat_input.setFocus()
                if self._last_prompt_was_voice:
                    self._last_prompt_was_voice = False
                    if self._is_tts_output_enabled():
                        self._start_tts_reply(res_msg)
                    else:
                        self._finish_voice_turn()
                return
            except Exception as e_cmd:
                logger.warning(f"Ошибка выполнения команды из чата: {e_cmd}")

        # 2.5 Прямое управление NoiraMusic из диалога и голоса (строго в главном Qt-потоке)
        md_ctrl = getattr(self, "_music_dialog_ctrl", None)
        if md_ctrl is not None:
            music_res = md_ctrl.try_handle(text)
            if music_res is not None:
                _ok, music_reply = music_res
                resp_card = AIMessageCard(music_reply, intent="NOIRA_MUSIC", accent_hex=self._accent_color())
                resp_card.speak_requested.connect(lambda t: self._start_tts_reply(t, force=True))
                self.chat_vbox.addWidget(resp_card)
                self._update_chat_empty_state()
                play_bubble_entrance(resp_card)
                self._append_chat_history(text, music_reply, intent="NOIRA_MUSIC")
                if getattr(self, "hud_widget", None) is not None and (self.hud_widget.isVisible() or getattr(self, "_last_hud_command_pending", False)):
                    self.hud_widget.show_response(music_reply)
                self._last_hud_command_pending = False
                self._scroll_to_bottom(force=True)
                self.send_btn.setEnabled(True)
                self.chat_input.setFocus()
                if self._last_prompt_was_voice:
                    self._last_prompt_was_voice = False
                    if self._is_tts_output_enabled():
                        clean_tts = re.sub(r"[*_`🎵▶⏸⏭⏮✦♥♡👎]+", "", music_reply).strip()
                        self._start_tts_reply(clean_tts)
                    else:
                        self._finish_voice_turn()
                return

        # 3. Add typing indicator with entrance animation
        self.typing_card = TypingIndicatorCard(accent_hex=self._accent_color())
        self.chat_vbox.addWidget(self.typing_card)
        play_bubble_entrance(self.typing_card)
        self._scroll_to_bottom(force=True)

        # 4. Prepare active streaming AI card
        self._current_ai_card = None

        # 5. Launch background worker thread (с прикреплённым изображением Ctrl+V при наличии)
        att_img = getattr(self, "_attached_image_path", "")
        if att_img:
            self._clear_attached_image()
        self.worker = AIWorker(text, self.ai_core, input_mode=input_mode, image_path=att_img)
        self.worker.chunk_received.connect(self._on_ai_chunk)
        self.worker.stream_finished.connect(self._on_ai_stream_finished)
        self.worker.response_ready.connect(self._on_ai_response)
        self.worker.start()

    def _ensure_streaming_card(self):
        if not getattr(self, '_current_ai_card', None):
            if hasattr(self, 'typing_card') and self.typing_card:
                self.chat_vbox.removeWidget(self.typing_card)
                self.typing_card.deleteLater()
                self.typing_card = None
            self._current_ai_card = AIMessageCard("", intent="STREAMING", is_streaming=True, accent_hex=self._accent_color())
            self._current_ai_card.text_step_updated.connect(lambda: self._scroll_to_bottom(force=False))
            self._current_ai_card.speak_requested.connect(lambda t: self._start_tts_reply(t, force=True))
            self.chat_vbox.addWidget(self._current_ai_card)
            self._update_chat_empty_state()
            play_bubble_entrance(self._current_ai_card)
            self._scroll_to_bottom(force=False)

    def _on_ai_chunk(self, chunk: str):
        self._ensure_streaming_card()
        if self._current_ai_card:
            self._current_ai_card.append_chunk(chunk)

    def _on_ai_stream_finished(self):
        if getattr(self, '_current_ai_card', None):
            self._current_ai_card.mark_stream_finished()

    def _on_ai_response(self, res_data):
        if hasattr(self, 'typing_card') and self.typing_card:
            self.chat_vbox.removeWidget(self.typing_card)
            self.typing_card.deleteLater()
            self.typing_card = None

        reply_text = ""
        intent = "OFFLINE"
        media_path = None
        if isinstance(res_data, dict):
            reply_text = res_data.get("text", "") or "Ответ получен."
            intent = res_data.get("intent", "OFFLINE")
            act_res = res_data.get("action_result")
            media_path = res_data.get("media_path") or (act_res.get("file_path") if isinstance(act_res, dict) else None)
            g_status = res_data.get("gemini_status")
            is_web_engine = isinstance(act_res, dict) and act_res.get("engine") == "gemini_web"
            if g_status:
                self._gemini_pill_state = g_status
                cur_eng = getattr(self, "_active_ai_engine", "gemini")
                if cur_eng == "gemini" and not is_web_engine:
                    self._apply_gemini_status_pill(g_status, res_data.get("gemini_error", ""))
                elif cur_eng == "limai":
                    self._refresh_limai_pill()
                elif cur_eng == "gemini_web":
                    self._refresh_gemini_web_pill(state_override=g_status, detail_override=res_data.get("gemini_error", ""))
                self._last_gemini_probe_ts = time.time()
        else:
            reply_text = str(res_data)
            intent = "OFFLINE"

        if not getattr(self, '_current_ai_card', None):
            self._current_ai_card = AIMessageCard(
                reply_text,
                intent=intent,
                is_streaming=True,
                media_path=media_path,
                accent_hex=self._accent_color(),
            )
            self._current_ai_card.text_step_updated.connect(lambda: self._scroll_to_bottom(force=False))
            self._current_ai_card.speak_requested.connect(lambda t: self._start_tts_reply(t, force=True))
            self.chat_vbox.addWidget(self._current_ai_card)
            self._update_chat_empty_state()
            play_bubble_entrance(self._current_ai_card)
            self._current_ai_card.mark_stream_finished()
        else:
            is_web_engine_reply = (
                intent == "GEMINI_WEB_RESPONSE"
                or (isinstance(res_data, dict) and isinstance(res_data.get("action_result"), dict) and res_data["action_result"].get("engine") == "gemini_web")
            )
            cur_shown = getattr(self._current_ai_card, "_displayed_text", "") or ""
            if reply_text and (is_web_engine_reply or "Отправляю запрос" in cur_shown):
                self._current_ai_card.set_text(reply_text)
            self._current_ai_card.update_intent(intent)
            self._current_ai_card.mark_stream_finished()
            if media_path:
                self._current_ai_card.set_media(media_path)

        self._current_ai_card = None
        if getattr(self, "_last_submitted_prompt", ""):
            self._append_chat_history(self._last_submitted_prompt, reply_text, intent=intent, media_path=media_path)
            self._last_submitted_prompt = ""
        if getattr(self, "hud_widget", None) is not None and (self.hud_widget.isVisible() or getattr(self, "_last_hud_command_pending", False)):
            if media_path:
                is_vid = Path(str(media_path)).suffix.lower() in {".mp4", ".webm", ".mov", ".mkv", ".avi"}
                hud_text = (
                    f"{reply_text}\n\nВидео готово — откройте главный чат."
                    if is_vid
                    else f"{reply_text}\n\nКартинка готова — откройте главный чат."
                )
            else:
                hud_text = reply_text
            self.hud_widget.show_response(hud_text)
        self._last_hud_command_pending = False
        self.send_btn.setEnabled(True)
        self.chat_input.setFocus()
        self._scroll_to_bottom(force=False)

        # Если была создана задача через чат, обновляем список задач в реальном времени
        if hasattr(self, "todo_view"):
            self.todo_view.refresh_view()

        # Если команда открыть настройки
        if "открываю раздел «настройки»" in reply_text.lower():
            for btn, orig_text, _svg in getattr(self, "sidebar_btn_registry_full", []):
                if any(k in orig_text.upper() for k in ("НАСТРОЙКИ", "SETTINGS")):
                    self._on_sidebar_item_clicked("НАСТРОЙКИ", btn)
                    break

        # Если команда открыть интеграции
        if "открываю меню «интеграции»" in reply_text.lower():
            self._on_integrations_clicked()

        # Синхронизация переключателя озвучки, если статус изменила голосовая/текстовая команда
        if isinstance(res_data, dict):
            act_res = res_data.get("action_result")
            if isinstance(act_res, dict) and "tts_enabled" in act_res:
                self._set_tts_enabled(bool(act_res["tts_enabled"]), notify=False)

        # Если запрос поступил голосом — озвучиваем (если озвучка включена) и возвращаем VoiceListener в IDLE
        if self._last_prompt_was_voice:
            self._last_prompt_was_voice = False
            if self._is_tts_output_enabled():
                self._start_tts_reply(reply_text)
            else:
                self._finish_voice_turn()

    # -------------------------------------------------------------------------
    # Voice Mode (Hands-Free Wake Word + Silero VAD + STT/TTS) Management
    # -------------------------------------------------------------------------
    def _is_tts_output_enabled(self) -> bool:
        try:
            return bool(self.settings_mgr.get_tts_settings().get("tts_enabled", True))
        except Exception:
            return True

    def _apply_tts_toggle_ui(self, enabled: Optional[bool] = None):
        is_on = self._is_tts_output_enabled() if enabled is None else bool(enabled)
        pal = get_accent_palette(getattr(self, "_overdrive_enabled", False))
        accent = pal["primary"]
        tint = pal["tint"]
        brd = pal["border"]
        soft = pal["soft_text"]
        if hasattr(self, "tts_toggle_pill"):
            if is_on:
                self.tts_toggle_pill.setText("● Озвучка: Вкл")
                self.tts_toggle_pill.setIcon(create_svg_icon(SVG_VOLUME, "#10B981", "#FFFFFF", 13))
                self.tts_toggle_pill.setToolTip(
                    "Голосовой помощник (озвучка): Вкл — нажмите, чтобы отключить"
                )
                self.tts_toggle_pill.setStyleSheet("""
                    #TtsTogglePill {
                        background-color: #121217;
                        border: 1px solid #22222A;
                        border-radius: 8px;
                        padding: 0px 10px;
                        color: #E4E4E7;
                        font-size: 11px;
                        font-weight: 500;
                    }
                    #TtsTogglePill:hover {
                        border: 1px solid #32323E;
                        color: #FFFFFF;
                    }
                """)
            else:
                self.tts_toggle_pill.setText("Озвучка: Выкл")
                self.tts_toggle_pill.setIcon(create_svg_icon(SVG_VOLUME_MUTE, "#71717A", "#FFFFFF", 13))
                self.tts_toggle_pill.setToolTip(
                    "Голосовой помощник (озвучка): Выкл — только текст в чате"
                )
                self.tts_toggle_pill.setStyleSheet("""
                    #TtsTogglePill {
                        background-color: #0B0B0E;
                        border: 1px solid #18181D;
                        border-radius: 8px;
                        padding: 0px 10px;
                        color: #A1A1AA;
                        font-size: 11px;
                        font-weight: 500;
                    }
                    #TtsTogglePill:hover {
                        border: 1px solid #272730;
                        background-color: #121217;
                        color: #FFFFFF;
                    }
                """)
            self.tts_toggle_pill.setIconSize(QSize(13, 13))

        if getattr(self, "tray_tts_action", None):
            self.tray_tts_action.setText("Озвучка ответов: Вкл" if is_on else "Озвучка ответов: Выкл")

    def _set_tts_enabled(self, enabled: bool, *, sync_settings_view: bool = True, notify: bool = True):
        is_on = bool(enabled)
        self.settings_mgr.update_tts_settings(tts_enabled=is_on)
        if sync_settings_view and getattr(self, "settings_view", None) is not None and hasattr(self.settings_view, "tts_enabled_cb"):
            cb = self.settings_view.tts_enabled_cb
            was_blocked = cb.blockSignals(True)
            cb.setChecked(is_on)
            cb.blockSignals(was_blocked)
            if hasattr(self.settings_view, "_refresh_voice_capabilities_banner"):
                self.settings_view._refresh_voice_capabilities_banner()

        self._apply_tts_toggle_ui(is_on)

        if not is_on:
            if getattr(self, "tts_speaker", None) and self.tts_speaker.isRunning():
                self.tts_speaker.stop_speaking()
            elif getattr(self, "_voice_state", "off") == STATE_SPEAKING:
                self._finish_voice_turn()
            if notify:
                emit_event("noira", "INFO", "VoiceTTS", "Озвучка голосового помощника отключена (режим без звука)")
        else:
            if notify:
                emit_event("noira", "SUCCESS", "VoiceTTS", "Озвучка голосового помощника включена")
            QTimer.singleShot(250, self._prewarm_xtts_async)

    def _on_tts_toggle_clicked(self):
        new_state = not self._is_tts_output_enabled()
        self._set_tts_enabled(new_state, sync_settings_view=True, notify=True)
        self.show_toast(
            "Озвучка ответов" if new_state else "Озвучка отключена",
            "Ноира будет озвучивать ответы на голосовые запросы."
            if new_state
            else "Ноира больше не озвучивает ответы на голосовые запросы — только текст в чате.",
            SVG_INFO,
        )

    def _on_tts_settings_changed(self, tts_cfg: dict):
        is_on = bool(tts_cfg.get("tts_enabled", True)) if isinstance(tts_cfg, dict) else self._is_tts_output_enabled()
        self._apply_tts_toggle_ui(is_on)
        if not is_on and getattr(self, "tts_speaker", None) and self.tts_speaker.isRunning():
            self.tts_speaker.stop_speaking()
        elif is_on:
            QTimer.singleShot(250, self._prewarm_xtts_async)

    def _prewarm_xtts_async(self):
        if getattr(self, "_is_closing", False):
            return
        tts_cfg = resolve_xtts_config(self.settings_mgr.get_tts_settings())
        if not tts_cfg.get("enabled") or not tts_cfg.get("tts_enabled", True):
            return
        if not global_xtts_client.is_configured(tts_cfg)[0]:
            return
        import threading

        def _warm():
            ok, info = global_xtts_client.ensure_worker_running(tts_cfg, startup_timeout=110.0)
            if ok and isinstance(info, dict):
                emit_event(
                    "noira",
                    "SUCCESS",
                    "VoiceTTS",
                    f"Coqui XTTS-v2 прогрет ({info.get('device')}, {tts_cfg.get('speaker')})",
                )
                try:
                    global_xtts_client.warmup_common_phrases(settings_override=self.settings_mgr.get_tts_settings())
                except Exception:
                    pass

        threading.Thread(target=_warm, daemon=True, name="XTTSPrewarm").start()

    def _init_voice_pipeline(self):
        self._init_tray_icon()
        self._apply_tts_toggle_ui()
        voice_cfg = self.settings_mgr.get_voice_settings()
        if voice_cfg.get("voice_handsfree_enabled", False):
            self._apply_voice_status_ui(STATE_PAUSED, "Запуск голосового режима...")
            QTimer.singleShot(800, lambda: self._sync_voice_listener_from_settings(force_start=True))
        else:
            self._apply_voice_status_ui("off", "Hands-Free отключён в настройках")
        if self._is_tts_output_enabled():
            QTimer.singleShot(1400, self._prewarm_xtts_async)

    def _init_tray_icon(self):
        try:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return
            tray = QSystemTrayIcon(self.windowIcon(), self)
            tray_menu = QMenu(self)
            act_show = tray_menu.addAction("Открыть окно NoiraLimai")
            act_show.triggered.connect(lambda: (self.showNormal(), self.raise_(), self.activateWindow()))
            act_mic = tray_menu.addAction("Активировать микрофон (Push-to-Talk)")
            act_mic.triggered.connect(self._on_voice_mic_clicked)
            self.tray_tts_action = tray_menu.addAction(
                "Озвучка ответов: Вкл" if self._is_tts_output_enabled() else "Озвучка ответов: Выкл"
            )
            self.tray_tts_action.triggered.connect(self._on_tts_toggle_clicked)
            tray_menu.addSeparator()
            act_quit = tray_menu.addAction("Закрыть ассистента")
            act_quit.triggered.connect(self.close)
            tray.setContextMenu(tray_menu)
            tray.setToolTip("NoiraLimai — Голос: Выкл")
            tray.show()
            self.tray_icon = tray
        except Exception as exc:
            logger.debug(f"Системный трей недоступен: {exc}")

    def _start_voice_listener(self, voice_cfg: dict):
        self._stop_voice_listener()
        self.voice_listener = VoiceListener(
            wake_word_model=voice_cfg.get("wake_word_model", NOIRA_MODEL_ID),
            wake_word_threshold=float(voice_cfg.get("wake_word_threshold", 0.5)),
            vad_threshold=float(voice_cfg.get("vad_threshold", 0.5)),
            silence_timeout_sec=float(voice_cfg.get("vad_silence_timeout", 1.2)),
            input_device_index=voice_cfg.get("input_device_index", None),
            parent=self,
        )
        self.voice_listener.state_changed.connect(self._on_voice_state_changed)
        self.voice_listener.wake_word_detected.connect(self._on_wake_word_detected)
        self.voice_listener.speech_captured.connect(self._on_voice_speech_captured)
        self.voice_listener.wake_utterance_captured.connect(self._on_wake_utterance_captured)
        self.voice_listener.error_occurred.connect(self._on_voice_error)
        self.voice_listener.start()

    def _stop_voice_listener(self):
        self._manual_listen_pending = False
        if getattr(self, "voice_listener", None):
            try:
                self.voice_listener.stop_listener(timeout_ms=2000)
            except Exception:
                pass
            self.voice_listener = None
        if getattr(self, "_voice_state", "off") != "off":
            self._apply_voice_status_ui("off", "Голосовой режим остановлен")

    def _sync_voice_listener_from_settings(self, force_start: bool = False):
        if getattr(self, "_is_closing", False):
            return
        voice_cfg = self.settings_mgr.get_voice_settings(reload_from_disk=True)
        enabled = bool(voice_cfg.get("voice_handsfree_enabled", False))
        if not enabled and not force_start:
            self._stop_voice_listener()
            return

        if self.voice_listener and self.voice_listener.isRunning():
            need_restart = self.voice_listener.update_config(
                wake_word_model=voice_cfg.get("wake_word_model"),
                wake_word_threshold=voice_cfg.get("wake_word_threshold"),
                vad_threshold=voice_cfg.get("vad_threshold"),
                silence_timeout_sec=voice_cfg.get("vad_silence_timeout"),
                input_device_index=voice_cfg.get("input_device_index"),
            )
            if not need_restart:
                return
        self._start_voice_listener(voice_cfg)

    def _on_voice_settings_changed(self, voice_cfg: dict):
        self._warned_missing_wakeword = False
        self._sync_voice_listener_from_settings(force_start=False)
        self._apply_tts_toggle_ui()
        if not self._is_tts_output_enabled() and getattr(self, "tts_speaker", None) and self.tts_speaker.isRunning():
            self.tts_speaker.stop_speaking()
        if isinstance(voice_cfg, dict) and voice_cfg.get("voice_handsfree_enabled") and self._is_tts_output_enabled():
            QTimer.singleShot(500, self._prewarm_xtts_async)

    def _on_voice_mic_clicked(self):
        cur_state = getattr(self, "_voice_state", "off")
        if cur_state == STATE_SPEAKING and getattr(self, "tts_speaker", None):
            self.tts_speaker.stop_speaking()
            return
        if cur_state == STATE_PROCESSING:
            return
        if cur_state == STATE_LISTENING and self.voice_listener and self.voice_listener.isRunning():
            self._finish_voice_turn()
            return

        if self.voice_listener and self.voice_listener.isRunning():
            self.voice_listener.trigger_manual_listening()
            return

        voice_cfg = self.settings_mgr.get_voice_settings(reload_from_disk=True)
        self._manual_listen_pending = True
        self._apply_voice_status_ui(STATE_PAUSED, "Инициализация микрофона...")
        self._start_voice_listener(voice_cfg)

    def _on_voice_state_changed(self, state: str):
        self._apply_voice_status_ui(state)
        if self._manual_listen_pending and state in (STATE_IDLE, STATE_PAUSED):
            self._manual_listen_pending = False
            if self.voice_listener and self.voice_listener.isRunning():
                self.voice_listener.trigger_manual_listening()
        elif state == STATE_ERROR:
            self._manual_listen_pending = False

    def _apply_voice_status_ui(self, state: str, detail: str = ""):
        norm = state if state in _VOICE_PILL_STATES else "off"
        self._voice_state = norm
        if detail:
            self._voice_state_detail = detail

        label, dot_color, text_color, bg_color, border_color = _VOICE_PILL_STATES[norm]
        accent = self._accent_color()
        if hasattr(self, "voice_header_pill"):
            self.voice_header_pill.setText(label)
            self.voice_header_pill.setIcon(create_svg_icon(SVG_MIC, dot_color, "#FFFFFF", 13))
            self.voice_header_pill.setStyleSheet(f"""
                #VoiceHeaderPill {{
                    background-color: {bg_color};
                    border: 1px solid {border_color};
                    border-radius: 8px;
                    padding: 0px 10px;
                    color: {text_color};
                    font-size: 11px;
                    font-weight: 500;
                }}
                #VoiceHeaderPill:hover {{
                    border: 1px solid {dot_color};
                    color: #FFFFFF;
                }}
            """)
            if detail:
                self.voice_header_pill.setToolTip(detail)
            else:
                self.voice_header_pill.setToolTip(f"{label} — нажмите для голосового ввода / остановки")

        if hasattr(self, "voice_btn"):
            self.voice_btn.setIcon(create_svg_icon(SVG_MIC, dot_color if norm != "off" else "#A1A1AA", "#FFFFFF", 16))
            is_active_voice = norm in (STATE_IDLE, STATE_LISTENING, STATE_PROCESSING, STATE_SPEAKING)
            ring_border = accent if is_active_voice else "transparent"
            self.voice_btn.setStyleSheet(f"""
                #VoiceMicButton {{
                    background-color: {bg_color if is_active_voice else "transparent"};
                    border: 1px solid {ring_border};
                    border-radius: 10px;
                }}
                #VoiceMicButton:hover {{
                    border: 1px solid {accent};
                    background-color: #121217;
                }}
            """)

        if hasattr(self, "empty_state_widget"):
            self.empty_state_widget.set_voice_listening(norm == STATE_LISTENING)
        if getattr(self, "music_player_ctrl", None) is not None and hasattr(self.music_player_ctrl, "ducking"):
            try:
                self.music_player_ctrl.ducking.set_voice_listening(norm == STATE_LISTENING)
            except Exception:
                pass

        if getattr(self, "tray_icon", None):
            self.tray_icon.setToolTip(f"NoiraLimai — {label}")
        if getattr(self, "hud_widget", None) is not None:
            self.hud_widget.set_voice_state(norm, dot_color, detail or label)

    def _on_wake_word_detected(self, label: str):
        emit_event("noira", "SUCCESS", "VoiceMode", f"Активация: {label}")
        if self._voice_state != STATE_LISTENING:
            self._apply_voice_status_ui(STATE_LISTENING, f"Ключевое слово: {label}")

    def _cleanup_stt_worker(self, worker):
        if getattr(self, "stt_worker", None) is worker:
            self.stt_worker = None
        if worker in getattr(self, "_retired_stt_workers", []):
            self._retired_stt_workers.remove(worker)
        try:
            worker.deleteLater()
        except Exception:
            pass

    def _retire_active_stt_worker(self):
        old_worker = getattr(self, "stt_worker", None)
        if old_worker is not None:
            self.stt_worker = None
            if old_worker.isRunning() and old_worker not in self._retired_stt_workers:
                self._retired_stt_workers.append(old_worker)

    def _on_voice_speech_captured(self, wav_bytes: bytes):
        if getattr(self, "stt_worker", None) and self.stt_worker.isRunning():
            return
        self._pending_wake_wav = None
        stt_cfg = self.settings_mgr.get_stt_settings()
        worker = SpeechToTextWorker(
            wav_bytes,
            language="ru-RU",
            stt_engine=stt_cfg.get("stt_engine", "auto"),
            whisper_model=stt_cfg.get("stt_whisper_model", "base"),
            parent=self,
        )
        worker.transcript_ready.connect(self._on_stt_transcript_ready)
        worker.stt_failed.connect(self._on_stt_failed)
        worker.finished.connect(lambda w=worker: self._cleanup_stt_worker(w))
        self.stt_worker = worker
        worker.start()

    def _on_wake_utterance_captured(self, wav_bytes: bytes):
        if getattr(self, "stt_worker", None) and self.stt_worker.isRunning():
            # Не теряем следующую фразу пользователя, пока STT ещё проверяет предыдущее «Ноира»
            self._pending_wake_wav = wav_bytes
            return
        stt_cfg = self.settings_mgr.get_stt_settings()
        worker = SpeechToTextWorker(
            wav_bytes,
            language="ru-RU",
            quiet_on_miss=True,
            stt_engine=stt_cfg.get("stt_engine", "auto"),
            whisper_model=stt_cfg.get("stt_whisper_model", "base"),
            parent=self,
        )
        worker.transcript_alternatives.connect(self._on_wake_stt_alternatives)
        worker.stt_failed.connect(self._on_wake_stt_failed)
        worker.finished.connect(lambda w=worker: self._cleanup_stt_worker(w))
        self.stt_worker = worker
        worker.start()

    def _on_wake_stt_transcript(self, text: str):
        self._on_wake_stt_alternatives([text] if (text or "").strip() else [])

    def _on_wake_stt_alternatives(self, candidates: list):
        self._retire_active_stt_worker()
        pending_wav = getattr(self, "_pending_wake_wav", None)
        self._pending_wake_wav = None

        clean = [str(c).strip() for c in (candidates or []) if str(c or "").strip()]
        if not clean:
            if pending_wav:
                self._on_wake_utterance_captured(pending_wav)
                return
            self._finish_voice_turn()
            return

        matched, raw, cmd = parse_wake_command_from_alternatives(clean)
        if not matched:
            emit_event("noira", "INFO", "VoiceMode", "Фоновая речь без обращения «Ноира» пропущена", clean[0][:80])
            if pending_wav:
                self._on_wake_utterance_captured(pending_wav)
                return
            self._finish_voice_turn()
            return
        if not cmd:
            emit_event("noira", "SUCCESS", "VoiceMode", "Активация по имени «Ноира» — жду команду")
            if pending_wav:
                play_activation_chime()
                emit_event("noira", "INFO", "VoiceMode", "Обрабатываю команду, сказанную сразу после «Ноира»")
                self._on_voice_speech_captured(pending_wav)
                return
            if self.voice_listener and self.voice_listener.isRunning():
                if hasattr(self.voice_listener, "activate_listening_preserve_speech"):
                    self.voice_listener.activate_listening_preserve_speech(play_chime=True)
                else:
                    self.voice_listener.trigger_manual_listening()
            else:
                self._finish_voice_turn()
            return

        play_activation_chime()
        emit_event("noira", "SUCCESS", "VoiceMode", f"Команда «Ноира»: {cmd}")
        self._submit_chat_prompt(raw, from_voice=True)

    def _on_wake_stt_failed(self, _err_msg: str):
        self._retire_active_stt_worker()
        pending_wav = getattr(self, "_pending_wake_wav", None)
        self._pending_wake_wav = None
        if pending_wav:
            self._on_wake_utterance_captured(pending_wav)
            return
        # Фоновый фрагмент оказался неразборчивым шумом — тихо остаёмся в IDLE
        self._finish_voice_turn()

    def _on_stt_transcript_ready(self, text: str):
        clean_text = (text or "").strip()
        if not clean_text:
            self._finish_voice_turn()
            return
        self._submit_chat_prompt(clean_text, from_voice=True)

    def _on_stt_failed(self, err_msg: str):
        self.show_toast("Голосовой ввод", err_msg, SVG_INFO)
        self._finish_voice_turn()

    def _start_tts_reply(self, reply_text: str, force: bool = False):
        if not force and not self._is_tts_output_enabled():
            self._finish_voice_turn()
            return
        if getattr(self, "tts_speaker", None) and self.tts_speaker.isRunning():
            self.tts_speaker.stop_speaking()
            self.tts_speaker.wait(1000)

        if self.voice_listener and self.voice_listener.isRunning():
            self.voice_listener.set_speaking()
        else:
            self._apply_voice_status_ui(STATE_SPEAKING)

        tts_cfg = self.settings_mgr.get_tts_settings()
        self.tts_speaker = LocalTTSSpeaker(reply_text, tts_settings=tts_cfg, parent=self)
        self.tts_speaker.finished_speaking.connect(self._on_tts_finished)
        self.tts_speaker.start()

    def _on_tts_finished(self):
        self._finish_voice_turn()

    def _finish_voice_turn(self):
        voice_cfg = self.settings_mgr.get_voice_settings()
        if voice_cfg.get("voice_handsfree_enabled", False):
            if self.voice_listener and self.voice_listener.isRunning():
                # Если VoiceListener уже находится в IDLE (непрерывный noira_ru), не сбрасываем его буферы
                if getattr(self.voice_listener, "state", None) != STATE_IDLE:
                    self.voice_listener.resume_listening()
            else:
                self._apply_voice_status_ui(STATE_PAUSED)
        else:
            self._stop_voice_listener()

    def _on_voice_error(self, err_msg: str):
        emit_event("noira", "WARNING", "VoiceMode", err_msg)
        lower = (err_msg or "").lower()
        is_missing_oww = "openwakeword" in lower
        if is_missing_oww:
            if not self._warned_missing_wakeword:
                self._warned_missing_wakeword = True
                if self.settings_mgr.get_voice_settings().get("voice_handsfree_enabled", False):
                    self.show_toast("Голосовой режим", err_msg, SVG_INFO)
            self._apply_voice_status_ui(STATE_PAUSED, err_msg)
            return

        self._apply_voice_status_ui(STATE_ERROR, err_msg)
        self.show_toast("Ошибка голосового режима", err_msg, SVG_INFO)

    # -------------------------------------------------------------------------
    # Gemini API Status Pill Management
    # -------------------------------------------------------------------------
    def eventFilter(self, obj, event):
        if obj is getattr(self, "status_pill", None) and event.type() == QtCore.QEvent.MouseButtonRelease:
            if event.button() == Qt.LeftButton:
                self._on_status_pill_clicked()
                return True
        if obj in (getattr(self, "ram_row_widget", None), getattr(self, "ram_bar", None)) and event.type() == QtCore.QEvent.MouseButtonRelease:
            if event.button() == Qt.LeftButton:
                self._trigger_sidebar_ram_clean()
                return True
        return super().eventFilter(obj, event)

    def _sync_ai_engine_toggle_ui(self):
        if not hasattr(self, "btn_engine_limai") or not hasattr(self, "btn_engine_gemini"):
            return
        cur = getattr(self, "_active_ai_engine", "gemini")
        accent = self._accent_color()
        active_css = f"""
            QPushButton {{
                background-color: #121217;
                color: #F4F4F5;
                border: 1px solid #22222A;
                border-radius: 6px;
                padding: 0 10px;
                font-size: 11px;
                font-weight: 600;
            }}
        """
        idle_css = """
            QPushButton {
                background-color: transparent;
                color: #A1A1AA;
                border: none;
                border-radius: 6px;
                padding: 0 10px;
                font-size: 11px;
                font-weight: 500;
            }
            QPushButton:hover { color: #F4F4F5; background-color: #121217; }
        """
        self.btn_engine_limai.setStyleSheet(active_css if cur == "limai" else idle_css)
        self.btn_engine_limai.setIcon(create_svg_icon(SVG_CPU, "#FFFFFF" if cur == "limai" else "#A1A1AA", "#FFFFFF", 13))
        self.btn_engine_gemini.setStyleSheet(active_css if cur == "gemini" else idle_css)
        self.btn_engine_gemini.setIcon(create_svg_icon(SVG_SPARKLES, "#FFFFFF" if cur == "gemini" else "#A1A1AA", "#FFFFFF", 13))
        if hasattr(self, "btn_engine_gemini_web"):
            self.btn_engine_gemini_web.setStyleSheet(active_css if cur == "gemini_web" else idle_css)
            self.btn_engine_gemini_web.setIcon(
                create_svg_icon(SVG_GLOBE, "#FFFFFF" if cur == "gemini_web" else "#A1A1AA", "#FFFFFF", 13)
            )

    def _set_active_ai_engine(self, engine: str, show_toast: bool = False):
        raw = str(engine).lower().strip()
        norm = raw if raw in {"limai", "gemini", "gemini_web"} else "gemini"
        self._active_ai_engine = norm
        self.settings_mgr.update_ai_settings(ai_engine=norm)
        self._sync_ai_engine_toggle_ui()
        if getattr(self, "settings_view", None) is not None and hasattr(self.settings_view, "sync_ai_engine_selector"):
            self.settings_view.sync_ai_engine_selector(norm)
        if norm == "limai":
            self._refresh_limai_pill()
            if show_toast:
                self.show_toast("ИИ-движок: Limai", "Включена локальная модель Qwen2.5 (балансировка CPU/GPU).", SVG_CHECK)
        elif norm == "gemini_web":
            self._refresh_gemini_web_pill()
            if show_toast:
                self.show_toast("ИИ-движок: Google AI Pro", "Включён веб-Gemini (подписка Pro + генерация картинок).", SVG_CHECK)
        else:
            self._refresh_gemini_pill_initial()
            self._check_gemini_health_async(force=True)
            if show_toast:
                self.show_toast("ИИ-движок: Gemini API", "Переключено на облачный Google Gemini API.", SVG_CHECK)

    def _refresh_limai_pill(self):
        try:
            from shared.local_llm import get_limai_status
            ai_cfg = self.settings_mgr.get_ai_settings()
            st = get_limai_status(preferred_key=ai_cfg.get("limai_model_key"))
            state = st["state"]
            if state == "ready":
                dev = st.get("recommended_device", "CPU")
                lbl = f"Limai (Локальная) | Готова ({dev})"
                dot, txt, bg, brd = "#10B981", "#34D399", "rgba(16, 185, 129, 0.10)", "rgba(16, 185, 129, 0.25)"
            elif state == "no_runtime":
                lbl = "Limai | Нужен llama-cpp"
                dot, txt, bg, brd = "#F59E0B", "#FCD34D", "rgba(245, 158, 11, 0.10)", "rgba(245, 158, 11, 0.28)"
            elif state == "no_model":
                lbl = "Limai | Модель не скачана"
                dot, txt, bg, brd = "#F59E0B", "#FCD34D", "rgba(245, 158, 11, 0.10)", "rgba(245, 158, 11, 0.28)"
            else:
                lbl = "Limai | Не установлена"
                dot, txt, bg, brd = "#F43F5E", "#FDA4AF", "rgba(244, 63, 94, 0.12)", "rgba(244, 63, 94, 0.35)"
            detail = st.get("detail", lbl)
        except Exception as exc:
            lbl = "Limai | Ошибка проверки"
            dot, txt, bg, brd = "#F43F5E", "#FDA4AF", "rgba(244, 63, 94, 0.12)", "rgba(244, 63, 94, 0.35)"
            detail = str(exc)

        if getattr(self, "_overdrive_enabled", False):
            return
        if hasattr(self, "status_pill"):
            self.status_pill.setStyleSheet(f"""
                #StatusBadge {{
                    background-color: {bg};
                    border: 1px solid {brd};
                    border-radius: 8px;
                }}
                #StatusBadge:hover {{ border: 1px solid {dot}; }}
            """)
            self.status_pill.setToolTip(f"{detail}\n(Нажмите для настройки/скачивания Limai в Настройках)")
        if hasattr(self, "status_dot"):
            self.status_dot.set_color(dot)
        if hasattr(self, "status_badge_lbl"):
            self.status_badge_lbl.setText(lbl)
            self.status_badge_lbl.setStyleSheet(f"color: {txt}; font-size: 11px; font-weight: 600; background: transparent; border: none;")
        if getattr(self, "hud_widget", None) is not None:
            self.hud_widget.set_engine_status("limai", lbl, txt)

    def _on_status_pill_clicked(self):
        if getattr(self, "_active_ai_engine", "gemini") == "limai":
            self._refresh_limai_pill()
            for btn, _txt, _svg in getattr(self, "sidebar_btn_registry_full", []):
                if "НАСТРОЙКИ" in btn.text().upper():
                    self._on_sidebar_item_clicked("НАСТРОЙКИ", btn)
                    return
            self.stacked_widget.setCurrentIndexAnimated(6)
            return
        if getattr(self, "_active_ai_engine", "gemini") == "gemini_web":
            self._on_integrations_clicked()
            return
        if getattr(self, "_gemini_pill_state", "") == "no_key":
            self._on_integrations_clicked()
            return
        self._check_gemini_health_async(force=True)

    def _refresh_gemini_web_pill(self, state_override: str = "", detail_override: str = ""):
        cfg_gw = {}
        try:
            from shared.gemini_web_bridge import global_gemini_web_bridge, is_playwright_available
            pw_ok = is_playwright_available()
            cfg_gw = self.integrations_mgr.get_gemini_web() if hasattr(self, "integrations_mgr") else {}
            if cfg_gw.get("account_key"):
                global_gemini_web_bridge.set_account(cfg_gw.get("account_key", "custom"), cfg_gw.get("account_email", ""))
            has_prof = global_gemini_web_bridge.has_saved_profile()
            st = state_override or (
                "missing_playwright" if not pw_ok else (
                    "not_linked" if not has_prof else str(cfg_gw.get("status") or "ready")
                )
            )
        except Exception:
            st = state_override or "error"

        acc_email = str(cfg_gw.get("account_email") or "").strip() if isinstance(cfg_gw, dict) else ""
        short_acc = acc_email.split("@")[0][:14] if acc_email else ""
        if st == "ready":
            lbl = f"Google Pro ({short_acc})" if short_acc else "Google Pro (Web) | Привязан"
            dot, txt, bg, brd = "#10B981", "#34D399", "rgba(16, 185, 129, 0.10)", "rgba(16, 185, 129, 0.25)"
            detail = detail_override or f"Аккаунт {acc_email or 'Google AI Pro'} готов к работе (нажмите для Интеграций)"
        elif st == "checking":
            lbl = "Google Pro (Web) | Проверка..."
            dot, txt, bg, brd = "#38BDF8", "#7DD3FC", "rgba(56, 189, 248, 0.10)", "rgba(56, 189, 248, 0.25)"
            detail = detail_override or "Проверка веб-сессии Gemini Pro..."
        elif st in ("not_linked", "login_required"):
            lbl = "Google Pro | Нужна привязка"
            dot, txt, bg, brd = "#F59E0B", "#FCD34D", "rgba(245, 158, 11, 0.10)", "rgba(245, 158, 11, 0.28)"
            detail = detail_override or "Привяжите Google-аккаунт во вкладке «Интеграции → 6. Google AI Pro»"
        elif st == "missing_playwright":
            lbl = "Google Pro | Нужен Playwright"
            dot, txt, bg, brd = "#F43F5E", "#FDA4AF", "rgba(244, 63, 94, 0.12)", "rgba(244, 63, 94, 0.35)"
            detail = detail_override or "Установите playwright (pip install playwright)"
        else:
            lbl = "Google Pro | Ошибка сессии"
            dot, txt, bg, brd = "#F43F5E", "#FDA4AF", "rgba(244, 63, 94, 0.12)", "rgba(244, 63, 94, 0.35)"
            detail = detail_override or "Ошибка веб-моста Google AI Pro"

        if getattr(self, "_overdrive_enabled", False):
            return
        if hasattr(self, "status_pill"):
            self.status_pill.setStyleSheet(f"""
                #StatusBadge {{
                    background-color: {bg};
                    border: 1px solid {brd};
                    border-radius: 8px;
                }}
                #StatusBadge:hover {{ border: 1px solid {dot}; }}
            """)
            self.status_pill.setToolTip(f"{detail}\n(Нажмите для перехода в «Интеграции»)")
        if hasattr(self, "status_dot"):
            self.status_dot.set_color(dot)
        if hasattr(self, "status_badge_lbl"):
            self.status_badge_lbl.setText(lbl)
            self.status_badge_lbl.setStyleSheet(f"color: {txt}; font-size: 11px; font-weight: 600; background: transparent; border: none;")
        if getattr(self, "hud_widget", None) is not None:
            self.hud_widget.set_engine_status("gemini_web", lbl, txt)

    def _on_integrations_gemini_web_status(self, state: str, detail: str):
        if getattr(self, "_active_ai_engine", "gemini") == "gemini_web":
            self._refresh_gemini_web_pill(state_override=state, detail_override=detail)

    def _refresh_gemini_pill_initial(self):
        key = load_env_gemini_key()
        if not key:
            self._apply_gemini_status_pill("no_key", "Gemini API Key не задан или отключён в «Интеграциях».")
        else:
            self._apply_gemini_status_pill("checking", "Проверка подключения к Google Gemini API...")

    def _on_health_timer_tick(self):
        cur = getattr(self, "_active_ai_engine", "gemini")
        if cur == "limai":
            self._refresh_limai_pill()
        elif cur == "gemini_web":
            self._refresh_gemini_web_pill()
        else:
            self._check_gemini_health_async(force=True)

    def _on_integrations_gemini_status(self, state: str, detail: str):
        self._last_gemini_probe_ts = time.time()
        self._last_gemini_probe_key = load_env_gemini_key()
        self._gemini_pill_state = state if state in _GEMINI_PILL_STATES else "error"
        if getattr(self, "_active_ai_engine", "gemini") == "gemini":
            self._apply_gemini_status_pill(state, detail)

    def _apply_gemini_status_pill(self, state: str, detail: str = ""):
        norm_state = state if state in _GEMINI_PILL_STATES else "error"
        label_text, dot_color, text_color, bg_color, border_color = _GEMINI_PILL_STATES[norm_state]
        self._gemini_pill_state = norm_state

        if getattr(self, "_overdrive_enabled", False):
            return
        if hasattr(self, "status_pill"):
            self.status_pill.setStyleSheet(f"""
                #StatusBadge {{
                    background-color: {bg_color};
                    border: 1px solid {border_color};
                    border-radius: 8px;
                }}
                #StatusBadge:hover {{
                    border: 1px solid {dot_color};
                }}
            """)
            hint = detail or label_text
            action_hint = "Нажмите для настройки в «Интеграциях»" if norm_state == "no_key" else "Нажмите для повторной проверки ключа"
            self.status_pill.setToolTip(f"{hint}\n({action_hint})")

        if hasattr(self, "status_dot"):
            self.status_dot.set_color(dot_color)

        if hasattr(self, "status_badge_lbl"):
            self.status_badge_lbl.setText(label_text)
            self.status_badge_lbl.setStyleSheet(
                f"color: {text_color}; font-size: 11px; font-weight: 600; background: transparent; border: none;"
            )
        if getattr(self, "hud_widget", None) is not None:
            self.hud_widget.set_engine_status("gemini", label_text, text_color)

    def _check_gemini_health_async(self, force: bool = True):
        key = load_env_gemini_key()
        if not key:
            self._last_gemini_probe_key = ""
            self._gemini_pill_state = "no_key"
            if getattr(self, "_active_ai_engine", "gemini") == "gemini":
                self._apply_gemini_status_pill("no_key", "Gemini API Key не задан или отключён в «Интеграциях».")
            return

        now = time.time()
        if (
            not force
            and key == getattr(self, "_last_gemini_probe_key", "")
            and (now - getattr(self, "_last_gemini_probe_ts", 0.0)) < 5.0
        ):
            return

        if getattr(self, "_gemini_probe_worker", None) and self._gemini_probe_worker.isRunning():
            return

        self._last_gemini_probe_key = key
        if getattr(self, "_active_ai_engine", "gemini") == "gemini":
            self._apply_gemini_status_pill("checking", "Проверка подключения к Google Gemini API...")
        self._gemini_probe_worker = GeminiHealthProbeWorker(api_key=key, parent=self)
        self._gemini_probe_worker.status_ready.connect(self._on_gemini_probe_finished)
        self._gemini_probe_worker.start()

    def _on_gemini_probe_finished(self, state: str, detail: str):
        self._last_gemini_probe_ts = time.time()
        if getattr(self, "_active_ai_engine", "gemini") == "gemini":
            self._apply_gemini_status_pill(state, detail)

    def _scroll_to_bottom(self, force: bool = False):
        if hasattr(self, 'chat_scroll') and hasattr(self.chat_scroll, 'scroll_to_bottom'):
            self.chat_scroll.scroll_to_bottom(force=force)
        else:
            QTimer.singleShot(30, lambda: self.chat_scroll.verticalScrollBar().setValue(
                self.chat_scroll.verticalScrollBar().maximum()
            ))

    # -------------------------------------------------------------------------
    # v3.1: Chat History Persistence & Global Hotkey (Ctrl+Alt+Space)
    # -------------------------------------------------------------------------
    def _chat_history_path(self) -> Path:
        cfg_p = getattr(self.settings_mgr, "config_path", None)
        base_dir = Path(cfg_p).parent if cfg_p else BASE_DIR
        return base_dir / "chat_history.json"

    def _load_chat_history(self):
        if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return
        hist_file = self._chat_history_path()
        if not hist_file.exists():
            return
        try:
            items = json.loads(hist_file.read_text(encoding="utf-8"))
            if not isinstance(items, list) or not items:
                return
            for entry in items[-40:]:
                if not isinstance(entry, dict):
                    continue
                u_txt = str(entry.get("user") or "").strip()
                a_txt = str(entry.get("assistant") or "").strip()
                ts = str(entry.get("time") or "")
                intent = str(entry.get("intent") or "OFFLINE")
                m_path = entry.get("media_path")
                if u_txt:
                    self.chat_vbox.addWidget(UserMessageCard(u_txt, timestamp=ts or None, accent_hex=self._accent_color()))
                if a_txt:
                    card = AIMessageCard(a_txt, timestamp=ts or None, intent=intent, is_streaming=False, media_path=m_path, accent_hex=self._accent_color())
                    card.speak_requested.connect(lambda t: self._start_tts_reply(t, force=True))
                    self.chat_vbox.addWidget(card)
            self._update_chat_empty_state()
            self._scroll_to_bottom(force=True)
        except Exception:
            pass

    def _append_chat_history(self, user_text: str, assistant_text: str, intent: str = "OFFLINE", media_path: Optional[str] = None):
        if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return
        u_clean = (user_text or "").strip()
        a_clean = (assistant_text or "").strip()
        if not u_clean or not a_clean:
            return
        hist_file = self._chat_history_path()
        try:
            items = []
            if hist_file.exists():
                try:
                    loaded = json.loads(hist_file.read_text(encoding="utf-8"))
                    if isinstance(loaded, list):
                        items = loaded
                except Exception:
                    items = []
            items.append({
                "user": u_clean,
                "assistant": a_clean,
                "intent": intent,
                "media_path": media_path,
                "time": datetime.datetime.now().strftime("%H:%M"),
            })
            if len(items) > 60:
                items = items[-60:]
            hist_file.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _on_clear_chat_clicked(self):
        try:
            self.ai_core.clear_history()
        except Exception:
            pass
        if hasattr(self, "chat_vbox") and self.chat_vbox is not None:
            while self.chat_vbox.count():
                item = self.chat_vbox.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.deleteLater()
        try:
            hist_file = self._chat_history_path()
            if hist_file.exists():
                hist_file.write_text("[]", encoding="utf-8")
        except Exception:
            pass
        self._update_chat_empty_state()
        self.show_toast("Новый диалог", "Контекст ИИ и лента чата очищены.", SVG_CHECK)

    def _register_global_hotkey(self):
        if os.name != "nt" or os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return
        try:
            import ctypes
            hwnd = int(self.winId())
            if hwnd and not self._hotkey_registered:
                # MOD_CONTROL (0x0002) | MOD_ALT (0x0001) | MOD_NOREPEAT (0x4000), VK_SPACE (0x20)
                ok = bool(ctypes.windll.user32.RegisterHotKey(hwnd, self._hotkey_id, 0x0002 | 0x0001 | 0x4000, 0x20))
                self._hotkey_registered = ok
                if ok:
                    emit_event("noira", "INFO", "Hotkey", "Глобальный хоткей Ctrl+Alt+Space зарегистрирован")
            if hwnd and not getattr(self, "_hud_hotkey_registered", False):
                # MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, 'H' (0x48)
                ok_hud = bool(ctypes.windll.user32.RegisterHotKey(hwnd, self._hud_hotkey_id, 0x0002 | 0x0001 | 0x4000, 0x48))
                self._hud_hotkey_registered = ok_hud
                if ok_hud:
                    emit_event("noira", "INFO", "Hotkey", "Глобальный хоткей HUD Ctrl+Alt+H зарегистрирован")
            if hwnd and not getattr(self, "_wts_registered", False):
                try:
                    # NOTIFY_FOR_THIS_SESSION = 0
                    self._wts_registered = bool(ctypes.windll.wtsapi32.WTSRegisterSessionNotification(hwnd, 0))
                except Exception:
                    self._wts_registered = False
            if getattr(self, "_media_key_hook", None) is None:
                from media_keys_bridge import GlobalMediaKeyHook, WindowsSMTCBridge
                self._media_key_hook = GlobalMediaKeyHook(
                    is_active_cb=self._is_noira_music_active,
                    parent=self,
                )
                self._media_key_hook.prev_pressed.connect(lambda: self._handle_media_command("prev"))
                self._media_key_hook.play_pause_pressed.connect(lambda: self._handle_media_command("play_pause"))
                self._media_key_hook.next_pressed.connect(lambda: self._handle_media_command("next"))
                if self._media_key_hook.install():
                    channels = []
                    if self._media_key_hook.hook_active:
                        channels.append("WH_KEYBOARD_LL")
                    if self._media_key_hook.raw_input_active:
                        channels.append("RawInput")
                    if self._media_key_hook.hotkey_active:
                        channels.append("HotKey")
                    emit_event("noira", "INFO", "Hotkey", f"Мультимедиа-клавиши активны ({', '.join(channels)})")
                else:
                    emit_event(
                        "noira",
                        "WARNING",
                        "Hotkey",
                        f"Не удалось установить перехват медиа-клавиш (err={getattr(self._media_key_hook, 'last_error', '?')})",
                    )
                self._smtc_bridge = WindowsSMTCBridge(self)
                self._smtc_bridge.prev_requested.connect(lambda: self._handle_media_command("prev"))
                self._smtc_bridge.play_pause_requested.connect(lambda: self._handle_media_command("play_pause"))
                self._smtc_bridge.next_requested.connect(lambda: self._handle_media_command("next"))
                ctrl = self._active_music_ctrl()
                if ctrl is not None:
                    ctrl.playback_status_changed.connect(lambda _s: self._sync_smtc_state())
                    ctrl.current_track_meta_changed.connect(lambda _m: self._sync_smtc_state())
        except Exception:
            pass

    def _unregister_global_hotkey(self):
        if os.name != "nt":
            return
        try:
            import ctypes
            hwnd = int(self.winId())
            if hwnd and getattr(self, "_hotkey_registered", False):
                ctypes.windll.user32.UnregisterHotKey(hwnd, self._hotkey_id)
                self._hotkey_registered = False
            if hwnd and getattr(self, "_hud_hotkey_registered", False):
                ctypes.windll.user32.UnregisterHotKey(hwnd, self._hud_hotkey_id)
                self._hud_hotkey_registered = False
            if getattr(self, "_media_key_hook", None) is not None:
                self._media_key_hook.uninstall()
                self._media_key_hook = None
        except Exception:
            pass

    def _active_music_ctrl(self):
        ctrl = getattr(self, "music_player_ctrl", None)
        if ctrl is not None:
            return ctrl
        mpv = getattr(self, "music_player_view", None)
        return getattr(mpv, "ctrl", None) if mpv is not None else None

    def _is_noira_music_active(self) -> bool:
        try:
            ctrl = self._active_music_ctrl()
            if ctrl is None:
                return False
            if getattr(ctrl, "playback_status", "idle") in ("playing", "paused", "loading"):
                return True
            if getattr(ctrl, "queue_tracks", None) or getattr(ctrl, "_tracks", None):
                return True
            if ctrl.current_track_meta() is not None:
                return True
            mpv = getattr(self, "music_player_view", None)
            if mpv is not None and hasattr(self, "stacked_widget") and self.stacked_widget.currentWidget() is mpv:
                return True
            return False
        except Exception:
            return False

    def _handle_media_command(self, cmd: str) -> None:
        ctrl = self._active_music_ctrl()
        if ctrl is None:
            return
        # Общая защита от двойного срабатывания между каналами (WH_KEYBOARD_LL, RawInput, HotKey, WM_APPCOMMAND, SMTC)
        now = time.monotonic()
        ts_map = getattr(self, "_media_cmd_ts", None)
        if not isinstance(ts_map, dict):
            ts_map = {}
            self._media_cmd_ts = ts_map
        if (now - ts_map.get(cmd, -10.0)) < 0.18:
            return
        ts_map[cmd] = now
        emit_event("noira", "INFO", "Hotkey", f"Медиа-клавиша: {cmd}")
        if cmd == "prev":
            ctrl.prev_track()
        elif cmd == "play_pause":
            ctrl.toggle_play_pause()
        elif cmd == "next":
            ctrl.next_track(auto_advance=False)
        self._sync_smtc_state()

    def _sync_smtc_state(self) -> None:
        bridge = getattr(self, "_smtc_bridge", None)
        ctrl = self._active_music_ctrl()
        if bridge is None or ctrl is None:
            return
        meta = ctrl.current_track_meta()
        status = getattr(ctrl, "playback_status", "idle")
        if meta is not None:
            bridge.update_state(
                status,
                title=getattr(meta, "title", "") or "NoiraMusic",
                artist=getattr(meta, "artist_str", "") or ", ".join(getattr(meta, "artists", None) or []),
                cover_url=getattr(meta, "cover_url", "") or "",
            )
        else:
            bridge.update_state(status)

    def _on_global_hotkey_triggered(self):
        try:
            if self.isMinimized() or not self.isVisible():
                self.showNormal()
            self.raise_()
            self.activateWindow()
            self._on_voice_mic_clicked()
        except Exception:
            pass

    def _ensure_hud_widget(self) -> "FloatingHudWidget":
        if getattr(self, "hud_widget", None) is None:
            hud = FloatingHudWidget(None)
            hud.command_submitted.connect(self._on_hud_command_submitted)
            hud.mic_toggle_requested.connect(self._on_voice_mic_clicked)
            hud.expand_main_requested.connect(self._on_hud_expand_main)
            hud.hud_closed.connect(self._on_hud_hidden_by_user)
            hud.position_changed.connect(self._on_hud_position_changed)
            hud.file_dropped.connect(self._on_file_dropped_for_telegram)
            if hasattr(self, "noira_music_view") and getattr(self.noira_music_view, "lyrics_engine", None) is not None:
                hud.bind_lyrics_engine(self.noira_music_view.lyrics_engine)
            if hasattr(self, "music_player_ctrl") and self.music_player_ctrl is not None:
                hud.bind_music_controller(self.music_player_ctrl)
            hud.set_overdrive_mode(getattr(self, "_overdrive_enabled", False))
            self.hud_widget = hud
            self._sync_hud_full_state()
        return self.hud_widget

    def _on_canvas_send_bot(self, _ev: str, payload: dict) -> None:
        ch = str(payload.get("channel") or "telegram").lower()
        text = str(payload.get("text") or "").strip()
        fpath = str(payload.get("path") or "").strip()
        if not text and not fpath:
            return
        try:
            if ch == "discord":
                from discord_service import global_discord_service
                if hasattr(global_discord_service, "send_message") and text:
                    global_discord_service.send_message(text)
            else:
                if fpath and getattr(self, "event_bus", None) is not None:
                    self.event_bus.publish("courier.send_file_request", {"path": fpath, "caption": text})
                elif text:
                    bridge = Path(__file__).resolve().parent.parent / "tgbotforpc" / "control_bridge.json"
                    if bridge.parent.exists():
                        import time as _time
                        bridge_payload = {
                            "action": "send_message",
                            "text": text,
                            "ts": _time.time(),
                        }
                        tmp_bridge = bridge.with_suffix(".json.tmp")
                        tmp_bridge.write_text(
                            json.dumps(bridge_payload, ensure_ascii=False, indent=2),
                            encoding="utf-8",
                        )
                        os.replace(tmp_bridge, bridge)
        except Exception:
            pass

    def _on_optimizer_pause(self, _ev: str, payload: dict) -> None:
        self._optimizer_paused = True
        self._update_chat_empty_state()
        ctrl = getattr(self, "music_player_ctrl", None)
        cache = getattr(ctrl, "audio_cache", None) if ctrl is not None else None
        if cache is not None and hasattr(cache, "set_paused"):
            if getattr(ctrl, "playback_status", "idle") != "playing":
                cache.set_paused(True)
        emit_event(
            "noira",
            "INFO",
            "Optimizer",
            f"Фоновые задачи приостановлены (игра: {payload.get('process', '?')})",
        )

    def _on_optimizer_resume(self, _ev: str, payload: dict) -> None:
        self._optimizer_paused = False
        self._update_chat_empty_state()
        ctrl = getattr(self, "music_player_ctrl", None)
        cache = getattr(ctrl, "audio_cache", None) if ctrl is not None else None
        if cache is not None and hasattr(cache, "set_paused"):
            cache.set_paused(False)
        emit_event(
            "noira",
            "INFO",
            "Optimizer",
            f"Штатный режим фоновых задач восстановлен ({payload.get('process', '')})",
        )

    def _on_crash_detective_report(self, _ev: str, payload: dict) -> None:
        cnt = int(payload.get("count") or 0)
        top_proc = str(payload.get("top_process") or "").strip()
        msg = f"Найдено событий сбоев: {cnt}" + (f" (чаще всего: {top_proc})." if top_proc else ".")
        if getattr(self, "event_bus", None) is not None:
            self.event_bus.publish(
                "guard.notify_request",
                {
                    "source": "CrashDetective",
                    "title": "Анализ сбоев готов",
                    "message": msg,
                    "severity": "warning",
                    "dedup_key": "crash_detective_report",
                },
            )

    def _on_pro_balance_throttled(self, _ev: str, payload: dict) -> None:
        proc_name = str(payload.get("process_name") or "процесс")
        cpu_pct = float(payload.get("cpu_percent") or 0.0)
        emit_event(
            "noira",
            "INFO",
            "ProBalance",
            f"Приглушён {proc_name} (CPU {cpu_pct:.0f}%)",
        )
        now = time.monotonic()
        if (now - getattr(self, "_last_pro_balance_toast_ts", 0.0)) < 45.0:
            return
        try:
            from canvas_nodes_extra import is_foreground_fullscreen
            if is_foreground_fullscreen():
                return
        except Exception:
            pass
        self._last_pro_balance_toast_ts = now
        self.show_toast("ProBalance", f"Снижен приоритет {proc_name} (CPU {cpu_pct:.0f}%).", SVG_ACTIVITY)

    def _on_core_hud_notify(self, _ev: str, payload: dict) -> None:
        title = str(payload.get("title") or "Noira Core")
        msg = str(payload.get("message") or "")
        sev = str(payload.get("severity") or "info")
        open_folder = str(payload.get("open_folder") or "")
        self.show_toast(title, msg, SVG_INFO if sev == "info" else SVG_ACTIVITY)
        hud = getattr(self, "hud_widget", None)
        if hud is not None and hasattr(hud, "show_quiet_notification"):
            try:
                hud.show_quiet_notification(title, msg, severity=sev, open_folder=open_folder)
            except Exception:
                pass

    def _on_file_dropped_for_telegram(self, file_path: str) -> None:
        if getattr(self, "event_bus", None) is not None and file_path:
            self.event_bus.publish("courier.send_file_request", {"path": file_path})

    def dragEnterEvent(self, event: QtGui.QDragEnterEvent) -> None:
        md = event.mimeData()
        if md is not None and md.hasUrls():
            for u in md.urls():
                if u.isLocalFile():
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QtGui.QDropEvent) -> None:
        md = event.mimeData()
        if md is not None and md.hasUrls():
            handled = False
            for u in md.urls():
                if u.isLocalFile():
                    fp = u.toLocalFile()
                    if fp:
                        self._on_file_dropped_for_telegram(fp)
                        handled = True
            if handled:
                event.acceptProposedAction()
                return
        super().dropEvent(event)

    def _sync_hud_full_state(self):
        hud = getattr(self, "hud_widget", None)
        if hud is None:
            return
        eng = getattr(self, "_active_ai_engine", "gemini")
        lbl = self.status_badge_lbl.text() if hasattr(self, "status_badge_lbl") else eng
        color = "#34D399" if eng == "limai" else "#7DD3FC"
        hud.set_engine_status(eng, lbl, color)
        v_state = getattr(self, "_voice_state", "off")
        v_dot = _VOICE_PILL_STATES.get(v_state, _VOICE_PILL_STATES["off"])[1]
        hud.set_voice_state(v_state, v_dot, getattr(self, "_voice_state_detail", ""))
        try:
            snap = self.telemetry.get_snapshot()
            hud.set_telemetry_snapshot(snap)
        except Exception:
            pass

    def _sync_hud_toggle_pill_ui(self, active: bool):
        if not hasattr(self, "hud_toggle_pill"):
            return
        pal = get_accent_palette(getattr(self, "_overdrive_enabled", False))
        accent = pal["primary"]
        tint = pal["tint"]
        brd = pal["border"]
        soft = pal["soft_text"]
        if active:
            self.hud_toggle_pill.setIcon(create_svg_icon(SVG_MONITOR, accent, "#FFFFFF", 13))
            self.hud_toggle_pill.setStyleSheet("""
                #HudTogglePill {
                    background-color: #121217;
                    border: 1px solid #22222A;
                    border-radius: 8px;
                    padding: 0px 10px;
                    color: #E4E4E7;
                    font-size: 11px;
                    font-weight: 500;
                }
                #HudTogglePill:hover { border: 1px solid #32323E; color: #FFFFFF; }
            """)
        else:
            self.hud_toggle_pill.setIcon(create_svg_icon(SVG_MONITOR, "#A1A1AA", "#FFFFFF", 13))
            self.hud_toggle_pill.setStyleSheet("""
                #HudTogglePill {
                    background-color: #0B0B0E;
                    border: 1px solid #18181D;
                    border-radius: 8px;
                    padding: 0px 10px;
                    color: #A1A1AA;
                    font-size: 11px;
                    font-weight: 500;
                }
                #HudTogglePill:hover { border: 1px solid #272730; background-color: #121217; color: #FFFFFF; }
            """)

    def _restore_hud_if_enabled(self):
        if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return
        try:
            cfg = self.settings_mgr.get_hud_settings()
            if cfg.get("hud_enabled"):
                self._show_hud_overlay(focus_input=False, persist=False)
        except Exception:
            pass

    def _show_hud_overlay(self, focus_input: bool = True, persist: bool = True):
        hud = self._ensure_hud_widget()
        cfg = self.settings_mgr.get_hud_settings()
        px = int(cfg.get("hud_pos_x", -1))
        py = int(cfg.get("hud_pos_y", -1))
        if px >= 0 and py >= 0 and hasattr(hud, "is_pos_on_any_screen") and not hud.is_pos_on_any_screen(px, py):
            px, py = -1, -1
        hud.ensure_positioned(px, py)
        self._sync_hud_full_state()
        hud.show()
        hud.raise_()
        if focus_input:
            hud.activateWindow()
            hud.focus_input()
        self._sync_hud_toggle_pill_ui(True)
        if persist:
            self.settings_mgr.update_hud_settings(hud_enabled=True)

    def _hide_hud_overlay(self, persist: bool = True):
        if getattr(self, "hud_widget", None) is not None:
            self.hud_widget.hide_response()
            self.hud_widget.hide()
        self._sync_hud_toggle_pill_ui(False)
        if persist:
            self.settings_mgr.update_hud_settings(hud_enabled=False)

    def _toggle_hud_overlay(self):
        if getattr(self, "hud_widget", None) is not None and self.hud_widget.isVisible():
            self._hide_hud_overlay(persist=True)
        else:
            self._show_hud_overlay(focus_input=True, persist=True)

    def _on_hud_hotkey_triggered(self):
        self._toggle_hud_overlay()

    def _on_hud_command_submitted(self, text: str):
        self._last_hud_command_pending = True
        self._submit_chat_prompt(text, from_voice=False)

    def _on_hud_expand_main(self):
        if self.isMinimized() or not self.isVisible():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_hud_hidden_by_user(self):
        self._sync_hud_toggle_pill_ui(False)
        self.settings_mgr.update_hud_settings(hud_enabled=False)

    def _on_hud_position_changed(self, x: int, y: int):
        self.settings_mgr.update_hud_settings(hud_pos_x=x, hud_pos_y=y)

    def nativeEvent(self, eventType, message):
        if os.name == "nt" and eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                import ctypes.wintypes
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == 0x0312:
                    if msg.wParam == getattr(self, "_hotkey_id", 0x4E4C):
                        self._on_global_hotkey_triggered()
                        return True, 0
                    if msg.wParam == getattr(self, "_hud_hotkey_id", 0x4E49):
                        self._on_hud_hotkey_triggered()
                        return True, 0
                if msg.message == 0x0319:
                    from media_keys_bridge import parse_wm_appcommand
                    cmd = parse_wm_appcommand(msg.lParam)
                    if cmd and self._is_noira_music_active():
                        self._handle_media_command(cmd)
                        return True, 1
                if msg.message == 0x02B1:  # WM_WTSSESSION_CHANGE
                    ctrl = getattr(self, "music_player_ctrl", None)
                    if msg.wParam == 7 and ctrl is not None:  # WTS_SESSION_LOCK
                        if str(getattr(ctrl, "playback_status", "idle")).lower() == "playing":
                            self._paused_by_lock = True
                            try:
                                ctrl.pause(reason="lock")
                            except TypeError:
                                ctrl.pause()
                    elif msg.wParam == 8 and ctrl is not None:  # WTS_SESSION_UNLOCK
                        if getattr(self, "_paused_by_lock", False):
                            self._paused_by_lock = False
                            s_dict = getattr(self.settings_mgr, "settings", {})
                            if isinstance(s_dict, dict) and bool(s_dict.get("resume_music_after_unlock", False)):
                                ctrl.resume()
            except Exception:
                pass
        return super().nativeEvent(eventType, message)


# -----------------------------------------------------------------------------
# Splash Screen (Fallback when launched directly without NoiraLimai.exe) & Entry Point
# -----------------------------------------------------------------------------
class _NoiraFallbackSplash(QFrame):
    """Резервный экран загрузки для прямого запуска app.py без нативного NoiraLimai.exe."""

    def __init__(self, ico_path: Path):
        super().__init__()
        self.setWindowFlags(Qt.SplashScreen | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setFixedSize(470, 240)
        self.setStyleSheet(
            "QFrame { background-color: #050507; border: 1px solid #18181D; border-radius: 14px; }"
            "QLabel { border: none; background: transparent; color: #F4F4F5; }"
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 22)
        root.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(16)
        icon_lbl = QLabel()
        icon_lbl.setFixedSize(68, 68)
        png_path = ico_path.parent / "icon.png"
        pm_src = png_path if png_path.exists() else ico_path
        if pm_src.exists():
            pm = QtGui.QPixmap(str(pm_src)).scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            icon_lbl.setPixmap(pm)
        top.addWidget(icon_lbl)

        txt_col = QVBoxLayout()
        txt_col.setSpacing(4)
        title_lbl = QLabel("NoiraLimai  v5.0")
        title_lbl.setStyleSheet("font-size: 20px; font-weight: 700; color: #F8FAFC; border: none; background: transparent;")
        sub_lbl = QLabel("Персональная умная ИИ-помощница")
        sub_lbl.setStyleSheet("font-size: 12px; color: #94A3B8; border: none; background: transparent;")
        txt_col.addWidget(title_lbl)
        txt_col.addWidget(sub_lbl)
        txt_col.addStretch(1)
        top.addLayout(txt_col, 1)
        root.addLayout(top)
        root.addStretch(1)

        self.stage_lbl = QLabel("Инициализация главного окна и служб...")
        self.stage_lbl.setStyleSheet("font-size: 12px; color: #CBD5E1; border: none; background: transparent;")
        root.addWidget(self.stage_lbl)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(35)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(7)
        self.bar.setStyleSheet(
            "QProgressBar { background: #121217; border-radius: 3px; border: none; }"
            "QProgressBar::chunk { background: #8B5CF6; border-radius: 3px; }"
        )
        root.addWidget(self.bar)

    def set_stage(self, pct: int, text: str) -> None:
        self.bar.setValue(max(0, min(100, int(pct))))
        self.stage_lbl.setText(text)
        QApplication.processEvents()


def main():
    log_file = BASE_DIR / "assistant_startup.log"
    fallback_splash = None
    with open(log_file, "a", encoding="utf-8") as lf:
        lf.write(f"\n--- Startup at {datetime.datetime.now()} | PID: {os.getpid()} | PPID: {os.getppid()} | Args: {sys.argv} ---\n")
        try:
            import psutil
            pproc = psutil.Process(os.getppid())
            lf.write(f"Parent process: PID={pproc.pid}, Name={pproc.name()}, Cmdline={pproc.cmdline()}\n")
        except Exception as e:
            lf.write(f"Parent process error: {e}\n")

    try:
        # 0. Single Instance Guard (WinAPI Named Mutex)
        import ctypes

        # Если запуск был вспомогательным или фоновым, не трогаем главное окно
        if any(arg in str(sys.argv).lower() for arg in ["--hidden", "telegram_userbot", "userbot"]):
            _signal_splash_ready()
            sys.exit(0)

        ERROR_ALREADY_EXISTS = 183
        mutex_name = "Global\\NoiraLimai_v3_App_Instance_Mutex"
        _app_mutex = ctypes.windll.kernel32.CreateMutexW(None, False, mutex_name)
        if ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
            hwnd = ctypes.windll.user32.FindWindowW(None, "NoiraLimai — Помощница для ПК v5.0")
            if not hwnd:
                hwnd = ctypes.windll.user32.FindWindowW(None, "NoiraLimai — Помощница для ПК v4.0")
            if not hwnd:
                hwnd = ctypes.windll.user32.FindWindowW(None, "NoiraLimai — Помощница для ПК v3.2")
            if not hwnd:
                hwnd = ctypes.windll.user32.FindWindowW(None, "NoiraLimai — Помощница для ПК v3.1")
            if not hwnd:
                hwnd = ctypes.windll.user32.FindWindowW(None, "NoiraLimai — Помощница для ПК v3.0")
            if not hwnd:
                hwnd = ctypes.windll.user32.FindWindowW(None, "NoiraLimai — Помощница для ПК v2.1")
            if not hwnd:
                hwnd = ctypes.windll.user32.FindWindowW(None, "NoiraLimai — Помощница для ПК v2.0")
            if not hwnd:
                hwnd = ctypes.windll.user32.FindWindowW(None, "NoiraLimai — Помощница для ПК v1.6")
            if not hwnd:
                hwnd = ctypes.windll.user32.FindWindowW(None, "AI PC Assistant - Помощник для ПК")
            if hwnd:
                with open(log_file, "a", encoding="utf-8") as lf:
                    lf.write(f"Existing window found: {hwnd}, bringing to front and exiting.\n")
                try:
                    # Внимание: вызываем SW_RESTORE (9) ТОЛЬКО если окно свернуто (IsIconic).
                    # Если окно распахнуто на весь экран (Maximized/FullScreen), SW_RESTORE
                    # принудительно сбрасывает его до маленького размера 1140x750!
                    if ctypes.windll.user32.IsIconic(hwnd):
                        ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                    else:
                        ctypes.windll.user32.ShowWindow(hwnd, 5)  # SW_SHOW (сохраняет Maximized/FullScreen)
                    ctypes.windll.user32.SetForegroundWindow(hwnd)
                except Exception:
                    pass
                _signal_splash_ready()
                sys.exit(0)
            else:
                with open(log_file, "a", encoding="utf-8") as lf:
                    lf.write("Mutex already exists but no window found; proceeding.\n")

        _report_splash_stage(56, "Инициализация графической подсистемы Qt...")
        app = QApplication(sys.argv)
        global_event_hub.install_qt_message_handler()
        with open(log_file, "a", encoding="utf-8") as lf:
            lf.write("QApplication created.\n")

        ico_file = BASE_DIR / "nl_assistant.ico"
        if not ico_file.exists():
            ico_file = BASE_DIR / "im_assistant.ico"
        if not ico_file.exists():
            ico_file = BASE_DIR / "assistant.ico"
        if ico_file.exists():
            app.setWindowIcon(QtGui.QIcon(str(ico_file)))

        app_font = QtGui.QFont("Segoe UI Variable", 10)
        app_font.setStyleHint(QtGui.QFont.StyleHint.SansSerif)
        app.setFont(app_font)

        palette = QtGui.QPalette()
        palette.setColor(QtGui.QPalette.Window, QtGui.QColor("#000000"))
        palette.setColor(QtGui.QPalette.WindowText, QtGui.QColor("#F4F4F5"))
        palette.setColor(QtGui.QPalette.Base, QtGui.QColor("#000000"))
        palette.setColor(QtGui.QPalette.AlternateBase, QtGui.QColor("#0B0B0E"))
        palette.setColor(QtGui.QPalette.ToolTipBase, QtGui.QColor("#0B0B0E"))
        palette.setColor(QtGui.QPalette.ToolTipText, QtGui.QColor("#F4F4F5"))
        palette.setColor(QtGui.QPalette.Text, QtGui.QColor("#F4F4F5"))
        palette.setColor(QtGui.QPalette.Button, QtGui.QColor("#121217"))
        palette.setColor(QtGui.QPalette.ButtonText, QtGui.QColor("#E4E4E7"))
        palette.setColor(QtGui.QPalette.Highlight, QtGui.QColor("#8B5CF6"))
        palette.setColor(QtGui.QPalette.HighlightedText, QtGui.QColor("#FFFFFF"))
        app.setPalette(palette)

        show_oled_splash = (
            not os.environ.get("PYTEST_CURRENT_TEST")
            and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
            and "--hidden" not in sys.argv
            and "--minimized" not in sys.argv
        )
        if show_oled_splash:
            from splash_screen import NoiraSplashScreen
            fallback_splash = NoiraSplashScreen()
            screen = app.primaryScreen()
            if screen:
                geo = screen.availableGeometry()
                fallback_splash.move(geo.center() - fallback_splash.rect().center())
            fallback_splash.show()
            app.processEvents()
            _signal_splash_ready()

        def _on_splash_stage(pct: int, text: str, stage_idx: Optional[int] = None) -> None:
            _report_splash_stage(pct, text)
            if fallback_splash:
                fallback_splash.set_stage(pct, text, stage_index=stage_idx)
            app.processEvents()

        _on_splash_stage(6, "Инициализация ядра и памяти...", 0)

        # БЕЗОПАСНОСТЬ Python 3.14.0 (3.14.150.1013) + PySide6 6.12:
        # Автоматический запуск циклического GC из фоновых потоков во время _compile_bytecode
        # (yt_dlp, telethon, numpy/voice_listener, yandex_music) параллельно с QPainter падает
        # по одному и тому же смещению python314.dll + 0xb2a37 (0xc0000005).
        # Refcounting работает штатно; авто-GC отключаем и запускаем gc.collect() строго в главном потоке.
        import gc as _gc
        if not os.environ.get("PYTEST_CURRENT_TEST") and _gc.isenabled():
            _gc.disable()
        _on_splash_stage(12, "Загрузка ядра ИИ и настроек...", 0)
        if psutil is not None:
            try:
                psutil.cpu_percent(interval=None)
                psutil.virtual_memory()
            except Exception:
                pass
        _load_runtime_modules(pump_cb=_on_splash_stage)
        app.setStyleSheet(GLOBAL_STYLE)

        with open(log_file, "a", encoding="utf-8") as lf:
            lf.write("Instantiating MainWindow...\n")
        window = MainWindow(splash_cb=_on_splash_stage)
        with open(log_file, "a", encoding="utf-8") as lf:
            lf.write("MainWindow instantiated.\n")

        _on_splash_stage(96, "Запуск интерфейса и фоновых служб...", 3)

        if "--hidden" in sys.argv or "--minimized" in sys.argv:
            window.showMinimized()
            win32_show_cmd = 2  # SW_SHOWMINIMIZED
        elif "--normal" in sys.argv:
            window.show()
            win32_show_cmd = 1  # SW_SHOWNORMAL
        elif "--fullscreen" in sys.argv:
            window.showFullScreen()
            win32_show_cmd = 3  # SW_SHOWMAXIMIZED
        else:
            window.showMaximized()
            win32_show_cmd = 3  # SW_SHOWMAXIMIZED

        hwnd = 0
        try:
            hwnd = int(window.winId())
            if hwnd:
                ctypes.windll.user32.ShowWindow(hwnd, win32_show_cmd)
            if ico_file.exists() and hwnd:
                # LoadImageW with LR_LOADFROMFILE = 0x0010
                hicon_big = ctypes.windll.user32.LoadImageW(None, str(ico_file), 1, 32, 32, 0x00000010)
                hicon_small = ctypes.windll.user32.LoadImageW(None, str(ico_file), 1, 16, 16, 0x00000010)
                if hicon_big:
                    ctypes.windll.user32.SendMessageW(hwnd, 0x0080, 1, hicon_big) # WM_SETICON, ICON_BIG
                if hicon_small:
                    ctypes.windll.user32.SendMessageW(hwnd, 0x0080, 0, hicon_small) # WM_SETICON, ICON_SMALL
        except Exception:
            pass

        if "--hidden" not in sys.argv and "--minimized" not in sys.argv:
            with open(log_file, "a", encoding="utf-8") as lf:
                lf.write("Calling window.raise_() and activateWindow()...\n")
            if not window.isVisible():
                window.showMaximized() if win32_show_cmd == 3 else window.show()
                if hwnd:
                    try:
                        ctypes.windll.user32.ShowWindow(hwnd, win32_show_cmd)
                    except Exception:
                        pass
            window.raise_()
            window.activateWindow()
            try:
                if hwnd:
                    ctypes.windll.user32.SetForegroundWindow(hwnd)
            except Exception:
                pass

        app.processEvents()
        win32_vis = False
        try:
            if hwnd:
                win32_vis = bool(ctypes.windll.user32.IsWindowVisible(hwnd))
        except Exception:
            pass
        with open(log_file, "a", encoding="utf-8") as lf:
            lf.write(f"MainWindow shown. winId: {hwnd}, isVisible: {window.isVisible()}, win32Visible: {win32_vis}\n")

        _signal_splash_ready()
        if fallback_splash:
            fallback_splash.finish_and_fade_out()
            fallback_splash = None

        with open(log_file, "a", encoding="utf-8") as lf:
            lf.write("Entering app.exec()...\n")
        exit_code = app.exec()
        with open(log_file, "a", encoding="utf-8") as lf:
            lf.write(f"app.exec() ended with code {exit_code}.\n")
        try:
            logging.shutdown()
        except Exception:
            pass
        sys.exit(exit_code)

    except Exception as e:
        _signal_splash_ready()
        if fallback_splash:
            try:
                fallback_splash.close()
            except Exception:
                pass
        with open(log_file, "a", encoding="utf-8") as lf:
            lf.write(f"CRITICAL ERROR in main(): {e}\n")
            import traceback
            traceback.print_exc(file=lf)
        raise


if __name__ == "__main__":
    main()
