"""
Global Windows Hotkey Manager for Project AURA.
Uses Win32 RegisterHotKey + PySide6 QAbstractNativeEventFilter to toggle
the floating circular orb widget from anywhere in Windows without external hooks.
"""

from __future__ import annotations
import sys
import ctypes
import ctypes.wintypes
import logging
from typing import Callable, Optional

from PySide6.QtCore import QAbstractNativeEventFilter
from PySide6.QtWidgets import QApplication

logger = logging.getLogger("Aura.Hotkey")

WM_HOTKEY = 0x0312
WM_POWERBROADCAST = 0x0218
PBT_APMSUSPEND = 0x0004
PBT_APMRESUMESUSPEND = 0x0007
PBT_APMRESUMEAUTOMATIC = 0x0012
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000


class GlobalHotkeyManager(QAbstractNativeEventFilter):
    """Registers a system-wide Windows hotkey and handles power-resume events on the Qt GUI thread."""

    HOTKEY_ID = 0xA02A  # Unique app-scoped hotkey ID

    def __init__(
        self,
        app: QApplication,
        on_toggle: Callable[[], None],
        on_power_resume: Optional[Callable[[], None]] = None,
    ):
        super().__init__()
        self.app = app
        self.on_toggle = on_toggle
        self.on_power_resume = on_power_resume
        self.registered = False
        self.shortcut_label = "Ctrl+Alt+A"

    def register(self) -> bool:
        if sys.platform != "win32":
            return False

        candidates = [
            ("Ctrl+Alt+A", MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("A")),
            ("Ctrl+Shift+A", MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, ord("A")),
        ]
        user32 = ctypes.windll.user32
        for label, mods, vk in candidates:
            if user32.RegisterHotKey(None, self.HOTKEY_ID, mods, vk):
                self.registered = True
                self.shortcut_label = label
                self.app.installNativeEventFilter(self)
                logger.info("Registered global hide/show hotkey: %s", label)
                return True

        logger.warning("Could not register global hide/show hotkey (conflict with another app).")
        return False

    def unregister(self) -> None:
        if sys.platform == "win32" and self.registered:
            try:
                self.app.removeNativeEventFilter(self)
                ctypes.windll.user32.UnregisterHotKey(None, self.HOTKEY_ID)
            except Exception as e:
                logger.debug("Error unregistering hotkey: %s", e)
            finally:
                self.registered = False

    def nativeEventFilter(self, eventType, message):
        if eventType == b"windows_generic_MSG":
            msg = ctypes.wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == self.HOTKEY_ID:
                try:
                    self.on_toggle()
                except Exception as e:
                    logger.error("Error in global hotkey handler: %s", e)
                return True, 0
            if msg.message == WM_POWERBROADCAST:
                if msg.wParam == PBT_APMSUSPEND:
                    logger.info("Windows entering Sleep/Suspend; AURA will pause with the OS.")
                elif msg.wParam in (PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC):
                    logger.info("Windows resumed from Sleep; refreshing AURA standby.")
                    if callable(self.on_power_resume):
                        try:
                            self.on_power_resume()
                        except Exception as e:
                            logger.debug("Power resume callback error: %s", e)
        return False, 0
