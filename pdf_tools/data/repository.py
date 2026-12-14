"""Accès aux données du catalogue (CRUD documents, tags, catégories, historique)."""
from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass, field
from typing import Any, Iterable

SORTS = {
    "name": "d.name COLLATE NOCASE ASC",
    "recent": "COALESCE(d.last_opened_at, '') DESC, d.updated_at DESC",
    "added": "d.created_at DESC, d.id DESC",
    "size": "d.size DESC",
    "pages": "d.page_count DESC",
}
EDITABLE = {"name", "path", "size", "page_count", "title", "author", "is_encrypted", "is_favorite",
            "category_id", "notes", "file_hash"}


@dataclass
class Document:
    id: int
    path: str
    name: str
    size: int = 0
    page_count: int = 0
    title: str = ""
    author: str = ""
    is_encrypted: bool = False
    is_favorite: bool = False
    category_id: int | None = None
    category: str | None = None
    notes: str = ""
    file_hash: str = ""
    created_at: str = ""
    updated_at: str = ""
    last_opened_at: str | None = None
    tags: list[str] = field(default_factory=list)

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Document":
        data = dict(row)
        tags = data.pop("tags", None)
        data["is_encrypted"] = bool(data["is_encrypted"])
        data["is_favorite"] = bool(data["is_favorite"])
        return cls(**data, tags=sorted(tags.split("\x1f")) if tags else [])


class Repository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self._lock = threading.RLock()

    # --- outils internes ---------------------------------------------------------------
    def _exec(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock, self.conn:
            return self.conn.execute(sql, tuple(params))

    _SELECT = """
        SELECT d.*, c.name AS category,
               (SELECT group_concat(t.name, char(31)) FROM document_tags dt
                  JOIN tags t ON t.id = dt.tag_id WHERE dt.document_id = d.id) AS tags
          FROM documents d LEFT JOIN categories c ON c.id = d.category_id
    """

    # --- Documents : Create ------------------------------------------------------------
    def add_document(self, path: str, name: str, **fields: Any) -> Document:
        data = {k: v for k, v in fields.items() if k in EDITABLE}
        cols = ["path", "name", *data]
        cur = self._exec(f"INSERT INTO documents ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                         [path, name, *data.values()])
        return self.get(cur.lastrowid)

    # --- Read ----------------------------------------------------------------------------
    def get(self, doc_id: int) -> Document | None:
        row = self._exec(self._SELECT + " WHERE d.id = ?", [doc_id]).fetchone()
        return Document.from_row(row) if row else None

    def get_by_path(self, path: str) -> Document | None:
        row = self._exec(self._SELECT + " WHERE d.path = ?", [path]).fetchone()
        return Document.from_row(row) if row else None

    def list(self, *, search: str = "", tag: str | None = None, category_id: int | None = None,
             favorites_only: bool = False, recent_only: bool = False, sort: str = "name",
             limit: int | None = None, full_text: bool = True) -> list[Document]:
        where, params = [], []
        if search:
            like = f"%{search}%"
            clause = "(d.name LIKE ? OR d.title LIKE ? OR d.author LIKE ? OR d.notes LIKE ?"
            params += [like] * 4
            clause += " OR EXISTS (SELECT 1 FROM document_tags dt JOIN tags t ON t.id = dt.tag_id " \
                      "WHERE dt.document_id = d.id AND t.name LIKE ?)"
            params.append(like)
            if full_text:
                fts = _fts_query(search)
                if fts:
                    clause += " OR d.id IN (SELECT rowid FROM document_text WHERE document_text MATCH ?)"
                    params.append(fts)
            where.append(clause + ")")
        if tag:
            where.append("EXISTS (SELECT 1 FROM document_tags dt JOIN tags t ON t.id = dt.tag_id "
                         "WHERE dt.document_id = d.id AND t.name = ?)")
            params.append(tag)
        if category_id is not None:
            where.append("d.category_id = ?")
            params.append(category_id)
        if favorites_only:
            where.append("d.is_favorite = 1")
        if recent_only:
            where.append("d.last_opened_at IS NOT NULL")
            sort = "recent"
        sql = self._SELECT + (" WHERE " + " AND ".join(where) if where else "")
        sql += f" ORDER BY {SORTS.get(sort, SORTS['name'])}"
        if limit:
            sql += f" LIMIT {int(limit)}"
        return [Document.from_row(r) for r in self._exec(sql, params).fetchall()]

    def recent(self, limit: int = 20) -> list[Document]:
        return self.list(recent_only=True, limit=limit)

    def count(self) -> int:
        return self._exec("SELECT COUNT(*) FROM documents").fetchone()[0]

    # --- Update --------------------------------------------------------------------------
    def update(self, doc_id: int, **fields: Any) -> Document:
        data = {k: v for k, v in fields.items() if k in EDITABLE}
        if data:
            sets = ", ".join(f"{k} = ?" for k in data)
            self._exec(f"UPDATE documents SET {sets}, updated_at = datetime('now', 'localtime') WHERE id = ?",
                       [*data.values(), doc_id])
        return self.get(doc_id)

    def set_favorite(self, doc_id: int, favorite: bool) -> None:
        self._exec("UPDATE documents SET is_favorite = ? WHERE id = ?", [int(favorite), doc_id])

    def touch_opened(self, doc_id: int) -> None:
        self._exec("UPDATE documents SET last_opened_at = datetime('now', 'localtime') WHERE id = ?", [doc_id])

    def clear_recent(self) -> None:
        self._exec("UPDATE documents SET last_opened_at = NULL")

    def set_text(self, doc_id: int, text: str) -> None:
        with self._lock, self.conn:
            self.conn.execute("DELETE FROM document_text WHERE rowid = ?", [doc_id])
            self.conn.execute("INSERT INTO document_text(rowid, content) VALUES (?, ?)", [doc_id, text])

    # --- Delete --------------------------------------------------------------------------
    def delete(self, doc_id: int) -> None:
        with self._lock, self.conn:
            self.conn.execute("DELETE FROM document_text WHERE rowid = ?", [doc_id])
            self.conn.execute("DELETE FROM documents WHERE id = ?", [doc_id])

    # --- Tags ----------------------------------------------------------------------------
    def tags(self) -> list[tuple[str, int]]:
        rows = self._exec("""SELECT t.name, COUNT(dt.document_id) FROM tags t
                             LEFT JOIN document_tags dt ON dt.tag_id = t.id
                             GROUP BY t.id ORDER BY t.name COLLATE NOCASE""").fetchall()
        return [(r[0], r[1]) for r in rows]

    def set_tags(self, doc_id: int, names: Iterable[str]) -> None:
        clean = sorted({n.strip() for n in names if n and n.strip()}, key=str.lower)
        with self._lock, self.conn:
            self.conn.execute("DELETE FROM document_tags WHERE document_id = ?", [doc_id])
            for name in clean:
                self.conn.execute("INSERT OR IGNORE INTO tags(name) VALUES (?)", [name])
                tag_id = self.conn.execute("SELECT id FROM tags WHERE name = ?", [name]).fetchone()[0]
                self.conn.execute("INSERT OR IGNORE INTO document_tags VALUES (?, ?)", [doc_id, tag_id])
            self.conn.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM document_tags)")

    def add_tag(self, doc_id: int, name: str) -> None:
        doc = self.get(doc_id)
        self.set_tags(doc_id, [*doc.tags, name])

    def remove_tag(self, doc_id: int, name: str) -> None:
        doc = self.get(doc_id)
        self.set_tags(doc_id, [t for t in doc.tags if t.lower() != name.lower()])

    # --- Catégories ----------------------------------------------------------------------
    def categories(self) -> list[dict]:
        rows = self._exec("""SELECT c.id, c.name, c.color, COUNT(d.id) AS count FROM categories c
                             LEFT JOIN documents d ON d.category_id = c.id
                             GROUP BY c.id ORDER BY c.name COLLATE NOCASE""").fetchall()
        return [dict(r) for r in rows]

    def add_category(self, name: str, color: str = "#4C6EF5") -> int:
        name = name.strip()
        if not name:
            raise ValueError("Le nom de la catégorie est vide.")
        self._exec("INSERT OR IGNORE INTO categories(name, color) VALUES (?, ?)", [name, color])
        return self._exec("SELECT id FROM categories WHERE name = ?", [name]).fetchone()[0]

    def rename_category(self, cat_id: int, name: str) -> None:
        self._exec("UPDATE categories SET name = ? WHERE id = ?", [name.strip(), cat_id])

    def delete_category(self, cat_id: int) -> None:
        self._exec("DELETE FROM categories WHERE id = ?", [cat_id])

    # --- Historique des opérations -------------------------------------------------------
    def log_operation(self, tool_id: str, tool_name: str, inputs: list[str], outputs: list[str],
                      params: dict, status: str, message: str = "", duration_ms: int = 0) -> int:
        safe = {k: ("•••" if "password" in k or "passphrase" in k else v) for k, v in params.items()}
        cur = self._exec(
            "INSERT INTO operations(tool_id, tool_name, inputs, outputs, params, status, message, duration_ms) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [tool_id, tool_name, json.dumps(inputs, ensure_ascii=False), json.dumps(outputs, ensure_ascii=False),
             json.dumps(safe, ensure_ascii=False, default=str), status, message, duration_ms])
        return cur.lastrowid

    def operations(self, limit: int = 200) -> list[dict]:
        rows = self._exec("SELECT * FROM operations ORDER BY id DESC LIMIT ?", [limit]).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            for key in ("inputs", "outputs", "params"):
                d[key] = json.loads(d[key])
            result.append(d)
        return result

    def clear_operations(self) -> None:
        self._exec("DELETE FROM operations")

    # --- Préférences ---------------------------------------------------------------------
    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self._exec("SELECT value FROM settings WHERE key = ?", [key]).fetchone()
        return json.loads(row[0]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        self._exec("INSERT INTO settings(key, value) VALUES (?, ?) "
                   "ON CONFLICT(key) DO UPDATE SET value = excluded.value", [key, json.dumps(value)])


def _fts_query(search: str) -> str:
    """Transforme la saisie utilisateur en requête FTS5 sûre (préfixes, ET implicite)."""
    # Même découpage que le tokenizer unicode61 : « ABC-321 » ou « 12/05 » deviennent plusieurs termes.
    import re
    words = re.findall(r"\w+", search)
    return " ".join(f'"{w}"*' for w in words[:32])
