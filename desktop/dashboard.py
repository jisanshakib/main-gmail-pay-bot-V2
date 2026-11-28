"""
Main Dashboard window — sidebar navigation + stacked panels.
Admins and Owners have unified full access to all operational panels.
"""

from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QStackedWidget, QSizePolicy, QStatusBar,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont

from api_client import ApiClient
from panels.stats_panel import StatsPanel
from panels.submissions_panel import SubmissionsPanel
from panels.users_panel import UsersPanel
from panels.gmail_pool_panel import RecoveryEmailsPanel
from panels.withdrawals_panel import WithdrawalsPanel
from panels.settings_panel import SettingsPanel
from panels.admin_panel import AdminPanel


class SidebarButton(QPushButton):
    """Styled sidebar navigation button."""

    def __init__(self, icon: str, text: str, parent=None):
        super().__init__(f"  {icon}   {text}", parent)
        self.setObjectName("sidebar-btn")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setCheckable(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(44)
        f = QFont()
        f.setPointSize(12)
        self.setFont(f)

    def set_active(self, active: bool):
        self.setProperty("active", "true" if active else "false")
        self.style().unpolish(self)
        self.style().polish(self)


class DashboardWindow(QMainWindow):
    """Main admin dashboard with sidebar navigation (unified admin/owner permissions)."""

    def __init__(
        self,
        api: ApiClient,
        username: str,
        role: str,
        login_window=None,
        current_admin_id: int | None = None,
    ):
        super().__init__()
        self.api = api
        self.username = username
        self.role = role
        self.login_window = login_window
        self.current_admin_id = current_admin_id

        self.setWindowTitle("Gmail Bot Admin Panel")
        self.setMinimumSize(1000, 650)
        self.resize(1400, 850)

        self._sidebar_buttons: list[tuple[SidebarButton, str]] = []
        self._build_ui()
        self._select_nav(0)

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ---- Top bar ----
        topbar = QWidget()
        topbar.setObjectName("topbar")
        topbar.setFixedHeight(52)
        topbar_layout = QHBoxLayout(topbar)
        topbar_layout.setContentsMargins(20, 0, 20, 0)

        app_title = QLabel("📧  Gmail Bot Admin")
        app_title.setStyleSheet("font-size: 15px; font-weight: 700; color: #4fc3f7;")
        topbar_layout.addWidget(app_title)
        topbar_layout.addStretch()

        role_badge = QLabel(f"{'👑' if self.role == 'owner' else '🛡️'} {self.role.upper()}")
        role_badge.setStyleSheet(
            f"color: {'#f9e2af' if self.role == 'owner' else '#4fc3f7'}; "
            "font-weight: 600; font-size: 11px; padding: 3px 10px; "
            "border-radius: 10px; background-color: rgba(255,255,255,0.06);"
        )
        topbar_layout.addWidget(role_badge)

        user_label = QLabel(f"  Logged in as  {self.username}")
        user_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        topbar_layout.addWidget(user_label)

        logout_btn = QPushButton("Logout")
        logout_btn.setProperty("cssClass", "danger")
        logout_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        logout_btn.setFixedHeight(30)
        logout_btn.clicked.connect(self._logout)
        topbar_layout.addWidget(logout_btn)

        main_layout.addWidget(topbar)

        # ---- Content area: sidebar + stack ----
        content = QWidget()
        content_layout = QHBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        # Sidebar
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(220)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 10, 0, 10)
        sidebar_layout.setSpacing(2)

        # All nav items accessible equally to both Admin and Owner
        nav_items = [
            ("📊", "Dashboard",        "stats"),
            ("📋", "Submissions",      "submissions"),
            ("👥", "All Users",        "users"),
            ("📧", "Recovery Emails",  "gmail"),
            ("💳", "Withdrawals",      "withdrawals"),
            ("⚙️", "Bot Settings",     "settings"),
            ("👑", "Admin Management", "admins"),
        ]

        self.stack = QStackedWidget()
        panel_index = 0

        for icon, label, key in nav_items:
            btn = SidebarButton(icon, label)
            btn.clicked.connect(lambda checked, idx=panel_index: self._select_nav(idx))
            sidebar_layout.addWidget(btn)
            self._sidebar_buttons.append((btn, key))

            panel = self._create_panel(key)
            self.stack.addWidget(panel)
            panel_index += 1

        sidebar_layout.addStretch()

        ver_label = QLabel("  v1.1.0")
        ver_label.setStyleSheet("color: #45475a; font-size: 10px; padding: 8px;")
        sidebar_layout.addWidget(ver_label)

        content_layout.addWidget(sidebar)
        content_layout.addWidget(self.stack)
        main_layout.addWidget(content)

        # Status bar
        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self.status.showMessage(f"Connected to {self.api.server_url}  •  Tip: Click any table cell to copy")

    def _create_panel(self, key: str) -> QWidget:
        if key == "stats":
            return StatsPanel(self.api)
        elif key == "submissions":
            return SubmissionsPanel(self.api)
        elif key == "users":
            return UsersPanel(self.api)
        elif key == "gmail":
            return RecoveryEmailsPanel(self.api)
        elif key == "withdrawals":
            return WithdrawalsPanel(self.api)
        elif key == "settings":
            return SettingsPanel(self.api)
        elif key == "admins":
            return AdminPanel(self.api, current_admin_id=self.current_admin_id)
        return QWidget()

    def _select_nav(self, index: int):
        for i, (btn, _) in enumerate(self._sidebar_buttons):
            btn.set_active(i == index)
        self.stack.setCurrentIndex(index)

    def _logout(self):
        self.api.logout()
        if self.login_window:
            self.login_window.show()
            self.login_window.password_input.clear()
        self.close()

    def closeEvent(self, event):
        for i in range(self.stack.count()):
            panel = self.stack.widget(i)
            if hasattr(panel, "_timer"):
                panel._timer.stop()
        super().closeEvent(event)
