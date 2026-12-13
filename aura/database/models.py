"""
Database models and schemas for Project AURA.
"""

from __future__ import annotations
from dataclasses import dataclass
from typing import Optional


@dataclass
class ActivityLogEntry:
    id: Optional[int] = None
    timestamp: str = ""
    user_command: str = ""
    intent: str = ""
    actions_json: str = ""
    result_status: str = "SUCCESS"  # SUCCESS, FAILED, CONFIRMATION_REQUIRED, CANCELLED
    result_message: str = ""
    execution_time_ms: float = 0.0
    error_details: str = ""


@dataclass
class SystemMetricEntry:
    id: Optional[int] = None
    timestamp: str = ""
    cpu_percent: float = 0.0
    memory_percent: float = 0.0
    battery_percent: Optional[float] = None
    is_charging: Optional[bool] = None
    uptime_seconds: float = 0.0


@dataclass
class AuditLogEntry:
    id: Optional[int] = None
    timestamp: str = ""
    event_type: str = ""
    details: str = ""
    severity: str = "INFO"  # INFO, WARNING, SECURITY_ALERT, CRITICAL

