"""Choix de l'éditeur utilisé pour modifier les PDF : éditeur intégré (par défaut), application associée
aux PDF, ou programme choisi (Acrobat, PDF-XChange, LibreOffice Draw…).

Réglage `pdf_editor` : absent / "builtin" = éditeur intégré ; "system" = application par défaut ;
sinon chemin du programme.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox
from ..i18n import tr

EDITOR_SETTING = "pdf_editor"
EDIT_AFTER_SAVE_SETTING = "edit_after_save"
BUILTIN, SYSTEM = "builtin", "system"
MAX_OPEN = 5  # au-delà (traitement par lots), on n'ouvre que les premiers fichiers

_builtin_handler: Callable[[Path], bool] | None = None


def set_builtin_handler(handler: Callable[[Path], bool] | None) -> None:
    """Enregistré par la fenêtre principale : ouvre un fichier dans l'éditeur intégré."""
    global _builtin_handler
    _builtin_handler = handler


def clear_builtin_handler(handler: Callable[[Path], bool]) -> None:
    """Retire `handler` s'il est toujours celui en place (une fenêtre plus récente a pu le remplacer)."""
    if _builtin_handler == handler:
        set_builtin_handler(None)


def configured_editor(repo) -> Path | None:
    """Programme externe choisi par l'utilisateur, s'il existe toujours."""
    value = repo.get_setting(EDITOR_SETTING) if repo else None
    if not value or value in (BUILTIN, SYSTEM):
        return None
    return Path(value) if Path(value).exists() else None


def editor_mode(repo) -> str:
    """« builtin », « system » ou « program ». Un programme désinstallé revient à l'éditeur intégré."""
    value = repo.get_setting(EDITOR_SETTING) if repo else None
    if value == SYSTEM:
        return SYSTEM
    return "program" if configured_editor(repo) else BUILTIN


def uses_builtin(repo) -> bool:
    return editor_mode(repo) == BUILTIN and _builtin_handler is not None


def editor_label(repo) -> str:
    mode = editor_mode(repo)
    if mode == "program":
        return configured_editor(repo).stem
    return tr("application PDF par défaut") if mode == SYSTEM else tr("éditeur intégré")


def _start(editor: Path, path: Path) -> bool:
    if sys.platform == "darwin" and editor.suffix == ".app":
        program, args = "open", ["-a", str(editor), str(path)]
    else:
        program, args = str(editor), [str(path)]
    ok = QProcess.startDetached(program, args)
    return ok[0] if isinstance(ok, tuple) else bool(ok)


def open_in_editor(paths: list[Path], repo) -> list[str]:
    """Ouvre les PDF dans l'éditeur choisi. Renvoie les noms des fichiers qui n'ont pas pu être ouverts.
    L'éditeur intégré ne traite qu'un document à la fois : seul le premier y est ouvert."""
    paths = [Path(p) for p in paths]
    if not paths:
        return []
    mode = editor_mode(repo)
    if mode == BUILTIN and _builtin_handler is not None:
        return [] if _builtin_handler(paths[0]) else [paths[0].name]
    editor = configured_editor(repo)
    failed = []
    for path in paths[:MAX_OPEN]:
        ok = _start(editor, path) if editor else QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        if not ok:
            failed.append(path.name)
    return failed


def choose_editor(repo, parent=None) -> bool:
    """Laisse l'utilisateur choisir l'éditeur PDF. Renvoie True si le réglage a changé."""
    box = QMessageBox(QMessageBox.Question, tr("Éditeur PDF"),
                      tr("Éditeur actuel : {editor_label}.\n\nQuel éditeur utiliser pour modifier les PDF ?",
                         editor_label=editor_label(repo)), parent=parent)
    builtin = box.addButton(tr("Éditeur intégré"), QMessageBox.AcceptRole)
    pick = box.addButton(tr("Autre programme…"), QMessageBox.ActionRole)
    system = box.addButton(tr("Application par défaut"), QMessageBox.ResetRole)
    box.addButton(tr("Annuler"), QMessageBox.RejectRole)
    box.exec()
    clicked = box.clickedButton()
    if clicked is builtin:
        repo.set_setting(EDITOR_SETTING, BUILTIN)
        return True
    if clicked is system:
        repo.set_setting(EDITOR_SETTING, SYSTEM)
        return True
    if clicked is not pick:
        return False
    if sys.platform.startswith("win"):
        start, filt = r"C:\Program Files", tr("Programmes (*.exe)")
    elif sys.platform == "darwin":
        start, filt = "/Applications", tr("Applications (*.app)") + ";;" + tr("Tous les fichiers (*)")
    else:
        start, filt = "/usr/bin", tr("Tous les fichiers (*)")
    path, _ = QFileDialog.getOpenFileName(parent, tr("Choisir l'éditeur PDF"), start, filt)
    if not path:
        return False
    repo.set_setting(EDITOR_SETTING, str(Path(path)))
    return True
