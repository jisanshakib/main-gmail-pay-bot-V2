"""
Login window for the Gmail Bot Admin Panel.
"""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QMessageBox, QSpacerItem, QSizePolicy,
)
from PyQt6.QtCore import Qt, QSettings
from PyQt6.QtGui import QFont

from api_client import ApiClient, ApiError
from workers import ApiWorker


class LoginWindow(QWidget):
    """Login form with server URL configuration."""

    def __init__(self, api_client: ApiClient):
        super().__init__()
        self.api = api_client
        self._worker: ApiWorker | None = None
        self.dashboard_window = None  # set after successful login
        self._settings = QSettings("GmailBotAdmin", "Desktop")

        self.setWindowTitle("Gmail Bot Admin — Login")
        self.setFixedSize(420, 500)
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowCloseButtonHint)
        self._build_ui()
        self._load_settings()

    # ---------------------------------------------------------------- ui
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(40, 40, 40, 40)
        root.setSpacing(0)

        # Title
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

        root.addSpacerItem(QSpacerItem(0, 30, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed))

        # Server URL
        lbl_url = QLabel("Server URL")
        lbl_url.setStyleSheet("font-weight: 600; margin-bottom: 4px;")
        root.addWidget(lbl_url)
        self.server_input = QLineEdit()
        self.server_input.setPlaceholderText("https://your-server.com")
        root.addWidget(self.server_input)

        root.addSpacerItem(QSpacerItem(0, 16, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed))

        # Username
        lbl_user = QLabel("Username")
        lbl_user.setStyleSheet("font-weight: 600; margin-bottom: 4px;")
        root.addWidget(lbl_user)
        self.username_input = QLineEdit()
        self.username_input.setPlaceholderText("admin")
        root.addWidget(self.username_input)

        root.addSpacerItem(QSpacerItem(0, 12, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed))

        # Password
        lbl_pass = QLabel("Password")
        lbl_pass.setStyleSheet("font-weight: 600; margin-bottom: 4px;")
        root.addWidget(lbl_pass)
        self.password_input = QLineEdit()
        self.password_input.setPlaceholderText("••••••••")
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        root.addWidget(self.password_input)

        root.addSpacerItem(QSpacerItem(0, 24, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed))

        # Login button
        self.login_btn = QPushButton("Sign In")
        self.login_btn.setProperty("cssClass", "primary")
        self.login_btn.setMinimumHeight(40)
        self.login_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.login_btn.clicked.connect(self._on_login)
        root.addWidget(self.login_btn)

        # Error label
        self.error_label = QLabel("")
        self.error_label.setStyleSheet("color: #f38ba8; font-size: 12px; margin-top: 10px;")
        self.error_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        root.addWidget(self.error_label)

        root.addStretch()

        # Enter key triggers login
        self.password_input.returnPressed.connect(self._on_login)
        self.username_input.returnPressed.connect(lambda: self.password_input.setFocus())

    # ------------------------------------------------------------ settings
    def _load_settings(self):
        url = self._settings.value("server_url", "https://localhost:8000")
        self.server_input.setText(url)

    def _save_settings(self):
        self._settings.setValue("server_url", self.server_input.text().strip())

    # ------------------------------------------------------------ login
    def _on_login(self):
        server = self.server_input.text().strip()
        username = self.username_input.text().strip()
        password = self.password_input.text()

        if not server:
            self._show_error("Please enter a server URL.")
            return
        if not username or not password:
            self._show_error("Please enter username and password.")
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
        # Open dashboard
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
        self._show_error(msg)

    def _set_loading(self, loading: bool):
        self.login_btn.setEnabled(not loading)
        self.login_btn.setText("Signing in…" if loading else "Sign In")
        self.username_input.setEnabled(not loading)
        self.password_input.setEnabled(not loading)
        self.server_input.setEnabled(not loading)

    def _show_error(self, msg: str):
        self.error_label.setText(msg)
        self.error_label.show()
