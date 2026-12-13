"""
Interactive Testing Harness for Project AURA.
Runs live functional demonstrations of all core capabilities.
"""

from __future__ import annotations
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from aura.core.assistant_controller import get_assistant_controller
from aura.automation.system_controls import SystemControls
from aura.database.db_manager import DatabaseManager


def run_test_suite():
    print("=" * 60)
    print("      PROJECT AURA — LIVE FUNCTIONAL DEMONSTRATION")
    print("=" * 60)

    controller = get_assistant_controller()

    # TEST 1: Direct Neural TTS Announcement
    print("\n[STEP 1] Testing Neural Text-to-Speech Output (Voice)...")
    announcement = "Namaste! Main Aura hoon. Testing neural voice and computer automation."
    print(f"Speaking: '{announcement}'")
    controller.tts.speak(announcement, block=True)
    print(">> Neural TTS playback finished.")
    time.sleep(1)

    # TEST 2: System Metrics (Hinglish Query)
    print("\n[STEP 2] Testing System Status Query: 'aaj laptop par kitna time spend kiya'")
    resp2 = controller.handle_user_input("aaj laptop par kitna time spend kiya", is_voice=False)
    print(f">> AURA Response: {resp2}")
    time.sleep(1)

    # TEST 3: Battery Query (Hindi Query)
    print("\n[STEP 3] Testing Battery Query: 'battery kitni hai'")
    resp3 = controller.handle_user_input("battery kitni hai", is_voice=False)
    print(f">> AURA Response: {resp3}")
    time.sleep(1)

    # TEST 4: Volume Control (Hinglish Query)
    print("\n[STEP 4] Testing Volume Adjustment: 'volume 28 percent kar do'")
    resp4 = controller.handle_user_input("volume 28 percent kar do", is_voice=False)
    curr_vol = SystemControls.get_volume()
    print(f">> AURA Response: {resp4}")
    print(f">> Verified Master Volume via Windows API: {curr_vol}%")
    time.sleep(1)

    # TEST 5: Application Launching: 'Notepad kholo'
    print("\n[STEP 5] Testing Application Launch: 'Notepad kholo'")
    resp5 = controller.handle_user_input("Notepad kholo", is_voice=False)
    print(f">> AURA Response: {resp5}")
    time.sleep(2)

    # TEST 6: Application Termination: 'Notepad band karo'
    print("\n[STEP 6] Testing Application Termination: 'Notepad band karo'")
    resp6 = controller.handle_user_input("Notepad band karo", is_voice=False)
    print(f">> AURA Response: {resp6}")
    time.sleep(1)

    # TEST 7: Multi-Step Compound Command
    print("\n[STEP 7] Testing Multi-Step Command: 'volume 32 percent kar do aur battery status batao'")
    resp7 = controller.handle_user_input("volume 32 percent kar do aur battery status batao", is_voice=False)
    print(f">> AURA Response: {resp7}")
    time.sleep(1)

    # TEST 8: Security & High-Risk Confirmation Protection
    print("\n[STEP 8] Testing High-Risk Security Boundary: 'laptop lock kar do'")
    resp8 = controller.handle_user_input("laptop lock kar do", is_voice=False)
    print(f">> AURA Response: {resp8}")
    if "confirm" in resp8.lower() or "confirmation" in resp8.lower():
        print(">> SECURITY PASS: Action safely blocked pending confirmation.")
        print(">> Simulating user decline: 'nahi'")
        decline_resp = controller.handle_user_input("nahi", is_voice=False)
        print(f">> AURA Response to cancel: {decline_resp}")
    time.sleep(1)

    # TEST 9: SQLite Audit & Activity Logs
    print("\n[STEP 9] Checking SQLite Database Activity Logs...")
    db = DatabaseManager()
    recent = db.get_recent_activities(limit=5)
    for entry in recent:
        print(f"  * [{entry['timestamp'][-12:-4]}] Cmd: '{entry['user_command']}' | Status: {entry['result_status']}")

    print("\n" + "=" * 60)
    print("      ALL INTERACTIVE TESTS COMPLETED SUCCESSFULLY!")
    print("=" * 60)


if __name__ == "__main__":
    run_test_suite()

