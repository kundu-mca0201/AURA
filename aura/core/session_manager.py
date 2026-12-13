"""
Session Manager for Project AURA.
Manages short-term conversation context, follow-up windows, and active conversation state.
"""

from __future__ import annotations
import time
import threading
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class ConversationTurn:
    user_input: str
    interpreted_intent: str
    response_text: str
    actions_taken: list[dict[str, Any]]
    timestamp: float = field(default_factory=time.time)


class SessionManager:
    def __init__(self, follow_up_timeout: float = 12.0, max_history_turns: int = 10):
        self.follow_up_timeout = follow_up_timeout
        self.max_history_turns = max_history_turns
        self.turns: list[ConversationTurn] = []
        self.last_interaction_time: float = 0.0
        self.is_active: bool = False
        self.context_memory: dict[str, Any] = {}
        self._lock = threading.Lock()

    def touch(self) -> None:
        with self._lock:
            self.last_interaction_time = time.time()
            self.is_active = True

    def is_in_follow_up_window(self) -> bool:
        with self._lock:
            if not self.is_active:
                return False
            elapsed = time.time() - self.last_interaction_time
            if elapsed <= self.follow_up_timeout:
                return True
            self.is_active = False
            return False

    def add_turn(
        self,
        user_input: str,
        interpreted_intent: str,
        response_text: str,
        actions_taken: list[dict[str, Any]]
    ) -> None:
        with self._lock:
            turn = ConversationTurn(
                user_input=user_input,
                interpreted_intent=interpreted_intent,
                response_text=response_text,
                actions_taken=actions_taken,
                timestamp=time.time()
            )
            self.turns.append(turn)
            if len(self.turns) > self.max_history_turns:
                self.turns.pop(0)
            self.last_interaction_time = time.time()
            self.is_active = True

    def get_recent_context(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "user": t.user_input,
                    "intent": t.interpreted_intent,
                    "response": t.response_text,
                    "actions": t.actions_taken,
                    "elapsed_sec": round(time.time() - t.timestamp, 1)
                }
                for t in self.turns[-5:]
            ]

    def set_context_var(self, key: str, value: Any) -> None:
        with self._lock:
            self.context_memory[key] = value

    def get_context_var(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self.context_memory.get(key, default)

    def reset_session(self) -> None:
        with self._lock:
            self.is_active = False
            self.last_interaction_time = 0.0
            self.context_memory.clear()

