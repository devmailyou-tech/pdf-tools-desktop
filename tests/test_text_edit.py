"""Modification du texte existant : extraction, remplacement réel dans le PDF, clic + saisie dans l'éditeur."""
import os
from dataclasses import replace

import pymupdf
import pytest

from pdf_tools.core.editor import (
    RectEdit, RemoveText, TextEdit, TextRun, apply_edits, page_without_lines, text_lines,
)
from pdf_tools.core.fonts import FONT_FAMILIES, available_families, match_font
from pdf_tools.core.tool import ToolError

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

LINK = "https://example.org/"


@pytest.fixture
def pdf(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.draw_rect((0, 0, 595, 80), fill=(0.1, 0.2, 0.5), color=None)
    page.insert_text((50, 50), "Titre blanc", fontsize=20, fontname="hebo", color=(1, 1, 1))
    for i in range(4):  # lignes serrées : leurs cadres se chevauchent
        page.insert_text((50, 120 + i * 10), f"Ligne {i} gjpq", fontsize=11)
    page.insert_text((50, 200), "Nom :", fontsize=12, fontname="hebo")
    page.insert_text((86, 200), "Dupont", fontsize=12)
    page.insert_text((50, 300), "Couche OCR invisible", fontsize=11, render_mode=3)
    page.insert_text((300, 400), "vertical", fontsize=11, rotate=90)
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(45, 110, 200, 125), "uri": LINK})
    page.add_freetext_annot((300, 500, 400, 540), "annotation")
    rotated = doc.new_page()
    rotated.set_rotation(90)
    rotated.insert_text(pymupdf.Point(100, 150) * rotated.derotation_matrix, "Pivot", fontsize=14, rotate=90)
    path = tmp_path / "source.pdf"
    doc.save(path)
    return path


def _lines(path, page=0):
    with pymupdf.open(path) as doc:
        return {line.text: line for line in text_lines(doc[page])}


def _replace(line, text, page=0):
    run = line.runs[0]
    return [RemoveText(page, (line,)),
            TextEdit(page, line.rect[0], line.rect[1], text, run.fontsize, run.family, run.color, run.bold,
                     run.italic, baselines=(line.baseline,))]


# --- Cœur ------------------------------------------------------------------------------------------
def test_lines_expose_style_and_skip_what_cannot_be_edited(pdf):
    lines = _lines(pdf)
    title = lines["Titre blanc"].runs[0]
    assert (title.fontsize, title.family, title.color, title.bold) == (20, "Sans serif", "#ffffff", True)
    mixed = next(line for text, line in lines.items() if text.startswith("Nom"))
    assert [r.bold for r in mixed.runs if r.text.strip()] == [True, False]
    assert not {"Couche OCR invisible", "vertical", "annotation"} & set(lines)


def test_replacing_a_line_keeps_background_neighbours_and_links(pdf, tmp_path):
    lines = _lines(pdf)
    out = apply_edits(pdf, tmp_path / "out.pdf",
                      _replace(lines["Ligne 1 gjpq"], "Montant à payer : 12 €") + _replace(lines["Titre blanc"], "Neuf"))
    page = pymupdf.open(out)[0]
    text = page.get_text()
    assert "Ligne 1" not in text and "Titre" not in text
    assert all(f"Ligne {i} gjpq" in text for i in (0, 2, 3))
    assert page.search_for("Montant à payer : 12 €")
    assert page.get_pixmap(dpi=72).pixel(300, 45) == (25, 51, 127)        # bandeau bleu intact
    assert [link["uri"] for link in page.get_links()] == [LINK]
    new = _lines(out)
    assert new["Neuf"].baseline == pytest.approx(50, abs=0.2) and new["Neuf"].rect[0] == pytest.approx(50, abs=0.2)
    assert new["Neuf"].runs[0].color == "#ffffff" and new["Neuf"].runs[0].bold


@pytest.mark.skipif(available_families() == tuple(FONT_FAMILIES), reason="polices Windows absentes")
def test_system_font_is_kept_small_and_searchable(pdf, tmp_path):
    out = apply_edits(pdf, tmp_path / "a.pdf", [TextEdit(0, 60, 600, "petit-texte fixe", 12, "Calibri", bold=True)])
    assert out.stat().st_size - pdf.stat().st_size < 30_000               # seuls les caractères utiles
    line = _lines(out)["petit-texte fixe"]                                # ni ligature, ni espace insécable
    assert line.runs[0].family == "Calibri" and line.runs[0].bold
    # La police déjà réduite ne doit pas être réutilisée : les nouveaux caractères y manqueraient.
    again = apply_edits(out, tmp_path / "b.pdf", _replace(line, "WXYZ 789"))
    assert "WXYZ 789" in _lines(again)


def test_rotated_page_replacement_stays_in_place(pdf, tmp_path):
    line = _lines(pdf, 1)["Pivot"]
    assert line.baseline == pytest.approx(150, abs=0.2)
    out = apply_edits(pdf, tmp_path / "out.pdf", _replace(line, "Tourne", page=1))
    new = _lines(out, 1)
    assert set(new) == {"Tourne"}
    assert new["Tourne"].baseline == pytest.approx(150, abs=0.2) and new["Tourne"].rect[0] == pytest.approx(100, abs=0.5)


def test_fallback_scripts_use_the_requested_baseline(pdf, tmp_path):
    out = apply_edits(pdf, tmp_path / "out.pdf", [TextEdit(0, 60, 590, "مرحبا", 16, baselines=(600.0,))])
    origins = [s["origin"][1] for b in pymupdf.open(out)[0].get_text("dict")["blocks"] for ln in b.get("lines", ())
               for s in ln["spans"] if s["origin"][1] > 560]
    assert origins and origins[0] == pytest.approx(600, abs=0.5)


def test_text_at_page_bottom_is_not_dropped(pdf, tmp_path):
    out = apply_edits(pdf, tmp_path / "out.pdf", [TextEdit(0, 50, 825, "Bas de page مرحبا", 14)])
    assert "Bas" in pymupdf.open(out)[0].get_text()


def test_pending_redactions_are_never_applied_by_accident(pdf, tmp_path):
    line = _lines(pdf)["Ligne 1 gjpq"]
    doc = pymupdf.open(pdf)
    doc[0].add_redact_annot((40, 180, 200, 210))
    path = tmp_path / "attente.pdf"
    doc.save(path)
    assert _lines(path) == {}
    with pytest.raises(ToolError, match="caviardages"):
        apply_edits(path, tmp_path / "x.pdf", _replace(line, "x"))


def test_removal_does_not_depend_on_edit_order(pdf, tmp_path):
    line = _lines(pdf)["Ligne 1 gjpq"]
    remove, write = _replace(line, "Remplacement")
    out = apply_edits(pdf, tmp_path / "out.pdf", [write, RectEdit(0, (400, 700, 420, 720)), remove])
    assert "Remplacement" in pymupdf.open(out)[0].get_text()


def test_unreadable_ligature_is_shown_as_question_mark(tmp_path):
    """Ligature sans équivalent texte (« ti » en Calibri) : la ligne reste modifiable, et signalée."""
    path = tmp_path / "ligature.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_font(fontname="F0", fontbuffer=pymupdf.Font("helv").buffer)
    page.insert_text((50, 100), "Designation", fontname="F0")
    xref = page.get_fonts()[0][0]
    table = int(doc.xref_get_key(xref, "ToUnicode")[1].split()[0])
    gid = pymupdf.Font("helv").has_glyph(ord("g"))
    cmap = doc.xref_stream(table).decode()
    doc.update_stream(table, _without_glyph(cmap, gid).encode())
    doc.save(path)
    line, = _lines(path).values()
    assert line.incomplete and line.text == "Desi?nation"


def _without_glyph(cmap, gid):
    """Table de caractères réécrite glyphe par glyphe, sans `gid`."""
    import re
    pairs = []
    for a, b, u in re.findall(r"^<(\w{4})> <(\w{4})> <(\w{4})>$", cmap, re.M):
        pairs += [(g, int(u, 16) + g - int(a, 16)) for g in range(int(a, 16), int(b, 16) + 1)]
    pairs += [(int(g, 16), int(u, 16)) for g, u in re.findall(r"^<(\w{4})> <(\w{4})>$", cmap, re.M) if g != "0000"]
    head = cmap[:cmap.index("endcodespacerange")] + "endcodespacerange\n"
    rows = [f"<{g:04x}> <{u:04x}>" for g, u in pairs if g != gid and u < 0x250]
    body = "".join(f"{len(rows[i:i + 100])} beginbfchar\n" + "\n".join(rows[i:i + 100]) + "\nendbfchar\n"
                   for i in range(0, len(rows), 100))
    return head + body + "endcmap\nCMapName currentdict /CMap defineresource pop\nend end"


def test_preview_copy_leaves_document_untouched(pdf):
    with pymupdf.open(pdf) as doc:
        line = next(ln for ln in text_lines(doc[0]) if ln.text == "Titre blanc")
        with page_without_lines(doc, 0, (line,)) as copy:
            assert "Titre" not in copy[0].get_text()
        assert "Titre" in doc[0].get_text()


@pytest.mark.parametrize("name, flags, expected", [
    ("ABCDEF+ArialMT", 0, ("Sans serif", False, False)),
    ("Helvetica-BoldOblique", 0, ("Sans serif", True, True)),
    ("TimesNewRomanPS-ItalicMT", 4, ("Serif", False, True)),
    ("CourierNewPSMT", 8, ("Machine à écrire", False, False)),
    ("PoliceInconnue", 4, ("Serif", False, False)),
    ("PoliceInconnue-Bold", 0, ("Sans serif", True, False)),
])
def test_match_font(name, flags, expected):
    assert match_font(name, flags) == expected


# --- Interface -------------------------------------------------------------------------------------
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402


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
    page.resize(1200, 900)
    page.show()
    page.activateWindow()
    assert page.load(pdf)
    app.processEvents()
    yield page
    page.close_document()
    page.deleteLater()


def _line(editor, start):
    return next(ln for ln in editor.canvas.scene().lines if ln.text.startswith(start))


def _point(editor, start):
    x0, y0, x1, y1 = _line(editor, start).rect
    return editor.canvas.mapFromScene((x0 + x1) / 2, (y0 + y1) / 2)


def _click(app, editor, start):
    point = _point(editor, start)
    QTest.mouseClick(editor.canvas.viewport(), Qt.LeftButton, pos=point)
    app.processEvents()
    return editor.canvas.scene().overlays()


def _type(editor, text):
    QTest.keyClicks(editor.canvas.viewport(), text)


def _key(editor, key, modifier=Qt.NoModifier):
    QTest.keyClick(editor.canvas.viewport(), key, modifier)


def _save(editor, target, monkeypatch):
    from pdf_tools.ui import editor as ed
    monkeypatch.setattr(ed.QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), "PDF"))
    assert editor.save()
    return target


def test_click_on_existing_text_edits_it(app, editor, tmp_path, monkeypatch):
    item, = _click(app, editor, "Titre blanc")
    assert item.is_editing() and item.toPlainText() == "Titre blanc"
    assert editor.size.value() == 20 and editor.bold.isChecked() and editor.color == "#ffffff"
    assert not editor.has_changes()                                       # ouvrir n'est pas modifier
    _key(editor, Qt.Key_End)
    _type(editor, " et bleu")
    assert editor.has_changes()
    out = _save(editor, tmp_path / "out.pdf", monkeypatch)
    lines = _lines(out)
    assert "Titre blanc et bleu" in lines and "Titre blanc" not in lines
    assert lines["Titre blanc et bleu"].baseline == pytest.approx(50, abs=0.3)
    assert not editor.has_changes() and len(editor.canvas.scene().lines) == len(lines)


def test_click_at_the_very_edge_keeps_the_text_selected(app, editor):
    """Police de remplacement plus étroite que l'originale : le clic au bout de la ligne doit quand même agir."""
    line = _line(editor, "Titre blanc")
    wide = replace(line, rect=(*line.rect[:2], line.rect[2] + 60, line.rect[3]))
    editor.canvas.scene().lines = [wide]
    QTest.mouseClick(editor.canvas.viewport(), Qt.LeftButton,
                     pos=editor.canvas.mapFromScene(wide.rect[2] - 2, (wide.rect[1] + wide.rect[3]) / 2))
    app.processEvents()
    item, = editor.canvas.scene().overlays()
    assert item.is_editing() and item.isSelected()
    editor.bold.setChecked(False)
    assert not any(r.bold for r in item.runs())


def test_opening_then_leaving_changes_nothing(app, editor):
    _click(app, editor, "Ligne 2")
    _click(app, editor, "Ligne 0")
    assert len(editor.canvas.scene().overlays()) == 1                     # la première a retrouvé sa place
    _key(editor, Qt.Key_Escape)
    editor.canvas.scene().clearSelection()
    app.processEvents()
    assert editor.canvas.scene().overlays() == [] and editor.canvas.scene().removed == frozenset()
    assert editor.edits() == [] and not editor.undo_btn.isEnabled()


def test_style_applies_to_selected_words_only(app, editor, tmp_path, monkeypatch):
    item, = _click(app, editor, "Nom")
    cursor = item.textCursor()
    start = item.toPlainText().index("Dupont")
    cursor.setPosition(start)
    cursor.setPosition(start + 3, QTextCursor.KeepAnchor)
    item.setTextCursor(cursor)
    editor.sync_style()
    assert not editor.bold.isChecked()
    QTest.mouseClick(editor.italic, Qt.LeftButton)                        # la sélection survit au clic dans la barre
    assert item.is_editing() and item.textCursor().selectedText() == "Dup"
    editor.size.setFocus()
    app.processEvents()
    assert item.is_editing()
    editor.size.setValue(18)
    out = _save(editor, tmp_path / "out.pdf", monkeypatch)
    runs = next(ln for t, ln in _lines(out).items() if t.startswith("Nom")).runs
    styled = {r.text.strip(): (r.fontsize, r.bold, r.italic) for r in runs if r.text.strip()}
    assert styled == {"Nom :": (12, True, False), "Dup": (18, False, True), "ont": (12, False, False)}


def test_delete_undo_redo_of_existing_text(app, editor, tmp_path, monkeypatch):
    _click(app, editor, "Ligne 1")
    _key(editor, Qt.Key_Delete)                                           # pendant la saisie : efface un caractère
    assert len(editor.canvas.scene().overlays()) == 1
    _key(editor, Qt.Key_Escape)
    editor.undo()
    assert not editor.has_changes()
    _click(app, editor, "Ligne 1")
    _key(editor, Qt.Key_Escape)
    _key(editor, Qt.Key_Delete)                                           # sélectionné : efface la ligne
    assert editor.has_changes() and editor.canvas.scene().overlays() == []
    editor.undo()
    assert not editor.has_changes() and editor.redo_btn.isEnabled()
    editor.redo()
    out = _save(editor, tmp_path / "out.pdf", monkeypatch)
    assert "Ligne 1 gjpq" not in _lines(out) and "Ligne 2 gjpq" in _lines(out)


def test_clearing_text_removes_it_and_undo_restores(app, editor):
    _click(app, editor, "Ligne 3")
    _key(editor, Qt.Key_A, Qt.ControlModifier)
    _key(editor, Qt.Key_Backspace)
    _key(editor, Qt.Key_Escape)
    app.processEvents()
    edits = editor.edits()
    assert len(edits) == 1 and edits[0].lines[0].text == "Ligne 3 gjpq"
    editor.undo()
    assert editor.edits() == []


def test_drag_moves_existing_text_and_undo(app, editor):
    start = _point(editor, "Ligne 3")
    vp = editor.canvas.viewport()
    QTest.mousePress(vp, Qt.LeftButton, pos=start)
    for step in (20, 60, 100):
        QTest.mouseMove(vp, start + QPoint(step, step))
    QTest.mouseRelease(vp, Qt.LeftButton, pos=start + QPoint(100, 100))
    app.processEvents()
    item, = editor.canvas.scene().overlays()
    assert not item.is_editing() and item.pos().x() > 80 and editor.has_changes()
    editor.undo()
    assert not editor.has_changes()


def test_multiline_and_plain_paste(app, editor, tmp_path, monkeypatch):
    _click(app, editor, "Nom")
    _key(editor, Qt.Key_End)
    _key(editor, Qt.Key_Return)
    QGuiApplication.clipboard().setText("collé\nencore")
    _key(editor, Qt.Key_V, Qt.ControlModifier)
    out = _save(editor, tmp_path / "out.pdf", monkeypatch)
    lines = _lines(out)
    assert lines["encore"].baseline - lines["collé"].baseline == pytest.approx(12 * 1.2, abs=0.5)


def test_preview_width_matches_written_pdf(app, editor, tmp_path, monkeypatch):
    if available_families() == tuple(FONT_FAMILIES) or QGuiApplication.platformName() == "offscreen":
        pytest.skip("nécessite les polices Windows")
    item, = _click(app, editor, "Ligne 0")
    item.set_runs((TextRun("AVATAR, Société à 1 250,00 € de plus", 13.5, "Calibri"),))
    width = item.boundingRect().width() * item.scale()
    out = _save(editor, tmp_path / "out.pdf", monkeypatch)
    x0, _, x1, _ = next(ln for t, ln in _lines(out).items() if t.startswith("AVATAR")).rect
    assert x1 - x0 == pytest.approx(width, abs=1)


# --- Adaptation à la taille de la fenêtre -----------------------------------------------------------
@pytest.mark.parametrize("width", [640, 900, 1200])
def test_window_fits_requested_width(app, tmp_path, pdf, monkeypatch, width):
    from pdf_tools.services.library import Library
    from pdf_tools.ui.main_window import MainWindow

    monkeypatch.setenv("PDF_TOOLS_HOME", str(tmp_path / "home"))
    w = MainWindow(Library(tmp_path / "db.sqlite3"))
    w.library.import_file(pdf)
    w.show()
    w.open_in_viewer(str(pdf))
    w.edit_in_editor(pdf)
    w.resize(width, 560)
    for row in range(w.nav.count()):
        w.nav.setCurrentRow(row)
        app.processEvents()
        assert (w.width(), w.height()) == (width, 560)
        page = w.stack.currentWidget()
        overflow = [c for c in page.findChildren(QtWidgets.QAbstractButton) if c.isVisible()
                    and type(c).__name__ in ("QPushButton", "QToolButton") and c.parent() is not None
                    and c.mapTo(page, QPoint(c.width(), 0)).x() > page.width()]
        assert not overflow, [c.toolTip() or c.text() for c in overflow]
    if width < 1000:                                  # barre latérale réduite : les libellés deviennent des infobulles
        assert w.nav.item(0).text() == "" and w.nav.item(0).toolTip() == "Bibliothèque"
    w.close()
