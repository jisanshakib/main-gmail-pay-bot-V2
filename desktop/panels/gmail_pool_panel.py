"""
Persistent Recovery Emails management panel.
Configured recovery Gmail addresses stay persistently stored in Supabase and rotate
automatically when users click Get Task — with zero-clipping Action List buttons.
"""

import csv
import io
import json

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTabWidget, QTableWidgetItem,
    QPushButton, QLabel, QHeaderView, QMessageBox, QFileDialog,
    QDialog, QPlainTextEdit, QFrame,
)
from PyQt6.QtCore import Qt

from api_client import ApiClient
from workers import ApiWorker
from copyable_table import (
    CopyableTable,
    NumericTableItem,
    copy_to_clipboard,
    make_icon_action_btn,
    make_text_action_btn,
    make_table_cell_widget,
)


class AddRecoveryEmailDialog(QDialog):
    """DPI-safe dialog to add one or multiple persistent recovery Gmail addresses."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add Persistent Recovery Email(s)")
        self.setMinimumSize(460, 320)
        self.result_entries: list[dict] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)

        info = QLabel(
            "Enter one or more recovery Gmail addresses (one per line or comma-separated).\n"
            "They are stored persistently in Supabase and rotated automatically on Get Task."
        )
        info.setProperty("cssClass", "muted")
        info.setWordWrap(True)
        layout.addWidget(info)

        self.emails_input = QPlainTextEdit()
        self.emails_input.setPlaceholderText("recovery1@gmail.com\nrecovery2@gmail.com")
        self.emails_input.setMinimumHeight(130)
        layout.addWidget(self.emails_input, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setMinimumSize(96, 36)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        add_btn = QPushButton("Save Recovery Email(s)")
        add_btn.setProperty("cssClass", "primary")
        add_btn.setMinimumSize(170, 36)
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.clicked.connect(self._on_add)
        btn_row.addWidget(add_btn)
        layout.addLayout(btn_row)

    def _on_add(self):
        raw = self.emails_input.toPlainText()
        entries = []
        seen = set()
        for line in raw.replace(",", "\n").splitlines():
            email = line.strip().lower()
            if email and "@" in email and email not in seen:
                seen.add(email)
                entries.append({"email": email})
        if not entries:
            QMessageBox.warning(self, "Invalid Input", "Please enter at least one valid email address.")
            return
        self.result_entries = entries
        self.accept()


class RecoveryEmailsPanel(QWidget):
    """Persistent Recovery Emails management panel."""

    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self._req_seq = 0
        self._all_entries: list[dict] = []
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Header
        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel("Persistent Recovery Emails")
        title.setProperty("cssClass", "heading")
        header.addWidget(title)
        header.addStretch()

        self.copy_all_btn = QPushButton("📋 Copy All Active")
        self.copy_all_btn.setMinimumHeight(34)
        self.copy_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_all_btn.clicked.connect(self._copy_all_active)
        header.addWidget(self.copy_all_btn)

        self.upload_btn = QPushButton("📁 Upload File")
        self.upload_btn.setToolTip("Upload CSV, JSON, or TXT file of recovery emails")
        self.upload_btn.setMinimumHeight(34)
        self.upload_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.upload_btn.clicked.connect(self._upload_file)
        header.addWidget(self.upload_btn)

        self.add_btn = QPushButton("➕ Add Email(s)")
        self.add_btn.setProperty("cssClass", "primary")
        self.add_btn.setMinimumHeight(34)
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.clicked.connect(self._manual_add)
        header.addWidget(self.add_btn)

        self.refresh_btn = QPushButton("⟳  Refresh")
        self.refresh_btn.setMinimumHeight(34)
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        # Info banner (theme-aware)
        banner = QFrame()
        banner.setProperty("cssClass", "info-banner")
        banner_layout = QHBoxLayout(banner)
        banner_layout.setContentsMargins(14, 10, 14, 10)
        hint = QLabel(
            "💡 Recovery Gmail addresses stay persistently stored in Supabase and rotate automatically "
            "when users click Get Task — click any cell or 📋 to copy."
        )
        hint.setWordWrap(True)
        banner_layout.addWidget(hint)
        root.addWidget(banner)

        # Stats summary bar
        stats_card = QFrame()
        stats_card.setProperty("cssClass", "surface-card")
        stats_row = QHBoxLayout(stats_card)
        stats_row.setContentsMargins(16, 10, 16, 10)
        stats_row.setSpacing(24)

        self.stat_total = QLabel("Total: —")
        self.stat_total.setStyleSheet("font-weight: 700; color: #38bdf8;")
        stats_row.addWidget(self.stat_total)

        self.stat_active = QLabel("Active: —")
        self.stat_active.setStyleSheet("font-weight: 700; color: #22c55e;")
        stats_row.addWidget(self.stat_active)

        self.stat_paused = QLabel("Paused: —")
        self.stat_paused.setStyleSheet("font-weight: 700; color: #f59e0b;")
        stats_row.addWidget(self.stat_paused)

        self.stat_uses = QLabel("Total Task Uses: —")
        self.stat_uses.setStyleSheet("font-weight: 700; color: #a855f7;")
        stats_row.addWidget(self.stat_uses)
        stats_row.addStretch()
        root.addWidget(stats_card)

        self.status_label = QLabel("")
        self.status_label.setProperty("cssClass", "muted")
        root.addWidget(self.status_label)

        # Tabs: Active / Paused / All
        self.tabs = QTabWidget()
        self.active_table = self._create_table()
        self.paused_table = self._create_table()
        self.all_table = self._create_table()
        self.tabs.addTab(self.active_table, "Active (In Rotation)")
        self.tabs.addTab(self.paused_table, "Paused")
        self.tabs.addTab(self.all_table, "All")
        self.tabs.currentChanged.connect(lambda: self._render_current_tab())
        root.addWidget(self.tabs, 1)

    def _create_table(self) -> CopyableTable:
        cols = ["ID", "Recovery Email", "Status", "Times Used", "Last Used", "Actions"]
        table = CopyableTable(0, len(cols), skip_copy_columns={5})
        table.setHorizontalHeaderLabels(cols)
        table.setSortingEnabled(True)

        hdr = table.horizontalHeader()
        for i in range(len(cols)):
            hdr.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)
        table.setColumnWidth(0, 64)   # ID
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)  # Recovery Email
        table.setColumnWidth(2, 92)   # Status
        table.setColumnWidth(3, 105)  # Times Used
        table.setColumnWidth(4, 175)  # Last Used
        # Fixed generous width so 📋 + ⏸ Pause / ▶ Resume + 🗑 are 100% visible
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        table.setColumnWidth(5, 204)
        return table

    def refresh(self):
        self._req_seq += 1
        req_id = self._req_seq
        self.refresh_btn.setEnabled(False)
        self.status_label.setText("Loading recovery emails…")
        self.status_label.setStyleSheet("")

        w = ApiWorker(self.api.get_recovery_emails)
        w.finished.connect(lambda data, r=req_id: self._on_loaded(data, r))
        w.error.connect(lambda msg, r=req_id: self._on_error(msg, r))
        w.start()

    def _on_loaded(self, data, req_id: int):
        if req_id != self._req_seq:
            return
        self.refresh_btn.setEnabled(True)

        if data is None:
            data = []
        if isinstance(data, dict):
            data = data.get("data", data.get("emails", []))
        if not isinstance(data, list):
            data = []

        self._all_entries = [e for e in data if isinstance(e, dict)]
        active_count = sum(1 for e in self._all_entries if e.get("is_active", True))
        paused_count = len(self._all_entries) - active_count
        total_uses = sum(int(e.get("usage_count") or 0) for e in self._all_entries)

        self.stat_total.setText(f"Total: {len(self._all_entries)}")
        self.stat_active.setText(f"Active: {active_count}")
        self.stat_paused.setText(f"Paused: {paused_count}")
        self.stat_uses.setText(f"Total Task Uses: {total_uses}")
        self.status_label.setStyleSheet("")
        self._render_current_tab()

    def _render_current_tab(self):
        tab_idx = self.tabs.currentIndex()
        if tab_idx == 0:
            entries = [e for e in self._all_entries if e.get("is_active", True)]
            table = self.active_table
        elif tab_idx == 1:
            entries = [e for e in self._all_entries if not e.get("is_active", True)]
            table = self.paused_table
        else:
            entries = list(self._all_entries)
            table = self.all_table

        if not entries:
            self.status_label.setText("No recovery emails in this tab.")
        else:
            self.status_label.setText(f"Showing {len(entries)} recovery email(s)")

        table.setSortingEnabled(False)
        table.setRowCount(0)

        for entry in entries:
            row = table.rowCount()
            table.insertRow(row)
            table.setRowHeight(row, CopyableTable.DEFAULT_ROW_HEIGHT)

            eid = entry.get("id", 0) or 0
            try:
                eid_int = int(eid)
            except (ValueError, TypeError):
                eid_int = 0

            email = str(entry.get("email") or "")
            is_active = bool(entry.get("is_active", True))
            usage_count = int(entry.get("usage_count") or 0)
            last_used = str(entry.get("last_used_at") or "Never")

            table.setItem(row, 0, NumericTableItem(str(eid_int), eid_int))

            email_item = QTableWidgetItem(email)
            email_item.setFlags(email_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            if email:
                email_item.setToolTip(f"{email}  (click to copy)")
            table.setItem(row, 1, email_item)

            status_item = QTableWidgetItem("Active" if is_active else "Paused")
            status_item.setFlags(status_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            status_item.setForeground(Qt.GlobalColor.darkGreen if is_active else Qt.GlobalColor.darkYellow)
            table.setItem(row, 2, status_item)

            table.setItem(row, 3, NumericTableItem(str(usage_count), usage_count))

            last_item = QTableWidgetItem(last_used)
            last_item.setFlags(last_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            table.setItem(row, 4, last_item)

            # Action buttons (zero clipping)
            copy_btn = make_icon_action_btn("📋", "Copy recovery email", "table-icon")
            copy_btn.clicked.connect(lambda _, em=email: copy_to_clipboard(em, widget=self, label="Email"))

            toggle_btn = make_text_action_btn(
                "⏸ Pause" if is_active else "▶ Resume",
                "Pause or resume this recovery email in Get Task rotation",
                "table-btn-warning" if is_active else "table-btn-success",
                min_width=94,
            )
            toggle_btn.clicked.connect(lambda _, i=eid_int, nxt=not is_active, b=toggle_btn: self._toggle_email(i, nxt, b))

            del_btn = make_icon_action_btn("🗑", "Permanently delete recovery email", "table-icon-danger")
            del_btn.clicked.connect(lambda _, i=eid_int, em=email, b=del_btn: self._delete_email(i, em, b))

            table.setCellWidget(row, 5, make_table_cell_widget([copy_btn, toggle_btn, del_btn]))

        table.setSortingEnabled(True)

    def _copy_all_active(self):
        active_emails = [
            str(e.get("email") or "").strip()
            for e in self._all_entries
            if e.get("is_active", True) and e.get("email")
        ]
        if not active_emails:
            QMessageBox.information(self, "Nothing to Copy", "No active recovery emails configured yet.")
            return
        copy_to_clipboard("\n".join(active_emails), widget=self, label=f"{len(active_emails)} email(s)")

    def _toggle_email(self, email_id: int, is_active: bool, btn: QPushButton | None = None):
        if btn:
            btn.setEnabled(False)
        w = ApiWorker(self.api.toggle_recovery_email, email_id, is_active)
        w.finished.connect(lambda _: self.refresh())
        w.error.connect(lambda m: (
            btn.setEnabled(True) if btn else None,
            QMessageBox.warning(self, "Error", m),
        ))
        w.start()

    def _delete_email(self, email_id: int, email: str, btn: QPushButton | None = None):
        reply = QMessageBox.warning(
            self, "Confirm Delete",
            f"Permanently delete recovery email '{email}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            if btn:
                btn.setEnabled(False)
            w = ApiWorker(self.api.delete_recovery_email, email_id)
            w.finished.connect(lambda _: self.refresh())
            w.error.connect(lambda m: (
                btn.setEnabled(True) if btn else None,
                QMessageBox.warning(self, "Error", m),
            ))
            w.start()

    def _on_error(self, msg: str, req_id: int):
        if req_id != self._req_seq:
            return
        self.refresh_btn.setEnabled(True)
        self.status_label.setText(f"Error: {msg}")
        self.status_label.setStyleSheet("color: #f43f5e; font-size: 12px; font-weight: 500;")

    def _upload_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Upload Recovery Emails", "",
            "CSV / JSON / TXT Files (*.csv *.json *.txt);;All Files (*)"
        )
        if not path:
            return
        try:
            entries = self._parse_file(path)
        except Exception as e:
            QMessageBox.warning(self, "Parse Error", f"Could not parse file:\n{e}")
            return

        if not entries:
            QMessageBox.warning(self, "No Emails Found", "No valid email addresses found in the selected file.")
            return

        reply = QMessageBox.question(
            self, "Confirm Upload",
            f"Save {len(entries)} persistent recovery email(s)?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.status_label.setText("Uploading…")
            w = ApiWorker(self.api.upload_recovery_emails, entries)
            w.finished.connect(lambda res: (
                QMessageBox.information(
                    self, "Upload Complete",
                    res.get("message", f"Uploaded {len(entries)} entries.") if isinstance(res, dict) else "Uploaded.",
                ),
                self.refresh(),
            ))
            w.error.connect(lambda m: QMessageBox.warning(self, "Upload Error", m))
            w.start()

    @staticmethod
    def _parse_file(path: str) -> list[dict]:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()

        if path.lower().endswith(".json"):
            data = json.loads(content)
            if isinstance(data, list):
                result = []
                for item in data:
                    if isinstance(item, str) and "@" in item:
                        result.append({"email": item.strip()})
                    elif isinstance(item, dict):
                        em = str(item.get("email") or item.get("recovery_email") or "").strip()
                        if "@" in em:
                            result.append({"email": em})
                return result
            raise ValueError("JSON must be an array of objects or email strings.")

        if path.lower().endswith(".txt"):
            return [
                {"email": line.strip()}
                for line in content.splitlines()
                if "@" in line.strip()
            ]

        entries = []
        reader = csv.DictReader(io.StringIO(content))
        if reader.fieldnames and any(h.strip().lower() in ("email", "recovery_email") for h in reader.fieldnames):
            for row in reader:
                em = (row.get("email") or row.get("recovery_email") or "").strip()
                if "@" in em:
                    entries.append({"email": em})
        else:
            for line in content.splitlines():
                em = line.split(",")[0].strip()
                if "@" in em:
                    entries.append({"email": em})
        return entries

    def _manual_add(self):
        dialog = AddRecoveryEmailDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result_entries:
            w = ApiWorker(self.api.upload_recovery_emails, dialog.result_entries)
            w.finished.connect(lambda res: (
                QMessageBox.information(
                    self, "Saved",
                    res.get("message", "Recovery email(s) saved.") if isinstance(res, dict) else "Saved.",
                ),
                self.refresh(),
            ))
            w.error.connect(lambda m: QMessageBox.warning(self, "Error", m))
            w.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()


GmailPoolPanel = RecoveryEmailsPanel
