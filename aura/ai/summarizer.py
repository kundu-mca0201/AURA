"""
Screen, Chrome Tab, and PDF Summarizer for Project AURA.
Extracts full text from multi-page PDFs (via QtPdf), active Chrome/desktop windows
(via Windows UI Automation + native WinRT OCR / optional Vision LLM), and produces
concise spoken and readable summaries without saving screenshots permanently.
"""

from __future__ import annotations
import os
import re
import time
import base64
import logging
import tempfile
import subprocess
import ctypes
import ctypes.wintypes
from collections import Counter
from pathlib import Path
from typing import Any, Optional

import psutil
import requests

from aura.app.app_config import get_config, CACHE_DIR
from aura.ai.language import pick_msg
from aura.core.cancellation import is_cancelled
from aura.core.event_bus import get_event_bus, AuraEvent

logger = logging.getLogger("Aura.Summarizer")

STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being", "have", "has", "had",
    "do", "does", "did", "will", "would", "could", "should", "may", "might", "must", "can",
    "and", "or", "but", "if", "then", "else", "when", "where", "which", "who", "what", "why",
    "how", "this", "that", "these", "those", "in", "on", "at", "to", "for", "of", "with", "by",
    "from", "as", "into", "about", "like", "through", "after", "over", "between", "out", "against",
    "during", "without", "before", "under", "around", "among", "it", "its", "they", "them", "their",
    "you", "your", "we", "our", "he", "she", "his", "her", "not", "no", "so", "too", "very",
    "hai", "hain", "tha", "the", "thi", "ka", "ki", "ke", "ko", "mein", "me", "par", "se", "aur",
    "ya", "bhi", "kar", "kiya", "karna", "ho", "hota", "hoti", "ek", "ye", "wo", "jo", "to",
}


class ScreenAndDocumentSummarizer:
    @staticmethod
    def _get_active_external_window() -> Optional[dict[str, Any]]:
        """Finds the active or topmost visible, uncloaked non-AURA desktop window."""
        if os.name != "nt":
            return None

        user32 = ctypes.windll.user32
        dwmapi = getattr(ctypes.windll, "dwmapi", None)
        own_pid = os.getpid()
        skip_titles = {
            "", "Program Manager", "Windows Input Experience",
            "Default IME", "MSCTFIME UI", "Microsoft Text Input Application",
        }
        skip_processes = {"searchhost.exe", "shellexperiencehost.exe", "startmenuexperiencehost.exe", "textinputhost.exe"}

        def _is_cloaked(hwnd: int) -> bool:
            if dwmapi is None:
                return False
            try:
                cloaked = ctypes.c_int(0)
                DWMWA_CLOAKED = 14
                res = dwmapi.DwmGetWindowAttribute(
                    ctypes.wintypes.HWND(hwnd),
                    DWMWA_CLOAKED,
                    ctypes.byref(cloaked),
                    ctypes.sizeof(cloaked),
                )
                return res == 0 and cloaked.value != 0
            except Exception:
                return False

        def _inspect_hwnd(hwnd: int) -> Optional[dict[str, Any]]:
            if not hwnd or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return None
            if _is_cloaked(hwnd):
                return None
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return None
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if title in skip_titles:
                return None

            pid = ctypes.wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == own_pid:
                return None

            rect = ctypes.wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            width = rect.right - rect.left
            height = rect.bottom - rect.top
            if width < 160 or height < 100:
                return None

            proc_name = ""
            try:
                proc_name = psutil.Process(pid.value).name()
            except Exception:
                pass
            if proc_name.lower() in skip_processes:
                return None

            return {
                "hwnd": int(hwnd),
                "title": title,
                "pid": int(pid.value),
                "process": proc_name,
                "rect": (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)),
            }

        # Prefer actual foreground window if it is not AURA itself
        fg = _inspect_hwnd(user32.GetForegroundWindow())
        if fg is not None:
            return fg

        found: list[dict[str, Any]] = []
        EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

        def _callback(hwnd, _lparam):
            info = _inspect_hwnd(hwnd)
            if info is not None:
                found.append(info)
                return False
            return True

        user32.EnumWindows(EnumWindowsProc(_callback), 0)
        return found[0] if found else None

    @staticmethod
    def _find_pdf_file(
        keyword: str = "",
        window_title: str = "",
        allow_latest_fallback: bool = True,
    ) -> Optional[Path]:
        """Locates a matching PDF on disk without wrongly falling back during active-screen analysis."""
        search_dirs = [
            Path.home() / "Downloads",
            Path.home() / "Documents",
            Path.home() / "Desktop",
        ]

        pdf_in_title = ""
        if window_title:
            m = re.search(r"([^\s\\/:*?\"<>|]+\.pdf)", window_title, re.IGNORECASE)
            if m:
                pdf_in_title = m.group(1).lower()

        candidates: list[Path] = []
        for sdir in search_dirs:
            if not sdir.exists():
                continue
            try:
                for p in sdir.iterdir():
                    if p.is_file() and p.suffix.lower() == ".pdf" and not p.name.startswith((".", "~$")):
                        candidates.append(p)
                    elif p.is_dir() and not p.name.startswith("."):
                        try:
                            for sub in p.iterdir():
                                if sub.is_file() and sub.suffix.lower() == ".pdf" and not sub.name.startswith((".", "~$")):
                                    candidates.append(sub)
                        except Exception:
                            pass
            except Exception:
                continue

        if not candidates:
            return None

        if pdf_in_title:
            exact = [p for p in candidates if p.name.lower() == pdf_in_title]
            if exact:
                return max(exact, key=lambda p: p.stat().st_mtime)
            # If window title clearly named a specific .pdf that isn't in user folders, do not pick a different PDF!
            if not allow_latest_fallback:
                return None

        clean_kw = keyword.strip().lower()
        if clean_kw and clean_kw not in ("this", "current", "latest", "recent", "pdf", "document"):
            matched = [p for p in candidates if clean_kw in p.name.lower()]
            if matched:
                return max(matched, key=lambda p: p.stat().st_mtime)
            if not allow_latest_fallback:
                return None

        if not allow_latest_fallback:
            return None

        return max(candidates, key=lambda p: p.stat().st_mtime)

    @staticmethod
    def extract_pdf_text(pdf_path: Path, max_pages: int = 80) -> tuple[int, str]:
        """Extracts text across all pages of a PDF using PySide6 QtPdf QPdfDocument."""
        from PySide6.QtPdf import QPdfDocument

        doc = QPdfDocument()
        try:
            err = doc.load(str(pdf_path))
            if err != QPdfDocument.Error.None_:
                raise RuntimeError(f"Could not open PDF ({err}).")
            total_pages = doc.pageCount()
            pages_to_read = min(total_pages, max_pages)
            chunks: list[str] = []
            for idx in range(pages_to_read):
                if is_cancelled():
                    return idx, "\n\n".join(chunks)
                page_txt = doc.getAllText(idx).text().strip()
                if page_txt:
                    chunks.append(page_txt)
            return total_pages, "\n\n".join(chunks)
        finally:
            doc.close()

    @staticmethod
    def _extract_uia_text(hwnd: int) -> str:
        """Extracts visible text controls from a window using Windows UIAutomationClient."""
        d = chr(36)
        ps = f'''
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
{d}root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]{hwnd})
if ({d}null -eq {d}root) {{ exit 0 }}
{d}walker = [System.Windows.Automation.TreeWalker]::ContentViewWalker
{d}queue = New-Object System.Collections.Queue
{d}queue.Enqueue({d}root)
{d}results = New-Object System.Collections.Generic.List[string]
{d}seen = New-Object System.Collections.Generic.HashSet[string]
{d}count = 0
while ({d}queue.Count -gt 0 -and {d}count -lt 450) {{
    {d}el = {d}queue.Dequeue()
    {d}count++
    try {{
        {d}name = {d}el.Current.Name
        if (-not [string]::IsNullOrWhiteSpace({d}name) -and {d}name.Length -gt 2) {{
            if ({d}seen.Add({d}name.Trim())) {{ {d}results.Add({d}name.Trim()) }}
        }}
        {d}valPat = {d}null
        if ({d}el.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]{d}valPat)) {{
            {d}v = {d}valPat.Current.Value
            if (-not [string]::IsNullOrWhiteSpace({d}v) -and {d}v.Length -gt 8 -and -not {d}v.StartsWith("http")) {{
                if ({d}seen.Add({d}v.Trim())) {{ {d}results.Add({d}v.Trim()) }}
            }}
        }}
        {d}child = {d}walker.GetFirstChild({d}el)
        while ({d}null -ne {d}child -and {d}queue.Count -lt 600) {{
            {d}queue.Enqueue({d}child)
            {d}child = {d}walker.GetNextSibling({d}child)
        }}
    }} catch {{}}
}}
Write-Output ({d}results -join "`n")
'''
        try:
            enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
            res = subprocess.run(
                ["powershell", "-NoProfile", "-EncodedCommand", enc],
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=8,
            )
            return (res.stdout or "").strip()
        except Exception as e:
            logger.debug("UIA text extraction failed: %s", e)
            return ""

    @staticmethod
    def _ocr_image_winrt(image_path: Path) -> str:
        """Runs local Windows 10/11 WinRT OCR on a temporary screen capture."""
        s = chr(36)
        ps = f'''
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrResult, Windows.Media.Ocr, ContentType=WindowsRuntime] | Out-Null

{s}methods = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ {s}_.Name -eq 'AsTask' -and {s}_.IsGenericMethod -and {s}_.GetParameters().Count -eq 1 }}
{s}asTaskOp = ({s}methods | Where-Object {{ {s}_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation*' }})[0]
function Await-WinRT({s}op, {s}type) {{
    {s}task = {s}asTaskOp.MakeGenericMethod({s}type).Invoke({s}null, @({s}op))
    {s}task.Wait() | Out-Null
    return {s}task.Result
}}

{s}file = Await-WinRT ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{image_path}')) ([Windows.Storage.StorageFile])
{s}stream = Await-WinRT ({s}file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
{s}decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync({s}stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
{s}bmp = Await-WinRT ({s}decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
{s}ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
{s}res = Await-WinRT ({s}ocr.RecognizeAsync({s}bmp)) ([Windows.Media.Ocr.OcrResult])
Write-Output {s}res.Text
{s}stream.Dispose()
'''
        try:
            enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
            res = subprocess.run(
                ["powershell", "-NoProfile", "-EncodedCommand", enc],
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
            return (res.stdout or "").strip()
        except Exception as e:
            logger.debug("WinRT OCR failed: %s", e)
            return ""

    @staticmethod
    def _capture_temp_screen(rect: Optional[tuple[int, int, int, int]] = None) -> Optional[Path]:
        """Captures active window or screen to a short-lived temp PNG (deleted immediately after analysis)."""
        try:
            from PIL import ImageGrab
            img = ImageGrab.grab(bbox=rect, all_screens=True) if rect else ImageGrab.grab(all_screens=True)
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            tmp_path = CACHE_DIR / f"aura_screen_{os.getpid()}_{int(time.time()*1000)}.png"
            img.save(tmp_path, format="PNG")
            return tmp_path
        except Exception as e:
            logger.debug("Screen capture failed: %s", e)
            return None

    @staticmethod
    def _summarize_with_llm(
        title: str,
        source_type: str,
        text: str = "",
        image_path: Optional[Path] = None,
        language: str = "en",
    ) -> Optional[str]:
        """Uses configured Cloud/Ollama LLM (including Vision if image_path is provided) to summarize."""
        cfg = get_config().ai
        provider = (cfg.provider or "").lower()

        lang_rule = (
            "Respond strictly in clear, natural English."
            if language != "hi"
            else "Respond in natural, conversational Hindi or Hinglish."
        )
        prompt = (
            f"Analyze the following {source_type} titled '{title}'.\n"
            f"1. Start with 1-2 natural conversational sentences explaining WHAT this screen/page/document is "
            f"and WHAT its main purpose or work is.\n"
            f"2. Then give 2-4 brief, plain-text key takeaways (no markdown stars or raw file paths).\n"
            f"3. {lang_rule} Do NOT read UI menus, buttons, or raw line numbers verbatim. "
            f"Only state facts directly present in the provided content.\n\nContent:\n{text[:14000]}"
        )

        # Gemini (supports text + optional inline image)
        if provider == "gemini" and cfg.gemini_api_key:
            try:
                model = cfg.model_name or "gemini-2.5-flash"
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={cfg.gemini_api_key}"
                parts: list[dict[str, Any]] = [{"text": prompt}]
                if image_path and image_path.exists():
                    b64_img = base64.b64encode(image_path.read_bytes()).decode("ascii")
                    parts.append({"inline_data": {"mime_type": "image/png", "data": b64_img}})
                resp = requests.post(
                    url,
                    json={"contents": [{"parts": parts}], "generationConfig": {"temperature": 0.2, "maxOutputTokens": 600}},
                    timeout=15,
                )
                if resp.status_code == 200:
                    return resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
            except Exception as e:
                logger.warning("Gemini summarization error: %s", e)

        # OpenAI / Groq (text summarization)
        if provider in ("openai", "groq") and text:
            api_key = cfg.openai_api_key if provider == "openai" else cfg.groq_api_key
            if api_key:
                url = (
                    "https://api.openai.com/v1/chat/completions"
                    if provider == "openai"
                    else "https://api.groq.com/openai/v1/chat/completions"
                )
                model = cfg.model_name or ("gpt-4o-mini" if provider == "openai" else "llama-3.3-70b-versatile")
                try:
                    resp = requests.post(
                        url,
                        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                        json={
                            "model": model,
                            "messages": [{"role": "user", "content": prompt}],
                            "temperature": 0.2,
                            "max_tokens": 600,
                        },
                        timeout=15,
                    )
                    if resp.status_code == 200:
                        return resp.json()["choices"][0]["message"]["content"].strip()
                except Exception as e:
                    logger.warning("%s summarization error: %s", provider, e)

        # Ollama local LLM
        if provider == "ollama" and text:
            try:
                resp = requests.post(
                    f"{cfg.ollama_url.rstrip('/')}/api/chat",
                    json={"model": cfg.model_name or "llama3.2", "messages": [{"role": "user", "content": prompt}], "stream": False},
                    timeout=20,
                )
                if resp.status_code == 200:
                    return resp.json()["message"]["content"].strip()
            except Exception as e:
                logger.debug("Ollama summarization unavailable: %s", e)

        return None

    @staticmethod
    def _filter_noisy_lines(text: str) -> str:
        """Remove IDE line numbers, browser chrome boilerplate, raw paths, and duplicate UI crumbs."""
        ui_chrome_exact = {
            "__pycache__", "__init__.py", "explorer", "outline", "timeline", "search",
            "source control", "extensions", "new tab", "bookmarks", "downloads", "history",
            "reload", "back", "forward", "sign in", "log in", "subscribe", "share",
            "file edit selection view go run terminal help",
            "search google or type a url", "customize and control google chrome",
        }
        seen = set()
        kept: list[str] = []
        for raw_line in text.splitlines():
            line = re.sub(r"\s+", " ", raw_line).strip()
            if len(line) < 8:
                continue
            low = line.lower()
            if low in ui_chrome_exact:
                continue
            if re.fullmatch(r"[\d\s.,:/\\|\-_+*=#@()\[\]{}<>•]+", line):
                continue
            # Drop raw Windows/Unix paths or single filenames without prose
            if re.match(r"^[a-zA-Z]:\\", line) and len(line.split()) <= 4:
                continue
            if re.fullmatch(r"[\w.\-]+\.(?:py|pyc|js|ts|json|md|txt|css|html)", low):
                continue
            alpha_chars = sum(1 for c in line if c.isalpha())
            if alpha_chars < 6:
                continue
            tokens = line.split()
            alpha_tokens = [t for t in tokens if any(ch.isalpha() for ch in t)]
            if len(tokens) >= 4 and len(alpha_tokens) < len(tokens) * 0.45:
                continue
            if low in seen:
                continue
            seen.add(low)
            kept.append(line)
        return "\n".join(kept)

    @staticmethod
    def _clean_window_title(title: str) -> str:
        cleaned = re.sub(
            r"\s*[-–|]\s*(Google Chrome|Microsoft\s*Edge|Brave|Mozilla Firefox|Antigravity IDE|Visual Studio Code|Adobe Acrobat.*)$",
            "",
            title or "",
            flags=re.IGNORECASE,
        ).strip()
        return cleaned or (title or "Active Screen")

    @staticmethod
    def _extract_top_topics(text: str, limit: int = 5) -> list[str]:
        words = re.findall(r"[A-Za-z][A-Za-z0-9_+#-]{2,}", text)
        extra_skip = STOPWORDS | {
            "com", "www", "http", "https", "org", "html", "pdf", "page", "pages",
            "file", "edit", "view", "help", "settings", "chrome", "edge", "window",
            "windows", "aura", "users", "appdata", "desktop", "onedrive", "modified",
            "true", "false", "none", "self", "cls", "def", "class", "import", "return",
            "select", "correct", "following", "option", "options", "question", "answer",
            "actions", "screen", "explorer", "terminal", "antigravity", "ide", "premp",
            "button", "menu", "live", "text", "tab", "open", "close",
            "agar", "kya", "kaise", "kyu", "kyun", "sirf", "baare", "karo", "karna",
            "raha", "rahi", "bol", "bolo", "mein", "nahi", "kuch", "bhi", "use", "main",
        }
        counts: Counter[str] = Counter()
        display_form: dict[str, str] = {}
        for w in words:
            lw = w.lower()
            if lw in extra_skip or lw.isdigit() or len(lw) < 3:
                continue
            counts[lw] += 1
            if lw not in display_form or (w[0].isupper() and display_form[lw].islower()):
                display_form[lw] = w
        return [display_form[k] for k, _ in counts.most_common(limit)]

    @classmethod
    def _build_semantic_summary(
        cls,
        title: str,
        source_type: str,
        text: str,
        proc_name: str = "",
        page_count: int = 0,
        language: str = "en",
    ) -> tuple[str, str]:
        """
        Produces an intelligent natural-language explanation (popup_text, spoken_text)
        matching the user's language ('en' or 'hi').
        """
        filtered = cls._filter_noisy_lines(text)
        clean_title = cls._clean_window_title(title)
        lower_all = f"{title}\n{filtered}".lower()
        proc_low = (proc_name or "").lower()
        topics = cls._extract_top_topics(f"{clean_title}\n{filtered}", limit=5)
        topic_phrase = ", ".join(topics[:4]) if topics else clean_title

        is_browser = any(b in proc_low for b in ("chrome", "msedge", "brave", "firefox", "opera"))
        is_ide = any(i in proc_low for i in ("antigravity", "code", "pycharm", "idea", "windowsterminal", "powershell", "cmd")) or (
            any(k in lower_all for k in (".py", "def ", "class ", "import ")) and not is_browser
        )
        exam_hits = len(re.findall(
            r"\b(?:eligibility test|stet|mcq|question paper|response sheet|answer key|exam|marks|syllabus)\b",
            lower_all,
        ))
        is_exam = (not is_ide) and (
            exam_hits >= 2
            or any(k in lower_all for k in ("eligibility test", "stet", "question paper", "response sheet", "निम्नलिखित", "विकल्प", "प्रश्न"))
        )
        is_resume = (not is_ide) and any(k in lower_all for k in ("curriculum vitae", "resume")) and any(k in lower_all for k in ("skills", "experience", "education", "projects"))
        is_invoice = (not is_ide) and any(k in lower_all for k in ("invoice", "receipt", "bill to", "gst"))
        is_youtube = (not is_ide) and ("youtube" in lower_all or "watch?v=" in lower_all)
        is_github = (not is_ide) and ("github" in lower_all or "pull request" in lower_all)

        if page_count > 0:
            doc_desc = pick_msg(
                language,
                f"This is a {page_count}-page PDF document titled '{clean_title}'.",
                f"Yeh {page_count} page ki '{clean_title}' PDF document hai.",
            )
        elif is_ide:
            doc_desc = pick_msg(
                language,
                f"You are working on '{clean_title}' in your code editor.",
                f"Aap code editor mein '{clean_title}' par kaam kar rahe hain.",
            )
        elif is_youtube:
            doc_desc = pick_msg(
                language,
                f"You are currently watching '{clean_title}' on YouTube.",
                f"Aap abhi YouTube par '{clean_title}' dekh rahe hain.",
            )
        elif is_github:
            doc_desc = pick_msg(
                language,
                f"You are viewing the GitHub page '{clean_title}' in your browser.",
                f"Aap browser mein GitHub par '{clean_title}' page dekh rahe hain.",
            )
        elif is_browser:
            doc_desc = pick_msg(
                language,
                f"You have the '{clean_title}' webpage open in your browser.",
                f"Aap browser mein '{clean_title}' webpage ya tab dekh rahe hain.",
            )
        else:
            doc_desc = pick_msg(
                language,
                f"The active window on your screen is '{clean_title}'.",
                f"Abhi screen par '{clean_title}' khula hua hai.",
            )

        if is_ide:
            purpose = pick_msg(
                language,
                f"It is a software development workspace for editing or testing code and project files"
                + (f" (key components: {topic_phrase})." if topics else "."),
                f"Yeh ek software development workspace hai jisme code aur project files edit ya test ki ja rahi hain"
                + (f" (main components: {topic_phrase})." if topics else "."),
            )
        elif is_exam:
            purpose = pick_msg(
                language,
                f"Its purpose is exam preparation, practice questions, or response review"
                + (f", covering topics such as {topic_phrase}." if topics else "."),
                f"Iska kaam exam preparation / question-answer practice ya response review hai"
                + (f", jisme {topic_phrase} jaise topics ke questions shaamil hain." if topics else "."),
            )
        elif is_resume:
            purpose = pick_msg(
                language,
                f"It is a candidate resume showcasing skills, education, and projects"
                + (f" (key skills/topics: {topic_phrase})." if topics else "."),
                f"Yeh ek candidate profile / resume hai jo skills, education aur projects showcase karne ke liye hai"
                + (f" (mukhya skills/topics: {topic_phrase})." if topics else "."),
            )
        elif is_invoice:
            purpose = pick_msg(
                language,
                f"It is a billing, receipt, or payment record document related to {topic_phrase}.",
                f"Yeh ek billing, receipt ya payment record document hai ({topic_phrase} se juda).",
            )
        elif is_youtube:
            purpose = pick_msg(
                language,
                f"Its purpose is watching video content or learning about '{clean_title}'.",
                f"Iska purpose '{clean_title}' topic par video content ya tutorial dekhna/seekhna hai.",
            )
        elif is_browser:
            purpose = pick_msg(
                language,
                (f"The main subject of this page relates to {topic_phrase}." if topics else "It is an active web page displaying online information or services."),
                (f"Is page ka main vishay {topic_phrase} se juda hua hai." if topics else "Yeh ek active web page hai jisme information ya online service khuli hai."),
            )
        else:
            purpose = pick_msg(
                language,
                (f"Its main topic and focus is {topic_phrase}." if topics else "It contains text and document information."),
                (f"Iska main topic aur focus {topic_phrase} par based hai." if topics else "Isme text aur document information di gayi hai."),
            )

        distilled = cls.extractive_summarize(filtered or text, max_sentences=3)
        clean_distilled = re.sub(r"\s+", " ", distilled).strip()

        popup_lines = [
            f"What this is:\n{doc_desc}",
            f"Purpose / Focus:\n{purpose}",
        ]
        if topics:
            popup_lines.append("Key Topics:\n• " + "\n• ".join(topics))
        if clean_distilled:
            popup_lines.append(f"Highlights from Content:\n{clean_distilled[:900]}")

        popup_summary = "\n\n".join(popup_lines)

        spoken = f"{doc_desc} {purpose}"
        if clean_distilled and not is_ide and not is_exam:
            snippet = clean_distilled[:160].rsplit(" ", 1)[0] if len(clean_distilled) > 160 else clean_distilled
            lead = pick_msg(language, "Key takeaway:", "Mukhya baat:")
            spoken = f"{spoken} {lead} {snippet}."
        if len(spoken) > 340:
            spoken = spoken[:337].rsplit(" ", 1)[0] + "..."
        return popup_summary, spoken

    @classmethod
    def extractive_summarize(cls, text: str, max_sentences: int = 4) -> str:
        """Frequency-weighted extractive summarizer when no Cloud/Ollama LLM is configured."""
        filtered = cls._filter_noisy_lines(text)
        cleaned = re.sub(r"\s+", " ", filtered).strip()
        if not cleaned:
            cleaned = re.sub(r"\s+", " ", text).strip()
        if not cleaned:
            return ""

        sentences = [
            s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", filtered or text)
            if len(s.strip()) >= 25
        ]
        if not sentences:
            lines = [ln.strip() for ln in (filtered or text).splitlines() if len(ln.strip()) >= 12]
            return " ".join(lines[:max_sentences])[:500]

        if len(sentences) <= max_sentences:
            return " ".join(sentences)

        words = re.findall(r"[a-zA-Z0-9\u0900-\u097F]{3,}", cleaned.lower())
        freq = Counter(w for w in words if w not in STOPWORDS)
        if not freq:
            return " ".join(sentences[:max_sentences])

        max_freq = max(freq.values())
        scored: list[tuple[float, int, str]] = []
        for idx, sent in enumerate(sentences[:120]):
            s_words = re.findall(r"[a-zA-Z0-9\u0900-\u097F]{3,}", sent.lower())
            if not s_words:
                continue
            tf_score = sum(freq.get(w, 0) / max_freq for w in s_words) / (len(s_words) ** 0.6)
            pos_bonus = 0.25 if idx < 3 else 0.0
            scored.append((tf_score + pos_bonus, idx, sent))

        top = sorted(scored, key=lambda x: x[0], reverse=True)[:max_sentences]
        top_in_order = [item[2] for item in sorted(top, key=lambda x: x[1])]
        return " ".join(top_in_order)

    @classmethod
    def _emit_summary_ui(cls, title: str, source_type: str, summary_text: str) -> None:
        get_event_bus().publish(AuraEvent.SUMMARY_READY, {
            "title": title,
            "source_type": source_type,
            "summary": summary_text,
        })

    @staticmethod
    def _clean_for_speech(text: str, max_len: int = 340) -> str:
        clean = re.sub(r"[*`#_]+", "", text or "")
        clean = re.sub(r"\s+", " ", clean).strip()
        if len(clean) > max_len:
            clean = clean[: max_len - 3].rsplit(" ", 1)[0] + "..."
        return clean

    @classmethod
    def summarize_pdf(cls, keyword: str = "", filepath: str = "", language: str = "en") -> tuple[bool, str]:
        """Finds a matching local PDF or active PDF viewer tab, extracts all pages, and explains it naturally."""
        target_path: Optional[Path] = None
        if filepath:
            cand = Path(filepath)
            if cand.exists() and cand.is_file():
                target_path = cand

        win = cls._get_active_external_window()
        win_title = win["title"] if win else ""

        if target_path is None:
            clean_kw = keyword.strip()
            if clean_kw:
                target_path = cls._find_pdf_file(keyword=clean_kw, window_title=win_title, allow_latest_fallback=False)
                if target_path is None:
                    return False, pick_msg(
                        language,
                        f"I could not find any PDF matching '{clean_kw}' in Downloads, Documents, or Desktop.",
                        f"Mujhe '{clean_kw}' naam ki koi PDF Downloads, Documents ya Desktop mein nahi mili.",
                    )
            else:
                target_path = cls._find_pdf_file(window_title=win_title, allow_latest_fallback=False)
                if target_path is None and win and ".pdf" in win_title.lower():
                    return cls.summarize_active_screen(_skip_disk_pdf=True, language=language)
                if target_path is None:
                    target_path = cls._find_pdf_file(allow_latest_fallback=True)

        if target_path is None:
            return False, pick_msg(
                language,
                "No PDF file was found. Please open a PDF or tell me its filename.",
                "Koi PDF file nahi mili. Kripya PDF open karein ya uska naam batayein.",
            )

        try:
            total_pages, full_text = cls.extract_pdf_text(target_path)
        except Exception as e:
            return False, f"Failed to read PDF '{target_path.name}': {e}"

        if is_cancelled():
            return False, pick_msg(language, "Stopped.", "Ruk gaya.")

        if not full_text.strip():
            if win and target_path.stem.lower() in win_title.lower():
                return cls.summarize_active_screen(_skip_disk_pdf=True, language=language)
            return False, pick_msg(
                language,
                f"'{target_path.name}' ({total_pages} pages) appears to be a scanned image PDF without selectable text. Open it on screen and ask me to summarize this screen.",
                f"'{target_path.name}' ({total_pages} pages) ek scanned/image PDF lag rahi hai jisme selectable text nahi hai. Ise screen par open karke 'summarize this screen' bolein.",
            )

        llm_summary = cls._summarize_with_llm(target_path.name, f"PDF ({total_pages} pages)", text=full_text, language=language)
        if is_cancelled():
            return False, pick_msg(language, "Stopped.", "Ruk gaya.")
        if llm_summary:
            popup_text = llm_summary
            spoken = cls._clean_for_speech(llm_summary)
        else:
            popup_text, spoken = cls._build_semantic_summary(
                target_path.name,
                f"PDF Document ({total_pages} pages)",
                full_text,
                page_count=total_pages,
                language=language,
            )

        if is_cancelled():
            return False, pick_msg(language, "Stopped.", "Ruk gaya.")
        cls._emit_summary_ui(target_path.name, f"PDF Document ({total_pages} pages)", popup_text)
        return True, spoken

    @classmethod
    def summarize_active_screen(cls, _skip_disk_pdf: bool = False, language: str = "en") -> tuple[bool, str]:
        """Analyzes the currently active Chrome tab, webpage, open PDF, or desktop display naturally."""
        win = cls._get_active_external_window()
        win_title = win["title"] if win else "Active Display"
        proc_name = win["process"] if win else ""
        hwnd = win["hwnd"] if win else 0
        rect = win["rect"] if win else None

        if not _skip_disk_pdf and ".pdf" in win_title.lower():
            pdf_match = cls._find_pdf_file(window_title=win_title, allow_latest_fallback=False)
            if pdf_match is not None:
                return cls.summarize_pdf(filepath=str(pdf_match), language=language)

        uia_text = cls._extract_uia_text(hwnd) if hwnd else ""
        if is_cancelled():
            return False, pick_msg(language, "Stopped.", "Ruk gaya.")

        temp_img: Optional[Path] = None
        ocr_text = ""
        try:
            temp_img = cls._capture_temp_screen(rect)
            if temp_img is not None and not is_cancelled():
                llm_vision = cls._summarize_with_llm(
                    win_title,
                    f"Active Screen ({proc_name or 'Window'})",
                    text=uia_text,
                    image_path=temp_img,
                    language=language,
                )
                if is_cancelled():
                    return False, pick_msg(language, "Stopped.", "Ruk gaya.")
                if llm_vision:
                    cls._emit_summary_ui(win_title, f"Active Screen ({proc_name or 'Display'})", llm_vision)
                    return True, cls._clean_for_speech(llm_vision)

                if len(uia_text) < 400 and not is_cancelled():
                    ocr_text = cls._ocr_image_winrt(temp_img)
        finally:
            if temp_img is not None:
                try:
                    temp_img.unlink(missing_ok=True)
                except Exception:
                    pass

        if is_cancelled():
            return False, pick_msg(language, "Stopped.", "Ruk gaya.")

        combined = "\n".join(part for part in (uia_text, ocr_text) if part).strip()
        cleaned_combined = cls._filter_noisy_lines(combined) or combined
        if not cleaned_combined and not win_title:
            return False, pick_msg(
                language,
                "Could not find readable content on the active screen.",
                "Active screen par readable content nahi mil paaya.",
            )

        llm_text = cls._summarize_with_llm(win_title, f"Active Screen ({proc_name or 'Window'})", text=cleaned_combined, language=language)
        if is_cancelled():
            return False, pick_msg(language, "Stopped.", "Ruk gaya.")
        if llm_text:
            popup_text = llm_text
            spoken = cls._clean_for_speech(llm_text)
        else:
            popup_text, spoken = cls._build_semantic_summary(
                win_title,
                f"Active Screen ({proc_name or 'Display'})",
                cleaned_combined or win_title,
                proc_name=proc_name,
                language=language,
            )

        if is_cancelled():
            return False, pick_msg(language, "Stopped.", "Ruk gaya.")
        cls._emit_summary_ui(win_title, f"Active Screen ({proc_name or 'Display'})", popup_text)
        return True, spoken
