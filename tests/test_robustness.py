"""Robustesse : fichiers endommagés, chiffrés, vides ; traitement par lots ; noms Unicode."""
import shutil

import pikepdf
import pymupdf
import pytest

from pdf_tools.core import ToolError, registry
from pdf_tools.core.tool import ToolContext

PDF_TOOLS = [t for t in registry.all() if ".pdf" in t.accepts and t.id != "sign_digital"]
REQUIRED = {"pages": "1", "order": "2,1", "text": "Bonjour", "query": "Lorem", "terms": "Lorem",
            "user_password": "secret123"}


def params_for(tool, image_file):
    params = {p.name: REQUIRED[p.name] for p in tool.params if p.required and p.name in REQUIRED}
    if tool.id == "add_image":
        params["image"] = str(image_file)
    if tool.id == "redact":
        params["terms"] = "Lorem"
    if tool.id == "sign_visual":
        params["signer"] = "Testeur"
    return params


@pytest.fixture
def bad_files(tmp_path, sample_pdf):
    data = sample_pdf.read_bytes()
    files = {
        "tronque": data[: len(data) // 3],
        "pas_un_pdf": b"bonjour, ceci n'est pas un PDF" * 20,
        "vide": b"",
        "entete_seul": b"%PDF-1.7\n%%EOF",
    }
    paths = {}
    for name, content in files.items():
        p = tmp_path / f"{name}.pdf"
        p.write_bytes(content)
        paths[name] = p
    enc = tmp_path / "chiffre.pdf"
    with pikepdf.open(sample_pdf) as pdf:
        pdf.save(enc, encryption=pikepdf.Encryption(owner="o", user="u", R=6))
    paths["chiffre"] = enc
    return paths


@pytest.mark.parametrize("tool", PDF_TOOLS, ids=lambda t: t.id)
def test_every_tool_handles_bad_inputs_cleanly(tool, bad_files, sample_pdf, image_file, out):
    """Aucun outil ne doit laisser échapper une exception technique : seulement des messages clairs."""
    params = params_for(tool, image_file)
    for name, path in bad_files.items():
        inputs = [path, sample_pdf] if tool.min_inputs >= 2 else [path]
        try:
            results = tool.run(inputs, out, params)
        except ToolError as exc:
            assert str(exc) and "Traceback" not in str(exc)
            continue
        for r in results:  # si l'outil a réussi (fichier réparé), la sortie doit être valide
            if r.suffix == ".pdf":
                with pymupdf.open(r) as d:
                    assert d.page_count > 0


@pytest.mark.parametrize("tool", PDF_TOOLS, ids=lambda t: t.id)
def test_every_tool_works_on_valid_rotated_unicode_file(tool, tmp_path, sample_pdf, image_file, out):
    path = tmp_path / "Été 2026 – ñ 文档 (copie).pdf"
    with pymupdf.open(sample_pdf) as d:
        d[0].set_rotation(90)
        d.save(path)
    inputs = [path, sample_pdf] if tool.min_inputs >= 2 else [path]
    try:
        results = tool.run(inputs, out, params_for(tool, image_file))
    except ToolError as exc:
        # seuls cas légitimes : contenu absent du document de test
        assert any(k in str(exc) for k in ("Aucun tableau", "aucune signature", "Tesseract")), str(exc)
        return
    assert results and all(r.exists() for r in results)


def test_corrupted_file_is_repaired(bad_files, out):
    [res] = registry.get("rotate").run([bad_files["tronque"]], out, {"angle": "90"})
    with pymupdf.open(res) as d:
        assert d.page_count >= 1


def test_batch_continues_after_a_bad_file(bad_files, sample_pdf, out):
    ctx = ToolContext(out)
    res = registry.get("compress").run([sample_pdf, bad_files["pas_un_pdf"], sample_pdf], out, {}, ctx)
    assert len(res) == 2
    assert len(ctx.warnings) == 1 and "pas_un_pdf.pdf" in ctx.warnings[0]


def test_batch_all_failed_raises(bad_files, out):
    with pytest.raises(ToolError, match="Aucun fichier"):
        registry.get("compress").run([bad_files["vide"], bad_files["pas_un_pdf"]], out, {})


def test_outputs_never_overwrite(sample_pdf, out):
    a = registry.get("rotate").run([sample_pdf], out, {})[0]
    b = registry.get("rotate").run([sample_pdf], out, {})[0]
    assert a != b and a.exists() and b.exists()


def test_output_name_cannot_escape_output_dir(sample_pdf, tmp_path, out):
    other = tmp_path / "b.pdf"
    shutil.copy(sample_pdf, other)
    for name in ("../../evil", "/etc/evil", "..", "sous/dossier/x"):
        [res] = registry.get("merge").run([sample_pdf, other], out, {"output_name": name})
        assert res.parent == out


def test_large_document_performance(tmp_path, out):
    """500 pages : fusion, recherche, compression et import dans des temps raisonnables."""
    import time

    from pdf_tools.services.library import Library

    d = pymupdf.open()
    for i in range(500):
        d.new_page().insert_text((72, 72), f"Page {i} contrat référence ABC-{i}")
    big = tmp_path / "gros.pdf"
    d.save(big)
    timings = {}
    for tool_id, params in (("merge", {}), ("search_pdf", {"query": "ABC-499"}), ("compress", {}),
                            ("page_numbers", {})):
        inputs = [big, big] if tool_id == "merge" else [big]
        start = time.perf_counter()
        registry.get(tool_id).run(inputs, out, params)
        timings[tool_id] = time.perf_counter() - start
    start = time.perf_counter()
    lib = Library(tmp_path / "db.sqlite3")
    lib.import_file(big)
    assert [x.name for x in lib.repo.list(search="ABC-321")] == ["gros.pdf"]
    timings["import+recherche"] = time.perf_counter() - start
    assert all(t < 20 for t in timings.values()), timings
