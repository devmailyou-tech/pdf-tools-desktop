import json
import shutil

import pikepdf
import pymupdf
import pytest

from pdf_tools.core import ToolError, registry
from pdf_tools.core.tool import CATEGORIES, ToolContext
from pdf_tools.core.tools.convert import find_soffice
from pdf_tools.core.tools.extract import tessdata_dir
from pdf_tools.core.windows import office_app_for

from .conftest import page_texts


def run(tool_id, inputs, out, **params):
    return registry.get(tool_id).run(inputs, out, params)


def pages(path):
    with pymupdf.open(path) as d:
        return d.page_count


# --- Registre -------------------------------------------------------------------------

def test_registry_covers_all_categories():
    grouped = registry.by_category()
    for cat in CATEGORIES:
        assert grouped[cat], f"aucun outil dans {cat}"
    assert len(registry.all()) >= 40


def test_every_tool_has_valid_defaults():
    for t in registry.all():
        for p in t.params:
            if p.kind == "choice":
                assert p.default in p.choices, (t.id, p.name)


# --- A. Organiser ---------------------------------------------------------------------

def test_merge(sample_pdf, out):
    [res] = run("merge", [sample_pdf, sample_pdf], out, output_name="tout")
    assert res.name == "tout.pdf" and pages(res) == 10


def test_merge_requires_two(sample_pdf, out):
    with pytest.raises(ToolError):
        run("merge", [sample_pdf], out)


def test_split_modes(sample_pdf, out):
    assert len(run("split", [sample_pdf], out, mode="Chaque page")) == 5
    parts = run("split", [sample_pdf], out, mode="Toutes les N pages", every=2)
    assert [pages(p) for p in parts] == [2, 2, 1]
    parts = run("split", [sample_pdf], out, mode="Par plages", ranges="1-3 | 4-")
    assert [pages(p) for p in parts] == [3, 2]


def test_remove_extract_organize(sample_pdf, out):
    [r] = run("remove_pages", [sample_pdf], out, pages="2,4")
    assert [t.splitlines()[0] for t in page_texts(r)] == ["Page 1 du document de test",
                                                          "Page 3 du document de test",
                                                          "Page 5 du document de test"]
    [e] = run("extract_pages", [sample_pdf], out, pages="5,1")
    assert page_texts(e)[0].startswith("Page 5")
    assert len(run("extract_pages", [sample_pdf], out, pages="1-3", separate=True)) == 3
    [o] = run("organize", [sample_pdf], out, order="3,1,1")
    assert [t.split()[1] for t in page_texts(o)] == ["3", "1", "1"]
    [rv] = run("reverse", [sample_pdf], out)
    assert page_texts(rv)[0].startswith("Page 5")


def test_cannot_remove_all(sample_pdf, out):
    with pytest.raises(ToolError):
        run("remove_pages", [sample_pdf], out, pages="1-5")


def test_rotate_and_duplicate(sample_pdf, out):
    [r] = run("rotate", [sample_pdf], out, angle="90", pages="1")
    with pymupdf.open(r) as d:
        assert [p.rotation for p in d] == [90, 0, 0, 0, 0]
    [d2] = run("duplicate_pages", [sample_pdf], out, pages="2", copies=2)
    assert pages(d2) == 7


def test_batch_mode_processes_each_file(sample_pdf, tmp_path, out):
    other = tmp_path / "autre.pdf"
    shutil.copy(sample_pdf, other)
    progress = []
    ctx = ToolContext(out, progress=lambda f, m: progress.append(f))
    res = registry.get("rotate").run([sample_pdf, other], out, {"angle": "180"}, ctx)
    assert len(res) == 2 and progress[-1] == 1.0


def test_cancel(sample_pdf, out):
    ctx = ToolContext(out, is_cancelled=lambda: True)
    with pytest.raises(ToolError, match="annulée"):
        registry.get("split").run([sample_pdf], out, {"mode": "Chaque page"}, ctx)


# --- B. Modifier ----------------------------------------------------------------------

def test_add_text_and_numbers(sample_pdf, out):
    [t] = run("add_text", [sample_pdf], out, text="Bonjour\nMonde", pages="1", position="Centre")
    assert "Bonjour" in page_texts(t)[0] and "Monde" in page_texts(t)[0]
    [n] = run("page_numbers", [sample_pdf], out, template="{n}/{total}")
    assert "5/5" in page_texts(n)[4]


def test_bad_number_template(sample_pdf, out):
    with pytest.raises(ToolError):
        run("page_numbers", [sample_pdf], out, template="{inconnu}")


def test_watermark_text_and_image(sample_pdf, image_file, out):
    [w] = run("watermark", [sample_pdf], out, text="CONFIDENTIEL")
    assert all("CONFIDENTIEL" in t for t in page_texts(w))
    [wi] = run("watermark", [sample_pdf], out, text="", image=str(image_file), opacity=0.3)
    with pymupdf.open(wi) as d:
        assert d[0].get_images()


def test_add_image(sample_pdf, image_file, out):
    [r] = run("add_image", [sample_pdf], out, image=str(image_file), pages="1-2", width=100)
    with pymupdf.open(r) as d:
        assert d[0].get_images() and d[1].get_images()
        bbox = d[0].get_image_info()[0]["bbox"]
        assert bbox[2] - bbox[0] == pytest.approx(100, abs=1)


def test_highlight_and_note(sample_pdf, out):
    [h] = run("highlight", [sample_pdf], out, query="Lorem", style="Surligner", comment="à revoir")
    with pymupdf.open(h) as d:
        page = d[0]
        annots = list(page.annots())
        assert annots and annots[0].type[1] == "Highlight" and annots[0].info["content"] == "à revoir"
    with pytest.raises(ToolError):
        run("highlight", [sample_pdf], out, query="introuvable-xyz")
    [n] = run("add_note", [sample_pdf], out, text="Note test", page=2, kind="Zone de texte visible")
    with pymupdf.open(n) as d:
        page = d[1]
        assert next(page.annots()).info["content"] == "Note test"


def test_crop(sample_pdf, out):
    [c] = run("crop", [sample_pdf], out, top=10, bottom=10, left=10, right=10)
    with pymupdf.open(c) as d:
        mm = 72 / 25.4
        assert d[0].rect.width == pytest.approx(595 - 20 * mm, abs=0.5)


# --- C. Convertir ---------------------------------------------------------------------

def test_pdf_to_images_and_back(sample_pdf, out):
    imgs = run("pdf_to_images", [sample_pdf], out, fmt="JPG", dpi=50, pages="1-2")
    assert len(imgs) == 2 and all(p.suffix == ".jpg" for p in imgs)
    [pdf] = run("images_to_pdf", imgs, out, page_size="A4", margin=20)
    with pymupdf.open(pdf) as d:
        assert d.page_count == 2 and round(d[0].rect.width) == 595


def test_pdf_to_word(sample_pdf, out):
    from docx import Document

    [docx] = run("pdf_to_word", [sample_pdf], out, pages="1-2")
    text = "\n".join(p.text for p in Document(docx).paragraphs)
    assert "document de test" in text


def test_pdf_to_excel_detects_table(sample_pdf, out):
    from openpyxl import load_workbook

    [xlsx] = run("pdf_to_excel", [sample_pdf], out, pages="2")
    ws = load_workbook(xlsx).worksheets[0]
    values = [[c.value for c in row] for row in ws.iter_rows()]
    assert values[0] == ["Produit", "Quantité", "Prix"]
    assert values[2] == ["Poires", 10, 4.75]


def test_pdf_to_powerpoint(sample_pdf, out):
    from pptx import Presentation

    [pptx] = run("pdf_to_powerpoint", [sample_pdf], out, dpi=72)
    prs = Presentation(pptx)
    assert len(prs.slides) == 5
    assert "Page 1" in prs.slides[0].notes_slide.notes_text_frame.text


def test_pdf_to_txt(sample_pdf, out):
    [txt] = run("pdf_to_txt", [sample_pdf], out)
    assert "===== Page 5 =====" in txt.read_text(encoding="utf-8")


def test_html_to_pdf(tmp_path, out):
    html = tmp_path / "page.html"
    html.write_text("<h1>Titre HTML</h1>" + "<p>Paragraphe de test.</p>" * 200, encoding="utf-8")
    [pdf] = run("html_to_pdf", [html], out)
    texts = page_texts(pdf)
    assert len(texts) > 1 and "Titre HTML" in texts[0]


@pytest.mark.skipif(not find_soffice() and not office_app_for(".docx"), reason="ni LibreOffice ni Microsoft Office")
def test_word_to_pdf(tmp_path, out):
    from docx import Document

    path = tmp_path / "lettre.docx"
    d = Document()
    d.add_paragraph("Bonjour depuis Word")
    d.save(path)
    [pdf] = run("word_to_pdf", [path], out)
    assert "Bonjour depuis Word" in page_texts(pdf)[0]


def test_wrong_input_type_rejected(image_file, out):
    with pytest.raises(ToolError, match="Format non pris en charge"):
        run("compress", [image_file], out)


# --- D. Optimiser ---------------------------------------------------------------------

def test_compress_reduces_image_heavy_pdf(tmp_path, out):
    from PIL import Image
    import random

    img = tmp_path / "big.png"
    im = Image.new("RGB", (2400, 2400))
    im.putdata([(random.randrange(256), 120, 80) for _ in range(2400 * 2400)])
    im.save(img)
    doc = pymupdf.open()
    doc.new_page().insert_image(pymupdf.Rect(0, 0, 300, 300), filename=str(img))
    src = tmp_path / "lourd.pdf"
    doc.save(src)
    [res] = run("compress", [src], out, level="Extrême (taille minimale)")
    assert res.stat().st_size < src.stat().st_size * 0.5


def test_clean_and_linearize(sample_pdf, out):
    [c] = run("clean_pdf", [sample_pdf], out)
    [w] = run("linearize", [sample_pdf], out)
    assert pages(c) == pages(w) == 5
    with pikepdf.open(w) as pdf:
        assert pdf.is_linearized


# --- E. Sécuriser ---------------------------------------------------------------------

def test_protect_then_unlock(sample_pdf, out):
    [p] = run("protect", [sample_pdf], out, user_password="secret", owner_password="proprio", allow_copy=False)
    with pymupdf.open(p) as d:
        assert d.needs_pass and not d.authenticate("mauvais") and d.authenticate("secret")
    with pikepdf.open(p, password="secret") as pdf:
        assert pdf.encryption.R == 6 and not pdf.owner_password_matched
    with pytest.raises(ToolError, match="protégé"):
        run("rotate", [p], out)
    with pytest.raises(ToolError, match="incorrect"):
        run("unlock", [p], out, password="mauvais")
    # Le mot de passe d'ouverture ne suffit pas à lever les restrictions du propriétaire
    with pytest.raises(ToolError, match="propriétaire"):
        run("unlock", [p], out, password="secret")
    [u] = run("unlock", [p], out, password="proprio")
    with pymupdf.open(u) as d:
        assert not d.needs_pass and d.page_count == 5 and d.permissions & pymupdf.PDF_PERM_COPY


def test_protect_without_restrictions_unlocks_with_user_password(sample_pdf, out):
    [p] = run("protect", [sample_pdf], out, user_password="secret", allow_copy=True, allow_modify=True)
    [u] = run("unlock", [p], out, password="secret")
    with pymupdf.open(u) as d:
        assert not d.needs_pass


def test_protect_random_owner_password(sample_pdf, out):
    """Sans mot de passe propriétaire, le mot de passe d'ouverture ne donne pas les droits propriétaire."""
    [p] = run("protect", [sample_pdf], out, user_password="secret")
    with pikepdf.open(p, password="secret") as pdf:
        assert not pdf.owner_password_matched and not pdf.allow.extract
    with pytest.raises(ToolError, match="différent"):
        run("protect", [sample_pdf], out, user_password="x", owner_password="x")


def test_metadata_edit_and_remove(sample_pdf, out):
    [m] = run("edit_metadata", [sample_pdf], out, title="Nouveau titre")
    with pymupdf.open(m) as d:
        assert d.metadata["title"] == "Nouveau titre" and d.metadata["author"] == "Testeur"
    [r] = run("remove_metadata", [sample_pdf], out)
    with pymupdf.open(r) as d:
        assert not d.metadata["title"] and not d.metadata["author"]
        assert not d.get_xml_metadata()


def test_redact_really_removes_text(sample_pdf, out):
    [r] = run("redact", [sample_pdf], out, terms="ALPHA-42", patterns="Adresses e-mail")
    text = page_texts(r)[3]
    assert "ALPHA-42" not in text and "jean.dupont@example.com" not in text
    assert "Contact" in text
    with pytest.raises(ToolError):
        run("redact", [sample_pdf], out, terms="absent-du-doc")


def test_sign_visual(sample_pdf, image_file, out):
    [s] = run("sign_visual", [sample_pdf], out, image=str(image_file), signer="Jean Dupont")
    with pymupdf.open(s) as d:
        assert d[4].get_images() and "Jean Dupont" in d[4].get_text()


@pytest.fixture
def p12(tmp_path):
    import datetime as dt
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Testeur PDF Tools Desktop")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=30))
            .add_extension(x509.KeyUsage(True, True, False, False, False, False, False, False, False), True)
            .sign(key, hashes.SHA256()))
    path = tmp_path / "cert.p12"
    path.write_bytes(pkcs12.serialize_key_and_certificates(
        b"t", key, cert, None, serialization.BestAvailableEncryption(b"pass")))
    return path


def test_digital_signature_and_verification(sample_pdf, p12, out):
    with pytest.raises(ToolError, match="Certificat"):
        run("sign_digital", [sample_pdf], out, certificate=str(p12), passphrase="faux")
    [signed] = run("sign_digital", [sample_pdf], out, certificate=str(p12), passphrase="pass")
    report, js = run("verify_signature", [signed], out)
    results = json.loads(js.read_text(encoding="utf-8"))
    assert len(results) == 1 and results[0]["integrite_ok"] is True
    assert "Testeur PDF Tools Desktop" in results[0]["signataire"]

    # Altération du fichier signé : la vérification doit échouer
    data = bytearray(signed.read_bytes())
    i = data.find(b"Lorem")
    data[i:i + 5] = b"LOREM"
    tampered = out / "altere.pdf"
    tampered.write_bytes(bytes(data))
    _, js2 = run("verify_signature", [tampered], out)
    assert json.loads(js2.read_text(encoding="utf-8"))[0]["integrite_ok"] is False


# --- F. Extraction --------------------------------------------------------------------

def test_extract_images(sample_pdf, out):
    imgs = run("extract_images", [sample_pdf], out)
    assert len(imgs) == 1 and imgs[0].stat().st_size > 0


def test_extract_tables_csv(sample_pdf, out):
    [csv_path] = run("extract_tables", [sample_pdf], out, fmt="CSV")
    assert csv_path.read_text(encoding="utf-8-sig").splitlines()[0] == "Produit;Quantité;Prix"


def test_search_report(sample_pdf, out):
    [rep] = run("search_pdf", [sample_pdf, sample_pdf], out, query="lorem")
    content = rep.read_text(encoding="utf-8")
    assert "Total : 10 occurrence(s)" in content


def test_extract_metadata(sample_pdf, out):
    [js] = run("extract_metadata", [sample_pdf], out)
    info = json.loads(js.read_text(encoding="utf-8"))
    assert info["pages"] == 5 and info["metadonnees"]["author"] == "Testeur"


@pytest.mark.skipif(not tessdata_dir(), reason="Tesseract absent")
def test_ocr_makes_scan_searchable(sample_pdf, out):
    [scan] = run("pdf_to_images", [sample_pdf], out, dpi=200, pages="1")
    [scanned_pdf] = run("images_to_pdf", [scan], out)
    assert not page_texts(scanned_pdf)[0].strip()
    [ocr] = run("ocr", [scanned_pdf], out, language="Français + Anglais" if (
        __import__("pathlib").Path(tessdata_dir()) / "fra.traineddata").exists() else "Anglais")
    assert "document" in page_texts(ocr)[0].lower()


def test_ocr_without_tesseract_gives_clear_message(sample_pdf, out, monkeypatch):
    import pdf_tools.core.tools.extract as ex
    monkeypatch.setattr(ex, "tessdata_dir", lambda: None)
    monkeypatch.setattr(ex.windows, "ocr_languages", lambda: ())
    with pytest.raises(ToolError, match="Tesseract"):
        run("ocr", [sample_pdf], out)


def test_borderless_table_columns_are_merged():
    from pdf_tools.core.tools.convert import _merge_complementary_columns

    rows = [["Mois", "CA", ""], ["M1", "", "1000"], ["M2", "", "2000"]]
    assert _merge_complementary_columns(rows) == [["Mois", "CA"], ["M1", "1000"], ["M2", "2000"]]
    full = [["a", "b"], ["c", "d"]]
    assert _merge_complementary_columns([r[:] for r in full]) == full
