"""Éditeur PDF intégré : modifier le texte d'un document et y poser du texte, des images et des rectangles.

Chaque page est une scène Qt exprimée en points PDF (repère visuel, origine en haut à gauche) :
l'aperçu correspond donc exactement à ce qui sera écrit dans le fichier par `core.editor.apply_edits`.
"""
from __future__ import annotations

from pathlib import Path

import pymupdf
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QImageReader, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog, QFrame,
    QGraphicsDropShadowEffect, QGraphicsItem, QGraphicsPixmapItem, QGraphicsRectItem, QGraphicsScene,
    QGraphicsView, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QSpinBox, QSplitter, QToolButton, QVBoxLayout, QWidget,
)

from . import dialogs
from ..core.editor import (
    ImageEdit, RectEdit, RemoveText, TextLine, TextRun, apply_edits, page_without_lines, text_lines,
)
from ..core.fonts import available_families
from ..core.pdfio import check_image_size
from ..core.tool import IMAGE_EXT, ToolError, unique_path
from .icons import icon, page_icon, tool_icon
from .responsive import ElidedLabel, FlowLayout, group, set_compact
from .text_item import TextBox, z_order
from .theme import ACCENT, CANVAS
from .viewer import page_to_qimage
from ..i18n import tr

RENDER_ZOOM = 2.0          # résolution du fond de page (2 px par point : net jusqu'à 200 %)
HANDLE = 9.0               # taille de la poignée de redimensionnement (points)
ZOOMS = ["Ajuster à la largeur", "Page entière", "50 %", "75 %", "100 %", "125 %", "150 %", "200 %", "300 %"]
TOOLS = [("select", "Modifier", "Cliquer sur un texte du PDF pour le modifier ; déplacer ou redimensionner un élément "
                                "(Échap)"),
         ("text", "Ajouter du texte", "Cliquez sur la page pour écrire un nouveau texte"),
         ("image", "Image", "Choisissez une image puis cliquez sur la page pour la placer"),
         ("rect", "Cadre", "Faites glisser pour dessiner un cadre"),
         ("mask", "Masquer", "Faites glisser pour couvrir une zone d'un rectangle blanc")]
PAGE_MARGIN = 30.0         # marge grise autour de la page dans la scène (points)
CLICK_TOLERANCE = 4        # déplacement (pixels) en dessous duquel un appui reste un clic
COMPACT_WIDTH, NARROW_WIDTH = 1060, 700   # en dessous : boutons réduits aux icônes, puis miniatures masquées


# --------------------------------------------------------------------------------------------------
# Éléments posés sur la page
# --------------------------------------------------------------------------------------------------
def _upright_pixmap(path: Path) -> QPixmap:
    """Image dans le sens de la prise de vue (photos de téléphone), comme elle sera écrite dans le PDF."""
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    return QPixmap.fromImage(reader.read())


class BoxItem(QGraphicsRectItem):
    """Image, cadre ou cache : déplaçable, redimensionnable par la poignée en bas à droite."""

    def __init__(self, kind: str, rect: QRectF, *, color: str = "#000000", image: Path | None = None) -> None:
        super().__init__(QRectF(0, 0, rect.width(), rect.height()))
        self.kind, self.color, self.image = kind, color, image
        self.pixmap = _upright_pixmap(image) if image else None
        self.ratio = self.pixmap.height() / self.pixmap.width() if self.pixmap and self.pixmap.width() else None
        self._resizing = False
        self.setZValue(next(z_order))
        self.setPos(rect.topLeft())
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable)
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.SizeAllCursor)
        self.setPen(Qt.NoPen)

    def _handle_rect(self) -> QRectF:
        r = self.rect()
        return QRectF(r.right() - HANDLE, r.bottom() - HANDLE, HANDLE, HANDLE)

    def boundingRect(self) -> QRectF:
        return self.rect().adjusted(-2, -2, 2, 2)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        r = self.rect()
        if self.kind == "image" and self.pixmap:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.drawPixmap(r, self.pixmap, QRectF(self.pixmap.rect()))
        elif self.kind == "mask":
            painter.fillRect(r, QColor("#FFFFFF"))
            if not self.isSelected():  # repère discret pour retrouver un cache sur fond blanc
                painter.setPen(QPen(QColor(0, 0, 0, 40), 0, Qt.DotLine))
                painter.drawRect(r)
        else:
            painter.setPen(QPen(QColor(self.color), 1.5))
            painter.drawRect(r)
        if self.isSelected():
            painter.setPen(QPen(QColor(ACCENT), 0, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(r)
            painter.setPen(QPen(QColor("white"), 0))
            painter.setBrush(QColor(ACCENT))
            painter.drawRect(self._handle_rect())

    def hoverMoveEvent(self, event) -> None:
        over = self.isSelected() and self._handle_rect().contains(event.pos())
        self.setCursor(Qt.SizeFDiagCursor if over else Qt.SizeAllCursor)
        super().hoverMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        if self.isSelected() and self._handle_rect().contains(event.pos()):
            self._resizing = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._resizing:
            w = max(8.0, event.pos().x())
            h = w * self.ratio if self.ratio else max(8.0, event.pos().y())
            self.prepareGeometryChange()
            self.setRect(QRectF(0, 0, w, h))
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._resizing = False
        super().mouseReleaseEvent(event)

    def state(self) -> tuple:
        return (self.pos().x(), self.pos().y()), (self.rect().width(), self.rect().height()), self.color

    def set_state(self, state: tuple) -> None:
        (x, y), (w, h), self.color = state
        self.prepareGeometryChange()
        self.setPos(x, y)
        self.setRect(QRectF(0, 0, w, h))

    def is_pristine(self) -> bool:
        return False

    def is_empty(self) -> bool:
        return False

    def scene_rect_tuple(self) -> tuple[float, float, float, float]:
        r = self.mapRectToScene(self.rect())
        return (r.left(), r.top(), r.right(), r.bottom())

    def to_edit(self, page: int):
        rect = self.scene_rect_tuple()
        if self.kind == "image":
            return ImageEdit(page, rect, str(self.image))
        if self.kind == "mask":
            return RectEdit(page, rect, fill="#FFFFFF", stroke=None)
        return RectEdit(page, rect, fill=None, stroke=self.color, width=1.5)


def _is_overlay(item) -> bool:
    return isinstance(item, (TextBox, BoxItem))


# --------------------------------------------------------------------------------------------------
# Vue d'une page
# --------------------------------------------------------------------------------------------------
def _line_rect(line: TextLine) -> QRectF:
    x0, y0, x1, y1 = line.rect
    return QRectF(x0, y0, x1 - x0, y1 - y0)


class PageScene(QGraphicsScene):
    text_finished = Signal()   # fin de saisie d'un texte
    cursor_moved = Signal()    # curseur ou sélection déplacé pendant la saisie

    EMPTY = ((), frozenset())

    def __init__(self, doc: pymupdf.Document, index: int, focus_in_toolbar=lambda: False) -> None:
        super().__init__()
        self.doc, self.index, self.focus_in_toolbar = doc, index, focus_in_toolbar
        page = doc[index]
        self.page_rect = QRectF(0, 0, page.rect.width, page.rect.height)
        self.setSceneRect(self.page_rect.adjusted(-PAGE_MARGIN, -PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN))
        self.lines = text_lines(page)
        self.removed: frozenset[TextLine] = frozenset()  # lignes du PDF retirées ou remplacées
        self.committed = self.EMPTY                      # dernier état connu de l'historique
        self.bg = QGraphicsPixmapItem()
        self.bg.setTransformationMode(Qt.SmoothTransformation)
        self.bg.setZValue(-100)
        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(15, 23, 42, 60))
        self.bg.setGraphicsEffect(shadow)
        self.addItem(self.bg)
        self._render(page)
        self._hover = QGraphicsRectItem()
        self._hover.setPen(QPen(QColor(ACCENT), 0))
        self._hover.setBrush(QColor(229, 50, 45, 22))
        self._hover.setAcceptedMouseButtons(Qt.NoButton)
        self._hover.setZValue(-50)
        self._hover.hide()
        self.addItem(self._hover)

    def _render(self, page: pymupdf.Page) -> None:
        img = page_to_qimage(page, RENDER_ZOOM)
        self.bg.setPixmap(QPixmap.fromImage(img))
        self.bg.setScale(page.rect.width / img.width() if img.width() else 1 / RENDER_ZOOM)

    def set_removed(self, lines: frozenset[TextLine]) -> None:
        """Met à jour le fond : la page telle qu'elle sera sans ces lignes."""
        if lines == self.removed:
            return
        self.removed = lines
        if not lines:
            self._render(self.doc[self.index])
            return
        with page_without_lines(self.doc, self.index, tuple(lines)) as copy:
            self._render(copy[0])

    def line_at(self, pos: QPointF) -> TextLine | None:
        return next((ln for ln in self.lines if ln not in self.removed and _line_rect(ln).contains(pos)), None)

    def overlay_at(self, pos: QPointF):
        return next((i for i in self.items(pos) if _is_overlay(i)), None)

    def highlight(self, line: TextLine | None) -> None:
        self._hover.setVisible(line is not None)
        if line:
            self._hover.setRect(_line_rect(line).adjusted(-2, -1, 2, 1))

    def overlays(self) -> list:
        return [i for i in self.items(Qt.AscendingOrder) if _is_overlay(i)]

    def is_typing(self) -> bool:
        return any(isinstance(i, TextBox) and i.is_editing() for i in self.overlays())

    # --- Historique ---
    def snapshot(self) -> tuple:
        """État des modifications ; une ligne du PDF simplement ouverte n'en est pas une."""
        items = self.overlays()
        untouched = {i.source for i in items if i.is_pristine()}
        return (tuple((i, i.state()) for i in items if not i.is_pristine() and not i.is_empty()),
                frozenset(self.removed - untouched))

    def restore(self, snapshot: tuple) -> None:
        states, removed = snapshot
        wanted = {item for item, _ in states}
        for item in self.overlays():
            if item not in wanted:
                self.removeItem(item)
        for item, state in states:
            if item.scene() is not self:
                self.addItem(item)
            if item.state() != state:
                item.set_state(state)
        self.set_removed(removed)
        self.committed = snapshot


class EditCanvas(QGraphicsView):
    item_created = Signal(object)

    def __init__(self, editor: "EditorPage") -> None:
        super().__init__()
        self.editor = editor
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        self.setBackgroundBrush(QColor(CANVAS))
        self.setFrameShape(QFrame.NoFrame)
        self.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self._drag_start: QPointF | None = None
        self._preview: QGraphicsRectItem | None = None
        self._pressed: tuple[TextBox, QPointF, QPointF] | None = None  # (texte, sa position, point d'appui en pixels)
        self.viewport().setMouseTracking(True)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.editor.zoom.currentIndex() <= 1:  # ajusté à la largeur ou à la page
            self.editor.apply_zoom()

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.ControlModifier:
            self.editor.step_zoom(1 if event.angleDelta().y() > 0 else -1)
            return
        super().wheelEvent(event)

    def _page_rect(self) -> QRectF | None:
        scene = self.scene()
        return scene.page_rect if isinstance(scene, PageScene) else None

    def mousePressEvent(self, event) -> None:
        tool, page_rect = self.editor.tool, self._page_rect()
        pos = self.mapToScene(event.position().toPoint())
        self._pressed = None
        if tool == "select" and event.button() == Qt.LeftButton and page_rect is not None:
            self._press_select(event, pos)
            return
        if tool == "select" or event.button() != Qt.LeftButton or page_rect is None or not page_rect.contains(pos):
            super().mousePressEvent(event)
            return
        if tool == "text":
            self.item_created.emit(("text", pos))
        elif tool == "image":
            self.item_created.emit(("image", pos))
        else:  # rect / mask : tracé à la souris
            self._drag_start = pos
            self._preview = QGraphicsRectItem(QRectF(pos, pos))
            self._preview.setPen(QPen(QColor(ACCENT), 0, Qt.DashLine))
            self._preview.setBrush(QColor(255, 255, 255, 200) if tool == "mask" else Qt.NoBrush)
            self.scene().addItem(self._preview)
        event.accept()

    def _press_select(self, event, pos: QPointF) -> None:
        """Appui en mode « Modifier » : un texte du PDF devient un élément, à glisser ou à modifier d'un clic."""
        scene = self.scene()
        item = scene.overlay_at(pos)
        if item is None:
            line = scene.line_at(pos)
            if line:
                item = self.editor.open_line(line)
        scene.highlight(None)
        if isinstance(item, TextBox) and not item.is_editing() and event.modifiers() == Qt.NoModifier:
            self._pressed = (item, item.pos(), event.position())
            if not item.sceneBoundingRect().contains(pos):
                # Police de remplacement plus étroite : l'appui au bord de la ligne tomberait à côté du nouveau texte.
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if not event.buttons() and self.editor.tool == "select" and self._page_rect() is not None:
            self._hover(self.mapToScene(event.position().toPoint()))
        if self._drag_start is not None and self._preview:
            pos = self.mapToScene(event.position().toPoint())
            self._preview.setRect(QRectF(self._drag_start, pos).normalized().intersected(self._page_rect()))
            return
        super().mouseMoveEvent(event)

    def _hover(self, pos: QPointF) -> None:
        """Encadre le texte modifiable sous la souris."""
        scene = self.scene()
        over_item = scene.overlay_at(pos) is not None
        line = None if over_item else scene.line_at(pos)
        scene.highlight(line)
        if not over_item:
            self.viewport().setCursor(Qt.IBeamCursor if line else Qt.ArrowCursor)

    def leaveEvent(self, event) -> None:
        if self._page_rect() is not None:
            self.scene().highlight(None)
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_start is not None and self._preview:
            rect = self._preview.rect()
            self.scene().removeItem(self._preview)
            self._preview, self._drag_start = None, None
            if rect.width() >= 3 and rect.height() >= 3:
                self.item_created.emit((self.editor.tool, rect))
            return
        super().mouseReleaseEvent(event)
        if self._pressed and event.button() == Qt.LeftButton:
            item, origin, start = self._pressed
            self._pressed = None
            if item.scene() and (event.position() - start).manhattanLength() < CLICK_TOLERANCE:
                item.setPos(origin)
                item.start_editing(at=self.mapToScene(event.position().toPoint()))
                self.editor.sync_style()
                return
        scene = self.scene()
        if self.editor.tool == "select" and self._page_rect() is not None and not scene.is_typing():
            self.editor.commit()  # déplacement ou redimensionnement terminé


# --------------------------------------------------------------------------------------------------
# Page « Éditeur »
# --------------------------------------------------------------------------------------------------
class SizeBox(QDoubleSpinBox):
    """Taille de police : « 14 pt », « 10,5 pt » (pas de décimale inutile)."""

    def textFromValue(self, value: float) -> str:
        return f"{value:g}".replace(".", self.locale().decimalPoint())


class EditorPage(QWidget):
    saved = Signal(str)            # chemin du PDF écrit
    about_to_write = Signal(str)   # le fichier va être remplacé : le lecteur doit le libérer
    open_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.doc: pymupdf.Document | None = None
        self.path: Path | None = None
        self.password: str | None = None
        self.own_copy = False      # le fichier courant a été produit par l'éditeur : « Enregistrer » l'écrase
        self.scenes: dict[int, PageScene] = {}
        self.current = 0
        self.tool = "select"
        self.pending_image: Path | None = None
        self.undo_stack: list[tuple[PageScene, tuple]] = []   # (page, état à rétablir)
        self.redo_stack: list[tuple[PageScene, tuple]] = []

        # --- Barre du haut : fichier + enregistrement ---
        top = QHBoxLayout()
        top.setSpacing(8)
        self.title = ElidedLabel(tr("Éditeur"), Qt.ElideMiddle)
        self.title.setObjectName("PageTitle")
        self.subtitle = ElidedLabel(mode=Qt.ElideMiddle)
        self.subtitle.setObjectName("Muted")
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        top.addLayout(titles, 1)
        open_btn = QPushButton(tr("Ouvrir…"))
        open_btn.setToolTip(tr("Ouvrir un autre PDF dans l'éditeur"))
        open_btn.setIcon(icon("open"))
        open_btn.clicked.connect(self.open_requested.emit)
        self.save_as_btn = QPushButton(tr("Enregistrer sous…"))
        self.save_as_btn.setIcon(icon("save_as"))
        self.save_as_btn.clicked.connect(self.save_as)
        self.save_btn = QPushButton(tr("Enregistrer"))
        self.save_btn.setObjectName("Primary")
        self.save_btn.setToolTip(tr("Enregistrer (Ctrl+S)"))
        self.save_btn.setIcon(icon("save", "#FFFFFF"))
        self.save_btn.clicked.connect(self.save)
        for b in (open_btn, self.save_as_btn, self.save_btn):
            top.addWidget(b)
        self.compact_buttons = [open_btn, self.save_as_btn]

        # --- Barre d'outils ---
        self.toolbar = QFrame()
        self.toolbar.setObjectName("Toolbar")
        bar = FlowLayout(self.toolbar, spacing=14, push_last=True)
        bar.setContentsMargins(8, 6, 8, 6)
        self.tool_group = QButtonGroup(self)
        self.tool_buttons: dict[str, QToolButton] = {}
        for key, label, tip in TOOLS:
            b = QToolButton()
            b.setObjectName("ToolToggle")
            b.setIcon(tool_icon(key))
            b.setText(tr(label))
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setToolTip(tr(tip))
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            self.tool_group.addButton(b)
            self.tool_buttons[key] = b
        self.compact_buttons += self.tool_buttons.values()
        bar.addWidget(group(*self.tool_buttons.values()))

        self.family = QComboBox()
        for family in available_families():  # familles génériques traduites ; la valeur reste le nom d'origine
            self.family.addItem(tr(family), family)
        self.family.setMaximumWidth(170)
        self.family.setToolTip(tr("Police"))
        self.size = SizeBox()
        self.size.setDecimals(1)
        self.size.setRange(1, 999)
        self.size.setFixedWidth(88)
        self.size.setValue(14)
        self.size.setSuffix(" pt")
        self.size.setToolTip(tr("Taille du texte"))
        self.bold = self._toggle("bold", tr("Gras"))
        self.italic = self._toggle("italic", tr("Italique"))
        self.color = "#1F2430"
        self.color_btn = QToolButton()
        self.color_btn.setToolTip(tr("Couleur du texte et des cadres"))
        self.color_btn.clicked.connect(self._pick_color)
        self._paint_color_btn()
        self.style_bar = group(self.family, self.size, self.bold, self.italic, self.color_btn)
        bar.addWidget(self.style_bar)
        self.family.currentIndexChanged.connect(lambda _: self._style_changed(family=self.family.currentData()))
        self.family.activated.connect(lambda _: self.canvas.setFocus())  # la frappe revient au texte
        self.size.valueChanged.connect(lambda v: self._style_changed(fontsize=v))
        self.bold.toggled.connect(lambda v: self._style_changed(bold=v))
        self.italic.toggled.connect(lambda v: self._style_changed(italic=v))

        self.undo_btn = self._tool_btn("undo", tr("Annuler (Ctrl+Z)"), self.undo)
        self.redo_btn = self._tool_btn("redo", tr("Rétablir (Ctrl+Y)"), self.redo)
        self.delete_btn = self._tool_btn("delete", tr("Supprimer l'élément sélectionné (Suppr)"), self.delete_selected)
        bar.addWidget(group(self.undo_btn, self.redo_btn, self.delete_btn))

        self.prev_btn = self._tool_btn("prev", tr("Page précédente"), lambda: self.go(self.current - 1))
        self.page_spin = QSpinBox()
        self.page_spin.setMinimum(1)
        self.page_spin.setFixedWidth(68)
        self.page_spin.valueChanged.connect(lambda v: self.go(v - 1))
        self.page_total = QLabel()
        self.next_btn = self._tool_btn("next", tr("Page suivante"), lambda: self.go(self.current + 1))
        self.zoom = QComboBox()
        for zoom in ZOOMS:
            self.zoom.addItem(tr(zoom), zoom)
        self.zoom.currentIndexChanged.connect(lambda _: self.apply_zoom())
        bar.addWidget(group(self.prev_btn, self.page_spin, self.page_total, self.next_btn, self.zoom))

        # --- Miniatures + zone d'édition ---
        self.thumbs = QListWidget()
        self.thumbs.setObjectName("Thumbs")
        self.thumbs.setViewMode(QListWidget.IconMode)
        self.thumbs.setFlow(QListWidget.TopToBottom)
        self.thumbs.setWrapping(False)
        self.thumbs.setIconSize(QSize(110, 150))
        self.thumbs.setSpacing(6)
        self.thumbs.setMovement(QListWidget.Static)
        self.thumbs.setFixedWidth(150)
        self.thumbs.currentRowChanged.connect(lambda r: r >= 0 and self.go(r))
        self._thumb_timer = QTimer(self, interval=0)
        self._thumb_timer.timeout.connect(self._render_next_thumb)
        self._thumb_next = 0

        self.canvas = EditCanvas(self)
        self.canvas.item_created.connect(self._create_item)
        self.hint = QLabel()
        self.hint.setObjectName("Hint")
        self.hint.setWordWrap(True)

        center = QWidget()
        cl = QVBoxLayout(center)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self.canvas, 1)
        cl.addWidget(self.hint)
        splitter = QSplitter()
        splitter.addWidget(self.thumbs)
        splitter.addWidget(center)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([150, 10_000])  # miniatures à largeur fixe : tout le reste pour la page

        # --- État vide ---
        self.empty = QWidget()
        el = QVBoxLayout(self.empty)
        el.addStretch()
        big = QLabel()
        big.setPixmap(icon("editor", ACCENT, 56).pixmap(56, 56))
        big.setAlignment(Qt.AlignCenter)
        msg = QLabel(tr("Ouvrez un PDF, puis cliquez sur un texte pour le modifier.\nVous pouvez aussi ajouter du "
                        "texte, des images ou masquer une zone.\n\nDepuis la bibliothèque : clic droit sur un "
                        "document › « Modifier dans l'éditeur intégré »."))
        msg.setWordWrap(True)
        msg.setAlignment(Qt.AlignCenter)
        msg.setObjectName("Muted")
        start = QPushButton(tr("Ouvrir un PDF…"))
        start.setObjectName("Primary")
        start.clicked.connect(self.open_requested.emit)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(start)
        row.addStretch()
        for w in (big, msg):
            el.addWidget(w)
        el.addLayout(row)
        el.addStretch()

        self.workspace = QWidget()
        wl = QVBoxLayout(self.workspace)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.addWidget(self.toolbar)
        wl.addWidget(splitter, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.addLayout(top)
        layout.addWidget(self.empty, 1)
        layout.addWidget(self.workspace, 1)

        for seq, slot in ((QKeySequence.Save, self.save), (QKeySequence.SaveAs, self.save_as),
                          (QKeySequence.Undo, self.undo), ("Ctrl+Y", self.redo), ("Ctrl+Shift+Z", self.redo),
                          (QKeySequence.Delete, self.delete_selected),
                          ("Escape", lambda: self.set_tool("select")),
                          (QKeySequence.MoveToNextPage, lambda: self.go(self.current + 1)),
                          (QKeySequence.MoveToPreviousPage, lambda: self.go(self.current - 1)),
                          (QKeySequence.ZoomIn, lambda: self.step_zoom(1)),
                          (QKeySequence.ZoomOut, lambda: self.step_zoom(-1))):
            QShortcut(QKeySequence(seq), self, activated=slot, context=Qt.WidgetWithChildrenShortcut)
        self.set_tool("select")
        self._refresh_state()

    # --- petits constructeurs ---
    def _tool_btn(self, icon_name, tip, slot) -> QToolButton:
        b = QToolButton()
        b.setIcon(icon(icon_name))
        b.setToolTip(tip)
        b.clicked.connect(slot)
        return b

    def _toggle(self, icon_name, tip) -> QToolButton:
        b = QToolButton()
        b.setIcon(tool_icon(icon_name))
        b.setToolTip(tip)
        b.setCheckable(True)
        b.setObjectName("ToolToggle")
        return b

    def _paint_color_btn(self) -> None:
        pix = QPixmap(36, 36)
        pix.setDevicePixelRatio(2)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(0, 0, 0, 60), 1))
        p.setBrush(QColor(self.color))
        p.drawEllipse(QRectF(1, 1, 16, 16))
        p.end()
        self.color_btn.setIcon(pix)

    # --- Document ---
    def load(self, path: Path | str) -> bool:
        """Ouvre `path` dans l'éditeur (le fichier n'est pas verrouillé : il est lu en mémoire)."""
        if not self.confirm_discard():
            return False
        path = Path(path)
        try:
            doc = pymupdf.open(stream=path.read_bytes(), filetype="pdf")
        except Exception as exc:
            dialogs.warning(self, tr("Éditeur"), tr("Impossible d'ouvrir {name} : {exc}", name=path.name, exc=exc))
            return False
        password = None
        if doc.needs_pass:
            while True:
                password, ok = QInputDialog.getText(self, tr("Document protégé"), tr("Mot de passe pour {name} :",
                                                                                 name=path.name),
                                                    QLineEdit.Password)
                if not ok:
                    doc.close()
                    return False
                if doc.authenticate(password):
                    break
        if not doc.permissions & pymupdf.PDF_PERM_MODIFY:
            doc.close()
            dialogs.warning(self, tr("Éditeur"), tr("{name} est protégé contre la modification par son propriétaire. "
                                                "Utilisez d'abord l'outil « Déverrouiller le PDF ».", name=path.name))
            return False
        if not doc.page_count:
            doc.close()
            dialogs.warning(self, tr("Éditeur"), tr("{name} ne contient aucune page.", name=path.name))
            return False
        self._set_document(doc, path, password)
        self.own_copy = False  # « Enregistrer » proposera d'abord une copie, sans toucher à l'original
        return True

    def _set_document(self, doc, path: Path, password: str | None) -> None:
        self.close_document()
        self.doc, self.path, self.password = doc, path, password
        self.scenes.clear()
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.thumbs.clear()
        for i in range(doc.page_count):
            item = QListWidgetItem(str(i + 1))
            item.setSizeHint(QSize(120, 175))
            self.thumbs.addItem(item)
        self._thumb_next = 0
        self._thumb_timer.start()
        self.page_spin.blockSignals(True)
        self.page_spin.setRange(1, doc.page_count)
        self.page_spin.blockSignals(False)
        self.page_total.setText(f"/ {doc.page_count}")
        self.current = -1
        self.go(0)
        self._refresh_state()
        QTimer.singleShot(0, lambda: self.apply_zoom(to_top=True))

    def close_document(self) -> None:
        self._thumb_timer.stop()
        self.canvas.setScene(None)
        for scene in self.scenes.values():
            scene.deleteLater()
        self.scenes.clear()
        if self.doc:
            self.doc.close()
        self.doc = None

    def has_changes(self) -> bool:
        return any(scene.snapshot() != PageScene.EMPTY for scene in self.scenes.values())

    def confirm_discard(self) -> bool:
        """Avant de quitter le document : propose d'enregistrer les modifications."""
        if not self.has_changes():
            return True
        box = QMessageBox(QMessageBox.Question, tr("Éditeur"),
                          tr("Les modifications de {name} ne sont pas enregistrées.", name=self.path.name), parent=self)
        box.setTextFormat(Qt.PlainText)
        save = box.addButton(tr("Enregistrer…"), QMessageBox.AcceptRole)
        discard = box.addButton(tr("Ne pas enregistrer"), QMessageBox.DestructiveRole)
        box.addButton(tr("Annuler"), QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is save:
            return self.save()
        return box.clickedButton() is discard

    def _scene(self, index: int) -> PageScene:
        if index not in self.scenes:
            scene = PageScene(self.doc, index, self._focus_in_toolbar)
            scene.selectionChanged.connect(self._selection_changed)
            scene.cursor_moved.connect(self.sync_style)
            scene.text_finished.connect(self._settle_later)
            scene.changed.connect(lambda _: self._refresh_state())
            self.scenes[index] = scene
        return self.scenes[index]

    def go(self, index: int) -> None:
        if not self.doc:
            return
        index = max(0, min(self.doc.page_count - 1, index))
        if index == self.current:
            return
        self._finish_editing()
        self.current = index
        self.canvas.setScene(self._scene(index))
        for w, call in ((self.page_spin, lambda: self.page_spin.setValue(index + 1)),
                        (self.thumbs, lambda: self.thumbs.setCurrentRow(index))):
            w.blockSignals(True)
            call()
            w.blockSignals(False)
        self.prev_btn.setEnabled(index > 0)
        self.next_btn.setEnabled(index < self.doc.page_count - 1)
        self.apply_zoom(to_top=True)
        if self.tool == "select":
            self.hint.setText(self._select_hint())

    def _render_next_thumb(self) -> None:
        if not self.doc or self._thumb_next >= self.doc.page_count:
            self._thumb_timer.stop()
            return
        page = self.doc[self._thumb_next]
        img = page_to_qimage(page, 140 / max(page.rect.width, page.rect.height))
        self.thumbs.item(self._thumb_next).setIcon(page_icon(QPixmap.fromImage(img)))
        self._thumb_next += 1

    # --- Zoom ---
    def apply_zoom(self, to_top: bool = False) -> None:
        scene = self.canvas.scene()
        if not isinstance(scene, PageScene):
            return
        text = self.zoom.currentData()
        vw = max(200, self.canvas.viewport().width() - 4)
        vh = max(200, self.canvas.viewport().height() - 4)
        r = scene.sceneRect()  # page + marge grise : « ajuster » ne crée pas de barre horizontale
        if text.startswith("Ajuster"):
            z = vw / r.width()
        elif text.startswith("Page"):
            z = min(vw / r.width(), vh / r.height())
        else:
            z = int(text.split()[0]) / 100
        # « Ajuster » : barres fixées, sinon leur apparition changerait la largeur à laquelle s'ajuster.
        fit = text.startswith("Ajuster")
        self.canvas.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff if fit else Qt.ScrollBarAsNeeded)
        self.canvas.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn if fit else Qt.ScrollBarAsNeeded)
        self.canvas.resetTransform()
        self.canvas.scale(z, z)
        if to_top:
            self.canvas.verticalScrollBar().setValue(self.canvas.verticalScrollBar().minimum())

    def step_zoom(self, delta: int) -> None:
        current = self.canvas.transform().m11() * 100
        steps = [50, 75, 100, 125, 150, 200, 300]
        if delta > 0:
            target = next((s for s in steps if s > current + 1), steps[-1])
        else:
            target = next((s for s in reversed(steps) if s < current - 1), steps[0])
        self.zoom.setCurrentIndex(self.zoom.findData(f"{target} %"))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        set_compact(self.compact_buttons, self.width() < COMPACT_WIDTH)
        self.thumbs.setVisible(self.width() >= NARROW_WIDTH)

    # --- Outils ---
    def set_tool(self, key: str) -> None:
        if key == "image":
            path, _ = QFileDialog.getOpenFileName(self, tr("Choisir une image"), "",
                                                  tr("Images ({patterns})", patterns=" ".join(f"*{e}" for e in IMAGE_EXT)))
            if not path:
                key = "select"
            else:
                try:
                    check_image_size(Path(path))
                except ToolError as exc:
                    dialogs.warning(self, tr("Image"), str(exc))
                    key = "select"
                else:
                    self.pending_image = Path(path)
        self.tool = key
        self.tool_buttons[key].setChecked(True)
        self._finish_editing()  # Échap termine la saisie en cours
        scene = self.canvas.scene()
        if isinstance(scene, PageScene):
            scene.highlight(None)
        self.canvas.setDragMode(QGraphicsView.RubberBandDrag if key == "select" else QGraphicsView.NoDrag)
        self.canvas.viewport().setCursor(Qt.ArrowCursor if key == "select" else Qt.CrossCursor)
        hints = {"select": self._select_hint(),
                 "text": tr("Cliquez à l'endroit où écrire le texte."),
                 "image": tr("Cliquez sur la page pour placer « {name} ».",
                             name=self.pending_image.name if self.pending_image else ""),
                 "rect": tr("Faites glisser sur la page pour dessiner un cadre."),
                 "mask": tr("Faites glisser sur la zone à masquer (rectangle blanc).")}
        self.hint.setText(hints[key])

    def _select_hint(self) -> str:
        scene = self.canvas.scene()
        if isinstance(scene, PageScene) and not scene.lines:
            return tr("Cette page ne contient pas de texte modifiable (page scannée ou image) : masquez la zone, "
                      "puis ajoutez du texte par-dessus.")
        return tr("Cliquez sur un texte pour le modifier · glissez pour le déplacer · sélectionnez des mots pour "
                  "changer leur style · Échap puis Suppr pour effacer")

    def open_line(self, line: TextLine) -> TextBox:
        """Remplace une ligne du PDF par un élément modifiable, au même endroit et dans le même style."""
        scene = self.canvas.scene()
        self._finish_editing()
        item = TextBox(line.runs, source=line)
        scene.addItem(item)
        scene.set_removed(scene.removed | {line})
        scene.clearSelection()
        item.setSelected(True)
        self.hint.setText(tr("Certains caractères de ce texte n'ont pas pu être lus : remplacez les « ? » avant "
                             "d'enregistrer.")
                          if line.incomplete else self._select_hint())
        return item

    def _create_item(self, request) -> None:
        kind, where = request
        scene = self.canvas.scene()
        if kind == "text":
            item = TextBox((TextRun(tr("Votre texte"), self.size.value(), self.family.currentData(), self.color,
                                    self.bold.isChecked(), self.italic.isChecked()),))
            item.setPos(where)
        elif kind == "image":
            if not self.pending_image:
                return
            item = BoxItem("image", QRectF(where.x(), where.y(), 1, 1), image=self.pending_image)
            if item.pixmap.isNull():
                dialogs.warning(self, tr("Image"), tr("Image illisible : {name}", name=self.pending_image.name))
                return
            w = min(160.0, scene.page_rect.width() / 2)
            item.setRect(QRectF(0, 0, w, w * (item.ratio or 1)))
        else:
            item = BoxItem(kind, where, color=self.color)
        scene.addItem(item)
        scene.clearSelection()
        item.setSelected(True)
        self.set_tool("select")
        if isinstance(item, TextBox):  # entre dans l'historique à la fin de la saisie
            self.canvas.setFocus()
            item.start_editing(select_all=True)
        else:
            self.commit()
        self._refresh_state()

    def _selected(self) -> list:
        scene = self.canvas.scene()
        return [i for i in scene.selectedItems() if _is_overlay(i)] if scene else []

    def _selection_changed(self) -> None:
        self.sync_style()
        self._settle_later()
        self._refresh_state()

    def sync_style(self) -> None:
        """Les réglages affichent le style du texte sélectionné."""
        texts = [i for i in self._selected() if isinstance(i, TextBox)]
        if len(texts) != 1:
            return
        style = texts[0].style_at_cursor()
        family = self.family.findData(style.family)  # police absente de la liste : le choix affiché reste
        for w, setter in ((self.family, lambda: family >= 0 and self.family.setCurrentIndex(family)),
                          (self.size, lambda: self.size.setValue(style.fontsize)),
                          (self.bold, lambda: self.bold.setChecked(style.bold)),
                          (self.italic, lambda: self.italic.setChecked(style.italic))):
            w.blockSignals(True)
            setter()
            w.blockSignals(False)
        self.color = style.color
        self._paint_color_btn()

    def _style_changed(self, **changes) -> None:
        for item in self._selected():
            if isinstance(item, TextBox):
                item.apply_style(**changes)
            elif item.kind == "rect" and "color" in changes:
                item.color = changes["color"]
                item.update()
        scene = self.canvas.scene()
        if isinstance(scene, PageScene) and not scene.is_typing():
            self.commit()

    def _pick_color(self) -> None:
        c = QColorDialog.getColor(QColor(self.color), self, tr("Couleur"))
        if c.isValid():
            self.color = c.name()
            self._paint_color_btn()
            self._style_changed(color=self.color)

    def delete_selected(self) -> None:
        items = self._selected()
        if not items or any(isinstance(i, TextBox) and i.is_editing() for i in items):
            return
        scene = self.canvas.scene()
        for item in items:
            scene.removeItem(item)  # une ligne du PDF reste retirée du fond : elle est bien supprimée
        self.commit()

    # --- Saisie et historique ---
    def _focus_in_toolbar(self) -> bool:
        w = QApplication.focusWidget()
        return w is not None and self.style_bar.isAncestorOf(w)

    def _finish_editing(self) -> None:
        for scene in self.scenes.values():
            for item in scene.overlays():
                if isinstance(item, TextBox):
                    item.finish_editing()

    def _settle_later(self) -> None:
        # Différé : un élément ne doit pas être retiré pendant qu'il traite son propre événement.
        QTimer.singleShot(0, self, self._settle)

    def _settle(self) -> None:
        """Range les pages : textes vidés retirés, lignes ouvertes sans changement rendues au PDF."""
        if self.canvas._pressed:
            return  # bouton de la souris encore enfoncé sur un texte
        for scene in list(self.scenes.values()):
            released = set()
            for item in scene.overlays():
                if not isinstance(item, TextBox) or item.is_editing():
                    continue
                if item.is_empty():
                    scene.removeItem(item)
                elif item.is_pristine() and not item.isSelected():
                    scene.removeItem(item)
                    released.add(item.source)
            scene.set_removed(scene.removed - released)
            if not scene.is_typing():
                self.commit(scene)

    def commit(self, scene: PageScene | None = None) -> None:
        """Ajoute à l'historique l'état de la page, s'il a changé."""
        scene = scene or self.canvas.scene()
        state = scene.snapshot()
        if state != scene.committed:
            self.undo_stack.append((scene, scene.committed))
            self.redo_stack.clear()
            scene.committed = state
        self._refresh_state()

    def undo(self) -> None:
        self._step(self.undo_stack, self.redo_stack)

    def redo(self) -> None:
        self._step(self.redo_stack, self.undo_stack)

    def _step(self, source: list, target: list) -> None:
        self._finish_editing()
        self._settle()
        if not source:
            return
        scene, state = source.pop()
        target.append((scene, scene.committed))
        self.go(scene.index)  # montre la page concernée
        scene.clearSelection()
        scene.restore(state)
        self._refresh_state()

    # --- Enregistrement ---
    def edits(self) -> list:
        result = []
        for index, scene in sorted(self.scenes.items()):
            items, removed = scene.snapshot()
            if removed:
                result.append(RemoveText(index, tuple(removed)))
            result += [item.to_edit(index) for item, _ in items]
        return result

    def save(self) -> bool:
        if not self.doc:
            return False
        if not self.own_copy:
            return self.save_as()
        return self._write(self.path)

    def save_as(self) -> bool:
        if not self.doc:
            return False
        suggestion = unique_path(self.path.with_name(f"{self.path.stem}_modifie.pdf"))
        target, _ = QFileDialog.getSaveFileName(self, tr("Enregistrer le PDF modifié"), str(suggestion), tr("PDF (*.pdf)"))
        if not target:
            return False
        target = Path(target)
        if target.suffix.lower() != ".pdf":
            target = target.with_suffix(".pdf")
        return self._write(target)

    def _write(self, target: Path) -> bool:
        # Valide un texte en cours de saisie avant d'enregistrer.
        self._finish_editing()
        self._settle()
        self.about_to_write.emit(str(target))
        try:
            apply_edits(self.path, target, self.edits(), self.password)
        except ToolError as exc:
            dialogs.warning(self, tr("Enregistrer"), str(exc))
            return False
        except Exception as exc:
            dialogs.warning(self, tr("Enregistrer"), tr("Échec de l'enregistrement : {exc}", exc=exc))
            return False
        page = self.current
        doc = pymupdf.open(stream=target.read_bytes(), filetype="pdf")
        if self.password:
            doc.authenticate(self.password)
        self._set_document(doc, target, self.password)
        self.own_copy = True
        self.go(page)
        self.saved.emit(str(target))
        return True

    # --- État de l'interface ---
    def _refresh_state(self) -> None:
        has_doc = self.doc is not None
        self.empty.setVisible(not has_doc)
        self.workspace.setVisible(has_doc)
        self.save_btn.setEnabled(has_doc)
        self.save_as_btn.setEnabled(has_doc)
        if not has_doc:
            self.title.setText(tr("Éditeur"))
            self.subtitle.setText(tr("Modifiez le texte de vos PDF, ajoutez des images ou masquez une zone."))
            return
        dirty = self.has_changes()
        self.title.setText(("● " if dirty else "") + self.path.name)
        self.subtitle.setText(str(self.path.parent))
        scene = self.canvas.scene()
        pending = isinstance(scene, PageScene) and scene.snapshot() != scene.committed
        self.undo_btn.setEnabled(bool(self.undo_stack) or pending)
        self.redo_btn.setEnabled(bool(self.redo_stack))
        self.delete_btn.setEnabled(bool(self._selected()))
