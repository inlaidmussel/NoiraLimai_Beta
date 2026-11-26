"""
Utilities Manager for «Помощник для ПК» (AI PC Assistant).
Manages discovery, status check, launching, and 1-click WinGet / GitHub installation
for curated top open-source PC utilities.
"""

import os
import sys
import io
import json
import shutil
import subprocess
import threading
import urllib.request
import zipfile
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Callable

from PySide6.QtCore import QObject, Signal, QThread

_BASE_DIR = Path(__file__).resolve().parent
_CONFIG_FILE = _BASE_DIR / "config.json"


def _read_env_override(var_name: str) -> str:
    """Читает переменную окружения с fallback на .env в каталоге Assistant или корне проекта."""
    val = os.environ.get(var_name, "").strip().strip('"').strip("'")
    if val:
        return val
    for env_path in (_BASE_DIR / ".env", _BASE_DIR.parent / ".env"):
        if not env_path.exists():
            continue
        try:
            for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                k, v = stripped.split("=", 1)
                if k.strip() == var_name:
                    v_clean = v.strip().strip('"').strip("'")
                    if v_clean:
                        return v_clean
        except Exception:
            pass
    return ""


def get_configured_utility_path(util_id: str) -> Optional[str]:
    """
    Возвращает пользовательский путь к утилите из переменных окружения
    (NOIRA_<ID>_PATH), .env или config.json ('utility_paths').
    """
    env_key = f"NOIRA_{util_id.upper()}_PATH"
    env_val = _read_env_override(env_key)
    if env_val:
        return os.path.expandvars(env_val)

    if _CONFIG_FILE.exists():
        try:
            cfg = json.loads(_CONFIG_FILE.read_text(encoding="utf-8"))
            util_paths = cfg.get("utility_paths", {})
            if isinstance(util_paths, dict):
                cfg_val = str(util_paths.get(util_id, "")).strip()
                if cfg_val:
                    return os.path.expandvars(cfg_val)
        except Exception:
            pass
    return None


@dataclass
class UtilityInfo:
    id: str
    name: str
    category: str
    description: str
    github_url: str
    winget_id: str = ""
    direct_url: Optional[str] = None
    exe_names: List[str] = field(default_factory=list)
    typical_paths: List[str] = field(default_factory=list)
    icon_tag: str = "tool"


UTILITIES_CATALOG: List[UtilityInfo] = [
    UtilityInfo(
        id="powertoys",
        name="Microsoft PowerToys",
        category="Система",
        description="Официальный набор инструментов Microsoft: быстрый поиск Alt+Space, сетки окон FancyZones, извлечение текста OCR и умный предпросмотр.",
        github_url="https://github.com/microsoft/PowerToys",
        winget_id="Microsoft.PowerToys",
        direct_url="https://github.com/microsoft/PowerToys/releases/latest",
        exe_names=["PowerToys.exe"],
        typical_paths=[
            r"C:\Program Files\PowerToys\PowerToys.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\PowerToys\PowerToys.exe"),
        ],
        icon_tag="system"
    ),
    UtilityInfo(
        id="bleachbit",
        name="BleachBit",
        category="Очистка",
        description="Глубокая очистка системы и диска: удаляет кэш всех браузеров, логи, дампы памяти и временные файлы без рекламы и телеметрии.",
        github_url="https://github.com/bleachbit/bleachbit",
        winget_id="BleachBit.BleachBit",
        direct_url="https://download.bleachbit.org/BleachBit-6.0.6-setup.exe",
        exe_names=["bleachbit.exe"],
        typical_paths=[
            os.path.expandvars(r"%LOCALAPPDATA%\BleachBit\bleachbit.exe"),
            r"C:\Program Files (x86)\BleachBit\bleachbit.exe",
            r"C:\Program Files\BleachBit\bleachbit.exe",
        ],
        icon_tag="disk"
    ),
    UtilityInfo(
        id="unigetui",
        name="UniGetUI (WinGetUI)",
        category="Система",
        description="Единый графический магазин и менеджер обновления всех установленных на ПК программ и пакетов (WinGet, Scoop, Chocolatey) в один клик.",
        github_url="https://github.com/marticliment/UniGetUI",
        winget_id="Devolutions.UniGetUI",
        direct_url="https://cdn.devolutions.net/download/Devolutions.UniGetUI.win-x64.2026.3.3.0.exe",
        exe_names=["UniGetUI.exe", "WingetUI.exe"],
        typical_paths=[
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\UniGetUI\UniGetUI.exe"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\WingetUI\WingetUI.exe"),
            r"C:\Program Files\UniGetUI\UniGetUI.exe",
            r"C:\Program Files\Devolutions\UniGetUI\UniGetUI.exe"
        ],
        icon_tag="system"
    ),
    UtilityInfo(
        id="bulkcrapuninstaller",
        name="Bulk Crap Uninstaller",
        category="Очистка",
        description="Профессиональный массовый деинсталлятор программ: находит и полностью удаляет софт вместе со всеми скрытыми следами в реестре и на диске.",
        github_url="https://github.com/Klocman/Bulk-Crap-Uninstaller",
        winget_id="Klocman.BulkCrapUninstaller",
        direct_url="https://github.com/BCUninstaller/Bulk-Crap-Uninstaller/releases/download/v6.3/BCUninstaller_6.3.0_setup.exe",
        exe_names=["BCUninstaller.exe"],
        typical_paths=[
            r"C:\Program Files\BCUninstaller\BCUninstaller.exe",
            r"C:\Program Files (x86)\BCUninstaller\BCUninstaller.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\BCUninstaller\BCUninstaller.exe")
        ],
        icon_tag="disk"
    ),
    UtilityInfo(
        id="wiztree",
        name="WizTree",
        category="Диски",
        description="Сверхбыстрый визуализатор накопителей: за пару секунд строит наглядную интерактивную карту того, какие папки и файлы забивают диск.",
        github_url="https://diskanalyzer.com/",
        winget_id="AntibodySoftware.WizTree",
        direct_url="https://diskanalyzer.com/files/wiztree_4_33_setup.exe",
        exe_names=["WizTree64.exe", "WizTree.exe"],
        typical_paths=[
            r"C:\Program Files\WizTree\WizTree64.exe",
            r"C:\Program Files\WizTree\WizTree.exe",
            r"C:\Program Files (x86)\WizTree\WizTree.exe"
        ],
        icon_tag="disk"
    ),
    UtilityInfo(
        id="everythingtoolbar",
        name="EverythingToolbar",
        category="Файлы",
        description="Мгновенный поиск файлов по всей системе за 0.01 сек прямо из панели задач Windows на базе движка Everything.",
        github_url="https://github.com/srwi/EverythingToolbar",
        winget_id="srwi.EverythingToolbar.Deskband",
        direct_url="https://github.com/srwi/EverythingToolbar/releases/download/3.4.0/EverythingToolbar-3.4.0-x64.exe",
        exe_names=["EverythingToolbar.Launcher.exe", "Everything.exe"],
        typical_paths=[
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\EverythingToolbar\EverythingToolbar.Launcher.exe"),
            r"C:\Program Files\EverythingToolbar\EverythingToolbar.Launcher.exe",
            r"C:\Program Files\Everything\Everything.exe"
        ],
        icon_tag="files"
    ),
    UtilityInfo(
        id="trafficmonitor",
        name="TrafficMonitor",
        category="Диагностика",
        description="Плавающий компактный монитор скорости интернета, отдачи, пинга, а также температур и нагрузки CPU, RAM и GPU на панели задач.",
        github_url="https://github.com/zhongyang219/TrafficMonitor",
        winget_id="zhongyang219.TrafficMonitor.Full",
        direct_url="https://github.com/zhongyang219/TrafficMonitor/releases/download/V1.86/TrafficMonitor_V1.86_x64.zip",
        exe_names=["TrafficMonitor.exe"],
        typical_paths=[
            os.path.expandvars(r"%LOCALAPPDATA%\TrafficMonitor\TrafficMonitor.exe"),
            r"C:\Program Files\TrafficMonitor\TrafficMonitor.exe",
            r"C:\Program Files (x86)\TrafficMonitor\TrafficMonitor.exe",
            os.path.expandvars(r"%USERPROFILE%\TrafficMonitor\TrafficMonitor.exe"),
        ],
        icon_tag="activity"
    ),
    UtilityInfo(
        id="crystaldiskinfo",
        name="CrystalDiskInfo",
        category="Диагностика",
        description="Проверка здоровья SSD и HDD накопителей: отображение температуры, процента износа ячеек памяти, отработанных часов и данных S.M.A.R.T.",
        github_url="https://github.com/hiyohiyo/CrystalDiskInfo",
        winget_id="CrystalDewWorld.CrystalDiskInfo",
        direct_url="https://sourceforge.net/projects/crystaldiskinfo/files/9.9.3/CrystalDiskInfo9_9_3.exe/download",
        exe_names=["DiskInfo64.exe", "DiskInfo32.exe", "DiskInfo.exe"],
        typical_paths=[
            r"C:\Program Files\CrystalDiskInfo\DiskInfo64.exe",
            r"C:\Program Files\CrystalDiskInfo\DiskInfo32.exe",
            r"C:\Program Files (x86)\CrystalDiskInfo\DiskInfo32.exe"
        ],
        icon_tag="activity"
    ),
    UtilityInfo(
        id="zapret",
        name="Zapret (Discord / YouTube / WinWS)",
        category="Сеть",
        description="Автономное средство устранения замедления и блокировок YouTube, Discord и других сервисов на уровне пакетов (WinWS) без сторонних VPN.",
        github_url="https://github.com/Flowseal/zapret-discord-youtube",
        winget_id="",  # Direct GitHub package
        direct_url="https://github.com/Flowseal/zapret-discord-youtube/releases/download/1.10.4/zapret-discord-youtube-1.10.4.zip",
        exe_names=["general.bat", "service.bat", "winws.exe", "zapret.exe", "goodbyedpi.exe"],
        typical_paths=[
            os.path.expandvars(r"%LOCALAPPDATA%\Zapret\general.bat"),
            os.path.expandvars(r"%LOCALAPPDATA%\Zapret\bin\winws.exe"),
            r"C:\Zapret\general.bat",
            r"C:\Program Files\Zapret\general.bat",
            os.path.expandvars(r"%USERPROFILE%\Downloads\zapret\general.bat")
        ],
        icon_tag="network"
    ),
    UtilityInfo(
        id="ventoy",
        name="Ventoy",
        category="Диски",
        description="Создание мультизагрузочных USB-накопителей: после разовой записи любые образы ISO (Windows, Linux, LiveCD) просто копируются на флешку.",
        github_url="https://github.com/ventoy/Ventoy",
        winget_id="Ventoy.Ventoy",
        direct_url="https://github.com/ventoy/Ventoy/releases/download/v1.1.18/ventoy-1.1.18-windows.zip",
        exe_names=["Ventoy2Disk.exe", "VentoyGUI.exe"],
        typical_paths=[
            os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\Ventoy.Ventoy_Microsoft.Winget.Source_8wekyb3d8bbwe\ventoy-1.1.18\Ventoy2Disk.exe"),
            os.path.expandvars(r"%LOCALAPPDATA%\Ventoy\Ventoy2Disk.exe"),
            r"C:\Program Files\Ventoy\Ventoy2Disk.exe",
            r"C:\Program Files (x86)\Ventoy\Ventoy2Disk.exe",
            os.path.expandvars(r"%USERPROFILE%\Ventoy\Ventoy2Disk.exe"),
        ],
        icon_tag="disk"
    ),
]


class InstallWorker(QThread):
    """Background worker executing silent WinGet or Direct GitHub installation."""
    log_signal = Signal(str)
    finished_signal = Signal(bool, str, str)  # (success, util_id, message)

    def __init__(self, util: UtilityInfo, parent=None):
        super().__init__(parent)
        self.util = util

    def _install_direct(self) -> bool:
        if not self.util.direct_url:
            return False

        self.log_signal.emit(f"Загрузка пакета «{self.util.name}» напрямую с GitHub / зеркала...")
        try:
            req = urllib.request.Request(
                self.util.direct_url,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
            )
            with urllib.request.urlopen(req, timeout=40) as resp:
                data = resp.read()

            target_dir = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / self.util.id.capitalize()
            target_dir.mkdir(parents=True, exist_ok=True)

            if self.util.direct_url.endswith(".zip"):
                z = zipfile.ZipFile(io.BytesIO(data))
                for member in z.infolist():
                    parts = Path(member.filename).parts
                    rel = Path(*parts[1:]) if len(parts) > 1 else Path(parts[0])
                    dest_file = target_dir / rel
                    if member.is_dir():
                        dest_file.mkdir(parents=True, exist_ok=True)
                    else:
                        dest_file.parent.mkdir(parents=True, exist_ok=True)
                        with z.open(member) as src, open(dest_file, "wb") as dst:
                            shutil.copyfileobj(src, dst)
            elif self.util.direct_url.endswith(".exe"):
                installer_path = target_dir / f"{self.util.id}_setup.exe"
                with open(installer_path, "wb") as f:
                    f.write(data)
                # Run silent installer
                subprocess.run([str(installer_path), "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES"], timeout=60)

            self.finished_signal.emit(True, self.util.id, f"«{self.util.name}» успешно установлена и готова к работе!")
            return True
        except Exception as e:
            self.finished_signal.emit(False, self.util.id, f"Ошибка загрузки: {e}")
            return False

    def run(self):
        # 1. If direct url only (no winget id), use direct installation
        if not self.util.winget_id and self.util.direct_url:
            self._install_direct()
            return

        # 2. Try WinGet
        self.log_signal.emit(f"Запуск WinGet для установки «{self.util.name}»...")
        cmd = [
            "winget", "install",
            "--id", self.util.winget_id,
            "--silent",
            "--accept-package-agreements",
            "--accept-source-agreements",
            "--disable-interactivity"
        ]
        try:
            startupinfo = None
            if os.name == "nt":
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                startupinfo.wShowWindow = 0

            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                startupinfo=startupinfo
            )

            out_lines = []
            for line in proc.stdout:
                line_str = line.strip()
                if line_str:
                    out_lines.append(line_str)
                    self.log_signal.emit(line_str)

            proc.wait()
            if proc.returncode == 0:
                self.finished_signal.emit(True, self.util.id, f"«{self.util.name}» успешно установлена!")
                return

            # Analyze error code
            code = proc.returncode
            code_hex = f"{code & 0xFFFFFFFF:08X}"

            # Code 0x8A15002B (2316632107 / -1978335189): APPINSTALLER_CLI_ERROR_UPDATE_NOT_APPLICABLE
            # Пакет уже установлен в системе и является актуальным
            if code in (2316632107, -1978335189) or code_hex == "8A15002B":
                self.log_signal.emit(f"Пакет «{self.util.name}» уже установлен в системе.")
                self.finished_signal.emit(True, self.util.id, f"«{self.util.name}» уже установлена в системе и готова к запуску!")
                return

            # Проверка: возможно, программа установилась, несмотря на ненулевой код (например, требование перезагрузки)
            if UtilitiesManager().find_executable(self.util):
                self.finished_signal.emit(True, self.util.id, f"«{self.util.name}» успешно установлена и готова к работе!")
                return

            # Fallback to direct download if 404 or not found
            if (code in (2149122452, -2145844844) or code_hex in ("80190194", "8A150014")) and self.util.direct_url:
                self.log_signal.emit("Репозиторий WinGet вернул 404. Переключаюсь на прямую установку с GitHub...")
                if self._install_direct():
                    return

            if code in (2149122452, -2145844844) or code_hex == "80190194":
                reason = "Ссылка в манифесте WinGet устарела (HTTP 404). Рекомендуется ручная установка с GitHub."
            elif code_hex in ("80070005", "80070002"):
                reason = "Требуются права администратора Windows для установки."
            elif code in (2316632084, -1978335212) or code_hex == "8A150014":
                reason = "Пакет не найден в каталоге WinGet."
            elif code == 1602:
                reason = "Установка была отменена пользователем."
            else:
                reason = f"Код ошибки WinGet: {code} (0x{code_hex})."

            self.finished_signal.emit(False, self.util.id, reason)
        except Exception as e:
            if self.util.direct_url and self._install_direct():
                return
            self.finished_signal.emit(False, self.util.id, f"Ошибка при установке: {e}")


class UtilitiesManager:
    """Manages utility catalog state, discovery, and execution."""

    def __init__(self):
        self.catalog = UTILITIES_CATALOG
        self._cache_paths: Dict[str, Optional[str]] = {}

    def _find_in_registry(self, util: UtilityInfo) -> Optional[str]:
        """Ищет установленную программу через системный реестр Windows."""
        if os.name != "nt":
            return None
        import winreg
        roots = [
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Wow6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        ]
        for hkey, subkey in roots:
            try:
                with winreg.OpenKey(hkey, subkey) as key:
                    num_subkeys = winreg.QueryInfoKey(key)[0]
                    for i in range(num_subkeys):
                        try:
                            kname = winreg.EnumKey(key, i)
                            with winreg.OpenKey(key, kname) as item_key:
                                try:
                                    disp, _ = winreg.QueryValueEx(item_key, "DisplayName")
                                    disp_lower = disp.lower()
                                    if util.name.lower() in disp_lower or util.id.lower() in disp_lower:
                                        # 1. Проверяем InstallLocation
                                        try:
                                            loc, _ = winreg.QueryValueEx(item_key, "InstallLocation")
                                            if loc and os.path.isdir(loc):
                                                for exe in util.exe_names:
                                                    cand = os.path.join(loc, exe)
                                                    if os.path.exists(cand):
                                                        return cand
                                        except Exception:
                                            pass
                                        # 2. Проверяем UninstallString
                                        try:
                                            uninst, _ = winreg.QueryValueEx(item_key, "UninstallString")
                                            if uninst:
                                                parts = uninst.split('"')
                                                clean_p = parts[1] if len(parts) > 1 else uninst.split()[0]
                                                p_dir = os.path.dirname(clean_p)
                                                for exe in util.exe_names:
                                                    cand = os.path.join(p_dir, exe)
                                                    if os.path.exists(cand):
                                                        return cand
                                        except Exception:
                                            pass
                                except Exception:
                                    pass
                        except Exception:
                            pass
            except Exception:
                pass
        return None

    def _find_in_winget_packages(self, util: UtilityInfo) -> Optional[str]:
        """Ищет установленные через WinGet портативные пакеты в %LOCALAPPDATA%\\Microsoft\\WinGet\\Packages."""
        winget_pkg_dir = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages")
        if os.path.exists(winget_pkg_dir):
            for root, dirs, files in os.walk(winget_pkg_dir):
                for exe in util.exe_names:
                    if exe.lower() in [f.lower() for f in files]:
                        return os.path.join(root, exe)
        return None

    def find_executable(self, util: UtilityInfo) -> Optional[str]:
        """Finds if executable exists on the machine."""
        # 0. Check explicit path override in .env / environment / config.json
        configured_path = get_configured_utility_path(util.id)
        if configured_path and os.path.exists(configured_path):
            self._cache_paths[util.id] = configured_path
            return configured_path

        # 1. Check typical known paths
        for path in util.typical_paths:
            if os.path.exists(path):
                self._cache_paths[util.id] = path
                return path

        # 2. Check Windows Registry
        reg_found = self._find_in_registry(util)
        if reg_found and os.path.exists(reg_found):
            self._cache_paths[util.id] = reg_found
            return reg_found

        # 3. Check WinGet Packages Directory
        winget_found = self._find_in_winget_packages(util)
        if winget_found and os.path.exists(winget_found):
            self._cache_paths[util.id] = winget_found
            return winget_found

        # 4. Check PATH
        for exe in util.exe_names:
            found = shutil.which(exe)
            if found:
                self._cache_paths[util.id] = found
                return found

        # 5. Check specific AppData and Program Files directories (fast direct check)
        search_roots = [
            os.path.expandvars(r"%LOCALAPPDATA%\BleachBit"),
            os.path.expandvars(r"%LOCALAPPDATA%\Zapret"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs"),
            os.environ.get("ProgramFiles", "C:\\Program Files"),
            os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)"),
        ]
        for root_dir in search_roots:
            if not os.path.exists(root_dir):
                continue
            for root, dirs, files in os.walk(root_dir):
                depth = root[len(root_dir):].count(os.sep)
                if depth > 2:
                    dirs.clear()
                    continue
                for exe in util.exe_names:
                    if exe.lower() in [f.lower() for f in files]:
                        full_path = os.path.join(root, exe)
                        self._cache_paths[util.id] = full_path
                        return full_path

        self._cache_paths[util.id] = None
        return None

    def is_installed(self, util: UtilityInfo) -> bool:
        return self.find_executable(util) is not None

    def launch(self, util: UtilityInfo) -> bool:
        exe_path = self.find_executable(util)
        if not exe_path or not os.path.exists(exe_path):
            return False

        try:
            cwd = os.path.dirname(exe_path)
            # Batch scripts (.bat, .cmd)
            if exe_path.lower().endswith((".bat", ".cmd")):
                if os.name == "nt":
                    os.startfile(exe_path)
                else:
                    subprocess.Popen(["bash", exe_path], cwd=cwd)
                return True

            # Binary executable
            if os.name == "nt":
                DETACHED_PROCESS = 0x00000008
                CREATE_NEW_PROCESS_GROUP = 0x00000200
                subprocess.Popen(
                    [exe_path],
                    cwd=cwd,
                    creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
                    close_fds=True
                )
            else:
                subprocess.Popen([exe_path], cwd=cwd)
            return True
        except Exception:
            try:
                os.startfile(exe_path)
                return True
            except Exception:
                return False
