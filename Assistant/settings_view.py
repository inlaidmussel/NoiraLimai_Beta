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
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QLineEdit, QSlider, QProgressBar, QStackedWidget,
    QCheckBox, QComboBox, QFileDialog, QSpinBox
)
from PySide6.QtCore import Qt, Signal, QTimer, QThread, QObject, QEvent
from PySide6.QtGui import QPixmap

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from backend_engine import SettingsManager
from config_manager import ConfigManager, global_config_mgr
from live_console_widget import LiveConsolePanel
from shared.local_xtts import SOFT_XTTS_VOICES, global_xtts_client, list_available_voices, resolve_xtts_config
from shared.system_event_hub import emit_event, emit_probe
from shared.wake_phrase import NOIRA_MODEL_ID, is_noira_wake_model
from smooth_scroll import SmoothScrollArea
from system_doctor import check_github_latest_release, run_system_health_audit
from voice_listener import BUILTIN_WAKE_MODELS, get_voice_capabilities, list_input_devices

# SVG Иконки для интерфейса настроек
SVG_SETTINGS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>"""
SVG_MAP_PIN = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/></svg>"""
SVG_CPU = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><line x1="9" y1="1" x2="9" y2="4"/><line x1="15" y1="1" x2="15" y2="4"/><line x1="9" y1="20" x2="9" y2="23"/><line x1="15" y1="20" x2="15" y2="23"/><line x1="20" y1="9" x2="23" y2="9"/><line x1="20" y1="14" x2="23" y2="14"/><line x1="1" y1="9" x2="4" y2="9"/><line x1="1" y1="14" x2="4" y2="14"/></svg>"""
SVG_MIC = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/></svg>"""
SVG_CHECK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>"""
SVG_CROSS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>"""
SVG_INFO = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>"""
SVG_HELP = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>"""
SVG_BOOK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/></svg>"""


def render_svg_pixmap(svg_code: str, color: str = "#8b5cf6", size: int = 22) -> QPixmap:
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

        self.setStyleSheet("""
            QFrame {
                background-color: #111220;
                border: 1px solid #202238;
                border-radius: 8px;
            }
            QFrame:hover {
                border: 1px solid #3d416b;
                background-color: #141526;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 11, 14, 11)
        layout.setSpacing(8)

        # Шапка вопроса (кликабельная)
        header = QHBoxLayout()
        header.setSpacing(10)

        # Категория-бейдж
        cat_badge = QLabel(category_name.upper())
        cat_badge.setStyleSheet(f"""
            background-color: rgba({category_color}, 0.15);
            border: 1px solid rgb({category_color});
            border-radius: 4px;
            color: rgb({category_color});
            font-size: 9px;
            font-weight: 800;
            letter-spacing: 0.5px;
            padding: 2px 7px;
        """)
        header.addWidget(cat_badge)

        # Заголовок вопроса
        self.q_lbl = QLabel(question)
        self.q_lbl.setWordWrap(True)
        self.q_lbl.setStyleSheet("color: #f1f5f9; font-size: 13px; font-weight: 700; background: transparent; border: none;")
        header.addWidget(self.q_lbl, 1)

        # Стрелка состояния
        self.arrow_lbl = QLabel("▼")
        self.arrow_lbl.setStyleSheet("color: #818cf8; font-size: 11px; font-weight: 800; background: transparent; border: none;")
        header.addWidget(self.arrow_lbl)

        layout.addLayout(header)

        # Контейнер ответа (скрыт по умолчанию)
        self.ans_frame = QFrame()
        self.ans_frame.setVisible(False)
        self.ans_frame.setStyleSheet("""
            background-color: #0c0d18;
            border: 1px solid #1c1e30;
            border-radius: 6px;
        """)
        ans_layout = QVBoxLayout(self.ans_frame)
        ans_layout.setContentsMargins(14, 12, 14, 12)

        self.ans_lbl = QLabel(answer_html)
        self.ans_lbl.setTextFormat(Qt.RichText)
        self.ans_lbl.setWordWrap(True)
        self.ans_lbl.setStyleSheet("""
            color: #cbd5e1;
            font-size: 12px;
            line-height: 1.55;
            background: transparent;
            border: none;
        """)
        ans_layout.addWidget(self.ans_lbl)
        layout.addWidget(self.ans_frame)

        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.toggle()
        super().mousePressEvent(event)

    def toggle(self, state: Optional[bool] = None):
        if state is None:
            self.is_expanded = not self.is_expanded
        else:
            self.is_expanded = state
        self.ans_frame.setVisible(self.is_expanded)
        self.arrow_lbl.setText("▲" if self.is_expanded else "▼")
        if self.is_expanded:
            self.setStyleSheet("""
                QFrame {
                    background-color: #14162a;
                    border: 1px solid #6366f1;
                    border-radius: 8px;
                }
            """)
        else:
            self.setStyleSheet("""
                QFrame {
                    background-color: #111220;
                    border: 1px solid #202238;
                    border-radius: 8px;
                }
                QFrame:hover {
                    border: 1px solid #3d416b;
                    background-color: #141526;
                }
            """)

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

        self._build_ui()
        self._wheel_guard = _NoWheelUnlessFocusedFilter(self.scroll_area, self)
        for ctrl in (*self.findChildren(QComboBox), *self.findChildren(QSlider)):
            ctrl.setFocusPolicy(Qt.StrongFocus)
            ctrl.installEventFilter(self._wheel_guard)
        self._load_values(skip_device_scan=self._defer_device_scan)

        # Таймер для живого обновления потребления памяти через psutil (только пока вкладка открыта)
        self.ram_timer = QTimer(self)
        self.ram_timer.setInterval(2000)
        self.ram_timer.timeout.connect(self._on_ram_timer_tick)
        self.ram_timer.start()

    def _on_ram_timer_tick(self):
        if self.isVisible():
            self._update_live_ram()

    def _build_ui(self):
        self.setObjectName("SettingsMainViewContainer")
        self.setStyleSheet("""
            #SettingsMainViewContainer {
                background-color: #0A0B10;
            }
        """)

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(32, 20, 32, 20)
        root_layout.setSpacing(14)

        # ---------------------------------------------------------------------
        # 1. Верхняя панель (Header): Заголовок + Кнопка «Назад в диалог»
        # ---------------------------------------------------------------------
        top_bar = QHBoxLayout()
        top_bar.setSpacing(12)

        header_vbox = QVBoxLayout()
        header_vbox.setSpacing(3)

        self.title_label = QLabel("Настройки системы")
        self.title_label.setStyleSheet("color: #FFFFFF; font-size: 20px; font-weight: 700; letter-spacing: 0.3px;")
        header_vbox.addWidget(self.title_label)

        self.subtitle_label = QLabel("Местоположение, лимит ОЗУ, справочник и Live-консоль всех процессов и ошибок")
        self.subtitle_label.setStyleSheet("color: #94A3B8; font-size: 12px;")
        header_vbox.addWidget(self.subtitle_label)

        top_bar.addLayout(header_vbox)
        top_bar.addStretch()

        self.back_btn = QPushButton("  ← В диалог")
        self.back_btn.setObjectName("SettingsBackBtn")
        self.back_btn.setCursor(Qt.PointingHandCursor)
        self.back_btn.setFixedHeight(36)
        self.back_btn.setStyleSheet("""
            #SettingsBackBtn {
                background-color: #191C29;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 8px;
                color: #E5E7EB;
                font-size: 12px;
                font-weight: 600;
                padding: 0 16px;
            }
            #SettingsBackBtn:hover {
                background-color: #212536;
                border: 1px solid #7C3AED;
                color: #FFFFFF;
            }
            #SettingsBackBtn:pressed {
                background-color: #1C1F2E;
            }
        """)
        self.back_btn.clicked.connect(self.back_to_chat_requested.emit)
        top_bar.addWidget(self.back_btn)

        root_layout.addLayout(top_bar)

        # ---------------------------------------------------------------------
        # 1.5 Переключатель вкладок настроек («Параметры и FAQ» | «Live-консоль»)
        # ---------------------------------------------------------------------
        tabs_bar = QHBoxLayout()
        tabs_bar.setSpacing(8)

        self.tab_params_btn = QPushButton("⚙️ Параметры и FAQ")
        self.tab_params_btn.setObjectName("SettingsTabParamsBtn")
        self.tab_params_btn.setCursor(Qt.PointingHandCursor)
        self.tab_params_btn.setFixedHeight(34)
        self.tab_params_btn.clicked.connect(lambda: self._switch_tab(0))
        tabs_bar.addWidget(self.tab_params_btn)

        self.tab_console_btn = QPushButton("🖥️ Live-консоль • LIVE (Все события и ошибки)")
        self.tab_console_btn.setObjectName("SettingsTabConsoleBtn")
        self.tab_console_btn.setCursor(Qt.PointingHandCursor)
        self.tab_console_btn.setFixedHeight(36)
        self.tab_console_btn.clicked.connect(lambda: self._switch_tab(1))
        tabs_bar.addWidget(self.tab_console_btn)

        tabs_bar.addStretch()
        root_layout.addLayout(tabs_bar)

        self.tab_stack = QStackedWidget()
        root_layout.addWidget(self.tab_stack, 1)

        params_page = QWidget()
        params_page_layout = QVBoxLayout(params_page)
        params_page_layout.setContentsMargins(0, 0, 0, 0)
        params_page_layout.setSpacing(10)

        # ---------------------------------------------------------------------
        # 2. Скроллируемая область с карточками настроек
        # ---------------------------------------------------------------------
        self.scroll_area = SmoothScrollArea()
        self.scroll_area.setObjectName("SettingsScrollArea")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setAlignment(Qt.AlignHCenter)
        self.scroll_area.setFrameShape(QFrame.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll_area.setStyleSheet("""
            #SettingsScrollArea {
                background: transparent;
                border: none;
            }
            QScrollBar:horizontal {
                height: 0px;
                background: transparent;
                border: none;
            }
            QScrollBar:vertical {
                border: none;
                background: transparent;
                width: 6px;
                margin: 0px;
            }
            QScrollBar::handle:vertical {
                background: #262A3D;
                min-height: 24px;
                border-radius: 3px;
            }
            QScrollBar::handle:vertical:hover {
                background: #7C3AED;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                border: none;
                background: none;
                height: 0px;
            }
        """)

        cards_container = QWidget()
        cards_container.setObjectName("CardsContainer")
        cards_container.setMaximumWidth(1180)
        cards_container.setStyleSheet("#CardsContainer { background: transparent; }")

        cards_layout = QVBoxLayout(cards_container)
        cards_layout.setContentsMargins(0, 4, 8, 8)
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
        self.loc_title_lbl = QLabel("1. Местоположение и город (Location)")
        self.loc_title_lbl.setStyleSheet("color: #ffffff; font-size: 14px; font-weight: 700; background: transparent;")
        self.loc_sub_lbl = QLabel("Используется для точного прогноза погоды Open-Meteo, виджетов времени и локальных ответов ИИ")
        self.loc_sub_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; background: transparent;")
        loc_text_box.addWidget(self.loc_title_lbl)
        loc_text_box.addWidget(self.loc_sub_lbl)
        card_loc_header.addLayout(loc_text_box)
        card_loc_header.addStretch()
        card_loc_layout.addLayout(card_loc_header)

        # Поле ввода города + Кнопка «Определить автоматически»
        loc_controls = QHBoxLayout()
        loc_controls.setSpacing(10)

        self.city_input = QLineEdit()
        self.city_input.setObjectName("CityInput")
        self.city_input.setFixedHeight(38)
        self.city_input.setPlaceholderText("Введите ваш город (например: Москва, Санкт-Петербург, Казань...)")
        self.city_input.setStyleSheet("""
            #CityInput {
                background-color: #14141f;
                border: 1px solid #27273a;
                border-radius: 8px;
                padding: 4px 14px;
                color: #f1f5f9;
                font-size: 13px;
                font-weight: 600;
            }
            #CityInput:hover {
                border: 1px solid #8b5cf6;
                background-color: #171724;
            }
            #CityInput:focus {
                border: 1.5px solid #8b5cf6;
                background-color: #181826;
            }
        """)
        self.city_input.textChanged.connect(self._on_city_text_changed)
        loc_controls.addWidget(self.city_input, 1)

        self.auto_loc_btn = QPushButton("📍 Определить автоматически")
        self.auto_loc_btn.setObjectName("AutoLocBtn")
        self.auto_loc_btn.setCursor(Qt.PointingHandCursor)
        self.auto_loc_btn.setFixedHeight(38)
        self.auto_loc_btn.setStyleSheet("""
            #AutoLocBtn {
                background-color: rgba(139, 92, 246, 0.12);
                border: 1.5px solid #8b5cf6;
                border-radius: 8px;
                color: #c084fc;
                font-size: 12px;
                font-weight: 700;
                padding: 0 18px;
                min-width: 220px;
            }
            #AutoLocBtn:hover {
                background-color: #8b5cf6;
                color: #ffffff;
            }
            #AutoLocBtn:pressed {
                background-color: #7c3aed;
            }
            #AutoLocBtn:disabled {
                background-color: #14141f;
                border: 1px solid #27273a;
                color: #64748b;
            }
        """)
        self.auto_loc_btn.clicked.connect(self._start_auto_geolocation)
        loc_controls.addWidget(self.auto_loc_btn)

        card_loc_layout.addLayout(loc_controls)

        self.loc_status_lbl = QLabel()
        self.loc_status_lbl.setStyleSheet("color: #a855f7; font-size: 11px; font-weight: 600; background: transparent;")
        card_loc_layout.addWidget(self.loc_status_lbl)

        # Выбор клиента Telegram для команды «Открой телеграм» (Telegram Desktop / AyuGram / Авто)
        tg_client_row = QHBoxLayout()
        tg_client_row.setSpacing(10)
        tg_client_lbl = QLabel("Клиент Telegram:")
        tg_client_lbl.setFixedWidth(150)
        tg_client_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600; background: transparent;")
        tg_client_row.addWidget(tg_client_lbl)

        self.tg_client_combo = QComboBox()
        self.tg_client_combo.setObjectName("TelegramClientCombo")
        self.tg_client_combo.setFixedHeight(36)
        self.tg_client_combo.setStyleSheet("""
            QComboBox {
                background-color: #14141f;
                border: 1px solid #262638;
                border-radius: 8px;
                color: #f8fafc;
                padding: 0 12px;
                font-size: 12px;
            }
            QComboBox:focus {
                border: 1.5px solid #8b5cf6;
            }
            QComboBox QAbstractItemView {
                background-color: #141622;
                color: #f8fafc;
                border: 1px solid #334155;
                selection-background-color: #7c3aed;
            }
        """)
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
        self.ram_title_lbl.setStyleSheet("color: #ffffff; font-size: 14px; font-weight: 700; background: transparent;")
        self.ram_sub_lbl = QLabel("Ограничивает максимальный объем оперативной памяти для фоновых процессов ИИ и кэширования")
        self.ram_sub_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; background: transparent;")
        ram_text_box.addWidget(self.ram_title_lbl)
        ram_text_box.addWidget(self.ram_sub_lbl)
        card_ram_header.addLayout(ram_text_box)
        card_ram_header.addStretch()

        # Системная информация о ПК (psutil)
        total_ram_gb = psutil.virtual_memory().total / (1024 ** 3)
        avail_ram_gb = psutil.virtual_memory().available / (1024 ** 3)
        self.sys_ram_lbl = QLabel(f"💻 Всего в системе: {total_ram_gb:.1f} ГБ ОЗУ | Доступно: {avail_ram_gb:.1f} ГБ")
        self.sys_ram_lbl.setStyleSheet("""
            color: #94a3b8;
            background-color: #171724;
            border: 1px solid #27273a;
            border-radius: 6px;
            padding: 4px 10px;
            font-size: 11px;
            font-weight: 600;
        """)
        card_ram_header.addWidget(self.sys_ram_lbl)
        card_ram_layout.addLayout(card_ram_header)

        # Индикатор в реальном времени: Использовано vs Лимит
        ram_monitor_row = QHBoxLayout()
        self.live_ram_lbl = QLabel("Использовано: ... МБ / Лимит: 2048 МБ")
        self.live_ram_lbl.setStyleSheet("color: #f1f5f9; font-size: 13px; font-weight: 700; background: transparent;")
        ram_monitor_row.addWidget(self.live_ram_lbl)
        ram_monitor_row.addStretch()

        self.ram_pct_lbl = QLabel("0.0% от лимита")
        self.ram_pct_lbl.setStyleSheet("color: #c084fc; font-size: 12px; font-weight: 700; background: transparent;")
        ram_monitor_row.addWidget(self.ram_pct_lbl)
        card_ram_layout.addLayout(ram_monitor_row)

        # Неоновый индикатор-прогрессбар потребления ОЗУ
        self.ram_bar = QProgressBar()
        self.ram_bar.setFixedHeight(8)
        self.ram_bar.setTextVisible(False)
        self.ram_bar.setRange(0, 100)
        self.ram_bar.setValue(5)
        self.ram_bar.setStyleSheet("""
            QProgressBar {
                background-color: #14141f;
                border: 1px solid #27273a;
                border-radius: 4px;
            }
            QProgressBar::chunk {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #8b5cf6, stop:1 #d946ef);
                border-radius: 3px;
            }
        """)
        card_ram_layout.addWidget(self.ram_bar)

        # Слайдер ОЗУ (от 512 до 8192 МБ, шаг 256)
        self.ram_slider = QSlider(Qt.Horizontal)
        self.ram_slider.setObjectName("RamSlider")
        self.ram_slider.setCursor(Qt.PointingHandCursor)
        self.ram_slider.setRange(512, 8192)
        self.ram_slider.setSingleStep(256)
        self.ram_slider.setPageStep(512)
        self.ram_slider.setValue(2048)
        self.ram_slider.setStyleSheet("""
            #RamSlider::groove:horizontal {
                height: 6px;
                background-color: #1b1b28;
                border-radius: 3px;
            }
            #RamSlider::sub-page:horizontal {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #8b5cf6, stop:1 #a855f7);
                border-radius: 3px;
            }
            #RamSlider::handle:horizontal {
                background-color: #ffffff;
                border: 3px solid #8b5cf6;
                width: 18px;
                height: 18px;
                margin-top: -6px;
                margin-bottom: -6px;
                border-radius: 9px;
            }
            #RamSlider::handle:horizontal:hover {
                border-color: #d946ef;
                background-color: #ffffff;
            }
        """)
        self.ram_slider.valueChanged.connect(self._on_slider_changed)
        card_ram_layout.addWidget(self.ram_slider)

        # Быстрые кнопки-чипы пресетов ОЗУ
        presets_row = QHBoxLayout()
        presets_row.setSpacing(8)

        presets = [
            (512, "512 МБ (Эко)"),
            (1024, "1 ГБ (Базовый)"),
            (2048, "2 ГБ (Стандарт)"),
            (4096, "4 ГБ (Игры/AI)"),
            (8192, "8 ГБ (Максимум)")
        ]
        for val, label in presets:
            chip = QPushButton(label)
            chip.setCursor(Qt.PointingHandCursor)
            chip.setFixedHeight(28)
            chip.setStyleSheet("""
                QPushButton {
                    background-color: #161622;
                    border: 1px solid #2a2a3e;
                    border-radius: 6px;
                    color: #94a3b8;
                    font-size: 11px;
                    font-weight: 600;
                    padding: 0 10px;
                }
                QPushButton:hover {
                    border: 1px solid #8b5cf6;
                    color: #c084fc;
                    background-color: #1b172a;
                }
            """)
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

        # ---------------------------------------------------------------------
        # КАРТОЧКА 3.5: Автоматизация v2.1 (Клипы, Алерты и Доктор системы)
        # ---------------------------------------------------------------------
        self.card_v21 = self._build_v21_automation_card()
        cards_layout.addWidget(self.card_v21)

        # ---------------------------------------------------------------------
        # КАРТОЧКА 4: База знаний и FAQ (Все настройки, интеграции и возможности)
        # ---------------------------------------------------------------------
        self.card_faq = self._build_faq_card()
        cards_layout.addWidget(self.card_faq)

        cards_layout.addStretch()

        self.scroll_area.setWidget(cards_container)
        params_page_layout.addWidget(self.scroll_area, 1)

        # ---------------------------------------------------------------------
        # 3. Нижняя панель действий (Action Bar): «Сохранить» + «Сбросить»
        # ---------------------------------------------------------------------
        footer_frame = QFrame()
        footer_frame.setFixedHeight(64)
        footer_frame.setStyleSheet("""
            background-color: #0b0b0e;
            border-top: 1px solid #1a1a26;
        """)
        footer_layout = QHBoxLayout(footer_frame)
        footer_layout.setContentsMargins(0, 10, 0, 4)
        footer_layout.setSpacing(14)

        self.reset_btn = QPushButton("  ↺ Сбросить настройки")
        self.reset_btn.setObjectName("SettingsResetBtn")
        self.reset_btn.setCursor(Qt.PointingHandCursor)
        self.reset_btn.setFixedHeight(42)
        self.reset_btn.setStyleSheet("""
            #SettingsResetBtn {
                background-color: #14141f;
                border: 1px solid #28283c;
                border-radius: 8px;
                color: #94a3b8;
                font-size: 13px;
                font-weight: 600;
                padding: 0 18px;
            }
            #SettingsResetBtn:hover {
                background-color: #1d1d2c;
                color: #ffffff;
                border: 1px solid #3d3d56;
            }
        """)
        self.reset_btn.clicked.connect(self._reset_defaults)
        footer_layout.addWidget(self.reset_btn)

        footer_layout.addStretch()

        self.save_btn = QPushButton("  💾 Сохранить изменения")
        self.save_btn.setObjectName("SettingsSaveBtn")
        self.save_btn.setCursor(Qt.PointingHandCursor)
        self.save_btn.setFixedHeight(42)
        self.save_btn.setMinimumWidth(220)
        self.save_btn.setStyleSheet("""
            #SettingsSaveBtn {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #8b5cf6, stop:1 #7c3aed);
                border: 1px solid #a855f7;
                border-radius: 8px;
                color: #ffffff;
                font-size: 13px;
                font-weight: 700;
                letter-spacing: 0.5px;
                padding: 0 24px;
            }
            #SettingsSaveBtn:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #9333ea, stop:1 #8b5cf6);
                border: 1px solid #c084fc;
            }
            #SettingsSaveBtn:pressed {
                background: #6d28d9;
            }
        """)
        self.save_btn.clicked.connect(self.save_settings)
        footer_layout.addWidget(self.save_btn)

        params_page_layout.addWidget(footer_frame)
        self.tab_stack.addWidget(params_page)

        # ---------------------------------------------------------------------
        # 4. Отдельная панель: Live-консоль реального времени
        # ---------------------------------------------------------------------
        self.live_console = LiveConsolePanel(self, defer_initial_poll=self._defer_device_scan)
        self.live_console.error_count_changed.connect(self._on_console_error_count_changed)
        self.tab_stack.addWidget(self.live_console)
        self._switch_tab(0)

    def _build_card_frame(self) -> QFrame:
        """Создает стилизованную полупрозрачную карточку в фирменном темном стиле."""
        frame = QFrame()
        frame.setStyleSheet("""
            QFrame {
                background-color: #11131C;
                border: 1px solid rgba(255, 255, 255, 0.04);
                border-top: 1px solid rgba(255, 255, 255, 0.09);
                border-radius: 18px;
            }
        """)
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
        voice_title.setStyleSheet("color: #ffffff; font-size: 14px; font-weight: 700; background: transparent;")
        voice_sub = QLabel(
            "Активация по ключевому слову (openWakeWord) и локальная детекция речи (Silero VAD) без облачных ключей"
        )
        voice_sub.setStyleSheet("color: #94a3b8; font-size: 11px; background: transparent;")
        v_text_box.addWidget(voice_title)
        v_text_box.addWidget(voice_sub)
        header.addLayout(v_text_box)
        header.addStretch()

        self.voice_enabled_cb = QCheckBox("Включить Hands-Free режим")
        self.voice_enabled_cb.setObjectName("VoiceHandsfreeCheckBox")
        self.voice_enabled_cb.setCursor(Qt.PointingHandCursor)
        self.voice_enabled_cb.setStyleSheet("""
            #VoiceHandsfreeCheckBox {
                color: #e2e8f0;
                font-size: 12px;
                font-weight: 700;
                spacing: 8px;
                background-color: #171724;
                border: 1px solid #2e2e48;
                border-radius: 8px;
                padding: 6px 12px;
            }
            #VoiceHandsfreeCheckBox::indicator {
                width: 16px;
                height: 16px;
                border-radius: 4px;
                border: 1.5px solid #64748b;
                background-color: #0d0f18;
            }
            #VoiceHandsfreeCheckBox::indicator:checked {
                border-color: #a855f7;
                background-color: #8b5cf6;
            }
        """)
        header.addWidget(self.voice_enabled_cb)
        card_layout.addLayout(header)

        # Диагностическая строка (доступность openWakeWord / Silero VAD / микрофонов)
        self.voice_caps_lbl = QLabel()
        self.voice_caps_lbl.setWordWrap(True)
        self.voice_caps_lbl.setStyleSheet(
            "color: #94a3b8; font-size: 11px; background-color: #141622; "
            "border: 1px solid #26293d; border-radius: 8px; padding: 8px 10px;"
        )
        card_layout.addWidget(self.voice_caps_lbl)

        # Строка 1: Микрофон
        mic_row = QHBoxLayout()
        mic_row.setSpacing(10)
        mic_lbl = QLabel("Микрофон:")
        mic_lbl.setFixedWidth(150)
        mic_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600; background: transparent;")
        mic_row.addWidget(mic_lbl)

        combo_style = """
            QComboBox {
                background-color: #14141f;
                border: 1px solid #262638;
                border-radius: 8px;
                color: #f8fafc;
                padding: 0 12px;
                font-size: 12px;
            }
            QComboBox:focus {
                border: 1.5px solid #8b5cf6;
            }
            QComboBox QAbstractItemView {
                background-color: #141622;
                color: #f8fafc;
                border: 1px solid #334155;
                selection-background-color: #7c3aed;
            }
        """

        self.voice_mic_combo = QComboBox()
        self.voice_mic_combo.setObjectName("VoiceMicCombo")
        self.voice_mic_combo.setFixedHeight(36)
        self.voice_mic_combo.setStyleSheet(combo_style)
        mic_row.addWidget(self.voice_mic_combo, 1)

        self.voice_refresh_mic_btn = QPushButton("↻ Обновить")
        self.voice_refresh_mic_btn.setCursor(Qt.PointingHandCursor)
        self.voice_refresh_mic_btn.setFixedHeight(36)
        self.voice_refresh_mic_btn.setStyleSheet("""
            QPushButton {
                background-color: #161622;
                border: 1px solid #2a2a3e;
                border-radius: 8px;
                color: #cbd5e1;
                font-size: 12px;
                font-weight: 600;
                padding: 0 14px;
            }
            QPushButton:hover {
                border-color: #8b5cf6;
                color: #ffffff;
            }
        """)
        self.voice_refresh_mic_btn.clicked.connect(lambda: self._refresh_voice_devices())
        mic_row.addWidget(self.voice_refresh_mic_btn)
        card_layout.addLayout(mic_row)

        # Строка 2: Модель Wake Word + кастомный .onnx/.tflite файл
        model_row = QHBoxLayout()
        model_row.setSpacing(10)
        model_lbl = QLabel("Модель Wake Word:")
        model_lbl.setFixedWidth(150)
        model_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600; background: transparent;")
        model_row.addWidget(model_lbl)

        self.wake_model_combo = QComboBox()
        self.wake_model_combo.setObjectName("WakeModelCombo")
        self.wake_model_combo.setEditable(True)
        self.wake_model_combo.setFixedHeight(36)
        self.wake_model_combo.setStyleSheet(combo_style)
        for preset in BUILTIN_WAKE_MODELS:
            label = "noira_ru — «Ноира, ...» (Русский Wake Word + VAD)" if preset == NOIRA_MODEL_ID else preset
            self.wake_model_combo.addItem(label, preset)
        self.wake_model_combo.currentTextChanged.connect(lambda _t: self._refresh_voice_capabilities_banner())
        model_row.addWidget(self.wake_model_combo, 1)

        self.voice_browse_model_btn = QPushButton("📂 Файл .onnx/.tflite")
        self.voice_browse_model_btn.setCursor(Qt.PointingHandCursor)
        self.voice_browse_model_btn.setFixedHeight(36)
        self.voice_browse_model_btn.setStyleSheet("""
            QPushButton {
                background-color: #161622;
                border: 1px solid #2a2a3e;
                border-radius: 8px;
                color: #cbd5e1;
                font-size: 12px;
                font-weight: 600;
                padding: 0 14px;
            }
            QPushButton:hover {
                border-color: #8b5cf6;
                color: #ffffff;
            }
        """)
        self.voice_browse_model_btn.clicked.connect(self._browse_wake_model)
        model_row.addWidget(self.voice_browse_model_btn)
        card_layout.addLayout(model_row)

        slider_css = """
            QSlider::groove:horizontal {
                height: 6px;
                background-color: #1b1b28;
                border-radius: 3px;
            }
            QSlider::sub-page:horizontal {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #8b5cf6, stop:1 #a855f7);
                border-radius: 3px;
            }
            QSlider::handle:horizontal {
                background-color: #ffffff;
                border: 3px solid #8b5cf6;
                width: 16px;
                height: 16px;
                margin-top: -5px;
                margin-bottom: -5px;
                border-radius: 8px;
            }
            QSlider::handle:horizontal:hover {
                border-color: #d946ef;
            }
        """

        # Слайдер 1: Порог Wake Word (0.10 - 0.95)
        wake_thr_row = QHBoxLayout()
        wake_thr_lbl = QLabel("Порог Wake Word:")
        wake_thr_lbl.setFixedWidth(150)
        wake_thr_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600; background: transparent;")
        wake_thr_row.addWidget(wake_thr_lbl)

        self.wake_threshold_slider = QSlider(Qt.Horizontal)
        self.wake_threshold_slider.setObjectName("WakeThresholdSlider")
        self.wake_threshold_slider.setRange(10, 95)
        self.wake_threshold_slider.setValue(50)
        self.wake_threshold_slider.setCursor(Qt.PointingHandCursor)
        self.wake_threshold_slider.setStyleSheet(slider_css)
        self.wake_threshold_slider.valueChanged.connect(self._update_voice_slider_labels)
        wake_thr_row.addWidget(self.wake_threshold_slider, 1)

        self.wake_threshold_val_lbl = QLabel("0.50")
        self.wake_threshold_val_lbl.setFixedWidth(64)
        self.wake_threshold_val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.wake_threshold_val_lbl.setStyleSheet("color: #c084fc; font-size: 12px; font-weight: 700; background: transparent;")
        wake_thr_row.addWidget(self.wake_threshold_val_lbl)
        card_layout.addLayout(wake_thr_row)

        # Слайдер 2: Порог Silero VAD (0.10 - 0.95)
        vad_thr_row = QHBoxLayout()
        vad_thr_lbl = QLabel("Чувствительность VAD:")
        vad_thr_lbl.setFixedWidth(150)
        vad_thr_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600; background: transparent;")
        vad_thr_row.addWidget(vad_thr_lbl)

        self.vad_threshold_slider = QSlider(Qt.Horizontal)
        self.vad_threshold_slider.setObjectName("VadThresholdSlider")
        self.vad_threshold_slider.setRange(10, 95)
        self.vad_threshold_slider.setValue(50)
        self.vad_threshold_slider.setCursor(Qt.PointingHandCursor)
        self.vad_threshold_slider.setStyleSheet(slider_css)
        self.vad_threshold_slider.valueChanged.connect(self._update_voice_slider_labels)
        vad_thr_row.addWidget(self.vad_threshold_slider, 1)

        self.vad_threshold_val_lbl = QLabel("0.50")
        self.vad_threshold_val_lbl.setFixedWidth(64)
        self.vad_threshold_val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.vad_threshold_val_lbl.setStyleSheet("color: #c084fc; font-size: 12px; font-weight: 700; background: transparent;")
        vad_thr_row.addWidget(self.vad_threshold_val_lbl)
        card_layout.addLayout(vad_thr_row)

        # Слайдер 3: Пауза окончания речи VAD (0.5 - 3.0 сек)
        vad_sil_row = QHBoxLayout()
        vad_sil_lbl = QLabel("Пауза VAD (стоп):")
        vad_sil_lbl.setFixedWidth(150)
        vad_sil_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600; background: transparent;")
        vad_sil_row.addWidget(vad_sil_lbl)

        self.vad_silence_slider = QSlider(Qt.Horizontal)
        self.vad_silence_slider.setObjectName("VadSilenceSlider")
        self.vad_silence_slider.setRange(5, 30)
        self.vad_silence_slider.setValue(12)
        self.vad_silence_slider.setCursor(Qt.PointingHandCursor)
        self.vad_silence_slider.setStyleSheet(slider_css)
        self.vad_silence_slider.valueChanged.connect(self._update_voice_slider_labels)
        vad_sil_row.addWidget(self.vad_silence_slider, 1)

        self.vad_silence_val_lbl = QLabel("1.2 сек")
        self.vad_silence_val_lbl.setFixedWidth(64)
        self.vad_silence_val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.vad_silence_val_lbl.setStyleSheet("color: #c084fc; font-size: 12px; font-weight: 700; background: transparent;")
        vad_sil_row.addWidget(self.vad_silence_val_lbl)
        card_layout.addLayout(vad_sil_row)

        # Разделитель и настройки синтеза речи (Coqui XTTS-v2)
        tts_header_row = QHBoxLayout()
        tts_header_row.setSpacing(10)
        tts_hdr = QLabel("Озвучка ответов (Локальный Coqui XTTS-v2 / Резервный TTS):")
        tts_hdr.setStyleSheet("color: #e2e8f0; font-size: 12px; font-weight: 700; margin-top: 6px; background: transparent;")
        tts_header_row.addWidget(tts_hdr)
        tts_header_row.addStretch()

        self.tts_enabled_cb = QCheckBox("Озвучивать ответы")
        self.tts_enabled_cb.setObjectName("TtsEnabledCheckBox")
        self.tts_enabled_cb.setCursor(Qt.PointingHandCursor)
        self.tts_enabled_cb.setChecked(True)
        self.tts_enabled_cb.setToolTip("При отключении Ноира не будет озвучивать ответы на голосовые запросы (только текст)")
        self.tts_enabled_cb.setStyleSheet("""
            #TtsEnabledCheckBox {
                color: #e2e8f0;
                font-size: 12px;
                font-weight: 700;
                spacing: 8px;
                background-color: #171724;
                border: 1px solid #2e2e48;
                border-radius: 8px;
                padding: 5px 12px;
            }
            #TtsEnabledCheckBox::indicator {
                width: 16px;
                height: 16px;
                border-radius: 4px;
                border: 1.5px solid #64748b;
                background-color: #0d0f18;
            }
            #TtsEnabledCheckBox::indicator:checked {
                border-color: #a855f7;
                background-color: #8b5cf6;
            }
        """)
        self.tts_enabled_cb.stateChanged.connect(lambda _s: self._refresh_voice_capabilities_banner())
        tts_header_row.addWidget(self.tts_enabled_cb)
        card_layout.addLayout(tts_header_row)

        tts_eng_row = QHBoxLayout()
        tts_eng_lbl = QLabel("Движок TTS:")
        tts_eng_lbl.setFixedWidth(150)
        tts_eng_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600; background: transparent;")
        tts_eng_row.addWidget(tts_eng_lbl)

        self.tts_engine_combo = QComboBox()
        self.tts_engine_combo.setObjectName("TtsEngineCombo")
        self.tts_engine_combo.setFixedHeight(36)
        self.tts_engine_combo.setStyleSheet(combo_style)
        self.tts_engine_combo.addItem("xtts_v2 — Coqui XTTS-v2 (Локально, CUDA/CPU)", "xtts_v2")
        self.tts_engine_combo.addItem("edge_tts — Microsoft Edge-TTS (Онлайн)", "edge_tts")
        self.tts_engine_combo.addItem("sapi — Windows SAPI (Оффлайн резерв)", "sapi")
        self.tts_engine_combo.currentIndexChanged.connect(lambda _i: self._refresh_voice_capabilities_banner())
        tts_eng_row.addWidget(self.tts_engine_combo, 1)

        self.tts_device_combo = QComboBox()
        self.tts_device_combo.setObjectName("TtsDeviceCombo")
        self.tts_device_combo.setFixedHeight(36)
        self.tts_device_combo.setMinimumWidth(160)
        self.tts_device_combo.setStyleSheet(combo_style)
        self.tts_device_combo.addItem("Авто (CUDA -> CPU)", "auto")
        self.tts_device_combo.addItem("CUDA (GPU)", "cuda")
        self.tts_device_combo.addItem("CPU", "cpu")
        tts_eng_row.addWidget(self.tts_device_combo)
        card_layout.addLayout(tts_eng_row)

        tts_spk_row = QHBoxLayout()
        tts_spk_lbl = QLabel("Голос XTTS-v2:")
        tts_spk_lbl.setFixedWidth(150)
        tts_spk_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600; background: transparent;")
        tts_spk_row.addWidget(tts_spk_lbl)

        self.tts_speaker_combo = QComboBox()
        self.tts_speaker_combo.setObjectName("TtsSpeakerCombo")
        self.tts_speaker_combo.setEditable(True)
        self.tts_speaker_combo.setFixedHeight(36)
        self.tts_speaker_combo.setStyleSheet(combo_style)
        for spk_name in SOFT_XTTS_VOICES:
            self.tts_speaker_combo.addItem(spk_name, spk_name)
        tts_spk_row.addWidget(self.tts_speaker_combo, 1)
        card_layout.addLayout(tts_spk_row)

        # Строка клонирования голоса (.wav референс) + прогрев кэша
        tts_wav_row = QHBoxLayout()
        tts_wav_row.setSpacing(8)
        tts_wav_lbl = QLabel("Клон голоса (.wav):")
        tts_wav_lbl.setFixedWidth(150)
        tts_wav_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600; background: transparent;")
        tts_wav_row.addWidget(tts_wav_lbl)

        self.tts_custom_wav_combo = QComboBox()
        self.tts_custom_wav_combo.setObjectName("TtsCustomWavCombo")
        self.tts_custom_wav_combo.setFixedHeight(36)
        self.tts_custom_wav_combo.setStyleSheet(combo_style)
        self._populate_custom_voice_wavs()
        tts_wav_row.addWidget(self.tts_custom_wav_combo, 1)

        self.tts_browse_wav_btn = QPushButton("📂 Свой .wav")
        self.tts_browse_wav_btn.setCursor(Qt.PointingHandCursor)
        self.tts_browse_wav_btn.setFixedHeight(36)
        self.tts_browse_wav_btn.setStyleSheet("""
            QPushButton {
                background-color: #161622;
                border: 1px solid #2a2a3e;
                border-radius: 8px;
                color: #cbd5e1;
                font-size: 12px;
                font-weight: 600;
                padding: 0 12px;
            }
            QPushButton:hover {
                border-color: #8b5cf6;
                color: #ffffff;
            }
        """)
        self.tts_browse_wav_btn.clicked.connect(self._browse_custom_voice_wav)
        tts_wav_row.addWidget(self.tts_browse_wav_btn)

        self.tts_warmup_btn = QPushButton("⚡ Прогреть кэш")
        self.tts_warmup_btn.setCursor(Qt.PointingHandCursor)
        self.tts_warmup_btn.setFixedHeight(36)
        self.tts_warmup_btn.setStyleSheet("""
            QPushButton {
                background-color: #161622;
                border: 1px solid #2a2a3e;
                border-radius: 8px;
                color: #cbd5e1;
                font-size: 12px;
                font-weight: 600;
                padding: 0 12px;
            }
            QPushButton:hover {
                border-color: #38bdf8;
                color: #ffffff;
            }
        """)
        self.tts_warmup_btn.clicked.connect(self._warmup_xtts_cache)
        tts_wav_row.addWidget(self.tts_warmup_btn)
        card_layout.addLayout(tts_wav_row)

        tts_spd_row = QHBoxLayout()
        tts_spd_lbl = QLabel("Скорость речи XTTS:")
        tts_spd_lbl.setFixedWidth(150)
        tts_spd_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600; background: transparent;")
        tts_spd_row.addWidget(tts_spd_lbl)

        self.tts_speed_slider = QSlider(Qt.Horizontal)
        self.tts_speed_slider.setObjectName("TtsSpeedSlider")
        self.tts_speed_slider.setRange(50, 200)
        self.tts_speed_slider.setValue(100)
        self.tts_speed_slider.setCursor(Qt.PointingHandCursor)
        self.tts_speed_slider.setStyleSheet(slider_css)
        self.tts_speed_slider.valueChanged.connect(self._update_voice_slider_labels)
        tts_spd_row.addWidget(self.tts_speed_slider, 1)

        self.tts_speed_val_lbl = QLabel("1.00x")
        self.tts_speed_val_lbl.setFixedWidth(64)
        self.tts_speed_val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.tts_speed_val_lbl.setStyleSheet("color: #c084fc; font-size: 12px; font-weight: 700; background: transparent;")
        tts_spd_row.addWidget(self.tts_speed_val_lbl)
        card_layout.addLayout(tts_spd_row)

        # Строка 3.6: Движок распознавания речи (STT: Оффлайн Faster-Whisper / Google / Vosk)
        stt_row = QHBoxLayout()
        stt_row.setSpacing(10)
        stt_lbl = QLabel("Распознавание (STT):")
        stt_lbl.setFixedWidth(150)
        stt_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600; background: transparent;")
        stt_row.addWidget(stt_lbl)

        self.stt_engine_combo = QComboBox()
        self.stt_engine_combo.setObjectName("SttEngineCombo")
        self.stt_engine_combo.setFixedHeight(36)
        self.stt_engine_combo.setStyleSheet(combo_style)
        self.stt_engine_combo.addItem("Авто (Google N-best -> Whisper оффлайн)", "auto")
        self.stt_engine_combo.addItem("Faster-Whisper (100% Оффлайн)", "faster_whisper")
        self.stt_engine_combo.addItem("Google Speech API (Онлайн)", "google")
        self.stt_engine_combo.addItem("Vosk (Оффлайн — нужна модель в models/)", "vosk")
        stt_row.addWidget(self.stt_engine_combo, 2)

        self.stt_whisper_combo = QComboBox()
        self.stt_whisper_combo.setObjectName("SttWhisperCombo")
        self.stt_whisper_combo.setFixedHeight(36)
        self.stt_whisper_combo.setStyleSheet(combo_style)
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
                self.tts_custom_wav_combo.addItem(f"🎙️ {lbl}", p)
        sel = (selected_path or "").strip()
        if sel and sel not in seen:
            self.tts_custom_wav_combo.addItem(f"🎙️ Свой файл: {Path(sel).name}", sel)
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
        """Карточка настроек v2.1: буфер откатов FFmpeg, пороги алертов и Доктор системы."""
        card = self._build_card_frame()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        card_layout.setSpacing(12)

        hdr = QLabel("3.5 Автоматизация v2.1: Клипы-откаты, Алерты ПК и Доктор системы")
        hdr.setStyleSheet("color: #ffffff; font-size: 14px; font-weight: 700; background: transparent;")
        card_layout.addWidget(hdr)

        self.clips_buffer_cb = QCheckBox("Фоновый кольцевой буфер откатов экрана (FFmpeg Replay Clips, «сохрани клип»)")
        self.clips_buffer_cb.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600;")
        card_layout.addWidget(self.clips_buffer_cb)

        self.alerts_enabled_cb = QCheckBox("Проактивный монитор температуры и свободного места (алерты при перегреве)")
        self.alerts_enabled_cb.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600;")
        card_layout.addWidget(self.alerts_enabled_cb)

        thr_row = QHBoxLayout()
        thr_row.setSpacing(12)

        spin_css = """
            QSpinBox {
                background-color: #131422;
                border: 1px solid #262944;
                border-radius: 6px;
                padding: 4px 8px;
                color: #f1f5f9;
                font-size: 12px;
                font-weight: 600;
            }
        """

        cpu_lbl = QLabel("Порог CPU °C:")
        cpu_lbl.setStyleSheet("color: #94a3b8; font-size: 12px; background: transparent;")
        self.alert_cpu_spin = QSpinBox()
        self.alert_cpu_spin.setRange(60, 105)
        self.alert_cpu_spin.setValue(85)
        self.alert_cpu_spin.setStyleSheet(spin_css)
        thr_row.addWidget(cpu_lbl)
        thr_row.addWidget(self.alert_cpu_spin)

        gpu_lbl = QLabel("Порог GPU °C:")
        gpu_lbl.setStyleSheet("color: #94a3b8; font-size: 12px; background: transparent;")
        self.alert_gpu_spin = QSpinBox()
        self.alert_gpu_spin.setRange(60, 105)
        self.alert_gpu_spin.setValue(85)
        self.alert_gpu_spin.setStyleSheet(spin_css)
        thr_row.addWidget(gpu_lbl)
        thr_row.addWidget(self.alert_gpu_spin)

        disk_lbl = QLabel("Мин. диск C: (ГБ):")
        disk_lbl.setStyleSheet("color: #94a3b8; font-size: 12px; background: transparent;")
        self.alert_disk_spin = QSpinBox()
        self.alert_disk_spin.setRange(2, 100)
        self.alert_disk_spin.setValue(10)
        self.alert_disk_spin.setStyleSheet(spin_css)
        thr_row.addWidget(disk_lbl)
        thr_row.addWidget(self.alert_disk_spin)
        thr_row.addStretch()
        card_layout.addLayout(thr_row)

        diag_row = QHBoxLayout()
        diag_row.setSpacing(10)
        btn_css = """
            QPushButton {
                background-color: #161622;
                border: 1px solid #2a2a3e;
                border-radius: 8px;
                color: #cbd5e1;
                font-size: 12px;
                font-weight: 600;
                padding: 6px 14px;
            }
            QPushButton:hover {
                border-color: #8b5cf6;
                color: #ffffff;
            }
        """
        self.doctor_run_btn = QPushButton("🩺 Доктор системы (проверить всё)")
        self.doctor_run_btn.setCursor(Qt.PointingHandCursor)
        self.doctor_run_btn.setStyleSheet(btn_css)
        self.doctor_run_btn.clicked.connect(self._run_system_doctor_ui)
        diag_row.addWidget(self.doctor_run_btn)

        self.github_update_btn = QPushButton("🔄 Проверить обновления GitHub")
        self.github_update_btn.setCursor(Qt.PointingHandCursor)
        self.github_update_btn.setStyleSheet(btn_css)
        self.github_update_btn.clicked.connect(self._check_github_updates_ui)
        diag_row.addWidget(self.github_update_btn)

        self.v21_doctor_status_lbl = QLabel("Готов к проверке")
        self.v21_doctor_status_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; background: transparent;")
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
                f"⚠️ {summary} — активный микрофон не обнаружен или аудиодрайвер недоступен."
            )
            self.voice_caps_lbl.setStyleSheet(
                "color: #fcd34d; font-size: 11px; background-color: rgba(245, 158, 11, 0.10); "
                "border: 1px solid rgba(245, 158, 11, 0.30); border-radius: 8px; padding: 8px 10px;"
            )
        elif noira_mode and caps["silero_vad"]:
            self.voice_caps_lbl.setText(
                f"✅ Готово: скажите «Ноира, запусти Spotify» или «Ноира, закрой все окна» — {summary}"
            )
            self.voice_caps_lbl.setStyleSheet(
                "color: #6ee7b7; font-size: 11px; background-color: rgba(16, 185, 129, 0.10); "
                "border: 1px solid rgba(16, 185, 129, 0.28); border-radius: 8px; padding: 8px 10px;"
            )
        elif not caps["openwakeword"]:
            self.voice_caps_lbl.setText(
                f"ℹ️ {summary}. Для модели «{selected_model}» нужен openWakeWord (Python 3.11–3.14), "
                "либо выберите «noira_ru» для голосовых команд «Ноира, ...» прямо сейчас."
            )
            self.voice_caps_lbl.setStyleSheet(
                "color: #93c5fd; font-size: 11px; background-color: rgba(59, 130, 246, 0.10); "
                "border: 1px solid rgba(59, 130, 246, 0.28); border-radius: 8px; padding: 8px 10px;"
            )
        else:
            self.voice_caps_lbl.setText(f"✅ Готово к работе — {summary}")
            self.voice_caps_lbl.setStyleSheet(
                "color: #6ee7b7; font-size: 11px; background-color: rgba(16, 185, 129, 0.10); "
                "border: 1px solid rgba(16, 185, 129, 0.28); border-radius: 8px; padding: 8px 10px;"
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
        self.tts_enabled_cb.setChecked(bool(tts_cfg.get("tts_enabled", True)))
        eng_idx = self.tts_engine_combo.findData(str(tts_cfg.get("tts_engine") or "xtts_v2"))
        if eng_idx >= 0:
            self.tts_engine_combo.setCurrentIndex(eng_idx)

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
        self.alert_cpu_spin.setValue(int(v21_cfg.get("alert_cpu_temp_c", 85)))
        self.alert_gpu_spin.setValue(int(v21_cfg.get("alert_gpu_temp_c", 85)))
        self.alert_disk_spin.setValue(int(v21_cfg.get("alert_disk_free_gb", 10)))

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
            QTimer.singleShot(450, lambda idx=saved_mic_idx: self._refresh_voice_devices(selected_index=idx))
        else:
            self._refresh_voice_devices(selected_index=saved_mic_idx)

    def refresh_view(self):
        """Вызывается при переключении на раздел «Настройки»."""
        self._load_values()
        self._update_live_ram()
        if hasattr(self, "live_console"):
            self.live_console.refresh_now()

    def _switch_tab(self, idx: int):
        """Переключает вкладки настроек («Параметры и FAQ» / «Live-консоль»)."""
        self.tab_stack.setCurrentIndex(idx)
        active_css = """
            QPushButton {
                background-color: #7C3AED;
                border: 1px solid #A78BFA;
                border-radius: 8px;
                color: #FFFFFF;
                font-size: 12px;
                font-weight: 700;
                padding: 0 16px;
            }
        """
        idle_css = """
            QPushButton {
                background-color: #151724;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 8px;
                color: #94A3B8;
                font-size: 12px;
                font-weight: 600;
                padding: 0 16px;
            }
            QPushButton:hover {
                background-color: #1E2133;
                border: 1px solid #7C3AED;
                color: #FFFFFF;
            }
        """
        console_idle_css = """
            QPushButton {
                background-color: rgba(45, 212, 191, 0.12);
                border: 1px solid rgba(45, 212, 191, 0.45);
                border-radius: 8px;
                color: #5EEAD4;
                font-size: 12px;
                font-weight: 700;
                padding: 0 16px;
            }
            QPushButton:hover {
                background-color: rgba(45, 212, 191, 0.24);
                border: 1px solid #5EEAD4;
                color: #FFFFFF;
            }
        """
        self.tab_params_btn.setStyleSheet(active_css if idx == 0 else idle_css)
        self.tab_console_btn.setStyleSheet(active_css if idx == 1 else console_idle_css)
        if idx == 1 and hasattr(self, "live_console"):
            self.live_console.refresh_now()

    def switch_to_console(self):
        """Публичный метод для быстрого перехода на Live-консоль."""
        self._switch_tab(1)

    def _on_console_error_count_changed(self, count: int):
        if count > 0:
            self.tab_console_btn.setText(f"🖥️ Live-консоль • 🚨 {count}")
        else:
            self.tab_console_btn.setText("🖥️ Live-консоль • LIVE (Все события и ошибки)")

    def _update_city_badge(self, city: str):
        self.loc_status_lbl.setText(f"ℹ️ Текущий город: {city or 'Москва'} • Прогноз погоды синхронизирован")

    def _on_city_text_changed(self, text: str):
        self._update_city_badge(text)

    def _start_auto_geolocation(self):
        """Запускает фоновое определение местоположения по IP."""
        if self.geo_thread and self.geo_thread.isRunning():
            return
        self.auto_loc_btn.setEnabled(False)
        self.auto_loc_btn.setText("⏳ Определение...")

        self.geo_thread = GeoLocationThread(self)
        self.geo_thread.finished_geo.connect(self._on_geo_detected)
        self.geo_thread.start()

    def _on_geo_detected(self, ok: bool, city: str, region: str, country: str):
        self.auto_loc_btn.setEnabled(True)
        self.auto_loc_btn.setText("📍 Определить автоматически")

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

        if ok_cfg and ok_tg_client and ok_voice and ok_tts and ok_stt and ok_v21:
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
        self._refresh_voice_devices(selected_index=None)
        self._update_voice_slider_labels()
        self.save_settings()

    # =========================================================================
    # Раздел FAQ и База знаний
    # =========================================================================
    def _build_faq_card(self) -> QFrame:
        """Создает карточку базы знаний и интерактивного FAQ."""
        card = self._build_card_frame()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        card_layout.setSpacing(12)

        # 1. Шапка FAQ
        header = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(render_svg_pixmap(SVG_HELP, "#818cf8", 22))
        icon.setStyleSheet("background: transparent; border: none;")
        header.addWidget(icon)

        t_box = QVBoxLayout()
        t_box.setSpacing(2)
        title_lbl = QLabel("4. База знаний и FAQ (Все настройки, интеграции и возможности)")
        title_lbl.setStyleSheet("color: #ffffff; font-size: 14px; font-weight: 700; background: transparent;")
        sub_lbl = QLabel("Подробный интерактивный справочник по всем функциям NoiraLimai: настройки, подключение сервисов и команды")
        sub_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; background: transparent;")
        t_box.addWidget(title_lbl)
        t_box.addWidget(sub_lbl)
        header.addLayout(t_box)
        header.addStretch()

        # Кнопки быстрого раскрытия/сворачивания
        expand_all_btn = QPushButton("▼ Развернуть все")
        expand_all_btn.setCursor(Qt.PointingHandCursor)
        expand_all_btn.setFixedHeight(26)
        expand_all_btn.setStyleSheet("""
            QPushButton {
                background-color: #171829;
                border: 1px solid #2e3256;
                border-radius: 5px;
                color: #a5b4fc;
                font-size: 11px;
                font-weight: 600;
                padding: 0 10px;
            }
            QPushButton:hover {
                background-color: #272a4d;
                border: 1px solid #6366f1;
                color: #ffffff;
            }
        """)
        expand_all_btn.clicked.connect(lambda: self._expand_all_faq(True))
        header.addWidget(expand_all_btn)

        collapse_all_btn = QPushButton("▲ Свернуть все")
        collapse_all_btn.setCursor(Qt.PointingHandCursor)
        collapse_all_btn.setFixedHeight(26)
        collapse_all_btn.setStyleSheet("""
            QPushButton {
                background-color: #171829;
                border: 1px solid #2e3256;
                border-radius: 5px;
                color: #94a3b8;
                font-size: 11px;
                font-weight: 600;
                padding: 0 10px;
            }
            QPushButton:hover {
                background-color: #272a4d;
                border: 1px solid #818cf8;
                color: #ffffff;
            }
        """)
        collapse_all_btn.clicked.connect(lambda: self._expand_all_faq(False))
        header.addWidget(collapse_all_btn)

        card_layout.addLayout(header)

        # 2. Строка живого поиска + Счетчика
        search_row = QHBoxLayout()
        search_row.setSpacing(10)

        self.faq_search_input = QLineEdit()
        self.faq_search_input.setFixedHeight(38)
        self.faq_search_input.setPlaceholderText("🔍 Поиск по вопросам, командам (!play, !screen, Telegram) и возможностям...")
        self.faq_search_input.setStyleSheet("""
            QLineEdit {
                background-color: #131422;
                border: 1px solid #252844;
                border-radius: 8px;
                padding: 4px 14px;
                color: #f1f5f9;
                font-size: 12px;
                font-weight: 600;
            }
            QLineEdit:hover {
                border: 1px solid #6366f1;
                background-color: #161728;
            }
            QLineEdit:focus {
                border: 1.5px solid #818cf8;
                background-color: #17182c;
            }
        """)
        self.faq_search_input.textChanged.connect(self._filter_faq)
        search_row.addWidget(self.faq_search_input, 1)

        self.faq_counter_lbl = QLabel("Показано: 19 из 19")
        self.faq_counter_lbl.setStyleSheet("color: #818cf8; font-size: 11px; font-weight: 700; background: transparent; padding: 0 4px;")
        search_row.addWidget(self.faq_counter_lbl)

        card_layout.addLayout(search_row)

        # 3. Фильтры по категориям (Pill Chips)
        cat_row = QHBoxLayout()
        cat_row.setSpacing(8)

        categories = [
            ("all", "🔘 Все разделы (19)"),
            ("settings", "⚙️ Настройки (5)"),
            ("integrations", "🔗 Интеграции (8)"),
            ("features", "⚡ Возможности (5)"),
            ("security", "🛡️ Безопасность (1)")
        ]

        for cat_key, cat_label in categories:
            chip = QPushButton(cat_label)
            chip.setCursor(Qt.PointingHandCursor)
            chip.setFixedHeight(30)
            if cat_key == "all":
                chip.setStyleSheet("""
                    QPushButton {
                        background-color: #6366f1;
                        border: 1px solid #818cf8;
                        border-radius: 6px;
                        color: #ffffff;
                        font-size: 11px;
                        font-weight: 700;
                        padding: 0 12px;
                    }
                """)
            else:
                chip.setStyleSheet("""
                    QPushButton {
                        background-color: #141525;
                        border: 1px solid #282a44;
                        border-radius: 6px;
                        color: #94a3b8;
                        font-size: 11px;
                        font-weight: 600;
                        padding: 0 12px;
                    }
                    QPushButton:hover {
                        background-color: #1f2038;
                        border: 1px solid #6366f1;
                        color: #c084fc;
                    }
                """)
            chip.clicked.connect(lambda checked=False, k=cat_key: self._on_faq_cat_clicked(k))
            self.faq_chips[cat_key] = chip
            cat_row.addWidget(chip)

        cat_row.addStretch()
        card_layout.addLayout(cat_row)

        # 4. Список вопросов FAQ
        self.faq_container_layout = QVBoxLayout()
        self.faq_container_layout.setSpacing(8)

        faq_data = [
            # 1. Настройки системы (settings)
            (
                "settings", "Настройки", "168, 85, 247",
                "📍 Местоположение: для чего нужен город и как работает автоопределение?",
                "<b>📌 Назначение параметра «Город»:</b><br>"
                "• <b>Погода и температура:</b> Используется погодным модулем Open-Meteo для вывода точной уличной температуры, осадков и прогноза в виджетах NoiraLimai.<br>"
                "• <b>Контекст ИИ-ассистента:</b> Когда вы спрашиваете в чате <i>«Какая погода?»</i>, <i>«Что надеть?»</i> или <i>«Который час?»</i>, ИИ-движок использует указанный город.<br>"
                "• <b>Автоопределение по IP:</b> Кнопка <b>«📍 Определить автоматически»</b> отправляет быстрый фоновый запрос к надежным геолокационным сервисам (ip-api.com / ipinfo.io) без зависания интерфейса и подставляет ваш город на русском языке.<br>"
                "• <b>Ручной ввод:</b> Вы можете ввести любой населенный пункт вручную (например: <i>Москва, Санкт-Петербург, Новосибирск, Казань, Дубай, Токио</i>) и нажать <i>«Сохранить изменения»</i>."
            ),
            (
                "settings", "Настройки", "168, 85, 247",
                "🧠 Лимит оперативной памяти (ОЗУ): как работает слайдер и какой пресет выбрать?",
                "<b>🧠 Контроль потребления памяти:</b><br>"
                "• <b>Как работает слайдер:</b> Вы задаете максимальный объем оперативной памяти (от 512 до 8192 МБ), который NoiraLimai может использовать для кэша и фоновых задач.<br>"
                "• <b>Автоматический сброс:</b> Встроенный фоновый таймер psutil в реальном времени мониторит память процесса. Если лимит превышен, NoiraLimai принудительно вызывает сборщик мусора Python и сбрасывает рабочий набор Windows (<code>EmptyWorkingSet</code>), предотвращая утечки памяти.<br>"
                "• <b>Рекомендуемые пресеты:</b><br>"
                "&nbsp;&nbsp;— <code>512 МБ (Эко)</code>: для слабых ноутбуков или максимального FPS в киберспортивных играх (CS2, Valorant).<br>"
                "&nbsp;&nbsp;— <code>1 ГБ / 2 ГБ (Стандарт)</code>: оптимальный баланс между скоростью работы интерфейса и экономией ресурсов.<br>"
                "&nbsp;&nbsp;— <code>4 ГБ / 8 ГБ (Максимум)</code>: для интенсивной работы с большими логами, историей и локальными нейросетями."
            ),
            (
                "settings", "Настройки", "168, 85, 247",
                "🚀 Влияет ли NoiraLimai на FPS в играх (CS2, Dota 2) и отбирает ли ресурсы?",
                "<b>🚀 Нулевое влияние на игровой процесс:</b><br>"
                "• <b>Менее 0.1% CPU в простое:</b> Фоновые службы используют системные таймеры и событийно-ориентированную модель, не нагружая процессор и видеокарту.<br>"
                "• <b>Бесшумный захват экрана:</b> Модули скриншотов (<code>!screen</code>) и записи клипов (<code>!clip</code>) используют аппаратную библиотеку <code>mss</code> и FFmpeg, не вызывая подвисаний, мерцания курсора и не сворачивая полноэкранные игры.<br>"
                "• <b>Приоритет игровых процессов:</b> NoiraLimai автоматически уступает ресурсы при запуске тяжелых 3D-приложений."
            ),
            (
                "settings", "Настройки", "168, 85, 247",
                "⚡ Автозагрузка лаунчера: как NoiraLimai запускается вместе с Windows?",
                "<b>⚡ Автозапуск в Windows:</b><br>"
                "• <b>Системный реестр:</b> Приложение регистрирует команду запуска в ветке <code>HKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\Run</code> под именем <code>NoiraLimai</code>.<br>"
                "• <b>Тихий запуск:</b> Процесс стартует через лаунчер <code>NoiraLimai.exe</code> с вызовом <code>pythonw.exe</code>, поэтому при старте Windows на экране не мелькают черные окна консоли.<br>"
                "• <b>Управление:</b> Настроить автозапуск можно как в настройках системы, так и через ярлык в папке Автозагрузка."
            ),
            (
                "settings", "Настройки", "168, 85, 247",
                "↺ Как вернуть параметры к заводским значениям («Сбросить настройки»)?",
                "<b>↺ Сброс параметров:</b><br>"
                "• Кнопка <b>«↺ Сбросить настройки»</b> в нижней панели действий моментально возвращает проверенные по умолчанию параметры:<br>"
                "&nbsp;&nbsp;— Город сбрасывается на <code>Москва</code>.<br>"
                "&nbsp;&nbsp;— Лимит оперативной памяти устанавливается на безопасный стандарт <code>2048 МБ</code>.<br>"
                "• Чтобы зафиксировать сброс в файле <code>config.json</code>, нажмите <b>«💾 Сохранить изменения»</b>."
            ),

            # 2. Интеграции и аккаунты (integrations)
            (
                "integrations", "Интеграции", "56, 189, 248",
                "🤖 Telegram-аккаунт-бот (Управление ПК): зачем нужен 2-й аккаунт и мастер-пароль?",
                "<b>🤖 Принцип работы Telegram-бота:</b><br>"
                "• <b>Почему нужен отдельный (второй) аккаунт:</b> Бот запускается на вашем ПК от лица выделенного Telegram-номера. Это позволяет вам с вашего основного телефона писать боту в обычный личный диалог, как живому собеседнику.<br>"
                "• <b>Мастер-пароль безопасности:</b> Доступ к выполнению команд блокируется мастер-паролем. Даже если кто-то узнает логин вашего бота, без ввода пароля он не сможет выполнить ни одной команды.<br>"
                "• <b>Удобство:</b> Вы можете управлять домашним ПК из метро, с работы, учебы или на улице через привычный Telegram."
            ),
            (
                "integrations", "Интеграции", "56, 189, 248",
                "📱 Какие команды умеет выполнять Telegram-бот управления компьютером (30+ команд)?",
                "<b>📱 30+ команд управления ПК со смартфона:</b><br>"
                "• <b>Скриншоты и мониторинг:</b> <code>Скриншот</code> (фото обоих экранов), <code>Статус</code> (загрузка CPU/GPU/RAM, температура, активное окно, игра).<br>"
                "• <b>Управление программами:</b> <code>Открой Chrome</code>, <code>Открой Steam</code>, <code>Закрой Discord</code>, <code>Список процессов</code>.<br>"
                "• <b>Громкость и звук:</b> <code>Громкость 50</code>, <code>Без звука</code>, <code>Включи звук</code>.<br>"
                "• <b>Питание и безопасность:</b> <code>Заблокируй экран</code> (Win+L), <code>Спящий режим</code>, <code>Выключи ПК</code>, <code>Перезагрузка</code>.<br>"
                "• <b>Двусторонний мост:</b> Сообщения из Telegram могут автоматически транслироваться в диалоговое окно NoiraLimai на мониторе ПК."
            ),
            (
                "integrations", "Интеграции", "56, 189, 248",
                "✉️ Почта Gmail: безопасна ли проверка писем и видны ли они как прочитанные?",
                "<b>✉️ Безопасность почтового мониторинга:</b><br>"
                "• <b>Режим RFC822.PEEK:</b> NoiraLimai считывает заголовки и тело писем в безопасном режиме предварительного просмотра. Ваши письма <b>НЕ помечаются как прочитанные</b> и остаются непрочитанными в вашем телефоне и веб-версии Gmail.<br>"
                "• <b>Куда приходят уведомления:</b> При поступлении нового письма NoiraLimai мгновенно выводит уведомление в диалоговое окно на ПК с фирменным звуковым сигналом, а также пересылает отправителя и тему в Telegram владельцу.<br>"
                "• <b>Интервалы проверки:</b> На выбор доступны интервалы: 5, 15, 30 или 60 минут."
            ),
            (
                "integrations", "Интеграции", "56, 189, 248",
                "🔑 Как настроить пароль приложения Gmail (App Password) для NoiraLimai?",
                "<b>🔑 Инструкция генерации пароля приложения Google:</b><br>"
                "1. Перейдите в <code>myaccount.google.com/security</code> и убедитесь, что включена <b>2-этапная аутентификация (2FA)</b>.<br>"
                "2. Откройте прямую ссылку генератора: <code>myaccount.google.com/apppasswords</code>.<br>"
                "3. В поле названия введите <b>NoiraLimai</b> и нажмите «Создать».<br>"
                "4. Скопируйте появившийся 16-значный код (без пробелов) и вставьте в поле пароля в карточке Gmail меню «Интеграции».<br>"
                "5. Нажмите <b>«✉️ Проверить подключение»</b> $\rightarrow$ <b>«💾 Сохранить Gmail»</b>."
            ),
            (
                "integrations", "Интеграции", "56, 189, 248",
                "🎮 Discord-бот: какие возможности есть (музыка, захват экрана, стрим, ИИ)?",
                "<b>🎮 Возможности автономного Discord-бота NoiraLimai:</b><br>"
                "• <b>Музыка в Voice-каналах:</b> <code>!play [название/ссылка]</code> (YouTube, SoundCloud, радио), <code>!pause</code>, <code>!resume</code>, <code>!skip</code>, <code>!stop</code>, <code>!queue</code>, <code>!volume 0-100</code>.<br>"
                "• <b>Захват экрана:</b> <code>!screen</code> (мгновенный бесшумный скриншот экрана/игры в чат), <code>!clip [3-15]</code> (запись MP4-видеоролика экрана).<br>"
                "• <b>Прямой стрим экрана:</b> <code>!livestream</code> (запуск MJPEG веб-трансляции до 30 FPS для браузера), <code>!stopstream</code>.<br>"
                "• <b>Диалог с ИИ:</b> <code>!chat [вопрос]</code> (ответ ИИ-ядра NoiraLimai прямо в канале), <code>!say [текст]</code> (озвучка голосом через колонки ПК), <code>!status</code> (нагрузка железа и пинг)."
            ),
            (
                "integrations", "Интеграции", "56, 189, 248",
                "🛠️ Как подключить Discord-бота: Developer Portal, токен и Message Content Intent?",
                "<b>🛠️ Пошаговое подключение бота Discord:</b><br>"
                "1. Откройте <code>discord.com/developers/applications</code> и нажмите <b>New Application</b>.<br>"
                "2. Перейдите во вкладку <b>Bot</b>, нажмите <i>Add Bot</i>.<br>"
                "3. <b>ВАЖНО:</b> Пролистайте вниз до блока <i>«Privileged Gateway Intents»</i> и включите тумблер <b>Message Content Intent</b> (иначе бот не увидит команды <code>!play</code> и <code>!screen</code>).<br>"
                "4. Нажмите <i>Reset Token</i>, скопируйте токен и вставьте его в поле токена в меню «Интеграции» NoiraLimai.<br>"
                "5. Во вкладке <i>OAuth2 $\rightarrow$ URL Generator</i> отметьте галочки <code>bot</code> и права <code>Administrator</code>, скопируйте ссылку и добавьте бота на свой сервер."
            ),
            (
                "integrations", "Интеграции", "56, 189, 248",
                "📺 Discord Livestream: как друзьям смотреть стрим через LAN или Radmin VPN?",
                "<b>📺 Просмотр прямой трансляции экрана без задержки:</b><br>"
                "• При вводе команды <code>!livestream</code> бот запускает встроенный веб-сервер трансляции на порту 8095 и присылает кликабельные ссылки.<br>"
                "• <b>Для локальной сети (Wi-Fi):</b> откройте в браузере <code>http://192.168.0.x:8095/</code> (любой телефон, планшет или второй ноутбук в квартире).<br>"
                "• <b>Через интернет с друзьями:</b> подключитесь к одной сети в <b>Radmin VPN</b>, и друзья смогут открыть ссылку вида <code>http://26.194.250.96:8095/</code> в любом браузере (Chrome, Edge, Safari). Видео транслируется в реальном времени с HTML5-плеером."
            ),
            (
                "integrations", "Интеграции", "56, 189, 248",
                "✨ Google Gemini API Key: как подключить нейросеть и какие модели поддерживаются?",
                "<b>✨ Подключение диалогового интеллекта Gemini:</b><br>"
                "• <b>Бесплатный ключ:</b> Получите API ключ на портале <code>aistudio.google.com/apikey</code> в один клик через ваш Google-аккаунт.<br>"
                "• <b>Вставьте в NoiraLimai:</b> В меню «Интеграции» вставьте ключ в карточку 5. Google Gemini API Key и нажмите «Проверить ключ».<br>"
                "• <b>Поддерживаемые модели:</b> Рекомендуется модель <code>gemini-3.8-flash</code> — она обеспечивает максимальную скорость ответа при высоком качестве рассуждений."
            ),

            # 3. Возможности и утилиты (features)
            (
                "features", "Возможности", "34, 197, 94",
                "💬 Диалоговый ИИ и ассистент (Чат): текстовые и системные команды",
                "<b>💬 Интеллектуальный диалог и управление:</b><br>"
                "• В главном окне диалога вы можете задавать любые вопросы, просить написать код, перевести текст или пообщаться на свободные темы.<br>"
                "• <b>Системные команды:</b> Вводите простые фразы на русском языке: <i>«Открой Chrome»</i>, <i>«Закрой Steam»</i>, <i>«Как дела?»</i>, <i>«Очисти оперативку»</i>, <i>«Открой интеграции»</i>, <i>«Растяни на весь экран»</i>.<br>"
                "• <b>Быстрые действия:</b> Боковое меню слева позволяет в один клик переключаться между диалогом, списком дел, очисткой RAM/диска и утилитами."
            ),
            (
                "features", "Возможности", "34, 197, 94",
                "🧹 Очистка RAM: как работает мгновенная оптимизация памяти за 1 клик?",
                "<b>🧹 Освобождение оперативной памяти:</b><br>"
                "• Кнопка <b>«Очистка RAM»</b> в боковом меню использует низкоуровневые системные вызовы Windows API <code>EmptyWorkingSet</code>.<br>"
                "• Она принудительно выгружает неактивные фоновые страницы памяти всех процессов обратно в системный кэш, мгновенно освобождая от 500 МБ до нескольких гигабайт физической ОЗУ.<br>"
                "• Приложения не закрываются и продолжают работать стабильно. Очень полезно нажимать перед матчами в CS2 или тяжелыми играми."
            ),
            (
                "features", "Возможности", "34, 197, 94",
                "🗑️ Очистка диска: что именно сканируется и удаляется (Temp, Корзина, кэш)?",
                "<b>🗑️ Безопасная очистка накопителей:</b><br>"
                "• Кнопка <b>«Очистка диска»</b> сканирует папки временных файлов: <code>%TEMP%</code>, <code>AppData\\Local\\Temp</code>, системный кэш обновлений и отчетов об ошибках.<br>"
                "• Выполняет безопасное удаление устаревших временных файлов и очистку Корзины Windows через API <code>SHEmptyRecycleBin</code>.<br>"
                "• Личные документы, сохраненные игры, пароли и системные библиотеки Windows гарантированно не затрагиваются."
            ),
            (
                "features", "Возможности", "34, 197, 94",
                "📋 Список дел (To-Do) и Сценарии автоматизации: как их использовать?",
                "<b>📋 Планировщик и макросы:</b><br>"
                "• <b>Список дел:</b> Позволяет быстро записывать задачи на день с установкой приоритетов (Высокий, Средний, Низкий). База хранится локально в <code>todo_tasks.json</code>.<br>"
                "• <b>Сценарии:</b> Раздел создания автоматических скриптов. Например, создание сценария «Рабочий день» (автозапуск почты, Telegram, браузера с нужными вкладками и очистка памяти)."
            ),
            (
                "features", "Возможности", "34, 197, 94",
                "📊 Каталог утилит и живые системные датчики в сайдбаре (CPU, GPU, RAM)",
                "<b>📊 Инструменты и мониторинг железа:</b><br>"
                "• <b>Живой сайдбар слева снизу:</b> В реальном времени отображает загрузку процессора (CPU %) и температуру, заполненность оперативной памяти (RAM %) и загрузку видеокарты (GPU %) с температурой чипа.<br>"
                "• <b>Утилиты:</b> Встроенный лаунчер сторонних утилит для геймеров и энтузиастов (BleachBit, Soundpad, MSI Afterburner, Cheat Engine и др.) с удобным централизованным запуском."
            ),

            # 4. Безопасность и архитектура (security)
            (
                "security", "Безопасность", "244, 63, 94",
                "🔒 Где хранятся мои пароли, токены и приватные переписки?",
                "<b>🔒 100% локальная приватность и изоляция на GitHub:</b><br>"
                "• <b>Персональная локальная папка:</b> Все учетные данные (Bot Token Discord, пароль приложения Gmail, мастер-пароль Telegram, API ключ Gemini) хранятся исключительно на компьютере каждого пользователя в локальной папке программы.<br>"
                "• <b>Безопасность для GitHub:</b> Конфиденциальные файлы конфигураций (<code>integrations_config.json</code>, <code>.env</code>, <code>*.session</code>) внесены в <code>.gitignore</code>. При клонировании репозитория с GitHub у каждого пользователя создается своя личная изолированная папка для ключей и паролей, и чужие данные никогда не попадут в общий доступ.<br>"
                "• <b>Никаких внешних серверов:</b> NoiraLimai работает локально на вашем компьютере, ваши пароли, переписки и токены принадлежат только вам."
            )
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
            if key == cat_key:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #6366f1;
                        border: 1px solid #818cf8;
                        border-radius: 6px;
                        color: #ffffff;
                        font-size: 11px;
                        font-weight: 700;
                        padding: 0 12px;
                    }
                """)
            else:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #141525;
                        border: 1px solid #282a44;
                        border-radius: 6px;
                        color: #94a3b8;
                        font-size: 11px;
                        font-weight: 600;
                        padding: 0 12px;
                    }
                    QPushButton:hover {
                        background-color: #1f2038;
                        border: 1px solid #6366f1;
                        color: #c084fc;
                    }
                """)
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
