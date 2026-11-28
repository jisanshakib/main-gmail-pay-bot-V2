"""
Bot Settings panel — accessible to all admins and owners.
Includes minimum withdrawal limit control and one-click copy on text fields.
"""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel,
    QPushButton, QLineEdit, QTextEdit, QDoubleSpinBox, QMessageBox,
    QScrollArea, QFrame,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont

from api_client import ApiClient
from workers import ApiWorker
from copyable_table import copy_to_clipboard


SETTINGS_SCHEMA = {
    "banner_image_url": ("Banner Image URL", "text"),
    "bot_description":  ("Bot Description", "textarea"),
    "news_channel":     ("News Channel", "text"),
    "support_username": ("Support Username", "text"),
    "normal_rate":      ("Normal Rate ($)", "number"),
    "two_fa_rate":      ("2FA Rate ($)", "number"),
    "ref_bonus":        ("Referral Bonus ($)", "number"),
    "min_withdrawal":   ("Min Withdrawal ($)", "number"),
}


class SettingsPanel(QWidget):
    """Bot settings editor (unified admin & owner access)."""

    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self._worker: ApiWorker | None = None
        self._widgets: dict[str, QWidget] = {}
        self._original: dict[str, str] = {}
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(16)

        header = QHBoxLayout()
        title = QLabel("Bot Settings")
        title.setProperty("cssClass", "heading")
        f = QFont(); f.setPointSize(18); f.setBold(True); title.setFont(f)
        header.addWidget(title)
        header.addStretch()

        self.save_btn = QPushButton("💾 Save Changes")
        self.save_btn.setProperty("cssClass", "primary")
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.clicked.connect(self._save)
        header.addWidget(self.save_btn)

        self.reset_btn = QPushButton("⟳  Reset")
        self.reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_btn.clicked.connect(self.refresh)
        header.addWidget(self.reset_btn)
        root.addLayout(header)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        root.addWidget(self.status_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        form_widget = QWidget()
        self.form_layout = QFormLayout(form_widget)
        self.form_layout.setSpacing(16)
        self.form_layout.setContentsMargins(0, 10, 0, 10)

        for key, (label, wtype) in SETTINGS_SCHEMA.items():
            lbl = QLabel(label)
            lbl.setStyleSheet("font-weight: 600;")

            if wtype == "text":
                field = QLineEdit()
                field.setMinimumWidth(380)
                self._widgets[key] = field

                row_widget = QWidget()
                row_layout = QHBoxLayout(row_widget)
                row_layout.setContentsMargins(0, 0, 0, 0)
                row_layout.setSpacing(6)
                row_layout.addWidget(field)

                copy_btn = QPushButton("📋")
                copy_btn.setToolTip(f"Copy {label}")
                copy_btn.setFixedSize(34, 32)
                copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                copy_btn.clicked.connect(
                    lambda _, w=field, name=label: copy_to_clipboard(w.text().strip(), widget=self, label=name)
                )
                row_layout.addWidget(copy_btn)
                self.form_layout.addRow(lbl, row_widget)

            elif wtype == "textarea":
                field = QTextEdit()
                field.setMaximumHeight(100)
                field.setMinimumWidth(380)
                self._widgets[key] = field

                row_widget = QWidget()
                row_layout = QHBoxLayout(row_widget)
                row_layout.setContentsMargins(0, 0, 0, 0)
                row_layout.setSpacing(6)
                row_layout.addWidget(field)

                copy_btn = QPushButton("📋")
                copy_btn.setToolTip(f"Copy {label}")
                copy_btn.setFixedSize(34, 32)
                copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                copy_btn.clicked.connect(
                    lambda _, w=field, name=label: copy_to_clipboard(w.toPlainText().strip(), widget=self, label=name)
                )
                row_layout.addWidget(copy_btn, alignment=Qt.AlignmentFlag.AlignTop)
                self.form_layout.addRow(lbl, row_widget)

            elif wtype == "number":
                field = QDoubleSpinBox()
                field.setRange(0, 999999)
                field.setDecimals(2)
                field.setPrefix("$ ")
                field.setMinimumWidth(200)
                self._widgets[key] = field
                self.form_layout.addRow(lbl, field)
            else:
                field = QLineEdit()
                self._widgets[key] = field
                self.form_layout.addRow(lbl, field)

        scroll.setWidget(form_widget)
        root.addWidget(scroll)
        root.addStretch()

    def refresh(self):
        self.status_label.setText("Loading settings…")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        self._worker = ApiWorker(self.api.get_settings)
        self._worker.finished.connect(self._populate)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    def _populate(self, data):
        self.status_label.setText("")
        settings_map = {}
        if isinstance(data, list):
            for item in data:
                settings_map[item.get("key_name", "")] = item.get("key_value", "")
        elif isinstance(data, dict):
            settings_map = data

        for key, widget in self._widgets.items():
            value = settings_map.get(key, "")
            wtype = SETTINGS_SCHEMA.get(key, ("", "text"))[1]

            if wtype == "text":
                widget.setText("" if value is None else str(value))
            elif wtype == "textarea":
                widget.setPlainText("" if value is None else str(value))
            elif wtype == "number":
                try:
                    widget.setValue(float(value))
                except (ValueError, TypeError):
                    widget.setValue(0.0)

        self._original = self._get_current_values()

    def _get_current_values(self) -> dict[str, str]:
        result = {}
        for key, widget in self._widgets.items():
            wtype = SETTINGS_SCHEMA.get(key, ("", "text"))[1]
            if wtype == "text":
                result[key] = widget.text().strip()
            elif wtype == "textarea":
                result[key] = widget.toPlainText().strip()
            elif wtype == "number":
                result[key] = f"{widget.value():.2f}"
        return result

    def _save(self):
        current = self._get_current_values()
        changed = {k: v for k, v in current.items() if v != self._original.get(k, "")}
        if not changed:
            QMessageBox.information(self, "Info", "No changes to save.")
            return

        self.status_label.setText("Saving…")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        self.save_btn.setEnabled(False)

        def save_all():
            settings_list = [{"key_name": k, "key_value": v} for k, v in changed.items()]
            self.api.update_settings_bulk(settings_list)
            return changed

        w = ApiWorker(save_all)
        w.finished.connect(self._on_saved)
        w.error.connect(self._on_save_error)
        w.start()
        self._worker = w

    def _on_saved(self, changed: dict):
        self.save_btn.setEnabled(True)
        self.status_label.setText(f"✅ Saved {len(changed)} setting(s).")
        self.status_label.setStyleSheet("color: #a6e3a1; font-size: 12px;")
        self._original.update(changed)

    def _on_save_error(self, msg: str):
        self.save_btn.setEnabled(True)
        QMessageBox.warning(self, "Save Error", msg)
        self.status_label.setText(f"Error: {msg}")
        self.status_label.setStyleSheet("color: #f38ba8; font-size: 12px;")

    def _on_error(self, msg: str):
        self.status_label.setText(f"Error: {msg}")
        self.status_label.setStyleSheet("color: #f38ba8; font-size: 12px;")

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
