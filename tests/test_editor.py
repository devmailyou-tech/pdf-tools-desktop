"""Éditeur intégré : application des éléments au PDF (cœur) et interface (souris, annulation, enregistrement)."""
import os

import pymupdf
import pytest
from PIL import Image

from pdf_tools.core.editor import ImageEdit, RectEdit, TextEdit, apply_edits
from pdf_tools.core.tool import ToolError

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def pdf(tmp_path):
    doc = pymupdf.open()
    doc.new_page()
    doc.new_page().set_rotation(90)
    path = tmp_path / "doc.pdf"
    doc.save(path)
    return path


@pytest.fixture
def png(tmp_path):
    path = tmp_path / "logo.png"
    Image.new("RGB", (40, 20), (0, 128, 255)).save(path)
    return path


def _visual_words(page):
    return [(pymupdf.Rect(w[:4]) * page.rotation_matrix, w[4]) for w in page.get_text("words")]


# --- Cœur ------------------------------------------------------------------------------------------
def test_text_image_and_rect_are_written_where_placed(pdf, png, tmp_path):
    out = apply_edits(pdf, tmp_path / "out.pdf", [
        TextEdit(0, 100, 100, "Bonjour €uro œuvre", 20, color="#FF0000", bold=True),
        ImageEdit(0, (300, 300, 380, 340), str(png)),
        RectEdit(0, (50, 500, 150, 550), fill="#00FF00"),
    ])
    doc = pymupdf.open(out)
    page = doc[0]
    assert page.get_text().strip() == "Bonjour €uro œuvre"   # caractères hors Latin-1 conservés
    rect, _ = _visual_words(page)[0]
    assert abs(rect.x0 - 100) < 3 and 95 <= rect.y0 <= 110
    assert page.get_image_rects(page.get_images()[0][0])[0] == pymupdf.Rect(300, 300, 380, 340)
    pix = page.get_pixmap(dpi=72)
    assert pix.pixel(100, 525) == (0, 255, 0)
    assert pix.pixel(340, 320) == (0, 128, 255)


def test_rotated_page_uses_visual_coordinates(pdf, tmp_path):
    out = apply_edits(pdf, tmp_path / "out.pdf", [TextEdit(1, 100, 100, "Tourne", 20)])
    page = pymupdf.open(out)[1]
    rect, word = _visual_words(page)[0]
    assert word == "Tourne" and abs(rect.x0 - 100) < 3 and 95 <= rect.y0 <= 110


def test_arabic_text_is_written(pdf, tmp_path):
    out = apply_edits(pdf, tmp_path / "out.pdf", [TextEdit(0, 100, 100, "مرحبا", 20)])
    assert pymupdf.open(out)[0].get_text().strip()


def test_overwrite_source_in_place(pdf):
    apply_edits(pdf, pdf, [TextEdit(0, 50, 50, "Sur place", 12)])
    assert "Sur place" in pymupdf.open(pdf)[0].get_text()
    assert [p.name for p in pdf.parent.iterdir() if p.suffix == ".pdf"] == ["doc.pdf"]  # pas de temporaire


def test_errors_leave_no_partial_file(pdf, tmp_path):
    with pytest.raises(ToolError, match="Page 5"):
        apply_edits(pdf, tmp_path / "x.pdf", [TextEdit(4, 0, 0, "x")])
    with pytest.raises(ToolError, match="introuvable"):
        apply_edits(pdf, tmp_path / "x.pdf", [ImageEdit(0, (0, 0, 10, 10), str(tmp_path / "absent.png"))])
    assert not list(tmp_path.glob("x.pdf")) and not list(tmp_path.glob("tmp*.pdf"))


def test_protected_against_modification_is_refused(tmp_path):
    doc = pymupdf.open()
    doc.new_page()
    path = tmp_path / "protege.pdf"
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="proprio", user_pw="",
             permissions=pymupdf.PDF_PERM_PRINT)
    with pytest.raises(ToolError, match="protégé contre la modification"):
        apply_edits(path, tmp_path / "out.pdf", [TextEdit(0, 10, 10, "x")])


# --- Interface -------------------------------------------------------------------------------------
QtWidgets = pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def app():
    from pdf_tools.ui.theme import STYLESHEET
    a = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    a.setStyleSheet(STYLESHEET)
    return a


@pytest.fixture
def editor(app, pdf):
    from pdf_tools.ui.editor import EditorPage
    page = EditorPage()
    page.resize(1100, 800)
    page.show()
    assert page.load(pdf)
    app.processEvents()
    yield page
    page.close_document()
    page.deleteLater()


def _click(app, canvas, scene_point):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    QTest.mouseClick(canvas.viewport(), Qt.LeftButton, pos=canvas.mapFromScene(scene_point))
    app.processEvents()


def _drag(app, canvas, a, b):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    vp = canvas.viewport()
    QTest.mousePress(vp, Qt.LeftButton, pos=canvas.mapFromScene(a))
    QTest.mouseMove(vp, canvas.mapFromScene(b))
    QTest.mouseRelease(vp, Qt.LeftButton, pos=canvas.mapFromScene(b))
    app.processEvents()


def test_click_types_text_and_save_as_copy(app, editor, pdf, tmp_path, monkeypatch):
    from PySide6.QtCore import QPointF
    from PySide6.QtTest import QTest
    from pdf_tools.ui import editor as ed

    editor.set_tool("text")
    _click(app, editor.canvas, QPointF(120, 150))
    items = editor.scenes[0].overlays()
    assert len(items) == 1 and items[0].is_editing() and editor.tool == "select"
    QTest.keyClicks(editor.canvas.viewport(), "Bonjour")   # remplace le texte d'exemple sélectionné
    assert items[0].toPlainText() == "Bonjour"
    assert editor.has_changes() and editor.title.text().startswith("●")

    target = tmp_path / "copie.pdf"
    monkeypatch.setattr(ed.QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), "PDF"))
    saved = []
    editor.saved.connect(saved.append)
    assert editor.save()                       # 1re fois : « Enregistrer sous » (l'original est préservé)
    assert saved == [str(target)] and editor.path == target and not editor.has_changes()
    assert "Bonjour" not in pymupdf.open(pdf)[0].get_text()
    words = _visual_words(pymupdf.open(target)[0])
    assert words[0][1] == "Bonjour" and abs(words[0][0].x0 - 120) < 4 and abs(words[0][0].y0 - 150) < 6

    editor.set_tool("mask")                    # 2e fois : « Enregistrer » écrase la copie, sans question
    _drag(app, editor.canvas, QPointF(110, 140), QPointF(300, 190))
    monkeypatch.setattr(ed.QFileDialog, "getSaveFileName", lambda *a, **k: pytest.fail("dialogue inattendu"))
    assert editor.save()
    assert pymupdf.open(target)[0].get_pixmap(dpi=72).pixel(150, 160) == (255, 255, 255)


def test_image_rect_undo_and_delete(app, editor, png, monkeypatch):
    from PySide6.QtCore import QPointF
    from pdf_tools.ui import editor as ed

    monkeypatch.setattr(ed.QFileDialog, "getOpenFileName", lambda *a, **k: (str(png), ""))
    editor.set_tool("image")
    _click(app, editor.canvas, QPointF(200, 200))
    editor.set_tool("rect")
    _drag(app, editor.canvas, QPointF(50, 400), QPointF(250, 500))
    kinds = [i.kind for i in editor.scenes[0].overlays()]
    assert kinds == ["image", "rect"]
    image = editor.scenes[0].overlays()[0]
    assert abs(image.rect().height() / image.rect().width() - 0.5) < 0.01   # proportions de l'image gardées

    editor.undo()                                    # annule le cadre
    assert [i.kind for i in editor.scenes[0].overlays()] == ["image"]
    editor.scenes[0].clearSelection()
    image.setSelected(True)
    editor.delete_selected()
    assert not editor.has_changes()
    editor.undo()                                    # annule la suppression
    assert editor.has_changes()
    edits = editor.edits()
    assert isinstance(edits[0], ImageEdit) and edits[0].rect[0] == pytest.approx(200, abs=1)


def test_style_applies_to_selected_text(app, editor):
    from PySide6.QtCore import QPointF
    editor.set_tool("text")
    _click(app, editor.canvas, QPointF(100, 100))
    editor.set_tool("select")                        # Échap : fin de saisie
    item = editor.scenes[0].overlays()[0]
    item.setSelected(True)
    editor.size.setValue(30)
    editor.bold.setChecked(True)
    edit = editor.edits()[0]
    assert edit.fontsize == 30 and edit.bold and edit.text == "Votre texte"


def test_saving_over_file_open_in_viewer(app, tmp_path, pdf, monkeypatch):
    """Windows verrouille un fichier ouvert : le lecteur doit le libérer avant que l'éditeur l'écrase."""
    from PySide6.QtCore import QPointF
    from pdf_tools.services.library import Library
    from pdf_tools.ui import editor as ed
    from pdf_tools.ui.main_window import MainWindow

    monkeypatch.setenv("PDF_TOOLS_HOME", str(tmp_path / "home"))
    w = MainWindow(Library(tmp_path / "db.sqlite3"))
    w.show()
    w.open_in_viewer(str(pdf))
    assert w.edit_in_editor(pdf) and w.stack.currentWidget() is w.editor_page
    w.editor_page.set_tool("text")
    _click(app, w.editor_page.canvas, QPointF(100, 100))
    monkeypatch.setattr(ed.QFileDialog, "getSaveFileName", lambda *a, **k: (str(pdf), "PDF"))
    assert w.editor_page.save_as()
    assert "Votre texte" in pymupdf.open(pdf)[0].get_text()
    assert w.viewer_page.current_path() == pdf             # rouvert dans le lecteur
    assert w.library.repo.get_by_path(str(pdf.resolve())) or w.library.repo.count() == 1
    w.close()
