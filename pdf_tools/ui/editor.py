"""Éditeur PDF intégré : afficher un document et y poser du texte, des images et des rectangles.

Chaque page est une scène Qt exprimée en points PDF (repère visuel, origine en haut à gauche) :
l'aperçu correspond donc exactement à ce qui sera écrit dans le fichier par `core.editor.apply_edits`.
"""
from __future__ import annotations

from pathlib import Path

import pymupdf
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QFont, QKeySequence, QPainter, QPen, QPixmap, QShortcut, QTextBlockFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QFileDialog, QFrame, QGraphicsDropShadowEffect, QGraphicsItem,
    QGraphicsPixmapItem, QGraphicsRectItem, QGraphicsScene, QGraphicsTextItem, QGraphicsView, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSpinBox,
    QSplitter, QToolButton, QVBoxLayout, QWidget,
)

from . import dialogs
from ..core.editor import FONT_FAMILIES, LINE_HEIGHT, ImageEdit, RectEdit, TextEdit, apply_edits
from ..core.pdfio import check_image_size
from ..core.tool import IMAGE_EXT, ToolError, unique_path
from .icons import icon, page_icon, tool_icon
from .theme import ACCENT
from .viewer import page_to_qimage

RENDER_ZOOM = 2.0          # résolution du fond de page (2 px par point : net jusqu'à 200 %)
HANDLE = 9.0               # taille de la poignée de redimensionnement (points)
QT_FAMILIES = {"Sans serif": "Arial", "Serif": "Times New Roman", "Machine à écrire": "Courier New"}
ZOOMS = ["Ajuster à la largeur", "Page entière", "50 %", "75 %", "100 %", "125 %", "150 %", "200 %", "300 %"]
TOOLS = [("select", "Sélection", "Sélectionner, déplacer et redimensionner (Échap)"),
         ("text", "Texte", "Cliquez sur la page pour écrire (double-clic pour modifier un texte)"),
         ("image", "Image", "Choisissez une image puis cliquez sur la page pour la placer"),
         ("rect", "Cadre", "Faites glisser pour dessiner un cadre"),
         ("mask", "Masquer", "Faites glisser pour couvrir une zone d'un rectangle blanc")]
PAGE_MARGIN = 30.0         # marge grise autour de la page dans la scène (points)


# --------------------------------------------------------------------------------------------------
# Éléments posés sur la page
# --------------------------------------------------------------------------------------------------
class TextBox(QGraphicsTextItem):
    """Texte libre : déplaçable, modifiable par double-clic."""

    def __init__(self, text: str, family: str, fontsize: float, color: str, bold: bool, italic: bool) -> None:
        super().__init__()
        self.family, self.fontsize, self.color = family, fontsize, color
        self.bold, self.italic = bold, italic
        self.document().setDocumentMargin(0)
        self.setPlainText(text)
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsFocusable)
        self.setCursor(Qt.SizeAllCursor)
        self.apply_style()

    def apply_style(self) -> None:
        font = QFont(QT_FAMILIES.get(self.family, "Arial"))
        font.setPixelSize(max(1, round(self.fontsize)))  # 1 unité de scène = 1 point PDF
        font.setBold(self.bold)
        font.setItalic(self.italic)
        self.setFont(font)
        self.setDefaultTextColor(QColor(self.color))
        # Interligne fixe identique à celui écrit dans le PDF.
        cursor = QTextCursor(self.document())
        cursor.select(QTextCursor.Document)
        fmt = QTextBlockFormat()
        fmt.setLineHeight(self.fontsize * LINE_HEIGHT, QTextBlockFormat.LineHeightTypes.FixedHeight.value)
        cursor.mergeBlockFormat(fmt)

    def start_editing(self, select_all: bool = False) -> None:
        self.setTextInteractionFlags(Qt.TextEditorInteraction)
        self.setCursor(Qt.IBeamCursor)
        self.setFocus(Qt.MouseFocusReason)
        cursor = self.textCursor()
        cursor.select(QTextCursor.Document) if select_all else cursor.movePosition(QTextCursor.End)
        self.setTextCursor(cursor)

    def is_editing(self) -> bool:
        return bool(self.textInteractionFlags() & Qt.TextEditable)

    def mouseDoubleClickEvent(self, event) -> None:
        if not self.is_editing():
            self.start_editing()
        super().mouseDoubleClickEvent(event)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.setTextInteractionFlags(Qt.NoTextInteraction)
        self.setCursor(Qt.SizeAllCursor)
        cursor = self.textCursor()
        cursor.clearSelection()
        self.setTextCursor(cursor)
        if not self.toPlainText().strip():
            # Un texte vidé disparaît ; retiré après l'événement (pas pendant le changement de focus).
            QTimer.singleShot(0, lambda: self.scene() and not self.toPlainText().strip()
                              and self.scene().removeItem(self))

    def to_edit(self, page: int) -> TextEdit:
        return TextEdit(page, self.pos().x(), self.pos().y(), self.toPlainText(), self.fontsize, self.family,
                        self.color, self.bold, self.italic)


class BoxItem(QGraphicsRectItem):
    """Image, cadre ou cache : déplaçable, redimensionnable par la poignée en bas à droite."""

    def __init__(self, kind: str, rect: QRectF, *, color: str = "#000000", image: Path | None = None) -> None:
        super().__init__(QRectF(0, 0, rect.width(), rect.height()))
        self.kind, self.color, self.image = kind, color, image
        self.pixmap = QPixmap(str(image)) if image else None
        self.ratio = self.pixmap.height() / self.pixmap.width() if self.pixmap and self.pixmap.width() else None
        self._resizing = False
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
class PageScene(QGraphicsScene):
    def __init__(self, page: pymupdf.Page) -> None:
        super().__init__()
        self.page_rect = QRectF(0, 0, page.rect.width, page.rect.height)
        self.setSceneRect(self.page_rect.adjusted(-PAGE_MARGIN, -PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN))
        img = page_to_qimage(page, RENDER_ZOOM)
        scale = page.rect.width / img.width() if img.width() else 1 / RENDER_ZOOM
        bg = QGraphicsPixmapItem(QPixmap.fromImage(img))
        bg.setTransformationMode(Qt.SmoothTransformation)
        bg.setScale(scale)
        bg.setZValue(-100)
        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 3)
        shadow.setColor(QColor(0, 0, 0, 70))
        bg.setGraphicsEffect(shadow)
        self.addItem(bg)

    def overlays(self) -> list:
        return [i for i in self.items(Qt.AscendingOrder) if _is_overlay(i)]


class EditCanvas(QGraphicsView):
    item_created = Signal(object)

    def __init__(self, editor: "EditorPage") -> None:
        super().__init__()
        self.editor = editor
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        self.setBackgroundBrush(QColor("#E7E9EE"))
        self.setFrameShape(QFrame.NoFrame)
        self.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self._drag_start: QPointF | None = None
        self._preview: QGraphicsRectItem | None = None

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

    def mouseMoveEvent(self, event) -> None:
        if self._drag_start is not None and self._preview:
            pos = self.mapToScene(event.position().toPoint())
            self._preview.setRect(QRectF(self._drag_start, pos).normalized().intersected(self._page_rect()))
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_start is not None and self._preview:
            rect = self._preview.rect()
            self.scene().removeItem(self._preview)
            self._preview, self._drag_start = None, None
            if rect.width() >= 3 and rect.height() >= 3:
                self.item_created.emit((self.editor.tool, rect))
            return
        super().mouseReleaseEvent(event)


# --------------------------------------------------------------------------------------------------
# Page « Éditeur »
# --------------------------------------------------------------------------------------------------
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
        self.undo_stack: list[tuple[str, list, PageScene]] = []

        # --- Barre du haut : fichier + enregistrement ---
        top = QHBoxLayout()
        self.title = QLabel("Éditeur")
        self.title.setObjectName("PageTitle")
        self.title.setTextFormat(Qt.PlainText)
        self.subtitle = QLabel()
        self.subtitle.setObjectName("Muted")
        self.subtitle.setTextFormat(Qt.PlainText)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        top.addLayout(titles)
        top.addStretch()
        open_btn = QPushButton("Ouvrir un PDF…")
        open_btn.setIcon(icon("open"))
        open_btn.clicked.connect(self.open_requested.emit)
        self.save_as_btn = QPushButton("Enregistrer sous…")
        self.save_as_btn.setIcon(icon("save_as"))
        self.save_as_btn.clicked.connect(self.save_as)
        self.save_btn = QPushButton("Enregistrer")
        self.save_btn.setObjectName("Primary")
        self.save_btn.setToolTip("Enregistrer (Ctrl+S)")
        self.save_btn.setIcon(icon("save", "#FFFFFF"))
        self.save_btn.clicked.connect(self.save)
        for b in (open_btn, self.save_as_btn, self.save_btn):
            top.addWidget(b)

        # --- Barre d'outils ---
        self.toolbar = QFrame()
        self.toolbar.setObjectName("Toolbar")
        bar = QHBoxLayout(self.toolbar)
        bar.setContentsMargins(8, 6, 8, 6)
        bar.setSpacing(4)
        self.tool_group = QButtonGroup(self)
        self.tool_buttons: dict[str, QToolButton] = {}
        for key, label, tip in TOOLS:
            b = QToolButton()
            b.setObjectName("ToolToggle")
            b.setIcon(tool_icon(key))
            b.setText(label)
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setToolTip(tip)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            self.tool_group.addButton(b)
            self.tool_buttons[key] = b
            bar.addWidget(b)
        bar.addWidget(self._separator())

        self.family = QComboBox()
        self.family.addItems(list(FONT_FAMILIES))
        self.family.setToolTip("Police")
        self.size = QSpinBox()
        self.size.setRange(4, 300)
        self.size.setValue(14)
        self.size.setSuffix(" pt")
        self.size.setToolTip("Taille du texte")
        self.bold = self._toggle("bold", "Gras")
        self.italic = self._toggle("italic", "Italique")
        self.color = "#1F2430"
        self.color_btn = QToolButton()
        self.color_btn.setToolTip("Couleur du texte et des cadres")
        self.color_btn.clicked.connect(self._pick_color)
        self._paint_color_btn()
        for w in (self.family, self.size, self.bold, self.italic, self.color_btn):
            bar.addWidget(w)
        self.family.currentIndexChanged.connect(lambda _: self._style_changed())
        self.size.valueChanged.connect(lambda _: self._style_changed())
        self.bold.toggled.connect(lambda _: self._style_changed())
        self.italic.toggled.connect(lambda _: self._style_changed())
        bar.addWidget(self._separator())

        self.undo_btn = self._tool_btn("undo", "Annuler (Ctrl+Z)", self.undo)
        self.delete_btn = self._tool_btn("delete", "Supprimer l'élément sélectionné (Suppr)", self.delete_selected)
        bar.addWidget(self.undo_btn)
        bar.addWidget(self.delete_btn)
        bar.addStretch()

        self.prev_btn = self._tool_btn("prev", "Page précédente", lambda: self.go(self.current - 1))
        self.page_spin = QSpinBox()
        self.page_spin.setMinimum(1)
        self.page_spin.valueChanged.connect(lambda v: self.go(v - 1))
        self.page_total = QLabel()
        self.next_btn = self._tool_btn("next", "Page suivante", lambda: self.go(self.current + 1))
        self.zoom = QComboBox()
        self.zoom.addItems(ZOOMS)
        self.zoom.currentIndexChanged.connect(lambda _: self.apply_zoom())
        for w in (self.prev_btn, self.page_spin, self.page_total, self.next_btn, self.zoom):
            bar.addWidget(w)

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
        msg = QLabel("Ouvrez un PDF pour y ajouter du texte, des images ou masquer une zone.\n"
                     "Vous pouvez aussi faire un clic droit sur un document de la bibliothèque › "
                     "« Modifier dans l'éditeur intégré ».")
        msg.setAlignment(Qt.AlignCenter)
        msg.setObjectName("Muted")
        start = QPushButton("Ouvrir un PDF…")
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
        layout.setContentsMargins(24, 20, 24, 16)
        layout.addLayout(top)
        layout.addWidget(self.empty, 1)
        layout.addWidget(self.workspace, 1)

        for seq, slot in ((QKeySequence.Save, self.save), (QKeySequence.SaveAs, self.save_as),
                          (QKeySequence.Undo, self.undo), (QKeySequence.Delete, self.delete_selected),
                          ("Escape", lambda: self.set_tool("select")),
                          (QKeySequence.MoveToNextPage, lambda: self.go(self.current + 1)),
                          (QKeySequence.MoveToPreviousPage, lambda: self.go(self.current - 1)),
                          (QKeySequence.ZoomIn, lambda: self.step_zoom(1)),
                          (QKeySequence.ZoomOut, lambda: self.step_zoom(-1))):
            QShortcut(QKeySequence(seq), self, activated=slot, context=Qt.WidgetWithChildrenShortcut)
        self.set_tool("select")
        self._refresh_state()

    # --- petits constructeurs ---
    def _separator(self) -> QFrame:
        line = QFrame()
        line.setFrameShape(QFrame.VLine)
        line.setObjectName("Separator")
        return line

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
        pix = QPixmap(18, 18)
        pix.fill(QColor(self.color))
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
            dialogs.warning(self, "Éditeur", f"Impossible d'ouvrir {path.name} : {exc}")
            return False
        password = None
        if doc.needs_pass:
            while True:
                password, ok = QInputDialog.getText(self, "Document protégé", f"Mot de passe pour {path.name} :",
                                                    QLineEdit.Password)
                if not ok:
                    doc.close()
                    return False
                if doc.authenticate(password):
                    break
        if not doc.permissions & pymupdf.PDF_PERM_MODIFY:
            doc.close()
            dialogs.warning(self, "Éditeur", f"{path.name} est protégé contre la modification par son "
                                             "propriétaire. Utilisez d'abord l'outil « Déverrouiller le PDF ».")
            return False
        if not doc.page_count:
            doc.close()
            dialogs.warning(self, "Éditeur", f"{path.name} ne contient aucune page.")
            return False
        self._set_document(doc, path, password)
        self.own_copy = False  # « Enregistrer » proposera d'abord une copie, sans toucher à l'original
        return True

    def _set_document(self, doc, path: Path, password: str | None) -> None:
        self.close_document()
        self.doc, self.path, self.password = doc, path, password
        self.scenes.clear()
        self.undo_stack.clear()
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
        return any(scene.overlays() for scene in self.scenes.values())

    def confirm_discard(self) -> bool:
        """Avant de quitter le document : propose d'enregistrer les éléments ajoutés."""
        if not self.has_changes():
            return True
        box = QMessageBox(QMessageBox.Question, "Éditeur",
                          f"Les modifications de {self.path.name} ne sont pas enregistrées.", parent=self)
        box.setTextFormat(Qt.PlainText)
        save = box.addButton("Enregistrer…", QMessageBox.AcceptRole)
        discard = box.addButton("Ne pas enregistrer", QMessageBox.DestructiveRole)
        box.addButton("Annuler", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is save:
            return self.save()
        return box.clickedButton() is discard

    def _scene(self, index: int) -> PageScene:
        if index not in self.scenes:
            scene = PageScene(self.doc[index])
            scene.selectionChanged.connect(self._selection_changed)
            scene.changed.connect(lambda _: self._refresh_state())
            self.scenes[index] = scene
        return self.scenes[index]

    def go(self, index: int) -> None:
        if not self.doc:
            return
        index = max(0, min(self.doc.page_count - 1, index))
        if index == self.current:
            return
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
        text = self.zoom.currentText()
        vw = max(200, self.canvas.viewport().width() - 4)
        vh = max(200, self.canvas.viewport().height() - 4)
        r = scene.sceneRect()  # page + marge grise : « ajuster » ne crée pas de barre horizontale
        if text.startswith("Ajuster"):
            z = vw / r.width()
        elif text.startswith("Page"):
            z = min(vw / r.width(), vh / r.height())
        else:
            z = int(text.split()[0]) / 100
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
        self.zoom.setCurrentText(f"{target} %")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.zoom.currentIndex() <= 1:
            self.apply_zoom()

    # --- Outils ---
    def set_tool(self, key: str) -> None:
        if key == "image":
            path, _ = QFileDialog.getOpenFileName(self, "Choisir une image", "",
                                                  "Images (" + " ".join(f"*{e}" for e in IMAGE_EXT) + ")")
            if not path:
                key = "select"
            else:
                try:
                    check_image_size(Path(path))
                except ToolError as exc:
                    dialogs.warning(self, "Image", str(exc))
                    key = "select"
                else:
                    self.pending_image = Path(path)
        self.tool = key
        self.tool_buttons[key].setChecked(True)
        scene = self.canvas.scene()
        if key == "select" and scene and isinstance(scene.focusItem(), TextBox):
            scene.focusItem().clearFocus()  # Échap termine la saisie en cours
        self.canvas.setDragMode(QGraphicsView.RubberBandDrag if key == "select" else QGraphicsView.NoDrag)
        self.canvas.viewport().setCursor(Qt.ArrowCursor if key == "select" else Qt.CrossCursor)
        hints = {"select": "Cliquez sur un élément pour le sélectionner · glissez pour le déplacer · "
                           "poignée rouge pour redimensionner · double-clic sur un texte pour le modifier",
                 "text": "Cliquez à l'endroit où écrire le texte.",
                 "image": f"Cliquez sur la page pour placer « {self.pending_image.name if self.pending_image else ''} ».",
                 "rect": "Faites glisser sur la page pour dessiner un cadre.",
                 "mask": "Faites glisser sur la zone à masquer (rectangle blanc)."}
        self.hint.setText(hints[key])

    def _create_item(self, request) -> None:
        kind, where = request
        scene = self.canvas.scene()
        if kind == "text":
            item = TextBox("Votre texte", self.family.currentText(), self.size.value(), self.color,
                           self.bold.isChecked(), self.italic.isChecked())
            item.setPos(where)
        elif kind == "image":
            if not self.pending_image:
                return
            item = BoxItem("image", QRectF(where.x(), where.y(), 1, 1), image=self.pending_image)
            if item.pixmap.isNull():
                dialogs.warning(self, "Image", f"Image illisible : {self.pending_image.name}")
                return
            w = min(160.0, scene.page_rect.width() / 2)
            item.setRect(QRectF(0, 0, w, w * (item.ratio or 1)))
        else:
            item = BoxItem(kind, where, color=self.color)
        scene.addItem(item)
        scene.clearSelection()
        item.setSelected(True)
        self.undo_stack.append(("add", [item], scene))
        self.set_tool("select")
        if isinstance(item, TextBox):
            self.canvas.setFocus()
            item.start_editing(select_all=True)
        self._refresh_state()

    def _selected(self) -> list:
        scene = self.canvas.scene()
        return [i for i in scene.selectedItems() if _is_overlay(i)] if scene else []

    def _selection_changed(self) -> None:
        texts = [i for i in self._selected() if isinstance(i, TextBox)]
        if len(texts) == 1:  # les réglages affichent le style du texte sélectionné
            t = texts[0]
            for w, setter in ((self.family, lambda: self.family.setCurrentText(t.family)),
                              (self.size, lambda: self.size.setValue(round(t.fontsize))),
                              (self.bold, lambda: self.bold.setChecked(t.bold)),
                              (self.italic, lambda: self.italic.setChecked(t.italic))):
                w.blockSignals(True)
                setter()
                w.blockSignals(False)
            self.color = t.color
            self._paint_color_btn()
        self._refresh_state()

    def _style_changed(self) -> None:
        for item in self._selected():
            if isinstance(item, TextBox):
                item.family, item.fontsize = self.family.currentText(), float(self.size.value())
                item.bold, item.italic, item.color = self.bold.isChecked(), self.italic.isChecked(), self.color
                item.apply_style()
            elif isinstance(item, BoxItem) and item.kind == "rect":
                item.color = self.color
                item.update()

    def _pick_color(self) -> None:
        from PySide6.QtWidgets import QColorDialog
        c = QColorDialog.getColor(QColor(self.color), self, "Couleur")
        if c.isValid():
            self.color = c.name()
            self._paint_color_btn()
            self._style_changed()

    def delete_selected(self) -> None:
        items = self._selected()
        if not items or any(isinstance(i, TextBox) and i.is_editing() for i in items):
            return
        scene = self.canvas.scene()
        for item in items:
            scene.removeItem(item)
        self.undo_stack.append(("remove", items, scene))
        self._refresh_state()

    def undo(self) -> None:
        if not self.undo_stack:
            return
        action, items, scene = self.undo_stack.pop()
        for item in items:
            if action == "add" and item.scene() is scene:
                scene.removeItem(item)
            elif action == "remove":
                scene.addItem(item)
        self._refresh_state()

    # --- Enregistrement ---
    def edits(self) -> list:
        result = []
        for index, scene in sorted(self.scenes.items()):
            for item in scene.overlays():
                if isinstance(item, TextBox) and not item.toPlainText().strip():
                    continue
                result.append(item.to_edit(index))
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
        target, _ = QFileDialog.getSaveFileName(self, "Enregistrer le PDF modifié", str(suggestion), "PDF (*.pdf)")
        if not target:
            return False
        target = Path(target)
        if target.suffix.lower() != ".pdf":
            target = target.with_suffix(".pdf")
        return self._write(target)

    def _write(self, target: Path) -> bool:
        # Valide un texte en cours de saisie avant d'enregistrer.
        focus = self.canvas.scene().focusItem() if self.canvas.scene() else None
        if isinstance(focus, TextBox):
            focus.clearFocus()
        self.about_to_write.emit(str(target))
        try:
            apply_edits(self.path, target, self.edits(), self.password)
        except ToolError as exc:
            dialogs.warning(self, "Enregistrer", str(exc))
            return False
        except Exception as exc:
            dialogs.warning(self, "Enregistrer", f"Échec de l'enregistrement : {exc}")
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
            self.title.setText("Éditeur")
            self.subtitle.setText("Ajoutez du texte et des images à vos PDF, ou masquez une zone.")
            return
        dirty = self.has_changes()
        self.title.setText(("● " if dirty else "") + self.path.name)
        self.subtitle.setText(str(self.path.parent))
        self.undo_btn.setEnabled(bool(self.undo_stack))
        self.delete_btn.setEnabled(bool(self._selected()))
