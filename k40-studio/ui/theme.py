"""LightBurn-inspired dark Qt stylesheet for K40 Studio."""

DARK_STYLESHEET = """
* {
    font-family: "Segoe UI", "Inter", "SF Pro Text", sans-serif;
    font-size: 12px;
    color: #E5E7EB;
}

QMainWindow, QDialog, QWidget {
    background-color: #1F2125;
}

QMenuBar {
    background-color: #181A1E;
    border-bottom: 1px solid #2E323A;
    padding: 2px 4px;
}
QMenuBar::item {
    background: transparent;
    padding: 5px 10px;
    border-radius: 4px;
}
QMenuBar::item:selected {
    background-color: #2D323C;
    color: #FFFFFF;
}
QMenu {
    background-color: #252830;
    border: 1px solid #3A3F4B;
    padding: 4px;
}
QMenu::item {
    padding: 6px 24px 6px 12px;
    border-radius: 4px;
}
QMenu::item:selected {
    background-color: #0284C7;
    color: #FFFFFF;
}
QMenu::separator {
    height: 1px;
    background: #3A3F4B;
    margin: 4px 8px;
}

QToolBar {
    background-color: #1A1C20;
    border: 1px solid #2D3139;
    spacing: 4px;
    padding: 4px;
}
QToolBar::separator {
    background: #343944;
    width: 1px;
    height: 1px;
    margin: 4px;
}
QToolButton {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 5px 7px;
    color: #D1D5DB;
}
QToolButton:hover {
    background-color: #2E333E;
    border-color: #3E4554;
}
QToolButton:checked, QToolButton:pressed {
    background-color: #0C4A6E;
    border-color: #0EA5E9;
    color: #FFFFFF;
}

QDockWidget {
    titlebar-close-icon: none;
    color: #E5E7EB;
    font-weight: 600;
}
QDockWidget::title {
    background-color: #252830;
    border-bottom: 1px solid #333842;
    padding: 6px 10px;
    text-align: left;
    font-weight: 600;
    color: #F3F4F6;
}

QGroupBox {
    background-color: #252830;
    border: 1px solid #343944;
    border-radius: 6px;
    margin-top: 10px;
    padding: 10px 8px 8px 8px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
    color: #9CA3AF;
    font-size: 11px;
    text-transform: uppercase;
}

QPushButton {
    background-color: #2E333D;
    border: 1px solid #404756;
    border-radius: 5px;
    padding: 6px 12px;
    color: #F3F4F6;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #3A404D;
    border-color: #525B6E;
}
QPushButton:pressed {
    background-color: #242933;
}
QPushButton:disabled {
    background-color: #22252B;
    color: #6B7280;
    border-color: #2E323B;
}

QPushButton#btnStart {
    background-color: #16A34A;
    border: 1px solid #22C55E;
    color: #FFFFFF;
    font-weight: 700;
    font-size: 13px;
    padding: 8px 14px;
}
QPushButton#btnStart:hover {
    background-color: #15803D;
}
QPushButton#btnStop {
    background-color: #DC2626;
    border: 1px solid #EF4444;
    color: #FFFFFF;
    font-weight: 700;
    font-size: 13px;
    padding: 8px 14px;
}
QPushButton#btnStop:hover {
    background-color: #B91C1C;
}
QPushButton#btnFrame {
    background-color: #0369A1;
    border: 1px solid #0EA5E9;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton#btnFrame:hover {
    background-color: #0284C7;
}
QPushButton#btnPulse {
    background-color: #B45309;
    border: 1px solid #F59E0B;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton#btnPulse:hover {
    background-color: #D97706;
}

QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox, QTextEdit, QPlainTextEdit {
    background-color: #181A1F;
    border: 1px solid #383E4A;
    border-radius: 4px;
    padding: 4px 6px;
    color: #F3F4F6;
    selection-background-color: #0284C7;
}
QLineEdit:focus, QDoubleSpinBox:focus, QSpinBox:focus, QComboBox:focus {
    border-color: #0EA5E9;
}
QComboBox::drop-down {
    border: none;
    width: 18px;
}

QTableWidget {
    background-color: #1A1C21;
    alternate-background-color: #202329;
    gridline-color: #2F343E;
    border: 1px solid #333842;
    border-radius: 4px;
    selection-background-color: #0C4A6E;
    selection-color: #FFFFFF;
}
QHeaderView::section {
    background-color: #272B34;
    color: #D1D5DB;
    padding: 5px 6px;
    border: none;
    border-right: 1px solid #343944;
    border-bottom: 1px solid #343944;
    font-weight: 600;
    font-size: 11px;
}

QTabWidget::pane {
    border: 1px solid #333842;
    background-color: #1F2125;
}
QTabBar::tab {
    background-color: #1A1C20;
    color: #9CA3AF;
    padding: 6px 12px;
    border: 1px solid #2E323B;
    border-bottom: none;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
    margin-right: 2px;
}
QTabBar::tab:selected {
    background-color: #252830;
    color: #F9FAFB;
    border-bottom: 2px solid #0EA5E9;
}

QProgressBar {
    background-color: #181A1F;
    border: 1px solid #343944;
    border-radius: 4px;
    text-align: center;
    height: 18px;
    color: #FFFFFF;
}
QProgressBar::chunk {
    background-color: #0EA5E9;
    border-radius: 3px;
}

QStatusBar {
    background-color: #17191D;
    border-top: 1px solid #2E323A;
    color: #9CA3AF;
}

QSlider::groove:horizontal {
    height: 6px;
    background: #343944;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #0EA5E9;
    width: 14px;
    margin: -4px 0;
    border-radius: 7px;
}

QScrollBar:vertical, QScrollBar:horizontal {
    background: #1A1C20;
    width: 10px;
    height: 10px;
}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #3E4451;
    border-radius: 5px;
    min-height: 24px;
    min-width: 24px;
}
QScrollBar::handle:hover {
    background: #525B6C;
}
QScrollBar::add-line, QScrollBar::sub-line {
    width: 0;
    height: 0;
}
"""
