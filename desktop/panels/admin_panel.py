"""
Admin Management panel — admin CRUD with unified admin/owner access and one-click copy.
"""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidgetItem,
    QPushButton, QLabel, QHeaderView, QMessageBox, QDialog,
    QFormLayout, QLineEdit, QComboBox, QAbstractItemView,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont

from api_client import ApiClient
from workers import ApiWorker
from copyable_table import CopyableTable


class CreateAdminDialog(QDialog):
    """Dialog to create a new admin or owner account."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Create Admin")
        self.setFixedSize(380, 280)
        self.result_data = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        form = QFormLayout()
        form.setSpacing(12)

        self.username_input = QLineEdit()
        self.username_input.setPlaceholderText("admin_username")
        form.addRow("Username:", self.username_input)

        self.password_input = QLineEdit()
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_input.setPlaceholderText("strong_password")
        form.addRow("Password:", self.password_input)

        self.role_combo = QComboBox()
        self.role_combo.addItems(["admin", "owner"])
        form.addRow("Role:", self.role_combo)

        layout.addLayout(form)

        btn_row = QHBoxLayout()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        create_btn = QPushButton("Create Admin")
        create_btn.setProperty("cssClass", "primary")
        create_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        create_btn.clicked.connect(self._on_create)
        btn_row.addWidget(create_btn)
        layout.addLayout(btn_row)

    def _on_create(self):
        username = self.username_input.text().strip()
        password = self.password_input.text()
        if not username or not password:
            QMessageBox.warning(self, "Invalid", "Username and password are required.")
            return
        if len(password) < 4:
            QMessageBox.warning(self, "Invalid", "Password must be at least 4 characters.")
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
        self._worker: ApiWorker | None = None
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(14)

        header = QHBoxLayout()
        title = QLabel("Admin Management")
        title.setProperty("cssClass", "heading")
        f = QFont(); f.setPointSize(18); f.setBold(True); title.setFont(f)
        header.addWidget(title)
        header.addStretch()

        self.create_btn = QPushButton("➕ Create Admin")
        self.create_btn.setProperty("cssClass", "primary")
        self.create_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.create_btn.clicked.connect(self._create_admin)
        header.addWidget(self.create_btn)

        self.refresh_btn = QPushButton("⟳  Refresh")
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        status_row = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        status_row.addWidget(self.status_label)
        status_row.addStretch()

        hint = QLabel("💡 Click any cell to copy • Admins and Owners share full operational access")
        hint.setStyleSheet("color: #7f849c; font-size: 11px;")
        status_row.addWidget(hint)
        root.addLayout(status_row)

        cols = ["ID", "Username", "Role", "Actions"]
        self.table = CopyableTable(0, len(cols), skip_copy_columns={3})
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table)

    def refresh(self):
        self.refresh_btn.setEnabled(False)
        self.status_label.setText("Loading…")
        self._worker = ApiWorker(self.api.get_admins)
        self._worker.finished.connect(self._populate)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    def _populate(self, data):
        self.refresh_btn.setEnabled(True)
        if data is None:
            data = []
        if isinstance(data, dict):
            data = data.get("admins", data.get("data", []))
        if not isinstance(data, list):
            data = []
        self.status_label.setText(f"{len(data)} admin(s)")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)

        for admin in data:
            row = self.table.rowCount()
            self.table.insertRow(row)
            aid = admin.get("id", "")

            for col, val in enumerate([
                str(aid),
                str(admin.get("username") or ""),
                str(admin.get("role") or ""),
            ]):
                item = QTableWidgetItem(val)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if col == 2:
                    item.setForeground(
                        Qt.GlobalColor.yellow if val == "owner" else Qt.GlobalColor.cyan
                    )
                self.table.setItem(row, col, item)

            is_self = (
                self.current_admin_id is not None
                and str(aid).isdigit()
                and int(aid) == int(self.current_admin_id)
            )
            if not is_self:
                del_btn = QPushButton("🗑 Delete")
                del_btn.setProperty("cssClass", "danger")
                del_btn.setFixedHeight(28)
                del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                del_btn.clicked.connect(lambda _, i=aid, u=admin.get("username", ""): self._delete_admin(i, u))
                self.table.setCellWidget(row, 3, del_btn)
            else:
                lbl = QLabel("  (you)")
                lbl.setStyleSheet("color: #585b70; font-style: italic;")
                self.table.setCellWidget(row, 3, lbl)

        self.table.setSortingEnabled(True)

    def _on_error(self, msg: str):
        self.refresh_btn.setEnabled(True)
        self.status_label.setText(f"Error: {msg}")
        self.status_label.setStyleSheet("color: #f38ba8; font-size: 12px;")

    def _create_admin(self):
        dialog = CreateAdminDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result_data:
            d = dialog.result_data
            w = ApiWorker(self.api.create_admin, d["username"], d["password"], d["role"])
            w.finished.connect(lambda _: (
                QMessageBox.information(self, "Success", f"Admin '{d['username']}' created."),
                self.refresh(),
            ))
            w.error.connect(lambda m: QMessageBox.warning(self, "Error", m))
            w.start()
            self._worker = w

    def _delete_admin(self, admin_id, username: str):
        reply = QMessageBox.warning(
            self, "Confirm Delete",
            f"Delete admin '{username}' (ID: {admin_id})?\n\nThis action cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            w = ApiWorker(self.api.delete_admin, int(admin_id))
            w.finished.connect(lambda _: self.refresh())
            w.error.connect(lambda m: QMessageBox.warning(self, "Error", m))
            w.start()
            self._worker = w

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
