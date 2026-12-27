"""
chat_widgets.py - Переиспользуемые UI-компоненты интерфейса, чата и анимаций (DESIGN_SYSTEM.md).
Содержит: PulsingStatusDot, AnimatedStackedWidget, ToastNotification,
RenameComputerDialog, UserProfileDialog, ChatInputTextEdit, AIMessageCard,
UserMessageCard, TypingIndicatorCard, CustomTitleBar, NoiraCoreWidget,
QuickActionSpotlightCard, ChatEmptyStateWidget, NLBadgeEmblem, BuildCreditsPopup.
"""

from __future__ import annotations

import datetime
import math
import os
import random
import shutil
import subprocess
import time
from pathlib import Path
from typing import List, Optional, Tuple

from PySide6 import QtCore, QtGui
from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QMimeData,
    QParallelAnimationGroup,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    QTimer,
    QUrl,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget
    _HAS_QT_MULTIMEDIA = True
except Exception:
    QAudioOutput = None
    QMediaPlayer = None
    QVideoWidget = None
    _HAS_QT_MULTIMEDIA = False

from app_helpers import load_env_gemini_key
from ui_theme import (
    SVG_ACTIVITY,
    SVG_ARROW_RIGHT,
    SVG_BOT,
    SVG_CHECK,
    SVG_COPY,
    SVG_CPU,
    SVG_DOWNLOAD,
    SVG_EXTERNAL_LINK,
    SVG_FOLDER,
    SVG_GLOBE,
    SVG_IMAGE,
    SVG_INFO,
    SVG_MAXIMIZE,
    SVG_MINIMIZE,
    SVG_MONITOR,
    SVG_MUSIC,
    SVG_PAUSE,
    SVG_PLAY,
    SVG_RAM,
    SVG_RESTORE,
    SVG_SCENARIOS,
    SVG_SPARKLES,
    SVG_USER,
    SVG_VIDEO,
    SVG_VOLUME,
    SVG_VOLUME_MUTE,
    SVG_X,
    create_svg_icon,
    markdown_to_html,
    streaming_markdown_to_html,
    svg_to_pixmap,
)


class PulsingStatusDot(QWidget):
    """Pulsing indicator dot with smooth sine breathing glow."""

    def __init__(self, parent=None, size: int = 12, color: str = "#10B981"):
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
        halo_radius = 3.0 + pulse * 2.5
        halo_alpha = int(35 + pulse * 70)
        halo_color = QColor(self._color)
        halo_color.setAlpha(halo_alpha)
        painter.setBrush(QBrush(halo_color))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(cx, cy), halo_radius, halo_radius)

        painter.setBrush(QBrush(self._color))
        painter.drawEllipse(QPointF(cx, cy), 3.0, 3.0)
        painter.end()


class AnimatedStackedWidget(QStackedWidget):
    """
    Subclass of QStackedWidget with 60 FPS transitions:
    160ms OutCubic combined opacity fade (0.0 -> 1.0) + subtle 8px vertical slide.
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
        rapid_click = (now - self._last_switch_time) < 0.18
        self._last_switch_time = now

        if rapid_click or not self.isVisible():
            self._cleanup_current_animation()
            self.setCurrentIndex(index)
            return

        self._cleanup_current_animation()

        # Избегаем конфликта QGraphicsOpacityEffect с вложенными 60 FPS QPainter-холстами
        has_live_painter = (
            next_w.findChild(QWidget, "WaveVisualizerCanvas") is not None
            or next_w.findChild(QWidget, "ChatEmptyStateWidget") is not None
            or isinstance(next_w, ChatEmptyStateWidget)
        )
        orig_pos = next_w.pos()
        self._anim_group = QParallelAnimationGroup(self)

        if not has_live_painter:
            eff = QGraphicsOpacityEffect(next_w)
            next_w.setGraphicsEffect(eff)
            eff.setOpacity(0.0)
            self._current_effect_widget = next_w
            anim_fade = QPropertyAnimation(eff, b"opacity", self)
            anim_fade.setDuration(160)
            anim_fade.setStartValue(0.0)
            anim_fade.setEndValue(1.0)
            anim_fade.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._anim_group.addAnimation(anim_fade)

        self.setCurrentIndex(index)
        next_w.show()

        anim_slide = QPropertyAnimation(next_w, b"pos", self)
        anim_slide.setDuration(160)
        anim_slide.setStartValue(QPoint(orig_pos.x(), orig_pos.y() + 8))
        anim_slide.setEndValue(orig_pos)
        anim_slide.setEasingCurve(QEasingCurve.Type.OutCubic)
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
    """Minimalist OLED-black floating notification toast."""

    def __init__(self, parent: QWidget, title: str, message: str, icon_svg: str = SVG_INFO, accent_hex: str = "#8B5CF6"):
        super().__init__(parent)
        self.setObjectName("ToastFrame")
        self.setWindowFlags(Qt.SubWindow | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)

        self.setStyleSheet(f"""
            #ToastFrame {{
                background-color: #0B0B0E;
                border: 1px solid {accent_hex};
                border-radius: 10px;
            }}
            #ToastTitle {{
                color: #F4F4F5;
                font-weight: 600;
                font-size: 12px;
                background: transparent;
                border: none;
            }}
            #ToastMsg {{
                color: #A1A1AA;
                font-size: 12px;
                background: transparent;
                border: none;
            }}
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 16, 10)
        layout.setSpacing(10)

        icon_label = QLabel()
        icon_label.setFixedSize(20, 20)
        icon_label.setAlignment(Qt.AlignCenter)
        icon_label.setPixmap(svg_to_pixmap(icon_svg, accent_hex, 18))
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

        layout.addLayout(text_layout, 1)

        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self.close)

    def show_toast(self, duration_ms: int = 2800):
        if not self.parent():
            return
        parent_rect = self.parent().rect()
        self.setMaximumWidth(360)
        self.adjustSize()
        w = min(max(self.width(), 280), 360)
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
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        header_layout = QHBoxLayout()
        header_layout.setSpacing(8)
        header_icon = QLabel()
        header_icon.setPixmap(svg_to_pixmap(SVG_MONITOR, "#8B5CF6", 18))
        header_icon.setStyleSheet("background: transparent; border: none;")
        header_text = QLabel("Переименование компьютера")
        header_text.setProperty("role", "h2")
        header_text.setStyleSheet("color: #F4F4F5; font-size: 15px; font-weight: 600; background: transparent;")
        header_layout.addWidget(header_icon)
        header_layout.addWidget(header_text)
        header_layout.addStretch()
        layout.addLayout(header_layout)

        desc = QLabel("Введите новое отображаемое имя для вашего ПК в ассистенте:")
        desc.setStyleSheet("color: #A1A1AA; font-size: 12px; background: transparent;")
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
        cancel_btn.setProperty("variant", "ghost")
        cancel_btn.setCursor(Qt.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(cancel_btn)

        save_btn = QPushButton("Сохранить")
        save_btn.setProperty("class", "dialog-save-btn")
        save_btn.setProperty("variant", "primary")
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
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)

        header_layout = QHBoxLayout()
        header_layout.setSpacing(12)
        avatar = QLabel()
        avatar.setPixmap(svg_to_pixmap(SVG_USER, "#8B5CF6", 22))
        avatar.setStyleSheet(
            "background-color: #0B0B0E; border: 1px solid #272730; border-radius: 22px;"
        )
        avatar.setFixedSize(44, 44)
        avatar.setAlignment(Qt.AlignCenter)
        header_layout.addWidget(avatar)

        title_vbox = QVBoxLayout()
        title_vbox.setSpacing(2)
        name_lbl = QLabel(user_name)
        name_lbl.setStyleSheet("color: #F4F4F5; font-size: 16px; font-weight: 600; background: transparent;")
        role_lbl = QLabel("Администратор системы • В сети")
        role_lbl.setStyleSheet("color: #10B981; font-size: 11px; font-weight: 500; background: transparent;")
        title_vbox.addWidget(name_lbl)
        title_vbox.addWidget(role_lbl)
        header_layout.addLayout(title_vbox)
        header_layout.addStretch()
        layout.addLayout(header_layout)

        info_card = QFrame()
        info_card.setObjectName("ProfileInfoCard")
        info_card.setProperty("variant", "card")
        card_layout = QVBoxLayout(info_card)
        card_layout.setContentsMargins(14, 12, 14, 12)
        card_layout.setSpacing(8)

        grid = QGridLayout()
        grid.setVerticalSpacing(8)
        grid.setHorizontalSpacing(12)

        def add_row(row, k, v):
            lbl_k = QLabel(k)
            lbl_k.setStyleSheet("color: #71717A; font-size: 12px; background: transparent;")
            lbl_v = QLabel(v)
            lbl_v.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 600; background: transparent;")
            grid.addWidget(lbl_k, row, 0)
            grid.addWidget(lbl_v, row, 1)

        add_row(0, "Компьютер:", computer_name)
        add_row(1, "Тип сессии:", "Локальная / Интерактивная")
        api_status = "Gemini API (Подключён)" if load_env_gemini_key() else "Локальный AI движок"
        add_row(2, "ИИ-модель:", api_status)
        add_row(3, "Статус доступа:", "Полный доступ (Администратор)")

        card_layout.addLayout(grid)
        layout.addWidget(info_card)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        close_btn = QPushButton("Закрыть")
        close_btn.setProperty("class", "dialog-save-btn")
        close_btn.setProperty("variant", "primary")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)


class ChatInputTextEdit(QPlainTextEdit):
    send_requested = Signal()
    focus_changed = Signal(bool)
    image_pasted = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setPlaceholderText("Введите сообщение или команду для ПК...")
        self.setMaximumHeight(84)
        self.setMinimumHeight(40)
        self.setObjectName("ChatInput")

    def _try_save_clipboard_image(self, source) -> Optional[str]:
        if source is None or not source.hasImage():
            return None
        try:
            import tempfile
            img = source.imageData()
            qimg = None
            if isinstance(img, QtGui.QImage):
                qimg = img
            elif isinstance(img, QtGui.QPixmap):
                qimg = img.toImage()
            if qimg is None or qimg.isNull():
                return None
            out_dir = Path(tempfile.gettempdir()) / "noira_chat_paste"
            out_dir.mkdir(parents=True, exist_ok=True)
            out_path = out_dir / f"paste_{int(time.time() * 1000)}.png"
            if qimg.save(str(out_path), "PNG"):
                return str(out_path)
        except Exception:
            return None
        return None

    def insertFromMimeData(self, source) -> None:
        saved = self._try_save_clipboard_image(source)
        if saved:
            self.image_pasted.emit(saved)
            return
        super().insertFromMimeData(source)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focus_changed.emit(True)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.focus_changed.emit(False)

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


_VIDEO_SUFFIXES = {".mp4", ".webm", ".mov", ".mkv", ".avi"}


def _is_video_file(media_path: str) -> bool:
    return Path(media_path or "").suffix.lower() in _VIDEO_SUFFIXES


def _copy_image_file_to_clipboard(media_path: str) -> bool:
    """Копирует картинку (QPixmap) или видеофайл (QMimeData URL) в буфер обмена Windows для Ctrl+V."""
    p = Path(media_path or "")
    if not p.exists():
        return False
    try:
        from PySide6.QtWidgets import QApplication
        cb = QApplication.clipboard()
        if _is_video_file(str(p)):
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(p.resolve()))])
            cb.setMimeData(mime)
            return True
        pm = QPixmap(str(p))
        if pm.isNull():
            return False
        cb.setPixmap(pm)
        return True
    except Exception:
        return False


def _save_image_file_as(parent: QWidget, media_path: str) -> Optional[str]:
    """Открывает диалог «Сохранить как» и сохраняет полную картинку или видео в выбранную папку."""
    src = Path(media_path or "")
    if not src.exists():
        return None
    downloads_dir = Path.home() / "Downloads"
    default_dir = downloads_dir if downloads_dir.exists() else Path.home()
    suggested = str(default_dir / src.name)
    is_vid = _is_video_file(str(src))
    title = "Сохранить видео" if is_vid else "Сохранить изображение"
    flt = (
        "MP4 видео (*.mp4);;Все файлы (*.*)"
        if is_vid
        else "PNG изображение (*.png);;JPEG изображение (*.jpg *.jpeg);;Все файлы (*.*)"
    )
    dst_str, _ = QFileDialog.getSaveFileName(parent, title, suggested, flt)
    if not dst_str:
        return None
    dst = Path(dst_str)
    if not is_vid and dst.suffix.lower() in (".jpg", ".jpeg"):
        pm = QPixmap(str(src))
        if not pm.isNull() and pm.save(str(dst), "JPEG", 95):
            return str(dst)
    shutil.copy2(str(src), str(dst))
    return str(dst)


class FullVideoViewerDialog(QDialog):
    """Модальный плеер для сгенерированного видео со звуком, перемоткой и кнопками Скачать / Копировать."""

    def __init__(self, media_path: str, parent: QWidget = None):
        super().__init__(parent)
        self._media_path = str(media_path)
        self.setWindowTitle("Просмотр видео — NoiraLimai")
        self.resize(960, 680)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(12)

        self._player = None
        self._audio = None
        self._slider = None
        self._time_lbl = QLabel("0:00 / 0:00")
        self._time_lbl.setProperty("role", "mono")

        if _HAS_QT_MULTIMEDIA:
            self._video_widget = QVideoWidget()
            self._video_widget.setStyleSheet("background-color: #000000; border-radius: 10px;")
            lay.addWidget(self._video_widget, 1)

            self._audio = QAudioOutput(self)
            self._audio.setVolume(0.9)
            self._player = QMediaPlayer(self)
            self._player.setAudioOutput(self._audio)
            self._player.setVideoOutput(self._video_widget)
            self._player.setSource(QUrl.fromLocalFile(str(Path(self._media_path).resolve())))
            self._player.setLoops(QMediaPlayer.Loops.Infinite)

            ctrl_row = QHBoxLayout()
            ctrl_row.setSpacing(8)
            self._play_btn = QPushButton(" Пауза")
            self._play_btn.setProperty("variant", "secondary")
            self._play_btn.setIcon(create_svg_icon(SVG_PAUSE, "#E4E4E7", "#FFFFFF", 14))
            self._play_btn.setIconSize(QSize(14, 14))
            self._play_btn.setCursor(Qt.PointingHandCursor)
            self._play_btn.clicked.connect(self._toggle_play)
            ctrl_row.addWidget(self._play_btn)

            self._slider = QSlider(Qt.Horizontal)
            self._slider.setRange(0, 0)
            self._slider.sliderMoved.connect(self._player.setPosition)
            ctrl_row.addWidget(self._slider, 1)
            ctrl_row.addWidget(self._time_lbl)

            self._mute_btn = QPushButton()
            self._mute_btn.setProperty("variant", "secondary")
            self._mute_btn.setFixedWidth(36)
            self._mute_btn.setIcon(create_svg_icon(SVG_VOLUME, "#E4E4E7", "#FFFFFF", 14))
            self._mute_btn.setIconSize(QSize(14, 14))
            self._mute_btn.setCursor(Qt.PointingHandCursor)
            self._mute_btn.clicked.connect(self._toggle_mute)
            ctrl_row.addWidget(self._mute_btn)
            lay.addLayout(ctrl_row)

            self._player.positionChanged.connect(self._on_pos)
            self._player.durationChanged.connect(self._on_dur)
            self._player.playbackStateChanged.connect(self._on_state)
            self._player.play()
        else:
            fallback_lbl = QLabel("Встроенный плеер QtMultimedia недоступен. Откройте файл во внешнем плеере Windows.")
            fallback_lbl.setAlignment(Qt.AlignCenter)
            fallback_lbl.setWordWrap(True)
            lay.addWidget(fallback_lbl, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch()

        dl_btn = QPushButton(" Скачать")
        dl_btn.setProperty("variant", "secondary")
        dl_btn.setIcon(create_svg_icon(SVG_DOWNLOAD, "#E4E4E7", "#FFFFFF", 14))
        dl_btn.setIconSize(QSize(14, 14))
        dl_btn.setCursor(Qt.PointingHandCursor)
        dl_btn.clicked.connect(lambda: _save_image_file_as(self, self._media_path))
        btn_row.addWidget(dl_btn)

        cp_btn = QPushButton(" Копировать файл")
        cp_btn.setProperty("variant", "secondary")
        cp_btn.setIcon(create_svg_icon(SVG_COPY, "#E4E4E7", "#FFFFFF", 14))
        cp_btn.setIconSize(QSize(14, 14))
        cp_btn.setCursor(Qt.PointingHandCursor)

        def _do_cp():
            if _copy_image_file_to_clipboard(self._media_path):
                cp_btn.setText(" Скопировано")
                cp_btn.setIcon(create_svg_icon(SVG_CHECK, "#10B981", "#10B981", 14))
                QTimer.singleShot(
                    1400,
                    lambda: (
                        cp_btn.setText(" Копировать файл"),
                        cp_btn.setIcon(create_svg_icon(SVG_COPY, "#E4E4E7", "#FFFFFF", 14)),
                    ),
                )

        cp_btn.clicked.connect(_do_cp)
        btn_row.addWidget(cp_btn)

        ext_btn = QPushButton(" В плеере Windows")
        ext_btn.setProperty("variant", "secondary")
        ext_btn.setIcon(create_svg_icon(SVG_EXTERNAL_LINK, "#E4E4E7", "#FFFFFF", 14))
        ext_btn.setIconSize(QSize(14, 14))
        ext_btn.setCursor(Qt.PointingHandCursor)
        ext_btn.clicked.connect(lambda: os.startfile(self._media_path) if os.name == "nt" else None)
        btn_row.addWidget(ext_btn)

        close_btn = QPushButton("Закрыть")
        close_btn.setProperty("variant", "ghost")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

    @staticmethod
    def _fmt_ms(ms: int) -> str:
        sec = max(0, int(ms) // 1000)
        return f"{sec // 60}:{sec % 60:02d}"

    def _on_dur(self, dur_ms: int) -> None:
        if self._slider is not None:
            self._slider.setRange(0, max(0, dur_ms))
        cur = self._player.position() if self._player else 0
        self._time_lbl.setText(f"{self._fmt_ms(cur)} / {self._fmt_ms(dur_ms)}")

    def _on_pos(self, pos_ms: int) -> None:
        if self._slider is not None and not self._slider.isSliderDown():
            self._slider.setValue(pos_ms)
        dur = self._player.duration() if self._player else 0
        self._time_lbl.setText(f"{self._fmt_ms(pos_ms)} / {self._fmt_ms(dur)}")

    def _on_state(self, st) -> None:
        if _HAS_QT_MULTIMEDIA and hasattr(self, "_play_btn"):
            playing = st == QMediaPlayer.PlaybackState.PlayingState
            self._play_btn.setText(" Пауза" if playing else " Воспроизвести")
            self._play_btn.setIcon(
                create_svg_icon(SVG_PAUSE if playing else SVG_PLAY, "#E4E4E7", "#FFFFFF", 14)
            )

    def _toggle_play(self) -> None:
        if not self._player:
            return
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.pause()
        else:
            self._player.play()

    def _toggle_mute(self) -> None:
        if not self._audio:
            return
        muted = not self._audio.isMuted()
        self._audio.setMuted(muted)
        self._mute_btn.setIcon(
            create_svg_icon(SVG_VOLUME_MUTE if muted else SVG_VOLUME, "#E4E4E7", "#FFFFFF", 14)
        )

    def done(self, r: int) -> None:
        if self._player:
            try:
                self._player.stop()
            except Exception:
                pass
        super().done(r)


class FullImageViewerDialog(QDialog):
    """Модальный просмотр сгенерированной картинки в полном качестве с кнопками Скачать / Копировать."""

    def __init__(self, media_path: str, parent: QWidget = None):
        super().__init__(parent)
        self._media_path = str(media_path)
        self.setWindowTitle("Просмотр изображения — NoiraLimai")
        self.resize(980, 740)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(12)

        pm = QPixmap(self._media_path)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: 1px solid #18181D; border-radius: 10px; background: #000000; }")

        img_lbl = QLabel()
        img_lbl.setAlignment(Qt.AlignCenter)
        if not pm.isNull():
            target_w = min(pm.width(), 920)
            target_h = min(pm.height(), 640)
            img_lbl.setPixmap(pm.scaled(target_w, target_h, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        scroll.setWidget(img_lbl)
        lay.addWidget(scroll, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        res_txt = f"{pm.width()}×{pm.height()}" if not pm.isNull() else ""
        if res_txt:
            meta_lbl = QLabel(f"Разрешение: {res_txt}")
            meta_lbl.setProperty("role", "mono")
            btn_row.addWidget(meta_lbl)
        btn_row.addStretch()

        dl_btn = QPushButton(" Скачать")
        dl_btn.setProperty("variant", "secondary")
        dl_btn.setIcon(create_svg_icon(SVG_DOWNLOAD, "#E4E4E7", "#FFFFFF", 14))
        dl_btn.setIconSize(QSize(14, 14))
        dl_btn.setCursor(Qt.PointingHandCursor)
        dl_btn.clicked.connect(lambda: _save_image_file_as(self, self._media_path))
        btn_row.addWidget(dl_btn)

        cp_btn = QPushButton(" Копировать")
        cp_btn.setProperty("variant", "secondary")
        cp_btn.setIcon(create_svg_icon(SVG_COPY, "#E4E4E7", "#FFFFFF", 14))
        cp_btn.setIconSize(QSize(14, 14))
        cp_btn.setCursor(Qt.PointingHandCursor)

        def _do_cp():
            if _copy_image_file_to_clipboard(self._media_path):
                cp_btn.setText(" Скопировано")
                cp_btn.setIcon(create_svg_icon(SVG_CHECK, "#10B981", "#10B981", 14))
                QTimer.singleShot(
                    1400,
                    lambda: (
                        cp_btn.setText(" Копировать"),
                        cp_btn.setIcon(create_svg_icon(SVG_COPY, "#E4E4E7", "#FFFFFF", 14)),
                    ),
                )

        cp_btn.clicked.connect(_do_cp)
        btn_row.addWidget(cp_btn)

        ext_btn = QPushButton(" В программе Windows")
        ext_btn.setProperty("variant", "secondary")
        ext_btn.setIcon(create_svg_icon(SVG_EXTERNAL_LINK, "#E4E4E7", "#FFFFFF", 14))
        ext_btn.setIconSize(QSize(14, 14))
        ext_btn.setCursor(Qt.PointingHandCursor)
        ext_btn.clicked.connect(lambda: os.startfile(self._media_path) if os.name == "nt" else None)
        btn_row.addWidget(ext_btn)

        close_btn = QPushButton("Закрыть")
        close_btn.setProperty("variant", "ghost")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)


class AIMessageCard(QWidget):
    """Left-aligned AI response card: flat #0B0B0E surface, crisp 1px border, clean typography, zero emojis."""

    text_step_updated = Signal()
    speak_requested = Signal(str)

    @staticmethod
    def _resolve_intent_style(intent: str, initial: bool = False, accent_hex: str = "#8B5CF6"):
        if intent == "GEMINI_WEB_RESPONSE":
            return accent_hex, "Gemini Pro"
        if intent == "GEMINI_RESPONSE" or (initial and intent == "STREAMING"):
            return accent_hex, "Gemini API"
        if intent == "LIMAI_RESPONSE":
            return accent_hex, "Limai LLM"
        if intent == "DISCORD_CMD":
            return "#A1A1AA", "Discord Bridge"
        return "#A1A1AA", "Встроенный ИИ"

    def __init__(
        self,
        text: str = "",
        timestamp: str = None,
        intent: str = "OFFLINE",
        is_streaming: bool = False,
        media_path: str = None,
        accent_hex: str = "#8B5CF6",
        parent=None,
    ):
        super().__init__(parent)
        if not timestamp:
            timestamp = datetime.datetime.now().strftime("%H:%M")

        self._pending_buffer: str = ""
        self._displayed_text: str = ""
        self._is_streaming: bool = is_streaming
        self._backend_finished: bool = not is_streaming
        self._intent: str = intent
        self._media_path: str = ""
        self._accent_hex: str = accent_hex

        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(0, 4, 0, 4)
        main_layout.setSpacing(12)
        main_layout.setAlignment(Qt.AlignLeft | Qt.AlignTop)

        icon_color, badge_text = self._resolve_intent_style(intent, initial=True, accent_hex=self._accent_hex)

        self.avatar = QLabel()
        self.avatar.setFixedSize(32, 32)
        self.avatar.setAlignment(Qt.AlignCenter)
        self.avatar.setPixmap(svg_to_pixmap(SVG_BOT, icon_color, 16))
        self.avatar.setStyleSheet("background-color: #0B0B0E; border: 1px solid #1E1E24; border-radius: 16px;")
        main_layout.addWidget(self.avatar, alignment=Qt.AlignTop)

        self.bubble = QFrame()
        self.bubble.setObjectName("AIBubbleFrame")
        self.bubble.setProperty("variant", "card")
        self.bubble.setMaximumWidth(780)
        self.bubble.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.bubble.setStyleSheet("""
            #AIBubbleFrame {
                background-color: #0B0B0E;
                border: 1px solid #18181D;
                border-radius: 12px;
            }
        """)
        bubble_layout = QVBoxLayout(self.bubble)
        bubble_layout.setContentsMargins(16, 12, 16, 14)
        bubble_layout.setSpacing(8)

        header_layout = QHBoxLayout()
        header_layout.setSpacing(8)
        self.name_lbl = QLabel("NoiraLimai")
        self.name_lbl.setStyleSheet("color: #F4F4F5; font-weight: 600; font-size: 12px; background: transparent;")

        self.badge_lbl = QLabel(badge_text)
        self.badge_lbl.setStyleSheet(
            "color: #A1A1AA; background-color: #121217; border: 1px solid #1E1E24; "
            "border-radius: 6px; padding: 1px 7px; font-size: 10px; font-weight: 500;"
        )
        self.time_lbl = QLabel(timestamp)
        self.time_lbl.setStyleSheet(
            "color: #52525B; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 11px; background: transparent;"
        )

        self.copy_btn = QPushButton()
        self.copy_btn.setProperty("variant", "ghost")
        self.copy_btn.setFixedSize(26, 24)
        self.copy_btn.setIcon(create_svg_icon(SVG_COPY, "#71717A", "#F4F4F5", 13))
        self.copy_btn.setIconSize(QSize(13, 13))
        self.copy_btn.setCursor(Qt.PointingHandCursor)
        self.copy_btn.setToolTip("Скопировать ответ")
        self.copy_btn.clicked.connect(self._on_copy_clicked)

        self.speak_btn = QPushButton()
        self.speak_btn.setProperty("variant", "ghost")
        self.speak_btn.setFixedSize(26, 24)
        self.speak_btn.setIcon(create_svg_icon(SVG_VOLUME, "#71717A", "#F4F4F5", 13))
        self.speak_btn.setIconSize(QSize(13, 13))
        self.speak_btn.setCursor(Qt.PointingHandCursor)
        self.speak_btn.setToolTip("Озвучить ответ")
        self.speak_btn.clicked.connect(lambda: self.speak_requested.emit(self._displayed_text or ""))

        header_layout.addWidget(self.name_lbl)
        header_layout.addWidget(self.badge_lbl)
        header_layout.addStretch()
        header_layout.addWidget(self.copy_btn)
        header_layout.addWidget(self.speak_btn)
        header_layout.addWidget(self.time_lbl)
        bubble_layout.addLayout(header_layout)

        self.content_lbl = QLabel()
        self.content_lbl.setTextFormat(Qt.RichText)
        self.content_lbl.setStyleSheet("color: #F4F4F5; font-size: 13px; line-height: 1.45; background: transparent;")
        self.content_lbl.setWordWrap(True)
        self.content_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        bubble_layout.addWidget(self.content_lbl)

        # Контейнер превью медиа (картинка / видео)
        self.media_frame = QFrame()
        self.media_frame.setObjectName("AIMediaFrame")
        self.media_frame.setVisible(False)
        self.media_frame.setStyleSheet(
            "#AIMediaFrame { background-color: #08080A; border: 1px solid #1E1E24; border-radius: 10px; }"
        )
        m_lay = QVBoxLayout(self.media_frame)
        m_lay.setContentsMargins(10, 10, 10, 10)
        m_lay.setSpacing(8)
        self._inline_video_widget = None
        self._inline_player = None
        self._inline_audio = None

        self.media_img_lbl = QLabel()
        self.media_img_lbl.setAlignment(Qt.AlignCenter)
        self.media_img_lbl.setCursor(Qt.PointingHandCursor)
        self.media_img_lbl.setToolTip("Нажмите, чтобы открыть целиком")
        self.media_img_lbl.setStyleSheet("background: transparent; border: none;")
        self.media_img_lbl.mousePressEvent = lambda ev: self._open_full_viewer()
        m_lay.addWidget(self.media_img_lbl)

        self._media_btn_row_lay = m_lay

        m_btns = QHBoxLayout()
        m_btns.setSpacing(6)
        self.media_play_btn = QPushButton(" Смотреть")
        self.media_play_btn.setProperty("variant", "ghost")
        self.media_play_btn.setIcon(create_svg_icon(SVG_PLAY, "#A1A1AA", "#F4F4F5", 13))
        self.media_play_btn.setIconSize(QSize(13, 13))
        self.media_play_btn.setCursor(Qt.PointingHandCursor)
        self.media_play_btn.setToolTip("Воспроизвести или поставить на паузу прямо в чате")
        self.media_play_btn.setVisible(False)
        self.media_play_btn.clicked.connect(self._toggle_inline_video)
        m_btns.addWidget(self.media_play_btn)

        self.media_download_btn = QPushButton(" Скачать")
        self.media_download_btn.setProperty("variant", "ghost")
        self.media_download_btn.setIcon(create_svg_icon(SVG_DOWNLOAD, "#A1A1AA", "#F4F4F5", 13))
        self.media_download_btn.setIconSize(QSize(13, 13))
        self.media_download_btn.setCursor(Qt.PointingHandCursor)
        self.media_download_btn.setToolTip("Сохранить файл в выбранную папку")
        self.media_download_btn.clicked.connect(self._download_media_file)
        m_btns.addWidget(self.media_download_btn)

        self.media_copy_btn = QPushButton(" Копировать")
        self.media_copy_btn.setProperty("variant", "ghost")
        self.media_copy_btn.setIcon(create_svg_icon(SVG_COPY, "#A1A1AA", "#F4F4F5", 13))
        self.media_copy_btn.setIconSize(QSize(13, 13))
        self.media_copy_btn.setCursor(Qt.PointingHandCursor)
        self.media_copy_btn.setToolTip("Скопировать файл в буфер обмена (Ctrl+V)")
        self.media_copy_btn.clicked.connect(self._copy_media_image)
        m_btns.addWidget(self.media_copy_btn)

        self.media_open_btn = QPushButton(" Открыть")
        self.media_open_btn.setProperty("variant", "ghost")
        self.media_open_btn.setIcon(create_svg_icon(SVG_IMAGE, "#A1A1AA", "#F4F4F5", 13))
        self.media_open_btn.setIconSize(QSize(13, 13))
        self.media_open_btn.setCursor(Qt.PointingHandCursor)
        self.media_open_btn.setToolTip("Открыть в полном размере")
        self.media_open_btn.clicked.connect(self._open_full_viewer)
        m_btns.addWidget(self.media_open_btn)

        self.media_folder_btn = QPushButton(" Папка")
        self.media_folder_btn.setProperty("variant", "ghost")
        self.media_folder_btn.setIcon(create_svg_icon(SVG_FOLDER, "#A1A1AA", "#F4F4F5", 13))
        self.media_folder_btn.setIconSize(QSize(13, 13))
        self.media_folder_btn.setCursor(Qt.PointingHandCursor)
        self.media_folder_btn.clicked.connect(self._open_media_folder)
        m_btns.addWidget(self.media_folder_btn)
        m_btns.addStretch()
        m_lay.addLayout(m_btns)
        bubble_layout.addWidget(self.media_frame)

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
                self.content_lbl.setText(markdown_to_html(text, accent_hex=self._accent_hex))

        if media_path:
            self.set_media(media_path)

    def set_accent_color(self, accent_hex: str) -> None:
        self._accent_hex = accent_hex
        icon_color, _ = self._resolve_intent_style(self._intent, initial=False, accent_hex=accent_hex)
        self.avatar.setPixmap(svg_to_pixmap(SVG_BOT, icon_color, 16))
        if self._displayed_text and not self._is_streaming:
            self.content_lbl.setText(markdown_to_html(self._displayed_text, accent_hex=accent_hex))

    def _flow_timer_alive(self) -> bool:
        try:
            import shiboken6
            t = getattr(self, "_flow_timer", None)
            return t is not None and shiboken6.isValid(self) and shiboken6.isValid(t)
        except Exception:
            return getattr(self, "_flow_timer", None) is not None

    def append_chunk(self, chunk: str):
        if not chunk or not self._flow_timer_alive():
            return
        self._is_streaming = True
        self._pending_buffer += chunk
        if not self._flow_timer.isActive():
            self._flow_timer.start()

    def set_text(self, text: str) -> None:
        """Заменяет текст карточки целиком."""
        self._pending_buffer = ""
        if self._flow_timer_alive():
            self._flow_timer.stop()
        self._is_streaming = False
        self._backend_finished = True
        self._displayed_text = str(text or "")
        try:
            self.content_lbl.setText(markdown_to_html(self._displayed_text, accent_hex=self._accent_hex))
            self.text_step_updated.emit()
        except RuntimeError:
            pass

    def mark_stream_finished(self):
        self._backend_finished = True
        if not self._pending_buffer:
            self._is_streaming = False
            if self._flow_timer_alive():
                self._flow_timer.stop()
            try:
                self.content_lbl.setText(markdown_to_html(self._displayed_text, accent_hex=self._accent_hex))
            except RuntimeError:
                pass

    def _on_flow_tick(self):
        if not self._flow_timer_alive():
            return
        if self._pending_buffer:
            buf_len = len(self._pending_buffer)
            step = 5 if buf_len > 120 else (3 if buf_len > 40 else 2)
            step = min(step, buf_len)
            pop_chars = self._pending_buffer[:step]
            self._pending_buffer = self._pending_buffer[step:]
            self._displayed_text += pop_chars
            show_cursor = self._is_streaming and (not self._backend_finished or bool(self._pending_buffer))
            html = streaming_markdown_to_html(self._displayed_text, is_streaming=show_cursor, accent_hex=self._accent_hex)
            try:
                self.content_lbl.setText(html)
                self.text_step_updated.emit()
            except RuntimeError:
                return
        elif self._backend_finished:
            self._is_streaming = False
            self._flow_timer.stop()
            try:
                self.content_lbl.setText(markdown_to_html(self._displayed_text, accent_hex=self._accent_hex))
                self.text_step_updated.emit()
            except RuntimeError:
                return

    def _on_copy_clicked(self):
        try:
            from PySide6.QtWidgets import QApplication
            QApplication.clipboard().setText(self._displayed_text or "")
            self.copy_btn.setIcon(create_svg_icon(SVG_CHECK, "#10B981", "#10B981", 13))
            QTimer.singleShot(
                1200,
                lambda: self.copy_btn.setIcon(create_svg_icon(SVG_COPY, "#71717A", "#F4F4F5", 13)),
            )
        except Exception:
            pass

    def set_media(self, media_path: str) -> None:
        if not media_path:
            return
        p = Path(media_path)
        if not p.exists():
            return
        self._media_path = str(p)
        if _is_video_file(str(p)):
            self.media_play_btn.setVisible(_HAS_QT_MULTIMEDIA)
            self.media_open_btn.setText(" Открыть")
            self.media_open_btn.setIcon(create_svg_icon(SVG_VIDEO, "#A1A1AA", "#F4F4F5", 13))
            self.media_copy_btn.setToolTip("Скопировать видеофайл в буфер обмена (Ctrl+V в Telegram / Discord)")
            poster = p.with_name(f"{p.stem}_poster.png")
            pm = QPixmap(str(poster)) if poster.exists() else QPixmap()
            if not pm.isNull():
                scaled = pm.scaled(min(520, pm.width()), min(340, pm.height()), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                self.media_img_lbl.setPixmap(scaled)
                self.media_img_lbl.setToolTip(f"Видео {pm.width()}×{pm.height()} • Нажмите, чтобы открыть плеер")
            else:
                self.media_img_lbl.setText(f"Видео готово ({p.name})\nНажмите «Смотреть» или «Открыть»")
                self.media_img_lbl.setStyleSheet(
                    "background: #0B0B0E; color: #F4F4F5; border: 1px solid #1E1E24; "
                    "border-radius: 8px; padding: 20px 16px; font-size: 12px; font-weight: 500;"
                )
            self.media_frame.setVisible(True)
            self.text_step_updated.emit()
            return

        self.media_play_btn.setVisible(False)
        self.media_open_btn.setText(" Открыть")
        self.media_open_btn.setIcon(create_svg_icon(SVG_IMAGE, "#A1A1AA", "#F4F4F5", 13))
        pm = QPixmap(str(p))
        if pm.isNull():
            return
        max_w = min(520, pm.width())
        max_h = min(420, pm.height())
        scaled = pm.scaled(max_w, max_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.media_img_lbl.setPixmap(scaled)
        self.media_img_lbl.setToolTip(f"Разрешение: {pm.width()}×{pm.height()} • Нажмите, чтобы открыть целиком")
        self.media_frame.setVisible(True)
        self.text_step_updated.emit()

    def _toggle_inline_video(self) -> None:
        if not _HAS_QT_MULTIMEDIA or not self._media_path or not _is_video_file(self._media_path):
            self._open_full_viewer()
            return
        if self._inline_player is None:
            self._inline_video_widget = QVideoWidget()
            self._inline_video_widget.setFixedSize(480, 270)
            self._inline_video_widget.setStyleSheet("background: #000000; border-radius: 8px;")
            self._media_btn_row_lay.insertWidget(0, self._inline_video_widget)
            self._inline_audio = QAudioOutput(self)
            self._inline_audio.setVolume(0.85)
            self._inline_player = QMediaPlayer(self)
            self._inline_player.setAudioOutput(self._inline_audio)
            self._inline_player.setVideoOutput(self._inline_video_widget)
            self._inline_player.setSource(QUrl.fromLocalFile(str(Path(self._media_path).resolve())))
            self._inline_player.setLoops(QMediaPlayer.Loops.Infinite)
            self.media_img_lbl.setVisible(False)
            self._inline_player.play()
            self.media_play_btn.setText(" Пауза")
            self.media_play_btn.setIcon(create_svg_icon(SVG_PAUSE, "#A1A1AA", "#F4F4F5", 13))
            self.text_step_updated.emit()
            return

        if self._inline_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._inline_player.pause()
            self.media_play_btn.setText(" Смотреть")
            self.media_play_btn.setIcon(create_svg_icon(SVG_PLAY, "#A1A1AA", "#F4F4F5", 13))
        else:
            self._inline_player.play()
            self.media_play_btn.setText(" Пауза")
            self.media_play_btn.setIcon(create_svg_icon(SVG_PAUSE, "#A1A1AA", "#F4F4F5", 13))

    def _download_media_file(self) -> None:
        if not self._media_path:
            return
        try:
            saved = _save_image_file_as(self, self._media_path)
            if saved:
                self.media_download_btn.setText(" Сохранено")
                self.media_download_btn.setIcon(create_svg_icon(SVG_CHECK, "#10B981", "#10B981", 13))
                QTimer.singleShot(
                    1500,
                    lambda: (
                        self.media_download_btn.setText(" Скачать"),
                        self.media_download_btn.setIcon(create_svg_icon(SVG_DOWNLOAD, "#A1A1AA", "#F4F4F5", 13)),
                    ),
                )
        except Exception:
            pass

    def _copy_media_image(self) -> None:
        if _copy_image_file_to_clipboard(self._media_path):
            self.media_copy_btn.setText(" Скопировано")
            self.media_copy_btn.setIcon(create_svg_icon(SVG_CHECK, "#10B981", "#10B981", 13))
            QTimer.singleShot(
                1400,
                lambda: (
                    self.media_copy_btn.setText(" Копировать"),
                    self.media_copy_btn.setIcon(create_svg_icon(SVG_COPY, "#A1A1AA", "#F4F4F5", 13)),
                ),
            )

    def _open_full_viewer(self) -> None:
        if not self._media_path or not Path(self._media_path).exists():
            return
        if self._inline_player and _HAS_QT_MULTIMEDIA:
            try:
                self._inline_player.pause()
                self.media_play_btn.setText(" Смотреть")
                self.media_play_btn.setIcon(create_svg_icon(SVG_PLAY, "#A1A1AA", "#F4F4F5", 13))
            except Exception:
                pass
        if _is_video_file(self._media_path):
            dlg = FullVideoViewerDialog(self._media_path, parent=self.window())
        else:
            dlg = FullImageViewerDialog(self._media_path, parent=self.window())
        dlg.exec()

    def _open_media_file(self) -> None:
        if not self._media_path:
            return
        try:
            if os.name == "nt":
                os.startfile(self._media_path)
        except Exception:
            pass

    def _open_media_folder(self) -> None:
        if not self._media_path:
            return
        try:
            if os.name == "nt":
                subprocess.Popen(["explorer", f"/select,{self._media_path}"], shell=False)
        except Exception:
            pass

    def update_intent(self, intent: str):
        self._intent = intent
        icon_color, badge_text = self._resolve_intent_style(intent, initial=False, accent_hex=self._accent_hex)
        self.avatar.setPixmap(svg_to_pixmap(SVG_BOT, icon_color, 16))
        self.badge_lbl.setText(badge_text)


class UserMessageCard(QWidget):
    """Right-aligned User query bubble on OLED-black design tokens."""

    def __init__(self, text: str, timestamp: str = None, accent_hex: str = "#8B5CF6", parent=None):
        super().__init__(parent)
        if not timestamp:
            timestamp = datetime.datetime.now().strftime("%H:%M")

        self._accent_hex = accent_hex
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(0, 4, 0, 4)
        main_layout.setSpacing(12)
        main_layout.setAlignment(Qt.AlignRight | Qt.AlignTop)

        main_layout.addStretch(1)

        self.bubble = QFrame()
        self.bubble.setObjectName("UserBubbleFrame")
        self.bubble.setMaximumWidth(740)
        self.bubble.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self._apply_bubble_style()
        bubble_layout = QVBoxLayout(self.bubble)
        bubble_layout.setContentsMargins(14, 10, 14, 12)
        bubble_layout.setSpacing(4)

        header_layout = QHBoxLayout()
        header_layout.setSpacing(8)
        time_lbl = QLabel(timestamp)
        time_lbl.setStyleSheet(
            "color: #71717A; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 11px; background: transparent;"
        )
        name_lbl = QLabel("Вы")
        name_lbl.setStyleSheet("color: #F4F4F5; font-weight: 600; font-size: 12px; background: transparent;")

        header_layout.addWidget(time_lbl)
        header_layout.addStretch()
        header_layout.addWidget(name_lbl)
        bubble_layout.addLayout(header_layout)

        content_lbl = QLabel(text)
        content_lbl.setStyleSheet("color: #F4F4F5; font-size: 13px; line-height: 1.45; background: transparent;")
        content_lbl.setWordWrap(True)
        content_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        bubble_layout.addWidget(content_lbl)

        main_layout.addWidget(self.bubble)

        self.avatar = QLabel()
        self.avatar.setFixedSize(32, 32)
        self.avatar.setAlignment(Qt.AlignCenter)
        self.avatar.setPixmap(svg_to_pixmap(SVG_USER, "#A1A1AA", 16))
        self.avatar.setStyleSheet("background-color: #0B0B0E; border: 1px solid #272730; border-radius: 16px;")
        main_layout.addWidget(self.avatar, alignment=Qt.AlignTop)

    def _apply_bubble_style(self) -> None:
        c = QColor(self._accent_hex)
        bg = f"rgba({c.red()}, {c.green()}, {c.blue()}, 0.14)"
        brd = f"rgba({c.red()}, {c.green()}, {c.blue()}, 0.38)"
        self.bubble.setStyleSheet(f"""
            #UserBubbleFrame {{
                background-color: {bg};
                border: 1px solid {brd};
                border-radius: 12px;
            }}
        """)

    def set_accent_color(self, accent_hex: str) -> None:
        self._accent_hex = accent_hex
        self._apply_bubble_style()


class TypingIndicatorCard(QWidget):
    """Minimal indicator shown while AI is processing."""

    def __init__(self, accent_hex: str = "#8B5CF6", parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignLeft)

        avatar = QLabel()
        avatar.setFixedSize(32, 32)
        avatar.setAlignment(Qt.AlignCenter)
        avatar.setPixmap(svg_to_pixmap(SVG_BOT, accent_hex, 16))
        avatar.setStyleSheet("background-color: #0B0B0E; border: 1px solid #1E1E24; border-radius: 16px;")
        layout.addWidget(avatar)

        bubble = QFrame()
        bubble.setStyleSheet("background-color: #0B0B0E; border: 1px solid #18181D; border-radius: 12px;")
        b_layout = QHBoxLayout(bubble)
        b_layout.setContentsMargins(14, 8, 14, 8)
        b_layout.setSpacing(8)

        dot = PulsingStatusDot(bubble, size=10, color=accent_hex)
        b_layout.addWidget(dot)

        self.label = QLabel("NoiraLimai думает...")
        self.label.setStyleSheet("color: #A1A1AA; font-size: 12px; background: transparent;")
        b_layout.addWidget(self.label)
        layout.addWidget(bubble)
        layout.addStretch(1)


class CustomTitleBar(QWidget):
    def __init__(self, parent: QMainWindow):
        super().__init__(parent)
        self.parent_window = parent
        self.setObjectName("CustomTitleBar")
        self.setFixedHeight(32)
        self._drag_pos = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 0, 0)
        layout.setSpacing(0)

        layout.addStretch()

        self.min_btn = QPushButton()
        self.min_btn.setProperty("class", "titlebar-btn")
        self.min_btn.setIcon(create_svg_icon(SVG_MINIMIZE, "#A1A1AA", "#F4F4F5", 13))
        self.min_btn.setIconSize(QSize(13, 13))
        self.min_btn.setCursor(Qt.PointingHandCursor)
        self.min_btn.setToolTip("Свернуть")
        self.min_btn.clicked.connect(self.parent_window.showMinimized)
        layout.addWidget(self.min_btn)

        self.max_btn = QPushButton()
        self.max_btn.setProperty("class", "titlebar-btn")
        self.max_btn.setIcon(create_svg_icon(SVG_MAXIMIZE, "#A1A1AA", "#F4F4F5", 12))
        self.max_btn.setIconSize(QSize(12, 12))
        self.max_btn.setCursor(Qt.PointingHandCursor)
        self.max_btn.setToolTip("Развернуть")
        self.max_btn.clicked.connect(self._toggle_maximize)
        layout.addWidget(self.max_btn)

        self.close_btn = QPushButton()
        self.close_btn.setProperty("class", "titlebar-close-btn")
        self.close_btn.setIcon(create_svg_icon(SVG_X, "#A1A1AA", "#FFFFFF", 13))
        self.close_btn.setIconSize(QSize(13, 13))
        self.close_btn.setCursor(Qt.PointingHandCursor)
        self.close_btn.setToolTip("Закрыть")
        self.close_btn.clicked.connect(self.parent_window.close)
        layout.addWidget(self.close_btn)

    def sync_maximize_icon(self, is_maximized: bool) -> None:
        svg = SVG_RESTORE if is_maximized else SVG_MAXIMIZE
        self.max_btn.setIcon(create_svg_icon(svg, "#A1A1AA", "#F4F4F5", 12))
        self.max_btn.setToolTip("Восстановить" if is_maximized else "Развернуть")

    def _toggle_maximize(self):
        if self.parent_window.isMaximized():
            self.parent_window.showNormal()
            self.sync_maximize_icon(False)
        else:
            self.parent_window.showMaximized()
            self.sync_maximize_icon(True)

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


# -----------------------------------------------------------------------------
# Section 8 & 9: Interactive Empty State, Spotlight Cards & Micro-Interactions
# -----------------------------------------------------------------------------
class NLBadgeEmblem(QWidget):
    """34x34 clickable singularity squircle emblem with 360° elastic rotation + pulse wave."""

    clicked = Signal()

    def __init__(self, accent_hex: str = "#8B5CF6", parent=None):
        super().__init__(parent)
        self.setFixedSize(34, 34)
        self.setCursor(Qt.PointingHandCursor)
        self._accent = QColor(accent_hex)
        self._angle = 0.0
        self._pulse = 0.0
        self._rot_anim: Optional[QPropertyAnimation] = None
        self._pulse_anim: Optional[QPropertyAnimation] = None

    def _get_angle(self) -> float:
        return self._angle

    def _set_angle(self, val: float) -> None:
        self._angle = float(val)
        self.update()

    angle = Property(float, _get_angle, _set_angle)

    def _get_pulse(self) -> float:
        return self._pulse

    def _set_pulse(self, val: float) -> None:
        self._pulse = float(val)
        self.update()

    pulse = Property(float, _get_pulse, _set_pulse)

    def set_accent_color(self, accent_hex: str) -> None:
        self._accent = QColor(accent_hex)
        self.update()

    def trigger_interaction(self) -> None:
        for anim in (self._rot_anim, self._pulse_anim):
            if anim is not None:
                try:
                    anim.stop()
                except Exception:
                    pass
        rot = QPropertyAnimation(self, b"angle", self)
        rot.setDuration(420)
        rot.setStartValue(0.0)
        rot.setEndValue(360.0)
        rot.setEasingCurve(QEasingCurve.Type.OutBack)
        self._rot_anim = rot
        rot.start()

        pls = QPropertyAnimation(self, b"pulse", self)
        pls.setDuration(420)
        pls.setStartValue(1.0)
        pls.setEndValue(0.0)
        pls.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._pulse_anim = pls
        pls.start()

    def mousePressEvent(self, event: QtGui.QMouseEvent):
        if event.button() == Qt.LeftButton:
            self.trigger_interaction()
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0

        if self._pulse > 0.01:
            wave_r = 14.0 + (1.0 - self._pulse) * 6.0
            wc = QColor(self._accent)
            wc.setAlpha(int(120 * self._pulse))
            painter.setPen(QPen(wc, 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(cx - wave_r, cy - wave_r, wave_r * 2, wave_r * 2), 9.0, 9.0)

        painter.save()
        painter.translate(cx, cy)
        painter.rotate(self._angle)
        rect = QRectF(-16.0, -16.0, 32.0, 32.0)

        # Глубокий матовый чёрный сквиркл #07070A с тонкой обводкой rgba(255,255,255,0.08)
        painter.setBrush(QBrush(QColor("#07070A")))
        painter.setPen(QPen(QColor(255, 255, 255, 20), 1.0))
        painter.drawRoundedRect(rect, 9.0, 9.0)

        # Микро-свечение #8B5CF6 (или акцент режима) за сингулярностью
        glow = QRadialGradient(0.0, 0.0, 12.0)
        gc = QColor(self._accent)
        gc.setAlpha(68)
        glow.setColorAt(0.0, gc)
        glow.setColorAt(0.65, QColor(gc.red(), gc.green(), gc.blue(), 18))
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QPointF(0.0, 0.0), 12.0, 12.0)

        # Наклонённая орбитальная дуга аккреционного диска (сзади ядра)
        painter.save()
        painter.rotate(-24.0)
        arc_pen = QPen(QColor(228, 228, 231, 185), 1.25)
        painter.setPen(arc_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QRectF(-11.0, -3.6, 22.0, 7.2))
        painter.restore()

        # Тёмное ядро сингулярности с тонким светло-фиолетовым ободком
        ring_col = QColor(self._accent).lighter(145)
        ring_col.setAlpha(210)
        painter.setPen(QPen(ring_col, 1.1))
        painter.setBrush(QColor("#020204"))
        painter.drawEllipse(QPointF(0.0, 0.0), 5.2, 5.2)

        # Передняя яркая дуга диска (пересекает ядро спереди)
        painter.save()
        painter.rotate(-24.0)
        front_pen = QPen(QColor(255, 255, 255, 225), 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(front_pen)
        painter.drawArc(QRectF(-11.0, -3.6, 22.0, 7.2), 190 * 16, 160 * 16)
        painter.restore()

        painter.restore()
        painter.end()


class BuildCreditsPopup(QFrame):
    """Floating minimalist Build & Credits Card revealed by clicking the NL emblem."""

    def __init__(self, accent_hex: str = "#8B5CF6", parent=None):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("BuildCreditsPopup")
        self._accent_hex = accent_hex
        self.setFixedSize(268, 86)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(8)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(svg_to_pixmap(SVG_SPARKLES, accent_hex, 14))
        self._icon_lbl = icon_lbl
        title_lbl = QLabel("NoiraLimai v5.0")
        title_lbl.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 600; background: transparent;")
        top.addWidget(icon_lbl)
        top.addWidget(title_lbl)
        top.addStretch()
        lay.addLayout(top)

        sub_lbl = QLabel("Crafted for inlaidmussel")
        sub_lbl.setStyleSheet("color: #A1A1AA; font-size: 12px; background: transparent;")
        lay.addWidget(sub_lbl)

        hint_lbl = QLabel("OLED Black Design System • Ctrl+Shift+Alt+O")
        hint_lbl.setStyleSheet(
            "color: #52525B; font-family: 'JetBrains Mono', monospace; font-size: 10px; background: transparent;"
        )
        lay.addWidget(hint_lbl)
        self.set_accent_color(accent_hex)

    def set_accent_color(self, accent_hex: str) -> None:
        self._accent_hex = accent_hex
        self._icon_lbl.setPixmap(svg_to_pixmap(SVG_SPARKLES, accent_hex, 14))
        self.setStyleSheet(f"""
            #BuildCreditsPopup {{
                background-color: #050507;
                border: 1px solid {accent_hex};
                border-radius: 12px;
            }}
        """)


class NoiraBlackHoleWidget(QWidget):
    """Анимированная 3D чёрная дыра в стиле логотипа NoiraLimai (160x160px, 60 FPS, Painter's Algorithm).

    Слои:
    1. Мягкая гравитационная корона (дышит ±15%, период ~4с).
    2. Задняя половина аккреционного кольца (-26°, 0°..180°) + задние частицы.
    3. Чёрная сфера (#000000, r=21px) и живое фотонное кольцо (QConicalGradient).
    4. Передняя половина аккреционного кольца (180°..360°) с бегущим световым потоком.
    5. Передние гравитационные частицы (звёздная пыль, часть затягивается по спирали).
    """

    clicked = Signal()

    DISK_TILT_DEG = -26.0
    HOLE_RADIUS = 21.0
    RING_RX = 48.0
    RING_RY = 14.0

    def __init__(self, accent_hex: str = "#8B5CF6", parent=None):
        super().__init__(parent)
        self.setObjectName("NoiraBlackHoleWidget")
        self.setFixedSize(160, 160)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._accent = QColor(accent_hex)
        self._phase: float = 0.0
        self._breath_t: float = 0.0
        self._stream_angle: float = 0.0
        self._photon_angle: float = 0.0
        self._last_t: float = time.perf_counter()

        self._pulse_t: float = 0.0
        self._target_temp_c: float = 42.0
        self._heat_blend: float = 0.0
        self._target_audio_level: float = 0.0
        self._audio_level: float = 0.0

        self._listening: bool = False
        self._state: str = "idle"  # "idle" | "listening" | "thinking"
        self._hovered: bool = False
        self._hover_blend: float = 0.0
        self._speed_mult: float = 1.0

        self._px: float = 0.0
        self._py: float = 0.0
        self._nx: float = 0.0
        self._ny: float = 0.0
        self._target_px: float = 0.0
        self._target_py: float = 0.0
        self._tilt_deg: float = self.DISK_TILT_DEG
        self._ry_eff: float = self.RING_RY
        self._sphere_px: float = 0.0
        self._sphere_py: float = 0.0
        self._ring_px: float = 0.0
        self._ring_py: float = 0.0

        # 12 гравитационных частиц (angle, radius, ry_ratio, speed, size, is_white, spirals, alpha_base)
        rng = random.Random(1337)
        self._dust: List[List[float]] = []
        for i in range(12):
            spirals = 1.0 if i < 5 else 0.0
            rx = rng.uniform(34.0, 62.0) if spirals else rng.uniform(44.0, 68.0)
            ry_ratio = rng.uniform(0.24, 0.36)
            angle = rng.uniform(0.0, math.tau)
            speed = rng.uniform(0.45, 0.95) * (1.2 if spirals else 0.85)
            size = rng.uniform(1.0, 2.2)
            is_white = 1.0 if rng.random() > 0.45 else 0.0
            alpha_base = rng.uniform(0.55, 0.95)
            self._dust.append([angle, rx, ry_ratio, speed, size, is_white, spirals, alpha_base])

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    def set_accent_color(self, accent_hex: str) -> None:
        self._accent = QColor(accent_hex)
        self.update()

    def set_listening(self, listening: bool) -> None:
        self._listening = bool(listening)
        self._state = "listening" if self._listening else ("idle" if self._state == "listening" else self._state)
        self.update()

    def set_state(self, state: str) -> None:
        norm = str(state or "idle").strip().lower()
        self._state = norm if norm in ("idle", "listening", "thinking") else "idle"
        self._listening = (self._state == "listening")
        self.update()

    def set_cursor_parallax(self, nx: float, ny: float) -> None:
        """Мягкий микро-параллакс ядра (до 2.5px)."""
        self._target_px = max(-1.0, min(1.0, float(nx))) * 2.5
        self._target_py = max(-1.0, min(1.0, float(ny))) * 2.5

    def set_active(self, active: bool) -> None:
        if active:
            self._last_t = time.perf_counter()
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def trigger_gravity_pulse(self) -> None:
        self._pulse_t = 1.0
        self.update()

    def set_hardware_temp(self, temp_c: float) -> None:
        try:
            self._target_temp_c = float(temp_c)
        except (TypeError, ValueError):
            self._target_temp_c = 42.0

    def set_audio_level(self, level: float) -> None:
        try:
            self._target_audio_level = max(0.0, min(1.0, float(level)))
        except (TypeError, ValueError):
            self._target_audio_level = 0.0

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.trigger_gravity_pulse()
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def enterEvent(self, event) -> None:
        self._hovered = True
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        super().leaveEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._last_t = time.perf_counter()
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        now = time.perf_counter()
        dt = max(0.001, min(0.05, now - self._last_t))
        self._last_t = now

        # Плавная интерполяция скорости от hover/состояния ассистента
        state_mult = 1.55 if self._state in ("listening", "thinking") else 1.0
        target_speed = state_mult * (1.0 + 0.9 * self._hover_blend)
        self._speed_mult += (target_speed - self._speed_mult) * min(1.0, dt * 5.0)

        self._breath_t += dt
        self._phase += dt * self._speed_mult
        self._stream_angle = (self._stream_angle + dt * 58.0 * self._speed_mult) % 360.0
        self._photon_angle = (self._photon_angle - dt * 32.0 * self._speed_mult) % 360.0

        # Гравитационный импульс (~450ms)
        if self._pulse_t > 0.0:
            self._pulse_t = max(0.0, self._pulse_t - dt / 0.45)

        # Температурный lerp фотонного кольца (#8B5CF6 -> #F59E0B при >80°C)
        heat_tgt = 1.0 if self._target_temp_c > 80.0 else 0.0
        self._heat_blend += (heat_tgt - self._heat_blend) * min(1.0, dt * 3.5)

        # Плавная музыкальная пульсация короны
        self._audio_level += (self._target_audio_level - self._audio_level) * min(1.0, dt * 10.0)

        # Выразительная, но плавная реакция на курсор по всему окну «Диалога» (без мёртвой зоны и резкого отключения)
        try:
            gpos = QtGui.QCursor.pos()
            win = self.window()
            inside_win = True
            if win is not None and win.isVisible():
                inside_win = win.frameGeometry().adjusted(-40, -40, 40, 40).contains(gpos)
            if inside_win:
                local_pos = self.mapFromGlobal(gpos)
                dx = float(local_pos.x()) - (self.width() * 0.5)
                dy = float(local_pos.y()) - (self.height() * 0.5)
                tgt_nx = math.tanh(dx / 180.0)
                tgt_ny = math.tanh(dy / 160.0)
                dist = math.hypot(dx, dy)
                near_boost = max(0.0, 1.0 - dist / 240.0)
            else:
                tgt_nx, tgt_ny, near_boost = 0.0, 0.0, 0.0
        except Exception:
            tgt_nx, tgt_ny, near_boost = 0.0, 0.0, 0.0

        # Мягкое притяжение и ускорение при приближении курсора
        hover_target = max(1.0 if self._hovered else 0.0, near_boost * 0.75)
        self._hover_blend += (hover_target - self._hover_blend) * min(1.0, dt * 6.5)

        viscous = min(1.0, dt * 6.0)
        self._nx += (tgt_nx - self._nx) * viscous
        self._ny += (tgt_ny - self._ny) * viscous

        # 1. Заметный 3D-наклон орбиты (±12° вокруг -26°),
        # 2. Перспективный разворот диска ry (±28%),
        # 3. 3-слойный параллакс: корона ±3.5px, сфера ±5.5px, кольцо ±10.5px
        self._tilt_deg = self.DISK_TILT_DEG + max(-12.0, min(12.0, self._nx * 10.5 + self._ny * 4.0))
        self._ry_eff = self.RING_RY * (1.0 + self._ny * 0.28)
        self._sphere_px = self._nx * 5.5
        self._sphere_py = self._ny * 5.5
        self._ring_px = self._nx * 10.5
        self._ring_py = self._ny * 10.5
        self._px = self._sphere_px
        self._py = self._sphere_py

        # Обновление гравитационной пыли (спираль внутрь + перерождение снаружи)
        for p in self._dust:
            ang, rx, ry_r, spd, sz, is_w, spirals, ab = p
            ang = (ang + dt * spd * self._speed_mult) % math.tau
            if spirals > 0.5:
                rx -= dt * 5.2 * self._speed_mult
                if rx < self.HOLE_RADIUS + 2.0:
                    rx = 60.0 + (ang * 1.9) % 10.0
            p[0] = ang
            p[1] = rx

        self.update()

    def _draw_dust_half(self, painter: QPainter, front: bool) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        for ang, rx, ry_r, _spd, sz, is_w, spirals, ab in self._dust:
            sy = math.sin(ang)
            if (sy >= 0.0) != front:
                continue
            x = rx * math.cos(ang)
            y = rx * ry_r * sy
            # Плавное затухание при приближении к горизонту событий
            dist_norm = max(0.0, min(1.0, (rx - (self.HOLE_RADIUS + 1.0)) / 18.0))
            outer_fade = max(0.0, min(1.0, (70.0 - rx) / 14.0)) if spirals > 0.5 else 1.0
            depth_alpha = 0.92 if front else 0.45
            alpha = int(max(0, min(255, 255.0 * ab * dist_norm * outer_fade * depth_alpha)))
            if alpha <= 4:
                continue
            col = QColor("#FFFFFF") if is_w > 0.5 else QColor("#C4B5FD")
            col.setAlpha(alpha)
            if front and sz > 1.55:
                glow_c = QColor("#A78BFA")
                glow_c.setAlpha(int(alpha * 0.35))
                painter.setBrush(QBrush(glow_c))
                painter.drawEllipse(QPointF(x, y), sz * 1.9, sz * 1.9)
            painter.setBrush(QBrush(col))
            painter.drawEllipse(QPointF(x, y), sz * 0.55, sz * 0.55)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        base_cx = self.width() / 2.0
        base_cy = self.height() / 2.0
        ring_cx = base_cx + self._ring_px
        ring_cy = base_cy + self._ring_py
        hx = base_cx + self._sphere_px
        hy = base_cy + self._sphere_py
        rx = self.RING_RX
        ry = self._ry_eff
        ring_rect = QRectF(-rx, -ry, rx * 2.0, ry * 2.0)

        # Дыхание ±15%, период ~4 сек + музыкальный ритм + импульс клика
        breath = 1.0 + 0.15 * math.sin(self._breath_t * (math.tau / 4.0))
        beat_boost = 1.0 + 0.42 * self._audio_level
        pulse_boost = 1.0 + 0.55 * math.sin(self._pulse_t * math.pi) if self._pulse_t > 0.0 else 1.0
        state_boost = 1.18 if self._state in ("listening", "thinking") else 1.0
        hover_boost = 1.0 + 0.28 * self._hover_blend
        corona_mult = breath * state_boost * hover_boost * beat_boost * pulse_boost

        # Интерполяция акцента фотонного кольца/короны между #8B5CF6 и #F59E0B
        hb = max(0.0, min(1.0, self._heat_blend))
        base_r = int(round(139 + (245 - 139) * hb))
        base_g = int(round(92 + (158 - 92) * hb))
        base_b = int(round(246 + (11 - 246) * hb))
        hi_r = int(round(196 + (253 - 196) * hb))
        hi_g = int(round(181 + (230 - 181) * hb))
        hi_b = int(round(253 + (138 - 253) * hb))

        # ------------------------------------------------------------------
        # СЛОЙ 1: Мягкая гравитационная корона (фон)
        # ------------------------------------------------------------------
        corona_r = min(self.width(), self.height()) * (0.48 + 0.06 * self._audio_level)
        corona = QRadialGradient(hx, hy, corona_r)
        a_inner = int(min(155, round(255 * 0.28 * corona_mult)))
        a_mid = int(min(85, round(255 * 0.10 * corona_mult)))
        corona.setColorAt(0.0, QColor(base_r, base_g, base_b, a_inner))
        corona.setColorAt(0.45, QColor(int(base_r * 0.78), int(base_g * 0.45), int(base_b * 0.88), a_mid))
        corona.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(corona))
        painter.drawEllipse(QPointF(hx, hy), corona_r, corona_r)

        if self._pulse_t > 0.0:
            wave_prog = 1.0 - self._pulse_t
            wave_r = self.HOLE_RADIUS + wave_prog * 52.0
            wave_col = QColor(hi_r, hi_g, hi_b, int(round(165 * self._pulse_t)))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(wave_col, 1.8 * self._pulse_t + 0.5))
            painter.drawEllipse(QPointF(hx, hy), wave_r, wave_r)

        # ------------------------------------------------------------------
        # СЛОЙ 2: Задняя половина аккреционного кольца (верхняя дуга 0°..180°) + задние частицы
        # ------------------------------------------------------------------
        painter.save()
        painter.translate(ring_cx, ring_cy)
        painter.rotate(self._tilt_deg)

        self._draw_dust_half(painter, front=False)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        back_glow = QColor("#8B5CF6")
        back_glow.setAlpha(int(min(120, round(255 * 0.25 * hover_boost))))
        painter.setPen(QPen(back_glow, 5.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(ring_rect, 0, 180 * 16)

        back_core = QColor("#DDD6FE")
        back_core.setAlpha(int(min(235, round(255 * 0.75 * (0.95 + 0.12 * self._hover_blend)))))
        painter.setPen(QPen(back_core, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(ring_rect, 0, 180 * 16)

        painter.restore()

        # ------------------------------------------------------------------
        # СЛОЙ 3: Сингулярность (абсолютный #000000) и фотонное кольцо
        # ------------------------------------------------------------------
        hr = self.HOLE_RADIUS

        # Мягкий внутренний ореол горизонта событий
        eh_halo = QPen(QColor(167, 139, 250, int(min(165, 90 * corona_mult))), 3.4)
        painter.setPen(eh_halo)
        painter.setBrush(QBrush(QColor("#000000")))
        painter.drawEllipse(QPointF(hx, hy), hr, hr)

        # Абсолютно чёрное ядро (перекрывает заднюю дугу и задние частицы)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor("#000000")))
        painter.drawEllipse(QPointF(hx, hy), hr - 0.3, hr - 0.3)

        # Вращающееся фотонное кольцо (QConicalGradient, реагирует на >80°C)
        p_grad = QConicalGradient(QPointF(hx, hy), self._photon_angle)
        p_grad.setColorAt(0.00, QColor(min(255, hi_r + 20), min(255, hi_g + 16), min(255, hi_b + 8)))
        p_grad.setColorAt(0.14, QColor(hi_r, hi_g, hi_b))
        p_grad.setColorAt(0.35, QColor(base_r, base_g, base_b))
        p_grad.setColorAt(0.62, QColor(int(base_r * 0.78), int(base_g * 0.45), int(base_b * 0.88), 195))
        p_grad.setColorAt(0.84, QColor(hi_r, hi_g, hi_b))
        p_grad.setColorAt(1.00, QColor(min(255, hi_r + 20), min(255, hi_g + 16), min(255, hi_b + 8)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QBrush(p_grad), 1.85))
        painter.drawEllipse(QPointF(hx, hy), hr, hr)

        # ------------------------------------------------------------------
        # СЛОЙ 4: Передняя половина аккреционного кольца (нижняя дуга 180°..360°)
        # ------------------------------------------------------------------
        painter.save()
        painter.translate(ring_cx, ring_cy)
        painter.rotate(self._tilt_deg)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        # Мягкое внешнее свечение передней дуги
        front_glow = QColor(167, 139, 250, int(min(170, round(255 * 0.35 * hover_boost))))
        painter.setPen(QPen(front_glow, 6.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(ring_rect, 180 * 16, 180 * 16)

        # Сочное белое кольцо с бегущим световым потоком
        painter.setPen(QPen(QColor("#FFFFFF"), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(ring_rect, 180 * 16, 180 * 16)

        # Бегущий сгусток света по эллипсу (cosmetic pen даёт ровную толщину на всём эллипсе)
        painter.save()
        painter.scale(1.0, ry / rx)
        stream_grad = QConicalGradient(QPointF(0.0, 0.0), self._stream_angle)
        stream_grad.setColorAt(0.00, QColor(255, 255, 255, 235))
        stream_grad.setColorAt(0.09, QColor(221, 214, 254, 185))
        stream_grad.setColorAt(0.20, QColor(139, 92, 246, 0))
        stream_grad.setColorAt(0.50, QColor(255, 255, 255, 165))
        stream_grad.setColorAt(0.62, QColor(139, 92, 246, 0))
        stream_grad.setColorAt(1.00, QColor(255, 255, 255, 235))
        stream_pen = QPen(QBrush(stream_grad), 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        stream_pen.setCosmetic(True)
        painter.setPen(stream_pen)
        painter.drawArc(QRectF(-rx, -rx, rx * 2.0, rx * 2.0), 180 * 16, 180 * 16)
        painter.restore()

        # ------------------------------------------------------------------
        # СЛОЙ 5: Передние гравитационные частицы (звёздная пыль)
        # ------------------------------------------------------------------
        self._draw_dust_half(painter, front=True)
        painter.restore()

        painter.end()


NoiraCoreOrb = NoiraBlackHoleWidget
NoiraCoreWidget = NoiraBlackHoleWidget


class QuickActionSpotlightCard(QFrame):
    """Интерактивная карточка 2x2 (76px, 14px radius, #0B0B0E) с подсветкой рамки и стрелкой ->."""

    clicked = Signal(str)

    def __init__(
        self,
        title: str,
        subtitle: str,
        query: str,
        icon_svg: str,
        accent_hex: str = "#8B5CF6",
        parent=None,
    ):
        super().__init__(parent)
        self._query = query
        self._accent = QColor(accent_hex)
        self._hover = False
        self._cursor_pos = QPointF(-200.0, -200.0)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(76)
        self.setStyleSheet("background: transparent; border: none;")

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(12)

        self._icon_svg = icon_svg
        self._icon_lbl = QLabel()
        self._icon_lbl.setFixedSize(36, 36)
        self._icon_lbl.setAlignment(Qt.AlignCenter)
        self._icon_lbl.setPixmap(svg_to_pixmap(icon_svg, accent_hex, 18))
        self._icon_lbl.setStyleSheet("background-color: #121217; border: 1px solid #1E1E24; border-radius: 10px;")
        self._icon_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay.addWidget(self._icon_lbl)

        txt_col = QVBoxLayout()
        txt_col.setSpacing(2)
        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 600; background: transparent;")
        t_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._sub_lbl = QLabel(subtitle)
        self._sub_lbl.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        self._sub_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        txt_col.addWidget(t_lbl)
        txt_col.addWidget(self._sub_lbl)
        txt_col.addStretch()
        lay.addLayout(txt_col, 1)

        self._arrow_lbl = QLabel()
        self._arrow_lbl.setFixedSize(16, 16)
        self._arrow_lbl.setAlignment(Qt.AlignCenter)
        self._arrow_lbl.setPixmap(svg_to_pixmap(SVG_ARROW_RIGHT, "#A1A1AA", 14))
        self._arrow_lbl.setStyleSheet("background: transparent;")
        self._arrow_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._arrow_lbl.setVisible(False)
        lay.addWidget(self._arrow_lbl)

    def set_subtitle(self, text: str) -> None:
        self._sub_lbl.setText(text)

    def set_accent_color(self, accent_hex: str) -> None:
        self._accent = QColor(accent_hex)
        self._icon_lbl.setPixmap(svg_to_pixmap(self._icon_svg, accent_hex, 18))
        self.update()

    def trigger_gravity_pulse(self) -> None:
        self._pulse_t = 1.0
        self.update()

    def set_hardware_temp(self, temp_c: float) -> None:
        try:
            self._target_temp_c = float(temp_c)
        except (TypeError, ValueError):
            self._target_temp_c = 42.0

    def set_audio_level(self, level: float) -> None:
        try:
            self._target_audio_level = max(0.0, min(1.0, float(level)))
        except (TypeError, ValueError):
            self._target_audio_level = 0.0

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.trigger_gravity_pulse()
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def enterEvent(self, event) -> None:
        self._hover = True
        self._icon_lbl.setPixmap(svg_to_pixmap(self._icon_svg, "#FFFFFF", 18))
        self._icon_lbl.setStyleSheet(
            f"background-color: rgba({self._accent.red()}, {self._accent.green()}, {self._accent.blue()}, 45); "
            f"border: 1px solid {self._accent.name()}; border-radius: 10px;"
        )
        self._arrow_lbl.setPixmap(svg_to_pixmap(SVG_ARROW_RIGHT, "#F4F4F5", 14))
        self._arrow_lbl.setVisible(True)
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self._cursor_pos = QPointF(-200.0, -200.0)
        self._icon_lbl.setPixmap(svg_to_pixmap(self._icon_svg, self._accent.name(), 18))
        self._icon_lbl.setStyleSheet("background-color: #121217; border: 1px solid #1E1E24; border-radius: 10px;")
        self._arrow_lbl.setVisible(False)
        self.update()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        self._cursor_pos = event.position() if hasattr(event, "position") else QPointF(event.pos())
        self.update()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self._query)
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)

        if self._hover:
            bg = QColor("#0B0B0E")
            painter.setBrush(QBrush(bg))
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(rect, 14.0, 14.0)
            tint = QColor(self._accent.red(), self._accent.green(), self._accent.blue(), 20)
            painter.setBrush(QBrush(tint))
            painter.setPen(QPen(self._accent, 1.1))
            painter.drawRoundedRect(rect, 14.0, 14.0)
        else:
            painter.setBrush(QBrush(QColor("#0B0B0E")))
            painter.setPen(QPen(QColor("#18181D"), 1.0))
            painter.drawRoundedRect(rect, 14.0, 14.0)

        if self._hover and self._cursor_pos.x() > -100:
            spot = QRadialGradient(self._cursor_pos, 140.0)
            c_edge = QColor(self._accent)
            c_edge.setAlpha(110)
            spot.setColorAt(0.0, c_edge)
            spot.setColorAt(0.6, QColor(self._accent.red(), self._accent.green(), self._accent.blue(), 34))
            spot.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QBrush(spot), 1.3))
            painter.drawRoundedRect(rect, 14.0, 14.0)

        painter.end()


class AmbientParticlesWidget(QWidget):
    """Постоянный фоновый слой медленно летящих вверх звёздных частиц для всей вкладки «Диалог»."""

    def __init__(self, accent_hex: str = "#8B5CF6", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("AmbientParticlesWidget")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._accent = QColor(accent_hex)
        self._particles: List[List[float]] = []
        self._particle_phase: float = 0.0
        self._gravity_t: float = 0.0
        self._gravity_center: Optional[QPointF] = None
        rng = random.Random(42)
        total_particles = 54
        cols_n = 9
        rows_n = 6
        for idx in range(total_particles):
            gx = idx % cols_n
            gy = (idx // cols_n) % rows_n
            nx = (gx + rng.uniform(0.12, 0.88)) / cols_n
            ny = (gy + rng.uniform(0.12, 0.88)) / rows_n
            layer_roll = rng.random()
            if layer_roll < 0.55:
                sz = rng.uniform(1.0, 1.4)
                alpha_target = rng.uniform(0.10, 0.22)
                spd = rng.uniform(0.00035, 0.00062)
                sway_amp = rng.uniform(2.5, 3.8)
                has_glow = 0.0
            elif layer_roll < 0.80:
                sz = rng.uniform(1.4, 1.7)
                alpha_target = rng.uniform(0.20, 0.30)
                spd = rng.uniform(0.00062, 0.00095)
                sway_amp = rng.uniform(3.5, 5.0)
                has_glow = 0.0
            else:
                sz = rng.uniform(1.6, 2.4)
                alpha_target = rng.uniform(0.28, 0.45)
                spd = rng.uniform(0.00095, 0.00138)
                sway_amp = rng.uniform(4.2, 6.0)
                has_glow = 1.0
            sway_freq = rng.uniform(0.55, 1.15)
            phase_off = rng.uniform(0.0, math.tau)
            is_accent = 1.0 if rng.random() > 0.72 else 0.0
            self._particles.append([
                nx, ny, sz, spd, alpha_target, sway_amp, sway_freq, phase_off, is_accent, has_glow
            ])

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._step_particles)

    def set_accent_color(self, accent_hex: str) -> None:
        self._accent = QColor(accent_hex)
        self.update()

    def set_active(self, active: bool) -> None:
        if active:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def trigger_gravity_pulse(self, center: QPointF) -> None:
        self._gravity_center = QPointF(center)
        self._gravity_t = 1.0
        if not self._timer.isActive() and self.isVisible():
            self._timer.start()
        self.update()

    def _step_particles(self) -> None:
        self._particle_phase += 0.025
        if self._gravity_t > 0.0:
            self._gravity_t = max(0.0, self._gravity_t - (0.016 / 0.45))
        for p in self._particles:
            p[1] -= p[3]
            if p[1] < -0.02:
                p[1] = 1.02
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = max(1, self.width())
        h = max(1, self.height())
        pull_strength = math.sin(self._gravity_t * math.pi) if self._gravity_t > 0.0 else 0.0
        gc = self._gravity_center
        painter.setPen(Qt.PenStyle.NoPen)
        for nx, ny, sz, _spd, alpha_target, sway_amp, sway_freq, phase_off, is_accent, has_glow in self._particles:
            fade = 1.0
            if ny < 0.18:
                fade = max(0.0, ny / 0.18)
            elif ny > 0.85:
                fade = max(0.0, (1.0 - ny) / 0.15)
            eff_alpha = alpha_target * fade
            if eff_alpha <= 0.005:
                continue
            px = nx * w + math.sin(self._particle_phase * sway_freq + phase_off) * sway_amp
            py = ny * h
            if pull_strength > 0.001 and gc is not None:
                dx = gc.x() - px
                dy = gc.y() - py
                dist = math.hypot(dx, dy)
                if dist > 4.0:
                    pull_px = min(dist * 0.45, (15.0 + 10.0 * (1.0 - min(1.0, dist / 600.0))) * pull_strength)
                    px += (dx / dist) * pull_px
                    py += (dy / dist) * pull_px
            base_r, base_g, base_b = (
                (self._accent.red(), self._accent.green(), self._accent.blue())
                if is_accent > 0.5 else (255, 255, 255)
            )
            if has_glow > 0.5:
                glow_alpha = max(1, min(255, int(eff_alpha * 0.22 * 255)))
                painter.setBrush(QBrush(QColor(base_r, base_g, base_b, glow_alpha)))
                painter.drawEllipse(QPointF(px, py), sz * 1.4, sz * 1.4)
            core_alpha = max(1, min(255, int(eff_alpha * 255)))
            painter.setBrush(QBrush(QColor(base_r, base_g, base_b, core_alpha)))
            painter.drawEllipse(QPointF(px, py), sz / 2.0, sz / 2.0)
        painter.end()


class ChatEmptyStateWidget(QWidget):
    """Компактный приветственный экран в стиле Raycast / Linear с живой чёрной дырой и сеткой 2x2."""

    action_triggered = Signal(str)

    def __init__(self, accent_hex: str = "#8B5CF6", parent=None):
        super().__init__(parent)
        self._accent = QColor(accent_hex)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 16, 24, 16)
        outer.setSpacing(0)
        outer.addStretch(1)

        center_box = QWidget()
        center_box.setMaximumWidth(660)
        center_box.setStyleSheet("background: transparent;")
        center_box.setMouseTracking(True)
        c_lay = QVBoxLayout(center_box)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.setSpacing(0)
        c_lay.setAlignment(Qt.AlignCenter)

        self.core_widget = NoiraBlackHoleWidget(accent_hex=accent_hex, parent=center_box)
        c_lay.addWidget(self.core_widget, alignment=Qt.AlignCenter)
        c_lay.addSpacing(4)

        title = QLabel("NoiraLimai")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("color: #F4F4F5; font-size: 24px; font-weight: 700; background: transparent;")
        c_lay.addWidget(title)
        c_lay.addSpacing(8)

        status_row = QHBoxLayout()
        status_row.setSpacing(7)
        status_row.setAlignment(Qt.AlignCenter)
        self._status_dot = QFrame()
        self._status_dot.setFixedSize(6, 6)
        self._status_dot.setStyleSheet("background-color: #10B981; border-radius: 3px;")
        status_row.addWidget(self._status_dot)

        self.subtitle_lbl = QLabel("Готова к работе · CPU — · RAM —")
        self.subtitle_lbl.setAlignment(Qt.AlignCenter)
        self.subtitle_lbl.setStyleSheet("color: #71717A; font-size: 12px; background: transparent;")
        status_row.addWidget(self.subtitle_lbl)
        c_lay.addLayout(status_row)
        c_lay.addSpacing(32)

        grid_w = QWidget()
        grid_w.setFixedWidth(640)
        grid_w.setStyleSheet("background: transparent;")
        grid = QGridLayout(grid_w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)

        cards_spec: List[Tuple[str, str, str, str]] = [
            ("Оптимизировать память", "Занято — · Сбросить кэш", "очисти оперативную память", SVG_RAM),
            ("Состояние системы", "CPU — · GPU — · Логи ПК активны", "покажи состояние системы", SVG_ACTIVITY),
            ("Запустить сценарий", "Игровой режим и макросы ПК", "__OPEN_SCENARIOS__", SVG_SCENARIOS),
            ("Открыть NoiraMusic", "Продолжить Мою волну", "__OPEN_MUSIC__", SVG_MUSIC),
        ]
        self._cards: List[QuickActionSpotlightCard] = []
        for idx, (t, sub, q, svg) in enumerate(cards_spec):
            card = QuickActionSpotlightCard(t, sub, q, svg, accent_hex=accent_hex, parent=grid_w)
            card.clicked.connect(self.action_triggered.emit)
            self._cards.append(card)
            grid.addWidget(card, idx // 2, idx % 2)

        c_lay.addWidget(grid_w)
        outer.addWidget(center_box, 0, Qt.AlignHCenter)
        outer.addStretch(1)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        pos = event.position() if hasattr(event, "position") else QPointF(event.pos())
        w = max(1.0, float(self.width()))
        h = max(1.0, float(self.height()))
        nx = (pos.x() / w) * 2.0 - 1.0
        ny = (pos.y() / h) * 2.0 - 1.0
        self.core_widget.set_cursor_parallax(nx, ny)
        super().mouseMoveEvent(event)

    def update_live_telemetry(self, *, cpu_pct: int, cpu_temp: int, ram_pct: int, ram_used_gb: float, ram_total_gb: float, gpu_temp: int) -> None:
        self.subtitle_lbl.setText(f"Готова к работе · CPU {cpu_temp}°C · RAM {ram_pct}%")
        if len(self._cards) >= 2:
            self._cards[0].set_subtitle(f"Занято {ram_used_gb:.1f} / {ram_total_gb:.0f} ГБ · Сбросить кэш")
            self._cards[1].set_subtitle(f"CPU {cpu_pct}% · GPU {gpu_temp}°C · Логи ПК активны")

    def update_last_track(self, track_line: str) -> None:
        if len(self._cards) >= 4:
            self._cards[3].set_subtitle(track_line.strip() if track_line.strip() else "Продолжить Мою волну")

    def set_accent_color(self, accent_hex: str) -> None:
        self._accent = QColor(accent_hex)
        self.core_widget.set_accent_color(accent_hex)
        for c in self._cards:
            c.set_accent_color(accent_hex)
        self.update()

    def set_subtitle(self, text: str) -> None:
        self.subtitle_lbl.setText(text)

    def set_voice_listening(self, listening: bool) -> None:
        self.core_widget.set_listening(listening)

    def set_animations_active(self, active: bool) -> None:
        self.core_widget.set_active(active)
