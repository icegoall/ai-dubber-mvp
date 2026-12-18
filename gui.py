from __future__ import annotations

import os
import sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from src.ui.main_window import ROOT, MainWindow, get_app_icon
from src.ui.theme import apply_theme
from src.watchdog import StallWatchdog


def fit_to_screen(window: MainWindow) -> None:
    """Clamp the window to the available screen so it always opens on-screen.

    The window opens at a comfortable desktop size, then shrinks to fit smaller
    laptop displays instead of pushing part of the studio off-screen.
    """
    screen = QApplication.primaryScreen()
    if screen is None:
        return
    area = screen.availableGeometry()
    title = max(0, window.frameGeometry().height() - window.geometry().height())
    width = min(window.width(), area.width())
    height = min(window.height(), area.height() - title)
    window.setMinimumSize(min(width, 900), min(height, 600))
    window.resize(width, height)
    window.move(area.x(), area.y())


def main() -> int:
    # Clip, timeline and cache paths are stored relative to the app folder, so every launch
    # (desktop shortcut, terminal, installer "Launch" button) must start from there.
    os.chdir(ROOT)
    app = QApplication(sys.argv)
    apply_theme(app)
    icon = get_app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)
    window = MainWindow()
    window.show()
    fit_to_screen(window)
    # Bring the studio to the foreground; when launched from a shell it can
    # otherwise open behind an already-maximized window.
    window.raise_()
    window.activateWindow()
    # If the window ever stops responding, logs/ui_stalls.log records what every thread was doing.
    watchdog = StallWatchdog(ROOT / "logs" / "ui_stalls.log")
    heartbeat = QTimer(window)
    heartbeat.timeout.connect(watchdog.beat)
    heartbeat.start(500)
    watchdog.start()
    try:
        return app.exec()
    finally:
        watchdog.stop()


if __name__ == "__main__":
    raise SystemExit(main())
