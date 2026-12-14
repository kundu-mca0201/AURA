"""
WhatsApp Desktop Integration for Project AURA.
Uses official Microsoft Store / Windows UI Automation controls (without unofficial
credential-exposing APIs) to open WhatsApp Desktop, search & open chats, draft/send
messages (after HIGH-risk user confirmation), and start voice/video calls.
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

logger = logging.getLogger("Aura.WhatsApp")

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


class WhatsAppController:
    @staticmethod
    def _run_ps(ps_script: str, timeout: int = 15) -> tuple[int, str, str]:
        import tempfile
        from pathlib import Path
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".ps1", encoding="utf-8-sig", delete=False) as tf:
                tf.write(ps_script)
                tmp_path = Path(tf.name)
            res = subprocess.run(
                ["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", str(tmp_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=_NO_WINDOW,
                timeout=timeout,
            )
            return res.returncode, (res.stdout or "").strip(), (res.stderr or "").strip()
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except Exception:
                    pass

    @classmethod
    def ensure_whatsapp_open(cls) -> bool:
        """
        Ensures WhatsApp Desktop is running and brought to foreground via dynamic
        AppUserModelID lookup (shell:AppsFolder) or 'whatsapp:' protocol fallback.
        """
        d = chr(36)
        # 1. If WebView2 WhatsApp window already exists, restore & focus it
        ps_check = f'''
Add-Type -AssemblyName UIAutomationClient
{d}root = [System.Windows.Automation.AutomationElement]::RootElement
{d}wins = {d}root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
foreach ({d}w in {d}wins) {{
    {d}nm = ({d}w.Current.Name + "").Trim()
    {d}cls = {d}w.Current.ClassName + ""
    if (({d}nm -eq "WhatsApp" -or {d}nm -match "^\\(\\d+\\)\\s*WhatsApp$") -and ({d}cls -eq "Chrome_WidgetWin_1" -or {d}cls -eq "WinUIDesktopWin32WindowClass")) {{
        Write-Output "FOUND"
        exit 0
    }}
}}
'''
        _, out, _ = cls._run_ps(ps_check, timeout=6)
        if "FOUND" not in out:
            # Resolve installed Store AppID dynamically so this works on ANY Windows laptop
            ps_app = f'''
{d}app = Get-StartApps "*WhatsApp*" | Select-Object -First 1
if ({d}null -ne {d}app -and {d}app.AppID) {{
    Start-Process "explorer.exe" ("shell:AppsFolder\\" + {d}app.AppID)
    Write-Output "LAUNCHED_APPID"
}} else {{
    Write-Output "NO_APPID"
}}
'''
            _, out2, _ = cls._run_ps(ps_app, timeout=8)
            if "LAUNCHED_APPID" not in out2:
                try:
                    os.startfile("whatsapp:")
                except Exception as e:
                    logger.warning("Failed to launch WhatsApp protocol: %s", e)
                    return False

        # Activate & bring WhatsApp to foreground reliably across Windows focus locks
        ps_focus = f'''
Add-Type -AssemblyName UIAutomationClient
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class WaWin32 {{
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
    [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);
    [DllImport("user32.dll")] public static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);
    public static void ForceForeground(IntPtr h) {{
        IntPtr fg = GetForegroundWindow();
        if (fg == h) return;
        uint dummy;
        uint fgThread = GetWindowThreadProcessId(fg, out dummy);
        uint curThread = GetCurrentThreadId();
        keybd_event(0x12, 0, 0, UIntPtr.Zero);
        keybd_event(0x12, 0, 2, UIntPtr.Zero);
        if (fgThread != curThread) AttachThreadInput(curThread, fgThread, true);
        ShowWindow(h, 9);
        SetForegroundWindow(h);
        if (fgThread != curThread) AttachThreadInput(curThread, fgThread, false);
    }}
}}
"@
{d}root = [System.Windows.Automation.AutomationElement]::RootElement
for ({d}i = 0; {d}i -lt 14; {d}i++) {{
    {d}wins = {d}root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
    foreach ({d}w in {d}wins) {{
        {d}nm = ({d}w.Current.Name + "").Trim()
        {d}cls = {d}w.Current.ClassName + ""
        if (({d}nm -eq "WhatsApp" -or {d}nm -match "^\\(\\d+\\)\\s*WhatsApp$") -and ({d}cls -eq "Chrome_WidgetWin_1" -or {d}cls -eq "WinUIDesktopWin32WindowClass")) {{
            {d}hwnd = [IntPtr]{d}w.Current.NativeWindowHandle
            if ({d}hwnd -ne [IntPtr]::Zero) {{
                [WaWin32]::ForceForeground({d}hwnd)
            }}
            if ({d}cls -eq "Chrome_WidgetWin_1") {{
                Write-Output "READY"
                exit 0
            }}
        }}
    }}
    Start-Sleep -Milliseconds 350
}}
'''
        _, focus_out, _ = cls._run_ps(ps_focus, timeout=10)
        return "READY" in focus_out

    @classmethod
    def _automate_chat_action(
        cls,
        recipient: str = "",
        message: str = "",
        call_mode: str = "",  # "", "voice", "video"
    ) -> tuple[bool, str, str]:
        """
        Runs semantic Windows UI Automation against the open WhatsApp Desktop window:
        1. Opens matching chat for `recipient` (trying full name, then primary name fallback).
        2. Optionally sends `message` or starts `voice`/`video` call.
        Returns (success, matched_contact_or_detail, error_code).
        """
        if not cls.ensure_whatsapp_open():
            return False, "", "WHATSAPP_NOT_AVAILABLE"

        clean_rec = re.sub(r"[\r\n'\"]", "", (recipient or "").strip())
        rec_b64 = base64.b64encode(clean_rec.encode("utf-8")).decode("ascii")
        msg_b64 = base64.b64encode((message or "").encode("utf-8")).decode("ascii")
        d = chr(36)

        ps = f'''
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Windows.Forms
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class WaMouse {{
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
    [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);
    [DllImport("user32.dll")] public static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int X, int Y);
    [DllImport("user32.dll")] public static extern void mouse_event(uint dwFlags, uint dx, uint dy, uint cButtons, UIntPtr dwExtraInfo);
    public static void ForceForeground(IntPtr h) {{
        if (h == IntPtr.Zero) return;
        IntPtr fg = GetForegroundWindow();
        if (fg == h) return;
        uint dummy;
        uint fgThread = GetWindowThreadProcessId(fg, out dummy);
        uint curThread = GetCurrentThreadId();
        keybd_event(0x12, 0, 0, UIntPtr.Zero);
        keybd_event(0x12, 0, 2, UIntPtr.Zero);
        if (fgThread != curThread) AttachThreadInput(curThread, fgThread, true);
        ShowWindow(h, 9);
        SetForegroundWindow(h);
        if (fgThread != curThread) AttachThreadInput(curThread, fgThread, false);
    }}
    public static void ClickAt(int x, int y) {{
        SetCursorPos(x, y);
        System.Threading.Thread.Sleep(45);
        mouse_event(0x0002, 0, 0, 0, UIntPtr.Zero);
        mouse_event(0x0004, 0, 0, 0, UIntPtr.Zero);
    }}
    public static void SendCombo(byte modVk, byte keyVk) {{
        keybd_event(modVk, 0, 0, UIntPtr.Zero);
        System.Threading.Thread.Sleep(25);
        keybd_event(keyVk, 0, 0, UIntPtr.Zero);
        System.Threading.Thread.Sleep(25);
        keybd_event(keyVk, 0, 2, UIntPtr.Zero);
        System.Threading.Thread.Sleep(25);
        keybd_event(modVk, 0, 2, UIntPtr.Zero);
    }}
    public static void PressKey(byte vk) {{
        keybd_event(vk, 0, 0, UIntPtr.Zero);
        System.Threading.Thread.Sleep(25);
        keybd_event(vk, 0, 2, UIntPtr.Zero);
    }}
}}
"@

{d}recipient = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String("{rec_b64}"))
{d}message = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String("{msg_b64}"))
{d}callMode = "{call_mode}"

{d}root = [System.Windows.Automation.AutomationElement]::RootElement
{d}wa = {d}null
{d}wins = {d}root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
foreach ({d}w in {d}wins) {{
    {d}wn = ({d}w.Current.Name + "").Trim()
    if (({d}wn -eq "WhatsApp" -or {d}wn -match "^\\(\\d+\\)\\s*WhatsApp$") -and {d}w.Current.ClassName -eq "Chrome_WidgetWin_1") {{
        {d}wa = {d}w
        break
    }}
}}
if ({d}null -eq {d}wa) {{ Write-Output "ERR:NO_WHATSAPP_WEBVIEW"; exit 0 }}
[WaMouse]::SetProcessDPIAware() | Out-Null
{d}waHwnd = [IntPtr]{d}wa.Current.NativeWindowHandle
[WaMouse]::ForceForeground({d}waHwnd)
Start-Sleep -Milliseconds 180

{d}matchedContact = ""

function Open-RecipientChat({d}query) {{
    if ([string]::IsNullOrWhiteSpace({d}query)) {{ return "CURRENT" }}
    [WaMouse]::ForceForeground({d}waHwnd)
    Start-Sleep -Milliseconds 100
    # Ensure Chats pane is active if Chats button is available
    {d}btnCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
    foreach ({d}b in {d}wa.FindAll([System.Windows.Automation.TreeScope]::Descendants, {d}btnCond)) {{
        if ((({d}b.Current.Name + "").Trim().ToLower()) -eq "chats") {{
            {d}ipC = {d}null
            if ({d}b.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]{d}ipC)) {{
                try {{ {d}ipC.Invoke() }} catch {{}}
                Start-Sleep -Milliseconds 180
            }}
            break
        }}
    }}

    # Find Search box by name OR top-left sidebar Edit position (when label changes during search)
    {d}editCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)
    {d}edits = {d}wa.FindAll([System.Windows.Automation.TreeScope]::Descendants, {d}editCond)
    {d}searchBox = {d}null
    foreach ({d}ed in {d}edits) {{
        {d}en = ({d}ed.Current.Name + "").ToLower()
        if ({d}en -like "*search*" -or {d}en -like "*new chat*") {{
            {d}searchBox = {d}ed
            break
        }}
    }}
    if ({d}null -eq {d}searchBox) {{
        foreach ({d}ed in {d}edits) {{
            {d}er = {d}ed.Current.BoundingRectangle
            if ({d}er.Width -gt 40 -and {d}er.Top -lt 280 -and {d}er.Left -lt 480) {{
                {d}searchBox = {d}ed
                break
            }}
        }}
    }}
    if ({d}null -eq {d}searchBox) {{ return "ERR:NO_SEARCH_BOX" }}

    {d}sr = {d}searchBox.Current.BoundingRectangle
    [WaMouse]::ForceForeground({d}waHwnd)
    if ({d}sr.Width -gt 10 -and {d}sr.Height -gt 5) {{
        [WaMouse]::ClickAt([int]({d}sr.Left + ({d}sr.Width / 2)), [int]({d}sr.Top + ({d}sr.Height / 2)))
        Start-Sleep -Milliseconds 100
    }}
    try {{ {d}searchBox.SetFocus() }} catch {{}}
    Start-Sleep -Milliseconds 120
    [System.Windows.Forms.Clipboard]::SetText({d}query)
    [WaMouse]::SendCombo(0x11, 0x41) # Ctrl+A
    Start-Sleep -Milliseconds 40
    [WaMouse]::PressKey(0x08) # Backspace
    Start-Sleep -Milliseconds 60
    [WaMouse]::SendCombo(0x11, 0x56) # Ctrl+V
    Start-Sleep -Milliseconds 250

    # Verify search text entered; retry with Ctrl+F + Paste if focus slipped
    {d}vpS = {d}null
    {d}entered = ""
    if ({d}searchBox.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]{d}vpS)) {{
        {d}entered = ({d}vpS.Current.Value + "").Trim()
    }}
    if ([string]::IsNullOrWhiteSpace({d}entered)) {{
        [WaMouse]::ForceForeground({d}waHwnd)
        Start-Sleep -Milliseconds 80
        [WaMouse]::SendCombo(0x11, 0x46) # Ctrl+F
        Start-Sleep -Milliseconds 140
        [System.Windows.Forms.Clipboard]::SetText({d}query)
        [WaMouse]::SendCombo(0x11, 0x41)
        Start-Sleep -Milliseconds 40
        [WaMouse]::PressKey(0x08)
        Start-Sleep -Milliseconds 60
        [WaMouse]::SendCombo(0x11, 0x56)
    }}
    Start-Sleep -Milliseconds 850

    {d}waRect = {d}wa.Current.BoundingRectangle
    # Find first full-row DataItem matching query words in search results / Chat list
    {d}itemCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::DataItem)
    {d}items = {d}wa.FindAll([System.Windows.Automation.TreeScope]::Descendants, {d}itemCond)
    {d}qTokens = ({d}query.ToLower().Split(" ", [System.StringSplitOptions]::RemoveEmptyEntries))
    {d}picked = {d}null
    {d}seenTops = New-Object System.Collections.Generic.List[int]
    {d}pickedRowIdx = 0
    foreach ({d}it in {d}items) {{
        {d}nm = ({d}it.Current.Name + "").Trim()
        if ([string]::IsNullOrWhiteSpace({d}nm)) {{ continue }}
        {d}nl = {d}nm.ToLower()
        if ({d}nl -in @("chats", "contacts", "messages", "pinned chat", "muted chat", "all", "unread", "favourites")) {{ continue }}
        {d}ir = {d}it.Current.BoundingRectangle
        if ({d}ir.Width -lt 120 -or {d}ir.Height -lt 55) {{ continue }}
        {d}topInt = [int]{d}ir.Top
        if (-not {d}seenTops.Contains({d}topInt)) {{ {d}seenTops.Add({d}topInt) }}
        {d}allHit = {d}true
        foreach ({d}tk in {d}qTokens) {{
            if ({d}nl -notlike "*{d}tk*") {{ {d}allHit = {d}false; break }}
        }}
        if ({d}allHit) {{
            {d}picked = {d}it
            {d}pickedRowIdx = [Math]::Max(0, {d}seenTops.Count - 1)
            break
        }}
    }}
    if ({d}null -eq {d}picked) {{
        # Fallback: check Recent/Contacts shortcut buttons if present
        foreach ({d}b in {d}wa.FindAll([System.Windows.Automation.TreeScope]::Descendants, {d}btnCond)) {{
            {d}nm = ({d}b.Current.Name + "").Trim()
            if ([string]::IsNullOrWhiteSpace({d}nm)) {{ continue }}
            {d}br = {d}b.Current.BoundingRectangle
            if ({d}br.Width -lt 45 -or {d}br.Height -lt 45) {{ continue }}
            {d}nl = {d}nm.ToLower()
            {d}allHit = {d}true
            foreach ({d}tk in {d}qTokens) {{
                if ({d}nl -notlike "*{d}tk*") {{ {d}allHit = {d}false; break }}
            }}
            if ({d}allHit) {{ {d}picked = {d}b; break }}
        }}
    }}
    if ({d}null -eq {d}picked) {{ return "" }}

    # Strategy 1 (most reliable in WhatsApp WebView2): keyboard DOWN*(row+1) + ENTER from Search box
    [WaMouse]::ForceForeground({d}waHwnd)
    try {{ {d}searchBox.SetFocus() }} catch {{}}
    Start-Sleep -Milliseconds 100
    {d}downs = "{{DOWN}}" * ([Math]::Min(6, {d}pickedRowIdx) + 1)
    [System.Windows.Forms.SendKeys]::SendWait({d}downs + "{{ENTER}}")
    Start-Sleep -Milliseconds 600

    # Strategy 2 fallback: if composer Edit didn't appear/focus, also select & click the matched row
    {d}postEdits = {d}wa.FindAll([System.Windows.Automation.TreeScope]::Descendants, {d}editCond)
    if ({d}postEdits.Count -lt 2) {{
        {d}sip = {d}null
        if ({d}picked.TryGetCurrentPattern([System.Windows.Automation.ScrollItemPattern]::Pattern, [ref]{d}sip)) {{
            try {{ {d}sip.ScrollIntoView(); Start-Sleep -Milliseconds 150 }} catch {{}}
        }}
        {d}rect = {d}picked.Current.BoundingRectangle
        if ({d}rect.Width -gt 10 -and {d}rect.Height -gt 10 -and {d}rect.Top -ge {d}waRect.Top -and {d}rect.Bottom -le ({d}waRect.Bottom + 4)) {{
            {d}cx = [int]({d}rect.Left + ({d}rect.Width / 2))
            {d}cy = [int]({d}rect.Top + ({d}rect.Height / 2))
            [WaMouse]::ForceForeground({d}waHwnd)
            [WaMouse]::ClickAt({d}cx, {d}cy)
        }} else {{
            {d}ip = {d}null
            if ({d}picked.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]{d}ip)) {{
                {d}ip.Invoke()
            }}
        }}
        Start-Sleep -Milliseconds 500
    }}
    return {d}picked.Current.Name.Split("`n")[0]
}}

if (-not [string]::IsNullOrWhiteSpace({d}recipient)) {{
    {d}matchedContact = Open-RecipientChat {d}recipient
    if ([string]::IsNullOrWhiteSpace({d}matchedContact)) {{
        # Fallback: try primary first word (e.g. "Mangal Singh" -> matches "Mangal Bhai")
        {d}firstWord = ({d}recipient.Split(" ", [System.StringSplitOptions]::RemoveEmptyEntries))[0]
        if ({d}firstWord -and {d}firstWord -ne {d}recipient) {{
            {d}matchedContact = Open-RecipientChat {d}firstWord
        }}
    }}
    if ([string]::IsNullOrWhiteSpace({d}matchedContact)) {{
        Write-Output "ERR:CONTACT_NOT_FOUND"
        exit 0
    }}
    if ({d}matchedContact -like "ERR:*") {{
        Write-Output {d}matchedContact
        exit 0
    }}
}}

if (-not [string]::IsNullOrWhiteSpace({d}message)) {{
    [WaMouse]::ForceForeground({d}waHwnd)
    {d}editCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)
    {d}edits = {d}null
    {d}msgBox = {d}null
    for ({d}mTry = 0; {d}mTry -lt 8; {d}mTry++) {{
        {d}edits = {d}wa.FindAll([System.Windows.Automation.TreeScope]::Descendants, {d}editCond)
        foreach ({d}ed in {d}edits) {{
            {d}en = ({d}ed.Current.Name + "").ToLower()
            if ({d}en -like "*type a message*" -or {d}en -like "*message*") {{
                {d}msgBox = {d}ed
                break
            }}
        }}
        if ({d}null -eq {d}msgBox -and {d}edits.Count -ge 2) {{
            # Fallback to bottom/right composer Edit control
            foreach ({d}ed in {d}edits) {{
                {d}er = {d}ed.Current.BoundingRectangle
                if ({d}er.Width -gt 80 -and ({d}er.Left -gt 350 -or {d}er.Top -gt 400)) {{
                    {d}msgBox = {d}ed
                }}
            }}
        }}
        if ({d}null -ne {d}msgBox) {{ break }}
        Start-Sleep -Milliseconds 250
    }}
    if ({d}null -eq {d}msgBox) {{ Write-Output "ERR:NO_MESSAGE_BOX"; exit 0 }}

    if (-not {d}msgBox.Current.HasKeyboardFocus) {{
        [WaMouse]::ForceForeground({d}waHwnd)
        {d}mr = {d}msgBox.Current.BoundingRectangle
        if ({d}mr.Width -gt 10 -and {d}mr.Height -gt 5) {{
            [WaMouse]::ClickAt([int]({d}mr.Left + ({d}mr.Width / 2)), [int]({d}mr.Top + ({d}mr.Height / 2)))
            Start-Sleep -Milliseconds 120
        }}
        try {{ {d}msgBox.SetFocus() }} catch {{}}
        Start-Sleep -Milliseconds 100
    }}
    [System.Windows.Forms.Clipboard]::SetText({d}message)
    [WaMouse]::SendCombo(0x11, 0x56) # Hardware Ctrl+V paste
    Start-Sleep -Milliseconds 300

    # Verify message text actually entered composer before pressing Send
    {d}vpM = {d}null
    {d}draftVal = ""
    if ({d}msgBox.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]{d}vpM)) {{
        {d}draftVal = ({d}vpM.Current.Value + "").Trim()
    }}
    if ([string]::IsNullOrWhiteSpace({d}draftVal)) {{
        # Fallback: direct SendKeys escaping special chars
        {d}escaped = [Regex]::Replace({d}message, "([+^%~(){{}}\\[\\]])", "{{`$1}}")
        [System.Windows.Forms.SendKeys]::SendWait({d}escaped)
        Start-Sleep -Milliseconds 250
        if ({d}msgBox.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]{d}vpM)) {{
            {d}draftVal = ({d}vpM.Current.Value + "").Trim()
        }}
    }}

    # Click explicit 'Send' button if rendered by WebView2, else press hardware ENTER
    {d}btnCondS = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
    {d}sentViaBtn = {d}false
    foreach ({d}b in {d}wa.FindAll([System.Windows.Automation.TreeScope]::Descendants, {d}btnCondS)) {{
        if ((({d}b.Current.Name + "").Trim().ToLower()) -eq "send") {{
            {d}ipS = {d}null
            if ({d}b.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]{d}ipS)) {{
                {d}ipS.Invoke()
                {d}sentViaBtn = {d}true
            }} else {{
                {d}srB = {d}b.Current.BoundingRectangle
                [WaMouse]::ClickAt([int]({d}srB.Left + {d}srB.Width/2), [int]({d}srB.Top + {d}srB.Height/2))
                {d}sentViaBtn = {d}true
            }}
            break
        }}
    }}
    if (-not {d}sentViaBtn) {{
        if ([string]::IsNullOrWhiteSpace({d}draftVal)) {{ Write-Output "ERR:MESSAGE_NOT_TYPED"; exit 0 }}
        [WaMouse]::PressKey(0x0D) # Enter
    }}
    Write-Output ("OK:SENT:" + {d}matchedContact)
    exit 0
}}

if (-not [string]::IsNullOrWhiteSpace({d}callMode)) {{
    {d}want = if ({d}callMode -eq "video") {{ "video call" }} else {{ "voice call" }}
    {d}btnCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
    {d}btns = {d}wa.FindAll([System.Windows.Automation.TreeScope]::Descendants, {d}btnCond)
    {d}callBtn = {d}null
    foreach ({d}b in {d}btns) {{
        {d}bn = ({d}b.Current.Name + "").Trim().ToLower()
        if ({d}bn -eq "{d}want") {{
            {d}callBtn = {d}b
            break
        }}
        if ({d}null -eq {d}callBtn -and {d}bn -like "*{d}want*") {{
            {d}callBtn = {d}b
        }}
    }}
    if ({d}null -eq {d}callBtn) {{ Write-Output "ERR:NO_CALL_BUTTON"; exit 0 }}
    {d}ip = {d}null
    if ({d}callBtn.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]{d}ip)) {{
        {d}ip.Invoke()
    }} else {{
        {d}rect = {d}callBtn.Current.BoundingRectangle
        [WaMouse]::ClickAt([int]({d}rect.Left + {d}rect.Width/2), [int]({d}rect.Top + {d}rect.Height/2))
    }}
    Write-Output ("OK:CALLED:" + {d}matchedContact)
    exit 0
}}

Write-Output ("OK:OPENED:" + {d}matchedContact)
'''
        _, out, err = cls._run_ps(ps, timeout=20)
        logger.info("WhatsApp UIA result (recipient='%s', call='%s'): %s", recipient, call_mode, out or err)
        if out.startswith("OK:"):
            parts = out.split(":", 2)
            return True, (parts[2] if len(parts) > 2 else recipient), ""
        return False, "", (out or err or "WHATSAPP_ACTION_FAILED")

    @classmethod
    def open_chat(cls, recipient: str, language: str = "en") -> tuple[bool, str]:
        """Opens WhatsApp Desktop and navigates to a matching contact chat."""
        ok, matched, err = cls._automate_chat_action(recipient=recipient)
        if ok:
            label = matched or recipient
            return True, pick_msg(
                language,
                f"Opened WhatsApp chat with '{label}'.",
                f"WhatsApp par '{label}' ki chat open kar di hai.",
            )
        if err == "ERR:CONTACT_NOT_FOUND":
            return False, pick_msg(
                language,
                f"Could not find a WhatsApp contact matching '{recipient}'.",
                f"WhatsApp mein '{recipient}' naam ka contact nahi mila.",
            )
        return False, pick_msg(
            language,
            f"Could not open WhatsApp chat ({err}). Make sure WhatsApp Desktop is signed in.",
            f"WhatsApp chat open nahi ho paayi ({err}). Check karein ki WhatsApp Desktop login hai.",
        )

    @classmethod
    def send_message(cls, recipient: str = "", message: str = "", language: str = "en") -> tuple[bool, str]:
        """Opens target chat (if specified) and sends the message via WhatsApp Desktop UIA."""
        if not (message or "").strip():
            return False, pick_msg(language, "No message text was provided.", "Bhejne ke liye message text khaali hai.")
        ok, matched, err = cls._automate_chat_action(recipient=recipient, message=message)
        if ok:
            who = matched or recipient or "current chat"
            return True, pick_msg(
                language,
                f"Sent WhatsApp message to '{who}'.",
                f"WhatsApp par '{who}' ko message bhej diya hai.",
            )
        return False, pick_msg(
            language,
            f"Could not send WhatsApp message ({err}).",
            f"WhatsApp message nahi bhej paaya ({err}).",
        )

    @classmethod
    def call_contact(cls, recipient: str = "", video: bool = False, language: str = "en") -> tuple[bool, str]:
        """Starts a WhatsApp voice or video call with the matching contact."""
        mode = "video" if video else "voice"
        ok, matched, err = cls._automate_chat_action(recipient=recipient, call_mode=mode)
        if ok:
            who = matched or recipient or "current contact"
            return True, pick_msg(
                language,
                f"Starting WhatsApp {mode} call with '{who}'.",
                f"WhatsApp par '{who}' ko {mode} call laga raha hoon.",
            )
        return False, pick_msg(
            language,
            f"Could not start WhatsApp {mode} call ({err}).",
            f"WhatsApp {mode} call nahi lag paayi ({err}).",
        )
