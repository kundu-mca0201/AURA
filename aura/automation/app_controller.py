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
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("Aura.AppController")


class AppController:
    # Common application mappings for Windows
    APP_ALIASES: dict[str, list[str]] = {
        "chrome": ["chrome", "google chrome", "googlechrome"],
        "edge": ["msedge", "edge", "microsoft edge"],
        "browser": ["browser", "web browser", "internet browser"],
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
        "browser": "https://www.google.com",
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
    def _find_start_menu_shortcut(cls, app_name: str) -> Optional[Path]:
        """Searches Windows Start Menu & Desktop shortcuts (.lnk) for installed apps."""
        clean = app_name.strip().lower().replace(" ", "")
        if not clean:
            return None
        search_roots = [
            Path(os.getenv("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.getenv("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path.home() / "Desktop",
        ]
        exact_match: Optional[Path] = None
        partial_match: Optional[Path] = None
        for root in search_roots:
            if not root.exists():
                continue
            try:
                for lnk in root.rglob("*.lnk"):
                    stem_norm = lnk.stem.lower().replace(" ", "")
                    if stem_norm == clean:
                        exact_match = lnk
                        break
                    if clean in stem_norm and partial_match is None:
                        partial_match = lnk
                if exact_match:
                    break
            except Exception:
                continue
        return exact_match or partial_match

    @classmethod
    def launch_application(cls, app_name: str) -> tuple[bool, str]:
        """Launches a verified application or installed Start Menu shortcut safely."""
        clean_name = app_name.strip()
        if not clean_name:
            return False, "No application name specified."

        app_key = cls.resolve_app_key(clean_name)
        target_cmd = cls.APP_COMMANDS.get(app_key, "") if app_key else ""

        try:
            logger.info("Launching application: '%s' (resolved: '%s')", app_name, target_cmd or "shortcut/path lookup")

            # Default browser alias opens default web browser safely
            if target_cmd.startswith("https://"):
                import webbrowser
                webbrowser.open(target_cmd)
                return True, f"Opened {app_name}"

            # Dedicated WhatsApp Desktop Store/WebView2 foreground activation
            if app_key == "whatsapp":
                from aura.integrations.whatsapp.whatsapp_controller import WhatsAppController
                if WhatsAppController.ensure_whatsapp_open():
                    return True, "Opened WhatsApp"

            # URI schemes like whatsapp:, spotify:, ms-settings:
            if target_cmd.endswith(":") or target_cmd.startswith("start "):
                uri = target_cmd.removeprefix("start ").strip()
                os.startfile(uri)
                return True, f"Opened {app_name}"

            # Standard Windows built-ins or resolved executable on PATH
            if target_cmd and (
                shutil.which(target_cmd)
                or target_cmd in ("notepad", "calc", "explorer", "taskmgr", "mspaint", "cmd", "powershell", "wt")
            ):
                subprocess.Popen(
                    [target_cmd],
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP
                )
                return True, f"Opened {app_name}"

            # Dynamic Start Menu / Desktop shortcut lookup for any installed Windows app
            shortcut = cls._find_start_menu_shortcut(clean_name)
            if shortcut is not None:
                os.startfile(str(shortcut))
                return True, f"Opened {shortcut.stem}"

            # Direct safe PATH executable lookup (no shell=True)
            resolved_bin = shutil.which(clean_name)
            if resolved_bin:
                subprocess.Popen(
                    [resolved_bin],
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP
                )
                return True, f"Opened {app_name}"

            return False, f"Could not find installed application '{app_name}'."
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

