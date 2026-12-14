"""
Settings Window for Project AURA.
Provides user-controlled Windows Startup registration ("Launch AURA at Windows Startup"),
DPAPI-encrypted AI provider/API key configuration, and assistant runtime overview.
"""

from __future__ import annotations
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QCheckBox, QPushButton,
    QFrame, QMessageBox, QComboBox, QLineEdit
)

from aura.app.app_config import get_config, refresh_ai_config_from_store
from aura.app.startup_manager import StartupManager
from aura.database.db_manager import DatabaseManager
from aura.security.credential_store import get_credential_store


class AuraSettingsWindow(QWidget):
    PROVIDER_DEFAULTS = {
        "gemini": ("gemini-2.5-flash", "GEMINI_API_KEY"),
        "openai": ("gpt-4o-mini", "OPENAI_API_KEY"),
        "groq": ("llama-3.3-70b-versatile", "GROQ_API_KEY"),
        "ollama": ("llama3.2", ""),
        "local": ("built-in-nlu", ""),
    }

    def __init__(self, startup_manager: Optional[StartupManager] = None):
        super().__init__()
        self.config = get_config()
        self.db = DatabaseManager()
        self.creds = get_credential_store()
        self.startup_manager = startup_manager or StartupManager()
        self._suppress_toggle = False

        self.setWindowTitle("PROJECT AURA — Settings")
        self.resize(580, 540)
        self.setStyleSheet("""
            QWidget {
                background-color: #0E131F;
                color: #FFFFFF;
                font-family: 'Segoe UI', sans-serif;
            }
            QLabel {
                font-size: 13px;
            }
            QCheckBox {
                font-size: 14px;
                font-weight: bold;
                spacing: 10px;
                color: #FFFFFF;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
                border: 2px solid #00E5FF;
                border-radius: 4px;
                background-color: #141A29;
            }
            QCheckBox::indicator:checked {
                background-color: #00E5FF;
            }
            QComboBox, QLineEdit {
                background-color: #101728;
                border: 1px solid #243354;
                border-radius: 6px;
                color: #FFFFFF;
                padding: 6px 10px;
                font-size: 12px;
            }
            QComboBox:focus, QLineEdit:focus {
                border: 1px solid #00E5FF;
            }
            QPushButton {
                background-color: #1A233A;
                border: 1px solid #00E5FF;
                border-radius: 6px;
                color: #00E5FF;
                padding: 7px 16px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #00E5FF;
                color: #000000;
            }
        """)
        self._setup_ui()
        self.refresh_state()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        title = QLabel("PROJECT AURA // SETTINGS")
        title.setStyleSheet("color: #00E5FF; font-size: 17px; font-weight: bold; letter-spacing: 1px;")
        layout.addWidget(title)

        # 1. Startup Card
        startup_card = QFrame()
        startup_card.setStyleSheet("""
            QFrame {
                background-color: #141A29;
                border: 1px solid #1F2D4A;
                border-radius: 8px;
                padding: 12px;
            }
        """)
        s_layout = QVBoxLayout(startup_card)
        s_layout.setSpacing(8)

        sec_hdr = QLabel("WINDOWS LOGIN STARTUP")
        sec_hdr.setStyleSheet("color: #A0C4FF; font-size: 12px; font-weight: bold;")
        s_layout.addWidget(sec_hdr)

        self.startup_checkbox = QCheckBox("Launch AURA at Windows Startup")
        self.startup_checkbox.toggled.connect(self._on_startup_toggled)
        s_layout.addWidget(self.startup_checkbox)

        self.startup_desc = QLabel(
            "When enabled, AURA starts automatically after you log into Windows and enters "
            "local wake-word standby ('Hey Aura'). Default is disabled.\n"
            "• Never runs in BIOS/UEFI or before Windows login; suspends during Sleep."
        )
        self.startup_desc.setWordWrap(True)
        self.startup_desc.setStyleSheet("color: #9EB0C7; font-size: 12px;")
        s_layout.addWidget(self.startup_desc)

        self.startup_status_label = QLabel("Status: Disabled")
        self.startup_status_label.setWordWrap(True)
        self.startup_status_label.setStyleSheet("color: #FFD600; font-size: 11px;")
        s_layout.addWidget(self.startup_status_label)

        layout.addWidget(startup_card)

        # 2. AI & Natural Language Engine Card
        ai_card = QFrame()
        ai_card.setStyleSheet("""
            QFrame {
                background-color: #141A29;
                border: 1px solid #1F2D4A;
                border-radius: 8px;
                padding: 12px;
            }
        """)
        a_layout = QVBoxLayout(ai_card)
        a_layout.setSpacing(8)

        ai_hdr = QLabel("AI & NATURAL LANGUAGE ENGINE (DPAPI ENCRYPTED)")
        ai_hdr.setStyleSheet("color: #A0C4FF; font-size: 12px; font-weight: bold;")
        a_layout.addWidget(ai_hdr)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Provider:"))
        self.provider_combo = QComboBox()
        self.provider_combo.addItems(["gemini", "groq", "openai", "ollama", "local"])
        self.provider_combo.currentTextChanged.connect(self._on_provider_changed)
        row1.addWidget(self.provider_combo, 1)

        row1.addWidget(QLabel("Model:"))
        self.model_input = QLineEdit()
        row1.addWidget(self.model_input, 2)
        a_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("API Key:"))
        self.api_key_input = QLineEdit()
        self.api_key_input.setEchoMode(QLineEdit.Password)
        self.api_key_input.setPlaceholderText("Enter API key (encrypted via Windows DPAPI)...")
        row2.addWidget(self.api_key_input, 1)

        save_ai_btn = QPushButton("Save AI Settings")
        save_ai_btn.clicked.connect(self._save_ai_settings)
        row2.addWidget(save_ai_btn)
        a_layout.addLayout(row2)

        self.ai_status_label = QLabel("")
        self.ai_status_label.setWordWrap(True)
        self.ai_status_label.setStyleSheet("color: #9EB0C7; font-size: 11px;")
        a_layout.addWidget(self.ai_status_label)

        layout.addWidget(ai_card)
        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def _on_provider_changed(self, provider: str) -> None:
        default_model, secret_key = self.PROVIDER_DEFAULTS.get(provider, ("", ""))
        if default_model:
            self.model_input.setText(default_model)
        if not secret_key:
            self.api_key_input.setEnabled(False)
            self.api_key_input.setPlaceholderText("No API key required for local/Ollama mode")
            self.api_key_input.clear()
        else:
            self.api_key_input.setEnabled(True)
            has_key = bool(self.creds.get_secret(secret_key) or getattr(self.config.ai, f"{provider}_api_key", ""))
            self.api_key_input.setPlaceholderText(
                "Saved (leave blank to keep existing, or enter new key)" if has_key
                else f"Enter {secret_key} (stored DPAPI-encrypted)"
            )

    def _save_ai_settings(self) -> None:
        provider = self.provider_combo.currentText().strip().lower()
        model = self.model_input.text().strip()
        api_key = self.api_key_input.text().strip()

        self.db.set_preference("ai_provider", provider)
        if model:
            self.db.set_preference("ai_model", model)

        _, secret_key = self.PROVIDER_DEFAULTS.get(provider, ("", ""))
        if secret_key and api_key:
            self.creds.set_secret(secret_key, api_key)
            self.api_key_input.clear()

        refresh_ai_config_from_store()
        self.refresh_state()
        QMessageBox.information(self, "AI Settings Saved", f"AI engine updated to '{provider}' ({self.config.ai.model_name}).")

    def refresh_state(self) -> None:
        enabled = self.startup_manager.is_startup_enabled()
        self._suppress_toggle = True
        self.startup_checkbox.setChecked(enabled)
        self._suppress_toggle = False

        if enabled:
            cmd = self.startup_manager.get_registered_command()
            self.startup_status_label.setText(f"Status: Enabled (HKCU Run → {cmd})")
            self.startup_status_label.setStyleSheet("color: #76FF03; font-size: 11px;")
        else:
            self.startup_status_label.setText("Status: Disabled (Will not launch automatically on login)")
            self.startup_status_label.setStyleSheet("color: #FFD600; font-size: 11px;")

        # Refresh AI controls
        prov = (self.config.ai.provider or "gemini").lower()
        idx = self.provider_combo.findText(prov)
        if idx >= 0:
            self.provider_combo.setCurrentIndex(idx)
        self.model_input.setText(self.config.ai.model_name)
        self._on_provider_changed(prov)

        _, secret_key = self.PROVIDER_DEFAULTS.get(prov, ("", ""))
        has_key = bool(secret_key and getattr(self.config.ai, f"{prov}_api_key", ""))
        if prov == "ollama":
            self.ai_status_label.setText(f"Mode: Local Ollama ({self.config.ai.ollama_url}) + Built-in NLU fallback")
            self.ai_status_label.setStyleSheet("color: #76FF03; font-size: 11px;")
        elif has_key:
            self.ai_status_label.setText(f"Mode: Cloud LLM Active ({prov} / {self.config.ai.model_name}) — Key encrypted via DPAPI")
            self.ai_status_label.setStyleSheet("color: #76FF03; font-size: 11px;")
        else:
            self.ai_status_label.setText("Mode: Built-in Hinglish/English NLU + Free Online Knowledge Lookup (Add API key for full LLM)")
            self.ai_status_label.setStyleSheet("color: #00E5FF; font-size: 11px;")

    def _on_startup_toggled(self, checked: bool) -> None:
        if self._suppress_toggle:
            return

        if checked:
            reply = QMessageBox.question(
                self,
                "Confirm Windows Startup",
                "Allow Project AURA to launch automatically when you log into Windows?\n\n"
                "(Registers current-user HKCU Run entry only; never modifies BIOS or system files.)",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                self.refresh_state()
                return
            ok, msg = self.startup_manager.enable_startup()
            if not ok:
                QMessageBox.warning(self, "Startup Error", msg)
        else:
            ok, msg = self.startup_manager.disable_startup()
            if not ok:
                QMessageBox.warning(self, "Startup Error", msg)

        self.refresh_state()


_settings_window: Optional[AuraSettingsWindow] = None


def open_settings_window() -> None:
    global _settings_window
    if _settings_window is None:
        _settings_window = AuraSettingsWindow()
    _settings_window.refresh_state()
    _settings_window.show()
    _settings_window.raise_()
    _settings_window.activateWindow()


def close_settings_window() -> None:
    global _settings_window
    if _settings_window is not None:
        _settings_window.close()
