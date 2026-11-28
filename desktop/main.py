"""
Gmail Bot Admin Panel — Application Entrypoint.
PyInstaller-compatible with dynamic path resolution, DPI support, and persisted theme.
"""

import os
import sys
import traceback
from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtCore import Qt, QSettings


def get_base_path() -> str:
    """Return the base path for bundled resources.
    Works both in dev mode and when compiled with PyInstaller --onefile."""
    if getattr(sys, "frozen", False):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


def get_config_dir() -> str:
    """Return writable config directory next to the .exe (or script)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


try:
    from dotenv import load_dotenv
    env_path = os.path.join(get_config_dir(), ".env")
    if os.path.exists(env_path):
        load_dotenv(env_path)
except ImportError:
    pass

from api_client import ApiClient
from login import LoginWindow
from styles import get_theme_stylesheet

BASE_PATH = get_base_path()
CONFIG_DIR = get_config_dir()


def global_exception_handler(exc_type, exc_value, exc_tb):
    """Catch unhandled exceptions and show a dialog."""
    tb = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    print(f"Unhandled exception:\n{tb}", file=sys.stderr)
    try:
        msg = QMessageBox()
        msg.setIcon(QMessageBox.Icon.Critical)
        msg.setWindowTitle("Unexpected Error")
        msg.setText("An unexpected error occurred.")
        msg.setDetailedText(tb)
        msg.exec()
    except Exception:
        pass


def main():
    sys.excepthook = global_exception_handler

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("Gmail Bot Admin")
    app.setOrganizationName("GmailBotAdmin")
    app.setOrganizationDomain("gmailbot.local")

    # Apply persisted theme (default dark)
    settings = QSettings("GmailBotAdmin", "Desktop")
    theme = str(settings.value("theme", "dark") or "dark")
    app.setStyleSheet(get_theme_stylesheet(theme))

    default_url = (
        os.environ.get("SERVER_URL")
        or os.environ.get("RENDER_API_URL")
        or "https://main-gmail-pay-bot-v2.onrender.com"
    ).strip()
    api_client = ApiClient(server_url=default_url)

    login = LoginWindow(api_client)
    login.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
