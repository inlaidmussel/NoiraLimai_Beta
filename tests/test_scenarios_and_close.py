"""Тесты умного запуска сценариев и надёжного закрытия крупных приложений/игр."""

from __future__ import annotations

import subprocess
import sys
import types
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = str(PROJECT_ROOT / "Assistant")
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if ASSISTANT_DIR not in sys.path:
    sys.path.insert(0, ASSISTANT_DIR)


def test_scenario_find_and_run_intent_translit_and_guards(monkeypatch, tmp_path):
    from backend_engine import AssistantAICore, PCActionEngine, SettingsManager, TelemetryService
    from scenario_manager import ScenarioBlockDTO, ScenarioDTO, ScenarioManager

    scen_file = tmp_path / "scenarios.json"
    mgr = ScenarioManager(storage_path=scen_file)
    scen = ScenarioDTO(
        id="scen_dota_ru",
        name="дота",
        blocks=[
            ScenarioBlockDTO(step=1, block_type="CLOSE_APP", target="Ayugram", enabled=True),
            ScenarioBlockDTO(step=2, block_type="DELAY", target="", value=2.5, enabled=True),
            ScenarioBlockDTO(step=3, block_type="OPEN_APP", target="disabled_app", enabled=False),
            ScenarioBlockDTO(step=4, block_type="OPEN_APP", target="dota2", enabled=True),
        ],
    )
    mgr.scenarios = [scen]
    mgr.save_scenario(scen)

    settings_mgr = SettingsManager(config_path=tmp_path / "assistant_settings.json")
    core = AssistantAICore(settings_mgr, PCActionEngine(), TelemetryService())
    core.scenario_manager = mgr

    executed_steps = []
    launched_fallback = []

    def _fake_exec(block):
        executed_steps.append((block.step, block.type, block.target, block.value))
        return True, f"Выполнено: {block.target or block.type}"

    monkeypatch.setattr(mgr, "execute_block", _fake_exec)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    monkeypatch.setattr(core.app_controller, "launch", lambda q: (launched_fallback.append(q) or True, q))

    # 1. Голосовой транскрипт с латинским «Dota» должен находить сценарий «дота»
    res_voice = core.process_query("Запусти сценарий Dota", input_mode="voice")
    assert res_voice["intent"] == "RUN_SCENARIO"
    assert res_voice["action_result"]["success"] is True
    assert res_voice["action_result"]["scenario_name"] == "дота"
    assert [s[0] for s in executed_steps] == [1, 2, 4]  # шаг 3 (enabled=False) пропущен
    assert "выполнила сценарий дота" in res_voice["text"].lower()
    assert launched_fallback == []

    # 2. Слова-связки и падежное окончание («доту»)
    executed_steps.clear()
    res_flex = core.process_query("Ноира, пожалуйста включи мне сценарий «доту»", input_mode="text")
    assert res_flex["intent"] == "RUN_SCENARIO"
    assert res_flex["action_result"]["success"] is True
    assert "Ход выполнения (письменный режим)" in res_flex["text"]

    # 3. Несуществующий сценарий не должен проваливаться в запуск игры LAUNCH_APP
    res_missing = core.process_query("Запусти сценарий несуществующий", input_mode="text")
    assert res_missing["intent"] == "RUN_SCENARIO"
    assert res_missing["action_result"]["success"] is False
    assert "«дота»" in res_missing["text"]
    assert launched_fallback == []

    # 4. Запрос списка сценариев
    res_list = core.process_query("Какие сценарии у меня есть?", input_mode="voice")
    assert res_list["intent"] == "RUN_SCENARIO"
    assert res_list["action_result"]["list_only"] is True
    assert "дота" in res_list["text"].lower()


def test_scenario_blocks_delay_and_media_app_resolution(monkeypatch, tmp_path):
    from scenario_manager import ScenarioBlockDTO, ScenarioManager

    mgr = ScenarioManager(storage_path=tmp_path / "scenarios.json")
    slept = []
    monkeypatch.setattr("scenario_manager.time.sleep", lambda sec: slept.append(sec))

    ok_delay, msg_delay = mgr.execute_block(ScenarioBlockDTO(step=1, block_type="DELAY", target="", value=5.0))
    assert ok_delay is True
    assert slept == [5.0]
    assert "5.0" in msg_delay

    # В блоке OPEN_URL_OR_MEDIA «Яндекс музыка» должна запускаться как приложение, если есть в индексе
    import app_manager

    launched = []

    class _FakeIndexer:
        @staticmethod
        def find_app_path(query):
            return r"C:\Fake\Яндекс Музыка.lnk" if "яндекс" in query.lower() else None

    class _FakeAppCtrl:
        indexer = _FakeIndexer()

        @staticmethod
        def launch(target):
            launched.append(target)
            return True, f"Запущено {target}"

    monkeypatch.setattr(app_manager, "ApplicationController", _FakeAppCtrl)
    opened_urls = []
    monkeypatch.setattr("scenario_manager.webbrowser.open", lambda url: opened_urls.append(url))

    ok_media, _ = mgr.execute_block(
        ScenarioBlockDTO(step=2, block_type="OPEN_URL_OR_MEDIA", target="Яндекс музыка")
    )
    assert ok_media is True
    assert launched == ["Яндекс музыка"]
    assert opened_urls == []


def test_process_manager_game_resolution_honest_failure_and_uac_recovery(monkeypatch):
    from app_manager import ProcessManager

    exes_dota = [e.lower() for e in ProcessManager.resolve_process_names("Dota 2 exe")]
    assert "dota2.exe" in exes_dota

    exes_hoi = [e.lower() for e in ProcessManager.resolve_process_names("хойка")]
    assert "hoi4.exe" in exes_hoi

    monkeypatch.setattr(ProcessManager, "_get_steam_installdirs", classmethod(lambda cls: {"hello charlotte": ["hello charlotte"]}))
    monkeypatch.setattr("app_manager.HAS_WIN32", False)
    monkeypatch.setattr("app_manager.time.sleep", lambda _s: None)

    class _FakeProc:
        def __init__(self, pid, name, exe, deny=False):
            self.info = {"pid": pid, "name": name, "exe": exe}
            self._deny = deny

        def kill(self):
            if self._deny:
                raise ProcessManager._psutil_access_denied() if hasattr(ProcessManager, "_psutil_access_denied") else __import__("psutil").AccessDenied(self.info["pid"])

    import psutil

    alive_pids = {4001, 4002}
    fake_procs = [
        _FakeProc(4001, "Dota2ArxApplet.exe", r"C:\Users\user\AppData\Local\LGHUB\integrations\applet_dota2\Dota2ArxApplet.exe"),
        _FakeProc(4002, "dota2.exe", r"C:\Program Files (x86)\Steam\steamapps\common\dota 2 beta\game\bin\win64\dota2.exe", deny=True),
        _FakeProc(4003, "Game.exe", r"C:\Program Files (x86)\Steam\steamapps\common\Hello Charlotte\Game.exe"),
    ]
    alive_pids.add(4003)

    def _fake_process_obj(pid):
        return next(p for p in fake_procs if p.info["pid"] == pid)

    monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: fake_procs)
    monkeypatch.setattr(psutil, "pid_exists", lambda pid: pid in alive_pids)
    monkeypatch.setattr(psutil, "Process", _fake_process_obj)

    subproc_encodings = []

    def _fake_subproc_deny(args, **kwargs):
        subproc_encodings.append(kwargs.get("encoding"))
        pid_arg = int(args[-1])
        if pid_arg == 4003:
            alive_pids.discard(4003)
            return types.SimpleNamespace(returncode=0, stdout="Успешно завершен", stderr="")
        # Имитируем CP866 «Отказано в доступе» при попытке закрыть игру от имени обычного пользователя
        return types.SimpleNamespace(returncode=1, stdout="", stderr="ОШИБКА: Отказано в доступе.")

    monkeypatch.setattr(subprocess, "run", _fake_subproc_deny)
    monkeypatch.setattr(ProcessManager, "_is_user_admin", staticmethod(lambda: False))
    monkeypatch.setattr(ProcessManager, "_elevated_kill_pids", classmethod(lambda cls, pids: False))

    # 1. Если игра выжила (отказано в доступе и UAC отменён), метод ОБЯЗАН вернуть False (и не трогать LGHUB applet)
    ok_fail, msg_fail, count_fail = ProcessManager.kill_application("Dota 2 exe")
    assert ok_fail is False
    assert count_fail == 0
    assert "администратора" in msg_fail.lower()
    assert 4001 in alive_pids  # Logitech applet не был задет
    assert all(enc == "oem" for enc in subproc_encodings)

    # 2. Когда UAC-подтверждение завершает процесс — возвращается True
    elevated_calls = []

    def _fake_elevated(cls, pids):
        elevated_calls.append(list(pids))
        for p in pids:
            alive_pids.discard(p)
        return True

    monkeypatch.setattr(ProcessManager, "_elevated_kill_pids", classmethod(_fake_elevated))
    ok_uac, msg_uac, count_uac = ProcessManager.kill_application("dota 2")
    assert ok_uac is True
    assert count_uac == 1
    assert elevated_calls == [[4002]]
    assert "dota2.exe" in msg_uac.lower()

    # 3. Нестандартный Game.exe находится по Steam installdir («Hello Charlotte»)
    ok_steam, msg_steam, count_steam = ProcessManager.kill_application("Hello Charlotte")
    assert ok_steam is True
    assert count_steam == 1
    assert 4003 not in alive_pids
    assert "game.exe" in msg_steam.lower()
