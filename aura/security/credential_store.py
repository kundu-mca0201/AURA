"""
Secure Credential Store for Project AURA.
Encrypts and decrypts user API keys using Windows DPAPI (CryptProtectData / CryptUnprotectData)
bound to the current Windows user account. Never stores secrets in plaintext.
"""

from __future__ import annotations
import sys
import json
import base64
import ctypes
import ctypes.wintypes
import logging
from pathlib import Path
from typing import Optional

from aura.app.app_config import DATA_DIR

logger = logging.getLogger("Aura.CredentialStore")


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


class CredentialStore:
    def __init__(self, store_path: Optional[Path] = None):
        self.store_path = Path(store_path) if store_path else (DATA_DIR / "secrets.dpapi.json")

    @staticmethod
    def _dpapi_protect(plaintext: str) -> str:
        raw = plaintext.encode("utf-8")
        if sys.platform != "win32":
            raise RuntimeError("DPAPI is only supported on Windows.")
        in_buf = ctypes.create_string_buffer(raw, len(raw))
        in_blob = _DATA_BLOB(len(raw), in_buf)
        out_blob = _DATA_BLOB()
        if not ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(in_blob), "ProjectAURA", None, None, None, 0, ctypes.byref(out_blob)
        ):
            raise ctypes.WinError()
        try:
            encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
            return base64.b64encode(encrypted).decode("ascii")
        finally:
            ctypes.windll.kernel32.LocalFree(out_blob.pbData)

    @staticmethod
    def _dpapi_unprotect(encoded_b64: str) -> str:
        raw = base64.b64decode(encoded_b64.encode("ascii"))
        if sys.platform != "win32":
            raise RuntimeError("DPAPI is only supported on Windows.")
        in_buf = ctypes.create_string_buffer(raw, len(raw))
        in_blob = _DATA_BLOB(len(raw), in_buf)
        out_blob = _DATA_BLOB()
        if not ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)
        ):
            raise ctypes.WinError()
        try:
            decrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
            return decrypted.decode("utf-8")
        finally:
            ctypes.windll.kernel32.LocalFree(out_blob.pbData)

    def _load_all(self) -> dict[str, str]:
        if not self.store_path.exists():
            return {}
        try:
            return json.loads(self.store_path.read_text(encoding="utf-8"))
        except Exception as e:
            logger.error("Failed reading credential store: %s", e)
            return {}

    def _save_all(self, data: dict[str, str]) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        self.store_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def set_secret(self, name: str, value: str) -> None:
        data = self._load_all()
        clean = value.strip()
        if not clean:
            data.pop(name, None)
        else:
            data[name] = self._dpapi_protect(clean)
        self._save_all(data)

    def get_secret(self, name: str) -> str:
        data = self._load_all()
        enc = data.get(name)
        if not enc:
            return ""
        try:
            return self._dpapi_unprotect(enc)
        except Exception as e:
            logger.error("Failed decrypting credential '%s': %s", name, e)
            return ""

    def delete_secret(self, name: str) -> None:
        data = self._load_all()
        if name in data:
            data.pop(name)
            self._save_all(data)


_cred_instance: Optional[CredentialStore] = None


def get_credential_store() -> CredentialStore:
    global _cred_instance
    if _cred_instance is None:
        _cred_instance = CredentialStore()
    return _cred_instance
