"""Langues de l'interface (français, anglais, arabe) et menu latéral repliable."""
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import Qt, QThreadPool  # noqa: E402

from pdf_tools import i18n  # noqa: E402
from pdf_tools.i18n import tr  # noqa: E402
from pdf_tools.services.library import Library  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "packaging"))
import i18n_keys  # noqa: E402


@pytest.fixture(autouse=True)
def french_afterwards():
    yield
    from pdf_tools.ui.app import apply_language
    apply_language("fr")


@pytest.fixture(scope="module")
def app():
    from pdf_tools.ui.theme import STYLESHEET
    a = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    a.setStyleSheet(STYLESHEET)
    return a


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    from pdf_tools.ui import main_window
    monkeypatch.setenv("PDF_TOOLS_HOME", str(tmp_path / "home"))
    w = main_window.MainWindow(Library(tmp_path / "db.sqlite3"))
    w.resize(1300, 800)
    w.show()
    yield w
    for other in list(main_window._windows):
        other.close()
        main_window._windows.remove(other)
    w.close()


@pytest.mark.parametrize("code", ["en", "ar"])
def test_every_text_is_translated_with_the_same_fields(code):
    missing, unused, bad = i18n_keys.check(code)
    assert not missing, f"textes sans traduction : {missing[:10]}"
    assert not bad, f"champs {{…}} différents : {bad}"
    assert not unused, f"traductions inutilisées : {unused[:10]}"


def test_tr_translates_fills_fields_and_falls_back():
    assert tr("Fichier introuvable : {path}", path="a.pdf") == "Fichier introuvable : a.pdf"
    i18n.set_language("en")
    assert tr("Fichier introuvable : {path}", path="a.pdf") == "File not found: a.pdf"
    assert tr("texte sans traduction") == "texte sans traduction"
    i18n.set_language("ar")
    assert i18n.is_right_to_left() and tr("Annuler") == "إلغاء"
    assert i18n.set_language("xx") == "fr"


def test_saved_language_wins_over_system(tmp_path, monkeypatch):
    monkeypatch.setenv("PDF_TOOLS_HOME", str(tmp_path))
    assert i18n.preferred_language("en_US") == "en"
    assert i18n.preferred_language("de_DE") == "fr"
    i18n.save_language("ar")
    assert i18n.preferred_language("en_US") == "ar"


def test_switching_language_rebuilds_the_window(app, window, sample_pdf):
    from pdf_tools.ui import main_window
    window.open_in_viewer(str(sample_pdf))
    window.change_language("ar")
    new = main_window._windows[-1]
    assert new is not window and new.isVisible() and not window.isVisible()
    assert app.layoutDirection() == Qt.RightToLeft
    assert new.nav.item(0).text() == "المكتبة"
    assert new.viewer_page.tabs.count() == 1            # le document ouvert l'est toujours
    assert i18n.saved_language() == "ar"
    menus = [a.text() for a in new.menuBar().actions()]
    assert "&ملف" in menus and "&عرض" in menus
    new.change_language("en")
    latest = main_window._windows[-1]
    assert app.layoutDirection() == Qt.LeftToRight and latest.nav.item(0).text() == "Library"


def test_tool_dialog_shows_translated_choices_but_runs_with_internal_values(app, window, sample_pdf, tmp_path):
    from pdf_tools.core import registry
    from pdf_tools.ui.tool_dialog import ToolDialog
    from pdf_tools.ui.app import apply_language

    apply_language("ar")
    dialog = ToolDialog(registry.get("rotate"), [sample_pdf], repo=window.library.repo)
    combo = dialog.form.editors["angle"]
    assert dialog.windowTitle() == "تدوير الصفحات"
    combo.setCurrentIndex(combo.findData("180"))
    assert dialog.params()["angle"] == "180"
    compress = ToolDialog(registry.get("compress"), [sample_pdf], repo=window.library.repo)
    level = compress.form.editors["level"]
    assert level.currentText() == "موصى به" and compress.params()["level"] == "Recommandée"
    compress.out_edit.setText(str(tmp_path / "sortie"))
    compress.start()
    from tests.test_ui import wait
    assert wait(app, lambda: not compress.is_running())
    QThreadPool.globalInstance().waitForDone(5000)
    app.processEvents()
    assert compress.status.property("kind") == "ok" and "تم" in compress.status.text()


def test_tool_errors_are_translated():
    from pdf_tools.core import ToolError, registry
    i18n.set_language("en")
    with pytest.raises(ToolError, match="File not found"):
        registry.get("rotate").run(["absent.pdf"], ".", {})


def test_tool_search_matches_french_and_displayed_language(app, tmp_path, monkeypatch):
    from pdf_tools.ui.app import apply_language
    from pdf_tools.ui.tools_page import ToolsPage

    apply_language("en")
    page = ToolsPage()
    for query in ("merge", "fusionner", "password"):
        page.search.setText(query)
        assert page.visible_cards(), query


def test_sidebar_toggle_is_remembered(app, window):
    from pdf_tools.ui.main_window import SIDEBAR_COLLAPSED, SIDEBAR_SETTING, SIDEBAR_WIDTH
    assert not window.sidebar_collapsed() and window.sidebar.width() == SIDEBAR_WIDTH
    window.menu_btn.click()
    assert window.sidebar_collapsed() and window.sidebar.width() == SIDEBAR_COLLAPSED
    assert window.nav.item(0).text() == "" and window.nav.item(0).toolTip() == "Bibliothèque"
    assert window.collapse_action.isChecked()
    assert window.library.repo.get_setting(SIDEBAR_SETTING) is True
    window.collapse_action.trigger()                       # Affichage › Réduire le menu (Ctrl+B)
    assert not window.sidebar_collapsed() and window.nav.item(0).text() == "Bibliothèque"


def test_narrow_window_collapses_menu_and_toggle_unfolds_it(app, window):
    window.resize(700, 600)
    app.processEvents()
    assert window.sidebar_collapsed()
    window.toggle_sidebar()
    assert not window.sidebar_collapsed()
    window.resize(1300, 800)                               # assez large : la préférence enregistrée revient
    app.processEvents()
    assert not window.sidebar_collapsed()
