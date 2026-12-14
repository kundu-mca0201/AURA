"""
Event Bus for Project AURA.
Provides an asynchronous and synchronous publish-subscribe pattern across modules.
"""

from __future__ import annotations
import logging
import threading
from enum import Enum
from typing import Any, Callable

logger = logging.getLogger("Aura.EventBus")


class AuraEvent(str, Enum):
    # Assistant State
    STATE_CHANGED = "state_changed"
    
    # Voice & Audio
    WAKE_WORD_DETECTED = "wake_word_detected"
    SPEECH_LISTENING_START = "speech_listening_start"
    SPEECH_LISTENING_END = "speech_listening_end"
    SPEECH_TRANSCRIBED = "speech_transcribed"
    SPEAK_REQUEST = "speak_request"
    SPEAK_START = "speak_start"
    SPEAK_END = "speak_end"
    MIC_MUTED = "mic_muted"
    MIC_UNMUTED = "mic_unmuted"
    
    # AI & Intent
    COMMAND_RECEIVED = "command_received"
    INTENT_PARSED = "intent_parsed"
    PLAN_CREATED = "plan_created"
    
    # Execution
    ACTION_START = "action_start"
    ACTION_COMPLETED = "action_completed"
    ACTION_FAILED = "action_failed"
    CONFIRMATION_REQUIRED = "confirmation_required"
    CONFIRMATION_RESPONDED = "confirmation_responded"
    
    # UI & Widget
    WIDGET_CLICKED = "widget_clicked"
    OPEN_DASHBOARD = "open_dashboard"
    SYSTEM_NOTIFICATION = "system_notification"
    LIFECYCLE_HIDE_WIDGET = "lifecycle_hide_widget"
    LIFECYCLE_SHOW_WIDGET = "lifecycle_show_widget"
    LIFECYCLE_EXIT_APP = "lifecycle_exit_app"
    SUMMARY_READY = "summary_ready"


class EventBus:
    _instance: EventBus | None = None
    _lock = threading.Lock()

    def __new__(cls) -> EventBus:
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._subscribers = {}
                cls._instance._sub_lock = threading.RLock()
            return cls._instance

    def subscribe(self, event_type: str | AuraEvent, handler: Callable[[dict[str, Any]], None]) -> None:
        key = str(event_type.value if isinstance(event_type, AuraEvent) else event_type)
        with self._sub_lock:
            if key not in self._subscribers:
                self._subscribers[key] = []
            if handler not in self._subscribers[key]:
                self._subscribers[key].append(handler)

    def unsubscribe(self, event_type: str | AuraEvent, handler: Callable[[dict[str, Any]], None]) -> None:
        key = str(event_type.value if isinstance(event_type, AuraEvent) else event_type)
        with self._sub_lock:
            if key in self._subscribers and handler in self._subscribers[key]:
                self._subscribers[key].remove(handler)

    def publish(self, event_type: str | AuraEvent, data: dict[str, Any] | None = None) -> None:
        key = str(event_type.value if isinstance(event_type, AuraEvent) else event_type)
        payload = data or {}
        with self._sub_lock:
            handlers = list(self._subscribers.get(key, []))
            wildcard_handlers = list(self._subscribers.get("*", []))

        for h in handlers + wildcard_handlers:
            try:
                h(payload)
            except Exception as e:
                logger.error("Error invoking event handler for %s: %s", key, e, exc_info=True)


def get_event_bus() -> EventBus:
    return EventBus()

