"""Windows 10 Startup Manager plugin — safe reversible enable/disable."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None

try:
    from core.plugin_manager import BasePlugin
except ImportError:
    from Assistant.core.plugin_manager import BasePlugin

logger = logging.getLogger("StartupManagerPlugin")

RUN_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"


class StartupManagerPlugin(BasePlugin):
    """Scans Registry Run, Startup Folder & Task Scheduler logon tasks."""

    def __init__(self, manifest: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(manifest)
        root = Path(__file__).resolve().parent.parent.parent
        self.backup_file = root / "data" / "startup_backup.json"
        self.disabled_folder = root / "data" / "startup_disabled"
        self._lock = threading.Lock()
        self._entries: List[Dict[str, Any]] = []
        self._backup: Dict[str, Dict[str, Any]] = {}
        self._load_backup()

    def _load_backup(self) -> None:
        try:
            if self.backup_file.exists():
                raw = json.loads(self.backup_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._backup = raw
        except Exception:
            self._backup = {}

    def _save_backup(self) -> None:
        try:
            self.backup_file.parent.mkdir(parents=True, exist_ok=True)
            self.backup_file.write_text(
                json.dumps(self._backup, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            logger.debug("Failed to save startup backup: %s", exc)

    def get_entries(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(e) for e in self._entries]

    def scan_entries(self, include_tasks: bool = True) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        self._load_backup()
        if os.name == "nt":
            items.extend(self._scan_registry())
            items.extend(self._scan_startup_folder())
            if include_tasks:
                items.extend(self._scan_task_scheduler())
        # Include backed-up disabled registry entries not currently present in Run
        existing_ids = {it["id"] for it in items}
        for bid, meta in self._backup.items():
            if bid not in existing_ids and meta.get("source_code") in ("hkcu", "hklm", "folder"):
                items.append(
                    {
                        "id": bid,
                        "name": str(meta.get("name") or bid),
                        "path": str(meta.get("path") or ""),
                        "source": str(meta.get("source") or "Реестр"),
                        "source_code": str(meta.get("source_code")),
                        "enabled": False,
                    }
                )
        items.sort(key=lambda x: (not x["enabled"], x["source"], x["name"].lower()))
        with self._lock:
            self._entries = items
        return items

    def _read_approved_map(self, root_key: Any) -> Dict[str, bool]:
        result: Dict[str, bool] = {}
        if winreg is None:
            return result
        try:
            with winreg.OpenKey(root_key, APPROVED_SUBKEY, 0, winreg.KEY_READ) as key:
                idx = 0
                while True:
                    try:
                        name, val, _t = winreg.EnumValue(key, idx)
                        idx += 1
                        if isinstance(val, (bytes, bytearray)) and len(val) >= 1:
                            # 0x02 / 0x06 => enabled; 0x03 => disabled
                            result[name] = (val[0] in (0x02, 0x06, 0x00))
                    except OSError:
                        break
        except Exception:
            pass
        return result

    def _scan_registry(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        if winreg is None:
            return out
        targets = (
            ("hkcu", winreg.HKEY_CURRENT_USER, "Реестр (HKCU)"),
            ("hklm", winreg.HKEY_LOCAL_MACHINE, "Реестр (HKLM)"),
        )
        for code, root_key, label in targets:
            approved = self._read_approved_map(root_key)
            try:
                with winreg.OpenKey(root_key, RUN_SUBKEY, 0, winreg.KEY_READ) as key:
                    idx = 0
                    while True:
                        try:
                            name, value, _vtype = winreg.EnumValue(key, idx)
                            idx += 1
                            entry_id = f"{code}:{name}"
                            enabled = approved.get(name, True)
                            out.append(
                                {
                                    "id": entry_id,
                                    "name": str(name),
                                    "path": str(value),
                                    "source": label,
                                    "source_code": code,
                                    "enabled": bool(enabled),
                                }
                            )
                        except OSError:
                            break
            except Exception:
                pass
        return out

    def _scan_startup_folder(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        appdata = os.environ.get("APPDATA", "")
        if not appdata:
            return out
        startup_dir = Path(appdata) / r"Microsoft\Windows\Start Menu\Programs\Startup"
        if not startup_dir.exists():
            return out
        for f in startup_dir.iterdir():
            if f.is_file() and f.name.lower() != "desktop.ini":
                out.append(
                    {
                        "id": f"folder:{f.name}",
                        "name": f.stem,
                        "path": str(f),
                        "source": "Папка Startup",
                        "source_code": "folder",
                        "enabled": True,
                    }
                )
        return out

    def _scan_task_scheduler(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        ps = (
            "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
            "Get-ScheduledTask -ErrorAction SilentlyContinue | "
            "Where-Object { $_.TaskPath -notlike '\\Microsoft\\*' -and ($_.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' }) } | "
            "Select-Object -First 25 TaskName, TaskPath, @{N='Enabled';E={$_.Settings.Enabled}}, @{N='Action';E={($_.Actions | Select-Object -First 1).Execute}} | "
            "ConvertTo-Json -Compress"
        )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
                timeout=8,
                creationflags=creationflags,
            )
            raw = (proc.stdout or "").strip()
            if not raw:
                return out
            data = json.loads(raw)
            if isinstance(data, dict):
                data = [data]
            for row in data:
                tname = str(row.get("TaskName") or "").strip()
                tpath = str(row.get("TaskPath") or "\\")
                if not tname:
                    continue
                out.append(
                    {
                        "id": f"task:{tpath}{tname}",
                        "name": tname,
                        "path": str(row.get("Action") or f"{tpath}{tname}"),
                        "source": "Планировщик",
                        "source_code": "task",
                        "task_path": tpath,
                        "enabled": bool(row.get("Enabled", True)),
                    }
                )
        except Exception:
            pass
        return out

    def set_entry_enabled(self, entry_id: str, enabled: bool) -> tuple[bool, str]:
        """Safely disable (backup/move) or re-enable a startup entry."""
        with self._lock:
            target = next((e for e in self._entries if e["id"] == entry_id), None)
        if target is None:
            return False, "Запись автозагрузки не найдена"

        src = target.get("source_code", "")
        name = target.get("name", "")

        if src in ("hkcu", "hklm"):
            return self._toggle_registry_entry(entry_id, src, name, target.get("path", ""), enabled)
        if src == "folder":
            return self._toggle_folder_entry(entry_id, name, target.get("path", ""), enabled)
        if src == "task":
            return self._toggle_task_entry(entry_id, target.get("task_path", "\\"), name, enabled)
        return False, "Неизвестный тип записи"

    def _toggle_registry_entry(
        self, entry_id: str, src: str, name: str, value: str, enabled: bool
    ) -> tuple[bool, str]:
        if winreg is None:
            return False, "winreg недоступен"
        root_key = winreg.HKEY_CURRENT_USER if src == "hkcu" else winreg.HKEY_LOCAL_MACHINE
        try:
            with winreg.OpenKey(root_key, RUN_SUBKEY, 0, winreg.KEY_ALL_ACCESS) as key:
                if not enabled:
                    try:
                        cur_val, _ = winreg.QueryValueEx(key, name)
                    except OSError:
                        cur_val = value
                    self._backup[entry_id] = {
                        "name": name,
                        "path": str(cur_val),
                        "source": "Реестр (HKCU)" if src == "hkcu" else "Реестр (HKLM)",
                        "source_code": src,
                    }
                    self._save_backup()
                    try:
                        winreg.DeleteValue(key, name)
                    except OSError:
                        pass
                else:
                    restore_val = str(self._backup.get(entry_id, {}).get("path") or value)
                    winreg.SetValueEx(key, name, 0, winreg.REG_SZ, restore_val)
                    self._backup.pop(entry_id, None)
                    self._save_backup()
            with self._lock:
                for e in self._entries:
                    if e["id"] == entry_id:
                        e["enabled"] = bool(enabled)
            return True, f"«{name}» {'включено' if enabled else 'отключено (бэкап сохранён)'}"
        except PermissionError:
            return False, "Недостаточно прав (для HKLM нужен запуск от администратора)"
        except Exception as exc:
            return False, f"Ошибка реестра: {exc}"

    def _toggle_folder_entry(
        self, entry_id: str, name: str, file_path: str, enabled: bool
    ) -> tuple[bool, str]:
        try:
            appdata = os.environ.get("APPDATA", "")
            startup_dir = Path(appdata) / r"Microsoft\Windows\Start Menu\Programs\Startup"
            self.disabled_folder.mkdir(parents=True, exist_ok=True)
            src_p = Path(file_path)
            if not enabled:
                if not src_p.exists():
                    return False, "Файл не найден"
                dest_p = self.disabled_folder / src_p.name
                shutil.move(str(src_p), str(dest_p))
                self._backup[entry_id] = {
                    "name": name,
                    "path": str(dest_p),
                    "orig_name": src_p.name,
                    "source": "Папка Startup",
                    "source_code": "folder",
                }
                self._save_backup()
            else:
                meta = self._backup.get(entry_id, {})
                bak_p = Path(meta.get("path") or file_path)
                if not bak_p.exists():
                    return False, "Резервная копия ярлыка не найдена"
                dest_p = startup_dir / str(meta.get("orig_name") or bak_p.name)
                shutil.move(str(bak_p), str(dest_p))
                self._backup.pop(entry_id, None)
                self._save_backup()
            with self._lock:
                for e in self._entries:
                    if e["id"] == entry_id:
                        e["enabled"] = bool(enabled)
                        e["path"] = str(dest_p)
            return True, f"«{name}» {'возвращено в Startup' if enabled else 'убрано в резервную папку'}"
        except Exception as exc:
            return False, f"Ошибка переноса: {exc}"

    def _toggle_task_entry(
        self, entry_id: str, task_path: str, task_name: str, enabled: bool
    ) -> tuple[bool, str]:
        cmd_verb = "Enable-ScheduledTask" if enabled else "Disable-ScheduledTask"
        safe_name = task_name.replace("'", "''")
        safe_path = task_path.replace("'", "''")
        ps = f"{cmd_verb} -TaskPath '{safe_path}' -TaskName '{safe_name}' -ErrorAction Stop | Out-Null"
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=8,
                creationflags=creationflags,
            )
            if proc.returncode != 0:
                return False, "Нужны права администратора для изменения этой задачи"
            with self._lock:
                for e in self._entries:
                    if e["id"] == entry_id:
                        e["enabled"] = bool(enabled)
            return True, f"Задача «{task_name}» {'включена' if enabled else 'отключена'}"
        except Exception as exc:
            return False, f"Ошибка планировщика: {exc}"


def create_plugin(manifest: Dict[str, Any]) -> StartupManagerPlugin:
    return StartupManagerPlugin(manifest)
