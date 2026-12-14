"""
Cooperative mid-task cancellation flag for Project AURA.
Allows saying 'stop' or clicking Stop at any time to abort in-progress
multi-step plans, PDF/screen summarization, or TTS playback immediately.
"""

from __future__ import annotations
import threading

_TASK_CANCEL_EVENT = threading.Event()


def request_cancel() -> None:
    _TASK_CANCEL_EVENT.set()


def clear_cancel() -> None:
    _TASK_CANCEL_EVENT.clear()


def is_cancelled() -> bool:
    return _TASK_CANCEL_EVENT.is_set()
