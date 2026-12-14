"""
Dashboard and Activity Viewer Windows for Project AURA.
Provides system metrics, activity history logs, and assistant management.
"""

from __future__ import annotations
import sys
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTableWidget, QTableWidgetItem,
    QHeaderView, QPushButton, QProgressBar, QFrame, QMessageBox
)

from aura.database.db_manager import DatabaseManager
from aura.automation.system_controls import SystemControls


class AuraDashboardWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.db = DatabaseManager()
        self.setWindowTitle("PROJECT AURA — System Control Dashboard")
        self.resize(750, 520)
        self.setStyleSheet("""
            QWidget {
                background-color: #0E131F;
                color: #FFFFFF;
                font-family: 'Segoe UI', sans-serif;
            }
            QLabel {
                font-size: 13px;
            }
            QPushButton {
                background-color: #1A233A;
                border: 1px solid #00E5FF;
                border-radius: 6px;
                color: #00E5FF;
                padding: 6px 14px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #00E5FF;
                color: #000000;
            }
            QTableWidget {
                background-color: #141A29;
                gridline-color: #242D45;
                border: 1px solid #1E2740;
                border-radius: 6px;
            }
            QHeaderView::section {
                background-color: #1B2338;
                color: #00E5FF;
                padding: 4px;
                border: 1px solid #242D45;
                font-weight: bold;
            }
        """)
        self._setup_ui()

        # Update metrics timer every 2 seconds
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh_metrics)
        self.timer.start(2000)
        self._refresh_metrics()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)

        # Header Title
        title_label = QLabel("PROJECT AURA // AI UNIFIED RESPONSIVE ASSISTANT")
        title_label.setStyleSheet("color: #00E5FF; font-size: 18px; font-weight: bold; letter-spacing: 1px;")
        layout.addWidget(title_label)

        # System Metrics Cards (Horizontal)
        metrics_layout = QHBoxLayout()

        # CPU Card
        self.cpu_card = self._create_card("CPU USAGE", "0%", "#00E5FF")
        metrics_layout.addWidget(self.cpu_card)

        # RAM Card
        self.ram_card = self._create_card("RAM USAGE", "0%", "#76FF03")
        metrics_layout.addWidget(self.ram_card)

        # Battery Card
        self.battery_card = self._create_card("BATTERY", "100%", "#FFD600")
        metrics_layout.addWidget(self.battery_card)

        # Uptime Card
        self.uptime_card = self._create_card("UPTIME", "0h 0m", "#E040FB")
        metrics_layout.addWidget(self.uptime_card)

        layout.addLayout(metrics_layout)

        # Activity Logs Section Header
        logs_header = QLabel("RECENT ACTIVITY & COMMAND LOGS")
        logs_header.setStyleSheet("color: #A0C4FF; font-size: 14px; font-weight: bold;")
        layout.addWidget(logs_header)

        # Activity Table
        self.table = QTableWidget(self)
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["Time", "Command", "Intent", "Status", "Response / Action"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        layout.addWidget(self.table)

        # Refresh, Settings, Clear buttons
        btn_layout = QHBoxLayout()
        refresh_btn = QPushButton("🔄 Refresh Logs")
        refresh_btn.clicked.connect(self._refresh_logs)
        btn_layout.addWidget(refresh_btn)

        settings_btn = QPushButton("⚙ Settings")
        settings_btn.clicked.connect(self._open_settings)
        btn_layout.addWidget(settings_btn)

        clear_btn = QPushButton("Clear History")
        clear_btn.setStyleSheet("border-color: #FF5252; color: #FF5252;")
        clear_btn.clicked.connect(self._clear_logs)
        btn_layout.addWidget(clear_btn)

        layout.addLayout(btn_layout)
        self._refresh_logs()

    def _create_card(self, title: str, value: str, accent_color: str) -> QFrame:
        card = QFrame()
        card.setStyleSheet(f"""
            QFrame {{
                background-color: #141A29;
                border: 1px solid {accent_color};
                border-radius: 8px;
                padding: 10px;
            }}
        """)
        c_layout = QVBoxLayout(card)
        t_label = QLabel(title)
        t_label.setStyleSheet("color: #8E9BAE; font-size: 11px; font-weight: bold;")
        v_label = QLabel(value)
        v_label.setObjectName("value_label")
        v_label.setStyleSheet(f"color: {accent_color}; font-size: 20px; font-weight: bold;")

        c_layout.addWidget(t_label)
        c_layout.addWidget(v_label)
        return card

    def _refresh_metrics(self) -> None:
        status = SystemControls.get_system_status()
        self.cpu_card.findChild(QLabel, "value_label").setText(f"{status['cpu_percent']}%")
        self.ram_card.findChild(QLabel, "value_label").setText(f"{status['memory_percent']}%")
        self.battery_card.findChild(QLabel, "value_label").setText(f"{status['battery']['percent']}%")
        self.uptime_card.findChild(QLabel, "value_label").setText(status["uptime_formatted"])

    def _refresh_logs(self) -> None:
        logs = self.db.get_recent_activities(limit=30)
        self.table.setRowCount(len(logs))
        for row, entry in enumerate(logs):
            time_str = entry["timestamp"].split("T")[-1][:8] if "T" in entry["timestamp"] else entry["timestamp"]
            self.table.setItem(row, 0, QTableWidgetItem(time_str))
            self.table.setItem(row, 1, QTableWidgetItem(entry["user_command"] or ""))
            self.table.setItem(row, 2, QTableWidgetItem(entry["intent"] or ""))
            
            status_item = QTableWidgetItem(entry["result_status"] or "")
            if entry["result_status"] == "SUCCESS":
                status_item.setForeground(Qt.green)
            else:
                status_item.setForeground(Qt.yellow)
            self.table.setItem(row, 3, status_item)

            self.table.setItem(row, 4, QTableWidgetItem(entry["result_message"] or ""))

    def _open_settings(self) -> None:
        from aura.ui.settings import open_settings_window
        open_settings_window()

    def _clear_logs(self) -> None:
        conn = self.db._get_connection()
        conn.execute("DELETE FROM activity_logs")
        conn.commit()
        self._refresh_logs()


_dashboard_window: Optional[AuraDashboardWindow] = None


def open_dashboard_window() -> None:
    global _dashboard_window
    if _dashboard_window is None:
        _dashboard_window = AuraDashboardWindow()
    _dashboard_window.show()
    _dashboard_window.raise_()
    _dashboard_window.activateWindow()


def open_activity_window() -> None:
    open_dashboard_window()


def close_dashboard_window() -> None:
    global _dashboard_window
    if _dashboard_window is not None:
        _dashboard_window.close()

