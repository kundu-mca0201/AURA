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
from aura.ai.language import detect_user_language, pick_msg
from aura.core.cancellation import request_cancel, clear_cancel, is_cancelled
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
        self._stay_active_once = False
        self._listener_thread: Optional[threading.Thread] = None
        self._standby_stop_event = threading.Event()
        self._standby_cycle_event = threading.Event()
        self._barge_in_stop_event = threading.Event()
        self._lock = threading.Lock()
        self._state_lock = threading.Lock()

        self._setup_event_handlers()

    def _wake_standby_for_barge_in(self) -> None:
        """Temporarily wakes local standby so voice barge-in ('stop'/'Hey Aura') listens immediately."""
        if self._listener_running and not self._mic_muted and self._state != AssistantState.APPLICATION_EXITING:
            self._barge_in_stop_event.clear()
            self._standby_cycle_event.set()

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
        if new_state == AssistantState.PROCESSING:
            self._wake_standby_for_barge_in()
        if new_state in (
            AssistantState.BACKGROUND_STANDBY,
            AssistantState.RETURN_TO_STANDBY,
            AssistantState.AWAITING_CONFIRMATION,
            AssistantState.MICROPHONE_MUTED,
            AssistantState.APPLICATION_EXITING,
        ) and not self.tts.is_speaking:
            self._barge_in_stop_event.set()
        return True

    def _setup_event_handlers(self) -> None:
        self.event_bus.subscribe(AuraEvent.SPEAK_START, self._on_speak_start)
        self.event_bus.subscribe(AuraEvent.SPEAK_END, self._on_speak_end)

    def _on_speak_start(self, _data: dict[str, Any]) -> None:
        self._barge_in_stop_event.clear()
        self._standby_cycle_event.set()
        if self._state not in (AssistantState.APPLICATION_EXITING, AssistantState.MICROPHONE_MUTED):
            self.set_state(AssistantState.SPEAKING)

    def _on_speak_end(self, _data: dict[str, Any]) -> None:
        self._barge_in_stop_event.set()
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
            import re as _re
            lower = clean_text.lower().strip(" .?!,")
            has_neg = bool(_re.search(r"\b(?:nahi|no|cancel|mat|stop)\b", lower))
            has_pos = bool(_re.search(
                r"\b(?:yes|yeah|yep|yash|sure|haan|ha|han|hanji|ji|ok|okay|confirm|proceed|send|bhejo|call|karo|do it)\b",
                lower,
            ))
            if has_pos and not has_neg:
                self.permission_manager.clear_pending()
                clear_cancel()
                exec_params = dict(pending["parameters"])
                # Allow user to refine message/recipient while confirming (e.g. "yes send hi hello to Mangal bhai")
                if pending["tool_name"] == "send_whatsapp_message":
                    refined_text = _re.sub(
                        r"^(?:yes|yeah|yep|yash|sure|haan|ha|han|hanji|ji|ok|okay|confirm|proceed)\b[\s,]*",
                        "",
                        clean_text,
                        flags=_re.IGNORECASE,
                    ).strip()
                    if refined_text and len(refined_text.split()) >= 2:
                        refined_plan = self.planner.create_plan(refined_text, self.session_manager)
                        for st in refined_plan.steps:
                            if st.tool_name == "send_whatsapp_message" and st.parameters.get("message"):
                                exec_params["message"] = st.parameters["message"]
                                if st.parameters.get("recipient"):
                                    exec_params["recipient"] = st.parameters["recipient"]
                                break
                self.set_state(AssistantState.PROCESSING)
                res = self.executor.execute_action(
                    pending["tool_name"],
                    exec_params,
                    user_confirmed=True
                )
                response = res.message if pending["tool_name"] == "send_whatsapp_message" else f"Action confirmed. {res.message}"
                if is_cancelled():
                    return ""
                self.tts.speak(response)
                self.session_manager.touch()
                return response
            elif has_neg:
                self.permission_manager.clear_pending()
                lang = detect_user_language(clean_text)
                response = pick_msg(lang, "Okay, action cancelled.", "Theek hai, action cancel kar diya.")
                self.tts.speak(response)
                return response
            else:
                # User issued a new unrelated command instead of confirming
                self.permission_manager.clear_pending()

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

        # Clear previous task cancellation flag for a fresh user command (except stop itself)
        lower_check = clean_text.lower().strip(" .?!,")
        if lower_check not in ("stop", "cancel", "ruko") and not any(
            p in lower_check for p in ("stop speaking", "stop summarizing", "stop summarising", "stop task", "stop it")
        ):
            clear_cancel()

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
            if is_cancelled():
                logger.info("Task execution aborted mid-plan by user stop request.")
                self.stop_speaking()
                return ""
            res = self.executor.execute_action(step.tool_name, step.parameters)
            action_results.append(res)
            actions_data.append({
                "tool": step.tool_name,
                "params": step.parameters,
                "success": res.success,
                "message": res.message,
                "time_ms": res.execution_time_ms
            })

            if is_cancelled() and step.tool_name != "aura_stop_speaking":
                logger.info("Task execution aborted after step '%s' by user stop request.", step.tool_name)
                self.stop_speaking()
                return ""

            if res.requires_confirmation:
                if is_cancelled():
                    return ""
                self.set_state(AssistantState.AWAITING_CONFIRMATION)
                self.tts.speak(res.confirmation_prompt)
                return res.confirmation_prompt

        # -------------------------------------------------------------
        # 5. Formulate Voice Response (never override live query results or failures)
        # -------------------------------------------------------------
        query_tools = {
            "get_battery_status",
            "get_system_status",
            "get_system_diagnostics",
            "get_volume",
            "answer_from_web",
            "summarize_active_screen",
            "summarize_pdf",
            "aura_self_check",
            "get_network_status",
            "test_network_ping",
            "toggle_wifi",
            "connect_wifi",
            "toggle_bluetooth",
            "toggle_airplane_mode",
            "toggle_hotspot",
            "toggle_night_light",
            "toggle_dark_mode",
            "click_ui_control",
            "open_whatsapp_chat",
            "send_whatsapp_message",
            "call_whatsapp_contact",
            "open_network_settings",
            "get_brightness",
            "set_brightness",
            "adjust_brightness",
            "manage_window",
            "take_screenshot",
            "clipboard_action",
            "media_control",
            "create_folder",
            "list_folder_files",
        }
        has_failure = any(not r.success for r in action_results)
        has_query = any(r.tool_name in query_tools for r in action_results)

        if action_results and (has_failure or has_query or not plan.voice_response):
            final_response = " ".join([r.message for r in action_results if r.message])
        elif plan.voice_response:
            final_response = plan.voice_response
        else:
            lang = detect_user_language(command_to_process)
            final_response = pick_msg(
                lang,
                f"I could not understand how to perform '{command_to_process}'.",
                f"Mujhe samajh nahi aaya ki '{command_to_process}' kaise karna hai.",
            )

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
        if not action_results and plan.decision in ("ANSWER", "CLARIFY", "REJECT"):
            overall_status = plan.decision
        else:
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

        executed_tools = {r.tool_name for r in action_results if r.success}
        if "aura_wake_up" in executed_tools or plan.decision == "CLARIFY":
            self._stay_active_once = True
        if "aura_stop_listening" in executed_tools or "aura_go_to_sleep" in executed_tools:
            self._stay_active_once = False

        if "aura_stop_speaking" in executed_tools:
            self._stay_active_once = False
            self.stop_speaking()
            return final_response

        if is_cancelled():
            logger.info("Skipping voice response because active task was cancelled.")
            return ""

        # Speak response (SPEAK_START / SPEAK_END handle transitions back to standby)
        self.tts.speak(final_response)

        if "aura_exit_application" in executed_tools:
            self._stay_active_once = False
            self.tts.wait_until_done(timeout=6.0)
            self.request_application_exit()

        return final_response

    def stop_speaking(self) -> None:
        """Immediately interrupts any active task, speech, or summarization and returns AURA to standby."""
        request_cancel()
        self._stay_active_once = False
        self.permission_manager.clear_pending()
        self._barge_in_stop_event.set()
        self.tts.stop()
        if self._state == AssistantState.APPLICATION_EXITING:
            return
        if self._mic_muted:
            self.set_state(AssistantState.MICROPHONE_MUTED)
        elif self._state in (
            AssistantState.SPEAKING,
            AssistantState.PROCESSING,
            AssistantState.AWAITING_CONFIRMATION,
            AssistantState.ACTIVE_LISTENING,
        ):
            self.set_state(AssistantState.RETURN_TO_STANDBY)
            self.set_state(AssistantState.BACKGROUND_STANDBY)
        logger.info("Active task/speech stopped by user.")

    def mute_microphone(self) -> None:
        """Stops all microphone capture and wake-word detection immediately."""
        with self._lock:
            self._mic_muted = True
            self._standby_stop_event.set()
            self._standby_cycle_event.set()
            self._barge_in_stop_event.set()
        self.set_state(AssistantState.MICROPHONE_MUTED)
        self.event_bus.publish(AuraEvent.MIC_MUTED, {})
        logger.info("Microphone muted; local wake-word standby paused.")

    def unmute_microphone(self) -> None:
        """Resumes local wake-word standby without entering full command capture."""
        with self._lock:
            self._mic_muted = False
            if self._listener_running and self._state != AssistantState.APPLICATION_EXITING:
                self._standby_stop_event.clear()
                self._standby_cycle_event.clear()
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
                self._standby_cycle_event.clear()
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
            self._standby_cycle_event.set()
            self._barge_in_stop_event.set()
        logger.info("AURA background voice listener stopped.")

    def request_application_exit(self) -> None:
        """Initiates clean application exit sequence (never touches Windows OS power)."""
        self._stay_active_once = False
        self.set_state(AssistantState.APPLICATION_EXITING)
        self.stop_voice_listener()
        self.event_bus.publish(AuraEvent.LIFECYCLE_EXIT_APP, {})
        logger.info("Application exit requested via lifecycle control.")

    def shutdown(self) -> None:
        """Gracefully stops voice loop, wake-word stream, TTS worker, and database."""
        self._stay_active_once = False
        self.set_state(AssistantState.APPLICATION_EXITING)
        self.stop_voice_listener()
        if (
            self._listener_thread is not None
            and self._listener_thread.is_alive()
            and threading.current_thread() != self._listener_thread
        ):
            self._listener_thread.join(timeout=2.0)
        self.tts.shutdown()
        self.db.close_all()
        logger.info("AssistantController shutdown completed.")

    def _wait_for_execution_or_tts_with_barge_in(self, exec_done: Optional[threading.Event] = None) -> Optional[str]:
        """
        While AURA is executing a task (PROCESSING) or speaking (SPEAKING), keeps offline
        Vosk barge-in listening active so saying 'stop', 'cancel', 'stop speaking', or
        'Hey Aura' interrupts the current work/speech immediately.
        """
        while (
            (exec_done is not None and not exec_done.is_set())
            or self._state == AssistantState.PROCESSING
            or self.tts.is_speaking
        ) and self._listener_running and self._state != AssistantState.APPLICATION_EXITING:
            if self._mic_muted or self._standby_stop_event.is_set():
                time.sleep(0.2)
                continue

            cur_txt = (self.tts.current_text or "").lower()
            suppress_ww = bool(
                (exec_done is None or exec_done.is_set())
                and self.tts.is_speaking
                and ("aura" in cur_txt and len(cur_txt) < 90)
            )

            phrase = self.local_wake_listener.wait_for_wake_word(
                self._barge_in_stop_event,
                barge_in=True,
                suppress_wake_words=suppress_ww,
            )
            if phrase and self._listener_running and not self._mic_muted:
                self.stop_speaking()
                if phrase in WakeWordDetector.BARGE_IN_STOP_PHRASES:
                    logger.info("Voice barge-in stopped active task/speech via '%s'.", phrase)
                    return None
                logger.info("Voice barge-in interrupted task/speech for next command via '%s'.", phrase)
                return phrase
        return None

    def _run_voice_command_with_barge_in(self, command_text: str) -> Optional[str]:
        """Executes voice command asynchronously while monitoring microphone for 'stop' or 'Hey Aura'."""
        exec_done = threading.Event()
        self._barge_in_stop_event.clear()

        def _worker():
            try:
                self.handle_user_input(command_text, is_voice=True, wake_word_verified=True)
            finally:
                exec_done.set()
                if not self.tts.is_speaking:
                    self._barge_in_stop_event.set()

        t = threading.Thread(target=_worker, daemon=True, name="Aura-Command-Exec")
        t.start()
        return self._wait_for_execution_or_tts_with_barge_in(exec_done=exec_done)

    def _voice_loop(self) -> None:
        pending_wake_phrase: Optional[str] = None
        while self._listener_running and self._state != AssistantState.APPLICATION_EXITING:
            try:
                # 1. Microphone Muted -> zero mic access
                if self._mic_muted or self._state == AssistantState.MICROPHONE_MUTED:
                    pending_wake_phrase = None
                    time.sleep(0.25)
                    continue

                # 2. Allow voice barge-in while any UI/background task is PROCESSING or TTS is SPEAKING
                if (self._state == AssistantState.PROCESSING or self.tts.is_speaking) and pending_wake_phrase is None:
                    self._barge_in_stop_event.clear()
                    barge_wake = self._wait_for_execution_or_tts_with_barge_in()
                    if barge_wake:
                        pending_wake_phrase = barge_wake
                    else:
                        time.sleep(0.1)
                        continue

                # 2b. Pre-calibrate STT ambient noise once before standby so first command isn't clipped
                if not self.stt._is_calibrated and not self._mic_muted and pending_wake_phrase is None:
                    self.stt.calibrate_ambient_noise(duration=0.5)

                # 3. If awaiting confirmation for a HIGH-risk action, beep & capture Yes/No cleanly
                if self._state == AssistantState.AWAITING_CONFIRMATION and self.permission_manager.get_pending():
                    self._play_acknowledgment_tone()
                    self.set_state(AssistantState.ACTIVE_LISTENING)
                    reply = self.stt.listen_once(
                        timeout=self.config.voice.command_listen_timeout,
                        phrase_time_limit=4.5,
                        stop_event=self._standby_stop_event,
                        confirmation_mode=True,
                    )
                    if reply and self._listener_running and not self._mic_muted:
                        barge = self._run_voice_command_with_barge_in(reply)
                        if barge:
                            pending_wake_phrase = barge
                    else:
                        self.permission_manager.clear_pending()
                        if self._listener_running and not self._mic_muted:
                            self.tts.speak("I did not hear confirmation, action cancelled.")
                            self.tts.wait_until_done(timeout=5.0)
                    if not pending_wake_phrase and not self._mic_muted and self._state not in (
                        AssistantState.BACKGROUND_STANDBY,
                        AssistantState.MICROPHONE_MUTED,
                        AssistantState.APPLICATION_EXITING,
                    ):
                        self.set_state(AssistantState.RETURN_TO_STANDBY)
                        self.set_state(AssistantState.BACKGROUND_STANDBY)
                    continue

                # 4. Local offline wake-word standby (NO cloud STT, NO LLM, NO command processing)
                if pending_wake_phrase is not None:
                    wake_phrase = pending_wake_phrase
                    pending_wake_phrase = None
                else:
                    if self._state != AssistantState.BACKGROUND_STANDBY:
                        self.set_state(AssistantState.BACKGROUND_STANDBY)
                    self._standby_cycle_event.clear()
                    wake_phrase = self.local_wake_listener.wait_for_wake_word(self._standby_cycle_event)
                    if self._standby_cycle_event.is_set() and not wake_phrase and not self._mic_muted:
                        # Woken up because UI/Dashboard started PROCESSING or SPEAKING -> loop to barge-in
                        continue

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
                    barge = self._run_voice_command_with_barge_in(command_text)
                    if barge:
                        pending_wake_phrase = barge

                    # If user said "Hey Aura, wake up" / "listen to me", stay in ACTIVE_LISTENING for next command
                    while (
                        self._stay_active_once
                        and not pending_wake_phrase
                        and self._listener_running
                        and not self._mic_muted
                        and self._state != AssistantState.APPLICATION_EXITING
                    ):
                        self._stay_active_once = False
                        self.set_state(AssistantState.ACTIVE_LISTENING)
                        followup_cmd = self.stt.listen_once(
                            timeout=self.config.voice.command_listen_timeout,
                            phrase_time_limit=self.config.voice.command_phrase_limit,
                            stop_event=self._standby_stop_event
                        )
                        if followup_cmd and self._listener_running and not self._mic_muted:
                            barge2 = self._run_voice_command_with_barge_in(followup_cmd)
                            if barge2:
                                pending_wake_phrase = barge2

                # 6. Return to standby unless already in standby, awaiting confirmation, muted, or exiting
                if (
                    not pending_wake_phrase
                    and self._state not in (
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
