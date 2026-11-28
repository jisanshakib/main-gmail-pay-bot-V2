"""
Submissions review panel — Normal and 2FA queues with zero-clipping action buttons,
one-click copy, stale-response protection, and safe bulk actions.
"""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTabWidget, QTableWidgetItem,
    QPushButton, QComboBox, QLabel, QHeaderView, QMessageBox,
    QFileDialog, QCheckBox, QInputDialog,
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


class SubmissionsPanel(QWidget):
    """Two-tab submissions panel: Normal Queue and 2FA Queue."""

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
        title = QLabel("Submissions")
        title.setProperty("cssClass", "heading")
        header.addWidget(title)
        header.addStretch()

        header.addWidget(QLabel("Status:"))
        self.status_filter = QComboBox()
        self.status_filter.addItems(["All", "Pending", "Approved", "Rejected"])
        self.status_filter.setMinimumHeight(34)
        self.status_filter.currentTextChanged.connect(lambda: self._refresh_active_tab())
        header.addWidget(self.status_filter)

        self.refresh_btn = QPushButton("⟳  Refresh")
        self.refresh_btn.setProperty("cssClass", "primary")
        self.refresh_btn.setMinimumHeight(34)
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self._refresh_active_tab)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        # Bulk actions + Export bar
        actions_row = QHBoxLayout()
        actions_row.setSpacing(10)

        self.select_all_cb = QCheckBox("Select All")
        self.select_all_cb.stateChanged.connect(self._toggle_select_all)
        actions_row.addWidget(self.select_all_cb)

        self.approve_all_btn = QPushButton("✅ Approve Selected")
        self.approve_all_btn.setProperty("cssClass", "success")
        self.approve_all_btn.setMinimumHeight(34)
        self.approve_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.approve_all_btn.clicked.connect(self._bulk_approve)
        actions_row.addWidget(self.approve_all_btn)

        self.reject_all_btn = QPushButton("❌ Reject Selected")
        self.reject_all_btn.setProperty("cssClass", "danger")
        self.reject_all_btn.setMinimumHeight(34)
        self.reject_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reject_all_btn.clicked.connect(self._bulk_reject)
        actions_row.addWidget(self.reject_all_btn)

        actions_row.addStretch()

        self.export_btn = QPushButton("📥 Export CSV")
        self.export_btn.setMinimumHeight(34)
        self.export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_btn.clicked.connect(self._export_csv)
        actions_row.addWidget(self.export_btn)
        root.addLayout(actions_row)

        # Status + one-click copy hint
        status_row = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setProperty("cssClass", "muted")
        status_row.addWidget(self.status_label)
        status_row.addStretch()

        hint = QLabel("💡 Click any cell to copy • Click 📋 in Actions to copy full credentials")
        hint.setProperty("cssClass", "hint")
        status_row.addWidget(hint)
        root.addLayout(status_row)

        # Tabs
        self.tabs = QTabWidget()
        self.normal_table = self._create_table(is_2fa=False)
        self.twofa_table = self._create_table(is_2fa=True)
        self.tabs.addTab(self.normal_table, "Normal Queue")
        self.tabs.addTab(self.twofa_table, "2FA Queue")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self.tabs, 1)

    def _create_table(self, is_2fa: bool) -> CopyableTable:
        cols = ["", "ID", "Telegram ID", "Email", "Password", "Recovery Email"]
        if is_2fa:
            cols.append("Secret Key")
        cols += ["Status", "Submitted At", "Actions"]

        actions_col = len(cols) - 1
        table = CopyableTable(0, len(cols), skip_copy_columns={0, actions_col})
        table.setHorizontalHeaderLabels(cols)
        table.setSortingEnabled(True)

        hdr = table.horizontalHeader()
        # Use Interactive for columns so wide tables scroll cleanly without crushing buttons
        for i in range(len(cols)):
            hdr.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)

        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        table.setColumnWidth(0, 40)
        table.setColumnWidth(1, 64)   # ID
        table.setColumnWidth(2, 120)  # Telegram ID
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)  # Email stretches cleanly
        table.setColumnWidth(4, 130)  # Password
        table.setColumnWidth(5, 185)  # Recovery Email
        if is_2fa:
            table.setColumnWidth(6, 155)  # Secret Key
            table.setColumnWidth(7, 94)   # Status
            table.setColumnWidth(8, 165)  # Submitted At
        else:
            table.setColumnWidth(6, 94)   # Status
            table.setColumnWidth(7, 165)  # Submitted At

        # Fixed wide Actions column so 📋 ✅ ❌ buttons are ALWAYS 100% visible
        hdr.setSectionResizeMode(actions_col, QHeaderView.ResizeMode.Fixed)
        table.setColumnWidth(actions_col, 140)

        def _copy_creds_for_row(row: int) -> str:
            email = table.item(row, 3).text() if table.item(row, 3) else ""
            pwd = table.item(row, 4).text() if table.item(row, 4) else ""
            if is_2fa:
                key = table.item(row, 6).text() if table.item(row, 6) else ""
                return f"{email}:{pwd}:{key}" if key else f"{email}:{pwd}"
            return f"{email}:{pwd}"

        table.set_row_copy_action("📋 Copy Credentials (email:password)", _copy_creds_for_row)
        return table

    def _on_tab_changed(self):
        self.select_all_cb.blockSignals(True)
        self.select_all_cb.setChecked(False)
        self.select_all_cb.blockSignals(False)
        self._refresh_active_tab()

    def _toggle_select_all(self, state: int):
        checked = state == Qt.CheckState.Checked.value
        table = self.twofa_table if self.tabs.currentIndex() == 1 else self.normal_table
        for row in range(table.rowCount()):
            cb_widget = table.cellWidget(row, 0)
            if cb_widget:
                cb = cb_widget.findChild(QCheckBox)
                if cb:
                    cb.setChecked(checked)

    # --------------------------------------------------------------- refresh
    def _refresh_active_tab(self):
        self._req_seq += 1
        req_id = self._req_seq
        is_2fa = self.tabs.currentIndex() == 1
        sub_type = "2fa" if is_2fa else "normal"
        status = self.status_filter.currentText().lower()

        self.refresh_btn.setEnabled(False)
        self.status_label.setText("Loading submissions…")
        self.status_label.setStyleSheet("")

        w = ApiWorker(self.api.get_submissions, sub_type, status)
        w.finished.connect(lambda data, r=req_id, f=is_2fa: self._populate(data, r, f))
        w.error.connect(lambda msg, r=req_id: self._on_error(msg, r))
        w.start()

    def _populate(self, data, req_id: int, is_2fa: bool):
        if req_id != self._req_seq:
            return  # Ignore stale response from an earlier tab/filter
        self.refresh_btn.setEnabled(True)

        table = self.twofa_table if is_2fa else self.normal_table
        table.setSortingEnabled(False)
        table.setRowCount(0)
        self.select_all_cb.blockSignals(True)
        self.select_all_cb.setChecked(False)
        self.select_all_cb.blockSignals(False)

        if data is None:
            data = []
        if isinstance(data, dict):
            data = data.get("submissions", data.get("data", []))
        if not isinstance(data, list):
            data = []

        if not data:
            self.status_label.setText("No submissions found for this filter.")
        else:
            self.status_label.setText(f"Showing {len(data)} submission(s)")
        self.status_label.setStyleSheet("")

        for row_data in data:
            if not isinstance(row_data, dict):
                continue
            row = table.rowCount()
            table.insertRow(row)
            table.setRowHeight(row, CopyableTable.DEFAULT_ROW_HEIGHT)
            col = 0

            # Checkbox
            cb = QCheckBox()
            cb_widget = QWidget()
            cb_widget.setStyleSheet("background: transparent;")
            cb_layout = QHBoxLayout(cb_widget)
            cb_layout.addWidget(cb)
            cb_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cb_layout.setContentsMargins(0, 0, 0, 0)
            table.setCellWidget(row, col, cb_widget)
            col += 1

            # ID (numeric sort)
            sid = row_data.get("id", 0) or 0
            try:
                sid_int = int(sid)
            except (ValueError, TypeError):
                sid_int = 0
            table.setItem(row, col, NumericTableItem(str(sid_int), sid_int))
            col += 1

            # Telegram ID (numeric sort)
            tg_raw = row_data.get("telegram_id", 0) or 0
            try:
                tg_int = int(tg_raw)
            except (ValueError, TypeError):
                tg_int = 0
            table.setItem(row, col, NumericTableItem(str(tg_raw), tg_int))
            col += 1

            email_val = str(row_data.get("email") or "")
            pwd_val = str(row_data.get("password") or "")
            rec_val = str(row_data.get("recovery_email") or "")
            key_val = str(row_data.get("secret_key_2fa") or "")

            for val in (email_val, pwd_val, rec_val):
                item = QTableWidgetItem(val)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if val:
                    item.setToolTip(f"{val}  (click to copy)")
                table.setItem(row, col, item)
                col += 1

            if is_2fa:
                item = QTableWidgetItem(key_val)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if key_val:
                    item.setToolTip(f"{key_val}  (click to copy)")
                table.setItem(row, col, item)
                col += 1

            status_val = str(row_data.get("status") or "pending")
            status_item = QTableWidgetItem(status_val.capitalize())
            status_item.setFlags(status_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            if status_val == "pending":
                status_item.setForeground(Qt.GlobalColor.darkYellow)
            elif status_val == "approved":
                status_item.setForeground(Qt.GlobalColor.darkGreen)
            elif status_val == "rejected":
                status_item.setForeground(Qt.GlobalColor.red)
            table.setItem(row, col, status_item)
            col += 1

            submitted_at = str(row_data.get("submitted_at") or "")
            time_item = QTableWidgetItem(submitted_at)
            time_item.setFlags(time_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            table.setItem(row, col, time_item)
            col += 1

            # Action buttons (never clipped)
            creds_text = f"{email_val}:{pwd_val}:{key_val}" if (is_2fa and key_val) else f"{email_val}:{pwd_val}"
            btns: list[QPushButton] = []

            copy_btn = make_icon_action_btn("📋", "Copy credentials (email:password)", "table-icon")
            copy_btn.clicked.connect(lambda _, txt=creds_text: copy_to_clipboard(txt, widget=self, label="Credentials"))
            btns.append(copy_btn)

            if status_val == "pending":
                approve_btn = make_icon_action_btn("✅", "Approve submission", "table-icon-success")
                approve_btn.clicked.connect(lambda _, s=sid_int, b=approve_btn: self._approve(s, b))
                btns.append(approve_btn)

                reject_btn = make_icon_action_btn("❌", "Reject submission (adds strike)", "table-icon-danger")
                reject_btn.clicked.connect(lambda _, s=sid_int, b=reject_btn: self._reject(s, b))
                btns.append(reject_btn)

            table.setCellWidget(row, col, make_table_cell_widget(btns))

        table.setSortingEnabled(True)

    def _on_error(self, msg: str, req_id: int):
        if req_id != self._req_seq:
            return
        self.refresh_btn.setEnabled(True)
        self.status_label.setText(f"Error: {msg}")
        self.status_label.setStyleSheet("color: #f43f5e; font-size: 12px; font-weight: 500;")

    # ----------------------------------------------------------- actions
    def _approve(self, submission_id: int, btn: QPushButton | None = None):
        if btn:
            btn.setEnabled(False)
        w = ApiWorker(self.api.approve_submission, submission_id)
        w.finished.connect(lambda _: self._refresh_active_tab())
        w.error.connect(lambda m: (
            btn.setEnabled(True) if btn else None,
            QMessageBox.warning(self, "Approve Error", m),
        ))
        w.start()

    def _reject(self, submission_id: int, btn: QPushButton | None = None):
        reason, ok = QInputDialog.getText(
            self,
            "Confirm Rejection",
            f"Reject submission #{submission_id}?\n"
            "This will add a strike and notify the user in Telegram.\n\n"
            "Optional rejection reason / note (leave blank for none):",
        )
        if ok:
            if btn:
                btn.setEnabled(False)
            w = ApiWorker(self.api.reject_submission, submission_id, reason.strip())
            w.finished.connect(lambda _: self._refresh_active_tab())
            w.error.connect(lambda m: (
                btn.setEnabled(True) if btn else None,
                QMessageBox.warning(self, "Reject Error", m),
            ))
            w.start()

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
            QMessageBox.information(self, "No Selection", "Please select at least one submission.")
            return
        reply = QMessageBox.question(
            self, "Bulk Approve",
            f"Approve {len(ids)} selected submission(s)?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._bulk_action(ids, self.api.approve_submission, "approved")

    def _bulk_reject(self):
        ids = self._get_selected_ids()
        if not ids:
            QMessageBox.information(self, "No Selection", "Please select at least one submission.")
            return
        reason, ok = QInputDialog.getText(
            self,
            "Bulk Reject",
            f"Reject {len(ids)} selected submission(s)?\n"
            "Users will receive strikes and Telegram notifications.\n\n"
            "Optional rejection reason / note (leave blank for none):",
        )
        if ok:
            clean_reason = reason.strip()
            self._bulk_action(ids, lambda sid: self.api.reject_submission(sid, clean_reason), "rejected")

    def _bulk_action(self, ids: list[int], action_fn, verb: str):
        self.approve_all_btn.setEnabled(False)
        self.reject_all_btn.setEnabled(False)

        def run_all():
            ok = 0
            errors: list[str] = []
            for sid in ids:
                try:
                    action_fn(sid)
                    ok += 1
                except Exception as exc:
                    errors.append(f"#{sid}: {exc}")
            return {"ok": ok, "errors": errors}

        w = ApiWorker(run_all)
        w.finished.connect(lambda res: self._on_bulk_done(res, verb))
        w.error.connect(lambda m: (
            self.approve_all_btn.setEnabled(True),
            self.reject_all_btn.setEnabled(True),
            QMessageBox.warning(self, "Bulk Action Error", m),
        ))
        w.start()

    def _on_bulk_done(self, res: dict, verb: str):
        self.approve_all_btn.setEnabled(True)
        self.reject_all_btn.setEnabled(True)
        errors = res.get("errors", []) if isinstance(res, dict) else []
        ok = res.get("ok", 0) if isinstance(res, dict) else 0
        if errors:
            QMessageBox.warning(
                self,
                "Partial Completion",
                f"{ok} submission(s) {verb}.\n\nSkipped / Failed:\n" + "\n".join(errors[:8]),
            )
        self._refresh_active_tab()

    def _export_csv(self):
        sub_type = "2fa" if self.tabs.currentIndex() == 1 else "normal"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Submissions", f"submissions_{sub_type}.csv", "CSV Files (*.csv)"
        )
        if not path:
            return
        self.export_btn.setEnabled(False)
        self.status_label.setText("Exporting CSV…")
        w = ApiWorker(self.api.export_submissions, sub_type)
        w.finished.connect(lambda csv_data: self._save_export(path, csv_data))
        w.error.connect(lambda m: (
            self.export_btn.setEnabled(True),
            QMessageBox.warning(self, "Export Error", m),
        ))
        w.start()

    def _save_export(self, path: str, csv_data: str):
        self.export_btn.setEnabled(True)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(csv_data)
            self.status_label.setText(f"✅ Exported to {path}")
            QMessageBox.information(self, "Export Complete", f"Successfully exported to:\n{path}")
        except Exception as e:
            QMessageBox.warning(self, "File Save Error", f"Failed to save file:\n{e}")

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_active_tab()
