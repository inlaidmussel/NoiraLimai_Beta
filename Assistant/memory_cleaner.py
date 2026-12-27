"""
Production-ready модуль оптимизации и очистки оперативной памяти (RAM) для Windows.
Разработан в рамках проекта локального AI PC Assistant.

Стек: Python 3.10+, psutil, ctypes (WinAPI), logging.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import gc
import logging
import os
import sys
import time
from typing import Any, Dict, List, Optional, Set

import psutil


# -----------------------------------------------------------------------------
# Логирование
# -----------------------------------------------------------------------------
logger = logging.getLogger("MemoryOptimizer")
if not logger.handlers:
    handler = logging.StreamHandler(sys.stdout)
    formatter = logging.Formatter(
        "[%(asctime)s] [%(levelname)s] [MemoryOptimizer]: %(message)s",
        datefmt="%H:%M:%S"
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


# -----------------------------------------------------------------------------
# Константы WinAPI
# -----------------------------------------------------------------------------
# Права доступа к процессу для вызова EmptyWorkingSet
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_SET_QUOTA = 0x0100


class MemoryOptimizer:
    """
    Высокопроизводительный сервис мониторинга, профилирования и безопасной
    оптимизации оперативной памяти для операционных систем семейства Windows.
    """

    # Строгий белый список системных процессов Windows, драйверов и окружения
    # Пользователю категорически запрещено их завершать, чтобы исключить BSOD и нестабильность
    SYSTEM_WHITELIST: Set[str] = {
        # Ядро и базовые подсистемы Windows
        "system",
        "system idle process",
        "registry",
        "memcompression",
        "memory compression",
        "smss.exe",
        "csrss.exe",
        "wininit.exe",
        "services.exe",
        "lsass.exe",
        "svchost.exe",
        "fontdrvhost.exe",
        "dwm.exe",
        "explorer.exe",
        "sihost.exe",
        "taskhostw.exe",
        "winlogon.exe",
        "ctfmon.exe",
        "securityhealthservice.exe",
        "msmpeng.exe",
        "nissrv.exe",
        "spoolsv.exe",
        "conhost.exe",
        "runtimebroker.exe",
        "searchindexer.exe",
        "searchhost.exe",
        "startmenuexperiencehost.exe",
        "shellexperiencehost.exe",
        "textinputhost.exe",
        "audiodg.exe",
        "dashost.exe",
        "dllhost.exe",
        "wlanext.exe",
        "smartscreen.exe",
        "securityhealthsystray.exe",
        "mousocoreworker.exe",
        "tiworker.exe",
        "trustedinstaller.exe",
        "wmiprvse.exe",
        "compattelrunner.exe",
        "devicecensus.exe",
        "systemsettings.exe",
        "applicationframehost.exe",
        "lockapp.exe",
        "searchapp.exe",
        "lsaiso.exe",
        "sppsvc.exe",
        "vds.exe",
        "wbengine.exe",
        "defrag.exe",
        "cleanmgr.exe",

        # Системные службы и драйверы оборудования (GPU, Audio, Chipset)
        "nvcontainer.exe",
        "nvdisplay.container.exe",
        "nvidia share.exe",
        "nvidia web helper.exe",
        "nvidia overlay.exe",
        "amdfendrsr.exe",
        "radeonsoftware.exe",
        "igfxem.exe",
        "igfxext.exe",
        "igfxtray.exe",
        "rtkauduservice64.exe",
        "ravbg64.exe",
        "msi.centralserver.exe",
        "mystic_light.exe",
        "armourycreate.exe",
        "asuscertservice.exe",
        "lighting-service.exe",
        "corsair.service.exe",
        "icue.exe",
        "lghub.exe",
        "logioptionsplus.exe",
        "happd.exe",
        "googleplaygamesservices.exe",
        "copilotapp.exe",

        # Окружение ассистента и инструменты разработчика (защита от сбоя ассистента)
        "antigravity.exe",
        "python.exe",
        "pythonw.exe",
        "language_server.exe",
        "powershell.exe",
        "cmd.exe",
        "node.exe",
        "git.exe",
        "code.exe",
    }

    def __init__(self) -> None:
        """Инициализация WinAPI библиотек и привязка к текущему процессу."""
        self._is_windows: bool = (os.name == "nt")
        self._kernel32: Optional[ctypes.WinDLL] = None
        self._psapi: Optional[ctypes.WinDLL] = None
        self._current_pid: int = os.getpid()
        self._win_dir: str = os.environ.get("SystemRoot", "C:\\Windows").lower()
        self._current_user: Optional[str] = None

        try:
            self._current_user = psutil.Process().username().lower()
        except Exception:
            pass

        if self._is_windows:
            try:
                self._kernel32 = ctypes.windll.kernel32
                self._psapi = ctypes.windll.psapi

                # Настройка сигнатур функций ядра Windows
                self._kernel32.OpenProcess.argtypes = [
                    wintypes.DWORD,
                    wintypes.BOOL,
                    wintypes.DWORD
                ]
                self._kernel32.OpenProcess.restype = wintypes.HANDLE

                self._kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
                self._kernel32.CloseHandle.restype = wintypes.BOOL

                self._psapi.EmptyWorkingSet.argtypes = [wintypes.HANDLE]
                self._psapi.EmptyWorkingSet.restype = wintypes.BOOL
            except Exception as exc:
                logger.warning("Не удалось инициализировать WinAPI (EmptyWorkingSet): %s", exc)

    # -------------------------------------------------------------------------
    # Публичные методы
    # -------------------------------------------------------------------------

    def get_memory_stats(self) -> Dict[str, float]:
        """
        Возвращает детальную статистику текущего состояния оперативной памяти.

        Returns:
            Dict[str, float]: Словарь с ключами:
                - total_gb: Общий объем RAM (ГБ).
                - used_gb: Занятый объем RAM (ГБ).
                - free_gb: Свободный объем RAM (ГБ).
                - percent: Процент загрузки памяти (0-100%).
        """
        try:
            mem = psutil.virtual_memory()
            total_gb = round(mem.total / (1024 ** 3), 2)
            used_gb = round(mem.used / (1024 ** 3), 2)
            free_gb = round(mem.available / (1024 ** 3), 2)
            percent = float(mem.percent)

            return {
                "total_gb": total_gb,
                "used_gb": used_gb,
                "free_gb": free_gb,
                "percent": percent,
            }
        except psutil.Error as err:
            logger.error("Ошибка при получении системной телеметрии RAM: %s", err)
            return {
                "total_gb": 0.0,
                "used_gb": 0.0,
                "free_gb": 0.0,
                "percent": 0.0,
            }

    def trim_working_sets(self) -> Dict[str, Any]:
        """
        Безопасный сброс неиспользуемых страниц активных процессов через
        системный API `psapi.EmptyWorkingSet`.

        Алгоритм:
        1. Запуск сборщика мусора Python в текущем рантайме.
        2. Сброс рабочего набора текущего процесса ассистента (-1).
        3. Итерация по доступным процессам пользователя и сброс неактивных страниц в своп.
        4. Полное игнорирование процессов с PID <= 4 и безопасная обработка отсутствия прав.

        Returns:
            Dict[str, Any]:
                - processes_trimmed (int): Количество успешно оптимизированных процессов.
                - processes_skipped (int): Количество пропущенных процессов (отказ в доступе / ядро).
                - freed_mb (float): Примерный высвобожденный объем в МБ.
        """
        # 1. Принудительный сбор неиспользуемых Python-объектов
        gc.collect()

        if not self._is_windows or not self._kernel32 or not self._psapi:
            logger.info("EmptyWorkingSet недоступен на данной платформе или не инициализирован.")
            return {"processes_trimmed": 0, "processes_skipped": 0, "freed_mb": 0.0}

        # Замер памяти до очистки
        mem_before = psutil.virtual_memory().used
        trimmed_count = 0
        skipped_count = 0

        # 2. Оптимизация собственного процесса (дескриптор -1)
        try:
            self._psapi.EmptyWorkingSet(-1)
            trimmed_count += 1
        except Exception as exc:
            logger.debug("Не удалось сбросить собственный working set: %s", exc)

        # 3. Итерация по процессам
        access_flags = PROCESS_SET_QUOTA | PROCESS_QUERY_LIMITED_INFORMATION

        for proc in psutil.process_iter(["pid", "name"]):
            pid = proc.info.get("pid")
            if pid is None or pid <= 4 or pid == self._current_pid:
                continue

            name = (proc.info.get("name") or "").lower()

            try:
                handle = self._kernel32.OpenProcess(access_flags, False, pid)
                if not handle:
                    # Попытка с флагом стандартной информации
                    handle = self._kernel32.OpenProcess(
                        PROCESS_SET_QUOTA | PROCESS_QUERY_INFORMATION, False, pid
                    )

                if handle:
                    try:
                        ok = self._psapi.EmptyWorkingSet(handle)
                        if ok:
                            trimmed_count += 1
                        else:
                            skipped_count += 1
                    finally:
                        self._kernel32.CloseHandle(handle)
                else:
                    skipped_count += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                skipped_count += 1
            except Exception as exc:
                logger.debug("Исключение при обработке процесса %s (PID %s): %s", name, pid, exc)
                skipped_count += 1

        # Краткая пауза для пересчета счетчиков ОС
        time.sleep(0.12)
        mem_after = psutil.virtual_memory().used
        freed_bytes = max(0, int(mem_before) - int(mem_after))
        freed_mb = max(0.0, round(freed_bytes / (1024 * 1024), 2))

        logger.info(
            "Working Sets сброшены: %d процессов обработано, %d пропущено. Освобождено ~%.1f МБ.",
            trimmed_count, skipped_count, freed_mb
        )

        return {
            "processes_trimmed": trimmed_count,
            "processes_skipped": skipped_count,
            "freed_mb": freed_mb,
        }

    def _is_safe_user_process(self, proc: psutil.Process) -> bool:
        """
        Строгая проверка: является ли процесс исключительно пользовательской программой.
        Системные процессы, службы Windows, драйверы и процессы ядра категорически отклоняются,
        чтобы исключить малейший риск нестабильности ОС или синего экрана (BSOD).

        Args:
            proc (psutil.Process): Экземпляр процесса psutil.

        Returns:
            bool: True если это безопасная программа пользователя, иначе False.
        """
        try:
            pid = proc.pid
            if pid <= 4 or pid == self._current_pid:
                return False

            raw_name = proc.name() or ""
            name_lower = raw_name.strip().lower()
            name_no_ext = name_lower[:-4] if name_lower.endswith(".exe") else name_lower

            # 1. Запрет процессов из системного черного списка
            if name_lower in self.SYSTEM_WHITELIST or name_no_ext in self.SYSTEM_WHITELIST:
                return False

            # 2. Проверка учетной записи (только текущий интерактивный пользователь)
            try:
                user = proc.username().lower()
                if self._current_user and user != self._current_user:
                    return False
                if any(sys_u in user for sys_u in ["system", "local service", "network service", "nt authority"]):
                    return False
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                # Если к имени пользователя нет доступа — это привилегированный сервис Windows
                return False

            # 3. Проверка расположения исполняемого файла (запрет файлов из каталога Windows)
            try:
                exe_path = proc.exe().lower()
                if exe_path.startswith(self._win_dir):
                    return False
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                return False

            return True
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            return False

    def find_memory_hogs(self, threshold_mb: int = 40) -> List[Dict[str, Any]]:
        """
        Сканирует память и возвращает ТОЛЬКО пользовательские программы с высоким потреблением RAM.
        Группирует связанные процессы одного приложения (например, все вкладки и процессы Chrome).

        Args:
            threshold_mb (int): Порог потребления памяти в мегабайтах (по умолчанию 40 МБ).

        Returns:
            List[Dict[str, Any]]: Список пользовательских программ, отсортированный по убыванию памяти:
                [
                    {
                        "pid": int,            # Основной PID
                        "pids": List[int],     # Все связанные PID приложения
                        "count": int,          # Количество процессов
                        "name": str,           # Название программы
                        "memory_mb": float,    # Суммарная память в МБ
                        "percent": float,      # Суммарный процент RAM
                        "status": str
                    },
                    ...
                ]
        """
        from collections import defaultdict
        groups = defaultdict(lambda: {"pids": [], "total_rss": 0, "total_pct": 0.0, "raw_name": ""})

        for proc in psutil.process_iter(["pid", "name", "memory_info", "memory_percent"]):
            try:
                if not self._is_safe_user_process(proc):
                    continue

                mem_info = proc.info.get("memory_info")
                if not mem_info:
                    continue

                raw_name = proc.info.get("name") or "Unknown"
                name_key = raw_name.strip().lower()
                rss = mem_info.rss
                pct = proc.info.get("memory_percent") or 0.0

                groups[name_key]["pids"].append(proc.pid)
                groups[name_key]["total_rss"] += rss
                groups[name_key]["total_pct"] += pct
                groups[name_key]["raw_name"] = raw_name
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue

        candidates: List[Dict[str, Any]] = []
        for name_key, data in groups.items():
            mb = round(data["total_rss"] / (1024 * 1024), 1)
            if mb >= threshold_mb:
                candidates.append({
                    "name": data["raw_name"],
                    "pid": data["pids"][0],
                    "pids": data["pids"],
                    "count": len(data["pids"]),
                    "memory_mb": mb,
                    "percent": round(data["total_pct"], 1),
                    "status": "running",
                })

        # Сортировка по суммарному потреблению памяти
        candidates.sort(key=lambda x: x["memory_mb"], reverse=True)
        return candidates

    def kill_process_by_pid(self, pid: int, pids: Optional[List[int]] = None) -> bool:
        """
        Безопасно завершает пользовательскую программу (один PID или группу процессов).
        Категорически отклоняет попытки завершить системные процессы Windows.

        Args:
            pid (int): Основной PID процесса.
            pids (Optional[List[int]]): Список всех PID связанных процессов для полного закрытия.

        Returns:
            bool: True в случае успешного завершения, False при отказе/защите.
        """
        target_pids = pids if pids else [pid]
        killed_any = False

        for target_pid in target_pids:
            if target_pid <= 4 or target_pid == self._current_pid:
                logger.warning("Защита: попытка завершить системный или собственный процесс (PID: %d).", target_pid)
                continue

            try:
                target = psutil.Process(target_pid)
                if not self._is_safe_user_process(target):
                    logger.warning(
                        "Защита от BSOD: процесс '%s' (PID: %d) является системным. Завершение заблокировано.",
                        target.name(), target_pid
                    )
                    continue

                # Рекурсивно завершаем дочерние процессы (вкладки, рендереры)
                try:
                    for child in target.children(recursive=True):
                        try:
                            if self._is_safe_user_process(child):
                                child.terminate()
                        except (psutil.NoSuchProcess, psutil.AccessDenied):
                            pass
                except Exception:
                    pass

                target.terminate()
                try:
                    target.wait(timeout=1.5)
                except psutil.TimeoutExpired:
                    target.kill()

                killed_any = True
                logger.info("Программа '%s' (PID: %d) успешно закрыта.", target.name(), target_pid)

            except (psutil.NoSuchProcess, psutil.ZombieProcess):
                killed_any = True
            except psutil.AccessDenied:
                logger.error("Отказано в доступе при попытке завершить PID %d.", target_pid)
            except Exception as exc:
                logger.error("Ошибка при завершении PID %d: %s", target_pid, exc)

        return killed_any

    def run_quick_clean(self) -> Dict[str, Any]:
        """
        Фасадный метод быстрой очистки оперативной памяти.

        Выполняет:
        1. Замер метрик RAM до очистки.
        2. Мягкий сброс неиспользуемых страниц (EmptyWorkingSet).
        3. Замер метрик RAM после оптимизации.
        4. Формирование структурированного текстового отчета для вывода в чат или озвучки.

        Returns:
            Dict[str, Any]: Словарь с результатами оптимизации и текстом отчета.
        """
        stats_before = self.get_memory_stats()
        trim_info = self.trim_working_sets()
        stats_after = self.get_memory_stats()

        # Расчет реально высвобожденной памяти (никогда не отрицательно)
        raw_freed_mb = round((float(stats_before["used_gb"]) - float(stats_after["used_gb"])) * 1024.0, 1)
        freed_mb = max(0.0, raw_freed_mb)
        if freed_mb <= 0.0:
            freed_mb = max(0.0, float(trim_info.get("freed_mb", 0.0) or 0.0))

        trimmed_procs = trim_info.get("processes_trimmed", 0)
        percent_before = stats_before["percent"]
        percent_after = stats_after["percent"]

        freed_line = (
            f"• Высвобождено кэша и буферов: ~{freed_mb:.1f} МБ\n"
            if freed_mb > 0.0
            else "• Память уже оптимизирована (значимых излишков не найдено)\n"
        )
        chat_report = (
            f"Оптимизация оперативной памяти завершена\n\n"
            f"{freed_line}"
            f"• Обработано процессов: {trimmed_procs}\n"
            f"• Нагрузка RAM: {percent_before}% → {percent_after}%\n"
            f"• Доступно памяти: {stats_after['free_gb']} ГБ из {stats_after['total_gb']} ГБ"
        )

        # Короткая фраза для озвучки голосовым движком
        if freed_mb > 0.0:
            voice_summary = (
                f"Оперативная память оптимизирована. Высвобождено порядка {int(freed_mb)} мегабайт. "
                f"Текущая нагрузка системы составляет {percent_after} процентов."
            )
        else:
            voice_summary = (
                f"Память уже оптимизирована. Текущая нагрузка системы составляет {percent_after} процентов."
            )

        return {
            "success": True,
            "freed_mb": freed_mb,
            "processes_trimmed": trimmed_procs,
            "stats_before": stats_before,
            "stats_after": stats_after,
            "report": chat_report,
            "voice_summary": voice_summary,
        }


# -----------------------------------------------------------------------------
# CLI Самодиагностика и тест модуля
# -----------------------------------------------------------------------------
if __name__ == "__main__":
    print("=" * 60)
    print("Тестирование модуля MemoryOptimizer (Senior Systems Edition)")
    print("=" * 60)

    optimizer = MemoryOptimizer()

    # 1. Замер до
    stats = optimizer.get_memory_stats()
    print(f"\n[1] Текущие показатели RAM:")
    print(f"    Всего: {stats['total_gb']} ГБ | Занято: {stats['used_gb']} ГБ ({stats['percent']}%) | Свободно: {stats['free_gb']} ГБ")

    # 2. Поиск ресурсоемких приложений (> 250 МБ для наглядности теста)
    hogs = optimizer.find_memory_hogs(threshold_mb=250)
    print(f"\n[2] Топ процессов, потребляющих более 250 МБ (найдено {len(hogs)}):")
    for idx, p in enumerate(hogs[:5], 1):
        print(f"    {idx}. {p['name']} (PID: {p['pid']}) — {p['memory_mb']:.1f} МБ ({p['percent']}%)")

    # 3. Вызов фасадного метода оптимизации
    print(f"\n[3] Запуск быстрой очистки...")
    result = optimizer.run_quick_clean()
    print("\n--- Результат очистки (для чата) ---")
    print(result["report"])
    print("\n--- Фраза для голосового синтеза ---")
    print(result["voice_summary"])
    print("=" * 60)
