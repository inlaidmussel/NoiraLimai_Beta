"""Noira Universal Drop-Zone plugin — floating OLED right-edge drag-and-drop shelf."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QCursor, QGuiApplication, QImage
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

try:
    from core.plugin_manager import BasePlugin
except ImportError:
    from Assistant.core.plugin_manager import BasePlugin

logger = logging.getLogger("NoiraDropZone")

VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".flv"}
AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".opus"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
ARCHIVE_EXTS = {".zip", ".rar", ".7z", ".tar", ".gz"}
DOC_EXTS = {".pdf", ".doc", ".docx", ".txt", ".md", ".csv", ".xlsx", ".json", ".py", ".js", ".ts"}


def classify_drop_payload(
    local_paths: List[str],
    urls: List[str],
    text: str,
) -> Tuple[str, str, List[Dict[str, str]]]:
    """Classify mime payload into (kind, title, slots[action_id, label, hint, color])."""
    if local_paths:
        p = Path(local_paths[0])
        ext = p.suffix.lower()
        name = p.name if len(local_paths) == 1 else f"{len(local_paths)} объекта(ов)"
        if p.is_dir():
            return (
                "folder",
                name,
                [
                    {"id": "zip_archive", "label": "Создать ZIP-архив", "hint": "Сжать папку рядом", "color": "#8B5CF6"},
                    {"id": "open_folder", "label": "Открыть в Проводнике", "hint": "Показать содержимое", "color": "#A1A1AA"},
                    {"id": "copy_path", "label": "Копировать путь", "hint": "В буфер обмена", "color": "#10B981"},
                ],
            )
        if ext in VIDEO_EXTS:
            return (
                "video",
                name,
                [
                    {"id": "extract_mp3", "label": "Извлечь MP3", "hint": "ffmpeg → аудиофайл", "color": "#8B5CF6"},
                    {"id": "compress_video", "label": "Сжать видео", "hint": "H.264 CRF 28", "color": "#F59E0B"},
                    {"id": "send_telegram", "label": "Отправить в Telegram", "hint": "Через AgentCourier", "color": "#10B981"},
                    {"id": "copy_path", "label": "Копировать путь", "hint": "В буфер обмена", "color": "#A1A1AA"},
                ],
            )
        if ext in AUDIO_EXTS:
            return (
                "audio",
                name,
                [
                    {"id": "open_music", "label": "В NoiraMusic", "hint": "Добавить и включить", "color": "#8B5CF6"},
                    {"id": "convert_mp3", "label": "Конвертировать в MP3", "hint": "ffmpeg 320 kbps", "color": "#F59E0B"},
                    {"id": "send_telegram", "label": "Отправить в Telegram", "hint": "Через AgentCourier", "color": "#10B981"},
                    {"id": "copy_path", "label": "Копировать путь", "hint": "В буфер обмена", "color": "#A1A1AA"},
                ],
            )
        if ext in IMAGE_EXTS:
            return (
                "image",
                name,
                [
                    {"id": "convert_png", "label": "Сохранить как PNG", "hint": "Конвертация Qt", "color": "#8B5CF6"},
                    {"id": "save_inbox", "label": "В NoiraInbox/Images", "hint": "Сохранить копию", "color": "#F59E0B"},
                    {"id": "send_telegram", "label": "Отправить в Telegram", "hint": "Через AgentCourier", "color": "#10B981"},
                    {"id": "copy_path", "label": "Копировать путь", "hint": "В буфер обмена", "color": "#A1A1AA"},
                ],
            )
        if ext == ".zip":
            return (
                "archive",
                name,
                [
                    {"id": "unzip_here", "label": "Распаковать рядом", "hint": "Извлечь ZIP", "color": "#8B5CF6"},
                    {"id": "send_telegram", "label": "Отправить в Telegram", "hint": "Через AgentCourier", "color": "#10B981"},
                    {"id": "copy_path", "label": "Копировать путь", "hint": "В буфер обмена", "color": "#A1A1AA"},
                ],
            )
        return (
            "file",
            name,
            [
                {"id": "zip_archive", "label": "Создать ZIP", "hint": "Упаковать рядом", "color": "#8B5CF6"},
                {"id": "save_inbox", "label": "В NoiraInbox", "hint": "Отсортировать копию", "color": "#F59E0B"},
                {"id": "send_telegram", "label": "Отправить в Telegram", "hint": "Через AgentCourier", "color": "#10B981"},
                {"id": "copy_path", "label": "Копировать путь", "hint": "В буфер обмена", "color": "#A1A1AA"},
            ],
        )

    clean_urls = [u for u in urls if u.startswith(("http://", "https://"))]
    clean_text = (text or "").strip()
    if not clean_urls and clean_text.startswith(("http://", "https://")) and "\n" not in clean_text:
        clean_urls = [clean_text]

    if clean_urls:
        return (
            "url",
            clean_urls[0][:34] + ("…" if len(clean_urls[0]) > 34 else ""),
            [
                {"id": "ytdlp_download", "label": "Скачать (yt-dlp)", "hint": "Видео/аудио в Загрузки", "color": "#8B5CF6"},
                {"id": "save_link_inbox", "label": "Сохранить ссылку", "hint": "NoiraInbox/Docs/links.txt", "color": "#F59E0B"},
                {"id": "open_url", "label": "Открыть в браузере", "hint": "Перейти по ссылке", "color": "#10B981"},
                {"id": "copy_text", "label": "Копировать URL", "hint": "В буфер обмена", "color": "#A1A1AA"},
            ],
        )

    if clean_text:
        is_code = any(tok in clean_text for tok in ("def ", "class ", "import ", "function ", "{", "};", "SELECT "))
        kind = "code" if is_code else "text"
        return (
            kind,
            "Фрагмент кода" if is_code else "Текст",
            [
                {"id": "save_text_file", "label": "Сохранить в файл", "hint": f"NoiraInbox/Docs (.{'py' if is_code else 'txt'})", "color": "#8B5CF6"},
                {"id": "send_text_chat", "label": "В диалог Ноиры", "hint": "Вставить в чат", "color": "#10B981"},
                {"id": "copy_text", "label": "Копировать текст", "hint": "В буфер обмена", "color": "#A1A1AA"},
            ],
        )

    return ("idle", "Перетащи файл, ссылку или код", [])


class _DropSlotCard(QFrame):
    """Large contextual drop-action card accepting direct mouse drop."""

    slot_dropped = Signal(str)

    def __init__(self, slot: Dict[str, str], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.action_id = slot["id"]
        self._accent = slot.get("color", "#8B5CF6")
        self.setAcceptDrops(True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._set_highlight(False)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(2)

        top = QHBoxLayout()
        top.setSpacing(8)
        dot = QLabel()
        dot.setFixedSize(7, 7)
        dot.setStyleSheet(f"background-color: {self._accent}; border-radius: 3px; border: none;")
        lbl = QLabel(slot.get("label", ""))
        lbl.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 600; background: transparent; border: none;")
        top.addWidget(dot)
        top.addWidget(lbl, 1)
        lay.addLayout(top)

        hint = QLabel(slot.get("hint", ""))
        hint.setStyleSheet("color: #71717A; font-size: 10px; background: transparent; border: none; padding-left: 15px;")
        lay.addWidget(hint)

    def _set_highlight(self, active: bool) -> None:
        if active:
            self.setStyleSheet(
                f"QFrame {{ background-color: #181822; border: 1px solid {self._accent}; border-radius: 10px; }}"
            )
        else:
            self.setStyleSheet(
                "QFrame { background-color: #121217; border: 1px solid #1E1E26; border-radius: 10px; }"
                f"QFrame:hover {{ background-color: #16161F; border: 1px solid {self._accent}; }}"
            )

    def dragEnterEvent(self, event) -> None:
        self._set_highlight(True)
        event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        self._set_highlight(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        self._set_highlight(False)
        event.acceptProposedAction()
        self.slot_dropped.emit(self.action_id)


class DropZoneOverlay(QWidget):
    """Floating right-edge OLED drop capsule with smooth slide/fade animation."""

    action_triggered = Signal(str, dict)

    PANEL_W = 248

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAcceptDrops(True)
        self.setWindowTitle("Noira Drop-Zone")

        self._last_payload: Dict[str, Any] = {"local_paths": [], "urls": [], "text": ""}
        self._manual_open: bool = False
        self._anim: Optional[QPropertyAnimation] = None
        self._fade_anim: Optional[QPropertyAnimation] = None

        self._build_ui()

        self._edge_timer = QTimer(self)
        self._edge_timer.setInterval(110)
        self._edge_timer.timeout.connect(self._check_screen_edge_drag)

        self._auto_hide_timer = QTimer(self)
        self._auto_hide_timer.setSingleShot(True)
        self._auto_hide_timer.setInterval(1800)
        self._auto_hide_timer.timeout.connect(self._maybe_auto_hide)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        self._card = QFrame(self)
        self._card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._card.setStyleSheet(
            "QFrame { background-color: rgba(11, 11, 14, 245); border: 1px solid #1E1E26; border-radius: 14px; }"
        )
        cl = QVBoxLayout(self._card)
        cl.setContentsMargins(14, 14, 14, 14)
        cl.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        dot = QLabel()
        dot.setFixedSize(7, 7)
        dot.setStyleSheet("background-color: #8B5CF6; border-radius: 3px; border: none;")
        title = QLabel("DROP-ZONE")
        title.setStyleSheet(
            "color: #A1A1AA; font-family: 'JetBrains Mono', monospace; "
            "font-size: 10px; font-weight: 700; letter-spacing: 0.8px; background: transparent; border: none;"
        )
        close_b = QPushButton("×")
        close_b.setFixedSize(20, 20)
        close_b.setCursor(Qt.CursorShape.PointingHandCursor)
        close_b.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #71717A; font-size: 14px; }"
            "QPushButton:hover { color: #FFFFFF; }"
        )
        close_b.clicked.connect(self.hide_animated)
        hdr.addWidget(dot)
        hdr.addWidget(title, 1)
        hdr.addWidget(close_b)
        cl.addLayout(hdr)

        self._kind_lbl = QLabel("Перетащи файл, ссылку или код")
        self._kind_lbl.setWordWrap(True)
        self._kind_lbl.setStyleSheet(
            "color: #E4E4E7; font-size: 12px; font-weight: 500; background: transparent; border: none;"
        )
        cl.addWidget(self._kind_lbl)

        self._slots_box = QVBoxLayout()
        self._slots_box.setSpacing(8)
        cl.addLayout(self._slots_box)

        outer.addWidget(self._card)
        self.setFixedWidth(self.PANEL_W)

    def start_edge_watch(self) -> None:
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            self._edge_timer.start()

    def stop_edge_watch(self) -> None:
        self._edge_timer.stop()
        self._auto_hide_timer.stop()

    def _target_geometry(self) -> Tuple[QPoint, QPoint]:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen is not None else self.geometry()
        self.adjustSize()
        h = max(160, self.sizeHint().height())
        y = geo.center().y() - h // 2
        shown = QPoint(geo.right() - self.PANEL_W - 10, y)
        hidden = QPoint(geo.right() + 14, y)
        return shown, hidden

    def show_animated(self, manual: bool = False) -> None:
        self._manual_open = bool(manual)
        self._auto_hide_timer.stop()
        shown, hidden = self._target_geometry()
        if not self.isVisible():
            self.setWindowOpacity(0.0)
            self.move(hidden)
            self.show()

        self._animate_to(shown, 1.0, 220)

    def hide_animated(self) -> None:
        self._manual_open = False
        self._auto_hide_timer.stop()
        if not self.isVisible():
            return
        _shown, hidden = self._target_geometry()
        self._animate_to(hidden, 0.0, 200, hide_on_done=True)

    def toggle_manual(self) -> None:
        if self.isVisible():
            self.hide_animated()
        else:
            self._set_slots("idle", "Перетащи файл, ссылку или код", [])
            self.show_animated(manual=True)

    def _ensure_edge_strip(self) -> QWidget:
        strip = getattr(self, "_edge_strip", None)
        if strip is None:
            strip = QWidget(None)
            strip.setWindowFlags(
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.Tool
            )
            strip.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            strip.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            strip.setFixedSize(4, 90)
            strip.setStyleSheet(
                "background: qlineargradient(x1:0, y1:0, x2:0, y2:1, "
                "stop:0 rgba(139,92,246,40), stop:0.5 rgba(139,92,246,230), stop:1 rgba(139,92,246,40)); "
                "border-radius: 2px;"
            )
            self._edge_strip = strip
        return strip

    def _animate_to(self, end_pos: QPoint, end_op: float, dur_ms: int, hide_on_done: bool = False) -> None:
        for attr in ("_anim", "_fade_anim"):
            old = getattr(self, attr, None)
            if old is not None:
                try:
                    old.stop()
                except Exception:
                    pass
        pa = QPropertyAnimation(self, b"pos", self)
        pa.setDuration(dur_ms)
        pa.setStartValue(self.pos())
        pa.setEndValue(end_pos)
        pa.setEasingCurve(QEasingCurve.Type.OutCubic if hide_on_done else QEasingCurve.Type.OutBack)
        fa = QPropertyAnimation(self, b"windowOpacity", self)
        fa.setDuration(dur_ms)
        fa.setStartValue(float(self.windowOpacity()))
        fa.setEndValue(end_op)
        fa.setEasingCurve(QEasingCurve.Type.OutCubic)
        if hide_on_done:
            fa.finished.connect(self.hide)
        self._anim = pa
        self._fade_anim = fa
        pa.start()
        fa.start()

    def _check_screen_edge_drag(self) -> None:
        buttons = QApplication.mouseButtons()
        strip = getattr(self, "_edge_strip", None)
        if not (buttons & Qt.MouseButton.LeftButton):
            if strip is not None and strip.isVisible():
                strip.hide()
            return
        pos = QCursor.pos()
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.geometry()
        dist_right = geo.right() - pos.x()
        if not self.isVisible():
            if dist_right <= 12:
                st = self._ensure_edge_strip()
                st.move(geo.right() - 4, geo.center().y() - 45)
                if not st.isVisible():
                    st.show()
                if dist_right <= 4 or st.geometry().adjusted(-8, -10, 4, 10).contains(pos):
                    st.hide()
                    self._set_slots("idle", "Перетащи файл, ссылку или код", [])
                    self.show_animated(manual=False)
            elif strip is not None and strip.isVisible() and dist_right > 36:
                strip.hide()

    def _maybe_auto_hide(self) -> None:
        if self._manual_open:
            return
        if not self.geometry().contains(QCursor.pos()):
            self.hide_animated()

    def _extract_mime(self, md: Any) -> Dict[str, Any]:
        local_paths: List[str] = []
        urls: List[str] = []
        text = ""
        if md is not None:
            if md.hasUrls():
                for u in md.urls():
                    if u.isLocalFile():
                        local_paths.append(u.toLocalFile())
                    else:
                        urls.append(u.toString())
            if md.hasText():
                text = md.text()
        return {"local_paths": local_paths, "urls": urls, "text": text}

    def _set_slots(self, _kind: str, title: str, slots: List[Dict[str, str]]) -> None:
        while self._slots_box.count():
            it = self._slots_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self._kind_lbl.setText(title)
        for s in slots:
            card = _DropSlotCard(s, self._card)
            card.slot_dropped.connect(self._on_slot_dropped)
            self._slots_box.addWidget(card)
        self.adjustSize()
        if self.isVisible():
            shown, _ = self._target_geometry()
            self.move(shown)

    def _on_slot_dropped(self, action_id: str) -> None:
        payload = dict(self._last_payload)
        self.action_triggered.emit(action_id, payload)
        self._auto_hide_timer.stop()
        QTimer.singleShot(250, self.hide_animated)

    def dragEnterEvent(self, event) -> None:
        self._auto_hide_timer.stop()
        payload = self._extract_mime(event.mimeData())
        self._last_payload = payload
        kind, title, slots = classify_drop_payload(
            payload["local_paths"], payload["urls"], payload["text"]
        )
        self._set_slots(kind, title, slots)
        event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        self._auto_hide_timer.start()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        payload = self._extract_mime(event.mimeData())
        self._last_payload = payload
        _kind, _title, slots = classify_drop_payload(
            payload["local_paths"], payload["urls"], payload["text"]
        )
        if slots:
            self.action_triggered.emit(slots[0]["id"], payload)
        event.acceptProposedAction()
        QTimer.singleShot(250, self.hide_animated)


class DropZonePlugin(BasePlugin):
    """Isolated Noira SDK plugin for Universal Drop-Zone."""

    def __init__(self, manifest: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(manifest)
        self.overlay: Optional[DropZoneOverlay] = None
        self._pool: Optional[ThreadPoolExecutor] = None
        self.inbox_root = Path.home() / "Downloads" / "NoiraInbox"

    def on_start(self) -> None:
        super().on_start()
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="NoiraDropZone")
        if QApplication.instance() is not None and not os.environ.get("PYTEST_CURRENT_TEST"):
            self.overlay = DropZoneOverlay()
            self.overlay.action_triggered.connect(self.execute_action_async)
            self.overlay.start_edge_watch()

    def on_stop(self) -> None:
        if self.overlay is not None:
            try:
                self.overlay.stop_edge_watch()
                self.overlay.hide()
                self.overlay.deleteLater()
            except Exception:
                pass
            self.overlay = None
        if self._pool is not None:
            try:
                self._pool.shutdown(wait=False)
            except Exception:
                pass
            self._pool = None
        super().on_stop()

    def on_event(self, event_name: str, payload: Dict[str, Any]) -> None:
        if not self.is_running:
            return
        if event_name == "drop_zone.toggle" and self.overlay is not None:
            self.overlay.toggle_manual()
        elif event_name == "drop_zone.show" and self.overlay is not None:
            self.overlay.show_animated(manual=True)

    def execute_action_async(self, action_id: str, payload: Dict[str, Any]) -> None:
        if self._pool is None:
            self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="NoiraDropZone")
        self._pool.submit(self._run_action, action_id, payload)

    def _emit_result(self, ok: bool, action_id: str, message: str) -> None:
        if self.event_bus is None:
            return
        ev_name = "drop_zone.action_completed" if ok else "drop_zone.action_failed"
        self.event_bus.publish(ev_name, {"action": action_id, "message": message})
        self.event_bus.publish(
            "guard.notify_request",
            {
                "source": "Drop-Zone",
                "dedup_key": f"dz:{action_id}:{message[:20]}",
                "title": "Drop-Zone" if ok else "Drop-Zone · Подсказка",
                "message": message,
                "severity": "info" if ok else "warning",
            },
        )

    def _run_action(self, action_id: str, payload: Dict[str, Any]) -> None:
        paths: List[str] = list(payload.get("local_paths") or [])
        urls: List[str] = list(payload.get("urls") or [])
        text: str = str(payload.get("text") or "").strip()
        src = Path(paths[0]) if paths else None

        try:
            if action_id == "copy_path" and src is not None:
                cb = QApplication.clipboard()
                if cb is not None:
                    cb.setText(str(src))
                self._emit_result(True, action_id, f"Путь скопирован: {src.name}")
                return

            if action_id == "copy_text":
                val = urls[0] if urls else text
                cb = QApplication.clipboard()
                if cb is not None:
                    cb.setText(val)
                self._emit_result(True, action_id, "Скопировано в буфер обмена.")
                return

            if action_id == "send_telegram" and src is not None:
                if self.event_bus is not None:
                    self.event_bus.publish("courier.send_file_request", {"path": str(src)})
                self._emit_result(True, action_id, f"Передано в Telegram: {src.name}")
                return

            if action_id == "save_inbox" and src is not None:
                if self.event_bus is not None:
                    self.event_bus.publish("courier.file_received", {"saved_to": str(src)})
                self._emit_result(True, action_id, f"Отсортировано в NoiraInbox: {src.name}")
                return

            if action_id == "open_folder" and src is not None:
                if os.name == "nt":
                    os.startfile(str(src))
                self._emit_result(True, action_id, f"Открыта папка: {src.name}")
                return

            if action_id == "zip_archive" and src is not None:
                dest_zip = src.parent / f"{src.stem}.zip"
                with zipfile.ZipFile(str(dest_zip), "w", zipfile.ZIP_DEFLATED) as zf:
                    if src.is_dir():
                        for f in src.rglob("*"):
                            if f.is_file():
                                zf.write(str(f), str(f.relative_to(src)))
                    else:
                        zf.write(str(src), src.name)
                self._emit_result(True, action_id, f"Создан архив: {dest_zip.name}")
                return

            if action_id == "unzip_here" and src is not None:
                dest_dir = src.parent / src.stem
                dest_dir.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(str(src), "r") as zf:
                    zf.extractall(str(dest_dir))
                self._emit_result(True, action_id, f"Распаковано в: {dest_dir.name}")
                return

            if action_id == "convert_png" and src is not None:
                img = QImage(str(src))
                if img.isNull():
                    self._emit_result(False, action_id, "Не удалось прочитать изображение.")
                    return
                out = src.with_suffix(".png")
                img.save(str(out), "PNG")
                self._emit_result(True, action_id, f"Сохранено: {out.name}")
                return

            if action_id in ("extract_mp3", "convert_mp3") and src is not None:
                if shutil.which("ffmpeg") is None:
                    self._emit_result(False, action_id, "ffmpeg не найден в PATH — установите его через «Утилиты».")
                    return
                out = src.with_suffix(".mp3")
                if out == src:
                    out = src.with_name(f"{src.stem}_converted.mp3")
                subprocess.run(
                    ["ffmpeg", "-y", "-i", str(src), "-vn", "-ab", "320k", str(out)],
                    capture_output=True,
                    check=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                self._emit_result(True, action_id, f"Готово: {out.name}")
                return

            if action_id == "compress_video" and src is not None:
                if shutil.which("ffmpeg") is None:
                    self._emit_result(False, action_id, "ffmpeg не найден в PATH — установите его через «Утилиты».")
                    return
                out = src.with_name(f"{src.stem}_compressed.mp4")
                subprocess.run(
                    ["ffmpeg", "-y", "-i", str(src), "-vcodec", "libx264", "-crf", "28", str(out)],
                    capture_output=True,
                    check=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                self._emit_result(True, action_id, f"Видео сжато: {out.name}")
                return

            if action_id == "ytdlp_download":
                url = urls[0] if urls else text
                if shutil.which("yt-dlp") is None:
                    self._emit_result(False, action_id, "yt-dlp не найден в PATH — установите его через «Утилиты».")
                    return
                dl_dir = Path.home() / "Downloads"
                subprocess.run(
                    ["yt-dlp", "-P", str(dl_dir), url],
                    capture_output=True,
                    check=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                self._emit_result(True, action_id, "Загрузка yt-dlp завершена (Downloads).")
                return

            if action_id == "save_link_inbox":
                url = urls[0] if urls else text
                docs = self.inbox_root / "Docs"
                docs.mkdir(parents=True, exist_ok=True)
                lf = docs / "links.txt"
                ts = datetime.now().strftime("%Y-%m-%d %H:%M")
                with open(lf, "a", encoding="utf-8") as fh:
                    fh.write(f"[{ts}] {url}\n")
                self._emit_result(True, action_id, "Ссылка сохранена в NoiraInbox/Docs/links.txt")
                return

            if action_id == "open_url":
                url = urls[0] if urls else text
                if os.name == "nt":
                    os.startfile(url)
                self._emit_result(True, action_id, "Открыто в браузере.")
                return

            if action_id == "save_text_file":
                is_code = any(tok in text for tok in ("def ", "class ", "import ", "function ", "{", "};"))
                ext = ".py" if is_code else ".txt"
                docs = self.inbox_root / "Docs"
                docs.mkdir(parents=True, exist_ok=True)
                out = docs / f"drop_{int(time.time())}{ext}"
                out.write_text(text, encoding="utf-8")
                self._emit_result(True, action_id, f"Сохранено: {out.name}")
                return

            if action_id == "open_music" and src is not None:
                mw = self.app_context.get("main_window")
                mpv = getattr(mw, "music_player_view", None) if mw is not None else None
                if mpv is not None and hasattr(mpv, "add_external_files"):
                    mpv.add_external_files([str(src)])
                self._emit_result(True, action_id, f"Добавлено в NoiraMusic: {src.name}")
                return

            if action_id == "send_text_chat":
                mw = self.app_context.get("main_window")
                if mw is not None and hasattr(mw, "chat_input"):
                    mw.chat_input.setPlainText(text)
                self._emit_result(True, action_id, "Текст передан в диалог Ноиры.")
                return

            self._emit_result(False, action_id, f"Неизвестное действие: {action_id}")
        except Exception as exc:
            self._emit_result(False, action_id, str(exc)[:140])


def create_plugin(manifest: Dict[str, Any]) -> DropZonePlugin:
    return DropZonePlugin(manifest)
