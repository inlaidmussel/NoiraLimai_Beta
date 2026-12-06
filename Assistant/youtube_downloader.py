"""
Assistant/youtube_downloader.py - Модуль загрузки видео (MP4) и аудио (MP3) с YouTube.
Использует yt-dlp и FFmpeg проекта (строго shell=False) с сохранением в <Корень Ноиры>/downloaded_youtube/.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QThread, Signal

logger = logging.getLogger("YouTubeDownloader")

ASSISTANT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = ASSISTANT_DIR.parent
DEFAULT_YT_DOWNLOAD_DIR = PROJECT_ROOT / "downloaded_youtube"

_YT_URL_RE = re.compile(
    r"https?://(?:www\.|m\.|music\.)?(?:youtube\.com|youtu\.be)/[^\s<>\"']+",
    re.IGNORECASE,
)


def extract_youtube_url(text: str) -> str:
    m = _YT_URL_RE.search(text or "")
    return m.group(0).rstrip(".,);!?'\"") if m else ""


def is_valid_youtube_url(url: str) -> bool:
    return bool(_YT_URL_RE.fullmatch((url or "").strip()))


def _resolve_ffmpeg_location() -> str:
    try:
        from clip_recorder import find_ffmpeg_executable
        ff = find_ffmpeg_executable()
        if ff:
            return str(Path(ff).parent)
    except Exception:
        pass
    for cand in (
        PROJECT_ROOT / "tools" / "ffmpeg" / "ffmpeg.exe",
        PROJECT_ROOT / "installer" / "payload" / "ffmpeg" / "ffmpeg.exe",
        ASSISTANT_DIR / "tools" / "ffmpeg" / "ffmpeg.exe",
    ):
        if cand.exists():
            return str(cand.parent)
    return ""


def get_downloaded_youtube_dir(custom_dir: Optional[Path] = None) -> Path:
    d = Path(custom_dir) if custom_dir else DEFAULT_YT_DOWNLOAD_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_downloaded_media(custom_dir: Optional[Path] = None) -> List[Path]:
    d = get_downloaded_youtube_dir(custom_dir)
    exts = {".mp4", ".mp3", ".m4a", ".webm", ".wav", ".mkv"}
    items = [p for p in d.iterdir() if p.is_file() and p.suffix.lower() in exts]
    items.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return items


def download_youtube(
    url: str,
    fmt: str = "mp4",
    output_dir: Optional[Path] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """
    Скачивает видео или плейлист с YouTube в <Корень Ноиры>/downloaded_youtube/
    в выбранном формате: 'mp4' (видео+звук) или 'mp3' (аудио 192 kbps).
    """
    clean_url = (url or "").strip()
    if not is_valid_youtube_url(clean_url):
        return {"ok": False, "error": "Некорректная ссылка YouTube.", "files": []}

    norm_fmt = "mp3" if str(fmt or "mp4").lower().strip() == "mp3" else "mp4"
    out_dir = get_downloaded_youtube_dir(output_dir)
    ffmpeg_dir = _resolve_ffmpeg_location()

    downloaded_files: List[str] = []

    try:
        import yt_dlp  # type: ignore

        def _hook(d: Dict[str, Any]) -> None:
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Загрузка отменена пользователем.")
            status = d.get("status")
            if status == "downloading":
                total = float(d.get("total_bytes") or d.get("total_bytes_estimate") or 0)
                done = float(d.get("downloaded_bytes") or 0)
                pct = int(min(99, max(1, (done * 100 / total)))) if total > 0 else 15
                spd = d.get("_speed_str", "").strip()
                eta = d.get("_eta_str", "").strip()
                fn = Path(str(d.get("filename") or "")).name
                if progress_cb:
                    progress_cb(pct, f"Загрузка {norm_fmt.upper()}: {fn} • {pct}% {spd} {('ETA ' + eta) if eta else ''}".strip())
            elif status == "finished":
                fn = str(d.get("filename") or "")
                if fn:
                    downloaded_files.append(fn)
                if progress_cb:
                    progress_cb(95, "Обработка и сборка через FFmpeg...")

        ydl_opts: Dict[str, Any] = {
            "outtmpl": str(out_dir / "%(title).120B.%(ext)s"),
            "restrictfilenames": False,
            "windowsfilenames": True,
            "noplaylist": ("list=RD" in clean_url and "v=" in clean_url),
            "quiet": True,
            "no_warnings": True,
            "progress_hooks": [_hook],
            "ignoreerrors": False,
        }
        if ffmpeg_dir:
            ydl_opts["ffmpeg_location"] = ffmpeg_dir

        if norm_fmt == "mp3":
            ydl_opts["format"] = "bestaudio/best"
            ydl_opts["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ]
        else:
            ydl_opts["format"] = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
            ydl_opts["merge_output_format"] = "mp4"

        if progress_cb:
            progress_cb(3, f"Получение метаданных YouTube ({norm_fmt.upper()})...")

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(clean_url, download=True)

        # Определяем итоговый путь к файлам (.mp3 после конвертации или .mp4 после слияния)
        final_paths: List[str] = []
        if info:
            entries = info.get("entries") if isinstance(info, dict) and "entries" in info else [info]
            for ent in entries or []:
                if not isinstance(ent, dict):
                    continue
                req_dls = ent.get("requested_downloads") or []
                for rd in req_dls:
                    fp = str(rd.get("filepath") or "")
                    if fp and Path(fp).exists():
                        final_paths.append(fp)
                if not req_dls:
                    title_cand = str(ent.get("title") or "").strip()
                    if title_cand:
                        for p in list_downloaded_media(out_dir)[:5]:
                            if p.suffix.lower() == f".{norm_fmt}" and str(p) not in final_paths:
                                final_paths.append(str(p))

        if not final_paths and downloaded_files:
            for raw_p in downloaded_files:
                cand = Path(raw_p).with_suffix(f".{norm_fmt}")
                if cand.exists():
                    final_paths.append(str(cand))
                elif Path(raw_p).exists():
                    final_paths.append(raw_p)

        if progress_cb:
            progress_cb(100, f"Готово! Сохранено в {out_dir.name}/ ({len(final_paths) or 1})")

        return {
            "ok": True,
            "format": norm_fmt,
            "output_dir": str(out_dir),
            "files": final_paths,
            "title": str(info.get("title") or "YouTube Media") if isinstance(info, dict) else "YouTube Media",
        }
    except ImportError:
        return {"ok": False, "error": "Библиотека yt-dlp не установлена.", "files": []}
    except Exception as exc:
        raw_err = str(exc)
        logger.warning(f"Ошибка загрузки YouTube ({clean_url}): {raw_err}")
        low = raw_err.lower()
        if "getaddrinfo failed" in low or "failed to resolve" in low or "11001" in low:
            friendly = (
                "Не удалось подключиться к YouTube (ошибка DNS: не удаётся разрешить www.youtube.com). "
                "Проверьте интернет, настройки DNS или включите VPN / прокси (например, Happ)."
            )
            return {"ok": False, "error": friendly, "files": []}
        return {"ok": False, "error": raw_err, "files": []}


class YouTubeDownloadWorker(QThread):
    progress_signal = Signal(int, str)
    finished_signal = Signal(dict)

    def __init__(self, url: str, fmt: str = "mp4", output_dir: Optional[Path] = None, parent=None) -> None:
        super().__init__(parent)
        self.url = url
        self.fmt = fmt
        self.output_dir = output_dir
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        res = download_youtube(
            self.url,
            fmt=self.fmt,
            output_dir=self.output_dir,
            progress_cb=lambda pct, msg: self.progress_signal.emit(pct, msg),
            cancel_event=self.cancel_event,
        )
        self.finished_signal.emit(res)
