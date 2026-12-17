"""Texte modifiable posé sur une page de l'éditeur (texte ajouté, ou ligne du PDF en cours de modification)."""
from __future__ import annotations

from itertools import count

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QFont, QGuiApplication, QKeySequence, QPen, QTextBlockFormat, QTextCharFormat, QTextCursor,
    QTextFormat,
)
from PySide6.QtWidgets import QGraphicsItem, QGraphicsTextItem, QStyle

from ..core.editor import LINE_HEIGHT, TextEdit, TextLine, TextRun
from .theme import ACCENT

QT_FAMILIES = {"Sans serif": "Arial", "Serif": "Times New Roman", "Machine à écrire": "Courier New"}
TEXT_SCALE = 8  # le texte est composé 8 fois plus grand puis réduit : largeurs identiques à celles du PDF écrit
PROP_FAMILY = QTextFormat.UserProperty.value + 1
PROP_SIZE = QTextFormat.UserProperty.value + 2

z_order = count(1)  # chaque élément garde son rang d'empilement, même retiré puis rétabli


def _char_format(run: TextRun) -> QTextCharFormat:
    fmt = QTextCharFormat()
    fmt.setFontFamilies([QT_FAMILIES.get(run.family, run.family)])
    fmt.setProperty(QTextFormat.FontPixelSize, max(1, round(run.fontsize * TEXT_SCALE)))
    fmt.setFontWeight(QFont.Bold if run.bold else QFont.Normal)
    fmt.setFontItalic(run.italic)
    fmt.setFontKerning(False)
    fmt.setForeground(QBrush(QColor(run.color)))
    fmt.setProperty(PROP_FAMILY, run.family)
    fmt.setProperty(PROP_SIZE, float(run.fontsize))
    return fmt


def _style(run: TextRun) -> tuple:
    return run.fontsize, run.family, run.color, run.bold, run.italic


class TextBox(QGraphicsTextItem):
    """Texte déplaçable et modifiable d'un clic. `source` : ligne du PDF qu'il remplace (None = texte ajouté)."""

    def __init__(self, runs: tuple[TextRun, ...], source: TextLine | None = None) -> None:
        super().__init__()
        self.source = source
        self.default = runs[0]
        self.setScale(1 / TEXT_SCALE)
        self.setZValue(next(z_order))
        self.document().setDocumentMargin(0)
        self.document().documentLayout().setProperty("cursorWidth", TEXT_SCALE)
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsFocusable)
        self.setCursor(Qt.SizeAllCursor)
        self.set_runs(runs)
        if source:
            self.setPos(source.rect[0], source.baseline - self._baselines()[0])
        self.initial = self.state()

    def paint(self, painter, option, widget=None) -> None:
        selected = self.isSelected()
        option.state &= ~(QStyle.State_Selected | QStyle.State_HasFocus)  # cadre de Qt, invisible à cette échelle
        super().paint(painter, option, widget)
        if selected:
            pen = QPen(QColor(ACCENT), 1, Qt.SolidLine if self.is_editing() else Qt.DashLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(self.boundingRect())

    # --- Contenu et style ---
    def set_runs(self, runs: tuple[TextRun, ...]) -> None:
        self.document().clear()
        cursor = QTextCursor(self.document())
        for run in runs:
            cursor.insertText(run.text, _char_format(run))
        self._fix_line_heights()
        self.document().clearUndoRedoStacks()  # Ctrl+Z pendant la saisie ne doit pas vider le texte d'origine

    def _run_of(self, fmt: QTextCharFormat, text: str = "") -> TextRun:
        if not fmt.hasProperty(PROP_SIZE):
            return TextRun(text, *_style(self.default))
        return TextRun(text, fmt.property(PROP_SIZE), fmt.property(PROP_FAMILY), fmt.foreground().color().name(),
                       fmt.fontWeight() >= QFont.Bold.value, fmt.fontItalic())

    def _blocks(self) -> list:
        blocks, block = [], self.document().begin()
        while block.isValid():
            blocks.append(block)
            block = block.next()
        return blocks

    @staticmethod
    def _fragments(block) -> list:
        fragments, it = [], block.begin()
        while not it.atEnd():
            if it.fragment().isValid():
                fragments.append(it.fragment())
            it += 1
        return fragments

    def runs(self) -> tuple[TextRun, ...]:
        """Contenu par portions de même style ; les lignes sont séparées par des sauts de ligne."""
        result: list[TextRun] = []
        for i, block in enumerate(self._blocks()):
            parts = [self._run_of(f.charFormat(), f.text()) for f in self._fragments(block)]
            if i:
                parts.insert(0, TextRun("\n", *_style(parts[0] if parts else self._run_of(block.charFormat()))))
            for run in parts:
                if result and _style(result[-1]) == _style(run):
                    run = TextRun(result.pop().text + run.text, *_style(run))
                result.append(run)
        return tuple(result)

    def style_at_cursor(self) -> TextRun:
        """Style à afficher dans la barre : celui de la sélection, du curseur, ou du début du texte."""
        if self.is_editing():
            cursor = self.textCursor()
            if cursor.hasSelection():
                first = QTextCursor(self.document())
                first.setPosition(cursor.selectionStart() + 1)
                return self._run_of(first.charFormat())
            return self._run_of(cursor.charFormat())
        return next((r for r in self.runs() if r.text.strip()), self.default)

    def apply_style(self, **changes) -> None:
        """Change uniquement les propriétés données, sur les mots sélectionnés ou, à défaut, sur tout le texte."""
        before = self._baselines()[0]
        typing = self.textCursor()
        start, end = 0, self.document().characterCount()
        if self.is_editing() and typing.hasSelection():
            start, end = typing.selectionStart(), typing.selectionEnd()

        def changed(fmt: QTextCharFormat) -> QTextCharFormat:
            values = dict(zip(("fontsize", "family", "color", "bold", "italic"), _style(self._run_of(fmt)), strict=True))
            return _char_format(TextRun("", **(values | changes)))

        targets = []
        for block in self._blocks():
            for f in self._fragments(block):
                a, b = max(start, f.position()), min(end, f.position() + f.length())
                if a < b:
                    targets.append((a, b, changed(f.charFormat())))
        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        for a, b, fmt in targets:
            edit.setPosition(a)
            edit.setPosition(b, QTextCursor.KeepAnchor)
            edit.setCharFormat(fmt)
        edit.endEditBlock()
        if not targets:  # texte vidé : le style servira à la prochaine frappe
            typing.setCharFormat(changed(typing.charFormat()))
            self.setTextCursor(typing)
        self._fix_line_heights()
        self.moveBy(0, before - self._baselines()[0])  # agrandir le texte ne déplace pas sa ligne de base

    def _fix_line_heights(self) -> None:
        """Interligne fixe, identique à celui écrit dans le PDF."""
        for block in self._blocks():
            styles = [self._run_of(f.charFormat()) for f in self._fragments(block)]
            size = max((r.fontsize for r in styles), default=self._run_of(block.charFormat()).fontsize)
            height = size * LINE_HEIGHT * TEXT_SCALE
            if abs(block.blockFormat().lineHeight() - height) > 0.01:
                fmt = QTextBlockFormat()
                fmt.setLineHeight(height, QTextBlockFormat.LineHeightTypes.FixedHeight.value)
                QTextCursor(block).mergeBlockFormat(fmt)

    def _baselines(self) -> list[float]:
        """Ligne de base de chaque ligne, en points sous le haut de l'élément."""
        layout, result = self.document().documentLayout(), []
        for block in self._blocks():
            top = layout.blockBoundingRect(block).top()
            line = block.layout().lineAt(0)
            result.append((top + line.y() + line.ascent()) / TEXT_SCALE)
        return result

    # --- État (annulation) ---
    def state(self) -> tuple:
        return (self.pos().x(), self.pos().y()), self.runs()

    def set_state(self, state: tuple) -> None:
        (x, y), runs = state
        self.set_runs(runs)
        self.setPos(x, y)

    def is_pristine(self) -> bool:
        """Ligne du PDF ouverte mais pas modifiée : l'original sera laissé tel quel."""
        return self.source is not None and self.state() == self.initial

    def is_empty(self) -> bool:
        return not self.toPlainText().strip()

    # --- Saisie ---
    def start_editing(self, select_all: bool = False, at: QPointF | None = None) -> None:
        """`at` : point de la scène où placer le curseur (sinon à la fin)."""
        self.setTextInteractionFlags(Qt.TextEditorInteraction)
        self.setAcceptDrops(False)
        self.setCursor(Qt.IBeamCursor)
        self.setFocus(Qt.MouseFocusReason)
        cursor = self.textCursor()
        if select_all:
            cursor.select(QTextCursor.Document)
        elif at is not None:
            cursor.setPosition(max(0, self.document().documentLayout().hitTest(self.mapFromScene(at), Qt.FuzzyHit)))
        else:
            cursor.movePosition(QTextCursor.End)
        self.setTextCursor(cursor)

    def is_editing(self) -> bool:
        return bool(self.textInteractionFlags() & Qt.TextEditable)

    def finish_editing(self) -> None:
        if not self.is_editing():
            return
        cursor = self.textCursor()
        cursor.clearSelection()
        self.setTextCursor(cursor)
        self.setTextInteractionFlags(Qt.NoTextInteraction)
        self.setCursor(Qt.SizeAllCursor)
        self.clearFocus()
        if self.scene():
            self.scene().text_finished.emit()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        # Menu, autre fenêtre ou barre de style (police, taille…) : la saisie et la sélection restent actives.
        if event.reason() in (Qt.PopupFocusReason, Qt.ActiveWindowFocusReason, Qt.MenuBarFocusReason):
            return
        if self.scene() and self.scene().focus_in_toolbar():
            return
        self.finish_editing()

    def keyPressEvent(self, event) -> None:
        if event.matches(QKeySequence.Paste):  # collage en texte brut : pas de style ni de police étrangers
            self.textCursor().insertText(QGuiApplication.clipboard().text())
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.textCursor().insertBlock()    # Maj+Entrée compris : une ligne = un bloc
        else:
            super().keyPressEvent(event)
        self._fix_line_heights()

    def keyReleaseEvent(self, event) -> None:
        super().keyReleaseEvent(event)
        self._notify_cursor()

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        self._notify_cursor()

    def contextMenuEvent(self, event) -> None:
        event.accept()  # le menu standard permettrait de coller du texte mis en forme

    def _notify_cursor(self) -> None:
        if self.scene() and self.is_editing():
            self.scene().cursor_moved.emit()

    def to_edit(self, page: int) -> TextEdit:
        x, y = self.pos().x(), self.pos().y()
        return TextEdit(page, x, y, self.toPlainText(), *_style(self.style_at_cursor()), runs=self.runs(),
                        baselines=tuple(y + b for b in self._baselines()))
