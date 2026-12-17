"""Non-régression : contenu réellement produit par les outils, au-delà de « le fichier existe »."""
import pymupdf
import pytest
from PIL import Image

from pdf_tools.core import registry, windows
from pdf_tools.core.fonts import font_file
from pdf_tools.core.tool import ToolContext, ToolError, safe_filename
from pdf_tools.core.tools import convert, extract
from pdf_tools.core.tools.convert import _cell, find_soffice, read_text
from pdf_tools.core.tools.extract import tessdata_dir


def run(tool_id, inputs, out, **params):
    return registry.get(tool_id).run(inputs, out, params)


@pytest.fixture
def out(tmp_path):
    return tmp_path / "out"


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / "photo.jpg"
    Image.effect_noise((800, 600), 60).convert("RGB").save(path, quality=88)
    return path


def make_pdf(path, text="Bonjour", size=(595, 842), **kw):
    with pymupdf.open() as doc:
        doc.new_page(width=size[0], height=size[1]).insert_text((72, 72), text, **kw)
        doc.save(path)
    return path


def text_of(path, page=0):
    with pymupdf.open(path) as doc:
        return doc[page].get_text()


# --- Noms et messages -------------------------------------------------------------------------------

def test_output_names_keep_dots_and_replace_forbidden_characters():
    assert safe_filename("rapport.v2") == "rapport.v2"
    assert safe_filename("Facture 01/2026: A") == "Facture 01-2026- A"
    assert safe_filename("NUL") == "_NUL" and safe_filename(" .. ") == ""


def test_merge_name_and_bookmarks(tmp_path, out):
    files = []
    for name in "ab":
        with pymupdf.open() as doc:
            doc.new_page()
            doc.new_page()
            doc.set_toc([[1, f"Chapitre {name}", 2]])
            doc.save(tmp_path / f"{name}.pdf")
        files.append(tmp_path / f"{name}.pdf")
    [merged] = run("merge", files, out, output_name="rapport.v2.pdf")
    assert merged.name == "rapport.v2.pdf"
    with pymupdf.open(merged) as doc:
        assert doc.get_toc() == [[1, "Chapitre a", 2], [1, "Chapitre b", 4]]


def test_last_message_of_tool_is_kept(sample_pdf, out):
    messages = []
    ctx = ToolContext(out, progress=lambda f, m="": messages.append(m))
    registry.get("compress").run([sample_pdf], out, {}, ctx)
    last = [m for m in messages if m][-1]
    assert "Ko" in last or "déjà optimisé" in last


# --- Texte ------------------------------------------------------------------------------------------

@pytest.mark.skipif(not font_file("Sans serif"), reason="polices Windows absentes")
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_unicode_text_is_written(tmp_path, out, rotation):
    src = make_pdf(tmp_path / "a.pdf")
    [src] = run("rotate", [src], out, angle=str(rotation)) if rotation else [src]
    [pdf] = run("add_text", [src], out, text="12 € – cœur l’été\nПривет", position="Bas droite")
    assert "12 € – cœur l’été" in text_of(pdf) and "Привет" in text_of(pdf)
    with pymupdf.open(pdf) as doc:
        box = doc[0].search_for("Привет")[0] * doc[0].rotation_matrix
        assert doc[0].rect.contains(box.normalize())


def test_arabic_text_is_drawn(tmp_path, out):
    src = make_pdf(tmp_path / "a.pdf")
    [pdf] = run("add_text", [src], out, text="مرحبا", position="Centre", fontsize=40)
    with pymupdf.open(pdf) as doc:
        pix = doc[0].get_pixmap(clip=pymupdf.Rect(200, 380, 400, 460), colorspace=pymupdf.csGRAY)
        assert min(pix.samples) < 100


def test_long_watermark_fits_in_page(tmp_path, out):
    [pdf] = run("watermark", [make_pdf(tmp_path / "a.pdf", " ")], out, text="DOCUMENT STRICTEMENT CONFIDENTIEL", opacity=1)
    with pymupdf.open(pdf) as doc:
        chars = [c["origin"] for b in doc[0].get_text("rawdict")["blocks"] for line in b.get("lines", ())
                 for s in line["spans"] if s["size"] > 12 for c in s["chars"]]
        assert len(chars) >= 30 and all(0 < x < 595 and 0 < y < 842 for x, y in chars)


def test_redaction_replacement_accepts_any_character(tmp_path, out):
    [pdf] = run("redact", [make_pdf(tmp_path / "a.pdf", "Salaire 3000 net", fontsize=20)], out, terms="3000", replacement="… €")
    assert "3000" not in text_of(pdf) and "€" in text_of(pdf)


def test_second_crop_starts_from_current_frame(tmp_path, out):
    with pymupdf.open() as doc:
        page = doc.new_page(width=600, height=800)
        page.set_mediabox(pymupdf.Rect(20, 30, 620, 830))
        page.insert_text((200, 300), "REPERE")
        before = page.get_text("dict")["blocks"][0]["lines"][0]["spans"][0]["origin"]
        doc.save(tmp_path / "c.pdf")
    [once] = run("crop", [tmp_path / "c.pdf"], out, top=10, left=20, right=0, bottom=0)
    [twice] = run("crop", [once], out, top=10, left=5, right=5, bottom=5)
    with pymupdf.open(twice) as doc:
        after = doc[0].get_text("dict")["blocks"][0]["lines"][0]["spans"][0]["origin"]
    mm = 72 / 25.4
    assert before[0] - after[0] == pytest.approx(25 * mm, abs=.5)
    assert before[1] - after[1] == pytest.approx(20 * mm, abs=.5)


# --- Images -----------------------------------------------------------------------------------------

def test_jpeg_is_embedded_untouched(photo, out):
    [pdf] = run("images_to_pdf", [photo], out)
    with pymupdf.open(pdf) as doc:
        assert doc.extract_image(doc[0].get_images()[0][0])["image"] == photo.read_bytes()


def test_phone_photo_is_upright(tmp_path, out):
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (400, 300), "red").save(tmp_path / "tel.jpg", exif=exif)
    [pdf] = run("images_to_pdf", [tmp_path / "tel.jpg"], out)
    with pymupdf.open(pdf) as doc:
        assert doc[0].rect.height > doc[0].rect.width


def test_webp_and_multipage_tiff(tmp_path, out):
    frame = Image.new("RGB", (100, 80), "blue")
    frame.save(tmp_path / "a.webp")
    frame.save(tmp_path / "b.tiff", save_all=True, append_images=[frame, frame])
    [pdf] = run("images_to_pdf", [tmp_path / "a.webp", tmp_path / "b.tiff"], out)
    with pymupdf.open(pdf) as doc:
        assert doc.page_count == 4


def test_image_opacity_keeps_transparent_corners(tmp_path, out):
    image = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    image.paste((255, 0, 0, 255), (25, 25, 75, 75))
    image.save(tmp_path / "logo.png")
    [pdf] = run("add_image", [make_pdf(tmp_path / "a.pdf")], out, image=str(tmp_path / "logo.png"),
                position="Centre", width=200, opacity=.5)
    with pymupdf.open(pdf) as doc:
        pix = doc[0].get_pixmap()
        assert pix.pixel(297, 421)[1] in range(120, 135) and pix.pixel(205, 330) == (255, 255, 255)


# --- Conversions ------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, value", [
    ("12", 12), ("0,5", 0.5), ("1 250,50", 1250.5), ("1 250", 1250), ("1,234.56", 1234.56), ("1.234,56", 1234.56),
    ("−3,20", -3.2), ("00123", "00123"), ("06 12 34 56 78", "06 12 34 56 78"), ("nan", "nan"), ("1e5", "1e5"),
    ("1 2 3", "1 2 3"), ("1234567890123456", "1234567890123456"), ("=1+1", "=1+1"), ("\x01a", "a"), ("", ""),
])
def test_excel_cells(text, value):
    assert _cell(text)[0] == value


def test_text_looking_like_a_formula_stays_text(tmp_path):
    from openpyxl import load_workbook

    convert.write_xlsx(tmp_path / "a.xlsx", [("T", [["A"], ["=1+1"]])])
    assert load_workbook(tmp_path / "a.xlsx")["T"]["A2"].data_type == "s"


def test_powerpoint_does_not_stretch_pages(tmp_path, out):
    from pptx import Presentation

    with pymupdf.open() as doc:
        doc.new_page(width=595, height=842)
        doc.new_page(width=842, height=595)
        doc.save(tmp_path / "a.pdf")
    [pptx] = run("pdf_to_powerpoint", [tmp_path / "a.pdf"], out, dpi=72)
    shape = Presentation(str(pptx)).slides[1].shapes[0]
    assert shape.width / shape.height == pytest.approx(842 / 595, rel=.01)


def test_html_declared_encoding(tmp_path, out):
    page = tmp_path / "p.html"
    page.write_bytes("<meta charset='windows-1252'><p>Été à 5 €</p>".encode("cp1252"))
    assert "Été à 5 €" in text_of(run("html_to_pdf", [page], out)[0])


def test_read_text_falls_back_to_windows_encoding(tmp_path):
    (tmp_path / "a.csv").write_bytes("Éléonore".encode("cp1252"))
    (tmp_path / "b.csv").write_bytes("Éléonore".encode("utf-16"))
    assert read_text(tmp_path / "a.csv") == read_text(tmp_path / "b.csv") == "Éléonore"


def test_word_warns_about_sideways_pages(tmp_path, out):
    [pdf] = run("rotate", [make_pdf(tmp_path / "a.pdf")], out, angle="90")
    ctx = ToolContext(out)
    registry.get("pdf_to_word").run([pdf], out, {}, ctx)
    assert "Page(s) 1" in ctx.warnings[0]


def test_office_conversion_without_any_suite(tmp_path, out, monkeypatch):
    monkeypatch.setattr(convert, "find_soffice", lambda: None)
    monkeypatch.setattr(windows, "office_app_for", lambda suffix: None)
    (tmp_path / "a.docx").write_bytes(b"x")
    assert "LibreOffice" in registry.get("word_to_pdf").missing()
    with pytest.raises(ToolError, match="LibreOffice ou Microsoft Office"):
        run("word_to_pdf", [tmp_path / "a.docx"], out)


@pytest.mark.skipif(bool(find_soffice()) or not windows.office_app_for(".xlsx"), reason="Microsoft Office non utilisé")
def test_csv_to_pdf_with_microsoft_office(tmp_path, out):
    (tmp_path / "a.csv").write_bytes("Code;Nom\n00123;Éléonore\n".encode("cp1252"))
    text = text_of(run("excel_to_pdf", [tmp_path / "a.csv"], out)[0])
    assert "00123" in text and "Éléonore" in text


# --- Extraction et signature ------------------------------------------------------------------------

@pytest.mark.skipif(bool(tessdata_dir()) or not any(t.startswith("fr") for t in windows.ocr_languages()),
                    reason="reconnaissance de texte de Windows en français non utilisée")
@pytest.mark.parametrize("rotation", [0, 90])
def test_windows_ocr_places_words_on_the_scan(tmp_path, out, rotation):
    with pymupdf.open() as source, pymupdf.open() as scan:
        page = source.new_page()
        page.insert_text((72, 100), "Facture total été 2026", fontsize=20)
        expected = page.search_for("total")[0]
        size = (842, 595) if rotation else (595, 842)
        target = scan.new_page(width=size[0], height=size[1])
        target.insert_image(target.rect, pixmap=page.get_pixmap(dpi=150), rotate=rotation)
        target.set_rotation(rotation)
        scan.save(tmp_path / "scan.pdf")
    [pdf] = run("ocr", [tmp_path / "scan.pdf"], out)
    with pymupdf.open(pdf) as doc:
        box = (doc[0].search_for("total")[0] * doc[0].rotation_matrix).normalize()
        assert abs(box.x0 - expected.x0) < 4 and abs(box.y1 - expected.y1) < 8
        assert len(doc[0].get_images()) == 1  # la page d'origine est conservée


def test_search_filters_look_at_the_hit_itself(tmp_path):
    with pymupdf.open(make_pdf(tmp_path / "a.pdf", "Total chat chaton total")) as doc:
        assert len(extract.search_document(doc, "total")) == 2
        assert len(extract.search_document(doc, "total", case_sensitive=True)) == 1
        assert len(extract.search_document(doc, "chat", whole_word=True)) == 1


def test_extract_cmyk_image_with_transparency(tmp_path, out):
    Image.new("CMYK", (200, 100), (0, 255, 255, 0)).save(tmp_path / "c.jpg")
    Image.new("L", (50, 50), 128).save(tmp_path / "m.png")
    with pymupdf.open() as doc:
        page = doc.new_page()
        xref = page.insert_image((50, 50, 250, 150), filename=str(tmp_path / "c.jpg"))
        mask = page.insert_image((50, 300, 60, 310), filename=str(tmp_path / "m.png"))
        doc.xref_set_key(xref, "SMask", f"{mask} 0 R")
        doc.save(tmp_path / "a.pdf")
    assert any(Image.open(f).mode == "RGBA" for f in run("extract_images", [tmp_path / "a.pdf"], out))


def test_every_visible_when_refers_to_a_choice():
    for tool in registry.all():
        params = {p.name: p for p in tool.params}
        for p in tool.params:
            if p.visible_when:
                name, values = p.visible_when
                assert params[name].kind == "choice" and set(values) <= set(params[name].choices), (tool.id, p.name)


def test_editor_places_phone_photo_upright(tmp_path):
    from pdf_tools.core.editor import ImageEdit, apply_edits

    exif = Image.Exif()
    exif[0x0112] = 6
    photo = Image.new("RGB", (200, 100), "red")
    photo.paste("blue", (100, 0, 200, 100))  # moitié droite : en bas une fois la photo redressée
    photo.save(tmp_path / "tel.jpg", exif=exif, quality=95)
    src = make_pdf(tmp_path / "a.pdf")
    apply_edits(src, tmp_path / "b.pdf", [ImageEdit(0, (100, 200, 200, 400), str(tmp_path / "tel.jpg"))])
    with pymupdf.open(tmp_path / "b.pdf") as doc:
        pix = doc[0].get_pixmap()
        assert pix.pixel(150, 230)[0] > 200 and pix.pixel(150, 370)[2] > 200
