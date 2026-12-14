"""Feuille de style Qt (thème clair moderne)."""

ACCENT = "#E5322D"
ACCENT_DARK = "#C72823"
ACCENT_SOFT = "#FDECEC"
INK = "#1F2430"
MUTED = "#6B7280"
LINE = "#E3E5EB"
BG = "#F4F5F8"
SIDEBAR = "#161B26"

CATEGORY_COLORS = {
    "Organiser": "#E5322D", "Modifier": "#7B61FF", "Convertir": "#1E88E5",
    "Optimiser": "#2BB673", "Sécuriser": "#F59E0B", "OCR et extraction": "#0EA5A4",
}

STYLESHEET = f"""
QWidget {{ font-size: 10pt; color: {INK}; }}
QMainWindow, QDialog {{ background: {BG}; }}

/* --- Barre latérale --- */
#Sidebar {{ background: {SIDEBAR}; border: none; }}
#Sidebar QLabel {{ color: #AEB4C2; }}
#Logo {{ background: {ACCENT}; color: white; border-radius: 9px; font-weight: 800; font-size: 9pt; }}
#AppTitle {{ color: white; font-size: 13pt; font-weight: 700; }}
#AppSubtitle {{ color: #7F8798; font-size: 8pt; }}
#SidebarAction {{ background: {ACCENT}; color: white; border: none; border-radius: 8px; padding: 9px;
                  margin: 0 14px; font-weight: 600; }}
#SidebarAction:hover {{ background: {ACCENT_DARK}; }}
#Sidebar QListWidget {{ background: transparent; border: none; color: #AEB4C2; outline: 0; font-size: 10.5pt; }}
#Sidebar QListWidget::item {{ padding: 9px 14px; border-radius: 8px; margin: 1px 10px; }}
#Sidebar QListWidget::item:hover:!selected {{ background: #222938; color: white; }}
#Sidebar QListWidget::item:selected {{ background: #2A3142; color: white; border-left: 3px solid {ACCENT}; }}
#SidebarFooter {{ color: #6B7385; font-size: 8pt; padding: 8px 18px; }}

/* --- Titres et textes --- */
#PageTitle {{ font-size: 17pt; font-weight: 700; }}
#SectionTitle {{ font-size: 11pt; font-weight: 700; margin-top: 8px; }}
#Muted {{ color: {MUTED}; }}
#Hint {{ color: {MUTED}; background: white; border-top: 1px solid {LINE}; padding: 6px 12px; font-size: 9pt; }}

/* --- Boutons --- */
QPushButton {{ background: white; border: 1px solid #D5D8E0; border-radius: 8px; padding: 7px 14px; }}
QPushButton:hover {{ border-color: {ACCENT}; background: #FFFBFB; }}
QPushButton:pressed {{ background: {ACCENT_SOFT}; }}
QPushButton:disabled {{ color: #A0A4AE; background: #EEF0F4; border-color: #E3E5EB; }}
QPushButton#Primary {{ background: {ACCENT}; color: white; border: none; font-weight: 600; padding: 8px 18px; }}
QPushButton#Primary:hover {{ background: {ACCENT_DARK}; }}
QPushButton#Primary:disabled {{ background: #F0A3A1; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 5px 8px; }}
QToolButton:hover {{ background: #EEF0F4; border-color: {LINE}; }}
QToolButton:pressed {{ background: {ACCENT_SOFT}; }}
QToolButton:disabled {{ color: #B4B8C2; }}
QToolButton#ToolToggle:checked {{ background: {ACCENT_SOFT}; color: {ACCENT}; border-color: #F6C3C1; font-weight: 600; }}
QToolButton#ToolCard {{ background: white; border: 1px solid {LINE}; border-radius: 12px; padding: 10px;
                        text-align: left; }}
QToolButton#ToolCard:hover {{ border: 1px solid {ACCENT}; background: #FFF8F8; }}

/* --- Champs --- */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
    background: white; border: 1px solid #D5D8E0; border-radius: 7px; padding: 5px 7px; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{
    border-color: {ACCENT}; }}
QComboBox QAbstractItemView {{ background: white; border: 1px solid {LINE}; selection-background-color: {ACCENT_SOFT};
    selection-color: {INK}; outline: 0; }}

/* --- Listes et tableaux --- */
QTableView, QListWidget, QTreeWidget {{ background: white; border: 1px solid {LINE}; border-radius: 10px;
    selection-background-color: {ACCENT_SOFT}; selection-color: {INK}; alternate-background-color: #FAFBFD; }}
QTableView::item {{ padding: 4px; }}
QHeaderView::section {{ background: #F7F8FA; border: none; border-bottom: 1px solid {LINE}; padding: 7px;
    font-weight: 600; color: #4B5263; }}
QListWidget#Thumbs {{ background: {BG}; border: none; }}
QListWidget#Thumbs::item {{ border-radius: 8px; padding: 4px; color: {MUTED}; }}
QListWidget#Thumbs::item:selected {{ background: {ACCENT_SOFT}; color: {ACCENT}; border: 2px solid {ACCENT}; }}

/* --- Conteneurs --- */
#Panel {{ background: white; border: 1px solid {LINE}; border-radius: 12px; }}
#Toolbar {{ background: white; border: 1px solid {LINE}; border-radius: 10px; }}
#Separator {{ color: {LINE}; margin: 4px 6px; }}
#PageArea {{ background: #E7E9EE; border: none; border-radius: 10px; }}
#PageArea > QWidget > QWidget {{ background: #E7E9EE; }}
#DropHint {{ color: #8A90A0; border: 2px dashed #D5D8E0; border-radius: 12px; padding: 18px; background: white; }}
QSplitter::handle {{ background: transparent; width: 8px; }}
#ToolsScroll, #ToolsScroll > QWidget, #ToolsHost {{ background: transparent; }}

/* --- Onglets --- */
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: #E9EBF0; padding: 7px 16px; border-top-left-radius: 8px; border-top-right-radius: 8px;
    margin-right: 2px; color: #4B5263; }}
QTabBar::tab:selected {{ background: white; color: {INK}; font-weight: 600; }}
QTabBar::tab:hover:!selected {{ background: #F1F2F5; }}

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
