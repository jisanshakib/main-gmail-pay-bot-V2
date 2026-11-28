"""
Bot Settings panel — organized into clean cards, accessible to all admins and owners,
with minimum withdrawal limit control and one-click copy on text fields.
"""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel,
    QPushButton, QLineEdit, QTextEdit, QDoubleSpinBox, QMessageBox,
    QScrollArea, QFrame,
)
from PyQt6.QtCore import Qt

from api_client import ApiClient
from workers import ApiWorker
from copyable_table import copy_to_clipboard, make_icon_action_btn


BRANDING_SCHEMA = {
    "banner_image_url": ("Banner Image URL", "text"),
    "bot_description":  ("Bot Description", "textarea"),
    "news_channel":     ("News Channel", "text"),
    "support_username": ("Support Username", "text"),
}

FINANCE_SCHEMA = {
    "normal_rate":     ("Normal Task Rate ($)", "number"),
    "two_fa_rate":     ("2FA Task Rate ($)", "number"),
    "ref_bonus":       ("Referral Bonus ($)", "number"),
    "min_withdrawal":  ("Min Withdrawal ($)", "number"),
    "usd_to_bdt_rate": ("USD to BDT Rate (৳ / $1)", "bdt_rate"),
}

SETTINGS_SCHEMA = {**BRANDING_SCHEMA, **FINANCE_SCHEMA}


class SettingsPanel(QWidget):
    """Bot settings editor (unified admin & owner access)."""

    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self._req_seq = 0
        self._widgets: dict[str, QWidget] = {}
        self._original: dict[str, str] = {}
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Header
        header = QHBoxLayout()
        header.setSpacing(10)
        title = QLabel("Bot Settings")
        title.setProperty("cssClass", "heading")
        header.addWidget(title)
        header.addStretch()

        self.save_btn = QPushButton("💾 Save Changes")
        self.save_btn.setProperty("cssClass", "primary")
        self.save_btn.setMinimumHeight(34)
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.clicked.connect(self._save)
        header.addWidget(self.save_btn)

        self.reset_btn = QPushButton("⟳  Reload")
        self.reset_btn.setMinimumHeight(34)
        self.reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_btn.clicked.connect(self.refresh)
        header.addWidget(self.reset_btn)
        root.addLayout(header)

        self.status_label = QLabel("")
        self.status_label.setProperty("cssClass", "muted")
        root.addWidget(self.status_label)

        # Scroll area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        container = QWidget()
        container_layout = QVBoxLayout(container)
        container_layout.setContentsMargins(0, 4, 8, 12)
        container_layout.setSpacing(16)

        container_layout.addWidget(self._build_section_card("Bot Branding & Links", BRANDING_SCHEMA))
        container_layout.addWidget(self._build_section_card("Rates & Withdrawal Limits", FINANCE_SCHEMA))
        container_layout.addStretch()

        scroll.setWidget(container)
        root.addWidget(scroll, 1)

    def _build_section_card(self, section_title: str, schema: dict) -> QFrame:
        card = QFrame()
        card.setProperty("cssClass", "surface-card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 18, 20, 18)
        card_layout.setSpacing(14)

        sec_lbl = QLabel(section_title)
        sec_lbl.setProperty("cssClass", "section-title")
        card_layout.addWidget(sec_lbl)

        form = QFormLayout()
        form.setSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        for key, (label, wtype) in schema.items():
            lbl = QLabel(label + ":")
            lbl.setStyleSheet("font-weight: 600;")

            if wtype == "text":
                field = QLineEdit()
                field.setMinimumSize(320, 34)
                self._widgets[key] = field

                row_w = QWidget()
                row_w.setStyleSheet("background: transparent;")
                row_l = QHBoxLayout(row_w)
                row_l.setContentsMargins(0, 0, 0, 0)
                row_l.setSpacing(8)
                row_l.addWidget(field, 1)

                copy_btn = make_icon_action_btn("📋", f"Copy {label}", "table-icon", width=34, height=34)
                copy_btn.clicked.connect(
                    lambda _, w=field, name=label: copy_to_clipboard(w.text().strip(), widget=self, label=name)
                )
                row_l.addWidget(copy_btn)
                form.addRow(lbl, row_w)

            elif wtype == "textarea":
                field = QTextEdit()
                field.setMinimumHeight(88)
                field.setMaximumHeight(110)
                self._widgets[key] = field

                row_w = QWidget()
                row_w.setStyleSheet("background: transparent;")
                row_l = QHBoxLayout(row_w)
                row_l.setContentsMargins(0, 0, 0, 0)
                row_l.setSpacing(8)
                row_l.addWidget(field, 1)

                copy_btn = make_icon_action_btn("📋", f"Copy {label}", "table-icon", width=34, height=34)
                copy_btn.clicked.connect(
                    lambda _, w=field, name=label: copy_to_clipboard(w.toPlainText().strip(), widget=self, label=name)
                )
                row_l.addWidget(copy_btn, alignment=Qt.AlignmentFlag.AlignTop)
                form.addRow(lbl, row_w)

            elif wtype == "number":
                field = QDoubleSpinBox()
                field.setRange(0.0, 999999.0)
                field.setDecimals(2)
                field.setPrefix("$ ")
                field.setMinimumSize(180, 34)
                field.setMaximumWidth(240)
                self._widgets[key] = field
                form.addRow(lbl, field)

            elif wtype == "bdt_rate":
                field = QDoubleSpinBox()
                field.setRange(1.0, 100000.0)
                field.setDecimals(2)
                field.setPrefix("৳ ")
                field.setValue(125.0)
                field.setToolTip("Bangla Taka (৳) rate per $1 USD shown in the bot wallet & withdrawals")
                field.setMinimumSize(180, 34)
                field.setMaximumWidth(240)
                self._widgets[key] = field
                form.addRow(lbl, field)

        card_layout.addLayout(form)
        return card

    def refresh(self):
        self._req_seq += 1
        req_id = self._req_seq
        self.reset_btn.setEnabled(False)
        self.status_label.setText("Loading settings…")
        self.status_label.setStyleSheet("")

        w = ApiWorker(self.api.get_settings)
        w.finished.connect(lambda data, r=req_id: self._populate(data, r))
        w.error.connect(lambda msg, r=req_id: self._on_error(msg, r))
        w.start()

    def _populate(self, data, req_id: int):
        if req_id != self._req_seq:
            return
        self.reset_btn.setEnabled(True)
        self.status_label.setText("Settings loaded.")
        self.status_label.setStyleSheet("")

        settings_map = {}
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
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
            elif wtype == "bdt_rate":
                try:
                    val_f = float(value)
                    widget.setValue(val_f if val_f > 0 else 125.0)
                except (ValueError, TypeError):
                    widget.setValue(125.0)

        self._original = self._get_current_values()

    def _get_current_values(self) -> dict[str, str]:
        result = {}
        for key, widget in self._widgets.items():
            wtype = SETTINGS_SCHEMA.get(key, ("", "text"))[1]
            if wtype == "text":
                result[key] = widget.text().strip()
            elif wtype == "textarea":
                result[key] = widget.toPlainText().strip()
            elif wtype in ("number", "bdt_rate"):
                result[key] = f"{widget.value():.2f}"
        return result

    def _save(self):
        current = self._get_current_values()
        changed = {k: v for k, v in current.items() if v != self._original.get(k, "")}
        if not changed:
            QMessageBox.information(self, "No Changes", "All settings are already up to date.")
            return

        self.status_label.setText("Saving changes…")
        self.status_label.setStyleSheet("")
        self.save_btn.setEnabled(False)

        def save_all():
            settings_list = [{"key_name": k, "key_value": v} for k, v in changed.items()]
            self.api.update_settings_bulk(settings_list)
            return changed

        w = ApiWorker(save_all)
        w.finished.connect(self._on_saved)
        w.error.connect(self._on_save_error)
        w.start()

    def _on_saved(self, changed: dict):
        self.save_btn.setEnabled(True)
        self.status_label.setText(f"✅ Saved {len(changed)} setting(s) to Supabase.")
        self.status_label.setStyleSheet("color: #22c55e; font-size: 12px; font-weight: 600;")
        self._original.update(changed)

    def _on_save_error(self, msg: str):
        self.save_btn.setEnabled(True)
        QMessageBox.warning(self, "Save Error", msg)
        self.status_label.setText(f"Error: {msg}")
        self.status_label.setStyleSheet("color: #f43f5e; font-size: 12px; font-weight: 500;")

    def _on_error(self, msg: str, req_id: int):
        if req_id != self._req_seq:
            return
        self.reset_btn.setEnabled(True)
        self.status_label.setText(f"Error: {msg}")
        self.status_label.setStyleSheet("color: #f43f5e; font-size: 12px; font-weight: 500;")

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
