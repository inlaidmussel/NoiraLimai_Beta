"""OLED dialog for picking a running Windows process or executable file."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import psutil
except Exception:  # pragma: no cover
    psutil = None

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


def list_running_processes_for_picker() -> List[Dict[str, Any]]:
    """Return deduplicated running processes sorted by memory usage descending."""
    if psutil is None:
        return []
    grouped: Dict[str, Dict[str, Any]] = {}
    for proc in psutil.process_iter(["pid", "name", "exe", "memory_info"]):
        try:
            name = str(proc.info.get("name") or "").strip()
            if not name or name.lower() in ("system idle process", "system", "registry"):
                continue
            key = name.lower()
            exe = ""
            try:
                exe = str(proc.info.get("exe") or "").strip()
            except Exception:
                exe = ""
            mem_info = proc.info.get("memory_info")
            rss_mb = (float(mem_info.rss) / (1024.0 * 1024.0)) if mem_info is not None else 0.0
            entry = grouped.get(key)
            if entry is None:
                grouped[key] = {
                    "name": name,
                    "exe": exe,
                    "count": 1,
                    "ram_mb": rss_mb,
                    "pid": int(proc.info.get("pid") or 0),
                }
            else:
                entry["count"] += 1
                entry["ram_mb"] += rss_mb
                if not entry["exe"] and exe:
                    entry["exe"] = exe
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
            continue
        except Exception:
            continue

    items = list(grouped.values())
    items.sort(key=lambda x: (-float(x["ram_mb"]), x["name"].lower()))
    return items


class ProcessPickerDialog(QDialog):
    """Sleek OLED modal picker showing live running processes with search."""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        *,
        title: str = "Выбор процесса из списка задач",
        return_full_path: bool = False,
        processes: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(520, 440)
        self._return_full_path = bool(return_full_path)
        self._selected_value: str = ""
        self._all_items: List[Dict[str, Any]] = []

        self.setStyleSheet(
            "QDialog { background-color: #050507; color: #F4F4F5; border: 1px solid #1E1E26; }"
            "QLabel { color: #A1A1AA; font-size: 12px; background: transparent; }"
            "QLineEdit { background-color: #121217; color: #F4F4F5; border: 1px solid #22222A; "
            "border-radius: 8px; padding: 7px 10px; font-size: 12px; }"
            "QLineEdit:focus { border-color: #8B5CF6; }"
            "QListWidget { background-color: #0B0B0E; color: #F4F4F5; border: 1px solid #18181D; "
            "border-radius: 10px; padding: 4px; outline: none; font-size: 12px; }"
            "QListWidget::item { padding: 8px 10px; border-radius: 7px; }"
            "QListWidget::item:hover { background-color: #15151D; }"
            "QListWidget::item:selected { background-color: rgba(139, 92, 246, 0.25); color: #FFFFFF; }"
            "QPushButton { background-color: #121217; color: #E4E4E7; border: 1px solid #22222A; "
            "border-radius: 8px; padding: 6px 14px; font-size: 12px; }"
            "QPushButton:hover { background-color: #1B1B24; border-color: #343442; color: #FFFFFF; }"
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hdr = QLabel(title)
        hdr.setStyleSheet("color: #F4F4F5; font-size: 14px; font-weight: 600;")
        lay.addWidget(hdr)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Поиск по имени процесса или пути (например, chrome, steam, cs2)...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._render_list)
        top_row.addWidget(self.search_input, 1)

        self.refresh_btn = QPushButton("Обновить")
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self._reload_processes)
        top_row.addWidget(self.refresh_btn)
        lay.addLayout(top_row)

        self.list_widget = QListWidget()
        self.list_widget.itemDoubleClicked.connect(self._accept_item)
        lay.addWidget(self.list_widget, 1)

        self.count_label = QLabel("")
        self.count_label.setStyleSheet("color: #71717A; font-size: 11px;")
        lay.addWidget(self.count_label)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        cancel_btn = QPushButton("Отмена")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        self.select_btn = QPushButton("Выбрать")
        self.select_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.select_btn.setStyleSheet(
            "QPushButton { background-color: #8B5CF6; color: #FFFFFF; border: 1px solid #9F7AEA; "
            "border-radius: 8px; padding: 6px 18px; font-size: 12px; font-weight: 600; }"
            "QPushButton:hover { background-color: #7C3AED; }"
        )
        self.select_btn.clicked.connect(self._accept_current)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(self.select_btn)
        lay.addLayout(btn_row)

        if processes is not None:
            self._all_items = list(processes)
            self._render_list("")
        else:
            self._reload_processes()

    def _reload_processes(self) -> None:
        self._all_items = list_running_processes_for_picker()
        self._render_list(self.search_input.text())

    def _render_list(self, query: str) -> None:
        q = str(query or "").strip().lower()
        self.list_widget.clear()
        shown = 0
        for p in self._all_items:
            name = str(p.get("name") or "")
            exe = str(p.get("exe") or "")
            hay = f"{name} {exe}".lower()
            if q and q not in hay:
                continue
            count = int(p.get("count") or 1)
            ram_mb = float(p.get("ram_mb") or 0.0)
            parts = []
            if count > 1:
                parts.append(f"{count} проц.")
            parts.append(f"{ram_mb:.0f} МБ")
            if exe:
                short_exe = exe if len(exe) <= 56 else ("..." + exe[-53:])
                parts.append(short_exe)
            item = QListWidgetItem(f"{name}   —   {' · '.join(parts)}")
            chosen_val = exe if (self._return_full_path and exe) else name
            item.setData(Qt.ItemDataRole.UserRole, chosen_val)
            item.setToolTip(exe or name)
            self.list_widget.addItem(item)
            shown += 1
        self.count_label.setText(f"Показано процессов: {shown}")
        if shown > 0:
            self.list_widget.setCurrentRow(0)

    def _accept_item(self, item: QListWidgetItem) -> None:
        val = str(item.data(Qt.ItemDataRole.UserRole) or "").strip()
        if val:
            self._selected_value = val
            self.accept()

    def _accept_current(self) -> None:
        item = self.list_widget.currentItem()
        if item is not None:
            self._accept_item(item)

    def selected_value(self) -> str:
        return self._selected_value


def append_process_token(existing: str, token: str) -> str:
    """Append a process name to a comma-separated list without duplicates."""
    clean_tok = str(token or "").strip()
    if not clean_tok:
        return str(existing or "").strip()
    parts = [p.strip() for p in str(existing or "").split(",") if p.strip()]
    if any(p.lower() == clean_tok.lower() for p in parts):
        return ", ".join(parts)
    parts.append(clean_tok)
    return ", ".join(parts)


def path_to_process_name(file_path: str) -> str:
    """Extract executable file name (e.g. cs2.exe) from a path."""
    raw = str(file_path or "").strip()
    if not raw:
        return ""
    return Path(raw).name
