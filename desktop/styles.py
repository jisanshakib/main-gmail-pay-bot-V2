"""
Professional dark theme stylesheet for the Gmail Bot Admin Panel.
"""

DARK_THEME = """
/* ========== Global ========== */
QWidget {
    background-color: #1e1e2e;
    color: #cdd6f4;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}

QMainWindow {
    background-color: #1e1e2e;
}

/* ========== Menu / Status Bar ========== */
QMenuBar {
    background-color: #181825;
    border-bottom: 1px solid #313244;
}
QMenuBar::item:selected {
    background-color: #313244;
}
QStatusBar {
    background-color: #181825;
    border-top: 1px solid #313244;
    color: #a6adc8;
    font-size: 12px;
}

/* ========== Buttons ========== */
QPushButton {
    background-color: #313244;
    color: #cdd6f4;
    border: 1px solid #45475a;
    border-radius: 6px;
    padding: 7px 18px;
    font-weight: 500;
    min-height: 20px;
}
QPushButton:hover {
    background-color: #45475a;
    border-color: #585b70;
}
QPushButton:pressed {
    background-color: #585b70;
}
QPushButton:disabled {
    background-color: #1e1e2e;
    color: #585b70;
    border-color: #313244;
}

/* Primary (blue accent) */
QPushButton[cssClass="primary"] {
    background-color: #4fc3f7;
    color: #1e1e2e;
    border: none;
    font-weight: 600;
}
QPushButton[cssClass="primary"]:hover {
    background-color: #81d4fa;
}
QPushButton[cssClass="primary"]:pressed {
    background-color: #29b6f6;
}
QPushButton[cssClass="primary"]:disabled {
    background-color: #313244;
    color: #585b70;
}

/* Success (green) */
QPushButton[cssClass="success"] {
    background-color: #a6e3a1;
    color: #1e1e2e;
    border: none;
    font-weight: 600;
}
QPushButton[cssClass="success"]:hover {
    background-color: #b8f0b3;
}
QPushButton[cssClass="success"]:pressed {
    background-color: #94d88e;
}

/* Danger (red) */
QPushButton[cssClass="danger"] {
    background-color: #f38ba8;
    color: #1e1e2e;
    border: none;
    font-weight: 600;
}
QPushButton[cssClass="danger"]:hover {
    background-color: #f5a0b8;
}
QPushButton[cssClass="danger"]:pressed {
    background-color: #e67393;
}

/* Warning (yellow/orange) */
QPushButton[cssClass="warning"] {
    background-color: #fab387;
    color: #1e1e2e;
    border: none;
    font-weight: 600;
}

/* ========== Input Fields ========== */
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {
    background-color: #313244;
    color: #cdd6f4;
    border: 1px solid #45475a;
    border-radius: 6px;
    padding: 7px 10px;
    selection-background-color: #4fc3f7;
    selection-color: #1e1e2e;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #4fc3f7;
}
QLineEdit:disabled {
    background-color: #1e1e2e;
    color: #585b70;
}

/* ========== ComboBox ========== */
QComboBox {
    background-color: #313244;
    color: #cdd6f4;
    border: 1px solid #45475a;
    border-radius: 6px;
    padding: 7px 10px;
    min-width: 100px;
}
QComboBox:hover {
    border-color: #585b70;
}
QComboBox:focus {
    border-color: #4fc3f7;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox::down-arrow {
    image: none;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid #cdd6f4;
    margin-right: 8px;
}
QComboBox QAbstractItemView {
    background-color: #313244;
    border: 1px solid #45475a;
    color: #cdd6f4;
    selection-background-color: #4fc3f7;
    selection-color: #1e1e2e;
}

/* ========== Tables ========== */
QTableWidget, QTableView {
    background-color: #1e1e2e;
    alternate-background-color: #181825;
    border: 1px solid #313244;
    border-radius: 6px;
    gridline-color: #313244;
    selection-background-color: rgba(79, 195, 247, 0.25);
    selection-color: #cdd6f4;
}
QHeaderView::section {
    background-color: #181825;
    color: #a6adc8;
    border: none;
    border-right: 1px solid #313244;
    border-bottom: 2px solid #4fc3f7;
    padding: 8px 12px;
    font-weight: 600;
    font-size: 12px;
    text-transform: uppercase;
}
QHeaderView::section:hover {
    background-color: #313244;
}
QTableWidget::item {
    padding: 6px 10px;
    border-bottom: 1px solid #313244;
}
QTableWidget::item:selected {
    background-color: rgba(79, 195, 247, 0.20);
}

/* ========== Tab Widget ========== */
QTabWidget::pane {
    border: 1px solid #313244;
    border-radius: 6px;
    background-color: #1e1e2e;
    top: -1px;
}
QTabBar::tab {
    background-color: #181825;
    color: #a6adc8;
    padding: 8px 20px;
    border: 1px solid #313244;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 2px;
}
QTabBar::tab:selected {
    background-color: #1e1e2e;
    color: #4fc3f7;
    border-bottom: 2px solid #4fc3f7;
}
QTabBar::tab:hover:!selected {
    background-color: #313244;
    color: #cdd6f4;
}

/* ========== ScrollBars ========== */
QScrollBar:vertical {
    background-color: #1e1e2e;
    width: 10px;
    border: none;
}
QScrollBar::handle:vertical {
    background-color: #45475a;
    min-height: 30px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover {
    background-color: #585b70;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QScrollBar:horizontal {
    background-color: #1e1e2e;
    height: 10px;
    border: none;
}
QScrollBar::handle:horizontal {
    background-color: #45475a;
    min-width: 30px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal:hover {
    background-color: #585b70;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}

/* ========== Group Box ========== */
QGroupBox {
    border: 1px solid #313244;
    border-radius: 6px;
    margin-top: 12px;
    padding-top: 16px;
    font-weight: 600;
}
QGroupBox::title {
    color: #4fc3f7;
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}

/* ========== Labels ========== */
QLabel {
    color: #cdd6f4;
    background: transparent;
}
QLabel[cssClass="heading"] {
    font-size: 18px;
    font-weight: 700;
    color: #cdd6f4;
}
QLabel[cssClass="subheading"] {
    font-size: 14px;
    color: #a6adc8;
}
QLabel[cssClass="card-value"] {
    font-size: 28px;
    font-weight: 700;
    color: #cdd6f4;
}
QLabel[cssClass="card-label"] {
    font-size: 11px;
    font-weight: 600;
    color: #a6adc8;
    text-transform: uppercase;
    letter-spacing: 1px;
}

/* ========== Dialog ========== */
QDialog {
    background-color: #1e1e2e;
}

/* ========== ProgressBar ========== */
QProgressBar {
    background-color: #313244;
    border: none;
    border-radius: 4px;
    height: 6px;
    text-align: center;
}
QProgressBar::chunk {
    background-color: #4fc3f7;
    border-radius: 4px;
}

/* ========== ToolTip ========== */
QToolTip {
    background-color: #313244;
    color: #cdd6f4;
    border: 1px solid #45475a;
    border-radius: 4px;
    padding: 4px 8px;
}

/* ========== CheckBox ========== */
QCheckBox {
    spacing: 8px;
}
QCheckBox::indicator {
    width: 18px;
    height: 18px;
    border: 2px solid #45475a;
    border-radius: 4px;
    background-color: #313244;
}
QCheckBox::indicator:checked {
    background-color: #4fc3f7;
    border-color: #4fc3f7;
}
QCheckBox::indicator:hover {
    border-color: #4fc3f7;
}

/* ========== MessageBox ========== */
QMessageBox {
    background-color: #1e1e2e;
}
QMessageBox QLabel {
    color: #cdd6f4;
}

/* ========== Sidebar Styling (applied via object names) ========== */
QWidget#sidebar {
    background-color: #181825;
    border-right: 1px solid #313244;
}
QPushButton#sidebar-btn {
    background-color: transparent;
    border: none;
    border-radius: 0;
    padding: 12px 16px;
    text-align: left;
    color: #a6adc8;
    font-size: 13px;
    font-weight: 500;
}
QPushButton#sidebar-btn:hover {
    background-color: #313244;
    color: #cdd6f4;
}
QPushButton#sidebar-btn[active="true"] {
    background-color: rgba(79, 195, 247, 0.12);
    color: #4fc3f7;
    border-left: 3px solid #4fc3f7;
    font-weight: 600;
}

/* ========== Top bar ========== */
QWidget#topbar {
    background-color: #181825;
    border-bottom: 1px solid #313244;
}
"""


# Card widget colors
CARD_COLORS = {
    "blue": "#4fc3f7",
    "green": "#a6e3a1",
    "red": "#f38ba8",
    "yellow": "#f9e2af",
    "purple": "#cba6f7",
    "peach": "#fab387",
}
