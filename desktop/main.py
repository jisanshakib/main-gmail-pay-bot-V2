"""
Gmail Bot Admin Panel — Application Entrypoint.
"""

import sys
import traceback
from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon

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
    # Set up global exception handler
    sys.excepthook = global_exception_handler

    # High-DPI support
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("Gmail Bot Admin")
    app.setOrganizationName("GmailBotAdmin")
    app.setOrganizationDomain("gmailbot.local")

    # Apply dark theme
    app.setStyleSheet(DARK_THEME)

    # Create API client
    api_client = ApiClient()

    # Show login window
    login = LoginWindow(api_client)
    login.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
