"""Tests de sécurité : non-régression des failles identifiées lors de l'audit."""
import json
import re

import pikepdf
import pymupdf
import pytest

from pdf_tools.core import ToolError, registry

from .test_tools import p12  # noqa: F401  (fixture certificat)


def run(tool_id, inputs, out, **params):
    return registry.get(tool_id).run(inputs, out, params)


def all_bytes(path) -> bytes:
    """Contenu complet du fichier, flux décompressés inclus : rien ne doit y subsister."""
    chunks = [path.read_bytes()]
    with pikepdf.open(path) as pdf:
        for obj in pdf.objects:
            if isinstance(obj, pikepdf.Stream):
                try:
                    chunks.append(obj.read_bytes())
                except Exception:
                    chunks.append(obj.read_raw_bytes())
            else:
                chunks.append(repr(obj).encode("utf-8", "replace"))
    return b"\n".join(chunks)


@pytest.fixture
def secret_pdf(tmp_path):
    """Une donnée sensible cachée à tous les endroits possibles d'un PDF."""
    d = pymupdf.open()
    p = d.new_page()
    p.insert_text((72, 72), "Nom: Jean SECRETNAME Dupont")
    p.insert_text((72, 100), "IBAN FR76 3000 6000 0112 3456 7890 189")
    p.insert_text((72, 130), "texte blanc SECRETNAME", color=(1, 1, 1))
    p.add_text_annot((300, 300), "Commentaire mentionnant SECRETNAME")
    w = pymupdf.Widget()
    w.field_name, w.field_type, w.field_value = "nom", pymupdf.PDF_WIDGET_TYPE_TEXT, "SECRETNAME"
    w.rect = pymupdf.Rect(72, 400, 300, 420)
    p.add_widget(w)
    d.set_toc([[1, "Chapitre SECRETNAME", 1]])
    d.set_metadata({"title": "Dossier SECRETNAME", "author": "SECRETNAME"})
    d.embfile_add("pj.txt", b"SECRETNAME dans la piece jointe")
    path = tmp_path / "secret.pdf"
    d.save(path)
    return path


# --- Caviardage -------------------------------------------------------------------------

def test_redaction_leaves_no_trace_anywhere(secret_pdf, out):
    [r] = run("redact", [secret_pdf], out, terms="SECRETNAME", patterns="IBAN")
    data = all_bytes(r)
    assert b"SECRETNAME" not in data
    assert b"3000 6000" not in data and b"30006000" not in data
    with pymupdf.open(r) as d:
        text = d[0].get_text()
        assert "Nom: Jean" in text and "Dupont" in text  # le reste du document est conservé
        assert d.get_toc()[0][1].startswith("Chapitre ███")


def test_redaction_removes_image_pixels_under_area(tmp_path, out):
    from PIL import Image

    img = tmp_path / "photo.png"
    Image.new("RGB", (200, 200), (10, 200, 10)).save(img)
    d = pymupdf.open()
    p = d.new_page()
    p.insert_image(pymupdf.Rect(72, 60, 272, 260), filename=str(img))
    p.insert_text((80, 100), "MATRICULE-9981")
    src = tmp_path / "img.pdf"
    d.save(src)
    [r] = run("redact", [src], out, terms="MATRICULE-9981")
    with pymupdf.open(r) as rd:
        xref = rd[0].get_images()[0][0]
        pix = pymupdf.Pixmap(rd, xref)
        # Les pixels situés sous la zone caviardée ont été effacés dans l'image elle-même.
        cleared = sum(1 for x in range(0, pix.width, 4) for y in range(0, pix.height, 4)
                      if pix.pixel(x, y)[:3] != (10, 200, 10))
        assert cleared > 0


def test_remove_metadata_leaves_nothing(secret_pdf, out):
    [m] = run("remove_metadata", [secret_pdf], out)
    data = all_bytes(m)
    for needle in (b"Dossier SECRETNAME", b"<x:xmpmeta", b"/Producer", b"/Author", b"piece jointe"):
        assert needle not in data, needle


# --- Chiffrement et permissions -----------------------------------------------------------

def test_protected_file_hides_content(sample_pdf, out):
    [p] = run("protect", [sample_pdf], out, user_password="pw-123456")
    raw = p.read_bytes()
    assert b"Lorem" not in raw and b"Testeur" not in raw  # contenu et métadonnées chiffrés
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(p)


@pytest.fixture
def restricted_pdf(sample_pdf, tmp_path):
    path = tmp_path / "restreint.pdf"
    with pikepdf.open(sample_pdf) as pdf:
        pdf.save(path, encryption=pikepdf.Encryption(
            owner="proprio", user="", R=6,
            allow=pikepdf.Permissions(modify_other=False, modify_assembly=False, extract=False)))
    return path


@pytest.mark.parametrize("tool_id", ["watermark", "rotate", "merge", "compress", "redact", "remove_metadata"])
def test_owner_restrictions_are_respected(restricted_pdf, sample_pdf, out, tool_id):
    inputs = [restricted_pdf, sample_pdf] if tool_id == "merge" else [restricted_pdf]
    params = {"terms": "Lorem"} if tool_id == "redact" else {}
    with pytest.raises(ToolError, match="propriétaire"):
        run(tool_id, inputs, out, **params)


@pytest.mark.parametrize("tool_id", ["pdf_to_txt", "extract_images", "pdf_to_word", "pdf_to_images"])
def test_copy_restriction_blocks_extraction(restricted_pdf, out, tool_id):
    with pytest.raises(ToolError, match="propriétaire"):
        run(tool_id, [restricted_pdf], out)


def test_read_only_tools_still_work_on_restricted(restricted_pdf, out):
    assert run("extract_metadata", [restricted_pdf], out)
    assert run("search_pdf", [restricted_pdf], out, query="Lorem")


def test_unlock_restricted_requires_owner_password(restricted_pdf, out):
    with pytest.raises(ToolError, match="propriétaire"):
        run("unlock", [restricted_pdf], out, password="")
    [u] = run("unlock", [restricted_pdf], out, password="proprio")
    assert run("watermark", [u], out)


# --- Signatures ---------------------------------------------------------------------------

def _verify(path, out):
    _, js = run("verify_signature", [path], out)
    return json.loads(js.read_text(encoding="utf-8"))[0]


def test_modification_after_signature_is_detected(sample_pdf, p12, out):  # noqa: F811
    [signed] = run("sign_digital", [sample_pdf], out, certificate=str(p12), passphrase="pass")
    assert _verify(signed, out)["integrite_ok"] is True
    # Attaque classique : mise à jour incrémentale ajoutée après la signature.
    tampered = out / "modifie.pdf"
    tampered.write_bytes(signed.read_bytes())
    d = pymupdf.open(tampered)
    d[0].insert_text((72, 400), "MONTANT : 1 000 000 EUR")
    d.saveIncr()
    d.close()
    result = _verify(tampered, out)
    assert result["signature_cryptographique_ok"] is True  # la signature d'origine reste valide…
    assert result["integrite_ok"] is False                  # … mais le document a été modifié
    assert "MODIFIÉ" in result["modifications_apres_signature"]


def test_cannot_sign_encrypted(sample_pdf, p12, out):  # noqa: F811
    [p] = run("protect", [sample_pdf], out, user_password="pw")
    with pytest.raises(ToolError):
        run("sign_digital", [p], out, certificate=str(p12), passphrase="pass")


# --- HTML → PDF hors ligne et confiné -----------------------------------------------------

def test_html_cannot_embed_files_outside_its_folder(tmp_path, out):
    from PIL import Image

    secret = tmp_path / "prive.png"
    Image.new("RGB", (40, 40), "red").save(secret)
    folder = tmp_path / "site"
    folder.mkdir()
    html = folder / "index.html"
    html.write_text(f'<p>x</p><img src="../prive.png"><img src="{secret}"><img src="file://{secret}">'
                    '<img src="http://example.com/x.png">', encoding="utf-8")
    [pdf] = run("html_to_pdf", [html], out)
    with pymupdf.open(pdf) as d:
        assert not d[0].get_images()


# --- Base de données ----------------------------------------------------------------------

@pytest.mark.parametrize("query", ["' OR 1=1 --", '"', "NEAR(", "*", "a AND OR NOT", "%", "_", "\\",
                                   "'; DROP TABLE documents; --", "é" * 500, "\x00"])
def test_search_is_injection_safe(tmp_path, sample_pdf, query):
    from pdf_tools.services.library import Library

    lib = Library(tmp_path / "db.sqlite3")
    lib.import_file(sample_pdf)
    lib.repo.list(search=query)
    lib.repo.list(sort=query)
    assert lib.repo.count() == 1


def test_passwords_never_stored(tmp_path):
    from pdf_tools.services.library import Library

    lib = Library(tmp_path / "db.sqlite3")
    lib.repo.log_operation("x", "x", [], [], {"passphrase": "AAA111", "user_password": "BBB222",
                                              "owner_password": "CCC333", "password": "DDD444"}, "ok")
    raw = (tmp_path / "db.sqlite3").read_bytes() + b"".join(
        p.read_bytes() for p in tmp_path.glob("db.sqlite3*"))
    for secret in (b"AAA111", b"BBB222", b"CCC333", b"DDD444"):
        assert secret not in raw


def test_encrypted_documents_are_not_indexed(tmp_path, sample_pdf, out):
    from pdf_tools.services.library import Library

    [p] = run("protect", [sample_pdf], out, user_password="pw-123456")
    lib = Library(tmp_path / "db.sqlite3")
    doc = lib.import_file(p)
    assert doc.is_encrypted and lib.repo.list(search="Lorem") == []


# --- Ressources (déni de service) ---------------------------------------------------------

def test_huge_page_render_is_capped(tmp_path, out):
    d = pymupdf.open()
    d.new_page(width=14400, height=14400)  # taille maximale autorisée par la norme PDF (≈5 m)
    src = tmp_path / "geant.pdf"
    d.save(src)
    [img] = run("pdf_to_images", [src], out, dpi=600)
    with pymupdf.open(img) as im:
        pix = im[0].get_pixmap()
    assert pix.width * pix.height <= 125_000_000


def test_decompression_bomb_image_rejected(tmp_path, out):
    from PIL import Image

    bomb = tmp_path / "bombe.png"
    Image.new("1", (20_000, 20_000)).save(bomb)  # quelques Ko sur disque, 400 Mpx en mémoire
    assert bomb.stat().st_size < 2_000_000
    with pytest.raises(ToolError, match="trop grande"):
        run("images_to_pdf", [bomb], out)


# --- Affichage : contenu non fiable ------------------------------------------------------

def test_untrusted_metadata_is_escaped_in_ui(tmp_path, monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from pdf_tools.services.library import Library
    from pdf_tools.ui.library_page import DetailsPanel

    QApplication.instance() or QApplication([])
    d = pymupdf.open()
    d.new_page()
    d.set_metadata({"title": "<a href='file:///etc/passwd'>clic</a>", "author": "<img src='x'>"})
    path = tmp_path / "piege.pdf"
    d.save(path)
    lib = Library(tmp_path / "db.sqlite3")
    panel = DetailsPanel(lib)
    panel.set_document(lib.import_file(path))
    assert "<a href" not in panel.info.text() and "&lt;a href" in panel.info.text()
    assert "<img" not in panel.info.text()


def test_password_param_not_visible_in_history_ui_values():
    for t in registry.all():
        for p in t.params:
            if re.search("password|passphrase", p.name):
                assert p.kind == "password", (t.id, p.name)
