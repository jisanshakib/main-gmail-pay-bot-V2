"""
Withdrawal management panel — view, approve, reject with auto-refund warning,
minimum withdrawal limit control, and one-click wallet copy.
"""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidgetItem,
    QPushButton, QComboBox, QLabel, QHeaderView, QMessageBox,
    QAbstractItemView, QDoubleSpinBox, QFrame,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont

from api_client import ApiClient
from workers import ApiWorker
from copyable_table import CopyableTable, copy_to_clipboard


class WithdrawalsPanel(QWidget):
    """Withdrawal management panel with status filters and minimum withdrawal control."""

    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self._worker: ApiWorker | None = None
        self._limit_worker: ApiWorker | None = None
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(14)

        # Header
        header = QHBoxLayout()
        title = QLabel("Withdrawals")
        title.setProperty("cssClass", "heading")
        f = QFont(); f.setPointSize(18); f.setBold(True); title.setFont(f)
        header.addWidget(title)
        header.addStretch()

        header.addWidget(QLabel("Filter:"))
        self.status_filter = QComboBox()
        self.status_filter.addItems(["Pending", "Approved", "Rejected", "All"])
        self.status_filter.currentTextChanged.connect(self.refresh)
        header.addWidget(self.status_filter)

        self.refresh_btn = QPushButton("⟳  Refresh")
        self.refresh_btn.setProperty("cssClass", "primary")
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        # Minimum Withdrawal Control Bar (accessible to all admins & owners)
        limit_bar = QFrame()
        limit_bar.setStyleSheet(
            "QFrame { background-color: #181825; border: 1px solid #313244; border-radius: 8px; }"
        )
        limit_layout = QHBoxLayout(limit_bar)
        limit_layout.setContentsMargins(14, 10, 14, 10)
        limit_layout.setSpacing(12)

        limit_lbl = QLabel("📌 Minimum Withdrawal Limit:")
        limit_lbl.setStyleSheet("font-weight: 600; color: #cdd6f4; border: none;")
        limit_layout.addWidget(limit_lbl)

        self.min_wd_spin = QDoubleSpinBox()
        self.min_wd_spin.setRange(0.0, 999999.0)
        self.min_wd_spin.setDecimals(2)
        self.min_wd_spin.setPrefix("$ ")
        self.min_wd_spin.setMinimumWidth(140)
        limit_layout.addWidget(self.min_wd_spin)

        self.save_limit_btn = QPushButton("💾 Update Limit")
        self.save_limit_btn.setProperty("cssClass", "primary")
        self.save_limit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_limit_btn.clicked.connect(self._save_min_withdrawal)
        limit_layout.addWidget(self.save_limit_btn)

        self.limit_status = QLabel("")
        self.limit_status.setStyleSheet("color: #a6adc8; font-size: 12px; border: none;")
        limit_layout.addWidget(self.limit_status)
        limit_layout.addStretch()
        root.addWidget(limit_bar)

        # Status + copy hint
        status_row = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        status_row.addWidget(self.status_label)
        status_row.addStretch()

        hint = QLabel("💡 Click any cell to copy • Click 📋 to copy wallet/number")
        hint.setStyleSheet("color: #7f849c; font-size: 11px;")
        status_row.addWidget(hint)
        root.addLayout(status_row)

        # Table
        cols = ["ID", "Telegram ID", "Method", "Wallet/Number", "Amount", "Status", "Requested At", "Actions"]
        self.table = CopyableTable(0, len(cols), skip_copy_columns={7})
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        root.addWidget(self.table)

    def refresh(self):
        self.refresh_btn.setEnabled(False)
        self.status_label.setText("Loading…")
        status = self.status_filter.currentText().lower()
        self._worker = ApiWorker(self.api.get_withdrawals, status)
        self._worker.finished.connect(self._populate)
        self._worker.error.connect(self._on_error)
        self._worker.start()

        self._limit_worker = ApiWorker(self.api.get_settings)
        self._limit_worker.finished.connect(self._on_settings_loaded)
        self._limit_worker.error.connect(lambda _: None)
        self._limit_worker.start()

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
        self.limit_status.setStyleSheet("color: #a6adc8; font-size: 12px; border: none;")

        w = ApiWorker(self.api.update_settings, "min_withdrawal", val)
        w.finished.connect(lambda _: self._on_limit_saved(val))
        w.error.connect(self._on_limit_error)
        w.start()
        self._limit_worker = w

    def _on_limit_saved(self, val: str):
        self.save_limit_btn.setEnabled(True)
        self.limit_status.setText(f"✅ Saved (${val})")
        self.limit_status.setStyleSheet("color: #a6e3a1; font-size: 12px; border: none;")

    def _on_limit_error(self, msg: str):
        self.save_limit_btn.setEnabled(True)
        self.limit_status.setText(f"Error: {msg}")
        self.limit_status.setStyleSheet("color: #f38ba8; font-size: 12px; border: none;")
        QMessageBox.warning(self, "Error", msg)

    def _populate(self, data):
        self.refresh_btn.setEnabled(True)
        if data is None:
            data = []
        if isinstance(data, dict):
            data = data.get("withdrawals", data.get("data", []))
        if not isinstance(data, list):
            data = []
        self.status_label.setText(f"{len(data)} withdrawal(s)")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)

        for w in data:
            row = self.table.rowCount()
            self.table.insertRow(row)
            wid = w.get("id", "")
            wallet = str(w.get("wallet_or_number") or "")

            values = [
                str(wid),
                str(w.get("telegram_id") or ""),
                str(w.get("method") or ""),
                wallet,
                f"${float(w.get('amount') or 0):.2f}",
                str(w.get("status") or ""),
                str(w.get("requested_at") or ""),
            ]
            for col, val in enumerate(values):
                item = QTableWidgetItem(val)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if col == 5:
                    if val == "pending":
                        item.setForeground(Qt.GlobalColor.yellow)
                    elif val == "approved":
                        item.setForeground(Qt.GlobalColor.green)
                    elif val == "rejected":
                        item.setForeground(Qt.GlobalColor.red)
                self.table.setItem(row, col, item)

            actions_widget = QWidget()
            actions_layout = QHBoxLayout(actions_widget)
            actions_layout.setContentsMargins(4, 2, 4, 2)
            actions_layout.setSpacing(4)

            copy_btn = QPushButton("📋")
            copy_btn.setToolTip("Copy wallet/phone number")
            copy_btn.setFixedSize(32, 28)
            copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            copy_btn.clicked.connect(lambda _, addr=wallet: copy_to_clipboard(addr, widget=self, label="Wallet"))
            actions_layout.addWidget(copy_btn)

            status_val = w.get("status", "")
            if status_val == "pending":
                approve_btn = QPushButton("✅")
                approve_btn.setToolTip("Approve Withdrawal")
                approve_btn.setProperty("cssClass", "success")
                approve_btn.setFixedSize(32, 28)
                approve_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                approve_btn.clicked.connect(lambda _, i=wid: self._approve(i))
                actions_layout.addWidget(approve_btn)

                reject_btn = QPushButton("❌")
                reject_btn.setToolTip("Reject Withdrawal")
                reject_btn.setProperty("cssClass", "danger")
                reject_btn.setFixedSize(32, 28)
                reject_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                reject_btn.clicked.connect(lambda _, i=wid: self._reject(i))
                actions_layout.addWidget(reject_btn)

            self.table.setCellWidget(row, 7, actions_widget)

        self.table.setSortingEnabled(True)

    def _on_error(self, msg: str):
        self.refresh_btn.setEnabled(True)
        self.status_label.setText(f"Error: {msg}")
        self.status_label.setStyleSheet("color: #f38ba8; font-size: 12px;")

    def _approve(self, withdrawal_id):
        reply = QMessageBox.question(
            self, "Confirm Approval",
            f"Approve withdrawal #{withdrawal_id}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            w = ApiWorker(self.api.approve_withdrawal, int(withdrawal_id))
            w.finished.connect(lambda _: self.refresh())
            w.error.connect(lambda m: QMessageBox.warning(self, "Error", m))
            w.start()
            self._worker = w

    def _reject(self, withdrawal_id):
        reply = QMessageBox.warning(
            self, "Confirm Rejection",
            f"Reject withdrawal #{withdrawal_id}?\n\n"
            "⚠️  The withdrawal amount will be automatically refunded to the user's main balance.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            w = ApiWorker(self.api.reject_withdrawal, int(withdrawal_id))
            w.finished.connect(lambda _: self.refresh())
            w.error.connect(lambda m: QMessageBox.warning(self, "Error", m))
            w.start()
            self._worker = w

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
