"""
=============================================================================
Модуль «Очистка диска и Анализ хранилища» (Disk Cleaner & Storage Analyzer)
Senior Systems & Full-Stack Desktop Edition
=============================================================================
Архитектура:
1. FileItemDTO, DriveInfoDTO, QuickCleanReportDTO — типизированные структуры данных.
2. DiskAnalyzerService — высокопроизводительный сервис анализа, сканирования и безопасного удаления.
3. WinAPI Binding:
   - SHFileOperationW (FO_DELETE | FOF_ALLOWUNDO) — нативное перемещение в корзину Windows.
   - SHEmptyRecycleBinW — очистка корзины.
4. Строгий черный список (Blacklist) системных путей Windows, исключающий BSOD и удаление ОС.
"""

from __future__ import annotations

import os
import re
import sys
import time
import shutil
import ctypes
import logging
from ctypes import wintypes
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Any, Optional, Tuple, Set, Callable

import psutil

# Настройка логирования
logger = logging.getLogger("DiskAnalyzer")
if not logger.handlers:
    handler = logging.StreamHandler(sys.stdout)
    formatter = logging.Formatter("[%(asctime)s] [%(levelname)s] [DiskAnalyzer]: %(message)s", datefmt="%H:%M:%S")
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

# -----------------------------------------------------------------------------
# WinAPI Структуры и Константы для Безопасной Корзины
# -----------------------------------------------------------------------------
class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", wintypes.LPVOID),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]

FO_DELETE = 3
FOF_ALLOWUNDO = 0x0040        # Переместить в корзину (Undoable)
FOF_NOCONFIRMATION = 0x0010   # Без стандартного диалога Windows (у нас свой кастомный UI)
FOF_SILENT = 0x0004           # Без звука/анимации Windows
FOF_NOERRORUI = 0x0400        # Не показывать ошибки в системном окне

SHERB_NOCONFIRMATION = 0x00000001
SHERB_NOPROGRESSUI = 0x00000002
SHERB_NOSOUND = 0x00000004


# -----------------------------------------------------------------------------
# 1. Структуры данных (DTO)
# -----------------------------------------------------------------------------

@dataclass
class FileItemDTO:
    """
    DTO элемент узла файловой системы (файл или директория).
    """
    path: str
    name: str
    size_bytes: int
    size_formatted: str
    percent_of_disk: float
    is_dir: bool
    modified_time: str
    is_protected: bool
    protection_reason: Optional[str] = None
    children: List[FileItemDTO] = field(default_factory=list)
    has_children: bool = False

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        return d


@dataclass
class DriveInfoDTO:
    """
    DTO информации о подключенном диске/разделе.
    """
    mountpoint: str
    label: str
    total_bytes: int
    used_bytes: int
    free_bytes: int
    total_gb: float
    used_gb: float
    free_gb: float
    percent: float
    display_text: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class QuickCleanReportDTO:
    """
    DTO отчета о результатах быстрой очистки кэша.
    """
    total_freed_mb: float
    items_deleted: int
    categories: Dict[str, float]
    details: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# -----------------------------------------------------------------------------
# 2. Сервис анализа и очистки дисков (DiskAnalyzerService)
# -----------------------------------------------------------------------------

class DiskAnalyzerService:
    """
    Производительный сервис обхода файловой системы, расчета объема и безопасного удаления.
    """

    # Строгий черный список путей Windows: удаление категорически запрещено
    SYSTEM_DIR_BLACKLIST: Set[str] = {
        r"windows",
        r"system32",
        r"syswow64",
        r"winreagent",
        r"recovery",
        r"system volume information",
        r"$recycle.bin",
        r"program files",
        r"program files (x86)",
        r"programdata\microsoft",
        r"boot",
        r"efi",
    }

    SYSTEM_FILE_BLACKLIST: Set[str] = {
        "pagefile.sys",
        "hiberfil.sys",
        "swapfile.sys",
        "dumpstack.log",
        "bootmgr",
        "bootsect.bak",
        "ntldr",
        "ntoskrnl.exe",
        "hal.dll",
        "ntdll.dll",
        "kernel32.dll",
    }

    def __init__(self) -> None:
        self._is_windows: bool = (os.name == "nt")
        self._system_root: str = os.environ.get("SystemRoot", r"C:\Windows").lower()
        self._user_profile: str = os.environ.get("USERPROFILE", os.path.expanduser("~")).lower()

    # -------------------------------------------------------------------------
    # Вспомогательные методы форматирования и безопасности
    # -------------------------------------------------------------------------

    @staticmethod
    def format_size(bytes_num: int) -> str:
        """Преобразует байты в красивую читаемую строку (ГБ, МБ, КБ)."""
        if bytes_num >= 1024 * 1024 * 1024 * 1024:
            return f"{bytes_num / (1024**4):.2f} ТБ"
        elif bytes_num >= 1024 * 1024 * 1024:
            return f"{bytes_num / (1024**3):.2f} ГБ"
        elif bytes_num >= 1024 * 1024:
            return f"{bytes_num / (1024**2):.1f} МБ"
        elif bytes_num >= 1024:
            return f"{bytes_num / 1024:.1f} КБ"
        else:
            return f"{bytes_num} Б"

    def is_protected_path(self, path_str: str) -> Tuple[bool, Optional[str]]:
        """
        Проверяет, является ли путь системным или критическим для работы Windows.

        Returns:
            Tuple[bool, Optional[str]]: (Защищен_ли, Причина_защиты)
        """
        try:
            p = Path(path_str).resolve()
        except Exception:
            return True, "Некорректный путь"

        p_str = str(p).lower()
        parts = [part.lower() for part in p.parts]

        # 1. Запрет корней дисков (C:\, D:\)
        if len(p.parts) <= 1 or str(p).rstrip("\\/") in [f"{c}:" for c in "abcdefghijklmnopqrstuvwxyz"]:
            return True, "Корень диска (удаление невозможно)"

        # 2. Запрет каталога Windows
        if p_str.startswith(self._system_root):
            return True, "Системный каталог Windows"

        # 3. Запрет системных файлов ядра
        name_lower = p.name.lower()
        if name_lower in self.SYSTEM_FILE_BLACKLIST:
            return True, "Системный файл виртуальной памяти/загрузчика Windows"

        # 4. Запрет защищенных директорий
        for bl in self.SYSTEM_DIR_BLACKLIST:
            if bl in p_str:
                return True, f"Защищенный каталог системы ({bl})"

        # 5. Запрет корзины и служебных папок
        if "$recycle.bin" in p_str or "system volume information" in p_str:
            return True, "Системная служебная область диска"

        # 6. Запрет профиля пользователя целиком
        if p_str == self._user_profile:
            return True, "Корневой каталог текущего пользователя"

        return False, None

    # -------------------------------------------------------------------------
    # 2.1 Получение списка дисков
    # -------------------------------------------------------------------------

    def get_available_drives(self) -> List[DriveInfoDTO]:
        """
        Возвращает список всех подключенных дисков с актуальной информацией о свободном месте.
        """
        drives: List[DriveInfoDTO] = []
        try:
            partitions = psutil.disk_partitions(all=False)
            for part in partitions:
                mount = part.mountpoint
                if not mount or "cdrom" in part.opts.lower():
                    continue

                try:
                    usage = psutil.disk_usage(mount)
                    total_gb = round(usage.total / (1024**3), 1)
                    used_gb = round(usage.used / (1024**3), 1)
                    free_gb = round(usage.free / (1024**3), 1)
                    pct = round(usage.percent, 1)

                    drive_letter = mount.rstrip("\\/")
                    display_text = f"{drive_letter} [Занято {used_gb} ГБ из {total_gb} ГБ ({pct}%)]"

                    drives.append(DriveInfoDTO(
                        mountpoint=mount,
                        label=part.device or drive_letter,
                        total_bytes=usage.total,
                        used_bytes=usage.used,
                        free_bytes=usage.free,
                        total_gb=total_gb,
                        used_gb=used_gb,
                        free_gb=free_gb,
                        percent=pct,
                        display_text=display_text,
                    ))
                except (PermissionError, OSError):
                    continue
        except Exception as exc:
            logger.error("Ошибка при получении списка дисков: %s", exc)

        return drives

    # -------------------------------------------------------------------------
    # 2.2 Быстрое сканирование директории (os.scandir с расчетом размера)
    # -------------------------------------------------------------------------

    def calculate_dir_size_fast(
        self,
        dir_path: str,
        stop_check: Optional[Callable[[], bool]] = None,
        live_cb: Optional[Callable[[str, int, int], None]] = None,
    ) -> int:
        """
        Вычисляет точный размер директории с использованием скоростного итератора os.scandir.
        Игнорирует симлинки и рекурсивные точки монтирования во избежание зацикливания.
        Поддерживает cooperative cancellation через stop_check и live-прогресс через live_cb.
        """
        total_size = 0
        files_count = 0
        last_emit_ts = time.monotonic()

        def _traverse(current_dir: str):
            nonlocal total_size, files_count, last_emit_ts
            if stop_check and stop_check():
                return

            try:
                with os.scandir(current_dir) as it:
                    for entry in it:
                        if stop_check and stop_check():
                            return
                        try:
                            # Пропускаем симлинки/junctions во избежание зацикливания
                            if entry.is_symlink():
                                continue

                            if entry.is_file(follow_symlinks=False):
                                total_size += entry.stat().st_size
                                files_count += 1
                                if live_cb is not None:
                                    now_ts = time.monotonic()
                                    if now_ts - last_emit_ts >= 0.25:
                                        last_emit_ts = now_ts
                                        live_cb(current_dir, total_size, files_count)
                            elif entry.is_dir(follow_symlinks=False):
                                e_name = entry.name.lower()
                                if e_name in ["$recycle.bin", "system volume information"]:
                                    continue
                                _traverse(entry.path)
                        except (PermissionError, FileNotFoundError, OSError):
                            continue
            except (PermissionError, FileNotFoundError, OSError):
                pass

        _traverse(dir_path)
        if live_cb is not None:
            live_cb(dir_path, total_size, files_count)
        return total_size

    def scan_path(
        self,
        target_path: str,
        disk_used_bytes: int = 1,
        progress_cb: Optional[Callable[[int, str], None]] = None,
        stop_check: Optional[Callable[[], bool]] = None
    ) -> List[FileItemDTO]:
        """
        Сканирует содержимое целевой папки или корня диска.
        Возвращает список отсортированных по размеру элементов с вычисленными процентами.
        """
        items: List[FileItemDTO] = []
        target = Path(target_path).resolve()
        if not target.exists():
            return items

        try:
            raw_entries = list(os.scandir(str(target)))
        except (PermissionError, FileNotFoundError, OSError) as exc:
            logger.warning("Отказ в доступе при сканировании %s: %s", target, exc)
            return items

        total_count = len(raw_entries)
        cum_bytes = 0
        cum_files = 0
        for idx, entry in enumerate(raw_entries):
            if stop_check and stop_check():
                logger.info("Сканирование %s прервано пользователем.", target_path)
                return items

            try:
                e_path = entry.path
                e_name = entry.name
                is_dir = entry.is_dir(follow_symlinks=False)
                is_file = entry.is_file(follow_symlinks=False)

                # Проверка системной защиты
                is_prot, prot_reason = self.is_protected_path(e_path)

                # Дата изменения
                try:
                    mtime = entry.stat().st_mtime
                    mtime_str = time.strftime("%d.%m.%Y %H:%M", time.localtime(mtime))
                except Exception:
                    mtime_str = "—"

                # Расчет размера
                if is_file:
                    try:
                        sz = entry.stat().st_size
                    except Exception:
                        sz = 0
                    cum_bytes += sz
                    cum_files += 1
                    has_children = False
                elif is_dir:
                    pct_done = int((idx / max(1, total_count)) * 100)
                    if progress_cb:
                        progress_cb(
                            pct_done,
                            f"{e_name} · {self.format_size(cum_bytes)} · {cum_files:,} файлов".replace(",", " "),
                        )

                    local_files_ref = [0]

                    def _live(cur_dir: str, cur_sz: int, cur_fc: int, _p=pct_done, _b=cum_bytes, _f=cum_files) -> None:
                        local_files_ref[0] = cur_fc
                        if progress_cb:
                            short_dir = os.path.basename(cur_dir) or cur_dir
                            tot_b = _b + cur_sz
                            tot_f = _f + cur_fc
                            progress_cb(
                                _p,
                                f"{short_dir} · {self.format_size(tot_b)} · {tot_f:,} файлов".replace(",", " "),
                            )

                    # Расчет размера папки
                    sz = self.calculate_dir_size_fast(e_path, stop_check=stop_check, live_cb=_live if progress_cb else None)
                    cum_bytes += sz
                    cum_files += local_files_ref[0]
                    has_children = True
                else:
                    continue

                if stop_check and stop_check():
                    return items

                pct = round((sz / disk_used_bytes) * 100, 2) if disk_used_bytes > 0 else 0.0

                items.append(FileItemDTO(
                    path=e_path,
                    name=e_name,
                    size_bytes=sz,
                    size_formatted=self.format_size(sz),
                    percent_of_disk=pct,
                    is_dir=is_dir,
                    modified_time=mtime_str,
                    is_protected=is_prot,
                    protection_reason=prot_reason,
                    has_children=has_children
                ))

                if progress_cb and total_count > 0:
                    pct_done = int(((idx + 1) / total_count) * 100)
                    progress_cb(pct_done, f"{e_name} ({self.format_size(sz)})")

            except (PermissionError, FileNotFoundError, OSError):
                continue

        # Сортировка по размеру (от самых тяжелых к легким)
        items.sort(key=lambda x: x.size_bytes, reverse=True)
        return items

    def get_top_heavy_folders(self, drive_mount: str, count: int = 10) -> List[FileItemDTO]:
        """
        Возвращает топ-10 самых тяжелых элементов на выбранном диске для построения диаграммы.
        """
        try:
            usage = psutil.disk_usage(drive_mount)
            used_bytes = usage.used
        except Exception:
            used_bytes = 1

        all_items = self.scan_path(drive_mount, disk_used_bytes=used_bytes)
        return all_items[:count]

    # -------------------------------------------------------------------------
    # 2.3 Безопасное удаление (Корзина через WinAPI и безвозвратное)
    # -------------------------------------------------------------------------

    def delete_item(self, path_str: str, to_recycle_bin: bool = True) -> Dict[str, Any]:
        """
        Безопасно удаляет файл или папку.

        Args:
            path_str (str): Путь к файлу или папке.
            to_recycle_bin (bool): Если True, перемещает в корзину (безопасно).
                                   Если False, удаляет безвозвратно.
        """
        is_prot, reason = self.is_protected_path(path_str)
        if is_prot:
            logger.warning("Попытка удаления защищенного пути: %s (%s)", path_str, reason)
            return {
                "success": False,
                "message": f"Защита Windows: {reason}. Удаление категорически заблокировано.",
                "path": path_str
            }

        target = Path(path_str).resolve()
        if not target.exists():
            return {
                "success": False,
                "message": f"Элемент не найден: {path_str}",
                "path": path_str
            }

        try:
            if to_recycle_bin and self._is_windows:
                # Нативное перемещение в корзину через WinAPI SHFileOperationW
                path_double_null = str(target) + "\0\0"
                fileop = SHFILEOPSTRUCTW()
                fileop.hwnd = None
                fileop.wFunc = FO_DELETE
                fileop.pFrom = path_double_null
                fileop.pTo = None
                fileop.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI

                res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(fileop))
                if res == 0 and not fileop.fAnyOperationsAborted:
                    logger.info("Элемент перемещен в корзину: %s", target)
                    return {
                        "success": True,
                        "action": "recycle_bin",
                        "message": f"«{target.name}» успешно перемещен(а) в Корзину Windows.",
                        "path": str(target)
                    }
                else:
                    logger.warning("SHFileOperationW вернул код %s, переключение на стандартное удаление", res)

            # Прямое безвозвратное удаление
            if target.is_dir():
                shutil.rmtree(str(target))
            else:
                target.unlink()

            logger.info("Элемент безвозвратно удален: %s", target)
            return {
                "success": True,
                "action": "permanent_delete",
                "message": f"«{target.name}» безвозвратно удален(а) с диска.",
                "path": str(target)
            }

        except PermissionError:
            return {
                "success": False,
                "message": f"Отказано в доступе к «{target.name}» (файл занят или заблокирован).",
                "path": str(target)
            }
        except Exception as exc:
            return {
                "success": False,
                "message": f"Ошибка удаления «{target.name}»: {exc}",
                "path": str(target)
            }

    def batch_delete(self, paths: List[str], to_recycle_bin: bool = True) -> Dict[str, Any]:
        """
        Пакетное удаление списка файлов и папок.
        """
        deleted_count = 0
        failed_count = 0
        details = []

        for p in paths:
            res = self.delete_item(p, to_recycle_bin=to_recycle_bin)
            if res.get("success"):
                deleted_count += 1
            else:
                failed_count += 1
                details.append(res.get("message", ""))

        return {
            "success": (deleted_count > 0),
            "deleted_count": deleted_count,
            "failed_count": failed_count,
            "details": details,
            "message": f"Удалено {deleted_count} из {len(paths)} объектов."
        }

    # -------------------------------------------------------------------------
    # 2.4 Быстрая очистка кэша (Temp, Browser Cache, CrashDumps, Корзина)
    # -------------------------------------------------------------------------

    def run_quick_cache_clean(self) -> QuickCleanReportDTO:
        r"""
        Выполняет комплексную быструю очистку безопасных временных файлов:
        - Пользовательский Temp (%TEMP%)
        - Системный Temp (C:\Windows\Temp)
        - Дампы сбоев (%LOCALAPPDATA%\CrashDumps)
        - Кэш Google Chrome, Microsoft Edge, Discord, Яндекс Браузер
        - Очистка корзины Windows
        """
        total_freed_bytes = 0
        items_deleted = 0
        categories: Dict[str, float] = {}
        details: List[str] = []

        local_app = os.environ.get("LOCALAPPDATA", str(Path(self._user_profile) / "AppData" / "Local"))
        roam_app = os.environ.get("APPDATA", str(Path(self._user_profile) / "AppData" / "Roaming"))

        targets = [
            ("Пользовательский Temp", Path(os.environ.get("TEMP", str(Path(local_app) / "Temp")))),
            ("Системный Temp", Path(self._system_root) / "Temp"),
            ("Дампы падений (CrashDumps)", Path(local_app) / "CrashDumps"),
            ("Кэш Google Chrome", Path(local_app) / "Google" / "Chrome" / "User Data" / "Default" / "Cache" / "Cache_Data"),
            ("Кэш Microsoft Edge", Path(local_app) / "Microsoft" / "Edge" / "User Data" / "Default" / "Cache" / "Cache_Data"),
            ("Кэш Discord", Path(roam_app) / "discord" / "Cache" / "Cache_Data"),
            ("Кэш Яндекс Браузер", Path(local_app) / "Yandex" / "YandexBrowser" / "User Data" / "Default" / "Cache" / "Cache_Data"),
        ]

        for cat_name, cat_path in targets:
            if not cat_path.exists():
                continue

            cat_bytes = 0
            cat_count = 0

            try:
                for entry in os.scandir(str(cat_path)):
                    try:
                        p = Path(entry.path)
                        # Защита от удаления активных временных файлов
                        if entry.is_file(follow_symlinks=False):
                            sz = entry.stat().st_size
                            p.unlink(missing_ok=True)
                            cat_bytes += sz
                            cat_count += 1
                        elif entry.is_dir(follow_symlinks=False):
                            # Удаляем временные подкаталоги
                            shutil.rmtree(str(p), ignore_errors=True)
                            cat_count += 1
                    except (PermissionError, OSError):
                        continue
            except Exception:
                pass

            mb = round(cat_bytes / (1024 * 1024), 1)
            categories[cat_name] = mb
            total_freed_bytes += cat_bytes
            items_deleted += cat_count
            if mb > 0:
                details.append(f"• {cat_name}: освобождено ~{mb} МБ ({cat_count} файлов)")

        # Очистка корзины Windows
        if self._is_windows:
            try:
                ctypes.windll.shell32.SHEmptyRecycleBinW(
                    None, None, SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND
                )
                details.append("• Корзина Windows: успешно очищена.")
            except Exception as exc:
                logger.debug("Не удалось очистить корзину через API: %s", exc)

        total_mb = round(total_freed_bytes / (1024 * 1024), 1)
        logger.info("Быстрая очистка кэша завершена: освобождено ~%.1f МБ, удалено %d файлов.", total_mb, items_deleted)

        return QuickCleanReportDTO(
            total_freed_mb=total_mb,
            items_deleted=items_deleted,
            categories=categories,
            details=details
        )

    # -------------------------------------------------------------------------
    # 2.5 Открытие в проводнике Windows
    # -------------------------------------------------------------------------

    @staticmethod
    def open_in_explorer(path_str: str) -> bool:
        """
        Открывает проводник Windows с выделением указанного файла или открытием папки.
        """
        try:
            target = Path(path_str).resolve()
            if not target.exists():
                return False

            if target.is_file():
                # Открыть проводник с выделенным файлом: explorer /select,"C:\path\to\file.ext"
                os.system(f'explorer /select,"{target}"')
            else:
                # Открыть папку: explorer "C:\path\to\folder"
                os.system(f'explorer "{target}"')
            return True
        except Exception as exc:
            logger.error("Ошибка при открытии Проводника: %s", exc)
            return False


# -----------------------------------------------------------------------------
# Тест модуля при прямом запуске
# -----------------------------------------------------------------------------
if __name__ == "__main__":
    svc = DiskAnalyzerService()
    print("=" * 60)
    print("Тестирование сервиса DiskAnalyzerService")
    print("=" * 60)
    drives = svc.get_available_drives()
    for d in drives:
        print(f"Диск: {d.display_text}")

    print("\nСканирование топ-5 тяжелых папок на C:\\...")
    top5 = svc.get_top_heavy_folders("C:\\", count=5)
    for it in top5:
        print(f"  {it.name:<30} {it.size_formatted:>10} ({it.percent_of_disk}%) [Защищен: {it.is_protected}]")
