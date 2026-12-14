"""
Windows Startup Manager for Project AURA.
Manages opt-in per-user Windows login startup registration via HKCU Run registry.
Never modifies startup configuration unless explicitly requested by the user.
"""

from __future__ import annotations
import sys
import logging
from pathlib import Path
from typing import Tuple

from aura.app.app_config import PROJECT_ROOT
from aura.database.db_manager import DatabaseManager
from aura.database.models import AuditLogEntry

logger = logging.getLogger("Aura.StartupManager")

DEFAULT_RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_STARTUP_VALUE_NAME = "ProjectAURA"


class StartupManager:
    def __init__(
        self,
        reg_path: str = DEFAULT_RUN_REG_PATH,
        value_name: str = APP_STARTUP_VALUE_NAME,
    ):
        self.reg_path = reg_path
        self.value_name = value_name
        self.db = DatabaseManager()

    @staticmethod
    def build_launch_command() -> str:
        """Builds the Windows login startup command for either frozen EXE or pythonw script."""
        if getattr(sys, "frozen", False):
            return f'"{sys.executable}"'

        exe_path = Path(sys.executable)
        pythonw_path = exe_path.with_name("pythonw.exe")
        runner = pythonw_path if pythonw_path.exists() else exe_path
        entry_script = PROJECT_ROOT / "main.py"
        return f'"{runner}" "{entry_script}"'

    def is_startup_enabled(self) -> bool:
        """Checks whether Project AURA is currently registered in HKCU Run."""
        if sys.platform != "win32":
            return False
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.reg_path, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, self.value_name)
                return bool(str(val).strip())
        except FileNotFoundError:
            return False
        except OSError as e:
            logger.debug("Startup registry query error: %s", e)
            return False

    def get_registered_command(self) -> str:
        if sys.platform != "win32":
            return ""
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.reg_path, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, self.value_name)
                return str(val)
        except OSError:
            return ""

    def enable_startup(self) -> Tuple[bool, str]:
        """Registers Project AURA to launch after current-user Windows login."""
        if sys.platform != "win32":
            return False, "Windows startup registration is only supported on Windows."

        cmd = self.build_launch_command()
        try:
            import winreg
            with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER, self.reg_path, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.SetValueEx(key, self.value_name, 0, winreg.REG_SZ, cmd)

            self.db.set_preference("launch_at_startup", True)
            self.db.log_audit(AuditLogEntry(
                event_type="STARTUP_ENABLED",
                details=f"Registered HKCU startup command: {cmd}",
                severity="INFO"
            ))
            logger.info("Enabled Windows startup for Project AURA: %s", cmd)
            return True, "AURA will now launch automatically after Windows login."
        except Exception as e:
            logger.error("Failed to enable Windows startup: %s", e)
            return False, f"Could not enable Windows startup: {e}"

    def disable_startup(self) -> Tuple[bool, str]:
        """Removes Project AURA from HKCU Windows login startup."""
        if sys.platform != "win32":
            return False, "Windows startup registration is only supported on Windows."

        try:
            import winreg
            try:
                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER, self.reg_path, 0, winreg.KEY_SET_VALUE
                ) as key:
                    winreg.DeleteValue(key, self.value_name)
            except FileNotFoundError:
                pass

            self.db.set_preference("launch_at_startup", False)
            self.db.log_audit(AuditLogEntry(
                event_type="STARTUP_DISABLED",
                details="Removed HKCU startup registration.",
                severity="INFO"
            ))
            logger.info("Disabled Windows startup for Project AURA.")
            return True, "Automatic Windows startup has been disabled."
        except Exception as e:
            logger.error("Failed to disable Windows startup: %s", e)
            return False, f"Could not disable Windows startup: {e}"
