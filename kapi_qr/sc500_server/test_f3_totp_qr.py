"""F3 tests: per-user GQ1 TOTP QR, cross-language vectors, replay protection, legacy flag."""

import json
import sys
import tempfile
import time
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SERVER_DIR))

from qr_auth import generate_gq1_qr, generate_signed_offline_qr, generate_totp_qr, verify_qr
from storage import BridgeStorage

VECTORS_PATH = SERVER_DIR.parent / "test_vectors" / "gq1.json"


def test_cross_language_vectors():
    data = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
    assert data["format"] == "GQ1"
    for v in data["vectors"]:
        res = generate_gq1_qr(
            site_code=v["site_code"],
            enrollid=v["enrollid"],
            secret=v["secret"],
            period=data["period_seconds"],
            step=v["step"],
        )
        assert res["qr"] == v["expected_qr"], f"Vector mismatch for {v['name']}: {res['qr']} != {v['expected_qr']}"
    print("[PASS] F3 Test 1: gq1.json cross-language vectors match bit-for-bit")


def test_gq1_verification_rules():
    with tempfile.TemporaryDirectory() as td:
        storage = BridgeStorage(Path(td) / "f3.db")
        storage.set_setting("allow_all_qr", "0")
        secret_a = "00112233445566778899aabbccddeeff00112233"
        secret_b = "ffeeddccbbaa99887766554433221100ffeeddcc"
        storage.upsert_user(101, name="Ahmet", totp_secret=secret_a, enabled=1)
        storage.upsert_user(102, name="Pasif Uye", totp_secret=secret_b, enabled=0)
        storage.upsert_user(103, name="Sirsuz", totp_secret="", enabled=1)

        base_ts = 1800000000  # deterministic timestamp (step = 60000000)

        # Valid step, step-1, step+1
        for offset, label in [(0, "cur"), (-30, "prev"), (30, "next")]:
            q = generate_gq1_qr(1001, 101, secret_a, now_ts=base_ts + offset)["qr"]
            d = verify_qr(q, storage, "legacy", expected_site_code="1001", now_ts=base_ts)
            assert d.access == 1 and d.reason == "gq1_ok", f"{label}: {d}"

            # Replay of exact same (enrollid, step) MUST be denied
            d_replay = verify_qr(q, storage, "legacy", expected_site_code="1001", now_ts=base_ts)
            assert d_replay.access == 0 and d_replay.reason == "gq1_replay", f"{label} replay: {d_replay}"

        # Expired (> 1 step old: -60s)
        q_old = generate_gq1_qr(1001, 101, secret_a, now_ts=base_ts - 60)["qr"]
        d_old = verify_qr(q_old, storage, "legacy", expected_site_code="1001", now_ts=base_ts)
        assert d_old.access == 0 and d_old.reason == "gq1_expired", d_old

        # Wrong site_code
        q_wrong_site = generate_gq1_qr(9999, 101, secret_a, now_ts=base_ts + 90)["qr"]
        d_site = verify_qr(q_wrong_site, storage, "legacy", expected_site_code="1001", now_ts=base_ts + 90)
        assert d_site.access == 0 and d_site.reason == "gq1_site_mismatch", d_site

        # Wrong signature (different user's secret)
        q_bad_sig = generate_gq1_qr(1001, 101, secret_b, now_ts=base_ts + 120)["qr"]
        d_sig = verify_qr(q_bad_sig, storage, "legacy", expected_site_code="1001", now_ts=base_ts + 120)
        assert d_sig.access == 0 and d_sig.reason == "gq1_bad_hmac", d_sig

        # Disabled user
        q_dis = generate_gq1_qr(1001, 102, secret_b, now_ts=base_ts)["qr"]
        d_dis = verify_qr(q_dis, storage, "legacy", expected_site_code="1001", now_ts=base_ts)
        assert d_dis.access == 0 and d_dis.reason == "user_disabled", d_dis

        # Missing totp_secret
        q_nosec = generate_gq1_qr(1001, 103, secret_a, now_ts=base_ts)["qr"]
        d_nosec = verify_qr(q_nosec, storage, "legacy", expected_site_code="1001", now_ts=base_ts)
        assert d_nosec.access == 0 and d_nosec.reason == "gq1_no_secret", d_nosec

        # Legacy shared-secret QR denied by default
        leg_totp = generate_totp_qr(101, "LEGACY-KEY", "GUDE", now_ts=base_ts)["qr"]
        leg_signed = generate_signed_offline_qr(101, 300, "LEGACY-KEY", "GUDE", one_time=True)
        d_lt = verify_qr(leg_totp, storage, "LEGACY-KEY", "GUDE", legacy_shared_qr_enabled=False, now_ts=base_ts)
        d_ls = verify_qr(leg_signed, storage, "LEGACY-KEY", "GUDE", legacy_shared_qr_enabled=False, now_ts=time.time())
        assert d_lt.access == 0 and d_lt.reason == "legacy_shared_qr_disabled", d_lt
        assert d_ls.access == 0 and d_ls.reason == "legacy_shared_qr_disabled", d_ls

        storage.close()
    print("[PASS] F3 Test 2: GQ1 tolerance, single-use replay, expiry, site/sig/user checks, legacy flag")


def main():
    test_cross_language_vectors()
    test_gq1_verification_rules()
    print("\nALL F3 TOTP QR TESTS PASSED!")


if __name__ == "__main__":
    main()
