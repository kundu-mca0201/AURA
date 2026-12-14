"""
File Manager for Project AURA.
Manages safe file searching, opening, and latest-download detection.
"""

from __future__ import annotations
import os
import re
import sys
import logging
import subprocess
from pathlib import Path
from typing import Optional

from aura.ai.language import pick_msg

logger = logging.getLogger("Aura.FileManager")


class FileManager:
    STANDARD_FOLDERS = {
        "downloads": Path.home() / "Downloads",
        "documents": Path.home() / "Documents",
        "desktop": Path.home() / "Desktop",
        "pictures": Path.home() / "Pictures",
        "music": Path.home() / "Music",
        "videos": Path.home() / "Videos",
    }

    @classmethod
    def get_folder_path(cls, folder_name: str) -> Path:
        key = folder_name.strip().lower()
        return cls.STANDARD_FOLDERS.get(key, Path.home() / "Downloads")

    @classmethod
    def open_latest_file(cls, folder_name: str = "downloads", extension: str = "") -> tuple[bool, str]:
        """Finds and opens the most recently modified/created file in a folder (optionally filtered by extension)."""
        folder = cls.get_folder_path(folder_name)
        if not folder.exists():
            return False, f"Folder '{folder_name}' does not exist."

        ext = extension.strip().lower()
        if ext and not ext.startswith("."):
            ext = "." + ext

        try:
            files = [
                f for f in folder.iterdir()
                if f.is_file()
                and not f.name.startswith((".", "~$"))
                and (not ext or f.suffix.lower() == ext)
            ]
            if not files:
                label = f"{ext} files" if ext else "files"
                return False, f"No {label} found in {folder_name}."

            latest_file = max(files, key=lambda f: f.stat().st_mtime)
            logger.info("Opening latest file: %s", latest_file)

            if sys.platform == "win32":
                os.startfile(str(latest_file))
            else:
                import subprocess
                subprocess.Popen(["xdg-open", str(latest_file)])

            return True, f"Opened latest file: {latest_file.name}"
        except Exception as e:
            logger.error("Failed to open latest file: %s", e)
            return False, f"Could not open latest file: {e}"

    @classmethod
    def search_and_open_file(cls, keyword: str, folder_name: str = "") -> tuple[bool, str]:
        """Searches user folders for a matching file and opens the best match."""
        clean_kw = keyword.strip().lower()
        if not clean_kw:
            return False, "Search keyword is empty."

        folders_to_search = (
            [cls.get_folder_path(folder_name)]
            if folder_name
            else [
                cls.STANDARD_FOLDERS["downloads"],
                cls.STANDARD_FOLDERS["documents"],
                cls.STANDARD_FOLDERS["desktop"],
            ]
        )

        matches: list[Path] = []
        for fdir in folders_to_search:
            if not fdir.exists():
                continue
            try:
                for entry in fdir.iterdir():
                    if entry.is_file() and clean_kw in entry.name.lower():
                        matches.append(entry)
            except Exception:
                continue

        if not matches:
            return False, f"No files matching '{keyword}' were found in your folders."

        # Pick the most recently modified match
        best_match = max(matches, key=lambda f: f.stat().st_mtime)
        try:
            logger.info("Opening matched file: %s", best_match)
            if sys.platform == "win32":
                os.startfile(str(best_match))
            return True, f"Found and opened '{best_match.name}'"
        except Exception as e:
            return False, f"Found '{best_match.name}' but could not open it: {e}"

    @classmethod
    def create_folder(cls, name: str, folder: str = "desktop", language: str = "en") -> tuple[bool, str]:
        """Creates a new folder safely inside a standard user directory."""
        clean_name = re.sub(r'[<>:"/\\|?*]', "", (name or "").strip()).strip(".")
        if not clean_name:
            return False, pick_msg(language, "Please provide a valid folder name.", "Kripya sahi folder naam batayein.")
        base = cls.get_folder_path(folder or "desktop")
        target = (base / clean_name).resolve()
        if not str(target).startswith(str(base.resolve())):
            return False, "Invalid target folder path."
        try:
            target.mkdir(parents=True, exist_ok=True)
            return True, pick_msg(
                language,
                f"Created folder '{clean_name}' in {base.name}.",
                f"{base.name} mein '{clean_name}' folder bana diya hai.",
            )
        except Exception as e:
            return False, f"Could not create folder '{clean_name}': {e}"

    @classmethod
    def list_folder_files(cls, folder: str = "downloads", language: str = "en") -> tuple[bool, str]:
        """Lists the most recent files inside Downloads, Documents, Desktop, or Pictures."""
        base = cls.get_folder_path(folder or "downloads")
        if not base.exists():
            return False, pick_msg(language, f"Folder '{folder}' does not exist.", f"Folder '{folder}' maujood nahi hai.")
        try:
            items = sorted(
                [p for p in base.iterdir() if not p.name.startswith((".", "~$"))],
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )[:6]
            if not items:
                return True, pick_msg(language, f"{base.name} folder is empty.", f"{base.name} folder khali hai.")
            names = ", ".join(p.name for p in items)
            return True, pick_msg(
                language,
                f"Recent items in {base.name}: {names}.",
                f"{base.name} mein recent files yeh hain: {names}.",
            )
        except Exception as e:
            return False, f"Could not list files in '{base.name}': {e}"

    @classmethod
    def delete_file(cls, filepath: str, language: str = "en") -> tuple[bool, str]:
        """Safely sends a file to the Windows Recycle Bin (requires HIGH-risk user confirmation)."""
        kw = (filepath or "").strip()
        if not kw:
            return False, pick_msg(language, "No file specified for deletion.", "Delete karne ke liye file ka naam nahi diya gaya.")
        cand = Path(kw)
        target: Optional[Path] = cand if cand.exists() and cand.is_file() else None
        if target is None:
            matches: list[Path] = []
            for base in (cls.STANDARD_FOLDERS["downloads"], cls.STANDARD_FOLDERS["documents"], cls.STANDARD_FOLDERS["desktop"]):
                if base.exists():
                    for entry in base.iterdir():
                        if entry.is_file() and kw.lower() in entry.name.lower():
                            matches.append(entry)
            if matches:
                target = max(matches, key=lambda p: p.stat().st_mtime)
        if target is None:
            return False, pick_msg(language, f"Could not find file '{kw}'.", f"'{kw}' naam ki file nahi mili.")

        try:
            import base64
            d = chr(36)
            path_str = str(target.resolve()).replace("'", "''")
            ps = (
                "Add-Type -AssemblyName Microsoft.VisualBasic\n"
                f"[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile('{path_str}', 'OnlyErrorDialogs', 'SendToRecycleBin')\n"
            )
            enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
            res = subprocess.run(
                ["powershell", "-NoProfile", "-EncodedCommand", enc],
                capture_output=True,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                timeout=8,
            )
            if res.returncode == 0:
                return True, pick_msg(
                    language,
                    f"Moved '{target.name}' to the Recycle Bin.",
                    f"'{target.name}' ko Recycle Bin mein bhej diya hai.",
                )
            return False, f"Could not delete '{target.name}': {res.stderr}"
        except Exception as e:
            return False, f"Failed to delete '{target.name}': {e}"

