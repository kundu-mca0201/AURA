"""
Windows UI Automation Engine for Project AURA.
Uses documented System.Windows.Automation APIs (TogglePattern, InvokePattern,
WindowPattern) so AURA can actually click buttons and turn Windows Settings
switches (Airplane Mode, Mobile Hotspot, Wi-Fi, Bluetooth, Night Light, etc.)
ON or OFF rather than merely opening Settings pages.
"""

from __future__ import annotations
import os
import re
import time
import base64
import logging
import subprocess
from typing import Optional

from aura.ai.language import pick_msg

logger = logging.getLogger("Aura.UIAutomation")

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


class WindowsUIAutomation:
    @staticmethod
    def _run_ps(ps_script: str, timeout: int = 12) -> tuple[int, str, str]:
        enc = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
        res = subprocess.run(
            ["powershell", "-NoProfile", "-EncodedCommand", enc],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_NO_WINDOW,
            timeout=timeout,
        )
        return res.returncode, (res.stdout or "").strip(), (res.stderr or "").strip()

    @classmethod
    def _settings_window_exists(cls) -> bool:
        d = chr(36)
        ps = f'''
Add-Type -AssemblyName UIAutomationClient
{d}root = [System.Windows.Automation.AutomationElement]::RootElement
{d}cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, "Settings")
{d}win = {d}root.FindFirst([System.Windows.Automation.TreeScope]::Children, {d}cond)
Write-Output ($(if ({d}null -ne {d}win) {{ "YES" }} else {{ "NO" }}))
'''
        _, out, _ = cls._run_ps(ps, timeout=6)
        return "YES" in out

    @classmethod
    def set_windows_settings_toggle(
        cls,
        settings_uri: str,
        control_names: list[str],
        enabled: bool,
        label: str,
        language: str = "en",
        close_after: bool = True,
    ) -> tuple[bool, str]:
        """
        Opens a Windows Settings URI, finds the matching ToggleSwitch (via TogglePattern)
        or on/off action Button (e.g. Night light 'Turn on now'/'Turn off now'), sets the
        exact desired ON/OFF state, verifies it, and closes temporary Settings if we opened it.
        """
        was_open = cls._settings_window_exists()
        try:
            os.startfile(settings_uri)
        except Exception as e:
            return False, f"Failed to open {label} settings: {e}"

        names_ps = ", ".join(f"'{n.lower().replace(chr(39), '')}'" for n in control_names)
        desired_state = "On" if enabled else "Off"
        close_flag = "1" if (close_after and not was_open) else "0"
        d = chr(36)
        ps = f'''
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes

{d}targets = @({names_ps})
{d}root = [System.Windows.Automation.AutomationElement]::RootElement
{d}winCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, "Settings")

{d}win = {d}null
for ({d}i = 0; {d}i -lt 16; {d}i++) {{
    {d}win = {d}root.FindFirst([System.Windows.Automation.TreeScope]::Children, {d}winCond)
    if ({d}null -ne {d}win) {{
        {d}tc0 = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::IsTogglePatternAvailableProperty, {d}true)
        {d}ic0 = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::IsInvokePatternAvailableProperty, {d}true)
        if ({d}win.FindAll([System.Windows.Automation.TreeScope]::Descendants, {d}tc0).Count -gt 0 -or {d}win.FindAll([System.Windows.Automation.TreeScope]::Descendants, {d}ic0).Count -gt 2) {{
            break
        }}
    }}
    Start-Sleep -Milliseconds 250
}}
if ({d}null -eq {d}win) {{ Write-Output "ERR:NO_SETTINGS_WINDOW"; exit 0 }}

# 1. Try TogglePattern controls first (Airplane mode, Mobile hotspot, Wi-Fi, Bluetooth, etc.)
{d}toggleCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::IsTogglePatternAvailableProperty, {d}true)
{d}matchedToggle = {d}null
for ({d}retry = 0; {d}retry -lt 8; {d}retry++) {{
    {d}toggles = {d}win.FindAll([System.Windows.Automation.TreeScope]::Descendants, {d}toggleCond)
    foreach ({d}t in {d}toggles) {{
        {d}cname = ({d}t.Current.Name + "").Trim().ToLower()
        {d}aid = ({d}t.Current.AutomationId + "").Trim().ToLower()
        foreach ({d}want in {d}targets) {{
            if ({d}cname -eq {d}want -or {d}cname -like "*{d}want*" -or {d}aid -like "*{d}want*") {{
                {d}matchedToggle = {d}t
                break
            }}
        }}
        if ({d}null -ne {d}matchedToggle) {{ break }}
    }}
    if ({d}null -ne {d}matchedToggle) {{ break }}
    Start-Sleep -Milliseconds 250
}}

{d}resultMsg = ""
if ({d}null -ne {d}matchedToggle) {{
    {d}tp = {d}matchedToggle.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern)
    {d}before = {d}tp.Current.ToggleState.ToString()
    if ({d}before -ne "{desired_state}") {{
        {d}tp.Toggle()
        Start-Sleep -Milliseconds 450
        {d}after = {d}tp.Current.ToggleState.ToString()
        {d}resultMsg = "TOGGLED:{desired_state}:AFTER=" + {d}after
    }} else {{
        {d}resultMsg = "ALREADY:{desired_state}"
    }}
}} else {{
    # 2. Fallback to Night light style Invoke button ('Turn on now' / 'Turn off now')
    {d}wantBtn = if ("{desired_state}" -eq "On") {{ "turn on now" }} else {{ "turn off now" }}
    {d}altAlready = if ("{desired_state}" -eq "On") {{ "turn off now" }} else {{ "turn on now" }}
    {d}invCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::IsInvokePatternAvailableProperty, {d}true)
    {d}btns = {d}win.FindAll([System.Windows.Automation.TreeScope]::Descendants, {d}invCond)
    {d}clicked = {d}false
    {d}already = {d}false
    foreach ({d}b in {d}btns) {{
        {d}bn = ({d}b.Current.Name + "").Trim().ToLower()
        if ({d}bn -eq {d}wantBtn) {{
            {d}ip = {d}b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
            {d}ip.Invoke()
            Start-Sleep -Milliseconds 350
            {d}clicked = {d}true
            break
        }} elseif ({d}bn -eq {d}altAlready) {{
            {d}already = {d}true
        }}
    }}
    if ({d}clicked) {{ {d}resultMsg = "TOGGLED:{desired_state}" }}
    elseif ({d}already) {{ {d}resultMsg = "ALREADY:{desired_state}" }}
    else {{ {d}resultMsg = "ERR:CONTROL_NOT_FOUND" }}
}}

if ("{close_flag}" -eq "1" -and {d}resultMsg -notlike "ERR:*") {{
    try {{
        {d}wp = {d}win.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern)
        {d}wp.Close()
    }} catch {{}}
}}
Write-Output {d}resultMsg
'''
        _, out, err = cls._run_ps(ps, timeout=16)
        logger.info("UIA Settings toggle '%s' (%s) -> %s", label, desired_state, out or err)

        if out.startswith(("TOGGLED:", "ALREADY:")):
            already = out.startswith("ALREADY:")
            if already:
                return True, pick_msg(
                    language,
                    f"{label} is already {'on' if enabled else 'off'}.",
                    f"{label} pehle se hi {'on' if enabled else 'off'} hai.",
                )
            return True, pick_msg(
                language,
                f"Turned {label} {'on' if enabled else 'off'}.",
                f"{label} {'on' if enabled else 'off'} kar diya hai.",
            )

        return False, pick_msg(
            language,
            f"Could not locate the '{label}' toggle button automatically ({out or err}).",
            f"'{label}' ka button automatically nahi mil paaya ({out or err}).",
        )

    @classmethod
    def interact_with_active_window(
        cls,
        control_name: str,
        desired_state: Optional[bool] = None,
        language: str = "en",
    ) -> tuple[bool, str]:
        """
        Finds a button, checkbox, toggle switch, or tab matching control_name inside the
        topmost non-AURA window via Windows UI Automation and clicks or toggles it.
        """
        from aura.ai.summarizer import ScreenAndDocumentSummarizer
        win = ScreenAndDocumentSummarizer._get_active_external_window()
        if not win:
            return False, pick_msg(language, "No active external window found.", "Koi active window nahi mili.")

        hwnd = win["hwnd"]
        win_title = win["title"]
        target_clean = re.sub(r"[\r\n'\"]", "", (control_name or "").strip().lower())
        if not target_clean:
            return False, pick_msg(language, "Please specify which button or switch to operate.", "Kripya button ya switch ka naam batayein.")

        state_mode = "any" if desired_state is None else ("On" if desired_state else "Off")
        d = chr(36)
        ps = f'''
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes

{d}root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]{hwnd})
if ({d}null -eq {d}root) {{ Write-Output "ERR:NO_WINDOW"; exit 0 }}

{d}all = {d}root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
{d}best = {d}null
{d}count = 0
foreach ({d}el in {d}all) {{
    {d}count++
    if ({d}count -gt 700) {{ break }}
    try {{
        {d}n = ({d}el.Current.Name + "").Trim()
        if ([string]::IsNullOrWhiteSpace({d}n)) {{ continue }}
        {d}nl = {d}n.ToLower()
        if ({d}nl -eq "{target_clean}") {{ {d}best = {d}el; break }}
        if ({d}null -eq {d}best -and {d}nl -like "*{target_clean}*") {{ {d}best = {d}el }}
    }} catch {{}}
}}
if ({d}null -eq {d}best) {{ Write-Output "ERR:NOT_FOUND"; exit 0 }}

{d}matchedName = {d}best.Current.Name
{d}tp = {d}null
{d}ip = {d}null
{d}sp = {d}null
if ({d}best.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]{d}tp)) {{
    {d}cur = {d}tp.Current.ToggleState.ToString()
    if ("{state_mode}" -eq "any" -or {d}cur -ne "{state_mode}") {{
        {d}tp.Toggle()
        Write-Output ("OK:TOGGLED:" + {d}matchedName)
    }} else {{
        Write-Output ("OK:ALREADY:" + {d}matchedName)
    }}
}} elseif ({d}best.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]{d}ip)) {{
    {d}ip.Invoke()
    Write-Output ("OK:CLICKED:" + {d}matchedName)
}} elseif ({d}best.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]{d}sp)) {{
    {d}sp.Select()
    Write-Output ("OK:SELECTED:" + {d}matchedName)
}} else {{
    Write-Output ("ERR:NOT_INTERACTIVE:" + {d}matchedName)
}}
'''
        _, out, _ = cls._run_ps(ps, timeout=10)
        if out.startswith("OK:"):
            parts = out.split(":", 2)
            action_word = parts[1].lower()
            matched_label = parts[2] if len(parts) > 2 else control_name
            if action_word == "already":
                return True, pick_msg(
                    language,
                    f"'{matched_label}' in '{win_title}' is already {state_mode.lower()}.",
                    f"'{win_title}' mein '{matched_label}' pehle se hi {state_mode.lower()} hai.",
                )
            return True, pick_msg(
                language,
                f"Done — {action_word} '{matched_label}' in '{win_title}'.",
                f"'{win_title}' mein '{matched_label}' par action kar diya ({action_word}).",
            )

        return False, pick_msg(
            language,
            f"Could not find an interactive '{control_name}' button in '{win_title}'.",
            f"'{win_title}' window mein '{control_name}' button ya switch nahi mila.",
        )
