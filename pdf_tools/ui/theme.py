"""Feuille de style Qt (thème clair moderne)."""

ACCENT = "#E5322D"
CATEGORY_COLORS = {
    "Organiser": "#E5322D", "Modifier": "#7B61FF", "Convertir": "#1E88E5",
    "Optimiser": "#2BB673", "Sécuriser": "#F59E0B", "OCR et extraction": "#0EA5A4",
}
CATEGORY_ICONS = {
    "Organiser": "▤", "Modifier": "✎", "Convertir": "⇄", "Optimiser": "⚡",
    "Sécuriser": "🔒", "OCR et extraction": "⌕",
}

STYLESHEET = f"""
QWidget {{ font-size: 10pt; color: #1F2430; }}
QMainWindow, QDialog {{ background: #F5F6FA; }}
#Sidebar {{ background: #1F2430; border: none; }}
#Sidebar QListWidget {{ background: transparent; border: none; color: #C9CCD6; outline: 0; }}
#Sidebar QListWidget::item {{ padding: 10px 16px; border-radius: 8px; margin: 2px 8px; }}
#Sidebar QListWidget::item:selected {{ background: {ACCENT}; color: white; }}
#Sidebar QListWidget::item:hover:!selected {{ background: #2C3240; }}
#AppTitle {{ color: white; font-size: 14pt; font-weight: 700; padding: 18px 16px 12px 16px; }}
#AppSubtitle {{ color: #8A90A0; font-size: 8pt; padding: 0 16px 12px 16px; }}
#PageTitle {{ font-size: 16pt; font-weight: 700; }}
#SectionTitle {{ font-size: 11pt; font-weight: 700; margin-top: 8px; }}
#Muted {{ color: #6B7280; }}
QPushButton {{ background: white; border: 1px solid #D5D8E0; border-radius: 6px; padding: 6px 12px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:disabled {{ color: #A0A4AE; background: #EEF0F4; }}
QPushButton#Primary {{ background: {ACCENT}; color: white; border: none; font-weight: 600; padding: 8px 18px; }}
QPushButton#Primary:hover {{ background: #C72823; }}
QPushButton#Primary:disabled {{ background: #F0A3A1; }}
QToolButton#ToolCard {{ background: white; border: 1px solid #E3E5EB; border-radius: 10px; padding: 10px;
                        text-align: left; }}
QToolButton#ToolCard:hover {{ border: 1px solid {ACCENT}; background: #FFF8F8; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
    background: white; border: 1px solid #D5D8E0; border-radius: 6px; padding: 5px; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {ACCENT}; }}
QTableView, QListWidget, QTreeWidget {{ background: white; border: 1px solid #E3E5EB; border-radius: 8px;
    selection-background-color: #FDE7E6; selection-color: #1F2430; alternate-background-color: #FAFBFD; }}
QHeaderView::section {{ background: #F0F1F5; border: none; border-bottom: 1px solid #E3E5EB; padding: 6px;
    font-weight: 600; }}
QProgressBar {{ border: 1px solid #D5D8E0; border-radius: 6px; text-align: center; background: white; height: 18px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 5px; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: #E9EBF0; padding: 6px 14px; border-top-left-radius: 6px; border-top-right-radius: 6px;
    margin-right: 2px; }}
QTabBar::tab:selected {{ background: white; }}
#Panel {{ background: white; border: 1px solid #E3E5EB; border-radius: 10px; }}
#DropHint {{ color: #8A90A0; border: 2px dashed #D5D8E0; border-radius: 10px; padding: 18px; background: white; }}
QStatusBar {{ background: white; border-top: 1px solid #E3E5EB; }}
"""
