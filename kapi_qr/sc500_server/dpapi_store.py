"""Windows DPAPI secret protection using standard-library ctypes (zero extra pip deps)."""

import base64
import ctypes
import sys
from ctypes import wintypes

DPAPI_PREFIX = "dpapi:"
DPAPI_LM_PREFIX = "dpapi:lm:"
CRYPTPROTECT_UI_FORBIDDEN = 0x01
CRYPTPROTECT_LOCAL_MACHINE = 0x04


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def is_dpapi_supported() -> bool:
    return sys.platform == "win32"


def protect_secret(plain: str, machine_scope: bool = True) -> str:
    """Encrypts a plaintext secret with Windows DPAPI.

    Uses LocalMachine scope by default so both interactive setup and Windows
    services (NSSM LocalSystem / Task Scheduler SYSTEM) can decrypt config.json.
    Empty values or values already prefixed with 'dpapi:' are returned unchanged.
    On non-Windows platforms returns the input unchanged.
    """
    text = str(plain or "")
    if not text or text.startswith(DPAPI_LM_PREFIX):
        return text
    if text.startswith(DPAPI_PREFIX):
        return text
    if not is_dpapi_supported():
        return text

    raw = text.encode("utf-8")
    in_buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DATA_BLOB(len(raw), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()

    flags = CRYPTPROTECT_UI_FORBIDDEN | (CRYPTPROTECT_LOCAL_MACHINE if machine_scope else 0)
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "GudeSC500Bridge",
        None,
        None,
        None,
        flags,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptProtectData failed")
    try:
        encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        prefix = DPAPI_LM_PREFIX if machine_scope else DPAPI_PREFIX
        return prefix + base64.b64encode(encrypted).decode("ascii")
    finally:
        kernel32.LocalFree(out_blob.pbData)


def unprotect_secret(value: str) -> str:
    """Decrypts a 'dpapi:lm:<base64>' or legacy 'dpapi:<base64>' secret."""
    text = str(value or "")
    if not text or (not text.startswith(DPAPI_LM_PREFIX) and not text.startswith(DPAPI_PREFIX)):
        return text
    if not is_dpapi_supported():
        raise RuntimeError("DPAPI secret cannot be decrypted on a non-Windows host")

    prefix_len = len(DPAPI_LM_PREFIX) if text.startswith(DPAPI_LM_PREFIX) else len(DPAPI_PREFIX)
    raw = base64.b64decode(text[prefix_len:].encode("ascii"))
    in_buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DATA_BLOB(len(raw), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptUnprotectData failed")
    try:
        decrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return decrypted.decode("utf-8")
    finally:
        kernel32.LocalFree(out_blob.pbData)
