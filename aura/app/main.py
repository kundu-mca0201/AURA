"""
Application Entry Point for Project AURA.
Launches the background assistant, floating widget, and Qt event loop.
"""

from __future__ import annotations
import sys
import os
import signal
from pathlib import Path

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenu
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor
from PySide6.QtCore import Qt

from aura.app.bootstrap import bootstrap_aura
from aura.core.assistant_controller import get_assistant_controller
from aura.ui.floating_widget import FloatingOrbWidget
from aura.ui.dashboard import open_dashboard_window


def _create_tray_icon() -> QIcon:
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor(0, 229, 255))
    painter.setPen(Qt.NoPen)
    painter.drawEllipse(2, 2, 28, 28)
    painter.setPen(QColor(10, 15, 29))
    painter.drawText(pixmap.rect(), Qt.AlignCenter, "A")
    painter.end()
    return QIcon(pixmap)


def main() -> int:
    # 1. Bootstrap system components
    bootstrap_aura()
    controller = get_assistant_controller()

    # 2. Initialize Qt Application
    app = QApplication(sys.argv)
    app.setApplicationName("Project AURA")
    app.setQuitOnLastWindowClosed(False)
    app.aboutToQuit.connect(controller.shutdown)

    # 3. Create & show floating desktop assistant HUD widget
    orb_widget = FloatingOrbWidget()
    orb_widget.show()
    orb_widget.raise_()
    orb_widget.activateWindow()

    # 4. System Tray Icon for easy recovery
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(_create_tray_icon(), app)
        tray_menu = QMenu()
        tray_menu.addAction("Show Widget", lambda: (orb_widget.show(), orb_widget.raise_()))
        tray_menu.addAction("System Dashboard", open_dashboard_window)
        tray_menu.addSeparator()
        tray_menu.addAction("Exit AURA", QApplication.quit)
        tray.setContextMenu(tray_menu)
        tray.setToolTip("PROJECT AURA // AI Desktop Assistant")
        tray.show()

    # 5. Announce system readiness via voice
    controller.tts.speak("Aura is online and ready.")

    # 6. Start background voice listener
    controller.start_voice_listener()

    # Handle Ctrl+C gracefully
    try:
        signal.signal(signal.SIGINT, lambda *args: QApplication.quit())
    except (ValueError, AttributeError):
        pass

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
