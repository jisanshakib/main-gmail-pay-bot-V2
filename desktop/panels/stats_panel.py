"""
Stats overview panel — modern theme-aware dashboard cards with auto-refresh and one-click copy.
"""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QFrame,
    QPushButton,
)
from PyQt6.QtCore import Qt, QTimer

from api_client import ApiClient
from workers import ApiWorker
from styles import CARD_COLORS
from copyable_table import copy_to_clipboard


class StatCard(QFrame):
    """Single theme-aware stat card widget (click to copy value)."""

    def __init__(self, title: str, value: str = "—", color: str = "#38bdf8"):
        super().__init__()
        self._title = title
        self.setProperty("cssClass", "surface-card")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to copy value")
        self.setMinimumSize(200, 118)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Colored top accent strip (keeps card background fully theme-driven!)
        accent = QFrame()
        accent.setFixedHeight(4)
        accent.setStyleSheet(
            f"background-color: {color}; border-top-left-radius: 10px; border-top-right-radius: 10px; border: none;"
        )
        outer.addWidget(accent)

        body = QVBoxLayout()
        body.setContentsMargins(20, 16, 20, 18)
        body.setSpacing(6)

        self.value_label = QLabel(value)
        self.value_label.setProperty("cssClass", "card-value")
        body.addWidget(self.value_label)

        self.title_label = QLabel(title.upper())
        self.title_label.setProperty("cssClass", "card-label")
        self.title_label.setStyleSheet(f"color: {color};")
        body.addWidget(self.title_label)

        outer.addLayout(body)

    def set_value(self, v: str):
        self.value_label.setText(v)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            val = self.value_label.text().strip()
            if val and val != "—":
                copy_to_clipboard(val, widget=self, global_pos=event.globalPosition().toPoint(), label=self._title)


class StatsPanel(QWidget):
    """Dashboard statistics overview with visibility-aware auto-refresh."""

    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self._loading = False
        self._build_ui()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._auto_refresh)
        self._timer.start(30_000)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(18)

        header = QHBoxLayout()
        header.setSpacing(10)
        title = QLabel("Dashboard Overview")
        title.setProperty("cssClass", "heading")
        header.addWidget(title)
        header.addStretch()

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

        hint = QLabel("💡 Click any card to copy its metric • Auto-refreshes every 30s")
        hint.setProperty("cssClass", "hint")
        status_row.addWidget(hint)
        root.addLayout(status_row)

        grid = QGridLayout()
        grid.setSpacing(16)

        colors = list(CARD_COLORS.values())
        self.cards = {
            "total_users":         StatCard("Total Users",            "—", colors[0]),
            "pending_normal":      StatCard("Pending Normal",         "—", colors[1]),
            "pending_2fa":         StatCard("Pending 2FA",            "—", colors[2]),
            "pending_withdrawals": StatCard("Pending Withdrawals",    "—", colors[3]),
            "recovery_total":      StatCard("Recovery Emails Total",  "—", colors[4]),
            "recovery_available":  StatCard("Active Recovery Emails", "—", colors[5]),
        }

        positions = [(0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2)]
        for (key, card), (r, c) in zip(self.cards.items(), positions):
            grid.addWidget(card, r, c)

        root.addLayout(grid)
        root.addStretch()

    def _auto_refresh(self):
        if self.isVisible() and not self._loading:
            self.refresh()

    def refresh(self):
        if self._loading:
            return
        self._loading = True
        self.refresh_btn.setEnabled(False)
        self.status_label.setText("Loading live statistics…")
        self.status_label.setStyleSheet("")

        w = ApiWorker(self.api.get_dashboard_stats)
        w.finished.connect(self._on_data)
        w.error.connect(self._on_error)
        w.start()

    def _on_data(self, data: dict):
        self._loading = False
        self.refresh_btn.setEnabled(True)
        self.status_label.setText("Up to date.")
        self.status_label.setStyleSheet("")
        if not data or not isinstance(data, dict):
            self.status_label.setText("No data received.")
            return

        fallback_keys = {
            "total_users":         ["total_users"],
            "pending_normal":      ["pending_normal", "pending_submissions"],
            "pending_2fa":         ["pending_2fa"],
            "pending_withdrawals": ["pending_withdrawals"],
            "recovery_total":      ["recovery_total", "pool_size"],
            "recovery_available":  ["recovery_available", "pool_available"],
        }
        for key, candidates in fallback_keys.items():
            val = None
            for cand in candidates:
                if data.get(cand) is not None:
                    val = data[cand]
                    break
            self.cards[key].set_value(str(val) if val is not None else "0")

    def _on_error(self, msg: str):
        self._loading = False
        self.refresh_btn.setEnabled(True)
        self.status_label.setText(f"Error: {msg}")
        self.status_label.setStyleSheet("color: #f43f5e; font-size: 12px; font-weight: 500;")

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
