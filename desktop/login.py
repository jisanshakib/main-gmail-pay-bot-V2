"""
Login window for the Gmail Bot Admin Panel.
DPI-safe responsive layout with Render health test and Dark/Light theme toggle.
"""

import os
from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QFrame,
)
from PyQt6.QtCore import Qt, QSettings

from api_client import ApiClient
from styles import get_theme_stylesheet
from workers import ApiWorker


class LoginWindow(QWidget):
    """Login form with Render server URL configuration, health test, and theme switch."""

    def __init__(self, api_client: ApiClient):
        super().__init__()
        self.api = api_client
        self._worker: ApiWorker | None = None
        self._health_worker: ApiWorker | None = None
        self.dashboard_window = None
        self._settings = QSettings("GmailBotAdmin", "Desktop")

        self.setWindowTitle("Gmail Bot Admin — Sign In")
        self.setMinimumSize(460, 520)
        self.resize(480, 560)
        self._build_ui()
        self._load_settings()

    # ---------------------------------------------------------------- ui
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(16)

        # Top right theme toggle
        top_row = QHBoxLayout()
        top_row.addStretch()
        self.theme_btn = QPushButton()
        self.theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.theme_btn.setMinimumHeight(32)
        self.theme_btn.clicked.connect(self._toggle_theme)
        self._sync_theme_button()
        top_row.addWidget(self.theme_btn)
        root.addLayout(top_row)

        # Card container
        card = QFrame()
        card.setProperty("cssClass", "surface-card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(28, 28, 28, 28)
        card_layout.setSpacing(14)

        title = QLabel("📧  Gmail Bot Admin")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setProperty("cssClass", "heading")
        card_layout.addWidget(title)

        subtitle = QLabel("Sign in to manage tasks, submissions, recovery emails & payouts")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setProperty("cssClass", "subheading")
        subtitle.setWordWrap(True)
        card_layout.addWidget(subtitle)

        card_layout.addSpacing(8)

        # Server URL + Test button
        lbl_url = QLabel("Render Server URL")
        lbl_url.setStyleSheet("font-weight: 600;")
        card_layout.addWidget(lbl_url)

        url_row = QHBoxLayout()
        url_row.setSpacing(8)
        self.server_input = QLineEdit()
        self.server_input.setPlaceholderText("https://main-gmail-pay-bot-v2.onrender.com")
        self.server_input.setMinimumHeight(36)
        url_row.addWidget(self.server_input, 1)

        self.test_btn = QPushButton("🔌 Test")
        self.test_btn.setToolTip("Verify Render server connectivity (/health)")
        self.test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.test_btn.setMinimumSize(84, 36)
        self.test_btn.clicked.connect(self._test_connection)
        url_row.addWidget(self.test_btn)
        card_layout.addLayout(url_row)

        # Username
        lbl_user = QLabel("Username")
        lbl_user.setStyleSheet("font-weight: 600;")
        card_layout.addWidget(lbl_user)
        self.username_input = QLineEdit()
        self.username_input.setPlaceholderText("Enter username")
        self.username_input.setMinimumHeight(36)
        card_layout.addWidget(self.username_input)

        # Password
        lbl_pass = QLabel("Password")
        lbl_pass.setStyleSheet("font-weight: 600;")
        card_layout.addWidget(lbl_pass)
        self.password_input = QLineEdit()
        self.password_input.setPlaceholderText("Enter password")
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_input.setMinimumHeight(36)
        card_layout.addWidget(self.password_input)

        card_layout.addSpacing(6)

        # Login button
        self.login_btn = QPushButton("Sign In")
        self.login_btn.setProperty("cssClass", "primary")
        self.login_btn.setMinimumHeight(42)
        self.login_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.login_btn.clicked.connect(self._on_login)
        card_layout.addWidget(self.login_btn)

        # Status / error label
        self.error_label = QLabel("")
        self.error_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        card_layout.addWidget(self.error_label)

        root.addWidget(card)
        root.addStretch()

        self.password_input.returnPressed.connect(self._on_login)
        self.username_input.returnPressed.connect(lambda: self.password_input.setFocus())

    # ------------------------------------------------------------ theme
    def _sync_theme_button(self):
        current = str(self._settings.value("theme", "dark") or "dark")
        self.theme_btn.setText("☀️ Light Mode" if current == "dark" else "🌙 Dark Mode")

    def _toggle_theme(self):
        current = str(self._settings.value("theme", "dark") or "dark")
        nxt = "light" if current == "dark" else "dark"
        self._settings.setValue("theme", nxt)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(get_theme_stylesheet(nxt))
        self._sync_theme_button()

    # ------------------------------------------------------------ settings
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

    # ------------------------------------------------------------ health check
    def _test_connection(self):
        server = self.server_input.text().strip()
        if not server:
            self._show_status("Please enter your Render server URL.", is_error=True)
            return

        self.api.set_server_url(server)
        self._save_settings()
        self.test_btn.setEnabled(False)
        self._show_status("Checking Render server…", is_error=False, color="#38bdf8")

        w = ApiWorker(self.api.health_check)
        w.finished.connect(self._on_health_ok)
        w.error.connect(self._on_health_error)
        self._health_worker = w
        w.start()

    def _on_health_ok(self, data):
        self.test_btn.setEnabled(True)
        if isinstance(data, dict) and data.get("status") == "ok":
            self._show_status("✅ Connected to Render server (200 OK)", is_error=False, color="#22c55e")
        else:
            self._show_status("✅ Server reachable.", is_error=False, color="#22c55e")

    def _on_health_error(self, msg: str):
        self.test_btn.setEnabled(True)
        self._show_status(msg, is_error=True)

    # ------------------------------------------------------------ login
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

        w = ApiWorker(self.api.login, username, password)
        w.finished.connect(self._on_login_success)
        w.error.connect(self._on_login_error)
        self._worker = w
        w.start()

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
        clr = color or ("#f43f5e" if is_error else "#22c55e")
        self.error_label.setStyleSheet(f"color: {clr}; font-size: 12px; font-weight: 500; padding-top: 4px;")
        self.error_label.setText(msg)
        self.error_label.show()
