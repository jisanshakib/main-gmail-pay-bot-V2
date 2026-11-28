"""
Submissions review panel — Normal and 2FA queues with approve/reject and one-click copy.
"""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTabWidget,
    QTableWidgetItem, QPushButton, QComboBox, QLabel, QHeaderView,
    QMessageBox, QFileDialog, QAbstractItemView, QCheckBox,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont

from api_client import ApiClient
from workers import ApiWorker
from copyable_table import CopyableTable, copy_to_clipboard


class SubmissionsPanel(QWidget):
    """Two-tab submissions panel: Normal Queue and 2FA Queue."""

    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self._worker: ApiWorker | None = None
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(14)

        # Header
        header = QHBoxLayout()
        title = QLabel("Submissions")
        title.setProperty("cssClass", "heading")
        f = QFont(); f.setPointSize(18); f.setBold(True); title.setFont(f)
        header.addWidget(title)
        header.addStretch()

        # Status filter
        header.addWidget(QLabel("Status:"))
        self.status_filter = QComboBox()
        self.status_filter.addItems(["All", "Pending", "Approved", "Rejected"])
        self.status_filter.currentTextChanged.connect(lambda: self._refresh_active_tab())
        header.addWidget(self.status_filter)

        self.refresh_btn = QPushButton("⟳  Refresh")
        self.refresh_btn.setProperty("cssClass", "primary")
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self._refresh_active_tab)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        # Bulk + export
        actions_row = QHBoxLayout()
        actions_row.setSpacing(8)
        self.approve_all_btn = QPushButton("✅ Approve Selected")
        self.approve_all_btn.setProperty("cssClass", "success")
        self.approve_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.approve_all_btn.setMinimumWidth(130)
        self.approve_all_btn.clicked.connect(self._bulk_approve)
        actions_row.addWidget(self.approve_all_btn)

        self.reject_all_btn = QPushButton("❌ Reject Selected")
        self.reject_all_btn.setProperty("cssClass", "danger")
        self.reject_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reject_all_btn.setMinimumWidth(120)
        self.reject_all_btn.clicked.connect(self._bulk_reject)
        actions_row.addWidget(self.reject_all_btn)

        actions_row.addStretch()

        self.export_btn = QPushButton("📥 Export CSV")
        self.export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_btn.clicked.connect(self._export_csv)
        actions_row.addWidget(self.export_btn)
        root.addLayout(actions_row)

        # Status + one-click copy hint
        status_row = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        status_row.addWidget(self.status_label)
        status_row.addStretch()

        hint = QLabel("💡 Click any cell to copy • Click 📋 to copy full credentials")
        hint.setStyleSheet("color: #7f849c; font-size: 11px;")
        status_row.addWidget(hint)
        root.addLayout(status_row)

        # Tabs
        self.tabs = QTabWidget()
        self.normal_table = self._create_table(is_2fa=False)
        self.twofa_table = self._create_table(is_2fa=True)
        self.tabs.addTab(self.normal_table, "Normal Queue")
        self.tabs.addTab(self.twofa_table, "2FA Queue")
        self.tabs.currentChanged.connect(lambda: self._refresh_active_tab())
        root.addWidget(self.tabs)

    def _create_table(self, is_2fa: bool) -> CopyableTable:
        cols = ["", "ID", "Telegram ID", "Email", "Password", "Recovery Email"]
        if is_2fa:
            cols.append("Secret Key")
        cols += ["Status", "Submitted At", "Actions"]

        actions_col = len(cols) - 1
        table = CopyableTable(0, len(cols), skip_copy_columns={0, actions_col})
        table.setHorizontalHeaderLabels(cols)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSortingEnabled(True)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        table.setColumnWidth(0, 32)
        table.horizontalHeader().setSectionResizeMode(actions_col, QHeaderView.ResizeMode.ResizeToContents)

        def _copy_creds_for_row(row: int) -> str:
            email = table.item(row, 3).text() if table.item(row, 3) else ""
            pwd = table.item(row, 4).text() if table.item(row, 4) else ""
            if is_2fa:
                key = table.item(row, 6).text() if table.item(row, 6) else ""
                return f"{email}:{pwd}:{key}" if key else f"{email}:{pwd}"
            return f"{email}:{pwd}"

        table.set_row_copy_action("📋 Copy Credentials (email:password)", _copy_creds_for_row)
        return table

    # --------------------------------------------------------------- refresh
    def _refresh_active_tab(self):
        sub_type = "2fa" if self.tabs.currentIndex() == 1 else "normal"
        status = self.status_filter.currentText().lower()
        self.refresh_btn.setEnabled(False)
        self.status_label.setText("Loading…")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        self._worker = ApiWorker(self.api.get_submissions, sub_type, status)
        self._worker.finished.connect(self._populate)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    def _populate(self, data):
        self.refresh_btn.setEnabled(True)
        is_2fa = self.tabs.currentIndex() == 1
        table = self.twofa_table if is_2fa else self.normal_table
        table.setSortingEnabled(False)
        table.setRowCount(0)

        if data is None:
            data = []
        if isinstance(data, dict):
            data = data.get("submissions", data.get("data", []))
        if not isinstance(data, list):
            data = []

        self.status_label.setText(f"{len(data)} submission(s)")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")

        for row_data in data:
            if not isinstance(row_data, dict):
                continue
            row = table.rowCount()
            table.insertRow(row)
            col = 0

            # Checkbox
            cb = QCheckBox()
            cb_widget = QWidget()
            cb_layout = QHBoxLayout(cb_widget)
            cb_layout.addWidget(cb)
            cb_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cb_layout.setContentsMargins(0, 0, 0, 0)
            table.setCellWidget(row, col, cb_widget)
            col += 1

            # Data columns (null-safe)
            sid = row_data.get("id", "")
            email_val = str(row_data.get("email") or "")
            pwd_val = str(row_data.get("password") or "")
            rec_val = str(row_data.get("recovery_email") or "")
            key_val = str(row_data.get("secret_key_2fa") or "")

            for val in [
                "" if sid is None else str(sid),
                str(row_data.get("telegram_id") or ""),
                email_val,
                pwd_val,
                rec_val,
            ]:
                item = QTableWidgetItem(val)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                table.setItem(row, col, item)
                col += 1

            if is_2fa:
                item = QTableWidgetItem(key_val)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                table.setItem(row, col, item)
                col += 1

            status_val = str(row_data.get("status") or "pending")
            status_item = QTableWidgetItem(status_val)
            status_item.setFlags(status_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            if status_val == "pending":
                status_item.setForeground(Qt.GlobalColor.yellow)
            elif status_val == "approved":
                status_item.setForeground(Qt.GlobalColor.green)
            elif status_val == "rejected":
                status_item.setForeground(Qt.GlobalColor.red)
            table.setItem(row, col, status_item)
            col += 1

            submitted_at = str(row_data.get("submitted_at") or "")
            item = QTableWidgetItem(submitted_at)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            table.setItem(row, col, item)
            col += 1

            # Action buttons (always include one-click copy credentials!)
            actions_widget = QWidget()
            actions_layout = QHBoxLayout(actions_widget)
            actions_layout.setContentsMargins(4, 2, 4, 2)
            actions_layout.setSpacing(4)

            creds_text = f"{email_val}:{pwd_val}:{key_val}" if (is_2fa and key_val) else f"{email_val}:{pwd_val}"
            copy_btn = QPushButton("📋")
            copy_btn.setToolTip("Copy credentials (email:password)")
            copy_btn.setFixedSize(32, 28)
            copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            copy_btn.clicked.connect(lambda _, txt=creds_text: copy_to_clipboard(txt, widget=self, label="Credentials"))
            actions_layout.addWidget(copy_btn)

            if status_val == "pending":
                approve_btn = QPushButton("✅")
                approve_btn.setToolTip("Approve")
                approve_btn.setProperty("cssClass", "success")
                approve_btn.setFixedSize(32, 28)
                approve_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                approve_btn.clicked.connect(lambda _, s=sid: self._approve(s))
                actions_layout.addWidget(approve_btn)

                reject_btn = QPushButton("❌")
                reject_btn.setToolTip("Reject")
                reject_btn.setProperty("cssClass", "danger")
                reject_btn.setFixedSize(32, 28)
                reject_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                reject_btn.clicked.connect(lambda _, s=sid: self._reject(s))
                actions_layout.addWidget(reject_btn)

            table.setCellWidget(row, col, actions_widget)

        table.setSortingEnabled(True)

    def _on_error(self, msg: str):
        self.refresh_btn.setEnabled(True)
        self.status_label.setText(f"Error: {msg}")
        self.status_label.setStyleSheet("color: #f38ba8; font-size: 12px;")

    # ----------------------------------------------------------- actions
    def _approve(self, submission_id):
        w = ApiWorker(self.api.approve_submission, int(submission_id))
        w.finished.connect(lambda _: self._refresh_active_tab())
        w.error.connect(lambda m: QMessageBox.warning(self, "Error", m))
        w.start()
        self._worker = w

    def _reject(self, submission_id):
        reply = QMessageBox.question(
            self, "Confirm Rejection",
            f"Reject submission #{submission_id}? This will add a strike to the user.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            w = ApiWorker(self.api.reject_submission, int(submission_id))
            w.finished.connect(lambda _: self._refresh_active_tab())
            w.error.connect(lambda m: QMessageBox.warning(self, "Error", m))
            w.start()
            self._worker = w

    def _get_selected_ids(self) -> list[int]:
        table = self.twofa_table if self.tabs.currentIndex() == 1 else self.normal_table
        ids = []
        for row in range(table.rowCount()):
            cb_widget = table.cellWidget(row, 0)
            if cb_widget:
                cb = cb_widget.findChild(QCheckBox)
                if cb and cb.isChecked():
                    id_item = table.item(row, 1)
                    if id_item and id_item.text().isdigit():
                        ids.append(int(id_item.text()))
        return ids

    def _bulk_approve(self):
        ids = self._get_selected_ids()
        if not ids:
            QMessageBox.information(self, "Info", "No submissions selected.")
            return
        reply = QMessageBox.question(
            self, "Bulk Approve",
            f"Approve {len(ids)} selected submissions?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._bulk_action(ids, self.api.approve_submission)

    def _bulk_reject(self):
        ids = self._get_selected_ids()
        if not ids:
            QMessageBox.information(self, "Info", "No submissions selected.")
            return
        reply = QMessageBox.question(
            self, "Bulk Reject",
            f"Reject {len(ids)} selected submissions? This will add strikes.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._bulk_action(ids, self.api.reject_submission)

    def _bulk_action(self, ids: list[int], action_fn):
        def run_all():
            results = []
            for sid in ids:
                results.append(action_fn(sid))
            return results
        w = ApiWorker(run_all)
        w.finished.connect(lambda _: self._refresh_active_tab())
        w.error.connect(lambda m: QMessageBox.warning(self, "Error", m))
        w.start()
        self._worker = w

    def _export_csv(self):
        sub_type = "2fa" if self.tabs.currentIndex() == 1 else "normal"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Submissions", f"submissions_{sub_type}.csv", "CSV Files (*.csv)"
        )
        if not path:
            return
        self.status_label.setText("Exporting…")
        w = ApiWorker(self.api.export_submissions, sub_type)
        w.finished.connect(lambda csv_data: self._save_export(path, csv_data))
        w.error.connect(lambda m: QMessageBox.warning(self, "Export Error", m))
        w.start()
        self._worker = w

    def _save_export(self, path: str, csv_data: str):
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(csv_data)
            self.status_label.setText(f"Exported to {path}")
            QMessageBox.information(self, "Export", f"Successfully exported to:\n{path}")
        except Exception as e:
            QMessageBox.warning(self, "Error", f"Failed to save: {e}")

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_active_tab()
