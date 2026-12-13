"""
Live verification script for Project AURA.
Runs sample natural language commands and verifies execution and database logs.
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from aura.core.assistant_controller import get_assistant_controller
from aura.database.db_manager import DatabaseManager


def main():
    c = get_assistant_controller()
    print("=== TEST 1: Battery Query (Hindi/Hinglish) ===")
    r1 = c.handle_user_input("battery kitni hai", is_voice=False)
    print("AURA Response:", r1)

    print("\n=== TEST 2: System Usage & Time (Hinglish) ===")
    r2 = c.handle_user_input("aaj laptop par kitna time spend kiya", is_voice=False)
    print("AURA Response:", r2)

    print("\n=== TEST 3: Volume Control (Hindi/Hinglish) ===")
    r3 = c.handle_user_input("volume 35 percent kar do", is_voice=False)
    print("AURA Response:", r3)

    print("\n=== TEST 4: Query Volume ===")
    r4 = c.handle_user_input("current volume kitna hai", is_voice=False)
    print("AURA Response:", r4)

    print("\n=== TEST 5: Multi-Step Command Planning & Execution ===")
    r5 = c.handle_user_input("volume 40 percent kar do, aur battery status batao", is_voice=False)
    print("AURA Response:", r5)

    print("\n=== TEST 6: SQLite Activity Log Verification ===")
    db = DatabaseManager()
    logs = db.get_recent_activities(limit=5)
    for log in logs:
        print(f"[{log['timestamp']}] Cmd: '{log['user_command']}' | Intent: {log['intent']} | Status: {log['result_status']}")


if __name__ == "__main__":
    main()
