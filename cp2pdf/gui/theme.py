"""Qt light and dark stylesheets."""

from __future__ import annotations


def get_stylesheet(dark: bool = False) -> str:
    if dark:
        ground = "#121417"
        surface = "#1A1D22"
        muted = "#22262D"
        ink = "#F3F2EE"
        ink_muted = "#A3A199"
        border = "#2D323B"
        accent = "#E0533C"
        accent_hover = "#EA6B56"
        focus = "#60A5FA"
    else:
        ground = "#F8F7F4"
        surface = "#FFFFFF"
        muted = "#F1EFE9"
        ink = "#141413"
        ink_muted = "#4F4E4A"
        border = "#D8D5CE"
        accent = "#C43B25"
        accent_hover = "#A8301D"
        focus = "#1D4ED8"

    return f"""
QMainWindow, QWidget {{
    background-color: {ground};
    color: {ink};
    font-family: "DejaVu Sans", "Segoe UI", sans-serif;
    font-size: 13px;
}}
QFrame#PanelCard, QGroupBox {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 4px;
}}
QToolBar {{
    background-color: {surface};
    border-bottom: 1px solid {border};
    spacing: 6px;
    padding: 6px 10px;
}}
QPushButton {{
    background-color: {surface};
    color: {ink};
    border: 1px solid {border};
    border-radius: 4px;
    padding: 5px 10px;
    font-weight: 500;
}}
QPushButton:hover {{
    background-color: {muted};
    border-color: {focus};
}}
QPushButton:pressed {{
    background-color: {border};
}}
QPushButton#PrimaryBuildBtn {{
    background-color: {accent};
    color: #FFFFFF;
    border: 1px solid {accent};
    font-weight: 700;
    padding: 6px 14px;
}}
QPushButton#PrimaryBuildBtn:hover {{
    background-color: {accent_hover};
}}
QPushButton#PrimaryBuildBtn:disabled {{
    background-color: {border};
    color: {ink_muted};
    border-color: {border};
}}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {{
    background-color: {surface};
    color: {ink};
    border: 1px solid {border};
    border-radius: 3px;
    padding: 4px 6px;
    selection-background-color: {focus};
    selection-color: #FFFFFF;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{
    border: 1px solid {focus};
}}
QPlainTextEdit#CodeEditor {{
    font-family: "DejaVu Sans Mono", "Consolas", monospace;
    font-size: 12px;
    background-color: {surface};
}}
QTreeWidget {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 4px;
    alternate-background-color: {muted};
}}
QTreeWidget::item {{
    padding: 3px 4px;
}}
QTreeWidget::item:selected {{
    background-color: {focus};
    color: #FFFFFF;
}}
QTabWidget::pane {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 4px;
}}
QTabBar::tab {{
    background-color: {muted};
    color: {ink_muted};
    border: 1px solid {border};
    border-bottom: none;
    padding: 5px 8px;
    margin-right: 2px;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
}}
QTabBar::tab:selected {{
    background-color: {surface};
    color: {ink};
    font-weight: 600;
}}
QScrollArea {{
    border: none;
    background-color: {surface};
}}
QLabel#MutedLabel {{
    color: {ink_muted};
    font-size: 11px;
}}
QLabel#BudgetOk {{
    background-color: #DCFCE7;
    color: #166534;
    border: 1px solid #86EFAC;
    border-radius: 3px;
    padding: 3px 8px;
    font-weight: 600;
}}
QLabel#BudgetWarn {{
    background-color: #FEE2E2;
    color: #991B1B;
    border: 1px solid #FCA5A5;
    border-radius: 3px;
    padding: 3px 8px;
    font-weight: 700;
}}
QSplitter::handle {{
    background-color: {border};
}}
"""
