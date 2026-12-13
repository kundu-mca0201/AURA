"""
Application Controller for Windows.
Manages launching, focusing, and closing Windows desktop applications.
"""

from __future__ import annotations
import os
import sys
import shutil
import psutil
import logging
import subprocess
from typing import Any, Optional

logger = logging.getLogger("Aura.AppController")


class AppController:
    # Common application mappings for Windows
    APP_ALIASES: dict[str, list[str]] = {
        "chrome": ["chrome", "google chrome", "googlechrome"],
        "edge": ["msedge", "edge", "microsoft edge"],
        "firefox": ["firefox", "mozilla firefox"],
        "whatsapp": ["whatsapp", "whatsapp desktop"],
        "notepad": ["notepad"],
        "calculator": ["calc", "calculator"],
        "vscode": ["code", "visual studio code", "vscode"],
        "terminal": ["wt", "cmd", "powershell"],
        "cmd": ["cmd", "command prompt"],
        "powershell": ["powershell"],
        "explorer": ["explorer", "file explorer", "files", "my computer"],
        "settings": ["ms-settings:", "settings", "windows settings"],
        "taskmanager": ["taskmgr", "task manager"],
        "paint": ["mspaint", "paint"],
        "spotify": ["spotify"],
        "word": ["winword", "word", "microsoft word"],
        "excel": ["excel", "microsoft excel"],
        "powerpoint": ["powerpnt", "powerpoint", "ppt"],
    }

    # Standard execution commands / URIs
    APP_COMMANDS: dict[str, str] = {
        "chrome": "chrome",
        "edge": "msedge",
        "firefox": "firefox",
        "whatsapp": "whatsapp:",
        "notepad": "notepad",
        "calculator": "calc",
        "vscode": "code",
        "terminal": "wt",
        "cmd": "cmd",
        "powershell": "powershell",
        "explorer": "explorer",
        "settings": "start ms-settings:",
        "taskmanager": "taskmgr",
        "paint": "mspaint",
        "spotify": "spotify:",
        "word": "winword",
        "excel": "excel",
        "powerpoint": "powerpnt",
    }

    @classmethod
    def resolve_app_key(cls, app_name: str) -> Optional[str]:
        clean = app_name.strip().lower()
        for key, aliases in cls.APP_ALIASES.items():
            if clean == key or clean in aliases:
                return key
            for alias in aliases:
                if alias in clean or clean in alias:
                    return key
        return None

    @classmethod
    def launch_application(cls, app_name: str) -> tuple[bool, str]:
        """Launches an application safely."""
        clean_name = app_name.strip()
        app_key = cls.resolve_app_key(clean_name)
        target_cmd = cls.APP_COMMANDS.get(app_key, clean_name) if app_key else clean_name

        try:
            logger.info("Launching application: '%s' (command: '%s')", app_name, target_cmd)
            
            # Special case for URI schemes like whatsapp: or ms-settings:
            if target_cmd.endswith(":") or target_cmd.startswith("start "):
                os.system(f"start {target_cmd}")
                return True, f"Opened {app_name}"

            # Check if command is on PATH or standard executable
            if shutil.which(target_cmd) or target_cmd in ("notepad", "calc", "explorer", "taskmgr", "mspaint", "cmd", "powershell", "wt"):
                subprocess.Popen(
                    target_cmd,
                    shell=True,
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP
                )
                return True, f"Opened {app_name}"

            # Try start command via shell
            os.system(f"start {target_cmd}")
            return True, f"Opening {app_name}"
        except Exception as e:
            logger.error("Failed to launch application '%s': %s", app_name, e)
            return False, f"Could not launch {app_name}: {e}"

    @classmethod
    def close_application(cls, app_name: str) -> tuple[bool, str]:
        """Closes all processes matching the application name."""
        clean_name = app_name.strip().lower()
        app_key = cls.resolve_app_key(clean_name)
        target = app_key or clean_name

        closed_count = 0
        for proc in psutil.process_iter(["name", "pid"]):
            try:
                proc_name = (proc.info["name"] or "").lower()
                if target in proc_name or (app_key and any(a in proc_name for a in cls.APP_ALIASES[app_key])):
                    proc.terminate()
                    closed_count += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        if closed_count > 0:
            return True, f"Closed {closed_count} instance(s) of {app_name}."
        return False, f"No running instances of {app_name} were found."

    @classmethod
    def list_running_apps(cls) -> list[str]:
        """Returns unique names of user desktop applications currently running."""
        names = set()
        for proc in psutil.process_iter(["name"]):
            try:
                pname = proc.info["name"]
                if pname and not pname.startswith(("System", "svchost", "csrss", "smss", "services", "lsass")):
                    names.add(pname)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return sorted(list(names))[:30]

