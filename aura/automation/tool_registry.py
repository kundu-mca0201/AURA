"""
Tool Registry for Project AURA.
Defines schemas, risk profiles, parameter specifications, and execution bindings
for all controlled computer automation tools.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from aura.security.risk_classifier import RiskLevel, RiskClassifier
from aura.core.event_bus import get_event_bus, AuraEvent
from aura.automation.app_controller import AppController
from aura.automation.system_controls import SystemControls
from aura.automation.browser_controller import BrowserController
from aura.automation.file_manager import FileManager
from aura.automation.network_controls import NetworkControls
from aura.automation.ui_automation import WindowsUIAutomation
from aura.integrations.whatsapp.whatsapp_controller import WhatsAppController
from aura.ai.web_knowledge import WebKnowledgeClient
from aura.ai.summarizer import ScreenAndDocumentSummarizer
from aura.voice.text_to_speech import get_tts


@dataclass
class ToolDefinition:
    name: str
    description: str
    risk_level: RiskLevel
    parameters_schema: dict[str, Any]
    executor: Callable[..., tuple[bool, str]]
    requires_confirmation: bool = False


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, ToolDefinition] = {}
        self._register_default_tools()

    def register_tool(self, tool: ToolDefinition) -> None:
        self._tools[tool.name] = tool

    def get_tool(self, name: str) -> Optional[ToolDefinition]:
        return self._tools.get(name)

    def list_tools(self) -> list[ToolDefinition]:
        return list(self._tools.values())

    def get_tools_summary_for_ai(self) -> list[dict[str, Any]]:
        """Returns tool declarations formatted for LLM function/intent mapping."""
        return [
            {
                "name": t.name,
                "description": t.description,
                "parameters": t.parameters_schema,
                "risk_level": t.risk_level.value,
            }
            for t in self._tools.values()
        ]

    def _register_default_tools(self) -> None:
        # 1. Launch Application
        self.register_tool(ToolDefinition(
            name="launch_application",
            description="Launches a desktop application by name (e.g., chrome, whatsapp, notepad, calculator, vscode, terminal).",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "app_name": {"type": "string", "description": "The name or alias of the application to launch."}
                },
                "required": ["app_name"]
            },
            executor=lambda app_name: AppController.launch_application(app_name)
        ))

        # 2. Close Application
        self.register_tool(ToolDefinition(
            name="close_application",
            description="Closes running instances of a desktop application by name.",
            risk_level=RiskLevel.MEDIUM,
            parameters_schema={
                "type": "object",
                "properties": {
                    "app_name": {"type": "string", "description": "The name of the application to close."}
                },
                "required": ["app_name"]
            },
            executor=lambda app_name: AppController.close_application(app_name)
        ))

        # 3. Adjust Volume
        self.register_tool(ToolDefinition(
            name="adjust_volume",
            description="Adjusts master system audio volume up or down by a percentage delta.",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "delta": {"type": "integer", "description": "The volume change percentage (e.g. +10 or -15)."}
                },
                "required": ["delta"]
            },
            executor=lambda delta: SystemControls.adjust_volume(int(delta))
        ))

        # 4. Set Volume Exact
        self.register_tool(ToolDefinition(
            name="set_volume",
            description="Sets master system audio volume to an exact percentage (0 to 100).",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "level": {"type": "integer", "description": "Target volume percentage from 0 to 100."}
                },
                "required": ["level"]
            },
            executor=lambda level: SystemControls.set_volume(int(level))
        ))

        # 5. Mute Audio
        self.register_tool(ToolDefinition(
            name="mute_volume",
            description="Mutes system audio output.",
            risk_level=RiskLevel.LOW,
            parameters_schema={"type": "object", "properties": {}},
            executor=lambda: SystemControls.mute_volume()
        ))

        # 6. Unmute Audio
        self.register_tool(ToolDefinition(
            name="unmute_volume",
            description="Unmutes system audio output.",
            risk_level=RiskLevel.LOW,
            parameters_schema={"type": "object", "properties": {}},
            executor=lambda: SystemControls.unmute_volume()
        ))

        # 7. Get Volume
        self.register_tool(ToolDefinition(
            name="get_volume",
            description="Retrieves the current audio volume level.",
            risk_level=RiskLevel.LOW,
            parameters_schema={"type": "object", "properties": {}},
            executor=lambda: (True, f"The current volume is {SystemControls.get_volume()}%")
        ))

        # 8. Get Battery Status
        self.register_tool(ToolDefinition(
            name="get_battery_status",
            description="Checks current laptop battery percentage and charging status.",
            risk_level=RiskLevel.LOW,
            parameters_schema={"type": "object", "properties": {}},
            executor=lambda: (True, SystemControls.get_battery_status()["message"])
        ))

        # 9. Get System Status (CPU, RAM, Uptime)
        self.register_tool(ToolDefinition(
            name="get_system_status",
            description="Retrieves CPU usage, RAM utilization, and system uptime.",
            risk_level=RiskLevel.LOW,
            parameters_schema={"type": "object", "properties": {}},
            executor=lambda: (True, SystemControls.get_system_status()["message"])
        ))

        # 10. Open Website
        self.register_tool(ToolDefinition(
            name="open_website",
            description="Opens a website URL in the browser (e.g. youtube.com, github.com, gmail.com).",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "The web URL to open."}
                },
                "required": ["url"]
            },
            executor=lambda url: BrowserController.open_website(url)
        ))

        # 11. Search Web
        self.register_tool(ToolDefinition(
            name="search_web",
            description="Searches Google or YouTube for queries, topics, tutorials, or videos.",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The search query keywords."},
                    "engine": {"type": "string", "description": "'google' or 'youtube'"}
                },
                "required": ["query"]
            },
            executor=lambda query, engine="google": BrowserController.search_web(query, engine)
        ))

        # 12. Open Latest File
        self.register_tool(ToolDefinition(
            name="open_latest_file",
            description="Opens the latest downloaded file or document (optionally filtered by extension like '.pdf') from Downloads, Documents, or Desktop.",
            risk_level=RiskLevel.MEDIUM,
            parameters_schema={
                "type": "object",
                "properties": {
                    "folder": {"type": "string", "description": "'downloads' or 'documents' or 'desktop'"},
                    "extension": {"type": "string", "description": "Optional extension filter like '.pdf' or '.docx'."}
                }
            },
            executor=lambda folder="downloads", extension="": FileManager.open_latest_file(folder, extension)
        ))

        # 13. Search and Open File
        self.register_tool(ToolDefinition(
            name="search_and_open_file",
            description="Searches for a specific file or resume by keyword across user folders and opens it.",
            risk_level=RiskLevel.MEDIUM,
            parameters_schema={
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "Filename keyword (e.g. 'resume', 'presentation', 'notes')."},
                    "folder": {"type": "string", "description": "Optional specific folder."}
                },
                "required": ["keyword"]
            },
            executor=lambda keyword, folder="": FileManager.search_and_open_file(keyword, folder)
        ))

        # 14. Lock Workstation
        self.register_tool(ToolDefinition(
            name="lock_workstation",
            description="Locks the Windows user desktop session.",
            risk_level=RiskLevel.HIGH,
            parameters_schema={"type": "object", "properties": {}},
            executor=lambda: SystemControls.lock_workstation(),
            requires_confirmation=True
        ))

        # 15-20. Assistant Self-Lifecycle Controls (never shut down Windows OS)
        self.register_tool(ToolDefinition(
            name="aura_wake_up",
            description="Activates AURA active command listening.",
            risk_level=RiskLevel.LOW,
            parameters_schema={"type": "object", "properties": {}},
            executor=lambda: (True, "Yes, I am awake and listening.")
        ))

        self.register_tool(ToolDefinition(
            name="aura_stop_listening",
            description="Stops current command capture and returns AURA to wake-word standby.",
            risk_level=RiskLevel.LOW,
            parameters_schema={"type": "object", "properties": {}},
            executor=lambda: (True, "Okay, returning to wake-word standby.")
        ))

        self.register_tool(ToolDefinition(
            name="aura_go_to_sleep",
            description="Puts AURA into local wake-word standby sleep mode while keeping background listening active.",
            risk_level=RiskLevel.LOW,
            parameters_schema={"type": "object", "properties": {}},
            executor=lambda: (True, "Going to sleep mode. Say Hey Aura whenever you need me.")
        ))

        def _emit_lifecycle(event: AuraEvent, msg: str) -> tuple[bool, str]:
            get_event_bus().publish(event)
            return True, msg

        self.register_tool(ToolDefinition(
            name="aura_hide_widget",
            description="Hides AURA's floating popup widget while keeping AURA running in the background.",
            risk_level=RiskLevel.LOW,
            parameters_schema={"type": "object", "properties": {}},
            executor=lambda: _emit_lifecycle(
                AuraEvent.LIFECYCLE_HIDE_WIDGET,
                "Hiding my widget. I am still running in the background."
            )
        ))

        self.register_tool(ToolDefinition(
            name="aura_show_widget",
            description="Restores and displays AURA's floating popup widget.",
            risk_level=RiskLevel.LOW,
            parameters_schema={"type": "object", "properties": {}},
            executor=lambda: _emit_lifecycle(
                AuraEvent.LIFECYCLE_SHOW_WIDGET,
                "Here I am."
            )
        ))

        self.register_tool(ToolDefinition(
            name="aura_exit_application",
            description="Gracefully exits Project AURA itself without shutting down Windows.",
            risk_level=RiskLevel.LOW,
            parameters_schema={"type": "object", "properties": {}},
            executor=lambda: (True, "Turning off Project AURA. Goodbye.")
        ))

        def _stop_speaking_tool() -> tuple[bool, str]:
            from aura.core.cancellation import request_cancel
            request_cancel()
            get_tts().stop()
            return True, "Stopped."

        self.register_tool(ToolDefinition(
            name="aura_stop_speaking",
            description="Immediately stops AURA from speaking or reading a summary aloud.",
            risk_level=RiskLevel.LOW,
            parameters_schema={"type": "object", "properties": {}},
            executor=_stop_speaking_tool,
        ))

        def _self_check_tool(language: str = "en") -> tuple[bool, str]:
            from aura.app.app_config import get_config
            from aura.ai.language import pick_msg
            vosk_ok = get_config().voice.vosk_model_path.exists()
            bat = SystemControls.get_battery_status()
            vol = SystemControls.get_volume()
            tools_cnt = len(self.list_tools())
            en_msg = (
                f"I am checking AURA core systems right now: "
                f"local wake-word model is {'ready' if vosk_ok else 'missing'}, "
                f"{tools_cnt} tools are registered, battery is at {bat.get('percent', '?')}%, and volume is at {vol}%."
            )
            hi_msg = (
                f"Main abhi AURA ke core systems check kar rahi hoon: "
                f"local wake-word model {'ready hai' if vosk_ok else 'missing hai'}, "
                f"{tools_cnt} tools registered hain, battery {bat.get('percent', '?')}% aur volume {vol}% par hai."
            )
            return True, pick_msg(language, en_msg, hi_msg)

        self.register_tool(ToolDefinition(
            name="aura_self_check",
            description="Announces in the user's language that AURA is checking its core systems and reports component status.",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "language": {"type": "string", "description": "Response language: 'en' or 'hi'."}
                }
            },
            executor=lambda language="en": _self_check_tool(language=language),
        ))

        # 21. System Slowness Diagnostics
        self.register_tool(ToolDefinition(
            name="get_system_diagnostics",
            description="Diagnoses why the laptop may be slow by checking CPU, RAM, and top memory-using apps.",
            risk_level=RiskLevel.LOW,
            parameters_schema={"type": "object", "properties": {}},
            executor=lambda: SystemControls.get_system_diagnostics()
        ))

        # 22. Online Knowledge Lookup (Wikipedia / DuckDuckGo)
        self.register_tool(ToolDefinition(
            name="answer_from_web",
            description="Looks up a factual question or topic online and returns a concise spoken summary.",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The question or topic to look up online."}
                },
                "required": ["query"]
            },
            executor=lambda query: WebKnowledgeClient.lookup(query)
        ))

        # 23. Summarize Active Screen / Chrome Tab / Open Page
        self.register_tool(ToolDefinition(
            name="summarize_active_screen",
            description="Analyzes the currently open Chrome tab, webpage, active PDF viewer, or desktop display and summarizes its content.",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "language": {"type": "string", "description": "Response language: 'en' or 'hi'."}
                }
            },
            executor=lambda language="en": ScreenAndDocumentSummarizer.summarize_active_screen(language=language)
        ))

        # 24. Summarize PDF Document (full multi-page analysis)
        self.register_tool(ToolDefinition(
            name="summarize_pdf",
            description="Extracts all pages from a PDF (open in active window, matched by keyword, or latest download) and summarizes it.",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "Optional filename keyword such as 'resume', 'notes', or 'report'."},
                    "language": {"type": "string", "description": "Response language: 'en' or 'hi'."}
                }
            },
            executor=lambda keyword="", language="en": ScreenAndDocumentSummarizer.summarize_pdf(keyword=keyword, language=language)
        ))

        # 25-31. Full Laptop Network Controls (Wi-Fi, Bluetooth, IP/Connectivity, DNS, Settings)
        self.register_tool(ToolDefinition(
            name="get_network_status",
            description="Checks active Wi-Fi SSID, signal, local IPv4 address, and internet reachability.",
            risk_level=RiskLevel.LOW,
            parameters_schema={"type": "object", "properties": {"language": {"type": "string"}}},
            executor=lambda language="en": NetworkControls.get_network_status(language=language),
        ))

        self.register_tool(ToolDefinition(
            name="test_network_ping",
            description="Tests internet connectivity and ping latency to a host or DNS server.",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "host": {"type": "string", "description": "Hostname or IP such as 8.8.8.8 or google.com"},
                    "language": {"type": "string"},
                },
            },
            executor=lambda host="8.8.8.8", language="en": NetworkControls.test_network_ping(host=host, language=language),
        ))

        self.register_tool(ToolDefinition(
            name="toggle_wifi",
            description="Turns the laptop Wi-Fi adapter on or off.",
            risk_level=RiskLevel.MEDIUM,
            parameters_schema={
                "type": "object",
                "properties": {
                    "enabled": {"type": "boolean"},
                    "language": {"type": "string"},
                },
                "required": ["enabled"],
            },
            executor=lambda enabled, language="en": NetworkControls.toggle_wifi(enabled=bool(enabled), language=language),
        ))

        self.register_tool(ToolDefinition(
            name="connect_wifi",
            description="Connects to a saved Wi-Fi network by SSID or opens Wi-Fi selection settings.",
            risk_level=RiskLevel.MEDIUM,
            parameters_schema={
                "type": "object",
                "properties": {
                    "ssid": {"type": "string"},
                    "language": {"type": "string"},
                },
            },
            executor=lambda ssid="", language="en": NetworkControls.connect_wifi(ssid=ssid, language=language),
        ))

        self.register_tool(ToolDefinition(
            name="toggle_bluetooth",
            description="Turns Bluetooth on or off on the laptop.",
            risk_level=RiskLevel.MEDIUM,
            parameters_schema={
                "type": "object",
                "properties": {
                    "enabled": {"type": "boolean"},
                    "language": {"type": "string"},
                },
                "required": ["enabled"],
            },
            executor=lambda enabled, language="en": NetworkControls.toggle_bluetooth(enabled=bool(enabled), language=language),
        ))

        self.register_tool(ToolDefinition(
            name="toggle_airplane_mode",
            description="Turns Windows Airplane / Flight mode on or off directly (clicks the system toggle).",
            risk_level=RiskLevel.MEDIUM,
            parameters_schema={
                "type": "object",
                "properties": {
                    "enabled": {"type": "boolean"},
                    "language": {"type": "string"},
                },
                "required": ["enabled"],
            },
            executor=lambda enabled, language="en": NetworkControls.toggle_airplane_mode(enabled=bool(enabled), language=language),
        ))

        self.register_tool(ToolDefinition(
            name="toggle_hotspot",
            description="Turns Windows Mobile Hotspot on or off directly via UI Automation.",
            risk_level=RiskLevel.MEDIUM,
            parameters_schema={
                "type": "object",
                "properties": {
                    "enabled": {"type": "boolean"},
                    "language": {"type": "string"},
                },
                "required": ["enabled"],
            },
            executor=lambda enabled, language="en": NetworkControls.toggle_hotspot(enabled=bool(enabled), language=language),
        ))

        self.register_tool(ToolDefinition(
            name="toggle_night_light",
            description="Turns Windows Night light blue-light filter on or off directly.",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "enabled": {"type": "boolean"},
                    "language": {"type": "string"},
                },
                "required": ["enabled"],
            },
            executor=lambda enabled, language="en": SystemControls.toggle_night_light(enabled=bool(enabled), language=language),
        ))

        self.register_tool(ToolDefinition(
            name="toggle_dark_mode",
            description="Switches Windows between Dark mode and Light mode immediately.",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "enabled": {"type": "boolean"},
                    "language": {"type": "string"},
                },
                "required": ["enabled"],
            },
            executor=lambda enabled, language="en": SystemControls.toggle_dark_mode(enabled=bool(enabled), language=language),
        ))

        self.register_tool(ToolDefinition(
            name="click_ui_control",
            description="Accesses and clicks or toggles any named button, switch, checkbox, or tab inside the currently active desktop window.",
            risk_level=RiskLevel.MEDIUM,
            parameters_schema={
                "type": "object",
                "properties": {
                    "control_name": {"type": "string", "description": "Visible button or switch label to click or toggle."},
                    "desired_state": {"type": ["boolean", "null"], "description": "True=On, False=Off, null=Click/Toggle."},
                    "language": {"type": "string"},
                },
                "required": ["control_name"],
            },
            executor=lambda control_name, desired_state=None, language="en": WindowsUIAutomation.interact_with_active_window(
                control_name=control_name, desired_state=desired_state, language=language
            ),
        ))

        self.register_tool(ToolDefinition(
            name="open_network_settings",
            description="Opens Windows settings pages for wifi, bluetooth, hotspot, airplane mode, vpn, network status, display, sound, or battery.",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "section": {"type": "string"},
                    "language": {"type": "string"},
                },
            },
            executor=lambda section="wifi", language="en": NetworkControls.open_network_settings(section=section, language=language),
        ))

        self.register_tool(ToolDefinition(
            name="flush_dns_and_renew",
            description="Flushes the Windows DNS resolver cache to troubleshoot network issues.",
            risk_level=RiskLevel.HIGH,
            parameters_schema={"type": "object", "properties": {"language": {"type": "string"}}},
            executor=lambda language="en": NetworkControls.flush_dns_and_renew(language=language),
            requires_confirmation=True,
        ))

        # 32-43. Display Brightness, Window Control, Screenshot, Clipboard, Media, Files & Power
        self.register_tool(ToolDefinition(
            name="get_brightness",
            description="Gets the current laptop display brightness percentage.",
            risk_level=RiskLevel.LOW,
            parameters_schema={"type": "object", "properties": {}},
            executor=lambda: (
                (True, f"Current screen brightness is {b}%")
                if (b := SystemControls.get_brightness()) >= 0
                else (False, "Direct brightness reading is unavailable on this display.")
            ),
        ))

        self.register_tool(ToolDefinition(
            name="set_brightness",
            description="Sets laptop screen brightness to a level between 0 and 100.",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "level": {"type": "integer", "minimum": 0, "maximum": 100},
                    "language": {"type": "string"},
                },
                "required": ["level"],
            },
            executor=lambda level, language="en": SystemControls.set_brightness(level=level, language=language),
        ))

        self.register_tool(ToolDefinition(
            name="adjust_brightness",
            description="Increases or decreases laptop screen brightness by a delta percentage.",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "delta": {"type": "integer"},
                    "language": {"type": "string"},
                },
                "required": ["delta"],
            },
            executor=lambda delta, language="en": SystemControls.adjust_brightness(delta=delta, language=language),
        ))

        self.register_tool(ToolDefinition(
            name="manage_window",
            description="Controls desktop windows: minimize_all, restore_all, minimize, maximize, switch, or list open windows.",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "minimize_all | restore_all | minimize | maximize | switch | list"},
                    "target": {"type": "string", "description": "Optional window title keyword."},
                    "language": {"type": "string"},
                },
                "required": ["action"],
            },
            executor=lambda action, target="", language="en": SystemControls.manage_window(action=action, target=target, language=language),
        ))

        self.register_tool(ToolDefinition(
            name="take_screenshot",
            description="Captures a screenshot of the screen and saves it in Pictures/Screenshots.",
            risk_level=RiskLevel.LOW,
            parameters_schema={"type": "object", "properties": {"language": {"type": "string"}}},
            executor=lambda language="en": SystemControls.take_screenshot(language=language),
        ))

        self.register_tool(ToolDefinition(
            name="clipboard_action",
            description="Reads the current Windows clipboard text or copies specified text to clipboard.",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "'read' or 'copy'"},
                    "text": {"type": "string"},
                    "language": {"type": "string"},
                },
            },
            executor=lambda action="read", text="", language="en": SystemControls.clipboard_action(action=action, text=text, language=language),
        ))

        self.register_tool(ToolDefinition(
            name="media_control",
            description="Controls media playback across active apps: play_pause, next, or previous.",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "action": {"type": "string"},
                    "language": {"type": "string"},
                },
                "required": ["action"],
            },
            executor=lambda action, language="en": SystemControls.media_control(action=action, language=language),
        ))

        self.register_tool(ToolDefinition(
            name="create_folder",
            description="Creates a new folder inside Desktop, Documents, Downloads, or Pictures.",
            risk_level=RiskLevel.MEDIUM,
            parameters_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "folder": {"type": "string"},
                    "language": {"type": "string"},
                },
                "required": ["name"],
            },
            executor=lambda name, folder="desktop", language="en": FileManager.create_folder(name=name, folder=folder, language=language),
        ))

        self.register_tool(ToolDefinition(
            name="list_folder_files",
            description="Lists recent files inside Downloads, Documents, Desktop, or Pictures.",
            risk_level=RiskLevel.LOW,
            parameters_schema={
                "type": "object",
                "properties": {
                    "folder": {"type": "string"},
                    "language": {"type": "string"},
                },
            },
            executor=lambda folder="downloads", language="en": FileManager.list_folder_files(folder=folder, language=language),
        ))

        self.register_tool(ToolDefinition(
            name="delete_file",
            description="Moves a specified file to the Windows Recycle Bin (requires confirmation).",
            risk_level=RiskLevel.HIGH,
            parameters_schema={
                "type": "object",
                "properties": {
                    "filepath": {"type": "string"},
                    "language": {"type": "string"},
                },
                "required": ["filepath"],
            },
            executor=lambda filepath, language="en": FileManager.delete_file(filepath=filepath, language=language),
            requires_confirmation=True,
        ))

        self.register_tool(ToolDefinition(
            name="system_sleep",
            description="Puts the Windows laptop to sleep (requires confirmation).",
            risk_level=RiskLevel.HIGH,
            parameters_schema={"type": "object", "properties": {"language": {"type": "string"}}},
            executor=lambda language="en": SystemControls.system_sleep(language=language),
            requires_confirmation=True,
        ))

        self.register_tool(ToolDefinition(
            name="system_restart",
            description="Restarts the Windows laptop (requires confirmation).",
            risk_level=RiskLevel.HIGH,
            parameters_schema={"type": "object", "properties": {"language": {"type": "string"}}},
            executor=lambda language="en": SystemControls.system_restart(language=language),
            requires_confirmation=True,
        ))

        self.register_tool(ToolDefinition(
            name="system_shutdown",
            description="Shuts down the Windows laptop itself (never confused with exiting AURA; requires confirmation).",
            risk_level=RiskLevel.HIGH,
            parameters_schema={"type": "object", "properties": {"language": {"type": "string"}}},
            executor=lambda language="en": SystemControls.system_shutdown(language=language),
            requires_confirmation=True,
        ))

        # 52-54. WhatsApp Desktop Chat, Messaging & Calls
        self.register_tool(ToolDefinition(
            name="open_whatsapp_chat",
            description="Opens WhatsApp Desktop and switches to the matching contact conversation.",
            risk_level=RiskLevel.MEDIUM,
            parameters_schema={
                "type": "object",
                "properties": {
                    "recipient": {"type": "string", "description": "Contact or group name to open on WhatsApp."},
                    "language": {"type": "string"},
                },
                "required": ["recipient"],
            },
            executor=lambda recipient, language="en": WhatsAppController.open_chat(recipient=recipient, language=language),
        ))

        self.register_tool(ToolDefinition(
            name="send_whatsapp_message",
            description="Opens a WhatsApp contact chat (or uses the currently open chat) and sends a message after confirmation.",
            risk_level=RiskLevel.HIGH,
            parameters_schema={
                "type": "object",
                "properties": {
                    "recipient": {"type": "string", "description": "Contact name (optional if chat is already open)."},
                    "message": {"type": "string", "description": "Message text to send."},
                    "language": {"type": "string"},
                },
                "required": ["message"],
            },
            executor=lambda message, recipient="", language="en": WhatsAppController.send_message(
                recipient=recipient, message=message, language=language
            ),
            requires_confirmation=True,
        ))

        self.register_tool(ToolDefinition(
            name="call_whatsapp_contact",
            description="Opens a WhatsApp contact chat and places a voice or video call after confirmation.",
            risk_level=RiskLevel.HIGH,
            parameters_schema={
                "type": "object",
                "properties": {
                    "recipient": {"type": "string", "description": "Contact name to call on WhatsApp."},
                    "video": {"type": "boolean", "description": "True for video call, False for voice call."},
                    "language": {"type": "string"},
                },
                "required": ["recipient"],
            },
            executor=lambda recipient, video=False, language="en": WhatsAppController.call_contact(
                recipient=recipient, video=bool(video), language=language
            ),
            requires_confirmation=True,
        ))


_registry_instance: Optional[ToolRegistry] = None


def get_tool_registry() -> ToolRegistry:
    global _registry_instance
    if _registry_instance is None:
        _registry_instance = ToolRegistry()
    return _registry_instance

