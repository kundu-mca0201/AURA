"""
Browser and Web Controller for Project AURA.
Manages safe URL navigation and web searches (Google, YouTube, etc.).
"""

from __future__ import annotations
import webbrowser
import urllib.parse
import logging
from typing import Optional

logger = logging.getLogger("Aura.BrowserController")


class BrowserController:
    @staticmethod
    def open_website(url: str) -> tuple[bool, str]:
        """Safely opens a URL in the user's default browser."""
        clean_url = url.strip()
        if not (clean_url.startswith("http://") or clean_url.startswith("https://")):
            clean_url = "https://" + clean_url

        try:
            logger.info("Opening URL: %s", clean_url)
            webbrowser.open(clean_url)
            return True, f"Opened {clean_url}"
        except Exception as e:
            logger.error("Failed to open URL %s: %s", clean_url, e)
            return False, f"Could not open website: {e}"

    @staticmethod
    def search_web(query: str, engine: str = "google") -> tuple[bool, str]:
        """Performs a web search on Google, YouTube, etc."""
        clean_query = query.strip()
        if not clean_query:
            return False, "Search query is empty."

        encoded = urllib.parse.quote_plus(clean_query)
        engine_lower = engine.strip().lower()

        if "youtube" in engine_lower or "video" in engine_lower:
            search_url = f"https://www.youtube.com/results?search_query={encoded}"
            target_name = "YouTube"
        elif "bing" in engine_lower:
            search_url = f"https://www.bing.com/search?q={encoded}"
            target_name = "Bing"
        else:
            search_url = f"https://www.google.com/search?q={encoded}"
            target_name = "Google"

        try:
            logger.info("Searching %s for '%s'", target_name, clean_query)
            webbrowser.open(search_url)
            return True, f"Searching {target_name} for '{clean_query}'"
        except Exception as e:
            logger.error("Search failed: %s", e)
            return False, f"Could not perform search: {e}"

