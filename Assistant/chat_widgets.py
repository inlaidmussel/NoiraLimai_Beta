"""
chat_widgets.py - Переиспользуемые UI-компоненты интерфейса, чата и анимаций.
Содержит: PulsingStatusDot, AnimatedStackedWidget, ToastNotification,
RenameComputerDialog, UserProfileDialog, ChatInputTextEdit, AIMessageCard,
UserMessageCard, TypingIndicatorCard, CustomTitleBar.
"""

from __future__ import annotations

import datetime
import math
import time

from PySide6 import QtCore, QtGui
from PySide6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QTimer,
    Qt,
    Signal,
)
from PySide6.QtGui import QBrush, QColor, QPainter
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app_helpers import load_env_gemini_key
from ui_theme import (
    SVG_BOT,
    SVG_INFO,
    SVG_MONITOR,
    SVG_USER,
    markdown_to_html,
    streaming_markdown_to_html,
    svg_to_pixmap,
)


class PulsingStatusDot(QWidget):
    """Pulsing green indicator dot with smooth 1.5s sine breathing glow."""

    def __init__(self, parent=None, size: int = 14, color: str = "#10B981"):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._color = QColor(color)
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start(40)

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def _on_tick(self):
        self._phase += 0.08
        if self._phase > 2 * math.pi:
            self._phase -= 2 * math.pi
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        h = self.height()
        cx = w / 2.0
        cy = h / 2.0

        pulse = 0.5 + 0.5 * math.sin(self._phase)
        halo_radius = 3.5 + pulse * 3.0
        halo_alpha = int(35 + pulse * 75)
        halo_color = QColor(self._color)
        halo_color.setAlpha(halo_alpha)
        painter.setBrush(QBrush(halo_color))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QtCore.QPointF(cx, cy), halo_radius, halo_radius)

        painter.setBrush(QBrush(self._color))
        painter.drawEllipse(QtCore.QPointF(cx, cy), 3.0, 3.0)
        painter.end()


class AnimatedStackedWidget(QStackedWidget):
    """
    Subclass of QStackedWidget with high-performance 60 FPS transitions:
    Gracefully handles rapid clicks without lag by cancelling previous animations
    and using crisp 140ms transitions with zero frame drops.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._anim_group = None
        self._last_switch_time = 0.0
        self._current_effect_widget = None

    def _cleanup_current_animation(self):
        if self._anim_group:
            try:
                self._anim_group.stop()
            except Exception:
                pass
            self._anim_group = None
        if self._current_effect_widget:
            try:
                self._current_effect_widget.setGraphicsEffect(None)
            except Exception:
                pass
            self._current_effect_widget = None

    def setCurrentIndexAnimated(self, index: int):
        if index == self.currentIndex():
            return
        next_w = self.widget(index)
        if not next_w:
            self.setCurrentIndex(index)
            return

        now = time.time()
        rapid_click = (now - self._last_switch_time) < 0.20
        self._last_switch_time = now

        if rapid_click:
            self._cleanup_current_animation()
            self.setCurrentIndex(index)
            return

        self._cleanup_current_animation()

        eff = QGraphicsOpacityEffect(next_w)
        next_w.setGraphicsEffect(eff)
        eff.setOpacity(0.15)
        self._current_effect_widget = next_w

        self.setCurrentIndex(index)
        next_w.show()

        anim_fade = QPropertyAnimation(eff, b"opacity", self)
        anim_fade.setDuration(140)
        anim_fade.setStartValue(0.15)
        anim_fade.setEndValue(1.0)
        anim_fade.setEasingCurve(QEasingCurve.Type.OutCubic)

        orig_pos = next_w.pos()
        anim_slide = QPropertyAnimation(next_w, b"pos", self)
        anim_slide.setDuration(150)
        anim_slide.setStartValue(QPoint(orig_pos.x(), orig_pos.y() + 8))
        anim_slide.setEndValue(orig_pos)
        anim_slide.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._anim_group = QParallelAnimationGroup(self)
        self._anim_group.addAnimation(anim_fade)
        self._anim_group.addAnimation(anim_slide)

        def on_finished():
            try:
                if self._current_effect_widget == next_w:
                    next_w.setGraphicsEffect(None)
                    next_w.move(orig_pos)
                    self._current_effect_widget = None
            except Exception:
                pass
            self._anim_group = None

        self._anim_group.finished.connect(on_finished)
        self._anim_group.start()


class ToastNotification(QFrame):
    """Floating translucent badge that fades in, stays, and fades out."""

    def __init__(self, parent: QWidget, title: str, message: str, icon_svg: str = SVG_INFO):
        super().__init__(parent)
        self.setObjectName("ToastFrame")
        self.setWindowFlags(Qt.SubWindow | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)

        self.setStyleSheet("""
            #ToastFrame {
                background-color: #080808;
                border: 1.5px solid #3b82f6;
                border-radius: 10px;
            }
            #ToastTitle {
                color: #60a5fa;
                font-weight: 700;
                font-size: 12px;
                background: transparent;
                border: none;
            }
            #ToastMsg {
                color: #f1f5f9;
                font-size: 12px;
                background: transparent;
                border: none;
            }
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 16, 10)
        layout.setSpacing(12)

        icon_label = QLabel()
        icon_label.setPixmap(svg_to_pixmap(icon_svg, "#60a5fa", 22))
        icon_label.setStyleSheet("background: transparent; border: none;")
        layout.addWidget(icon_label)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)

        title_label = QLabel(title)
        title_label.setObjectName("ToastTitle")
        text_layout.addWidget(title_label)

        msg_label = QLabel(message)
        msg_label.setObjectName("ToastMsg")
        msg_label.setWordWrap(True)
        text_layout.addWidget(msg_label)

        layout.addLayout(text_layout)

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setColor(QtGui.QColor(0, 0, 0, 180))
        shadow.setOffset(0, 6)
        self.setGraphicsEffect(shadow)

        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self.close)

    def show_toast(self, duration_ms: int = 2800):
        if not self.parent():
            return
        parent_rect = self.parent().rect()
        self.adjustSize()
        w = max(self.width(), 320)
        h = self.height()
        x = parent_rect.width() - w - 24
        y = 74
        self.setGeometry(x, y, w, h)
        self.show()
        self.raise_()
        self.hide_timer.start(duration_ms)


class RenameComputerDialog(QDialog):
    name_changed = Signal(str)

    def __init__(self, current_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Имя компьютера")
        self.setFixedSize(400, 210)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setAttribute(Qt.WA_DeleteOnClose)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        header_layout = QHBoxLayout()
        header_layout.setSpacing(8)
        header_icon = QLabel()
        header_icon.setPixmap(svg_to_pixmap(SVG_MONITOR, "#60a5fa", 18))
        header_icon.setStyleSheet("background: transparent; border: none;")
        header_text = QLabel("Переименование компьютера")
        header_text.setStyleSheet("color: #ffffff; font-size: 15px; font-weight: 700; background: transparent;")
        header_layout.addWidget(header_icon)
        header_layout.addWidget(header_text)
        header_layout.addStretch()
        layout.addLayout(header_layout)

        desc = QLabel("Введите новое отображаемое имя для вашего ПК в ассистенте:")
        desc.setStyleSheet("color: #94a3b8; font-size: 12px; background: transparent;")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        self.input_edit = QLineEdit(current_name)
        self.input_edit.setProperty("class", "dialog-input")
        self.input_edit.setPlaceholderText("Например: PC-SUPERVISOR")
        layout.addWidget(self.input_edit)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        cancel_btn = QPushButton("Отмена")
        cancel_btn.setProperty("class", "dialog-cancel-btn")
        cancel_btn.setCursor(Qt.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(cancel_btn)

        save_btn = QPushButton("Сохранить")
        save_btn.setProperty("class", "dialog-save-btn")
        save_btn.setCursor(Qt.PointingHandCursor)
        save_btn.clicked.connect(self._on_save)
        btn_layout.addWidget(save_btn)

        layout.addLayout(btn_layout)

    def _on_save(self):
        new_name = self.input_edit.text().strip()
        if new_name:
            self.name_changed.emit(new_name)
            self.accept()


class UserProfileDialog(QDialog):
    def __init__(self, user_name: str, computer_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Профиль пользователя")
        self.setFixedSize(420, 320)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 20)
        layout.setSpacing(16)

        header_layout = QHBoxLayout()
        header_layout.setSpacing(12)
        avatar = QLabel()
        avatar.setPixmap(svg_to_pixmap(SVG_USER, "#ffffff", 24))
        avatar.setStyleSheet("""
            background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #2563eb, stop:1 #3b82f6);
            border-radius: 24px;
        """)
        avatar.setFixedSize(48, 48)
        avatar.setAlignment(Qt.AlignCenter)
        header_layout.addWidget(avatar)

        title_vbox = QVBoxLayout()
        title_vbox.setSpacing(2)
        name_lbl = QLabel(user_name)
        name_lbl.setStyleSheet("color: #ffffff; font-size: 16px; font-weight: 700; background: transparent;")
        role_lbl = QLabel("Администратор системы • В сети")
        role_lbl.setStyleSheet("color: #10b981; font-size: 11px; font-weight: 600; background: transparent;")
        title_vbox.addWidget(name_lbl)
        title_vbox.addWidget(role_lbl)
        header_layout.addLayout(title_vbox)
        header_layout.addStretch()
        layout.addLayout(header_layout)

        info_card = QFrame()
        info_card.setObjectName("ProfileInfoCard")
        info_card.setStyleSheet("""
            #ProfileInfoCard {
                background-color: #050505;
                border: 1px solid #141414;
                border-radius: 8px;
            }
            QLabel.profile-label-key {
                color: #64748b;
                font-size: 12px;
                background: transparent;
                border: none;
            }
            QLabel.profile-label-val {
                color: #f1f5f9;
                font-size: 12px;
                font-weight: 600;
                background: transparent;
                border: none;
            }
        """)
        card_layout = QVBoxLayout(info_card)
        card_layout.setContentsMargins(14, 12, 14, 12)
        card_layout.setSpacing(8)

        grid = QGridLayout()
        grid.setVerticalSpacing(8)
        grid.setHorizontalSpacing(12)

        def add_row(row, k, v):
            lbl_k = QLabel(k)
            lbl_k.setProperty("class", "profile-label-key")
            lbl_v = QLabel(v)
            lbl_v.setProperty("class", "profile-label-val")
            grid.addWidget(lbl_k, row, 0)
            grid.addWidget(lbl_v, row, 1)

        add_row(0, "Компьютер:", computer_name)
        add_row(1, "Тип сессии:", "Локальная / Интерактивная")
        api_status = "Gemini Flash (Подключен)" if load_env_gemini_key() else "Локальный AI движок"
        add_row(2, "ИИ-модель:", api_status)
        add_row(3, "Статус доступа:", "Полный доступ (Администратор)")

        card_layout.addLayout(grid)
        layout.addWidget(info_card)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        close_btn = QPushButton("Закрыть")
        close_btn.setProperty("class", "dialog-save-btn")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)


class ChatInputTextEdit(QPlainTextEdit):
    send_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setPlaceholderText("Введите сообщение или команду для ПК...")
        self.setMaximumHeight(85)
        self.setMinimumHeight(48)
        self.setObjectName("ChatInput")

    def keyPressEvent(self, event: QtGui.QKeyEvent):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if event.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier):
                super().keyPressEvent(event)
            else:
                self.send_requested.emit()
                event.accept()
        elif event.modifiers() & Qt.ControlModifier:
            k = event.key()
            t = event.text().lower()
            if k in (Qt.Key_V, Qt.Key_M) or t in ("\x16", "v", "м"):
                self.paste()
                event.accept()
            elif k in (Qt.Key_C, Qt.Key_S) or t in ("\x03", "c", "с"):
                self.copy()
                event.accept()
            elif k in (Qt.Key_A, Qt.Key_F) or t in ("\x01", "a", "ф"):
                self.selectAll()
                event.accept()
            elif k in (Qt.Key_X,) or t in ("\x18", "x", "ч"):
                self.cut()
                event.accept()
            else:
                super().keyPressEvent(event)
        else:
            super().keyPressEvent(event)


class AIMessageCard(QWidget):
    """Left-aligned AI response bubble with 60 FPS decoupled token buffer and smooth streaming typewriter reveal."""

    text_step_updated = Signal()

    def __init__(self, text: str = "", timestamp: str = None, intent: str = "OFFLINE", is_streaming: bool = False, parent=None):
        super().__init__(parent)
        if not timestamp:
            timestamp = datetime.datetime.now().strftime("%H:%M")

        self._pending_buffer: str = ""
        self._displayed_text: str = ""
        self._is_streaming: bool = is_streaming
        self._backend_finished: bool = not is_streaming
        self._intent: str = intent

        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(0, 4, 0, 4)
        main_layout.setSpacing(12)
        main_layout.setAlignment(Qt.AlignLeft | Qt.AlignTop)

        is_gemini = intent in ("GEMINI_RESPONSE", "STREAMING")
        icon_color = "#A78BFA" if is_gemini else "#34D399"
        avatar_border = "#7C3AED" if is_gemini else "rgba(16, 185, 129, 0.4)"

        self.avatar = QLabel()
        self.avatar.setFixedSize(36, 36)
        self.avatar.setAlignment(Qt.AlignCenter)
        self.avatar.setPixmap(svg_to_pixmap(SVG_BOT, icon_color, 20))
        self.avatar.setStyleSheet(f"""
            background: #12141E;
            border: 1px solid {avatar_border};
            border-radius: 18px;
        """)
        main_layout.addWidget(self.avatar, alignment=Qt.AlignTop)

        self.bubble = QFrame()
        self.bubble.setObjectName("AIBubbleFrame")
        self.bubble.setMaximumWidth(800)
        self.bubble.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.bubble.setStyleSheet("""
            #AIBubbleFrame {
                background-color: #12141E;
                border: 1px solid rgba(255, 255, 255, 0.06);
                border-top-left-radius: 4px;
                border-top-right-radius: 14px;
                border-bottom-left-radius: 14px;
                border-bottom-right-radius: 14px;
            }
        """)
        bubble_layout = QVBoxLayout(self.bubble)
        bubble_layout.setContentsMargins(14, 10, 14, 12)
        bubble_layout.setSpacing(6)

        header_layout = QHBoxLayout()
        header_layout.setSpacing(8)
        self.name_lbl = QLabel("NoiraLimai")
        name_color = "#A78BFA" if is_gemini else "#E5E7EB"
        self.name_lbl.setStyleSheet(f"color: {name_color}; font-weight: 700; font-size: 11px; background: transparent;")

        badge_text = "✨ Gemini AI" if is_gemini else "Встроенный ИИ"
        badge_style = (
            "color: #C084FC; background-color: rgba(124, 58, 237, 0.16); border: 1px solid rgba(124, 58, 237, 0.35); border-radius: 4px; padding: 2px 7px; font-size: 9px; font-weight: 700;"
            if is_gemini
            else "color: #94A3B8; background-color: #191C29; border: 1px solid rgba(255, 255, 255, 0.06); border-radius: 4px; padding: 2px 6px; font-size: 9px;"
        )
        self.badge_lbl = QLabel(badge_text)
        self.badge_lbl.setStyleSheet(badge_style)
        self.time_lbl = QLabel(timestamp)
        self.time_lbl.setStyleSheet("color: #6B7280; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 10px; background: transparent;")

        header_layout.addWidget(self.name_lbl)
        header_layout.addWidget(self.badge_lbl)
        header_layout.addStretch()
        header_layout.addWidget(self.time_lbl)
        bubble_layout.addLayout(header_layout)

        self.content_lbl = QLabel()
        self.content_lbl.setTextFormat(Qt.RichText)
        self.content_lbl.setStyleSheet("color: #F1F5F9; font-size: 13px; line-height: 1.45; background: transparent;")
        self.content_lbl.setWordWrap(True)
        self.content_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        bubble_layout.addWidget(self.content_lbl)

        main_layout.addWidget(self.bubble)
        main_layout.addStretch(1)

        self._flow_timer = QTimer(self)
        self._flow_timer.setInterval(16)
        self._flow_timer.timeout.connect(self._on_flow_tick)

        if text:
            if is_streaming:
                self.append_chunk(text)
            else:
                self._displayed_text = text
                self.content_lbl.setText(markdown_to_html(text))

    def append_chunk(self, chunk: str):
        if not chunk:
            return
        self._is_streaming = True
        self._pending_buffer += chunk
        if not self._flow_timer.isActive():
            self._flow_timer.start()

    def mark_stream_finished(self):
        self._backend_finished = True
        if not self._pending_buffer:
            self._is_streaming = False
            self._flow_timer.stop()
            self.content_lbl.setText(markdown_to_html(self._displayed_text))

    def _on_flow_tick(self):
        if self._pending_buffer:
            buf_len = len(self._pending_buffer)
            if buf_len > 120:
                step = 5
            elif buf_len > 40:
                step = 3
            else:
                step = 2
            step = min(step, buf_len)
            pop_chars = self._pending_buffer[:step]
            self._pending_buffer = self._pending_buffer[step:]
            self._displayed_text += pop_chars
            show_cursor = self._is_streaming and (not self._backend_finished or bool(self._pending_buffer))
            html = streaming_markdown_to_html(self._displayed_text, is_streaming=show_cursor)
            self.content_lbl.setText(html)
            self.text_step_updated.emit()
        else:
            if self._backend_finished:
                self._is_streaming = False
                self._flow_timer.stop()
                self.content_lbl.setText(markdown_to_html(self._displayed_text))
                self.text_step_updated.emit()

    def update_intent(self, intent: str):
        self._intent = intent
        is_gemini = intent == "GEMINI_RESPONSE"
        icon_color = "#A78BFA" if is_gemini else "#34D399"
        avatar_border = "#7C3AED" if is_gemini else "rgba(16, 185, 129, 0.4)"
        self.avatar.setPixmap(svg_to_pixmap(SVG_BOT, icon_color, 20))
        self.avatar.setStyleSheet(f"""
            background: #12141E;
            border: 1px solid {avatar_border};
            border-radius: 18px;
        """)
        name_color = "#A78BFA" if is_gemini else "#E5E7EB"
        self.name_lbl.setStyleSheet(f"color: {name_color}; font-weight: 700; font-size: 11px; background: transparent;")
        badge_text = "✨ Gemini AI" if is_gemini else "Встроенный ИИ"
        badge_style = (
            "color: #C084FC; background-color: rgba(124, 58, 237, 0.16); border: 1px solid rgba(124, 58, 237, 0.35); border-radius: 4px; padding: 2px 7px; font-size: 9px; font-weight: 700;"
            if is_gemini
            else "color: #94A3B8; background-color: #191C29; border: 1px solid rgba(255, 255, 255, 0.06); border-radius: 4px; padding: 2px 6px; font-size: 9px;"
        )
        self.badge_lbl.setText(badge_text)
        self.badge_lbl.setStyleSheet(badge_style)


class UserMessageCard(QWidget):
    """Right-aligned User query bubble (Comfortable reading width up to 750px)."""

    def __init__(self, text: str, timestamp: str = None, parent=None):
        super().__init__(parent)
        if not timestamp:
            timestamp = datetime.datetime.now().strftime("%H:%M")

        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(0, 4, 0, 4)
        main_layout.setSpacing(12)
        main_layout.setAlignment(Qt.AlignRight | Qt.AlignTop)

        main_layout.addStretch(1)

        bubble = QFrame()
        bubble.setObjectName("UserBubbleFrame")
        bubble.setMaximumWidth(750)
        bubble.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        bubble.setStyleSheet("""
            #UserBubbleFrame {
                background-color: #7C3AED;
                border: 1px solid #8B5CF6;
                border-top-left-radius: 14px;
                border-top-right-radius: 4px;
                border-bottom-left-radius: 14px;
                border-bottom-right-radius: 14px;
            }
        """)
        bubble_layout = QVBoxLayout(bubble)
        bubble_layout.setContentsMargins(14, 10, 14, 10)
        bubble_layout.setSpacing(4)

        header_layout = QHBoxLayout()
        header_layout.setSpacing(8)
        time_lbl = QLabel(timestamp)
        time_lbl.setStyleSheet("color: #DDD6FE; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 10px; background: transparent;")
        name_lbl = QLabel("Вы")
        name_lbl.setStyleSheet("color: #FFFFFF; font-weight: 700; font-size: 11px; background: transparent;")

        header_layout.addWidget(time_lbl)
        header_layout.addStretch()
        header_layout.addWidget(name_lbl)
        bubble_layout.addLayout(header_layout)

        content_lbl = QLabel(text)
        content_lbl.setStyleSheet("color: #FFFFFF; font-size: 13px; line-height: 1.4; background: transparent;")
        content_lbl.setWordWrap(True)
        content_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        bubble_layout.addWidget(content_lbl)

        main_layout.addWidget(bubble)

        avatar = QLabel()
        avatar.setFixedSize(36, 36)
        avatar.setAlignment(Qt.AlignCenter)
        avatar.setPixmap(svg_to_pixmap(SVG_USER, "#94a3b8", 18))
        avatar.setStyleSheet("""
            background: #0f0f0f;
            border: 1px solid #3b82f6;
            border-radius: 18px;
        """)
        main_layout.addWidget(avatar, alignment=Qt.AlignTop)


class TypingIndicatorCard(QWidget):
    """Pulsing indicator shown while AI is thinking."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignLeft)

        avatar = QLabel()
        avatar.setFixedSize(32, 32)
        avatar.setAlignment(Qt.AlignCenter)
        avatar.setPixmap(svg_to_pixmap(SVG_BOT, "#60a5fa", 16))
        avatar.setStyleSheet("""
            background: #0f0f0f;
            border: 1px solid #3b82f6;
            border-radius: 16px;
        """)
        layout.addWidget(avatar)

        bubble = QFrame()
        bubble.setStyleSheet("""
            background-color: #080808;
            border: 1px solid #171717;
            border-radius: 12px;
            padding: 6px 14px;
        """)
        b_layout = QHBoxLayout(bubble)
        b_layout.setContentsMargins(8, 4, 8, 4)

        self.label = QLabel("NoiraLimai думает • • •")
        self.label.setStyleSheet("color: #94a3b8; font-size: 11px; font-style: italic; background: transparent;")
        b_layout.addWidget(self.label)
        layout.addWidget(bubble)
        layout.addStretch(1)


class CustomTitleBar(QWidget):
    def __init__(self, parent: QMainWindow):
        super().__init__(parent)
        self.parent_window = parent
        self.setObjectName("CustomTitleBar")
        self.setFixedHeight(34)
        self._drag_pos = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addStretch()

        self.min_btn = QPushButton("—")
        self.min_btn.setProperty("class", "titlebar-btn")
        self.min_btn.setCursor(Qt.PointingHandCursor)
        self.min_btn.clicked.connect(self.parent_window.showMinimized)
        layout.addWidget(self.min_btn)

        self.max_btn = QPushButton("□")
        self.max_btn.setProperty("class", "titlebar-btn")
        self.max_btn.setCursor(Qt.PointingHandCursor)
        self.max_btn.clicked.connect(self._toggle_maximize)
        layout.addWidget(self.max_btn)

        self.close_btn = QPushButton("✕")
        self.close_btn.setProperty("class", "titlebar-close-btn")
        self.close_btn.setCursor(Qt.PointingHandCursor)
        self.close_btn.clicked.connect(self.parent_window.close)
        layout.addWidget(self.close_btn)

    def _toggle_maximize(self):
        if self.parent_window.isMaximized():
            self.parent_window.showNormal()
            self.max_btn.setText("□")
        else:
            self.parent_window.showMaximized()
            self.max_btn.setText("❐")

    def mousePressEvent(self, event: QtGui.QMouseEvent):
        if event.button() == Qt.LeftButton:
            pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
            self._drag_pos = pos - self.parent_window.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: QtGui.QMouseEvent):
        if self._drag_pos and (event.buttons() & Qt.LeftButton):
            if not self.parent_window.isMaximized():
                pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
                self.parent_window.move(pos - self._drag_pos)
                event.accept()

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent):
        self._drag_pos = None

    def mouseDoubleClickEvent(self, event: QtGui.QMouseEvent):
        if event.button() == Qt.LeftButton:
            self._toggle_maximize()
            event.accept()
