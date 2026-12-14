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
from pathlib import Path
from typing import Any, Optional

from aura.ai.language import pick_msg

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
    def get_system_diagnostics() -> tuple[bool, str]:
        """Diagnoses system slowness by checking CPU, RAM, and top resource-using apps."""
        try:
            status = SystemControls.get_system_status()
            procs = []
            for proc in psutil.process_iter(["name", "memory_percent"]):
                try:
                    name = proc.info.get("name") or ""
                    mem_p = proc.info.get("memory_percent") or 0.0
                    if name and not name.startswith(("System", "Idle", "Registry")):
                        procs.append((mem_p, name))
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
            procs.sort(reverse=True)
            top_names = []
            for mem_p, name in procs:
                if name not in top_names:
                    top_names.append(f"{name} ({mem_p:.1f}% RAM)")
                if len(top_names) >= 3:
                    break

            top_str = ", ".join(top_names) if top_names else "background processes"
            msg = (
                f"CPU is at {status['cpu_percent']}% and RAM is at {status['memory_percent']}%. "
                f"Top memory users right now are {top_str}."
            )
            return True, msg
        except Exception as e:
            return False, f"Could not run system diagnostics: {e}"

    @staticmethod
    def lock_workstation() -> tuple[bool, str]:
        """Locks the Windows workstation using user32.dll LockWorkStation."""
        try:
            import ctypes
            ctypes.windll.user32.LockWorkStation()
            return True, "Workstation locked successfully."
        except Exception as e:
            return False, f"Failed to lock workstation: {e}"

    @staticmethod
    def get_brightness() -> int:
        """Returns current laptop display brightness (0-100) via WMI."""
        try:
            res = subprocess.run(
                [
                    "powershell", "-NoProfile", "-Command",
                    "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness | Select-Object -First 1).CurrentBrightness",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                timeout=5,
            )
            val = (res.stdout or "").strip()
            if val.isdigit():
                return max(0, min(100, int(val)))
        except Exception as e:
            logger.debug("get_brightness failed: %s", e)
        return -1

    @staticmethod
    def set_brightness(level: int, language: str = "en") -> tuple[bool, str]:
        """Sets laptop display brightness (0-100) using WMI WmiMonitorBrightnessMethods."""
        level = max(0, min(100, int(level)))
        try:
            res = subprocess.run(
                [
                    "powershell", "-NoProfile", "-Command",
                    f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, {level})",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                timeout=6,
            )
            if res.returncode == 0:
                return True, pick_msg(
                    language,
                    f"Screen brightness set to {level}%.",
                    f"Screen ki brightness {level}% kar di hai.",
                )
            os.startfile("ms-settings:display")
            return True, pick_msg(
                language,
                "This display does not support automatic brightness control, so I opened Display Settings.",
                "Is display par direct brightness control available nahi hai, maine Display Settings khol di hain.",
            )
        except Exception as e:
            return False, f"Could not adjust brightness: {e}"

    @staticmethod
    def adjust_brightness(delta: int, language: str = "en") -> tuple[bool, str]:
        """Adjusts display brightness up or down by delta percent."""
        curr = SystemControls.get_brightness()
        if curr < 0:
            curr = 50
        return SystemControls.set_brightness(max(0, min(100, curr + int(delta))), language=language)

    @staticmethod
    def manage_window(action: str, target: str = "", language: str = "en") -> tuple[bool, str]:
        """Minimizes/maximizes/restores/switches open desktop windows cleanly."""
        act = (action or "").strip().lower()
        tgt = (target or "").strip().lower()
        try:
            if act in ("minimize_all", "show_desktop", "desktop"):
                subprocess.run(
                    ["powershell", "-NoProfile", "-Command", "(New-Object -ComObject Shell.Application).MinimizeAll()"],
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                    timeout=5,
                )
                return True, pick_msg(language, "Minimized all windows to show desktop.", "Saari windows minimize kar di hain.")

            if act in ("restore_all", "undo_minimize"):
                subprocess.run(
                    ["powershell", "-NoProfile", "-Command", "(New-Object -ComObject Shell.Application).UndoMinimizeAll()"],
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                    timeout=5,
                )
                return True, pick_msg(language, "Restored minimized windows.", "Minimize ki hui windows wapas khol di hain.")

            import ctypes
            import ctypes.wintypes
            user32 = ctypes.windll.user32
            own_pid = os.getpid()

            def _find_window(query: str) -> Optional[tuple[int, str]]:
                matches: list[tuple[int, str]] = []
                EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

                def _cb(hwnd, _lp):
                    if not user32.IsWindowVisible(hwnd):
                        return True
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length <= 0:
                        return True
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    title = buf.value.strip()
                    if not title or title == "Program Manager":
                        return True
                    pid = ctypes.wintypes.DWORD()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    if pid.value == own_pid:
                        return True
                    if not query or query in title.lower():
                        matches.append((int(hwnd), title))
                        if query:
                            return False
                    return True

                user32.EnumWindows(EnumProc(_cb), 0)
                return matches[0] if matches else None

            if act == "list":
                found: list[str] = []
                EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

                def _cb_list(hwnd, _lp):
                    if not user32.IsWindowVisible(hwnd):
                        return True
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length <= 0:
                        return True
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    title = buf.value.strip()
                    if title and title not in ("Program Manager", "Default IME", "MSCTFIME UI"):
                        found.append(title)
                    return len(found) < 8

                user32.EnumWindows(EnumProc(_cb_list), 0)
                joined = ", ".join(found[:6]) or "none"
                return True, pick_msg(
                    language,
                    f"Open windows right now: {joined}.",
                    f"Abhi yeh windows khuli hui hain: {joined}.",
                )

            match = _find_window(tgt)
            if not match:
                return False, pick_msg(
                    language,
                    f"Could not find an open window matching '{target}'.",
                    f"'{target}' naam ki koi open window nahi mili.",
                )
            hwnd, title = match
            SW_MINIMIZE, SW_MAXIMIZE, SW_RESTORE = 6, 3, 9
            if act == "minimize":
                user32.ShowWindow(hwnd, SW_MINIMIZE)
                return True, pick_msg(language, f"Minimized '{title}'.", f"'{title}' minimize kar diya.")
            if act == "maximize":
                user32.ShowWindow(hwnd, SW_MAXIMIZE)
                user32.SetForegroundWindow(hwnd)
                return True, pick_msg(language, f"Maximized '{title}'.", f"'{title}' maximize kar diya.")
            # switch / restore / focus
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
            return True, pick_msg(language, f"Switched to '{title}'.", f"'{title}' window par switch kar diya.")
        except Exception as e:
            return False, f"Window control failed: {e}"

    @staticmethod
    def take_screenshot(language: str = "en") -> tuple[bool, str]:
        """Captures the current screen and saves it in Pictures/Screenshots."""
        try:
            from PIL import ImageGrab
            shots_dir = Path.home() / "Pictures" / "Screenshots"
            shots_dir.mkdir(parents=True, exist_ok=True)
            out_path = shots_dir / f"AURA_Screenshot_{int(time.time())}.png"
            img = ImageGrab.grab(all_screens=True)
            img.save(out_path, format="PNG")
            return True, pick_msg(
                language,
                f"Screenshot saved to Screenshots folder as {out_path.name}.",
                f"Screenshot Pictures ke Screenshots folder mein {out_path.name} naam se save kar diya hai.",
            )
        except Exception as e:
            return False, f"Failed to take screenshot: {e}"

    @staticmethod
    def clipboard_action(action: str = "read", text: str = "", language: str = "en") -> tuple[bool, str]:
        """Reads current clipboard text or copies provided text cleanly."""
        import base64
        act = (action or "read").strip().lower()
        try:
            if act == "copy" and text:
                b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
                ps = f"[System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{b64}')) | Set-Clipboard"
                enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
                subprocess.run(
                    ["powershell", "-NoProfile", "-EncodedCommand", enc],
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                    timeout=5,
                )
                return True, pick_msg(language, "Copied text to clipboard.", "Text clipboard par copy kar diya hai.")

            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; Get-Clipboard -Raw"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                timeout=5,
            )
            clip = (res.stdout or "").strip()
            if not clip:
                return True, pick_msg(language, "Your clipboard is empty.", "Clipboard abhi khali hai.")
            snippet = clip[:240] + ("..." if len(clip) > 240 else "")
            return True, pick_msg(
                language,
                f"Your clipboard contains: {snippet}",
                f"Clipboard mein yeh likha hai: {snippet}",
            )
        except Exception as e:
            return False, f"Clipboard access failed: {e}"

    @staticmethod
    def media_control(action: str, language: str = "en") -> tuple[bool, str]:
        """Sends standard Windows media keys (play_pause, next, previous)."""
        vk_map = {
            "play_pause": (0xB3, "Toggled media play/pause.", "Media play/pause kar diya."),
            "pause": (0xB3, "Paused media playback.", "Media pause kar diya."),
            "play": (0xB3, "Resumed media playback.", "Media play kar diya."),
            "next": (0xB0, "Skipped to next track.", "Next track par skip kar diya."),
            "previous": (0xB1, "Went back to previous track.", "Previous track par wapas aa gaye."),
        }
        key = (action or "play_pause").strip().lower()
        vk, en_msg, hi_msg = vk_map.get(key, vk_map["play_pause"])
        try:
            import ctypes
            KEYEVENTF_KEYUP = 0x0002
            ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
            ctypes.windll.user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
            return True, pick_msg(language, en_msg, hi_msg)
        except Exception as e:
            return False, f"Media control failed: {e}"

    @staticmethod
    def system_sleep(language: str = "en") -> tuple[bool, str]:
        """Puts Windows laptop into sleep mode (requires HIGH-risk user confirmation)."""
        try:
            subprocess.Popen(
                ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            return True, pick_msg(language, "Putting your laptop to sleep.", "Laptop sleep mode mein daal raha hoon.")
        except Exception as e:
            return False, f"Failed to sleep laptop: {e}"

    @staticmethod
    def system_restart(language: str = "en") -> tuple[bool, str]:
        """Restarts Windows after 5s delay (requires HIGH-risk user confirmation)."""
        try:
            subprocess.Popen(["shutdown", "/r", "/t", "5"], creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            return True, pick_msg(language, "Restarting Windows in 5 seconds.", "Windows 5 second mein restart hoga.")
        except Exception as e:
            return False, f"Failed to restart Windows: {e}"

    @staticmethod
    def system_shutdown(language: str = "en") -> tuple[bool, str]:
        """Shuts down Windows after 5s delay (requires HIGH-risk user confirmation)."""
        try:
            subprocess.Popen(["shutdown", "/s", "/t", "5"], creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            return True, pick_msg(language, "Shutting down Windows in 5 seconds.", "Windows 5 second mein shut down hoga.")
        except Exception as e:
            return False, f"Failed to shut down Windows: {e}"

    @staticmethod
    def toggle_night_light(enabled: bool, language: str = "en") -> tuple[bool, str]:
        """Turns Windows Night light ON or OFF via Windows UI Automation."""
        from aura.automation.ui_automation import WindowsUIAutomation
        return WindowsUIAutomation.set_windows_settings_toggle(
            settings_uri="ms-settings:nightlight",
            control_names=["night light", "turn on now", "turn off now"],
            enabled=enabled,
            label="Night light",
            language=language,
        )

    @staticmethod
    def toggle_dark_mode(enabled: bool, language: str = "en") -> tuple[bool, str]:
        """Switches Windows Dark / Light mode via HKCU Personalize registry + WM_SETTINGCHANGE."""
        try:
            import winreg
            import ctypes
            val = 0 if enabled else 1
            subkey = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, subkey) as key:
                winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, val)
                winreg.SetValueEx(key, "SystemUsesLightTheme", 0, winreg.REG_DWORD, val)
            HWND_BROADCAST = 0xFFFF
            WM_SETTINGCHANGE = 0x001A
            ctypes.windll.user32.SendMessageTimeoutW(
                HWND_BROADCAST, WM_SETTINGCHANGE, 0, "ImmersiveColorSet", 2, 1000, None
            )
            mode_name = "Dark mode" if enabled else "Light mode"
            return True, pick_msg(language, f"Switched Windows to {mode_name}.", f"Windows ko {mode_name} par set kar diya hai.")
        except Exception as e:
            return False, f"Could not toggle theme mode: {e}"
