"""
Admin Management panel — admin CRUD with unified admin/owner access,
zero-clipping Action List buttons, and one-click copy.
"""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidgetItem,
    QPushButton, QLabel, QHeaderView, QMessageBox, QDialog,
    QFormLayout, QLineEdit, QComboBox,
)
from PyQt6.QtCore import Qt

from api_client import ApiClient
from workers import ApiWorker
from copyable_table import (
    CopyableTable,
    NumericTableItem,
    make_text_action_btn,
    make_table_cell_widget,
)


class CreateAdminDialog(QDialog):
    """DPI-safe dialog to create a new admin or owner account."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Create Admin Account")
        self.setMinimumSize(400, 290)
        self.result_data = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        form = QFormLayout()
        form.setSpacing(12)

        self.username_input = QLineEdit()
        self.username_input.setPlaceholderText("admin_username")
        self.username_input.setMinimumHeight(34)
        form.addRow("Username:", self.username_input)

        self.password_input = QLineEdit()
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_input.setPlaceholderText("At least 4 characters")
        self.password_input.setMinimumHeight(34)
        form.addRow("Password:", self.password_input)

        self.role_combo = QComboBox()
        self.role_combo.addItems(["admin", "owner"])
        self.role_combo.setMinimumHeight(34)
        form.addRow("Role:", self.role_combo)

        layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setMinimumSize(96, 36)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        create_btn = QPushButton("Create Admin")
        create_btn.setProperty("cssClass", "primary")
        create_btn.setMinimumSize(130, 36)
        create_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        create_btn.clicked.connect(self._on_create)
        btn_row.addWidget(create_btn)
        layout.addLayout(btn_row)

    def _on_create(self):
        username = self.username_input.text().strip()
        password = self.password_input.text()
        if not username or not password:
            QMessageBox.warning(self, "Invalid Input", "Username and password are required.")
            return
        if len(password) < 4:
            QMessageBox.warning(self, "Weak Password", "Password must be at least 4 characters.")
            return
        self.result_data = {
            "username": username,
            "password": password,
            "role": self.role_combo.currentText(),
        }
        self.accept()


class AdminPanel(QWidget):
    """Admin management panel (accessible to both admins and owners)."""

    def __init__(self, api: ApiClient, current_admin_id: int | None = None):
        super().__init__()
        self.api = api
        self.current_admin_id = current_admin_id
        self._req_seq = 0
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Header
        header = QHBoxLayout()
        header.setSpacing(10)
        title = QLabel("Admin Management")
        title.setProperty("cssClass", "heading")
        header.addWidget(title)
        header.addStretch()

        self.create_btn = QPushButton("➕ Create Admin")
        self.create_btn.setProperty("cssClass", "primary")
        self.create_btn.setMinimumHeight(34)
        self.create_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.create_btn.clicked.connect(self._create_admin)
        header.addWidget(self.create_btn)

        self.refresh_btn = QPushButton("⟳  Refresh")
        self.refresh_btn.setMinimumHeight(34)
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        status_row = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setProperty("cssClass", "muted")
        status_row.addWidget(self.status_label)
        status_row.addStretch()

        hint = QLabel("💡 Click any cell to copy • Admins and Owners share full operational access")
        hint.setProperty("cssClass", "hint")
        status_row.addWidget(hint)
        root.addLayout(status_row)

        # Table
        cols = ["ID", "Username", "Role", "Actions"]
        self.table = CopyableTable(0, len(cols), skip_copy_columns={3})
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setSortingEnabled(True)

        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 80)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(2, 130)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(3, 130)

        root.addWidget(self.table, 1)

    def refresh(self):
        self._req_seq += 1
        req_id = self._req_seq
        self.refresh_btn.setEnabled(False)
        self.status_label.setText("Loading admins…")
        self.status_label.setStyleSheet("")

        w = ApiWorker(self.api.get_admins)
        w.finished.connect(lambda data, r=req_id: self._populate(data, r))
        w.error.connect(lambda msg, r=req_id: self._on_error(msg, r))
        w.start()

    def _populate(self, data, req_id: int):
        if req_id != self._req_seq:
            return
        self.refresh_btn.setEnabled(True)
        if data is None:
            data = []
        if isinstance(data, dict):
            data = data.get("admins", data.get("data", []))
        if not isinstance(data, list):
            data = []

        self.status_label.setText(f"Showing {len(data)} admin(s)")
        self.status_label.setStyleSheet("")
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)

        for admin in data:
            if not isinstance(admin, dict):
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setRowHeight(row, CopyableTable.DEFAULT_ROW_HEIGHT)

            aid = admin.get("id", 0) or 0
            try:
                aid_int = int(aid)
            except (ValueError, TypeError):
                aid_int = 0

            username = str(admin.get("username") or "")
            role = str(admin.get("role") or "")

            self.table.setItem(row, 0, NumericTableItem(str(aid_int), aid_int))

            u_item = QTableWidgetItem(username)
            u_item.setFlags(u_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 1, u_item)

            r_item = QTableWidgetItem(role.upper())
            r_item.setFlags(r_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            r_item.setForeground(Qt.GlobalColor.darkYellow if role == "owner" else Qt.GlobalColor.darkCyan)
            self.table.setItem(row, 2, r_item)

            is_self = self.current_admin_id is not None and aid_int == int(self.current_admin_id)
            if not is_self:
                del_btn = make_text_action_btn("🗑 Delete", f"Delete admin '{username}'", "table-btn-danger", min_width=96)
                del_btn.clicked.connect(lambda _, i=aid_int, u=username, b=del_btn: self._delete_admin(i, u, b))
                self.table.setCellWidget(row, 3, make_table_cell_widget([del_btn]))
            else:
                lbl = QLabel("(you)")
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lbl.setProperty("cssClass", "hint")
                self.table.setCellWidget(row, 3, lbl)

        self.table.setSortingEnabled(True)

    def _on_error(self, msg: str, req_id: int):
        if req_id != self._req_seq:
            return
        self.refresh_btn.setEnabled(True)
        self.status_label.setText(f"Error: {msg}")
        self.status_label.setStyleSheet("color: #f43f5e; font-size: 12px; font-weight: 500;")

    def _create_admin(self):
        dialog = CreateAdminDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result_data:
            d = dialog.result_data
            w = ApiWorker(self.api.create_admin, d["username"], d["password"], d["role"])
            w.finished.connect(lambda _: (
                QMessageBox.information(self, "Admin Created", f"Admin '{d['username']}' created."),
                self.refresh(),
            ))
            w.error.connect(lambda m: QMessageBox.warning(self, "Error", m))
            w.start()

    def _delete_admin(self, admin_id: int, username: str, btn: QPushButton | None = None):
        reply = QMessageBox.warning(
            self, "Confirm Delete",
            f"Delete admin '{username}' (ID: {admin_id})?\n\nThis action cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            if btn:
                btn.setEnabled(False)
            w = ApiWorker(self.api.delete_admin, admin_id)
            w.finished.connect(lambda _: self.refresh())
            w.error.connect(lambda m: (
                btn.setEnabled(True) if btn else None,
                QMessageBox.warning(self, "Error", m),
            ))
            w.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
