"""
Permission Manager for Project AURA.
Enforces explicit user confirmation for high-risk actions.
"""

from __future__ import annotations
import logging
from typing import Any, Callable, Optional

from aura.security.risk_classifier import RiskClassifier, RiskLevel
from aura.core.event_bus import get_event_bus, AuraEvent
from aura.database.db_manager import DatabaseManager
from aura.database.models import AuditLogEntry

logger = logging.getLogger("Aura.Permissions")


class PermissionManager:
    def __init__(self):
        self.event_bus = get_event_bus()
        self.db = DatabaseManager()
        self._pending_confirmation: Optional[dict[str, Any]] = None

    def validate_action(
        self,
        tool_name: str,
        parameters: dict[str, Any],
        user_confirmed: bool = False
    ) -> tuple[bool, str]:
        """
        Validates if an action is allowed to execute.
        Returns:
            (is_allowed: bool, reason_or_prompt: str)
        """
        risk = RiskClassifier.get_risk_level(tool_name, parameters)

        if risk == RiskLevel.CRITICAL:
            msg = f"Action '{tool_name}' is classified as CRITICAL and is blocked by safety policy."
            self.db.log_audit(AuditLogEntry(
                event_type="BLOCKED_ACTION",
                details=f"Tool: {tool_name}, Parameters: {parameters}",
                severity="SECURITY_ALERT"
            ))
            return False, msg

        if risk == RiskLevel.HIGH and not user_confirmed:
            prompt = self._build_confirmation_prompt(tool_name, parameters)
            self._pending_confirmation = {
                "tool_name": tool_name,
                "parameters": parameters
            }
            self.event_bus.publish(AuraEvent.CONFIRMATION_REQUIRED, {
                "tool_name": tool_name,
                "prompt": prompt,
                "parameters": parameters
            })
            return False, prompt

        # Permitted
        return True, "Action permitted."

    def _build_confirmation_prompt(self, tool_name: str, parameters: dict[str, Any]) -> str:
        if tool_name == "lock_workstation":
            return "Do you want me to lock your computer? Please confirm."
        elif tool_name == "system_shutdown":
            return "Are you sure you want to shut down your laptop? Please confirm."
        elif tool_name == "system_restart":
            return "Are you sure you want to restart your laptop? Please confirm."
        elif tool_name == "system_sleep":
            return "Do you want me to put your laptop to sleep? Please confirm."
        elif tool_name == "flush_dns_and_renew":
            return "Do you want me to flush the Windows DNS resolver cache? Please confirm."
        elif tool_name == "delete_file":
            target = parameters.get("filepath", "this file")
            return f"Deleting '{target}' is permanent. Do you confirm deletion?"
        elif tool_name == "send_whatsapp_message":
            recipient = parameters.get("recipient") or "the open chat"
            msg_preview = str(parameters.get("message", "")).strip()
            if msg_preview:
                return f"Send '{msg_preview}' to {recipient} on WhatsApp? Say Yes or No."
            return f"Send this WhatsApp message to {recipient}? Say Yes or No."
        elif tool_name == "call_whatsapp_contact":
            recipient = parameters.get("recipient") or "the open contact"
            call_type = "video call" if parameters.get("video") else "voice call"
            return f"Do you want me to start a WhatsApp {call_type} with {recipient}? Please confirm."
        elif tool_name == "send_email":
            recipient = parameters.get("recipient", "the recipient")
            return f"Would you like me to send this message to {recipient}? Please confirm."
        return f"This action ({tool_name}) requires confirmation. Do you want to proceed?"

    def clear_pending(self) -> None:
        self._pending_confirmation = None

    def get_pending(self) -> Optional[dict[str, Any]]:
        return self._pending_confirmation


_perm_instance: Optional[PermissionManager] = None


def get_permission_manager() -> PermissionManager:
    global _perm_instance
    if _perm_instance is None:
        _perm_instance = PermissionManager()
    return _perm_instance

