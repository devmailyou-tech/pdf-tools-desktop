"""Feuille de style Qt (thème clair moderne)."""
from pathlib import Path

ACCENT = "#E5322D"
ACCENT_DARK = "#C72823"
ACCENT_SOFT = "#FDECEC"
INK = "#1F2430"
MUTED = "#6B7280"
LINE = "#E5E7EC"
FIELD = "#D3D7DF"    # contour des champs et des boutons
BG = "#F6F7F9"
SIDEBAR = "#141925"
CANVAS = "#E7E9EE"   # fond gris autour des pages

CATEGORY_COLORS = {
    "Organiser": "#E5322D", "Modifier": "#7B61FF", "Convertir": "#1E88E5",
    "Optimiser": "#2BB673", "Sécuriser": "#F59E0B", "OCR et extraction": "#0EA5A4",
}

ASSETS = (Path(__file__).parent / "assets").as_posix()

STYLESHEET = f"""
QWidget {{ font-size: 10pt; color: {INK}; }}
QMainWindow, QDialog {{ background: {BG}; }}

/* --- Barre latérale --- */
#Sidebar {{ background: {SIDEBAR}; border: none; }}
#Sidebar #Logo {{ background: {ACCENT}; color: white; border-radius: 10px; font-weight: 800; font-size: 9pt; }}
#Sidebar #AppTitle {{ color: white; font-size: 13pt; font-weight: 700; }}
#Sidebar #AppSubtitle {{ color: #8A93A6; font-size: 8pt; }}
#SidebarAction {{ background: {ACCENT}; color: white; border: none; border-radius: 9px; padding: 10px;
                  margin: 0 12px; font-weight: 600; }}
#SidebarAction:hover {{ background: {ACCENT_DARK}; }}
#SidebarAction:pressed {{ background: #A81F1B; }}
#Sidebar QListWidget {{ background: transparent; border: none; color: #B4BBCA; outline: 0; font-size: 10.5pt; }}
#Sidebar QListWidget::item {{ padding: 10px 12px; border-radius: 9px; margin: 2px 12px; }}
#Sidebar QListWidget::item:hover:!selected {{ background: #1F2635; color: white; }}
#Sidebar QListWidget::item:selected {{ background: #2B3347; color: white; }}
#SidebarToggle {{ border-radius: 8px; padding: 6px; }}
#SidebarToggle:hover {{ background: #1F2635; }}
#SidebarToggle:pressed {{ background: #2B3347; }}
#Sidebar #SidebarFooter {{ color: #80899C; font-size: 8pt; padding: 8px 18px; }}

/* --- Titres et textes --- */
#PageTitle {{ font-size: 18pt; font-weight: 700; }}
#SectionTitle {{ font-size: 11pt; font-weight: 700; margin-top: 8px; }}
#Muted {{ color: {MUTED}; }}
#Hint {{ color: {MUTED}; background: white; border-top: 1px solid {LINE}; padding: 7px 14px; font-size: 9pt; }}

/* --- Boutons --- */
QPushButton {{ background: white; border: 1px solid {FIELD}; border-radius: 8px; padding: 7px 13px; }}
QPushButton:hover {{ border-color: #AEB4C0; background: #F9FAFB; }}
QPushButton:focus {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: #EEF0F4; }}
QPushButton:checked {{ background: {ACCENT_SOFT}; border-color: #F6C3C1; color: {ACCENT_DARK}; }}
QPushButton:disabled {{ color: #9AA0AC; background: #F1F2F5; border-color: {LINE}; }}
QPushButton:flat {{ background: transparent; border-color: transparent; color: {ACCENT_DARK}; }}
QPushButton::menu-indicator {{ image: url("{ASSETS}/chevron-down.png"); width: 12px; height: 12px;
    subcontrol-origin: padding; subcontrol-position: right center; right: 9px; }}
QPushButton#WithMenu {{ padding-right: 28px; }}
QPushButton#Primary {{ background: {ACCENT}; color: white; border: 1px solid {ACCENT}; font-weight: 600;
    padding: 7px 16px; }}
QPushButton#Primary:hover {{ background: {ACCENT_DARK}; border-color: {ACCENT_DARK}; }}
QPushButton#Primary:focus {{ border-color: #7F1613; }}
QPushButton#Primary:pressed {{ background: #A81F1B; }}
QPushButton#Primary:disabled {{ background: #F0A3A1; border-color: #F0A3A1; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 7px; padding: 6px 8px; }}
QToolButton:hover {{ background: #EEF0F4; }}
QToolButton:focus {{ border-color: #F0A3A1; }}
QToolButton:pressed {{ background: {ACCENT_SOFT}; }}
QToolButton:disabled {{ color: #B4B8C2; }}
QToolButton#ToolToggle:checked {{ background: {ACCENT_SOFT}; color: {ACCENT_DARK}; border-color: #F6C3C1; }}
QToolButton#ToolCard {{ background: white; border: 1px solid {LINE}; border-radius: 12px; padding: 10px;
                        text-align: left; }}
QToolButton#ToolCard:hover {{ border: 1px solid {ACCENT}; background: #FFF8F8; }}

/* --- Champs --- */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
    background: white; border: 1px solid {FIELD}; border-radius: 8px; padding: 6px 8px;
    selection-background-color: #F6B9B7; selection-color: {INK}; }}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: #AEB4C0; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{
    border-color: {ACCENT}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QPlainTextEdit:disabled {{
    background: #F6F7F9; color: #9AA0AC; border-color: {LINE}; }}
QComboBox {{ padding-right: 24px; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url("{ASSETS}/chevron-down.png"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: white; border: 1px solid {LINE}; selection-background-color: {ACCENT_SOFT};
    selection-color: {INK}; outline: 0; padding: 4px; }}
QSpinBox, QDoubleSpinBox {{ padding-right: 22px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ border: none; background: transparent; width: 20px;
    subcontrol-origin: border; subcontrol-position: top right; margin-top: 3px; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ border: none; background: transparent; width: 20px;
    subcontrol-origin: border; subcontrol-position: bottom right; margin-bottom: 3px; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{ASSETS}/chevron-up.png"); width: 10px; height: 10px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("{ASSETS}/chevron-down.png"); width: 10px;
    height: 10px; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid #B4BAC6; border-radius: 5px; background: white; }}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("{ASSETS}/check.png"); }}
QCheckBox::indicator:disabled {{ background: #EEF0F4; border-color: {LINE}; }}

/* --- Listes et tableaux --- */
QTableView, QListWidget, QTreeWidget {{ background: white; border: 1px solid {LINE}; border-radius: 10px;
    selection-background-color: {ACCENT_SOFT}; selection-color: {INK}; alternate-background-color: #FAFBFD; }}
QTableView::item {{ padding: 4px 6px; border: none; }}
QHeaderView::section {{ background: #F7F8FA; border: none; border-bottom: 1px solid {LINE}; padding: 8px 6px;
    font-weight: 600; color: #4B5263; }}
QListWidget#Thumbs {{ background: {BG}; border: none; }}
QListWidget#Thumbs::item {{ border-radius: 8px; padding: 4px; color: {MUTED}; }}
QListWidget#Thumbs::item:selected {{ background: {ACCENT_SOFT}; color: {ACCENT}; border: 2px solid {ACCENT}; }}

/* --- Fenêtre d'un outil --- */
#DialogFooter {{ background: white; border-top: 1px solid {LINE}; }}
#CardTitle {{ font-size: 10.5pt; font-weight: 700; }}
#FieldLabel {{ color: #4B5263; font-size: 9pt; font-weight: 600; }}
#FieldHint {{ color: {MUTED}; font-size: 8.5pt; }}
QListWidget#FileList {{ background: #FAFBFD; border: 1px solid {LINE}; border-radius: 10px; padding: 4px; outline: 0; }}
QListWidget#FileList::item {{ padding: 6px 8px; border-radius: 7px; }}
QListWidget#FileList::item:selected {{ background: {ACCENT_SOFT}; color: {INK}; }}
QListWidget#FileList[empty="true"] {{ background: #FAFBFD; border: 2px dashed #C9CED8; }}
QListWidget#FileList[empty="true"]:hover {{ border-color: {ACCENT}; background: #FFF8F8; }}
#Status {{ border-radius: 10px; padding: 10px 12px; }}
#Status[kind="info"] {{ color: {MUTED}; padding: 0; }}
#Status[kind="ok"] {{ background: #ECF8F1; border: 1px solid #BFE6CE; color: #14532D; }}
#Status[kind="warning"], #Banner {{ background: #FFF7E6; border: 1px solid #F5DCA6; color: #7A4B00; }}
#Status[kind="error"] {{ background: {ACCENT_SOFT}; border: 1px solid #F6C3C1; color: #8F1D19; }}
#Banner {{ border-radius: 10px; padding: 10px 12px; }}
QProgressBar#Thin {{ border: none; border-radius: 3px; background: {LINE}; max-height: 6px; min-height: 6px; }}
QProgressBar#Thin::chunk {{ border-radius: 3px; }}

/* --- Catalogue d'outils --- */
QPushButton#Chip {{ border-radius: 15px; padding: 5px 13px; min-height: 18px; }}
QPushButton#Chip:checked {{ background: {INK}; border-color: {INK}; color: white; }}
#EmptyState {{ color: {MUTED}; font-size: 10.5pt; }}

/* --- Conteneurs --- */
#Panel {{ background: white; border: 1px solid {LINE}; border-radius: 12px; }}
#Toolbar {{ background: white; border: 1px solid {LINE}; border-radius: 10px; }}
#PageArea {{ background: {CANVAS}; border: none; border-radius: 10px; }}
#PageArea > QWidget > QWidget {{ background: {CANVAS}; }}
#DetailsScroll, #DetailsScroll > QWidget > QWidget {{ background: transparent; border: none; }}
#DropHint {{ color: #8A90A0; border: 2px dashed #D5D8E0; border-radius: 12px; padding: 18px; background: white; }}
QSplitter::handle {{ background: transparent; width: 8px; }}
#ToolsScroll, #ToolsScroll > QWidget, #ToolsHost {{ background: transparent; }}

/* --- Onglets --- */
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: #E9EBF0; padding: 7px 16px; border-top-left-radius: 8px; border-top-right-radius: 8px;
    margin-right: 2px; color: #4B5263; }}
QTabBar::tab:selected {{ background: white; color: {INK}; font-weight: 600; }}
QTabBar::tab:hover:!selected {{ background: #F1F2F5; }}

QTabBar::close-button {{ image: url("{ASSETS}/close.png"); subcontrol-position: right; padding: 3px; border-radius: 4px; }}
QTabBar::close-button:hover {{ background: #E3E6EC; }}

/* --- Barres de défilement fines --- */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #C8CCD5; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:horizontal {{ background: #C8CCD5; border-radius: 3px; min-width: 30px; }}
QScrollBar::handle:hover {{ background: #A9AFBC; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

/* --- Menus, infobulles, barre d'état --- */
QMenuBar {{ background: white; border-bottom: 1px solid {LINE}; padding: 2px 6px; }}
QMenuBar::item {{ padding: 5px 10px; border-radius: 6px; background: transparent; }}
QMenuBar::item:selected {{ background: #EEF0F4; }}
QMenu {{ background: white; border: 1px solid {LINE}; border-radius: 8px; padding: 5px; }}
QMenu::item {{ padding: 6px 22px 6px 14px; border-radius: 5px; }}
QMenu::item:selected {{ background: {ACCENT_SOFT}; color: {INK}; }}
QMenu::separator {{ height: 1px; background: {LINE}; margin: 5px 8px; }}
QToolTip {{ background: {INK}; color: white; border: none; padding: 6px 8px; border-radius: 6px; }}
QProgressBar {{ border: 1px solid #D5D8E0; border-radius: 7px; text-align: center; background: white; height: 18px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 6px; }}
QStatusBar {{ background: white; border-top: 1px solid {LINE}; color: {MUTED}; }}
"""
