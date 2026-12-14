"""
Application Entry Point for Project AURA.
Launches the background assistant, minimal floating circular orb widget,
and full PySide6 system tray controls.
"""

from __future__ import annotations
import os
import sys
import signal
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

# Ensure project root is in sys.path when running from source
if not getattr(sys, "frozen", False):
    PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenu, QMessageBox
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor
from PySide6.QtCore import Qt, QObject, Signal

from aura.app.bootstrap import bootstrap_aura
from aura.core.assistant_controller import get_assistant_controller, AssistantState
from aura.core.event_bus import get_event_bus, AuraEvent
from aura.ui.floating_widget import FloatingOrbWidget
from aura.ui.dashboard import open_dashboard_window, close_dashboard_window
from aura.ui.settings import open_settings_window, close_settings_window
from aura.ui.summary_popup import SummaryBridge, open_summary_window, close_summary_window
from aura.ui.hotkey_manager import GlobalHotkeyManager


class _LifecycleBridge(QObject):
    exit_signal = Signal()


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

    # 2. Initialize Qt Application (stays alive when dashboard or widget is hidden)
    app = QApplication(sys.argv)
    app.setApplicationName("Project AURA")
    app.setQuitOnLastWindowClosed(False)

    tray: QSystemTrayIcon | None = None
    hotkey_mgr: GlobalHotkeyManager | None = None
    exiting = {"flag": False}

    def exit_aura() -> None:
        if exiting["flag"]:
            return
        exiting["flag"] = True
        if hotkey_mgr is not None:
            hotkey_mgr.unregister()
        close_summary_window()
        close_settings_window()
        close_dashboard_window()
        orb_widget.close()
        if tray is not None:
            tray.hide()
        controller.shutdown()
        app.quit()

    lifecycle_bridge = _LifecycleBridge()
    lifecycle_bridge.exit_signal.connect(exit_aura)
    get_event_bus().subscribe(
        AuraEvent.LIFECYCLE_EXIT_APP,
        lambda _data: lifecycle_bridge.exit_signal.emit()
    )

    summary_bridge = SummaryBridge()
    summary_bridge.summary_signal.connect(open_summary_window)
    get_event_bus().subscribe(
        AuraEvent.SUMMARY_READY,
        lambda data: summary_bridge.summary_signal.emit(
            str(data.get("title", "Summary")),
            str(data.get("source_type", "Content")),
            str(data.get("summary", "")),
        )
    )

    def on_widget_hidden() -> None:
        if tray is not None and tray.isVisible():
            shortcut = hotkey_mgr.shortcut_label if hotkey_mgr else "Ctrl+Alt+A"
            tray.showMessage(
                "Project AURA",
                f"AURA is running in background standby. Press {shortcut} or say 'Hey Aura'.",
                QSystemTrayIcon.Information,
                2500
            )

    # 3. Create & show floating circular orb widget (collapsed circle by default)
    orb_widget = FloatingOrbWidget(
        on_hide_callback=on_widget_hidden,
        on_exit_callback=exit_aura
    )
    orb_widget.show()
    orb_widget.raise_()
    orb_widget.activateWindow()

    # 3b. Register global shortcut key (Ctrl+Alt+A) and power-resume handler
    def _on_power_resume() -> None:
        if not controller.is_microphone_muted and controller.state != AssistantState.APPLICATION_EXITING:
            controller.set_state(AssistantState.BACKGROUND_STANDBY)

    hotkey_mgr = GlobalHotkeyManager(app, orb_widget.toggle_visibility, on_power_resume=_on_power_resume)
    hotkey_mgr.register()
    app._aura_hotkey = hotkey_mgr  # Prevent GC

    # 4. System Tray Integration (single PySide6 tray instance)
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(_create_tray_icon(), app)
        tray_menu = QMenu()

        tray_menu.addAction(f"Show / Hide AURA ({hotkey_mgr.shortcut_label})", orb_widget.toggle_visibility)
        tray_menu.addAction("Show AURA", lambda: orb_widget.show_widget(expanded=False))
        tray_menu.addAction("Hide AURA", lambda: orb_widget.hide_to_background(notify=True))
        tray_menu.addAction("Open Dashboard", open_dashboard_window)
        tray_menu.addAction("Stop Speaking / Summarising", controller.stop_speaking)
        tray_menu.addSeparator()
        tray_menu.addAction("Wake-Word Standby", lambda: (
            controller.unmute_microphone()
            if controller.is_microphone_muted
            else controller.set_state(AssistantState.BACKGROUND_STANDBY)
        ))
        tray_menu.addAction("Mute Microphone", controller.mute_microphone)
        tray_menu.addAction("Unmute Microphone", controller.unmute_microphone)
        tray_menu.addSeparator()
        tray_menu.addAction("Settings", open_settings_window)
        tray_menu.addSeparator()
        tray_menu.addAction("Exit AURA", exit_aura)

        tray.setContextMenu(tray_menu)
        tray.setToolTip("PROJECT AURA // AI Desktop Assistant")

        def _on_tray_activated(reason) -> None:
            if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
                orb_widget.show_widget(expanded=False)

        tray.activated.connect(_on_tray_activated)
        tray.show()
        app._aura_tray = tray  # Prevent GC

    app.aboutToQuit.connect(hotkey_mgr.unregister)
    app.aboutToQuit.connect(controller.shutdown)

    # 5. Announce system readiness via voice
    controller.tts.speak("Aura is online and ready.")

    # 6. Start background voice listener
    controller.start_voice_listener()

    # Handle Ctrl+C gracefully
    try:
        signal.signal(signal.SIGINT, lambda *args: exit_aura())
    except (ValueError, AttributeError):
        pass

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
