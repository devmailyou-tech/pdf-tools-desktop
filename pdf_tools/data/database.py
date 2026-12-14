"""Connexion SQLite et migrations de schéma versionnées."""
from __future__ import annotations

import sqlite3
from pathlib import Path

MIGRATIONS: list[str] = [
    # v1 : schéma initial
    """
    CREATE TABLE categories (
        id          INTEGER PRIMARY KEY,
        name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
        color       TEXT NOT NULL DEFAULT '#4C6EF5'
    );
    CREATE TABLE documents (
        id              INTEGER PRIMARY KEY,
        path            TEXT NOT NULL UNIQUE,
        name            TEXT NOT NULL,
        size            INTEGER NOT NULL DEFAULT 0,
        page_count      INTEGER NOT NULL DEFAULT 0,
        title           TEXT NOT NULL DEFAULT '',
        author          TEXT NOT NULL DEFAULT '',
        is_encrypted    INTEGER NOT NULL DEFAULT 0,
        is_favorite     INTEGER NOT NULL DEFAULT 0,
        category_id     INTEGER REFERENCES categories(id) ON DELETE SET NULL,
        notes           TEXT NOT NULL DEFAULT '',
        file_hash       TEXT NOT NULL DEFAULT '',
        created_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
        updated_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
        last_opened_at  TEXT
    );
    CREATE INDEX idx_documents_name ON documents(name COLLATE NOCASE);
    CREATE INDEX idx_documents_opened ON documents(last_opened_at);
    CREATE TABLE tags (
        id      INTEGER PRIMARY KEY,
        name    TEXT NOT NULL UNIQUE COLLATE NOCASE
    );
    CREATE TABLE document_tags (
        document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
        tag_id      INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
        PRIMARY KEY (document_id, tag_id)
    );
    CREATE TABLE operations (
        id          INTEGER PRIMARY KEY,
        tool_id     TEXT NOT NULL,
        tool_name   TEXT NOT NULL,
        inputs      TEXT NOT NULL,
        outputs     TEXT NOT NULL DEFAULT '[]',
        params      TEXT NOT NULL DEFAULT '{}',
        status      TEXT NOT NULL,
        message     TEXT NOT NULL DEFAULT '',
        duration_ms INTEGER NOT NULL DEFAULT 0,
        created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
    );
    CREATE TABLE settings (
        key     TEXT PRIMARY KEY,
        value   TEXT NOT NULL
    );
    """,
    # v2 : recherche plein texte dans le contenu des PDF
    """
    CREATE VIRTUAL TABLE document_text USING fts5(content, tokenize = 'unicode61 remove_diacritics 2');
    """,
]


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    migrate(conn)
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def migrate(conn: sqlite3.Connection) -> None:
    current = schema_version(conn)
    for version, script in enumerate(MIGRATIONS, 1):
        if version <= current:
            continue
        try:
            conn.executescript("BEGIN;" + script + f"PRAGMA user_version = {version}; COMMIT;")
        except sqlite3.Error:
            conn.execute("ROLLBACK") if conn.in_transaction else None
            raise
