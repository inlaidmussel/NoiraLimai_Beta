import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

ASSISTANT_DIR = Path(__file__).resolve().parent.parent / "Assistant"
if str(ASSISTANT_DIR) not in sys.path:
    sys.path.insert(0, str(ASSISTANT_DIR))

from splash_screen import NoiraSplashScreen


def _app():
    return QApplication.instance() or QApplication([])


def test_splash_screen_stages_lerp_and_fade_out():
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    app = _app()
    splash = NoiraSplashScreen()
    assert splash.width() == 512
    assert splash.height() == 272
    assert splash.card.width() == 480
    assert splash.card.height() == 240
    assert splash.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground) is True
    assert splash.testAttribute(Qt.WidgetAttribute.WA_NoSystemBackground) is True
    assert len(splash._stage_widgets) == 4
    assert splash.title_lbl.text() == "NoiraLimai"
    assert splash.version_badge.text() == "v5.0"

    # Outer corners MUST be completely transparent (alpha == 0, zero black square corners)
    img = QImage(splash.size(), QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    p = QPainter(img)
    splash.render(p, QPoint(0, 0))
    p.end()
    for cx, cy in ((0, 0), (511, 0), (0, 271), (511, 271)):
        assert img.pixelColor(cx, cy).alpha() == 0, f"Non-transparent corner at ({cx},{cy})"

    import time

    splash.show()
    splash.set_stage(64, "Инициализация аудиодвижка NoiraMusic...", stage_index=2)
    for _ in range(20):
        splash._last_tick_t = time.perf_counter() - 0.016
        splash._on_tick()
    app.processEvents()
    assert splash._active_stage_idx == 2
    assert splash._display_pct > 50.0
    assert "%" in splash.pct_lbl.text()

    done_called = []
    splash.finish_and_fade_out(on_finished=lambda: done_called.append(True))
    assert splash._all_done is True
    assert splash._display_pct == 100.0
    assert splash._tick_timer.isActive() is False
    splash.close()
