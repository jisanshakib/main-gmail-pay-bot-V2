"""
Modern Dark & Light theme stylesheets for the Gmail Bot Admin Panel.
Designed with consistent spacing, crisp contrast, DPI-friendly sizing,
and dedicated compact classes for table action buttons so nothing ever clips.
"""

DARK_THEME = """
/* ========== Global ========== */
QWidget {
    background-color: #161822;
    color: #e2e8f0;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}

QMainWindow, QDialog {
    background-color: #161822;
}

QScrollArea, QScrollArea > QWidget > QWidget {
    background-color: transparent;
}

/* ========== Topbar / Sidebar / StatusBar ========== */
QWidget#topbar {
    background-color: #11131c;
    border-bottom: 1px solid #262a3d;
}

QWidget#sidebar {
    background-color: #11131c;
    border-right: 1px solid #262a3d;
}

QStatusBar {
    background-color: #11131c;
    border-top: 1px solid #262a3d;
    color: #94a3b8;
    font-size: 12px;
    padding: 2px 8px;
}

/* ========== Sidebar Navigation ========== */
QPushButton#sidebar-btn {
    background-color: transparent;
    border: none;
    border-left: 3px solid transparent;
    border-radius: 0px;
    padding: 11px 16px;
    text-align: left;
    color: #94a3b8;
    font-size: 13px;
    font-weight: 500;
    min-height: 22px;
}
QPushButton#sidebar-btn:hover {
    background-color: #1e2233;
    color: #f8fafc;
}
QPushButton#sidebar-btn[active="true"] {
    background-color: rgba(56, 189, 248, 0.14);
    color: #38bdf8;
    border-left: 3px solid #38bdf8;
    font-weight: 600;
}

/* ========== Cards & Surface Containers ========== */
QFrame[cssClass="surface-card"] {
    background-color: #1d2030;
    border: 1px solid #2c3148;
    border-radius: 10px;
}

QFrame[cssClass="info-banner"] {
    background-color: rgba(56, 189, 248, 0.10);
    border: 1px solid rgba(56, 189, 248, 0.28);
    border-radius: 8px;
}

QFrame[cssClass="warn-banner"] {
    background-color: rgba(251, 146, 60, 0.12);
    border: 1px solid rgba(251, 146, 60, 0.32);
    border-radius: 8px;
}

/* ========== Standard Buttons ========== */
QPushButton {
    background-color: #252a3e;
    color: #e2e8f0;
    border: 1px solid #38405c;
    border-radius: 7px;
    padding: 6px 14px;
    font-weight: 500;
    min-height: 22px;
}
QPushButton:hover {
    background-color: #313852;
    border-color: #4f597d;
}
QPushButton:pressed {
    background-color: #3b4463;
}
QPushButton:disabled {
    background-color: #1b1e2c;
    color: #64748b;
    border-color: #262a3d;
}

QPushButton[cssClass="primary"] {
    background-color: #38bdf8;
    color: #0b1120;
    border: 1px solid #38bdf8;
    font-weight: 600;
}
QPushButton[cssClass="primary"]:hover {
    background-color: #7dd3fc;
    border-color: #7dd3fc;
}
QPushButton[cssClass="primary"]:pressed {
    background-color: #0ea5e9;
}
QPushButton[cssClass="primary"]:disabled {
    background-color: #252a3e;
    color: #64748b;
    border-color: #2c3148;
}

QPushButton[cssClass="success"] {
    background-color: #4ade80;
    color: #052e16;
    border: 1px solid #4ade80;
    font-weight: 600;
}
QPushButton[cssClass="success"]:hover {
    background-color: #86efac;
}

QPushButton[cssClass="danger"] {
    background-color: #fb7185;
    color: #1f0710;
    border: 1px solid #fb7185;
    font-weight: 600;
}
QPushButton[cssClass="danger"]:hover {
    background-color: #fda4af;
}

QPushButton[cssClass="warning"] {
    background-color: #fbbf24;
    color: #1c1303;
    border: 1px solid #fbbf24;
    font-weight: 600;
}
QPushButton[cssClass="warning"]:hover {
    background-color: #fcd34d;
}

/* ========== Compact Table Action Buttons (Zero Clipping) ========== */
QPushButton[cssClass="table-icon"] {
    background-color: #262c42;
    color: #e2e8f0;
    border: 1px solid #3a4260;
    border-radius: 6px;
    padding: 0px;
    min-height: 0px;
    font-size: 13px;
    font-weight: 600;
}
QPushButton[cssClass="table-icon"]:hover {
    background-color: #363f5e;
    border-color: #60a5fa;
}

QPushButton[cssClass="table-icon-success"] {
    background-color: #22c55e;
    color: #052e16;
    border: 1px solid #22c55e;
    border-radius: 6px;
    padding: 0px;
    min-height: 0px;
    font-size: 13px;
    font-weight: 700;
}
QPushButton[cssClass="table-icon-success"]:hover {
    background-color: #4ade80;
}

QPushButton[cssClass="table-icon-danger"] {
    background-color: #f43f5e;
    color: #ffffff;
    border: 1px solid #f43f5e;
    border-radius: 6px;
    padding: 0px;
    min-height: 0px;
    font-size: 13px;
    font-weight: 700;
}
QPushButton[cssClass="table-icon-danger"]:hover {
    background-color: #fb7185;
}

QPushButton[cssClass="table-btn"] {
    background-color: #262c42;
    color: #e2e8f0;
    border: 1px solid #3a4260;
    border-radius: 6px;
    padding: 2px 10px;
    min-height: 0px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton[cssClass="table-btn"]:hover {
    background-color: #363f5e;
    border-color: #60a5fa;
}

QPushButton[cssClass="table-btn-success"] {
    background-color: #22c55e;
    color: #052e16;
    border: 1px solid #22c55e;
    border-radius: 6px;
    padding: 2px 10px;
    min-height: 0px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton[cssClass="table-btn-success"]:hover {
    background-color: #4ade80;
}

QPushButton[cssClass="table-btn-danger"] {
    background-color: #f43f5e;
    color: #ffffff;
    border: 1px solid #f43f5e;
    border-radius: 6px;
    padding: 2px 10px;
    min-height: 0px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton[cssClass="table-btn-danger"]:hover {
    background-color: #fb7185;
}

QPushButton[cssClass="table-btn-warning"] {
    background-color: #f59e0b;
    color: #1c1303;
    border: 1px solid #f59e0b;
    border-radius: 6px;
    padding: 2px 10px;
    min-height: 0px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton[cssClass="table-btn-warning"]:hover {
    background-color: #fbbf24;
}

/* ========== Inputs ========== */
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {
    background-color: #1e2233;
    color: #f1f5f9;
    border: 1px solid #353c56;
    border-radius: 7px;
    padding: 6px 10px;
    min-height: 20px;
    selection-background-color: #38bdf8;
    selection-color: #0b1120;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #38bdf8;
}
QLineEdit:disabled, QDoubleSpinBox:disabled {
    background-color: #161822;
    color: #64748b;
}

/* ========== ComboBox ========== */
QComboBox {
    background-color: #1e2233;
    color: #f1f5f9;
    border: 1px solid #353c56;
    border-radius: 7px;
    padding: 6px 12px;
    min-width: 110px;
    min-height: 20px;
}
QComboBox:hover {
    border-color: #4f597d;
}
QComboBox:focus {
    border-color: #38bdf8;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox::down-arrow {
    image: none;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid #cbd5e1;
    margin-right: 8px;
}
QComboBox QAbstractItemView {
    background-color: #1e2233;
    border: 1px solid #353c56;
    color: #f1f5f9;
    selection-background-color: #38bdf8;
    selection-color: #0b1120;
}

/* ========== Tables ========== */
QTableWidget, QTableView {
    background-color: #1a1d2b;
    alternate-background-color: #151824;
    border: 1px solid #2b3047;
    border-radius: 8px;
    gridline-color: #262b40;
    selection-background-color: rgba(56, 189, 248, 0.22);
    selection-color: #f8fafc;
}
QHeaderView::section {
    background-color: #12141f;
    color: #94a3b8;
    border: none;
    border-right: 1px solid #262b40;
    border-bottom: 2px solid #38bdf8;
    padding: 9px 10px;
    font-weight: 700;
    font-size: 11px;
    text-transform: uppercase;
}
QHeaderView::section:hover {
    background-color: #1e2233;
    color: #e2e8f0;
}
QTableWidget::item {
    padding: 4px 10px;
    border-bottom: 1px solid #23283b;
}
QTableWidget::item:selected {
    background-color: rgba(56, 189, 248, 0.20);
}

/* ========== Tabs ========== */
QTabWidget::pane {
    border: 1px solid #2b3047;
    border-radius: 8px;
    background-color: #1a1d2b;
    top: -1px;
}
QTabBar::tab {
    background-color: #12141f;
    color: #94a3b8;
    padding: 9px 20px;
    border: 1px solid #2b3047;
    border-bottom: none;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    margin-right: 3px;
    font-weight: 500;
}
QTabBar::tab:selected {
    background-color: #1a1d2b;
    color: #38bdf8;
    border-bottom: 2px solid #38bdf8;
    font-weight: 600;
}
QTabBar::tab:hover:!selected {
    background-color: #1e2233;
    color: #e2e8f0;
}

/* ========== ScrollBars ========== */
QScrollBar:vertical {
    background-color: #141722;
    width: 10px;
    border: none;
}
QScrollBar::handle:vertical {
    background-color: #38405c;
    min-height: 32px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover {
    background-color: #4f597d;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QScrollBar:horizontal {
    background-color: #141722;
    height: 10px;
    border: none;
}
QScrollBar::handle:horizontal {
    background-color: #38405c;
    min-width: 32px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal:hover {
    background-color: #4f597d;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}

/* ========== Labels & Typography ========== */
QLabel {
    color: #e2e8f0;
    background: transparent;
}
QLabel[cssClass="heading"] {
    font-size: 20px;
    font-weight: 700;
    color: #f8fafc;
}
QLabel[cssClass="subheading"] {
    font-size: 13px;
    color: #94a3b8;
}
QLabel[cssClass="muted"] {
    font-size: 12px;
    color: #94a3b8;
}
QLabel[cssClass="hint"] {
    font-size: 11px;
    color: #7c89a3;
}
QLabel[cssClass="section-title"] {
    font-size: 14px;
    font-weight: 700;
    color: #38bdf8;
}
QLabel[cssClass="card-value"] {
    font-size: 28px;
    font-weight: 700;
    color: #f8fafc;
}
QLabel[cssClass="card-label"] {
    font-size: 10px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.8px;
}
QLabel[cssClass="app-title"] {
    font-size: 15px;
    font-weight: 700;
    color: #38bdf8;
}
QLabel[cssClass="role-badge-owner"] {
    color: #fde047;
    font-weight: 700;
    font-size: 11px;
    padding: 4px 10px;
    border-radius: 10px;
    background-color: rgba(253, 224, 71, 0.12);
}
QLabel[cssClass="role-badge-admin"] {
    color: #38bdf8;
    font-weight: 700;
    font-size: 11px;
    padding: 4px 10px;
    border-radius: 10px;
    background-color: rgba(56, 189, 248, 0.14);
}

/* ========== CheckBox & ToolTip & MessageBox ========== */
QCheckBox {
    spacing: 8px;
    color: #e2e8f0;
    background: transparent;
}
QCheckBox::indicator {
    width: 17px;
    height: 17px;
    border: 2px solid #475569;
    border-radius: 4px;
    background-color: #1e2233;
}
QCheckBox::indicator:checked {
    background-color: #38bdf8;
    border-color: #38bdf8;
}
QCheckBox::indicator:hover {
    border-color: #38bdf8;
}
QToolTip {
    background-color: #1e2233;
    color: #f8fafc;
    border: 1px solid #38bdf8;
    border-radius: 6px;
    padding: 5px 10px;
}
QMessageBox {
    background-color: #161822;
}
QMessageBox QLabel {
    color: #e2e8f0;
}
"""

LIGHT_THEME = """
/* ========== Global ========== */
QWidget {
    background-color: #f4f6fb;
    color: #0f172a;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}

QMainWindow, QDialog {
    background-color: #f4f6fb;
}

QScrollArea, QScrollArea > QWidget > QWidget {
    background-color: transparent;
}

/* ========== Topbar / Sidebar / StatusBar ========== */
QWidget#topbar {
    background-color: #ffffff;
    border-bottom: 1px solid #e2e8f0;
}

QWidget#sidebar {
    background-color: #ffffff;
    border-right: 1px solid #e2e8f0;
}

QStatusBar {
    background-color: #ffffff;
    border-top: 1px solid #e2e8f0;
    color: #475569;
    font-size: 12px;
    padding: 2px 8px;
}

/* ========== Sidebar Navigation ========== */
QPushButton#sidebar-btn {
    background-color: transparent;
    border: none;
    border-left: 3px solid transparent;
    border-radius: 0px;
    padding: 11px 16px;
    text-align: left;
    color: #475569;
    font-size: 13px;
    font-weight: 500;
    min-height: 22px;
}
QPushButton#sidebar-btn:hover {
    background-color: #f1f5f9;
    color: #0f172a;
}
QPushButton#sidebar-btn[active="true"] {
    background-color: rgba(2, 132, 199, 0.10);
    color: #0284c7;
    border-left: 3px solid #0284c7;
    font-weight: 600;
}

/* ========== Cards & Surface Containers ========== */
QFrame[cssClass="surface-card"] {
    background-color: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 10px;
}

QFrame[cssClass="info-banner"] {
    background-color: #e0f2fe;
    border: 1px solid #bae6fd;
    border-radius: 8px;
}

QFrame[cssClass="warn-banner"] {
    background-color: #ffedd5;
    border: 1px solid #fed7aa;
    border-radius: 8px;
}

/* ========== Standard Buttons ========== */
QPushButton {
    background-color: #ffffff;
    color: #1e293b;
    border: 1px solid #cbd5e1;
    border-radius: 7px;
    padding: 6px 14px;
    font-weight: 500;
    min-height: 22px;
}
QPushButton:hover {
    background-color: #f1f5f9;
    border-color: #94a3b8;
}
QPushButton:pressed {
    background-color: #e2e8f0;
}
QPushButton:disabled {
    background-color: #f8fafc;
    color: #94a3b8;
    border-color: #e2e8f0;
}

QPushButton[cssClass="primary"] {
    background-color: #0284c7;
    color: #ffffff;
    border: 1px solid #0284c7;
    font-weight: 600;
}
QPushButton[cssClass="primary"]:hover {
    background-color: #0369a1;
}
QPushButton[cssClass="primary"]:disabled {
    background-color: #cbd5e1;
    color: #64748b;
    border-color: #cbd5e1;
}

QPushButton[cssClass="success"] {
    background-color: #16a34a;
    color: #ffffff;
    border: 1px solid #16a34a;
    font-weight: 600;
}
QPushButton[cssClass="success"]:hover {
    background-color: #15803d;
}

QPushButton[cssClass="danger"] {
    background-color: #e11d48;
    color: #ffffff;
    border: 1px solid #e11d48;
    font-weight: 600;
}
QPushButton[cssClass="danger"]:hover {
    background-color: #be123c;
}

QPushButton[cssClass="warning"] {
    background-color: #d97706;
    color: #ffffff;
    border: 1px solid #d97706;
    font-weight: 600;
}
QPushButton[cssClass="warning"]:hover {
    background-color: #b45309;
}

/* ========== Compact Table Action Buttons (Zero Clipping) ========== */
QPushButton[cssClass="table-icon"] {
    background-color: #f1f5f9;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 0px;
    min-height: 0px;
    font-size: 13px;
    font-weight: 600;
}
QPushButton[cssClass="table-icon"]:hover {
    background-color: #e0f2fe;
    border-color: #0284c7;
}

QPushButton[cssClass="table-icon-success"] {
    background-color: #16a34a;
    color: #ffffff;
    border: 1px solid #16a34a;
    border-radius: 6px;
    padding: 0px;
    min-height: 0px;
    font-size: 13px;
    font-weight: 700;
}
QPushButton[cssClass="table-icon-success"]:hover {
    background-color: #15803d;
}

QPushButton[cssClass="table-icon-danger"] {
    background-color: #e11d48;
    color: #ffffff;
    border: 1px solid #e11d48;
    border-radius: 6px;
    padding: 0px;
    min-height: 0px;
    font-size: 13px;
    font-weight: 700;
}
QPushButton[cssClass="table-icon-danger"]:hover {
    background-color: #be123c;
}

QPushButton[cssClass="table-btn"] {
    background-color: #f1f5f9;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 2px 10px;
    min-height: 0px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton[cssClass="table-btn"]:hover {
    background-color: #e0f2fe;
    border-color: #0284c7;
}

QPushButton[cssClass="table-btn-success"] {
    background-color: #16a34a;
    color: #ffffff;
    border: 1px solid #16a34a;
    border-radius: 6px;
    padding: 2px 10px;
    min-height: 0px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton[cssClass="table-btn-success"]:hover {
    background-color: #15803d;
}

QPushButton[cssClass="table-btn-danger"] {
    background-color: #e11d48;
    color: #ffffff;
    border: 1px solid #e11d48;
    border-radius: 6px;
    padding: 2px 10px;
    min-height: 0px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton[cssClass="table-btn-danger"]:hover {
    background-color: #be123c;
}

QPushButton[cssClass="table-btn-warning"] {
    background-color: #d97706;
    color: #ffffff;
    border: 1px solid #d97706;
    border-radius: 6px;
    padding: 2px 10px;
    min-height: 0px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton[cssClass="table-btn-warning"]:hover {
    background-color: #b45309;
}

/* ========== Inputs ========== */
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 7px;
    padding: 6px 10px;
    min-height: 20px;
    selection-background-color: #0284c7;
    selection-color: #ffffff;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #0284c7;
}
QLineEdit:disabled, QDoubleSpinBox:disabled {
    background-color: #f1f5f9;
    color: #94a3b8;
}

/* ========== ComboBox ========== */
QComboBox {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 7px;
    padding: 6px 12px;
    min-width: 110px;
    min-height: 20px;
}
QComboBox:hover {
    border-color: #94a3b8;
}
QComboBox:focus {
    border-color: #0284c7;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox::down-arrow {
    image: none;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid #475569;
    margin-right: 8px;
}
QComboBox QAbstractItemView {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    color: #0f172a;
    selection-background-color: #0284c7;
    selection-color: #ffffff;
}

/* ========== Tables ========== */
QTableWidget, QTableView {
    background-color: #ffffff;
    alternate-background-color: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    gridline-color: #e2e8f0;
    selection-background-color: rgba(2, 132, 199, 0.14);
    selection-color: #0f172a;
}
QHeaderView::section {
    background-color: #f1f5f9;
    color: #475569;
    border: none;
    border-right: 1px solid #e2e8f0;
    border-bottom: 2px solid #0284c7;
    padding: 9px 10px;
    font-weight: 700;
    font-size: 11px;
    text-transform: uppercase;
}
QHeaderView::section:hover {
    background-color: #e2e8f0;
    color: #0f172a;
}
QTableWidget::item {
    padding: 4px 10px;
    border-bottom: 1px solid #f1f5f9;
}
QTableWidget::item:selected {
    background-color: rgba(2, 132, 199, 0.14);
}

/* ========== Tabs ========== */
QTabWidget::pane {
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    background-color: #ffffff;
    top: -1px;
}
QTabBar::tab {
    background-color: #e2e8f0;
    color: #475569;
    padding: 9px 20px;
    border: 1px solid #cbd5e1;
    border-bottom: none;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    margin-right: 3px;
    font-weight: 500;
}
QTabBar::tab:selected {
    background-color: #ffffff;
    color: #0284c7;
    border-bottom: 2px solid #0284c7;
    font-weight: 600;
}
QTabBar::tab:hover:!selected {
    background-color: #f1f5f9;
    color: #0f172a;
}

/* ========== ScrollBars ========== */
QScrollBar:vertical {
    background-color: #f1f5f9;
    width: 10px;
    border: none;
}
QScrollBar::handle:vertical {
    background-color: #cbd5e1;
    min-height: 32px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover {
    background-color: #94a3b8;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QScrollBar:horizontal {
    background-color: #f1f5f9;
    height: 10px;
    border: none;
}
QScrollBar::handle:horizontal {
    background-color: #cbd5e1;
    min-width: 32px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal:hover {
    background-color: #94a3b8;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}

/* ========== Labels & Typography ========== */
QLabel {
    color: #0f172a;
    background: transparent;
}
QLabel[cssClass="heading"] {
    font-size: 20px;
    font-weight: 700;
    color: #0f172a;
}
QLabel[cssClass="subheading"] {
    font-size: 13px;
    color: #64748b;
}
QLabel[cssClass="muted"] {
    font-size: 12px;
    color: #475569;
}
QLabel[cssClass="hint"] {
    font-size: 11px;
    color: #64748b;
}
QLabel[cssClass="section-title"] {
    font-size: 14px;
    font-weight: 700;
    color: #0284c7;
}
QLabel[cssClass="card-value"] {
    font-size: 28px;
    font-weight: 700;
    color: #0f172a;
}
QLabel[cssClass="card-label"] {
    font-size: 10px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.8px;
}
QLabel[cssClass="app-title"] {
    font-size: 15px;
    font-weight: 700;
    color: #0284c7;
}
QLabel[cssClass="role-badge-owner"] {
    color: #a16207;
    font-weight: 700;
    font-size: 11px;
    padding: 4px 10px;
    border-radius: 10px;
    background-color: #fef9c3;
}
QLabel[cssClass="role-badge-admin"] {
    color: #0369a1;
    font-weight: 700;
    font-size: 11px;
    padding: 4px 10px;
    border-radius: 10px;
    background-color: #e0f2fe;
}

/* ========== CheckBox & ToolTip & MessageBox ========== */
QCheckBox {
    spacing: 8px;
    color: #0f172a;
    background: transparent;
}
QCheckBox::indicator {
    width: 17px;
    height: 17px;
    border: 2px solid #94a3b8;
    border-radius: 4px;
    background-color: #ffffff;
}
QCheckBox::indicator:checked {
    background-color: #0284c7;
    border-color: #0284c7;
}
QCheckBox::indicator:hover {
    border-color: #0284c7;
}
QToolTip {
    background-color: #0f172a;
    color: #f8fafc;
    border: 1px solid #0284c7;
    border-radius: 6px;
    padding: 5px 10px;
}
QMessageBox {
    background-color: #ffffff;
}
QMessageBox QLabel {
    color: #0f172a;
}
"""

CARD_COLORS = {
    "blue": "#38bdf8",
    "green": "#22c55e",
    "red": "#f43f5e",
    "yellow": "#eab308",
    "purple": "#a855f7",
    "peach": "#f97316",
}


def get_theme_stylesheet(theme: str = "dark") -> str:
    return LIGHT_THEME if (theme or "").lower() == "light" else DARK_THEME
