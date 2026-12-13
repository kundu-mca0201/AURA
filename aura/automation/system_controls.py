"""
System controls for Windows.
Manages audio volume, power status, system metrics, and session operations.
"""

from __future__ import annotations
import os
import sys
import time
import psutil
import logging
import subprocess
from typing import Any, Optional

logger = logging.getLogger("Aura.SystemControls")


class SystemControls:
    @staticmethod
    def _get_endpoint_volume():
        import pythoncom
        pythoncom.CoInitialize()
        from pycaw.pycaw import AudioUtilities
        devices = AudioUtilities.GetSpeakers()
        if hasattr(devices, "EndpointVolume"):
            return devices.EndpointVolume
        from pycaw.pycaw import IAudioEndpointVolume
        from comtypes import CLSCTX_ALL
        interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return interface.QueryInterface(IAudioEndpointVolume)

    @staticmethod
    def get_volume() -> int:
        """Returns current master volume percentage (0-100)."""
        try:
            volume = SystemControls._get_endpoint_volume()
            scalar = volume.GetMasterVolumeLevelScalar()
            return int(round(scalar * 100))
        except Exception as e:
            logger.debug("pycaw volume retrieval failed: %s", e)
            return 50  # Fallback estimate

    @staticmethod
    def set_volume(level: int) -> tuple[bool, str]:
        """Sets master volume to an exact percentage (0-100)."""
        level = max(0, min(100, level))
        try:
            volume = SystemControls._get_endpoint_volume()
            volume.SetMasterVolumeLevelScalar(level / 100.0, None)
            volume.SetMute(0, None)
            return True, f"Volume set to {level}%"
        except Exception as e:
            logger.warning("pycaw set_volume failed: %s", e)
            return False, f"Could not set volume: {e}"

    @staticmethod
    def adjust_volume(delta: int) -> tuple[bool, str]:
        """Adjusts master volume by delta percentage (e.g. +10 or -15)."""
        curr = SystemControls.get_volume()
        new_vol = max(0, min(100, curr + delta))
        return SystemControls.set_volume(new_vol)

    @staticmethod
    def mute_volume() -> tuple[bool, str]:
        try:
            volume = SystemControls._get_endpoint_volume()
            volume.SetMute(1, None)
            return True, "Audio muted"
        except Exception as e:
            return False, f"Failed to mute: {e}"

    @staticmethod
    def unmute_volume() -> tuple[bool, str]:
        try:
            volume = SystemControls._get_endpoint_volume()
            volume.SetMute(0, None)
            return True, "Audio unmuted"
        except Exception as e:
            return False, f"Failed to unmute: {e}"

    @staticmethod
    def get_battery_status() -> dict[str, Any]:
        """Returns battery charge percentage and power plugged status."""
        try:
            battery = psutil.sensors_battery()
            if battery is None:
                return {
                    "has_battery": False,
                    "percent": 100,
                    "is_plugged": True,
                    "message": "Desktop system with direct AC power."
                }
            return {
                "has_battery": True,
                "percent": int(battery.percent),
                "is_plugged": bool(battery.power_plugged),
                "secs_left": battery.secsleft if battery.secsleft > 0 else None,
                "message": f"Battery is at {int(battery.percent)}%, {'plugged in' if battery.power_plugged else 'on battery'}."
            }
        except Exception as e:
            return {"has_battery": False, "percent": 0, "message": f"Battery info unavailable: {e}"}

    @staticmethod
    def get_system_status() -> dict[str, Any]:
        """Returns CPU usage, RAM usage, battery, and uptime."""
        cpu = psutil.cpu_percent(interval=0.1)
        mem = psutil.virtual_memory()
        uptime_sec = time.time() - psutil.boot_time()
        hours = int(uptime_sec // 3600)
        minutes = int((uptime_sec % 3600) // 60)
        battery = SystemControls.get_battery_status()

        return {
            "cpu_percent": cpu,
            "memory_percent": mem.percent,
            "memory_used_gb": round(mem.used / (1024**3), 2),
            "memory_total_gb": round(mem.total / (1024**3), 2),
            "uptime_formatted": f"{hours}h {minutes}m",
            "battery": battery,
            "message": (
                f"CPU usage is {cpu}%, RAM is {mem.percent}%, "
                f"system uptime is {hours} hours {minutes} minutes, "
                f"and battery is {battery['percent']}%."
            )
        }

    @staticmethod
    def lock_workstation() -> tuple[bool, str]:
        """Locks the Windows workstation using user32.dll LockWorkStation."""
        try:
            import ctypes
            ctypes.windll.user32.LockWorkStation()
            return True, "Workstation locked successfully."
        except Exception as e:
            return False, f"Failed to lock workstation: {e}"
