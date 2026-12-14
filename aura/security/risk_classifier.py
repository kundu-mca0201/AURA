"""
Risk Classification and Security Risk Levels for Project AURA.
Categorizes system actions to prevent unauthorized or unintended destructive operations.
"""

from __future__ import annotations
from enum import Enum
from typing import Any


class RiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class RiskClassifier:
    """Classifies tool actions into standardized risk categories."""

    # Default action classifications
    ACTION_RISKS: dict[str, RiskLevel] = {
        # System & Info Queries (LOW)
        "get_system_status": RiskLevel.LOW,
        "get_system_diagnostics": RiskLevel.LOW,
        "get_battery_status": RiskLevel.LOW,
        "get_time_date": RiskLevel.LOW,
        "adjust_volume": RiskLevel.LOW,
        "set_volume": RiskLevel.LOW,
        "mute_volume": RiskLevel.LOW,
        "unmute_volume": RiskLevel.LOW,
        "get_volume": RiskLevel.LOW,
        "launch_application": RiskLevel.LOW,
        "open_website": RiskLevel.LOW,
        "search_web": RiskLevel.LOW,
        "answer_from_web": RiskLevel.LOW,
        "summarize_active_screen": RiskLevel.LOW,
        "summarize_pdf": RiskLevel.LOW,
        "read_notifications": RiskLevel.LOW,
        "get_network_status": RiskLevel.LOW,
        "test_network_ping": RiskLevel.LOW,
        "open_network_settings": RiskLevel.LOW,
        "set_brightness": RiskLevel.LOW,
        "adjust_brightness": RiskLevel.LOW,
        "get_brightness": RiskLevel.LOW,
        "manage_window": RiskLevel.LOW,
        "take_screenshot": RiskLevel.LOW,
        "clipboard_action": RiskLevel.LOW,
        "media_control": RiskLevel.LOW,
        "list_folder_files": RiskLevel.LOW,
        # Assistant Lifecycle Controls (LOW - affect AURA only, never Windows OS power)
        "aura_wake_up": RiskLevel.LOW,
        "aura_stop_listening": RiskLevel.LOW,
        "aura_go_to_sleep": RiskLevel.LOW,
        "aura_hide_widget": RiskLevel.LOW,
        "aura_show_widget": RiskLevel.LOW,
        "aura_stop_speaking": RiskLevel.LOW,
        "aura_self_check": RiskLevel.LOW,
        "aura_exit_application": RiskLevel.LOW,
        
        # Application, Network Radio & File Control (MEDIUM)
        "close_application": RiskLevel.MEDIUM,
        "switch_window": RiskLevel.MEDIUM,
        "open_latest_file": RiskLevel.MEDIUM,
        "search_files": RiskLevel.MEDIUM,
        "open_file": RiskLevel.MEDIUM,
        "search_and_open_file": RiskLevel.MEDIUM,
        "toggle_wifi": RiskLevel.MEDIUM,
        "connect_wifi": RiskLevel.MEDIUM,
        "toggle_bluetooth": RiskLevel.MEDIUM,
        "toggle_airplane_mode": RiskLevel.MEDIUM,
        "toggle_hotspot": RiskLevel.MEDIUM,
        "toggle_night_light": RiskLevel.LOW,
        "toggle_dark_mode": RiskLevel.LOW,
        "click_ui_control": RiskLevel.MEDIUM,
        "create_folder": RiskLevel.MEDIUM,
        "open_whatsapp_chat": RiskLevel.MEDIUM,
        
        # Sensitive System, Network Reset & Communication Actions (HIGH)
        "lock_workstation": RiskLevel.HIGH,
        "system_sleep": RiskLevel.HIGH,
        "system_restart": RiskLevel.HIGH,
        "system_shutdown": RiskLevel.HIGH,
        "flush_dns_and_renew": RiskLevel.HIGH,
        "send_email": RiskLevel.HIGH,
        "send_whatsapp_message": RiskLevel.HIGH,
        "call_whatsapp_contact": RiskLevel.HIGH,
        "delete_file": RiskLevel.HIGH,
        "modify_security_setting": RiskLevel.HIGH,
        
        # Critical Administrative Operations (CRITICAL)
        "run_shell_command": RiskLevel.CRITICAL,
        "install_software": RiskLevel.CRITICAL,
        "format_drive": RiskLevel.CRITICAL,
    }

    @classmethod
    def get_risk_level(cls, tool_name: str, parameters: dict[str, Any] | None = None) -> RiskLevel:
        return cls.ACTION_RISKS.get(tool_name, RiskLevel.MEDIUM)

    @classmethod
    def requires_confirmation(cls, tool_name: str, parameters: dict[str, Any] | None = None) -> bool:
        risk = cls.get_risk_level(tool_name, parameters)
        return risk in (RiskLevel.HIGH, RiskLevel.CRITICAL)

