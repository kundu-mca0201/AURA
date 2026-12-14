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
from aura.voice.wake_word import LocalWakeWordListener, WakeWordDetector
from aura.voice.text_to_speech import TTSEngine


class TestAuraCore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Silence hardware speaker playback during automated tests while keeping TTS queue/events active
        cls._orig_edge = TTSEngine._speak_edge_tts
        cls._orig_native = TTSEngine._speak_windows_native
        TTSEngine._speak_edge_tts = lambda self, text: True
        TTSEngine._speak_windows_native = lambda self, text: True

    @classmethod
    def tearDownClass(cls):
        TTSEngine._speak_edge_tts = cls._orig_edge
        TTSEngine._speak_windows_native = cls._orig_native

    def setUp(self):
        self.db = DatabaseManager()
        self.event_bus = get_event_bus()
        self.intent_engine = get_intent_engine()
        self.planner = get_task_planner()
        self.registry = get_tool_registry()
        self.executor = get_action_executor()
        self.perm_manager = get_permission_manager()
        self.perm_manager.clear_pending()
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
        self.perm_manager.clear_pending()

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

    def test_phase3_windows_startup_and_settings(self):
        """Verify StartupManager default disabled state, HKCU round-trip on isolated test key, and Settings UI."""
        import os
        import winreg
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from aura.app.startup_manager import StartupManager
        from aura.ui.settings import AuraSettingsWindow

        # Default real Windows startup must remain disabled unless explicitly enabled
        real_mgr = StartupManager()
        self.assertFalse(real_mgr.is_startup_enabled())

        test_key = r"Software\ProjectAURA_UnitTest_Run"
        mgr = StartupManager(reg_path=test_key, value_name="ProjectAURA_Test")
        try:
            self.assertFalse(mgr.is_startup_enabled())
            ok_en, _ = mgr.enable_startup()
            self.assertTrue(ok_en)
            self.assertTrue(mgr.is_startup_enabled())
            self.assertIn("main.py", mgr.get_registered_command())

            app = QApplication.instance() or QApplication([])
            settings_win = AuraSettingsWindow(startup_manager=mgr)
            self.assertTrue(settings_win.startup_checkbox.isChecked())

            ok_dis, _ = mgr.disable_startup()
            self.assertTrue(ok_dis)
            self.assertFalse(mgr.is_startup_enabled())
            settings_win.refresh_state()
            self.assertFalse(settings_win.startup_checkbox.isChecked())
            settings_win.close()
        finally:
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, test_key)
            except OSError:
                pass
            # Restore DB preference to False
            self.db.set_preference("launch_at_startup", False)

    def test_phase4_voice_lifecycle_commands(self):
        """Verify voice lifecycle commands (wake up, stop listening, sleep, hide/show, safe app exit)."""
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from aura.ui.floating_widget import FloatingOrbWidget

        # 1. Intent mapping verification (must NOT map to close_application or system_shutdown)
        for phrase in ("wake up", "listen to me"):
            r = self.intent_engine.parse_command(phrase)
            self.assertEqual(r.intent, "AURA_WAKE_UP")
            self.assertEqual(r.tasks[0].tool_name, "aura_wake_up")

        r_stop = self.intent_engine.parse_command("stop listening")
        self.assertEqual(r_stop.intent, "AURA_STOP_LISTENING")
        self.assertEqual(r_stop.tasks[0].tool_name, "aura_stop_listening")

        r_sleep = self.intent_engine.parse_command("go to sleep")
        self.assertEqual(r_sleep.intent, "AURA_GO_TO_SLEEP")
        self.assertEqual(r_sleep.tasks[0].tool_name, "aura_go_to_sleep")

        r_hide = self.intent_engine.parse_command("hide yourself")
        self.assertEqual(r_hide.intent, "AURA_HIDE_WIDGET")
        self.assertEqual(r_hide.tasks[0].tool_name, "aura_hide_widget")

        r_show = self.intent_engine.parse_command("show yourself")
        self.assertEqual(r_show.intent, "AURA_SHOW_WIDGET")
        self.assertEqual(r_show.tasks[0].tool_name, "aura_show_widget")

        for exit_phrase in ("turn yourself off", "shut yourself down", "close yourself"):
            r_exit = self.intent_engine.parse_command(exit_phrase)
            self.assertEqual(r_exit.intent, "AURA_EXIT")
            self.assertEqual(r_exit.tasks[0].tool_name, "aura_exit_application")

        # 2. Hide / Show widget via EventBus + Qt Signals
        app = QApplication.instance() or QApplication([])
        ctrl = AssistantController()
        widget = FloatingOrbWidget()
        widget.show_widget(expanded=False)
        self.assertTrue(widget.isVisible())

        ctrl.handle_user_input("Hey Aura, hide yourself", is_voice=True, wake_word_verified=False)
        app.processEvents()
        self.assertFalse(widget.isVisible())

        ctrl.handle_user_input("Hey Aura, show yourself", is_voice=True, wake_word_verified=False)
        app.processEvents()
        self.assertTrue(widget.isVisible())

        # 3. Voice-triggered exit emits LIFECYCLE_EXIT_APP and transitions to APPLICATION_EXITING
        exit_events = []
        def _on_exit(d):
            exit_events.append(d)
        self.event_bus.subscribe(AuraEvent.LIFECYCLE_EXIT_APP, _on_exit)
        try:
            ctrl.handle_user_input("Hey Aura, turn yourself off", is_voice=True, wake_word_verified=False)
            self.assertEqual(ctrl.state, AssistantState.APPLICATION_EXITING)
            self.assertEqual(len(exit_events), 1)
        finally:
            self.event_bus.unsubscribe(AuraEvent.LIFECYCLE_EXIT_APP, _on_exit)
            widget.close()
            ctrl.shutdown()

    def test_phase7_advanced_nlu_validation_and_dpapi(self):
        """Verify Phase 7 flexible English/Hindi/Hinglish NLU, rejection, clarification, LLM validation, and DPAPI."""
        # 1. Natural Hinglish / English commands
        r_vol = self.intent_engine.parse_command("Yaar awaaz thodi dheemi kar.")
        self.assertEqual(r_vol.tasks[0].tool_name, "adjust_volume")
        self.assertEqual(r_vol.tasks[0].parameters["delta"], -15)

        r_browser = self.intent_engine.parse_command("Mera browser chalu kar do.")
        self.assertEqual(r_browser.tasks[0].tool_name, "launch_application")
        self.assertEqual(r_browser.tasks[0].parameters["app_name"], "browser")

        r_pdf = self.intent_engine.parse_command("Kal jo PDF download ki thi wo dikhao.")
        self.assertEqual(r_pdf.tasks[0].tool_name, "open_latest_file")
        self.assertEqual(r_pdf.tasks[0].parameters["extension"], ".pdf")

        r_slow = self.intent_engine.parse_command("Mera laptop aaj bahut slow chal raha hai.")
        self.assertEqual(r_slow.tasks[0].tool_name, "get_system_diagnostics")

        r_focus = self.intent_engine.parse_command("I need to focus. Help me reduce distractions.")
        self.assertEqual(r_focus.tasks[0].tool_name, "mute_volume")

        r_bat_vol = self.intent_engine.parse_command("Can you check my battery and lower my volume?")
        self.assertEqual([t.tool_name for t in r_bat_vol.tasks], ["get_battery_status", "adjust_volume"])

        r_res = self.intent_engine.parse_command("Find my resume and open it.")
        self.assertEqual(r_res.tasks[0].tool_name, "search_and_open_file")
        self.assertEqual(r_res.tasks[0].parameters["keyword"], "resume")

        r_yt = self.intent_engine.parse_command("open YouTube and search DSA")
        self.assertEqual(r_yt.tasks[0].tool_name, "open_website")
        self.assertEqual(r_yt.tasks[1].tool_name, "search_web")
        self.assertEqual(r_yt.tasks[1].parameters["engine"], "youtube")

        r_q = self.intent_engine.parse_command("What is Python programming?")
        self.assertEqual(r_q.tasks[0].tool_name, "answer_from_web")

        # 2. Ambiguity clarification & gibberish/unsafe rejection
        r_clarify = self.intent_engine.parse_command("file kholo")
        self.assertEqual(r_clarify.decision, "CLARIFY")
        self.assertEqual(r_clarify.tasks, [])

        r_gibberish = self.intent_engine.parse_command("8 karod se start hai")
        self.assertEqual(r_gibberish.decision, "REJECT")
        self.assertEqual(r_gibberish.tasks, [])

        r_unsafe = self.intent_engine.parse_command("format c drive now")
        self.assertEqual(r_unsafe.decision, "REJECT")
        self.assertEqual(r_unsafe.tasks, [])

        # 3. Strict LLM task validation (never allow unregistered tools or missing required params)
        bad_steps, bad_ok = self.planner._validate_llm_tasks([{"tool_name": "run_arbitrary_shell", "parameters": {"cmd": "dir"}}])
        self.assertFalse(bad_ok)
        self.assertEqual(bad_steps, [])

        missing_steps, missing_ok = self.planner._validate_llm_tasks([{"tool_name": "launch_application", "parameters": {}}])
        self.assertFalse(missing_ok)

        good_steps, good_ok = self.planner._validate_llm_tasks([{"tool_name": "set_volume", "parameters": {"level": 30}}])
        self.assertTrue(good_ok)
        self.assertEqual(good_steps[0].tool_name, "set_volume")

        # 4. DPAPI credential encryption round-trip
        from aura.security.credential_store import CredentialStore
        tmp_secret = Path(tempfile.gettempdir()) / "aura_test_secrets.dpapi.json"
        try:
            cs = CredentialStore(store_path=tmp_secret)
            cs.set_secret("GEMINI_API_KEY", "test-secret-value-123")
            raw_file = tmp_secret.read_text(encoding="utf-8")
            self.assertNotIn("test-secret-value-123", raw_file)
            self.assertEqual(cs.get_secret("GEMINI_API_KEY"), "test-secret-value-123")
            cs.delete_secret("GEMINI_API_KEY")
            self.assertEqual(cs.get_secret("GEMINI_API_KEY"), "")
        finally:
            tmp_secret.unlink(missing_ok=True)

    def test_screen_and_pdf_summarizer(self):
        """Verify PDF multi-page extraction, screen/tab intent mapping, and Summary UI."""
        import os
        import reportlab.pdfgen.canvas as rl_canvas
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from aura.ai.summarizer import ScreenAndDocumentSummarizer
        from aura.ui.summary_popup import AuraSummaryWindow

        # 1. Intent mapping for screen, Chrome tab, natural questions, and PDF
        for s_phrase in (
            "summarise this screen",
            "chrome tab summarize karo",
            "is page ko summarize karo",
            "summarize",
            "what is on my screen",
            "ye kya cheez hai screen par",
        ):
            r = self.intent_engine.parse_command(s_phrase)
            self.assertEqual(r.tasks[0].tool_name, "summarize_active_screen")

        for p_phrase in ("is pdf ko summarize karo", "is pdf ka kya kaam hai"):
            r_pdf = self.intent_engine.parse_command(p_phrase)
            self.assertEqual(r_pdf.tasks[0].tool_name, "summarize_pdf")
        r_res_pdf = self.intent_engine.parse_command("resume pdf summarize karo")
        self.assertEqual(r_res_pdf.tasks[0].tool_name, "summarize_pdf")
        self.assertEqual(r_res_pdf.tasks[0].parameters["keyword"], "resume")

        # Ensure _find_pdf_file does NOT silently hijack active-screen analysis when a different PDF isn't on disk
        self.assertIsNone(
            ScreenAndDocumentSummarizer._find_pdf_file(
                window_title="nonexistent_online_paper.pdf - Google Chrome",
                allow_latest_fallback=False,
            )
        )

        # 2. Multi-page PDF extraction & summarization
        app = QApplication.instance() or QApplication([])
        tmp_pdf = Path(tempfile.gettempdir()) / "aura_multi_summary_test.pdf"
        events = []
        self.event_bus.subscribe(AuraEvent.SUMMARY_READY, lambda d: events.append(d))
        try:
            cv = rl_canvas.Canvas(str(tmp_pdf))
            cv.drawString(72, 720, "Project AURA is an AI powered Windows desktop assistant built with Python and PySide6.")
            cv.showPage()
            cv.drawString(72, 720, "It supports local wake word standby, safe tool automation, and multi page PDF summarization.")
            cv.showPage()
            cv.save()

            ok, msg = ScreenAndDocumentSummarizer.summarize_pdf(filepath=str(tmp_pdf), language="en")
            self.assertTrue(ok)
            self.assertIn("2-page PDF document", msg)
            self.assertNotIn("Yeh ", msg)
            self.assertEqual(len(events), 1)
            self.assertIn("2 pages", events[0]["source_type"])
            self.assertIn("AURA", events[0]["summary"])

            ok_hi, msg_hi = ScreenAndDocumentSummarizer.summarize_pdf(filepath=str(tmp_pdf), language="hi")
            self.assertTrue(ok_hi)
            self.assertIn("Yeh 2 page ki", msg_hi)

            win = AuraSummaryWindow()
            win.show_summary(events[0]["title"], events[0]["source_type"], events[0]["summary"])
            self.assertIn("AURA", win.body.toPlainText())

            # 3. Stop Summarising intent + UI stop control
            for stop_phrase in ("stop summarizing", "stop summarising", "bolna band karo", "stop"):
                r_stop = self.intent_engine.parse_command(stop_phrase)
                self.assertEqual(r_stop.tasks[0].tool_name, "aura_stop_speaking")

            win._update_stop_button(True)
            self.assertTrue(win.stop_speaking_btn.isEnabled())
            self.assertIn("Stop", win.stop_speaking_btn.text())

            self.controller.set_state(AssistantState.SPEAKING)
            win.stop_speaking_btn.click()
            app.processEvents()
            self.assertFalse(win.stop_speaking_btn.isEnabled())
            self.assertFalse(self.controller.tts.is_speaking)
            self.assertEqual(self.controller.state, AssistantState.BACKGROUND_STANDBY)
            win.close()
        finally:
            tmp_pdf.unlink(missing_ok=True)

    def test_bilingual_response_matching(self):
        """Verify English commands receive English responses and Hindi/Hinglish commands receive Hindi/Hinglish responses."""
        from aura.ai.language import detect_user_language

        self.assertEqual(detect_user_language("Open Chrome and set volume to 30 percent"), "en")
        self.assertEqual(detect_user_language("Summarize this screen"), "en")
        self.assertEqual(detect_user_language("What can you do?"), "en")
        self.assertEqual(detect_user_language("Chrome kholo aur volume 30 percent kar do"), "hi")
        self.assertEqual(detect_user_language("Is screen ko summarize karo"), "hi")
        self.assertEqual(detect_user_language("मेरी मदद करो"), "hi")

        # English inputs must respond cleanly in English
        r_en_open = self.intent_engine.parse_command("Open Chrome")
        self.assertEqual(r_en_open.response_template, "Opened Chrome")

        r_en_vol = self.intent_engine.parse_command("Set volume to 30 percent")
        self.assertEqual(r_en_vol.response_template, "Volume set to 30 percent")

        r_en_sum = self.intent_engine.parse_command("Summarize this screen")
        self.assertEqual(r_en_sum.tasks[0].parameters.get("language"), "en")

        r_en_rej = self.intent_engine.parse_command("blargle123")
        self.assertEqual(r_en_rej.decision, "REJECT")
        self.assertIn("did not recognize", r_en_rej.response_template)

        # Hindi / Hinglish inputs must respond in Hindi / Hinglish
        r_hi_open = self.intent_engine.parse_command("Chrome kholo")
        self.assertEqual(r_hi_open.response_template, "Chrome open kar diya")

        r_hi_sum = self.intent_engine.parse_command("Is screen ko summarize karo")
        self.assertEqual(r_hi_sum.tasks[0].parameters.get("language"), "hi")

    def test_voice_barge_in_and_self_check(self):
        """Verify voice barge-in phrases during speech and explicit English/Hindi self-check."""
        listener = LocalWakeWordListener()
        for phrase in ("stop speaking", "stop summarizing", "stop aura", "hey aura"):
            ok, matched = listener.match_phrase(
                phrase,
                extra_phrases=WakeWordDetector.BARGE_IN_STOP_PHRASES,
            )
            self.assertTrue(ok)
            self.assertEqual(matched, phrase)

        # Ensure Vosk recognizer builds cleanly with barge-in stop grammar enabled
        model = listener._load_model()
        rec = listener._create_recognizer(model, 16000, extra_phrases=WakeWordDetector.BARGE_IN_STOP_PHRASES)
        self.assertIsNotNone(rec)

        # Self-check announces what AURA is checking in English or Hindi
        res_en = self.controller.handle_user_input("test yourself", is_voice=False)
        self.assertIn("I am checking AURA core systems", res_en)

        res_hi = self.controller.handle_user_input("khud ko test karo", is_voice=False)
        self.assertIn("Main abhi AURA ke core systems check kar rahi hoon", res_hi)

    def test_full_laptop_and_network_controls(self):
        """Verify portable network, brightness, window, folder, and safe HIGH/CRITICAL controls."""
        import shutil
        from aura.automation.network_controls import NetworkControls
        from aura.automation.system_controls import SystemControls
        from aura.automation.file_manager import FileManager

        # 1. Intent mappings across network, display, window, media, file & power controls
        intent_expectations = [
            ("check network status", "get_network_status"),
            ("wifi band karo", "toggle_wifi"),
            ("turn bluetooth on", "toggle_bluetooth"),
            ("open hotspot settings", "open_network_settings"),
            ("flush dns", "flush_dns_and_renew"),
            ("set brightness to 70 percent", "set_brightness"),
            ("brightness badhao", "adjust_brightness"),
            ("minimize all windows", "manage_window"),
            ("switch to chrome", "manage_window"),
            ("take screenshot", "take_screenshot"),
            ("read clipboard", "clipboard_action"),
            ("next song", "media_control"),
            ("desktop par aura_unit_test_dir folder banao", "create_folder"),
            ("list files in downloads", "list_folder_files"),
            ("delete file temp.txt", "delete_file"),
            ("shutdown laptop", "system_shutdown"),
        ]
        for phrase, expected_tool in intent_expectations:
            r = self.intent_engine.parse_command(phrase)
            self.assertGreaterEqual(len(r.tasks), 1, msg=f"No task parsed for '{phrase}'")
            self.assertEqual(r.tasks[0].tool_name, expected_tool, msg=f"Wrong tool for '{phrase}'")

        # 2. Live portable checks (network status + window listing + folder create/cleanup)
        net_ok, net_msg = NetworkControls.get_network_status(language="en")
        self.assertTrue(net_ok)
        self.assertIn("Local IP", net_msg)

        win_ok, win_msg = SystemControls.manage_window("list", language="en")
        self.assertTrue(win_ok)
        self.assertIn("Open windows", win_msg)

        test_dir = FileManager.get_folder_path("desktop") / "aura_unit_test_dir"
        try:
            mk_ok, _ = FileManager.create_folder("aura_unit_test_dir", "desktop", language="en")
            self.assertTrue(mk_ok)
            self.assertTrue(test_dir.exists())
        finally:
            if test_dir.exists():
                shutil.rmtree(test_dir, ignore_errors=True)

        # 3. HIGH risk requires confirmation; CRITICAL remains blocked
        for high_tool in ("flush_dns_and_renew", "system_shutdown", "system_restart", "system_sleep", "delete_file"):
            ok_high, _ = self.perm_manager.validate_action(high_tool, {"filepath": "x"}, user_confirmed=False)
            self.assertFalse(ok_high)
            self.perm_manager.clear_pending()

        ok_crit, crit_msg = self.perm_manager.validate_action("run_shell_command", {"cmd": "dir"}, user_confirmed=True)
        self.assertFalse(ok_crit)
        self.assertIn("CRITICAL", crit_msg)

    def test_mid_task_bare_stop_cancellation(self):
        """Verify bare 'stop'/'cancel' aborts active tasks and barge-in grammar recognizes 'stop'."""
        from aura.core.cancellation import request_cancel, clear_cancel, is_cancelled

        listener = LocalWakeWordListener()
        ok, phrase = listener.match_phrase("stop", extra_phrases=WakeWordDetector.BARGE_IN_STOP_PHRASES)
        self.assertTrue(ok)
        self.assertEqual(phrase, "stop")

        ok_ww_stop, phrase_ww_stop = listener.match_phrase("hey aura stop", extra_phrases=WakeWordDetector.BARGE_IN_STOP_PHRASES)
        self.assertTrue(ok_ww_stop)
        self.assertIn(phrase_ww_stop, WakeWordDetector.BARGE_IN_STOP_PHRASES)

        ok_can, phrase_can = listener.match_phrase("cancel", extra_phrases=WakeWordDetector.BARGE_IN_STOP_PHRASES)
        self.assertTrue(ok_can)
        self.assertEqual(phrase_can, "cancel")

        # Calling stop_speaking() cancels an active task flag and returns state cleanly to standby
        clear_cancel()
        self.controller.set_state(AssistantState.PROCESSING)
        self.controller.stop_speaking()
        self.assertTrue(is_cancelled())
        self.assertEqual(self.controller.state, AssistantState.BACKGROUND_STANDBY)
        clear_cancel()

    def test_uia_settings_and_button_access_intents(self):
        """Verify direct toggle/button intents (Airplane mode, Hotspot, Night light, Dark mode, UI click) never fall back to open-only."""
        cases = [
            ("turn on the airplane mode on", "toggle_airplane_mode", {"enabled": True}),
            ("airplane mode on karo", "toggle_airplane_mode", {"enabled": True}),
            ("turn off airplane mode", "toggle_airplane_mode", {"enabled": False}),
            ("turn on mobile hotspot", "toggle_hotspot", {"enabled": True}),
            ("hotspot band karo", "toggle_hotspot", {"enabled": False}),
            ("turn on night light", "toggle_night_light", {"enabled": True}),
            ("night light off karo", "toggle_night_light", {"enabled": False}),
            ("turn on dark mode", "toggle_dark_mode", {"enabled": True}),
            ("light mode on karo", "toggle_dark_mode", {"enabled": False}),
            ("click Refresh", "click_ui_control", {"control_name": "refresh", "desired_state": None}),
            ("Save button par click karo", "click_ui_control", {"control_name": "save button", "desired_state": None}),
            ("turn off location", "click_ui_control", {"control_name": "location", "desired_state": False}),
        ]
        for phrase, expected_tool, expected_params in cases:
            res = self.intent_engine.parse_command(phrase)
            self.assertEqual(res.tasks[0].tool_name, expected_tool, msg=f"Failed for '{phrase}'")
            for k, v in expected_params.items():
                self.assertEqual(res.tasks[0].parameters.get(k), v, msg=f"Param '{k}' mismatch for '{phrase}'")

        # Ensure 'open hotspot settings' still opens settings when explicitly asked
        res_open = self.intent_engine.parse_command("open hotspot settings")
        self.assertEqual(res_open.tasks[0].tool_name, "open_network_settings")

    def test_whatsapp_chat_message_and_call_intents(self):
        """Verify multi-step WhatsApp open/chat/send/call parsing and HIGH-risk confirmation gate."""
        # 1. Exact user scenario: multi-step open WhatsApp + open chat + send message
        plan = self.planner.create_plan("open WhatsApp, open chat Mangal Singh and send message hi")
        self.assertTrue(plan.is_multistep)
        names = [s.tool_name for s in plan.steps]
        self.assertEqual(names, ["launch_application", "open_whatsapp_chat", "send_whatsapp_message"])
        self.assertEqual(plan.steps[1].parameters["recipient"], "Mangal Singh")
        self.assertEqual(plan.steps[2].parameters["recipient"], "Mangal Singh")
        self.assertEqual(plan.steps[2].parameters["message"], "hi")

        # 2. Without comma: still opens chat & carries recipient into send_whatsapp_message
        plan_nocomma = self.planner.create_plan("open WhatsApp open chat Mangal Singh and send message hi")
        self.assertEqual([s.tool_name for s in plan_nocomma.steps], ["open_whatsapp_chat", "send_whatsapp_message"])
        self.assertEqual(plan_nocomma.steps[1].parameters["recipient"], "Mangal Singh")

        # 3. Single-sentence message & voice/video call
        r_msg = self.intent_engine.parse_command("send message hello to Mangal Singh")
        self.assertEqual(r_msg.tasks[0].tool_name, "send_whatsapp_message")
        self.assertEqual(r_msg.tasks[0].parameters["recipient"], "Mangal Singh")
        self.assertEqual(r_msg.tasks[0].parameters["message"], "hello")

        r_short_send = self.intent_engine.parse_command("send hi to Priyanshu GL")
        self.assertEqual(r_short_send.tasks[0].tool_name, "send_whatsapp_message")
        self.assertEqual(r_short_send.tasks[0].parameters["recipient"], "Priyanshu GL")
        self.assertEqual(r_short_send.tasks[0].parameters["message"], "hi")

        r_hi_send = self.intent_engine.parse_command("Mangal ko WhatsApp par hi bhejo")
        self.assertEqual(r_hi_send.tasks[0].tool_name, "send_whatsapp_message")
        self.assertEqual(r_hi_send.tasks[0].parameters["recipient"], "Mangal")
        self.assertEqual(r_hi_send.tasks[0].parameters["message"], "hi")

        plan_msg_verb = self.planner.create_plan("open WhatsApp and message hi to Mangal bhai")
        self.assertEqual([s.tool_name for s in plan_msg_verb.steps], ["launch_application", "send_whatsapp_message"])
        self.assertEqual(plan_msg_verb.steps[1].parameters["recipient"], "Mangal bhai")
        self.assertEqual(plan_msg_verb.steps[1].parameters["message"], "hi")

        r_msg_pair = self.intent_engine.parse_command("message Priyanshu hello")
        self.assertEqual(r_msg_pair.tasks[0].tool_name, "send_whatsapp_message")
        self.assertEqual(r_msg_pair.tasks[0].parameters["recipient"], "Priyanshu")
        self.assertEqual(r_msg_pair.tasks[0].parameters["message"], "hello")

        r_in_wa = self.intent_engine.parse_command("send hello bhaiya to Mangal bhai in WhatsApp")
        self.assertEqual(r_in_wa.tasks[0].tool_name, "send_whatsapp_message")
        self.assertEqual(r_in_wa.tasks[0].parameters["recipient"], "Mangal bhai")
        self.assertEqual(r_in_wa.tasks[0].parameters["message"], "hello bhaiya")

        r_msg_to_say = self.intent_engine.parse_command("send a message to Mangal saying hi")
        self.assertEqual(r_msg_to_say.tasks[0].tool_name, "send_whatsapp_message")
        self.assertEqual(r_msg_to_say.tasks[0].parameters["recipient"], "Mangal")
        self.assertEqual(r_msg_to_say.tasks[0].parameters["message"], "hi")

        r_msg_ko_bol = self.intent_engine.parse_command("Mangal bhai ko message karo ki hello")
        self.assertEqual(r_msg_ko_bol.tasks[0].tool_name, "send_whatsapp_message")
        self.assertEqual(r_msg_ko_bol.tasks[0].parameters["recipient"], "Mangal bhai")
        self.assertEqual(r_msg_ko_bol.tasks[0].parameters["message"], "hello")

        r_call = self.intent_engine.parse_command("call Mangal on WhatsApp")
        self.assertEqual(r_call.tasks[0].tool_name, "call_whatsapp_contact")
        self.assertEqual(r_call.tasks[0].parameters["recipient"], "Mangal")
        self.assertFalse(r_call.tasks[0].parameters["video"])

        r_vcall = self.intent_engine.parse_command("video call Mangal on WhatsApp")
        self.assertEqual(r_vcall.tasks[0].tool_name, "call_whatsapp_contact")
        self.assertTrue(r_vcall.tasks[0].parameters["video"])

        # Compound and direct bare 'call <person>' without repeating 'on WhatsApp'
        plan_call = self.planner.create_plan("open WhatsApp and call Mangal Singh")
        self.assertEqual([s.tool_name for s in plan_call.steps], ["launch_application", "call_whatsapp_contact"])
        self.assertEqual(plan_call.steps[1].parameters["recipient"], "Mangal Singh")

        r_bare_call = self.intent_engine.parse_command("call Mangal Singh")
        self.assertEqual(r_bare_call.tasks[0].tool_name, "call_whatsapp_contact")
        self.assertEqual(r_bare_call.tasks[0].parameters["recipient"], "Mangal Singh")

        # 4. Sending message and placing call MUST require explicit HIGH-risk confirmation
        ok_send, send_prompt = self.perm_manager.validate_action(
            "send_whatsapp_message", {"recipient": "Mangal Singh", "message": "hi"}, user_confirmed=False
        )
        self.assertFalse(ok_send)
        self.assertIn("Mangal Singh", send_prompt)
        self.assertIn("hi", send_prompt)
        self.perm_manager.clear_pending()

        ok_call, call_prompt = self.perm_manager.validate_action(
            "call_whatsapp_contact", {"recipient": "Mangal", "video": False}, user_confirmed=False
        )
        self.assertFalse(ok_call)
        self.assertIn("Mangal", call_prompt)
        self.perm_manager.clear_pending()

        # 5. Offline Vosk confirmation grammar reliably decodes short 'Yes' reply
        import speech_recognition as sr
        yes_wav = Path(tempfile.gettempdir()) / "aura_yes_confirm_test.wav"
        try:
            ps_yes = (
                "Add-Type -AssemblyName System.Speech\n"
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
                "$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo("
                "16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, "
                "[System.Speech.AudioFormat.AudioChannel]::Mono)\n"
                f"$s.SetOutputToWaveFile('{yes_wav}', $fmt)\n"
                "$s.Speak('Yes')\n"
                "$s.Dispose()\n"
            )
            enc_yes = base64.b64encode(ps_yes.encode("utf-16-le")).decode("ascii")
            subprocess.run(["powershell", "-NoProfile", "-EncodedCommand", enc_yes], check=True)
            with wave.open(str(yes_wav), "rb") as wf:
                raw_pcm = wf.readframes(wf.getnframes())
            audio_obj = sr.AudioData(raw_pcm, 16000, 2)
            decoded = self.controller.stt._transcribe_offline_vosk(audio_obj, confirmation_mode=True)
            self.assertEqual(decoded, "yes")
        finally:
            yes_wav.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()

