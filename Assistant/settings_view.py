"""
settings_view.py - Пользовательский интерфейс окна «Настройки» (Settings).
Оформлен в минималистичном фирменном темном стиле (Dark OLED #0b0b0e / #121216),
с неоново-фиолетовыми акцентами (#8b5cf6 / #a855f7) и эффектом frosted glass.

Содержит настройки и справку:
1. Местоположение и город (Location) — ручной ввод + кнопка «📍 Определить автоматически» через IP.
2. Выделение памяти (Лимит ОЗУ) — слайдер 512..8192 МБ, пресеты, live-мониторинг через psutil и контроль лимита.
3. Голосовой режим (Hands-Free) — Wake Word (openWakeWord), Silero VAD, выбор микрофона и порогов.
4. База знаний, FAQ и Live-консоль.
Сохранение в config.json и синхронизация с assistant_settings.json.
"""

import sys
import json
import psutil
import urllib.request
from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QLineEdit, QSlider, QProgressBar, QPlainTextEdit,
    QCheckBox, QComboBox, QFileDialog, QSpinBox
)
from PySide6.QtCore import Qt, Signal, QTimer, QThread, QObject, QEvent, QSize
from PySide6.QtGui import QPixmap

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from backend_engine import SettingsManager
from chat_widgets import AnimatedStackedWidget
from config_manager import ConfigManager, global_config_mgr
from live_console_widget import LiveConsolePanel
from shared.local_llm import (
    LIMAI_MODELS_CATALOG,
    clear_llm_logs,
    download_limai_model,
    get_limai_status,
    get_llm_logs,
    install_llama_cpp_runtime,
)
from shared.local_xtts import SOFT_XTTS_VOICES, global_xtts_client, list_available_voices, resolve_xtts_config
from shared.system_event_hub import emit_event, emit_probe
from shared.wake_phrase import NOIRA_MODEL_ID, is_noira_wake_model
from smooth_scroll import SmoothScrollArea
from system_doctor import check_github_latest_release, run_system_health_audit
from ui_theme import (
    SVG_ACTIVITY,
    SVG_BOLT,
    SVG_CHEVRON_DOWN,
    SVG_CHEVRON_UP,
    SVG_CPU,
    SVG_DOWNLOAD,
    SVG_FOLDER_OPEN,
    SVG_MIC,
    SVG_REFRESH,
    SVG_SEARCH,
    SVG_TERMINAL,
    SVG_TRASH,
    ThinSlider,
    ToggleSwitch,
    create_svg_icon,
    svg_to_pixmap,
)
from voice_listener import BUILTIN_WAKE_MODELS, get_voice_capabilities, list_input_devices

# SVG Иконки для интерфейса настроек
SVG_SETTINGS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>"""
SVG_MAP_PIN = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/></svg>"""
SVG_CHECK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>"""
SVG_CROSS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>"""
SVG_INFO = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>"""
SVG_HELP = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>"""
SVG_BOOK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/></svg>"""


def render_svg_pixmap(svg_code: str, color: str = "#8B5CF6", size: int = 20) -> QPixmap:
    return svg_to_pixmap(svg_code, color=color, size=size)


# =============================================================================
# Фоновый поток автоматического определения геолокации по IP
# =============================================================================
class GeoLocationThread(QThread):
    finished_geo = Signal(bool, str, str, str)  # ok, city, region, country

    def run(self):
        # 1. Попытка ip-api.com на русском языке
        emit_probe("Геолокация ip-api.com", "start", "Запрос http://ip-api.com/json/?lang=ru", component="GeoLocation")
        try:
            req = urllib.request.Request("http://ip-api.com/json/?lang=ru", headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if data.get("status") == "success":
                    city = data.get("city", "").strip()
                    region = data.get("regionName", "").strip()
                    country = data.get("country", "").strip()
                    if city:
                        emit_probe("Геолокация ip-api.com", "success", f"Определён город: {city} ({country})", component="GeoLocation")
                        self.finished_geo.emit(True, city, region, country)
                        return
        except Exception as exc:
            emit_probe("Геолокация ip-api.com", "warning", str(exc), component="GeoLocation")

        # 2. Попытка ipinfo.io
        emit_probe("Геолокация ipinfo.io", "start", "Запрос https://ipinfo.io/json", component="GeoLocation")
        try:
            req = urllib.request.Request("https://ipinfo.io/json", headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                city = data.get("city", "").strip()
                region = data.get("region", "").strip()
                country = data.get("country", "").strip()
                if city:
                    emit_probe("Геолокация ipinfo.io", "success", f"Определён город: {city} ({country})", component="GeoLocation")
                    self.finished_geo.emit(True, city, region, country)
                    return
        except Exception as exc:
            emit_probe("Геолокация ipinfo.io", "warning", str(exc), component="GeoLocation")

        # 3. Попытка ipapi.co
        emit_probe("Геолокация ipapi.co", "start", "Запрос https://ipapi.co/json/", component="GeoLocation")
        try:
            req = urllib.request.Request("https://ipapi.co/json/", headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                city = data.get("city", "").strip()
                region = data.get("region", "").strip()
                country = data.get("country_name", "").strip()
                if city:
                    emit_probe("Геолокация ipapi.co", "success", f"Определён город: {city} ({country})", component="GeoLocation")
                    self.finished_geo.emit(True, city, region, country)
                    return
        except Exception as exc:
            emit_probe("Геолокация ipapi.co", "error", str(exc), component="GeoLocation")

        emit_probe("Геолокация по IP", "error", "Все 3 провайдера геолокации недоступны", component="GeoLocation")
        self.finished_geo.emit(False, "", "", "")


# =============================================================================
# Интерактивный элемент FAQ (Accordion Item)
# =============================================================================
class FAQAccordionItem(QFrame):
    """Интерактивный раскрывающийся элемент FAQ с плавной стрелкой и поисковой фильтрацией."""
    def __init__(self, category_key: str, category_name: str, category_color: str, question: str, answer_html: str, parent=None):
        super().__init__(parent)
        self.category_key = category_key
        self.category_name = category_name
        self.question_text = question
        self.answer_html = answer_html
        self.is_expanded = False

        self.setStyleSheet(
            "QFrame { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 10px; }"
            "QFrame:hover { border: 1px solid #272730; background-color: #121217; }"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 11, 14, 11)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(10)

        cat_badge = QLabel(category_name.upper())
        cat_badge.setStyleSheet(
            f"background-color: rgba({category_color}, 0.12); border: 1px solid rgba({category_color}, 0.35); "
            f"border-radius: 5px; color: rgb({category_color}); font-size: 9px; font-weight: 700; "
            f"letter-spacing: 0.5px; padding: 2px 7px;"
        )
        header.addWidget(cat_badge)

        self.q_lbl = QLabel(question)
        self.q_lbl.setWordWrap(True)
        self.q_lbl.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 600; background: transparent; border: none;")
        header.addWidget(self.q_lbl, 1)

        self.arrow_lbl = QLabel()
        self.arrow_lbl.setFixedSize(16, 16)
        self.arrow_lbl.setPixmap(svg_to_pixmap(SVG_CHEVRON_DOWN, "#8B5CF6", 14))
        self.arrow_lbl.setStyleSheet("background: transparent; border: none;")
        header.addWidget(self.arrow_lbl)

        layout.addLayout(header)

        self.ans_frame = QFrame()
        self.ans_frame.setVisible(False)
        self.ans_frame.setStyleSheet(
            "background-color: #08080A; border: 1px solid #18181D; border-radius: 8px;"
        )
        ans_layout = QVBoxLayout(self.ans_frame)
        ans_layout.setContentsMargins(14, 12, 14, 12)

        self.ans_lbl = QLabel(answer_html)
        self.ans_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.ans_lbl.setWordWrap(True)
        self.ans_lbl.setStyleSheet(
            "color: #A1A1AA; font-size: 12px; line-height: 1.55; background: transparent; border: none;"
        )
        ans_layout.addWidget(self.ans_lbl)
        layout.addWidget(self.ans_frame)

        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle()
        super().mousePressEvent(event)

    def toggle(self, state: Optional[bool] = None):
        if state is None:
            self.is_expanded = not self.is_expanded
        else:
            self.is_expanded = state
        self.ans_frame.setVisible(self.is_expanded)
        self.arrow_lbl.setPixmap(
            svg_to_pixmap(SVG_CHEVRON_UP if self.is_expanded else SVG_CHEVRON_DOWN, "#8B5CF6", 14)
        )
        if self.is_expanded:
            self.setStyleSheet(
                "QFrame { background-color: #0E0E13; border: 1px solid #8B5CF6; border-radius: 10px; }"
            )
        else:
            self.setStyleSheet(
                "QFrame { background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 10px; }"
                "QFrame:hover { border: 1px solid #272730; background-color: #121217; }"
            )

    def matches_query(self, query: str, category_filter: str) -> bool:
        if category_filter != "all" and self.category_key.lower() != category_filter.lower():
            return False
        if not query:
            return True
        q = query.lower()
        return (
            q in self.question_text.lower()
            or q in self.ans_lbl.text().lower()
            or q in self.category_name.lower()
        )


class _NoWheelUnlessFocusedFilter(QObject):
    """Защищает QComboBox и QSlider от случайного переключения колесом мыши при скролле страницы."""

    def __init__(self, scroll_area, parent=None):
        super().__init__(parent)
        self._scroll_area = scroll_area

    def eventFilter(self, obj, event):
        if event is not None and event.type() == QEvent.Wheel and not obj.hasFocus():
            event.ignore()
            if self._scroll_area is not None:
                QApplication.sendEvent(self._scroll_area.viewport(), event)
            return True
        return False


class LimaiDownloadWorker(QThread):
    progress_signal = Signal(int, str)
    finished_signal = Signal(bool, str)

    def __init__(self, model_key: str, parent=None) -> None:
        super().__init__(parent)
        self.model_key = model_key

    def run(self) -> None:
        ok_rt, msg_rt = install_llama_cpp_runtime(
            prefer_cuda=True,
            progress_cb=lambda pct, txt: self.progress_signal.emit(max(1, pct // 2), txt),
        )
        if not ok_rt:
            self.finished_signal.emit(False, msg_rt)
            return
        ok_m, msg_m, _path = download_limai_model(
            model_key=self.model_key,
            progress_cb=lambda pct, txt: self.progress_signal.emit(50 + pct // 2, txt),
        )
        self.finished_signal.emit(ok_m, msg_m)


class LlmLogsConsoleWidget(QWidget):
    """Вкладка консоли логов LLM (Limai / Gemini): промпты, CPU/GPU, мс, tok/s, намерения и ошибки."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(10)

        top = QHBoxLayout()
        info = QLabel("Журнал обращений к LLM (Limai 1–3B и Google Gemini API): промпт, CPU/GPU, время, скорость, намерение и ошибки")
        info.setProperty("role", "subtitle")
        top.addWidget(info, 1)

        ref_btn = QPushButton(" Обновить")
        ref_btn.setProperty("variant", "secondary")
        ref_btn.setFixedHeight(30)
        ref_btn.setIcon(create_svg_icon(SVG_REFRESH, "#A1A1AA", "#F4F4F5", 13))
        ref_btn.setIconSize(QSize(13, 13))
        ref_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ref_btn.clicked.connect(self.refresh_logs)
        top.addWidget(ref_btn)

        clr_btn = QPushButton(" Очистить")
        clr_btn.setProperty("variant", "danger")
        clr_btn.setFixedHeight(30)
        clr_btn.setIcon(create_svg_icon(SVG_TRASH, "#EF4444", "#FFFFFF", 13))
        clr_btn.setIconSize(QSize(13, 13))
        clr_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clr_btn.clicked.connect(self._clear_all)
        top.addWidget(clr_btn)
        lay.addLayout(top)

        self.view_edit = QPlainTextEdit()
        self.view_edit.setReadOnly(True)
        self.view_edit.setStyleSheet(
            "QPlainTextEdit { background-color: #050507; border: 1px solid #18181D; border-radius: 12px; "
            "color: #E4E4E7; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 12px; padding: 10px; }"
        )
        lay.addWidget(self.view_edit, 1)
        self.refresh_logs()

    def refresh_logs(self) -> None:
        logs = get_llm_logs(limit=250)
        if not logs:
            self.view_edit.setPlainText("Логи LLM пока пусты — локальные команды работают напрямую без нагрузки на ИИ (0 мс).")
            return
        lines = []
        for it in logs:
            speed = f" | {it.get('tokens_per_sec', 0)} tok/s" if it.get("tokens_per_sec") else ""
            row = (
                f"[{it.get('timestamp')}] [{it.get('engine')} | {it.get('device')} | {it.get('model')}] "
                f"{it.get('intent')} • {it.get('elapsed_ms')} мс{speed} • {it.get('status').upper()}\n"
                f"  Prompt : {it.get('prompt_preview')}\n"
            )
            if it.get("response_preview"):
                row += f"  Answer : {it.get('response_preview')}\n"
            if it.get("error"):
                row += f"  ERROR  : {it.get('error')}\n"
            lines.append(row)
        self.view_edit.setPlainText("\n".join(lines))

    def _clear_all(self) -> None:
        clear_llm_logs()
        self.refresh_logs()


# =============================================================================
# Основной экран: SettingsMainView
# =============================================================================
class SettingsMainView(QWidget):
    """
    Пользовательский интерфейс настроек помощника.
    Встраивается в stacked_widget MainWindow.
    """
    back_to_chat_requested = Signal()
    toast_requested = Signal(str, str, str)  # title, message, icon_svg
    voice_settings_changed = Signal(dict)
    tts_settings_changed = Signal(dict)
    v21_automation_changed = Signal(dict)
    ai_engine_changed = Signal(str)

    def __init__(
        self,
        config_mgr: Optional[ConfigManager] = None,
        parent=None,
        settings_mgr: Optional[SettingsManager] = None,
        defer_device_scan: bool = False,
    ):
        super().__init__(parent)
        self.config_mgr = config_mgr or global_config_mgr
        self.settings_mgr = settings_mgr or SettingsManager()
        self.geo_thread: Optional[GeoLocationThread] = None
        self.faq_items = []
        self.faq_active_category = "all"
        self.faq_chips = {}
        self._defer_device_scan = bool(defer_device_scan)
        self._faq_built = False

        self._build_ui()
        # Лёгкая загрузка значений сразу, а тяжёлые проверки (аудиоустройства, Limai-статус,
        # Live-консоль и FAQ) откладываются на следующий тик event loop, чтобы не было чёрного экрана.
        self._load_values(skip_device_scan=True)
        QTimer.singleShot(0, self._finish_deferred_init)

        # Таймер для живого обновления потребления памяти через psutil (только пока вкладка открыта)
        self.ram_timer = QTimer(self)
        self.ram_timer.setInterval(2000)
        self.ram_timer.timeout.connect(self._on_ram_timer_tick)
        self.ram_timer.start()

    def _finish_deferred_init(self) -> None:
        self._wheel_guard = _NoWheelUnlessFocusedFilter(self.scroll_area, self)
        for ctrl in (*self.findChildren(QComboBox), *self.findChildren(QSlider), *self.findChildren(ThinSlider)):
            ctrl.setFocusPolicy(Qt.StrongFocus)
            ctrl.installEventFilter(self._wheel_guard)
        if not self._defer_device_scan:
            if hasattr(self, "_refresh_voice_devices"):
                QTimer.singleShot(40, self._refresh_voice_devices)
            if hasattr(self, "_refresh_limai_status_banner"):
                QTimer.singleShot(80, self._refresh_limai_status_banner)

    def _on_ram_timer_tick(self):
        if self.isVisible():
            self._update_live_ram()

    def _build_ui(self):
        self.setObjectName("SettingsMainViewContainer")

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(24, 20, 24, 20)
        root_layout.setSpacing(14)

        top_bar = QHBoxLayout()
        top_bar.setSpacing(12)

        header_vbox = QVBoxLayout()
        header_vbox.setSpacing(2)

        self.title_label = QLabel("Настройки системы")
        self.title_label.setProperty("role", "h1")
        header_vbox.addWidget(self.title_label)

        self.subtitle_label = QLabel("Местоположение, лимит ОЗУ, голосовой режим, справочник и Live-консоль")
        self.subtitle_label.setProperty("role", "subtitle")
        header_vbox.addWidget(self.subtitle_label)

        top_bar.addLayout(header_vbox)
        top_bar.addStretch()

        seg_bar = QFrame()
        seg_bar.setProperty("variant", "segmented")
        tabs_bar = QHBoxLayout(seg_bar)
        tabs_bar.setContentsMargins(3, 3, 3, 3)
        tabs_bar.setSpacing(3)

        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)

        self.tab_params_btn = QPushButton(" Параметры")
        self.tab_params_btn.setObjectName("SettingsTabParamsBtn")
        self.tab_params_btn.setProperty("variant", "segment")
        self.tab_params_btn.setCheckable(True)
        self.tab_params_btn.setIcon(create_svg_icon(SVG_SETTINGS, "#A1A1AA", "#FFFFFF", 14))
        self.tab_params_btn.setIconSize(QSize(14, 14))
        self.tab_params_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tab_params_btn.setFixedHeight(30)
        self.tab_params_btn.clicked.connect(lambda: self._switch_tab(0))
        self._tab_group.addButton(self.tab_params_btn, 0)
        tabs_bar.addWidget(self.tab_params_btn)

        self.tab_console_btn = QPushButton(" Live-консоль · LIVE")
        self.tab_console_btn.setObjectName("SettingsTabConsoleBtn")
        self.tab_console_btn.setProperty("variant", "segment")
        self.tab_console_btn.setCheckable(True)
        self.tab_console_btn.setIcon(create_svg_icon(SVG_TERMINAL, "#A1A1AA", "#FFFFFF", 14))
        self.tab_console_btn.setIconSize(QSize(14, 14))
        self.tab_console_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tab_console_btn.setFixedHeight(30)
        self.tab_console_btn.clicked.connect(lambda: self._switch_tab(1))
        self._tab_group.addButton(self.tab_console_btn, 1)
        tabs_bar.addWidget(self.tab_console_btn)

        self.tab_llm_logs_btn = QPushButton(" Логи LLM")
        self.tab_llm_logs_btn.setObjectName("SettingsTabLlmLogsBtn")
        self.tab_llm_logs_btn.setProperty("variant", "segment")
        self.tab_llm_logs_btn.setCheckable(True)
        self.tab_llm_logs_btn.setIcon(create_svg_icon(SVG_CPU, "#A1A1AA", "#FFFFFF", 14))
        self.tab_llm_logs_btn.setIconSize(QSize(14, 14))
        self.tab_llm_logs_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tab_llm_logs_btn.setFixedHeight(30)
        self.tab_llm_logs_btn.clicked.connect(lambda: self._switch_tab(2))
        self._tab_group.addButton(self.tab_llm_logs_btn, 2)
        tabs_bar.addWidget(self.tab_llm_logs_btn)

        self.tab_faq_btn = QPushButton(" FAQ")
        self.tab_faq_btn.setObjectName("SettingsTabFaqBtn")
        self.tab_faq_btn.setProperty("variant", "segment")
        self.tab_faq_btn.setCheckable(True)
        self.tab_faq_btn.setIcon(create_svg_icon(SVG_INFO, "#A1A1AA", "#FFFFFF", 14))
        self.tab_faq_btn.setIconSize(QSize(14, 14))
        self.tab_faq_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tab_faq_btn.setFixedHeight(30)
        self.tab_faq_btn.clicked.connect(lambda: self._switch_tab(3))
        self._tab_group.addButton(self.tab_faq_btn, 3)
        tabs_bar.addWidget(self.tab_faq_btn)

        top_bar.addWidget(seg_bar)
        root_layout.addLayout(top_bar)

        self.tab_stack = AnimatedStackedWidget()
        root_layout.addWidget(self.tab_stack, 1)

        params_page = QWidget()
        params_page.setStyleSheet("background: transparent;")
        params_page_layout = QVBoxLayout(params_page)
        params_page_layout.setContentsMargins(0, 0, 0, 0)
        params_page_layout.setSpacing(10)

        self.scroll_area = SmoothScrollArea()
        self.scroll_area.setObjectName("SettingsScrollArea")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll_area.setStyleSheet("#SettingsScrollArea { background: transparent; border: none; }")

        cards_container = QWidget()
        cards_container.setObjectName("CardsContainer")
        cards_container.setMaximumWidth(1180)
        cards_container.setStyleSheet("#CardsContainer { background: transparent; }")

        cards_layout = QVBoxLayout(cards_container)
        cards_layout.setContentsMargins(0, 4, 8, 72)
        cards_layout.setSpacing(14)

        # ---------------------------------------------------------------------
        # КАРТОЧКА 1: Местоположение (Location Settings)
        # ---------------------------------------------------------------------
        self.card_loc = self._build_card_frame()
        card_loc_layout = QVBoxLayout(self.card_loc)
        card_loc_layout.setContentsMargins(18, 16, 18, 16)
        card_loc_layout.setSpacing(10)

        card_loc_header = QHBoxLayout()
        icon_loc = QLabel()
        icon_loc.setPixmap(render_svg_pixmap(SVG_MAP_PIN, "#8b5cf6", 20))
        icon_loc.setStyleSheet("background: transparent; border: none;")
        card_loc_header.addWidget(icon_loc)

        loc_text_box = QVBoxLayout()
        loc_text_box.setSpacing(2)
        self.loc_title_lbl = QLabel("1. Местоположение и город")
        self.loc_title_lbl.setProperty("role", "h2")
        self.loc_sub_lbl = QLabel("Используется для точного прогноза погоды Open-Meteo, виджетов времени и локальных ответов ИИ")
        self.loc_sub_lbl.setProperty("role", "caption")
        loc_text_box.addWidget(self.loc_title_lbl)
        loc_text_box.addWidget(self.loc_sub_lbl)
        card_loc_header.addLayout(loc_text_box)
        card_loc_header.addStretch()
        card_loc_layout.addLayout(card_loc_header)

        loc_controls = QHBoxLayout()
        loc_controls.setSpacing(10)

        self.city_input = QLineEdit()
        self.city_input.setObjectName("CityInput")
        self.city_input.setFixedHeight(36)
        self.city_input.setPlaceholderText("Введите ваш город (например: Москва, Санкт-Петербург, Казань...)")
        self.city_input.textChanged.connect(self._on_city_text_changed)
        loc_controls.addWidget(self.city_input, 1)

        self.auto_loc_btn = QPushButton(" Определить автоматически")
        self.auto_loc_btn.setObjectName("AutoLocBtn")
        self.auto_loc_btn.setProperty("variant", "secondary")
        self.auto_loc_btn.setIcon(create_svg_icon(SVG_MAP_PIN, "#8B5CF6", "#FFFFFF", 14))
        self.auto_loc_btn.setIconSize(QSize(14, 14))
        self.auto_loc_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.auto_loc_btn.setFixedHeight(36)
        self.auto_loc_btn.clicked.connect(self._start_auto_geolocation)
        loc_controls.addWidget(self.auto_loc_btn)

        card_loc_layout.addLayout(loc_controls)

        self.loc_status_lbl = QLabel()
        self.loc_status_lbl.setStyleSheet("color: #A78BFA; font-size: 11px; font-weight: 500; background: transparent;")
        card_loc_layout.addWidget(self.loc_status_lbl)

        tg_client_row = QHBoxLayout()
        tg_client_row.setSpacing(10)
        tg_client_lbl = QLabel("Клиент Telegram")
        tg_client_lbl.setFixedWidth(150)
        tg_client_lbl.setProperty("role", "caption")
        tg_client_row.addWidget(tg_client_lbl)

        self.tg_client_combo = QComboBox()
        self.tg_client_combo.setObjectName("TelegramClientCombo")
        self.tg_client_combo.setFixedHeight(36)
        self.tg_client_combo.addItem("Telegram Desktop (стандартный)", "telegram")
        self.tg_client_combo.addItem("AyuGram (открывать при команде «Телеграм»)", "ayugram")
        self.tg_client_combo.addItem("Автоопределение (AyuGram / Telegram)", "auto")
        self.tg_client_combo.setToolTip(
            "Выберите, какое приложение открывать, когда вы говорите «Ноира, открой телеграм»"
        )
        tg_client_row.addWidget(self.tg_client_combo, 1)
        card_loc_layout.addLayout(tg_client_row)

        cards_layout.addWidget(self.card_loc)

        # ---------------------------------------------------------------------
        # КАРТОЧКА 2: Выделение оперативной памяти (RAM Limit)
        # ---------------------------------------------------------------------
        self.card_ram = self._build_card_frame()
        card_ram_layout = QVBoxLayout(self.card_ram)
        card_ram_layout.setContentsMargins(18, 16, 18, 16)
        card_ram_layout.setSpacing(10)

        card_ram_header = QHBoxLayout()
        icon_ram = QLabel()
        icon_ram.setPixmap(render_svg_pixmap(SVG_CPU, "#8b5cf6", 20))
        icon_ram.setStyleSheet("background: transparent; border: none;")
        card_ram_header.addWidget(icon_ram)

        ram_text_box = QVBoxLayout()
        ram_text_box.setSpacing(2)
        self.ram_title_lbl = QLabel("2. Выделение памяти (Лимит ОЗУ)")
        self.ram_title_lbl.setProperty("role", "h2")
        self.ram_sub_lbl = QLabel("Ограничивает максимальный объем ОЗУ для фоновых процессов ИИ и кэширования")
        self.ram_sub_lbl.setProperty("role", "caption")
        ram_text_box.addWidget(self.ram_title_lbl)
        ram_text_box.addWidget(self.ram_sub_lbl)
        card_ram_header.addLayout(ram_text_box)
        card_ram_header.addStretch()

        total_ram_gb = psutil.virtual_memory().total / (1024 ** 3)
        avail_ram_gb = psutil.virtual_memory().available / (1024 ** 3)
        self.sys_ram_lbl = QLabel(f"Всего: {total_ram_gb:.1f} ГБ ОЗУ · Доступно: {avail_ram_gb:.1f} ГБ")
        self.sys_ram_lbl.setStyleSheet(
            "color: #A1A1AA; background-color: #08080A; border: 1px solid #18181D; border-radius: 6px; "
            "padding: 4px 10px; font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 500;"
        )
        card_ram_header.addWidget(self.sys_ram_lbl)
        card_ram_layout.addLayout(card_ram_header)

        ram_monitor_row = QHBoxLayout()
        self.live_ram_lbl = QLabel("Использовано: ... МБ / Лимит: 2048 МБ")
        self.live_ram_lbl.setStyleSheet(
            "color: #F4F4F5; font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 600; background: transparent;"
        )
        ram_monitor_row.addWidget(self.live_ram_lbl)
        ram_monitor_row.addStretch()

        self.ram_pct_lbl = QLabel("0.0% от лимита")
        self.ram_pct_lbl.setStyleSheet(
            "color: #A78BFA; font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 600; background: transparent;"
        )
        ram_monitor_row.addWidget(self.ram_pct_lbl)
        card_ram_layout.addLayout(ram_monitor_row)

        self.ram_bar = QProgressBar()
        self.ram_bar.setFixedHeight(6)
        self.ram_bar.setTextVisible(False)
        self.ram_bar.setRange(0, 100)
        self.ram_bar.setValue(5)
        card_ram_layout.addWidget(self.ram_bar)

        self.ram_slider = ThinSlider(Qt.Orientation.Horizontal)
        self.ram_slider.setObjectName("RamSlider")
        self.ram_slider.setMaximumWidth(320)
        self.ram_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ram_slider.setRange(512, 8192)
        self.ram_slider.setSingleStep(256)
        self.ram_slider.setValue(2048)
        self.ram_slider.valueChanged.connect(self._on_slider_changed)
        card_ram_layout.addWidget(self.ram_slider)

        presets_row = QHBoxLayout()
        presets_row.setSpacing(6)

        presets = [
            (512, "512 МБ (Эко)"),
            (1024, "1 ГБ (Базовый)"),
            (2048, "2 ГБ (Стандарт)"),
            (4096, "4 ГБ (Игры/AI)"),
            (8192, "8 ГБ (Максимум)"),
        ]
        for val, label in presets:
            chip = QPushButton(label)
            chip.setProperty("variant", "secondary")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setFixedHeight(28)
            chip.clicked.connect(lambda checked=False, v=val: self.ram_slider.setValue(v))
            presets_row.addWidget(chip)

        presets_row.addStretch()
        card_ram_layout.addLayout(presets_row)

        cards_layout.addWidget(self.card_ram)

        # ---------------------------------------------------------------------
        # КАРТОЧКА 3: Голосовой режим (Hands-Free: Wake Word + Silero VAD)
        # ---------------------------------------------------------------------
        self.card_voice = self._build_voice_card()
        cards_layout.addWidget(self.card_voice)

        # КАРТОЧКА 3.5: Автоматизация (Клипы, Алерты и Доктор системы)
        self.card_v21 = self._build_v21_automation_card()
        cards_layout.addWidget(self.card_v21)

        # КАРТОЧКА 3.7: Локальная LLM Limai и выбор ИИ-движка (v3.0)
        self.card_limai = self._build_limai_card()
        cards_layout.addWidget(self.card_limai)

        # КАРТОЧКА 3.8: Горячие клавиши (Hotkeys) (v3.2)
        self.card_hotkeys = self._build_hotkeys_card()
        cards_layout.addWidget(self.card_hotkeys)

        cards_layout.addStretch()

        self.scroll_area.setWidget(cards_container)

        for _cb in cards_container.findChildren(QComboBox):
            _cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            _cb.setMinimumContentsLength(14)
        params_page_layout.addWidget(self.scroll_area, 1)

        # ---------------------------------------------------------------------
        # 3. Нижняя панель действий (Action Bar): «Сохранить» + «Сбросить»
        # ---------------------------------------------------------------------
        footer_frame = QFrame()
        footer_frame.setFixedHeight(58)
        footer_frame.setStyleSheet(
            "background-color: #050507; border-top: 1px solid #141418;"
        )
        footer_layout = QHBoxLayout(footer_frame)
        footer_layout.setContentsMargins(0, 10, 0, 2)
        footer_layout.setSpacing(10)

        self.reset_btn = QPushButton(" Сбросить настройки")
        self.reset_btn.setObjectName("SettingsResetBtn")
        self.reset_btn.setProperty("variant", "secondary")
        self.reset_btn.setIcon(create_svg_icon(SVG_REFRESH, "#A1A1AA", "#F4F4F5", 14))
        self.reset_btn.setIconSize(QSize(14, 14))
        self.reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_btn.setFixedHeight(36)
        self.reset_btn.clicked.connect(self._reset_defaults)
        footer_layout.addWidget(self.reset_btn)

        footer_layout.addStretch()

        self.save_btn = QPushButton(" Сохранить изменения")
        self.save_btn.setObjectName("SettingsSaveBtn")
        self.save_btn.setProperty("variant", "primary")
        self.save_btn.setIcon(create_svg_icon(SVG_CHECK, "#FFFFFF", "#FFFFFF", 14))
        self.save_btn.setIconSize(QSize(14, 14))
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.setFixedHeight(36)
        self.save_btn.clicked.connect(self.save_settings)
        footer_layout.addWidget(self.save_btn)

        params_page_layout.addWidget(footer_frame)
        self.tab_stack.addWidget(params_page)

        self.live_console = LiveConsolePanel(self, defer_initial_poll=True)
        self.live_console.error_count_changed.connect(self._on_console_error_count_changed)
        self.tab_stack.addWidget(self.live_console)

        self.llm_logs_console = LlmLogsConsoleWidget(self)
        self.tab_stack.addWidget(self.llm_logs_console)

        # Отдельная подвкладка FAQ (ленивая сборка 24 элементов при первом открытии)
        self.faq_page = QWidget()
        self.faq_page.setStyleSheet("background: transparent;")
        faq_page_lay = QVBoxLayout(self.faq_page)
        faq_page_lay.setContentsMargins(0, 0, 0, 0)
        faq_scroll = SmoothScrollArea()
        faq_scroll.setWidgetResizable(True)
        faq_scroll.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        faq_scroll.setFrameShape(QFrame.Shape.NoFrame)
        faq_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        faq_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._faq_host = QWidget()
        self._faq_host.setMaximumWidth(1180)
        self._faq_host.setStyleSheet("background: transparent;")
        self._faq_host_lay = QVBoxLayout(self._faq_host)
        self._faq_host_lay.setContentsMargins(0, 4, 8, 72)
        self._faq_host_lay.setSpacing(12)
        faq_scroll.setWidget(self._faq_host)
        faq_page_lay.addWidget(faq_scroll, 1)
        self.tab_stack.addWidget(self.faq_page)

        self._switch_tab(0)

    def _build_card_frame(self) -> QFrame:
        """Создает карточку настроек в стиле OLED."""
        frame = QFrame()
        frame.setProperty("variant", "card")
        return frame

    # =========================================================================
    # Карточка 3: Голосовой режим (Hands-Free)
    # =========================================================================
    def _build_voice_card(self) -> QFrame:
        """Создает секцию настройки локального Wake Word (openWakeWord) и Silero VAD."""
        card = self._build_card_frame()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        card_layout.setSpacing(12)

        header = QHBoxLayout()
        icon_mic = QLabel()
        icon_mic.setPixmap(render_svg_pixmap(SVG_MIC, "#a855f7", 20))
        icon_mic.setStyleSheet("background: transparent; border: none;")
        header.addWidget(icon_mic)

        v_text_box = QVBoxLayout()
        v_text_box.setSpacing(2)
        voice_title = QLabel("3. Голосовой режим (Hands-Free)")
        voice_title.setProperty("role", "h2")
        voice_sub = QLabel(
            "Активация по ключевому слову (openWakeWord) и локальная детекция речи (Silero VAD)"
        )
        voice_sub.setProperty("role", "caption")
        v_text_box.addWidget(voice_title)
        v_text_box.addWidget(voice_sub)
        header.addLayout(v_text_box)
        header.addStretch()

        self.voice_enabled_cb = ToggleSwitch("Включить Hands-Free режим")
        self.voice_enabled_cb.setObjectName("VoiceHandsfreeCheckBox")
        self.voice_enabled_cb.setCursor(Qt.CursorShape.PointingHandCursor)
        self.voice_enabled_cb.setStyleSheet(
            "color: #F4F4F5; font-size: 12px; font-weight: 600; background: transparent;"
        )
        header.addWidget(self.voice_enabled_cb)
        card_layout.addLayout(header)

        self.voice_caps_lbl = QLabel()
        self.voice_caps_lbl.setWordWrap(True)
        self.voice_caps_lbl.setStyleSheet(
            "color: #A1A1AA; font-size: 11px; background-color: #08080A; "
            "border: 1px solid #18181D; border-radius: 8px; padding: 8px 10px;"
        )
        card_layout.addWidget(self.voice_caps_lbl)

        mic_row = QHBoxLayout()
        mic_row.setSpacing(10)
        mic_lbl = QLabel("Микрофон")
        mic_lbl.setFixedWidth(150)
        mic_lbl.setProperty("role", "caption")
        mic_row.addWidget(mic_lbl)

        self.voice_mic_combo = QComboBox()
        self.voice_mic_combo.setObjectName("VoiceMicCombo")
        self.voice_mic_combo.setFixedHeight(36)
        mic_row.addWidget(self.voice_mic_combo, 1)

        self.voice_refresh_mic_btn = QPushButton(" Обновить")
        self.voice_refresh_mic_btn.setProperty("variant", "secondary")
        self.voice_refresh_mic_btn.setIcon(create_svg_icon(SVG_REFRESH, "#A1A1AA", "#F4F4F5", 13))
        self.voice_refresh_mic_btn.setIconSize(QSize(13, 13))
        self.voice_refresh_mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.voice_refresh_mic_btn.setFixedHeight(36)
        self.voice_refresh_mic_btn.clicked.connect(lambda: self._refresh_voice_devices())
        mic_row.addWidget(self.voice_refresh_mic_btn)
        card_layout.addLayout(mic_row)

        model_row = QHBoxLayout()
        model_row.setSpacing(10)
        model_lbl = QLabel("Модель Wake Word")
        model_lbl.setFixedWidth(150)
        model_lbl.setProperty("role", "caption")
        model_row.addWidget(model_lbl)

        self.wake_model_combo = QComboBox()
        self.wake_model_combo.setObjectName("WakeModelCombo")
        self.wake_model_combo.setEditable(True)
        self.wake_model_combo.setFixedHeight(36)
        for preset in BUILTIN_WAKE_MODELS:
            label = "noira_ru — «Ноира, ...» (Русский Wake Word + VAD)" if preset == NOIRA_MODEL_ID else preset
            self.wake_model_combo.addItem(label, preset)
        self.wake_model_combo.currentTextChanged.connect(lambda _t: self._refresh_voice_capabilities_banner())
        model_row.addWidget(self.wake_model_combo, 1)

        self.voice_browse_model_btn = QPushButton(" Файл .onnx/.tflite")
        self.voice_browse_model_btn.setProperty("variant", "secondary")
        self.voice_browse_model_btn.setIcon(create_svg_icon(SVG_FOLDER_OPEN, "#A1A1AA", "#F4F4F5", 13))
        self.voice_browse_model_btn.setIconSize(QSize(13, 13))
        self.voice_browse_model_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.voice_browse_model_btn.setFixedHeight(36)
        self.voice_browse_model_btn.clicked.connect(self._browse_wake_model)
        model_row.addWidget(self.voice_browse_model_btn)
        card_layout.addLayout(model_row)

        wake_thr_row = QHBoxLayout()
        wake_thr_lbl = QLabel("Порог Wake Word")
        wake_thr_lbl.setFixedWidth(150)
        wake_thr_lbl.setProperty("role", "caption")
        wake_thr_row.addWidget(wake_thr_lbl)

        self.wake_threshold_slider = ThinSlider(Qt.Orientation.Horizontal)
        self.wake_threshold_slider.setMaximumWidth(280)
        self.wake_threshold_slider.setObjectName("WakeThresholdSlider")
        self.wake_threshold_slider.setRange(10, 95)
        self.wake_threshold_slider.setValue(50)
        self.wake_threshold_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.wake_threshold_slider.valueChanged.connect(self._update_voice_slider_labels)
        wake_thr_row.addWidget(self.wake_threshold_slider, 1)

        self.wake_threshold_val_lbl = QLabel("0.50")
        self.wake_threshold_val_lbl.setFixedWidth(64)
        self.wake_threshold_val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.wake_threshold_val_lbl.setStyleSheet("color: #A78BFA; font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 600; background: transparent;")
        wake_thr_row.addWidget(self.wake_threshold_val_lbl)
        card_layout.addLayout(wake_thr_row)

        vad_thr_row = QHBoxLayout()
        vad_thr_lbl = QLabel("Чувствительность VAD")
        vad_thr_lbl.setFixedWidth(150)
        vad_thr_lbl.setProperty("role", "caption")
        vad_thr_row.addWidget(vad_thr_lbl)

        self.vad_threshold_slider = ThinSlider(Qt.Orientation.Horizontal)
        self.vad_threshold_slider.setMaximumWidth(280)
        self.vad_threshold_slider.setObjectName("VadThresholdSlider")
        self.vad_threshold_slider.setRange(10, 95)
        self.vad_threshold_slider.setValue(50)
        self.vad_threshold_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.vad_threshold_slider.valueChanged.connect(self._update_voice_slider_labels)
        vad_thr_row.addWidget(self.vad_threshold_slider, 1)

        self.vad_threshold_val_lbl = QLabel("0.50")
        self.vad_threshold_val_lbl.setFixedWidth(64)
        self.vad_threshold_val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.vad_threshold_val_lbl.setStyleSheet("color: #A78BFA; font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 600; background: transparent;")
        vad_thr_row.addWidget(self.vad_threshold_val_lbl)
        card_layout.addLayout(vad_thr_row)

        vad_sil_row = QHBoxLayout()
        vad_sil_lbl = QLabel("Пауза VAD (стоп)")
        vad_sil_lbl.setFixedWidth(150)
        vad_sil_lbl.setProperty("role", "caption")
        vad_sil_row.addWidget(vad_sil_lbl)

        self.vad_silence_slider = ThinSlider(Qt.Orientation.Horizontal)
        self.vad_silence_slider.setMaximumWidth(280)
        self.vad_silence_slider.setObjectName("VadSilenceSlider")
        self.vad_silence_slider.setRange(5, 30)
        self.vad_silence_slider.setValue(12)
        self.vad_silence_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.vad_silence_slider.valueChanged.connect(self._update_voice_slider_labels)
        vad_sil_row.addWidget(self.vad_silence_slider, 1)

        self.vad_silence_val_lbl = QLabel("1.2 сек")
        self.vad_silence_val_lbl.setFixedWidth(64)
        self.vad_silence_val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.vad_silence_val_lbl.setStyleSheet("color: #A78BFA; font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 600; background: transparent;")
        vad_sil_row.addWidget(self.vad_silence_val_lbl)
        card_layout.addLayout(vad_sil_row)

        tts_header_row = QHBoxLayout()
        tts_header_row.setSpacing(10)
        tts_hdr = QLabel("Озвучка ответов (Coqui XTTS-v2 / Резервный TTS)")
        tts_hdr.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 600; margin-top: 4px; background: transparent;")
        tts_header_row.addWidget(tts_hdr)
        tts_header_row.addStretch()

        self.tts_enabled_cb = ToggleSwitch("Озвучивать ответы")
        self.tts_enabled_cb.setObjectName("TtsEnabledCheckBox")
        self.tts_enabled_cb.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tts_enabled_cb.setChecked(True)
        self.tts_enabled_cb.setToolTip("При отключении Ноира не будет озвучивать ответы (только текст)")
        self.tts_enabled_cb.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 600; background: transparent;")
        self.tts_enabled_cb.stateChanged.connect(lambda _s: self._refresh_voice_capabilities_banner())
        tts_header_row.addWidget(self.tts_enabled_cb)
        card_layout.addLayout(tts_header_row)

        tts_eng_row = QHBoxLayout()
        tts_eng_lbl = QLabel("Движок TTS")
        tts_eng_lbl.setFixedWidth(150)
        tts_eng_lbl.setProperty("role", "caption")
        tts_eng_row.addWidget(tts_eng_lbl)

        self.tts_engine_combo = QComboBox()
        self.tts_engine_combo.setObjectName("TtsEngineCombo")
        self.tts_engine_combo.setFixedHeight(36)
        self.tts_engine_combo.addItem("xtts_v2 — Coqui XTTS-v2 (Локально, CUDA/CPU)", "xtts_v2")
        self.tts_engine_combo.addItem("edge_tts — Microsoft Edge-TTS (Онлайн)", "edge_tts")
        self.tts_engine_combo.addItem("sapi — Windows SAPI (Оффлайн резерв)", "sapi")
        self.tts_engine_combo.currentIndexChanged.connect(lambda _i: self._refresh_voice_capabilities_banner())
        tts_eng_row.addWidget(self.tts_engine_combo, 1)

        self.tts_device_combo = QComboBox()
        self.tts_device_combo.setObjectName("TtsDeviceCombo")
        self.tts_device_combo.setFixedHeight(36)
        self.tts_device_combo.setMinimumWidth(160)
        self.tts_device_combo.addItem("Авто (CUDA -> CPU)", "auto")
        self.tts_device_combo.addItem("CUDA (GPU)", "cuda")
        self.tts_device_combo.addItem("CPU", "cpu")
        tts_eng_row.addWidget(self.tts_device_combo)
        card_layout.addLayout(tts_eng_row)

        tts_spk_row = QHBoxLayout()
        tts_spk_lbl = QLabel("Голос XTTS-v2")
        tts_spk_lbl.setFixedWidth(150)
        tts_spk_lbl.setProperty("role", "caption")
        tts_spk_row.addWidget(tts_spk_lbl)

        self.tts_speaker_combo = QComboBox()
        self.tts_speaker_combo.setObjectName("TtsSpeakerCombo")
        self.tts_speaker_combo.setEditable(True)
        self.tts_speaker_combo.setFixedHeight(36)
        for spk_name in SOFT_XTTS_VOICES:
            self.tts_speaker_combo.addItem(spk_name, spk_name)
        tts_spk_row.addWidget(self.tts_speaker_combo, 1)
        card_layout.addLayout(tts_spk_row)

        tts_wav_row = QHBoxLayout()
        tts_wav_row.setSpacing(8)
        tts_wav_lbl = QLabel("Клон голоса (.wav)")
        tts_wav_lbl.setFixedWidth(150)
        tts_wav_lbl.setProperty("role", "caption")
        tts_wav_row.addWidget(tts_wav_lbl)

        self.tts_custom_wav_combo = QComboBox()
        self.tts_custom_wav_combo.setObjectName("TtsCustomWavCombo")
        self.tts_custom_wav_combo.setFixedHeight(36)
        self._populate_custom_voice_wavs()
        tts_wav_row.addWidget(self.tts_custom_wav_combo, 1)

        self.tts_browse_wav_btn = QPushButton(" Свой .wav")
        self.tts_browse_wav_btn.setProperty("variant", "secondary")
        self.tts_browse_wav_btn.setIcon(create_svg_icon(SVG_FOLDER_OPEN, "#A1A1AA", "#F4F4F5", 13))
        self.tts_browse_wav_btn.setIconSize(QSize(13, 13))
        self.tts_browse_wav_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tts_browse_wav_btn.setFixedHeight(36)
        self.tts_browse_wav_btn.clicked.connect(self._browse_custom_voice_wav)
        tts_wav_row.addWidget(self.tts_browse_wav_btn)

        self.tts_warmup_btn = QPushButton(" Прогреть кэш")
        self.tts_warmup_btn.setProperty("variant", "secondary")
        self.tts_warmup_btn.setIcon(create_svg_icon(SVG_BOLT, "#8B5CF6", "#FFFFFF", 13))
        self.tts_warmup_btn.setIconSize(QSize(13, 13))
        self.tts_warmup_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tts_warmup_btn.setFixedHeight(36)
        self.tts_warmup_btn.clicked.connect(self._warmup_xtts_cache)
        tts_wav_row.addWidget(self.tts_warmup_btn)
        card_layout.addLayout(tts_wav_row)

        tts_spd_row = QHBoxLayout()
        tts_spd_lbl = QLabel("Скорость речи XTTS")
        tts_spd_lbl.setFixedWidth(150)
        tts_spd_lbl.setProperty("role", "caption")
        tts_spd_row.addWidget(tts_spd_lbl)

        self.tts_speed_slider = ThinSlider(Qt.Orientation.Horizontal)
        self.tts_speed_slider.setMaximumWidth(280)
        self.tts_speed_slider.setObjectName("TtsSpeedSlider")
        self.tts_speed_slider.setRange(50, 200)
        self.tts_speed_slider.setValue(100)
        self.tts_speed_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tts_speed_slider.valueChanged.connect(self._update_voice_slider_labels)
        tts_spd_row.addWidget(self.tts_speed_slider, 1)

        self.tts_speed_val_lbl = QLabel("1.00x")
        self.tts_speed_val_lbl.setFixedWidth(64)
        self.tts_speed_val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.tts_speed_val_lbl.setStyleSheet("color: #A78BFA; font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 600; background: transparent;")
        tts_spd_row.addWidget(self.tts_speed_val_lbl)
        card_layout.addLayout(tts_spd_row)

        stt_row = QHBoxLayout()
        stt_row.setSpacing(10)
        stt_lbl = QLabel("Распознавание (STT)")
        stt_lbl.setFixedWidth(150)
        stt_lbl.setProperty("role", "caption")
        stt_row.addWidget(stt_lbl)

        self.stt_engine_combo = QComboBox()
        self.stt_engine_combo.setObjectName("SttEngineCombo")
        self.stt_engine_combo.setFixedHeight(36)
        self.stt_engine_combo.addItem("Авто (Google N-best -> Whisper оффлайн)", "auto")
        self.stt_engine_combo.addItem("Faster-Whisper (100% Оффлайн)", "faster_whisper")
        self.stt_engine_combo.addItem("Google Speech API (Онлайн)", "google")
        self.stt_engine_combo.addItem("Vosk (Оффлайн — нужна модель в models/)", "vosk")
        stt_row.addWidget(self.stt_engine_combo, 2)

        self.stt_whisper_combo = QComboBox()
        self.stt_whisper_combo.setObjectName("SttWhisperCombo")
        self.stt_whisper_combo.setFixedHeight(36)
        self.stt_whisper_combo.addItem("Whisper: tiny (сверхбыстрый)", "tiny")
        self.stt_whisper_combo.addItem("Whisper: base (баланс)", "base")
        self.stt_whisper_combo.addItem("Whisper: small (точный)", "small")
        self.stt_whisper_combo.addItem("Whisper: medium (GPU)", "medium")
        stt_row.addWidget(self.stt_whisper_combo, 1)
        card_layout.addLayout(stt_row)

        return card

    def _populate_custom_voice_wavs(self, selected_path: str = ""):
        if not hasattr(self, "tts_custom_wav_combo"):
            return
        self.tts_custom_wav_combo.clear()
        self.tts_custom_wav_combo.addItem("По умолчанию (Ноира / спикер XTTS)", "")
        seen = set()
        voices_info = list_available_voices()
        wav_entries = voices_info.get("custom_wavs", []) if isinstance(voices_info, dict) else []
        for item in wav_entries:
            p = str(item.get("path") or "").strip()
            lbl = str(item.get("name") or Path(p).name)
            if p and p not in seen:
                seen.add(p)
                self.tts_custom_wav_combo.addItem(create_svg_icon(SVG_MIC, "#A1A1AA", "#FFFFFF", 13), lbl, p)
        sel = (selected_path or "").strip()
        if sel and sel not in seen:
            self.tts_custom_wav_combo.addItem(create_svg_icon(SVG_MIC, "#8B5CF6", "#FFFFFF", 13), f"Свой файл: {Path(sel).name}", sel)
        idx = self.tts_custom_wav_combo.findData(sel)
        self.tts_custom_wav_combo.setCurrentIndex(idx if idx >= 0 else 0)

    def _browse_custom_voice_wav(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите образец голоса (.wav, 6–20 сек)",
            str(Path.home()),
            "WAV Audio (*.wav);;Все файлы (*.*)",
        )
        if path:
            self._populate_custom_voice_wavs(path)

    def _warmup_xtts_cache(self):
        import threading
        settings_ov = dict(self.settings_mgr.get_tts_settings())
        wav_sel = str(self.tts_custom_wav_combo.currentData() or "").strip()
        if wav_sel:
            settings_ov["tts_custom_wav_path"] = wav_sel

        def _bg():
            warmed = global_xtts_client.warmup_common_phrases(settings_override=settings_ov)
            msg = f"Прогрето новых фраз в кэше: {warmed}"
            emit_event("noira", "SUCCESS" if warmed > 0 else "INFO", "VoiceTTS", msg)
            QTimer.singleShot(
                0,
                lambda: self.toast_requested.emit("Кэш фраз XTTS", msg, SVG_CHECK if warmed > 0 else SVG_INFO),
            )

        threading.Thread(target=_bg, daemon=True, name="XTTSWarmupPhrases").start()
        self.toast_requested.emit("Прогрев кэша", "Генерация быстрых ответов запущена в фоне...", SVG_INFO)

    def _build_v21_automation_card(self) -> QFrame:
        """Карточка настроек автоматизации: буфер откатов FFmpeg, пороги алертов и Доктор системы."""
        card = self._build_card_frame()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        card_layout.setSpacing(12)

        hdr = QLabel("3.5 Автоматизация: Клипы-откаты, Алерты ПК и Доктор системы")
        hdr.setProperty("role", "h2")
        card_layout.addWidget(hdr)

        self.clips_buffer_cb = ToggleSwitch("Фоновый кольцевой буфер откатов экрана (FFmpeg Replay Clips, «сохрани клип»)")
        card_layout.addWidget(self.clips_buffer_cb)

        self.alerts_enabled_cb = ToggleSwitch("Проактивный монитор температуры и свободного места (алерты при перегреве)")
        card_layout.addWidget(self.alerts_enabled_cb)

        self.ui_sounds_cb = ToggleSwitch("Тактильные звуки интерфейса (тихие отклики при переключениях)")
        self.ui_sounds_cb.setObjectName("UiSoundsToggle")
        self.ui_sounds_cb.setChecked(True)
        card_layout.addWidget(self.ui_sounds_cb)

        self.resume_after_unlock_cb = ToggleSwitch("Возобновлять NoiraMusic после разблокировки Windows (Win+L)")
        self.resume_after_unlock_cb.setObjectName("ResumeAfterUnlockToggle")
        self.resume_after_unlock_cb.setChecked(False)
        card_layout.addWidget(self.resume_after_unlock_cb)

        thr_row = QHBoxLayout()
        thr_row.setSpacing(12)

        cpu_lbl = QLabel("Порог CPU °C")
        cpu_lbl.setProperty("role", "caption")
        self.alert_cpu_spin = QSpinBox()
        self.alert_cpu_spin.setRange(60, 105)
        self.alert_cpu_spin.setValue(85)
        self.alert_cpu_spin.setFixedHeight(32)
        thr_row.addWidget(cpu_lbl)
        thr_row.addWidget(self.alert_cpu_spin)

        gpu_lbl = QLabel("Порог GPU °C")
        gpu_lbl.setProperty("role", "caption")
        self.alert_gpu_spin = QSpinBox()
        self.alert_gpu_spin.setRange(60, 105)
        self.alert_gpu_spin.setValue(85)
        self.alert_gpu_spin.setFixedHeight(32)
        thr_row.addWidget(gpu_lbl)
        thr_row.addWidget(self.alert_gpu_spin)

        disk_lbl = QLabel("Мин. диск C: (ГБ)")
        disk_lbl.setProperty("role", "caption")
        self.alert_disk_spin = QSpinBox()
        self.alert_disk_spin.setRange(2, 100)
        self.alert_disk_spin.setValue(10)
        self.alert_disk_spin.setFixedHeight(32)
        thr_row.addWidget(disk_lbl)
        thr_row.addWidget(self.alert_disk_spin)
        thr_row.addStretch()
        card_layout.addLayout(thr_row)

        diag_row = QHBoxLayout()
        diag_row.setSpacing(8)
        self.doctor_run_btn = QPushButton(" Доктор системы")
        self.doctor_run_btn.setProperty("variant", "secondary")
        self.doctor_run_btn.setFixedHeight(32)
        self.doctor_run_btn.setIcon(create_svg_icon(SVG_ACTIVITY, "#10B981", "#FFFFFF", 13))
        self.doctor_run_btn.setIconSize(QSize(13, 13))
        self.doctor_run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.doctor_run_btn.clicked.connect(self._run_system_doctor_ui)
        diag_row.addWidget(self.doctor_run_btn)

        self.github_update_btn = QPushButton(" Проверить обновления GitHub")
        self.github_update_btn.setProperty("variant", "secondary")
        self.github_update_btn.setFixedHeight(32)
        self.github_update_btn.setIcon(create_svg_icon(SVG_REFRESH, "#A1A1AA", "#F4F4F5", 13))
        self.github_update_btn.setIconSize(QSize(13, 13))
        self.github_update_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.github_update_btn.clicked.connect(self._check_github_updates_ui)
        diag_row.addWidget(self.github_update_btn)

        self.v21_doctor_status_lbl = QLabel("Готов к проверке")
        self.v21_doctor_status_lbl.setProperty("role", "caption")
        self.v21_doctor_status_lbl.setWordWrap(True)
        diag_row.addWidget(self.v21_doctor_status_lbl, 1)
        card_layout.addLayout(diag_row)

        return card

    def _run_system_doctor_ui(self):
        rep = run_system_health_audit(settings_mgr=self.settings_mgr)
        passed = int(rep.get("passed", 0))
        total = int(rep.get("total", 0))
        summary = f"Пройдено проверок: {passed}/{total}"
        details = "\n".join(
            f"{'[OK]' if c.get('ok') else '[WARN]'} {c.get('name')}: {c.get('detail')}"
            for c in rep.get("checks", [])
        )
        self.v21_doctor_status_lbl.setText(summary)
        emit_event("noira", "INFO", "SystemDoctor", summary, details)
        self.toast_requested.emit("Доктор системы", summary, SVG_CHECK if passed == total else SVG_INFO)

    def _check_github_updates_ui(self):
        import threading
        self.v21_doctor_status_lbl.setText("Запрос GitHub Releases...")

        def _bg():
            res = check_github_latest_release()
            if res.get("ok"):
                if res.get("update_available"):
                    msg = f"Доступно обновление {res.get('latest_version')} (текущая {res.get('current_version')})"
                else:
                    msg = f"Версия актуальна: {res.get('current_version')} (GitHub: {res.get('latest_version')})"
            else:
                msg = f"GitHub недоступен: {res.get('error', 'ошибка сети')}"
            QTimer.singleShot(0, lambda: self.v21_doctor_status_lbl.setText(msg))
            QTimer.singleShot(0, lambda: self.toast_requested.emit("Обновления GitHub", msg, SVG_INFO))

        threading.Thread(target=_bg, daemon=True, name="GitHubUpdateCheck").start()

    # =========================================================================
    # Карточка 3.7: Локальная LLM «Limai» и выбор ИИ-движка (v3.0)
    # =========================================================================
    def _build_limai_card(self) -> QFrame:
        card = self._build_card_frame()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        card_layout.setSpacing(12)

        hdr = QHBoxLayout()
        t_box = QVBoxLayout()
        t_box.setSpacing(2)
        title = QLabel("3.7. ИИ-движок: Локальная LLM «Limai» или Google Gemini")
        title.setProperty("role", "h2")
        sub = QLabel(
            "Локальные быстрые команды выполняются мгновенно (0% нагрузки). "
            "Limai включается для сложных формулировок и свободного общения с автобалансировкой CPU / GPU."
        )
        sub.setProperty("role", "caption")
        sub.setWordWrap(True)
        t_box.addWidget(title)
        t_box.addWidget(sub)
        hdr.addLayout(t_box, 1)
        card_layout.addLayout(hdr)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        e_lbl = QLabel("Движок")
        e_lbl.setProperty("role", "caption")
        self.ai_engine_combo = QComboBox()
        self.ai_engine_combo.setFixedHeight(34)
        self.ai_engine_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.ai_engine_combo.setMinimumContentsLength(12)
        self.ai_engine_combo.addItem("Limai (Локальная Qwen2.5 1–3B)", "limai")
        self.ai_engine_combo.addItem("Google Gemini API (Облако)", "gemini")
        self.ai_engine_combo.addItem("Google AI Pro (Gemini Web + Nano Banana)", "gemini_web")
        row1.addWidget(e_lbl)
        row1.addWidget(self.ai_engine_combo, 1)

        m_lbl = QLabel("Модель")
        m_lbl.setProperty("role", "caption")
        self.limai_model_combo = QComboBox()
        self.limai_model_combo.setFixedHeight(34)
        self.limai_model_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.limai_model_combo.setMinimumContentsLength(12)
        for mk, meta in LIMAI_MODELS_CATALOG.items():
            self.limai_model_combo.addItem(f"{meta['name']} (~{meta['size_gb']} ГБ)", mk)
        row1.addWidget(m_lbl)
        row1.addWidget(self.limai_model_combo, 1)

        d_lbl = QLabel("Режим")
        d_lbl.setProperty("role", "caption")
        self.limai_device_combo = QComboBox()
        self.limai_device_combo.setFixedHeight(34)
        self.limai_device_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.limai_device_combo.setMinimumContentsLength(10)
        self.limai_device_combo.addItem("Автобаланс (CPU <-> GPU)", "auto")
        self.limai_device_combo.addItem("Всегда GPU (CUDA)", "gpu")
        self.limai_device_combo.addItem("Всегда CPU", "cpu")
        row1.addWidget(d_lbl)
        row1.addWidget(self.limai_device_combo)
        card_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.limai_status_lbl = QLabel("Проверка локальной модели Limai...")
        self.limai_status_lbl.setProperty("role", "caption")
        self.limai_status_lbl.setWordWrap(True)
        row2.addWidget(self.limai_status_lbl, 1)

        self.limai_dl_btn = QPushButton(" Установить Limai (модель + движок)")
        self.limai_dl_btn.setProperty("variant", "secondary")
        self.limai_dl_btn.setFixedHeight(32)
        self.limai_dl_btn.setIcon(create_svg_icon(SVG_DOWNLOAD, "#A1A1AA", "#FFFFFF", 13))
        self.limai_dl_btn.setIconSize(QSize(13, 13))
        self.limai_dl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.limai_dl_btn.clicked.connect(self._start_limai_download)
        row2.addWidget(self.limai_dl_btn)

        self.limai_logs_btn = QPushButton(" Консоль логов LLM")
        self.limai_logs_btn.setProperty("variant", "secondary")
        self.limai_logs_btn.setFixedHeight(32)
        self.limai_logs_btn.setIcon(create_svg_icon(SVG_TERMINAL, "#A1A1AA", "#FFFFFF", 13))
        self.limai_logs_btn.setIconSize(QSize(13, 13))
        self.limai_logs_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.limai_logs_btn.clicked.connect(lambda: self._switch_tab(2))
        row2.addWidget(self.limai_logs_btn)
        card_layout.addLayout(row2)

        self.limai_dl_bar = QProgressBar()
        self.limai_dl_bar.setFixedHeight(5)
        self.limai_dl_bar.setRange(0, 100)
        self.limai_dl_bar.setValue(0)
        self.limai_dl_bar.setVisible(False)
        self.limai_dl_bar.setTextVisible(False)
        card_layout.addWidget(self.limai_dl_bar)

        self._limai_dl_worker: Optional[LimaiDownloadWorker] = None
        return card

    def sync_ai_engine_selector(self, engine: str) -> None:
        if hasattr(self, "ai_engine_combo"):
            idx = self.ai_engine_combo.findData(engine)
            if idx >= 0:
                self.ai_engine_combo.blockSignals(True)
                self.ai_engine_combo.setCurrentIndex(idx)
                self.ai_engine_combo.blockSignals(False)

    def _refresh_limai_status_banner(self) -> None:
        if not hasattr(self, "limai_status_lbl"):
            return
        try:
            mk = str(self.limai_model_combo.currentData() or "qwen2.5-3b-q4_k_m")
            st = get_limai_status(preferred_key=mk)
            col = "#34D399" if st["ready"] else ("#FBBF24" if st["state"] in ("no_model", "no_runtime") else "#F87171")
            self.limai_status_lbl.setText(st["detail"])
            self.limai_status_lbl.setStyleSheet(f"color: {col}; font-size: 11px; font-weight: 600; background: transparent;")
        except Exception as exc:
            self.limai_status_lbl.setText(f"Ошибка проверки Limai: {exc}")

    def _start_limai_download(self) -> None:
        if self._limai_dl_worker is not None and self._limai_dl_worker.isRunning():
            return
        mk = str(self.limai_model_combo.currentData() or "qwen2.5-3b-q4_k_m")
        self.limai_dl_btn.setEnabled(False)
        self.limai_dl_bar.setVisible(True)
        self.limai_dl_bar.setValue(2)
        self._limai_dl_worker = LimaiDownloadWorker(mk, parent=self)
        self._limai_dl_worker.progress_signal.connect(self._on_limai_dl_progress)
        self._limai_dl_worker.finished_signal.connect(self._on_limai_dl_finished)
        self._limai_dl_worker.start()

    def _on_limai_dl_progress(self, pct: int, txt: str) -> None:
        self.limai_dl_bar.setValue(max(0, min(100, pct)))
        self.limai_status_lbl.setText(txt)

    def _on_limai_dl_finished(self, ok: bool, msg: str) -> None:
        self.limai_dl_btn.setEnabled(True)
        self.limai_dl_bar.setVisible(False)
        self._refresh_limai_status_banner()
        if ok and hasattr(self, "ai_engine_combo") and self.ai_engine_combo.currentData() == "limai":
            self.ai_engine_changed.emit("limai")
        self.toast_requested.emit("Локальная LLM Limai", msg, SVG_CHECK if ok else SVG_INFO)

    def _update_voice_slider_labels(self):
        self.wake_threshold_val_lbl.setText(f"{self.wake_threshold_slider.value() / 100.0:.2f}")
        self.vad_threshold_val_lbl.setText(f"{self.vad_threshold_slider.value() / 100.0:.2f}")
        self.vad_silence_val_lbl.setText(f"{self.vad_silence_slider.value() / 10.0:.1f} сек")
        if hasattr(self, "tts_speed_val_lbl"):
            self.tts_speed_val_lbl.setText(f"{self.tts_speed_slider.value() / 100.0:.2f}x")

    def _selected_wake_model(self) -> str:
        txt = self.wake_model_combo.currentText().strip()
        idx = self.wake_model_combo.currentIndex()
        if idx >= 0 and txt == self.wake_model_combo.itemText(idx):
            data = self.wake_model_combo.itemData(idx)
            if data:
                return str(data).strip()
        return txt or NOIRA_MODEL_ID

    def _refresh_voice_capabilities_banner(self, check_devices: bool = True):
        caps = get_voice_capabilities(check_devices=check_devices)
        selected_model = self._selected_wake_model()
        noira_mode = is_noira_wake_model(selected_model)
        tts_cfg = resolve_xtts_config(self.settings_mgr.get_tts_settings())
        xtts_ok, xtts_detail = global_xtts_client.is_configured(tts_cfg)
        tts_sel = str(self.tts_engine_combo.currentData() or tts_cfg.get("tts_engine", "xtts_v2")) if hasattr(self, "tts_engine_combo") else "xtts_v2"
        tts_on = bool(self.tts_enabled_cb.isChecked()) if hasattr(self, "tts_enabled_cb") else bool(tts_cfg.get("tts_enabled", True))
        if not tts_on:
            tts_label = "Озвучка: Выкл (только текст)"
        else:
            tts_label = f"XTTS-v2: {'OK' if xtts_ok else 'не настроен'}" if tts_sel == "xtts_v2" else f"TTS: {tts_sel}"
        parts = [
            f"Микрофоны: {caps['microphone_count']}",
            f"Silero VAD: {'OK' if caps['silero_vad'] else 'не найден'}",
            "Режим «Ноира»: OK (VAD + STT)"
            if noira_mode
            else f"openWakeWord: {'OK' if caps['openwakeword'] else 'нет (ручная кнопка микрофона)'}",
            tts_label,
        ]
        summary = " | ".join(parts)
        if not caps["sounddevice"] or caps["microphone_count"] == 0:
            self.voice_caps_lbl.setText(
                f"{summary} — активный микрофон не обнаружен или аудиодрайвер недоступен."
            )
            self.voice_caps_lbl.setStyleSheet(
                "color: #F59E0B; font-size: 11px; background-color: rgba(245, 158, 11, 0.10); "
                "border: 1px solid rgba(245, 158, 11, 0.25); border-radius: 8px; padding: 8px 10px;"
            )
        elif noira_mode and caps["silero_vad"]:
            self.voice_caps_lbl.setText(
                f"● Готово: скажите «Ноира, запусти Spotify» или «Ноира, закрой все окна» · {summary}"
            )
            self.voice_caps_lbl.setStyleSheet(
                "color: #E4E4E7; font-size: 11px; background-color: #0B0B0E; "
                "border: 1px solid #18181D; border-radius: 8px; padding: 8px 10px;"
            )
        elif not caps["openwakeword"]:
            self.voice_caps_lbl.setText(
                f"{summary} · Для модели «{selected_model}» нужен openWakeWord, "
                "либо выберите «noira_ru» для голосовых команд «Ноира, ...» прямо сейчас."
            )
            self.voice_caps_lbl.setStyleSheet(
                "color: #A78BFA; font-size: 11px; background-color: #0B0B0E; "
                "border: 1px solid #18181D; border-radius: 8px; padding: 8px 10px;"
            )
        else:
            self.voice_caps_lbl.setText(f"● Готово к работе · {summary}")
            self.voice_caps_lbl.setStyleSheet(
                "color: #E4E4E7; font-size: 11px; background-color: #0B0B0E; "
                "border: 1px solid #18181D; border-radius: 8px; padding: 8px 10px;"
            )

    def _refresh_voice_devices(self, selected_index: Optional[int] = ...):
        if selected_index is ...:
            selected_index = self.voice_mic_combo.currentData()

        self.voice_mic_combo.blockSignals(True)
        self.voice_mic_combo.clear()
        self.voice_mic_combo.addItem("По умолчанию (Системный микрофон)", None)

        devices = list_input_devices()
        found_selected = selected_index is None
        for dev in devices:
            idx = int(dev["index"])
            suffix = " [по умолчанию]" if dev.get("is_default") else ""
            self.voice_mic_combo.addItem(f"[{idx}] {dev['name']}{suffix}", idx)
            if selected_index is not None and idx == int(selected_index):
                found_selected = True

        if selected_index is not None and not found_selected:
            self.voice_mic_combo.addItem(f"[{selected_index}] (Устройство не подключено)", int(selected_index))

        target_pos = self.voice_mic_combo.findData(None if selected_index is None else int(selected_index))
        if target_pos >= 0:
            self.voice_mic_combo.setCurrentIndex(target_pos)
        self.voice_mic_combo.blockSignals(False)
        self._refresh_voice_capabilities_banner()

    def _browse_wake_model(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите файл модели Wake Word",
            "",
            "Wake Word Models (*.onnx *.tflite);;All Files (*.*)",
        )
        if file_path:
            self.wake_model_combo.setCurrentText(file_path)

    # =========================================================================
    # Логика загрузки и обновления значений
    # =========================================================================
    def _load_values(self, skip_device_scan: bool = False):
        """Загружает текущие параметры из config_manager и SettingsManager."""
        cfg = self.config_mgr.config

        # 1. Локация и клиент Telegram
        loc_data = cfg.get("location", {})
        city = loc_data.get("city", "Москва") if isinstance(loc_data, dict) else "Москва"
        self.city_input.setText(city)
        self._update_city_badge(city)

        tg_client = self.settings_mgr.get_telegram_client(reload_from_disk=True)
        tg_idx = self.tg_client_combo.findData(tg_client)
        if tg_idx >= 0:
            self.tg_client_combo.setCurrentIndex(tg_idx)

        # 2. Лимит памяти
        ram_mb = int(cfg.get("ram_limit_mb", 2048))
        self.ram_slider.setValue(ram_mb)
        self._update_live_ram()

        # 3. Голосовой режим (Hands-Free)
        voice_cfg = self.settings_mgr.get_voice_settings(reload_from_disk=True)
        self.voice_enabled_cb.setChecked(bool(voice_cfg.get("voice_handsfree_enabled", False)))

        wake_model = str(voice_cfg.get("wake_word_model") or NOIRA_MODEL_ID)
        model_idx = self.wake_model_combo.findData(wake_model)
        if model_idx < 0:
            model_idx = self.wake_model_combo.findText(wake_model)
        if model_idx >= 0:
            self.wake_model_combo.setCurrentIndex(model_idx)
        else:
            self.wake_model_combo.setCurrentText(wake_model)

        self.wake_threshold_slider.setValue(
            max(10, min(95, int(round(float(voice_cfg.get("wake_word_threshold", 0.5)) * 100))))
        )
        self.vad_threshold_slider.setValue(
            max(10, min(95, int(round(float(voice_cfg.get("vad_threshold", 0.5)) * 100))))
        )
        self.vad_silence_slider.setValue(
            max(5, min(30, int(round(float(voice_cfg.get("vad_silence_timeout", 1.2)) * 10))))
        )

        # 3.5 Настройки озвучки (Coqui XTTS-v2)
        tts_cfg = self.settings_mgr.get_tts_settings()
        self.tts_enabled_cb.blockSignals(True)
        self.tts_enabled_cb.setChecked(bool(tts_cfg.get("tts_enabled", True)))
        self.tts_enabled_cb.blockSignals(False)
        eng_idx = self.tts_engine_combo.findData(str(tts_cfg.get("tts_engine") or "xtts_v2"))
        if eng_idx >= 0:
            self.tts_engine_combo.blockSignals(True)
            self.tts_engine_combo.setCurrentIndex(eng_idx)
            self.tts_engine_combo.blockSignals(False)

        dev_idx = self.tts_device_combo.findData(str(tts_cfg.get("tts_device") or "auto"))
        if dev_idx >= 0:
            self.tts_device_combo.setCurrentIndex(dev_idx)

        spk_val = str(tts_cfg.get("tts_speaker") or "Nova Hogarth")
        spk_idx = self.tts_speaker_combo.findText(spk_val)
        if spk_idx >= 0:
            self.tts_speaker_combo.setCurrentIndex(spk_idx)
        else:
            self.tts_speaker_combo.setCurrentText(spk_val)

        self.tts_speed_slider.setValue(
            max(50, min(200, int(round(float(tts_cfg.get("tts_speed", 1.0)) * 100))))
        )
        self._populate_custom_voice_wavs(str(tts_cfg.get("tts_custom_wav_path") or ""))

        stt_cfg = self.settings_mgr.get_stt_settings()
        stt_eng_idx = self.stt_engine_combo.findData(str(stt_cfg.get("stt_engine") or "auto"))
        self.stt_engine_combo.setCurrentIndex(stt_eng_idx if stt_eng_idx >= 0 else 0)
        stt_w_idx = self.stt_whisper_combo.findData(str(stt_cfg.get("stt_whisper_model") or "base"))
        self.stt_whisper_combo.setCurrentIndex(stt_w_idx if stt_w_idx >= 0 else 1)

        v21_cfg = self.settings_mgr.get_v21_automation_settings()
        self.clips_buffer_cb.setChecked(bool(v21_cfg.get("clips_buffer_enabled", False)))
        self.alerts_enabled_cb.setChecked(bool(v21_cfg.get("alerts_enabled", True)))
        if hasattr(self, "ui_sounds_cb"):
            self.ui_sounds_cb.setChecked(bool(self.settings_mgr.settings.get("ui_sounds_enabled", True)) if isinstance(getattr(self.settings_mgr, "settings", None), dict) else True)
        if hasattr(self, "resume_after_unlock_cb"):
            self.resume_after_unlock_cb.setChecked(bool(self.settings_mgr.settings.get("resume_music_after_unlock", False)) if isinstance(getattr(self.settings_mgr, "settings", None), dict) else False)
        self.alert_cpu_spin.setValue(int(v21_cfg.get("alert_cpu_temp_c", 85)))
        self.alert_gpu_spin.setValue(int(v21_cfg.get("alert_gpu_temp_c", 85)))
        self.alert_disk_spin.setValue(int(v21_cfg.get("alert_disk_free_gb", 10)))

        ai_cfg = self.settings_mgr.get_ai_settings()
        if hasattr(self, "ai_engine_combo"):
            ai_idx = self.ai_engine_combo.findData(str(ai_cfg.get("ai_engine") or "gemini"))
            self.ai_engine_combo.setCurrentIndex(ai_idx if ai_idx >= 0 else 1)
            mk_idx = self.limai_model_combo.findData(str(ai_cfg.get("limai_model_key") or "qwen2.5-3b-q4_k_m"))
            self.limai_model_combo.setCurrentIndex(mk_idx if mk_idx >= 0 else 0)
            ld_idx = self.limai_device_combo.findData(str(ai_cfg.get("limai_device_mode") or "auto"))
            self.limai_device_combo.setCurrentIndex(ld_idx if ld_idx >= 0 else 0)
            if skip_device_scan:
                QTimer.singleShot(1400, self._refresh_limai_status_banner)
            else:
                self._refresh_limai_status_banner()

        self._update_voice_slider_labels()
        saved_mic_idx = voice_cfg.get("input_device_index")
        if skip_device_scan:
            self.voice_mic_combo.blockSignals(True)
            self.voice_mic_combo.clear()
            self.voice_mic_combo.addItem("По умолчанию (Системный микрофон)", None)
            if saved_mic_idx is not None:
                self.voice_mic_combo.addItem(f"[{saved_mic_idx}] Сохранённый микрофон", int(saved_mic_idx))
                pos = self.voice_mic_combo.findData(int(saved_mic_idx))
                if pos >= 0:
                    self.voice_mic_combo.setCurrentIndex(pos)
            self.voice_mic_combo.blockSignals(False)
            self._refresh_voice_capabilities_banner(check_devices=False)
            QTimer.singleShot(1600, lambda idx=saved_mic_idx: self._refresh_voice_devices(selected_index=idx))
        else:
            self._refresh_voice_devices(selected_index=saved_mic_idx)

    def refresh_view(self):
        """Вызывается при переключении на раздел «Настройки»."""
        self._load_values()
        self._update_live_ram()
        if hasattr(self, "live_console"):
            self.live_console.refresh_now()
        if hasattr(self, "llm_logs_console"):
            self.llm_logs_console.refresh_logs()

    def _ensure_faq_built(self) -> None:
        if getattr(self, "_faq_built", False):
            return
        self._faq_built = True
        self.card_faq = self._build_faq_card()
        self._faq_host_lay.addWidget(self.card_faq)
        self._faq_host_lay.addStretch(1)

    def _switch_tab(self, idx: int):
        """Переключает вкладки настроек («Параметры» / «Live-консоль» / «Логи LLM» / «FAQ»)."""
        if idx == 3:
            self._ensure_faq_built()
        if self.isVisible() and self.tab_stack.isVisible():
            self.tab_stack.setCurrentIndexAnimated(idx)
        else:
            self.tab_stack.setCurrentIndex(idx)
        btns = [self.tab_params_btn, self.tab_console_btn]
        if hasattr(self, "tab_llm_logs_btn"):
            btns.append(self.tab_llm_logs_btn)
        if hasattr(self, "tab_faq_btn"):
            btns.append(self.tab_faq_btn)
        for i, b in enumerate(btns):
            active = (i == idx)
            b.blockSignals(True)
            b.setChecked(active)
            b.setProperty("active", "true" if active else "false")
            b.blockSignals(False)
            b.style().unpolish(b)
            b.style().polish(b)
        if idx == 1 and hasattr(self, "live_console"):
            self.live_console.refresh_now()
        if idx == 2 and hasattr(self, "llm_logs_console"):
            self.llm_logs_console.refresh_logs()

    def switch_to_console(self):
        """Публичный метод для быстрого перехода на Live-консоль."""
        self._switch_tab(1)

    def _on_console_error_count_changed(self, count: int):
        if count > 0:
            self.tab_console_btn.setText(f" Live-консоль · {count} ошибок")
        else:
            self.tab_console_btn.setText(" Live-консоль · LIVE")

    def _update_city_badge(self, city: str):
        self.loc_status_lbl.setText(f"Текущий город: {city or 'Москва'} · Прогноз погоды синхронизирован")

    def _on_city_text_changed(self, text: str):
        self._update_city_badge(text)

    def _start_auto_geolocation(self):
        """Запускает фоновое определение местоположения по IP."""
        if self.geo_thread and self.geo_thread.isRunning():
            return
        self.auto_loc_btn.setEnabled(False)
        self.auto_loc_btn.setText(" Определение...")

        self.geo_thread = GeoLocationThread(self)
        self.geo_thread.finished_geo.connect(self._on_geo_detected)
        self.geo_thread.start()

    def _on_geo_detected(self, ok: bool, city: str, region: str, country: str):
        self.auto_loc_btn.setEnabled(True)
        self.auto_loc_btn.setText(" Определить автоматически")

        if ok and city:
            self.city_input.setText(city)
            self._update_city_badge(city)
            self.toast_requested.emit(
                "Местоположение определено",
                f"Ваш город установлен: {city}",
                SVG_MAP_PIN
            )
        else:
            self.toast_requested.emit(
                "Геолокация",
                "Не удалось определить автоматически. Введите город вручную.",
                SVG_INFO
            )

    def _on_slider_changed(self, value: int):
        self._update_live_ram()

    def _update_live_ram(self):
        """Обновляет индикаторы потребления оперативной памяти через psutil."""
        try:
            process = psutil.Process()
            rss_bytes = process.memory_info().rss
            used_mb = rss_bytes / (1024 * 1024)
            limit_mb = self.ram_slider.value()
            limit_gb = limit_mb / 1024.0

            pct = (used_mb / limit_mb) * 100 if limit_mb > 0 else 0
            pct = min(100.0, max(0.0, pct))

            self.live_ram_lbl.setText(
                f"Использовано: {used_mb:.1f} МБ / Лимит: {limit_mb} МБ ({limit_gb:.1f} ГБ)"
            )
            self.ram_pct_lbl.setText(f"{pct:.1f}% от лимита")
            self.ram_bar.setValue(int(pct))

            # Динамическая смена цвета индикатора при превышении лимита
            if pct > 90:
                self.ram_pct_lbl.setStyleSheet("color: #ef4444; font-size: 12px; font-weight: 700; background: transparent;")
            elif pct > 75:
                self.ram_pct_lbl.setStyleSheet("color: #f59e0b; font-size: 12px; font-weight: 700; background: transparent;")
            else:
                self.ram_pct_lbl.setStyleSheet("color: #c084fc; font-size: 12px; font-weight: 700; background: transparent;")

            # Если потребление превышает лимит — мягкая очистка памяти
            if used_mb > limit_mb:
                self._enforce_memory_limit()
        except Exception:
            pass

    def _enforce_memory_limit(self):
        """Ограничивает аппетиты фоновых процессов: вызывает gc.collect() и очищает working set."""
        import gc
        gc.collect()
        try:
            import ctypes
            ctypes.windll.psapi.EmptyWorkingSet(ctypes.c_size_t(-1))
        except Exception:
            pass

    # =========================================================================
    # Сохранение настроек в config.json
    # =========================================================================
    def save_settings(self):
        """Записывает текущие параметры в config.json и assistant_settings.json."""
        city = self.city_input.text().strip() or "Москва"
        ram_limit = self.ram_slider.value()

        # Формируем и сохраняем словарь настроек (тема dark, язык ru всегда по умолчанию)
        self.config_mgr.set_language("ru", auto_save=False)
        self.config_mgr.set_theme("dark", auto_save=False)
        self.config_mgr.set_location(city=city, auto_save=False)
        self.config_mgr.set_ram_limit_mb(ram_limit, auto_save=False)

        ok_cfg = self.config_mgr.save()
        tg_client_val = str(self.tg_client_combo.currentData() or "telegram")
        ok_tg_client = self.settings_mgr.update_telegram_client(tg_client_val)

        wake_model = self._selected_wake_model()
        wake_thr = round(self.wake_threshold_slider.value() / 100.0, 2)
        vad_thr = round(self.vad_threshold_slider.value() / 100.0, 2)
        vad_sil = round(self.vad_silence_slider.value() / 10.0, 2)
        mic_idx = self.voice_mic_combo.currentData()
        handsfree_on = bool(self.voice_enabled_cb.isChecked())

        ok_voice = self.settings_mgr.update_voice_settings(
            voice_handsfree_enabled=handsfree_on,
            wake_word_model=wake_model,
            wake_word_threshold=wake_thr,
            vad_threshold=vad_thr,
            vad_silence_timeout=vad_sil,
            input_device_index=mic_idx,
        )
        tts_on = bool(self.tts_enabled_cb.isChecked())
        custom_wav_path = str(self.tts_custom_wav_combo.currentData() or "").strip()
        ok_tts = self.settings_mgr.update_tts_settings(
            tts_enabled=tts_on,
            tts_engine=str(self.tts_engine_combo.currentData() or "xtts_v2"),
            tts_speaker=self.tts_speaker_combo.currentText().strip() or "Nova Hogarth",
            tts_speed=round(self.tts_speed_slider.value() / 100.0, 2),
            tts_device=str(self.tts_device_combo.currentData() or "auto"),
            tts_custom_wav_path=custom_wav_path,
        )
        ok_stt = self.settings_mgr.update_stt_settings(
            stt_engine=str(self.stt_engine_combo.currentData() or "auto"),
            stt_whisper_model=str(self.stt_whisper_combo.currentData() or "base"),
        )
        ok_v21 = self.settings_mgr.update_v21_automation_settings(
            clips_buffer_enabled=bool(self.clips_buffer_cb.isChecked()),
            alerts_enabled=bool(self.alerts_enabled_cb.isChecked()),
            alert_cpu_temp_c=int(self.alert_cpu_spin.value()),
            alert_gpu_temp_c=int(self.alert_gpu_spin.value()),
            alert_disk_free_gb=int(self.alert_disk_spin.value()),
        )
        try:
            if hasattr(self, "ui_sounds_cb") and hasattr(self.settings_mgr, "settings") and isinstance(self.settings_mgr.settings, dict):
                self.settings_mgr.settings["ui_sounds_enabled"] = bool(self.ui_sounds_cb.isChecked())
                if hasattr(self.settings_mgr, "save"):
                    self.settings_mgr.save()
            if hasattr(self, "resume_after_unlock_cb") and hasattr(self.settings_mgr, "settings") and isinstance(self.settings_mgr.settings, dict):
                self.settings_mgr.settings["resume_music_after_unlock"] = bool(self.resume_after_unlock_cb.isChecked())
                if hasattr(self.settings_mgr, "save"):
                    self.settings_mgr.save()
        except Exception:
            pass
        ok_ai = True
        if hasattr(self, "ai_engine_combo"):
            ai_eng = str(self.ai_engine_combo.currentData() or "gemini")
            ok_ai = self.settings_mgr.update_ai_settings(
                ai_engine=ai_eng,
                limai_model_key=str(self.limai_model_combo.currentData() or "qwen2.5-3b-q4_k_m"),
                limai_device_mode=str(self.limai_device_combo.currentData() or "auto"),
            )
            self.ai_engine_changed.emit(ai_eng)

        if ok_cfg and ok_tg_client and ok_voice and ok_tts and ok_stt and ok_v21 and ok_ai:
            voice_payload = self.settings_mgr.get_voice_settings()
            tts_payload = self.settings_mgr.get_tts_settings()
            v21_payload = self.settings_mgr.get_v21_automation_settings()
            self.voice_settings_changed.emit(voice_payload)
            self.tts_settings_changed.emit(tts_payload)
            self.v21_automation_changed.emit(v21_payload)
            emit_event(
                "noira",
                "SUCCESS",
                "Settings",
                "Настройки системы сохранены",
                f"Город: {city}, ОЗУ: {ram_limit} МБ, Hands-Free: {'вкл' if handsfree_on else 'выкл'}",
            )
            self.toast_requested.emit(
                "Настройки сохранены",
                "Параметры системы и голосового режима успешно записаны",
                SVG_CHECK
            )
        else:
            emit_event("noira", "ERROR", "Settings", "Не удалось записать один из файлов настроек")
            self.toast_requested.emit(
                "Ошибка сохранения",
                "Не удалось записать config.json или assistant_settings.json",
                SVG_CROSS
            )

    def _reset_defaults(self):
        """Сбрасывает настройки к рекомендованным дефолтным значениям."""
        self.city_input.setText("Москва")
        self.tg_client_combo.setCurrentIndex(0)
        self.ram_slider.setValue(2048)
        self.voice_enabled_cb.setChecked(False)
        default_idx = self.wake_model_combo.findData(NOIRA_MODEL_ID)
        if default_idx >= 0:
            self.wake_model_combo.setCurrentIndex(default_idx)
        else:
            self.wake_model_combo.setCurrentText(NOIRA_MODEL_ID)
        self.wake_threshold_slider.setValue(50)
        self.vad_threshold_slider.setValue(50)
        self.vad_silence_slider.setValue(12)
        self.tts_enabled_cb.setChecked(True)
        self.tts_engine_combo.setCurrentIndex(0)
        self.tts_device_combo.setCurrentIndex(0)
        self.tts_speaker_combo.setCurrentText("Nova Hogarth")
        self.tts_speed_slider.setValue(100)
        self._populate_custom_voice_wavs("")
        self.stt_engine_combo.setCurrentIndex(0)
        self.stt_whisper_combo.setCurrentIndex(1)
        self.clips_buffer_cb.setChecked(False)
        self.alerts_enabled_cb.setChecked(True)
        self.alert_cpu_spin.setValue(85)
        self.alert_gpu_spin.setValue(85)
        self.alert_disk_spin.setValue(10)
        if hasattr(self, "ai_engine_combo"):
            self.ai_engine_combo.setCurrentIndex(1)
            self.limai_model_combo.setCurrentIndex(0)
            self.limai_device_combo.setCurrentIndex(0)
        self._refresh_voice_devices(selected_index=None)
        self._update_voice_slider_labels()
        self.save_settings()

    # =========================================================================
    # Раздел FAQ и База знаний
    # =========================================================================
    def _build_hotkeys_card(self) -> QFrame:
        """Создает справочную карточку с глобальными и локальными горячими клавишами."""
        card = self._build_card_frame()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        card_layout.setSpacing(10)

        header = QHBoxLayout()
        t_box = QVBoxLayout()
        t_box.setSpacing(2)
        title_lbl = QLabel("Горячие клавиши (Hotkeys)")
        title_lbl.setProperty("role", "h2")
        sub_lbl = QLabel("Глобальные комбинации Windows (поверх игр и окон) и управление вводом")
        sub_lbl.setProperty("role", "caption")
        t_box.addWidget(title_lbl)
        t_box.addWidget(sub_lbl)
        header.addLayout(t_box)
        header.addStretch()
        card_layout.addLayout(header)

        hotkeys_list = [
            ("Ctrl + Alt + Space", "Глобально (Windows)", "Развернуть окно NoiraLimai поверх всех окон и включить голосовой ввод (микрофон)"),
            ("Ctrl + Alt + H", "Глобально (Windows)", "Показать или скрыть компактный HUD-виджет (оверлей) поверх любых окон и игр"),
            ("Right Alt", "Глобально при HUD", "Плавно выдвинуть или спрятать из HUD мини-диспетчер ПК (CPU/RAM/GPU и топ процессов)"),
            ("Enter", "Чат и HUD", "Быстрая отправка текстового сообщения или команды ассистенту"),
            ("Shift + Enter", "Основной чат", "Перенос строки в многострочном поле ввода (также работает Ctrl + Enter)"),
        ]

        for keys, scope, desc in hotkeys_list:
            row_frame = QFrame()
            row_frame.setStyleSheet(
                "QFrame { background-color: #08080A; border: 1px solid #18181D; border-radius: 8px; }"
            )
            row_lay = QHBoxLayout(row_frame)
            row_lay.setContentsMargins(12, 8, 12, 8)
            row_lay.setSpacing(10)

            key_badge = QLabel(keys)
            key_badge.setFixedWidth(145)
            key_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            key_badge.setStyleSheet(
                "background-color: rgba(139, 92, 246, 0.14); border: 1px solid rgba(139, 92, 246, 0.32); "
                "border-radius: 6px; padding: 4px 8px; color: #C4B5FD; font-family: 'JetBrains Mono', monospace; "
                "font-size: 11px; font-weight: 600;"
            )
            row_lay.addWidget(key_badge)

            scope_badge = QLabel(scope)
            scope_badge.setFixedWidth(130)
            scope_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            scope_badge.setStyleSheet(
                "background-color: #121217; border: 1px solid #1E1E24; "
                "border-radius: 6px; padding: 3px 6px; color: #A1A1AA; font-size: 10px; font-weight: 500;"
            )
            row_lay.addWidget(scope_badge)

            desc_lbl = QLabel(desc)
            desc_lbl.setWordWrap(True)
            desc_lbl.setStyleSheet("color: #A1A1AA; font-size: 12px; background: transparent; border: none;")
            row_lay.addWidget(desc_lbl, 1)

            card_layout.addWidget(row_frame)

        return card

    def _build_faq_card(self) -> QFrame:
        """Создает карточку базы знаний и интерактивного FAQ."""
        card = self._build_card_frame()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        card_layout.setSpacing(12)

        header = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(render_svg_pixmap(SVG_HELP, "#8B5CF6", 20))
        icon.setStyleSheet("background: transparent; border: none;")
        header.addWidget(icon)

        t_box = QVBoxLayout()
        t_box.setSpacing(2)
        title_lbl = QLabel("4. База знаний и FAQ")
        title_lbl.setProperty("role", "h2")
        sub_lbl = QLabel("Интерактивный справочник: Limai LLM, голос, клипы, YouTube, NoiraMusic и утилиты")
        sub_lbl.setProperty("role", "caption")
        t_box.addWidget(title_lbl)
        t_box.addWidget(sub_lbl)
        header.addLayout(t_box)
        header.addStretch()

        expand_all_btn = QPushButton(" Развернуть все")
        expand_all_btn.setProperty("variant", "secondary")
        expand_all_btn.setIcon(create_svg_icon(SVG_CHEVRON_DOWN, "#A1A1AA", "#F4F4F5", 12))
        expand_all_btn.setIconSize(QSize(12, 12))
        expand_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        expand_all_btn.setFixedHeight(28)
        expand_all_btn.clicked.connect(lambda: self._expand_all_faq(True))
        header.addWidget(expand_all_btn)

        collapse_all_btn = QPushButton(" Свернуть все")
        collapse_all_btn.setProperty("variant", "secondary")
        collapse_all_btn.setIcon(create_svg_icon(SVG_CHEVRON_UP, "#A1A1AA", "#F4F4F5", 12))
        collapse_all_btn.setIconSize(QSize(12, 12))
        collapse_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        collapse_all_btn.setFixedHeight(28)
        collapse_all_btn.clicked.connect(lambda: self._expand_all_faq(False))
        header.addWidget(collapse_all_btn)

        card_layout.addLayout(header)

        search_row = QHBoxLayout()
        search_row.setSpacing(10)

        self.faq_search_input = QLineEdit()
        self.faq_search_input.setFixedHeight(36)
        self.faq_search_input.addAction(
            create_svg_icon(SVG_SEARCH, "#71717A", "#71717A", 14),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.faq_search_input.setPlaceholderText("Поиск по вопросам, командам (!play, !screen, Telegram) и возможностям...")
        self.faq_search_input.textChanged.connect(self._filter_faq)
        search_row.addWidget(self.faq_search_input, 1)

        self.faq_counter_lbl = QLabel("Показано: 24 из 24")
        self.faq_counter_lbl.setProperty("role", "caption")
        search_row.addWidget(self.faq_counter_lbl)

        card_layout.addLayout(search_row)

        cat_row = QHBoxLayout()
        cat_row.setSpacing(6)

        categories = [
            ("all", "Все разделы (24)"),
            ("settings", "ИИ и Настройки (7)"),
            ("features", "Возможности (9)"),
            ("integrations", "Интеграции (6)"),
            ("security", "Безопасность (2)"),
        ]

        for cat_key, cat_label in categories:
            chip = QPushButton(cat_label)
            chip.setProperty("class", "filter-chip")
            chip.setProperty("active", "true" if cat_key == "all" else "false")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setFixedHeight(26)
            chip.clicked.connect(lambda checked=False, k=cat_key: self._on_faq_cat_clicked(k))
            self.faq_chips[cat_key] = chip
            cat_row.addWidget(chip)

        cat_row.addStretch()
        card_layout.addLayout(cat_row)

        # 4. Список вопросов FAQ
        self.faq_container_layout = QVBoxLayout()
        self.faq_container_layout.setSpacing(8)

        faq_data = [
            # 1. ИИ-движок и Настройки (settings — 7)
            (
                "settings", "ИИ и Настройки", "139, 92, 246",
                "Три ИИ-движка: Gemini API, Gemini Web и локальная LLM «Limai»",
                "<b>Гибкий выбор нейросети под любую задачу:</b><br>"
                "• <b>Переключатель в шапке:</b> В верхней панели можно в 1 клик переключаться между тремя ИИ-движками: облачным <code>Gemini API</code>, браузерным <code>Gemini Web (Google AI Pro)</code> и локальной моделью <code>Limai (Qwen2.5-3B / 1.5B)</code>.<br>"
                "• <b>Маршрутизация команд:</b> Сначала NoiraLimai проверяет быстрые локальные команды и пользовательские макросы (0 мс, 0% нагрузки на нейросеть). Только если точная команда не найдена, запрос уходит в активный ИИ-движок.<br>"
                "• <b>Генерация речи:</b> Ответы любого из трёх движков сразу передаются в голосовой синтез Ноиры (<code>XTTS-v2</code> / <code>Edge-TTS</code>) в кратком разговорном стиле."
            ),
            (
                "settings", "ИИ и Настройки", "139, 92, 246",
                "Умная балансировка CPU / GPU для Limai и вкладка «Логи LLM»",
                "<b>Динамическое распределение нагрузки:</b><br>"
                "• Перед обработкой запроса Limai оценивает загрузку процессора (<code>psutil</code>) и видеокарты + свободной VRAM (<code>nvidia-smi / pynvml</code>).<br>"
                "• Если вы играете и <b>GPU занят (&ge;60%)</b>, модель автоматически переводится на <b>CPU</b>, чтобы не забирать FPS. Если CPU нагружен, а видеокарта простаивает (и свободно достаточно VRAM), слои выгружаются на <b>CUDA GPU</b>.<br>"
                "• <b>Консоль логов LLM:</b> В «Настройках» (вкладка <i>«Логи LLM»</i> или фильтр в Live-консоли) отображаются все промпты, выбранное устройство (<code>CPU</code> / <code>GPU</code>), задержка в мс, скорость (ток/сек), распознанное намерение и ошибки."
            ),
            (
                "settings", "ИИ и Настройки", "139, 92, 246",
                "Работа с файлами ПК через Limai (поиск, чтение, создание заметок)",
                "<b>Файловые инструменты помощника:</b><br>"
                "• Limai умеет искать файлы на Рабочем столе, в Документах и Загрузках, читать текстовые файлы и создавать/дополнять заметки на Рабочем столе.<br>"
                "• Например: <i>«Найди мой файл отчёта»</i>, <i>«Прочитай todo_list.txt и перескажи кратко»</i> или <i>«Создай на рабочем столе файл идеи.txt со списком фильмов»</i>."
            ),
            (
                "settings", "ИИ и Настройки", "139, 92, 246",
                "Голосовой режим Hands-Free: Silero VAD, Faster-Whisper и клонирование голоса XTTS-v2",
                "<b>Полностью автономный голос Ноиры:</b><br>"
                "• <b>Активация по слову:</b> Скажите <i>«Ноира ...»</i> (локальный wake-word openWakeWord + речевой детектор Silero VAD автоматически отделяет речь от фонового шума).<br>"
                "• <b>Офлайн-распознавание (STT):</b> Использует <code>Faster-Whisper</code> (tiny/base/small) локально на вашем ПК.<br>"
                "• <b>Озвучка и свой голос (TTS):</b> Поддерживает <code>Coqui XTTS-v2</code> (с ускорением GPU и клонированием любого .wav образца из папки voices), быстрый <code>Edge-TTS</code> и системный SAPI. Озвучку можно мгновенно отключать кнопкой в шапке."
            ),
            (
                "settings", "ИИ и Настройки", "139, 92, 246",
                "Лимит ОЗУ и нулевое влияние на FPS в играх",
                "<b>Контроль памяти и игровой приоритет:</b><br>"
                "• Слайдер лимита ОЗУ (512–8192 МБ) отслеживает потребление процесса и при превышении вызывает сборщик мусора + <code>EmptyWorkingSet</code>.<br>"
                "• В простое NoiraLimai потребляет менее 0.1% CPU и автоматически уступает GPU/приоритет запущенным играм."
            ),
            (
                "settings", "ИИ и Настройки", "139, 92, 246",
                "Город (погода по IP), температурные алерты и «Доктор системы»",
                "<b>Диагностика и алерты:</b><br>"
                "• <b>Погода:</b> Кнопка <i>«Определить автоматически»</i> подставляет ваш город для Open-Meteo и ИИ-ассистента.<br>"
                "• <b>Температурные алерты:</b> Фоновый монитор предупредит, если температура CPU/GPU превысит заданный порог или на диске C: останется мало места.<br>"
                "• <b>Доктор системы:</b> В 1 клик проверяет FFmpeg, голосовой движок, локальную LLM Limai, Gemini API, Telegram и Discord, а также наличие свежих релизов на GitHub."
            ),
            (
                "settings", "ИИ и Настройки", "139, 92, 246",
                "Автозагрузка Windows и сброс настроек к заводским",
                "<b>Запуск и сброс:</b><br>"
                "• Лаунчер <code>NoiraLimai.exe</code> регистрируется в автозапуске Windows и запускает оболочку тихо без мигания консолей.<br>"
                "• Кнопка <b>«Сбросить настройки»</b> восстанавливает стандартные значения, а <b>«Сохранить изменения»</b> записывает их в <code>config.json</code> и <code>assistant_settings.json</code>."
            ),

            # 2. Возможности (features — 9)
            (
                "features", "Возможности", "16, 185, 129",
                "Загрузчик видео и музыки с YouTube (downloaded_youtube, MP4 / MP3)",
                "<b>Скачивание в 1 клик:</b><br>"
                "• Откройте <b>Утилиты &rarr; YouTube Загрузчик</b> (или просто напишите Ноире: <i>«скачай в mp3 https://youtube.com/...»</i>).<br>"
                "• Вставьте ссылку на видео, Shorts или плейлист, выберите формат <b>MP4</b> (видео + звук) или <b>MP3</b> (192 kbps) — файл сохранится в <code>downloaded_youtube/</code> в корне Ноиры.<br>"
                "• Скачанные MP3 можно одной кнопкой отправить прямо в NoiraMusic."
            ),
            (
                "features", "Возможности", "16, 185, 129",
                "NoiraMusic: Яндекс.Музыка («Моя волна»), плейлисты и голосовое управление",
                "<b>Музыкальный плеер NoiraMusic:</b><br>"
                "• Вкладка <b>«NoiraMusic»</b> слева объединяет «Мою волну» и коллекцию Яндекс.Музыки с локальными плейлистами, добавлением папок/файлов и импортом из <code>downloaded_youtube/</code>.<br>"
                "• Имеет независимый ползунок громкости плеера (сохраняется отдельно от громкости Windows), перемотку, режимы Shuffle и Repeat.<br>"
                "• <b>Голосовые команды:</b> <i>«Ноира, включи мой плеер»</i>, <i>«следующий трек»</i>, <i>«предыдущий трек»</i>, <i>«пауза плеера»</i>, <i>«громкость плеера 30»</i>."
            ),
            (
                "features", "Возможности", "16, 185, 129",
                "Центр утилит (50 проверенных инструментов для Windows)",
                "<b>Курированный каталог ПК-утилит:</b><br>"
                "• В разделе <b>«Утилиты»</b> собраны 50 проверенных утилит с загрузкой в один клик (Система, Очистка, Игры/GPU, Диагностика, Диски, Сеть, Файлы, Звук/Медиа и Безопасность).",
            ),
            (
                "features", "Возможности", "16, 185, 129",
                "Пакет программ для чистой Windows в 1 клик (13 базовых программ)",
                "<b>Быстрая настройка нового ПК:</b><br>"
                "• Вкладка <b>Утилиты &rarr; Софт Windows</b> автоматически проверяет наличие 13 популярных программ: <b>Chrome, AyuGram, Steam, Epic Games Launcher, Spotify, Яндекс Музыка, Discord, Happ, Logitech G HUB, ASUS GlideX, Ubisoft Connect, NVIDIA App, GitHub Desktop</b>.<br>"
                "• Недостающие программы автоматически отмечаются галочками — нажмите <b>«Установить выбранное»</b>, и NoiraLimai поставит их по очереди в фоне через WinGet / Microsoft Store."
            ),
            (
                "features", "Возможности", "16, 185, 129",
                "Откат клипов (Clips/): оптимизация 20 FPS и запись системного звука + Discord",
                "<b>ShadowPlay-подобный буфер клипов:</b><br>"
                "• Клипы сохраняются в корневую папку Ноиры <b><code>Clips/</code></b> (командой в чате/голосе <i>«сохрани клип за 30 секунд»</i> или в Discord <code>!clip</code>).<br>"
                "• <b>Низкая нагрузка на CPU:</b> 20 FPS, однопоточная фильтрация и аппаратное кодирование (NVENC / AMF / QSV / MediaFoundation <code>h264_mf</code>).<br>"
                "• <b>Чистый звук без пропаданий:</b> Нативный многоканальный захват WASAPI Loopback (включая SteelSeries Sonar 8ch 96kHz) + одновременное микширование голосового чата Discord (<code>eCommunications</code>)."
            ),
            (
                "features", "Возможности", "16, 185, 129",
                "Сценарии автоматизации и Command Canvas (Node-OS)",
                "<b>Макросы, триггеры и визуальные графы:</b><br>"
                "• В разделе <b>«Сценарии»</b> доступны готовые шаблоны, конструктор шагов и бесконечный холст <b>Command Canvas</b> (узлы триггеров, условий <code>Да / Иначе</code> и действий).<br>"
                "• Поддерживается запуск/закрытие программ с выбором из списка запущенных задач или через проводник, горячие клавиши, паузы, звук и переменные <code>{{...}}</code>."
            ),
            (
                "features", "Возможности", "16, 185, 129",
                "Умный клик по экрану (Smart Vision Click)",
                "<b>Зрение ИИ для интерфейса:</b><br>"
                "• Скажите <i>«Нажми на кнопку Играть»</i>, <i>«Двойной клик по Steam»</i> или <i>«Правый клик по файлу»</i>.<br>"
                "• Каскадный поиск цели: сначала быстрый UI Automation и Windows OCR (без расхода токенов), при необходимости — визуальный поиск по скриншоту через Gemini Vision с точным кликом (одинарным, двойным или правым)."
            ),
            (
                "features", "Возможности", "16, 185, 129",
                "Очистка RAM, Очистка диска и Список дел (To-Do)",
                "<b>Оптимизация и планировщик:</b><br>"
                "• <b>Очистка RAM:</b> Мгновенное сжатие рабочих наборов процессов через WinAPI <code>EmptyWorkingSet</code> без закрытия программ.<br>"
                "• <b>Очистка диска:</b> Безопасное удаление <code>%TEMP%</code>, кэшей и Корзины без риска для личных документов и игр.<br>"
                "• <b>Список дел:</b> Локальный планировщик задач и таймеров/будильников со звуковым оповещением."
            ),

            # 3. Интеграции и боты (integrations — 6)
            (
                "integrations", "Интеграции", "139, 92, 246",
                "Discord-бот: музыка, плейлисты Spotify / Яндекс Музыки (!pl, !pledit, !addtrack)",
                "<b>Автономный музыкальный бот:</b><br>"
                "• <code>!play [трек/ссылка]</code> — поиск YouTube / воспроизведение очереди, <code>!pause</code>, <code>!resume</code>, <code>!skip</code>, <code>!stop</code>, <code>!volume 0-100</code>.<br>"
                "• <b>Импорт плейлистов ссылкой:</b> Вставьте публичную ссылку Spotify или Яндекс Музыки в <code>!pl [ссылка]</code> — бот извлечёт треки (до 150 шт.), сохранит плейлист локально в <code>playlists.json</code> и сразу начнёт воспроизведение.<br>"
                "• <b>Редактирование треков:</b> <code>!pledit [плейлист] add [трек]</code>, <code>!pledit [плейлист] del [номер/название]</code>, а также быстрая команда <code>!addtrack [плейлист] | [трек]</code>."
            ),
            (
                "integrations", "Интеграции", "139, 92, 246",
                "Discord-бот: скриншоты (!screen), клипы (!clip), стрим (!livestream) и !chat",
                "<b>Удалённый контроль через Discord:</b><br>"
                "• <code>!screen</code> — мгновенный тихий скриншот экрана в канал; <code>!clip [сек]</code> — запись MP4-клипа.<br>"
                "• <code>!livestream</code> — запуск прямого MJPEG веб-стрима экрана (порт 8095) для просмотра в браузере по Wi-Fi или Radmin VPN.<br>"
                "• <code>!chat [вопрос]</code>, <code>!say [текст]</code> и <code>!status</code> — общение с ИИ, озвучка на колонках ПК и мониторинг железа."
            ),
            (
                "integrations", "Интеграции", "139, 92, 246",
                "Как подключить Discord-бота (токен и Message Content Intent)?",
                "<b>Настройка токена Discord:</b><br>"
                "1. В <code>discord.com/developers/applications</code> создайте приложение &rarr; вкладка <b>Bot</b>.<br>"
                "2. Обязательно включите переключатель <b>Message Content Intent</b> (иначе команды <code>!play</code>/<code>!pl</code> не будут читаться).<br>"
                "3. Скопируйте токен в меню «Интеграции» &rarr; Discord, пригласите бота с правами администратора на сервер и сохраните."
            ),
            (
                "integrations", "Интеграции", "139, 92, 246",
                "Telegram Userbot: управление ПК со смартфона + поддержка AyuGram",
                "<b>Удалённый контроль через Telegram (tgbotforpc):</b><br>"
                "• Работает от выделенного Telegram-аккаунта с защитой мастер-паролем и whitelist разрешённых ID.<br>"
                "• Принимает 30+ команд: скриншоты, статус железа, запуск программ (поддержка Telegram и AyuGram в настройках), громкость, блокировка и питание ПК, плюс пересылка диалога в окно Ноиры."
            ),
            (
                "integrations", "Интеграции", "139, 92, 246",
                "Почта Gmail (RFC822.PEEK) и создание пароля приложения",
                "<b>Фоновый почтовый монитор:</b><br>"
                "• Проверяет новые письма каждые 5–60 мин в режиме <code>RFC822.PEEK</code> — письма <b>НЕ отмечаются прочитанными</b>.<br>"
                "• Для подключения включите 2FA в Google-аккаунте, создайте 16-значный <b>App Password</b> в <code>myaccount.google.com/apppasswords</code> и вставьте в карточку Gmail."
            ),
            (
                "integrations", "Интеграции", "139, 92, 246",
                "Настройка Google Gemini API Key (aistudio.google.com)",
                "<b>Облачный ИИ-движок Gemini:</b><br>"
                "• Бесплатный ключ создаётся на <code>aistudio.google.com/apikey</code>. Вставьте его в меню «Интеграции» и нажмите «Проверить ключ».<br>"
                "• При активном переключателе «API» в шапке используется облачная модель, а при выборе «Limai» NoiraLimai работает полностью автономно оффлайн."
            ),

            # 4. Безопасность (security — 2)
            (
                "security", "Безопасность", "244, 63, 94",
                "Где хранятся пароли, ключи и почему персональные данные не попадают на GitHub?",
                "<b>100% локальное хранение приватных данных:</b><br>"
                "• Все токены, пароли, ключи Gemini и сессии Telegram лежат только локально в вашей папке (<code>.env</code>, <code>integrations_config.json</code>, <code>*.session</code>).<br>"
                "• Все приватные файлы и папки (<code>Clips/</code>, <code>downloaded_youtube/</code>, <code>models/</code>, логи, конфиги) добавлены в <code>.gitignore</code> и исключаются при экспорте чистой GitHub-версии."
            ),
            (
                "security", "Безопасность", "244, 63, 94",
                "Безопасность инструментов Limai (доступ к файлам и shell=False)",
                "<b>Встроенные ограничения и защита системы:</b><br>"
                "• Файловые инструменты локальной LLM блокируют чтение секретных конфигов (<code>.env</code>, токенов и <code>.session</code>) и запрещают запись в системные директории <code>Windows</code> / <code>Program Files</code>.<br>"
                "• Все вызовы FFmpeg, yt-dlp, WinGet и процессов выполняются строго без командной оболочки (<code>shell=False</code>)."
            ),
        ]

        self.faq_items.clear()
        for cat_k, cat_n, cat_c, q_text, ans_html in faq_data:
            item = FAQAccordionItem(cat_k, cat_n, cat_c, q_text, ans_html, self)
            self.faq_items.append(item)
            self.faq_container_layout.addWidget(item)

        card_layout.addLayout(self.faq_container_layout)
        return card

    def _on_faq_cat_clicked(self, cat_key: str):
        self.faq_active_category = cat_key
        for key, btn in self.faq_chips.items():
            btn.setProperty("active", "true" if key == cat_key else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._filter_faq()

    def _filter_faq(self):
        query = self.faq_search_input.text().strip() if hasattr(self, "faq_search_input") else ""
        visible_count = 0
        total_count = len(self.faq_items)
        for item in self.faq_items:
            matches = item.matches_query(query, self.faq_active_category)
            item.setVisible(matches)
            if matches:
                visible_count += 1
        if hasattr(self, "faq_counter_lbl"):
            self.faq_counter_lbl.setText(f"Показано: {visible_count} из {total_count}")

    def _expand_all_faq(self, expand: bool):
        for item in self.faq_items:
            if not item.isHidden():
                item.toggle(expand)
