"""Briques d'interface qui s'adaptent à la largeur de la fenêtre."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QAbstractButton, QHBoxLayout, QLabel, QLayout, QSizePolicy, QStyle, QToolButton, QWidget,
)


class FlowLayout(QLayout):
    """Dispose les éléments en ligne et passe à la ligne suivante quand la largeur manque.

    `push_last` : le dernier élément est collé à droite tant qu'il reste de la place sur sa ligne.
    """

    def __init__(self, parent: QWidget | None = None, spacing: int = 8, push_last: bool = False) -> None:
        super().__init__(parent)
        self._items: list = []
        self._push_last = push_last
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def sizeHint(self) -> QSize:
        m = self.contentsMargins()
        hints = [i.sizeHint() for i in self._items if not i.isEmpty()]
        width = sum(h.width() for h in hints) + self.spacing() * max(0, len(hints) - 1)
        return QSize(width + m.left() + m.right(),
                     max((h.height() for h in hints), default=0) + m.top() + m.bottom())

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _arrange(self, rect: QRect, apply: bool) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        rows: list[list[tuple]] = [[]]
        x = 0
        for item in self._items:
            if item.isEmpty():
                continue
            size = item.sizeHint()
            if rows[-1] and x + size.width() > area.width():
                rows.append([])
                x = 0
            rows[-1].append((item, size))
            x += size.width() + self.spacing()
        y = area.y()
        for index, row in enumerate(rows):
            height = max((s.height() for _, s in row), default=0)
            x = area.x()
            for pos, (item, size) in enumerate(row):
                if self._push_last and index == len(rows) - 1 and pos == len(row) - 1:
                    x = max(x, area.right() + 1 - size.width())
                if apply:
                    width = min(size.width(), area.width())
                    item.setGeometry(QRect(QPoint(x, y + (height - size.height()) // 2), QSize(width, size.height())))
                x += size.width() + self.spacing()
            y += height + self.spacing()
        return y - self.spacing() - rect.y() + m.bottom()


def group(*widgets: QWidget, spacing: int = 4) -> QWidget:
    """Widgets qui restent toujours côte à côte dans un FlowLayout."""
    host = QWidget()
    layout = QHBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    for w in widgets:
        layout.addWidget(w)
    return host


class ElidedLabel(QLabel):
    """Texte sur une ligne, abrégé par « … » au lieu d'imposer sa largeur à la fenêtre."""

    def __init__(self, text: str = "", mode=Qt.ElideRight) -> None:
        super().__init__(text)
        self._mode = mode
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def minimumSizeHint(self) -> QSize:
        return QSize(40, super().minimumSizeHint().height())

    def paintEvent(self, event) -> None:
        text = self.fontMetrics().elidedText(self.text(), self._mode, self.contentsRect().width())
        tip = self.text() if text != self.text() else ""
        if self.toolTip() != tip:
            self.setToolTip(tip)
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        # Aligné au début de la ligne : à gauche, ou à droite quand l'interface se lit de droite à gauche.
        align = QStyle.visualAlignment(self.layoutDirection(), Qt.AlignLeft | Qt.AlignVCenter)
        painter.drawText(self.contentsRect(), int(align), text)


def set_compact(buttons, compact: bool) -> None:
    """Réduit des boutons à leur icône (le libellé passe en infobulle), ou rétablit leur texte."""
    for button in buttons:
        _set_compact(button, compact)


def _set_compact(button: QAbstractButton, compact: bool) -> None:
    label = button.property("fullText")
    if label is None:
        label = button.text()
        button.setProperty("fullText", label)
        button.setAccessibleName(label)
        if not button.toolTip():
            button.setToolTip(label.rstrip("…"))
    button.setText("" if compact else label)
    if isinstance(button, QToolButton):
        button.setToolButtonStyle(Qt.ToolButtonIconOnly if compact else Qt.ToolButtonTextBesideIcon)
