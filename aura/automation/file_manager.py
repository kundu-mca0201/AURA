"""
File Manager for Project AURA.
Manages safe file searching, opening, and latest-download detection.
"""

from __future__ import annotations
import os
import sys
import logging
from pathlib import Path
from typing import Optional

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
    def open_latest_file(cls, folder_name: str = "downloads") -> tuple[bool, str]:
        """Finds and opens the most recently modified/created file in a folder."""
        folder = cls.get_folder_path(folder_name)
        if not folder.exists():
            return False, f"Folder '{folder_name}' does not exist."

        try:
            files = [
                f for f in folder.iterdir()
                if f.is_file() and not f.name.startswith((".", "~$"))
            ]
            if not files:
                return False, f"No files found in {folder_name}."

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

