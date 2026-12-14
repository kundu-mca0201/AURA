# PROJECT AURA — Development Progress Tracker

## Baseline MVP (Completed)
- Core application bootstrap, SQLite persistence (`aura_system.db`), `ToolRegistry` (14 tools), `RiskClassifier`, `PermissionManager`, `IntentEngine` (English/Hindi/Hinglish), `TaskPlanner`, `LLMClient` (Gemini/OpenAI), `FloatingOrbWidget`, and `AuraDashboardWindow`.

## Continuation Roadmap (Privacy-Focused & Standalone Desktop Assistant)

| Phase | Description | Status | Verification Details |
|---|---|---|---|
| **Phase 0** | **Existing Project Audit** | ✅ **COMPLETED** | Full codebase audit, concurrency & privacy gap analysis, Python 3.13.2 dependency check. |
| **Phase 1** | **Privacy-Focused Wake-Word System** | ✅ **COMPLETED** | Local offline `vosk` wake-word standby (`BACKGROUND_STANDBY`), 8-state machine + valid transition enforcement, TTS/mic race fix, zero standby cloud STT. |
| **Phase 2** | **Background Running & Hide Popup** | ✅ **COMPLETED** | Compact circular orb by default, click-to-expand panel, collapse (`—`), hide to tray (`✖`), full PySide6 tray menu (`Show/Hide AURA`, `Dashboard`, `Standby`, `Mute/Unmute`, `Exit`). |
| **Phase 3** | **Continuous Running & Windows Startup** | ✅ **COMPLETED** | Opt-in "Launch AURA at Windows Startup" in Settings (`HKCU\...\Run` via `StartupManager`), disabled by default with confirmation dialog, `pythonw.exe` safe logging, Sleep/Resume `WM_POWERBROADCAST` handling. |
| **Phase 4** | **Voice-Controlled Application Lifecycle** | ✅ **COMPLETED** | Voice wake up, listen to me, stop listening, go to sleep, hide/show yourself via Qt signals, and safe app exit (`turn yourself off` / `shut yourself down` / `close yourself`) without OS shutdown. |
| **Phase 5** | **Microphone Privacy Controls** | ✅ **COMPLETED** | `mute_microphone()` / `unmute_microphone()` zero-capture enforcement, standby-only unmute, tray mute/unmute controls, and 5 visual state indicators on `FloatingOrbWidget`. |
| **Phase 6** | **Automatic History Clearing Settings** | 🔄 **NEXT** | Privacy Settings UI & SQLite retention policy engine. |
| **Phase 7** | **Advanced NLU & Context** | ✅ **COMPLETED** | Dynamic English/Hindi/Hinglish NLU, cross-clause context, slowness diagnostics, Start Menu app discovery, ambiguity clarification, invalid/unsafe rejection, strict LLM tool validation (Gemini/Groq/OpenAI/Ollama), free web knowledge lookup, and DPAPI-encrypted AI key Settings UI. |
| **Phase 8** | **Standalone Windows Application** | ✅ **COMPLETED** | Per-user `%LOCALAPPDATA%\ProjectAURA` DB/logs/env isolation, `AURA.spec` + `aura_icon.ico`, and verified standalone `dist\AURA.exe` (~150 MB) running with bundled Vosk model. |
| **Phase 9** | **Shareable Windows Installer** | 🔄 **PENDING** | Multi-user `AURA_Setup.exe` via Inno Setup. |
| **Phase 10** | **Final Integration & Stability Testing** | 🔄 **PENDING** | Full wake-word, lifecycle, history, installer, and AI stability test matrix. |
