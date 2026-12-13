# PROJECT AURA (AI Unified Responsive Assistant)

> **Architectural Level**: Enterprise Windows Desktop AI Assistant  
> **Target OS**: Windows 10 / Windows 11 (x64)  
> **Version**: 1.0.0 (Phase 1 MVP Verified)  

Project AURA is a voice-first, intelligent personal laptop assistant engineered specifically for Windows. It enables users to control their laptop primarily through natural voice commands in English, Hindi, and Hinglish.

---

## 🌟 Key Architecture & Capabilities

1. **Floating Desktop Assistant Widget**:
   - Modern, frameless, translucent, always-on-top desktop HUD widget.
   - Smooth 30 FPS breathing and pulsing animations corresponding to real-time privacy & assistant states:
     - 🔵 **Cyan**: `BACKGROUND_STANDBY` / `RETURN_TO_STANDBY` (Local offline wake-word standby only)
     - 🩵 **Teal**: `WAKE_WORD_DETECTED`
     - 🟢 **Neon Green**: `ACTIVE_LISTENING` (Capturing user command)
     - 🟡 **Amber**: `PROCESSING` (Thinking / Decomposing tasks)
     - 🟣 **Neon Violet**: `SPEAKING` (Voice response playback)
     - 🔴 **Coral Red**: `MICROPHONE_MUTED` / `AWAITING_CONFIRMATION` / `APPLICATION_EXITING`
   - Integrated quick-command text input bar, mic mute button, and dashboard shortcut.

2. **Privacy-Focused Local Wake-Word Standby**:
   - In `BACKGROUND_STANDBY`, AURA runs local offline **Vosk** (`vosk-model-small-en-in-0.4`) wake-word spotting in memory only—zero continuous cloud STT, zero Gemini/OpenAI requests, and zero raw audio saved to disk until `"Hey Aura"` is detected.

2. **Dynamic Natural Language Understanding (English, Hindi & Hinglish)**:
   - Does **NOT** rely on rigid, hardcoded keyword matching.
   - Parses varied phrasings dynamically:
     - *"WhatsApp kholo"* -> Launches WhatsApp.
     - *"Laptop ka volume thoda kam kar do"* -> Adjusts volume by -15%.
     - *"Volume 20 percent kar do"* -> Sets exact volume to 20%.
     - *"Chrome mein Java DSA ki videos search karo"* -> Opens YouTube and searches Java DSA.
     - *"Mera resume find karke open karo"* -> Searches user folders and opens matching resume.
     - *"Mere downloads folder mein latest document kholo"* -> Opens latest downloaded file.
     - *"Aaj laptop par kitna time spend kiya?"* -> Retrieves CPU, RAM, battery, and system uptime.
   - Supports compound **multi-step commands**:
     - *"Chrome kholo, YouTube par Java DSA search karo aur volume 20 percent kar do"*

3. **Pluggable Dual-Brain AI Architecture**:
   - **Cloud LLM**: Native integration for Google Gemini API (`GEMINI_API_KEY`) and OpenAI.
   - **Built-in Offline Intent Engine**: Semantic and pattern parser that operates 100% locally when offline or when no API keys are configured.

4. **Realistic Neural Voice & Multi-Engine TTS**:
   - Primary: High-fidelity Microsoft Neural TTS (`edge-tts`) with `en-IN-NeerjaNeural` (natural Indian English and Hindi accent handling).
   - Secondary: Windows native SAPI / PowerShell `SpeechSynthesizer` offline fallback.

5. **Safe Tool Registry & Security Confirmation**:
   - Strictly controlled action execution (no arbitrary unverified shell execution).
   - Risk categorization: `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`.
   - Actions like `lock_workstation`, `system_shutdown`, and deleting files require explicit voice/text confirmation before execution.

6. **SQLite Persistent Audit & Activity Logging**:
   - Thread-safe storage in `data/aura_system.db`.
   - Records command text, interpreted intent, execution timing (ms), action payload, and status.

7. **System Control Dashboard**:
   - Real-time CPU, RAM, battery, and uptime cards.
   - Interactive table of recent commands and execution results.

---

## 📁 Project Structure

```
AURA/
├── aura/
│   ├── app/
│   │   ├── app_config.py           # Central configuration & paths
│   │   ├── bootstrap.py            # Subsystem initialization & logging
│   │   └── main.py                 # Qt application entrypoint
│   ├── core/
│   │   ├── assistant_controller.py # Master state machine & voice pipeline
│   │   ├── event_bus.py            # Decoupled pub/sub event system
│   │   └── session_manager.py      # Conversational context & follow-up memory
│   ├── ai/
│   │   ├── intent_engine.py        # Local NLU for English, Hindi, Hinglish
│   │   ├── task_planner.py         # Multi-step command decomposition
│   │   └── llm_client.py           # Gemini & OpenAI cloud LLM integration
│   ├── voice/
│   │   ├── text_to_speech.py       # Neural TTS & offline fallback
│   │   ├── speech_to_text.py       # Audio capture & transcription
│   │   └── wake_word.py            # Wake-word detection ("Aura", "Hey Aura")
│   ├── security/
│   │   ├── risk_classifier.py      # Action risk assessment (LOW -> CRITICAL)
│   │   └── permission_manager.py   # Confirmation prompt enforcement
│   ├── automation/
│   │   ├── tool_registry.py        # Approved tool definitions & schemas
│   │   ├── action_executor.py      # Safe dispatch & execution timing
│   │   ├── app_controller.py       # Windows application management
│   │   ├── system_controls.py      # Volume, battery, uptime, lock
│   │   ├── browser_controller.py   # Web search & browser navigation
│   │   └── file_manager.py         # Safe file search & download opener
│   ├── database/
│   │   ├── db_manager.py           # Thread-safe SQLite manager
│   │   └── models.py               # Data schemas
│   ├── ui/
│   │   ├── floating_widget.py      # Animated floating desktop orb
│   │   └── dashboard.py            # System metrics & activity logs UI
│   └── tests/
│       ├── test_aura_core.py       # Automated unit & integration tests
│       └── verify_live.py          # Real-world command execution test
├── data/                           # SQLite database & runtime logs
├── main.py                         # Root launcher
├── requirements.txt
├── .env.example
└── README.md
```

---

## 🚀 Getting Started

### 1. Requirements
- Windows 10 or Windows 11 (64-bit).
- Python 3.10+ (Tested on Python 3.13.2).
- Microphone and Speakers.

### 2. Installation
```powershell
# Dependencies are already installed in this environment
pip install -r requirements.txt
```

### 3. Configuration (Optional)
Copy `.env.example` to `.env` if you wish to configure an external Gemini or OpenAI API key:
```powershell
Copy-Item .env.example .env
```
*(Note: AURA functions fully even without external API keys using its built-in local intent engine).*

### 4. Running Project AURA
To start the floating assistant widget and background voice listener:
```powershell
python main.py
```

### 5. Running Tests
```powershell
python -m unittest discover -s aura/tests
python aura/tests/verify_live.py
```

