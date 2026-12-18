"""Lecteur PDF intégré : miniatures, zoom, navigation, recherche, copie du texte."""
from __future__ import annotations

from pathlib import Path

import pymupdf
from . import dialogs
from .icons import icon, page_icon
from .responsive import FlowLayout, group, set_compact
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QComboBox, QFrame, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QScrollArea,
    QSpinBox, QSplitter, QTabWidget, QToolButton, QVBoxLayout, QWidget,
)
from ..i18n import tr

ZOOMS = ["Ajuster à la largeur", "Page entière", "50 %", "75 %", "100 %", "125 %", "150 %", "200 %", "300 %"]


MAX_VIEW_PIXELS = 60_000_000
COMPACT_WIDTH, NARROW_WIDTH = 1180, 700   # boutons réduits aux icônes ; miniatures masquées


def page_to_qimage(page: pymupdf.Page, zoom: float) -> QImage:
    area = page.rect.width * page.rect.height * zoom * zoom
    if area > MAX_VIEW_PIXELS:  # page géante ou zoom extrême : on plafonne la mémoire utilisée
        zoom *= (MAX_VIEW_PIXELS / area) ** 0.5
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
    return img.copy()  # détache l'image du tampon de MuPDF


class PdfViewer(QWidget):
    tools_requested = Signal(str)  # chemin du fichier
    edit_requested = Signal(str)

    def __init__(self, path: Path, password: str | None = None) -> None:
        super().__init__()
        self.path = Path(path)
        self.doc = pymupdf.open(str(self.path))
        if self.doc.needs_pass and not self.doc.authenticate(password or ""):
            raise PermissionError("Mot de passe requis")
        self.current = 0
        self.view_rotation = 0
        self.hits: list[tuple[int, pymupdf.Rect]] = []
        self.hit_index = -1

        # --- Barre d'outils ---
        toolbar = QFrame()
        toolbar.setObjectName("Toolbar")
        bar = FlowLayout(toolbar, spacing=12, push_last=True)
        bar.setContentsMargins(8, 6, 8, 6)
        self.prev_btn = self._btn("prev", tr("Page précédente (PgUp)"), lambda: self.go(self.current - 1))
        self.next_btn = self._btn("next", tr("Page suivante (PgDown)"), lambda: self.go(self.current + 1))
        self.page_spin = QSpinBox()
        self.page_spin.setRange(1, max(1, self.doc.page_count))
        self.page_spin.setFixedWidth(68)
        self.page_spin.valueChanged.connect(lambda v: self.go(v - 1))
        self.page_total = QLabel(f"/ {self.doc.page_count}")
        self.zoom_combo = QComboBox()
        for zoom in ZOOMS:
            self.zoom_combo.addItem(tr(zoom), zoom)
        self.zoom_combo.currentIndexChanged.connect(lambda _: self.render())
        zoom_out = self._btn("zoom_out", tr("Zoom arrière (Ctrl+-)"), lambda: self._step_zoom(-1))
        zoom_in = self._btn("zoom_in", tr("Zoom avant (Ctrl++)"), lambda: self._step_zoom(1))
        rotate = self._btn("rotate", tr("Faire pivoter l'affichage"), self._rotate_view)
        copy = self._btn("copy", tr("Copie le texte de la page courante"), self._copy_text, tr("Copier le texte"))
        tools = QPushButton(tr("Outils…"))
        tools.setIcon(icon("tools", "#4B5263", 16))
        tools.setToolTip(tr("Outils pour ce PDF"))
        tools.clicked.connect(lambda: self.tools_requested.emit(str(self.path)))
        edit = QPushButton(tr("Modifier"))
        edit.setIcon(icon("editor", "#FFFFFF", 16))
        edit.setObjectName("Primary")
        edit.setToolTip(tr("Modifier le texte, ajouter des images ou masquer une zone dans l'éditeur intégré"))
        edit.clicked.connect(lambda: self.edit_requested.emit(str(self.path)))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(tr("Rechercher…"))
        self.search_edit.setFixedWidth(130)
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.returnPressed.connect(self._search_or_next)
        self.search_info = QLabel()
        self.search_info.setObjectName("Muted")
        bar.addWidget(group(self.prev_btn, self.page_spin, self.page_total, self.next_btn))
        bar.addWidget(group(zoom_out, self.zoom_combo, zoom_in, rotate, copy))
        bar.addWidget(group(self.search_edit, self._btn("up", tr("Résultat précédent"), lambda: self._next_hit(-1)),
                            self._btn("down", tr("Résultat suivant (Entrée)"), lambda: self._next_hit(1)),
                            self.search_info))
        bar.addWidget(group(tools, edit, spacing=6))
        self.compact_buttons = [copy, tools]

        # --- Miniatures + page ---
        self.thumbs = QListWidget()
        self.thumbs.setViewMode(QListWidget.IconMode)
        self.thumbs.setFlow(QListWidget.TopToBottom)
        self.thumbs.setWrapping(False)
        self.thumbs.setIconSize(QSize(110, 150))
        self.thumbs.setSpacing(6)
        self.thumbs.setMovement(QListWidget.Static)
        self.thumbs.setFixedWidth(150)
        self.thumbs.setObjectName("Thumbs")
        self.thumbs.currentRowChanged.connect(lambda r: r >= 0 and self.go(r))
        for i in range(self.doc.page_count):
            item = QListWidgetItem(str(i + 1))
            item.setSizeHint(QSize(120, 175))
            self.thumbs.addItem(item)
        self._thumb_next = 0
        self._thumb_timer = QTimer(self, interval=0)
        self._thumb_timer.timeout.connect(self._render_next_thumb)
        self._thumb_timer.start()

        self.page_label = QLabel()
        self.page_label.setAlignment(Qt.AlignCenter)
        self.page_label.setStyleSheet("background: transparent; padding: 10px;")
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.page_label)
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignCenter)
        self.scroll.setObjectName("PageArea")

        splitter = QSplitter()
        splitter.addWidget(self.thumbs)
        splitter.addWidget(self.scroll)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([150, 10_000])  # miniatures à largeur fixe : tout le reste pour la page

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.addWidget(toolbar)
        layout.addWidget(splitter, 1)

        for keys, slot in ((QKeySequence.MoveToNextPage, lambda: self.go(self.current + 1)),
                           (QKeySequence.MoveToPreviousPage, lambda: self.go(self.current - 1)),
                           (QKeySequence.ZoomIn, lambda: self._step_zoom(1)),
                           (QKeySequence.ZoomOut, lambda: self._step_zoom(-1)),
                           (QKeySequence.Find, self.search_edit.setFocus)):
            QShortcut(keys, self, activated=slot)
        QTimer.singleShot(0, lambda: self.go(0, force=True))

    def _btn(self, icon_name, tip, slot, text: str | None = None) -> QToolButton:
        b = QToolButton()
        b.setIcon(icon(icon_name))
        if text:
            b.setText(text)
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        b.setToolTip(tip)
        b.clicked.connect(slot)
        return b

    # --- Navigation & rendu ---
    def go(self, index: int, force: bool = False) -> None:
        if not self.doc.page_count:
            return
        index = max(0, min(self.doc.page_count - 1, index))
        if index == self.current and not force:
            return
        self.current = index
        for w, v in ((self.page_spin, index + 1),):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)
        self.thumbs.blockSignals(True)
        self.thumbs.setCurrentRow(index)
        self.thumbs.blockSignals(False)
        self.prev_btn.setEnabled(index > 0)
        self.next_btn.setEnabled(index < self.doc.page_count - 1)
        self.render()
        self.scroll.verticalScrollBar().setValue(0)

    def zoom_factor(self) -> float:
        page = self.doc[self.current]
        rect = page.rect if self.view_rotation % 180 == 0 else pymupdf.Rect(0, 0, page.rect.height, page.rect.width)
        text = self.zoom_combo.currentData()
        avail_w = max(200, self.scroll.viewport().width() - 24)
        avail_h = max(200, self.scroll.viewport().height() - 24)
        if text.startswith("Ajuster"):
            return avail_w / rect.width
        if text.startswith("Page"):
            return min(avail_w / rect.width, avail_h / rect.height)
        return int(text.split()[0]) / 100

    def render(self) -> None:
        if not self.doc.page_count:
            return
        page = self.doc[self.current]
        dpr = self.devicePixelRatioF()
        zoom = self.zoom_factor()
        img = page_to_qimage(page, zoom * dpr)
        hits = [r for p, r in self.hits if p == self.current]
        if hits:
            painter = QPainter(img)
            for r in hits:
                active = self.hit_index >= 0 and self.hits[self.hit_index] == (self.current, r)
                color = QColor(255, 120, 0, 110) if active else QColor(255, 230, 0, 100)
                vr = r * page.rotation_matrix * (zoom * dpr)
                painter.fillRect(int(vr.x0), int(vr.y0), int(vr.width) + 1, int(vr.height) + 1, color)
            painter.end()
        pix = QPixmap.fromImage(img)
        if self.view_rotation:
            from PySide6.QtGui import QTransform
            pix = pix.transformed(QTransform().rotate(self.view_rotation))
        pix.setDevicePixelRatio(dpr)
        self.page_label.setPixmap(pix)

    def _render_next_thumb(self) -> None:
        if self._thumb_next >= self.doc.page_count:
            self._thumb_timer.stop()
            return
        i = self._thumb_next
        page = self.doc[i]
        img = page_to_qimage(page, 140 / max(page.rect.width, page.rect.height))
        self.thumbs.item(i).setIcon(page_icon(QPixmap.fromImage(img)))
        self._thumb_next += 1

    def _step_zoom(self, delta: int) -> None:
        current = self.zoom_factor() * 100
        steps = [50, 75, 100, 125, 150, 200, 300]
        if delta > 0:
            target = next((s for s in steps if s > current + 1), steps[-1])
        else:
            target = next((s for s in reversed(steps) if s < current - 1), steps[0])
        self.zoom_combo.setCurrentIndex(self.zoom_combo.findData(f"{target} %"))

    def _rotate_view(self) -> None:
        self.view_rotation = (self.view_rotation + 90) % 360
        self.render()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        set_compact(self.compact_buttons, self.width() < COMPACT_WIDTH)
        self.thumbs.setVisible(self.width() >= NARROW_WIDTH)
        if self.zoom_combo.currentIndex() <= 1:
            self.render()

    def _copy_text(self) -> None:
        QGuiApplication.clipboard().setText(self.doc[self.current].get_text())

    # --- Recherche ---
    def _search_or_next(self) -> None:
        query = self.search_edit.text().strip()
        if not query:
            self.hits, self.hit_index = [], -1
            self.search_info.setText("")
            self.render()
            return
        if getattr(self, "_last_query", None) == query and self.hits:
            self._next_hit(1)
            return
        self._last_query = query
        self.hits = [(p.number, r) for p in self.doc for r in p.search_for(query)]
        self.hit_index = -1
        if not self.hits:
            self.search_info.setText(tr("Aucun résultat"))
            self.render()
            return
        # premier résultat à partir de la page courante
        self.hit_index = next((i for i, (p, _) in enumerate(self.hits) if p >= self.current), 0) - 1
        self._next_hit(1)

    def _next_hit(self, delta: int) -> None:
        if not self.hits:
            return
        self.hit_index = (self.hit_index + delta) % len(self.hits)
        page, _ = self.hits[self.hit_index]
        self.search_info.setText(f"{self.hit_index + 1}/{len(self.hits)}")
        self.go(page, force=True)

    def close_document(self) -> None:
        self._thumb_timer.stop()
        self.doc.close()


class ViewerPage(QWidget):
    tools_requested = Signal(str)
    edit_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.empty = QLabel(tr("Aucun document ouvert.\nDouble-cliquez sur un PDF de la bibliothèque ou utilisez "
                               "Fichier ▸ Ouvrir (Ctrl+O)."))
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setObjectName("Muted")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.empty)
        layout.addWidget(self.tabs)
        self._refresh_empty()

    def open(self, path: Path | str) -> bool:
        path = Path(path)
        for i in range(self.tabs.count()):
            if self.tabs.widget(i).path == path:
                self.tabs.setCurrentIndex(i)
                return True
        password = None
        while True:
            try:
                viewer = PdfViewer(path, password)
                break
            except PermissionError:
                password, ok = QInputDialog.getText(self, tr("Document protégé"),
                                                    tr("Mot de passe pour {name} :", name=path.name),
                                                    QLineEdit.Password)
                if not ok:
                    return False
            except Exception as exc:
                dialogs.warning(self, tr("Ouverture impossible"), f"{path.name} : {exc}")
                return False
        viewer.tools_requested.connect(self.tools_requested)
        viewer.edit_requested.connect(self.edit_requested)
        self.tabs.addTab(viewer, path.name)
        self.tabs.setTabToolTip(self.tabs.count() - 1, str(path))
        self.tabs.setCurrentWidget(viewer)
        self._refresh_empty()
        return True

    def current_path(self) -> Path | None:
        w = self.tabs.currentWidget()
        return w.path if w else None

    def release(self, path: Path | str) -> bool:
        """Ferme les onglets affichant `path` (avant que le fichier soit remplacé). Renvoie True s'il y en avait."""
        target = Path(path).resolve()
        found = False
        for i in reversed(range(self.tabs.count())):
            if self.tabs.widget(i).path.resolve() == target:
                self.close_tab(i)
                found = True
        return found

    def close_tab(self, index: int) -> None:
        w = self.tabs.widget(index)
        self.tabs.removeTab(index)
        w.close_document()
        w.deleteLater()
        self._refresh_empty()

    def _refresh_empty(self) -> None:
        has = self.tabs.count() > 0
        self.tabs.setVisible(has)
        self.empty.setVisible(not has)
