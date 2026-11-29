"""
custom_commands.py - Конструктор пользовательских голосовых и текстовых команд NoiraLimai.
Хранит правила в custom_commands.json и позволяет без правки кода привязать любую фразу
к сценарию, запуску/закрытию программы, URL, горячей клавише, клипу, профилю или ответу.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("CustomCommands")

BASE_DIR = Path(__file__).resolve().parent
CUSTOM_COMMANDS_FILE = BASE_DIR / "custom_commands.json"

ACTION_TYPES = (
    ("scenario", "Запустить сценарий"),
    ("open_app", "Открыть программу"),
    ("close_app", "Закрыть программу"),
    ("open_url", "Открыть сайт / ссылку"),
    ("hotkey", "Нажать горячие клавиши"),
    ("discord_play", "Включить трек в Discord"),
    ("save_clip", "Сохранить клип экрана"),
    ("profile", "Включить профиль режима"),
    ("text_reply", "Ответить текстом / голосом"),
)


def normalize_trigger_text(text: str) -> str:
    """Нормализует фразу: нижний регистр, удаление лишней пунктуации и пробелов."""
    cleaned = re.sub(r"[^\w\sа-яА-ЯёЁ+-]+", " ", (text or "").strip().lower())
    cleaned = re.sub(r"^(ноира|нойра|noira)\s+", "", cleaned).strip()
    return " ".join(cleaned.split())


@dataclass
class CustomCommand:
    id: str
    name: str
    triggers: List[str] = field(default_factory=list)
    action_type: str = "scenario"
    target: str = ""
    value: str = ""
    match_mode: str = "contains"  # contains | exact | starts_with
    enabled: bool = True
    created_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CustomCommand":
        raw_triggers = data.get("triggers", [])
        if isinstance(raw_triggers, str):
            raw_triggers = [t.strip() for t in re.split(r"[,;\n]+", raw_triggers) if t.strip()]
        mode = str(data.get("match_mode", "contains") or "contains").strip().lower()
        if mode not in {"contains", "exact", "starts_with"}:
            mode = "contains"
        return cls(
            id=str(data.get("id") or f"cmd_{uuid.uuid4().hex[:8]}"),
            name=str(data.get("name", "Команда") or "Команда").strip(),
            triggers=[str(t).strip() for t in raw_triggers if str(t).strip()],
            action_type=str(data.get("action_type", "scenario") or "scenario").strip().lower(),
            target=str(data.get("target", "") or "").strip(),
            value=str(data.get("value", "") or "").strip(),
            match_mode=mode,
            enabled=bool(data.get("enabled", True)),
            created_at=str(data.get("created_at") or datetime.now().isoformat()),
        )


class CustomCommandManager:
    """Управляет сохранением, поиском и выполнением пользовательских голосовых команд."""

    def __init__(self, file_path: Optional[Path] = None) -> None:
        self.file_path = Path(file_path) if file_path else CUSTOM_COMMANDS_FILE
        self.commands: List[CustomCommand] = self._load()

    def _load(self) -> List[CustomCommand]:
        if not self.file_path.exists():
            return []
        try:
            raw = json.loads(self.file_path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                return []
            return [CustomCommand.from_dict(item) for item in raw if isinstance(item, dict)]
        except Exception as exc:
            logger.warning(f"Ошибка загрузки {self.file_path}: {exc}")
            return []

    def reload(self) -> List[CustomCommand]:
        self.commands = self._load()
        return self.commands

    def _save(self) -> bool:
        try:
            self.file_path.parent.mkdir(parents=True, exist_ok=True)
            data = [c.to_dict() for c in self.commands]
            self.file_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            return True
        except Exception as exc:
            logger.error(f"Ошибка сохранения {self.file_path}: {exc}")
            return False

    def add_command(
        self,
        *,
        name: str,
        triggers: List[str],
        action_type: str,
        target: str = "",
        value: str = "",
        match_mode: str = "contains",
        enabled: bool = True,
    ) -> CustomCommand:
        cmd = CustomCommand(
            id=f"cmd_{uuid.uuid4().hex[:8]}",
            name=name.strip() or (triggers[0] if triggers else "Команда"),
            triggers=[t.strip() for t in triggers if t and t.strip()],
            action_type=(action_type or "scenario").strip().lower(),
            target=(target or "").strip(),
            value=(value or "").strip(),
            match_mode=match_mode if match_mode in {"contains", "exact", "starts_with"} else "contains",
            enabled=bool(enabled),
            created_at=datetime.now().isoformat(),
        )
        self.commands.append(cmd)
        self._save()
        return cmd

    def toggle_command(self, cmd_id: str, enabled: Optional[bool] = None) -> bool:
        for c in self.commands:
            if c.id == cmd_id:
                c.enabled = (not c.enabled) if enabled is None else bool(enabled)
                self._save()
                return True
        return False

    def delete_command(self, cmd_id: str) -> bool:
        before = len(self.commands)
        self.commands = [c for c in self.commands if c.id != cmd_id]
        if len(self.commands) != before:
            self._save()
            return True
        return False

    def find_match(self, query: str) -> Optional[CustomCommand]:
        norm_q = normalize_trigger_text(query)
        if not norm_q:
            return None
        for cmd in self.commands:
            if not cmd.enabled:
                continue
            for raw_tr in cmd.triggers:
                tr = normalize_trigger_text(raw_tr)
                if not tr:
                    continue
                if cmd.match_mode == "exact" and norm_q == tr:
                    return cmd
                if cmd.match_mode == "starts_with" and norm_q.startswith(tr):
                    return cmd
                if cmd.match_mode == "contains" and tr in norm_q:
                    return cmd
        return None


global_custom_commands = CustomCommandManager()
