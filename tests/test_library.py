import shutil

import pytest

from pdf_tools.core import ToolError
from pdf_tools.data.database import connect, schema_version, MIGRATIONS
from pdf_tools.services.library import Library


@pytest.fixture
def lib(tmp_path):
    return Library(tmp_path / "db.sqlite3")


def test_schema_migrated(tmp_path):
    conn = connect(tmp_path / "x.sqlite3")
    assert schema_version(conn) == len(MIGRATIONS)
    connect(tmp_path / "x.sqlite3")  # ré-ouverture idempotente


def test_crud_cycle(lib, sample_pdf, tmp_path):
    # Create
    doc = lib.import_file(sample_pdf)
    assert doc.page_count == 5 and doc.title == "Document de test" and doc.author == "Testeur"
    assert lib.import_file(sample_pdf).id == doc.id  # pas de doublon
    # Read
    assert lib.open(doc.id).last_opened_at
    assert [d.id for d in lib.repo.recent()] == [doc.id]
    # Update
    renamed = lib.rename(doc.id, "Rapport final")
    assert renamed.name == "Rapport final.pdf" and (tmp_path / "Rapport final.pdf").exists()
    lib.update_details(doc.id, notes="important", tags=["Client", "2026"], favorite=True,
                       category_id=lib.repo.add_category("Factures"))
    d = lib.repo.get(doc.id)
    assert d.tags == ["2026", "Client"] and d.is_favorite and d.category == "Factures"
    # Copy
    copy = lib.copy(doc.id)
    assert copy.id != doc.id and copy.tags == d.tags and copy.notes == "important"
    # Delete (catalogue seulement)
    lib.delete(copy.id)
    assert lib.repo.get(copy.id) is None and copy.path and __import__("pathlib").Path(copy.path).exists()
    # Delete définitif
    lib.delete(doc.id, delete_file=True, permanent=True)
    assert not (tmp_path / "Rapport final.pdf").exists()


def test_rename_conflicts(lib, sample_pdf, tmp_path):
    other = tmp_path / "autre.pdf"
    shutil.copy(sample_pdf, other)
    doc = lib.import_file(sample_pdf)
    with pytest.raises(ToolError, match="existe déjà"):
        lib.rename(doc.id, "autre")
    with pytest.raises(ToolError):
        lib.rename(doc.id, "a/b")


def test_search_and_filters(lib, sample_pdf, tmp_path):
    a = lib.import_file(sample_pdf)
    b_path = tmp_path / "facture.pdf"
    lib.create_blank(b_path, pages=2)
    b = lib.repo.get_by_path(str(b_path.resolve()))
    lib.update_details(b.id, tags=["compta"])
    assert [d.id for d in lib.repo.list(search="facture")] == [b.id]
    assert [d.id for d in lib.repo.list(search="lorem")] == [a.id]  # plein texte dans le contenu
    assert [d.id for d in lib.repo.list(search="Page 3 du")] == [a.id]
    assert [d.id for d in lib.repo.list(search="document-de-test")] == [a.id]  # tirets, ponctuation
    assert [d.id for d in lib.repo.list(search="compta")] == [b.id]  # par tag
    assert [d.id for d in lib.repo.list(tag="compta")] == [b.id]
    lib.repo.set_favorite(a.id, True)
    assert [d.id for d in lib.repo.list(favorites_only=True)] == [a.id]
    assert lib.repo.list(sort="pages")[0].id == a.id
    assert dict(lib.repo.tags()) == {"compta": 1}


def test_import_folder_and_errors(lib, sample_pdf, tmp_path):
    folder = tmp_path / "dossier"
    (folder / "sous").mkdir(parents=True)
    shutil.copy(sample_pdf, folder / "a.pdf")
    shutil.copy(sample_pdf, folder / "sous" / "b.pdf")
    (folder / "casse.pdf").write_bytes(b"pas un pdf")
    imported, errors = lib.import_many([folder])
    assert len(imported) == 2 and len(errors) == 1


def test_missing_and_relocate(lib, sample_pdf, tmp_path):
    doc = lib.import_file(sample_pdf)
    moved = tmp_path / "deplace.pdf"
    sample_pdf.rename(moved)
    assert [d.id for d in lib.missing()] == [doc.id]
    with pytest.raises(ToolError, match="n'existe plus"):
        lib.open(doc.id)
    lib.relocate(doc.id, moved)
    assert lib.missing() == []


def test_export_import_catalog(lib, sample_pdf, tmp_path):
    doc = lib.import_file(sample_pdf)
    lib.update_details(doc.id, notes="n", tags=["x"], favorite=True,
                       category_id=lib.repo.add_category("Cat"))
    export = lib.export_catalog(tmp_path / "catalogue.json")
    other = Library(tmp_path / "autre.sqlite3")
    count, errors = other.import_catalog(export)
    d = other.repo.list()[0]
    assert count == 1 and not errors
    assert d.tags == ["x"] and d.is_favorite and d.category == "Cat" and d.notes == "n"


def test_operations_history_hides_passwords(lib):
    lib.repo.log_operation("protect", "Protéger", ["a.pdf"], ["b.pdf"], {"user_password": "s3cret"}, "ok")
    op = lib.repo.operations()[0]
    assert op["params"]["user_password"] == "•••"


def test_settings(lib):
    lib.repo.set_setting("theme", "sombre")
    assert lib.repo.get_setting("theme") == "sombre"
    assert lib.repo.get_setting("absent", 3) == 3
