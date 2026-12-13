"""
Tool Registry for Project AURA.
Defines schemas, risk profiles, parameter specifications, and execution bindings
for all controlled computer automation tools.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from aura.security.risk_classifier import RiskLevel, RiskClassifier
from aura.automation.app_controller import AppController
from aura.automation.system_controls import SystemControls
from aura.automation.browser_controller import BrowserController
from aura.automation.file_manager import FileManager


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
            description="Opens the latest downloaded file or document from the user's Downloads or Documents folder.",
            risk_level=RiskLevel.MEDIUM,
            parameters_schema={
                "type": "object",
                "properties": {
                    "folder": {"type": "string", "description": "'downloads' or 'documents' or 'desktop'"}
                }
            },
            executor=lambda folder="downloads": FileManager.open_latest_file(folder)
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


_registry_instance: Optional[ToolRegistry] = None


def get_tool_registry() -> ToolRegistry:
    global _registry_instance
    if _registry_instance is None:
        _registry_instance = ToolRegistry()
    return _registry_instance

