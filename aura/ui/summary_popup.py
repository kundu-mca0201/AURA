"""
Summary Viewer Popup for Project AURA.
Displays extracted summaries of active Chrome tabs, displays, and multi-page PDFs.
"""

from __future__ import annotations
from typing import Optional

from PySide6.QtCore import Qt, QObject, Signal, Slot
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTextEdit, QPushButton, QApplication
)

from aura.core.event_bus import get_event_bus, AuraEvent


class SummaryBridge(QObject):
    summary_signal = Signal(str, str, str)


class AuraSummaryWindow(QWidget):
    speak_state_signal = Signal(bool)

    def __init__(self):
        super().__init__()
        self._is_speaking = False
        self.setWindowTitle("PROJECT AURA — Content Summary")
        self.resize(560, 380)
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)
        self.setStyleSheet("""
            QWidget {
                background-color: #0E131F;
                color: #FFFFFF;
                font-family: 'Segoe UI', sans-serif;
            }
            QTextEdit {
                background-color: #141A29;
                border: 1px solid #1F2D4A;
                border-radius: 8px;
                color: #E6F1FF;
                padding: 10px;
                font-size: 13px;
                line-height: 1.4;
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
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        self.header_label = QLabel("SUMMARY")
        self.header_label.setWordWrap(True)
        self.header_label.setStyleSheet("color: #00E5FF; font-size: 15px; font-weight: bold;")
        layout.addWidget(self.header_label)

        self.source_label = QLabel("")
        self.source_label.setStyleSheet("color: #8E9BAE; font-size: 11px;")
        layout.addWidget(self.source_label)

        self.body = QTextEdit()
        self.body.setReadOnly(True)
        layout.addWidget(self.body)

        btn_row = QHBoxLayout()
        copy_btn = QPushButton("Copy Summary")
        copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(self.body.toPlainText()))
        btn_row.addWidget(copy_btn)

        self.stop_speaking_btn = QPushButton("⏹ Stop Summarising")
        self.stop_speaking_btn.setToolTip("Stop AURA from reading the summary aloud immediately")
        self.stop_speaking_btn.clicked.connect(self.stop_summarising)
        btn_row.addWidget(self.stop_speaking_btn)

        btn_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self.speak_state_signal.connect(self._on_speak_state_changed)
        bus = get_event_bus()
        bus.subscribe(AuraEvent.SPEAK_START, lambda _d: self.speak_state_signal.emit(True))
        bus.subscribe(AuraEvent.SPEAK_END, lambda _d: self.speak_state_signal.emit(False))
        self._update_stop_button(False)

    def _update_stop_button(self, speaking: bool) -> None:
        self._is_speaking = speaking
        if speaking:
            self.stop_speaking_btn.setEnabled(True)
            self.stop_speaking_btn.setText("⏹ Stop Summarising")
            self.stop_speaking_btn.setStyleSheet("""
                QPushButton {
                    background-color: #2B121A;
                    border: 1px solid #FF5252;
                    border-radius: 6px;
                    color: #FF8A80;
                    padding: 6px 14px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: #FF5252;
                    color: #FFFFFF;
                }
            """)
        else:
            self.stop_speaking_btn.setEnabled(False)
            self.stop_speaking_btn.setText("✓ Speech Stopped")
            self.stop_speaking_btn.setStyleSheet("""
                QPushButton {
                    background-color: #141A29;
                    border: 1px solid #2A3550;
                    border-radius: 6px;
                    color: #6B7A99;
                    padding: 6px 14px;
                    font-weight: bold;
                }
            """)

    @Slot(bool)
    def _on_speak_state_changed(self, speaking: bool) -> None:
        self._update_stop_button(speaking)

    def stop_summarising(self) -> None:
        """Immediately halts summary voice playback while keeping text visible on screen."""
        from aura.core.assistant_controller import get_assistant_controller
        get_assistant_controller().stop_speaking()
        self._update_stop_button(False)

    def show_summary(self, title: str, source_type: str, summary_text: str) -> None:
        self.header_label.setText(title or "Content Summary")
        self.source_label.setText(f"Analyzed Source: {source_type}")
        self.body.setPlainText(summary_text)
        from aura.core.assistant_controller import get_assistant_controller
        ctrl = get_assistant_controller()
        self._update_stop_button(ctrl.tts.is_speaking)
        self.show()
        self.raise_()
        self.activateWindow()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape and self._is_speaking:
            self.stop_summarising()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:
        from aura.core.assistant_controller import get_assistant_controller
        ctrl = get_assistant_controller()
        if self._is_speaking or ctrl.tts.is_speaking:
            ctrl.stop_speaking()
        super().closeEvent(event)


_summary_window: Optional[AuraSummaryWindow] = None


def open_summary_window(title: str, source_type: str, summary_text: str) -> None:
    global _summary_window
    if _summary_window is None:
        _summary_window = AuraSummaryWindow()
    _summary_window.show_summary(title, source_type, summary_text)


def close_summary_window() -> None:
    global _summary_window
    if _summary_window is not None:
        _summary_window.close()
