"""
Database manager for Project AURA.
Provides thread-safe SQLite persistence for logs, settings, and metrics.
"""

from __future__ import annotations
import sqlite3
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from aura.database.models import ActivityLogEntry, SystemMetricEntry, AuditLogEntry


class DatabaseManager:
    _instance: Optional["DatabaseManager"] = None
    _lock = threading.Lock()

    def __new__(cls, db_path: Optional[Path | str] = None) -> "DatabaseManager":
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self, db_path: Optional[Path | str] = None):
        if getattr(self, "_initialized", False):
            return
        
        if db_path is None:
            from aura.app.app_config import get_config
            self.db_path = str(get_config().db_path)
        else:
            self.db_path = str(db_path)

        self._local = threading.local()
        self._conn_lock = threading.Lock()
        self._all_connections: list[sqlite3.Connection] = []
        self._init_db()
        self._initialized = True

    def _get_connection(self) -> sqlite3.Connection:
        if not hasattr(self._local, "conn") or self._local.conn is None:
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            self._local.conn = conn
            with self._conn_lock:
                self._all_connections.append(conn)
        return self._local.conn

    def _init_db(self) -> None:
        conn = self._get_connection()
        cursor = conn.cursor()

        # Activity Logs
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS activity_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                user_command TEXT,
                intent TEXT,
                actions_json TEXT,
                result_status TEXT,
                result_message TEXT,
                execution_time_ms REAL,
                error_details TEXT
            )
        """)

        # System Metrics
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS system_metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                cpu_percent REAL,
                memory_percent REAL,
                battery_percent REAL,
                is_charging INTEGER,
                uptime_seconds REAL
            )
        """)

        # User Preferences / Settings
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS preferences (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)

        # Security & Audit Logs
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                event_type TEXT NOT NULL,
                details TEXT,
                severity TEXT NOT NULL
            )
        """)

        # Create indices
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_activity_time ON activity_logs (timestamp)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_metrics_time ON system_metrics (timestamp)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_logs (timestamp)")

        conn.commit()

    def log_activity(self, entry: ActivityLogEntry) -> int:
        conn = self._get_connection()
        cursor = conn.cursor()
        now = entry.timestamp or datetime.now(timezone.utc).isoformat()
        cursor.execute("""
            INSERT INTO activity_logs (
                timestamp, user_command, intent, actions_json, result_status,
                result_message, execution_time_ms, error_details
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            now,
            entry.user_command,
            entry.intent,
            entry.actions_json,
            entry.result_status,
            entry.result_message,
            entry.execution_time_ms,
            entry.error_details
        ))
        conn.commit()
        return cursor.lastrowid or 0

    def get_recent_activities(self, limit: int = 50) -> list[dict[str, Any]]:
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM activity_logs ORDER BY id DESC LIMIT ?
        """, (limit,))
        return [dict(row) for row in cursor.fetchall()]

    def log_metric(self, entry: SystemMetricEntry) -> int:
        conn = self._get_connection()
        cursor = conn.cursor()
        now = entry.timestamp or datetime.now(timezone.utc).isoformat()
        cursor.execute("""
            INSERT INTO system_metrics (
                timestamp, cpu_percent, memory_percent, battery_percent, is_charging, uptime_seconds
            ) VALUES (?, ?, ?, ?, ?, ?)
        """, (
            now,
            entry.cpu_percent,
            entry.memory_percent,
            entry.battery_percent,
            1 if entry.is_charging else 0 if entry.is_charging is not None else None,
            entry.uptime_seconds
        ))
        conn.commit()
        return cursor.lastrowid or 0

    def log_audit(self, entry: AuditLogEntry) -> int:
        conn = self._get_connection()
        cursor = conn.cursor()
        now = entry.timestamp or datetime.now(timezone.utc).isoformat()
        cursor.execute("""
            INSERT INTO audit_logs (
                timestamp, event_type, details, severity
            ) VALUES (?, ?, ?, ?)
        """, (
            now,
            entry.event_type,
            entry.details,
            entry.severity
        ))
        conn.commit()
        return cursor.lastrowid or 0

    def set_preference(self, key: str, value: Any) -> None:
        conn = self._get_connection()
        cursor = conn.cursor()
        val_str = json.dumps(value) if not isinstance(value, str) else value
        now = datetime.now(timezone.utc).isoformat()
        cursor.execute("""
            INSERT INTO preferences (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """, (key, val_str, now))
        conn.commit()

    def get_preference(self, key: str, default: Any = None) -> Any:
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT value FROM preferences WHERE key = ?", (key,))
        row = cursor.fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except Exception:
            return row["value"]

    def close(self) -> None:
        if hasattr(self._local, "conn") and self._local.conn is not None:
            try:
                self._local.conn.close()
            except Exception:
                pass
            self._local.conn = None

    def close_all(self) -> None:
        """Closes all thread-local SQLite connections cleanly during app shutdown."""
        with self._conn_lock:
            for conn in self._all_connections:
                try:
                    conn.close()
                except Exception:
                    pass
            self._all_connections.clear()
        if hasattr(self._local, "conn"):
            self._local.conn = None

