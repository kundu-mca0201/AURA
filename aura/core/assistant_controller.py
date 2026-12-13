"""
Assistant Controller for Project AURA.
Orchestrates the privacy-focused voice/text input lifecycle and state machine:
BACKGROUND_STANDBY -> WAKE_WORD_DETECTED -> ACTIVE_LISTENING -> PROCESSING
-> SPEAKING -> RETURN_TO_STANDBY -> BACKGROUND_STANDBY.
"""

from __future__ import annotations
import json
import time
import logging
import threading
from enum import Enum
from typing import Any, Optional

from aura.app.app_config import get_config
from aura.core.event_bus import get_event_bus, AuraEvent
from aura.core.session_manager import SessionManager
from aura.voice.speech_to_text import get_stt, SpeechToTextEngine
from aura.voice.text_to_speech import get_tts, TTSEngine
from aura.voice.wake_word import (
    get_wake_word_detector,
    get_local_wake_word_listener,
    WakeWordDetector,
    LocalWakeWordListener,
)
from aura.ai.task_planner import get_task_planner, TaskPlanner, ExecutionPlan
from aura.automation.action_executor import get_action_executor, ActionExecutor, ExecutionResult
from aura.security.permission_manager import get_permission_manager, PermissionManager
from aura.database.db_manager import DatabaseManager
from aura.database.models import ActivityLogEntry

logger = logging.getLogger("Aura.AssistantController")


class AssistantState(str, Enum):
    BACKGROUND_STANDBY = "BACKGROUND_STANDBY"
    WAKE_WORD_DETECTED = "WAKE_WORD_DETECTED"
    ACTIVE_LISTENING = "ACTIVE_LISTENING"
    PROCESSING = "PROCESSING"
    SPEAKING = "SPEAKING"
    RETURN_TO_STANDBY = "RETURN_TO_STANDBY"
    MICROPHONE_MUTED = "MICROPHONE_MUTED"
    APPLICATION_EXITING = "APPLICATION_EXITING"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    ERROR = "ERROR"


VALID_STATE_TRANSITIONS: dict[AssistantState, set[AssistantState]] = {
    AssistantState.BACKGROUND_STANDBY: {
        AssistantState.WAKE_WORD_DETECTED,
        AssistantState.ACTIVE_LISTENING,
        AssistantState.PROCESSING,
        AssistantState.SPEAKING,
        AssistantState.MICROPHONE_MUTED,
        AssistantState.APPLICATION_EXITING,
        AssistantState.ERROR,
    },
    AssistantState.WAKE_WORD_DETECTED: {
        AssistantState.ACTIVE_LISTENING,
        AssistantState.PROCESSING,
        AssistantState.SPEAKING,
        AssistantState.RETURN_TO_STANDBY,
        AssistantState.MICROPHONE_MUTED,
        AssistantState.APPLICATION_EXITING,
        AssistantState.ERROR,
    },
    AssistantState.ACTIVE_LISTENING: {
        AssistantState.PROCESSING,
        AssistantState.SPEAKING,
        AssistantState.RETURN_TO_STANDBY,
        AssistantState.BACKGROUND_STANDBY,
        AssistantState.MICROPHONE_MUTED,
        AssistantState.APPLICATION_EXITING,
        AssistantState.ERROR,
    },
    AssistantState.PROCESSING: {
        AssistantState.SPEAKING,
        AssistantState.AWAITING_CONFIRMATION,
        AssistantState.RETURN_TO_STANDBY,
        AssistantState.BACKGROUND_STANDBY,
        AssistantState.MICROPHONE_MUTED,
        AssistantState.APPLICATION_EXITING,
        AssistantState.ERROR,
    },
    AssistantState.AWAITING_CONFIRMATION: {
        AssistantState.ACTIVE_LISTENING,
        AssistantState.PROCESSING,
        AssistantState.SPEAKING,
        AssistantState.RETURN_TO_STANDBY,
        AssistantState.BACKGROUND_STANDBY,
        AssistantState.MICROPHONE_MUTED,
        AssistantState.APPLICATION_EXITING,
        AssistantState.ERROR,
    },
    AssistantState.SPEAKING: {
        AssistantState.RETURN_TO_STANDBY,
        AssistantState.BACKGROUND_STANDBY,
        AssistantState.ACTIVE_LISTENING,
        AssistantState.PROCESSING,
        AssistantState.AWAITING_CONFIRMATION,
        AssistantState.MICROPHONE_MUTED,
        AssistantState.APPLICATION_EXITING,
        AssistantState.ERROR,
    },
    AssistantState.RETURN_TO_STANDBY: {
        AssistantState.BACKGROUND_STANDBY,
        AssistantState.MICROPHONE_MUTED,
        AssistantState.APPLICATION_EXITING,
        AssistantState.ERROR,
    },
    AssistantState.MICROPHONE_MUTED: {
        AssistantState.BACKGROUND_STANDBY,
        AssistantState.PROCESSING,
        AssistantState.SPEAKING,
        AssistantState.AWAITING_CONFIRMATION,
        AssistantState.APPLICATION_EXITING,
        AssistantState.ERROR,
    },
    AssistantState.ERROR: {
        AssistantState.RETURN_TO_STANDBY,
        AssistantState.BACKGROUND_STANDBY,
        AssistantState.MICROPHONE_MUTED,
        AssistantState.APPLICATION_EXITING,
    },
    AssistantState.APPLICATION_EXITING: set(),
}


class AssistantController:
    def __init__(self):
        self.config = get_config()
        self.event_bus = get_event_bus()
        self.session_manager = SessionManager(follow_up_timeout=30.0)
        self.stt: SpeechToTextEngine = get_stt()
        self.tts: TTSEngine = get_tts()
        self.wake_detector: WakeWordDetector = get_wake_word_detector()
        self.local_wake_listener: LocalWakeWordListener = get_local_wake_word_listener()
        self.planner: TaskPlanner = get_task_planner()
        self.executor: ActionExecutor = get_action_executor()
        self.permission_manager: PermissionManager = get_permission_manager()
        self.db = DatabaseManager()

        self._state: AssistantState = AssistantState.BACKGROUND_STANDBY
        self._listener_running = False
        self._mic_muted = False
        self._listener_thread: Optional[threading.Thread] = None
        self._standby_stop_event = threading.Event()
        self._lock = threading.Lock()
        self._state_lock = threading.Lock()

        self._setup_event_handlers()

    @property
    def state(self) -> AssistantState:
        return self._state

    @property
    def is_microphone_muted(self) -> bool:
        return self._mic_muted

    def set_state(self, new_state: AssistantState) -> bool:
        with self._state_lock:
            if self._state == new_state:
                return True
            if self._state == AssistantState.APPLICATION_EXITING:
                return False
            allowed = VALID_STATE_TRANSITIONS.get(self._state, set())
            if new_state not in allowed:
                logger.warning(
                    "Invalid state transition %s -> %s blocked.",
                    self._state.value, new_state.value
                )
                return False
            logger.debug("State transition: %s -> %s", self._state.value, new_state.value)
            self._state = new_state

        self.event_bus.publish(AuraEvent.STATE_CHANGED, {"state": new_state.value})
        return True

    def _setup_event_handlers(self) -> None:
        self.event_bus.subscribe(AuraEvent.SPEAK_START, self._on_speak_start)
        self.event_bus.subscribe(AuraEvent.SPEAK_END, self._on_speak_end)

    def _on_speak_start(self, _data: dict[str, Any]) -> None:
        if self._state not in (AssistantState.APPLICATION_EXITING, AssistantState.MICROPHONE_MUTED):
            self.set_state(AssistantState.SPEAKING)

    def _on_speak_end(self, _data: dict[str, Any]) -> None:
        if self._state == AssistantState.APPLICATION_EXITING:
            return
        if self._mic_muted:
            self.set_state(AssistantState.MICROPHONE_MUTED)
            return
        if self.permission_manager.get_pending():
            self.set_state(AssistantState.AWAITING_CONFIRMATION)
            return
        if self._state == AssistantState.SPEAKING:
            self.set_state(AssistantState.RETURN_TO_STANDBY)
            self.set_state(AssistantState.BACKGROUND_STANDBY)

    def _play_acknowledgment_tone(self) -> None:
        """Plays a gentle audio feedback chime on Windows."""
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_OK)
        except Exception:
            pass

    def handle_user_input(
        self,
        raw_text: str,
        is_voice: bool = False,
        wake_word_verified: bool = False
    ) -> str:
        clean_text = raw_text.strip()
        if not clean_text or self._state == AssistantState.APPLICATION_EXITING:
            return ""

        logger.info("Processing user command: '%s' (voice=%s, wake_verified=%s)", clean_text, is_voice, wake_word_verified)
        start_time = time.perf_counter()

        # -------------------------------------------------------------
        # 1. Check for Pending Confirmation Response
        # -------------------------------------------------------------
        pending = self.permission_manager.get_pending()
        if pending:
            lower = clean_text.lower()
            if any(w in lower for w in ("haan", "yes", "confirm", "proceed", "haan kar do", "karo", "do it")):
                self.permission_manager.clear_pending()
                self.set_state(AssistantState.PROCESSING)
                res = self.executor.execute_action(
                    pending["tool_name"],
                    pending["parameters"],
                    user_confirmed=True
                )
                response = f"Action confirmed. {res.message}"
                self.tts.speak(response)
                self.session_manager.touch()
                return response
            elif any(w in lower for w in ("nahi", "no", "cancel", "mat karo", "stop")):
                self.permission_manager.clear_pending()
                response = "Theek hai, action cancel kar diya."
                self.tts.speak(response)
                return response

        # -------------------------------------------------------------
        # 2. Enforce Wake-Word Policy for Voice Input
        # -------------------------------------------------------------
        command_to_process = clean_text
        if is_voice and not wake_word_verified:
            has_wake_word, remaining = self.wake_detector.check_for_wake_word(clean_text)
            if not has_wake_word:
                logger.debug("Voice input rejected without wake-word verification: '%s'", clean_text)
                return ""
            if not remaining:
                self.set_state(AssistantState.WAKE_WORD_DETECTED)
                self._play_acknowledgment_tone()
                self.session_manager.touch()
                greeting = "Yes, I am listening."
                self.tts.speak(greeting)
                return greeting
            command_to_process = remaining

        # Strip wake phrase if user spoke "Hey Aura <command>" in one breath
        if wake_word_verified:
            has_ww, remaining = self.wake_detector.check_for_wake_word(command_to_process)
            if has_ww:
                if not remaining:
                    greeting = "Yes, I am listening."
                    self.tts.speak(greeting)
                    return greeting
                command_to_process = remaining

        self.set_state(AssistantState.PROCESSING)

        # -------------------------------------------------------------
        # 3. Intent Understanding & Task Planning
        # -------------------------------------------------------------
        self.event_bus.publish(AuraEvent.COMMAND_RECEIVED, {"command": command_to_process})
        plan: ExecutionPlan = self.planner.create_plan(command_to_process, self.session_manager)
        self.event_bus.publish(AuraEvent.PLAN_CREATED, {
            "intent": plan.intent_summary,
            "steps_count": len(plan.steps)
        })

        # -------------------------------------------------------------
        # 4. Action Execution Pipeline
        # -------------------------------------------------------------
        action_results: list[ExecutionResult] = []
        actions_data: list[dict[str, Any]] = []

        for step in plan.steps:
            res = self.executor.execute_action(step.tool_name, step.parameters)
            action_results.append(res)
            actions_data.append({
                "tool": step.tool_name,
                "params": step.parameters,
                "success": res.success,
                "message": res.message,
                "time_ms": res.execution_time_ms
            })

            if res.requires_confirmation:
                self.set_state(AssistantState.AWAITING_CONFIRMATION)
                self.tts.speak(res.confirmation_prompt)
                return res.confirmation_prompt

        # -------------------------------------------------------------
        # 5. Formulate Voice Response (never override live query results or failures)
        # -------------------------------------------------------------
        query_tools = {"get_battery_status", "get_system_status", "get_volume"}
        has_failure = any(not r.success for r in action_results)
        has_query = any(r.tool_name in query_tools for r in action_results)

        if action_results and (has_failure or has_query or not plan.voice_response):
            final_response = " ".join([r.message for r in action_results if r.message])
        elif plan.voice_response:
            final_response = plan.voice_response
        else:
            final_response = f"Mujhe samajh nahi aaya ki '{command_to_process}' kaise karna hai."

        # -------------------------------------------------------------
        # 6. Context Management & Session Refresh
        # -------------------------------------------------------------
        self.session_manager.add_turn(
            user_input=command_to_process,
            interpreted_intent=plan.intent_summary,
            response_text=final_response,
            actions_taken=actions_data
        )

        # -------------------------------------------------------------
        # 7. Activity Logging to SQLite
        # -------------------------------------------------------------
        duration_ms = (time.perf_counter() - start_time) * 1000.0
        overall_status = (
            "SUCCESS" if all(r.success for r in action_results)
            else "PARTIAL" if any(r.success for r in action_results)
            else "FAILED"
        )
        if not action_results and plan.steps:
            overall_status = "FAILED"

        self.db.log_activity(ActivityLogEntry(
            user_command=command_to_process,
            intent=plan.intent_summary,
            actions_json=json.dumps(actions_data),
            result_status=overall_status,
            result_message=final_response,
            execution_time_ms=round(duration_ms, 2)
        ))

        # Speak response (SPEAK_START / SPEAK_END handle transitions back to standby)
        self.tts.speak(final_response)
        return final_response

    def mute_microphone(self) -> None:
        """Stops all microphone capture and wake-word detection immediately."""
        with self._lock:
            self._mic_muted = True
            self._standby_stop_event.set()
        self.set_state(AssistantState.MICROPHONE_MUTED)
        self.event_bus.publish(AuraEvent.MIC_MUTED, {})
        logger.info("Microphone muted; local wake-word standby paused.")

    def unmute_microphone(self) -> None:
        """Resumes local wake-word standby without entering full command capture."""
        with self._lock:
            self._mic_muted = False
            if self._listener_running and self._state != AssistantState.APPLICATION_EXITING:
                self._standby_stop_event.clear()
        if self._state != AssistantState.APPLICATION_EXITING:
            self.set_state(AssistantState.BACKGROUND_STANDBY)
        self.event_bus.publish(AuraEvent.MIC_UNMUTED, {})
        logger.info("Microphone unmuted; resuming local wake-word standby.")

    def start_voice_listener(self) -> None:
        with self._lock:
            if self._listener_running or self._state == AssistantState.APPLICATION_EXITING:
                return
            self._listener_running = True
            if not self._mic_muted:
                self._standby_stop_event.clear()
            if self._listener_thread is not None and self._listener_thread.is_alive():
                logger.info("AURA background voice listener resumed on existing thread.")
                return
            self._listener_thread = threading.Thread(
                target=self._voice_loop,
                daemon=True,
                name="Aura-Voice-Loop"
            )
            self._listener_thread.start()
            logger.info("AURA background voice listener started in BACKGROUND_STANDBY.")

    def stop_voice_listener(self) -> None:
        with self._lock:
            self._listener_running = False
            self._standby_stop_event.set()
        logger.info("AURA background voice listener stopped.")

    def shutdown(self) -> None:
        """Gracefully stops voice loop, wake-word stream, TTS worker, and database."""
        self.set_state(AssistantState.APPLICATION_EXITING)
        self.stop_voice_listener()
        if self._listener_thread is not None and self._listener_thread.is_alive():
            self._listener_thread.join(timeout=2.0)
        self.tts.shutdown()
        self.db.close()
        logger.info("AssistantController shutdown completed.")

    def _voice_loop(self) -> None:
        while self._listener_running and self._state != AssistantState.APPLICATION_EXITING:
            try:
                # 1. Microphone Muted -> zero mic access
                if self._mic_muted or self._state == AssistantState.MICROPHONE_MUTED:
                    time.sleep(0.25)
                    continue

                # 2. Wait for any ongoing TTS playback before accessing mic
                if self.tts.is_speaking:
                    self.tts.wait_until_done(timeout=20.0)
                    time.sleep(0.15)
                    continue

                # 2b. Pre-calibrate STT ambient noise once before standby so first command isn't clipped
                if not self.stt._is_calibrated and not self._mic_muted:
                    self.stt.calibrate_ambient_noise(duration=0.5)

                # 3. If awaiting confirmation for a HIGH-risk action, capture reply once
                if self._state == AssistantState.AWAITING_CONFIRMATION and self.permission_manager.get_pending():
                    self.set_state(AssistantState.ACTIVE_LISTENING)
                    reply = self.stt.listen_once(
                        timeout=self.config.voice.command_listen_timeout,
                        phrase_time_limit=4.0,
                        stop_event=self._standby_stop_event
                    )
                    if reply and self._listener_running and not self._mic_muted:
                        self.handle_user_input(reply, is_voice=True, wake_word_verified=True)
                        self.tts.wait_until_done(timeout=15.0)
                    else:
                        self.permission_manager.clear_pending()
                    if not self._mic_muted and self._state != AssistantState.APPLICATION_EXITING:
                        self.set_state(AssistantState.RETURN_TO_STANDBY)
                        self.set_state(AssistantState.BACKGROUND_STANDBY)
                    continue

                # 4. Local offline wake-word standby (NO cloud STT, NO LLM, NO command processing)
                if self._state != AssistantState.BACKGROUND_STANDBY:
                    self.set_state(AssistantState.BACKGROUND_STANDBY)

                wake_phrase = self.local_wake_listener.wait_for_wake_word(self._standby_stop_event)
                if not wake_phrase or not self._listener_running or self._mic_muted:
                    continue

                # 5. Wake word detected -> transition to ACTIVE_LISTENING and capture user command
                self.set_state(AssistantState.WAKE_WORD_DETECTED)
                self._play_acknowledgment_tone()
                self.set_state(AssistantState.ACTIVE_LISTENING)

                command_text = self.stt.listen_once(
                    timeout=self.config.voice.command_listen_timeout,
                    phrase_time_limit=self.config.voice.command_phrase_limit,
                    stop_event=self._standby_stop_event
                )

                if command_text and self._listener_running and not self._mic_muted:
                    self.handle_user_input(command_text, is_voice=True, wake_word_verified=True)
                    self.tts.wait_until_done(timeout=20.0)

                # 6. Return to standby unless already in standby, awaiting confirmation, muted, or exiting
                if (
                    self._state not in (
                        AssistantState.BACKGROUND_STANDBY,
                        AssistantState.AWAITING_CONFIRMATION,
                        AssistantState.MICROPHONE_MUTED,
                        AssistantState.APPLICATION_EXITING,
                    )
                    and not self.permission_manager.get_pending()
                ):
                    self.set_state(AssistantState.RETURN_TO_STANDBY)
                    self.set_state(AssistantState.BACKGROUND_STANDBY)

            except Exception as e:
                logger.error("Error in privacy-focused voice loop: %s", e, exc_info=True)
                time.sleep(0.8)


_controller_instance: Optional[AssistantController] = None


def get_assistant_controller() -> AssistantController:
    global _controller_instance
    if _controller_instance is None:
        _controller_instance = AssistantController()
    return _controller_instance
