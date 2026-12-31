"""Canonical HEX <-> SC500D card number conversions.

Matches lib/services/nfc_card_reader_service.dart representations.
NOTE: Always verify the active site's physical reader mode ('decimal_le',
'decimal_be', 'hex_plain', or 'wiegand26') against 2-3 real cards before rollout.
"""

import re
from typing import Optional

_HEX_UID_RE = re.compile(r"^[A-F0-9]{4,32}$")
_SEPARATORS_RE = re.compile(r"[\s:\-._]+")


def normalize_hex_uid(raw: str) -> Optional[str]:
    """Strips separators and validates uppercase even-length HEX UID (4..32 chars)."""
    if raw is None:
        return None
    cleaned = _SEPARATORS_RE.sub("", str(raw).strip().upper())
    if not _HEX_UID_RE.match(cleaned) or len(cleaned) % 2 != 0:
        return None
    return cleaned


def hex_uid_to_sc500_card_no(hex_uid: str, mode: str = "decimal_le") -> str:
    """Converts a canonical HEX UID (e.g. '04A32B1C') to SC500D card_no format."""
    norm = normalize_hex_uid(hex_uid)
    if not norm:
        raise ValueError(f"Invalid HEX card UID: {hex_uid!r}")
    data = bytes.fromhex(norm)
    fmt = (mode or "decimal_le").strip().lower()

    if fmt == "hex_plain":
        return norm
    if fmt == "decimal_be":
        val = int.from_bytes(data, byteorder="big", signed=False)
        return f"{val:010d}" if len(data) == 4 else str(val)
    if fmt == "decimal_le":
        val = int.from_bytes(data, byteorder="little", signed=False)
        return f"{val:010d}" if len(data) == 4 else str(val)
    if fmt == "wiegand26":
        if len(data) != 4:
            raise ValueError("wiegand26 conversion requires a 4-byte UID")
        fc = data[1] & 0xFF
        card = ((data[2] & 0xFF) << 8) | (data[3] & 0xFF)
        return f"{fc:03d}{card:05d}"
    raise ValueError(f"Unsupported card UID format mode: {mode!r}")


def sc500_card_no_to_hex_uid(card_no: str, mode: str = "decimal_le", byte_length: int = 4) -> str:
    """Converts an SC500D decimal/hex card_no back into uppercase canonical HEX UID."""
    raw = str(card_no or "").strip()
    if not raw:
        raise ValueError("card_no cannot be empty")
    fmt = (mode or "decimal_le").strip().lower()

    if fmt == "hex_plain":
        norm = normalize_hex_uid(raw)
        if not norm:
            raise ValueError(f"Invalid HEX card_no: {card_no!r}")
        return norm
    if fmt in ("decimal_le", "decimal_be"):
        if not raw.isdigit():
            raise ValueError(f"Expected numeric card_no for {fmt}: {card_no!r}")
        val = int(raw)
        blen = byte_length
        while val >= (1 << (8 * blen)):
            blen += 1
        order = "little" if fmt == "decimal_le" else "big"
        return val.to_bytes(blen, byteorder=order, signed=False).hex().upper()
    if fmt == "wiegand26":
        digits = re.sub(r"\D+", "", raw)
        if len(digits) != 8:
            raise ValueError(f"Expected 8 digits (FFFCCCCC) for wiegand26: {card_no!r}")
        fc = int(digits[:3])
        card = int(digits[3:])
        if not (0 <= fc <= 255 and 0 <= card <= 65535):
            raise ValueError("wiegand26 facility/card out of range")
        return bytes([0x00, fc, (card >> 8) & 0xFF, card & 0xFF]).hex().upper()
    raise ValueError(f"Unsupported card UID format mode: {mode!r}")
