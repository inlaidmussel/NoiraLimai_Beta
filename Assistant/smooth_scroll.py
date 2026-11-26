"""
smooth_scroll.py - Модуль плавной кинетической / инерционной прокрутки для PySide6.
Обеспечивает мягкий 60 FPS скроллинг (lerp-интерполяция) в стилистике современных macOS / браузеров.
"""

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt, QTimer, QObject, QEvent
from PySide6.QtWidgets import QScrollArea, QFrame


class SmoothScrollArea(QScrollArea):
    """
    Кастомный QScrollArea с плавной инерционной 60 FPS прокруткой.
    Накапливает смещение колесика мыши и плавно интерполирует
    положение вертикального scrollbar с коэффициентом lerp 0.20.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.NoFrame)
        self._target_value = 0.0
        self._current_value = 0.0
        self._user_scrolled_up = False
        self._smooth_timer = QTimer(self)
        self._smooth_timer.setInterval(16)  # ~60 FPS
        self._smooth_timer.timeout.connect(self._on_smooth_scroll_step)

        sb = self.verticalScrollBar()
        if sb:
            sb.valueChanged.connect(self._on_scrollbar_value_changed)

    def _on_scrollbar_value_changed(self, val: int):
        sb = self.verticalScrollBar()
        if sb and val >= sb.maximum() - 25:
            self._user_scrolled_up = False

    def scroll_to_bottom(self, force: bool = False):
        """Плавная прокрутка к низу с защитой от перехвата ручного скролла пользователя."""
        if force:
            self._user_scrolled_up = False
        if self._user_scrolled_up:
            return
        sb = self.verticalScrollBar()
        if not sb or sb.maximum() <= 0:
            return
        self._target_value = float(sb.maximum())
        if not self._smooth_timer.isActive():
            self._current_value = float(sb.value())
            self._smooth_timer.start()

    def wheelEvent(self, event: QtGui.QWheelEvent):
        sb = self.verticalScrollBar()
        if not sb or sb.maximum() <= 0:
            super().wheelEvent(event)
            return

        delta = event.angleDelta().y()
        if delta == 0:
            delta = event.pixelDelta().y()
        if delta == 0:
            super().wheelEvent(event)
            return

        if delta > 0:
            # Пользователь вручную крутит колесико вверх — блокируем автоскролл
            self._user_scrolled_up = True
        else:
            if sb.value() >= sb.maximum() - 30:
                self._user_scrolled_up = False

        if not self._smooth_timer.isActive():
            self._current_value = float(sb.value())
            self._target_value = float(sb.value())

        # Стандартный клик колесика (120) преобразуем в мягкий шаг 105px
        step = - (delta / 120.0) * 105.0
        self._target_value = max(0.0, min(float(sb.maximum()), self._target_value + step))

        if not self._smooth_timer.isActive():
            self._smooth_timer.start()

        event.accept()

    def _on_smooth_scroll_step(self):
        sb = self.verticalScrollBar()
        if not sb:
            self._smooth_timer.stop()
            return

        diff = self._target_value - self._current_value
        if abs(diff) < 0.7:
            self._current_value = self._target_value
            sb.setValue(int(round(self._target_value)))
            self._smooth_timer.stop()
            return

        # Коэффициент lerp 0.20 для шелковистой кинетики
        self._current_value += diff * 0.20
        sb.setValue(int(round(self._current_value)))


class SmoothScrollFilter(QObject):
    """
    Event filter, который можно установить на существующий QScrollArea или его viewport
    для включения плавной прокрутки.
    """
    def __init__(self, scroll_area: QScrollArea):
        super().__init__(scroll_area)
        self.scroll_area = scroll_area
        self._target_value = 0.0
        self._current_value = 0.0
        self._smooth_timer = QTimer(self)
        self._smooth_timer.setInterval(16)
        self._smooth_timer.timeout.connect(self._on_smooth_scroll_step)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Wheel:
            sb = self.scroll_area.verticalScrollBar()
            if not sb or sb.maximum() <= 0:
                return False

            wheel_ev: QtGui.QWheelEvent = event
            delta = wheel_ev.angleDelta().y()
            if delta == 0:
                delta = wheel_ev.pixelDelta().y()
            if delta == 0:
                return False

            if not self._smooth_timer.isActive():
                self._current_value = float(sb.value())
                self._target_value = float(sb.value())

            step = - (delta / 120.0) * 105.0
            self._target_value = max(0.0, min(float(sb.maximum()), self._target_value + step))

            if not self._smooth_timer.isActive():
                self._smooth_timer.start()

            return True

        return super().eventFilter(watched, event)

    def _on_smooth_scroll_step(self):
        sb = self.scroll_area.verticalScrollBar()
        if not sb:
            self._smooth_timer.stop()
            return

        diff = self._target_value - self._current_value
        if abs(diff) < 0.7:
            self._current_value = self._target_value
            sb.setValue(int(round(self._target_value)))
            self._smooth_timer.stop()
            return

        self._current_value += diff * 0.20
        sb.setValue(int(round(self._current_value)))


def apply_smooth_scroll(scroll_area: QScrollArea):
    """Устанавливает фильтр плавной прокрутки на QScrollArea и его viewport."""
    flt = SmoothScrollFilter(scroll_area)
    scroll_area.installEventFilter(flt)
    if scroll_area.viewport():
        scroll_area.viewport().installEventFilter(flt)
    scroll_area._smooth_scroll_filter = flt
    return flt
