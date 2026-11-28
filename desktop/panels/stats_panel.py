"""
Stats overview panel — dashboard cards with auto-refresh and one-click copy.
"""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QFrame,
    QPushButton,
)
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont

from api_client import ApiClient
from workers import ApiWorker
from styles import CARD_COLORS
from copyable_table import copy_to_clipboard


class StatCard(QFrame):
    """Single stat card widget (click to copy value)."""

    def __init__(self, title: str, value: str = "—", color: str = "#4fc3f7"):
        super().__init__()
        self._title = title
        self.setObjectName("stat-card")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to copy stat value")
        self.setStyleSheet(f"""
            QFrame#stat-card {{
                background-color: #181825;
                border: 1px solid #313244;
                border-radius: 10px;
                border-top: 3px solid {color};
                padding: 0;
            }}
        """)
        self.setMinimumSize(180, 110)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(6)

        self.value_label = QLabel(value)
        self.value_label.setProperty("cssClass", "card-value")
        vf = QFont()
        vf.setPointSize(26)
        vf.setBold(True)
        self.value_label.setFont(vf)
        layout.addWidget(self.value_label)

        self.title_label = QLabel(title.upper())
        self.title_label.setProperty("cssClass", "card-label")
        tf = QFont()
        tf.setPointSize(9)
        tf.setBold(True)
        self.title_label.setFont(tf)
        self.title_label.setStyleSheet(f"color: {color};")
        layout.addWidget(self.title_label)

    def set_value(self, v: str):
        self.value_label.setText(v)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            val = self.value_label.text().strip()
            if val and val != "—":
                copy_to_clipboard(val, widget=self, global_pos=event.globalPosition().toPoint(), label=self._title)


class StatsPanel(QWidget):
    """Dashboard statistics overview with auto-refresh."""

    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self._worker: ApiWorker | None = None
        self._build_ui()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(30_000)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(20)

        header = QHBoxLayout()
        title = QLabel("Dashboard Overview")
        title.setProperty("cssClass", "heading")
        f = QFont()
        f.setPointSize(18)
        f.setBold(True)
        title.setFont(f)
        header.addWidget(title)
        header.addStretch()

        self.refresh_btn = QPushButton("⟳  Refresh")
        self.refresh_btn.setProperty("cssClass", "primary")
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        root.addWidget(self.status_label)

        grid = QGridLayout()
        grid.setSpacing(16)

        colors = list(CARD_COLORS.values())
        self.cards = {
            "total_users":        StatCard("Total Users",           "—", colors[0]),
            "pending_normal":     StatCard("Pending Normal",        "—", colors[1]),
            "pending_2fa":        StatCard("Pending 2FA",           "—", colors[2]),
            "pending_withdrawals":StatCard("Pending Withdrawals",   "—", colors[3]),
            "recovery_total":     StatCard("Recovery Emails Total", "—", colors[4]),
            "recovery_available": StatCard("Active Recovery Emails","—", colors[5]),
        }

        positions = [(0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2)]
        for (key, card), (r, c) in zip(self.cards.items(), positions):
            grid.addWidget(card, r, c)

        root.addLayout(grid)
        root.addStretch()

    def refresh(self):
        self.refresh_btn.setEnabled(False)
        self.status_label.setText("Loading…")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        self._worker = ApiWorker(self.api.get_dashboard_stats)
        self._worker.finished.connect(self._on_data)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    def _on_data(self, data: dict):
        self.refresh_btn.setEnabled(True)
        self.status_label.setText("")
        if not data or not isinstance(data, dict):
            self.status_label.setText("No data received.")
            return
        fallback_keys = {
            "total_users": ["total_users"],
            "pending_normal": ["pending_normal", "pending_submissions"],
            "pending_2fa": ["pending_2fa"],
            "pending_withdrawals": ["pending_withdrawals"],
            "recovery_total": ["recovery_total", "pool_size"],
            "recovery_available": ["recovery_available", "pool_available"],
        }
        for key, candidates in fallback_keys.items():
            val = None
            for cand in candidates:
                if data.get(cand) is not None:
                    val = data[cand]
                    break
            self.cards[key].set_value(str(val) if val is not None else "0")

    def _on_error(self, msg: str):
        self.refresh_btn.setEnabled(True)
        self.status_label.setText(f"Error: {msg}")
        self.status_label.setStyleSheet("color: #f38ba8; font-size: 12px;")

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
