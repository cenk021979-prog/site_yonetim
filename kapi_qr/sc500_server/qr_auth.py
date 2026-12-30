import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from datetime import datetime

from storage import BridgeStorage


@dataclass
class QRDecision:
    access: int  # 1 = open door, 0 = deny
    enrollid: int
    username: str
    message: str
    reason: str


def _compute_hmac_hex(secret: str, payload: str, length: int = 12) -> str:
    digest = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return digest[:length].upper()


def generate_signed_offline_qr(
    enrollid: int,
    ttl_seconds: int,
    secret: str,
    prefix: str = "GUDE",
    one_time: bool = True,
) -> str:
    """
    Generates a compact, offline-verifiable HMAC-SHA256 QR string:
      <PREFIX>|<enrollid>|<exp_unix>|<nonce_or_0>|<HMAC12>
    Remote server (api.gudeteknoloji.com.tr) can generate the exact same format;
    Local Server validates it locally with zero internet dependency.
    """
    exp_unix = int(time.time()) + int(ttl_seconds)
    nonce = secrets.token_hex(3).upper() if one_time else "0"
    payload = f"{prefix}|{int(enrollid)}|{exp_unix}|{nonce}"
    sig = _compute_hmac_hex(secret, payload)
    return f"{payload}|{sig}"


def generate_totp_qr(
    enrollid: int,
    secret: str,
    prefix: str = "GUDE",
    period: int = 30,
    now_ts: float | None = None,
) -> dict:
    """
    Generates a deterministic 30-second rotating offline TOTP-HMAC QR code:
      <PREFIX>30|<enrollid>|<time_step>|<HMAC12>
    Both the mobile app / api.gudeteknoloji.com.tr and this Local Server produce
    the exact same rotating code offline using the shared secret.
    """
    ts = int(now_ts if now_ts is not None else time.time())
    step = ts // int(period)
    remaining = int(period) - (ts % int(period))
    payload = f"{prefix}30|{int(enrollid)}|{step}"
    sig = _compute_hmac_hex(secret, payload)
    return {
        "qr": f"{payload}|{sig}",
        "enrollid": int(enrollid),
        "step": step,
        "period": int(period),
        "remaining_sec": remaining,
    }


def verify_qr(
    qr_raw: str,
    storage: BridgeStorage,
    offline_qr_secret: str,
    offline_qr_prefix: str = "GUDE",
) -> QRDecision:
    qr = (qr_raw or "").strip()
    if not qr:
        return QRDecision(0, 0, "Gecersiz", "Bos QR", "empty")

    parts = qr.split("|")

    # 0. Dynamic 30-second Rotating TOTP-HMAC QR: <PREFIX>30|<enrollid>|<step>|<HMAC12>
    if len(parts) == 4 and parts[0] == f"{offline_qr_prefix}30":
        tag, uid_s, step_s, sig = parts
        try:
            enrollid = int(uid_s)
            step = int(step_s)
        except ValueError:
            return QRDecision(0, 0, "Yetkisiz", "Hatali QR", "totp_malformed")

        payload = f"{tag}|{enrollid}|{step}"
        expected_sig = _compute_hmac_hex(offline_qr_secret, payload)
        if not hmac.compare_digest(sig.upper(), expected_sig):
            return QRDecision(0, 0, "Yetkisiz", "Gecersiz Imza", "totp_bad_hmac")

        cur_step = int(time.time()) // 30
        if abs(cur_step - step) > 1:
            return QRDecision(0, enrollid, "Suresi Doldu", "Dinamik QR Suresi Doldu", "totp_expired")

        user = storage.get_user_by_id(enrollid)
        if user:
            if user["deleted"] or not user["enabled"]:
                return QRDecision(0, enrollid, user["name"] or f"Uye #{enrollid}", "Hesap Pasif", "user_disabled")
            if not user.get("qr_enabled", 1):
                return QRDecision(0, enrollid, user["name"] or f"Uye #{enrollid}", "QR Yetkisi Kapali", "user_qr_disabled")
            now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if user["valid_from"] and now_s < user["valid_from"]:
                return QRDecision(0, enrollid, user["name"] or f"Uye #{enrollid}", "Henuz Baslamadi", "user_not_yet_valid")
            if user["valid_to"] and now_s > user["valid_to"]:
                return QRDecision(0, enrollid, user["name"] or f"Uye #{enrollid}", "Uyelik Suresi Doldu", "user_expired")
            return QRDecision(1, enrollid, user["name"] or f"Uye #{enrollid}", "Hosgeldiniz", "totp_ok")

        return QRDecision(0, enrollid, "Kayitsiz", "Kullanici Bulunamadi", "totp_unknown_user")

    # 1. Signed Offline HMAC QR (works without internet and without pre-syncing each ticket)
    if len(parts) == 5 and parts[0] == offline_qr_prefix:
        prefix, uid_s, exp_s, nonce, sig = parts
        try:
            enrollid = int(uid_s)
            exp_unix = int(exp_s)
        except ValueError:
            return QRDecision(0, 0, "Yetkisiz", "Hatali QR", "signed_malformed")

        payload = f"{prefix}|{enrollid}|{exp_unix}|{nonce}"
        expected_sig = _compute_hmac_hex(offline_qr_secret, payload)
        if not hmac.compare_digest(sig.upper(), expected_sig):
            return QRDecision(0, 0, "Yetkisiz", "Gecersiz Imza", "signed_bad_hmac")

        if int(time.time()) > exp_unix:
            return QRDecision(0, enrollid, "Suresi Doldu", "QR Suresi Doldu", "signed_expired")

        if nonce != "0":
            token_hash = hashlib.sha256(qr.encode("utf-8")).hexdigest()
            if not storage.consume_offline_qr_nonce(token_hash, enrollid):
                return QRDecision(0, enrollid, "Kullanildi", "QR Zaten Kullanildi", "signed_replay")

        # Look up friendly name from local user cache if present
        user_name = f"Uye #{enrollid}"
        for u in storage.list_users():
            if u["enrollid"] == enrollid:
                if not u["enabled"]:
                    return QRDecision(0, enrollid, u["name"] or user_name, "Hesap Pasif", "user_disabled")
                user_name = u["name"] or user_name
                break

        return QRDecision(1, enrollid, user_name, "Hosgeldiniz", "signed_ok")

    # 2. Local SQLite QR table (synced from remote or added locally)
    rec = storage.get_qrcode(qr)
    if rec:
        if not rec["active"]:
            return QRDecision(0, rec["enrollid"], rec["username"], "QR Pasif", "db_inactive")

        now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if rec["valid_from"] and now_s < rec["valid_from"]:
            return QRDecision(0, rec["enrollid"], rec["username"], "Henuz Gecerli Degil", "db_not_yet_valid")
        if rec["valid_to"] and now_s > rec["valid_to"]:
            return QRDecision(0, rec["enrollid"], rec["username"], "QR Suresi Doldu", "db_expired")
        if rec["max_uses"] > 0 and rec["used_count"] >= rec["max_uses"]:
            return QRDecision(0, rec["enrollid"], rec["username"], "Kullanim Limiti Doldu", "db_max_uses")

        storage.increment_qrcode_use(qr)
        return QRDecision(1, rec["enrollid"], rec["username"], rec["message"], "db_ok")

    # 3. Optional test mode (allow any QR)
    if storage.get_setting("allow_all_qr", "0") == "1":
        return QRDecision(1, 999, "Test QR", "Gecis Onaylandi", "test_mode_allow_all")

    return QRDecision(0, 0, "Yetkisiz", "Gecersiz QR", "not_found")
