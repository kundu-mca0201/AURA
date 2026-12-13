# PROJECT AURA — Development Progress Tracker

## Baseline MVP (Completed)
- Core application bootstrap, SQLite persistence (`aura_system.db`), `ToolRegistry` (14 tools), `RiskClassifier`, `PermissionManager`, `IntentEngine` (English/Hindi/Hinglish), `TaskPlanner`, `LLMClient` (Gemini/OpenAI), `FloatingOrbWidget`, and `AuraDashboardWindow`.

## Continuation Roadmap (Privacy-Focused & Standalone Desktop Assistant)

| Phase | Description | Status | Verification Details |
|---|---|---|---|
| **Phase 0** | **Existing Project Audit** | ✅ **COMPLETED** | Full codebase audit, concurrency & privacy gap analysis, Python 3.13.2 dependency check. |
| **Phase 1** | **Privacy-Focused Wake-Word System** | ✅ **COMPLETED** | Local offline `vosk` wake-word standby (`BACKGROUND_STANDBY`), 8-state machine + valid transition enforcement, TTS/mic race fix, zero standby cloud STT. |
| **Phase 2** | **Background Running & Hide Popup** | ✅ **COMPLETED** | Compact circular orb by default, click-to-expand panel, collapse (`—`), hide to tray (`✖`), full PySide6 tray menu (`Show/Hide AURA`, `Dashboard`, `Standby`, `Mute/Unmute`, `Exit`). |
| **Phase 3** | **Continuous Running & Windows Startup** | 🔄 **NEXT** | Opt-in "Launch AURA at Windows Startup" in Settings. |
| **Phase 4** | **Voice-Controlled Application Lifecycle** | 🔄 **PENDING** | Voice sleep, stop listening, hide/show yourself, and safe app exit (`turn yourself off`). |
| **Phase 5** | **Microphone Privacy Controls** | 🔄 **PENDING** | Complete mute/unmute UI + tray controls and zero-capture enforcement. |
| **Phase 6** | **Automatic History Clearing Settings** | 🔄 **PENDING** | Privacy Settings UI & SQLite retention policy engine. |
| **Phase 7** | **Advanced NLU & Context** | 🔄 **PENDING** | Enhanced English/Hindi/Hinglish understanding, clarification, and strict LLM validation. |
| **Phase 8** | **Standalone Windows Application** | 🔄 **PENDING** | Per-user AppData paths and PyInstaller `AURA.exe` packaging. |
| **Phase 9** | **Shareable Windows Installer** | 🔄 **PENDING** | Multi-user `AURA_Setup.exe` via Inno Setup. |
| **Phase 10** | **Final Integration & Stability Testing** | 🔄 **PENDING** | Full wake-word, lifecycle, history, installer, and AI stability test matrix. |
