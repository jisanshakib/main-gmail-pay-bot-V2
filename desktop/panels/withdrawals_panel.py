"""
Withdrawal management panel — view, approve, reject with auto-refund warning,
minimum withdrawal limit control, zero-clipping action buttons, and one-click copy.
"""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidgetItem,
    QPushButton, QComboBox, QLabel, QHeaderView, QMessageBox,
    QDoubleSpinBox, QFrame, QInputDialog,
)
from PyQt6.QtCore import Qt

from api_client import ApiClient
from workers import ApiWorker
from copyable_table import (
    CopyableTable,
    NumericTableItem,
    copy_to_clipboard,
    make_icon_action_btn,
    make_table_cell_widget,
)


class WithdrawalsPanel(QWidget):
    """Withdrawal management panel with status filters and minimum withdrawal control."""

    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self._req_seq = 0
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Header
        header = QHBoxLayout()
        header.setSpacing(10)
        title = QLabel("Withdrawals")
        title.setProperty("cssClass", "heading")
        header.addWidget(title)
        header.addStretch()

        header.addWidget(QLabel("Filter:"))
        self.status_filter = QComboBox()
        self.status_filter.addItems(["Pending", "Approved", "Rejected", "All"])
        self.status_filter.setMinimumHeight(34)
        self.status_filter.currentTextChanged.connect(self.refresh)
        header.addWidget(self.status_filter)

        self.refresh_btn = QPushButton("⟳  Refresh")
        self.refresh_btn.setProperty("cssClass", "primary")
        self.refresh_btn.setMinimumHeight(34)
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        # Minimum Withdrawal Control Bar (theme-aware card)
        limit_bar = QFrame()
        limit_bar.setProperty("cssClass", "surface-card")
        limit_layout = QHBoxLayout(limit_bar)
        limit_layout.setContentsMargins(16, 12, 16, 12)
        limit_layout.setSpacing(12)

        limit_lbl = QLabel("📌 Minimum Withdrawal Limit:")
        limit_lbl.setStyleSheet("font-weight: 600;")
        limit_layout.addWidget(limit_lbl)

        self.min_wd_spin = QDoubleSpinBox()
        self.min_wd_spin.setRange(0.0, 999999.0)
        self.min_wd_spin.setDecimals(2)
        self.min_wd_spin.setPrefix("$ ")
        self.min_wd_spin.setMinimumSize(140, 34)
        limit_layout.addWidget(self.min_wd_spin)

        self.save_limit_btn = QPushButton("💾 Update Limit")
        self.save_limit_btn.setProperty("cssClass", "primary")
        self.save_limit_btn.setMinimumSize(128, 34)
        self.save_limit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_limit_btn.clicked.connect(self._save_min_withdrawal)
        limit_layout.addWidget(self.save_limit_btn)

        self.limit_status = QLabel("")
        self.limit_status.setProperty("cssClass", "muted")
        limit_layout.addWidget(self.limit_status)
        limit_layout.addStretch()
        root.addWidget(limit_bar)

        # Status + copy hint
        status_row = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setProperty("cssClass", "muted")
        status_row.addWidget(self.status_label)
        status_row.addStretch()

        hint = QLabel("💡 Click any cell to copy • Click 📋 in Actions to copy wallet/number")
        hint.setProperty("cssClass", "hint")
        status_row.addWidget(hint)
        root.addLayout(status_row)

        # Table
        cols = ["ID", "Telegram ID", "Method", "Wallet/Number", "Amount", "Status", "Requested At", "Actions"]
        self.table = CopyableTable(0, len(cols), skip_copy_columns={7})
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setSortingEnabled(True)

        hdr = self.table.horizontalHeader()
        for i in range(len(cols)):
            hdr.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 64)   # ID
        self.table.setColumnWidth(1, 125)  # Telegram ID
        self.table.setColumnWidth(2, 120)  # Method
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)  # Wallet/Number
        self.table.setColumnWidth(4, 100)  # Amount
        self.table.setColumnWidth(5, 96)   # Status
        self.table.setColumnWidth(6, 170)  # Requested At
        hdr.setSectionResizeMode(7, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(7, 140)  # Actions: 📋 ✅ ❌

        root.addWidget(self.table, 1)

    def refresh(self):
        self._req_seq += 1
        req_id = self._req_seq
        self.refresh_btn.setEnabled(False)
        self.status_label.setText("Loading withdrawals…")
        self.status_label.setStyleSheet("")

        status = self.status_filter.currentText().lower()
        w = ApiWorker(self.api.get_withdrawals, status)
        w.finished.connect(lambda data, r=req_id: self._populate(data, r))
        w.error.connect(lambda msg, r=req_id: self._on_error(msg, r))
        w.start()

        w_set = ApiWorker(self.api.get_settings)
        w_set.finished.connect(self._on_settings_loaded)
        w_set.error.connect(lambda _: None)
        w_set.start()

    def _on_settings_loaded(self, data):
        if isinstance(data, dict):
            try:
                self.min_wd_spin.setValue(float(data.get("min_withdrawal") or 0.0))
            except (ValueError, TypeError):
                pass

    def _save_min_withdrawal(self):
        val = f"{self.min_wd_spin.value():.2f}"
        self.save_limit_btn.setEnabled(False)
        self.limit_status.setText("Saving…")
        self.limit_status.setStyleSheet("")

        w = ApiWorker(self.api.update_settings, "min_withdrawal", val)
        w.finished.connect(lambda _: self._on_limit_saved(val))
        w.error.connect(self._on_limit_error)
        w.start()

    def _on_limit_saved(self, val: str):
        self.save_limit_btn.setEnabled(True)
        self.limit_status.setText(f"✅ Saved (${val})")
        self.limit_status.setStyleSheet("color: #22c55e; font-size: 12px; font-weight: 600;")

    def _on_limit_error(self, msg: str):
        self.save_limit_btn.setEnabled(True)
        self.limit_status.setText(f"Error: {msg}")
        self.limit_status.setStyleSheet("color: #f43f5e; font-size: 12px;")
        QMessageBox.warning(self, "Save Error", msg)

    def _populate(self, data, req_id: int):
        if req_id != self._req_seq:
            return
        self.refresh_btn.setEnabled(True)

        if data is None:
            data = []
        if isinstance(data, dict):
            data = data.get("withdrawals", data.get("data", []))
        if not isinstance(data, list):
            data = []

        if not data:
            self.status_label.setText("No withdrawals found for this filter.")
        else:
            self.status_label.setText(f"Showing {len(data)} withdrawal(s)")
        self.status_label.setStyleSheet("")

        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)

        for w in data:
            if not isinstance(w, dict):
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setRowHeight(row, CopyableTable.DEFAULT_ROW_HEIGHT)

            wid = w.get("id", 0) or 0
            try:
                wid_int = int(wid)
            except (ValueError, TypeError):
                wid_int = 0

            tg_raw = w.get("telegram_id", 0) or 0
            try:
                tg_int = int(tg_raw)
            except (ValueError, TypeError):
                tg_int = 0

            amount_val = float(w.get("amount") or 0.0)
            wallet = str(w.get("wallet_or_number") or "")
            status_val = str(w.get("status") or "pending")

            self.table.setItem(row, 0, NumericTableItem(str(wid_int), wid_int))
            self.table.setItem(row, 1, NumericTableItem(str(tg_raw), tg_int))

            method_item = QTableWidgetItem(str(w.get("method") or ""))
            method_item.setFlags(method_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 2, method_item)

            wallet_item = QTableWidgetItem(wallet)
            wallet_item.setFlags(wallet_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            if wallet:
                wallet_item.setToolTip(f"{wallet}  (click to copy)")
            self.table.setItem(row, 3, wallet_item)

            self.table.setItem(row, 4, NumericTableItem(f"${amount_val:.2f}", amount_val))

            status_item = QTableWidgetItem(status_val.capitalize())
            status_item.setFlags(status_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            if status_val == "pending":
                status_item.setForeground(Qt.GlobalColor.darkYellow)
            elif status_val == "approved":
                status_item.setForeground(Qt.GlobalColor.darkGreen)
            elif status_val == "rejected":
                status_item.setForeground(Qt.GlobalColor.red)
            self.table.setItem(row, 5, status_item)

            req_item = QTableWidgetItem(str(w.get("requested_at") or ""))
            req_item.setFlags(req_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 6, req_item)

            # Action buttons (never clipped)
            btns: list[QPushButton] = []
            copy_btn = make_icon_action_btn("📋", "Copy wallet/phone number", "table-icon")
            copy_btn.clicked.connect(lambda _, addr=wallet: copy_to_clipboard(addr, widget=self, label="Wallet"))
            btns.append(copy_btn)

            if status_val == "pending":
                approve_btn = make_icon_action_btn("✅", "Approve withdrawal", "table-icon-success")
                approve_btn.clicked.connect(lambda _, i=wid_int, b=approve_btn: self._approve(i, b))
                btns.append(approve_btn)

                reject_btn = make_icon_action_btn("❌", "Reject withdrawal (auto-refund)", "table-icon-danger")
                reject_btn.clicked.connect(lambda _, i=wid_int, b=reject_btn: self._reject(i, b))
                btns.append(reject_btn)

            self.table.setCellWidget(row, 7, make_table_cell_widget(btns))

        self.table.setSortingEnabled(True)

    def _on_error(self, msg: str, req_id: int):
        if req_id != self._req_seq:
            return
        self.refresh_btn.setEnabled(True)
        self.status_label.setText(f"Error: {msg}")
        self.status_label.setStyleSheet("color: #f43f5e; font-size: 12px; font-weight: 500;")

    def _approve(self, withdrawal_id: int, btn: QPushButton | None = None):
        reply = QMessageBox.question(
            self, "Confirm Approval",
            f"Approve withdrawal #{withdrawal_id}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            if btn:
                btn.setEnabled(False)
            w = ApiWorker(self.api.approve_withdrawal, withdrawal_id)
            w.finished.connect(lambda _: self.refresh())
            w.error.connect(lambda m: (
                btn.setEnabled(True) if btn else None,
                QMessageBox.warning(self, "Error", m),
            ))
            w.start()

    def _reject(self, withdrawal_id: int, btn: QPushButton | None = None):
        reason, ok = QInputDialog.getText(
            self,
            "Confirm Rejection",
            f"Reject withdrawal #{withdrawal_id}?\n"
            "⚠️ The withdrawal amount will be automatically refunded and the user notified in Telegram.\n\n"
            "Optional rejection reason / note (leave blank for none):",
        )
        if ok:
            if btn:
                btn.setEnabled(False)
            w = ApiWorker(self.api.reject_withdrawal, withdrawal_id, reason.strip())
            w.finished.connect(lambda _: self.refresh())
            w.error.connect(lambda m: (
                btn.setEnabled(True) if btn else None,
                QMessageBox.warning(self, "Error", m),
            ))
            w.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
