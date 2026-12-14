"""
Bootstrap module for Project AURA.
Initializes logging, configuration, database schemas, tool registry, and audio components.
"""

from __future__ import annotations
import sys
import logging
from pathlib import Path

from aura.app.app_config import get_config, refresh_ai_config_from_store
from aura.database.db_manager import DatabaseManager
from aura.automation.tool_registry import get_tool_registry
from aura.security.permission_manager import get_permission_manager
from aura.core.assistant_controller import get_assistant_controller


def setup_logging() -> None:
    config = get_config()
    log_file = config.logs_dir / "aura.log"

    handlers: list[logging.Handler] = [
        logging.FileHandler(str(log_file), encoding="utf-8")
    ]
    if sys.stdout is not None:
        handlers.append(logging.StreamHandler(sys.stdout))

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] [%(name)s]: %(message)s",
        handlers=handlers
    )
    logging.info("==========================================")
    logging.info("PROJECT AURA // System Bootstrap Initiated")
    logging.info("Version: %s", config.version)
    logging.info("Platform: Windows (%s)", sys.version)
    logging.info("==========================================")


def bootstrap_aura() -> None:
    """Bootstraps all core system components in correct dependency order."""
    setup_logging()
    
    # 1. Initialize Database & refresh encrypted AI credentials
    db = DatabaseManager()
    refresh_ai_config_from_store()
    logging.info("Database initialized at: %s", db.db_path)

    # 2. Initialize Tool Registry
    registry = get_tool_registry()
    logging.info("Approved tools registered: %d tools available", len(registry.list_tools()))

    # 3. Initialize Security & Permissions
    perm = get_permission_manager()
    logging.info("Permission and risk management subsystem ready.")

    # 4. Initialize Assistant Controller
    controller = get_assistant_controller()
    logging.info("Assistant controller initialized. State: %s", controller.state.value)

    logging.info("PROJECT AURA Bootstrap completed successfully.")

