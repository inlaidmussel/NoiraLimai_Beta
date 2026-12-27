"""Comprehensive tests for expanded Command Canvas (38 nodes, 4 categories, {{...}} ctx, Da/Else branching, loops, AI Core)."""

from __future__ import annotations

import datetime
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT_DIR / "Assistant"
for p in (str(ROOT_DIR), str(ASSISTANT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from PySide6.QtWidgets import QApplication  # noqa: E402

from canvas_nodes_extra import (  # noqa: E402
    ExecutionContext,
    file_matches_mask,
    is_time_in_range,
    schedule_matches_now,
)
from command_canvas import (  # noqa: E402
    BRANCHING_COND_TYPES,
    CAT_COLORS,
    NODE_SPECS,
    CanvasStore,
    CommandCanvasWidget,
)
from core.event_bus import EventBus  # noqa: E402


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_all_3_categories_and_21_new_nodes_present(tmp_path):
    _app()
    assert set(CAT_COLORS.keys()) == {"trigger", "condition", "action"}
    # 14 original + 21 new = 35 total nodes (AI Core / Нейроядро removed)
    assert len(NODE_SPECS) == 35

    expected_new = {
        # 7 triggers
        "trigger_game_exit", "trigger_new_file", "trigger_bot_command", "trigger_afk",
        "trigger_clipboard", "trigger_device_connected", "trigger_schedule",
        # 7 conditions / logic
        "cond_time_range", "cond_process_running", "cond_fullscreen", "cond_cpu",
        "cond_disk_free", "cond_else", "cond_loop",
        # 7 actions
        "act_launch", "act_volume", "act_power_plan", "act_clean_disk",
        "act_pc_power", "act_send_bot", "act_hud_notify",
    }
    assert expected_new.issubset(set(NODE_SPECS.keys()))
    assert not any(k in NODE_SPECS for k in ("ai_ask", "ai_operator", "ai_brain_search"))

    # Palette search filtering & collapsible 3 categories
    store = CanvasStore(path=tmp_path / "canvas.json")
    widget = CommandCanvasWidget(store=store)
    assert set(widget._cat_headers.keys()) == {"trigger", "condition", "action"}
    widget.palette_search.setText("буфер")
    visible = [b.spec.node_type for _c, b in widget._palette_buttons if not b.isHidden()]
    assert "trigger_clipboard" in visible
    assert "act_clean_ram" not in visible
    widget.palette_search.setText("")
    widget.shutdown()


def test_time_range_midnight_rollover_and_schedule_and_mask():
    assert is_time_in_range("23:00", "07:00", datetime.datetime(2026, 12, 24, 23, 30)) is True
    assert is_time_in_range("23:00", "07:00", datetime.datetime(2026, 12, 24, 3, 15)) is True
    assert is_time_in_range("23:00", "07:00", datetime.datetime(2026, 12, 24, 14, 0)) is False
    assert is_time_in_range("09:00", "18:00", datetime.datetime(2026, 12, 24, 12, 0)) is True

    # Thursday (weekday == 3)
    thu = datetime.datetime(2026, 12, 24, 9, 0)
    assert schedule_matches_now("09:00", "Каждый день", thu) is True
    assert schedule_matches_now("09:00", "Будни", thu) is True
    assert schedule_matches_now("09:00", "Выходные", thu) is False
    assert schedule_matches_now("09:01", "Каждый день", thu) is False

    assert file_matches_mask("report.pdf", "*.png, *.pdf") is True
    assert file_matches_mask("photo.jpg", "*.png, *.pdf") is False


def test_execution_context_clipboard_to_hud_chain(tmp_path):
    _app()
    store = CanvasStore(path=tmp_path / "canvas_ctx.json")
    widget = CommandCanvasWidget(store=store)
    bus = EventBus()
    hud_events = []
    bus.subscribe("hud.notify", lambda _e, pl: hud_events.append(pl))
    widget.bind_context({"event_bus": bus})

    g = {
        "id": "ctx_chain",
        "name": "Context Chain",
        "active": False,
        "nodes": [
            {"id": "t1", "node_type": "trigger_manual", "x": 0, "y": 0, "params": {}},
            {
                "id": "hud1",
                "node_type": "act_hud_notify",
                "x": 280,
                "y": 0,
                "params": {"title": "Буфер", "text": "{{clipboard}}", "severity": "Успех", "duration_sec": 5},
            },
        ],
        "edges": [
            {"id": "e1", "src": "t1", "dst": "hud1"},
        ],
    }
    ctx = ExecutionContext({"clipboard": "Hello World"})
    widget.runtime.execute_graph_headless(g, ctx=ctx)
    assert len(hud_events) == 1
    assert hud_events[0]["message"] == "Hello World"
    assert hud_events[0]["severity"] == "success"
    widget.shutdown()


def test_branching_true_else_and_loop_limit(tmp_path):
    _app()
    store = CanvasStore(path=tmp_path / "canvas_branch.json")
    widget = CommandCanvasWidget(store=store)
    bus = EventBus()
    notifs = []
    bus.subscribe("hud.notify", lambda _e, pl: notifs.append(pl["message"]))
    widget.bind_context({"event_bus": bus})

    assert "cond_time_range" in BRANCHING_COND_TYPES
    assert "cond_process_running" in BRANCHING_COND_TYPES

    # Impossible process -> MUST take 'false' (Иначе) branch, NOT 'true' (Да)!
    g_branch = {
        "id": "br_test",
        "name": "Branch Test",
        "active": False,
        "nodes": [
            {"id": "t1", "node_type": "trigger_manual", "x": 0, "y": 0, "params": {}},
            {"id": "c1", "node_type": "cond_process_running", "x": 260, "y": 0, "params": {"process": "__nonexistent_noira_xyz__.exe"}},
            {"id": "a_yes", "node_type": "act_hud_notify", "x": 520, "y": -60, "params": {"title": "Yes", "text": "ВЕТКА ДА", "severity": "Инфо"}},
            {"id": "a_no", "node_type": "act_hud_notify", "x": 520, "y": 60, "params": {"title": "No", "text": "ВЕТКА ИНАЧЕ", "severity": "Предупреждение"}},
        ],
        "edges": [
            {"id": "e1", "src": "t1", "dst": "c1"},
            {"id": "e2", "src": "c1", "dst": "a_yes", "port": "true"},
            {"id": "e3", "src": "c1", "dst": "a_no", "port": "false"},
        ],
    }
    widget.runtime.execute_graph_headless(g_branch)
    assert notifs == ["ВЕТКА ИНАЧЕ"]

    # Loop runs exactly N times
    notifs.clear()
    g_loop = {
        "id": "lp_test",
        "name": "Loop Test",
        "active": False,
        "nodes": [
            {"id": "l1", "node_type": "cond_loop", "x": 0, "y": 0, "params": {"count": 4, "pause_sec": 0}},
            {"id": "a1", "node_type": "act_hud_notify", "x": 260, "y": 0, "params": {"title": "Iter", "text": "тик", "severity": "Инфо"}},
        ],
        "edges": [{"id": "e1", "src": "l1", "dst": "a1"}],
    }
    widget.runtime.execute_graph_headless(g_loop)
    assert len(notifs) == 4
    widget.shutdown()


def test_legacy_saved_scenarios_load_without_migration_errors():
    _app()
    real_path = ROOT_DIR / "data" / "canvas_scenarios.json"
    store = CanvasStore(path=real_path)
    widget = CommandCanvasWidget(store=store)
    for g in store.all():
        widget.load_graph(g["id"])
        assert len(widget._nodes) == len(g["nodes"])
        assert len(widget._edges) == len(g["edges"])
    widget.shutdown()


def test_delete_scenarios_and_templates_persist_and_restore(tmp_path):
    _app()
    from scenario_manager import ScenarioManager
    from scenario_view import ScenarioMainView

    store_path = tmp_path / "canvas_delete.json"
    store = CanvasStore(path=store_path)
    widget = CommandCanvasWidget(store=store)

    # 1. Create and delete a custom scenario
    custom = {
        "id": "custom_del_1",
        "name": "Временный",
        "active": False,
        "nodes": [{"id": "n1", "node_type": "trigger_manual", "x": 0.0, "y": 0.0, "params": {}}],
        "edges": [],
    }
    store.upsert(custom)
    widget.sync_from_store()
    assert widget.delete_scenario("custom_del_1", confirm=False) is True
    assert store.get("custom_del_1") is None
    assert CanvasStore(path=store_path).get("custom_del_1") is None

    # 2. Delete a preset template via widget -> recorded in hidden_templates and stays gone on reload
    assert widget.delete_scenario("preset_gaming", confirm=False) is True
    reloaded = CanvasStore(path=store_path)
    assert reloaded.get("preset_gaming") is None
    assert reloaded.is_template_hidden("Игровой режим") is True

    # 3. Delete ALL remaining scenarios -> reload MUST stay empty (no resurrection of templates!)
    for g in list(store.all()):
        assert widget.delete_scenario(g["id"], confirm=False) is True
    assert store.all() == []
    assert widget._current_graph_id == ""
    assert widget.delete_scenario_btn.isEnabled() is False
    assert widget.save_btn.isEnabled() is False
    assert widget.run_btn.isEnabled() is False

    reloaded_empty = CanvasStore(path=store_path)
    assert reloaded_empty.all() == []
    assert len(reloaded_empty.hidden_templates()) == 4

    # 4. Restore templates brings all 4 presets back
    assert store.restore_templates() >= 4
    widget.sync_from_store()
    assert len(store.all()) == 4
    assert store.hidden_templates() == []
    assert widget.delete_scenario_btn.isEnabled() is True
    widget.shutdown()

    # 5. ScenarioMainView template cards hide/restore cleanly using an isolated store
    iso_mgr = ScenarioManager(storage_path=tmp_path / "scenarios.json")
    view = ScenarioMainView(iso_mgr)
    orig_store = view.canvas_widget.store
    view.canvas_widget.store = CanvasStore(path=tmp_path / "view_canvas.json")
    view.canvas_widget.runtime.store = view.canvas_widget.store
    view.canvas_widget.sync_from_store()
    view._rebuild_templates_grid()
    assert len(view._template_cards) == 4
    assert view._restore_templates_btn.isHidden() is True

    view._delete_preset_template("Ночной режим")
    assert len(view._template_cards) == 3
    assert view._restore_templates_btn.isHidden() is False
    assert view.canvas_widget.store.is_template_hidden("Ночной режим") is True

    view._restore_preset_templates()
    assert len(view._template_cards) == 4
    assert view._restore_templates_btn.isHidden() is True
    view.canvas_widget.store = orig_store
    view.shutdown()


def test_port_lmb_normal_rmb_opposite_and_corner_gear_button(tmp_path):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QGraphicsSceneMouseEvent

    _app()
    store = CanvasStore(path=tmp_path / "canvas_ports.json")
    widget = CommandCanvasWidget(store=store)
    widget.show()
    widget.resize(1000, 650)
    QApplication.processEvents()

    cond = widget._create_node_item("c1", "cond_ram", -180.0, 0.0, {"threshold_pct": 70})
    act_true = widget._create_node_item("a_t", "act_clean_ram", 160.0, -90.0, {})
    act_false = widget._create_node_item("a_f", "act_tts", 160.0, 90.0, {"text": "OK"})
    widget.view.fit_reset_view()
    QApplication.processEvents()

    def _vp_pt(scene_pt: QPointF):
        return widget.view.mapFromScene(scene_pt)

    # 1. LMB drag from true port -> normal ('true') edge
    p_src = _vp_pt(cond.output_port.scene_center())
    p_dst_t = _vp_pt(act_true.input_port.scene_center())
    widget.view.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(p_src), QPointF(p_src), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    widget.view.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(p_dst_t), QPointF(p_dst_t), Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))

    # 2. RMB drag from true port -> opposite ('false') edge + suppresses context menu
    p_dst_f = _vp_pt(act_false.input_port.scene_center())
    widget.view.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(p_src), QPointF(p_src), Qt.MouseButton.RightButton, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier))
    assert widget.view._suppress_ctx_menu is True
    assert widget.view._wire_src_port == "false"
    widget.view.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(p_dst_f), QPointF(p_dst_f), Qt.MouseButton.RightButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))

    edge_ports = {(e.dst_node.node_id, e.port_name) for e in cond.edges if e.src_node is cond}
    assert ("a_t", "true") in edge_ports
    assert ("a_f", "false") in edge_ports

    # 3. Clicking corner gear button emits edit_requested (intercept modal exec)
    edited = []
    cond.edit_requested.disconnect(widget._edit_node_params)
    cond.edit_requested.connect(lambda n: edited.append(n.node_id))
    ev = QGraphicsSceneMouseEvent(QEvent.Type.GraphicsSceneMousePress)
    ev.setButton(Qt.MouseButton.LeftButton)
    ev.setPos(cond._gear_rect.center())
    cond.mousePressEvent(ev)
    assert edited == ["c1"]
    widget.shutdown()


def test_process_picker_and_explorer_buttons_and_removed_commands_tab(tmp_path):
    from PySide6.QtWidgets import QPushButton

    from app import resolve_sidebar_tab_index
    from command_canvas import _NodeParamsDialog
    from process_picker_dialog import (
        ProcessPickerDialog,
        append_process_token,
        path_to_process_name,
    )
    from scenario_manager import ScenarioBlockDTO
    from scenario_view import BlockItemWidget

    _app()

    # 1. Helper functions
    assert append_process_token("", "chrome.exe") == "chrome.exe"
    assert append_process_token("chrome.exe", "CHROME.EXE") == "chrome.exe"
    assert append_process_token("chrome.exe", "discord.exe") == "chrome.exe, discord.exe"
    assert path_to_process_name(r"C:\Games\CS2\cs2.exe") == "cs2.exe"

    # 2. ProcessPickerDialog filtering & return modes
    fake_procs = [
        {"name": "chrome.exe", "exe": r"C:\Program Files\Google\Chrome\chrome.exe", "count": 4, "ram_mb": 900.0, "pid": 100},
        {"name": "cs2.exe", "exe": r"D:\Steam\cs2.exe", "count": 1, "ram_mb": 3200.0, "pid": 200},
    ]
    d_name = ProcessPickerDialog(return_full_path=False, processes=fake_procs)
    d_name.search_input.setText("cs2")
    assert d_name.list_widget.count() == 1
    d_name._accept_current()
    assert d_name.selected_value() == "cs2.exe"

    d_full = ProcessPickerDialog(return_full_path=True, processes=fake_procs)
    d_full.search_input.setText("chrome")
    assert d_full.list_widget.count() == 1
    d_full._accept_current()
    assert d_full.selected_value() == r"C:\Program Files\Google\Chrome\chrome.exe"

    # 3. _NodeParamsDialog buttons for act_kill_process and act_launch
    store = CanvasStore(path=tmp_path / "canvas_dlg.json")
    widget = CommandCanvasWidget(store=store)
    kill_node = widget._create_node_item("k1", "act_kill_process", 0.0, 0.0, {"process": "chrome.exe"})
    dlg_kill = _NodeParamsDialog(kill_node)
    btn_texts_kill = {b.text().strip() for b in dlg_kill.findChildren(QPushButton)}
    assert "Задачи" in btn_texts_kill
    assert "Обзор..." in btn_texts_kill

    launch_node = widget._create_node_item("l1", "act_launch", 0.0, 0.0, {"target": "notepad.exe"})
    dlg_launch = _NodeParamsDialog(launch_node)
    btn_texts_launch = {b.text().strip() for b in dlg_launch.findChildren(QPushButton)}
    assert "Задачи" in btn_texts_launch
    assert "Обзор..." in btn_texts_launch
    widget.shutdown()

    # 4. BlockItemWidget buttons for CLOSE_APP and OPEN_APP
    b_close = BlockItemWidget(ScenarioBlockDTO(step=1, block_type="CLOSE_APP", target="chrome.exe"))
    btn_texts_close = {b.text().strip() for b in b_close.findChildren(QPushButton)}
    assert "Задачи" in btn_texts_close
    assert "Обзор..." in btn_texts_close

    b_open = BlockItemWidget(ScenarioBlockDTO(step=1, block_type="OPEN_APP", target="notepad.exe"))
    btn_texts_open = {b.text().strip() for b in b_open.findChildren(QPushButton)}
    assert "Задачи" in btn_texts_open
    assert "Обзор..." in btn_texts_open

    # 5. "Команды и профили" and "Нейроядро" removed while NoiraMusic (9) stays intact
    assert resolve_sidebar_tab_index("Команды и профили") is None
    assert resolve_sidebar_tab_index("Нейроядро") is None
    assert resolve_sidebar_tab_index("AI Core") is None
    assert resolve_sidebar_tab_index("Сценарии") == 5
    assert resolve_sidebar_tab_index("NoiraMusic") == 9


def test_palette_drag_and_drop_ghost_zoom_and_click(tmp_path):
    from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
    from PySide6.QtGui import (
        QDragEnterEvent,
        QDragLeaveEvent,
        QDragMoveEvent,
        QDropEvent,
        QMouseEvent,
    )
    from PySide6.QtWidgets import QLabel
    from command_canvas import (
        GRID_STEP,
        MIME_NODE_TYPE,
        NODE_H,
        NODE_W,
        _GhostNodePreviewItem,
        _snap_node_pos_for_center,
    )

    _app()
    store = CanvasStore(path=tmp_path / "canvas_dnd.json")
    widget = CommandCanvasWidget(store=store)
    widget.resize(1100, 700)
    widget.show()
    _app().processEvents()

    assert widget.view.acceptDrops() is True
    assert widget.view.viewport().acceptDrops() is True

    # Verify child QLabels are transparent for mouse events
    btn = next(b for _c, b in widget._palette_buttons if b.spec.node_type == "cond_ram")
    for lbl in btn.findChildren(QLabel):
        assert lbl.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents) is True

    # Verify translucent drag preview pixmap renders cleanly
    pm = btn._build_drag_pixmap()
    assert not pm.isNull()
    assert pm.width() > 0 and pm.height() > 0

    # Verify normal single click accepts mousePress, adds node centered & resets pressed visual
    initial_count = len(widget._nodes)
    clicked_types = []
    btn.clicked.connect(clicked_types.append)
    p_press = QPointF(10.0, 10.0)
    ev_press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress, p_press, p_press,
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    )
    btn.mousePressEvent(ev_press)
    assert ev_press.isAccepted() is True
    assert btn._pressed is True
    ev_rel = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease, p_press + QPointF(1.0, 1.0), p_press + QPointF(1.0, 1.0),
        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
    )
    btn.mouseReleaseEvent(ev_rel)
    assert ev_rel.isAccepted() is True
    assert btn._pressed is False
    assert btn._drag_start_pos is None
    assert clicked_types == ["cond_ram"]
    assert len(widget._nodes) == initial_count + 1
    assert widget._dirty is True
    assert "•" in widget.save_btn.text()

    # Verify drag threshold launches QDrag and suppresses clicked on release
    import command_canvas as cc_mod
    drag_calls = []
    orig_exec = cc_mod.QDrag.exec
    def _spy_exec(self_drag, *args, **kwargs):
        drag_calls.append((
            list(self_drag.mimeData().formats()),
            bytes(self_drag.mimeData().data(MIME_NODE_TYPE)),
            self_drag.pixmap().isNull(),
            args,
        ))
        return Qt.DropAction.CopyAction
    cc_mod.QDrag.exec = _spy_exec
    try:
        clicked_types.clear()
        ev_p2 = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress, p_press, p_press,
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
        )
        btn.mousePressEvent(ev_p2)
        assert ev_p2.isAccepted() is True
        p_drag = p_press + QPointF(24.0, 0.0)
        ev_m2 = QMouseEvent(
            QMouseEvent.Type.MouseMove, p_drag, p_drag,
            Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
        )
        btn.mouseMoveEvent(ev_m2)
        assert ev_m2.isAccepted() is True
        assert len(drag_calls) == 1
        assert MIME_NODE_TYPE in drag_calls[0][0]
        assert drag_calls[0][1] == b"cond_ram"
        assert drag_calls[0][2] is False
        assert btn._pressed is False
        assert btn._drag_start_pos is None
        ev_r2 = QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease, p_drag, p_drag,
            Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        )
        btn.mouseReleaseEvent(ev_r2)
        assert clicked_types == []
    finally:
        cc_mod.QDrag.exec = orig_exec

    widget.save_current_graph(silent=True)
    assert widget._dirty is False
    assert "•" not in widget.save_btn.text()

    # Zoom & pan the view, then simulate DragEnter -> DragMove -> DragLeave (no node, no ghost!)
    widget.view.scale(1.4, 1.4)
    widget.view.centerOn(220.0, -130.0)
    _app().processEvents()

    mime = QMimeData()
    mime.setData(MIME_NODE_TYPE, b"trigger_manual")
    pos1 = QPoint(180, 210)
    pos2 = QPoint(340, 265)

    ev_enter = QDragEnterEvent(pos1, Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    widget.view.dragEnterEvent(ev_enter)
    assert ev_enter.isAccepted() is True
    assert widget.view._drag_ghost is not None
    assert widget.view._drag_ghost.scene() is widget.scene

    ev_move = QDragMoveEvent(pos2, Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    widget.view.dragMoveEvent(ev_move)
    assert ev_move.isAccepted() is True
    expected_tl = _snap_node_pos_for_center(widget.view.mapToScene(pos2))
    assert widget.view._drag_ghost.pos() == expected_tl
    assert widget.view._drag_ghost._accent.name().lower() == CAT_COLORS["trigger"].lower()

    # Leave canvas -> ghost removed and NO node created
    before_leave = len(widget._nodes)
    widget.view.dragLeaveEvent(QDragLeaveEvent())
    assert widget.view._drag_ghost is None
    assert not any(isinstance(it, _GhostNodePreviewItem) for it in widget.scene.items())
    assert len(widget._nodes) == before_leave

    # Invalid MIME format is rejected cleanly
    bad_mime = QMimeData()
    bad_mime.setData("text/plain", b"hello")
    ev_bad = QDragEnterEvent(pos1, Qt.DropAction.CopyAction, bad_mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    widget.view.dragEnterEvent(ev_bad)
    assert ev_bad.isAccepted() is False
    assert widget.view._drag_ghost is None

    # Full Drop at pos2 -> node created with snapped center, selected, dirty, no ghost left
    ev_drop = QDropEvent(QPointF(pos2), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    widget.view.dropEvent(ev_drop)
    assert ev_drop.isAccepted() is True
    assert widget.view._drag_ghost is None
    assert not any(isinstance(it, _GhostNodePreviewItem) for it in widget.scene.items())
    assert len(widget._nodes) == before_leave + 1

    selected_nodes = [it for it in widget.scene.selectedItems() if hasattr(it, "node_type")]
    assert len(selected_nodes) == 1
    new_node = selected_nodes[0]
    assert new_node.node_type == "trigger_manual"
    assert new_node.pos() == expected_tl
    cx = new_node.pos().x() + NODE_W / 2.0
    cy = new_node.pos().y() + NODE_H / 2.0
    assert abs(cx % GRID_STEP) < 1e-6 or abs(GRID_STEP - (cx % GRID_STEP)) < 1e-6
    assert abs(cy % GRID_STEP) < 1e-6 or abs(GRID_STEP - (cy % GRID_STEP)) < 1e-6
    assert widget._dirty is True
    assert "•" in widget.save_btn.text()

    widget.shutdown()
