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
        "get_battery_status": RiskLevel.LOW,
        "get_time_date": RiskLevel.LOW,
        "adjust_volume": RiskLevel.LOW,
        "mute_volume": RiskLevel.LOW,
        "unmute_volume": RiskLevel.LOW,
        "get_volume": RiskLevel.LOW,
        "launch_application": RiskLevel.LOW,
        "open_website": RiskLevel.LOW,
        "search_web": RiskLevel.LOW,
        "read_notifications": RiskLevel.LOW,
        
        # Application & Window Control (MEDIUM)
        "close_application": RiskLevel.MEDIUM,
        "switch_window": RiskLevel.MEDIUM,
        "open_latest_file": RiskLevel.MEDIUM,
        "search_files": RiskLevel.MEDIUM,
        "open_file": RiskLevel.MEDIUM,
        
        # Sensitive System & Communication Actions (HIGH)
        "lock_workstation": RiskLevel.HIGH,
        "system_sleep": RiskLevel.HIGH,
        "system_restart": RiskLevel.HIGH,
        "system_shutdown": RiskLevel.HIGH,
        "send_email": RiskLevel.HIGH,
        "send_whatsapp_message": RiskLevel.HIGH,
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

