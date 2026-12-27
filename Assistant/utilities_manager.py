"""
Utilities Manager for «NoiraLimai» v5.0.
- 50 уникальных недублирующихся утилит по категориям (Система, Очистка, Диски,
  Диагностика, Сеть, Файлы, Игры/GPU, Звук/Медиа, Безопасность).
- Набор «Чистая Windows (1 клик)» из 13 базовых программ (Chrome, AyuGram, Steam,
  Epic Games, Spotify, Яндекс Музыка, Discord, Happ, Logitech G HUB, ASUS GlideX,
  Ubisoft Connect, NVIDIA App, GitHub Desktop) с проверкой установки и пакетной загрузкой.
"""

import io
import json
import os
import shutil
import subprocess
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import QThread, Signal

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
    winget_source: str = ""
    registry_keywords: List[str] = field(default_factory=list)


UTILITIES_CATALOG: List[UtilityInfo] = [
    # --- СИСТЕМА ---
    UtilityInfo(
        id="powertoys",
        name="Microsoft PowerToys",
        category="Система",
        description="Набор инструментов Microsoft: быстрый поиск Alt+Space, сетки окон FancyZones, OCR-распознавание текста и умный предпросмотр.",
        github_url="https://github.com/microsoft/PowerToys",
        winget_id="Microsoft.PowerToys",
        direct_url="https://github.com/microsoft/PowerToys/releases/latest",
        exe_names=["PowerToys.exe"],
        typical_paths=[
            r"C:\Program Files\PowerToys\PowerToys.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\PowerToys\PowerToys.exe"),
        ],
        icon_tag="system",
    ),
    UtilityInfo(
        id="unigetui",
        name="UniGetUI (WinGetUI)",
        category="Система",
        description="Единый графический менеджер установки и обновления всех программ и пакетов (WinGet, Scoop, Chocolatey) в один клик.",
        github_url="https://github.com/marticliment/UniGetUI",
        winget_id="Devolutions.UniGetUI",
        exe_names=["UniGetUI.exe", "WingetUI.exe"],
        typical_paths=[
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\UniGetUI\UniGetUI.exe"),
            r"C:\Program Files\UniGetUI\UniGetUI.exe",
            r"C:\Program Files\Devolutions\UniGetUI\UniGetUI.exe",
        ],
        icon_tag="system",
    ),
    UtilityInfo(
        id="autoruns",
        name="Sysinternals Autoruns",
        category="Система",
        description="Полный аудит всех элементов автозагрузки Windows: планировщик, службы, расширения проводника и фоновые драйверы.",
        github_url="https://learn.microsoft.com/sysinternals/downloads/autoruns",
        winget_id="Microsoft.Sysinternals.Autoruns",
        exe_names=["Autoruns64.exe", "Autoruns.exe"],
        icon_tag="system",
    ),
    UtilityInfo(
        id="procexp",
        name="Sysinternals Process Explorer",
        category="Система",
        description="Продвинутый диспетчер задач: показывает дерево процессов, открытые хэндлы, DLL-библиотеки и точную нагрузку CPU/GPU/I-O.",
        github_url="https://learn.microsoft.com/sysinternals/downloads/process-explorer",
        winget_id="Microsoft.Sysinternals.ProcessExplorer",
        exe_names=["procexp64.exe", "procexp.exe"],
        icon_tag="system",
    ),
    UtilityInfo(
        id="winaerotweaker",
        name="Winaero Tweaker",
        category="Система",
        description="Тонкая настройка скрытых параметров Windows: классическое контекстное меню, отключение рекламы, Aero, хоткеи и поведение оболочки.",
        github_url="https://winaero.com/winaero-tweaker/",
        winget_id="winaero.tweaker",
        exe_names=["WinaeroTweaker.exe"],
        typical_paths=[r"C:\Program Files\Winaero Tweaker\WinaeroTweaker.exe"],
        icon_tag="system",
    ),
    UtilityInfo(
        id="shutup10",
        name="O&O ShutUp10++",
        category="Система",
        description="Бесплатный инструмент приватности: отключает телеметрию Windows, сбор диагностических данных, рекламу и лишние фоновые службы.",
        github_url="https://www.oo-software.com/en/shutup10",
        winget_id="OO-Software.ShutUp10",
        exe_names=["OOSU10.exe"],
        icon_tag="system",
    ),

    # --- ОЧИСТКА ---
    UtilityInfo(
        id="bleachbit",
        name="BleachBit",
        category="Очистка",
        description="Глубокая очистка системы и диска: удаляет кэш всех браузеров, логи, дампы памяти и временные файлы без рекламы.",
        github_url="https://github.com/bleachbit/bleachbit",
        winget_id="BleachBit.BleachBit",
        direct_url="https://download.bleachbit.org/BleachBit-6.0.6-setup.exe",
        exe_names=["bleachbit.exe"],
        typical_paths=[
            os.path.expandvars(r"%LOCALAPPDATA%\BleachBit\bleachbit.exe"),
            r"C:\Program Files (x86)\BleachBit\bleachbit.exe",
            r"C:\Program Files\BleachBit\bleachbit.exe",
        ],
        icon_tag="disk",
    ),
    UtilityInfo(
        id="bulkcrapuninstaller",
        name="Bulk Crap Uninstaller",
        category="Очистка",
        description="Массовый деинсталлятор программ: находит и полностью удаляет софт вместе со всеми скрытыми следами в реестре и на диске.",
        github_url="https://github.com/Klocman/Bulk-Crap-Uninstaller",
        winget_id="Klocman.BulkCrapUninstaller",
        exe_names=["BCUninstaller.exe"],
        typical_paths=[
            r"C:\Program Files\BCUninstaller\BCUninstaller.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\BCUninstaller\BCUninstaller.exe"),
        ],
        icon_tag="disk",
    ),

    # --- ИГРЫ И GPU ---
    UtilityInfo(
        id="ddu",
        name="Display Driver Uninstaller (DDU)",
        category="Игры/GPU",
        description="Эталонный инструмент для полного удаления видеодрайверов NVIDIA / AMD / Intel без конфликтов и остаточных ключей реестра.",
        github_url="https://www.wagnardsoft.com/",
        winget_id="Wagnardsoft.DisplayDriverUninstaller",
        exe_names=["Display Driver Uninstaller.exe"],
        icon_tag="gpu",
    ),
    UtilityInfo(
        id="afterburner",
        name="MSI Afterburner",
        category="Игры/GPU",
        description="Управление частотами, кривой вентиляторов и напряжением видеокарты + оверлей FPS, температур и времени кадра (RTSS).",
        github_url="https://www.msi.com/Landing/afterburner/graphics-cards",
        winget_id="Guru3D.Afterburner",
        exe_names=["MSIAfterburner.exe"],
        typical_paths=[r"C:\Program Files (x86)\MSI Afterburner\MSIAfterburner.exe"],
        icon_tag="gpu",
    ),
    UtilityInfo(
        id="gpuz",
        name="TechPowerUp GPU-Z",
        category="Игры/GPU",
        description="Точные технические характеристики и сенсоры видеокарты: VRAM, тип памяти, шина PCIe, VBIOS и энергопотребление.",
        github_url="https://www.techpowerup.com/gpuz/",
        winget_id="TechPowerUp.GPU-Z",
        exe_names=["GPU-Z.exe"],
        icon_tag="gpu",
    ),

    # --- ДИСКИ ---
    UtilityInfo(
        id="wiztree",
        name="WizTree",
        category="Диски",
        description="Сверхбыстрый визуализатор накопителей (читает MFT NTFS за 1–2 сек): строит карту папок, забивающих диск.",
        github_url="https://diskanalyzer.com/",
        winget_id="AntibodySoftware.WizTree",
        exe_names=["WizTree64.exe", "WizTree.exe"],
        typical_paths=[
            r"C:\Program Files\WizTree\WizTree64.exe",
            r"C:\Program Files\WizTree\WizTree.exe",
        ],
        icon_tag="disk",
    ),
    UtilityInfo(
        id="crystaldiskmark",
        name="CrystalDiskMark",
        category="Диски",
        description="Бенчмарк накопителей: замеряет реальную последовательную и случайную 4K-скорость чтения/записи SSD и HDD.",
        github_url="https://crystalmark.info/",
        winget_id="CrystalDewWorld.CrystalDiskMark",
        exe_names=["DiskMark64.exe", "DiskMark.exe"],
        typical_paths=[r"C:\Program Files\CrystalDiskMark8\DiskMark64.exe"],
        icon_tag="disk",
    ),
    UtilityInfo(
        id="rufus",
        name="Rufus",
        category="Диски",
        description="Быстрая запись загрузочных USB-флешек из ISO Windows 10/11 и Linux (включая обход проверки TPM 2.0 и Microsoft Account).",
        github_url="https://github.com/pbatard/rufus",
        winget_id="Rufus.Rufus",
        exe_names=["rufus.exe"],
        icon_tag="disk",
    ),
    UtilityInfo(
        id="ventoy",
        name="Ventoy",
        category="Диски",
        description="Мультизагрузочная флешка: после разовой подготовки на неё можно просто копировать любые ISO-образы без форматирования.",
        github_url="https://github.com/ventoy/Ventoy",
        winget_id="Ventoy.Ventoy",
        direct_url="https://github.com/ventoy/Ventoy/releases/download/v1.1.18/ventoy-1.1.18-windows.zip",
        exe_names=["Ventoy2Disk.exe", "VentoyGUI.exe"],
        icon_tag="disk",
    ),

    # --- ДИАГНОСТИКА ---
    UtilityInfo(
        id="trafficmonitor",
        name="TrafficMonitor",
        category="Диагностика",
        description="Компактный плавающий виджет скорости сети, загрузки CPU/RAM и температур на панели задач Windows.",
        github_url="https://github.com/zhongyang219/TrafficMonitor",
        winget_id="zhongyang219.TrafficMonitor.Full",
        direct_url="https://github.com/zhongyang219/TrafficMonitor/releases/download/V1.86/TrafficMonitor_V1.86_x64.zip",
        exe_names=["TrafficMonitor.exe"],
        typical_paths=[
            os.path.expandvars(r"%LOCALAPPDATA%\TrafficMonitor\TrafficMonitor.exe"),
            r"C:\Program Files\TrafficMonitor\TrafficMonitor.exe",
        ],
        icon_tag="activity",
    ),
    UtilityInfo(
        id="crystaldiskinfo",
        name="CrystalDiskInfo",
        category="Диагностика",
        description="Мониторинг здоровья SSD/HDD: температура, остаток ресурса TBW (%), отработанные часы и атрибуты S.M.A.R.T.",
        github_url="https://github.com/hiyohiyo/CrystalDiskInfo",
        winget_id="CrystalDewWorld.CrystalDiskInfo",
        exe_names=["DiskInfo64.exe", "DiskInfo32.exe", "DiskInfo.exe"],
        typical_paths=[
            r"C:\Program Files\CrystalDiskInfo\DiskInfo64.exe",
            r"C:\Program Files\CrystalDiskInfo\DiskInfo32.exe",
        ],
        icon_tag="activity",
    ),
    UtilityInfo(
        id="hwinfo",
        name="HWiNFO64",
        category="Диагностика",
        description="Профессиональный мониторинг всех аппаратных датчиков: температуры VRM, SSD, ядер CPU, напряжения и обороты кулеров.",
        github_url="https://www.hwinfo.com/",
        winget_id="REALiX.HWiNFO",
        exe_names=["HWiNFO64.exe"],
        typical_paths=[r"C:\Program Files\HWiNFO64\HWiNFO64.exe"],
        icon_tag="activity",
    ),
    UtilityInfo(
        id="cpuz",
        name="CPU-Z",
        category="Диагностика",
        description="Точный паспорт процессора, материнской платы, сокета, версий BIOS и XMP-таймингов оперативной памяти.",
        github_url="https://www.cpuid.com/softwares/cpu-z.html",
        winget_id="CPUID.CPU-Z",
        exe_names=["cpuz.exe"],
        typical_paths=[r"C:\Program Files\CPUID\CPU-Z\cpuz.exe"],
        icon_tag="activity",
    ),
    UtilityInfo(
        id="occt",
        name="OCCT Personal",
        category="Диагностика",
        description="Комплексный стресс-тест стабильности процессора, ОЗУ, видеокарты, VRAM и блока питания с поиском ошибок ядра.",
        github_url="https://www.ocbase.com/",
        winget_id="OCBase.OCCT.Personal",
        exe_names=["OCCT.exe"],
        icon_tag="activity",
    ),
    UtilityInfo(
        id="latencymon",
        name="LatencyMon",
        category="Диагностика",
        description="Анализатор системных задержек (DPC/ISR latency): находит драйверы, вызывающие микрофризы в играх и щелчки звука.",
        github_url="https://www.resplendence.com/latencymon",
        winget_id="Resplendence.LatencyMon",
        exe_names=["LatMon.exe"],
        typical_paths=[r"C:\Program Files\LatencyMon\LatMon.exe"],
        icon_tag="activity",
    ),

    # --- СЕТЬ ---
    UtilityInfo(
        id="zapret",
        name="Zapret (Discord / YouTube / WinWS)",
        category="Сеть",
        description="Автономный обход замедлений и DPI-блокировок YouTube и Discord на уровне сетевых пакетов (WinWS) без снижения скорости.",
        github_url="https://github.com/Flowseal/zapret-discord-youtube",
        winget_id="",
        direct_url="https://github.com/Flowseal/zapret-discord-youtube/releases/download/1.10.4/zapret-discord-youtube-1.10.4.zip",
        exe_names=["general.bat", "service.bat", "winws.exe", "zapret.exe"],
        typical_paths=[
            os.path.expandvars(r"%LOCALAPPDATA%\Zapret\general.bat"),
            r"C:\Zapret\general.bat",
            os.path.expandvars(r"%USERPROFILE%\Downloads\zapret\general.bat"),
        ],
        icon_tag="network",
    ),
    UtilityInfo(
        id="tcpview",
        name="Sysinternals TCPView",
        category="Сеть",
        description="Живой список всех активных TCP/UDP соединений ПК: видно какой процесс, куда и по какому порту подключается.",
        github_url="https://learn.microsoft.com/sysinternals/downloads/tcpview",
        winget_id="Microsoft.Sysinternals.TCPView",
        exe_names=["tcpview64.exe", "tcpview.exe"],
        icon_tag="network",
    ),
    UtilityInfo(
        id="wireshark",
        name="Wireshark",
        category="Сеть",
        description="Глубокий анализатор сетевого трафика и пакетов с фильтрами протоколов для отладки сети и диагностики пинга.",
        github_url="https://github.com/wireshark/wireshark",
        winget_id="WiresharkFoundation.Wireshark",
        exe_names=["Wireshark.exe"],
        typical_paths=[r"C:\Program Files\Wireshark\Wireshark.exe"],
        icon_tag="network",
    ),
    UtilityInfo(
        id="cloudflarewarp",
        name="Cloudflare WARP",
        category="Сеть",
        description="Быстрый зашифрованный DNS и сетевой туннель Cloudflare 1.1.1.1 для стабильных маршрутов и защиты публичного Wi-Fi.",
        github_url="https://1.1.1.1/",
        winget_id="Cloudflare.Warp",
        exe_names=["Cloudflare WARP.exe"],
        typical_paths=[r"C:\Program Files\Cloudflare\Cloudflare WARP\Cloudflare WARP.exe"],
        icon_tag="network",
    ),
    UtilityInfo(
        id="speedtestcli",
        name="Ookla Speedtest CLI",
        category="Сеть",
        description="Официальная консольная утилита замера пропускной способности канала, джиттера и задержки без браузера.",
        github_url="https://www.speedtest.net/apps/cli",
        winget_id="Ookla.Speedtest.CLI",
        exe_names=["speedtest.exe"],
        icon_tag="network",
    ),
    UtilityInfo(
        id="qbittorrent",
        name="qBittorrent",
        category="Сеть",
        description="Лёгкий и надёжный торрент-клиент с открытым исходным кодом, без встроенной рекламы и лишних сервисов.",
        github_url="https://github.com/qbittorrent/qBittorrent",
        winget_id="qBittorrent.qBittorrent",
        exe_names=["qbittorrent.exe"],
        typical_paths=[r"C:\Program Files\qBittorrent\qbittorrent.exe"],
        icon_tag="network",
    ),

    # --- ФАЙЛЫ ---
    UtilityInfo(
        id="everythingtoolbar",
        name="EverythingToolbar",
        category="Файлы",
        description="Мгновенный поиск файлов прямо из панели задач Windows на базе движка индексации Everything.",
        github_url="https://github.com/srwi/EverythingToolbar",
        winget_id="srwi.EverythingToolbar.Deskband",
        exe_names=["EverythingToolbar.Launcher.exe"],
        typical_paths=[os.path.expandvars(r"%LOCALAPPDATA%\Programs\EverythingToolbar\EverythingToolbar.Launcher.exe")],
        icon_tag="files",
    ),
    UtilityInfo(
        id="everything",
        name="Everything Search",
        category="Файлы",
        description="Отдельный молниеносный поисковик файлов и папок на всех дисках Windows по имени и маске в реальном времени.",
        github_url="https://www.voidtools.com/",
        winget_id="voidtools.Everything",
        exe_names=["Everything.exe"],
        typical_paths=[r"C:\Program Files\Everything\Everything.exe"],
        icon_tag="files",
    ),
    UtilityInfo(
        id="7zip",
        name="7-Zip",
        category="Файлы",
        description="Быстрый и компактный архиватор с высокой степенью сжатия: полная поддержка .7z, .zip, .rar, .tar, .iso и .wim.",
        github_url="https://www.7-zip.org/",
        winget_id="7zip.7zip",
        exe_names=["7zFM.exe", "7zG.exe"],
        typical_paths=[r"C:\Program Files\7-Zip\7zFM.exe"],
        icon_tag="files",
    ),
    UtilityInfo(
        id="notepadpp",
        name="Notepad++",
        category="Файлы",
        description="Сверхлёгкий редактор текста, конфигов и исходного кода с вкладками, регулярными выражениями и подсветкой 80+ языков.",
        github_url="https://github.com/notepad-plus-plus/notepad-plus-plus",
        winget_id="Notepad++.Notepad++",
        exe_names=["notepad++.exe"],
        typical_paths=[r"C:\Program Files\Notepad++\notepad++.exe"],
        icon_tag="files",
    ),

    # --- ЗВУК И МЕДИА ---
    UtilityInfo(
        id="eartrumpet",
        name="EarTrumpet",
        category="Звук/Медиа",
        description="Удобный микшер громкости в трее: отдельная регулировка звука каждого окна/игры и переброс между устройствами вывода.",
        github_url="https://github.com/File-New-Project/EarTrumpet",
        winget_id="File-New-Project.EarTrumpet",
        exe_names=["EarTrumpet.exe"],
        icon_tag="media",
    ),
    UtilityInfo(
        id="sharex",
        name="ShareX",
        category="Звук/Медиа",
        description="Мощный комбайн для скриншотов выделенной области, пипетки цветов, записи GIF и распознавания текста с экрана.",
        github_url="https://github.com/ShareX/ShareX",
        winget_id="ShareX.ShareX",
        exe_names=["ShareX.exe"],
        typical_paths=[r"C:\Program Files\ShareX\ShareX.exe"],
        icon_tag="media",
    ),
    UtilityInfo(
        id="obsstudio",
        name="OBS Studio",
        category="Звук/Медиа",
        description="Профессиональная студия захвата экрана и стриминга со сценами, фильтрами микрофона и аппаратным кодированием.",
        github_url="https://github.com/obsproject/obs-studio",
        winget_id="OBSProject.OBSStudio",
        exe_names=["obs64.exe"],
        typical_paths=[r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"],
        icon_tag="media",
    ),
    UtilityInfo(
        id="vlc",
        name="VLC Media Player",
        category="Звук/Медиа",
        description="Надёжный мультиформатный видео- и аудиоплеер, воспроизводящий любые локальные файлы, клипы и сетевые потоки.",
        github_url="https://github.com/videolan/vlc",
        winget_id="VideoLAN.VLC",
        exe_names=["vlc.exe"],
        typical_paths=[r"C:\Program Files\VideoLAN\VLC\vlc.exe"],
        icon_tag="media",
    ),

    # --- БЕЗОПАСНОСТЬ ---
    UtilityInfo(
        id="keepassxc",
        name="KeePassXC",
        category="Безопасность",
        description="Офлайн-сейф паролей: хранит все логины и ключи локально в зашифрованном AES-256 контейнере .kdbx без облаков.",
        github_url="https://github.com/keepassxreboot/keepassxc",
        winget_id="KeePassXCTeam.KeePassXC",
        exe_names=["KeePassXC.exe"],
        typical_paths=[r"C:\Program Files\KeePassXC\KeePassXC.exe"],
        icon_tag="security",
    ),
    UtilityInfo(
        id="bitwarden",
        name="Bitwarden",
        category="Безопасность",
        description="Open-source облачный менеджер паролей со сквозным шифрованием и удобной синхронизацией между ПК и телефоном.",
        github_url="https://github.com/bitwarden/clients",
        winget_id="Bitwarden.Bitwarden",
        exe_names=["Bitwarden.exe"],
        typical_paths=[os.path.expandvars(r"%LOCALAPPDATA%\Programs\Bitwarden\Bitwarden.exe")],
        icon_tag="security",
    ),

    # --- НОВЫЕ УТИЛИТЫ (WINDOWS 10, РАСШИРЕНИЕ ДО 50) ---
    UtilityInfo(
        id="optimizer",
        name="Optimizer",
        category="Очистка",
        description="Open-source очистка и ускорение Windows 10: отключение телеметрии, Cortana, фоновых служб и очистка системного кэша.",
        github_url="https://github.com/hellzerg/optimizer",
        winget_id="hellzerg.Optimizer",
        direct_url="https://github.com/hellzerg/optimizer/releases/latest",
        exe_names=["Optimizer.exe"],
        icon_tag="clean",
    ),
    UtilityInfo(
        id="czkawka",
        name="Czkawka",
        category="Очистка",
        description="Сверхбыстрый поиск и удаление дубликатов файлов, пустых папок и битых медиафайлов на диске.",
        github_url="https://github.com/qarmin/czkawka",
        winget_id="qarmin.Czkawka",
        direct_url="https://github.com/qarmin/czkawka/releases/latest",
        exe_names=["czkawka_gui.exe", "czkawka.exe"],
        icon_tag="clean",
    ),
    UtilityInfo(
        id="portmaster",
        name="Portmaster",
        category="Безопасность",
        description="Open-source фаервол с контролем сетевых соединений каждой программы и блокировкой трекеров на уровне системы.",
        github_url="https://github.com/safing/portmaster",
        winget_id="Safing.Portmaster",
        direct_url="https://github.com/safing/portmaster/releases/latest",
        exe_names=["portmaster-start.exe", "Portmaster.exe"],
        typical_paths=[r"C:\Program Files\Safing\Portmaster\portmaster-start.exe"],
        icon_tag="security",
    ),
    UtilityInfo(
        id="cryptomator",
        name="Cryptomator",
        category="Безопасность",
        description="Прозрачное шифрование папок и локальных хранилищ алгоритмом AES-256 перед сохранением на диск или в облако.",
        github_url="https://github.com/cryptomator/cryptomator",
        winget_id="Cryptomator.Cryptomator",
        direct_url="https://github.com/cryptomator/cryptomator/releases/latest",
        exe_names=["Cryptomator.exe"],
        typical_paths=[r"C:\Program Files\Cryptomator\Cryptomator.exe"],
        icon_tag="security",
    ),
    UtilityInfo(
        id="nvcleanstall",
        name="NVCleanstall",
        category="Игры/GPU",
        description="Установка чистого драйвера NVIDIA без телеметрии, GeForce Experience и лишних фоновых служб.",
        github_url="https://www.techpowerup.com/nvcleanstall/",
        winget_id="TechPowerUp.NVCleanstall",
        exe_names=["NVCleanstall.exe"],
        icon_tag="gpu",
    ),
    UtilityInfo(
        id="magpie",
        name="Magpie",
        category="Игры/GPU",
        description="Апскейл оконных и старых игр на весь экран с помощью шейдеров FSR, Anime4K и Lanczos с минимальной задержкой.",
        github_url="https://github.com/Blinue/Magpie",
        winget_id="Blinue.Magpie",
        direct_url="https://github.com/Blinue/Magpie/releases/latest",
        exe_names=["Magpie.exe"],
        icon_tag="gpu",
    ),
    UtilityInfo(
        id="wub",
        name="Windows Update Blocker",
        category="Система",
        description="Мгновенная блокировка и разблокировка автоматических обновлений Windows 10 в один клик без правки реестра.",
        github_url="https://www.sordum.org/9470/windows-update-blocker-v1-8/",
        direct_url="https://www.sordum.org/files/downloads.php?st-windows-update-blocker",
        exe_names=["Wub_x64.exe", "Wub.exe"],
        icon_tag="system",
    ),
    UtilityInfo(
        id="openshell",
        name="Open-Shell Menu",
        category="Система",
        description="Классическое быстрое меню «Пуск», кастомизация панели задач и расширенные кнопки проводника Windows 10.",
        github_url="https://github.com/Open-Shell/Open-Shell-Menu",
        winget_id="Open-Shell.Open-Shell-Menu",
        direct_url="https://github.com/Open-Shell/Open-Shell-Menu/releases/latest",
        exe_names=["StartMenu.exe", "OpenShellMenu.exe"],
        typical_paths=[r"C:\Program Files\Open-Shell\StartMenu.exe"],
        icon_tag="system",
    ),
    UtilityInfo(
        id="translucenttb",
        name="TranslucentTB",
        category="Система",
        description="Гибкая настройка прозрачности, акрила и размытия панели задач Windows 10 для чистого минималистичного стола.",
        github_url="https://github.com/TranslucentTB/TranslucentTB",
        winget_id="9PF4KZ2VN4W9",
        winget_source="msstore",
        direct_url="https://github.com/TranslucentTB/TranslucentTB/releases/latest",
        exe_names=["TranslucentTB.exe"],
        icon_tag="system",
    ),
    UtilityInfo(
        id="testmem5",
        name="TestMem5 (TM5)",
        category="Диагностика",
        description="Точный стресс-тест стабильности оперативной памяти и профилей XMP/EXPO для выявления скрытых ошибок ОЗУ.",
        github_url="https://github.com/CoolCmd/TestMem5",
        direct_url="https://github.com/CoolCmd/TestMem5/releases/latest",
        exe_names=["TM5.exe", "TestMem5.exe"],
        icon_tag="diag",
    ),
    UtilityInfo(
        id="librehardwaremonitor",
        name="LibreHardwareMonitor",
        category="Диагностика",
        description="Open-source мониторинг температур CPU/GPU, напряжений, скоростей кулеров и нагрузки компонентов в реальном времени.",
        github_url="https://github.com/LibreHardwareMonitor/LibreHardwareMonitor",
        winget_id="LibreHardwareMonitor.LibreHardwareMonitor",
        direct_url="https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases/latest",
        exe_names=["LibreHardwareMonitor.exe"],
        icon_tag="diag",
    ),
    UtilityInfo(
        id="nanazip",
        name="NanaZip",
        category="Файлы",
        description="Современный open-source архиватор на базе 7-Zip с поддержкой быстрых алгоритмов сжатия Zstandard и Brotli.",
        github_url="https://github.com/M2Team/NanaZip",
        winget_id="M2Team.NanaZip",
        direct_url="https://github.com/M2Team/NanaZip/releases/latest",
        exe_names=["NanaZipG.exe", "NanaZip.exe"],
        icon_tag="files",
    ),
    UtilityInfo(
        id="equalizerapo",
        name="Equalizer APO",
        category="Звук/Медиа",
        description="Системный параметрический эквалайзер с нулевой задержкой для тонкой настройки звука наушников и микрофона.",
        github_url="https://sourceforge.net/projects/equalizerapo/",
        winget_id="EqualizerAPO.EqualizerAPO",
        exe_names=["Configurator.exe", "Editor.exe"],
        typical_paths=[r"C:\Program Files\EqualizerAPO\Configurator.exe"],
        icon_tag="media",
    ),
]


# =============================================================================
# 13 обязательных программ для чистой Windows («Пакет 1 клик» v3.0)
# =============================================================================
ESSENTIAL_WINDOWS_APPS: List[UtilityInfo] = [
    UtilityInfo(
        id="chrome",
        name="Google Chrome",
        category="Браузер",
        description="Быстрый веб-браузер от Google с синхронизацией вкладок и расширений.",
        github_url="https://www.google.com/chrome/",
        winget_id="Google.Chrome",
        exe_names=["chrome.exe"],
        typical_paths=[
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        ],
        registry_keywords=["google chrome"],
    ),
    UtilityInfo(
        id="ayugram",
        name="AyuGram Desktop",
        category="Мессенджер",
        description="Улучшенный десктопный клиент Telegram с расширенными настройками.",
        github_url="https://github.com/AyuGram/AyuGramDesktop",
        winget_id="RadolynLabs.AyuGramDesktop",
        exe_names=["AyuGram.exe"],
        typical_paths=[
            r"D:\ayugramm\AyuGram.exe",
            os.path.expandvars(r"%APPDATA%\AyuGram Desktop\AyuGram.exe"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\AyuGram\AyuGram.exe"),
            os.path.expandvars(r"%USERPROFILE%\Desktop\AyuGram.exe"),
            os.path.expandvars(r"%USERPROFILE%\OneDrive\Desktop\AyuGram.exe"),
        ],
        registry_keywords=["ayugram"],
    ),
    UtilityInfo(
        id="steam",
        name="Steam",
        category="Игры",
        description="Крупнейшая платформа для ПК-игр, библиотеки, друзей и Steam Workshop.",
        github_url="https://store.steampowered.com/about/",
        winget_id="Valve.Steam",
        exe_names=["steam.exe"],
        typical_paths=[
            r"C:\Program Files (x86)\Steam\steam.exe",
            r"D:\Steam\steam.exe",
        ],
        registry_keywords=["steam"],
    ),
    UtilityInfo(
        id="epicgames",
        name="Epic Games Launcher",
        category="Игры",
        description="Лаунчер игр Epic Games Store (Fortnite, Unreal, бесплатные раздачи).",
        github_url="https://store.epicgames.com/download",
        winget_id="EpicGames.EpicGamesLauncher",
        exe_names=["EpicGamesLauncher.exe"],
        typical_paths=[
            r"D:\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe",
            r"C:\Program Files (x86)\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe",
            r"C:\Program Files (x86)\Epic Games\Launcher\Portal\Binaries\Win32\EpicGamesLauncher.exe",
        ],
        registry_keywords=["epic games launcher"],
    ),
    UtilityInfo(
        id="spotify",
        name="Spotify",
        category="Музыка",
        description="Стриминг-сервис музыки и подкастов для Windows.",
        github_url="https://www.spotify.com/download/windows/",
        winget_id="Spotify.Spotify",
        exe_names=["Spotify.exe"],
        typical_paths=[os.path.expandvars(r"%APPDATA%\Spotify\Spotify.exe")],
        registry_keywords=["spotify"],
    ),
    UtilityInfo(
        id="yandexmusic",
        name="Яндекс Музыка",
        category="Музыка",
        description="Десктопное приложение Яндекс Музыки с «Моей волной» и Lossless-качеством.",
        github_url="https://music.yandex.ru/download/",
        winget_id="Yandex.Music",
        exe_names=["Яндекс Музыка.exe", "YandexMusic.exe"],
        typical_paths=[
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\YandexMusic\Яндекс Музыка.exe"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\YandexMusic\YandexMusic.exe"),
        ],
        registry_keywords=["яндекс музыка", "yandex music"],
    ),
    UtilityInfo(
        id="discord",
        name="Discord",
        category="Общение",
        description="Голосовые каналы, демонстрация экрана и серверы для общения и игр.",
        github_url="https://discord.com/download",
        winget_id="Discord.Discord",
        exe_names=["Update.exe", "Discord.exe"],
        typical_paths=[os.path.expandvars(r"%LOCALAPPDATA%\Discord\Update.exe")],
        registry_keywords=["discord"],
    ),
    UtilityInfo(
        id="happ",
        name="Happ (Proxy Utility)",
        category="Сеть",
        description="Быстрый мультипротокольный прокси-клиент для Windows (VLESS/Trojan/Reality).",
        github_url="https://github.com/Happ-proxy/happ-desktop",
        winget_id="Happ.Happ",
        exe_names=["Happ.exe"],
        typical_paths=[
            r"C:\Program Files\FlyFrogLLC\Happ\Happ.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Happ\Happ.exe"),
        ],
        registry_keywords=["happ"],
    ),
    UtilityInfo(
        id="lghub",
        name="Logitech G HUB",
        category="Периферия",
        description="Настройка DPI мыши, макросов, подсветки и звука гарнитуры Logitech.",
        github_url="https://www.logitechg.com/innovation/g-hub.html",
        winget_id="Logitech.GHUB",
        exe_names=["lghub.exe"],
        typical_paths=[r"C:\Program Files\LGHUB\lghub.exe"],
        registry_keywords=["logitech g hub"],
    ),
    UtilityInfo(
        id="asusglidex",
        name="ASUS GlideX",
        category="Устройства",
        description="Бесшовное объединение экрана и передачи файлов между ПК и смартфоном ASUS.",
        github_url="https://glidex.asus.com/",
        winget_id="9PLH2SV1DVK5",
        winget_source="msstore",
        exe_names=["GlideX.exe", "GlideXService.exe"],
        typical_paths=[r"C:\Program Files\ASUS\GlideX"],
        registry_keywords=["glidex"],
    ),
    UtilityInfo(
        id="ubisoftconnect",
        name="Ubisoft Connect",
        category="Игры",
        description="Клиент запуска игр и сервисов Ubisoft на ПК.",
        github_url="https://ubisoftconnect.com/",
        winget_id="Ubisoft.Connect",
        exe_names=["UbisoftConnect.exe", "upc.exe"],
        typical_paths=[
            r"C:\Program Files (x86)\Ubisoft\Ubisoft Game Launcher\UbisoftConnect.exe",
            r"C:\Program Files (x86)\Ubisoft\Ubisoft Game Launcher\upc.exe",
        ],
        registry_keywords=["ubisoft connect"],
    ),
    UtilityInfo(
        id="nvidiaapp",
        name="NVIDIA App",
        category="Драйверы/GPU",
        description="Обновление Game Ready драйверов, ShadowPlay, настройки 3D и оверлей GPU.",
        github_url="https://www.nvidia.com/ru-ru/software/nvidia-app/",
        winget_id="XP8CLZL93F5Z4P",
        winget_source="msstore",
        exe_names=["NVIDIA app.exe", "NVIDIA Overlay.exe"],
        typical_paths=[
            r"C:\Program Files\NVIDIA Corporation\NVIDIA app\CEF\NVIDIA app.exe",
            r"C:\Program Files\NVIDIA Corporation\NVIDIA App\ShadowPlay",
        ],
        registry_keywords=["nvidia app"],
    ),
    UtilityInfo(
        id="githubdesktop",
        name="GitHub Desktop",
        category="Разработка",
        description="Удобный клиент Git и GitHub для клонирования, коммитов и синхронизации веток.",
        github_url="https://desktop.github.com/",
        winget_id="GitHub.GitHubDesktop",
        exe_names=["GitHubDesktop.exe"],
        typical_paths=[os.path.expandvars(r"%LOCALAPPDATA%\GitHubDesktop\GitHubDesktop.exe")],
        registry_keywords=["github desktop"],
    ),
]


def _run_winget_install(util: UtilityInfo, log_cb=None) -> tuple[bool, str]:
    """Запускает тихую установку пакета через WinGet (включая --source msstore при необходимости)."""
    if not shutil.which("winget"):
        return False, "WinGet не найден. Обновите «Установщик приложений» в Microsoft Store."

    cmd = [
        "winget",
        "install",
        "--id",
        util.winget_id,
        "--exact",
        "--silent",
        "--accept-package-agreements",
        "--accept-source-agreements",
        "--disable-interactivity",
    ]
    if util.winget_source:
        cmd.extend(["--source", util.winget_source])

    if log_cb:
        log_cb(f"WinGet: установка «{util.name}» ({util.winget_id})...")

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
        startupinfo=startupinfo,
        shell=False,
    )
    for line in proc.stdout:
        line_str = line.strip()
        if line_str and log_cb:
            log_cb(line_str)
    proc.wait()

    code = proc.returncode
    code_hex = f"{code & 0xFFFFFFFF:08X}"
    if code == 0 or code in (2316632107, -1978335189) or code_hex == "8A15002B":
        return True, f"«{util.name}» установлена и готова к работе!"
    if UtilitiesManager().is_installed(util):
        return True, f"«{util.name}» установлена!"
    return False, f"WinGet код {code} (0x{code_hex})"


class InstallWorker(QThread):
    """Background worker executing silent WinGet or Direct GitHub installation."""

    log_signal = Signal(str)
    finished_signal = Signal(bool, str, str)

    def __init__(self, util: UtilityInfo, parent=None):
        super().__init__(parent)
        self.util = util

    @staticmethod
    def _resolve_github_latest_asset_url(url: str) -> str:
        """Преобразует ссылку GitHub /releases/latest в прямую ссылку на Windows-ассет через GitHub API."""
        low = (url or "").lower()
        if "github.com/" not in low:
            return url
        try:
            import re as _re
            m = _re.search(r"github\.com/([^/]+/[^/]+)", url, flags=_re.IGNORECASE)
            if not m:
                return url
            repo = m.group(1).rstrip("/")
            api_url = f"https://api.github.com/repos/{repo}/releases/latest"
            req = urllib.request.Request(
                api_url,
                headers={"User-Agent": "NoiraLimai/5.0", "Accept": "application/vnd.github+json"},
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                rel = json.loads(resp.read().decode("utf-8", errors="ignore"))
            assets = rel.get("assets") or []
            best_url = ""
            best_score = -999
            for a in assets:
                name = str(a.get("name") or "").lower()
                dl = str(a.get("browser_download_url") or "")
                if not dl or any(bad in name for bad in ("linux", "macos", "darwin", "arm64", "aarch64", ".tar.", ".deb", ".rpm", ".dmg", ".appimage", ".sha256", ".sig")):
                    continue
                score = 0
                if "x64" in name or "win64" in name or "amd64" in name or "win" in name:
                    score += 10
                if name.endswith(".exe"):
                    score += 8
                elif name.endswith(".msi"):
                    score += 7
                elif name.endswith(".zip"):
                    score += 6
                elif name.endswith(".msixbundle"):
                    score += 5
                else:
                    continue
                if "setup" in name or "installer" in name:
                    score += 2
                if score > best_score:
                    best_score = score
                    best_url = dl
            return best_url or url
        except Exception:
            return url

    def _install_direct(self) -> bool:
        raw_url = self.util.direct_url or (self.util.github_url if "github.com/" in (self.util.github_url or "").lower() else "")
        if not raw_url:
            return False

        self.log_signal.emit(f"Загрузка пакета «{self.util.name}» напрямую...")
        try:
            dl_url = self._resolve_github_latest_asset_url(raw_url)
            req = urllib.request.Request(
                dl_url,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                final_url = (resp.geturl() or dl_url).lower().split("?")[0]
                data = resp.read()

            target_dir = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / self.util.id.capitalize()
            target_dir.mkdir(parents=True, exist_ok=True)

            if final_url.endswith(".zip") or data[:2] == b"PK":
                if final_url.endswith(".msixbundle"):
                    bundle_path = target_dir / f"{self.util.id}.msixbundle"
                    bundle_path.write_bytes(data)
                    subprocess.run(
                        ["powershell", "-NoProfile", "-Command", f"Add-AppxPackage -Path '{bundle_path}'"],
                        timeout=60,
                        shell=False,
                    )
                else:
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
            elif final_url.endswith(".msi"):
                msi_path = target_dir / f"{self.util.id}_setup.msi"
                msi_path.write_bytes(data)
                subprocess.run(["msiexec", "/i", str(msi_path), "/passive", "/norestart"], timeout=90, shell=False)
            elif final_url.endswith(".exe"):
                exe_name = (self.util.exe_names[0] if self.util.exe_names else f"{self.util.id}.exe")
                is_setup = any(tok in final_url for tok in ("setup", "install", "bootstrapper"))
                if is_setup:
                    installer_path = target_dir / f"{self.util.id}_setup.exe"
                    installer_path.write_bytes(data)
                    subprocess.run([str(installer_path), "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES"], timeout=60, shell=False)
                else:
                    # Портативный .exe (например Optimizer, NVCleanstall, TestMem5)
                    (target_dir / exe_name).write_bytes(data)
            else:
                return False

            self.finished_signal.emit(True, self.util.id, f"«{self.util.name}» успешно установлена!")
            return True
        except Exception as e:
            self.finished_signal.emit(False, self.util.id, f"Ошибка загрузки: {e}")
            return False

    def run(self):
        if not self.util.winget_id and self.util.direct_url:
            self._install_direct()
            return
        try:
            ok, msg = _run_winget_install(self.util, log_cb=self.log_signal.emit)
            if ok:
                self.finished_signal.emit(True, self.util.id, msg)
                return
            if self.util.direct_url and self._install_direct():
                return
            self.finished_signal.emit(False, self.util.id, msg)
        except Exception as e:
            if self.util.direct_url and self._install_direct():
                return
            self.finished_signal.emit(False, self.util.id, f"Ошибка при установке: {e}")


class EssentialBatchInstallWorker(QThread):
    """Последовательная фоновая установка выбранного пакета базовых программ Windows."""

    progress_signal = Signal(int, str)
    item_finished_signal = Signal(str, bool, str)
    all_finished_signal = Signal(int, int)  # (ok_count, fail_count)

    def __init__(self, apps: List[UtilityInfo], parent=None) -> None:
        super().__init__(parent)
        self.apps = list(apps)

    def run(self) -> None:
        total = max(1, len(self.apps))
        ok_cnt = 0
        fail_cnt = 0
        mgr = UtilitiesManager()
        for idx, app in enumerate(self.apps):
            pct = int(idx * 100 / total)
            self.progress_signal.emit(pct, f"[{idx + 1}/{total}] Установка {app.name}...")
            if mgr.is_installed(app):
                ok_cnt += 1
                self.item_finished_signal.emit(app.id, True, "Уже установлена")
                continue
            try:
                ok, msg = _run_winget_install(app, log_cb=lambda m, p=pct: self.progress_signal.emit(p, m))
            except Exception as exc:
                ok, msg = False, str(exc)
            if ok:
                ok_cnt += 1
            else:
                fail_cnt += 1
            self.item_finished_signal.emit(app.id, ok, msg)
        self.progress_signal.emit(100, f"Пакетная установка завершена: успешно {ok_cnt}, ошибок {fail_cnt}.")
        self.all_finished_signal.emit(ok_cnt, fail_cnt)


class UtilitiesManager:
    """Manages utility catalog state, discovery, and execution."""

    def __init__(self):
        self.catalog = UTILITIES_CATALOG
        self.essential_apps = ESSENTIAL_WINDOWS_APPS
        self._cache_paths: Dict[str, Optional[str]] = {}
        self._registry_names_cache: Optional[List[str]] = None

    def _get_registry_display_names(self) -> List[str]:
        if self._registry_names_cache is not None:
            return self._registry_names_cache
        names: List[str] = []
        if os.name == "nt":
            import winreg
            roots = [
                (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_LOCAL_MACHINE, r"Software\Wow6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            ]
            for hkey, subkey in roots:
                try:
                    with winreg.OpenKey(hkey, subkey) as key:
                        for i in range(winreg.QueryInfoKey(key)[0]):
                            try:
                                kname = winreg.EnumKey(key, i)
                                with winreg.OpenKey(key, kname) as ik:
                                    disp, _ = winreg.QueryValueEx(ik, "DisplayName")
                                    if disp:
                                        names.append(str(disp).lower())
                            except Exception:
                                pass
                except Exception:
                    pass
        self._registry_names_cache = names
        return names

    def _find_in_registry(self, util: UtilityInfo) -> Optional[str]:
        if os.name != "nt":
            return None
        import winreg
        roots = [
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Wow6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        ]
        keywords = [k.lower() for k in (util.registry_keywords or [util.name, util.id])]
        for hkey, subkey in roots:
            try:
                with winreg.OpenKey(hkey, subkey) as key:
                    for i in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            kname = winreg.EnumKey(key, i)
                            with winreg.OpenKey(key, kname) as item_key:
                                disp, _ = winreg.QueryValueEx(item_key, "DisplayName")
                                disp_lower = str(disp).lower()
                                if any(kw in disp_lower for kw in keywords):
                                    for val_name in ("InstallLocation", "UninstallString", "DisplayIcon"):
                                        try:
                                            raw_v, _ = winreg.QueryValueEx(item_key, val_name)
                                            if not raw_v:
                                                continue
                                            clean = str(raw_v).split(",")[0].strip().strip('"')
                                            p = Path(clean)
                                            p_dir = p if p.is_dir() else p.parent
                                            if p_dir.exists():
                                                for exe in util.exe_names:
                                                    cand = p_dir / exe
                                                    if cand.exists():
                                                        return str(cand)
                                        except Exception:
                                            pass
                                    # Для Store/драйверных пакетов без прямого exe (напр. NVIDIA App / GlideX)
                                    if util.registry_keywords:
                                        return f"registry://{disp}"
                        except Exception:
                            pass
            except Exception:
                pass
        return None

    def _find_in_winget_packages(self, util: UtilityInfo) -> Optional[str]:
        winget_pkg_dir = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages")
        if os.path.exists(winget_pkg_dir):
            for root, _dirs, files in os.walk(winget_pkg_dir):
                low_files = {f.lower(): f for f in files}
                for exe in util.exe_names:
                    if exe.lower() in low_files:
                        return os.path.join(root, low_files[exe.lower()])
        return None

    def find_executable(self, util: UtilityInfo) -> Optional[str]:
        configured_path = get_configured_utility_path(util.id)
        if configured_path and os.path.exists(configured_path):
            self._cache_paths[util.id] = configured_path
            return configured_path

        for path in util.typical_paths:
            if os.path.exists(path):
                self._cache_paths[util.id] = path
                return path

        reg_found = self._find_in_registry(util)
        if reg_found:
            self._cache_paths[util.id] = reg_found
            return reg_found

        winget_found = self._find_in_winget_packages(util)
        if winget_found and os.path.exists(winget_found):
            self._cache_paths[util.id] = winget_found
            return winget_found

        for exe in util.exe_names:
            found = shutil.which(exe)
            if found:
                self._cache_paths[util.id] = found
                return found

        if util.registry_keywords:
            reg_names = self._get_registry_display_names()
            for kw in util.registry_keywords:
                if any(kw.lower() in rn for rn in reg_names):
                    self._cache_paths[util.id] = f"registry://{kw}"
                    return self._cache_paths[util.id]

        self._cache_paths[util.id] = None
        return None

    def is_installed(self, util: UtilityInfo) -> bool:
        return self.find_executable(util) is not None

    def launch(self, util: UtilityInfo) -> bool:
        exe_path = self.find_executable(util)
        if not exe_path or exe_path.startswith("registry://") or not os.path.exists(exe_path):
            return False

        try:
            cwd = os.path.dirname(exe_path)
            if exe_path.lower().endswith((".bat", ".cmd")):
                if os.name == "nt":
                    os.startfile(exe_path)
                else:
                    subprocess.Popen(["bash", exe_path], cwd=cwd)
                return True

            if os.path.isdir(exe_path):
                os.startfile(exe_path)
                return True

            if os.name == "nt":
                DETACHED_PROCESS = 0x00000008
                CREATE_NEW_PROCESS_GROUP = 0x00000200
                subprocess.Popen(
                    [exe_path],
                    cwd=cwd,
                    creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
                    close_fds=True,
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
