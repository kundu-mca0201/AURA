"""
Floating Desktop Assistant Widget for Project AURA.
A modern, frameless, always-on-top cyberpunk desktop HUD widget with an animated pulsing orb,
live speech transcript feedback, and integrated command box.
"""

from __future__ import annotations
import math
import sys
from typing import Optional

from PySide6.QtCore import (
    Qt, QPoint, QTimer, Signal, Slot, QRectF
)
from PySide6.QtGui import (
    QColor, QPainter, QRadialGradient, QBrush, QPen, QFont, QPainterPath
)
from PySide6.QtWidgets import (
    QWidget, QLineEdit, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QApplication, QGraphicsDropShadowEffect
)

from aura.core.event_bus import get_event_bus, AuraEvent
from aura.core.assistant_controller import get_assistant_controller, AssistantState


class FloatingOrbWidget(QWidget):
    state_signal = Signal(str)
    response_signal = Signal(str)

    def __init__(self):
        super().__init__()
        self.controller = get_assistant_controller()
        self.event_bus = get_event_bus()

        # True Top-Level Desktop Floating Window
        self.setWindowFlags(
            Qt.Window |
            Qt.FramelessWindowHint |
            Qt.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)

        self.current_state = AssistantState.BACKGROUND_STANDBY
        self.pulse_phase = 0.0

        # Dragging variables
        self._is_dragging = False
        self._drag_pos = QPoint()

        self._setup_ui()
        self._connect_events()

        # 30 FPS pulse animation
        self.anim_timer = QTimer(self)
        self.anim_timer.timeout.connect(self._on_animate)
        self.anim_timer.start(33)

        # Position prominently on upper right desktop
        screen = QApplication.primaryScreen().availableGeometry()
        self.move(max(50, screen.width() - 380), 60)

    def _setup_ui(self) -> None:
        self.setFixedSize(360, 120)

        # Main Layout
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(6)

        # Top Bar (Status + Quick Buttons)
        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(60, 2, 4, 2)  # Leave 60px for the animated orb on the left
        top_bar.setSpacing(6)

        self.status_label = QLabel("● STANDBY (HEY AURA)", self)
        self.status_label.setStyleSheet("""
            QLabel {
                color: #00E5FF;
                font-family: 'Segoe UI', sans-serif;
                font-size: 11px;
                font-weight: 800;
                letter-spacing: 0.5px;
                background: transparent;
            }
        """)
        top_bar.addWidget(self.status_label)
        top_bar.addStretch()

        # Mic Toggle Button
        self.mic_btn = QPushButton("🎤", self)
        self.mic_btn.setFixedSize(26, 26)
        self.mic_btn.setToolTip("Toggle Voice Listening")
        self.mic_btn.setStyleSheet("""
            QPushButton {
                background-color: #162035;
                border: 1px solid #00E5FF;
                border-radius: 13px;
                color: #FFFFFF;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #00E5FF;
                color: #000000;
            }
        """)
        self.mic_btn.clicked.connect(self._toggle_mic)
        top_bar.addWidget(self.mic_btn)

        # Dashboard Button
        dash_btn = QPushButton("📊", self)
        dash_btn.setFixedSize(26, 26)
        dash_btn.setToolTip("Open System Dashboard")
        dash_btn.setStyleSheet("""
            QPushButton {
                background-color: #162035;
                border: 1px solid #76FF03;
                border-radius: 13px;
                color: #FFFFFF;
                font-size: 11px;
            }
            dash_btn:hover, QPushButton:hover {
                background-color: #76FF03;
                color: #000000;
            }
        """)
        dash_btn.clicked.connect(self._open_dashboard)
        top_bar.addWidget(dash_btn)

        # Minimize/Hide Button
        min_btn = QPushButton("✖", self)
        min_btn.setFixedSize(22, 22)
        min_btn.setToolTip("Exit Assistant")
        min_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                border: none;
                color: #8E9BAE;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton:hover {
                color: #FF5252;
            }
        """)
        min_btn.clicked.connect(QApplication.quit)
        top_bar.addWidget(min_btn)

        root_layout.addLayout(top_bar)

        # Command Input Line (Sleek dark input bar)
        self.cmd_input = QLineEdit(self)
        self.cmd_input.setPlaceholderText("Say 'Aura' or type a command...")
        self.cmd_input.setStyleSheet("""
            QLineEdit {
                background-color: #101728;
                border: 1px solid #1F2D4A;
                border-radius: 10px;
                color: #FFFFFF;
                padding: 7px 12px;
                font-family: 'Segoe UI', sans-serif;
                font-size: 12px;
            }
            QLineEdit:focus {
                border: 1px solid #00E5FF;
                background-color: #141C32;
            }
        """)
        self.cmd_input.returnPressed.connect(self._on_command_submitted)
        root_layout.addWidget(self.cmd_input)

    def _connect_events(self) -> None:
        self.state_signal.connect(self._update_state)
        self.response_signal.connect(self._show_response)

        self.event_bus.subscribe(
            AuraEvent.STATE_CHANGED,
            lambda data: self.state_signal.emit(data.get("state", AssistantState.BACKGROUND_STANDBY.value))
        )
        self.event_bus.subscribe(
            AuraEvent.SPEAK_START,
            lambda data: self.response_signal.emit(data.get("text", ""))
        )

    @Slot(str)
    def _update_state(self, state_str: str) -> None:
        try:
            self.current_state = AssistantState(state_str)
        except Exception:
            self.current_state = AssistantState.BACKGROUND_STANDBY

        state_meta = {
            AssistantState.BACKGROUND_STANDBY: ("● STANDBY (HEY AURA)", "#00E5FF"),
            AssistantState.WAKE_WORD_DETECTED: ("● HEY AURA DETECTED", "#00FFC8"),
            AssistantState.ACTIVE_LISTENING: ("● LISTENING...", "#76FF03"),
            AssistantState.PROCESSING: ("● THINKING...", "#FFD600"),
            AssistantState.SPEAKING: ("● SPEAKING...", "#E040FB"),
            AssistantState.RETURN_TO_STANDBY: ("● RETURNING STANDBY", "#00E5FF"),
            AssistantState.MICROPHONE_MUTED: ("● MIC MUTED", "#FF5252"),
            AssistantState.APPLICATION_EXITING: ("● EXITING...", "#FF1744"),
            AssistantState.AWAITING_CONFIRMATION: ("● CONFIRM ACTION", "#FF5252"),
            AssistantState.ERROR: ("● SYSTEM ALERT", "#FF1744"),
        }
        text, color = state_meta.get(self.current_state, ("● AURA STANDBY", "#00E5FF"))
        if self.current_state == AssistantState.MICROPHONE_MUTED:
            self.mic_btn.setText("🔇")
        else:
            self.mic_btn.setText("🎤")
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"""
            color: {color};
            font-family: 'Segoe UI', sans-serif;
            font-size: 11px;
            font-weight: 800;
            background: transparent;
        """)
        self.update()

    @Slot(str)
    def _show_response(self, text: str) -> None:
        snippet = (text[:32] + "...") if len(text) > 32 else text
        self.status_label.setText(f"● {snippet.upper()}")
        self.update()

    def _on_animate(self) -> None:
        self.pulse_phase += 0.08
        if self.pulse_phase > 2 * math.pi:
            self.pulse_phase = 0.0
        self.update()

    def _toggle_mic(self) -> None:
        if self.controller.is_microphone_muted:
            self.controller.unmute_microphone()
        else:
            self.controller.mute_microphone()

    def _open_dashboard(self) -> None:
        from aura.ui.dashboard import open_dashboard_window
        open_dashboard_window()

    def _on_command_submitted(self) -> None:
        text = self.cmd_input.text().strip()
        if text:
            self.cmd_input.clear()
            import threading
            threading.Thread(
                target=self.controller.handle_user_input,
                args=(text, False),
                daemon=True
            ).start()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        # 1. Draw Rounded Dark Capsule Background
        path = QPainterPath()
        path.addRoundedRect(QRectF(2, 2, self.width() - 4, self.height() - 4), 16, 16)

        # Solid translucent dark slate background
        painter.fillPath(path, QBrush(QColor(10, 15, 29, 240)))

        # Border color depending on state
        state_border_colors = {
            AssistantState.BACKGROUND_STANDBY: QColor(0, 229, 255, 180),
            AssistantState.WAKE_WORD_DETECTED: QColor(0, 255, 200, 220),
            AssistantState.ACTIVE_LISTENING: QColor(118, 255, 3, 220),
            AssistantState.PROCESSING: QColor(255, 214, 0, 220),
            AssistantState.SPEAKING: QColor(224, 64, 251, 220),
            AssistantState.RETURN_TO_STANDBY: QColor(0, 229, 255, 180),
            AssistantState.MICROPHONE_MUTED: QColor(255, 82, 82, 180),
            AssistantState.APPLICATION_EXITING: QColor(255, 23, 68, 240),
            AssistantState.AWAITING_CONFIRMATION: QColor(255, 82, 82, 240),
            AssistantState.ERROR: QColor(255, 23, 68, 240),
        }
        border_col = state_border_colors.get(self.current_state, QColor(0, 229, 255, 180))
        painter.strokePath(path, QPen(border_col, 1.8))

        # 2. Draw Left Glowing Pulsing Orb
        pulse_scale = 1.0 + 0.08 * math.sin(self.pulse_phase)
        base_radius = 20.0
        radius = base_radius * pulse_scale

        orb_center_x = 34
        orb_center_y = 34

        # Glow Gradient
        glow = QRadialGradient(orb_center_x, orb_center_y, radius * 1.5)
        glow.setColorAt(0.0, border_col)
        glow.setColorAt(0.7, QColor(border_col.red(), border_col.green(), border_col.blue(), 60))
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))

        painter.setBrush(QBrush(glow))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPoint(orb_center_x, orb_center_y), int(radius * 1.5), int(radius * 1.5))

        # Inner Orb Core
        core_grad = QRadialGradient(orb_center_x - radius * 0.2, orb_center_y - radius * 0.2, radius)
        core_grad.setColorAt(0.0, QColor(255, 255, 255, 240))
        core_grad.setColorAt(0.5, border_col)
        core_grad.setColorAt(1.0, QColor(15, 20, 35, 220))

        painter.setBrush(QBrush(core_grad))
        painter.setPen(QPen(QColor(255, 255, 255, 200), 1.0))
        painter.drawEllipse(QPoint(orb_center_x, orb_center_y), int(radius), int(radius))

        # "A" Monogram in Orb
        painter.setPen(QPen(QColor(10, 15, 29), 2))
        font = QFont("Segoe UI", 10, QFont.Bold)
        painter.setFont(font)
        painter.drawText(QRectF(orb_center_x - 10, orb_center_y - 10, 20, 20), Qt.AlignCenter, "A")

    # Mouse Dragging
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._is_dragging = True
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._is_dragging and event.buttons() == Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._is_dragging = False
