"""
Floating Desktop Assistant Widget for Project AURA.
Starts as a minimal, always-on-top glowing circular orb that expands into
the full cyberpunk command panel when clicked, and can collapse back or hide
to the system tray without stopping background operation.
"""

from __future__ import annotations
import math
from typing import Optional

from PySide6.QtCore import Qt, QPoint, QTimer, Signal, Slot, QRectF
from PySide6.QtGui import QColor, QPainter, QRadialGradient, QBrush, QPen, QFont, QPainterPath
from PySide6.QtWidgets import (
    QWidget, QLineEdit, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QApplication, QMenu
)

from aura.core.event_bus import get_event_bus, AuraEvent
from aura.core.assistant_controller import get_assistant_controller, AssistantState


class FloatingOrbWidget(QWidget):
    state_signal = Signal(str)
    response_signal = Signal(str)
    hide_widget_signal = Signal()
    show_widget_signal = Signal()

    COLLAPSED_W = 72
    COLLAPSED_H = 72
    EXPANDED_W = 360
    EXPANDED_H = 120
    ORB_X = 36
    ORB_Y = 36

    def __init__(self, on_hide_callback=None, on_exit_callback=None):
        super().__init__()
        self.controller = get_assistant_controller()
        self.event_bus = get_event_bus()
        self._on_hide_callback = on_hide_callback
        self._on_exit_callback = on_exit_callback

        # Always-on-top, frameless translucent floating window (keep visible without Qt.Tool)
        self.setWindowFlags(
            Qt.Window |
            Qt.FramelessWindowHint |
            Qt.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)

        self.current_state = self.controller.state
        self.pulse_phase = 0.0
        self._expanded = False

        # Drag vs Click tracking
        self._is_dragging = False
        self._moved_during_press = False
        self._drag_pos = QPoint()
        self._press_global_pos = QPoint()

        self._setup_ui()
        self._connect_events()
        self._apply_mode()

        # 30 FPS pulse animation
        self.anim_timer = QTimer(self)
        self.anim_timer.timeout.connect(self._on_animate)
        self.anim_timer.start(33)

        # Position orb visibly in bottom-right above taskbar
        screen = QApplication.primaryScreen().availableGeometry()
        self.move(max(30, screen.right() - 120), max(30, screen.bottom() - 120))

    def _setup_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(10, 10, 10, 10)
        root_layout.setSpacing(8)

        # Top Bar (Status + Quick Buttons)
        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(58, 2, 2, 2)  # Leave space for orb on left
        top_bar.setSpacing(6)

        self.status_label = QLabel("● STANDBY (HEY AURA)", self)
        self.status_label.setStyleSheet("""
            QLabel {
                color: #00E5FF;
                font-family: 'Segoe UI', sans-serif;
                font-size: 11px;
                font-weight: 800;
                letter-spacing: 0.4px;
                background: transparent;
            }
        """)
        top_bar.addWidget(self.status_label)
        top_bar.addStretch()

        # Stop Speaking / Summarising Button (visible while speaking)
        self.stop_speak_btn = QPushButton("⏹", self)
        self.stop_speak_btn.setFixedSize(26, 26)
        self.stop_speak_btn.setToolTip("Stop Speaking / Summarising")
        self.stop_speak_btn.setStyleSheet("""
            QPushButton {
                background-color: #2B121A;
                border: 1px solid #FF5252;
                border-radius: 13px;
                color: #FF8A80;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #FF5252;
                color: #FFFFFF;
            }
        """)
        self.stop_speak_btn.clicked.connect(self.controller.stop_speaking)
        self.stop_speak_btn.hide()
        top_bar.addWidget(self.stop_speak_btn)

        # Mic Toggle Button
        self.mic_btn = QPushButton("🎤", self)
        self.mic_btn.setFixedSize(26, 26)
        self.mic_btn.setToolTip("Mute / Unmute Microphone")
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
        self.dash_btn = QPushButton("📊", self)
        self.dash_btn.setFixedSize(26, 26)
        self.dash_btn.setToolTip("Open System Dashboard")
        self.dash_btn.setStyleSheet("""
            QPushButton {
                background-color: #162035;
                border: 1px solid #76FF03;
                border-radius: 13px;
                color: #FFFFFF;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #76FF03;
                color: #000000;
            }
        """)
        self.dash_btn.clicked.connect(self._open_dashboard)
        top_bar.addWidget(self.dash_btn)

        # Collapse to Circle Button
        self.collapse_btn = QPushButton("—", self)
        self.collapse_btn.setFixedSize(22, 22)
        self.collapse_btn.setToolTip("Collapse to Circle Orb")
        self.collapse_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                border: none;
                color: #8E9BAE;
                font-size: 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                color: #00E5FF;
            }
        """)
        self.collapse_btn.clicked.connect(self.collapse_to_orb)
        top_bar.addWidget(self.collapse_btn)

        # Hide to Tray Button (keeps background AURA running!)
        self.hide_btn = QPushButton("✖", self)
        self.hide_btn.setFixedSize(22, 22)
        self.hide_btn.setToolTip("Hide to System Tray (Keep Running)")
        self.hide_btn.setStyleSheet("""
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
        self.hide_btn.clicked.connect(self.hide_to_background)
        top_bar.addWidget(self.hide_btn)

        root_layout.addLayout(top_bar)

        # Command Input Line
        self.cmd_input = QLineEdit(self)
        self.cmd_input.setPlaceholderText("Say 'Hey Aura' or type a command...")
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

    def _apply_mode(self) -> None:
        widgets = (
            self.status_label,
            self.mic_btn,
            self.dash_btn,
            self.collapse_btn,
            self.hide_btn,
            self.cmd_input,
        )
        if self._expanded:
            self.setFixedSize(self.EXPANDED_W, self.EXPANDED_H)
            for w in widgets:
                w.show()
            if self.current_state in (AssistantState.SPEAKING, AssistantState.PROCESSING) or self.controller.tts.is_speaking:
                self.stop_speak_btn.show()
            else:
                self.stop_speak_btn.hide()
            self._clamp_to_screen()
            self.cmd_input.setFocus()
            self.setToolTip("")
        else:
            self.stop_speak_btn.hide()
            for w in widgets:
                w.hide()
            self.setFixedSize(self.COLLAPSED_W, self.COLLAPSED_H)
            self._clamp_to_screen()
            self.setToolTip("AURA — Click to open panel | Right-click for options | Drag to move")
        self.update()

    def _clamp_to_screen(self) -> None:
        screen = QApplication.primaryScreen().availableGeometry()
        x = min(max(screen.left() + 8, self.x()), screen.right() - self.width() - 8)
        y = min(max(screen.top() + 8, self.y()), screen.bottom() - self.height() - 8)
        self.move(x, y)

    def expand_panel(self) -> None:
        if not self._expanded:
            self._expanded = True
            self._apply_mode()

    def collapse_to_orb(self) -> None:
        if self._expanded:
            self._expanded = False
            self._apply_mode()

    def toggle_expand(self) -> None:
        if self._expanded:
            self.collapse_to_orb()
        else:
            self.expand_panel()

    def hide_to_background(self, notify: bool = True) -> None:
        """Hides the floating popup while keeping background standby active."""
        self.collapse_to_orb()
        self.hide()
        if notify and callable(self._on_hide_callback):
            self._on_hide_callback()

    def show_widget(self, expanded: bool = False) -> None:
        self._expanded = expanded
        self._apply_mode()
        self.show()
        self.raise_()
        self.activateWindow()

    def toggle_visibility(self) -> None:
        """Toggles widget visibility cleanly (used by global shortcut Ctrl+Alt+A)."""
        if self.isVisible():
            self.hide_to_background(notify=False)
        else:
            self.show_widget(expanded=False)

    def _connect_events(self) -> None:
        self.state_signal.connect(self._update_state)
        self.response_signal.connect(self._show_response)
        self.hide_widget_signal.connect(lambda: self.hide_to_background(notify=False))
        self.show_widget_signal.connect(lambda: self.show_widget(expanded=False))

        self.event_bus.subscribe(
            AuraEvent.STATE_CHANGED,
            lambda data: self.state_signal.emit(data.get("state", AssistantState.BACKGROUND_STANDBY.value))
        )
        self.event_bus.subscribe(
            AuraEvent.SPEAK_START,
            lambda data: self.response_signal.emit(data.get("text", ""))
        )
        self.event_bus.subscribe(
            AuraEvent.LIFECYCLE_HIDE_WIDGET,
            lambda _data: self.hide_widget_signal.emit()
        )
        self.event_bus.subscribe(
            AuraEvent.LIFECYCLE_SHOW_WIDGET,
            lambda _data: self.show_widget_signal.emit()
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
        self.mic_btn.setText("🔇" if self.current_state == AssistantState.MICROPHONE_MUTED else "🎤")
        if self._expanded and (self.current_state in (AssistantState.SPEAKING, AssistantState.PROCESSING) or self.controller.tts.is_speaking):
            self.stop_speak_btn.show()
        else:
            self.stop_speak_btn.hide()
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"""
            color: {color};
            font-family: 'Segoe UI', sans-serif;
            font-size: 11px;
            font-weight: 800;
            background: transparent;
        """)
        if not self._expanded:
            self.setToolTip(f"AURA ({text.lstrip('● ')}) — Click to open panel")
        self.update()

    @Slot(str)
    def _show_response(self, text: str) -> None:
        snippet = (text[:28] + "...") if len(text) > 28 else text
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

        state_border_colors = {
            AssistantState.BACKGROUND_STANDBY: QColor(0, 229, 255, 190),
            AssistantState.WAKE_WORD_DETECTED: QColor(0, 255, 200, 230),
            AssistantState.ACTIVE_LISTENING: QColor(118, 255, 3, 230),
            AssistantState.PROCESSING: QColor(255, 214, 0, 230),
            AssistantState.SPEAKING: QColor(224, 64, 251, 230),
            AssistantState.RETURN_TO_STANDBY: QColor(0, 229, 255, 190),
            AssistantState.MICROPHONE_MUTED: QColor(255, 82, 82, 200),
            AssistantState.APPLICATION_EXITING: QColor(255, 23, 68, 240),
            AssistantState.AWAITING_CONFIRMATION: QColor(255, 82, 82, 240),
            AssistantState.ERROR: QColor(255, 23, 68, 240),
        }
        border_col = state_border_colors.get(self.current_state, QColor(0, 229, 255, 190))

        # Draw panel capsule ONLY when expanded; when collapsed draw a dark circular backing
        if self._expanded:
            path = QPainterPath()
            path.addRoundedRect(QRectF(2, 2, self.width() - 4, self.height() - 4), 16, 16)
            painter.fillPath(path, QBrush(QColor(10, 15, 29, 240)))
            painter.strokePath(path, QPen(border_col, 1.8))
        else:
            painter.setBrush(QBrush(QColor(10, 15, 29, 235)))
            painter.setPen(QPen(border_col, 2.0))
            painter.drawEllipse(QPoint(self.ORB_X, self.ORB_Y), 28, 28)

        # Draw Glowing Pulsing Circular Orb (always visible in both collapsed & expanded modes)
        pulse_scale = 1.0 + 0.08 * math.sin(self.pulse_phase)
        base_radius = 20.0
        radius = base_radius * pulse_scale

        orb_center_x = self.ORB_X
        orb_center_y = self.ORB_Y

        glow = QRadialGradient(orb_center_x, orb_center_y, radius * 1.55)
        glow.setColorAt(0.0, border_col)
        glow.setColorAt(0.65, QColor(border_col.red(), border_col.green(), border_col.blue(), 75))
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))

        painter.setBrush(QBrush(glow))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPoint(orb_center_x, orb_center_y), int(radius * 1.55), int(radius * 1.55))

        core_grad = QRadialGradient(orb_center_x - radius * 0.2, orb_center_y - radius * 0.2, radius)
        core_grad.setColorAt(0.0, QColor(255, 255, 255, 245))
        core_grad.setColorAt(0.5, border_col)
        core_grad.setColorAt(1.0, QColor(12, 18, 34, 240))

        painter.setBrush(QBrush(core_grad))
        painter.setPen(QPen(QColor(255, 255, 255, 210), 1.2))
        painter.drawEllipse(QPoint(orb_center_x, orb_center_y), int(radius), int(radius))

        painter.setPen(QPen(QColor(10, 15, 29), 2))
        font = QFont("Segoe UI", 10, QFont.Bold)
        painter.setFont(font)
        painter.drawText(QRectF(orb_center_x - 10, orb_center_y - 10, 20, 20), Qt.AlignCenter, "A")

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._is_dragging = True
            self._moved_during_press = False
            self._press_global_pos = event.globalPosition().toPoint()
            self._drag_pos = self._press_global_pos - self.frameGeometry().topLeft()
            event.accept()
        elif event.button() == Qt.RightButton:
            self._show_context_menu(event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._is_dragging and event.buttons() == Qt.LeftButton:
            curr = event.globalPosition().toPoint()
            if (curr - self._press_global_pos).manhattanLength() > 5:
                self._moved_during_press = True
            if self._moved_during_press:
                self.move(curr - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            was_click = not self._moved_during_press
            self._is_dragging = False
            if was_click:
                if not self._expanded:
                    self.expand_panel()
                else:
                    local_pt = event.position()
                    dx = local_pt.x() - self.ORB_X
                    dy = local_pt.y() - self.ORB_Y
                    if (dx * dx + dy * dy) <= (28 * 28):
                        self.collapse_to_orb()
            event.accept()

    def _show_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #141A28;
                color: #FFFFFF;
                border: 1px solid #00E5FF;
                border-radius: 8px;
                padding: 4px;
                font-family: 'Segoe UI', sans-serif;
            }
            QMenu::item {
                padding: 6px 18px;
                border-radius: 4px;
            }
            QMenu::item:selected {
                background-color: #00E5FF;
                color: #000000;
            }
        """)

        toggle_label = "Collapse to Circle" if self._expanded else "Open Command Panel"
        toggle_action = menu.addAction(toggle_label)
        stop_speak_action = None
        if self.current_state in (AssistantState.SPEAKING, AssistantState.PROCESSING) or self.controller.tts.is_speaking:
            stop_speak_action = menu.addAction("⏹ Stop Task / Speaking")
        hide_action = menu.addAction("Hide Widget (Ctrl+Alt+A)")
        dash_action = menu.addAction("Open Dashboard")
        settings_action = menu.addAction("Settings")
        menu.addSeparator()
        mic_label = "Unmute Microphone" if self.controller.is_microphone_muted else "Mute Microphone"
        mic_action = menu.addAction(mic_label)
        menu.addSeparator()
        exit_action = menu.addAction("Exit AURA")

        chosen = menu.exec(global_pos)
        if chosen == toggle_action:
            self.toggle_expand()
        elif stop_speak_action is not None and chosen == stop_speak_action:
            self.controller.stop_speaking()
        elif chosen == hide_action:
            self.hide_to_background()
        elif chosen == dash_action:
            self._open_dashboard()
        elif chosen == settings_action:
            from aura.ui.settings import open_settings_window
            open_settings_window()
        elif chosen == mic_action:
            self._toggle_mic()
        elif chosen == exit_action:
            if callable(self._on_exit_callback):
                self._on_exit_callback()
            else:
                QApplication.quit()
