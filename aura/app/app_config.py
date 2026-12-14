"""
Project AURA - Configuration Management
Handles configuration parameters, environment variables, and runtime defaults.
"""

from __future__ import annotations
import os
import sys
from pathlib import Path
from dataclasses import dataclass, field
from dotenv import load_dotenv

# Base Paths (frozen EXE uses _MEIPASS for read-only bundled assets and LOCALAPPDATA for per-user data)
IS_FROZEN = bool(getattr(sys, "frozen", False))
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", PROJECT_ROOT)) if IS_FROZEN else PROJECT_ROOT
AURA_DIR = BUNDLE_DIR / "aura"
RESOURCES_DIR = AURA_DIR / "resources"
VOSK_MODEL_DIR = RESOURCES_DIR / "models" / "vosk-model-small-en-in-0.4"

if IS_FROZEN:
    _local_appdata = Path(os.getenv("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    DATA_DIR = _local_appdata / "ProjectAURA"
    ENV_FILE = DATA_DIR / ".env"
else:
    DATA_DIR = PROJECT_ROOT / "data"
    ENV_FILE = PROJECT_ROOT / ".env"

LOGS_DIR = DATA_DIR / "logs"
CACHE_DIR = DATA_DIR / "cache"
DB_PATH = DATA_DIR / "aura_system.db"

# Ensure per-user runtime directories exist
for path in (DATA_DIR, LOGS_DIR, CACHE_DIR):
    path.mkdir(parents=True, exist_ok=True)

# Load environment variables (never bundle developer secrets inside EXE)
if ENV_FILE.exists():
    load_dotenv(ENV_FILE)


@dataclass
class VoiceConfig:
    wake_words: list[str] = field(default_factory=lambda: ["hey aura", "aura", "suno aura", "hello aura"])
    wake_word_engine: str = "vosk"  # Local offline wake-word spotter
    wake_word_sample_rate: int = 16000
    vosk_model_path: Path = VOSK_MODEL_DIR
    stt_language: str = "en-IN"  # Multi-accent Indian English / Hindi / Hinglish friendly
    tts_engine: str = "edge-tts"  # 'edge-tts' or 'sapi' or 'offline'
    tts_voice: str = "en-IN-NeerjaNeural"  # Microsoft Indian English neural voice (supports Hindi terms)
    tts_rate: str = "+0%"
    tts_pitch: str = "+0Hz"
    tts_volume: str = "+0%"
    mic_energy_threshold: int = 300
    mic_dynamic_energy: bool = True
    mic_pause_threshold: float = 0.8
    ambient_duration: float = 1.0
    command_listen_timeout: float = 7.0
    command_phrase_limit: float = 10.0


@dataclass
class AIConfig:
    provider: str = os.getenv("AURA_AI_PROVIDER", "gemini")  # 'gemini', 'openai', 'groq', 'ollama', 'local'
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    groq_api_key: str = os.getenv("GROQ_API_KEY", "")
    ollama_url: str = os.getenv("OLLAMA_URL", "http://localhost:11434")
    model_name: str = os.getenv("AURA_AI_MODEL", "gemini-2.5-flash")
    temperature: float = 0.2
    max_tokens: int = 512
    enable_fallback_intent: bool = True
    enable_web_knowledge: bool = True


@dataclass
class SecurityConfig:
    require_confirmation_high_risk: bool = True
    max_failed_auth_attempts: int = 5
    lockout_duration_seconds: int = 300
    enable_voice_verification: bool = False
    enable_face_verification: bool = False
    master_password_hash: str = ""


@dataclass
class UIConfig:
    widget_size: int = 80
    widget_position_x: int = 50
    widget_position_y: int = 50
    always_on_top: bool = True
    translucent_background: bool = True
    dark_mode: bool = True


@dataclass
class AuraConfig:
    version: str = "1.0.0"
    app_name: str = "Project AURA"
    assistant_name: str = "AURA"
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    ai: AIConfig = field(default_factory=AIConfig)
    security: SecurityConfig = field(default_factory=SecurityConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    db_path: Path = DB_PATH
    data_dir: Path = DATA_DIR
    logs_dir: Path = LOGS_DIR
    cache_dir: Path = CACHE_DIR


# Singleton configuration instance
_config_instance: AuraConfig | None = None


def get_config() -> AuraConfig:
    global _config_instance
    if _config_instance is None:
        _config_instance = AuraConfig()
    return _config_instance


def refresh_ai_config_from_store() -> None:
    """Loads persisted AI provider/model preferences and DPAPI-encrypted keys into runtime config."""
    cfg = get_config()
    try:
        from aura.database.db_manager import DatabaseManager
        from aura.security.credential_store import get_credential_store

        db = DatabaseManager()
        creds = get_credential_store()

        saved_provider = db.get_preference("ai_provider")
        saved_model = db.get_preference("ai_model")
        if saved_provider:
            cfg.ai.provider = str(saved_provider)
        if saved_model:
            cfg.ai.model_name = str(saved_model)

        for field_name, secret_key in (
            ("gemini_api_key", "GEMINI_API_KEY"),
            ("openai_api_key", "OPENAI_API_KEY"),
            ("groq_api_key", "GROQ_API_KEY"),
        ):
            secret_val = creds.get_secret(secret_key)
            if secret_val:
                setattr(cfg.ai, field_name, secret_val)
    except Exception:
        pass

