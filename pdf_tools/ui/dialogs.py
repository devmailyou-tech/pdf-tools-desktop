"""Boîtes de message en texte brut : les noms de fichiers et messages d'erreur ne sont jamais interprétés
comme du HTML (un nom de fichier piégé ne peut pas injecter de mise en forme ou de lien)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox


def _box(icon, parent, title, text, buttons=QMessageBox.Ok) -> int:
    box = QMessageBox(icon, title, text, buttons, parent)
    box.setTextFormat(Qt.PlainText)
    return box.exec()


def warning(parent, title: str, text: str) -> None:
    _box(QMessageBox.Warning, parent, title, text)


def information(parent, title: str, text: str) -> None:
    _box(QMessageBox.Information, parent, title, text)


def question(parent, title: str, text: str) -> bool:
    return _box(QMessageBox.Question, parent, title, text, QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes
