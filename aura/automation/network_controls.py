"""
Portable Windows Network & Connectivity Controls for Project AURA.
Works on any Windows 10/11 laptop using standard OS APIs (netsh, ipconfig, ping,
WinRT Radio, and Windows Settings URIs) with strict input validation.
"""

from __future__ import annotations
import os
import re
import time
import base64
import socket
import logging
import subprocess
from typing import Any, Optional

from aura.ai.language import pick_msg
from aura.automation.ui_automation import WindowsUIAutomation

logger = logging.getLogger("Aura.NetworkControls")

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


class NetworkControls:
    @staticmethod
    def _run_cmd(args: list[str], timeout: int = 8) -> tuple[int, str, str]:
        res = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_NO_WINDOW,
            timeout=timeout,
        )
        return res.returncode, (res.stdout or "").strip(), (res.stderr or "").strip()

    @classmethod
    def get_network_status(cls, language: str = "en") -> tuple[bool, str]:
        """Returns active Wi-Fi SSID, signal, local IPv4, and internet reachability."""
        try:
            # 1. Local IPv4 via socket
            local_ip = "Unavailable"
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.settimeout(1.0)
                    s.connect(("8.8.8.8", 80))
                    local_ip = s.getsockname()[0]
            except Exception:
                try:
                    local_ip = socket.gethostbyname(socket.gethostname())
                except Exception:
                    pass

            # 2. Wi-Fi details via netsh
            ssid = ""
            signal = ""
            state = ""
            rc, out, _ = cls._run_cmd(["netsh", "wlan", "show", "interfaces"], timeout=5)
            if rc == 0 and out:
                m_state = re.search(r"^\s*State\s*:\s*(.+)$", out, re.MULTILINE | re.IGNORECASE)
                m_ssid = re.search(r"^\s*SSID\s*:\s*(.+)$", out, re.MULTILINE | re.IGNORECASE)
                m_sig = re.search(r"^\s*Signal\s*:\s*(.+)$", out, re.MULTILINE | re.IGNORECASE)
                if m_state:
                    state = m_state.group(1).strip()
                if m_ssid:
                    ssid = m_ssid.group(1).strip()
                if m_sig:
                    signal = m_sig.group(1).strip()

            # 3. Quick DNS / Internet check
            online = False
            try:
                socket.getaddrinfo("dns.google", 443)
                online = True
            except Exception:
                online = False

            if ssid and "connected" in state.lower():
                en = (
                    f"Connected to Wi-Fi '{ssid}'"
                    + (f" with {signal} signal" if signal else "")
                    + f". Local IP is {local_ip} and internet is {'online' if online else 'offline'}."
                )
                hi = (
                    f"Wi-Fi '{ssid}' se connected hain"
                    + (f" ({signal} signal)" if signal else "")
                    + f". Local IP {local_ip} hai aur internet {'online' if online else 'offline'} hai."
                )
            else:
                en = (
                    f"Wi-Fi is not connected (state: {state or 'disconnected'}). "
                    f"Local IP is {local_ip} and internet is {'online' if online else 'offline'}."
                )
                hi = (
                    f"Wi-Fi connected nahi hai (status: {state or 'disconnected'}). "
                    f"Local IP {local_ip} hai aur internet {'online' if online else 'offline'} hai."
                )
            return True, pick_msg(language, en, hi)
        except Exception as e:
            return False, f"Failed to check network status: {e}"

    @classmethod
    def test_network_ping(cls, host: str = "8.8.8.8", language: str = "en") -> tuple[bool, str]:
        """Tests connectivity and latency to a validated hostname or IP address."""
        clean_host = re.sub(r"[^A-Za-z0-9.\-]", "", (host or "8.8.8.8").strip())
        if not clean_host:
            clean_host = "8.8.8.8"
        try:
            rc, out, _ = cls._run_cmd(["ping", "-n", "2", "-w", "2000", clean_host], timeout=8)
            avg_m = re.search(r"Average\s*=\s*(\d+ms)", out, re.IGNORECASE)
            if rc == 0:
                lat = avg_m.group(1) if avg_m else "responsive"
                return True, pick_msg(
                    language,
                    f"Internet connectivity check succeeded: {clean_host} responded ({lat}).",
                    f"Network test pass hua: {clean_host} se response mil raha hai ({lat}).",
                )
            return False, pick_msg(
                language,
                f"Could not reach {clean_host}. Check your internet connection.",
                f"{clean_host} tak network nahi pahunch pa raha hai. Connection check karein.",
            )
        except Exception as e:
            return False, f"Ping check failed: {e}"

    @classmethod
    def _set_winrt_radio_state(cls, radio_kind: str, enabled: bool) -> str:
        """Sets Windows WinRT Radio state ('WiFi' or 'Bluetooth'). Returns status string."""
        desired = "On" if enabled else "Off"
        d = chr(36)
        ps = f'''
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Devices.Radios.Radio, Windows.Devices.Radios, ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioAccessStatus, Windows.Devices.Radios, ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioState, Windows.Devices.Radios, ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioKind, Windows.Devices.Radios, ContentType=WindowsRuntime] | Out-Null
{d}methods = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ {d}_.Name -eq 'AsTask' -and {d}_.IsGenericMethod -and {d}_.GetParameters().Count -eq 1 }}
{d}asTaskOp = ({d}methods | Where-Object {{ {d}_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation*' }})[0]
function Await-WinRT({d}op, {d}type) {{
    {d}t = {d}asTaskOp.MakeGenericMethod({d}type).Invoke({d}null, @({d}op))
    {d}t.Wait() | Out-Null
    return {d}t.Result
}}
{d}radios = Await-WinRT ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
{d}target = {d}radios | Where-Object {{ {d}_.Kind -eq [Windows.Devices.Radios.RadioKind]::{radio_kind} }} | Select-Object -First 1
if ({d}null -eq {d}target) {{ Write-Output "NO_RADIO"; exit 0 }}
{d}res = Await-WinRT ({d}target.SetStateAsync([Windows.Devices.Radios.RadioState]::{desired})) ([Windows.Devices.Radios.RadioAccessStatus])
Write-Output {d}res.ToString()
'''
        enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
        _, out, _ = cls._run_cmd(["powershell", "-NoProfile", "-EncodedCommand", enc], timeout=10)
        return out

    @classmethod
    def toggle_wifi(cls, enabled: bool, language: str = "en") -> tuple[bool, str]:
        """Enables or disables the Wi-Fi radio/adapter safely using WinRT Radio or netsh."""
        try:
            out = cls._set_winrt_radio_state("WiFi", enabled)
            if "Allowed" in out:
                return True, pick_msg(
                    language,
                    f"Turned Wi-Fi {'on' if enabled else 'off'}.",
                    f"Wi-Fi {'on' if enabled else 'band'} kar diya hai.",
                )

            admin_flag = "enabled" if enabled else "disabled"
            rc2, _, _ = cls._run_cmd(["netsh", "interface", "set", "interface", "Wi-Fi", f"admin={admin_flag}"], timeout=6)
            if rc2 == 0:
                return True, pick_msg(
                    language,
                    f"Turned Wi-Fi {'on' if enabled else 'off'}.",
                    f"Wi-Fi {'on' if enabled else 'band'} kar diya hai.",
                )

            return WindowsUIAutomation.set_windows_settings_toggle(
                settings_uri="ms-settings:network-wifi",
                control_names=["wi-fi"],
                enabled=enabled,
                label="Wi-Fi",
                language=language,
            )
        except Exception as e:
            return False, f"Failed to toggle Wi-Fi: {e}"

    @classmethod
    def connect_wifi(cls, ssid: str = "", language: str = "en") -> tuple[bool, str]:
        """Connects to a saved Wi-Fi profile by SSID or opens Wi-Fi Settings."""
        clean_ssid = re.sub(r"[\r\n\"`;|&]", "", (ssid or "").strip())
        if not clean_ssid:
            os.startfile("ms-settings:network-wifi")
            return True, pick_msg(
                language,
                "Opened Wi-Fi settings so you can pick a network.",
                "Wi-Fi settings khol di hain taaki aap network select kar sakein.",
            )
        try:
            rc, out, err = cls._run_cmd(["netsh", "wlan", "connect", f"name={clean_ssid}"], timeout=8)
            if rc == 0:
                return True, pick_msg(
                    language,
                    f"Connecting to Wi-Fi network '{clean_ssid}'.",
                    f"Wi-Fi network '{clean_ssid}' se connect kar raha hoon.",
                )
            return False, pick_msg(
                language,
                f"Could not connect to '{clean_ssid}': {out or err}",
                f"'{clean_ssid}' se connect nahi ho paaya: {out or err}",
            )
        except Exception as e:
            return False, f"Wi-Fi connection failed: {e}"

    @classmethod
    def toggle_bluetooth(cls, enabled: bool, language: str = "en") -> tuple[bool, str]:
        """Enables or disables Bluetooth via WinRT Radio API."""
        try:
            out = cls._set_winrt_radio_state("Bluetooth", enabled)
            if "Allowed" in out:
                return True, pick_msg(
                    language,
                    f"Turned Bluetooth {'on' if enabled else 'off'}.",
                    f"Bluetooth {'on' if enabled else 'band'} kar diya hai.",
                )
            return WindowsUIAutomation.set_windows_settings_toggle(
                settings_uri="ms-settings:bluetooth",
                control_names=["bluetooth"],
                enabled=enabled,
                label="Bluetooth",
                language=language,
            )
        except Exception as e:
            return False, f"Failed to toggle Bluetooth: {e}"

    @classmethod
    def toggle_airplane_mode(cls, enabled: bool, language: str = "en") -> tuple[bool, str]:
        """Actually turns Windows Airplane mode ON or OFF via Windows UI Automation."""
        return WindowsUIAutomation.set_windows_settings_toggle(
            settings_uri="ms-settings:network-airplanemode",
            control_names=["airplane mode", "isairplanemodeenabled"],
            enabled=enabled,
            label="Airplane mode",
            language=language,
        )

    @classmethod
    def toggle_hotspot(cls, enabled: bool, language: str = "en") -> tuple[bool, str]:
        """Actually turns Windows Mobile Hotspot ON or OFF via Windows UI Automation."""
        return WindowsUIAutomation.set_windows_settings_toggle(
            settings_uri="ms-settings:network-mobilehotspot",
            control_names=["mobile hotspot", "internetsharingenabled"],
            enabled=enabled,
            label="Mobile hotspot",
            language=language,
        )

    @classmethod
    def open_network_settings(cls, section: str = "wifi", language: str = "en") -> tuple[bool, str]:
        """Opens specific Windows Network / System Settings panels."""
        uri_map = {
            "wifi": "ms-settings:network-wifi",
            "bluetooth": "ms-settings:bluetooth",
            "hotspot": "ms-settings:network-mobilehotspot",
            "airplane": "ms-settings:network-airplanemode",
            "vpn": "ms-settings:network-vpn",
            "proxy": "ms-settings:network-proxy",
            "status": "ms-settings:network-status",
            "display": "ms-settings:display",
            "sound": "ms-settings:sound",
            "battery": "ms-settings:batterysaver",
        }
        key = (section or "wifi").strip().lower()
        uri = uri_map.get(key, "ms-settings:network-status")
        try:
            os.startfile(uri)
            return True, pick_msg(
                language,
                f"Opened Windows {key} settings.",
                f"Windows {key} settings open kar di hain.",
            )
        except Exception as e:
            return False, f"Could not open settings '{key}': {e}"

    @classmethod
    def flush_dns_and_renew(cls, language: str = "en") -> tuple[bool, str]:
        """Flushes the local Windows DNS resolver cache cleanly (HIGH risk confirmation)."""
        try:
            rc, out, err = cls._run_cmd(["ipconfig", "/flushdns"], timeout=8)
            if rc == 0:
                return True, pick_msg(
                    language,
                    "Flushed the Windows DNS cache successfully.",
                    "Windows DNS cache safalta se flush/refresh kar diya gaya.",
                )
            return False, f"DNS flush failed: {out or err}"
        except Exception as e:
            return False, f"DNS flush failed: {e}"
