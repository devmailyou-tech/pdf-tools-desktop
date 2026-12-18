"""Service de bibliothèque : fait le lien entre les fichiers sur disque et le catalogue SQLite.

Le CRUD du catalogue (base de données) est distinct de la modification du contenu
des PDF, qui est assurée par les outils de `pdf_tools.core`.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

import pymupdf

from ..core.tool import ToolError, unique_path
from ..data.database import connect
from ..data.repository import Document, Repository
from ..i18n import tr

MAX_INDEXED_CHARS = 500_000


def file_hash(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def read_pdf_info(path: Path) -> tuple[dict, str]:
    """Métadonnées et texte (pour l'index plein texte) d'un PDF ; tolère les PDF protégés."""
    info = {"size": path.stat().st_size, "page_count": 0, "title": "", "author": "", "is_encrypted": False}
    text = ""
    try:
        with pymupdf.open(str(path)) as doc:
            info["is_encrypted"] = bool(doc.needs_pass)
            info["page_count"] = doc.page_count
            if not doc.needs_pass:
                meta = doc.metadata or {}
                info["title"] = meta.get("title") or ""
                info["author"] = meta.get("author") or ""
                parts, total = [], 0
                for page in doc:
                    t = page.get_text()
                    parts.append(t)
                    total += len(t)
                    if total > MAX_INDEXED_CHARS:
                        break
                text = "\n".join(parts)[:MAX_INDEXED_CHARS]
    except Exception as exc:
        raise ToolError(tr("{name} n'est pas un PDF lisible : {exc}", name=path.name, exc=exc)) from exc
    return info, text


class Library:
    def __init__(self, db_path: Path | str) -> None:
        self.repo = Repository(connect(db_path))

    # --- Create / Import -------------------------------------------------------------------
    def import_file(self, path: Path | str, *, tags: Iterable[str] = (), category_id: int | None = None) -> Document:
        path = Path(path).resolve()
        if path.suffix.lower() != ".pdf":
            raise ToolError(tr("{name} n'est pas un fichier PDF.", name=path.name))
        if not path.exists():
            raise ToolError(tr("Fichier introuvable : {path}", path=path))
        info, text = read_pdf_info(path)
        existing = self.repo.get_by_path(str(path))
        if existing:
            doc = self.repo.update(existing.id, **info, file_hash=file_hash(path))
        else:
            doc = self.repo.add_document(str(path), path.name, **info, file_hash=file_hash(path),
                                         category_id=category_id)
        self.repo.set_text(doc.id, text)
        if tags:
            self.repo.set_tags(doc.id, [*doc.tags, *tags])
        return self.repo.get(doc.id)

    def import_many(self, paths: Iterable[Path | str], *, recursive: bool = True,
                    progress: Callable[[int, int, str], None] | None = None) -> tuple[list[Document], list[str]]:
        files: list[Path] = []
        for p in map(Path, paths):
            if p.is_dir():
                # Un seul parcours filtré sur l'extension sans tenir compte de la casse : sous Windows,
                # glob("*.pdf") et glob("*.PDF") renvoient les mêmes fichiers (import en double),
                # et ailleurs « .Pdf » serait ignoré.
                found = p.rglob("*") if recursive else p.glob("*")
                files += sorted(f for f in found if f.suffix.lower() == ".pdf" and f.is_file())
            else:
                files.append(p)
        files = list(dict.fromkeys(files))  # un même fichier passé deux fois n'est traité qu'une fois
        imported, errors = [], []
        for i, f in enumerate(files):
            if progress:
                progress(i, len(files), f.name)
            try:
                imported.append(self.import_file(f))
            except ToolError as exc:
                errors.append(str(exc))
        return imported, errors

    def create_blank(self, path: Path | str, pages: int = 1, paper: str = "a4") -> Document:
        path = unique_path(Path(path).with_suffix(".pdf"))
        path.parent.mkdir(parents=True, exist_ok=True)
        doc = pymupdf.open()
        w, h = pymupdf.paper_size(paper)
        for _ in range(max(1, pages)):
            doc.new_page(width=w, height=h)
        doc.set_metadata({"producer": "PDF Tools Desktop", "creationDate": pymupdf.get_pdf_now()})
        doc.save(str(path))
        doc.close()
        return self.import_file(path)

    # --- Read ------------------------------------------------------------------------------
    def open(self, doc_id: int) -> Document:
        doc = self.repo.get(doc_id)
        if not doc:
            raise ToolError(tr("Document introuvable dans la bibliothèque."))
        if not Path(doc.path).exists():
            raise ToolError(tr("Le fichier n'existe plus à l'emplacement {path}. Utilisez « Localiser » ou "
                               "retirez-le du catalogue.", path=doc.path))
        self.repo.touch_opened(doc_id)
        return self.repo.get(doc_id)

    def missing(self) -> list[Document]:
        return [d for d in self.repo.list() if not Path(d.path).exists()]

    # --- Update ----------------------------------------------------------------------------
    def rename(self, doc_id: int, new_name: str) -> Document:
        doc = self._require(doc_id)
        new_name = new_name.strip()
        if not new_name:
            raise ToolError(tr("Le nom ne peut pas être vide."))
        if any(c in new_name for c in '\\/:*?"<>|'):
            raise ToolError(tr("Le nom ne doit pas contenir les caractères \\ / : * ? \" < > |"))
        if not new_name.lower().endswith(".pdf"):
            new_name += ".pdf"
        src = Path(doc.path)
        target = src.with_name(new_name)
        if target == src:
            return doc
        if target.exists() and target.resolve() != src.resolve():
            raise ToolError(tr("Un fichier « {new_name} » existe déjà dans ce dossier.", new_name=new_name))
        src.rename(target)
        return self.repo.update(doc_id, path=str(target.resolve()), name=new_name)

    def relocate(self, doc_id: int, new_path: Path | str) -> Document:
        """Met à jour l'emplacement d'un fichier déplacé hors de l'application."""
        new_path = Path(new_path).resolve()
        info, text = read_pdf_info(new_path)
        doc = self.repo.update(doc_id, path=str(new_path), name=new_path.name, **info)
        self.repo.set_text(doc_id, text)
        return doc

    def refresh(self, doc_id: int) -> Document:
        doc = self._require(doc_id)
        return self.import_file(doc.path)

    def update_details(self, doc_id: int, *, notes: str | None = None, category_id: int | None | str = "keep",
                       tags: Iterable[str] | None = None, favorite: bool | None = None) -> Document:
        fields = {}
        if notes is not None:
            fields["notes"] = notes
        if category_id != "keep":
            fields["category_id"] = category_id
        if favorite is not None:
            fields["is_favorite"] = int(favorite)
        doc = self.repo.update(doc_id, **fields)
        if tags is not None:
            self.repo.set_tags(doc_id, tags)
        return self.repo.get(doc.id)

    # --- Copy ------------------------------------------------------------------------------
    def copy(self, doc_id: int, destination: Path | str | None = None) -> Document:
        doc = self._require(doc_id)
        src = Path(doc.path)
        if destination:
            destination = Path(destination)
            target = destination / src.name if destination.is_dir() else destination
        else:
            target = src.with_name(f"{src.stem} - copie.pdf")
        target = unique_path(target)
        shutil.copy2(src, target)
        new_doc = self.import_file(target, tags=doc.tags, category_id=doc.category_id)
        return self.repo.update(new_doc.id, notes=doc.notes)

    # --- Delete ----------------------------------------------------------------------------
    def delete(self, doc_id: int, *, delete_file: bool = False, permanent: bool = False) -> None:
        """Retire du catalogue ; si `delete_file`, envoie le fichier à la corbeille (ou supprime)."""
        doc = self.repo.get(doc_id)
        if not doc:
            return
        path = Path(doc.path)
        if delete_file and path.exists():
            if permanent:
                path.unlink()
            else:
                from send2trash import send2trash
                send2trash(str(path))
        self.repo.delete(doc_id)

    # --- Import / Export du catalogue -------------------------------------------------------
    def export_catalog(self, target: Path | str) -> Path:
        target = Path(target)
        data = {
            "format": "pdf-tools-catalog",
            "version": 1,
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "categories": [{"name": c["name"], "color": c["color"]} for c in self.repo.categories()],
            "documents": [
                {"path": d.path, "name": d.name, "notes": d.notes, "is_favorite": d.is_favorite,
                 "category": d.category, "tags": d.tags, "file_hash": d.file_hash}
                for d in self.repo.list()
            ],
        }
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return target

    def import_catalog(self, source: Path | str) -> tuple[int, list[str]]:
        try:
            data = json.loads(Path(source).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ToolError(tr("Catalogue illisible : {exc}", exc=exc)) from exc
        if data.get("format") != "pdf-tools-catalog":
            raise ToolError(tr("Ce fichier n'est pas un catalogue PDF Tools Desktop."))
        cat_ids = {c["name"]: self.repo.add_category(c["name"], c.get("color", "#4C6EF5"))
                   for c in data.get("categories", [])}
        count, errors = 0, []
        for item in data.get("documents", []):
            try:
                doc = self.import_file(item["path"], tags=item.get("tags", []),
                                       category_id=cat_ids.get(item.get("category")))
                self.update_details(doc.id, notes=item.get("notes", ""), favorite=item.get("is_favorite", False))
                count += 1
            except ToolError as exc:
                errors.append(str(exc))
        return count, errors

    def _require(self, doc_id: int) -> Document:
        doc = self.repo.get(doc_id)
        if not doc:
            raise ToolError(tr("Document introuvable dans la bibliothèque."))
        if not Path(doc.path).exists():
            raise ToolError(tr("Fichier introuvable : {path}", path=doc.path))
        return doc
