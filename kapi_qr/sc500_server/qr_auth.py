import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from datetime import datetime

from storage import BridgeStorage


_PLACEHOLDER_QR_SECRETS = {"", "CHANGE-ME-SHARED-HMAC-SECRET", "CHANGE-ME", "BURAYA_UZAK_SUNUCU_TOKEN"}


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


def generate_gq1_qr(
    site_code: str | int,
    enrollid: int,
    secret: str,
    period: int = 30,
    now_ts: float | None = None,
    step: int | None = None,
) -> dict:
    """Generates a per-user GQ1 30-second rotating TOTP QR code:
      GQ1|<site_code>|<enrollid>|<step>|<hmac16>
    where hmac16 = lowerhex(HMAC-SHA256(key=secret, msg="GQ1|site_code|enrollid|step"))[0:16].
    """
    if not secret:
        raise ValueError("secret is required for GQ1 QR generation")
    p = max(1, int(period))
    ts = int(now_ts if now_ts is not None else time.time())
    resolved_step = ts // p if step is None else int(step)
    payload = f"GQ1|{int(site_code)}|{int(enrollid)}|{resolved_step}"
    sig = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:16].lower()
    return {
        "qr": f"{payload}|{sig}",
        "site_code": int(site_code),
        "enrollid": int(enrollid),
        "step": resolved_step,
        "period": p,
        "remaining_sec": p - (ts % p),
    }


def generate_signed_offline_qr(
    enrollid: int,
    ttl_seconds: int,
    secret: str,
    prefix: str = "GUDE",
    one_time: bool = True,
) -> str:
    """Legacy shared-secret offline HMAC-SHA256 QR (disabled by default in F3)."""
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
    """Legacy shared-secret 30s rotating TOTP QR (disabled by default in F3)."""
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
    legacy_shared_qr_enabled: bool = False,
    expected_site_code: str = "",
    now_ts: float | None = None,
    remote_enabled: bool = False,
) -> QRDecision:
    qr = (qr_raw or "").strip()
    if not qr:
        return QRDecision(0, 0, "Gecersiz", "Bos QR", "empty")

    ts = int(now_ts if now_ts is not None else time.time())
    now_s = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
    parts = qr.split("|")

    # 0. F3 Per-User GQ1 Rotating TOTP QR: GQ1|<site_code>|<enrollid>|<step>|<hmac16>
    if len(parts) == 5 and parts[0] == "GQ1":
        _, site_s, uid_s, step_s, sig = parts
        try:
            qr_site_code = int(site_s)
            enrollid = int(uid_s)
            step = int(step_s)
        except ValueError:
            return QRDecision(0, 0, "Yetkisiz", "Hatali QR", "gq1_malformed")

        expected_sc = str(expected_site_code or "").strip()
        if expected_sc and str(qr_site_code) != expected_sc:
            return QRDecision(0, enrollid, "Yetkisiz", "Yanlis Site QR", "gq1_site_mismatch")

        cur_step = ts // 30
        if abs(cur_step - step) > 1:
            return QRDecision(0, enrollid, "Suresi Doldu", "Dinamik QR Suresi Doldu", "gq1_expired")

        user = storage.get_user_by_id(enrollid)
        if not user:
            return QRDecision(0, enrollid, "Kayitsiz", "Kullanici Bulunamadi", "gq1_unknown_user")
        if user.get("deleted") or not user.get("enabled"):
            return QRDecision(0, enrollid, user["name"] or f"Uye #{enrollid}", "Hesap Pasif", "user_disabled")
        if not user.get("qr_enabled", 1):
            return QRDecision(0, enrollid, user["name"] or f"Uye #{enrollid}", "QR Yetkisi Kapali", "user_qr_disabled")
        if user.get("valid_from") and now_s < user["valid_from"]:
            return QRDecision(0, enrollid, user["name"] or f"Uye #{enrollid}", "Henuz Baslamadi", "user_not_yet_valid")
        if user.get("valid_to") and now_s > user["valid_to"]:
            return QRDecision(0, enrollid, user["name"] or f"Uye #{enrollid}", "Uyelik Suresi Doldu", "user_expired")
        max_u = int(user.get("max_uses") or 0)
        used_c = int(user.get("used_count") or 0)
        if max_u > 0 and used_c >= max_u:
            return QRDecision(0, enrollid, user["name"] or f"Uye #{enrollid}", "Kullanim Limiti Doldu", "user_max_uses")

        user_secret = str(user.get("totp_secret") or "").strip()
        if not user_secret:
            return QRDecision(0, enrollid, user["name"] or f"Uye #{enrollid}", "QR Anahtari Yok", "gq1_no_secret")

        payload = f"GQ1|{qr_site_code}|{enrollid}|{step}"
        expected_sig = hmac.new(user_secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:16].lower()
        if not hmac.compare_digest(sig.lower(), expected_sig):
            return QRDecision(0, enrollid, "Yetkisiz", "Gecersiz Imza", "gq1_bad_hmac")

        if not storage.consume_totp_step(enrollid, step, now_ts=ts):
            return QRDecision(0, enrollid, "Kullanildi", "QR Zaten Kullanildi", "gq1_replay")

        if max_u > 0:
            storage.increment_user_use(enrollid)

        return QRDecision(1, enrollid, user["name"] or f"Uye #{enrollid}", "Hosgeldiniz", "gq1_ok")

    # 1. Legacy shared-secret 30s TOTP QR (disabled by default in F3)
    if len(parts) == 4 and parts[0] == f"{offline_qr_prefix}30":
        if not legacy_shared_qr_enabled:
            return QRDecision(0, 0, "Yetkisiz", "Eski QR Devre Disi", "legacy_shared_qr_disabled")
        if (offline_qr_secret or "").strip() in _PLACEHOLDER_QR_SECRETS:
            return QRDecision(0, 0, "Yetkisiz", "Eski QR Anahtari Guvensiz", "legacy_placeholder_secret")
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

        cur_step = ts // 30
        if abs(cur_step - step) > 1:
            return QRDecision(0, enrollid, "Suresi Doldu", "Dinamik QR Suresi Doldu", "totp_expired")

        user = storage.get_user_by_id(enrollid)
        if user:
            if user["deleted"] or not user["enabled"]:
                return QRDecision(0, enrollid, user["name"] or f"Uye #{enrollid}", "Hesap Pasif", "user_disabled")
            if not user.get("qr_enabled", 1):
                return QRDecision(0, enrollid, user["name"] or f"Uye #{enrollid}", "QR Yetkisi Kapali", "user_qr_disabled")
            if user["valid_from"] and now_s < user["valid_from"]:
                return QRDecision(0, enrollid, user["name"] or f"Uye #{enrollid}", "Henuz Baslamadi", "user_not_yet_valid")
            if user["valid_to"] and now_s > user["valid_to"]:
                return QRDecision(0, enrollid, user["name"] or f"Uye #{enrollid}", "Uyelik Suresi Doldu", "user_expired")
            if not storage.consume_totp_step(enrollid, step, now_ts=ts):
                return QRDecision(0, enrollid, user["name"] or f"Uye #{enrollid}", "QR Zaten Kullanildi", "totp_replay")
            return QRDecision(1, enrollid, user["name"] or f"Uye #{enrollid}", "Hosgeldiniz", "totp_ok")

        return QRDecision(0, enrollid, "Kayitsiz", "Kullanici Bulunamadi", "totp_unknown_user")

    # 2. Legacy shared-secret signed offline HMAC QR (disabled by default in F3)
    if len(parts) == 5 and parts[0] == offline_qr_prefix:
        if not legacy_shared_qr_enabled:
            return QRDecision(0, 0, "Yetkisiz", "Eski QR Devre Disi", "legacy_shared_qr_disabled")
        if (offline_qr_secret or "").strip() in _PLACEHOLDER_QR_SECRETS:
            return QRDecision(0, 0, "Yetkisiz", "Eski QR Anahtari Guvensiz", "legacy_placeholder_secret")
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

        if ts > exp_unix:
            return QRDecision(0, enrollid, "Suresi Doldu", "QR Suresi Doldu", "signed_expired")

        if nonce != "0":
            token_hash = hashlib.sha256(qr.encode("utf-8")).hexdigest()
            if not storage.consume_offline_qr_nonce(token_hash, enrollid):
                return QRDecision(0, enrollid, "Kullanildi", "QR Zaten Kullanildi", "signed_replay")

        user = storage.get_user_by_id(enrollid)
        if not user:
            return QRDecision(0, enrollid, "Kayitsiz", "Kullanici Bulunamadi", "signed_unknown_user")
        if user.get("deleted") or not user.get("enabled"):
            return QRDecision(0, enrollid, user["name"] or f"Uye #{enrollid}", "Hesap Pasif", "user_disabled")
        user_name = user["name"] or f"Uye #{enrollid}"

        return QRDecision(1, enrollid, user_name, "Hosgeldiniz", "signed_ok")

    # 3. Local SQLite QR table (synced from remote or added locally)
    rec = storage.get_qrcode(qr)
    if rec:
        if not rec["active"]:
            return QRDecision(0, rec["enrollid"], rec["username"], "QR Pasif", "db_inactive")

        if rec["valid_from"] and now_s < rec["valid_from"]:
            return QRDecision(0, rec["enrollid"], rec["username"], "Henuz Gecerli Degil", "db_not_yet_valid")
        if rec["valid_to"] and now_s > rec["valid_to"]:
            return QRDecision(0, rec["enrollid"], rec["username"], "QR Suresi Doldu", "db_expired")
        if rec["max_uses"] > 0 and rec["used_count"] >= rec["max_uses"]:
            return QRDecision(0, rec["enrollid"], rec["username"], "Kullanim Limiti Doldu", "db_max_uses")

        storage.increment_qrcode_use(qr)
        return QRDecision(1, rec["enrollid"], rec["username"], rec["message"], "db_ok")

    # 4. Optional local test mode (allow any QR) — NEVER permitted when remote_enabled=True
    if not remote_enabled and storage.get_setting("allow_all_qr", "0") == "1":
        return QRDecision(1, 999, "Test QR", "Gecis Onaylandi", "test_mode_allow_all")

    return QRDecision(0, 0, "Yetkisiz", "Gecersiz QR", "not_found")
