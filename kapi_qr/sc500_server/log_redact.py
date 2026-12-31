"""Log and console payload redaction helpers for SC500D Local Bridge (F6).

Ensures tokens, TOTP secrets, HMAC signatures, PINs, photos, and full card UIDs
are never printed to console or rotating service logs.
"""

from __future__ import annotations

import re
from typing import Any

_SECRET_KEYS = {
    "token",
    "api_token",
    "local_control_token",
    "totp_secret",
    "offline_qr_secret",
    "user_key",
    "sig",
    "pin",
    "password",
    "secret",
    "local_api_key",
    "photo_b64",
    "image",
    "authorization",
    "x-api-key",
    "x-bridge-key",
}
_CARD_KEYS = {"card_no", "card_uid"}

_BEARER_RE = re.compile(r"(Bearer\s+)[^\s\"',}]+", re.IGNORECASE)
_GQ1_SIG_RE = re.compile(r"(GQ1\|\d+\|\d+\|\d+\|)[0-9a-fA-F]+")


def mask_card(value: Any) -> str:
    s = str(value or "").strip()
    if not s:
        return ""
    if len(s) <= 4:
        return "****"
    return f"****{s[-4:]}"


def mask_secret_preview(value: Any) -> str:
    s = str(value or "").strip()
    if not s:
        return ""
    if len(s) <= 4:
        return "***"
    return f"***{s[-4:]}"


def redact_text(text: str) -> str:
    if not text:
        return ""
    out = _BEARER_RE.sub(r"\1***", str(text))
    out = _GQ1_SIG_RE.sub(r"\1***", out)
    return out


def redact_payload(obj: Any) -> Any:
    if isinstance(obj, dict):
        cmd = str(obj.get("cmd") or "").strip().lower()
        ret = str(obj.get("ret") or "").strip().lower()
        bnum = obj.get("backupnum")
        out: dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if kl in _SECRET_KEYS and v not in (None, ""):
                out[k] = "***"
            elif kl in _CARD_KEYS and v not in (None, ""):
                out[k] = mask_card(v)
            elif (cmd == "setuserinfo" or ret == "getuserinfo") and kl == "record" and bnum in (10, 11, 50):
                out[k] = mask_card(v) if bnum == 11 else "***"
            elif cmd == "sendqrcode" and kl == "record" and isinstance(v, str):
                out[k] = redact_text(v)
            else:
                out[k] = redact_payload(v)
        return out
    if isinstance(obj, list):
        return [redact_payload(item) for item in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    return obj
