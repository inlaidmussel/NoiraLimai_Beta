"""Noira SDK — BasePlugin contract & isolated PluginManager with hot reload."""

from __future__ import annotations

import importlib.util
import json
import logging
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import QObject, Signal

logger = logging.getLogger("NoiraPluginManager")


def _default_plugins_dir() -> Path:
    return Path(__file__).resolve().parent.parent.parent / "plugins"


def _default_state_file() -> Path:
    return Path(__file__).resolve().parent.parent.parent / "data" / "plugins_state.json"


class BasePlugin:
    """Base contract for every NoiraLimai SDK plugin."""

    def __init__(self, manifest: Optional[Dict[str, Any]] = None) -> None:
        self.manifest: Dict[str, Any] = dict(manifest or {})
        self.app_context: Dict[str, Any] = {}
        self.event_bus: Any = None
        self.plugin_dir: Optional[Path] = None
        self._running: bool = False

    @property
    def plugin_id(self) -> str:
        return str(self.manifest.get("id", self.__class__.__name__))

    @property
    def is_running(self) -> bool:
        return self._running

    def on_load(self, app_context: Dict[str, Any]) -> None:
        """Called once when plugin is loaded into memory."""
        self.app_context = dict(app_context or {})
        self.event_bus = self.app_context.get("event_bus")

    def on_start(self) -> None:
        """Called when plugin is enabled and started."""
        self._running = True

    def on_stop(self) -> None:
        """Called when plugin is disabled, reloaded, or app shuts down."""
        self._running = False

    def on_event(self, event_name: str, payload: Dict[str, Any]) -> None:
        """Called for EventBus messages when plugin is active."""
        return None


@dataclass
class PluginRecord:
    id: str
    name: str
    version: str
    description: str
    category: str
    plugin_dir: Path
    manifest: Dict[str, Any] = field(default_factory=dict)
    instance: Optional[BasePlugin] = None
    enabled: bool = True
    status: str = "disabled"  # "active" | "disabled" | "error"
    error_message: str = ""
    last_loaded_ts: float = 0.0


class PluginManager(QObject):
    """Discovers, isolates, hot-reloads, and routes EventBus events to plugins."""

    plugins_changed = Signal()

    def __init__(
        self,
        event_bus: Any,
        plugins_dir: Optional[Path] = None,
        state_file: Optional[Path] = None,
        app_context: Optional[Dict[str, Any]] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.event_bus = event_bus
        self.plugins_dir = Path(plugins_dir) if plugins_dir is not None else _default_plugins_dir()
        self.state_file = Path(state_file) if state_file is not None else _default_state_file()
        self.app_context: Dict[str, Any] = dict(app_context or {})
        self.app_context.setdefault("event_bus", self.event_bus)
        self.app_context.setdefault("plugin_manager", self)

        self._lock = threading.RLock()
        self._records: Dict[str, PluginRecord] = {}
        self._enabled_overrides: Dict[str, bool] = {}
        self._unsub_bus: Optional[Callable[[], None]] = None
        self._load_state()
        if self.event_bus is not None and hasattr(self.event_bus, "subscribe"):
            self._unsub_bus = self.event_bus.subscribe("*", self._dispatch_event_to_plugins)

    def _load_state(self) -> None:
        try:
            if self.state_file.exists():
                raw = json.loads(self.state_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._enabled_overrides = {
                        str(k): bool(v) for k, v in raw.items()
                    }
        except Exception as exc:
            logger.debug("Failed to read plugins_state.json: %s", exc)

    def _save_state(self) -> None:
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(
                json.dumps(self._enabled_overrides, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            logger.debug("Failed to save plugins_state.json: %s", exc)

    def discover_and_load_all(self) -> List[PluginRecord]:
        """Discover all plugins in plugins_dir and load/start enabled ones."""
        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        found_dirs = sorted(
            [p for p in self.plugins_dir.iterdir() if p.is_dir() and (p / "manifest.json").exists()],
            key=lambda p: p.name.lower(),
        )
        records: List[PluginRecord] = []
        for pdir in found_dirs:
            rec = self._load_single_plugin(pdir)
            if rec is not None:
                records.append(rec)
        self.plugins_changed.emit()
        return records

    def reload_all(self) -> List[PluginRecord]:
        """Hot-reload all plugins safely: stop old instances, clear, rediscover."""
        self.stop_all()
        with self._lock:
            self._records.clear()
        self._load_state()
        return self.discover_and_load_all()

    def stop_all(self) -> None:
        with self._lock:
            recs = list(self._records.values())
        for rec in recs:
            self._stop_record(rec)

    def shutdown(self) -> None:
        self.stop_all()
        if self._unsub_bus is not None:
            try:
                self._unsub_bus()
            except Exception:
                pass
            self._unsub_bus = None

    def get_plugins(self) -> List[PluginRecord]:
        with self._lock:
            return list(self._records.values())

    def get_plugin(self, plugin_id: str) -> Optional[PluginRecord]:
        with self._lock:
            return self._records.get(plugin_id)

    def get_plugin_instance(self, plugin_id: str) -> Optional[BasePlugin]:
        rec = self.get_plugin(plugin_id)
        if rec is None:
            return None
        return rec.instance

    def set_plugin_enabled(self, plugin_id: str, enabled: bool) -> bool:
        """Enable or disable a plugin at runtime with full error isolation."""
        with self._lock:
            rec = self._records.get(plugin_id)
            if rec is None:
                return False
            self._enabled_overrides[plugin_id] = bool(enabled)
            rec.enabled = bool(enabled)
        self._save_state()

        if enabled:
            self._start_record(rec)
        else:
            self._stop_record(rec)

        if self.event_bus is not None:
            self.event_bus.publish(
                "plugin.state_changed",
                {"plugin_id": plugin_id, "enabled": bool(enabled), "status": rec.status},
            )
        self.plugins_changed.emit()
        return rec.status != "error"

    def _load_single_plugin(self, plugin_dir: Path) -> Optional[PluginRecord]:
        manifest_path = plugin_dir / "manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            pid = plugin_dir.name
            rec = PluginRecord(
                id=pid,
                name=pid,
                version="0.0.0",
                description="Некорректный manifest.json",
                category="Ошибка",
                plugin_dir=plugin_dir,
                enabled=False,
                status="error",
                error_message=str(exc),
                last_loaded_ts=time.time(),
            )
            with self._lock:
                self._records[pid] = rec
            return rec

        pid = str(manifest.get("id") or plugin_dir.name).strip()
        enabled_default = bool(manifest.get("enabled_by_default", True))
        enabled = self._enabled_overrides.get(pid, enabled_default)

        rec = PluginRecord(
            id=pid,
            name=str(manifest.get("name") or pid),
            version=str(manifest.get("version") or "1.0.0"),
            description=str(manifest.get("description") or ""),
            category=str(manifest.get("category") or "Общие"),
            plugin_dir=plugin_dir,
            manifest=manifest,
            enabled=enabled,
            status="disabled",
            error_message="",
            last_loaded_ts=time.time(),
        )

        entry_rel = str(manifest.get("entry") or "plugin.py").strip()
        entry_path = plugin_dir / entry_rel
        if not entry_path.exists():
            rec.status = "error"
            rec.error_message = f"Файл точки входа не найден: {entry_rel}"
            with self._lock:
                self._records[pid] = rec
            return rec

        try:
            mod_name = f"noira_plugin_{pid}_{int(time.time() * 1000)}"
            spec = importlib.util.spec_from_file_location(mod_name, str(entry_path))
            if spec is None or spec.loader is None:
                raise RuntimeError(f"Не удалось создать spec для {entry_path}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = module
            spec.loader.exec_module(module)

            factory = getattr(module, "create_plugin", None)
            if callable(factory):
                instance = factory(manifest)
            else:
                cls_name = str(manifest.get("class") or "Plugin")
                cls = getattr(module, cls_name, None)
                if cls is None:
                    for obj in module.__dict__.values():
                        if (
                            isinstance(obj, type)
                            and issubclass(obj, BasePlugin)
                            and obj is not BasePlugin
                        ):
                            cls = obj
                            break
                if cls is None:
                    raise RuntimeError("Не найден класс плагина (наследник BasePlugin) или create_plugin()")
                instance = cls(manifest)

            if not isinstance(instance, BasePlugin):
                raise TypeError("Плагин должен наследоваться от BasePlugin")

            instance.plugin_dir = plugin_dir
            instance.on_load(self.app_context)
            rec.instance = instance
        except Exception as exc:
            logger.warning("Plugin '%s' failed to load: %s", pid, exc)
            rec.status = "error"
            rec.error_message = str(exc)
            with self._lock:
                self._records[pid] = rec
            return rec

        with self._lock:
            self._records[pid] = rec

        if rec.enabled:
            self._start_record(rec)
        return rec

    def _start_record(self, rec: PluginRecord) -> None:
        if rec.instance is None:
            rec.status = "error"
            if not rec.error_message:
                rec.error_message = "Плагин не загружен"
            return
        try:
            rec.instance.on_start()
            rec.status = "active"
            rec.error_message = ""
        except Exception as exc:
            logger.warning("Plugin '%s' failed to start: %s", rec.id, exc)
            rec.status = "error"
            rec.error_message = str(exc)

    def _stop_record(self, rec: PluginRecord) -> None:
        if rec.instance is None:
            rec.status = "disabled"
            return
        try:
            if getattr(rec.instance, "is_running", False):
                rec.instance.on_stop()
        except Exception as exc:
            logger.warning("Plugin '%s' failed to stop cleanly: %s", rec.id, exc)
        if rec.status != "error" or not rec.enabled:
            rec.status = "disabled"

    def _dispatch_event_to_plugins(self, event_name: str, payload: Dict[str, Any]) -> None:
        if event_name == "plugin.state_changed":
            return
        with self._lock:
            active_recs = [r for r in self._records.values() if r.enabled and r.status == "active" and r.instance is not None]
        for rec in active_recs:
            try:
                rec.instance.on_event(event_name, payload)
            except Exception as exc:
                logger.warning("Plugin '%s' raised in on_event('%s'): %s", rec.id, event_name, exc)
                rec.status = "error"
                rec.error_message = str(exc)
                self.plugins_changed.emit()
