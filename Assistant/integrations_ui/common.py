"""Общие SVG-иконки, воркеры верификации, JumpSlider и QSS-миксин раздела «Интеграции»."""

import sys
from pathlib import Path

from PySide6.QtWidgets import (
    QLabel,
    QFrame,
    QSlider,
    QStyle,
)
from PySide6.QtCore import Qt, Signal, QThread
from PySide6.QtGui import QPixmap
from PySide6.QtSvg import QSvgRenderer

from ui_theme import (
    SVG_EYE,
    SVG_EYE_OFF,
    SVG_HELP,
    SVG_REFRESH,
    SVG_TRASH,
    SVG_SEARCH,
    SVG_GLOBE,
    SVG_COPY,
    SVG_FOLDER_OPEN,
    SVG_PLAY,
    SVG_PAUSE,
    SVG_SKIP_FORWARD,
    SVG_X,
    SVG_USER,
    SVG_VOLUME,
    SVG_VOLUME_MUTE,
    SVG_BOLT,
    SVG_LIST,
    SVG_SETTINGS,
    SVG_SHIELD,
    SVG_LOCK,
    SVG_TERMINAL,
    SVG_MIC,
    SVG_PLUS,
    SVG_MUSIC,
    SVG_SPARKLES,
)
_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from shared.system_event_hub import emit_probe


SVG_INTEGRATIONS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/></svg>"""


SVG_TG_USER = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>"""


SVG_TG_BOT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="18" height="10" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4"/><line x1="8" y1="16" x2="8" y2="16"/><line x1="16" y1="16" x2="16" y2="16"/></svg>"""


SVG_GMAIL = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="20" height="16" x="2" y="4" rx="2"/><path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/></svg>"""


SVG_DISCORD = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6h0a14.5 14.5 0 0 0-4-1.5 9.6 9.6 0 0 0-.5 1.5 13.8 13.8 0 0 0-3 0 9.6 9.6 0 0 0-.5-1.5 14.5 14.5 0 0 0-4 1.5C3.5 10.5 3 15 3.5 18a15.8 15.8 0 0 0 4.8 2.5 11.5 11.5 0 0 0 1-1.6 9.3 9.3 0 0 1-1.6-.8l.4-.3c3.1 1.5 6.5 1.5 9.6 0l.4.3a9.3 9.3 0 0 1-1.6.8 11.5 11.5 0 0 0 1 1.6 15.8 15.8 0 0 0 4.8-2.5c.6-3.8 0-8.3-2.3-12Z"/><circle cx="9" cy="13" r="1"/><circle cx="15" cy="13" r="1"/></svg>"""


SVG_GEMINI = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/><path d="M5 3v4"/><path d="M3 5h4"/><path d="M19 17v4"/><path d="M17 19h4"/></svg>"""


SVG_CHECK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>"""


SVG_INFO = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>"""


SVG_KEY = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m21 2-2 2m-1.5 1.5L14 9l-1.5-1.5L11 9l-1.5-1.5L8 9l-1.5-1.5L2 12l5 5 1.5-1.5L10 14l1.5 1.5L13 14l1.5 1.5L16 14l4.5-4.5a3 3 0 0 0 0-4.24l-1-1Z"/></svg>"""


def render_svg_pixmap(svg_code: str, color: str = "#38bdf8", size: int = 22) -> QPixmap:
    from PySide6.QtGui import QPainter
    renderer = QSvgRenderer(
        svg_code.replace('stroke="currentColor"', f'stroke="{color}"')
        .replace('fill="currentColor"', f'fill="{color}"')
        .encode("utf-8")
    )
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return pixmap


class GeminiVerificationWorker(QThread):
    """Фоновый поток для реальной проверки работоспособности Gemini API Key без блокировки GUI."""
    result_ready = Signal(bool, str, str)  # (ok, message, normalized_state)

    def __init__(self, api_key: str, parent=None):
        super().__init__(parent)
        self.api_key = api_key.strip()

    def run(self):
        from app_helpers import probe_gemini_api_key

        emit_probe("Google Gemini API Key", "start", "Проверка валидности API-ключа", component="GeminiAPI")
        state, msg = probe_gemini_api_key(self.api_key)
        if state == "ready":
            emit_probe("Google Gemini API Key", "success", "Ключ проверен и активен", component="GeminiAPI")
            self.result_ready.emit(True, msg, "ready")
        else:
            emit_probe("Google Gemini API Key", "error", msg[:180], component="GeminiAPI")
            self.result_ready.emit(False, msg, state)


class GeminiWebWorker(QThread):
    """Фоновый поток для привязки или проверки сессии Google AI Pro (gemini.google.com)."""
    result_ready = Signal(bool, str, str, object)  # (ok, message, normalized_state, info_dict)

    def __init__(self, mode: str = "check", account_key: str = "custom", email: str = "", confirm_event=None, parent=None):
        super().__init__(parent)
        self.mode = mode
        self.account_key = account_key
        self.email = email
        self.confirm_event = confirm_event

    def run(self):
        from shared.gemini_web_bridge import global_gemini_web_bridge

        global_gemini_web_bridge.set_account(self.account_key, self.email)
        if self.mode == "login":
            emit_probe("Google AI Pro (Web)", "start", f"Открыто окно входа для аккаунта: {self.email or 'выбор вручную'}", component="GeminiWeb")
            ok, msg, info = global_gemini_web_bridge.open_login_window(email=self.email, confirm_event=self.confirm_event)
            state = "ready" if ok else "login_required"
            emit_probe("Google AI Pro (Web)", "success" if ok else "warning", msg[:180], component="GeminiWeb")
            self.result_ready.emit(ok, msg, state, info)
        else:
            emit_probe("Google AI Pro (Web)", "start", f"Проверка веб-сессии ({self.email or self.account_key})", component="GeminiWeb")
            state, msg, info = global_gemini_web_bridge.check_session_status_detailed()
            ok = state == "ready"
            emit_probe("Google AI Pro (Web)", "success" if ok else "warning", msg[:180], component="GeminiWeb")
            self.result_ready.emit(ok, msg, state, info)


class JumpSlider(QSlider):
    """
    Горизонтальный слайдер громкости с мгновенным переходом
    к координате клика и плавным отслеживанием перетаскивания.
    """
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            pos_x = int(event.position().x() if hasattr(event, "position") else event.x())
            val = QStyle.sliderValueFromPosition(
                self.minimum(),
                self.maximum(),
                pos_x,
                self.width()
            )
            self.setValue(val)
        super().mousePressEvent(event)


class IntegrationsStyleMixin:
    """Общие фабрики карточек и QSS-стили элементов раздела «Интеграции»."""

    def _build_card_frame(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("IntegrationCardFrame")
        frame.setProperty("variant", "card")
        frame.setStyleSheet("""
            #IntegrationCardFrame {
                background-color: #0B0B0E;
                border: 1px solid #18181D;
                border-radius: 12px;
            }
        """)
        return frame

    def _badge_style(self, kind: str = "muted") -> str:
        palette = {
            "success": ("rgba(16, 185, 129, 0.12)", "#10B981", "rgba(16, 185, 129, 0.30)"),
            "warning": ("rgba(245, 158, 11, 0.12)", "#F59E0B", "rgba(245, 158, 11, 0.30)"),
            "danger": ("rgba(239, 68, 68, 0.12)", "#EF4444", "rgba(239, 68, 68, 0.30)"),
            "info": ("rgba(139, 92, 246, 0.12)", "#A78BFA", "rgba(139, 92, 246, 0.30)"),
            "muted": ("rgba(113, 113, 122, 0.12)", "#A1A1AA", "#22222A"),
        }
        bg, fg, br = palette.get(kind, palette["muted"])
        return (
            f"background-color: {bg}; border: 1px solid {br}; border-radius: 6px; "
            f"color: {fg}; font-family: 'JetBrains Mono', 'Consolas', monospace; "
            f"font-size: 10px; font-weight: 700; letter-spacing: 0.5px; padding: 3px 10px;"
        )

    def _help_btn_style(self) -> str:
        return """
            QPushButton {
                background-color: #121217;
                border: 1px solid #22222A;
                border-radius: 8px;
            }
            QPushButton:hover {
                background-color: #18181E;
                border-color: #8B5CF6;
            }
        """

    def _build_dev_badge(self) -> QLabel:
        badge = QLabel("В РАЗРАБОТКЕ")
        badge.setStyleSheet(self._badge_style("warning"))
        return badge

    def _input_style(self) -> str:
        return """
            QLineEdit {
                background-color: #08080A;
                border: 1px solid #1E1E24;
                border-radius: 8px;
                padding: 6px 12px;
                color: #F4F4F5;
                font-size: 13px;
                font-weight: 400;
            }
            QLineEdit:hover {
                border: 1px solid #2E2E38;
            }
            QLineEdit:focus {
                border: 1px solid #8B5CF6;
            }
        """

    def _combo_style(self) -> str:
        return """
            QComboBox {
                background-color: #08080A;
                border: 1px solid #1E1E24;
                border-radius: 8px;
                padding: 6px 12px;
                color: #F4F4F5;
                font-size: 12px;
                font-weight: 500;
            }
            QComboBox:hover {
                border-color: #2E2E38;
            }
            QComboBox::drop-down {
                border: none;
                width: 24px;
            }
            QComboBox QAbstractItemView {
                background-color: #0B0B0E;
                border: 1px solid #22222A;
                border-radius: 8px;
                selection-background-color: #8B5CF6;
                selection-color: #FFFFFF;
                color: #F4F4F5;
                outline: none;
            }
        """

    def _primary_btn_style(self) -> str:
        return """
            QPushButton {
                background-color: #8B5CF6;
                border: none;
                border-radius: 8px;
                color: #FFFFFF;
                font-size: 12px;
                font-weight: 600;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: #7C3AED;
            }
            QPushButton:pressed {
                background-color: #6D28D9;
            }
        """

    def _secondary_btn_style(self) -> str:
        return """
            QPushButton {
                background-color: #121217;
                border: 1px solid #22222A;
                border-radius: 8px;
                color: #E4E4E7;
                font-size: 12px;
                font-weight: 500;
                padding: 0 12px;
            }
            QPushButton:hover {
                background-color: #18181E;
                border-color: #2E2E38;
                color: #FFFFFF;
            }
            QPushButton:pressed {
                background-color: #121217;
            }
        """

    def _ghost_btn_style(self) -> str:
        return """
            QPushButton {
                background-color: transparent;
                border: 1px solid transparent;
                border-radius: 8px;
                color: #A1A1AA;
                font-size: 12px;
                font-weight: 500;
                padding: 0 10px;
            }
            QPushButton:hover {
                background-color: #121217;
                border-color: #22222A;
                color: #F4F4F5;
            }
        """

    def _danger_btn_style(self) -> str:
        return """
            QPushButton {
                background-color: rgba(239, 68, 68, 0.12);
                border: 1px solid rgba(239, 68, 68, 0.25);
                border-radius: 8px;
                color: #EF4444;
                font-size: 11px;
                font-weight: 600;
                padding: 0 12px;
            }
            QPushButton:hover {
                background-color: rgba(239, 68, 68, 0.22);
                border-color: #EF4444;
                color: #FFFFFF;
            }
            QPushButton:disabled {
                border-color: rgba(239, 68, 68, 0.1);
                color: #52525B;
                background-color: transparent;
            }
        """

    def _purple_btn_style(self) -> str:
        return """
            QPushButton {
                background-color: rgba(139, 92, 246, 0.12);
                border: 1px solid rgba(139, 92, 246, 0.3);
                border-radius: 8px;
                color: #A78BFA;
                font-size: 11px;
                font-weight: 600;
                padding: 0 12px;
            }
            QPushButton:hover {
                background-color: #8B5CF6;
                color: #FFFFFF;
            }
        """

    def _eye_btn_style(self) -> str:
        return """
            QPushButton {
                background-color: #08080A;
                border: 1px solid #1E1E24;
                border-radius: 8px;
            }
            QPushButton:hover {
                background-color: #121217;
                border-color: #8B5CF6;
            }
        """

    def _checkbox_style(self) -> str:
        return """
            QCheckBox {
                color: #A1A1AA;
                font-size: 12px;
                font-weight: 500;
                spacing: 8px;
                background: transparent;
            }
            QCheckBox:hover {
                color: #F4F4F5;
            }
        """
