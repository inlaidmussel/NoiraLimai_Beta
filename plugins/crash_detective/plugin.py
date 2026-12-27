"""Crash Detective & App Crash Profiler plugin for Noira SDK."""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

try:
    from core.plugin_manager import BasePlugin
except ImportError:
    from Assistant.core.plugin_manager import BasePlugin

EXCEPTION_HINTS: Dict[str, str] = {
    "0xc0000005": "Access Violation — обращение к недоступной памяти (часто сбой драйвера, оверлея, мода или нестабильный разгон ОЗУ/XMP).",
    "0xc00000fd": "Stack Overflow — переполнение стека (бесконечная рекурсия или конфликт плагина/инжектора).",
    "0xc0000409": "Stack Buffer Overrun — критическая защита стека (повреждение памяти, битые библиотеки VC++ или античит).",
    "0xe06d7363": "C++ Exception — необработанное исключение внутри приложения или отсутствующий рантайм Visual C++.",
    "0x887a0006": "DXGI Device Hung — зависание или сброс видеодрайвера (перегрев GPU, разгон или конфликт оверлеев).",
    "0x80000003": "Breakpoint — аварийная остановка программы разработчиком/защитой (повреждённые файлы или конфликт DLL).",
    "0xc000007b": "Invalid Image Format — несовместимость 32/64-битных библиотек DLL или повреждённый Visual C++ / DirectX.",
}

MODULE_HINTS: tuple[tuple[str, str], ...] = (
    ("discordhook", "Оверлей Discord"),
    ("gameoverlayrenderer", "Оверлей Steam"),
    ("nvoglv", "Видеодрайвер NVIDIA (OpenGL)"),
    ("nvwgf2um", "Видеодрайвер NVIDIA (DirectX)"),
    ("nvlddmkm", "Ядро видеодрайвера NVIDIA"),
    ("amdkmdag", "Видеодрайвер AMD"),
    ("aticfx", "Видеодрайвер AMD (DirectX)"),
    ("d3d11", "DirectX 11"),
    ("d3d12", "DirectX 12"),
    ("dxgi", "Графическая подсистема DXGI"),
    ("ucrtbase", "Системная библиотека Windows (UCRT)"),
    ("vcruntime", "Пакет Microsoft Visual C++ Runtime"),
    ("msvcp", "Пакет Microsoft Visual C++ Runtime"),
    ("ntdll", "Системное ядро Windows (ntdll.dll)"),
    ("kernelbase", "Базовая библиотека Windows (KERNELBASE.dll)"),
    ("mono", "Среда выполнения Unity (Mono)"),
    ("unityplayer", "Движок Unity"),
)


def explain_crash(process_name: str, module_name: str, exc_code: str, event_id: int) -> str:
    """Build a concise 2-3 line human-readable Russian diagnosis and advice."""
    proc = process_name or "Неизвестный процесс"
    mod = module_name or "не указан"
    code = (exc_code or "").lower().strip()

    if event_id == 41:
        return (
            "Зафиксировано внезапное выключение ПК (Kernel-Power 41) без штатного завершения Windows.\n"
            "Совет: проверьте снимок last_unexpected_shutdown.json (температуры CPU/GPU, нагрузку БП и стабильность XMP/разгона)."
        )

    mod_low = mod.lower()
    mod_reason = ""
    for needle, label in MODULE_HINTS:
        if needle in mod_low:
            mod_reason = label
            break

    exc_reason = EXCEPTION_HINTS.get(code, "")
    lines = [f"Сбой процесса {proc} (модуль: {mod}, код: {code or '—'})."]
    if mod_reason and exc_reason:
        lines.append(f"Вероятная причина: {mod_reason}. {exc_reason}")
    elif mod_reason:
        lines.append(f"Вероятно затронут компонент: {mod_reason}.")
    elif exc_reason:
        lines.append(exc_reason)
    else:
        lines.append("Нестандартный вылет программы — проверьте целостность файлов и обновления драйверов.")

    if "оверлей" in mod_reason.lower():
        lines.append("Совет: временно отключите игровой оверлей (Discord/Steam/GeForce Experience) и повторите запуск.")
    elif "видеодрайвер" in mod_reason.lower() or "directx" in mod_reason.lower() or "dxgi" in mod_reason.lower():
        lines.append("Совет: обновите/переустановите драйвер GPU (чистая установка) и уберите разгон видеокарты.")
    elif "visual c++" in mod_reason.lower():
        lines.append("Совет: переустановите пакет Microsoft Visual C++ 2015–2022 (x64 и x86).")
    else:
        lines.append("Совет: проверьте целостность файлов приложения и обновите системные драйверы.")

    return "\n".join(lines[:3])


def _parse_app_error_message(message: str, event_xml: str = "") -> Dict[str, str]:
    proc = ""
    mod = ""
    code = ""

    # 1. Locale-independent EventData XML parsing (Windows Event ID 1000 / 1002)
    xml_text = str(event_xml or "").strip()
    if xml_text:
        try:
            import xml.etree.ElementTree as ET
            root = ET.fromstring(xml_text)
            named: Dict[str, str] = {}
            unnamed: List[str] = []
            for el in root.iter():
                tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
                if tag == "Data":
                    val = (el.text or "").strip()
                    nm = (el.attrib.get("Name") or "").strip()
                    if nm:
                        named[nm] = val
                    unnamed.append(val)
            # Named keys (when present on newer Windows builds)
            proc = named.get("AppName") or named.get("ApplicationName") or ""
            mod = named.get("ModuleName") or ""
            code = named.get("ExceptionCode") or ""
            # Positional fallback for classic Application Error Event ID 1000
            if len(unnamed) >= 1 and not proc:
                cand = unnamed[0]
                if cand and cand.lower() not in ("null", "-"):
                    proc = cand
            if len(unnamed) >= 4 and not mod:
                cand = unnamed[3]
                if cand and cand.lower() not in ("unknown", "null", "-"):
                    mod = cand
            if len(unnamed) >= 7 and not code:
                cand = unnamed[6]
                if re.fullmatch(r"(?:0x)?[0-9a-fA-F]{8}", cand):
                    code = cand
            if not proc and len(unnamed) >= 11 and unnamed[10]:
                proc = os.path.basename(unnamed[10])
        except Exception:
            pass

    # 2. Fallback regex parsing for Russian & English Message text
    text = str(message or "")
    if not proc:
        m_proc = re.search(
            r"(?:Имя сбойного приложения|Faulting application name):\s*([^\r\n,]+)",
            text,
            re.IGNORECASE,
        )
        if m_proc:
            proc = m_proc.group(1).strip()

    if not mod:
        m_mod = re.search(
            r"(?:Имя сбойного модуля|Faulting module name):\s*([^\r\n,]+)",
            text,
            re.IGNORECASE,
        )
        if m_mod:
            mod = m_mod.group(1).strip()

    if not code:
        m_code = re.search(
            r"(?:Код исключения|Exception code):\s*((?:0x)?[0-9a-fA-F]{6,8})",
            text,
            re.IGNORECASE,
        )
        if m_code:
            code = m_code.group(1).strip()

    if code:
        c_low = code.lower()
        code = c_low if c_low.startswith("0x") else f"0x{c_low}"

    return {"process": proc, "module": mod, "code": code}


class CrashDetectivePlugin(BasePlugin):
    """Scans Windows Event Viewer (System 41 / WHEA / BugCheck & Application 1000-1002)."""

    def __init__(self, manifest: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(manifest)
        self._lock = threading.Lock()
        self._scanning: bool = False
        self._last_report: List[Dict[str, Any]] = []
        self._last_scan_ts: float = 0.0
        self._last_blackbox_crash: Optional[Dict[str, Any]] = None

    def _blackbox_crash_path(self) -> Path:
        root = Path(__file__).resolve().parent.parent.parent
        return root / "logs" / "pc_blackbox" / "last_unexpected_shutdown.json"

    def on_start(self) -> None:
        super().on_start()
        self._load_blackbox_snapshot()

    def _load_blackbox_snapshot(self) -> None:
        p = self._blackbox_crash_path()
        if not p.exists():
            return
        try:
            data = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(data, dict):
                with self._lock:
                    self._last_blackbox_crash = data
        except Exception:
            pass

    def get_last_report(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._last_report)

    def get_last_blackbox_crash(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return dict(self._last_blackbox_crash) if self._last_blackbox_crash else None

    def is_scanning(self) -> bool:
        with self._lock:
            return self._scanning

    def scan_now(self, on_done: Optional[Callable[[List[Dict[str, Any]]], None]] = None) -> None:
        """Run non-blocking Event Viewer + Blackbox scan in a background thread."""
        with self._lock:
            if self._scanning:
                return
            self._scanning = True

        def _worker() -> None:
            results: List[Dict[str, Any]] = []
            try:
                self._load_blackbox_snapshot()
                if os.name == "nt":
                    results = self._query_windows_events()
                # Add blackbox snapshot hint if present
                bb = self.get_last_blackbox_crash()
                if bb:
                    ts_str = str(bb.get("timestamp") or bb.get("time") or "неизвестно")
                    cpu_t = bb.get("cpu", {}).get("temp_c") if isinstance(bb.get("cpu"), dict) else None
                    gpu_t = bb.get("gpu", {}).get("temp_c") if isinstance(bb.get("gpu"), dict) else None
                    extra = f" (CPU {cpu_t}°C, GPU {gpu_t}°C)" if (cpu_t or gpu_t) else ""
                    results.insert(
                        0,
                        {
                            "time": ts_str,
                            "log": "PCBlackbox",
                            "event_id": 41,
                            "process": "Внезапное выключение ПК",
                            "module": "last_unexpected_shutdown.json",
                            "code": "BLACKBOX",
                            "verdict": (
                                f"Сохранён предсмертный снимок ПК ({ts_str}){extra}.\n"
                                "Совет: сопоставьте это время с записью Kernel-Power 41 ниже."
                            ),
                        },
                    )
            finally:
                with self._lock:
                    self._last_report = results
                    self._last_scan_ts = time.time()
                    self._scanning = False
            if self.event_bus is not None and results:
                self.event_bus.publish(
                    "crash_detective.report_ready",
                    {"count": len(results), "top_process": results[0].get("process", "")},
                )
            if callable(on_done):
                try:
                    on_done(results)
                except Exception:
                    pass

        threading.Thread(target=_worker, daemon=True, name="CrashDetectiveScan").start()

    def _query_windows_events(self) -> List[Dict[str, Any]]:
        ps_script = (
            "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
            "$out=@(); "
            "$sys = Get-WinEvent -FilterHashtable @{LogName='System'; Id=41,1001,18,19} -MaxEvents 6 -ErrorAction SilentlyContinue; "
            "foreach($e in $sys){ $out += [PSCustomObject]@{ Time=$e.TimeCreated.ToString('dd.MM.yyyy HH:mm'); Log='System'; Id=[int]$e.Id; Provider=[string]$e.ProviderName; Msg=([string]$e.Message).Substring(0, [Math]::Min(600, ([string]$e.Message).Length)) } }; "
            "$app = Get-WinEvent -FilterHashtable @{LogName='Application'; Id=1000,1001,1002} -MaxEvents 12 -ErrorAction SilentlyContinue; "
            "foreach($e in $app){ $out += [PSCustomObject]@{ Time=$e.TimeCreated.ToString('dd.MM.yyyy HH:mm'); Log='Application'; Id=[int]$e.Id; Provider=[string]$e.ProviderName; Msg=([string]$e.Message).Substring(0, [Math]::Min(800, ([string]$e.Message).Length)); Xml=[string]$e.ToXml() } }; "
            "$out | ConvertTo-Json -Depth 3 -Compress"
        )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
                timeout=12,
                creationflags=creationflags,
            )
            raw = (proc.stdout or "").strip()
            if not raw:
                return []
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                parsed = [parsed]
            items: List[Dict[str, Any]] = []
            for ev in parsed:
                eid = int(ev.get("Id") or 0)
                log_name = str(ev.get("Log") or "")
                provider = str(ev.get("Provider") or "")
                msg = str(ev.get("Msg") or "")
                xml_data = str(ev.get("Xml") or "")
                # Filter System events strictly to power/bugcheck/WHEA
                if log_name == "System" and not any(
                    k in provider.lower() for k in ("kernel-power", "bugcheck", "whea", "wer")
                ):
                    continue
                meta = _parse_app_error_message(msg, xml_data)
                proc_name = meta["process"] or (provider if log_name == "System" else "Приложение")
                mod_name = meta["module"]
                exc_code = meta["code"]
                items.append(
                    {
                        "time": str(ev.get("Time") or ""),
                        "log": log_name,
                        "event_id": eid,
                        "process": proc_name,
                        "module": mod_name,
                        "code": exc_code,
                        "verdict": explain_crash(proc_name, mod_name, exc_code, eid),
                    }
                )
            return items
        except Exception:
            return []


def create_plugin(manifest: Dict[str, Any]) -> CrashDetectivePlugin:
    return CrashDetectivePlugin(manifest)
