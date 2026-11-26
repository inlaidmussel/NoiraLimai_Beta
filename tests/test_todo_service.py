"""Unit-тесты для Assistant/todo_service.py."""

from __future__ import annotations

import datetime

from Assistant import todo_service
from Assistant.todo_service import TodoService


def test_todo_service_timer_lifecycle_and_tick(monkeypatch, tmp_path):
    storage = tmp_path / "todo_tasks.json"
    now = [1000.0]
    monkeypatch.setattr(todo_service.time, "time", lambda: now[0])

    svc = TodoService(storage_path=str(storage))
    timer = svc.add_timer("Чай", duration_seconds=60, notify_mode="popup_only")
    assert timer.remaining_seconds == 60
    assert timer.is_paused is False

    now[0] = 1020.0
    triggered = svc.tick_second()
    assert triggered == []
    assert svc.get_all_tasks()[0].remaining_seconds == 40

    assert svc.pause_timer(timer.id) is True
    paused_task = svc.get_all_tasks()[0]
    assert paused_task.is_paused is True
    assert paused_task.remaining_seconds == 40

    now[0] = 1050.0
    assert svc.tick_second() == []
    assert svc.resume_timer(timer.id) is True

    now[0] = 1091.0
    triggered = svc.tick_second()
    assert len(triggered) == 1
    assert triggered[0].id == timer.id
    assert triggered[0].is_triggered is True

    assert svc.reset_timer(timer.id) is True
    reset_task = svc.get_all_tasks()[0]
    assert reset_task.remaining_seconds == 60
    assert reset_task.is_triggered is False
    assert reset_task.is_paused is True

    # Перезагрузка с диска сохраняет данные
    svc_reloaded = TodoService(storage_path=str(storage))
    assert len(svc_reloaded.get_all_tasks()) == 1
    assert svc_reloaded.delete_task(timer.id) is True
    assert svc_reloaded.get_all_tasks() == []


def test_todo_service_parse_queries(tmp_path):
    storage = tmp_path / "todo_tasks.json"
    svc = TodoService(storage_path=str(storage))

    t_res = svc.parse_and_create_from_query("Поставь таймер на 5 минут с текстом пицца только со звуком")
    assert t_res is not None
    assert t_res["type"] == "timer"
    assert t_res["task"].duration_seconds == 300
    assert t_res["task"].notify_mode == "sound_only"
    assert "Пицца" in t_res["task"].title

    a_res = svc.parse_and_create_from_query("Поставь будильник на 07:45 без звука")
    assert a_res is not None
    assert a_res["type"] == "alarm"
    assert a_res["task"].notify_mode == "popup_only"
    assert a_res["task"].get_formatted_time() == "07:45"

    r_res = svc.parse_and_create_from_query("Напомни через 15 минут позвонить другу")
    assert r_res is not None
    assert r_res["type"] == "reminder"
    assert r_res["task"].target_time > r_res["task"].created_at

    assert svc.parse_and_create_from_query("Какая сегодня погода?") is None


def test_alarm_toggle_reactivates_future_target(tmp_path):
    storage = tmp_path / "todo_tasks.json"
    svc = TodoService(storage_path=str(storage))

    past_dt = datetime.datetime.now() - datetime.timedelta(hours=2)
    rem = svc.add_reminder("Старое", past_dt)
    assert svc.toggle_task_active(rem.id, False) is True
    assert svc.get_all_tasks()[0].is_active is False
