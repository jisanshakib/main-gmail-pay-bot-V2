"""
copyable_table.py — One-click clipboard copy utilities and CopyableTable widget.
- Single-click on any data cell copies its text to the clipboard immediately.
- Right-click context menu offers Copy Cell, Copy Entire Row, and optional custom row copy.
- Visual feedback via tooltip near the cursor AND the main window status bar.
"""

from typing import Callable, Optional

from PyQt6.QtWidgets import (
    QTableWidget, QApplication, QMenu, QToolTip, QMainWindow, QWidget,
)
from PyQt6.QtCore import Qt, QPoint
from PyQt6.QtGui import QCursor


def copy_to_clipboard(
    text: str,
    widget: Optional[QWidget] = None,
    global_pos: Optional[QPoint] = None,
    label: str = "",
) -> None:
    """Copy *text* to the system clipboard and show instant visual confirmation."""
    if not text:
        return
    clipboard = QApplication.clipboard()
    if clipboard is not None:
        clipboard.setText(text)

    display = text if len(text) <= 45 else text[:42] + "..."
    prefix = f"{label}: " if label else ""
    msg = f"✅ Copied {prefix}{display}"

    show_pos = global_pos or QCursor.pos()
    QToolTip.showText(show_pos, msg, widget, msecShowTime=1800)

    # Also update main window status bar if reachable
    if widget is not None:
        win = widget.window()
        if isinstance(win, QMainWindow) and win.statusBar() is not None:
            win.statusBar().showMessage(msg, 2500)


class CopyableTable(QTableWidget):
    """QTableWidget with true one-click cell copy and right-click copy menu."""

    def __init__(self, *args, skip_copy_columns: Optional[set[int]] = None, **kwargs):
        super().__init__(*args, **kwargs)
        self._skip_copy_columns: set[int] = set(skip_copy_columns or set())
        self._row_copy_label: Optional[str] = None
        self._row_copy_fn: Optional[Callable[[int], str]] = None

        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)

    def set_skip_copy_columns(self, cols: set[int]) -> None:
        self._skip_copy_columns = set(cols)

    def set_row_copy_action(self, label: str, fn: Callable[[int], str]) -> None:
        """Register an optional extra right-click action (e.g., Copy Credentials)."""
        self._row_copy_label = label
        self._row_copy_fn = fn

    def mouseReleaseEvent(self, event):
        """One-click left-button release on any data cell copies its text immediately."""
        super().mouseReleaseEvent(event)
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.pos()
        item = self.itemAt(pos)
        if item is None:
            return
        row, col = item.row(), item.column()
        if col in self._skip_copy_columns:
            return
        if self.cellWidget(row, col) is not None:
            return
        text = item.text().strip()
        if text:
            copy_to_clipboard(text, widget=self, global_pos=event.globalPosition().toPoint())

    def _show_context_menu(self, pos: QPoint):
        """Right-click context menu with Copy Cell, Copy Row, and optional custom copy."""
        item = self.itemAt(pos)
        row = self.rowAt(pos.y())
        if row < 0:
            return

        menu = QMenu(self)
        copy_cell_action = None
        if item and item.text().strip() and item.column() not in self._skip_copy_columns:
            copy_cell_action = menu.addAction("📋 Copy Cell")

        custom_action = None
        if self._row_copy_label and self._row_copy_fn:
            custom_action = menu.addAction(self._row_copy_label)

        copy_row_action = menu.addAction("📋 Copy Entire Row")

        global_pos = self.viewport().mapToGlobal(pos)
        chosen = menu.exec(global_pos)
        if not chosen:
            return

        if copy_cell_action and chosen == copy_cell_action and item:
            copy_to_clipboard(item.text().strip(), widget=self, global_pos=global_pos)
        elif custom_action and chosen == custom_action and self._row_copy_fn:
            val = self._row_copy_fn(row)
            if val:
                copy_to_clipboard(val, widget=self, global_pos=global_pos)
        elif chosen == copy_row_action:
            row_texts = []
            for col in range(self.columnCount()):
                if col in self._skip_copy_columns or self.cellWidget(row, col) is not None:
                    continue
                cell = self.item(row, col)
                if cell:
                    row_texts.append(cell.text().strip())
            full_text = "\t".join(row_texts)
            if full_text:
                copy_to_clipboard(full_text, widget=self, global_pos=global_pos)
