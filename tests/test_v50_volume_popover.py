import sys
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

_ROOT = Path(__file__).resolve().parent.parent
_ASSISTANT = _ROOT / "Assistant"
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
if str(_ASSISTANT) not in sys.path:
    sys.path.insert(0, str(_ASSISTANT))

from music_player_controller import MusicPlayerController
from music_player_view import NoiraMusicView


def _ensure_qapp():
    return QApplication.instance() or QApplication([])


def test_volume_popover_open_wheel_mute_and_sync(tmp_path):
    app = _ensure_qapp()
    ctrl = MusicPlayerController(store=None, ym_service=None)
    view = NoiraMusicView(controller=ctrl)
    view.resize(1100, 720)
    view.show()
    app.processEvents()

    hero = view.wave_hero
    ctrl = view.ctrl
    ctrl.set_volume(75)
    ctrl.set_muted(False)
    app.processEvents()

    dislike_pos_before = hero.hero_dislike_btn.pos()
    assert hero.hero_mute_btn.width() == 40
    assert hero.hero_mute_btn.height() == 40

    # 1. Колёсико мыши прямо над кнопкой динамика (без открытия поповера) меняет громкость на ±5%
    wheel_up = QWheelEvent(
        QPointF(20, 20),
        QPointF(hero.hero_mute_btn.mapToGlobal(QPoint(20, 20))),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(hero.hero_mute_btn, wheel_up)
    app.processEvents()
    assert ctrl.store.get_volume() == 80
    assert view.bottom_bar.volume_slider.value() == 80

    # 2. Клик по кнопке открывает VolumePopover над ней
    hero.hero_mute_btn.click()
    app.processEvents()
    pop = hero.volume_popover
    assert pop.isVisible()
    assert pop.capsule.width() == 34
    assert pop.capsule.height() == 180
    assert pop.pct_lbl.text() == "80%"
    assert hero.hero_dislike_btn.pos() == dislike_pos_before

    # 3. Колёсико вниз над самим поповером уменьшает на 5%
    wheel_down = QWheelEvent(
        QPointF(22, 70),
        QPointF(pop.mapToGlobal(QPoint(22, 70))),
        QPoint(0, 0),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(pop, wheel_down)
    app.processEvents()
    assert ctrl.store.get_volume() == 75
    assert view.bottom_bar.volume_slider.value() == 75

    # 4. Мини-кнопка Mute/Unmute внутри капсулы выключает и восстанавливает громкость
    pop.mute_btn.click()
    app.processEvents()
    assert ctrl.get_muted() is True
    assert pop.pct_lbl.text() == "0%"

    pop.mute_btn.click()
    app.processEvents()
    assert ctrl.get_muted() is False
    assert ctrl.store.get_volume() == 75
    assert pop.pct_lbl.text() == "75%"

    # 5. Повторное нажатие закрывает поповер без сдвига соседних кнопок
    hero.hero_mute_btn.click()
    app.processEvents()
    assert not pop.isVisible()
    assert hero.hero_dislike_btn.pos() == dislike_pos_before

    view.shutdown()
    view.close()
