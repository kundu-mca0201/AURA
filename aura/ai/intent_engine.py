"""
Local Natural Language Understanding (NLU) & Intent Engine for Project AURA.
Provides robust offline and fallback semantic parsing for English, Hindi, and Hinglish.
Handles multi-step compound commands and entity extraction without requiring external APIs.
"""

from __future__ import annotations
import re
import logging
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger("Aura.IntentEngine")


@dataclass
class ParsedTask:
    tool_name: str
    parameters: dict[str, Any] = field(default_factory=dict)
    summary: str = ""


@dataclass
class IntentResult:
    raw_command: str
    intent: str
    tasks: list[ParsedTask]
    response_template: str
    is_multistep: bool = False
    confidence: float = 1.0


class IntentEngine:
    def __init__(self):
        # Multi-step conjunctions: "aur", "and", "then", "phir", "fir", "karke"
        self.split_pattern = re.compile(r"\s*(?:,\s*|\baur\b|\band\b|\bthen\b|\bphir\b|\bfir\b)\s*", re.IGNORECASE)

    def parse_command(self, text: str, context: list[dict[str, Any]] | None = None) -> IntentResult:
        clean = text.strip()
        if not clean:
            return IntentResult(
                raw_command="",
                intent="EMPTY",
                tasks=[],
                response_template="Maine kuch suna nahi. Kya main aapki madad kar sakti hoon?"
            )

        # Check for multi-step statements
        sub_commands = [c.strip() for c in self.split_pattern.split(clean) if c.strip()]
        
        # If multiple valid clauses are detected
        if len(sub_commands) > 1:
            all_tasks: list[ParsedTask] = []
            summaries: list[str] = []

            for sub in sub_commands:
                res = self._parse_single_clause(sub, context)
                if res and res.tasks:
                    all_tasks.extend(res.tasks)
                    if res.response_template:
                        summaries.append(res.response_template)

            if all_tasks:
                combined_response = " aur ".join(summaries)
                if combined_response and not combined_response.endswith((".", "!")):
                    combined_response += "."
                return IntentResult(
                    raw_command=clean,
                    intent="MULTI_STEP_COMMAND",
                    tasks=all_tasks,
                    response_template=combined_response,
                    is_multistep=True,
                    confidence=0.95
                )

        # Single clause parsing
        single_res = self._parse_single_clause(clean, context)
        if single_res:
            return single_res

        # Conversational fallback for friendly Hindi/English remarks
        lower = clean.lower()
        if any(w in lower for w in ("chal raha", "background mein", "active ho", "zinda ho", "sun rahi ho")):
            return IntentResult(
                raw_command=clean,
                intent="STATUS_CHECK",
                tasks=[ParsedTask(tool_name="get_system_status", parameters={}, summary="Checked system metrics")],
                response_template="Haan, main background mein bilkul ready hoon aur aapki aawaaz sun rahi hoon!"
            )
        if any(w in lower for w in ("jugaad", "kuch dekho", "madad", "help", "kya kar sakti ho")):
            return IntentResult(
                raw_command=clean,
                intent="HELP",
                tasks=[],
                response_template="Main aapke laptop par applications open kar sakti hoon, volume adjust kar sakti hoon, battery aur system status bata sakti hoon, aur web search kar sakti hoon."
            )

        # Unknown / Unhandled command fallback
        return IntentResult(
            raw_command=clean,
            intent="UNKNOWN",
            tasks=[],
            response_template=f"Mujhe samajh nahi aaya ki '{clean}' kaise karna hai. Kya aap thoda alag tarike se bata sakte hain?",
            confidence=0.0
        )

    def _parse_single_clause(self, text: str, context: list[dict[str, Any]] | None) -> Optional[IntentResult]:
        lower = text.lower().strip()

        # ---------------------------------------------------------------------
        # 1. Volume Control (Exact, Up, Down, Mute, Unmute, Query)
        # ---------------------------------------------------------------------
        match_exact_vol = re.search(r"volume\s*(?:to|ko|par|per)?\s*(\d+)(?:\s*(?:percent|%))?", lower)
        if match_exact_vol:
            lvl = int(match_exact_vol.group(1))
            return IntentResult(
                raw_command=text,
                intent="SET_VOLUME",
                tasks=[ParsedTask(tool_name="set_volume", parameters={"level": lvl}, summary=f"Set volume to {lvl}%")],
                response_template=f"Volume {lvl} percent kar diya"
            )

        if any(w in lower for w in ("volume kam", "kam karo", "thoda kam", "turn down", "volume ghatao", "decrease volume", "lower volume")):
            return IntentResult(
                raw_command=text,
                intent="DECREASE_VOLUME",
                tasks=[ParsedTask(tool_name="adjust_volume", parameters={"delta": -15}, summary="Decreased volume")],
                response_template="Volume thoda kam kar diya"
            )

        if any(w in lower for w in ("volume badha", "volume badhao", "turn up", "increase volume", "volume tej", "awaz badhao")):
            return IntentResult(
                raw_command=text,
                intent="INCREASE_VOLUME",
                tasks=[ParsedTask(tool_name="adjust_volume", parameters={"delta": 15}, summary="Increased volume")],
                response_template="Volume badha diya"
            )

        if any(w in lower for w in ("mute", "awaz band", "sound band")):
            return IntentResult(
                raw_command=text,
                intent="MUTE_VOLUME",
                tasks=[ParsedTask(tool_name="mute_volume", parameters={}, summary="Muted audio")],
                response_template="Sound mute kar diya"
            )

        if any(w in lower for w in ("unmute", "awaz chalu", "sound on")):
            return IntentResult(
                raw_command=text,
                intent="UNMUTE_VOLUME",
                tasks=[ParsedTask(tool_name="unmute_volume", parameters={}, summary="Unmuted audio")],
                response_template="Sound unmute kar diya"
            )

        if "volume kitna" in lower or "what is the volume" in lower or "check volume" in lower or "sound kitna" in lower:
            return IntentResult(
                raw_command=text,
                intent="GET_VOLUME",
                tasks=[ParsedTask(tool_name="get_volume", parameters={}, summary="Checked volume")],
                response_template=""
            )

        # ---------------------------------------------------------------------
        # 2. System Status & Battery
        # ---------------------------------------------------------------------
        # Battery query (supports: "battery kitni hai", "kitna charging hai", "laptop kitna charge hai", etc.)
        if any(w in lower for w in ("battery", "charging", "charge kitna", "kitna charge", "kitni charge", "charge hai")):
            return IntentResult(
                raw_command=text,
                intent="GET_BATTERY_STATUS",
                tasks=[ParsedTask(tool_name="get_battery_status", parameters={}, summary="Checked battery")],
                response_template=""
            )

        # Laptop usage / time on computer / Uptime:
        # Handles "aaj laptop per kitna time spend kiya", "laptop per maine kitna time", "aaj kitna time use kiya"
        if any(w in lower for w in ("time spend", "kitna time", "kitne time", "system status", "uptime", "cpu", "ram usage", "laptop status")):
            return IntentResult(
                raw_command=text,
                intent="GET_SYSTEM_STATUS",
                tasks=[ParsedTask(tool_name="get_system_status", parameters={}, summary="Checked system metrics")],
                response_template=""
            )

        # Lock PC
        if any(w in lower for w in ("lock kar do", "lock karo", "lock pc", "lock laptop", "lock workstation")):
            return IntentResult(
                raw_command=text,
                intent="LOCK_WORKSTATION",
                tasks=[ParsedTask(tool_name="lock_workstation", parameters={}, summary="Locked workstation")],
                response_template="Do you want me to lock your computer? Please confirm."
            )

        # ---------------------------------------------------------------------
        # 3. Web Search & Video Search
        # ---------------------------------------------------------------------
        if any(w in lower for w in ("search karo", "search for", "search", "dhundo", "khojo")):
            engine = "youtube" if any(v in lower for v in ("youtube", "video", "videos", "gaana", "song")) else "google"

            query_match = re.search(
                r"(?:search\s+for|search|dhundo|mein|par|per|on)\s+(.+?)(?:\s+(?:ki\s+videos|videos|search\s+karo|search))?$",
                lower
            )
            raw_query = text
            if query_match:
                extracted = query_match.group(1).strip()
                for f in ("chrome mein", "youtube par", "youtube per", "google par", "ki videos", "search karo", "karo", "dhundo"):
                    extracted = re.sub(rf"\b{f}\b", "", extracted, flags=re.IGNORECASE).strip()
                if extracted:
                    raw_query = extracted

            return IntentResult(
                raw_command=text,
                intent="SEARCH_WEB",
                tasks=[ParsedTask(tool_name="search_web", parameters={"query": raw_query, "engine": engine}, summary=f"Search {engine} for {raw_query}")],
                response_template=f"{'YouTube' if engine == 'youtube' else 'Google'} par '{raw_query}' search kar diya"
            )

        # ---------------------------------------------------------------------
        # 4. File Management & Resume Finding
        # ---------------------------------------------------------------------
        if any(w in lower for w in ("latest document", "latest file", "latest download", "taza file")):
            folder = "downloads"
            if "downloads" in lower or "download" in lower:
                folder = "downloads"
            elif "documents" in lower or "document folder" in lower:
                folder = "documents"
            elif "desktop" in lower:
                folder = "desktop"
            return IntentResult(
                raw_command=text,
                intent="OPEN_LATEST_FILE",
                tasks=[ParsedTask(tool_name="open_latest_file", parameters={"folder": folder}, summary="Opened latest file")],
                response_template=f"{folder.capitalize()} folder mein latest document open kar diya"
            )

        if any(w in lower for w in ("resume", "presentation", "cv", "notes", "file find", "file dhund")):
            keyword = "resume"
            if "presentation" in lower or "ppt" in lower:
                keyword = "presentation"
            elif "cv" in lower:
                keyword = "cv"
            elif "notes" in lower:
                keyword = "notes"

            return IntentResult(
                raw_command=text,
                intent="SEARCH_AND_OPEN_FILE",
                tasks=[ParsedTask(tool_name="search_and_open_file", parameters={"keyword": keyword}, summary=f"Search and open {keyword}")],
                response_template=f"Aapka {keyword} search karke open kar diya"
            )

        # ---------------------------------------------------------------------
        # 5. Open Website directly
        # ---------------------------------------------------------------------
        known_websites = {
            "youtube": "youtube.com",
            "google": "google.com",
            "github": "github.com",
            "gmail": "gmail.com",
            "linkedin": "linkedin.com",
            "netflix": "netflix.com",
        }
        for site_key, site_url in known_websites.items():
            if site_key in lower and any(w in lower for w in ("kholo", "open", "chalao", "start", "khola")):
                return IntentResult(
                    raw_command=text,
                    intent="OPEN_WEBSITE",
                    tasks=[ParsedTask(tool_name="open_website", parameters={"url": site_url}, summary=f"Opened {site_key}")],
                    response_template=f"{site_key.capitalize()} open kar diya"
                )

        # ---------------------------------------------------------------------
        # 6. Launch Application
        # ---------------------------------------------------------------------
        if any(w in lower for w in ("kholo", "open", "start karo", "chalao", "launch")):
            app_match = re.search(r"(?:kholo|open|start karo|chalao|launch)\s+([a-zA-Z0-9\s]+)", lower)
            app_cand = ""
            if app_match:
                app_cand = app_match.group(1).strip()
            else:
                app_pre_match = re.search(r"(?:yaar\s+|mujhe\s+|kripya\s+)?([a-zA-Z0-9]+)\s+(?:kholo|chalao)", lower)
                if app_pre_match:
                    app_cand = app_pre_match.group(1).strip()

            if app_cand:
                for noise in ("please", "yaar", "mujhe", "mera", "meri", "laptop", "app", "application"):
                    app_cand = re.sub(rf"\b{noise}\b", "", app_cand).strip()

                return IntentResult(
                    raw_command=text,
                    intent="LAUNCH_APPLICATION",
                    tasks=[ParsedTask(tool_name="launch_application", parameters={"app_name": app_cand}, summary=f"Launch {app_cand}")],
                    response_template=f"{app_cand.capitalize()} open kar diya"
                )

        # ---------------------------------------------------------------------
        # 7. Close Application
        # ---------------------------------------------------------------------
        if any(w in lower for w in ("band kar do", "band karo", "close")):
            app_match = re.search(r"(?:close|band karo|band kar do)\s+([a-zA-Z0-9\s]+)", lower)
            app_cand = ""
            if app_match:
                app_cand = app_match.group(1).strip()
            else:
                app_pre_match = re.search(r"([a-zA-Z0-9]+)\s+(?:band\s+kar\s+do|band\s+karo)", lower)
                if app_pre_match:
                    app_cand = app_pre_match.group(1).strip()

            if app_cand:
                return IntentResult(
                    raw_command=text,
                    intent="CLOSE_APPLICATION",
                    tasks=[ParsedTask(tool_name="close_application", parameters={"app_name": app_cand}, summary=f"Close {app_cand}")],
                    response_template=f"{app_cand.capitalize()} band kar diya"
                )

        return None


_intent_engine_instance: Optional[IntentEngine] = None


def get_intent_engine() -> IntentEngine:
    global _intent_engine_instance
    if _intent_engine_instance is None:
        _intent_engine_instance = IntentEngine()
    return _intent_engine_instance
