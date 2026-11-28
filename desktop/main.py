"""
Gmail Bot Admin Panel — Application Entrypoint.
Loads Render backend SERVER_URL from .env (next to script or compiled .exe).
"""

import os
import sys
import traceback
from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtCore import Qt


def get_base_path() -> str:
    if getattr(sys, "frozen", False):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


def get_config_dir() -> str:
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
from styles import DARK_THEME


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
    app.setStyleSheet(DARK_THEME)

    default_url = (
        os.environ.get("SERVER_URL")
        or os.environ.get("RENDER_API_URL")
        or "https://gmail-bot-system.onrender.com"
    ).strip()
    api_client = ApiClient(server_url=default_url)

    login = LoginWindow(api_client)
    login.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
