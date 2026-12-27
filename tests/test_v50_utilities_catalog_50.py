import sys
from collections import Counter
from pathlib import Path

from PySide6.QtWidgets import QApplication

ASSISTANT_DIR = Path(__file__).resolve().parent.parent / "Assistant"
if str(ASSISTANT_DIR) not in sys.path:
    sys.path.insert(0, str(ASSISTANT_DIR))

from utilities_manager import UtilitiesManager
from utilities_view import UtilitiesView


def _app():
    return QApplication.instance() or QApplication([])


def test_utilities_catalog_has_50_unique_entries_and_exact_category_counts():
    _app()
    mgr = UtilitiesManager()
    assert len(mgr.catalog) == 50
    ids = [u.id for u in mgr.catalog]
    assert len(set(ids)) == 50

    counts = Counter(u.category for u in mgr.catalog)
    assert counts == {
        "Система": 9,
        "Диагностика": 8,
        "Сеть": 6,
        "Игры/GPU": 5,
        "Файлы": 5,
        "Звук/Медиа": 5,
        "Очистка": 4,
        "Диски": 4,
        "Безопасность": 4,
    }

    view = UtilitiesView(mgr, defer_refresh=True)
    assert len(view.cards) == 50
    chip_texts = [b.text() for b in view.filter_buttons]
    assert "Все (50)" in chip_texts
    assert "Система (9)" in chip_texts
    assert "Очистка (4)" in chip_texts
    assert "Безопасность (4)" in chip_texts

    view.search_edit.setText("Magpie")
    visible = [c for c in view.cards if not c.isHidden()]
    assert len(visible) == 1
    assert visible[0].util.id == "magpie"
    view.close()
