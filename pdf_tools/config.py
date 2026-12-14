"""Emplacements des données de l'application (base SQLite, préférences)."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def app_data_dir() -> Path:
    """Dossier de données utilisateur, propre à chaque système d'exploitation."""
    override = os.environ.get("PDF_TOOLS_HOME")
    if override:
        base = Path(override)
    elif sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA", Path.home())) / "PDFTools"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "PDFTools"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "pdf-tools-desktop"
    base.mkdir(parents=True, exist_ok=True)
    return base


def database_path() -> Path:
    return app_data_dir() / "library.sqlite3"


def default_output_dir() -> Path:
    out = Path.home() / "Documents" / "PDF Tools Desktop"
    return out
