"""
Users management panel — view, search, ban/unban, adjust balance, one-click copy.
"""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidgetItem,
    QPushButton, QLineEdit, QLabel, QHeaderView, QMessageBox, QDialog,
    QFormLayout, QDoubleSpinBox, QAbstractItemView,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont

from api_client import ApiClient
from workers import ApiWorker
from copyable_table import CopyableTable


class AdjustBalanceDialog(QDialog):
    """Dialog for adjusting a user's balance (admin/owner password confirmation)."""

    def __init__(self, telegram_id: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Adjust Balance — User {telegram_id}")
        self.setFixedSize(390, 300)
        self.telegram_id = telegram_id
        self.result_data = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        warn = QLabel("⚠️  Enter your account password to confirm this balance adjustment.")
        warn.setStyleSheet(
            "color: #fab387; font-weight: 600; padding: 8px; "
            "background-color: rgba(250, 179, 135, 0.1); border-radius: 6px;"
        )
        warn.setWordWrap(True)
        layout.addWidget(warn)

        form = QFormLayout()
        form.setSpacing(12)

        self.amount_input = QDoubleSpinBox()
        self.amount_input.setRange(-999999, 999999)
        self.amount_input.setDecimals(2)
        self.amount_input.setPrefix("$ ")
        self.amount_input.setValue(0)
        form.addRow("Amount (+/-):", self.amount_input)

        self.reason_input = QLineEdit()
        self.reason_input.setPlaceholderText("Reason for adjustment (optional)")
        form.addRow("Reason:", self.reason_input)

        self.password_input = QLineEdit()
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_input.setPlaceholderText("Your admin password")
        form.addRow("Your Password:", self.password_input)

        layout.addLayout(form)

        btn_row = QHBoxLayout()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        self.confirm_btn = QPushButton("Adjust Balance")
        self.confirm_btn.setProperty("cssClass", "primary")
        self.confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.confirm_btn.clicked.connect(self._on_confirm)
        btn_row.addWidget(self.confirm_btn)
        layout.addLayout(btn_row)

    def _on_confirm(self):
        if self.amount_input.value() == 0:
            QMessageBox.warning(self, "Invalid", "Amount cannot be zero.")
            return
        if not self.password_input.text():
            QMessageBox.warning(self, "Invalid", "Your password is required.")
            return
        self.result_data = {
            "telegram_id": self.telegram_id,
            "amount": self.amount_input.value(),
            "password": self.password_input.text(),
        }
        self.accept()


class UsersPanel(QWidget):
    """Users management panel."""

    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self._worker: ApiWorker | None = None
        self._all_users: list[dict] = []
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(14)

        header = QHBoxLayout()
        title = QLabel("All Users")
        title.setProperty("cssClass", "heading")
        f = QFont(); f.setPointSize(18); f.setBold(True); title.setFont(f)
        header.addWidget(title)
        header.addStretch()

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("🔍 Search by ID or username…")
        self.search_input.setMinimumWidth(250)
        self.search_input.textChanged.connect(self._filter_table)
        header.addWidget(self.search_input)

        self.refresh_btn = QPushButton("⟳  Refresh")
        self.refresh_btn.setProperty("cssClass", "primary")
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        status_row = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        status_row.addWidget(self.status_label)
        status_row.addStretch()

        hint = QLabel("💡 Click any cell to copy Telegram ID, username, or stats")
        hint.setStyleSheet("color: #7f849c; font-size: 11px;")
        status_row.addWidget(hint)
        root.addLayout(status_row)

        cols = ["Telegram ID", "Username", "Main Balance", "Pending Balance",
                "Completed", "Strikes", "Banned", "Created At", "Actions"]
        self.table = CopyableTable(0, len(cols), skip_copy_columns={8})
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(8, QHeaderView.ResizeMode.ResizeToContents)
        root.addWidget(self.table)

    def refresh(self):
        self.refresh_btn.setEnabled(False)
        self.status_label.setText("Loading…")
        self._worker = ApiWorker(self.api.get_users)
        self._worker.finished.connect(self._populate)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    def _populate(self, data):
        self.refresh_btn.setEnabled(True)
        if data is None:
            data = []
        if isinstance(data, dict):
            data = data.get("users", data.get("data", []))
        if not isinstance(data, list):
            data = []
        self._all_users = data
        self._render_users(data)

    def _render_users(self, users: list[dict]):
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        self.status_label.setText(f"{len(users)} user(s)")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")

        for u in users:
            row = self.table.rowCount()
            self.table.insertRow(row)
            tid = u.get("telegram_id", "")

            values = [
                str(tid),
                str(u.get("username") or ""),
                f"${float(u.get('main_balance') or 0):.2f}",
                f"${float(u.get('pending_balance') or 0):.2f}",
                str(u.get("total_completed_gmails") or 0),
                str(u.get("total_strikes") or 0),
                "Yes" if u.get("is_banned") else "No",
                str(u.get("created_at") or ""),
            ]
            for col, val in enumerate(values):
                item = QTableWidgetItem(val)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if col == 6 and val == "Yes":
                    item.setForeground(Qt.GlobalColor.red)
                self.table.setItem(row, col, item)

            actions_widget = QWidget()
            actions_layout = QHBoxLayout(actions_widget)
            actions_layout.setContentsMargins(4, 2, 4, 2)
            actions_layout.setSpacing(4)

            is_banned = u.get("is_banned", False)
            ban_btn = QPushButton("Unban" if is_banned else "Ban")
            ban_btn.setProperty("cssClass", "danger" if not is_banned else "success")
            ban_btn.setFixedHeight(28)
            ban_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            ban_btn.clicked.connect(lambda _, t=tid, b=is_banned: self._toggle_ban(t, b))
            actions_layout.addWidget(ban_btn)

            adj_btn = QPushButton("💰 Adjust")
            adj_btn.setFixedHeight(28)
            adj_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            adj_btn.clicked.connect(lambda _, t=tid: self._adjust_balance(t))
            actions_layout.addWidget(adj_btn)

            self.table.setCellWidget(row, 8, actions_widget)

        self.table.setSortingEnabled(True)

    def _filter_table(self, text: str):
        text = text.strip().lower()
        if not text:
            self._render_users(self._all_users)
            return
        filtered = [u for u in self._all_users
                     if text in str(u.get("telegram_id", "")).lower()
                     or text in str(u.get("username", "")).lower()]
        self._render_users(filtered)

    def _on_error(self, msg: str):
        self.refresh_btn.setEnabled(True)
        self.status_label.setText(f"Error: {msg}")
        self.status_label.setStyleSheet("color: #f38ba8; font-size: 12px;")

    def _toggle_ban(self, telegram_id, currently_banned: bool):
        action = "unban" if currently_banned else "ban"
        reply = QMessageBox.question(
            self, f"Confirm {action.title()}",
            f"Are you sure you want to {action} user {telegram_id}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            if currently_banned:
                w = ApiWorker(self.api.unban_user, int(telegram_id))
            else:
                w = ApiWorker(self.api.ban_user, int(telegram_id))
            w.finished.connect(lambda _: self.refresh())
            w.error.connect(lambda m: QMessageBox.warning(self, "Error", m))
            w.start()
            self._worker = w

    def _adjust_balance(self, telegram_id):
        dialog = AdjustBalanceDialog(int(telegram_id), self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result_data:
            d = dialog.result_data
            w = ApiWorker(self.api.adjust_balance, d["telegram_id"], d["amount"], d["password"])
            w.finished.connect(lambda _: (
                QMessageBox.information(self, "Success", "Balance adjusted."),
                self.refresh(),
            ))
            w.error.connect(lambda m: QMessageBox.warning(self, "Error", m))
            w.start()
            self._worker = w

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
