"""Smart File Courier PC <-> Telegram plugin for Noira SDK."""

from __future__ import annotations

import json
import logging
import os
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

try:
    from core.plugin_manager import BasePlugin
except ImportError:
    from Assistant.core.plugin_manager import BasePlugin

logger = logging.getLogger("FileCourierPlugin")

EXT_CATEGORIES: Dict[str, str] = {
    ".jpg": "Images",
    ".jpeg": "Images",
    ".png": "Images",
    ".gif": "Images",
    ".webp": "Images",
    ".bmp": "Images",
    ".svg": "Images",
    ".pdf": "Docs",
    ".doc": "Docs",
    ".docx": "Docs",
    ".txt": "Docs",
    ".md": "Docs",
    ".xlsx": "Docs",
    ".xls": "Docs",
    ".csv": "Docs",
    ".pptx": "Docs",
    ".zip": "Archives",
    ".rar": "Archives",
    ".7z": "Archives",
    ".tar": "Archives",
    ".gz": "Archives",
    ".mp4": "Media",
    ".mkv": "Media",
    ".mov": "Media",
    ".avi": "Media",
    ".webm": "Media",
    ".mp3": "Media",
    ".wav": "Media",
    ".flac": "Media",
    ".ogg": "Media",
    ".m4a": "Media",
}


def classify_file_category(file_path: Path) -> str:
    return EXT_CATEGORIES.get(file_path.suffix.lower(), "Other")


class FileCourierPlugin(BasePlugin):
    """Routes incoming Telegram files into Downloads/NoiraInbox and sends dropped PC files."""

    def __init__(self, manifest: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(manifest)
        self.inbox_root = Path.home() / "Downloads" / "NoiraInbox"
        project_root = Path(__file__).resolve().parent.parent.parent
        self.control_bridge_file = project_root / "tgbotforpc" / "control_bridge.json"

    def on_start(self) -> None:
        super().on_start()
        for sub in ("Images", "Docs", "Archives", "Media", "Other"):
            try:
                (self.inbox_root / sub).mkdir(parents=True, exist_ok=True)
            except Exception:
                pass

    def on_event(self, event_name: str, payload: Dict[str, Any]) -> None:
        if not self.is_running:
            return
        if event_name == "courier.file_received":
            raw_path = str(payload.get("saved_to") or payload.get("path") or "").strip()
            raw_link = str(payload.get("url") or "").strip()
            if raw_path:
                self.sort_incoming_file(raw_path)
            elif raw_link:
                self.save_incoming_link(raw_link)
        elif event_name == "courier.send_file_request":
            raw_path = str(payload.get("path") or "").strip()
            caption = str(payload.get("caption") or "").strip()
            if raw_path:
                self.send_file_to_telegram(raw_path, caption=caption)

    def sort_incoming_file(self, raw_path: str) -> Optional[Path]:
        src = Path(raw_path)
        if not src.exists() or not src.is_file():
            return None
        category = classify_file_category(src)
        dest_dir = self.inbox_root / category
        dest_dir.mkdir(parents=True, exist_ok=True)

        dest = dest_dir / src.name
        if dest.exists() and dest.resolve() != src.resolve():
            stem, suf = src.stem, src.suffix
            counter = 1
            while (dest_dir / f"{stem}_{counter}{suf}").exists():
                counter += 1
            dest = dest_dir / f"{stem}_{counter}{suf}"

        try:
            if src.resolve() != dest.resolve():
                shutil.move(str(src), str(dest))
            if self.event_bus is not None:
                self.event_bus.publish(
                    "courier.file_sorted",
                    {
                        "name": dest.name,
                        "path": str(dest),
                        "folder": str(dest_dir),
                        "category": category,
                    },
                )
            return dest
        except Exception as exc:
            logger.warning("Failed to sort incoming file %s: %s", src, exc)
            return None

    def save_incoming_link(self, url: str) -> Optional[Path]:
        try:
            docs_dir = self.inbox_root / "Docs"
            docs_dir.mkdir(parents=True, exist_ok=True)
            links_file = docs_dir / "links.txt"
            ts = datetime.now().strftime("%Y-%m-%d %H:%M")
            with open(links_file, "a", encoding="utf-8") as fh:
                fh.write(f"[{ts}] {url}\n")
            if self.event_bus is not None:
                self.event_bus.publish(
                    "courier.file_sorted",
                    {
                        "name": "links.txt",
                        "path": str(links_file),
                        "folder": str(docs_dir),
                        "category": "Docs",
                    },
                )
            return links_file
        except Exception:
            return None

    def send_file_to_telegram(self, raw_path: str, caption: str = "") -> tuple[bool, str]:
        src = Path(raw_path)
        if not src.exists() or not src.is_file():
            return False, f"Файл не найден: {raw_path}"
        if not self.control_bridge_file.parent.exists():
            return False, "Папка моста tgbotforpc не найдена"

        payload = {
            "action": "send_message",
            "text": caption or f"Файл с ПК: {src.name}",
            "media": str(src.resolve()),
            "ts": time.time(),
        }
        try:
            tmp = self.control_bridge_file.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.control_bridge_file)
            if self.event_bus is not None:
                self.event_bus.publish(
                    "courier.file_sent",
                    {"name": src.name, "path": str(src.resolve())},
                )
            return True, f"Файл «{src.name}» передан в очередь Telegram."
        except Exception as exc:
            logger.warning("Failed to enqueue file for Telegram: %s", exc)
            return False, f"Ошибка отправки в мост: {exc}"


def create_plugin(manifest: Dict[str, Any]) -> FileCourierPlugin:
    return FileCourierPlugin(manifest)
