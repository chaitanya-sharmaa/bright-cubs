from __future__ import annotations

import ctypes
import ctypes.wintypes
import json
import sys
from pathlib import Path
from typing import Any


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_protect(data: bytes) -> bytes:
    if sys.platform != "win32":
        return data
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    blob_in = _DATA_BLOB(len(data), ctypes.create_string_buffer(data, len(data)))
    blob_out = _DATA_BLOB()
    if not crypt32.CryptProtectData(
        ctypes.byref(blob_in),
        "BrightCubsSecret",
        None,
        None,
        None,
        0,
        ctypes.byref(blob_out),
    ):
        raise RuntimeError("Windows DPAPI CryptProtectData failed.")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    if sys.platform != "win32":
        return data
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    blob_in = _DATA_BLOB(len(data), ctypes.create_string_buffer(data, len(data)))
    blob_out = _DATA_BLOB()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(blob_in),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(blob_out),
    ):
        raise RuntimeError("Windows DPAPI CryptUnprotectData failed.")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def save_encrypted_json(path: Path, payload: dict[str, Any]) -> Path:
    """Encrypt a JSON dictionary with Windows DPAPI and write it to disk."""
    raw = json.dumps(payload).encode("utf-8")
    encrypted = _dpapi_protect(raw)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encrypted)
    return path


def load_encrypted_json(path: Path) -> dict[str, Any] | None:
    """Read and decrypt a DPAPI-encrypted JSON file from disk."""
    if not path.exists():
        return None
    encrypted = path.read_bytes()
    raw = _dpapi_unprotect(encrypted)
    return json.loads(raw.decode("utf-8"))
