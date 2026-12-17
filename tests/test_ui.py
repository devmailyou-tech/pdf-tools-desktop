"""Tests de fumée de l'interface (mode hors écran)."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QThreadPool  # noqa: E402

from pdf_tools.services.library import Library  # noqa: E402


@pytest.fixture(scope="module")
def app():
    from pdf_tools.ui.theme import STYLESHEET
    a = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    a.setStyleSheet(STYLESHEET)
    return a


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    from pdf_tools.ui.main_window import MainWindow
    monkeypatch.setenv("PDF_TOOLS_HOME", str(tmp_path / "home"))
    w = MainWindow(Library(tmp_path / "db.sqlite3"))
    w.show()
    yield w
    w.close()


def wait(app, condition, timeout=20.0):
    import time
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    return False


def test_navigation_and_library(app, window, sample_pdf):
    window.library.import_file(sample_pdf)
    window.library_page.refresh()
    assert window.library_page.model.rowCount() == 1
    for row in range(window.nav.count()):
        window.nav.setCurrentRow(row)
        app.processEvents()
    window.nav.setCurrentRow(0)
    window.library_page.search.setText("lorem")
    assert wait(app, lambda: window.library_page.model.rowCount() == 1)
    window.library_page.search.setText("introuvable-zz")
    assert wait(app, lambda: window.library_page.model.rowCount() == 0)


def test_viewer_opens_and_searches(app, window, sample_pdf):
    window.open_in_viewer(str(sample_pdf))
    viewer = window.viewer_page.tabs.currentWidget()
    assert viewer.doc.page_count == 5
    viewer.go(2)
    assert viewer.page_spin.value() == 3
    viewer.search_edit.setText("Lorem")
    viewer._search_or_next()
    assert len(viewer.hits) == 5 and viewer.search_info.text().endswith("/5")
    window.viewer_page.close_tab(0)


def test_tool_dialog_runs_tool(app, window, sample_pdf, tmp_path):
    from pdf_tools.core import registry
    from pdf_tools.ui.tool_dialog import ToolDialog

    import shutil
    other = tmp_path / "second.pdf"
    shutil.copy(sample_pdf, other)
    dialog = ToolDialog(registry.get("merge"), [sample_pdf, other], repo=window.library.repo)
    assert len(dialog.files()) == 2
    dialog.out_edit.setText(str(tmp_path / "sortie"))
    produced = []
    dialog.outputs_ready.connect(produced.extend)
    dialog.start()
    assert wait(app, lambda: bool(produced))
    QThreadPool.globalInstance().waitForDone(5000)
    assert produced[0].exists()
    assert window.library.repo.operations()[0]["status"] == "ok"


def test_every_tool_dialog_builds(app):
    from pdf_tools.core import registry
    from pdf_tools.ui.tool_dialog import ToolDialog

    for t in registry.all():
        d = ToolDialog(t, [])
        assert set(d.params()) == {p.name for p in t.params}
        d.deleteLater()


def test_closing_dialog_during_run_cancels_safely(app, window, tmp_path):
    """Échap pendant un traitement long : annulation propre, pas de plantage ni de thread orphelin."""
    import pymupdf
    from pdf_tools.core import registry
    from pdf_tools.ui.tool_dialog import ToolDialog

    d = pymupdf.open()
    for i in range(300):
        d.new_page().insert_text((72, 72), f"page {i}")
    big = tmp_path / "long.pdf"
    d.save(big)
    dialog = ToolDialog(registry.get("pdf_to_images"), [big], repo=window.library.repo)
    dialog.out_edit.setText(str(tmp_path / "sortie"))
    dialog.start()
    dialog.reject()                      # équivaut à la touche Échap
    assert wait(app, lambda: not dialog.is_running())
    QThreadPool.globalInstance().waitForDone(10000)
    app.processEvents()
    assert window.library.repo.operations()[0]["status"] in ("annulé", "ok")
    assert len(list((tmp_path / "sortie").rglob("*.png"))) < 300  # interrompu avant la fin


def test_batch_warnings_shown_in_dialog(app, window, sample_pdf, tmp_path):
    from pdf_tools.core import registry
    from pdf_tools.ui.tool_dialog import ToolDialog

    bad = tmp_path / "casse.pdf"
    bad.write_bytes(b"pas un pdf")
    dialog = ToolDialog(registry.get("compress"), [sample_pdf, bad], repo=window.library.repo)
    dialog.out_edit.setText(str(tmp_path / "sortie"))
    dialog.start()
    assert wait(app, lambda: not dialog.is_running())
    QThreadPool.globalInstance().waitForDone(5000)
    app.processEvents()
    assert "casse.pdf" in dialog.status.text() and "Terminé" in dialog.status.text()


def test_edit_after_save_opens_outputs_in_editor(app, window, sample_pdf, tmp_path, monkeypatch):
    from pdf_tools.core import registry
    from pdf_tools.ui import tool_dialog
    from pdf_tools.ui.external_editor import EDIT_AFTER_SAVE_SETTING

    opened = []
    monkeypatch.setattr(tool_dialog, "open_in_editor", lambda paths, repo: opened.extend(paths) or [])
    repo = window.library.repo
    dialog = tool_dialog.ToolDialog(registry.get("compress"), [sample_pdf], repo=repo)
    assert not dialog.edit_after.isChecked()
    dialog.edit_after.setChecked(True)
    assert repo.get_setting(EDIT_AFTER_SAVE_SETTING) is True   # choix mémorisé pour la prochaine fois
    dialog.out_edit.setText(str(tmp_path / "sortie"))
    dialog.start()
    assert wait(app, lambda: bool(opened))
    QThreadPool.globalInstance().waitForDone(5000)
    assert opened[0].exists() and opened[0].suffix == ".pdf"
    assert tool_dialog.ToolDialog(registry.get("compress"), [], repo=repo).edit_after.isChecked()


def test_external_editor_uses_chosen_program(app, window, sample_pdf, tmp_path, monkeypatch):
    from pdf_tools.ui import external_editor as ee

    repo = window.library.repo
    assert ee.configured_editor(repo) is None
    repo.set_setting(ee.EDITOR_SETTING, str(tmp_path / "absent.exe"))
    assert ee.configured_editor(repo) is None        # programme désinstallé : retour à l'application par défaut

    editor = tmp_path / "MonEditeur.exe"
    editor.write_bytes(b"")
    repo.set_setting(ee.EDITOR_SETTING, str(editor))
    assert ee.editor_label(repo) == "MonEditeur"
    calls = []
    monkeypatch.setattr(ee.QProcess, "startDetached", lambda prog, args: calls.append((prog, args)) or True)
    files = [sample_pdf] * (ee.MAX_OPEN + 3)
    assert ee.open_in_editor(files, repo) == []
    assert len(calls) == ee.MAX_OPEN and calls[0] == (str(editor), [str(sample_pdf)])

    monkeypatch.setattr(ee.QProcess, "startDetached", lambda prog, args: (False, 0))
    assert ee.open_in_editor([sample_pdf], repo) == [sample_pdf.name]


# --- Fenêtre d'outil et catalogue -----------------------------------------------------------------

def test_dialog_only_shows_useful_fields(app):
    from pdf_tools.core import registry
    from pdf_tools.ui.tool_dialog import ToolDialog

    dialog = ToolDialog(registry.get("split"), [])
    fields = {p.name: f for p, f in dialog.form._fields}
    assert not fields["every"].isHidden() and fields["ranges"].isHidden()
    dialog.form.editors["mode"].setCurrentText("Par plages")
    assert fields["every"].isHidden() and not fields["ranges"].isHidden()


def test_dialog_explains_what_is_missing_before_running(app, sample_pdf, tmp_path):
    from pdf_tools.core import registry
    from pdf_tools.ui.tool_dialog import ToolDialog

    dialog = ToolDialog(registry.get("remove_pages"), [])
    dialog.start()
    assert "Ajoutez un fichier" in dialog.status.text() and dialog.run_handle is None
    dialog._add_paths([tmp_path / "image.png"])
    assert "image.png" in dialog.status.text() and not dialog.files()
    dialog._add_paths([sample_pdf])
    dialog.start()
    assert "Pages à supprimer" in dialog.status.text() and dialog.run_handle is None


def test_result_opens_in_viewer(app, window, sample_pdf, tmp_path):
    from pdf_tools.core import registry
    from pdf_tools.ui.tool_dialog import ToolDialog

    dialog = ToolDialog(registry.get("reverse"), [sample_pdf], repo=window.library.repo, parent=window)
    dialog.open_requested.connect(window.open_in_viewer)
    dialog.out_edit.setText(str(tmp_path / "sortie"))
    dialog.start()
    assert wait(app, lambda: not dialog.is_running())
    assert not dialog.open_btn.isHidden() and dialog.status.property("kind") == "ok"
    dialog.open_btn.click()
    assert window.stack.currentWidget() is window.viewer_page


def test_tool_catalogue_search(app, window):
    page = window.tools_page
    for query, expected in (("decouper", "split"), ("MOT DE PASSE", "protect"), ("docx", "pdf_to_word")):
        page.search.setText(query)
        assert expected in [c.tool.id for c in page.visible_cards()]
    page.search.setText("zzzz")
    assert not page.visible_cards() and not page.empty.isHidden()
    page.search.clear()
    page.chips.buttons()[1].click()
    assert {c.tool.category for c in page.visible_cards()} == {"Organiser"}


def test_every_tool_has_its_own_icon(app):
    from pdf_tools.core import registry
    from pdf_tools.ui.icons import GLYPHS, TOOL_ICONS, TOOL_LABELS, tool_badge

    for tool in registry.all():
        assert tool.id in TOOL_LABELS or TOOL_ICONS[tool.id] in GLYPHS
        assert not tool_badge(tool.id, tool.category).isNull()
