"""
Persistent Recovery Emails management panel.
Configured recovery Gmail addresses stay persistently stored and rotate automatically
when users click Get Task in the bot — no need to re-enter them repeatedly.
"""

import csv
import io
import json

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTabWidget,
    QTableWidgetItem, QPushButton, QLabel, QHeaderView, QMessageBox,
    QFileDialog, QDialog, QPlainTextEdit, QAbstractItemView,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont

from api_client import ApiClient
from workers import ApiWorker
from copyable_table import CopyableTable, copy_to_clipboard


class AddRecoveryEmailDialog(QDialog):
    """Dialog to add one or multiple persistent recovery email addresses (one per line)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add Persistent Recovery Email(s)")
        self.setFixedSize(460, 290)
        self.result_entries: list[dict] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        info = QLabel(
            "Enter one or more recovery Gmail addresses (one per line).\n"
            "They are saved persistently and reused automatically for Get Task."
        )
        info.setStyleSheet("color: #a6adc8; font-size: 12px;")
        info.setWordWrap(True)
        layout.addWidget(info)

        self.emails_input = QPlainTextEdit()
        self.emails_input.setPlaceholderText("recovery1@gmail.com\nrecovery2@gmail.com")
        layout.addWidget(self.emails_input)

        btn_row = QHBoxLayout()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        add_btn = QPushButton("Save Recovery Email(s)")
        add_btn.setProperty("cssClass", "primary")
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
            QMessageBox.warning(self, "Invalid", "Please enter at least one valid email address.")
            return
        self.result_entries = entries
        self.accept()


class RecoveryEmailsPanel(QWidget):
    """Persistent Recovery Emails management panel."""

    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self._worker: ApiWorker | None = None
        self._action_worker: ApiWorker | None = None
        self._all_entries: list[dict] = []
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(14)

        # Header
        header = QHBoxLayout()
        title = QLabel("Persistent Recovery Emails")
        title.setProperty("cssClass", "heading")
        f = QFont(); f.setPointSize(18); f.setBold(True); title.setFont(f)
        header.addWidget(title)
        header.addStretch()

        self.copy_all_btn = QPushButton("📋 Copy All Active")
        self.copy_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_all_btn.clicked.connect(self._copy_all_active)
        header.addWidget(self.copy_all_btn)

        self.upload_btn = QPushButton("📁 Upload CSV/JSON/TXT")
        self.upload_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.upload_btn.clicked.connect(self._upload_file)
        header.addWidget(self.upload_btn)

        self.add_btn = QPushButton("➕ Add Email(s)")
        self.add_btn.setProperty("cssClass", "primary")
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.clicked.connect(self._manual_add)
        header.addWidget(self.add_btn)

        self.refresh_btn = QPushButton("⟳  Refresh")
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        # Hint banner
        hint = QLabel(
            "💡 Recovery Gmail addresses stay persistently stored and rotate automatically "
            "when users click Get Task — click any cell or 📋 to copy."
        )
        hint.setStyleSheet(
            "color: #a6adc8; font-size: 12px; padding: 8px 12px; "
            "background-color: rgba(79, 195, 247, 0.08); border-radius: 6px;"
        )
        hint.setWordWrap(True)
        root.addWidget(hint)

        # Statistics
        stats_row = QHBoxLayout()
        stats_row.setSpacing(18)
        self.stat_total = QLabel("Total: —")
        self.stat_total.setStyleSheet("font-weight: 600; color: #4fc3f7;")
        stats_row.addWidget(self.stat_total)

        self.stat_active = QLabel("Active: —")
        self.stat_active.setStyleSheet("font-weight: 600; color: #a6e3a1;")
        stats_row.addWidget(self.stat_active)

        self.stat_paused = QLabel("Paused: —")
        self.stat_paused.setStyleSheet("font-weight: 600; color: #fab387;")
        stats_row.addWidget(self.stat_paused)

        self.stat_uses = QLabel("Total Task Uses: —")
        self.stat_uses.setStyleSheet("font-weight: 600; color: #cba6f7;")
        stats_row.addWidget(self.stat_uses)
        stats_row.addStretch()
        root.addLayout(stats_row)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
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
        root.addWidget(self.tabs)

    def _create_table(self) -> CopyableTable:
        cols = ["ID", "Recovery Email", "Status", "Times Used", "Last Used", "Actions"]
        table = CopyableTable(0, len(cols), skip_copy_columns={5})
        table.setHorizontalHeaderLabels(cols)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSortingEnabled(True)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        return table

    def refresh(self):
        self.refresh_btn.setEnabled(False)
        self.status_label.setText("Loading…")
        self._worker = ApiWorker(self.api.get_recovery_emails)
        self._worker.finished.connect(self._on_loaded)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    def _on_loaded(self, data):
        self.refresh_btn.setEnabled(True)
        if data is None:
            data = []
        if isinstance(data, dict):
            data = data.get("data", data.get("emails", []))
        if not isinstance(data, list):
            data = []

        self._all_entries = data
        active_count = sum(1 for e in data if e.get("is_active", True))
        paused_count = len(data) - active_count
        total_uses = sum(int(e.get("usage_count") or 0) for e in data)

        self.stat_total.setText(f"Total: {len(data)}")
        self.stat_active.setText(f"Active: {active_count}")
        self.stat_paused.setText(f"Paused: {paused_count}")
        self.stat_uses.setText(f"Total Task Uses: {total_uses}")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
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

        self.status_label.setText(f"Showing {len(entries)} recovery email(s)")
        table.setSortingEnabled(False)
        table.setRowCount(0)

        for entry in entries:
            row = table.rowCount()
            table.insertRow(row)

            eid = entry.get("id", "")
            email = str(entry.get("email") or "")
            is_active = bool(entry.get("is_active", True))
            usage_count = int(entry.get("usage_count") or 0)
            last_used = str(entry.get("last_used_at") or "Never")

            vals = [
                str(eid),
                email,
                "Active" if is_active else "Paused",
                str(usage_count),
                last_used,
            ]
            for col, val in enumerate(vals):
                item = QTableWidgetItem(val)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if col == 2:
                    item.setForeground(Qt.GlobalColor.green if is_active else Qt.GlobalColor.yellow)
                table.setItem(row, col, item)

            # Action buttons
            actions_widget = QWidget()
            actions_layout = QHBoxLayout(actions_widget)
            actions_layout.setContentsMargins(4, 2, 4, 2)
            actions_layout.setSpacing(4)

            copy_btn = QPushButton("📋")
            copy_btn.setToolTip("Copy recovery email")
            copy_btn.setFixedSize(32, 28)
            copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            copy_btn.clicked.connect(lambda _, em=email: copy_to_clipboard(em, widget=self, label="Email"))
            actions_layout.addWidget(copy_btn)

            toggle_btn = QPushButton("⏸ Pause" if is_active else "▶ Resume")
            toggle_btn.setToolTip("Pause or resume this recovery email in Get Task rotation")
            toggle_btn.setProperty("cssClass", "warning" if is_active else "success")
            toggle_btn.setFixedHeight(28)
            toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            toggle_btn.clicked.connect(lambda _, i=eid, nxt=not is_active: self._toggle_email(i, nxt))
            actions_layout.addWidget(toggle_btn)

            del_btn = QPushButton("🗑")
            del_btn.setToolTip("Delete recovery email")
            del_btn.setProperty("cssClass", "danger")
            del_btn.setFixedSize(32, 28)
            del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            del_btn.clicked.connect(lambda _, i=eid, em=email: self._delete_email(i, em))
            actions_layout.addWidget(del_btn)

            table.setCellWidget(row, 5, actions_widget)

        table.setSortingEnabled(True)

    def _copy_all_active(self):
        active_emails = [
            str(e.get("email") or "").strip()
            for e in self._all_entries
            if e.get("is_active", True) and e.get("email")
        ]
        if not active_emails:
            QMessageBox.information(self, "Info", "No active recovery emails to copy.")
            return
        copy_to_clipboard("\n".join(active_emails), widget=self, label=f"{len(active_emails)} email(s)")

    def _toggle_email(self, email_id, is_active: bool):
        w = ApiWorker(self.api.toggle_recovery_email, int(email_id), is_active)
        w.finished.connect(lambda _: self.refresh())
        w.error.connect(lambda m: QMessageBox.warning(self, "Error", m))
        w.start()
        self._action_worker = w

    def _delete_email(self, email_id, email: str):
        reply = QMessageBox.warning(
            self, "Confirm Delete",
            f"Permanently delete recovery email '{email}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            w = ApiWorker(self.api.delete_recovery_email, int(email_id))
            w.finished.connect(lambda _: self.refresh())
            w.error.connect(lambda m: QMessageBox.warning(self, "Error", m))
            w.start()
            self._action_worker = w

    def _on_error(self, msg: str):
        self.refresh_btn.setEnabled(True)
        self.status_label.setText(f"Error: {msg}")
        self.status_label.setStyleSheet("color: #f38ba8; font-size: 12px;")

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
                    self, "Success",
                    res.get("message", f"Uploaded {len(entries)} entries.") if isinstance(res, dict) else "Uploaded.",
                ),
                self.refresh(),
            ))
            w.error.connect(lambda m: QMessageBox.warning(self, "Upload Error", m))
            w.start()
            self._action_worker = w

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
                    self, "Success",
                    res.get("message", "Recovery email(s) saved.") if isinstance(res, dict) else "Saved.",
                ),
                self.refresh(),
            ))
            w.error.connect(lambda m: QMessageBox.warning(self, "Error", m))
            w.start()
            self._action_worker = w

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()


GmailPoolPanel = RecoveryEmailsPanel
