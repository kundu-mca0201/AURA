# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller build specification for standalone Project AURA (AURA.exe).
Bundles only application code, runtime binaries, and the local offline Vosk model.
Never bundles personal data/, aura_system.db, logs, or .env credentials.
"""

from PyInstaller.utils.hooks import collect_all, collect_data_files

datas = [
    ("aura/resources/models/vosk-model-small-en-in-0.4", "aura/resources/models/vosk-model-small-en-in-0.4"),
    ("aura/resources/aura_icon.ico", "aura/resources"),
]
binaries = []
hiddenimports = [
    "pycaw",
    "pycaw.pycaw",
    "comtypes",
    "comtypes.stream",
    "pythoncom",
    "pywintypes",
    "win32com",
    "win32com.client",
    "win32api",
    "winreg",
    "ctypes.wintypes",
    "edge_tts",
    "aiohttp",
    "pygame",
    "pyaudio",
    "sounddevice",
    "psutil",
    "dotenv",
    "speech_recognition",
    "vosk",
    "aura.ui.floating_widget",
    "aura.ui.dashboard",
    "aura.ui.settings",
    "aura.ui.summary_popup",
    "aura.ui.hotkey_manager",
    "aura.security.credential_store",
    "aura.ai.web_knowledge",
    "aura.ai.summarizer",
    "aura.ai.language",
    "aura.core.cancellation",
    "aura.automation.network_controls",
    "aura.automation.ui_automation",
    "aura.integrations.whatsapp",
    "aura.integrations.whatsapp.whatsapp_controller",
    "PySide6.QtPdf",
    "PIL.ImageGrab",
]

for pkg in ("vosk", "sounddevice"):
    p_datas, p_bins, p_hidden = collect_all(pkg)
    datas += p_datas
    binaries += p_bins
    hiddenimports += p_hidden

datas += collect_data_files("certifi")
datas += collect_data_files("speech_recognition")

excludes = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtPdfWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.QtQuick",
    "PySide6.QtQml",
    "PySide6.QtMultimedia",
    "matplotlib",
    "cv2",
    "flask",
    "werkzeug",
    "jinja2",
    "reportlab",
    "docx",
    "lxml",
    "tkinter",
]

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="AURA",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="aura/resources/aura_icon.ico",
)
