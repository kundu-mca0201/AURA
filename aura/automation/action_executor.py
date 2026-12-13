"""
Action Executor for Project AURA.
Safely invokes registered tools with permission verification, timing metrics,
result reporting, and error handling.
"""

from __future__ import annotations
import time
import logging
from dataclasses import dataclass
from typing import Any, Optional

from aura.automation.tool_registry import get_tool_registry, ToolDefinition
from aura.security.permission_manager import get_permission_manager
from aura.core.event_bus import get_event_bus, AuraEvent

logger = logging.getLogger("Aura.ActionExecutor")


@dataclass
class ExecutionResult:
    tool_name: str
    success: bool
    message: str
    execution_time_ms: float = 0.0
    requires_confirmation: bool = False
    confirmation_prompt: str = ""


class ActionExecutor:
    def __init__(self):
        self.registry = get_tool_registry()
        self.perm_manager = get_permission_manager()
        self.event_bus = get_event_bus()

    def execute_action(
        self,
        tool_name: str,
        parameters: dict[str, Any] | None = None,
        user_confirmed: bool = False
    ) -> ExecutionResult:
        params = parameters or {}
        tool = self.registry.get_tool(tool_name)

        if not tool:
            return ExecutionResult(
                tool_name=tool_name,
                success=False,
                message=f"Tool '{tool_name}' is not recognized in the approved tool registry."
            )

        # Security & Permission validation
        allowed, reason = self.perm_manager.validate_action(tool_name, params, user_confirmed)
        if not allowed:
            if tool.requires_confirmation and not user_confirmed:
                return ExecutionResult(
                    tool_name=tool_name,
                    success=False,
                    message=reason,
                    requires_confirmation=True,
                    confirmation_prompt=reason
                )
            return ExecutionResult(
                tool_name=tool_name,
                success=False,
                message=f"Action blocked by security policy: {reason}"
            )

        # Notify execution start
        self.event_bus.publish(AuraEvent.ACTION_START, {"tool_name": tool_name, "parameters": params})
        start_time = time.perf_counter()

        try:
            success, message = tool.executor(**params)
            duration_ms = (time.perf_counter() - start_time) * 1000.0

            result = ExecutionResult(
                tool_name=tool_name,
                success=success,
                message=message,
                execution_time_ms=round(duration_ms, 2)
            )

            if success:
                self.event_bus.publish(AuraEvent.ACTION_COMPLETED, {
                    "tool_name": tool_name,
                    "message": message,
                    "duration_ms": duration_ms
                })
            else:
                self.event_bus.publish(AuraEvent.ACTION_FAILED, {
                    "tool_name": tool_name,
                    "error": message
                })

            return result
        except TypeError as te:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            err_msg = f"Invalid parameters for {tool_name}: {te}"
            logger.error(err_msg)
            return ExecutionResult(tool_name=tool_name, success=False, message=err_msg, execution_time_ms=duration_ms)
        except Exception as e:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            err_msg = f"Execution of {tool_name} failed: {e}"
            logger.error(err_msg, exc_info=True)
            return ExecutionResult(tool_name=tool_name, success=False, message=err_msg, execution_time_ms=duration_ms)


_executor_instance: Optional[ActionExecutor] = None


def get_action_executor() -> ActionExecutor:
    global _executor_instance
    if _executor_instance is None:
        _executor_instance = ActionExecutor()
    return _executor_instance

