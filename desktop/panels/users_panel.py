"""
Users management panel — view, search, ban/unban, adjust balance,
with zero-clipping Action List buttons and one-click copy.
"""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidgetItem,
    QPushButton, QLineEdit, QLabel, QHeaderView, QMessageBox, QDialog,
    QFormLayout, QDoubleSpinBox, QFrame,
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


class AdjustBalanceDialog(QDialog):
    """DPI-safe dialog for adjusting a user's balance (admin/owner password confirmation)."""

    def __init__(self, telegram_id: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Adjust Balance — User {telegram_id}")
        self.setMinimumSize(420, 320)
        self.telegram_id = telegram_id
        self.result_data = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        warn_frame = QFrame()
        warn_frame.setProperty("cssClass", "warn-banner")
        wl = QHBoxLayout(warn_frame)
        wl.setContentsMargins(12, 10, 12, 10)
        warn = QLabel("⚠️  Enter your account password to confirm this balance adjustment.")
        warn.setStyleSheet("font-weight: 600;")
        warn.setWordWrap(True)
        wl.addWidget(warn)
        layout.addWidget(warn_frame)

        form = QFormLayout()
        form.setSpacing(12)

        self.amount_input = QDoubleSpinBox()
        self.amount_input.setRange(-999999, 999999)
        self.amount_input.setDecimals(2)
        self.amount_input.setPrefix("$ ")
        self.amount_input.setMinimumHeight(34)
        self.amount_input.setValue(0)
        form.addRow("Amount (+/-):", self.amount_input)

        self.reason_input = QLineEdit()
        self.reason_input.setPlaceholderText("Reason for adjustment (optional)")
        self.reason_input.setMinimumHeight(34)
        form.addRow("Reason:", self.reason_input)

        self.password_input = QLineEdit()
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_input.setPlaceholderText("Your admin password")
        self.password_input.setMinimumHeight(34)
        form.addRow("Your Password:", self.password_input)

        layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setMinimumSize(96, 36)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        self.confirm_btn = QPushButton("Adjust Balance")
        self.confirm_btn.setProperty("cssClass", "primary")
        self.confirm_btn.setMinimumSize(136, 36)
        self.confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.confirm_btn.clicked.connect(self._on_confirm)
        btn_row.addWidget(self.confirm_btn)
        layout.addLayout(btn_row)

    def _on_confirm(self):
        if self.amount_input.value() == 0:
            QMessageBox.warning(self, "Invalid Amount", "Amount cannot be zero.")
            return
        if not self.password_input.text():
            QMessageBox.warning(self, "Password Required", "Please enter your account password.")
            return
        self.result_data = {
            "telegram_id": self.telegram_id,
            "amount": self.amount_input.value(),
            "password": self.password_input.text(),
            "reason": self.reason_input.text().strip(),
        }
        self.accept()


class UsersPanel(QWidget):
    """Users management panel."""

    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self._req_seq = 0
        self._all_users: list[dict] = []
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Header
        header = QHBoxLayout()
        header.setSpacing(10)
        title = QLabel("All Users")
        title.setProperty("cssClass", "heading")
        header.addWidget(title)
        header.addStretch()

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("🔍 Search by Telegram ID or username…")
        self.search_input.setMinimumSize(260, 34)
        self.search_input.textChanged.connect(self._filter_table)
        header.addWidget(self.search_input)

        self.refresh_btn = QPushButton("⟳  Refresh")
        self.refresh_btn.setProperty("cssClass", "primary")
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

        hint = QLabel("💡 Click any cell to copy Telegram ID, username, or stats")
        hint.setProperty("cssClass", "hint")
        status_row.addWidget(hint)
        root.addLayout(status_row)

        # Table
        cols = [
            "Telegram ID", "Username", "Main Balance", "Pending Balance",
            "Completed", "Strikes", "Banned", "Created At", "Actions",
        ]
        self.table = CopyableTable(0, len(cols), skip_copy_columns={8})
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setSortingEnabled(True)

        hdr = self.table.horizontalHeader()
        for i in range(len(cols)):
            hdr.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 125)  # Telegram ID
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)  # Username
        self.table.setColumnWidth(2, 115)  # Main Balance
        self.table.setColumnWidth(3, 125)  # Pending Balance
        self.table.setColumnWidth(4, 92)   # Completed
        self.table.setColumnWidth(5, 76)   # Strikes
        self.table.setColumnWidth(6, 76)   # Banned
        self.table.setColumnWidth(7, 165)  # Created At
        # Generous Fixed width so Ban/Unban + 💰 Adjust buttons are 100% visible
        hdr.setSectionResizeMode(8, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(8, 196)

        root.addWidget(self.table, 1)

    def refresh(self):
        self._req_seq += 1
        req_id = self._req_seq
        self.refresh_btn.setEnabled(False)
        self.status_label.setText("Loading users…")
        self.status_label.setStyleSheet("")

        w = ApiWorker(self.api.get_users)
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
            data = data.get("users", data.get("data", []))
        if not isinstance(data, list):
            data = []
        self._all_users = [u for u in data if isinstance(u, dict)]
        self._filter_table(self.search_input.text())

    def _render_users(self, users: list[dict]):
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        if not users:
            self.status_label.setText("No matching users found.")
        else:
            self.status_label.setText(f"Showing {len(users)} user(s)")
        self.status_label.setStyleSheet("")

        for u in users:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setRowHeight(row, CopyableTable.DEFAULT_ROW_HEIGHT)

            tid = u.get("telegram_id", 0) or 0
            try:
                tid_int = int(tid)
            except (ValueError, TypeError):
                tid_int = 0

            main_bal = float(u.get("main_balance") or 0.0)
            pend_bal = float(u.get("pending_balance") or 0.0)
            completed = int(u.get("total_completed_gmails") or 0)
            strikes = int(u.get("total_strikes") or 0)
            is_banned = bool(u.get("is_banned", False))

            self.table.setItem(row, 0, NumericTableItem(str(tid_int), tid_int))

            uname = str(u.get("username") or "")
            u_item = QTableWidgetItem(uname)
            u_item.setFlags(u_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 1, u_item)

            self.table.setItem(row, 2, NumericTableItem(f"${main_bal:.2f}", main_bal))
            self.table.setItem(row, 3, NumericTableItem(f"${pend_bal:.2f}", pend_bal))
            self.table.setItem(row, 4, NumericTableItem(str(completed), completed))
            self.table.setItem(row, 5, NumericTableItem(str(strikes), strikes))

            ban_item = QTableWidgetItem("Yes" if is_banned else "No")
            ban_item.setFlags(ban_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            if is_banned:
                ban_item.setForeground(Qt.GlobalColor.red)
            self.table.setItem(row, 6, ban_item)

            created_item = QTableWidgetItem(str(u.get("created_at") or ""))
            created_item.setFlags(created_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 7, created_item)

            # Action buttons (zero clipping)
            ban_btn = make_text_action_btn(
                "Unban" if is_banned else "Ban",
                "Unban user" if is_banned else "Ban user",
                "table-btn-success" if is_banned else "table-btn-danger",
                min_width=76,
            )
            ban_btn.clicked.connect(lambda _, t=tid_int, b=is_banned, bt=ban_btn: self._toggle_ban(t, b, bt))

            adj_btn = make_text_action_btn("💰 Adjust", "Adjust user balance", "table-btn", min_width=92)
            adj_btn.clicked.connect(lambda _, t=tid_int: self._adjust_balance(t))

            self.table.setCellWidget(row, 8, make_table_cell_widget([ban_btn, adj_btn]))

        self.table.setSortingEnabled(True)

    def _filter_table(self, text: str):
        q = text.strip().lower()
        if not q:
            self._render_users(self._all_users)
            return
        filtered = [
            u for u in self._all_users
            if q in str(u.get("telegram_id", "")).lower()
            or q in str(u.get("username", "")).lower()
        ]
        self._render_users(filtered)

    def _on_error(self, msg: str, req_id: int):
        if req_id != self._req_seq:
            return
        self.refresh_btn.setEnabled(True)
        self.status_label.setText(f"Error: {msg}")
        self.status_label.setStyleSheet("color: #f43f5e; font-size: 12px; font-weight: 500;")

    def _toggle_ban(self, telegram_id: int, currently_banned: bool, btn: QPushButton | None = None):
        action = "unban" if currently_banned else "ban"
        reply = QMessageBox.question(
            self, f"Confirm {action.title()}",
            f"Are you sure you want to {action} user {telegram_id}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            if btn:
                btn.setEnabled(False)
            fn = self.api.unban_user if currently_banned else self.api.ban_user
            w = ApiWorker(fn, telegram_id)
            w.finished.connect(lambda _: self.refresh())
            w.error.connect(lambda m: (
                btn.setEnabled(True) if btn else None,
                QMessageBox.warning(self, "Error", m),
            ))
            w.start()

    def _adjust_balance(self, telegram_id: int):
        dialog = AdjustBalanceDialog(telegram_id, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result_data:
            d = dialog.result_data
            w = ApiWorker(
                self.api.adjust_balance,
                d["telegram_id"],
                d["amount"],
                d["password"],
                d.get("reason", ""),
            )
            w.finished.connect(lambda res: (
                QMessageBox.information(
                    self, "Balance Updated",
                    res.get("message", "Balance adjusted.") if isinstance(res, dict) else "Balance adjusted.",
                ),
                self.refresh(),
            ))
            w.error.connect(lambda m: QMessageBox.warning(self, "Error", m))
            w.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
