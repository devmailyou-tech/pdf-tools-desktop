"""Boîte de dialogue générique d'un outil : formulaire généré à partir des `Param`."""
from __future__ import annotations

from html import escape
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractSpinBox, QCheckBox, QColorDialog, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QProgressBar,
    QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from ..config import default_output_dir
from ..core.tool import Param, Tool
from .external_editor import (
    EDIT_AFTER_SAVE_SETTING, MAX_OPEN, choose_editor, editor_label, open_in_editor, uses_builtin,
)
from .icons import icon, tool_badge
from .theme import MUTED
from .workers import ToolRun
from ..i18n import tr


def ext_filter(exts: tuple[str, ...]) -> str:
    return (tr("Fichiers pris en charge ({patterns})", patterns=" ".join("*" + e for e in exts)) + ";;"
            + tr("Tous les fichiers (*)"))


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
        color = QColorDialog.getColor(QColor(self._value), self, tr("Couleur"))
        if color.isValid():
            self.set_value(color.name())


class FileField(QWidget):
    def __init__(self, param: Param) -> None:
        super().__init__()
        self.param = param
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit(param.default or "")
        browse = QPushButton(tr("Parcourir…"))
        browse.clicked.connect(self._browse)
        layout.addWidget(self.edit, 1)
        layout.addWidget(browse)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr(self.param.label), "",
                                              tr(self.param.file_filter or "Tous les fichiers (*)"))
        if path:
            self.edit.setText(path)

    def value(self) -> str:
        return self.edit.text().strip()


def make_editor(param: Param) -> tuple[QWidget, callable]:
    """Crée le widget adapté au type du paramètre et renvoie (widget, lecteur de valeur)."""
    k = param.kind
    if k == "bool":
        w = QCheckBox(tr(param.label))
        w.setChecked(bool(param.default))
        return w, w.isChecked
    if k == "choice":
        w = QComboBox()
        for choice in param.choices:  # libellé traduit, valeur d'origine transmise à l'outil
            w.addItem(tr(choice), choice)
        w.setCurrentIndex(max(0, w.findData(param.default)))
        return w, w.currentData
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
        w.setPlaceholderText(tr("ex. : 1-3, 5") if param.required else tr("toutes les pages"))
    return w, w.text


class _WheelGuard(QObject):
    """La molette fait défiler le formulaire ; elle ne change pas au passage la valeur d'un champ survolé."""

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Wheel and not watched.hasFocus():
            event.ignore()
            return True
        return False


class FileList(QListWidget):
    """Liste des fichiers à traiter ; vide, elle devient une zone de dépôt cliquable."""
    browse_requested = Signal()

    def __init__(self, formats: str) -> None:
        super().__init__()
        self._formats = formats
        self.setObjectName("FileList")
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.ElideMiddle)
        self.refresh()

    def refresh(self) -> None:
        empty = not self.count()
        if self.property("empty") != empty:
            self.setProperty("empty", empty)
            self.style().unpolish(self)
            self.style().polish(self)
            self.viewport().setCursor(Qt.PointingHandCursor if empty else Qt.ArrowCursor)
        row = max(self.sizeHintForRow(0), 30) if not empty else 0
        self.setFixedHeight(96 if empty else min(self.count(), 5) * row + 14)
        self.viewport().update()

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        if event.button() == Qt.LeftButton and not self.count():
            self.browse_requested.emit()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.count():
            return
        painter = QPainter(self.viewport())
        area = self.viewport().rect().adjusted(10, 0, -10, 0)
        half = area.height() // 2
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(area.adjusted(0, 0, 0, -half), int(Qt.AlignHCenter | Qt.AlignBottom | Qt.TextWordWrap),
                         tr("Glissez vos fichiers ici, ou cliquez pour les choisir"))
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor(MUTED))
        painter.drawText(area.adjusted(0, half + 3, 0, 0), int(Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap), self._formats)


class OptionsForm(QWidget):
    """Formulaire d'un outil : libellé au-dessus du champ, champs courts côte à côte quand la largeur le permet."""
    _SHORT = ("int", "float", "choice", "color", "password")

    def __init__(self, params: list[Param]) -> None:
        super().__init__()
        self.readers: dict[str, callable] = {}
        self.editors: dict[str, QWidget] = {}
        self._fields: list[tuple[Param, QWidget]] = []
        self._columns = 0
        self._guard = _WheelGuard(self)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(14)
        self._grid.setVerticalSpacing(12)
        for param in params:
            editor, self.readers[param.name] = make_editor(param)
            self.editors[param.name] = editor
            editor.setAccessibleName(tr(param.label))
            if isinstance(editor, QComboBox | QAbstractSpinBox):
                editor.setFocusPolicy(Qt.StrongFocus)
                editor.installEventFilter(self._guard)
            field = QWidget(self)
            column = QVBoxLayout(field)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(4)
            if param.kind != "bool":  # une case à cocher porte déjà son libellé
                label = QLabel(tr(param.label) + (" *" if param.required else ""))
                label.setObjectName("FieldLabel")
                label.setWordWrap(True)
                label.setBuddy(editor)
                column.addWidget(label)
            column.addWidget(editor)
            if param.help:
                hint = QLabel(tr(param.help))
                hint.setObjectName("FieldHint")
                hint.setWordWrap(True)
                column.addWidget(hint)
            column.addStretch()
            self._fields.append((param, field))
        for name in {p.visible_when[0] for p in params if p.visible_when}:
            self.editors[name].currentTextChanged.connect(lambda _text: self._arrange())
        self._arrange()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if (2 if self.width() >= 440 else 1) != self._columns:
            self._arrange()

    def is_shown(self, param: Param) -> bool:
        if not param.visible_when:
            return True
        name, values = param.visible_when
        return self.readers[name]() in values

    def _arrange(self) -> None:
        self._columns = 2 if self.width() >= 440 else 1
        while self._grid.count():
            self._grid.takeAt(0)
        row = column = 0
        for param, field in self._fields:
            shown = self.is_shown(param)
            field.setVisible(shown)
            if not shown:
                continue
            if self._columns == 2 and param.kind in self._SHORT:
                self._grid.addWidget(field, row, column)
                row, column = (row + 1, 0) if column else (row, 1)
            else:
                row, column = (row + 1, 0) if column else (row, 0)
                self._grid.addWidget(field, row, 0, 1, self._columns)
                row += 1
        for c in range(2):
            self._grid.setColumnStretch(c, int(c < self._columns))


class ToolDialog(QDialog):
    outputs_ready = Signal(list)    # chemins produits
    open_requested = Signal(str)     # PDF à afficher dans le lecteur

    def __init__(self, tool: Tool, files: list[Path] | None = None, repo=None, parent=None) -> None:
        super().__init__(parent)
        self.tool, self.repo, self.run_handle = tool, repo, None
        self._running = self._shown = False
        self._has_viewer = hasattr(parent, "open_in_viewer")
        self._outputs: list[Path] = []
        self._last_message = ""
        self._final_message = ""
        self.setWindowTitle(tr(tool.name))
        self.setAcceptDrops(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        body_host = QWidget()
        body_host.setObjectName("ToolsHost")
        body = QVBoxLayout(body_host)
        body.setContentsMargins(20, 18, 20, 18)
        body.setSpacing(12)
        body.addLayout(self._build_header())
        missing = tool.missing()
        if missing:
            banner = QLabel(tr("<b>{program} nécessaire.</b> Cet outil ne fonctionnera pas tant que ce logiciel "
                               "n'est pas installé sur cet ordinateur.", program=escape(tr(missing))))
            banner.setObjectName("Banner")
            banner.setWordWrap(True)
            body.addWidget(banner)
        if tool.min_inputs > 0:
            body.addWidget(self._build_files(files or []))
        else:
            self.file_list = None
        self.form = OptionsForm(tool.params)
        if tool.params:
            card, inner = self._card(tr("Options"))
            inner.addWidget(self.form)
            body.addWidget(card)
        body.addWidget(self._build_destination())
        body.addStretch()
        scroll = QScrollArea()
        scroll.setObjectName("ToolsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(body_host)
        root.addWidget(scroll, 1)
        root.addWidget(self._build_footer())

        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.run_btn.setDefault(True)  # Entrée lance l'outil, et non « Ajouter… »
        self.setMinimumSize(380, 360)
        self._body, self._footer = body_host, root.itemAt(1).widget()
        self._fit()

    def _fit(self) -> None:
        """Hauteur juste suffisante pour tout montrer, dans la limite de l'écran."""
        area = self.screen().availableGeometry()
        width = min(660, area.width() - 40)
        self.ensurePolished()
        self.resize(width, self.height())
        self.layout().activate()
        self._body.layout().activate()
        height = self._body.layout().totalHeightForWidth(width - 12) + self._footer.sizeHint().height() + 4
        self.resize(width, max(360, min(height, 820, area.height() - 60)))

    def showEvent(self, event) -> None:
        if not event.spontaneous() and not self._shown:
            self._shown = True
            self._fit()  # les tailles ne sont exactes qu'une fois le style appliqué
        super().showEvent(event)

    # --- Construction ---
    def _card(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("Panel")
        inner = QVBoxLayout(card)
        inner.setContentsMargins(16, 12, 16, 14)
        inner.setSpacing(10)
        if title:
            label = QLabel(title)
            label.setObjectName("CardTitle")
            inner.addWidget(label)
        return card, inner

    def _build_header(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(14)
        picture = QLabel()
        picture.setPixmap(tool_badge(self.tool.id, self.tool.category, 46))
        title = QLabel(tr(self.tool.name))
        title.setStyleSheet("font-size:15pt; font-weight:700")
        title.setWordWrap(True)
        desc = QLabel(tr(self.tool.description))
        desc.setWordWrap(True)
        desc.setObjectName("Muted")
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(title)
        texts.addWidget(desc)
        row.addWidget(picture, 0, Qt.AlignTop)
        row.addLayout(texts, 1)
        return row

    def _build_files(self, files: list[Path]) -> QFrame:
        multi = self.tool.input_mode == "multi"
        card, inner = self._card("")
        head = QHBoxLayout()
        title = QLabel(tr("Fichiers"))
        title.setObjectName("CardTitle")
        self.count_label = QLabel()
        self.count_label.setObjectName("Muted")
        head.addWidget(title)
        head.addWidget(self.count_label, 1)
        add = QPushButton(icon("add"), tr("Ajouter…"))
        add.clicked.connect(self._add_files)
        head.addWidget(add)
        self.remove_btn = QPushButton(icon("delete"), "")
        self.remove_btn.setToolTip(tr("Retirer de la liste (le fichier n'est pas supprimé)"))
        self.remove_btn.clicked.connect(self._remove_files)
        self.up_btn, self.down_btn = QPushButton(icon("up"), ""), QPushButton(icon("down"), "")
        self.up_btn.setToolTip(tr("Monter"))
        self.down_btn.setToolTip(tr("Descendre"))
        self.up_btn.clicked.connect(lambda: self._move(-1))
        self.down_btn.clicked.connect(lambda: self._move(1))
        for button in (self.remove_btn, self.up_btn, self.down_btn):
            button.setAccessibleName(button.toolTip())
            head.addWidget(button)
        for button in (self.up_btn, self.down_btn):
            button.setVisible(multi)  # l'ordre ne compte que si les fichiers sont traités ensemble
        inner.addLayout(head)
        self.file_list = FileList(tr("Formats : {formats}",
                                     formats=", ".join(e.lstrip(".").upper() for e in self.tool.accepts)))
        self.file_list.browse_requested.connect(self._add_files)
        self.file_list.itemSelectionChanged.connect(self._update_count)
        inner.addWidget(self.file_list)
        for f in files:
            self.add_file(Path(f))
        self._update_count()
        return card

    def _build_destination(self) -> QFrame:
        card, inner = self._card(tr("Enregistrer dans"))
        row = QHBoxLayout()
        last = self.repo.get_setting("output_dir") if self.repo else None
        self.out_edit = QLineEdit(last or str(default_output_dir()))
        self.out_edit.setAccessibleName(tr("Dossier de destination"))
        browse = QPushButton(tr("Choisir…"))
        browse.clicked.connect(self._choose_output)
        row.addWidget(self.out_edit, 1)
        row.addWidget(browse)
        inner.addLayout(row)
        self.add_to_library = QCheckBox(tr("Ajouter les PDF produits à la bibliothèque"))
        self.add_to_library.setChecked(True)
        self.open_folder = QCheckBox(tr("Ouvrir le dossier de destination à la fin"))
        self.edit_after = QCheckBox(tr("Modifier le PDF produit dans l'éditeur à la fin"))
        self.edit_after.setChecked(bool(self.repo.get_setting(EDIT_AFTER_SAVE_SETTING, False)) if self.repo else False)
        if self.repo:
            self.edit_after.toggled.connect(lambda on: self.repo.set_setting(EDIT_AFTER_SAVE_SETTING, on))
        self.editor_btn = QPushButton()
        self.editor_btn.setFlat(True)
        self.editor_btn.setCursor(Qt.PointingHandCursor)
        self.editor_btn.setToolTip(tr("Choisir le programme utilisé pour modifier les PDF"))
        self.editor_btn.clicked.connect(self._choose_editor)
        self._update_editor_btn()
        self.editor_btn.setVisible(self.repo is not None and self.edit_after.isChecked())
        self.edit_after.toggled.connect(lambda on: self.editor_btn.setVisible(on and self.repo is not None))
        inner.addWidget(self.add_to_library)
        inner.addWidget(self.open_folder)
        inner.addWidget(self.edit_after)
        inner.addWidget(self.editor_btn, 0, Qt.AlignLeft)
        return card

    def _build_footer(self) -> QFrame:
        footer = QFrame()
        footer.setObjectName("DialogFooter")
        layout = QVBoxLayout(footer)
        layout.setContentsMargins(20, 12, 20, 12)
        layout.setSpacing(10)
        self.progress = QProgressBar()
        self.progress.setObjectName("Thin")
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1000)
        self.progress.hide()
        self.status = QLabel()
        self.status.setObjectName("Status")
        self.status.setTextFormat(Qt.RichText)
        self.status.setWordWrap(True)
        self.status.hide()
        layout.addWidget(self.status)
        layout.addWidget(self.progress)
        row = QHBoxLayout()
        self.open_btn = QPushButton(tr("Ouvrir le résultat"))
        self.open_btn.clicked.connect(self._open_result)
        self.folder_btn = QPushButton(icon("folder"), tr("Dossier"))
        self.folder_btn.setToolTip(tr("Ouvrir le dossier du résultat"))
        self.folder_btn.clicked.connect(self._open_result_folder)
        for button in (self.open_btn, self.folder_btn):
            button.hide()
            row.addWidget(button)
        row.addStretch()
        self.cancel_btn = QPushButton(tr("Fermer"))
        self.cancel_btn.clicked.connect(self._cancel_or_close)
        self.run_btn = QPushButton(tr("Lancer"))
        self.run_btn.setObjectName("Primary")
        self.run_btn.clicked.connect(self.start)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.run_btn)
        layout.addLayout(row)
        return footer

    def _say(self, html: str, kind: str = "info") -> None:
        """Message du bas de fenêtre ; `kind` : info, ok, warning ou error."""
        self.status.setText(html)
        self.status.setVisible(bool(html))
        if self.status.property("kind") != kind:
            self.status.setProperty("kind", kind)
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)

    # --- Éditeur externe ---
    def _update_editor_btn(self) -> None:
        self.editor_btn.setText(tr("Éditeur : {editor}…", editor=editor_label(self.repo)))

    def _choose_editor(self) -> None:
        if choose_editor(self.repo, self):
            self._update_editor_btn()

    def _open_in_editor(self, pdfs: list[Path]) -> str:
        """Ouvre les PDF produits dans l'éditeur ; renvoie une note à afficher (vide si tout va bien)."""
        builtin = uses_builtin(self.repo)
        failed = open_in_editor(pdfs, self.repo)
        notes = []
        if builtin and len(pdfs) > 1:
            notes.append(tr("L'éditeur intégré ouvre un document à la fois : seul le premier a été ouvert."))
        elif len(pdfs) > MAX_OPEN:
            notes.append(tr("Seuls les {n} premiers PDF ont été ouverts dans l'éditeur.", n=MAX_OPEN))
        if failed:
            notes.append(tr("Impossible d'ouvrir dans l'éditeur : ") + ", ".join(failed))
        return "".join(f"<br><span style='color:#B45309'>⚠ {escape(n)}</span>" for n in notes)

    # --- Gestion des fichiers ---
    def add_file(self, path: Path) -> bool:
        """Ajoute un fichier à la liste ; renvoie False si l'outil ne sait pas le traiter."""
        if self.file_list is None or path.suffix.lower() not in self.tool.accepts:
            return False
        if path not in self.files():
            item = QListWidgetItem(icon("viewer", MUTED), path.name)
            item.setData(Qt.UserRole, str(path))
            item.setToolTip(str(path))
            self.file_list.addItem(item)
            self._update_count()
        return True

    def _add_paths(self, paths: list[Path]) -> None:
        refused = [p.name for p in paths if not self.add_file(p)]
        if refused and self.file_list is not None:
            names = ", ".join(refused[:4]) + ("…" if len(refused) > 4 else "")
            self._say(tr("Format non pris en charge par cet outil : {names}", names=escape(names)), "warning")
        elif not self._running and self.status.property("kind") in ("error", "warning"):
            self._say("")

    def files(self) -> list[Path]:
        if self.file_list is None:
            return []
        return [Path(self.file_list.item(i).data(Qt.UserRole)) for i in range(self.file_list.count())]

    def _update_count(self) -> None:
        if self.file_list is not None:
            n = self.file_list.count()
            batch = n > 1 and self.tool.input_mode != "multi"
            text = "" if not n else tr("1 fichier") if n == 1 else tr("{n} fichiers", n=n)
            self.count_label.setText(text + (tr(", traités l'un après l'autre") if batch else ""))
            self.file_list.refresh()
            selected = bool(self.file_list.selectedItems())
            self.remove_btn.setEnabled(selected or n == 1)
            self.up_btn.setEnabled(selected and n > 1)
            self.down_btn.setEnabled(selected and n > 1)

    def _add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Ajouter des fichiers"), "", ext_filter(self.tool.accepts))
        self._add_paths([Path(p) for p in paths])

    def _remove_files(self) -> None:
        everything = [self.file_list.item(0)] if self.file_list.count() == 1 else []
        for item in self.file_list.selectedItems() or everything:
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
        self._add_paths([Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()])

    def _choose_output(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Dossier de destination"), self.out_edit.text())
        if d:
            self.out_edit.setText(d)

    # --- Exécution ---
    def params(self) -> dict:
        return {name: read() for name, read in self.form.readers.items()}

    def _problem(self) -> str:
        """Ce qui empêche de lancer l'outil (le champ à remplir reçoit le curseur), ou une chaîne vide."""
        count, needed = len(self.files()), self.tool.min_inputs
        if count < needed:
            return tr("Ajoutez un fichier à traiter.") if needed == 1 else tr("Ajoutez au moins {n} fichiers.", n=needed)
        for param in self.tool.params:
            value = self.form.readers[param.name]()
            if param.required and not (value.strip() if isinstance(value, str) else value):
                self.form.editors[param.name].setFocus()
                return tr("Remplissez le champ « {label} ».", label=escape(tr(param.label)))
        return ""

    def start(self) -> None:
        if self._running:
            return
        self._show_result_buttons([])
        problem = self._problem()
        if problem:
            self._say(problem, "error")
            return
        out_dir = Path(self.out_edit.text().strip() or default_output_dir())
        if self.repo:
            self.repo.set_setting("output_dir", str(out_dir))
        self.run_handle = ToolRun(self.tool, self.files(), out_dir, self.params(), self.repo)
        self.run_handle.signals.progress.connect(self._on_progress)
        self.run_handle.signals.finished.connect(self._on_finished)
        self.run_handle.signals.failed.connect(self._on_failed)
        self._set_running(True)
        self._last_message = self._final_message = ""
        self._say(tr("Traitement en cours…"))
        self.progress.setValue(0)
        self.run_handle.start()

    def _set_running(self, running: bool) -> None:
        self._running = running
        self.run_btn.setEnabled(not running)
        self.progress.setVisible(running)
        self.cancel_btn.setText(tr("Annuler") if running else tr("Fermer"))

    def is_running(self) -> bool:
        return self._running

    def _cancel_or_close(self) -> None:
        if self.is_running():
            self.run_handle.cancel()
            self._say(tr("Annulation…"))
        else:
            self.reject()

    def reject(self) -> None:
        # Échap ou fermeture pendant un traitement : on annule proprement au lieu d'abandonner le thread.
        if self.is_running():
            self.run_handle.cancel()
            self._say(tr("Annulation… la fenêtre se fermera à la fin de l'étape en cours."))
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
            if fraction >= 1.0:  # message de fin d'un outil : son bilan (« 970 Ko → 97 Ko », « 3 zones caviardées »)
                self._final_message = message
            self._say(escape(message))

    def _on_finished(self, outputs: list) -> None:
        self._set_running(False)
        if getattr(self, "_close_when_done", False):
            if self.add_to_library.isChecked():
                self.outputs_ready.emit([Path(p) for p in outputs if Path(p).suffix.lower() == ".pdf"])
            super().reject()
            return
        outputs = [Path(p) for p in outputs]
        folder = outputs[0].parent if outputs else Path(self.out_edit.text())
        # Les noms de fichiers viennent de l'extérieur : toujours échappés avant affichage en texte riche.
        names = "<br>".join(escape(p.name) for p in outputs[:4])
        if len(outputs) > 4:
            names += "<br>" + tr("… et {n} autre(s)", n=len(outputs) - 4)
        warnings = self.run_handle.warnings if self.run_handle else []
        notes = "".join(f"<br>⚠ {escape(w)}" for w in warnings[:6])
        # Bilan de l'outil, sauf en traitement par lots (« [2/3] … » ne vaut que pour le dernier fichier).
        summary = "" if self._final_message.startswith("[") or not outputs else self._final_message
        count = tr("{n} fichiers créés", n=len(outputs)) if len(outputs) > 1 else ""
        detail = " · ".join(escape(t) for t in (count, summary) if t)
        self._say("<b>" + tr("Terminé") + "</b>" + (" — " + detail if detail else "") + f"<br>{names}{notes}",
                  "warning" if warnings else "ok")
        self._show_result_buttons(outputs)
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
                self._say(self.status.text() + note, "warning")

    def _on_failed(self, message: str, cancelled: bool) -> None:
        self._set_running(False)
        if getattr(self, "_close_when_done", False):
            super().reject()
            return
        self._say(escape(message).replace("\n", "<br>"), "info" if cancelled else "error")

    # --- Résultat ---
    def _show_result_buttons(self, outputs: list[Path]) -> None:
        self._outputs = outputs
        self.open_btn.setVisible(len(outputs) == 1)
        self.folder_btn.setVisible(bool(outputs))

    def _open_result(self) -> None:
        path = self._outputs[0]
        if path.suffix.lower() == ".pdf" and self._has_viewer:
            self.open_requested.emit(str(path))
            self.accept()
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _open_result_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._outputs[0].parent)))
