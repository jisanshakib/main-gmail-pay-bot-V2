"""
Login window for the Gmail Bot Admin Panel.
Connects to the Render backend API (backed by Supabase PostgreSQL).
"""

import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QSpacerItem, QSizePolicy,
)
from PyQt6.QtCore import Qt, QSettings
from PyQt6.QtGui import QFont

from api_client import ApiClient
from workers import ApiWorker


class LoginWindow(QWidget):
    """Login form with Render server URL configuration and connection test."""

    def __init__(self, api_client: ApiClient):
        super().__init__()
        self.api = api_client
        self._worker: ApiWorker | None = None
        self._health_worker: ApiWorker | None = None
        self.dashboard_window = None
        self._settings = QSettings("GmailBotAdmin", "Desktop")

        self.setWindowTitle("Gmail Bot Admin — Login")
        self.setFixedSize(440, 530)
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowCloseButtonHint)
        self._build_ui()
        self._load_settings()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(40, 36, 40, 36)
        root.setSpacing(0)

        title = QLabel("Gmail Bot Admin")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setProperty("cssClass", "heading")
        f = QFont()
        f.setPointSize(20)
        f.setBold(True)
        title.setFont(f)
        root.addWidget(title)

        subtitle = QLabel("Sign in to the admin dashboard")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setProperty("cssClass", "subheading")
        root.addWidget(subtitle)

        root.addSpacerItem(QSpacerItem(0, 26, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed))

        lbl_url = QLabel("Render Server URL")
        lbl_url.setStyleSheet("font-weight: 600; margin-bottom: 4px;")
        root.addWidget(lbl_url)

        url_row = QHBoxLayout()
        url_row.setSpacing(6)
        self.server_input = QLineEdit()
        self.server_input.setPlaceholderText("https://your-service.onrender.com")
        url_row.addWidget(self.server_input)

        self.test_btn = QPushButton("🔌 Test")
        self.test_btn.setToolTip("Check Render API & Supabase DB health (/health)")
        self.test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.test_btn.clicked.connect(self._test_connection)
        url_row.addWidget(self.test_btn)
        root.addLayout(url_row)

        root.addSpacerItem(QSpacerItem(0, 14, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed))

        lbl_user = QLabel("Username")
        lbl_user.setStyleSheet("font-weight: 600; margin-bottom: 4px;")
        root.addWidget(lbl_user)
        self.username_input = QLineEdit()
        self.username_input.setPlaceholderText("admin")
        root.addWidget(self.username_input)

        root.addSpacerItem(QSpacerItem(0, 12, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed))

        lbl_pass = QLabel("Password")
        lbl_pass.setStyleSheet("font-weight: 600; margin-bottom: 4px;")
        root.addWidget(lbl_pass)
        self.password_input = QLineEdit()
        self.password_input.setPlaceholderText("••••••••")
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        root.addWidget(self.password_input)

        root.addSpacerItem(QSpacerItem(0, 22, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed))

        self.login_btn = QPushButton("Sign In")
        self.login_btn.setProperty("cssClass", "primary")
        self.login_btn.setMinimumHeight(40)
        self.login_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.login_btn.clicked.connect(self._on_login)
        root.addWidget(self.login_btn)

        self.error_label = QLabel("")
        self.error_label.setStyleSheet("color: #f38ba8; font-size: 12px; margin-top: 10px;")
        self.error_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        root.addWidget(self.error_label)

        root.addStretch()

        self.password_input.returnPressed.connect(self._on_login)
        self.username_input.returnPressed.connect(lambda: self.password_input.setFocus())

    def _load_settings(self):
        env_url = (os.environ.get("SERVER_URL") or os.environ.get("RENDER_API_URL") or "").strip()
        saved_url = str(self._settings.value("server_url", "") or "").strip()

        if env_url:
            url = env_url
        elif saved_url and "railway.app" not in saved_url.lower():
            url = saved_url
        else:
            url = self.api.server_url

        self.server_input.setText(url)

    def _save_settings(self):
        self._settings.setValue("server_url", self.server_input.text().strip())

    def _test_connection(self):
        server = self.server_input.text().strip()
        if not server:
            self._show_status("Please enter your Render server URL.", is_error=True)
            return

        self.api.set_server_url(server)
        self._save_settings()
        self.test_btn.setEnabled(False)
        self._show_status("Checking Render server & Supabase DB…", is_error=False, color="#a6adc8")

        self._health_worker = ApiWorker(self.api.health_check)
        self._health_worker.finished.connect(self._on_health_ok)
        self._health_worker.error.connect(self._on_health_error)
        self._health_worker.start()

    def _on_health_ok(self, data):
        self.test_btn.setEnabled(True)
        if isinstance(data, dict) and data.get("status") == "ok":
            db_ok = data.get("database", "ok")
            bot_mode = data.get("bot", "unknown")
            self._show_status(
                f"✅ Connected! DB: {db_ok} • Bot: {bot_mode}",
                is_error=False,
                color="#a6e3a1",
            )
        else:
            self._show_status("✅ Server reachable.", is_error=False, color="#a6e3a1")

    def _on_health_error(self, msg: str):
        self.test_btn.setEnabled(True)
        self._show_status(msg, is_error=True)

    def _on_login(self):
        server = self.server_input.text().strip()
        username = self.username_input.text().strip()
        password = self.password_input.text()

        if not server:
            self._show_status("Please enter a server URL.", is_error=True)
            return
        if not username or not password:
            self._show_status("Please enter username and password.", is_error=True)
            return

        self.api.set_server_url(server)
        self._save_settings()
        self._set_loading(True)
        self.error_label.hide()

        self._worker = ApiWorker(self.api.login, username, password)
        self._worker.finished.connect(self._on_login_success)
        self._worker.error.connect(self._on_login_error)
        self._worker.start()

    def _on_login_success(self, data: dict):
        self._set_loading(False)
        from dashboard import DashboardWindow
        role = data.get("role", "admin")
        username = data.get("username", self.username_input.text().strip())
        admin_id = data.get("id")
        self.dashboard_window = DashboardWindow(
            self.api, username, role, login_window=self, current_admin_id=admin_id
        )
        self.dashboard_window.show()
        self.hide()

    def _on_login_error(self, msg: str):
        self._set_loading(False)
        self._show_status(msg, is_error=True)

    def _set_loading(self, loading: bool):
        self.login_btn.setEnabled(not loading)
        self.test_btn.setEnabled(not loading)
        self.login_btn.setText("Signing in…" if loading else "Sign In")
        self.username_input.setEnabled(not loading)
        self.password_input.setEnabled(not loading)
        self.server_input.setEnabled(not loading)

    def _show_status(self, msg: str, is_error: bool = True, color: str | None = None):
        clr = color or ("#f38ba8" if is_error else "#a6e3a1")
        self.error_label.setStyleSheet(f"color: {clr}; font-size: 12px; margin-top: 10px;")
        self.error_label.setText(msg)
        self.error_label.show()
