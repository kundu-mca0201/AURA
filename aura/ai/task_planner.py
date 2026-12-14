"""
Task Planner for Project AURA.
Coordinates Cloud/Ollama LLM intent understanding with strict schema validation
and seamless local IntentEngine fallback.
"""

from __future__ import annotations
import logging
from dataclasses import dataclass, field
from typing import Any, Optional

from aura.ai.llm_client import LLMClient
from aura.ai.intent_engine import get_intent_engine, IntentResult
from aura.automation.tool_registry import get_tool_registry
from aura.core.session_manager import SessionManager

logger = logging.getLogger("Aura.TaskPlanner")


@dataclass
class PlanStep:
    tool_name: str
    parameters: dict[str, Any] = field(default_factory=dict)
    summary: str = ""


@dataclass
class ExecutionPlan:
    raw_command: str
    intent_summary: str
    steps: list[PlanStep]
    voice_response: str
    is_multistep: bool = False
    decision: str = "EXECUTE"  # EXECUTE | ANSWER | CLARIFY | REJECT


class TaskPlanner:
    def __init__(self):
        self.llm_client = LLMClient()
        self.intent_engine = get_intent_engine()
        self.registry = get_tool_registry()

    def _validate_llm_tasks(self, raw_tasks: Any) -> tuple[list[PlanStep], bool]:
        """
        Strictly validates LLM-proposed tools against ToolRegistry and required parameter schemas.
        Returns (validated_steps, all_valid).
        """
        if not isinstance(raw_tasks, list):
            return [], False

        validated: list[PlanStep] = []
        for item in raw_tasks:
            if not isinstance(item, dict):
                return [], False
            tool_name = str(item.get("tool_name", "")).strip()
            tool_def = self.registry.get_tool(tool_name)
            if tool_def is None:
                logger.warning("Rejected unregistered LLM tool '%s'.", tool_name)
                return [], False

            params = item.get("parameters", {})
            if not isinstance(params, dict):
                logger.warning("Rejected invalid non-dict parameters for tool '%s'.", tool_name)
                return [], False

            required = tool_def.parameters_schema.get("required", [])
            allowed_props = set(tool_def.parameters_schema.get("properties", {}).keys())
            clean_params = {k: v for k, v in params.items() if k in allowed_props}

            missing = [req for req in required if req not in clean_params or clean_params[req] in (None, "")]
            if missing:
                logger.warning("LLM output missing required params %s for '%s'.", missing, tool_name)
                return [], False

            validated.append(PlanStep(
                tool_name=tool_name,
                parameters=clean_params,
                summary=str(item.get("summary", tool_name)),
            ))

        return validated, True

    def create_plan(
        self,
        user_command: str,
        session_manager: Optional[SessionManager] = None,
    ) -> ExecutionPlan:
        clean = user_command.strip()
        context = session_manager.get_recent_context() if session_manager else []

        # 1. Try Cloud / Local LLM if configured
        llm_output = self.llm_client.generate_plan(clean, context)
        if isinstance(llm_output, dict):
            decision = str(llm_output.get("decision", "EXECUTE")).upper()
            if decision not in ("EXECUTE", "ANSWER", "CLARIFY", "REJECT"):
                decision = "EXECUTE"

            response_text = str(
                llm_output.get("response")
                or llm_output.get("response_template")
                or ""
            ).strip()
            intent_label = str(llm_output.get("intent", f"LLM_{decision}"))

            if decision in ("ANSWER", "CLARIFY", "REJECT"):
                return ExecutionPlan(
                    raw_command=clean,
                    intent_summary=intent_label,
                    steps=[],
                    voice_response=response_text or "Could you clarify what you would like me to do?",
                    is_multistep=False,
                    decision=decision,
                )

            # Decision == EXECUTE: strictly validate every proposed tool
            validated_steps, all_valid = self._validate_llm_tasks(llm_output.get("tasks", []))
            if all_valid and validated_steps:
                return ExecutionPlan(
                    raw_command=clean,
                    intent_summary=intent_label,
                    steps=validated_steps,
                    voice_response=response_text or "Done.",
                    is_multistep=len(validated_steps) > 1,
                    decision="EXECUTE",
                )
            logger.warning("Falling back to local IntentEngine after invalid LLM plan output.")

        # 2. Local / Offline Intent Engine
        intent_res: IntentResult = self.intent_engine.parse_command(clean, context)
        steps = [
            PlanStep(tool_name=t.tool_name, parameters=t.parameters, summary=t.summary)
            for t in intent_res.tasks
        ]

        return ExecutionPlan(
            raw_command=clean,
            intent_summary=intent_res.intent,
            steps=steps,
            voice_response=intent_res.response_template,
            is_multistep=intent_res.is_multistep,
            decision=intent_res.decision,
        )


_planner_instance: Optional[TaskPlanner] = None


def get_task_planner() -> TaskPlanner:
    global _planner_instance
    if _planner_instance is None:
        _planner_instance = TaskPlanner()
    return _planner_instance
