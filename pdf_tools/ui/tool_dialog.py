"""Boîte de dialogue générique d'un outil : formulaire généré à partir des `Param`."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from ..config import default_output_dir
from ..core.tool import Param, Tool
from .external_editor import (
    EDIT_AFTER_SAVE_SETTING, MAX_OPEN, choose_editor, editor_label, open_in_editor, uses_builtin,
)
from .theme import CATEGORY_COLORS
from .workers import ToolRun


def ext_filter(exts: tuple[str, ...]) -> str:
    return f"Fichiers pris en charge ({' '.join('*' + e for e in exts)});;Tous les fichiers (*)"


class ColorButton(QPushButton):
    def __init__(self, value: str) -> None:
        super().__init__()
        self.set_value(value or "#000000")
        self.clicked.connect(self._pick)

    def set_value(self, value: str) -> None:
        self._value = value
        self.setText(value.upper())
        text = "white" if QColor(value).lightness() < 140 else "black"
        self.setStyleSheet(f"background:{value}; color:{text}; border-radius:6px; padding:6px;")

    def value(self) -> str:
        return self._value

    def _pick(self) -> None:
        color = QColorDialog.getColor(QColor(self._value), self, "Couleur")
        if color.isValid():
            self.set_value(color.name())


class FileField(QWidget):
    def __init__(self, param: Param) -> None:
        super().__init__()
        self.param = param
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit(param.default or "")
        browse = QPushButton("Parcourir…")
        browse.clicked.connect(self._browse)
        layout.addWidget(self.edit, 1)
        layout.addWidget(browse)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self.param.label, "", self.param.file_filter or "Tous (*)")
        if path:
            self.edit.setText(path)

    def value(self) -> str:
        return self.edit.text().strip()


def make_editor(param: Param) -> tuple[QWidget, callable]:
    """Crée le widget adapté au type du paramètre et renvoie (widget, lecteur de valeur)."""
    k = param.kind
    if k == "bool":
        w = QCheckBox()
        w.setChecked(bool(param.default))
        return w, w.isChecked
    if k == "choice":
        w = QComboBox()
        w.addItems(list(param.choices))
        w.setCurrentText(str(param.default))
        return w, w.currentText
    if k == "int":
        w = QSpinBox()
        w.setRange(int(param.minimum if param.minimum is not None else -10**6),
                   int(param.maximum if param.maximum is not None else 10**6))
        w.setValue(int(param.default or 0))
        return w, w.value
    if k == "float":
        w = QDoubleSpinBox()
        w.setDecimals(2)
        w.setRange(param.minimum if param.minimum is not None else -1e6,
                   param.maximum if param.maximum is not None else 1e6)
        w.setSingleStep(0.05 if (param.maximum or 0) <= 1 else 1)
        w.setValue(float(param.default or 0))
        return w, w.value
    if k == "text":
        w = QPlainTextEdit(param.default or "")
        w.setFixedHeight(70)
        return w, w.toPlainText
    if k == "color":
        w = ColorButton(param.default)
        return w, w.value
    if k == "file":
        w = FileField(param)
        return w, w.value
    w = QLineEdit("" if param.default is None else str(param.default))
    if k == "password":
        w.setEchoMode(QLineEdit.Password)
    if k == "pages":
        w.setPlaceholderText("toutes les pages")
    return w, w.text


class ToolDialog(QDialog):
    outputs_ready = Signal(list)  # chemins produits

    def __init__(self, tool: Tool, files: list[Path] | None = None, repo=None, parent=None) -> None:
        super().__init__(parent)
        self.tool, self.repo, self.run_handle = tool, repo, None
        self.setWindowTitle(tool.name)
        area = self.screen().availableGeometry()
        self.resize(min(680, area.width() - 40), min(780, area.height() - 60))
        self.setAcceptDrops(True)

        root = QVBoxLayout(self)
        color = CATEGORY_COLORS.get(tool.category, "#E5322D")
        header = QLabel(f"<span style='color:{color}; font-size:9pt; font-weight:600'>{tool.category.upper()}</span>"
                        f"<br><span style='font-size:15pt; font-weight:700'>{tool.name}</span>")
        desc = QLabel(tool.description)
        desc.setWordWrap(True)
        desc.setObjectName("Muted")
        root.addWidget(header)
        root.addWidget(desc)

        # --- Fichiers d'entrée ---
        if tool.min_inputs > 0:
            mode = "fichiers (traités ensemble, dans cet ordre)" if tool.input_mode == "multi" else \
                "fichiers (plusieurs = traitement par lots)"
            root.addWidget(self._section(f"Fichiers d'entrée — {mode}"))
            self.file_list = QListWidget()
            self.file_list.setDragDropMode(QAbstractItemView.InternalMove)
            self.file_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
            self.file_list.setMinimumHeight(60)
            self.file_list.setMaximumHeight(140 if tool.params else 260)
            root.addWidget(self.file_list)
            row = QHBoxLayout()
            for label, slot in (("Ajouter…", self._add_files), ("Retirer", self._remove_files),
                                ("▲", lambda: self._move(-1)), ("▼", lambda: self._move(1))):
                b = QPushButton(label)
                b.clicked.connect(slot)
                row.addWidget(b)
            row.addStretch()
            self.count_label = QLabel()
            self.count_label.setObjectName("Muted")
            row.addWidget(self.count_label)
            root.addLayout(row)
            for f in files or []:
                self.add_file(Path(f))
            self._update_count()
        else:
            self.file_list = None

        # --- Paramètres ---
        self.readers = {}
        if tool.params:
            root.addWidget(self._section("Options"))
            form_host = QWidget()
            form = QFormLayout(form_host)
            form.setLabelAlignment(Qt.AlignRight)
            for p in tool.params:
                editor, reader = make_editor(p)
                if p.help:
                    editor.setToolTip(p.help)
                self.readers[p.name] = reader
                label = QLabel(p.label + (" *" if p.required else ""))
                label.setWordWrap(True)
                if p.help:
                    box = QWidget()
                    v = QVBoxLayout(box)
                    v.setContentsMargins(0, 0, 0, 0)
                    v.setSpacing(2)
                    v.addWidget(editor)
                    hint = QLabel(p.help)
                    hint.setObjectName("Muted")
                    hint.setWordWrap(True)
                    hint.setStyleSheet("font-size:8pt")
                    v.addWidget(hint)
                    form.addRow(label, box)
                else:
                    form.addRow(label, editor)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(form_host)
            scroll.setFrameShape(QScrollArea.NoFrame)
            scroll.setObjectName("ToolsScroll")  # fond transparent
            form_host.setObjectName("ToolsHost")
            scroll.setMinimumHeight(min(form_host.sizeHint().height(), 120))
            root.addWidget(scroll, 1)

        # --- Sortie ---
        root.addWidget(self._section("Destination"))
        out_row = QHBoxLayout()
        last = repo.get_setting("output_dir") if repo else None
        self.out_edit = QLineEdit(last or str(default_output_dir()))
        browse = QPushButton("Choisir…")
        browse.clicked.connect(self._choose_output)
        out_row.addWidget(self.out_edit, 1)
        out_row.addWidget(browse)
        root.addLayout(out_row)
        self.add_to_library = QCheckBox("Ajouter les PDF produits à la bibliothèque")
        self.add_to_library.setChecked(True)
        self.open_folder = QCheckBox("Ouvrir le dossier de destination à la fin")
        root.addWidget(self.add_to_library)
        root.addWidget(self.open_folder)
        edit_row = QHBoxLayout()
        self.edit_after = QCheckBox("Modifier le PDF produit dans l'éditeur à la fin")
        self.edit_after.setChecked(bool(repo.get_setting(EDIT_AFTER_SAVE_SETTING, False)) if repo else False)
        if repo:
            self.edit_after.toggled.connect(lambda on: repo.set_setting(EDIT_AFTER_SAVE_SETTING, on))
        self.editor_btn = QPushButton()
        self.editor_btn.setFlat(True)
        self.editor_btn.setCursor(Qt.PointingHandCursor)
        self.editor_btn.setToolTip("Choisir le programme utilisé pour modifier les PDF")
        self.editor_btn.setEnabled(repo is not None)
        self.editor_btn.clicked.connect(self._choose_editor)
        self._update_editor_btn()
        edit_row.addWidget(self.edit_after)
        edit_row.addWidget(self.editor_btn)
        edit_row.addStretch()
        root.addLayout(edit_row)

        # --- Progression ---
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self._last_message = ""
        self.status = QLabel("Prêt.")
        self.status.setTextFormat(Qt.RichText)
        self.status.setObjectName("Muted")
        self.status.setWordWrap(True)
        root.addWidget(self.progress)
        root.addWidget(self.status)

        buttons = QHBoxLayout()
        buttons.addStretch()
        self.cancel_btn = QPushButton("Fermer")
        self.cancel_btn.clicked.connect(self._cancel_or_close)
        self.run_btn = QPushButton(f"Lancer : {tool.name}")
        self.run_btn.setObjectName("Primary")
        self.run_btn.clicked.connect(self.start)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.run_btn)
        root.addLayout(buttons)

    # --- Éditeur externe ---
    def _update_editor_btn(self) -> None:
        self.editor_btn.setText(f"Éditeur : {editor_label(self.repo)}…")

    def _choose_editor(self) -> None:
        if choose_editor(self.repo, self):
            self._update_editor_btn()

    def _open_in_editor(self, pdfs: list[Path]) -> str:
        """Ouvre les PDF produits dans l'éditeur ; renvoie une note à afficher (vide si tout va bien)."""
        from html import escape

        builtin = uses_builtin(self.repo)
        failed = open_in_editor(pdfs, self.repo)
        notes = []
        if builtin and len(pdfs) > 1:
            notes.append("L'éditeur intégré ouvre un document à la fois : seul le premier a été ouvert.")
        elif len(pdfs) > MAX_OPEN:
            notes.append(f"Seuls les {MAX_OPEN} premiers PDF ont été ouverts dans l'éditeur.")
        if failed:
            notes.append("Impossible d'ouvrir dans l'éditeur : " + ", ".join(failed))
        return "".join(f"<br><span style='color:#B45309'>⚠ {escape(n)}</span>" for n in notes)

    # --- Gestion des fichiers ---
    def _section(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("SectionTitle")
        return label

    def add_file(self, path: Path) -> None:
        if self.file_list is None:
            return
        if path.suffix.lower() not in self.tool.accepts:
            return
        existing = {self.file_list.item(i).data(Qt.UserRole) for i in range(self.file_list.count())}
        if str(path) in existing:
            return
        item = QListWidgetItem(f"{path.name}    —    {path.parent}")
        item.setData(Qt.UserRole, str(path))
        self.file_list.addItem(item)
        self._update_count()

    def files(self) -> list[Path]:
        if self.file_list is None:
            return []
        return [Path(self.file_list.item(i).data(Qt.UserRole)) for i in range(self.file_list.count())]

    def _update_count(self) -> None:
        if self.file_list is not None:
            n = self.file_list.count()
            self.count_label.setText(f"{n} fichier(s)")

    def _add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Ajouter des fichiers", "", ext_filter(self.tool.accepts))
        for p in paths:
            self.add_file(Path(p))

    def _remove_files(self) -> None:
        for item in self.file_list.selectedItems():
            self.file_list.takeItem(self.file_list.row(item))
        self._update_count()

    def _move(self, delta: int) -> None:
        row = self.file_list.currentRow()
        new = row + delta
        if row < 0 or not 0 <= new < self.file_list.count():
            return
        item = self.file_list.takeItem(row)
        self.file_list.insertItem(new, item)
        self.file_list.setCurrentRow(new)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            self.add_file(Path(url.toLocalFile()))

    def _choose_output(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Dossier de destination", self.out_edit.text())
        if d:
            self.out_edit.setText(d)

    # --- Exécution ---
    def params(self) -> dict:
        return {name: read() for name, read in self.readers.items()}

    def start(self) -> None:
        out_dir = Path(self.out_edit.text().strip() or default_output_dir())
        if self.repo:
            self.repo.set_setting("output_dir", str(out_dir))
        self.run_handle = ToolRun(self.tool, self.files(), out_dir, self.params(), self.repo)
        self.run_handle.signals.progress.connect(self._on_progress)
        self.run_handle.signals.finished.connect(self._on_finished)
        self.run_handle.signals.failed.connect(self._on_failed)
        self._set_running(True)
        self._last_message = ""
        self.status.setText("Traitement en cours…")
        self.progress.setValue(0)
        self.run_handle.start()

    def _set_running(self, running: bool) -> None:
        self.run_btn.setEnabled(not running)
        self.cancel_btn.setText("Annuler" if running else "Fermer")

    def is_running(self) -> bool:
        return self.run_handle is not None and not self.run_btn.isEnabled()

    def _cancel_or_close(self) -> None:
        if self.is_running():
            self.run_handle.cancel()
            self.status.setText("Annulation…")
        else:
            self.reject()

    def reject(self) -> None:
        # Échap ou fermeture pendant un traitement : on annule proprement au lieu d'abandonner le thread.
        if self.is_running():
            self.run_handle.cancel()
            self.status.setText("Annulation… la fenêtre se fermera à la fin de l'étape en cours.")
            self._close_when_done = True
            return
        super().reject()

    def closeEvent(self, event) -> None:
        if self.is_running():
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)

    def _on_progress(self, fraction: float, message: str) -> None:
        self.progress.setValue(int(max(0.0, min(1.0, fraction)) * 1000))
        if message:
            self._last_message = message
            self.status.setText(message)

    def _on_finished(self, outputs: list) -> None:
        self._set_running(False)
        if getattr(self, "_close_when_done", False):
            if self.add_to_library.isChecked():
                self.outputs_ready.emit([Path(p) for p in outputs if Path(p).suffix.lower() == ".pdf"])
            super().reject()
            return
        self.progress.setValue(1000)
        outputs = [Path(p) for p in outputs]
        folder = outputs[0].parent if outputs else Path(self.out_edit.text())
        from html import escape

        # Les noms de fichiers viennent de l'extérieur : toujours échappés avant affichage en texte riche.
        names = "<br>".join(f"• {escape(p.name)}" for p in outputs[:8]) + ("<br>…" if len(outputs) > 8 else "")
        last = self._last_message
        previous = escape(last) if last and last not in ("Terminé", "Traitement en cours…") else ""
        warnings = self.run_handle.warnings if self.run_handle else []
        if warnings:
            previous = "<span style='color:#B45309'>⚠ " + "<br>⚠ ".join(escape(w) for w in warnings[:6]) + "</span>"
        self.status.setText(f"<b>✓ Terminé</b> — {len(outputs)} fichier(s) dans "
                            f"<a href='{escape(QUrl.fromLocalFile(str(folder)).toString(), quote=True)}'>"
                            f"{escape(str(folder))}</a>"
                            f"{'<br>' + previous if previous else ''}<br>{names}")
        self.status.setOpenExternalLinks(True)
        pdfs = [p for p in outputs if p.suffix.lower() == ".pdf"]
        if self.add_to_library.isChecked():
            self.outputs_ready.emit(pdfs)
        if self.open_folder.isChecked():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        if self.edit_after.isChecked() and pdfs:
            builtin = uses_builtin(self.repo)
            note = self._open_in_editor(pdfs)
            if builtin and not note:
                self.accept()  # le document s'affiche dans l'éditeur intégré, derrière cette fenêtre
                return
            if note:
                self.status.setText(self.status.text() + note)

    def _on_failed(self, message: str, cancelled: bool) -> None:
        self._set_running(False)
        if getattr(self, "_close_when_done", False):
            super().reject()
            return
        self.progress.setValue(0)
        from html import escape
        self.status.setText(("⚠ " if cancelled else "✗ ") + escape(message.splitlines()[0]))
        if not cancelled:
            box = QMessageBox(QMessageBox.Warning, self.tool.name, message, parent=self)
            box.setTextFormat(Qt.PlainText)
            box.exec()
