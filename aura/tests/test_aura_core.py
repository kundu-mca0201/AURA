"""
Unit and Integration Test Suite for Project AURA.
Tests intent understanding, multi-step planning, tool execution, session management,
security permissions, and database persistence.
"""

import sys
import json
import wave
import base64
import tempfile
import subprocess
import unittest
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from aura.database.db_manager import DatabaseManager
from aura.database.models import ActivityLogEntry
from aura.core.event_bus import get_event_bus, AuraEvent
from aura.core.session_manager import SessionManager
from aura.ai.intent_engine import get_intent_engine
from aura.ai.task_planner import get_task_planner
from aura.automation.tool_registry import get_tool_registry
from aura.automation.action_executor import get_action_executor
from aura.security.risk_classifier import RiskClassifier, RiskLevel
from aura.security.permission_manager import get_permission_manager
from aura.core.assistant_controller import (
    get_assistant_controller,
    AssistantController,
    AssistantState,
)
from aura.voice.wake_word import LocalWakeWordListener


class TestAuraCore(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseManager()
        self.event_bus = get_event_bus()
        self.intent_engine = get_intent_engine()
        self.planner = get_task_planner()
        self.registry = get_tool_registry()
        self.executor = get_action_executor()
        self.perm_manager = get_permission_manager()
        self.controller = get_assistant_controller()

    def test_database_operations(self):
        """Verify activity logging and query in SQLite."""
        entry = ActivityLogEntry(
            user_command="test command",
            intent="TEST_INTENT",
            actions_json="[]",
            result_status="SUCCESS",
            result_message="Test executed",
            execution_time_ms=12.5
        )
        row_id = self.db.log_activity(entry)
        self.assertGreater(row_id, 0)

        recent = self.db.get_recent_activities(limit=5)
        self.assertTrue(any(r["user_command"] == "test command" for r in recent))

    def test_event_bus(self):
        """Verify publish-subscribe event dispatching."""
        received = []
        def handler(data):
            received.append(data)

        self.event_bus.subscribe(AuraEvent.COMMAND_RECEIVED, handler)
        self.event_bus.publish(AuraEvent.COMMAND_RECEIVED, {"command": "hello aura"})
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]["command"], "hello aura")
        self.event_bus.unsubscribe(AuraEvent.COMMAND_RECEIVED, handler)

    def test_natural_language_intent_parsing(self):
        """Verify varied English and Hinglish command interpretations."""
        # 1. WhatsApp kholo
        res1 = self.intent_engine.parse_command("WhatsApp kholo")
        self.assertEqual(res1.intent, "LAUNCH_APPLICATION")
        self.assertEqual(res1.tasks[0].tool_name, "launch_application")
        self.assertIn("whatsapp", res1.tasks[0].parameters["app_name"].lower())

        # 2. Volume thoda kam kar do
        res2 = self.intent_engine.parse_command("volume thoda kam kar do")
        self.assertEqual(res2.intent, "DECREASE_VOLUME")
        self.assertEqual(res2.tasks[0].tool_name, "adjust_volume")
        self.assertEqual(res2.tasks[0].parameters["delta"], -15)

        # 3. Volume 20 percent kar do
        res3 = self.intent_engine.parse_command("volume 20 percent kar do")
        self.assertEqual(res3.intent, "SET_VOLUME")
        self.assertEqual(res3.tasks[0].tool_name, "set_volume")
        self.assertEqual(res3.tasks[0].parameters["level"], 20)

        # 4. Search on YouTube
        res4 = self.intent_engine.parse_command("YouTube par Java DSA search karo")
        self.assertEqual(res4.intent, "SEARCH_WEB")
        self.assertEqual(res4.tasks[0].tool_name, "search_web")
        self.assertEqual(res4.tasks[0].parameters["engine"], "youtube")
        self.assertIn("java dsa", res4.tasks[0].parameters["query"].lower())

        # 5. Resume find karke open karo
        res5 = self.intent_engine.parse_command("Mera resume find karke open karo")
        self.assertEqual(res5.intent, "SEARCH_AND_OPEN_FILE")
        self.assertEqual(res5.tasks[0].tool_name, "search_and_open_file")
        self.assertEqual(res5.tasks[0].parameters["keyword"], "resume")

        # 6. Latest document in downloads
        res6 = self.intent_engine.parse_command("Mere downloads folder mein latest document kholo")
        self.assertEqual(res6.intent, "OPEN_LATEST_FILE")
        self.assertEqual(res6.tasks[0].tool_name, "open_latest_file")
        self.assertEqual(res6.tasks[0].parameters["folder"], "downloads")

        # 7. Laptop status / uptime
        res7 = self.intent_engine.parse_command("Aaj laptop par kitna time spend kiya?")
        self.assertEqual(res7.intent, "GET_SYSTEM_STATUS")
        self.assertEqual(res7.tasks[0].tool_name, "get_system_status")

    def test_multistep_command_planning(self):
        """Verify compound multi-step commands."""
        compound = "Chrome kholo, YouTube par Java DSA search karo aur volume 20 percent kar do"
        plan = self.planner.create_plan(compound)
        self.assertTrue(plan.is_multistep)
        self.assertGreaterEqual(len(plan.steps), 3)

        tool_names = [s.tool_name for s in plan.steps]
        self.assertIn("launch_application", tool_names)
        self.assertIn("search_web", tool_names)
        self.assertIn("set_volume", tool_names)

    def test_session_follow_up_context(self):
        """Verify conversational session retains context within follow-up window."""
        session = SessionManager(follow_up_timeout=1.0)
        self.assertFalse(session.is_in_follow_up_window())

        session.touch()
        self.assertTrue(session.is_in_follow_up_window())

        session.add_turn("Chrome kholo", "LAUNCH_APPLICATION", "Chrome open kar diya", [])
        ctx = session.get_recent_context()
        self.assertEqual(len(ctx), 1)
        self.assertEqual(ctx[0]["user"], "Chrome kholo")

    def test_security_risk_and_permission_manager(self):
        """Verify high risk operations require confirmation."""
        # LOW risk should be permitted immediately
        allowed, reason = self.perm_manager.validate_action("get_battery_status", {}, user_confirmed=False)
        self.assertTrue(allowed)

        # HIGH risk requires confirmation
        allowed_high, prompt = self.perm_manager.validate_action("lock_workstation", {}, user_confirmed=False)
        self.assertFalse(allowed_high)
        self.assertIn("confirm", prompt.lower())

        # When confirmed by user, high risk is allowed
        allowed_confirmed, _ = self.perm_manager.validate_action("lock_workstation", {}, user_confirmed=True)
        self.assertTrue(allowed_confirmed)

    def test_end_to_end_controller_execution(self):
        """Verify complete assistant controller execution cycle."""
        # Test battery status query returns real percentage / power info
        response = self.controller.handle_user_input("kitna charging hai", is_voice=False)
        self.assertTrue(len(response) > 0)
        self.assertTrue("%" in response or "ac power" in response.lower())

        # Test volume query returns actual numeric percentage
        vol_response = self.controller.handle_user_input("check volume", is_voice=False)
        self.assertIn("volume", vol_response.lower())
        self.assertIn("%", vol_response)

    def test_phase1_privacy_wake_word_and_state_machine(self):
        """Verify Phase 1 privacy gate, local wake-word matching, mute, and state machine."""
        ctrl = AssistantController()
        self.assertEqual(ctrl.state, AssistantState.BACKGROUND_STANDBY)

        # Normal conversation without wake word must be ignored in voice mode
        ignored = ctrl.handle_user_input("open notepad", is_voice=True, wake_word_verified=False)
        self.assertEqual(ignored, "")
        self.assertEqual(ctrl.state, AssistantState.BACKGROUND_STANDBY)

        # Wake-word + command in voice mode must execute
        res = ctrl.handle_user_input("Hey Aura, battery status batao", is_voice=True, wake_word_verified=False)
        self.assertIn("battery", res.lower())

        # Local wake-word phrase matching
        listener = LocalWakeWordListener()
        self.assertTrue(listener.match_phrase("hey aura")[0])
        self.assertTrue(listener.match_phrase("aura")[0])
        self.assertFalse(listener.match_phrase("hello friend how are you")[0])

        # Wait for TTS then verify mute/unmute transitions
        ctrl.tts.wait_until_done(timeout=10.0)
        ctrl.mute_microphone()
        self.assertEqual(ctrl.state, AssistantState.MICROPHONE_MUTED)
        self.assertTrue(ctrl.is_microphone_muted)

        ctrl.unmute_microphone()
        self.assertEqual(ctrl.state, AssistantState.BACKGROUND_STANDBY)
        self.assertFalse(ctrl.is_microphone_muted)

        # Verify valid vs invalid transitions on exit
        self.assertTrue(ctrl.set_state(AssistantState.WAKE_WORD_DETECTED))
        self.assertTrue(ctrl.set_state(AssistantState.ACTIVE_LISTENING))
        self.assertTrue(ctrl.set_state(AssistantState.APPLICATION_EXITING))
        self.assertFalse(ctrl.set_state(AssistantState.BACKGROUND_STANDBY))
        ctrl.tts.shutdown()

    def test_phase1_vosk_model_and_wake_word_audio(self):
        """Verify local Vosk wake-word model detects 'Hey Aura' and ignores normal speech offline."""
        listener = LocalWakeWordListener()
        self.assertTrue(listener.is_model_available())
        model = listener._load_model()

        def synth_wav(text: str, path: Path) -> None:
            ps = (
                "Add-Type -AssemblyName System.Speech\n"
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
                "$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo("
                "16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, "
                "[System.Speech.AudioFormat.AudioChannel]::Mono)\n"
                f"$s.SetOutputToWaveFile('{path}', $fmt)\n"
                f"$s.Speak('{text}')\n"
                "$s.Dispose()\n"
            )
            enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
            subprocess.run(["powershell", "-NoProfile", "-EncodedCommand", enc], check=True)

        def decode_wav(path: Path):
            rec = listener._create_recognizer(model, 16000)
            with wave.open(str(path), "rb") as wf:
                while True:
                    data = wf.readframes(3200)
                    if not data:
                        break
                    if rec.AcceptWaveform(data):
                        txt = json.loads(rec.Result()).get("text", "")
                    else:
                        txt = json.loads(rec.PartialResult()).get("partial", "")
                    ok, phrase = listener.match_phrase(txt)
                    if ok:
                        return phrase
                final_txt = json.loads(rec.FinalResult()).get("text", "")
                ok, phrase = listener.match_phrase(final_txt)
                return phrase if ok else None

        tmp = Path(tempfile.gettempdir())
        wake_wav = tmp / "aura_unit_wake.wav"
        normal_wav = tmp / "aura_unit_normal.wav"
        try:
            try:
                synth_wav("Hey Aura", wake_wav)
                synth_wav("Today we are writing python code in the office", normal_wav)
            except subprocess.CalledProcessError:
                # Sandboxed environments lack System.Speech voices; test silence/PCM recognizer creation
                rec = listener._create_recognizer(model, 16000)
                self.assertTrue(listener._use_grammar)
                rec.AcceptWaveform(b"\x00" * 6400)
                final_txt = json.loads(rec.FinalResult()).get("text", "")
                self.assertFalse(listener.match_phrase(final_txt)[0])
                return

            self.assertIsNotNone(decode_wav(wake_wav))
            self.assertIsNone(decode_wav(normal_wav))
        finally:
            wake_wav.unlink(missing_ok=True)
            normal_wav.unlink(missing_ok=True)

    def test_phase2_floating_orb_collapse_expand_and_hide(self):
        """Verify FloatingOrbWidget starts as compact circle, expands on call, collapses, and hides without stopping AURA."""
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from aura.ui.floating_widget import FloatingOrbWidget

        app = QApplication.instance() or QApplication([])
        hidden_called = []
        widget = FloatingOrbWidget(on_hide_callback=lambda: hidden_called.append(True))

        # Starts collapsed as small circle (72x72) with command input hidden
        self.assertFalse(widget._expanded)
        self.assertEqual(widget.width(), FloatingOrbWidget.COLLAPSED_W)
        self.assertEqual(widget.height(), FloatingOrbWidget.COLLAPSED_H)
        self.assertTrue(widget.cmd_input.isHidden())

        # Expand to full panel (360x120)
        widget.expand_panel()
        self.assertTrue(widget._expanded)
        self.assertEqual(widget.width(), FloatingOrbWidget.EXPANDED_W)
        self.assertEqual(widget.height(), FloatingOrbWidget.EXPANDED_H)
        self.assertFalse(widget.cmd_input.isHidden())

        # Collapse back to circle
        widget.collapse_to_orb()
        self.assertFalse(widget._expanded)
        self.assertEqual(widget.width(), FloatingOrbWidget.COLLAPSED_W)
        self.assertTrue(widget.cmd_input.isHidden())

        # Hide to tray callback fires while controller keeps running
        widget.hide_to_background()
        self.assertEqual(hidden_called, [True])
        self.assertNotEqual(self.controller.state, AssistantState.APPLICATION_EXITING)

        # Toggle visibility (show -> hide -> show) and hotkey filter
        from aura.ui.hotkey_manager import GlobalHotkeyManager, WM_HOTKEY
        widget.show_widget(expanded=False)
        self.assertTrue(widget.isVisible())
        widget.toggle_visibility()
        self.assertFalse(widget.isVisible())
        widget.toggle_visibility()
        self.assertTrue(widget.isVisible())

        hk = GlobalHotkeyManager(app, widget.toggle_visibility)
        self.assertEqual(hk.shortcut_label, "Ctrl+Alt+A")
        widget.close()


if __name__ == "__main__":
    unittest.main()

