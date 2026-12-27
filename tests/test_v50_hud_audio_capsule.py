import sys
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

ASSISTANT_DIR = Path(__file__).resolve().parent.parent / "Assistant"
if str(ASSISTANT_DIR) not in sys.path:
    sys.path.insert(0, str(ASSISTANT_DIR))

from hud_widget import FloatingHudWidget
from music_player_controller import MusicPlayerController


def _app():
    return QApplication.instance() or QApplication([])


def test_hud_audio_capsule_music_mode_wheel_and_mute():
    app = _app()
    ctrl = MusicPlayerController(store=None, ym_service=None)
    ctrl.set_volume(70)
    ctrl.set_muted(False)

    hud = FloatingHudWidget()
    hud.bind_music_controller(ctrl)
    hud.set_stats_open(True, animate=False)
    hud.show()
    app.processEvents()

    cap = hud.hud_audio_capsule
    assert cap.height() == 36
    assert cap.mode() == "system"
    assert cap.mode_btn.text() == "Система"

    # Переключаемся в режим Музыка
    cap.mode_btn.click()
    app.processEvents()
    assert cap.mode() == "music"
    assert cap.mode_btn.text() == "Музыка"
    assert cap.pct_lbl.text() == "70%"

    # Прокрутка колёсиком над капсулой меняет громкость на ±5%
    wheel_up = QWheelEvent(
        QPointF(100, 18),
        QPointF(cap.mapToGlobal(QPoint(100, 18))),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(cap, wheel_up)
    app.processEvents()
    assert ctrl.store.get_volume() == 75
    assert cap.pct_lbl.text() == "75%"

    # Mute / Unmute
    cap.mute_btn.click()
    app.processEvents()
    assert ctrl.get_muted() is True
    assert cap.pct_lbl.text() == "0%"

    cap.mute_btn.click()
    app.processEvents()
    assert ctrl.get_muted() is False
    assert cap.pct_lbl.text() == "75%"

    hud.close()
