"""
Task Planner for Project AURA.
Coordinates contextual intent resolution, LLM execution plans, and fallback decomposition.
"""

from __future__ import annotations
import logging
from dataclasses import dataclass
from typing import Any, Optional

from aura.ai.llm_client import LLMClient
from aura.ai.intent_engine import get_intent_engine, IntentResult, ParsedTask
from aura.core.session_manager import SessionManager

logger = logging.getLogger("Aura.TaskPlanner")


@dataclass
class PlanStep:
    tool_name: str
    parameters: dict[str, Any]
    summary: str = ""


@dataclass
class ExecutionPlan:
    raw_command: str
    intent_summary: str
    steps: list[PlanStep]
    voice_response: str
    is_multistep: bool = False


class TaskPlanner:
    def __init__(self):
        self.llm_client = LLMClient()
        self.intent_engine = get_intent_engine()

    def create_plan(
        self,
        user_command: str,
        session_manager: Optional[SessionManager] = None
    ) -> ExecutionPlan:
        clean = user_command.strip()
        context = session_manager.get_recent_context() if session_manager else []

        # 1. Try Cloud LLM if configured
        llm_output = self.llm_client.generate_plan(clean, context)
        if llm_output and "tasks" in llm_output and isinstance(llm_output["tasks"], list):
            steps = [
                PlanStep(
                    tool_name=t["tool_name"],
                    parameters=t.get("parameters", {}),
                    summary=t.get("summary", t["tool_name"])
                )
                for t in llm_output["tasks"]
                if "tool_name" in t
            ]
            if steps:
                return ExecutionPlan(
                    raw_command=clean,
                    intent_summary=llm_output.get("intent", "LLM Planned Action"),
                    steps=steps,
                    voice_response=llm_output.get("response_template", "Task completed."),
                    is_multistep=len(steps) > 1
                )

        # 2. Seamless Local / Offline Intent Engine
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
            is_multistep=intent_res.is_multistep
        )


_planner_instance: Optional[TaskPlanner] = None


def get_task_planner() -> TaskPlanner:
    global _planner_instance
    if _planner_instance is None:
        _planner_instance = TaskPlanner()
    return _planner_instance

